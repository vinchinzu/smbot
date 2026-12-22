"""KPDR package surface: room ids, evidence types, registry.

Hop controllers live in owner modules. Import ``play_*`` from the owner
(``registry.get_segment``, spine hops, ``norfair.cathedral``, ``wave``, …).
This package does not re-export every hop callable.

Exports load lazily so ``room_ids`` (pure constants) can be imported from
``progression`` without pulling ``controller_common`` / ``runtime``.
"""

from __future__ import annotations

import importlib
import importlib.abc
import importlib.machinery
import sys
from typing import Any

# Area packages moved from routes/kpdr/ to routes/rooms/. Install a thin alias
# finder so untracked scripts and older bank profiles keep resolving cleanly.
_MOVED_TO_ROOMS = frozenset({
    "ceres", "crateria", "gauntlet", "brinstar", "red_tower", "spazer",
    "kraid", "norfair", "wave", "ice", "wrecked_ship", "maridia", "tourian",
    "guides", "room_ids", "rooms", "tas_rooms",
})
_KPDR_PREFIX = "super_metroid.routes.kpdr."
_ROOMS_PREFIX = "super_metroid.routes.rooms."


class _RoomsRedirectLoader(importlib.abc.Loader):
    def __init__(self, target: str) -> None:
        self._target = target

    def create_module(self, spec: importlib.machinery.ModuleSpec) -> Any:
        mod = importlib.import_module(self._target)
        sys.modules[spec.name] = mod
        return mod

    def exec_module(self, module: Any) -> None:
        return None


class _RoomsRedirectFinder(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname: str, path: Any = None, target: Any = None) -> Any:
        if not fullname.startswith(_KPDR_PREFIX):
            return None
        rest = fullname[len(_KPDR_PREFIX):]
        if rest.split(".", 1)[0] not in _MOVED_TO_ROOMS:
            return None
        target_name = _ROOMS_PREFIX + rest
        target_spec = importlib.util.find_spec(target_name)
        if target_spec is None:
            return None
        return importlib.machinery.ModuleSpec(
            fullname,
            _RoomsRedirectLoader(target_name),
            is_package=target_spec.submodule_search_locations is not None,
        )


if not any(isinstance(f, _RoomsRedirectFinder) for f in sys.meta_path):
    sys.meta_path.insert(0, _RoomsRedirectFinder())

__all__ = [
    "ITEM_HI_JUMP",
    "KPDR_SEGMENTS",
    "MORPH_POSES",
    "MorphBombRollPhase",
    "PowerBombEvidence",
    "ROOM_BABY_KRAID",
    "ROOM_BAT",
    "ROOM_BELOW_SPAZER",
    "ROOM_BIG_PINK",
    "ROOM_BUSINESS",
    "ROOM_EAST_TUNNEL",
    "ROOM_FARMING",
    "ROOM_GHZ",
    "ROOM_GLASS",
    "ROOM_HJ",
    "ROOM_HJ_SHAFT",
    "ROOM_KRAID",
    "ROOM_KRAID_EYE",
    "ROOM_NOOB",
    "ROOM_PINK_PB",
    "ROOM_RED_TOWER",
    "ROOM_SUPER",
    "ROOM_VARIA",
    "ROOM_WAREHOUSE",
    "ROOM_WAREHOUSE_KIHUNTER",
    "ROOM_WEST_TUNNEL",
    "ROOM_ZEELA",
    "SuperCollectEvidence",
    "bomb_roll_left_safe",
    "ensure_morph",
    "get_segment",
    "is_morph",
    "wait_until",
]

# export_name -> (module, attr)
_EXPORTS: dict[str, tuple[str, str]] = {
    "ITEM_HI_JUMP": ("super_metroid.routes.rooms.rooms", "ITEM_HI_JUMP"),
    "KPDR_SEGMENTS": ("super_metroid.routes.kpdr.registry", "KPDR_SEGMENTS"),
    "MORPH_POSES": ("super_metroid.routes.controller_common", "MORPH_POSES"),
    "MorphBombRollPhase": ("super_metroid.routes.rooms.brinstar.morph_bomb_roll", "MorphBombRollPhase"),
    "PowerBombEvidence": ("super_metroid.routes.rooms.rooms", "PowerBombEvidence"),
    "ROOM_BABY_KRAID": ("super_metroid.routes.rooms.rooms", "ROOM_BABY_KRAID"),
    "ROOM_BAT": ("super_metroid.routes.rooms.rooms", "ROOM_BAT"),
    "ROOM_BELOW_SPAZER": ("super_metroid.routes.rooms.rooms", "ROOM_BELOW_SPAZER"),
    "ROOM_BIG_PINK": ("super_metroid.routes.rooms.rooms", "ROOM_BIG_PINK"),
    "ROOM_BUSINESS": ("super_metroid.routes.rooms.rooms", "ROOM_BUSINESS"),
    "ROOM_EAST_TUNNEL": ("super_metroid.routes.rooms.rooms", "ROOM_EAST_TUNNEL"),
    "ROOM_FARMING": ("super_metroid.routes.rooms.rooms", "ROOM_FARMING"),
    "ROOM_GHZ": ("super_metroid.routes.rooms.rooms", "ROOM_GHZ"),
    "ROOM_GLASS": ("super_metroid.routes.rooms.rooms", "ROOM_GLASS"),
    "ROOM_HJ": ("super_metroid.routes.rooms.rooms", "ROOM_HJ"),
    "ROOM_HJ_SHAFT": ("super_metroid.routes.rooms.rooms", "ROOM_HJ_SHAFT"),
    "ROOM_KRAID": ("super_metroid.routes.rooms.rooms", "ROOM_KRAID"),
    "ROOM_KRAID_EYE": ("super_metroid.routes.rooms.rooms", "ROOM_KRAID_EYE"),
    "ROOM_NOOB": ("super_metroid.routes.rooms.rooms", "ROOM_NOOB"),
    "ROOM_PINK_PB": ("super_metroid.routes.rooms.rooms", "ROOM_PINK_PB"),
    "ROOM_RED_TOWER": ("super_metroid.routes.rooms.rooms", "ROOM_RED_TOWER"),
    "ROOM_SUPER": ("super_metroid.routes.rooms.rooms", "ROOM_SUPER"),
    "ROOM_VARIA": ("super_metroid.routes.rooms.rooms", "ROOM_VARIA"),
    "ROOM_WAREHOUSE": ("super_metroid.routes.rooms.rooms", "ROOM_WAREHOUSE"),
    "ROOM_WAREHOUSE_KIHUNTER": ("super_metroid.routes.rooms.rooms", "ROOM_WAREHOUSE_KIHUNTER"),
    "ROOM_WEST_TUNNEL": ("super_metroid.routes.rooms.rooms", "ROOM_WEST_TUNNEL"),
    "ROOM_ZEELA": ("super_metroid.routes.rooms.rooms", "ROOM_ZEELA"),
    "SuperCollectEvidence": ("super_metroid.routes.rooms.rooms", "SuperCollectEvidence"),
    "bomb_roll_left_safe": ("super_metroid.routes.rooms.brinstar.morph_bomb_roll", "bomb_roll_left_safe"),
    "ensure_morph": ("super_metroid.routes.controller_common", "ensure_morph"),
    "get_segment": ("super_metroid.routes.kpdr.registry", "get_segment"),
    "is_morph": ("super_metroid.routes.controller_common", "is_morph"),
    "wait_until": ("super_metroid.routes.controller_common", "wait_until"),
}


def __getattr__(name: str) -> Any:
    try:
        module_name, attr = _EXPORTS[name]
    except KeyError as exc:
        raise AttributeError(
            f"module {__name__!r} has no attribute {name!r}"
        ) from exc
    import importlib

    module = importlib.import_module(module_name)
    value = getattr(module, attr)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
