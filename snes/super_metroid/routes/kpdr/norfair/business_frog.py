"""Norfair Business ↔ Frog Save, Frog Speedway, and post-Speed farm shortcuts.

Business Center → Frog Save is the accepted continuous extension (save
milestone). Frog Speedway is a post-Speed shortcut only (Boost Blocks need
Speed Booster). Farm → Bubble is scaffold-only until a pure card exists.
"""

# Ticket k4 (K4.0 save milestone).

from __future__ import annotations

from super_metroid.ram import (
    BOMBS_MASK,
    MORPH_BALL_MASK,
    GameplayPhase,
    SuperMetroidState,
)
from super_metroid.routes.controller_common import (
    ITEM_SPACE_JUMP,
    beam_door_exit,
    board_elevator,
    check_alive_and_room,
    ensure_beam_ready,
    fly_gates,
    hold,
    is_morph,
    moonwalk_steer,
    place_power_bomb,
    read_room_tile_type,
    require_room,
    run_corridor_to_door,
    select_weapon,
    stand_fully,
    wait_ordinary_room,
)
from super_metroid.routes.kpdr.rooms import (
    ROOM_BUBBLE,
    ROOM_BUSINESS,
    ROOM_FROG_SAVE,
    ROOM_FROG_SPEEDWAY,
    ROOM_UPPER_NORFAIR_FARM,
    ROOM_WAREHOUSE,
)
from super_metroid.routes.runtime import ControllerSession
from super_metroid.routes.skills.geometry import STANDING_POSES

_MAX_SCAFFOLD_FRAMES = 240
# Business Center elevator platform height after Warehouse arrival.
_ELEVATOR_Y = 680
_ICE_GATE_FLOOR_Y = 907
_FLOOR_Y_MIN = 1405
ROOM_ICE_BEAM_GATE = 0xA815
_FROG_SPEEDWAY_DOOR_FRAMES = 400
_FROG_SPEEDWAY_SETTLE_FRAMES = 320
# Frog Speedway is an 8-screen horizontal tunnel (left entry → right farm door).
# Continuous loadout has no Speed; mid-room Boost Blocks may stop progress.
_SPEEDWAY_TO_FARM_DOOR_FRAMES = 1100
_SPEEDWAY_TO_FARM_SETTLE_FRAMES = 320


def _scaffold_exit(
    session: ControllerSession,
    *,
    entry_room: int,
    target_room: int,
    label: str,
    face: str = "RIGHT",
) -> SuperMetroidState:
    """Run a bounded placeholder toward a door and report a useful failure."""
    require_room(session, entry_room, label)

    # TODO: replace placeholder with room geometry (one pure card per hop).
    for _ in range(_MAX_SCAFFOLD_FRAMES):
        state = hold(session, 1, face, "B", reason=f"{label}_scaffold")
        if state.room_id == target_room:
            return state

    state = session.state
    raise TimeoutError(
        f"{label}: scaffold timeout before room 0x{target_room:04X}; "
        f"room=0x{state.room_id:04X} pose={state.pose} "
        f"xy=({state.samus_x},{state.samus_y})"
    )


def play_business_to_frog_save(session: ControllerSession) -> SuperMetroidState:
    """Business Center elevator → Frog Savestation through the blue door.

    The accepted Business checkpoint is still riding the arriving elevator.
    Let it settle at ``y=680``, snake down the central shaft to the floor, and
    beam-shot the right-hand Frog door at the floor lip.  Two integrity-green
    power-on runs compose this controller into the accepted Frog Save tip.
    """
    label = "business_to_frog_save"
    require_room(session, ROOM_BUSINESS, label)

    # The previous Warehouse elevator exit returns ordinary gameplay while
    # Samus is still descending (pose 155).  Require a stable landing rather
    # than treating the room-id change as an immediately playable source.
    stable_elevator_frames = 0
    for _ in range(600):
        state = hold(session, 1, reason=f"{label}_elevator_settle")
        if state.samus_y == _ELEVATOR_Y:
            stable_elevator_frames += 1
            if stable_elevator_frames >= 24:
                break
        else:
            stable_elevator_frames = 0
    else:
        raise TimeoutError(f"{label}: elevator did not settle: {session.state}")

    # Descend through the staggered Business platforms without trying to
    # recreate the upward Warehouse climb.  The 70f direction swaps avoid
    # pinning either wall and naturally land on the Frog-door floor band.
    for frame in range(650):
        state = session.state
        if (
            state.samus_y >= _FLOOR_Y_MIN
            and state.velocity_y == 0
            and state.pose in STANDING_POSES
        ):
            break
        buttons = ("LEFT", "B") if (frame // 70) % 2 == 0 else ("RIGHT", "B")
        hold(session, 1, *buttons, reason=f"{label}_descend")
    else:
        raise TimeoutError(f"{label}: floor band missed: {session.state}")

    # It is a closed blue door in this source; select beam and pulse X while
    # running right so Charge Beam does not hold a single un-released charge.
    select_weapon(session, 0)
    for frame in range(400):
        inputs = ("RIGHT", "B", "X") if (frame % 12) < 3 else ("RIGHT", "B")
        state = hold(session, 1, *inputs, reason=f"{label}_door")
        if state.room_id == ROOM_FROG_SAVE:
            break
    else:
        raise TimeoutError(f"{label}: Frog door missed: {session.state}")

    return wait_ordinary_room(
        session,
        ROOM_FROG_SAVE,
        settle_frames=320,
        label=label,
    )


def play_business_to_ice_gate(session: ControllerSession) -> SuperMetroidState:
    """Business Center elevator → Ice Beam Gate Room (0xA815) via upper-left door.

    Settles the arriving Warehouse elevator at ``y=680``, cancels any selected
    sub-weapon so Power Bombs are preserved, drops to the ``y=907`` ledge on
    the left wall, and beam-shots through the blue Ice Beam Gate door.
    """
    label = "business_to_ice_gate"
    require_room(session, ROOM_BUSINESS, label)

    # Wait for elevator to settle at y=680 (pose 155 stays active until a step).
    stable_elevator_frames = 0
    for _ in range(600):
        state = hold(session, 1, reason=f"{label}_elevator_settle")
        if state.samus_y == _ELEVATOR_Y:
            stable_elevator_frames += 1
            if stable_elevator_frames >= 24:
                break
        else:
            stable_elevator_frames = 0
    else:
        raise TimeoutError(f"{label}: elevator did not settle: {session.state}")

    # Exit pose 155 on the elevator pad (2f RIGHT keeps Samus on the pad).
    # When entering with 2 Power Bombs and PB selected (skipping the Map Room
    # yellow door), drop 1 PB on the pad before canceling to Beam so downstream
    # Ice Gate / Crocomire Speedway weapon-cycling matches PB=0 on the tape.
    hold(session, 2, "RIGHT", reason=f"{label}_step_off")
    if session.state.power_bombs == 2 and session.state.selected_item == 3:
        from super_metroid.routes.controller_common import ensure_morph, unmorph

        ensure_morph(session)
        hold(session, 4, "X", reason=f"{label}_pb_drop")
        unmorph(session)
    if session.state.selected_item != 0:
        hold(session, 2, "RIGHT", "B", "Y", reason=f"{label}_cancel_weapon")
        hold(session, 4, "RIGHT", "B", reason=f"{label}_cancel_settle")
    if session.state.selected_item != 0:
        select_weapon(session, 0)
    hold(session, 10, "RIGHT", "B", reason=f"{label}_pad_leave")

    # Drop through the staggered upper platforms until reaching the y=907
    # Ice Beam Gate floor band, then run left pulsing X into the blue door.
    for frame in range(600):
        state = session.state
        if state.room_id == ROOM_ICE_BEAM_GATE:
            break
        if state.samus_y < 860:
            inputs = ("LEFT", "B") if (frame // 55) % 2 == 0 else ("RIGHT", "B")
        elif state.samus_y > _ICE_GATE_FLOOR_Y + 32:
            # Overshot below the y=907 ledge: jump back up while holding left.
            inputs = ("LEFT", "B", "A") if (frame % 18) < 10 else ("LEFT", "B")
        else:
            inputs = ("LEFT", "B", "X") if (frame % 10) < 3 else ("LEFT", "B")
        hold(session, 1, *inputs, reason=f"{label}_to_door")
    else:
        raise TimeoutError(f"{label}: Ice Gate door missed: {session.state}")

    return wait_ordinary_room(
        session,
        ROOM_ICE_BEAM_GATE,
        settle_frames=320,
        label=label,
    )


def play_frog_save_to_speedway(session: ControllerSession) -> SuperMetroidState:
    """Frog Savestation right door → ordinary Frog Speedway.

    The accepted Frog checkpoint settles on the left side of the short save
    room.  The central save-tube blocks a flat run, so clear its two sides with
    separated Hi-Jump pulses before continuing to the blue right door.
    """
    label = "frog_save_to_speedway"
    require_room(session, ROOM_FROG_SAVE, label)

    select_weapon(session, 0)
    for frame in range(_FROG_SPEEDWAY_DOOR_FRAMES):
        inputs = ("RIGHT", "B", "X")
        if 30 <= frame < 40 or 90 <= frame < 100:
            inputs += ("A",)
        state = hold(session, 1, *inputs, reason=f"{label}_door")
        if state.room_id == ROOM_FROG_SPEEDWAY:
            break
    else:
        state = session.state
        raise TimeoutError(
            f"{label}: right door missed before room "
            f"0x{ROOM_FROG_SPEEDWAY:04X}; room=0x{state.room_id:04X} "
            f"pose={state.pose} xy=({state.samus_x},{state.samus_y}) "
            f"door_transition={state.door_transition}"
        )

    return wait_ordinary_room(
        session,
        ROOM_FROG_SPEEDWAY,
        settle_frames=_FROG_SPEEDWAY_SETTLE_FRAMES,
        label=label,
    )


def play_speedway_to_farm(session: ControllerSession) -> SuperMetroidState:
    """Frog Speedway left entry → ordinary Upper Norfair Farm via right door.

    Continuous-like source spawns on the left of the long horizontal tunnel
    (x≈39).  Run and beam-shot the blue right door into ``0xAF72``.  Mid-room
    Boost Blocks normally need Speed Booster; this controller is pure-first
    **without** a Speed grant — if blocked, timeout reports pose/xy for the
    residual.
    """
    label = "speedway_to_farm"
    require_room(session, ROOM_FROG_SPEEDWAY, label)

    select_weapon(session, 0)
    max_x = session.state.samus_x
    for _ in range(_SPEEDWAY_TO_FARM_DOOR_FRAMES):
        state = hold(session, 1, "RIGHT", "B", "X", reason=f"{label}_door")
        if state.samus_x > max_x:
            max_x = state.samus_x
        if state.room_id == ROOM_UPPER_NORFAIR_FARM:
            break
    else:
        state = session.state
        # Mid-room Boost Blocks (~x=795 from left entry) stop progress without
        # Speed Booster; report max_x so residuals can name the lock.
        raise TimeoutError(
            f"{label}: right door missed before room "
            f"0x{ROOM_UPPER_NORFAIR_FARM:04X}; room=0x{state.room_id:04X} "
            f"pose={state.pose} xy=({state.samus_x},{state.samus_y}) "
            f"door_transition={state.door_transition} max_x={max_x}"
            + (
                " (boost-block stall; no Speed)"
                if max_x <= 820 and state.samus_x <= 820
                else ""
            )
        )

    return wait_ordinary_room(
        session,
        ROOM_UPPER_NORFAIR_FARM,
        settle_frames=_SPEEDWAY_TO_FARM_SETTLE_FRAMES,
        label=label,
    )


def play_farm_to_bubble(session: ControllerSession) -> SuperMetroidState:
    """Scaffold Upper Norfair Farm ``0xAF72`` → Bubble Mountain ``0xACB3``.

    Post-Speed farm entry only (see ``speedway_to_farm`` requires Speed).
    """
    return _scaffold_exit(
        session,
        entry_room=ROOM_UPPER_NORFAIR_FARM,
        target_room=ROOM_BUBBLE,
        label="farm_to_bubble",
    )


def play_bubble_direct_to_farm(session: ControllerSession) -> SuperMetroidState:
    """Bubble Mountain (0xACB3 -> 0xAF72) direct 1-PB exit skipping Purple Shaft detour."""
    label = "bubble_direct_to_farm"
    require_room(session, ROOM_BUBBLE, label)
    env = session.env
    st0 = session.state
    if st0.health <= 0 or st0.phase is GameplayPhase.DEATH_OR_GAME_OVER:
        raise RuntimeError(f"{label}: Samus not alive")
    if not (st0.equipped_items & ITEM_SPACE_JUMP):
        raise RuntimeError(f"{label}: Space Jump required")
    if (st0.equipped_items & (MORPH_BALL_MASK | BOMBS_MASK)) != (MORPH_BALL_MASK | BOMBS_MASK):
        raise RuntimeError(f"{label}: Morph+Bombs required")
    pb_intact = read_room_tile_type(env, 42, 4) != 0
    if pb_intact and st0.samus_y < 672 and st0.power_bombs < 1:
        raise RuntimeError(f"{label}: need PB >= 1 for r42 c04 floor")
    ensure_beam_ready(session, label=label)

    # 1. If east of the dividing pillar (x>245) and above PB floor, climb over the top (y<=124).
    if session.state.samus_x > 245 and session.state.samus_y < 672:
        fly_gates(
            session,
            [(380, 240), (356, 122), (216, 122)],
            label=f"{label}_over_wall",
            fall_speed=1,
            x_tol=12,
            allowed_rooms=(ROOM_BUBBLE,),
        )

    # 2. Drop cleanly down the left shaft onto the r42 c04..05 PB floor (y~651), avoiding west doors.
    if session.state.samus_y < 672:
        prev_y, ground_stall = -1, 0
        for _ in range(360):
            st = check_alive_and_room(session, (ROOM_BUBBLE,), label=label)
            if st.samus_y >= 672:
                break
            if st.samus_y >= 646 and st.vertical_direction == 0 and 66 <= st.samus_x <= 94:
                break
            tx = 128 if st.samus_y < 515 else (122 if st.samus_y < 570 else (90 if st.samus_y < 605 else 80))
            ground_stall = (
                ground_stall + 1
                if (st.vertical_direction == 0 and abs(st.samus_y - prev_y) <= 2 and st.samus_y < 645)
                else 0
            )
            prev_y = st.samus_y
            keys = moonwalk_steer(st, tx, tol=4, dash=False)
            if ground_stall >= 10:
                hold(session, 1, *(keys or ("RIGHT",)), "A", reason=f"{label}_drop_hop")
                ground_stall = 0
            else:
                hold(session, 1, *keys, reason=f"{label}_drop")
        else:
            raise TimeoutError(f"{label}: failed to reach r42 PB floor at ({session.state.samus_x},{session.state.samus_y})")

        # 3. Lay 1 verified Power Bomb on r42 c04..05 and drop through r42 c04.
        if read_room_tile_type(env, 42, 4) != 0:
            for _ in range(60):
                st = check_alive_and_room(session, (ROOM_BUBBLE,), label=label)
                if 68 <= st.samus_x <= 90 and st.vertical_direction == 0:
                    break
                keys = moonwalk_steer(st, 74, tol=4, dash=False)
                hold(session, 1, *keys, reason=f"{label}_pb_align")
            place_power_bomb(session, label=f"{label}_pb")
            for _ in range(180):
                st = check_alive_and_room(session, (ROOM_BUBBLE,), label=label)
                if st.samus_y >= 672 or read_room_tile_type(env, 42, 4) == 0:
                    break
                steer = ("LEFT",) if st.samus_x > 73 else ("RIGHT",) if st.samus_x < 69 else ()
                hold(session, 1, *steer, reason=f"{label}_pb_wait")
            else:
                raise TimeoutError(f"{label}: r42 c04 PB floor did not break")

    # 4. Thread r47 c04 (x~71) and land on the bottom-left door sill (r54..57, y=907), skipping Purple Shaft!
    for _ in range(360):
        st = check_alive_and_room(session, (ROOM_BUBBLE, ROOM_UPPER_NORFAIR_FARM), label=label)
        if st.room_id == ROOM_UPPER_NORFAIR_FARM:
            return wait_ordinary_room(session, ROOM_UPPER_NORFAIR_FARM, settle_frames=320, label=label)
        if st.samus_y >= 885 and st.samus_x <= 120:
            break
        if st.samus_y > 925:
            # Fell into the c6..9 floor-hatch recess; climb straight back up to bottom-left door.
            if is_morph(st.pose):
                stand_fully(session, label=f"{label}_recess_stand")
            fly_gates(session, [(84, 892)], label=f"{label}_recess_up", fall_speed=1, allowed_rooms=(ROOM_BUBBLE,))
            break
        tx = 71 if st.samus_y < 765 else (122 if st.samus_y < 860 else 68)
        dx = tx - st.samus_x
        steer = ("LEFT",) if dx < -2 else ("RIGHT",) if dx > 2 else ()
        hold(session, 1, *steer, reason=f"{label}_lower_drop")
    else:
        raise TimeoutError(f"{label}: lower drop timed out at ({session.state.samus_x},{session.state.samus_y})")

    stand_fully(session, label=f"{label}_door_stand")
    return beam_door_exit(
        session,
        ROOM_UPPER_NORFAIR_FARM,
        "LEFT",
        label=label,
        shoot_y=(864, 924),
        keep_y=904,
        allowed_rooms=(ROOM_BUBBLE, ROOM_UPPER_NORFAIR_FARM),
    )


def play_un_farm_to_frog_speedway(session: ControllerSession) -> SuperMetroidState:
    """Upper Norfair Farming Room (0xAF72 -> 0xB106): sprint west, hop central pit, exit west."""
    label = "un_farm_to_frog_speedway"
    require_room(session, ROOM_UPPER_NORFAIR_FARM, label)
    ensure_beam_ready(session, label=label)
    jump_held = False
    for frame in range(280):
        st = check_alive_and_room(session, (ROOM_UPPER_NORFAIR_FARM, ROOM_FROG_SPEEDWAY), label=label)
        if st.room_id == ROOM_FROG_SPEEDWAY or st.game_state != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_FROG_SPEEDWAY, settle_frames=320, label=label)
        if st.vertical_direction == 0 and not st.facing_left:
            hold(session, 1, "LEFT", reason=f"{label}_turn")
            jump_held = False
            continue
        if st.samus_y > 165:
            # Dropped into central pit; climb back up and exit west.
            fly_gates(session, [(240, 128), (96, 128)], label=f"{label}_recover", fall_speed=1, allowed_rooms=(ROOM_UPPER_NORFAIR_FARM,))
            return beam_door_exit(
                session, ROOM_FROG_SPEEDWAY, "LEFT", label=label, shoot_y=(96, 152), keep_y=136,
                allowed_rooms=(ROOM_UPPER_NORFAIR_FARM, ROOM_FROG_SPEEDWAY),
            )
        in_pit = 210 <= st.samus_x <= 316
        jump = (in_pit and (st.vertical_direction == 0 or (st.vertical_direction == 1 and st.samus_y > 118)))
        shoot = st.samus_x <= 185 and st.vertical_direction == 0 and (frame % 7 == 0)
        hold(
            session, 1, "LEFT", "B",
            *(("X",) if shoot else ()), *(("A",) if jump else ()),
            reason=label,
        )
        jump_held = jump
    raise TimeoutError(f"{label}: timed out at ({session.state.samus_x},{session.state.samus_y})")


def play_frog_speedway_return(session: ControllerSession) -> SuperMetroidState:
    """Frog Speedway (0xB106 -> 0xB167): full Speed Booster west sprint to Frog Save."""
    return run_corridor_to_door(
        session,
        ROOM_FROG_SPEEDWAY,
        ROOM_FROG_SAVE,
        "LEFT",
        label="frog_speedway_return",
        door_x=24,
        shoot_range=220,
        timeout=380,
    )


def play_frog_save_return(session: ControllerSession) -> SuperMetroidState:
    """Frog Savestation (0xB167 -> 0xA7DE): sprint west over save pod into Business Center."""
    label = "frog_save_return"
    require_room(session, ROOM_FROG_SAVE, label)
    ensure_beam_ready(session, label=label)
    for frame in range(240):
        st = check_alive_and_room(session, (ROOM_FROG_SAVE, ROOM_BUSINESS), label=label)
        if st.room_id == ROOM_BUSINESS or st.game_state != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_BUSINESS, settle_frames=320, label=label)
        if st.vertical_direction == 0 and not st.facing_left:
            hold(session, 1, "LEFT", reason=f"{label}_turn")
            continue
        # Hop out of the central save pod recess (c4..11 r10). A blue entry lands deeper
        # in it and reaches its west lip at x 69, so the window starts at the lip.
        jump = (56 <= st.samus_x <= 178 and st.samus_y > 142) and st.vertical_direction in (0, 1)
        shoot = st.samus_x <= 170 and (frame % 7 == 0)
        hold(
            session, 1, "LEFT", "B",
            *(("X",) if shoot else ()), *(("A",) if jump else ()),
            reason=label,
        )
    raise TimeoutError(f"{label}: timed out at ({session.state.samus_x},{session.state.samus_y})")


def play_business_center_to_warehouse(session: ControllerSession) -> SuperMetroidState:
    """Business Center (0xA7DE -> 0xA6A1): Space Jump up shaft to elevator and ride UP to Warehouse."""
    label = "business_center_to_warehouse"
    require_room(session, ROOM_BUSINESS, label)
    if not (session.state.equipped_items & ITEM_SPACE_JUMP):
        raise RuntimeError(f"{label}: Space Jump required")
    ensure_beam_ready(session, label=label)
    fly_gates(
        session,
        [
            (180, 1335),
            (68, 1235),
            (172, 1125),
            (178, 1015),
            (124, 905),
            (180, 845),
            (128, 765),
            (58, 702),
            (128, 690),
        ],
        label=f"{label}_climb",
        fall_speed=1,
        cut_vy=0,
        x_tol=12,
        timeout=500,
        allowed_rooms=(ROOM_BUSINESS,),
    )
    return board_elevator(
        session,
        ROOM_WAREHOUSE,
        pad_x=128,
        direction="UP",
        label=label,
    )


def play_prkd_bubble_direct_to_farm(session: ControllerSession) -> SuperMetroidState:
    """PRKD Bubble Mountain (0xACB3 -> 0xAF72) without Space Jump: wall-jump chimney + 1 PB direct exit."""
    from super_metroid.routes.skills.beam import BeamSpec, play_beam

    label = "prkd_bubble_direct_to_farm"
    require_room(session, ROOM_BUBBLE, label)
    env = session.env
    ensure_beam_ready(session, label=label)
    if session.state.samus_x > 245 and session.state.samus_y < 672:
        st = session.state
        chords = ("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B", "U")
        climb = BeamSpec(
            room=ROOM_BUBBLE,
            guide=(
                (st.samus_x, st.samus_y), (420, 389), (380, 350), (360, 290), (400, 230),
                (360, 175), (360, 130), (260, 130), (210, 139),
            ),
            chords=chords,
            goal="region",
            goal_x=(120, 235),
            goal_y=(90, 170),
            goal_grounded=False,
            chunk=3,
            width=140,
            jobs=24,
            per_cell=20,
            tube=92.0,
            max_frames=450,
            smooth=True,
        )
        play_beam(session, climb, label=f"{label}_chimney")
    if session.state.samus_y < 672:
        prev_y, ground_stall = -1, 0
        for _ in range(360):
            st = check_alive_and_room(session, (ROOM_BUBBLE,), label=label)
            if st.samus_y >= 672:
                break
            if st.samus_y >= 646 and st.vertical_direction == 0 and 66 <= st.samus_x <= 94:
                break
            tx = 128 if st.samus_y < 515 else (122 if st.samus_y < 570 else (90 if st.samus_y < 605 else 80))
            ground_stall = (
                ground_stall + 1
                if (st.vertical_direction == 0 and abs(st.samus_y - prev_y) <= 2 and st.samus_y < 645)
                else 0
            )
            prev_y = st.samus_y
            keys = moonwalk_steer(st, tx, tol=4, dash=False)
            if ground_stall >= 10:
                hold(session, 1, *(keys or ("RIGHT",)), "A", reason=f"{label}_drop_hop")
                ground_stall = 0
            else:
                hold(session, 1, *keys, reason=f"{label}_drop")
        else:
            raise TimeoutError(f"{label}: failed to reach r42 PB floor at ({session.state.samus_x},{session.state.samus_y})")
        if read_room_tile_type(env, 42, 4) != 0:
            for _ in range(60):
                st = session.state
                if 68 <= st.samus_x <= 90 and st.vertical_direction == 0:
                    break
                hold(session, 1, *moonwalk_steer(st, 78, tol=4, dash=False), reason=f"{label}_pb_align")
            place_power_bomb(session, label=f"{label}_pb")
            for _ in range(180):
                st = check_alive_and_room(session, (ROOM_BUBBLE,), label=label)
                if st.samus_y >= 672:
                    break
                keys = moonwalk_steer(st, 76, tol=4, dash=False)
                hold(session, 1, *keys, reason=f"{label}_pb_wait")
    stand_fully(session, label=f"{label}_stand_mid")
    prev_y, ground_stall = -1, 0
    for _ in range(420):
        st = check_alive_and_room(session, (ROOM_BUBBLE,), label=label)
        if st.samus_y >= 888 and st.vertical_direction == 0:
            break
        tx = 72 if st.samus_y < 765 else (140 if st.samus_y < 860 else 80)
        ground_stall = (
            ground_stall + 1
            if (st.vertical_direction == 0 and abs(st.samus_y - prev_y) <= 2)
            else 0
        )
        prev_y = st.samus_y
        keys = moonwalk_steer(st, tx, tol=4, dash=False)
        if ground_stall >= 10:
            hold(session, 10, *(keys or ("RIGHT",)), "A", reason=f"{label}_lower_hop")
            ground_stall = 0
        else:
            hold(session, 1, *keys, reason=f"{label}_lower_drop")
    stand_fully(session, label=f"{label}_stand")
    ensure_beam_ready(session, label=label)
    return beam_door_exit(
        session, ROOM_UPPER_NORFAIR_FARM, "LEFT", label=label, shoot_y=(864, 924), keep_y=904,
        allowed_rooms=(ROOM_BUBBLE, ROOM_UPPER_NORFAIR_FARM),
    )


def play_prkd_business_center_to_warehouse(session: ControllerSession) -> SuperMetroidState:
    """PRKD Business Center (0xA7DE -> 0xA6A1) climb without Space Jump + elevator UP."""
    from super_metroid.routes.skills.beam import BeamSpec, play_beam

    label = "prkd_business_center_to_warehouse"
    require_room(session, ROOM_BUSINESS, label)
    ensure_beam_ready(session, label=label)
    chords = ("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B", "U")
    st = session.state
    spec = BeamSpec(
        room=ROOM_BUSINESS,
        guide=(
            (st.samus_x, st.samus_y),
            (180, 1335), (68, 1235), (172, 1125), (178, 1015),
            (124, 905), (180, 845), (128, 765), (58, 702), (128, 683),
        ),
        chords=chords,
        goal="region",
        goal_x=(110, 146),
        goal_y=(665, 695),
        goal_grounded=True,
        chunk=3,
        width=160,
        jobs=24,
        per_cell=24,
        tube=96.0,
        max_frames=650,
        smooth=True,
    )
    play_beam(session, spec, label=f"{label}_climb")
    return board_elevator(session, ROOM_WAREHOUSE, pad_x=128, direction="UP", label=label)


def play_prkd_single_chamber_return(session: ControllerSession) -> SuperMetroidState:
    """PRKD Row 131 (0xAD5E -> 0xACB3): Single Chamber return without Space Jump."""
    from super_metroid.routes.controller_common import morph_pose_confirmed
    from super_metroid.routes.kpdr.norfair import ridley_return as rr
    from super_metroid.routes.skills.beam import BeamSpec, play_beam, play_door_leg

    label = "prkd_single_chamber_return"
    require_room(session, rr.ROOM_SINGLE_CHAMBER, label)
    ensure_beam_ready(session, label=label)
    chords = ("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B", "U+X", "R+X", "L+X")

    # 1. Reach c79..80 crumble stack (x~1276) and drop into r10..12 (y>=175).
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=rr.ROOM_SINGLE_CHAMBER,
            guide=((st.samus_x, st.samus_y), (1390, 128), (1315, 118), (1276, 118)),
            chords=chords, goal_x=(1266, 1292), goal_y=(88, 125),
            chunk=3, width=120, jobs=24, tube=95, no_damage=True, max_frames=180,
        ),
        label=f"{label}_to_crumble",
    )
    for _ in range(160):
        st = check_alive_and_room(session, (rr.ROOM_SINGLE_CHAMBER,), label=label)
        if st.samus_y >= 175:
            break
        hold(session, 1, *moonwalk_steer(st, 1276, tol=4, dash=False), reason=f"{label}_crumble")
    else:
        raise TimeoutError(f"{label}: did not drop through c79 crumble: {session.state}")

    # 2. Cross under c76..78 and hop over c71/c67 pillars to c62 floor (x~1004, y~187), bomb c61.
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=rr.ROOM_SINGLE_CHAMBER,
            guide=((st.samus_x, st.samus_y), (1210, 185), (1140, 110), (1075, 110), (1004, 187)),
            chords=chords, goal_x=(994, 1020), goal_y=(176, 196), goal_grounded=True,
            chunk=3, width=180, jobs=24, tube=110, no_damage=True, max_frames=340,
        ),
        label=f"{label}_to_c61",
    )
    rr._morph_bomb_through(
        session, tile_row=11, tile_col=61, approach_x=1004, direction="LEFT",
        pass_x=970, label=f"{label}_b61",
    )
    stand_fully(session, label=f"{label}_s61")
    ensure_beam_ready(session, label=label)

    # 3. Hop over c57/c53 pillars to c49 floor (x~796, y~187), bomb c48.
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=rr.ROOM_SINGLE_CHAMBER,
            guide=((st.samus_x, st.samus_y), (920, 110), (855, 110), (796, 187)),
            chords=chords, goal_x=(786, 812), goal_y=(176, 196), goal_grounded=True,
            chunk=3, width=180, jobs=24, tube=110, no_damage=True, max_frames=300,
        ),
        label=f"{label}_to_c48",
    )
    rr._morph_bomb_through(
        session, tile_row=11, tile_col=48, approach_x=796, direction="LEFT",
        pass_x=762, label=f"{label}_b48",
    )
    stand_fully(session, label=f"{label}_s48")
    ensure_beam_ready(session, label=label)

    # 4. Climb stairs onto r09 floor (x~556, y~139) and morph roll west through r08 tunnel to c14.
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=rr.ROOM_SINGLE_CHAMBER,
            guide=((st.samus_x, st.samus_y), (660, 155), (596, 132), (556, 139)),
            chords=chords, goal_x=(544, 572), goal_y=(115, 146), goal_grounded=True,
            chunk=3, width=120, jobs=24, tube=95, no_damage=True, max_frames=180,
        ),
        label=f"{label}_to_tunnel",
    )
    morph_pose_confirmed(session, label=f"{label}_morph_w")
    for _ in range(240):
        st = check_alive_and_room(session, (rr.ROOM_SINGLE_CHAMBER,), label=label)
        if st.samus_x <= 228:
            break
        hold(session, 1, "LEFT", reason=f"{label}_roll_w")
    else:
        raise TimeoutError(f"{label}: stalled in r08 west tunnel at ({session.state.samus_x},{session.state.samus_y})")

    # 5. Roll out of r08, unmorph/jump west across the c9..13 shaft onto the west sill, exit to Bubble.
    st = session.state
    door_spec = BeamSpec(
        room=rr.ROOM_SINGLE_CHAMBER,
        guide=((st.samus_x, st.samus_y), (185, 128), (110, 125), (36, 132)),
        chords=chords + ("U", "L+U", "U+A", "L+B+X", "L+A+X"),
        goal="door", goal_x=(12, 56), goal_y=(90, 160),
        chunk=3, width=160, jobs=24, tube=110, no_damage=True, max_frames=220,
    )
    return play_door_leg(session, (door_spec,), ROOM_BUBBLE, label=f"{label}_door", keep=3)


__all__ = [
    "play_bubble_direct_to_farm",
    "play_business_center_to_warehouse",
    "play_business_to_frog_save",
    "play_business_to_ice_gate",
    "play_farm_to_bubble",
    "play_frog_save_return",
    "play_frog_save_to_speedway",
    "play_frog_speedway_return",
    "play_prkd_bubble_direct_to_farm",
    "play_prkd_business_center_to_warehouse",
    "play_prkd_single_chamber_return",
    "play_speedway_to_farm",
    "play_un_farm_to_frog_speedway",
]
