"""Online blind world-graph discovery, FrontierBlocker tracking & backtracking explorer.

Builds the Map Rando room/door graph incrementally from live emulator observations
with zero spoiler peeking, exports the discovered graph to
:mod:`retro_harness.adventure.planner`, and selects next exploration / item /
backtracking / boss goals while avoiding softlocks.
"""

from __future__ import annotations

from collections import Counter, defaultdict, deque
from collections.abc import Iterable
from dataclasses import dataclass
from heapq import heappop, heappush
import math
from typing import Any, Mapping, Protocol

from retro_harness.adventure.graph import GraphEdge
from retro_harness.adventure.planner import (
    PlanBudget,
    PlanRequest,
    PlanResult,
    plan as adventure_plan,
)
from retro_harness.adventure.progression import (
    AllOf,
    AnyOf,
    CapabilityId,
    FALSE_REQUIREMENT,
    Has,
    Requirement,
    TRUE_REQUIREMENT,
)

# Canonical SNES boss room IDs -> Map Rando objective flags.
BOSS_ROOM_FLAGS: dict[int, str] = {
    0xA59F: "f_DefeatedKraid",
    0xCD13: "f_DefeatedPhantoon",
    0xDA60: "f_DefeatedDraygon",
    0xB32E: "f_DefeatedRidley",
}
ROOM_LANDING_SITE = 0x91F8
SHIP_NODE_ID = 5
ROOM_MOTHER_BRAIN = 0xDD58
FLAG_MOTHER_BRAIN = "f_DefeatedMotherBrain"
_MOTHER_BRAIN_DEFEATED_FLAGS: frozenset[str] = frozenset({FLAG_MOTHER_BRAIN, "f_BeatSuperMetroid"})
_DOOR_NODE_TYPES: frozenset[str] = frozenset({"door", "exit", "entrance"})
BASIC_HEAT_MARGIN_HP = 25

CROSS_DOOR_COST = 1.2
LOCAL_ROOM_BONUS = 0.25
CRITICAL_ENERGY_THRESHOLD = 30
REFILL_SUB_TYPES: frozenset[str] = frozenset({"energy", "missile", "ship"})

KEY_MOVEMENT_ITEMS: frozenset[str] = frozenset(
    {
        "SpaceJump",
        "HiJump",
        "Morph",
        "Bombs",
        "SpeedBooster",
        "Gravity",
        "Grapple",
    }
)
_KEY_MOVEMENT_CAPS: frozenset[str] = frozenset(
    {
        "sm:space_jump",
        "sm:hi_jump",
        "sm:morph",
        "sm:bombs",
        "sm:speed_booster",
        "sm:gravity",
        "sm:grapple",
    }
)
_AMMO_BEAM_UNLOCK_CAPS: frozenset[str] = frozenset(
    {
        "sm:missiles",
        "sm:supers",
        "sm:power_bombs",
        "sm:charge",
        "sm:ice",
        "sm:wave",
        "sm:spazer",
        "sm:plasma",
    }
)
_CAP_DISPLAY_NAMES: dict[str, str] = {
    "sm:morph": "Morph",
    "sm:bombs": "Bombs",
    "sm:missiles": "Missile",
    "sm:supers": "Super",
    "sm:super_missiles": "Super",
    "sm:power_bombs": "PowerBomb",
    "sm:charge": "Charge",
    "sm:ice": "Ice",
    "sm:wave": "Wave",
    "sm:spazer": "Spazer",
    "sm:plasma": "Plasma",
    "sm:varia": "Varia",
    "sm:gravity": "Gravity",
    "sm:hi_jump": "HiJump",
    "sm:space_jump": "SpaceJump",
    "sm:speed_booster": "SpeedBooster",
    "sm:screw_attack": "ScrewAttack",
    "sm:spring_ball": "SpringBall",
    "sm:grapple": "Grapple",
    "sm:xray": "XRayScope",
    "sm:etank": "ETank",
    "sm:reserve_tank": "ReserveTank",
    "sm:gray_door_unlocked": "GrayDoor",
    "sm:wall": "Wall",
}

DEFAULT_OBJECTIVES: tuple[str, ...] = (
    "f_DefeatedKraid",
    "f_DefeatedPhantoon",
    "f_DefeatedDraygon",
    "f_DefeatedRidley",
)

# Map Rando PascalCase & common aliases -> canonical capability name under `sm:`.
_ITEM_CAPABILITY_ALIASES: dict[str, str] = {
    "morph": "morph",
    "morphball": "morph",
    "morph_ball": "morph",
    "bombs": "bombs",
    "bomb": "bombs",
    "missile": "missiles",
    "missiles": "missiles",
    "super": "supers",
    "supers": "supers",
    "supermissile": "supers",
    "super_missile": "supers",
    "super_missiles": "supers",
    "powerbomb": "power_bombs",
    "powerbombs": "power_bombs",
    "power_bomb": "power_bombs",
    "power_bombs": "power_bombs",
    "charge": "charge",
    "chargebeam": "charge",
    "charge_beam": "charge",
    "ice": "ice",
    "icebeam": "ice",
    "ice_beam": "ice",
    "wave": "wave",
    "wavebeam": "wave",
    "wave_beam": "wave",
    "spazer": "spazer",
    "spazerbeam": "spazer",
    "spazer_beam": "spazer",
    "plasma": "plasma",
    "plasmabeam": "plasma",
    "plasma_beam": "plasma",
    "varia": "varia",
    "variasuit": "varia",
    "varia_suit": "varia",
    "gravity": "gravity",
    "gravitysuit": "gravity",
    "gravity_suit": "gravity",
    "hijump": "hi_jump",
    "hi_jump": "hi_jump",
    "high_jump": "hi_jump",
    "spacejump": "space_jump",
    "space_jump": "space_jump",
    "speedbooster": "speed_booster",
    "speed_booster": "speed_booster",
    "screwattack": "screw_attack",
    "screw_attack": "screw_attack",
    "springball": "spring_ball",
    "spring_ball": "spring_ball",
    "grapple": "grapple",
    "grapplebeam": "grapple",
    "grapple_beam": "grapple",
    "xray": "xray",
    "xrayscope": "xray",
    "x_ray": "xray",
    "x_ray_scope": "xray",
    "etank": "etank",
    "e_tank": "etank",
    "energytank": "etank",
    "reservetank": "reserve_tank",
    "reserve_tank": "reserve_tank",
}

_DOOR_LOCK_ALIASES: dict[str, str] = {
    "": "blue",
    "open": "blue",
    "opened": "blue",
    "blue": "blue",
    "red": "red",
    "missile": "red",
    "green": "green",
    "super": "green",
    "yellow": "yellow",
    "powerbomb": "yellow",
    "power_bomb": "yellow",
    "gray": "gray",
    "grey": "gray",
    "charge": "charge",
    "ice": "ice",
    "wave": "wave",
    "spazer": "spazer",
    "plasma": "plasma",
    "wall": "wall",
    "closed": "wall",
    "gadora": "gadora",
    "eye": "gadora",
}


class InventorySnapshotLike(Protocol):
    """Structural contract for ``super_metroid.maprando.logic.InventorySnapshot``."""

    items: frozenset[str]
    flags: frozenset[str]
    energy: int
    max_energy: int
    reserve_energy: int
    missiles: int
    max_missiles: int
    supers: int
    max_supers: int
    power_bombs: int
    max_power_bombs: int

    def with_item(self, name: str) -> Any: ...
    def with_flag(self, flag: str) -> Any: ...
    def to_capabilities(self) -> frozenset[str]: ...
    @property
    def effective_energy(self) -> int: ...


class NodeModelLike(Protocol):
    """Structural contract for ``super_metroid.maprando.logic.NodeModel``."""

    node_id: int
    name: str
    node_type: str
    node_sub_type: str
    door_orientation: str | None
    door_ptr: int | None
    node_address: int | None
    screen_cells: Any
    vanilla_item: str | None
    locks: Any
    physics: Any


class RoomLogicModelLike(Protocol):
    """Structural contract for ``super_metroid.maprando.logic.RoomLogicModel``."""

    maprando_id: int
    snes_room_id: int
    name: str
    area: str
    subarea: str
    heated: bool
    width_screens: int
    height_screens: int
    nodes: Mapping[int, NodeModelLike]
    strats: Any
    basic_strats: Any
    item_coords_blocks: Any


class NodeReachLike(Protocol):
    """Structural contract for ``super_metroid.maprando.logic.NodeReach``."""

    node_id: int
    can_return: bool
    min_heat_frames: int
    min_ammo: Any
    strat_names: Any
    obstacles_cleared: frozenset[int]


class RoomReachabilityLike(Protocol):
    """Structural contract for ``super_metroid.maprando.logic.RoomReachability``."""

    room_id: int
    entry_node_id: int
    reachable_nodes: Mapping[int, NodeReachLike]
    blocked_nodes: Mapping[int, tuple[str, ...]]


class RoomLogicIndexLike(Protocol):
    """Structural contract for ``super_metroid.maprando.logic.RoomLogicIndex``."""

    def by_snes_room_id(self, room_id: int) -> RoomLogicModelLike | None: ...
    def by_maprando_id(self, mr_id: int) -> RoomLogicModelLike | None: ...
    def reachable_in_room(
        self,
        room_id: int,
        entry_node_id: int,
        inv: Any,
        *,
        door_locks: Mapping[int, str] | None = None,
        cleared_obstacles: frozenset[int] = frozenset(),
    ) -> RoomReachabilityLike: ...


def node_key(room_id: int, node_id: int) -> str:
    """Canonical string node ID for ``retro_harness.adventure.planner`` (``'0x91F8:n4'``)."""
    if room_id < 0 or node_id < 0:
        raise ValueError(f"room_id and node_id must be non-negative, got ({room_id}, {node_id})")
    return f"0x{room_id:04X}:n{node_id}"


def parse_node_key(key: str) -> tuple[int, int]:
    """Parse canonical ``'0x91F8:n4'`` back into ``(room_id, node_id)``."""
    if not isinstance(key, str) or ":n" not in key:
        raise ValueError(f"invalid node key: {key!r}")
    room_part, node_part = key.split(":n", 1)
    if not room_part.startswith(("0x", "0X")) or not node_part.isdigit():
        raise ValueError(f"invalid node key: {key!r}")
    return int(room_part, 16), int(node_part, 10)


def normalize_door_lock(lock_color: str | None) -> str:
    """Normalize a raw door lock name into a canonical lowercase token."""
    if not lock_color:
        return "blue"
    cleaned = lock_color.strip().lower().replace(" ", "_").replace("-", "_")
    return _DOOR_LOCK_ALIASES.get(cleaned, cleaned)


def _normalize_cap_token(token: str) -> str:
    """Normalize an item/capability/flag token into a canonical ``sm:<name>`` string."""
    raw = token.strip()
    if ":" in raw:
        ns, name = raw.split(":", 1)
        ns_clean = ns.strip().lower().replace(" ", "_").replace("-", "_")
        name_clean = name.strip().lower().replace(" ", "_").replace("-", "_")
        if ns_clean == "sm":
            name_clean = _ITEM_CAPABILITY_ALIASES.get(name_clean, name_clean)
        return f"{ns_clean}:{name_clean}"
    cleaned = raw.lower().replace(" ", "_").replace("-", "_")
    canonical = _ITEM_CAPABILITY_ALIASES.get(cleaned, cleaned)
    return f"sm:{canonical}"


def _inventory_capabilities(inv: InventorySnapshotLike) -> frozenset[str]:
    """Collect qualified ``sm:...`` capabilities from ``InventorySnapshot``."""
    caps: set[str] = set()
    to_caps = getattr(inv, "to_capabilities", None)
    if callable(to_caps):
        for token in to_caps():
            if isinstance(token, str) and token.strip():
                caps.add(_normalize_cap_token(token))
    for item in getattr(inv, "items", ()):
        if isinstance(item, str) and item.strip():
            caps.add(_normalize_cap_token(item))
    for flag in getattr(inv, "flags", ()):
        if isinstance(flag, str) and flag.strip():
            caps.add(_normalize_cap_token(flag))

    missiles = getattr(inv, "missiles", 0)
    max_missiles = getattr(inv, "max_missiles", 0)
    if missiles > 0:
        caps.add("sm:missiles")
    elif max_missiles > 0:
        caps.discard("sm:missiles")

    supers = getattr(inv, "supers", 0)
    max_supers = getattr(inv, "max_supers", 0)
    if supers > 0:
        caps.add("sm:supers")
    elif max_supers > 0:
        caps.discard("sm:supers")

    power_bombs = getattr(inv, "power_bombs", 0)
    max_power_bombs = getattr(inv, "max_power_bombs", 0)
    if power_bombs > 0:
        caps.add("sm:power_bombs")
    elif max_power_bombs > 0:
        caps.discard("sm:power_bombs")

    return frozenset(caps)


def door_lock_requirement(lock_color: str) -> Requirement:
    """Return the monotonic ``Requirement`` needed to unlock ``lock_color``."""
    lock = normalize_door_lock(lock_color)
    if lock == "blue":
        return TRUE_REQUIREMENT
    if lock in ("red", "gadora"):
        return AnyOf(Has("sm:missiles"), Has("sm:supers"))
    if lock == "green":
        return Has("sm:supers")
    if lock == "yellow":
        return AllOf(Has("sm:morph"), Has("sm:power_bombs"))
    if lock in ("charge", "ice", "wave", "spazer", "plasma"):
        return Has(f"sm:{lock}")
    if lock == "gray":
        return Has("sm:gray_door_unlocked")
    if lock == "wall":
        return FALSE_REQUIREMENT
    return Has(f"sm:door_{lock}")


def can_open_door_lock(
    lock_color: str,
    inv: InventorySnapshotLike,
) -> tuple[bool, tuple[str, ...]]:
    """Return ``(openable, missing_requirements)`` for ``lock_color`` under ``inv``."""
    lock = normalize_door_lock(lock_color)
    if lock == "blue":
        return True, ()
    if lock == "wall":
        return False, ("sm:wall",)
    if lock == "gray":
        return False, ("sm:gray_door_unlocked",)

    caps = _inventory_capabilities(inv)
    if lock == "red":
        if "sm:missiles" in caps or "sm:supers" in caps:
            return True, ()
        return False, ("sm:missiles",)
    if lock == "gadora":
        missiles = getattr(inv, "missiles", 0)
        max_missiles = getattr(inv, "max_missiles", 0)
        if "sm:supers" in caps:
            return True, ()
        if missiles >= 3 or (max_missiles == 0 and "sm:missiles" in caps):
            return True, ()
        return False, ("sm:missiles",)
    if lock == "green":
        if "sm:supers" in caps:
            return True, ()
        return False, ("sm:supers",)
    if lock == "yellow":
        missing: list[str] = []
        if "sm:morph" not in caps:
            missing.append("sm:morph")
        if "sm:power_bombs" not in caps:
            missing.append("sm:power_bombs")
        if not missing:
            return True, ()
        return False, tuple(missing)
    if lock in ("charge", "ice", "wave", "spazer", "plasma"):
        cap = f"sm:{lock}"
        if cap in caps:
            return True, ()
        return False, (cap,)

    cap = f"sm:door_{lock}"
    if cap in caps:
        return True, ()
    return False, (cap,)


def _missing_to_requirement(
    missing: tuple[str, ...],
    current_caps: frozenset[str],
) -> Requirement:
    """Encode missing room-logic requirements as an unsatisfied ``Requirement``."""
    req_caps: list[Requirement] = []
    for token in missing:
        if not token:
            continue
        cap = _normalize_cap_token(token)
        try:
            cap_id = CapabilityId.parse(cap)
        except ValueError:
            continue
        if cap not in current_caps:
            req_caps.append(Has(cap_id))
    if not req_caps:
        return Has("sm:logic_blocked")
    if len(req_caps) == 1:
        return req_caps[0]
    return AllOf(req_caps)


def _is_traversable_door_node(node: NodeModelLike) -> bool:
    ntype = str(getattr(node, "node_type", "")).lower()
    sub = str(getattr(node, "node_sub_type", "")).lower()
    return ntype in ("door", "exit") and sub not in ("closed", "closedwall")


def _is_item_node(node: NodeModelLike) -> bool:
    return str(getattr(node, "node_type", "")).lower() == "item"


def _is_boss_node(node: NodeModelLike) -> bool:
    ntype = str(getattr(node, "node_type", "")).lower()
    sub = str(getattr(node, "node_sub_type", "")).lower()
    return ntype in ("boss", "event") and ("boss" in sub or ntype == "boss")


def _is_utility_node(node: NodeModelLike) -> bool:
    return str(getattr(node, "node_type", "")).lower() == "utility"


def _node_sub_type_for(
    room_id: int,
    node_id: int,
    node: NodeModelLike | None,
    *,
    live_lock: str | None = None,
) -> str:
    """Return canonical ``node_sub_type`` metadata for a ``GoalStep``."""
    if (room_id, node_id) == (ROOM_LANDING_SITE, SHIP_NODE_ID):
        return "ship"
    sub = str(getattr(node, "node_sub_type", "") or "").strip().lower() if node is not None else ""
    if sub == "elevator":
        return "elevator"
    if live_lock == "gray":
        return "gray"
    return sub


def _refill_kind_for(
    room_id: int,
    node_id: int,
    node: NodeModelLike | None,
) -> str | None:
    """Return refill kind (``'energy'`` | ``'missile'`` | ``'ship'``) if node refills Samus."""
    if (room_id, node_id) == (ROOM_LANDING_SITE, SHIP_NODE_ID):
        return "ship"
    if node is not None and _is_utility_node(node):
        sub = str(getattr(node, "node_sub_type", "") or "").strip().lower()
        if sub in REFILL_SUB_TYPES:
            return sub
    return None


def _canonical_blocker_label(token: str) -> str:
    """Map a raw or ``sm:...`` blocker token to a canonical PascalCase display label."""
    raw = str(token).strip()
    if not raw:
        return ""
    cap = _normalize_cap_token(raw)
    if cap in _CAP_DISPLAY_NAMES:
        return _CAP_DISPLAY_NAMES[cap]
    return raw.split(":", 1)[1] if ":" in raw else raw


def _ammo_cost(min_ammo: Any) -> int:
    if isinstance(min_ammo, Mapping):
        return sum(int(v) for v in min_ammo.values() if isinstance(v, (int, float)) and v > 0)
    if isinstance(min_ammo, (int, float)) and min_ammo > 0:
        return int(min_ammo)
    return 0


def _ammo_breakdown(min_ammo: Any) -> tuple[int, int, int]:
    if isinstance(min_ammo, Mapping):
        return (
            max(0, int(min_ammo.get("Missile", 0) or 0)),
            max(0, int(min_ammo.get("Super", 0) or 0)),
            max(0, int(min_ammo.get("PowerBomb", 0) or 0)),
        )
    return (0, 0, 0)


def _available_ammo(inv: InventorySnapshotLike, ammo_type: str) -> int:
    avail_fn = getattr(inv, "available_ammo", None)
    if callable(avail_fn):
        return int(avail_fn(ammo_type))
    items = getattr(inv, "items", frozenset())
    if ammo_type == "Missile":
        mx = int(getattr(inv, "max_missiles", 0))
        cur = int(getattr(inv, "missiles", 0))
        return cur if mx > 0 else (5 if "Missile" in items else cur)
    if ammo_type == "Super":
        mx = int(getattr(inv, "max_supers", 0))
        cur = int(getattr(inv, "supers", 0))
        return cur if mx > 0 else (5 if "Super" in items else cur)
    if ammo_type == "PowerBomb":
        mx = int(getattr(inv, "max_power_bombs", 0))
        cur = int(getattr(inv, "power_bombs", 0))
        return cur if mx > 0 else (5 if "PowerBomb" in items else cur)
    return 0


def _energy_route_ok(
    effective_energy: int,
    *,
    has_varia: bool,
    heat_frames: int,
    energy_damage: int,
) -> bool:
    if heat_frames <= 0 and energy_damage <= 0:
        return True
    heat_hp = 0 if (heat_frames <= 0 or has_varia) else math.ceil(heat_frames * 0.25)
    margin = BASIC_HEAT_MARGIN_HP if (heat_frames > 0 and not has_varia) else 0
    return effective_energy >= heat_hp + energy_damage + margin + 1


@dataclass(frozen=True, slots=True)
class GoalStep:
    """One executable step along an ``ExplorationPlan``."""

    room_id: int
    from_node: int
    to_node: int
    kind: str  # "intra_item" | "intra_door" | "intra_waypoint" | "cross_door" | "boss" | "utility" | "intra_refill"
    target_room: int | None = None
    target_node: int | None = None
    strat_names: tuple[str, ...] = ()
    node_sub_type: str = ""


@dataclass(frozen=True, slots=True)
class ExplorationPlan:
    """Ranked exploration / item / backtracking / boss plan from current pose."""

    goal_kind: str  # "item" | "door" | "boss" | "utility"
    target_room: int
    target_node: int
    steps: tuple[GoalStep, ...]
    cost: float
    reason: str
    can_return: bool


class BlindWorldGraph:
    """Online discovered Map Rando world graph with zero spoiler knowledge."""

    def __init__(
        self,
        logic: RoomLogicIndexLike,
        *,
        objectives: tuple[str, ...] = DEFAULT_OBJECTIVES,
    ) -> None:
        self.logic = logic
        self.objectives: tuple[str, ...] = tuple(objectives)
        self.visited_rooms: set[int] = set()
        self.door_links: dict[tuple[int, int], tuple[int, int]] = {}
        self.one_way_links: set[tuple[int, int]] = set()
        self.door_locks: dict[tuple[int, int], str] = {}
        self.opened_doors: set[tuple[int, int]] = set()
        self._opened_from_this_side: set[tuple[int, int]] = set()
        self.collected_items: set[tuple[int, int]] = set()
        self.seen_items: dict[tuple[int, int], str] = {}
        self.failed_attempts: dict[tuple[int, int, int], int] = {}
        self.room_fail_counts: dict[int, int] = {}
        self.blockers: dict[tuple[int, int], tuple[str, ...]] = {}
        self.known_refills: dict[tuple[int, int], str] = {}
        self._refill_used_since_move: set[tuple[int, int]] = set()
        self._visited_entries: dict[int, set[int]] = defaultdict(set)
        self._start_room: int | None = None
        self._start_node: int | None = None

    # ------------------------------------------------------------------
    # Online observation APIs
    # ------------------------------------------------------------------

    def _record_room_refills(self, room_id: int) -> None:
        room = self.logic.by_snes_room_id(room_id)
        if room is None:
            return
        for node_id, node in room.nodes.items():
            rkind = _refill_kind_for(room_id, node_id, node)
            if rkind is not None:
                self.known_refills[(room_id, node_id)] = rkind

    def observe_room(
        self,
        room_id: int,
        entry_node_id: int,
        *,
        door_locks: Mapping[int, str] | None = None,
        visible_items: Mapping[int, str] | None = None,
    ) -> None:
        """Register a visited room and update live PLM door locks and items."""
        if self._start_room is None:
            self._start_room = room_id
            self._start_node = entry_node_id
        self.visited_rooms.add(room_id)
        self._visited_entries[room_id].add(entry_node_id)
        self._record_room_refills(room_id)
        if (room_id, entry_node_id) not in self._refill_used_since_move:
            self._refill_used_since_move.clear()
        if door_locks:
            for node_id, raw_color in door_locks.items():
                color = normalize_door_lock(raw_color)
                key = (room_id, int(node_id))
                if color in ("gray", "wall"):
                    self.opened_doors.discard(key)
                    self._opened_from_this_side.discard(key)
                    self.door_locks[key] = color
                elif color != "blue" and key not in self._opened_from_this_side:
                    self.opened_doors.discard(key)
                    self.door_locks[key] = color
                elif key in self.opened_doors:
                    self.door_locks[key] = "blue"
                else:
                    self.door_locks[key] = color
                    if color == "blue":
                        self.blockers.pop(key, None)
                        for src_k, dst_k in list(self.door_links.items()):
                            if dst_k == key and src_k in self.one_way_links:
                                self.one_way_links.discard(src_k)
                                self.door_links.setdefault(key, src_k)
        if visible_items:
            for node_id, item_name in visible_items.items():
                self.seen_items[(room_id, int(node_id))] = str(item_name)

    def observe_transition(
        self,
        src_room: int,
        src_node: int,
        dst_room: int,
        dst_node: int,
        *,
        bidirectional: bool = True,
        one_way: bool = False,
    ) -> None:
        """Record a discovered inter-room door transition."""
        is_one_way = one_way or not bidirectional
        src = (src_room, src_node)
        dst = (dst_room, dst_node)

        if self._start_room is None:
            self._start_room = src_room
            self._start_node = src_node
        self.visited_rooms.add(src_room)
        self.visited_rooms.add(dst_room)
        self._visited_entries[src_room].add(src_node)
        self._visited_entries[dst_room].add(dst_node)
        self._record_room_refills(src_room)
        self._record_room_refills(dst_room)
        self._refill_used_since_move.clear()

        self.door_links[src] = dst
        self.opened_doors.add(src)
        self._opened_from_this_side.add(src)
        self.door_locks[src] = "blue"
        self.blockers.pop(src, None)

        if is_one_way:
            self.one_way_links.add(src)
        else:
            self.one_way_links.discard(src)
            self.door_links[dst] = src
            dst_lock = self.door_locks.get(dst)
            if dst_lock is None or dst_lock == "blue" or dst in self._opened_from_this_side:
                self.opened_doors.add(dst)
                self.door_locks[dst] = "blue"
                self.blockers.pop(dst, None)

    def observe_item_collected(
        self,
        room_id: int,
        item_node_id: int,
        item_name: str | None = None,
    ) -> None:
        """Mark an item location as collected."""
        key = (room_id, item_node_id)
        self.visited_rooms.add(room_id)
        self.collected_items.add(key)
        self._refill_used_since_move.clear()
        if item_name is not None:
            self.seen_items[key] = str(item_name)
        self.blockers.pop(key, None)

    def observe_refill_used(self, room_id: int, node_id: int) -> None:
        """Record that Samus just used a refill station to prevent refill loops."""
        self._refill_used_since_move.add((room_id, node_id))

    def observe_execution_failure(
        self,
        room_id: int,
        from_node: int,
        to_node: int,
    ) -> int:
        """Increment failure count for an intra-room execution leg."""
        key = (room_id, from_node, to_node)
        self.failed_attempts[key] = self.failed_attempts.get(key, 0) + 1
        self.room_fail_counts[room_id] = self.room_fail_counts.get(room_id, 0) + 1
        return self.failed_attempts[key]

    def retry_failed_edges(
        self,
        *,
        room_id: int | None = None,
        reset_room_counts: bool = False,
    ) -> int:
        """Clear recorded edge failures globally or for a single ``room_id``."""
        if room_id is None:
            cleared = len(self.failed_attempts)
            self.failed_attempts.clear()
            if reset_room_counts:
                self.room_fail_counts.clear()
            return cleared
        keys = [k for k in self.failed_attempts if k[0] == room_id]
        for k in keys:
            del self.failed_attempts[k]
        if reset_room_counts:
            self.room_fail_counts.pop(room_id, None)
        return len(keys)

    def reset_failures_on_inventory_gain(
        self,
        gained_items: Iterable[str] | str | None = None,
    ) -> bool:
        """Clear execution-failure backoff after acquiring a new upgrade.

        When ``gained_items`` is omitted (backward-compatible default) or includes a
        key movement upgrade (``SpaceJump``, ``HiJump``, ``Morph``, ``Bombs``,
        ``SpeedBooster``, ``Gravity``, ``Grapple``), all recorded nav failures and
        per-room failure counts are cleared cleanly.
        """
        if gained_items is None:
            self.failed_attempts.clear()
            self.room_fail_counts.clear()
            return True

        items_iter = (gained_items,) if isinstance(gained_items, str) else tuple(gained_items)
        gained_caps = {_normalize_cap_token(item) for item in items_iter if item and str(item).strip()}
        if not gained_caps:
            return False

        if gained_caps & _KEY_MOVEMENT_CAPS:
            self.failed_attempts.clear()
            self.room_fail_counts.clear()
            return True

        cleared_any = False
        if "sm:varia" in gained_caps:
            for key in list(self.failed_attempts):
                room = self.logic.by_snes_room_id(key[0])
                if room is not None and getattr(room, "heated", False):
                    del self.failed_attempts[key]
                    self.room_fail_counts.pop(key[0], None)
                    cleared_any = True

        if gained_caps & _AMMO_BEAM_UNLOCK_CAPS:
            for key in list(self.failed_attempts):
                r, u, v = key
                if u == v or (r, v) in self.door_locks:
                    lock = self._door_lock_for(r, v)
                    if lock != "blue":
                        del self.failed_attempts[key]
                        cleared_any = True

        return cleared_any

    # ------------------------------------------------------------------
    # Internal door-lock & room-logic helpers
    # ------------------------------------------------------------------

    def _effective_room_locks(self, room_id: int) -> dict[int, str]:
        """Effective door locks for ``room_id`` (already-opened doors become ``'blue'``)."""
        locks: dict[int, str] = {}
        for (r, n), color in self.door_locks.items():
            if r != room_id:
                continue
            locks[n] = "blue" if (r, n) in self.opened_doors else color
        return locks

    def _door_lock_for(self, room_id: int, node_id: int) -> str:
        if (room_id, node_id) in self.opened_doors:
            return "blue"
        return self.door_locks.get((room_id, node_id), "blue")

    def _can_cross_door(
        self,
        room_id: int,
        node_id: int,
        inv: InventorySnapshotLike,
    ) -> tuple[bool, tuple[str, ...]]:
        if (room_id, node_id) in self.opened_doors:
            return True, ()
        return can_open_door_lock(self._door_lock_for(room_id, node_id), inv)

    def _room_entry_candidates(self, room_id: int, room: RoomLogicModelLike) -> list[int]:
        """Nodes in a visited room to expand for intra-room reachability."""
        nodes = set(room.nodes.keys())
        return sorted(nodes)

    # ------------------------------------------------------------------
    # Graph export to retro_harness.adventure.planner
    # ------------------------------------------------------------------

    def build_adventure_edges(
        self,
        inv: InventorySnapshotLike,
        *,
        max_retries: int | None = None,
    ) -> tuple[GraphEdge, ...]:
        """Export discovered intra-room and inter-room edges for ``adventure.planner``."""
        edges: list[GraphEdge] = []
        seen_edge_ids: set[str] = set()
        current_caps = _inventory_capabilities(inv)

        for room_id in sorted(self.visited_rooms):
            room = self.logic.by_snes_room_id(room_id)
            if room is None:
                continue
            room_locks = self._effective_room_locks(room_id)
            for entry_id in self._room_entry_candidates(room_id, room):
                reach = self.logic.reachable_in_room(
                    room_id,
                    entry_id,
                    inv,
                    door_locks=room_locks,
                )
                src_key = node_key(room_id, entry_id)

                for target_id, node_reach in sorted(reach.reachable_nodes.items()):
                    if target_id == entry_id:
                        continue
                    fails = self.failed_attempts.get((room_id, entry_id, target_id), 0)
                    if max_retries is not None and fails >= max_retries:
                        continue
                    dst_key = node_key(room_id, target_id)
                    edge_id = f"intra:{src_key}->{dst_key}"
                    if edge_id in seen_edge_ids:
                        continue
                    seen_edge_ids.add(edge_id)

                    ammo = _ammo_cost(node_reach.min_ammo)
                    cost = (
                        1.0
                        + 0.001 * max(0, int(node_reach.min_heat_frames))
                        + 0.05 * ammo
                        + 2.0 * fails
                    )
                    edges.append(
                        GraphEdge(
                            source_id=src_key,
                            target_id=dst_key,
                            edge_id=edge_id,
                            direction="intra",
                            requires=TRUE_REQUIREMENT,
                            cost=cost,
                            verification="observed",
                            provenance="maprando_room_logic",
                            meta={
                                "kind": "intra",
                                "room_id": room_id,
                                "from_node": entry_id,
                                "to_node": target_id,
                                "can_return": bool(node_reach.can_return),
                                "one_way_risk": not bool(node_reach.can_return),
                                "min_heat_frames": int(node_reach.min_heat_frames),
                                "failed_attempts": fails,
                                "strat_names": list(node_reach.strat_names),
                            },
                        )
                    )

                for blocked_id, missing in sorted(reach.blocked_nodes.items()):
                    if blocked_id == entry_id:
                        continue
                    dst_key = node_key(room_id, blocked_id)
                    edge_id = f"intra:{src_key}->{dst_key}"
                    if edge_id in seen_edge_ids:
                        continue
                    seen_edge_ids.add(edge_id)
                    edges.append(
                        GraphEdge(
                            source_id=src_key,
                            target_id=dst_key,
                            edge_id=edge_id,
                            direction="intra",
                            requires=_missing_to_requirement(tuple(missing), current_caps),
                            cost=1.0,
                            verification="planned",
                            provenance="maprando_room_logic_blocked",
                            meta={
                                "kind": "intra",
                                "room_id": room_id,
                                "from_node": entry_id,
                                "to_node": blocked_id,
                                "blocked": True,
                                "missing": list(missing),
                            },
                        )
                    )

        for (src_room, src_node), (dst_room, dst_node) in sorted(self.door_links.items()):
            src_room_model = self.logic.by_snes_room_id(src_room)
            if src_room_model is not None:
                src_node_model = src_room_model.nodes.get(src_node)
                if src_node_model is None or not _is_traversable_door_node(src_node_model):
                    continue
            cross_fails = self.failed_attempts.get((src_room, src_node, src_node), 0)
            if max_retries is not None and cross_fails >= max_retries:
                continue
            src_key = node_key(src_room, src_node)
            dst_key = node_key(dst_room, dst_node)
            edge_id = f"door:{src_key}->{dst_key}"
            if edge_id in seen_edge_ids:
                continue
            seen_edge_ids.add(edge_id)
            lock = self._door_lock_for(src_room, src_node)
            req = TRUE_REQUIREMENT if (src_room, src_node) in self.opened_doors else door_lock_requirement(lock)
            edges.append(
                GraphEdge(
                    source_id=src_key,
                    target_id=dst_key,
                    edge_id=edge_id,
                    direction="door",
                    requires=req,
                    cost=CROSS_DOOR_COST + 2.0 * cross_fails,
                    verification="observed",
                    provenance="blind_door_transition",
                    meta={
                        "kind": "cross_door",
                        "src_room": src_room,
                        "src_node": src_node,
                        "dst_room": dst_room,
                        "dst_node": dst_node,
                        "lock": lock,
                        "one_way": (src_room, src_node) in self.one_way_links,
                        "failed_attempts": cross_fails,
                    },
                )
            )

        return tuple(edges)

    def plan_route(
        self,
        src_room: int,
        src_node: int,
        dst_room: int,
        dst_node: int,
        inv: InventorySnapshotLike,
        *,
        max_expansions: int = 2000,
    ) -> PlanResult:
        """Plan a route over the discovered graph via ``retro_harness.adventure.planner``."""
        edges = self.build_adventure_edges(inv)
        request = PlanRequest(
            edges,
            node_key(src_room, src_node),
            node_key(dst_room, dst_node),
            capabilities=_inventory_capabilities(inv),
            budget=PlanBudget(max_expansions=max_expansions),
        )
        return adventure_plan(request)

    # ------------------------------------------------------------------
    # Next-goal exploration & backtracking selector
    # ------------------------------------------------------------------

    def _is_boss_room_active(
        self,
        room_id: int,
        inv: InventorySnapshotLike,
        boss_ready_rooms: frozenset[int],
    ) -> bool:
        if room_id not in boss_ready_rooms:
            return False
        flags = getattr(inv, "flags", frozenset())
        if room_id == ROOM_MOTHER_BRAIN:
            all_objectives_done = all(obj in flags for obj in self.objectives)
            return all_objectives_done and not (flags & _MOTHER_BRAIN_DEFEATED_FLAGS)
        known_flag = BOSS_ROOM_FLAGS.get(room_id)
        if known_flag is not None:
            return known_flag not in flags
        return True

    def _compute_safe_return_sets(
        self,
        current_room: int,
        current_node: int,
        inv: InventorySnapshotLike,
        max_retries: int,
        get_reach: Any,
    ) -> tuple[set[tuple[int, int]], set[tuple[int, int]], set[tuple[int, int]]]:
        """Reverse-BFS over verified traversable ``door_links`` back to safe anchors."""
        safe_anchors: set[tuple[int, int]] = set()
        for (r, n), rkind in self.known_refills.items():
            if rkind == "ship" and r in self.visited_rooms:
                safe_anchors.add((r, n))
        if ROOM_LANDING_SITE in self.visited_rooms and not any(
            r == ROOM_LANDING_SITE for r, _ in safe_anchors
        ):
            ls_room = self.logic.by_snes_room_id(ROOM_LANDING_SITE)
            if ls_room is not None and SHIP_NODE_ID in ls_room.nodes:
                safe_anchors.add((ROOM_LANDING_SITE, SHIP_NODE_ID))
            else:
                for n in self._visited_entries.get(ROOM_LANDING_SITE, ()):
                    safe_anchors.add((ROOM_LANDING_SITE, n))
        if not safe_anchors:
            if self._start_room is not None and self._start_node is not None:
                safe_anchors.add((self._start_room, self._start_node))
            else:
                safe_anchors.add((current_room, current_node))

        reverse_links: dict[tuple[int, int], list[tuple[int, int]]] = defaultdict(list)
        incoming_doors: dict[int, set[int]] = defaultdict(set)
        for (sr, sn), (dr, dn) in self.door_links.items():
            incoming_doors[dr].add(dn)
            src_room_model = self.logic.by_snes_room_id(sr)
            if src_room_model is not None:
                src_node_model = src_room_model.nodes.get(sn)
                if src_node_model is None or not _is_traversable_door_node(src_node_model):
                    continue
            if self.failed_attempts.get((sr, sn, sn), 0) >= max_retries:
                continue
            if not self._can_cross_door(sr, sn, inv)[0]:
                continue
            reverse_links[(dr, dn)].append((sr, sn))

        can_reach_safe: set[tuple[int, int]] = set(safe_anchors)
        verified_safe_doors: set[tuple[int, int]] = set()
        queue: deque[tuple[int, int]] = deque(safe_anchors)

        while queue:
            r_b, n_b = queue.popleft()
            for r_a, n_a in reverse_links.get((r_b, n_b), ()):
                verified_safe_doors.add((r_a, n_a))
                if (r_a, n_a) not in can_reach_safe:
                    can_reach_safe.add((r_a, n_a))
                    queue.append((r_a, n_a))

            room_b = self.logic.by_snes_room_id(r_b)
            if room_b is None:
                continue
            if getattr(room_b, "basic_strats", ()):
                cand_nodes = incoming_doors.get(r_b, set())
            else:
                cand_nodes = set(room_b.nodes.keys())
            for u in cand_nodes:
                if (r_b, u) in can_reach_safe:
                    continue
                if self.failed_attempts.get((r_b, u, n_b), 0) >= max_retries:
                    continue
                u_reach = get_reach(r_b, u)
                if u_reach is not None and n_b in u_reach.reachable_nodes:
                    can_reach_safe.add((r_b, u))
                    queue.append((r_b, u))

        return safe_anchors, can_reach_safe, verified_safe_doors

    def choose_next_goal(
        self,
        current_room: int,
        current_node: int,
        inv: InventorySnapshotLike,
        *,
        boss_ready_rooms: frozenset[int] = frozenset(),
        require_safe_return: bool = True,
        max_retries: int = 3,
        low_energy_threshold: int = 40,
        need_ammo_refill: bool = False,
    ) -> ExplorationPlan | None:
        """Select the highest-priority reachable next goal using Dijkstra over discovered rooms.

        Safety tier (ranked BEFORE goal priority):
         0. Proven safe return (returns to actual room entrance along a safe chain, or
            can exit through a door in ``door_links`` with a verified route to a safe room).
         1. Unverified alternate exit (cannot prove return to entry or safe room, but
            has at least one reachable openable exit door).
         2. One-way / no known exit.

        Goal priority within each safety tier:
        -1. Critical survival refills when ``inv.energy <= 30`` and ``< max_energy``.
         0. Uncollected reachable items.
         1. Non-critical energy refills (``<= low_energy_threshold``) or ammo refills
            (``need_ammo_refill=True``), ahead of new doors and bosses.
         2. Unexplored reachable openable doors.
         3. Reachable active boss rooms in ``boss_ready_rooms`` (and Mother Brain
            once all objectives in ``self.objectives`` are defeated and ready).
        """
        if self._start_room is None:
            self._start_room = current_room
            self._start_node = current_node
        self.visited_rooms.add(current_room)
        self._visited_entries[current_room].add(current_node)
        self._record_room_refills(current_room)

        reach_cache: dict[tuple[int, int], RoomReachabilityLike | None] = {}

        def get_reach(room_id: int, entry_node: int) -> RoomReachabilityLike | None:
            key = (room_id, entry_node)
            if key not in reach_cache:
                room = self.logic.by_snes_room_id(room_id)
                if room is None:
                    reach_cache[key] = None
                else:
                    reach_cache[key] = self.logic.reachable_in_room(
                        room_id,
                        entry_node,
                        inv,
                        door_locks=self._effective_room_locks(room_id),
                    )
            return reach_cache[key]

        safe_anchors, can_reach_safe, verified_safe_doors = self._compute_safe_return_sets(
            current_room, current_node, inv, max_retries, get_reach
        )

        has_varia = "Varia" in getattr(inv, "items", frozenset())
        effective_energy = int(
            getattr(
                inv,
                "effective_energy",
                int(getattr(inv, "energy", 99)) + int(getattr(inv, "reserve_energy", 0)),
            )
        )
        avail_m = _available_ammo(inv, "Missile")
        avail_s = _available_ammo(inv, "Super")
        avail_pb = _available_ammo(inv, "PowerBomb")

        # Dijkstra state: (room_id, node_id, room_entry_node, safety_tier)
        # Preserves actual room entrance across intermediate intra-room hops.
        start_state = (current_room, current_node, current_node, 0)
        best_cost: dict[tuple[int, int, int, int], float] = {start_state: 0.0}
        state_resources: dict[tuple[int, int, int, int], tuple[int, int, int, int, int]] = {
            start_state: (0, 0, 0, 0, 0)
        }
        parents: dict[
            tuple[int, int, int, int], tuple[tuple[int, int, int, int], GoalStep]
        ] = {}
        # Heap entries: (cost, safety_tier, room_id, node_id, room_entry_node)
        heap: list[tuple[float, int, int, int, int]] = [
            (0.0, 0, current_room, current_node, current_node)
        ]

        reached_open_nodes: set[tuple[int, int]] = set()
        start_room_model = self.logic.by_snes_room_id(current_room)
        start_node_model = (
            start_room_model.nodes.get(current_node) if start_room_model is not None else None
        )
        if start_node_model is None or not _is_traversable_door_node(start_node_model):
            reached_open_nodes.add((current_room, current_node))
        elif self._can_cross_door(current_room, current_node, inv)[0]:
            reached_open_nodes.add((current_room, current_node))
        observed_blockers: dict[tuple[int, int], tuple[str, ...]] = {}

        def _is_dominated(
            r_id: int,
            n_id: int,
            entry_id: int,
            tier: int,
            cand_cost: float,
            cand_res: tuple[int, int, int, int, int],
        ) -> bool:
            for better_t in range(tier):
                b_state = (r_id, n_id, entry_id, better_t)
                b_cost = best_cost.get(b_state)
                if b_cost is not None and b_cost <= cand_cost:
                    b_res = state_resources.get(b_state)
                    if b_res is None or all(br <= cr for br, cr in zip(b_res, cand_res)):
                        return True
            return False

        while heap:
            cost, tier, room_id, node_id, room_entry_node = heappop(heap)
            state = (room_id, node_id, room_entry_node, tier)
            if cost > best_cost.get(state, float("inf")):
                continue
            cur_heat, cur_dmg, cur_m, cur_s, cur_pb = state_resources[state]

            room = self.logic.by_snes_room_id(room_id)
            has_transitive_room_logic = bool(getattr(room, "basic_strats", ())) if room is not None else False
            # Real RoomLogicIndex.reachable_in_room is already transitively closed across
            # all intra-room strats/junctions from room_entry_node, so we only expand
            # intra-room edges from room_entry_node (preserving actual entrance & avoiding
            # redundant detours). For 1-hop StubRoomLogicIndex (basic_strats == ()), we
            # continue expanding intermediate hops while preserving room_entry_node.
            expand_intra = (node_id == room_entry_node) or (not has_transitive_room_logic)
            reach = get_reach(room_id, node_id) if expand_intra else None

            if reach is not None:
                # Record blocked nodes seen from this reachable entry.
                for blocked_node, missing in reach.blocked_nodes.items():
                    bkey = (room_id, blocked_node)
                    if bkey not in observed_blockers and missing:
                        observed_blockers[bkey] = tuple(missing)

                # Expand reachable intra-room transitions.
                for target_id, node_reach in sorted(reach.reachable_nodes.items()):
                    if target_id == node_id:
                        continue
                    fails = self.failed_attempts.get((room_id, node_id, target_id), 0)
                    entry_fails = self.failed_attempts.get((room_id, room_entry_node, target_id), 0)
                    effective_fails = max(fails, entry_fails)
                    if effective_fails >= max_retries:
                        continue

                    target_node_model = room.nodes.get(target_id) if room is not None else None
                    target_lock: str | None = None
                    # Check if target is a locked door (for blocker tracking).
                    if target_node_model is not None and _is_traversable_door_node(target_node_model):
                        target_lock = self._door_lock_for(room_id, target_id)
                        door_ok, door_missing = self._can_cross_door(room_id, target_id, inv)
                        if not door_ok:
                            observed_blockers[(room_id, target_id)] = door_missing
                        else:
                            reached_open_nodes.add((room_id, target_id))
                    else:
                        reached_open_nodes.add((room_id, target_id))

                    step_heat = max(0, int(getattr(node_reach, "min_heat_frames", 0) or 0))
                    step_dmg = max(0, int(getattr(node_reach, "min_energy_damage", 0) or 0))
                    step_m, step_s, step_pb = _ammo_breakdown(getattr(node_reach, "min_ammo", None))
                    next_heat = cur_heat + step_heat
                    next_dmg = cur_dmg + step_dmg
                    next_m = cur_m + step_m
                    next_s = cur_s + step_s
                    next_pb = cur_pb + step_pb

                    if next_m > avail_m or next_s > avail_s or next_pb > avail_pb:
                        continue
                    if not _energy_route_ok(
                        effective_energy,
                        has_varia=has_varia,
                        heat_frames=next_heat,
                        energy_damage=next_dmg,
                    ):
                        continue

                    ammo = _ammo_cost(node_reach.min_ammo)
                    step_cost = (
                        1.0
                        + 0.001 * step_heat
                        + 0.005 * step_dmg
                        + 0.05 * ammo
                        + 2.0 * effective_fails
                    )
                    next_cost = cost + step_cost

                    # Classify safety tier while preserving room_entry_node.
                    has_explicit_ret = hasattr(node_reach, "return_to_entry")
                    ret_to_hop = (
                        bool(node_reach.return_to_entry)
                        if has_explicit_ret
                        else bool(node_reach.can_return)
                    )
                    ret_exits = tuple(getattr(node_reach, "return_exit_nodes", ()) or ())
                    has_verified_safe = (
                        (room_id, target_id) in safe_anchors
                        or (room_id, target_id) in verified_safe_doors
                        or any((room_id, d) in verified_safe_doors for d in ret_exits)
                    )
                    if (tier == 0 and ret_to_hop) or has_verified_safe:
                        next_tier = 0
                    elif ret_exits or (tier == 1 and ret_to_hop):
                        next_tier = 1
                    else:
                        next_tier = 2

                    next_res = (next_heat, next_dmg, next_m, next_s, next_pb)
                    next_state = (room_id, target_id, room_entry_node, next_tier)
                    if _is_dominated(room_id, target_id, room_entry_node, next_tier, next_cost, next_res):
                        continue
                    if next_cost < best_cost.get(next_state, float("inf")):
                        best_cost[next_state] = next_cost
                        state_resources[next_state] = next_res
                        step_kind = self._intra_step_kind(target_node_model)
                        strat_names = tuple(
                            str(s) for s in (getattr(node_reach, "strat_names", ()) or ())
                        )
                        sub_type = _node_sub_type_for(
                            room_id,
                            target_id,
                            target_node_model,
                            live_lock=target_lock,
                        )
                        parents[next_state] = (
                            state,
                            GoalStep(
                                room_id=room_id,
                                from_node=node_id,
                                to_node=target_id,
                                kind=step_kind,
                                strat_names=strat_names,
                                node_sub_type=sub_type,
                            ),
                        )
                        heappush(
                            heap,
                            (next_cost, next_tier, room_id, target_id, room_entry_node),
                        )

            # Expand discovered inter-room door link from (room_id, node_id).
            src_node_model = room.nodes.get(node_id) if room is not None else None
            can_originate_door = (
                src_node_model is not None and _is_traversable_door_node(src_node_model)
            ) if room is not None else True
            dest = self.door_links.get((room_id, node_id)) if can_originate_door else None
            if dest is not None:
                cross_fails = self.failed_attempts.get((room_id, node_id, node_id), 0)
                if cross_fails >= max_retries:
                    continue
                door_ok, door_missing = self._can_cross_door(room_id, node_id, inv)
                if not door_ok:
                    observed_blockers[(room_id, node_id)] = door_missing
                else:
                    reached_open_nodes.add((room_id, node_id))
                    dst_room, dst_node = dest
                    door_returnable = (
                        (room_id, node_id) not in self.one_way_links
                        and self.door_links.get((dst_room, dst_node)) == (room_id, node_id)
                        and self._can_cross_door(dst_room, dst_node, inv)[0]
                    )
                    next_cost = cost + CROSS_DOOR_COST + 2.0 * cross_fails
                    if (dst_room, dst_node) in can_reach_safe or (tier == 0 and door_returnable):
                        next_tier = 0
                    elif tier <= 1 and door_returnable:
                        next_tier = 1
                    else:
                        next_tier = 2
                    next_res = (cur_heat, cur_dmg, cur_m, cur_s, cur_pb)
                    next_state = (dst_room, dst_node, dst_node, next_tier)
                    if _is_dominated(dst_room, dst_node, dst_node, next_tier, next_cost, next_res):
                        continue
                    if next_cost < best_cost.get(next_state, float("inf")):
                        best_cost[next_state] = next_cost
                        state_resources[next_state] = next_res
                        src_sub_type = _node_sub_type_for(
                            room_id,
                            node_id,
                            src_node_model,
                            live_lock=self._door_lock_for(room_id, node_id),
                        )
                        parents[next_state] = (
                            state,
                            GoalStep(
                                room_id=room_id,
                                from_node=node_id,
                                to_node=node_id,
                                kind="cross_door",
                                target_room=dst_room,
                                target_node=dst_node,
                                node_sub_type=src_sub_type,
                            ),
                        )
                        heappush(
                            heap,
                            (next_cost, next_tier, dst_room, dst_node, dst_node),
                        )
            else:
                # Unexplored door at current node: check lock for blocker tracking.
                if src_node_model is not None and _is_traversable_door_node(src_node_model):
                    door_ok, door_missing = self._can_cross_door(room_id, node_id, inv)
                    if not door_ok:
                        observed_blockers[(room_id, node_id)] = door_missing
                    else:
                        reached_open_nodes.add((room_id, node_id))

        # Update persistent self.blockers: clear newly unlocked/reachable nodes,
        # record still-blocked nodes encountered in reachable rooms.
        for key in reached_open_nodes:
            self.blockers.pop(key, None)
        for key, missing in observed_blockers.items():
            if key not in reached_open_nodes:
                self.blockers[key] = missing

        def reconstruct_steps(state: tuple[int, int, int, int]) -> tuple[GoalStep, ...]:
            steps: list[GoalStep] = []
            cursor = state
            while cursor in parents:
                prev_state, step = parents[cursor]
                steps.append(step)
                cursor = prev_state
            steps.reverse()
            return tuple(steps)

        # Group reached states by (room_id, node_id, safety_tier), keeping cheapest entry variant.
        reached_states_by_node: dict[
            tuple[int, int], dict[int, tuple[float, tuple[int, int, int, int]]]
        ] = defaultdict(dict)
        for state, c in best_cost.items():
            r, n, _entry, t = state
            prev = reached_states_by_node[(r, n)].get(t)
            if prev is None or c < prev[0]:
                reached_states_by_node[(r, n)][t] = (c, state)

        energy = int(getattr(inv, "energy", 99))
        max_energy = int(getattr(inv, "max_energy", 99))
        missiles = int(getattr(inv, "missiles", 0))
        max_missiles = int(getattr(inv, "max_missiles", 0))
        supers = int(getattr(inv, "supers", 0))
        max_supers = int(getattr(inv, "max_supers", 0))
        power_bombs = int(getattr(inv, "power_bombs", 0))
        max_power_bombs = int(getattr(inv, "max_power_bombs", 0))

        needs_energy = energy <= low_energy_threshold and energy < max_energy
        critically_low_energy = energy <= CRITICAL_ENERGY_THRESHOLD and energy < max_energy
        missiles_below = max_missiles > 0 and missiles < max_missiles
        any_ammo_below = (
            missiles_below
            or (max_supers > 0 and supers < max_supers)
            or (max_power_bombs > 0 and power_bombs < max_power_bombs)
        )

        # Collect candidates as (priority_tuple, ExplorationPlan).
        # priority_tuple: (safety_tier, goal_tier, score_cost, room_id, node_id)
        #   safety_tier: 0 = proven safe return, 1 = unverified alternate exit, 2 = one-way
        #   goal_tier:  -1 = critical refill, 0 = item, 1 = non-critical refill,
        #                2 = unexplored door, 3 = boss
        candidates: list[tuple[tuple[int, int, float, int, int], ExplorationPlan]] = []

        for (r, n), variants_by_tier in sorted(reached_states_by_node.items()):
            room = self.logic.by_snes_room_id(r)
            if room is None:
                continue
            node = room.nodes.get(n)
            if node is None:
                continue

            local_bonus = LOCAL_ROOM_BONUS if r == current_room else 0.0
            self_fails = self.failed_attempts.get((r, n, n), 0)

            for safety_tier, (node_cost, state) in sorted(variants_by_tier.items()):
                if require_safe_return and safety_tier != 0:
                    continue
                is_safe = safety_tier == 0
                base_steps = reconstruct_steps(state)

                # Utility Refill / Ship Healing goals.
                rkind = _refill_kind_for(r, n, node)
                if rkind is not None:
                    self.known_refills[(r, n)] = rkind
                    refill_useful = False
                    refill_critical = False
                    if rkind == "ship":
                        if needs_energy or (need_ammo_refill and any_ammo_below):
                            refill_useful = True
                        if critically_low_energy:
                            refill_critical = True
                    elif rkind == "energy":
                        if needs_energy:
                            refill_useful = True
                        if critically_low_energy:
                            refill_critical = True
                    elif rkind == "missile":
                        if need_ammo_refill and missiles_below:
                            refill_useful = True

                    if (
                        refill_useful
                        and (r, n) not in self._refill_used_since_move
                        and self_fails < max_retries
                    ):
                        steps = base_steps
                        if not steps:
                            steps = (
                                GoalStep(
                                    room_id=r,
                                    from_node=n,
                                    to_node=n,
                                    kind="intra_refill",
                                    node_sub_type=rkind,
                                ),
                            )
                        elif steps[-1].room_id == r and steps[-1].kind != "cross_door":
                            last = steps[-1]
                            steps = steps[:-1] + (
                                GoalStep(
                                    room_id=last.room_id,
                                    from_node=last.from_node,
                                    to_node=last.to_node,
                                    kind="intra_refill",
                                    strat_names=last.strat_names,
                                    node_sub_type=rkind,
                                ),
                            )
                        else:
                            steps = steps + (
                                GoalStep(
                                    room_id=r,
                                    from_node=n,
                                    to_node=n,
                                    kind="intra_refill",
                                    node_sub_type=rkind,
                                ),
                            )
                        refill_tier = -1 if refill_critical else 1
                        total_cost = node_cost + 2.0 * self_fails
                        score_cost = max(0.0, total_cost - local_bonus)
                        plan_obj = ExplorationPlan(
                            goal_kind="utility",
                            target_room=r,
                            target_node=n,
                            steps=steps,
                            cost=total_cost,
                            reason=f"refill {rkind} at {node.name} in {room.name} ({node_key(r, n)})",
                            can_return=is_safe,
                        )
                        candidates.append(((safety_tier, refill_tier, score_cost, r, n), plan_obj))

                # Tier 0: Uncollected reachable items.
                if (
                    _is_item_node(node)
                    and (r, n) not in self.collected_items
                    and self_fails < max_retries
                ):
                    item_sub_type = _node_sub_type_for(r, n, node)
                    steps = base_steps
                    if not steps:
                        steps = (
                            GoalStep(
                                room_id=r,
                                from_node=n,
                                to_node=n,
                                kind="intra_item",
                                node_sub_type=item_sub_type,
                            ),
                        )
                    elif steps[-1].kind != "intra_item":
                        last = steps[-1]
                        steps = steps[:-1] + (
                            GoalStep(
                                room_id=last.room_id,
                                from_node=last.from_node,
                                to_node=last.to_node,
                                kind="intra_item",
                                strat_names=last.strat_names,
                                node_sub_type=item_sub_type,
                            ),
                        )
                    item_label = self.seen_items.get((r, n)) or node.vanilla_item or node.name
                    total_cost = node_cost + 2.0 * self_fails
                    score_cost = max(0.0, total_cost - local_bonus)
                    plan_obj = ExplorationPlan(
                        goal_kind="item",
                        target_room=r,
                        target_node=n,
                        steps=steps,
                        cost=total_cost,
                        reason=f"collect item {item_label} in {room.name} ({node_key(r, n)})",
                        can_return=is_safe,
                    )
                    candidates.append(((safety_tier, 0, score_cost, r, n), plan_obj))

                # Tier 2: Unexplored reachable openable doors.
                if _is_traversable_door_node(node) and (r, n) not in self.door_links:
                    door_ok, _ = self._can_cross_door(r, n, inv)
                    if door_ok and self_fails < max_retries:
                        lock_label = self._door_lock_for(r, n)
                        door_sub_type = _node_sub_type_for(r, n, node, live_lock=lock_label)
                        cross_step = GoalStep(
                            room_id=r,
                            from_node=n,
                            to_node=n,
                            kind="cross_door",
                            target_room=None,
                            target_node=None,
                            node_sub_type=door_sub_type,
                        )
                        steps = base_steps + (cross_step,)
                        total_cost = node_cost + CROSS_DOOR_COST + 2.0 * self_fails
                        score_cost = max(0.0, total_cost - local_bonus)
                        plan_obj = ExplorationPlan(
                            goal_kind="door",
                            target_room=r,
                            target_node=n,
                            steps=steps,
                            cost=total_cost,
                            reason=f"explore {lock_label} door {node.name} in {room.name} ({node_key(r, n)})",
                            can_return=is_safe,
                        )
                        candidates.append(((safety_tier, 2, score_cost, r, n), plan_obj))

                # Tier 3: Reachable active boss rooms.
                if self._is_boss_room_active(r, inv, boss_ready_rooms) and self_fails < max_retries:
                    room_has_boss_node = any(_is_boss_node(nd) for nd in room.nodes.values())
                    if (room_has_boss_node and _is_boss_node(node)) or (not room_has_boss_node):
                        boss_sub_type = _node_sub_type_for(r, n, node)
                        steps = base_steps
                        if not steps:
                            steps = (
                                GoalStep(
                                    room_id=r,
                                    from_node=n,
                                    to_node=n,
                                    kind="boss",
                                    node_sub_type=boss_sub_type,
                                ),
                            )
                        elif steps[-1].room_id == r and steps[-1].kind != "cross_door":
                            last = steps[-1]
                            steps = steps[:-1] + (
                                GoalStep(
                                    room_id=last.room_id,
                                    from_node=last.from_node,
                                    to_node=last.to_node,
                                    kind="boss",
                                    strat_names=last.strat_names,
                                    node_sub_type=boss_sub_type,
                                ),
                            )
                        else:
                            steps = steps + (
                                GoalStep(
                                    room_id=r,
                                    from_node=n,
                                    to_node=n,
                                    kind="boss",
                                    node_sub_type=boss_sub_type,
                                ),
                            )
                        total_cost = node_cost + 2.0 * self_fails
                        score_cost = max(0.0, total_cost - local_bonus)
                        plan_obj = ExplorationPlan(
                            goal_kind="boss",
                            target_room=r,
                            target_node=n,
                            steps=steps,
                            cost=total_cost,
                            reason=f"defeat boss in {room.name} ({node_key(r, n)})",
                            can_return=is_safe,
                        )
                        candidates.append(((safety_tier, 3, score_cost, r, n), plan_obj))

        if not candidates:
            return None

        candidates.sort(key=lambda item: item[0])
        return candidates[0][1]

    @staticmethod
    def _intra_step_kind(node: NodeModelLike | None) -> str:
        if node is None:
            return "intra_waypoint"
        if _is_item_node(node):
            return "intra_item"
        if _is_boss_node(node):
            return "boss"
        if _is_utility_node(node):
            return "utility"
        ntype = str(getattr(node, "node_type", "")).lower()
        sub = str(getattr(node, "node_sub_type", "")).lower()
        if ntype in _DOOR_NODE_TYPES and sub not in ("closed", "closedwall"):
            return "intra_door"
        return "intra_waypoint"

    # ------------------------------------------------------------------
    # Diagnostics & JSON persistence
    # ------------------------------------------------------------------

    def frontier_summary(self, inv: InventorySnapshotLike) -> dict[str, Any]:
        """Structured diagnostic summary of discovery, frontiers, and blockers."""
        unexplored_unlocked: list[dict[str, Any]] = []
        unexplored_locked: list[dict[str, Any]] = []
        blocked_doors: list[dict[str, Any]] = []
        blocked_items: list[dict[str, Any]] = []
        blocked_reqs_by_node: dict[tuple[int, int], set[str]] = defaultdict(set)

        for room_id in sorted(self.visited_rooms):
            room = self.logic.by_snes_room_id(room_id)
            if room is None:
                continue
            self._record_room_refills(room_id)
            for node_id, node in sorted(room.nodes.items()):
                key = (room_id, node_id)
                if _is_traversable_door_node(node) and key not in self.door_links:
                    lock = self._door_lock_for(room_id, node_id)
                    ok, missing = self._can_cross_door(room_id, node_id, inv)
                    entry = {
                        "room_id": room_id,
                        "room_key": f"0x{room_id:04X}",
                        "room_name": room.name,
                        "node_id": node_id,
                        "node_key": node_key(room_id, node_id),
                        "node_name": node.name,
                        "lock": lock,
                    }
                    if ok:
                        unexplored_unlocked.append(entry)
                    else:
                        unexplored_locked.append({**entry, "missing": list(missing)})
                        for token in missing:
                            label = _canonical_blocker_label(token)
                            if label:
                                blocked_reqs_by_node[key].add(label)

        for (room_id, node_id), missing in sorted(self.blockers.items()):
            room = self.logic.by_snes_room_id(room_id)
            node = room.nodes.get(node_id) if room is not None else None
            record: dict[str, Any] = {
                "room_id": room_id,
                "node_id": node_id,
                "node_key": node_key(room_id, node_id),
                "missing": list(missing),
            }
            for token in missing:
                label = _canonical_blocker_label(token)
                if label:
                    blocked_reqs_by_node[(room_id, node_id)].add(label)
            if node is not None and _is_item_node(node):
                record["seen_item"] = self.seen_items.get((room_id, node_id))
                blocked_items.append(record)
            else:
                record["lock"] = self._door_lock_for(room_id, node_id)
                blocked_doors.append(record)

        blocker_counter: Counter[str] = Counter()
        for labels in blocked_reqs_by_node.values():
            for label in labels:
                blocker_counter[label] += 1
        blocked_by_item_hist = {
            k: int(v) for k, v in sorted(blocker_counter.items(), key=lambda kv: (-kv[1], kv[0]))
        }

        known_refills_list: list[dict[str, Any]] = []
        for (room_id, node_id), rkind in sorted(self.known_refills.items()):
            room = self.logic.by_snes_room_id(room_id)
            node = room.nodes.get(node_id) if room is not None else None
            known_refills_list.append(
                {
                    "room_id": room_id,
                    "room_key": f"0x{room_id:04X}",
                    "room_name": room.name if room is not None else f"0x{room_id:04X}",
                    "node_id": node_id,
                    "node_key": node_key(room_id, node_id),
                    "node_name": node.name if node is not None else f"n{node_id}",
                    "refill_type": rkind,
                }
            )

        flags = getattr(inv, "flags", frozenset())
        completed_objs = [f for f in self.objectives if f in flags]
        remaining_objs = [f for f in self.objectives if f not in flags]
        return {
            "visited_room_count": len(self.visited_rooms),
            "visited_rooms": [f"0x{r:04X}" for r in sorted(self.visited_rooms)],
            "discovered_door_count": len(self.door_links),
            "discovered_doors": [
                {
                    "from": node_key(sr, sn),
                    "to": node_key(dr, dn),
                    "one_way": (sr, sn) in self.one_way_links,
                }
                for (sr, sn), (dr, dn) in sorted(self.door_links.items())
            ],
            "unexplored_unlocked_doors": unexplored_unlocked,
            "unexplored_locked_doors": unexplored_locked,
            "blocked_doors": blocked_doors,
            "blocked_items": blocked_items,
            "blockers": {
                node_key(r, n): list(reqs) for (r, n), reqs in sorted(self.blockers.items())
            },
            "blocked_by_item_hist": blocked_by_item_hist,
            "known_refills": known_refills_list,
            "collected_item_count": len(self.collected_items),
            "collected_items": [
                {
                    "room_id": r,
                    "node_id": n,
                    "node_key": node_key(r, n),
                    "item": self.seen_items.get((r, n)),
                }
                for r, n in sorted(self.collected_items)
            ],
            "failed_edges_count": len(self.failed_attempts),
            "room_fail_counts": {
                f"0x{r:04X}": count for r, count in sorted(self.room_fail_counts.items())
            },
            "failed_attempts": {
                f"{node_key(r, u)}->{node_key(r, v)}": count
                for (r, u, v), count in sorted(self.failed_attempts.items())
            },
            "objectives_done": len(completed_objs),
            "objectives_total": len(self.objectives),
            "objectives": {
                "required": list(self.objectives),
                "completed": completed_objs,
                "remaining": remaining_objs,
            },
        }

    def to_dict(self) -> dict[str, Any]:
        """Serialize full online discovery state to a JSON-compatible dictionary."""
        return {
            "version": 1,
            "objectives": list(self.objectives),
            "visited_rooms": sorted(self.visited_rooms),
            "visited_entries": {
                f"0x{r:04X}": sorted(ns)
                for r, ns in sorted(self._visited_entries.items())
                if ns
            },
            "door_links": {
                node_key(sr, sn): node_key(dr, dn)
                for (sr, sn), (dr, dn) in sorted(self.door_links.items())
            },
            "one_way_links": [node_key(r, n) for r, n in sorted(self.one_way_links)],
            "door_locks": {
                node_key(r, n): color for (r, n), color in sorted(self.door_locks.items())
            },
            "opened_doors": [node_key(r, n) for r, n in sorted(self.opened_doors)],
            "opened_from_this_side": [node_key(r, n) for r, n in sorted(self._opened_from_this_side)],
            "refill_used_since_move": [node_key(r, n) for r, n in sorted(self._refill_used_since_move)],
            "collected_items": [node_key(r, n) for r, n in sorted(self.collected_items)],
            "seen_items": {
                node_key(r, n): name for (r, n), name in sorted(self.seen_items.items())
            },
            "failed_attempts": [
                {"room_id": r, "from_node": u, "to_node": v, "count": count}
                for (r, u, v), count in sorted(self.failed_attempts.items())
            ],
            "room_fail_counts": {
                f"0x{r:04X}": count for r, count in sorted(self.room_fail_counts.items())
            },
            "known_refills": {
                node_key(r, n): rkind for (r, n), rkind in sorted(self.known_refills.items())
            },
            "blockers": {
                node_key(r, n): list(reqs)
                for (r, n), reqs in sorted(self.blockers.items())
            },
            "start_room": self._start_room,
            "start_node": self._start_node,
        }

    @classmethod
    def from_dict(
        cls,
        data: Mapping[str, Any],
        logic: RoomLogicIndexLike,
    ) -> BlindWorldGraph:
        """Restore a ``BlindWorldGraph`` from :meth:`to_dict` output."""
        objectives = tuple(data.get("objectives", DEFAULT_OBJECTIVES))
        graph = cls(logic, objectives=objectives)
        graph.visited_rooms = {int(r) for r in data.get("visited_rooms", ())}
        for r_key, nodes in data.get("visited_entries", {}).items():
            room_id = int(r_key, 16) if isinstance(r_key, str) else int(r_key)
            graph._visited_entries[room_id] = {int(n) for n in nodes}
        for src_k, dst_k in data.get("door_links", {}).items():
            graph.door_links[parse_node_key(src_k)] = parse_node_key(dst_k)
        graph.one_way_links = {parse_node_key(k) for k in data.get("one_way_links", ())}
        for k, color in data.get("door_locks", {}).items():
            graph.door_locks[parse_node_key(k)] = normalize_door_lock(color)
        graph.opened_doors = {parse_node_key(k) for k in data.get("opened_doors", ())}
        graph._opened_from_this_side = {
            parse_node_key(k) for k in data.get("opened_from_this_side", data.get("opened_doors", ()))
        }
        graph._refill_used_since_move = {parse_node_key(k) for k in data.get("refill_used_since_move", ())}
        graph.collected_items = {parse_node_key(k) for k in data.get("collected_items", ())}
        for k, name in data.get("seen_items", {}).items():
            graph.seen_items[parse_node_key(k)] = str(name)
        for entry in data.get("failed_attempts", ()):
            key = (int(entry["room_id"]), int(entry["from_node"]), int(entry["to_node"]))
            graph.failed_attempts[key] = int(entry["count"])
        raw_room_fails = data.get("room_fail_counts")
        if isinstance(raw_room_fails, Mapping):
            for r_key, count in raw_room_fails.items():
                room_id = int(r_key, 16) if isinstance(r_key, str) else int(r_key)
                graph.room_fail_counts[room_id] = int(count)
        else:
            for (r, _u, _v), count in graph.failed_attempts.items():
                graph.room_fail_counts[r] = graph.room_fail_counts.get(r, 0) + count
        raw_refills = data.get("known_refills")
        if isinstance(raw_refills, Mapping):
            for k, rkind in raw_refills.items():
                graph.known_refills[parse_node_key(k)] = str(rkind)
        for room_id in graph.visited_rooms:
            graph._record_room_refills(room_id)
        for k, reqs in data.get("blockers", {}).items():
            graph.blockers[parse_node_key(k)] = tuple(str(r) for r in reqs)
        if data.get("start_room") is not None:
            graph._start_room = int(data["start_room"])
        if data.get("start_node") is not None:
            graph._start_node = int(data["start_node"])
        return graph


__all__ = [
    "BOSS_ROOM_FLAGS",
    "BlindWorldGraph",
    "CROSS_DOOR_COST",
    "DEFAULT_OBJECTIVES",
    "ExplorationPlan",
    "FLAG_MOTHER_BRAIN",
    "GoalStep",
    "KEY_MOVEMENT_ITEMS",
    "LOCAL_ROOM_BONUS",
    "REFILL_SUB_TYPES",
    "ROOM_LANDING_SITE",
    "ROOM_MOTHER_BRAIN",
    "SHIP_NODE_ID",
    "can_open_door_lock",
    "door_lock_requirement",
    "node_key",
    "normalize_door_lock",
    "parse_node_key",
]
