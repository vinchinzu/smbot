"""Norfair Business ↔ Frog Save, Frog Speedway, and post-Speed farm shortcuts.

Business Center → Frog Save is the accepted continuous extension (save
milestone). Frog Speedway is a post-Speed shortcut only (Boost Blocks need
Speed Booster). Farm → Bubble is scaffold-only until a pure card exists.
"""

# Ticket k4 (K4.0 save milestone).

from __future__ import annotations

import dataclasses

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
    """Upper Norfair Farming Room (0xAF72 -> 0xB106): arm-pumped sprint, raced short hop, early door shot."""
    from super_metroid.routes.skills.race import RolloutSession

    label = "un_farm_to_frog_speedway"
    require_room(session, ROOM_UPPER_NORFAIR_FARM, label)
    ensure_beam_ready(session, label=label)

    def _run_sprint(sess: ControllerSession, jx: int, jlen: int, pump: bool) -> SuperMetroidState | None:
        jf = -1
        for frame in range(210):
            st = sess.state
            if st.health <= 0 or st.room_id not in (ROOM_UPPER_NORFAIR_FARM, ROOM_FROG_SPEEDWAY):
                return None
            if st.room_id == ROOM_FROG_SPEEDWAY or st.game_state != 8 or st.door_transition:
                return wait_ordinary_room(sess, ROOM_FROG_SPEEDWAY, settle_frames=320, label=label)
            if st.samus_y > 165:
                return None
            if st.vertical_direction == 0 and not st.facing_left:
                hold(sess, 1, "LEFT", reason=f"{label}_turn")
                continue
            if jf < 0 and st.samus_x <= jx and st.vertical_direction == 0:
                jf = frame
            keys: list[str] = ["LEFT", "B"]
            if jf >= 0 and frame - jf < jlen:
                keys.append("A")
            elif pump and st.vertical_direction == 0 and (frame & 1):
                keys.append("L")
            if st.samus_x <= 260 and frame % 7 == 0:
                keys.append("X")
            hold(sess, 1, *keys, reason=label)
        return None

    env = getattr(session, "env", None)
    if env is not None:
        snap = env.em.get_state()
        best: tuple[int, int, int, bool] | None = None
        for jx in (316, 308):
            for jlen in (4, 6, 8):
                env.em.set_state(snap)
                env.data.update_ram()
                trial = RolloutSession(env)
                out = _run_sprint(trial, jx, jlen, True)
                if out is not None and (best is None or trial.frame < best[0]):
                    best = (trial.frame, jx, jlen, True)
        env.em.set_state(snap)
        env.data.update_ram()
        if best is not None:
            res = _run_sprint(session, best[1], best[2], best[3])
            if res is not None:
                return res

    for frame in range(280):
        st = check_alive_and_room(session, (ROOM_UPPER_NORFAIR_FARM, ROOM_FROG_SPEEDWAY), label=label)
        if st.room_id == ROOM_FROG_SPEEDWAY or st.game_state != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_FROG_SPEEDWAY, settle_frames=320, label=label)
        if st.vertical_direction == 0 and not st.facing_left:
            hold(session, 1, "LEFT", reason=f"{label}_turn")
            continue
        if st.samus_y > 165:
            fly_gates(session, [(240, 128), (96, 128)], label=f"{label}_recover", fall_speed=1, allowed_rooms=(ROOM_UPPER_NORFAIR_FARM,))
            return beam_door_exit(
                session, ROOM_FROG_SPEEDWAY, "LEFT", label=label, shoot_y=(96, 152), keep_y=136,
                allowed_rooms=(ROOM_UPPER_NORFAIR_FARM, ROOM_FROG_SPEEDWAY),
            )
        in_pit = 210 <= st.samus_x <= 316
        jump = (in_pit and (st.vertical_direction == 0 or (st.vertical_direction == 1 and st.samus_y > 118)))
        shoot = st.samus_x <= 260 and (frame % 7 == 0)
        hold(
            session, 1, "LEFT", "B",
            *(("X",) if shoot else ()), *(("A",) if jump else ()),
            reason=label,
        )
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
    """PRKD Bubble Mountain (0xACB3 -> 0xAF72) without Space Jump: fast chimney + mid-air PB + direct door beam."""
    from super_metroid.routes.skills.beam import BeamSpec, play_beam, play_door_leg

    label = "prkd_bubble_direct_to_farm"
    require_room(session, ROOM_BUBBLE, label)
    env = session.env
    ensure_beam_ready(session, label=label)

    # 1. If east of the dividing pillar and above the PB floor, climb over the top (x<=250, y<=175).
    if session.state.samus_x > 245 and session.state.samus_y < 672:
        from super_metroid.routes.skills.beam import with_pumps

        st = session.state
        chords = with_pumps((
            "-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B",
            "L+A+B", "R+A+B", "L+B+X", "L+A+X",
        ))
        climb = BeamSpec(
            room=ROOM_BUBBLE,
            guide=(
                (st.samus_x, st.samus_y),
                (400, 340), (360, 240), (350, 140), (240, 140),
            ),
            chords=chords,
            goal="region",
            goal_x=(180, 250),
            goal_y=(90, 175),
            goal_grounded=False,
            chunk=3,
            width=240,
            per_cell=24,
            tube=130.0,
            speed_weight=12.0,
            no_damage=True,
            max_frames=220,
        )
        play_beam(session, climb, label=f"{label}_chimney")

    # 2. Pure freefall down the left shaft: pure-DOWN mid-air morph (no L/R on DOWN frames so morph
    # succeeds immediately), arm PB while falling, and drop 1 PB right onto r42 c04..05 (y>=658)
    # where blast travel is ~0px (76f break vs 131f from y=520), then center on c04 (x=72).
    if session.state.samus_y < 674:
        pb0 = session.state.power_bombs
        pb_laid = read_room_tile_type(env, 42, 4) == 0
        pb_wait = 0
        down_t = 0
        for _ in range(260):
            st = check_alive_and_room(session, (ROOM_BUBBLE,), label=label)
            if st.samus_y >= 674:
                break
            if st.samus_y < 240:
                tx = 195
            elif st.samus_y < 510:
                tx = 122
            elif st.samus_y < 580:
                tx = 92
            else:
                tx = 72
            if pb_laid and st.samus_y >= 640:
                pb_wait += 1
                if pb_wait >= 130 and read_room_tile_type(env, 42, 4) != 0 and st.power_bombs > 0:
                    pb_laid = False
                    pb_wait = 0
                    pb0 = st.power_bombs
                    continue
                steer = ("LEFT",) if st.samus_x > 72 else ("RIGHT",) if st.samus_x < 71 else ()
                if st.selected_item != 0:
                    hold(session, 1, "Y", *steer, reason=f"{label}_pb_cancel")
                else:
                    hold(session, 1, *steer, reason=f"{label}_pb_wait")
                continue
            if not pb_laid and not is_morph(st.pose) and st.samus_y >= 175 and st.samus_x <= 245:
                btns = ("DOWN",) if down_t % 2 == 0 else ()
                down_t += 1
                hold(session, 1, *btns, reason=f"{label}_morph_fall")
                continue
            if st.samus_x > tx + 2:
                steer = ("LEFT",)
            elif st.samus_x < tx - 2:
                steer = ("RIGHT",)
            else:
                steer = ()
            if pb_laid:
                if st.selected_item != 0:
                    hold(session, 1, "Y", *steer, reason=f"{label}_pb_cancel_air")
                else:
                    hold(session, 1, *steer, reason=f"{label}_pb_fall")
                continue
            if is_morph(st.pose) and st.selected_item != 3:
                hold(session, 1, "SELECT", *steer, reason=f"{label}_sel_pb")
                hold(session, 1, *steer, reason=f"{label}_sel_rel")
                continue
            if is_morph(st.pose) and st.selected_item == 3 and st.samus_y >= 658:
                hold(session, 1, "X", *steer, reason=f"{label}_lay_pb")
                if session.state.power_bombs < pb0:
                    pb_laid = True
                continue
            hold(session, 1, *steer, reason=f"{label}_freefall")
        else:
            raise TimeoutError(
                f"{label}: failed to break r42 PB floor at ({session.state.samus_x},{session.state.samus_y})"
            )

    # 3. Drop straight through the narrow r42..r47 c04 chute, then beam east past r52 c05,
    # unmorph, shoot bottom-left door cap, and exit with camera_y aligned (0x0915 watch).
    from super_metroid.routes.skills.beam import with_pumps

    for _ in range(70):
        st = check_alive_and_room(session, (ROOM_BUBBLE,), label=label)
        if st.samus_y >= 754:
            break
        steer = ("LEFT",) if st.samus_x > 73 else ("RIGHT",) if st.samus_x < 70 else ()
        hold(session, 1, *steer, reason=f"{label}_chute")
    st_l = session.state
    cap = 0x10002 + 2 * (56 * 32 + 1)
    door_spec = BeamSpec(
        room=ROOM_BUBBLE,
        guide=(
            (st_l.samus_x, st_l.samus_y),
            (108, 825), (108, 885), (70, 907), (18, 907),
        ),
        chords=with_pumps(("-", "L", "R", "U", "L+U", "R+U", "L+B", "L+B+X", "L+X", "L+A", "L+A+B", "L+B+A+X", "R+B", "R+B+X", "R+X", "R+A", "D")),
        goal="door",
        goal_x=(10, 48),
        goal_y=(885, 920),
        chunk=2,
        width=200,
        per_cell=20,
        tube=95.0,
        speed_weight=10.0,
        no_damage=True,
        max_frames=180,
        extra_frames=18,
        watch=((cap, 0x1000), (0x0CCE, 1), (0x0A1C, 1), (0x0915, 4)),
        reward=((cap, 0x1000, 0, 260.0),),
    )
    # Width 200 can prune every door line (v11 entry E72 RNG 0xF41E: 0 hits); 400 found it at 125f.
    wide_spec = dataclasses.replace(door_spec, width=400, per_cell=30, max_frames=260)
    return play_door_leg(session, (door_spec, wide_spec), ROOM_UPPER_NORFAIR_FARM, label=f"{label}_door", keep=20)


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


_FAST_CRUMBLE_DROP_SEQ: tuple[tuple[int, tuple[str, ...]], ...] = (
    (1, ("LEFT", "B", "A")),
    (4, ("LEFT", "B")),
    (1, ("DOWN", "B")),
    (4, ("RIGHT", "B")),
    (2, ("B",)),
    (4, ()),
    (1, ("LEFT",)),
    (8, ()),
    (4, ("RIGHT",)),
    (3, ()),
    (1, ("DOWN", "RIGHT")),
    (6, ()),
    (1, ("LEFT",)),
    (1, ("LEFT", "A")),
    (7, ()),
    (1, ("UP",)),
    (4, ()),
)


def _search_fast_crumble_drop(session: ControllerSession, *, room_id: int, label: str) -> None:
    """Live save/restore search for the ~48f 1-frame-hop + crouch-clip crumble drop on c79..80."""
    import numpy as np
    from super_metroid.routes.skills.race import RolloutSession

    class _ProbeRec(RolloutSession):
        def __init__(self, e):
            super().__init__(e)
            self.acts: list[np.ndarray] = []

        def step(self, action, reason=""):
            a = np.asarray(action, dtype=np.int8)
            self.acts.append(a.copy())
            return super().step(a, reason)

    env = session.env
    saved = env.em.get_state()
    best_acts: list[np.ndarray] | None = None

    for hop_x in (1314, 1312, 1310, 1308, 1306, 1304, 1302, 1298):
        env.em.set_state(saved)
        env.data.update_ram()
        rec = _ProbeRec(env)
        for _ in range(32):
            if rec.state.samus_x <= hop_x:
                break
            hold(rec, 1, "LEFT", "B", reason="run_c81")
        landed = False
        for count, btns in _FAST_CRUMBLE_DROP_SEQ:
            for _ in range(count):
                hold(rec, 1, *btns, reason="fast_crumble")
                st = rec.state
                if (
                    st.room_id == room_id
                    and st.samus_y >= 186
                    and st.vertical_direction == 0
                    and not is_morph(st.pose)
                    and st.pose not in (39, 40, 61, 62)
                ):
                    landed = True
                    break
            if landed:
                break
        if landed and rec.state.samus_x >= 1270:
            if best_acts is None or len(rec.acts) < len(best_acts):
                best_acts = rec.acts

    env.em.set_state(saved)
    env.data.update_ram()
    if best_acts is not None:
        for act in best_acts:
            session.step(act, f"{label}_crumble")
        return

    # Fallback: step onto c79..80 and drop cleanly.
    for _ in range(160):
        st = check_alive_and_room(session, (room_id,), label=label)
        if st.samus_y >= 186 and st.vertical_direction == 0:
            return
        hold(session, 1, *moonwalk_steer(st, 1280, tol=4, dash=False), reason=f"{label}_crumble_fb")
    raise TimeoutError(f"{label}: did not drop through c79..80 crumble: {session.state}")


def _search_bomb_wall_pass(
    session: ControllerSession,
    *,
    room_id: int,
    jump_x_range: tuple[int, ...],
    j_frames_range: tuple[int, ...],
    wall_col: int,
    wall_x: int,
    pass_x: int,
    sprint_ats: tuple[int, ...],
    label: str,
) -> bool:
    """Live save/restore search: 1-jump over twin pillars, mid-air morph, dual r10/r11 bomb, sprint through."""
    import numpy as np
    from super_metroid.routes.skills.race import RolloutSession

    class _ProbeRec(RolloutSession):
        def __init__(self, e):
            super().__init__(e)
            self.acts: list[np.ndarray] = []

        def step(self, action, reason=""):
            a = np.asarray(action, dtype=np.int8)
            self.acts.append(a.copy())
            return super().step(a, reason)

    env = session.env
    saved = env.em.get_state()
    jump_cands: list[tuple[int, list[np.ndarray], bytes]] = []

    for jx in jump_x_range:
        for jf in j_frames_range:
            env.em.set_state(saved)
            env.data.update_ram()
            rec = _ProbeRec(env)
            ok = False
            for run_f in range(70):
                st = rec.state
                if st.samus_x <= jx and st.vertical_direction == 0:
                    ok = True
                    break
                if run_f & 1:
                    hold(rec, 1, "LEFT", "B", "L", reason="run")
                else:
                    hold(rec, 1, "LEFT", "B", reason="run")
            if not ok:
                continue
            hold(rec, 1, "LEFT", "B", "A", reason="j0")
            for _ in range(jf):
                hold(rec, 1, "DOWN", "B", "A", reason="ju")
            hold(rec, 1, "A", reason="rel_d")
            hold(rec, 1, "DOWN", "LEFT", reason="m1")
            b1_frame: int | None = None
            laid2 = False
            for _ in range(110):
                st = rec.state
                if st.room_id != room_id or st.health <= 0:
                    break
                if st.samus_y >= 165 and st.vertical_direction == 0 and st.samus_x > wall_x + 30:
                    break
                if b1_frame is None and st.samus_x <= wall_x + 12 and 154 <= st.samus_y <= 182 and is_morph(st.pose):
                    b1_frame = len(rec.acts)
                    hold(rec, 2, "LEFT", "X", reason="bomb1")
                    continue
                if (
                    b1_frame is not None
                    and len(rec.acts) - b1_frame >= 16
                    and st.samus_x <= wall_x + 8
                    and st.samus_y >= 190
                    and is_morph(st.pose)
                ):
                    hold(rec, 2, "LEFT", "X", reason="bomb2")
                    laid2 = True
                    break
                hold(rec, 1, "LEFT", reason="sail")
            if b1_frame is not None and laid2:
                jump_cands.append((len(rec.acts), rec.acts, env.em.get_state()))

    jump_cands.sort(key=lambda t: t[0])
    best_frames: int | None = None
    best_actions: list[np.ndarray] | None = None

    for arr_f, pre_acts, st_after_bomb in jump_cands:
        if best_frames is not None and arr_f + 60 >= best_frames:
            break
        for sprint_at in sprint_ats:
            if best_frames is not None and arr_f + sprint_at + 6 >= best_frames:
                break
            env.em.set_state(st_after_bomb)
            env.data.update_ram()
            rec = _ProbeRec(env)
            ut = 0
            for _ in range(sprint_at):
                st = rec.state
                crouched_or_m = is_morph(st.pose) or st.pose in (39, 40, 61, 62)
                need_right = st.samus_x < wall_x + 28
                if crouched_or_m:
                    btns = (
                        ("UP", "RIGHT")
                        if (ut % 2 == 0 and need_right)
                        else (("UP",) if ut % 2 == 0 else (("RIGHT",) if need_right else ()))
                    )
                    hold(rec, 1, *btns, reason="unm")
                    ut += 1
                elif need_right:
                    hold(rec, 1, "RIGHT", reason="retreat")
                else:
                    hold(rec, 1, reason="wait")
            passed = False
            for sp_f in range(48):
                st = rec.state
                if st.samus_x <= pass_x and st.samus_y >= 182 and st.vertical_direction == 0:
                    passed = True
                    break
                if sp_f & 1:
                    hold(rec, 1, "LEFT", "B", "L", reason="sprint")
                else:
                    hold(rec, 1, "LEFT", "B", reason="sprint")
            if passed:
                tot = arr_f + len(rec.acts)
                if best_frames is None or tot < best_frames:
                    best_frames = tot
                    best_actions = pre_acts + rec.acts

    env.em.set_state(saved)
    env.data.update_ram()
    if best_actions is None:
        return False
    for act in best_actions:
        session.step(act, label)
    return True


def play_prkd_single_chamber_return(session: ControllerSession) -> SuperMetroidState:
    """PRKD Row 131 (0xAD5E -> 0xACB3): fast Single Chamber return without Space Jump.

    Uses a 2f-chunk staircase beam + 48f crouch-clip crumble drop, live save/restore
    1-jump + dual-bomb sprints through c61 and c48, a 5 px/f mockball beam through
    the r08 west tunnel, and a fast door leg into Bubble Mountain.
    """
    from super_metroid.routes.controller_common import morph_pose_confirmed
    from super_metroid.routes.kpdr.norfair import ridley_return as rr
    from super_metroid.routes.skills.beam import BeamSpec, play_beam, play_door_leg, with_pumps

    label = "prkd_single_chamber_return"
    room = rr.ROOM_SINGLE_CHAMBER
    require_room(session, room, label)
    ensure_beam_ready(session, label=label)

    # 1. Climb 3-step stairs onto c81 runway and fast-drop through c79..80 crumble stack.
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=room,
            guide=((st.samus_x, st.samus_y), (1440, 123), (1405, 107), (1350, 91), (1314, 91)),
            chords=with_pumps(("-", "L", "L+B", "L+B+A", "L+A", "A")),
            goal="region",
            goal_x=(1304, 1326),
            goal_y=(86, 95),
            goal_grounded=True,
            chunk=2,
            width=160,
            tube=85.0,
            speed_weight=10.0,
            no_damage=True,
            max_frames=130,
        ),
        label=f"{label}_stairs",
    )
    _search_fast_crumble_drop(session, room_id=room, label=f"{label}_drop")

    # 2. Jump over c71/c67, dual-bomb c61 (r10 + r11/r12), sprint through at full speed.
    if not _search_bomb_wall_pass(
        session,
        room_id=room,
        jump_x_range=(1220, 1214, 1208, 1202, 1196),
        j_frames_range=(16, 18, 20, 22, 24, 26),
        wall_col=61,
        wall_x=1008,
        pass_x=990,
        sprint_ats=(32, 36, 40, 44, 48, 52),
        label=f"{label}_c61",
    ):
        st = session.state
        fb_chords = ("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B")
        play_beam(
            session,
            BeamSpec(
                room=room,
                guide=((st.samus_x, st.samus_y), (1210, 185), (1140, 110), (1075, 110), (1004, 187)),
                chords=fb_chords, goal_x=(994, 1020), goal_y=(176, 196), goal_grounded=True,
                chunk=3, width=180, tube=110, no_damage=True, max_frames=340,
            ),
            label=f"{label}_to_c61_fb",
        )
        rr._morph_bomb_through(
            session, tile_row=11, tile_col=61, approach_x=1004, direction="LEFT",
            pass_x=970, label=f"{label}_b61_fb",
        )
        stand_fully(session, label=f"{label}_s61_fb")
        ensure_beam_ready(session, label=label)

    # 3. Jump over c57/c53, dual-bomb c48 (r10 + r11/r12), sprint through to x<=780.
    if not _search_bomb_wall_pass(
        session,
        room_id=room,
        jump_x_range=(992, 986, 980, 974, 968),
        j_frames_range=(16, 18, 20, 22, 24, 26),
        wall_col=48,
        wall_x=800,
        pass_x=780,
        sprint_ats=(36, 40, 44, 48, 52, 56),
        label=f"{label}_c48",
    ):
        st = session.state
        fb_chords = ("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B")
        play_beam(
            session,
            BeamSpec(
                room=room,
                guide=((st.samus_x, st.samus_y), (920, 110), (855, 110), (796, 187)),
                chords=fb_chords, goal_x=(786, 812), goal_y=(176, 196), goal_grounded=True,
                chunk=3, width=180, tube=110, no_damage=True, max_frames=300,
            ),
            label=f"{label}_to_c48_fb",
        )
        rr._morph_bomb_through(
            session, tile_row=11, tile_col=48, approach_x=796, direction="LEFT",
            pass_x=762, label=f"{label}_b48_fb",
        )
        stand_fully(session, label=f"{label}_s48_fb")
        ensure_beam_ready(session, label=label)

    # 4. Climb stairs and mockball west through the r08 tunnel at 4-5 px/frame to c14.
    st = session.state
    try:
        play_beam(
            session,
            BeamSpec(
                room=room,
                guide=((st.samus_x, st.samus_y), (725, 165), (665, 122), (615, 137), (480, 137), (340, 137), (216, 137)),
                chords=("-", "L", "L+B", "L+B+A", "L+A", "A", "D", "L+D", "D+A", "L+B+D"),
                goal="region",
                goal_x=(206, 224),
                goal_y=(130, 148),
                goal_grounded=False,
                chunk=2,
                width=180,
                per_cell=20,
                tube=95.0,
                speed_weight=10.0,
                no_damage=True,
                max_frames=220,
            ),
            label=f"{label}_mockball",
        )
    except TimeoutError:
        st = session.state
        fb_chords = ("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B")
        play_beam(
            session,
            BeamSpec(
                room=room,
                guide=((st.samus_x, st.samus_y), (660, 155), (596, 132), (556, 139)),
                chords=fb_chords, goal_x=(544, 572), goal_y=(115, 146), goal_grounded=True,
                chunk=3, width=120, tube=95, no_damage=True, max_frames=180,
            ),
            label=f"{label}_to_tunnel_fb",
        )
        morph_pose_confirmed(session, label=f"{label}_morph_fb")
        for _ in range(240):
            st = check_alive_and_room(session, (room,), label=label)
            if st.samus_x <= 228:
                break
            hold(session, 1, "LEFT", reason=f"{label}_roll_fb")

    # 5. Exit r08 tunnel, cross c9..13 onto the west sill, shoot blue door early, and settle in Bubble Mountain.
    st = session.state
    cap = 0x10002 + 2 * (6 * 96 + 1)
    door_chords = (
        "-", "L", "R", "U", "L+U", "R+U", "A", "L+A", "R+A", "U+A", "L+U+A",
        "L+B", "L+B/L+B+l", "L+A+B", "R+B", "R+A+B", "L+B+X", "L+A+X", "L+B+A+X", "L+X",
    )
    door_spec = BeamSpec(
        room=room,
        guide=((st.samus_x, st.samus_y), (201, 148), (165, 139), (130, 139), (20, 139)),
        chords=door_chords,
        goal="door",
        goal_x=(12, 52),
        goal_y=(100, 155),
        chunk=2,
        width=220,
        per_cell=20,
        tube=115.0,
        speed_weight=12.0,
        no_damage=True,
        max_frames=205,
        extra_frames=16,
        watch=((cap, 0x1000), (0x0CCE, 1), (0x0915, 4)),
        reward=((cap, 0x1000, 0, 200.0),),
    )
    try:
        return play_door_leg(session, (door_spec,), ROOM_BUBBLE, label=f"{label}_door", keep=16)
    except TimeoutError:
        door_fb = BeamSpec(
            room=room,
            guide=((st.samus_x, st.samus_y), (176, 190), (156, 267), (156, 185), (128, 139), (20, 139)),
            chords=door_chords,
            goal="door",
            goal_x=(12, 52),
            goal_y=(100, 155),
            chunk=2,
            width=220,
            per_cell=20,
            tube=115.0,
            speed_weight=12.0,
            no_damage=True,
            max_frames=195,
            watch=((cap, 0x1000), (0x0CCE, 1)),
            reward=((cap, 0x1000, 0, 220.0),),
        )
        return play_door_leg(session, (door_fb,), ROOM_BUBBLE, label=f"{label}_door_fb", keep=6)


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
