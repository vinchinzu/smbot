"""PRKD rows 30-33: Terminator, Green Pirates Shaft, Lower Mushrooms and the Green
Brinstar elevator, each a TAS-follow of the 4010M post-Torizo slices
(``tas/slices/post_torizo_4010M``), chained from R29's Alcatraz exit.
"""

from __future__ import annotations

from super_metroid.ram import SuperMetroidState
from super_metroid.routes.controller_common import require_room
from super_metroid.routes.kpdr.room_ids import (
    ROOM_GREEN_ELEVATOR,
    ROOM_GREEN_MAIN_SHAFT,
    ROOM_GREEN_PIRATES,
    ROOM_LOWER_MUSHROOMS,
    ROOM_TERMINATOR,
)
from super_metroid.routes.runtime import ControllerSession

_SLICES = "post_torizo_4010M"
_SELECT = 1 << 13  # pad bit; the movie arms Missiles here, and R34 needs all 5 kept
_MAX_ENERGY = 0x09C4
# Terminator trace states: the first after the Energy Tank box at (132, 667), and the
# last standing run before the movie jumps, morphs and rolls under the sloped ceiling.
_TERMINATOR_TANK_STATE = 242
_TERMINATOR_RUN_END = 246
_TERMINATOR_WEST_CAP = 0x11C84  # col 1, row 38 of the 96-block-wide room


def _load_beam_only(room: int):
    """The room's movie with every Select press removed, so a follow never arms Missiles."""
    from dataclasses import replace

    from super_metroid.paths import TAS_SLICE_DIR
    from super_metroid.routes.skills.tas_follow import TasRoom

    ref = TasRoom.load(room, TAS_SLICE_DIR / _SLICES).sanitized()
    return replace(
        ref,
        raw_pads=tuple(pad & ~_SELECT for pad in ref.raw_pads),
        pads=tuple(pad & ~_SELECT for pad in ref.pads),
        tail=tuple(pad & ~_SELECT for pad in ref.tail),
    )


def _follow_room(
    session: ControllerSession, room: int, dest: int, label: str, *, door_frame: int, stall: int = 160,
    pickups: tuple[tuple[int, int, int], ...] = (),
) -> SuperMetroidState:
    """Follow the movie's room through its door; ``door_frame`` is the movie's door touch.

    ``stall`` must outlast any message box on the way (an item box freezes motion ~400f).
    ``pickups`` are :class:`Follow` item checks, so a path that walks past the item loses.
    """
    from super_metroid.routes.skills.tas_follow import Follow, play_tas_room

    require_room(session, room, label)
    ref = _load_beam_only(room)
    play_tas_room(
        session,
        ref,
        (Follow(goal=None, max_frames=door_frame + 120, stall=stall, pickups=pickups, retries=((24.0, 500, 24),)),),
        dest=dest,
        label=label,
        door_limit=48,
    )
    return session.state


def play_prkd_terminator_tas(session: ControllerSession) -> SuperMetroidState:
    """R30: Terminator (0x990D -> 0x99BD): follow the movie through the Energy Tank box,
    then a one-frame beam leg for the jump, morph and roll under the slopes to the west door."""
    from super_metroid.routes.kpdr.wave.searched import cap_open
    from super_metroid.routes.skills.beam import BeamSpec
    from super_metroid.routes.skills.tas_follow import Finish, Follow, play_tas_room

    label = "prkd_terminator_tas"
    require_room(session, ROOM_TERMINATOR, label)
    ref = _load_beam_only(ROOM_TERMINATOR)
    roll = BeamSpec(
        room=ROOM_TERMINATOR,
        guide=((104, 667), (93, 666), (83, 675), (73, 670), (60, 665), (35, 665), (15, 665)),
        chords=("L", "L+B", "L+X", "L+B+X", "L+A", "A", "D", "D+L", "D+A", "-"),
        goal="door",
        goal_x=(0, 40),
        goal_y=(640, 690),
        chunk=1,
        width=240,
        per_cell=24,
        tube=40.0,
        max_frames=90,
        extra_frames=4,
        **cap_open(_TERMINATOR_WEST_CAP),
    )
    play_tas_room(
        session,
        ref,
        (
            Follow(goal=_TERMINATOR_RUN_END, max_frames=760, stall=480,
                   pickups=((_TERMINATOR_TANK_STATE, _MAX_ENERGY, 100),), retries=((24.0, 500, 24),)),
            Finish((roll,), seeds=4, kept=3),
        ),
        dest=ROOM_GREEN_PIRATES,
        label=label,
        door_limit=48,
    )
    return session.state


def play_prkd_green_pirates_tas(session: ControllerSession) -> SuperMetroidState:
    """R31: Green Pirates Shaft (0x99BD -> 0x9969), movie door at 346f."""
    return _follow_room(
        session, ROOM_GREEN_PIRATES, ROOM_LOWER_MUSHROOMS, "prkd_green_pirates_tas", door_frame=346,
    )


def play_prkd_lower_mushrooms_tas(session: ControllerSession) -> SuperMetroidState:
    """R32: Lower Mushrooms (0x9969 -> 0x9938), movie door at 226f."""
    return _follow_room(
        session, ROOM_LOWER_MUSHROOMS, ROOM_GREEN_ELEVATOR, "prkd_lower_mushrooms_tas", door_frame=226,
    )


def play_prkd_green_elevator_tas(session: ControllerSession) -> SuperMetroidState:
    """R33: Green Brinstar Elevator (0x9938 -> 0x9AD9), boards at 70f and rides down."""
    return _follow_room(
        session, ROOM_GREEN_ELEVATOR, ROOM_GREEN_MAIN_SHAFT, "prkd_green_elevator_tas", door_frame=70,
    )


__all__ = [
    "play_prkd_green_elevator_tas",
    "play_prkd_green_pirates_tas",
    "play_prkd_lower_mushrooms_tas",
    "play_prkd_terminator_tas",
]
