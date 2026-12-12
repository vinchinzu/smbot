"""Online blind world-graph discovery, FrontierBlocker tracking & backtracking explorer.

Builds the Map Rando room/door graph incrementally from live emulator observations
with zero spoiler peeking, exports the discovered graph to
:mod:`retro_harness.adventure.planner`, and selects next exploration / item /
backtracking / boss goals while avoiding softlocks.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from heapq import heappop, heappush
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
ROOM_MOTHER_BRAIN = 0xDD58
FLAG_MOTHER_BRAIN = "f_DefeatedMotherBrain"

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
    return ntype in ("door", "exit") and sub != "closed"


def _is_item_node(node: NodeModelLike) -> bool:
    return str(getattr(node, "node_type", "")).lower() == "item"


def _is_boss_node(node: NodeModelLike) -> bool:
    ntype = str(getattr(node, "node_type", "")).lower()
    sub = str(getattr(node, "node_sub_type", "")).lower()
    return ntype in ("boss", "event") and ("boss" in sub or ntype == "boss")


def _is_utility_node(node: NodeModelLike) -> bool:
    return str(getattr(node, "node_type", "")).lower() == "utility"


def _ammo_cost(min_ammo: Any) -> int:
    if isinstance(min_ammo, Mapping):
        return sum(int(v) for v in min_ammo.values() if isinstance(v, (int, float)) and v > 0)
    if isinstance(min_ammo, (int, float)) and min_ammo > 0:
        return int(min_ammo)
    return 0


@dataclass(frozen=True, slots=True)
class GoalStep:
    """One executable step along an ``ExplorationPlan``."""

    room_id: int
    from_node: int
    to_node: int
    kind: str  # "intra_item" | "intra_door" | "cross_door" | "boss" | "utility"
    target_room: int | None = None
    target_node: int | None = None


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
        self.collected_items: set[tuple[int, int]] = set()
        self.seen_items: dict[tuple[int, int], str] = {}
        self.failed_attempts: dict[tuple[int, int, int], int] = {}
        self.blockers: dict[tuple[int, int], tuple[str, ...]] = {}
        self._visited_entries: dict[int, set[int]] = defaultdict(set)

    # ------------------------------------------------------------------
    # Online observation APIs
    # ------------------------------------------------------------------

    def observe_room(
        self,
        room_id: int,
        entry_node_id: int,
        *,
        door_locks: Mapping[int, str] | None = None,
        visible_items: Mapping[int, str] | None = None,
    ) -> None:
        """Register a visited room and update live PLM door locks and items."""
        self.visited_rooms.add(room_id)
        self._visited_entries[room_id].add(entry_node_id)
        if door_locks:
            for node_id, raw_color in door_locks.items():
                color = normalize_door_lock(raw_color)
                key = (room_id, int(node_id))
                if color in ("gray", "wall"):
                    self.opened_doors.discard(key)
                    self.door_locks[key] = color
                elif key in self.opened_doors:
                    self.door_locks[key] = "blue"
                else:
                    self.door_locks[key] = color
                    if color == "blue":
                        self.blockers.pop(key, None)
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

        self.visited_rooms.add(src_room)
        self.visited_rooms.add(dst_room)
        self._visited_entries[src_room].add(src_node)
        self._visited_entries[dst_room].add(dst_node)

        self.door_links[src] = dst
        self.opened_doors.add(src)
        self.door_locks[src] = "blue"
        self.blockers.pop(src, None)

        if is_one_way:
            self.one_way_links.add(src)
        else:
            self.one_way_links.discard(src)
            self.door_links[dst] = src
            dst_lock = self.door_locks.get(dst, "blue")
            if dst_lock not in ("gray", "wall"):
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
        if item_name is not None:
            self.seen_items[key] = str(item_name)
        self.blockers.pop(key, None)

    def observe_execution_failure(
        self,
        room_id: int,
        from_node: int,
        to_node: int,
    ) -> int:
        """Increment failure count for an intra-room execution leg."""
        key = (room_id, from_node, to_node)
        self.failed_attempts[key] = self.failed_attempts.get(key, 0) + 1
        return self.failed_attempts[key]

    def reset_failures_on_inventory_gain(self) -> None:
        """Clear execution-failure backoff after acquiring a new upgrade."""
        self.failed_attempts.clear()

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
                    cost=0.5,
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
        flags = getattr(inv, "flags", frozenset())
        if room_id == ROOM_MOTHER_BRAIN:
            all_objectives_done = all(obj in flags for obj in self.objectives)
            return all_objectives_done and (FLAG_MOTHER_BRAIN not in flags)
        if room_id not in boss_ready_rooms:
            return False
        known_flag = BOSS_ROOM_FLAGS.get(room_id)
        if known_flag is not None:
            return known_flag not in flags
        return True

    def choose_next_goal(
        self,
        current_room: int,
        current_node: int,
        inv: InventorySnapshotLike,
        *,
        boss_ready_rooms: frozenset[int] = frozenset(),
        require_safe_return: bool = True,
        max_retries: int = 3,
    ) -> ExplorationPlan | None:
        """Select the highest-priority reachable next goal using Dijkstra over discovered rooms.

        Priority order:
        1. Uncollected reachable items (prefer ``can_return=True``).
        2. Unexplored reachable openable doors.
        3. Reachable active boss rooms in ``boss_ready_rooms`` (and Mother Brain
           once all objectives in ``self.objectives`` are defeated).
        When ``require_safe_return=True``, only ``can_return=True`` plans are
        returned (returning ``None`` if none exist, after updating ``self.blockers``).
        When ``require_safe_return=False``, ``can_return=True`` candidates still
        strictly outrank ``can_return=False`` candidates, which serve only as a
        last resort.
        """
        self.visited_rooms.add(current_room)
        self._visited_entries[current_room].add(current_node)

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

        # Dijkstra state: (room_id, node_id, safe_return)
        # Tracks cheapest path for both safe_return=True and safe_return=False
        # so an unsafe shortcut never masks a slightly longer safe path.
        start_state = (current_room, current_node, True)
        best_cost: dict[tuple[int, int, bool], float] = {start_state: 0.0}
        parents: dict[tuple[int, int, bool], tuple[tuple[int, int, bool], GoalStep]] = {}
        # Heap entries: (cost, safe_rank, room_id, node_id, safe)
        # safe_rank=0 for safe=True, 1 for safe=False so safe paths break ties first.
        heap: list[tuple[float, int, int, int, bool]] = [(0.0, 0, current_room, current_node, True)]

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

        while heap:
            cost, _safe_rank, room_id, node_id, safe = heappop(heap)
            state = (room_id, node_id, safe)
            if cost > best_cost.get(state, float("inf")):
                continue

            room = self.logic.by_snes_room_id(room_id)
            reach = get_reach(room_id, node_id)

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
                    if fails >= max_retries:
                        continue

                    target_node_model = room.nodes.get(target_id) if room is not None else None
                    # Check if target is a locked door (for blocker tracking).
                    if target_node_model is not None and _is_traversable_door_node(target_node_model):
                        door_ok, door_missing = self._can_cross_door(room_id, target_id, inv)
                        if not door_ok:
                            observed_blockers[(room_id, target_id)] = door_missing
                        else:
                            reached_open_nodes.add((room_id, target_id))
                    else:
                        reached_open_nodes.add((room_id, target_id))

                    ammo = _ammo_cost(node_reach.min_ammo)
                    step_cost = (
                        1.0
                        + 0.001 * max(0, int(node_reach.min_heat_frames))
                        + 0.05 * ammo
                        + 2.0 * fails
                    )
                    next_cost = cost + step_cost
                    next_safe = safe and bool(node_reach.can_return)
                    next_state = (room_id, target_id, next_safe)
                    # If a cheaper-or-equal safe state already reached (room_id, target_id),
                    # skip worse unsafe state.
                    if not next_safe and best_cost.get((room_id, target_id, True), float("inf")) <= next_cost:
                        continue
                    if next_cost < best_cost.get(next_state, float("inf")):
                        best_cost[next_state] = next_cost
                        step_kind = self._intra_step_kind(target_node_model)
                        parents[next_state] = (
                            state,
                            GoalStep(
                                room_id=room_id,
                                from_node=node_id,
                                to_node=target_id,
                                kind=step_kind,
                            ),
                        )
                        heappush(
                            heap,
                            (next_cost, 0 if next_safe else 1, room_id, target_id, next_safe),
                        )

            # Expand discovered inter-room door link from (room_id, node_id).
            dest = self.door_links.get((room_id, node_id))
            if dest is not None:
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
                    next_cost = cost + 0.5
                    next_safe = safe and door_returnable
                    next_state = (dst_room, dst_node, next_safe)
                    if not next_safe and best_cost.get((dst_room, dst_node, True), float("inf")) <= next_cost:
                        continue
                    if next_cost < best_cost.get(next_state, float("inf")):
                        best_cost[next_state] = next_cost
                        parents[next_state] = (
                            state,
                            GoalStep(
                                room_id=room_id,
                                from_node=node_id,
                                to_node=node_id,
                                kind="cross_door",
                                target_room=dst_room,
                                target_node=dst_node,
                            ),
                        )
                        heappush(
                            heap,
                            (next_cost, 0 if next_safe else 1, dst_room, dst_node, next_safe),
                        )
            else:
                # Unexplored door at current node: check lock for blocker tracking.
                node_model = room.nodes.get(node_id) if room is not None else None
                if node_model is not None and _is_traversable_door_node(node_model):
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

        def reconstruct_steps(state: tuple[int, int, bool]) -> tuple[GoalStep, ...]:
            steps: list[GoalStep] = []
            cursor = state
            while cursor in parents:
                prev_state, step = parents[cursor]
                steps.append(step)
                cursor = prev_state
            steps.reverse()
            return tuple(steps)

        # Group reached states by (room_id, node_id) for safe and unsafe variants.
        reached_states_by_node: dict[tuple[int, int], list[tuple[bool, float]]] = defaultdict(list)
        for (r, n, s), c in best_cost.items():
            reached_states_by_node[(r, n)].append((s, c))

        # Collect candidates as (priority_tuple, ExplorationPlan).
        # priority_tuple: (safety_tier, goal_tier, cost, room_id, node_id)
        #   safety_tier: 0 = can_return=True, 1 = can_return=False
        #   goal_tier:   0 = item, 1 = unexplored door, 2 = boss
        candidates: list[tuple[tuple[int, int, float, int, int], ExplorationPlan]] = []

        for (r, n), variants in sorted(reached_states_by_node.items()):
            room = self.logic.by_snes_room_id(r)
            if room is None:
                continue
            node = room.nodes.get(n)
            if node is None:
                continue

            # Pick best variant per safety level.
            variants_by_safe: dict[bool, float] = {}
            for s, c in variants:
                if s not in variants_by_safe or c < variants_by_safe[s]:
                    variants_by_safe[s] = c

            for is_safe, node_cost in variants_by_safe.items():
                if require_safe_return and not is_safe:
                    continue
                safety_tier = 0 if is_safe else 1
                state = (r, n, is_safe)
                base_steps = reconstruct_steps(state)

                # Tier 1: Uncollected reachable items.
                if _is_item_node(node) and (r, n) not in self.collected_items:
                    steps = base_steps
                    if not steps:
                        steps = (GoalStep(room_id=r, from_node=n, to_node=n, kind="intra_item"),)
                    elif steps[-1].kind != "intra_item":
                        last = steps[-1]
                        steps = steps[:-1] + (
                            GoalStep(
                                room_id=last.room_id,
                                from_node=last.from_node,
                                to_node=last.to_node,
                                kind="intra_item",
                            ),
                        )
                    item_label = self.seen_items.get((r, n)) or node.vanilla_item or node.name
                    plan_obj = ExplorationPlan(
                        goal_kind="item",
                        target_room=r,
                        target_node=n,
                        steps=steps,
                        cost=node_cost,
                        reason=f"collect item {item_label} in {room.name} ({node_key(r, n)})",
                        can_return=is_safe,
                    )
                    candidates.append(((safety_tier, 0, node_cost, r, n), plan_obj))

                # Tier 2: Unexplored reachable openable doors.
                if _is_traversable_door_node(node) and (r, n) not in self.door_links:
                    door_ok, _ = self._can_cross_door(r, n, inv)
                    if door_ok and self.failed_attempts.get((r, n, n), 0) < max_retries:
                        cross_step = GoalStep(
                            room_id=r,
                            from_node=n,
                            to_node=n,
                            kind="cross_door",
                            target_room=None,
                            target_node=None,
                        )
                        steps = base_steps + (cross_step,)
                        total_cost = node_cost + 0.5
                        lock_label = self._door_lock_for(r, n)
                        plan_obj = ExplorationPlan(
                            goal_kind="door",
                            target_room=r,
                            target_node=n,
                            steps=steps,
                            cost=total_cost,
                            reason=f"explore {lock_label} door {node.name} in {room.name} ({node_key(r, n)})",
                            can_return=is_safe,
                        )
                        candidates.append(((safety_tier, 1, total_cost, r, n), plan_obj))

                # Tier 3: Reachable active boss rooms.
                if self._is_boss_room_active(r, inv, boss_ready_rooms):
                    room_has_boss_node = any(_is_boss_node(nd) for nd in room.nodes.values())
                    if (room_has_boss_node and _is_boss_node(node)) or (not room_has_boss_node):
                        steps = base_steps
                        if not steps:
                            steps = (GoalStep(room_id=r, from_node=n, to_node=n, kind="boss"),)
                        elif steps[-1].room_id == r and steps[-1].kind != "cross_door":
                            last = steps[-1]
                            steps = steps[:-1] + (
                                GoalStep(
                                    room_id=last.room_id,
                                    from_node=last.from_node,
                                    to_node=last.to_node,
                                    kind="boss",
                                ),
                            )
                        else:
                            steps = steps + (
                                GoalStep(room_id=r, from_node=n, to_node=n, kind="boss"),
                            )
                        plan_obj = ExplorationPlan(
                            goal_kind="boss",
                            target_room=r,
                            target_node=n,
                            steps=steps,
                            cost=node_cost,
                            reason=f"defeat boss in {room.name} ({node_key(r, n)})",
                            can_return=is_safe,
                        )
                        candidates.append(((safety_tier, 2, node_cost, r, n), plan_obj))

        if not candidates:
            return None

        candidates.sort(key=lambda item: item[0])
        return candidates[0][1]

    @staticmethod
    def _intra_step_kind(node: NodeModelLike | None) -> str:
        if node is None:
            return "intra_door"
        if _is_item_node(node):
            return "intra_item"
        if _is_boss_node(node):
            return "boss"
        if _is_utility_node(node):
            return "utility"
        return "intra_door"

    # ------------------------------------------------------------------
    # Diagnostics & JSON persistence
    # ------------------------------------------------------------------

    def frontier_summary(self, inv: InventorySnapshotLike) -> dict[str, Any]:
        """Structured diagnostic summary of discovery, frontiers, and blockers."""
        unexplored_unlocked: list[dict[str, Any]] = []
        unexplored_locked: list[dict[str, Any]] = []
        blocked_doors: list[dict[str, Any]] = []
        blocked_items: list[dict[str, Any]] = []

        for room_id in sorted(self.visited_rooms):
            room = self.logic.by_snes_room_id(room_id)
            if room is None:
                continue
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

        for (room_id, node_id), missing in sorted(self.blockers.items()):
            room = self.logic.by_snes_room_id(room_id)
            node = room.nodes.get(node_id) if room is not None else None
            record: dict[str, Any] = {
                "room_id": room_id,
                "node_id": node_id,
                "node_key": node_key(room_id, node_id),
                "missing": list(missing),
            }
            if node is not None and _is_item_node(node):
                record["seen_item"] = self.seen_items.get((room_id, node_id))
                blocked_items.append(record)
            else:
                record["lock"] = self._door_lock_for(room_id, node_id)
                blocked_doors.append(record)

        flags = getattr(inv, "flags", frozenset())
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
            "failed_attempts": {
                f"{node_key(r, u)}->{node_key(r, v)}": count
                for (r, u, v), count in sorted(self.failed_attempts.items())
            },
            "objectives": {
                "required": list(self.objectives),
                "completed": [f for f in self.objectives if f in flags],
                "remaining": [f for f in self.objectives if f not in flags],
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
            "collected_items": [node_key(r, n) for r, n in sorted(self.collected_items)],
            "seen_items": {
                node_key(r, n): name for (r, n), name in sorted(self.seen_items.items())
            },
            "failed_attempts": [
                {"room_id": r, "from_node": u, "to_node": v, "count": count}
                for (r, u, v), count in sorted(self.failed_attempts.items())
            ],
            "blockers": {
                node_key(r, n): list(reqs)
                for (r, n), reqs in sorted(self.blockers.items())
            },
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
        graph.collected_items = {parse_node_key(k) for k in data.get("collected_items", ())}
        for k, name in data.get("seen_items", {}).items():
            graph.seen_items[parse_node_key(k)] = str(name)
        for entry in data.get("failed_attempts", ()):
            key = (int(entry["room_id"]), int(entry["from_node"]), int(entry["to_node"]))
            graph.failed_attempts[key] = int(entry["count"])
        for k, reqs in data.get("blockers", {}).items():
            graph.blockers[parse_node_key(k)] = tuple(str(r) for r in reqs)
        return graph


__all__ = [
    "BOSS_ROOM_FLAGS",
    "BlindWorldGraph",
    "DEFAULT_OBJECTIVES",
    "ExplorationPlan",
    "FLAG_MOTHER_BRAIN",
    "GoalStep",
    "ROOM_MOTHER_BRAIN",
    "can_open_door_lock",
    "door_lock_requirement",
    "node_key",
    "normalize_door_lock",
    "parse_node_key",
]
