"""Clear a room by following a reference movie from the live snapshot.

A beam whose moves are the movie's own inputs, shifted a few frames either way,
plus a small chord set. A node is ranked by how far along the movie's trace it
has got and how close its motion is. Timing tricks a chord beam cannot find
(arm pumps, moonfalls, a short charge) come along with the inputs, and the lag
difference between bsnes and snes9x is absorbed by the shifts.

A room is a list of steps: :class:`Follow` searches to a point of the trace,
:class:`Replay` plays the movie verbatim from every surviving seed, and
:class:`Finish` hands the rest to :func:`beam.beam_search` where the movie uses
items this route does not carry. The door hit that settles soonest, weighted by
how close the next room's entry is to the movie's, is replayed through the
caller's session. Nothing writes RAM.

Reference slices come from ``scripts/export/tas_room_refs.py``.
"""

from __future__ import annotations

import json
import multiprocessing
import os
from dataclasses import dataclass, replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, NamedTuple, Sequence

import numpy as np

from retro_harness.fastcore import StateSlots
from retro_harness.fastcore.pool import SearchContext, get_pool, worker_ctx, worker_env
from super_metroid.paths import TAS_SLICE_DIR
from super_metroid.routes.runtime import ControllerSession
from super_metroid.routes.skills.beam import BeamSpec, beam_search, chord, chord_cycle

REF_DIR = TAS_SLICE_DIR / "escape_4010M"
# Columns of a slice row, named as the lsnes dump names them.
FIELDS = (
    "pad", "gs", "x", "x_sub", "y", "y_sub", "velocity_x", "velocity_x_sub", "momentum_x",
    "momentum_x_sub", "velocity_y", "velocity_y_sub", "vertical_direction", "pose", "speed_counter",
)
# $008B holds the SNES joypad word; this is its bit for each SNES-12 button.
_PAD_BITS = (15, 14, 13, 12, 11, 10, 9, 8, 7, 6, 5, 4)
# The 100% movie owns Spring Ball: compare its ball poses with the plain ball's.
_SPRING_POSES = {0x79: 0x1D, 0x7A: 0x41, 0x7B: 0x1E, 0x7C: 0x1F, 0x7D: 0x31, 0x7E: 0x32}

MOVE_CHORDS = (
    "-", "L", "R", "L+B", "R+B", "L+A+B", "R+A+B", "A", "D", "U", "X", "L+B+X", "R+B+X",
    "L+B+l", "R+B+r", "L+B+r", "R+B+l", "D+X", "U+X", "D+A", "B",
)
# One-frame chords for tracking a timing trick frame by frame.
TRACK_CHORDS = (
    "-", "B+L", "L", "B", "R", "D", "X", "B+L+l", "B+R", "B+R+r", "B+R+l", "B+A", "B+R+A",
    "B+L+A", "A", "U", "B+D", "Y", "Y+R+r", "L+R+r", "R+r", "L+R+B+r",
)
# Hardware-legal subset of TRACK_CHORDS (no simultaneous opposing D-pad directions).
LEGAL_TRACK_CHORDS = tuple(
    c for c in TRACK_CHORDS if not (("L" in c.split("+") and "R" in c.split("+")) or ("U" in c.split("+") and "D" in c.split("+")))
) + ("L+B+X", "R+B+X", "L+A", "R+A", "D+A", "D+X", "U+X", "L+X", "R+X")


class Motion(NamedTuple):
    """What two runs are compared on. Pixels and pixels per frame."""

    x: float
    y: float
    vx: float
    momentum: float
    vy: float
    vdir: int
    pose: int
    speed_level: int


def cost(a: Motion, b: Motion) -> float:
    """Distance between two motions; speed level and fall speed carry the tricks."""
    return (
        abs(a.x - b.x) + abs(a.y - b.y) + 5 * abs(a.vx - b.vx) + 5 * abs(a.momentum - b.momentum)
        + 8 * abs(a.vy - b.vy) + (10 if a.vdir != b.vdir else 0) + (12 if a.pose != b.pose else 0)
        + 14 * abs(a.speed_level - b.speed_level)
    )


def pad_action(word: int) -> np.ndarray:
    return np.array([(word >> bit) & 1 for bit in _PAD_BITS], dtype=np.int8)


def _signed(value: int) -> int:
    return value - 0x10000 if value >= 0x8000 else value


def movie_motion(row: dict[str, int]) -> Motion:
    return Motion(
        row["x"] + row["x_sub"] / 65536, row["y"] + row["y_sub"] / 65536,
        row["velocity_x"] + row["velocity_x_sub"] / 65536,
        row["momentum_x"] + row["momentum_x_sub"] / 65536,
        _signed(row["velocity_y"]) + row["velocity_y_sub"] / 65536, row["vertical_direction"],
        _SPRING_POSES.get(row["pose"], row["pose"]), row["speed_counter"] & 0xFF,
    )


@dataclass(frozen=True)
class TasRoom:
    """One room of a movie: raw frames, and one entry per game frame without lag repeats."""

    room: int
    raw_pads: tuple[int, ...]
    raw: tuple[Motion, ...]
    states: tuple[Motion, ...]
    pads: tuple[int, ...]
    frames: tuple[int, ...]  # raw index of each entry in ``states``
    tail: tuple[int, ...]  # pads from the door touch to the next room's control
    entry: Motion  # the next room's first controlled frame

    @classmethod
    def from_rows(cls, room: int, rows: Sequence[dict[str, int]]) -> "TasRoom":
        door = next(i for i, row in enumerate(rows) if row["gs"] != 8)
        motions = tuple(movie_motion(row) for row in rows)
        states, pads, frames, previous = [], [], [], None
        for i, row in enumerate(rows[:door]):
            key = (motions[i], row["pad"])
            if key == previous:
                continue
            previous = key
            states.append(motions[i])
            pads.append(row["pad"])
            frames.append(i)
        return cls(
            room, tuple(row["pad"] for row in rows[:door]), motions[: door + 1], tuple(states),
            tuple(pads), tuple(frames), tuple(row["pad"] for row in rows[door:-1]), motions[-1],
        )

    @classmethod
    def load(cls, room: int, ref_dir: Path = REF_DIR) -> "TasRoom":
        data = json.loads((ref_dir / f"{room:04X}.json").read_text(encoding="utf-8"))
        rows = [dict(zip(data["fields"], row)) for row in data["frames"]]
        return cls.from_rows(room, rows)

    @classmethod
    def load_file(cls, path: Path, room: int | None = None) -> "TasRoom":
        data = json.loads(path.read_text(encoding="utf-8"))
        room_id = int(data["room"], 16) if room is None else room
        rows = [dict(zip(data["fields"], row)) for row in data["frames"]]
        return cls.from_rows(room_id, rows)

    def sanitized(self) -> "TasRoom":
        """Strip simultaneous opposing D-pad bits (L+R / U+D) from every pad word."""
        def _clean(word: int) -> int:
            if (word & ((1 << 9) | (1 << 8))) == ((1 << 9) | (1 << 8)):
                word &= ~((1 << 9) | (1 << 8))
            if (word & ((1 << 11) | (1 << 10))) == ((1 << 11) | (1 << 10)):
                word &= ~((1 << 11) | (1 << 10))
            return word

        return replace(
            self,
            raw_pads=tuple(_clean(p) for p in self.raw_pads),
            pads=tuple(_clean(p) for p in self.pads),
            tail=tuple(_clean(p) for p in self.tail),
        )


@dataclass(frozen=True)
class Follow:
    """Search from every seed to trace index ``goal`` (``None``: through the door)."""

    goal: int | None = None
    near: float = 18.0  # a waypoint counts only this close to the movie
    chunk: int = 2
    width: int = 300
    per_cell: int = 16
    shifts: tuple[int, ...] = (-4, -2, -1, 0, 1, 2, 4)
    chords: tuple[str, ...] = MOVE_CHORDS
    max_frames: int = 520
    door_y: int | None = None  # door touch must match the movie's pose, and height within this
    retries: tuple[tuple[float, int, int], ...] = ()  # looser (near, width, per_cell) to try
    # (trace state, WRAM word address, rise): a node past that state must read at
    # least the room-entry value plus ``rise``. The trace cannot tell that an
    # item was taken (its box freezes the motion), so a path that walks by loses.
    pickups: tuple[tuple[int, int, int], ...] = ()
    stall: int = 160  # frames without progress before the step gives up; a message box takes 400


@dataclass(frozen=True)
class Replay:
    """Play the movie's inputs verbatim from every seed, at a few start offsets."""

    goal: int
    near: float = 5.0
    offsets: tuple[int, ...] = (-3, -2, -1, 0, 1, 2, 3)


@dataclass(frozen=True)
class Finish:
    """Chord beam legs from the seeds to the door, for what the movie cannot show us."""

    legs: tuple[BeamSpec, ...]
    seeds: int = 2
    kept: int = 3


class Seed(NamedTuple):
    blob: bytes
    tau: int  # trace index this state matches
    actions: np.ndarray  # every button row since the room's first frame


# ---------------------------------------------------------------- worker side
_WORKER: dict[str, Any] = {}


def _u16(ram: Any, address: int) -> int:
    return int(ram[address]) | int(ram[address + 1]) << 8


def _wram(env: Any) -> Any:
    ram = getattr(env, "wram", None)
    return env.data.memory.blocks[0x7E0000] if ram is None else ram


def _row_mask(row: np.ndarray) -> int:
    bits = 0
    for i in range(len(row)):
        if row[i]:
            bits |= 1 << i
    return bits


def _live(env: Any) -> tuple[Motion, int, int, int, tuple, tuple, tuple]:
    """(motion, game state, room, energy, shots in flight, animation phase, bombs laid)."""
    ram = _wram(env)
    motion = Motion(
        _u16(ram, 0x0AF6) + _u16(ram, 0x0AF8) / 65536, _u16(ram, 0x0AFA) + _u16(ram, 0x0AFC) / 65536,
        _u16(ram, 0x0B42) + _u16(ram, 0x0B44) / 65536, _u16(ram, 0x0B46) + _u16(ram, 0x0B48) / 65536,
        _signed(_u16(ram, 0x0B2E)) + _u16(ram, 0x0B2C) / 65536, _u16(ram, 0x0B36) & 0xFF,
        _u16(ram, 0x0A1C), _u16(ram, 0x0B3E) >> 8,
    )
    # A shot opens its hatch many frames later, and the animation phase decides
    # which frame a pose change or a dash tick lands on: both keep nodes apart.
    shots = tuple(
        (_u16(ram, 0x0B64 + 2 * i) // 48, _u16(ram, 0x0B78 + 2 * i) // 48)
        for i in range(5) if _u16(ram, 0x0C18 + 2 * i)
    )
    # The chosen weapon decides whether a shot opens a door: keep those nodes apart.
    phase = tuple(_u16(ram, a) for a in (0x0A96, 0x0A94, 0x0B3E, 0x0B40, 0x09D2))
    # Bombs live in the second five projectile slots; a fuse pays off later too.
    bombs = tuple(
        (_u16(ram, 0x0B64 + 2 * i) // 8, _u16(ram, 0x0C7C + 2 * i) // 4)
        for i in range(5, 10) if _u16(ram, 0x0C18 + 2 * i)
    )
    return motion, _u16(ram, 0x0998), _u16(ram, 0x079B), _u16(ram, 0x09C2), shots, phase, bombs


def _step(env: Any, action: np.ndarray) -> None:
    env.em.set_button_mask(action, 0)
    env.em.step()


def _step_fast(env: Any, action: np.ndarray, mask: int | None = None) -> None:
    if mask is not None and hasattr(env.em, "step_mask"):
        env.em.step_mask(mask)
    else:
        env.em.set_button_mask(action, 0)
        env.em.step()


def _build_ctx(ref: TasRoom) -> dict[str, Any]:
    pad_rows = [pad_action(p) for p in ref.pads]
    pad_masks = [_row_mask(r) for r in pad_rows]
    raw_rows = [pad_action(p) for p in ref.raw_pads]
    raw_masks = [_row_mask(r) for r in raw_rows]
    return {
        "ref": ref,
        "pad_rows": pad_rows,
        "pad_masks": pad_masks,
        "raw_rows": raw_rows,
        "raw_masks": raw_masks,
        "chord_cache": {},
    }


def _chord_moves(ctx: dict[str, Any], chords: tuple[str, ...], chunk: int) -> list[tuple[np.ndarray, tuple[int, ...], bytes]]:
    key = (chords, chunk)
    cached = ctx["chord_cache"].get(key)
    if cached is not None:
        return cached
    out = []
    for text in chords:
        cyc = chord_cycle(text)
        arr = np.resize(cyc, (chunk, 12)).astype(np.int8, copy=False)
        masks = tuple(_row_mask(r) for r in arr)
        out.append((arr, masks, arr.tobytes()))
    ctx["chord_cache"][key] = out
    return out


def _expand(job: tuple) -> tuple[int, bytes | None, list[tuple]]:
    """Replay the node's last move from its parent, then try every move once."""
    key, src, last, tau, step, ctx_id, ctx_path, where, dst = job
    env = worker_env()
    ctx = worker_ctx(ctx_id, ctx_path, _build_ctx)
    ref = ctx["ref"]
    em = env.em
    slots = None if where is None else StateSlots.attach(where)
    restore = em.set_state if slots is None else (lambda state: slots.load(env, state))
    restore(src)
    if last is not None:
        for action in last:
            _step_fast(env, action, _row_mask(action))
    if slots is None:
        blob: bytes | None = src if last is None else em.get_state()
        node_state: Any = blob
    else:
        blob = None
        node_state = dst
        slots.copy(src, dst) if last is None else slots.save(env, dst)
    n = len(ref.states)
    pad_rows, pad_masks = ctx["pad_rows"], ctx["pad_masks"]
    moves: list[tuple[np.ndarray, tuple[int, ...], bytes]] = []
    seen: set[bytes] = set()
    for shift in step.shifts:
        if 0 <= tau + shift < n:
            idxs = [min(tau + shift + m, n - 1) for m in range(step.chunk)]
            arr = np.stack([pad_rows[idx] for idx in idxs])
            sig = arr.tobytes()
            if sig not in seen:
                seen.add(sig)
                moves.append((arr, tuple(pad_masks[idx] for idx in idxs), sig))
    for arr, masks, sig in _chord_moves(ctx, step.chords, step.chunk):
        if sig not in seen:
            seen.add(sig)
            moves.append((arr, masks, sig))
    children = []
    for move, masks, _sig in moves:
        restore(node_state)
        door = None
        for m in range(step.chunk):
            _step_fast(env, move[m], masks[m])
            motion, game_state, room, energy, shots, phase, bombs = _live(env)
            if game_state != 8:
                door = m + 1
                break
        if door is not None:
            end = ref.states[-1]
            matched = step.door_y is None or (
                abs(motion.y - end.y) <= step.door_y and (motion.vdir, motion.pose) == (end.vdir, end.pose)
            )
            if game_state in (9, 10, 11) and tau >= n - 40 and matched:
                children.append((move[:door], True, 0, 0.0, None))
            continue
        if room != ref.room or energy == 0:
            continue
        window = range(max(0, tau - 6), min(n, tau + step.chunk + 5))
        best = min(window, key=lambda j: (cost(motion, ref.states[j]) - 0.8 * (j - tau), -j))
        if step.pickups:
            words = _wram(env)
            if any(best >= at and _u16(words, address) < need for at, address, need in step.pickups):
                continue
        node = (
            int(motion.x // 2), int(motion.y // 2), motion.pose, motion.vdir, int(motion.vx * 2),
            int(motion.vy), motion.speed_level, best // 2, shots, int(motion.momentum * 2), phase,
            bombs,
        )
        children.append((move, False, best, cost(motion, ref.states[best]), node))
    return key, blob, children


def _replay_trial(job: tuple[int, bytes, int, int, int, float, int, str]) -> tuple[int, float, np.ndarray] | None:
    """Movie frames from one seed until it matches ``goal``: (seed, cost, buttons).

    A start offset or a lag frame moves the match a few frames either side of the
    movie's own, so the first frame within ``near`` of the goal ends the replay.
    """
    key, blob, tau, offset, goal, near, ctx_id, ctx_path = job
    env = worker_env()
    ctx = worker_ctx(ctx_id, ctx_path, _build_ctx)
    ref, raw_rows, raw_masks = ctx["ref"], ctx["raw_rows"], ctx["raw_masks"]
    env.em.set_state(blob)
    first, last = ref.frames[tau] + offset, ref.frames[goal]
    if first < 0 or first >= last:
        return None
    used, close = [], first
    for frame in range(first, min(last + 8, len(ref.raw_pads))):
        action = raw_rows[frame]
        _step_fast(env, action, raw_masks[frame])
        used.append(action)
        motion, game_state, room, *_ = _live(env)
        if game_state != 8 or room != ref.room:
            return None
        if frame >= last - 8:
            distance = cost(motion, ref.states[goal])
            if distance <= near:
                return key, distance, np.stack(used)
        expected = ref.raw[min(frame + 1, len(ref.raw) - 1)]
        if abs(motion.x - expected.x) + abs(motion.y - expected.y) < 10:
            close = frame
        elif frame - close > 25:
            return None
    return None


# ---------------------------------------------------------------- parent side
def _follow(
    pool: Any, ctx_id: int, ctx_path: str, seeds: list[Seed], ref: TasRoom, step: Follow, backend: str,
) -> tuple[list[tuple], int]:
    """Hits for one step, and the furthest trace index reached.

    A waypoint hit is ``(rank, tau, actions)``; a door hit is ``(frames, actions)``.
    """
    from super_metroid.dev.common import raw_state_size, supports_state_slots

    final = step.goal is None
    empty = np.zeros((0, 12), dtype=np.int8)
    slots = (
        StateSlots.create(raw_state_size(seeds[0].blob), max(len(seeds), step.width, 1))
        if supports_state_slots(backend)
        else None
    )
    hits: list[tuple] = []
    first: int | None = None
    furthest, furthest_at = 0, 0
    try:
        if slots is None:
            frontier: list[tuple[Any, np.ndarray | None, int, np.ndarray]] = [
                (s.blob, None, s.tau, s.actions if len(s.actions) else empty) for s in seeds
            ]
        else:
            frontier = [
                (slots.put(slots.slot(0, i), s.blob), None, s.tau, s.actions if len(s.actions) else empty)
                for i, s in enumerate(seeds)
            ]
        for depth in range(step.max_frames // step.chunk):
            bank = (depth + 1) % 2
            where = None if slots is None else slots.path
            jobs = [
                (i, src, move, tau, step, ctx_id, ctx_path, where, None if slots is None else slots.slot(bank, i))
                for i, (src, move, tau, _) in enumerate(frontier)
            ]
            candidates = []
            for i, blob, children in pool.map(_expand, jobs, chunksize=1):
                path = frontier[i][3]
                state = blob if slots is None else slots.slot(bank, i)
                for move, door, tau, distance, node in children:
                    actions = np.concatenate([path, move])
                    if door:
                        if final:
                            hits.append((len(actions), actions))
                            first = depth if first is None else first
                        continue
                    if not final and tau >= step.goal and distance <= step.near:
                        hits.append((len(actions) + 1.5 * distance, tau, actions))
                        first = depth if first is None else first
                    candidates.append((tau - min(distance, 150) / 4, node, state, move, tau, actions))
            extra = 24 if final else 14
            if first is not None and (depth - first) * step.chunk >= extra:
                break
            if not candidates:
                break
            candidates.sort(key=lambda c: -c[0])
            reach = max(c[4] for c in candidates)
            if reach > furthest:
                furthest, furthest_at = reach, depth
            elif (depth - furthest_at) * step.chunk > step.stall and first is None:
                break
            if os.environ.get("TAS_DEBUG") and depth % 20 == 0:
                top = max(candidates, key=lambda c: c[4])
                print(f"  follow depth {depth} reach {reach}/{len(ref.states)} best node xy="
                      f"({top[1][0] * 2},{top[1][1] * 2}) pose {top[1][2]} tau {top[4]} n={len(candidates)}", flush=True)
            frontier, used, cells = [], set(), {}
            for _, node, state, move, tau, actions in candidates:
                if node in used:
                    continue
                cell = (node[0] // 4, node[1] // 4, node[7] // 4, node[8], node[6])
                if cells.get(cell, 0) >= step.per_cell:
                    continue
                used.add(node)
                cells[cell] = cells.get(cell, 0) + 1
                frontier.append((state, move, tau, actions))
                if len(frontier) >= step.width:
                    break
    finally:
        if slots is not None:
            slots.close()
    hits.sort(key=lambda h: h[0])
    if not final and len(hits) > 1:
        # Keep the best-ranked path per (tau, action-tail) so _seeds_from does
        # not re-materialize hundreds of near-duplicate paths from frame 0.
        dedup: list[tuple] = []
        seen_hits: set[tuple[int, int, bytes]] = set()
        for hit in hits:
            tau, acts = hit[1], hit[2]
            sig = (tau, len(acts), acts[-4:].tobytes())
            if sig in seen_hits:
                continue
            seen_hits.add(sig)
            dedup.append(hit)
        hits = dedup
    return hits, furthest


def _materialize(env: Any, blob: bytes, actions: np.ndarray) -> tuple[bytes, tuple]:
    env.em.set_state(blob)
    for action in actions:
        _step(env, action)
    return env.em.get_state(), _live(env)


def _seeds_from(env: Any, start: bytes, hits: list[tuple], limit: int = 32) -> list[Seed]:
    seeds: list[Seed] = []
    seen: set[tuple] = set()
    # ``hits`` is already sorted by best rank; cap the scan so a wide waypoint
    # step does not replay hundreds of near-duplicate tails on the parent env.
    for _, tau, actions in hits[: max(limit * 3, 96)]:
        blob, live = _materialize(env, start, actions)
        motion, phase = live[0], live[5]
        key = (int(motion.x * 2), int(motion.y * 2), motion.pose, int(motion.vy * 4),
               motion.speed_level, tau, phase, int(motion.momentum * 4), live[6])
        if key in seen:
            continue
        seen.add(key)
        seeds.append(Seed(blob, tau, actions))
        if len(seeds) >= limit:
            break
    return seeds


def _replay(
    pool: Any, ctx_id: int, ctx_path: str, env: Any, seeds: list[Seed], step: Replay, limit: int = 32,
) -> list[Seed]:
    jobs = [
        (i, s.blob, s.tau, offset, step.goal, step.near, ctx_id, ctx_path)
        for i, s in enumerate(seeds) for offset in step.offsets if s.tau < step.goal
    ]
    found = [r for r in pool.map(_replay_trial, jobs) if r is not None]
    found.sort(key=lambda r: len(seeds[r[0]].actions) + len(r[2]) + r[1])
    out = []
    for i, _, used in found[:limit]:
        blob, _live_state = _materialize(env, seeds[i].blob, used)
        out.append(Seed(blob, step.goal, np.concatenate([seeds[i].actions, used])))
    return out


def _finish(env: Any, seeds: list[Seed], step: Finish, label: str) -> list[tuple]:
    """Chain the chord legs, keeping a few distinct states between legs."""
    frontier = [(s.blob, s.actions) for s in seeds[: step.seeds]]
    for number, spec in enumerate(step.legs, start=1):
        found = []
        for blob, actions in frontier:
            for hit in beam_search(blob, spec, keep=24):
                found.append((len(actions) + hit.frames, -hit.features["spd"], blob, actions, hit))
        if not found:
            raise TimeoutError(f"{label}: finish leg {number} found no route")
        found.sort(key=lambda f: (f[0], f[1]))
        print(f"[{label}] finish leg {number}: {found[0][0]}f", flush=True)
        if number == len(step.legs):
            return [(frames, np.concatenate([actions, hit.actions])) for frames, _, _, actions, hit in found]
        frontier, seen = [], set()
        for _, _, blob, actions, hit in found:
            key = (round(hit.features["x"] / 3), round(hit.features["y"] / 3), hit.features["pose"])
            if key in seen:
                continue
            seen.add(key)
            state, _live_state = _materialize(env, blob, hit.actions)
            frontier.append((state, np.concatenate([actions, hit.actions])))
            if len(frontier) >= step.kept:
                break
    raise ValueError("Finish needs at least one leg")


def _entry_gap(motion: Motion, want: Motion) -> float:
    """How far the next room's entry is from the movie's; pose decides what follows."""
    return (
        abs(motion.x - want.x) + abs(motion.y - want.y) + 3 * abs(motion.vx - want.vx)
        + 3 * abs(motion.vy - want.vy) + (6 if motion.vdir != want.vdir else 0)
        + (30 if motion.pose != want.pose else 0)
    )


def _through_door(env: Any, start: bytes, actions: np.ndarray, ref: TasRoom, dest: int) -> tuple | None:
    """(frames to control in ``dest``, entry gap, all buttons) or None if it never settles."""
    env.em.set_state(start)
    for action in actions:
        _step(env, action)
    idle = chord("-")
    tail: list[np.ndarray] = []
    for k in range(420):
        motion, game_state, room, *_ = _live(env)
        if game_state == 8 and room == dest:
            buttons = np.concatenate([actions, np.stack(tail)]) if tail else actions
            return len(buttons), _entry_gap(motion, ref.entry), buttons
        action = pad_action(ref.tail[k]) if k < len(ref.tail) else idle
        _step(env, action)
        tail.append(action)
    return None


def play_tas_room(
    session: ControllerSession, ref: TasRoom, steps: Sequence[Follow | Replay | Finish],
    *, dest: int, label: str, jobs: int = 0, gap_weight: float = 2.0, join: int = 0,
    door_limit: int = 400, accept: Callable[[Any], bool] | None = None,
) -> SimpleNamespace:
    """Run the room's steps from the live frame and play the best way into ``dest``.

    ``gap_weight`` trades settle frames for an entry like the movie's; set it to
    zero when the next room does not follow the movie. ``join`` starts at the
    closest of that many opening trace entries, for a leg that begins mid-room.
    """
    from super_metroid.dev.common import SearchEnvFactory, env_rom_path, rollout_jobs, state_backend

    env = getattr(session, "env", None)
    if env is None:
        raise RuntimeError(f"{label}: TAS follow needs a session with an emulator (.env)")
    if session.state.room_id != ref.room:
        raise RuntimeError(f"{label}: needs room 0x{ref.room:04X}, in 0x{session.state.room_id:04X}")
    if not steps or not (isinstance(steps[-1], Finish) or getattr(steps[-1], "goal", 0) is None):
        raise ValueError(f"{label}: the last step must go through the door")
    start = env.em.get_state()
    backend = state_backend(start)
    env.data.update_ram()
    entry_words = _wram(env)
    steps = [
        replace(step, pickups=tuple((at, address, _u16(entry_words, address) + rise)
                                    for at, address, rise in step.pickups))
        if isinstance(step, Follow) and step.pickups else step
        for step in steps
    ]
    tau = 0
    if join:
        env.data.update_ram()
        motion = _live(env)[0]
        tau = min(range(min(join, len(ref.states))), key=lambda j: cost(motion, ref.states[j]))
    seeds = [Seed(start, tau, np.zeros((0, 12), dtype=np.int8))]
    doors: list[tuple] = []
    from super_metroid.dev.common import supports_skip_dsp

    n_jobs = rollout_jobs(backend, jobs)
    skip_dsp = supports_skip_dsp(backend)
    rom_path = env_rom_path(env)
    pool_key = (backend, skip_dsp) if rom_path is None else (backend, skip_dsp, rom_path)
    pool, owned = get_pool(
        pool_key,
        n_jobs,
        SearchEnvFactory(backend, skip_dsp=skip_dsp, rom_path=rom_path),
    )
    try:
        with SearchContext(ref) as (ctx_id, ctx_path):
            for number, step in enumerate(steps, start=1):
                if isinstance(step, Finish):
                    doors = _finish(env, seeds, step, label)
                    continue
                if isinstance(step, Replay):
                    seeds = _replay(pool, ctx_id, ctx_path, env, seeds, step)
                    if not seeds:
                        raise TimeoutError(f"{label}: step {number} replay to {step.goal} lost the movie")
                    print(f"[{label}] step {number} replay to {step.goal}: "
                          f"{len(seeds[0].actions)}f", flush=True)
                    continue
                hits, furthest = _follow(pool, ctx_id, ctx_path, seeds, ref, step, backend)
                for near, width, per_cell in step.retries:
                    if hits:
                        break
                    looser = Follow(**{**step.__dict__, "near": near, "width": width, "per_cell": per_cell})
                    hits, furthest = _follow(pool, ctx_id, ctx_path, seeds, ref, looser, backend)
                if not hits:
                    raise TimeoutError(
                        f"{label}: step {number} to {step.goal} stalled at {furthest}/{len(ref.states)}"
                    )
                if step.goal is None:
                    doors = hits
                    continue
                seeds = _seeds_from(env, start, hits)
                print(f"[{label}] step {number} follow to {step.goal}: {len(seeds[0].actions)}f", flush=True)
        best: tuple | None = None
        for _, actions in doors[:door_limit]:
            got = _through_door(env, start, actions, ref, dest)
            if got is None:
                continue
            if accept is not None:
                env.data.update_ram()
                if not accept(env):
                    continue
            if best is None or got[0] + gap_weight * got[1] < best[0] + gap_weight * best[1]:
                best = got
    finally:
        if owned:
            pool.close()
            pool.join()
        env.em.set_state(start)
        env.data.update_ram()
    if best is None:
        raise TimeoutError(f"{label}: no door hit settled in 0x{dest:04X}")
    frames, gap, buttons = best
    for action in buttons:
        session.step(action, label)
    if session.state.room_id != dest:
        raise RuntimeError(f"{label}: replay left the plan: {session.state}")
    print(f"[{label}] settled at {frames}f, next entry gap {gap:.1f}", flush=True)
    return SimpleNamespace(frames=frames, entry_gap=gap)
