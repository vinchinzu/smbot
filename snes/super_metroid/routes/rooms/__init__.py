"""Route-agnostic, room-indexed, inventory-adaptive room controllers.

Crossings are registered by ``(from_room, to_room)`` and adapt automatically to
Samus's live equipment, beams, health, and ammo — serving PRKD, KPDR, 100%, Map
Rando, and SMZ3 without per-route siloing.
"""

from __future__ import annotations

from collections.abc import Callable

from super_metroid.combat.bomb_torizo import (
    play_bomb_torizo_room,
    play_flyway_to_bomb_torizo_fast,
)
from super_metroid.ram import SuperMetroidState
from super_metroid.routes.kpdr.brinstar.early_supers import (
    ROOM_EARLY_SUPERS,
    ROOM_MAIN_SHAFT,
    play_main_shaft_to_early_supers,
)
from super_metroid.routes.kpdr.ceres.searched import (
    play_ceres_elevator_out,
    play_ceres_elevator_return,
    play_ceres_falling_out,
    play_ceres_falling_return,
    play_ceres_flat_out,
    play_ceres_flat_return,
    play_ceres_magnet_out,
    play_ceres_magnet_return,
    play_ceres_ridley,
    play_ceres_scientist_out,
    play_ceres_scientist_return,
)
from super_metroid.routes.kpdr.crateria.alcatraz_escape import play_parlor_alcatraz_tas
from super_metroid.routes.kpdr.crateria.climb_descent import play_climb_return_tas
from super_metroid.routes.kpdr.crateria.parlor_descent import play_parlor_climb_to_flyway_tas
from super_metroid.routes.kpdr.room_ids import (
    ROOM_BOMB_TORIZO,
    ROOM_CERES_ELEVATOR,
    ROOM_CERES_FALLING,
    ROOM_CERES_FLAT,
    ROOM_CERES_MAGNET,
    ROOM_CERES_RIDLEY,
    ROOM_CERES_SCIENTIST,
    ROOM_CLIMB,
    ROOM_FLYWAY,
    ROOM_LANDING_SITE,
    ROOM_PARLOR,
    ROOM_PIT,
    ROOM_TERMINATOR,
)
from super_metroid.routes.rooms.hellway import (
    ROOM_CATERPILLAR,
    ROOM_HELLWAY,
    ROOM_RED_TOWER,
    play_hellway_east,
    play_hellway_west,
)
from super_metroid.routes.runtime import ControllerSession

def _play_pit_to_climb(session: ControllerSession) -> SuperMetroidState:
    from super_metroid.routes.kpdr.early_spine import play_pit_return_tas

    return play_pit_return_tas(session)


def _play_flyway_to_parlor(session: ControllerSession) -> SuperMetroidState:
    from super_metroid.routes.kpdr.early_spine import play_flyway_to_parlor_fast

    return play_flyway_to_parlor_fast(session)


def _play_climb_to_parlor(session: ControllerSession) -> SuperMetroidState:
    if session.state.speed_booster and session.state.timer_type:
        from super_metroid.combat.escape import play_escape_climb_spark

        return play_escape_climb_spark(session)
    return play_climb_return_tas(session)


RoomCrossing = Callable[[ControllerSession], SuperMetroidState]

ROOM_CROSSINGS: dict[tuple[int, int], RoomCrossing] = {
    (ROOM_CERES_ELEVATOR, ROOM_CERES_FALLING): play_ceres_elevator_out,
    (ROOM_CERES_FALLING, ROOM_CERES_MAGNET): play_ceres_falling_out,
    (ROOM_CERES_MAGNET, ROOM_CERES_SCIENTIST): play_ceres_magnet_out,
    (ROOM_CERES_SCIENTIST, ROOM_CERES_FLAT): play_ceres_scientist_out,
    (ROOM_CERES_FLAT, ROOM_CERES_RIDLEY): play_ceres_flat_out,
    (ROOM_CERES_RIDLEY, ROOM_CERES_FLAT): play_ceres_ridley,
    (ROOM_CERES_FLAT, ROOM_CERES_SCIENTIST): play_ceres_flat_return,
    (ROOM_CERES_SCIENTIST, ROOM_CERES_MAGNET): play_ceres_scientist_return,
    (ROOM_CERES_MAGNET, ROOM_CERES_FALLING): play_ceres_magnet_return,
    (ROOM_CERES_FALLING, ROOM_CERES_ELEVATOR): play_ceres_falling_return,
    (ROOM_CERES_ELEVATOR, ROOM_LANDING_SITE): play_ceres_elevator_return,
    (ROOM_PIT, ROOM_CLIMB): _play_pit_to_climb,
    (ROOM_CLIMB, ROOM_PARLOR): _play_climb_to_parlor,
    (ROOM_PARLOR, ROOM_FLYWAY): play_parlor_climb_to_flyway_tas,
    (ROOM_FLYWAY, ROOM_BOMB_TORIZO): play_flyway_to_bomb_torizo_fast,
    (ROOM_BOMB_TORIZO, ROOM_FLYWAY): play_bomb_torizo_room,
    (ROOM_FLYWAY, ROOM_PARLOR): _play_flyway_to_parlor,
    (ROOM_PARLOR, ROOM_TERMINATOR): play_parlor_alcatraz_tas,
    (ROOM_MAIN_SHAFT, ROOM_EARLY_SUPERS): play_main_shaft_to_early_supers,
    (ROOM_HELLWAY, ROOM_CATERPILLAR): play_hellway_east,
    (ROOM_HELLWAY, ROOM_RED_TOWER): play_hellway_west,
}


def play_room_crossing(session: ControllerSession, to_room: int) -> SuperMetroidState:
    """Dispatch ``(current_room, to_room)`` to its inventory-adaptive room skill."""
    key = (int(session.state.room_id), int(to_room))
    fn = ROOM_CROSSINGS.get(key)
    if fn is None:
        raise KeyError(f"no registered route-agnostic crossing for 0x{key[0]:04X} -> 0x{key[1]:04X}")
    return fn(session)


__all__ = ["ROOM_CROSSINGS", "RoomCrossing", "play_room_crossing"]
