"""Map Rando Hard solvers for Mockball, Short-Charge / Shinesparks, Suitless Maridia, Gravity Jumps, Sand, and Suitless Lava Dives.

Clean-track contract: ZERO RAM writes anywhere in this module (strictly read-only
WRAM + Clean controller inputs + rollout snapshot save/restore on ``env.em``).

Public dispatch surface for Wave 2 integration:
    ``try_hard_speed_solver(session, target_px, *, room_id, from_node, to_node,
      goal_kind, strat_names=(), lock_color=None, item_plm_slot=None,
      deadline=None, jobs=4) -> tuple[bool, int, str]``

Reusable primitives:
- :func:`toggle_equipment_via_pause` — Clean Pause->Equipment toggle (``canDisableEquipment``)
- :func:`execute_mockball` — Generalized NTSC Mockball (``canMockball``)
- :func:`build_short_charge` — NTSC 20-tile / 24-tile heated short charge (phase-searched)
- :func:`store_and_fire_shinespark` — Up / Left / Right / Up-Left / Up-Right + mid-air sparks
- :func:`water_shinecharge` — Air-to-water & underwater shinecharge (``canWaterShineCharge``)
- :func:`execute_speedy_jump` — Blue-speed / dash jump + buffered turnaround
- :func:`execute_gravity_jump` — Exact NTSC pause-toggle Gravity Jump (``canGravityJump``)
- :func:`execute_midair_spring_ball_jump` — Exact NTSC single/double Mid-Air Spring Ball Jump (``canSpringBallJumpMidAir`` / ``canDoubleSpringBallJumpMidAir``)
- :func:`execute_space_jump_water_bounce` — Suitless waterline Space Jump bounce
- :func:`execute_sand_turnaround_pickup` — West Sand Pit ``n6->n4`` Morph Turnaround / Aim Cancel
- :func:`execute_suitless_lava_dive` — Suitless lava/acid navigation & exit
- :func:`climb_suitless_water` — Generalized suitless Maridia climb & crossing
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
import math
import time
from typing import Any

import numpy as np

from super_metroid import ram
from super_metroid.maprando import reactive_nav, skills
from super_metroid.rooms import pathfind
from super_metroid.routes.controller_common import CROUCH_POSES, is_morph
from super_metroid.routes.runtime import buttons, idle_action
from super_metroid.routes.skills import beam
from super_metroid.routes.skills.shinespark import (
    ECHOES_FULL,
    KNOCKBACK_POSES,
    SPARK_POSES,
    crouch_store,
    read_spark_wram,
)
from super_metroid.routes.skills.shinespark_plans import (
    NTSC_MAGIC_DASH_FRAMES,
    short_charge_plan,
)

# ---------------------------------------------------------------------------
# Room IDs & WRAM read-only constants
# ---------------------------------------------------------------------------

ROOM_EARLY_SUPERS = 0x9BC8
ROOM_ICE_BEAM_GATE = 0xA815
ROOM_CROCOMIRE_SPEEDWAY = 0xA923
ROOM_MOAT = 0x95FF
ROOM_WEST_OCEAN = 0x93FE
ROOM_EAST_OCEAN = 0x94FD
ROOM_GAUNTLET_ETANK = 0x965B
ROOM_AQUEDUCT = 0xD5A7
ROOM_BOWLING_ALLEY = 0xC98E
ROOM_LANDING_SITE = 0x91F8
ROOM_WEST_CACTUS_ALLEY = 0xD9FE
ROOM_EAST_CACTUS_ALLEY = 0xDA2B
ROOM_WEST_SAND_PIT = 0xD4EF
ROOM_MAIN_STREET = 0xCFC9
ROOM_MT_EVEREST = 0xD0B9
ROOM_CRAB_SHAFT = 0xD1A3
ROOM_FISH_TANK = 0xD017
ROOM_LAVA_DIVE = 0xAF14
ROOM_AMPHITHEATRE = 0xB4E5
ROOM_SPIKY_PLATFORMS = 0xAE07
ROOM_PILLAR_ROOM = 0xB457
ROOM_PLOWERHOUSE = 0xB482
ROOM_VOLCANO_ROOM = 0xAE32
ROOM_THE_BEACH = 0xD1DD
ROOM_SPONGE_BATH = 0xCD5C
ROOM_PANTS_ROOM = 0xD646
ROOM_PLASMA_SPARK = 0xD340
ROOM_MARIDIA_TUBE = 0xCEFB
ROOM_BOTWOON_ETANK = 0xD7E4

_ADDR_PAUSE_MENU_INDEX = 0x0727
_ADDR_EQUIP_COL = 0x0755
_ADDR_EQUIP_ROW = 0x0756
_ADDR_MESSAGE_BOX_INDEX = 0x1C1F
_ADDR_ITEM_FANFARE = 0x0E1E
_ADDR_FX1_LIQUID_Y = 0x195E
_ADDR_FX1_HAZARD_Y = 0x1962
_ADDR_FX1_KIND = 0x196E  # 0x0002=Lava, 0x0004=Acid, 0x0006=Water
_ADDR_INVULN_TIMER = 0x18A8
_ADDR_EPROJ_ID = 0x1997
_ADDR_EPROJ_X = 0x1A4B
_ADDR_EPROJ_Y = 0x1A93

_GS_ORDINARY = 0x08
_GS_PAUSE_FADE_OUT = 0x0C
_GS_PAUSE_START = 0x0D
_GS_PAUSED = 0x0F
_GS_UNPAUSE_FADE_IN = 0x12

# Pause Equipment screen fixed (col, row) coordinates verified on NTSC ROM.
EQUIPMENT_MENU_POS: dict[int, tuple[int, int]] = {
    ram.VARIA_MASK: (2, 0),
    ram.GRAVITY_MASK: (2, 1),
    ram.MORPH_BALL_MASK: (2, 2),
    ram.BOMBS_MASK: (2, 3),
    ram.SPRING_BALL_MASK: (2, 4),
    ram.SCREW_ATTACK_MASK: (2, 5),
    ram.HI_JUMP_MASK: (3, 0),
    ram.SPACE_JUMP_MASK: (3, 1),
    ram.SPEED_BOOSTER_MASK: (3, 2),
}

_STANDING_POSES: frozenset[int] = frozenset({1, 2, 3, 4, 5, 6, 7, 8})
_SPARK_ACTIVE_POSES: frozenset[int] = SPARK_POSES | frozenset({0xC7, 0xC8})

# Shinespark aim button mappings for SNES harness (R = Aim Up, L = Aim Down, A = Jump/Activate).
SHINESPARK_DIRECTION_AIM: dict[str, tuple[str, ...]] = {
    "UP": ("UP",),
    "LEFT": ("LEFT",),
    "RIGHT": ("RIGHT",),
    "UP_LEFT": ("LEFT", "R"),
    "UP_RIGHT": ("RIGHT", "R"),
}

_MOCKBALL_ROOMS: frozenset[int] = frozenset({
    ROOM_EARLY_SUPERS,
    0xA815,  # Ice Beam Gate Room
    0xAC83,  # Green Bubbles Tunnel
    0x9E9F,  # Morph Ball Room
    0x9D19,  # Big Pink
    ROOM_EAST_OCEAN,
    0x975C,  # Pit Room
    0x9AD9,  # Green Brinstar Main Shaft
    0xA6A1,  # Warehouse Entrance
    0xA788,  # Cathedral
    0xA7B3,  # Cathedral Entrance
    0xAB64,  # Grapple Tutorial Room 3
    0xAC5A,  # Norfair Reserve Tank Room
    0xACB3,  # Bubble Mountain
})

_LAVA_DIVE_ROOMS: frozenset[int] = frozenset({
    ROOM_LAVA_DIVE,
    ROOM_AMPHITHEATRE,
    ROOM_SPIKY_PLATFORMS,
    ROOM_PILLAR_ROOM,
    ROOM_PLOWERHOUSE,
    ROOM_VOLCANO_ROOM,
    0xAB8F,  # Indiana Jones Room
    0xB1E5,  # Acid Statue Room
    0xB656,  # Three Musketeers' Room
})

_SUITLESS_WATER_ROOMS: frozenset[int] = frozenset({
    ROOM_MAIN_STREET,
    ROOM_MT_EVEREST,
    ROOM_CRAB_SHAFT,
    ROOM_FISH_TANK,
    ROOM_WEST_CACTUS_ALLEY,
    ROOM_EAST_CACTUS_ALLEY,
    ROOM_WEST_SAND_PIT,
    ROOM_THE_BEACH,
    ROOM_SPONGE_BATH,
    ROOM_EAST_OCEAN,
    ROOM_MOAT,
    0xCEFB,  # Maridia Tube
    0xD055,  # Mama Turtle Room
    0xD104,  # Red Fish Room
    0xD21C,  # Crab Hole
    0xD461,  # West Sand Hall
    0xD48E,  # Oasis
    0xD4C2,  # East Sand Hall
    0xD51E,  # East Sand Pit
    0xD5A7,  # Aqueduct
    0xD5EC,  # Butterfly Room
    0xD646,  # Pants Room
    0xD6D0,  # Spring Ball Room
    0xD72A,  # Colosseum
    0xD913,  # Halfie Climb Room
})

_SHINESPARK_STRAT_KEYWORDS: tuple[str, ...] = (
    "shinespark",
    "spark",
    "shortcharge",
    "short charge",
    "shinecharge",
    "speedy",
    "speed booster",
    "blue speed",
    "reverse spark",
)

_MOCKBALL_STRAT_KEYWORDS: tuple[str, ...] = ("mockball", "machball")

_SUITLESS_STRAT_KEYWORDS: tuple[str, ...] = (
    "suitless",
    "gravity jump",
    "water bounce",
    "space jump",
    "sand",
    "turn around",
    "turnaround",
    "lava dive",
    "acid",
    "cross room jump",
)


# ---------------------------------------------------------------------------
# Section 0: Clean session, read-only WRAM & Pause Equipment Toggle helpers
# ---------------------------------------------------------------------------


def _deadline_exceeded(deadline: float | None) -> bool:
    return deadline is not None and time.monotonic() >= deadline


def _clamp_jobs(jobs: int) -> int:
    return max(1, min(4, int(jobs)))


def _sync(session: Any) -> ram.SuperMetroidState:
    return skills._sync_session(session)


def _restore(session: Any, blob: bytes, frame: int) -> None:
    skills._restore_snapshot(session, blob, frame)


def _step(session: Any, *names: str, reason: str = "hard_speed") -> ram.SuperMetroidState:
    return session.step(buttons(*names) if names else idle_action(), reason)


def _step_for(
    session: Any,
    count: int,
    *names: str,
    stop: Callable[[], bool] | None = None,
    reason: str = "hard_speed",
) -> int:
    used = 0
    for _ in range(max(0, int(count))):
        if stop is not None and stop():
            break
        _step(session, *names, reason=reason)
        used += 1
    return used


def _read_u16(env: Any, addr: int, default: int = 0) -> int:
    try:
        return int(ram.read_wram_u16(env, addr))
    except Exception:
        return default


def _read_liquid_info(env: Any, room_h_tiles: int) -> tuple[int | None, int | None, int]:
    """Read-only ``(water_y_px, hazard_y_px, fx_kind)`` from FX1 WRAM."""
    if env is None or room_h_tiles <= 0:
        return None, None, 0
    kind = _read_u16(env, _ADDR_FX1_KIND, 0)
    liq_y = _read_u16(env, _ADDR_FX1_LIQUID_Y, 0xFFFF)
    haz_y = _read_u16(env, _ADDR_FX1_HAZARD_Y, 0xFFFF)
    max_px = room_h_tiles * 16
    water_y = liq_y if (kind == 0x0006 and 0 < liq_y < max_px) else None
    hazard_y: int | None = None
    if kind in (0x0002, 0x0004):
        if 0 < haz_y < max_px:
            hazard_y = haz_y
        elif 0 < liq_y < max_px:
            hazard_y = liq_y
    return water_y, hazard_y, kind


def _is_morphed(st: ram.SuperMetroidState) -> bool:
    return skills._is_morphed_state(st)


def _stand_up_clean(session: Any, max_frames: int = 26) -> bool:
    for _ in range(max_frames):
        st = session.state
        if int(st.pose) in _STANDING_POSES and not _is_morphed(st):
            return True
        _step(session, "UP", reason="hs_stand")
        if int(session.state.pose) in _STANDING_POSES:
            return True
        _step(session, reason="hs_stand_gap")
    return not _is_morphed(session.state) and int(session.state.pose) not in CROUCH_POSES


def _capture_item_base(session: Any, room_id: int, item_plm_slot: int | None) -> Any | None:
    if item_plm_slot is None:
        return None
    env = getattr(session, "env", None)
    if env is None:
        return None
    from super_metroid.maprando import runner

    return runner._capture_step_item_baseline(
        env, session.state, room_id=room_id, slot=item_plm_slot, item_arg=None, item_name=None,
    )


def _item_collected(session: Any, base: Any | None) -> bool:
    if base is None:
        return False
    from super_metroid.maprando import runner

    return bool(runner._verify_step_item_collected(session.env, session.state, base))


def _finish_to_goal(
    session: Any,
    target_px: tuple[int, int],
    *,
    start_room_id: int,
    goal_kind: str,
    lock_color: str | None = None,
    item_plm_slot: int | None = None,
    item_base: Any | None = None,
    max_frames: int = 520,
    deadline: float | None = None,
) -> bool:
    """Finish final tiles to a door or item cleanly (opens locks, waits transitions)."""
    st = _sync(session)
    if int(st.health) <= 0:
        return False
    if goal_kind == "door" and int(st.room_id) != start_room_id:
        ok_d, _ = skills._wait_door_transition(session, start_room_id, deadline=deadline)
        return ok_d
    if goal_kind == "item" and item_base is not None and _item_collected(session, item_base):
        return True
    if _deadline_exceeded(deadline):
        return False

    # If close to a locked door cap, open the lock directly first.
    if (
        goal_kind == "door"
        and lock_color
        and lock_color.strip().lower() not in ("blue", "open", "beam", "")
        and math.hypot(int(st.samus_x) - target_px[0], int(st.samus_y) - target_px[1]) <= 96.0
    ):
        skills.open_locked_door_at_cap(session, target_px, lock_color, deadline=deadline)
        st = _sync(session)
        if int(st.room_id) != start_room_id:
            ok_d, _ = skills._wait_door_transition(session, start_room_id, deadline=deadline)
            return ok_d

    r = reactive_nav.run_reactive_nav(
        session,
        target_px,
        goal_kind=goal_kind,
        lock_color=lock_color,
        item_plm_slot=item_plm_slot,
        max_frames=max_frames,
        stall_frames=min(200, max_frames),
        restore_on_fail=False,
        capture_best_snapshot=False,
        deadline=deadline,
    )
    st = _sync(session)
    if int(st.health) <= 0:
        return False
    if goal_kind == "door":
        if int(st.room_id) != start_room_id or int(st.door_transition) != 0:
            ok_d, _ = skills._wait_door_transition(session, start_room_id, deadline=deadline)
            return ok_d
        return bool(r.reached)
    if item_base is not None:
        return _item_collected(session, item_base)
    return bool(r.reached)


def toggle_equipment_via_pause(
    session: Any,
    item_mask: int,
    enable: bool,
    *,
    carry_jump: bool = False,
    already_pausing: bool = False,
    resume_to_gameplay: bool = True,
    deadline: float | None = None,
) -> tuple[bool, int]:
    """Cleanly enable or disable a collected equipment item via the Pause Equipment screen.

    Works for any subset of collected items using fixed NTSC cursor coordinates
    (``$0755`` column, ``$0756`` row) and verifies ``$09A2`` (``equipped_items``).
    ZERO RAM writes.
    """
    env = getattr(session, "env", None)
    if env is None or item_mask not in EQUIPMENT_MENU_POS or _deadline_exceeded(deadline):
        return False, 0
    st0 = _sync(session)
    if not (int(st0.collected_items) & item_mask):
        return False, 0
    currently_on = bool(int(st0.equipped_items) & item_mask)
    if currently_on == bool(enable) and not already_pausing:
        return True, 0

    f0 = int(getattr(session, "frame", 0))
    target_col, target_row = EQUIPMENT_MENU_POS[item_mask]

    if not already_pausing:
        _step(session, "START", reason="equip_pause_open")
        for _ in range(95):
            if _read_u16(env, ram.ADDR_GAME_STATE) == _GS_PAUSED:
                break
            _step(session, "R", reason="equip_pause_wait")

    # Switch to Equipment tab ($0727 == 1) once paused ($0998 == 0x0F).
    for _ in range(130):
        if _deadline_exceeded(deadline):
            return False, int(getattr(session, "frame", f0)) - f0
        gs = _read_u16(env, ram.ADDR_GAME_STATE)
        if gs == _GS_PAUSED and _read_u16(env, _ADDR_PAUSE_MENU_INDEX) == 1:
            break
        _step(session, "R", reason="equip_tab")

    if _read_u16(env, ram.ADDR_GAME_STATE) != _GS_PAUSED or _read_u16(env, _ADDR_PAUSE_MENU_INDEX) != 1:
        return False, int(getattr(session, "frame", f0)) - f0

    # Navigate column ($0755 low byte) then unified (col, row) stack ($0755, $0756).
    # On NTSC Pause Equipment screen, col 2 (Suits/Misc, rows 0..5) and col 3 (Boots:
    # HiJump/SpaceJump/SpeedBooster, rows 0..2) form ONE vertical stack navigated via UP/DOWN!
    for _ in range(16):
        col = _read_u16(env, _ADDR_EQUIP_COL) & 0xFF
        if (target_col >= 2 and col >= 2) or col == target_col:
            break
        _step(session, "RIGHT" if col < target_col else "LEFT", reason="equip_col")
        _step(session, reason="equip_col_gap")

    for _ in range(32):
        col = _read_u16(env, _ADDR_EQUIP_COL) & 0xFF
        row = _read_u16(env, _ADDR_EQUIP_ROW) & 0xFF
        if (col, row) == (target_col, target_row):
            break
        if target_col >= 2 and col >= 2:
            _step(session, "DOWN" if (col, row) < (target_col, target_row) else "UP", reason="equip_row")
        else:
            _step(session, "DOWN" if row < target_row else "UP", reason="equip_row")
        _step(session, reason="equip_row_gap")

    # Toggle only if still not matching desired state.
    if bool(_read_u16(env, ram.ADDR_EQUIPPED_ITEMS) & item_mask) != bool(enable):
        for _ in range(12):
            _step(session, "A", reason="equip_toggle")
            if bool(_read_u16(env, ram.ADDR_EQUIPPED_ITEMS) & item_mask) == bool(enable):
                break
            _step(session, reason="equip_toggle_gap")

    toggled_ok = bool(_read_u16(env, ram.ADDR_EQUIPPED_ITEMS) & item_mask) == bool(enable)

    # Unpause cleanly (optionally carrying A through fade-in for Gravity Jump!).
    resume_keys = ("START", "A") if carry_jump else ("START",)
    for _ in range(100):
        gs = _read_u16(env, ram.ADDR_GAME_STATE)
        if gs == _GS_UNPAUSE_FADE_IN or gs == _GS_ORDINARY:
            break
        _step(session, *resume_keys, reason="equip_resume")

    if resume_to_gameplay:
        hold_keys = ("A",) if carry_jump else ()
        for _ in range(120):
            if _read_u16(env, ram.ADDR_GAME_STATE) == _GS_ORDINARY:
                break
            _step(session, *hold_keys, reason="equip_fade_in")

    _sync(session)
    return toggled_ok, int(getattr(session, "frame", f0)) - f0


def _read_beam_guide(
    env: Any,
    start_px: tuple[int, int],
    target_px: tuple[int, int],
    *,
    clipdata: ram.RoomClipdata | None = None,
) -> list[tuple[int, int]]:
    """Build a simplified tile-center guide from Samus to ``target_px``."""
    cd = clipdata if clipdata is not None else ram.read_room_clipdata(env)
    st = ram.parse_env_state(env)
    caps = pathfind.inventory_caps_from_state(st)
    sx_t = max(0, min(cd.width - 1, int(start_px[0]) // 16))
    sy_t = max(0, min(cd.height - 1, int(start_px[1]) // 16))
    tx_t = max(0, min(cd.width - 1, int(target_px[0]) // 16))
    ty_t = max(0, min(cd.height - 1, int(target_px[1]) // 16))
    tiles = pathfind.grid_path_inventory(cd.clip, (sx_t, sy_t), (tx_t, ty_t), bts=cd.bts, caps=caps)
    if not tiles or len(tiles) < 2:
        return [start_px, target_px]
    pts = [(gx * 16 + 8, gy * 16 + 8) for gx, gy in tiles]
    pts[0] = start_px
    pts[-1] = target_px
    # Thin consecutive points closer than 24px while keeping corners.
    out: list[tuple[int, int]] = [pts[0]]
    for pt in pts[1:-1]:
        if math.hypot(pt[0] - out[-1][0], pt[1] - out[-1][1]) >= 24.0:
            out.append(pt)
    if math.hypot(pts[-1][0] - out[-1][0], pts[-1][1] - out[-1][1]) >= 8.0 or len(out) == 1:
        out.append(pts[-1])
    return out


# ---------------------------------------------------------------------------
# Section 1: Generalized Mockball (canMockball)
# ---------------------------------------------------------------------------


def execute_mockball(
    session: Any,
    direction: str,
    *,
    target_x: int | None = None,
    max_drop_y: int | None = None,
    min_momentum_x: int = 2,
    run_frames_candidates: Sequence[int] | None = None,
    jump_frames_candidates: Sequence[int] = (2, 3, 4),
    air_frames_candidates: Sequence[int] = (4, 5, 6, 7, 8),
    roll_budget: int = 115,
    stop_pred: Callable[[ram.SuperMetroidState], bool] | None = None,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Generalized NTSC Mockball primitive (supports both ``LEFT`` and ``RIGHT``).

    Executes run-up (optional shoulder arm-pump) -> short unspun hop -> double-Down
    morph while holding Dash+Jump -> full-momentum Morph Ball roll across crumble
    bridges / closing shutters. Uses live snapshot rollout search with 0 RAM writes.
    """
    _ = jobs  # fast single-env rollout takes <0.3s
    env = getattr(session, "env", None)
    if env is None or not hasattr(env, "em") or _deadline_exceeded(deadline):
        return False, 0, "no_env_or_deadline"
    st0 = _sync(session)
    if not (int(st0.equipped_items) & ram.MORPH_BALL_MASK):
        return False, 0, "no_morph"

    dir_btn = "LEFT" if direction.upper() == "LEFT" else "RIGHT"
    rightward = dir_btn == "RIGHT"
    start_room = int(st0.room_id)
    f0 = int(getattr(session, "frame", 0))
    base_snap = env.em.get_state()

    if _is_morphed(st0):
        _stand_up_clean(session, max_frames=24)
        st0 = _sync(session)

    snap = env.em.get_state()
    frame_snap = int(getattr(session, "frame", f0))
    start_x = int(st0.samus_x)
    start_y = int(st0.samus_y)
    eff_max_drop_y = (start_y + 26) if max_drop_y is None else int(max_drop_y)
    eff_target_x = (start_x + 160 if rightward else start_x - 160) if target_x is None else int(target_x)

    if run_frames_candidates is None:
        run_cands: tuple[int, ...] = (32, 34, 36, 38, 40, 42, 44, 46, 48, 52, 56, 28, 24, 20)
    else:
        run_cands = tuple(int(r) for r in run_frames_candidates)

    a_run = buttons(dir_btn, "B")
    a_pump = buttons(dir_btn, "B", "L")
    a_jump = buttons(dir_btn, "B", "A")
    a_morph_down = buttons("B", "A", "DOWN")
    a_morph_mid = buttons("B", "A")
    a_roll = buttons(dir_btn, "B", "A")
    a_roll_plain = buttons(dir_btn, "B")

    def _reached(st: ram.SuperMetroidState) -> bool:
        if int(st.room_id) != start_room or int(st.health) <= 0:
            return False
        if int(st.samus_y) > eff_max_drop_y:
            return False
        if stop_pred is not None:
            return bool(stop_pred(st))
        if rightward:
            return int(st.samus_x) >= eff_target_x
        return int(st.samus_x) <= eff_target_x

    def _probe(rf: int, jf: int, af: int, pump: bool, hold_a_roll: bool) -> tuple[int, int] | None:
        env.em.set_state(snap)
        for t in range(rf):
            env.step(a_pump if (pump and t % 2 == 0) else a_run)
        for _ in range(jf):
            env.step(a_jump)
        for _ in range(af):
            env.step(a_run)
        # Double-Down morph sequence while preserving dash+jump momentum.
        env.step(a_morph_down)
        env.step(a_morph_mid)
        env.step(a_morph_mid)
        env.step(a_morph_down)
        act_roll = a_roll if hold_a_roll else a_roll_plain
        peak_mx = 0
        for t in range(1, roll_budget + 1):
            env.step(act_roll)
            # Sample every frame once past early roll, or every 2 frames initially.
            if t < 16 and t % 2 == 1:
                continue
            st = ram.parse_env_state(env, mode="nav")
            if int(st.room_id) != start_room or int(st.health) <= 0:
                return None
            if int(st.samus_y) > eff_max_drop_y:
                return None
            if t >= 6 and _is_morphed(st):
                peak_mx = max(peak_mx, abs(int(st.momentum_x)) + abs(int(st.velocity_x)))
            if t >= 10 and not _is_morphed(st):
                return None
            if _reached(st) and peak_mx >= min_momentum_x:
                return t, peak_mx
        return None

    best: tuple[int, int, int, int, bool, bool, int] | None = None
    for pump in (True, False):
        for rf in run_cands:
            if _deadline_exceeded(deadline):
                break
            for jf in jump_frames_candidates:
                for af in air_frames_candidates:
                    res = _probe(rf, int(jf), int(af), pump, True)
                    if res is not None:
                        roll_t, peak_mx = res
                        tot = rf + int(jf) + int(af) + 4 + roll_t
                        if best is None or tot < best[0]:
                            best = (tot, rf, int(jf), int(af), pump, True, roll_t)
                            # Early exit once we have a fast clean pumped mockball.
                            if pump and tot <= 145:
                                break
                if best is not None and best[4] and best[0] <= 145:
                    break
            if best is not None and best[4] and best[0] <= 145:
                break
        if best is not None:
            break

    if best is None:
        # Second pass with shorter air/run windows (e.g. tight corridors).
        for rf in (16, 20, 24, 28, 30):
            if _deadline_exceeded(deadline):
                break
            for jf in (2, 3):
                for af in (3, 4, 5, 6, 7):
                    res = _probe(rf, jf, af, False, False)
                    if res is not None:
                        roll_t, _ = res
                        tot = rf + jf + af + 4 + roll_t
                        if best is None or tot < best[0]:
                            best = (tot, rf, jf, af, False, False, roll_t)

    if best is None:
        _restore(session, base_snap, f0)
        return False, 0, "mockball_no_hit"

    _, rf_w, jf_w, af_w, pump_w, hold_a_w, roll_w = best
    _restore(session, snap, frame_snap)
    for t in range(rf_w):
        if pump_w and t % 2 == 0:
            _step(session, dir_btn, "B", "L", reason="mockball_run_pump")
        else:
            _step(session, dir_btn, "B", reason="mockball_run")
    _step_for(session, jf_w, dir_btn, "B", "A", reason="mockball_hop")
    _step_for(session, af_w, dir_btn, "B", reason="mockball_air")
    _step(session, "B", "A", "DOWN", reason="mockball_morph1")
    _step_for(session, 2, "B", "A", reason="mockball_morph_gap")
    _step(session, "B", "A", "DOWN", reason="mockball_morph2")
    roll_keys = (dir_btn, "B", "A") if hold_a_w else (dir_btn, "B")
    _step_for(
        session,
        roll_w + 4,
        *roll_keys,
        stop=lambda: _reached(session.state),
        reason="mockball_roll",
    )
    st_end = _sync(session)
    if _reached(st_end):
        return True, int(getattr(session, "frame", f0)) - f0, f"mockball_ok:rf={rf_w},jf={jf_w},af={af_w}"
    _restore(session, base_snap, f0)
    return False, 0, "mockball_commit_miss"


def solve_early_supers_mockball(
    session: Any,
    target_px: tuple[int, int],
    *,
    from_node: int | None = None,
    to_node: int | None = None,
    goal_kind: str = "door",
    lock_color: str | None = None,
    item_plm_slot: int | None = None,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Early Supers Room (``0x9BC8``) Mockball (``n1->n2`` & ``n1->n4``) with Morph only (no SpeedBooster)."""
    _ = from_node
    env = getattr(session, "env", None)
    if env is None or not hasattr(env, "em") or _deadline_exceeded(deadline):
        return False, 0, "no_env"
    st0 = _sync(session)
    if int(st0.room_id) != ROOM_EARLY_SUPERS or not (int(st0.equipped_items) & ram.MORPH_BALL_MASK):
        return False, 0, "precondition_unmet"
    want_n4 = (to_node == 4) or (goal_kind == "item" and int(target_px[1]) <= 180)
    if int(st0.samus_x) > 220 or (not want_n4 and int(target_px[0]) < 620):
        return False, 0, "not_west_to_east"

    f0 = int(getattr(session, "frame", 0))
    snap0 = env.em.get_state()
    item_base = _capture_item_base(session, ROOM_EARLY_SUPERS, item_plm_slot) if goal_kind == "item" else None

    # 1. Climb out of the y=391 entrance pocket onto the y=347 crumble bridge ledge runway.
    if int(session.state.samus_y) > 360:
        pocket_snap = env.em.get_state()
        pocket_frame = int(getattr(session, "frame", f0))
        pocket_seq: tuple[tuple[int, tuple[str, ...]], ...] = (
            (4, ("RIGHT",)),
            (4, ("RIGHT", "DOWN")),
            (8, ("LEFT",)),
            (4, ("RIGHT", "A")),
            (20, ("A",)),
            (4, ()),
        )
        picked_idle: int | None = None
        for iw in (2, 0, 4, 6, 8, 10, 1, 3, 5, 7, 9, 12, 14):
            env.em.set_state(pocket_snap)
            for _ in range(iw):
                env.step(idle_action())
            for cnt, ks in pocket_seq:
                act = buttons(*ks) if ks else idle_action()
                for _ in range(cnt):
                    env.step(act)
            st_p = ram.parse_env_state(env, mode="nav")
            if 72 <= int(st_p.samus_x) <= 118 and int(st_p.samus_y) <= 355:
                picked_idle = iw
                break
        _restore(session, pocket_snap, pocket_frame)
        if picked_idle is not None:
            _step_for(session, picked_idle, reason="es_pocket_idle")
            for cnt, ks in pocket_seq:
                _step_for(session, cnt, *ks, reason="es_pocket_climb")
        else:
            # Fallback: reactive climb onto ledge (92, 347).
            reactive_nav.run_reactive_nav(
                session, (92, 347), goal_kind="region", goal_radius_px=16.0,
                max_frames=160, stall_frames=80, restore_on_fail=False, deadline=deadline,
            )
        st_l = _sync(session)
        if int(st_l.samus_y) > 360:
            _restore(session, snap0, f0)
            return False, 0, "early_supers_missed_ledge"

    # 2. Execute NTSC Mockball across all crumble blocks and under all three closing shutters.
    ok_mb, _, mb_detail = execute_mockball(
        session,
        "RIGHT",
        target_x=668,
        max_drop_y=372,
        min_momentum_x=2,
        run_frames_candidates=(32, 34, 36, 38, 40, 42, 44, 46, 48, 30, 50, 52),
        jump_frames_candidates=(2, 3, 4),
        air_frames_candidates=(5, 6, 7, 8, 4),
        roll_budget=105,
        deadline=deadline,
        jobs=jobs,
    )
    if not ok_mb:
        _restore(session, snap0, f0)
        return False, 0, f"early_supers_{mb_detail}"

    # 3. Roll cleanly past the last shutter into the east pocket, stand up, and finish to n2 or n4!
    _step_for(
        session,
        24,
        "RIGHT",
        "B",
        stop=lambda: int(session.state.samus_x) >= 696 or int(session.state.samus_y) >= 385,
        reason="es_clear_shutter",
    )
    _stand_up_clean(session, max_frames=25)

    if want_n4:
        # Align under r17 shot block (cols 42..43, x=676..688), shoot UP to open shaft, climb & grab n4 (72, 104)!
        skills.ensure_weapon_selected(session, 0, max_frames=20)
        for _ in range(45):
            if 676 <= int(session.state.samus_x) <= 688 or _deadline_exceeded(deadline):
                break
            _step(session, "LEFT" if int(session.state.samus_x) > 684 else "RIGHT", reason="es_n4_align")
        for t in range(44):
            if int(ram.read_room_clipdata(env).clip[17, 42]) == 0 or _deadline_exceeded(deadline):
                break
            _step(session, "UP", "X", reason="es_n4_shoot_r17") if t % 5 < 2 else _step(session, "UP", reason="es_n4_aim_r17")
        reactive_nav.run_reactive_nav(
            session, target_px, goal_kind="item", item_plm_slot=item_plm_slot,
            max_frames=950, stall_frames=240, restore_on_fail=False, deadline=deadline,
        )
        if item_base is not None and not _item_collected(session, item_base) and int(session.state.samus_y) <= 155:
            for t in range(260):
                if _item_collected(session, item_base) or _deadline_exceeded(deadline):
                    break
                st = session.state
                if int(st.vertical_direction) == 0 and t % 18 < 3:
                    _step(session, "LEFT", "B", "A", reason="es_n4_hop")
                elif int(st.vertical_direction) == 1:
                    _step(session, "LEFT", "B", "A", reason="es_n4_air")
                else:
                    _step(session, "LEFT", "B", "X", reason="es_n4_run") if t % 6 < 2 else _step(session, "LEFT", "B", reason="es_n4_run")
        if (item_base is not None and _item_collected(session, item_base)) or (
            item_base is None and math.hypot(int(session.state.samus_x) - target_px[0], int(session.state.samus_y) - target_px[1]) <= 24.0
        ):
            return True, int(getattr(session, "frame", f0)) - f0, f"early_supers_mockball_n4({mb_detail})"
        _restore(session, snap0, f0)
        return False, 0, "early_supers_n4_finish_failed"

    ok_fin = _finish_to_goal(
        session,
        target_px,
        start_room_id=ROOM_EARLY_SUPERS,
        goal_kind=goal_kind,
        lock_color=lock_color,
        item_plm_slot=item_plm_slot,
        item_base=item_base,
        max_frames=320,
        deadline=deadline,
    )
    if ok_fin:
        return True, int(getattr(session, "frame", f0)) - f0, f"early_supers_mockball({mb_detail})"
    _restore(session, snap0, f0)
    return False, 0, "early_supers_finish_failed"


def solve_ice_beam_gate_mockball(
    session: Any,
    target_px: tuple[int, int],
    *,
    from_node: int | None = None,
    to_node: int | None = None,
    goal_kind: str = "door",
    lock_color: str | None = None,
    item_plm_slot: int | None = None,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Ice Beam Gate Room (``0xA815``) 2-gate LEFT Mockball (``n4->n2`` & ``n4->n3``) with Morph only."""
    _ = (from_node, to_node)
    env = getattr(session, "env", None)
    if env is None or not hasattr(env, "em") or _deadline_exceeded(deadline):
        return False, 0, "no_env"
    st0 = _sync(session)
    if int(st0.room_id) != ROOM_ICE_BEAM_GATE or not (int(st0.equipped_items) & ram.MORPH_BALL_MASK):
        return False, 0, "precondition_unmet"
    if int(st0.samus_x) < 1500 or int(target_px[0]) >= int(st0.samus_x) - 200:
        return False, 0, "not_east_to_west"

    f0 = int(getattr(session, "frame", 0))
    snap0 = env.em.get_state()
    item_base = _capture_item_base(session, ROOM_ICE_BEAM_GATE, item_plm_slot) if goal_kind == "item" else None

    # Gate #1 mockball (x~1520 -> x<=1360)
    ok1, _, det1 = execute_mockball(
        session,
        "LEFT",
        target_x=1360,
        max_drop_y=668,
        min_momentum_x=2,
        run_frames_candidates=(28, 32, 36, 40, 44, 48, 24),
        roll_budget=130,
        deadline=deadline,
        jobs=jobs,
    )
    if not ok1:
        _restore(session, snap0, f0)
        return False, 0, f"ice_beam_gate1_{det1}"

    _stand_up_clean(session, max_frames=20)

    # Gate #2 mockball (x~1010 -> x<=960)
    ok2, _, det2 = execute_mockball(
        session,
        "LEFT",
        target_x=960,
        max_drop_y=668,
        min_momentum_x=2,
        run_frames_candidates=(28, 32, 36, 40, 44, 48, 24),
        roll_budget=140,
        deadline=deadline,
        jobs=jobs,
    )
    if not ok2:
        _restore(session, snap0, f0)
        return False, 0, f"ice_beam_gate2_{det2}"

    _stand_up_clean(session, max_frames=20)

    # Direct sprint + beam shot if exiting through blue door n2 (776, 648)
    if goal_kind == "door" and int(target_px[0]) >= 700 and int(target_px[1]) <= 690:
        if not lock_color or lock_color.strip().lower() in ("blue", "open", "beam", ""):
            for tick in range(180):
                if int(session.state.room_id) != ROOM_ICE_BEAM_GATE or int(session.state.door_transition) != 0:
                    break
                if int(session.state.health) <= 0 or _deadline_exceeded(deadline):
                    break
                if tick % 8 < 2:
                    _step(session, "LEFT", "B", "X", reason="ibg_exit_n2")
                else:
                    _step(session, "LEFT", "B", reason="ibg_exit_n2")
            if int(session.state.room_id) != ROOM_ICE_BEAM_GATE or int(session.state.door_transition) != 0:
                ok_d, _ = skills._wait_door_transition(session, ROOM_ICE_BEAM_GATE, deadline=deadline)
                if ok_d:
                    return True, int(getattr(session, "frame", f0)) - f0, f"ice_beam_gate_mockball({det1};{det2})"

    if _finish_to_goal(
        session, target_px, start_room_id=ROOM_ICE_BEAM_GATE, goal_kind=goal_kind,
        lock_color=lock_color, item_plm_slot=item_plm_slot, item_base=item_base,
        max_frames=400, deadline=deadline,
    ):
        return True, int(getattr(session, "frame", f0)) - f0, f"ice_beam_gate_mockball({det1};{det2})"
    _restore(session, snap0, f0)
    return False, 0, "ice_beam_gate_finish_failed"


def solve_generic_mockball(
    session: Any,
    target_px: tuple[int, int],
    *,
    room_id: int,
    goal_kind: str = "door",
    lock_color: str | None = None,
    item_plm_slot: int | None = None,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """General shutter/crumble bridge mockball transfer across ``canMockball`` rooms."""
    env = getattr(session, "env", None)
    if env is None or not hasattr(env, "em") or _deadline_exceeded(deadline):
        return False, 0, "no_env"
    st0 = _sync(session)
    if not (int(st0.equipped_items) & ram.MORPH_BALL_MASK):
        return False, 0, "no_morph"
    try:
        cd = ram.read_room_clipdata(env)
    except Exception:
        return False, 0, "no_clipdata"

    dx = int(target_px[0]) - int(st0.samus_x)
    if abs(dx) < 80:
        return False, 0, "too_close_for_mockball"
    direction = "RIGHT" if dx > 0 else "LEFT"
    rightward = direction == "RIGHT"

    # Check if there is a crumble bridge or narrow corridor between Samus and target_px.
    sy_t = max(0, min(cd.height - 1, int(st0.samus_y) // 16))
    x0_t = max(0, min(cd.width - 1, min(int(st0.samus_x), int(target_px[0])) // 16))
    x1_t = max(0, min(cd.width - 1, max(int(st0.samus_x), int(target_px[0])) // 16))
    y_lo, y_hi = max(0, sy_t - 2), min(cd.height - 1, sy_t + 3)
    band_clip = cd.clip[y_lo : y_hi + 1, x0_t : x1_t + 1]
    band_bts = cd.bts[y_lo : y_hi + 1, x0_t : x1_t + 1]
    has_crumble = bool(np.any((band_clip == 0xB) & (band_bts < 0x0E)))
    if not has_crumble and room_id not in _MOCKBALL_ROOMS:
        return False, 0, "no_crumble_or_mockball_room"

    f0 = int(getattr(session, "frame", 0))
    snap0 = env.em.get_state()
    item_base = _capture_item_base(session, room_id, item_plm_slot) if goal_kind == "item" else None

    goal_x = (
        min(int(target_px[0]) - 24, int(st0.samus_x) + 320)
        if rightward
        else max(int(target_px[0]) + 24, int(st0.samus_x) - 320)
    )
    ok_mb, _, mb_detail = execute_mockball(
        session,
        direction,
        target_x=goal_x,
        max_drop_y=int(st0.samus_y) + 28,
        min_momentum_x=2,
        deadline=deadline,
        jobs=jobs,
    )
    if not ok_mb:
        _restore(session, snap0, f0)
        return False, 0, f"generic_{mb_detail}"

    _stand_up_clean(session, max_frames=20)
    ok_fin = _finish_to_goal(
        session,
        target_px,
        start_room_id=room_id,
        goal_kind=goal_kind,
        lock_color=lock_color,
        item_plm_slot=item_plm_slot,
        item_base=item_base,
        max_frames=360,
        deadline=deadline,
    )
    if ok_fin:
        return True, int(getattr(session, "frame", f0)) - f0, f"generic_mockball({mb_detail})"
    _restore(session, snap0, f0)
    return False, 0, "generic_mockball_finish_failed"


# ---------------------------------------------------------------------------
# Section 2: Short-Charge (20/24-tile), Multi-Dir / Mid-Air / Water Shinesparks
# ---------------------------------------------------------------------------


def _build_magic_window_plan(
    direction: str,
    *,
    dash_half_width: int = 1,
    store_on_last: bool = False,
) -> list[tuple[str, ...]]:
    """NTSC magic-frame short-charge plan with configurable dash pulse half-width."""
    dir_btn = "LEFT" if direction.upper() == "LEFT" else "RIGHT"
    last = NTSC_MAGIC_DASH_FRAMES[-1]
    dash_frames: set[int] = set()
    for mf in NTSC_MAGIC_DASH_FRAMES:
        for d in range(-dash_half_width, dash_half_width + 1):
            idx = mf + d
            if 0 <= idx <= last:
                dash_frames.add(idx)
    plan: list[tuple[str, ...]] = []
    for f in range(last + 1):
        btns = [dir_btn]
        if f in dash_frames:
            btns.append("B")
        if store_on_last and f == last:
            btns.append("DOWN")
        plan.append(tuple(btns))
    return plan


def _measure_flat_runway_px(env: Any, start_x: int, start_y: int, direction: str) -> int:
    """Estimate clear floor/slope runway distance in ``direction`` (read-only clipdata)."""
    try:
        cd = ram.read_room_clipdata(env)
    except Exception:
        return 400
    step_dx = 1 if direction.upper() == "RIGHT" else -1
    bx = max(0, min(cd.width - 1, start_x // 16))
    foot_by = max(1, min(cd.height - 1, (start_y + 22) // 16))
    tiles = 0
    for _ in range(1, 64):
        nx = bx + step_dx
        if nx <= 0 or nx >= cd.width - 1:
            break
        # Check body clearance (2 tiles above floor; ignore speed blocks 0xB:0x0E/0x0F).
        blocked = False
        for dy in (1, 2):
            by = foot_by - dy
            if 0 <= by < cd.height:
                c = int(cd.clip[by, nx])
                b = int(cd.bts[by, nx])
                if c in (0x8, 0xA, 0xC, 0xF) or (c == 0xB and b not in (0x0E, 0x0F, 0x84)):
                    blocked = True
                    break
        if blocked:
            break
        # Allow flat floor or ±1-tile slope continuation.
        floor_ok = False
        for d_floor in (0, -1, 1):
            fy = foot_by + d_floor
            if 0 <= fy < cd.height and int(cd.clip[fy, nx]) in (0x1, 0x8, 0xB, 0xC, 0xF):
                foot_by = fy
                floor_ok = True
                break
        if not floor_ok:
            break
        bx = nx
        tiles += 1
    return tiles * 16


def build_short_charge(
    session: Any,
    direction: str,
    *,
    max_runway_px: int | None = None,
    store_on_charge: bool = False,
    allow_stutter: bool = True,
    allow_full: bool = True,
    water: bool = False,
    heated: bool = False,
    back_up_if_needed: bool = True,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Achieve Speed Booster blue speed (``speed_echoes >= 4``) on >=20-tile (or >=24-tile heated) runways.

    Searches standing-animation turn & plant lengths from the live snapshot via
    fast rollout restore (per ``AGENTS.md`` NTSC short-charge phase rule), trying
    stutter short-charge (~11 tiles), magic-frame short-charge (~14-17 tiles),
    and full dash (~25 tiles). ZERO RAM writes.
    """
    _ = (jobs, water)
    env = getattr(session, "env", None)
    if env is None or not hasattr(env, "em") or _deadline_exceeded(deadline):
        return False, 0, "no_env_or_deadline"
    st0 = _sync(session)
    if not (int(st0.equipped_items) & ram.SPEED_BOOSTER_MASK):
        return False, 0, "no_speed_booster"

    dir_btn = "LEFT" if direction.upper() == "LEFT" else "RIGHT"
    opp_btn = "RIGHT" if dir_btn == "LEFT" else "LEFT"
    rightward = dir_btn == "RIGHT"
    start_room = int(st0.room_id)
    f0 = int(getattr(session, "frame", 0))
    base_snap = env.em.get_state()

    # Already charged or stored?
    w0 = read_spark_wram(env)
    if store_on_charge and w0["spark_timer"] > 0:
        return True, 0, "already_stored"
    if not store_on_charge and w0["speed_echoes"] >= ECHOES_FULL and int(st0.vertical_direction) == 0:
        return True, 0, "already_boosting"

    if _is_morphed(st0) or int(st0.pose) in CROUCH_POSES:
        _stand_up_clean(session, max_frames=20)
        st0 = _sync(session)

    # Brake cleanly to standing rest before short-charge phase search (coasting pose 9/11
    # shifts NTSC magic frames and makes short_charge_plan miss).
    if (
        int(st0.velocity_x) != 0
        or int(st0.momentum_x) != 0
        or int(st0.pose) not in _STANDING_POSES
    ):
        for _ in range(22):
            st_b = session.state
            if (
                int(st_b.vertical_direction) == 0
                and int(st_b.velocity_x) == 0
                and int(st_b.momentum_x) == 0
                and int(st_b.pose) in _STANDING_POSES
            ):
                break
            _step(session, reason="sc_brake_rest")
        st0 = _sync(session)

    # Optionally back up along the runway if ahead distance is tight (<320 px).
    avail_ahead = _measure_flat_runway_px(env, int(st0.samus_x), int(st0.samus_y), dir_btn)
    if back_up_if_needed and avail_ahead < (384 if heated else 320):
        avail_back = _measure_flat_runway_px(env, int(st0.samus_x), int(st0.samus_y), opp_btn)
        want_back = min(avail_back - 16, (384 if heated else 320) - avail_ahead + 32)
        if want_back >= 16:
            bx0 = int(session.state.samus_x)
            _step_for(
                session,
                95,
                opp_btn,
                "B",
                stop=lambda: abs(int(session.state.samus_x) - bx0) >= want_back
                or int(session.state.room_id) != start_room
                or int(session.state.vertical_direction) != 0
                or _deadline_exceeded(deadline),
                reason="sc_backup",
            )
            _step_for(session, 6, reason="sc_backup_settle")
            st0 = _sync(session)
            if int(st0.room_id) != start_room or int(st0.health) <= 0:
                _restore(session, base_snap, f0)
                return False, 0, "backup_left_room"
            avail_ahead = _measure_flat_runway_px(env, int(st0.samus_x), int(st0.samus_y), dir_btn)

    eff_max_px = max_runway_px if max_runway_px is not None else max(384 if heated else 320, avail_ahead + 32)
    snap = env.em.get_state()
    frame_snap = int(getattr(session, "frame", f0))
    start_x = int(st0.samus_x)
    start_hp = int(st0.health)

    # Build candidate button sequences (shortest distance first).
    plans: list[tuple[str, list[tuple[str, ...]]]] = []
    if allow_stutter:
        plans.append((
            "stutter",
            short_charge_plan("NTSC", stutter=True, store_on_last=store_on_charge, direction=dir_btn),
        ))
    plans.append((
        "short_1f",
        short_charge_plan("NTSC", stutter=False, store_on_last=store_on_charge, direction=dir_btn),
    ))
    plans.append((
        "short_3f",
        _build_magic_window_plan(dir_btn, dash_half_width=1, store_on_last=store_on_charge),
    ))
    if allow_full:
        plans.append(("delayed_b", [(dir_btn,)] * 24 + [(dir_btn, "B")] * 66))
        plans.append(("full", [(dir_btn, "B")] * 105))

    a_idle = idle_action()
    a_opp = buttons(opp_btn)
    a_down = buttons("DOWN")
    a_dash = buttons(dir_btn, "B")

    def _run_candidate(
        plan_name: str,
        plan_acts: list[np.ndarray],
        turn_f: int,
        plant_f: int,
    ) -> tuple[int, int, int] | None:
        """Returns ``(dist_px, elapsed_frames, extra_dash_frames)`` on success."""
        env.em.set_state(snap)
        for _ in range(turn_f):
            env.step(a_opp)
        for _ in range(plant_f):
            env.step(a_idle)
        for i, act in enumerate(plan_acts):
            env.step(act)
            if i >= 60 or plan_name == "full":
                w = read_spark_wram(env)
                st = ram.parse_env_state(env, mode="nav")
                if int(st.room_id) != start_room or int(st.health) <= 0:
                    return None
                if int(st.pose) in KNOCKBACK_POSES:
                    return None
                dx = (int(st.samus_x) - start_x) if rightward else (start_x - int(st.samus_x))
                if dx > eff_max_px:
                    return None
                if store_on_charge and w["spark_timer"] > 0:
                    return max(0, dx), turn_f + plant_f + i + 1, 0
                if w["speed_echoes"] >= ECHOES_FULL and int(st.vertical_direction) == 0:
                    if not store_on_charge:
                        return max(0, dx), turn_f + plant_f + i + 1, 0
                    # Attempt immediate crouch-store (up to 4 frames of DOWN).
                    for s_i in range(1, 5):
                        env.step(a_down)
                        if read_spark_wram(env)["spark_timer"] > 0:
                            st2 = ram.parse_env_state(env, mode="nav")
                            dx2 = (int(st2.samus_x) - start_x) if rightward else (start_x - int(st2.samus_x))
                            return max(0, dx2), turn_f + plant_f + i + 1 + s_i, -s_i
        # If close (echoes == 3), allow up to 18 trailing dash frames to trigger 4th tick!
        if read_spark_wram(env)["speed_echoes"] >= 3:
            for ex in range(1, 19):
                env.step(a_dash)
                w = read_spark_wram(env)
                st = ram.parse_env_state(env, mode="nav")
                if int(st.room_id) != start_room or int(st.health) <= 0 or int(st.pose) in KNOCKBACK_POSES:
                    return None
                dx = (int(st.samus_x) - start_x) if rightward else (start_x - int(st.samus_x))
                if dx > eff_max_px:
                    return None
                if w["speed_echoes"] >= ECHOES_FULL and int(st.vertical_direction) == 0:
                    if not store_on_charge:
                        return max(0, dx), turn_f + plant_f + len(plan_acts) + ex, ex
                    for s_i in range(1, 5):
                        env.step(a_down)
                        if read_spark_wram(env)["spark_timer"] > 0:
                            return max(0, dx), turn_f + plant_f + len(plan_acts) + ex + s_i, ex
        return None

    best: tuple[int, int, str, list[tuple[str, ...]], int, int, int] | None = None
    turn_opts = (0, 1, 2, 3)
    plant_opts = (0, 1, 2, 3, 4, 5, 6)

    for plan_name, plan_tuples in plans:
        if _deadline_exceeded(deadline):
            break
        plan_acts = [buttons(*ks) if ks else a_idle for ks in plan_tuples]
        # Full dash doesn't need turn/plant phase sweep beyond (0, 0) and (2, 0).
        t_list = (0, 2) if plan_name == "full" else turn_opts
        p_list = (0,) if plan_name == "full" else plant_opts
        for turn_f in t_list:
            for plant_f in p_list:
                res = _run_candidate(plan_name, plan_acts, turn_f, plant_f)
                if res is not None:
                    dist_px, elapsed, extra = res
                    # Check heated damage wasn't catastrophic
                    st_chk = ram.parse_env_state(env, mode="nav")
                    if int(st_chk.health) <= max(1, start_hp - 80):
                        continue
                    key = (dist_px, elapsed)
                    if best is None or key < (best[0], best[1]):
                        best = (dist_px, elapsed, plan_name, plan_tuples, turn_f, plant_f, extra)
                    # Stop searching this plan as soon as we have a clean short-runway hit.
                    if plan_name in ("stutter", "short_1f", "short_3f") and dist_px <= eff_max_px:
                        break
            if best is not None and best[2] == plan_name and best[0] <= eff_max_px:
                break
        if best is not None and best[0] <= min(eff_max_px, 320):
            break

    if best is None:
        _restore(session, base_snap, f0)
        return False, 0, "short_charge_no_hit"

    dist_px, _, plan_name, plan_tuples, turn_f, plant_f, extra = best
    _restore(session, snap, frame_snap)
    _step_for(session, turn_f, opp_btn, reason="sc_turn")
    _step_for(session, plant_f, reason="sc_plant")
    for ks in plan_tuples:
        _step(session, *ks, reason=f"sc_{plan_name}")
        w = read_spark_wram(env)
        if store_on_charge and w["spark_timer"] > 0:
            return True, int(getattr(session, "frame", f0)) - f0, f"{plan_name}:dx={dist_px}"
        if not store_on_charge and w["speed_echoes"] >= ECHOES_FULL and int(session.state.vertical_direction) == 0:
            return True, int(getattr(session, "frame", f0)) - f0, f"{plan_name}:dx={dist_px}"

    if extra > 0:
        for _ in range(extra):
            _step(session, dir_btn, "B", reason="sc_tail")
            w = read_spark_wram(env)
            if w["speed_echoes"] >= ECHOES_FULL and int(session.state.vertical_direction) == 0:
                break

    if store_on_charge and read_spark_wram(env)["spark_timer"] == 0:
        crouch_store(session, max_frames=6, label="sc_store")

    w_end = read_spark_wram(env)
    ok_end = (w_end["spark_timer"] > 0) if store_on_charge else (w_end["speed_echoes"] >= ECHOES_FULL)
    if ok_end:
        return True, int(getattr(session, "frame", f0)) - f0, f"{plan_name}:dx={dist_px}"
    _restore(session, base_snap, f0)
    return False, 0, "short_charge_commit_miss"


def store_and_fire_shinespark(
    session: Any,
    direction: str,
    *,
    midair: bool = False,
    hop_dir: str | None = None,
    hop_frames_candidates: Sequence[int] = (6, 10, 14, 18, 22),
    micro_run_candidates: Sequence[int] = (0, 2, 4),
    unspin_buttons: Sequence[str] = ("L", "UP"),
    travel_budget: int = 160,
    min_health: int = 35,
    target_px: tuple[int, int] | None = None,
    stop_pred: Callable[[ram.SuperMetroidState], bool] | None = None,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Store (if boosting) and fire a Shinespark in any of 5 directions, grounded or mid-air.

    Supported ``direction`` values: ``"UP"``, ``"LEFT"``, ``"RIGHT"``, ``"UP_LEFT"``,
    ``"UP_RIGHT"``. Supports ``midair=True`` via spin-jump -> ``L``/``UP`` unspin -> ``A``
    arm -> directional flight, searching hop timing from live snapshot. ZERO RAM writes.
    """
    _ = jobs
    env = getattr(session, "env", None)
    norm_dir = direction.strip().upper().replace("-", "_")
    if env is None or not hasattr(env, "em") or norm_dir not in SHINESPARK_DIRECTION_AIM:
        return False, 0, f"invalid_env_or_dir:{direction}"
    if _deadline_exceeded(deadline):
        return False, 0, "deadline"

    st0 = _sync(session)
    if int(st0.health) < min_health:
        return False, 0, "low_health"

    start_room = int(st0.room_id)
    f0 = int(getattr(session, "frame", 0))
    base_snap = env.em.get_state()
    aim_btns = SHINESPARK_DIRECTION_AIM[norm_dir]

    # Step 1: Store spark if currently speed-boosting without $0A68 armed.
    w = read_spark_wram(env)
    if w["spark_timer"] == 0:
        if w["speed_echoes"] >= ECHOES_FULL:
            res_st = crouch_store(session, max_frames=8, label="hs_store")
            if not res_st.get("ok"):
                _restore(session, base_snap, f0)
                return False, 0, "crouch_store_failed"
        else:
            return False, 0, "no_spark_or_boost"

    snap = env.em.get_state()
    frame_snap = int(getattr(session, "frame", f0))
    sx0, sy0 = int(session.state.samus_x), int(session.state.samus_y)

    def _progress_score(st: ram.SuperMetroidState) -> float:
        if stop_pred is not None and stop_pred(st):
            return 1e6
        if target_px is not None:
            return -math.hypot(int(st.samus_x) - target_px[0], int(st.samus_y) - target_px[1])
        dx = int(st.samus_x) - sx0
        dy = sy0 - int(st.samus_y)
        if norm_dir == "UP":
            return float(dy)
        if norm_dir == "RIGHT":
            return float(dx)
        if norm_dir == "LEFT":
            return float(-dx)
        if norm_dir == "UP_RIGHT":
            return float(dx + dy)
        return float(-dx + dy)

    if not midair:
        # Grounded shinespark: test clean stop+activate variants (0..4 neutral/stand frames).
        a_idle = idle_action()
        a_up = buttons("UP")
        a_a = buttons("A")
        a_aim_a = buttons(*aim_btns, "A")
        a_face = buttons("LEFT") if "LEFT" in aim_btns else (buttons("RIGHT") if "RIGHT" in aim_btns else a_idle)

        best_g: tuple[float, int, str, int] | None = None
        variants: tuple[tuple[str, int, int, bool], ...] = (
            ("direct_stop", 4, 0, False),
            ("stand_face", 0, 4, True),
            ("stand_nofac", 0, 4, False),
            ("immediate", 1, 0, False),
        )
        for vname, idle_n, up_n, do_face in variants:
            if _deadline_exceeded(deadline):
                break
            env.em.set_state(snap)
            for _ in range(idle_n):
                env.step(a_idle)
            for _ in range(up_n):
                env.step(a_up)
            if do_face:
                for _ in range(3):
                    env.step(a_face)
                for _ in range(3):
                    env.step(a_idle)
            env.step(a_a)
            spark_seen = False
            best_v_score = -1e9
            best_v_t = 0
            for t in range(1, travel_budget + 1):
                env.step(a_aim_a)
                st = ram.parse_env_state(env, mode="nav")
                if int(st.pose) in _SPARK_ACTIVE_POSES:
                    spark_seen = True
                if int(st.room_id) != start_room:
                    if stop_pred is None or stop_pred(st):
                        best_v_score = 1e6
                        best_v_t = t
                    break
                if int(st.health) <= 0:
                    break
                sc = _progress_score(st)
                if spark_seen and sc > best_v_score:
                    best_v_score = sc
                    best_v_t = t
                if stop_pred is not None and stop_pred(st):
                    best_v_score = 1e6
                    best_v_t = t
                    break
                if spark_seen and t > 20 and int(st.pose) not in _SPARK_ACTIVE_POSES:
                    break
            if spark_seen and (best_g is None or best_v_score > best_g[0]):
                best_g = (best_v_score, best_v_t, vname, idle_n if idle_n else up_n)
                if best_v_score >= 1e5:
                    break

        if best_g is None:
            _restore(session, base_snap, f0)
            return False, 0, f"grounded_spark_failed:{norm_dir}"

        _, best_t, vname, _ = best_g
        spec = next(v for v in variants if v[0] == vname)
        _, idle_n, up_n, do_face = spec
        _restore(session, snap, frame_snap)
        _step_for(session, idle_n, reason="spark_brake")
        _step_for(session, up_n, "UP", reason="spark_stand")
        if do_face:
            face_btn = "LEFT" if "LEFT" in aim_btns else ("RIGHT" if "RIGHT" in aim_btns else "")
            if face_btn:
                _step_for(session, 3, face_btn, reason="spark_face")
                _step_for(session, 3, reason="spark_face_brake")
        _step(session, "A", reason="spark_arm")
        spark_seen = False
        for t in range(1, max(best_t, travel_budget) + 1):
            st = _step(session, *aim_btns, "A", reason=f"spark_{norm_dir.lower()}")
            if int(st.pose) in _SPARK_ACTIVE_POSES:
                spark_seen = True
            if int(st.room_id) != start_room or int(st.health) <= 0:
                break
            if stop_pred is not None and stop_pred(st):
                break
            if spark_seen and t > 20 and int(st.pose) not in _SPARK_ACTIVE_POSES:
                break
        if spark_seen:
            return True, int(getattr(session, "frame", f0)) - f0, f"spark_grounded:{norm_dir}:{vname}"
        _restore(session, base_snap, f0)
        return False, 0, f"grounded_spark_commit_miss:{norm_dir}"

    # Mid-air shinespark (canMidairShinespark / canHorizontalMidairShinespark):
    # Stand -> micro-run -> spin-jump -> unspin (L or UP) -> A -> directional flight.
    hdir = hop_dir.upper() if hop_dir else ("LEFT" if "LEFT" in aim_btns else "RIGHT")
    a_idle = idle_action()
    a_mrun = buttons(hdir, "B")
    a_hop = buttons(hdir, "B", "A")
    a_a = buttons("A")
    a_aim_a = buttons(*aim_btns, "A")

    best_m: tuple[float, int, int, str, int] | None = None
    for mr in micro_run_candidates:
        for hf in hop_frames_candidates:
            if _deadline_exceeded(deadline):
                break
            for ub in unspin_buttons:
                a_unspin = buttons(ub)
                env.em.set_state(snap)
                for _ in range(4):
                    env.step(a_idle)
                for _ in range(int(mr)):
                    env.step(a_mrun)
                for _ in range(int(hf)):
                    env.step(a_hop)
                env.step(a_unspin)
                env.step(a_a)
                spark_seen = False
                best_sc = -1e9
                best_t = 0
                for t in range(1, travel_budget + 1):
                    env.step(a_aim_a)
                    st = ram.parse_env_state(env, mode="nav")
                    if int(st.pose) in _SPARK_ACTIVE_POSES:
                        spark_seen = True
                    if int(st.room_id) != start_room:
                        if stop_pred is None or stop_pred(st):
                            best_sc = 1e6
                            best_t = t
                        break
                    if int(st.health) <= 0:
                        break
                    sc = _progress_score(st)
                    if spark_seen and sc > best_sc:
                        best_sc = sc
                        best_t = t
                    if stop_pred is not None and stop_pred(st):
                        best_sc = 1e6
                        best_t = t
                        break
                    if spark_seen and t > 20 and int(st.pose) not in _SPARK_ACTIVE_POSES:
                        break
                if spark_seen and (best_m is None or best_sc > best_m[0]):
                    best_m = (best_sc, int(mr), int(hf), ub, best_t)
                    if best_sc >= 1e5:
                        break
            if best_m is not None and best_m[0] >= 1e5:
                break
        if best_m is not None and best_m[0] >= 1e5:
            break

    if best_m is None:
        _restore(session, base_snap, f0)
        return False, 0, f"midair_spark_failed:{norm_dir}"

    _, mr_w, hf_w, ub_w, best_t = best_m
    _restore(session, snap, frame_snap)
    _step_for(session, 4, reason="mspark_stand")
    _step_for(session, mr_w, hdir, "B", reason="mspark_mrun")
    _step_for(session, hf_w, hdir, "B", "A", reason="mspark_hop")
    _step(session, ub_w, reason="mspark_unspin")
    _step(session, "A", reason="mspark_arm")
    spark_seen = False
    for t in range(1, max(best_t, travel_budget) + 1):
        st = _step(session, *aim_btns, "A", reason=f"mspark_{norm_dir.lower()}")
        if int(st.pose) in _SPARK_ACTIVE_POSES:
            spark_seen = True
        if int(st.room_id) != start_room or int(st.health) <= 0:
            break
        if stop_pred is not None and stop_pred(st):
            break
        if spark_seen and t > 20 and int(st.pose) not in _SPARK_ACTIVE_POSES:
            break
    if spark_seen:
        return True, int(getattr(session, "frame", f0)) - f0, f"spark_midair:{norm_dir}:mr={mr_w},hf={hf_w},u={ub_w}"
    _restore(session, base_snap, f0)
    return False, 0, f"midair_spark_commit_miss:{norm_dir}"


def water_shinecharge(
    session: Any,
    direction: str,
    *,
    store_on_charge: bool = True,
    max_runway_px: int | None = None,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Build Speed Booster charge running from air into water or underwater with Gravity (``canWaterShineCharge``)."""
    env = getattr(session, "env", None)
    if env is None or not hasattr(env, "em") or _deadline_exceeded(deadline):
        return False, 0, "no_env"
    st0 = _sync(session)
    if not (int(st0.equipped_items) & ram.SPEED_BOOSTER_MASK):
        return False, 0, "no_speed_booster"

    # With Gravity Suit, underwater dash physics match air physics -> build_short_charge directly.
    if int(st0.equipped_items) & ram.GRAVITY_MASK:
        return build_short_charge(
            session,
            direction,
            max_runway_px=max_runway_px,
            store_on_charge=store_on_charge,
            water=True,
            deadline=deadline,
            jobs=jobs,
        )

    # Suitless air->water entry shinecharge (canWaterShineCharge): hold direction+B continuously
    # from air/door entry into water so boost counter reaches 4 on water-entry frames.
    dir_btn = "LEFT" if direction.upper() == "LEFT" else "RIGHT"
    start_room = int(st0.room_id)
    f0 = int(getattr(session, "frame", 0))
    snap = env.em.get_state()

    # Try short-charge first (works when starting dry above water_y and hitting magic frames).
    ok_sc, used_sc, det_sc = build_short_charge(
        session,
        dir_btn,
        max_runway_px=max_runway_px,
        store_on_charge=store_on_charge,
        allow_stutter=True,
        allow_full=True,
        water=True,
        back_up_if_needed=False,
        deadline=deadline,
        jobs=jobs,
    )
    if ok_sc:
        return True, used_sc, f"water_sc:{det_sc}"

    # Fallback: continuous dash while monitoring echoes (for running straight into shallow water).
    _restore(session, snap, f0)
    for _ in range(130):
        if _deadline_exceeded(deadline):
            break
        st = _step(session, dir_btn, "B", reason="water_shinecharge")
        if int(st.room_id) != start_room or int(st.health) <= 0:
            break
        w = read_spark_wram(env)
        if w["speed_echoes"] >= ECHOES_FULL and int(st.vertical_direction) == 0:
            if store_on_charge:
                crouch_store(session, max_frames=6, label="water_sc_store")
                if read_spark_wram(env)["spark_timer"] > 0:
                    return True, int(getattr(session, "frame", f0)) - f0, "water_shinecharge_stored"
            else:
                return True, int(getattr(session, "frame", f0)) - f0, "water_shinecharge_boost"
    _restore(session, snap, f0)
    return False, 0, "water_shinecharge_failed"


def execute_speedy_jump(
    session: Any,
    direction: str,
    *,
    target_px: tuple[int, int] | None = None,
    runway_px: int | None = None,
    buffered_turnaround: bool = False,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Run-up dash / blue-speed jump (``canSpeedyJump`` & ``canBufferedMomentumConservingTurnaround``)."""
    env = getattr(session, "env", None)
    if env is None or not hasattr(env, "em") or _deadline_exceeded(deadline):
        return False, 0, "no_env"
    st0 = _sync(session)
    dir_btn = "LEFT" if direction.upper() == "LEFT" else "RIGHT"
    opp_btn = "RIGHT" if dir_btn == "LEFT" else "LEFT"
    rightward = dir_btn == "RIGHT"
    start_room = int(st0.room_id)
    f0 = int(getattr(session, "frame", 0))
    snap0 = env.em.get_state()

    if int(st0.equipped_items) & ram.SPEED_BOOSTER_MASK:
        build_short_charge(
            session,
            dir_btn,
            max_runway_px=runway_px,
            store_on_charge=False,
            allow_stutter=True,
            allow_full=True,
            deadline=deadline,
            jobs=jobs,
        )
    else:
        _step_for(
            session,
            45,
            dir_btn,
            "B",
            stop=lambda: int(session.state.room_id) != start_room or _deadline_exceeded(deadline),
            reason="speedy_dash",
        )

    # Launch high-momentum jump (with optional buffered turnaround on climb/door entry).
    _step_for(
        session,
        36,
        dir_btn,
        "B",
        "A",
        stop=lambda: int(session.state.room_id) != start_room
        or (target_px is not None and math.hypot(int(session.state.samus_x) - target_px[0], int(session.state.samus_y) - target_px[1]) <= 24.0),
        reason="speedy_jump",
    )
    if buffered_turnaround and int(session.state.room_id) == start_room:
        _step_for(session, 4, opp_btn, "DOWN", "A", reason="buffered_turnaround")
        _step_for(session, 24, dir_btn, "A", reason="buffered_turnaround_carry")

    st_end = _sync(session)
    gained = (int(st_end.samus_x) - int(st0.samus_x)) if rightward else (int(st0.samus_x) - int(st_end.samus_x))
    if int(st_end.room_id) != start_room or gained >= 64 or (
        target_px is not None and math.hypot(int(st_end.samus_x) - target_px[0], int(st_end.samus_y) - target_px[1]) <= 40.0
    ):
        return True, int(getattr(session, "frame", f0)) - f0, f"speedy_jump:dx={gained}"
    _restore(session, snap0, f0)
    return False, 0, "speedy_jump_failed"


def solve_crocomire_speedway_reverse_spark(
    session: Any,
    target_px: tuple[int, int],
    *,
    from_node: int | None = None,
    to_node: int | None = None,
    goal_kind: str = "door",
    lock_color: str | None = None,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Crocomire Speedway (``0xA923``) Reverse Spark (``n3/n4/n5 -> n2``).

    Handles arriving shinecharged (``$0A68 > 0``) or speed-boosting:
    1. From ``n3`` (bottom shaft), spin-jumps onto the ``y=651`` floor preserving stored spark.
    2. Fires horizontal LEFT shinespark through the right speed blocks (``x=3104..2688``)
       and across the crumble bridge (``x=2512..2272``).
    3. If still east of the second speed-block cluster (``x > 1840``), stages onto the flat
       floor and runs a heated short-charge LEFT through ``x=2096..1824``.
    4. Runs/climbs up the speedway slope to ``n2`` ``(8, 136)``.
    """
    _ = to_node
    env = getattr(session, "env", None)
    if env is None or not hasattr(env, "em") or _deadline_exceeded(deadline):
        return False, 0, "no_env"
    st0 = _sync(session)
    if int(st0.room_id) != ROOM_CROCOMIRE_SPEEDWAY or int(target_px[0]) > 400:
        return False, 0, "not_croc_reverse"

    f0 = int(getattr(session, "frame", 0))
    snap0 = env.em.get_state()
    w0 = read_spark_wram(env)
    if w0["spark_timer"] == 0 and w0["speed_echoes"] < ECHOES_FULL:
        return False, 0, "no_stored_spark_for_reverse"

    # 1. From n3 (bottom door y~699) or low floor, spin-jump up onto y=651 floor preserving spark!
    # 1. From n3 (bottom chute y~699, directly under hanging PP blocks at cols 199..200),
    #    run RIGHT past x=3234 (keeping pose=9 so A spin-jumps and preserves $0A68!) and
    #    hop cleanly onto the n4 ledge (x>=3282, y=651)!
    if int(session.state.samus_y) > 662 or from_node == 3:
        _step_for(
            session,
            34,
            "RIGHT",
            "B",
            stop=lambda: int(session.state.samus_x) >= 3234 or _deadline_exceeded(deadline),
            reason="croc_n3_clear_pp",
        )
        _step_for(
            session,
            38,
            "RIGHT",
            "B",
            "A",
            stop=lambda: int(session.state.samus_y) <= 638 and int(session.state.samus_x) >= 3282,
            reason="croc_n3_hop_to_n4",
        )
        _step_for(
            session,
            32,
            "RIGHT",
            stop=lambda: int(session.state.samus_y) <= 654 and int(session.state.vertical_direction) == 0,
            reason="croc_n3_land_n4",
        )
        if int(session.state.samus_y) > 660:
            # One retry if enemy/timing delayed landing on n4 ledge.
            _step_for(session, 28, "RIGHT", "B", "A", stop=lambda: int(session.state.samus_y) <= 638, reason="croc_n3_retry_hop")
            _step_for(session, 24, "RIGHT", stop=lambda: int(session.state.samus_y) <= 654 and int(session.state.vertical_direction) == 0, reason="croc_n3_retry_land")

    # 2. Fire horizontal LEFT shinespark through cluster 1 speed blocks (x=3104..2688) & bridge!
    ok_sp, _, sp_det = store_and_fire_shinespark(
        session,
        "LEFT",
        midair=False,
        travel_budget=140,
        min_health=35,
        stop_pred=lambda s: int(s.samus_x) <= 2120 and int(s.pose) not in _SPARK_ACTIVE_POSES,
        deadline=deadline,
        jobs=jobs,
    )
    st_mid = _sync(session)
    if not ok_sp or int(st_mid.samus_x) > 2680 or int(st_mid.health) <= 0:
        _restore(session, snap0, f0)
        return False, 0, f"croc_reverse_spark_failed:{sp_det}:x={st_mid.samus_x}"

    # 3. Clear cluster 2 speed blocks (x=2096..1824) if spark stopped east of x=1840!
    #    Verified intact-bridge sequence: wait for crumble bridge (row 41, cols 142..156) to
    #    respawn -> sprint RIGHT+B across intact bridge onto solid floor x>=2600 -> wait for
    #    bridge respawn -> sprint full-speed LEFT+B straight through Cluster 2 (x<=1740)!
    def _bridge_intact() -> bool:
        try:
            cd_b = ram.read_room_clipdata(env)
            return int(np.sum(cd_b.clip[41, 142:157] == 0xB)) >= 14
        except Exception:
            return True

    if int(st_mid.samus_x) > 1840 and (int(st_mid.equipped_items) & ram.SPEED_BOOSTER_MASK):
        # Wait for crumble bridge respawn after horizontal spark crossed it.
        for _ in range(110):
            if _bridge_intact() or _deadline_exceeded(deadline) or int(session.state.health) <= 0:
                break
            _step(session, reason="croc_wait_bridge1")
        # Sprint RIGHT+B across the intact crumble bridge onto solid east floor (x >= 2600).
        for tick in range(180):
            st_r = session.state
            if (
                int(st_r.samus_x) >= 2600
                or int(st_r.samus_y) > 685
                or int(st_r.health) <= 0
                or _deadline_exceeded(deadline)
            ):
                break
            if tick % 12 < 2:
                _step(session, "RIGHT", "B", "X", reason="croc_cross_bridge_r")
            else:
                _step(session, "RIGHT", "B", reason="croc_cross_bridge_r")
        # Brake & wait on solid ground (x >= 2560) for bridge to respawn again.
        for _ in range(100):
            st_w = session.state
            if (
                _bridge_intact()
                and int(st_w.velocity_x) == 0
                and int(st_w.momentum_x) == 0
            ) or _deadline_exceeded(deadline) or int(st_w.health) <= 0:
                break
            _step(session, reason="croc_wait_bridge2")
        # Full-speed LEFT+B straight across bridge -> reaches blue speed before x=2110 and
        # smashes cleanly through all of Cluster 2 (x=2096..1824 -> x<=1740)!
        for tick in range(210):
            st_l = session.state
            if (
                int(st_l.samus_x) <= 1740
                or int(st_l.samus_y) > 685
                or int(st_l.health) <= 0
                or _deadline_exceeded(deadline)
            ):
                break
            if tick % 14 < 2 and int(st_l.samus_x) > 2180:
                _step(session, "LEFT", "B", "X", reason="croc_smash_cluster2")
            else:
                _step(session, "LEFT", "B", reason="croc_smash_cluster2")

    # 4. Run/climb up the long speedway slope and shoot straight through blue door n2 (8, 136)!
    is_blue_door = not lock_color or lock_color.strip().lower() in ("blue", "open", "beam", "")
    for tick in range(560):
        st = session.state
        if int(st.room_id) != ROOM_CROCOMIRE_SPEEDWAY or int(st.door_transition) != 0:
            break
        if not is_blue_door and int(st.samus_x) <= 96 and int(st.samus_y) <= 180:
            break
        if int(st.health) <= 0 or _deadline_exceeded(deadline):
            break
        # Shoot Pirates/Cacatacs & the n2 blue door cap (C:41) while sprinting up the slope!
        if tick % 8 < 2:
            _step(session, "LEFT", "B", "X", reason="croc_slope_run")
        else:
            _step(session, "LEFT", "B", reason="croc_slope_run")

    ok_fin = _finish_to_goal(
        session,
        target_px,
        start_room_id=ROOM_CROCOMIRE_SPEEDWAY,
        goal_kind=goal_kind,
        lock_color=lock_color,
        max_frames=600,
        deadline=deadline,
    )
    if ok_fin:
        return True, int(getattr(session, "frame", f0)) - f0, f"croc_reverse_spark({sp_det})"
    _restore(session, snap0, f0)
    return False, 0, "croc_reverse_finish_failed"


def solve_short_charge_or_spark(
    session: Any,
    target_px: tuple[int, int],
    *,
    room_id: int,
    from_node: int | None = None,
    to_node: int | None = None,
    goal_kind: str = "door",
    lock_color: str | None = None,
    item_plm_slot: int | None = None,
    strat_names: Sequence[str] = (),
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """General Short-Charge / Multi-Direction / Mid-Air / Water Shinespark solver.

    Handles:
    - Crocomire Speedway Reverse Spark (``0xA923``)
    - Speed-block corridors / ceilings / mid-air gaps (Moat, West Ocean, Gauntlet,
      Aqueduct, Bowling Alley, Landing Site, Waterway, etc.)
    - Stored spark continuation (``comeInWithSpark`` / ``comeInShinecharged``)
    """
    env = getattr(session, "env", None)
    if env is None or not hasattr(env, "em") or _deadline_exceeded(deadline):
        return False, 0, "no_env"
    st0 = _sync(session)

    # Specific notable: Crocomire Speedway Reverse Spark.
    if room_id == ROOM_CROCOMIRE_SPEEDWAY and int(target_px[0]) <= 400:
        return solve_crocomire_speedway_reverse_spark(
            session, target_px, from_node=from_node, to_node=to_node,
            goal_kind=goal_kind, lock_color=lock_color, deadline=deadline, jobs=jobs,
        )

    w0 = read_spark_wram(env)
    has_speed = bool(int(st0.equipped_items) & ram.SPEED_BOOSTER_MASK)
    if not has_speed and w0["spark_timer"] == 0:
        return False, 0, "no_speed_or_spark"

    f0 = int(getattr(session, "frame", 0))
    snap0 = env.em.get_state()
    item_base = _capture_item_base(session, room_id, item_plm_slot) if goal_kind == "item" else None
    dx = int(target_px[0]) - int(st0.samus_x)
    dy = int(st0.samus_y) - int(target_px[1])  # positive = target is higher

    # Choose target shinespark direction from geometry.
    if dy >= 96 and abs(dx) <= 96:
        spark_dir = "UP"
    elif dy >= 72 and dx > 96:
        spark_dir = "UP_RIGHT"
    elif dy >= 72 and dx < -96:
        spark_dir = "UP_LEFT"
    else:
        spark_dir = "RIGHT" if dx >= 0 else "LEFT"

    low_strats = " ".join(str(s).lower() for s in strat_names)
    want_midair = "midair" in low_strats or "mid-air" in low_strats or (
        room_id in (ROOM_MOAT, ROOM_WEST_OCEAN, ROOM_GAUNTLET_ETANK) and spark_dir in ("LEFT", "RIGHT")
    )
    want_water = "water" in low_strats

    # 1. If not already armed/boosting, build short charge along the best available runway.
    if w0["spark_timer"] == 0 and w0["speed_echoes"] < ECHOES_FULL:
        run_dir = "RIGHT" if dx >= 0 else "LEFT"
        opp_dir = "LEFT" if run_dir == "RIGHT" else "RIGHT"
        r_fwd = _measure_flat_runway_px(env, int(st0.samus_x), int(st0.samus_y), run_dir)
        r_opp = _measure_flat_runway_px(env, int(st0.samus_x), int(st0.samus_y), opp_dir)
        charge_dir = run_dir if r_fwd >= 220 or r_fwd >= r_opp else opp_dir

        # Check if we just need a horizontal dash through speed blocks (no store needed).
        try:
            cd = ram.read_room_clipdata(env)
            sy_t = max(0, min(cd.height - 1, int(st0.samus_y) // 16))
            x0_t = max(0, min(cd.width - 1, min(int(st0.samus_x), int(target_px[0])) // 16))
            x1_t = max(0, min(cd.width - 1, max(int(st0.samus_x), int(target_px[0])) // 16))
            y_lo, y_hi = max(0, sy_t - 2), min(cd.height - 1, sy_t + 2)
            has_h_speed_blocks = bool(
                np.any((cd.clip[y_lo : y_hi + 1, x0_t : x1_t + 1] == 0xB) & np.isin(cd.bts[y_lo : y_hi + 1, x0_t : x1_t + 1], (0x0E, 0x0F)))
            )
        except Exception:
            has_h_speed_blocks = False

        if has_h_speed_blocks and abs(dy) <= 64 and charge_dir == run_dir:
            ok_sc, _, sc_det = (
                water_shinecharge(session, charge_dir, store_on_charge=False, deadline=deadline, jobs=jobs)
                if want_water
                else build_short_charge(session, charge_dir, store_on_charge=False, deadline=deadline, jobs=jobs)
            )
            if ok_sc:
                # Keep dashing straight through the speed blocks!
                _step_for(
                    session,
                    150,
                    charge_dir,
                    "B",
                    stop=lambda: int(session.state.room_id) != room_id
                    or int(session.state.health) <= 0
                    or (abs(int(session.state.samus_x) - int(target_px[0])) <= 48)
                    or _deadline_exceeded(deadline),
                    reason="short_charge_dash_through",
                )
                if _finish_to_goal(
                    session, target_px, start_room_id=room_id, goal_kind=goal_kind,
                    lock_color=lock_color, item_plm_slot=item_plm_slot, item_base=item_base,
                    max_frames=360, deadline=deadline,
                ):
                    return True, int(getattr(session, "frame", f0)) - f0, f"short_charge_dash({sc_det})"
                _restore(session, snap0, f0)

        # Otherwise build short charge + crouch store!
        ok_sc, _, sc_det = (
            water_shinecharge(session, charge_dir, store_on_charge=True, deadline=deadline, jobs=jobs)
            if want_water
            else build_short_charge(session, charge_dir, store_on_charge=True, deadline=deadline, jobs=jobs)
        )
        if not ok_sc:
            _restore(session, snap0, f0)
            return False, 0, f"spark_charge_failed:{sc_det}"

    # 2. Fire shinespark (try mid-air first when requested, else grounded then mid-air fallback).
    spark_snap = env.em.get_state()
    spark_f = int(getattr(session, "frame", f0))
    order = (True, False) if want_midair else (False, True)
    for use_midair in order:
        if _deadline_exceeded(deadline):
            break
        _restore(session, spark_snap, spark_f)
        ok_sp, _, sp_det = store_and_fire_shinespark(
            session,
            spark_dir,
            midair=use_midair,
            hop_dir=("RIGHT" if dx >= 0 else "LEFT"),
            target_px=target_px,
            travel_budget=180,
            deadline=deadline,
            jobs=jobs,
        )
        if not ok_sp:
            continue
        if _finish_to_goal(
            session, target_px, start_room_id=room_id, goal_kind=goal_kind,
            lock_color=lock_color, item_plm_slot=item_plm_slot, item_base=item_base,
            max_frames=400, deadline=deadline,
        ):
            return True, int(getattr(session, "frame", f0)) - f0, f"hard_spark({sp_det})"

    _restore(session, snap0, f0)
    return False, 0, "hard_spark_failed"


# ---------------------------------------------------------------------------
# Section 3: Gravity Jump, Space Jump Water Bounce, Sand, Suitless Maridia & Lava Dive
# ---------------------------------------------------------------------------


def execute_gravity_jump(
    session: Any,
    direction: str = "UP",
    *,
    target_px: tuple[int, int] | None = None,
    reequip_gravity: bool = True,
    hold_jump_frames: int = 190,
    fade_frames: int = 28,
    stop_pred: Callable[[ram.SuperMetroidState], bool] | None = None,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Exact NTSC Gravity Jump (``canGravityJump``) in water, lava, or acid.

    Launches a grounded jump on the last frame of Pause fade-out (``fade_frames=28``)
    while Gravity Suit is ON (air-physics initial ``vy``), disables Gravity Suit on
    the Equipment screen, resumes holding ``A`` so low underwater gravity carries
    Samus 400-580 px upward, then optionally re-equips Gravity Suit. ZERO RAM writes.
    """
    _ = jobs
    env = getattr(session, "env", None)
    if env is None or not hasattr(env, "em") or _deadline_exceeded(deadline):
        return False, 0, "no_env"
    st0 = _sync(session)
    if not (int(st0.collected_items) & ram.GRAVITY_MASK):
        return False, 0, "no_gravity_collected"

    f0 = int(getattr(session, "frame", 0))
    snap0 = env.em.get_state()
    start_room = int(st0.room_id)

    # Ensure Gravity is equipped before starting the jump!
    if not (int(st0.equipped_items) & ram.GRAVITY_MASK):
        ok_eq, _ = toggle_equipment_via_pause(session, ram.GRAVITY_MASK, True, deadline=deadline)
        if not ok_eq:
            _restore(session, snap0, f0)
            return False, 0, "gravity_reequip_pre_failed"
        st0 = _sync(session)

    # Wait until grounded if currently airborne.
    _step_for(
        session,
        40,
        stop=lambda: int(session.state.vertical_direction) == 0 or int(session.state.room_id) != start_room,
        reason="gjump_ground",
    )
    if _is_morphed(session.state) or int(session.state.pose) in CROUCH_POSES:
        _stand_up_clean(session, max_frames=20)
    start_y = int(session.state.samus_y)

    norm_dir = direction.strip().upper()
    launch_btns = ("LEFT", "A") if norm_dir == "LEFT" else (("RIGHT", "A") if norm_dir == "RIGHT" else ("A",))

    # 1. Pause -> wait exact fade_frames (28) -> launch jump on final 0x0C frame -> hold A to 0x0D.
    _step(session, "START", reason="gjump_pause")
    _step_for(session, fade_frames, reason="gjump_fade")
    _step(session, *launch_btns, reason="gjump_launch")
    for _ in range(20):
        if _read_u16(env, ram.ADDR_GAME_STATE) == _GS_PAUSE_START:
            break
        _step(session, "A", reason="gjump_hold_launch")

    # 2. Disable Gravity Suit on Equipment screen and unpause carrying A!
    ok_off, _ = toggle_equipment_via_pause(
        session,
        ram.GRAVITY_MASK,
        False,
        carry_jump=True,
        already_pausing=True,
        resume_to_gameplay=True,
        deadline=deadline,
    )
    if not ok_off:
        _restore(session, snap0, f0)
        return False, 0, "gjump_disable_failed"

    # 3. Soar upward holding A with optional horizontal steering toward target_px / direction.
    min_y = start_y
    for tick in range(hold_jump_frames):
        st = session.state
        if int(st.room_id) != start_room or int(st.health) <= 0 or _deadline_exceeded(deadline):
            break
        min_y = min(min_y, int(st.samus_y))
        if stop_pred is not None and stop_pred(st):
            break
        if tick > 35 and int(st.vertical_direction) == 0:
            break
        if tick > 55 and int(st.vertical_direction) == 2 and (target_px is None or int(st.samus_y) > target_px[1] + 24):
            break
        steer: tuple[str, ...] = ("A",)
        if target_px is not None:
            if int(st.samus_x) < int(target_px[0]) - 8:
                steer = ("RIGHT", "A")
            elif int(st.samus_x) > int(target_px[0]) + 8:
                steer = ("LEFT", "A")
        elif norm_dir in ("LEFT", "RIGHT"):
            steer = (norm_dir, "A")
        _step(session, *steer, reason="gjump_rise")

    # 4. Re-equip Gravity Suit once jump completes (if still in same room & alive).
    if reequip_gravity and int(session.state.room_id) == start_room and int(session.state.health) > 0:
        toggle_equipment_via_pause(session, ram.GRAVITY_MASK, True, deadline=deadline)

    gain_px = start_y - min_y
    if gain_px >= 140 or (stop_pred is not None and stop_pred(session.state)) or int(session.state.room_id) != start_room:
        return True, int(getattr(session, "frame", f0)) - f0, f"gravity_jump:gain={gain_px}px"
    _restore(session, snap0, f0)
    return False, 0, f"gravity_jump_low_gain:{gain_px}px"


def _pause_toggle_spring_ball(
    session: Any,
    enable: bool,
    *,
    hold_a_fadeout: bool = True,
    delay_a_fadein: int = 0,
    hold_a_fadein: bool = True,
    steer: str = "",
    deadline: float | None = None,
) -> bool:
    """Pause-toggle Spring Ball while preserving upward velocity through 0x0C/0x12 fades."""
    env = getattr(session, "env", None)
    if env is None or _deadline_exceeded(deadline):
        return False
    _step(session, *(["START", "A"] if hold_a_fadeout else ["START"]), reason="sbj_pause_open")
    for _ in range(95):
        gs = _read_u16(env, ram.ADDR_GAME_STATE)
        if gs == _GS_PAUSED:
            break
        if hold_a_fadeout and gs == _GS_PAUSE_FADE_OUT:
            ks = (steer, "A") if steer else ("A",)
            _step(session, *ks, reason="sbj_fadeout_a")
        else:
            _step(session, "R", reason="sbj_pause_wait")
    ok_t, _ = toggle_equipment_via_pause(
        session,
        ram.SPRING_BALL_MASK,
        enable,
        carry_jump=(hold_a_fadein and delay_a_fadein == 0),
        already_pausing=True,
        resume_to_gameplay=False,
        deadline=deadline,
    )
    f = 0
    for _ in range(85):
        if _read_u16(env, ram.ADDR_GAME_STATE) == _GS_ORDINARY:
            break
        if hold_a_fadein and f >= delay_a_fadein:
            ks = (steer, "A") if steer else ("A",)
            _step(session, *ks, reason="sbj_fadein_a")
        elif steer:
            _step(session, steer, reason="sbj_fadein_steer")
        else:
            _step(session, reason="sbj_fadein_wait")
        f += 1
    _sync(session)
    return ok_t


def execute_midair_spring_ball_jump(
    session: Any,
    *,
    double: bool = False,
    steer_dir: str = "",
    target_px: tuple[int, int] | None = None,
    j1_frames: int = 14,
    delay_a_fadein: int = 24,
    hold_rise_frames: int = 170,
    stop_pred: Callable[[ram.SuperMetroidState], bool] | None = None,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Exact NTSC Single or Double Mid-Air Spring Ball Jump (``canSpringBallJumpMidAir`` / ``canDoubleSpringBallJumpMidAir``).

    Works 100% suitless (ZERO Gravity Suit) in water, lava, or acid:
    1. Ensures Spring Ball is OFF before initial unspun jump (via Pause Equipment).
    2. Jumps cleanly upward (``j1_frames``), mid-air morphs while rising (``vd == 1``),
       pauses to enable Spring Ball, and triggers a fresh ``A`` press late in ``0x12``
       fade-in (``delay_a_fadein``) for a full second jump (+170-335px).
    3. When ``double=True``, immediately disables and re-enables Spring Ball via Pause
       while holding ``A`` through fade-out/fade-in to chain a full third jump (+475-530px
       verified in Lower Norfair Lava Dive Room with ZERO Gravity Suit!). ZERO RAM writes.
    """
    _ = jobs
    env = getattr(session, "env", None)
    if env is None or not hasattr(env, "em") or _deadline_exceeded(deadline):
        return False, 0, "no_env"
    st0 = _sync(session)
    if not (int(st0.collected_items) & ram.SPRING_BALL_MASK) or not (int(st0.equipped_items) & ram.MORPH_BALL_MASK):
        return False, 0, "no_spring_ball_or_morph"

    f0 = int(getattr(session, "frame", 0))
    snap0 = env.em.get_state()
    start_room = int(st0.room_id)
    sdir = steer_dir.upper() if steer_dir.upper() in ("LEFT", "RIGHT") else ""

    # Disable Spring Ball before jump if currently equipped.
    if int(st0.equipped_items) & ram.SPRING_BALL_MASK:
        ok_off, _ = toggle_equipment_via_pause(session, ram.SPRING_BALL_MASK, False, deadline=deadline)
        if not ok_off:
            _restore(session, snap0, f0)
            return False, 0, "sbj_pre_disable_failed"

    # Settle completely grounded & standing so Jump 1 is unspun (allowing mid-air morph!).
    if _is_morphed(session.state) or int(session.state.pose) in CROUCH_POSES:
        _stand_up_clean(session, max_frames=20)
    _step_for(
        session,
        30,
        stop=lambda: int(session.state.vertical_direction) == 0
        and int(session.state.velocity_x) == 0
        and int(session.state.momentum_x) == 0,
        reason="sbj_settle",
    )
    start_y = int(session.state.samus_y)

    # 1. Pure vertical unspun Jump 1 + mid-air morph while rising.
    _step_for(session, j1_frames, "A", reason="sbj_jump1")
    _step(session, "DOWN", "A", reason="sbj_morph1")
    _step(session, "A", reason="sbj_morph_gap")
    _step(session, "DOWN", "A", reason="sbj_morph2")

    # 2. Pause #1: enable Spring Ball with delayed fade-in A press -> SBJ #1 launch!
    _pause_toggle_spring_ball(
        session, True, hold_a_fadeout=True, delay_a_fadein=delay_a_fadein, hold_a_fadein=True, steer=sdir, deadline=deadline,
    )

    # 3. Optional Double Mid-Air Spring Ball Jump: immediate OFF (hold A) -> immediate ON (fresh A)!
    if double and not _deadline_exceeded(deadline) and int(session.state.health) > 0:
        _pause_toggle_spring_ball(
            session, False, hold_a_fadeout=True, delay_a_fadein=0, hold_a_fadein=True, steer=sdir, deadline=deadline,
        )
        _pause_toggle_spring_ball(
            session, True, hold_a_fadeout=True, delay_a_fadein=1, hold_a_fadein=True, steer="", deadline=deadline,
        )

    # 4. Hold A through full rise while steering toward target_px / stop_pred!
    min_y = int(session.state.samus_y)
    for tick in range(hold_rise_frames):
        st = session.state
        if int(st.room_id) != start_room or int(st.health) <= 0 or _deadline_exceeded(deadline):
            break
        min_y = min(min_y, int(st.samus_y))
        if stop_pred is not None and stop_pred(st):
            break
        if tick > 35 and int(st.vertical_direction) == 0:
            break
        if tick > 65 and int(st.vertical_direction) == 2 and target_px is None:
            break
        steer_keys: tuple[str, ...] = ("A",)
        if target_px is not None:
            tx, ty = int(target_px[0]), int(target_px[1])
            # Steer horizontally once near/above target altitude (avoiding overhangs below).
            if int(st.samus_y) <= ty + 55 or abs(int(st.samus_x) - tx) > 72:
                if int(st.samus_x) < tx - 8:
                    steer_keys = ("RIGHT", "A")
                elif int(st.samus_x) > tx + 8:
                    steer_keys = ("LEFT", "A")
        elif sdir:
            steer_keys = (sdir, "A")
        _step(session, *steer_keys, reason="sbj_rise")

    gain_px = start_y - min_y
    min_req = 260 if double else 130
    if gain_px >= min_req or (stop_pred is not None and stop_pred(session.state)) or int(session.state.room_id) != start_room:
        return True, int(getattr(session, "frame", f0)) - f0, f"sbj_{'double' if double else 'single'}:gain={gain_px}px"
    _restore(session, snap0, f0)
    return False, 0, f"sbj_low_gain:{gain_px}px"


def execute_space_jump_water_bounce(
    session: Any,
    direction: str,
    *,
    target_px: tuple[int, int] | None = None,
    target_y: int | None = None,
    wall_escape_x: int | None = None,
    pre_walk_frames: int = 0,
    hold_a_candidates: Sequence[int] | None = None,
    max_frames: int = 460,
    stop_pred: Callable[[ram.SuperMetroidState], bool] | None = None,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Exact NTSC Suitless Space Jump Water Bounce (``canSpaceJumpWaterBounce``).

    Bounces along the water surface (``$195E``) without Gravity Suit (works with or
    without Hi-Jump!) by jumping until Samus's top breaks/reaches the waterline,
    releasing ``A`` at peak, pressing ``A`` in the slow-fall waterline window
    (``vd == 2, vy <= 1, y <= water_y + 18``), and optionally wall-kicking off
    ``wall_escape_x`` to escape into air and Space Jump cleanly to ``target_y``.
    ZERO RAM writes.
    """
    _ = jobs
    env = getattr(session, "env", None)
    if env is None or not hasattr(env, "em") or _deadline_exceeded(deadline):
        return False, 0, "no_env"
    st0 = _sync(session)
    if not (int(st0.equipped_items) & ram.SPACE_JUMP_MASK):
        return False, 0, "no_space_jump"

    try:
        cd = ram.read_room_clipdata(env)
        room_h = cd.height
    except Exception:
        room_h = 64

    water_y0, _, _ = _read_liquid_info(env, room_h)
    if water_y0 is None:
        return False, 0, "no_water_surface"

    dir_btn = "LEFT" if direction.upper() == "LEFT" else "RIGHT"
    opp_btn = "RIGHT" if dir_btn == "LEFT" else "LEFT"
    start_room = int(st0.room_id)
    f0 = int(getattr(session, "frame", 0))
    snap0 = env.em.get_state()
    goal_y = (water_y0 - 40) if target_y is None else int(target_y)
    has_hj = bool(int(st0.equipped_items) & ram.HI_JUMP_MASK)
    if hold_a_candidates is not None:
        hold_cands = tuple(int(h) for h in hold_a_candidates)
    elif has_hj:
        hold_cands = (76, 80, 72, 84, 68, 56, 44)
    else:
        hold_cands = (40, 44, 48, 34, 52, 28)

    def _done(st: ram.SuperMetroidState) -> bool:
        if int(st.room_id) != start_room:
            return True
        if stop_pred is not None:
            return bool(stop_pred(st))
        if target_px is not None and math.hypot(int(st.samus_x) - target_px[0], int(st.samus_y) - target_px[1]) <= 28.0:
            return True
        return int(st.samus_y) <= goal_y

    # Rollout search over initial jump hold and waterline bounce release/tap timing.
    best_plan: tuple[int, int, int, int, int] | None = None
    a_dir_a = buttons(dir_btn, "A")
    a_dir = buttons(dir_btn)

    for hold_a in hold_cands:
        if _deadline_exceeded(deadline):
            break
        for rel_gap in (18, 14, 10, 22, 6, 26):
            env.em.set_state(snap0)
            for _ in range(max(0, int(pre_walk_frames))):
                env.step(a_dir)
            for _ in range(hold_a):
                env.step(a_dir_a)
            for _ in range(rel_gap):
                env.step(a_dir)
            # Now run waterline bounce + wall-kick + aerial SJ loop!
            min_y = 9999
            cur_dir = (
                ("RIGHT" if int(target_px[0]) >= int(st0.samus_x) else "LEFT")
                if (has_hj and target_px is not None and wall_escape_x is None)
                else dir_btn
            )
            a_timer = 18
            rel_timer = 0
            bounces = 0
            hit_goal_f: int | None = None
            for f in range(min(300, max_frames)):
                act = buttons(cur_dir, "A") if a_timer > 0 else buttons(cur_dir)
                env.step(act)
                st = ram.parse_env_state(env, mode="nav")
                if int(st.health) <= 0:
                    break
                if int(st.room_id) != start_room:
                    hit_goal_f = f
                    min_y = goal_y
                    break
                ly = _read_u16(env, _ADDR_FX1_LIQUID_Y, water_y0)
                if int(st.samus_y) < min_y:
                    min_y = int(st.samus_y)
                if _done(st):
                    hit_goal_f = f
                    break
                if f > 25 and int(st.vertical_direction) == 0 and int(st.samus_y) > ly + 20:
                    break

                # Wall-kick if touching wall near/above waterline!
                if wall_escape_x is not None and abs(int(st.samus_x) - wall_escape_x) <= 14 and int(st.samus_y) <= ly + 8:
                    kick_dir = "RIGHT" if int(st.samus_x) <= wall_escape_x + 4 else "LEFT"
                    env.step(buttons(kick_dir))
                    env.step(buttons(kick_dir))
                    env.step(buttons(kick_dir, "A"))
                    cur_dir = kick_dir
                    a_timer = 18
                    rel_timer = 6
                    bounces += 1
                    continue

                if a_timer > 0:
                    a_timer -= 1
                    if int(st.vertical_direction) == 2 and (int(st.samus_y) < ly - 6 or a_timer < 12):
                        a_timer = 0
                        rel_timer = 2 if int(st.samus_y) < ly - 6 else 8
                elif rel_timer > 0:
                    rel_timer -= 1
                else:
                    in_air = int(st.samus_y) < ly - 6
                    near_surface = int(st.velocity_y) <= 2
                    if int(st.vertical_direction) == 2 and (in_air or near_surface):
                        bounces += 1
                        a_timer = 16 if in_air else 24
                        if target_px is not None and in_air:
                            cur_dir = "RIGHT" if int(st.samus_x) < int(target_px[0]) - 6 else (
                                "LEFT" if int(st.samus_x) > int(target_px[0]) + 6 else cur_dir
                            )

            score_y = goal_y - 100 if hit_goal_f is not None else min_y
            cand = (score_y, hit_goal_f or 9999, hold_a, rel_gap, bounces)
            if best_plan is None or cand < best_plan:
                best_plan = cand
            if hit_goal_f is not None:
                break
        if best_plan is not None and best_plan[1] < 9999:
            break

    if best_plan is None or (best_plan[0] >= water_y0 - 8 and best_plan[1] >= 9999):
        _restore(session, snap0, f0)
        return False, 0, "water_bounce_no_escape"

    # Commit the winning bounce sequence to session!
    _, _, hold_a_w, rel_gap_w, _ = best_plan
    _restore(session, snap0, f0)
    _step_for(session, max(0, int(pre_walk_frames)), dir_btn, reason="wb_pre_walk")
    _step_for(session, hold_a_w, dir_btn, "A", reason="wb_init_jump")
    _step_for(session, rel_gap_w, dir_btn, reason="wb_init_rel")
    cur_dir = (
        ("RIGHT" if int(target_px[0]) >= int(st0.samus_x) else "LEFT")
        if (has_hj and target_px is not None and wall_escape_x is None)
        else dir_btn
    )
    a_timer = 18
    rel_timer = 0
    bounces = 0
    min_y = int(session.state.samus_y)
    for f in range(max_frames):
        st = session.state
        if int(st.room_id) != start_room or int(st.health) <= 0 or _deadline_exceeded(deadline):
            break
        ly = _read_u16(env, _ADDR_FX1_LIQUID_Y, water_y0)
        min_y = min(min_y, int(st.samus_y))
        if _done(st):
            return True, int(getattr(session, "frame", f0)) - f0, f"water_bounce_ok:min_y={min_y}"
        if wall_escape_x is not None and abs(int(st.samus_x) - wall_escape_x) <= 14 and int(st.samus_y) <= ly + 8:
            kick_dir = "RIGHT" if int(st.samus_x) <= wall_escape_x + 4 else "LEFT"
            _step_for(session, 2, kick_dir, reason="wb_wall_turn")
            _step(session, kick_dir, "A", reason="wb_wall_kick")
            cur_dir = kick_dir
            a_timer = 18
            rel_timer = 6
            bounces += 1
            continue
        if a_timer > 0:
            _step(session, cur_dir, "A", reason="wb_sj_rise")
            a_timer -= 1
            if int(session.state.vertical_direction) == 2 and (int(session.state.samus_y) < ly - 6 or a_timer < 12):
                a_timer = 0
                rel_timer = 2 if int(session.state.samus_y) < ly - 6 else 8
        elif rel_timer > 0:
            _step(session, cur_dir, reason="wb_sj_fall")
            rel_timer -= 1
        else:
            st = session.state
            in_air = int(st.samus_y) < ly - 6
            near_surface = int(st.velocity_y) <= 2
            if int(st.vertical_direction) == 2 and (in_air or near_surface):
                bounces += 1
                if target_px is not None and in_air:
                    cur_dir = "RIGHT" if int(st.samus_x) < int(target_px[0]) - 6 else (
                        "LEFT" if int(st.samus_x) > int(target_px[0]) + 6 else cur_dir
                    )
                a_timer = 16 if in_air else 24
                _step(session, cur_dir, "A", reason="wb_bounce")
            else:
                _step(session, cur_dir, reason="wb_glide")

    if _done(_sync(session)) or min_y <= water_y0 - 16:
        return True, int(getattr(session, "frame", f0)) - f0, f"water_bounce_partial:min_y={min_y}"
    _restore(session, snap0, f0)
    return False, 0, f"water_bounce_missed:min_y={min_y}"


def execute_sand_turnaround_pickup(
    session: Any,
    target_px: tuple[int, int],
    *,
    item_plm_slot: int | None = None,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """West Sand Pit (``0xD4EF``) Right Item Turn Around Collection (``n6->n4``).

    Works with Morph ONLY (no Bombs, no Spring Ball):
    1. Cracks the Chozo orb (``clip[4, 15] == 0xC``) from crouch if still intact.
    2. Executes **Stationary Morph Turn Around** (``canMorphTurnaround``): roll into
       pedestal wall -> tap ``LEFT`` for 1 or 2 frames without moving -> ``UP`` to
       unmorph -> ``RIGHT`` to collect ``(248, 72)``.
    3. Falls back to **Turnaround Aim Cancel** (``canTurnaroundAimCancel``) wiggle.
    ZERO RAM writes.
    """
    _ = jobs
    env = getattr(session, "env", None)
    if env is None or not hasattr(env, "em") or _deadline_exceeded(deadline):
        return False, 0, "no_env"
    st0 = _sync(session)
    if not (int(st0.equipped_items) & ram.MORPH_BALL_MASK):
        return False, 0, "no_morph"

    room_id = int(st0.room_id)
    f0 = int(getattr(session, "frame", 0))
    snap0 = env.em.get_state()
    item_base = _capture_item_base(session, room_id, item_plm_slot)

    def _got() -> bool:
        if item_base is not None:
            return _item_collected(session, item_base)
        return math.hypot(int(session.state.samus_x) - target_px[0], int(session.state.samus_y) - target_px[1]) <= 14.0

    # 1. Morph and roll right up against the pedestal wall (col 14, x >= 233, y <= 94).
    skills._morph_down(session, max_frames=32)
    _step_for(
        session,
        100,
        "RIGHT",
        "B",
        stop=lambda: int(session.state.samus_x) >= 234 or _got() or _deadline_exceeded(deadline),
        reason="wsp_roll_pedestal",
    )
    if _got():
        return True, int(getattr(session, "frame", f0)) - f0, "wsp_direct_grab"

    # 2. If the Chozo orb tile at target_px is still solid 0xC, crouch-unmorph and shoot it open!
    try:
        cd = ram.read_room_clipdata(env)
        tx_t, ty_t = int(target_px[0]) // 16, int(target_px[1]) // 16
        orb_intact = 0 <= ty_t < cd.height and 0 <= tx_t < cd.width and int(cd.clip[ty_t, tx_t]) == 0xC
    except Exception:
        orb_intact = True

    if orb_intact:
        _step_for(session, 5, "UP", reason="wsp_unmorph_shoot")
        skills.ensure_weapon_selected(session, 0, max_frames=24)
        for tick in range(20):
            if _got():
                return True, int(getattr(session, "frame", f0)) - f0, "wsp_shoot_grab"
            _step(session, "RIGHT", "X", reason="wsp_crack_orb") if tick % 4 < 2 else _step(session, "RIGHT", reason="wsp_crack_gap")
        # Re-morph and roll snugly back against the pedestal wall (x=235).
        skills._morph_down(session, max_frames=28)
        _step_for(
            session,
            35,
            "RIGHT",
            "B",
            stop=lambda: int(session.state.samus_x) >= 235 or _got(),
            reason="wsp_remorph_pedestal",
        )
        if _got():
            return True, int(getattr(session, "frame", f0)) - f0, "wsp_post_orb_grab"

    # 3. Stationary Morph Turn Around (1f or 2f LEFT while morphed -> UP -> RIGHT)!
    ped_snap = env.em.get_state()
    ped_f = int(getattr(session, "frame", f0))
    for lf in (1, 2, 0, 3):
        if _deadline_exceeded(deadline):
            break
        _restore(session, ped_snap, ped_f)
        _step_for(session, lf, "LEFT", reason="wsp_morph_turn")
        for _ in range(10):
            _step(session, "UP", reason="wsp_turn_unmorph")
            if _got():
                return True, int(getattr(session, "frame", f0)) - f0, f"morph_turnaround_up:lf={lf}"
        for _ in range(25):
            _step(session, "RIGHT", reason="wsp_turn_grab")
            if _got():
                return True, int(getattr(session, "frame", f0)) - f0, f"morph_turnaround:lf={lf}"

    # 4. Fallback: Turnaround Aim Cancel wiggle (crouch facing left, hold R, release R + tap RIGHT).
    _restore(session, ped_snap, ped_f)
    _step(session, "LEFT", reason="wsp_ac_turn")
    _step_for(session, 6, "UP", reason="wsp_ac_crouch")
    for _ in range(16):
        if _deadline_exceeded(deadline):
            break
        _step_for(session, 2, "R", reason="wsp_ac_aim")
        _step(session, "RIGHT", reason="wsp_ac_wiggle")
        if _got():
            return True, int(getattr(session, "frame", f0)) - f0, "turnaround_aim_cancel"
        _step(session, "LEFT", reason="wsp_ac_reset")

    _restore(session, snap0, f0)
    return False, 0, "sand_turnaround_failed"


def _run_underwater_or_lava_beam(
    session: Any,
    target_px: tuple[int, int],
    *,
    room_id: int,
    goal_kind: str,
    max_frames: int = 420,
    width: int = 160,
    chunk: int = 3,
    include_shoot: bool = False,
    include_morph: bool = False,
    energy_weight: float = 6.0,
    max_damage: int | None = None,
    footing_rules: bool = True,
    guide_override: Sequence[tuple[int, int]] | None = None,
    deadline: float | None = None,
    jobs: int = 4,
) -> bool:
    """Fastcore beam climb tuned for suitless water or deep lava shafts."""
    env = getattr(session, "env", None)
    if env is None or not hasattr(env, "em") or _deadline_exceeded(deadline):
        return False
    st = _sync(session)
    guide = (
        tuple(guide_override)
        if guide_override is not None
        else tuple(_read_beam_guide(env, (int(st.samus_x), int(st.samus_y)), target_px))
    )
    chords: list[str] = ["-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B"]
    if include_shoot:
        chords.extend(("U+X", "L+X", "R+X", "U+A+X"))
    if include_morph:
        chords.extend(("D+A", "D", "U"))

    rom_path = beam._env_rom_path(env)
    eff_jobs = _clamp_jobs(jobs)
    pad = 28 if goal_kind == "region" else 36
    eff_max_dmg = max_damage if max_damage is not None else max(1, int(st.health) - 15)
    spec = beam.BeamSpec(
        room=room_id,
        guide=guide,
        chords=tuple(chords),
        goal="door" if goal_kind == "door" else "region",
        goal_x=(max(0, int(target_px[0]) - pad), int(target_px[0]) + pad),
        goal_y=(max(0, int(target_px[1]) - pad), int(target_px[1]) + pad),
        goal_grounded=False,
        chunk=chunk,
        width=width,
        per_cell=20,
        tube=120.0,
        max_frames=max_frames,
        extra_frames=8,
        max_drop=80 if footing_rules else 0,
        miss_cost=16.0 if footing_rules else 0.0,
        footing_quota=0.25 if footing_rules else 0.0,
        energy_weight=energy_weight,
        max_damage=eff_max_dmg,
        watch=((_ADDR_INVULN_TIMER, 4),),
        jobs=eff_jobs,
        rom_path=rom_path,
        stall_depths=36,
    )
    snap = env.em.get_state()
    hits = beam.beam_search(snap, spec, rom_path=rom_path, deadline=deadline)
    if not hits:
        return False
    for act in hits[0].actions:
        session.step(act, f"hs_beam_{room_id:04X}")
    _sync(session)
    return True


def solve_west_cactus_alley_suitless(
    session: Any,
    target_px: tuple[int, int],
    *,
    goal_kind: str = "door",
    lock_color: str | None = None,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """West Cactus Alley (``0xD9FE``) Suitless HiJump Space Jump (``n1->n2``).

    Climbs underwater onto the ``row 20`` shelf (``x~188..204, y=299``), aligns with
    the low-tide cycle (``ly~180..186``), spin-jumps LEFT into the open ``cols 8..11``
    chimney, and triggers :func:`execute_space_jump_water_bounce` onto ``(216, 139)``.
    """
    env = getattr(session, "env", None)
    if env is None or not hasattr(env, "em") or _deadline_exceeded(deadline):
        return False, 0, "no_env"
    st0 = _sync(session)
    if int(st0.room_id) != ROOM_WEST_CACTUS_ALLEY or int(st0.samus_y) <= 180:
        return False, 0, "not_wca_bottom"

    f0 = int(getattr(session, "frame", 0))
    snap0 = env.em.get_state()

    # 1. Climb underwater from n1 (41, 391) onto the row 20 shelf (x>=188, y=299; lands at x~206).
    for _ in range(180):
        st = session.state
        if int(st.samus_y) <= 305 and int(st.vertical_direction) == 0 and int(st.samus_x) >= 188:
            break
        if int(st.health) <= 0 or _deadline_exceeded(deadline):
            break
        if int(st.vertical_direction) in (0, 1):
            _step(session, "RIGHT", "A", reason="wca_shelf_hop")
        else:
            _step(session, "RIGHT", reason="wca_shelf_fall")
    _step_for(
        session,
        60,
        stop=lambda: int(session.state.vertical_direction) == 0 and int(session.state.samus_y) == 299,
        reason="wca_shelf_land",
    )
    if int(session.state.samus_y) > 315:
        _restore(session, snap0, f0)
        return False, 0, "wca_shelf_climb_failed"

    # 2. Suitless HiJump Space Jump Water Bounce across tide phases (lands on east ledge (205, 139)!)
    has_sj = bool(int(session.state.equipped_items) & ram.SPACE_JUMP_MASK)
    shelf_snap = env.em.get_state()
    shelf_f = int(getattr(session, "frame", f0))
    escaped = False

    if has_sj:
        for wait_f in (60, 55, 65, 45, 75, 30, 90, 15, 0):
            if _deadline_exceeded(deadline):
                break
            _restore(session, shelf_snap, shelf_f)
            _step_for(session, wait_f, reason="wca_tide_wait")
            ok_wb, _, _ = execute_space_jump_water_bounce(
                session,
                "LEFT",
                target_px=(218, 139),
                target_y=142,
                pre_walk_frames=8,
                hold_a_candidates=(80, 76, 84, 72),
                max_frames=300,
                stop_pred=lambda s: int(s.samus_x) >= 202 and int(s.samus_y) <= 146 and int(s.vertical_direction) == 0,
                deadline=deadline,
                jobs=jobs,
            )
            if ok_wb and int(session.state.samus_y) <= 165:
                escaped = True
                break

    if not escaped:
        # Fallback: beam search climb out of water.
        _restore(session, shelf_snap, shelf_f)
        st_s = _sync(session)
        _run_underwater_or_lava_beam(
            session,
            (216, 139),
            room_id=ROOM_WEST_CACTUS_ALLEY,
            goal_kind="region",
            max_frames=400,
            width=200,
            chunk=3,
            footing_rules=False,
            guide_override=((int(st_s.samus_x), int(st_s.samus_y)), (160, 224), (160, 178), (168, 140), (216, 139)),
            deadline=deadline,
            jobs=jobs,
        )

    # Settle onto east ledge (216, 139) if airborne above it, then exit n2!
    if int(session.state.samus_y) <= 165:
        for _ in range(90):
            st = session.state
            if int(st.room_id) != ROOM_WEST_CACTUS_ALLEY or (int(st.samus_x) >= 200 and int(st.samus_y) <= 152 and int(st.vertical_direction) == 0):
                break
            if int(st.vertical_direction) == 2 and has_sj and int(st.samus_y) > 136:
                _step(session, "RIGHT", "A", reason="wca_air_sj")
            else:
                _step(session, "RIGHT", reason="wca_land_east")

    if _finish_to_goal(
        session, target_px, start_room_id=ROOM_WEST_CACTUS_ALLEY, goal_kind=goal_kind,
        lock_color=lock_color, max_frames=260, deadline=deadline,
    ):
        return True, int(getattr(session, "frame", f0)) - f0, "west_cactus_alley_suitless_ok"
    _restore(session, snap0, f0)
    return False, 0, "west_cactus_alley_failed"


def solve_east_cactus_alley_suitless(
    session: Any,
    target_px: tuple[int, int],
    *,
    from_node: int | None = None,
    to_node: int | None = None,
    goal_kind: str = "door",
    lock_color: str | None = None,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """East Cactus Alley (``0xDA2B``) Suitless Bootless Space Jump (``n3->n1`` & ``n1->n1``).

    Works with Space Jump ONLY (NO Gravity, NO HiJump):
    - Climbs the left-shaft underwater staircase to the ``row 24`` edge ``(225, 363)``.
    - Executes :func:`execute_space_jump_water_bounce` across the ``y=309`` waterline,
      wall-kicks off the ``col 4`` wall ``(x=64)`` into air, and Space Jumps straight up to ``n1``.
    """
    _ = (from_node, to_node)
    env = getattr(session, "env", None)
    if env is None or not hasattr(env, "em") or _deadline_exceeded(deadline):
        return False, 0, "no_env"
    st0 = _sync(session)
    if int(st0.room_id) != ROOM_EAST_CACTUS_ALLEY:
        return False, 0, "wrong_room"

    f0 = int(getattr(session, "frame", 0))
    snap0 = env.em.get_state()

    # If starting at top-left n1 (above water) and going n1->n1 (farm/dip & return),
    # or already underwater near n3 (x <= 280, y >= 315):
    if int(st0.samus_y) <= 220 and int(target_px[0]) <= 64 and int(target_px[1]) <= 180:
        # Already above water near n1 -> finish directly!
        if _finish_to_goal(
            session, target_px, start_room_id=ROOM_EAST_CACTUS_ALLEY, goal_kind=goal_kind,
            lock_color=lock_color, max_frames=220, deadline=deadline,
        ):
            return True, int(getattr(session, "frame", f0)) - f0, "east_cactus_n1_direct"

    # If underwater in the left shaft (n3 area, x <= 290, y >= 310), climb staircase to row 24 edge (224, 363)!
    if int(session.state.samus_x) <= 300 and int(session.state.samus_y) >= 310 and int(target_px[1]) <= 200:
        # Climb to row 24 step (cols 14..15, x=222..236, y=363) cleanly.
        for _ in range(220):
            st = session.state
            if int(st.samus_y) <= 368 and int(st.vertical_direction) == 0 and 218 <= int(st.samus_x) <= 238:
                break
            dx = "RIGHT" if int(st.samus_x) < 228 else "LEFT"
            _step(session, dx, "A", reason="eca_stair") if int(st.vertical_direction) in (0, 1) else _step(session, dx, reason="eca_stair_fall")
        # Walk carefully to left edge of row 24 step (x <= 225, clear of row 20 ceiling!).
        _step_for(
            session,
            24,
            "LEFT",
            stop=lambda: int(session.state.samus_x) <= 224 or int(session.state.vertical_direction) != 0,
            reason="eca_edge_align",
        )

        # Execute Suitless Bootless Space Jump Water Bounce + col 4 wall-kick -> aerial Space Jump to n1!
        ok_wb, _, wb_det = execute_space_jump_water_bounce(
            session,
            "LEFT",
            target_px=(80, 136),
            target_y=152,
            wall_escape_x=74,
            max_frames=440,
            deadline=deadline,
            jobs=jobs,
        )
        if not ok_wb:
            # Fallback: underwater beam climb with Space Jump + wall-kick out of water!
            st_b = _sync(session)
            _run_underwater_or_lava_beam(
                session,
                (80, 136),
                room_id=ROOM_EAST_CACTUS_ALLEY,
                goal_kind="region",
                max_frames=360,
                width=200,
                chunk=3,
                guide_override=((int(st_b.samus_x), int(st_b.samus_y)), (140, 310), (76, 285), (120, 210), (80, 136)),
                deadline=deadline,
                jobs=jobs,
            )

        if _finish_to_goal(
            session, target_px, start_room_id=ROOM_EAST_CACTUS_ALLEY, goal_kind=goal_kind,
            lock_color=lock_color, max_frames=280, deadline=deadline,
        ):
            return True, int(getattr(session, "frame", f0)) - f0, f"east_cactus_bootless_sj({wb_det})"

    _restore(session, snap0, f0)
    return False, 0, "east_cactus_alley_failed"


def solve_west_sand_pit(
    session: Any,
    target_px: tuple[int, int],
    *,
    from_node: int | None = None,
    to_node: int | None = None,
    goal_kind: str = "item",
    lock_color: str | None = None,
    item_plm_slot: int | None = None,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """West Sand Pit (``0xD4EF``): Sand navigation (``canPlayInSand``) & Right Item Turn Around (``n6->n4``)."""
    _ = from_node
    env = getattr(session, "env", None)
    if env is None or not hasattr(env, "em") or _deadline_exceeded(deadline):
        return False, 0, "no_env"
    st0 = _sync(session)
    if int(st0.room_id) != ROOM_WEST_SAND_PIT:
        return False, 0, "wrong_room"

    f0 = int(getattr(session, "frame", 0))
    snap0 = env.em.get_state()
    item_base = _capture_item_base(session, ROOM_WEST_SAND_PIT, item_plm_slot) if goal_kind == "item" else None
    want_right_item = (to_node == 4) or (goal_kind == "item" and int(target_px[0]) >= 200 and int(target_px[1]) <= 96)

    # Case A: Already in upper n6 morph corridor (row 5, y <= 102, 160 <= x <= 240) -> direct turnaround!
    if want_right_item and int(st0.samus_y) <= 104 and 156 <= int(st0.samus_x) <= 244:
        return execute_sand_turnaround_pickup(
            session, target_px, item_plm_slot=item_plm_slot, deadline=deadline, jobs=jobs,
        )

    # Case B: Starting from n1 sandfall (or lower sand pit) -> escape sand, climb rock maze to n6, collect n4!
    if int(session.state.samus_x) >= 340 and int(session.state.samus_y) < 425:
        _step_for(
            session,
            190,
            "LEFT",
            stop=lambda: int(session.state.samus_y) >= 420 or int(session.state.samus_x) <= 325,
            reason="wsp_drop_sandfall",
        )

    # Escape sand floor cleanly (canPlayInSand: jump on sand contact without sinking).
    if int(session.state.samus_y) >= 360:
        for tick in range(160):
            st = session.state
            if int(st.samus_y) <= 345 and 270 <= int(st.samus_x) <= 336:
                break
            dx = "LEFT" if int(st.samus_x) > 304 else ("RIGHT" if int(st.samus_x) < 288 else "")
            keys = ([dx] if dx else []) + (["A"] if (tick % 14 < 10) else [])
            _step(session, *keys, reason="wsp_sand_escape")

    # Climb through rock maze waypoints (breaking 2x2 S=V= shot blocks at (296, 232) and (104, 152)).
    waypoints: tuple[tuple[int, int, bool], ...] = (
        (296, 272, True),
        (296, 200, False),
        (104, 192, True),
        (104, 134, False),
        (184, 134, False),
    )
    for wx, wy, shoot_up in waypoints:
        if _deadline_exceeded(deadline):
            break
        r_wp = reactive_nav.run_reactive_nav(
            session, (wx, wy), goal_kind="region", goal_radius_px=20.0,
            max_frames=420, stall_frames=140, restore_on_fail=False, deadline=deadline,
        )
        if not r_wp.reached and math.hypot(int(session.state.samus_x) - wx, int(session.state.samus_y) - wy) > 36.0:
            _run_underwater_or_lava_beam(
                session, (wx, wy), room_id=ROOM_WEST_SAND_PIT, goal_kind="region",
                max_frames=260, width=120, include_shoot=shoot_up, deadline=deadline, jobs=jobs,
            )
        if shoot_up:
            skills.ensure_weapon_selected(session, 0, max_frames=20)
            for tick in range(20):
                _step(session, "UP", "X", reason="wsp_shoot_block") if tick % 5 < 2 else _step(session, "UP", reason="wsp_shoot_gap")

    if want_right_item:
        # Align directly below col 11 chute (x=184, y=123..137), stand up, and mid-air morph into row 5!
        for _ in range(45):
            st = session.state
            if abs(int(st.samus_x) - 184) <= 2 and int(st.vertical_direction) == 0:
                break
            _step(session, "RIGHT" if int(st.samus_x) < 184 else "LEFT", reason="wsp_align_col11")
        _stand_up_clean(session, max_frames=20)
        chute_snap = env.em.get_state()
        chute_f = int(getattr(session, "frame", f0))
        entered_row5 = False
        for jf in (4, 5, 6, 7, 8, 9, 10, 12, 14):
            if _deadline_exceeded(deadline):
                break
            _restore(session, chute_snap, chute_f)
            _step_for(session, jf, "A", reason="wsp_chute_jump")
            _step(session, "DOWN", "A", reason="wsp_chute_m1")
            _step(session, "A", reason="wsp_chute_mgap")
            _step(session, "DOWN", "A", reason="wsp_chute_m2")
            for _ in range(45):
                st = _step(session, "RIGHT", "B", reason="wsp_chute_enter")
                if int(st.samus_x) >= 198 and int(st.samus_y) <= 95:
                    entered_row5 = True
                    break
            if entered_row5:
                break
        if entered_row5:
            ok_p, _, p_det = execute_sand_turnaround_pickup(
                session, target_px, item_plm_slot=item_plm_slot, deadline=deadline, jobs=jobs,
            )
            if ok_p:
                return True, int(getattr(session, "frame", f0)) - f0, f"west_sand_pit({p_det})"

    if _finish_to_goal(
        session, target_px, start_room_id=ROOM_WEST_SAND_PIT, goal_kind=goal_kind,
        lock_color=lock_color, item_plm_slot=item_plm_slot, item_base=item_base,
        max_frames=360, deadline=deadline,
    ):
        return True, int(getattr(session, "frame", f0)) - f0, "west_sand_pit_ok"
    _restore(session, snap0, f0)
    return False, 0, "west_sand_pit_failed"


def solve_main_street_suitless(
    session: Any,
    target_px: tuple[int, int],
    *,
    from_node: int | None = None,
    to_node: int | None = None,
    goal_kind: str = "item",
    lock_color: str | None = None,
    item_plm_slot: int | None = None,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Main Street (``0xCFC9``) Suitless ``n5->n7`` Bootless Mid-Air Morph & underwater climbs."""
    env = getattr(session, "env", None)
    if env is None or not hasattr(env, "em") or _deadline_exceeded(deadline):
        return False, 0, "no_env"
    st0 = _sync(session)
    if int(st0.room_id) != ROOM_MAIN_STREET:
        return False, 0, "wrong_room"

    # Special Hard Notable / Suitless Morph Tunnel: n5 (728, 651) -> n7 (360, 648)!
    is_n5_n7 = (from_node == 5 and to_node == 7) or (
        goal_kind == "item"
        and int(st0.samus_x) >= 460
        and 600 <= int(st0.samus_y) <= 680
        and 300 <= int(target_px[0]) <= 420
        and 600 <= int(target_px[1]) <= 680
    )
    if not is_n5_n7:
        return climb_suitless_water(
            session, target_px, goal_kind=goal_kind, lock_color=lock_color,
            item_plm_slot=item_plm_slot, deadline=deadline, jobs=jobs,
        )

    if not (int(st0.equipped_items) & ram.MORPH_BALL_MASK):
        return False, 0, "no_morph"

    f0 = int(getattr(session, "frame", 0))
    snap0 = env.em.get_state()
    item_base = _capture_item_base(session, ROOM_MAIN_STREET, item_plm_slot)

    # Temporarily disable HiJump when suitless because HiJump bonks the row 38 ceiling
    # before mid-air morph completes!
    disabled_hj = False
    if not (int(st0.equipped_items) & ram.GRAVITY_MASK):
        if int(st0.equipped_items) & ram.HI_JUMP_MASK:
            ok_off, _ = toggle_equipment_via_pause(session, ram.HI_JUMP_MASK, False, deadline=deadline)
            disabled_hj = ok_off

    try:
        # 1. Morph and roll left through row 41 tunnel.
        #    - If PB >= 1: roll to col 29 (x<=472) and drop 1 PB to vaporize all enemies (0 damage!).
        #    - If no PB and low HP (<=130, e.g. 99 HP morph loadout): wait safely at x=504 (east of
        #      col 29) until the Yard (0xD77F) exits r39 and drops past col 29, bombing it if Bombs on!
        skills._morph_down(session, max_frames=40)
        has_pb = int(session.state.power_bombs) >= 1
        has_bombs = bool(int(session.state.equipped_items) & ram.BOMBS_MASK)
        if not has_pb and int(session.state.health) <= 130:
            _step_for(
                session,
                320,
                "LEFT",
                "B",
                stop=lambda: int(session.state.samus_x) <= 504 or int(session.state.health) <= 0 or _deadline_exceeded(deadline),
                reason="ms_n5_wait_pos",
            )
            for f in range(520):
                if _deadline_exceeded(deadline) or int(session.state.health) <= 0:
                    break
                y_pos: tuple[int, int] | None = None
                for i in range(16):
                    base = 0x0F78 + i * 0x40
                    if _read_u16(env, base) == 0xD77F and _read_u16(env, base + 0x14) > 0:
                        ex = _read_u16(env, base + 2)
                        ey = _read_u16(env, base + 6)
                        if 340 <= ex <= 540 and 580 <= ey <= 680:
                            y_pos = (ex, ey)
                            break
                if y_pos is None or (y_pos[0] >= 480 and y_pos[1] >= 652):
                    break
                if has_bombs and y_pos[0] >= 460 and y_pos[1] >= 645 and f % 28 == 0:
                    _step(session, "X", reason="ms_n5_bomb_yard")
                else:
                    _step(session, reason="ms_n5_wait_yard")

        _step_for(
            session,
            360,
            "LEFT",
            "B",
            stop=lambda: int(session.state.samus_x) <= 472 or int(session.state.health) <= 0 or _deadline_exceeded(deadline),
            reason="ms_n5_roll",
        )
        if int(session.state.samus_x) > 480:
            _restore(session, snap0, f0)
            return False, 0, "ms_n5_blocked"

        if has_pb and int(session.state.power_bombs) >= 1:
            skills.ensure_weapon_selected(session, 3, max_frames=24)
            _step(session, "X", reason="ms_n5_pb_clear")
            _step_for(session, 110, stop=lambda: int(session.state.health) <= 0 or _deadline_exceeded(deadline), reason="ms_n5_pb_wait")

        # 2. Enter row 39 morph tunnel at col 29:
        #    - With SpringBall: a single full-hold underwater SpringBall bounce (A 20f -> LEFT+A 80f)
        #      clears the r40 lip cleanly without standing up (works even at 28 HP!).
        #    - Without SpringBall (or fallback): exact Suitless Bootless Mid-Air Morph at col 29.
        entered = False
        if int(session.state.equipped_items) & ram.SPRING_BALL_MASK:
            sb_snap = env.em.get_state()
            sb_f = int(getattr(session, "frame", f0))
            for tick in range(110):
                if _deadline_exceeded(deadline) or int(session.state.health) <= 0:
                    break
                st = _step(session, "A", reason="ms_n5_spring_up") if tick < 20 else _step(session, "LEFT", "A", reason="ms_n5_spring_in")
                if int(st.samus_y) <= 638 and _is_morphed(st) and int(st.samus_x) <= 462:
                    entered = True
                    break
            if not entered:
                _restore(session, sb_snap, sb_f)

        if not entered:
            _stand_up_clean(session, max_frames=30)
            col_snap = env.em.get_state()
            col_f = int(getattr(session, "frame", f0))
            for jf in (7, 6, 8, 5, 9, 10, 12):
                if _deadline_exceeded(deadline):
                    break
                _restore(session, col_snap, col_f)
                _step_for(session, jf, "A", reason="ms_n5_jump")
                _step(session, "DOWN", "A", reason="ms_n5_m1")
                _step(session, "A", reason="ms_n5_mgap")
                _step(session, "DOWN", "A", reason="ms_n5_m2")
                for _ in range(52):
                    st = _step(session, "LEFT", "B", reason="ms_n5_enter_r39")
                    if int(st.samus_y) <= 636 and _is_morphed(st) and int(st.samus_x) <= 467:
                        entered = True
                        break
                if entered:
                    break
        if not entered:
            _restore(session, snap0, f0)
            return False, 0, "ms_n5_midair_morph_failed"

        # 3. Roll left through row 39 and drop straight onto item n7 (360, 648)!
        collected = False
        for _ in range(380):
            if _deadline_exceeded(deadline) or int(session.state.health) <= 0:
                break
            st = _step(session, "LEFT", "B", reason="ms_n5_roll_to_item")
            if item_base is not None and _item_collected(session, item_base):
                collected = True
                break
            if item_base is None and math.hypot(int(st.samus_x) - target_px[0], int(st.samus_y) - target_px[1]) <= 18.0:
                collected = True
                break

        if collected and disabled_hj and int(session.state.health) > 0:
            _dismiss_item_fanfare(session, max_frames=380, deadline=deadline)
            toggle_equipment_via_pause(session, ram.HI_JUMP_MASK, True, deadline=deadline)
            disabled_hj = False

        if collected:
            return True, int(getattr(session, "frame", f0)) - f0, "main_street_n5_n7_suitless_ok"
    except Exception:
        pass

    _restore(session, snap0, f0)
    return False, 0, "main_street_n5_n7_failed"


def solve_crab_shaft_suitless(
    session: Any,
    target_px: tuple[int, int],
    *,
    from_node: int | None = None,
    to_node: int | None = None,
    goal_kind: str = "door",
    lock_color: str | None = None,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Crab Shaft (``0xD1A3``) ``n1->n3`` Suitless HiJump 400px Wall-Jump Climb (ZERO Gravity Suit!).

    Matches ``sm-json-data`` Hard notable ``1->4 [Suitless Walljump Climb with HiJump]``:
    1. Clears the single Sciser descending ``col 6`` (read-only WRAM enemy tracking, 0 RAM writes).
    2. Enters the 2-tile ``cols 4..5`` chimney (``x=64..96``) spinning RIGHT and executes
       consecutive suitless HiJump wall-kicks (``2f away -> away+A``, ~+4.2px/kick) from
       ``y=575`` all the way to ``r12`` (``y=171``) with zero damage taken!
    3. HiJumps from ``r12`` (``106, 171``) onto ``r07`` (``128, 91``), opens ceiling door ``n3``, and exits!
    """
    _ = (from_node, to_node, jobs)
    env = getattr(session, "env", None)
    if env is None or not hasattr(env, "em") or _deadline_exceeded(deadline):
        return False, 0, "no_env"
    st0 = _sync(session)
    if int(st0.room_id) != ROOM_CRAB_SHAFT or not (int(st0.equipped_items) & ram.HI_JUMP_MASK):
        return False, 0, "precondition_unmet"
    if int(st0.samus_y) < 580 or int(st0.samus_y) > 680 or int(target_px[1]) > 180:
        return False, 0, "not_crab_shaft_n1_to_top"

    f0 = int(getattr(session, "frame", 0))
    snap0 = env.em.get_state()

    # 1. Clear the single Sciser crawling down col 6 (x~88..108) before entering the chimney.
    skills.ensure_weapon_selected(session, 0, max_frames=20)
    _step_for(
        session,
        65,
        "RIGHT",
        stop=lambda: int(session.state.samus_x) >= 62 or _deadline_exceeded(deadline),
        reason="cs_hunt_pos",
    )
    _step_for(
        session,
        30,
        stop=lambda: int(session.state.pose) in _STANDING_POSES and int(session.state.velocity_x) == 0,
        reason="cs_hunt_rest",
    )
    for tick in range(520):
        if _deadline_exceeded(deadline) or int(session.state.health) <= 0:
            break
        # Read-only enemy slot inspection for the col 6 Sciser (slot 3, or any enemy in x=64..116, y=160..660).
        target_ex: int | None = None
        for i in range(16):
            eid = _read_u16(env, 0x0F78 + i * 0x40)
            if not eid:
                continue
            ehp = _read_u16(env, 0x0F8C + i * 0x40)
            ex = _read_u16(env, 0x0F7A + i * 0x40)
            ey = _read_u16(env, 0x0F7E + i * 0x40)
            if ehp > 0 and 60 <= ex <= 116 and 160 <= ey <= 660:
                target_ex = ex
                break
        if target_ex is None:
            break
        if abs(int(session.state.samus_x) - target_ex) > 8:
            _step(session, "RIGHT" if int(session.state.samus_x) < target_ex else "LEFT", reason="cs_hunt_track")
        elif tick % 6 < 2:
            _step(session, "UP", "X", reason="cs_hunt_shoot")
        else:
            _step(session, "UP", reason="cs_hunt_aim")

    # 2. Align to x=46..54, then spin-jump RIGHT+A cleanly into cols 4..5 chimney (x=91, y<=575).
    for _ in range(150):
        st = session.state
        if 46 <= int(st.samus_x) <= 54 or _deadline_exceeded(deadline):
            break
        _step(session, "LEFT" if int(st.samus_x) > 50 else "RIGHT", reason="cs_align_entry")
    _step_for(
        session,
        32,
        stop=lambda: int(session.state.pose) in _STANDING_POSES and int(session.state.velocity_x) == 0,
        reason="cs_align_rest",
    )
    _step_for(session, 50, "RIGHT", stop=lambda: int(session.state.samus_x) >= 52, reason="cs_spin_walk")
    _step_for(session, 3, "RIGHT", reason="cs_spin_walk2")
    entered = False
    for _ in range(75):
        st = _step(session, "RIGHT", "A", reason="cs_enter_chimney")
        if int(st.samus_y) <= 575 and int(st.samus_x) >= 88 and int(st.pose) in (0x19, 0x1A):
            entered = True
            break
    if not entered:
        _restore(session, snap0, f0)
        return False, 0, "crab_shaft_chimney_entry_failed"

    # 3. Consecutive underwater suitless HiJump wall-kicks up cols 4..5 (x=69 <-> x=91) to r12 (y<=172)!
    cur_dir = "RIGHT"
    for _ in range(160):
        st = session.state
        if int(st.samus_y) <= 172 or int(st.health) <= 0 or int(st.vertical_direction) == 0 or _deadline_exceeded(deadline):
            break
        opp = "LEFT" if cur_dir == "RIGHT" else "RIGHT"
        _step(session, opp, reason="cs_wj_turn1")
        _step(session, opp, reason="cs_wj_turn2")
        _step(session, opp, "A", reason="cs_wj_kick")
        cur_dir = opp
        for t in range(32):
            st = _step(session, cur_dir, "A", reason="cs_wj_cross")
            if int(st.samus_y) <= 172 or int(st.vertical_direction) == 0:
                break
            if cur_dir == "LEFT" and int(st.samus_x) <= 70 and t >= 12:
                break
            if cur_dir == "RIGHT" and int(st.samus_x) >= 90 and t >= 12:
                break

    if int(session.state.samus_y) > 180:
        _restore(session, snap0, f0)
        return False, 0, f"crab_shaft_wj_short:y={session.state.samus_y}"

    # 4. Land cleanly on r12 (106, 171), HiJump onto r07 (128, 91), open n3 ceiling door, and exit!
    for _ in range(60):
        st = session.state
        if int(st.vertical_direction) == 0 and int(st.samus_y) <= 180:
            break
        _step(session, "RIGHT" if int(st.samus_x) < 108 else "LEFT", reason="cs_land_r12")
    _step_for(
        session,
        35,
        stop=lambda: int(session.state.pose) in _STANDING_POSES and int(session.state.velocity_x) == 0,
        reason="cs_r12_rest",
    )
    steered = False
    for f in range(135):
        st = session.state
        if int(st.samus_y) <= 92:
            steered = True
        if steered and int(st.samus_x) < 128:
            _step(session, "RIGHT", "A", reason="cs_r07_steer")
        else:
            _step(session, "A", reason="cs_r07_jump")
        if f > 40 and int(st.vertical_direction) == 0 and int(st.samus_y) <= 100:
            break

    if int(session.state.samus_y) <= 104:
        # Open blue ceiling door cap C:43 (or locked door via _finish_to_goal) and jump out n3!
        is_blue = not lock_color or lock_color.strip().lower() in ("blue", "open", "beam", "")
        if is_blue:
            for tick in range(30):
                _step(session, "UP", "X", reason="cs_open_n3") if tick % 6 < 2 else _step(session, "UP", reason="cs_aim_n3")
            for _ in range(130):
                st = session.state
                if int(st.room_id) != ROOM_CRAB_SHAFT or int(st.door_transition) != 0:
                    break
                dx = "RIGHT" if int(st.samus_x) < 130 else ("LEFT" if int(st.samus_x) > 140 else "")
                ks = [k for k in (dx, "A") if k]
                _step(session, *ks, reason="cs_exit_n3")
            if int(session.state.room_id) != ROOM_CRAB_SHAFT or int(session.state.door_transition) != 0:
                ok_d, _ = skills._wait_door_transition(session, ROOM_CRAB_SHAFT, deadline=deadline)
                if ok_d:
                    return True, int(getattr(session, "frame", f0)) - f0, "crab_shaft_suitless_wj_ok"

    if _finish_to_goal(
        session, target_px, start_room_id=ROOM_CRAB_SHAFT, goal_kind=goal_kind,
        lock_color=lock_color, max_frames=320, deadline=deadline,
    ):
        return True, int(getattr(session, "frame", f0)) - f0, "crab_shaft_suitless_ok"
    _restore(session, snap0, f0)
    return False, 0, "crab_shaft_suitless_failed"


def climb_suitless_water(
    session: Any,
    target_px: tuple[int, int],
    *,
    goal_kind: str = "door",
    lock_color: str | None = None,
    item_plm_slot: int | None = None,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Generalized Suitless Maridia climb & crossing solver.

    Handles Main Street, Mt. Everest, Crab Shaft, Fish Tank, and general submerged
    rooms via:
    1. Gravity Jump when Gravity is collected and target is much higher underwater.
    2. Space Jump Water Bounce when near a water surface with Space Jump (suitless).
    3. Multi-leg fastcore underwater beam climb with wall-jump & footing rules.
    ZERO RAM writes.
    """
    env = getattr(session, "env", None)
    if env is None or not hasattr(env, "em") or _deadline_exceeded(deadline):
        return False, 0, "no_env"
    st0 = _sync(session)
    room_id = int(st0.room_id)
    f0 = int(getattr(session, "frame", 0))
    snap0 = env.em.get_state()
    item_base = _capture_item_base(session, room_id, item_plm_slot) if goal_kind == "item" else None

    try:
        cd = ram.read_room_clipdata(env)
        water_y, _, _ = _read_liquid_info(env, cd.height)
    except Exception:
        cd = None
        water_y = None

    dy_up = int(st0.samus_y) - int(target_px[1])
    has_grav = bool(int(st0.collected_items) & ram.GRAVITY_MASK)
    has_sj = bool(int(st0.equipped_items) & ram.SPACE_JUMP_MASK)
    has_sb = bool(int(st0.collected_items) & ram.SPRING_BALL_MASK) and bool(int(st0.equipped_items) & ram.MORPH_BALL_MASK)

    # Strategy 1: Gravity Jump when target is far above (>160px) OR crossing Fish Tank over central pillar!
    is_fish_tank_n1_cross = (
        room_id == ROOM_FISH_TANK
        and has_grav
        and int(st0.samus_x) <= 220
        and int(st0.samus_y) >= 540
        and (int(target_px[1]) <= 200 or int(target_px[0]) >= 400)
    )
    if is_fish_tank_n1_cross:
        # Walk clear of n1 door overhang (x>=132) -> Gravity Jump onto n5 (216, 102) -> finish to n2/n3/n4!
        _step_for(session, 65, "RIGHT", stop=lambda: int(session.state.samus_x) >= 132, reason="ft_gj_clear")
        ok_gj, _, gj_det = execute_gravity_jump(
            session,
            "UP",
            target_px=(216, 115),
            reequip_gravity=True,
            stop_pred=lambda s: int(s.samus_x) >= 196 and int(s.samus_y) <= 130 and int(s.vertical_direction) == 0,
            deadline=deadline,
            jobs=jobs,
        )
        if ok_gj:
            reactive_nav.run_reactive_nav(
                session, (216, 102), goal_kind="region", goal_radius_px=24.0,
                max_frames=260, stall_frames=120, restore_on_fail=False, deadline=deadline,
            )
            if _finish_to_goal(
                session, target_px, start_room_id=room_id, goal_kind=goal_kind,
                lock_color=lock_color, item_plm_slot=item_plm_slot, item_base=item_base,
                max_frames=900, deadline=deadline,
            ):
                return True, int(getattr(session, "frame", f0)) - f0, f"fish_tank_gjump({gj_det})"
        _restore(session, snap0, f0)

    if has_grav and water_y is not None and int(st0.samus_y) > water_y and dy_up >= 160:
        # If currently under a low door alcove ceiling (e.g. Fish Tank n1 -> n4), walk out
        # horizontally toward the open vertical column before launching the Gravity Jump!
        if cd is not None and abs(int(target_px[0]) - int(st0.samus_x)) >= 48:
            sx_t = max(0, min(cd.width - 1, int(st0.samus_x) // 16))
            sy_t = max(0, min(cd.height - 1, int(st0.samus_y) // 16))
            overhead_blocked = any(
                int(cd.clip[max(0, sy_t - dy_t), sx_t]) in (0x8, 0xF) for dy_t in range(2, 6)
            )
            if overhead_blocked:
                walk_dir = "RIGHT" if int(target_px[0]) > int(st0.samus_x) else "LEFT"
                _step_for(
                    session,
                    90,
                    walk_dir,
                    stop=lambda: abs(int(session.state.samus_x) - int(target_px[0])) <= 18
                    or int(session.state.room_id) != room_id,
                    reason="gjump_clear_overhang",
                )
        gdir = "RIGHT" if int(target_px[0]) > int(session.state.samus_x) + 48 else (
            "LEFT" if int(target_px[0]) < int(st0.samus_x) - 48 else "UP"
        )
        ok_gj, _, gj_det = execute_gravity_jump(
            session, gdir, target_px=target_px, reequip_gravity=True, deadline=deadline, jobs=jobs,
        )
        if ok_gj and _finish_to_goal(
            session, target_px, start_room_id=room_id, goal_kind=goal_kind,
            lock_color=lock_color, item_plm_slot=item_plm_slot, item_base=item_base,
            max_frames=420, deadline=deadline,
        ):
            return True, int(getattr(session, "frame", f0)) - f0, f"suitless_water({gj_det})"
        _restore(session, snap0, f0)

    # Strategy 1b: Suitless Mid-Air Spring Ball Jump when SpringBall+Morph available (no Gravity!).
    if not has_grav and has_sb and water_y is not None and int(st0.samus_y) > water_y and dy_up >= 120:
        sdir = "RIGHT" if int(target_px[0]) > int(st0.samus_x) + 24 else (
            "LEFT" if int(target_px[0]) < int(st0.samus_x) - 24 else ""
        )
        ok_sb, _, sb_det = execute_midair_spring_ball_jump(
            session, double=False, steer_dir=sdir, target_px=target_px, j1_frames=10, delay_a_fadein=20,
            deadline=deadline, jobs=jobs,
        )
        if ok_sb:
            _stand_up_clean(session, max_frames=18)
            if _finish_to_goal(
                session, target_px, start_room_id=room_id, goal_kind=goal_kind,
                lock_color=lock_color, item_plm_slot=item_plm_slot, item_base=item_base,
                max_frames=420, deadline=deadline,
            ):
                return True, int(getattr(session, "frame", f0)) - f0, f"suitless_water({sb_det})"
        _restore(session, snap0, f0)

    # Strategy 2: Space Jump Water Bounce when suitless & crossing water surface upward.
    if (
        not (int(st0.equipped_items) & ram.GRAVITY_MASK)
        and has_sj
        and water_y is not None
        and int(st0.samus_y) >= water_y - 10
        and int(target_px[1]) <= water_y - 16
    ):
        bdir = "RIGHT" if int(target_px[0]) >= int(st0.samus_x) else "LEFT"
        ok_wb, _, wb_det = execute_space_jump_water_bounce(
            session, bdir, target_px=target_px, target_y=int(target_px[1]) + 16, deadline=deadline, jobs=jobs,
        )
        if ok_wb and _finish_to_goal(
            session, target_px, start_room_id=room_id, goal_kind=goal_kind,
            lock_color=lock_color, item_plm_slot=item_plm_slot, item_base=item_base,
            max_frames=360, deadline=deadline,
        ):
            return True, int(getattr(session, "frame", f0)) - f0, f"suitless_water({wb_det})"
        _restore(session, snap0, f0)

    # Strategy 3: Try reactive_nav first for fast gentle suitless crossings, then multi-leg
    # underwater fastcore beam climb (180px legs, 420f budget for ~0.8 px/f suitless speed!).
    r_fast = reactive_nav.run_reactive_nav(
        session, target_px, goal_kind=goal_kind, lock_color=lock_color,
        item_plm_slot=item_plm_slot, max_frames=900, stall_frames=180,
        restore_on_fail=False, capture_best_snapshot=True, deadline=deadline,
    )
    st_rf = _sync(session)
    if int(st_rf.health) > 0 and (
        (goal_kind == "door" and int(st_rf.room_id) != room_id)
        or (goal_kind == "item" and item_base is not None and _item_collected(session, item_base))
        or r_fast.reached
    ):
        if _finish_to_goal(
            session, target_px, start_room_id=room_id, goal_kind=goal_kind,
            lock_color=lock_color, item_plm_slot=item_plm_slot, item_base=item_base,
            max_frames=240, deadline=deadline,
        ):
            return True, int(getattr(session, "frame", f0)) - f0, "suitless_water_reactive_ok"
    if r_fast.best_snapshot is not None:
        _restore(session, r_fast.best_snapshot, f0 + int(r_fast.best_actions_prefix_len))
    else:
        _restore(session, snap0, f0)

    st_cur0 = _sync(session)
    guide = _read_beam_guide(env, (int(st_cur0.samus_x), int(st_cur0.samus_y)), target_px, clipdata=cd)
    leg_len = 120.0 if (dy_up >= 200 and not has_grav) else 180.0
    legs: list[list[tuple[int, int]]] = []
    cur_leg: list[tuple[int, int]] = [guide[0]]
    acc = 0.0
    for pt in guide[1:]:
        acc += math.hypot(pt[0] - cur_leg[-1][0], pt[1] - cur_leg[-1][1])
        cur_leg.append(pt)
        if acc >= leg_len:
            legs.append(cur_leg)
            cur_leg = [pt]
            acc = 0.0
    if len(cur_leg) >= 2 or not legs:
        legs.append(cur_leg)

    for idx, leg_pts in enumerate(legs):
        if _deadline_exceeded(deadline):
            break
        is_last = idx == len(legs) - 1
        leg_goal = goal_kind if (is_last and goal_kind == "door") else "region"
        leg_target = target_px if is_last else leg_pts[-1]
        st_cur = _sync(session)
        leg_guide = [(int(st_cur.samus_x), int(st_cur.samus_y)), *leg_pts[1:]]
        ok_leg = _run_underwater_or_lava_beam(
            session,
            leg_target,
            room_id=room_id,
            goal_kind=leg_goal,
            max_frames=360 if leg_len <= 130.0 else 420,
            width=160,
            chunk=3,
            include_shoot=is_last,
            include_morph=bool(int(st_cur.equipped_items) & ram.MORPH_BALL_MASK),
            footing_rules=False,
            guide_override=leg_guide,
            deadline=deadline,
            jobs=jobs,
        )
        if not ok_leg and not is_last:
            reactive_nav.run_reactive_nav(
                session, leg_target, goal_kind="region", goal_radius_px=32.0,
                max_frames=360, stall_frames=120, restore_on_fail=False, deadline=deadline,
            )
        if goal_kind == "door" and int(session.state.room_id) != room_id:
            break

    if _finish_to_goal(
        session, target_px, start_room_id=room_id, goal_kind=goal_kind,
        lock_color=lock_color, item_plm_slot=item_plm_slot, item_base=item_base,
        max_frames=360, deadline=deadline,
    ):
        return True, int(getattr(session, "frame", f0)) - f0, "suitless_water_beam_ok"

    _restore(session, snap0, f0)
    return False, 0, "suitless_water_failed"


def execute_suitless_lava_dive(
    session: Any,
    target_px: tuple[int, int],
    *,
    from_node: int | None = None,
    to_node: int | None = None,
    lock_color: str | None = None,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Suitless Lower/Upper Norfair Lava/Acid Dive solver (``canSuitlessLavaDive``).

    Navigates Lava Dive Room (``0xAF14``), Amphitheatre (``0xB4E5``), Spiky Platforms
    Tunnel (``0xAE07``), Pillar Room (``0xB457``), Plowerhouse Room (``0xB482``), etc.
    without Gravity Suit while minimizing lava/acid damage ticks. ZERO RAM writes.
    """
    _ = (from_node, to_node)
    env = getattr(session, "env", None)
    if env is None or not hasattr(env, "em") or _deadline_exceeded(deadline):
        return False, 0, "no_env"
    st0 = _sync(session)
    room_id = int(st0.room_id)
    f0 = int(getattr(session, "frame", 0))
    snap0 = env.em.get_state()

    try:
        cd = ram.read_room_clipdata(env)
        _, haz_y, fx_kind = _read_liquid_info(env, cd.height)
    except Exception:
        cd = None
        haz_y, fx_kind = None, 0

    if room_id not in _LAVA_DIVE_ROOMS and haz_y is None:
        return False, 0, "not_lava_or_acid_room"

    # Special optimized path for Lava Dive Room (0xAF14) n2 (right, 984,139) -> n1 (left, 8,136)!
    if room_id == ROOM_LAVA_DIVE and int(st0.samus_x) >= 600 and int(target_px[0]) <= 120:
        has_grav_coll = bool(int(st0.collected_items) & ram.GRAVITY_MASK)
        has_sb_suitless = (
            not has_grav_coll
            and bool(int(st0.collected_items) & ram.SPRING_BALL_MASK)
            and bool(int(st0.equipped_items) & ram.MORPH_BALL_MASK)
        )
        # Pre-disable Spring Ball cleanly on dry ground (0 lava damage during menu!) if using Double SBJ.
        if has_sb_suitless and (int(st0.equipped_items) & ram.SPRING_BALL_MASK):
            toggle_equipment_via_pause(session, ram.SPRING_BALL_MASK, False, deadline=deadline)

        # 1. Drop briskly down right chute into lava and cross left under central pillar to open shaft
        #    floor (x <= 478, y <= 654 on the r42 step, clear of both central pillar & r12 overhang!).
        for tick in range(440):
            st = session.state
            if int(st.room_id) != ROOM_LAVA_DIVE or int(st.health) <= 10 or _deadline_exceeded(deadline):
                break
            if int(st.samus_x) <= 478 and int(st.samus_y) >= 580 and int(st.vertical_direction) == 0:
                break
            if int(st.samus_y) < 190:
                _step(session, "LEFT", "B", reason="ld_drop_entry")
            elif int(st.samus_y) >= 370 and int(st.samus_x) > 525:
                _step(session, "LEFT", "B", "A", reason="ld_underpass") if (tick % 12 < 8) else _step(session, "LEFT", "B", reason="ld_underpass_rel")
            else:
                _step(session, "LEFT", reason="ld_sink_left")

        if int(session.state.health) <= 10:
            _restore(session, snap0, f0)
            return False, 0, "lava_dive_low_hp"

        # 2A. Gravity collected -> exact 500px Gravity Jump right out of the lava shaft!
        if has_grav_coll:
            ok_gj, _, gj_det = execute_gravity_jump(
                session,
                "LEFT",
                target_px=(356, 156),
                reequip_gravity=True,
                stop_pred=lambda s: int(s.samus_x) <= 384 and int(s.samus_y) <= 174,
                deadline=deadline,
                jobs=jobs,
            )
            if ok_gj and _finish_to_goal(
                session, target_px, start_room_id=ROOM_LAVA_DIVE, goal_kind="door",
                lock_color=lock_color, max_frames=360, deadline=deadline,
            ):
                return True, int(getattr(session, "frame", f0)) - f0, f"lava_dive_gjump({gj_det})"

        # 2B. 100% Suitless (NO Gravity!) Double Mid-Air Spring Ball Jump (h_doubleSpringBallJumpWithHiJump):
        #     Verified +532px ascent (y=651 -> 119 -> lands on r12 ledge at (212, 163) with ~444 HP)!
        if has_sb_suitless:
            ok_sbj, _, sbj_det = execute_midair_spring_ball_jump(
                session,
                double=True,
                steer_dir="LEFT",
                target_px=(340, 164),
                j1_frames=14,
                delay_a_fadein=24,
                hold_rise_frames=190,
                stop_pred=lambda s: int(s.samus_x) <= 368 and int(s.samus_y) <= 186,
                deadline=deadline,
                jobs=jobs,
            )
            if ok_sbj and int(session.state.samus_y) <= 192 and int(session.state.samus_x) <= 386:
                _stand_up_clean(session, max_frames=20)
                if _finish_to_goal(
                    session, target_px, start_room_id=ROOM_LAVA_DIVE, goal_kind="door",
                    lock_color=lock_color, max_frames=360, deadline=deadline,
                ):
                    return True, int(getattr(session, "frame", f0)) - f0, f"lava_dive_suitless_sbj({sbj_det})"

        # 3. Fallback: suitless multi-leg beam climb up the left lava shaft!
        lava_legs: list[tuple[int, int]] = []
        if int(session.state.samus_y) > 490:
            lava_legs.append((448, 460))
        if int(session.state.samus_y) > 330:
            lava_legs.append((424, 300))
        lava_legs.append((356, 156))

        ok_up = False
        for l_idx, (lx, ly) in enumerate(lava_legs):
            if _deadline_exceeded(deadline) or int(session.state.health) <= 10:
                break
            st_u = _sync(session)
            if int(st_u.samus_y) <= ly + 16 and abs(int(st_u.samus_x) - lx) <= 40:
                ok_up = True
                continue
            mid_x = (int(st_u.samus_x) + lx) // 2
            mid_y = (int(st_u.samus_y) + ly) // 2
            ok_leg = _run_underwater_or_lava_beam(
                session,
                (lx, ly),
                room_id=ROOM_LAVA_DIVE,
                goal_kind="region",
                max_frames=340,
                width=180,
                chunk=3,
                energy_weight=1.5,
                max_damage=max(1, int(st_u.health) - 10),
                footing_rules=False,
                guide_override=((int(st_u.samus_x), int(st_u.samus_y)), (mid_x, mid_y), (lx, ly)),
                deadline=deadline,
                jobs=jobs,
            )
            ok_up = ok_leg if l_idx == len(lava_legs) - 1 else ok_up
        if (ok_up or int(session.state.samus_y) <= 190) and _finish_to_goal(
            session, target_px, start_room_id=ROOM_LAVA_DIVE, goal_kind="door",
            lock_color=lock_color, max_frames=360, deadline=deadline,
        ):
            return True, int(getattr(session, "frame", f0)) - f0, "lava_dive_suitless_ok"
        _restore(session, snap0, f0)
        return False, 0, "lava_dive_climb_failed"

    # General Lava/Acid room (Spiky Platforms Tunnel, Pillar Room, Plowerhouse, Amphitheatre, Volcano):
    # Use low-damage-penalty beam search with invuln-timer watch along the clipdata BFS guide.
    guide = _read_beam_guide(env, (int(st0.samus_x), int(st0.samus_y)), target_px, clipdata=cd)
    # Split long horizontal rooms into <=360px segments so beam finds fast minimum-lava hops!
    legs: list[list[tuple[int, int]]] = []
    cur_leg: list[tuple[int, int]] = [guide[0]]
    acc = 0.0
    for pt in guide[1:]:
        acc += math.hypot(pt[0] - cur_leg[-1][0], pt[1] - cur_leg[-1][1])
        cur_leg.append(pt)
        if acc >= 320.0:
            legs.append(cur_leg)
            cur_leg = [pt]
            acc = 0.0
    if len(cur_leg) >= 2 or not legs:
        legs.append(cur_leg)

    for idx, leg_pts in enumerate(legs):
        if _deadline_exceeded(deadline):
            break
        is_last = idx == len(legs) - 1
        st_c = _sync(session)
        leg_guide = [(int(st_c.samus_x), int(st_c.samus_y)), *leg_pts[1:]]
        _run_underwater_or_lava_beam(
            session,
            target_px if is_last else leg_pts[-1],
            room_id=room_id,
            goal_kind="door" if is_last else "region",
            max_frames=320,
            width=160,
            chunk=3,
            include_shoot=is_last,
            energy_weight=2.0,
            max_damage=max(1, int(st_c.health) - 10),
            guide_override=leg_guide,
            deadline=deadline,
            jobs=jobs,
        )
        if int(session.state.room_id) != room_id:
            break

    if _finish_to_goal(
        session, target_px, start_room_id=room_id, goal_kind="door",
        lock_color=lock_color, max_frames=320, deadline=deadline,
    ):
        return True, int(getattr(session, "frame", f0)) - f0, f"suitless_lava_dive_ok:kind={fx_kind}"
    _restore(session, snap0, f0)
    return False, 0, "suitless_lava_dive_failed"


# ---------------------------------------------------------------------------
# Section 3b: High-Impact Hard Gym & M9 Room Notables
# ---------------------------------------------------------------------------


def _dismiss_item_fanfare(session: Any, *, max_frames: int = 380, deadline: float | None = None) -> None:
    """Wait out and dismiss an item-pickup message box so Pause menu is responsive."""
    env = getattr(session, "env", None)
    if env is None:
        return
    for f in range(max_frames):
        if _deadline_exceeded(deadline):
            break
        if f > 60 and f % 12 == 0:
            _step(session, "A", reason="item_fanfare_dismiss")
        else:
            _step(session, reason="item_fanfare_wait")
        if f > 30 and _read_u16(env, _ADDR_MESSAGE_BOX_INDEX, 0) == 0:
            break


def solve_pants_room_crossing(
    session: Any,
    target_px: tuple[int, int],
    *,
    from_node: int | None = None,
    to_node: int | None = None,
    goal_kind: str = "door",
    lock_color: str | None = None,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Pants Room (``0xD646``) ``n1 <-> n3`` suitless underwater gap crossing.

    Clears the 128px underwater quicksand gap between the ``r58`` ledges (``x=64``
    and ``x=192``) with a single clean dash jump — works with ZERO items (``start``)
    and every non-SpaceJump loadout. ZERO RAM writes.
    """
    _ = (from_node, to_node, jobs)
    env = getattr(session, "env", None)
    if env is None or not hasattr(env, "em") or _deadline_exceeded(deadline):
        return False, 0, "no_env"
    st0 = _sync(session)
    if int(st0.room_id) != ROOM_PANTS_ROOM or int(st0.samus_y) < 860:
        return False, 0, "not_pants_bottom_crossing"

    f0 = int(getattr(session, "frame", 0))
    snap0 = env.em.get_state()
    go_right = int(target_px[0]) > int(st0.samus_x)
    d = "RIGHT" if go_right else "LEFT"
    edge_x = 58 if go_right else 198

    # 1. Run to ledge lip (x=58 or x=198) without dropping into the underwater sand pit.
    for _ in range(110):
        st = session.state
        if (go_right and int(st.samus_x) >= edge_x) or (not go_right and int(st.samus_x) <= edge_x):
            break
        if int(st.room_id) != ROOM_PANTS_ROOM or int(st.health) <= 0 or _deadline_exceeded(deadline):
            break
        _step(session, d, "B", reason="pants_run_lip")

    # 2. Full single underwater jump straight onto the opposite r58 ledge.
    for f in range(160):
        st = _step(session, d, "B", "A", reason="pants_jump_gap")
        if int(st.room_id) != ROOM_PANTS_ROOM or int(st.health) <= 0 or _deadline_exceeded(deadline):
            break
        if f > 30 and int(st.vertical_direction) == 0:
            break

    # 3. Open target door (direct blue shoot-through or locked door via _finish_to_goal).
    is_blue = not lock_color or lock_color.strip().lower() in ("blue", "open", "beam", "")
    if is_blue and int(session.state.room_id) == ROOM_PANTS_ROOM:
        for tick in range(140):
            if int(session.state.room_id) != ROOM_PANTS_ROOM or int(session.state.door_transition) != 0:
                break
            _step(session, d, "B", "X", reason="pants_open_door") if tick % 8 < 2 else _step(session, d, "B", reason="pants_walk_door")

    if _finish_to_goal(
        session, target_px, start_room_id=ROOM_PANTS_ROOM, goal_kind=goal_kind,
        lock_color=lock_color, max_frames=260, deadline=deadline,
    ):
        return True, int(getattr(session, "frame", f0)) - f0, f"pants_room_crossing:{d.lower()}"

    _restore(session, snap0, f0)
    return False, 0, "pants_room_crossing_failed"


def solve_moat_item_jump(
    session: Any,
    target_px: tuple[int, int],
    *,
    from_node: int | None = None,
    to_node: int | None = None,
    goal_kind: str = "item",
    item_plm_slot: int | None = None,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """The Moat (``0x95FF``) ``n1/n2 -> n3`` central-pillar item jump (all loadouts).

    Implements the exact ``canDisableEquipment`` strat from ``The Moat.json``:
    temporarily disables HiJump/SpeedBooster via Pause Equipment when equipped so
    the jump arc never bonks the ``r04`` ceiling, lands squarely on the central
    pillar ``(232, 152)`` to collect ``n3``, dismisses the item fanfare, and
    cleanly re-equips any disabled items. ZERO RAM writes.
    """
    _ = (from_node, to_node, jobs)
    env = getattr(session, "env", None)
    if env is None or not hasattr(env, "em") or _deadline_exceeded(deadline):
        return False, 0, "no_env"
    st0 = _sync(session)
    if int(st0.room_id) != ROOM_MOAT or goal_kind != "item":
        return False, 0, "not_moat_item"

    f0 = int(getattr(session, "frame", 0))
    snap0 = env.em.get_state()
    item_base = _capture_item_base(session, ROOM_MOAT, item_plm_slot)
    go_right = int(st0.samus_x) < int(target_px[0])
    d = "RIGHT" if go_right else "LEFT"
    edge_x = 62 if go_right else 420

    # Temporarily disable HiJump / SpeedBooster so jump arc clears r04 ceiling cleanly.
    eq0 = int(st0.equipped_items)
    disabled_masks: list[int] = []
    for mask in (ram.HI_JUMP_MASK, ram.SPEED_BOOSTER_MASK):
        if eq0 & mask:
            ok_off, _ = toggle_equipment_via_pause(session, mask, False, deadline=deadline)
            if ok_off:
                disabled_masks.append(mask)

    # Run to ledge lip and launch exact dash-jump onto central pillar (232, 152).
    for _ in range(60):
        st = session.state
        if (go_right and int(st.samus_x) >= edge_x) or (not go_right and int(st.samus_x) <= edge_x):
            break
        if int(st.room_id) != ROOM_MOAT or int(st.health) <= 0 or _deadline_exceeded(deadline):
            break
        _step(session, d, "B", reason="moat_run_lip")

    collected = False
    for f in range(105):
        if item_base is not None and _item_collected(session, item_base):
            collected = True
            break
        if int(session.state.room_id) != ROOM_MOAT or int(session.state.health) <= 0 or _deadline_exceeded(deadline):
            break
        if f < 40:
            _step(session, d, "B", "A", reason="moat_jump_pillar")
        else:
            _step(session, d, "B", reason="moat_land_pillar")
        if item_base is not None and _item_collected(session, item_base):
            collected = True
            break

    if not collected and item_base is None:
        st_chk = _sync(session)
        collected = math.hypot(int(st_chk.samus_x) - int(target_px[0]), int(st_chk.samus_y) - int(target_px[1])) <= 28.0

    if collected:
        if disabled_masks:
            _dismiss_item_fanfare(session, max_frames=380, deadline=deadline)
            for mask in disabled_masks:
                toggle_equipment_via_pause(session, mask, True, deadline=deadline)
        return True, int(getattr(session, "frame", f0)) - f0, f"moat_item_jump:{d.lower()}"

    _restore(session, snap0, f0)
    return False, 0, "moat_item_jump_failed"


def solve_bowling_alley_n3_n4(
    session: Any,
    target_px: tuple[int, int],
    *,
    from_node: int | None = None,
    to_node: int | None = None,
    goal_kind: str = "item",
    item_plm_slot: int | None = None,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Bowling Alley (``0xC98E``) ``n3 -> n4`` (Bomb the Blocks + Work Robot Push).

    Solves M9's #3 worst wall cleanly with EITHER regular Bombs OR Power Bombs only
    (no regular Bombs needed when ``power_bombs >= 2``!):
    1. Drops through ``r43`` crumble & ``r44`` bomb blocks at ``cols 18..19`` into ``r45``.
    2. Rolls right along ``r45`` to ``col 37..38``:
       - With regular Bombs: bombs ``r43..44``, shoots UP ``col 37``, IBJs onto ``r40 col 38``,
         crouch-shoots ``r39 cols 39..41``, and rolls right into ``col 44``.
       - PB-only (no regular Bombs): drops 1 PB to blow ``r38..r44`` + ``r39 cols 39..41`` at once,
         stands at exact ``x=600`` (``col 37`` center), jumps straight up through ``col 37`` onto
         ``r40 col 38``, and rolls right into ``col 44``.
    3. Rapid-shoots both Work Robots into Pits 1 & 2 (hopping open pits when PB-only) and
       collects item ``n4`` ``(968, 616)``. ZERO RAM writes.
    """
    _ = (from_node, to_node, jobs)
    env = getattr(session, "env", None)
    if env is None or not hasattr(env, "em") or _deadline_exceeded(deadline):
        return False, 0, "no_env"
    st0 = _sync(session)
    eq0 = int(st0.equipped_items)
    has_bombs = bool(eq0 & ram.BOMBS_MASK)
    has_pb_only = (not has_bombs) and int(st0.power_bombs) >= 2
    if (
        int(st0.room_id) != ROOM_BOWLING_ALLEY
        or not (eq0 & ram.MORPH_BALL_MASK)
        or (not has_bombs and not has_pb_only)
        or int(st0.samus_y) < 580
    ):
        return False, 0, "not_bowling_n3_n4"

    f0 = int(getattr(session, "frame", 0))
    snap0 = env.em.get_state()
    item_base = _capture_item_base(session, ROOM_BOWLING_ALLEY, item_plm_slot)

    # 1. Align on cols 18..19 (x=298), morph, wait for r43 crumble, bomb/PB r44, drop to r45!
    for _ in range(35):
        if 294 <= int(session.state.samus_x) <= 304:
            break
        _step(session, "RIGHT" if int(session.state.samus_x) < 299 else "LEFT", reason="ba_align_crumble")
    skills._morph_down(session, max_frames=28)
    for _ in range(65):
        if int(session.state.samus_y) >= 696 or _deadline_exceeded(deadline):
            break
        _step(session, reason="ba_wait_crumble")
    if has_pb_only:
        skills.ensure_weapon_selected(session, 3, max_frames=24)
        _step(session, "X", reason="ba_pb_r44")
        drop_budget = 185
    else:
        skills.ensure_weapon_selected(session, 0, max_frames=20)
        _step(session, "X", reason="ba_bomb_r44")
        drop_budget = 135
    for _ in range(drop_budget):
        st = session.state
        if int(st.samus_y) >= 710 or _deadline_exceeded(deadline):
            break
        if int(st.samus_x) < 294:
            _step(session, "RIGHT", reason="ba_center_r44")
        elif int(st.samus_x) > 304:
            _step(session, "LEFT", reason="ba_center_r44")
        else:
            _step(session, reason="ba_drop_r45")

    if int(session.state.samus_y) < 705:
        _restore(session, snap0, f0)
        return False, 0, "bowling_r44_drop_failed"

    # 2. Roll RIGHT along r45 to col 37..38 (x=604).
    for _ in range(210):
        if int(session.state.samus_x) >= 604 or _deadline_exceeded(deadline):
            break
        _step(session, "RIGHT", "B", reason="ba_roll_r45")

    if has_pb_only:
        # PB-only chimney clear: 1 PB blows r38..r44 + r39 cols 39..41 -> exact x=600 vertical jump onto r40 col 38!
        skills.ensure_weapon_selected(session, 3, max_frames=24)
        for _ in range(95):
            cd_pb = ram.read_room_clipdata(env)
            if int(cd_pb.clip[44, 37]) == 0 and int(cd_pb.clip[39, 37]) == 0:
                break
            if _deadline_exceeded(deadline):
                break
            _step(session, "X", reason="ba_pb_chimney")
            for _ in range(15):
                if int(ram.read_room_clipdata(env).clip[39, 37]) == 0:
                    break
                _step(session, reason="ba_pb_chimney_wait")
        _stand_up_clean(session, max_frames=25)
        for _ in range(35):
            if int(session.state.samus_x) == 600:
                break
            _step(session, "LEFT" if int(session.state.samus_x) > 600 else "RIGHT", reason="ba_align_600")
        for t in range(80):
            if int(session.state.samus_y) <= 620 or _deadline_exceeded(deadline):
                break
            _step(session, "A", reason="ba_jump_col37") if t < 38 else _step(session, reason="ba_jump_col37_rel")
        for _ in range(50):
            if int(session.state.samus_x) >= 614 and int(session.state.vertical_direction) == 0:
                break
            _step(session, "RIGHT", "A", reason="ba_drift_col38") if int(session.state.vertical_direction) == 1 else _step(session, "RIGHT", reason="ba_drift_col38")
        skills._morph_down(session, max_frames=25)
    else:
        # Regular Bombs chimney clear: bomb r43..44, stand & shoot UP col 37, IBJ up col 37 onto r40 col 38!
        _step(session, "X", reason="ba_bomb_r44_chimney")
        for _ in range(75):
            if int(ram.read_room_clipdata(env).clip[44, 37]) == 0 or _deadline_exceeded(deadline):
                break
            _step(session, reason="ba_wait_r44_chimney")
        _stand_up_clean(session, max_frames=28)
        for _ in range(24):
            if 597 <= int(session.state.samus_x) <= 601:
                break
            _step(session, "LEFT" if int(session.state.samus_x) > 599 else "RIGHT", reason="ba_align_col37")
        for t in range(44):
            cd = ram.read_room_clipdata(env)
            if int(cd.clip[41, 37]) == 0 and int(cd.clip[40, 37]) == 0:
                break
            _step(session, "UP", "X", reason="ba_shoot_up") if t % 5 < 2 else _step(session, "UP", reason="ba_aim_up")

        skills._morph_down(session, max_frames=28)
        for _ in range(8):
            if _deadline_exceeded(deadline) or int(session.state.health) <= 0:
                break
            if int(session.state.samus_y) <= 636 and int(session.state.samus_x) >= 610 and int(session.state.vertical_direction) == 0:
                break
            for _ in range(8):
                if int(session.state.samus_x) < 599:
                    _step(session, "RIGHT", reason="ba_ibj_center")
                elif int(session.state.samus_x) > 601:
                    _step(session, "LEFT", reason="ba_ibj_center")
                else:
                    _step(session, reason="ba_ibj_center")
            _step(session, "X", reason="ba_ibj_b0")
            last_bomb = 0
            for f in range(1, 165):
                st = session.state
                if (int(st.samus_y) <= 636 and int(st.samus_x) >= 610 and int(st.vertical_direction) == 0) or _deadline_exceeded(deadline):
                    break
                want_x = (f in (52, 74, 102, 126)) or (int(st.samus_y) <= 662 and f - last_bomb >= 22)
                if want_x:
                    last_bomb = f
                cd = ram.read_room_clipdata(env)
                if int(cd.clip[39, 37]) == 0 and int(st.samus_y) <= 632:
                    _step(session, "RIGHT", "X", reason="ba_ibj_exit") if want_x else _step(session, "RIGHT", reason="ba_ibj_exit")
                elif int(st.samus_x) < 599:
                    _step(session, "RIGHT", "X", reason="ba_ibj_r") if want_x else _step(session, "RIGHT", reason="ba_ibj_r")
                elif int(st.samus_x) > 601:
                    _step(session, "LEFT", "X", reason="ba_ibj_l") if want_x else _step(session, "LEFT", reason="ba_ibj_l")
                else:
                    _step(session, "X", reason="ba_ibj_drop") if want_x else _step(session, reason="ba_ibj_wait")

    if int(session.state.samus_y) > 642 or int(session.state.samus_x) < 606:
        _restore(session, snap0, f0)
        return False, 0, f"bowling_ibj_failed:xy=({session.state.samus_x},{session.state.samus_y})"

    # 3. Ensure r39 cols 39..41 are clear (crouch-shoot if needed), morph & roll RIGHT to x>=715.
    if any(int(ram.read_room_clipdata(env).clip[39, col]) != 0 for col in (39, 40, 41)):
        _stand_up_clean(session, max_frames=25)
        skills.ensure_weapon_selected(session, 0, max_frames=20)
        _step(session, "RIGHT", reason="ba_face_r")
        _step(session, "DOWN", reason="ba_crouch")
        _step(session, reason="ba_crouch_gap")
        for t in range(32):
            cd = ram.read_room_clipdata(env)
            if int(cd.clip[39, 39]) == 0 and int(cd.clip[39, 40]) == 0 and int(cd.clip[39, 41]) == 0:
                break
            _step(session, "X", reason="ba_shoot_r39") if t % 5 < 2 else _step(session, reason="ba_shoot_r39_gap")
        skills._morph_down(session, max_frames=25)

    for _ in range(155):
        if int(session.state.samus_x) >= 715 or _deadline_exceeded(deadline):
            break
        _step(session, "RIGHT", "B", reason="ba_roll_r39")
    _stand_up_clean(session, max_frames=25)
    skills.ensure_weapon_selected(session, 0, max_frames=20)

    # 4. Rapid-shoot RIGHT to push both Work Robots into Pits 1 & 2 (hopping pits in PB-only mode) -> collect n4!
    for t in range(960):
        if item_base is not None and _item_collected(session, item_base):
            return True, int(getattr(session, "frame", f0)) - f0, "bowling_alley_n3_n4_pb_ok" if has_pb_only else "bowling_alley_n3_n4_ok"
        if int(session.state.room_id) != ROOM_BOWLING_ALLEY or int(session.state.health) <= 0 or _deadline_exceeded(deadline):
            break
        st = session.state
        sx = int(st.samus_x)
        want_hop = has_pb_only and (
            (int(st.vertical_direction) == 0 and (786 <= sx <= 804 or 914 <= sx <= 934))
            or (int(st.vertical_direction) == 1 and (786 <= sx <= 840 or 914 <= sx <= 964))
        )
        if want_hop:
            _step(session, "RIGHT", "B", "A", "X", reason="ba_hop_pit") if t % 6 == 0 else _step(session, "RIGHT", "B", "A", reason="ba_hop_pit")
        elif t % 4 == 0:
            _step(session, "RIGHT", "X", reason="ba_push_robots")
        else:
            _step(session, "RIGHT", reason="ba_push_robots")

    if _finish_to_goal(
        session, target_px, start_room_id=ROOM_BOWLING_ALLEY, goal_kind=goal_kind,
        item_plm_slot=item_plm_slot, item_base=item_base, max_frames=220, deadline=deadline,
    ):
        return True, int(getattr(session, "frame", f0)) - f0, "bowling_alley_n3_n4_pb_ok" if has_pb_only else "bowling_alley_n3_n4_ok"

    _restore(session, snap0, f0)
    return False, 0, "bowling_alley_n3_n4_failed"


def solve_bowling_alley_n2_ride(
    session: Any,
    target_px: tuple[int, int],
    *,
    from_node: int | None = None,
    to_node: int | None = None,
    goal_kind: str = "door",
    lock_color: str | None = None,
    item_plm_slot: int | None = None,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Bowling Alley (``0xC98E``) ``n2 -> n6 -> n3`` & ``n2 -> n6 -> n4`` (3-hit Bowling + Chozo ride).

    Crosses the ``r29`` spike hall from ``n2`` ``(41, 391)`` in 3 i-frame hits (90 dmg with Varia)
    to the Bowling Chozo Statue ``(1188, 347)``, morphs in its hands to ride down to ``n3``
    ``(308, 697)``, then exits ``n3`` or chains straight into :func:`solve_bowling_alley_n3_n4`
    to collect ``n4``. ZERO RAM writes.
    """
    _ = (from_node, jobs)
    env = getattr(session, "env", None)
    if env is None or not hasattr(env, "em") or _deadline_exceeded(deadline):
        return False, 0, "no_env"
    st0 = _sync(session)
    eq0 = int(st0.equipped_items)
    if (
        int(st0.room_id) != ROOM_BOWLING_ALLEY
        or not (eq0 & ram.MORPH_BALL_MASK)
        or int(st0.samus_x) > 160
        or not (340 <= int(st0.samus_y) <= 440)
    ):
        return False, 0, "not_bowling_n2_ride"

    want_n4 = (to_node == 4) or (goal_kind == "item" and int(target_px[0]) >= 900 and int(target_px[1]) >= 580)
    want_n3 = (to_node == 3) or (goal_kind == "door" and int(target_px[0]) <= 320 and int(target_px[1]) >= 580)
    if not want_n3 and not want_n4:
        return False, 0, "not_bowling_n3_or_n4_target"

    f0 = int(getattr(session, "frame", 0))
    snap0 = env.em.get_state()

    # 1. 3-hit Bowling i-frame sprint across r29 spikes to Chozo ledge (x>=1150, y<=410).
    for _ in range(520):
        st = session.state
        if int(st.samus_x) >= 1150 and int(st.samus_y) <= 410:
            break
        if int(st.health) <= 0 or int(st.room_id) != ROOM_BOWLING_ALLEY or _deadline_exceeded(deadline):
            break
        inv = _read_u16(env, _ADDR_INVULN_TIMER)
        sx = int(st.samus_x)
        want_j = (
            (int(st.vertical_direction) == 0 and (sx < 64 or sx >= 1060 or (1 <= inv <= 8)))
            or (int(st.vertical_direction) == 1 and (sx < 240 or sx >= 1060 or inv <= 8))
        )
        _step(session, "RIGHT", "B", "A", reason="ba_n2_spike_j") if want_j else _step(session, "RIGHT", "B", reason="ba_n2_spike_run")

    if int(session.state.samus_x) < 1135 or int(session.state.health) <= 0:
        _restore(session, snap0, f0)
        return False, 0, "bowling_n2_spike_failed"

    # 2. Hop cleanly into Chozo statue hands (1182 <= x <= 1194, y <= 360) and morph!
    for _ in range(210):
        st = session.state
        if 1182 <= int(st.samus_x) <= 1194 and int(st.samus_y) <= 360 and int(st.vertical_direction) == 0:
            break
        if int(st.health) <= 0 or _deadline_exceeded(deadline):
            break
        if int(st.samus_y) > 365 and int(st.vertical_direction) == 0:
            _step(session, "RIGHT" if int(st.samus_x) < 1188 else "LEFT", "B", "A", reason="ba_chozo_hop")
        elif int(st.vertical_direction) == 1:
            if int(st.samus_x) < 1188:
                _step(session, "RIGHT", "A", reason="ba_chozo_air")
            elif int(st.samus_x) > 1190:
                _step(session, "LEFT", "A", reason="ba_chozo_air")
            else:
                _step(session, "A", reason="ba_chozo_air")
        else:
            _step(session, "RIGHT" if int(st.samus_x) < 1188 else "LEFT", reason="ba_chozo_align")

    skills._morph_down(session, max_frames=30)

    # 3. Ride Chozo statue all the way to n3 (y>=615, x<=360) AND wait until released (unmorph responds!).
    released = False
    for _ in range(2600):
        if _deadline_exceeded(deadline) or int(session.state.health) <= 0:
            break
        near_n3 = int(session.state.samus_y) >= 615 and int(session.state.samus_x) <= 360
        st = _step(session, "UP", reason="ba_chozo_release") if near_n3 else _step(session, reason="ba_chozo_ride")
        if int(st.samus_y) >= 615 and int(st.samus_x) <= 360 and not _is_morphed(st):
            released = True
            break

    if not released and not (int(session.state.samus_y) >= 615 and int(session.state.samus_x) <= 360):
        _restore(session, snap0, f0)
        return False, 0, "bowling_chozo_ride_failed"

    # 4A. Chain straight into n3->n4 item solver!
    if want_n4:
        ok4, _, det4 = solve_bowling_alley_n3_n4(
            session, target_px, from_node=3, to_node=4, goal_kind=goal_kind,
            item_plm_slot=item_plm_slot, deadline=deadline, jobs=jobs,
        )
        if ok4:
            return True, int(getattr(session, "frame", f0)) - f0, f"bowling_n2_ride_n4({det4})"
        _restore(session, snap0, f0)
        return False, 0, f"bowling_n2_ride_n4_failed:{det4}"

    # 4B. Exit n3 door (hop 1-tile step at col 17 + shoot LEFT out blue door, or unlock via _finish_to_goal)!
    _stand_up_clean(session, max_frames=25)
    is_blue = not lock_color or lock_color.strip().lower() in ("blue", "open", "beam", "")
    if is_blue:
        for t in range(180):
            if int(session.state.room_id) != ROOM_BOWLING_ALLEY or int(session.state.door_transition) != 0:
                break
            if int(session.state.vertical_direction) == 0 and t % 16 < 3:
                _step(session, "LEFT", "B", "A", "X", reason="ba_n3_exit_hop")
            elif int(session.state.vertical_direction) == 1:
                _step(session, "LEFT", "B", "A", reason="ba_n3_exit_air")
            else:
                _step(session, "LEFT", "B", "X", reason="ba_n3_exit_shoot") if t % 6 < 2 else _step(session, "LEFT", "B", reason="ba_n3_exit_run")

    if _finish_to_goal(
        session, target_px, start_room_id=ROOM_BOWLING_ALLEY, goal_kind=goal_kind,
        lock_color=lock_color, max_frames=220, deadline=deadline,
    ):
        return True, int(getattr(session, "frame", f0)) - f0, "bowling_n2_ride_n3_ok"

    _restore(session, snap0, f0)
    return False, 0, "bowling_n2_ride_n3_failed"


def solve_mt_everest_morph_drop(
    session: Any,
    target_px: tuple[int, int],
    *,
    from_node: int | None = None,
    to_node: int | None = None,
    goal_kind: str = "door",
    lock_color: str | None = None,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Mt. Everest (``0xD0B9``) ``n5/n1/n4 -> n6`` suitless morph drop through ``r41``.

    Stages cleanly on the triangle hill peak (``x=476..524, y=530..590``, preventing
    overshoot on ``HiJump``/``SpeedBooster`` loadouts), walks left down the ``r40``
    slope to ``x=416`` (clear of the ``0xD77F`` enemy at ``(360, 576)``), hops to the
    ``col 22`` wall, morphs mid-water, slips into ``r41`` (``y=656..672``), and exits
    ``n6``. Works across ``morph``, ``early``, ``ice``, ``speed``, and ``suitless``.
    ZERO RAM writes.
    """
    _ = (from_node, to_node, jobs)
    env = getattr(session, "env", None)
    if env is None or not hasattr(env, "em") or _deadline_exceeded(deadline):
        return False, 0, "no_env"
    st0 = _sync(session)
    if (
        int(st0.room_id) != ROOM_MT_EVEREST
        or not (int(st0.equipped_items) & ram.MORPH_BALL_MASK)
        or int(st0.samus_y) > 580
    ):
        return False, 0, "not_everest_upper_morph_drop"

    f0 = int(getattr(session, "frame", 0))
    snap0 = env.em.get_state()
    has_hj = bool(int(st0.equipped_items) & ram.HI_JUMP_MASK)

    # 1. Land cleanly on the solid triangle peak (x=476..524, y=530..590) or r40 slope (y<=650).
    for f in range(1800):
        st = session.state
        if int(st.room_id) != ROOM_MT_EVEREST or int(st.health) <= 0 or _deadline_exceeded(deadline):
            break
        if 476 <= int(st.samus_x) <= 524 and 530 <= int(st.samus_y) <= 590 and int(st.vertical_direction) == 0:
            break
        if not has_hj and 414 <= int(st.samus_x) <= 446 and 570 <= int(st.samus_y) <= 650 and int(st.vertical_direction) == 0:
            break
        aim_x = 500 if has_hj else 430
        d = "LEFT" if int(st.samus_x) > aim_x else "RIGHT"
        if int(st.vertical_direction) == 0 and abs(int(st.samus_x) - aim_x) > 22 and f % 4 < 2:
            _step(session, d, "A", reason="ev_to_slope_j")
        elif int(st.vertical_direction) == 1 and abs(int(st.samus_x) - aim_x) > 22:
            _step(session, d, "A", reason="ev_to_slope_r")
        elif abs(int(st.samus_x) - aim_x) > 11:
            _step(session, d, reason="ev_to_slope_w")
        else:
            _step(session, reason="ev_to_slope_sink")

    if int(session.state.health) <= 0 or int(session.state.samus_y) > 660:
        _restore(session, snap0, f0)
        return False, 0, "everest_slope_stage_failed"

    # 2. Walk left down slope to x<=416, jump LEFT+B+A across cols 25..22 to col 22 wall (x<=362).
    for _ in range(185):
        if int(session.state.samus_x) <= 416 or _deadline_exceeded(deadline):
            break
        _step(session, "LEFT", reason="ev_slope_edge")
    hop_hold = 35 if has_hj else 55
    for f in range(115):
        st = _step(session, "LEFT", "B", "A", reason="ev_hop_col22") if f < hop_hold else _step(session, "LEFT", reason="ev_drift_col22")
        if int(st.samus_x) <= 362 or int(st.health) <= 0 or _deadline_exceeded(deadline):
            break

    # 3. Unspin -> morph cleanly -> hold LEFT through r41 (y=656..672) directly out n6!
    if int(session.state.pose) in (0x19, 0x1A):
        _step(session, "UP", reason="ev_unspin")
    for _ in range(12):
        if _is_morphed(session.state):
            break
        _step(session, "DOWN", reason="ev_morph")
        if _is_morphed(session.state):
            break
        _step(session, reason="ev_morph_gap")

    is_blue = not lock_color or lock_color.strip().lower() in ("blue", "open", "beam", "")
    for _ in range(360):
        st = _step(session, "LEFT", reason="ev_roll_r41")
        if int(st.room_id) != ROOM_MT_EVEREST or int(st.door_transition) != 0:
            break
        if not is_blue and int(st.samus_x) <= 284:
            break
        if int(st.samus_y) > 688 or int(st.health) <= 0 or _deadline_exceeded(deadline):
            break

    if int(session.state.room_id) != ROOM_MT_EVEREST or int(session.state.door_transition) != 0:
        ok_d, _ = skills._wait_door_transition(session, ROOM_MT_EVEREST, deadline=deadline)
        if ok_d:
            return True, int(getattr(session, "frame", f0)) - f0, "mt_everest_morph_drop_ok"

    if int(session.state.samus_x) <= 290 and 640 <= int(session.state.samus_y) <= 680:
        _stand_up_clean(session, max_frames=25)
        if _finish_to_goal(
            session, target_px, start_room_id=ROOM_MT_EVEREST, goal_kind=goal_kind,
            lock_color=lock_color, max_frames=260, deadline=deadline,
        ):
            return True, int(getattr(session, "frame", f0)) - f0, "mt_everest_morph_drop_unlock_ok"

    _restore(session, snap0, f0)
    return False, 0, "mt_everest_morph_drop_failed"


def solve_plasma_spark_climb(
    session: Any,
    target_px: tuple[int, int],
    *,
    from_node: int | None = None,
    to_node: int | None = None,
    goal_kind: str = "door",
    lock_color: str | None = None,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Plasma Spark Room (``0xD340``) ``n3 -> n4`` dry-air wall-jump climb (all loadouts).

    Works even with ``start`` (ZERO items!):
    1. Hops across both ``r58`` floor gaps & Kagos from ``n3`` ``(984, 907)`` to the left
       wall ``(520, 907)`` and kills the floating ``0xD3BF`` Plasma Spark overhead.
    2. Single-wall-jumps up the left wall (``col 31`` -> clears ``r45`` overhang onto
       ``col 33``) into the 6-tile dry-air shaft ``cols 34..39`` (``y <= 555``), then
       ping-pongs straight up to ``r26`` (``y=395``) and exits ``n4`` ``(760, 392)``.
    Temporarily disables HiJump via Pause if equipped (for deterministic ``r45`` overhang
    clearance) and re-equips it on ``r26`` before exiting ``n4``. ZERO RAM writes.
    """
    _ = (from_node, to_node, jobs)
    env = getattr(session, "env", None)
    if env is None or not hasattr(env, "em") or _deadline_exceeded(deadline):
        return False, 0, "no_env"
    st0 = _sync(session)
    if (
        int(st0.room_id) != ROOM_PLASMA_SPARK
        or int(st0.samus_y) < 840
        or int(st0.samus_y) > 940
        or int(target_px[1]) > 460
    ):
        return False, 0, "not_plasma_spark_n3_n4"

    f0 = int(getattr(session, "frame", 0))
    snap0 = env.em.get_state()

    # Temporarily disable HiJump & SpeedBooster for deterministic r58/r45 trajectories (re-equipped on r26!).
    eq0 = int(st0.equipped_items)
    disabled_masks: list[int] = []
    for mask in (ram.HI_JUMP_MASK, ram.SPEED_BOOSTER_MASK):
        if eq0 & mask:
            ok_off, _ = toggle_equipment_via_pause(session, mask, False, deadline=deadline)
            if ok_off:
                disabled_masks.append(mask)

    # 1. Hop cleanly across r58 holes & Kagos from n3 (984, 907) to left wall (x<=536).
    for _ in range(300):
        st = session.state
        if int(st.samus_x) <= 536 and int(st.samus_y) <= 920 and int(st.vertical_direction) == 0:
            break
        if int(st.samus_y) > 935 or int(st.health) <= 0 or _deadline_exceeded(deadline):
            break
        sx = int(st.samus_x)
        want_j = int(st.vertical_direction) == 0 and (
            (924 <= sx <= 944) or (790 <= sx <= 816) or (698 <= sx <= 724) or (580 <= sx <= 604)
        )
        if want_j or int(st.vertical_direction) == 1:
            _step(session, "LEFT", "B", "A", reason="ps_cross_r58")
        else:
            _step(session, "LEFT", "B", reason="ps_run_r58")

    if int(session.state.samus_x) > 550 or int(session.state.samus_y) > 930 or int(session.state.health) <= 0:
        _restore(session, snap0, f0)
        return False, 0, "plasma_r58_cross_failed"

    # 2. Clear floating Plasma Spark (0xD3BF) above left floor so climb takes 0 damage.
    _step(session, "RIGHT", reason="ps_face_spark")
    for t in range(145):
        if _deadline_exceeded(deadline) or int(session.state.health) <= 0:
            break
        spark_pos: tuple[int, int] | None = None
        for i in range(16):
            base = 0x0F78 + i * 0x40
            eid = _read_u16(env, base)
            ehp = _read_u16(env, base + 0x14)
            if eid == 0xD3BF and ehp > 0:
                ex = _read_u16(env, base + 2)
                ey = _read_u16(env, base + 6)
                if 480 <= ex <= 640 and 700 <= ey <= 940:
                    spark_pos = (ex, ey)
                    break
        if spark_pos is None:
            break
        ex, _ = spark_pos
        if abs(int(session.state.samus_x) - ex) <= 10:
            _step(session, "UP", "X", reason="ps_shoot_spark") if t % 5 < 2 else _step(session, "UP", reason="ps_aim_spark")
        elif int(session.state.samus_x) < ex:
            _step(session, "RIGHT", "R", "X", reason="ps_shoot_spark_r") if t % 5 < 2 else _step(session, "RIGHT", "R", reason="ps_aim_spark_r")
        else:
            _step(session, "LEFT", "R", "X", reason="ps_shoot_spark_l") if t % 5 < 2 else _step(session, "LEFT", "R", reason="ps_aim_spark_l")

    # 3. Position at x=535 and launch dry-air spin-jump into left wall (col 31, x=517).
    for _ in range(60):
        if 530 <= int(session.state.samus_x) <= 540 or _deadline_exceeded(deadline):
            break
        _step(session, "LEFT" if int(session.state.samus_x) > 535 else "RIGHT", reason="ps_stage_wj")
    _step(session, "LEFT", reason="ps_spin_init1")
    _step(session, "LEFT", reason="ps_spin_init2")
    for _ in range(28):
        st = _step(session, "LEFT", "A", reason="ps_spin_wall")
        if int(st.samus_x) <= 519 and int(st.pose) in (0x19, 0x1A):
            break

    # 4. Single-wall jump up col 31 -> clear r45 overhang -> col 33 -> ping-pong cols 34..39 to y<=392!
    for _ in range(60):
        st = session.state
        if int(st.samus_y) <= 392 or int(st.health) <= 0 or _deadline_exceeded(deadline):
            break
        if int(st.vertical_direction) == 0:
            wall_x = 517 if int(st.samus_y) > 720 else 549
            for _ in range(25):
                if wall_x + 15 <= int(session.state.samus_x) <= wall_x + 24:
                    break
                _step(session, "RIGHT" if int(session.state.samus_x) < wall_x + 18 else "LEFT", reason="ps_relaunch_pos")
            _step(session, "LEFT", reason="ps_relaunch1")
            _step(session, "LEFT", reason="ps_relaunch2")
            for _ in range(28):
                st = _step(session, "LEFT", "A", reason="ps_relaunch_wall")
                if int(st.samus_x) <= wall_x + 3 and int(st.pose) in (0x19, 0x1A):
                    break
            continue

        if int(st.samus_y) > 555:
            clearing = 765 <= int(st.samus_y) <= 855 and int(st.samus_x) <= 536
            _step(session, "RIGHT", reason="ps_wj_t1")
            _step(session, "RIGHT", reason="ps_wj_t2")
            _step(session, "RIGHT", "B", "A", reason="ps_wj_kick") if clearing else _step(session, "RIGHT", "A", reason="ps_wj_kick")
            if clearing:
                for _ in range(24):
                    st = _step(session, "RIGHT", "B", "A", reason="ps_clear_r45")
                    if int(st.samus_x) >= 564 and int(st.samus_y) <= 708:
                        break
            else:
                for _ in range(7):
                    if int(session.state.samus_y) <= 555:
                        break
                    _step(session, "RIGHT", "A", reason="ps_wj_rise")
            prev_x = int(session.state.samus_x)
            stuck = 0
            for t in range(36):
                st = _step(session, "LEFT", "A", reason="ps_wj_ret") if t < 20 else _step(session, "LEFT", reason="ps_wj_ret")
                if int(st.vertical_direction) == 0 or int(st.samus_y) <= 555:
                    break
                if int(st.samus_x) == prev_x and t >= 6:
                    stuck += 1
                    if stuck >= 2:
                        break
                else:
                    stuck = 0
                prev_x = int(st.samus_x)
        else:
            toward = "LEFT" if int(st.samus_x) < 590 else "RIGHT"
            away = "RIGHT" if toward == "LEFT" else "LEFT"
            prev_x = int(st.samus_x)
            stuck = 0
            for _ in range(24):
                if (toward == "LEFT" and int(session.state.samus_x) <= 552) or (toward == "RIGHT" and int(session.state.samus_x) >= 629):
                    break
                st = _step(session, toward, reason="ps_shaft_hug")
                if int(st.vertical_direction) == 0 or int(st.samus_y) <= 392:
                    break
                if int(st.samus_x) == prev_x:
                    stuck += 1
                    if stuck >= 2:
                        break
                else:
                    stuck = 0
                prev_x = int(st.samus_x)
            if int(session.state.vertical_direction) == 0 or int(session.state.samus_y) <= 392:
                continue
            _step(session, away, reason="ps_shaft_t1")
            _step(session, away, reason="ps_shaft_t2")
            _step(session, away, "A", reason="ps_shaft_kick")
            for t in range(32):
                st = _step(session, away, "A", reason="ps_shaft_cross")
                if int(st.samus_y) <= 392 or int(st.vertical_direction) == 0:
                    break
                if t >= 6 and ((away == "RIGHT" and int(st.samus_x) >= 629) or (away == "LEFT" and int(st.samus_x) <= 552)):
                    break

    if int(session.state.samus_y) > 406 or int(session.state.health) <= 0:
        _restore(session, snap0, f0)
        return False, 0, f"plasma_wj_short:y={session.state.samus_y}"

    # 5. Land cleanly onto r26 corridor (x>=644, y=395), re-equip any disabled items on ground, exit n4!
    for _ in range(90):
        st = session.state
        if int(st.vertical_direction) == 0 and int(st.samus_x) >= 644 and int(st.samus_y) <= 404:
            break
        _step(session, "RIGHT", "B", "A", reason="ps_land_r26") if int(st.vertical_direction) == 1 else _step(session, "RIGHT", "B", reason="ps_land_r26")
    if disabled_masks and int(session.state.vertical_direction) == 0 and int(session.state.samus_y) <= 404:
        for mask in disabled_masks:
            toggle_equipment_via_pause(session, mask, True, deadline=deadline)
        disabled_masks.clear()

    if _finish_to_goal(
        session, target_px, start_room_id=ROOM_PLASMA_SPARK, goal_kind=goal_kind,
        lock_color=lock_color, max_frames=320, deadline=deadline,
    ):
        if disabled_masks:
            for mask in disabled_masks:
                toggle_equipment_via_pause(session, mask, True, deadline=deadline)
        return True, int(getattr(session, "frame", f0)) - f0, "plasma_spark_n3_n4_wj_ok"

    _restore(session, snap0, f0)
    return False, 0, "plasma_spark_n3_n4_exit_failed"


def solve_plasma_spark_n1_traverse(
    session: Any,
    target_px: tuple[int, int],
    *,
    from_node: int | None = None,
    to_node: int | None = None,
    goal_kind: str = "door",
    lock_color: str | None = None,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Plasma Spark Room (``0xD340``) ``n1 -> n3`` & ``n1 -> n4`` dry-air upper traverse.

    Climbs ``cols 22..27`` in 8 dry-air wall-kicks up to the ``r09`` bridge ``(528, 123)``,
    navigates down the east half to ``n3`` ``(960, 907)``, then exits ``n3`` or chains
    directly into :func:`solve_plasma_spark_climb` to exit ``n4``. ZERO RAM writes.
    """
    _ = (from_node, jobs)
    env = getattr(session, "env", None)
    if env is None or not hasattr(env, "em") or _deadline_exceeded(deadline):
        return False, 0, "no_env"
    st0 = _sync(session)
    if (
        int(st0.room_id) != ROOM_PLASMA_SPARK
        or int(st0.samus_x) > 260
        or not (620 <= int(st0.samus_y) <= 780)
    ):
        return False, 0, "not_plasma_spark_n1"

    want_n4 = (to_node == 4) or (int(target_px[1]) <= 460 and int(target_px[0]) >= 680)
    want_n3 = (to_node == 3) or (820 <= int(target_px[1]) <= 960 and int(target_px[0]) >= 900)
    if not want_n3 and not want_n4:
        return False, 0, "not_plasma_n1_to_n3_or_n4"

    f0 = int(getattr(session, "frame", 0))
    snap0 = env.em.get_state()

    eq0 = int(st0.equipped_items)
    disabled_masks: list[int] = []
    for mask in (ram.HI_JUMP_MASK, ram.SPEED_BOOSTER_MASK):
        if eq0 & mask:
            ok_off, _ = toggle_equipment_via_pause(session, mask, False, deadline=deadline)
            if ok_off:
                disabled_masks.append(mask)

    # 1. Hop onto r42 and run right to col 21 lip (x>=344), then spin-jump into col 28 right wall!
    for _ in range(300):
        st = session.state
        if int(st.samus_x) >= 344 and int(st.samus_y) <= 660 and int(st.vertical_direction) == 0:
            break
        if int(st.health) <= 0 or _deadline_exceeded(deadline):
            break
        if int(st.samus_x) < 185:
            _step(session, "RIGHT", "B", "A", reason="ps1_hop_r42") if int(st.vertical_direction) in (0, 1) else _step(session, "RIGHT", "B", reason="ps1_run_r42")
        else:
            _step(session, "RIGHT", "B", reason="ps1_to_lip")

    for _ in range(36):
        st = _step(session, "RIGHT", "B", "A", reason="ps1_enter_shaft")
        if int(st.samus_x) >= 437 or int(st.health) <= 0:
            break

    # 2. Ping-pong straight UP cols 22..27 using read-only clipdata solid-wall check (== 8, ignores slopes!).
    cd = ram.read_room_clipdata(env)

    def _touching_solid_wall(st_w: ram.SuperMetroidState, side: str) -> bool:
        sy_t = max(0, min(cd.height - 1, int(st_w.samus_y) // 16))
        sx_t = max(0, min(cd.width - 1, (int(st_w.samus_x) + (-10 if side == "LEFT" else 10)) // 16))
        return int(cd.clip[sy_t, sx_t]) == 8

    for _ in range(55):
        st = session.state
        if int(st.samus_y) <= 130 or int(st.samus_y) > 700 or int(st.health) <= 0 or _deadline_exceeded(deadline):
            break
        toward = "LEFT" if int(st.samus_x) < 395 else "RIGHT"
        away = "RIGHT" if toward == "LEFT" else "LEFT"
        for _ in range(36):
            if _touching_solid_wall(session.state, toward):
                break
            st = _step(session, toward, "B", "A", reason="ps1_wj_app") if int(session.state.vertical_direction) == 1 else _step(session, toward, "B", reason="ps1_wj_app")
            if int(st.samus_y) <= 130 or int(st.samus_y) > 700:
                break
        if int(session.state.samus_y) <= 130 or int(session.state.samus_y) > 700:
            break
        _step(session, away, "B", reason="ps1_wj_t1")
        _step(session, away, "B", reason="ps1_wj_t2")
        _step(session, away, "B", "A", reason="ps1_wj_kick")
        for t in range(42):
            st = _step(session, away, "B", "A", reason="ps1_wj_cross")
            if int(st.samus_y) <= 130 or int(st.samus_y) > 700:
                break
            if t >= 10 and _touching_solid_wall(st, away):
                break

    # 3. Land cleanly on r09 bridge (x>=520, y<=140).
    for _ in range(160):
        st = session.state
        if int(st.samus_x) >= 520 and int(st.samus_y) <= 140 and int(st.vertical_direction) == 0:
            break
        if int(st.samus_y) > 220 or int(st.health) <= 0 or _deadline_exceeded(deadline):
            break
        if int(st.vertical_direction) == 1 or (int(st.vertical_direction) == 0 and int(st.samus_x) < 515):
            _step(session, "RIGHT", "B", "A", reason="ps1_to_r09")
        else:
            _step(session, "RIGHT", "B", reason="ps1_to_r09")

    if int(session.state.samus_y) > 170 or int(session.state.samus_x) < 500 or int(session.state.health) <= 0:
        _restore(session, snap0, f0)
        return False, 0, "plasma_n1_r09_failed"

    # 4. Descend east half to n3 ledge (960, 907), restore any disabled equipment, and finish to n3 or n4!
    if want_n3:
        if disabled_masks:
            for mask in disabled_masks:
                toggle_equipment_via_pause(session, mask, True, deadline=deadline)
            disabled_masks.clear()
        reactive_nav.run_reactive_nav(
            session,
            target_px,
            goal_kind=goal_kind,
            lock_color=lock_color,
            max_frames=1000,
            stall_frames=320,
            restore_on_fail=False,
            capture_best_snapshot=False,
            deadline=deadline,
        )
        if _finish_to_goal(
            session, target_px, start_room_id=ROOM_PLASMA_SPARK, goal_kind=goal_kind,
            lock_color=lock_color, max_frames=260, deadline=deadline,
        ):
            return True, int(getattr(session, "frame", f0)) - f0, "plasma_spark_n1_n3_ok"
        _restore(session, snap0, f0)
        return False, 0, "plasma_spark_n1_n3_failed"

    r_mid = reactive_nav.run_reactive_nav(
        session, (960, 907), goal_kind="region", goal_radius_px=48.0,
        max_frames=920, stall_frames=260, restore_on_fail=False, deadline=deadline,
    )
    if disabled_masks and int(session.state.room_id) == ROOM_PLASMA_SPARK and int(session.state.health) > 0:
        for mask in disabled_masks:
            toggle_equipment_via_pause(session, mask, True, deadline=deadline)
        disabled_masks.clear()

    if r_mid.reached and int(session.state.health) > 0:
        ok4, _, det4 = solve_plasma_spark_climb(
            session, target_px, from_node=3, to_node=4, goal_kind=goal_kind,
            lock_color=lock_color, deadline=deadline, jobs=jobs,
        )
        if ok4:
            return True, int(getattr(session, "frame", f0)) - f0, f"plasma_spark_n1_n4({det4})"

    _restore(session, snap0, f0)
    return False, 0, "plasma_spark_n1_n4_failed"


def solve_maridia_tube_climb(
    session: Any,
    target_px: tuple[int, int],
    *,
    from_node: int | None = None,
    to_node: int | None = None,
    goal_kind: str = "door",
    lock_color: str | None = None,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Maridia Tube (``0xCEFB``) ``n2 -> n1`` & ``n2 -> n3`` suitless stepped underwater climb.

    Climbs ``r41 -> r39 -> r37 -> r34 -> r30 -> r27 -> r26`` through the broken glass
    tube without falling into the ``r44`` pit — works across ALL loadouts including
    ``start`` (ZERO items, no HiJump, no Gravity!). ZERO RAM writes.
    """
    _ = (from_node, jobs)
    env = getattr(session, "env", None)
    if env is None or not hasattr(env, "em") or _deadline_exceeded(deadline):
        return False, 0, "no_env"
    st0 = _sync(session)
    if (
        int(st0.room_id) != ROOM_MARIDIA_TUBE
        or int(st0.samus_y) < 580
        or int(target_px[1]) < 340
        or int(target_px[1]) > 440
    ):
        return False, 0, "not_maridia_tube_n2_climb"

    f0 = int(getattr(session, "frame", 0))
    snap0 = env.em.get_state()
    go_left = (to_node == 1) if to_node in (1, 3) else (int(target_px[0]) < 128)
    d_exit = "LEFT" if go_left else "RIGHT"

    # Step 1: n2 (216, 651) -> r39 center platform (128, 611)
    for _ in range(150):
        st = session.state
        if 110 <= int(st.samus_x) <= 144 and int(st.samus_y) <= 616 and int(st.vertical_direction) == 0:
            break
        if int(st.vertical_direction) == 0:
            _step(session, "LEFT", "B", reason="mtube_s1_walk") if int(st.samus_x) > 196 else _step(session, "LEFT", "B", "A", reason="mtube_s1_jump")
        elif int(st.vertical_direction) == 1:
            if int(st.samus_x) > 130:
                _step(session, "LEFT", "A", reason="mtube_s1_air_l")
            elif int(st.samus_x) < 122:
                _step(session, "RIGHT", "A", reason="mtube_s1_air_r")
            else:
                _step(session, "A", reason="mtube_s1_air")
        else:
            if int(st.samus_x) > 130:
                _step(session, "LEFT", reason="mtube_s1_fall_l")
            elif int(st.samus_x) < 122:
                _step(session, "RIGHT", reason="mtube_s1_fall_r")
            else:
                _step(session, reason="mtube_s1_fall")

    # Step 2: r39 -> r37 left ledge (72, 571)
    for _ in range(170):
        st = session.state
        if int(st.samus_x) <= 92 and int(st.samus_y) <= 575 and int(st.vertical_direction) == 0:
            break
        if int(st.vertical_direction) == 0:
            _step(session, "LEFT", "A", reason="mtube_s2_jump")
        elif int(st.vertical_direction) == 1:
            _step(session, "LEFT", "A", reason="mtube_s2_air") if int(st.samus_x) > 74 else _step(session, "A", reason="mtube_s2_air")
        else:
            _step(session, "LEFT", reason="mtube_s2_fall") if int(st.samus_x) > 78 else _step(session, reason="mtube_s2_fall")

    # Step 3: r37 -> r34 right ledge (180, 523)
    for _ in range(190):
        st = session.state
        if int(st.samus_x) >= 162 and int(st.samus_y) <= 528 and int(st.vertical_direction) == 0:
            break
        if int(st.vertical_direction) == 0:
            _step(session, "RIGHT", reason="mtube_s3_walk") if int(st.samus_x) < 84 else _step(session, "RIGHT", "A", reason="mtube_s3_jump")
        elif int(st.vertical_direction) == 1:
            _step(session, "RIGHT", "A", reason="mtube_s3_air")
        else:
            _step(session, "RIGHT", reason="mtube_s3_fall") if int(st.samus_x) < 180 else _step(session, reason="mtube_s3_fall")

    # Step 4: r34 -> r30 center ledge (128, 467)
    for _ in range(320):
        st = session.state
        if 112 <= int(st.samus_x) <= 144 and int(st.samus_y) <= 472 and int(st.vertical_direction) == 0:
            break
        if int(st.vertical_direction) == 0:
            _step(session, "LEFT", reason="mtube_s4_walk") if int(st.samus_x) > 170 else _step(session, "LEFT", "A", reason="mtube_s4_jump")
        elif int(st.vertical_direction) == 1:
            _step(session, "LEFT", "A", reason="mtube_s4_air") if int(st.samus_x) > 128 else _step(session, "A", reason="mtube_s4_air")
        else:
            if int(st.samus_x) > 130:
                _step(session, "LEFT", reason="mtube_s4_fall_l")
            elif int(st.samus_x) < 122:
                _step(session, "RIGHT", reason="mtube_s4_fall_r")
            else:
                _step(session, reason="mtube_s4_fall")

    # Settle completely on r30 (vd == 0) before launching onto r27/r26!
    for _ in range(30):
        if int(session.state.vertical_direction) == 0:
            break
        _step(session, reason="mtube_r30_settle")

    if int(session.state.samus_y) > 480:
        _restore(session, snap0, f0)
        return False, 0, f"maridia_tube_r30_missed:y={session.state.samus_y}"

    # Step 5: r30 (128, 467) -> r27 step (69/187, 411) or direct r26 (y=395) -> hop onto r26!
    _step(session, d_exit, "B", reason="mtube_s5_pre1")
    _step(session, d_exit, "B", reason="mtube_s5_pre2")
    for f in range(145):
        st = _step(session, d_exit, "B", "A", reason="mtube_s5_jump") if f < 85 else _step(session, d_exit, reason="mtube_s5_land")
        if f > 20 and int(st.vertical_direction) == 0:
            break

    # If on r27 1-tile step (y~411), 1 tiny hop lands squarely on r26 (y=395)!
    if 402 < int(session.state.samus_y) <= 418 and int(session.state.vertical_direction) == 0:
        _step(session, reason="mtube_r27_gap1")
        _step(session, reason="mtube_r27_gap2")
        for f in range(95):
            st = _step(session, d_exit, "B", "A", reason="mtube_r27_hop")
            if f > 12 and int(st.samus_y) <= 400 and int(st.vertical_direction) == 0:
                break

    if int(session.state.samus_y) <= 406:
        is_blue = not lock_color or lock_color.strip().lower() in ("blue", "open", "beam", "")
        if is_blue:
            for tick in range(200):
                if int(session.state.room_id) != ROOM_MARIDIA_TUBE or int(session.state.door_transition) != 0:
                    break
                _step(session, d_exit, "B", "X", reason="mtube_open_door") if tick % 6 < 2 else _step(session, d_exit, "B", reason="mtube_exit_door")
        if _finish_to_goal(
            session, target_px, start_room_id=ROOM_MARIDIA_TUBE, goal_kind=goal_kind,
            lock_color=lock_color, max_frames=220, deadline=deadline,
        ):
            return True, int(getattr(session, "frame", f0)) - f0, f"maridia_tube_n2_climb:{d_exit.lower()}"

    _restore(session, snap0, f0)
    return False, 0, f"maridia_tube_climb_failed:y={session.state.samus_y}"


def solve_aqueduct_hard(
    session: Any,
    target_px: tuple[int, int],
    *,
    from_node: int | None = None,
    to_node: int | None = None,
    goal_kind: str = "door",
    lock_color: str | None = None,
    item_plm_slot: int | None = None,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Aqueduct (``0xD5A7``) Suitless Water Shinespark (``n2->n7/n8``) & ``r42`` Sand Exits (``n*->n3/n4``).

    - **Item Spark (``n2 -> n7/n8``)**: runs continuously RIGHT+B along ``r42`` carrying water-shinecharge
      speed (or full Gravity speed) to blue speed, stores a spark, centers in the 2-tile ``cols 71..72``
      speed-block shaft (``x=1149..1155``), sparks UP through all 6 speed-block layers (``r33..r11``) to
      ``r07..r11``, and collects ``n7`` ``(1224, 152)`` or hops past ``n7`` across ``r10`` to collect ``n8``
      ``(1480, 136)``.
    - **Sand Exits (``n{1,2,5,6} -> n3/n4``)**: drops via open shafts to ``r42``, shoots down through
      the ``r42 cols 90..91`` shot block (``x=1446..1462``), walks LEFT along ``r45`` (crouch-shooting
      any blocking ``0xDBBF`` snail), and sinks into ``n4`` ``(904, 760)`` or hops cleanly over ``n4``
      quicksand into ``n3`` ``(392, 760)``. ZERO RAM writes.
    """
    _ = (lock_color, jobs)
    env = getattr(session, "env", None)
    if env is None or not hasattr(env, "em") or _deadline_exceeded(deadline):
        return False, 0, "no_env"
    st0 = _sync(session)
    if int(st0.room_id) != ROOM_AQUEDUCT:
        return False, 0, "wrong_room"

    f0 = int(getattr(session, "frame", 0))
    snap0 = env.em.get_state()

    want_n7 = (to_node == 7) or (goal_kind == "item" and 1180 <= int(target_px[0]) <= 1280 and int(target_px[1]) <= 200)
    want_n8 = (to_node == 8) or (goal_kind == "item" and int(target_px[0]) >= 1420 and int(target_px[1]) <= 200)
    want_n4 = (to_node == 4) or (goal_kind == "door" and 800 <= int(target_px[0]) <= 1000 and int(target_px[1]) >= 720)
    want_n3 = (to_node == 3) or (goal_kind == "door" and 280 <= int(target_px[0]) <= 490 and int(target_px[1]) >= 720)

    # Branch A: n2 -> n7 / n8 Suitless (or Gravity) Water Shinespark up cols 71..72!
    if (want_n7 or want_n8) and (int(st0.equipped_items) & ram.SPEED_BOOSTER_MASK):
        w0 = read_spark_wram(env)
        has_grav = bool(int(st0.equipped_items) & ram.GRAVITY_MASK)
        if int(st0.samus_y) >= 600 and (has_grav or w0["speed_flag"] > 0 or w0["speed_echoes"] >= 1):
            item_base = _capture_item_base(session, ROOM_AQUEDUCT, item_plm_slot)
            # 1. Hold RIGHT+B continuously along r42 to x >= 1110 with blue speed (e=4).
            for _ in range(320):
                if _deadline_exceeded(deadline) or int(session.state.health) <= 0:
                    break
                st = _step(session, "RIGHT", "B", reason="aq_water_charge")
                if read_spark_wram(env)["speed_echoes"] >= ECHOES_FULL and int(st.samus_x) >= 1110:
                    break
            if read_spark_wram(env)["speed_echoes"] >= ECHOES_FULL:
                _step_for(
                    session, 8, "DOWN",
                    stop=lambda: read_spark_wram(env)["spark_timer"] > 0,
                    reason="aq_store_spark",
                )
                _step_for(session, 6, "UP", reason="aq_stand")
                # Center precisely inside cols 71..72 (x=1149..1155, vx==0) so vertical spark clears r37!
                for _ in range(130):
                    st = session.state
                    if 1149 <= int(st.samus_x) <= 1155 and int(st.velocity_x) == 0:
                        break
                    if _deadline_exceeded(deadline):
                        break
                    if int(st.samus_x) > 1154:
                        _step(session, "LEFT", reason="aq_align_l")
                    elif int(st.samus_x) < 1150:
                        _step(session, "RIGHT", reason="aq_align_r")
                    else:
                        _step(session, reason="aq_align_stop")
                ok_sp, _, _ = store_and_fire_shinespark(
                    session, "UP", stop_pred=lambda s: int(s.samus_y) <= 140, deadline=deadline,
                )
                if ok_sp:
                    # Wait for spark crash & drop onto r11 while holding RIGHT.
                    for _ in range(210):
                        if _deadline_exceeded(deadline) or int(session.state.health) <= 0:
                            break
                        st = _step(session, "RIGHT", reason="aq_post_spark_land")
                        if int(st.samus_x) >= 1190 and int(st.vertical_direction) == 0 and int(st.samus_y) <= 170:
                            break
                    # Collect n7 (1224, 152) or cross over n7 pedestal to n8 (1480, 136)!
                    for f in range(1400):
                        st = session.state
                        if item_base is not None and _item_collected(session, item_base):
                            return True, int(getattr(session, "frame", f0)) - f0, f"aqueduct_spark_n{'7' if want_n7 else '8'}"
                        if item_base is None and math.hypot(int(st.samus_x) - target_px[0], int(st.samus_y) - target_px[1]) <= 20.0:
                            return True, int(getattr(session, "frame", f0)) - f0, f"aqueduct_spark_n{'7' if want_n7 else '8'}"
                        if int(st.health) <= 0 or _deadline_exceeded(deadline):
                            break
                        if _read_u16(env, ram.ADDR_GAME_STATE, _GS_ORDINARY) != _GS_ORDINARY or _read_u16(env, _ADDR_ITEM_FANFARE, 0) != 0:
                            _step(session, "A", reason="aq_fanfare") if f % 4 == 0 else _step(session, reason="aq_fanfare")
                            continue
                        x, y, vd = int(st.samus_x), int(st.samus_y), int(st.vertical_direction)
                        if want_n7:
                            _step(session, "RIGHT", reason="aq_walk_n7")
                        else:
                            if vd == 0 and (1192 <= x <= 1222 or 1310 <= x <= 1475):
                                _step(session, "RIGHT", "B", "A", reason="aq_hop_n8") if (f % 4 < 2) else _step(session, "RIGHT", "B", reason="aq_run_n8")
                            elif vd == 1 and y > 116:
                                _step(session, "RIGHT", "B", "A", reason="aq_rise_n8")
                            else:
                                _step(session, "RIGHT", "B", reason="aq_cross_n8")
            _restore(session, snap0, f0)
            return False, 0, "aqueduct_spark_item_failed"

    # Branch B: n{1,2,5,6} -> n3 / n4 bottom quicksand exits via r42 cols 90..91 shot block!
    if want_n3 or want_n4:
        # 1. Reach r42 (y >= 640) cleanly from upper doors (n6 top-left, n1 mid-left, n5 mid-right).
        if int(session.state.samus_y) < 620:
            if int(session.state.samus_x) >= 1200:
                # From n5 (1528, 392): walk/hop LEFT into cols 50..61 open shaft (x <= 960), fall to r42!
                for _ in range(1100):
                    st = session.state
                    if int(st.samus_y) >= 640 or int(st.health) <= 0 or _deadline_exceeded(deadline):
                        break
                    if int(st.samus_x) > 950:
                        _step(session, "LEFT", "B", "A", reason="aq_n5_hop") if int(st.vertical_direction) == 0 else _step(session, "LEFT", "B", reason="aq_n5_left")
                    else:
                        _step(session, reason="aq_n5_drop")
            else:
                # From n6 (115, 89) or n1 (8, 392): walk/hop RIGHT into cols 18..29 open shaft (x >= 330), fall to r42!
                for _ in range(720):
                    st = session.state
                    if int(st.samus_y) >= 640 or int(st.health) <= 0 or _deadline_exceeded(deadline):
                        break
                    if int(st.samus_x) < 330:
                        _step(session, "RIGHT", "A", reason="aq_left_hop") if int(st.vertical_direction) == 0 else _step(session, "RIGHT", reason="aq_left_right")
                    else:
                        _step(session, reason="aq_left_drop")

        if int(session.state.samus_y) < 600 or int(session.state.health) <= 0:
            _restore(session, snap0, f0)
            return False, 0, "aqueduct_r42_drop_failed"

        # 2. Walk RIGHT along r42 (jumping cleanly over any r42 0xDBBF snail) to cols 90..91 (1446..1462) and shoot DOWN!
        if int(session.state.samus_y) < 695:
            for f in range(2600):
                st = session.state
                if int(st.samus_x) >= 1448 or int(st.health) <= 0 or _deadline_exceeded(deadline):
                    break
                x, vd = int(st.samus_x), int(st.vertical_direction)
                snail_r = False
                if read_spark_wram(env)["speed_flag"] == 0:
                    for i in range(16):
                        base = 0x0F78 + i * 0x40
                        if _read_u16(env, base, 0) == 0xDBBF and _read_u16(env, base + 0x14, 0) > 0:
                            ex = _read_u16(env, base + 2, 0)
                            ey = _read_u16(env, base + 6, 0)
                            if 620 <= ey <= 685 and (x - 12 <= ex <= x + 44):
                                snail_r = True
                                break
                if snail_r:
                    if vd == 1 or (vd == 0 and f % 4 < 2):
                        _step(session, "RIGHT", "B", "A", reason="aq_r42_snail_jump")
                    else:
                        _step(session, "RIGHT", "B", reason="aq_r42_snail_over")
                else:
                    _step(session, "RIGHT", "B", reason="aq_to_r42_shot")
            for _ in range(140):
                st = session.state
                if 1446 <= int(st.samus_x) <= 1462 and int(st.velocity_x) == 0:
                    break
                if _deadline_exceeded(deadline):
                    break
                if int(st.samus_x) > 1460:
                    _step(session, "LEFT", reason="aq_shot_align_l")
                elif int(st.samus_x) < 1448:
                    _step(session, "RIGHT", reason="aq_shot_align_r")
                else:
                    _step(session, reason="aq_shot_align_stop")
            skills.ensure_weapon_selected(session, 0, max_frames=20)
            for f in range(220):
                if int(session.state.samus_y) >= 705 or int(session.state.health) <= 0 or _deadline_exceeded(deadline):
                    break
                if int(session.state.vertical_direction) == 0:
                    _step(session, "A", reason="aq_r42_jump")
                else:
                    _step(session, "DOWN", "X", reason="aq_r42_shoot_dn") if f % 4 < 2 else _step(session, "DOWN", reason="aq_r42_aim_dn")
            _step_for(session, 35, stop=lambda: int(session.state.vertical_direction) == 0, reason="aq_r45_land")

        if int(session.state.samus_y) < 695 or int(session.state.health) <= 0:
            _restore(session, snap0, f0)
            return False, 0, "aqueduct_r42_breach_failed"

        # 3. Walk LEFT along r45, spin-jumping cleanly over the 0xDBBF snail when near, and sink into n4 or n3!
        goal_x_hi = 410 if want_n3 else 912
        goal_x_lo = 370 if want_n3 else 876
        on_g = 0
        for f in range(3800):
            st = session.state
            if int(st.health) <= 0 or _deadline_exceeded(deadline):
                break
            if int(st.room_id) != ROOM_AQUEDUCT or int(st.door_transition) != 0:
                ok_d, _ = skills._wait_door_transition(session, ROOM_AQUEDUCT, deadline=deadline)
                if ok_d and int(session.state.health) > 0:
                    return True, int(getattr(session, "frame", f0)) - f0, f"aqueduct_sand_n{'3' if want_n3 else '4'}"
                break
            x, vd = int(st.samus_x), int(st.vertical_direction)
            if x > goal_x_hi:
                # Going to n3: unspun (R held!) 6f-A / 2f-release sand-skip across n4 quicksand (cols 50..61, x=780..1010)!
                if want_n3 and 780 <= x <= 1010:
                    if f % 8 < 6:
                        _step(session, "LEFT", "B", "R", "A", reason="aq_sand_skip_a")
                    else:
                        _step(session, "LEFT", "B", "R", reason="aq_sand_skip_rel")
                    continue
                # Read-only enemy check for the 0xDBBF snail on r45 (ey >= 690): spin-jump cleanly over it!
                snail_near = False
                for i in range(16):
                    base = 0x0F78 + i * 0x40
                    if _read_u16(env, base, 0) == 0xDBBF and _read_u16(env, base + 0x14, 0) > 0:
                        ex = _read_u16(env, base + 2, 0)
                        ey = _read_u16(env, base + 6, 0)
                        if ey >= 690 and (x - 44 <= ex <= x + 12):
                            snail_near = True
                            break
                if snail_near:
                    if vd == 0:
                        _step(session, "LEFT", "B", "A", reason="aq_snail_jump") if f % 4 < 2 else _step(session, "LEFT", "B", reason="aq_snail_gap")
                    elif vd == 1:
                        _step(session, "LEFT", "B", "A", reason="aq_snail_rise")
                    else:
                        _step(session, "LEFT", "B", reason="aq_snail_over")
                else:
                    _step(session, "LEFT", "B", reason="aq_r45_left")
            elif x < goal_x_lo:
                _step(session, "RIGHT", reason="aq_sand_center")
            else:
                _step(session, reason="aq_sand_sink")

    _restore(session, snap0, f0)
    return False, 0, "aqueduct_hard_failed"


def solve_landing_site_spark_n3(
    session: Any,
    target_px: tuple[int, int],
    *,
    from_node: int | None = None,
    to_node: int | None = None,
    goal_kind: str = "door",
    lock_color: str | None = None,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Landing Site (``0x91F8``) ``n4/n1/n2 -> n3`` Shinespark climb to upper-right door ``(2296, 392)``.

    Works with **SpeedBooster ONLY** (99 HP, NO Morph, NO HiJump, NO SpaceJump):
    1. If starting east of the ``r41..r76`` bomb wall (``n4``, ``x >= 1860``): executes a 20-tile
       short-charge LEFT on ``r77``, sparks UP at ``x <= 1972`` onto ``r41`` ``(1864, 651)``, drops
       onto Samus's Ship hatch (``x=1144``), and refills HP to full (declining the Save prompt).
    2. Runs LEFT to ``x <= 460``, charges full blue speed RIGHT across the valley to ``x >= 960``
       (clear of the Ship at ``x=1056..1248``!), stores spark, and fires ``UP_RIGHT`` cleanly over
       both the Ship and ``r18..r20`` onto ``r26`` -> exits ``n3``. ZERO RAM writes.
    """
    _ = from_node
    env = getattr(session, "env", None)
    if env is None or not hasattr(env, "em") or _deadline_exceeded(deadline):
        return False, 0, "no_env"
    st0 = _sync(session)
    if (
        int(st0.room_id) != ROOM_LANDING_SITE
        or not (int(st0.equipped_items) & ram.SPEED_BOOSTER_MASK)
        or not (to_node == 3 or (int(target_px[0]) >= 2200 and int(target_px[1]) <= 460))
    ):
        return False, 0, "not_landing_site_spark_n3"

    f0 = int(getattr(session, "frame", 0))
    snap0 = env.em.get_state()

    # Stage 1: If east of the r41..r76 bomb wall (n4, x >= 1860), short-charge LEFT & spark UP onto r41 -> Ship!
    if int(session.state.samus_x) >= 1860 and int(session.state.samus_y) >= 800:
        ok_sc, _, _ = build_short_charge(
            session, "LEFT", store_on_charge=True, allow_stutter=True, allow_full=True,
            back_up_if_needed=False, deadline=deadline, jobs=jobs,
        )
        if not ok_sc:
            _restore(session, snap0, f0)
            return False, 0, "ls_n4_short_charge_failed"
        _step_for(session, 4, "UP", reason="ls_s1_stand")
        _step_for(session, 60, "LEFT", stop=lambda: int(session.state.samus_x) <= 1972, reason="ls_s1_align")
        ok_sp1, _, _ = store_and_fire_shinespark(
            session, "UP", stop_pred=lambda s: int(s.samus_y) <= 610, deadline=deadline,
        )
        if not ok_sp1:
            _restore(session, snap0, f0)
            return False, 0, "ls_s1_spark_failed"
        for _ in range(180):
            if _deadline_exceeded(deadline) or int(session.state.health) <= 0:
                break
            st = _step(session, "LEFT", reason="ls_land_r41")
            if int(st.vertical_direction) == 0 and int(st.samus_y) <= 665 and int(st.samus_x) <= 1930:
                break
        if int(session.state.samus_y) > 700 or int(session.state.health) <= 0:
            _restore(session, snap0, f0)
            return False, 0, "ls_r41_missed"

        # Drop LEFT off r41 directly onto Samus's Ship hatch (x=1144, y=1083) and refill HP!
        for _ in range(440):
            st = session.state
            if int(st.samus_x) <= 1148 and int(st.samus_y) >= 1080 and int(st.vertical_direction) == 0:
                break
            if int(st.health) <= 0 or _deadline_exceeded(deadline):
                break
            _step(session, "LEFT", "B", reason="ls_drop_to_ship")

    # If starting at top-left Gauntlet door n1 (x < 460, y < 1050), navigate past the Gauntlet wall into the valley!
    if int(session.state.samus_x) < 460 and int(session.state.samus_y) < 1050:
        reactive_nav.run_reactive_nav(
            session, (520, 1180), goal_kind="region", goal_radius_px=64.0,
            max_frames=720, stall_frames=220, restore_on_fail=False,
            capture_best_snapshot=False, deadline=deadline,
        )
        _step_for(
            session, 160,
            stop=lambda: int(session.state.samus_y) >= 1150 and int(session.state.vertical_direction) == 0,
            reason="ls_n1_land_valley",
        )

    # Refill at Ship if HP < 99 (diagonal UP_RIGHT spark from valley needs ~70 HP -> >=99 HP!).
    if int(session.state.health) < 99 and int(session.state.max_health) >= 99:
        for _ in range(280):
            st = session.state
            if abs(int(st.samus_x) - 1144) <= 2 and int(st.samus_y) <= 1096 and int(st.vertical_direction) == 0:
                break
            if int(st.health) <= 0 or _deadline_exceeded(deadline):
                break
            dx = "LEFT" if int(st.samus_x) > 1144 else "RIGHT"
            if int(st.samus_y) > 1110 and int(st.vertical_direction) == 0:
                _step(session, dx, "B", "A", reason="ls_hop_ship")
            else:
                _step(session, dx, reason="ls_align_ship")
        _step_for(session, 25, reason="ls_ship_wait")
        _step(session, "DOWN", reason="ls_ship_enter")
        for f in range(340):
            st = session.state
            gs = _read_u16(env, ram.ADDR_GAME_STATE, _GS_ORDINARY)
            if int(st.health) >= int(st.max_health) and gs == _GS_ORDINARY and f > 80 and int(st.pose) in (1, 2):
                break
            if _deadline_exceeded(deadline):
                break
            _step(session, "B", reason="ls_ship_decline") if (f > 50 and f % 12 == 0) else _step(session, reason="ls_ship_refill")

    if int(session.state.health) < 95:
        _restore(session, snap0, f0)
        return False, 0, f"ls_low_hp_for_spark:{session.state.health}"

    # Stage 2: Drop/run to left valley (x <= 460, y >= 1150) -> run RIGHT to blue speed at x >= 950 -> UP_RIGHT spark!
    for _ in range(360):
        st = session.state
        if int(st.samus_x) <= 465 and int(st.samus_y) >= 1150 and int(st.vertical_direction) == 0:
            break
        if int(st.health) <= 0 or _deadline_exceeded(deadline):
            break
        if int(st.samus_x) > 460:
            _step(session, "LEFT", "B", reason="ls_to_valley")
        else:
            _step(session, "RIGHT", "B", reason="ls_from_west")
    _step_for(session, 20, stop=lambda: int(session.state.vertical_direction) == 0, reason="ls_valley_settle")

    valley_snap = env.em.get_state()
    valley_f = int(getattr(session, "frame", f0))
    for sx_tgt in (950, 910, 990):
        if _deadline_exceeded(deadline):
            break
        _restore(session, valley_snap, valley_f)
        for _ in range(260):
            st = _step(session, "RIGHT", "B", reason="ls_s2_charge")
            if read_spark_wram(env)["speed_echoes"] >= ECHOES_FULL and int(st.samus_x) >= sx_tgt:
                break
        if read_spark_wram(env)["speed_echoes"] < ECHOES_FULL:
            continue
        _step_for(session, 6, "DOWN", stop=lambda: read_spark_wram(env)["spark_timer"] > 0, reason="ls_s2_store")
        _step_for(session, 4, "UP", reason="ls_s2_stand")
        ok_sp2, _, _ = store_and_fire_shinespark(
            session, "UP_RIGHT", stop_pred=lambda s: int(s.samus_y) <= 255, deadline=deadline,
        )
        if not ok_sp2:
            continue
        is_blue = not lock_color or lock_color.strip().lower() in ("blue", "open", "beam", "")
        for f in range(440):
            st = session.state
            if int(st.room_id) != ROOM_LANDING_SITE or int(st.door_transition) != 0:
                ok_d, _ = skills._wait_door_transition(session, ROOM_LANDING_SITE, deadline=deadline)
                if ok_d:
                    return True, int(getattr(session, "frame", f0)) - f0, f"landing_site_spark_n3:sx={sx_tgt}"
                break
            if int(st.health) <= 0 or _deadline_exceeded(deadline):
                break
            if int(st.samus_x) >= 2200 and int(st.samus_y) <= 440:
                if is_blue:
                    _step(session, "RIGHT", "X", reason="ls_n3_open") if f % 6 < 2 else _step(session, "RIGHT", "B", reason="ls_n3_enter")
                else:
                    if _finish_to_goal(
                        session, target_px, start_room_id=ROOM_LANDING_SITE, goal_kind=goal_kind,
                        lock_color=lock_color, max_frames=220, deadline=deadline,
                    ):
                        return True, int(getattr(session, "frame", f0)) - f0, f"landing_site_spark_n3_lock:sx={sx_tgt}"
                    break
            else:
                _step(session, "RIGHT", "B", reason="ls_n3_run")

    _restore(session, snap0, f0)
    return False, 0, "landing_site_spark_n3_failed"


def solve_botwoon_etank_suitless(
    session: Any,
    target_px: tuple[int, int],
    *,
    from_node: int | None = None,
    to_node: int | None = None,
    goal_kind: str = "item",
    lock_color: str | None = None,
    item_plm_slot: int | None = None,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Botwoon Energy Tank Room (``0xD7E4``) Suitless ``n4 -> n5/n1/n2/n3`` via Mid-Air Spring Ball Jump.

    Works suitless (ZERO Gravity Suit, ZERO HiJump, ZERO Bombs) with ``Morph + SpringBall``:
    1. Jumps cleanly over the ``col 86`` Yapping Maw pit onto ``col 83`` ``(1338..1346, 171)`` with 0 dmg.
    2. Executes :func:`execute_midair_spring_ball_jump` into ``r05 col 82`` ``(1316, 88)`` (temporarily
       disabling ``HiJump`` if equipped so timing is uniform across ``seed_3`` and ``suitless``).
    3. Navigates the ``r03..r05`` morph maze using centered underwater SpringBall climbs at ``col 73``
       (``x=1176``) and ``col 57`` (``x=920``): hops over ``col 54`` to drop down ``col 50`` onto ``n5``
       ``(808, 88)`` (or out ``r05 col 46`` to ``n1``), or drops down ``col 54 -> col 52`` for ``n2``/``n3``.
    ZERO RAM writes.
    """
    _ = from_node
    env = getattr(session, "env", None)
    if env is None or not hasattr(env, "em") or _deadline_exceeded(deadline):
        return False, 0, "no_env"
    st0 = _sync(session)
    if (
        int(st0.room_id) != ROOM_BOTWOON_ETANK
        or int(st0.samus_x) < 1320
        or not (int(st0.equipped_items) & ram.MORPH_BALL_MASK)
        or not (int(st0.collected_items) & ram.SPRING_BALL_MASK)
    ):
        return False, 0, "not_botwoon_etank_n4_sbj"

    want_n5 = (to_node == 5) or (goal_kind == "item")
    want_n1 = (to_node == 1) or (goal_kind == "door" and int(target_px[0]) <= 120)
    want_n2 = (to_node == 2) or (goal_kind == "door" and 600 <= int(target_px[0]) <= 760 and int(target_px[1]) >= 200)
    want_n3 = (to_node == 3) or (goal_kind == "door" and 800 <= int(target_px[0]) <= 960 and int(target_px[1]) >= 200)
    if not (want_n5 or want_n1 or want_n2 or want_n3):
        return False, 0, "unsupported_botwoon_target"

    f0 = int(getattr(session, "frame", 0))
    snap0 = env.em.get_state()
    item_base = _capture_item_base(session, ROOM_BOTWOON_ETANK, item_plm_slot) if want_n5 else None
    dis_hj = False

    def _restore_hj() -> None:
        nonlocal dis_hj
        if dis_hj and int(session.state.room_id) == ROOM_BOTWOON_ETANK and int(session.state.health) > 0:
            toggle_equipment_via_pause(session, ram.HI_JUMP_MASK, True, deadline=deadline)
            dis_hj = False

    # 1. Walk LEFT to x <= 1452 (pit edge), spin-jump over the Yapping Maw pit onto col 83 (1338..1346)!
    _step_for(
        session, 650, "LEFT", "B",
        stop=lambda: int(session.state.samus_x) <= 1452 or int(session.state.health) <= 0 or _deadline_exceeded(deadline),
        reason="bt_to_pit",
    )
    for f in range(180):
        if int(session.state.health) <= 0 or _deadline_exceeded(deadline):
            break
        st = _step(session, "LEFT", "B", "A", reason="bt_pit_jump") if f < 90 else _step(session, "LEFT", "B", reason="bt_pit_land")
        if int(st.samus_x) <= 1344:
            break
    _step_for(session, 70, stop=lambda: int(session.state.vertical_direction) == 0, reason="bt_settle_c83")
    for _ in range(120):
        x = int(session.state.samus_x)
        if 1338 <= x <= 1346 and int(session.state.vertical_direction) == 0:
            break
        if _deadline_exceeded(deadline):
            break
        _step(session, "LEFT" if x > 1346 else "RIGHT", reason="bt_align_c83")

    if int(session.state.samus_y) > 190 or int(session.state.health) <= 0:
        _restore(session, snap0, f0)
        return False, 0, f"bt_pit_failed:y={session.state.samus_y}"

    # 2. Disable HiJump after clearing the pit so SBJ timing matches identically across all loadouts!
    if int(session.state.equipped_items) & ram.HI_JUMP_MASK:
        ok_off, _ = toggle_equipment_via_pause(session, ram.HI_JUMP_MASK, False, deadline=deadline)
        dis_hj = ok_off

    ok_sbj, _, _ = execute_midair_spring_ball_jump(
        session, steer_dir="LEFT", target_px=(1312, 88), double=True, j1_frames=24, delay_a_fadein=1,
        stop_pred=lambda s: int(s.samus_x) <= 1318 and int(s.samus_y) <= 95,
        deadline=deadline, jobs=jobs,
    )
    if not ok_sbj or int(session.state.samus_y) > 98 or int(session.state.samus_x) > 1326:
        _restore(session, snap0, f0)
        return False, 0, "bt_sbj_r05_failed"

    def _climb_1tile_col(col_cx: int) -> bool:
        for _ in range(200):
            st_c = session.state
            if abs(int(st_c.samus_x) - col_cx) <= 1 and int(st_c.velocity_x) == 0:
                break
            if _deadline_exceeded(deadline) or int(st_c.health) <= 0:
                return False
            if int(st_c.samus_x) > col_cx:
                _step(session, "LEFT", reason="bt_col_l")
            elif int(st_c.samus_x) < col_cx:
                _step(session, "RIGHT", reason="bt_col_r")
            else:
                _step(session, reason="bt_col_stop")
        for f in range(95):
            if _deadline_exceeded(deadline) or int(session.state.health) <= 0:
                return False
            st_c = _step(session, "A", reason="bt_col_up") if f < 34 else _step(session, "LEFT", "A", reason="bt_col_over")
            if int(st_c.samus_x) <= col_cx - 10 and int(st_c.samus_y) <= 62:
                return True
        return False

    # 3. Traverse r05 -> climb col 73 -> r03 -> drop col 67 -> r05 -> climb col 57 -> r03!
    _step_for(
        session, 480, "LEFT", "B",
        stop=lambda: int(session.state.samus_x) <= 1177 or _deadline_exceeded(deadline),
        reason="bt_to_c73",
    )
    if not _climb_1tile_col(1176):
        _restore(session, snap0, f0)
        return False, 0, "bt_col73_failed"
    _step_for(
        session, 680, "LEFT", "B",
        stop=lambda: (int(session.state.samus_x) <= 921 and int(session.state.samus_y) >= 84) or _deadline_exceeded(deadline),
        reason="bt_to_c57",
    )
    if not _climb_1tile_col(920):
        _restore(session, snap0, f0)
        return False, 0, "bt_col57_failed"

    # 4. Finish based on target node!
    if want_n5 or want_n1:
        # Hop over col 54 trapdoor (x=864..879) at x <= 882 so we stay on r03 into col 50!
        _step_for(
            session, 140, "LEFT", "B",
            stop=lambda: (int(session.state.samus_x) <= 882 and int(session.state.vertical_direction) == 0) or _deadline_exceeded(deadline),
            reason="bt_to_c54_edge",
        )
        _step_for(session, 22, "LEFT", "A", reason="bt_hop_c54")
        if want_n5:
            for _ in range(380):
                if _deadline_exceeded(deadline) or int(session.state.health) <= 0:
                    break
                st = _step(session, "LEFT", "B", reason="bt_roll_n5")
                if (item_base is not None and _item_collected(session, item_base)) or (
                    item_base is None and math.hypot(int(st.samus_x) - target_px[0], int(st.samus_y) - target_px[1]) <= 18.0
                ):
                    if dis_hj:
                        _dismiss_item_fanfare(session, max_frames=380, deadline=deadline)
                        _restore_hj()
                    return True, int(getattr(session, "frame", f0)) - f0, "botwoon_etank_n4_n5_ok"
        else:
            # Roll LEFT out of r05 west exit (x <= 720), stand up, restore HiJump, and finish to n1!
            for f in range(600):
                st = session.state
                if int(st.samus_x) <= 710 or _deadline_exceeded(deadline) or int(st.health) <= 0:
                    break
                if _read_u16(env, ram.ADDR_GAME_STATE, _GS_ORDINARY) != _GS_ORDINARY or _read_u16(env, _ADDR_ITEM_FANFARE, 0) != 0:
                    _step(session, "A", reason="bt_n5_fanfare") if f % 4 == 0 else _step(session, reason="bt_n5_fanfare")
                    continue
                _step(session, "LEFT", "B", reason="bt_exit_west")
            _stand_up_clean(session, max_frames=24)
            _restore_hj()
            if _finish_to_goal(
                session, target_px, start_room_id=ROOM_BOTWOON_ETANK, goal_kind=goal_kind,
                lock_color=lock_color, max_frames=1400, deadline=deadline,
            ):
                return True, int(getattr(session, "frame", f0)) - f0, "botwoon_etank_n4_n1_ok"
    else:
        # want_n2 / want_n3: drop straight down col 54 -> col 52 (x=840) onto lower sand floor, then sink into n2/n3!
        _step_for(
            session, 420, "LEFT", "B",
            stop=lambda: int(session.state.samus_y) >= 185 or _deadline_exceeded(deadline),
            reason="bt_drop_c52",
        )
        _stand_up_clean(session, max_frames=24)
        _restore_hj()
        tx_goal = 680 if want_n2 else 872
        for _ in range(900):
            st = session.state
            if int(st.room_id) != ROOM_BOTWOON_ETANK or int(st.door_transition) != 0:
                ok_d, _ = skills._wait_door_transition(session, ROOM_BOTWOON_ETANK, deadline=deadline)
                if ok_d:
                    return True, int(getattr(session, "frame", f0)) - f0, f"botwoon_etank_n4_n{'2' if want_n2 else '3'}_ok"
                break
            if int(st.health) <= 0 or _deadline_exceeded(deadline):
                break
            x = int(st.samus_x)
            if x > tx_goal + 16:
                _step(session, "LEFT", "B", reason="bt_sand_l")
            elif x < tx_goal - 16:
                _step(session, "RIGHT", "B", reason="bt_sand_r")
            else:
                _step(session, reason="bt_sand_sink")

    _restore(session, snap0, f0)
    return False, 0, "botwoon_etank_suitless_failed"


def solve_fish_tank_n3_n2(
    session: Any,
    target_px: tuple[int, int],
    *,
    from_node: int | None = None,
    to_node: int | None = None,
    goal_kind: str = "door",
    lock_color: str | None = None,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Fish Tank (``0xD017``) ``n3 -> n2`` Suitless Bootless crossing & bottom-pirate laser dodge.

    Works across ALL non-Gravity loadouts (``start`` 0 items through ``speed``/``suitless`` + ``seed_5`` 67 HP):
    1. Temporarily disables ``HiJump`` if equipped (exact ``Suitless Bootless`` ceiling clearance).
    2. Jumps LEFT from ``n3`` ``r08 col 55`` (``x=886``) and mid-air unspins (``UP``) at ``x <= 824``
       onto ``r08 col 51`` ``(822, 107)``.
    3. Walks down the ``r09`` slope to ``x <= 774`` and executes a full spin-jump ``LEFT+B+A`` directly
       over the ``r15`` pirate onto ``r11 col 37`` ``(594, 155)``, then re-enables ``HiJump``.
    4. Drops down the ``cols 23..31`` shaft avoiding both wall pirates, hops over bottom pirate lasers
       using read-only enemy-projectile WRAM tracking, and exits ``n2`` ``(1016, 648)``. ZERO RAM writes.
    """
    _ = (from_node, to_node, jobs)
    env = getattr(session, "env", None)
    if env is None or not hasattr(env, "em") or _deadline_exceeded(deadline):
        return False, 0, "no_env"
    st0 = _sync(session)
    if int(st0.room_id) != ROOM_FISH_TANK or int(st0.samus_x) < 840 or int(st0.samus_y) > 160:
        return False, 0, "not_fish_tank_n3"

    f0 = int(getattr(session, "frame", 0))
    snap0 = env.em.get_state()
    dis_hj = False
    if int(st0.equipped_items) & ram.HI_JUMP_MASK:
        ok_off, _ = toggle_equipment_via_pause(session, ram.HI_JUMP_MASK, False, deadline=deadline)
        dis_hj = ok_off

    # 1. Land on r08 col 55..56 -> walk to x<=886 -> spin-jump LEFT & unspin (UP) at x<=824 onto r08 col 51!
    _step_for(session, 60, stop=lambda: int(session.state.vertical_direction) == 0, reason="ft_land_n3")
    _step_for(session, 140, "LEFT", stop=lambda: int(session.state.samus_x) <= 886, reason="ft_edge_c55")
    unspun = False
    for f in range(140):
        x = int(session.state.samus_x)
        if x <= 824 and not unspun:
            st = _step(session, "UP", reason="ft_unspin_c51")
            unspun = True
        elif x <= 824:
            st = _step(session, reason="ft_drop_c51")
        elif f < 40:
            st = _step(session, "LEFT", "A", reason="ft_jump_c51")
        else:
            st = _step(session, "LEFT", reason="ft_glide_c51")
        if f > 12 and int(st.vertical_direction) == 0:
            break

    # 2. Walk down r09 slope to x <= 774 -> full spin-jump LEFT+B+A over pirate directly onto r11 col 37 (594, 155)!
    _step_for(
        session, 140, "LEFT",
        stop=lambda: int(session.state.samus_x) <= 774 or int(session.state.vertical_direction) != 0,
        reason="ft_slope_c49",
    )
    for f in range(220):
        st = _step(session, "LEFT", "B", "A", reason="ft_jump_r11") if f < 95 else _step(session, "LEFT", "B", reason="ft_land_r11")
        if f > 20 and int(st.vertical_direction) == 0:
            break

    if int(session.state.samus_x) > 635 or int(session.state.samus_y) > 200 or int(session.state.health) <= 0:
        _restore(session, snap0, f0)
        return False, 0, f"ft_r11_missed:pos=({session.state.samus_x},{session.state.samus_y})"

    # Restore HiJump on safe r11 ledge before dropping down the shaft!
    if dis_hj:
        toggle_equipment_via_pause(session, ram.HI_JUMP_MASK, True, deadline=deadline)
        dis_hj = False

    # 3. Walk to x<=535 (brings the col-26 pirate on-screen while safe at y~195!),
    #    phase-sync past its shot cycle, drop down cols 23..31, dodge bottom lasers, and exit n2!
    _step_for(
        session, 140, "LEFT",
        stop=lambda: int(session.state.samus_x) <= 535 or int(session.state.health) <= 0 or _deadline_exceeded(deadline),
        reason="ft_perch_x535",
    )
    is_blue = not lock_color or lock_color.strip().lower() in ("blue", "open", "beam", "")
    r11_snap = env.em.get_state()
    r11_f = int(getattr(session, "frame", f0))
    for wait_r11 in (0, 150, 75, 210):
        if _deadline_exceeded(deadline):
            break
        if wait_r11 > 0:
            _restore(session, r11_snap, r11_f)
            _step_for(session, wait_r11, reason="ft_pirate_phase_wait")
        on_g = 0
        for f in range(2800):
            st = session.state
            if int(st.health) <= 0 or _deadline_exceeded(deadline):
                break
            if int(st.room_id) != ROOM_FISH_TANK or int(st.door_transition) != 0:
                ok_d, _ = skills._wait_door_transition(session, ROOM_FISH_TANK, deadline=deadline)
                if ok_d and int(session.state.health) > 0:
                    return True, int(getattr(session, "frame", f0)) - f0, f"fish_tank_n3_n2_ok:w={wait_r11}"
                break
            x, y, vd = int(st.samus_x), int(st.samus_y), int(st.vertical_direction)
            if y < 600:
                if y < 340:
                    if x > 492:
                        _step(session, "LEFT", reason="ft_shaft_hi_l")
                    elif x < 466:
                        _step(session, "RIGHT", reason="ft_shaft_hi_r")
                    else:
                        _step(session, reason="ft_shaft_hi_drop")
                elif y < 540:
                    if x > 440:
                        _step(session, "LEFT", reason="ft_shaft_lo_l")
                    elif x < 395:
                        _step(session, "RIGHT", reason="ft_shaft_lo_r")
                    else:
                        _step(session, reason="ft_shaft_lo_drop")
                else:
                    _step(session, "RIGHT", "B", reason="ft_shaft_exit_r")
                continue

            # Bottom corridor (y >= 600): read-only enemy laser tracking to dodge with 0 damage!
            max_px = -999
            for i in range(18):
                if _read_u16(env, _ADDR_EPROJ_ID + i * 2, 0) != 0:
                    px = _read_u16(env, _ADDR_EPROJ_X + i * 2, 0)
                    if px <= x + 10 and px > max_px:
                        max_px = px
            if x < 740:
                d = "LEFT" if (x >= 560 and max_px >= x - 75) else "RIGHT"
                if vd == 0:
                    on_g += 1
                    _step(session, d, "B", reason="ft_hop_gap") if on_g <= 1 else _step(session, d, "B", "A", reason="ft_hop_laser")
                elif vd == 1:
                    on_g = 0
                    _step(session, d, "B", "A", reason="ft_hop_rise")
                else:
                    on_g = 0
                    _step(session, d, "B", reason="ft_hop_fall")
            elif x < 920:
                _step(session, "RIGHT", "B", "X", reason="ft_corridor_shoot") if f % 14 < 2 else _step(session, "RIGHT", "B", reason="ft_corridor_r")
            else:
                if is_blue:
                    _step(session, "RIGHT", "X", reason="ft_n2_open") if f % 6 < 2 else _step(session, "RIGHT", reason="ft_n2_enter")
                else:
                    if _finish_to_goal(
                        session, target_px, start_room_id=ROOM_FISH_TANK, goal_kind=goal_kind,
                        lock_color=lock_color, max_frames=260, deadline=deadline,
                    ):
                        return True, int(getattr(session, "frame", f0)) - f0, f"fish_tank_n3_n2_lock_ok:w={wait_r11}"
                    break

    _restore(session, snap0, f0)
    return False, 0, "fish_tank_n3_n2_failed"


# ---------------------------------------------------------------------------
# Section 4: Top-Level Wave 2 Dispatch Interface
# ---------------------------------------------------------------------------


def try_hard_speed_solver(
    session: Any,
    target_px: tuple[int, int],
    *,
    room_id: int,
    from_node: int | None = None,
    to_node: int | None = None,
    goal_kind: str = "door",
    strat_names: Sequence[str] = (),
    lock_color: str | None = None,
    item_plm_slot: int | None = None,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Unified Wave-2 dispatch entry point for Hard speed & suitless solvers.

    Inspects ``(room_id, from_node, to_node, goal_kind, strat_names, live_state)``
    and routes cleanly to the matching specialized or generalized solver. Restores
    the live snapshot untouched if no solver succeeds. ZERO RAM writes.
    """
    env = getattr(session, "env", None)
    if env is None or not hasattr(env, "em") or _deadline_exceeded(deadline):
        return False, 0, "no_env_or_deadline"

    st0 = _sync(session)
    rid = int(room_id)
    eff_jobs = _clamp_jobs(jobs)
    low_strats = " ".join(str(s).lower() for s in strat_names)
    has_grav = bool(int(st0.equipped_items) & ram.GRAVITY_MASK)
    has_speed = bool(int(st0.equipped_items) & ram.SPEED_BOOSTER_MASK)
    has_morph = bool(int(st0.equipped_items) & ram.MORPH_BALL_MASK)
    w0 = read_spark_wram(env)

    # 1. Exact verified Hard room notables (highest precision first):
    if rid == ROOM_EARLY_SUPERS and has_morph and not has_speed and (
        int(target_px[0]) >= 540 or to_node == 4 or (goal_kind == "item" and int(target_px[1]) <= 180)
    ):
        ok, frames, det = solve_early_supers_mockball(
            session, target_px, from_node=from_node, to_node=to_node,
            goal_kind=goal_kind, lock_color=lock_color, item_plm_slot=item_plm_slot,
            deadline=deadline, jobs=eff_jobs,
        )
        if ok:
            return True, frames, det

    if rid == ROOM_ICE_BEAM_GATE and has_morph and not has_speed and int(st0.samus_x) >= 1500 and int(target_px[0]) < int(st0.samus_x) - 200:
        ok, frames, det = solve_ice_beam_gate_mockball(
            session, target_px, from_node=from_node, to_node=to_node,
            goal_kind=goal_kind, lock_color=lock_color, item_plm_slot=item_plm_slot,
            deadline=deadline, jobs=eff_jobs,
        )
        if ok:
            return True, frames, det

    if rid == ROOM_CROCOMIRE_SPEEDWAY and int(target_px[0]) <= 400 and (w0["spark_timer"] > 0 or w0["speed_echoes"] >= ECHOES_FULL):
        ok, frames, det = solve_crocomire_speedway_reverse_spark(
            session, target_px, from_node=from_node, to_node=to_node,
            goal_kind=goal_kind, lock_color=lock_color, deadline=deadline, jobs=eff_jobs,
        )
        if ok:
            return True, frames, det

    if rid == ROOM_WEST_CACTUS_ALLEY and not has_grav and int(st0.samus_y) > 180:
        ok, frames, det = solve_west_cactus_alley_suitless(
            session, target_px, goal_kind=goal_kind, lock_color=lock_color,
            deadline=deadline, jobs=eff_jobs,
        )
        if ok:
            return True, frames, det

    if rid == ROOM_EAST_CACTUS_ALLEY and not has_grav:
        ok, frames, det = solve_east_cactus_alley_suitless(
            session, target_px, from_node=from_node, to_node=to_node,
            goal_kind=goal_kind, lock_color=lock_color, deadline=deadline, jobs=eff_jobs,
        )
        if ok:
            return True, frames, det

    if rid == ROOM_WEST_SAND_PIT and (
        to_node == 4 or goal_kind == "item" or "sand" in low_strats or "turn" in low_strats
    ):
        ok, frames, det = solve_west_sand_pit(
            session, target_px, from_node=from_node, to_node=to_node,
            goal_kind=goal_kind, lock_color=lock_color, item_plm_slot=item_plm_slot,
            deadline=deadline, jobs=eff_jobs,
        )
        if ok:
            return True, frames, det

    if rid == ROOM_MAIN_STREET and not has_grav:
        ok, frames, det = solve_main_street_suitless(
            session, target_px, from_node=from_node, to_node=to_node,
            goal_kind=goal_kind, lock_color=lock_color, item_plm_slot=item_plm_slot,
            deadline=deadline, jobs=eff_jobs,
        )
        if ok:
            return True, frames, det

    if rid == ROOM_CRAB_SHAFT and not has_grav and int(st0.samus_y) >= 580 and int(target_px[1]) <= 180:
        ok, frames, det = solve_crab_shaft_suitless(
            session, target_px, from_node=from_node, to_node=to_node,
            goal_kind=goal_kind, lock_color=lock_color, deadline=deadline, jobs=eff_jobs,
        )
        if ok:
            return True, frames, det

    if rid == ROOM_PANTS_ROOM and not has_grav and int(st0.samus_y) >= 860 and int(target_px[1]) >= 860:
        ok, frames, det = solve_pants_room_crossing(
            session, target_px, from_node=from_node, to_node=to_node,
            goal_kind=goal_kind, lock_color=lock_color, deadline=deadline, jobs=eff_jobs,
        )
        if ok:
            return True, frames, det

    if rid == ROOM_MOAT and goal_kind == "item" and (to_node == 3 or (180 <= int(target_px[0]) <= 290 and 100 <= int(target_px[1]) <= 200)):
        ok, frames, det = solve_moat_item_jump(
            session, target_px, from_node=from_node, to_node=to_node,
            goal_kind=goal_kind, item_plm_slot=item_plm_slot, deadline=deadline, jobs=eff_jobs,
        )
        if ok:
            return True, frames, det

    if (
        rid == ROOM_BOWLING_ALLEY
        and has_morph
        and (bool(int(st0.equipped_items) & ram.BOMBS_MASK) or int(st0.power_bombs) >= 2)
        and (to_node == 4 or (goal_kind == "item" and int(target_px[0]) >= 900 and int(target_px[1]) >= 580))
        and (from_node == 3 or (240 <= int(st0.samus_x) <= 420 and 580 <= int(st0.samus_y) <= 680))
    ):
        ok, frames, det = solve_bowling_alley_n3_n4(
            session, target_px, from_node=from_node, to_node=to_node,
            goal_kind=goal_kind, item_plm_slot=item_plm_slot, deadline=deadline, jobs=eff_jobs,
        )
        if ok:
            return True, frames, det

    if (
        rid == ROOM_BOWLING_ALLEY
        and has_morph
        and (from_node == 2 or (int(st0.samus_x) <= 160 and 340 <= int(st0.samus_y) <= 440))
        and (
            to_node in (3, 4)
            or (goal_kind == "door" and int(target_px[0]) <= 320 and int(target_px[1]) >= 580)
            or (goal_kind == "item" and int(target_px[0]) >= 900 and int(target_px[1]) >= 580)
        )
    ):
        ok, frames, det = solve_bowling_alley_n2_ride(
            session, target_px, from_node=from_node, to_node=to_node,
            goal_kind=goal_kind, lock_color=lock_color, item_plm_slot=item_plm_slot,
            deadline=deadline, jobs=eff_jobs,
        )
        if ok:
            return True, frames, det

    if (
        rid == ROOM_MT_EVEREST
        and has_morph
        and not has_grav
        and int(st0.samus_y) <= 580
        and (to_node == 6 or (int(target_px[0]) <= 310 and 580 <= int(target_px[1]) <= 680))
    ):
        ok, frames, det = solve_mt_everest_morph_drop(
            session, target_px, from_node=from_node, to_node=to_node,
            goal_kind=goal_kind, lock_color=lock_color, deadline=deadline, jobs=eff_jobs,
        )
        if ok:
            return True, frames, det

    if (
        rid == ROOM_PLASMA_SPARK
        and 840 <= int(st0.samus_y) <= 940
        and int(target_px[1]) <= 460
        and (to_node == 4 or int(target_px[0]) >= 680)
    ):
        ok, frames, det = solve_plasma_spark_climb(
            session, target_px, from_node=from_node, to_node=to_node,
            goal_kind=goal_kind, lock_color=lock_color, deadline=deadline, jobs=eff_jobs,
        )
        if ok:
            return True, frames, det

    if (
        rid == ROOM_PLASMA_SPARK
        and int(st0.samus_x) <= 260
        and 620 <= int(st0.samus_y) <= 780
        and (to_node in (3, 4) or int(target_px[0]) >= 680)
    ):
        ok, frames, det = solve_plasma_spark_n1_traverse(
            session, target_px, from_node=from_node, to_node=to_node,
            goal_kind=goal_kind, lock_color=lock_color, deadline=deadline, jobs=eff_jobs,
        )
        if ok:
            return True, frames, det

    if (
        rid == ROOM_MARIDIA_TUBE
        and not has_grav
        and int(st0.samus_y) >= 580
        and 340 <= int(target_px[1]) <= 440
    ):
        ok, frames, det = solve_maridia_tube_climb(
            session, target_px, from_node=from_node, to_node=to_node,
            goal_kind=goal_kind, lock_color=lock_color, deadline=deadline, jobs=eff_jobs,
        )
        if ok:
            return True, frames, det

    if rid == ROOM_AQUEDUCT and (
        (
            goal_kind == "item"
            and has_speed
            and (to_node in (7, 8) or (int(target_px[0]) >= 1180 and int(target_px[1]) <= 200))
            and int(st0.samus_y) >= 600
            and (has_grav or w0["speed_flag"] > 0 or w0["speed_echoes"] >= 1)
        )
        or (
            goal_kind == "door"
            and (to_node in (3, 4) or int(target_px[1]) >= 720)
        )
    ):
        ok, frames, det = solve_aqueduct_hard(
            session, target_px, from_node=from_node, to_node=to_node,
            goal_kind=goal_kind, lock_color=lock_color, item_plm_slot=item_plm_slot,
            deadline=deadline, jobs=eff_jobs,
        )
        if ok:
            return True, frames, det

    if (
        rid == ROOM_LANDING_SITE
        and goal_kind == "door"
        and has_speed
        and (to_node == 3 or (int(target_px[0]) >= 2200 and int(target_px[1]) <= 460))
    ):
        ok, frames, det = solve_landing_site_spark_n3(
            session, target_px, from_node=from_node, to_node=to_node,
            goal_kind=goal_kind, lock_color=lock_color, deadline=deadline, jobs=eff_jobs,
        )
        if ok:
            return True, frames, det

    if (
        rid == ROOM_BOTWOON_ETANK
        and not has_grav
        and has_morph
        and bool(int(st0.collected_items) & ram.SPRING_BALL_MASK)
        and int(st0.samus_x) >= 1320
        and (goal_kind == "item" or to_node in (1, 2, 3, 5))
    ):
        ok, frames, det = solve_botwoon_etank_suitless(
            session, target_px, from_node=from_node, to_node=to_node,
            goal_kind=goal_kind, lock_color=lock_color, item_plm_slot=item_plm_slot,
            deadline=deadline, jobs=eff_jobs,
        )
        if ok:
            return True, frames, det

    if (
        rid == ROOM_FISH_TANK
        and not has_grav
        and goal_kind == "door"
        and int(st0.samus_x) >= 840
        and int(st0.samus_y) <= 160
        and (to_node == 2 or (int(target_px[0]) >= 940 and int(target_px[1]) >= 600))
    ):
        ok, frames, det = solve_fish_tank_n3_n2(
            session, target_px, from_node=from_node, to_node=to_node,
            goal_kind=goal_kind, lock_color=lock_color, deadline=deadline, jobs=eff_jobs,
        )
        if ok:
            return True, frames, det

    # 2. Generalized Mockball (strat-guided or crumble corridor without SpeedBooster):
    want_mockball = any(k in low_strats for k in _MOCKBALL_STRAT_KEYWORDS) or (
        rid in _MOCKBALL_ROOMS and has_morph and not has_speed
    )
    if want_mockball and has_morph:
        ok, frames, det = solve_generic_mockball(
            session, target_px, room_id=rid, goal_kind=goal_kind,
            lock_color=lock_color, item_plm_slot=item_plm_slot,
            deadline=deadline, jobs=eff_jobs,
        )
        if ok:
            return True, frames, det

    # 3. Generalized Short-Charge / Multi-Direction / Mid-Air / Water Shinespark:
    want_spark = (
        any(k in low_strats for k in _SHINESPARK_STRAT_KEYWORDS)
        or w0["spark_timer"] > 0
        or (has_speed and rid in (ROOM_MOAT, ROOM_WEST_OCEAN, ROOM_GAUNTLET_ETANK, ROOM_AQUEDUCT, ROOM_BOWLING_ALLEY))
    )
    if want_spark and (has_speed or w0["spark_timer"] > 0):
        ok, frames, det = solve_short_charge_or_spark(
            session, target_px, room_id=rid, from_node=from_node, to_node=to_node,
            goal_kind=goal_kind, lock_color=lock_color, item_plm_slot=item_plm_slot,
            strat_names=strat_names, deadline=deadline, jobs=eff_jobs,
        )
        if ok:
            return True, frames, det

    # 4. Generalized Suitless Lava/Acid Dive:
    if (rid in _LAVA_DIVE_ROOMS or "lava" in low_strats or "acid" in low_strats) and not has_grav:
        ok, frames, det = execute_suitless_lava_dive(
            session, target_px, from_node=from_node, to_node=to_node,
            lock_color=lock_color, deadline=deadline, jobs=eff_jobs,
        )
        if ok:
            return True, frames, det

    # 5. Generalized Suitless Maridia / Gravity Jump / Water Bounce climbs:
    if (rid in _SUITLESS_WATER_ROOMS or any(k in low_strats for k in _SUITLESS_STRAT_KEYWORDS)) and (
        not has_grav or "gravity jump" in low_strats
    ):
        ok, frames, det = climb_suitless_water(
            session, target_px, goal_kind=goal_kind, lock_color=lock_color,
            item_plm_slot=item_plm_slot, deadline=deadline, jobs=eff_jobs,
        )
        if ok:
            return True, frames, det

    return False, 0, "no_hard_speed_solver_matched"


__all__ = [
    "EQUIPMENT_MENU_POS",
    "SHINESPARK_DIRECTION_AIM",
    "build_short_charge",
    "climb_suitless_water",
    "execute_gravity_jump",
    "execute_midair_spring_ball_jump",
    "execute_mockball",
    "execute_sand_turnaround_pickup",
    "execute_space_jump_water_bounce",
    "execute_speedy_jump",
    "execute_suitless_lava_dive",
    "solve_aqueduct_hard",
    "solve_botwoon_etank_suitless",
    "solve_bowling_alley_n2_ride",
    "solve_bowling_alley_n3_n4",
    "solve_crab_shaft_suitless",
    "solve_crocomire_speedway_reverse_spark",
    "solve_early_supers_mockball",
    "solve_east_cactus_alley_suitless",
    "solve_fish_tank_n3_n2",
    "solve_generic_mockball",
    "solve_ice_beam_gate_mockball",
    "solve_landing_site_spark_n3",
    "solve_main_street_suitless",
    "solve_maridia_tube_climb",
    "solve_moat_item_jump",
    "solve_mt_everest_morph_drop",
    "solve_pants_room_crossing",
    "solve_plasma_spark_climb",
    "solve_plasma_spark_n1_traverse",
    "solve_short_charge_or_spark",
    "solve_west_cactus_alley_suitless",
    "solve_west_sand_pit",
    "store_and_fire_shinespark",
    "toggle_equipment_via_pause",
    "try_hard_speed_solver",
    "water_shinecharge",
]
