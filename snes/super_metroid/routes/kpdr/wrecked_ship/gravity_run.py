"""Powered Wrecked Ship to the Gravity Suit and out (rows 141-149) as searched legs.

The ``play_prkd_*`` skills run PRKD's build rows 55-63 on the same legs where its
kit allows (no Wave, Speed Booster, Hi-Jump or suit): one mid-air Power Bomb opens
the Main Shaft pit, the West Super Room side trip, an Attic clear that keeps its
energy, and a suitless Bowling Alley that takes two spike hits.

Every room searches from its live snapshot: a guide line through the room, a
goal box and the blocks to open (:mod:`~super_metroid.routes.skills.beam`). The
only fixed things are room geometry. Nothing replays a tape or counts frames, so
a change upstream re-plans a leg instead of desyncing it. The forced waits (doors,
the Chozo statue ride, the suit message and sequence) are read from RAM.
"""

from __future__ import annotations

from dataclasses import replace

from super_metroid.ram import SuperMetroidState, read_wram_u16
from super_metroid.routes.controller_common import (
    hold,
    require_room,
    wait_item_box,
    wait_ordinary_room,
)
from super_metroid.routes.kpdr.room_ids import (
    ROOM_BOWLING,
    ROOM_GRAVITY,
    ROOM_HOMING_GEEMER,
    ROOM_PANCAKES,
    ROOM_WEST_OCEAN,
    ROOM_WS_ATTIC,
    ROOM_WS_BASEMENT,
    ROOM_WS_MAIN,
    ROOM_WS_WEST_SUPER,
)
from super_metroid.routes.runtime import ControllerSession
from super_metroid.routes.skills.race import RolloutSession
from super_metroid.routes.skills.beam import (
    BeamSpec,
    ClearSpec,
    clear_room,
    play_beam,
    play_climb,
)

GRAVITY_MASK = 0x0020
_LEVEL_DATA = 0x10002
# Bomb count and the first two bomb timers: a bomb laid early is a new node.
_BOMB_COUNT = 0x0CD2
_BOMB_WATCH = ((_BOMB_COUNT, 1), (0x0C86, 6), (0x0C88, 6))
_BOMB_X = 0x0B6E  # x of the first bomb (projectile slot 5)
_DOOR_SETTLE = 320


def _blocks(width: int, cells: tuple[tuple[int, int], ...], points: float):
    """``(watch, reward)`` words for blocks that earn ``points`` once opened."""
    words = tuple(_LEVEL_DATA + 2 * (row * width + col) for col, row in cells)
    return (
        tuple((word, 0x1000) for word in words),
        tuple((word, 0x1000, 0, points) for word in words),
    )


def _open_words(width: int, cells: tuple[tuple[int, int], ...]):
    """Goal words: every one of these blocks has become air."""
    watch, _reward = _blocks(width, cells, 0.0)
    return tuple((word, div, 0) for word, div in watch)


def _enter(session: ControllerSession, room: int, label: str) -> None:
    require_room(session, room, label)
    state = session.state
    if state.game_state != 8 or state.door_transition:
        raise RuntimeError(f"{label}: entry must have settled: {state}")
    if state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_item_cancel")


def _through_door(
    session: ControllerSession, spec: BeamSpec, dest: int, label: str
) -> SuperMetroidState:
    play_beam(session, spec, label=label)
    return wait_ordinary_room(session, dest, settle_frames=_DOOR_SETTLE, label=label)


# ------------------------------------------------------- Basement (powered)
_BASEMENT_WIDTH = 80
# The two-block bomb wall in the one-block tunnel, and the hatch cap.
_TUNNEL_WATCH, _TUNNEL_OPEN = _blocks(_BASEMENT_WIDTH, ((66, 12),), 80.0)
_HATCH_WATCH, _HATCH_OPEN = _blocks(_BASEMENT_WIDTH, ((38, 2),), 60.0)

BASEMENT_TUNNEL = BeamSpec(
    room=ROOM_WS_BASEMENT,
    guide=((1240, 139), (1180, 150), (1150, 190), (1120, 200), (1080, 200),
           (1030, 200), (990, 200), (930, 196)),
    chords=("-", "L", "L+B", "L+A", "L+A+B", "D", "X", "L+X", "A", "U"),
    goal_x=(880, 985), goal_y=(150, 215),
    chunk=3, width=200, per_cell=100, tube=56.0, max_frames=600,
    watch=_BOMB_WATCH + _TUNNEL_WATCH,
    # Worth waiting for only beside the wall: lay it on arrival, not later.
    reward=_TUNNEL_OPEN + ((_BOMB_X, 8, 136, 40.0),), smooth=True,
    max_drop=96,  # the footing rule also lets a grounded Samus wait for the fuse
)
BASEMENT_HATCH = BeamSpec(
    room=ROOM_WS_BASEMENT,
    guide=((985, 190), (900, 150), (820, 130), (730, 100), (670, 80), (640, 60), (640, 20)),
    chords=("-", "L", "L+B", "L+A", "L+A+B", "A", "R", "R+A", "U", "U+X", "U+A", "U+A+X",
            "L+X", "L+A+X", "r+L+A+X", "X"),
    goal="door", goal_x=(590, 690), goal_y=(0, 80),
    chunk=3, width=250, per_cell=40, tube=80.0, max_frames=700,
    watch=_HATCH_WATCH, reward=_HATCH_OPEN, smooth=True,
)


def play_basement_to_main(session: ControllerSession) -> SuperMetroidState:
    """Phantoon door to the Main Shaft: bomb the tunnel, jump up through the hatch."""
    label = "gravity_basement"
    _enter(session, ROOM_WS_BASEMENT, label)
    play_beam(session, BASEMENT_TUNNEL, label=f"{label}_tunnel")
    return _through_door(session, BASEMENT_HATCH, ROOM_WS_MAIN, f"{label}_hatch")


# ------------------------------------------------------- Main Shaft (powered)
_SHAFT_WIDTH = 96
# Up the right column, left along a one-block tunnel, up through the left column.
# Wave shots open both columns through the walls before Samus morphs; the tunnel
# has no room to stand and shoot.
_PIT_WATCH, _PIT_OPEN = _blocks(
    _SHAFT_WIDTH,
    ((76, 111), (76, 109), (74, 110), (74, 109), (68, 109), (67, 107), (67, 106)), 60.0,
)
_PIT_EXIT_OPEN = _open_words(_SHAFT_WIDTH, ((68, 109), (67, 107), (67, 106)))
# "D+A" morphs without cutting the jump: the only way into the one-block tunnel.
_PIT_CHORDS = ("-", "L", "R", "A", "L+A", "R+A", "D", "D+A", "D+L+A", "U", "X", "U+X",
               "U+A", "U+A+X", "r+X", "r+R+X", "r+L+X", "L+X", "R+X", "A+X")
# Shoot the pit open, climb into the alcove and morph-jump into the tunnel.
SHAFT_PIT = BeamSpec(
    room=ROOM_WS_MAIN,
    guide=((1148, 1976), (1180, 1900), (1215, 1862), (1225, 1830), (1222, 1795), (1200, 1772),
           (1189, 1753), (1140, 1752)),
    chords=_PIT_CHORDS, goal_x=(1110, 1172), goal_y=(1744, 1763),
    chunk=2, width=260, per_cell=60, tube=64.0, max_frames=600,
    watch=_PIT_WATCH, reward=_PIT_OPEN, goal_words=_PIT_EXIT_OPEN, smooth=True,
)
SHAFT_PIT_OUT = BeamSpec(
    room=ROOM_WS_MAIN,
    guide=((1150, 1752), (1100, 1752), (1096, 1725), (1096, 1690), (1096, 1665)),
    chords=_PIT_CHORDS, goal_x=(1050, 1240), goal_y=(1600, 1690), goal_grounded=True,
    chunk=3, width=200, per_cell=60, tube=56.0, max_frames=400,
    watch=_PIT_WATCH, reward=_PIT_OPEN, smooth=True,
)
_CLIMB_CHORDS = ("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B", "U+X",
                 "U+A+X", "X")
_CLIMB = dict(
    room=ROOM_WS_MAIN, chords=_CLIMB_CHORDS, goal_grounded=True, chunk=3, width=320,
    per_cell=40, tube=80.0, max_frames=900, extra_frames=15, smooth=True,
    max_drop=40, miss_cost=60.0, footing_quota=0.25,
)
SHAFT_LOWER = BeamSpec(
    guide=((1096, 1668), (1096, 1590), (1135, 1590), (1200, 1540), (1232, 1480), (1180, 1436),
           (1100, 1390), (1060, 1310), (1090, 1262), (1130, 1258)),
    goal_x=(1064, 1190), goal_y=(1225, 1268), **_CLIMB,
)
SHAFT_MIDDLE = BeamSpec(
    guide=((1130, 1258), (1190, 1200), (1170, 1135), (1100, 1070), (1052, 1030), (1120, 990),
           (1190, 900), (1221, 830), (1150, 780), (1070, 700), (1070, 640), (1110, 650)),
    goal_x=(1055, 1230), goal_y=(615, 665), **_CLIMB,
)
# A shot-block band across the shaft: in through the one-block hole at its right
# end (col 76), along it, out through the one at its left end (col 67).
_BAND = ((76, 34), (67, 29)) + tuple(
    (col, row) for row in (30, 32) for col in (67, 69, 71, 73, 75)
)
_BARRIER_WATCH, _BARRIER_OPEN = _blocks(_SHAFT_WIDTH, _BAND, 30.0)
_BAND_KW = {
    **_CLIMB, "watch": _BARRIER_WATCH, "reward": _BARRIER_OPEN,
    "chords": _CLIMB_CHORDS + ("L+X", "r+X", "r+L+X"),
}
SHAFT_BARRIER_IN = BeamSpec(
    guide=((1110, 650), (1170, 610), (1224, 590), (1224, 540), (1215, 505)),
    goal_x=(1130, 1232), goal_y=(490, 532), **_BAND_KW,
)
SHAFT_BARRIER_OUT = BeamSpec(
    guide=((1215, 505), (1150, 505), (1082, 500), (1080, 450), (1090, 425), (1140, 410),
           (1190, 385), (1235, 365), (1190, 300), (1140, 283)),
    goal_x=(1064, 1235), goal_y=(250, 292), **_BAND_KW,
)
_ATTIC_HATCH_WATCH, _ATTIC_HATCH_OPEN = _blocks(_SHAFT_WIDTH, ((70, 2),), 60.0)
SHAFT_TOP = BeamSpec(
    guide=((1140, 283), (1160, 220), (1150, 160), (1100, 175), (1080, 150), (1086, 105),
           (1130, 80), (1152, 60), (1152, 20)),
    goal="door", goal_x=(1100, 1215), goal_y=(0, 70),
    **{**_CLIMB, "goal_grounded": False, "watch": _ATTIC_HATCH_WATCH,
       "reward": _ATTIC_HATCH_OPEN},
)

_SHAFT_CLIMB = (SHAFT_LOWER, SHAFT_MIDDLE, SHAFT_BARRIER_IN, SHAFT_BARRIER_OUT, SHAFT_TOP)


def play_main_to_attic(session: ControllerSession) -> SuperMetroidState:
    """Floor hatch to the Attic hatch: shoot through the pit, then wall-kick up."""
    label = "gravity_shaft"
    _enter(session, ROOM_WS_MAIN, label)
    play_beam(session, SHAFT_PIT, label=f"{label}_pit")
    play_beam(session, SHAFT_PIT_OUT, label=f"{label}_pit_out")
    play_climb(session, _SHAFT_CLIMB, label=label)
    return wait_ordinary_room(session, ROOM_WS_ATTIC, settle_frames=_DOOR_SETTLE, label=label)


def play_prkd_west_super_to_attic(session: ControllerSession) -> SuperMetroidState:
    """West Super Room door to the Attic hatch: the same climb, from its first leg."""
    label = "prkd_shaft_up"
    _enter(session, ROOM_WS_MAIN, label)
    play_climb(session, _SHAFT_CLIMB, label=label)
    return wait_ordinary_room(session, ROOM_WS_ATTIC, settle_frames=_DOOR_SETTLE, label=label)


# ------------------------------------------------------- Main Shaft (PRKD, no Wave)
# PRKD reaches the ship without Wave, so its shots cannot open the pit columns through
# the walls. One Power Bomb opens all of it, as in the reference run: its blast opens
# every pit block when it goes off at y <= 1888 anywhere from x 1080 to 1240 (probed
# 2026-12-03), and from the floor (y 1993) only the two lowest. Samus jumps, morphs and
# lays it in the air, then climbs the right column while the fuse burns.
_PB_COUNT = 0x09CE
_PB_SELECTED = 3
_PB_MAX_Y = 1885  # 3px under the probed limit
_POSE_AIR_BALL = frozenset({0x31, 0x32})


def _lay_trial(session, lead: int, rise: int, drift: str, *, record: list | None = None):
    """Hold Left ``lead`` frames, jump ``rise`` frames, tap Down twice, tap X until a lay.

    ``drift`` is held with A from the first Down. Returns ``(frame, x, y)`` of the lay,
    or None if Samus never laid one in 40 frames.
    """
    stock = session.state.power_bombs
    plan = [("LEFT",)] * lead + [("LEFT", "A")] * rise
    plan += [("DOWN", "A", *drift), ("A", *drift), ("A", *drift), ("DOWN", "A", *drift)]
    for buttons in plan:
        hold(session, 1, *buttons, reason="prkd_shaft_pb_lay")
        if record is not None:
            record.append(buttons)
    for frame in range(40):
        state = session.state
        if state.pose in _POSE_AIR_BALL and frame % 2 == 0:
            buttons = ("A", "X", *drift)
        else:
            buttons = ("A", *drift)
        hold(session, 1, *buttons, reason="prkd_shaft_pb_lay")
        if record is not None:
            record.append(buttons)
        state = session.state
        if state.power_bombs < stock:
            return session.frame, state.samus_x, state.samus_y
    return None


def _lay_shaft_power_bomb(session: ControllerSession, label: str) -> None:
    """Search the run-up, jump length and drift from the live snapshot; play the first lay."""
    env = session.env
    start = env.em.get_state()
    best = None
    for lead in range(0, 10):
        for rise in range(8, 34):
            for drift in ((), ("LEFT",), ("RIGHT",)):
                env.em.set_state(start)
                env.data.update_ram()
                hit = _lay_trial(RolloutSession(env), lead, rise, drift)
                if hit and hit[2] <= _PB_MAX_Y and (best is None or hit[0] < best[0]):
                    best = (hit[0], lead, rise, drift, hit[1], hit[2])
    env.em.set_state(start)
    env.data.update_ram()
    if best is None:
        raise RuntimeError(f"{label}: no mid-air Power Bomb at y <= {_PB_MAX_Y}: {session.state}")
    frames, lead, rise, drift, x, y = best
    hit = _lay_trial(session, lead, rise, drift)
    if hit is None or hit[2] > _PB_MAX_Y:
        raise RuntimeError(f"{label}: the searched lay did not replay: {hit}")
    print(f"[{label}] Power Bomb laid at ({x},{y}) after {frames}f "
          f"(lead {lead}, rise {rise}, drift {drift or 'none'})", flush=True)


SHAFT_PB_PIT = BeamSpec(
    room=ROOM_WS_MAIN,
    guide=((1210, 1860), (1225, 1830), (1222, 1795), (1200, 1765), (1185, 1752), (1140, 1752)),
    chords=_PIT_CHORDS, goal_x=(1110, 1172), goal_y=(1744, 1763),
    chunk=2, width=260, per_cell=60, tube=64.0, max_frames=400,
    watch=_PIT_WATCH, reward=_PIT_OPEN, goal_words=_PIT_EXIT_OPEN, smooth=True,
)
# Out of the tunnel's left end, up the opened column, left to the West Super door.
SHAFT_WEST_DOOR = BeamSpec(
    room=ROOM_WS_MAIN,
    guide=((1140, 1752), (1100, 1752), (1092, 1725), (1090, 1690), (1060, 1675), (1030, 1675)),
    chords=_PIT_CHORDS + ("L+A+X", "r+L+A+X"), goal="door", goal_x=(1000, 1052),
    goal_y=(1620, 1700), chunk=2, width=240, per_cell=50, tube=56.0, max_frames=300,
    smooth=True,
)


def play_prkd_main_to_west_super(session: ControllerSession) -> SuperMetroidState:
    """Floor hatch to the West Super Room door on one mid-air Power Bomb (PRKD, no Wave)."""
    label = "prkd_shaft_west"
    _enter(session, ROOM_WS_MAIN, label)
    stock = session.state.power_bombs
    if stock < 1:
        raise RuntimeError(f"{label}: the pit needs a Power Bomb: {session.state}")
    for _ in range(_PB_SELECTED):
        if session.state.selected_item == _PB_SELECTED:
            break
        hold(session, 1, "SELECT", reason=f"{label}_select_pb")
        hold(session, 1, reason=f"{label}_select_pb")
    _lay_shaft_power_bomb(session, label)
    hold(session, 1, "Y", reason=f"{label}_item_cancel")  # X in the tunnel must not lay the last one
    here = (session.state.samus_x, session.state.samus_y)
    play_beam(session, replace(SHAFT_PB_PIT, guide=(here, *SHAFT_PB_PIT.guide)), label=f"{label}_pit")
    return _through_door(session, SHAFT_WEST_DOOR, ROOM_WS_WEST_SUPER, label)


# ------------------------------------------------------- West Super Room (PRKD)
# One screen: the pack sits on a ledge at the left wall (block 2,7), the door is on
# the right (column 15). The pack raises Super capacity by five on contact.
_MAX_SUPERS = 0x09CC
_GAME_CLOCK = 0x09DA  # stands still while the message box is up
WEST_SUPER_PACK = BeamSpec(
    room=ROOM_WS_WEST_SUPER,
    guide=((216, 108), (170, 125), (110, 120), (60, 118), (40, 118)),
    chords=("-", "L", "L+B", "L+A", "L+B+A", "A", "R", "R+A", "D"),
    goal_x=(0, 255), goal_y=(0, 255),
    chunk=2, width=160, per_cell=30, tube=72.0, max_frames=300, smooth=True,
)
WEST_SUPER_EXIT = BeamSpec(
    room=ROOM_WS_WEST_SUPER,
    guide=((40, 118), (100, 125), (170, 130), (250, 135)),
    chords=("-", "R", "R+B", "R+A", "R+B+A", "A", "L", "R+X"),
    goal="door", goal_x=(225, 262), goal_y=(90, 165),
    chunk=2, width=160, per_cell=30, tube=72.0, max_frames=300, smooth=True,
)


def _close_message_box(session: ControllerSession, label: str) -> int:
    """Tap item cancel until the clock runs again; returns the frames it took.

    Y, not A: a held or tapped A would jump the moment the box lets Samus go.
    """
    start = session.frame
    clock = read_wram_u16(session.env, _GAME_CLOCK)
    frozen = 0
    for frame in range(600):
        hold(session, 1, *(("Y",) if frame % 2 == 0 else ()), reason=f"{label}_message")
        now = read_wram_u16(session.env, _GAME_CLOCK)
        if now == clock:
            frozen += 1
        elif frozen:
            return session.frame - start
        clock = now
    raise TimeoutError(f"{label}: the message box did not close: {session.state}")


def play_prkd_west_super(session: ControllerSession) -> SuperMetroidState:
    """Take the five Supers on the left ledge and go back out to the Main Shaft."""
    label = "prkd_west_super"
    _enter(session, ROOM_WS_WEST_SUPER, label)
    capacity = read_wram_u16(session.env, _MAX_SUPERS)
    pack = replace(WEST_SUPER_PACK, goal_words=((_MAX_SUPERS, 1, capacity + 5),))
    play_beam(session, pack, label=f"{label}_pack")
    print(f"[{label}] forced wait: message box {_close_message_box(session, label)}f", flush=True)
    here = (session.state.samus_x, session.state.samus_y)
    exit_spec = replace(WEST_SUPER_EXIT, guide=(here, *WEST_SUPER_EXIT.guide[1:]))
    return _through_door(session, exit_spec, ROOM_WS_MAIN, label)


# ------------------------------------------------------- Attic
# The left door is gray until every Kihunter and Atomic is dead; Coverns do not count.
# Reserve: the Red Tower descent downstream asks for five Missiles, and the way back
# there spends two Power Bombs. One Super stays too: the replayed rows back press
# Select a fixed number of times, so an empty weapon slot lands them on the wrong
# item (no Power Bomb in the Kihunter Room).
ATTIC_CLEAR = ClearSpec(
    room=ROOM_WS_ATTIC, targets=(0xEB3F, 0xE9FF), exit_x=0, reserve=(5, 1, 2), keep=(0, 1, 0),
)


# PRKD reaches the Bowling Alley spikes without a suit, where each hit costs 60 and the
# grab takes two: lose no energy here. Its downstream rooms need one Power Bomb (the
# Maridia Tube) and Supers, not five Missiles.
ATTIC_CLEAR_PRKD = replace(ATTIC_CLEAR, reserve=(0, 1, 1), keep=(0, 1, 1))


def play_prkd_attic_to_ocean(session: ControllerSession) -> SuperMetroidState:
    """The Attic clear without losing energy; the gray door to West Ocean."""
    label = "prkd_attic"
    _enter(session, ROOM_WS_ATTIC, label)
    # Suitless Bowling Alley takes two 60-HP spike hits (120 HP); ensure at least 125 HP on exit.
    spec = replace(
        ATTIC_CLEAR_PRKD,
        min_energy=session.state.health,
        exit_min_energy=125 if session.state.health < 125 else 0,
    )
    clear_room(session, spec, label=label)
    return wait_ordinary_room(session, ROOM_WEST_OCEAN, settle_frames=_DOOR_SETTLE, label=label)


def play_attic_to_ocean(session: ControllerSession) -> SuperMetroidState:
    """Clear the Attic in whatever order the search finds best and leave west."""
    label = "gravity_attic"
    _enter(session, ROOM_WS_ATTIC, label)
    clear_room(session, ATTIC_CLEAR, label=label)
    return wait_ordinary_room(session, ROOM_WEST_OCEAN, settle_frames=_DOOR_SETTLE, label=label)


# ------------------------------------------------------- West Ocean
_OCEAN_WIDTH = 128
_OCEAN_WATCH, _OCEAN_OPEN = _blocks(_OCEAN_WIDTH, ((21, 38),), 60.0)
# Down the hillside to the shot block over the one-block shaft at column 21.
OCEAN_HILL = BeamSpec(
    room=ROOM_WEST_OCEAN,
    guide=((2008, 139), (1923, 155), (1863, 50), (1789, 72), (1589, 359), (1568, 443),
           (1454, 380), (1340, 433), (1235, 411), (955, 465), (823, 427), (734, 475),
           (605, 477), (498, 552), (400, 556), (344, 590)),
    chords=("-", "L", "L+B", "L+B+A", "L+A", "A", "R", "R+B", "R+A", "D", "L+X"),
    goal_x=(322, 366), goal_y=(560, 608), goal_grounded=True,
    chunk=4, width=160, per_cell=24, tube=80.0, max_frames=700, smooth=True,
)
# Open the block, drop as a ball, bomb-jump out of the dip and take the door.
OCEAN_TUNNEL = BeamSpec(
    room=ROOM_WEST_OCEAN,
    guide=((344, 590), (344, 645), (368, 660), (440, 662), (456, 648), (540, 646), (650, 662),
           (720, 650), (768, 648)),
    chords=("-", "L", "R", "R+B", "A", "R+A", "R+B+A", "D", "D+A", "U", "X", "L+X", "R+X",
            "l+X", "D+X"),
    goal="door", goal_x=(720, 800), goal_y=(590, 690),
    chunk=3, width=240, per_cell=60, tube=48.0, max_frames=800,
    watch=_BOMB_WATCH + _OCEAN_WATCH, reward=_OCEAN_OPEN, max_drop=400, smooth=True,
)


def play_ocean_to_pancakes(session: ControllerSession) -> SuperMetroidState:
    """West Ocean from the Attic door, under the hill, to Pancakes and Wavers."""
    label = "gravity_ocean"
    _enter(session, ROOM_WEST_OCEAN, label)
    play_beam(session, OCEAN_HILL, label=f"{label}_hill")
    return _through_door(session, OCEAN_TUNNEL, ROOM_PANCAKES, f"{label}_tunnel")


# ------------------------------------------------------- Bowling approach
# "U" because West Ocean may hand over a morphed Samus.
_RIGHT_CHORDS = ("-", "R", "R+B", "R+B+A", "R+A", "A", "L", "U", "R+X", "R+B+X", "r+X", "l+X",
                 "X", "r+R+X", "r+R+B+X")
PANCAKES_DOOR = BeamSpec(
    room=ROOM_PANCAKES,
    guide=((40, 139), (96, 120), (140, 150), (190, 150), (235, 175), (290, 150), (350, 150),
           (420, 139), (500, 139)),
    chords=_RIGHT_CHORDS, goal="door", goal_x=(470, 540), goal_y=(60, 200),
    chunk=4, width=140, per_cell=20, tube=72.0, max_frames=700, smooth=True,
)
GEEMER_DOOR = BeamSpec(
    room=ROOM_HOMING_GEEMER, guide=((40, 139), (120, 139), (248, 139)),
    chords=_RIGHT_CHORDS, goal="door", goal_x=(200, 290), goal_y=(60, 200),
    chunk=4, width=100, per_cell=20, tube=64.0, max_frames=500, smooth=True,
)


def play_pancakes_to_geemer(session: ControllerSession) -> SuperMetroidState:
    label = "gravity_pancakes"
    _enter(session, ROOM_PANCAKES, label)
    return _through_door(session, PANCAKES_DOOR, ROOM_HOMING_GEEMER, label)


def play_geemer_to_bowling(session: ControllerSession) -> SuperMetroidState:
    label = "gravity_geemer"
    _enter(session, ROOM_HOMING_GEEMER, label)
    snap = session.env.em.get_state() if hasattr(session, "env") else None
    if snap is not None and not (session.state.equipped_items & 0x2000):
        # Suitless PRKD needs full dash carry (vx>=2) into Bowling Alley's 2-hit spike crossing:
        # fire on frame 0 so the blue door opens before Samus arrives at x=221, then hold RIGHT+B.
        for f in range(120):
            st = session.state
            if st.room_id != ROOM_HOMING_GEEMER or st.game_state != 8:
                break
            hold(session, 1, "RIGHT", "B", *(("X",) if f in (0, 20) else ()), reason=label)
        return wait_ordinary_room(session, ROOM_BOWLING, settle_frames=_DOOR_SETTLE, label=label)
    return _through_door(session, GEEMER_DOOR, ROOM_BOWLING, label)


# ------------------------------------------------------- Bowling Alley
# Samus's movement handler while the Chozo statue carries her.
_STATE_HANDLER, _HANDLER_NORMAL, _HANDLER_CARRIED = 0x0A42, 0xE695, 0xE713
# The floor is all spikes: three hits, each followed by a run along them while
# Samus is still invulnerable, then a jump into the next. The timer has to tell
# paths apart, and a hit has to rank cheaply, or the search dies at the first
# spikes. The budget stops a fourth hit; the rows after the suit need that energy.
_INVULNERABLE = 0x18A8
BOWLING_GRAB = BeamSpec(
    room=ROOM_BOWLING,
    guide=((40, 395), (83, 373), (160, 430), (297, 443), (394, 330), (518, 373), (594, 443),
           (689, 443), (782, 320), (955, 440), (1047, 443), (1116, 330), (1190, 362)),
    chords=("-", "R", "R+B", "R+B+A", "R+A", "A", "L", "L+A", "D", "D+A", "D+R", "D+R+A",
            "D+L", "U"),
    goal_x=(1140, 1245), goal_y=(300, 400),
    goal_words=((_STATE_HANDLER, 1, _HANDLER_CARRIED),),
    chunk=3, width=240, per_cell=40, tube=96.0, max_frames=900, smooth=True,
    watch=((_INVULNERABLE, 16),), energy_weight=4.0, max_damage=90,
)
BOWLING_EXIT = BeamSpec(
    room=ROOM_BOWLING, guide=((308, 640), (302, 690), (302, 650), (280, 642), (250, 642)),
    chords=("-", "L", "L+B", "L+A", "L+B+A", "A", "R", "R+A", "U", "U+A", "X", "L+X"),
    goal="door", goal_x=(220, 300), goal_y=(600, 700),
    chunk=3, width=200, per_cell=50, tube=72.0, max_frames=500, smooth=True,
)


# PRKD comes without a suit, Speed Booster or Hi-Jump: a spike hit costs 60 and the dash
# jumps are short and low. The line dashes along the spikes while Samus is invulnerable
# after each hit and takes the reference run's two hits; the budget stops a third.
BOWLING_GRAB_PRKD = replace(
    BOWLING_GRAB,
    guide=((39, 395), (120, 420), (220, 443), (330, 400), (450, 410), (590, 443), (700, 400),
           (820, 420), (950, 443), (1060, 410), (1130, 420), (1160, 380), (1190, 362)),
    # A 96 tube lost every two-hit line from the 2026-12-09 chain's entry (E158); 128 keeps them.
    max_damage=125, width=500, per_cell=50, tube=128.0, max_frames=900,
)


def play_bowling_to_gravity(session: ControllerSession) -> SuperMetroidState:
    """Jump into the statue's hand, ride it down (forced), then take the door."""
    return _bowling(session, BOWLING_GRAB, "gravity_bowling")


def play_prkd_bowling_to_gravity(session: ControllerSession) -> SuperMetroidState:
    """The suitless Bowling Alley: two spike hits into the statue's hand, ride, exit."""
    return _bowling(session, BOWLING_GRAB_PRKD, "prkd_bowling")


_BOWLING_TWO_HIT_GUIDE = (
    (43, 395), (151, 346), (258, 443), (394, 412), (501, 443), (580, 350),
    (713, 443), (795, 443), (923, 416), (1024, 368), (1125, 443), (1169, 350), (1190, 362),
)


def _bowling(session: ControllerSession, grab: BeamSpec, label: str) -> SuperMetroidState:
    _enter(session, ROOM_BOWLING, label)
    try:
        play_beam(session, grab, label=f"{label}_grab")
    except TimeoutError:
        play_beam(
            session,
            replace(grab, guide=_BOWLING_TWO_HIT_GUIDE, width=max(grab.width, 400), per_cell=60, energy_weight=1.0),
            label=f"{label}_grab_2hit",
        )
    grabbed = session.frame
    for _ in range(2_600):
        if read_wram_u16(session.env, _STATE_HANDLER) != _HANDLER_CARRIED:
            break
        hold(session, 1, reason=f"{label}_ride")
    else:
        raise TimeoutError(f"{label}: the statue never let go: {session.state}")
    print(f"[{label}] forced wait: statue ride {session.frame - grabbed}f", flush=True)
    return _through_door(session, BOWLING_EXIT, ROOM_GRAVITY, f"{label}_exit")


# ------------------------------------------------------- Gravity Suit
GRAVITY_PICKUP = BeamSpec(
    room=ROOM_GRAVITY, guide=((216, 132), (170, 139), (140, 120), (127, 135)), goal="item",
    goal_items=GRAVITY_MASK, goal_x=(0, 255), goal_y=(0, 255),
    chords=("-", "L", "L+B", "L+A", "L+B+A", "A", "R", "R+A", "X", "L+X", "D", "D+L"),
    chunk=3, width=200, per_cell=30, tube=80.0, max_frames=500, smooth=True,
)


def play_gravity_collect(session: ControllerSession) -> SuperMetroidState:
    """Take the Gravity Suit and return once Samus is hers to move again."""
    label = "gravity_suit"
    _enter(session, ROOM_GRAVITY, label)
    play_beam(session, GRAVITY_PICKUP, label=label)
    picked = session.frame
    closed = wait_item_box(session, label=label)
    print(f"[{label}] forced waits: message box {closed - picked}f, "
          f"suit sequence {session.frame - closed}f", flush=True)
    return session.state


GRAVITY_DOOR = BeamSpec(
    room=ROOM_GRAVITY, guide=((120, 136), (80, 139), (0, 139)), goal="door",
    goal_x=(0, 80), goal_y=(60, 200),
    chords=("-", "L", "L+B", "L+A", "L+B+A", "A", "R", "X", "L+X", "U"),
    chunk=3, width=100, per_cell=20, tube=64.0, max_frames=400, smooth=True,
)


def play_gravity_to_ocean(session: ControllerSession) -> SuperMetroidState:
    """Leave the suit room west into West Ocean."""
    label = "gravity_exit"
    _enter(session, ROOM_GRAVITY, label)
    return _through_door(session, GRAVITY_DOOR, ROOM_WEST_OCEAN, label)


def play_prkd_gravity_to_ocean(session: ControllerSession) -> SuperMetroidState:
    """PRKD's one row for the suit room: take the suit, then leave west."""
    play_gravity_collect(session)
    return play_gravity_to_ocean(session)


__all__ = [
    "play_attic_to_ocean",
    "play_basement_to_main",
    "play_bowling_to_gravity",
    "play_geemer_to_bowling",
    "play_gravity_collect",
    "play_gravity_to_ocean",
    "play_main_to_attic",
    "play_ocean_to_pancakes",
    "play_pancakes_to_geemer",
    "play_prkd_main_to_west_super",
    "play_prkd_west_super",
    "play_prkd_attic_to_ocean",
    "play_prkd_bowling_to_gravity",
    "play_prkd_gravity_to_ocean",
    "play_prkd_west_super_to_attic",
]
