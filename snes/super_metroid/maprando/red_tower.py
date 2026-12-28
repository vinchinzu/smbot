"""Dedicated Red Tower (``0xA253``) traversal solver for Map Rando.

Handles every Red Tower door-to-door traversal cleanly using 100% Clean SNES-12
inputs, read-only WRAM/clipdata inspection, and bounded save/restore rollout
lookahead (zero RAM writes):

- **Upward climbs** across every loadout:
  * **Space Jump**: live Ripper-dodging ascent + ``y=10`` ceiling shot-block
    breach (with 408f open-window re-climb or Hero-Shot chase).
  * **Ice Beam (with or without Hi-Jump)**: frozen-Ripper ladder using the
    permanent right-wall ledge ``(229, 2091)`` in the lower shaft and frozen
    Ripper 4 ``(y=207)`` under the ``y=10`` ceiling hatch in the upper shaft.
  * **Hi-Jump / Wall-Jump / Bare (zero items)**: clipdata-aware single-wall
    and chimney wall-kick climbs, plus zero-item ``y=10`` ceiling breach
    (climb-shoot-drop-climb within the 408f window and Hero Shot chase).
  * **IBJ (Morph + Bombs)**: double-bomb IBJ fallback for lower shaft without
    Space Jump, Ice Beam, or Hi-Jump.
- **Middle-left ``n2`` alcove** behind the 3x3 Power Bomb wall
  (``rows 99..101, cols 4..6``) — both entering and exiting cleanly.
- **Downward drops** (``n5/n1/n2 -> n1/n2/n3/n4``) with Ripper avoidance and
  shot-block clearing (``(10, 7)``, ``(102, 9)``, ``(104, 9)``).
- **Colored/locked exit doors** (blue, red, green, yellow, beam locks) at all
  five doors ``n1..n5``, including safe solid-tile PB placement at ``n1``.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
import time
from typing import Any, Callable, Sequence

import numpy as np

from retro_harness.actions import buttons, idle_action
from super_metroid import plm, ram
from super_metroid.maprando import skills
from super_metroid.maprando.live import is_live_guarded_env

ROOM_RED_TOWER = 0xA253

_ENEMY_BASE = 0x0F78
_ENEMY_STRIDE = 0x40
_RIPPER_ID = 0xD47F

# Ripper Y coordinates (center pixels) in Red Tower.
_LOWER_RIPPER_YS = (2376, 2280, 2184, 2048)
_UPPER_RIPPER_YS = (520, 416, 320, 232)

# Critical tile coordinates (row, col) in 16x160 Red Tower clipdata.
_TOP_HATCH_RC = (10, 7)      # 2x1 reforming shot block (stays open ~408f)
_N2_PB_WALL_RC = (99, 4)     # 3x3 Power Bomb wall (rows 99..101, cols 4..6)
_MID_SHOT_TOP_RC = (102, 9)  # 2x2 non-reforming shot block
_MID_SHOT_BOT_RC = (104, 9)  # 2x2 non-reforming shot block

_PASSABLE_CLIPS = frozenset({0x0, 0x3, 0x9})
_MORPH_POSES = frozenset({
    0x1D, 0x1E, 0x1F, 0x20, 0x29, 0x2A, 0x31, 0x32, 0x41, 0x42,
    0x79, 0x7A, 0x7B, 0x7C, 0x7D, 0x7E, 0x7F, 0x80,
})
_SPIN_POSES = frozenset({0x19, 0x1A, 0x1B, 0x1C, 0x81, 0x82, 0x83, 0x84})


@dataclass(frozen=True)
class RedTowerDoor:
    """Geometry and lock metadata for one of Red Tower's five doors."""

    node_id: int
    name: str
    pos_px: tuple[int, int]
    cap_px: tuple[int, int]
    side: str  # "left" or "right"
    stand_x: int
    stand_y: int
    door_ptr: int
    zone: str


RED_TOWER_DOORS: dict[int, RedTowerDoor] = {
    1: RedTowerDoor(1, "Top Left Door", (8, 1160), (24, 1136), "left", 48, 1163, 0x902A, "n1"),
    2: RedTowerDoor(2, "Middle Left Door", (8, 1672), (24, 1648), "left", 48, 1675, 0x9036, "n2"),
    3: RedTowerDoor(3, "Bottom Left Door", (8, 2440), (24, 2416), "left", 52, 2443, 0x904E, "bottom"),
    4: RedTowerDoor(4, "Bottom Right Door", (248, 2440), (232, 2416), "right", 204, 2443, 0x9042, "bottom"),
    5: RedTowerDoor(5, "Top Right Door", (248, 136), (232, 112), "right", 204, 139, 0x901E, "top"),
}


@dataclass(frozen=True)
class RipperInfo:
    slot: int
    x: int
    y: int
    freeze_timer: int


# ---------------------------------------------------------------------------
# Low-level session / RAM helpers (100% read-only RAM + Clean button stepping)
# ---------------------------------------------------------------------------


def _deadline_hit(deadline: float | None) -> bool:
    return deadline is not None and time.monotonic() >= deadline


def _state_of(session_or_state: Any) -> Any:
    return getattr(session_or_state, "state", session_or_state)


def _step(session: Any, *btns: str, reason: str = "rt") -> ram.SuperMetroidState:
    return session.step(buttons(*btns) if btns else idle_action(), reason)


def _can_rollout(session: Any) -> bool:
    env = getattr(session, "env", None)
    if env is None or is_live_guarded_env(env):
        return False
    em = getattr(env, "em", None)
    return em is not None and hasattr(em, "get_state") and hasattr(em, "set_state")


def _snapshot(session: Any) -> tuple[bytes | None, int]:
    frame = int(getattr(session, "frame", 0))
    if not _can_rollout(session):
        return None, frame
    return session.env.em.get_state(), frame


def _restore(session: Any, snap: bytes | None, frame: int) -> None:
    if snap is None:
        return
    env = getattr(session, "env", None)
    if env is not None and hasattr(env, "em") and not is_live_guarded_env(env):
        env.em.set_state(snap)
    session.frame = int(frame)
    rec = getattr(session, "frames", None)
    if isinstance(rec, list) and len(rec) > frame:
        del rec[frame:]
    if hasattr(session, "sync_state"):
        session.sync_state()
    elif env is not None:
        session.state = ram.parse_env_state(env, frame=int(frame))


def _grounded(st: ram.SuperMetroidState) -> bool:
    return int(st.vertical_direction) == 0 and int(st.velocity_y) == 0


def _aborted(session: Any, deadline: float | None) -> bool:
    st = session.state
    return (
        _deadline_hit(deadline)
        or int(st.room_id) != ROOM_RED_TOWER
        or int(st.health) <= 0
        or bool(getattr(st, "dead", False))
    )


def _read_clip(env: Any) -> ram.RoomClipdata:
    return ram.read_room_clipdata(env)


def _block_open(env: Any, rc: tuple[int, int]) -> bool:
    cd = _read_clip(env)
    r, c = rc
    return 0 <= r < cd.height and 0 <= c < cd.width and int(cd.clip[r, c]) in _PASSABLE_CLIPS


def _is_solid(cd: ram.RoomClipdata, bx: int, by: int) -> bool:
    return 0 <= bx < cd.width and 0 <= by < cd.height and int(cd.clip[by, bx]) not in _PASSABLE_CLIPS


def _wall_right(cd: ram.RoomClipdata, x: int, y: int) -> bool:
    bx = (int(x) + 10) // 16
    return any(_is_solid(cd, bx, (int(y) + dy) // 16) for dy in (-10, 0, 10))


def _wall_left(cd: ram.RoomClipdata, x: int, y: int) -> bool:
    bx = (int(x) - 10) // 16
    return any(_is_solid(cd, bx, (int(y) + dy) // 16) for dy in (-10, 0, 10))


def _read_rippers(env: Any) -> tuple[RipperInfo, ...]:
    raw = env.get_ram()
    out: list[RipperInfo] = []
    for slot in range(12):
        base = _ENEMY_BASE + slot * _ENEMY_STRIDE
        eid = int(raw[base]) | (int(raw[base + 1]) << 8)
        if eid != _RIPPER_ID:
            continue
        x = int(raw[base + 2]) | (int(raw[base + 3]) << 8)
        y = int(raw[base + 6]) | (int(raw[base + 7]) << 8)
        if x >= 0xFE00 or y >= 0xFE00 or (x == 0 and y == 0):
            continue
        frz = int(raw[base + 0x26]) | (int(raw[base + 0x27]) << 8)
        out.append(RipperInfo(slot=slot, x=x, y=y, freeze_timer=frz))
    return tuple(out)


def _ripper_at(env: Any, target_y: int, *, tol: int = 14) -> RipperInfo | None:
    cands = [r for r in _read_rippers(env) if abs(r.y - target_y) <= tol]
    return min(cands, key=lambda r: (abs(r.y - target_y), r.slot)) if cands else None


def _has_item(st: ram.SuperMetroidState, mask: int) -> bool:
    return bool(int(st.equipped_items) & mask)


def _has_beam(st: ram.SuperMetroidState, mask: int) -> bool:
    return bool(int(st.equipped_beams) & mask)


def _is_morphed(st: ram.SuperMetroidState) -> bool:
    return int(st.pose) in _MORPH_POSES or int(st.movement_type) == 0x04


def _is_spinning(st: ram.SuperMetroidState) -> bool:
    return int(st.pose) in _SPIN_POSES or int(st.movement_type) == 0x03


def _unmorph_clean(session: Any, *, max_frames: int = 32, deadline: float | None = None) -> None:
    for f in range(max_frames):
        if _aborted(session, deadline):
            return
        st = session.state
        if not _is_morphed(st) and int(st.pose) not in (0x27, 0x28):  # also stand up from crouch
            return
        _step(session, *(() if f % 2 == 1 else ("UP",)), reason="rt_unmorph")


def _launch_spin_jump(
    session: Any,
    dir_btn: str,
    *,
    cd: ram.RoomClipdata | None = None,
    deadline: float | None = None,
) -> None:
    """Launch a true spin jump in ``dir_btn`` (building running velocity first)."""
    _unmorph_clean(session, max_frames=20, deadline=deadline)
    if cd is None:
        cd = _read_clip(session.env)
    opp = "LEFT" if dir_btn == "RIGHT" else "RIGHT"
    # If pressed directly against the wall in dir_btn, back up briefly so we can accelerate!
    st = session.state
    blocked = _wall_right(cd, int(st.samus_x), int(st.samus_y)) if dir_btn == "RIGHT" else _wall_left(cd, int(st.samus_x), int(st.samus_y))
    if blocked:
        for _ in range(8):
            if _aborted(session, deadline):
                return
            _step(session, opp, reason="rt_spin_backup")
    step_sign = 1 if dir_btn == "RIGHT" else -1
    for _ in range(8):
        if _aborted(session, deadline):
            return
        st = session.state
        if not _grounded(st):
            break
        sx, sy = int(st.samus_x), int(st.samus_y)
        # Never run off a narrow ledge cliff (e.g. row 38 x=80..111) before pressing A!
        ahead_floor = _is_solid(cd, (sx + step_sign * 10) // 16, (sy + 24) // 16)
        if not ahead_floor and int(st.movement_type) == 0x01:
            break
        hit = _wall_right(cd, sx, sy) if dir_btn == "RIGHT" else _wall_left(cd, sx, sy)
        if hit and int(st.movement_type) == 0x01:
            break
        _step(session, dir_btn, "B", reason="rt_spin_run")
        if int(session.state.movement_type) == 0x01 and int(session.state.velocity_x) >= 1:
            break
    _step(session, dir_btn, "B", "A", reason="rt_spin_jump")


def _morph_clean(session: Any, *, max_frames: int = 24, deadline: float | None = None) -> bool:
    for f in range(max_frames):
        if _aborted(session, deadline):
            return False
        if _is_morphed(session.state):
            return True
        _step(session, *(() if f % 2 == 1 else ("DOWN",)), reason="rt_morph")
    return _is_morphed(session.state)


def _walk_to_x(
    session: Any,
    target_x: int,
    *,
    tol: int = 4,
    run: bool = False,
    max_frames: int = 100,
    y_band: tuple[int, int] | None = None,
    deadline: float | None = None,
) -> bool:
    for _ in range(max_frames):
        if _aborted(session, deadline):
            return False
        st = session.state
        if y_band is not None and not (y_band[0] <= int(st.samus_y) <= y_band[1]):
            return False
        dx = int(target_x) - int(st.samus_x)
        if abs(dx) <= tol:
            return True
        d = "RIGHT" if dx > 0 else "LEFT"
        if run:
            _step(session, d, "B", reason="rt_run_x")
        else:
            _step(session, d, reason="rt_walk_x")
    return abs(int(session.state.samus_x) - int(target_x)) <= tol


def _race_candidates(
    session: Any,
    candidates: Sequence[tuple[str, Callable[[], bool]]],
    *,
    deadline: float | None = None,
    damage_weight: int = 1000,
    accept_zero_damage_immediately: bool = True,
) -> tuple[bool, str]:
    """Run candidate strategies from the live snapshot; keep the cleanest winner.

    Scores each winning candidate by ``damage_taken * damage_weight + frames``.
    Restores the pre-race snapshot bit-exact if every candidate fails.
    """
    snap, frame0 = _snapshot(session)
    hp0 = int(session.state.health)
    if snap is None:
        # LiveGuardEnv: single-pass execution without save/restore lookahead.
        if not candidates or _deadline_hit(deadline):
            return False, "all_candidates_failed"
        name, fn = candidates[0]
        try:
            ok = bool(fn())
        except (RuntimeError, TimeoutError):
            ok = False
        st = session.state
        if ok and int(st.room_id) == ROOM_RED_TOWER and int(st.health) > 0 and not bool(getattr(st, "dead", False)):
            return True, name
        return False, "all_candidates_failed"
    best_score: int | None = None
    best_snap: bytes | None = None
    best_actions: list[Any] | None = None
    best_frame: int = frame0
    best_name: str = ""
    rec = getattr(session, "frames", None)
    recording = isinstance(rec, list)

    for name, fn in candidates:
        if _deadline_hit(deadline):
            break
        _restore(session, snap, frame0)
        ok = False
        try:
            ok = bool(fn())
        except (RuntimeError, TimeoutError):
            ok = False
        st = session.state
        if ok and int(st.room_id) == ROOM_RED_TOWER and int(st.health) > 0 and not bool(getattr(st, "dead", False)):
            dmg = max(0, hp0 - int(st.health))
            used = max(0, int(getattr(session, "frame", frame0)) - frame0)
            score = dmg * damage_weight + used
            if best_score is None or score < best_score:
                best_score = score
                best_snap = session.env.em.get_state()
                best_frame = int(getattr(session, "frame", frame0))
                best_actions = list(rec[frame0:best_frame]) if recording else None
                best_name = name
            if accept_zero_damage_immediately and dmg == 0:
                break

    if best_snap is not None:
        session.env.em.set_state(best_snap)
        session.frame = best_frame
        if recording and best_actions is not None:
            del rec[frame0:]
            rec.extend(best_actions)
        if hasattr(session, "sync_state"):
            session.sync_state()
        else:
            session.state = ram.parse_env_state(session.env, frame=best_frame)
        return True, best_name

    _restore(session, snap, frame0)
    return False, "all_candidates_failed"


# ---------------------------------------------------------------------------
# Public identification / routing helpers
# ---------------------------------------------------------------------------


def resolve_red_tower_door(
    target_px: tuple[int, int] | None,
    *,
    to_node: int | None = None,
) -> RedTowerDoor | None:
    """Resolve a Red Tower door from ``to_node`` or ``target_px``."""
    if to_node is not None and int(to_node) in RED_TOWER_DOORS:
        return RED_TOWER_DOORS[int(to_node)]
    if target_px is None or len(target_px) < 2:
        return None
    tx, ty = int(target_px[0]), int(target_px[1])
    best = min(
        RED_TOWER_DOORS.values(),
        key=lambda d: math.hypot(d.pos_px[0] - tx, d.pos_px[1] - ty),
    )
    if math.hypot(best.pos_px[0] - tx, best.pos_px[1] - ty) <= 80.0:
        return best
    return None


def classify_zone(samus_x: int, samus_y: int) -> str:
    """Map live room pixels ``(samus_x, samus_y)`` to a Red Tower zone."""
    x, y = int(samus_x), int(samus_y)
    if y <= 156:
        return "top"
    if y <= 604:
        return "upper_shaft"
    if y <= 1180:
        return "n1"
    if y <= 1584:
        return "mid_shaft"
    if y <= 1700 and x <= 68:
        return "n2"
    if y <= 1690:
        return "mid_junction"
    if y <= 1775:
        return "upper_sbend"
    if y <= 1905:
        return "lower_sbend"
    return "bottom"


def _detect_door_lock(session: Any, door: RedTowerDoor, explicit_lock: str | None) -> str:
    if explicit_lock:
        norm = explicit_lock.strip().lower()
        if norm and norm != "blue":
            return norm
    env = getattr(session, "env", None)
    if env is not None and hasattr(env, "get_ram"):
        raw = np.asarray(env.get_ram(), dtype=np.uint8)
        best_plm = None
        best_dist = 48.0
        for dp in plm.door_plms(raw):
            dist = math.hypot(dp.px - door.cap_px[0], dp.py - door.cap_px[1])
            if dist <= best_dist:
                best_dist = dist
                best_plm = dp
        if best_plm is not None:
            cls = plm.classify_door_plm(best_plm.plm_id)
            if cls is not None and cls[0]:
                return str(cls[0]).strip().lower()
    return (explicit_lock or "blue").strip().lower() or "blue"


def can_handle_red_tower(
    session_or_state: Any,
    target_px: tuple[int, int] | None,
    *,
    goal_kind: str = "door",
    to_node: int | None = None,
    from_node: int | None = None,
    lock_color: str | None = None,
) -> bool:
    """Return True if ``solve_red_tower`` owns this Red Tower goal."""
    _ = (from_node, lock_color)
    if goal_kind != "door":
        return False
    st = _state_of(session_or_state)
    if st is None or int(getattr(st, "room_id", 0)) != ROOM_RED_TOWER:
        return False
    return resolve_red_tower_door(target_px, to_node=to_node) is not None


# ---------------------------------------------------------------------------
# Generic Space-Jump, Ice-Ripper, Chimney-WJ, and IBJ primitives
# ---------------------------------------------------------------------------


def _sj_fly_to(
    session: Any,
    target_x: int | Callable[[int], int],
    target_y: int,
    *,
    x_tol: int = 18,
    y_tol: int = 14,
    x_deadband: int = 4,
    dodge_rippers: bool = False,
    dodge_x_bounds: tuple[int, int] = (52, 204),
    dodge_y_min: int = 0,
    dodge_y_max: int = 2600,
    dodge_prox: int = 48,
    max_frames: int = 420,
    land_stop: Callable[[ram.SuperMetroidState], bool] | None = None,
    deadline: float | None = None,
) -> bool:
    """Space-Jump cleanly toward ``(target_x, target_y)`` with optional Ripper dodge."""
    _unmorph_clean(session, max_frames=20, deadline=deadline)
    cd = _read_clip(session.env)

    def _want_x(sy: int) -> int:
        return int(target_x(sy)) if callable(target_x) else int(target_x)

    def _pick_dir(sx: int, sy: int) -> str:
        tx0 = _want_x(sy)
        pref = "RIGHT" if sx < tx0 else "LEFT"
        opp = "LEFT" if pref == "RIGHT" else "RIGHT"
        hit = _wall_right(cd, sx, sy) if pref == "RIGHT" else _wall_left(cd, sx, sy)
        return opp if hit else pref

    st = session.state
    if _grounded(st):
        _launch_spin_jump(session, _pick_dir(int(st.samus_x), int(st.samus_y)), cd=cd, deadline=deadline)
    prev_a = True
    prev_rip_x: dict[int, int] = {}
    latched_side: dict[int, int] = {}
    for _ in range(max_frames):
        if _aborted(session, deadline):
            return False
        st = session.state
        if land_stop is not None and land_stop(st):
            return True
        sx, sy = int(st.samus_x), int(st.samus_y)
        tx = _want_x(sy)
        if land_stop is None and abs(sx - tx) <= x_tol and abs(sy - target_y) <= y_tol:
            return True
        if _grounded(st):
            latched_side.clear()
            _launch_spin_jump(session, _pick_dir(sx, sy), cd=cd, deadline=deadline)
            prev_a = True
            continue
        if dodge_rippers and dodge_y_min <= sy <= dodge_y_max:
            lo_x, hi_x = dodge_x_bounds
            rips = _read_rippers(session.env)
            threats = [
                rip for rip in rips
                if rip.freeze_timer == 0 and -105 <= (rip.y - sy) <= 14
            ]
            if threats:
                nearest = min(threats, key=lambda r: abs(r.y - sy))
                vx = nearest.x - prev_rip_x.get(nearest.slot, nearest.x)
                dy_abs = max(0, sy - nearest.y)
                lead = min(20, max(6, dy_abs // 4))
                pred_x = max(lo_x, min(hi_x, nearest.x + vx * lead))
                if nearest.slot in latched_side:
                    tx = latched_side[nearest.slot]
                elif abs(pred_x - sx) < dodge_prox or abs(nearest.x - sx) < dodge_prox:
                    left_room = pred_x - lo_x
                    right_room = hi_x - pred_x
                    chosen = hi_x if right_room >= left_room else lo_x
                    latched_side[nearest.slot] = chosen
                    tx = chosen
            # Forget latches for Rippers we have safely passed above.
            for slot in list(latched_side):
                match = next((r for r in rips if r.slot == slot), None)
                if match is None or sy < match.y - 16 or sy > match.y + 130:
                    latched_side.pop(slot, None)
            prev_rip_x = {rip.slot: rip.x for rip in rips}
        if _is_spinning(st):
            # Use _is_spinning (not movement_type==3 alone) so incidental wall-jump launch
            # frames (pose 0x83/0x84, mv=0x14) near shaft walls keep holding A instead of aborting rise!
            vdir, vy = int(st.vertical_direction), int(st.velocity_y)
            want_a = (vdir == 1 and vy >= 1) or (vdir == 2 and vy >= 2 and not prev_a)
            if sy < target_y - 16 and not (dodge_rippers and sy > target_y + 20):
                want_a = False
        else:
            # Lost spin (e.g. knockback or non-spin launch): fall cleanly to ground to re-launch spin.
            want_a = False
        btns: list[str] = ["A"] if want_a else []
        if sx < tx - x_deadband:
            btns.append("RIGHT")
        elif sx > tx + x_deadband:
            btns.append("LEFT")
        _step(session, *btns, reason="rt_sj_fly")
        prev_a = want_a
    return False


def _chimney_wj_climb(
    session: Any,
    *,
    target_y: int,
    land_x: int,
    land_y: int,
    land_x_range: tuple[int, int],
    land_y_range: tuple[int, int],
    first_dir: str = "LEFT",
    launch_x: int | None = None,
    wait_frames: int = 0,
    max_frames: int = 360,
    allow_midair_stop_y: int | None = None,
    deadline: float | None = None,
) -> bool:
    """Alternating chimney wall-jump climb between two walls, then land on a ledge."""
    _unmorph_clean(session, max_frames=20, deadline=deadline)
    if wait_frames > 0:
        for _ in range(wait_frames):
            if _aborted(session, deadline):
                return False
            _step(session, reason="rt_cwj_wait")

    cd = _read_clip(session.env)
    if launch_x is not None and _grounded(session.state):
        _walk_to_x(session, launch_x, tol=6, max_frames=70, deadline=deadline)

    def _launch() -> None:
        _launch_spin_jump(session, first_dir, cd=cd, deadline=deadline)

    cur_dir = first_dir
    if _grounded(session.state):
        _launch()
    prev_x = int(session.state.samus_x)
    same_x = 0
    kick_cd = 6
    check_rem = 0
    check_away = ""

    for _ in range(max_frames):
        if _aborted(session, deadline):
            return False
        st = session.state
        sx, sy = int(st.samus_x), int(st.samus_y)
        if allow_midair_stop_y is not None and sy <= allow_midair_stop_y:
            return True
        if _grounded(st) and land_x_range[0] <= sx <= land_x_range[1] and land_y_range[0] <= sy <= land_y_range[1]:
            return True

        # Above target crest: steer onto landing ledge cleanly!
        if sy <= target_y:
            d = "RIGHT" if sx < land_x - 3 else ("LEFT" if sx > land_x + 3 else None)
            hold_a = ("A",) if (int(st.vertical_direction) == 1 and sy > land_y - 12) else ()
            _step(session, *((d,) if d else ()), *hold_a, reason="rt_cwj_crest")
            continue

        same_x = same_x + 1 if sx == prev_x else 0
        prev_x = sx
        if kick_cd > 0:
            kick_cd -= 1

        if _grounded(st):
            check_rem = 0
            cur_dir = first_dir
            if launch_x is not None and abs(sx - launch_x) > 16:
                d = "RIGHT" if sx < launch_x else "LEFT"
                _step(session, d, "B", reason="rt_cwj_realign")
            else:
                _launch()
                kick_cd = 6
            continue

        if check_rem > 0:
            check_rem -= 1
            if check_rem == 0:
                _step(session, check_away, "A", reason="rt_cwj_kick")
                cur_dir = check_away
                kick_cd = 10
            else:
                _step(session, check_away, reason="rt_cwj_check")
            continue

        if kick_cd == 0 and same_x >= 1 and _is_spinning(st):
            if cur_dir == "LEFT" and _wall_left(cd, sx, sy):
                _step(session, "RIGHT", reason="rt_cwj_check_l")
                check_rem = 2
                check_away = "RIGHT"
                continue
            if cur_dir == "RIGHT" and _wall_right(cd, sx, sy):
                _step(session, "LEFT", reason="rt_cwj_check_r")
                check_rem = 2
                check_away = "LEFT"
                continue

        hold_a = ("A",) if int(st.vertical_direction) == 1 else ()
        _step(session, cur_dir, *hold_a, reason="rt_cwj_air")
    return False


def _single_wall_wj_climb(
    session: Any,
    *,
    wall_side: str,
    target_y: int,
    land_x: int,
    land_x_range: tuple[int, int],
    land_y_range: tuple[int, int],
    away_frames: int = 8,
    launch_x: int | None = None,
    wait_frames: int = 0,
    max_frames: int = 320,
    deadline: float | None = None,
) -> bool:
    """Single-wall wall-jump climb up one flat vertical wall, then crest onto ledge."""
    _unmorph_clean(session, max_frames=16, deadline=deadline)
    if wait_frames > 0:
        for _ in range(wait_frames):
            if _aborted(session, deadline):
                return False
            _step(session, reason="rt_swj_wait")

    cd = _read_clip(session.env)
    to_w = wall_side
    away_w = "LEFT" if wall_side == "RIGHT" else "RIGHT"
    if launch_x is not None and _grounded(session.state):
        _walk_to_x(session, launch_x, tol=6, max_frames=70, deadline=deadline)

    def _launch() -> None:
        _launch_spin_jump(session, to_w, cd=cd, deadline=deadline)

    if _grounded(session.state):
        _launch()
    mode = "TO_WALL"
    mode_f = 0
    prev_x = int(session.state.samus_x)
    same_x = 0
    kick_cd = 6

    for _ in range(max_frames):
        if _aborted(session, deadline):
            return False
        st = session.state
        sx, sy = int(st.samus_x), int(st.samus_y)
        if _grounded(st) and land_x_range[0] <= sx <= land_x_range[1] and land_y_range[0] <= sy <= land_y_range[1]:
            return True
        if sy <= target_y:
            d = "RIGHT" if sx < land_x - 3 else ("LEFT" if sx > land_x + 3 else None)
            hold_a = ("A",) if (int(st.vertical_direction) == 1 and sy > land_y_range[0] - 28) else ()
            if d:
                _step(session, d, "B", *hold_a, reason="rt_swj_crest")
            else:
                _step(session, *hold_a, reason="rt_swj_crest")
            continue

        same_x = same_x + 1 if sx == prev_x else 0
        prev_x = sx
        if kick_cd > 0:
            kick_cd -= 1

        if _grounded(st):
            mode, mode_f = "TO_WALL", 0
            if launch_x is not None and abs(sx - launch_x) > 16:
                d = "RIGHT" if sx < launch_x else "LEFT"
                _step(session, d, "B", reason="rt_swj_realign")
            else:
                _launch()
                kick_cd = 6
            continue

        if mode == "TO_WALL":
            hit = _wall_right(cd, sx, sy) if to_w == "RIGHT" else _wall_left(cd, sx, sy)
            if kick_cd == 0 and same_x >= 1 and hit and _is_spinning(st):
                _step(session, away_w, reason="rt_swj_check0")
                mode, mode_f = "CHECK", 0
            else:
                hold_a = ("A",) if int(st.vertical_direction) == 1 else ()
                _step(session, to_w, *hold_a, reason="rt_swj_to")
        elif mode == "CHECK":
            mode_f += 1
            if mode_f >= 2:
                _step(session, away_w, "A", reason="rt_swj_kick")
                mode, mode_f, kick_cd = "AWAY", 0, 10
            else:
                _step(session, away_w, reason="rt_swj_check1")
        else:  # AWAY
            mode_f += 1
            if mode_f >= away_frames:
                mode, mode_f = "TO_WALL", 0
                hold_a = ("A",) if int(st.vertical_direction) == 1 else ()
                _step(session, to_w, *hold_a, reason="rt_swj_turn")
            else:
                hold_a = ("A",) if int(st.vertical_direction) == 1 else ()
                _step(session, away_w, *hold_a, reason="rt_swj_away")
    return False


def _freeze_ripper_above(
    session: Any,
    target_y: int,
    *,
    support_y: int | None,
    stand_x: int | None,
    want_x_range: tuple[int, int],
    min_dx: int = 0,
    max_dx: int = 56,
    max_frames: int = 340,
    deadline: float | None = None,
) -> int | None:
    """Freeze the Ripper at ``target_y`` inside ``want_x_range`` using Ice Beam."""
    skills.ensure_weapon_selected(session, skills.WEAPON_BEAM, max_frames=20)
    if support_y is None and stand_x is not None:
        if not _walk_to_x(session, stand_x, tol=4, max_frames=90, deadline=deadline):
            return None
        for _ in range(4):
            if _aborted(session, deadline):
                return None
            _step(session, reason="rt_ice_brake")

    for f in range(max_frames):
        if _aborted(session, deadline):
            return None
        st = session.state
        if support_y is not None:
            sup = _ripper_at(session.env, support_y)
            if sup is None or sup.freeze_timer < 14:
                return None
            if int(st.samus_y) > support_y - 8:
                return None
        tgt = _ripper_at(session.env, target_y)
        if tgt is None:
            _step(session, reason="rt_ice_wait_spawn")
            continue
        sx = int(st.samus_x)
        in_x = want_x_range[0] <= tgt.x <= want_x_range[1]
        adx = abs(tgt.x - sx)
        in_dx = (support_y is None and stand_x is not None) or (min_dx <= adx <= max_dx)
        if tgt.freeze_timer > 45 and in_x and (support_y is None or adx <= max_dx):
            return tgt.x
        dx = tgt.x - sx
        dy = int(st.samus_y) - tgt.y
        if support_y is None and stand_x is not None:
            if in_x and adx <= 10:
                _step(session, *(("UP", "X") if f % 4 < 2 else ("UP",)), reason="rt_ice_up_floor")
            else:
                _step(session, "UP", reason="rt_ice_wait_floor")
        else:
            # Straight UP hits Rippers up to ~18px off-center (12px Ripper half-width + 6px beam radius).
            if in_x and in_dx and adx <= 18:
                _step(session, *(("UP", "X") if f % 4 < 2 else ("UP",)), reason="rt_ice_up")
            elif in_x and in_dx and (dy - 48) <= adx <= (dy + 36):
                want_right = dx > 0
                if bool(st.facing_right) != want_right:
                    _step(session, "RIGHT" if want_right else "LEFT", reason="rt_ice_face")
                else:
                    _step(session, *(("R", "X") if f % 4 < 2 else ("R",)), reason="rt_ice_diag")
            elif support_y is not None:
                sup = _ripper_at(session.env, support_y)
                assert sup is not None
                want_sx = max(sup.x - 9, min(sup.x + 9, tgt.x))
                if sx < want_sx - 2:
                    _step(session, "RIGHT", reason="rt_ice_inch_r")
                elif sx > want_sx + 2:
                    _step(session, "LEFT", reason="rt_ice_inch_l")
                else:
                    _step(session, "UP", reason="rt_ice_wait_sup")
            else:
                # Standing on a solid ledge (e.g. (229, 2091) or (96, 587)), aim diagonally toward target.
                want_right = dx > 0
                if bool(st.facing_right) != want_right:
                    _step(session, "RIGHT" if want_right else "LEFT", reason="rt_ice_ledge_face")
                else:
                    _step(session, "R", reason="rt_ice_ledge_aim")
    return None


def _jump_onto_frozen_ripper(
    session: Any,
    target_y: int,
    frozen_x: int,
    *,
    step_off_floor: bool = False,
    shaft_center: int = 128,
    use_wj_side: str | None = None,
    max_frames: int = 130,
    deadline: float | None = None,
) -> bool:
    """Jump onto a frozen Ripper at ``(frozen_x, target_y)`` (land ``y = target_y - 25``)."""
    land_y = int(target_y) - 25
    for _ in range(4):
        if _aborted(session, deadline):
            return False
        _step(session, reason="rt_ice_drop_aim")

    if step_off_floor:
        off_x = frozen_x + 26 if frozen_x < shaft_center + 12 else frozen_x - 26
        _walk_to_x(session, off_x, tol=4, max_frames=36, deadline=deadline)
        for _ in range(4):
            if _aborted(session, deadline):
                return False
            d = "RIGHT" if int(session.state.samus_x) < frozen_x else "LEFT"
            _step(session, d, reason="rt_ice_step_brake")
    else:
        # When jumping from a frozen Ripper onto another directly/nearly overhead, step ~10px
        # toward the open side on our current support so we clear the target's underside cleanly!
        st_pre = session.state
        sx_pre = int(st_pre.samus_x)
        if abs(sx_pre - frozen_x) < 16:
            away_d = "RIGHT" if sx_pre >= frozen_x else "LEFT"
            if abs(sx_pre - frozen_x) < 3:
                away_d = "RIGHT" if frozen_x < shaft_center else "LEFT"
            for _ in range(8):
                if _aborted(session, deadline) or not _grounded(session.state):
                    break
                if abs(int(session.state.samus_x) - frozen_x) >= 20:
                    break
                _step(session, away_d, reason="rt_ice_sup_offset")

    st0 = session.state
    has_hj = _has_item(st0, ram.HI_JUMP_MASK)
    sx0 = int(st0.samus_x)
    dy_need = int(st0.samus_y) - land_y

    if not has_hj and dy_need > 100 and use_wj_side is not None:
        cd = _read_clip(session.env)
        to_w = use_wj_side
        away_w = "LEFT" if to_w == "RIGHT" else "RIGHT"
        _step(session, to_w, "B", "A", reason="rt_ice_wj_launch")
        kicked = False
        prev_x, same_x = sx0, 0
        for f in range(1, max_frames):
            if _aborted(session, deadline):
                return False
            st = session.state
            sx, sy = int(st.samus_x), int(st.samus_y)
            same_x = same_x + 1 if sx == prev_x else 0
            prev_x = sx
            if _grounded(st) and abs(sy - land_y) <= 10 and abs(sx - frozen_x) <= 22:
                return True
            if _grounded(st) and f > 12:
                return False
            if not kicked:
                hit = _wall_right(cd, sx, sy) if to_w == "RIGHT" else _wall_left(cd, sx, sy)
                if hit and same_x >= 1 and _is_spinning(st):
                    _step(session, away_w, reason="rt_ice_wj_chk0")
                    _step(session, away_w, reason="rt_ice_wj_chk1")
                    _step(session, away_w, "A", reason="rt_ice_wj_kick")
                    kicked = True
                    continue
                hold_a = ("A",) if int(st.vertical_direction) == 1 else ()
                _step(session, to_w, *hold_a, reason="rt_ice_wj_to")
            else:
                d = "RIGHT" if sx < frozen_x - 3 else ("LEFT" if sx > frozen_x + 3 else None)
                hold_a = ("A",) if (int(st.vertical_direction) == 1 and sy > land_y - 20) else ()
                _step(session, *((d,) if d else ()), *hold_a, reason="rt_ice_wj_land")
        return False

    if has_hj and dy_need > 116:
        for _ in range(5):
            if _aborted(session, deadline):
                return False
            _step(session, "DOWN", reason="rt_ice_crouch")

    clear_dir = "RIGHT" if sx0 >= frozen_x else "LEFT"
    if abs(sx0 - frozen_x) < 4:
        clear_dir = "RIGHT" if frozen_x < shaft_center else "LEFT"
    big_gap = abs(sx0 - frozen_x) >= 38
    if big_gap:
        _step(session, "RIGHT" if frozen_x > sx0 else "LEFT", "A", reason="rt_ice_spin_hop")
    else:
        _step(session, "A", reason="rt_ice_stand_hop")

    for f in range(1, max_frames):
        if _aborted(session, deadline):
            return False
        st = session.state
        sx, sy = int(st.samus_x), int(st.samus_y)
        if _grounded(st) and abs(sy - land_y) <= 10 and abs(sx - frozen_x) <= 22:
            return True
        if _grounded(st) and f > 12:
            return False
        still_rising = int(st.vertical_direction) == 1 and sy > land_y - 18 and f < 38
        hold_a = ("A",) if still_rising else ()
        dx = frozen_x - sx
        if not big_gap and sy > target_y - 4:
            if abs(dx) < 22:
                _step(session, clear_dir, *hold_a, reason="rt_ice_clear")
            elif abs(dx) > 28:
                _step(session, "RIGHT" if dx > 0 else "LEFT", *hold_a, reason="rt_ice_close")
            else:
                _step(session, *hold_a, reason="rt_ice_rise")
        else:
            if dx > 2:
                _step(session, "RIGHT", *hold_a, reason="rt_ice_track_r")
            elif dx < -2:
                _step(session, "LEFT", *hold_a, reason="rt_ice_track_l")
            else:
                _step(session, *hold_a, reason="rt_ice_drop")
    return False


# ---------------------------------------------------------------------------
# Segment 1: Bottom (y=2443) -> Lower S-bend tunnel floor (y=1883, x=80..127)
# ---------------------------------------------------------------------------


def _settle_bottom_floor(session: Any, *, deadline: float | None = None) -> bool:
    """Settle safely onto the bottom floor away from n3/n4 door caps."""
    _unmorph_clean(session, max_frames=16, deadline=deadline)
    for _ in range(50):
        if _aborted(session, deadline):
            return False
        st = session.state
        if _grounded(st) and 56 <= int(st.samus_x) <= 200 and int(st.samus_y) >= 2430:
            return True
        d = "LEFT" if int(st.samus_x) > 165 else ("RIGHT" if int(st.samus_x) < 90 else None)
        _step(session, *((d,) if d else ()), reason="rt_settle_bot")
    st = session.state
    return _grounded(st) and 44 <= int(st.samus_x) <= 212


def _climb_lower_space_jump(session: Any, *, deadline: float | None = None) -> bool:
    if not _settle_bottom_floor(session, deadline=deadline):
        return False

    def _trial(wait_f: int, cut_vy: int, x_bias: int) -> bool:
        _walk_to_x(session, 152, tol=10, run=True, max_frames=60, deadline=deadline)
        for _ in range(wait_f):
            if _aborted(session, deadline):
                return False
            _step(session, reason="rt_lsj_wait")
        cd = _read_clip(session.env)
        if _grounded(session.state):
            _launch_spin_jump(session, "LEFT" if int(session.state.samus_x) > 152 else "RIGHT", cd=cd, deadline=deadline)
        prev_a = True
        for _ in range(480):
            if _aborted(session, deadline):
                return False
            st = session.state
            sx, sy = int(st.samus_x), int(st.samus_y)
            if _grounded(st) and 80 <= sx <= 132 and 1872 <= sy <= 1894:
                return True
            if sy <= 1886 and 80 <= sx <= 122:
                return _land_tunnel_floor(session, deadline=deadline)
            if _grounded(st):
                _launch_spin_jump(session, "RIGHT" if sx < 152 else "LEFT", cd=cd, deadline=deadline)
                prev_a = True
                continue
            if not _is_spinning(st):
                return False
            tx = 104 if sy <= 1888 else 152
            if 1995 <= sy <= 2430:
                rips = [r for r in _read_rippers(session.env) if r.freeze_timer == 0 and -76 <= (r.y - sy) <= 14]
                if rips:
                    nr = min(rips, key=lambda r: abs(r.y - sy))
                    if abs(nr.x - sx) < 48:
                        tx = 186 if (nr.x + x_bias) <= 148 else 112
            vdir, vy = int(st.vertical_direction), int(st.velocity_y)
            want_a = (vdir == 1 and vy >= cut_vy) or (vdir == 2 and vy >= 2 and not prev_a)
            if sy < 1852:
                want_a = False
            btns = ["A"] if want_a else []
            if sx < tx - 3:
                btns.append("RIGHT")
            elif sx > tx + 3:
                btns.append("LEFT")
            _step(session, *btns, reason="rt_lsj_fly")
            prev_a = want_a
        return False

    has_hj = _has_item(session.state, ram.HI_JUMP_MASK)
    cuts = (1, 0, 2) if has_hj else (0, 1, 2)
    cands = [
        (f"lsj_c{c}_b{b}_w{w}", (lambda w=w, c=c, b=b: _trial(w, c, b)))
        for c in cuts
        for b in (0, -20, 20)
        for w in (0, 20, 40)
    ]
    ok, _ = _race_candidates(session, cands, deadline=deadline, accept_zero_damage_immediately=True)
    return ok


def _land_tunnel_floor(session: Any, *, deadline: float | None = None) -> bool:
    for _ in range(90):
        if _aborted(session, deadline):
            return False
        st = session.state
        sx, sy = int(st.samus_x), int(st.samus_y)
        if _grounded(st) and 80 <= sx <= 132 and 1872 <= sy <= 1894:
            return True
        if sy > 1920:
            return False
        d = "LEFT" if sx > 106 else ("RIGHT" if sx < 94 else None)
        _step(session, *((d,) if d else ()), reason="rt_land_tun")
    return False


def _climb_lower_ice_trial(
    session: Any,
    r1x: int,
    *,
    wait_f: int = 0,
    min_dx2: int = 0,
    deadline: float | None = None,
) -> bool:
    """Ice-Ripper lower climb using permanent right-wall ledge (229, 2091)."""
    for _ in range(wait_f):
        if _aborted(session, deadline):
            return False
        _step(session, reason="rt_ice_start_wait")
    st0 = session.state
    has_hj = _has_item(st0, ram.HI_JUMP_MASK)
    cd = _read_clip(session.env)

    # 1. R1 (y=2376) -> R2 (y=2280) -> R3 (y=2184, right side)
    fx1 = _freeze_ripper_above(session, 2376, support_y=None, stand_x=r1x, want_x_range=(r1x - 14, r1x + 14), deadline=deadline)
    if fx1 is None or not _jump_onto_frozen_ripper(session, 2376, fx1, step_off_floor=True, deadline=deadline):
        return False
    fx2 = _freeze_ripper_above(
        session, 2280, support_y=2376, stand_x=None, want_x_range=(96, 212),
        min_dx=min_dx2, max_dx=60, deadline=deadline,
    )
    if fx2 is None or not _jump_onto_frozen_ripper(session, 2280, fx2, deadline=deadline):
        return False
    fx3 = _freeze_ripper_above(
        session, 2184, support_y=2280, stand_x=None, want_x_range=(155, 214),
        min_dx=min_dx2, max_dx=62, deadline=deadline,
    )
    if fx3 is None or not _jump_onto_frozen_ripper(session, 2184, fx3, deadline=deadline):
        return False

    # 2. Hop from R3 (y=2159) onto permanent solid ledge (229, 2091) at row 132 col 14.
    _step(session, "RIGHT", "A", reason="rt_r3_to_ledge")
    on_ledge = False
    for f in range(1, 90):
        if _aborted(session, deadline):
            return False
        st = session.state
        if _grounded(st) and 218 <= int(st.samus_x) <= 238 and 2084 <= int(st.samus_y) <= 2098:
            on_ledge = True
            break
        if _grounded(st) and f > 12:
            return False
        hold_a = ("A",) if (int(st.vertical_direction) == 1 and int(st.samus_y) > 2068 and f < 32) else ()
        _step(session, "RIGHT", *hold_a, reason="rt_r3_ledge_air")
    if not on_ledge:
        return False

    # 3. From permanent ledge (229, 2091): freeze R4 (y=2048) with diagonal Up-Left and hop onto it!
    ledge_snap, ledge_f = _snapshot(session)
    r4_ok = False
    fx4_used = 0
    for idx_r4, (r4_lo, r4_hi) in enumerate(((144, 188), (132, 196))):
        if idx_r4 > 0:
            if ledge_snap is None:
                break
            _restore(session, ledge_snap, ledge_f)
        fx4 = _freeze_ripper_above(
            session, 2048, support_y=None, stand_x=None, want_x_range=(r4_lo, r4_hi),
            min_dx=20, max_dx=100, deadline=deadline,
        )
        if fx4 is None:
            continue
        # Jump gently onto R4 (cap rise height with Hi-Jump so we don't bonk row 121 col 14 overhang!)
        for _ in range(4):
            _step(session, reason="rt_ledge_drop_aim")
        _step(session, "LEFT", "A", reason="rt_ledge_to_r4")
        land_y = 2023
        for f in range(1, 110):
            if _aborted(session, deadline):
                return False
            st = session.state
            sx, sy = int(st.samus_x), int(st.samus_y)
            if _grounded(st) and abs(sy - land_y) <= 10 and abs(sx - fx4) <= 22:
                r4_ok = True
                fx4_used = fx4
                break
            if _grounded(st) and f > 12:
                break
            max_rise_f = 18 if has_hj else 32
            hold_a = ("A",) if (int(st.vertical_direction) == 1 and sy > land_y - 14 and f < max_rise_f) else ()
            d = "RIGHT" if sx < fx4 - 2 else ("LEFT" if sx > fx4 + 2 else None)
            _step(session, *((d,) if d else ()), *hold_a, reason="rt_ledge_r4_air")
        if r4_ok:
            break
    if not r4_ok:
        return False

    # Step to left edge of R4 (aligned under row 119 opening cols 8..10, x=128..175).
    for _ in range(14):
        if _aborted(session, deadline):
            return False
        st = session.state
        if int(st.samus_x) <= max(138, fx4_used - 8) or not _grounded(st):
            break
        _step(session, "LEFT", reason="rt_r4_align")

    # 4. Hop from frozen R4 (y=2023) through row 119 opening (cols 8..10) onto tunnel floor (104, 1883)!
    r4_snap, r4_f = _snapshot(session)
    r4_tried = False
    if has_hj:
        for crouch in (True, False):
            if r4_tried:
                if r4_snap is None:
                    break
                _restore(session, r4_snap, r4_f)
            r4_tried = True
            if crouch:
                for _ in range(5):
                    _step(session, "DOWN", reason="rt_r4_crouch")
            _step(session, "A", reason="rt_r4_hj_jump")
            for f in range(1, 140):
                if _aborted(session, deadline):
                    return False
                st = session.state
                sx, sy = int(st.samus_x), int(st.samus_y)
                if _grounded(st) and sy <= 1894 and 80 <= sx <= 132:
                    return True
                if _grounded(st) and f > 16 and sy > 2050:
                    break
                hold_a = ("A",) if (int(st.vertical_direction) == 1 and sy > 1855 and f < 42) else ()
                tx = 104 if sy <= 1885 else 150
                d = "RIGHT" if sx < tx - 3 else ("LEFT" if sx > tx + 3 else None)
                _step(session, *((d,) if d else ()), *hold_a, reason="rt_r4_hj_air")

    # Universal spin-jump + 1 wall-kick inside cols 8..10 (works with OR without Hi-Jump!).
    for d0 in ("LEFT", "RIGHT"):
        for hold_away in (4, 8, 12):
            if r4_tried:
                if r4_snap is None:
                    return False
                _restore(session, r4_snap, r4_f)
            r4_tried = True
            _step(session, d0, "A", reason="rt_r4_wj_launch")
            kick_cd, cur_d, prev_x, same_x, kicks, kick_f = 6, d0, int(session.state.samus_x), 0, 0, 0
            for f in range(1, 160):
                if _aborted(session, deadline):
                    return False
                st = session.state
                sx, sy = int(st.samus_x), int(st.samus_y)
                same_x = same_x + 1 if sx == prev_x else 0
                prev_x = sx
                if kick_cd > 0:
                    kick_cd -= 1
                if _grounded(st) and sy <= 1894 and 80 <= sx <= 132:
                    return True
                if _grounded(st) and f > 16 and sy > 2050:
                    break
                if sy <= 1882:
                    d = "LEFT" if sx > 106 else ("RIGHT" if sx < 94 else None)
                    _step(session, *((d,) if d else ()), reason="rt_r4_wj_land")
                    continue
                if kicks > 0:
                    kick_f += 1
                    if kick_f >= hold_away:
                        hold_a = ("A",) if int(st.vertical_direction) == 1 else ()
                        _step(session, "LEFT", *hold_a, reason="rt_r4_wj_steer")
                        continue
                if kick_cd == 0 and sy <= 1965 and same_x >= 1:
                    if cur_d == "RIGHT" and _wall_right(cd, sx, sy):
                        _step(session, "LEFT", reason="rt_r4_chk0")
                        _step(session, "LEFT", reason="rt_r4_chk1")
                        _step(session, "LEFT", "A", reason="rt_r4_kick_l")
                        kick_cd, cur_d, kicks, kick_f = 12, "LEFT", kicks + 1, 0
                        continue
                    if cur_d == "LEFT" and _wall_left(cd, sx, sy):
                        _step(session, "RIGHT", reason="rt_r4_chk0")
                        _step(session, "RIGHT", reason="rt_r4_chk1")
                        _step(session, "RIGHT", "A", reason="rt_r4_kick_r")
                        kick_cd, cur_d, kicks, kick_f = 12, "RIGHT", kicks + 1, 0
                        continue
                hold_a = ("A",) if int(st.vertical_direction) == 1 else ()
                _step(session, cur_dir := cur_d, *hold_a, reason="rt_r4_wj_air")
    return False


def _climb_lower_ice_ladder(session: Any, *, deadline: float | None = None) -> bool:
    if not _settle_bottom_floor(session, deadline=deadline):
        return False
    has_hj = _has_item(session.state, ram.HI_JUMP_MASK)
    dx_modes = (22, 0) if has_hj else (0, 20)
    cands = [
        (
            f"ice_r1x{x}_w{w}_d{mdx}",
            (lambda x=x, w=w, mdx=mdx: _climb_lower_ice_trial(session, x, wait_f=w, min_dx2=mdx, deadline=deadline)),
        )
        for mdx in dx_modes
        for w in (0, 35, 70)
        for x in (160, 145, 175, 130, 190)
    ]
    ok, _ = _race_candidates(session, cands, deadline=deadline)
    return ok


def _climb_lower_hijump_wj_trial(
    session: Any,
    away_f: int,
    wait_f: int,
    *,
    deadline: float | None = None,
) -> bool:
    """Hi-Jump single-wall WJ up right wall to (229, 2091), then kick LEFT into cols 8..10."""
    if not _settle_bottom_floor(session, deadline=deadline):
        return False
    for _ in range(wait_f):
        if _aborted(session, deadline):
            return False
        _step(session, reason="rt_hjwj_wait")

    # Stage 1: Climb right wall onto permanent ledge (229, 2091)!
    ok_ledge = _single_wall_wj_climb(
        session,
        wall_side="RIGHT",
        target_y=2078,
        land_x=229,
        land_x_range=(218, 238),
        land_y_range=(2084, 2098),
        away_frames=away_f,
        launch_x=176,
        max_frames=360,
        deadline=deadline,
    )
    if not ok_ledge:
        return False

    # Stage 2: From (229, 2091), spin-jump LEFT + kick off col 15 -> soar through cols 8..10!
    cd = _read_clip(session.env)
    ledge_snap, ledge_f = _snapshot(session)
    for idx_ky, kick_y in enumerate((2025, 2005, 1985, 2045)):
        if idx_ky > 0:
            if ledge_snap is None:
                break
            _restore(session, ledge_snap, ledge_f)
        # Step slightly left to jump away from col 14 overhang, then bounce off col 15!
        _step(session, "LEFT", "A", reason="rt_hjwj_s2_launch")
        mode, mf, prev_x, same_x, kick_cd, kicked_out = "AWAY", 0, int(session.state.samus_x), 0, 6, False
        cur_d = "LEFT"
        for f in range(1, 260):
            if _aborted(session, deadline):
                return False
            st = session.state
            sx, sy = int(st.samus_x), int(st.samus_y)
            if _grounded(st) and sy <= 1894 and 80 <= sx <= 132:
                return True
            if _grounded(st) and f > 20 and sy > 2110:
                break
            if sy <= 1882:
                d = "LEFT" if sx > 106 else ("RIGHT" if sx < 94 else None)
                _step(session, *((d,) if d else ()), reason="rt_hjwj_s2_land")
                continue
            same_x = same_x + 1 if sx == prev_x else 0
            prev_x = sx
            if kick_cd > 0:
                kick_cd -= 1
            if kicked_out:
                if kick_cd == 0 and same_x >= 1 and sy <= 1965:
                    if cur_d == "LEFT" and _wall_left(cd, sx, sy):
                        _step(session, "RIGHT", reason="rt_hjwj_c0")
                        _step(session, "RIGHT", reason="rt_hjwj_c1")
                        _step(session, "RIGHT", "A", reason="rt_hjwj_cr")
                        kick_cd, cur_d = 12, "RIGHT"
                        continue
                    if cur_d == "RIGHT" and _wall_right(cd, sx, sy):
                        _step(session, "LEFT", reason="rt_hjwj_c0")
                        _step(session, "LEFT", reason="rt_hjwj_c1")
                        _step(session, "LEFT", "A", reason="rt_hjwj_cl")
                        kick_cd, cur_d = 12, "LEFT"
                        continue
                hold_a = ("A",) if int(st.vertical_direction) == 1 else ()
                _step(session, cur_d, "B", *hold_a, reason="rt_hjwj_chute")
                continue
            if mode == "AWAY":
                mf += 1
                if mf >= 7:
                    mode, mf = "TO_WALL", 0
                hold_a = ("A",) if int(st.vertical_direction) == 1 else ()
                _step(session, "LEFT", *hold_a, reason="rt_hjwj_s2_away")
            elif mode == "TO_WALL":
                if kick_cd == 0 and same_x >= 1 and _wall_right(cd, sx, sy):
                    _step(session, "LEFT", reason="rt_hjwj_s2_chk0")
                    _step(session, "LEFT", reason="rt_hjwj_s2_chk1")
                    _step(session, "LEFT", "B", "A", reason="rt_hjwj_s2_kick")
                    kick_cd = 10
                    if sy <= kick_y:
                        kicked_out, cur_d = True, "LEFT"
                    else:
                        mode, mf = "AWAY", 0
                else:
                    hold_a = ("A",) if int(st.vertical_direction) == 1 else ()
                    _step(session, "RIGHT", *hold_a, reason="rt_hjwj_s2_to")
    return False


def _climb_lower_ibj_trial(session: Any, center_x: int, wait_f: int, *, deadline: float | None = None) -> bool:
    """Exact NTSC p=26 IBJ straight up x=center_x through cols 8..10 onto tunnel floor (104, 1883)."""
    if not _settle_bottom_floor(session, deadline=deadline):
        return False
    if not _walk_to_x(session, center_x, tol=4, max_frames=80, deadline=deadline):
        return False
    for _ in range(wait_f):
        if _aborted(session, deadline):
            return False
        _step(session, reason="rt_ibj_wait")
    if not _morph_clean(session, deadline=deadline):
        return False
    skills.ensure_weapon_selected(session, skills.WEAPON_BEAM, max_frames=16)

    # Exact NTSC p=26 IBJ cadence (bomb every 26 frames); morph ball reaches row 119 floor at y<=1900.
    hp0 = int(session.state.health)
    best_y = int(session.state.samus_y)
    last_gain_t = 0
    for t in range(1450):
        if _aborted(session, deadline):
            return False
        st = session.state
        sx, sy = int(st.samus_x), int(st.samus_y)
        if sy <= 1900:
            for _ in range(95):
                if _aborted(session, deadline):
                    return False
                st2 = session.state
                if int(st2.samus_x) <= 116 and int(st2.samus_y) <= 1908:
                    break
                _step(session, "LEFT", reason="rt_ibj_top_l")
            _unmorph_clean(session, deadline=deadline)
            return _land_tunnel_floor(session, deadline=deadline)
        if sy < best_y - 12:
            best_y = sy
            last_gain_t = t
        elif t - last_gain_t > 240:
            return False
        # Abort early if knocked down badly by a Ripper so candidate race stays fast.
        if int(st.health) < hp0 - 15 and sy > best_y + 120:
            return False
        btns: list[str] = []
        if sx < center_x - 1:
            btns.append("RIGHT")
        elif sx > center_x + 1:
            btns.append("LEFT")
        if t % 26 == 0:
            btns.append("X")
        _step(session, *btns, reason="rt_ibj_p26")
    return False


def _climb_lower_shaft(session: Any, *, deadline: float | None = None) -> tuple[bool, str]:
    """Climb from Red Tower bottom (y=2443) onto the lower S-bend floor (y=1883)."""
    st = session.state
    has_sj = _has_item(st, ram.SPACE_JUMP_MASK)
    has_ice = _has_beam(st, ram.ICE_BEAM_MASK)
    has_hj = _has_item(st, ram.HI_JUMP_MASK)
    has_ibj = _has_item(st, ram.MORPH_BALL_MASK) and _has_item(st, ram.BOMBS_MASK)

    if has_sj:
        if _climb_lower_space_jump(session, deadline=deadline):
            return True, "lower_sj"
    if has_ice:
        if _climb_lower_ice_ladder(session, deadline=deadline):
            return True, "lower_ice"
    if has_hj:
        cands = [
            (f"hjwj_a{af}_w{wf}", (lambda af=af, wf=wf: _climb_lower_hijump_wj_trial(session, af, wf, deadline=deadline)))
            for af in (9, 11, 13)
            for wf in (0, 25, 50)
        ]
        ok, name = _race_candidates(session, cands, deadline=deadline)
        if ok:
            return True, f"lower_{name}"
    if has_ibj:
        cands = [
            (f"ibj_x{cx}_w{wf}", (lambda cx=cx, wf=wf: _climb_lower_ibj_trial(session, cx, wf, deadline=deadline)))
            for cx in (144, 158, 150)
            for wf in (50, 25, 0, 75)
        ]
        ok, name = _race_candidates(session, cands, deadline=deadline)
        if ok:
            return True, f"lower_{name}"
    return False, "lower_climb_failed"


# ---------------------------------------------------------------------------
# Segment 2: Lower S-bend (y=1883) -> Row 111 (y=1755) -> Shot blocks -> Mid Junction (y=1611)
# ---------------------------------------------------------------------------


def _climb_lower_to_upper_sbend(session: Any, *, deadline: float | None = None) -> bool:
    """Climb from row 119 floor (104, 1883) through cols 5..6 onto row 111 floor (152, 1755)."""
    st = session.state
    if _grounded(st) and 112 <= int(st.samus_x) <= 176 and 1744 <= int(st.samus_y) <= 1766:
        return True
    if _has_item(st, ram.SPACE_JUMP_MASK):
        ok = _sj_fly_to(
            session,
            lambda sy: 144 if sy <= 1748 else 96,
            1720,
            x_tol=16,
            y_tol=18,
            max_frames=300,
            land_stop=lambda s: int(s.samus_y) <= 1748 and 120 <= int(s.samus_x) <= 168,
            deadline=deadline,
        )
        if ok:
            for _ in range(70):
                if _aborted(session, deadline):
                    return False
                s = session.state
                if _grounded(s) and 112 <= int(s.samus_x) <= 176 and 1744 <= int(s.samus_y) <= 1766:
                    return True
                d = "RIGHT" if int(s.samus_x) < 154 else ("LEFT" if int(s.samus_x) > 162 else None)
                _step(session, *((d,) if d else ()), reason="rt_sbend_sj_land")

    # Works with ZERO items: single-wall WJ up col 4 (x=80), then crest RIGHT onto row 111 (152, 1755)!
    cands = [
        (
            f"sbend_swj_{af}",
            (
                lambda af=af: _single_wall_wj_climb(
                    session,
                    wall_side="LEFT",
                    target_y=1742,
                    land_x=152,
                    land_x_range=(114, 176),
                    land_y_range=(1744, 1766),
                    away_frames=af,
                    launch_x=118,
                    max_frames=260,
                    deadline=deadline,
                )
            ),
        )
        for af in (4, 5, 6, 8)
    ]
    cands.append(
        (
            "sbend_cwj",
            lambda: _chimney_wj_climb(
                session,
                target_y=1742,
                land_x=152,
                land_y=1755,
                land_x_range=(114, 176),
                land_y_range=(1744, 1766),
                first_dir="LEFT",
                launch_x=118,
                max_frames=260,
                deadline=deadline,
            ),
        )
    )
    ok, _ = _race_candidates(session, cands, deadline=deadline)
    return ok


def _break_mid_shot_blocks_and_climb(session: Any, *, deadline: float | None = None) -> bool:
    """Stand on row 111 (156, 1755), shoot (104,9) & (102,9), climb cols 9..10 to Mid Junction (126, 1611)."""
    _unmorph_clean(session, max_frames=16, deadline=deadline)
    skills.ensure_weapon_selected(session, skills.WEAPON_BEAM, max_frames=20)
    if not (_block_open(session.env, _MID_SHOT_BOT_RC) and _block_open(session.env, _MID_SHOT_TOP_RC)):
        if not _walk_to_x(session, 156, tol=6, max_frames=60, y_band=(1735, 1775), deadline=deadline):
            return False
        for f in range(120):
            if _aborted(session, deadline):
                return False
            if _block_open(session.env, _MID_SHOT_BOT_RC) and _block_open(session.env, _MID_SHOT_TOP_RC):
                break
            _step(session, *(("UP", "X") if f % 6 < 2 else ("UP",)), reason="rt_shoot_mid_2x2")
        if not (_block_open(session.env, _MID_SHOT_BOT_RC) and _block_open(session.env, _MID_SHOT_TOP_RC)):
            return False
        for _ in range(4):
            _step(session, reason="rt_mid_shot_drop")

    if _has_item(session.state, ram.SPACE_JUMP_MASK):
        ok = _sj_fly_to(
            session,
            lambda sy: 124 if sy <= 1604 else 158,
            1588,
            x_tol=14,
            y_tol=16,
            x_deadband=2,
            max_frames=240,
            land_stop=lambda s: int(s.samus_y) <= 1606 and 110 <= int(s.samus_x) <= 140,
            deadline=deadline,
        )
        if ok:
            for _ in range(60):
                if _aborted(session, deadline):
                    return False
                s = session.state
                if _grounded(s) and 108 <= int(s.samus_x) <= 192 and 1600 <= int(s.samus_y) <= 1622:
                    if int(s.samus_x) > 144:
                        _walk_to_x(session, 126, tol=6, max_frames=50, deadline=deadline)
                    return True
                d = "LEFT" if int(s.samus_x) > 130 else ("RIGHT" if int(s.samus_x) < 120 else None)
                _step(session, *((d,) if d else ()), reason="rt_mid_sj_land")

    # Works with ZERO items: single-wall WJ up right wall col 11 (x=176) into cols 9..10, then crest onto y=1611!
    cands = [
        (
            f"mid_swj_{af}",
            (
                lambda af=af: _single_wall_wj_climb(
                    session,
                    wall_side="RIGHT",
                    target_y=1608,
                    land_x=126,
                    land_x_range=(108, 192),
                    land_y_range=(1600, 1622),
                    away_frames=af,
                    launch_x=136,
                    max_frames=260,
                    deadline=deadline,
                )
            ),
        )
        for af in (4, 5, 6, 3)
    ]
    cands.extend(
        (
            f"mid_cwj_{d0}",
            (
                lambda d0=d0: _chimney_wj_climb(
                    session,
                    target_y=1608,
                    land_x=126,
                    land_y=1611,
                    land_x_range=(108, 192),
                    land_y_range=(1600, 1622),
                    first_dir=d0,
                    launch_x=148,
                    max_frames=260,
                    deadline=deadline,
                )
            ),
        )
        for d0 in ("RIGHT", "LEFT")
    )
    ok, _ = _race_candidates(session, cands, deadline=deadline)
    if ok and int(session.state.samus_x) > 144:
        _walk_to_x(session, 126, tol=6, max_frames=60, deadline=deadline)
    return ok


# ---------------------------------------------------------------------------
# Segment 3: Mid Junction <-> n2 alcove (3x3 Power Bomb wall rows 99..101 cols 4..6)
# ---------------------------------------------------------------------------


def _lay_pb_and_wait_wall(session: Any, *, deadline: float | None = None) -> bool:
    """Lay one Power Bomb to clear the 3x3 PB wall at (99..101, 4..6)."""
    if _block_open(session.env, _N2_PB_WALL_RC):
        return True
    st = session.state
    if not _has_item(st, ram.MORPH_BALL_MASK) or int(st.power_bombs) < 1:
        return False
    ok_sel, _ = skills.ensure_weapon_selected(session, skills.WEAPON_POWER_BOMB, max_frames=36)
    if not ok_sel:
        return False
    if not _morph_clean(session, deadline=deadline):
        return False
    # Allow morph animation (~6f) to finish, then pulse X until PB count actually drops!
    pb_before = int(session.state.power_bombs)
    for f in range(42):
        if _aborted(session, deadline):
            return False
        if int(session.state.power_bombs) < pb_before or _block_open(session.env, _N2_PB_WALL_RC):
            break
        if not _is_morphed(session.state):
            _step(session, "DOWN", reason="rt_pb_remorph")
        elif f % 3 == 0:
            _step(session, "X", reason="rt_pb_lay")
        else:
            _step(session, reason="rt_pb_lay_gap")
    for _ in range(150):
        if _aborted(session, deadline):
            return False
        if _block_open(session.env, _N2_PB_WALL_RC):
            break
        _step(session, reason="rt_pb_wait")
    _unmorph_clean(session, deadline=deadline)
    skills.ensure_weapon_selected(session, skills.WEAPON_BEAM, max_frames=20)
    return _block_open(session.env, _N2_PB_WALL_RC)


def _exit_n2_alcove(session: Any, *, deadline: float | None = None) -> bool:
    """Break out of n2 alcove (41, 1675) onto Mid Junction floor (126, 1611)."""
    _unmorph_clean(session, max_frames=16, deadline=deadline)
    if not _block_open(session.env, _N2_PB_WALL_RC):
        _walk_to_x(session, 52, tol=4, max_frames=50, deadline=deadline)
        if not _lay_pb_and_wait_wall(session, deadline=deadline):
            return False

    # Hop up out of cols 2..3 (y=1675 -> y=1611 = 64px, clears with bare jump!) onto (126, 1611).
    _walk_to_x(session, 50, tol=6, max_frames=40, deadline=deadline)
    _step(session, "RIGHT", "A", reason="rt_n2_hop")
    for f in range(1, 110):
        if _aborted(session, deadline):
            return False
        st = session.state
        sx, sy = int(st.samus_x), int(st.samus_y)
        if _grounded(st) and 106 <= sx <= 156 and 1600 <= sy <= 1622:
            return True
        if _grounded(st) and sx >= 68 and 1600 <= sy <= 1622:
            return _walk_to_x(session, 124, tol=8, max_frames=60, deadline=deadline)
        if _grounded(st) and f > 12:
            _step(session, "RIGHT", "A", reason="rt_n2_rehop")
            continue
        hold_a = ("A",) if (int(st.vertical_direction) == 1 and sy > 1595) else ()
        _step(session, "RIGHT", *hold_a, reason="rt_n2_air")
    return False


def _enter_n2_alcove(session: Any, *, deadline: float | None = None) -> bool:
    """From Mid Junction (126, 1611), break PB wall if needed and drop into n2 alcove (48, 1675)."""
    _unmorph_clean(session, max_frames=16, deadline=deadline)
    if not _block_open(session.env, _N2_PB_WALL_RC):
        # Stand safely on solid row 102 cols 7..8 (x=118..134, y=1611) while laying PB.
        _walk_to_x(session, 122, tol=6, max_frames=60, deadline=deadline)
        if not _lay_pb_and_wait_wall(session, deadline=deadline):
            return False
    for _ in range(120):
        if _aborted(session, deadline):
            return False
        st = session.state
        sx, sy = int(st.samus_x), int(st.samus_y)
        if _grounded(st) and 32 <= sx <= 64 and 1664 <= sy <= 1686:
            return True
        if sx > 48:
            _step(session, "LEFT", reason="rt_to_n2_walk")
        else:
            _step(session, reason="rt_to_n2_drop")
    st = session.state
    return _grounded(st) and 32 <= int(st.samus_x) <= 64 and 1664 <= int(st.samus_y) <= 1686


# ---------------------------------------------------------------------------
# Segment 4: Mid Junction (126, 1611) -> Top Left Door n1 floor (y=1163)
# ---------------------------------------------------------------------------


def _climb_mid_to_n1(session: Any, *, deadline: float | None = None) -> bool:
    """Climb mid-lower staircase shaft (y=1611 -> 1499 -> 1387 -> 1275 -> 1163)."""
    st = session.state
    if _grounded(st) and int(st.samus_y) <= 1172:
        return True

    has_sj = _has_item(st, ram.SPACE_JUMP_MASK)

    # Step 4.1: Mid Junction (126, 1611) -> row 95 floor (72, 1499) via 2-tile chimney cols 7..8!
    # Launch LEFT from x~132 so we never walk right into an opened cols 9..10 hole!
    if int(session.state.samus_y) > 1512:
        _walk_to_x(session, 130, tol=4, max_frames=50, deadline=deadline)
        if has_sj:
            cd41 = _read_clip(session.env)
            if _grounded(session.state):
                _launch_spin_jump(session, "LEFT", cd=cd41, deadline=deadline)
            ok1 = _sj_fly_to(
                session,
                lambda sy: 74 if sy <= 1486 else 128,
                1470,
                x_tol=14,
                y_tol=18,
                x_deadband=2,
                max_frames=260,
                land_stop=lambda s: int(s.samus_y) <= 1492 and 40 <= int(s.samus_x) <= 102,
                deadline=deadline,
            )
            if ok1:
                for _ in range(70):
                    if _aborted(session, deadline):
                        return False
                    s = session.state
                    if _grounded(s) and 36 <= int(s.samus_x) <= 106 and 1488 <= int(s.samus_y) <= 1510:
                        break
                    d = "LEFT" if int(s.samus_x) > 74 else None
                    _step(session, *((d,) if d else ()), reason="rt_s41_sj_land")
        if int(session.state.samus_y) > 1512:
            cands = [
                (
                    f"s41_cwj_{d0}",
                    (
                        lambda d0=d0: _chimney_wj_climb(
                            session,
                            target_y=1476,
                            land_x=74,
                            land_y=1499,
                            land_x_range=(36, 108),
                            land_y_range=(1488, 1510),
                            first_dir=d0,
                            launch_x=130,
                            max_frames=240,
                            deadline=deadline,
                        )
                    ),
                )
                for d0 in ("LEFT", "RIGHT")
            ]
            ok1, _ = _race_candidates(session, cands, deadline=deadline)
            if not ok1:
                return False

    # Step 4.2: row 95 floor (74, 1499) -> row 88 ledge (144, 1387) through cols 2..6!
    if int(session.state.samus_y) > 1400:
        if has_sj:
            _walk_to_x(session, 72, tol=8, max_frames=50, deadline=deadline)
            ok2 = _sj_fly_to(
                session,
                lambda sy: 146 if sy <= 1372 else 72,
                1352,
                x_tol=24,
                y_tol=18,
                x_deadband=3,
                max_frames=260,
                land_stop=lambda s: int(s.samus_y) <= 1382 and 118 <= int(s.samus_x) <= 186,
                deadline=deadline,
            )
            if ok2:
                for _ in range(70):
                    if _aborted(session, deadline):
                        return False
                    s = session.state
                    if _grounded(s) and 112 <= int(s.samus_x) <= 190 and 1376 <= int(s.samus_y) <= 1398:
                        break
                    d = "RIGHT" if int(s.samus_x) < 144 else None
                    _step(session, *((d,) if d else ()), reason="rt_s42_sj_land")
        if int(session.state.samus_y) > 1400:
            cands = [
                (
                    f"s42_swj_l_{af}",
                    (
                        lambda af=af: _single_wall_wj_climb(
                            session,
                            wall_side="LEFT",
                            target_y=1318,
                            land_x=148,
                            land_x_range=(112, 190),
                            land_y_range=(1376, 1398),
                            away_frames=af,
                            launch_x=76,
                            max_frames=260,
                            deadline=deadline,
                        )
                    ),
                )
                for af in (8, 10, 6, 12)
            ]
            cands.extend(
                (
                    f"s42_cwj_{d0}",
                    (
                        lambda d0=d0: _chimney_wj_climb(
                            session,
                            target_y=1348,
                            land_x=144,
                            land_y=1387,
                            land_x_range=(112, 190),
                            land_y_range=(1376, 1398),
                            first_dir=d0,
                            launch_x=72,
                            max_frames=260,
                            deadline=deadline,
                        )
                    ),
                )
                for d0 in ("LEFT", "RIGHT")
            )
            ok2, _ = _race_candidates(session, cands, deadline=deadline)
            if not ok2:
                return False

    # Step 4.3: row 88 ledge (144, 1387) -> row 81 ledge (214, 1275)!
    if int(session.state.samus_y) > 1288:
        if has_sj:
            ok3 = _sj_fly_to(
                session,
                lambda sy: 214 if sy <= 1262 else 164,
                1242,
                x_tol=24,
                y_tol=18,
                x_deadband=3,
                max_frames=260,
                land_stop=lambda s: int(s.samus_y) <= 1270 and 196 <= int(s.samus_x) <= 236,
                deadline=deadline,
            )
            if ok3:
                for _ in range(70):
                    if _aborted(session, deadline):
                        return False
                    s = session.state
                    if _grounded(s) and 192 <= int(s.samus_x) <= 238 and 1264 <= int(s.samus_y) <= 1286:
                        break
                    d = "RIGHT" if int(s.samus_x) < 214 else None
                    _step(session, *((d,) if d else ()), reason="rt_s43_sj_land")
        if int(session.state.samus_y) > 1288:
            cands = [
                (
                    f"s43_swj_{af}",
                    (
                        lambda af=af: _single_wall_wj_climb(
                            session,
                            wall_side="RIGHT",
                            target_y=1248,
                            land_x=214,
                            land_x_range=(192, 238),
                            land_y_range=(1264, 1286),
                            away_frames=af,
                            launch_x=156,
                            max_frames=240,
                            deadline=deadline,
                        )
                    ),
                )
                for af in (7, 9, 5)
            ]
            ok3, _ = _race_candidates(session, cands, deadline=deadline)
            if not ok3:
                return False

    # Step 4.4: row 81 ledge (214, 1275) -> row 74 floor (160, 1163) via 3-tile chimney cols 12..14!
    if int(session.state.samus_y) > 1175:
        if has_sj:
            ok4 = _sj_fly_to(
                session,
                lambda sy: 158 if sy <= 1148 else 214,
                1128,
                x_tol=20,
                y_tol=18,
                x_deadband=3,
                max_frames=260,
                land_stop=lambda s: int(s.samus_y) <= 1156 and 120 <= int(s.samus_x) <= 186,
                deadline=deadline,
            )
            if ok4:
                for _ in range(70):
                    if _aborted(session, deadline):
                        return False
                    s = session.state
                    if _grounded(s) and 32 <= int(s.samus_x) <= 190 and 1152 <= int(s.samus_y) <= 1174:
                        return True
                    d = "LEFT" if int(s.samus_x) > 158 else None
                    _step(session, *((d,) if d else ()), reason="rt_s44_sj_land")
        cands = [
            (
                f"s44_cwj_{d0}",
                (
                    lambda d0=d0: _chimney_wj_climb(
                        session,
                        target_y=1138,
                        land_x=160,
                        land_y=1163,
                        land_x_range=(32, 190),
                        land_y_range=(1152, 1174),
                        first_dir=d0,
                        launch_x=214,
                        max_frames=240,
                        deadline=deadline,
                    )
                ),
            )
            for d0 in ("RIGHT", "LEFT")
        ]
        ok4, _ = _race_candidates(session, cands, deadline=deadline)
        return ok4

    return True


# ---------------------------------------------------------------------------
# Segment 5: n1 floor (y=1163) -> Thin Ledge (96, 587) [Upper Zigzag, 0 enemies]
# ---------------------------------------------------------------------------


def _climb_n1_to_ledge(session: Any, *, deadline: float | None = None) -> bool:
    """Climb Upper Zigzag (y=1163 -> 587) and land cleanly on the row 38 thin ledge (96, 587)."""
    _unmorph_clean(session, max_frames=16, deadline=deadline)
    # Settle grounded if spawned slightly airborne in the n1 doorway (e.g. y=1159).
    for _ in range(18):
        if _aborted(session, deadline) or _grounded(session.state):
            break
        _step(session, reason="rt_n1_settle")
    st = session.state
    if _grounded(st) and 76 <= int(st.samus_x) <= 114 and 576 <= int(st.samus_y) <= 598:
        return True

    if _has_item(st, ram.SPACE_JUMP_MASK):
        has_screw = _has_item(st, ram.SCREW_ATTACK_MASK)
        _walk_to_x(session, 152 if has_screw else 108, tol=14, run=True, max_frames=60, deadline=deadline)

        def _zig_tx(sy: int) -> int:
            if has_screw:
                # Screw Attack slices straight through row 65/47 0xF bomb blocks along x=162,
                # staying 50px clear of row 38 (x=80..111) until safely above y=560!
                return 162 if sy > 560 else 88
            if sy > 1030:
                return 112  # clear row 65 ledge (cols 9..10, x=144..175)
            if sy > 885:
                return 158  # clear row 56 ledge (cols 5..8, x=80..143)
            if sy > 740:
                return 96   # clear row 47 ledge (cols 7..10, x=112..175)
            return 148 if sy > 595 else 88

        ok = _sj_fly_to(
            session,
            _zig_tx,
            515 if has_screw else 540,
            x_tol=24,
            y_tol=20,
            x_deadband=3,
            max_frames=720,
            land_stop=(
                (lambda s: int(s.samus_y) <= 550 and 82 <= int(s.samus_x) <= 98)
                if has_screw
                else (lambda s: int(s.samus_y) <= 576 and 82 <= int(s.samus_x) <= 98)
            ),
            deadline=deadline,
        )
        if ok:
            # Break Screw Attack spin high above row 38 so contact never shatters the 0xF bomb-block ledge!
            if has_screw and _is_spinning(session.state):
                _step(session, "X", reason="rt_zig_unspin")
            for _ in range(135):
                if _aborted(session, deadline):
                    return False
                s = session.state
                if _grounded(s) and 76 <= int(s.samus_x) <= 114 and 576 <= int(s.samus_y) <= 598:
                    return True
                d = "LEFT" if int(s.samus_x) > 98 else ("RIGHT" if int(s.samus_x) < 90 else None)
                _step(session, *((d,) if d else ()), reason="rt_zig_sj_land")

    # Step 5.0: row 74 floor (y=1163) -> row 65 ledge (158, 1019, cols 9..10).
    # Note: rows 66..73 have NO right wall at col 11 (right wall is at col 14 over the row 74 hole!).
    # So climb via Hi-Jump crouch-jump OR single-wall WJ up the smooth left wall col 1 (x=32)!
    if int(session.state.samus_y) > 1035:
        def _hj_to_row65() -> bool:
            if not _has_item(session.state, ram.HI_JUMP_MASK):
                return False
            if not _walk_to_x(session, 118, tol=6, max_frames=80, y_band=(1150, 1175), deadline=deadline):
                return False
            for _ in range(5):
                _step(session, "DOWN", reason="rt_z0_crouch")
            _step(session, "A", reason="rt_z0_hj")
            for f in range(1, 90):
                if _aborted(session, deadline):
                    return False
                s = session.state
                sx, sy = int(s.samus_x), int(s.samus_y)
                if _grounded(s) and 142 <= sx <= 176 and 1008 <= sy <= 1030:
                    return True
                if _grounded(s) and f > 12:
                    return False
                hold_a = ("A",) if (int(s.vertical_direction) == 1 and sy > 995 and f < 40) else ()
                if sy <= 1022:
                    d = "RIGHT" if sx < 158 else ("LEFT" if sx > 164 else None)
                else:
                    d = "LEFT" if sx > 128 else None
                _step(session, *((d,) if d else ()), *hold_a, reason="rt_z0_hj_air")
            return False

        def _wj_row74_to_row65(launch_x: int) -> bool:
            cd_z = _read_clip(session.env)
            # Approach launch_x from the right (x~152) so starting from n1 (x=49) gets the exact same
            # turn-around acceleration curve as arriving from mid_shaft (x=160).
            if int(session.state.samus_x) < 134:
                if not _walk_to_x(session, 152, tol=6, run=True, max_frames=120, y_band=(1150, 1175), deadline=deadline):
                    return False
            if not _walk_to_x(session, launch_x, tol=4, max_frames=100, y_band=(1150, 1175), deadline=deadline):
                return False
            _launch_spin_jump(session, "RIGHT", cd=cd_z, deadline=deadline)
            kicked = False
            prev_x, same_x = int(session.state.samus_x), 0
            for f in range(1, 130):
                if _aborted(session, deadline):
                    return False
                s = session.state
                sx, sy = int(s.samus_x), int(s.samus_y)
                same_x = same_x + 1 if sx == prev_x else 0
                prev_x = sx
                if _grounded(s) and 142 <= sx <= 176 and 1008 <= sy <= 1030:
                    return True
                if _grounded(s) and f > 12:
                    return False
                if not kicked and same_x >= 1 and _wall_right(cd_z, sx, sy) and sy < 1105:
                    _step(session, "LEFT", reason="rt_z0_chk0")
                    _step(session, "LEFT", reason="rt_z0_chk1")
                    _step(session, "LEFT", "A", reason="rt_z0_kick")
                    kicked = True
                    continue
                hold_a = ("A",) if int(s.vertical_direction) == 1 else ()
                if not kicked:
                    _step(session, "RIGHT", "B", *hold_a, reason="rt_z0_rise")
                elif sy <= 1018:
                    _step(session, "RIGHT", *hold_a, reason="rt_z0_land")
                else:
                    _step(session, "LEFT", *hold_a, reason="rt_z0_away")
            return False

        cands0: list[tuple[str, Callable[[], bool]]] = []
        if _has_item(session.state, ram.HI_JUMP_MASK):
            cands0.append(("z0_hj", _hj_to_row65))
        cands0.extend(
            (f"z0_r65_{lx}", (lambda lx=lx: _wj_row74_to_row65(lx)))
            for lx in (116, 126, 134, 102, 92)
        )
        ok0, _ = _race_candidates(session, cands0, deadline=deadline)
        if not ok0:
            return False

    # Steps 5.1..5.3: pure 6-tile chimney cols 5..10 (1019 -> 875 -> 731 -> 587)!
    zig_steps = (
        (860, 108, 875, (78, 144), (864, 886), "RIGHT", 156, "RIGHT"),
        (716, 144, 731, (112, 176), (720, 742), "LEFT", 104, "LEFT"),
        (566, 96, 587, (76, 114), (576, 598), "RIGHT", 142, "RIGHT"),
    )
    for tgt_y, lx, ly, xr, yr, fdir, launch_x, open_wall in zig_steps:
        if int(session.state.samus_y) <= yr[1] and xr[0] <= int(session.state.samus_x) <= xr[1] and _grounded(session.state):
            continue
        if int(session.state.samus_y) < yr[0] - 8:
            continue
        cands = [
            (
                f"zig_{ly}_{d0}",
                (
                    lambda d0=d0, tgt_y=tgt_y, lx=lx, ly=ly, xr=xr, yr=yr, launch_x=launch_x: _chimney_wj_climb(
                        session,
                        target_y=tgt_y,
                        land_x=lx,
                        land_y=ly,
                        land_x_range=xr,
                        land_y_range=yr,
                        first_dir=d0,
                        launch_x=launch_x,
                        max_frames=240,
                        deadline=deadline,
                    )
                ),
            )
            for d0 in (fdir, "RIGHT" if fdir == "LEFT" else "LEFT")
        ]
        cands.extend(
            (
                f"zig_{ly}_swj_{af}",
                (
                    lambda af=af, tgt_y=tgt_y, lx=lx, xr=xr, yr=yr, launch_x=launch_x, open_wall=open_wall: _single_wall_wj_climb(
                        session,
                        wall_side=open_wall,
                        target_y=tgt_y,
                        land_x=lx,
                        land_x_range=xr,
                        land_y_range=yr,
                        away_frames=af,
                        launch_x=launch_x,
                        max_frames=260,
                        deadline=deadline,
                    )
                ),
            )
            for af in (8, 10, 6)
        )
        ok, _ = _race_candidates(session, cands, deadline=deadline)
        if not ok:
            return False
    return True


# ---------------------------------------------------------------------------
# Segment 6: Thin Ledge (96, 587) -> Top Ceiling (10, 7) -> Top Room (176, 139)
# ---------------------------------------------------------------------------


def _settle_top_room(session: Any, *, deadline: float | None = None) -> bool:
    for _ in range(80):
        if _aborted(session, deadline):
            return False
        st = session.state
        if _grounded(st) and int(st.samus_y) <= 150 and int(st.samus_x) >= 136:
            return True
        if int(st.samus_y) > 175:
            return False
        d = "RIGHT" if int(st.samus_x) < 176 else None
        _step(session, *((d,) if d else ()), reason="rt_top_settle")
    st = session.state
    return int(st.samus_y) <= 152 and int(st.samus_x) >= 112


def _drop_to_y38_ledge(session: Any, *, deadline: float | None = None) -> bool:
    """Drop cleanly from upper shaft back onto the row 38 thin ledge (96, 587) in ~60-85f."""
    for _ in range(200):
        if _aborted(session, deadline):
            return False
        st = session.state
        sx, sy = int(st.samus_x), int(st.samus_y)
        if _grounded(st) and 76 <= sx <= 114 and 576 <= sy <= 598:
            return True
        if sy > 605:
            return False  # missed ledge; let caller retry without wasting 400f reform window
        tx = 96
        if sy < 410:
            for rip in _read_rippers(session.env):
                if rip.freeze_timer == 0 and -12 <= (rip.y - sy) <= 56 and abs(rip.x - sx) < 30:
                    tx = 88 if rip.x >= 128 else 164
                    break
        d = "LEFT" if sx > tx + 4 else ("RIGHT" if sx < tx - 4 else None)
        _step(session, *((d,) if d else ()), reason="rt_drop_y38")
    return False


def _sj_upper_ascent(
    session: Any,
    *,
    target_y: int,
    land_stop: Callable[[ram.SuperMetroidState], bool],
    cut_vy: int = 1,
    bias: int = 0,
    open_mode: bool = False,
    max_frames: int = 260,
    deadline: float | None = None,
) -> bool:
    """Fast fail-early Space Jump ascent through the 4 upper Rippers (cols 5..10)."""
    cd = _read_clip(session.env)
    if _grounded(session.state):
        _launch_spin_jump(session, "RIGHT", cd=cd, deadline=deadline)
    prev_a = True
    for _ in range(max_frames):
        if _aborted(session, deadline):
            return False
        st = session.state
        if land_stop(st):
            return True
        sx, sy = int(st.samus_x), int(st.samus_y)
        if _grounded(st):
            if sy > 610:
                return False  # fell below row 38 ledge; fail fast
            _launch_spin_jump(session, "RIGHT" if sx < 128 else "LEFT", cd=cd, deadline=deadline)
            prev_a = True
            continue
        if not _is_spinning(st):
            return False  # knocked out of spin; fail fast instead of falling 200f
        if open_mode and sy <= 146:
            tx = 184
        elif sy <= 216:
            tx = 128
        elif sy > 578:
            tx = 148
        else:
            rips = [
                r for r in _read_rippers(session.env)
                if r.freeze_timer == 0 and -76 <= (r.y - sy) <= 12
            ]
            if rips:
                nr = min(rips, key=lambda r: abs(r.y - sy))
                tx = 164 if (nr.x + bias) <= 127 else 90
            else:
                tx = 128
        vdir, vy = int(st.vertical_direction), int(st.velocity_y)
        want_a = (vdir == 1 and vy >= cut_vy) or (vdir == 2 and vy >= 2 and not prev_a)
        if sy < target_y - 12:
            want_a = False
        btns = ["A"] if want_a else []
        if sx < tx - 2:
            btns.append("RIGHT")
        elif sx > tx + 2:
            btns.append("LEFT")
        _step(session, *btns, reason="rt_usj_fly")
        prev_a = want_a
    return False


def _climb_upper_sj(session: Any, *, deadline: float | None = None) -> bool:
    """Space-Jump upper Ripper shaft, break (10,7), drop ~75f to y=587, SJ into Top Room."""
    skills.ensure_weapon_selected(session, skills.WEAPON_BEAM, max_frames=20)
    has_hj = _has_item(session.state, ram.HI_JUMP_MASK)
    cuts1 = (1, 2, 0) if has_hj else (0, 1, 2)
    cuts2 = (1, 0, 2) if has_hj else (0, 1, 2)
    max_f1 = 260 if has_hj else 360
    max_f2 = 270 if has_hj else 360

    if not _block_open(session.env, _TOP_HATCH_RC):
        def _open_hatch(cut_vy: int, bias: int, wait_f: int) -> bool:
            _walk_to_x(session, 92, tol=4, max_frames=36, deadline=deadline)
            for _ in range(wait_f):
                if _aborted(session, deadline):
                    return False
                _step(session, reason="rt_usj_w1")
            ok_up = _sj_upper_ascent(
                session,
                target_y=200,
                land_stop=lambda s: int(s.samus_y) <= 228 and 112 <= int(s.samus_x) <= 144,
                cut_vy=cut_vy,
                bias=bias,
                max_frames=max_f1,
                deadline=deadline,
            )
            if not ok_up:
                return False
            for f in range(44):
                if _aborted(session, deadline):
                    return False
                if _block_open(session.env, _TOP_HATCH_RC):
                    break
                sx = int(session.state.samus_x)
                steer = "RIGHT" if sx < 122 else ("LEFT" if sx > 134 else None)
                btns = (["UP", "X"] if f % 4 < 2 else ["UP"]) + ([steer] if steer else [])
                _step(session, *btns, reason="rt_sj_shoot_c10")
            if not _block_open(session.env, _TOP_HATCH_RC):
                return False
            return _drop_to_y38_ledge(session, deadline=deadline)

        cands1 = [
            (f"usj1_c{c}_b{b}_w{w}", (lambda c=c, b=b, w=w: _open_hatch(c, b, w)))
            for c in cuts1
            for b in (0, -18, 18)
            for w in (0, 20, 40)
        ]
        ok1, _ = _race_candidates(session, cands1, deadline=deadline, accept_zero_damage_immediately=True)
        if not ok1 or not _block_open(session.env, _TOP_HATCH_RC):
            return False

    def _through_hatch(cut_vy: int, bias: int, wait_f: int) -> bool:
        _walk_to_x(session, 92, tol=4, max_frames=24, deadline=deadline)
        for _ in range(wait_f):
            if _aborted(session, deadline):
                return False
            _step(session, reason="rt_usj_w2")
        ok_thru = _sj_upper_ascent(
            session,
            target_y=110,
            land_stop=lambda s: int(s.samus_y) <= 146 and 156 <= int(s.samus_x) <= 212,
            cut_vy=cut_vy,
            bias=bias,
            open_mode=True,
            max_frames=max_f2,
            deadline=deadline,
        )
        return ok_thru and _settle_top_room(session, deadline=deadline)

    cands2 = [
        (f"usj2_c{c}_b{b}_w{w}", (lambda c=c, b=b, w=w: _through_hatch(c, b, w)))
        for c in cuts2
        for b in (0, -18, 18)
        for w in (0, 15, 30, 45)
    ]
    ok2, _ = _race_candidates(session, cands2, deadline=deadline, accept_zero_damage_immediately=True)
    return ok2


def _climb_upper_ice_trial(
    session: Any,
    wait_f: int,
    *,
    min_dx: int = 12,
    deadline: float | None = None,
) -> bool:
    """Ice-Ripper ladder up the 4 upper Rippers (y=520 -> 416 -> 320 -> 232) -> shoot (10,7) -> hop to y=139."""
    skills.ensure_weapon_selected(session, skills.WEAPON_BEAM, max_frames=20)
    _walk_to_x(session, 96, tol=6, max_frames=40, deadline=deadline)
    for _ in range(wait_f):
        if _aborted(session, deadline):
            return False
        _step(session, reason="rt_uice_wait")

    has_hj = _has_item(session.state, ram.HI_JUMP_MASK)
    # 1. Ledge (96, 587) -> Upper R1 (y=520, land y=495, dy=92px)
    fx1 = _freeze_ripper_above(
        session, 520, support_y=None, stand_x=None, want_x_range=(88, 162), min_dx=10, max_dx=68, deadline=deadline,
    )
    if fx1 is None or not _jump_onto_frozen_ripper(session, 520, fx1, shaft_center=128, deadline=deadline):
        return False

    # 2. Upper R1 (495) -> Upper R2 (y=416, land y=391, dy=104px; WJ side wall away from R2 if no HiJump!)
    fx2 = _freeze_ripper_above(
        session, 416, support_y=520, stand_x=None, want_x_range=(88, 166), min_dx=min_dx, max_dx=64, deadline=deadline,
    )
    if fx2 is None:
        return False
    wjs2 = None if has_hj else ("RIGHT" if fx2 <= int(session.state.samus_x) else "LEFT")
    if not _jump_onto_frozen_ripper(session, 416, fx2, shaft_center=128, use_wj_side=wjs2, deadline=deadline):
        return False

    # 3. Upper R2 (391) -> Upper R3 (y=320, land y=295, dy=96px)
    fx3 = _freeze_ripper_above(
        session, 320, support_y=416, stand_x=None, want_x_range=(88, 166), min_dx=min_dx, max_dx=64, deadline=deadline,
    )
    if fx3 is None or not _jump_onto_frozen_ripper(session, 320, fx3, shaft_center=128, deadline=deadline):
        return False

    # 4. Upper R3 (295) -> Upper R4 (y=232, land y=207, dy=88px) — freeze directly under (10,7) cols 7..8!
    fx4 = _freeze_ripper_above(
        session, 232, support_y=320, stand_x=None, want_x_range=(104, 154), min_dx=min_dx, max_dx=64, deadline=deadline,
    )
    if fx4 is None or not _jump_onto_frozen_ripper(session, 232, fx4, shaft_center=128, deadline=deadline):
        return False

    # 5. Standing on frozen Upper R4 (y=207) directly under (10,7): aim UP & shoot, then hop 68px into Top Room!
    for f in range(36):
        if _aborted(session, deadline):
            return False
        if _block_open(session.env, _TOP_HATCH_RC):
            break
        sx = int(session.state.samus_x)
        if sx < 114:
            _step(session, "RIGHT", reason="rt_uice_align_c10")
        elif sx > 142:
            _step(session, "LEFT", reason="rt_uice_align_c10")
        else:
            _step(session, *(("UP", "X") if f % 4 < 2 else ("UP",)), reason="rt_uice_shoot_c10")
    if not _block_open(session.env, _TOP_HATCH_RC):
        return False

    for _ in range(4):
        _step(session, reason="rt_uice_drop_aim")
    _step(session, "A", reason="rt_uice_hop_top")
    for f in range(1, 90):
        if _aborted(session, deadline):
            return False
        st = session.state
        sx, sy = int(st.samus_x), int(st.samus_y)
        if _grounded(st) and sy <= 150 and sx >= 136:
            return True
        if sy > 240:
            return False
        hold_a = ("A",) if (int(st.vertical_direction) == 1 and sy > 125 and f < 30) else ()
        tx = 168 if sy <= 148 else 128
        d = "RIGHT" if sx < tx - 3 else ("LEFT" if sx > tx + 3 else None)
        _step(session, *((d,) if d else ()), *hold_a, reason="rt_uice_top_air")
    return _settle_top_room(session, deadline=deadline)


def _pb_wipe_upper_rippers(session: Any, *, reserve_pb: int = 0, deadline: float | None = None) -> bool:
    """Climb mid-shaft (~y=365), lay 1 mid-air PB to wipe all 4 upper Rippers, drop onto intact row 38."""
    st0 = session.state
    if not (_has_item(st0, ram.MORPH_BALL_MASK) and int(st0.power_bombs) > reserve_pb):
        return False
    if not [r for r in _read_rippers(session.env) if r.y < 600]:
        return True

    def _attempt(wait_f: int) -> bool:
        skills.ensure_weapon_selected(session, skills.WEAPON_POWER_BOMB, max_frames=30)
        cd = _read_clip(session.env)
        _walk_to_x(session, 96, tol=4, max_frames=36, deadline=deadline)
        for _ in range(wait_f):
            if _aborted(session, deadline):
                return False
            _step(session, reason="rt_pbw_wait")
        _launch_spin_jump(session, "LEFT", cd=cd, deadline=deadline)
        mode, mf, prev_x, same_x, kick_cd = "TO_WALL", 0, int(session.state.samus_x), 0, 6
        for i in range(180):
            if _aborted(session, deadline):
                return False
            st = session.state
            sx, sy = int(st.samus_x), int(st.samus_y)
            if sy <= 365:
                break
            if i > 8 and (_grounded(st) or not _is_spinning(st)):
                return False
            same_x = same_x + 1 if sx == prev_x else 0
            prev_x = sx
            if kick_cd > 0:
                kick_cd -= 1
            if mode == "TO_WALL":
                if kick_cd == 0 and same_x >= 1 and _wall_left(cd, sx, sy):
                    _step(session, "RIGHT", reason="rt_pbw_chk0")
                    mode, mf = "CHECK", 0
                else:
                    _step(session, "LEFT", "B", *(("A",) if int(st.vertical_direction) == 1 else ()), reason="rt_pbw_to")
            elif mode == "CHECK":
                mf += 1
                if mf >= 2:
                    _step(session, "RIGHT", "B", "A", reason="rt_pbw_kick")
                    mode, mf, kick_cd = "AWAY", 0, 10
                else:
                    _step(session, "RIGHT", reason="rt_pbw_chk1")
            else:
                mf += 1
                if mf >= 5:
                    mode, mf = "TO_WALL", 0
                    _step(session, "LEFT", "B", *(("A",) if int(st.vertical_direction) == 1 else ()), reason="rt_pbw_turn")
                else:
                    _step(session, "RIGHT", "B", *(("A",) if int(st.vertical_direction) == 1 else ()), reason="rt_pbw_away")
        if int(session.state.samus_y) > 410:
            return False
        pb_before = int(session.state.power_bombs)
        for f in range(26):
            if _aborted(session, deadline):
                return False
            if int(session.state.power_bombs) < pb_before:
                break
            if _is_morphed(session.state):
                _step(session, "X", reason="rt_pbw_drop")
            else:
                _step(session, *(("DOWN",) if f % 2 == 0 else ()), reason="rt_pbw_morph")
        if int(session.state.power_bombs) >= pb_before:
            return False
        _unmorph_clean(session, max_frames=24, deadline=deadline)
        if not _drop_to_y38_ledge(session, deadline=deadline):
            return False
        for _ in range(95):
            if _aborted(session, deadline):
                return False
            if not [r for r in _read_rippers(session.env) if r.y < 600]:
                break
            _step(session, reason="rt_pbw_blast")
        skills.ensure_weapon_selected(session, skills.WEAPON_BEAM, max_frames=20)
        return not _block_open(session.env, (38, 5)) and len([r for r in _read_rippers(session.env) if r.y < 600]) == 0

    cands = [(f"pbw_w{w}", (lambda w=w: _attempt(w))) for w in (0, 20, 40, 60)]
    ok, _ = _race_candidates(session, cands, deadline=deadline, accept_zero_damage_immediately=True)
    return ok


def _ripper_wj_upper(
    session: Any,
    init_wall: str,
    af: int,
    wait_f: int,
    *,
    mode_goal: str,
    crest_y: int = 248,
    bias: int = 0,
    max_frames: int = 280,
    deadline: float | None = None,
) -> bool:
    """Ripper-aware single/chimney wall-jump up cols 5..10 (HiJump direct crest or shoot-center)."""
    cd = _read_clip(session.env)
    _walk_to_x(session, 96, tol=4, max_frames=36, deadline=deadline)
    for _ in range(wait_f):
        if _aborted(session, deadline):
            return False
        _step(session, reason="rt_rwj_wait")
    wall = init_wall
    away = "LEFT" if wall == "RIGHT" else "RIGHT"
    _launch_spin_jump(session, wall, cd=cd, deadline=deadline)
    mode, mf, prev_x, same_x, kick_cd, cresting = "TO_WALL", 0, int(session.state.samus_x), 0, 6, False
    for i in range(max_frames):
        if _aborted(session, deadline):
            return False
        st = session.state
        sx, sy = int(st.samus_x), int(st.samus_y)
        if mode_goal == "shoot" and sy <= 232 and 112 <= sx <= 144:
            return True
        if mode_goal == "open" and _grounded(st) and sy <= 150 and sx >= 146:
            return True
        if mode_goal == "open" and sy <= 148:
            hold_a = ("A",) if (int(st.vertical_direction) == 1 and sx < 154) else ()
            d = "RIGHT" if sx < 176 else None
            _step(session, *((d, "B") if d else ()), *hold_a, reason="rt_rwj_top")
            continue
        if cresting:
            hold_a = ("A",) if int(st.vertical_direction) == 1 else ()
            tx = 176 if (mode_goal == "open" and sy <= 152) else 128
            d = "RIGHT" if sx < tx - 2 else ("LEFT" if sx > tx + 2 else None)
            _step(session, *((d,) if d else ()), "B", *hold_a, reason="rt_rwj_crest")
            if sy > 280:
                return False
            continue
        if i > 8 and (_grounded(st) or not _is_spinning(st)):
            return False
        same_x = same_x + 1 if sx == prev_x else 0
        prev_x = sx
        if kick_cd > 0:
            kick_cd -= 1
        if mode == "TO_WALL":
            hit = _wall_right(cd, sx, sy) if wall == "RIGHT" else _wall_left(cd, sx, sy)
            if kick_cd == 0 and same_x >= 1 and hit:
                _step(session, away, reason="rt_rwj_chk0")
                mode, mf = "CHECK", 0
            else:
                _step(session, wall, "B", *(("A",) if int(st.vertical_direction) == 1 else ()), reason="rt_rwj_to")
        elif mode == "CHECK":
            mf += 1
            if mf >= 2:
                _step(session, away, "B", "A", reason="rt_rwj_kick")
                mode, mf, kick_cd = "AWAY", 0, 10
                if sy <= crest_y:
                    cresting = True
                else:
                    rips = [r for r in _read_rippers(session.env) if r.freeze_timer == 0 and -110 <= (r.y - sy) <= 8]
                    if rips:
                        nr = min(rips, key=lambda r: abs(r.y - sy))
                        want_wall = "RIGHT" if (nr.x + bias) <= 127 else "LEFT"
                        if want_wall != wall:
                            wall, away = want_wall, wall
                            mode, mf = "TO_WALL", 0
            else:
                _step(session, away, reason="rt_rwj_chk1")
        else:
            mf += 1
            if mf >= af:
                mode, mf = "TO_WALL", 0
                _step(session, wall, "B", *(("A",) if int(st.vertical_direction) == 1 else ()), reason="rt_rwj_turn")
            else:
                _step(session, away, "B", *(("A",) if int(st.vertical_direction) == 1 else ()), reason="rt_rwj_away")
    return False


def _bare_lip_kick_open_top(session: Any, *, deadline: float | None = None) -> bool:
    """Zero-item bare wall-kick up LEFT wall -> slide to y=272 -> (10,9) lip-kick into Top Room!"""
    if not _block_open(session.env, _TOP_HATCH_RC):
        return False

    def _try_climb(af: int, wait_f: int) -> bool:
        cd_l = _read_clip(session.env)
        _walk_to_x(session, 96, tol=4, max_frames=36, deadline=deadline)
        for _ in range(wait_f):
            if _aborted(session, deadline):
                return False
            _step(session, reason="rt_lip_wait")
        _launch_spin_jump(session, "LEFT", cd=cd_l, deadline=deadline)
        mode, mf, prev_x, same_x, kick_cd = "TO_WALL", 0, int(session.state.samus_x), 0, 6
        reached_wall = False
        for i in range(220):
            if _aborted(session, deadline):
                return False
            st = session.state
            sx, sy = int(st.samus_x), int(st.samus_y)
            if i > 8 and (_grounded(st) or not _is_spinning(st)):
                return False
            same_x = same_x + 1 if sx == prev_x else 0
            prev_x = sx
            if kick_cd > 0:
                kick_cd -= 1
            if mode == "TO_WALL" and sy <= 258 and kick_cd == 0 and same_x >= 1 and _wall_left(cd_l, sx, sy):
                reached_wall = True
                break
            if mode == "TO_WALL":
                if kick_cd == 0 and same_x >= 1 and _wall_left(cd_l, sx, sy):
                    _step(session, "RIGHT", reason="rt_lip_chk0")
                    mode, mf = "CHECK", 0
                else:
                    _step(session, "LEFT", "B", *(("A",) if int(st.vertical_direction) == 1 else ()), reason="rt_lip_to")
            elif mode == "CHECK":
                mf += 1
                if mf >= 2:
                    _step(session, "RIGHT", "B", "A", reason="rt_lip_kick")
                    mode, mf, kick_cd = "AWAY", 0, 10
                else:
                    _step(session, "RIGHT", reason="rt_lip_chk1")
            else:
                mf += 1
                if mf >= af:
                    mode, mf = "TO_WALL", 0
                    _step(session, "LEFT", "B", *(("A",) if int(st.vertical_direction) == 1 else ()), reason="rt_lip_turn")
                else:
                    _step(session, "RIGHT", "B", *(("A",) if int(st.vertical_direction) == 1 else ()), reason="rt_lip_away")
        if not reached_wall or not _block_open(session.env, _TOP_HATCH_RC):
            return False

        # Slide down LEFT wall to exact sweet spot (284..312 with HiJump, 268..276 bare),
        # then kick RIGHT -> hit (10,9) lip at (137..139, 153..181) -> kick LEFT -> Top Room!
        sw, fw = _snapshot(session)
        has_hj = _has_item(session.state, ram.HI_JUMP_MASK)
        target_yks = (296, 288, 304, 284, 312) if has_hj else (272, 270, 274, 268, 276)
        for idx_yk, target_yk in enumerate(target_yks):
            if idx_yk > 0:
                if sw is None:
                    break
                _restore(session, sw, fw)
            for _ in range(62):
                if _aborted(session, deadline) or int(session.state.samus_y) >= target_yk:
                    break
                _step(session, "LEFT", reason="rt_lip_slide")
            if not _is_spinning(session.state) or not _block_open(session.env, _TOP_HATCH_RC):
                continue
            _step(session, "RIGHT", reason="rt_lip_lc0")
            _step(session, "RIGHT", reason="rt_lip_lc1")
            _step(session, "RIGHT", "B", "A", reason="rt_lip_launch")
            chk, cur, lip_done = 0, "RIGHT", False
            for _ in range(110):
                if _aborted(session, deadline):
                    return False
                st = session.state
                sx, sy = int(st.samus_x), int(st.samus_y)
                if _grounded(st) and sy <= 150 and sx >= 146:
                    return True
                if sy <= 148:
                    # Keep holding A while rising until completely past the cols 7..8 hole (x>=154)!
                    hold_a = ("A",) if (int(st.vertical_direction) == 1 and sx < 154) else ()
                    d = "RIGHT" if sx < 176 else None
                    _step(session, *((d, "B") if d else ()), *hold_a, reason="rt_lip_land")
                    continue
                if not _is_spinning(st):
                    break
                if chk > 0:
                    chk -= 1
                    opp = "LEFT" if cur == "RIGHT" else "RIGHT"
                    if chk == 0:
                        _step(session, opp, "B", "A", reason="rt_lip_bounce")
                        cur, lip_done = opp, True
                    else:
                        _step(session, opp, reason="rt_lip_bchk")
                    continue
                if not lip_done and sy <= 192 and 112 <= sx <= 144:
                    if cur == "RIGHT" and _wall_right(cd_l, sx, sy):
                        _step(session, "LEFT", reason="rt_lip_hit_r")
                        chk = 2
                        continue
                    if cur == "LEFT" and _wall_left(cd_l, sx, sy):
                        _step(session, "RIGHT", reason="rt_lip_hit_l")
                        chk = 2
                        continue
                _step(session, cur, "B", *(("A",) if int(st.vertical_direction) == 1 else ()), reason="rt_lip_fly")
        return False

    cands = [
        (f"lip_af{af}_w{w}", (lambda af=af, w=w: _try_climb(af, w)))
        for af in (5, 7)
        for w in (0, 20, 40)
    ]
    ok, _ = _race_candidates(session, cands, deadline=deadline, accept_zero_damage_immediately=True)
    return ok and _settle_top_room(session, deadline=deadline)


def _climb_upper_wj(session: Any, *, deadline: float | None = None) -> bool:
    """Zero-item / HiJump Ripper-aware SWJ to break (10,7), drop to y=587, and pop into Top Room."""
    skills.ensure_weapon_selected(session, skills.WEAPON_BEAM, max_frames=20)
    has_hj = _has_item(session.state, ram.HI_JUMP_MASK)

    has_rips = bool([r for r in _read_rippers(session.env) if r.y < 600])

    # 1. Open (10, 7) and drop back to y=587 ledge (408f open window).
    if not _block_open(session.env, _TOP_HATCH_RC):
        def _open_step(iw: str, af: int, bias: int, wf: int) -> bool:
            if not _ripper_wj_upper(session, iw, af, wf, mode_goal="shoot", crest_y=248, bias=bias, deadline=deadline):
                return False
            for f in range(44):
                if _aborted(session, deadline):
                    return False
                if _block_open(session.env, _TOP_HATCH_RC):
                    break
                sx = int(session.state.samus_x)
                steer = "RIGHT" if sx < 122 else ("LEFT" if sx > 134 else None)
                btns = (["UP", "X"] if f % 4 < 2 else ["UP"]) + ([steer] if steer else [])
                _step(session, *btns, reason="rt_wj_shoot_c10")
            if not _block_open(session.env, _TOP_HATCH_RC):
                return False
            return _drop_to_y38_ledge(session, deadline=deadline)

        if has_rips:
            cands1 = [
                (f"uwj1_{iw[0]}_{af}_{b}_{w}", (lambda iw=iw, af=af, b=b, w=w: _open_step(iw, af, b, w)))
                for iw in ("LEFT", "RIGHT")
                for af in (5, 7)
                for b in (-18, 0, 18)
                for w in (0, 20, 40)
            ]
        else:
            cands1 = [
                (f"uwj1_nr_{iw[0]}_{af}", (lambda iw=iw, af=af: _open_step(iw, af, 0, 0)))
                for iw in ("LEFT", "RIGHT")
                for af in (5, 7)
            ]
        ok1, _ = _race_candidates(session, cands1, deadline=deadline, accept_zero_damage_immediately=True)
        if not ok1 or not _block_open(session.env, _TOP_HATCH_RC):
            return False

    # 2. Climb straight through open (10, 7) hole into Top Room!
    # When Rippers are cleared (after PB wipe), exact slide-to-yk + (10,9) lip-kick clears in ~0.15s for BOTH HiJump & bare!
    if not has_rips:
        if _bare_lip_kick_open_top(session, deadline=deadline):
            return True
    if has_hj:
        if has_rips:
            cands2 = [
                (
                    f"uwj2_{iw[0]}_{af}_{b}_{cy}_{w}",
                    (
                        lambda iw=iw, af=af, b=b, cy=cy, w=w: _ripper_wj_upper(
                            session, iw, af, w, mode_goal="open", crest_y=cy, bias=b, deadline=deadline,
                        )
                        and _settle_top_room(session, deadline=deadline)
                    ),
                )
                for iw in ("RIGHT", "LEFT")
                for af in (5, 7)
                for b in (0, -18, 18)
                for cy in (235, 255, 205)
                for w in (0, 15, 30)
            ]
        else:
            cands2 = [
                (
                    f"uwj2_nr_{iw[0]}_{af}_{cy}",
                    (
                        lambda iw=iw, af=af, cy=cy: _ripper_wj_upper(
                            session, iw, af, 0, mode_goal="open", crest_y=cy, bias=0, deadline=deadline,
                        )
                        and _settle_top_room(session, deadline=deadline)
                    ),
                )
                for iw in ("LEFT", "RIGHT")
                for af in (5, 7)
                for cy in (240, 260, 220, 205)
            ]
        ok2, _ = _race_candidates(session, cands2, deadline=deadline, accept_zero_damage_immediately=True)
        if ok2:
            return True

    # Bare (no HiJump) exact y=272 -> (10,9) hole-lip wall-kick!
    return _bare_lip_kick_open_top(session, deadline=deadline)


def _climb_upper_shaft_to_top(
    session: Any,
    *,
    reserve_pb: int = 0,
    deadline: float | None = None,
) -> tuple[bool, str]:
    """Climb from row 38 thin ledge (96, 587) through (10, 7) onto Top Room floor (176, 139)."""
    if int(session.state.samus_y) <= 152:
        return _settle_top_room(session, deadline=deadline), "already_top"

    st = session.state
    has_sj = _has_item(st, ram.SPACE_JUMP_MASK)
    has_ice = _has_beam(st, ram.ICE_BEAM_MASK)
    has_hj = _has_item(st, ram.HI_JUMP_MASK)
    can_pb_wipe = _has_item(st, ram.MORPH_BALL_MASK) and int(st.power_bombs) > reserve_pb

    # 1. Space Jump with HiJump clears fast & cheap with 0 PBs used.
    if has_sj and has_hj:
        if _climb_upper_sj(session, deadline=deadline):
            return True, "upper_sj"

    # 2. Ice Beam frozen-Ripper ladder (0 PBs, 0 ammo, works with or without HiJump).
    if has_ice:
        cands = [
            (f"uice_d{mdx}_w{w}", (lambda w=w, mdx=mdx: _climb_upper_ice_trial(session, w, min_dx=mdx, deadline=deadline)))
            for mdx in (12, 0)
            for w in (0, 20, 40, 65)
        ]
        ok, name = _race_candidates(session, cands, deadline=deadline)
        if ok:
            return True, name

    # 3. Space Jump without HiJump: try direct first, else wipe Rippers with 1 PB -> 0-dmg SJ!
    if has_sj:
        if _climb_upper_sj(session, deadline=deadline):
            return True, "upper_sj"
        if can_pb_wipe and _pb_wipe_upper_rippers(session, reserve_pb=reserve_pb, deadline=deadline):
            if _climb_upper_sj(session, deadline=deadline):
                return True, "upper_pb_sj"

    # 4. PB-wipe + WJ (0.3s, 0 dmg!) when spare PB available, else live Ripper-aware SWJ!
    if can_pb_wipe and _pb_wipe_upper_rippers(session, reserve_pb=reserve_pb, deadline=deadline):
        if _climb_upper_wj(session, deadline=deadline):
            return True, "upper_pb_wj"
    if _climb_upper_wj(session, deadline=deadline):
        return True, "upper_hj_wj" if has_hj else "upper_bare_wj"

    return False, "upper_climb_failed"


# ---------------------------------------------------------------------------
# Segment 7: Downward drops (top -> n1 -> mid_junction -> bottom)
# ---------------------------------------------------------------------------


def _drop_top_to_n1(session: Any, *, deadline: float | None = None) -> bool:
    """Break (10, 7) floor block from Top Room (y=139) and drop safely to n1 floor (y=1163)."""
    _unmorph_clean(session, max_frames=16, deadline=deadline)
    skills.ensure_weapon_selected(session, skills.WEAPON_BEAM, max_frames=20)
    if int(session.state.samus_y) <= 156:
        _walk_to_x(session, 128, tol=3, max_frames=90, deadline=deadline)
        if not _block_open(session.env, _TOP_HATCH_RC):
            # Brake to vx=0, jump straight up (12f), then press pure DOWN+X (no L/R steer!).
            for _ in range(6):
                if _aborted(session, deadline):
                    return False
                _step(session, reason="rt_drop_top_brake")
            for _ in range(12):
                if _aborted(session, deadline):
                    return False
                _step(session, "A", reason="rt_drop_top_hop")
            for f in range(40):
                if _aborted(session, deadline):
                    return False
                if _block_open(session.env, _TOP_HATCH_RC) or int(session.state.samus_y) > 165:
                    break
                _step(session, *(("DOWN", "X") if f % 4 < 2 else ("DOWN",)), reason="rt_drop_shoot_c10")
    # Drop down upper shaft + zigzag ledges onto row 74 floor (y=1163), dodging Rippers.
    for _ in range(420):
        if _aborted(session, deadline):
            return False
        st = session.state
        sx, sy = int(st.samus_x), int(st.samus_y)
        if _grounded(st) and 1152 <= sy <= 1174 and 24 <= sx <= 192:
            return True
        if sy > 1185:
            return True  # already fell past row 74 gap
        # Steer past zigzag ledges:
        # row 38 (y=608): solid 80..111 -> drop through x=144
        # row 47 (y=752): solid 112..175 -> drop through x=96
        # row 56 (y=896): solid 80..143 -> drop through x=160
        # row 65 (y=1040): solid 144..175 -> drop through x=104
        if sy < 560:
            # If Ice+Wave+Plasma froze a Ripper directly beneath (10,7), walk off it!
            if _grounded(st):
                tx = 88 if sx <= 128 else 164
            else:
                tx = 128
                for rip in _read_rippers(session.env):
                    if rip.freeze_timer == 0 and -12 <= (rip.y - sy) <= 56 and abs(rip.x - sx) < 30:
                        tx = 88 if rip.x >= 128 else 164
                        break
        elif sy < 616:
            tx = 148
        elif sy < 760:
            tx = 96
        elif sy < 904:
            tx = 160
        else:
            tx = 104
        d = "RIGHT" if sx < tx - 4 else ("LEFT" if sx > tx + 4 else None)
        _step(session, *((d,) if d else ()), reason="rt_drop_to_n1")
    return False


def _drop_n1_to_mid_junction(session: Any, *, deadline: float | None = None) -> bool:
    """Drop from n1 floor (y=1163) through right gap (cols 12..14) onto Mid Junction (126, 1611)."""
    _unmorph_clean(session, max_frames=16, deadline=deadline)
    for _ in range(380):
        if _aborted(session, deadline):
            return False
        st = session.state
        sx, sy = int(st.samus_x), int(st.samus_y)
        if _grounded(st) and 108 <= sx <= 185 and 1600 <= sy <= 1622:
            return True
        if sy < 1188:
            tx = 212
        elif sy < 1296:
            tx = 160
        elif sy < 1435:
            tx = 72
        else:
            tx = 128
        d = "RIGHT" if sx < tx - 4 else ("LEFT" if sx > tx + 4 else None)
        _step(session, *((d,) if d else ()), reason="rt_drop_to_mid")
    return False


def _drop_mid_to_bottom(session: Any, *, deadline: float | None = None) -> bool:
    """Drop from Mid Junction (126, 1611) through (102,9)/(104,9) and S-bend onto bottom floor (y=2443)."""
    _unmorph_clean(session, max_frames=16, deadline=deadline)
    skills.ensure_weapon_selected(session, skills.WEAPON_BEAM, max_frames=20)
    # 1. Break (102,9) with diagonal down-right (L+X) from x=134 (avoids row 98 ceiling bonk!),
    # then walk into the hole at x=152 and fire pure DOWN+X while dropping to break (104,9)!
    if int(session.state.samus_y) < 1700:
        if not _block_open(session.env, _MID_SHOT_TOP_RC):
            _walk_to_x(session, 134, tol=3, max_frames=80, deadline=deadline)
            _step(session, "RIGHT", reason="rt_drop_mid_face_r")
            for f in range(48):
                if _aborted(session, deadline):
                    return False
                if _block_open(session.env, _MID_SHOT_TOP_RC):
                    break
                _step(session, *(("L", "X") if f % 4 < 2 else ("L",)), reason="rt_drop_mid_diag")
        if _block_open(session.env, _MID_SHOT_TOP_RC) and not _block_open(session.env, _MID_SHOT_BOT_RC):
            _walk_to_x(session, 152, tol=4, max_frames=45, deadline=deadline)
            for f in range(42):
                if _aborted(session, deadline):
                    return False
                if _block_open(session.env, _MID_SHOT_BOT_RC) or int(session.state.samus_y) >= 1700:
                    break
                _step(session, *(("DOWN", "X") if f % 4 < 2 else ("DOWN",)), reason="rt_drop_shoot_mid")
    # 2. Drop through S-bend (row 111 cols 5..6 x=96 -> row 119 cols 8..10 x=152) and Lower Ripper Shaft!
    for _ in range(460):
        if _aborted(session, deadline):
            return False
        st = session.state
        sx, sy = int(st.samus_x), int(st.samus_y)
        if _grounded(st) and sy >= 2430 and 44 <= sx <= 212:
            return True
        if sy < 1635:
            tx = 154
        elif sy < 1775:
            tx = 96
        elif sy < 1915:
            tx = 152
        else:
            tx = 128
            for rip in _read_rippers(session.env):
                if rip.freeze_timer == 0 and -12 <= (rip.y - sy) <= 58 and abs(rip.x - sx) < 34:
                    tx = 56 if rip.x >= 128 else 200
                    break
        d = "RIGHT" if sx < tx - 4 else ("LEFT" if sx > tx + 4 else None)
        _step(session, *((d,) if d else ()), reason="rt_drop_to_bot")
    return False


# ---------------------------------------------------------------------------
# Segment 8: Unlock & exit target door + verify room change & door_def_ptr
# ---------------------------------------------------------------------------


def _unlock_and_exit_door(
    session: Any,
    door: RedTowerDoor,
    lock_color: str,
    *,
    deadline: float | None = None,
) -> tuple[bool, str]:
    """Walk to ``door``, unlock cap if locked, run through, settle, and verify exit."""
    _unmorph_clean(session, max_frames=20, deadline=deadline)
    if not _walk_to_x(session, door.stand_x, tol=6, run=True, max_frames=120, deadline=deadline):
        if int(session.state.room_id) != ROOM_RED_TOWER:
            return _wait_and_verify_exit(session, door, deadline=deadline)
        return False, "door_approach_failed"

    # Unlock locked doors (red, green, yellow, charge/ice/wave/spazer/plasma, blue).
    # Note: for n1 yellow door, door.stand_x=48 sits on solid `#` cols 2..3 (cols 4..7 are 0xF bomb blocks!).
    color = (lock_color or "blue").strip().lower()
    if color in ("yellow", "power_bomb", "pb"):
        # Ensure we are squarely on solid ground right beside the door cap before laying PB.
        _walk_to_x(session, door.stand_x, tol=4, max_frames=40, deadline=deadline)
        ok_u, _ = skills.open_locked_door_at_cap(
            session, door.cap_px, color, door_direction=door.side, max_frames=240, cancel_to_beam=True, deadline=deadline,
        )
        _unmorph_clean(session, max_frames=24, deadline=deadline)
        if not ok_u and int(session.state.room_id) == ROOM_RED_TOWER:
            return False, "yellow_door_unlock_failed"
    elif color not in ("blue", "open", ""):
        ok_u, _ = skills.open_locked_door_at_cap(
            session, door.cap_px, color, door_direction=door.side, max_frames=240, cancel_to_beam=True, deadline=deadline,
        )
        if not ok_u and int(session.state.room_id) == ROOM_RED_TOWER:
            return False, f"{color}_door_unlock_failed"
    else:
        skills.ensure_weapon_selected(session, skills.WEAPON_BEAM, max_frames=20)

    # Run into door (firing beam periodically if blue/beam cap is still shut).
    move_dir = "LEFT" if door.side == "left" else "RIGHT"
    for f in range(180):
        if _deadline_hit(deadline):
            return False, "door_exit_deadline"
        st = session.state
        if int(st.room_id) != ROOM_RED_TOWER:
            return _wait_and_verify_exit(session, door, deadline=deadline)
        if int(st.health) <= 0 or bool(getattr(st, "dead", False)):
            return False, "died_at_door"
        if color in ("blue", "open", "", "beam") and f % 6 == 0:
            _step(session, move_dir, "B", "X", reason="rt_door_shoot_run")
        else:
            _step(session, move_dir, "B", reason="rt_door_run")

    if int(session.state.room_id) != ROOM_RED_TOWER:
        return _wait_and_verify_exit(session, door, deadline=deadline)
    return False, "door_transition_timeout"


def _wait_and_verify_exit(
    session: Any,
    door: RedTowerDoor,
    *,
    deadline: float | None = None,
) -> tuple[bool, str]:
    ok_wait, _ = skills._wait_door_transition(
        session, ROOM_RED_TOWER, max_frames=320, settle_frames=2, deadline=deadline,
    )
    st = session.state
    if not ok_wait or int(st.room_id) == ROOM_RED_TOWER:
        return False, "door_settle_timeout"
    if int(st.health) <= 0 or bool(getattr(st, "dead", False)):
        return False, "died_in_door"
    if int(st.door_def_ptr) != door.door_ptr:
        return False, f"wrong_exit_0x{int(st.door_def_ptr):04X}_want_0x{door.door_ptr:04X}"
    return True, "ok"


# ---------------------------------------------------------------------------
# Public Entry Point
# ---------------------------------------------------------------------------


def solve_red_tower(
    session: Any,
    target_px: tuple[int, int] | None,
    *,
    goal_kind: str = "door",
    to_node: int | None = None,
    from_node: int | None = None,
    lock_color: str | None = None,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Solve any Red Tower (``0xA253``) door traversal cleanly (zero RAM writes).

    Restores the pre-call emulator snapshot bit-exact on failure so callers and
    recording tapes stay uncorrupted.
    """
    _ = (from_node, jobs)
    env = getattr(session, "env", None)
    if env is None or not hasattr(env, "em"):
        return False, 0, "missing_env"
    if _deadline_hit(deadline):
        return False, 0, "deadline_exceeded"
    if goal_kind != "door":
        return False, 0, "unsupported_goal_kind"

    st0 = session.state
    if int(st0.room_id) != ROOM_RED_TOWER:
        return False, 0, "wrong_room"

    door = resolve_red_tower_door(target_px, to_node=to_node)
    if door is None:
        return False, 0, "unknown_red_tower_door"

    snap0, frame0 = _snapshot(session)

    def _fail(reason: str) -> tuple[bool, int, str]:
        _restore(session, snap0, frame0)
        return False, 0, reason

    eff_lock = _detect_door_lock(session, door, lock_color)
    zone = classify_zone(int(st0.samus_x), int(st0.samus_y))

    # Fast feasibility checks (avoid wasting time on physically impossible states).
    if (zone == "n2" or door.zone == "n2") and zone != door.zone:
        if not _block_open(env, _N2_PB_WALL_RC):
            if not (_has_item(st0, ram.MORPH_BALL_MASK) and int(st0.power_bombs) >= 1):
                return _fail("need_power_bomb_for_n2")
    if zone == "bottom" and door.zone != "bottom":
        can_climb_lower = (
            _has_item(st0, ram.SPACE_JUMP_MASK)
            or _has_beam(st0, ram.ICE_BEAM_MASK)
            or _has_item(st0, ram.HI_JUMP_MASK)
            or (_has_item(st0, ram.MORPH_BALL_MASK) and _has_item(st0, ram.BOMBS_MASK))
        )
        if not can_climb_lower:
            return _fail("lower_shaft_impossible_loadout")

    trace: list[str] = []

    try:
        # Step A: If starting in n2 alcove and target is elsewhere, break out to Mid Junction.
        if zone == "n2" and door.zone != "n2":
            if not _exit_n2_alcove(session, deadline=deadline):
                return _fail("exit_n2_failed")
            trace.append("exit_n2")
            zone = "mid_junction"

        # Step B: Same-zone fast path (e.g. n3 <-> n4 on bottom floor, or already at target zone).
        if zone == door.zone:
            ok_ex, det_ex = _unlock_and_exit_door(session, door, eff_lock, deadline=deadline)
            if not ok_ex:
                return _fail(det_ex)
            used = max(0, int(getattr(session, "frame", frame0)) - frame0)
            return True, used, "+".join([*trace, f"exit_n{door.node_id}"])

        # Vertical ordering: bottom(0) < lower_sbend(1) < upper_sbend(2) < mid_junction(3) < mid_shaft(4) < n1(5) < upper_shaft(6) < top(7)
        rank = {
            "bottom": 0,
            "lower_sbend": 1,
            "upper_sbend": 2,
            "mid_junction": 3,
            "n2": 3,
            "mid_shaft": 4,
            "n1": 5,
            "upper_shaft": 6,
            "top": 7,
        }
        cur_r = rank[zone]
        tgt_r = rank[door.zone]

        # Step C: Climbing UPWARD.
        if cur_r < tgt_r or (cur_r == tgt_r and door.zone == "n2"):
            if cur_r == 0:
                ok_low, det_low = _climb_lower_shaft(session, deadline=deadline)
                if not ok_low:
                    return _fail(det_low)
                trace.append(det_low)
                cur_r = 1
            if cur_r == 1 and tgt_r >= 2:
                if not _climb_lower_to_upper_sbend(session, deadline=deadline):
                    return _fail("sbend_climb_failed")
                trace.append("sbend")
                cur_r = 2
            if cur_r == 2 and tgt_r >= 3:
                if not _break_mid_shot_blocks_and_climb(session, deadline=deadline):
                    return _fail("mid_shot_climb_failed")
                trace.append("mid_shot")
                cur_r = 3
            if door.zone == "n2":
                if not _enter_n2_alcove(session, deadline=deadline):
                    return _fail("enter_n2_failed")
                trace.append("enter_n2")
            else:
                if cur_r in (3, 4) and tgt_r >= 5:
                    if not _climb_mid_to_n1(session, deadline=deadline):
                        return _fail("mid_to_n1_failed")
                    trace.append("mid_to_n1")
                    cur_r = 5
                if cur_r in (5, 6) and tgt_r >= 7:
                    if not _climb_n1_to_ledge(session, deadline=deadline):
                        return _fail("n1_to_ledge_failed")
                    trace.append("n1_to_ledge")
                    reserve_pb = 1 if eff_lock in ("yellow", "power_bomb", "pb") else 0
                    ok_up, det_up = _climb_upper_shaft_to_top(session, reserve_pb=reserve_pb, deadline=deadline)
                    if not ok_up:
                        return _fail(det_up)
                    trace.append(det_up)

        # Step D: Descending DOWNWARD.
        else:
            if cur_r >= 6 and tgt_r <= 5:
                if not _drop_top_to_n1(session, deadline=deadline):
                    return _fail("drop_top_to_n1_failed")
                trace.append("drop_to_n1")
                cur_r = 5
            if cur_r in (4, 5) and tgt_r <= 3:
                if not _drop_n1_to_mid_junction(session, deadline=deadline):
                    return _fail("drop_n1_to_mid_failed")
                trace.append("drop_to_mid")
                cur_r = 3
            if door.zone == "n2":
                if not _enter_n2_alcove(session, deadline=deadline):
                    return _fail("enter_n2_failed")
                trace.append("enter_n2")
            elif cur_r >= 1 and tgt_r == 0:
                if not _drop_mid_to_bottom(session, deadline=deadline):
                    return _fail("drop_to_bot_failed")
                trace.append("drop_to_bot")

        # Step E: Unlock and exit target door!
        ok_ex, det_ex = _unlock_and_exit_door(session, door, eff_lock, deadline=deadline)
        if not ok_ex:
            return _fail(det_ex)
        used = max(0, int(getattr(session, "frame", frame0)) - frame0)
        return True, used, "+".join([*trace, f"exit_n{door.node_id}"])

    except (RuntimeError, TimeoutError) as exc:
        return _fail(f"exception:{type(exc).__name__}")


__all__ = [
    "RED_TOWER_DOORS",
    "ROOM_RED_TOWER",
    "RedTowerDoor",
    "RipperInfo",
    "can_handle_red_tower",
    "classify_zone",
    "resolve_red_tower_door",
    "solve_red_tower",
]
