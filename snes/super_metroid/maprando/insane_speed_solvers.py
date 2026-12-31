"""Map Rando Insane+ speed, shinespark, speedball, temporary-blue, spike-suit, and flash-suit solvers.

Clean-track contract: ZERO RAM writes anywhere in this module (strictly read-only
WRAM + Clean SNES controller inputs + rollout snapshot save/restore on ``env.em``,
never under ``LiveGuardEnv``). ZERO opposing D-pad (``L+R`` or ``U+D``).

Public dispatch surface for ``insane_registry.py``:
- :func:`can_handle_insane_speed`
- :func:`try_insane_speed_solver`

Reusable Insane+ Clean primitives:
- :func:`build_ultra_short_charge` — NTSC <=13-tile (down to ~10.2-tile stutter) / <=14-tile heated short charge
- :func:`execute_speedball` — <=15-tile Speedball morph (``canSpeedball``, smashes bomb/speed blocks without Bombs)
- :func:`execute_bounce_ball` — Suitless Bounce Ball across lava/water (``canBounceBall``)
- :func:`execute_stutter_water_shinecharge` — Suitless underwater Stutter Water Shinecharge (``canStutterWaterShineCharge``)
- :func:`enter_temporary_blue` — Standing Temporary Blue via Speedball -> L+R soft unmorph (``canTemporaryBlue``)
- :func:`chain_temporary_blue_hop` / :func:`execute_temporary_blue_chain` — Multi-hop Chained Temporary Blue (``canChainTemporaryBlue``)
- :func:`execute_spike_suit` — Frame-exact morphed spike-hit Spike Suit -> Permanent Flash Suit ``$0A68 == 1`` (``canSpikeSuit``)
- :func:`carry_flash_suit_through_door` / :func:`fire_flash_suit_spark` — Door-crossing Flash Suit carry + zero-runway spark (``canCarryFlashSuit``)
- :func:`execute_blue_space_jump` — Closed-loop Blue Space Jump maintaining ``speed_echoes == 4`` mid-air (``canBlueSpaceJump``)
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
import math
import time
from typing import Any

import numpy as np

from super_metroid import ram
from super_metroid.maprando import hard_climb_solvers as hc
from super_metroid.maprando import hard_glitch_solvers as hg
from super_metroid.maprando import hard_speed_solvers as hs
from super_metroid.maprando import insane_movement_solvers as im
from super_metroid.maprando import reactive_nav, skills
from super_metroid.maprando.live import is_live_guarded_env
from super_metroid.routes.controller_common import CROUCH_POSES
from super_metroid.routes.runtime import buttons, idle_action
from super_metroid.routes.skills.shinespark import (
    ECHOES_FULL,
    KNOCKBACK_POSES,
    crouch_store,
    read_spark_wram,
)
from super_metroid.routes.skills.shinespark_plans import short_charge_plan

# ---------------------------------------------------------------------------
# Room IDs, WRAM addresses (read-only), and pose sets
# ---------------------------------------------------------------------------

ROOM_BUSINESS_CENTER = 0xA7DE
ROOM_UPPER_NORFAIR_FARMING = 0xAF72
ROOM_BRINSTAR_PRE_MAP = 0x9B9D
ROOM_MORPH_BALL = 0x9E9F
ROOM_BRINSTAR_RESERVE_TANK = 0x9C07
ROOM_SPONGE_BATH = 0xCD5C
ROOM_CRAB_MAZE = 0x957D
ROOM_MAIN_STREET = 0xCFC9
ROOM_AQUEDUCT = 0xD5A7
ROOM_BOTWOON_ETANK = 0xD7E4
ROOM_LANDING_SITE = 0x91F8
ROOM_MISSION_IMPOSSIBLE = 0x9E11
ROOM_BLUE_BRINSTAR_BOULDER = 0xA1AD
ROOM_KRAID_EYE_DOOR = 0xA56B
ROOM_RED_BRINSTAR_FIREFLEA = 0xA293
ROOM_NOOB_BRIDGE = 0x9FBA
ROOM_LAVA_DIVE = 0xAF14
ROOM_SPIKY_PLATFORMS = 0xAE07
ROOM_BOWLING_ALLEY = 0xC98E
ROOM_MT_EVEREST = 0xD0B9
ROOM_WEST_OCEAN = 0x93FE
ROOM_DACHORA = 0x9CB3
ROOM_SPEED_BOOSTER_HALL = 0xACF0
ROOM_CROCOMIRE_SPEEDWAY = 0xA923
ROOM_MAMA_TURTLE = 0xD055
ROOM_PLASMA_SPARK = 0xD340

_ADDR_SPECIAL_PALETTE_TYPE = 0x0ACC  # 1 = shinecharge/flash, 6 = spark windup/fly
_ADDR_RESERVE_MODE = 0x09C0          # 1 = AUTO, 2 = MANUAL
_ADDR_RESERVE_ENERGY = 0x09D6
_ADDR_PAUSE_MENU_INDEX = 0x0727
_ADDR_EQUIP_COL = 0x0755
_ADDR_EQUIP_ROW = 0x0756
_ADDR_INVULN_TIMER = 0x18A8
_ADDR_KNOCKBACK_TIMER = 0x18AA
_ADDR_FX1_LIQUID_Y = 0x195E
_ADDR_FX1_HAZARD_Y = 0x1962
_ADDR_FX1_KIND = 0x196E

_STANDING_POSES: frozenset[int] = frozenset({1, 2, 3, 4, 5, 6, 7, 8})
_MORPH_POSES: frozenset[int] = frozenset({29, 30, 31, 49, 50, 65, 66, 121, 122})
_WINDUP_POSES: frozenset[int] = frozenset({199, 200})
_FLY_SPARK_POSES: frozenset[int] = frozenset({201, 202, 203, 204, 205, 206})
_ANY_SPARK_POSES: frozenset[int] = _WINDUP_POSES | _FLY_SPARK_POSES

_INSANE_SPEED_ROOMS: frozenset[int] = frozenset({
    ROOM_BUSINESS_CENTER,
    ROOM_UPPER_NORFAIR_FARMING,
    ROOM_BRINSTAR_PRE_MAP,
    ROOM_MORPH_BALL,
    ROOM_BRINSTAR_RESERVE_TANK,
    ROOM_SPONGE_BATH,
    ROOM_CRAB_MAZE,
    ROOM_LANDING_SITE,
    ROOM_MISSION_IMPOSSIBLE,
    ROOM_BLUE_BRINSTAR_BOULDER,
    ROOM_KRAID_EYE_DOOR,
    ROOM_LAVA_DIVE,
    ROOM_SPIKY_PLATFORMS,
    ROOM_WEST_OCEAN,
    ROOM_DACHORA,
    ROOM_AQUEDUCT,
    ROOM_BOWLING_ALLEY,
    ROOM_SPEED_BOOSTER_HALL,
    ROOM_CROCOMIRE_SPEEDWAY,
    ROOM_MAMA_TURTLE,
    ROOM_PLASMA_SPARK,
    ROOM_MAIN_STREET,
})

_INSANE_SPEED_KEYWORDS: tuple[str, ...] = (
    "speedball",
    "bounceball",
    "bounce ball",
    "stutter water",
    "stutter shinecharge",
    "precise stutter",
    "temporary blue",
    "temp blue",
    "spikesuit",
    "spike suit",
    "flash suit",
    "blue space",
    "blue suit",
    "slow short",
    "short shortcharge",
    "13-tile",
    "13 tile",
    "slopespark",
    "slope spark",
)


# ---------------------------------------------------------------------------
# Internal Clean helpers (read-only WRAM + snapshot restore guard)
# ---------------------------------------------------------------------------


def _deadline_exceeded(deadline: float | None) -> bool:
    return deadline is not None and time.monotonic() >= float(deadline)


def _clamp_jobs(jobs: int) -> int:
    return max(1, min(4, int(jobs) if jobs else 4))


def _can_rollout(env: Any) -> bool:
    return env is not None and hasattr(env, "em") and not is_live_guarded_env(env)


def _sync(session: Any) -> ram.SuperMetroidState:
    return skills._sync_session(session)


def _restore(session: Any, blob: bytes, frame: int) -> None:
    if _can_rollout(getattr(session, "env", None)):
        skills._restore_snapshot(session, blob, frame)


def _step(session: Any, *names: str, reason: str = "insane_speed") -> ram.SuperMetroidState:
    return session.step(buttons(*names) if names else idle_action(), reason)


def _step_for(
    session: Any,
    count: int,
    *names: str,
    stop: Callable[[], bool] | None = None,
    reason: str = "insane_speed",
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


def _is_morphed(st: ram.SuperMetroidState) -> bool:
    return skills._is_morphed_state(st) or int(st.pose) in _MORPH_POSES


def _is_flash_suit_active(env: Any) -> bool:
    """True when permanent Flash Suit (``$0A68 == 1`` with non-draining spark charge) is active."""
    stmr = _read_u16(env, ram.ADDR_SHINESPARK_TIMER, 0)
    return stmr == 1


def _brake_to_standing_rest(session: Any, *, max_frames: int = 24) -> None:
    """Cleanly bring Samus to standing rest without RAM writes."""
    st = _sync(session)
    if _is_morphed(st) or int(st.pose) in CROUCH_POSES:
        hs._stand_up_clean(session, max_frames=20)
        st = _sync(session)
    for _ in range(max_frames):
        st = session.state
        if (
            int(st.vertical_direction) == 0
            and int(st.velocity_x) == 0
            and int(st.momentum_x) == 0
            and int(st.pose) in _STANDING_POSES
        ):
            break
        _step(session, reason="is_brake_rest")


def _count_bomb_blocks(env: Any, y0: int, y1: int, x0: int, x1: int) -> int:
    cd = ram.read_room_clipdata(env)
    cy0, cy1 = max(0, y0), min(cd.height, y1)
    cx0, cx1 = max(0, x0), min(cd.width, x1)
    return int((cd.clip[cy0:cy1, cx0:cx1] == 0xF).sum())


def refill_from_reserve_via_pause(
    session: Any,
    *,
    min_hp: int = 95,
    hold_buttons: Sequence[str] = (),
    deadline: float | None = None,
) -> tuple[bool, int]:
    """Clean vanilla Pause Equipment Manual Reserve Tank transfer (ZERO RAM writes).

    When Samus has ``health < min_hp`` and non-zero Reserve Energy (e.g., ``insane_cf``
    at ``49/99 HP + 100 Reserve``), pauses to the Equipment screen, toggles Reserve
    Mode ``AUTO -> MANUAL``, triggers Manual Reserve transfer, and unpauses back to
    ordinary gameplay. Passing ``hold_buttons=("RIGHT", "B")`` preserves active Speed
    Booster (``speed_echoes == 4``) across the Pause fadeout/fade-in with zero heat loss.
    """
    env = getattr(session, "env", None)
    if env is None or _deadline_exceeded(deadline):
        return False, 0
    st0 = _sync(session)
    if int(st0.health) >= int(min_hp) or int(st0.health) >= int(st0.max_health):
        return True, 0
    if _read_u16(env, _ADDR_RESERVE_ENERGY, 0) <= 0:
        return False, 0

    hold = tuple(b for b in hold_buttons if b)
    f0 = int(getattr(session, "frame", 0))
    _step(session, "START", *hold, reason="res_pause_open")
    for _ in range(110):
        if _deadline_exceeded(deadline):
            break
        if _read_u16(env, ram.ADDR_GAME_STATE, 0) == 0x0F:
            break
        _step(session, *hold, "R", reason="res_pause_wait")
    for _ in range(130):
        if _deadline_exceeded(deadline):
            break
        if _read_u16(env, ram.ADDR_GAME_STATE, 0) == 0x0F and _read_u16(env, _ADDR_PAUSE_MENU_INDEX, 0) == 1:
            break
        _step(session, "R", reason="res_equip_tab")

    if _read_u16(env, _ADDR_PAUSE_MENU_INDEX, 0) == 1:
        for _ in range(12):
            if (_read_u16(env, _ADDR_EQUIP_COL, 0) & 0xFF) == 0:
                break
            _step(session, "LEFT", reason="res_col0")
            _step(session, reason="res_col0_gap")
        for _ in range(12):
            if (_read_u16(env, _ADDR_EQUIP_ROW, 0) & 0xFF) == 0:
                break
            _step(session, "UP", reason="res_row0")
            _step(session, reason="res_row0_gap")
        if _read_u16(env, _ADDR_RESERVE_MODE, 0) == 1:
            _step(session, "A", reason="res_manual_mode")
            _step_for(session, 6, reason="res_manual_wait")
        _step(session, "DOWN", reason="res_row1")
        _step_for(session, 4, reason="res_row1_wait")
        _step(session, "A", reason="res_trigger_fill")
        for _ in range(180):
            if _deadline_exceeded(deadline):
                break
            st_f = _step(session, reason="res_filling")
            if int(st_f.health) >= int(st_f.max_health) or _read_u16(env, _ADDR_RESERVE_ENERGY, 0) == 0:
                break

    for _ in range(90):
        if _deadline_exceeded(deadline):
            break
        if _read_u16(env, ram.ADDR_GAME_STATE, 0) in (0x12, ram.GS_ORDINARY):
            break
        _step(session, "START", *hold, reason="res_unpause")
    for _ in range(110):
        if _deadline_exceeded(deadline):
            break
        if _read_u16(env, ram.ADDR_GAME_STATE, 0) == ram.GS_ORDINARY:
            break
        _step(session, *hold, reason="res_fade_in")

    st_end = _sync(session)
    return int(st_end.health) >= min(int(min_hp), int(st_end.max_health)), int(getattr(session, "frame", f0)) - f0


# ---------------------------------------------------------------------------
# Primitive 1: Insane+ <=13-Tile Ultra Short Charge (10.2-tile NTSC stutter)
# ---------------------------------------------------------------------------


def build_ultra_short_charge(
    session: Any,
    direction: str,
    *,
    max_runway_px: int = 208,
    store_on_charge: bool = False,
    heated: bool = False,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Insane+ <=13-tile (208px) / <=14-tile heated (224px) stutter short charge.

    Uses the NTSC 3-4-4-4-2+3B stutter plan (~163px = 10.2 tiles minimum!) with
    live-snapshot phase search over ``(turn_f, plant_f)`` and strictly enforces
    ``dx <= max_runway_px``. ZERO RAM writes.
    """
    _ = _clamp_jobs(jobs)
    env = getattr(session, "env", None)
    if not _can_rollout(env) or _deadline_exceeded(deadline):
        return False, 0, "no_rollout_or_deadline"
    st0 = _sync(session)
    if not (int(st0.equipped_items) & ram.SPEED_BOOSTER_MASK):
        return False, 0, "no_speed_booster"

    eff_max_px = int(max_runway_px)
    if heated and eff_max_px == 208:
        eff_max_px = 224  # 14 tiles heated Insane+ spec

    dir_btn = "LEFT" if direction.strip().upper() == "LEFT" else "RIGHT"
    opp_btn = "RIGHT" if dir_btn == "LEFT" else "LEFT"
    rightward = dir_btn == "RIGHT"
    start_room = int(st0.room_id)
    f0 = int(getattr(session, "frame", 0))
    base_snap = env.em.get_state()

    w0 = read_spark_wram(env)
    if store_on_charge and w0["spark_timer"] > 0:
        return True, 0, "already_stored"
    if not store_on_charge and w0["speed_echoes"] >= ECHOES_FULL and int(st0.vertical_direction) == 0:
        return True, 0, "already_boosting"

    _brake_to_standing_rest(session, max_frames=22)
    st0 = _sync(session)
    if int(st0.room_id) != start_room or int(st0.health) <= 0:
        _restore(session, base_snap, f0)
        return False, 0, "brake_failed"

    snap = env.em.get_state()
    frame_snap = int(getattr(session, "frame", f0))
    start_x = int(st0.samus_x)
    start_hp = int(st0.health)

    stutter_store_tuples = short_charge_plan("NTSC", stutter=True, store_on_last=True, direction=dir_btn)
    stutter_tuples = short_charge_plan("NTSC", stutter=True, store_on_last=False, direction=dir_btn)
    short1_tuples = short_charge_plan("NTSC", stutter=False, store_on_last=False, direction=dir_btn)
    plans: tuple[tuple[str, list[tuple[str, ...]]], ...] = (
        (("stutter_10t_store", stutter_store_tuples), ("stutter_10t", stutter_tuples), ("short_1f", short1_tuples))
        if store_on_charge
        else (("stutter_10t", stutter_tuples), ("short_1f", short1_tuples))
    )

    a_idle = idle_action()
    a_opp = buttons(opp_btn)
    a_dash = buttons(dir_btn, "B")
    a_down = buttons("DOWN")

    best: tuple[int, int, str, list[tuple[str, ...]], int, int, int, int] | None = None

    for pname, ptuples in plans:
        if _deadline_exceeded(deadline):
            break
        pacts = [buttons(*ks) if ks else a_idle for ks in ptuples]
        for turn_f in (0, 1, 2, 3):
            for plant_f in (0, 1, 2, 3, 4, 5, 6, 7):
                if _deadline_exceeded(deadline):
                    break
                env.em.set_state(snap)
                for _ in range(turn_f):
                    env.step(a_opp)
                for _ in range(plant_f):
                    env.step(a_idle)
                sx_run = int(ram.parse_env_state(env, mode="nav").samus_x)
                hit_i = -1
                already_stored = False
                for i, act in enumerate(pacts):
                    env.step(act)
                    if i >= 72:
                        w = read_spark_wram(env)
                        if store_on_charge and w["spark_timer"] > 0:
                            st = ram.parse_env_state(env, mode="nav")
                            if int(st.room_id) == start_room and int(st.health) > max(1, start_hp - 60):
                                hit_i = i
                                already_stored = True
                                break
                        if w["speed_echoes"] >= ECHOES_FULL:
                            st = ram.parse_env_state(env, mode="nav")
                            if (
                                int(st.room_id) == start_room
                                and int(st.health) > max(1, start_hp - 60)
                                and int(st.vertical_direction) == 0
                                and int(st.pose) not in KNOCKBACK_POSES
                            ):
                                hit_i = i
                                break
                extra = 0
                if hit_i < 0 and read_spark_wram(env)["speed_echoes"] >= 3:
                    for ex in range(1, 8):
                        env.step(a_dash)
                        w = read_spark_wram(env)
                        if w["speed_echoes"] >= ECHOES_FULL:
                            st = ram.parse_env_state(env, mode="nav")
                            if (
                                int(st.room_id) == start_room
                                and int(st.health) > max(1, start_hp - 60)
                                and int(st.vertical_direction) == 0
                                and int(st.pose) not in KNOCKBACK_POSES
                            ):
                                hit_i = len(pacts) - 1
                                extra = ex
                                break
                if hit_i < 0:
                    continue
                store_f = 0
                if store_on_charge and not already_stored:
                    stored = False
                    for sf in range(1, 7):
                        env.step(a_down)
                        if read_spark_wram(env)["spark_timer"] > 0:
                            store_f = sf
                            stored = True
                            break
                    if not stored:
                        continue
                st_end = ram.parse_env_state(env, mode="nav")
                if int(st_end.room_id) != start_room or int(st_end.health) <= 0:
                    continue
                dx = (int(st_end.samus_x) - sx_run) if rightward else (sx_run - int(st_end.samus_x))
                dx_abs = max(0, dx)
                if dx_abs > eff_max_px:
                    continue
                elapsed = turn_f + plant_f + hit_i + 1 + extra + store_f
                cand = (dx_abs, elapsed, pname, ptuples, turn_f, plant_f, extra, store_f)
                if best is None or (cand[0], cand[1]) < (best[0], best[1]):
                    best = cand
                if pname == "stutter_10t" and dx_abs <= min(eff_max_px, 176):
                    break
            if best is not None and best[0] <= min(eff_max_px, 176):
                break
        if best is not None and best[0] <= eff_max_px:
            break

    if best is None:
        _restore(session, base_snap, f0)
        return False, 0, f"ultra_short_charge_miss:max_px={eff_max_px}"

    dx_abs, _, pname, ptuples, turn_f, plant_f, extra, store_f = best
    _restore(session, snap, frame_snap)
    _step_for(session, turn_f, opp_btn, reason="usc_turn")
    _step_for(session, plant_f, reason="usc_plant")
    for ks in ptuples:
        _step(session, *ks, reason=f"usc_{pname}")
        w_c = read_spark_wram(env)
        if store_on_charge and w_c["spark_timer"] > 0:
            break
        if not store_on_charge and w_c["speed_echoes"] >= ECHOES_FULL and int(session.state.vertical_direction) == 0:
            break
    for _ in range(extra):
        w_c = read_spark_wram(env)
        if (store_on_charge and w_c["spark_timer"] > 0) or (
            w_c["speed_echoes"] >= ECHOES_FULL and int(session.state.vertical_direction) == 0
        ):
            break
        _step(session, dir_btn, "B", reason="usc_tail")
    if store_on_charge and read_spark_wram(env)["spark_timer"] == 0:
        for _ in range(max(6, store_f)):
            if read_spark_wram(env)["spark_timer"] > 0:
                break
            _step(session, "DOWN", reason="usc_store")

    w_end = read_spark_wram(env)
    ok_end = (w_end["spark_timer"] > 0) if store_on_charge else (w_end["speed_echoes"] >= ECHOES_FULL)
    if ok_end:
        tiles = dx_abs / 16.0
        return True, int(getattr(session, "frame", f0)) - f0, f"{pname}:dx={dx_abs}px({tiles:.2f}t)"
    _restore(session, base_snap, f0)
    return False, 0, "ultra_short_charge_commit_miss"


# ---------------------------------------------------------------------------
# Primitive 2: 15-Tile Speedball (`canSpeedball`) & Bounce Ball (`canBounceBall`)
# ---------------------------------------------------------------------------


def execute_speedball(
    session: Any,
    direction: str,
    *,
    max_runway_px: int = 240,
    target_x: int | None = None,
    max_drop_y: int | None = None,
    roll_budget: int = 75,
    extra_run_candidates: Sequence[int] = (0, 2, 4, 6, 8, 10, 12, 16, 20),
    jump_frames_candidates: Sequence[int] = (1, 2, 3, 4, 5),
    air_frames_candidates: Sequence[int] = (2, 4, 6, 8, 10),
    stop_pred: Callable[[ram.SuperMetroidState], bool] | None = None,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Insane+ <=15-tile Speedball (``canSpeedball``): blue-speed Morph Ball roll.

    Charges blue speed in <= ``max_runway_px`` (default 240px = 15 tiles), performs
    a short hop + mockball double-Down morph (releasing direction during Down frames),
    and rolls in Morph Ball with ``speed_echoes == 4`` smashing through bomb/speed
    blocks without Bombs! ZERO RAM writes.
    """
    eff_jobs = _clamp_jobs(jobs)
    env = getattr(session, "env", None)
    if not _can_rollout(env) or _deadline_exceeded(deadline):
        return False, 0, "no_rollout_or_deadline"
    st0 = _sync(session)
    if not (int(st0.equipped_items) & ram.SPEED_BOOSTER_MASK) or not (int(st0.equipped_items) & ram.MORPH_BALL_MASK):
        return False, 0, "missing_speed_or_morph"

    dir_btn = "LEFT" if direction.strip().upper() == "LEFT" else "RIGHT"
    rightward = dir_btn == "RIGHT"
    start_room = int(st0.room_id)
    f0 = int(getattr(session, "frame", 0))
    base_snap = env.em.get_state()

    # Step 1: Build <=15-tile blue speed if not already boosting.
    if read_spark_wram(env)["speed_echoes"] < ECHOES_FULL:
        ok_sc, _, det_sc = build_ultra_short_charge(
            session,
            dir_btn,
            max_runway_px=max_runway_px,
            store_on_charge=False,
            deadline=deadline,
            jobs=eff_jobs,
        )
        if not ok_sc:
            _restore(session, base_snap, f0)
            return False, 0, f"speedball_charge_failed:{det_sc}"

    st_b = _sync(session)
    snap_blue = env.em.get_state()
    frame_blue = int(getattr(session, "frame", f0))
    bx0, by0 = int(st_b.samus_x), int(st_b.samus_y)
    eff_target_x = (bx0 + 180 if rightward else bx0 - 180) if target_x is None else int(target_x)
    eff_max_drop_y = (by0 + 48) if max_drop_y is None else int(max_drop_y)

    a_run = buttons(dir_btn, "B")
    a_jump = buttons(dir_btn, "B", "A")
    a_md = buttons("B", "A", "DOWN")
    a_mm = buttons("B", "A")
    a_roll = buttons(dir_btn, "B", "A")

    def _reached(st: ram.SuperMetroidState) -> bool:
        if int(st.room_id) != start_room or int(st.health) <= 0:
            return False
        if int(st.samus_y) > eff_max_drop_y:
            return False
        if stop_pred is not None:
            return bool(stop_pred(st))
        return (int(st.samus_x) >= eff_target_x) if rightward else (int(st.samus_x) <= eff_target_x)

    best: tuple[int, int, int, int, int] | None = None  # (total_f, ex_r, jf, af, rf_hit)
    for ex_r in extra_run_candidates:
        if _deadline_exceeded(deadline):
            break
        for jf in jump_frames_candidates:
            for af in air_frames_candidates:
                env.em.set_state(snap_blue)
                for _ in range(int(ex_r)):
                    env.step(a_run)
                for _ in range(int(jf)):
                    env.step(a_jump)
                for _ in range(int(af)):
                    env.step(a_run)
                env.step(a_md)
                env.step(a_mm)
                env.step(a_mm)
                env.step(a_md)
                saw_blue_morph = False
                for rf in range(1, roll_budget + 1):
                    env.step(a_roll)
                    st = ram.parse_env_state(env, mode="nav")
                    if int(st.room_id) != start_room or int(st.health) <= 0 or int(st.samus_y) > eff_max_drop_y:
                        break
                    w = read_spark_wram(env)
                    if _is_morphed(st) and w["speed_echoes"] >= ECHOES_FULL:
                        saw_blue_morph = True
                    if saw_blue_morph and _reached(st):
                        tot = int(ex_r) + int(jf) + int(af) + 4 + rf
                        if best is None or tot < best[0]:
                            best = (tot, int(ex_r), int(jf), int(af), rf)
                        break
                if best is not None:
                    break
            if best is not None:
                break
        if best is not None:
            break

    if best is None:
        _restore(session, base_snap, f0)
        return False, 0, "speedball_search_miss"

    _, ex_r, jf, af, rf_hit = best
    _restore(session, snap_blue, frame_blue)
    _step_for(session, ex_r, dir_btn, "B", reason="sb_extra_run")
    _step_for(session, jf, dir_btn, "B", "A", reason="sb_hop")
    _step_for(session, af, dir_btn, "B", reason="sb_air")
    _step(session, "B", "A", "DOWN", reason="sb_morph1")
    _step(session, "B", "A", reason="sb_morph_gap1")
    _step(session, "B", "A", reason="sb_morph_gap2")
    _step(session, "B", "A", "DOWN", reason="sb_morph2")
    for _ in range(rf_hit):
        st = _step(session, dir_btn, "B", "A", reason="sb_roll")
        if _reached(st):
            break

    st_end = _sync(session)
    if _reached(st_end):
        return (
            True,
            int(getattr(session, "frame", f0)) - f0,
            f"speedball:{dir_btn}:ex={ex_r},jf={jf},af={af},rf={rf_hit},x={st_end.samus_x}",
        )
    _restore(session, base_snap, f0)
    return False, 0, "speedball_commit_miss"


def execute_bounce_ball(
    session: Any,
    direction: str,
    *,
    min_liquid_y: int | None = None,
    target_x: int | None = None,
    roll_budget: int = 110,
    run_candidates: Sequence[int] = (6, 12, 18, 24, 30),
    jump_candidates: Sequence[int] = (2, 5, 8, 12),
    air_candidates: Sequence[int] = (2, 5, 8),
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Insane+ Suitless Bounce Ball (``canBounceBall``): morph into water/lava retaining air momentum."""
    _ = _clamp_jobs(jobs)
    env = getattr(session, "env", None)
    if not _can_rollout(env) or _deadline_exceeded(deadline):
        return False, 0, "no_rollout_or_deadline"
    st0 = _sync(session)
    if not (int(st0.equipped_items) & ram.MORPH_BALL_MASK):
        return False, 0, "no_morph"

    dir_btn = "LEFT" if direction.strip().upper() == "LEFT" else "RIGHT"
    rightward = dir_btn == "RIGHT"
    start_room = int(st0.room_id)
    f0 = int(getattr(session, "frame", 0))
    base_snap = env.em.get_state()
    sx0 = int(st0.samus_x)

    if min_liquid_y is None:
        haz_y = _read_u16(env, _ADDR_FX1_HAZARD_Y, 0xFFFF)
        liq_y = _read_u16(env, _ADDR_FX1_LIQUID_Y, 0xFFFF)
        eff_liq_y = min(haz_y, liq_y) if min(haz_y, liq_y) < 4096 else int(st0.samus_y) + 40
    else:
        eff_liq_y = int(min_liquid_y)

    a_run = buttons(dir_btn, "B")
    a_jump = buttons(dir_btn, "B", "A")
    a_md = buttons("B", "A", "DOWN")
    a_mm = buttons("B", "A")

    best: tuple[int, int, int, int, int, int] | None = None  # (progress, rf, jf, af, hit_t, end_y)
    for rf in run_candidates:
        if _deadline_exceeded(deadline):
            break
        for jf in jump_candidates:
            for af in air_candidates:
                env.em.set_state(base_snap)
                for _ in range(int(rf)):
                    env.step(a_run)
                for _ in range(int(jf)):
                    env.step(a_jump)
                for _ in range(int(af)):
                    env.step(a_run)
                env.step(a_md)
                env.step(a_mm)
                env.step(a_mm)
                env.step(a_md)
                entered_liquid_morphed = False
                best_prog = -1
                best_t = 0
                end_y = 0
                for t in range(1, roll_budget + 1):
                    env.step(a_run)
                    st = ram.parse_env_state(env, mode="nav")
                    if int(st.room_id) != start_room or int(st.health) <= 0:
                        break
                    if _is_morphed(st) and int(st.samus_y) >= eff_liq_y:
                        entered_liquid_morphed = True
                    prog = (int(st.samus_x) - sx0) if rightward else (sx0 - int(st.samus_x))
                    if entered_liquid_morphed and prog > best_prog:
                        best_prog = prog
                        best_t = t
                        end_y = int(st.samus_y)
                    if target_x is not None and entered_liquid_morphed:
                        reached_x = (int(st.samus_x) >= target_x) if rightward else (int(st.samus_x) <= target_x)
                        if reached_x:
                            best_prog = max(best_prog, prog)
                            best_t = t
                            end_y = int(st.samus_y)
                            break
                if entered_liquid_morphed and best_prog >= 64:
                    if best is None or best_prog > best[0]:
                        best = (best_prog, int(rf), int(jf), int(af), best_t, end_y)

    if best is None:
        _restore(session, base_snap, f0)
        return False, 0, "bounce_ball_miss"

    prog, rf, jf, af, hit_t, _ = best
    _restore(session, base_snap, f0)
    _step_for(session, rf, dir_btn, "B", reason="bb_run")
    _step_for(session, jf, dir_btn, "B", "A", reason="bb_hop")
    _step_for(session, af, dir_btn, "B", reason="bb_air")
    _step(session, "B", "A", "DOWN", reason="bb_morph1")
    _step(session, "B", "A", reason="bb_morph_gap1")
    _step(session, "B", "A", reason="bb_morph_gap2")
    _step(session, "B", "A", "DOWN", reason="bb_morph2")
    _step_for(session, hit_t, dir_btn, "B", reason="bb_roll")
    return True, int(getattr(session, "frame", f0)) - f0, f"bounce_ball:{dir_btn}:dx={prog},rf={rf},jf={jf},af={af}"


# ---------------------------------------------------------------------------
# Primitive 3: Suitless Stutter Water Shinecharge (`canStutterWaterShineCharge`)
# ---------------------------------------------------------------------------


def execute_stutter_water_shinecharge(
    session: Any,
    direction: str,
    *,
    store_on_charge: bool = True,
    pre_walk_candidates: Sequence[int] = (0, 6, 12),
    run_before_stutter_candidates: Sequence[int] = tuple(range(6, 46, 2)),
    stutter_gap_candidates: Sequence[int] = (1, 2, 3),
    underwater_budget: int = 240,
    require_submerged: bool = True,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Insane+ Suitless Stutter Water Shinecharge (``canStutterWaterShineCharge``).

    Briefly releases forward (while holding Dash ``B``) right before water entry so
    water drag extends the stutter into an underwater slow-run that ticks Speed
    Booster ``$0B3E`` all the way to 4 WITHOUT Gravity Suit, then crouch-stores
    underwater. ZERO RAM writes.
    """
    _ = _clamp_jobs(jobs)
    env = getattr(session, "env", None)
    if not _can_rollout(env) or _deadline_exceeded(deadline):
        return False, 0, "no_rollout_or_deadline"
    st0 = _sync(session)
    if not (int(st0.equipped_items) & ram.SPEED_BOOSTER_MASK):
        return False, 0, "no_speed_booster"

    dir_btn = "LEFT" if direction.strip().upper() == "LEFT" else "RIGHT"
    start_room = int(st0.room_id)
    f0 = int(getattr(session, "frame", 0))
    base_snap = env.em.get_state()

    water_y = _read_u16(env, _ADDR_FX1_LIQUID_Y, 0xFFFF)
    if water_y >= 4096:
        water_y = _read_u16(env, _ADDR_FX1_HAZARD_Y, 0xFFFF)

    _brake_to_standing_rest(session, max_frames=16)
    snap = env.em.get_state()
    frame_snap = int(getattr(session, "frame", f0))

    a_walk = buttons(dir_btn)
    a_dash = buttons(dir_btn, "B")
    a_stut = buttons("B")
    a_down = buttons("DOWN")

    best: tuple[int, int, int, int, int, int] | None = None  # (elapsed, pre_w, r1, gap, uw_f, store_f)
    for pre_w in pre_walk_candidates:
        if _deadline_exceeded(deadline):
            break
        for r1 in run_before_stutter_candidates:
            if _deadline_exceeded(deadline):
                break
            for gap in stutter_gap_candidates:
                env.em.set_state(snap)
                for _ in range(int(pre_w)):
                    env.step(a_walk)
                for _ in range(int(r1)):
                    env.step(a_dash)
                for _ in range(int(gap)):
                    env.step(a_stut)
                hit_f = -1
                for f in range(1, underwater_budget + 1):
                    env.step(a_dash)
                    w = read_spark_wram(env)
                    if w["speed_echoes"] >= ECHOES_FULL:
                        st = ram.parse_env_state(env, mode="nav")
                        if int(st.room_id) != start_room or int(st.health) <= 0:
                            break
                        if int(st.vertical_direction) == 0 and (
                            not require_submerged or water_y >= 4096 or int(st.samus_y) >= water_y
                        ):
                            hit_f = f
                            break
                    elif f % 20 == 0:
                        st = ram.parse_env_state(env, mode="nav")
                        if int(st.room_id) != start_room or int(st.health) <= 0:
                            break
                if hit_f < 0:
                    continue
                store_f = 0
                if store_on_charge:
                    stored = False
                    for sf in range(1, 7):
                        env.step(a_down)
                        if read_spark_wram(env)["spark_timer"] > 0:
                            store_f = sf
                            stored = True
                            break
                    if not stored:
                        continue
                elapsed = int(pre_w) + int(r1) + int(gap) + hit_f + store_f
                if best is None or elapsed < best[0]:
                    best = (elapsed, int(pre_w), int(r1), int(gap), hit_f, store_f)
                break
            if best is not None:
                break
        if best is not None:
            break

    if best is None:
        _restore(session, base_snap, f0)
        return False, 0, "stutter_water_shinecharge_miss"

    _, pre_w, r1, gap, hit_f, store_f = best
    _restore(session, snap, frame_snap)
    _step_for(session, pre_w, dir_btn, reason="sw_prewalk")
    _step_for(session, r1, dir_btn, "B", reason="sw_approach")
    _step_for(session, gap, "B", reason="sw_stutter")
    for _ in range(hit_f):
        _step(session, dir_btn, "B", reason="sw_underwater_charge")
        if read_spark_wram(env)["speed_echoes"] >= ECHOES_FULL and int(session.state.vertical_direction) == 0:
            break
    if store_on_charge:
        for _ in range(max(6, store_f)):
            if read_spark_wram(env)["spark_timer"] > 0:
                break
            _step(session, "DOWN", reason="sw_underwater_store")

    w_end = read_spark_wram(env)
    ok_end = (w_end["spark_timer"] > 0) if store_on_charge else (w_end["speed_echoes"] >= ECHOES_FULL)
    if ok_end:
        st_end = _sync(session)
        return (
            True,
            int(getattr(session, "frame", f0)) - f0,
            f"stutter_water:{dir_btn}:r1={r1},gap={gap},uw={hit_f},xy=({st_end.samus_x},{st_end.samus_y})",
        )
    _restore(session, base_snap, f0)
    return False, 0, "stutter_water_commit_miss"


# ---------------------------------------------------------------------------
# Primitive 4: Temporary Blue & Chained Temporary Blue (`canTemporaryBlue`, `canChainTemporaryBlue`)
# ---------------------------------------------------------------------------


def enter_temporary_blue(
    session: Any,
    direction: str,
    *,
    max_runway_px: int = 240,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Enter standing Temporary Blue (``speed_echoes == 4`` while standing/aiming ``L+R``).

    Builds blue speed (<= ``max_runway_px``), jumps into a mid-air Speedball morph,
    and performs a soft unmorph while holding ``L+R`` so Samus stands still with
    ``$0B3E hi == 4`` active. ZERO RAM writes.
    """
    eff_jobs = _clamp_jobs(jobs)
    env = getattr(session, "env", None)
    if not _can_rollout(env) or _deadline_exceeded(deadline):
        return False, 0, "no_rollout_or_deadline"
    st0 = _sync(session)
    if not (int(st0.equipped_items) & ram.SPEED_BOOSTER_MASK) or not (int(st0.equipped_items) & ram.MORPH_BALL_MASK):
        return False, 0, "missing_speed_or_morph"

    dir_btn = "LEFT" if direction.strip().upper() == "LEFT" else "RIGHT"
    start_room = int(st0.room_id)
    f0 = int(getattr(session, "frame", 0))
    base_snap = env.em.get_state()

    if read_spark_wram(env)["speed_echoes"] < ECHOES_FULL:
        ok_sc, _, det_sc = build_ultra_short_charge(
            session,
            dir_btn,
            max_runway_px=max_runway_px,
            store_on_charge=False,
            deadline=deadline,
            jobs=eff_jobs,
        )
        if not ok_sc:
            _restore(session, base_snap, f0)
            return False, 0, f"tb_charge_failed:{det_sc}"

    snap_b = env.em.get_state()
    frame_b = int(getattr(session, "frame", f0))

    a_jump = buttons(dir_btn, "B", "A")
    a_run = buttons(dir_btn, "B")
    a_md = buttons("B", "A", "DOWN")
    a_mm = buttons("B", "A")
    a_unm_up = buttons(dir_btn, "L", "R", "UP")
    a_unm_mid = buttons(dir_btn, "L", "R")
    a_hold_lr = buttons("L", "R")

    best: tuple[int, int, int] | None = None
    for jf in (2, 4, 6):
        if _deadline_exceeded(deadline):
            break
        for af in (2, 4, 6):
            for wm in range(2, 26, 2):
                env.em.set_state(snap_b)
                for _ in range(jf):
                    env.step(a_jump)
                for _ in range(af):
                    env.step(a_run)
                env.step(a_md)
                env.step(a_mm)
                env.step(a_mm)
                env.step(a_md)
                for _ in range(wm):
                    env.step(a_run)
                env.step(a_unm_up)
                env.step(a_unm_mid)
                env.step(a_unm_up)
                for _ in range(12):
                    env.step(a_hold_lr)
                w = read_spark_wram(env)
                st = ram.parse_env_state(env, mode="nav")
                if (
                    int(st.room_id) == start_room
                    and int(st.health) > 0
                    and w["speed_echoes"] >= ECHOES_FULL
                    and not _is_morphed(st)
                ):
                    best = (jf, af, wm)
                    break
            if best is not None:
                break
        if best is not None:
            break

    if best is None:
        _restore(session, base_snap, f0)
        return False, 0, "enter_temporary_blue_miss"

    jf, af, wm = best
    _restore(session, snap_b, frame_b)
    _step_for(session, jf, dir_btn, "B", "A", reason="tb_entry_hop")
    _step_for(session, af, dir_btn, "B", reason="tb_entry_air")
    _step(session, "B", "A", "DOWN", reason="tb_entry_m1")
    _step(session, "B", "A", reason="tb_entry_mg1")
    _step(session, "B", "A", reason="tb_entry_mg2")
    _step(session, "B", "A", "DOWN", reason="tb_entry_m2")
    _step_for(session, wm, dir_btn, "B", reason="tb_entry_roll")
    _step(session, dir_btn, "L", "R", "UP", reason="tb_entry_u1")
    _step(session, dir_btn, "L", "R", reason="tb_entry_ug")
    _step(session, dir_btn, "L", "R", "UP", reason="tb_entry_u2")
    _step_for(session, 10, "L", "R", reason="tb_entry_hold")

    st_end = _sync(session)
    if read_spark_wram(env)["speed_echoes"] >= ECHOES_FULL and not _is_morphed(st_end):
        return True, int(getattr(session, "frame", f0)) - f0, f"tb_entered:xy=({st_end.samus_x},{st_end.samus_y})"
    _restore(session, base_snap, f0)
    return False, 0, "enter_temporary_blue_commit_miss"


def chain_temporary_blue_hop(
    session: Any,
    direction: str,
    *,
    min_dx: int = 12,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Execute one chained Temporary Blue morph-unmorph hop preserving ``speed_echoes == 4``."""
    _ = _clamp_jobs(jobs)
    env = getattr(session, "env", None)
    if not _can_rollout(env) or _deadline_exceeded(deadline):
        return False, 0, "no_rollout_or_deadline"
    st0 = _sync(session)
    if read_spark_wram(env)["speed_echoes"] < ECHOES_FULL:
        return False, 0, "not_in_temporary_blue"

    dir_btn = "LEFT" if direction.strip().upper() == "LEFT" else "RIGHT"
    rightward = dir_btn == "RIGHT"
    start_room = int(st0.room_id)
    sx0 = int(st0.samus_x)
    f0 = int(getattr(session, "frame", 0))
    snap = env.em.get_state()

    a_ja = buttons(dir_btn, "A")
    a_d = buttons(dir_btn)
    a_md = buttons("A", "DOWN")
    a_mm = buttons("A")
    a_u1 = buttons(dir_btn, "L", "R", "UP")
    a_ug = buttons(dir_btn, "L", "R")
    a_lr = buttons("L", "R")

    best: tuple[int, int, int, int] | None = None  # (dx, jf, af, wm)
    for jf in (8, 12, 6, 14):
        if _deadline_exceeded(deadline):
            break
        for af in (2, 4, 6):
            for wm in range(10, 32, 2):
                env.em.set_state(snap)
                for _ in range(jf):
                    env.step(a_ja)
                for _ in range(af):
                    env.step(a_d)
                env.step(a_md)
                env.step(a_mm)
                env.step(a_mm)
                env.step(a_md)
                for _ in range(wm):
                    env.step(a_d)
                env.step(a_u1)
                env.step(a_ug)
                env.step(a_u1)
                for _ in range(8):
                    env.step(a_lr)
                w = read_spark_wram(env)
                st = ram.parse_env_state(env, mode="nav")
                dx = (int(st.samus_x) - sx0) if rightward else (sx0 - int(st.samus_x))
                if (
                    int(st.room_id) == start_room
                    and int(st.health) > 0
                    and w["speed_echoes"] >= ECHOES_FULL
                    and not _is_morphed(st)
                    and dx >= min_dx
                ):
                    if best is None or dx > best[0]:
                        best = (dx, jf, af, wm)
                    break
            if best is not None:
                break
        if best is not None:
            break

    if best is None:
        _restore(session, snap, f0)
        return False, 0, "tb_hop_miss"

    dx, jf, af, wm = best
    _restore(session, snap, f0)
    _step_for(session, jf, dir_btn, "A", reason="tb_hop_jump")
    _step_for(session, af, dir_btn, reason="tb_hop_air")
    _step(session, "A", "DOWN", reason="tb_hop_m1")
    _step(session, "A", reason="tb_hop_mg1")
    _step(session, "A", reason="tb_hop_mg2")
    _step(session, "A", "DOWN", reason="tb_hop_m2")
    _step_for(session, wm, dir_btn, reason="tb_hop_roll")
    _step(session, dir_btn, "L", "R", "UP", reason="tb_hop_u1")
    _step(session, dir_btn, "L", "R", reason="tb_hop_ug")
    _step(session, dir_btn, "L", "R", "UP", reason="tb_hop_u2")
    _step_for(session, 8, "L", "R", reason="tb_hop_hold")

    st_end = _sync(session)
    if read_spark_wram(env)["speed_echoes"] >= ECHOES_FULL and not _is_morphed(st_end):
        return True, int(getattr(session, "frame", f0)) - f0, f"tb_hop:dx={dx},x={st_end.samus_x}"
    _restore(session, snap, f0)
    return False, 0, "tb_hop_commit_miss"


def execute_temporary_blue_chain(
    session: Any,
    direction: str,
    *,
    target_x: int,
    max_hops: int = 10,
    min_hops: int = 2,
    max_runway_px: int = 240,
    smash_at_end: bool = True,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Enter Temporary Blue and chain multiple morph-unmorph hops to ``target_x`` (optional block smash)."""
    eff_jobs = _clamp_jobs(jobs)
    env = getattr(session, "env", None)
    if not _can_rollout(env) or _deadline_exceeded(deadline):
        return False, 0, "no_rollout_or_deadline"
    f0 = int(getattr(session, "frame", 0))
    base_snap = env.em.get_state()
    dir_btn = "LEFT" if direction.strip().upper() == "LEFT" else "RIGHT"
    rightward = dir_btn == "RIGHT"

    if read_spark_wram(env)["speed_echoes"] < ECHOES_FULL:
        ok_en, _, det_en = enter_temporary_blue(
            session, dir_btn, max_runway_px=max_runway_px, deadline=deadline, jobs=eff_jobs,
        )
        if not ok_en:
            _restore(session, base_snap, f0)
            return False, 0, f"tb_chain_entry_failed:{det_en}"

    hops = 0
    for _ in range(max_hops):
        if _deadline_exceeded(deadline):
            break
        st = _sync(session)
        reached = (int(st.samus_x) >= target_x) if rightward else (int(st.samus_x) <= target_x)
        if reached and hops >= min_hops:
            break
        ok_h, _, _ = chain_temporary_blue_hop(session, dir_btn, min_dx=12, deadline=deadline, jobs=eff_jobs)
        if not ok_h:
            break
        hops += 1

    if smash_at_end and read_spark_wram(env)["speed_echoes"] >= ECHOES_FULL:
        # Final Temporary Blue lunge into bomb/speed blocks!
        _step_for(session, 4, dir_btn, "A", reason="tb_smash_jump")
        _step_for(session, 24, dir_btn, reason="tb_smash_follow")

    st_end = _sync(session)
    if hops >= min_hops:
        return True, int(getattr(session, "frame", f0)) - f0, f"tb_chain:hops={hops},x={st_end.samus_x}"
    _restore(session, base_snap, f0)
    return False, 0, f"tb_chain_short:hops={hops}"


# ---------------------------------------------------------------------------
# Primitive 5 & 6: Spike Suit -> Permanent Flash Suit + Carry Flash Suit Across Doors
# ---------------------------------------------------------------------------


def execute_spike_suit(
    session: Any,
    spike_dir: str = "RIGHT",
    *,
    spark_dir: str = "RIGHT",
    roll_to_spike_budget: int = 100,
    wait_for_flash_suit: bool = True,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Insane+ Spike Suit -> Permanent Flash Suit (``canSpikeSuit``, ``$0A68 == 1``).

    Requires a stored shinespark (``$0A68 > 0``). Morphs and rolls toward spikes in
    ``spike_dir``, captures the exact spike-hit frame, unmorphs 1-2 frames after
    damage (``UP``), presses Jump (``A``) on the final knockback frame (~9-10f after
    hit) to enter the mid-air Spike Suit stall (``pose 199/200``), waits for ``$0A68``
    to reach 0, then launches the initial spark in ``spark_dir`` so Samus settles
    with permanent Flash Suit (``$0A68 == 1``, never decrements!). ZERO RAM writes.
    """
    _ = _clamp_jobs(jobs)
    env = getattr(session, "env", None)
    if not _can_rollout(env) or _deadline_exceeded(deadline):
        return False, 0, "no_rollout_or_deadline"
    st0 = _sync(session)
    if not (int(st0.equipped_items) & ram.MORPH_BALL_MASK):
        return False, 0, "no_morph"
    if read_spark_wram(env)["spark_timer"] == 0:
        return False, 0, "no_stored_spark"

    s_dir = "LEFT" if spike_dir.strip().upper() == "LEFT" else "RIGHT"
    sp_dir = spark_dir.strip().upper().replace("-", "_")
    aim_btns = hs.SHINESPARK_DIRECTION_AIM.get(sp_dir, ("RIGHT",))
    start_room = int(st0.room_id)
    f0 = int(getattr(session, "frame", 0))
    base_snap = env.em.get_state()

    # Step 1: Morph cleanly while preserving stored shinespark.
    if not _is_morphed(st0):
        _step(session, reason="ss_morph_gap0")
        _step(session, "DOWN", reason="ss_morph1")
        _step(session, reason="ss_morph_gap1")
        _step(session, "DOWN", reason="ss_morph2")
        if not _is_morphed(session.state):
            _step(session, reason="ss_morph_gap2")
            _step(session, "DOWN", reason="ss_morph3")

    # Step 2: Roll into spikes, recording the frame right BEFORE spike damage occurs!
    prev_snap = env.em.get_state()
    prev_frame = int(getattr(session, "frame", f0))
    hit_spike = False
    for _ in range(roll_to_spike_budget):
        if _deadline_exceeded(deadline):
            break
        prev_snap = env.em.get_state()
        prev_frame = int(getattr(session, "frame", f0))
        st = _step(session, s_dir, reason="ss_roll_to_spike")
        if int(st.room_id) != start_room or int(st.health) <= 0:
            break
        inv = _read_u16(env, _ADDR_INVULN_TIMER, 0)
        kb = _read_u16(env, _ADDR_KNOCKBACK_TIMER, 0)
        if (inv >= 50 or kb >= 6) and read_spark_wram(env)["spark_timer"] > 0:
            hit_spike = True
            break

    if not hit_spike:
        _restore(session, base_snap, f0)
        return False, 0, "spike_suit_no_morphed_spike_hit"

    # Step 3: Search exact (d_u in (1, 2), d_a in (8, 9, 10, 11)) for Spike Suit stall (`pose in (199,200)` with `stmr` reaching 0!).
    a_hit = buttons(s_dir)
    a_up = buttons("UP")
    a_a = buttons("A")
    a_idle = idle_action()
    a_launch = buttons(*aim_btns, "A")

    win: tuple[int, int, int] | None = None  # (d_u, d_a, stall_wait_f)
    for d_u in (1, 2):
        for d_a in (9, 8, 10, 11):
            if _deadline_exceeded(deadline):
                break
            env.em.set_state(prev_snap)
            env.step(a_hit)  # f=0: morphed spike hit!
            entered_stall = False
            stall_zero_t = -1
            for t in range(1, 80):
                if t == d_u:
                    env.step(a_up)
                elif t == d_a:
                    env.step(a_a)
                else:
                    env.step(a_idle)
                st = ram.parse_env_state(env, mode="nav")
                stmr = _read_u16(env, ram.ADDR_SHINESPARK_TIMER, 0)
                if t >= d_a + 1 and int(st.pose) in _WINDUP_POSES:
                    entered_stall = True
                    if stmr == 0:
                        stall_zero_t = t
                        break
                elif entered_stall and int(st.pose) not in _WINDUP_POSES:
                    # Launched early (normal 30f spark, not Spike Suit stall!)
                    entered_stall = False
                    break
            if not entered_stall or stall_zero_t < 0:
                continue
            if not wait_for_flash_suit:
                win = (d_u, d_a, stall_zero_t)
                break
            # Launch the initial spark from Spike Suit stall (`stmr == 0`) and confirm permanent Flash Suit (`stmr == 1`)!
            for f in range(1, 130):
                env.step(a_launch if f <= 5 else a_idle)
                if f >= 50:
                    st_chk = ram.parse_env_state(env, mode="nav")
                    if int(st_chk.pose) not in _ANY_SPARK_POSES and _read_u16(env, ram.ADDR_SHINESPARK_TIMER, 0) == 1:
                        win = (d_u, d_a, stall_zero_t)
                        break
            if win is not None:
                break
        if win is not None:
            break

    if win is None:
        _restore(session, base_snap, f0)
        return False, 0, "spike_suit_timing_miss"

    d_u, d_a, stall_zero_t = win
    _restore(session, prev_snap, prev_frame)
    _step(session, s_dir, reason="ss_spike_hit")
    for t in range(1, stall_zero_t + 5):
        if t == d_u:
            _step(session, "UP", reason="ss_unmorph")
        elif t == d_a:
            _step(session, "A", reason="ss_kb_end_spark")
        else:
            _step(session, reason="ss_stall_drain")
    if wait_for_flash_suit:
        for f in range(1, 135):
            st = _step(session, *aim_btns, "A", reason="ss_init_spark") if f <= 5 else _step(session, reason="ss_init_spark_settle")
            if f >= 55 and int(st.pose) not in _ANY_SPARK_POSES and int(st.vertical_direction) == 0 and _is_flash_suit_active(env):
                break
        if _is_flash_suit_active(env):
            return (
                True,
                int(getattr(session, "frame", f0)) - f0,
                f"spike_suit_flash_suit:d_u={d_u},d_a={d_a},stmr=1",
            )
        _restore(session, base_snap, f0)
        return False, 0, "spike_suit_flash_commit_miss"

    return True, int(getattr(session, "frame", f0)) - f0, f"spike_suit_stall:d_u={d_u},d_a={d_a}"


def fire_flash_suit_spark(
    session: Any,
    direction: str,
    *,
    travel_budget: int = 120,
    stop_pred: Callable[[ram.SuperMetroidState], bool] | None = None,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Trigger a zero-runway shinespark using active Flash Suit (``$0A68 == 1``)."""
    env = getattr(session, "env", None)
    norm_dir = direction.strip().upper().replace("-", "_")
    if env is None or norm_dir not in hs.SHINESPARK_DIRECTION_AIM or _deadline_exceeded(deadline):
        return False, 0, "invalid_env_or_dir"
    if _read_u16(env, ram.ADDR_SHINESPARK_TIMER, 0) == 0:
        return False, 0, "no_flash_suit"

    aim_btns = hs.SHINESPARK_DIRECTION_AIM[norm_dir]
    st0 = _sync(session)
    start_room = int(st0.room_id)
    f0 = int(getattr(session, "frame", 0))
    sx0, sy0 = int(st0.samus_x), int(st0.samus_y)

    # Stand cleanly if moving/crouching (never dash or shinecharge!).
    _brake_to_standing_rest(session, max_frames=14)
    _step(session, "A", reason="fs_spark_arm")
    spark_seen = False
    for t in range(1, travel_budget + 1):
        if _deadline_exceeded(deadline):
            break
        st = _step(session, *aim_btns, "A", reason=f"fs_spark_{norm_dir.lower()}")
        if int(st.pose) in _FLY_SPARK_POSES:
            spark_seen = True
        if int(st.room_id) != start_room or int(st.health) <= 0:
            break
        if stop_pred is not None and stop_pred(st):
            break
        if spark_seen and t > 25 and int(st.pose) not in _ANY_SPARK_POSES:
            break

    st_end = _sync(session)
    if spark_seen:
        dist = int(math.hypot(int(st_end.samus_x) - sx0, int(st_end.samus_y) - sy0))
        return True, int(getattr(session, "frame", f0)) - f0, f"flash_suit_spark:{norm_dir}:dist={dist}px"
    return False, 0, f"flash_suit_spark_miss:{norm_dir}"


def carry_flash_suit_through_door(
    session: Any,
    direction: str,
    *,
    lock_color: str | None = None,
    shoot_door: bool = True,
    max_frames: int = 180,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Walk through a door carrying permanent Flash Suit (``$0A68 == 1``) into the next room."""
    env = getattr(session, "env", None)
    if env is None or _deadline_exceeded(deadline):
        return False, 0, "no_env_or_deadline"
    st0 = _sync(session)
    if _read_u16(env, ram.ADDR_SHINESPARK_TIMER, 0) == 0:
        return False, 0, "no_flash_suit"

    dir_btn = "LEFT" if direction.strip().upper() == "LEFT" else "RIGHT"
    start_room = int(st0.room_id)
    f0 = int(getattr(session, "frame", 0))

    if lock_color and lock_color.strip().lower() not in ("blue", "open", "beam", ""):
        skills.open_locked_door_at_cap(session, (int(st0.samus_x), int(st0.samus_y)), lock_color, deadline=deadline)

    crossed = False
    for f in range(1, max_frames + 1):
        if _deadline_exceeded(deadline):
            break
        st = session.state
        if int(st.room_id) != start_room and int(st.game_state) == ram.GS_ORDINARY and int(st.door_transition) == 0:
            crossed = True
            break
        if shoot_door and f in (2, 10, 18, 30, 46):
            _step(session, dir_btn, "X", reason="fs_door_shoot")
        else:
            _step(session, dir_btn, reason="fs_door_walk")

    if not crossed:
        ok_d, _ = skills._wait_door_transition(session, start_room, deadline=deadline)
        crossed = ok_d

    st_new = _sync(session)
    if crossed and int(st_new.room_id) != start_room and _read_u16(env, ram.ADDR_SHINESPARK_TIMER, 0) > 0:
        return (
            True,
            int(getattr(session, "frame", f0)) - f0,
            f"carry_flash_suit:0x{start_room:04X}->0x{int(st_new.room_id):04X},stmr={_read_u16(env, ram.ADDR_SHINESPARK_TIMER, 0)}",
        )
    return False, 0, "carry_flash_suit_failed"


# ---------------------------------------------------------------------------
# Primitive 7: Blue Space Jump (`canBlueSpaceJump`)
# ---------------------------------------------------------------------------


def execute_blue_space_jump(
    session: Any,
    direction: str,
    *,
    target_x: int,
    cruise_y: int,
    max_runway_px: int = 240,
    pre_jump_dash_frames: int = 12,
    max_frames: int = 440,
    stop_pred: Callable[[ram.SuperMetroidState], bool] | None = None,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Insane+ Blue Space Jump (``canBlueSpaceJump``): aerial blue-speed flight via Space Jump.

    Charges Speed Booster, launches a blue spin-jump, and uses a closed-loop
    rising-edge ``A`` controller to maintain ``speed_echoes == 4`` while climbing
    or cruising along ``cruise_y`` all the way to ``target_x`` (smashing mid-air
    bomb blocks & enemies with ZERO Bombs!). ZERO RAM writes.
    """
    eff_jobs = _clamp_jobs(jobs)
    env = getattr(session, "env", None)
    if not _can_rollout(env) or _deadline_exceeded(deadline):
        return False, 0, "no_rollout_or_deadline"
    st0 = _sync(session)
    if not (int(st0.equipped_items) & ram.SPEED_BOOSTER_MASK) or not (int(st0.equipped_items) & ram.SPACE_JUMP_MASK):
        return False, 0, "missing_speed_or_space_jump"

    dir_btn = "LEFT" if direction.strip().upper() == "LEFT" else "RIGHT"
    rightward = dir_btn == "RIGHT"
    start_room = int(st0.room_id)
    f0 = int(getattr(session, "frame", 0))
    base_snap = env.em.get_state()

    if read_spark_wram(env)["speed_echoes"] < ECHOES_FULL:
        ok_sc, _, det_sc = build_ultra_short_charge(
            session, dir_btn, max_runway_px=max_runway_px, store_on_charge=False, deadline=deadline, jobs=eff_jobs,
        )
        if not ok_sc:
            _restore(session, base_snap, f0)
            return False, 0, f"bsj_charge_failed:{det_sc}"

    _step_for(session, pre_jump_dash_frames, dir_btn, "B", reason="bsj_build_vel")

    held_a = False
    sj_count = 0
    blue_air_frames = 0
    reached = False

    for f in range(1, max_frames + 1):
        if _deadline_exceeded(deadline):
            break
        st = session.state
        if int(st.room_id) != start_room or int(st.health) <= 0:
            reached = int(st.room_id) != start_room and int(st.health) > 0
            break
        if stop_pred is not None and stop_pred(st):
            reached = True
            break
        past_x = (int(st.samus_x) >= target_x) if rightward else (int(st.samus_x) <= target_x)
        if past_x:
            reached = True
            break

        if f <= 16:
            want_a = True
        elif int(st.vertical_direction) == 2 and int(st.velocity_y) >= 1 and not held_a and int(st.samus_y) >= cruise_y - 10:
            want_a = True
            sj_count += 1
        elif held_a and int(st.vertical_direction) == 1 and int(st.samus_y) > cruise_y:
            want_a = True
        else:
            want_a = False

        st_next = _step(session, dir_btn, "B", "A", reason="bsj_jump") if want_a else _step(session, dir_btn, "B", reason="bsj_glide")
        held_a = want_a
        if int(st_next.vertical_direction) != 0 and read_spark_wram(env)["speed_echoes"] >= ECHOES_FULL:
            blue_air_frames += 1

    if reached and blue_air_frames >= 30:
        st_end = _sync(session)
        return (
            True,
            int(getattr(session, "frame", f0)) - f0,
            f"blue_space_jump:{dir_btn}:sj={sj_count},blue_air={blue_air_frames}f,xy=({st_end.samus_x},{st_end.samus_y})",
        )
    _restore(session, base_snap, f0)
    return False, 0, f"blue_space_jump_miss:sj={sj_count},blue_air={blue_air_frames}f"


# ---------------------------------------------------------------------------
# Specialized Room Solvers (called by try_insane_speed_solver)
# ---------------------------------------------------------------------------


def solve_business_center_short_charge(
    session: Any,
    target_px: tuple[int, int] | None,
    *,
    from_node: int | None = None,
    to_node: int | None = None,
    goal_kind: str = "door",
    lock_color: str | None = None,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Business Center (0xA7DE): 10.4-tile ultra short charge on 12-tile floor -> 458px UP spark!"""
    _ = (from_node, to_node)
    env = getattr(session, "env", None)
    if not _can_rollout(env) or _deadline_exceeded(deadline):
        return False, 0, "no_rollout_or_deadline"
    st0 = _sync(session)
    if int(st0.room_id) != ROOM_BUSINESS_CENTER or not (int(st0.equipped_items) & ram.SPEED_BOOSTER_MASK):
        return False, 0, "bc_precondition_miss"

    f0 = int(getattr(session, "frame", 0))
    base_snap = env.em.get_state()
    charge_dir = "LEFT" if int(st0.samus_x) >= 130 else "RIGHT"

    ok_sc, _, det_sc = build_ultra_short_charge(
        session, charge_dir, max_runway_px=208, store_on_charge=True, deadline=deadline, jobs=jobs,
    )
    if not ok_sc:
        _restore(session, base_snap, f0)
        return False, 0, f"bc_short_charge_failed:{det_sc}"

    # Stand up and walk to col 11 (`x ~ 183..185`), which has a completely clear 458px vertical chimney!
    _step_for(session, 4, reason="bc_stand")
    if int(session.state.samus_x) < 170:
        _step_for(session, 95, "RIGHT", stop=lambda: int(session.state.samus_x) >= 168, reason="bc_align_r")
    elif int(session.state.samus_x) > 192:
        _step_for(session, 40, "LEFT", stop=lambda: int(session.state.samus_x) <= 186, reason="bc_align_l")
    _step_for(session, 12, reason="bc_align_brake")

    _step(session, "A", reason="bc_spark_arm")
    min_y = int(session.state.samus_y)
    for _ in range(110):
        st = _step(session, "UP", "A", reason="bc_spark_up")
        min_y = min(min_y, int(st.samus_y))
        if int(st.samus_y) <= 965 and int(st.pose) not in _FLY_SPARK_POSES:
            break

    if min_y > 1020:
        _restore(session, base_snap, f0)
        return False, 0, f"bc_spark_short:min_y={min_y}"

    if target_px is not None:
        ok_fin = hs._finish_to_goal(
            session,
            target_px,
            start_room_id=ROOM_BUSINESS_CENTER,
            goal_kind=goal_kind,
            lock_color=lock_color,
            max_frames=360,
            deadline=deadline,
        )
        if ok_fin:
            return True, int(getattr(session, "frame", f0)) - f0, f"bc_13t_spark:{det_sc},min_y={min_y}"
        if goal_kind == "door" and int(session.state.room_id) == ROOM_BUSINESS_CENTER:
            _restore(session, base_snap, f0)
            return False, 0, f"bc_finish_failed:min_y={min_y}"

    return True, int(getattr(session, "frame", f0)) - f0, f"bc_13t_spark:{det_sc},min_y={min_y}"


def solve_pre_map_speedball(
    session: Any,
    target_px: tuple[int, int] | None,
    *,
    from_node: int | None = None,
    to_node: int | None = None,
    goal_kind: str = "door",
    lock_color: str | None = None,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Brinstar Pre-Map Room (0x9B9D) n2->n1: 14-tile upper-platform Speedball smashing both bomb blocks (NO Bombs!)."""
    _ = (from_node, to_node)
    env = getattr(session, "env", None)
    if not _can_rollout(env) or _deadline_exceeded(deadline):
        return False, 0, "no_rollout_or_deadline"
    st0 = _sync(session)
    if (
        int(st0.room_id) != ROOM_BRINSTAR_PRE_MAP
        or not (int(st0.equipped_items) & ram.SPEED_BOOSTER_MASK)
        or not (int(st0.equipped_items) & ram.MORPH_BALL_MASK)
    ):
        return False, 0, "premap_precondition_miss"

    f0 = int(getattr(session, "frame", 0))
    base_snap = env.em.get_state()

    # If entering from n2 floor (`y > 100`), jump onto the upper platform (`y ~ 75`, right edge `x ~ 496`).
    if int(st0.samus_y) > 96:
        _step_for(session, 10, reason="pm_settle")
        _step_for(session, 55, "LEFT", "B", stop=lambda: int(session.state.samus_x) <= 545, reason="pm_to_plat")
        _step_for(session, 28, "LEFT", "A", reason="pm_jump_plat")
        _step_for(session, 24, reason="pm_land_plat")
        _step_for(session, 40, "RIGHT", stop=lambda: int(session.state.samus_x) >= 496, reason="pm_align_edge")
        _step_for(session, 14, reason="pm_brake_edge")

    if int(session.state.samus_y) > 96:
        _restore(session, base_snap, f0)
        return False, 0, "premap_plat_reach_failed"

    ok_sb, _, det_sb = execute_speedball(
        session,
        "LEFT",
        max_runway_px=240,
        target_x=72,
        max_drop_y=110,
        roll_budget=70,
        deadline=deadline,
        jobs=jobs,
    )
    if not ok_sb:
        _restore(session, base_snap, f0)
        return False, 0, f"premap_speedball_failed:{det_sb}"

    # Drop down to n1 door (8, 136) and exit cleanly!
    if target_px is not None:
        _step_for(session, 24, "LEFT", reason="pm_drop_to_n1")
        hs._stand_up_clean(session, max_frames=16)
        ok_fin = hs._finish_to_goal(
            session,
            target_px,
            start_room_id=ROOM_BRINSTAR_PRE_MAP,
            goal_kind=goal_kind,
            lock_color=lock_color,
            max_frames=240,
            deadline=deadline,
        )
        if not ok_fin:
            _restore(session, base_snap, f0)
            return False, 0, f"premap_finish_failed:{det_sb}"
    return True, int(getattr(session, "frame", f0)) - f0, f"premap_speedball:{det_sb}"


def solve_sponge_bath_stutter_water(
    session: Any,
    target_px: tuple[int, int] | None,
    *,
    from_node: int | None = None,
    to_node: int | None = None,
    goal_kind: str = "door",
    lock_color: str | None = None,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Sponge Bath (0xCD5C) n1->n2: Suitless Stutter Water Shinecharge -> spark UP-RIGHT out of water to n2!"""
    _ = (from_node, to_node)
    env = getattr(session, "env", None)
    if not _can_rollout(env) or _deadline_exceeded(deadline):
        return False, 0, "no_rollout_or_deadline"
    st0 = _sync(session)
    if int(st0.room_id) != ROOM_SPONGE_BATH or not (int(st0.equipped_items) & ram.SPEED_BOOSTER_MASK):
        return False, 0, "spongebath_precondition_miss"

    f0 = int(getattr(session, "frame", 0))
    base_snap = env.em.get_state()

    ok_sw, _, det_sw = execute_stutter_water_shinecharge(
        session,
        "RIGHT",
        store_on_charge=True,
        pre_walk_candidates=(0, 4),
        run_before_stutter_candidates=(16, 14, 18, 12, 20, 10, 22),
        stutter_gap_candidates=(1, 2),
        underwater_budget=220,
        require_submerged=True,
        deadline=deadline,
        jobs=jobs,
    )
    if not ok_sw:
        _restore(session, base_snap, f0)
        return False, 0, f"spongebath_stutter_failed:{det_sw}"

    # Step slightly left (~16f) underwater to clear the right ledge overhang, then spark UP-RIGHT onto the high ledge!
    _step_for(session, 5, reason="sb_uw_stand")
    _step_for(session, 16, "LEFT", reason="sb_uw_clear_overhang")
    _step_for(session, 6, reason="sb_uw_brake")
    _step(session, "A", reason="sb_uw_spark_arm")
    for _ in range(52):
        st = _step(session, "RIGHT", "R", "A", reason="sb_uw_spark_up_right")
        if int(st.samus_x) >= 390 and int(st.samus_y) <= 145:
            break

    # Walk right onto the ledge, shoot the right door cap cleanly, and walk through door n2!
    if target_px is not None:
        for f_w in range(1, 160):
            if _deadline_exceeded(deadline):
                break
            st = session.state
            if int(st.room_id) != ROOM_SPONGE_BATH:
                break
            if int(st.samus_x) >= 435 and f_w % 10 in (2, 3):
                _step(session, "RIGHT", "X", reason="sb_open_n2")
            else:
                _step(session, "RIGHT", reason="sb_walk_n2")
        if int(session.state.room_id) != ROOM_SPONGE_BATH or int(session.state.door_transition) != 0:
            ok_d, _ = skills._wait_door_transition(session, ROOM_SPONGE_BATH, deadline=deadline)
            if ok_d:
                return True, int(getattr(session, "frame", f0)) - f0, f"spongebath_stutter_water:{det_sw}"
        ok_fin = hs._finish_to_goal(
            session,
            target_px,
            start_room_id=ROOM_SPONGE_BATH,
            goal_kind=goal_kind,
            lock_color=lock_color,
            max_frames=220,
            deadline=deadline,
        )
        if not ok_fin:
            _restore(session, base_snap, f0)
            return False, 0, f"spongebath_exit_failed:{det_sw}"
    return True, int(getattr(session, "frame", f0)) - f0, f"spongebath_stutter_water:{det_sw}"


def solve_landing_site_blue_space_jump(
    session: Any,
    target_px: tuple[int, int] | None,
    *,
    from_node: int | None = None,
    to_node: int | None = None,
    goal_kind: str = "door",
    lock_color: str | None = None,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Landing Site (0x91F8) -> n1 (Gauntlet): Blue Space Jump smashing all 8 Gauntlet bomb blocks (NO Bombs/Morph!)."""
    _ = (from_node, to_node)
    env = getattr(session, "env", None)
    if not _can_rollout(env) or _deadline_exceeded(deadline):
        return False, 0, "no_rollout_or_deadline"
    st0 = _sync(session)
    if (
        int(st0.room_id) != ROOM_LANDING_SITE
        or not (int(st0.equipped_items) & ram.SPEED_BOOSTER_MASK)
        or not (int(st0.equipped_items) & ram.SPACE_JUMP_MASK)
    ):
        return False, 0, "ls_bsj_precondition_miss"

    f0 = int(getattr(session, "frame", 0))
    base_snap = env.em.get_state()

    # If starting left of ship (`x < 1550`), run right to the clean bottom-right runway (`x ~ 1610`).
    if int(st0.samus_x) < 1550 and int(st0.samus_y) >= 1000:
        for _ in range(300):
            if _deadline_exceeded(deadline):
                break
            st = session.state
            if int(st.samus_x) >= 1610 and int(st.vertical_direction) == 0:
                break
            if 960 <= int(st.samus_x) <= 1070 and int(st.vertical_direction) == 0:
                _step(session, "RIGHT", "B", "A", reason="ls_bsj_hop_ship")
            else:
                _step(session, "RIGHT", "B", reason="ls_bsj_to_runway")
        _step_for(session, 24, reason="ls_bsj_brake")
        _step(session, "LEFT", reason="ls_bsj_turn_l")
        _step_for(session, 12, reason="ls_bsj_plant")

    bb0 = _count_bomb_blocks(env, 36, 43, 28, 42)
    ok_bsj, _, det_bsj = execute_blue_space_jump(
        session,
        "LEFT",
        target_x=455,
        cruise_y=608,
        max_runway_px=240,
        pre_jump_dash_frames=12,
        max_frames=460,
        deadline=deadline,
        jobs=jobs,
    )
    if not ok_bsj:
        _restore(session, base_snap, f0)
        return False, 0, f"ls_bsj_failed:{det_bsj}"

    bb1 = _count_bomb_blocks(env, 36, 43, 28, 42)
    if target_px is not None:
        ok_fin = hs._finish_to_goal(
            session,
            target_px,
            start_room_id=ROOM_LANDING_SITE,
            goal_kind=goal_kind,
            lock_color=lock_color,
            max_frames=260,
            deadline=deadline,
        )
        if not ok_fin:
            _restore(session, base_snap, f0)
            return False, 0, f"ls_bsj_finish_failed:bb={bb0}->{bb1}"
    return True, int(getattr(session, "frame", f0)) - f0, f"ls_blue_space_jump:{det_bsj},bb={bb0}->{bb1}"


def solve_landing_site_temporary_blue(
    session: Any,
    target_px: tuple[int, int] | None,
    *,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Landing Site (0x91F8) bottom-right passage: Chained Temporary Blue hops smashing bomb blocks (NO Bombs!)."""
    _ = target_px
    env = getattr(session, "env", None)
    if not _can_rollout(env) or _deadline_exceeded(deadline):
        return False, 0, "no_rollout_or_deadline"
    st0 = _sync(session)
    if (
        int(st0.room_id) != ROOM_LANDING_SITE
        or not (int(st0.equipped_items) & ram.SPEED_BOOSTER_MASK)
        or not (int(st0.equipped_items) & ram.MORPH_BALL_MASK)
    ):
        return False, 0, "ls_tb_precondition_miss"

    f0 = int(getattr(session, "frame", 0))
    base_snap = env.em.get_state()

    if int(st0.samus_x) < 1300:
        for _ in range(260):
            st = session.state
            if int(st.samus_x) >= 1320 and int(st.vertical_direction) == 0:
                break
            if 960 <= int(st.samus_x) <= 1070 and int(st.vertical_direction) == 0:
                _step(session, "RIGHT", "B", "A", reason="ls_tb_hop_ship")
            else:
                _step(session, "RIGHT", "B", reason="ls_tb_to_start")
        _step_for(session, 24, reason="ls_tb_brake")

    bb0 = _count_bomb_blocks(env, 72, 78, 105, 118)
    ok_tb, _, det_tb = execute_temporary_blue_chain(
        session,
        "RIGHT",
        target_x=1675,
        max_hops=10,
        min_hops=3,
        max_runway_px=240,
        smash_at_end=True,
        deadline=deadline,
        jobs=jobs,
    )
    if not ok_tb:
        _restore(session, base_snap, f0)
        return False, 0, f"ls_tb_failed:{det_tb}"
    bb1 = _count_bomb_blocks(env, 72, 78, 105, 118)
    if bb1 < bb0:
        return True, int(getattr(session, "frame", f0)) - f0, f"ls_tb_chain:{det_tb},bb={bb0}->{bb1}"
    _restore(session, base_snap, f0)
    return False, 0, f"ls_tb_no_smash:bb={bb0}->{bb1}"


def solve_mission_impossible_spike_suit(
    session: Any,
    target_px: tuple[int, int] | None = None,
    *,
    carry_through_door: bool = False,
    spark_in_next_room: bool = False,
    lock_color: str | None = None,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Mission Impossible Room (0x9E11): Spike Suit -> Permanent Flash Suit (``$0A68 == 1``) + optional door carry."""
    _ = target_px
    env = getattr(session, "env", None)
    if not _can_rollout(env) or _deadline_exceeded(deadline):
        return False, 0, "no_rollout_or_deadline"
    st0 = _sync(session)
    if (
        int(st0.room_id) != ROOM_MISSION_IMPOSSIBLE
        or not (int(st0.equipped_items) & ram.SPEED_BOOSTER_MASK)
        or not (int(st0.equipped_items) & ram.MORPH_BALL_MASK)
    ):
        return False, 0, "mi_ss_precondition_miss"

    f0 = int(getattr(session, "frame", 0))
    base_snap = env.em.get_state()

    # If starting at right door n1 (`x > 200`), hop cleanly to the left flat runway (`x <= 80`).
    if int(st0.samus_x) > 200:
        _step_for(session, 30, reason="mi_settle")
        for f in range(180):
            st = session.state
            if int(st.samus_x) <= 56 and int(st.vertical_direction) == 0:
                break
            if int(st.samus_x) > 240:
                want_a = (int(st.vertical_direction) == 0) or (int(st.vertical_direction) == 2 and int(st.samus_y) > 120 and f % 2 == 0)
                if want_a and f % 6 == 0:
                    _step(session, "LEFT", "A", "X", reason="mi_fly_clear")
                elif want_a:
                    _step(session, "LEFT", "A", reason="mi_fly")
                else:
                    _step(session, "LEFT", reason="mi_move")
            else:
                _step(session, "LEFT", "X", reason="mi_clear") if f % 8 == 0 else _step(session, "LEFT", reason="mi_move")
        _step_for(session, 30, reason="mi_land_settle")
        _step_for(session, 60, stop=lambda: _read_u16(env, _ADDR_INVULN_TIMER, 0) == 0, reason="mi_wait_inv")
        _step(session, "RIGHT", reason="mi_face_r")
        _step_for(session, 10, reason="mi_plant")

    ok_sc, _, det_sc = build_ultra_short_charge(
        session, "RIGHT", max_runway_px=224, store_on_charge=True, deadline=deadline, jobs=jobs,
    )
    if not ok_sc:
        _restore(session, base_snap, f0)
        return False, 0, f"mi_short_charge_failed:{det_sc}"

    ok_ss, _, det_ss = execute_spike_suit(
        session, "RIGHT", spark_dir="RIGHT", wait_for_flash_suit=True, deadline=deadline, jobs=jobs,
    )
    if not ok_ss:
        _restore(session, base_snap, f0)
        return False, 0, f"mi_spike_suit_failed:{det_ss}"

    detail = f"mi_spike_suit:{det_ss}"
    if carry_through_door:
        ok_c, _, det_c = carry_flash_suit_through_door(
            session, "RIGHT", lock_color=lock_color, shoot_door=True, max_frames=160, deadline=deadline,
        )
        if not ok_c:
            _restore(session, base_snap, f0)
            return False, 0, f"mi_carry_failed:{det_c}"
        detail = f"{detail}|{det_c}"
        if spark_in_next_room:
            _step_for(session, 15, reason="mi_next_room_settle")
            ok_sp, _, det_sp = fire_flash_suit_spark(session, "RIGHT", travel_budget=90, deadline=deadline)
            if not ok_sp:
                _restore(session, base_snap, f0)
                return False, 0, f"mi_next_spark_failed:{det_sp}"
            detail = f"{detail}|{det_sp}"

    return True, int(getattr(session, "frame", f0)) - f0, detail


def solve_lava_dive_bounce_ball(
    session: Any,
    target_px: tuple[int, int] | None = None,
    *,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Lava Dive Room (0xAF14) n2: Suitless Bounce Ball retaining horizontal momentum into lava!"""
    _ = target_px
    env = getattr(session, "env", None)
    if not _can_rollout(env) or _deadline_exceeded(deadline):
        return False, 0, "no_rollout_or_deadline"
    st0 = _sync(session)
    if int(st0.room_id) != ROOM_LAVA_DIVE or not (int(st0.equipped_items) & ram.MORPH_BALL_MASK):
        return False, 0, "lavadive_bb_precondition_miss"

    f0 = int(getattr(session, "frame", 0))
    base_snap = env.em.get_state()

    if int(st0.samus_x) > 910:
        _step_for(session, 35, "LEFT", "B", stop=lambda: int(session.state.samus_x) <= 885, reason="ld_to_cliff")
    ok_bb, _, det_bb = execute_bounce_ball(
        session, "LEFT", min_liquid_y=208, target_x=780, deadline=deadline, jobs=jobs,
    )
    if ok_bb:
        return True, int(getattr(session, "frame", f0)) - f0, f"lavadive_{det_bb}"
    _restore(session, base_snap, f0)
    return False, 0, f"lavadive_bb_failed:{det_bb}"


# ---------------------------------------------------------------------------
# Phase 2 Insane+ Seed & RoomGym Wall Solvers (100% Clean, ZERO RAM writes)
# ---------------------------------------------------------------------------


def solve_landing_site_n3_insane(
    session: Any,
    target_px: tuple[int, int] | None,
    *,
    from_node: int | None = None,
    to_node: int | None = None,
    goal_kind: str = "door",
    lock_color: str | None = None,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Landing Site (0x91F8) * -> n3 (2296, 392) for low-HP Reserve loadouts (e.g. insane_cf).

    Cleanly tops off HP via Pause Manual Reserve transfer (or fast B-dash to Ship) so
    the diagonal UP_RIGHT valley shinespark clears n3 reliably on 49 HP + Reserve loadouts.
    """
    env = getattr(session, "env", None)
    if not _can_rollout(env) or _deadline_exceeded(deadline):
        return False, 0, "no_rollout_or_deadline"
    st0 = _sync(session)
    if int(st0.room_id) != ROOM_LANDING_SITE or not (int(st0.equipped_items) & ram.SPEED_BOOSTER_MASK):
        return False, 0, "ls_n3_precondition_miss"

    f0 = int(getattr(session, "frame", 0))
    base_snap = env.em.get_state()

    if int(st0.health) < 95 and _read_u16(env, _ADDR_RESERVE_ENERGY, 0) > 0:
        refill_from_reserve_via_pause(session, min_hp=95, deadline=deadline)

    # Fallback: if still <95 HP (no Reserve), dash cleanly to Ship hatch (x=1144) and refill!
    if int(session.state.health) < 95 and int(session.state.max_health) >= 99 and int(session.state.samus_x) < 1800:
        for _ in range(420):
            st = session.state
            if abs(int(st.samus_x) - 1144) <= 4 and int(st.samus_y) <= 1096 and int(st.vertical_direction) == 0:
                break
            if int(st.health) <= 0 or _deadline_exceeded(deadline):
                break
            dx = "LEFT" if int(st.samus_x) > 1144 else "RIGHT"
            if int(st.samus_y) > 1110 and int(st.vertical_direction) == 0 and 940 <= int(st.samus_x) <= 1280:
                _step(session, dx, "B", "A", reason="ls_ship_hop")
            else:
                _step(session, dx, "B", reason="ls_ship_dash")

    eff_target = target_px if target_px is not None else (2296, 392)
    ok, _, det = hs.solve_landing_site_spark_n3(
        session,
        eff_target,
        from_node=from_node,
        to_node=to_node,
        goal_kind=goal_kind,
        lock_color=lock_color,
        deadline=deadline,
        jobs=_clamp_jobs(jobs),
    )
    if ok:
        return True, int(getattr(session, "frame", f0)) - f0, f"ls_n3_insane:{det}"
    _restore(session, base_snap, f0)
    return False, 0, f"ls_n3_insane_failed:{det}"


def solve_landing_site_gauntlet_spark(
    session: Any,
    target_px: tuple[int, int] | None,
    *,
    goal_kind: str = "door",
    lock_color: str | None = None,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Landing Site (0x91F8) * -> n1 (Gauntlet) WITHOUT SpaceJump: UP_LEFT valley spark into Gauntlet + Bomb/PB."""
    _ = jobs
    env = getattr(session, "env", None)
    if not _can_rollout(env) or _deadline_exceeded(deadline):
        return False, 0, "no_rollout_or_deadline"
    st0 = _sync(session)
    eq = int(st0.equipped_items)
    has_bombs = bool(eq & ram.BOMBS_MASK)
    has_pb = int(st0.power_bombs) >= 1
    if (
        int(st0.room_id) != ROOM_LANDING_SITE
        or not (eq & ram.SPEED_BOOSTER_MASK)
        or not (eq & ram.MORPH_BALL_MASK)
        or (not has_bombs and not has_pb)
    ):
        return False, 0, "ls_gauntlet_precondition_miss"

    f0 = int(getattr(session, "frame", 0))
    base_snap = env.em.get_state()

    if int(st0.health) < 95 and _read_u16(env, _ADDR_RESERVE_ENERGY, 0) > 0:
        refill_from_reserve_via_pause(session, min_hp=95, deadline=deadline)
    if int(session.state.health) < 75:
        _restore(session, base_snap, f0)
        return False, 0, "ls_gauntlet_low_hp"

    # Run right past the Ship to x >= 1560 (bottom valley right runway), brake, charge LEFT & store at x <= 1055!
    if int(session.state.samus_x) < 1500:
        for _ in range(440):
            if _deadline_exceeded(deadline) or int(session.state.health) <= 0:
                break
            st = session.state
            if int(st.samus_x) >= 1570 and int(st.vertical_direction) == 0:
                break
            if 960 <= int(st.samus_x) <= 1070 and int(st.vertical_direction) == 0:
                _step(session, "RIGHT", "B", "A", reason="ls_g_hop_ship")
            else:
                _step(session, "RIGHT", "B", reason="ls_g_to_right")
        _step_for(session, 24, reason="ls_g_brake")

    stored = False
    for _ in range(220):
        if _deadline_exceeded(deadline):
            break
        st = _step(session, "LEFT", "B", reason="ls_g_charge_l")
        if read_spark_wram(env)["speed_echoes"] >= ECHOES_FULL and int(st.samus_x) <= 1055:
            _step_for(
                session, 6, "DOWN",
                stop=lambda: read_spark_wram(env)["spark_timer"] > 0,
                reason="ls_g_store",
            )
            stored = read_spark_wram(env)["spark_timer"] > 0
            break
    if not stored:
        _restore(session, base_snap, f0)
        return False, 0, "ls_g_store_failed"

    _step_for(session, 4, reason="ls_g_stand")
    _step(session, "A", reason="ls_g_arm")
    for _ in range(130):
        if _deadline_exceeded(deadline):
            break
        st = _step(session, "LEFT", "R", "A", reason="ls_g_spark_ul")
        if int(st.samus_x) <= 610 and int(st.samus_y) <= 650 and int(st.pose) not in _ANY_SPARK_POSES:
            break

    if int(session.state.samus_y) > 680 or int(session.state.samus_x) > 640:
        _restore(session, base_snap, f0)
        return False, 0, f"ls_g_spark_missed:xy=({session.state.samus_x},{session.state.samus_y})"

    # Landed directly inside the Gauntlet tunnel (597, 635) with bb 8->6! Clear remaining blocks & exit n1!
    skills._morph_down(session, max_frames=24)
    if has_pb:
        skills.ensure_weapon_selected(session, 3, max_frames=20)
        _step(session, "X", reason="ls_g_pb")
        _step_for(session, 95, reason="ls_g_pb_wait")
    else:
        skills.ensure_weapon_selected(session, 0, max_frames=20)
        for f_b in range(1, 240):
            if _deadline_exceeded(deadline) or int(session.state.samus_x) <= 470:
                break
            if f_b % 24 == 1:
                _step(session, "LEFT", "X", reason="ls_g_bomb")
            else:
                _step(session, "LEFT", reason="ls_g_roll")
    hs._stand_up_clean(session, max_frames=20)
    eff_target = target_px if target_px is not None else (8, 648)
    ok_fin = hs._finish_to_goal(
        session, eff_target, start_room_id=ROOM_LANDING_SITE, goal_kind=goal_kind,
        lock_color=lock_color, max_frames=360, deadline=deadline,
    )
    if ok_fin:
        return True, int(getattr(session, "frame", f0)) - f0, "ls_gauntlet_ul_spark"
    _restore(session, base_snap, f0)
    return False, 0, "ls_gauntlet_finish_failed"


def solve_dachora_room_insane(
    session: Any,
    target_px: tuple[int, int] | None,
    *,
    from_node: int | None = None,
    to_node: int | None = None,
    goal_kind: str = "door",
    lock_color: str | None = None,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Dachora Room (0x9CB3) ALL 3 Insane+ walls: ``n1->n2``, ``n2->n1``, ``n2->n3``.

    - ``n1->n2``: Full SpeedBooster dash RIGHT smashing all 20 bomb blocks + 6 speed floor
      blocks at ``r012``, dropping cleanly down the chimney and running LEFT into ``n2``.
    - ``n2->n1`` & ``n2->n3``: Pause Manual Reserve refill (``49->99 HP`` on ``insane_cf``),
      bottom runway SpeedBooster charge + store, 8 consecutive 14-frame single-wall-jumps up
      ``col 75`` preserving ``$0A68``, mid-air ``UP`` shinespark at ``y <= 1150`` rocketing
      980px through all ``r012`` speed blocks, then safe top-floor run/shoot to ``n1`` or ``n3``.
    ZERO RAM writes.
    """
    _ = (from_node, jobs)
    env = getattr(session, "env", None)
    if not _can_rollout(env) or _deadline_exceeded(deadline):
        return False, 0, "no_rollout_or_deadline"
    st0 = _sync(session)
    if int(st0.room_id) != ROOM_DACHORA or not (int(st0.equipped_items) & ram.SPEED_BOOSTER_MASK):
        return False, 0, "dachora_precondition_miss"

    f0 = int(getattr(session, "frame", 0))
    base_snap = env.em.get_state()

    want_n2 = (to_node == 2) or (target_px is not None and int(target_px[1]) >= 1400)
    want_n3 = (to_node == 3) or (target_px is not None and int(target_px[0]) >= 1500 and int(target_px[1]) <= 300)
    want_n1 = (to_node == 1) or (target_px is not None and int(target_px[0]) <= 200 and int(target_px[1]) <= 300)

    # Branch A: Top (n1/n3) -> Bottom n2 (8, 1672): blue-speed dash smashing bomb + speed floor blocks!
    if want_n2 and int(st0.samus_y) <= 300:
        for _ in range(280):
            if _deadline_exceeded(deadline) or int(session.state.health) <= 0:
                break
            st = _step(session, "RIGHT", "B", reason="dc_top_dash")
            if int(st.samus_y) >= 240:
                break
        if int(session.state.samus_y) < 220:
            _restore(session, base_snap, f0)
            return False, 0, "dachora_floor_break_failed"
        for _ in range(380):
            if _deadline_exceeded(deadline) or int(session.state.health) <= 0:
                break
            st = _step(session, reason="dc_shaft_fall")
            if int(st.samus_y) >= 1690 and int(st.vertical_direction) == 0:
                break
        is_blue = not lock_color or lock_color.strip().lower() in ("blue", "open", "beam", "")
        for f in range(1, 380):
            if _deadline_exceeded(deadline) or int(session.state.health) <= 0:
                break
            st = session.state
            if int(st.room_id) != ROOM_DACHORA or int(st.door_transition) != 0:
                ok_d, _ = skills._wait_door_transition(session, ROOM_DACHORA, deadline=deadline)
                if ok_d:
                    return True, int(getattr(session, "frame", f0)) - f0, "dachora_n1_n2_speed_drop"
                break
            if int(st.samus_x) <= 64:
                if is_blue:
                    _step(session, "LEFT", "X", reason="dc_n2_door") if f % 6 < 2 else _step(session, "LEFT", reason="dc_n2_in")
                else:
                    if hs._finish_to_goal(
                        session, target_px or (8, 1672), start_room_id=ROOM_DACHORA,
                        goal_kind=goal_kind, lock_color=lock_color, max_frames=240, deadline=deadline,
                    ):
                        return True, int(getattr(session, "frame", f0)) - f0, "dachora_n1_n2_locked"
                    break
            elif int(st.samus_x) <= 135 and int(st.vertical_direction) == 0:
                _step(session, "LEFT", "B", "A", reason="dc_n2_hop")
            else:
                _step(session, "LEFT", "B", reason="dc_n2_run")
        _restore(session, base_snap, f0)
        return False, 0, "dachora_n1_n2_failed"

    # Branch B: Bottom n2 -> Top n1 / n3 via Reserve refill + 8x single-wall-jump + mid-air UP shinespark!
    if (want_n1 or want_n3) and int(st0.samus_y) >= 1400:
        if int(st0.health) < 95 and _read_u16(env, _ADDR_RESERVE_ENERGY, 0) > 0:
            refill_from_reserve_via_pause(session, min_hp=95, deadline=deadline)
        if int(session.state.health) < 90:
            _restore(session, base_snap, f0)
            return False, 0, f"dachora_low_hp:{session.state.health}"

        stored = False
        for _ in range(320):
            if _deadline_exceeded(deadline) or int(session.state.health) <= 0:
                break
            st = _step(session, "RIGHT", "B", reason="dc_bot_run")
            if read_spark_wram(env)["speed_echoes"] >= ECHOES_FULL and int(st.samus_x) >= 1118:
                _step_for(
                    session, 6, "DOWN",
                    stop=lambda: read_spark_wram(env)["spark_timer"] > 0,
                    reason="dc_bot_store",
                )
                stored = read_spark_wram(env)["spark_timer"] > 0
                break
        if not stored:
            _restore(session, base_snap, f0)
            return False, 0, "dachora_bot_store_failed"

        _step(session, "UP", reason="dc_st1")
        _step_for(session, 3, reason="dc_st2")
        for _ in range(10):
            if int(_step(session, "RIGHT", "B", reason="dc_mr").samus_x) >= 1165:
                break
        _step(session, "RIGHT", "B", "A", reason="dc_spin0")
        wj = 0
        sparked = False
        since_kick = 0
        for _ in range(280):
            if _deadline_exceeded(deadline) or int(session.state.health) <= 0:
                break
            st = session.state
            stmr = read_spark_wram(env)["spark_timer"]
            x, y, vd, pose = int(st.samus_x), int(st.samus_y), int(st.vertical_direction), int(st.pose)
            if y <= 178:
                break
            if not sparked and stmr > 0 and (y <= 1050 or (stmr <= 12 and y <= 1220)):
                _step(session, "X", reason="dc_unspin")
                _step(session, "UP", "A", reason="dc_midair_arm")
                sparked = True
                continue
            if sparked:
                _step(session, "UP", "A", reason="dc_midair_up")
                continue
            since_kick += 1
            if pose in (0x19, 0x1A, 0x83, 0x84) and vd != 0 and x >= 1191 and (wj == 0 or since_kick >= 14):
                if hc._do_wall_kick(session, "LEFT", reason="dc_swj"):
                    wj += 1
                    since_kick = 0
                    continue
            if wj > 0 and since_kick <= 5:
                _step(session, "LEFT", "A", reason="dc_swj_away")
            else:
                _step(session, "RIGHT", "B", "A", reason="dc_swj_ret") if vd == 1 else _step(session, "RIGHT", "B", reason="dc_swj_fall")

        if int(session.state.samus_y) > 220 or int(session.state.health) <= 0:
            _restore(session, base_snap, f0)
            return False, 0, f"dachora_climb_failed:y={session.state.samus_y},wj={wj}"

        # Steer RIGHT onto solid r012 floor (x >= 1225) so Samus doesn't drop back into the chimney!
        for _ in range(70):
            if int(session.state.samus_x) >= 1225 and int(session.state.vertical_direction) == 0:
                break
            _step(session, "RIGHT", reason="dc_land_top")

        is_blue = not lock_color or lock_color.strip().lower() in ("blue", "open", "beam", "")
        if want_n3:
            for f in range(1, 340):
                if _deadline_exceeded(deadline) or int(session.state.health) <= 0:
                    break
                st = session.state
                if int(st.room_id) != ROOM_DACHORA or int(st.door_transition) != 0:
                    ok_d, _ = skills._wait_door_transition(session, ROOM_DACHORA, deadline=deadline)
                    if ok_d:
                        return True, int(getattr(session, "frame", f0)) - f0, f"dachora_n2_n3_wj_spark:wj={wj}"
                    break
                if int(st.samus_x) >= 1720:
                    if is_blue:
                        _step(session, "RIGHT", "X", reason="dc_n3_door") if f % 6 < 2 else _step(session, "RIGHT", reason="dc_n3_in")
                    else:
                        if hs._finish_to_goal(
                            session, target_px or (1784, 136), start_room_id=ROOM_DACHORA,
                            goal_kind=goal_kind, lock_color=lock_color, max_frames=240, deadline=deadline,
                        ):
                            return True, int(getattr(session, "frame", f0)) - f0, f"dachora_n2_n3_locked:wj={wj}"
                        break
                elif f % 8 < 2:
                    _step(session, "RIGHT", "B", "X", reason="dc_n3_shoot")
                else:
                    _step(session, "RIGHT", "B", reason="dc_n3_run")
        else:
            ok_fin = hs._finish_to_goal(
                session, target_px or (8, 136), start_room_id=ROOM_DACHORA,
                goal_kind=goal_kind, lock_color=lock_color, max_frames=600, deadline=deadline,
            )
            if ok_fin:
                return True, int(getattr(session, "frame", f0)) - f0, f"dachora_n2_n1_wj_spark:wj={wj}"

    _restore(session, base_snap, f0)
    return False, 0, "dachora_insane_failed"


def solve_speed_booster_hall_n2_n1(
    session: Any,
    target_px: tuple[int, int] | None,
    *,
    goal_kind: str = "door",
    lock_color: str | None = None,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Speed Booster Hall (0xACF0) n2 -> n1: continuous blue-speed dash LEFT over r26 crumble floors (0 damage!)."""
    _ = jobs
    env = getattr(session, "env", None)
    if not _can_rollout(env) or _deadline_exceeded(deadline):
        return False, 0, "no_rollout_or_deadline"
    st0 = _sync(session)
    if (
        int(st0.room_id) != ROOM_SPEED_BOOSTER_HALL
        or not (int(st0.equipped_items) & ram.SPEED_BOOSTER_MASK)
        or int(st0.samus_x) < 2600
    ):
        return False, 0, "sbh_precondition_miss"

    f0 = int(getattr(session, "frame", 0))
    base_snap = env.em.get_state()
    is_blue = not lock_color or lock_color.strip().lower() in ("blue", "open", "beam", "")

    for f in range(1, 640):
        if _deadline_exceeded(deadline) or int(session.state.health) <= 0:
            break
        st = session.state
        if int(st.room_id) != ROOM_SPEED_BOOSTER_HALL or int(st.door_transition) != 0:
            ok_d, _ = skills._wait_door_transition(session, ROOM_SPEED_BOOSTER_HALL, deadline=deadline)
            if ok_d:
                return True, int(getattr(session, "frame", f0)) - f0, "sbh_n2_n1_speed_dash"
            break
        x, y, vd = int(st.samus_x), int(st.samus_y), int(st.vertical_direction)
        if x <= 64 and y <= 185:
            if is_blue:
                _step(session, "LEFT", "X", reason="sbh_door") if f % 6 < 2 else _step(session, "LEFT", reason="sbh_in")
            else:
                if hs._finish_to_goal(
                    session, target_px or (8, 136), start_room_id=ROOM_SPEED_BOOSTER_HALL,
                    goal_kind=goal_kind, lock_color=lock_color, max_frames=240, deadline=deadline,
                ):
                    return True, int(getattr(session, "frame", f0)) - f0, "sbh_n2_n1_locked"
                break
        elif x <= 380 and y > 160:
            _step(session, "LEFT", "B", "A", reason="sbh_up") if (vd == 0 or (vd == 1 and y > 130)) else _step(session, "LEFT", "B", reason="sbh_up_f")
        else:
            cd = ram.read_room_clipdata(env)
            wall_ah = int(cd.clip[max(0, min(cd.height - 1, y // 16)), max(0, (x - 18) // 16)]) == 8
            if wall_ah and vd == 0:
                _step(session, "LEFT", "B", "A", reason="sbh_hop")
            else:
                _step(session, "LEFT", "B", reason="sbh_dash")

    _restore(session, base_snap, f0)
    return False, 0, "sbh_n2_n1_failed"


def solve_aqueduct_insane(
    session: Any,
    target_px: tuple[int, int] | None,
    *,
    from_node: int | None = None,
    to_node: int | None = None,
    goal_kind: str = "door",
    lock_color: str | None = None,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Aqueduct (0xD5A7) ``n1/n6 -> n3/n4`` suitless PB breach + ``r42`` snail-skip + bomb drop to sand pits."""
    _ = (from_node, lock_color, jobs)
    env = getattr(session, "env", None)
    if not _can_rollout(env) or _deadline_exceeded(deadline):
        return False, 0, "no_rollout_or_deadline"
    st0 = _sync(session)
    eq = int(st0.equipped_items)
    if int(st0.room_id) != ROOM_AQUEDUCT or goal_kind != "door":
        return False, 0, "aq_precondition_miss"

    want_n3 = (to_node == 3) or (target_px is not None and 280 <= int(target_px[0]) <= 490 and int(target_px[1]) >= 720)
    want_n4 = (to_node == 4) or (target_px is not None and 800 <= int(target_px[0]) <= 1000 and int(target_px[1]) >= 720)
    if not (want_n3 or want_n4):
        return False, 0, "aq_not_sand_exit"

    f0 = int(getattr(session, "frame", 0))
    base_snap = env.em.get_state()

    # Step 1: Reach r42 (y >= 620). From n1 (x < 180, 340 <= y <= 460), drop & breach r30/r33 with 1 Power Bomb!
    if int(st0.samus_y) < 600:
        if 340 <= int(st0.samus_y) <= 465 and int(st0.samus_x) < 180:
            if not (eq & ram.MORPH_BALL_MASK) or int(st0.power_bombs) < 1:
                _restore(session, base_snap, f0)
                return False, 0, "aq_n1_need_pb"
            for _ in range(180):
                if _deadline_exceeded(deadline) or int(session.state.health) <= 0:
                    break
                if int(session.state.samus_y) >= 455 and int(session.state.vertical_direction) == 0:
                    break
                _step(session, "RIGHT", reason="aq_d1") if int(session.state.samus_x) < 128 else _step(session, reason="aq_d1w")
            skills._morph_down(session, max_frames=25)
            skills.ensure_weapon_selected(session, 3, max_frames=24)
            _step(session, "X", reason="aq_pb1")
            for _ in range(380):
                if _deadline_exceeded(deadline) or int(session.state.samus_y) >= 625:
                    break
                x = int(session.state.samus_x)
                if x > 130:
                    _step(session, "LEFT", reason="aq_d2l")
                elif x < 118:
                    _step(session, "RIGHT", reason="aq_d2r")
                else:
                    _step(session, reason="aq_d2w")
            hs._stand_up_clean(session, max_frames=24)
        else:
            # From n6 (top-left door y < 200): walk/hop right into cols 18..29 shaft (x >= 330) & drop to r42!
            for _ in range(720):
                if _deadline_exceeded(deadline) or int(session.state.health) <= 0:
                    break
                if int(session.state.samus_y) >= 620:
                    break
                if int(session.state.samus_x) < 330:
                    _step(session, "RIGHT", "A", reason="aq_n6_hop") if int(session.state.vertical_direction) == 0 else _step(session, "RIGHT", reason="aq_n6_r")
                else:
                    _step(session, reason="aq_n6_drop")

    if int(session.state.samus_y) < 600 or int(session.state.health) <= 0:
        _restore(session, base_snap, f0)
        return False, 0, "aq_r42_drop_failed"

    # Step 2: Walk RIGHT along r42 (jumping cleanly over 0xDBBF snails!) to col 90 (x=1450) & bomb (90, 42)!
    for f in range(1, 2200):
        if _deadline_exceeded(deadline) or int(session.state.health) <= 0:
            break
        st = session.state
        if int(st.samus_x) >= 1448:
            break
        x, vd = int(st.samus_x), int(st.vertical_direction)
        snail_r = False
        for i in range(16):
            b = 0x0F78 + i * 0x40
            if _read_u16(env, b, 0) == 0xDBBF and _read_u16(env, b + 0x14, 0) > 0:
                ex = _read_u16(env, b + 2, 0)
                ey = _read_u16(env, b + 6, 0)
                if 610 <= ey <= 690 and (x - 16 <= ex <= x + 52):
                    snail_r = True
                    break
        if snail_r and (vd == 1 or (vd == 0 and f % 4 < 2)):
            _step(session, "RIGHT", "B", "A", reason="aq_sn_j")
        else:
            _step(session, "RIGHT", "B", reason="aq_r42_r")

    for _ in range(70):
        x = int(session.state.samus_x)
        if 1446 <= x <= 1456:
            break
        _step(session, "LEFT" if x > 1452 else "RIGHT", reason="aq_al90")

    if (eq & ram.MORPH_BALL_MASK) and (eq & ram.BOMBS_MASK):
        skills._morph_down(session, max_frames=25)
        skills.ensure_weapon_selected(session, 0, max_frames=20)
        _step(session, "X", reason="aq_bomb90")
        for _ in range(180):
            if _deadline_exceeded(deadline) or int(session.state.samus_y) >= 696:
                break
            _step(session, reason="aq_wait90")
        # Roll 35 frames LEFT out from under (90,42) so Samus drops cleanly onto r45 (y=715) before standing up!
        for _ in range(45):
            if _deadline_exceeded(deadline) or int(session.state.samus_y) >= 712:
                break
            _step(session, "LEFT", reason="aq_clear90")
        hs._stand_up_clean(session, max_frames=25)
    else:
        skills.ensure_weapon_selected(session, 0, max_frames=20)
        for f in range(200):
            if _deadline_exceeded(deadline) or int(session.state.samus_y) >= 696:
                break
            if int(session.state.vertical_direction) == 0:
                _step(session, "A", reason="aq_j90")
            else:
                _step(session, "DOWN", "X", reason="aq_sd90") if f % 4 < 2 else _step(session, "DOWN", reason="aq_ad90")

    if int(session.state.samus_y) < 690 or int(session.state.health) <= 0:
        _restore(session, base_snap, f0)
        return False, 0, "aq_r45_breach_failed"

    # Step 3: Walk LEFT along r45 (snail-jumping ONLY once fully on r45 y>=706 & sand-skipping n4 for n3!)
    gx_hi = 410 if want_n3 else 912
    gx_lo = 370 if want_n3 else 876
    for f in range(1, 3400):
        if _deadline_exceeded(deadline) or int(session.state.health) <= 0:
            break
        st = session.state
        if int(st.room_id) != ROOM_AQUEDUCT or int(st.door_transition) != 0:
            ok_d, _ = skills._wait_door_transition(session, ROOM_AQUEDUCT, deadline=deadline)
            if ok_d and int(session.state.health) > 0:
                return True, int(getattr(session, "frame", f0)) - f0, f"aqueduct_insane_n{'3' if want_n3 else '4'}"
            break
        x, y, vd = int(st.samus_x), int(st.samus_y), int(st.vertical_direction)
        if x > gx_hi:
            if want_n3 and 780 <= x <= 1010:
                _step(session, "LEFT", "B", "R", "A", reason="aq_sk_a") if f % 8 < 6 else _step(session, "LEFT", "B", "R", reason="aq_sk_r")
                continue
            snail_n = False
            if y >= 706 and x <= 1410:
                for i in range(16):
                    b = 0x0F78 + i * 0x40
                    if _read_u16(env, b, 0) == 0xDBBF and _read_u16(env, b + 0x14, 0) > 0:
                        ex = _read_u16(env, b + 2, 0)
                        ey = _read_u16(env, b + 6, 0)
                        if ey >= 695 and (x - 48 <= ex <= x + 16):
                            snail_n = True
                            break
            if snail_n and (vd == 1 or (vd == 0 and f % 4 < 2)):
                _step(session, "LEFT", "B", "A", reason="aq_snl_j")
            else:
                _step(session, "LEFT", "B", reason="aq_l45")
        elif x < gx_lo:
            _step(session, "RIGHT", reason="aq_ctr")
        else:
            _step(session, reason="aq_sink")

    _restore(session, base_snap, f0)
    return False, 0, "aqueduct_insane_failed"


def _resolve_item_plm_slot(
    env: Any, target_px: tuple[int, int] | None, item_plm_slot: int | None
) -> int | None:
    if item_plm_slot is not None:
        return int(item_plm_slot)
    if target_px is None:
        return None
    cd = ram.read_room_clipdata(env)
    w = max(1, int(cd.width))
    tx, ty = int(target_px[0]), int(target_px[1])
    best_slot: int | None = None
    best_d = 32
    for slot in range(40):
        pid = _read_u16(env, 0x1C37 + slot * 2, 0)
        if pid == 0:
            continue
        loc = _read_u16(env, 0x1C87 + slot * 2, 0)
        ti = loc // 2
        px = (ti % w) * 16 + 8
        py = (ti // w) * 16 + 8
        d = abs(px - tx) + abs(py - ty)
        if d < best_d:
            best_d = d
            best_slot = slot
    return best_slot


def solve_bowling_alley_n3_n5(
    session: Any,
    target_px: tuple[int, int] | None,
    *,
    item_plm_slot: int | None = None,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Bowling Alley (0xC98E) ``n3 -> n5``: PB chimney -> robot push -> PB -> treadmill spark UP col 94 -> n5!"""
    _ = jobs
    env = getattr(session, "env", None)
    if not _can_rollout(env) or _deadline_exceeded(deadline):
        return False, 0, "no_rollout_or_deadline"
    st0 = _sync(session)
    eq = int(st0.equipped_items)
    if (
        int(st0.room_id) != ROOM_BOWLING_ALLEY
        or not (eq & ram.SPEED_BOOSTER_MASK)
        or not (eq & ram.MORPH_BALL_MASK)
        or int(st0.power_bombs) < 3
        or int(st0.samus_y) < 580
    ):
        return False, 0, "ba_n3_n5_precondition_miss"

    f0 = int(getattr(session, "frame", 0))
    base_snap = env.em.get_state()
    eff_slot = _resolve_item_plm_slot(env, target_px or (1336, 184), item_plm_slot)
    item_base = hs._capture_item_base(session, ROOM_BOWLING_ALLEY, eff_slot)

    # 1. Drop through r43 crumble + PB r44 at col 18..19 -> roll to col 37 -> PB chimney -> jump onto r40!
    for _ in range(35):
        if 294 <= int(session.state.samus_x) <= 304:
            break
        _step(session, "RIGHT" if int(session.state.samus_x) < 299 else "LEFT", reason="ba5_al18")
    skills._morph_down(session, max_frames=28)
    for _ in range(65):
        if int(session.state.samus_y) >= 696 or _deadline_exceeded(deadline):
            break
        _step(session, reason="ba5_cr43")
    skills.ensure_weapon_selected(session, 3, max_frames=24)
    _step(session, "X", reason="ba5_pb44")
    for _ in range(185):
        if int(session.state.samus_y) >= 710 or _deadline_exceeded(deadline):
            break
        x = int(session.state.samus_x)
        _step(session, "RIGHT" if x < 294 else ("LEFT" if x > 304 else ""), reason="ba5_d45")
    for _ in range(215):
        if int(session.state.samus_x) >= 604 or _deadline_exceeded(deadline):
            break
        _step(session, "RIGHT", "B", reason="ba5_r45")
    _step(session, "X", reason="ba5_pb37")
    for _ in range(110):
        if int(ram.read_room_clipdata(env).clip[39, 37]) == 0 or _deadline_exceeded(deadline):
            break
        _step(session, reason="ba5_pb37w")
    hs._stand_up_clean(session, max_frames=25)
    for _ in range(35):
        if int(session.state.samus_x) == 600:
            break
        _step(session, "LEFT" if int(session.state.samus_x) > 600 else "RIGHT", reason="ba5_al600")
    for t in range(80):
        if int(session.state.samus_y) <= 620 or _deadline_exceeded(deadline):
            break
        _step(session, "A", reason="ba5_j37") if t < 38 else _step(session, reason="ba5_j37r")
    for _ in range(50):
        if int(session.state.samus_x) >= 614 and int(session.state.vertical_direction) == 0:
            break
        _step(session, "RIGHT", "A", reason="ba5_d38a") if int(session.state.vertical_direction) == 1 else _step(session, "RIGHT", reason="ba5_d38")

    # 2. Morph through r40 cols 39..43 -> shoot Work Robots into Pits 1 & 2 -> PB cols 60..64!
    skills._morph_down(session, max_frames=25)
    for _ in range(120):
        if int(session.state.samus_x) >= 695 or _deadline_exceeded(deadline):
            break
        _step(session, "RIGHT", "B", reason="ba5_r40in")
    hs._stand_up_clean(session, max_frames=25)
    skills.ensure_weapon_selected(session, 0, max_frames=20)
    for f in range(950):
        if _deadline_exceeded(deadline) or int(session.state.health) <= 0:
            break
        if int(session.state.samus_x) >= 942 and int(session.state.vertical_direction) == 0:
            break
        _step(session, "RIGHT", "X", reason="ba5_rob") if f % 4 < 2 else _step(session, "RIGHT", reason="ba5_robw")
    if int(session.state.samus_x) < 920:
        _restore(session, base_snap, f0)
        return False, 0, "ba_n3_n5_robots_failed"

    skills._morph_down(session, max_frames=25)
    skills.ensure_weapon_selected(session, 3, max_frames=24)
    _step(session, "X", reason="ba5_pb60")
    _step_for(session, 105, reason="ba5_pb60w")
    hs._stand_up_clean(session, max_frames=25)

    # 3. Treadmill SpeedBooster RIGHT -> store spark -> align col 94 (x>=1508) -> UP spark -> collect n5!
    stored = False
    for _ in range(240):
        if _deadline_exceeded(deadline) or int(session.state.health) <= 0:
            break
        st = _step(session, "RIGHT", "B", reason="ba5_tread")
        if read_spark_wram(env)["speed_echoes"] >= ECHOES_FULL and int(st.samus_x) >= 1450:
            _step_for(
                session, 6, "DOWN",
                stop=lambda: read_spark_wram(env)["spark_timer"] > 0,
                reason="ba5_st",
            )
            stored = read_spark_wram(env)["spark_timer"] > 0
            break
    if not stored:
        _restore(session, base_snap, f0)
        return False, 0, "ba_n3_n5_spark_store_failed"

    _step(session, "UP", reason="ba5_u")
    _step_for(session, 4, reason="ba5_u2")
    for _ in range(70):
        if int(session.state.samus_x) >= 1508:
            break
        _step(session, "RIGHT", reason="ba5_al94")
    _step_for(session, 8, reason="ba5_br94")
    ok_sp, _, _ = hs.store_and_fire_shinespark(
        session, "UP", stop_pred=lambda s: int(s.samus_y) <= 135, travel_budget=95, deadline=deadline,
    )
    if not ok_sp or int(session.state.samus_y) > 195:
        _restore(session, base_snap, f0)
        return False, 0, "ba_n3_n5_up_spark_failed"

    for _ in range(100):
        st = session.state
        if int(st.samus_y) >= 140 and int(st.vertical_direction) == 0:
            break
        _step(session, "LEFT", reason="ba5_top_l")

    eff_target = target_px if target_px is not None else (1336, 184)
    reactive_nav.run_reactive_nav(
        session, eff_target, goal_kind="item", item_plm_slot=item_plm_slot,
        max_frames=540, stall_frames=160, restore_on_fail=False, capture_best_snapshot=False, deadline=deadline,
    )
    if item_base is not None and hs._item_collected(session, item_base):
        return True, int(getattr(session, "frame", f0)) - f0, "bowling_alley_n3_n5_col94_spark"
    if item_base is None and math.hypot(int(session.state.samus_x) - eff_target[0], int(session.state.samus_y) - eff_target[1]) <= 24.0:
        return True, int(getattr(session, "frame", f0)) - f0, "bowling_alley_n3_n5_col94_spark"
    _restore(session, base_snap, f0)
    return False, 0, "ba_n3_n5_collect_failed"


def solve_west_ocean_insane(
    session: Any,
    target_px: tuple[int, int] | None,
    *,
    from_node: int | None = None,
    to_node: int | None = None,
    goal_kind: str = "door",
    lock_color: str | None = None,
    item_plm_slot: int | None = None,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """West Ocean (0x93FE) Insane+ Super-block breach + 9.5-tile short-charge ocean crossing.

    Unlocks ``n2/n3/n6 -> n4, n5, n11`` and ``n4 -> n11``:
    1. From upper section (``y < 760``): navigates to ``(120, 586)``, shoots Super Missile DOWN
       breaking ``(7, 38)``, morphs + drops 1 Power Bomb clearing the morph maze, and drops onto
       the Lower West Ocean dry left shore ``(174, 1195)``.
    2. For ``n11`` ``(40, 1464)``: short-charges & sparks to ``x=720`` (``cols 42..49`` deep
       pit), sinks to ``r92``, morphs + SpringBall-bombs through ``(36..37, 91)``, rolls LEFT,
       and SpringBall-hops onto pedestal ``n11``. (From ``n4``: drops straight into water & swims
       LEFT to ``(615, 1480)`` -> bombs ``(36..37, 91)`` -> collects ``n11``!)
    3. For ``n5`` ``(2040, 1160)`` & ``n4`` ``(1528, 904)``: Pause Reserve refill (if needed)
       -> 9.5-tile ultra short charge RIGHT on left shore -> horizontal ``RIGHT`` shinespark
       across the water pit -> controlled dry stepping-stone hops -> exits ``n5`` or climbs
       ``cols 90..94`` to ``n4``. ZERO RAM writes.
    """
    _ = from_node
    env = getattr(session, "env", None)
    if not _can_rollout(env) or _deadline_exceeded(deadline):
        return False, 0, "no_rollout_or_deadline"
    st0 = _sync(session)
    eq = int(st0.equipped_items)
    if int(st0.room_id) != ROOM_WEST_OCEAN:
        return False, 0, "wo_wrong_room"

    want_n11 = (to_node == 11) or (goal_kind == "item" and target_px is not None and int(target_px[1]) >= 1350)
    want_n5 = (to_node == 5) or (goal_kind == "door" and target_px is not None and int(target_px[0]) >= 1950 and int(target_px[1]) >= 1050)
    want_n4 = (to_node == 4) or (goal_kind == "door" and target_px is not None and 1450 <= int(target_px[0]) <= 1600 and 820 <= int(target_px[1]) <= 980)
    if not (want_n11 or want_n5 or want_n4):
        return False, 0, "wo_unhandled_target"

    f0 = int(getattr(session, "frame", 0))
    base_snap = env.em.get_state()
    eff_slot = _resolve_item_plm_slot(env, target_px or (40, 1464), item_plm_slot) if goal_kind == "item" else None
    item_base = hs._capture_item_base(session, ROOM_WEST_OCEAN, eff_slot) if goal_kind == "item" else None

    # Branch 0: Starting from lower-right n4 (x >= 1350, y >= 820) -> n11 (40, 1464)!
    if want_n11 and int(session.state.samus_x) >= 1300 and int(session.state.samus_y) >= 820:
        if int(session.state.health) < 95 and _read_u16(env, _ADDR_RESERVE_ENERGY, 0) > 0:
            refill_from_reserve_via_pause(session, min_hp=95, deadline=deadline)
        if not (eq & ram.MORPH_BALL_MASK) or not (eq & ram.BOMBS_MASK):
            _restore(session, base_snap, f0)
            return False, 0, "wo_n4_n11_need_morph_bombs"
        for f_n4 in range(1800):
            if _deadline_exceeded(deadline) or int(session.state.health) <= 0:
                break
            st = session.state
            x, y, vd = int(st.samus_x), int(st.samus_y), int(st.vertical_direction)
            if x <= 618 and y >= 1450:
                break
            if y < 1450 and x > 755:
                if vd == 0 and f_n4 % 18 == 0:
                    _step(session, "LEFT", "B", "A", reason="wo_n4_j_pit")
                elif vd == 1:
                    _step(session, "LEFT", "B", "A", reason="wo_n4_r_pit")
                else:
                    _step(session, "LEFT", "B", reason="wo_n4_to_pit")
            elif y < 1450 and x < 685:
                _step(session, "RIGHT", reason="wo_n4_pit_align")
            elif y < 1450:
                _step(session, reason="wo_n4_sink")
            else:
                _step(session, "LEFT", reason="wo_n4_walk36")
        if int(session.state.samus_x) <= 635 and int(session.state.samus_y) >= 1445:
            skills._morph_down(session, max_frames=25)
            skills.ensure_weapon_selected(session, 0, max_frames=20)
            stood_cave = False
            for f in range(1, 1600):
                if _deadline_exceeded(deadline) or int(session.state.health) <= 0:
                    break
                st = session.state
                if item_base is not None and hs._item_collected(session, item_base):
                    return True, int(getattr(session, "frame", f0)) - f0, "wo_n4_n11_ok"
                if _read_u16(env, ram.ADDR_GAME_STATE, 8) != ram.GS_ORDINARY:
                    _step(session, "A", reason="wo_fanfare") if f % 4 == 0 else _step(session, reason="wo_fanfare")
                    continue
                x, vd = int(st.samus_x), int(st.vertical_direction)
                if x >= 580:
                    if f % 18 == 0:
                        _step(session, "LEFT", "A", "X", reason="wo_bmb_j")
                    elif vd == 1:
                        _step(session, "LEFT", "A", reason="wo_bmb_r")
                    elif f % 18 == 9:
                        _step(session, "LEFT", "X", reason="wo_bmb_l")
                    else:
                        _step(session, "LEFT", reason="wo_bmb_m")
                elif x <= 140:
                    if not stood_cave:
                        hs._stand_up_clean(session, max_frames=20)
                        stood_cave = True
                    pdir = "LEFT" if x > 44 else ("RIGHT" if x < 36 else "")
                    if (vd == 0 and f % 14 < 3) or vd == 1:
                        _step(session, *(b for b in (pdir, "A", "X") if b), reason="wo_ped_j")
                    else:
                        _step(session, *(b for b in (pdir, "X") if b), reason="wo_ped_r")
                else:
                    _step(session, "LEFT", "B", reason="wo_roll_n11")
        _restore(session, base_snap, f0)
        return False, 0, "wo_n4_n11_failed"

    # Stage 1: From upper West Ocean (n2/n3/n6, y < 760), breach Super block (7, 38) -> PB morph maze -> lower shore!
    if int(session.state.samus_y) < 760:
        if int(st0.super_missiles) < 1 or not (eq & ram.MORPH_BALL_MASK) or int(st0.power_bombs) < 1:
            _restore(session, base_snap, f0)
            return False, 0, "wo_upper_need_super_pb"
        nav_dl = min(deadline, time.monotonic() + 6.0) if deadline is not None else (time.monotonic() + 6.0)
        reactive_nav.run_reactive_nav(
            session, (120, 586), goal_kind="region", goal_radius_px=16.0,
            max_frames=960, stall_frames=240, restore_on_fail=False, capture_best_snapshot=False, deadline=nav_dl,
        )
        for _ in range(70):
            x, vd = int(session.state.samus_x), int(session.state.vertical_direction)
            if 118 <= x <= 122 and vd == 0:
                break
            _step(session, "LEFT" if x > 120 else "RIGHT", reason="wo_al7")
        skills.ensure_weapon_selected(session, 2, max_frames=24)
        broken = False
        for _ in range(4):
            if _deadline_exceeded(deadline):
                break
            for _ in range(16):
                x = int(session.state.samus_x)
                if 118 <= x <= 122:
                    break
                _step(session, "LEFT" if x > 120 else "RIGHT", reason="wo_re7")
            _step_for(session, 6, reason="wo_st7")
            _step_for(session, 6, "A", reason="wo_j7")
            for f_s in range(22):
                if int(ram.read_room_clipdata(env).clip[38, 7]) == 0:
                    broken = True
                    break
                _step(session, "DOWN", "X", reason="wo_sup_dn") if f_s in (3, 10) else _step(session, "DOWN", reason="wo_aim_dn")
            if broken:
                break
        if not broken:
            _restore(session, base_snap, f0)
            return False, 0, "wo_super_block_failed"

        skills._morph_down(session, max_frames=25)
        for _ in range(55):
            if int(session.state.samus_y) >= 650:
                break
            x = int(session.state.samus_x)
            _step(session, "LEFT" if x > 121 else ("RIGHT" if x < 119 else ""), reason="wo_drop7")
        skills.ensure_weapon_selected(session, 3, max_frames=24)
        _step(session, "X", reason="wo_pb_maze")
        _step_for(session, 95, reason="wo_pb_wait")
        maze_dl = min(deadline, time.monotonic() + 5.5) if deadline is not None else (time.monotonic() + 5.5)
        reactive_nav.run_reactive_nav(
            session, (152, 920), goal_kind="region", goal_radius_px=48.0,
            max_frames=900, stall_frames=240, restore_on_fail=False, capture_best_snapshot=False, deadline=maze_dl,
        )
        hs._stand_up_clean(session, max_frames=24)
        for _ in range(130):
            if int(session.state.samus_y) >= 1120 and int(session.state.vertical_direction) == 0:
                break
            _step(session, "RIGHT", reason="wo_drop_shore")
        # Walk back left all the way to the flat n1 doorsill (x <= 48, cols 2..3) for a guaranteed 9.5t short-charge runway!
        for _ in range(140):
            if int(session.state.samus_x) <= 46 and int(session.state.vertical_direction) == 0:
                break
            _step(session, "LEFT", "B", reason="wo_shore_left")
        _step_for(session, 16, reason="wo_shore_brake")
        _step(session, "RIGHT", reason="wo_shore_face_r")
        _step_for(session, 8, reason="wo_shore_plant")

    if int(session.state.samus_y) < 1050 or not (eq & ram.SPEED_BOOSTER_MASK):
        _restore(session, base_snap, f0)
        return False, 0, "wo_lower_shore_failed"

    # Top off HP via Pause Manual Reserve right on the dry lower shore (after upper traversal damage!).
    if int(session.state.health) < 95 and _read_u16(env, _ADDR_RESERVE_ENERGY, 0) > 0:
        refill_from_reserve_via_pause(session, min_hp=95, deadline=deadline)

    # Stage 2: 9.5-tile ultra short charge RIGHT on left shore!
    ok_sc, _, det_sc = build_ultra_short_charge(
        session, "RIGHT", max_runway_px=224, store_on_charge=True, deadline=deadline, jobs=_clamp_jobs(jobs),
    )
    if not ok_sc:
        _restore(session, base_snap, f0)
        return False, 0, f"wo_short_charge_failed:{det_sc}"

    # Branch 2a: Lower shore -> n11 (40, 1464): walk to x=280 so RIGHT spark hits col 49 (x=779) on ALL HPs!
    if want_n11:
        _step(session, "UP", reason="wo11_u")
        _step_for(session, 4, reason="wo11_u2")
        for _ in range(45):
            if int(session.state.samus_x) >= 280:
                break
            _step(session, "RIGHT", reason="wo11_al280")
        _step_for(session, 10, reason="wo11_br280")
        hs.store_and_fire_shinespark(
            session, "RIGHT", stop_pred=lambda s: int(s.samus_x) >= 750, travel_budget=95, deadline=deadline,
        )
        for _ in range(600):
            if _deadline_exceeded(deadline) or int(session.state.health) <= 0:
                break
            st = session.state
            if int(st.samus_y) >= 1455 and int(st.vertical_direction) == 0:
                break
            if int(st.samus_x) > 750:
                _step(session, "LEFT", reason="wo_pit_l")
            elif int(st.samus_x) < 690:
                _step(session, "RIGHT", reason="wo_pit_r")
            else:
                _step(session, reason="wo_pit_sink")
        for _ in range(240):
            if int(session.state.samus_x) <= 616 or _deadline_exceeded(deadline):
                break
            _step(session, "LEFT", reason="wo_walk36")
        skills._morph_down(session, max_frames=25)
        skills.ensure_weapon_selected(session, 0, max_frames=20)
        stood_cave = False
        for f in range(1, 1600):
            if _deadline_exceeded(deadline) or int(session.state.health) <= 0:
                break
            st = session.state
            if item_base is not None and hs._item_collected(session, item_base):
                return True, int(getattr(session, "frame", f0)) - f0, f"wo_n11_spark_bomb:{det_sc}"
            if _read_u16(env, ram.ADDR_GAME_STATE, 8) != ram.GS_ORDINARY:
                _step(session, "A", reason="wo_fanfare") if f % 4 == 0 else _step(session, reason="wo_fanfare")
                continue
            x, vd = int(st.samus_x), int(st.vertical_direction)
            if x >= 580:
                if f % 18 == 0:
                    _step(session, "LEFT", "A", "X", reason="wo_bmb_j")
                elif vd == 1:
                    _step(session, "LEFT", "A", reason="wo_bmb_r")
                elif f % 18 == 9:
                    _step(session, "LEFT", "X", reason="wo_bmb_l")
                else:
                    _step(session, "LEFT", reason="wo_bmb_m")
            elif x <= 140:
                if not stood_cave:
                    hs._stand_up_clean(session, max_frames=20)
                    stood_cave = True
                pdir = "LEFT" if x > 44 else ("RIGHT" if x < 36 else "")
                if (vd == 0 and f % 14 < 3) or vd == 1:
                    _step(session, *(b for b in (pdir, "A", "X") if b), reason="wo_ped_j")
                else:
                    _step(session, *(b for b in (pdir, "X") if b), reason="wo_ped_r")
            else:
                _step(session, "LEFT", "B", reason="wo_roll_n11")
        _restore(session, base_snap, f0)
        return False, 0, "wo_n11_collect_failed"

    # Branch 2b: Lower shore -> n4 (1528, 904): spark RIGHT -> hop onto col 94 wall -> 3x single-wall-jump + mid-air door shot!
    if want_n4:
        hs.store_and_fire_shinespark(session, "RIGHT", travel_budget=180, deadline=deadline)
        for _ in range(35):
            if int(session.state.vertical_direction) == 0:
                break
            _step(session, "LEFT" if int(session.state.samus_x) > 1650 else "RIGHT", reason="wo4_land")
        # If 199-HP spark carried Samus all the way to far-right shore (x > 1650), hop back LEFT onto dry col 95 (1520..1580)!
        if int(session.state.samus_x) > 1650:
            jf_b = 0
            for _ in range(240):
                if _deadline_exceeded(deadline) or int(session.state.health) <= 0:
                    break
                st_b = session.state
                xb, yb, vdb = int(st_b.samus_x), int(st_b.samus_y), int(st_b.vertical_direction)
                if 1500 <= xb <= 1590 and yb <= 1205 and vdb == 0:
                    break
                if vdb == 0:
                    jf_b = 0
                    if 1875 <= xb <= 1925 or 1695 <= xb <= 1765:
                        _step(session, "LEFT", "B", "A", reason="wo4_bl_j")
                        jf_b = 1
                    else:
                        _step(session, "LEFT", "B", reason="wo4_bl_r")
                elif vdb == 1 and jf_b > 0 and jf_b < 26:
                    jf_b += 1
                    _step(session, "LEFT", "B", "A", reason="wo4_bl_rise")
                else:
                    _step(session, "LEFT", "B", reason="wo4_bl_f")
            # Stand on col 95 edge (x ~ 1515, vd == 0), spin-jump LEFT out from under r68 ceiling, then curve RIGHT into col 94 wall!
            for _ in range(30):
                if int(session.state.samus_x) <= 1518 and int(session.state.vertical_direction) == 0:
                    break
                _step(session, "LEFT", reason="wo4_bl_edge")
            _step(session, "LEFT", "B", "A", reason="wo4_bl_spin0")
            for _ in range(14):
                _step(session, "LEFT", "B", "A", reason="wo4_bl_out")
            for _ in range(12):
                _step(session, "RIGHT", "B", "A", reason="wo4_bl_in")
        is_blue = not lock_color or lock_color.strip().lower() in ("blue", "open", "beam", "")
        cd_wo = ram.read_room_clipdata(env)
        jf = 0
        wj = 0
        since_kick = 0
        for f in range(1, 520):
            if _deadline_exceeded(deadline) or int(session.state.health) <= 0:
                break
            st = session.state
            if int(st.room_id) != ROOM_WEST_OCEAN or int(st.door_transition) != 0:
                ok_d, _ = skills._wait_door_transition(session, ROOM_WEST_OCEAN, deadline=deadline)
                if ok_d:
                    return True, int(getattr(session, "frame", f0)) - f0, f"wo_n4_spark_wj:{det_sc},wj={wj}"
                break
            x, y, vd, pose = int(st.samus_x), int(st.samus_y), int(st.vertical_direction), int(st.pose)
            if y <= 914 and x >= 1465:
                if is_blue:
                    if f % 4 < 2:
                        _step(session, "RIGHT", "A", "X", reason="wo4_sh") if vd == 1 else _step(session, "RIGHT", "X", reason="wo4_door")
                    else:
                        _step(session, "RIGHT", "A", reason="wo4_r") if vd == 1 else _step(session, "RIGHT", reason="wo4_in")
                    continue
                if vd == 0 and hs._finish_to_goal(
                    session, target_px or (1528, 904), start_room_id=ROOM_WEST_OCEAN,
                    goal_kind=goal_kind, lock_color=lock_color, max_frames=240, deadline=deadline,
                ):
                    return True, int(getattr(session, "frame", f0)) - f0, f"wo_n4_locked:{det_sc},wj={wj}"
            since_kick += 1
            wall_r = int(cd_wo.clip[max(0, min(cd_wo.height - 1, y // 16)), min(cd_wo.width - 1, (x + 10) // 16)]) == 8
            if x >= 1470 and 920 <= y <= 1160 and vd != 0 and pose in (0x19, 0x1A, 0x83, 0x84) and wall_r and (wj == 0 or since_kick >= 14):
                if hc._do_wall_kick(session, "LEFT", reason="wo4_wj"):
                    wj += 1
                    since_kick = 0
                    continue
            if wj > 0:
                if y < 920:
                    _step(session, "RIGHT", "B", "A", reason="wo4_top_r") if vd == 1 else _step(session, "RIGHT", "B", reason="wo4_top_land")
                elif since_kick <= 5:
                    _step(session, "LEFT", "A", reason="wo4_away")
                else:
                    _step(session, "RIGHT", "B", "A", reason="wo4_ret") if vd == 1 else _step(session, "RIGHT", "B", reason="wo4_fall")
                continue
            if vd == 0:
                jf = 0
                if 830 <= x <= 868 or 1090 <= x <= 1128 or 1310 <= x <= 1355:
                    _step(session, "RIGHT", "B", "A", reason="wo4_j")
                    jf = 1
                elif x >= 1480:
                    _step(session, "LEFT", reason="wo4_bk")
                else:
                    _step(session, "RIGHT", "B", reason="wo4_run")
            elif vd == 1 and jf > 0:
                jf += 1
                cap = 10 if (x < 1020 or 1050 <= x < 1260) else 28
                _step(session, "RIGHT", "B", "A", reason="wo4_rise") if jf <= cap else _step(session, "RIGHT", "B", reason="wo4_rel")
            else:
                _step(session, "RIGHT", "B", reason="wo4_air")
        _restore(session, base_snap, f0)
        return False, 0, f"wo_n4_failed:wj={wj}"

    # Branch 2c: Lower shore -> n5 (2040, 1160) via RIGHT shinespark + controlled dry stepping-stone hops!
    hs.store_and_fire_shinespark(
        session, "RIGHT",
        stop_pred=lambda s: int(s.samus_x) >= 1960,
        travel_budget=165,
        deadline=deadline,
    )
    for _ in range(35):
        if int(session.state.vertical_direction) == 0:
            break
        _step(session, "RIGHT", reason="wo_land_sp")

    jump_f = 0
    for f in range(1, 560):
        if _deadline_exceeded(deadline) or int(session.state.health) <= 0:
            break
        st = session.state
        if int(st.room_id) != ROOM_WEST_OCEAN or int(st.door_transition) != 0:
            ok_d, _ = skills._wait_door_transition(session, ROOM_WEST_OCEAN, deadline=deadline)
            if ok_d:
                return True, int(getattr(session, "frame", f0)) - f0, f"wo_n5_spark_cross:{det_sc}"
            break
        x, y, vd = int(st.samus_x), int(st.samus_y), int(st.vertical_direction)
        if x >= 1965 and y <= 1190:
            is_blue = not lock_color or lock_color.strip().lower() in ("blue", "open", "beam", "")
            if is_blue:
                _step(session, "RIGHT", "X", reason="wo_n5_door") if f % 6 < 2 else _step(session, "RIGHT", reason="wo_n5_in")
                continue
            if hs._finish_to_goal(
                session, target_px or (2040, 1160), start_room_id=ROOM_WEST_OCEAN,
                goal_kind=goal_kind, lock_color=lock_color, max_frames=240, deadline=deadline,
            ):
                return True, int(getattr(session, "frame", f0)) - f0, f"wo_n5_locked:{det_sc}"
            break
        if vd == 0:
            jump_f = 0
            if 1090 <= x <= 1128 or 1310 <= x <= 1355 or 1580 <= x <= 1618 or 1785 <= x <= 1820:
                _step(session, "RIGHT", "B", "A", reason="wo_isl_j")
                jump_f = 1
            else:
                _step(session, "RIGHT", "B", reason="wo_isl_run")
        elif vd == 1 and jump_f > 0:
            jump_f += 1
            cap = 10 if x < 1260 else 28
            if jump_f <= cap:
                _step(session, "RIGHT", "B", "A", reason="wo_isl_rise")
            else:
                _step(session, "RIGHT", "B", reason="wo_isl_rel")
        else:
            _step(session, "RIGHT", "B", reason="wo_isl_fall")

    _restore(session, base_snap, f0)
    return False, 0, "wo_insane_failed"


# ---------------------------------------------------------------------------
# Phase 3 Insane+ Room Solvers (Crocomire Speedway, Mama Turtle, Plasma Spark, Main Street)
# ---------------------------------------------------------------------------

_SPIN_ALL_POSES: frozenset[int] = frozenset({0x19, 0x1A, 0x1B, 0x1C, 0x83, 0x84})
_NON_STAND_POSES: frozenset[int] = frozenset(
    {0x1D, 0x1E, 0x27, 0x28, 0x3E, 0x3F, 0x41, 0x79, 0x7A, 0x7B, 0x7C, 0x7D, 0x7E, 0x7F, 0x80}
)


def _read_enemy_slot(env: Any, idx: int) -> tuple[int, int, int, int] | None:
    """Read ``(x, y, hp, frozen_timer)`` for enemy slot ``idx`` (read-only WRAM)."""
    w = env.get_ram()
    b = 0x0F78 + int(idx) * 0x40
    if b + 0x28 > len(w):
        return None
    eid = int(w[b]) | (int(w[b + 1]) << 8)
    if eid == 0:
        return None
    ex = int(w[b + 2]) | (int(w[b + 3]) << 8)
    ey = int(w[b + 6]) | (int(w[b + 7]) << 8)
    hp = int(w[b + 0x14]) | (int(w[b + 0x15]) << 8)
    frz = int(w[b + 0x26]) | (int(w[b + 0x27]) << 8)
    return ex, ey, hp, frz


def _unmorph_to_stand(session: Any, *, max_frames: int = 50, deadline: float | None = None) -> None:
    """Reliably exit Morph/Spring Ball and crouch poses back to full standing."""
    for f in range(max_frames):
        if _deadline_exceeded(deadline):
            break
        st = session.state
        if not _is_morphed(st) and int(st.pose) not in _NON_STAND_POSES:
            break
        _step(session, *(["UP"] if f % 4 < 2 else []), reason="is_unmorph_stand")


def _morph_clean(session: Any, *, max_frames: int = 36, deadline: float | None = None) -> bool:
    """Enter Morph/Spring Ball cleanly (handles both standard Morph and Spring Ball)."""
    for f in range(max_frames):
        if _deadline_exceeded(deadline):
            break
        if _is_morphed(session.state):
            break
        _step(session, *(["DOWN"] if f % 4 < 2 else []), reason="is_morph_clean")
    for _ in range(8):
        if _deadline_exceeded(deadline):
            break
        _step(session, reason="is_morph_settle")
    return _is_morphed(session.state)


def _hbj_midair_to(
    session: Any,
    room_id: int,
    direction: str,
    stop_pred: Callable[[], bool],
    *,
    max_frames: int = 360,
    steer_below_y: int = 9999,
    deadline: float | None = None,
) -> tuple[bool, str]:
    """Closed-loop horizontal bomb-bounce transfer from mid-air IBJ apex onto a ledge."""
    env = session.env
    prev_vdir = int(session.state.vertical_direction)
    last_lay = -100
    for f in range(max_frames):
        if _deadline_exceeded(deadline):
            return False, "deadline"
        st = session.state
        if int(st.health) <= 0 or int(st.room_id) != int(room_id):
            return False, "died_or_left"
        if stop_pred():
            return True, f"hbj_ok@{f}"
        w = env.get_ram()
        slots = hc.bomb_slots_from_ram(w)
        armed = [b.fuse for b in slots if b.armed]
        min_fuse = min(armed) if armed else 999
        vy = int(w[0x0B2E]) | (int(w[0x0B2F]) << 8)
        lay = (
            (not armed and f - last_lay >= 4)
            or (min_fuse == 8 and f - last_lay >= 6)
            or (int(st.vertical_direction) == 1 and vy == 0 and f - last_lay >= 8)
            or (prev_vdir == 1 and int(st.vertical_direction) == 2 and f - last_lay >= 8)
        )
        btns: list[str] = [direction] if (min_fuse > 10 or int(st.samus_y) <= steer_below_y) else []
        if lay:
            btns.append("X")
            last_lay = f
        _step(session, *btns, reason="is_hbj_midair")
        prev_vdir = int(st.vertical_direction)
    return False, f"hbj_timeout({session.state.samus_x},{session.state.samus_y})"


def solve_crocomire_speedway_insane(
    session: Any,
    target_px: tuple[int, int] | None = None,
    *,
    from_node: int | None = None,
    to_node: int | None = None,
    goal_kind: str = "door",
    lock_color: str | None = None,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Crocomire Speedway (``0xA923``) suitless heated right-shaft & blue-speed solver.

    Solves Clean Insane+ routes:
    - ``n2 -> n3/n4/n5`` (and ``n2 -> n1`` with Varia or >=240 total HP): full right
      Speed Booster dash with mid-boost Pause Manual Reserve (holding ``RIGHT+B``
      through Pause preserves ``speed_echoes == 4`` with zero heat loss!), optional
      ``18f LEFT`` brake before ``r40`` crumble blocks, and left-side ``r31`` climb.
    - ``n1 -> n3/n4``: deterministic right-shaft descent shooting ``r31`` Cacatac,
      opening downward door ``n3`` via jump+``DOWN+X`` or short-hopping onto ``n4``.
    - ``n4 -> n1``: right-shaft climb with Pause Manual Reserve, ``r35`` overhang
      alignment (``3278..3283``), ``r31`` Cacatac freeze, and ``r12 -> r10 -> n1``.
    """
    del goal_kind, lock_color, jobs
    env = getattr(session, "env", None)
    if not _can_rollout(env) or _deadline_exceeded(deadline):
        return False, 0, "no_rollout_or_deadline"

    st0 = _sync(session)
    if int(st0.room_id) != ROOM_CROCOMIRE_SPEEDWAY:
        return False, 0, "wrong_room"

    # Resolve target node from to_node or target_px.
    dst = to_node
    if dst is None and target_px is not None:
        tx, ty = int(target_px[0]), int(target_px[1])
        if ty <= 220 and tx <= 3160:
            dst = 1
        elif ty >= 700:
            dst = 3
        elif ty >= 580 and tx >= 3250:
            dst = 4
        elif 320 <= ty <= 440 and tx >= 3250:
            dst = 5
    if dst not in (1, 3, 4, 5):
        return False, 0, "croc_unsupported_target"

    from_left = (from_node == 2) or int(st0.samus_x) < 1000
    has_speed = bool(int(st0.equipped_items) & ram.SPEED_BOOSTER_MASK)
    if from_left and not has_speed:
        return False, 0, "croc_need_speed"

    f0 = int(getattr(session, "frame", 0))
    base_snap = env.em.get_state()

    def _left_croc_alive() -> bool:
        st = session.state
        return int(st.health) > 0 and (int(st.room_id) != ROOM_CROCOMIRE_SPEEDWAY or int(st.door_transition) != 0)

    # Phase 1 (when entering from n2): full Speed Booster dash RIGHT with mid-boost Pause Reserve!
    if from_left:
        stop_x = 3140 if dst in (1, 5) else 3242
        reserve_hp_thresh = 16 if dst == 5 else 18
        paused_once = False
        for _ in range(440):
            if _deadline_exceeded(deadline):
                _restore(session, base_snap, f0)
                return False, 0, "deadline_exceeded"
            st = session.state
            if int(st.samus_x) >= stop_x:
                break
            res = _read_u16(env, _ADDR_RESERVE_ENERGY, 0)
            if (not paused_once) and int(st.health) <= reserve_hp_thresh and res > 0:
                refill_from_reserve_via_pause(session, min_hp=95, hold_buttons=("RIGHT", "B"), deadline=deadline)
                paused_once = True
                continue
            if int(st.health) <= 0 and res <= 0:
                _restore(session, base_snap, f0)
                return False, 0, "croc_died_dash"
            _step(session, "RIGHT", "B", reason="croc_n2_dash")
        if dst in (1, 5):
            # Brake 18f LEFT before r40 crumble/speed blocks (cols 199..200) so r40 stays intact!
            for _ in range(18):
                _step(session, "LEFT", reason="croc_n2_brake")

    # Phase 2A: Descending right shaft (to n3 downward door or n4 right door).
    if dst in (3, 4):
        jf = 0
        for f in range(1, 820):
            if _deadline_exceeded(deadline):
                break
            if _left_croc_alive():
                ok_d, _ = skills._wait_door_transition(session, ROOM_CROCOMIRE_SPEEDWAY)
                if ok_d and int(session.state.health) > 0:
                    return True, int(getattr(session, "frame", f0)) - f0, f"croc_n{from_node or 0}_n{dst}"
                break
            st = session.state
            res = _read_u16(env, _ADDR_RESERVE_ENERGY, 0)
            if int(st.health) <= 0 and res <= 0:
                break
            if int(st.health) <= 0:
                _step(session, reason="croc_autores")
                continue
            x, y, vd = int(st.samus_x), int(st.samus_y), int(st.vertical_direction)
            if dst == 4 and 615 <= y <= 715:
                if x >= 3255 and y <= 654:
                    _step(session, *(["RIGHT", "X"] if f % 4 < 2 else ["RIGHT"]), reason="croc_n4_open")
                elif vd == 0 and y >= 655:
                    _step(session, "RIGHT", "B", "A", reason="croc_n4_hop")
                    jf = 1
                elif vd == 1 and jf < 10:
                    jf += 1
                    _step(session, "RIGHT", "B", "A", reason="croc_n4_rise")
                else:
                    _step(session, "RIGHT", "B", reason="croc_n4_run")
                continue
            if dst == 3 and y >= 675:
                if x < 3186:
                    _step(session, "RIGHT", "B", reason="croc_n3_r")
                elif x > 3214:
                    _step(session, "LEFT", "B", reason="croc_n3_l")
                elif vd == 0:
                    _step(session, "A", reason="croc_n3_jmp")
                else:
                    _step(session, *(["DOWN", "X"] if f % 4 == 0 else ["DOWN"]), reason="croc_n3_shot")
                continue
            if 460 <= y <= 490 and x < 3270:
                _step(session, *(["RIGHT", "B", "X"] if f % 6 < 2 else ["RIGHT", "B"]), reason="croc_r31_clear")
                continue
            gx = (
                3234 if y < 200 else (
                    3175 if y < 285 else (
                        3245 if y < 355 else (
                            3198 if y < 405 else (
                                3278 if y < 535 else (
                                    3198 if y < 570 else (3250 if dst == 3 else 3285)
                                )
                            )
                        )
                    )
                )
            )
            if x < gx - 6:
                _step(session, "RIGHT", "B", reason="croc_drop_r")
            elif x > gx + 6:
                _step(session, "LEFT", "B", reason="croc_drop_l")
            else:
                _step(session, reason="croc_drop_mid")
        _restore(session, base_snap, f0)
        return False, 0, f"croc_descend_failed_n{dst}"

    # Phase 2B: Climbing right shaft (to n5 y=395 or n1 y=136).
    # For n2->n5 use left-side r31 climb (3115..3122, avoids right Cacatac); for n4->n1 use right-side (3278..3283).
    use_left_r31 = from_left and dst == 5
    for f in range(1, 960):
        if _deadline_exceeded(deadline):
            break
        if _left_croc_alive():
            ok_d, _ = skills._wait_door_transition(session, ROOM_CROCOMIRE_SPEEDWAY)
            if ok_d and int(session.state.health) > 0:
                return True, int(getattr(session, "frame", f0)) - f0, f"croc_n{from_node or 0}_n{dst}"
            break
        st = session.state
        res = _read_u16(env, _ADDR_RESERVE_ENERGY, 0)
        if 10 <= int(st.health) <= 18 and res > 0:
            refill_from_reserve_via_pause(session, min_hp=95, deadline=deadline)
            continue
        if int(st.health) <= 0 and res <= 0:
            break
        if int(st.health) <= 0:
            _step(session, reason="croc_climb_autores")
            continue

        x, y, vd = int(st.samus_x), int(st.samus_y), int(st.vertical_direction)
        if dst == 5 and y <= 405:
            if x >= 3210 and y >= 375:
                _step(session, *(["RIGHT", "B", "X"] if f % 4 < 2 else ["RIGHT", "B"]), reason="croc_n5_open")
            elif vd == 0 and 3155 <= x <= 3188:
                _step(session, "RIGHT", "B", "A", reason="croc_n5_hop")
            elif vd == 1 and y > 372:
                _step(session, "RIGHT", "B", "A", reason="croc_n5_rise")
            else:
                _step(session, "RIGHT", "B", reason="croc_n5_run")
            continue

        if dst == 1 and y <= 182 and x <= 3218:
            if x <= 3145:
                _step(session, *(["LEFT", "X"] if f % 4 < 2 else ["LEFT"]), reason="croc_n1_open")
            else:
                _step(session, "LEFT", "B", reason="croc_n1_run")
            continue

        # Stage A (y > 560): hop onto r40 (x=3198, y=619) -> jump straight UP through r36 hole.
        if y > 560:
            if y >= 655:
                if vd == 0:
                    _step(session, *(["LEFT", "B", "A"] if x >= 3236 else ["RIGHT", "B"]), reason="croc_r40_jmp")
                elif vd == 1:
                    if x > 3216:
                        _step(session, "LEFT", "B", "A", reason="croc_r40_l")
                    else:
                        d = "LEFT" if x > 3204 else ("RIGHT" if x < 3194 else "")
                        _step(session, *(b for b in (d, "A") if b), reason="croc_r40_up")
                else:
                    d = "LEFT" if x > 3204 else ("RIGHT" if x < 3194 else "")
                    _step(session, *(b for b in (d,) if b), reason="croc_r40_land")
            else:
                if vd == 0:
                    if 3188 <= x <= 3208:
                        _step(session, "A", reason="croc_r36_jmp")
                    elif x > 3245:
                        _step(session, "LEFT", "B", "A", reason="croc_r36_hl")
                    else:
                        _step(session, "RIGHT" if x < 3188 else "LEFT", reason="croc_r36_al")
                elif vd == 1:
                    d = "LEFT" if x > 3204 else ("RIGHT" if x < 3194 else "")
                    _step(session, *(b for b in (d, "A") if b), reason="croc_r36_up")
                else:
                    if y < 580:
                        _step(session, "LEFT" if use_left_r31 else "RIGHT", "B", reason="croc_r36_top")
                    else:
                        d = "LEFT" if x > 3204 else ("RIGHT" if x < 3194 else "")
                        _step(session, *(b for b in (d,) if b), reason="croc_r36_fall")
            continue

        # Stage B (405 < y <= 560): r35 -> r31 -> r26 hole.
        if y > 405:
            if y > 478:
                if use_left_r31:
                    if vd == 0:
                        if 3115 <= x <= 3122:
                            _step(session, "A", reason="croc_r31l_jmp")
                        elif x > 3122:
                            _step(session, *(["LEFT", "B"] if x > 3148 else ["LEFT"]), reason="croc_r31l_al")
                        else:
                            _step(session, "RIGHT", reason="croc_r31l_ar")
                    elif vd == 1:
                        if x > 3124:
                            _step(session, "LEFT", "A", reason="croc_r31l_ul")
                        elif x < 3114:
                            _step(session, "RIGHT", "A", reason="croc_r31l_ur")
                        else:
                            _step(session, "A", reason="croc_r31l_u")
                    else:
                        if x > 3155:
                            _step(session, "LEFT", "B", reason="croc_r31l_fl")
                        else:
                            _step(session, *(["RIGHT", "B", "X"] if f % 4 < 2 else ["RIGHT", "B"]), reason="croc_r31l_fr")
                else:
                    if vd == 0:
                        if 3278 <= x <= 3283:
                            _step(session, "A", reason="croc_r31r_jmp")
                        elif x < 3278:
                            _step(session, *(["RIGHT", "B"] if x < 3245 else ["RIGHT"]), reason="croc_r31r_ar")
                        else:
                            _step(session, "LEFT", reason="croc_r31r_al")
                    elif vd == 1:
                        if x < 3276:
                            _step(session, "RIGHT", "A", reason="croc_r31r_ur")
                        elif x > 3284:
                            _step(session, "LEFT", "A", reason="croc_r31r_ul")
                        else:
                            _step(session, "A", reason="croc_r31r_u")
                    else:
                        if x < 3245:
                            _step(session, "RIGHT", "B", reason="croc_r31r_fr")
                        else:
                            _step(session, *(["LEFT", "B", "X"] if f % 4 < 2 else ["LEFT", "B"]), reason="croc_r31r_fl")
            else:
                if vd == 0:
                    if 3192 <= x <= 3206:
                        _step(session, "A", reason="croc_r26_jmp")
                    elif (not use_left_r31) and x >= 3245:
                        _step(session, *(["LEFT", "B", "X"] if f % 4 < 2 else ["LEFT", "B"]), reason="croc_r26_shot")
                    else:
                        d = "RIGHT" if x < 3192 else "LEFT"
                        _step(session, *([d, "B", "X"] if f % (4 if use_left_r31 else 6) < 2 else [d, "B"]), reason="croc_r26_al")
                elif vd == 1:
                    if (not use_left_r31) and x > 3240:
                        _step(session, *(["LEFT", "B", "A", "X"] if f % 4 < 2 else ["LEFT", "B", "A"]), reason="croc_r26_us")
                    elif x > 3212:
                        _step(session, "LEFT", "B", "A", reason="croc_r26_ul")
                    elif use_left_r31 and x < 3188:
                        _step(session, "RIGHT", "B", "A", reason="croc_r26_ur")
                    else:
                        d = "RIGHT" if x < 3196 else ("LEFT" if x > 3204 else "")
                        _step(session, *(b for b in (d, "A") if b), reason="croc_r26_u")
                else:
                    if y < 425:
                        _step(session, "RIGHT", "B", reason="croc_r26_top")
                    elif (not use_left_r31) and x > 3240:
                        _step(session, *(["LEFT", "B", "X"] if f % 4 < 2 else ["LEFT", "B"]), reason="croc_r26_fl")
                    else:
                        d = "LEFT" if x > 3204 else ("RIGHT" if x < 3194 else "")
                        _step(session, *(b for b in (d,) if b), reason="croc_r26_f")
            continue

        # Stage C (y <= 405, dst == 1): r25 -> r21 -> r17 -> r12 -> r10 -> n1.
        if y > 320 or (y > 265 and x > 3182):
            if vd == 0:
                if y >= 375 and 3165 <= x <= 3188:
                    _step(session, "RIGHT", "B", "A", reason="croc_r25_r")
                elif y >= 375 and 3222 <= x <= 3248:
                    _step(session, "LEFT", "B", "A", reason="croc_r25_l")
                else:
                    _step(session, "RIGHT" if x < 3230 else "LEFT", "B", reason="croc_r25_mv")
            elif vd == 1:
                if x < 3212 and y >= 355:
                    _step(session, "RIGHT", "B", "A", reason="croc_r25_ur")
                else:
                    _step(session, *(["LEFT", "B", "A"] if x > 3162 else ["A"]), reason="croc_r25_ul")
            else:
                if x < 3215 and y >= 355:
                    _step(session, "RIGHT", "B", reason="croc_r25_fr")
                else:
                    _step(session, *(["LEFT", "B"] if x > 3162 else []), reason="croc_r25_fl")
        elif y > 258 or (y > 205 and x < 3206):
            if vd == 0:
                _step(session, *(["RIGHT", "B", "A"] if x >= 3166 else ["RIGHT", "B"]), reason="croc_r17_jmp")
            elif vd == 1:
                _step(session, *(["RIGHT", "B", "A"] if x < 3236 else ["A"]), reason="croc_r17_u")
            else:
                _step(session, *(["RIGHT", "B"] if x < 3236 else []), reason="croc_r17_f")
        else:
            if vd == 0:
                if 3228 <= x <= 3240:
                    _step(session, "A", reason="croc_r12_jmp")
                else:
                    _step(session, "RIGHT" if x < 3228 else "LEFT", reason="croc_r12_al")
            elif vd == 1:
                if y <= 158:
                    _step(session, "LEFT", "B", "A", reason="croc_r10_l")
                else:
                    d = "RIGHT" if x < 3228 else ("LEFT" if x > 3240 else "")
                    _step(session, *(b for b in (d, "A") if b), reason="croc_r12_u")
            else:
                _step(session, "LEFT", "B", reason="croc_r10_f")

    _restore(session, base_snap, f0)
    return False, 0, f"croc_climb_failed_n{dst}"


def solve_mama_turtle_insane(
    session: Any,
    target_px: tuple[int, int] | None = None,
    *,
    from_node: int | None = None,
    to_node: int | None = None,
    goal_kind: str = "item",
    lock_color: str | None = None,
    item_plm_slot: int | None = None,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Mama Turtle Room (``0xD055``) Grapple pedestal & SpaceJump post-n2 solver.

    - ``n1 -> n2`` (no SpaceJump, has Grapple + HiJump): rides Mama Turtle to dry
      peak ``(471, 445)``, HiJumps straight under Grapple block ``(31, 12)``, pumps
      swing to ``y <= 192``, and lands directly on pedestal ``n2`` (0 damage!).
    - ``n2 -> n3`` (with SpaceJump, starting from upper pedestal ``n2``): Space Jumps
      right under ``r14`` overhang to ``n6`` perch and runs
      ``hg.solve_mama_turtle_shoot_down_right_item`` (0 damage!).
    - ``n2 -> n1`` (with SpaceJump, starting from upper pedestal ``n2``): Space Jumps
      left to ``x <= 342``, drops into the ``r53..r56`` safe tunnel, and exits ``n1``.
    """
    del lock_color, jobs
    env = getattr(session, "env", None)
    if not _can_rollout(env) or _deadline_exceeded(deadline):
        return False, 0, "no_rollout_or_deadline"

    st0 = _sync(session)
    if int(st0.room_id) != ROOM_MAMA_TURTLE:
        return False, 0, "wrong_room"

    has_grapple = bool(int(st0.equipped_items) & ram.GRAPPLE_MASK)
    has_hijump = bool(int(st0.equipped_items) & ram.HI_JUMP_MASK)
    has_sj = bool(int(st0.equipped_items) & ram.SPACE_JUMP_MASK)

    dst = to_node
    if dst is None and target_px is not None:
        tx, ty = int(target_px[0]), int(target_px[1])
        if goal_kind == "door" or tx <= 100:
            dst = 1
        elif ty <= 260 and 420 <= tx <= 580:
            dst = 2
        elif tx >= 640:
            dst = 3

    f0 = int(getattr(session, "frame", 0))
    base_snap = env.em.get_state()

    # Clear any residual item fanfare before acting (e.g. immediately after grabbing n2).
    for f in range(140):
        if _deadline_exceeded(deadline):
            _restore(session, base_snap, f0)
            return False, 0, "deadline_exceeded"
        if _read_u16(env, ram.ADDR_GAME_STATE, 8) == ram.GS_ORDINARY:
            break
        _step(session, *(["A"] if f % 4 == 0 else []), reason="mt_fanfare")

    # Branch 1: n1 -> n2 via Mama Turtle ride + vertical Grapple pump onto pedestal (no SpaceJump needed!).
    if dst == 2 and has_grapple and has_hijump and int(session.state.samus_y) >= 400:
        slot = item_plm_slot
        if slot is None:
            slot = _resolve_item_plm_slot(env, (504, 168))
        item_base = hs._capture_item_base(session, ROOM_MAMA_TURTLE, slot)
        ok_ride = hg._ride_mama_turtle_to_peak(session, deadline=deadline)
        if ok_ride:
            skills.ensure_weapon_selected(session, skills.WEAPON_GRAPPLE, max_frames=30)
            for _ in range(30):
                if _deadline_exceeded(deadline):
                    break
                sx = int(session.state.samus_x)
                d = "RIGHT" if sx < 498 else ("LEFT" if sx > 506 else "")
                _step(session, *(b for b in (d, "A") if b), reason="mt_grp_rise")
            for _ in range(25):
                if _deadline_exceeded(deadline):
                    break
                _step(session, "UP", "X", reason="mt_grp_fire")

            prev_x = int(session.state.samus_x)
            dir_p = "RIGHT"
            peaked = False
            for f in range(320):
                if _deadline_exceeded(deadline) or int(session.state.health) <= 0:
                    break
                x, y = int(session.state.samus_x), int(session.state.samus_y)
                if f > 5 and ((dir_p == "RIGHT" and x < prev_x) or (dir_p == "LEFT" and x > prev_x)):
                    dir_p = "LEFT" if dir_p == "RIGHT" else "RIGHT"
                prev_x = x
                if y <= 192:
                    peaked = True
                    break
                _step(session, dir_p, "X", reason="mt_grp_pump")

            if peaked:
                for f in range(110):
                    if _deadline_exceeded(deadline) or int(session.state.health) <= 0:
                        break
                    if hs._item_collected(session, item_base):
                        for cf in range(100):
                            if _read_u16(env, ram.ADDR_GAME_STATE, 8) == ram.GS_ORDINARY:
                                break
                            _step(session, *(["A"] if cf % 4 == 0 else []), reason="mt_n2_done")
                        return True, int(getattr(session, "frame", f0)) - f0, "mama_turtle_grapple_n2"
                    if _read_u16(env, ram.ADDR_GAME_STATE, 8) != ram.GS_ORDINARY:
                        _step(session, *(["A"] if f % 4 == 0 else []), reason="mt_n2_msg")
                        continue
                    sx = int(session.state.samus_x)
                    d = "LEFT" if sx > 506 else ("RIGHT" if sx < 502 else "")
                    if f < 28:
                        _step(session, *(b for b in (d, "B", "A") if b), reason="mt_n2_hop")
                    else:
                        _step(session, *(b for b in (d,) if b), reason="mt_n2_land")
        _restore(session, base_snap, f0)
        return False, 0, "mama_turtle_grapple_n2_failed"

    def _sj_fly_to(tx: int, ty: int, stop_pred: Callable[[Any], bool], max_f: int = 320) -> bool:
        for f in range(max_f):
            if _deadline_exceeded(deadline):
                return False
            st = session.state
            if stop_pred(st):
                return True
            if int(st.health) <= 0:
                return False
            x, y, vd, pose = int(st.samus_x), int(st.samus_y), int(st.vertical_direction), int(st.pose)
            d = "RIGHT" if x < tx - 4 else ("LEFT" if x > tx + 4 else "")
            if vd == 0:
                _step(session, *(b for b in (d or "RIGHT", "B", "A") if b), reason="mt_sj_launch")
            elif pose not in _SPIN_ALL_POSES:
                _step(session, *(b for b in (d, "B") if b), reason="mt_sj_glide")
            elif vd == 2 and y >= ty - 12 and f % 2 == 0:
                _step(session, *(b for b in (d, "B", "A") if b), reason="mt_sj_flap")
            else:
                _step(session, *(b for b in (d, "B") if b), reason="mt_sj_drift")
        return False

    # Branch 2: n2 -> n3 (from upper area with SpaceJump) -> fly right to right side -> shoot right item!
    if dst == 3 and has_sj and int(session.state.samus_y) <= 360:
        slot3 = item_plm_slot if item_plm_slot is not None else _resolve_item_plm_slot(env, (712, 472))
        _sj_fly_to(714, 287, lambda s: int(s.samus_x) >= 704 and 245 <= int(s.samus_y) <= 318, max_f=260)
        _step(session, "UP", reason="mt_n3_unspin")
        for _ in range(90):
            if _deadline_exceeded(deadline):
                break
            if int(session.state.vertical_direction) == 0 and int(session.state.samus_x) >= 695 and int(session.state.samus_y) <= 345:
                break
            _step(session, "RIGHT", reason="mt_n6_land")
        ok_n3, _, det_n3 = hg.solve_mama_turtle_shoot_down_right_item(
            session, item_plm_slot=slot3, deadline=deadline
        )
        if ok_n3:
            return True, int(getattr(session, "frame", f0)) - f0, f"mama_turtle_n2_n3:{det_n3}"
        _restore(session, base_snap, f0)
        return False, 0, "mama_turtle_n2_n3_failed"

    # Branch 3: n2 -> n1 (from upper area with SpaceJump) -> fly left -> safe r53..r56 tunnel -> exit n1!
    if dst == 1 and has_sj and int(session.state.samus_y) <= 360:
        if _sj_fly_to(330, 200, lambda s: int(s.samus_x) <= 342):
            _step(session, "UP", reason="mt_n1_unspin")
            for _ in range(180):
                if _deadline_exceeded(deadline):
                    break
                st = session.state
                if int(st.samus_y) >= 560 or int(st.health) <= 0:
                    break
                dx = 330 - int(st.samus_x)
                _step(session, *(["RIGHT"] if dx > 6 else (["LEFT"] if dx < -6 else [])), reason="mt_n1_drop")
            for _ in range(220):
                if _deadline_exceeded(deadline):
                    break
                if int(session.state.samus_x) <= 280 or int(session.state.health) <= 0:
                    break
                _step(session, "LEFT", reason="mt_n1_tunnel")
            for f in range(1, 300):
                if _deadline_exceeded(deadline):
                    break
                st = session.state
                if int(st.health) > 0 and (int(st.room_id) != ROOM_MAMA_TURTLE or int(st.door_transition) != 0):
                    ok_d, _ = skills._wait_door_transition(session, ROOM_MAMA_TURTLE)
                    if ok_d and int(session.state.health) > 0:
                        return True, int(getattr(session, "frame", f0)) - f0, "mama_turtle_n2_n1"
                    break
                if int(st.health) <= 0:
                    break
                _step(session, *(["LEFT", "X"] if int(st.samus_x) <= 80 and f % 4 < 2 else ["LEFT", "B"]), reason="mt_n1_exit")
        _restore(session, base_snap, f0)
        return False, 0, "mama_turtle_n2_n1_failed"

    _restore(session, base_snap, f0)
    return False, 0, "mama_turtle_no_branch"


def solve_plasma_spark_insane(
    session: Any,
    target_px: tuple[int, int] | None = None,
    *,
    from_node: int | None = None,
    to_node: int | None = None,
    goal_kind: str = "door",
    lock_color: str | None = None,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Plasma Spark Room (``0xD340``) suitless underwater climb + dry-shaft IBJ solver.

    - ``n3 -> n4`` (e.g. ``insane_cf``): Pause Reserve refill -> hop left onto dry
      ``r58 cols 27..37`` -> clear ``e[5]`` Choot -> dry ``hc.perform_vertical_ibj``
      up ``cols 34..39`` -> mid-air HBJ right onto ``r26`` -> exit ``n4``.
    - ``n2 -> n3/n4/n1`` (suitless ``Morph + Bombs + HiJump``): climbs the underwater
      platforms ``r92 -> r87 left edge -> r82 -> r79 -> r75 -> r71 -> r63 -> dry r58``
      dodging 100-damage Owtches and Skulteras, then exits ``n3``, IBJ+HBJs to ``n4``,
      or double-IBJs ``cols 34..36 -> r19 -> cols 41..44 -> r09 -> cols 23..27 -> n1``.
    """
    del goal_kind, lock_color, jobs
    env = getattr(session, "env", None)
    if not _can_rollout(env) or _deadline_exceeded(deadline):
        return False, 0, "no_rollout_or_deadline"

    st0 = _sync(session)
    if int(st0.room_id) != ROOM_PLASMA_SPARK:
        return False, 0, "wrong_room"

    dst = to_node
    if dst is None and target_px is not None:
        tx, ty = int(target_px[0]), int(target_px[1])
        if ty <= 480 and tx >= 660:
            dst = 4
        elif tx <= 240:
            dst = 1
        elif 820 <= ty <= 980 and tx >= 900:
            dst = 3
    if dst not in (1, 3, 4):
        return False, 0, "ps_unsupported_target"

    has_morph = bool(int(st0.equipped_items) & ram.MORPH_BALL_MASK)
    has_bombs = bool(int(st0.equipped_items) & ram.BOMBS_MASK)
    has_hijump = bool(int(st0.equipped_items) & ram.HI_JUMP_MASK)
    from_n2 = (from_node == 2) or int(st0.samus_y) >= 1200
    if from_n2 and not has_hijump:
        return False, 0, "ps_need_hijump"
    if dst in (1, 4) and not (has_morph and has_bombs):
        return False, 0, "ps_need_ibj"

    f0 = int(getattr(session, "frame", 0))
    base_snap = env.em.get_state()

    def _jump_step(
        gx_min: int, gx_max: int, max_y: int, dir_btn: str,
        jump_from: tuple[int, int] | None = None, land_x: int | None = None, max_f: int = 320,
    ) -> bool:
        tx = land_x if land_x is not None else (gx_min + gx_max) // 2
        for _ in range(max_f):
            if _deadline_exceeded(deadline):
                return False
            st = session.state
            if int(st.health) <= 0:
                return False
            if gx_min <= int(st.samus_x) <= gx_max and int(st.vertical_direction) == 0 and int(st.samus_y) <= max_y:
                return True
            btns: list[str] = []
            if int(st.vertical_direction) == 0:
                if jump_from is not None:
                    lo, hi = jump_from
                    if int(st.samus_x) < lo:
                        btns = ["RIGHT", "B"]
                    elif int(st.samus_x) > hi:
                        btns = ["LEFT", "B"]
                    else:
                        btns = [dir_btn, "B", "A"]
                else:
                    btns = [dir_btn, "B", "A"]
            elif int(st.vertical_direction) == 1:
                btns = ["A"]
                if int(st.samus_x) < tx - 4:
                    btns.extend(["RIGHT", "B"])
                elif int(st.samus_x) > tx + 4:
                    btns.extend(["LEFT", "B"])
            else:
                if int(st.samus_x) < tx - 3:
                    btns = ["RIGHT", "B"]
                elif int(st.samus_x) > tx + 3:
                    btns = ["LEFT", "B"]
            _step(session, *btns, reason="ps_uw_step")
        return False

    # Refill low HP from Reserve if available (e.g. insane_cf n3->n4).
    if int(session.state.health) <= 60 and _read_u16(env, _ADDR_RESERVE_ENERGY, 0) > 0:
        refill_from_reserve_via_pause(session, min_hp=95, deadline=deadline)

    # Step 1 (if starting from n2 underwater): suitless HiJump climb to dry r58 (955, 907)!
    if from_n2:
        jf = 0
        for _ in range(520):
            if _deadline_exceeded(deadline) or int(session.state.health) <= 0:
                _restore(session, base_snap, f0)
                return False, 0, "ps_n2_pit_failed"
            st = session.state
            if int(st.samus_x) <= 316 and int(st.vertical_direction) == 0:
                break
            btns = ["LEFT", "B"]
            if 445 <= int(st.samus_x) <= 475 and int(st.vertical_direction) == 0:
                btns.append("A")
                jf = 1
            elif int(st.vertical_direction) == 1:
                jf += 1
                if jf <= 18:
                    btns.append("A")
            _step(session, *btns, reason="ps_n2_hop_e3")

        ok_r87 = False
        for _ in range(200):
            if _deadline_exceeded(deadline) or int(session.state.health) <= 0:
                break
            st = session.state
            if int(st.vertical_direction) == 0 and int(st.samus_y) <= 1378:
                ok_r87 = True
                break
            if int(st.vertical_direction) == 0:
                _step(session, "A", "RIGHT", reason="ps_r87_jmp")
            elif int(st.vertical_direction) == 1:
                if int(st.samus_x) < 336:
                    _step(session, "A", "RIGHT", "B", reason="ps_r87_ur")
                elif int(st.samus_x) > 343:
                    _step(session, "A", "LEFT", reason="ps_r87_ul")
                else:
                    _step(session, "A", reason="ps_r87_u")
            else:
                if int(st.samus_x) < 338:
                    _step(session, "RIGHT", reason="ps_r87_fr")
                elif int(st.samus_x) > 343:
                    _step(session, "LEFT", reason="ps_r87_fl")
                else:
                    _step(session, reason="ps_r87_f")

        if not ok_r87:
            _restore(session, base_snap, f0)
            return False, 0, "ps_n2_r87_failed"

        climb_ok = (
            _jump_step(444, 482, 1300, "RIGHT", jump_from=(332, 346), land_x=464)
            and _jump_step(570, 710, 1255, "RIGHT", jump_from=(460, 482), land_x=615)
            and _jump_step(610, 695, 1192, "RIGHT", jump_from=(550, 640), land_x=675)
            and _jump_step(764, 804, 1192, "RIGHT", jump_from=(670, 698), land_x=784)
            and _jump_step(812, 852, 1125, "RIGHT", jump_from=(774, 802), land_x=832)
        )
        if climb_ok:
            prev_e9x = -1
            for _ in range(420):
                if _deadline_exceeded(deadline):
                    break
                e9 = _read_enemy_slot(env, 9)
                if e9 is None or (prev_e9x > e9[0] and e9[0] <= 760):
                    break
                prev_e9x = e9[0]
                _step(session, reason="ps_wait_e9")
            climb_ok = (
                _jump_step(848, 955, 1030, "RIGHT", jump_from=(820, 848), land_x=895)
                and _jump_step(924, 1005, 918, "RIGHT", jump_from=(870, 925), land_x=965)
            )
        if not climb_ok:
            _restore(session, base_snap, f0)
            return False, 0, "ps_n2_climb_failed"

        # Destination n3 is right here on dry r58!
        if dst == 3:
            for f in range(180):
                if _deadline_exceeded(deadline) or int(session.state.health) <= 0:
                    break
                if int(session.state.room_id) != ROOM_PLASMA_SPARK or int(session.state.door_transition) != 0:
                    ok_d, _ = skills._wait_door_transition(session, ROOM_PLASMA_SPARK)
                    if ok_d and int(session.state.health) > 0:
                        return True, int(getattr(session, "frame", f0)) - f0, "plasma_spark_n2_n3"
                    break
                _step(session, *(["RIGHT", "B", "X"] if f % 8 < 2 else ["RIGHT", "B"]), reason="ps_n3_exit")
            _restore(session, base_snap, f0)
            return False, 0, "ps_n2_n3_exit_failed"

    # Step 2 (dst in (1, 4)): Hop left from dry r58 right ledge onto dry cols 27..37 (460..592) and clear e[5] Choot!
    jf = 0
    on_dry_left = False
    for _ in range(320):
        if _deadline_exceeded(deadline) or int(session.state.health) <= 0:
            break
        st = session.state
        if 460 <= int(st.samus_x) <= 592 and int(st.vertical_direction) == 0 and int(st.samus_y) <= 912:
            on_dry_left = True
            break
        btns = ["LEFT", "B"]
        if int(st.vertical_direction) == 0:
            jf = 0
            if (920 <= int(st.samus_x) <= 944) or (700 <= int(st.samus_x) <= 736):
                btns.append("A")
                jf = 1
        elif int(st.vertical_direction) == 1:
            jf += 1
            if int(st.samus_x) < 780 or jf <= 16:
                btns.append("A")
        _step(session, *btns, reason="ps_hop_dry_left")

    if not on_dry_left:
        _restore(session, base_snap, f0)
        return False, 0, "ps_dry_left_failed"

    # Clear e[5] Choot via PB (if available) or Missile snipe, then morph for dry-shaft IBJ!
    if int(session.state.power_bombs) > 0:
        _morph_clean(session, deadline=deadline)
        skills.ensure_weapon_selected(session, skills.WEAPON_POWER_BOMB, max_frames=24)
        _step(session, "X", reason="ps_e5_pb")
        _step_for(session, 65, reason="ps_e5_pb_wait")
        skills.ensure_weapon_selected(session, skills.WEAPON_BEAM, max_frames=24)
    else:
        if int(session.state.missiles) > 0:
            skills.ensure_weapon_selected(session, skills.WEAPON_MISSILE, max_frames=24)
        for f in range(260):
            if _deadline_exceeded(deadline) or int(session.state.health) <= 0:
                break
            e5 = _read_enemy_slot(env, 5)
            if e5 is None or e5[2] == 0:
                break
            ex, ey = e5[0], e5[1]
            sx, sy = int(session.state.samus_x), int(session.state.samus_y)
            if ey < sy - 20:
                if sx < ex - 6:
                    _step(session, "RIGHT", reason="ps_e5_ar")
                elif sx > ex + 6:
                    _step(session, "LEFT", reason="ps_e5_al")
                else:
                    _step(session, *(["UP", "X"] if f % 10 == 0 else ["UP"]), reason="ps_e5_up")
            else:
                if sx > ex - 38:
                    _step(session, "LEFT", reason="ps_e5_bl")
                elif sx < ex - 58:
                    _step(session, "RIGHT", reason="ps_e5_br")
                else:
                    _step(session, *(["RIGHT", "X"] if f % 10 == 0 else []), reason="ps_e5_r")
        skills.ensure_weapon_selected(session, skills.WEAPON_BEAM, max_frames=24)
        _morph_clean(session, deadline=deadline)

    # Step 3A: dst == 4 -> IBJ up cols 34..39 (target_x=598, target_y=362) -> HBJ RIGHT onto r26 -> exit n4!
    if dst == 4:
        ibj_x = 586 if not from_n2 else 598
        ibj_y = 360 if not from_n2 else 372
        ok_ibj, _, _ = hc.perform_vertical_ibj(
            session, target_y=ibj_y, target_x=ibj_x, x_tol=2, max_frames=1600, deadline=deadline
        )
        if ok_ibj:
            ok_r26, _ = _hbj_midair_to(
                session, ROOM_PLASMA_SPARK, "RIGHT",
                lambda: int(session.state.samus_x) >= 646 and int(session.state.vertical_direction) == 0 and int(session.state.samus_y) <= 410,
                max_frames=360, steer_below_y=390, deadline=deadline,
            )
            if ok_r26:
                for _ in range(60):
                    if _deadline_exceeded(deadline):
                        break
                    if int(session.state.samus_x) >= 675 and int(session.state.vertical_direction) == 0:
                        break
                    _step(session, "RIGHT", reason="ps_r26_roll")
                _unmorph_to_stand(session, deadline=deadline)
                for f in range(180):
                    if _deadline_exceeded(deadline) or int(session.state.health) <= 0:
                        break
                    if int(session.state.room_id) != ROOM_PLASMA_SPARK or int(session.state.door_transition) != 0:
                        ok_d, _ = skills._wait_door_transition(session, ROOM_PLASMA_SPARK)
                        if ok_d and int(session.state.health) > 0:
                            return True, int(getattr(session, "frame", f0)) - f0, f"plasma_spark_n{from_node or 3}_n4"
                        break
                    _step(
                        session,
                        *(["RIGHT", "B", "X"] if int(session.state.samus_x) < 712 and f % 8 < 2 else ["RIGHT", "B"]),
                        reason="ps_n4_exit",
                    )
        _restore(session, base_snap, f0)
        return False, 0, "ps_n4_failed"

    # Step 3B: dst == 1 -> IBJ cols 34..36 -> r19 pocket -> IBJ cols 41..44 -> r09 -> snipe e[7] -> drop cols 23..27 -> n1!
    ok_a, _, _ = hc.perform_vertical_ibj(
        session, target_y=212, target_x=568, x_tol=2, max_frames=2200, deadline=deadline
    )
    if ok_a:
        ok_r15, _ = _hbj_midair_to(
            session, ROOM_PLASMA_SPARK, "RIGHT",
            lambda: int(session.state.samus_x) >= 605 and int(session.state.vertical_direction) == 0 and int(session.state.samus_y) <= 300,
            max_frames=240, steer_below_y=235, deadline=deadline,
        )
        if ok_r15:
            for _ in range(120):
                if _deadline_exceeded(deadline):
                    break
                if int(session.state.samus_x) >= 670 and int(session.state.vertical_direction) == 0:
                    break
                _step(session, "RIGHT", reason="ps_r19_roll")
            ok_b, _, _ = hc.perform_vertical_ibj(
                session, target_y=116, target_x=678, x_tol=2, max_frames=900, deadline=deadline
            )
            if ok_b:
                ok_r09, _ = _hbj_midair_to(
                    session, ROOM_PLASMA_SPARK, "LEFT",
                    lambda: int(session.state.samus_x) <= 630 and int(session.state.vertical_direction) == 0 and int(session.state.samus_y) <= 140,
                    max_frames=240, steer_below_y=130, deadline=deadline,
                )
                if ok_r09:
                    _unmorph_to_stand(session, deadline=deadline)
                    for _ in range(60):
                        if _deadline_exceeded(deadline) or int(session.state.samus_x) <= 516:
                            break
                        _step(session, "LEFT", reason="ps_r09_edge")
                    if int(session.state.missiles) > 0:
                        skills.ensure_weapon_selected(session, skills.WEAPON_MISSILE, max_frames=24)
                    for f in range(160):
                        if _deadline_exceeded(deadline) or int(session.state.health) <= 0:
                            break
                        e7 = _read_enemy_slot(env, 7)
                        if e7 is None or e7[2] == 0:
                            break
                        if e7[1] < 135:
                            _step(session, *(["X"] if f % 8 == 0 else []), reason="ps_e7_s")
                        else:
                            _step(session, *(["L", "X"] if f % 8 == 0 else ["L"]), reason="ps_e7_dl")
                    skills.ensure_weapon_selected(session, skills.WEAPON_BEAM, max_frames=24)

                    for f in range(900):
                        if _deadline_exceeded(deadline):
                            break
                        st = session.state
                        if int(st.health) > 0 and (int(st.room_id) != ROOM_PLASMA_SPARK or int(st.door_transition) != 0):
                            ok_d, _ = skills._wait_door_transition(session, ROOM_PLASMA_SPARK)
                            if ok_d and int(session.state.health) > 0:
                                return True, int(getattr(session, "frame", f0)) - f0, "plasma_spark_n2_n1"
                            break
                        if int(st.health) <= 0:
                            break
                        if int(st.samus_y) < 460:
                            if int(st.samus_x) > 406:
                                _step(session, "LEFT", "B", reason="ps_drop_l")
                            elif int(st.samus_x) < 388:
                                _step(session, "RIGHT", "B", reason="ps_drop_r")
                            else:
                                _step(session, reason="ps_drop_mid")
                        elif int(st.samus_y) > 670 and int(st.samus_x) > 330:
                            _step(session, "LEFT", "B", "A", reason="ps_r42_rec")
                        elif int(st.samus_x) > 144:
                            e4 = _read_enemy_slot(env, 4)
                            if e4 is not None and e4[2] > 0 and 296 <= int(st.samus_x) <= 325 and int(st.vertical_direction) == 0:
                                if int(st.missiles) > 0 and int(st.selected_item) != skills.WEAPON_MISSILE:
                                    skills.ensure_weapon_selected(session, skills.WEAPON_MISSILE, max_frames=24)
                                aim_dl = e4[1] > int(st.samus_y) + 8
                                if aim_dl:
                                    _step(session, *(["L", "X"] if f % 8 == 0 else ["L"]), reason="ps_e4_dl")
                                else:
                                    _step(session, *(["X"] if f % 8 == 0 else []), reason="ps_e4_s")
                            else:
                                if int(st.selected_item) != skills.WEAPON_BEAM:
                                    skills.ensure_weapon_selected(session, skills.WEAPON_BEAM, max_frames=24)
                                _step(session, "LEFT", "B", reason="ps_n1_run")
                        elif int(st.samus_x) < 112:
                            _step(session, "RIGHT", reason="ps_n1_al")
                        elif int(st.vertical_direction) == 0:
                            _step(session, "A", reason="ps_n1_jmp")
                        else:
                            _step(session, *(["DOWN", "X"] if f % 6 < 2 else ["DOWN"]), reason="ps_n1_shot")

    _restore(session, base_snap, f0)
    return False, 0, "ps_n1_failed"


def solve_main_street_insane(
    session: Any,
    target_px: tuple[int, int] | None = None,
    *,
    from_node: int | None = None,
    to_node: int | None = None,
    goal_kind: str = "door",
    lock_color: str | None = None,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Main Street (``0xCFC9``) 100%-submerged suitless shaft descent & Double Spring Ball Jump climb.

    - ``n4 -> n2``: zero-damage shaft descent dodging 120-damage Crabs & 80-damage
      Skulteras, hopping cleanly onto ``n2``.
    - ``n1/n2 -> n3`` & ``n3 -> n4`` & ``n1/n2 -> n4``: uses 180px underwater Double
      Spring Ball Jumps (``im.pause_toggle_equipment_buffered`` mid-air Spring Ball
      re-equip) + underwater HiJump platforming + ``r106 -> r095`` Crab-skip + clean
      ``e[10]`` kill at ``r010`` to climb all 1850px of submerged Main Street without Gravity!
    """
    del lock_color, jobs
    env = getattr(session, "env", None)
    if not _can_rollout(env) or _deadline_exceeded(deadline):
        return False, 0, "no_rollout_or_deadline"
    if goal_kind != "door":
        return False, 0, "ms_door_only"

    st0 = _sync(session)
    if int(st0.room_id) != ROOM_MAIN_STREET:
        return False, 0, "wrong_room"

    dst = to_node
    if dst is None and target_px is not None:
        tx, ty = int(target_px[0]), int(target_px[1])
        if ty <= 320:
            dst = 4
        elif ty >= 1840 and tx >= 420:
            dst = 2
        elif 1550 <= ty <= 1760 and tx >= 640:
            dst = 3
    if dst not in (2, 3, 4):
        return False, 0, "ms_unsupported_target"

    f0 = int(getattr(session, "frame", 0))
    base_snap = env.em.get_state()

    # Branch 1: n4 -> n2 fast enemy-dodging shaft descent!
    if dst == 2 and (from_node == 4 or int(st0.samus_y) <= 400):
        for f in range(1800):
            if _deadline_exceeded(deadline):
                break
            st = session.state
            if int(st.health) > 0 and (int(st.room_id) != ROOM_MAIN_STREET or int(st.door_transition) != 0):
                ok_d, _ = skills._wait_door_transition(session, ROOM_MAIN_STREET)
                if ok_d and int(session.state.health) > 0:
                    return True, int(getattr(session, "frame", f0)) - f0, "main_street_n4_n2"
                break
            if int(st.health) <= 0:
                break
            if int(st.health) <= 55 and _read_u16(env, _ADDR_RESERVE_ENERGY, 0) > 0:
                refill_from_reserve_via_pause(session, min_hp=95, deadline=deadline)
            y = int(st.samus_y)
            gx = (
                200 if y < 170 else (
                    240 if y < 225 else (
                        325 if y < 380 else (
                            128 if y < 445 else (
                                136 if y < 580 else (
                                    190 if y < 680 else (
                                        112 if y < 920 else (
                                            270 if y < 1070 else (
                                                310 if y < 1400 else (
                                                    325 if y < 1700 else (335 if y < 1880 else 500)
                                                )
                                            )
                                        )
                                    )
                                )
                            )
                        )
                    )
                )
            )
            btns: list[str] = []
            if y >= 1895:
                btns = ["RIGHT", "B"]
                if y >= 1945 and int(st.vertical_direction) in (0, 1):
                    btns.append("A")
                if int(st.samus_x) >= 410 and y <= 1938 and f % 8 < 2:
                    btns.append("X")
            else:
                if int(st.samus_x) < gx - 8:
                    btns = ["RIGHT", "B"]
                elif int(st.samus_x) > gx + 8:
                    btns = ["LEFT", "B"]
                if int(st.vertical_direction) == 0 and y < 1885:
                    btns.append("A")
            _step(session, *btns, reason="ms_n4_n2")
        _restore(session, base_snap, f0)
        return False, 0, "ms_n4_n2_failed"

    # Climbing branches (n1/n2 -> n3, n3 -> n4, n1/n2 -> n4) need HiJump + Morph + collected Spring Ball.
    has_hj = bool(int(st0.equipped_items) & ram.HI_JUMP_MASK)
    has_morph = bool(int(st0.equipped_items) & ram.MORPH_BALL_MASK)
    has_sb = bool(int(st0.collected_items) & ram.SPRING_BALL_MASK)
    if not (has_hj and has_morph and has_sb):
        _restore(session, base_snap, f0)
        return False, 0, "ms_need_hj_morph_sb"

    def _uw_jump(
        gx_min: int, gx_max: int, max_y: int, dir_btn: str,
        jump_from: tuple[int, int] | None = None, land_x: int | None = None, max_f: int = 340,
    ) -> bool:
        tx = land_x if land_x is not None else (gx_min + gx_max) // 2
        for _ in range(max_f):
            if _deadline_exceeded(deadline):
                return False
            st = session.state
            if int(st.health) <= 0:
                return False
            if int(st.health) <= 55 and _read_u16(env, _ADDR_RESERVE_ENERGY, 0) > 0 and int(st.vertical_direction) == 0:
                refill_from_reserve_via_pause(session, min_hp=95, deadline=deadline)
            if gx_min <= int(st.samus_x) <= gx_max and int(st.vertical_direction) == 0 and int(st.samus_y) <= max_y:
                return True
            btns: list[str] = []
            if int(st.vertical_direction) == 0:
                if jump_from is not None:
                    lo, hi = jump_from
                    if int(st.samus_x) < lo:
                        btns = ["RIGHT", "B"]
                    elif int(st.samus_x) > hi:
                        btns = ["LEFT", "B"]
                    else:
                        btns = [dir_btn, "B", "A"]
                else:
                    btns = [dir_btn, "B", "A"]
            elif int(st.vertical_direction) == 1:
                if int(st.samus_y) > max_y - 18 or abs(int(st.samus_x) - tx) > 28:
                    btns.append("A")
                if int(st.samus_x) < tx - 6:
                    btns.extend(["RIGHT", "B"] if abs(int(st.samus_x) - tx) > 24 else ["RIGHT"])
                elif int(st.samus_x) > tx + 6:
                    btns.extend(["LEFT", "B"] if abs(int(st.samus_x) - tx) > 24 else ["LEFT"])
            else:
                if int(st.pose) in _SPIN_ALL_POSES and gx_min - 8 <= int(st.samus_x) <= gx_max + 8:
                    btns.append("UP")
                elif int(st.samus_x) < tx - 4:
                    btns.append("RIGHT")
                elif int(st.samus_x) > tx + 4:
                    btns.append("LEFT")
            _step(session, *btns, reason="ms_uw_jump")
        return False

    def _uw_dsbj(
        gx_min: int, gx_max: int, max_y: int, *,
        start_x_range: tuple[int, int] | None = None,
        gs12_dir: str | None = None, gs12_dir_from: int = 28,
        gs18_dir: str | None = None, chain: int = 2, a_from: int = 18,
        brake_x: int | None = None,
    ) -> bool:
        _unmorph_to_stand(session, deadline=deadline)
        if int(session.state.health) <= 55 and _read_u16(env, _ADDR_RESERVE_ENERGY, 0) > 0 and int(session.state.vertical_direction) == 0:
            refill_from_reserve_via_pause(session, min_hp=95, deadline=deadline)
        if start_x_range is not None:
            lo, hi = start_x_range
            for _ in range(260):
                if _deadline_exceeded(deadline) or int(session.state.health) <= 0:
                    return False
                if lo <= int(session.state.samus_x) <= hi and int(session.state.vertical_direction) == 0:
                    break
                _step(session, "RIGHT" if int(session.state.samus_x) < lo else "LEFT", "B", reason="ms_dsbj_pos")
        if not _morph_clean(session, deadline=deadline):
            return False
        if not (int(session.state.equipped_items) & ram.SPRING_BALL_MASK):
            im.pause_toggle_equipment_buffered(session, ram.SPRING_BALL_MASK, True, deadline=deadline)
        im.pause_toggle_equipment_buffered(
            session, ram.SPRING_BALL_MASK, False,
            gs12_dir=gs12_dir, gs12_dir_from=gs12_dir_from, gs12_a_from=a_from, gs18_dir=gs18_dir,
            deadline=deadline,
        )
        for _ in range(chain):
            _step(session, *([gs18_dir] if gs18_dir else []), reason="ms_dsbj_chain")
        im.pause_toggle_equipment_buffered(
            session, ram.SPRING_BALL_MASK, True,
            gs12_dir=gs18_dir, gs12_dir_from=0, gs12_a_from=None, gs18_dir=gs18_dir, gs18_a_from=0,
            deadline=deadline,
        )
        ok_land = False
        tx = brake_x if brake_x is not None else (gx_min + gx_max) // 2
        for _ in range(220):
            if _deadline_exceeded(deadline):
                break
            st = session.state
            if int(st.health) <= 0:
                break
            if gx_min <= int(st.samus_x) <= gx_max and int(st.vertical_direction) == 0 and int(st.samus_y) <= max_y:
                ok_land = True
                break
            btns: list[str] = []
            if int(st.vertical_direction) == 1:
                btns.append("A")
            if int(st.samus_x) < tx - 3:
                btns.append("RIGHT")
            elif int(st.samus_x) > tx + 3:
                btns.append("LEFT")
            _step(session, *btns, reason="ms_dsbj_fly")
        _unmorph_to_stand(session, deadline=deadline)
        return ok_land

    # Part 1: If starting from bottom (n1/n2, y >= 1760), climb to r106 ledge (n3 level)!
    if from_node in (1, 2) or int(st0.samus_y) >= 1760:
        if int(session.state.health) <= 60 and _read_u16(env, _ADDR_RESERVE_ENERGY, 0) > 0:
            refill_from_reserve_via_pause(session, min_hp=95, deadline=deadline)
        ok_r114 = _uw_dsbj(136, 196, 1825, start_x_range=(265, 285), gs12_dir="LEFT", gs18_dir="LEFT", brake_x=152)
        if not ok_r114:
            ok_r114 = _uw_dsbj(136, 196, 1825, start_x_range=(265, 285), gs12_dir="LEFT", gs18_dir="LEFT", brake_x=152)
        if not ok_r114 or not _uw_jump(188, 228, 1748, "RIGHT", jump_from=(168, 188), land_x=208):
            _restore(session, base_snap, f0)
            return False, 0, "ms_bot_r110_failed"
        for _ in range(180):
            if _deadline_exceeded(deadline):
                break
            e8 = _read_enemy_slot(env, 8)
            if e8 is None or abs(e8[0] - 260) > 40 or abs(e8[1] - 1700) > 65:
                break
            _step(session, reason="ms_wait_e8")
        if not (
            _uw_jump(284, 326, 1720, "RIGHT", jump_from=(214, 224), land_x=304)
            and _uw_jump(355, 450, 1695, "RIGHT", jump_from=(304, 322), land_x=390)
        ):
            _restore(session, base_snap, f0)
            return False, 0, "ms_bot_r106_failed"

        if dst == 3:
            for f in range(360):
                if _deadline_exceeded(deadline) or int(session.state.health) <= 0:
                    break
                st = session.state
                if int(st.room_id) != ROOM_MAIN_STREET or int(st.door_transition) != 0:
                    ok_d, _ = skills._wait_door_transition(session, ROOM_MAIN_STREET)
                    if ok_d and int(session.state.health) > 0:
                        return True, int(getattr(session, "frame", f0)) - f0, f"main_street_n{from_node or 0}_n3"
                    break
                _step(session, *(["RIGHT", "B", "X"] if int(st.samus_x) >= 650 and f % 8 < 2 else ["RIGHT", "B"]), reason="ms_n3_exit")
            _restore(session, base_snap, f0)
            return False, 0, "ms_n3_exit_failed"

    # Part 2 (dst == 4): Climb r106 -> DSBJ r095 skip -> r079 -> DSBJ r071 -> DSBJ r061 -> r050 -> DSBJ r038 -> r028 -> r018 -> r010 -> n4!
    if dst == 4:
        for _ in range(320):
            if _deadline_exceeded(deadline) or int(session.state.health) <= 0:
                break
            if int(session.state.samus_x) <= 390 and int(session.state.vertical_direction) == 0:
                break
            _step(session, "LEFT", "B", reason="ms_to_r106_edge")

        if not (
            _uw_dsbj(236, 278, 1514, start_x_range=(355, 376), gs12_dir="LEFT", gs12_dir_from=28, gs18_dir="LEFT", brake_x=256)
            and _uw_jump(156, 196, 1430, "LEFT", jump_from=(238, 256), land_x=176)
            and _uw_jump(252, 292, 1350, "RIGHT", jump_from=(170, 190), land_x=272)
            and _uw_jump(64, 118, 1302, "LEFT", jump_from=(254, 272), land_x=92)
            and _uw_jump(172, 212, 1254, "RIGHT", jump_from=(90, 112), land_x=192)
        ):
            _restore(session, base_snap, f0)
            return False, 0, "ms_mid_r079_failed"

        ok_r61 = False
        for _ in range(2):
            for _ in range(320):
                if _deadline_exceeded(deadline):
                    break
                e7 = _read_enemy_slot(env, 7)
                if e7 is None or (e7[0] <= 236 and e7[1] <= 1148):
                    break
                _step(session, reason="ms_wait_e7")
            if not _uw_dsbj(236, 278, 1132, start_x_range=(176, 204), gs12_dir="RIGHT", gs18_dir="RIGHT", brake_x=264):
                break
            prev_e1x = 9999
            for _ in range(45):
                if _deadline_exceeded(deadline):
                    break
                e1 = _read_enemy_slot(env, 1)
                if e1 is None or (e1[0] >= 265 and e1[0] >= prev_e1x) or e1[0] <= 170:
                    break
                prev_e1x = e1[0]
                _step(session, reason="ms_wait_e1")
            if _uw_dsbj(112, 224, 978, start_x_range=(256, 270), gs12_dir="LEFT", gs12_dir_from=28, gs18_dir="LEFT", brake_x=175):
                ok_r61 = True
                break
            if int(session.state.health) <= 0 or int(session.state.samus_y) > 1270:
                break

        if not ok_r61 or not (
            _uw_jump(64, 120, 872, "LEFT", jump_from=(128, 165), land_x=96)
            and _uw_jump(170, 220, 795, "RIGHT", jump_from=(88, 112), land_x=192)
            and _uw_dsbj(64, 152, 614, start_x_range=(172, 186), gs12_dir="LEFT", gs12_dir_from=26, gs18_dir="LEFT", brake_x=115)
            and _uw_dsbj(224, 340, 452, start_x_range=(110, 144), gs12_dir="RIGHT", gs12_dir_from=26, gs18_dir="RIGHT", brake_x=270)
        ):
            _restore(session, base_snap, f0)
            return False, 0, "ms_upper_r028_failed"

        for _ in range(180):
            if _deadline_exceeded(deadline):
                break
            e5 = _read_enemy_slot(env, 5)
            if e5 is None or e5[0] <= 190 or e5[1] <= 265:
                break
            _step(session, *(["RIGHT"] if int(session.state.samus_x) < 310 else []), reason="ms_wait_e5")

        if not (
            _uw_dsbj(120, 215, 294, start_x_range=(285, 315), gs12_dir="LEFT", gs12_dir_from=26, gs18_dir="LEFT", brake_x=175)
            and _uw_dsbj(270, 450, 165, start_x_range=(155, 195), gs12_dir="RIGHT", gs12_dir_from=26, gs18_dir="RIGHT", brake_x=340)
        ):
            _restore(session, base_snap, f0)
            return False, 0, "ms_top_r010_failed"

        # Kill e[10] Crab cleanly from x=395 using Super/Missile/Beam, then open & exit n4!
        if int(session.state.super_missiles) > 0:
            skills.ensure_weapon_selected(session, skills.WEAPON_SUPER, max_frames=24)
        elif int(session.state.missiles) > 0:
            skills.ensure_weapon_selected(session, skills.WEAPON_MISSILE, max_frames=24)
        for f in range(420):
            if _deadline_exceeded(deadline):
                break
            st = session.state
            if int(st.health) > 0 and (int(st.room_id) != ROOM_MAIN_STREET or int(st.door_transition) != 0):
                ok_d, _ = skills._wait_door_transition(session, ROOM_MAIN_STREET)
                if ok_d and int(session.state.health) > 0:
                    return True, int(getattr(session, "frame", f0)) - f0, f"main_street_n{from_node or 0}_n4"
                break
            if int(st.health) <= 0:
                break
            e10 = _read_enemy_slot(env, 10)
            if int(st.samus_x) < 395:
                _step(session, *(["RIGHT", "B", "X"] if f % 6 == 0 else ["RIGHT", "B"]), reason="ms_r010_walk")
            elif e10 is not None and e10[2] > 0 and e10[0] > int(st.samus_x) and f < 300:
                if e10[1] < 122:
                    if int(st.pose) in (0x27, 0x28):
                        _step(session, "UP", reason="ms_e10_up1")
                    else:
                        _step(session, *(["R", "X"] if f % 6 == 0 else ["R"]), reason="ms_e10_ur")
                elif e10[1] < 142:
                    if int(st.pose) in (0x27, 0x28):
                        _step(session, "UP", reason="ms_e10_up2")
                    else:
                        _step(session, *(["X"] if f % 6 == 0 else []), reason="ms_e10_mid")
                else:
                    _step(session, *(["DOWN", "X"] if f % 6 == 0 else ["DOWN"]), reason="ms_e10_low")
            else:
                if int(st.pose) in (0x27, 0x28):
                    _step(session, "UP", reason="ms_r010_stand")
                else:
                    if int(st.selected_item) != skills.WEAPON_BEAM:
                        skills.ensure_weapon_selected(session, skills.WEAPON_BEAM, max_frames=24)
                    _step(session, *(["RIGHT", "B", "X"] if f % 6 == 0 else ["RIGHT", "B"]), reason="ms_n4_exit")

    _restore(session, base_snap, f0)
    return False, 0, f"ms_failed_n{dst}"


# ---------------------------------------------------------------------------
# Top-Level `insane_registry.py` Dispatch Surface
# ---------------------------------------------------------------------------


def can_handle_insane_speed(
    room_id: int,
    from_node: int | None = None,
    to_node: int | None = None,
    goal_kind: str = "door",
    strat_names: Sequence[str] = (),
) -> bool:
    """Fast guard for ``insane_registry.py``: True if this edge matches Insane+ speed tech."""
    rid = int(room_id)
    low = " ".join(str(s).lower() for s in strat_names)
    if any(kw in low for kw in _INSANE_SPEED_KEYWORDS):
        return True
    if rid == ROOM_WEST_OCEAN:
        return to_node in (4, 5, 11) or (to_node is None and goal_kind in ("door", "item"))
    if rid == ROOM_DACHORA:
        return to_node in (1, 2, 3) or to_node is None
    if rid == ROOM_AQUEDUCT:
        return (goal_kind == "door" and to_node in (3, 4)) or to_node is None
    if rid == ROOM_BOWLING_ALLEY:
        return (from_node == 3 and to_node == 5) or (to_node == 5 and goal_kind == "item")
    if rid == ROOM_SPEED_BOOSTER_HALL:
        return (from_node == 2 and to_node == 1) or to_node == 1
    if rid == ROOM_CROCOMIRE_SPEEDWAY:
        return goal_kind == "door" and (to_node in (1, 3, 4, 5) or to_node is None)
    if rid == ROOM_MAMA_TURTLE:
        return (
            (from_node == 1 and to_node == 2)
            or (from_node == 2 and to_node in (1, 3))
            or (from_node is None and to_node in (1, 2, 3))
        )
    if rid == ROOM_PLASMA_SPARK:
        return (
            (from_node == 3 and to_node == 4)
            or (from_node == 2 and to_node in (1, 3, 4))
            or (from_node is None and to_node in (1, 3, 4))
        )
    if rid == ROOM_MAIN_STREET:
        return goal_kind == "door" and (to_node in (2, 3, 4) or to_node is None) and from_node in (1, 2, 3, 4, None)
    return rid in _INSANE_SPEED_ROOMS


def try_insane_speed_solver(
    session: Any,
    target_px: tuple[int, int] | None,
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
    """Unified Insane+ speed solver dispatch for ``insane_registry.py``.

    Matches exact contract: ZERO RAM writes, ZERO opposing D-pad, respects
    ``deadline`` and ``jobs <= 4``, restores snapshot on miss, returns
    ``(ok, frames_used, detail)``.
    """
    env = getattr(session, "env", None)
    if not _can_rollout(env) or _deadline_exceeded(deadline):
        return False, 0, "no_rollout_or_deadline"

    st0 = _sync(session)
    rid = int(room_id)
    eff_jobs = _clamp_jobs(jobs)
    low = " ".join(str(s).lower() for s in strat_names)
    has_speed = bool(int(st0.equipped_items) & ram.SPEED_BOOSTER_MASK)
    has_morph = bool(int(st0.equipped_items) & ram.MORPH_BALL_MASK)
    has_grav = bool(int(st0.equipped_items) & ram.GRAVITY_MASK)
    has_sj = bool(int(st0.equipped_items) & ram.SPACE_JUMP_MASK)
    has_bombs = bool(int(st0.equipped_items) & ram.BOMBS_MASK)

    # 0. Active Flash Suit (`$0A68 == 1`) zero-runway spark in ANY room!
    if _is_flash_suit_active(env) and target_px is not None:
        dx = int(target_px[0]) - int(st0.samus_x)
        dy = int(st0.samus_y) - int(target_px[1])
        if abs(dx) >= 80 or dy >= 80:
            if dy >= 80 and abs(dx) < 64:
                sdir = "UP"
            elif dy >= 64 and dx > 0:
                sdir = "UP_RIGHT"
            elif dy >= 64 and dx < 0:
                sdir = "UP_LEFT"
            else:
                sdir = "RIGHT" if dx >= 0 else "LEFT"
            snap_fs = env.em.get_state()
            f_fs = int(getattr(session, "frame", 0))
            ok_fs, _, det_fs = fire_flash_suit_spark(session, sdir, travel_budget=110, deadline=deadline)
            if ok_fs:
                ok_fin = hs._finish_to_goal(
                    session, target_px, start_room_id=rid, goal_kind=goal_kind,
                    lock_color=lock_color, max_frames=260, deadline=deadline,
                )
                if ok_fin:
                    return True, int(getattr(session, "frame", f_fs)) - f_fs, det_fs
            _restore(session, snap_fs, f_fs)

    # 1. Business Center (0xA7DE) <=13-tile ultra short charge vertical rocket!
    if rid == ROOM_BUSINESS_CENTER and has_speed and int(st0.samus_y) >= 1360 and (
        target_px is None or int(target_px[1]) <= 1050 or to_node in (1, 6, 7)
    ):
        ok, frames, det = solve_business_center_short_charge(
            session, target_px, from_node=from_node, to_node=to_node,
            goal_kind=goal_kind, lock_color=lock_color, deadline=deadline, jobs=eff_jobs,
        )
        if ok:
            return True, frames, det

    # 2. Brinstar Pre-Map Room (0x9B9D) 14-tile Speedball through bomb blocks (no Bombs)!
    if rid == ROOM_BRINSTAR_PRE_MAP and has_speed and has_morph and (
        not has_bombs or "speedball" in low
    ) and (to_node == 1 or (target_px is not None and int(target_px[0]) <= 100)):
        ok, frames, det = solve_pre_map_speedball(
            session, target_px, from_node=from_node, to_node=to_node,
            goal_kind=goal_kind, lock_color=lock_color, deadline=deadline, jobs=eff_jobs,
        )
        if ok:
            return True, frames, det

    # 3. Sponge Bath (0xCD5C) Suitless Stutter Water Shinecharge!
    if rid == ROOM_SPONGE_BATH and has_speed and not has_grav and (
        to_node == 2 or (target_px is not None and int(target_px[0]) >= 400) or "stutter" in low
    ):
        ok, frames, det = solve_sponge_bath_stutter_water(
            session, target_px, from_node=from_node, to_node=to_node,
            goal_kind=goal_kind, lock_color=lock_color, deadline=deadline, jobs=eff_jobs,
        )
        if ok:
            return True, frames, det

    # 4. Landing Site (0x91F8): n3 low-HP Reserve spark, Blue Space Jump -> Gauntlet n1, or UP_LEFT spark -> Gauntlet n1!
    if rid == ROOM_LANDING_SITE and has_speed:
        if to_node == 3 or (target_px is not None and int(target_px[0]) >= 2200 and int(target_px[1]) <= 460):
            ok, frames, det = solve_landing_site_n3_insane(
                session, target_px, from_node=from_node, to_node=to_node,
                goal_kind=goal_kind, lock_color=lock_color, deadline=deadline, jobs=eff_jobs,
            )
            if ok:
                return True, frames, det
        if has_sj and (
            to_node == 1 or (target_px is not None and int(target_px[0]) <= 100 and int(target_px[1]) <= 700) or "blue space" in low
        ):
            ok, frames, det = solve_landing_site_blue_space_jump(
                session, target_px, from_node=from_node, to_node=to_node,
                goal_kind=goal_kind, lock_color=lock_color, deadline=deadline, jobs=eff_jobs,
            )
            if ok:
                return True, frames, det
        if not has_sj and has_morph and (has_bombs or int(st0.power_bombs) >= 1) and (
            to_node == 1 or (target_px is not None and int(target_px[0]) <= 100 and int(target_px[1]) <= 700)
        ):
            ok, frames, det = solve_landing_site_gauntlet_spark(
                session, target_px, goal_kind=goal_kind, lock_color=lock_color, deadline=deadline, jobs=eff_jobs,
            )
            if ok:
                return True, frames, det

    # 5. Landing Site (0x91F8) Chained Temporary Blue -> bottom-right bomb blocks!
    if rid == ROOM_LANDING_SITE and has_speed and has_morph and "temporary blue" in low:
        ok, frames, det = solve_landing_site_temporary_blue(
            session, target_px, deadline=deadline, jobs=eff_jobs,
        )
        if ok:
            return True, frames, det

    # 6. Mission Impossible (0x9E11) Spike Suit -> Permanent Flash Suit!
    if rid == ROOM_MISSION_IMPOSSIBLE and has_speed and has_morph and (
        "spike" in low or "flash suit" in low
    ):
        ok, frames, det = solve_mission_impossible_spike_suit(
            session, target_px, carry_through_door=("leave" in low or "carry" in low),
            lock_color=lock_color, deadline=deadline, jobs=eff_jobs,
        )
        if ok:
            return True, frames, det

    # 7. Lava Dive Room (0xAF14) Suitless Bounce Ball!
    if rid == ROOM_LAVA_DIVE and has_morph and not has_grav and ("bounce" in low or from_node == 2):
        ok, frames, det = solve_lava_dive_bounce_ball(
            session, target_px, deadline=deadline, jobs=eff_jobs,
        )
        if ok:
            return True, frames, det

    # 7b. Dachora Room (0x9CB3) n1->n2 speed-floor drop & n2->n1/n3 8x single-wall-jump + mid-air UP shinespark!
    if rid == ROOM_DACHORA and has_speed:
        ok, frames, det = solve_dachora_room_insane(
            session, target_px, from_node=from_node, to_node=to_node,
            goal_kind=goal_kind, lock_color=lock_color, deadline=deadline, jobs=eff_jobs,
        )
        if ok:
            return True, frames, det

    # 7c. Speed Booster Hall (0xACF0) n2->n1 0-damage continuous blue-speed dash!
    if rid == ROOM_SPEED_BOOSTER_HALL and has_speed and (to_node == 1 or (target_px is not None and int(target_px[0]) <= 100)):
        ok, frames, det = solve_speed_booster_hall_n2_n1(
            session, target_px, goal_kind=goal_kind, lock_color=lock_color, deadline=deadline, jobs=eff_jobs,
        )
        if ok:
            return True, frames, det

    # 7d. Aqueduct (0xD5A7) n1/n6 -> n3/n4 PB breach + r42 snail-skip + bomb drop to sand pits!
    if rid == ROOM_AQUEDUCT and goal_kind == "door" and (
        to_node in (3, 4) or (target_px is not None and int(target_px[1]) >= 720)
    ):
        ok, frames, det = solve_aqueduct_insane(
            session, target_px, from_node=from_node, to_node=to_node,
            goal_kind=goal_kind, lock_color=lock_color, deadline=deadline, jobs=eff_jobs,
        )
        if ok:
            return True, frames, det

    # 7e. Bowling Alley (0xC98E) n3 -> n5 PB chimney -> robot push -> PB -> treadmill col 94 UP spark!
    if rid == ROOM_BOWLING_ALLEY and has_speed and has_morph and (
        to_node == 5 or (goal_kind == "item" and target_px is not None and int(target_px[0]) >= 1250 and int(target_px[1]) <= 240)
    ):
        ok, frames, det = solve_bowling_alley_n3_n5(
            session, target_px, item_plm_slot=item_plm_slot, deadline=deadline, jobs=eff_jobs,
        )
        if ok:
            return True, frames, det

    # 7f. West Ocean (0x93FE) Super-block breach + 9.5t short-charge ocean crossing (n2/n3/n6 -> n4/n5/n11, n4 -> n11)!
    if rid == ROOM_WEST_OCEAN and (
        to_node in (4, 5, 11)
        or (goal_kind == "item" and target_px is not None and int(target_px[1]) >= 1350)
        or (goal_kind == "door" and target_px is not None and int(target_px[0]) >= 1450 and int(target_px[1]) >= 820)
    ):
        ok, frames, det = solve_west_ocean_insane(
            session, target_px, from_node=from_node, to_node=to_node,
            goal_kind=goal_kind, lock_color=lock_color, item_plm_slot=item_plm_slot,
            deadline=deadline, jobs=eff_jobs,
        )
        if ok:
            return True, frames, det

    # 7g. Crocomire Speedway (0xA923) heated mid-boost Pause Reserve dash & right-shaft climb/drop!
    if rid == ROOM_CROCOMIRE_SPEEDWAY and goal_kind == "door" and (to_node in (1, 3, 4, 5) or to_node is None):
        ok, frames, det = solve_crocomire_speedway_insane(
            session, target_px, from_node=from_node, to_node=to_node,
            goal_kind=goal_kind, lock_color=lock_color, deadline=deadline, jobs=eff_jobs,
        )
        if ok:
            return True, frames, det

    # 7h. Mama Turtle Room (0xD055) Grapple pedestal (no SpaceJump) + SpaceJump post-n2 -> n3/n1!
    if rid == ROOM_MAMA_TURTLE and (
        to_node in (1, 2, 3)
        or (to_node is None and target_px is not None)
    ):
        ok, frames, det = solve_mama_turtle_insane(
            session, target_px, from_node=from_node, to_node=to_node,
            goal_kind=goal_kind, lock_color=lock_color, item_plm_slot=item_plm_slot,
            deadline=deadline, jobs=eff_jobs,
        )
        if ok:
            return True, frames, det

    # 7i. Plasma Spark Room (0xD340) suitless underwater HiJump climb + dry-shaft IBJ/HBJ!
    if rid == ROOM_PLASMA_SPARK and goal_kind == "door" and (to_node in (1, 3, 4) or to_node is None):
        ok, frames, det = solve_plasma_spark_insane(
            session, target_px, from_node=from_node, to_node=to_node,
            goal_kind=goal_kind, lock_color=lock_color, deadline=deadline, jobs=eff_jobs,
        )
        if ok:
            return True, frames, det

    # 7j. Main Street (0xCFC9) 100%-submerged suitless shaft descent & 180px Double Spring Ball Jump climb!
    if rid == ROOM_MAIN_STREET and goal_kind == "door" and (to_node in (2, 3, 4) or to_node is None):
        ok, frames, det = solve_main_street_insane(
            session, target_px, from_node=from_node, to_node=to_node,
            goal_kind=goal_kind, lock_color=lock_color, deadline=deadline, jobs=eff_jobs,
        )
        if ok:
            return True, frames, det

    # 8. Generalized strat-driven Insane+ speed fallbacks for ANY room:
    if target_px is not None and has_speed:
        dir_btn = "RIGHT" if int(target_px[0]) >= int(st0.samus_x) else "LEFT"
        if "stutter" in low and not has_grav:
            snap_g = env.em.get_state()
            f_g = int(getattr(session, "frame", 0))
            ok_sw, _, det_sw = execute_stutter_water_shinecharge(
                session, dir_btn, store_on_charge=True, deadline=deadline, jobs=eff_jobs,
            )
            if ok_sw:
                dy = int(session.state.samus_y) - int(target_px[1])
                sdir = f"UP_{dir_btn}" if dy >= 48 else dir_btn
                hs.store_and_fire_shinespark(session, sdir, travel_budget=110, deadline=deadline)
                if hs._finish_to_goal(
                    session, target_px, start_room_id=rid, goal_kind=goal_kind,
                    lock_color=lock_color, max_frames=240, deadline=deadline,
                ):
                    return True, int(getattr(session, "frame", f_g)) - f_g, f"gen_{det_sw}"
            _restore(session, snap_g, f_g)

        if "speedball" in low and has_morph:
            snap_g = env.em.get_state()
            f_g = int(getattr(session, "frame", 0))
            ok_sb, _, det_sb = execute_speedball(
                session, dir_btn, max_runway_px=240, target_x=int(target_px[0]), deadline=deadline, jobs=eff_jobs,
            )
            if ok_sb and hs._finish_to_goal(
                session, target_px, start_room_id=rid, goal_kind=goal_kind,
                lock_color=lock_color, max_frames=240, deadline=deadline,
            ):
                return True, int(getattr(session, "frame", f_g)) - f_g, f"gen_{det_sb}"
            _restore(session, snap_g, f_g)

        if ("short" in low or "spark" in low) and not has_grav or "13" in low:
            snap_g = env.em.get_state()
            f_g = int(getattr(session, "frame", 0))
            ok_uc, _, det_uc = build_ultra_short_charge(
                session, dir_btn, max_runway_px=208, store_on_charge=True, deadline=deadline, jobs=eff_jobs,
            )
            if ok_uc:
                dy = int(session.state.samus_y) - int(target_px[1])
                dx = abs(int(target_px[0]) - int(session.state.samus_x))
                sdir = "UP" if (dy >= 96 and dx < 80) else (f"UP_{dir_btn}" if dy >= 48 else dir_btn)
                hs.store_and_fire_shinespark(session, sdir, travel_budget=120, deadline=deadline)
                if hs._finish_to_goal(
                    session, target_px, start_room_id=rid, goal_kind=goal_kind,
                    lock_color=lock_color, max_frames=240, deadline=deadline,
                ):
                    return True, int(getattr(session, "frame", f_g)) - f_g, f"gen_{det_uc}"
            _restore(session, snap_g, f_g)

    return False, 0, "no_insane_speed_solver_matched"


__all__ = [
    "ROOM_AQUEDUCT",
    "ROOM_BOWLING_ALLEY",
    "ROOM_BRINSTAR_PRE_MAP",
    "ROOM_BUSINESS_CENTER",
    "ROOM_CROCOMIRE_SPEEDWAY",
    "ROOM_DACHORA",
    "ROOM_LANDING_SITE",
    "ROOM_LAVA_DIVE",
    "ROOM_MAIN_STREET",
    "ROOM_MAMA_TURTLE",
    "ROOM_MISSION_IMPOSSIBLE",
    "ROOM_PLASMA_SPARK",
    "ROOM_SPEED_BOOSTER_HALL",
    "ROOM_SPONGE_BATH",
    "ROOM_WEST_OCEAN",
    "build_ultra_short_charge",
    "can_handle_insane_speed",
    "carry_flash_suit_through_door",
    "chain_temporary_blue_hop",
    "enter_temporary_blue",
    "execute_blue_space_jump",
    "execute_bounce_ball",
    "execute_spike_suit",
    "execute_speedball",
    "execute_stutter_water_shinecharge",
    "execute_temporary_blue_chain",
    "fire_flash_suit_spark",
    "refill_from_reserve_via_pause",
    "solve_aqueduct_insane",
    "solve_bowling_alley_n3_n5",
    "solve_business_center_short_charge",
    "solve_crocomire_speedway_insane",
    "solve_dachora_room_insane",
    "solve_landing_site_blue_space_jump",
    "solve_landing_site_gauntlet_spark",
    "solve_landing_site_n3_insane",
    "solve_landing_site_temporary_blue",
    "solve_lava_dive_bounce_ball",
    "solve_main_street_insane",
    "solve_mama_turtle_insane",
    "solve_mission_impossible_spike_suit",
    "solve_plasma_spark_insane",
    "solve_pre_map_speedball",
    "solve_speed_booster_hall_n2_n1",
    "solve_sponge_bath_stutter_water",
    "solve_west_ocean_insane",
    "try_insane_speed_solver",
]
