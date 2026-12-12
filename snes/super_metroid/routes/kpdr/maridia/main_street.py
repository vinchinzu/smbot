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
            (320, 1915),
            (230, 1890),
            (210, 1800),
            (240, 1715),
            (320, 1675),
            (480, 1664),
            (640, 1664),
            (750, 1664),
        ),
        chords=_CHORDS + ("R+X", "R+B+X", "R+A+X", "R+A+B+X"),
        goal="door",
        goal_x=(720, 768),
        goal_y=(1610, 1705),
        chunk=3,
        width=280,
        per_cell=35,
        tube=110.0,
        max_frames=650,
        max_drop=64,
        miss_cost=40.0,
        footing_quota=0.25,
        energy_weight=8.0,
        smooth=True,
    )
    return play_door_leg(session, (spec,), ROOM_FISH_TANK, label=label, settle_frames=300)


def play_prkd_fish_tank_to_everest(session: ControllerSession) -> SuperMetroidState:
    """PRKD Row 153 (0xD017 -> 0xD0B9): wall-jump up the west chimney to c12 ledge, open ceiling hatch, enter."""
    from super_metroid.routes.controller_common import read_room_tile_type

    label = "prkd_fish_tank_to_everest"
    require_room(session, ROOM_FISH_TANK, label)
    state = session.state
    if state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_item_cancel")
    # Climb the west chimney to the c12 ledge as a damage-free beam leg first. The scripted
    # wall jumps below take two 20 HP fish hits and can fall back from y~130 (PRKD v3 r153),
    # and Mt. Everest's vertical spark next room needs E>=76 (a spark stops at 29 energy).
    from super_metroid.routes.skills.beam import play_beam as _play_beam

    st = session.state
    move_chords = ("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B")
    chimney = BeamSpec(
        room=ROOM_FISH_TANK,
        guide=((st.samus_x, st.samus_y), (160, 640), (110, 540), (140, 420), (120, 300),
               (80, 200), (110, 135), (196, 135)),
        chords=move_chords, goal_x=(188, 280), goal_y=(96, 146), goal_grounded=True,
        chunk=3, width=240, per_cell=35, tube=120.0, no_damage=True,
        max_frames=360, max_drop=120, miss_cost=20.0, footing_quota=0.28,
    )
    try:
        _play_beam(session, chimney, label=f"{label}_chimney")
        climbed = True
    except TimeoutError:
        climbed = False
    if not climbed:
        for _ in range(40):
            if session.state.samus_x >= 105:
                break
            hold(session, 1, "RIGHT", "B", reason=f"{label}_approach")
        d = "RIGHT"
        hold(session, 24, "RIGHT", "B", "A", reason=f"{label}_j0")
        prev_x = -1
        touch = 0
        for _ in range(450):
            st = session.state
            if st.vertical_direction == 0 and st.samus_y <= 145 and st.samus_x >= 188:
                break
            if st.vertical_direction == 0 and st.velocity_y == 0:
                d = "RIGHT" if st.samus_x < 110 else "LEFT"
                hold(session, 22, d, "B", "A", reason=f"{label}_rejump")
                touch = 0
                prev_x = -1
                continue
            touch = touch + 1 if st.samus_x == prev_x else 0
            prev_x = st.samus_x
            if st.pose == 83 or (touch >= 2 and d == "RIGHT"):
                if st.pose != 83:
                    hold(session, 2, "LEFT", reason=f"{label}_lr")
                hold(session, 2, "LEFT", "A", reason=f"{label}_kr")
                if st.samus_y <= 360 and st.samus_x >= 170:
                    hold(session, 16, "RIGHT", "B", "A", reason=f"{label}_swj_r")
                    d = "RIGHT"
                else:
                    d = "LEFT"
                    hold(session, 14, d, "B", "A", reason=f"{label}_fr")
                touch = 0
                prev_x = -1
            elif st.pose == 84 or (touch >= 2 and d == "LEFT"):
                if st.pose != 84:
                    hold(session, 2, "RIGHT", reason=f"{label}_ll")
                hold(session, 2, "RIGHT", "A", reason=f"{label}_kl")
                d = "RIGHT"
                hold(session, 14, d, "B", "A", reason=f"{label}_fl")
                touch = 0
                prev_x = -1
            else:
                hold(session, 1, d, "B", "A", reason=f"{label}_s")
    # Cross east across the upper Fish Tank ledges to the c55..56 platform directly under the east ceiling hatch.
    from super_metroid.routes.skills.beam import play_beam

    st = session.state
    high_cross = BeamSpec(
        room=ROOM_FISH_TANK,
        guide=(
            (st.samus_x, st.samus_y),
            (380, 145),
            (575, 155),
            (780, 107),
            (896, 107),
        ),
        chords=move_chords,
        goal_x=(875, 916),
        goal_y=(96, 118),
        goal_grounded=True,
        chunk=3,
        width=260,
        per_cell=35,
        tube=160.0,
        max_frames=360,
        max_drop=180,
        miss_cost=20.0,
        footing_quota=0.25,
        energy_weight=6.0,
        no_damage=True,
        smooth=True,
    )
    cross_spec = BeamSpec(
        room=ROOM_FISH_TANK,
        guide=(
            (st.samus_x, st.samus_y),
            (330, 235),
            (460, 267),
            (570, 200),
            (660, 155),
            (790, 115),
            (896, 107),
        ),
        chords=move_chords,
        goal_x=(875, 916),
        goal_y=(96, 118),
        goal_grounded=True,
        chunk=3,
        width=260,
        per_cell=35,
        tube=160.0,
        max_frames=500,
        max_drop=160,
        miss_cost=20.0,
        footing_quota=0.25,
        energy_weight=6.0,
        smooth=True,
    )
    # Damage-free high crossing first: Mt. Everest's spark next room burns ~50 energy whatever the entry,
    # so every HP kept here reaches Botwoon (PRKD v3 r158 died at E=32).
    from dataclasses import replace as _replace

    try:
        play_beam(session, high_cross, label=f"{label}_cross_high")
    except TimeoutError:
        try:
            play_beam(session, _replace(cross_spec, no_damage=True), label=f"{label}_cross_clean")
        except TimeoutError:
            play_beam(session, cross_spec, label=f"{label}_cross")
    # Standing directly under r=0..2 c=54..57 (x=864..927): shoot straight up and Hi-Jump through!
    hold(session, 2, "UP", reason=f"{label}_aim_up")
    for f in range(40):
        if read_room_tile_type(session.env, 2, 54) == 0:
            break
        hold(session, 1, "UP", *(("X",) if f % 6 == 0 else ()), reason=f"{label}_shoot_hatch")
    for k in range(120):
        st = session.state
        if st.room_id == ROOM_EVEREST or st.door_transition:
            break
        if st.vertical_direction == 0:
            hold(session, 1, "UP", *(("A",) if k % 2 == 0 else ()), reason=f"{label}_jump_hatch")
        else:
            hold(session, 1, "UP", "A", reason=f"{label}_enter_hatch")
    return wait_ordinary_room(session, ROOM_EVEREST, settle_frames=300, label=label)


__all__ = [
    "MAIN_STREET_CLIMB",
    "play_main_street_searched",
    "play_prkd_main_street_to_fish_tank",
    "play_prkd_fish_tank_to_everest",
]
