"""Main Street (row 200) as a searched climb: from the tube elevator floor to Mt. Everest.

Replaces the human tape slice. Gravity Suit and Hi-Jump are on, so the water
costs nothing; each leg is a beam climb between two seats
(:mod:`~super_metroid.routes.skills.beam`) with falls dropped and wasted jumps
charged. Only room geometry is fixed here. Nothing writes RAM.
"""

from __future__ import annotations

from super_metroid.ram import SuperMetroidState
from super_metroid.routes.controller_common import hold, require_room, wait_ordinary_room
from super_metroid.routes.runtime import ControllerSession
from super_metroid.routes.skills.beam import BeamSpec, play_climb

ROOM_MAIN_STREET = 0xCFC9
ROOM_EVEREST = 0xD0B9
_CHORDS = ("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B", "U+X", "U+A+X", "X")
_CLIMB = dict(
    room=ROOM_MAIN_STREET, chords=_CHORDS, goal_grounded=True, chunk=3, width=300, per_cell=40, tube=90.0,
    max_frames=900, extra_frames=15, smooth=True, max_drop=48, miss_cost=60.0, footing_quota=0.25,
    energy_weight=8.0,
)
# Seats (where each leg lands) come from the grounded frames of the human climb.
MAIN_STREET_CLIMB = (
    BeamSpec(
        guide=((395, 1979), (320, 1915), (230, 1890), (190, 1825), (185, 1735), (240, 1640), (270, 1560),
               (255, 1499)),
        goal_x=(140, 300), goal_y=(1480, 1560), **_CLIMB,
    ),
    BeamSpec(
        guide=((255, 1499), (200, 1440), (150, 1380), (105, 1295), (150, 1240), (200, 1190), (250, 1130),
               (254, 1115)),
        goal_x=(170, 300), goal_y=(1095, 1130), **_CLIMB,
    ),
    BeamSpec(
        guide=((254, 1115), (250, 1040), (215, 955), (140, 920), (80, 854), (130, 790), (195, 740),
               (210, 700), (219, 651)),
        goal_x=(160, 260), goal_y=(620, 665), **_CLIMB,
    ),
    BeamSpec(
        guide=((219, 651), (185, 580), (130, 560), (150, 480), (210, 430), (265, 427)),
        goal_x=(190, 310), goal_y=(400, 450), **_CLIMB,
    ),
    BeamSpec(
        guide=((265, 427), (245, 340), (240, 250), (260, 160), (330, 139), (420, 139), (495, 139)),
        goal="door", goal_x=(465, 520), goal_y=(90, 180),
        **{**_CLIMB, "goal_grounded": False, "chords": _CHORDS + ("R+X", "R+B+X")},
    ),
)


def play_main_street_searched(session: ControllerSession) -> SuperMetroidState:
    """Row 200: climb Main Street and leave by the top east hatch."""
    label = "main_street"
    require_room(session, ROOM_MAIN_STREET, label)
    state = session.state
    if state.game_state != 8 or state.door_transition:
        raise RuntimeError(f"{label}: entry must have settled: {state}")
    if state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_item_cancel")
    play_climb(session, MAIN_STREET_CLIMB, label=label)
    return wait_ordinary_room(session, ROOM_EVEREST, settle_frames=340, label=label)


ROOM_FISH_TANK = 0xD017


def play_prkd_main_street_to_fish_tank(session: ControllerSession) -> SuperMetroidState:
    """PRKD Row 152 (0xCFC9 -> 0xD017): climb lower Main Street shaft to the Fish Tank east blue door."""
    from super_metroid.routes.skills.beam import play_door_leg

    label = "prkd_main_street_to_fish_tank"
    require_room(session, ROOM_MAIN_STREET, label)
    state = session.state
    if state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_item_cancel")
    spec = BeamSpec(
        room=ROOM_MAIN_STREET,
        guide=(
            (state.samus_x, state.samus_y),
            (330, 1890),
            (285, 1790),
            (330, 1690),
            (480, 1664),
            (640, 1664),
            (750, 1664),
        ),
        chords=_CHORDS + ("R+X", "R+B+X", "R+A+X", "R+A+B+X"),
        goal="door",
        goal_x=(720, 768),
        goal_y=(1610, 1705),
        chunk=3,
        width=260,
        per_cell=35,
        tube=120.0,
        max_frames=360,
        max_drop=64,
        miss_cost=30.0,
        footing_quota=0.25,
        energy_weight=8.0,
        smooth=True,
    )
    return play_door_leg(session, (spec,), ROOM_FISH_TANK, label=label, settle_frames=300)


def play_prkd_fish_tank_to_everest(session: ControllerSession) -> SuperMetroidState:
    """PRKD Row 153 (0xD017 -> 0xD0B9): climb west chimney to c12, open west ceiling hatch (c6..9), enter."""
    from super_metroid.routes.controller_common import read_room_tile_type
    from super_metroid.routes.skills.beam import play_beam

    label = "prkd_fish_tank_to_everest"
    require_room(session, ROOM_FISH_TANK, label)
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_item_cancel")

    # 1. Single-wall jump up the west chimney right wall (c10 -> c12) onto the c12 ledge (y=107).
    for _ in range(60):
        st = session.state
        if st.vertical_direction == 0 and st.velocity_y == 0 and st.samus_x >= 76:
            break
        hold(session, 1, "RIGHT", "B", reason=f"{label}_approach")
    if session.state.samus_x > 122:
        for _ in range(40):
            if session.state.samus_x <= 108 and session.state.vertical_direction == 0:
                break
            hold(session, 1, "LEFT", "B", reason=f"{label}_align_chimney")
    hold(session, 2, "RIGHT", "B", reason=f"{label}_run_right")
    hold(session, 22, "RIGHT", "B", "A", reason=f"{label}_j0")
    prev_x = -1
    touch = 0
    for _ in range(190):
        st = session.state
        if st.samus_y <= 115 and st.samus_x >= 188:
            break
        if st.vertical_direction == 0 and st.velocity_y == 0:
            if st.samus_x > 132 and st.samus_y > 560:
                for _ in range(30):
                    if session.state.samus_x <= 102:
                        break
                    hold(session, 1, "LEFT", "B", reason=f"{label}_realign")
            hold(session, 2, "RIGHT", "B", reason=f"{label}_r")
            hold(session, 18, "RIGHT", "B", "A", reason=f"{label}_rejump")
            touch = 0
            prev_x = -1
            continue
        touch = touch + 1 if (st.samus_x == prev_x and st.samus_x >= 145) else 0
        prev_x = st.samus_x
        if (st.pose == 83 or touch >= 2) and st.samus_x >= 140:
            if st.pose != 83:
                hold(session, 2, "LEFT", reason=f"{label}_lr")
            hold(session, 2, "LEFT", "A", reason=f"{label}_kr")
            hold(session, 12, "RIGHT", "B", "A", reason=f"{label}_fr")
            touch = 0
            prev_x = -1
        else:
            hold(session, 1, "RIGHT", "B", "A", reason=f"{label}_s")
    for _ in range(30):
        if session.state.vertical_direction == 0 and session.state.velocity_y == 0:
            break
        hold(session, 1, reason=f"{label}_land_c12")
    # 2. Stay solidly on the c12 ledge (x>=200), shoot up-left (R+X) to open west ceiling hatch r=2 c=6..9,
    #    then freeze the fish below with L+X while the cap finishes opening (0 extra frames!).
    fish_shot = False
    for k in range(90):
        st = session.state
        cap = read_room_tile_type(session.env, 2, 6)
        if st.samus_x <= 208 and cap == 0 and fish_shot:
            break
        if cap == 12:
            btns = ["R"]
            if st.samus_x > 208:
                btns.extend(["LEFT", "B"])
            elif st.samus_x < 200:
                btns.append("RIGHT")
            elif st.facing != 4:
                btns.append("LEFT")
            elif k % 5 == 2:
                btns.append("X")
            hold(session, 1, *btns, reason=f"{label}_shoot_west_hatch")
        elif not fish_shot:
            hold(session, 1, "LEFT", "L", reason=f"{label}_aim_fish")
            hold(session, 1, "LEFT", "L", "X", reason=f"{label}_freeze_fish")
            fish_shot = True
        else:
            btns = []
            if st.samus_x > 208:
                btns.extend(["LEFT", "B"])
            elif st.samus_x < 200:
                btns.append("RIGHT")
            hold(session, 1, *btns, reason=f"{label}_wait_cap")
    for _ in range(8):
        if session.state.velocity_x == 0:
            break
        hold(session, 1, *(("RIGHT",) if session.state.samus_x < 199 else ()), reason=f"{label}_settle_c12")
    st = session.state
    west_enter = BeamSpec(
        room=ROOM_FISH_TANK,
        guide=((st.samus_x, st.samus_y), (186, 172), (140, 90), (128, 32)),
        chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B"),
        goal="door",
        goal_x=(96, 160),
        goal_y=(0, 64),
        chunk=3,
        width=200,
        per_cell=35,
        tube=180.0,
        energy_weight=25.0,
        max_frames=165,
        max_drop=160,
        miss_cost=10.0,
        footing_quota=0.2,
        smooth=True,
    )
    play_beam(session, west_enter, label=f"{label}_west_enter")
    return wait_ordinary_room(session, ROOM_EVEREST, settle_frames=300, label=label)


__all__ = [
    "MAIN_STREET_CLIMB",
    "play_main_street_searched",
    "play_prkd_main_street_to_fish_tank",
    "play_prkd_fish_tank_to_everest",
]
