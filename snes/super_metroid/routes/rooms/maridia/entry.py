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
    """West-hatch Mt. Everest (x<700): flat runway Speed Boost, 1-jump diagonal spark straight to Crab Shaft."""
    if session.state.pose in (25, 26, 131, 132):
        # Unspin cleanly when arriving from a direct Fish Tank wall-kick so Samus lands on the runway.
        hold(session, 1, "R", "RIGHT", "B", reason=f"{label}_west_unspin")
    for _ in range(145):
        st = session.state
        if st.speed_boosting and st.vertical_direction == 0 and st.samus_x >= 860:
            break
        hold(session, 1, "RIGHT", "B", reason=f"{label}_west_run")
    for _ in range(4):
        if session.state.shinesparking:
            break
        hold(session, 1, "DOWN", reason=f"{label}_west_store")
    for _ in range(25):
        st = session.state
        if st.pose in (9, 10) and 906 <= st.samus_x <= 918:
            break
        hold(session, 1, "LEFT" if st.samus_x > 918 else "RIGHT", "B", reason=f"{label}_west_stand")
    if not session.state.facing_right:
        hold(session, 1, "RIGHT", "B", reason=f"{label}_west_face_r")
    # Single vertical jump to y<=896 clears the c58 rim directly across entry x/offsets!
    for _ in range(16):
        if session.state.samus_y <= 896:
            break
        hold(session, 1, "A", reason=f"{label}_west_hop")
    if session.state.movement_type == 3:
        hold(session, 1, "R", reason=f"{label}_west_unspin")
    else:
        hold(session, 1, reason=f"{label}_west_rel_a")
    hold(session, 1, "A", reason=f"{label}_west_act")
    for _ in range(15):
        hold(session, 1, "RIGHT", "R", "A", reason=f"{label}_west_windup")
    for _ in range(128):
        if session.state.pose not in SPARK_POSES:
            break
        hold(session, 1, "RIGHT", "R", "A", reason=f"{label}_west_spark")
    for k in range(120):
        st = session.state
        if st.room_id == ROOM_CRAB_SHAFT or st.door_transition:
            break
        cap = read_room_tile_type(session.env, 6, 94) == 12
        btns = ["RIGHT", "B"]
        if cap and st.movement_type != 3 and k % 4 == 0:
            if st.samus_y < 115:
                btns.extend(["L", "X"])
            else:
                btns.append("X")
        elif st.vertical_direction == 0 and k % 2 == 0:
            btns.append("L")
        hold(session, 1, *btns, reason=f"{label}_west_exit")
    return wait_ordinary_room(session, ROOM_CRAB_SHAFT, settle_frames=320, label=label)


def play_prkd_everest_from_fish_tank(session: ControllerSession) -> SuperMetroidState:
    """PRKD Row 154 (0xD0B9 -> 0xD1A3): west-hatch runway diagonal spark (or east-hatch fallback) to Crab Shaft."""
    from super_metroid.routes.skills.beam import BeamSpec, play_door_leg

    label = "prkd_everest_fish_tank"
    require_room(session, ROOM_EVEREST, label)
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_beam")
    if session.state.samus_x < 700 and session.state.health >= 137:
        return _play_prkd_everest_west_spark(session, label)
    if session.state.samus_x < 700:
        # Low-HP west entry (E < 86 cannot finish the 57-HP full diagonal spark):
        # zero-spark beam climb over the central hill onto r29 plateau (1228, 420), then c93..94 wall to Crab Shaft!
        from super_metroid.routes.skills.beam import play_beam

        st = session.state
        play_beam(
            session,
            BeamSpec(
                room=ROOM_EVEREST,
                guide=(
                    (st.samus_x, st.samus_y),
                    (740, 940),
                    (920, 880),
                    (1024, 736),
                    (1180, 620),
                    (1218, 540),
                ),
                chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B", "R+X", "R+B+X"),
                goal="region",
                goal_x=(1160, 1240),
                goal_y=(500, 600),
                goal_grounded=False,
                chunk=3,
                width=240,
                per_cell=30,
                tube=160.0,
                max_frames=360,
                max_drop=96,
                miss_cost=25.0,
                footing_quota=0.25,
                energy_weight=8.0,
                max_damage=20,
                smooth=True,
            ),
            label=f"{label}_lowhp_wall",
        )
        st = session.state
        play_beam(
            session,
            BeamSpec(
                room=ROOM_EVEREST,
                guide=(
                    (st.samus_x, st.samus_y),
                    (1224, 530),
                    (1140, 410),
                ),
                chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B"),
                goal="region",
                goal_x=(1060, 1180),
                goal_y=(330, 425),
                goal_grounded=False,
                chunk=2,
                width=260,
                per_cell=35,
                tube=180.0,
                max_frames=220,
                max_drop=180,
                miss_cost=15.0,
                footing_quota=0.2,
                energy_weight=8.0,
                max_damage=20,
                smooth=False,
            ),
            label=f"{label}_lowhp_lip",
        )
        st = session.state
        spec_low = BeamSpec(
            room=ROOM_EVEREST,
            guide=(
                (st.samus_x, st.samus_y),
                (1240, 415),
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
        return play_door_leg(session, (spec_low,), ROOM_CRAB_SHAFT, label=f"{label}_lowhp_door", settle_frames=320)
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
    """PRKD Row 155 (0xD1A3 -> 0xD5A7): run-through floor break, nonstop drop, arm-pump + early 1-Super green door."""
    label = "prkd_crab_shaft"
    require_room(session, ROOM_CRAB_SHAFT, label)
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_beam")
    # 1. Sprint right aiming down-right (L+X) to break r=42 c=7..8 (x=112..143) before arriving.
    last_shot = -9
    for f in range(45):
        st = session.state
        if st.samus_x >= 120:
            break
        btns = ["RIGHT", "B", "L"]
        if 70 <= st.samus_x <= 116 and read_room_tile_type(session.env, 42, 7) != 0 and f - last_shot >= 3:
            btns.append("X")
            last_shot = f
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
    sel_prev = False
    for _ in range(160):
        st = session.state
        if st.samus_y >= 825:
            break
        tgt = 128 if st.samus_y < 690 else (136 if st.samus_y < 744 else 120)
        btns = []
        if st.samus_x < tgt - 1:
            btns.extend(["RIGHT", "B"] if tgt - st.samus_x > 8 else ["RIGHT"])
        elif st.samus_x > tgt + 1:
            btns.extend(["LEFT", "B"] if st.samus_x - tgt > 8 else ["LEFT"])
        if st.samus_y >= 700 and st.selected_item != 2 and not sel_prev:
            btns.append("SELECT")
            sel_prev = True
        else:
            sel_prev = False
        hold(session, 1, *btns, reason=f"{label}_drop")
    # 3. Arm-pump sprint right across bottom floor, fire 1 Super early, hop onto y=907 ledge, enter Aqueduct.
    s0 = session.state.super_missiles
    for f in range(170):
        st = session.state
        if st.room_id == ROOM_AQUEDUCT or st.door_transition:
            break
        fired = st.super_missiles < s0
        btns = ["RIGHT", "B"]
        if not fired and st.samus_x >= 315 and st.samus_y <= 916 and st.selected_item == 2:
            btns.append("X")
        elif fired and st.selected_item != 0:
            btns.append("Y")
        elif not fired and st.selected_item != 2 and f % 2 == 0:
            btns.append("SELECT")
        elif st.vertical_direction == 0 and f % 2 == 0:
            btns.append("L")
        if st.vertical_direction == 0 and 345 <= st.samus_x <= 425 and st.samus_y > 910:
            btns.append("A")
        elif st.vertical_direction == 1 and st.samus_y > 904:
            btns.append("A")
        hold(session, 1, *btns, reason=f"{label}_sprint")
    if session.state.super_missiles >= s0:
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
    """PRKD Row 156 (0xD5A7 -> 0xD617): immediate PB, r26 high-jump smash through r30+r33, no-brake c17 WJ."""
    from super_metroid.routes.skills.race import RolloutSession

    label = "prkd_aqueduct_wj"
    require_room(session, ROOM_AQUEDUCT, label)
    if session.state.power_bombs < 1:
        raise RuntimeError(f"{label}: need one Power Bomb")
    # 1. Select PB and morph immediately from entry so the blast breaks r30 (~+113f) and r33 (~+130f) ASAP.
    sel_cool = 0
    dn_prev = False
    for _ in range(55):
        st = session.state
        if is_morph(st.pose) and st.selected_item == 3:
            break
        btns = ["RIGHT", "B"] if st.samus_x < 110 else []
        if st.selected_item != 3 and sel_cool == 0:
            btns.append("SELECT")
            sel_cool = 2
        elif sel_cool > 0:
            sel_cool -= 1
        if not is_morph(st.pose) and st.pose not in (55, 56):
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
    f_pb = session.frame
    # Immediately cancel to beam and unmorph on r26 so Samus can high-jump smash through r30+r33 at vy=5.
    for k in range(30):
        st = session.state
        if not is_morph(st.pose) and st.pose not in (39, 40, 55, 56, 61, 62) and st.selected_item == 0:
            break
        hold(session, 1, *(("Y",) if st.selected_item != 0 else ()), *(("UP",) if k % 2 == 0 else ()), reason=f"{label}_unmorph_r26")

    def _run_smash(sess: ControllerSession, f_base: int, jf_rel: int, jh: int, lim: int = 215) -> bool:
        f0 = sess.frame
        for _ in range(lim):
            st = sess.state
            if st.samus_y >= 648 and st.vertical_direction == 0:
                return True
            age = (f_base + (sess.frame - f0)) - f_pb
            if age < jf_rel:
                if st.samus_x < 98:
                    hold(sess, 1, "RIGHT", "B", reason=f"{label}_pos_r")
                elif st.samus_x > 103:
                    hold(sess, 1, "LEFT", reason=f"{label}_pos_l")
                else:
                    hold(sess, 1, reason=f"{label}_pos_w")
            elif age < jf_rel + jh:
                hold(sess, 1, "A", *(("RIGHT",) if st.samus_x < 125 and st.samus_y < 380 else ()), reason=f"{label}_smash_jump")
            elif st.samus_y < 590:
                if st.samus_x < 123:
                    hold(sess, 1, "RIGHT", "B", reason=f"{label}_drop_r")
                elif st.samus_x > 132:
                    hold(sess, 1, "LEFT", "B", reason=f"{label}_drop_l")
                else:
                    hold(sess, 1, reason=f"{label}_drop_w")
            else:
                hold(sess, 1, "RIGHT", "B", reason=f"{label}_drop_land")
        return False

    env = session.env
    snap_w = env.em.get_state()
    f_w = session.frame
    best_sm: tuple[int, int, int] | None = None
    try:
        for jf_rel in range(32, 108, 4):
            for jh in (10, 12, 14, 16, 18):
                env.em.set_state(snap_w)
                env.data.update_ram()
                p = RolloutSession(env)
                lim = best_sm[0] if best_sm is not None else 210
                if _run_smash(p, f_w, jf_rel, jh, lim=lim):
                    cand = (p.frame, jf_rel, jh)
                    if best_sm is None or cand < best_sm:
                        best_sm = cand
    finally:
        env.em.set_state(snap_w)
        env.data.update_ram()
    if best_sm is not None:
        _run_smash(session, f_w, best_sm[1], best_sm[2], lim=best_sm[0] + 5)
    else:
        for _ in range(260):
            st = session.state
            if st.samus_y >= 648 and st.vertical_direction == 0:
                break
            hold(session, 1, *(("RIGHT", "B") if st.samus_x < 125 else ("LEFT",) if st.samus_x > 132 else ()), reason=f"{label}_drop_fb")
    for _ in range(20):
        if session.state.pose in (1, 2, 9, 10, 164) and session.state.vertical_direction == 0:
            break
        hold(session, 1, "UP", reason=f"{label}_stand")
        hold(session, 1, reason=f"{label}_stand_rel")

    # 2. Probed no-brake jump into c17 single-wall climb + 1-jump ceiling hatch into Botwoon Hallway.
    def _run_climb_and_top(sess: ControllerSession, stop_x: int, turn_f: int, ret_l: int, j_top_x: int, lim: int = 275) -> bool:
        f0 = sess.frame
        for k in range(60):
            if sess.state.samus_x >= stop_x:
                break
            hold(sess, 1, *(("RIGHT", "B", "L") if k % 2 == 0 else ("RIGHT", "B")), reason=f"{label}_to_shaft")
        if turn_f == 0:
            hold(sess, 6, "RIGHT", "B", "A", reason=f"{label}_nb_jump")
            hold(sess, 8, "LEFT", "B", "A", reason=f"{label}_nb_turn")
        else:
            hold(sess, turn_f, "LEFT", "B", reason=f"{label}_turn_l")
            hold(sess, 12, "LEFT", "B", "A", reason=f"{label}_init_jump")
        prev_x, touch = -1, 0
        for _ in range(210):
            st = sess.state
            if st.samus_y <= 155 and st.samus_x <= 278:
                break
            if sess.frame - f0 >= lim:
                return False
            if st.vertical_direction == 0 and st.velocity_y == 0:
                if st.samus_x < 292:
                    hold(sess, 8, "RIGHT", "B", reason=f"{label}_backoff")
                hold(sess, 2, "LEFT", "B", reason=f"{label}_tl")
                hold(sess, 12, "LEFT", "B", "A", reason=f"{label}_rejump")
                touch, prev_x = 0, -1
                continue
            touch = touch + 1 if (st.samus_x == prev_x and st.samus_x <= 305) else 0
            prev_x = st.samus_x
            if st.pose == 84 or touch >= 2:
                if st.pose != 84:
                    hold(sess, 2, "RIGHT", reason=f"{label}_ll")
                hold(sess, 1, "RIGHT", "A", reason=f"{label}_kl")
                if sess.state.samus_y <= 210:
                    hold(sess, 4, "LEFT", "B", "A", reason=f"{label}_crest_a")
                    hold(sess, 5, "LEFT", "B", reason=f"{label}_crest_l")
                else:
                    hold(sess, ret_l, "LEFT", "B", "A", reason=f"{label}_ret_l")
                touch, prev_x = 0, -1
            else:
                hold(sess, 1, "LEFT", "B", "A", reason=f"{label}_steer_l")
        else:
            return False
        phase, shot_sent = 0, False
        for k in range(max(10, lim - (sess.frame - f0))):
            st = sess.state
            if st.room_id == ROOM_BOTWOON_HALLWAY or st.door_transition:
                return True
            cap = read_room_tile_type(sess.env, 2, 6) == 12
            if phase == 0:
                if st.vertical_direction == 0 and st.samus_x <= j_top_x:
                    hold(sess, 1, "LEFT", "B", "A", reason=f"{label}_direct_jump")
                    phase = 1
                else:
                    btns = ["LEFT", "B"]
                    if cap and st.samus_x <= 284:
                        btns.append("R")
                        if not shot_sent and st.samus_x <= 274:
                            btns.append("X")
                            shot_sent = True
                    elif st.vertical_direction == 0 and k % 2 == 0:
                        btns.append("L")
                    hold(sess, 1, *btns, reason=f"{label}_top_walk")
            elif phase == 1:
                if st.vertical_direction == 0 and st.velocity_y == 0:
                    if st.samus_y <= 115:
                        hold(sess, 1, "UP", reason=f"{label}_rel")
                        hold(sess, 1, "UP", "A", reason=f"{label}_jump_hatch")
                        phase = 2
                    else:
                        hold(sess, 1, "LEFT", "B", "A", reason=f"{label}_rehop_ped")
                else:
                    btns = ["A"]
                    if st.samus_x > 136:
                        btns.extend(["LEFT", "B"])
                    elif st.samus_x < 120:
                        btns.append("RIGHT")
                    if cap and st.samus_y <= 130 and k % 5 == 0:
                        btns = ["UP", "A", "X"]
                    hold(sess, 1, *btns, reason=f"{label}_direct_fly")
            else:
                if st.vertical_direction == 0 and st.velocity_y == 0:
                    hold(sess, 1, "UP", reason=f"{label}_rel2")
                    hold(sess, 1, "UP", "A", reason=f"{label}_rejump_hatch")
                else:
                    btns = ["UP", "A"]
                    if st.samus_x > 136:
                        btns.append("LEFT")
                    elif st.samus_x < 120:
                        btns.append("RIGHT")
                    if cap and k % 4 == 0:
                        btns.append("X")
                    hold(sess, 1, *btns, reason=f"{label}_enter_hatch")
        return False

    snap_c = env.em.get_state()
    best_c: tuple[int, int, int, int, int] | None = None
    try:
        for stop_x, turn_f, ret_l, j_top_x in (
            (264, 0, 6, 198), (268, 0, 6, 198), (260, 0, 7, 198),
            (268, 0, 7, 198), (264, 0, 7, 198), (272, 0, 8, 198),
            (268, 0, 7, 202), (268, 0, 8, 194), (274, 2, 9, 194), (284, 2, 10, 194),
        ):
            cap_f = best_c[0] if best_c is not None else 270
            env.em.set_state(snap_c)
            env.data.update_ram()
            p = RolloutSession(env)
            if _run_climb_and_top(p, stop_x, turn_f, ret_l, j_top_x, lim=cap_f):
                cand = (p.frame, stop_x, turn_f, ret_l, j_top_x)
                if best_c is None or cand < best_c:
                    best_c = cand
    finally:
        env.em.set_state(snap_c)
        env.data.update_ram()
    if best_c is not None:
        _, sx_w, tf_w, rl_w, jt_w = best_c
        if _run_climb_and_top(session, sx_w, tf_w, rl_w, jt_w, lim=best_c[0] + 10):
            return wait_ordinary_room(session, ROOM_BOTWOON_HALLWAY, settle_frames=320, label=label)
    if _run_climb_and_top(session, 284, 2, 10, 194, lim=420):
        return wait_ordinary_room(session, ROOM_BOTWOON_HALLWAY, settle_frames=320, label=f"{label}_fb")
    raise TimeoutError(f"{label}: failed to reach Botwoon Hallway: {session.state}")


def play_botwoon_hallway_direct(session: ControllerSession) -> SuperMetroidState:
    """Shoot the hallway's block gates on the run, fast-tail short-charge, and blue-speed exit into Botwoon."""
    from super_metroid.routes.skills.race import RolloutSession

    label = "maridia_botwoon_hallway"
    require_room(session, ROOM_BOTWOON_HALLWAY, label)
    env = session.env
    # If entering mid-air/spinning from a fast 1-jump Aqueduct ceiling exit, unspin on f0 so Samus lands ASAP.
    shot_mid = False
    up_aim = 0
    for _ in range(20):
        st = session.state
        if st.vertical_direction == 0 and st.velocity_y == 0 and st.pose not in (25, 26):
            break
        if st.pose in (25, 26):
            hold(session, 1, "UP", "X", reason=f"{label}_entry_unspin")
            up_aim = 0
        elif up_aim >= 2 and not shot_mid and any(read_room_tile_type(env, 6, c) != 0 for c in (6, 7, 8, 9)):
            hold(session, 1, "UP", "X", reason=f"{label}_entry_shoot")
            shot_mid = True
        else:
            hold(session, 1, *(("RIGHT", "B") if st.samus_x < 132 else ("UP",)), reason=f"{label}_entry_land")
            up_aim += 1
    if not shot_mid and any(read_room_tile_type(env, 6, c) != 0 for c in (6, 7, 8, 9)):
        if up_aim < 2:
            hold(session, 2 - up_aim, "UP", reason=f"{label}_aim")
        hold(session, 1, "UP", "X", reason=f"{label}_clear_shaft")
    if session.state.samus_x < 120:
        for _ in range(15):
            if session.state.samus_x >= 120:
                break
            hold(session, 1, "RIGHT", "B", reason=f"{label}_takeoff_x")
    # Probe live snapshot for tightest A-cut jump onto r05 walkway across any entry offset (~44f vs 52f).
    def _run_to_r05(sess: ControllerSession, a_cut_y: int) -> bool:
        for _ in range(44):
            st = sess.state
            if st.samus_y <= 78 and st.samus_x >= 159 and st.vertical_direction == 0:
                return True
            btns = ["RIGHT"]
            if st.samus_y <= 92:
                btns.append("B")
            if st.samus_y > a_cut_y:
                btns.append("A")
            hold(sess, 1, *btns, reason=f"{label}_jump_to_walkway")
        return False

    snap_j = env.em.get_state()
    best_ay: tuple[int, int] | None = None
    try:
        for a_cut_y in (78, 76, 74, 70):
            env.em.set_state(snap_j)
            env.data.update_ram()
            p = RolloutSession(env)
            if _run_to_r05(p, a_cut_y):
                hold(p, 2, "RIGHT", "B", reason="chk")
                if p.state.samus_y <= 78:
                    cand = (p.frame, a_cut_y)
                    if best_ay is None or cand < best_ay:
                        best_ay = cand
    finally:
        env.em.set_state(snap_j)
        env.data.update_ram()
    if best_ay is not None:
        _run_to_r05(session, best_ay[1])
    else:
        if session.state.samus_x > 130:
            for _ in range(30):
                if session.state.samus_x <= 122 and session.state.vertical_direction == 0:
                    break
                hold(session, 1, "LEFT", "B", reason=f"{label}_align_shaft")
        _run_to_r05(session, 70)
    for frame in range(195):
        st = session.state
        if st.samus_y >= 200 and st.samus_x >= 450 and st.vertical_direction == 0:
            break
        if st.samus_y < 100:
            if st.samus_x >= 266:
                btns: list[str] = []
            else:
                btns = ["RIGHT", "B"]
                c15_up = any(read_room_tile_type(env, r, 15) != 0 for r in (3, 4, 5))
                if c15_up and frame % 3 == 0:
                    btns.extend(["L", "X"] if (read_room_tile_type(env, 5, 15) != 0 and st.samus_x >= 210) else ["X"])
                elif st.vertical_direction == 0 and frame % 2 == 0:
                    btns.append("L")
        elif 120 <= st.samus_y <= 155:
            btns = ["RIGHT", "B"]
            c20_up = any(read_room_tile_type(env, r, 20) != 0 for r in (7, 8, 9))
            c25_up = any(read_room_tile_type(env, r, 25) != 0 for r in (7, 8, 9))
            if (c20_up or c25_up) and frame % 3 == 0:
                need_low = (c20_up and read_room_tile_type(env, 9, 20) != 0 and st.samus_x >= 295) or (
                    c25_up and read_room_tile_type(env, 9, 25) != 0 and st.samus_x >= 375
                )
                btns.extend(["L", "X"] if need_low else ["X"])
            elif st.vertical_direction == 0 and frame % 2 == 0:
                btns.append("L")
        else:
            btns = ["RIGHT", "B"] if (st.samus_y < 135 or st.samus_x < 475) else []
        hold(session, 1, *btns, reason=f"{label}_first_corridor")
    else:
        raise TimeoutError(f"{label}: missed the speed runway: {session.state}")
    if session.state.pose in (39, 40):
        hold(session, 2, "UP", reason=f"{label}_uncrouch")

    def _run_charge(sess: ControllerSession, wait_f: int, stutter: bool, b_start: int) -> bool:
        if wait_f:
            hold(sess, wait_f, reason=f"{label}_brake")
        for i, names in enumerate(short_charge_plan(stutter=stutter)):
            st = sess.state
            if st.speed_boosting:
                return True
            btns = list(names)
            if i >= b_start and "B" not in btns:
                btns.append("B")
            r11 = read_room_tile_type(env, 11, 36)
            r12 = read_room_tile_type(env, 12, 36)
            r13 = read_room_tile_type(env, 13, 36)
            if r11 or r12 or r13:
                if r13 and st.samus_x >= 520 and i % 3 == 0:
                    btns.extend(["L", "X"])
                elif (r11 or r12) and i % 4 == 0:
                    btns.append("X")
            elif i >= b_start and i % 2 == 0:
                btns.append("L")
            hold(sess, 1, *btns, reason=f"{label}_short_charge")
        return sess.state.speed_boosting

    # Probe live snapshot for earliest-B fast-tail short charge (breaks c36 on the run, starts blue speed at vx>=1).
    snap = env.em.get_state()
    best_charge: tuple[int, int, int, bool, int] | None = None
    try:
        for stutter in (False, True):
            waits = (0, 2, 4, 6) if not stutter else (0, 6, 10)
            b_starts = (54, 57, 60, 63, 68, 76, 86) if not stutter else (86,)
            for wait_f in waits:
                for b_start in b_starts:
                    env.em.set_state(snap)
                    env.data.update_ram()
                    p = RolloutSession(env)
                    if _run_charge(p, wait_f, stutter, b_start):
                        # Prefer earliest boost frame, then furthest x / highest vx (earliest b_start).
                        cand = (p.frame, -p.state.samus_x, -p.state.velocity_x, stutter, wait_f, b_start)
                        if best_charge is None or cand[:3] < best_charge[:3]:
                            best_charge = (cand[0], cand[1], cand[2], stutter, wait_f, b_start)
                        break
            if best_charge is not None:
                break
    finally:
        env.em.set_state(snap)
        env.data.update_ram()
    if best_charge is not None:
        _, _, _, use_stutter, wait_f, b_start = best_charge
        _run_charge(session, wait_f, use_stutter, b_start)
    else:
        for f in range(30):
            if (
                read_room_tile_type(env, 11, 36) == 0
                and read_room_tile_type(env, 12, 36) == 0
                and read_room_tile_type(env, 13, 36) == 0
            ):
                break
            r13 = read_room_tile_type(env, 13, 36) != 0
            btns = ("DOWN", "X") if (r13 and f % 4 == 0) else (("DOWN",) if r13 else (("X",) if f % 4 == 0 else ()))
            hold(session, 1, *btns, reason=f"{label}_clear_c36")
        if session.state.pose in (39, 40):
            hold(session, 2, "UP", reason=f"{label}_uncrouch_fb")
        _run_charge(session, 8, True, 86)
    if not session.state.speed_boosting:
        raise RuntimeError(f"{label}: short charge did not reach full boost")

    # Probe live snapshot for earliest grounded blue-speed exit (pre-opening r06 c62 with diagonal R+X).
    def _run_exit(sess: ControllerSession, shoot_x: int, jx: int, jah: int, lim: int = 110) -> bool:
        jumped = 0
        shot_rx = False
        for k in range(lim):
            st = sess.state
            if st.room_id == ROOM_BOTWOON or st.door_transition:
                return True
            cap = read_room_tile_type(env, 6, 62) == 12
            if not jumped:
                if st.samus_x >= jx and st.vertical_direction == 0:
                    hold(sess, 1, "RIGHT", "B", "A", reason=f"{label}_exit_jump")
                    jumped = 1
                else:
                    btns = ["RIGHT", "B"]
                    if cap and st.samus_x >= shoot_x and not shot_rx:
                        btns.extend(["R", "X"])
                        shot_rx = True
                    elif k % 2 == 0:
                        btns.append("L")
                    hold(sess, 1, *btns, reason=f"{label}_break_speed_blocks")
            else:
                jumped += 1
                btns = ["RIGHT", "B"]
                if jumped <= jah and st.vertical_direction == 1:
                    btns.append("A")
                elif st.vertical_direction == 0 and st.samus_y > 150 and st.samus_x >= 865:
                    btns.append("A")
                if cap and st.samus_y <= 155 and k % 4 == 0:
                    btns.append("X")
                elif st.vertical_direction == 0 and k % 2 == 0:
                    btns.append("L")
                hold(sess, 1, *btns, reason=f"{label}_exit")
        return False

    snap_sb = env.em.get_state()
    best_ex: tuple[int, int, int, int] | None = None
    try:
        for shoot_x in (845, 865):
            for jx in (872, 876, 882, 888):
                for jah in (9, 10, 11, 12):
                    env.em.set_state(snap_sb)
                    env.data.update_ram()
                    p = RolloutSession(env)
                    if _run_exit(p, shoot_x, jx, jah, lim=80):
                        # Grounded entry (vd==0, y==139) saves ~12f of camera scroll vs airborne entry.
                        score = p.frame + (0 if (p.state.vertical_direction == 0 and p.state.samus_y == 139) else 12)
                        cand = (score, shoot_x, jx, jah)
                        if best_ex is None or cand < best_ex:
                            best_ex = cand
    finally:
        env.em.set_state(snap_sb)
        env.data.update_ram()
    if best_ex is not None:
        _, sx_w, jx_w, jah_w = best_ex
        if _run_exit(session, sx_w, jx_w, jah_w, lim=120):
            return wait_ordinary_room(session, ROOM_BOTWOON, settle_frames=320, label=label)
    if _run_exit(session, 845, 884, 11, lim=150):
        return wait_ordinary_room(session, ROOM_BOTWOON, settle_frames=320, label=f"{label}_fb")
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
    # Select PB and morph in parallel right at the west door, laying PB on ~f10.
    pb0 = session.state.power_bombs
    sel_prev = False
    dn_prev = False
    for _ in range(55):
        st = session.state
        if st.power_bombs < pb0:
            break
        btns: list[str] = []
        if st.selected_item != 3 and not sel_prev:
            btns.append("SELECT")
            sel_prev = True
        else:
            sel_prev = False
        if is_morph(st.pose):
            if st.selected_item == 3:
                btns = ["X"]
        elif st.pose not in (55, 56):
            if not dn_prev:
                btns.append("DOWN")
            dn_prev = not dn_prev
        else:
            dn_prev = False
        hold(session, 1, *btns, reason=f"{label}_lay")
    else:
        select_weapon(session, 3)
        morph_pose_confirmed(session, label=f"{label}_morph")
        hold(session, 1, "X", reason=f"{label}_power_bomb")
    # Unmorph, run to the solid east stone lip (x=208), shoot the east door right before
    # glass break, and tap Y to arm/shatter the glass on the earliest possible frame.
    up_prev = False
    for k in range(300):
        st = session.state
        if read_wram_u8(session.env, _TUBE_FLAGS) & _TUBE_BROKEN_MASK:
            break
        btns = ["Y"] if (st.selected_item != 0 or k % 2 == 0) else []
        if is_morph(st.pose) or st.pose in (39, 40, 55, 56):
            if not up_prev and st.pose not in (55, 56):
                btns.append("UP")
            up_prev = not up_prev
            if st.samus_x < 204:
                btns.append("RIGHT")
        else:
            up_prev = False
            if st.samus_x < 192:
                btns.extend(["RIGHT", "B"])
            elif st.samus_x < 208:
                btns.append("RIGHT")
            elif st.samus_x > 209:
                btns.append("LEFT")
            elif not st.facing_right:
                btns.append("RIGHT")
            if 220 <= k <= 248 and read_room_tile_type(session.env, 22, 14) == 12 and st.selected_item == 0 and k % 4 == 1:
                btns.append("X")
        hold(session, 1, *btns, reason=f"{label}_glass")
    else:
        raise TimeoutError(f"{label}: glass did not break: {session.state}")
    for k in range(120):
        st = session.state
        if st.room_id != ROOM_TUBE or st.door_transition:
            break
        btns = ["RIGHT", "B"]
        if read_room_tile_type(session.env, 22, 14) == 12 and k % 4 == 0:
            btns.append("X")
        hold(session, 1, *btns, reason=f"{label}_exit")
    else:
        raise TimeoutError(f"{label}: east door missed: {session.state}")
    return wait_ordinary_room(session, ROOM_BOYON_GATE, settle_frames=280, label=label)


def play_prkd_broken_tube_to_main_street(session: ControllerSession) -> SuperMetroidState:
    """PRKD Row 151 (0xCEFB -> 0xCFC9): fast ledge beam + immediate UP+X + optimal 1-jump hatch lookahead."""
    from super_metroid.routes.skills.beam import BeamSpec, play_beam
    from super_metroid.routes.skills.race import RolloutSession

    label = "prkd_broken_tube"
    require_room(session, ROOM_TUBE, label)
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_beam")
    if not (read_wram_u8(session.env, _TUBE_FLAGS) & _TUBE_BROKEN_MASK):
        raise RuntimeError(f"{label}: tube glass is not broken")
    st0 = session.state
    leg1 = BeamSpec(
        room=ROOM_TUBE,
        guide=((st0.samus_x, st0.samus_y), (160, 340), (110, 260), (150, 180), (128, 118)),
        chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B"),
        goal="region",
        goal_x=(114, 144),
        goal_y=(95, 128),
        goal_grounded=False,
        chunk=2,
        width=260,
        per_cell=35,
        tube=160.0,
        speed_weight=8.0,
        max_frames=95,
        extra_frames=0,
        max_drop=120,
        miss_cost=15.0,
        footing_quota=0.25,
        smooth=False,
    )
    play_beam(session, leg1, label=f"{label}_ledge")
    hold(session, 1, "UP", reason=f"{label}_aim")
    hold(session, 1, "UP", "X", reason=f"{label}_shoot")
    for _ in range(25):
        st = session.state
        if st.vertical_direction == 0 and st.samus_y <= 130:
            break
        btns = ["UP"]
        if st.samus_x > 132:
            btns.append("LEFT")
        elif st.samus_x < 122:
            btns.append("RIGHT")
        hold(session, 1, *btns, reason=f"{label}_land_top")
    if session.state.samus_y > 130:
        st_fb = session.state
        play_beam(
            session,
            BeamSpec(
                room=ROOM_TUBE,
                guide=((st_fb.samus_x, st_fb.samus_y), (150, 180), (128, 123)),
                chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B"),
                goal="region", goal_x=(116, 138), goal_y=(105, 130), goal_grounded=True,
                chunk=2, width=220, per_cell=30, tube=160.0, speed_weight=8.0, max_frames=80,
                extra_frames=0, max_drop=120, miss_cost=15.0, footing_quota=0.25, smooth=False,
            ),
            label=f"{label}_ledge_fb",
        )
        if read_room_tile_type(session.env, 2, 6) == 12:
            hold(session, 1, "UP", reason=f"{label}_aim_fb")
            hold(session, 1, "UP", "X", reason=f"{label}_shoot_fb")
    env = session.env
    snap = env.em.get_state()
    # Prefer a true left-spin exit (pose=26, vd=1) so R152 climbs straight up in ~111f!
    best_spin: tuple[int, int, int, str] | None = None
    best_up: tuple[int, int] | None = None
    try:
        for wait_j in range(0, 18):
            for sp_dir in ("LEFT", "RIGHT"):
                for pre_d in (1, 2, 3, 4):
                    env.em.set_state(snap)
                    env.data.update_ram()
                    probe = RolloutSession(env)
                    if wait_j:
                        hold(probe, wait_j, reason="wj")
                    hold(probe, pre_d, sp_dir, "B", reason="pr")
                    hold(probe, 1, sp_dir, "B", "A", reason="sp")
                    for _ in range(40):
                        pst = probe.state
                        if pst.room_id == ROOM_MAIN_STREET or pst.door_transition:
                            if pst.pose in (25, 26):
                                pen = 0 if pst.pose == 26 else 12
                                cand = (probe.frame + pen, wait_j, pre_d, sp_dir)
                                if best_spin is None or cand < best_spin:
                                    best_spin = cand
                            break
                        btns = ["A"]
                        if pst.samus_x > 134:
                            btns.append("LEFT")
                        elif pst.samus_x < 122:
                            btns.append("RIGHT")
                        hold(probe, 1, *btns, reason="in")
            if best_spin is not None and best_spin[0] <= 38:
                break
        if best_spin is None:
            for wait_j in range(0, 26):
                env.em.set_state(snap)
                env.data.update_ram()
                probe = RolloutSession(env)
                if wait_j:
                    hold(probe, wait_j, "UP", reason="wj")
                for _ in range(45):
                    pst = probe.state
                    if pst.room_id == ROOM_MAIN_STREET or pst.door_transition:
                        if best_up is None or probe.frame < best_up[0]:
                            best_up = (probe.frame, wait_j)
                        break
                    btns = ["UP", "A"]
                    if pst.samus_x > 134:
                        btns.append("LEFT")
                    elif pst.samus_x < 122:
                        btns.append("RIGHT")
                    hold(probe, 1, *btns, reason="in")
    finally:
        env.em.set_state(snap)
        env.data.update_ram()
    if best_spin is not None:
        _, wait_j, pre_d, sp_dir = best_spin
        if wait_j:
            hold(session, wait_j, reason=f"{label}_wait_cap")
        hold(session, pre_d, sp_dir, "B", reason=f"{label}_pre_spin")
        hold(session, 1, sp_dir, "B", "A", reason=f"{label}_spin_exit")
        for _ in range(45):
            st = session.state
            if st.room_id == ROOM_MAIN_STREET or st.door_transition:
                break
            btns = ["A"]
            if st.samus_x > 134:
                btns.append("LEFT")
            elif st.samus_x < 122:
                btns.append("RIGHT")
            hold(session, 1, *btns, reason=f"{label}_enter_spin")
    elif best_up is not None:
        _, wait_j = best_up
        if wait_j:
            hold(session, wait_j, "UP", reason=f"{label}_wait_cap")
        for _ in range(55):
            st = session.state
            if st.room_id == ROOM_MAIN_STREET or st.door_transition:
                break
            btns = ["UP", "A"]
            if st.samus_x > 134:
                btns.append("LEFT")
            elif st.samus_x < 122:
                btns.append("RIGHT")
            hold(session, 1, *btns, reason=f"{label}_enter")
    else:
        for _ in range(30):
            if read_room_tile_type(env, 2, 6) == 0:
                break
            hold(session, 1, "UP", reason=f"{label}_wait_open")
        for k in range(80):
            st = session.state
            if st.room_id == ROOM_MAIN_STREET or st.door_transition:
                break
            if st.vertical_direction == 0 and k % 2 == 1:
                hold(session, 1, "UP", reason=f"{label}_rel")
            else:
                btns = ["UP", "A"]
                if st.samus_x > 134:
                    btns.append("LEFT")
                elif st.samus_x < 122:
                    btns.append("RIGHT")
                if read_room_tile_type(env, 2, 6) == 12 and k % 6 == 0:
                    btns.append("X")
                hold(session, 1, *btns, reason=f"{label}_enter_fb")
    return wait_ordinary_room(session, ROOM_MAIN_STREET, settle_frames=260, label=f"{label}_ms")
