"""Tourian entry controllers: Green Pirates Shaft (0x99BD) and Tourian First Room (0xDAAE).

- ``play_green_pirates_to_statues`` replaces the V5 Brinstar Reserve + Early
  Supers detour (row 310, 10,469f) with a direct moonwalk-safe zigzag descent
  and 1-Super (or 5-Missile fallback) red door open into Statues Hallway (0xA5ED).
- ``play_tourian_first_room_direct`` replaces the Upper Tourian Save Room
  detour (rows 313-315) with a direct drop to Metroid Room 1 (0xDAE1).
"""

from __future__ import annotations

from super_metroid.ram import (
    GameplayPhase,
    SuperMetroidState,
    read_wram_u16,
)
from super_metroid.routes.controller_common import (
    CROUCH_POSES,
    ITEM_SPACE_JUMP,
    POSE_ELEVATOR,
    beam_door_exit,
    board_elevator,
    check_alive_and_room,
    ensure_beam_ready,
    fast_select_weapon,
    fly_gates,
    hold,
    is_morph,
    moonwalk_steer,
    morph_pose_confirmed,
    read_room_tile_type,
    require_room,
    run_corridor_to_door,
    select_weapon,
    stand_fully,
    wait_ordinary_room,
)
from super_metroid.routes.rooms.room_ids import (
    ROOM_CRATERIA_KIHUNTER,
    ROOM_LANDING_SITE,
    ROOM_PARLOR,
    ROOM_TERMINATOR,
)
from super_metroid.routes.runtime import ControllerSession
from super_metroid.routes.skills.door_exit import (
    HorizontalDoorExitConfig,
    ShortHopRule,
    dash_exit_horizontal,
)

ROOM_CRATERIA_TUBE = 0x95D4
ROOM_GREEN_PIRATES = 0x99BD
ROOM_STATUES_HALLWAY = 0xA5ED
ROOM_STATUES_ROOM = 0xA66A
ROOM_TOURIAN_FIRST = 0xDAAE
ROOM_METROID_1 = 0xDAE1
_POSE_ELEVATOR = POSE_ELEVATOR
_PLM_RED_DOOR_LEFT_FACING = 0xC88A


def green_pirates_red_door_locked(env: object) -> bool:
    """True while the bottom-east red door PLM (0xC88A) is still present/locked."""
    for slot in range(40):
        if read_wram_u16(env, 0x1C37 + 2 * slot) == _PLM_RED_DOOR_LEFT_FACING:
            return True
    return False


def check_green_pirates_entry(
    state: SuperMetroidState,
    *,
    red_door_open: bool = False,
) -> list[str]:
    """Return entry/resource guard failure reasons for Green Pirates direct descent."""
    failures: list[str] = []
    if state.room_id != ROOM_GREEN_PIRATES:
        failures.append(f"expected room 0x{ROOM_GREEN_PIRATES:04X}, got 0x{state.room_id:04X}")
    if state.health <= 0 or state.phase is GameplayPhase.DEATH_OR_GAME_OVER:
        failures.append(f"samus not alive (E={state.health}, phase={state.phase.value})")
    if state.game_state != 8:
        failures.append(f"expected ordinary game_state=8, got {state.game_state}")
    if not red_door_open and state.super_missiles < 1 and state.missiles < 5:
        failures.append(
            f"need Super >= 1 or Missiles >= 5 for bottom-east red door "
            f"(S={state.super_missiles}, M={state.missiles})"
        )
    return failures


def green_pirates_target_x(y: int) -> int:
    """Open zigzag gap x-target for Green Pirates Shaft (0x99BD) rows 74..106."""
    if y < 1212:
        return 64
    if y < 1292:
        return 196
    if y < 1372:
        return 64
    if y < 1452:
        return 196
    if y < 1532:
        return 64
    if y < 1612:
        return 196
    return 210


def green_pirates_run_buttons(state: SuperMetroidState, target_x: int) -> tuple[str, ...]:
    """Moonwalk-safe horizontal run toward ``target_x``."""
    dx = target_x - state.samus_x
    if abs(dx) <= 4:
        return ()
    want_right = dx > 0
    direction = "RIGHT" if want_right else "LEFT"
    if state.vertical_direction == 0 and (
        (want_right and not state.facing_right) or ((not want_right) and not state.facing_left)
    ):
        return (direction,)
    return (direction, "B")


def play_green_pirates_to_statues(session: ControllerSession) -> SuperMetroidState:
    """Green Pirates Shaft (0x99BD) direct descent + 1-Super red door -> Statues Hallway (0xA5ED).

    Descends the alternating zigzag shaft ledges moonwalk-safely, opens the
    bottom-east red door (PLM ``0xC88A``) with 1 Super Missile (falling back to
    5 Missiles if Supers == 0), cancels back to beam, and enters settled Statues
    Hallway (``0xA5ED``).
    """
    label = "green_pirates_to_statues"
    env = session.env
    door_open0 = not green_pirates_red_door_locked(env)
    failures = check_green_pirates_entry(session.state, red_door_open=door_open0)
    if failures:
        raise RuntimeError(f"{label}: entry guard failed: {'; '.join(failures)}")

    def _check_alive_and_room(phase: str) -> SuperMetroidState:
        st = session.state
        if st.health <= 0 or st.phase is GameplayPhase.DEATH_OR_GAME_OVER:
            raise RuntimeError(f"{label}[{phase}]: Samus died at ({st.samus_x},{st.samus_y})")
        if st.room_id not in (ROOM_GREEN_PIRATES, ROOM_STATUES_HALLWAY):
            raise RuntimeError(
                f"{label}[{phase}]: exited to wrong room 0x{st.room_id:04X} "
                f"from ({st.samus_x},{st.samus_y})"
            )
        return st

    if session.state.selected_item != 0:
        fast_select_weapon(session, 0, label=f"{label}_init")
    if is_morph(session.state.pose) or session.state.pose in CROUCH_POSES:
        stand_fully(session, label=f"{label}_entry")

    # Phase 1: Moonwalk-safe zigzag descent to bottom floor (r106, y=1675).
    prev_xy = (session.state.samus_x, session.state.samus_y)
    stall = 0
    for _ in range(560):
        s = _check_alive_and_room("descent")
        if s.room_id == ROOM_STATUES_HALLWAY:
            return wait_ordinary_room(session, ROOM_STATUES_HALLWAY, settle_frames=320, label=label)
        if s.samus_y >= 1668 and s.vertical_direction == 0 and s.samus_x >= 188:
            break
        if abs(s.samus_x - prev_xy[0]) <= 1 and abs(s.samus_y - prev_xy[1]) <= 1:
            stall += 1
        else:
            stall = 0
            prev_xy = (s.samus_x, s.samus_y)
        if stall >= 120:
            raise TimeoutError(
                f"{label}[descent]: stalled {stall}f at ({s.samus_x},{s.samus_y}) pose={s.pose}"
            )
        tx = green_pirates_target_x(s.samus_y)
        btns = green_pirates_run_buttons(s, tx)
        if stall >= 18 and (stall % 20) < 8:
            btns = (*btns, "A")
        hold(session, 1, *btns, reason=f"{label}_desc")
    else:
        s = session.state
        raise TimeoutError(
            f"{label}[descent]: timed out at ({s.samus_x},{s.samus_y}) pose={s.pose}"
        )

    # Phase 2: Open bottom-east red door (PLM 0xC88A) with 1 Super (or 5 Missiles fallback).
    if green_pirates_red_door_locked(env):
        if not session.state.facing_right:
            hold(session, 1, "RIGHT", reason=f"{label}_face_door")
        if session.state.super_missiles >= 1:
            fast_select_weapon(session, 2, label=f"{label}_super")
            s_before = session.state.super_missiles
            for _ in range(3):
                hold(session, 2, "RIGHT", "X", reason=f"{label}_super_fire")
                hold(session, 4, reason=f"{label}_super_wait")
                if session.state.super_missiles < s_before:
                    break
            fast_select_weapon(session, 0, label=f"{label}_cancel")
        elif session.state.missiles >= 5:
            fast_select_weapon(session, 1, label=f"{label}_missile")
            for _ in range(6):
                if not green_pirates_red_door_locked(env):
                    break
                hold(session, 2, "RIGHT", "X", reason=f"{label}_m_fire")
                hold(session, 10, reason=f"{label}_m_wait")
            fast_select_weapon(session, 0, label=f"{label}_cancel")
        else:
            raise RuntimeError(
                f"{label}[red_door]: insufficient ammo (S={session.state.super_missiles}, M={session.state.missiles})"
            )

    # Phase 3: Run right (shooting blue cap if needed) into settled Statues Hallway (0xA5ED).
    for f in range(240):
        s = _check_alive_and_room("door_enter")
        if s.room_id == ROOM_STATUES_HALLWAY:
            return wait_ordinary_room(session, ROOM_STATUES_HALLWAY, settle_frames=320, label=label)
        if not s.facing_right and s.vertical_direction == 0:
            hold(session, 1, "RIGHT", reason=f"{label}_face_r")
            continue
        if f % 14 == 2:
            hold(session, 1, "RIGHT", "X", reason=f"{label}_door_shoot")
        else:
            hold(session, 1, "RIGHT", "B", reason=f"{label}_door_run")
    s = session.state
    raise TimeoutError(
        f"{label}[door_enter]: timed out before 0x{ROOM_STATUES_HALLWAY:04X} at "
        f"({s.samus_x},{s.samus_y}) pose={s.pose}"
    )


def play_tourian_first_room_direct(session: ControllerSession) -> SuperMetroidState:
    """Tourian First Room elevator → Metroid Room 1 (0xDAE1) without Save Room.

    Preloads LEFT+B through elevator release, performs a midair morph-thread past
    the r45/r49/r53 ledges without touching r53 or the acid pit, unmorphs onto
    the r58 platform, and jumps/shoots directly into Metroid Room 1.
    """
    label = "tourian_first_room_direct"
    require_room(session, ROOM_TOURIAN_FIRST, label)

    # Ride the arriving elevator down, preloading LEFT+B so movement starts on the
    # very first controllable frame (pose leaves POSE_ELEVATOR at y=680).
    for _ in range(700):
        st = session.state
        if st.pose != POSE_ELEVATOR and st.samus_y < 60000:
            break
        hold(session, 1, "LEFT", "B", reason=f"{label}_elev_ride")
    else:
        raise TimeoutError(f"{label}: elevator did not settle: {session.state}")

    if session.state.selected_item != 0:
        hold(session, 1, "LEFT", "B", "Y", reason=f"{label}_cancel_weapon")

    # Midair morph-thread past r45 (y=735), r49 (x>=128), and r53 (x<=111),
    # landing cleanly on r58 (y=907) and jumping/shooting straight into (19, 907).
    for k in range(420):
        st = check_alive_and_room(session, (ROOM_TOURIAN_FIRST, ROOM_METROID_1), label=label)
        if st.room_id == ROOM_METROID_1 or st.game_state != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_METROID_1, settle_frames=320, label=label)
        x, y = st.samus_x, st.samus_y
        if y > 915:
            # Acid-pit recovery fallback (works with or without Space Jump).
            if is_morph(st.pose) or st.pose in CROUCH_POSES:
                hold(session, 1, "UP", "LEFT", reason=f"{label}_acid_stand")
                continue
            rising = st.vertical_direction == 1
            can_start = st.vertical_direction == 0 and (k % 20) < 14
            sj = bool(st.equipped_items & ITEM_SPACE_JUMP) and st.vertical_direction == 2 and (k % 10) < 3
            if rising or can_start or sj:
                btns: tuple[str, ...] = ("A",) if x < 82 else ("LEFT", "B", "A")
            else:
                btns = ("RIGHT", "B") if x < 78 else ("LEFT", "B")
            hold(session, 1, *btns, reason=f"{label}_acid_rec")
            continue
        if k in (20, 22):
            hold(session, 1, "DOWN", reason=f"{label}_morph")
        elif k == 21:
            hold(session, 1, reason=f"{label}_morph_gap")
        elif y <= 698:
            pump_e = st.vertical_direction == 0 and (k % 2 == 0)
            hold(session, 1, "LEFT", "B", *(("L",) if pump_e else ()), reason=f"{label}_step_off")
        elif y < 785:
            if x < 115:
                hold(session, 1, "RIGHT", "B", reason=f"{label}_r49_r")
            elif x > 117:
                hold(session, 1, "LEFT", reason=f"{label}_r49_l")
            else:
                hold(session, 1, reason=f"{label}_r49_c")
        elif y < 872:
            if x < 130:
                hold(session, 1, "RIGHT", "B", reason=f"{label}_r53_r")
            else:
                hold(session, 1, reason=f"{label}_r53_c")
        elif is_morph(st.pose) or st.pose in CROUCH_POSES:
            hold(session, 1, "UP", "LEFT", reason=f"{label}_unmorph")
        else:
            shoot = (k % 3 == 1) and y >= 870 and (x >= 112 or x <= 62)
            hop = (st.vertical_direction == 0 and 60 <= x <= 114) or (
                st.vertical_direction == 1 and y > 880
            )
            pump = (not hop) and (not shoot) and st.vertical_direction == 0 and (k % 2 == 0)
            hold(
                session, 1, "LEFT", "B",
                *(("A",) if hop else ()), *(("X",) if shoot else ()), *(("L",) if pump else ()),
                reason=f"{label}_door",
            )
    raise TimeoutError(f"{label}: Metroid Room 1 door missed: {session.state}")


# ---------------------------------------------------------------------------
# Post-Ridley Crateria -> G4 Statues -> Tourian First Room (r305..r312)
# ---------------------------------------------------------------------------


def _shoot_up_clear(
    session: ControllerSession, row: int, col: int, *, target_x: int, label: str, timeout: int = 140
) -> None:
    env = session.env
    for f in range(timeout):
        if read_room_tile_type(env, row, col) == 0:
            return
        st = session.state
        if is_morph(st.pose) or st.pose in CROUCH_POSES:
            stand_fully(session, label=f"{label}_stand")
            continue
        if abs(target_x - st.samus_x) > 6:
            hold(session, 1, *moonwalk_steer(st, target_x, tol=6, dash=False), reason=f"{label}_align")
        else:
            jump = st.vertical_direction == 0 and (f % 18 < 6)
            hold(session, 1, "UP", *(("A",) if jump else ()), *(("X",) if f % 4 == 1 else ()), reason=f"{label}_up")
    raise TimeoutError(f"{label}: tile ({row},{col}) still 0x{read_room_tile_type(env, row, col):X}")


def play_crateria_kihunter_return(session: ControllerSession) -> SuperMetroidState:
    """Crateria Kihunter Room (0x948C -> 0x95D4): climb shaft, shoot ceiling cap, sprint west."""
    label = "crateria_kihunter_return"
    require_room(session, ROOM_CRATERIA_KIHUNTER, label)
    if not (session.state.equipped_items & ITEM_SPACE_JUMP):
        raise RuntimeError(f"{label}: Space Jump required")
    ensure_beam_ready(session, label=label)
    fly_gates(
        session,
        [(344, 605), (408, 515), (344, 460), (396, 370), (344, 290), (376, 254)],
        label=f"{label}_shaft",
        fall_speed=1,
        x_tol=12,
        allowed_rooms=(ROOM_CRATERIA_KIHUNTER,),
    )
    if read_room_tile_type(session.env, 13, 23) != 0:
        for f in range(18):
            if read_room_tile_type(session.env, 13, 23) == 0:
                break
            hold(session, 1, "UP", "A", *(("X",) if f % 3 == 0 else ()), reason=f"{label}_r13_air")
        if read_room_tile_type(session.env, 13, 23) != 0:
            _shoot_up_clear(session, 13, 23, target_x=376, label=f"{label}_r13")
    fly_gates(
        session,
        [(376, 122), (56, None)],
        label=f"{label}_west",
        fall_speed=1,
        x_tol=12,
        allowed_rooms=(ROOM_CRATERIA_KIHUNTER,),
    )
    return beam_door_exit(
        session, ROOM_CRATERIA_TUBE, "LEFT", label=label, shoot_y=(96, 152), keep_y=136,
        allowed_rooms=(ROOM_CRATERIA_KIHUNTER, ROOM_CRATERIA_TUBE),
    )


def play_crateria_tube_return(session: ControllerSession) -> SuperMetroidState:
    """Crateria Tube (0x95D4 -> 0x91F8): arm-pumped west sprint carrying blue speed to Landing Site."""
    label = "crateria_tube_return"
    require_room(session, ROOM_CRATERIA_TUBE, label)
    ensure_beam_ready(session, label=label)
    for frame in range(180):
        st = check_alive_and_room(session, (ROOM_CRATERIA_TUBE, ROOM_LANDING_SITE), label=label)
        if st.room_id == ROOM_LANDING_SITE or st.game_state != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_LANDING_SITE, settle_frames=340, label=label)
        if st.vertical_direction == 0 and not st.facing_left:
            hold(session, 1, "LEFT", reason=f"{label}_turn")
            continue
        shoot = frame in (0, 6) or (st.samus_x <= 56 and st.velocity_x == 0 and frame % 6 == 1)
        # Only arm-pump once Speed Booster is already active so sc=3->4 ticks on time into R178!
        pump = st.speed_boosting and (frame % 2 == 1) and st.vertical_direction == 0 and not shoot
        hold(
            session, 1, "LEFT", "B",
            *(("L",) if pump else ()), *(("X",) if shoot else ()),
            reason=label,
        )
    raise TimeoutError(f"{label}: timed out at ({session.state.samus_x},{session.state.samus_y})")


def play_landing_site_direct(session: ControllerSession) -> SuperMetroidState:
    """Landing Site (0x91F8 -> 0x92FD): west sprint skipping Gunship (diagnostic/alt)."""
    label = "landing_site_direct"
    require_room(session, ROOM_LANDING_SITE, label)
    cfg = HorizontalDoorExitConfig(
        direction="LEFT",
        hop_rules=(
            ShortHopRule(
                (1195, 1275), min_y=1151, release_y=1085, max_hold_frames=14, label="gunship_mound"
            ),
        ),
        shoot_x_range=(20, 240),
        shoot_y_range=(1135, 1220),
        shoot_aim="R",
        shoot_every=0,
        carry_momentum=True,
        timeout=380,
        allowed_rooms=(ROOM_LANDING_SITE, ROOM_PARLOR),
    )
    return dash_exit_horizontal(session, ROOM_PARLOR, cfg, label=label)


def play_landing_site_gunship_refill(session: ControllerSession) -> SuperMetroidState:
    """Landing Site (0x91F8 -> 0x92FD): fast Speed Booster approach + Gunship full refill + west sprint."""
    label = "landing_site_gunship_refill"
    require_room(session, ROOM_LANDING_SITE, label)
    if not (session.state.equipped_items & ITEM_SPACE_JUMP):
        raise RuntimeError(f"{label}: Space Jump required")
    ensure_beam_ready(session, label=label)

    # 1. Sprint west to x~1340 (east of Gunship hull), hop onto roof (y<=1084), then sprint left to hatch (1152).
    for _ in range(220):
        st = check_alive_and_room(session, (ROOM_LANDING_SITE,), label=label)
        if st.samus_x <= 1340:
            break
        hold(session, 1, *moonwalk_steer(st, 1152, tol=4, dash=True), reason=f"{label}_approach")
    fly_gates(
        session,
        [(1260, 1084)],
        label=f"{label}_board_jump",
        fall_speed=1,
        x_tol=12,
        allowed_rooms=(ROOM_LANDING_SITE,),
    )
    # 2. Center on Gunship hatch (1152, 1088) and send a clean fresh DOWN press from standing pose.
    entered_ship = False
    down_cd = 0
    for _ in range(260):
        st = check_alive_and_room(session, (ROOM_LANDING_SITE,), label=label)
        if st.pose == POSE_ELEVATOR:
            entered_ship = True
            if st.samus_y >= 1110:
                break
            hold(session, 1, reason=f"{label}_ship_wait")
            continue
        if down_cd > 0:
            down_cd -= 1
            hold(session, 1, reason=f"{label}_ship_wait")
            continue
        if is_morph(st.pose) or st.pose in CROUCH_POSES:
            hold(session, 2, "UP", reason=f"{label}_ship_stand")
            down_cd = 3
            continue
        dx = 1152 - st.samus_x
        if abs(dx) > 3:
            hold(session, 1, *moonwalk_steer(st, 1152, tol=3, dash=abs(dx) > 16), reason=f"{label}_ship_align")
        elif st.vertical_direction == 0:
            hold(session, 2, "DOWN", reason=f"{label}_ship_down")
            down_cd = 8
        else:
            hold(session, 1, reason=f"{label}_ship_land")
    if not entered_ship:
        raise TimeoutError(f"{label}: did not enter Gunship at ({session.state.samus_x},{session.state.samus_y}) p={session.state.pose}")

    # 3. Wait full E/M/S/PB refill, decline Save prompt once box opens (+26f -> RIGHT -> A), and step off.
    refilled = False
    declined = False
    after_refill = 0
    for _ in range(1400):
        st = check_alive_and_room(session, (ROOM_LANDING_SITE,), label=label)
        full = (
            st.health >= st.max_health
            and st.missiles >= st.max_missiles
            and st.super_missiles >= st.max_super_missiles
            and st.power_bombs >= st.max_power_bombs
        )
        if full:
            refilled = True
        if refilled and st.pose != POSE_ELEVATOR:
            break
        if refilled and st.samus_y <= 1094:
            hold(session, 1, "LEFT", "B", reason=f"{label}_ship_exit")
            continue
        if refilled and st.samus_y >= 1130:
            if not declined:
                after_refill += 1
                if after_refill < 26:
                    hold(session, 1, reason=f"{label}_save_open")
                else:
                    hold(session, 2, "RIGHT", reason=f"{label}_save_no_r")
                    hold(session, 2, reason=f"{label}_save_no_w")
                    hold(session, 2, "A", reason=f"{label}_save_no_a")
                    declined = True
                    after_refill = 0
            else:
                after_refill += 1
                if after_refill >= 180:
                    declined = False
                    after_refill = 0
                hold(session, 1, reason=f"{label}_save_rise")
        else:
            hold(session, 1, reason=f"{label}_refill_wait")
    else:
        raise TimeoutError(f"{label}: Gunship sequence timed out at ({session.state.samus_x},{session.state.samus_y}) p={session.state.pose}")

    # 4. Sprint west across the flat lower ground to Parlor lower-left door (0, 70..73).
    return run_corridor_to_door(
        session, ROOM_LANDING_SITE, ROOM_PARLOR, "LEFT",
        label=f"{label}_west", door_x=24, shoot_range=220, timeout=360,
    )


def play_parlor_to_terminator(session: ControllerSession) -> SuperMetroidState:
    """Parlor and Alcatraz (0x92FD -> 0x990D): fast upper crossing + bomb c15 if needed -> Terminator."""
    label = "parlor_to_terminator"
    require_room(session, ROOM_PARLOR, label)
    if not (session.state.equipped_items & ITEM_SPACE_JUMP):
        raise RuntimeError(f"{label}: Space Jump required")
    ensure_beam_ready(session, label=label)
    env = session.env

    # 1. Fly cleanly over c56..63 rock hump (x=896..1023, y<=88) and cross top hall to c17 (x~290).
    fly_gates(
        session,
        [(960, 86), (290, 126)],
        label=f"{label}_cross",
        fall_speed=1,
        x_tol=14,
        allowed_rooms=(ROOM_PARLOR,),
    )
    # 2. If r09 c15 bomb wall is intact, land on r10 ledge (c17..22), morph, and bomb through c15!
    if read_room_tile_type(env, 9, 15) != 0 or read_room_tile_type(env, 7, 15) != 0:
        for _ in range(60):
            st = check_alive_and_room(session, (ROOM_PARLOR,), label=label)
            if st.vertical_direction == 0 and st.samus_y >= 132:
                break
            hold(session, 1, *moonwalk_steer(st, 278, tol=6, dash=False), reason=f"{label}_land_c15")
        morph_pose_confirmed(session, label=f"{label}_morph")
        bomb_cd = 0
        for _ in range(200):
            st = check_alive_and_room(session, (ROOM_PARLOR,), label=label)
            if st.samus_x <= 220:
                break
            if read_room_tile_type(env, 9, 15) == 0:
                hold(session, 1, "LEFT", reason=f"{label}_roll_c15")
            elif st.samus_x > 266:
                hold(session, 1, "LEFT", reason=f"{label}_app_c15")
            elif bomb_cd <= 0:
                hold(session, 2, "X", reason=f"{label}_bomb_c15")
                bomb_cd = 46
            else:
                hold(session, 1, reason=f"{label}_wait_c15")
                bomb_cd -= 1
        stand_fully(session, label=f"{label}_stand_c15")

    return beam_door_exit(
        session, ROOM_TERMINATOR, "LEFT", label=label, shoot_y=(96, 152), keep_y=136,
        allowed_rooms=(ROOM_PARLOR, ROOM_TERMINATOR),
    )


def play_terminator_to_green_pirates(session: ControllerSession) -> SuperMetroidState:
    """Terminator Room (0x990D -> 0x99BD): searched arm-pump down-ramp sprint to Green Pirates."""
    from super_metroid.routes.skills.beam import BeamSpec, play_door_leg, with_pumps

    label = "terminator_to_green_pirates"
    require_room(session, ROOM_TERMINATOR, label)
    ensure_beam_ready(session, label=label)
    st0 = session.state
    cap_addr = 0x10002 + 2 * (38 * 96 + 1)
    chords = with_pumps((
        "-", "L", "L+B", "L+A", "L+B+A", "L+D", "L+D+A", "L+X", "L+B+X", "L+B+l+X", "L+A+B+X",
    ))
    try:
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
            max_frames=235,
            extra_frames=8,
            no_damage=True,
            watch=((cap_addr, 0x1000),),
            reward=((cap_addr, 0x1000, 8, 120.0), (cap_addr, 0x1000, 0, 240.0)),
            smooth=False,
        )
        return play_door_leg(session, (spec,), ROOM_GREEN_PIRATES, label=label, settle_frames=320, keep=8)
    except (RuntimeError, TimeoutError):
        pass
    for frame in range(360):
        st = check_alive_and_room(session, (ROOM_TERMINATOR, ROOM_GREEN_PIRATES), label=label)
        if st.room_id == ROOM_GREEN_PIRATES or st.game_state != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_GREEN_PIRATES, settle_frames=320, label=label)
        if st.vertical_direction == 0 and not st.facing_left:
            hold(session, 1, "LEFT", reason=f"{label}_turn")
            continue
        if st.vertical_direction == 0 and st.movement_type == 21 and st.samus_x <= 56:
            hold(session, 3, "RIGHT", reason=f"{label}_back")
            hold(session, 2, "LEFT", "X", reason=f"{label}_shot")
            continue
        shoot = st.samus_x <= 240 and st.samus_y >= 595 and (frame % 7 == 0)
        hold(session, 1, "LEFT", "B", *(("X",) if shoot else ()), reason=label)
    raise TimeoutError(f"{label}: timed out at ({session.state.samus_x},{session.state.samus_y})")


def green_pirates_fast_target_x(y: int) -> int:
    """Tightened inner-edge zigzag x-targets (informed by 3653M) for Green Pirates Shaft."""
    if y < 1200:
        return 84
    if y < 1280:
        return 184
    if y < 1360:
        return 84
    if y < 1440:
        return 184
    if y < 1520:
        return 84
    if y < 1600:
        return 188
    return 216


def play_green_pirates_fast(session: ControllerSession) -> SuperMetroidState:
    """Green Pirates Shaft (0x99BD -> 0xA5ED): live-probed zero-damage zigzag + immediate midair Super."""
    from super_metroid.routes.skills.race import RolloutSession

    label = "green_pirates_fast"
    env = session.env
    door_open0 = not green_pirates_red_door_locked(env)
    failures = check_green_pirates_entry(session.state, red_door_open=door_open0)
    if failures:
        raise RuntimeError(f"{label}: entry guard failed: {'; '.join(failures)}")
    ensure_beam_ready(session, label=label)

    ledge_ys = (1163, 1243, 1323, 1403, 1483, 1563)

    def _run_desc(sess: ControllerSession, turn_dy: int, super_y: int, lim: int = 470) -> bool:
        prev_xy = (sess.state.samus_x, sess.state.samus_y)
        stall = 0
        sel_cd = 0
        fire_cd = 0
        s0 = sess.state.super_missiles
        for frame in range(lim):
            st = check_alive_and_room(sess, (ROOM_GREEN_PIRATES, ROOM_STATUES_HALLWAY), label=label)
            if st.room_id == ROOM_STATUES_HALLWAY or st.game_state != 8 or st.door_transition:
                return True
            if abs(st.samus_x - prev_xy[0]) <= 1 and abs(st.samus_y - prev_xy[1]) <= 1:
                stall += 1
            else:
                stall = 0
                prev_xy = (st.samus_x, st.samus_y)
            if stall >= 90:
                return False
            x, y = st.samus_x, st.samus_y
            locked = green_pirates_red_door_locked(env)
            fired = st.super_missiles < s0
            if y >= super_y and locked and st.super_missiles >= 1 and not fired:
                if st.selected_item != 2:
                    if sel_cd == 0:
                        hold(sess, 1, "RIGHT", "B", "SELECT", reason=f"{label}_sel_s")
                        sel_cd = 2
                    else:
                        sel_cd -= 1
                        hold(sess, 1, "RIGHT", "B", reason=f"{label}_sel_w")
                    continue
                if sel_cd > 0:
                    sel_cd -= 1
                if x >= 214:
                    hold(sess, 1, "LEFT", reason=f"{label}_door_bk")
                    continue
                if not st.facing_right or st.pose in (135, 136):
                    hold(sess, 1, "RIGHT", "B", reason=f"{label}_door_fr")
                    continue
                if fire_cd == 0:
                    hold(sess, 1, "RIGHT", "B", "X", reason=f"{label}_super_fire")
                    if sess.state.super_missiles < s0:
                        fire_cd = 16
                else:
                    fire_cd -= 1
                    hold(sess, 1, "RIGHT", "B", reason=f"{label}_super_fly")
                continue
            if y >= super_y and (fired or not locked):
                if st.selected_item != 0:
                    hold(sess, 1, "RIGHT", "B", "Y", reason=f"{label}_cancel")
                elif not locked and frame % 5 == 2:
                    hold(sess, 1, "RIGHT", "B", "X", reason=f"{label}_blue_shot")
                elif st.vertical_direction == 0 and frame % 2 == 0:
                    hold(sess, 1, "RIGHT", "B", "L", reason=f"{label}_door_pump")
                else:
                    hold(sess, 1, "RIGHT", "B", reason=f"{label}_door_run")
                continue
            band = 6
            for i, ly in enumerate(ledge_ys):
                if y < ly + 78:
                    band = i
                    break
            if band < 6:
                ly = ledge_ys[band]
                going_r = (band % 2 == 1)
                want_r = (not going_r) if (y >= ly + turn_dy) else going_r
            else:
                want_r = True
            d = "RIGHT" if want_r else "LEFT"
            if st.vertical_direction == 0 and ((want_r and not st.facing_right) or ((not want_r) and not st.facing_left)):
                btns: tuple[str, ...] = (d,)
            else:
                sh = (frame % 6 == 1) and y < 1565 and st.selected_item == 0
                pump = (frame % 2 == 0) and st.vertical_direction == 0 and not sh
                btns = (d, "B") + (("L",) if pump else ()) + (("X",) if sh else ())
            if stall >= 16 and (stall % 18) < 7:
                btns = (*btns, "A")
            if y >= 1565 and st.selected_item != 2 and st.super_missiles >= 1 and locked and not fired and sel_cd == 0:
                btns = (*btns, "SELECT")
                sel_cd = 2
            elif sel_cd > 0:
                sel_cd -= 1
            if fire_cd > 0:
                fire_cd -= 1
            hold(sess, 1, *btns, reason=f"{label}_desc")
        return False

    # Probe live snapshot for fastest zero-damage zigzag + midair Super timing.
    snap0 = env.em.get_state()
    e0 = session.state.health
    s0 = session.state.super_missiles
    best: tuple[int, int, int, int] | None = None
    try:
        for turn_dy, super_y in ((4, 1620), (3, 1620), (5, 1620), (2, 1620), (6, 1630)):
            env.em.set_state(snap0)
            env.data.update_ram()
            p = RolloutSession(env)
            cap_f = (best[1] + 20) if (best is not None and best[0] == 0) else 470
            if _run_desc(p, turn_dy, super_y, lim=cap_f) and p.state.super_missiles >= s0 - 1:
                dmg = max(0, e0 - p.state.health)
                cand = (dmg, p.frame, turn_dy, super_y)
                if best is None or cand < best:
                    best = cand
    finally:
        env.em.set_state(snap0)
        env.data.update_ram()
    if best is not None:
        _, bf, dy_w, sy_w = best
        if _run_desc(session, dy_w, sy_w, lim=bf + 15):
            return wait_ordinary_room(session, ROOM_STATUES_HALLWAY, settle_frames=320, label=label)
    if _run_desc(session, 6, 1630, lim=520):
        return wait_ordinary_room(session, ROOM_STATUES_HALLWAY, settle_frames=320, label=label)

    # Fallback if red door still locked (e.g. 0 Supers -> 5 Missiles fallback) or stalled.
    if green_pirates_red_door_locked(env):
        if session.state.samus_x >= 210:
            hold(session, 4, "LEFT", reason=f"{label}_fb_bk")
        if not session.state.facing_right:
            hold(session, 1, "RIGHT", reason=f"{label}_face_door")
        if session.state.super_missiles >= 1:
            fast_select_weapon(session, 2, label=f"{label}_super")
            s_before = session.state.super_missiles
            for _ in range(3):
                hold(session, 2, "RIGHT", "X", reason=f"{label}_super_fire")
                hold(session, 4, reason=f"{label}_super_wait")
                if session.state.super_missiles < s_before:
                    break
        elif session.state.missiles >= 5:
            fast_select_weapon(session, 1, label=f"{label}_missile")
            for _ in range(6):
                if not green_pirates_red_door_locked(env):
                    break
                hold(session, 2, "RIGHT", "X", reason=f"{label}_m_fire")
                hold(session, 10, reason=f"{label}_m_wait")
    if session.state.selected_item != 0:
        fast_select_weapon(session, 0, label=f"{label}_cancel")
    return beam_door_exit(
        session, ROOM_STATUES_HALLWAY, "RIGHT", label=label, shoot_y=(1632, 1690),
        allowed_rooms=(ROOM_GREEN_PIRATES, ROOM_STATUES_HALLWAY),
    )


def play_statues_hallway_sprint(session: ControllerSession) -> SuperMetroidState:
    """Statues Hallway (0xA5ED -> 0xA66A): arm-pumped Speed Booster east sprint + early door shot + sill vault.

    Races a small grid of ``(pump_parity, shoot_x, hop_x)`` candidates on rollouts from the live
    entry so that both full-beam (0x1007) and Wave-only (0x1001) entries open the east cap before
    arrival, vault the c76 sill without bonking, and avoid extra vertical door-scroll frames.
    """
    label = "statues_hallway_sprint"
    require_room(session, ROOM_STATUES_HALLWAY, label)
    ensure_beam_ready(session, label=label)

    def _run_sprint(sess: ControllerSession, *, parity: int, shoot_x: int, hop_x: int) -> bool:
        fired = False
        for frame in range(230):
            st = check_alive_and_room(sess, (ROOM_STATUES_HALLWAY, ROOM_STATUES_ROOM), label=label)
            if st.room_id == ROOM_STATUES_ROOM or st.game_state != 8 or st.door_transition:
                wait_ordinary_room(sess, ROOM_STATUES_ROOM, settle_frames=320, label=label)
                return True
            if st.vertical_direction == 0 and not st.facing_right:
                hold(sess, 1, "RIGHT", reason=f"{label}_turn")
                continue
            if st.vertical_direction == 0 and st.movement_type == 21 and st.samus_x >= 1220:
                hold(sess, 3, "LEFT", reason=f"{label}_back")
                hold(sess, 2, "RIGHT", "X", reason=f"{label}_shot")
                continue
            hop = st.samus_x >= hop_x and st.samus_y > 138 and st.vertical_direction in (0, 1)
            # Fire on a pump frame (suppressing L on that frame) so the previous frame had no L
            # and Samus fires straight horizontally with the camera.
            can_fire = (frame % 2 == parity) or st.samus_x >= 1020
            shoot = ((not fired) and st.samus_x >= shoot_x and can_fire) or (
                st.samus_x >= 1210 and st.velocity_x == 0 and (frame % 7 == 1)
            )
            if shoot:
                fired = True
            pump = (frame % 2 == parity) and st.vertical_direction == 0 and not shoot and not hop
            hold(
                sess, 1, "RIGHT", "B",
                *(("L",) if pump else ()), *(("X",) if shoot else ()), *(("A",) if hop else ()),
                reason=label,
            )
        return False

    env = getattr(session, "env", None)
    if env is not None:
        from super_metroid.routes.skills.race import RecordingRolloutSession

        snap = env.em.get_state()
        best: tuple[int, list] | None = None
        try:
            for parity in (0, 1):
                for shoot_x in (480, 500, 520, 540, 560, 1020):
                    for hop_x in (1095, 1115, 1125):
                        env.em.set_state(snap)
                        env.data.update_ram()
                        cap = RecordingRolloutSession(env)
                        try:
                            ok = _run_sprint(cap, parity=parity, shoot_x=shoot_x, hop_x=hop_x)
                        except (RuntimeError, TimeoutError):
                            ok = False
                        if ok and (best is None or len(cap.actions) < best[0]):
                            best = (len(cap.actions), cap.actions)
        finally:
            env.em.set_state(snap)
            env.data.update_ram()
        if best is not None:
            for act in best[1]:
                session.step(act, label)
            return session.state

    if _run_sprint(session, parity=0, shoot_x=580, hop_x=1115):
        return session.state
    raise TimeoutError(f"{label}: timed out at ({session.state.samus_x},{session.state.samus_y})")


def _reequip_beams_via_pause(session: ControllerSession, want_mask: int, label: str) -> None:
    """Open pause -> Equipment screen and reactively re-equip any collected beam in ``want_mask``."""
    from super_metroid.ram import read_wram_u16
    from super_metroid.routes.controller_common import equip_beams_via_pause

    eq_in = int(session.state.equipped_beams)
    elapsed = equip_beams_via_pause(session, want_mask, exact=False, label=label)
    if elapsed:
        eq_out = read_wram_u16(session.env, 0x09A6)
        print(f"[{label}] re-equipped beams 0x{eq_in:04X} -> 0x{eq_out:04X} in {elapsed}f", flush=True)


def play_statues_room_to_tourian(session: ControllerSession) -> SuperMetroidState:
    """Golden Four Statues Room (0xA66A -> 0xDAAE): trigger unlock, tight drop onto elevator, instant board."""
    label = "statues_room_to_tourian"
    require_room(session, ROOM_STATUES_ROOM, label)
    ensure_beam_ready(session, label=label)

    # 1. Sprint onto center statue floor (x~128, y~171) braking cleanly even on blue-speed entry.
    for _ in range(90):
        st = check_alive_and_room(session, (ROOM_STATUES_ROOM,), label=label)
        if 116 <= st.samus_x <= 136 and st.samus_y >= 165 and st.velocity_x == 0:
            break
        if st.samus_x < 118:
            hold(session, 1, "RIGHT", "B", reason=f"{label}_center_r")
        elif st.samus_x > 134:
            hold(session, 1, "LEFT", reason=f"{label}_center_l")
        else:
            hold(session, 1, reason=f"{label}_center_brake")

    # 1b. If Ice (0x0002) or Spazer (0x0004) were unequipped (e.g., Wave-only Ridley/Maridia),
    # re-equip them now via pause menu so Tourian Metroids and Zebetites have full beams (0x1007).
    st_eq = session.state
    if (int(st_eq.collected_beams) & 0x0006) & ~int(st_eq.equipped_beams):
        _reequip_beams_via_pause(session, 0x1007, label=f"{label}_reequip")

    # 2. Wait for G4 statues to lower, drop tightly past r21 (x=100 until y>=330), steer right in midair to x=124.
    for _ in range(3400):
        st = check_alive_and_room(session, (ROOM_STATUES_ROOM, ROOM_TOURIAN_FIRST), label=label)
        if st.room_id == ROOM_TOURIAN_FIRST:
            return wait_ordinary_room(session, ROOM_TOURIAN_FIRST, settle_frames=360, label=label)
        if st.samus_y >= 408 and st.vertical_direction == 0:
            break
        if st.samus_y < 198:
            if st.samus_x < 114:
                hold(session, 1, "RIGHT", reason=f"{label}_hold_r")
            elif st.samus_x > 138:
                hold(session, 1, "LEFT", reason=f"{label}_hold_l")
            else:
                hold(session, 1, reason=f"{label}_cutscene_wait")
        elif st.samus_y < 330:
            if st.samus_x > 100:
                hold(session, 1, "LEFT", reason=f"{label}_clear_bar")
            elif st.samus_y >= 265 and not st.facing_right:
                # Face right in midair while staying clear of r21 so no turn lag at y=330.
                hold(session, 1, "RIGHT", reason=f"{label}_face_r")
            else:
                hold(session, 1, reason=f"{label}_bar_hold")
        else:
            if st.samus_x < 126:
                hold(session, 1, "RIGHT", "B", reason=f"{label}_drop_align")
            else:
                hold(session, 1, reason=f"{label}_drop_coast")
    else:
        raise TimeoutError(f"{label}: G4 statues floor did not open: {session.state}")

    # 3. Fast stop-and-board onto elevator pad (x=128): coast to zero momentum at x=126..130, then DOWN!
    still_f = 0
    for _ in range(40):
        st = check_alive_and_room(session, (ROOM_STATUES_ROOM, ROOM_TOURIAN_FIRST), label=label)
        if st.room_id == ROOM_TOURIAN_FIRST or st.game_state != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_TOURIAN_FIRST, settle_frames=360, label=label)
        if st.pose == POSE_ELEVATOR:
            break
        if is_morph(st.pose) or st.pose in CROUCH_POSES:
            break
        if st.samus_x < 122:
            still_f = 0
            hold(session, 1, "RIGHT", "B", reason=f"{label}_pad_r")
        elif st.samus_x > 130:
            still_f = 0
            hold(session, 1, "LEFT", reason=f"{label}_pad_l")
        elif 126 <= st.samus_x <= 130 and st.pose in (1, 2):
            still_f += 1
            if still_f >= 2 and st.momentum_x == 0:
                hold(session, 1, "DOWN", reason=f"{label}_pad_down")
            else:
                hold(session, 1, reason=f"{label}_pad_settle")
        elif st.samus_x < 126 and st.pose in (1, 2):
            still_f = 0
            hold(session, 1, "RIGHT", reason=f"{label}_pad_nudge")
        else:
            still_f = 0
            hold(session, 1, reason=f"{label}_pad_rest")

    # Ride elevator to Tourian First Room (or finish boarding via fallback if needed).
    return board_elevator(
        session,
        ROOM_TOURIAN_FIRST,
        pad_x=128,
        direction="DOWN",
        label=label,
        timeout=520,
        settle_frames=360,
    )


# ---------------------------------------------------------------------------
# PRKD no-Space-Jump Crateria return helpers (rows 176, 178, 179)
# ---------------------------------------------------------------------------

_PRKD_CRATERIA_CHORDS = (
    "-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B",
    "L+X", "R+X", "L+B+X", "L+A+X", "L+A+B+X", "U+X", "X",
)


def play_prkd_crateria_kihunter_return(session: ControllerSession) -> SuperMetroidState:
    """PRKD Row 176: Crateria Kihunter Room (0x948C -> 0x95D4) without Space Jump."""
    from super_metroid.routes.rooms.tourian.searched import _runs_west
    from super_metroid.routes.skills.beam import BeamSpec, play_beam, play_door_leg, with_pumps
    from super_metroid.routes.skills.race import best_line, replay_actions

    label = "prkd_crateria_kihunter_return"
    require_room(session, ROOM_CRATERIA_KIHUNTER, label)
    ensure_beam_ready(session, label=label)
    st0 = session.state

    # Race zero-damage LEFT+B sprints carrying
    # speed_counter >= 3 into Crateria Tube (fires an early Wave shot to pre-open the west door,
    # and optionally 1 angled-up Missile to one-shot the swooping Kihunter without stopping).
    def sprint(sess: ControllerSession, door_f: int, mis_f: int | None) -> None:
        e0 = sess.state.health
        for f in range(96):
            st = sess.state
            if st.room_id == ROOM_CRATERIA_TUBE or st.game_state != 8 or st.door_transition:
                break
            if st.vertical_direction == 0 and not st.facing_left:
                hold(sess, 1, "LEFT", reason=f"{label}_west_turn")
                continue
            sel = mis_f is not None and f == mis_f - 10 and st.selected_item == 0
            canc = mis_f is not None and f == mis_f + 3 and st.selected_item != 0
            r_btn = mis_f is not None and (mis_f - 2 <= f <= mis_f)
            shoot = (f == door_f) or (mis_f is not None and f == mis_f)
            hold(
                sess, 1, "LEFT", "B",
                *(("SELECT",) if sel else ()),
                *(("Y",) if canc else ()),
                *(("R",) if r_btn else ()),
                *(("X",) if shoot else ()),
                reason=f"{label}_west_run",
            )
        else:
            raise TimeoutError("missed west door")
        if st.health < e0 or st.speed_counter < 3:
            raise TimeoutError("missed clean west sprint")
        wait_ordinary_room(sess, ROOM_CRATERIA_TUBE, settle_frames=340, label=label)

    def sprint_wave(sess: ControllerSession, aim_from: int, start_f: int) -> None:
        e0 = sess.state.health
        for f in range(96):
            st = sess.state
            if st.room_id == ROOM_CRATERIA_TUBE or st.game_state != 8 or st.door_transition:
                break
            if st.vertical_direction == 0 and not st.facing_left:
                hold(sess, 1, "LEFT", reason=f"{label}_west_turn")
                continue
            btns = ["LEFT", "B"]
            if f >= start_f and (f - start_f) % 2 == 0:
                btns.append("X")
            if f >= aim_from:
                btns.append("R")
            hold(sess, 1, *btns, reason=f"{label}_west_run_wave")
        else:
            raise TimeoutError("missed west door")
        if st.health < e0 or st.speed_counter < 3:
            raise TimeoutError("missed clean west sprint")
        wait_ordinary_room(sess, ROOM_CRATERIA_TUBE, settle_frames=340, label=label)

    # Pass 5 right-wall climb. Wave alone can miss the cap on the original
    # shot frame. Race the shot and door timings through the settled exit.
    def climb(probe: ControllerSession, delay: int, door: int, *, wave_aim: int | None = None) -> None:
        from super_metroid.routes.skills.beam import chord

        for frames, buttons in (
            (9, "R"), (6, "L+A"), (9, "R+A"), (6, "-"),
            (3, "B+R"), (3, "B+R+A"), (15, "L+A"), (3, "L"),
            (3, "U+X"), (3, "B+L"), (3, "B+L+A"), (6, "R+A"),
            (3, "R+A+X"), (12, "B+R"), (3, "B+R+A"), (3, "L+A"),
            (15, "R+A"), (12, "L+A"), (delay, "U"), (3 - delay, "U+X"),
            (9, "B+L"), (3, "B+L+A"), (3, "U+A"), (15, "U+A+X"), (4, "L"),
        ):
            action = chord(buttons)
            for _ in range(frames):
                probe.step(action, reason=f"{label}_right_wall")
        st = probe.state
        if not (348 <= st.samus_x <= 396 and 170 <= st.samus_y <= 192 and st.health >= st0.health):
            raise TimeoutError("missed top ledge")
        if wave_aim is not None:
            sprint_wave(probe, wave_aim, door)
        else:
            sprint(probe, door, 40)

    rw_cands = {
        f"cap{delay}_wave{aim}_s{sf}": lambda probe, d=delay, a=aim, s=sf: climb(probe, d, s, wave_aim=a)
        for delay in (0, 1, 2) for aim in (26, 30, 34) for sf in (0, 1)
    }
    if st0.missiles:
        rw_cands.update({
            f"cap{delay}_door{door}": lambda probe, d=delay, f=door: climb(probe, d, f)
            for delay in (0, 1, 2) for door in (10, 14, 20)
        })
    try:
        winner = best_line(session, rw_cands, label=f"{label}_right_wall", replay=False)
    except TimeoutError:
        pass
    else:
        replay_actions(session, winner.actions, reason=f"{label}_{winner.name}")
        return session.state

    # Leg 1: footing-rule shaft climb rewarding r13 c23 cap break (0x10510) on the way up.
    shaft_chords = (
        "-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B",
        "U+X", "U+A", "U+A+X", "L+A+X", "R+A+X", "X",
    )
    shaft_guide = (
        (st0.samus_x, st0.samus_y), (344, 605), (408, 515), (344, 460),
        (396, 370), (344, 290), (376, 240), (376, 160), (345, 187),
    )
    try:
        play_beam(
            session,
            BeamSpec(
                room=ROOM_CRATERIA_KIHUNTER,
                guide=shaft_guide,
                chords=shaft_chords,
                goal="region",
                goal_x=(348, 396),
                goal_y=(170, 192),
                goal_grounded=True,
                chunk=3,
                width=260,
                per_cell=35,
                tube=125.0,
                speed_weight=6.0,
                max_frames=260,
                max_drop=96,
                miss_cost=20.0,
                footing_quota=0.25,
                no_damage=True,
                watch=((0x10510, 4096),),
                reward=((0x10510, 4096, 0, 220.0),),
                smooth=True,
            ),
            label=f"{label}_shaft",
        )
    except (RuntimeError, TimeoutError):
        st_fb = session.state
        play_beam(
            session,
            BeamSpec(
                room=ROOM_CRATERIA_KIHUNTER,
                guide=(
                    (st_fb.samus_x, st_fb.samus_y), (344, 605), (408, 515), (344, 460),
                    (396, 370), (344, 290), (376, 240), (376, 160), (320, 165),
                ),
                chords=shaft_chords,
                goal="region",
                goal_x=(354, 374),
                goal_y=(170, 192),
                goal_grounded=True,
                chunk=3,
                width=220,
                per_cell=30,
                tube=120.0,
                max_frames=320,
                max_damage=20,
                energy_weight=14.0,
                watch=((0x10510, 4096),),
                reward=((0x10510, 4096, 0, 180.0),),
                smooth=True,
            ),
            label=f"{label}_shaft_fb",
        )

    missiles = (None, 40, 36, 44, 32, 48) if session.state.missiles else (None,)
    try:
        winner = best_line(session, {
            f"door{df}_missile{mf}": lambda probe, d=df, m=mf: sprint(probe, d, m)
            for mf in missiles for df in (14, 18)
        }, label=f"{label}_west", replay=False)
    except TimeoutError:
        pass
    else:
        replay_actions(session, winner.actions, reason=f"{label}_{winner.name}")
        return session.state

    # Fallback: grounded high-speed arm-pumped door leg carrying run speed into R177/R178.
    st1 = session.state
    cap_west = 0x10002 + 2 * (6 * 48 + 1)
    west_chords = with_pumps((
        "-", "L", "R", "A", "L+A", "L+B", "L+A+B",
        "L+X", "L+B+X", "L+A+X", "L+A+B+X", "L+r+X", "L+B+r+X", "X",
    ))
    west_fast = BeamSpec(
        room=ROOM_CRATERIA_KIHUNTER,
        guide=((st1.samus_x, st1.samus_y), (260, 171), (160, 165), (80, 148), (16, 139)),
        chords=west_chords,
        goal="door",
        goal_x=(-16, 36),
        goal_y=(90, 175),
        goal_grounded=True,
        chunk=2,
        width=260,
        per_cell=35,
        tube=125.0,
        speed_weight=10.0,
        max_frames=140,
        extra_frames=12,
        no_damage=True,
        watch=((cap_west, 0x1000),),
        reward=((cap_west, 0x1000, 8, 120.0), (cap_west, 0x1000, 0, 240.0)),
        smooth=False,
    )
    west_fb = BeamSpec(
        room=ROOM_CRATERIA_KIHUNTER,
        guide=((st1.samus_x, st1.samus_y), (260, 171), (160, 171), (80, 155), (16, 139)),
        chords=_PRKD_CRATERIA_CHORDS,
        goal="door",
        goal_x=(-16, 36),
        goal_y=(90, 175),
        chunk=3,
        width=200,
        per_cell=35,
        tube=115.0,
        max_frames=160,
        max_damage=20,
        energy_weight=14.0,
        smooth=True,
    )
    try:
        return play_door_leg(
            session, (west_fast,), ROOM_CRATERIA_TUBE,
            label=f"{label}_west_fast", settle_frames=340, keep=16, ready=_runs_west,
            exit_bonus=lambda st: 50.0 * st.speed_counter + 20.0 * st.velocity_x + (40.0 if st.vertical_direction == 0 else 0.0),
        )
    except (RuntimeError, TimeoutError):
        return play_door_leg(
            session, (west_fb,), ROOM_CRATERIA_TUBE,
            label=f"{label}_west_fb", settle_frames=340, keep=12, ready=_runs_west,
        )


from super_metroid.routes.economy import (
    R178_SHIP_SKIP_HP as _LANDING_SKIP_MIN_ENERGY,
    R178_SHIP_SKIP_S as _LANDING_SKIP_MIN_SUPERS,
)


def _can_skip_gunship(state: SuperMetroidState) -> bool:
    """True when Samus has enough E/S/M to skip the Landing Site Gunship refill.

    Budget through Metroid Room 1 (0xDAE1), where Metroids drop full refills:
      - R181 Green Pirates red door: always 1 pre-selected Super, up to ~15E damage
      - R184 Tourian First Room acid dip: ~14E damage
      - R185 Metroid 1: the Super left after R181 freezes-and-kills the first Metroid,
        whose drops restock the rest; needs >= ~36E

    Missiles are not spent before Metroid 1, so they do not gate the skip. The old
    S2-needs-M5 branch sent v11 (E69 M4 S2) to the Gunship for +1,016f at R178 and
    +103f at R179; skipping cleared R178-R202 from that entry (2026-12-16).
    """
    return state.health >= _LANDING_SKIP_MIN_ENERGY and state.super_missiles >= _LANDING_SKIP_MIN_SUPERS


def _landing_site_short_charge_left(session: ControllerSession, label: str) -> bool:
    """Live save/restore lookahead for a stutter short-charge LEFT before the c106..116 speed blocks."""
    from super_metroid.routes.skills.race import RolloutSession
    from super_metroid.routes.skills.shinespark_plans import short_charge_plan

    for _ in range(18):
        if session.state.vertical_direction == 0:
            break
        hold(session, 1, reason=f"{label}_sc_land")
    if not session.state.facing_left:
        hold(session, 1, "LEFT", reason=f"{label}_sc_face")

    env = session.env
    snap = env.em.get_state()
    found: tuple[bool, int] | None = None
    try:
        for stutter in (True, False):
            for wait in range(14):
                env.em.set_state(snap)
                env.data.update_ram()
                probe = RolloutSession(env)
                if wait:
                    hold(probe, wait, reason=f"{label}_sc_w")
                for names in short_charge_plan(direction="LEFT", stutter=stutter):
                    hold(probe, 1, *names, reason=f"{label}_sc_p")
                if probe.state.speed_boosting:
                    found = (stutter, wait)
                    break
            if found is not None:
                break
    finally:
        env.em.set_state(snap)
        env.data.update_ram()

    if found is None:
        return False
    stutter_w, wait_w = found
    if wait_w:
        hold(session, wait_w, reason=f"{label}_sc_wait")
    for names in short_charge_plan(direction="LEFT", stutter=stutter_w):
        hold(session, 1, *names, reason=f"{label}_sc_run")
    return True


def _wait_ordinary_room_holding(
    session: ControllerSession,
    room_id: int,
    buttons: tuple[str, ...],
    *,
    settle_frames: int = 320,
    label: str,
) -> SuperMetroidState:
    """Wait through a door transition while holding ``buttons`` so carry speed survives early reuse settles."""
    for frame in range(settle_frames):
        st = hold(session, 1, *buttons, reason=f"{label}_settle_hold")
        if st.room_id == room_id and st.game_state == 8 and st.door_transition == 0 and frame > 15:
            return st
    return wait_ordinary_room(session, room_id, settle_frames=120, label=label)


def _run_landing_site_fast_skip_line(
    session: ControllerSession,
    label: str,
    zones: tuple[tuple[int, int], ...],
    parity: int,
    *,
    try_direct: bool = False,
) -> SuperMetroidState:
    """One candidate pump profile for the Landing Site blue-speed sprint under the Gunship."""
    if not try_direct and (session.state.samus_x < 2245 or session.state.velocity_x < 2):
        _landing_site_short_charge_left(session, label)

    wall_stall = 0
    for f in range(440):
        st = check_alive_and_room(session, (ROOM_LANDING_SITE, ROOM_PARLOR), label=label)
        if st.room_id == ROOM_PARLOR or st.game_state != 8 or st.door_transition:
            return _wait_ordinary_room_holding(session, ROOM_PARLOR, ("LEFT", "B"), settle_frames=320, label=label)
        if st.vertical_direction == 0 and not st.facing_left:
            hold(session, 1, "LEFT", reason=f"{label}_turn")
            continue
        if 1868 <= st.samus_x <= 1888 and st.velocity_x == 0 and st.vertical_direction == 0:
            wall_stall += 1
            if wall_stall >= 6:
                for _ in range(95):
                    if session.state.samus_x >= 2220 and session.state.vertical_direction == 0:
                        break
                    hold(session, 1, "RIGHT", "B", reason=f"{label}_wall_bk")
                _landing_site_short_charge_left(session, label)
                wall_stall = 0
                continue
        else:
            wall_stall = 0
        shoot = (st.samus_x <= 620 and (f % 4 == 0)) or (
            st.samus_x <= 48 and st.velocity_x == 0 and (f % 6 == 1)
        )
        in_zone = any(lo < st.samus_x < hi for lo, hi in zones)
        pump = (
            st.speed_boosting
            and in_zone
            and (f % 2 == parity)
            and st.vertical_direction == 0
            and not shoot
        )
        hold(
            session, 1, "LEFT", "B",
            *(("L",) if pump else ()), *(("X",) if shoot else ()),
            reason=f"{label}_skip_run",
        )
    raise TimeoutError(f"{label}: fast-skip timed out at ({session.state.samus_x},{session.state.samus_y})")


def _play_prkd_landing_site_fast_skip(session: ControllerSession, label: str) -> SuperMetroidState:
    """Direct blue-speed sprint straight underneath the Gunship (r74..76 open air) to Parlor."""
    from super_metroid.routes.skills.race import best_line

    f0 = session.frame
    profiles = (
        ("dual_even_dir", ((1350, 1850), (500, 960)), 0, True),
        ("dual_odd_dir", ((1350, 1850), (500, 960)), 1, True),
        ("east_only_dir", ((1420, 1850),), 0, True),
        ("dual_even", ((1350, 1850), (500, 960)), 0, False),
        ("dual_odd", ((1350, 1850), (500, 960)), 1, False),
        ("east_only", ((1420, 1850),), 0, False),
        ("no_pump", (), 0, False),
    )
    candidates = [
        (name, lambda s, z=z, p=p, td=td: _run_landing_site_fast_skip_line(s, label, z, p, try_direct=td))
        for name, z, p, td in profiles
    ]
    winner = best_line(
        session,
        candidates,
        cost=lambda frames, st, _name: float(frames) + (0.0 if st.speed_counter == 4 else 5000.0),
        label=f"{label}_skip_race",
    )
    out = session.state
    print(
        f"[{label}] fast-skip Gunship {session.frame - f0}f ({winner.name}) -> 0x{out.room_id:04X} "
        f"E={out.health} M={out.missiles} S={out.super_missiles} vx={out.velocity_x} sc={out.speed_counter}",
        flush=True,
    )
    return out


def play_prkd_landing_site_gunship_refill(session: ControllerSession) -> SuperMetroidState:
    """PRKD Row 178: Landing Site (0x91F8 -> 0x92FD) fast Gunship skip when stocked, else Gunship refill."""
    label = "prkd_landing_site_gunship_refill"
    require_room(session, ROOM_LANDING_SITE, label)
    ensure_beam_ready(session, label=label)

    # Fast-skip branch (~492f vs 1,601f Gunship): run straight underneath the Gunship at blue speed!
    if _can_skip_gunship(session.state):
        return _play_prkd_landing_site_fast_skip(session, label)

    # Fallback: resources below safe Tourian floor -> board Gunship for full refill.
    print(
        f"[{label}] E={session.state.health} M={session.state.missiles} S={session.state.super_missiles} "
        f"below skip floor (E>={_LANDING_SKIP_MIN_ENERGY}, S>={_LANDING_SKIP_MIN_SUPERS}); boarding Gunship",
        flush=True,
    )
    if session.state.samus_x < 2245:
        _landing_site_short_charge_left(session, label)

    # 1. Sprint west to x<=1300, then controlled short hop onto the Gunship roof (y<=1094, x<=1250).
    for _ in range(260):
        st = check_alive_and_room(session, (ROOM_LANDING_SITE,), label=label)
        if st.samus_x <= 1300:
            break
        hold(session, 1, *moonwalk_steer(st, 1152, tol=4, dash=True), reason=f"{label}_approach")
    for f in range(90):
        st = check_alive_and_room(session, (ROOM_LANDING_SITE,), label=label)
        if st.vertical_direction == 0 and st.samus_y <= 1098 and st.samus_x <= 1255:
            break
        if st.vertical_direction == 0:
            hold(session, 1, "LEFT", "B", *(("A",) if f % 2 == 0 else ()), reason=f"{label}_hop")
        elif st.vertical_direction == 1 and st.samus_y > 1086:
            hold(session, 1, "LEFT", "B", "A", reason=f"{label}_rise")
        else:
            hold(session, 1, *moonwalk_steer(st, 1152, tol=8, dash=False), reason=f"{label}_land_ship")

    # 2. Center on Gunship hatch (1152, 1088) and press DOWN.
    entered_ship = False
    down_cd = 0
    for _ in range(260):
        st = check_alive_and_room(session, (ROOM_LANDING_SITE,), label=label)
        if st.pose == POSE_ELEVATOR:
            entered_ship = True
            if st.samus_y >= 1110:
                break
            hold(session, 1, reason=f"{label}_ship_wait")
            continue
        if down_cd > 0:
            down_cd -= 1
            hold(session, 1, reason=f"{label}_ship_wait")
            continue
        if is_morph(st.pose) or st.pose in CROUCH_POSES:
            hold(session, 2, "UP", reason=f"{label}_ship_stand")
            down_cd = 3
            continue
        dx = 1152 - st.samus_x
        if abs(dx) > 3:
            hold(session, 1, *moonwalk_steer(st, 1152, tol=3, dash=abs(dx) > 16), reason=f"{label}_ship_align")
        elif st.vertical_direction == 0:
            hold(session, 2, "DOWN", reason=f"{label}_ship_down")
            down_cd = 8
        else:
            hold(session, 1, reason=f"{label}_ship_land")
    if not entered_ship:
        raise TimeoutError(f"{label}: did not enter Gunship at ({session.state.samus_x},{session.state.samus_y}) p={session.state.pose}")

    # 3. Wait full E/M/S/PB refill, decline Save prompt, step off west.
    refilled = False
    declined = False
    after_refill = 0
    for _ in range(1400):
        st = check_alive_and_room(session, (ROOM_LANDING_SITE,), label=label)
        full = (
            st.health >= st.max_health
            and st.missiles >= st.max_missiles
            and st.super_missiles >= st.max_super_missiles
            and st.power_bombs >= st.max_power_bombs
        )
        if full:
            refilled = True
        if refilled and st.pose != POSE_ELEVATOR:
            break
        if refilled and st.samus_y <= 1094:
            hold(session, 1, "LEFT", "B", reason=f"{label}_ship_exit")
            continue
        if refilled and st.samus_y >= 1130:
            if not declined:
                after_refill += 1
                if after_refill < 26:
                    hold(session, 1, reason=f"{label}_save_open")
                else:
                    hold(session, 2, "RIGHT", reason=f"{label}_save_no_r")
                    hold(session, 2, reason=f"{label}_save_no_w")
                    hold(session, 2, "A", reason=f"{label}_save_no_a")
                    declined = True
                    after_refill = 0
            else:
                after_refill += 1
                if after_refill >= 180:
                    declined = False
                    after_refill = 0
                hold(session, 1, reason=f"{label}_save_rise")
        else:
            hold(session, 1, reason=f"{label}_refill_wait")
    else:
        raise TimeoutError(f"{label}: Gunship sequence timed out at {session.state}")

    return run_corridor_to_door(
        session, ROOM_LANDING_SITE, ROOM_PARLOR, "LEFT",
        label=f"{label}_west", door_x=24, shoot_range=260, timeout=360,
    )


_PRKD_PARLOR_CROSS_CHORDS = (
    "-", "L", "R", "A", "L+A", "L+B", "L+A+B", "R+A+B", "D", "L+D", "D+A", "L+D+A",
)
_PRKD_PARLOR_EXIT_CHORDS = (
    "-", "L", "A", "L+A", "L+B", "L+A+B", "U", "L+U", "L+X", "L+B+X", "L+A+B+X", "X",
)


def _run_parlor_blue_shatter_line(
    session: ControllerSession,
    label: str,
    jx: int,
    ux: int,
) -> SuperMetroidState:
    """Blue-speed mockball over c56..63 hump, unmorph at ``ux`` to shatter c15 (0xF), sprint into Terminator."""
    env = session.env
    jumped = -1
    unmorphed = -1
    shattered = False
    for f in range(215):
        st = check_alive_and_room(session, (ROOM_PARLOR, ROOM_TERMINATOR), label=label)
        if st.room_id == ROOM_TERMINATOR or st.game_state != 8 or st.door_transition:
            if not shattered:
                raise RuntimeError(f"{label}: exited without shattering c15")
            return _wait_ordinary_room_holding(session, ROOM_TERMINATOR, ("LEFT", "B"), settle_frames=320, label=label)
        if jumped < 0:
            if st.samus_x <= jx and st.vertical_direction == 0:
                jumped = f
                hold(session, 1, "A", reason=f"{label}_bb_j")
            else:
                hold(session, 1, "LEFT", "B", reason=f"{label}_bb_run")
        elif unmorphed < 0:
            dt = f - jumped
            if dt < 6:
                hold(session, 1, "A", reason=f"{label}_bb_rise")
            elif dt < 9:
                hold(session, 1, "DOWN", "A", reason=f"{label}_bb_m1")
            elif dt < 12:
                hold(session, 1, "A", reason=f"{label}_bb_gap")
            elif dt < 18:
                hold(session, 1, "DOWN", "A", reason=f"{label}_bb_m2")
            elif st.samus_x <= ux:
                unmorphed = f
                hold(session, 1, "LEFT", "UP", "B", reason=f"{label}_bb_unm")
            else:
                hold(session, 1, "LEFT", reason=f"{label}_bb_glide")
        else:
            k = f - unmorphed
            if k < 2:
                hold(session, 1, "LEFT", "UP", "B", reason=f"{label}_bb_unm2")
            elif not shattered:
                hold(session, 1, "LEFT", "B", reason=f"{label}_bb_shat")
            else:
                shoot = st.samus_x < 260 and (k % 3 == 0)
                pump = (not shoot) and st.vertical_direction == 0 and (k % 2 == 0)
                hold(
                    session, 1, "LEFT", "B",
                    *(("X",) if shoot else ()), *(("L",) if pump else ()),
                    reason=f"{label}_bb_exit",
                )
        if not shattered and read_room_tile_type(env, 9, 15) == 0:
            shattered = True
    raise TimeoutError(f"{label}: blue-shatter timed out at ({session.state.samus_x},{session.state.samus_y})")


def play_prkd_parlor_to_terminator(session: ControllerSession) -> SuperMetroidState:
    """PRKD Row 179: Parlor (0x92FD -> 0x990D) blue-ball c15 shatter when sc=4, else fast c15 bomb."""
    from super_metroid.routes.skills.beam import BeamSpec, play_beam, play_door_leg, with_pumps
    from super_metroid.routes.skills.race import best_line

    label = "prkd_parlor_to_terminator"
    require_room(session, ROOM_PARLOR, label)
    ensure_beam_ready(session, label=label)
    env = session.env
    st0 = session.state

    # 0. Fast blue-ball c15 shatter (~357f total vs WR 362f!) when entering with sc=4.
    if st0.speed_counter == 4 and st0.samus_x >= 1200:
        cands = [
            (f"bb_{jx}_{ux}", lambda s, jx=jx, ux=ux: _run_parlor_blue_shatter_line(s, label, jx, ux))
            for jx in (1112, 1116, 1124, 1132)
            for ux in (304, 312, 320, 324, 332)
        ]
        try:
            best_line(session, cands, label=f"{label}_blue_shatter")
            return session.state
        except TimeoutError:
            pass

    # 1. Fallback: cross upper Parlor over c56..63 rock hump onto the c17..18 ledge (x=266..284, y=147..158).
    try:
        play_beam(
            session,
            BeamSpec(
                room=ROOM_PARLOR,
                guide=((st0.samus_x, st0.samus_y), (1120, 110), (960, 86), (760, 118), (540, 118), (360, 125), (277, 153)),
                chords=with_pumps(_PRKD_PARLOR_CROSS_CHORDS),
                goal="region",
                goal_x=(268, 286),
                goal_y=(147, 158),
                goal_grounded=True,
                chunk=3,
                width=220,
                per_cell=35,
                tube=115.0,
                max_frames=260,
                no_damage=True,
                smooth=True,
            ),
            label=f"{label}_cross",
        )
    except (RuntimeError, TimeoutError):
        st_fb = session.state
        play_beam(
            session,
            BeamSpec(
                room=ROOM_PARLOR,
                guide=((st_fb.samus_x, st_fb.samus_y), (1120, 139), (960, 86), (820, 139), (560, 139), (285, 139)),
                chords=with_pumps(_PRKD_CRATERIA_CHORDS),
                goal="region",
                goal_x=(265, 315),
                goal_y=(125, 150),
                goal_grounded=True,
                chunk=3,
                width=220,
                per_cell=35,
                tube=110.0,
                max_frames=300,
                energy_weight=8.0,
                smooth=True,
            ),
            label=f"{label}_cross_fb",
        )
    # 2. If r09 c15 bomb wall is intact: lay 1 bomb at x<=279, dodge right onto c18 (x=288), and roll through on break.
    if read_room_tile_type(env, 9, 15) != 0 or read_room_tile_type(env, 7, 15) != 0:
        if not is_morph(session.state.pose):
            hold(session, 1, reason=f"{label}_brake")
            morph_pose_confirmed(session, label=f"{label}_morph")
        for _ in range(25):
            if session.state.samus_x <= 279:
                break
            hold(session, 1, "LEFT", reason=f"{label}_app_c15")
        hold(session, 1, "X", reason=f"{label}_bomb_c15")
        f_bomb = session.frame
        for _ in range(130):
            st = check_alive_and_room(session, (ROOM_PARLOR,), label=label)
            if st.samus_x <= 232:
                break
            age = session.frame - f_bomb
            if read_room_tile_type(env, 9, 15) == 0 or age >= 46:
                hold(session, 1, "LEFT", reason=f"{label}_roll_c15")
            elif age > 72 and st.samus_x <= 281:
                hold(session, 1, "X", reason=f"{label}_rebomb_c15")
                f_bomb = session.frame
            elif st.samus_x < 290:
                hold(session, 1, "RIGHT", reason=f"{label}_dodge_c15")
            else:
                hold(session, 1, reason=f"{label}_wait_c15")
    # 3. Fast unmorph-in-motion + arm-pumped pre-shot door beam straight into Terminator (0x990D) grounded.
    st1 = session.state
    try:
        door_spec = BeamSpec(
            room=ROOM_PARLOR,
            guide=((st1.samus_x, st1.samus_y), (160, 139), (80, 135), (12, 139)),
            chords=with_pumps(_PRKD_PARLOR_EXIT_CHORDS),
            goal="door",
            goal_x=(-16, 36),
            goal_y=(90, 175),
            chunk=3,
            width=180,
            per_cell=30,
            tube=110.0,
            max_frames=140,
            no_damage=True,
            smooth=True,
        )
        return play_door_leg(session, (door_spec,), ROOM_TERMINATOR, label=f"{label}_door", settle_frames=320)
    except (RuntimeError, TimeoutError):
        stand_fully(session, label=f"{label}_stand_c15")
        return beam_door_exit(
            session, ROOM_TERMINATOR, "LEFT", label=label, shoot_y=(96, 152), keep_y=136,
            allowed_rooms=(ROOM_PARLOR, ROOM_TERMINATOR),
        )

