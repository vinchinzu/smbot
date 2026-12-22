"""Below Spazer solid top → Super green door → Spazer Room."""

from __future__ import annotations

from super_metroid.ram import SuperMetroidState
from super_metroid.routes.controller_common import (
    hold,
    require_room,
    select_weapon,
    unmorph,
    wait_ordinary_room,
)
from super_metroid.routes.rooms.rooms import ROOM_BELOW_SPAZER, ROOM_SPAZER
from super_metroid.routes.rooms.spazer.climb import play_below_spazer_climb
from super_metroid.routes.rooms.spazer.geometry import (
    DOOR_X_MIN,
    SOLID_TOP_X_MIN,
    SOLID_TOP_Y,
    TOP_Y_MAX,
    in_below_spazer,
    is_lag_pose,
    on_solid_top,
    on_super_door_approach,
    solid_ish_top,
)
from super_metroid.routes.rooms.spazer.helpers import play_script
from super_metroid.routes.rooms.spazer.scripts import TOP_DOOR_APPROACH_RLE
from super_metroid.routes.rle import break_rle_lag
from super_metroid.routes.runtime import ControllerSession


def approach_super_door_from_top(session: ControllerSession) -> SuperMetroidState:
    """From solid top / node4, morph-tunnel crawl to Super-door approach band.

    Mainline door approach: guide-shaped morph tunnel + RIGHT hops to green
    Super lip. Open-loop must not break lag mid-script (pose 137 @ x≈411 is
    part of hop timing).
    """
    if on_super_door_approach(session.state):
        return session.state
    # Clear pre-RLE lag only; mid-script lag is intentional.
    if is_lag_pose(session.state):
        break_rle_lag(session)

    if int(session.state.samus_x) < DOOR_X_MIN:
        play_script(
            session,
            TOP_DOOR_APPROACH_RLE,
            reason="spazer_top_door_tunnel",
            room_id=ROOM_BELOW_SPAZER,
            stop_when=on_super_door_approach,
            on_lag="ignore",
        )

    if not on_super_door_approach(session.state):
        unmorph(session)
        for _ in range(80):
            if not in_below_spazer(session.state):
                return session.state
            if on_super_door_approach(session.state):
                return session.state
            hold(session, 1, "RIGHT", "B", reason="spazer_door_approach")
    return session.state


def play_below_spazer_to_spazer(
    session: ControllerSession,
) -> SuperMetroidState:
    """Below Spazer → Spazer Room via Super green door (climbs if needed).

    Floor entry: climb to solid top, morph-tunnel right to the green Super door
    (bombs=X on shelf — mainline approach), Super, enter Spazer. Pre-door pure
    pin (~460,139) skips climb/tunnel.

    Expected exit: Spazer Room ordinary, just inside left door.
    """
    require_room(session, ROOM_BELOW_SPAZER, "below_spazer_to_spazer")
    unmorph(session)
    break_rle_lag(session)

    if not (on_solid_top(session.state) or on_super_door_approach(session.state)):
        play_below_spazer_climb(session)
        break_rle_lag(session)
        if not solid_ish_top(session.state):
            raise TimeoutError(
                "below_spazer_to_spazer: climb failed solid top "
                f"(need x≥{SOLID_TOP_X_MIN}, y∈{SOLID_TOP_Y} or y≤{TOP_Y_MAX} "
                f"grounded): {session.state}"
            )

    approach_super_door_from_top(session)
    if not on_super_door_approach(session.state):
        raise TimeoutError(
            f"below_spazer_to_spazer: missed green-door lip: {session.state}"
        )

    hold(session, 10, reason="spazer_door_settle")
    select_weapon(session, 2)
    hold(session, 6, reason="spazer_super_ready")
    hold(session, 3, "RIGHT", reason="spazer_face_door")
    hold(session, 3, reason="spazer_face_door_release")
    hold(session, 8, "X", reason="spazer_green_door_super")
    hold(session, 50, reason="spazer_green_door_fuse")
    for _ in range(250):
        state = hold(session, 1, "RIGHT", "B", reason="spazer_enter")
        if state.room_id == ROOM_SPAZER:
            break
    else:
        raise TimeoutError(
            f"below_spazer_to_spazer: green door did not open: {session.state}"
        )
    # The green door's transition outlasts 120f from the door edge (about 145f).
    return wait_ordinary_room(
        session, ROOM_SPAZER, settle_frames=280, label="below_spazer_to_spazer"
    )


def play_prkd_below_spazer_to_spazer(
    session: ControllerSession,
) -> SuperMetroidState:
    """Fast reactive Below Spazer → Spazer Room (replaces RLE script).

    1. Shoot ``r19 c2`` and wall-jump up the west chimney straight to morph against ``r06 c6``.
    2. Lay 1 bomb on ``r06 c6``, back up to crouch and shoot ``r06 c9`` as ``c6`` clears, then roll out.
    3. Unmorph at ``c14``, sprint+arm-pump east, short-hop onto ``c26`` with a mid-air 1-Super shot, enter.
    """
    from super_metroid.routes.controller_common import (
        is_morph,
        read_room_tile_type,
        wait_ordinary_room,
    )
    from super_metroid.routes.rooms.brinstar.early_brinstar import (
        open_right_green_door,
    )
    from super_metroid.routes.skills.beam import BeamSpec, play_beam
    from super_metroid.routes.skills.morph_bomb import bomb_block_and_roll

    label = "prkd_below_spazer_to_spazer"
    require_room(session, ROOM_BELOW_SPAZER, label)
    if is_morph(session.state.pose):
        unmorph(session)
    if int(session.state.selected_item) != 0:
        hold(session, 1, "RIGHT", "B", "Y", reason=f"{label}_cancel_beam")
        if int(session.state.selected_item) != 0:
            select_weapon(session, 0)

    def _tile(row: int, col: int) -> int:
        return 0x10002 + 2 * (row * 32 + col)

    # Break r19 c2 immediately on entry (~16f) so the climb beam never stalls below the chimney!
    for f in range(24):
        if read_room_tile_type(session.env, 19, 2) == 0:
            break
        btns = ["UP"]
        if session.state.samus_x < 40:
            btns.append("RIGHT")
        elif session.state.samus_x > 44:
            btns.append("LEFT")
        if f % 3 == 1:
            btns.append("X")
        hold(session, 1, *btns, reason=f"{label}_preshot_r19")

    shot_block = _tile(19, 2)
    st0 = session.state
    play_beam(
        session,
        BeamSpec(
            room=ROOM_BELOW_SPAZER,
            guide=(
                (st0.samus_x, st0.samus_y), (48, 335), (48, 280), (48, 220), (48, 160), (48, 100), (88, 105),
            ),
            chords=(
                "-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A",
                "U", "U+X", "U+L+X", "U+R+X", "X", "R+X", "L+X",
                "D", "D+R", "D+A", "D+R+A", "D/-", "D+R/R",
            ),
            goal="region",
            goal_x=(84, 92),
            goal_y=(102, 108),
            goal_grounded=False,
            watch=((shot_block, 0x1000),),
            reward=((shot_block, 0x1000, 0, 160.0),),
            chunk=2,
            width=280,
            per_cell=26,
            tube=80.0,
            speed_weight=4.0,
            max_drop=80,
            miss_cost=15.0,
            footing_quota=0.25,
            max_frames=220,
            energy_weight=15.0,
            smooth=False,
        ),
        label=f"{label}_climb",
    )

    # Ensure morphed tight against r06 c6 (x>=87), then lay 1 bomb.
    dn_prev = False
    for _ in range(25):
        st = session.state
        if is_morph(st.pose) and st.samus_x >= 87:
            break
        if st.pose in (55, 56):
            hold(session, 1, "RIGHT", reason=f"{label}_mwait")
            dn_prev = False
        elif not is_morph(st.pose):
            btns = ("RIGHT",) if dn_prev else ("DOWN", "RIGHT")
            hold(session, 1, *btns, reason=f"{label}_morph")
            dn_prev = not dn_prev
        else:
            hold(session, 1, "RIGHT", reason=f"{label}_align_b1")
            dn_prev = False
    hold(session, 1, "RIGHT", "X", reason=f"{label}_lay_b1")

    # Roll left outside bomb bounce radius (x<=66), unmorph to crouch facing right,
    # and shoot r06 c9 the frame r06 c6 breaks (eliminates bomb #2 completely).
    env = session.env
    up_prev = False
    shot_c9 = False
    for _ in range(80):
        c6 = read_room_tile_type(env, 6, 6)
        st = session.state
        if c6 == 0 and shot_c9:
            break
        if is_morph(st.pose):
            if st.samus_x > 66:
                hold(session, 1, "LEFT", reason=f"{label}_b1_back")
                up_prev = False
            else:
                btns = ("RIGHT",) if up_prev else ("UP", "RIGHT")
                hold(session, 1, *btns, reason=f"{label}_b1_crouch")
                up_prev = not up_prev
        elif st.pose in (55, 56):
            hold(session, 1, "RIGHT", reason=f"{label}_b1_uwait")
            up_prev = False
        elif st.pose in (39, 40):
            if not st.facing_right:
                hold(session, 1, "RIGHT", reason=f"{label}_b1_face")
            elif c6 == 0:
                hold(session, 1, "X", reason=f"{label}_shoot_c9")
                shot_c9 = True
            else:
                hold(session, 1, reason=f"{label}_b1_wait")
        else:
            hold(session, 1, "DOWN", reason=f"{label}_b1_down")

    # Fallback if c6 somehow didn't clear.
    if read_room_tile_type(env, 6, 6) != 0:
        bomb_block_and_roll(
            session, direction="RIGHT", tile_addr=_tile(6, 6), exit_x=136, label=f"{label}_b1_fb",
        )

    # Immediately morph and roll through the open r06 c6..c13 tunnel to c14 (x>=220).
    dn_prev = False
    for _ in range(120):
        st = session.state
        if st.samus_x >= 220:
            break
        if st.samus_x >= 134 and read_room_tile_type(env, 6, 9) != 0:
            bomb_block_and_roll(
                session, direction="RIGHT", tile_addr=_tile(6, 9), exit_x=220, label=f"{label}_b2_fb",
            )
            break
        if st.pose in (55, 56):
            hold(session, 1, "RIGHT", reason=f"{label}_rmwait")
            dn_prev = False
        elif not is_morph(st.pose):
            btns = ("RIGHT",) if dn_prev else ("DOWN", "RIGHT")
            hold(session, 1, *btns, reason=f"{label}_remorph")
            dn_prev = not dn_prev
        else:
            hold(session, 1, "RIGHT", reason=f"{label}_roll_out")
            dn_prev = False

    # Unmorph at c14, arm-pump sprint east, short-hop onto c26 sill, unspin mid-air to
    # fire 1 Super early so the green door is already open on arrival.
    up_prev = False
    sel_cool = 0
    fired = False
    unspin_cool = 0
    in_jump = 0
    s_before = int(session.state.super_missiles)
    for k in range(150):
        st = session.state
        if st.room_id == ROOM_SPAZER or st.game_state != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_SPAZER, settle_frames=260, label=label)
        if is_morph(st.pose) or st.pose in (39, 40, 55, 56):
            btns = ("RIGHT", "B") if up_prev else ("UP", "RIGHT", "B")
            hold(session, 1, *btns, reason=f"{label}_unmorph_exit")
            up_prev = not up_prev
            continue
        up_prev = False
        btns = ["RIGHT", "B"]
        if in_jump > 0:
            btns.append("A")
            in_jump -= 1
        elif st.vertical_direction == 0 and st.samus_y > 142 and 380 <= st.samus_x <= 412:
            btns.append("A")
            in_jump = 7
        if not fired and st.selected_item != 2 and sel_cool == 0 and s_before >= 1:
            btns.append("SELECT")
            sel_cool = 2
        elif sel_cool > 0:
            sel_cool -= 1
        elif fired and st.selected_item != 0:
            btns.append("Y")
        if unspin_cool > 0:
            unspin_cool -= 1
        elif not fired and st.movement_type == 3 and st.samus_x >= 395 and st.samus_y <= 144:
            btns = ["RIGHT", "B", "UP"]
            unspin_cool = 1
        elif (
            not fired
            and st.selected_item == 2
            and st.samus_x >= 395
            and 100 <= st.samus_y <= 145
            and st.movement_type != 3
        ):
            btns.append("X")
            fired = True
        elif st.vertical_direction == 0 and "SELECT" not in btns and "Y" not in btns and k % 2 == 0:
            btns.append("L")
        hold(session, 1, *btns, reason=f"{label}_sill_dash")

    return open_right_green_door(
        session, ROOM_BELOW_SPAZER, ROOM_SPAZER, label=label, shoot_y=(100, 154),
    )


__all__ = [
    "approach_super_door_from_top",
    "play_below_spazer_to_spazer",
    "play_prkd_below_spazer_to_spazer",
]
