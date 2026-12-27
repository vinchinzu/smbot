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

from super_metroid import plm, ram
from super_metroid.maprando import reactive_nav, skills
from super_metroid.routes.controller_common import MORPH_POSES

DEFAULT_BANK_PATH = Path(__file__).resolve().parents[1] / "recordings" / "maprando_bank" / "solutions.sqlite"

#: Items that change how a given input sequence moves Samus.
MOVEMENT_ITEMS = (
    ram.MORPH_BALL_MASK | ram.BOMBS_MASK | ram.SPRING_BALL_MASK | ram.HI_JUMP_MASK
    | ram.SPACE_JUMP_MASK | ram.SPEED_BOOSTER_MASK | ram.GRAVITY_MASK | ram.SCREW_ATTACK_MASK
    | ram.VARIA_MASK
)
#: Movement items whose absence in the live state usually invalidates open-loop replay.
_CORE_PHYSICS_ITEMS = (
    ram.MORPH_BALL_MASK | ram.BOMBS_MASK | ram.SPRING_BALL_MASK | ram.HI_JUMP_MASK
    | ram.SPACE_JUMP_MASK | ram.SPEED_BOOSTER_MASK
)
#: Extra items on the live state that noticeably alter jump height or run speed during replay.
_EXTRA_DRIFT_ITEMS = ram.HI_JUMP_MASK | ram.SPACE_JUMP_MASK | ram.SPEED_BOOSTER_MASK
_MINOR_MOVEMENT_ITEMS = ram.SCREW_ATTACK_MASK
_MORPH_POSE_ARR = np.array(sorted(MORPH_POSES), dtype=np.int32)
_SPRING_BALL_POSE_ARR = np.array([0x79, 0x7A, 0x7B, 0x7C, 0x7D, 0x7E], dtype=np.int32)
_SPACE_JUMP_POSE_ARR = np.array([0x1B, 0x1C], dtype=np.int32)

_ADDR_SAMUS_INPUT_HANDLER = 0x0A42
_SAMUS_INPUT_LOCKED = 0xE8CD
_ADDR_ELEVATOR_STATUS = 0x0E18
_ADDR_FX1_LIQUID_Y = 0x195E
_ADDR_FX1_TYPE = 0x1964
_ADDR_FX1_KIND = 0x196E
_LIQUID_FX_KINDS = frozenset({0x0002, 0x0004, 0x0006})
_LOCKED_DOOR_COLORS = frozenset({"red", "green", "yellow", "charge", "ice", "wave", "spazer", "plasma", "gadora", "eye"})

_TRACE_COLS = 6  # x, y, pose, velocity_x, velocity_y, controllable-in-room
_WAITS = (0, 1, 2, 3, 5, 8, 13, 21)
_JOIN_REACH_PX = 64  # a donor that entered by another door cannot be joined
_APPROACH_REACH_PX = 220  # max distance to bridge onto a donor trace via reactive_nav
_FAR_APPROACH_REACH_PX = 2400  # fallback cross-room approach onto a compatible donor trace
_JOINS_PER_DONOR = 6
_DRIFT_PX = 96
_DRIFT_CHECKS = 15
_PER_LOADOUT_CAP = 12
_MAX_DONORS = 8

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
    hits: int = 0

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
    best_donor_compatible: bool = True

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
    on_track_donor_idx: int = 0
    best_goal_dist: float = float("inf")
    best_goal_frame: int = 0
    best_goal_donor_idx: int = 0
    safe_on_track: int = 0
    safe_on_track_donor_idx: int = 0


def _room_has_liquid(env: Any) -> bool:
    """Return True if WRAM FX1 reports active lava, acid, or water in the current room."""
    try:
        fx_type = int(ram.read_wram_u16(env, _ADDR_FX1_TYPE))
        fx_kind = int(ram.read_wram_u16(env, _ADDR_FX1_KIND))
        liq_y = int(ram.read_wram_u16(env, _ADDR_FX1_LIQUID_Y))
    except Exception:
        return False
    return fx_type != 0 and fx_kind in _LIQUID_FX_KINDS and 0 < liq_y < 0xFFFF


def _effective_donor_items(donor: Solution) -> int:
    """Drop items from ``donor.items`` that the donor's own trace proves were never used."""
    eff = int(donor.items)
    trace = donor.trace
    if len(trace) == 0:
        return eff
    poses = trace[:, 2]
    used_morph = donor.ammo_used[2] > 0 or bool(np.any(np.isin(poses, _MORPH_POSE_ARR)))
    if not used_morph:
        eff &= ~(ram.MORPH_BALL_MASK | ram.BOMBS_MASK | ram.SPRING_BALL_MASK)
    elif not bool(np.any(np.isin(poses, _SPRING_BALL_POSE_ARR))):
        eff &= ~ram.SPRING_BALL_MASK
    if not bool(np.any(np.abs(trace[:, 3]) >= 5)):
        eff &= ~ram.SPEED_BOOSTER_MASK
    if (eff & ram.SPACE_JUMP_MASK) and len(trace) >= 4:
        # Space Jump enters pose 0x1B/0x1C or triggers a mid-air falling->rising reversal
        # (vy > 0 -> vy < 0). If neither ever occurred in-room, the donor never Space-Jumped.
        in_room_pair = (trace[:-1, 5] != 0) & (trace[1:, 5] != 0)
        if not bool(np.any(np.isin(poses, _SPACE_JUMP_POSE_ARR))) and not bool(
            np.any(in_room_pair & (trace[:-1, 4] > 0) & (trace[1:, 4] < 0))
        ):
            eff &= ~ram.SPACE_JUMP_MASK
    return eff


def _detect_live_door_lock(env: Any, target_px: tuple[int, int], lock_color: str | None) -> str | None:
    """Resolve live door PLM lock color near ``target_px`` when caller lacked settled PLMs."""
    norm = (lock_color or "").strip().lower()
    if norm and norm not in ("blue", "open", "none"):
        return norm
    try:
        rbuf = np.asarray(env.get_ram(), dtype=np.uint8)
        best: tuple[float, plm.DoorPlm] | None = None
        for d in plm.door_plms(rbuf):
            if d.color in ("blue", "gray"):
                continue
            dist = math.hypot(d.px - target_px[0], d.py - target_px[1])
            if dist <= 72.0 and (best is None or dist < best[0]):
                best = (dist, d)
        if best is not None:
            col = best[1].color
            if col == "beam":
                arg = best[1].arg
                for mask, name in (
                    (ram.CHARGE_BEAM_MASK, "charge"),
                    (ram.ICE_BEAM_MASK, "ice"),
                    (ram.WAVE_BEAM_MASK, "wave"),
                    (ram.SPAZER_BEAM_MASK, "spazer"),
                    (ram.PLASMA_BEAM_MASK, "plasma"),
                ):
                    if arg & mask:
                        return name
                return {0: "charge", 1: "ice", 2: "wave", 3: "spazer", 4: "plasma"}.get(arg, "charge")
            return col
    except Exception:
        pass
    return lock_color


def _item_mismatch_penalty(
    donor_items: int, cur_items: int, *, has_liquid: bool, raw_donor_items: int | None = None,
) -> tuple[int, float]:
    """Score movement-physics compatibility between ``donor_items`` and ``cur_items``.

    Returns ``(lacks_core_count, penalty_px)``. In dry rooms Gravity changes zero movement
    physics; Varia never changes movement physics. ``donor_items`` (trace-effective) checks
    what the live state lacks, while ``raw_donor_items`` (equipped when recorded) checks
    what extra physics items the live state has.
    """
    raw = donor_items if raw_donor_items is None else raw_donor_items
    core = _CORE_PHYSICS_ITEMS | (ram.GRAVITY_MASK if has_liquid else 0)
    drift = _EXTRA_DRIFT_ITEMS | (ram.GRAVITY_MASK if has_liquid else 0)
    lacks_core = ((donor_items & ~cur_items) & core).bit_count()
    lacks_minor = ((donor_items & ~cur_items) & _MINOR_MOVEMENT_ITEMS).bit_count()
    extra_drift = ((cur_items & ~raw) & drift).bit_count()
    extra_other = ((cur_items & ~raw) & ((core | _MINOR_MOVEMENT_ITEMS) & ~drift)).bit_count()
    varia_diff = int(bool((cur_items ^ raw) & ram.VARIA_MASK))
    penalty = (
        384.0 * lacks_core
        + 40.0 * lacks_minor
        + 72.0 * extra_drift
        + 12.0 * extra_other
        + 4.0 * varia_diff
    )
    return lacks_core, penalty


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
        self._held_out_origin: str | None = None
        self._held_out_through = 0

    def hold_out(self, origin: str) -> int:
        """Hide every row ``origin`` has now, so a re-run of that seed cannot replay itself."""
        self._held_out_origin = origin
        n, top = self._db.execute("SELECT COUNT(*), COALESCE(MAX(id), 0) FROM solutions WHERE origin=?", (origin,)).fetchone()
        self._held_out_through = int(top)
        return int(n)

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
        self,
        edge: EdgeKey,
        *,
        items: int,
        pos: tuple[int, int],
        limit: int = _MAX_DONORS,
        exclude_origin: str | None = None,
        has_liquid: bool = True,
        hp: int | None = None,
    ) -> list[Solution]:
        """Donors for ``edge``, closest entry and most compatible movement items first.

        ``exclude_origin`` hides one seed's rows. With ``hold_out`` only the rows that seed
        already had are hidden, so a run may still reuse what it solves on the way.
        """
        rows = self._db.execute(
            "SELECT id, items, beams, actions, trace, exit_ptr, energy_lost, ammo_used, tier, origin, entry_x, entry_y, hits"
            " FROM solutions WHERE room=? AND kind=? AND tx=? AND ty=?",
            (edge.room_id, edge.kind, edge.tx, edge.ty),
        ).fetchall()
        ranked: list[tuple[float, int, Any]] = []
        for r in rows:
            if exclude_origin is not None and r[9] == exclude_origin:
                continue
            if r[0] <= self._held_out_through and r[9] == self._held_out_origin:
                continue
            _lacks, item_pen = _item_mismatch_penalty(int(r[1]), int(items), has_liquid=has_liquid)
            hits_bonus = min(int(r[12]), 20) * 16.0
            eloss = int(r[6])
            hp_pen = (240.0 if (hp is not None and eloss >= hp) else 0.0) + min(eloss, 120) * 0.4
            ranked.append((abs(r[10] - pos[0]) + abs(r[11] - pos[1]) + item_pen + hp_pen - hits_bonus, r[0], r))
        ranked.sort(key=lambda t: t[:2])
        return [
            Solution(
                edge=edge, items=r[1], beams=r[2], actions=unpack_actions(r[3]), trace=_unpack_trace(r[4]),
                exit_ptr=r[5], energy_lost=r[6], ammo_used=tuple(json.loads(r[7])), tier=r[8], origin=r[9],
                row_id=r[0], hits=int(r[12]),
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


def _join_frames_scored(
    entry: Sequence[int],
    trace: np.ndarray,
    *,
    reach_px: int = _JOIN_REACH_PX,
    max_picks: int = _JOINS_PER_DONOR,
    start_idx: int = 0,
    end_idx: int | None = None,
) -> list[tuple[int, int]]:
    """Return ``[(join_idx, cost), ...]`` across ``trace`` within ``reach_px`` of ``entry``."""
    stop = max(0, len(trace) - 5) if end_idx is None else min(max(0, len(trace) - 5), int(end_idx))
    lo = max(0, int(start_idx))
    if stop <= lo:
        return []
    t = trace[lo:stop]
    manh = np.abs(t[:, 0] - entry[0]) + np.abs(t[:, 1] - entry[1])
    cost = (
        np.abs(t[:, 0] - entry[0]) + 2 * np.abs(t[:, 1] - entry[1])
        + 12 * (t[:, 2] != entry[2]) + 4 * np.abs(t[:, 3] - entry[3]) + 2 * np.abs(t[:, 4] - entry[4])
    ).astype(np.int64)
    cost[(t[:, 5] == 0) | (manh > reach_px)] = 1 << 30
    picks: list[tuple[int, int]] = []
    for rel_i in np.argsort(cost, kind="stable"):
        c = int(cost[rel_i])
        if c >= 1 << 30:
            break
        idx = lo + int(rel_i)
        if all(abs(idx - p) > 2 for p, _ in picks):
            picks.append((idx, c))
            if len(picks) >= max_picks:
                break
    # When joining from room entry (start_idx == 0), never let mid-air pose coincidences at
    # j=25..50 crowd out the donor's own earliest near-entry frame (e.g. Crab Shaft ceiling drop).
    if lo == 0 and picks and max_picks >= 2:
        early_end = min(len(t), 11)
        early_valid = [
            (i, int(cost[i]))
            for i in range(early_end)
            if t[i, 5] != 0 and int(manh[i]) <= min(reach_px, 40)
        ]
        if early_valid:
            best_early_idx, best_early_cost = min(early_valid, key=lambda kv: (kv[1], kv[0]))
            if all(abs(best_early_idx - p) > 2 for p, _ in picks):
                if len(picks) >= max_picks:
                    picks[-1] = (best_early_idx, best_early_cost)
                else:
                    picks.append((best_early_idx, best_early_cost))
                # Keep picks[0] if it is an exact/tighter match; place early entry right behind it.
                if best_early_cost < picks[0][1]:
                    picks.sort(key=lambda kv: (kv[1], kv[0]))
                else:
                    picks[1:] = sorted(picks[1:], key=lambda kv: (0 if kv[0] == best_early_idx else 1, kv[1], kv[0]))
    return picks


def _join_frames(
    entry: Sequence[int],
    trace: np.ndarray,
    *,
    reach_px: int = _JOIN_REACH_PX,
    max_picks: int = _JOINS_PER_DONOR,
    start_idx: int = 0,
    end_idx: int | None = None,
) -> list[int]:
    """Donor frames whose pose, position and speed best match Samus now."""
    return [
        idx
        for idx, _ in _join_frames_scored(
            entry, trace, reach_px=reach_px, max_picks=max_picks, start_idx=start_idx, end_idx=end_idx,
        )
    ]


def _nearest_trace_point(
    pos: tuple[int, int], trace: np.ndarray, *, max_dist_px: int = _APPROACH_REACH_PX,
) -> tuple[int, int] | None:
    """Closest controllable frame ``(idx, manhattan_px)`` in ``trace`` within ``max_dist_px``."""
    stop = max(0, len(trace) - 5)
    if stop <= 0:
        return None
    t = trace[:stop]
    ctrl = t[:, 5] != 0
    if not np.any(ctrl):
        return None
    manh = np.abs(t[:, 0] - pos[0]) + np.abs(t[:, 1] - pos[1])
    manh = np.where(ctrl, manh, 1 << 30)
    idx = int(np.argmin(manh))
    dist = int(manh[idx])
    return (idx, dist) if dist <= max_dist_px else None


def _goal_reached(env: Any, goal: _Goal) -> bool:
    if ram.read_wram_u16(env, ram.ADDR_HEALTH) == 0:
        return False
    if goal.edge.kind == "item":
        return reactive_nav._is_item_collected(env, ram.parse_env_state(env), goal.item_base)
    x, y = ram.read_wram_u16(env, ram.ADDR_SAMUS_X), ram.read_wram_u16(env, ram.ADDR_SAMUS_Y)
    return math.hypot(x - goal.target_px[0], y - goal.target_px[1]) <= goal.region_radius_px


def _settle_pending_entry(
    env: Any, room: int, *, max_frames: int = 240, stop_at: float | None = None,
) -> tuple[list[np.ndarray], bool]:
    """Idle out an in-flight door transition, elevator arrival, or locked cutscene."""
    r16 = ram.read_wram_u16

    def _busy() -> bool:
        gs = int(r16(env, ram.ADDR_GAME_STATE))
        dt = int(r16(env, ram.ADDR_DOOR_TRANSITION))
        elev = int(r16(env, _ADDR_ELEVATOR_STATUS))
        inp = int(r16(env, _ADDR_SAMUS_INPUT_HANDLER))
        return gs != ram.GS_ORDINARY or dt != 0 or elev == 3 or inp == _SAMUS_INPUT_LOCKED

    if not _busy():
        return [], True
    idle = np.zeros(12, dtype=np.uint8)
    played: list[np.ndarray] = []
    for _ in range(max_frames):
        if stop_at is not None and time.monotonic() >= stop_at:
            return played, False
        if not _busy():
            break
        if int(r16(env, ram.ADDR_HEALTH)) == 0:
            return played, False
        env.step(idle)
        played.append(idle)
    settled = (
        not _busy()
        and int(r16(env, ram.ADDR_HEALTH)) > 0
        and int(r16(env, ram.ADDR_ROOM_ID)) == room
    )
    return played, settled


def _sample_wait_entries(
    env: Any, settled_start: bytes, room: int, *, max_wait: int = 36,
) -> dict[int, tuple[int, int, int, int, int, int]]:
    """Preview Samus's live ``_sample`` across idle wait offsets without mutating ``settled_start``."""
    env.em.set_state(settled_start)
    e0 = _sample(env, room)
    out: dict[int, tuple[int, int, int, int, int, int]] = {0: e0}
    idle = np.zeros(12, dtype=np.uint8)
    r16 = ram.read_wram_u16
    wants = set(_WAITS)
    airborne0 = e0[4] != 0 or e0[3] != 0 or int(r16(env, ram.ADDR_VERTICAL_DIRECTION)) != 0
    landed = not airborne0
    limit = max_wait if airborne0 else max(_WAITS)
    for w in range(1, limit + 1):
        env.step(idle)
        if int(r16(env, ram.ADDR_ROOM_ID)) != room or int(r16(env, ram.ADDR_HEALTH)) == 0:
            break
        ew = _sample(env, room)
        if not landed and ew[5] and ew[4] == 0 and int(r16(env, ram.ADDR_VERTICAL_DIRECTION)) == 0:
            out[w] = ew
            landed = True
            if w > max(_WAITS):
                break
        if w in wants and ew[5]:
            out[w] = ew
    env.em.set_state(settled_start)
    return out


def _find_nearby_door_cap_px(env: Any, target_px: tuple[int, int]) -> tuple[int, int]:
    try:
        rbuf = np.asarray(env.get_ram(), dtype=np.uint8)
        best: tuple[float, int, int] | None = None
        for d in plm.door_plms(rbuf):
            dist = math.hypot(d.px - target_px[0], d.py - target_px[1])
            if dist <= 72.0 and (best is None or dist < best[0]):
                best = (dist, d.px, d.py)
        if best is not None:
            return best[1], best[2]
    except Exception:
        pass
    return int(target_px[0]), int(target_px[1])


def _infer_door_direction(
    env: Any, cap_px: tuple[int, int], target_px: tuple[int, int], door_direction: str | None,
) -> str | None:
    if door_direction:
        return door_direction.strip().lower()
    if int(target_px[1]) <= 24 or int(cap_px[1]) <= 48:
        return "up"
    try:
        h_blk = int(ram.read_wram_u16(env, ram.ADDR_ROOM_HEIGHT))
        w_blk = int(ram.read_wram_u16(env, ram.ADDR_ROOM_WIDTH))
        if h_blk > 0 and int(target_px[1]) >= h_blk * 16 - 24:
            return "down"
        if int(target_px[0]) <= 24:
            return "left"
        if w_blk > 0 and int(target_px[0]) >= w_blk * 16 - 24:
            return "right"
    except Exception:
        pass
    sx = int(ram.read_wram_u16(env, ram.ADDR_SAMUS_X))
    return "right" if int(cap_px[0]) >= sx else "left"


def _rollout(
    env: Any,
    start: bytes,
    donor: Solution,
    join: int,
    wait: int,
    goal: _Goal,
    *,
    allowed_energy_loss: int | None = None,
) -> _Trial:
    """Play the donor from ``join`` after ``wait`` idle frames; stop on arrival, death or drift."""
    r16 = ram.read_wram_u16
    room = goal.edge.room_id
    is_door = goal.edge.kind == "door"
    tx, ty = goal.target_px
    env.em.set_state(start)
    hp0 = _energy(env)
    idle = np.zeros(12, dtype=np.uint8)
    played: list[np.ndarray] = [idle] * wait
    for _ in range(wait):
        env.step(idle)
    acts, trace = donor.actions[join:], donor.trace[join + 1:]
    drift, on_track, on_track_idx, left = 0, 0, join, False
    safe_on_track, safe_on_track_idx = 0, join
    best_dist, best_f, best_idx = float("inf"), 0, join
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
                ok = (donor.exit_ptr == 0 or ptr == donor.exit_ptr) and r16(env, ram.ADDR_HEALTH) > 0
                if ok and int(r16(env, ram.ADDR_HEALTH)) <= 3:
                    for _ in range(2):
                        env.step(idle)
                        played.append(idle)
                    ok = int(r16(env, ram.ADDR_HEALTH)) > 0
                return _Trial(
                    played, ok, len(played), hp0 - _energy(env), on_track, on_track_idx,
                    best_dist, best_f, best_idx, safe_on_track, safe_on_track_idx,
                )
            continue
        if r16(env, ram.ADDR_HEALTH) == 0:
            break
        in_play = r16(env, ram.ADDR_GAME_STATE) == ram.GS_ORDINARY
        if not is_door and _goal_reached(env, goal):
            return _Trial(
                played, True, len(played), hp0 - _energy(env), on_track, on_track_idx,
                0.0, len(played), min(len(donor.trace) - 1, join + j + 1),
                safe_on_track, safe_on_track_idx,
            )
        if in_play:
            sx, sy = int(r16(env, ram.ADDR_SAMUS_X)), int(r16(env, ram.ADDR_SAMUS_Y))
            gdist = math.hypot(sx - tx, sy - ty)
            if gdist < best_dist:
                best_dist = gdist
                best_f = len(played)
                best_idx = min(len(donor.trace) - 1, join + j + 1)
        if j < len(acts) and in_play and trace[j][5]:
            off = abs(r16(env, ram.ADDR_SAMUS_X) - int(trace[j][0])) + abs(r16(env, ram.ADDR_SAMUS_Y) - int(trace[j][1]))
            if off <= 32:
                on_track = len(played)
                on_track_idx = join + j + 1
                if (
                    r16(env, ram.ADDR_HEALTH) > 0
                    and (allowed_energy_loss is None or hp0 - _energy(env) <= allowed_energy_loss)
                ):
                    safe_on_track = on_track
                    safe_on_track_idx = on_track_idx
            drift = drift + 1 if off > _DRIFT_PX else 0
            if drift > _DRIFT_CHECKS // 4:
                break
        elif j >= len(acts) + 90 and in_play:
            break
    return _Trial(
        played, False, len(played), hp0 - _energy(env), on_track, on_track_idx,
        best_dist, best_f, best_idx, safe_on_track, safe_on_track_idx,
    )


def _door_exit_matches(env: Any, room: int, donor_exit_ptr: int) -> bool:
    if int(ram.read_wram_u16(env, ram.ADDR_HEALTH)) == 0:
        return False
    if int(ram.read_wram_u16(env, ram.ADDR_ROOM_ID)) == room:
        return False
    return donor_exit_ptr == 0 or int(ram.read_wram_u16(env, ram.ADDR_DOOR_DEF_PTR)) == donor_exit_ptr


def _unlock_and_finish_door(
    session: Any,
    donor: Solution,
    donor_idx: int,
    room: int,
    goal: _Goal,
    *,
    lock_color: str,
    door_direction: str | None,
    hp0: int,
    allowed: int,
    stop_at: float,
    out: BankAttempt,
) -> bool:
    """Unlock ``lock_color`` near ``goal.target_px`` and cross via donor tail or blue reactive nav."""
    env = session.env
    cap_px = _find_nearby_door_cap_px(env, goal.target_px)
    eff_dir = _infer_door_direction(env, cap_px, goal.target_px, door_direction)
    opened, _ = skills.open_locked_door_at_cap(
        session, cap_px, lock_color, door_direction=eff_dir, max_frames=220, deadline=stop_at,
    )
    if (
        not opened
        and eff_dir in ("left", "right")
        and time.monotonic() < stop_at
        and int(ram.read_wram_u16(env, ram.ADDR_ROOM_ID)) == room
        and int(ram.read_wram_u16(env, ram.ADDR_HEALTH)) > 0
    ):
        stage_x = max(16, int(cap_px[0]) + (28 if eff_dir == "left" else -28))
        stage_y = int(cap_px[1]) + 24
        nav_stage = reactive_nav.run_reactive_nav(
            session, (stage_x, stage_y), goal_kind="region", goal_radius_px=24.0,
            max_frames=240, stall_frames=70, restore_on_fail=False, capture_best_snapshot=False,
            deadline=stop_at,
        )
        out.trials += 1
        if (
            time.monotonic() < stop_at
            and int(ram.read_wram_u16(env, ram.ADDR_ROOM_ID)) == room
            and int(ram.read_wram_u16(env, ram.ADDR_HEALTH)) > 0
            and (
                nav_stage.reached
                or (
                    abs(int(ram.read_wram_u16(env, ram.ADDR_SAMUS_X)) - cap_px[0]) <= 64
                    and abs(int(ram.read_wram_u16(env, ram.ADDR_SAMUS_Y)) - stage_y) <= 36
                )
            )
        ):
            opened, _ = skills.open_locked_door_at_cap(
                session, cap_px, lock_color, door_direction=eff_dir, max_frames=220, deadline=stop_at,
            )
    if not opened or time.monotonic() >= stop_at:
        return False
    if int(ram.read_wram_u16(env, ram.ADDR_ROOM_ID)) != room:
        ok_w, _ = reactive_nav._wait_door_transition_recorded(session, room, [], deadline=stop_at)
        return ok_w and _door_exit_matches(env, room, donor.exit_ptr) and hp0 - _energy(env) <= allowed

    # First try re-joining the donor's own remaining exit actions now that the cap is open.
    cur_snap = env.em.get_state()
    cur_entry = _sample(env, room)
    tail_joins = _join_frames(
        cur_entry, donor.trace, reach_px=96, max_picks=3, start_idx=max(0, donor_idx - 48),
    )
    tail_hit: _Trial | None = None
    for j_idx in tail_joins:
        for w in (0, 2, 5):
            if time.monotonic() >= stop_at:
                break
            tr = _rollout(env, cur_snap, donor, j_idx, w, goal)
            out.trials += 1
            out.simulated_frames += tr.frames
            if tr.ok and hp0 - (_energy(env)) <= allowed:
                tail_hit = tr
                break
        if tail_hit is not None:
            break
    env.em.set_state(cur_snap)
    if hasattr(session, "sync_state"):
        session.sync_state()
    if tail_hit is not None:
        _commit(session, tail_hit.actions, room, out)
        ok_w, _ = reactive_nav._wait_door_transition_recorded(session, room, [], deadline=stop_at)
        return ok_w and _door_exit_matches(env, room, donor.exit_ptr) and hp0 - _energy(env) <= allowed

    nav = reactive_nav.run_reactive_nav(
        session, goal.target_px, goal_kind="door", lock_color="blue",
        max_frames=360, stall_frames=120, restore_on_fail=False, capture_best_snapshot=False,
        deadline=stop_at,
    )
    out.trials += 1
    if nav.reached and _door_exit_matches(env, room, donor.exit_ptr) and hp0 - _energy(env) <= allowed:
        if nav.last_in_room_px is not None:
            out.last_in_room_px = nav.last_in_room_px
        return True
    return False


def _next_donor_anchor(
    trace: np.ndarray,
    cur_idx: int,
    cur_px: tuple[int, int],
    target_px: tuple[int, int],
    *,
    allow_airborne: bool = False,
    max_dist: float = 220.0,
) -> tuple[int, tuple[int, int]] | None:
    """Pick a forward waypoint along ``trace[cur_idx:]`` reachable by a short bridge."""
    stop = max(0, len(trace) - 3)
    start = min(stop, max(0, cur_idx + 12))
    if start >= stop:
        return None
    sx, sy = cur_px
    far_pick: tuple[int, tuple[int, int]] | None = None
    near_fallback: tuple[int, tuple[int, int]] | None = None
    air_fallback: tuple[int, tuple[int, int]] | None = None
    min_d = 44.0 if max_dist < 160.0 else 56.0
    near_cap = max(max_dist + 100.0, 240.0)
    for idx in range(start, stop):
        if int(trace[idx, 5]) == 0:
            continue
        ax, ay = int(trace[idx, 0]), int(trace[idx, 1])
        dist = math.hypot(ax - sx, ay - sy)
        vy = abs(int(trace[idx, 4]))
        if vy == 0 or allow_airborne:
            if min_d <= dist <= max_dist:
                far_pick = (idx, (ax, ay))
            elif near_fallback is None and max_dist < dist <= near_cap:
                near_fallback = (idx, (ax, ay))
        elif vy <= 1 and min_d <= dist <= max_dist:
            air_fallback = (idx, (ax, ay))
    if far_pick is not None:
        return far_pick
    if near_fallback is not None:
        return near_fallback
    if air_fallback is not None:
        return air_fallback
    if math.hypot(target_px[0] - sx, target_px[1] - sy) <= max(240.0, max_dist):
        return stop - 1, (int(target_px[0]), int(target_px[1]))
    return None


def _try_donor_stitch(
    session: Any,
    donor: Solution,
    start_idx: int,
    prefix_actions: Sequence[np.ndarray],
    room: int,
    goal: _Goal,
    *,
    item_plm_slot: int | None,
    item_name: str | None,
    lock_color: str | None,
    door_direction: str | None,
    is_elevator: bool,
    elevator_direction: str | None,
    hp0: int,
    allowed: int,
    stitch_deadline: float,
    max_deadline: float | None = None,
    out: BankAttempt,
) -> bool:
    """Bridge short drifts or entry offsets onto ``donor.trace`` and re-engage donor replay."""
    env = session.env
    r16 = ram.read_wram_u16
    is_door = goal.edge.kind == "door"
    is_locked = is_door and (lock_color or "").strip().lower() in _LOCKED_DOOR_COLORS
    has_sj = bool(int(r16(env, ram.ADDR_EQUIPPED_ITEMS)) & ram.SPACE_JUMP_MASK)
    max_dl = stitch_deadline if max_deadline is None else max(stitch_deadline, max_deadline)
    hop_dl = min(max_dl, stitch_deadline)
    rt_ceiling_tried = False
    if prefix_actions:
        _commit(session, prefix_actions, room, out)
    cur_idx = max(0, int(start_idx))
    for _hop in range(22):
        if time.monotonic() >= hop_dl or int(r16(env, ram.ADDR_HEALTH)) == 0:
            return False
        if hp0 - _energy(env) > allowed:
            return False
        if int(r16(env, ram.ADDR_ROOM_ID)) != room:
            if is_door:
                ok_w, _ = reactive_nav._wait_door_transition_recorded(session, room, [], deadline=max_dl)
                return ok_w and _door_exit_matches(env, room, donor.exit_ptr) and hp0 - _energy(env) <= allowed
            return False
        if not is_door and _goal_reached(env, goal):
            if goal.edge.kind == "item":
                reactive_nav._wait_item_fanfare_recorded(session, [], deadline=max_dl)
            return hp0 - _energy(env) <= allowed

        sx, sy = int(r16(env, ram.ADDR_SAMUS_X)), int(r16(env, ram.ADDR_SAMUS_Y))
        # Red Tower (0xA253) top ceiling shot block blocks direct Space-Jump access to n5.
        if (
            not rt_ceiling_tried
            and room == 0xA253
            and has_sj
            and goal.target_px[1] <= 176
            and 164 < sy <= 460
        ):
            rt_ceiling_tried = True
            rt_ok, _, _ = skills._climb_red_tower_top_ceiling(session, deadline=max_dl)
            if rt_ok:
                hop_dl = min(max_dl, max(hop_dl, time.monotonic() + 1.5))
                continue

        dist_goal = math.hypot(sx - goal.target_px[0], sy - goal.target_px[1])
        if is_locked and dist_goal <= 128.0:
            assert lock_color is not None
            return _unlock_and_finish_door(
                session, donor, cur_idx, room, goal,
                lock_color=lock_color, door_direction=door_direction,
                hp0=hp0, allowed=allowed, stop_at=max_dl, out=out,
            )

        if (
            _hop == 0
            and not prefix_actions
            and cur_idx < len(donor.trace)
            and math.hypot(int(donor.trace[cur_idx, 0]) - sx, int(donor.trace[cur_idx, 1]) - sy) > float(_JOIN_REACH_PX)
        ):
            anchor: tuple[int, tuple[int, int]] | None = (
                cur_idx,
                (int(donor.trace[cur_idx, 0]), int(donor.trace[cur_idx, 1])),
            )
        else:
            anchor = _next_donor_anchor(donor.trace, cur_idx, (sx, sy), goal.target_px, allow_airborne=has_sj)
        if anchor is None:
            break
        anchor_idx, anchor_px = anchor
        near_end = (
            anchor_idx >= len(donor.trace) - 20
            or math.hypot(anchor_px[0] - goal.target_px[0], anchor_px[1] - goal.target_px[1]) <= 48.0
        )
        if near_end and not is_locked:
            nav = reactive_nav.run_reactive_nav(
                session, goal.target_px, goal_kind=goal.edge.kind, lock_color=lock_color,
                item_plm_slot=item_plm_slot, item_name=item_name,
                is_elevator=is_elevator, elevator_dir=elevator_direction,
                max_frames=420, stall_frames=110, restore_on_fail=False, capture_best_snapshot=False,
                deadline=hop_dl,
            )
            out.trials += 1
            if nav.reached and hp0 - _energy(env) <= allowed and int(r16(env, ram.ADDR_HEALTH)) > 0:
                if not is_door or _door_exit_matches(env, room, donor.exit_ptr):
                    if nav.last_in_room_px is not None:
                        out.last_in_room_px = nav.last_in_room_px
                    return True
            return False

        hop_dist = math.hypot(anchor_px[0] - sx, anchor_px[1] - sy)
        seg_hi = min(len(donor.trace), max(cur_idx + 1, anchor_idx + 1))
        seg_uses_morph = bool(np.any(np.isin(donor.trace[cur_idx:seg_hi, 2], _MORPH_POSE_ARR)))
        is_init_approach = _hop == 0 and not prefix_actions and hop_dist > 140.0
        hop_max_f = 600 if is_init_approach else (540 if seg_uses_morph else 320)
        hop_stall_f = 160 if is_init_approach else (170 if seg_uses_morph else 85)
        nav_hop = reactive_nav.run_reactive_nav(
            session, anchor_px, goal_kind="region", goal_radius_px=28.0,
            max_frames=hop_max_f, stall_frames=hop_stall_f, restore_on_fail=False, capture_best_snapshot=False,
            deadline=hop_dl,
        )
        out.trials += 1
        if (
            not nav_hop.reached
            and hop_dist > 120.0
            and time.monotonic() < hop_dl
            and int(r16(env, ram.ADDR_ROOM_ID)) == room
            and int(r16(env, ram.ADDR_HEALTH)) > 0
            and hp0 - _energy(env) <= allowed
        ):
            sx2, sy2 = int(r16(env, ram.ADDR_SAMUS_X)), int(r16(env, ram.ADDR_SAMUS_Y))
            short_anchor = _next_donor_anchor(
                donor.trace, cur_idx, (sx2, sy2), goal.target_px, allow_airborne=has_sj, max_dist=128.0,
            )
            if short_anchor is not None and short_anchor[1] != anchor_px:
                anchor_idx, anchor_px = short_anchor
                seg_hi2 = min(len(donor.trace), max(cur_idx + 1, anchor_idx + 1))
                seg_morph2 = bool(np.any(np.isin(donor.trace[cur_idx:seg_hi2, 2], _MORPH_POSE_ARR)))
                nav_hop = reactive_nav.run_reactive_nav(
                    session, anchor_px, goal_kind="region", goal_radius_px=28.0,
                    max_frames=460 if seg_morph2 else 260, stall_frames=150 if seg_morph2 else 75,
                    restore_on_fail=False, capture_best_snapshot=False,
                    deadline=hop_dl,
                )
                out.trials += 1
        if int(r16(env, ram.ADDR_HEALTH)) == 0 or hp0 - _energy(env) > allowed:
            return False
        if int(r16(env, ram.ADDR_ROOM_ID)) != room:
            if is_door:
                ok_w, _ = reactive_nav._wait_door_transition_recorded(session, room, [], deadline=max_dl)
                return ok_w and _door_exit_matches(env, room, donor.exit_ptr) and hp0 - _energy(env) <= allowed
            return False
        if not is_door and _goal_reached(env, goal):
            if goal.edge.kind == "item":
                reactive_nav._wait_item_fanfare_recorded(session, [], deadline=max_dl)
            return hp0 - _energy(env) <= allowed
        if not nav_hop.reached:
            if is_locked:
                sx_post, sy_post = int(r16(env, ram.ADDR_SAMUS_X)), int(r16(env, ram.ADDR_SAMUS_Y))
                if math.hypot(sx_post - goal.target_px[0], sy_post - goal.target_px[1]) <= 128.0:
                    assert lock_color is not None
                    return _unlock_and_finish_door(
                        session, donor, anchor_idx, room, goal,
                        lock_color=lock_color, door_direction=door_direction,
                        hp0=hp0, allowed=allowed, stop_at=max_dl, out=out,
                    )
            return False
        hop_dl = min(max_dl, max(hop_dl, time.monotonic() + 0.85))

        # Re-engage open-loop donor replay from the new anchored state.
        hop_snap = env.em.get_state()
        hop_entry = _sample(env, room)
        re_joins = _join_frames(
            hop_entry, donor.trace, reach_px=_JOIN_REACH_PX, max_picks=3,
            start_idx=max(0, anchor_idx - 30),
        )
        best_re: _Trial | None = None
        best_re_track: _Trial | None = None
        for rj in re_joins:
            for rw in (0, 2, 5):
                if time.monotonic() >= hop_dl:
                    break
                tr = _rollout(env, hop_snap, donor, rj, rw, goal)
                out.trials += 1
                out.simulated_frames += tr.frames
                if tr.ok and hp0 - _energy(env) <= allowed:
                    best_re = tr
                    break
                if tr.on_track > max(24, rw + 12) and (
                    best_re_track is None or tr.on_track > best_re_track.on_track
                ):
                    best_re_track = tr
                if is_locked and tr.best_goal_dist <= 128.0 and (
                    best_re_track is None or tr.best_goal_dist < best_re_track.best_goal_dist
                ):
                    best_re_track = tr
            if best_re is not None:
                break
        env.em.set_state(hop_snap)
        if hasattr(session, "sync_state"):
            session.sync_state()

        if best_re is not None:
            _commit(session, best_re.actions, room, out)
            if goal.edge.kind == "item":
                reactive_nav._wait_item_fanfare_recorded(session, [], deadline=max_dl)
            elif is_door:
                reactive_nav._wait_door_transition_recorded(session, room, [], deadline=max_dl)
            return (
                int(r16(env, ram.ADDR_HEALTH)) > 0
                and hp0 - _energy(env) <= allowed
                and (not is_door or _door_exit_matches(env, room, donor.exit_ptr))
            )
        if best_re_track is not None and is_locked and best_re_track.best_goal_dist <= 128.0:
            assert lock_color is not None
            _commit(session, best_re_track.actions[: max(1, best_re_track.best_goal_frame)], room, out)
            return _unlock_and_finish_door(
                session, donor, best_re_track.best_goal_donor_idx, room, goal,
                lock_color=lock_color, door_direction=door_direction,
                hp0=hp0, allowed=allowed, stop_at=max_dl, out=out,
            )
        if best_re_track is not None and best_re_track.on_track > 24:
            _commit(session, best_re_track.actions[: max(1, best_re_track.on_track - 10)], room, out)
            cur_idx = max(anchor_idx, best_re_track.on_track_donor_idx)
        else:
            cur_idx = anchor_idx
    return False


def try_bank(
    session: Any,
    bank: SolutionBank,
    target_px: tuple[int, int],
    *,
    goal_kind: str,
    item_plm_slot: int | None = None,
    item_name: str | None = None,
    lock_color: str | None = None,
    door_direction: str | None = None,
    is_elevator: bool = False,
    elevator_direction: str | None = None,
    max_energy_lost: int | None = None,
    max_wall_s: float = 8.0,
    max_trials: int = 150,
    deadline: float | None = None,
    exclude_origin: str | None = None,
) -> BankAttempt:
    """Clear the edge from stored solutions, or leave the session exactly as it was.

    Settles any pending door transition, replays physics-compatible donors with state-matched
    waits, unlocks colored doors after donor approach, stitches short drifts along the donor's
    proven trace, or falls back to prefix + controller while exposing a donor guide for repair.
    """
    t0 = time.monotonic()
    out = BankAttempt()
    env = session.env
    start, frame0 = env.em.get_state(), int(getattr(session, "frame", 0))
    hp = _energy(env)
    stop_at = t0 + max_wall_s if deadline is None else min(deadline, t0 + max_wall_s)

    state0 = ram.parse_env_state(env)
    room = int(state0.room_id)
    settle_actions, settled_ok = _settle_pending_entry(env, room, stop_at=stop_at)
    if not settled_ok:
        env.em.set_state(start)
        if hasattr(session, "sync_state"):
            session.sync_state()
        out.wall_s = time.monotonic() - t0
        return out
    settled_start = env.em.get_state() if settle_actions else start
    state = ram.parse_env_state(env)
    room = int(state.room_id)
    if goal_kind == "door":
        lock_color = _detect_live_door_lock(env, target_px, lock_color)
    edge = EdgeKey.of(room, goal_kind, target_px)
    items_now = int(state.equipped_items)
    has_liquid = _room_has_liquid(env)
    entry0 = _sample(env, room)

    candidates = bank.lookup(
        edge, items=items_now, pos=entry0[:2], limit=120, exclude_origin=exclude_origin,
        has_liquid=has_liquid, hp=hp,
    )
    if not candidates:
        if settle_actions:
            env.em.set_state(start)
            if hasattr(session, "sync_state"):
                session.sync_state()
        out.wall_s = time.monotonic() - t0
        return out
    wait_entries = _sample_wait_entries(env, settled_start, room)
    entry = wait_entries[0]

    # Score every donor across the full trace using both the full (join_at_0 x _WAITS) grid
    # (critical for enemy/RNG phase offsets) and landing-matched waits for airborne entries.
    # Prioritize loadout-compatible, survivable, and proven (hits > 0) donors while keeping diversity.
    scored_donors: list[tuple[int, float, int, Solution, list[tuple[float, int, int]]]] = []
    approach_cands: list[tuple[int, float, int, Solution, int]] = []
    far_approach_cands: list[tuple[int, float, int, Solution, int]] = []
    sorted_waits = sorted(wait_entries.items())
    entry_airborne = entry[4] != 0 or entry[3] != 0
    first_landed_w = next(
        (w for w, w_entry in sorted_waits if w > 0 and w_entry[4] == 0 and w_entry[5] != 0),
        None,
    ) if entry_airborne else None
    for donor in candidates:
        eff_items = _effective_donor_items(donor)
        lacks_core, item_pen = _item_mismatch_penalty(
            eff_items, items_now, has_liquid=has_liquid, raw_donor_items=donor.items,
        )
        hits_bonus = min(int(donor.hits), 20) * 16.0
        hp_pen = (240.0 if donor.energy_lost >= hp else 0.0) + min(int(donor.energy_lost), 120) * 0.4
        pairs: list[tuple[float, int, int]] = []  # (score, join_idx, wait)
        seen_jw: set[tuple[int, int]] = set()
        best_pair_cost = 1 << 30
        base_joins = _join_frames_scored(entry, donor.trace, max_picks=_JOINS_PER_DONOR)
        for j_rank, (j_idx, j_cost) in enumerate(base_joins):
            if j_cost < best_pair_cost:
                best_pair_cost = j_cost
            for w_i, w in enumerate(_WAITS):
                if (j_idx, w) in seen_jw:
                    continue
                seen_jw.add((j_idx, w))
                pairs.append((j_rank + w_i * 0.4, j_idx, w))
        for w_i, (w, w_entry) in enumerate(sorted_waits):
            if w == 0 or w_entry[:3] == entry[:3]:
                continue
            is_first_land = first_landed_w is not None and w == first_landed_w
            max_wp = 4 if is_first_land else 2
            for j_rank, (j_idx, j_cost) in enumerate(_join_frames_scored(w_entry, donor.trace, max_picks=max_wp)):
                if (j_idx, w) in seen_jw:
                    continue
                seen_jw.add((j_idx, w))
                if j_cost < best_pair_cost:
                    best_pair_cost = j_cost
                w_sc = (j_rank + 0.15) if is_first_land else (j_rank + w_i * 0.4 + 0.25)
                pairs.append((w_sc, j_idx, w))
        if pairs:
            pairs.sort()
            j0_best = pairs[0][1]
            late_pen = 120.0 if (j0_best > 60 and donor.hits == 0) else 0.0
            scored_donors.append(
                (lacks_core, best_pair_cost + item_pen + hp_pen + late_pen - hits_bonus, donor.row_id, donor, pairs)
            )
        else:
            near = _nearest_trace_point(entry[:2], donor.trace, max_dist_px=_APPROACH_REACH_PX)
            if near is not None:
                n_idx, n_dist = near
                approach_cands.append((lacks_core, n_dist + item_pen + hp_pen - hits_bonus, donor.row_id, donor, n_idx))
            elif lacks_core == 0:
                far = _nearest_trace_point(entry[:2], donor.trace, max_dist_px=_FAR_APPROACH_REACH_PX)
                if far is not None:
                    f_idx, f_dist = far
                    far_approach_cands.append((lacks_core, f_dist + item_pen + hp_pen - hits_bonus, donor.row_id, donor, f_idx))

    scored_donors.sort(key=lambda t: (t[0], t[1], t[2]))
    donors: list[Solution] = []
    donor_lacks: list[int] = []
    donor_pairs: list[list[tuple[float, int, int]]] = []
    bucket_counts: dict[tuple[int, int, int], int] = {}
    selected_ids: set[int] = set()
    incompat_added = 0
    late_added = 0
    has_entry_donor = any(pairs[0][1] <= 60 for _, _, _, _, pairs in scored_donors)
    proven_pool = sorted(
        (t for t in scored_donors if t[3].hits > 0),
        key=lambda t: (-int(t[3].hits), t[0], t[1], t[2]),
    )
    reserved_proven = min(2, len(proven_pool))
    main_cap = _MAX_DONORS - reserved_proven

    def _try_add_donor(lacks_core: int, donor: Solution, pairs: list[tuple[float, int, int]], *, force: bool = False) -> bool:
        nonlocal incompat_added, late_added
        if donor.row_id in selected_ids or len(donors) >= _MAX_DONORS:
            return False
        j0 = pairs[0][1]
        if not force:
            compat_added = sum(1 for lc in donor_lacks if lc == 0)
            if lacks_core > 0 and donor.hits == 0 and incompat_added >= 4 and compat_added >= 4:
                return False
            if has_entry_donor and j0 > 60 and donor.hits == 0 and late_added >= 2:
                return False
            bucket = (donor.items, int(donor.trace[j0, 0]) // 32, int(donor.trace[j0, 1]) // 32)
            if bucket_counts.get(bucket, 0) >= 2:
                return False
            bucket_counts[bucket] = bucket_counts.get(bucket, 0) + 1
        selected_ids.add(donor.row_id)
        donors.append(donor)
        donor_lacks.append(lacks_core)
        donor_pairs.append(pairs)
        if lacks_core > 0:
            incompat_added += 1
        if j0 > 60 and donor.hits == 0:
            late_added += 1
        return True

    for lacks_core, _sc, _rid, donor, pairs in scored_donors:
        if len(donors) >= main_cap:
            break
        _try_add_donor(lacks_core, donor, pairs)
    for lacks_core, _sc, _rid, donor, pairs in proven_pool:
        if len(donors) >= _MAX_DONORS:
            break
        _try_add_donor(lacks_core, donor, pairs, force=True)
    for lacks_core, _sc, _rid, donor, pairs in scored_donors:
        if len(donors) >= _MAX_DONORS:
            break
        _try_add_donor(lacks_core, donor, pairs)

    approach_cands.sort(key=lambda t: (t[0], t[1], t[2]))
    far_approach_cands.sort(key=lambda t: (t[0], t[1], t[2]))
    out.donors = len(donors) if donors else (1 if (approach_cands or far_approach_cands) else 0)
    if not donors and not approach_cands and not far_approach_cands:
        env.em.set_state(start)
        if hasattr(session, "sync_state"):
            session.sync_state()
        out.wall_s = time.monotonic() - t0
        return out

    goal = _Goal(
        edge=edge, target_px=(int(target_px[0]), int(target_px[1])),
        item_base=reactive_nav._capture_item_baseline(env, state, item_plm_slot=item_plm_slot, item_name=item_name)
        if goal_kind == "item" else None,
    )
    allowed = hp - 1 if max_energy_lost is None else min(hp - 1, max_energy_lost)
    good_enough = min(allowed, max(20, hp // 6))
    replay_stop = min(stop_at, t0 + max(1.0, max_wall_s * 0.45))

    has_compat = any(lc == 0 for lc in donor_lacks)
    plan: list[tuple[float, int, int, int]] = []
    for di, pairs in enumerate(donor_pairs):
        is_late_unproven = has_entry_donor and pairs[0][1] > 60 and donors[di].hits == 0
        if is_late_unproven:
            per_donor_cap = 8
        elif donor_lacks[di] == 0 or donors[di].hits > 0 or not has_compat:
            per_donor_cap = 48
        else:
            per_donor_cap = 12
        if donor_lacks[di] == 0:
            # Keep same-tier proven bonus modest (<= 1.2) so every compatible donor tries
            # its top (join, wait=0..2) pairs before any single donor burns 40+ trials.
            tier_base = -min(int(donors[di].hits), 6) * 0.2
        elif donors[di].hits > 0:
            tier_base = donor_lacks[di] * 3.0 - min(int(donors[di].hits), 10) * 0.35
        else:
            tier_base = donor_lacks[di] * 4.5
        di_pen = di * (0.2 if donors[di].hits > 0 else 0.5)
        for p_score, join, wait in pairs[:per_donor_cap]:
            plan.append((tier_base + p_score + di_pen, di, join, wait))
    plan.sort()

    best: tuple[_Trial, int] | None = None
    prefixes: list[tuple[int, float, _Trial, int, int, int]] = []
    near_locked: list[tuple[float, _Trial, int]] = []
    skip_donor: set[int] = set()
    donor_trials: dict[int, int] = {}
    donor_best_track: dict[int, int] = {}
    is_locked = goal_kind == "door" and (lock_color or "").strip().lower() in _LOCKED_DOOR_COLORS

    for _, di, join, wait in plan[:max_trials]:
        if di in skip_donor:
            continue
        if time.monotonic() >= replay_stop:
            break
        trial = _rollout(env, settled_start, donors[di], join, wait, goal, allowed_energy_loss=allowed)
        out.trials += 1
        out.simulated_frames += trial.frames
        donor_trials[di] = donor_trials.get(di, 0) + 1
        donor_best_track[di] = max(donor_best_track.get(di, 0), int(trial.on_track))
        if trial.ok and trial.energy_lost <= allowed:
            if best is None or trial.energy_lost < best[0].energy_lost:
                best = (trial, di)
            if trial.energy_lost <= good_enough:
                break
        else:
            use_track = trial.safe_on_track if trial.energy_lost > allowed else trial.on_track
            if use_track > max(30, wait + 12):
                prog = min(1.0, max(0.0, (use_track - wait) / max(1, len(donors[di].actions) - join)))
                prefixes.append((donor_lacks[di], prog, trial, di, join, wait))
            elif (
                has_compat
                and donor_lacks[di] > 0
                and donors[di].hits == 0
                and donor_trials[di] >= 4
                and donor_best_track[di] < 20
            ):
                skip_donor.add(di)
            if is_locked and trial.best_goal_dist <= 128.0 and trial.energy_lost <= allowed:
                near_locked.append((trial.best_goal_dist, trial, di))

    env.em.set_state(start)
    if hasattr(session, "sync_state"):
        session.sync_state()

    if best is not None:
        trial, di = best
        _commit(session, settle_actions + trial.actions, room, out)
        if goal_kind == "item":
            reactive_nav._wait_item_fanfare_recorded(session, [], deadline=deadline)
        elif goal_kind == "door":
            reactive_nav._wait_door_transition_recorded(session, room, [], deadline=deadline)
        st_post = session.sync_state() if hasattr(session, "sync_state") else ram.parse_env_state(env)
        survived = (
            int(ram.read_wram_u16(env, ram.ADDR_HEALTH)) > 0
            and not bool(getattr(st_post, "dead", False))
            and hp - _energy(env) <= allowed
            and (goal_kind != "door" or _door_exit_matches(env, room, donors[di].exit_ptr))
        )
        if survived:
            out.ok, out.how, out.row_id = True, "replay", donors[di].row_id
            out.frames = int(session.frame) - frame0
        else:
            reactive_nav._restore_session_state(session, start, frame0)
            out.last_in_room_px = None
    if not out.ok:
        # 1. Locked-door unlock + finish when a donor already reached the door cap.
        if is_locked and near_locked and time.monotonic() < stop_at:
            assert lock_color is not None
            near_locked.sort(key=lambda t: (t[0], t[1].energy_lost))
            tried_unlock_donors: set[int] = set()
            for _dist, trial, di in near_locked:
                if di in tried_unlock_donors or len(tried_unlock_donors) >= 2:
                    continue
                if time.monotonic() >= stop_at:
                    break
                tried_unlock_donors.add(di)
                _commit(session, settle_actions + trial.actions[: max(1, trial.best_goal_frame)], room, out)
                if _unlock_and_finish_door(
                    session, donors[di], trial.best_goal_donor_idx, room, goal,
                    lock_color=lock_color, door_direction=door_direction,
                    hp0=hp, allowed=allowed, stop_at=stop_at, out=out,
                ):
                    out.ok, out.how, out.row_id = True, "prefix+unlock", donors[di].row_id
                    out.frames = int(session.frame) - frame0
                    break
                reactive_nav._restore_session_state(session, start, frame0)

        def _try_prefix_controller(max_donors_ctrl: int, ctrl_stop: float) -> bool:
            if not prefixes or time.monotonic() >= ctrl_stop:
                return False
            prefixes.sort(
                key=lambda t: (int(t[2].energy_lost > allowed), -t[1], t[0], t[2].energy_lost, -t[2].safe_on_track)
            )
            tried_ctrl_donors: set[int] = set()
            for _lc, _prog, trial, di, _join, _wait in prefixes:
                if di in tried_ctrl_donors or len(tried_ctrl_donors) >= max_donors_ctrl:
                    continue
                if time.monotonic() >= ctrl_stop:
                    break
                tried_ctrl_donors.add(di)
                use_tr = trial.safe_on_track if trial.energy_lost > allowed else trial.on_track
                _commit(session, settle_actions + trial.actions[: max(1, use_tr - 12)], room, out)
                nav = reactive_nav.run_reactive_nav(
                    session, target_px, goal_kind=goal_kind, lock_color=lock_color,
                    item_plm_slot=item_plm_slot, item_name=item_name,
                    is_elevator=is_elevator, elevator_dir=elevator_direction,
                    max_frames=1100, stall_frames=135, restore_on_fail=False, capture_best_snapshot=False,
                    deadline=ctrl_stop,
                )
                out.trials += 1
                out.simulated_frames += int(session.frame) - frame0
                if (
                    nav.reached
                    and hp - _energy(env) <= allowed
                    and ram.read_wram_u16(env, ram.ADDR_HEALTH) > 0
                    and (goal_kind != "door" or _door_exit_matches(env, room, donors[di].exit_ptr))
                ):
                    out.ok, out.how, out.row_id = True, "prefix+controller", donors[di].row_id
                    out.frames = int(session.frame) - frame0
                    if nav.last_in_room_px is not None:
                        out.last_in_room_px = nav.last_in_room_px
                    return True
                reactive_nav._restore_session_state(session, start, frame0)
            return False

        # 1b. Fast prefix+controller shortcut when a safe prefix already cleared >= 60% of the edge.
        if not out.ok and prefixes and time.monotonic() < stop_at:
            has_strong_prefix = any(
                p_prog >= 0.60 and p_tr.energy_lost <= allowed
                for _, p_prog, p_tr, _, _, _ in prefixes
            )
            if has_strong_prefix:
                _try_prefix_controller(1, min(stop_at, time.monotonic() + 1.2))

        # 2. Donor-path stitching (bridges entry offsets, Speed/HJ drift, and enemy bumps).
        # Reserve >= 0.9s for prefix+controller when viable prefixes exist so stitching never starves it.
        if not out.ok and time.monotonic() < stop_at:
            stitch_jobs: list[tuple[Solution, int, Sequence[np.ndarray], str]] = []
            seen_stitch_ids: set[int] = set()
            prefixes.sort(
                key=lambda t: (t[0], int(t[2].energy_lost > allowed), -t[1], t[2].energy_lost, -t[2].safe_on_track)
            )
            for _lc, _prog, trial, di, _join, _wait in prefixes:
                if donors[di].row_id in seen_stitch_ids:
                    continue
                seen_stitch_ids.add(donors[di].row_id)
                use_tr = trial.safe_on_track if trial.energy_lost > allowed else trial.on_track
                use_idx = trial.safe_on_track_donor_idx if trial.energy_lost > allowed else trial.on_track_donor_idx
                prefix_len = max(1, use_tr - 12)
                stitch_jobs.append((
                    donors[di], use_idx, settle_actions + trial.actions[:prefix_len], "stitch+replay",
                ))
                if len(stitch_jobs) >= 2:
                    break
            if not stitch_jobs:
                for di, donor in enumerate(donors):
                    if donor_lacks[di] == 0 and donor.row_id not in seen_stitch_ids:
                        seen_stitch_ids.add(donor.row_id)
                        stitch_jobs.append((donor, donor_pairs[di][0][1], settle_actions, "stitch+replay"))
                        if len(stitch_jobs) >= 2:
                            break
            if not stitch_jobs and approach_cands:
                for _lc, _sc, _rid, donor, n_idx in approach_cands[:2]:
                    stitch_jobs.append((donor, n_idx, settle_actions, "approach+replay"))

            stitch_reserve = 0.9 if (prefixes and stop_at - time.monotonic() > 1.6) else 0.0
            stitch_hard_stop = max(time.monotonic(), stop_at - stitch_reserve)
            for donor, s_idx, p_acts, label in stitch_jobs[:2]:
                if time.monotonic() >= stitch_hard_stop:
                    break
                stitch_dl = min(stitch_hard_stop, time.monotonic() + 2.0)
                max_stitch_dl = min(stitch_hard_stop, time.monotonic() + 4.5)
                if _try_donor_stitch(
                    session, donor, s_idx, p_acts, room, goal,
                    item_plm_slot=item_plm_slot, item_name=item_name,
                    lock_color=lock_color, door_direction=door_direction,
                    is_elevator=is_elevator, elevator_direction=elevator_direction,
                    hp0=hp, allowed=allowed, stitch_deadline=stitch_dl,
                    max_deadline=max_stitch_dl, out=out,
                ):
                    out.ok, out.how, out.row_id = True, label, donor.row_id
                    out.frames = int(session.frame) - frame0
                    break
                reactive_nav._restore_session_state(session, start, frame0)

        # 3. Direct prefix + reactive controller fallback.
        if not out.ok and prefixes and time.monotonic() < stop_at:
            _try_prefix_controller(2, stop_at)

        # 3b. Cross-room approach+replay onto a compatible donor from another entry in the same room.
        if not out.ok and far_approach_cands and time.monotonic() < stop_at:
            for _lc, _sc, _rid, donor_f, f_idx in far_approach_cands[:2]:
                if time.monotonic() >= stop_at:
                    break
                if settle_actions:
                    _commit(session, settle_actions, room, out)
                join_px = (int(donor_f.trace[f_idx, 0]), int(donor_f.trace[f_idx, 1]))
                app_dl = min(stop_at, time.monotonic() + 2.4)
                nav_app = reactive_nav.run_reactive_nav(
                    session, join_px, goal_kind="region", goal_radius_px=36.0,
                    max_frames=1200, stall_frames=260, restore_on_fail=False,
                    capture_best_snapshot=False, deadline=app_dl,
                )
                out.trials += 1
                out.simulated_frames += int(session.frame) - frame0
                st_ok = (
                    int(ram.read_wram_u16(env, ram.ADDR_ROOM_ID)) == room
                    and int(ram.read_wram_u16(env, ram.ADDR_HEALTH)) > 0
                    and hp - _energy(env) <= allowed
                )
                if nav_app.reached and st_ok and time.monotonic() < stop_at:
                    if _try_donor_stitch(
                        session, donor_f, f_idx, (), room, goal,
                        item_plm_slot=item_plm_slot, item_name=item_name,
                        lock_color=lock_color, door_direction=door_direction,
                        is_elevator=is_elevator, elevator_direction=elevator_direction,
                        hp0=hp, allowed=allowed,
                        stitch_deadline=min(stop_at, time.monotonic() + 2.0),
                        max_deadline=stop_at, out=out,
                    ):
                        out.ok, out.how, out.row_id = True, "approach+replay", donor_f.row_id
                        out.frames = int(session.frame) - frame0
                        break
                reactive_nav._restore_session_state(session, start, frame0)

        # 4. Expose the best donor prefix + proven guide polyline for bank-guided beam repair.
        if not out.ok:
            if prefixes:
                prefixes.sort(
                    key=lambda t: (t[0], int(t[2].energy_lost > allowed), -t[1], t[2].energy_lost, -t[2].safe_on_track)
                )
                best_lc, best_prog, best_trial, best_di, best_join, best_wait = prefixes[0]
                use_tr = best_trial.safe_on_track if best_trial.energy_lost > allowed else best_trial.on_track
                prefix_len = max(1, use_tr - 12)
                out.best_prefix_actions = tuple(
                    np.array(act, dtype=np.uint8, copy=True)
                    for act in (settle_actions + best_trial.actions[:prefix_len])
                )
                donor_played = max(0, prefix_len - best_wait)
                trace_start = min(len(donors[best_di].trace) - 1, best_join + donor_played)
                out.best_donor_guide_px = sample_donor_guide(
                    donors[best_di].trace, trace_start, goal.target_px,
                )
                out.best_prefix_progress = float(best_prog)
                out.best_donor_row_id = int(donors[best_di].row_id)
                out.best_donor_compatible = best_lc == 0
            else:
                # Even when open-loop drifted early (e.g. extra Speed/HJ or pose delta), expose a
                # loadout-compatible donor trace so beam repair can follow its proven geometry.
                compat_idx = next((i for i, lc in enumerate(donor_lacks) if lc == 0), None)
                if compat_idx is not None:
                    j0 = donor_pairs[compat_idx][0][1]
                    out.best_prefix_actions = tuple(
                        np.array(act, dtype=np.uint8, copy=True) for act in settle_actions
                    )
                    out.best_donor_guide_px = sample_donor_guide(
                        donors[compat_idx].trace, j0, goal.target_px,
                    )
                    out.best_donor_row_id = int(donors[compat_idx].row_id)
                    out.best_donor_compatible = True
                elif approach_cands and approach_cands[0][0] == 0:
                    donor_a, n_idx = approach_cands[0][3], approach_cands[0][4]
                    out.best_prefix_actions = tuple(
                        np.array(act, dtype=np.uint8, copy=True) for act in settle_actions
                    )
                    out.best_donor_guide_px = sample_donor_guide(donor_a.trace, n_idx, goal.target_px)
                    out.best_donor_row_id = int(donor_a.row_id)
                    out.best_donor_compatible = True
                elif far_approach_cands and far_approach_cands[0][0] == 0:
                    donor_f, f_idx = far_approach_cands[0][3], far_approach_cands[0][4]
                    out.best_prefix_actions = tuple(
                        np.array(act, dtype=np.uint8, copy=True) for act in settle_actions
                    )
                    out.best_donor_guide_px = sample_donor_guide(donor_f.trace, f_idx, goal.target_px)
                    out.best_donor_row_id = int(donor_f.row_id)
                    out.best_donor_compatible = True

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
