"""Early Maridia entry from the west side of the intact tube."""

from super_metroid.ram import ADDR_EVENT_FLAGS, SuperMetroidState, read_wram_u8
from super_metroid.routes.controller_common import (
    hold,
    hold_until,
    is_morph,
    morph_pose_confirmed,
    read_room_tile_type,
    require_room,
    select_weapon,
    wait_ordinary_room,
    wait_until,
)
from super_metroid.routes.runtime import ControllerSession
from super_metroid.routes.skills.shinespark import SPARK_POSES
from super_metroid.routes.skills.shinespark_plans import short_charge_plan

ROOM_TUBE = 0xCEFB
ROOM_BOYON_GATE = 0xCF80
ROOM_MAIN_STREET = 0xCFC9
ROOM_EVEREST = 0xD0B9
ROOM_CRAB_SHAFT = 0xD1A3
ROOM_AQUEDUCT = 0xD5A7
ROOM_BOTWOON_HALLWAY = 0xD617
ROOM_BOTWOON = 0xD95E
_TUBE_BROKEN_MASK = 0x08


def _run_and_lay_power_bomb(session: ControllerSession, label: str) -> None:
    """Select Power Bombs while running right to the glass ledge (x>=166), then
    brake, morph and lay the bomb right away, whatever the entry speed."""
    sel_prev = False
    for _ in range(90):
        st = session.state
        if st.samus_x >= 166 and st.selected_item == 3:
            break
        need_sel = st.selected_item != 3 and not sel_prev
        sel_prev = need_sel
        btns = ("RIGHT", "B", "SELECT") if need_sel else (("RIGHT", "B") if st.samus_x < 166 else ())
        hold(session, 1, *btns, reason=f"{label}_run")
    else:
        select_weapon(session, 3)
    morph_pose_confirmed(session, label=f"{label}_morph")
    hold(session, 1, "X", reason=f"{label}_power_bomb")


def play_tube_direct(session: ControllerSession) -> SuperMetroidState:
    """Break the tube and climb to Main Street straight from the west entry."""
    label = "maridia_tube_direct"
    require_room(session, ROOM_TUBE, label)
    if session.state.power_bombs < 1:
        raise RuntimeError(f"{label}: need one Power Bomb")

    _run_and_lay_power_bomb(session, label)
    # Use the 100f PB fuse to park dead-still on the right-hand ledge (x=186)
    # regardless of entry speed.
    for _ in range(100):
        sx = session.state.samus_x
        if sx < 185:
            hold(session, 1, "RIGHT", reason=f"{label}_detonate")
        elif sx > 187:
            hold(session, 1, "LEFT", reason=f"{label}_detonate")
        else:
            hold(session, 1, reason=f"{label}_detonate")
    for _ in range(20):
        if session.state.pose not in (0x1D, 0x1E, 0x1F, 0x79, 0x7A, 0x27, 0x28):
            break
        hold(session, 1, "UP", reason=f"{label}_unmorph")
    for k in range(320):
        if read_wram_u8(session.env, ADDR_EVENT_FLAGS + 1) & _TUBE_BROKEN_MASK:
            break
        hold(session, 1, *(("A",) if k % 16 == 0 else ()), reason=f"{label}_glass_break")
    else:
        raise TimeoutError(f"{label}_glass_break timed out: {session.state}")
    for _ in range(60):
        st = session.state
        if st.selected_item != 0:
            hold(session, 1, "Y", reason=f"{label}_beam")
            continue
        if st.vertical_direction == 0 and st.samus_y >= 410 and st.pose not in (0x27, 0x28):
            break
        hold(session, 1, *(("UP",) if st.pose in (0x27, 0x28) else ()), reason=f"{label}_land")
    for _ in range(30):
        sx = session.state.samus_x
        if 184 <= sx <= 187 and session.state.velocity_x == 0:
            break
        if sx > 187:
            hold(session, 1, "LEFT", reason=f"{label}_align_ledge")
        elif sx < 184:
            hold(session, 1, "RIGHT", reason=f"{label}_align_ledge")
        else:
            hold(session, 1, reason=f"{label}_align_stop")
    # Ensure A is released before Jump 1.
    hold(session, 1, reason=f"{label}_pre_j1")

    # Climb from the right ledge -> middle ledge (y=291) -> left ledge (y=187) -> top ledge (y=123).
    hold(session, 13, "A", reason=f"{label}_first_jump")
    hold(session, 29, "LEFT", "A", reason=f"{label}_first_jump")
    for _ in range(70):
        st = session.state
        if st.vertical_direction == 0 and st.samus_y < 360:
            break
        hold(session, 1, *(() if st.samus_x <= 126 else ("LEFT",)), reason=f"{label}_land_middle")

    hold(session, 38, "LEFT", "B", "A", reason=f"{label}_second_jump")
    for _ in range(70):
        st = session.state
        if st.vertical_direction == 0 and st.samus_y < 240:
            break
        hold(session, 1, *(("LEFT", "B") if st.samus_x > 46 else ()), reason=f"{label}_land_left")

    for _ in range(25):
        st = session.state
        if st.samus_x >= 58 and st.facing == 8:
            break
        hold(session, 1, "RIGHT", "B", reason=f"{label}_turn_r")

    for k in range(85):
        st = session.state
        if k > 12 and st.vertical_direction == 0 and st.samus_y <= 155:
            break
        btns: list[str] = []
        if st.samus_x < 124:
            btns.extend(["RIGHT", "B"])
        elif st.samus_x > 134:
            btns.append("LEFT")
        if k < 36 and st.vertical_direction != 2:
            btns.append("A")
        hold(session, 1, *btns, reason=f"{label}_third_jump")

    # Open the ceiling door, let the shot clear the cap, then jump straight through on jump 1.
    hold(session, 1, "UP", reason=f"{label}_aim_at_ceiling")
    hold(session, 1, "UP", "X", reason=f"{label}_shoot_door")
    hold(session, 10, "UP", reason=f"{label}_door_open")
    a_prev = False
    for k in range(140):
        st = session.state
        if st.room_id == ROOM_MAIN_STREET or st.door_transition:
            break
        if not (118 <= st.samus_x <= 138) and st.vertical_direction == 0:
            hold(session, 1, "RIGHT" if st.samus_x < 128 else "LEFT", reason=f"{label}_align_door")
            a_prev = False
            continue
        if st.vertical_direction == 0:
            if a_prev:
                hold(session, 1, "UP", reason=f"{label}_rel_a")
                a_prev = False
            else:
                hold(session, 1, "UP", "A", *(("X",) if k % 15 == 0 else ()), reason=f"{label}_exit_jump")
                a_prev = True
        else:
            hold(session, 1, "UP", "A", *(("X",) if k % 15 == 4 else ()), reason=f"{label}_enter_door")
            a_prev = True
    st = wait_ordinary_room(session, ROOM_MAIN_STREET, settle_frames=260, label=f"{label}_ms")
    for _ in range(40):
        if session.state.vertical_direction == 0:
            break
        hold(session, 1, reason=f"{label}_land_main_street")
    return session.state


def _vertical_short_spark(session: ControllerSession, label: str) -> SuperMetroidState:
    for names in short_charge_plan(stutter=True):
        hold(session, 1, *names, reason=f"{label}_short_charge")
    if not session.state.speed_boosting:
        raise RuntimeError(f"{label}: short charge did not reach full boost")
    state = hold(session, 1, "DOWN", reason=f"{label}_store")
    if not state.shinesparking:
        raise RuntimeError(f"{label}: crouch did not store a shinespark")
    hold(session, 7, reason=f"{label}_settle_crouch")
    hold(session, 1, "A", reason=f"{label}_activate")
    for _ in range(12):
        hold(session, 1, "UP", "A", reason=f"{label}_aim_up")
    if session.state.pose not in SPARK_POSES:
        raise RuntimeError(f"{label}: vertical spark did not start: {session.state}")
    for _ in range(168):
        if session.state.pose not in SPARK_POSES:
            return session.state
        hold(session, 1, "UP", "A", reason=f"{label}_spark")
    raise TimeoutError(f"{label}: spark did not finish: {session.state}")


def play_everest_short_sparks(session: ControllerSession) -> SuperMetroidState:
    """Reach Crab Shaft via two vertical sparks from the lower hills."""
    label = "maridia_everest"
    require_room(session, ROOM_EVEREST, label)
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_beam")

    # The stutter runway begins in the valley near x=952. Let the running
    # momentum settle before the short charge onto the far slope.
    for frame in range(540):
        state = session.state
        if state.samus_x >= 952 and state.samus_y >= 770 and state.vertical_direction == 0:
            break
        names = ("RIGHT", "B", "X") if frame % 9 == 2 else ("RIGHT", "B")
        hold(session, 1, *names, reason=f"{label}_lower_hills")
    else:
        raise TimeoutError(f"{label}: missed the lower runway: {session.state}")
    hold(session, 12, reason=f"{label}_brake")
    _vertical_short_spark(session, f"{label}_first")

    # Fall right onto the plateau, then stutter charge to x≈1410. To the
    # right of that window the spark hits the underside of the door ledge.
    for _ in range(150):
        state = session.state
        if state.samus_x >= 1228 and state.vertical_direction == 0:
            break
        hold(session, 1, "RIGHT", "B", reason=f"{label}_land_plateau")
    else:
        raise TimeoutError(f"{label}: missed the right plateau: {session.state}")
    hold(session, 12, reason=f"{label}_brake_plateau")
    _vertical_short_spark(session, f"{label}_second")
    for frame in range(165):
        state = session.state
        if state.room_id == ROOM_CRAB_SHAFT:
            return wait_ordinary_room(session, ROOM_CRAB_SHAFT, settle_frames=320, label=label)
        names = ("RIGHT", "B", "X") if state.samus_x > 1460 and frame % 7 == 2 else ("RIGHT", "B")
        hold(session, 1, *names, reason=f"{label}_exit")
    raise TimeoutError(f"{label}: missed the Crab Shaft door: {session.state}")


def _play_prkd_everest_west_spark(session: ControllerSession, label: str) -> SuperMetroidState:
    """West-hatch Mt. Everest (x<700): flat runway Speed Boost, climb c54..57, diagonal spark to Crab Shaft."""
    for _ in range(145):
        if session.state.speed_boosting:
            break
        hold(session, 1, "RIGHT", "B", reason=f"{label}_west_run")
    hold(session, 1, "DOWN", reason=f"{label}_west_store")
    for _ in range(14):
        hold(session, 1, "RIGHT", "B", reason=f"{label}_west_stand")
        if session.state.pose in (9, 10):
            break
    # Climb straight up c=54..57 (x=864..927) carrying the stored shinespark.
    hold(session, 2, "LEFT", "B", reason=f"{label}_c54_turn")
    hold(session, 20, "LEFT", "B", "A", reason=f"{label}_c54_j1")
    prev_x = -1
    touch = 0
    d = "LEFT"
    for _ in range(100):
        st = session.state
        if st.samus_y <= 770 and st.samus_x >= 885:
            break
        if st.vertical_direction == 0 and st.velocity_y == 0:
            d = "LEFT" if st.samus_x > 896 else "RIGHT"
            hold(session, 3, d, "B", reason=f"{label}_c54_r")
            hold(session, 18, d, "B", "A", reason=f"{label}_c54_rj")
            touch = 0
            prev_x = -1
            continue
        touch = touch + 1 if st.samus_x == prev_x else 0
        prev_x = st.samus_x
        if st.pose == 83 or (touch >= 2 and d == "RIGHT"):
            if st.pose != 83:
                hold(session, 2, "LEFT", reason=f"{label}_c54_lr")
            hold(session, 2, "LEFT", "A", reason=f"{label}_c54_kr")
            d = "LEFT"
            hold(session, 10, "LEFT", "B", "A", reason=f"{label}_c54_fr")
            touch = 0
            prev_x = -1
        elif st.pose == 84 or (touch >= 2 and d == "LEFT"):
            if st.pose != 84:
                hold(session, 2, "RIGHT", reason=f"{label}_c54_ll")
            hold(session, 2, "RIGHT", "A", reason=f"{label}_c54_kl")
            d = "RIGHT"
            hold(session, 10, "RIGHT", "B", "A", reason=f"{label}_c54_fl")
            touch = 0
            prev_x = -1
        else:
            hold(session, 1, d, "B", "A", reason=f"{label}_c54_s")
    for _ in range(24):
        if session.state.samus_x >= 910:
            break
        hold(session, 1, "RIGHT", "B", reason=f"{label}_west_drift")
    if session.state.vertical_direction != 0:
        hold(session, 1, "R", reason=f"{label}_west_unspin")
    hold(session, 1, "A", reason=f"{label}_west_act")
    for _ in range(15):
        hold(session, 1, "RIGHT", "R", "A", reason=f"{label}_west_windup")
    for _ in range(115):
        if session.state.pose not in SPARK_POSES:
            break
        hold(session, 1, "RIGHT", "R", "A", reason=f"{label}_west_spark")
    for k in range(120):
        st = session.state
        if st.room_id == ROOM_CRAB_SHAFT or st.door_transition:
            break
        btns = ["RIGHT", "B"]
        if k % 6 == 0:
            if st.samus_y < 115:
                btns.extend(["L", "X"])
            else:
                btns.append("X")
        hold(session, 1, *btns, reason=f"{label}_west_exit")
    return wait_ordinary_room(session, ROOM_CRAB_SHAFT, settle_frames=320, label=label)


def play_prkd_everest_from_fish_tank(session: ControllerSession) -> SuperMetroidState:
    """PRKD Row 154 (0xD0B9 -> 0xD1A3): west-hatch runway diagonal spark (or east-hatch fallback) to Crab Shaft."""
    from super_metroid.routes.skills.beam import BeamSpec, play_door_leg

    label = "prkd_everest_fish_tank"
    require_room(session, ROOM_EVEREST, label)
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_beam")
    if session.state.samus_x < 700:
        return _play_prkd_everest_west_spark(session, label)
    # 1. Climb out of the c=70..73 chimney (y=954 -> y<=780).
    # Starting left avoids the east-rim enemy hit when arriving with low HP (<110).
    if session.state.health < 110:
        d = "LEFT"
        hold(session, 20, "LEFT", "B", "A", reason=f"{label}_j0")
    else:
        d = "RIGHT"
        hold(session, 24, "RIGHT", "B", "A", reason=f"{label}_j0")
    prev_x = -1
    touch = 0
    for _ in range(260):
        st = session.state
        if st.samus_y <= 820 and st.samus_x <= 1112:
            break
        if st.samus_y <= 780:
            hold(session, 1, "LEFT", "B", "A", reason=f"{label}_rim")
            continue
        if st.vertical_direction == 0 and st.velocity_y == 0:
            d = "RIGHT" if st.samus_x < 1152 else "LEFT"
            hold(session, 22, d, "B", "A", reason=f"{label}_rj")
            touch = 0
            prev_x = -1
            continue
        touch = touch + 1 if st.samus_x == prev_x else 0
        prev_x = st.samus_x
        if st.pose == 83 or (touch >= 2 and d == "RIGHT"):
            if st.pose != 83:
                hold(session, 2, "LEFT", reason=f"{label}_lr")
            hold(session, 2, "LEFT", "A", reason=f"{label}_kr")
            d = "LEFT"
            hold(session, 12, d, "B", "A", reason=f"{label}_fr")
            touch = 0
            prev_x = -1
        elif st.pose == 84 or (touch >= 2 and d == "LEFT"):
            if st.pose != 84:
                hold(session, 2, "RIGHT", reason=f"{label}_ll")
            hold(session, 2, "RIGHT", "A", reason=f"{label}_kl")
            d = "RIGHT"
            hold(session, 12, d, "B", "A", reason=f"{label}_fl")
            touch = 0
            prev_x = -1
        else:
            hold(session, 1, d, "B", "A", reason=f"{label}_s")
    # 2. Hop west over the chimney onto the valley hill (x<=945, y<=820), then Spark 1 onto right plateau.
    for _ in range(180):
        st = session.state
        if st.samus_x <= 945 and st.vertical_direction == 0 and st.samus_y <= 820:
            break
        if st.samus_x > 1050 and st.vertical_direction == 0:
            hold(session, 18, "LEFT", "B", "A", reason=f"{label}_hop_hill")
        else:
            hold(session, 1, "LEFT", reason=f"{label}_west")
    hold(session, 12, reason=f"{label}_brake_hill")
    for frame in range(180):
        st = session.state
        if st.samus_x >= 952 and st.samus_y >= 770 and st.vertical_direction == 0:
            break
        names = ("RIGHT", "B", "X") if frame % 9 == 2 else ("RIGHT", "B")
        hold(session, 1, *names, reason=f"{label}_runway")
    hold(session, 12, reason=f"{label}_brake1")
    _vertical_short_spark(session, f"{label}_first")
    # Land on the right plateau (x>=1228, y<=460), then beam-climb up c=93..94 wall to Crab Shaft (0 spark HP!).
    for _ in range(150):
        st = session.state
        if st.samus_x >= 1228 and st.vertical_direction == 0:
            break
        hold(session, 1, "RIGHT", "B", reason=f"{label}_land_plateau")
    st = session.state
    spec = BeamSpec(
        room=ROOM_EVEREST,
        guide=(
            (st.samus_x, st.samus_y),
            (1495, 443),
            (1485, 340),
            (1450, 250),
            (1410, 180),
            (1470, 139),
            (1520, 139),
        ),
        chords=(
            "-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B",
            "R+X", "R+B+X", "R+A+X", "R+A+B+X", "X",
        ),
        goal="door",
        goal_x=(1488, 1536),
        goal_y=(90, 175),
        chunk=3,
        width=280,
        per_cell=35,
        tube=160.0,
        max_frames=450,
        max_drop=80,
        miss_cost=30.0,
        footing_quota=0.25,
        energy_weight=6.0,
        smooth=True,
    )
    return play_door_leg(session, (spec,), ROOM_CRAB_SHAFT, label=label, settle_frames=320)


def play_prkd_crab_shaft(session: ControllerSession) -> SuperMetroidState:
    """PRKD Row 155 (0xD1A3 -> 0xD5A7): run-through floor break, nonstop drop, pre-selected 1-Super green door."""
    label = "prkd_crab_shaft"
    require_room(session, ROOM_CRAB_SHAFT, label)
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_beam")
    # 1. Sprint right aiming down-right (L+X) to break r=42 c=7..8 (x=112..143) before arriving.
    for f in range(45):
        st = session.state
        if st.samus_x >= 120:
            break
        btns = ["RIGHT", "B", "L"]
        if 76 <= st.samus_x <= 112 and f % 2 == 0:
            btns.append("X")
        hold(session, 1, *btns, reason=f"{label}_run_break")
    # Fallback hop-shoot only if shot blocks survived the sprint shot.
    if read_room_tile_type(session.env, 42, 7) != 0:
        for f in range(80):
            st = session.state
            if st.samus_y >= 690 or read_room_tile_type(session.env, 42, 7) == 0:
                break
            if st.vertical_direction == 0:
                hold(session, 4, "A", reason=f"{label}_hop_bh")
            else:
                btns = ["DOWN"]
                if f % 4 == 0:
                    btns.append("X")
                if st.samus_x > 132:
                    btns.append("LEFT")
                elif st.samus_x < 120:
                    btns.append("RIGHT")
                hold(session, 1, *btns, reason=f"{label}_shoot_bh")
    # 2. Steer cleanly through r=47 c=8 (x=136) -> r=53 c=7 (x=120) without landing, pre-selecting Super.
    sel_cool = 0
    for _ in range(160):
        st = session.state
        if st.samus_y >= 880:
            break
        if st.samus_y < 690:
            tgt = 128
        elif st.samus_y < 744:
            tgt = 136
        else:
            tgt = 120
        btns = []
        if st.samus_x < tgt - 1:
            btns.append("RIGHT")
            if tgt - st.samus_x > 8:
                btns.append("B")
        elif st.samus_x > tgt + 1:
            btns.append("LEFT")
            if st.samus_x - tgt > 8:
                btns.append("B")
        if st.samus_y >= 700 and st.selected_item != 2 and sel_cool == 0:
            btns.append("SELECT")
            sel_cool = 2
        elif sel_cool > 0:
            sel_cool -= 1
        hold(session, 1, *btns, reason=f"{label}_drop")
    # 3. Sprint right across bottom floor, hop onto y=907 ledge, fire 1 Super early and enter Aqueduct.
    fired = False
    for f in range(170):
        st = session.state
        if st.room_id == ROOM_AQUEDUCT or st.door_transition:
            break
        btns = ["RIGHT", "B"]
        if not fired and st.samus_x >= 355 and st.samus_y <= 916 and st.selected_item == 2 and st.movement_type != 3:
            btns.append("X")
            fired = True
        elif fired and st.selected_item != 0:
            btns.append("Y")
        elif not fired and st.selected_item != 2 and f % 2 == 0:
            btns.append("SELECT")
        if st.vertical_direction == 0 and 355 <= st.samus_x <= 425 and st.samus_y > 910:
            btns.append("A")
        elif st.vertical_direction == 1 and st.samus_y > 904:
            btns.append("A")
        hold(session, 1, *btns, reason=f"{label}_sprint")
    if not fired:
        select_weapon(session, 2)
        hold(session, 1, "RIGHT", "X", reason=f"{label}_open_green")
        hold(session, 1, "Y", reason=f"{label}_beam_back")
        hold_until(
            session, lambda s: s.room_id == ROOM_AQUEDUCT, "RIGHT", "B",
            timeout=160, reason=f"{label}_enter_aqueduct",
        )
    return wait_ordinary_room(session, ROOM_AQUEDUCT, settle_frames=320, label=label)


def play_crab_shaft_direct(session: ControllerSession) -> SuperMetroidState:
    """Shoot the shaft floor with beam and leave east through the green door."""
    label = "maridia_crab_shaft"
    require_room(session, ROOM_CRAB_SHAFT, label)
    hold(session, 1, "Y", reason=f"{label}_beam")
    hold(session, 61, reason=f"{label}_brake")
    hold(session, 15, "RIGHT", reason=f"{label}_approach")
    hold(session, 14, reason=f"{label}_align")
    hold(session, 2, "A", reason=f"{label}_hop")
    hold(session, 9, "RIGHT", "A", reason=f"{label}_hop")
    hold(session, 18, "RIGHT", reason=f"{label}_align_shot")
    hold(session, 1, "RIGHT", "DOWN", "X", reason=f"{label}_shoot_floor")
    hold(session, 7, "DOWN", "X", reason=f"{label}_shoot_floor")
    hold(session, 26, "DOWN", reason=f"{label}_release")
    hold(session, 12, "DOWN", "A", reason=f"{label}_jump_to_shoot")
    hold(session, 7, "DOWN", "X", reason=f"{label}_shoot_floor")
    hold(session, 10, "DOWN", reason=f"{label}_release")
    hold(session, 5, "DOWN", "X", reason=f"{label}_shoot_floor")
    hold(session, 17, "DOWN", reason=f"{label}_fall")
    wait_until(session, lambda s: s.samus_y == 731, timeout=65, reason=f"{label}_first_ledge")

    # Slip through the staggered one-tile gaps, right first, then left.
    hold(session, 14, "RIGHT", reason=f"{label}_first_gap")
    hold(session, 3, "RIGHT", "DOWN", reason=f"{label}_first_gap")
    hold(session, 8, "DOWN", reason=f"{label}_fall")
    hold(session, 23, "LEFT", reason=f"{label}_second_gap")
    hold(session, 5, reason=f"{label}_fall")
    hold(session, 11, "RIGHT", reason=f"{label}_center_gap")
    if session.state.samus_y < 880:
        for _ in range(90):
            if session.state.samus_y >= 880:
                break
            hold(session, 1, "LEFT", reason=f"{label}_second_gap_recover")
    hold_until(session, lambda s: s.samus_x >= 313, "RIGHT", "B", timeout=140, reason=f"{label}_bottom")
    hold(session, 9, "RIGHT", "B", "A", reason=f"{label}_jump_gap")
    hold(session, 7, "RIGHT", "B", reason=f"{label}_jump_gap")
    hold(session, 26, "RIGHT", reason=f"{label}_door_approach")
    hold(session, 10, "RIGHT", "A", reason=f"{label}_door_ledge")
    hold(session, 4, "RIGHT", reason=f"{label}_door_ledge")
    wait_until(
        session, lambda s: s.samus_y == 907 and s.vertical_direction == 0,
        timeout=75, reason=f"{label}_land",
    )
    select_weapon(session, 2)
    hold(session, 1, "RIGHT", "X", reason=f"{label}_open_green")
    hold_until(
        session, lambda s: s.room_id == ROOM_AQUEDUCT, "RIGHT", "B",
        timeout=160, reason=f"{label}_enter_aqueduct",
    )
    return wait_ordinary_room(session, ROOM_AQUEDUCT, settle_frames=320, label=label)


def play_aqueduct_short_spark(session: ControllerSession) -> SuperMetroidState:
    """Power-bomb the floor and spark up the left passage to Botwoon Hallway."""
    label = "maridia_aqueduct"
    require_room(session, ROOM_AQUEDUCT, label)
    if session.state.power_bombs < 1:
        raise RuntimeError(f"{label}: need one Power Bomb")
    hold_until(session, lambda state: state.samus_x >= 101, "RIGHT", "B", timeout=80, reason=f"{label}_approach")
    hold(session, 45, reason=f"{label}_land")
    select_weapon(session, 3)
    hold(session, 2, "DOWN", reason=f"{label}_crouch")
    hold(session, 5, reason=f"{label}_release_down")
    hold(session, 3, "DOWN", reason=f"{label}_morph")
    hold(session, 12, reason=f"{label}_settle_morph")
    hold(session, 1, "X", reason=f"{label}_power_bomb")
    wait_until(
        session,
        lambda state: state.samus_y == 665 and state.vertical_direction == 0,
        timeout=275,
        reason=f"{label}_drop_through_blocks",
    )
    hold_until(session, lambda state: state.samus_x >= 135, "RIGHT", timeout=30, reason=f"{label}_align_floor")
    hold(session, 1, "Y", reason=f"{label}_beam")
    hold(session, 8, "UP", reason=f"{label}_unmorph")
    hold(session, 8, reason=f"{label}_settle")
    hold(session, 8, "UP", reason=f"{label}_stand")
    hold(session, 8, reason=f"{label}_settle")
    _vertical_short_spark(session, label)

    # Drift left over the lip of the y=155 walkway before dropping back
    # through the passage, then jump to the pedestal beneath the hatch.
    hold_until(session, lambda state: state.samus_x <= 184, "LEFT", "B", timeout=100, reason=f"{label}_top_walk")
    hold(session, 26, "LEFT", "A", reason=f"{label}_to_pedestal")
    hold(session, 4, "UP", "A", reason=f"{label}_aim")
    hold(session, 1, "UP", "A", "X", reason=f"{label}_open_hatch")
    hold(session, 20, reason=f"{label}_land_pedestal")
    hold(session, 1, "A", reason=f"{label}_jump_to_hatch")
    hold(session, 4, "UP", "A", reason=f"{label}_aim")
    hold(session, 1, "UP", "A", "X", reason=f"{label}_shoot_hatch")
    hold(session, 45, "UP", "A", reason=f"{label}_enter_hatch")
    return wait_ordinary_room(session, ROOM_BOTWOON_HALLWAY, settle_frames=320, label=label)


def play_prkd_aqueduct_walljump(session: ControllerSession) -> SuperMetroidState:
    """PRKD Row 156 (0xD5A7 -> 0xD617): early PB + mid-air unmorph, tight c17 WJ, run-shoot hatch."""
    label = "prkd_aqueduct_wj"
    require_room(session, ROOM_AQUEDUCT, label)
    if session.state.power_bombs < 1:
        raise RuntimeError(f"{label}: need one Power Bomb")
    # Select PB and morph while running right past x=70 so the blast lands ~10f sooner.
    sel_cool = 0
    dn_prev = False
    for _ in range(55):
        st = session.state
        if is_morph(st.pose) and st.selected_item == 3 and st.samus_x >= 70:
            break
        btns = ["RIGHT", "B"] if st.samus_x < 120 else []
        if st.selected_item != 3 and sel_cool == 0:
            btns.append("SELECT")
            sel_cool = 2
        elif sel_cool > 0:
            sel_cool -= 1
        if st.samus_x >= 70 and not is_morph(st.pose) and st.pose not in (55, 56):
            if not dn_prev:
                btns.append("DOWN")
            dn_prev = not dn_prev
        else:
            dn_prev = False
        hold(session, 1, *btns, reason=f"{label}_approach")
    if session.state.selected_item != 3:
        select_weapon(session, 3)
    if not is_morph(session.state.pose):
        morph_pose_confirmed(session, label=f"{label}_morph")
    hold(session, 1, "RIGHT", "X", reason=f"{label}_power_bomb")
    # Unmorph mid-air at y>=590 so Samus lands standing and sprinting east immediately.
    up_prev = False
    for _ in range(280):
        st = session.state
        if (
            st.samus_y >= 648
            and st.vertical_direction == 0
            and not is_morph(st.pose)
            and st.pose not in (39, 40, 55, 56, 61, 62)
        ):
            break
        btns = ["Y"] if st.selected_item != 0 else []
        if st.samus_y < 635:
            if st.samus_x < 124:
                btns.append("RIGHT")
            elif st.samus_x > 132:
                btns.append("LEFT")
        else:
            btns.extend(["RIGHT", "B"])
        if st.samus_y >= 590 and (is_morph(st.pose) or st.pose in (39, 40, 55, 56, 61, 62)):
            if not up_prev and st.pose not in (55, 56, 61, 62):
                btns.append("UP")
            up_prev = not up_prev
        else:
            up_prev = False
        hold(session, 1, *btns, reason=f"{label}_drop_through_blocks")
    for _ in range(24):
        if session.state.pose in (1, 2, 9, 10) and session.state.vertical_direction == 0:
            break
        hold(session, 1, "UP", reason=f"{label}_unmorph")
        hold(session, 1, reason=f"{label}_unmorph_rel")
    # Arm-pump run east past c=17 (x=288), then tight single-wall climb onto r=11 (y=155).
    for k in range(85):
        if session.state.samus_x >= 304:
            break
        hold(session, 1, *(("RIGHT", "B", "L") if k % 2 == 0 else ("RIGHT", "B")), reason=f"{label}_to_shaft")
    hold(session, 2, "LEFT", "B", reason=f"{label}_turn_l")
    hold(session, 18, "LEFT", "B", "A", reason=f"{label}_init_jump")
    prev_x = -1
    touch = 0
    for _ in range(360):
        st = session.state
        if st.samus_y <= 155 and st.samus_x <= 278:
            break
        if st.vertical_direction == 0 and st.velocity_y == 0:
            if st.samus_x < 300:
                hold(session, 10, "RIGHT", "B", reason=f"{label}_backoff")
            hold(session, 2, "LEFT", "B", reason=f"{label}_tl")
            hold(session, 18, "LEFT", "B", "A", reason=f"{label}_rejump")
            touch = 0
            prev_x = -1
            continue
        touch = touch + 1 if (st.samus_x == prev_x and st.samus_x <= 305) else 0
        prev_x = st.samus_x
        if st.pose == 84 or touch >= 2:
            if st.pose != 84:
                hold(session, 2, "RIGHT", reason=f"{label}_ll")
            hold(session, 1, "RIGHT", "A", reason=f"{label}_kl")
            if session.state.samus_y <= 215:
                hold(session, 8, "LEFT", "B", "A", reason=f"{label}_crest_a")
                hold(session, 6, "LEFT", "B", reason=f"{label}_crest_l")
            else:
                hold(session, 10, "LEFT", "B", "A", reason=f"{label}_ret_l")
            touch = 0
            prev_x = -1
        else:
            hold(session, 1, "LEFT", "B", "A", reason=f"{label}_steer_l")
    else:
        raise TimeoutError(f"{label}: failed to climb c17 wall: {session.state}")
    # Shoot the ceiling hatch on the run with R+X, then hop onto pedestal and enter immediately.
    for k in range(70):
        st = session.state
        if st.samus_x <= 172 and st.vertical_direction == 0:
            break
        btns = ["LEFT", "B"]
        if st.vertical_direction == 0:
            if read_room_tile_type(session.env, 2, 6) == 12 and st.samus_x <= 205:
                btns.append("R")
                if k % 2 == 0:
                    btns.append("X")
            elif k % 2 == 0:
                btns.append("L")
        hold(session, 1, *btns, reason=f"{label}_top_walk")
    hold(session, 1, "LEFT", "B", "A", reason=f"{label}_to_pedestal")
    for k in range(130):
        st = session.state
        if st.room_id == ROOM_BOTWOON_HALLWAY or st.door_transition:
            break
        btns = ["A"]
        if st.samus_x > 136:
            btns.extend(["LEFT", "B"])
        elif st.samus_x < 118:
            btns.append("RIGHT")
        else:
            btns.append("UP")
        if read_room_tile_type(session.env, 2, 6) == 12 and k % 6 == 0:
            btns = ["UP", "A", "X"]
        if st.vertical_direction == 0 and st.velocity_y == 0:
            hold(session, 1, "UP", reason=f"{label}_rel")
            hold(session, 1, *btns, reason=f"{label}_rejump_hatch")
        else:
            hold(session, 1, *btns, reason=f"{label}_enter_hatch")
    return wait_ordinary_room(session, ROOM_BOTWOON_HALLWAY, settle_frames=320, label=label)


def play_botwoon_hallway_direct(session: ControllerSession) -> SuperMetroidState:
    """Shoot the hallway's block gates on the run and fast short-charge across the speed blocks."""
    from retro_harness.actions import snes_action
    from super_metroid.ram import parse_state as _parse_state

    label = "maridia_botwoon_hallway"
    require_room(session, ROOM_BOTWOON_HALLWAY, label)
    hold(session, 2, "UP", reason=f"{label}_aim")
    hold(session, 1, "UP", "X", reason=f"{label}_clear_shaft")
    hold(session, 34, "RIGHT", "A", reason=f"{label}_jump_to_walkway")
    for frame in range(210):
        st = session.state
        if st.samus_y >= 200 and st.samus_x >= 485 and st.vertical_direction == 0:
            break
        btns = ["RIGHT", "B"]
        if 370 <= st.samus_x <= 540 and frame % 5 == 0:
            btns.extend(["L", "X"])
        elif st.samus_x < 370 and frame % 6 == 2:
            btns.append("X")
        elif st.vertical_direction == 0 and frame % 2 == 0:
            btns.append("L")
        hold(session, 1, *btns, reason=f"{label}_first_corridor")
    else:
        raise TimeoutError(f"{label}: missed the speed runway: {session.state}")
    # Ensure all three c36 shot blocks are clear (typically already broken on the run!).
    for f in range(36):
        if (
            read_room_tile_type(session.env, 11, 36) == 0
            and read_room_tile_type(session.env, 12, 36) == 0
            and read_room_tile_type(session.env, 13, 36) == 0
        ):
            break
        r13 = read_room_tile_type(session.env, 13, 36) != 0
        btns = ("DOWN", "X") if (r13 and f % 4 == 0) else (("DOWN",) if r13 else (("X",) if f % 4 == 0 else ()))
        hold(session, 1, *btns, reason=f"{label}_clear_c36")
    if session.state.pose in (39, 40):
        hold(session, 2, "UP", reason=f"{label}_uncrouch")
    # Search live snapshot for minimal wait + stutter=False short charge (saves ~25-35f vs brake+stutter!).
    env = session.env
    snap = env.em.get_state()
    best_plan: tuple[int, bool] | None = None
    act_idle = snes_action()
    for stutter in (False, True):
        plan_acts = [snes_action(*names) for names in short_charge_plan(stutter=stutter)]
        waits = (0, 2, 4, 6, 8, 10) if not stutter else (10, 6, 12)
        for wait_f in waits:
            env.em.set_state(snap)
            for _ in range(wait_f):
                env.step(act_idle)
            for act in plan_acts:
                env.step(act)
            if _parse_state(env.get_ram()).speed_boosting:
                best_plan = (wait_f, stutter)
                break
        if best_plan is not None:
            break
    env.em.set_state(snap)
    env.data.update_ram()
    wait_f, use_stutter = best_plan if best_plan is not None else (10, True)
    if wait_f:
        hold(session, wait_f, reason=f"{label}_brake")
    for names in short_charge_plan(stutter=use_stutter):
        hold(session, 1, *names, reason=f"{label}_short_charge")
    if not session.state.speed_boosting:
        raise RuntimeError(f"{label}: short charge did not reach full boost")
    hold_until(
        session, lambda s: s.samus_x >= 802, "RIGHT", "B",
        timeout=80, reason=f"{label}_break_speed_blocks",
    )
    for frame in range(180):
        st = session.state
        if st.room_id == ROOM_BOTWOON or st.door_transition:
            return wait_ordinary_room(session, ROOM_BOTWOON, settle_frames=320, label=label)
        btns = ["RIGHT", "B"]
        if st.vertical_direction == 0 and st.samus_y > 142 and st.samus_x >= 804:
            btns.append("A")
        elif st.vertical_direction == 1 and st.samus_y > 120:
            btns.append("A")
        if st.samus_x >= 850 and frame % 5 == 0 and st.movement_type != 3:
            btns.append("X")
        hold(session, 1, *btns, reason=f"{label}_exit")
    raise TimeoutError(f"{label}: missed the Botwoon door: {session.state}")


def play_botwoon_clean_room(session: ControllerSession) -> SuperMetroidState:
    """Thin room-hop adapter: reactive Clean Botwoon fight and exit to ``0xD7E4``."""
    from super_metroid.combat.botwoon import play_botwoon_clean_fight_and_exit

    require_room(session, ROOM_BOTWOON, "botwoon_clean_room")
    return play_botwoon_clean_fight_and_exit(session)


# PRKD breaks the tube on its way east to the Warehouse (leg 75) and comes back for
# Maridia later. The tube's PLM ($D70C, column 2 row 21, by the west door) arms when
# a Power Bomb blast hits it, then breaks the glass on the next new press of B, Y, A,
# X, Left or Right (pre-instruction $84:D4BF); KPDR's wait above presses A for it.
# So lay at the west door, roll east tapping Y (item cancel too) and leave once broken.
_TUBE_FLAGS = ADDR_EVENT_FLAGS + 1
_TUBE_WAIT_X = 200


def play_prkd_tube_break_east(session: ControllerSession) -> SuperMetroidState:
    """Maridia Tube west to east (0xCEFB -> 0xCF80), breaking the glass with a Power Bomb."""
    label = "prkd_tube_break_east"
    require_room(session, ROOM_TUBE, label)
    if session.state.power_bombs < 1:
        raise RuntimeError(f"{label}: need one Power Bomb")
    select_weapon(session, 3)
    morph_pose_confirmed(session, label=f"{label}_morph")
    hold(session, 1, "X", reason=f"{label}_power_bomb")
    for k in range(300):
        if read_wram_u8(session.env, _TUBE_FLAGS) & _TUBE_BROKEN_MASK:
            break
        hold(session, 1, *(("Y",) if k % 2 == 0 else ()),
             *(("RIGHT",) if session.state.samus_x < _TUBE_WAIT_X else ()), reason=f"{label}_glass")
    else:
        raise TimeoutError(f"{label}: glass did not break: {session.state}")
    for _ in range(200):
        if session.state.room_id != ROOM_TUBE or session.state.door_transition:
            break
        hold(session, 1, "RIGHT", reason=f"{label}_exit")
    else:
        raise TimeoutError(f"{label}: east door missed: {session.state}")
    return wait_ordinary_room(session, ROOM_BOYON_GATE, settle_frames=280, label=label)


def play_prkd_broken_tube_to_main_street(session: ControllerSession) -> SuperMetroidState:
    """PRKD Row 151 (0xCEFB -> 0xCFC9): fast beam climb up the already-broken tube to Main Street."""
    from super_metroid.routes.skills.beam import BeamSpec, play_beam

    label = "prkd_broken_tube"
    require_room(session, ROOM_TUBE, label)
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_beam")
    if not (read_wram_u8(session.env, _TUBE_FLAGS) & _TUBE_BROKEN_MASK):
        raise RuntimeError(f"{label}: tube glass is not broken")
    st0 = session.state
    spec = BeamSpec(
        room=ROOM_TUBE,
        guide=((st0.samus_x, st0.samus_y), (160, 350), (110, 270), (150, 190), (128, 123)),
        chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B"),
        goal_x=(114, 142),
        goal_y=(95, 130),
        goal_grounded=False,
        chunk=3,
        width=220,
        per_cell=35,
        tube=140.0,
        max_frames=170,
        max_drop=120,
        miss_cost=20.0,
        footing_quota=0.25,
        smooth=True,
    )
    play_beam(session, spec, label=f"{label}_climb")
    if session.state.movement_type == 3:
        hold(session, 1, "R", "A", reason=f"{label}_unspin")
    else:
        hold(session, 1, "UP", "A", reason=f"{label}_aim_up")
    hold(session, 1, "UP", "A", "X", reason=f"{label}_shoot_door")
    a_prev = True
    for k in range(120):
        st = session.state
        if st.room_id == ROOM_MAIN_STREET or st.door_transition:
            break
        if st.vertical_direction == 0:
            if a_prev:
                hold(session, 1, "UP", reason=f"{label}_rel_a")
                a_prev = False
            else:
                btns = ["UP", "A"]
                if read_room_tile_type(session.env, 2, 6) != 0 and k % 8 == 0:
                    btns.append("X")
                hold(session, 1, *btns, reason=f"{label}_exit_jump")
                a_prev = True
        else:
            btns = ["A"]
            if st.samus_x < 118:
                btns.append("RIGHT")
            elif st.samus_x > 138:
                btns.append("LEFT")
            else:
                btns.append("UP")
            if read_room_tile_type(session.env, 2, 6) != 0 and k % 8 == 0:
                btns = ["UP", "A", "X"]
            hold(session, 1, *btns, reason=f"{label}_enter_door")
            a_prev = True
    wait_ordinary_room(session, ROOM_MAIN_STREET, settle_frames=260, label=f"{label}_ms")
    for _ in range(40):
        if session.state.vertical_direction == 0:
            break
        hold(session, 1, reason=f"{label}_land_main_street")
    return session.state
