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
from super_metroid.routes.kpdr.room_ids import (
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
    """Tourian First Room elevator → Metroid Room 1 (0xDAE1) without Save Room."""
    label = "tourian_first_room_direct"
    require_room(session, ROOM_TOURIAN_FIRST, label)

    # Ride the arriving elevator down until it settles at y=680.
    stable_frames = 0
    last_y = session.state.samus_y
    for _ in range(700):
        state = hold(session, 1, reason=f"{label}_elevator_settle")
        if state.samus_y == last_y and state.samus_y >= 670 and state.velocity_y == 0:
            stable_frames += 1
            if stable_frames >= 12:
                break
        else:
            stable_frames = 0
            last_y = state.samus_y
    else:
        raise TimeoutError(f"{label}: elevator did not settle: {session.state}")

    # Step left off the elevator pad (x=128) and cancel any selected sub-weapon.
    hold(session, 10, "LEFT", "B", reason=f"{label}_step_off")
    if session.state.selected_item != 0:
        hold(session, 2, "LEFT", "B", "Y", reason=f"{label}_cancel_weapon")
        hold(session, 4, "LEFT", "B", reason=f"{label}_cancel_settle")
    if session.state.selected_item != 0:
        select_weapon(session, 0)

    # Drop off the left side of the elevator pad (y < 760 -> LEFT) onto the
    # y=827 shelf, run right off its edge (x=130, y=865), then Space-Jump left
    # over the acid pit straight onto the (20, 907) left door into Metroid 1.
    for frame in range(500):
        state = session.state
        if state.room_id == ROOM_METROID_1:
            break
        x, y = state.samus_x, state.samus_y
        if y < 780:
            inputs = ("LEFT", "B")
        elif y < 860:
            inputs = ("RIGHT", "B")
        elif y > 908:
            # Hold A while jumping/rising; step straight up when next to x=69 wall.
            rising = state.vertical_direction == 1
            can_start = state.vertical_direction == 0 and (frame % 24) < 16
            sj = state.vertical_direction == 2 and (frame % 10) < 3
            if rising or can_start or sj:
                inputs = ("A",) if x < 82 else ("LEFT", "B", "A")
            else:
                inputs = ("RIGHT", "B") if x < 78 else ("LEFT", "B")
        else:
            inputs = ("LEFT", "B", "X") if (frame % 10) < 3 else ("LEFT", "B")
        hold(session, 1, *inputs, reason=f"{label}_to_metroid1")
    else:
        raise TimeoutError(f"{label}: Metroid Room 1 door missed: {session.state}")

    return wait_ordinary_room(
        session,
        ROOM_METROID_1,
        settle_frames=320,
        label=label,
    )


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
    """Crateria Tube (0x95D4 -> 0x91F8): flat west sprint to Landing Site."""
    return run_corridor_to_door(
        session, ROOM_CRATERIA_TUBE, ROOM_LANDING_SITE, "LEFT",
        label="crateria_tube_return", door_x=24, shoot_range=150,
    )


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
    """Terminator Room (0x990D -> 0x99BD): Speed Booster down-ramp sprint to Green Pirates."""
    label = "terminator_to_green_pirates"
    require_room(session, ROOM_TERMINATOR, label)
    ensure_beam_ready(session, label=label)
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
    """Green Pirates Shaft (0x99BD -> 0xA5ED): fast inner-edge zigzag + pre-selected Super door."""
    label = "green_pirates_fast"
    env = session.env
    door_open0 = not green_pirates_red_door_locked(env)
    failures = check_green_pirates_entry(session.state, red_door_open=door_open0)
    if failures:
        raise RuntimeError(f"{label}: entry guard failed: {'; '.join(failures)}")
    ensure_beam_ready(session, label=label)

    prev_xy = (session.state.samus_x, session.state.samus_y)
    stall = 0
    select_held = False
    super_fired = False
    for frame in range(520):
        st = check_alive_and_room(session, (ROOM_GREEN_PIRATES, ROOM_STATUES_HALLWAY), label=label)
        if st.room_id == ROOM_STATUES_HALLWAY or st.game_state != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_STATUES_HALLWAY, settle_frames=320, label=label)
        if st.samus_y >= 1668 and st.vertical_direction == 0 and st.samus_x >= 186:
            break
        if abs(st.samus_x - prev_xy[0]) <= 1 and abs(st.samus_y - prev_xy[1]) <= 1:
            stall += 1
        else:
            stall = 0
            prev_xy = (st.samus_x, st.samus_y)
        if stall >= 100:
            raise TimeoutError(f"{label}: stalled at ({st.samus_x},{st.samus_y})")
        tx = green_pirates_fast_target_x(st.samus_y)
        btns = green_pirates_run_buttons(st, tx)
        if stall >= 16 and (stall % 18) < 7:
            btns = (*btns, "A")
        # Pre-select Super Missile during the final drops (y>=1520) so it fires immediately on approach!
        want_sel = (
            st.samus_y >= 1520
            and green_pirates_red_door_locked(env)
            and st.super_missiles >= 1
            and st.selected_item != 2
            and not select_held
        )
        want_fire = (
            st.samus_y >= 1666
            and st.vertical_direction == 0
            and st.samus_x >= 180
            and st.facing_right
            and st.selected_item == 2
            and green_pirates_red_door_locked(env)
            and not super_fired
        )
        if want_fire:
            super_fired = True
        hold(
            session, 1, *btns,
            *(("SELECT",) if want_sel else ()),
            *(("X",) if want_fire else ()),
            reason=f"{label}_desc",
        )
        select_held = want_sel
    else:
        raise TimeoutError(f"{label}: descent timed out at ({session.state.samus_x},{session.state.samus_y})")

    if super_fired:
        # Let the in-flight Super impact the red door cap before checking lock state.
        for _ in range(14):
            if not green_pirates_red_door_locked(env):
                break
            hold(session, 1, "RIGHT", "B", reason=f"{label}_super_fly")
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
    """Statues Hallway (0xA5ED -> 0xA66A): full Speed Booster east sprint + hop onto east sill."""
    label = "statues_hallway_sprint"
    require_room(session, ROOM_STATUES_HALLWAY, label)
    ensure_beam_ready(session, label=label)
    for frame in range(340):
        st = check_alive_and_room(session, (ROOM_STATUES_HALLWAY, ROOM_STATUES_ROOM), label=label)
        if st.room_id == ROOM_STATUES_ROOM or st.game_state != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_STATUES_ROOM, settle_frames=320, label=label)
        if st.vertical_direction == 0 and not st.facing_right:
            hold(session, 1, "RIGHT", reason=f"{label}_turn")
            continue
        if st.vertical_direction == 0 and st.movement_type == 21 and st.samus_x >= 1220:
            hold(session, 3, "LEFT", reason=f"{label}_back")
            hold(session, 2, "RIGHT", "X", reason=f"{label}_shot")
            continue
        # Vault up the 2-tile east sill step at c76 (x=1216, y=160) while carrying Speed Booster!
        hop = st.samus_x >= 1110 and st.samus_y > 140 and st.vertical_direction in (0, 1)
        shoot = st.samus_x >= 1060 and st.samus_y <= 156 and (frame % 7 == 0)
        hold(
            session, 1, "RIGHT", "B",
            *(("X",) if shoot else ()), *(("A",) if hop else ()),
            reason=label,
        )
    raise TimeoutError(f"{label}: timed out at ({session.state.samus_x},{session.state.samus_y})")


def play_statues_room_to_tourian(session: ControllerSession) -> SuperMetroidState:
    """Golden Four Statues Room (0xA66A -> 0xDAAE): trigger unlock, drop around r21 bar, ride elevator to Tourian."""
    label = "statues_room_to_tourian"
    require_room(session, ROOM_STATUES_ROOM, label)
    ensure_beam_ready(session, label=label)

    # 1. Sprint immediately onto center statue floor (x~128, y~173) so unlock cutscene begins ASAP.
    for _ in range(90):
        st = check_alive_and_room(session, (ROOM_STATUES_ROOM,), label=label)
        if abs(st.samus_x - 128) <= 8 and st.samus_y >= 165:
            break
        hold(session, 1, *moonwalk_steer(st, 128, tol=6, dash=True), reason=f"{label}_center")

    # 2. Wait for G4 statues to lower, steer around r21 c7..8 bar (x=84) while y<355, then land on elevator y=411.
    for _ in range(3400):
        st = check_alive_and_room(session, (ROOM_STATUES_ROOM, ROOM_TOURIAN_FIRST), label=label)
        if st.room_id == ROOM_TOURIAN_FIRST:
            return wait_ordinary_room(session, ROOM_TOURIAN_FIRST, settle_frames=360, label=label)
        if st.samus_y >= 400 and st.vertical_direction == 0:
            break
        if 200 <= st.samus_y < 355:
            # Steer west around the center r21 c7..8 bar (x=112..143) so Samus drops cleanly to the elevator!
            hold(session, 1, *moonwalk_steer(st, 84, tol=4, dash=False), reason=f"{label}_clear_bar")
        elif st.samus_y >= 355:
            hold(session, 1, *moonwalk_steer(st, 128, tol=3, dash=False), reason=f"{label}_drop_align")
        else:
            hold(session, 1, reason=f"{label}_cutscene_wait")
    else:
        raise TimeoutError(f"{label}: G4 statues floor did not open: {session.state}")

    # 3. Trigger Tourian elevator DOWN and settle cleanly in Tourian First Room (0xDAAE).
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
    from super_metroid.routes.skills.beam import BeamSpec, play_beam, play_door_leg

    label = "prkd_crateria_kihunter_return"
    require_room(session, ROOM_CRATERIA_KIHUNTER, label)
    ensure_beam_ready(session, label=label)
    st0 = session.state
    # Leg 1: climb shaft, shoot r13 c23 cap open on the way up (Wave+Spazer), and land on top hall (y=139).
    play_beam(
        session,
        BeamSpec(
            room=ROOM_CRATERIA_KIHUNTER,
            guide=(
                (st0.samus_x, st0.samus_y), (344, 605), (408, 515), (344, 460),
                (396, 370), (344, 290), (376, 240), (376, 160), (320, 139),
            ),
            chords=_PRKD_CRATERIA_CHORDS + ("U+A", "U+A+X"),
            goal="region",
            goal_x=(260, 415),
            goal_y=(110, 180),
            chunk=3,
            width=300,
            per_cell=35,
            tube=120.0,
            max_frames=360,
            max_damage=20,
            energy_weight=14.0,
            smooth=True,
        ),
        label=f"{label}_shaft",
    )
    from super_metroid.routes.kpdr.tourian.searched import _runs_west

    st1 = session.state
    return play_door_leg(
        session,
        (
            BeamSpec(
                room=ROOM_CRATERIA_KIHUNTER,
                guide=((st1.samus_x, st1.samus_y), (220, 139), (120, 139), (16, 139)),
                chords=_PRKD_CRATERIA_CHORDS,
                goal="door",
                goal_x=(-16, 36),
                goal_y=(90, 175),
                chunk=3,
                width=220,
                per_cell=35,
                tube=120.0,
                max_frames=220,
                max_damage=20,
                energy_weight=14.0,
                smooth=True,
            ),
        ),
        ROOM_CRATERIA_TUBE,
        label=f"{label}_west",
        settle_frames=340,
        keep=12,
        ready=_runs_west,
    )


_LANDING_SKIP_MIN_ENERGY = 65
_LANDING_SKIP_MIN_SUPERS = 3


def _can_skip_gunship(state: SuperMetroidState) -> bool:
    """True when Samus has enough E/S/M to skip the Landing Site Gunship refill.

    Budget through Metroid Room 1 (0xDAE1), where Metroids drop full refills:
      - R181 Green Pirates red door: 1 Super (or 5 Missiles), up to ~15E damage
      - R184 Tourian First Room acid dip: ~14E damage
      - R185 Metroid 1 needs >= 2 Supers (1st Metroid kill + safety) and >= ~36E
    """
    return state.health >= _LANDING_SKIP_MIN_ENERGY and (
        state.super_missiles >= _LANDING_SKIP_MIN_SUPERS
        or (state.super_missiles >= 2 and state.missiles >= 5)
    )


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


def _play_prkd_landing_site_fast_skip(session: ControllerSession, label: str) -> SuperMetroidState:
    """Direct blue-speed sprint straight underneath the Gunship (r74..76 open air) to Parlor."""
    f0 = session.frame
    # When entry momentum was lost (e.g. idle offset >= 3), search a leftward stutter short-charge
    # before reaching the c106..116 (x=1696..1871) speed-booster tunnel.
    if session.state.samus_x < 2245 or session.state.velocity_x < 2:
        _landing_site_short_charge_left(session, label)

    wall_stall = 0
    for f in range(440):
        st = check_alive_and_room(session, (ROOM_LANDING_SITE, ROOM_PARLOR), label=label)
        if st.room_id == ROOM_PARLOR or st.game_state != 8 or st.door_transition:
            out = wait_ordinary_room(session, ROOM_PARLOR, settle_frames=320, label=label)
            print(
                f"[{label}] fast-skip Gunship {session.frame - f0}f -> 0x{out.room_id:04X} "
                f"E={out.health} M={out.missiles} S={out.super_missiles} sb={out.speed_boosting}",
                flush=True,
            )
            return out
        if st.vertical_direction == 0 and not st.facing_left:
            hold(session, 1, "LEFT", reason=f"{label}_turn")
            continue
        # Safety recovery if Samus ever hits the c117 (x=1877) speed wall without blue speed.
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
        # Fire Wave Beam early at x<=580 so the Parlor hatch is already open when blue speed arrives,
        # carrying full speed boost (vx=7, sc=4) through the door into R179 Parlor (461f e2e = WR #2)!
        shoot = st.samus_x <= 580 and (f % 4 == 0)
        hold(session, 1, "LEFT", "B", *(("X",) if shoot else ()), reason=f"{label}_skip_run")
    raise TimeoutError(f"{label}: fast-skip timed out at ({session.state.samus_x},{session.state.samus_y})")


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


def play_prkd_parlor_to_terminator(session: ControllerSession) -> SuperMetroidState:
    """PRKD Row 179: Parlor (0x92FD -> 0x990D) fast blue-aware crossing + no-bounce 1-bomb c15 + door beam."""
    from super_metroid.routes.skills.beam import BeamSpec, play_beam, play_door_leg

    label = "prkd_parlor_to_terminator"
    require_room(session, ROOM_PARLOR, label)
    ensure_beam_ready(session, label=label)
    env = session.env
    st0 = session.state
    # 1. Cross upper Parlor directly onto c17..18 ledge (x=268..286, y=147..158), morphing in motion.
    # Exploits carried blue speed from R178 (~163f -> 475f total) and handles vx=0 entries (~226f -> 539f).
    try:
        play_beam(
            session,
            BeamSpec(
                room=ROOM_PARLOR,
                guide=((st0.samus_x, st0.samus_y), (1120, 110), (960, 86), (760, 118), (540, 118), (360, 125), (277, 153)),
                chords=_PRKD_PARLOR_CROSS_CHORDS,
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
                chords=_PRKD_CRATERIA_CHORDS,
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
    # 2. If r09 c15 bomb wall is intact: lay 1 bomb at x<=279, dodge right onto c18 (x=290, no bounce /
    # stays clear of c19 shaft), and roll straight through at age>=51 on the exact frame r09 c15 clears!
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
            if read_room_tile_type(env, 9, 15) == 0 or age >= 51:
                hold(session, 1, "LEFT", reason=f"{label}_roll_c15")
            elif age > 72 and st.samus_x <= 281:
                hold(session, 1, "X", reason=f"{label}_rebomb_c15")
                f_bomb = session.frame
            elif st.samus_x < 290:
                hold(session, 1, "RIGHT", reason=f"{label}_dodge_c15")
            else:
                hold(session, 1, reason=f"{label}_wait_c15")
    # 3. Fast unmorph-in-motion + door beam straight into Terminator (0x990D) (~64f vs 150f).
    st1 = session.state
    try:
        door_spec = BeamSpec(
            room=ROOM_PARLOR,
            guide=((st1.samus_x, st1.samus_y), (160, 139), (80, 135), (12, 139)),
            chords=_PRKD_PARLOR_EXIT_CHORDS,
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

