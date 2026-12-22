"""Spoiler-guided route planner for Map Rando skill development and clearing.

Reads a Map Rando ``spoiler.json`` to obtain the complete physical door graph,
initial door locks, item locations, objectives, and escape path, then selects
minimal winning routes through progression upgrades, readiness stock, all
objective bosses, Mother Brain, and the Zebes escape back to the Gunship.

Execution stays 100% Clean on the live emulator (input-only power-on tapes,
zero state loads, zero RAM writes); the spoiler replaces blind exploration
so every room traversal, boss fight, and escape skill can be exercised and
verified across seeds quickly.
"""

from __future__ import annotations

from collections import defaultdict, deque
from heapq import heappop, heappush
import json
from pathlib import Path
from typing import Any, Mapping

from super_metroid.maprando import combat_adapter
from super_metroid.maprando.world import (
    BASIC_HEAT_MARGIN_HP,
    BOSS_ROOM_FLAGS,
    BlindWorldGraph,
    CRITICAL_ENERGY_THRESHOLD,
    CROSS_DOOR_COST,
    DEFAULT_OBJECTIVES,
    ExecutionStats,
    ExplorationPlan,
    FLAG_MARIDIA_TUBE_BROKEN,
    GoalStep,
    LOCAL_ROOM_BONUS,
    MARIDIA_TUBE_NODE_ID,
    ROOM_LANDING_SITE,
    ROOM_MARIDIA_TUBE,
    ROOM_MOTHER_BRAIN,
    SHIP_NODE_ID,
    InventorySnapshotLike,
    RoomLogicIndexLike,
    _MOTHER_BRAIN_DEFEATED_FLAGS,
    _ammo_breakdown,
    _ammo_cost,
    _available_ammo,
    _energy_route_ok,
    _is_item_node,
    _is_traversable_door_node,
    _node_sub_type_for,
    _refill_kind_for,
    can_open_door_lock,
    node_key,
    normalize_door_lock,
)

ROOM_TOILET_BOWL = 0xD408

# Major unique progression / combat items worth collecting when reachable.
_CORE_PROG_ITEMS: frozenset[str] = frozenset(
    {
        "Morph",
        "Bombs",
        "SpaceJump",
        "Varia",
        "Gravity",
        "Charge",
        "SpeedBooster",
        "Plasma",
        "Spazer",
        "Wave",
        "Ice",
        "ScrewAttack",
        "Grapple",
        "HiJump",
    }
)
# Higher-priority movement/combat items get a small cost bonus so routes pick them
# up eagerly before tackling late-game rooms or bosses.
_ITEM_BONUS: dict[str, float] = {
    "SpaceJump": 6.0,
    "Morph": 6.0,
    "Bombs": 5.5,
    "Varia": 5.5,
    "Gravity": 5.5,
    "Charge": 5.5,
    "Plasma": 5.0,
    "Spazer": 4.5,
    "SpeedBooster": 4.5,
    "ScrewAttack": 4.0,
    "Ice": 3.5,
    "Wave": 3.5,
    "Grapple": 3.0,
    "HiJump": 3.0,
    "PowerBomb": 5.0,
    "Super": 5.5,
    "ETank": 4.5,
    "ReserveTank": 4.0,
    "Missile": 0.5,
}
_OPTIONAL_ITEMS: frozenset[str] = frozenset({"XRayScope", "SpringBall"})
_SKIP_ITEMS: frozenset[str] = frozenset({"Nothing"})

# Map Rando PascalCase item names -> canonical item names in InventorySnapshot.items.
_INV_ITEM_CHECK: dict[str, str] = {
    "Morph": "Morph",
    "Bombs": "Bombs",
    "SpaceJump": "SpaceJump",
    "Varia": "Varia",
    "Gravity": "Gravity",
    "Charge": "Charge",
    "SpeedBooster": "SpeedBooster",
    "Plasma": "Plasma",
    "Spazer": "Spazer",
    "Wave": "Wave",
    "Ice": "Ice",
    "ScrewAttack": "ScrewAttack",
    "Grapple": "Grapple",
    "HiJump": "HiJump",
    "SpringBall": "SpringBall",
    "XRayScope": "XRayScope",
}

_MINI_BOSS_ROOMS: frozenset[int] = frozenset(
    {
        combat_adapter.ROOM_BOMB_TORIZO,
        combat_adapter.ROOM_SPORE_SPAWN,
        combat_adapter.ROOM_BOTWOON,
        combat_adapter.ROOM_CROCOMIRE,
        combat_adapter.ROOM_GOLDEN_TORIZO,
    }
)


def _canonical_item_name(raw: str | None) -> str:
    if not raw:
        return "Nothing"
    s = str(raw).strip()
    return s if s else "Nothing"


def _boss_flag_to_room() -> dict[str, int]:
    return {flag: rid for rid, flag in BOSS_ROOM_FLAGS.items()}


_FLAG_TO_BOSS_ROOM = _boss_flag_to_room()


class SpoilerGuide:
    """Complete-map spoiler planner that drives :func:`run_blind_maprando` cleanly."""

    def __init__(
        self,
        logic: RoomLogicIndexLike,
        *,
        door_links: dict[tuple[int, int], tuple[int, int]],
        one_way_links: frozenset[tuple[int, int]],
        door_locks: dict[tuple[int, int], str],
        item_locations: dict[tuple[int, int], str],
        item_spheres: dict[tuple[int, int], int],
        objectives: tuple[str, ...],
        escape_rooms: tuple[int, ...],
        refills: dict[tuple[int, int], str],
        spoiler_path: str = "",
        execution_stats: ExecutionStats | None = None,
    ) -> None:
        self.logic = logic
        self.door_links = door_links
        self.one_way_links = one_way_links
        self.door_locks = door_locks
        self.item_locations = item_locations
        self.item_spheres = item_spheres
        self.objectives = objectives
        self.escape_rooms = escape_rooms
        self.refills = refills
        self.spoiler_path = spoiler_path
        self.execution_stats: ExecutionStats | None = execution_stats
        self._reach_cache: dict[tuple[Any, ...], Any] = {}

    @classmethod
    def from_file(
        cls,
        spoiler_path: Path | str,
        logic: RoomLogicIndexLike,
        *,
        execution_stats: ExecutionStats | None = None,
    ) -> SpoilerGuide:
        """Parse a Map Rando ``spoiler.json`` into SNES room/node graph structures."""
        path = Path(spoiler_path)
        data = json.loads(path.read_text(encoding="utf-8"))
        return cls.from_dict(
            data,
            logic,
            spoiler_path=str(path),
            execution_stats=execution_stats,
        )

    @classmethod
    def from_dict(
        cls,
        data: Mapping[str, Any],
        logic: RoomLogicIndexLike,
        *,
        spoiler_path: str = "",
        execution_stats: ExecutionStats | None = None,
    ) -> SpoilerGuide:
        """Construct a :class:`SpoilerGuide` from parsed ``spoiler.json`` data."""
        game_data = data.get("game_data") or {}
        vertices = game_data.get("vertices") or []
        raw_links = game_data.get("links") or []

        mr_to_snes: dict[int, int] = {}

        def _to_snes(mr_room_id: int) -> int | None:
            if mr_room_id not in mr_to_snes:
                rm = logic.by_maprando_id(int(mr_room_id))
                mr_to_snes[mr_room_id] = rm.snes_room_id if rm is not None else -1
            val = mr_to_snes[mr_room_id]
            return None if val < 0 else val

        # 1. Physical cross-room door links (prefer Toilet Bowl 0xD408 over virtual shortcuts).
        door_links: dict[tuple[int, int], tuple[int, int]] = {}
        for lk in raw_links:
            vu = vertices[int(lk["from_vertex_id"])]
            vv = vertices[int(lk["to_vertex_id"])]
            if vu["room_id"] == vv["room_id"]:
                continue
            sr = _to_snes(int(vu["room_id"]))
            dr = _to_snes(int(vv["room_id"]))
            if sr is None or dr is None:
                continue
            src = (sr, int(vu["node_id"]))
            dst = (dr, int(vv["node_id"]))
            existing = door_links.get(src)
            if existing is None or dst[0] == ROOM_TOILET_BOWL:
                door_links[src] = dst

        one_way_set: set[tuple[int, int]] = {
            src for src, dst in door_links.items() if door_links.get(dst) != src
        }
        one_way_set.add((ROOM_MOTHER_BRAIN, 1))

        # 2. Door lock colors from summary/details, applied to both sides of bidirectional doors.
        door_locks: dict[tuple[int, int], str] = {}
        for bucket_name in ("summary", "details"):
            for step in data.get(bucket_name) or ():
                for dr in step.get("doors") or ():
                    loc = dr.get("location") or {}
                    mr_id = loc.get("room_id")
                    nid = loc.get("node_id")
                    if mr_id is None or nid is None:
                        continue
                    sr = _to_snes(int(mr_id))
                    if sr is None:
                        continue
                    color = normalize_door_lock(dr.get("door_type"))
                    key = (sr, int(nid))
                    door_locks[key] = color
                    peer = door_links.get(key)
                    if peer is not None and door_links.get(peer) == key and peer not in door_locks:
                        door_locks[peer] = color

        # Mother Brain's left door is gray-locked until escape_active.
        mb_left = (ROOM_MOTHER_BRAIN, 1)
        door_locks[mb_left] = "gray"
        mb_peer = door_links.get(mb_left)
        if mb_peer is not None:
            door_locks[mb_peer] = "gray"

        # 3. All item locations and their progression spheres.
        item_locations: dict[tuple[int, int], str] = {}
        for entry in data.get("all_items") or ():
            loc = entry.get("location") or {}
            mr_id = loc.get("room_id")
            nid = loc.get("node_id")
            if mr_id is None or nid is None:
                continue
            sr = _to_snes(int(mr_id))
            if sr is None:
                continue
            item_locations[(sr, int(nid))] = _canonical_item_name(entry.get("item"))

        item_spheres: dict[tuple[int, int], int] = {}
        for step in data.get("summary") or ():
            sphere_idx = int(step.get("step", 99))
            for entry in step.get("items") or ():
                loc = entry.get("location") or {}
                mr_id = loc.get("room_id")
                nid = loc.get("node_id")
                if mr_id is None or nid is None:
                    continue
                sr = _to_snes(int(mr_id))
                if sr is None:
                    continue
                key = (sr, int(nid))
                item_spheres[key] = min(sphere_idx, item_spheres.get(key, 99))
                if key not in item_locations:
                    item_locations[key] = _canonical_item_name(entry.get("item"))

        # 4. Objectives and escape rooms.
        raw_objs = data.get("objectives") or DEFAULT_OBJECTIVES
        objectives = tuple(str(o) for o in raw_objs) if raw_objs else DEFAULT_OBJECTIVES

        name_to_snes: dict[str, int] = {}
        all_snes_rooms: set[int] = {sr for sr, _ in door_links} | {dr for dr, _ in door_links.values()}
        refills: dict[tuple[int, int], str] = {}
        for rid in all_snes_rooms:
            rm = logic.by_snes_room_id(rid)
            if rm is None:
                continue
            name_to_snes[rm.name] = rid
            for nid, node in rm.nodes.items():
                rkind = _refill_kind_for(rid, nid, node)
                if rkind is not None:
                    refills[(rid, nid)] = rkind

        escape_rooms_list: list[int] = []
        esc = data.get("escape") or {}
        for hop in esc.get("ship_route") or ():
            rname = (hop.get("from") or {}).get("room")
            if rname and rname in name_to_snes:
                rid = name_to_snes[rname]
                if not escape_rooms_list or escape_rooms_list[-1] != rid:
                    escape_rooms_list.append(rid)

        return cls(
            logic,
            door_links=door_links,
            one_way_links=frozenset(one_way_set),
            door_locks=door_locks,
            item_locations=item_locations,
            item_spheres=item_spheres,
            objectives=objectives,
            escape_rooms=tuple(escape_rooms_list),
            refills=refills,
            spoiler_path=spoiler_path,
            execution_stats=execution_stats,
        )

    def seed_world(self, world: BlindWorldGraph) -> None:
        """Populate ``world`` with the spoiler's known graph without clobbering live state."""
        if self.objectives:
            world.objectives = self.objectives
        for src, dst in self.door_links.items():
            world.door_links.setdefault(src, dst)
        for src in self.one_way_links:
            world.one_way_links.add(src)
        for key, color in self.door_locks.items():
            if key in world.opened_doors:
                continue
            peer = world.door_links.get(key)
            if (
                color not in ("gray", "wall")
                and peer is not None
                and world.door_links.get(peer) == key
                and peer in world.opened_doors
            ):
                world.opened_doors.add(key)
                world.door_locks[key] = "blue"
                continue
            world.door_locks.setdefault(key, color)
        for key, name in self.item_locations.items():
            world.seen_items.setdefault(key, name)
        for key, rkind in self.refills.items():
            world.known_refills.setdefault(key, rkind)

    # ------------------------------------------------------------------
    # Dynamic stock targets & item valuation
    # ------------------------------------------------------------------

    def _stock_targets(
        self,
        inv: InventorySnapshotLike,
        *,
        risk_level: float = 0.0,
    ) -> tuple[int, int, int, int, int]:
        """Return ``(target_hp, target_ammo_eq, target_supers, target_missiles, target_pbs)``."""
        flags = getattr(inv, "flags", frozenset())
        items = getattr(inv, "items", frozenset())
        rem_objs = [f for f in self.objectives if f not in flags]
        need_ridley = "f_DefeatedRidley" in rem_objs
        has_charge = "Charge" in items
        has_ridley_beam = has_charge and ("Plasma" in items or "Spazer" in items)

        # Target capacity cushion so bosses + Mother Brain are comfortable & reliable.
        target_hp = 599 if need_ridley else 499
        if risk_level > 0.0:
            extra_tanks = 2 if risk_level >= 0.35 else 1
            target_hp += 100 * extra_tanks
        target_ammo_eq = 10000 if has_charge else 19000
        if need_ridley and not has_ridley_beam:
            target_ammo_eq = max(target_ammo_eq, 19000)
        target_supers = 20 if has_charge else 30
        target_missiles = 25 if has_charge else 45
        target_pbs = 5
        return target_hp, target_ammo_eq, target_supers, target_missiles, target_pbs

    def _classify_item_priority(
        self,
        item_name: str,
        sphere: int,
        inv: InventorySnapshotLike,
        *,
        risk_level: float = 0.0,
    ) -> tuple[int, float] | None:
        """Return ``(goal_tier, bonus)`` for an uncollected item, or ``None`` to skip it.

        Lower ``goal_tier`` is chosen first:
          1 = essential movement / suit / beam / first ammo pack
          3 = needed energy / ammo capacity stock for remaining bosses & Mother Brain
          5 = optional utility / extra stock (only if nothing better)
        """
        if item_name in _SKIP_ITEMS:
            return None
        items = getattr(inv, "items", frozenset())
        max_hp = int(getattr(inv, "max_energy", 99)) + int(getattr(inv, "reserve_energy", 0))
        max_m = int(getattr(inv, "max_missiles", 0))
        max_s = int(getattr(inv, "max_supers", 0))
        max_pb = int(getattr(inv, "max_power_bombs", 0))
        max_ammo_eq = 100 * max_m + 300 * max_s
        target_hp, target_ammo_eq, target_s, target_m, target_pb = self._stock_targets(
            inv, risk_level=risk_level
        )

        # Essential unique upgrades we don't own yet.
        if item_name in _CORE_PROG_ITEMS:
            inv_key = _INV_ITEM_CHECK.get(item_name, item_name)
            if inv_key in items:
                return None
            # Sphere 1-7 items unlock the early graph quickly.
            sphere_bonus = max(0.0, 4.0 - 0.3 * sphere)
            bonus = _ITEM_BONUS.get(item_name, 3.0) + sphere_bonus
            # Early Space Jump dramatically simplifies live platforming under high failure risk.
            if item_name == "SpaceJump" and risk_level > 0.0:
                bonus += 6.0 * risk_level
            return (1, bonus)

        # First pack of each ammo type is critical progression.
        if item_name == "Missile" and max_m == 0:
            return (1, 5.5)
        if item_name == "Super" and max_s == 0:
            return (1, 6.0)
        if item_name == "PowerBomb" and max_pb == 0:
            return (1, 6.0)

        # Needed stock for remaining bosses & Mother Brain.
        if item_name in ("ETank", "ReserveTank"):
            if max_hp < target_hp:
                etank_bonus = _ITEM_BONUS.get(item_name, 2.0) + (4.0 * risk_level)
                # Under high execution risk, prioritize early safety E-Tanks ahead of bosses.
                tier = 2 if (risk_level >= 0.3 and max_hp < 399 and item_name == "ETank") else 3
                return (tier, etank_bonus)
            return None
        if item_name == "Super":
            if max_s < target_s or max_ammo_eq < target_ammo_eq:
                return (3, _ITEM_BONUS["Super"])
            return None
        if item_name == "Missile":
            if max_m < target_m or max_ammo_eq < target_ammo_eq:
                # Prefer Super packs (3x ammo_eq per pickup) over extra Missile packs once >=15 Missiles.
                tier = 3 if max_m < 15 else 4
                return (tier, _ITEM_BONUS["Missile"])
            return None
        if item_name == "PowerBomb":
            if max_pb < target_pb:
                return (3, _ITEM_BONUS["PowerBomb"])
            return None

        if item_name in _OPTIONAL_ITEMS:
            inv_key = _INV_ITEM_CHECK.get(item_name, item_name)
            if inv_key not in items:
                return (5, 0.5)
        return None

    def _effective_door_lock(
        self,
        world: BlindWorldGraph,
        room_id: int,
        node_id: int,
        *,
        escape_active: bool,
    ) -> str:
        key = (room_id, node_id)
        if escape_active and key == (ROOM_MOTHER_BRAIN, 1):
            return "blue"
        if key in world.opened_doors:
            return "blue"
        color = world.door_locks.get(key)
        if color is None:
            color = self.door_locks.get(key, "blue")
        # If the opposite side of a bidirectional colored door was already opened, both sides are blue.
        if color not in ("blue", "gray", "wall"):
            peer = world.door_links.get(key)
            if peer is not None and world.door_links.get(peer) == key and peer in world.opened_doors:
                return "blue"
        return color

    def _can_cross_door(
        self,
        world: BlindWorldGraph,
        room_id: int,
        node_id: int,
        inv: InventorySnapshotLike,
        *,
        escape_active: bool,
    ) -> tuple[bool, tuple[str, ...]]:
        lock = self._effective_door_lock(world, room_id, node_id, escape_active=escape_active)
        if lock == "blue":
            return True, ()
        if lock == "gray":
            clear_flag = combat_adapter.MANDATORY_CLEAR_ROOMS.get(room_id)
            if clear_flag is not None and clear_flag in getattr(inv, "flags", frozenset()):
                return True, ()
        return can_open_door_lock(lock, inv)

    def _room_locks_map(
        self,
        world: BlindWorldGraph,
        room_id: int,
        *,
        escape_active: bool,
    ) -> dict[int, str]:
        locks: dict[int, str] = {}
        room = self.logic.by_snes_room_id(room_id)
        if room is None:
            return locks
        for nid in room.nodes:
            c = self._effective_door_lock(world, room_id, nid, escape_active=escape_active)
            if c != "blue":
                locks[nid] = c
        return locks

    def _boss_needs_refill_only(
        self,
        boss_room: int,
        inv: InventorySnapshotLike,
    ) -> bool:
        """True when max capacity/items satisfy ``boss_room`` but current HP/ammo is too low."""
        cur_r = combat_adapter.boss_readiness(boss_room, inv)
        if cur_r.ready:
            return False
        full_probe = {
            "items": getattr(inv, "items", frozenset()),
            "energy": int(getattr(inv, "max_energy", 99)),
            "reserve_energy": int(getattr(inv, "reserve_energy", 0)),
            "missiles": int(getattr(inv, "max_missiles", 0)),
            "supers": int(getattr(inv, "max_supers", 0)),
            "power_bombs": int(getattr(inv, "max_power_bombs", 0)),
        }
        return combat_adapter.boss_readiness(boss_room, full_probe).ready

    # ------------------------------------------------------------------
    # Guided goal selection over the full spoiler graph
    # ------------------------------------------------------------------

    def choose_next_goal(
        self,
        world: BlindWorldGraph,
        current_room: int,
        current_node: int,
        inv: InventorySnapshotLike,
        *,
        boss_ready_rooms: frozenset[int] = frozenset(),
        require_safe_return: bool = True,
        max_retries: int = 3,
        low_energy_threshold: int = 40,
        need_ammo_refill: bool = False,
        escape_active: bool = False,
        execution_stats: ExecutionStats | None = None,
        _ignore_stats: bool = False,
    ) -> ExplorationPlan | None:
        """Select the highest-priority guided goal over the complete spoiler graph."""
        self.seed_world(world)
        if escape_active:
            require_safe_return = False

        active_stats = (
            None
            if _ignore_stats
            else (
                execution_stats
                if execution_stats is not None
                else (self.execution_stats if self.execution_stats is not None else world.execution_stats)
            )
        )
        risk_level = active_stats.overall_risk_level() if active_stats is not None else 0.0

        inv_items_key = frozenset(getattr(inv, "items", frozenset()))
        inv_flags_key = frozenset(getattr(inv, "flags", frozenset()))
        inv_ammo_key = (
            min(10, _available_ammo(inv, "Missile")),
            min(5, _available_ammo(inv, "Super")),
            min(5, _available_ammo(inv, "PowerBomb")),
            min(500, int(getattr(inv, "effective_energy", int(getattr(inv, "energy", 99)) + int(getattr(inv, "reserve_energy", 0))))) // 10,
        )
        local_reach_cache: dict[tuple[int, int], Any] = {}

        def get_reach(room_id: int, entry_node: int) -> Any:
            key = (room_id, entry_node)
            if key not in local_reach_cache:
                room = self.logic.by_snes_room_id(room_id)
                if room is None:
                    local_reach_cache[key] = None
                else:
                    eff_inv = world._optimistic_inv_for_room(room_id, inv, entry_node=entry_node)
                    eff_flags_key = (
                        inv_flags_key
                        if eff_inv is inv
                        else frozenset(getattr(eff_inv, "flags", frozenset()))
                    )
                    cleared_obs = world._cleared_obstacles_for_room(
                        room_id,
                        room,
                        eff_inv,
                        allow_auto_clear=(room_id != current_room),
                        entry_node=entry_node,
                        carry_entry_obstacles=(room_id == current_room and entry_node == current_node),
                    )
                    locks_map = self._room_locks_map(world, room_id, escape_active=escape_active)
                    gkey = (
                        room_id,
                        entry_node,
                        inv_items_key,
                        eff_flags_key,
                        inv_ammo_key,
                        tuple(sorted(locks_map.items())),
                        cleared_obs,
                    )
                    cached = self._reach_cache.get(gkey)
                    if cached is None:
                        reach_kw: dict[str, Any] = {"door_locks": locks_map}
                        if cleared_obs:
                            reach_kw["cleared_obstacles"] = cleared_obs
                        cached = self.logic.reachable_in_room(room_id, entry_node, eff_inv, **reach_kw)
                        if len(self._reach_cache) > 8000:
                            self._reach_cache.clear()
                        self._reach_cache[gkey] = cached
                    local_reach_cache[key] = cached
            return local_reach_cache[key]

        # Full-graph Dijkstra from (current_room, current_node).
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

        start_state = (current_room, current_node, current_node)
        best_cost: dict[tuple[int, int, int], float] = {start_state: 0.0}
        state_res: dict[tuple[int, int, int], tuple[int, int, int, int, int]] = {
            start_state: (0, 0, 0, 0, 0)
        }
        parents: dict[tuple[int, int, int], tuple[tuple[int, int, int], GoalStep]] = {}
        heap: list[tuple[float, int, int, int]] = [(0.0, current_room, current_node, current_node)]

        escape_room_set = frozenset(self.escape_rooms)
        blocked_boss_rooms_reached: set[int] = set()

        while heap:
            cost, room_id, node_id, entry_node = heappop(heap)
            state = (room_id, node_id, entry_node)
            if cost > best_cost.get(state, float("inf")):
                continue
            cur_heat, cur_dmg, cur_m, cur_s, cur_pb = state_res[state]

            room = self.logic.by_snes_room_id(room_id)
            has_transitive = bool(getattr(room, "basic_strats", ())) if room is not None else False
            expand_intra = (node_id == entry_node) or (not has_transitive)
            reach = get_reach(room_id, node_id) if expand_intra else None

            if reach is not None:
                for target_id, node_reach in sorted(reach.reachable_nodes.items()):
                    if target_id == node_id:
                        continue
                    fails = max(
                        world.failed_attempts.get((room_id, node_id, target_id), 0),
                        world.failed_attempts.get((room_id, entry_node, target_id), 0),
                    )
                    if fails >= max_retries:
                        continue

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
                    pb_weight = 6.0 if "Bombs" not in inv_items_key else 2.0
                    risk_pen = (
                        active_stats.edge_risk_penalty(room_id, node_id, target_id)
                        if active_stats is not None
                        else 0.0
                    )
                    step_cost = (
                        1.0
                        + 0.001 * step_heat
                        + 0.005 * step_dmg
                        + 0.05 * ammo
                        + pb_weight * step_pb
                        + 2.5 * fails
                        + risk_pen
                    )
                    if escape_active and room_id in escape_room_set:
                        step_cost *= 0.85
                    next_cost = cost + step_cost
                    next_state = (room_id, target_id, entry_node)
                    if next_cost < best_cost.get(next_state, float("inf")):
                        best_cost[next_state] = next_cost
                        state_res[next_state] = (next_heat, next_dmg, next_m, next_s, next_pb)
                        target_node_model = room.nodes.get(target_id) if room is not None else None
                        target_lock = (
                            self._effective_door_lock(world, room_id, target_id, escape_active=escape_active)
                            if (target_node_model is not None and _is_traversable_door_node(target_node_model))
                            else None
                        )
                        parents[next_state] = (
                            state,
                            GoalStep(
                                room_id=room_id,
                                from_node=node_id,
                                to_node=target_id,
                                kind=world._intra_step_kind(target_node_model),
                                strat_names=tuple(
                                    str(s) for s in (getattr(node_reach, "strat_names", ()) or ())
                                ),
                                node_sub_type=_node_sub_type_for(
                                    room_id, target_id, target_node_model, live_lock=target_lock
                                ),
                            ),
                        )
                        heappush(heap, (next_cost, room_id, target_id, entry_node))

            # Expand inter-room door link.
            src_node_model = room.nodes.get(node_id) if room is not None else None
            can_originate = (
                src_node_model is not None and _is_traversable_door_node(src_node_model)
            ) if room is not None else True
            dest = world.door_links.get((room_id, node_id)) if can_originate else None
            if dest is not None:
                cross_fails = world.failed_attempts.get((room_id, node_id, node_id), 0)
                if cross_fails >= max_retries:
                    continue
                if not self._can_cross_door(world, room_id, node_id, inv, escape_active=escape_active)[0]:
                    continue
                dst_room, dst_node = dest
                # Avoid walking blindly into an unready boss room unless we're escaping.
                if (
                    not escape_active
                    and dst_room in combat_adapter.BOSS_ROOM_MAP
                    and dst_room != combat_adapter.ROOM_BOMB_TORIZO
                    and not combat_adapter.is_boss_defeated(
                        type("_S", (), {"boss_bits": ()})(), dst_room
                    )
                    and combat_adapter.BOSS_ROOM_MAP[dst_room].flag_name not in getattr(inv, "flags", frozenset())
                    and dst_room not in boss_ready_rooms
                ):
                    # Allow entering if it's only a refill away? No, refill before entering!
                    blocked_boss_rooms_reached.add(dst_room)
                    continue

                cross_risk_pen = (
                    active_stats.edge_risk_penalty(room_id, node_id, node_id)
                    if active_stats is not None
                    else 0.0
                )
                eff_door_lock = self._effective_door_lock(
                    world, room_id, node_id, escape_active=escape_active
                )
                # Intra-room reachability already accounts for the door lock's ammo cost
                # on the approach edge (entry -> door); only apply cross-door routing cost here.
                next_cost = (
                    cost
                    + CROSS_DOOR_COST
                    + 2.5 * cross_fails
                    + cross_risk_pen
                )
                if escape_active and dst_room in escape_room_set:
                    next_cost -= 0.15
                next_state = (dst_room, dst_node, dst_node)
                if next_cost < best_cost.get(next_state, float("inf")):
                    best_cost[next_state] = next_cost
                    state_res[next_state] = (cur_heat, cur_dmg, cur_m, cur_s, cur_pb)
                    src_sub_type = _node_sub_type_for(
                        room_id,
                        node_id,
                        src_node_model,
                        live_lock=eff_door_lock,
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
                    heappush(heap, (next_cost, dst_room, dst_node, dst_node))

        # Best reached state per (room_id, node_id).
        reached: dict[tuple[int, int], tuple[float, tuple[int, int, int]]] = {}
        for st, c in best_cost.items():
            key = (st[0], st[1])
            prev = reached.get(key)
            if prev is None or c < prev[0]:
                reached[key] = (c, st)

        def _reconstruct(st: tuple[int, int, int]) -> tuple[GoalStep, ...]:
            steps: list[GoalStep] = []
            cur = st
            while cur in parents:
                prev_st, step = parents[cur]
                steps.append(step)
                cur = prev_st
            steps.reverse()
            return tuple(steps)

        def _with_terminal_step(
            base_steps: tuple[GoalStep, ...],
            r: int,
            n: int,
            kind: str,
            sub_type: str,
        ) -> tuple[GoalStep, ...]:
            if not base_steps:
                return (GoalStep(room_id=r, from_node=n, to_node=n, kind=kind, node_sub_type=sub_type),)
            if base_steps[-1].room_id == r and base_steps[-1].kind != "cross_door":
                last = base_steps[-1]
                return base_steps[:-1] + (
                    GoalStep(
                        room_id=last.room_id,
                        from_node=last.from_node,
                        to_node=last.to_node,
                        kind=kind,
                        strat_names=last.strat_names,
                        node_sub_type=sub_type,
                    ),
                )
            return base_steps + (
                GoalStep(room_id=r, from_node=n, to_node=n, kind=kind, node_sub_type=sub_type),
            )

        # Compute reverse reachability back to Ship (0x91F8:n5) for safe-return check.
        can_return_to_ship: set[tuple[int, int]] = set()
        ship_return_res: dict[tuple[int, int], tuple[int, int, int, int, int]] = {}
        if not escape_active and require_safe_return:
            can_return_to_ship = self._compute_ship_return_set(
                world,
                inv,
                max_retries,
                get_reach,
                reached_nodes=frozenset(reached.keys()),
                local_reach_cache=local_reach_cache,
                current_pos=(current_room, current_node),
                out_return_res=ship_return_res,
            )

        # ------------------------------------------------------------------
        # 1. ESCAPE MODE: shortest path straight to Landing Site Ship n5.
        # ------------------------------------------------------------------
        if escape_active:
            ship_hit = reached.get((ROOM_LANDING_SITE, SHIP_NODE_ID))
            if ship_hit is not None:
                c, st = ship_hit
                steps = _with_terminal_step(_reconstruct(st), ROOM_LANDING_SITE, SHIP_NODE_ID, "escape_ship", "ship")
                return ExplorationPlan(
                    goal_kind="escape",
                    target_room=ROOM_LANDING_SITE,
                    target_node=SHIP_NODE_ID,
                    steps=steps,
                    cost=c,
                    reason="spoiler-guided escape to Landing Site Ship (0x91F8:n5)",
                    can_return=True,
                )
            return None

        flags = getattr(inv, "flags", frozenset())
        energy = int(getattr(inv, "energy", 99))
        max_energy = int(getattr(inv, "max_energy", 99))
        missiles = int(getattr(inv, "missiles", 0))
        max_missiles = int(getattr(inv, "max_missiles", 0))
        supers = int(getattr(inv, "supers", 0))
        max_supers = int(getattr(inv, "max_supers", 0))
        power_bombs = int(getattr(inv, "power_bombs", 0))
        max_power_bombs = int(getattr(inv, "max_power_bombs", 0))

        all_objs_done = all(obj in flags for obj in self.objectives)
        mb_done = bool(flags & _MOTHER_BRAIN_DEFEATED_FLAGS)
        undefeated_obj_rooms = [
            _FLAG_TO_BOSS_ROOM[f]
            for f in self.objectives
            if f not in flags and f in _FLAG_TO_BOSS_ROOM
        ]

        # Check if any REACHABLE undefeated objective boss (or MB when ready) only needs a refill.
        boss_refill_needed = False
        target_boss_rooms = [ROOM_MOTHER_BRAIN] if (all_objs_done and not mb_done) else undefeated_obj_rooms
        for br in target_boss_rooms:
            if (br in blocked_boss_rooms_reached or any(r == br for (r, _n) in reached)) and self._boss_needs_refill_only(br, inv):
                boss_refill_needed = True
                break
        # Also top up HP before entering a ready boss if currently below 75% max HP and < 350.
        ready_obj_boss_exists = any(
            br in boss_ready_rooms and any(r == br for (r, _n) in reached)
            for br in target_boss_rooms
        )
        if ready_obj_boss_exists and energy < min(max_energy, 350) and energy < int(max_energy * 0.75):
            boss_refill_needed = True

        needs_energy = (energy <= low_energy_threshold and energy < max_energy) or boss_refill_needed
        crit_energy = energy <= CRITICAL_ENERGY_THRESHOLD and energy < max_energy
        any_ammo_below = (
            (max_missiles > 0 and missiles < max_missiles)
            or (max_supers > 0 and supers < max_supers)
            or (max_power_bombs > 0 and power_bombs < max_power_bombs)
        )
        wants_refill = needs_energy or ((need_ammo_refill or boss_refill_needed) and any_ammo_below)

        # Priority tuple: (safety_tier, goal_tier, score_cost, room_id, node_id)
        #   goal_tier:
        #    -1 = critical survival refill
        #     0 = Mother Brain (when all objectives complete & ready) or boss-prep refill
        #     1 = core progression item (unique upgrades & first ammo packs)
        #     2 = ready objective boss (Kraid / Phantoon / Draygon / Ridley)
        #     3 = needed stock (ETank / ReserveTank / Super / Missile / PB) or non-crit refill
        #     4 = Maridia Tube break or ready mini-boss blocking progression
        #     5 = optional item / fallback uncollected item
        candidates: list[tuple[tuple[int, int, float, int, int], ExplorationPlan]] = []

        for (r, n), (node_cost, st) in sorted(reached.items()):
            room = self.logic.by_snes_room_id(r)
            if room is None:
                continue
            node = room.nodes.get(n)
            if node is None:
                continue
            self_fails = world.failed_attempts.get((r, n, n), 0)
            if self_fails >= max_retries:
                continue

            fwd_res = state_res.get(st, (0, 0, 0, 0, 0))
            ret_res = ship_return_res.get((r, n))
            rkind = _refill_kind_for(r, n, node)
            item_at_node = (
                self.item_locations.get((r, n))
                if (r, n) not in world.collected_items
                else None
            )
            roundtrip_pb_ok = True
            if (
                require_safe_return
                and ret_res is not None
                and rkind != "ship"
                and item_at_node not in ("PowerBomb", "Bombs")
            ):
                extra_pb = (
                    1
                    if (
                        r == ROOM_MARIDIA_TUBE
                        and n == MARIDIA_TUBE_NODE_ID
                        and FLAG_MARIDIA_TUBE_BROKEN not in flags
                    )
                    else 0
                )
                pb_need = fwd_res[4] + extra_pb + ret_res[4]
                pb_margin = (
                    1
                    if (
                        "Bombs" not in inv_items_key
                        and fwd_res[4] > 0
                        and ret_res[4] > 0
                        and max_power_bombs >= pb_need + 1
                    )
                    else 0
                )
                if pb_need + pb_margin > power_bombs:
                    roundtrip_pb_ok = False

            is_safe = (not require_safe_return) or (
                (r, n) in can_return_to_ship and roundtrip_pb_ok
            )
            is_active_boss = (
                r in combat_adapter.BOSS_ROOM_MAP
                and r in boss_ready_rooms
                and world._is_boss_room_active(r, inv, boss_ready_rooms)
                and not (
                    r == current_room
                    and world.failed_attempts.get((r, current_node, current_node), 0) >= max_retries
                )
            )
            if require_safe_return and not is_safe and is_active_boss and r != ROOM_MOTHER_BRAIN:
                # Defeating the boss unlocks its exit door(s) (e.g. Draygon n1->n2 or Bomb Torizo n1).
                if r == current_room or self._can_return_after_boss(
                    world,
                    r,
                    n,
                    inv,
                    max_retries,
                    get_reach,
                    can_return_to_ship,
                    ship_return_res=ship_return_res,
                ):
                    is_safe = True
            safety_tier = 0 if is_safe else 1
            if require_safe_return and safety_tier != 0:
                # Allow Mother Brain even if left exit is one-way (escape handles return!).
                if r != ROOM_MOTHER_BRAIN:
                    continue

            local_bonus = LOCAL_ROOM_BONUS if r == current_room else 0.0
            base_steps = _reconstruct(st)

            # A. Refills (critical, boss-prep, or low-energy/ammo).
            if rkind is not None and (r, n) not in world._refill_used_since_move:
                use_refill = False
                if rkind == "ship" and wants_refill:
                    use_refill = True
                elif rkind == "energy" and needs_energy:
                    use_refill = True
                elif rkind == "missile" and (need_ammo_refill or boss_refill_needed) and max_missiles > 0 and missiles < max_missiles:
                    use_refill = True
                if use_refill:
                    streak = world._refill_no_progress_streak.get((r, n), 0)
                    refill_dmg = state_res.get(st, (0, 0, 0, 0, 0))[1]
                    allow_streak = streak == 0 or (
                        streak == 1 and refill_dmg == 0 and needs_energy and energy <= max_energy - 25
                    )
                    if allow_streak:
                        if crit_energy and rkind in ("ship", "energy"):
                            gtier = -1
                        elif boss_refill_needed and (rkind == "ship" or (rkind == "energy" and energy < max_energy)):
                            gtier = 0
                        else:
                            gtier = 3
                        steps = _with_terminal_step(base_steps, r, n, "intra_refill", rkind)
                        dmg_pen = 0.4 * refill_dmg + (
                            100.0 if (refill_dmg > 0 and energy - refill_dmg < 20) else 0.0
                        )
                        streak_pen = 6.0 * streak
                        total_cost = node_cost + 2.5 * self_fails + dmg_pen + streak_pen
                        candidates.append(
                            (
                                (safety_tier, gtier, max(0.0, total_cost - local_bonus), r, n),
                                ExplorationPlan(
                                    goal_kind="utility",
                                    target_room=r,
                                    target_node=n,
                                    steps=steps,
                                    cost=total_cost,
                                    reason=f"guided refill {rkind} in {room.name} ({node_key(r, n)})",
                                    can_return=is_safe,
                                ),
                            )
                        )

            # B. Mother Brain & Objective Bosses.
            if is_active_boss:
                if r == ROOM_MOTHER_BRAIN:
                    gtier = 0
                elif r in undefeated_obj_rooms:
                    gtier = 2
                elif r in _MINI_BOSS_ROOMS:
                    # If currently inside a mini-boss room (e.g. Bomb Torizo locking the door),
                    # defeat the mini-boss immediately to unlock the room exit.
                    if r == current_room:
                        gtier = 1
                    else:
                        # Only target a mini-boss explicitly if it has an uncollected item or unvisited exit.
                        has_uncollected_inside = any(
                            (r, nid) in self.item_locations and (r, nid) not in world.collected_items
                            for nid in room.nodes
                        )
                        has_other_door = sum(
                            1 for nd in room.nodes.values() if _is_traversable_door_node(nd)
                        ) >= 2
                        if not (has_uncollected_inside or has_other_door):
                            gtier = 99
                        else:
                            gtier = 4
                else:
                    gtier = 99

                if gtier < 99:
                    boss_sub = _node_sub_type_for(r, n, node)
                    steps = _with_terminal_step(base_steps, r, n, "boss", boss_sub)
                    total_cost = node_cost + 2.5 * self_fails
                    candidates.append(
                        (
                            (0 if r == ROOM_MOTHER_BRAIN else safety_tier, gtier, max(0.0, total_cost - local_bonus), r, n),
                            ExplorationPlan(
                                goal_kind="boss",
                                target_room=r,
                                target_node=n,
                                steps=steps,
                                cost=total_cost,
                                reason=f"guided boss {room.name} ({node_key(r, n)})",
                                can_return=is_safe,
                            ),
                        )
                    )

            # C. Uncollected items scored by spoiler progression & combat stock need.
            if _is_item_node(node) and (r, n) not in world.collected_items:
                item_name = self.item_locations.get((r, n)) or world.seen_items.get((r, n)) or node.vanilla_item or "Nothing"
                sphere = self.item_spheres.get((r, n), 12)
                classified = self._classify_item_priority(
                    item_name, sphere, inv, risk_level=risk_level
                )
                if classified is not None:
                    gtier, bonus = classified
                    item_sub = _node_sub_type_for(r, n, node)
                    steps = _with_terminal_step(base_steps, r, n, "intra_item", item_sub)
                    total_cost = node_cost + 2.5 * self_fails
                    score = max(0.0, total_cost - local_bonus - bonus)
                    candidates.append(
                        (
                            (safety_tier, gtier, score, r, n),
                            ExplorationPlan(
                                goal_kind="item",
                                target_room=r,
                                target_node=n,
                                steps=steps,
                                cost=total_cost,
                                reason=f"guided collect {item_name} (S{sphere}) in {room.name} ({node_key(r, n)})",
                                can_return=is_safe,
                            ),
                        )
                    )

            # D. Maridia Tube break when Morph + PB available and tube intact.
            if (
                r == ROOM_MARIDIA_TUBE
                and n == MARIDIA_TUBE_NODE_ID
                and FLAG_MARIDIA_TUBE_BROKEN not in flags
                and "Morph" in getattr(inv, "items", frozenset())
                and fwd_res[4] + 1 <= power_bombs
            ):
                steps = _with_terminal_step(base_steps, r, n, "break_tube", "power_bomb")
                total_cost = node_cost + 2.5 * self_fails
                candidates.append(
                    (
                        (safety_tier, 4, max(0.0, total_cost - local_bonus), r, n),
                        ExplorationPlan(
                            goal_kind="event",
                            target_room=r,
                            target_node=n,
                            steps=steps,
                            cost=total_cost,
                            reason=f"guided break Maridia Tube ({node_key(r, n)})",
                            can_return=is_safe,
                        ),
                    )
                )

        if not candidates:
            # Fallback: allow any safe reachable non-Nothing item so we never deadlock on edge cases,
            # while still refusing one-way softlocks and round-trip PB deficits when require_safe_return=True.
            for (r, n), (node_cost, st) in sorted(reached.items()):
                if require_safe_return and (r, n) not in can_return_to_ship:
                    continue
                room = self.logic.by_snes_room_id(r)
                if room is None:
                    continue
                node = room.nodes.get(n)
                if node is None or not _is_item_node(node) or (r, n) in world.collected_items:
                    continue
                if world.failed_attempts.get((r, n, n), 0) >= max_retries:
                    continue
                item_name = self.item_locations.get((r, n)) or "Nothing"
                if item_name in _SKIP_ITEMS:
                    continue
                if require_safe_return and power_bombs < max_power_bombs and item_name not in ("PowerBomb", "Bombs"):
                    fb_fwd = state_res.get(st, (0, 0, 0, 0, 0))
                    fb_ret = ship_return_res.get((r, n))
                    if fb_ret is not None:
                        fb_need = fb_fwd[4] + fb_ret[4]
                        fb_margin = (
                            1
                            if (
                                "Bombs" not in inv_items_key
                                and fb_fwd[4] > 0
                                and fb_ret[4] > 0
                                and max_power_bombs >= fb_need + 1
                            )
                            else 0
                        )
                        if fb_need + fb_margin > power_bombs:
                            continue
                base_steps = _reconstruct(st)
                steps = _with_terminal_step(base_steps, r, n, "intra_item", _node_sub_type_for(r, n, node))
                candidates.append(
                    (
                        (0, 6, node_cost, r, n),
                        ExplorationPlan(
                            goal_kind="item",
                            target_room=r,
                            target_node=n,
                            steps=steps,
                            cost=node_cost,
                            reason=f"guided fallback {item_name} in {room.name} ({node_key(r, n)})",
                            can_return=not require_safe_return or (r, n) in can_return_to_ship,
                        ),
                    )
                )

        if not candidates:
            if active_stats is not None and not _ignore_stats:
                return self.choose_next_goal(
                    world,
                    current_room,
                    current_node,
                    inv,
                    boss_ready_rooms=boss_ready_rooms,
                    require_safe_return=require_safe_return,
                    max_retries=max_retries,
                    low_energy_threshold=low_energy_threshold,
                    need_ammo_refill=need_ammo_refill,
                    escape_active=escape_active,
                    execution_stats=None,
                    _ignore_stats=True,
                )
            return None

        candidates.sort(key=lambda item: item[0])
        return candidates[0][1]

    def _can_return_after_boss(
        self,
        world: BlindWorldGraph,
        boss_room: int,
        boss_node: int,
        inv: InventorySnapshotLike,
        max_retries: int,
        get_reach: Any,
        can_return_to_ship: set[tuple[int, int]],
        *,
        ship_return_res: Mapping[tuple[int, int], tuple[int, int, int, int, int]] | None = None,
    ) -> bool:
        """Return True if defeating the boss in ``boss_room`` opens a resource-safe path to Ship."""
        info = combat_adapter.BOSS_ROOM_MAP.get(boss_room)
        if info is None or not hasattr(inv, "with_flag"):
            return False
        inv_after = inv.with_flag(info.flag_name)
        has_varia = "Varia" in getattr(inv_after, "items", frozenset())
        effective_energy = int(
            getattr(
                inv_after,
                "effective_energy",
                int(getattr(inv_after, "energy", 99)) + int(getattr(inv_after, "reserve_energy", 0)),
            )
        )
        avail_m = _available_ammo(inv_after, "Missile")
        avail_s = _available_ammo(inv_after, "Super")
        avail_pb = _available_ammo(inv_after, "PowerBomb")

        def _combines_to_ship(
            node: tuple[int, int],
            ch: int,
            cd: int,
            cm: int,
            cs: int,
            cpb: int,
        ) -> bool:
            if node == (ROOM_LANDING_SITE, SHIP_NODE_ID):
                return True
            if node not in can_return_to_ship:
                return False
            rem = ship_return_res.get(node) if ship_return_res is not None else None
            if rem is None:
                return ch == 0 and cd == 0 and cm == 0 and cs == 0 and cpb == 0
            rh, rd, rm_a, rs_a, rpb_a = rem
            if cm + rm_a > avail_m or cs + rs_a > avail_s or cpb + rpb_a > avail_pb:
                return False
            return _energy_route_ok(
                effective_energy,
                has_varia=has_varia,
                heat_frames=ch + rh,
                energy_damage=cd + rd,
            )

        locks_map = self._room_locks_map(world, boss_room, escape_active=False)
        boss_reach = self.logic.reachable_in_room(boss_room, boss_node, inv_after, door_locks=locks_map)
        start_nodes: list[tuple[tuple[int, int], int, int, int, int, int]] = []
        room_model = self.logic.by_snes_room_id(boss_room)
        for nid, nr in boss_reach.reachable_nodes.items():
            sh = max(0, int(getattr(nr, "min_heat_frames", 0) or 0))
            sd = max(0, int(getattr(nr, "min_energy_damage", 0) or 0))
            sm, ss, spb = _ammo_breakdown(getattr(nr, "min_ammo", None))
            if sm > avail_m or ss > avail_s or spb > avail_pb:
                continue
            if not _energy_route_ok(effective_energy, has_varia=has_varia, heat_frames=sh, energy_damage=sd):
                continue
            if _combines_to_ship((boss_room, nid), sh, sd, sm, ss, spb):
                return True
            if room_model is not None:
                nd = room_model.nodes.get(nid)
                if nd is not None and _is_traversable_door_node(nd):
                    if world.failed_attempts.get((boss_room, nid, nid), 0) < max_retries:
                        if self._can_cross_door(world, boss_room, nid, inv_after, escape_active=False)[0]:
                            dst = world.door_links.get((boss_room, nid))
                            if dst is not None:
                                start_nodes.append((dst, sh, sd, sm, ss, spb))

        visited_cost: dict[tuple[int, int], int] = {(boss_room, boss_node): 0}
        queue: deque[tuple[int, int, int, int, int, int, int]] = deque()
        for sn, sh, sd, sm, ss, spb in start_nodes:
            if _combines_to_ship(sn, sh, sd, sm, ss, spb):
                return True
            e_cost = sd + (0 if (sh <= 0 or has_varia) else (sh + 3) // 4)
            if e_cost < visited_cost.get(sn, 10**9):
                visited_cost[sn] = e_cost
                queue.append((sn[0], sn[1], sh, sd, sm, ss, spb))

        while queue:
            r, n, cur_heat, cur_dmg, cur_m, cur_s, cur_pb = queue.popleft()
            if _combines_to_ship((r, n), cur_heat, cur_dmg, cur_m, cur_s, cur_pb):
                return True
            rm = self.logic.by_snes_room_id(r)
            if rm is None:
                continue
            r_reach = get_reach(r, n)
            if r_reach is None:
                continue
            for tn, nr in r_reach.reachable_nodes.items():
                step_heat = max(0, int(getattr(nr, "min_heat_frames", 0) or 0))
                step_dmg = max(0, int(getattr(nr, "min_energy_damage", 0) or 0))
                sm, ss, spb = _ammo_breakdown(getattr(nr, "min_ammo", None))
                nh, ndmg = cur_heat + step_heat, cur_dmg + step_dmg
                nm, ns, npb = cur_m + sm, cur_s + ss, cur_pb + spb
                if nm > avail_m or ns > avail_s or npb > avail_pb:
                    continue
                if not _energy_route_ok(effective_energy, has_varia=has_varia, heat_frames=nh, energy_damage=ndmg):
                    continue
                if _combines_to_ship((r, tn), nh, ndmg, nm, ns, npb):
                    return True
                nd = rm.nodes.get(tn)
                if nd is None or not _is_traversable_door_node(nd):
                    continue
                if world.failed_attempts.get((r, tn, tn), 0) >= max_retries:
                    continue
                if not self._can_cross_door(world, r, tn, inv_after, escape_active=False)[0]:
                    continue
                dst = world.door_links.get((r, tn))
                if dst is not None:
                    e_cost = ndmg + (0 if (nh <= 0 or has_varia) else (nh + 3) // 4)
                    if e_cost < visited_cost.get(dst, 10**9):
                        visited_cost[dst] = e_cost
                        queue.append((dst[0], dst[1], nh, ndmg, nm, ns, npb))
        return False

    def _compute_ship_return_set(
        self,
        world: BlindWorldGraph,
        inv: InventorySnapshotLike,
        max_retries: int,
        get_reach: Any,
        *,
        reached_nodes: frozenset[tuple[int, int]] | None = None,
        local_reach_cache: Mapping[tuple[int, int], Any] | None = None,
        current_pos: tuple[int, int] | None = None,
        out_return_res: dict[tuple[int, int], tuple[int, int, int, int, int]] | None = None,
    ) -> set[tuple[int, int]]:
        """Energy/ammo-aware reverse Dijkstra over the forward-reachable graph back to Ship."""
        anchors: set[tuple[int, int]] = {(ROOM_LANDING_SITE, SHIP_NODE_ID)}
        reached_by_room: dict[int, set[int]] = defaultdict(set)
        if reached_nodes is not None:
            for r, n in reached_nodes:
                reached_by_room[r].add(n)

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

        reverse_links: dict[tuple[int, int], list[tuple[int, int]]] = defaultdict(list)
        incoming_doors: dict[int, set[int]] = defaultdict(set)

        for (sr, sn), (dr, dn) in sorted(world.door_links.items()):
            if reached_nodes is not None and (sr, sn) not in reached_nodes:
                continue
            incoming_doors[dr].add(dn)
            if world.failed_attempts.get((sr, sn, sn), 0) >= max_retries:
                continue
            if not self._can_cross_door(world, sr, sn, inv, escape_active=False)[0]:
                continue
            reverse_links[(dr, dn)].append((sr, sn))

        _INF_RANK = (10**9, 10**9)
        best_rank: dict[tuple[int, int], tuple[int, int]] = {a: (0, 0) for a in sorted(anchors)}
        best_res: dict[tuple[int, int], tuple[int, int, int, int, int]] = {
            a: (0, 0, 0, 0, 0) for a in sorted(anchors)
        }
        # Heap: (e_cost, ammo_total, heat, dmg, m, s, pb, room_id, node_id)
        heap: list[tuple[int, int, int, int, int, int, int, int, int]] = [
            (0, 0, 0, 0, 0, 0, 0, a[0], a[1]) for a in sorted(anchors)
        ]
        while heap:
            e_cost, ammo_tot, r_heat, r_dmg, r_m, r_s, r_pb, rb, nb = heappop(heap)
            cur_rank = (e_cost, ammo_tot)
            if cur_rank > best_rank.get((rb, nb), _INF_RANK):
                continue
            for ra, na in reverse_links.get((rb, nb), ()):
                if cur_rank < best_rank.get((ra, na), _INF_RANK):
                    best_rank[(ra, na)] = cur_rank
                    best_res[(ra, na)] = (r_heat, r_dmg, r_m, r_s, r_pb)
                    heappush(heap, (e_cost, ammo_tot, r_heat, r_dmg, r_m, r_s, r_pb, ra, na))
            room_b = self.logic.by_snes_room_id(rb)
            if room_b is None:
                continue
            if reached_nodes is not None:
                cand_nodes = sorted(reached_by_room.get(rb, ()))
            else:
                cand_nodes = sorted(
                    set(incoming_doors.get(rb, ()))
                    | {
                        nid
                        for nid, nd in room_b.nodes.items()
                        if _is_item_node(nd) or nid == MARIDIA_TUBE_NODE_ID
                    }
                )
            nb_cached = local_reach_cache.get((rb, nb)) if local_reach_cache is not None else None
            for u in cand_nodes:
                if best_rank.get((rb, u), _INF_RANK) <= cur_rank:
                    continue
                u_nd = room_b.nodes.get(u)
                is_door = _is_traversable_door_node(u_nd) if u_nd is not None else False
                # Skip internal junction nodes that are neither doors, items, refills, bosses, nor current pose.
                if u_nd is not None and (rb, u) != current_pos:
                    is_item = _is_item_node(u_nd)
                    if not (
                        is_door
                        or (is_item and (rb, u) not in world.collected_items)
                        or _refill_kind_for(rb, u, u_nd) is not None
                        or (rb == ROOM_MARIDIA_TUBE and u == MARIDIA_TUBE_NODE_ID)
                        or rb in combat_adapter.BOSS_ROOM_MAP
                    ):
                        continue
                if world.failed_attempts.get((rb, u, nb), 0) >= max_retries:
                    continue

                step_heat = 0
                step_dmg = 0
                sm, ss, spb = 0, 0, 0
                shortcut_ok = False
                if nb_cached is not None and not is_door:
                    nr_fwd = nb_cached.reachable_nodes.get(u)
                    if (
                        nr_fwd is not None
                        and bool(getattr(nr_fwd, "return_to_entry", False))
                        and int(getattr(nr_fwd, "min_heat_frames", 0) or 0) == 0
                        and int(getattr(nr_fwd, "min_energy_damage", 0) or 0) == 0
                        and _ammo_cost(getattr(nr_fwd, "min_ammo", None)) == 0
                    ):
                        shortcut_ok = True

                if not shortcut_ok:
                    u_reach = get_reach(rb, u)
                    if u_reach is None or nb not in u_reach.reachable_nodes:
                        continue
                    nr_rev = u_reach.reachable_nodes[nb]
                    step_heat = max(0, int(getattr(nr_rev, "min_heat_frames", 0) or 0))
                    step_dmg = max(0, int(getattr(nr_rev, "min_energy_damage", 0) or 0))
                    sm, ss, spb = _ammo_breakdown(getattr(nr_rev, "min_ammo", None))

                nh = r_heat + step_heat
                ndmg = r_dmg + step_dmg
                nm = r_m + sm
                ns = r_s + ss
                npb = r_pb + spb
                if nm > avail_m or ns > avail_s or npb > avail_pb:
                    continue
                if not _energy_route_ok(
                    effective_energy,
                    has_varia=has_varia,
                    heat_frames=nh,
                    energy_damage=ndmg,
                ):
                    continue
                next_e_cost = ndmg + (0 if (nh <= 0 or has_varia) else (nh + 3) // 4)
                next_ammo_tot = nm + 3 * ns + 10 * npb
                next_rank = (next_e_cost, next_ammo_tot)
                if next_rank < best_rank.get((rb, u), _INF_RANK):
                    best_rank[(rb, u)] = next_rank
                    best_res[(rb, u)] = (nh, ndmg, nm, ns, npb)
                    heappush(heap, (next_e_cost, next_ammo_tot, nh, ndmg, nm, ns, npb, rb, u))
        if out_return_res is not None:
            out_return_res.update(best_res)
        return set(best_rank.keys())


__all__ = ["SpoilerGuide"]
