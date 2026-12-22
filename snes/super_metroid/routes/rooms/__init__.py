"""Route-agnostic, room-indexed, constraint-aware room controllers.

All room traversal packages live here by area (``ceres``, ``crateria``,
``brinstar``, ``red_tower``, ``kraid``, ``norfair``, ``wave``, ``ice``,
``wrecked_ship``, ``maridia``, ``tourian``) rather than under route names.

Crossings are indexed by ``(from_room, to_room)`` in :mod:`.catalog` and
dispatched according to Samus's live equipment, beams, health, ammo, and
optional route constraints — serving PRKD, KPDR, 100%, Map Rando, and SMZ3.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from super_metroid.ram import SuperMetroidState
from super_metroid.routes.rooms.catalog import (
    CrossingVariant,
    describe_room,
    load_room_catalog,
    play_best_crossing,
    select_crossings,
    summarize_overlaps,
)
from super_metroid.routes.runtime import ControllerSession

RoomCrossing = Callable[[ControllerSession], SuperMetroidState]

# Lazy table for the core direct-dispatch crossings (backward-compatible API).
_DIRECT_CROSSINGS: dict[tuple[int, int], str] = {
    (0xDF45, 0xDF8D): "super_metroid.routes.rooms.ceres.searched:play_ceres_elevator_out",
    (0xDF8D, 0xDFD7): "super_metroid.routes.rooms.ceres.searched:play_ceres_falling_out",
    (0xDFD7, 0xE021): "super_metroid.routes.rooms.ceres.searched:play_ceres_magnet_out",
    (0xE021, 0xE06B): "super_metroid.routes.rooms.ceres.searched:play_ceres_scientist_out",
    (0xE06B, 0xE0B5): "super_metroid.routes.rooms.ceres.searched:play_ceres_flat_out",
    (0xE0B5, 0xE06B): "super_metroid.routes.rooms.ceres.searched:play_ceres_ridley",
    (0xE06B, 0xE021): "super_metroid.routes.rooms.ceres.searched:play_ceres_flat_return",
    (0xE021, 0xDFD7): "super_metroid.routes.rooms.ceres.searched:play_ceres_scientist_return",
    (0xDFD7, 0xDF8D): "super_metroid.routes.rooms.ceres.searched:play_ceres_magnet_return",
    (0xDF8D, 0xDF45): "super_metroid.routes.rooms.ceres.searched:play_ceres_falling_return",
    (0xDF45, 0x91F8): "super_metroid.routes.rooms.ceres.searched:play_ceres_elevator_return",
    (0x975C, 0x96BA): "super_metroid.routes.kpdr.early_spine:play_pit_return_tas",
    (0x92FD, 0x9879): "super_metroid.routes.rooms.crateria.parlor_descent:play_parlor_climb_to_flyway_tas",
    (0x9879, 0x9804): "super_metroid.combat.bomb_torizo:play_flyway_to_bomb_torizo_fast",
    (0x9804, 0x9879): "super_metroid.combat.bomb_torizo:play_bomb_torizo_room",
    (0x9879, 0x92FD): "super_metroid.routes.kpdr.early_spine:play_flyway_to_parlor_fast",
    (0x92FD, 0x990D): "super_metroid.routes.rooms.crateria.alcatraz_escape:play_parlor_alcatraz_tas",
    (0x9AD9, 0x9BC8): "super_metroid.routes.rooms.brinstar.early_supers:play_main_shaft_to_early_supers",
    (0xA2F7, 0xA322): "super_metroid.routes.rooms.hellway:play_hellway_east",
    (0xA2F7, 0xA253): "super_metroid.routes.rooms.hellway:play_hellway_west",
}


def _play_climb_to_parlor(session: ControllerSession) -> SuperMetroidState:
    if session.state.speed_booster and session.state.timer_type:
        from super_metroid.combat.escape import play_escape_climb_spark

        return play_escape_climb_spark(session)
    from super_metroid.routes.rooms.crateria.climb_descent import play_climb_return_tas

    return play_climb_return_tas(session)


class _LazyCrossingMap(dict[tuple[int, int], RoomCrossing]):
    """Dict view over registered crossings that loads controllers lazily on access."""

    def __init__(self) -> None:
        super().__init__()
        self._resolved: dict[tuple[int, int], RoomCrossing] = {(0x96BA, 0x92FD): _play_climb_to_parlor}

    def _keys(self) -> set[tuple[int, int]]:
        return set(_DIRECT_CROSSINGS) | set(self._resolved)

    def __contains__(self, key: object) -> bool:
        return key in _DIRECT_CROSSINGS or key in self._resolved

    def __len__(self) -> int:
        return len(self._keys())

    def __iter__(self):
        return iter(self._keys())

    def __getitem__(self, key: tuple[int, int]) -> RoomCrossing:
        if key in self._resolved:
            return self._resolved[key]
        target = _DIRECT_CROSSINGS[key]
        from super_metroid.splice.route_policy import resolve_skill

        fn, _ = resolve_skill(target)
        self._resolved[key] = fn
        return fn

    def get(self, key: tuple[int, int], default: Any = None) -> Any:
        try:
            return self[key]
        except KeyError:
            return default


ROOM_CROSSINGS: dict[tuple[int, int], RoomCrossing] = _LazyCrossingMap()


def play_room_crossing(
    session: ControllerSession,
    to_room: int,
    *,
    require_tags: tuple[str, ...] = (),
    forbid_tags: tuple[str, ...] = (),
    race_variants: bool = False,
) -> SuperMetroidState:
    """Dispatch ``(current_room, to_room)`` to its constraint-aware room controller."""
    key = (int(session.state.room_id), int(to_room))
    if not require_tags and not forbid_tags and not race_variants:
        fn = ROOM_CROSSINGS.get(key)
        if fn is not None:
            return fn(session)
    return play_best_crossing(
        session,
        to_room,
        require_tags=require_tags,
        forbid_tags=forbid_tags,
        race_variants=race_variants,
    )


__all__ = [
    "CrossingVariant",
    "ROOM_CROSSINGS",
    "RoomCrossing",
    "describe_room",
    "load_room_catalog",
    "play_best_crossing",
    "play_room_crossing",
    "select_crossings",
    "summarize_overlaps",
]
