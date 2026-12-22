"""Two short Maridia halls (rows 219 and 222) as searched door legs.

Both replace human tape slices that run in under three seconds; the search keeps
them joined when an upstream change moves Samus's arrival. Nothing writes RAM.
"""

from __future__ import annotations

from super_metroid.ram import SuperMetroidState
from super_metroid.routes.controller_common import hold, require_room
from super_metroid.routes.runtime import ControllerSession
from super_metroid.routes.skills.beam import BeamSpec, play_door_leg

ROOM_BUTTERFLY = 0xD5EC
ROOM_PLASMA_SPARK = 0xD340
ROOM_PLASMA_TUTORIAL = 0xD27E
ROOM_PLASMA = 0xD2AA
_CHORDS = ("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B", "D", "X", "L+X", "R+X")
_HALL = dict(chords=_CHORDS, goal="door", chunk=3, width=250, per_cell=40, tube=80.0, max_frames=420,
             energy_weight=10.0, max_damage=20, smooth=True)

BUTTERFLY_WEST = (
    BeamSpec(room=ROOM_BUTTERFLY, guide=((216, 139), (165, 140), (120, 105), (80, 150), (45, 150), (20, 121)),
             goal_x=(-10, 32), goal_y=(80, 180), **_HALL),
    BeamSpec(room=ROOM_BUTTERFLY, guide=((216, 139), (160, 100), (100, 90), (60, 110), (20, 121)),
             goal_x=(-10, 32), goal_y=(80, 180), **_HALL),
)
TUTORIAL_EAST = (
    BeamSpec(room=ROOM_PLASMA_TUTORIAL, guide=((39, 119), (65, 139), (104, 128), (150, 139), (238, 139)),
             goal_x=(224, 270), goal_y=(90, 180), **_HALL),
)


def _hall(session: ControllerSession, specs: tuple[BeamSpec, ...], dest: int, label: str) -> SuperMetroidState:
    require_room(session, specs[0].room, label)
    state = session.state
    if state.game_state != 8 or state.door_transition:
        raise RuntimeError(f"{label}: entry must have settled: {state}")
    if state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_item_cancel")
    return play_door_leg(session, specs, dest, label=label, settle_frames=340)


def play_butterfly_west_searched(session: ControllerSession) -> SuperMetroidState:
    """Row 219: Butterfly Room west to the Plasma Spark Room."""
    return _hall(session, BUTTERFLY_WEST, ROOM_PLASMA_SPARK, "butterfly")


def play_plasma_tutorial_searched(session: ControllerSession) -> SuperMetroidState:
    """Row 222: Plasma Tutorial Room east to the Plasma Room."""
    return _hall(session, TUTORIAL_EAST, ROOM_PLASMA, "plasma_tutorial")


__all__ = ["BUTTERFLY_WEST", "TUTORIAL_EAST", "play_butterfly_west_searched", "play_plasma_tutorial_searched"]
