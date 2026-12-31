"""Super Norfair v1.1 HELL Mode RBO Act 7 (Kraid) & Act 8 (Tourian + Mother Brain) skills.

Zero RAM writes, zero state loads in committed actions, zero illegal opposing
D-pad frames, robust to HEAT: HELL ($09EC == 7) continuous drain (Kraid 6.0 E/s,
Tourian 20.0 E/s, MB2/MB3 0 E/s) and suitless physics (no Varia Suit).

Act 8 highlights verified against SuperMetroid_SuperNorfair.sfc:
- Dust Torizo (0xDC65) holds an Ice Beam Chozo orb (EEEF@(12,10)) inside the
  shot-block box r08..10 c10..14 (NOT an Energy Tank) -> skip straight west.
- Big Boy (0xDCB1) has a custom 3200 HP Baby Metroid: 1 Ice Beam shot once
  $0FB6 != 0 freezes it for 400f with 0 damage (event 0x14 stays clear!).
  NEVER fire Missiles/Supers/Power Bombs at it or Baby Rescue will not trigger.
- Mother Brain (0xDD58): 0.0 E/s heat from frame 0; suitless Rainbow Beam deals
  exactly 600 HP (E >= 601 survives to full Baby Metroid refill + Hyper Beam).
"""

from __future__ import annotations

import multiprocessing as mp
import os
from dataclasses import replace
from typing import Any

import numpy as np

from retro_harness.actions import buttons
from super_metroid.combat.mother_brain import (
    MB_RAINBOW_KNEEL_POSE,
    ROOM_MOTHER_BRAIN,
    _MB2_AI,
    _MB2_AI_RAINBOW_CHARGE,
    _MB2_DODGE_ACTS,
    _MB2_DODGE_COMMIT,
    _MB2_DODGE_SPECS,
    _MB2_KILL_WAITS,
    _MB2_REWIND_ACTS,
    _MB2_STANCES,
    _find_mb2_shot,
    _mb2_reactive_act,
    _mb2_rollout_fast,
    _mb_act,
    _mb_active_projs,
    _mb_align_dry_ledge,
    _mb_check_alive,
    _mb_head_hp,
    _mb_try_midair_morph_tunnel,
    _mb_tunnel_bomb_fallback,
    _mb_u16,
    _mb_wram7e,
    _read_mb2_fast,
    _verify_standing_r_shot,
    play_mb1_standing_r,
    play_mother_brain_closeout,
    play_zeb1_skip,
    play_zeb_skip_to_mb_ledge,
)
from super_metroid.dev.common import env_rom_path, make_search_env
from super_metroid.plm import snapshot_plms
from super_metroid.ram import (
    ADDR_EVENT_FLAGS,
    GameplayPhase,
    SuperMetroidState,
    read_bank7e_wram,
    read_wram_u16,
)
from super_metroid.routes.controller_common import (
    beam_door_exit,
    ensure_beam_ready,
    fly_gates,
    hold,
    is_morph,
    require_room,
    unmorph,
    wait_ordinary_room,
)
from super_metroid.routes.rooms.tourian.entry import (
    ROOM_METROID_1,
    ROOM_STATUES_HALLWAY,
    ROOM_STATUES_ROOM,
    ROOM_TOURIAN_FIRST,
    play_statues_room_to_tourian,
    play_tourian_first_room_direct,
)
from super_metroid.routes.rooms.tourian.metroid_rooms import (
    ROOM_METROID_2,
    ROOM_METROID_3,
    ROOM_METROID_4,
    play_rinka_shaft_direct,
)
from super_metroid.routes.rooms.tourian.metroid_search import (
    ROOMS as _VANILLA_METROID_ROOMS,
    play_metroid_room_searched,
)
from super_metroid.routes.rooms.tourian.searched import (
    EYE_APPROACH,
    EYE_EXIT,
    EYE_LEDGE,
    HOPPER_WEST,
    RECHARGE_EXIT,
    ROOM_BIG_BOY,
    ROOM_DUST_TORIZO,
    ROOM_EYE_DOOR,
    ROOM_HOPPER,
    ROOM_RECHARGE,
    ROOM_RINKA,
    ROOM_SEAWEED,
    SEAWEED_APPROACH,
    SEAWEED_DOWN,
    SEAWEED_PAST_RECHARGE,
    STATION_ENERGY_SEAT,
    _EAST,
    _EYE_SHOTS,
    _GADORA_BODY,
    _GADORA_FINAL,
    _HATCH_RUNS,
    _ITEM_SUPER,
    _SEAWEED_UNMORPH_POSES,
    _STAIRS,
    _WEST,
    _eye_mockball_approach,
    _plm,
    _red_hatch,
    _red_hatch_trial,
    _runs_east,
    _runs_west,
    _select_running,
    _shoot_eye,
)
from super_metroid.routes.runtime import ControllerSession
from super_metroid.routes.skills.beam import (
    BeamSpec,
    beam_search,
    play_beam,
    play_door_leg,
    smooth_actions,
    with_pumps,
)
from super_metroid.routes.skills.race import RecordingRolloutSession, RolloutSession, race
from super_metroid.routes.super_norfair_rbo.opening import wait_sn_message

_DOOR_SETTLE = 340
_BABY_AI = 0x0FA8
_BABY_ASLEEP = 0xEFE6
_BABY_FB6 = 0x0FB6
_BABY_FRZ = 0x0F78 + 0x26
_BABY_HP = 0x0F78 + 0x14
_BABY_X = 0x0F7A
_BABY_Y = 0x0F7E
_LOCK_SCROLL = 0xCD21

# Suitless Mother Brain survival floor: Rainbow Beam drains exactly 600 HP
# suitless (E=600 dies, E=601 survives to full Baby Metroid refill).
_SN_MB_RAINBOW_FLOOR = 618
_SN_MB_MIN_TOTAL_HP = 605
_SN_MB_REQ_ITEMS = 0x1004  # Morph + Bombs (NO Varia required!)
_SN_MB_REQ_BEAMS = 0x100B  # Charge + Wave + Ice + Plasma (Spazer optional/stacked)

# Tourian HELL Metroid rooms: fast exits under RETRO_SM_MAX_JOBS=4 (each room <90s wall clock),
# preserving Supers for Seaweed/Eye/Rinka/MB1 and topping up HP in Metroid Room 4 (min_energy=600)
# so Hopper + Dust Torizo + Big Boy clear without triggering Auto-Reserve (skipping Seaweed CF!).
_SN_METROID_ROOMS = (
    replace(_VANILLA_METROID_ROOMS[0], min_supers=4, min_energy=380, full_missiles=False, full_supers=False, chunk=8, width=72, max_frames=620),
    replace(_VANILLA_METROID_ROOMS[1], min_supers=4, min_energy=360, full_missiles=False, full_supers=False, chunk=8, width=72, max_frames=460),
    replace(_VANILLA_METROID_ROOMS[2], min_supers=7, min_energy=340, full_missiles=False, full_supers=False, chunk=8, width=72, max_frames=600),
    replace(_VANILLA_METROID_ROOMS[3], min_supers=12, min_energy=500, full_missiles=False, full_supers=False, chunk=8, width=72, max_frames=620),
)


def _tile_addr(row: int, col: int, width: int) -> int:
    return 0x10002 + 2 * (row * width + col)


def _enter_tourian(session: ControllerSession, room: int, label: str, *, keep_selected: int | None = None) -> None:
    require_room(session, room, label)
    st = session.state
    if st.game_state != 8 or st.door_transition:
        raise RuntimeError(f"{label}: entry must have settled: {st}")
    if st.selected_item and st.selected_item != keep_selected:
        hold(session, 1, "Y", reason=f"{label}_item_cancel")


# ---------------------------------------------------------------------------
# Act 8: Statues -> Tourian -> Metroids 1-4 -> Dust Torizo -> Big Boy -> MB
# ---------------------------------------------------------------------------


def play_sn_statues_to_tourian(session: ControllerSession) -> SuperMetroidState:
    """Statues Room (0xA66A -> 0xDAAE): trigger G4 unlock and ride elevator into Tourian."""
    require_room(session, ROOM_STATUES_ROOM, "sn_statues_to_tourian")
    return play_statues_room_to_tourian(session)


def play_sn_tourian_first_room(session: ControllerSession) -> SuperMetroidState:
    """Tourian First Room (0xDAAE -> 0xDAE1): fast elevator drop straight into Metroid Room 1."""
    label = "sn_tourian_first_room"
    require_room(session, ROOM_TOURIAN_FIRST, label)
    # Wait until elevator actually arrives at bottom (y ~ 680) and Samus leaves pose 0.
    for _ in range(900):
        st = session.state
        if 676 <= st.samus_y <= 695 and st.pose != 0:
            break
        if 670 <= st.samus_y <= 695:
            hold(session, 1, "LEFT", "B", reason=f"{label}_elev_preload")
        else:
            hold(session, 1, reason=f"{label}_elev_ride")
    else:
        raise TimeoutError(f"{label}: Tourian elevator never settled: {session.state}")
    return play_tourian_first_room_direct(session)


def play_sn_metroid_room_1(session: ControllerSession) -> SuperMetroidState:
    """Metroid Room 1 (0xDAE1 -> 0xDB31): HELL-tuned live search."""
    return play_metroid_room_searched(session, _SN_METROID_ROOMS[0])


def play_sn_metroid_room_2(session: ControllerSession) -> SuperMetroidState:
    """Metroid Room 2 (0xDB31 -> 0xDB7D): HELL-tuned live search."""
    return play_metroid_room_searched(session, _SN_METROID_ROOMS[1])


def play_sn_metroid_room_3(session: ControllerSession) -> SuperMetroidState:
    """Metroid Room 3 (0xDB7D -> 0xDBCD): HELL-tuned live search."""
    return play_metroid_room_searched(session, _SN_METROID_ROOMS[2])


def play_sn_metroid_room_4(session: ControllerSession) -> SuperMetroidState:
    """Metroid Room 4 (0xDBCD -> 0xDC19): HELL-tuned live search keeping S>=9."""
    return play_metroid_room_searched(session, _SN_METROID_ROOMS[3])


def play_sn_hopper_room(session: ControllerSession) -> SuperMetroidState:
    """Hopper Room (0xDC19 -> 0xDC65): HELL-safe fast west crossing to Dust Torizo."""
    label = "sn_hopper_room"
    _enter_tourian(session, ROOM_HOPPER, label)
    primary = replace(HOPPER_WEST[0], max_damage=180, energy_weight=3.0)
    try:
        return play_door_leg(
            session, (primary,), ROOM_DUST_TORIZO, label=label, settle_frames=_DOOR_SETTLE, ready=_runs_west,
        )
    except TimeoutError:
        fb = replace(HOPPER_WEST[2], max_damage=180, energy_weight=2.0)
        return play_door_leg(
            session, (fb,), ROOM_DUST_TORIZO, label=f"{label}_fb", settle_frames=_DOOR_SETTLE, ready=_runs_west,
        )


def play_sn_dust_torizo(session: ControllerSession) -> SuperMetroidState:
    """Dust Torizo Room (0xDC65 -> 0xDCB1): fast west crossing skipping redundant Ice Beam at (12,10).

    Super Norfair v1.1 places an Ice Beam Chozo orb at (12,10) inside a
    shot-block box (NOT an Energy Tank). Since we already have Ice Beam from
    Act 3, fly/sprint straight over the box and out the west door into Big Boy.
    """
    label = "sn_dust_torizo"
    _enter_tourian(session, ROOM_DUST_TORIZO, label)
    st = session.state
    door_tile = _tile_addr(6, 1, 32)
    exit_spec = BeamSpec(
        room=ROOM_DUST_TORIZO,
        guide=((st.samus_x, st.samus_y), (370, 130), (260, 105), (150, 115), (65, 135), (20, 139)),
        chords=with_pumps(_WEST),
        goal="door",
        goal_x=(-10, 32),
        goal_y=(100, 180),
        watch=((door_tile, 0x1000), (0x0CCE, 1)),
        reward=(
            (door_tile, 0x1000, 8, 120.0),
            (door_tile, 0x1000, 0, 220.0),
        ),
        chunk=3,
        width=200,
        per_cell=28,
        tube=96.0,
        speed_weight=12.0,
        energy_weight=2.0,
        max_frames=220,
        max_damage=120,
        smooth=True,
    )
    return play_door_leg(
        session, (exit_spec,), ROOM_BIG_BOY, label=label,
        settle_frames=_DOOR_SETTLE, keep=8, ready=_runs_west,
    )


play_sn_dust_torizo_etank = play_sn_dust_torizo


def _baby_killed(env: Any) -> bool:
    """True if Super Norfair event 0x14 (Baby Metroid killed) is set."""
    return bool(read_bank7e_wram(env)[0xD822] & 0x10)


def play_sn_big_boy_freeze_skip(session: ControllerSession) -> SuperMetroidState:
    """Big Boy Room (0xDCB1 -> 0xDCFF): Super Norfair v1.1 Ice-Freeze Baby Skip.

    1. Sprint west past x<672 to wake Baby Metroid.
    2. Position at x~616 during the Sidehopper feeding lock (keeping Beam selected!).
    3. The instant Baby enters pursuit ($0FB6 != 0), track under/toward Baby and
       fire ONE Ice Beam shot (NEVER Missiles/Supers/PB!) to freeze it solid for
       400 frames at 0 damage (event 0x14 stays False).
    4. Sprint/Space-Jump straight west through the vines into Seaweed Room (0xDCFF).
    """
    label = "sn_big_boy_freeze_skip"
    _enter_tourian(session, ROOM_BIG_BOY, label)
    env = session.env

    # 1. Fast sprint west past x=672 to wake Baby Metroid FIRST (keeps entry LEFT momentum -> ~85f!).
    st = session.state
    if read_wram_u16(env, _BABY_AI) == _BABY_ASLEEP:
        play_beam(
            session,
            BeamSpec(
                room=ROOM_BIG_BOY,
                guide=((st.samus_x, st.samus_y), (920, 187), (830, 187), (740, 187), (650, 187)),
                chords=with_pumps(("-", "L", "L+B", "L+A", "L+A+B", "A", "R", "L+B+X")),
                goal_x=(580, 668),
                goal_y=(60, 210),
                chunk=3,
                width=160,
                per_cell=22,
                tube=100.0,
                speed_weight=18.0,
                energy_weight=2.0,
                max_frames=180,
                max_damage=100,
                smooth=False,
            ),
            label=f"{label}_wake",
        )
        for _ in range(12):
            if read_wram_u16(env, _BABY_AI) != _BABY_ASLEEP:
                break
            hold(session, 1, "LEFT", "B", reason=f"{label}_wake_tick")

    # In Super Norfair HELL (20 E/s), Auto-Reserve (gs=27, ~230f) still drains ~77 HP during
    # its animation, whereas pause-menu manual reserve transfer drains 0 HP! Transfer AFTER wake
    # if E < 540 with Reserve so Big Boy + fast beam exit clear without touching Auto-Reserve.
    if (
        session.state.health < 540
        and session.state.reserve_health >= 50
        and session.state.health <= session.state.max_health - 150
    ):
        from super_metroid.routes.super_norfair_rbo.wrecked_ship import _sn_manual_reserve_refill

        _sn_manual_reserve_refill(session, label)
        print(
            f"[{label}] post-wake reserve transfer -> E={session.state.health}/{session.state.max_health} "
            f"R={session.state.reserve_health}",
            flush=True,
        )

    # 2. Wait for feeding cutscene until Baby enters pursuit ($0FB6 != 0),
    #    standing at x~724 directly beneath Baby's lift-off with BEAM selected,
    #    then freeze on frame 1 with 1 Ice shot! Allow Auto-Reserve (gs=27) safely.
    ensure_beam_ready(session, label=f"{label}_beam")
    froze = False
    shot_cd = 0
    for f in range(1800):
        st = session.state
        if st.phase is GameplayPhase.DEATH_OR_GAME_OVER or (st.health <= 0 and st.reserve_health == 0):
            raise RuntimeError(f"{label}: Samus died at ({st.samus_x},{st.samus_y})")
        if st.game_state != 8:
            hold(session, 1, reason=f"{label}_auto_reserve")
            continue
        if st.selected_item != 0:
            hold(session, 1, "Y", reason=f"{label}_force_beam")
            continue
        if _baby_killed(env):
            raise RuntimeError(f"{label}: CRITICAL — Baby Metroid killed (event 0x14 set)!")
        frz = read_wram_u16(env, _BABY_FRZ)
        if frz > 0:
            froze = True
            print(
                f"[{label}] Baby Metroid frozen! frz={frz} hp={read_wram_u16(env, _BABY_HP)} "
                f"E={st.health} R={st.reserve_health} at ({st.samus_x},{st.samus_y})",
                flush=True,
            )
            break
        fb6 = read_wram_u16(env, _BABY_FB6)
        if fb6 == 0:
            # Stage at x~614 safely west of feeding Sidehopper/Baby, stepping east to x~676
            # once Baby lifts off so pursuit freezes Baby on frame 1!
            bx = read_wram_u16(env, _BABY_X)
            by = read_wram_u16(env, _BABY_Y)
            target_x = 676 if (bx >= 720 and by <= 116) else 614
            if st.samus_x < target_x - 5:
                hold(session, 1, "RIGHT", "B", reason=f"{label}_stage_r")
            elif st.samus_x > target_x + 5:
                hold(session, 1, "LEFT", "B", reason=f"{label}_stage_l")
            else:
                hold(session, 1, "RIGHT", "R", reason=f"{label}_wait_feed")
            continue
        # Pursuit active! Track directly under Baby and fire uncharged Ice Beam UP (or diag-up)!
        bx = read_wram_u16(env, _BABY_X)
        by = read_wram_u16(env, _BABY_Y)
        dx = bx - st.samus_x
        dy = by - (st.samus_y - 12)
        if shot_cd > 0:
            shot_cd -= 1
        if abs(dx) <= 22 and dy < 0:
            if shot_cd == 0:
                hold(session, 1, "UP", "X", reason=f"{label}_freeze_up")
                shot_cd = 6
            else:
                hold(session, 1, "UP", reason=f"{label}_aim_up")
        elif abs(dx) > 18 and dy < -12 and abs(abs(dx) - abs(dy)) <= 28:
            d = "RIGHT" if dx > 0 else "LEFT"
            if shot_cd == 0:
                hold(session, 1, d, "R", "X", reason=f"{label}_freeze_diag")
                shot_cd = 6
            else:
                hold(session, 1, d, "R", reason=f"{label}_aim_diag")
        else:
            d = "RIGHT" if dx > 0 else "LEFT"
            hold(session, 1, d, "B", reason=f"{label}_track_baby")
    if not froze:
        raise TimeoutError(f"{label}: failed to freeze Baby Metroid: {session.state}")
    if _baby_killed(env):
        raise RuntimeError(f"{label}: CRITICAL — Baby Metroid killed (event 0x14 set)!")

    # 3. Baby is frozen solid for ~400 frames! Turn left and beam-sprint straight through the vines into
    #    Seaweed Room (0xDCFF) (~250-280f to door!), preserving max HP for Seaweed!
    if not session.state.facing_left:
        hold(session, 1, "LEFT", reason=f"{label}_turn_l")
    st = session.state
    door_tile = _tile_addr(6, 1, 64)
    vine_tile = _tile_addr(11, 5, 64)
    bb_spec = BeamSpec(
        room=ROOM_BIG_BOY,
        guide=(
            (st.samus_x, st.samus_y), (540, 187), (420, 165), (290, 165),
            (160, 187), (80, 187), (45, 145), (16, 139),
        ),
        chords=with_pumps(("-", "L", "L+B", "L+A", "L+A+B", "A", "R", "L+X", "L+B+X", "L+A+X", "L+A+B+X")),
        goal="door",
        goal_x=(-10, 32),
        goal_y=(95, 175),
        watch=((vine_tile, 0x1000), (door_tile, 0x1000), (0x0CCE, 1)),
        reward=(
            (vine_tile, 0x1000, 0, 150.0),
            (door_tile, 0x1000, 8, 100.0),
            (door_tile, 0x1000, 0, 200.0),
        ),
        chunk=3,
        width=240,
        per_cell=28,
        tube=115.0,
        speed_weight=16.0,
        energy_weight=2.0,
        max_frames=320,
        max_damage=130,
        smooth=False,
    )
    try:
        out = play_door_leg(session, (bb_spec,), ROOM_SEAWEED, label=f"{label}_beam_exit", settle_frames=_DOOR_SETTLE)
        if _baby_killed(env):
            raise RuntimeError(f"{label}: CRITICAL — Baby Metroid killed during exit!")
        return out
    except TimeoutError:
        pass

    # Fallback reactive sprint + vine blast if beam exit timed out.
    jump_held = False
    for f in range(750):
        st = session.state
        if st.room_id == ROOM_SEAWEED or st.door_transition:
            out = wait_ordinary_room(session, ROOM_SEAWEED, settle_frames=_DOOR_SETTLE, label=f"{label}_exit")
            if _baby_killed(env):
                raise RuntimeError(f"{label}: CRITICAL — Baby Metroid killed during exit!")
            return out
        if st.phase is GameplayPhase.DEATH_OR_GAME_OVER or (st.health <= 0 and st.reserve_health == 0):
            raise RuntimeError(f"{label}: Samus died during exit at ({st.samus_x},{st.samus_y})")
        if st.game_state != 8:
            hold(session, 1, reason=f"{label}_exit_ar")
            jump_held = False
            continue
        if st.vertical_direction == 0 and not st.facing_left:
            hold(session, 1, "LEFT", reason=f"{label}_exit_face")
            jump_held = False
            continue
        if st.samus_x <= 66:
            hold(session, 1, "LEFT", "A", *(("X",) if f % 6 == 0 else ()), reason=f"{label}_exit_door")
            jump_held = True
            continue
        if st.samus_x <= 165:
            if st.vertical_direction == 0 and st.movement_type == 21 and st.samus_x <= 110:
                hold(session, 3, "RIGHT", reason=f"{label}_vine_bk")
                hold(session, 2, "LEFT", "X", reason=f"{label}_vine_sh")
                continue
            hold(session, 1, "LEFT", "B", *(("X",) if f % 6 == 0 else ()), reason=f"{label}_exit_vines")
            jump_held = False
            continue
        if st.vertical_direction == 0 and st.movement_type == 21:
            hold(session, 3, "RIGHT", reason=f"{label}_unpin_r")
            hold(session, 3, "LEFT", "B", reason=f"{label}_unpin_run")
            hold(session, 8, "LEFT", "B", "A", reason=f"{label}_unpin_j")
            jump_held = True
            continue
        # Sprint on the floor (building Speed Booster!) with short 6f hops only over the r12 bumps (c36, c25, c17).
        bump_ahead = (595 <= st.samus_x <= 635) or (405 <= st.samus_x <= 445) or (275 <= st.samus_x <= 315)
        if st.vertical_direction == 0:
            jump = bump_ahead and (not jump_held)
        elif st.vertical_direction == 1:
            jump = st.samus_y > 164
        else:
            jump = False
        pump = (not jump) and st.vertical_direction == 0 and (f % 2 == 0)
        hold(
            session, 1, "LEFT", "B",
            *(("A",) if jump else ()),
            *(("L",) if pump else ()),
            reason=f"{label}_exit_sprint",
        )
        jump_held = jump
    raise TimeoutError(f"{label}: timed out exiting Big Boy: {session.state}")


def _sn_crystal_flash(
    session: ControllerSession, label: str, *, lay_hp: int = 92, wait_budget: int = 400
) -> bool:
    """Trigger a Clean Crystal Flash under HELL heat (refills max_health + max_reserve_health).

    In 20 E/s Tourian/LN, PB fuse (~160f) burns ~53 HP before CF checks E<=50, R==0,
    so laying at E in [66, 92] triggers CF cleanly with ~15-40 HP to spare.
    Returns True if CF succeeded, False if prerequisites were not met.
    """
    from super_metroid.routes.controller_common import ensure_morph, fast_select_weapon

    st = session.state
    if (
        st.reserve_health != 0
        or st.health < 36
        or st.missiles < 10
        or st.super_missiles < 10
        or st.power_bombs < 11
    ):
        return False
    env = session.env
    pb0 = int(session.state.power_bombs)
    if st.health <= lay_hp:
        # Low-HP fast path: morph + select PB in parallel (even mid-air!) and lay PB immediately on landing!
        for f in range(60):
            st = session.state
            if int(st.power_bombs) < pb0:
                break
            btns: list[str] = []
            if not is_morph(st.pose):
                if f % 2 == 0:
                    btns.append("DOWN")
            if st.selected_item != 3:
                if f % 2 == 0:
                    btns.append("SELECT")
            elif is_morph(st.pose) and st.vertical_direction == 0 and read_wram_u16(env, 0x0B2E) == 0:
                btns.append("X")
            hold(session, 1, *btns, reason=f"{label}_cf_fast_pb")
    else:
        for _ in range(120):
            st = session.state
            if (
                st.vertical_direction == 0
                and read_wram_u16(env, 0x0B2C) == 0
                and read_wram_u16(env, 0x0B2E) == 0
                and st.knockback_timer == 0
            ):
                break
            hold(session, 1, reason=f"{label}_cf_land")
        ensure_morph(session)
        fast_select_weapon(session, 3, label=f"{label}_cf_sel")
        # Scale wait budget for slower heat areas (e.g. 12 E/s Wrecked Ship = 5f/HP vs 20 E/s Tourian = 3f/HP).
        need_hp = max(0, int(session.state.health) - lay_hp)
        eff_budget = max(wait_budget, need_hp * 6 + 90)
        for _ in range(eff_budget):
            st = session.state
            if (
                st.health <= lay_hp
                and st.vertical_direction == 0
                and read_wram_u16(env, 0x0B2C) == 0
                and read_wram_u16(env, 0x0B2E) == 0
                and st.knockback_timer == 0
            ):
                break
            hold(session, 1, reason=f"{label}_cf_wait_hp")
        if int(session.state.health) > lay_hp + 4:
            unmorph(session)
            ensure_beam_ready(session, label=f"{label}_cf_abort_beam")
            return False
        for _ in range(12):
            if int(session.state.power_bombs) < pb0:
                break
            hold(session, 1, "X", reason=f"{label}_cf_pb")
            hold(session, 1, reason=f"{label}_cf_pb_w")
    cf_started = False
    for _ in range(760):
        st = session.state
        if st.phase is GameplayPhase.DEATH_OR_GAME_OVER or (st.health <= 0 and st.reserve_health == 0):
            raise RuntimeError(f"{label}: Samus died during Crystal Flash: {st}")
        if st.health > 200:
            cf_started = True
        if cf_started and st.reserve_health >= st.max_reserve_health and st.health >= st.max_health - 5:
            break
        hold(session, 1, "L", "R", "DOWN", "X", reason=f"{label}_cf")
    for _ in range(90):
        if session.state.pose in (0x1D, 0x1E, 0x1F, 0x41):
            break
        hold(session, 1, reason=f"{label}_cf_end")
    unmorph(session)
    ensure_beam_ready(session, label=f"{label}_cf_beam")
    return cf_started


def play_sn_seaweed_to_recharge(session: ControllerSession) -> SuperMetroidState:
    """Seaweed Room (0xDCFF -> 0xDD2E): optional Crystal Flash (when max_E<999 or critically low E), then drop to Recharge."""
    label = "sn_seaweed_to_recharge"
    _enter_tourian(session, ROOM_SEAWEED, label)
    if (
        session.state.reserve_health == 0
        and (session.state.max_health < 999 or session.state.health < 115)
        and session.state.health >= 58
    ):
        if _sn_crystal_flash(session, label, lay_hp=min(92, int(session.state.health))):
            print(
                f"[{label}] Crystal Flash -> E={session.state.health}/{session.state.max_health} "
                f"R={session.state.reserve_health}/{session.state.max_reserve_health} "
                f"M={session.state.missiles} S={session.state.super_missiles} PB={session.state.power_bombs}",
                flush=True,
            )
    st = session.state
    specs = tuple(
        replace(s, guide=((st.samus_x, st.samus_y),) + s.guide[1:], max_damage=160, energy_weight=2.0)
        for s in SEAWEED_DOWN
    )
    return play_door_leg(
        session, specs, ROOM_RECHARGE, label=label, settle_frames=_DOOR_SETTLE, ready=_runs_west,
    )


def _sn_use_station(
    session: ControllerSession, toward: str, done_fn, label: str, *, max_frames: int = 1200,
) -> None:
    """Dock into a Super Norfair recharge station, confirming/dismissing any dialog with B taps."""
    env = session.env
    for tick in range(max_frames):
        st = session.state
        if st.phase is GameplayPhase.DEATH_OR_GAME_OVER or (st.health <= 0 and st.reserve_health == 0):
            raise RuntimeError(f"{label}: Samus died at station: {st}")
        if st.game_state != 8:
            hold(session, 1, reason=f"{label}_auto_reserve")
            continue
        unlocked = read_wram_u16(env, 0x0A42) == 0xE695
        if done_fn(st) and unlocked:
            return
        if not unlocked:
            if tick % 4 in (0, 1):
                hold(session, 1, "B", reason=f"{label}_confirm")
            else:
                hold(session, 1, reason=f"{label}_wait")
        else:
            hold(session, 1, toward, reason=f"{label}_dock")
    raise TimeoutError(f"{label}: station did not finish: {session.state}")


def play_sn_tourian_recharge(session: ControllerSession) -> SuperMetroidState:
    """Tourian Recharge Room (0xDD2E -> 0xDCFF): refill Missiles (if low) + full Energy, exit east."""
    label = "sn_tourian_recharge"
    _enter_tourian(session, ROOM_RECHARGE, label)
    # 1. Refill Missiles at the east station (x~165) if below max (skip only if critically low HP with plenty of missiles).
    if session.state.missiles < session.state.max_missiles and not (
        session.state.health < 180 and session.state.reserve_health == 0 and session.state.missiles >= 45
    ):
        _sn_use_station(
            session, "LEFT", lambda s: s.missiles >= s.max_missiles, f"{label}_missiles",
        )
    # 2. Hop west over both stations onto the far side (x~72) and refill Energy to 100% max_health!
    st = session.state
    seat_spec = replace(
        STATION_ENERGY_SEAT,
        guide=((st.samus_x, st.samus_y), (150, 105), (100, 110), (58, 145), (72, 171)),
        max_damage=120,
        energy_weight=2.0,
    )
    play_beam(session, seat_spec, label=f"{label}_to_energy")
    _sn_use_station(
        session, "RIGHT", lambda s: s.health >= s.max_health, f"{label}_energy",
    )
    # 3. Hop back east over both stations and exit into Seaweed Room (0xDCFF).
    st = session.state
    exit_specs = tuple(
        replace(
            s,
            guide=((st.samus_x, st.samus_y),) + s.guide[1:],
            max_damage=120,
            energy_weight=2.0,
        )
        for s in RECHARGE_EXIT
    )
    return play_door_leg(
        session, exit_specs, ROOM_SEAWEED, label=f"{label}_exit",
        settle_frames=_DOOR_SETTLE, ready=_runs_east,
    )


def play_sn_seaweed_from_recharge_to_eye(session: ControllerSession) -> SuperMetroidState:
    """Seaweed Room (0xDCFF -> 0xDDC4) from Recharge hatch: sprint east, 1 Super on red hatch."""
    label = "sn_seaweed_from_recharge"
    _enter_tourian(session, ROOM_SEAWEED, label)
    st = session.state
    app_spec = replace(
        SEAWEED_APPROACH,
        guide=((st.samus_x, st.samus_y),) + SEAWEED_APPROACH.guide[1:],
        max_damage=160,
        energy_weight=2.0,
    )
    play_beam(session, app_spec, label=label)
    run, frames, cleared = race(session, _red_hatch_trial, list(_HATCH_RUNS), label=label)
    print(f"[{label}] {cleared}/{len(_HATCH_RUNS)} hatch runs pass -> {frames - 24}f", flush=True)
    _red_hatch(session, run)
    return session.state


def play_sn_seaweed_direct_to_eye(session: ControllerSession) -> SuperMetroidState:
    """Seaweed Room (0xDCFF -> 0xDDC4) direct from Big Boy hatch (skipping Recharge)."""
    label = "sn_seaweed_direct"
    _enter_tourian(session, ROOM_SEAWEED, label)
    st = session.state
    spec = replace(
        SEAWEED_PAST_RECHARGE,
        guide=((st.samus_x, st.samus_y),) + SEAWEED_PAST_RECHARGE.guide[1:],
        max_damage=180,
        energy_weight=2.0,
    )
    play_beam(session, spec, label=label)
    for frame in range(16):
        if session.state.pose not in _SEAWEED_UNMORPH_POSES:
            break
        hold(session, 1, *(("UP",) if frame % 2 == 0 else ()), reason=f"{label}_unmorph")
    run, frames, cleared = race(session, _red_hatch_trial, list(_HATCH_RUNS), label=label)
    print(f"[{label}] {cleared}/{len(_HATCH_RUNS)} hatch runs pass -> {frames - 24}f", flush=True)
    _red_hatch(session, run)
    return session.state


def play_sn_eye_door_to_rinka(session: ControllerSession) -> SuperMetroidState:
    """Eye Door Room (0xDDC4 -> 0xDDF3): HELL-safe fast approach, 1 Super on Gadora, enter Rinka."""
    label = "sn_eye_door"
    _enter_tourian(session, ROOM_EYE_DOOR, label, keep_selected=_ITEM_SUPER)
    if session.state.selected_item != _ITEM_SUPER:
        _select_running(session, _ITEM_SUPER, "RIGHT", label)

    if not _eye_mockball_approach(session, label):
        start = session.env.em.get_state()
        use_rom = env_rom_path(session.env)
        found = []
        for number, base_spec in enumerate(EYE_APPROACH, start=1):
            spec = replace(base_spec, max_damage=180, energy_weight=3.0, rom_path=use_rom)
            for hit in beam_search(
                start, spec, keep=1, rom_path=use_rom,
                log=lambda line, n=number: print(f"[{label}_{n}]{line}", flush=True),
            ):
                found.append((hit.frames, number, spec, hit.actions))
            if found and min(f[0] for f in found) <= 330:
                break
        if not found:
            raise TimeoutError(f"{label}: no way to the eye from {session.state}")
        _frames, _number, spec, actions = min(found, key=lambda f: f[:2])
        for action in smooth_actions(session.env, start, spec, actions):
            session.step(action, f"{label}_approach")

    shot, frames, cleared = race(session, _shoot_eye, list(_EYE_SHOTS), label=f"{label}_shot")
    print(f"[{label}] {cleared}/{len(_EYE_SHOTS)} shots kill the eye; cfg={shot} -> {frames}f", flush=True)
    _shoot_eye(session, shot)
    hold(session, 1, "Y", reason=f"{label}_beam")
    st = session.state
    ledge_spec = replace(
        EYE_LEDGE,
        guide=((st.samus_x, st.samus_y), (945, 110), (975, 139)),
        max_damage=120,
        energy_weight=2.0,
    )
    play_beam(session, ledge_spec, label=f"{label}_ledge")

    env_ex = session.env
    snap_ex = env_ex.em.get_state()
    best_ex: tuple[int, int, int] | None = None

    def _run_fast_eye_exit(sess: ControllerSession, stage_x: int, sh_phase: int) -> bool:
        started = False
        for k in range(140):
            st_cur = sess.state
            if st_cur.room_id == ROOM_RINKA or st_cur.door_transition:
                wait_ordinary_room(sess, ROOM_RINKA, settle_frames=_DOOR_SETTLE, label=f"{label}_exit")
                return _runs_east(RolloutSession(sess.env))
            inst = _plm(sess, _GADORA_BODY)
            if not started and inst in (None, _GADORA_FINAL):
                started = True
            if not started:
                btns: tuple[str, ...] = (
                    ("RIGHT", "B") if st_cur.samus_x < stage_x else (("LEFT",) if st_cur.samus_x > stage_x + 3 else ())
                )
                hold(sess, 1, *btns, reason=f"{label}_shell")
            else:
                sh = (k % 3 == sh_phase)
                pmp = (not sh) and st_cur.vertical_direction == 0 and (k % 2 == 1)
                hold(sess, 1, "RIGHT", "B", *(("X",) if sh else ("L",) if pmp else ()), reason=f"{label}_fast_exit")
        return False

    try:
        for sx_c in (968, 976, 982):
            for ph_c in (0, 1, 2):
                env_ex.em.set_state(snap_ex)
                env_ex.data.update_ram()
                rp = RolloutSession(env_ex)
                if _run_fast_eye_exit(rp, sx_c, ph_c):
                    cand = (rp.frame, sx_c, ph_c)
                    if best_ex is None or cand < best_ex:
                        best_ex = cand
    finally:
        env_ex.em.set_state(snap_ex)
        env_ex.data.update_ram()

    if best_ex is not None:
        _, sx_w, ph_w = best_ex
        started = False
        for k in range(140):
            st_cur = session.state
            if st_cur.room_id == ROOM_RINKA or st_cur.door_transition:
                return wait_ordinary_room(session, ROOM_RINKA, settle_frames=_DOOR_SETTLE, label=f"{label}_exit")
            inst = _plm(session, _GADORA_BODY)
            if not started and inst in (None, _GADORA_FINAL):
                started = True
            if not started:
                btns = (
                    ("RIGHT", "B") if st_cur.samus_x < sx_w else (("LEFT",) if st_cur.samus_x > sx_w + 3 else ())
                )
                hold(session, 1, *btns, reason=f"{label}_shell")
            else:
                sh = (k % 3 == ph_w)
                pmp = (not sh) and st_cur.vertical_direction == 0 and (k % 2 == 1)
                hold(session, 1, "RIGHT", "B", *(("X",) if sh else ("L",) if pmp else ()), reason=f"{label}_fast_exit")

    waited = 0
    while _plm(session, _GADORA_BODY) is not None:
        if waited >= 240:
            raise TimeoutError(f"{label}: Gadora body never cleared: {session.state}")
        hold(session, 1, reason=f"{label}_shell")
        waited += 1
    exit_spec = replace(EYE_EXIT, max_damage=120, energy_weight=2.0)
    return play_door_leg(
        session, (exit_spec,), ROOM_RINKA, label=f"{label}_exit",
        settle_frames=_DOOR_SETTLE, ready=_runs_east,
    )


def play_sn_rinka_shaft_to_mb(session: ControllerSession) -> SuperMetroidState:
    """Rinka Shaft (0xDDF3 -> 0xDD58): fast drop + 1-Super (or 5-Missile fallback) red door into Mother Brain."""
    from super_metroid.routes.controller_common import fast_select_weapon, read_room_tile_type

    require_room(session, ROOM_RINKA, "sn_rinka_shaft")
    if session.state.super_missiles >= 1:
        return play_rinka_shaft_direct(session)
    # 5-Missile fallback when entering Rinka Shaft with S == 0 (M >= 40 still clears MB1!).
    label = "sn_rinka_shaft_m5"
    env = session.env
    for _ in range(240):
        st = session.state
        if st.samus_y >= 640 and st.vertical_direction == 0:
            break
        tx = 56 if st.samus_y < 208 else (80 if st.samus_y < 515 else 60)
        d = ("RIGHT", "B") if st.samus_x < tx - 4 else (("LEFT", "B") if st.samus_x > tx + 4 else ())
        hold(session, 1, *d, reason=f"{label}_drop")
    fast_select_weapon(session, 1, label=f"{label}_sel_m")
    for _ in range(10):
        if read_room_tile_type(env, 38, 1) == 0:
            break
        hold(session, 2, "LEFT", "X", reason=f"{label}_fire_m")
        hold(session, 10, "LEFT", reason=f"{label}_wait_m")
    fast_select_weapon(session, 0, label=f"{label}_beam")
    return beam_door_exit(
        session, ROOM_MOTHER_BRAIN, "LEFT", label=label, shoot_y=(600, 668), keep_y=651,
        settle_frames=_DOOR_SETTLE, allowed_rooms=(ROOM_RINKA, ROOM_MOTHER_BRAIN),
    )


# ---------------------------------------------------------------------------
# Suitless Super Norfair Mother Brain (MB1 + MB2 + Rainbow + Baby + MB3)
# ---------------------------------------------------------------------------


def _sn_mb2_plan_kill(env: Any, hp_floor: int) -> tuple[int, int, tuple[np.ndarray, ...]] | None:
    """Plan MB2 kill shot aligned to Thinking ($A9:B605) keeping E > hp_floor for suitless Rainbow."""
    snap = env.em.get_state()
    best: tuple[int, int, tuple[np.ndarray, ...]] | None = None
    for wait in _MB2_KILL_WAITS:
        if best is not None and best[0] < 1000 and wait >= best[0]:
            break
        env.em.set_state(snap)
        ok = True
        for _ in range(wait):
            sx, sy, e, vd, pose, fc, _, _, _, _ = _read_mb2_fast(env)
            if e <= 0:
                ok = False
                break
            env.em.set_button_mask(_mb2_reactive_act(sx, sy, vd, pose, fc, _mb_active_projs(env)), 0)
            env.em.step()
        if not ok:
            continue
        _, _, _, vd, _, fc, charge, _, _, _ = _read_mb2_fast(env)
        if charge < 60:
            continue
        _, pat = _find_mb2_shot(env, vd, fc, wide=True)
        if pat is None:
            continue
        for action in pat:
            env.em.set_button_mask(action, 0)
            env.em.step()
        t = wait + len(pat)
        for _ in range(700):
            sx, sy, e, vd, pose, fc, _, mhp, _, _ = _read_mb2_fast(env)
            if e <= 0:
                break
            if mhp == 0 and _mb_u16(_mb_wram7e(env), _MB2_AI) == _MB2_AI_RAINBOW_CHARGE:
                r = _mb_u16(_mb_wram7e(env), 0x09D6)
                score = t + (1000 if (e + r) <= hp_floor else 0)
                if best is None or score < best[0]:
                    best = (score, wait, pat)
                break
            env.em.set_button_mask(_mb2_reactive_act(sx, sy, vd, pose, fc, _mb_active_projs(env)), 0)
            env.em.step()
            t += 1
    env.em.set_state(snap)
    return best


def _sn_mb2_stance_worker(
    args: tuple[bytes, str | None, int, int, int, int],
) -> tuple[int, int, int, int, int, int, int, int, list[np.ndarray]] | None:
    """Worker racing one MB2 fighting stance on the Super Norfair ROM."""
    import super_metroid.combat.mother_brain as mb_mod

    snap, rom_path, target_x, drop_x, dodge_frames, hp_floor = args
    env = make_search_env(rom_path=rom_path)
    try:
        env.em.set_state(snap)
        mb_mod._MB_TARGET_X = target_x
        rec = RecordingRolloutSession(env)
        if drop_x != 214:
            for _ in range(45):
                if abs(rec.state.samus_x - drop_x) <= 2:
                    break
                hold(rec, 1, "RIGHT" if rec.state.samus_x < drop_x else "LEFT", "X", reason="sn_mb2_stance")
        mb2_f, pre_e, dodges, shots = _play_sn_mb2_adaptive(
            rec, race_stances=False, dodge_frames=dodge_frames, hp_floor=hp_floor, rom_path=rom_path,
        )
        return (rec.frame, mb2_f, pre_e, dodges, shots, target_x, drop_x, dodge_frames, rec.actions)
    except Exception:
        return None
    finally:
        env.close()


def _play_sn_mb2_adaptive(
    session: ControllerSession,
    *,
    race_stances: bool = True,
    dodge_frames: int = _MB2_DODGE_COMMIT,
    hp_floor: int = _SN_MB_RAINBOW_FLOOR,
    rom_path: str | None = None,
) -> tuple[int, int, int, int]:
    """Suitless Super Norfair MB2 adaptive fighter (rom_path-safe, E+R > 601 Rainbow guard)."""
    live_env = session.env
    use_rom = rom_path or env_rom_path(live_env)
    f0 = session.frame
    mb2_entry_snap = live_env.em.get_state()

    if race_stances and not mp.current_process().daemon:
        cap = int(os.environ.get("RETRO_SM_MAX_JOBS", "6") or 6)
        n_jobs = min(cap, 6)
        if n_jobs >= 2:
            # Focused 4-stance set (1 wave of 4 workers -> ~110s total MB wall clock inside timeout 180).
            stances = (
                (206, 208, dodge_frames), (210, 212, dodge_frames),
                (208, 208, 8), (214, 214, dodge_frames),
            )
            jobs = [(mb2_entry_snap, use_rom, tx, dx, df, hp_floor) for tx, dx, df in stances]
            with mp.get_context("spawn").Pool(min(n_jobs, len(jobs))) as pool:
                candidates = [r for r in pool.map(_sn_mb2_stance_worker, jobs) if r is not None]
            if candidates:
                best_r = min(candidates, key=lambda r: r[0])
                tot_f, mb2_f, pre_e, dodges, shots, tx, dx, df, actions = best_r
                print(
                    f"[sn_mb2_race] {len(candidates)}/{len(jobs)} stances cleared; "
                    f"winner tx={tx} dx={dx} dodge={df}f mb2={mb2_f}f total={tot_f}f preE={pre_e} "
                    f"dodges={dodges} shots={shots}",
                    flush=True,
                )
                live_env.em.set_state(mb2_entry_snap)
                live_env.data.update_ram()
                for action in actions:
                    session.step(action, "sn_mb2")
                return mb2_f, pre_e, dodges, shots

    search_env = None if hasattr(live_env, "wram") else make_search_env(rom_path=use_rom)
    env = search_env if search_env is not None else live_env
    if search_env is not None:
        search_env.em.set_state(mb2_entry_snap)

    buf: list[np.ndarray] = []
    ckpts: list[tuple[int, bytes, int]] = []
    rewinds_at: set[int] = set()
    dodges = shots = shot_cd = check_cd = prev_n_projs = 0
    spent_opener_missiles = False
    last_e = _read_mb2_fast(env)[2]

    def _step_buf(action: np.ndarray) -> None:
        env.em.set_button_mask(action, 0)
        env.em.step()
        buf.append(action)

    try:
        for _ in range(12_000):
            sx, sy, cur_e, vdir, pose, face, charge, mhp, _, _ = _read_mb2_fast(env)
            cur_r = _mb_u16(_mb_wram7e(env), 0x09D6)
            eff_e = cur_e + cur_r
            if mhp == 0:
                break
            if cur_e <= 0 and cur_r <= 0:
                raise RuntimeError(f"sn_mb2: Samus died at ({sx},{sy})")
            if _mb_u16(_mb_wram7e(env), 0x0998) != 8:
                _step_buf(_mb_act())
                continue
            if cur_e < last_e:
                need_rewind = eff_e < hp_floor
                hit_loss = last_e - cur_e
                if need_rewind:
                    rewound = False
                    for idx_c, snap_c, e_c in reversed(ckpts):
                        age = len(buf) - idx_c
                        if not (30 <= age <= 220) or idx_c in rewinds_at or e_c < last_e:
                            continue
                        rewinds_at.add(idx_c)
                        best_ev: tuple[int, int] | None = None
                        for ev_i, ev_acts in enumerate(_MB2_REWIND_ACTS):
                            env.em.set_state(snap_c)
                            loss_ev, _, _, _, _ = _mb2_rollout_fast(env, ev_acts, horizon=len(ev_acts) + 35)
                            if best_ev is None or loss_ev < best_ev[0]:
                                best_ev = (loss_ev, ev_i)
                            if loss_ev == 0:
                                break
                        if best_ev is not None and best_ev[0] < hit_loss and (eff_e > 602 or e_c + cur_r - best_ev[0] > 602):
                            env.em.set_state(snap_c)
                            buf = buf[:idx_c]
                            ckpts = [c for c in ckpts if c[0] <= idx_c]
                            for action in _MB2_REWIND_ACTS[best_ev[1]]:
                                _step_buf(action)
                                if _read_mb2_fast(env)[7] == 0:
                                    break
                            last_e = _read_mb2_fast(env)[2]
                            check_cd = 0
                            dodges += 1
                            rewound = True
                            break
                        if age <= 85 and eff_e > 602:
                            break
                    if rewound:
                        continue
                last_e = cur_e

            if not ckpts or len(buf) - ckpts[-1][0] >= 25:
                ckpts.append((len(buf), env.em.get_state(), cur_e))
                if len(ckpts) > 12:
                    ckpts.pop(0)

            ai = _mb_u16(_mb_wram7e(env), _MB2_AI)
            if (
                not spent_opener_missiles
                and mhp == 17100
                and _mb_u16(_mb_wram7e(env), 0x09C6) >= 3
                and not _mb_active_projs(env)
            ):
                spent_opener_missiles = True
                _step_buf(_mb_act("SELECT", "R"))
                verified = 0
                for _ in range(55):
                    if verified >= 3 or _mb_u16(_mb_wram7e(env), 0x09C6) == 0 or _mb_active_projs(env):
                        break
                    if _mb_u16(_mb_wram7e(env), 0x09D2) != 1:
                        _step_buf(_mb_act("SELECT", "R"))
                        continue
                    if _mb_u16(_mb_wram7e(env), 0x0CCC) == 0 and _verify_standing_r_shot(
                        env, expect_glass=False, is_super=False,
                    ):
                        _step_buf(_mb_act("R", "X"))
                        verified += 1
                    else:
                        _step_buf(_mb_act("R"))
                _step_buf(_mb_act("Y", "R", "X"))
                continue

            vulnerable = (len(buf) >= 580 and ai in (0x8EAA, 0x8EF5, 0x8F14, 0x8F33)) or ai >= 0xB605
            if shot_cd > 0:
                shot_cd -= 1
            elif vulnerable and charge >= 60 and mhp <= 900:
                plan = _sn_mb2_plan_kill(env, hp_floor - 10)
                if plan is None:
                    _, pat = _find_mb2_shot(env, vdir, face, wide=True)
                    plan = (0, 0, pat) if pat is not None else None
                if plan is not None:
                    _, wait, pat = plan
                    for _ in range(wait):
                        sx, sy, _, vdir, pose, face, _, _, _, _ = _read_mb2_fast(env)
                        _step_buf(_mb2_reactive_act(sx, sy, vdir, pose, face, _mb_active_projs(env)))
                    for action in pat:
                        _step_buf(action)
                    shots += 1
                    shot_cd = 2
                    continue
                shot_cd = 3
            elif vulnerable and charge >= 60:
                _, pat = _find_mb2_shot(env, vdir, face, wide=True)
                if pat is not None:
                    for action in pat:
                        _step_buf(action)
                    shots += 1
                    shot_cd = 2
                    continue
                shot_cd = 3

            projs = _mb_active_projs(env)
            has_laser = any(pid in (0xCB75, 0xCB67) for pid, _, _ in projs)
            if len(projs) != prev_n_projs or has_laser:
                check_cd = 0
            prev_n_projs = len(projs)

            if projs and check_cd <= 0:
                snap = env.em.get_state()
                base_loss, _, _, _, _ = _mb2_rollout_fast(env, ())
                env.em.set_state(snap)
                # Suitless hits deal 2x damage (bombs -80/-160, rings -120, laser -400): dodge aggressively!
                if base_loss > 0 and (eff_e - base_loss < hp_floor or base_loss >= 40):
                    best: tuple[tuple[int, int, int, int, int, int], int] | None = None
                    for idx, m_acts in enumerate(_MB2_DODGE_ACTS):
                        loss, dealt, air, fx, chg1 = _mb2_rollout_fast(env, m_acts)
                        env.em.set_state(snap)
                        key = (loss, -dealt, -(chg1 >= 60), -chg1 // 10, air // 15, abs(fx - 216))
                        if best is None or key < best[0]:
                            best = (key, idx)
                        if loss == 0 and air == 0 and chg1 >= 60 and abs(fx - 216) <= 12:
                            break
                    if best is not None and best[0][0] < base_loss:
                        dodges += 1
                        commit = 2 if charge >= 55 else (dodge_frames if best[0][0] == 0 else 2)
                        for act in _MB2_DODGE_ACTS[best[1]][:commit]:
                            _step_buf(act)
                        check_cd = 0
                        continue
                else:
                    check_cd = 2
            else:
                check_cd = max(0, check_cd - 1)

            sx, sy, _, vdir, pose, face, _, _, _, _ = _read_mb2_fast(env)
            _step_buf(_mb2_reactive_act(sx, sy, vdir, pose, face, projs))
        else:
            if search_env is None:
                live_env.em.set_state(mb2_entry_snap)
                live_env.data.update_ram()
            raise TimeoutError(f"sn_mb2: timed out (hp={_mb_head_hp(env)})")
    finally:
        if search_env is not None:
            search_env.close()

    env = live_env
    env.em.set_state(mb2_entry_snap)
    env.data.update_ram()
    for action in buf:
        session.step(action, "sn_mb2")
    mb2_frames = session.frame - f0
    mb2_hp_pre = session.state.health + session.state.reserve_health
    print(f"[sn_mb2] defeated in {mb2_frames}f; pre-rainbow E+R={mb2_hp_pre} dodges={dodges} shots={shots}", flush=True)

    # Survive post-kill projectiles until Rainbow Beam kneel (pose 233).
    for f in range(1800):
        s = _mb_check_alive(session, "rainbow")
        if s.pose == MB_RAINBOW_KNEEL_POSE and s.game_state == 8:
            return mb2_frames, mb2_hp_pre, dodges, shots
        if f < 240:
            projs = _mb_active_projs(env)
            if projs:
                snap = env.em.get_state()
                base_loss, _, _, _, _ = _mb2_rollout_fast(env, (), horizon=60, stop_on_kill=False)
                env.em.set_state(snap)
                if base_loss > 0:
                    best_post: tuple[tuple[int, int], int] | None = None
                    for idx, m_acts in enumerate(_MB2_DODGE_ACTS):
                        loss, _, _, fx, _ = _mb2_rollout_fast(env, m_acts, horizon=60, stop_on_kill=False)
                        env.em.set_state(snap)
                        key = (loss, abs(fx - 220))
                        if best_post is None or key < best_post[0]:
                            best_post = (key, idx)
                        if loss == 0:
                            break
                    if best_post is not None and best_post[0][0] < base_loss:
                        for btns in _MB2_DODGE_SPECS[best_post[1]][:dodge_frames]:
                            hold(session, 1, *btns, reason="sn_mb_post_dodge")
                        continue
            if projs:
                sx, sy, _, vdir, pose, face, _, _, _, _ = _read_mb2_fast(env)
                session.step(_mb2_reactive_act(sx, sy, vdir, pose, face, projs), "sn_mb_post_react")
                continue
        steer = ("RIGHT",) if s.samus_x < 210 else ("LEFT",) if s.samus_x > 234 else ()
        hold(session, 1, *steer, reason="sn_mb_wait_rainbow")
    raise TimeoutError(f"sn_mb2: Rainbow kneel not reached: {session.state}")


def _play_sn_zeb_skip_to_mb_ledge(session: ControllerSession, *, rom_path: str | None) -> tuple[int, int]:
    """Super Norfair rom_path-safe Ice Zeb1 Skip + dual mid-air morph tunnels -> MB1 dry ledge (0 acid touch)."""
    f0 = session.frame
    play_zeb1_skip(session)
    zeb1_frames, zeb1_hp = session.frame - f0, session.state.health
    for f in range(180):
        s = _mb_check_alive(session, "to_plat1")
        if s.samus_x <= 725 and s.samus_y <= 145 and s.vertical_direction == 0:
            break
        want_a = s.samus_y > 142 and (
            (s.vertical_direction == 0 and f % 2 == 0)
            or (s.vertical_direction == 1 and s.samus_y > 105)
        )
        hold(session, 1, "LEFT", "B", *(("A",) if want_a else ()), reason="sn_mb_to_plat1")
    if not _mb_try_midair_morph_tunnel(session, edge_x=688, exit_x=616, tag="sn_tun1"):
        _mb_tunnel_bomb_fallback(session, wait_x=648, exit_x=616, tag="sn_tun1_fb")

    env = session.env
    p3_start = env.em.get_state()
    s0 = session.state
    p3_spec = BeamSpec(
        room=ROOM_MOTHER_BRAIN,
        guide=((s0.samus_x, s0.samus_y), (580, 140), (500, 130), (420, 120), (330, 139)),
        chords=with_pumps(("L+B", "L+B+A", "L", "L+A", "A", "R+B", "R+B+A", "R", "-")),
        goal_x=(304, 345),
        goal_y=(125, 145),
        goal_grounded=True,
        chunk=2,
        width=220,
        per_cell=35,
        tube=95.0,
        max_frames=170,
        max_damage=40,
        energy_weight=20.0,
        smooth=True,
        rom_path=rom_path,
    )
    p3_hits = beam_search(p3_start, p3_spec, keep=1, rom_path=rom_path)
    env.em.set_state(p3_start)
    env.data.update_ram()
    if p3_hits:
        for action in smooth_actions(env, p3_start, p3_spec, p3_hits[0].actions):
            session.step(action, "sn_mb_to_plat3_beam")
    else:
        fly_gates(
            session,
            [(560, 118), (440, 110), (332, 120)],
            label="sn_mb_to_plat3_fly",
            fall_speed=1,
            x_tol=14,
            allowed_rooms=(ROOM_MOTHER_BRAIN,),
        )
        for _ in range(90):
            s = _mb_check_alive(session, "to_plat3_land")
            if s.vertical_direction == 0 and 304 <= s.samus_x <= 345 and s.samus_y <= 145:
                break
            steer = ("LEFT",) if s.samus_x > 332 else (("RIGHT",) if s.samus_x < 312 else ())
            hold(session, 1, *steer, reason="sn_mb_plat3_land")
    if not _mb_try_midair_morph_tunnel(session, edge_x=304, exit_x=214, tag="sn_tun2", max_roll=46):
        if not _mb_try_midair_morph_tunnel(session, edge_x=304, exit_x=236, tag="sn_tun2_short"):
            _mb_tunnel_bomb_fallback(session, wait_x=264, exit_x=236, tag="sn_tun2_fb")
    _mb_align_dry_ledge(session, "sn_ledge")
    return zeb1_frames, zeb1_hp


def _play_sn_mb3_closeout(session: ControllerSession, *, rom_path: str | None) -> None:
    """Super Norfair rom_path-safe Baby Rescue + close-range lookahead Hyper Beam MB3 kill -> Escape 1.

    Preserves E >= 750/899 (plus R=200/200) out of Mother Brain so suitless 20 E/s
    Tourian Escape 1-4 clears cleanly to Crateria -> Gunship -> Credits!
    """
    from itertools import product

    from super_metroid.combat.mother_brain import (
        ADDR_ENEMY0_HP,
        ADDR_HEALTH,
        ADDR_HYPER_BEAM,
        ADDR_SAMUS_X,
        BABY_METROID_ENEMY_ID,
        ENEMY_ID_BASE,
        ENEMY_SLOT_SIZE,
        EVENT_MOTHER_BRAIN_DEFEATED,
        HYPER_BEAM_ACTIVE_MASK,
        ROOM_FIRST_ESCAPE,
        _mb_escape_step,
    )
    from super_metroid.ram import read_wram_u8

    env = session.env
    if session.state.room_id != ROOM_MOTHER_BRAIN:
        raise RuntimeError("sn_mb3_closeout: requires Mother Brain room")

    event_byte, event_bit = divmod(EVENT_MOTHER_BRAIN_DEFEATED, 8)

    def defeated() -> bool:
        return bool(read_wram_u8(env, ADDR_EVENT_FLAGS + event_byte) & (1 << event_bit))

    def step(*btns: str) -> None:
        hold(session, 1, *btns, reason="sn_mb3_closeout")
        if session.state.health <= 0 or session.state.phase is GameplayPhase.DEATH_OR_GAME_OVER:
            raise RuntimeError("sn_mb3_closeout: Samus died during closeout")

    if not defeated():
        for _ in range(8500):
            state = session.state
            if (
                bool(read_wram_u16(env, ADDR_HYPER_BEAM) & HYPER_BEAM_ACTIVE_MASK)
                and state.pose not in (0xE9, 0xEB)
                and all(
                    read_wram_u16(env, ENEMY_ID_BASE + slot * ENEMY_SLOT_SIZE)
                    != BABY_METROID_ENEMY_ID
                    for slot in range(16)
                )
            ):
                break
            step()
        else:
            raise TimeoutError("sn_mb3_closeout: timed out waiting for Hyper Beam")

        # Close-range lookahead Hyper Beam kill on the Super Norfair ROM (zero/low damage!).
        hp_address = ADDR_ENEMY0_HP + ENEMY_SLOT_SIZE
        search_env = None if hasattr(env, "wram") else make_search_env(rom_path=rom_path)
        senv = search_env if search_env is not None else env
        steer_specs: tuple[tuple[str, ...], ...] = ((), ("LEFT", "B"), ("RIGHT", "B"))
        jumps = (0, 12, 24)
        aims: tuple[tuple[str, ...], ...] = (("R",), ())
        delays = (0, 4, 10)
        horizon, home, health_weight = 38, 145, 4.0
        spent = 0
        hp = _mb_u16(_mb_wram7e(env), hp_address)
        try:
            while hp:
                if spent >= 2400:
                    raise TimeoutError("sn_mb3_closeout: Hyper Beam did not defeat MB3")
                snapshot = env.em.get_state()
                if search_env is not None:
                    search_env.em.set_state(snapshot)
                    snapshot = search_env.em.get_state()
                w0 = _mb_wram7e(senv)
                health = _mb_u16(w0, ADDR_HEALTH)
                cd0 = _mb_u16(w0, 0x0CCC)
                min_hp = max(1, health - 60) if health > 740 else max(1, health - 100)
                best = None
                for steer, jump, aim in product(steer_specs, jumps, aims):
                    s_steps = 10 if "B" in steer else 4
                    senv.em.set_state(snapshot)
                    limit = horizon if best is None or best[0][0] else min(horizon, best[1] + 1)
                    prefix: list[np.ndarray] = []
                    ckpts: list[tuple[int, bytes, list[np.ndarray]]] = []
                    fire_set = {cd0 + d for d in delays if cd0 + d < limit - 1}
                    for i in range(limit):
                        if i in fire_set:
                            ckpts.append((i, senv.em.get_state(), list(prefix)))
                        act = _mb_act(*(steer if i < s_steps else ()), *aim, *(("A",) if i < jump else ()))
                        prefix.append(act)
                        senv.em.set_button_mask(act, 0)
                        senv.em.step()
                    left_no = _mb_u16(_mb_wram7e(senv), ADDR_HEALTH)
                    if left_no >= min_hp:
                        sx_no = _mb_u16(_mb_wram7e(senv), ADDR_SAMUS_X)
                        rank_no = (1, limit + health_weight * (health - left_no) + 0.04 * abs(sx_no - home))
                        if best is None or rank_no < best[0]:
                            best = (rank_no, limit, prefix, 0)
                    for fi, csnap, pre in ckpts:
                        if best is not None and best[0][0] == 0 and fi >= best[1]:
                            break
                        senv.em.set_state(csnap)
                        cur_lim = horizon if best is None or best[0][0] else min(horizon, best[1] + 1)
                        tail: list[np.ndarray] = []
                        hit = 0
                        for i in range(fi, cur_lim):
                            act = _mb_act(
                                *(steer if i < s_steps else ()), *aim,
                                *(("A",) if i < jump else ()),
                                *(("X",) if i in (fi, fi + 1) else ()),
                            )
                            tail.append(act)
                            senv.em.set_button_mask(act, 0)
                            senv.em.step()
                            if _mb_u16(_mb_wram7e(senv), hp_address) < hp:
                                hit = i + 1
                                break
                        if not hit:
                            continue
                        wram = _mb_wram7e(senv)
                        left = _mb_u16(wram, ADDR_HEALTH)
                        if left < min_hp:
                            continue
                        sx_now = _mb_u16(wram, ADDR_SAMUS_X)
                        cost = hit + health_weight * (health - left) + 0.04 * abs(sx_now - home)
                        rank = (0, cost)
                        if best is None or rank < best[0]:
                            best = (rank, hit, pre + tail, hit)
                        if hit <= max(18, cd0 + 3) and left == health and abs(sx_now - home) <= 40:
                            break
                    if best is not None and best[3] and best[1] <= max(18, cd0 + 3) and best[0][1] < best[1] + 2:
                        break
                if search_env is None:
                    env.em.set_state(snapshot)
                    env.data.update_ram()
                if best is None:
                    step("R", *(("X",) if spent % 3 == 0 else ()))
                    spent += 1
                else:
                    for action in best[2][: best[1] if best[3] else 6]:
                        session.step(action, "sn_mb3_hyper")
                        spent += 1
                        if session.state.health <= 0 or session.state.phase is GameplayPhase.DEATH_OR_GAME_OVER:
                            raise RuntimeError("sn_mb3_closeout: Samus died during MB3 hyper")
                        if _mb_u16(_mb_wram7e(env), hp_address) == 0:
                            break
                hp = _mb_u16(_mb_wram7e(env), hp_address)
        finally:
            if search_env is not None:
                search_env.close()

        fall_frames, jump_held = 0, False
        for frame in range(1800):
            if defeated():
                break
            state = session.state
            if state.phase is not GameplayPhase.ORDINARY_GAMEPLAY or frame < 20:
                step()
                continue
            fall_frames, jump_held = _mb_escape_step(state, step, frame, fall_frames, jump_held, prepos=True)
        else:
            raise TimeoutError("sn_mb3_closeout: escape did not start")

    fall_frames, jump_held = 0, False
    for frame in range(1200):
        state = session.state
        if state.room_id == ROOM_FIRST_ESCAPE and state.phase is GameplayPhase.ORDINARY_GAMEPLAY:
            return
        if state.phase is not GameplayPhase.ORDINARY_GAMEPLAY:
            step()
            continue
        fall_frames, jump_held = _mb_escape_step(state, step, frame, fall_frames, jump_held, prepos=False)
    raise TimeoutError("sn_mb3_closeout: did not reach Escape 1 (0xDE4D)")


def play_sn_mother_brain(session: ControllerSession) -> SuperMetroidState:
    """Mother Brain (0xDD58 -> 0xDE4D): suitless HELL Zeb Skip + MB1 + MB2 + Baby Rescue + MB3."""
    label = "sn_mother_brain"
    s = session.state
    if s.room_id != ROOM_MOTHER_BRAIN or s.health <= 0 or s.game_state != 8:
        raise RuntimeError(f"{label}: invalid entry state {s}")
    if (s.equipped_items & _SN_MB_REQ_ITEMS) != _SN_MB_REQ_ITEMS:
        raise RuntimeError(f"{label}: missing items 0x{_SN_MB_REQ_ITEMS:04X}, have 0x{s.equipped_items:04X}")
    if (s.equipped_beams & _SN_MB_REQ_BEAMS) != _SN_MB_REQ_BEAMS:
        raise RuntimeError(f"{label}: missing beams 0x{_SN_MB_REQ_BEAMS:04X}, have 0x{s.equipped_beams:04X}")
    if _baby_killed(session.env):
        raise RuntimeError(f"{label}: Baby Metroid was killed (event 0x14 set); Baby Rescue will not trigger!")
    if s.health + s.reserve_health < _SN_MB_MIN_TOTAL_HP:
        raise RuntimeError(
            f"{label}: insufficient suitless Rainbow survival HP: E={s.health}+R={s.reserve_health} < {_SN_MB_MIN_TOTAL_HP}"
        )

    use_rom = env_rom_path(session.env)
    f0 = session.frame
    _play_sn_zeb_skip_to_mb_ledge(session, rom_path=use_rom)
    # Mother Brain's room (0xDD58) has 0.0 E/s heat! Transfer Reserve into E AFTER Zeb Skip
    # (preserving exact natural entry Rinka timing for Zeb1 Skip!) so MB1/MB2/Rainbow run with +200 HP cushion.
    if session.state.health < 660 and session.state.reserve_health >= 50:
        from super_metroid.routes.super_norfair_rbo.wrecked_ship import _sn_manual_reserve_refill

        _sn_manual_reserve_refill(session, label)
        print(
            f"[{label}] post-zeb manual reserve transfer -> E={session.state.health}/{session.state.max_health} "
            f"R={session.state.reserve_health}",
            flush=True,
        )
    f_stage1 = session.frame - f0
    play_mb1_standing_r(session)
    f_mb1 = session.frame - f0 - f_stage1
    mb2_f, pre_e, dodges, shots = _play_sn_mb2_adaptive(session)
    f_rainbow = session.frame - f0
    _play_sn_mb3_closeout(session, rom_path=use_rom)
    total_f = session.frame - f0
    print(
        f"[{label}] stage1={f_stage1}f mb1={f_mb1}f mb2={mb2_f}f "
        f"rainbow={f_rainbow - f_stage1 - f_mb1 - mb2_f}f mb3={total_f - f_rainbow}f "
        f"total={total_f}f preRainbow={pre_e} E={session.state.health}/{session.state.max_health}",
        flush=True,
    )
    return session.state


# ---------------------------------------------------------------------------
# Act 7: Crateria Kihunter -> Warehouse -> Kraid Boss #4 (skip 0xA6E2!) ->
#        Red Tower -> Crateria -> Landing Site Gunship Refill -> Statues
# ---------------------------------------------------------------------------

_ACT7_WEST = with_pumps((
    "-", "L", "L+B", "L+A", "L+A+B", "A", "R", "R+A", "D",
    "L+X", "L+A+X", "L+B+X", "L+A+B+X", "X",
))
_ACT7_EAST = with_pumps((
    "-", "R", "R+B", "R+A", "R+A+B", "A", "L", "L+A", "D",
    "R+X", "R+A+X", "R+B+X", "R+A+B+X", "X",
))


def _sn_kihunter_gunship_dip(session: ControllerSession, label: str) -> None:
    """Emergency Crateria Gunship 100% E/R/M/S/PB dip from Crateria Kihunter (0x948C) -> back to 0x948C."""
    from super_metroid.routes.controller_common import run_corridor_to_door
    from super_metroid.routes.rooms.room_ids import ROOM_CRATERIA_KIHUNTER, ROOM_LANDING_SITE

    ROOM_CRATERIA_TUBE = 0x95D4
    ensure_beam_ready(session, label=f"{label}_gd_beam")
    # 1. Cross Crateria Kihunter west to Crateria Tube (0x95D4).
    w_kh = read_wram_u16(session.env, 0x07A5)
    dcap_kh = 0x10002 + 2 * (6 * w_kh + 1)
    st = session.state
    spec_w = BeamSpec(
        room=ROOM_CRATERIA_KIHUNTER,
        guide=((st.samus_x, st.samus_y), (550, 155), (376, 160), (200, 145), (48, 139), (16, 139)),
        chords=("-", "L", "R", "A", "L+A", "L+B", "L+B+A", "L+X", "L+B+X", "L+A+X", "L+B+A+X"),
        goal="door",
        goal_x=(-10, 40),
        goal_y=(96, 172),
        watch=((dcap_kh, 0x1000),),
        reward=((dcap_kh, 0x1000, 8, 80.0), (dcap_kh, 0x1000, 0, 160.0)),
        chunk=3,
        width=180,
        per_cell=20,
        tube=140.0,
        speed_weight=12.0,
        energy_weight=6.0,
        max_frames=360,
        max_damage=60,
    )
    play_door_leg(session, (spec_w,), ROOM_CRATERIA_TUBE, label=f"{label}_gd_kih_w", keep=4, settle_frames=_DOOR_SETTLE)
    # 2. Sprint west through Crateria Tube -> Landing Site (0x91F8) and dock for 100% Gunship refill!
    play_sn_crateria_tube_to_landing(session)
    _sn_gunship_dock_and_refill(session, f"{label}_gd_ship")
    # 3. Sprint east from Landing Site -> Crateria Tube (0x95D4) -> Crateria Kihunter (0x948C).
    from super_metroid.routes.controller_common import ensure_morph, fast_select_weapon, read_room_tile_type

    for _ in range(360):
        if session.state.samus_x >= 2220:
            break
        hold(session, 1, "RIGHT", "B", reason=f"{label}_gd_ls_run")
    # Landing Site -> Crateria Tube door (r70 c142): handle Yellow (PB), Green/Red (Super), or Blue (Beam).
    door_plms = [p for p in snapshot_plms(session.env.get_ram()) if p["bx"] == 142 and p["by"] == 70]
    if door_plms and 0xC85A <= door_plms[0]["id"] <= 0xC86C:
        ensure_morph(session)
        fast_select_weapon(session, 3, label=f"{label}_gd_ls_pb_sel")
        pb0 = int(session.state.power_bombs)
        for _ in range(10):
            if int(session.state.power_bombs) < pb0:
                break
            hold(session, 2, "X", reason=f"{label}_gd_ls_pb")
            hold(session, 2, reason=f"{label}_gd_ls_pb_w")
        fast_select_weapon(session, 0, label=f"{label}_gd_ls_beam")
        for _ in range(190):
            if read_room_tile_type(session.env, 70, 142) == 0:
                break
            hold(session, 1, reason=f"{label}_gd_ls_pb_wait")
        unmorph(session)
        ensure_beam_ready(session, label=f"{label}_gd_ls_rebeam")
    elif door_plms and 0xC872 <= door_plms[0]["id"] <= 0xC89C:
        fast_select_weapon(session, 2, label=f"{label}_gd_ls_s_sel")
        for _ in range(3):
            st = session.state
            if st.room_id == ROOM_CRATERIA_TUBE or st.door_transition or read_room_tile_type(session.env, 70, 142) == 0:
                break
            hold(session, 2, "RIGHT", "X", reason=f"{label}_gd_ls_s")
            for _ in range(16):
                st = session.state
                if st.room_id == ROOM_CRATERIA_TUBE or st.door_transition or read_room_tile_type(session.env, 70, 142) == 0:
                    break
                hold(session, 1, "RIGHT", reason=f"{label}_gd_ls_sw")
        if session.state.room_id == ROOM_LANDING_SITE and not session.state.door_transition:
            ensure_beam_ready(session, label=f"{label}_gd_ls_s_beam")
            for _ in range(45):
                st = session.state
                if st.room_id == ROOM_CRATERIA_TUBE or st.door_transition or read_room_tile_type(session.env, 70, 142) == 0:
                    break
                hold(session, 1, reason=f"{label}_gd_ls_s_wait")
    if session.state.room_id == ROOM_CRATERIA_TUBE or session.state.door_transition:
        wait_ordinary_room(session, ROOM_CRATERIA_TUBE, settle_frames=_DOOR_SETTLE, label=f"{label}_gd_ls_e")
        ensure_beam_ready(session, label=f"{label}_gd_tube_beam")
    else:
        beam_door_exit(
            session, ROOM_CRATERIA_TUBE, "RIGHT", label=f"{label}_gd_ls_e",
            shoot_y=(1110, 1185), keep_y=1155, settle_frames=_DOOR_SETTLE,
            allowed_rooms=(ROOM_LANDING_SITE, ROOM_CRATERIA_TUBE),
        )
    beam_door_exit(
        session, ROOM_CRATERIA_KIHUNTER, "RIGHT", label=f"{label}_gd_tube_e",
        shoot_y=(95, 165), keep_y=136, settle_frames=_DOOR_SETTLE,
        allowed_rooms=(ROOM_CRATERIA_TUBE, ROOM_CRATERIA_KIHUNTER),
    )
    print(
        f"[{label}] emergency Gunship dip complete -> E={session.state.health}/{session.state.max_health} "
        f"R={session.state.reserve_health} M={session.state.missiles} S={session.state.super_missiles} "
        f"PB={session.state.power_bombs}",
        flush=True,
    )


def play_sn_kihunter_to_red_elevator(session: ControllerSession) -> SuperMetroidState:
    """Crateria Kihunter (0x948C -> 0x962A): HELL-safe shaft break, PB yellow hatch, drop to Red Elev."""
    from super_metroid.routes.rooms.room_ids import ROOM_CRATERIA_KIHUNTER, ROOM_RED_BRINSTAR_ELEVATOR
    from super_metroid.routes.rooms.wrecked_ship.ocean_return import (
        KIHUNTER_DESCENT,
        KIHUNTER_HATCH,
        KIHUNTER_TO_SHAFT,
        _ITEM_POWER_BOMB,
        _lay_power_bomb,
        _select_running as _ws_select_running,
    )

    label = "sn_kihunter_to_red_elev"
    require_room(session, ROOM_CRATERIA_KIHUNTER, label)
    st = session.state
    if st.selected_item != 0:
        hold(session, 1, "Y", reason=f"{label}_beam")
    dipped = False
    if st.health + st.reserve_health < 220 or st.super_missiles < 3 or st.power_bombs < 3:
        _sn_kihunter_gunship_dip(session, label)
        dipped = True
    else:
        _sn_reserve_guard(session, label, floor=160)
    st = session.state
    if dipped:
        # Re-entered 0x948C from Crateria Tube on the WEST side (x~40): cross east to the shaft and drop in.
        s1 = replace(
            KIHUNTER_TO_SHAFT,
            guide=((st.samus_x, st.samus_y), (180, 145), (320, 155), (384, 160), (376, 230), (376, 290)),
            chords=("-", "R", "R+B", "R+A", "R+A+B", "A", "L", "L+A", "D", "R+X", "R+A+X", "R+B+X", "X", "D+X", "A+D+X", "R+A+D+X"),
            tube=100.0,
            max_damage=40,
            energy_weight=3.0,
        )
    else:
        s1 = replace(
            KIHUNTER_TO_SHAFT,
            guide=((st.samus_x, st.samus_y),) + KIHUNTER_TO_SHAFT.guide[1:],
            max_damage=40,
            energy_weight=3.0,
        )
    play_beam(session, s1, label=f"{label}_shaft")
    has_yellow_hatch = any(
        0xC85A <= p["id"] <= 0xC86C and p["by"] >= 40
        for p in snapshot_plms(session.env.get_ram())
    )
    if has_yellow_hatch:
        _ws_select_running(session, _ITEM_POWER_BOMB, "LEFT", f"{label}_sel_pb")
        st = session.state
        s2 = replace(
            KIHUNTER_DESCENT,
            guide=((st.samus_x, st.samus_y),) + KIHUNTER_DESCENT.guide[1:],
            max_damage=40,
            energy_weight=3.0,
        )
        play_beam(session, s2, label=f"{label}_desc")
        _lay_power_bomb(session, f"{label}_pb")
        if session.state.selected_item != 0:
            hold(session, 1, "Y", reason=f"{label}_cancel_pb")
        st = session.state
        s3 = replace(
            KIHUNTER_HATCH,
            guide=((st.samus_x, st.samus_y),) + KIHUNTER_HATCH.guide[1:],
            max_damage=40,
            energy_weight=3.0,
        )
        play_beam(session, s3, label=f"{label}_hatch")
    else:
        # Hatch already opened to Blue earlier in the run (e.g. stockup s19): drop to floor (x~376, y~711),
        # open the Blue floor hatch with 1 Morph Bomb (or DOWN+X beam), and drop straight into 0x962A!
        from super_metroid.routes.controller_common import ensure_morph

        st = session.state
        s2 = replace(
            KIHUNTER_DESCENT,
            guide=((st.samus_x, st.samus_y),) + KIHUNTER_DESCENT.guide[1:],
            max_damage=40,
            energy_weight=3.0,
        )
        play_beam(session, s2, label=f"{label}_desc_blue")
        for _ in range(200):
            st = session.state
            if st.room_id == ROOM_RED_BRINSTAR_ELEVATOR or st.door_transition:
                return wait_ordinary_room(session, ROOM_RED_BRINSTAR_ELEVATOR, settle_frames=_DOOR_SETTLE, label=label)
            if st.samus_y >= 696 and st.vertical_direction == 0:
                break
            tx = 352 if st.samus_y < 670 else 376
            d = "RIGHT" if st.samus_x < tx - 4 else ("LEFT" if st.samus_x > tx + 4 else None)
            if is_morph(st.pose):
                hold(session, 1, *((d,) if d else ()), reason=f"{label}_blue_land")
            else:
                hold(session, 1, *((d, "B") if d else ()), reason=f"{label}_blue_land")
        if is_morph(session.state.pose):
            unmorph(session)
        ensure_beam_ready(session, label=f"{label}_blue_beam")
        for f in range(240):
            st = session.state
            if st.room_id == ROOM_RED_BRINSTAR_ELEVATOR or st.door_transition:
                return wait_ordinary_room(session, ROOM_RED_BRINSTAR_ELEVATOR, settle_frames=_DOOR_SETTLE, label=label)
            if abs(st.samus_x - 376) > 8 and st.vertical_direction == 0:
                hold(session, 1, "RIGHT" if st.samus_x < 376 else "LEFT", reason=f"{label}_blue_align")
            elif st.vertical_direction == 0:
                hold(session, 6, "A", reason=f"{label}_blue_hop")
            else:
                steer = ("RIGHT",) if st.samus_x < 372 else (("LEFT",) if st.samus_x > 380 else ())
                hold(session, 1, *steer, "DOWN", *(("X",) if f % 3 == 0 else ()), reason=f"{label}_blue_down")
        raise TimeoutError(f"{label}: failed Blue floor hatch to 0x962A: {session.state}")
    return wait_ordinary_room(session, ROOM_RED_BRINSTAR_ELEVATOR, settle_frames=_DOOR_SETTLE, label=label)


def play_sn_red_elevator_to_caterpillar(session: ControllerSession) -> SuperMetroidState:
    """Red Brinstar Elevator (0x962A -> 0xA322): rom_path-safe drop onto pad and ride down."""
    from super_metroid.routes.controller_common import MORPH_POSES
    from super_metroid.routes.rooms.room_ids import ROOM_CATERPILLAR, ROOM_RED_BRINSTAR_ELEVATOR
    from super_metroid.routes.rooms.wrecked_ship.ocean_return import ELEVATOR_PAD, ELEVATOR_PAD_FAST, _ride_down

    label = "sn_red_elev_to_caterpillar"
    require_room(session, ROOM_RED_BRINSTAR_ELEVATOR, label)
    for f in range(24):
        if session.state.pose not in MORPH_POSES:
            break
        hold(session, 1, *(("UP",) if f % 4 < 2 else ()), reason=f"{label}_unmorph")
    here = (session.state.samus_x, session.state.samus_y)
    try:
        spec = replace(
            ELEVATOR_PAD_FAST[0],
            guide=(here, *ELEVATOR_PAD_FAST[0].guide[1:]),
            max_damage=20,
            energy_weight=2.0,
        )
        play_beam(session, spec, label=f"{label}_fast")
        return _ride_down(session, ROOM_CATERPILLAR, label, fast=True)
    except TimeoutError:
        spec = replace(ELEVATOR_PAD, guide=(here, *ELEVATOR_PAD.guide[1:]), max_damage=30, energy_weight=2.0)
        play_beam(session, spec, label=f"{label}_pad")
        return _ride_down(session, ROOM_CATERPILLAR, label)


def play_sn_caterpillar_to_hellway(session: ControllerSession) -> SuperMetroidState:
    """Caterpillar Room (0xA322 -> 0xA2F7): ride elevator down (pose=0 safe!), drop + PB/blue door to Hellway."""
    from super_metroid.routes.rooms.room_ids import ROOM_CATERPILLAR
    from super_metroid.routes.rooms.wrecked_ship.ocean_return import play_caterpillar_to_hellway

    label = "sn_caterpillar_to_hellway"
    require_room(session, ROOM_CATERPILLAR, label)
    _sn_reserve_guard(session, label, floor=140)
    for _ in range(900):
        st = session.state
        if 645 <= st.samus_y <= 700 and st.pose != 0:
            break
        if 640 <= st.samus_y <= 700:
            hold(session, 1, "LEFT", "B", reason=f"{label}_elev_preload")
        else:
            hold(session, 1, reason=f"{label}_elev_ride")
    else:
        raise TimeoutError(f"{label}: Caterpillar elevator never settled: {session.state}")
    return play_caterpillar_to_hellway(session, grab_super=False, min_exit_supers=0)


def play_sn_hellway_to_red_tower(session: ControllerSession) -> SuperMetroidState:
    """Hellway (0xA2F7 -> 0xA253): HELL-safe fast west crossing to Red Tower."""
    from super_metroid.routes.rooms.hellway import play_hellway_west

    _sn_reserve_guard(session, "sn_hellway_to_red_tower", floor=160)
    min_hp = max(15, min(40, int(session.state.health) - 35))
    return play_hellway_west(session, max_dboosts=2, min_exit_hp=min_hp)


def _sn_red_tower_sloaters_dip(session: ControllerSession, label: str) -> None:
    """Dip from Red Tower bottom floor (y~2443) into Sloaters Energy Recharge (0xA618) and return to 0xA253."""
    from super_metroid.routes.controller_common import (
        beam_door_exit,
        check_alive_and_room,
        fast_select_weapon,
        read_room_tile_type,
    )
    from super_metroid.routes.rooms.rooms import ROOM_RED_TOWER

    ROOM_SLOATERS = 0xA618
    env = session.env
    ensure_beam_ready(session, label=f"{label}_sl_beam")
    # Enter Sloaters bottom-left door (already blue after Act 2/3a; fallback 1 Super if still green).
    used_super = False
    for f in range(200):
        st = check_alive_and_room(session, (ROOM_RED_TOWER, ROOM_SLOATERS), label=label)
        if st.room_id == ROOM_SLOATERS or st.game_state != 8 or st.door_transition:
            break
        if f == 55 and not used_super and st.samus_x <= 60 and read_room_tile_type(env, 150, 1) != 0 and st.super_missiles >= 1:
            used_super = True
            fast_select_weapon(session, 2, label=f"{label}_sl_s")
            hold(session, 2, "LEFT", "X", reason=f"{label}_sl_fire_s")
            fast_select_weapon(session, 0, label=f"{label}_sl_b")
            continue
        shoot = st.samus_x <= 148 and (f % 6 == 0)
        pump = st.samus_x > 148 and (f % 2 == 0)
        hold(
            session, 1, "LEFT", "B",
            *(("X",) if shoot else ("L",) if pump else ()),
            reason=f"{label}_to_sloaters",
        )
    else:
        raise TimeoutError(f"{label}: failed to enter Sloaters 0xA618: {session.state}")
    wait_ordinary_room(session, ROOM_SLOATERS, settle_frames=260, label=f"{label}_sl_in")
    ensure_beam_ready(session, label=f"{label}_sl_in_b")

    # Sprint onto Energy Recharge pod (x <= 100) and recharge to 100% max_health (B-dismiss dialog!).
    for _ in range(120):
        if session.state.samus_x <= 100 and session.state.vertical_direction == 0:
            break
        hold(session, 1, "LEFT", "B", reason=f"{label}_sl_pod")
    refilled = False
    for t in range(1400):
        st = session.state
        if st.phase is GameplayPhase.DEATH_OR_GAME_OVER or (st.health <= 0 and st.reserve_health == 0):
            raise RuntimeError(f"{label}: Samus died at Sloaters pod: {st}")
        if st.game_state != 8:
            hold(session, 1, reason=f"{label}_sl_ar")
            continue
        a42 = read_wram_u16(env, 0x0A42)
        if int(st.health) >= int(st.max_health):
            refilled = True
        if refilled and a42 == 0xE695:
            break
        if refilled:
            hold(session, 1, *(("B",) if t % 2 == 0 else ()), reason=f"{label}_sl_dismiss")
        else:
            hold(session, 1, "LEFT" if st.samus_x > 96 else "X", reason=f"{label}_sl_charge")
    else:
        raise TimeoutError(f"{label}: Sloaters recharge timed out: {session.state}")

    # Sprint right, hop onto east door ledge, and return to Red Tower (0xA253).
    for _ in range(90):
        if session.state.samus_x >= 148:
            break
        hold(session, 1, "RIGHT", "B", reason=f"{label}_sl_ledge")
    hold(session, 13, "RIGHT", "B", "A", reason=f"{label}_sl_hop")
    beam_door_exit(
        session, ROOM_RED_TOWER, "RIGHT", label=f"{label}_sl_ret",
        shoot_y=(96, 156), keep_y=139, settle_frames=260,
        allowed_rooms=(ROOM_SLOATERS, ROOM_RED_TOWER),
    )


def play_sn_red_tower_to_bat(session: ControllerSession) -> SuperMetroidState:
    """Red Tower (0xA253 -> 0xA3DD): fast Hellway drop + Sloaters 100% E refill (~450f!) -> Bat Room."""
    from super_metroid.routes.controller_common import (
        beam_door_exit,
        check_alive_and_room,
        moonwalk_steer,
        read_room_tile_type,
    )
    from super_metroid.routes.rooms.rooms import ROOM_BAT, ROOM_RED_TOWER

    label = "sn_red_tower_to_bat"
    env = session.env
    require_room(session, ROOM_RED_TOWER, label)
    _sn_reserve_guard(session, label, floor=180)
    if is_morph(session.state.pose):
        unmorph(session)
    ensure_beam_ready(session, label=label)
    _u16 = lambda ram, a: int(ram[a]) | (int(ram[a + 1]) << 8)

    # 1. Open r10 c7..8 shot blocks and drop to Geega ledge (y=1387) dodging Rippers.
    for f in range(260):
        st = check_alive_and_room(session, (ROOM_RED_TOWER,), label=label)
        if st.samus_y >= 170:
            break
        closed = read_room_tile_type(env, 10, 7) != 0 or read_room_tile_type(env, 10, 8) != 0
        if not closed or (abs(st.samus_x - 128) > 6 and st.vertical_direction == 0):
            hold(session, 1, *moonwalk_steer(st, 128, tol=4, dash=True), reason=f"{label}_r10")
        else:
            hold(
                session, 1,
                *(("A",) if st.vertical_direction == 0 else ("DOWN", *(("X",) if f % 4 == 0 else ()))),
                reason=f"{label}_r10s",
            )
    else:
        raise TimeoutError(f"{label}: stalled at r10: {session.state}")

    for _ in range(460):
        st = check_alive_and_room(session, (ROOM_RED_TOWER,), label=label)
        if 1375 <= st.samus_y <= 1395 and st.vertical_direction == 0 and st.samus_x >= 180:
            break
        y, tx = st.samus_y, 128
        if y < 560:
            ram = env.get_ram()
            for slot in range(16):
                b = 0x0F78 + slot * 0x40
                if _u16(ram, b) == 0xD47F and -8 <= (_u16(ram, b + 6) - y) <= 80 and abs(_u16(ram, b + 2) - st.samus_x) <= 36:
                    tx = 160 if _u16(ram, b + 2) <= 128 else 96
                    break
        else:
            tx = 140 if y < 605 else 96 if y < 745 else 160 if y < 890 else 112 if y < 1035 else 216 if y < 1200 else 144 if y < 1295 else 192
        hold(session, 1, *moonwalk_steer(st, tx, tol=4, dash=True), reason=f"{label}_drop")
    else:
        raise TimeoutError(f"{label}: missed Geega ledge: {session.state}")

    # 2. Drop to r102 mid-floor, break r102..105 shot blocks, drop to bottom floor (y=2443).
    for _ in range(300):
        st = check_alive_and_room(session, (ROOM_RED_TOWER,), label=label)
        if st.samus_y >= 1605 and st.vertical_direction == 0:
            break
        hold(
            session, 1,
            *moonwalk_steer(st, 72 if st.samus_y < 1440 else (128 if st.samus_y < 1570 else 152), tol=4, dash=True),
            reason=f"{label}_mid",
        )
    else:
        raise TimeoutError(f"{label}: mid-floor stalled: {session.state}")
    for f in range(220):
        st = check_alive_and_room(session, (ROOM_RED_TOWER,), label=label)
        if st.samus_y >= 1705:
            break
        if not (148 <= st.samus_x <= 160) and st.vertical_direction == 0:
            hold(session, 1, *moonwalk_steer(st, 154, tol=3, dash=False), reason=f"{label}_salign")
        elif st.vertical_direction == 0:
            hold(session, 10, "A", reason=f"{label}_shop")
        else:
            hold(
                session, 1,
                *(("LEFT",) if st.samus_x > 158 else (("RIGHT",) if st.samus_x < 148 else ())),
                "DOWN", *(("X",) if f % 3 == 0 else ()),
                reason=f"{label}_sdown",
            )
    else:
        raise TimeoutError(f"{label}: r102 shot floor stalled: {session.state}")
    for _ in range(340):
        st = check_alive_and_room(session, (ROOM_RED_TOWER,), label=label)
        if st.samus_y >= 2425 and st.vertical_direction == 0:
            break
        if st.samus_y < 1930:
            tx = 96 if st.samus_y < 1800 else 144
            hold(session, 1, *(("LEFT",) if st.samus_x > tx + 3 else (("RIGHT",) if st.samus_x < tx - 3 else ())), reason=f"{label}_low")
        else:
            ram, dodge = env.get_ram(), ()
            for slot in range(16):
                b = 0x0F78 + slot * 0x40
                if _u16(ram, b) == 0xD47F and -16 <= (_u16(ram, b + 6) - st.samus_y) <= 96 and abs(_u16(ram, b + 2) - st.samus_x) <= 44:
                    dodge = ("RIGHT",) if (_u16(ram, b + 2) <= st.samus_x and st.samus_x < 200) or st.samus_x <= 52 else ("LEFT",)
                    break
            hold(session, 1, *dodge, reason=f"{label}_fall")
    else:
        raise TimeoutError(f"{label}: bottom drop stalled: {session.state}")

    # 3. Dip into Sloaters Energy Recharge (0xA618, ~450f, 0 Supers!) whenever below full-120 HP so
    #    Kraid round-trip + Red Tower climb back to Gunship clears with ZERO Crystal Flash (~2,000f net save)!
    if session.state.health < session.state.max_health - 120:
        _sn_red_tower_sloaters_dip(session, label)

    return beam_door_exit(
        session, ROOM_BAT, "RIGHT", label=f"{label}_bat",
        shoot_y=(2400, 2460), keep_y=2443, settle_frames=_DOOR_SETTLE,
        allowed_rooms=(ROOM_RED_TOWER, ROOM_BAT),
    )


def play_sn_bat_to_below_spazer(session: ControllerSession) -> SuperMetroidState:
    """Skree Boost Room (0xA3DD -> 0xA408): HELL-safe Space Jump east through shot wall to Below Spazer."""
    from super_metroid.routes.rooms.red_tower.below_spazer_west import SKREE_TO_BELOW_SPAZER
    from super_metroid.routes.rooms.rooms import ROOM_BAT, ROOM_BELOW_SPAZER

    label = "sn_bat_to_below_spazer"
    require_room(session, ROOM_BAT, label)
    if is_morph(session.state.pose):
        unmorph(session)
    ensure_beam_ready(session, label=label)
    st = session.state
    spec = replace(
        SKREE_TO_BELOW_SPAZER,
        guide=((st.samus_x, st.samus_y),) + SKREE_TO_BELOW_SPAZER.guide[1:],
        no_damage=False,
        max_damage=40,
        energy_weight=3.0,
    )
    return play_door_leg(session, (spec,), ROOM_BELOW_SPAZER, label=label, keep=2, settle_frames=_DOOR_SETTLE)


def play_sn_below_spazer_to_west(session: ControllerSession) -> SuperMetroidState:
    """Below Spazer (0xA408 -> 0xCF54): HELL-safe fast east crossing skipping Spazer."""
    from super_metroid.routes.rooms.rooms import ROOM_BELOW_SPAZER, ROOM_WEST_TUNNEL

    label = "sn_below_spazer_to_west"
    require_room(session, ROOM_BELOW_SPAZER, label)
    ensure_beam_ready(session, label=label)
    st = session.state
    cap = _tile_addr(22, 30, 32)
    spec = BeamSpec(
        room=ROOM_BELOW_SPAZER,
        guide=((st.samus_x, st.samus_y), (160, 370), (280, 375), (390, 375), (465, 385), (495, 395)),
        chords=_ACT7_EAST,
        goal="door",
        goal_x=(475, 520),
        goal_y=(350, 425),
        watch=((cap, 0x1000), (0x0CCE, 1)),
        reward=((cap, 0x1000, 8, 100.0), (cap, 0x1000, 0, 200.0)),
        chunk=3,
        width=220,
        per_cell=28,
        tube=96.0,
        speed_weight=10.0,
        energy_weight=2.0,
        max_frames=260,
        max_damage=50,
        smooth=True,
    )
    return play_door_leg(session, (spec,), ROOM_WEST_TUNNEL, label=label, settle_frames=_DOOR_SETTLE)


def play_sn_west_tunnel_to_glass(session: ControllerSession) -> SuperMetroidState:
    """West Maridia Tube Tunnel (0xCF54 -> 0xCEFB): arm-pumped sprint east."""
    from super_metroid.routes.rooms.red_tower.red_stack import play_west_to_glass

    return play_west_to_glass(session)


def play_sn_glass_to_east(session: ControllerSession) -> SuperMetroidState:
    """Maridia Glass Tube (0xCEFB -> 0xCF80): fast east crossing (works intact OR shattered+flooded!)."""
    from super_metroid.routes.rooms.rooms import ROOM_EAST_TUNNEL, ROOM_GLASS

    label = "sn_glass_to_east"
    require_room(session, ROOM_GLASS, label)
    ensure_beam_ready(session, label=label)
    st = session.state
    cap = _tile_addr(22, 14, 16)
    spec = BeamSpec(
        room=ROOM_GLASS,
        guide=((st.samus_x, st.samus_y), (110, 375), (175, 365), (235, 395)),
        chords=_ACT7_EAST,
        goal="door",
        goal_x=(220, 265),
        goal_y=(350, 425),
        watch=((cap, 0x1000), (0x0CCE, 1)),
        reward=((cap, 0x1000, 8, 100.0), (cap, 0x1000, 0, 200.0)),
        chunk=2,
        width=200,
        per_cell=26,
        tube=96.0,
        speed_weight=10.0,
        energy_weight=2.0,
        max_frames=240,
        max_damage=40,
        smooth=True,
    )
    return play_door_leg(session, (spec,), ROOM_EAST_TUNNEL, label=label, settle_frames=_DOOR_SETTLE)


def play_sn_east_tunnel_to_warehouse(session: ControllerSession) -> SuperMetroidState:
    """East Maridia Tube Tunnel (0xCF80 -> 0xA6A1): arm-pumped sprint east to Warehouse."""
    from super_metroid.routes.rooms.red_tower.red_stack import play_east_to_warehouse

    return play_east_to_warehouse(session)


def play_sn_warehouse_to_zeela(session: ControllerSession) -> SuperMetroidState:
    """Warehouse Entrance (0xA6A1 -> 0xA471): 1-Super crouch on r09 c15, roll under c20, Space Jump to Zeela."""
    from super_metroid.routes.controller_common import fast_select_weapon
    from super_metroid.routes.rooms.rooms import ROOM_WAREHOUSE, ROOM_ZEELA

    label = "sn_warehouse_to_zeela"
    require_room(session, ROOM_WAREHOUSE, label)
    if is_morph(session.state.pose):
        unmorph(session)

    # 1. Sprint east while selecting Supers, crouch-fire 1 Super at r09 c15, cancel back to beam.
    s0 = session.state.super_missiles
    for f in range(90):
        st = session.state
        if st.super_missiles < s0:
            break
        if st.selected_item != 2:
            keys = ["RIGHT", "B"]
            if f % 2 == 0:
                keys.append("SELECT" if st.selected_item < 2 else "Y")
            hold(session, 1, *keys, reason=f"{label}_run_sel")
            continue
        if st.samus_x < 168:
            hold(session, 1, "RIGHT", "B", reason=f"{label}_run")
        elif st.pose not in (39, 40, 113, 114):
            hold(session, 1, "DOWN", reason=f"{label}_crouch")
        else:
            hold(session, 1, "DOWN", "X", reason=f"{label}_fire_s")
    if session.state.super_missiles >= s0:
        fast_select_weapon(session, 2, label=f"{label}_sel_fb")
        for _ in range(12):
            if session.state.super_missiles < s0:
                break
            hold(session, 1, "DOWN", "X", reason=f"{label}_fire_fb")
    if session.state.selected_item != 0:
        hold(session, 1, "DOWN", "Y", reason=f"{label}_beam")

    # 2. Morph/roll through r09 c15 under c20 pillar.
    st = session.state
    blk = _tile_addr(9, 15, 48)
    cap = _tile_addr(6, 46, 48)
    play_beam(
        session,
        BeamSpec(
            room=ROOM_WAREHOUSE,
            guide=((st.samus_x, st.samus_y), (256, 153), (312, 165), (370, 225)),
            chords=("-", "R", "D", "U", "A", "R+B", "R+D", "R+U", "R+A", "R+B+A", "D+A", "R+D+A", "R+B+D+A"),
            goal="region",
            goal_x=(345, 420),
            goal_y=(195, 315),
            chunk=3,
            width=180,
            per_cell=22,
            tube=140.0,
            watch=((blk, 0x1000),),
            reward=((blk, 0x1000, 0, 180.0),),
            max_damage=40,
            energy_weight=2.0,
            max_frames=180,
            smooth=True,
        ),
        label=f"{label}_under",
    )

    # 3. Space Jump up onto the east ledge and shoot/exit into Zeela Room (0xA471).
    st = session.state
    spec = BeamSpec(
        room=ROOM_WAREHOUSE,
        guide=((st.samus_x, st.samus_y), (435, 250), (465, 160), (540, 145), (650, 145), (748, 139)),
        chords=_ACT7_EAST + ("U", "L+A", "L+B+A"),
        goal="door",
        goal_x=(720, 768),
        goal_y=(90, 175),
        chunk=3,
        width=200,
        per_cell=26,
        tube=130.0,
        watch=((cap, 0x1000), (0x0CCE, 1)),
        reward=((cap, 0x1000, 8, 100.0), (cap, 0x1000, 0, 200.0)),
        max_damage=50,
        energy_weight=2.0,
        max_frames=280,
        max_drop=130,
        miss_cost=16.0,
        footing_quota=0.25,
        smooth=True,
    )
    return play_door_leg(session, (spec,), ROOM_ZEELA, label=f"{label}_door", keep=3, settle_frames=_DOOR_SETTLE)


def play_sn_zeela_to_kihunter(session: ControllerSession) -> SuperMetroidState:
    """Warehouse Zeela Room (0xA471 -> 0xA4DA): HELL-safe drop, 1-PB/bomb tunnel, Space Jump up ceiling door."""
    from super_metroid.routes.controller_common import fast_select_weapon, morph_pose_confirmed, read_room_tile_type
    from super_metroid.routes.rooms.rooms import ROOM_WAREHOUSE_KIHUNTER, ROOM_ZEELA

    label = "sn_zeela_to_kihunter"
    env = session.env
    require_room(session, ROOM_ZEELA, label)
    ensure_beam_ready(session, label=label)

    # 1. Drop through (r10, c2) -> c6 chute -> bottom floor beside (r25, c6).
    b10 = _tile_addr(10, 2, 32)
    st0 = session.state
    play_beam(
        session,
        BeamSpec(
            room=ROOM_ZEELA,
            guide=((st0.samus_x, st0.samus_y), (40, 215), (105, 225), (105, 295), (84, 385), (86, 409)),
            chords=("-", "L", "R", "A", "D", "D+X", "R+B", "L+B", "R+D", "L+D", "D+A", "L+D+X", "R+D+X", "R+A", "L+A"),
            goal="region",
            goal_x=(76, 94),
            goal_y=(395, 416),
            chunk=2,
            width=200,
            per_cell=22,
            tube=96.0,
            speed_weight=8.0,
            watch=((b10, 0x1000),),
            reward=((b10, 0x1000, 0, 140.0),),
            max_damage=50,
            energy_weight=2.0,
            max_frames=190,
            smooth=True,
        ),
        label=f"{label}_drop",
    )

    # 2. Morph and blast r25 c6 (1 PB if available for instant full-tunnel clear, else bomb) and roll east.
    if not is_morph(session.state.pose):
        morph_pose_confirmed(session, label=f"{label}_morph")
    if read_room_tile_type(env, 25, 6) != 0:
        if session.state.power_bombs >= 1:
            fast_select_weapon(session, 3, label=f"{label}_sel_pb")
            pb0 = int(session.state.power_bombs)
            for _ in range(12):
                if int(session.state.power_bombs) < pb0:
                    break
                hold(session, 2, "RIGHT", "X", reason=f"{label}_pb")
                hold(session, 2, "RIGHT", reason=f"{label}_pb_w")
            fast_select_weapon(session, 0, label=f"{label}_beam")
        else:
            hold(session, 2, "RIGHT", "X", reason=f"{label}_bomb")
    for f in range(280):
        st = session.state
        if st.samus_x >= 400:
            break
        if read_room_tile_type(env, 25, 6) != 0 and f > 65 and f % 42 < 2:
            hold(session, 1, "RIGHT", "X", reason=f"{label}_rebomb")
        else:
            hold(session, 1, "RIGHT", reason=f"{label}_roll")
    unmorph(session)

    # 3. Shoot ceiling door UP and Space Jump straight into Warehouse Kihunter (0xA4DA).
    ensure_beam_ready(session, label=f"{label}_up_beam")
    for f in range(240):
        st = session.state
        if st.room_id == ROOM_WAREHOUSE_KIHUNTER or st.door_transition:
            return wait_ordinary_room(session, ROOM_WAREHOUSE_KIHUNTER, settle_frames=_DOOR_SETTLE, label=label)
        if abs(st.samus_x - 416) > 12:
            d = "RIGHT" if st.samus_x < 416 else "LEFT"
            hold(session, 1, d, reason=f"{label}_up_align")
        elif f < 16:
            hold(session, 1, "UP", *(("X",) if f % 4 == 0 else ()), reason=f"{label}_up_shoot")
        else:
            jump = (st.vertical_direction == 1) or (f % 2 == 0 and (st.vertical_direction == 0 or st.velocity_y >= 1))
            hold(session, 1, "UP", *(("A",) if jump else ()), *(("X",) if f % 10 == 0 else ()), reason=f"{label}_up_jump")
    raise TimeoutError(f"{label}: failed ceiling door to 0xA4DA: {session.state}")


def play_sn_kihunter_to_baby_kraid(session: ControllerSession) -> SuperMetroidState:
    """Warehouse Kihunter (0xA4DA -> 0xA521): sprint east, PB/bomb floor shaft, roll east into Baby Kraid."""
    from super_metroid.routes.controller_common import fast_select_weapon, morph_pose_confirmed
    from super_metroid.routes.rooms.rooms import ROOM_BABY_KRAID, ROOM_WAREHOUSE_KIHUNTER

    label = "sn_kihunter_to_baby_kraid"
    require_room(session, ROOM_WAREHOUSE_KIHUNTER, label)
    ensure_beam_ready(session, label=label)
    if is_morph(session.state.pose):
        unmorph(session)

    # 1. Drop to upper floor and sprint east to bomb-hole column (x~360..378).
    for _ in range(180):
        st = session.state
        if st.samus_x >= 358 and st.samus_y >= 165 and st.vertical_direction == 0:
            break
        d = "RIGHT" if st.samus_x < 365 else "LEFT"
        hold(session, 1, d, "B", reason=f"{label}_run")
    morph_pose_confirmed(session, label=f"{label}_morph")

    # 2. Blast the floor bomb blocks (1 PB if available else 2 bombs) and drop to y>=350.
    pb_done = False
    if session.state.power_bombs >= 1:
        fast_select_weapon(session, 3, label=f"{label}_sel_pb")
        pb0 = int(session.state.power_bombs)
        for _ in range(12):
            if int(session.state.power_bombs) < pb0:
                pb_done = True
                break
            hold(session, 2, "X", reason=f"{label}_pb")
            hold(session, 2, reason=f"{label}_pb_w")
        fast_select_weapon(session, 0, label=f"{label}_beam")
    for f in range(280):
        st = session.state
        if st.samus_y >= 355:
            break
        if st.samus_y >= 295:
            hold(session, 1, "LEFT", reason=f"{label}_shaft_l")
        elif abs(st.samus_x - 375) > 6:
            hold(session, 1, "RIGHT" if st.samus_x < 375 else "LEFT", reason=f"{label}_align")
        elif not pb_done and f % 42 < 2:
            hold(session, 1, "X", reason=f"{label}_bomb")
        else:
            hold(session, 1, reason=f"{label}_fall")

    # 3. Roll east through lower tunnel, unmorph, shoot and enter Baby Kraid (0xA521).
    for _ in range(260):
        if session.state.samus_x >= 470:
            break
        hold(session, 1, "RIGHT", reason=f"{label}_roll_e")
    unmorph(session)
    ensure_beam_ready(session, label=f"{label}_exit_beam")
    for f in range(260):
        st = session.state
        if st.room_id == ROOM_BABY_KRAID or st.door_transition:
            return wait_ordinary_room(session, ROOM_BABY_KRAID, settle_frames=_DOOR_SETTLE, label=label)
        jump = (f % 20 >= 12) and st.samus_y > 370
        shoot = (f % 6 == 0)
        hold(session, 1, "RIGHT", "B", *(("A",) if jump else ()), *(("X",) if shoot else ()), reason=f"{label}_exit")
    raise TimeoutError(f"{label}: failed to enter Baby Kraid 0xA521: {session.state}")


def _play_sn_baby_kraid_dir(session: ControllerSession, direction: str, dest: int, label: str) -> SuperMetroidState:
    """Fast Spazer+Plasma Baby Kraid Room clear (0xA521 -> 0xA56B or 0xA4DA, 0 ammo)."""
    from super_metroid.routes.controller_common import check_alive_and_room
    from super_metroid.routes.rooms.kraid.from_kraid import _active_baby_kraid_enemies
    from super_metroid.routes.rooms.rooms import ROOM_BABY_KRAID

    env = session.env
    require_room(session, ROOM_BABY_KRAID, label)
    if is_morph(session.state.pose):
        unmorph(session)
    ensure_beam_ready(session, label=label)
    want_r = direction == "RIGHT"

    # Drop to floor first.
    for _ in range(40):
        if session.state.vertical_direction == 0 and session.state.samus_y >= 165:
            break
        hold(session, 1, direction, "B", reason=f"{label}_drop")

    # Uncharged Spazer+Plasma+Wave+Ice deals 300 dmg and pierces enemies/walls -> rapid-fire wipe!
    for f in range(1400):
        st = check_alive_and_room(session, (ROOM_BABY_KRAID, dest), label=label)
        if st.room_id == dest or st.door_transition:
            return wait_ordinary_room(session, dest, settle_frames=_DOOR_SETTLE, label=label)
        enemies = _active_baby_kraid_enemies(env)
        if not enemies:
            near_door = (st.samus_x >= 1370) if want_r else (st.samus_x <= 160)
            jump = near_door and st.samus_y > 142 and (f % 18 < 10)
            shoot = (f % 5 == 0)
            hold(session, 1, direction, "B", *(("A",) if jump else ()), *(("X",) if shoot else ()), reason=f"{label}_exit")
            continue
        _, eid, ex, ey, _ = min(enemies, key=lambda e: abs(e[2] - st.samus_x))
        dx = ex - st.samus_x
        dy = ey - st.samus_y
        standoff = 96 if eid == 0xE0FF else 72
        to_e = "RIGHT" if dx >= 0 else "LEFT"
        away_e = "LEFT" if dx >= 0 else "RIGHT"
        facing = (dx >= 0 and st.facing_right) or (dx < 0 and st.facing_left)
        if abs(dx) > standoff + 24:
            hold(session, 1, to_e, "B", *(("X",) if f % 4 == 0 else ()), reason=f"{label}_chase")
        elif abs(dx) < standoff - 26 and 90 < st.samus_x < 1440:
            hold(session, 1, away_e, "B", reason=f"{label}_space")
        elif not facing and st.vertical_direction == 0:
            hold(session, 1, to_e, reason=f"{label}_turn")
        else:
            aim_up = dy < -28
            btns: list[str] = [to_e] if not facing else []
            if aim_up:
                btns.append("R")
            if f % 4 == 0:
                btns.append("X")
            hold(session, 1, *btns, reason=f"{label}_fire")
    raise TimeoutError(f"{label}: timed out in Baby Kraid: {session.state}")


def play_sn_baby_kraid_to_eye(session: ControllerSession) -> SuperMetroidState:
    """Baby Kraid Room (0xA521 -> 0xA56B): fast Spazer+Plasma wipe + east gray door."""
    from super_metroid.routes.rooms.rooms import ROOM_KRAID_EYE

    return _play_sn_baby_kraid_dir(session, "RIGHT", ROOM_KRAID_EYE, "sn_baby_kraid_to_eye")


def play_sn_eye_to_kraid(session: ControllerSession) -> SuperMetroidState:
    """Kraid Eye Door Room (0xA56B -> 0xA59F): Space Jump across r22..24 air, 1 Super on Gadora, enter Kraid."""
    from super_metroid.routes.controller_common import fast_select_weapon, read_room_tile_type
    from super_metroid.routes.rooms.rooms import ROOM_KRAID, ROOM_KRAID_EYE

    label = "sn_eye_to_kraid"
    env = session.env
    require_room(session, ROOM_KRAID_EYE, label)
    if is_morph(session.state.pose):
        unmorph(session)
    ensure_beam_ready(session, label=label)

    # 1. r22..r24 (y=352..400) is 100% open air to the door ledge r26 (c28..31, x=448..496, y=395): fly right onto it!
    fly_gates(
        session,
        [(230, 366), (456, 368)],
        label=f"{label}_fly",
        fall_speed=1,
        x_tol=14,
        allowed_rooms=(ROOM_KRAID_EYE,),
    )
    for _ in range(50):
        st = session.state
        if st.vertical_direction == 0 and st.samus_x >= 446 and st.samus_y <= 398:
            break
        hold(session, 1, "RIGHT", reason=f"{label}_land")

    # 2. Stand on r26 door ledge (x~450..464, y=395 -> cannon y=375 == Gadora eye py=376!), 1-shot Super!
    fast_select_weapon(session, 2, label=f"{label}_sel_s")
    shot_cd = 0
    for f in range(420):
        st = session.state
        if st.room_id == ROOM_KRAID or st.door_transition:
            return wait_ordinary_room(session, ROOM_KRAID, settle_frames=340, label=label)
        gplms = [p for p in snapshot_plms(env.get_ram()) if p["id"] == 0xDB56]
        if not gplms:
            break
        if shot_cd > 0:
            shot_cd -= 1
        inst = gplms[0]["inst"]
        if st.samus_y > 400:
            if st.vertical_direction == 0:
                hold(session, 10, "RIGHT", "A", reason=f"{label}_hop_ledge")
            else:
                hold(session, 1, "RIGHT", "A", reason=f"{label}_rise_ledge")
        elif st.samus_x < 448:
            hold(session, 1, "RIGHT", reason=f"{label}_step_r")
        elif st.samus_x > 464:
            hold(session, 1, "LEFT", reason=f"{label}_step_l")
        elif not st.facing_right and st.vertical_direction == 0:
            hold(session, 1, "RIGHT", reason=f"{label}_face_r")
        elif inst == 0xD846 and shot_cd == 0:
            hold(session, 1, "RIGHT", "X", reason=f"{label}_super")
            shot_cd = 65
        else:
            hold(session, 1, reason=f"{label}_wait_eye")
    else:
        raise TimeoutError(f"{label}: Gadora did not die: {session.state}")

    # 3. Cancel to beam, open remaining blue shell (r23 c30) from x~454, enter Kraid!
    ensure_beam_ready(session, label=f"{label}_beam")
    for f in range(260):
        st = session.state
        if st.room_id == ROOM_KRAID or st.door_transition:
            return wait_ordinary_room(session, ROOM_KRAID, settle_frames=340, label=label)
        cap_closed = read_room_tile_type(env, 23, 30) != 0
        if cap_closed:
            if st.samus_x > 458:
                hold(session, 1, "LEFT", reason=f"{label}_cap_back")
            elif st.samus_x < 446:
                hold(session, 1, "RIGHT", reason=f"{label}_cap_fwd")
            elif not st.facing_right:
                hold(session, 1, "RIGHT", reason=f"{label}_cap_face")
            else:
                hold(session, 1, *(("X",) if f % 4 == 0 else ()), reason=f"{label}_cap_open")
        else:
            jump = (st.samus_y > 396) and (
                st.vertical_direction == 1 or (f % 4 < 2 and (st.vertical_direction == 0 or st.velocity_y >= 1))
            )
            hold(session, 1, "RIGHT", "B", *(("A",) if jump else ()), reason=f"{label}_in")
    raise TimeoutError(f"{label}: failed to enter Kraid 0xA59F: {session.state}")


def play_sn_kraid_boss4_left_exit(session: ControllerSession) -> SuperMetroidState:
    """Kraid Boss #4 (0xA59F -> 0xA56B): reactive 1-Missile + 4-Super Phase-1 Quick Kill + LEFT exit (SKIP empty 0xA6E2!)."""
    from super_metroid.combat.kraid import (
        KRAID_ANIMATION,
        KRAID_BODY_HP,
        KRAID_EYE_HIT,
        KRAID_FUNCTION,
        KRAID_HALF_OPEN_MOUTH,
        KRAID_MOUTH_ATTACK,
        KRAID_PHASE_ONE_THINKING,
        KraidStrategy,
        ROOM_KRAID,
        WEAPON_BEAM,
        body_hp,
        kraid_defeated,
    )
    from super_metroid.routes.controller_common import fast_select_weapon
    from super_metroid.routes.rooms.rooms import ROOM_KRAID_EYE
    from super_metroid.routes.skills.beam import sweep_drops

    label = "sn_kraid_boss4_left_exit"
    require_room(session, ROOM_KRAID, label)
    env = session.env
    st = session.state
    if 100 * st.missiles + 300 * st.super_missiles < KRAID_BODY_HP:
        raise RuntimeError(f"{label}: insufficient ammo M={st.missiles} S={st.super_missiles}")
    if st.selected_item != WEAPON_BEAM:
        hold(session, 1, "Y", reason=f"{label}_beam")
    # Walk onto the blue-block ledge (x >= 72) and select Missiles (infinite range without Long Beam!).
    for _ in range(80):
        if session.state.samus_x >= 72:
            break
        hold(session, 1, "RIGHT", reason=f"{label}_ledge")
    if session.state.selected_item != WEAPON_BEAM:
        hold(session, 1, "Y", reason=f"{label}_sel_beam")

    f0 = session.frame
    for f in range(2400):
        st = session.state
        if st.phase is GameplayPhase.DEATH_OR_GAME_OVER or (st.health <= 0 and st.reserve_health == 0):
            raise RuntimeError(f"{label}: Samus died fighting Kraid: {st}")
        if st.game_state != 8:
            hold(session, 1, reason=f"{label}_auto_reserve")
            continue
        hp = body_hp(st)
        if hp == 0:
            break
        if st.selected_item != WEAPON_BEAM:
            hold(session, 1, "Y", reason=f"{label}_ensure_beam")
            continue
        fn = read_wram_u16(env, KRAID_FUNCTION)
        anim = read_wram_u16(env, KRAID_ANIMATION)
        chg = read_wram_u16(env, 0x0CD0)
        if st.samus_x < 64 and st.vertical_direction == 0:
            hold(session, 1, "RIGHT", "X", reason=f"{label}_align_r")
            continue
        if st.samus_x > 96 and st.vertical_direction == 0:
            hold(session, 1, "LEFT", "X", reason=f"{label}_align_l")
            continue
        if not st.facing_right and st.vertical_direction == 0:
            hold(session, 1, "RIGHT", "X", reason=f"{label}_face_r")
            continue
        # Charged Plasma+Spazer+Wave+Ice deals 900 dmg/shot and opens Kraid's eye for 0 ammo!
        if fn in (KRAID_EYE_HIT, KRAID_MOUTH_ATTACK) or anim == KRAID_HALF_OPEN_MOUTH:
            if st.vertical_direction == 0:
                hold(session, 10, "A", "X", reason=f"{label}_mouth_hop")
            else:
                fire = (330 <= st.samus_y <= 388) and (chg >= 60)
                hold(session, 1, *( () if fire else ("X",) ), reason=f"{label}_mouth_shot")
        elif fn == KRAID_PHASE_ONE_THINKING:
            if st.vertical_direction == 0:
                hold(session, 10, "A", "X", reason=f"{label}_eye_hop")
            else:
                fire = (325 <= st.samus_y <= 368) and (chg >= 60)
                hold(session, 1, *( () if fire else ("X",) ), reason=f"{label}_eye_shot")
        else:
            hold(session, 1, "X", reason=f"{label}_wait_charge")
    else:
        raise TimeoutError(f"{label}: Kraid still alive HP={body_hp(session.state)}: {session.state}")

    kill_f = session.frame - f0
    # Sweep drops heading LEFT (exit_x=52) toward the unlocked Eye Door exit — skip empty Varia room 0xA6E2!
    swept = sweep_drops(session, label=label, exit_x=52)
    for waited in range(KraidStrategy().boss_bit_grace_frames):
        if kraid_defeated(session.env):
            break
        hold(session, 1, reason=f"{label}_boss_bit")
    else:
        raise RuntimeError(f"{label}: Kraid boss bit did not set")
    if session.state.selected_item != WEAPON_BEAM:
        hold(session, 1, "Y", reason=f"{label}_exit_beam")
    print(
        f"[{label}] kill=+{kill_f}f sweep={swept}f wait={waited}f "
        f"E={session.state.health}/{session.state.max_health} M={session.state.missiles} S={session.state.super_missiles}",
        flush=True,
    )
    # Beam-search fast left exit straight back into Eye Door Room (0xA56B).
    st = session.state
    door_tile = _tile_addr(22, 1, 32)
    exit_spec = BeamSpec(
        room=ROOM_KRAID,
        guide=((st.samus_x, st.samus_y), (110, 410), (60, 395), (14, 395)),
        chords=_ACT7_WEST,
        goal="door",
        goal_x=(-10, 36),
        goal_y=(330, 430),
        watch=((door_tile, 0x1000), (0x0CCE, 1)),
        reward=((door_tile, 0x1000, 8, 100.0), (door_tile, 0x1000, 0, 200.0)),
        chunk=3,
        width=200,
        per_cell=26,
        tube=96.0,
        max_frames=260,
        max_damage=40,
        energy_weight=2.0,
        smooth=True,
    )
    return play_door_leg(session, (exit_spec,), ROOM_KRAID_EYE, label=f"{label}_left_exit", settle_frames=_DOOR_SETTLE)


def play_sn_eye_to_baby_kraid(session: ControllerSession) -> SuperMetroidState:
    """Kraid Eye Door Room return (0xA56B -> 0xA521): fast HELL-safe west crossing to Baby Kraid."""
    from super_metroid.routes.rooms.rooms import ROOM_BABY_KRAID, ROOM_KRAID_EYE

    label = "sn_eye_to_baby_kraid"
    require_room(session, ROOM_KRAID_EYE, label)
    ensure_beam_ready(session, label=label)
    st = session.state
    door_tile = _tile_addr(22, 1, 32)
    spec = BeamSpec(
        room=ROOM_KRAID_EYE,
        guide=((st.samus_x, st.samus_y), (370, 355), (255, 345), (130, 380), (45, 395), (16, 395)),
        chords=_ACT7_WEST,
        goal="door",
        goal_x=(-10, 32),
        goal_y=(340, 430),
        watch=((door_tile, 0x1000), (0x0CCE, 1)),
        reward=((door_tile, 0x1000, 8, 100.0), (door_tile, 0x1000, 0, 200.0)),
        chunk=3,
        width=220,
        per_cell=28,
        tube=110.0,
        max_frames=280,
        max_damage=50,
        energy_weight=2.0,
        smooth=True,
    )
    return play_door_leg(session, (spec,), ROOM_BABY_KRAID, label=label, settle_frames=_DOOR_SETTLE)


def play_sn_baby_kraid_return(session: ControllerSession) -> SuperMetroidState:
    """Baby Kraid Room return (0xA521 -> 0xA4DA): fast Spazer+Plasma wipe + west gray door."""
    from super_metroid.routes.rooms.rooms import ROOM_WAREHOUSE_KIHUNTER

    return _play_sn_baby_kraid_dir(session, "LEFT", ROOM_WAREHOUSE_KIHUNTER, "sn_baby_kraid_return")


def play_sn_kihunter_to_zeela(session: ControllerSession) -> SuperMetroidState:
    """Warehouse Kihunter return (0xA4DA -> 0xA471): wall plant -> mid ledge -> 1 PB clears r12..13 -> bomb hole -> Zeela."""
    from super_metroid.routes.controller_common import ensure_morph, fast_select_weapon, read_room_tile_type
    from super_metroid.routes.rooms.rooms import ROOM_WAREHOUSE_KIHUNTER, ROOM_ZEELA
    from super_metroid.routes.skills.kraid_return import (
        kihunter_bomb_hole,
        kihunter_mid_ledge,
        kihunter_upper_to_zeela_window,
        kihunter_wall_plant,
    )

    label = "sn_kihunter_to_zeela"
    env = session.env
    require_room(session, ROOM_WAREHOUSE_KIHUNTER, label)
    ensure_beam_ready(session, label=label)
    if is_morph(session.state.pose):
        unmorph(session)

    best_min_y = [session.state.samus_y]
    kihunter_wall_plant(session, label)
    kihunter_mid_ledge(session, label, best_min_y=best_min_y)

    # Walk right to x=376 (c23 center) while standing, lay 1 PB to clear r12..r13 c23, then unmorph & Hi-Jump straight up!
    for _ in range(35):
        if session.state.samus_x >= 375:
            break
        hold(session, 1, "RIGHT", reason=f"{label}_c23_align")
    if (
        (read_room_tile_type(env, 12, 23) != 0 or read_room_tile_type(env, 13, 23) != 0)
        and session.state.power_bombs >= 1
    ):
        ensure_morph(session)
        fast_select_weapon(session, 3, label=f"{label}_sel_pb")
        pb0 = int(session.state.power_bombs)
        for _ in range(10):
            if int(session.state.power_bombs) < pb0:
                break
            hold(session, 2, "X", reason=f"{label}_pb")
            hold(session, 2, reason=f"{label}_pb_w")
        fast_select_weapon(session, 0, label=f"{label}_beam")
        for _ in range(160):
            if read_room_tile_type(env, 12, 23) == 0:
                break
            hold(session, 1, reason=f"{label}_pb_wait")
        unmorph(session)
    ensure_beam_ready(session, label=f"{label}_jump_beam")
    for _ in range(30):
        if session.state.pose in (1, 2):
            break
        hold(session, 1, "UP", reason=f"{label}_stand")

    # Spin-jump Space Jump straight up the cleared 1-tile c23 chimney (65f!) and land on solid r12 c22!
    hold(session, 12, "RIGHT", "A", reason=f"{label}_sj0")
    for f in range(180):
        st = session.state
        if st.samus_y <= 172 and st.samus_x <= 358:
            break
        steer = "LEFT" if st.samus_y <= 175 else ("RIGHT" if st.samus_x < 375 else "LEFT")
        jmp = (st.vertical_direction == 1) or (st.velocity_y >= 1 and f % 2 == 0)
        hold(session, 1, steer, *(("A",) if jmp else ()), reason=f"{label}_c23_sj")
    else:
        raise TimeoutError(f"{label}: failed to clear c23 shaft: {session.state}")

    # Sprint west along upper floor (y=171) to Zeela drop window (r12 c6..9, x=104..152), break with DOWN+X and drop!
    for _ in range(160):
        st = session.state
        if st.room_id == ROOM_ZEELA or st.door_transition:
            return wait_ordinary_room(session, ROOM_ZEELA, settle_frames=_DOOR_SETTLE, label=label, y_range=(385, 415))
        if st.samus_x <= 140:
            break
        hold(session, 1, "LEFT", "B", reason=f"{label}_west_top")
    for f in range(160):
        st = session.state
        if st.room_id == ROOM_ZEELA or st.door_transition:
            return wait_ordinary_room(session, ROOM_ZEELA, settle_frames=_DOOR_SETTLE, label=label, y_range=(385, 415))
        if read_room_tile_type(env, 12, 6) != 0:
            if abs(st.samus_x - 108) > 8 and st.vertical_direction == 0:
                hold(session, 1, "LEFT" if st.samus_x > 108 else "RIGHT", reason=f"{label}_win_al")
            elif st.vertical_direction == 0:
                hold(session, 5, "A", reason=f"{label}_win_hop")
            else:
                hold(session, 1, "DOWN", *(("X",) if f % 3 == 0 else ()), reason=f"{label}_win_sh")
        else:
            d = "LEFT" if st.samus_x > 128 else ("RIGHT" if st.samus_x < 108 else None)
            hold(session, 1, *((d,) if d else ()), reason=f"{label}_drop_zeela")
    raise TimeoutError(f"{label}: failed to drop into Zeela 0xA471: {session.state}")


def play_sn_zeela_to_warehouse(session: ControllerSession) -> SuperMetroidState:
    """Warehouse Zeela return (0xA471 -> 0xA6A1): PB/bomb roll west + Space Jump up shot blocks to Warehouse."""
    from super_metroid.routes.controller_common import (
        beam_door_exit,
        fast_select_weapon,
        fly_gates,
        morph_pose_confirmed,
        read_room_tile_type,
    )
    from super_metroid.routes.rooms.rooms import ROOM_WAREHOUSE, ROOM_ZEELA

    label = "sn_zeela_to_warehouse"
    env = session.env
    require_room(session, ROOM_ZEELA, label)
    ensure_beam_ready(session, label=label)

    # 1. Morph and roll west through bottom tunnel (PB/bomb r25 c6) to x <= 82.
    morph_pose_confirmed(session, label=f"{label}_morph")
    pb_used = False
    for f in range(320):
        st = session.state
        if st.samus_x <= 82:
            break
        if st.samus_x <= 135 and read_room_tile_type(env, 25, 6) != 0 and not pb_used:
            if st.power_bombs >= 1:
                fast_select_weapon(session, 3, label=f"{label}_sel_pb")
                hold(session, 2, "LEFT", "X", reason=f"{label}_pb")
                fast_select_weapon(session, 0, label=f"{label}_beam")
                pb_used = True
            elif f % 42 < 2:
                hold(session, 1, "LEFT", "X", reason=f"{label}_bomb")
            else:
                hold(session, 1, "LEFT", reason=f"{label}_roll")
        else:
            hold(session, 1, "LEFT", reason=f"{label}_roll")
    unmorph(session)
    ensure_beam_ready(session, label=f"{label}_climb_beam")

    # 2. Space Jump up left shaft, blasting r10 c2 shot blocks with UP+X Wave+Plasma, exit upper-left to Warehouse!
    fly_gates(
        session,
        [(100, 315), (96, 215), (42, 200)],
        label=f"{label}_up1",
        fall_speed=1,
        x_tol=14,
        allowed_rooms=(ROOM_ZEELA,),
    )
    for f in range(80):
        if read_room_tile_type(env, 10, 2) == 0:
            break
        st = session.state
        if abs(st.samus_x - 42) > 10:
            hold(session, 1, "RIGHT" if st.samus_x < 42 else "LEFT", reason=f"{label}_r10_al")
        else:
            jump = st.vertical_direction == 0 and (f % 16 < 5)
            hold(session, 1, "UP", *(("A",) if jump else ()), *(("X",) if f % 4 == 0 else ()), reason=f"{label}_r10_up")
    fly_gates(
        session,
        [(46, 132)],
        label=f"{label}_up2",
        fall_speed=1,
        x_tol=14,
        allowed_rooms=(ROOM_ZEELA, ROOM_WAREHOUSE),
    )
    return beam_door_exit(
        session, ROOM_WAREHOUSE, "LEFT", label=label, shoot_y=(95, 160), keep_y=136,
        allowed_rooms=(ROOM_ZEELA, ROOM_WAREHOUSE),
    )


def play_sn_warehouse_to_east_tunnel(session: ControllerSession) -> SuperMetroidState:
    """Warehouse return (0xA6A1 -> 0xCF80): Space Jump over c19..20 pit onto c17..18 (y=139), crouch-Super r09 c15, exit west."""
    from super_metroid.routes.controller_common import (
        beam_door_exit,
        ensure_morph,
        fast_select_weapon,
        read_room_tile_type,
    )
    from super_metroid.routes.rooms.rooms import ROOM_EAST_TUNNEL, ROOM_WAREHOUSE

    label = "sn_warehouse_to_east"
    env = session.env
    require_room(session, ROOM_WAREHOUSE, label)
    ensure_beam_ready(session, label=label)
    if is_morph(session.state.pose):
        unmorph(session)

    # 1. Sprint west clearing c20/c18/c16 shot columns, then hop over c19..20 pit onto r10 c17..18 ledge (x=276..296, y=139)!
    for f in range(180):
        st = session.state
        if st.samus_x <= 345:
            break
        hold(session, 1, "LEFT", "B", *(("X",) if f % 4 == 0 else ()), reason=f"{label}_run_w")
    fly_gates(
        session,
        [(286, 122)],
        label=f"{label}_hop_pit",
        fall_speed=1,
        x_tol=12,
        allowed_rooms=(ROOM_WAREHOUSE,),
    )
    # Settle grounded on r10 (y=139) at x~286..298 (NOT too close to c15!), crouch-Super r09 c15, immediately roll!
    for f in range(50):
        st = session.state
        if st.vertical_direction == 0 and st.samus_y <= 144 and st.samus_x >= 278:
            break
        if st.samus_y > 148:
            jmp = (st.vertical_direction == 1) or (f % 2 == 0 and (st.vertical_direction == 0 or st.velocity_y >= 1))
            d = "LEFT" if st.samus_x > 290 else "RIGHT"
            hold(session, 1, d, *(("A",) if jmp else ()), reason=f"{label}_reclimb")
        elif st.samus_x < 280:
            hold(session, 1, "RIGHT", reason=f"{label}_back_c15")
        else:
            hold(session, 1, reason=f"{label}_land_c15")

    # 2. Crouch-shoot 1 Super LEFT from x~290, y=139 into r09 c15 (y=144..159), immediately cancel & morph-roll!
    if read_room_tile_type(env, 9, 15) != 0 and session.state.super_missiles >= 1:
        fast_select_weapon(session, 2, label=f"{label}_sel_s")
        hold(session, 1, "LEFT", reason=f"{label}_face_l")
        hold(session, 6, "DOWN", reason=f"{label}_crouch")
        hold(session, 2, "DOWN", "X", reason=f"{label}_super_c15")
        hold(session, 1, "Y", reason=f"{label}_beam")
    ensure_morph(session)
    for _ in range(120):
        if session.state.samus_x <= 215:
            break
        hold(session, 1, "LEFT", reason=f"{label}_roll_c15")
    unmorph(session)
    ensure_beam_ready(session, label=f"{label}_exit_beam")

    return beam_door_exit(
        session,
        ROOM_EAST_TUNNEL,
        "LEFT",
        label=f"{label}_door",
        shoot_y=(95, 165),
        keep_y=139,
        settle_frames=_DOOR_SETTLE,
        allowed_rooms=(ROOM_WAREHOUSE, ROOM_EAST_TUNNEL),
    )


def play_sn_east_tunnel_return(session: ControllerSession) -> SuperMetroidState:
    """East Tunnel return (0xCF80 -> 0xCEFB): arm-pumped sprint west."""
    from super_metroid.routes.rooms.red_tower.red_stack import play_boyon_return_to_tube

    return play_boyon_return_to_tube(session)


def play_sn_glass_return(session: ControllerSession) -> SuperMetroidState:
    """Glass Tube return (0xCEFB -> 0xCF54): HELL-safe fast west crossing (intact OR shattered!)."""
    from super_metroid.routes.rooms.rooms import ROOM_GLASS, ROOM_WEST_TUNNEL

    label = "sn_glass_return"
    require_room(session, ROOM_GLASS, label)
    ensure_beam_ready(session, label=label)
    st = session.state
    door_tile = _tile_addr(22, 1, 16)
    spec = BeamSpec(
        room=ROOM_GLASS,
        guide=((st.samus_x, st.samus_y), (175, 365), (100, 375), (16, 395)),
        chords=_ACT7_WEST,
        goal="door",
        goal_x=(-10, 32),
        goal_y=(350, 425),
        watch=((door_tile, 0x1000), (0x0CCE, 1)),
        reward=((door_tile, 0x1000, 8, 100.0), (door_tile, 0x1000, 0, 200.0)),
        chunk=2,
        width=200,
        per_cell=26,
        tube=96.0,
        speed_weight=10.0,
        energy_weight=2.0,
        max_frames=240,
        max_damage=40,
        smooth=True,
    )
    return play_door_leg(session, (spec,), ROOM_WEST_TUNNEL, label=label, settle_frames=_DOOR_SETTLE)


def play_sn_west_tunnel_return(session: ControllerSession) -> SuperMetroidState:
    """West Tunnel return (0xCF54 -> 0xA408): Manual Reserve top-off if low, then sprint west."""
    from super_metroid.routes.rooms.red_tower.red_stack import play_west_tube_return

    if session.state.health < 65 and session.state.reserve_health >= 50:
        from super_metroid.routes.super_norfair_rbo.wrecked_ship import _sn_manual_reserve_refill

        _sn_manual_reserve_refill(session, "sn_west_tunnel_return")
    return play_west_tube_return(session)


def play_sn_below_spazer_return(session: ControllerSession) -> SuperMetroidState:
    """Below Spazer return (0xA408 -> 0xA3DD): fast hop west across pits."""
    from super_metroid.routes.rooms.red_tower.red_stack import play_below_spazer_return

    return play_below_spazer_return(session)


def play_sn_skree_return_to_red_tower(session: ControllerSession) -> SuperMetroidState:
    """Skree Boost return (0xA3DD -> 0xA253): fast hop west into Red Tower."""
    from super_metroid.routes.rooms.red_tower.red_stack import play_skree_boost_return

    return play_skree_boost_return(session)


def play_sn_red_tower_to_hellway(session: ControllerSession) -> SuperMetroidState:
    """Red Tower climb (0xA253 -> 0xA2F7): proven Space Jump climb + r10 c7..8 ceiling break -> Hellway."""
    from super_metroid.routes.controller_common import check_alive_and_room, read_room_tile_type
    from super_metroid.routes.rooms.red_tower.red_stack import _shoot_up_tile
    from super_metroid.routes.rooms.rooms import ROOM_HELLWAY, ROOM_RED_TOWER

    label = "sn_red_tower_to_hellway"
    env = session.env
    require_room(session, ROOM_RED_TOWER, label)
    if is_morph(session.state.pose):
        unmorph(session)
    ensure_beam_ready(session, label=label)

    # 0. Fast Sloaters Energy Recharge dip (~450f, 0 Supers!) ONLY if total E+R < 280 at Red Tower bottom.
    #    Normally Act 7 already refilled to 100% max_E at Sloaters on the way to Kraid, so we arrive
    #    with E+R >= 340 and climb straight to Hellway -> Gunship with ZERO Crystal Flash (~2,550f save!).
    st = session.state
    if st.health + st.reserve_health < 340 and st.samus_y >= 2400:
        _sn_red_tower_sloaters_dip(session, label)
        unmorph(session)
        ensure_beam_ready(session, label=f"{label}_sl_beam")

    # 1. Exact proven lower shaft climb + r104/r102 c9..10 ceiling break (from play_red_tower_direct_to_hellway).
    if session.state.samus_y > 1680:
        fly_gates(
            session,
            [(148, 1890), (96, 1735), (148, 1720)],
            label=f"{label}_lower",
            fall_speed=1,
            x_tol=14,
            timeout=650,
            allowed_rooms=(ROOM_RED_TOWER,),
        )
        if read_room_tile_type(env, 104, 9) != 0:
            _shoot_up_tile(session, 104, 9, target_x=152, label=f"{label}_r104")
        if read_room_tile_type(env, 102, 9) != 0:
            _shoot_up_tile(session, 102, 9, target_x=152, label=f"{label}_r102")
        fly_gates(
            session,
            [(152, 1605)],
            label=f"{label}_mid_gate",
            fall_speed=1,
            x_tol=12,
            allowed_rooms=(ROOM_RED_TOWER,),
        )

    # 2. Exact proven upper shaft climb up to (136, 565) just below the 4-Ripper chimney (y=520..232).
    fly_gates(
        session,
        [
            (128, 1480),
            (92, 1320),
            (196, 1150),
            (104, 1005),
            (154, 855),
            (100, 710),
            (136, 565),
        ],
        label=f"{label}_upper",
        fall_speed=1,
        x_tol=14,
        timeout=900,
        allowed_rooms=(ROOM_RED_TOWER,),
    )

    # 3. BeamSpec from (136, 565) straight through the 4-Ripper chimney + r10 c7..8 ceiling break -> Hellway door,
    #    with Space Jump direct fallback if Ripper phase blocks the beam.
    st = session.state
    door_tile = _tile_addr(6, 14, 16)
    ceil7 = _tile_addr(10, 7, 16)
    ceil8 = _tile_addr(10, 8, 16)
    ripper_watch = tuple((0x0F78 + slot * 0x40 + 0x26, 90) for slot in range(4))
    chimney_chords = (
        "L+A",
        "R+A",
        "A",
        "U+A+X",
        "U+X",
        "R+B+X",
        "R+B+A",
        "R+X",
        "L+X",
        "L+A+X",
        "R+A+X",
        "L",
        "R",
        "-",
    )
    spec = BeamSpec(
        room=ROOM_RED_TOWER,
        guide=(
            (st.samus_x, st.samus_y),
            (136, 480),
            (126, 380),
            (126, 280),
            (126, 200),
            (126, 130),
            (200, 130),
            (244, 130),
        ),
        chords=chimney_chords,
        goal="door",
        goal_x=(220, 265),
        goal_y=(90, 165),
        watch=((ceil7, 0x1000), (ceil8, 0x1000), (door_tile, 0x1000), (0x0CCE, 1), (0x18A8, 16)) + ripper_watch,
        reward=(
            (ceil7, 0x1000, 0, 160.0),
            (ceil8, 0x1000, 0, 160.0),
            (door_tile, 0x1000, 8, 100.0),
            (door_tile, 0x1000, 0, 220.0),
        ),
        chunk=3,
        width=220,
        per_cell=26,
        tube=110.0,
        speed_weight=8.0,
        energy_weight=2.0,
        max_frames=480,
        max_damage=160,
        max_drop=64,
        miss_cost=20.0,
        footing_quota=0.25,
        smooth=False,
    )
    try:
        return play_door_leg(session, (spec,), ROOM_HELLWAY, label=label, settle_frames=_DOOR_SETTLE)
    except TimeoutError:
        fly_gates(
            session,
            [(126, 232)],
            label=f"{label}_chimney_fb",
            fall_speed=1,
            x_tol=12,
            timeout=500,
            allowed_rooms=(ROOM_RED_TOWER,),
        )
        if read_room_tile_type(env, 10, 7) != 0 and read_room_tile_type(env, 10, 8) != 0:
            _shoot_up_tile(session, 10, 7, target_x=125, label=f"{label}_r10_fb")
        fly_gates(
            session,
            [(126, 130)],
            label=f"{label}_r10_up_fb",
            fall_speed=1,
            x_tol=12,
            timeout=300,
            allowed_rooms=(ROOM_RED_TOWER, ROOM_HELLWAY),
        )
        return beam_door_exit(
            session,
            ROOM_HELLWAY,
            "RIGHT",
            label=f"{label}_door_fb",
            shoot_y=(96, 152),
            keep_y=130,
            settle_frames=_DOOR_SETTLE,
            allowed_rooms=(ROOM_RED_TOWER, ROOM_HELLWAY),
        )


def _sn_reserve_guard(session: ControllerSession, label: str, *, floor: int = 120) -> None:
    """Pause-menu Reserve->Energy transfer (0 heat drain while paused) when E < floor.

    Shared controllers (``check_alive_and_room``) treat E==0 as death even when Auto-Reserve
    would refill, so long low-E stretches must never touch E==0 with a full reserve.
    """
    st = session.state
    if st.health < floor and st.reserve_health >= 50 and st.health < st.max_health - 150:
        from super_metroid.routes.super_norfair_rbo.wrecked_ship import _sn_manual_reserve_refill

        _sn_manual_reserve_refill(session, f"{label}_rsv")
        print(
            f"[{label}] reserve guard -> E={session.state.health}/{session.state.max_health} "
            f"R={session.state.reserve_health}",
            flush=True,
        )


def play_sn_hellway_to_caterpillar(session: ControllerSession) -> SuperMetroidState:
    """Hellway return (0xA2F7 -> 0xA322): fast east Space Jump crossing to Caterpillar."""
    from super_metroid.routes.rooms.red_tower.red_stack import play_hellway_direct

    _sn_reserve_guard(session, "sn_hellway_to_caterpillar", floor=160)
    return play_hellway_direct(session)


def play_sn_caterpillar_to_red_elevator(session: ControllerSession) -> SuperMetroidState:
    """Caterpillar climb (0xA322 -> 0x962A): Space Jump shaft climb + Red Elevator UP."""
    from super_metroid.routes.rooms.red_tower.red_stack import play_caterpillar_to_elevator

    _sn_reserve_guard(session, "sn_caterpillar_to_red_elev", floor=120)
    return play_caterpillar_to_elevator(session)


def play_sn_red_elevator_to_crateria(session: ControllerSession) -> SuperMetroidState:
    """Red Brinstar Elevator return (0x962A -> 0x948C): ride up, clear Yellow/Blue ceiling cap, climb out."""
    from super_metroid.routes.controller_common import (
        ensure_morph,
        fast_select_weapon,
        read_room_tile_type,
        wait_elevator_arrival,
    )
    from super_metroid.routes.rooms.rooms import ROOM_CRATERIA_KIHUNTER, ROOM_RED_BRINSTAR_ELEVATOR

    label = "sn_red_elevator_to_crateria"
    env = session.env
    wait_elevator_arrival(session, ROOM_RED_BRINSTAR_ELEVATOR, label=label)
    if is_morph(session.state.pose):
        unmorph(session)
    ensure_beam_ready(session, label=label)

    # 1. Space Jump around r07 c6..9 overhead platform onto (128, 86) beneath ceiling cap r02 c6..9.
    fly_gates(
        session,
        [(196, 86), (128, 86)],
        label=f"{label}_upper",
        fall_speed=1,
        x_tol=12,
        allowed_rooms=(ROOM_RED_BRINSTAR_ELEVATOR,),
    )
    for _ in range(30):
        if session.state.vertical_direction == 0:
            break
        hold(session, 1, reason=f"{label}_land")

    # 2. Open r02 c6..9 ceiling cap: try UP+X beam first (if Blue), else 1 PB on r07 (Yellow 0xC86C!).
    if read_room_tile_type(env, 2, 6) != 0:
        for f in range(20):
            if read_room_tile_type(env, 2, 6) == 0:
                break
            hold(session, 1, "UP", *(("X",) if f % 4 == 0 else ()), reason=f"{label}_beam_cap")
    if read_room_tile_type(env, 2, 6) != 0 and session.state.power_bombs >= 1:
        ensure_morph(session)
        fast_select_weapon(session, 3, label=f"{label}_sel_pb")
        pb0 = int(session.state.power_bombs)
        for _ in range(10):
            if int(session.state.power_bombs) < pb0:
                break
            hold(session, 2, "X", reason=f"{label}_pb_cap")
            hold(session, 2, reason=f"{label}_pb_w")
        fast_select_weapon(session, 0, label=f"{label}_beam_after_pb")
        for _ in range(190):
            if read_room_tile_type(env, 2, 6) == 0:
                break
            hold(session, 1, reason=f"{label}_wait_pb")
        unmorph(session)
        ensure_beam_ready(session, label=f"{label}_rebeam")
    if read_room_tile_type(env, 2, 6) != 0:
        raise TimeoutError(f"{label}: ceiling cap (2,6) still closed: {session.state}")

    # 3. Fly straight up through ceiling door into Crateria Kihunter (0x948C)!
    fly_gates(
        session,
        [(128, 16)],
        label=f"{label}_exit",
        fall_speed=1,
        x_tol=14,
        allowed_rooms=(ROOM_RED_BRINSTAR_ELEVATOR, ROOM_CRATERIA_KIHUNTER),
        stop_when=lambda s: (
            s.room_id == ROOM_CRATERIA_KIHUNTER or s.game_state != 8 or bool(s.door_transition)
        ),
    )
    return wait_ordinary_room(session, ROOM_CRATERIA_KIHUNTER, settle_frames=_DOOR_SETTLE, label=label)


def play_sn_crateria_kihunter_to_tube(session: ControllerSession) -> SuperMetroidState:
    """Crateria Kihunter return (0x948C -> 0x95D4): Space Jump shaft climb + sprint west."""
    from super_metroid.routes.rooms.tourian.entry import play_crateria_kihunter_return

    _sn_reserve_guard(session, "sn_crateria_kihunter_to_tube", floor=90)
    return play_crateria_kihunter_return(session)


def play_sn_crateria_tube_to_landing(session: ControllerSession) -> SuperMetroidState:
    """Crateria Tube return (0x95D4 -> 0x91F8): arm-pumped Speed Booster west sprint to Landing Site."""
    from super_metroid.routes.rooms.tourian.entry import play_crateria_tube_return

    _sn_reserve_guard(session, "sn_crateria_tube_to_landing", floor=40)
    return play_crateria_tube_return(session)


def _sn_gunship_dock_and_refill(session: ControllerSession, label: str) -> None:
    """From east entry of Landing Site (0x91F8), dock on Gunship for full E/R/M/S/PB refill and unlock."""
    from super_metroid.routes.controller_common import (
        CROUCH_POSES,
        POSE_ELEVATOR,
        check_alive_and_room,
        fly_gates,
        moonwalk_steer,
    )
    from super_metroid.routes.rooms.room_ids import ROOM_LANDING_SITE

    require_room(session, ROOM_LANDING_SITE, label)
    _sn_reserve_guard(session, label, floor=40)
    ensure_beam_ready(session, label=label)

    # 1. Sprint west from Crateria Tube entry (x~2100) to east of Gunship hull (x<=1340), hop onto roof.
    for _ in range(260):
        st = check_alive_and_room(session, (ROOM_LANDING_SITE,), label=label)
        if st.samus_x <= 1340:
            break
        hold(session, 1, *moonwalk_steer(st, 1152, tol=4, dash=True), reason=f"{label}_app")
    fly_gates(
        session,
        [(1260, 1084)],
        label=f"{label}_roof",
        fall_speed=1,
        x_tol=12,
        allowed_rooms=(ROOM_LANDING_SITE,),
    )

    # 2. Center over Gunship hatch (1152, 1088) and press DOWN to dock.
    docked = False
    down_cd = 0
    for _ in range(260):
        st = check_alive_and_room(session, (ROOM_LANDING_SITE,), label=label)
        if st.pose == POSE_ELEVATOR or read_wram_u16(session.env, 0x0A42) != 0xE695:
            docked = True
            break
        if down_cd > 0:
            down_cd -= 1
            hold(session, 1, reason=f"{label}_down_w")
            continue
        if is_morph(st.pose) or st.pose in CROUCH_POSES:
            hold(session, 2, "UP", reason=f"{label}_stand")
            down_cd = 3
            continue
        dx = 1152 - st.samus_x
        if abs(dx) > 3:
            hold(session, 1, *moonwalk_steer(st, 1152, tol=3, dash=abs(dx) > 16), reason=f"{label}_align")
        elif st.vertical_direction == 0:
            hold(session, 2, "DOWN", reason=f"{label}_dock")
            down_cd = 8
        else:
            hold(session, 1, reason=f"{label}_land")
    if not docked:
        raise TimeoutError(f"{label}: Gunship dock failed at {session.state}")

    # 3. Lower into ship, decline Save (RIGHT -> A), wait full refill, dismiss Super Norfair B-box until unlocked!
    for _ in range(240):
        if session.state.samus_y >= 1136:
            break
        hold(session, 1, reason=f"{label}_lower")
    hold(session, 22, reason=f"{label}_prompt_wait")
    hold(session, 2, "RIGHT", reason=f"{label}_save_no")
    hold(session, 8, reason=f"{label}_save_no_settle")
    hold(session, 2, "A", reason=f"{label}_save_confirm")

    refilled = False
    for tick in range(3600):
        st = session.state
        if (
            st.health >= st.max_health
            and st.reserve_health >= st.max_reserve_health
            and st.missiles >= st.max_missiles
            and st.super_missiles >= st.max_super_missiles
            and st.power_bombs >= st.max_power_bombs
        ):
            refilled = True
        unlocked = read_wram_u16(session.env, 0x0A42) == 0xE695 and st.pose != POSE_ELEVATOR
        if refilled and unlocked:
            break
        if refilled:
            # Refill finishes BEFORE the Save prompt: cycle RIGHT (select No) -> A (confirm) -> B (dismiss box).
            phase = tick % 24
            if phase in (0, 1):
                hold(session, 1, "RIGHT", reason=f"{label}_save_no_late")
            elif phase in (8, 9):
                hold(session, 1, "A", reason=f"{label}_save_confirm_late")
            elif phase in (16, 17):
                hold(session, 1, "B", reason=f"{label}_dismiss_box")
            else:
                hold(session, 1, reason=f"{label}_refill_settle")
        else:
            hold(session, 1, reason=f"{label}_refill_wait")
    else:
        raise TimeoutError(f"{label}: Gunship refill timed out: {session.state}")


def play_sn_landing_gunship_to_parlor(session: ControllerSession) -> SuperMetroidState:
    """Landing Site (0x91F8 -> 0x92FD): Super Norfair Gunship full E/R/M/S/PB refill (with B-dismiss!) -> Parlor."""
    from super_metroid.routes.controller_common import run_corridor_to_door
    from super_metroid.routes.rooms.room_ids import ROOM_LANDING_SITE, ROOM_PARLOR

    label = "sn_landing_gunship_refill"
    _sn_gunship_dock_and_refill(session, label)

    # 4. Sprint west across Landing Site into Parlor (0x92FD).
    return run_corridor_to_door(
        session, ROOM_LANDING_SITE, ROOM_PARLOR, "LEFT",
        label=f"{label}_west", door_x=24, shoot_range=220, timeout=380,
    )


def play_sn_parlor_to_terminator(session: ControllerSession) -> SuperMetroidState:
    """Parlor (0x92FD -> 0x990D): Space Jump west across upper hall, blast c14..16 bomb wall with 1 PB, exit west."""
    from super_metroid.routes.controller_common import (
        beam_door_exit,
        check_alive_and_room,
        ensure_morph,
        fast_select_weapon,
        fly_gates,
        read_room_tile_type,
    )
    from super_metroid.routes.rooms.rooms import ROOM_PARLOR, ROOM_TERMINATOR

    label = "sn_parlor_to_terminator"
    env = session.env
    require_room(session, ROOM_PARLOR, label)
    if is_morph(session.state.pose):
        unmorph(session)
    ensure_beam_ready(session, label=label)

    # 1. Fly west along top Parlor corridor to right in front of c14..16 bomb wall (x~284, y~130).
    fly_gates(
        session,
        [(1050, 128), (780, 128), (520, 128), (290, 128)],
        label=f"{label}_top",
        fall_speed=1,
        x_tol=18,
        timeout=500,
        allowed_rooms=(ROOM_PARLOR,),
    )
    # 2. If c14..16 bomb wall is intact, land on r10 ledge (x~280..295), morph, lay 1 PB (blasts ALL of r07..09 c14..16!).
    if read_room_tile_type(env, 9, 15) != 0 or read_room_tile_type(env, 8, 15) != 0:
        for _ in range(40):
            st = check_alive_and_room(session, (ROOM_PARLOR,), label=label)
            if st.vertical_direction == 0 and st.samus_y >= 132:
                break
            d = "LEFT" if st.samus_x > 292 else ("RIGHT" if st.samus_x < 276 else None)
            hold(session, 1, *((d,) if d else ()), reason=f"{label}_land_c15")
        ensure_morph(session)
        if session.state.power_bombs >= 1:
            fast_select_weapon(session, 3, label=f"{label}_sel_pb")
            pb0 = int(session.state.power_bombs)
            for _ in range(10):
                if int(session.state.power_bombs) < pb0:
                    break
                hold(session, 2, "X", reason=f"{label}_pb")
                hold(session, 2, reason=f"{label}_pb_w")
            fast_select_weapon(session, 0, label=f"{label}_beam_pb")
            for _ in range(190):
                if read_room_tile_type(env, 8, 15) == 0 and read_room_tile_type(env, 9, 15) == 0:
                    break
                hold(session, 1, reason=f"{label}_wait_pb")
        else:
            for f in range(220):
                if read_room_tile_type(env, 9, 15) == 0:
                    break
                hold(session, 1, "LEFT", *(("X",) if f % 55 < 2 else ()), reason=f"{label}_bomb_c15")
        for _ in range(50):
            if session.state.samus_x <= 215:
                break
            hold(session, 1, "LEFT", reason=f"{label}_roll_c15")
        unmorph(session)
        ensure_beam_ready(session, label=f"{label}_rebeam")

    return beam_door_exit(
        session,
        ROOM_TERMINATOR,
        "LEFT",
        label=label,
        shoot_y=(96, 152),
        keep_y=136,
        settle_frames=_DOOR_SETTLE,
        allowed_rooms=(ROOM_PARLOR, ROOM_TERMINATOR),
    )


def play_sn_terminator_to_green_pirates(session: ControllerSession) -> SuperMetroidState:
    """Terminator Room (0x990D -> 0x99BD): HELL-safe arm-pump down-ramp sprint to Green Pirates."""
    from super_metroid.routes.rooms.room_ids import ROOM_TERMINATOR
    from super_metroid.routes.rooms.tourian.entry import ROOM_GREEN_PIRATES

    label = "sn_terminator_to_gp"
    require_room(session, ROOM_TERMINATOR, label)
    ensure_beam_ready(session, label=label)
    # Land first (Parlor door can deliver Samus mid-air at y~134) so the beam starts from a grounded run.
    for _ in range(40):
        if session.state.vertical_direction == 0:
            break
        hold(session, 1, "LEFT", reason=f"{label}_land")
    st0 = session.state
    cap_addr = _tile_addr(38, 1, 96)
    chords = with_pumps((
        "-", "L", "L+B", "L+A", "L+B+A", "L+D", "L+D+A", "L+X", "L+B+X", "L+B+l+X", "L+A+B+X",
    ))
    spec = BeamSpec(
        room=ROOM_TERMINATOR,
        guide=(
            (st0.samus_x, st0.samus_y), (1340, 171), (1120, 266), (880, 385),
            (640, 505), (400, 625), (160, 667), (16, 651),
        ),
        chords=chords,
        goal="door",
        goal_x=(-16, 40),
        goal_y=(600, 680),
        chunk=2,
        width=260,
        per_cell=35,
        tube=130.0,
        speed_weight=10.0,
        energy_weight=2.0,
        max_frames=240,
        extra_frames=8,
        max_damage=40,
        watch=((cap_addr, 0x1000),),
        reward=((cap_addr, 0x1000, 8, 120.0), (cap_addr, 0x1000, 0, 240.0)),
        smooth=False,
    )
    wide = replace(spec, chunk=3, width=360, per_cell=40, tube=170.0, max_frames=360, max_damage=90)
    return play_door_leg(session, (spec, wide), ROOM_GREEN_PIRATES, label=label, settle_frames=_DOOR_SETTLE, keep=8)


def play_sn_green_pirates_to_statues(session: ControllerSession) -> SuperMetroidState:
    """Green Pirates Shaft (0x99BD -> 0xA5ED): fast drop + Red door (1 Super from x<=188) -> Statues Hallway."""
    from super_metroid.routes.controller_common import (
        beam_door_exit,
        check_alive_and_room,
        fast_select_weapon,
        read_room_tile_type,
    )
    from super_metroid.routes.rooms.tourian.entry import ROOM_GREEN_PIRATES, ROOM_STATUES_HALLWAY

    label = "sn_green_pirates_to_statues"
    env = session.env
    require_room(session, ROOM_GREEN_PIRATES, label)
    if is_morph(session.state.pose):
        unmorph(session)
    ensure_beam_ready(session, label=label)

    # 1. Zero-hit moonwalk-safe zigzag descent firing forward Wave+Spazer+Plasma (mod=5) to clear all
    #    Green Space Pirates before contact (pure ~11 HP Crateria heat vs -114 HP before!).
    from super_metroid.routes.rooms.tourian.entry import green_pirates_run_buttons, green_pirates_target_x

    prev_xy = (int(session.state.samus_x), int(session.state.samus_y))
    stall = 0
    for f in range(600):
        st = check_alive_and_room(session, (ROOM_GREEN_PIRATES, ROOM_STATUES_HALLWAY), label=label)
        if st.room_id == ROOM_STATUES_HALLWAY or st.door_transition:
            return wait_ordinary_room(session, ROOM_STATUES_HALLWAY, settle_frames=_DOOR_SETTLE, label=label)
        if st.samus_y >= 1665 and st.vertical_direction == 0 and st.samus_x >= 150:
            break
        stall = stall + 1 if abs(st.samus_x - prev_xy[0]) <= 1 and abs(st.samus_y - prev_xy[1]) <= 1 else 0
        prev_xy = (int(st.samus_x), int(st.samus_y))
        tx = green_pirates_target_x(st.samus_y)
        btns = list(green_pirates_run_buttons(st, tx))
        want_r = tx > st.samus_x
        facing_ok = (want_r and st.facing_right) or ((not want_r) and st.facing_left)
        if facing_ok and st.vertical_direction == 0 and (f % 5 == 0):
            btns.append("X")
        if stall >= 18 and (stall % 20) < 8:
            btns.append("A")
        hold(session, 1, *btns, reason=f"{label}_drop")

    # 2. Clear any Green Space Pirate blocking the bottom corridor with Spazer+Plasma, then open r102 c14 Red door!
    if read_room_tile_type(env, 102, 14) != 0:
        for _ in range(60):
            if session.state.samus_x <= 172:
                break
            hold(session, 1, "LEFT", reason=f"{label}_back")
        hold(session, 2, "RIGHT", reason=f"{label}_face")
        # Fire 3 Wave+Spazer+Plasma bursts to vaporize any pirate standing in front of the door!
        for _ in range(3):
            hold(session, 2, "RIGHT", "X", reason=f"{label}_clear_pirate")
            hold(session, 8, "RIGHT", reason=f"{label}_clear_pirate_w")
        # Now fire 1 Super and wait up to 55f for cap to finish opening before ever retrying.
        for _attempt in range(3):
            if read_room_tile_type(env, 102, 14) == 0:
                break
            if session.state.super_missiles >= 1:
                fast_select_weapon(session, 2, label=f"{label}_sel_s")
                s0 = int(session.state.super_missiles)
                for _ in range(12):
                    if int(session.state.super_missiles) < s0 or read_room_tile_type(env, 102, 14) == 0:
                        break
                    hold(session, 2, "RIGHT", "X", reason=f"{label}_fire_s")
                    hold(session, 2, "RIGHT", reason=f"{label}_fire_sw")
                fast_select_weapon(session, 0, label=f"{label}_beam_s")
                for _ in range(55):
                    if read_room_tile_type(env, 102, 14) == 0:
                        break
                    hold(session, 1, reason=f"{label}_wait_s")
            elif session.state.missiles >= 5:
                fast_select_weapon(session, 1, label=f"{label}_sel_m")
                for _ in range(8):
                    if read_room_tile_type(env, 102, 14) == 0:
                        break
                    hold(session, 2, "RIGHT", "X", reason=f"{label}_fire_m")
                    hold(session, 12, reason=f"{label}_wait_m")
                fast_select_weapon(session, 0, label=f"{label}_beam_m")
                break

    return beam_door_exit(
        session,
        ROOM_STATUES_HALLWAY,
        "RIGHT",
        label=label,
        shoot_y=(1632, 1690),
        keep_y=1670,
        settle_frames=_DOOR_SETTLE,
        allowed_rooms=(ROOM_GREEN_PIRATES, ROOM_STATUES_HALLWAY),
    )


def play_sn_statues_hallway_to_statues(session: ControllerSession) -> SuperMetroidState:
    """Statues Hallway (0xA5ED -> 0xA66A): arm-pumped Speed Booster east sprint to Statues."""
    from super_metroid.routes.rooms.tourian.entry import play_statues_hallway_sprint

    return play_statues_hallway_sprint(session)


__all__ = [
    # Act 7: Crateria -> Kraid Boss #4 (skip empty 0xA6E2) -> Gunship Refill -> Statues
    "play_sn_kihunter_to_red_elevator",
    "play_sn_red_elevator_to_caterpillar",
    "play_sn_caterpillar_to_hellway",
    "play_sn_hellway_to_red_tower",
    "play_sn_red_tower_to_bat",
    "play_sn_bat_to_below_spazer",
    "play_sn_below_spazer_to_west",
    "play_sn_west_tunnel_to_glass",
    "play_sn_glass_to_east",
    "play_sn_east_tunnel_to_warehouse",
    "play_sn_warehouse_to_zeela",
    "play_sn_zeela_to_kihunter",
    "play_sn_kihunter_to_baby_kraid",
    "play_sn_baby_kraid_to_eye",
    "play_sn_eye_to_kraid",
    "play_sn_kraid_boss4_left_exit",
    "play_sn_eye_to_baby_kraid",
    "play_sn_baby_kraid_return",
    "play_sn_kihunter_to_zeela",
    "play_sn_zeela_to_warehouse",
    "play_sn_warehouse_to_east_tunnel",
    "play_sn_east_tunnel_return",
    "play_sn_glass_return",
    "play_sn_west_tunnel_return",
    "play_sn_below_spazer_return",
    "play_sn_skree_return_to_red_tower",
    "play_sn_red_tower_to_hellway",
    "play_sn_hellway_to_caterpillar",
    "play_sn_caterpillar_to_red_elevator",
    "play_sn_red_elevator_to_crateria",
    "play_sn_crateria_kihunter_to_tube",
    "play_sn_crateria_tube_to_landing",
    "play_sn_landing_gunship_to_parlor",
    "play_sn_parlor_to_terminator",
    "play_sn_terminator_to_green_pirates",
    "play_sn_green_pirates_to_statues",
    "play_sn_statues_hallway_to_statues",
    # Act 8: Tourian + Suitless Mother Brain
    "play_sn_big_boy_freeze_skip",
    "play_sn_dust_torizo",
    "play_sn_dust_torizo_etank",
    "play_sn_eye_door_to_rinka",
    "play_sn_hopper_room",
    "play_sn_metroid_room_1",
    "play_sn_metroid_room_2",
    "play_sn_metroid_room_3",
    "play_sn_metroid_room_4",
    "play_sn_mother_brain",
    "play_sn_rinka_shaft_to_mb",
    "play_sn_seaweed_direct_to_eye",
    "play_sn_seaweed_from_recharge_to_eye",
    "play_sn_seaweed_to_recharge",
    "play_sn_statues_to_tourian",
    "play_sn_tourian_first_room",
    "play_sn_tourian_recharge",
]
