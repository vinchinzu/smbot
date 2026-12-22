"""Space Jump Room through East Cactus Alley (rows 212-217) as searched door legs.

Each room searches from its live snapshot (:func:`~super_metroid.routes.skills.beam.play_door_leg`)
and plays the hit that settles soonest in the next room, so the door's height
realignment is part of the score. Only room geometry is fixed here. Row 215
keeps the scripted Energy Recharge trip and searches the crossing back west. The
scripted legs in :mod:`.post_draygon` stay for the V10 profile.
"""

from __future__ import annotations

from super_metroid.ram import SuperMetroidState
from super_metroid.routes.controller_common import fly_gates, hold, require_room
from super_metroid.routes.rooms.maridia.halfie_climb import (
    ROOM_COLOSSEUM,
    ROOM_DRAYGON,
    ROOM_HALFIE_CLIMB,
    ROOM_PRECIOUS,
)
from super_metroid.routes.rooms.maridia.post_draygon import ROOM_EAST_CACTUS, play_colosseum_recharge_trip

ROOM_WEST_CACTUS = 0xD9FE
from super_metroid.routes.runtime import ControllerSession
from super_metroid.routes.skills.beam import BeamSpec, play_beam, play_door_leg

ROOM_SPACE_JUMP = 0xD9AA
ITEM_SPACE_JUMP = 0x0200
_DOOR_SETTLE = 320
# The hatches are blue: a shot opens them, so every run chord has a firing twin.
_EAST = ("-", "R", "R+B", "R+A", "R+A+B", "A", "L", "L+A", "D", "R+X", "R+A+X", "R+B+X", "R+A+B+X", "X")
_WEST = ("-", "L", "L+B", "L+A", "L+A+B", "A", "R", "R+A", "D", "L+X", "L+A+X", "L+B+X", "L+A+B+X", "X")


def _door(room: int, guide: tuple[tuple[int, int], ...], chords: tuple[str, ...], goal_x: tuple[int, int],
          *, tube: float, max_frames: int) -> BeamSpec:
    return BeamSpec(room=room, guide=guide, chords=chords, goal="door", goal_x=goal_x, goal_y=(100, 170),
                    chunk=3, width=250, per_cell=40, tube=tube, max_frames=max_frames, smooth=True)


# Space Jump Room: the low ceiling over the pedestal cuts a jump short, so drop to
# the lower floor and rise under the east ledge.
SPACE_JUMP_EXIT = (
    _door(ROOM_SPACE_JUMP, ((86, 157), (130, 165), (175, 187), (200, 140), (230, 139), (250, 139)),
          _EAST, (225, 260), tube=70.0, max_frames=300),
)
# Draygon's empty arena, west ledge to the top-right hatch: straight up the
# diagonal, or along the floor and up the shaft by the east wall (the script's
# line). Which one settles first depends on how Samus came through the door.
ARENA_EXIT = (
    _door(ROOM_DRAYGON, ((39, 395), (140, 330), (250, 260), (360, 190), (420, 139), (500, 139)),
          _EAST, (460, 520), tube=90.0, max_frames=500),
    _door(ROOM_DRAYGON, ((39, 395), (150, 443), (390, 443), (395, 300), (400, 160), (440, 139), (500, 139)),
          _EAST, (460, 520), tube=70.0, max_frames=500),
)
# The Precious Room: up the gap west of the middle platform to the top-left hatch.
PRECIOUS_CLIMB = (
    _door(ROOM_PRECIOUS, ((39, 645), (75, 560), (90, 450), (90, 300), (90, 160), (60, 130), (10, 139)),
          _WEST, (-10, 30), tube=80.0, max_frames=500),
)

# Colosseum, east hatch back to the west hatch above the pillar tops. Drifting
# enemies in the band take the run speed on contact; the damage cap keeps the
# refill for Golden Torizo.
COLOSSEUM_CROSS = (
    BeamSpec(room=ROOM_COLOSSEUM, guide=((1749, 139), (1650, 100), (1300, 92), (900, 92), (500, 92),
                                         (150, 100), (60, 120), (10, 125)),
             chords=_WEST, goal="door", goal_x=(-10, 30), goal_y=(90, 170),
             chunk=3, width=250, per_cell=40, tube=60.0, max_frames=1100, max_damage=30, smooth=True),
)

# Halfie Climb, Colosseum hatch down to the west hatch: a falling leg beside the
# spike columns, so no frame may lose energy. It runs through the hatch grounded:
# a flying arrival costs East Cactus Alley's top crossing its run speed (~150f).
HALFIE_DROP = (
    BeamSpec(room=ROOM_HALFIE_CLIMB, guide=((216, 130), (176, 148), (122, 188), (86, 250), (60, 330),
                                            (45, 395), (10, 395)),
             chords=_WEST, goal="door", goal_x=(-10, 30), goal_y=(360, 420), goal_grounded=True,
             chunk=3, width=250, per_cell=40, tube=60.0, max_frames=300, no_damage=True, smooth=True),
)

# East Cactus Alley, east hatch to west hatch: west along the top, down the shaft
# between the first pillar and the rock, west along the floor, roll through the
# one-block tunnel and climb to the hatch. "D" twice morphs; "U" or a jump stands.
_ROLL = _WEST + ("D", "L+D", "U", "U+L", "L+A+B+D")
CACTUS_TOP = BeamSpec(
    room=ROOM_EAST_CACTUS, guide=((1240, 385), (1200, 250), (1100, 120), (900, 100), (700, 100), (610, 110),
                                  (590, 250), (585, 420)),
    chords=_WEST, goal_x=(540, 610), goal_y=(360, 450),
    chunk=3, width=250, per_cell=40, tube=70.0, max_frames=700, smooth=True,
)
CACTUS_TUNNEL = (
    BeamSpec(room=ROOM_EAST_CACTUS, guide=((583, 420), (500, 385), (400, 380), (330, 345), (306, 345), (260, 345),
                                           (230, 357), (200, 400), (185, 410), (170, 360), (140, 280), (115, 200),
                                           (110, 130), (60, 132), (20, 131)),
             chords=_ROLL, goal="door", goal_x=(-10, 40), goal_y=(100, 170),
             chunk=3, width=300, per_cell=40, tube=50.0, max_frames=900, smooth=True),
)


def _enter(session: ControllerSession, room: int, label: str) -> None:
    require_room(session, room, label)
    state = session.state
    if state.game_state != 8 or state.door_transition:
        raise RuntimeError(f"{label}: entry must have settled: {state}")
    if not state.equipped_items & ITEM_SPACE_JUMP:
        raise RuntimeError(f"{label}: Space Jump is required")
    if state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_item_cancel")


def play_space_jump_exit_searched(session: ControllerSession) -> SuperMetroidState:
    """Row 212: off the pedestal to the east hatch, into Draygon's arena."""
    _enter(session, ROOM_SPACE_JUMP, "sj_exit")
    return play_door_leg(session, SPACE_JUMP_EXIT, ROOM_DRAYGON, label="sj_exit", settle_frames=_DOOR_SETTLE)


def play_arena_exit_searched(session: ControllerSession) -> SuperMetroidState:
    """Row 213: across the empty arena and up to the Precious Room hatch."""
    _enter(session, ROOM_DRAYGON, "arena_exit")
    return play_door_leg(session, ARENA_EXIT, ROOM_PRECIOUS, label="arena_exit", settle_frames=_DOOR_SETTLE)


def play_precious_climb_searched(session: ControllerSession) -> SuperMetroidState:
    """Row 214: up the Precious Room to the Colosseum hatch."""
    _enter(session, ROOM_PRECIOUS, "precious_climb")
    return play_door_leg(session, PRECIOUS_CLIMB, ROOM_COLOSSEUM, label="precious_climb", settle_frames=_DOOR_SETTLE)


def play_colosseum_recharge_searched(session: ControllerSession) -> SuperMetroidState:
    """Row 215: skip Energy Recharge if HP>=285 (climb to east ledge and cross west); otherwise recharge."""
    _enter(session, ROOM_COLOSSEUM, "colosseum_recharge")
    if session.state.health >= 285:
        fly_gates(session, [(1660, 110), (1748, 110)], label="colosseum_direct_climb", fall_speed=1, x_tol=14, allowed_rooms=(ROOM_COLOSSEUM,))
        for _ in range(45):
            if session.state.vertical_direction == 0 and session.state.samus_y <= 150:
                break
            hold(session, 1, *(("RIGHT",) if session.state.samus_x < 1735 else ()), reason="colosseum_direct_land")
        return play_door_leg(session, COLOSSEUM_CROSS, ROOM_HALFIE_CLIMB, label="colosseum_cross", settle_frames=_DOOR_SETTLE)
    play_colosseum_recharge_trip(session, label="colosseum_recharge")
    return play_door_leg(session, COLOSSEUM_CROSS, ROOM_HALFIE_CLIMB, label="colosseum_cross", settle_frames=_DOOR_SETTLE)


def play_halfie_drop_searched(session: ControllerSession) -> SuperMetroidState:
    """Row 216: down Halfie Climb to the East Cactus Alley hatch."""
    _enter(session, ROOM_HALFIE_CLIMB, "halfie_drop")
    return play_door_leg(session, HALFIE_DROP, ROOM_EAST_CACTUS, label="halfie_drop", settle_frames=_DOOR_SETTLE)



def play_east_cactus_searched(session: ControllerSession) -> SuperMetroidState:
    """Row 217: East Cactus Alley, over the top, down the shaft, through the tunnel to the west hatch."""
    _enter(session, ROOM_EAST_CACTUS, "east_cactus")
    play_beam(session, CACTUS_TOP, label="east_cactus_top")
    return play_door_leg(session, CACTUS_TUNNEL, ROOM_WEST_CACTUS, label="east_cactus_tunnel", settle_frames=_DOOR_SETTLE)
