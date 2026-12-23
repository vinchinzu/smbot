"""Squeeze frames out of a room tape by parallel hill climbing on rollouts.

A skill's search works in chunks of held buttons, so its winner carries a
frame or two of slack at every turn, jump and landing. :func:`squeeze` starts
from any tape that clears the room from a live snapshot and mutates it frame
by frame (cut, shift an edge, toggle, arm-pump). A mutant replaces the tape
when it settles in the exit room no later, with every resource at least as
high and the same items, and the next room's banked tape still clears from the
new exit. Equal-time mutants are kept, so the search can drift off a plateau.

The guard on the next room prices the exit pose: frames are counted through
that room's settle, so a fast door that costs the next room more never wins.

Rollouts only: nothing here writes RAM or touches the recording session.
Results depend on the entry, so squeeze again after an upstream change.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from retro_harness.fastcore import STEP_STOP_DEAD, STEP_STOP_GS
from retro_harness.fastcore.pool import SearchContext, get_pool, worker_ctx, worker_env

# Hidden state that also crosses a door: held buttons, RNG, animation frame and timer, cooldown, charge, flash.
_HIDDEN = (0x008B, 0x05E5, 0x0A94, 0x0A96, 0x0A9A, 0x0A9C, 0x0CCC, 0x0CD0, 0x0B2C, 0x0B2E, 0x0B36, 0x18A8)
_WEIGHTS = (1 << np.arange(12)).astype(np.uint16)
_UD, _LR, _ALL = 0x030, 0x0C0, 0xFFF
_EDGE_BITS = (0, 4, 5, 6, 7, 8, 9, 10, 11)  # B, D-pad, A, X, L, R; never Y/Select/Start
_TIE_RATE = 0.12  # share of same-frame doors with a new exit pose worth a full guard replay
_STRAY_EVERY, _STRAY_PX = 20, 28  # a mutant this far off the incumbent's path has missed something: drop it
_SNAP = 12  # frames between snapshots along the incumbent
_RESOURCES = (0x09C2, 0x09D6, 0x09C6, 0x09CA, 0x09CE)  # energy, reserve, missiles, supers, power bombs
# Items, beams, capacities, selected item: a mutant must leave these unchanged.
_FIXED = (0x09A2, 0x09A4, 0x09A6, 0x09A8, 0x09C4, 0x09C8, 0x09CC, 0x09D0, 0x09D2, 0x09D4)
_EVENTS = (0x7ED820, 0x7ED900)  # event, boss, item and door bits
# Position, pose, momentum, speed counter: an exit equal in these needs no new guard run.
_KINEMATICS = (0x0AF6, 0x0AF8, 0x0AFA, 0x0AFC, 0x0A1C, 0x0A1E, 0x0B42, 0x0B44, 0x0B46, 0x0B48, 0x0B3C, 0x0B3E, 0x0A68)


def to_masks(actions: np.ndarray) -> np.ndarray:
    """SNES-12 rows -> one button word per frame."""
    return (np.asarray(actions, dtype=np.uint16) @ _WEIGHTS).astype(np.uint16)


def to_actions(masks: np.ndarray) -> np.ndarray:
    return ((masks[:, None] >> np.arange(12)) & 1).astype(np.int8)


@dataclass(frozen=True)
class Exit:
    frames: int
    door: int
    resources: tuple[int, ...]
    fixed: tuple[int, ...]
    events: bytes
    kinematics: tuple[int, ...]


@dataclass
class SqueezeResult:
    actions: np.ndarray
    before: int
    after: int
    follow: int | None
    rollouts: int
    history: list[int] = field(default_factory=list)


def _u16(env: Any, addr: int) -> int:
    return env.wram[addr] | env.wram[addr + 1] << 8


def _strayed(env: Any, path: np.ndarray, f: int) -> bool:
    near = path[max(0, f - 3):f + 40]
    if not len(near):
        return False
    here = np.array((_u16(env, 0x0AF6), _u16(env, 0x0AFA)))
    return int(np.abs(near - here).sum(axis=1).min()) > _STRAY_PX


def _run(env: Any, masks: np.ndarray, at: int, dest: int, door_cap: int, cap: int,
         at_door: Any = None, path: np.ndarray | None = None) -> tuple[int, int] | None:
    """Play ``masks`` from frame ``at``: ``(settle, door)`` frames in ``dest``, or None if late or dead.

    ``at_door(frame)`` may stop the replay as the last room fades out, by returning False.
    ``path`` is the incumbent's ``(x, y)`` per frame: a replay that strays from it is dropped early.
    """
    em, n = env.em, len(masks)
    f, door = at, -1
    while f < cap:
        if _u16(env, 0x0998) == 8 and _u16(env, 0x079B) != dest:
            if f >= min(door_cap, n):
                return None
            stop = min(door_cap, n)
            span = stop - f if path is None else min(stop - f, _STRAY_EVERY)
            status, ran, _ = em.step_until_u16(masks.ctypes.data + 2 * f, n - f, span, STEP_STOP_GS | STEP_STOP_DEAD)
            f += ran
            if _u16(env, 0x0998) == 8:
                if status or f >= stop or _strayed(env, path, f):
                    return None  # dead, no door in time, or off the path
                continue
            door = f
            if at_door is not None and _u16(env, 0x0998) in (9, 10, 11) and not at_door(f):
                return None
        else:
            em.step_mask(int(masks[f]) if f < n else 0)
            f += 1
        if _u16(env, 0x0998) == 8 and _u16(env, 0x079B) == dest and not _u16(env, 0x0795):
            return f, door
    return None


def _event_bits(env: Any) -> bytes:
    lo, hi = (a - 0x7E0000 for a in _EVENTS)
    return bytes(env.wram[lo:hi])


def _exit(env: Any, frames: int, door: int) -> Exit:
    return Exit(frames, door, tuple(_u16(env, a) for a in _RESOURCES), tuple(_u16(env, a) for a in _FIXED),
                _event_bits(env), tuple(_u16(env, a) for a in _KINEMATICS))


def _acceptable(got: Exit, floor: Exit) -> bool:
    return (got.fixed == floor.fixed and got.events == floor.events
            and all(a >= b for a, b in zip(got.resources, floor.resources)))


def _door_key(env: Any) -> tuple[int, ...]:
    """What carries through a door: kinematics and resources. Equal keys on one frame settle alike."""
    return tuple(_u16(env, a) for a in _KINEMATICS + _HIDDEN + _RESOURCES + _FIXED)


def _same_stance(got: Exit, base: Exit) -> bool:
    """Without a guard tape: same height and pose, no slower, same speed-boost count and spark."""
    a, b = got.kinematics, base.kinematics
    return a[2] == b[2] and a[4] == b[4] and a[6] >= b[6] and a[11] == b[11] and (not b[12] or a[12] >= b[12])


def _follow(env: Any, guard: tuple[np.ndarray, int, Exit] | None) -> int | None:
    """Frames the next room's tape needs from the live exit, or None when it breaks."""
    if guard is None:
        return 0
    masks, dest, floor = guard
    cap = len(masks) + 8
    done = _run(env, masks, 0, dest, cap, cap)
    return done[0] if done is not None and _acceptable(_exit(env, *done), floor) else None


def mutate(masks: np.ndarray, rng: np.random.Generator, last: int) -> np.ndarray:
    """One to three random edits before frame ``last``; never an opposing D-pad pair."""
    m = masks.copy()
    for _ in range(1 + int(rng.integers(0, 3))):
        kind, i = int(rng.integers(0, 8)), int(rng.integers(0, max(1, min(last, len(m)))))
        bit = 1 << int(rng.choice(_EDGE_BITS))
        if kind <= 2:
            m = np.delete(m, slice(i, i + int(rng.integers(1, 4))))
        elif kind == 3:
            m = np.insert(m, i, m[i])
        elif kind == 4:
            edges = np.flatnonzero((m[1:last] ^ m[:max(0, min(last, len(m)) - 1)]) & bit) + 1
            if len(edges):
                j, w = int(rng.choice(edges)), int(rng.integers(1, 5))
                span, value = (slice(j, j + w), m[j - 1]) if rng.random() < 0.5 else (slice(max(0, j - w), j), m[j])
                m[span] = (m[span] & (_ALL ^ bit)) | (value & bit)
        elif kind == 5:
            m[i:i + int(rng.integers(1, 12))] ^= bit
        elif kind == 6:
            w, shoulder = int(rng.integers(4, 60)), 1 << int(rng.integers(10, 12))
            m[i:i + w] &= _ALL ^ shoulder
            m[i + int(rng.integers(0, 2)):i + w:2] |= shoulder
        else:
            m[i:i + int(rng.integers(1, 6))] = m[max(0, i - 1)]
    m[(m & _UD) == _UD] &= _ALL ^ _UD
    m[(m & _LR) == _LR] &= _ALL ^ _LR
    return m


def _climb(job: tuple) -> tuple[int, int, np.ndarray, int]:
    """One island: ``(settle + follow, settle, tape, rollouts)`` after ``secs``."""
    ctx_id, ctx_path, cur, seed, secs = job
    ctx = worker_ctx(ctx_id, ctx_path)
    env, em = worker_env(), worker_env().em
    start, dest, floor, guard = ctx["start"], ctx["dest"], ctx["floor"], ctx["guard"]
    rng = np.random.default_rng(seed)
    snaps: list[bytes] = [start]
    path = np.zeros((0, 2), dtype=np.int64)
    key: tuple[int, ...] = ()
    same = False  # the candidate reached the incumbent's door state on its frame

    def at_door(frame: int) -> bool:
        nonlocal same, seen
        seen = _door_key(env)
        same = frame == best.door and seen == key
        return not same and (frame < best.door or rng.random() < _TIE_RATE)

    seen: tuple[int, ...] = ()

    def resnap(tape: np.ndarray, first: int, door: int) -> None:
        nonlocal path
        del snaps[first // _SNAP + 1:]
        em.set_state(snaps[-1])
        f = (len(snaps) - 1) * _SNAP
        spots = []
        while f < door:
            if f and f % _SNAP == 0 and f // _SNAP == len(snaps):
                snaps.append(em.get_fast_state())
            spots.append((_u16(env, 0x0AF6), _u16(env, 0x0AFA)))
            em.step_mask(int(tape[f]))
            f += 1
        path = np.concatenate([path[: f - len(spots)], np.array(spots, dtype=np.int64).reshape(-1, 2)])

    em.set_state(start)
    def first_key(_frame: int) -> bool:
        nonlocal key
        key = _door_key(env)
        return True

    done = _run(env, cur, 0, dest, len(cur) + 1, len(cur) + 60, first_key)
    if done is None:
        raise RuntimeError("squeeze: incumbent does not settle on the search core")
    best = _exit(env, *done)
    ahead = _follow(env, guard)
    if ahead is None:
        raise RuntimeError("squeeze: guard does not clear from the incumbent exit")
    resnap(cur, 0, best.door)
    proven = (best.frames + ahead, best.frames, cur)
    end, rollouts = time.monotonic() + secs, 0
    while time.monotonic() < end:
        cand = mutate(cur, rng, best.door)
        n = min(len(cand), len(cur))
        diff = np.flatnonzero(cand[:n] != cur[:n])
        first = int(diff[0]) if len(diff) else n
        if first >= best.door:
            continue
        rollouts += 1
        at = min(first // _SNAP, len(snaps) - 1)
        em.set_state(snaps[at])
        total = best.frames + ahead
        same = False
        done = _run(env, cand, at * _SNAP, dest, best.door + 2, best.frames + 4, at_door, path)
        if same and _event_bits(env) == best.events:
            # Same door state on the same frame: keep the drift without replaying the door.
            cur = np.concatenate([cand[: best.door], cur[best.door:]])
            resnap(cur, first, best.door)
            continue
        if done is None:
            continue
        got = _exit(env, *done)
        if not _acceptable(got, floor):
            continue
        if guard is None and not _same_stance(got, floor):
            continue
        tail = _follow(env, guard)
        if tail is None or got.frames + tail > total:
            continue
        cur = cand[: got.frames] if len(cand) >= got.frames else np.pad(cand, (0, got.frames - len(cand)))
        best, ahead, key = got, tail, seen
        proven = (best.frames + ahead, best.frames, cur)
        resnap(cur, first, best.door)
    # Ties were kept on their door state alone. Replay the lot; if one leaked, return the last guarded tape.
    em.set_state(start)
    done = _run(env, cur, 0, dest, len(cur) + 1, best.frames)
    if done is not None and done[0] == best.frames and _acceptable(_exit(env, *done), floor):
        tail = _follow(env, guard)
        if tail is not None and tail <= ahead:
            proven = (best.frames + tail, best.frames, cur)
    return *proven, rollouts


def _probe(env: Any, start: bytes, masks: np.ndarray, dest: int) -> Exit | None:
    env.em.set_state(start)
    done = _run(env, masks, 0, dest, len(masks) + 1, len(masks) + 60)
    return None if done is None or done[1] < 0 else _exit(env, *done)


def _prepare(job: tuple) -> tuple[Exit | None, tuple[np.ndarray, int, Exit] | None]:
    """Worker: the incumbent's exit, and the next-room guard if its tape clears from there."""
    start, masks, dest, follow, follow_dest = job
    env = worker_env()
    base = _probe(env, start, masks, dest)
    # A mid-room split continues past door settle in ``dest``; do not truncate it at the door.
    if base is None or base.frames < len(masks) - 2:
        return None, None
    if follow is None:
        return base, None
    cap = len(follow) + 8
    done = _run(env, follow, 0, follow_dest, cap, cap)
    return base, None if done is None else (follow, follow_dest, _exit(env, *done))


def squeeze(start: bytes, actions: np.ndarray, dest: int, *, follow: np.ndarray | None = None,
            follow_dest: int | None = None, round_secs: float = 5.0, max_rounds: int = 12, patience: int = 2,
            jobs: int = 28, seed: int = 0) -> SqueezeResult | None:
    """Shorten ``actions`` from ``start`` into room ``dest``; None if the tape does not settle there.

    ``follow`` is a tape for the next room, into ``follow_dest``. When it clears
    from the incumbent exit it guards every accepted mutant; when it does not
    (its room is RNG-bound), the exit must keep the incumbent's pose and speed.
    Rounds run every island from the best tape so far and stop after
    ``patience`` rounds without a gain.
    """
    from super_metroid.dev.common import SearchEnvFactory

    masks = np.ascontiguousarray(to_masks(actions))
    pool, owned = get_pool(("squeeze", "snes9x"), jobs, SearchEnvFactory("snes9x", skip_dsp=True))
    try:
        ahead = None if follow is None else np.ascontiguousarray(to_masks(follow))
        base, guard = pool.apply(_prepare, ((start, masks, dest, ahead, follow_dest),))
        if base is None:
            return None
        best, best_total, rollouts, history, stale = masks, None, 0, [], 0
        with SearchContext({"start": start, "dest": dest, "floor": base, "guard": guard}) as (ctx_id, path):
            for rnd in range(max_rounds):
                out = pool.map(_climb, [(ctx_id, path, best, (seed, rnd, j), round_secs) for j in range(jobs)],
                               chunksize=1)
                rollouts += sum(o[3] for o in out)
                total, frames, tape, _ = min(out, key=lambda o: o[:2])
                stale = stale + 1 if best_total is not None and total >= best_total else 0
                best, best_total = np.ascontiguousarray(tape), total
                history.append(frames)
                if stale >= patience:
                    break
        return SqueezeResult(to_actions(best), base.frames, len(best),
                             None if guard is None else best_total - len(best), rollouts, history)
    finally:
        if owned:
            pool.terminate()


__all__ = ["SqueezeResult", "mutate", "squeeze", "to_actions", "to_masks"]
