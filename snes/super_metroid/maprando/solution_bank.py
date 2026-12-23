"""Cross-seed bank of cleared room steps, keyed by room geometry rather than by seed.

Every Map Rando seed uses the same rooms, so inputs that crossed a room once are a cheap
first guess the next time any seed needs that crossing. The bank sits between the
no-search controller and beam search in ``runner.navigate_in_room``:

    controller -> bank replay -> (bank prefix + controller) -> beam search -> store

A stored solution is never trusted. Each replay is a rollout from the live snapshot,
joined at the donor frame that best matches Samus's current pose and position, and only a
rollout that really reaches the goal is committed. The commit goes through
``session.step``, so a tape holds ordinary controller inputs and nothing else.

One SQLite file (WAL) serves every solver lane on the machine at once.
``python -m super_metroid.maprando.gym`` fills it, imports tapes into it and prints its size.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from hashlib import sha256
import json
import math
from pathlib import Path
import sqlite3
import time
from typing import Any
import zlib

import numpy as np

from super_metroid import ram
from super_metroid.maprando import reactive_nav

DEFAULT_BANK_PATH = Path(__file__).resolve().parents[1] / "recordings" / "maprando_bank" / "solutions.sqlite"

#: Items that change how a given input sequence moves Samus.
MOVEMENT_ITEMS = (
    ram.MORPH_BALL_MASK | ram.BOMBS_MASK | ram.SPRING_BALL_MASK | ram.HI_JUMP_MASK
    | ram.SPACE_JUMP_MASK | ram.SPEED_BOOSTER_MASK | ram.GRAVITY_MASK | ram.SCREW_ATTACK_MASK
    | ram.VARIA_MASK
)

_TRACE_COLS = 6  # x, y, pose, velocity_x, velocity_y, controllable-in-room
_WAITS = (0, 1, 2, 3, 5, 8, 13, 21)
_MAX_JOIN_FRAME = 400
_JOIN_REACH_PX = 64  # a donor that entered by another door cannot be joined
_JOINS_PER_DONOR = 6
_DRIFT_PX = 96
_DRIFT_CHECKS = 15
_PER_LOADOUT_CAP = 12
_MAX_DONORS = 6

_SCHEMA = """
CREATE TABLE IF NOT EXISTS solutions (
    id INTEGER PRIMARY KEY,
    digest TEXT NOT NULL UNIQUE,
    room INTEGER NOT NULL, kind TEXT NOT NULL, tx INTEGER NOT NULL, ty INTEGER NOT NULL,
    items INTEGER NOT NULL, beams INTEGER NOT NULL,
    entry_x INTEGER NOT NULL, entry_y INTEGER NOT NULL, entry_pose INTEGER NOT NULL,
    frames INTEGER NOT NULL, exit_ptr INTEGER NOT NULL,
    energy_lost INTEGER NOT NULL, ammo_used TEXT NOT NULL,
    tier TEXT NOT NULL, origin TEXT NOT NULL,
    tries INTEGER NOT NULL DEFAULT 0, hits INTEGER NOT NULL DEFAULT 0,
    actions BLOB NOT NULL, trace BLOB NOT NULL
);
CREATE INDEX IF NOT EXISTS solutions_edge ON solutions (room, kind, tx, ty);
"""


@dataclass(frozen=True)
class EdgeKey:
    """One crossing goal: a room plus the tile of the door, item or waypoint aimed for."""

    room_id: int
    kind: str
    tx: int
    ty: int

    @classmethod
    def of(cls, room_id: int, kind: str, target_px: tuple[int, int]) -> EdgeKey:
        return cls(int(room_id), str(kind), int(target_px[0]) // 16, int(target_px[1]) // 16)


@dataclass(frozen=True)
class Solution:
    """Inputs that cleared one edge, with Samus's position before each input."""

    edge: EdgeKey
    items: int
    beams: int
    actions: np.ndarray  # (n, 12) uint8
    trace: np.ndarray  # (n + 1, 6) int32
    exit_ptr: int
    energy_lost: int = 0
    ammo_used: tuple[int, int, int] = (0, 0, 0)
    tier: str = ""
    origin: str = ""
    row_id: int = 0

    @property
    def digest(self) -> str:
        h = sha256(repr(self.edge).encode())
        h.update(self.actions.astype(np.uint8).tobytes())
        h.update(self.trace[0].astype(np.int32).tobytes())
        return h.hexdigest()


@dataclass
class BankAttempt:
    """What trying the bank did. ``ok`` means the session now stands at the goal."""

    ok: bool = False
    frames: int = 0
    donors: int = 0
    trials: int = 0
    simulated_frames: int = 0
    wall_s: float = 0.0
    how: str = ""
    row_id: int = 0
    last_in_room_px: tuple[int, int] | None = None
    best_prefix_actions: tuple[np.ndarray, ...] = ()
    best_donor_guide_px: tuple[tuple[int, int], ...] = ()
    best_prefix_progress: float = 0.0
    best_donor_row_id: int = 0

    def to_meta(self) -> dict[str, Any]:
        meta: dict[str, Any] = {
            "ok": self.ok, "how": self.how, "donors": self.donors, "trials": self.trials,
            "simulated_frames": self.simulated_frames, "wall_s": round(self.wall_s, 3),
        }
        if self.best_prefix_progress > 0.0:
            meta["best_prefix_progress"] = round(self.best_prefix_progress, 3)
        if self.best_donor_guide_px:
            meta["donor_guide_points"] = len(self.best_donor_guide_px)
        return meta


def sample_donor_guide(
    trace: np.ndarray,
    start_idx: int,
    target_px: tuple[int, int],
    *,
    step_px: float = 28.0,
    max_points: int = 48,
) -> tuple[tuple[int, int], ...]:
    """Sample remaining in-room ``(x, y)`` positions from a donor trace into a guide polyline."""
    if len(trace) == 0:
        return ()
    idx0 = max(0, min(int(start_idx), len(trace) - 1))
    raw: list[tuple[int, int]] = []
    for row in trace[idx0:]:
        if int(row[5]) == 0:
            if raw:
                break
            continue
        raw.append((int(row[0]), int(row[1])))
    if not raw:
        return ()
    sampled: list[tuple[int, int]] = [raw[0]]
    min_step = max(8.0, float(step_px))
    for pt in raw[1:]:
        if math.hypot(pt[0] - sampled[-1][0], pt[1] - sampled[-1][1]) >= min_step:
            sampled.append(pt)
    if sampled[-1] != raw[-1]:
        sampled.append(raw[-1])
    tgt = (int(target_px[0]), int(target_px[1]))
    if math.hypot(tgt[0] - sampled[-1][0], tgt[1] - sampled[-1][1]) > 16.0:
        sampled.append(tgt)
    if len(sampled) < 2:
        sampled.append(tgt)
    if len(sampled) > max_points:
        keep_idx = np.linspace(0, len(sampled) - 1, max_points, dtype=int)
        dedup: list[tuple[int, int]] = []
        for i in keep_idx:
            p = sampled[int(i)]
            if not dedup or dedup[-1] != p:
                dedup.append(p)
        if dedup[-1] != sampled[-1]:
            dedup.append(sampled[-1])
        sampled = dedup
    return tuple(sampled)


@dataclass
class _Trial:
    actions: list[np.ndarray]
    ok: bool
    frames: int
    energy_lost: int
    on_track: int  # inputs played before the rollout left the donor's path


@dataclass(frozen=True)
class _Goal:
    edge: EdgeKey
    target_px: tuple[int, int]
    item_base: Any = None
    region_radius_px: float = 28.0


def pack_actions(actions: np.ndarray) -> bytes:
    arr = np.asarray(actions, dtype=np.uint16).reshape(-1, 12)
    return zlib.compress((arr << np.arange(12, dtype=np.uint16)).sum(axis=1).astype("<u2").tobytes(), 6)


def unpack_actions(blob: bytes) -> np.ndarray:
    words = np.frombuffer(zlib.decompress(blob), dtype="<u2")
    return ((words[:, None] >> np.arange(12)) & 1).astype(np.uint8)


def _pack_trace(trace: np.ndarray) -> bytes:
    arr = np.asarray(trace, dtype="<i4").reshape(-1, _TRACE_COLS)
    return zlib.compress(np.diff(arr, axis=0, prepend=np.zeros((1, _TRACE_COLS), dtype="<i4")).tobytes(), 6)


def _unpack_trace(blob: bytes) -> np.ndarray:
    return np.cumsum(np.frombuffer(zlib.decompress(blob), dtype="<i4").reshape(-1, _TRACE_COLS), axis=0)


def _signed(value: int) -> int:
    return value - 0x10000 if value & 0x8000 else value


def _sample(env: Any, room_id: int) -> tuple[int, int, int, int, int, int]:
    r = ram.read_wram_u16
    return (
        r(env, ram.ADDR_SAMUS_X), r(env, ram.ADDR_SAMUS_Y), r(env, ram.ADDR_SAMUS_POSE),
        _signed(r(env, ram.ADDR_VELOCITY_X)), _signed(r(env, ram.ADDR_VELOCITY_Y)),
        int(r(env, ram.ADDR_ROOM_ID) == room_id and r(env, ram.ADDR_GAME_STATE) == ram.GS_ORDINARY),
    )


def _ammo(env: Any) -> tuple[int, int, int]:
    r = ram.read_wram_u16
    return r(env, ram.ADDR_MISSILES), r(env, ram.ADDR_SUPER_MISSILES), r(env, ram.ADDR_POWER_BOMBS)


def _energy(env: Any) -> int:
    return ram.read_wram_u16(env, ram.ADDR_HEALTH) + ram.read_wram_u16(env, ram.ADDR_RESERVE_HEALTH)


def capture_solution(
    env: Any, start: bytes, actions: Sequence[np.ndarray], edge: EdgeKey, *, tier: str = "", origin: str = "",
) -> Solution:
    """Replay ``actions`` from ``start`` to trace them, then put the emulator back where it was."""
    resume = env.em.get_state()
    try:
        env.em.set_state(start)
        items = ram.read_wram_u16(env, ram.ADDR_EQUIPPED_ITEMS)
        beams = ram.read_wram_u16(env, ram.ADDR_EQUIPPED_BEAMS)
        hp, ammo = _energy(env), _ammo(env)
        trace = [_sample(env, edge.room_id)]
        for act in actions:
            env.step(act)
            trace.append(_sample(env, edge.room_id))
        used = tuple(max(0, a - b) for a, b in zip(ammo, _ammo(env)))
        return Solution(
            edge=edge, items=items, beams=beams,
            actions=np.asarray(actions, dtype=np.uint8).reshape(-1, 12),
            trace=np.asarray(trace, dtype=np.int32),
            exit_ptr=ram.read_wram_u16(env, ram.ADDR_DOOR_DEF_PTR) if edge.kind == "door" else 0,
            energy_lost=max(0, hp - _energy(env)), ammo_used=used, tier=tier, origin=origin,  # type: ignore[arg-type]
        )
    finally:
        env.em.set_state(resume)


class SolutionBank:
    """SQLite store of :class:`Solution` rows, safe for many solver processes."""

    def __init__(self, path: Path | str = DEFAULT_BANK_PATH, *, readonly: bool = False) -> None:
        self.path = Path(path)
        self.readonly = readonly
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(self.path, timeout=30.0, isolation_level=None)
        # The busy timeout does not cover the switch to WAL, so lanes opening a new file race.
        for left in range(50, -1, -1):
            try:
                self._db.execute("PRAGMA journal_mode=WAL")
                self._db.executescript(_SCHEMA)
                break
            except sqlite3.OperationalError:
                if left == 0:
                    raise
                time.sleep(0.1)
        self._db.execute("PRAGMA synchronous=NORMAL")

    def close(self) -> None:
        self._db.close()

    def __len__(self) -> int:
        return int(self._db.execute("SELECT COUNT(*) FROM solutions").fetchone()[0])

    def add(self, sol: Solution) -> bool:
        """Store ``sol`` unless an equal or shorter one from the same entry is already there."""
        if self.readonly or len(sol.actions) == 0:
            return False
        e, (x, y, pose) = sol.edge, (int(v) for v in sol.trace[0][:3])
        self._db.execute("BEGIN IMMEDIATE")
        try:
            rows = self._db.execute(
                "SELECT id, entry_x, entry_y, entry_pose, frames, tier FROM solutions "
                "WHERE room=? AND kind=? AND tx=? AND ty=? AND items=?",
                (e.room_id, e.kind, e.tx, e.ty, sol.items),
            ).fetchall()
            twins = [r for r in rows if abs(r[1] - x) <= 8 and abs(r[2] - y) <= 8 and r[3] == pose]
            if any(r[4] <= len(sol.actions) for r in twins):
                self._db.execute("ROLLBACK")
                return False
            drop = [r[0] for r in twins]
            if len(rows) - len(drop) >= _PER_LOADOUT_CAP:
                # Controller clears are free to find again, so they make room first.
                spare = [r for r in rows if r[0] not in drop]
                drop.append(max(spare, key=lambda r: (str(r[5]).startswith("reactive"), r[4]))[0])
            self._db.executemany("DELETE FROM solutions WHERE id=?", [(i,) for i in drop])
            cur = self._db.execute(
                "INSERT OR IGNORE INTO solutions (digest, room, kind, tx, ty, items, beams, entry_x, entry_y,"
                " entry_pose, frames, exit_ptr, energy_lost, ammo_used, tier, origin, actions, trace)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (sol.digest, e.room_id, e.kind, e.tx, e.ty, sol.items, sol.beams, x, y, pose,
                 len(sol.actions), sol.exit_ptr, sol.energy_lost, json.dumps(list(sol.ammo_used)),
                 sol.tier, sol.origin, pack_actions(sol.actions), _pack_trace(sol.trace)),
            )
            self._db.execute("COMMIT")
            return cur.rowcount > 0
        except BaseException:
            if self._db.in_transaction:
                self._db.execute("ROLLBACK")
            raise

    def lookup(
        self, edge: EdgeKey, *, items: int, pos: tuple[int, int], limit: int = _MAX_DONORS, exclude_origin: str | None = None,
    ) -> list[Solution]:
        """Donors for ``edge``, closest entry and most similar movement items first."""
        rows = self._db.execute(
            "SELECT id, items, beams, actions, trace, exit_ptr, energy_lost, ammo_used, tier, origin, entry_x, entry_y"
            " FROM solutions WHERE room=? AND kind=? AND tx=? AND ty=?",
            (edge.room_id, edge.kind, edge.tx, edge.ty),
        ).fetchall()
        ranked: list[tuple[float, int, Any]] = []
        for r in rows:
            if exclude_origin is not None and r[9] == exclude_origin:
                continue
            lacks = ((r[1] & ~items) & MOVEMENT_ITEMS).bit_count()  # donor may have needed these
            extra = ((items & ~r[1]) & MOVEMENT_ITEMS).bit_count()
            ranked.append((abs(r[10] - pos[0]) + abs(r[11] - pos[1]) + 64 * lacks + 16 * extra, r[0], r))
        ranked.sort(key=lambda t: t[:2])
        return [
            Solution(
                edge=edge, items=r[1], beams=r[2], actions=unpack_actions(r[3]), trace=_unpack_trace(r[4]),
                exit_ptr=r[5], energy_lost=r[6], ammo_used=tuple(json.loads(r[7])), tier=r[8], origin=r[9], row_id=r[0],
            )
            for _, _, r in ranked[:limit]
        ]

    def note_use(self, tried: Sequence[int], hit: int = 0) -> None:
        if self.readonly or (not tried and not hit):
            return
        if tried:
            self._db.executemany("UPDATE solutions SET tries=tries+1 WHERE id=?", [(i,) for i in tried])
        if hit:
            self._db.execute("UPDATE solutions SET hits=hits+1 WHERE id=?", (hit,))

    def stats(self) -> dict[str, Any]:
        q = self._db.execute
        return {
            "path": str(self.path),
            "solutions": len(self),
            "edges": q("SELECT COUNT(*) FROM (SELECT DISTINCT room, kind, tx, ty FROM solutions)").fetchone()[0],
            "rooms": q("SELECT COUNT(DISTINCT room) FROM solutions").fetchone()[0],
            "by_kind": dict(q("SELECT kind, COUNT(*) FROM solutions GROUP BY kind").fetchall()),
            "searched": q("SELECT COUNT(*) FROM solutions WHERE tier NOT LIKE 'reactive%'").fetchone()[0],
            "tries": q("SELECT COALESCE(SUM(tries), 0) FROM solutions").fetchone()[0],
            "hits": q("SELECT COALESCE(SUM(hits), 0) FROM solutions").fetchone()[0],
        }


def _join_frames(entry: Sequence[int], trace: np.ndarray) -> list[int]:
    """Donor frames whose pose, position and speed best match Samus now."""
    n = min(len(trace) - 5, _MAX_JOIN_FRAME)
    if n <= 0:
        return []
    t = trace[:n]
    cost = (
        np.abs(t[:, 0] - entry[0]) + 2 * np.abs(t[:, 1] - entry[1])
        + 12 * (t[:, 2] != entry[2]) + 4 * np.abs(t[:, 3] - entry[3]) + 2 * np.abs(t[:, 4] - entry[4])
    ).astype(np.int64)
    far = np.abs(t[:, 0] - entry[0]) + np.abs(t[:, 1] - entry[1]) > _JOIN_REACH_PX
    cost[(t[:, 5] == 0) | far] = 1 << 30
    picks: list[int] = []
    for i in np.argsort(cost, kind="stable"):
        if cost[i] >= 1 << 30:
            break
        if all(abs(int(i) - p) > 2 for p in picks):
            picks.append(int(i))
            if len(picks) >= _JOINS_PER_DONOR:
                break
    return picks


def _goal_reached(env: Any, goal: _Goal) -> bool:
    if ram.read_wram_u16(env, ram.ADDR_HEALTH) == 0:
        return False
    if goal.edge.kind == "item":
        return reactive_nav._is_item_collected(env, ram.parse_env_state(env), goal.item_base)
    x, y = ram.read_wram_u16(env, ram.ADDR_SAMUS_X), ram.read_wram_u16(env, ram.ADDR_SAMUS_Y)
    return math.hypot(x - goal.target_px[0], y - goal.target_px[1]) <= goal.region_radius_px


def _rollout(env: Any, start: bytes, donor: Solution, join: int, wait: int, goal: _Goal) -> _Trial:
    """Play the donor from ``join`` after ``wait`` idle frames; stop on arrival, death or drift."""
    r16 = ram.read_wram_u16
    room = goal.edge.room_id
    is_door = goal.edge.kind == "door"
    env.em.set_state(start)
    hp0 = _energy(env)
    idle = np.zeros(12, dtype=np.uint8)
    played: list[np.ndarray] = [idle] * wait
    for _ in range(wait):
        env.step(idle)
    acts, trace = donor.actions[join:], donor.trace[join + 1:]
    drift, on_track, left = 0, 0, False
    for j in range(len(acts) + (400 if is_door else 60)):
        act = acts[j] if j < len(acts) else idle
        env.step(act)
        played.append(act)
        if j % 4 and j < len(acts) and not left:
            continue
        if r16(env, ram.ADDR_ROOM_ID) != room:
            left = True
        if left:
            if not is_door:
                break
            if r16(env, ram.ADDR_GAME_STATE) == ram.GS_ORDINARY and r16(env, ram.ADDR_DOOR_TRANSITION) == 0:
                ptr = r16(env, ram.ADDR_DOOR_DEF_PTR)
                ok = ptr == donor.exit_ptr and r16(env, ram.ADDR_HEALTH) > 0
                return _Trial(played, ok, len(played), hp0 - _energy(env), on_track)
            continue
        if r16(env, ram.ADDR_HEALTH) == 0:
            break
        in_play = r16(env, ram.ADDR_GAME_STATE) == ram.GS_ORDINARY
        if not is_door and _goal_reached(env, goal):
            return _Trial(played, True, len(played), hp0 - _energy(env), on_track)
        if j < len(acts) and in_play and trace[j][5]:
            off = abs(r16(env, ram.ADDR_SAMUS_X) - int(trace[j][0])) + abs(r16(env, ram.ADDR_SAMUS_Y) - int(trace[j][1]))
            if off <= 32:
                on_track = len(played)
            drift = drift + 1 if off > _DRIFT_PX else 0
            if drift > _DRIFT_CHECKS // 4:
                break
        elif j >= len(acts) + 90 and in_play:
            break
    return _Trial(played, False, len(played), hp0 - _energy(env), on_track)


def try_bank(
    session: Any,
    bank: SolutionBank,
    target_px: tuple[int, int],
    *,
    goal_kind: str,
    item_plm_slot: int | None = None,
    item_name: str | None = None,
    lock_color: str | None = None,
    is_elevator: bool = False,
    elevator_direction: str | None = None,
    max_energy_lost: int | None = None,
    max_wall_s: float = 8.0,
    max_trials: int = 150,
    deadline: float | None = None,
    exclude_origin: str | None = None,
) -> BankAttempt:
    """Clear the edge from stored solutions, or leave the session exactly as it was.

    First replays donors as they are. If none lands, plays the donor prefix that stayed on
    its path the longest and lets the no-search controller finish the room.
    """
    t0 = time.monotonic()
    out = BankAttempt()
    env = session.env
    state = ram.parse_env_state(env)
    room = int(state.room_id)
    edge = EdgeKey.of(room, goal_kind, target_px)
    entry = _sample(env, room)
    donors, joins = [], []
    for donor in bank.lookup(edge, items=int(state.equipped_items), pos=entry[:2], limit=40, exclude_origin=exclude_origin):
        at = _join_frames(entry, donor.trace)
        if at:
            donors.append(donor)
            joins.append(at)
        if len(donors) >= _MAX_DONORS:
            break
    out.donors = len(donors)
    if not donors:
        return out
    goal = _Goal(
        edge=edge, target_px=(int(target_px[0]), int(target_px[1])),
        item_base=reactive_nav._capture_item_baseline(env, state, item_plm_slot=item_plm_slot, item_name=item_name)
        if goal_kind == "item" else None,
    )
    start, frame0 = env.em.get_state(), int(getattr(session, "frame", 0))
    hp = _energy(env)
    allowed = hp - 1 if max_energy_lost is None else min(hp - 1, max_energy_lost)
    good_enough = min(allowed, max(20, hp // 6))
    stop_at = t0 + max_wall_s if deadline is None else min(deadline, t0 + max_wall_s)

    plan: list[tuple[float, int, int, int]] = []
    for di, frames in enumerate(joins):
        for rank, join in enumerate(frames):
            plan.extend((rank + w_i * 0.4 + di * 0.5, di, join, w) for w_i, w in enumerate(_WAITS))
    plan.sort()

    best: tuple[_Trial, int] | None = None
    prefixes: list[tuple[float, _Trial, int, int, int]] = []
    for _, di, join, wait in plan[:max_trials]:
        if time.monotonic() >= stop_at:
            break
        trial = _rollout(env, start, donors[di], join, wait, goal)
        out.trials += 1
        out.simulated_frames += trial.frames
        if trial.ok and trial.energy_lost <= allowed:
            if best is None or trial.energy_lost < best[0].energy_lost:
                best = (trial, di)
            if trial.energy_lost <= good_enough:
                break
        elif not trial.ok and trial.on_track > max(30, wait + 12):
            prog = min(1.0, max(0.0, (trial.on_track - wait) / max(1, len(donors[di].actions) - join)))
            prefixes.append((prog, trial, di, join, wait))
    env.em.set_state(start)
    if hasattr(session, "sync_state"):
        session.sync_state()

    if best is not None:
        trial, di = best
        out.ok, out.how, out.row_id = True, "replay", donors[di].row_id
        _commit(session, trial.actions, room, out)
        if goal_kind == "item":
            reactive_nav._wait_item_fanfare_recorded(session, [], deadline=deadline)
        elif goal_kind == "door":
            reactive_nav._wait_door_transition_recorded(session, room, [], deadline=deadline)
        out.frames = int(session.frame) - frame0
    else:
        prefixes.sort(key=lambda t: (-t[0], t[1].energy_lost, -t[1].on_track))
        for _prog, trial, di, _join, _wait in prefixes[:3]:
            if time.monotonic() >= stop_at:
                break
            # Step back a little: the last on-path frames often already carry the mistake.
            _commit(session, trial.actions[: max(1, trial.on_track - 12)], room, out)
            nav = reactive_nav.run_reactive_nav(
                session, target_px, goal_kind=goal_kind, lock_color=lock_color,
                item_plm_slot=item_plm_slot, item_name=item_name,
                is_elevator=is_elevator, elevator_dir=elevator_direction,
                max_frames=1400, stall_frames=135, restore_on_fail=False, capture_best_snapshot=False,
                deadline=stop_at,
            )
            out.trials += 1
            out.simulated_frames += int(session.frame) - frame0
            if nav.reached and hp - _energy(env) <= allowed and ram.read_wram_u16(env, ram.ADDR_HEALTH) > 0:
                out.ok, out.how, out.row_id = True, "prefix+controller", donors[di].row_id
                out.frames = int(session.frame) - frame0
                if nav.last_in_room_px is not None:
                    out.last_in_room_px = nav.last_in_room_px
                break
            reactive_nav._restore_session_state(session, start, frame0)
        if not out.ok and prefixes:
            best_prog, best_trial, best_di, best_join, best_wait = prefixes[0]
            prefix_len = max(1, best_trial.on_track - 12)
            out.best_prefix_actions = tuple(
                np.array(act, dtype=np.uint8, copy=True) for act in best_trial.actions[:prefix_len]
            )
            donor_played = max(0, prefix_len - best_wait)
            trace_start = min(len(donors[best_di].trace) - 1, best_join + donor_played)
            out.best_donor_guide_px = sample_donor_guide(
                donors[best_di].trace, trace_start, goal.target_px,
            )
            out.best_prefix_progress = float(best_prog)
            out.best_donor_row_id = int(donors[best_di].row_id)
    bank.note_use([d.row_id for d in donors], out.row_id)
    out.wall_s = time.monotonic() - t0
    return out


def _commit(session: Any, actions: Sequence[np.ndarray], room: int, out: BankAttempt) -> None:
    for act in actions:
        st = session.step(act, "maprando_bank")
        if int(st.room_id) == room and int(st.game_state) == ram.GS_ORDINARY:
            out.last_in_room_px = (int(st.samus_x), int(st.samus_y))


# ---------------------------------------------------------------------------
# Import from banked route tapes
# ---------------------------------------------------------------------------


_STEP_KINDS = {"intra_door": "door", "cross_door": "door", "intra_item": "item"}


@dataclass(frozen=True)
class TapeStep:
    """A room step of a route tape, with the emulator standing at its entry."""

    env: Any
    perc: Any
    record: dict[str, Any]
    kind: str
    target_px: tuple[int, int]
    actions: Sequence[np.ndarray]


def walk_tape(tape_path: Path, rom: Path) -> Iterator[TapeStep]:
    """Replay a route tape, checking its RAM hashes, and stop at each door or item step.

    The consumer may do anything with the emulator; it is put back before the walk goes on.
    """
    from super_metroid.dev.common import make_maprando_env
    from super_metroid.maprando.logic import RoomLogicIndex
    from super_metroid.maprando.runner import perceive_room
    from super_metroid.maprando.tape import RouteTape, ram_digest

    logic = RoomLogicIndex.load_default()
    tape = RouteTape(tape_path, rom)
    tape.load()
    steps = tape.checkpoint.get("steps", [])
    starts = {int(s["step_count"]): int(s["end_frame"]) for s in tape.step_checkpoints}
    if not starts and len(tape.boundaries) == len(steps) + 1:
        starts = {k: int(b["end_frame"]) for k, b in enumerate(tape.boundaries)}
    checks = {int(b["end_frame"]): b["ram_sha256"] for b in tape.boundaries}
    env = make_maprando_env(rom, skip_dsp=True)
    env.reset()
    at = 0
    try:
        for k, step in enumerate(steps):
            kind = _STEP_KINDS.get(step["action_kind"])
            if kind is None or k not in starts or k + 1 not in starts:
                continue
            while at < starts[k]:
                env.step(tape.frames[at])
                at += 1
                if at in checks and ram_digest(env) != checks[at]:
                    raise ValueError(f"{tape_path}: replay diverged at frame {at}")
            perc = perceive_room(env, logic)
            target = (perc.item_positions_px if kind == "item" else perc.door_positions_px).get(step["to_node"])
            if perc.room_id != step["room_id"] or target is None:
                continue
            here = env.em.get_state()
            yield TapeStep(env, perc, step, kind, target, tape.frames[starts[k]:starts[k + 1]])
            env.em.set_state(here)
    finally:
        env.close()


def import_tape(bank: SolutionBank, tape_path: Path, rom: Path) -> dict[str, int]:
    """Store every successful room step of a verified route tape."""
    count = {"steps": 0, "stored": 0}
    for step in walk_tape(tape_path, rom):
        if not step.record["success"] or len(step.actions) == 0:
            continue
        count["steps"] += 1
        count["stored"] += bank.add(capture_solution(
            step.env, step.env.em.get_state(), step.actions, EdgeKey.of(step.perc.room_id, step.kind, step.target_px),
            tier=str(step.record.get("nav_tier") or "tape"), origin=rom.stem,
        ))
    return count
