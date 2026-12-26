"""Unit and blind-simulation tests for ``super_metroid.maprando.world``."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
from typing import Any, Callable, Mapping

import pytest

from retro_harness.adventure.planner import PlanStatus
from super_metroid.maprando.world import (
    BlindWorldGraph,
    ExplorationPlan,
    FLAG_MOTHER_BRAIN,
    GoalStep,
    ROOM_LANDING_SITE,
    ROOM_MOTHER_BRAIN,
    can_open_door_lock,
    door_lock_requirement,
    node_key,
    parse_node_key,
)


# ---------------------------------------------------------------------------
# Lightweight stubs matching the super_metroid.maprando.logic contract
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class StubInventory:
    items: frozenset[str] = frozenset()
    flags: frozenset[str] = frozenset()
    energy: int = 99
    max_energy: int = 99
    reserve_energy: int = 0
    missiles: int = 0
    max_missiles: int = 0
    supers: int = 0
    max_supers: int = 0
    power_bombs: int = 0
    max_power_bombs: int = 0

    def with_item(self, name: str) -> StubInventory:
        missiles = self.missiles + (5 if name == "Missile" else 0)
        max_missiles = self.max_missiles + (5 if name == "Missile" else 0)
        supers = self.supers + (5 if name == "Super" else 0)
        max_supers = self.max_supers + (5 if name == "Super" else 0)
        pbs = self.power_bombs + (5 if name == "PowerBomb" else 0)
        max_pbs = self.max_power_bombs + (5 if name == "PowerBomb" else 0)
        max_e = self.max_energy + (100 if name == "ETank" else 0)
        e = self.energy + (100 if name == "ETank" else 0)
        return StubInventory(
            items=self.items | {name},
            flags=self.flags,
            energy=e,
            max_energy=max_e,
            reserve_energy=self.reserve_energy,
            missiles=missiles,
            max_missiles=max_missiles,
            supers=supers,
            max_supers=max_supers,
            power_bombs=pbs,
            max_power_bombs=max_pbs,
        )

    def with_flag(self, flag: str) -> StubInventory:
        return StubInventory(
            items=self.items,
            flags=self.flags | {flag},
            energy=self.energy,
            max_energy=self.max_energy,
            reserve_energy=self.reserve_energy,
            missiles=self.missiles,
            max_missiles=self.max_missiles,
            supers=self.supers,
            max_supers=self.max_supers,
            power_bombs=self.power_bombs,
            max_power_bombs=self.max_power_bombs,
        )

    def to_capabilities(self) -> frozenset[str]:
        caps = {f"sm:{item}" for item in self.items}
        caps |= {f"sm:{flag}" for flag in self.flags}
        return frozenset(caps)

    @property
    def effective_energy(self) -> int:
        return self.energy + self.reserve_energy


@dataclass(frozen=True)
class StubNode:
    node_id: int
    name: str
    node_type: str  # "door" | "item" | "event" | "utility" | "junction"
    node_sub_type: str = ""
    door_orientation: str | None = None
    door_ptr: int | None = None
    node_address: int | None = None
    screen_cells: tuple[tuple[int, int], ...] = ()
    vanilla_item: str | None = None
    locks: tuple[str, ...] = ()
    physics: str = "air"


@dataclass(frozen=True)
class StubRoom:
    maprando_id: int
    snes_room_id: int
    name: str
    area: str = "Crateria"
    subarea: str = "West"
    heated: bool = False
    width_screens: int = 1
    height_screens: int = 1
    nodes: dict[int, StubNode] = field(default_factory=dict)
    strats: tuple[Any, ...] = ()
    basic_strats: tuple[Any, ...] = ()
    item_coords_blocks: dict[int, tuple[int, int]] = field(default_factory=dict)


@dataclass(frozen=True)
class StubNodeReach:
    node_id: int
    can_return: bool = True
    min_heat_frames: int = 0
    min_ammo: dict[str, int] = field(default_factory=dict)
    strat_names: tuple[str, ...] = ("Base",)
    obstacles_cleared: frozenset[int] = frozenset()


@dataclass(frozen=True)
class StubRoomReachability:
    room_id: int
    entry_node_id: int
    reachable_nodes: dict[int, StubNodeReach]
    blocked_nodes: dict[int, tuple[str, ...]] = field(default_factory=dict)


# Edge predicate: (inv, door_locks) -> (reachable, can_return, missing_reqs, heat_frames)
EdgeRule = Callable[[StubInventory, Mapping[int, str]], tuple[bool, bool, tuple[str, ...], int]]


def _always_open(
    *, can_return: bool = True, heat_frames: int = 0
) -> EdgeRule:
    return lambda _inv, _locks: (True, can_return, (), heat_frames)


def _needs_items(
    *required: str,
    can_return_if: Callable[[StubInventory], bool] | None = None,
) -> EdgeRule:
    def _check(
        inv: StubInventory,
        _locks: Mapping[int, str],
    ) -> tuple[bool, bool, tuple[str, ...], int]:
        missing = tuple(item for item in required if item not in inv.items)
        if missing:
            return False, False, missing, 0
        can_ret = True if can_return_if is None else can_return_if(inv)
        return True, can_ret, (), 0

    return _check


class StubRoomLogicIndex:
    """Deterministic in-memory ``RoomLogicIndex`` for unit testing."""

    def __init__(self) -> None:
        self._by_snes: dict[int, StubRoom] = {}
        self._by_mr: dict[int, StubRoom] = {}
        # (room_id, from_node) -> list[(to_node, EdgeRule, strat_names)]
        self._rules: dict[tuple[int, int], list[tuple[int, EdgeRule, tuple[str, ...]]]] = {}

    def add_room(self, room: StubRoom) -> None:
        self._by_snes[room.snes_room_id] = room
        self._by_mr[room.maprando_id] = room

    def add_edge(
        self,
        room_id: int,
        from_node: int,
        to_node: int,
        rule: EdgeRule | None = None,
        *,
        bidirectional: bool = True,
        strat_names: tuple[str, ...] = ("Base",),
    ) -> None:
        edge_rule = rule or _always_open()
        self._rules.setdefault((room_id, from_node), []).append((to_node, edge_rule, strat_names))
        if bidirectional:
            self._rules.setdefault((room_id, to_node), []).append((from_node, edge_rule, strat_names))

    def by_snes_room_id(self, room_id: int) -> StubRoom | None:
        return self._by_snes.get(room_id)

    def by_maprando_id(self, mr_id: int) -> StubRoom | None:
        return self._by_mr.get(mr_id)

    def reachable_in_room(
        self,
        room_id: int,
        entry_node_id: int,
        inv: StubInventory,
        *,
        door_locks: Mapping[int, str] | None = None,
        cleared_obstacles: frozenset[int] = frozenset(),
    ) -> StubRoomReachability:
        del cleared_obstacles
        locks = door_locks or {}
        reachable: dict[int, StubNodeReach] = {entry_node_id: StubNodeReach(entry_node_id)}
        blocked: dict[int, tuple[str, ...]] = {}
        for target_id, rule, strat_names in self._rules.get((room_id, entry_node_id), ()):
            ok, can_ret, missing, heat = rule(inv, locks)
            if ok:
                prev = reachable.get(target_id)
                if prev is None or (can_ret and not prev.can_return) or (
                    can_ret == prev.can_return and heat < prev.min_heat_frames
                ):
                    reachable[target_id] = StubNodeReach(
                        node_id=target_id,
                        can_return=can_ret,
                        min_heat_frames=heat,
                        strat_names=strat_names,
                    )
                blocked.pop(target_id, None)
            elif target_id not in reachable:
                blocked[target_id] = missing
        return StubRoomReachability(
            room_id=room_id,
            entry_node_id=entry_node_id,
            reachable_nodes=reachable,
            blocked_nodes=blocked,
        )


# ---------------------------------------------------------------------------
# Unit tests
# ---------------------------------------------------------------------------


def test_node_key_roundtrip_and_validation() -> None:
    assert node_key(0x91F8, 4) == "0x91F8:n4"
    assert parse_node_key("0x91F8:n4") == (0x91F8, 4)
    assert node_key(0x0008, 12) == "0x0008:n12"
    assert parse_node_key("0x0008:n12") == (8, 12)

    with pytest.raises(ValueError):
        node_key(-1, 1)
    with pytest.raises(ValueError):
        parse_node_key("91F8:n4")
    with pytest.raises(ValueError):
        parse_node_key("0x91F8:4")
    with pytest.raises(ValueError):
        parse_node_key("0x91F8:nabc")


def test_door_lock_openability_and_requirements() -> None:
    empty = StubInventory()
    assert can_open_door_lock("blue", empty) == (True, ())
    assert can_open_door_lock("red", empty)[0] is False
    assert can_open_door_lock("green", empty) == (False, ("sm:supers",))
    assert can_open_door_lock("yellow", empty) == (False, ("sm:morph", "sm:power_bombs"))
    assert can_open_door_lock("charge", empty) == (False, ("sm:charge",))
    assert can_open_door_lock("ice", empty) == (False, ("sm:ice",))
    assert can_open_door_lock("wave", empty) == (False, ("sm:wave",))
    assert can_open_door_lock("spazer", empty) == (False, ("sm:spazer",))
    assert can_open_door_lock("plasma", empty) == (False, ("sm:plasma",))
    assert can_open_door_lock("wall", empty) == (False, ("sm:wall",))
    assert can_open_door_lock("gray", empty) == (False, ("sm:gray_door_unlocked",))

    with_missile = empty.with_item("Missile")
    assert can_open_door_lock("red", with_missile) == (True, ())
    assert can_open_door_lock("gadora", with_missile) == (True, ())
    assert can_open_door_lock("green", with_missile)[0] is False

    # Out of missiles when max_missiles > 0 blocks red door; < 5 missiles without supers also blocks red door.
    out_of_ammo = StubInventory(items=frozenset({"Missile"}), missiles=0, max_missiles=5)
    assert can_open_door_lock("red", out_of_ammo)[0] is False
    three_missiles = StubInventory(items=frozenset({"Missile"}), missiles=3, max_missiles=30, supers=0, max_supers=5)
    assert can_open_door_lock("red", three_missiles) == (False, ("sm:missiles",))
    five_missiles = StubInventory(items=frozenset({"Missile"}), missiles=5, max_missiles=30, supers=0, max_supers=5)
    assert can_open_door_lock("red", five_missiles) == (True, ())
    three_m_one_s = StubInventory(items=frozenset({"Missile", "Super"}), missiles=3, max_missiles=30, supers=1, max_supers=5)
    assert can_open_door_lock("red", three_m_one_s) == (True, ())

    # Yellow requires both Morph and PowerBomb.
    pb_only = empty.with_item("PowerBomb")
    assert can_open_door_lock("yellow", pb_only) == (False, ("sm:morph",))
    morph_and_pb = pb_only.with_item("Morph")
    assert can_open_door_lock("yellow", morph_and_pb) == (True, ())

    # Requirement integration matches retro_harness.adventure.progression.
    yellow_req = door_lock_requirement("yellow")
    assert not yellow_req.satisfied_by({"sm:power_bombs"})
    assert yellow_req.satisfied_by({"sm:morph", "sm:power_bombs"})
    red_req = door_lock_requirement("red")
    assert red_req.satisfied_by({"sm:missiles"})
    assert red_req.satisfied_by({"sm:supers"})


def test_blind_door_discovery_bidirectional_one_way_and_gray_shutdown() -> None:
    logic = StubRoomLogicIndex()
    room_a = StubRoom(
        1, 0x91F8, "Landing Site",
        nodes={
            1: StubNode(1, "Left Door", "door"),
            2: StubNode(2, "Sandpit Exit", "exit"),
        },
    )
    room_b = StubRoom(
        2, 0x92FD, "Parlor",
        nodes={1: StubNode(1, "Right Door", "door")},
    )
    room_c = StubRoom(
        3, 0xD461, "Sandpit Below",
        nodes={1: StubNode(1, "Top Entrance", "entrance")},
    )
    for r in (room_a, room_b, room_c):
        logic.add_room(r)
    logic.add_edge(0x91F8, 1, 2)

    world = BlindWorldGraph(logic)
    world.observe_room(0x91F8, 1, door_locks={1: "red", 2: "blue"})
    # Cross bidirectional door (after unlocking red door).
    world.observe_transition(0x91F8, 1, 0x92FD, 1)
    assert world.door_links[(0x91F8, 1)] == (0x92FD, 1)
    assert world.door_links[(0x92FD, 1)] == (0x91F8, 1)
    assert (0x91F8, 1) in world.opened_doors
    assert (0x92FD, 1) in world.opened_doors

    # One-way transition does NOT create a reverse link.
    world.observe_transition(0x91F8, 2, 0xD461, 1, one_way=True)
    assert world.door_links[(0x91F8, 2)] == (0xD461, 1)
    assert (0xD461, 1) not in world.door_links
    assert (0x91F8, 2) in world.one_way_links

    # If live PLM later reports gray lock shutting behind Samus, opened_doors is revoked.
    world.observe_room(0x92FD, 1, door_locks={1: "gray"})
    assert (0x92FD, 1) not in world.opened_doors
    assert world.door_locks[(0x92FD, 1)] == "gray"


def test_lock_blocking_item_pickup_and_automatic_backtracking() -> None:
    """Yellow/red/green door locks block -> item pickups trigger backtracking."""
    logic = StubRoomLogicIndex()
    r_hub = 0x91F8
    r_missile = 0x9201
    r_super = 0x9202
    r_pb = 0x9203
    r_vault = 0x9204

    logic.add_room(
        StubRoom(
            8, r_hub, "Landing Site",
            nodes={
                5: StubNode(5, "Ship", "utility", "ship"),
                2: StubNode(2, "Blue Door", "door"),
                3: StubNode(3, "Red Door", "door"),
                4: StubNode(4, "Green Door", "door"),
                6: StubNode(6, "Yellow Door", "door"),
            },
        )
    )
    for d in (2, 3, 4, 6):
        logic.add_edge(r_hub, 5, d)
        for d2 in (2, 3, 4, 6):
            if d != d2:
                logic.add_edge(r_hub, d, d2, bidirectional=False)

    logic.add_room(
        StubRoom(
            10, r_missile, "Missile Alcove",
            nodes={
                1: StubNode(1, "Door", "door"),
                2: StubNode(2, "Missile Item", "item"),
            },
        )
    )
    logic.add_edge(r_missile, 1, 2)

    logic.add_room(
        StubRoom(
            11, r_super, "Super Alcove",
            nodes={
                1: StubNode(1, "Door", "door"),
                2: StubNode(2, "Super Item", "item"),
            },
        )
    )
    logic.add_edge(r_super, 1, 2)

    logic.add_room(
        StubRoom(
            12, r_pb, "Power Bomb Chamber",
            nodes={
                1: StubNode(1, "Door", "door"),
                2: StubNode(2, "Morph Item", "item"),
                3: StubNode(3, "PB Item", "item"),
            },
        )
    )
    logic.add_edge(r_pb, 1, 2)
    logic.add_edge(r_pb, 1, 3)
    logic.add_edge(r_pb, 2, 3)

    logic.add_room(
        StubRoom(
            13, r_vault, "Space Jump Vault",
            nodes={
                1: StubNode(1, "Door", "door"),
                2: StubNode(2, "SpaceJump Item", "item"),
            },
        )
    )
    logic.add_edge(r_vault, 1, 2)

    # Hidden truth (world never sees this until Samus steps through).
    hidden_links = {
        (r_hub, 2): (r_missile, 1),
        (r_hub, 3): (r_super, 1),
        (r_hub, 4): (r_pb, 1),
        (r_hub, 6): (r_vault, 1),
    }
    hidden_items = {
        (r_missile, 2): "Missile",
        (r_super, 2): "Super",
        (r_pb, 2): "Morph",
        (r_pb, 3): "PowerBomb",
        (r_vault, 2): "SpaceJump",
    }

    world = BlindWorldGraph(logic)
    inv = StubInventory()
    cur_room, cur_node = r_hub, 5
    world.observe_room(
        r_hub,
        5,
        door_locks={2: "blue", 3: "red", 4: "green", 6: "yellow"},
    )

    # Step 1: only blue door 2 is openable; red/green/yellow are blocked.
    p1 = world.choose_next_goal(cur_room, cur_node, inv)
    assert p1 is not None
    assert p1.goal_kind == "door"
    assert (p1.target_room, p1.target_node) == (r_hub, 2)
    assert p1.steps == (
        GoalStep(r_hub, 5, 2, "intra_door", strat_names=("Base",)),
        GoalStep(r_hub, 2, 2, "cross_door", None, None),
    )
    assert (r_hub, 3) in world.blockers
    assert (r_hub, 4) in world.blockers
    assert (r_hub, 6) in world.blockers

    # Run blind exploration loop until SpaceJump is collected.
    collected_order: list[str] = []
    for _ in range(20):
        plan_obj = world.choose_next_goal(cur_room, cur_node, inv)
        if plan_obj is None:
            break
        for step in plan_obj.steps:
            if step.kind == "cross_door":
                dst_room, dst_node = hidden_links.get(
                    (step.room_id, step.from_node),
                    world.door_links.get((step.room_id, step.from_node), (-1, -1)),
                )
                assert dst_room != -1
                world.observe_transition(step.room_id, step.from_node, dst_room, dst_node)
                cur_room, cur_node = dst_room, dst_node
                world.observe_room(cur_room, cur_node)
            elif step.kind == "intra_item":
                cur_room, cur_node = step.room_id, step.to_node
                item_name = hidden_items[(cur_room, cur_node)]
                world.observe_item_collected(cur_room, cur_node, item_name)
                inv = inv.with_item(item_name)
                collected_order.append(item_name)
            else:
                cur_room, cur_node = step.room_id, step.to_node

    assert collected_order == ["Missile", "Super", "Morph", "PowerBomb", "SpaceJump"]
    assert not world.blockers

    # Even with 0 missiles now, already-opened red door (r_hub, 3) stays traversable!
    empty_ammo_inv = StubInventory(items=inv.items, missiles=0, max_missiles=5)
    route_back = world.plan_route(r_hub, 5, r_super, 2, empty_ammo_inv)
    assert route_back.status is PlanStatus.FOUND


def test_anti_softlock_avoids_unsafe_return_and_falls_back_only_when_allowed() -> None:
    """Mission-Impossible style pit drop (can_return=False) is avoided until safe."""
    logic = StubRoomLogicIndex()
    r_mi = 0x9900
    r_safe_neighbor = 0x9901

    logic.add_room(
        StubRoom(
            60, r_mi, "Mission Impossible Room",
            nodes={
                1: StubNode(1, "Left Door", "door"),
                2: StubNode(2, "Pit Item", "item"),
                3: StubNode(3, "Safe Side Door", "door"),
            },
        )
    )
    logic.add_room(
        StubRoom(
            8, 0x91F8, "Landing Site",
            nodes={2: StubNode(2, "Bottom Left Door", "door")},
        )
    )
    logic.add_room(
        StubRoom(
            61, r_safe_neighbor, "Safe Room",
            nodes={1: StubNode(1, "Door", "door")},
        )
    )
    # Pit item is reachable immediately, but can_return=True ONLY with Bombs!
    logic.add_edge(
        r_mi,
        1,
        2,
        rule=_needs_items(can_return_if=lambda inv: "Bombs" in inv.items),
        bidirectional=False,
    )
    logic.add_edge(r_mi, 1, 3)

    world = BlindWorldGraph(logic)
    world.observe_room(0x91F8, 2)
    world.observe_transition(0x91F8, 2, r_mi, 1)
    world.observe_room(r_mi, 1)
    inv = StubInventory()

    # With require_safe_return=True, Pit Item (can_return=False) is skipped in favor of Safe Door 3.
    p = world.choose_next_goal(r_mi, 1, inv, require_safe_return=True)
    assert p is not None
    assert p.goal_kind == "door"
    assert p.target_node == 3
    assert p.can_return is True

    # Explore Safe Door 3 -> dead-end Safe Room -> backtrack to Mission Impossible.
    world.observe_transition(r_mi, 3, r_safe_neighbor, 1)
    world.observe_room(r_safe_neighbor, 1)

    # Now ONLY Pit Item remains, and it has can_return=False:
    assert world.choose_next_goal(r_safe_neighbor, 1, inv, require_safe_return=True) is None

    # Last-resort mode (require_safe_return=False) allows it, clearly marked can_return=False.
    unsafe_plan = world.choose_next_goal(r_safe_neighbor, 1, inv, require_safe_return=False)
    assert unsafe_plan is not None
    assert unsafe_plan.goal_kind == "item"
    assert (unsafe_plan.target_room, unsafe_plan.target_node) == (r_mi, 2)
    assert unsafe_plan.can_return is False

    # Once Bombs are acquired, Pit Item becomes safely returnable and is chosen immediately!
    inv_bombs = inv.with_item("Bombs")
    safe_plan = world.choose_next_goal(r_safe_neighbor, 1, inv_bombs, require_safe_return=True)
    assert safe_plan is not None
    assert safe_plan.goal_kind == "item"
    assert (safe_plan.target_room, safe_plan.target_node) == (r_mi, 2)
    assert safe_plan.can_return is True


def test_dijkstra_preserves_safe_path_over_cheaper_unsafe_shortcut() -> None:
    """A cheaper one-way shortcut must not mask a slightly longer safe path."""
    logic = StubRoomLogicIndex()
    r = 0x9A00
    logic.add_room(
        StubRoom(
            90, r, "Two-Path Room",
            nodes={
                1: StubNode(1, "Entry", "door"),
                2: StubNode(2, "Safe Junction", "junction"),
                3: StubNode(3, "Item", "item"),
            },
        )
    )
    # Direct path 1->3 is 1 hop (cost 1.0) but one-way (can_return=False).
    logic.add_edge(r, 1, 3, rule=_always_open(can_return=False), bidirectional=False)
    # Longer path 1->2->3 is 2 hops (cost 2.0) and safely returnable!
    logic.add_edge(r, 1, 2, rule=_always_open(can_return=True))
    logic.add_edge(r, 2, 3, rule=_always_open(can_return=True))

    world = BlindWorldGraph(logic)
    world.observe_room(r, 1)
    p = world.choose_next_goal(r, 1, StubInventory(), require_safe_return=True)
    assert p is not None
    assert p.can_return is True
    assert p.steps == (
        GoalStep(r, 1, 2, "intra_waypoint", strat_names=("Base",)),
        GoalStep(r, 2, 3, "intra_item", strat_names=("Base",)),
    )


def test_execution_failure_backoff_and_reset_on_inventory_gain() -> None:
    logic = StubRoomLogicIndex()
    r = 0x9B00
    logic.add_room(
        StubRoom(
            91, r, "Backoff Room",
            nodes={
                1: StubNode(1, "Start", "utility"),
                2: StubNode(2, "Hard Door", "door"),
                3: StubNode(3, "Alt Door", "door"),
            },
        )
    )
    logic.add_edge(r, 1, 2)
    logic.add_edge(r, 1, 3)

    world = BlindWorldGraph(logic)
    world.observe_room(r, 1)
    inv = StubInventory()

    # Initially tie-breaks to lower node_id (Door 2).
    p0 = world.choose_next_goal(r, 1, inv, max_retries=3)
    assert p0 is not None and p0.target_node == 2

    # 1 failure on (1 -> 2) increases its cost, so explorer switches to Alt Door 3!
    assert world.observe_execution_failure(r, 1, 2) == 1
    p1 = world.choose_next_goal(r, 1, inv, max_retries=3)
    assert p1 is not None and p1.target_node == 3

    # Fail both doors to max_retries -> explorer backs off completely (returns None).
    world.observe_execution_failure(r, 1, 2)
    world.observe_execution_failure(r, 1, 2)
    for _ in range(3):
        world.observe_execution_failure(r, 1, 3)
    assert world.choose_next_goal(r, 1, inv, max_retries=3) is None

    # Acquiring an upgrade resets failure backoff -> Door 2 is retried!
    world.reset_failures_on_inventory_gain()
    p_retry = world.choose_next_goal(r, 1, inv.with_item("SpaceJump"), max_retries=3)
    assert p_retry is not None and p_retry.target_node == 2


def test_boss_room_priority_and_mother_brain_objective_gating() -> None:
    logic = StubRoomLogicIndex()
    r_hub = 0x91F8
    r_kraid = 0xA59F
    r_mb = ROOM_MOTHER_BRAIN

    logic.add_room(
        StubRoom(
            8, r_hub, "Hub",
            nodes={
                1: StubNode(1, "To Kraid", "door"),
                2: StubNode(2, "To MB", "door"),
            },
        )
    )
    logic.add_edge(r_hub, 1, 2)
    logic.add_room(
        StubRoom(
            84, r_kraid, "Kraid Room",
            nodes={
                1: StubNode(1, "Entry", "door"),
                2: StubNode(2, "Kraid", "event", "boss"),
            },
        )
    )
    logic.add_edge(r_kraid, 1, 2)
    logic.add_room(
        StubRoom(
            238, r_mb, "Mother Brain Room",
            nodes={
                1: StubNode(1, "Entry", "door"),
                2: StubNode(2, "Mother Brain", "event", "boss"),
            },
        )
    )
    logic.add_edge(r_mb, 1, 2)

    world = BlindWorldGraph(logic)
    world.observe_room(r_hub, 1)
    world.observe_transition(r_hub, 1, r_kraid, 1)
    world.observe_transition(r_hub, 2, r_mb, 1)

    inv = StubInventory()
    # Mother Brain is NOT active yet even if passed in boss_ready_rooms (0/4 bosses).
    p_none = world.choose_next_goal(r_hub, 1, inv, boss_ready_rooms=frozenset({r_mb}))
    assert p_none is None

    # Kraid IS active when included in boss_ready_rooms.
    p_kraid = world.choose_next_goal(r_hub, 1, inv, boss_ready_rooms=frozenset({r_kraid, r_mb}))
    assert p_kraid is not None
    assert p_kraid.goal_kind == "boss"
    assert (p_kraid.target_room, p_kraid.target_node) == (r_kraid, 2)
    assert p_kraid.steps[-1].kind == "boss"

    # After all 4 bosses are defeated, Mother Brain still requires combat readiness.
    inv_all4 = (
        inv.with_flag("f_DefeatedKraid")
        .with_flag("f_DefeatedPhantoon")
        .with_flag("f_DefeatedDraygon")
        .with_flag("f_DefeatedRidley")
    )
    assert world.choose_next_goal(r_hub, 1, inv_all4, boss_ready_rooms=frozenset({r_kraid})) is None

    # With all 4 objectives AND Mother Brain ready, Mother Brain is selected.
    p_mb = world.choose_next_goal(r_hub, 1, inv_all4, boss_ready_rooms=frozenset({r_kraid, r_mb}))
    assert p_mb is not None
    assert p_mb.goal_kind == "boss"
    assert (p_mb.target_room, p_mb.target_node) == (r_mb, 2)

    # Once Mother Brain is defeated (canonical or legacy flag), no boss goals remain.
    inv_done = inv_all4.with_flag(FLAG_MOTHER_BRAIN)
    assert world.choose_next_goal(r_hub, 1, inv_done, boss_ready_rooms=frozenset({r_kraid, r_mb})) is None
    inv_done_legacy = inv_all4.with_flag("f_BeatSuperMetroid")
    assert world.choose_next_goal(r_hub, 1, inv_done_legacy, boss_ready_rooms=frozenset({r_kraid, r_mb})) is None


def test_adventure_planner_export_and_frontier_blockers() -> None:
    logic = StubRoomLogicIndex()
    r1, r2 = 0x91F8, 0x9200
    logic.add_room(
        StubRoom(
            8, r1, "Landing Site",
            nodes={
                5: StubNode(5, "Ship", "utility"),
                4: StubNode(4, "Right Door", "door"),
                6: StubNode(6, "High Ledge Item", "item"),
            },
        )
    )
    logic.add_edge(r1, 5, 4)
    logic.add_edge(r1, 5, 6, rule=_needs_items("SpaceJump"))
    logic.add_room(
        StubRoom(
            71, r2, "Spazer Room",
            nodes={
                1: StubNode(1, "Left Door", "door"),
                2: StubNode(2, "Item", "item"),
            },
        )
    )
    logic.add_edge(r2, 1, 2)

    world = BlindWorldGraph(logic)
    world.observe_room(r1, 5, door_locks={4: "yellow"})
    # Suppose we know the link exists from an external observation, but door 4 is still yellow.
    world.door_links[(r1, 4)] = (r2, 1)
    world.visited_rooms.add(r2)

    empty = StubInventory()
    # Route to High Ledge Item is blocked by SpaceJump -> FrontierBlocker reported by planner.
    res_item = world.plan_route(r1, 5, r1, 6, empty)
    assert res_item.status is PlanStatus.UNREACHABLE
    assert len(res_item.frontier_blockers) >= 1
    assert any(b.target_id == node_key(r1, 6) for b in res_item.frontier_blockers)

    # Route across yellow door is blocked until Morph + PowerBomb.
    res_door = world.plan_route(r1, 5, r2, 2, empty)
    assert res_door.status is PlanStatus.UNREACHABLE
    assert any(b.source_id == node_key(r1, 4) and b.target_id == node_key(r2, 1) for b in res_door.frontier_blockers)

    inv_ready = empty.with_item("Morph").with_item("PowerBomb").with_item("SpaceJump")
    res_door_ok = world.plan_route(r1, 5, r2, 2, inv_ready)
    assert res_door_ok.status is PlanStatus.FOUND
    assert [e.edge_id for e in res_door_ok.path] == [
        f"intra:{node_key(r1, 5)}->{node_key(r1, 4)}",
        f"door:{node_key(r1, 4)}->{node_key(r2, 1)}",
        f"intra:{node_key(r2, 1)}->{node_key(r2, 2)}",
    ]


def test_serialization_roundtrip_and_frontier_summary() -> None:
    logic = StubRoomLogicIndex()
    r1, r2 = 0x91F8, 0x9200
    logic.add_room(
        StubRoom(
            8, r1, "Landing Site",
            nodes={
                5: StubNode(5, "Ship", "utility"),
                2: StubNode(2, "Left Door", "door"),
                4: StubNode(4, "Right Door", "door"),
            },
        )
    )
    logic.add_edge(r1, 5, 2)
    logic.add_edge(r1, 5, 4)
    logic.add_room(
        StubRoom(
            71, r2, "Spazer Room",
            nodes={
                1: StubNode(1, "Left Door", "door"),
                2: StubNode(2, "Item", "item"),
            },
        )
    )
    logic.add_edge(r2, 1, 2)

    world = BlindWorldGraph(logic)
    world.observe_room(r1, 5, door_locks={2: "blue", 4: "yellow"})
    world.observe_transition(r1, 2, r2, 1)
    world.observe_room(r2, 1, visible_items={2: "SpaceJump"})
    world.observe_item_collected(r2, 2, "SpaceJump")
    world.observe_execution_failure(r1, 5, 4)

    inv = StubInventory().with_item("SpaceJump")
    world.choose_next_goal(r2, 1, inv)

    payload = json.dumps(world.to_dict())
    restored = BlindWorldGraph.from_dict(json.loads(payload), logic)

    assert restored.visited_rooms == world.visited_rooms
    assert restored.door_links == world.door_links
    assert restored.one_way_links == world.one_way_links
    assert restored.door_locks == world.door_locks
    assert restored.opened_doors == world.opened_doors
    assert restored.collected_items == world.collected_items
    assert restored.seen_items == world.seen_items
    assert restored.failed_attempts == world.failed_attempts
    assert restored.blockers == world.blockers
    assert restored.objectives == world.objectives

    summary = restored.frontier_summary(inv)
    assert summary["visited_room_count"] == 2
    assert summary["collected_item_count"] == 1
    assert len(summary["unexplored_locked_doors"]) == 1
    assert summary["unexplored_locked_doors"][0]["node_key"] == node_key(r1, 4)
    assert summary["unexplored_locked_doors"][0]["lock"] == "yellow"
    assert summary["blocked_doors"][0]["node_key"] == node_key(r1, 4)


# ---------------------------------------------------------------------------
# Integration test with real RoomLogicIndex + hidden-world Seeds 1..5 simulator
# ---------------------------------------------------------------------------


def _load_real_logic():
    try:
        from super_metroid.maprando.logic import InventorySnapshot, RoomLogicIndex
    except ImportError:
        return None, None
    return RoomLogicIndex, InventorySnapshot


class _HiddenSpoilerWorld:
    """Strictly blind simulator backed by spoiler.json.

    The explorer NEVER sees this object. It only receives room observations
    upon entering a room and door destinations upon stepping through a door.
    """

    def __init__(self, spoiler_path: Path, logic: Any) -> None:
        raw = json.loads(spoiler_path.read_text())
        self.logic = logic
        self._mr_to_snes: dict[int, int] = {}
        for room_entry in raw["game_data"]["rooms"]:
            mr_id = int(room_entry["room_id"])
            model = logic.by_maprando_id(mr_id)
            if model is not None:
                self._mr_to_snes[mr_id] = model.snes_room_id

        start = raw["start_location"]
        self.start_room = self._mr_to_snes[int(start["room_id"])]
        self.start_node = int(start["node_id"])

        verts = raw["game_data"]["vertices"]
        self.door_links: dict[tuple[int, int], tuple[int, int]] = {}
        for link in raw["game_data"]["links"]:
            if link.get("strat_name") == "Base (Cross Room)":
                v1 = verts[link["from_vertex_id"]]
                v2 = verts[link["to_vertex_id"]]
                r1 = self._mr_to_snes.get(int(v1["room_id"]))
                r2 = self._mr_to_snes.get(int(v2["room_id"]))
                if r1 is not None and r2 is not None:
                    self.door_links[(r1, int(v1["node_id"]))] = (r2, int(v2["node_id"]))

        self.door_locks: dict[tuple[int, int], str] = {}
        for step in raw["details"]:
            for door in step.get("doors", ()):
                loc = door["location"]
                r = self._mr_to_snes.get(int(loc["room_id"]))
                if r is not None:
                    key = (r, int(loc["node_id"]))
                    color = str(door["door_type"]).lower()
                    self.door_locks[key] = color
                    partner = self.door_links.get(key)
                    if partner is not None and partner not in self.door_locks:
                        self.door_locks[partner] = color

        self.items: dict[tuple[int, int], str] = {}
        for item_entry in raw["all_items"]:
            loc = item_entry["location"]
            r = self._mr_to_snes.get(int(loc["room_id"]))
            if r is not None:
                self.items[(r, int(loc["node_id"]))] = str(item_entry["item"])

    def locks_in_room(self, room_id: int) -> dict[int, str]:
        return {n: c for (r, n), c in self.door_locks.items() if r == room_id}

    def items_in_room(self, room_id: int) -> dict[int, str]:
        return {n: name for (r, n), name in self.items.items() if r == room_id}


def _simulate_blind_exploration(
    spoiler_path: Path,
    logic: Any,
    inv_cls: Any,
    *,
    max_goals: int = 80,
) -> tuple[BlindWorldGraph, Any, list[tuple[int, int, str]], list[ExplorationPlan]]:
    sim = _HiddenSpoilerWorld(spoiler_path, logic)
    world = BlindWorldGraph(logic)
    inv = inv_cls(
        items=frozenset(),
        flags=frozenset(),
        energy=99,
        max_energy=99,
        reserve_energy=0,
        missiles=0,
        max_missiles=0,
        supers=0,
        max_supers=0,
        power_bombs=0,
        max_power_bombs=0,
    )
    cur_room, cur_node = sim.start_room, sim.start_node
    world.observe_room(
        cur_room,
        cur_node,
        door_locks=sim.locks_in_room(cur_room),
        visible_items=sim.items_in_room(cur_room),
    )

    picked: list[tuple[int, int, str]] = []
    plans: list[ExplorationPlan] = []

    for _ in range(max_goals):
        plan_obj = world.choose_next_goal(cur_room, cur_node, inv, require_safe_return=True)
        if plan_obj is None:
            break
        plans.append(plan_obj)
        assert plan_obj.can_return is True

        for step in plan_obj.steps:
            if step.kind == "cross_door":
                dest = sim.door_links.get((step.room_id, step.from_node))
                if dest is None:
                    world.observe_execution_failure(step.room_id, step.from_node, step.from_node)
                    break
                dst_room, dst_node = dest
                reverse = sim.door_links.get((dst_room, dst_node)) == (step.room_id, step.from_node)
                world.observe_transition(
                    step.room_id,
                    step.from_node,
                    dst_room,
                    dst_node,
                    bidirectional=reverse,
                )
                cur_room, cur_node = dst_room, dst_node
                world.observe_room(
                    cur_room,
                    cur_node,
                    door_locks=sim.locks_in_room(cur_room),
                    visible_items=sim.items_in_room(cur_room),
                )
            elif step.kind == "intra_item":
                cur_room, cur_node = step.room_id, step.to_node
                item_name = sim.items.get((cur_room, cur_node), "Nothing")
                world.observe_item_collected(cur_room, cur_node, item_name)
                if item_name != "Nothing":
                    inv = inv.with_item(item_name)
                    world.reset_failures_on_inventory_gain()
                picked.append((cur_room, cur_node, item_name))
            else:
                cur_room, cur_node = step.room_id, step.to_node

    return world, inv, picked, plans


def test_blind_simulated_exploration_seeds_1_to_5() -> None:
    """Blind exploration on real Seeds 1..5 using spoiler.json ONLY as hidden simulator."""
    RoomLogicIndex, InventorySnapshot = _load_real_logic()
    if RoomLogicIndex is None or InventorySnapshot is None:
        pytest.skip("super_metroid.maprando.logic not yet installed")

    repo_root = Path(__file__).resolve().parents[3]
    seed_paths = [repo_root / "roms" / "maprando" / f"seed_{i}" / "spoiler.json" for i in range(1, 6)]
    if not all(p.is_file() for p in seed_paths):
        pytest.skip("roms/maprando/seed_1..5/spoiler.json not available locally")

    logic = RoomLogicIndex.load_default()
    landing_snes = logic.by_maprando_id(8).snes_room_id
    mission_impossible_snes = logic.by_maprando_id(60).snes_room_id

    for idx, spoiler_path in enumerate(seed_paths, start=1):
        world, inv, picked, plans = _simulate_blind_exploration(
            spoiler_path,
            logic,
            InventorySnapshot,
            max_goals=60,
        )
        picked_names = {name for _, _, name in picked}

        # Every plan executed under require_safe_return=True must guarantee safe return.
        assert all(p.can_return for p in plans)

        # Seeds 1, 2, 4, 5 (and 3) all have SpaceJump as Logic Step 1 item.
        if idx in (1, 2, 4, 5):
            assert "SpaceJump" in picked_names, f"Seed {idx} failed to find SpaceJump (got {picked_names})"

        # Seed 2: Landing Site Bottom Left leads to Mission Impossible; must never collect
        # Mission Impossible's item before having Bombs.
        if idx == 2:
            has_bombs = False
            for room_id, _node_id, item_name in picked:
                if room_id == mission_impossible_snes:
                    assert has_bombs, "Seed 2 entered Mission Impossible item without Bombs!"
                if item_name == "Bombs":
                    has_bombs = True

        # Seed 3: Landing Site Bottom Right (node 4) is a yellow door -> must never cross it
        # before acquiring Morph + PowerBomb.
        if idx == 3:
            assert world.door_locks.get((landing_snes, 4)) in ("yellow", "blue")
            if (landing_snes, 4) not in world.opened_doors:
                assert (landing_snes, 4) in world.blockers


# ---------------------------------------------------------------------------
# New planner upgrades: strat metadata, refills, local bonus, retries, summary
# ---------------------------------------------------------------------------


def test_goal_step_strat_names_and_node_sub_type_metadata() -> None:
    logic = StubRoomLogicIndex()
    r_hub = 0x91F8  # Landing Site
    logic.add_room(
        StubRoom(
            8,
            r_hub,
            "Landing Site",
            nodes={
                5: StubNode(5, "Ship", "utility", ""),  # intentionally blank -> still "ship"!
                6: StubNode(6, "Elevator", "door", "elevator"),
                7: StubNode(7, "Ledge Item", "item", "chozo"),
            },
        )
    )
    logic.add_edge(r_hub, 5, 6, strat_names=("Shinespark", "WallJump"))
    logic.add_edge(r_hub, 5, 7, strat_names=("WallJumpClimb",))

    world = BlindWorldGraph(logic)
    world.observe_room(r_hub, 5)
    inv = StubInventory()

    # Item step carries strat_names and node_sub_type ("chozo").
    p_item = world.choose_next_goal(r_hub, 5, inv)
    assert p_item is not None
    assert p_item.goal_kind == "item"
    assert p_item.steps[0].strat_names == ("WallJumpClimb",)
    assert p_item.steps[0].node_sub_type == "chozo"

    # After collecting item, elevator door step carries strat_names and "elevator" subtype.
    world.observe_item_collected(r_hub, 7, "SpaceJump")
    p_elev = world.choose_next_goal(r_hub, 5, inv.with_item("SpaceJump"))
    assert p_elev is not None
    assert p_elev.goal_kind == "door"
    assert p_elev.steps[0].strat_names == ("Shinespark", "WallJump")
    assert p_elev.steps[0].node_sub_type == "elevator"
    assert p_elev.steps[1].kind == "cross_door"
    assert p_elev.steps[1].node_sub_type == "elevator"

    # Ship node (0x91F8:n5) is tracked with refill kind "ship" even if stub omitted node_sub_type.
    assert world.known_refills[(r_hub, 5)] == "ship"


def test_refill_and_ship_healing_priority_and_anti_loop_guard() -> None:
    logic = StubRoomLogicIndex()
    r_hub = 0x91F8
    r_kraid = 0xA59F
    r_recharge = 0xA641

    logic.add_room(
        StubRoom(
            8,
            r_hub,
            "Landing Site",
            nodes={
                5: StubNode(5, "Ship", "utility", "ship"),
                2: StubNode(2, "Door to Recharge", "door", "blue"),
                3: StubNode(3, "Unexplored Door", "door", "blue"),
                4: StubNode(4, "Nearby Item", "item", "visible"),
            },
        )
    )
    logic.add_edge(r_hub, 2, 5)
    logic.add_edge(r_hub, 2, 3)
    logic.add_edge(r_hub, 2, 4)

    logic.add_room(
        StubRoom(
            85,
            r_recharge,
            "Kraid Recharge Station",
            nodes={
                1: StubNode(1, "Left Door", "door", "blue"),
                2: StubNode(2, "Energy Refill", "utility", "energy"),
                3: StubNode(3, "Missile Refill", "utility", "missile"),
                4: StubNode(4, "Door to Kraid", "door", "blue"),
            },
        )
    )
    logic.add_edge(r_recharge, 1, 2)
    logic.add_edge(r_recharge, 1, 3)
    logic.add_edge(r_recharge, 1, 4)

    logic.add_room(
        StubRoom(
            84,
            r_kraid,
            "Kraid Room",
            nodes={
                1: StubNode(1, "Entry", "door", "blue"),
                2: StubNode(2, "Kraid", "event", "boss"),
            },
        )
    )
    logic.add_edge(r_kraid, 1, 2)

    world = BlindWorldGraph(logic)
    world.observe_room(r_hub, 2)
    world.observe_transition(r_hub, 2, r_recharge, 1)
    world.observe_transition(r_recharge, 4, r_kraid, 1)

    assert world.known_refills == {
        (r_hub, 5): "ship",
        (r_recharge, 2): "energy",
        (r_recharge, 3): "missile",
    }

    # 1. Critically low energy (25 <= 30): beats even uncollected reachable item!
    crit_inv = StubInventory(energy=25, max_energy=199)
    p_crit = world.choose_next_goal(r_hub, 2, crit_inv, boss_ready_rooms=frozenset({r_kraid}))
    assert p_crit is not None
    assert p_crit.goal_kind == "utility"
    assert (p_crit.target_room, p_crit.target_node) == (r_hub, 5)
    assert p_crit.steps[-1].kind == "intra_refill"
    assert p_crit.steps[-1].node_sub_type == "ship"

    # 2. Anti-loop guard: once Ship refill is used without moving, Ship is skipped.
    world.observe_refill_used(r_hub, 5)
    p_after_ship = world.choose_next_goal(r_hub, 5, crit_inv)
    assert p_after_ship is not None
    assert (p_after_ship.target_room, p_after_ship.target_node) != (r_hub, 5)

    # Moving to another room clears the refill guard.
    world.observe_room(r_recharge, 1)

    # 3. Non-critical low energy (35 <= 40): item beats refill, refill beats doors & bosses.
    low_inv = StubInventory(energy=35, max_energy=199)
    p_item_first = world.choose_next_goal(r_hub, 2, low_inv, boss_ready_rooms=frozenset({r_kraid}))
    assert p_item_first is not None and p_item_first.goal_kind == "item"

    world.observe_item_collected(r_hub, 4, "ETank")
    p_refill_before_door = world.choose_next_goal(
        r_recharge, 1, low_inv, boss_ready_rooms=frozenset({r_kraid})
    )
    assert p_refill_before_door is not None
    assert p_refill_before_door.goal_kind == "utility"
    assert (p_refill_before_door.target_room, p_refill_before_door.target_node) == (r_recharge, 2)
    assert p_refill_before_door.steps[-1].kind == "intra_refill"
    assert p_refill_before_door.steps[-1].node_sub_type == "energy"

    # 4. Ammo refill when need_ammo_refill=True and missiles < max: picks missile refill ahead of boss/door.
    ammo_low = StubInventory(energy=199, max_energy=199, missiles=2, max_missiles=15)
    p_ammo = world.choose_next_goal(
        r_recharge,
        1,
        ammo_low,
        boss_ready_rooms=frozenset({r_kraid}),
        need_ammo_refill=True,
    )
    assert p_ammo is not None
    assert p_ammo.goal_kind == "utility"
    assert (p_ammo.target_room, p_ammo.target_node) == (r_recharge, 3)
    assert p_ammo.steps[-1].kind == "intra_refill"
    assert p_ammo.steps[-1].node_sub_type == "missile"

    # Full ammo + full energy: never triggers refill even if need_ammo_refill=True.
    full_inv = StubInventory(energy=199, max_energy=199, missiles=15, max_missiles=15)
    p_full = world.choose_next_goal(
        r_recharge,
        1,
        full_inv,
        boss_ready_rooms=frozenset({r_kraid}),
        need_ammo_refill=True,
    )
    assert p_full is not None and p_full.goal_kind == "door"


def test_local_room_exploration_preference_avoids_premature_backtracking() -> None:
    logic = StubRoomLogicIndex()
    r_a = 0x91F8
    r_b = 0x95FF

    logic.add_room(
        StubRoom(
            8,
            r_a,
            "Landing Site",
            nodes={
                1: StubNode(1, "Door to B", "door"),
                2: StubNode(2, "Other Landing Door", "door"),
            },
        )
    )
    logic.add_edge(r_a, 1, 2)

    logic.add_room(
        StubRoom(
            7,
            r_b,
            "The Moat",
            nodes={
                1: StubNode(1, "Entry from A", "door"),
                2: StubNode(2, "Mid Junction", "junction"),
                3: StubNode(3, "Local Far Door", "door"),
            },
        )
    )
    # 2 intra-room hops inside Room B vs 1 cross-door + 1 intra-room hop back in Room A.
    logic.add_edge(r_b, 1, 2)
    logic.add_edge(r_b, 2, 3)

    world = BlindWorldGraph(logic)
    world.observe_room(r_a, 1)
    world.observe_transition(r_a, 1, r_b, 1)
    world.observe_room(r_b, 1)

    p = world.choose_next_goal(r_b, 1, StubInventory())
    assert p is not None
    assert p.goal_kind == "door"
    # Local 2-hop door (2.0 + 1.2 - 0.25 = 2.95) beats backtracking (1.2 + 1.0 + 1.2 = 3.40)!
    assert (p.target_room, p.target_node) == (r_b, 3)


def test_room_fail_counts_retry_and_selective_inventory_reset() -> None:
    logic = StubRoomLogicIndex()
    r1, r2 = 0x9B01, 0x9B02
    logic.add_room(
        StubRoom(101, r1, "Room 1", nodes={1: StubNode(1, "A", "door"), 2: StubNode(2, "B", "door")})
    )
    logic.add_room(
        StubRoom(102, r2, "Room 2", nodes={1: StubNode(1, "A", "door"), 2: StubNode(2, "B", "door")})
    )
    world = BlindWorldGraph(logic)
    world.observe_execution_failure(r1, 1, 2)
    world.observe_execution_failure(r1, 1, 2)
    world.observe_execution_failure(r2, 1, 2)

    assert world.room_fail_counts == {r1: 2, r2: 1}
    assert world.retry_failed_edges(room_id=r1) == 1
    assert (r1, 1, 2) not in world.failed_attempts
    assert (r2, 1, 2) in world.failed_attempts
    assert world.room_fail_counts[r1] == 2

    # Non-movement item (ETank) does not clear movement failures.
    assert world.reset_failures_on_inventory_gain("ETank") is False
    assert (r2, 1, 2) in world.failed_attempts

    # Key movement item (SpaceJump / Morph / HiJump / etc.) clears all failures & room counts.
    assert world.reset_failures_on_inventory_gain(["SpaceJump"]) is True
    assert not world.failed_attempts
    assert not world.room_fail_counts


def test_enriched_frontier_summary_fields_and_roundtrip() -> None:
    logic = StubRoomLogicIndex()
    r1 = 0x91F8
    logic.add_room(
        StubRoom(
            8,
            r1,
            "Landing Site",
            nodes={
                5: StubNode(5, "Ship", "utility", "ship"),
                2: StubNode(2, "Red Door", "door", "red"),
                3: StubNode(3, "Yellow Door", "door", "yellow"),
                4: StubNode(4, "High Item", "item", "visible"),
            },
        )
    )
    logic.add_edge(r1, 5, 2)
    logic.add_edge(r1, 5, 3)
    logic.add_edge(r1, 5, 4, rule=_needs_items("SpaceJump"))

    world = BlindWorldGraph(logic)
    world.observe_room(r1, 5, door_locks={2: "red", 3: "yellow"})
    world.observe_execution_failure(r1, 5, 2)

    inv = StubInventory().with_flag("f_DefeatedKraid")
    world.choose_next_goal(r1, 5, inv)

    summary = world.frontier_summary(inv)
    assert summary["objectives_done"] == 1
    assert summary["objectives_total"] == 4
    assert summary["failed_edges_count"] == 1
    assert summary["room_fail_counts"] == {"0x91F8": 1}
    assert len(summary["known_refills"]) == 1
    assert summary["known_refills"][0]["refill_type"] == "ship"
    assert summary["blocked_by_item_hist"] == {
        "Missile": 1,
        "Morph": 1,
        "PowerBomb": 1,
        "SpaceJump": 1,
    }

    restored = BlindWorldGraph.from_dict(json.loads(json.dumps(world.to_dict())), logic)
    assert restored.known_refills == world.known_refills
    assert restored.room_fail_counts == world.room_fail_counts


def test_bench_helpers_diff_scoreboard_and_post_run_spoiler_eval(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from super_metroid.maprando import bench

    assert bench.parse_seed_spec("1,3-5,3") == [1, 3, 4, 5]
    assert bench.partition_jobs(8, 2) == 4
    assert bench.partition_jobs(3, 4) == 1
    assert bench.resolve_bench_out_path("snap.json", bench_dir=tmp_path) == tmp_path / "snap.json"

    # Manifest discovery + auto-detected boot_landing.state and spoiler.json.
    seed_dir = tmp_path / "seed_1"
    seed_dir.mkdir()
    rom = seed_dir / "seed1.sfc"
    rom.write_bytes(b"\x00" * 16)
    state = seed_dir / "boot_landing.state"
    state.write_bytes(b"\x00" * 16)
    spoiler = seed_dir / "spoiler.json"
    spoiler.write_text(
        json.dumps(
            {
                "game_data": {
                    "rooms": [
                        {"room_id": 8, "name": "Landing Site"},
                        {"room_id": 71, "name": "Spazer Room"},
                        {"room_id": 7, "name": "The Moat"},
                    ]
                },
                "details": [
                    {
                        "step": 1,
                        "items": [
                            {
                                "item": "SpaceJump",
                                "location": {"room_id": 71, "room": "Spazer Room", "node_id": 2},
                                "obtain_route": [
                                    {"room_id": 8, "room": "Landing Site", "from_node_id": 5, "to_node_id": 4},
                                    {"room_id": 71, "room": "Spazer Room", "from_node_id": 1, "to_node_id": 2},
                                ],
                            }
                        ],
                    },
                    {
                        "step": 2,
                        "items": [
                            {
                                "item": "Varia",
                                "location": {"room_id": 7, "room": "The Moat", "node_id": 3},
                                "obtain_route": [
                                    {"room_id": 8, "room": "Landing Site", "from_node_id": 5, "to_node_id": 2},
                                    {"room_id": 7, "room": "The Moat", "from_node_id": 2, "to_node_id": 3},
                                ],
                            }
                        ],
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        json.dumps([{"idx": 1, "rom_path": str(rom), "seed_hash": "TEST"}]),
        encoding="utf-8",
    )

    targets = bench.discover_seeds(manifest_path=manifest, seed_spec="1")
    assert len(targets) == 1
    assert targets[0].state_path == state.resolve()
    assert targets[0].spoiler_path == spoiler.resolve()

    # Mock isolated subprocess runner and verify run_benchmark + compare + scoreboard + spoiler_eval.
    raw_report = {
        "steps_executed": 4,
        "total_frames": 820,
        "rooms_visited": ["0x91F8", "0xA447"],
        "rooms_visited_int": [0x91F8, 0xA447],
        "doors_discovered": 2,
        "items_collected": [
            {"room_id": 0xA447, "room_name": "Spazer Room", "node_id": 2, "item": "space_jump", "frames": 90}
        ],
        "bosses_defeated": [],
        "stopped_reason": "max_steps_reached",
        "final_room_hex": "0xA447",
        "final_room_name": "Spazer Room",
        "steps": [
            {"step_index": 1, "action_kind": "intra_door", "room_id": 0x91F8, "to_node": 4, "success": True, "detail": "ok"},
            {"step_index": 2, "action_kind": "intra_item", "room_id": 0xA447, "to_node": 2, "success": True, "detail": "ok"},
            {"step_index": 3, "action_kind": "intra_door", "room_id": 0x91F8, "to_node": 2, "success": False, "detail": "leg_0_no_hit"},
        ],
        "frontier": {
            "blocked_by_item_hist": {"Morph": 1, "PowerBomb": 1},
            "failed_edges_count": 1,
            "blockers": {},
        },
    }

    def fake_run_seed(target: bench.SeedTarget, **kw: Any):
        res = bench._build_seed_result_from_report(target, raw_report, steps_requested=kw["steps"], wall_s=4.5)
        return res, raw_report

    monkeypatch.setattr(bench, "run_seed_subprocess", fake_run_seed)

    # Lightweight stub logic for spoiler eval so this test needs no external files.
    stub_logic = StubRoomLogicIndex()
    stub_logic.add_room(StubRoom(8, 0x91F8, "Landing Site"))
    stub_logic.add_room(StubRoom(71, 0xA447, "Spazer Room"))
    stub_logic.add_room(StubRoom(7, 0x95FF, "The Moat"))

    report = bench.run_benchmark(targets, steps=4, width=160, jobs=2, parallel=1, quiet=True)
    report.seeds[0].spoiler_eval = bench.evaluate_against_spoiler(spoiler, raw_report, logic=stub_logic)
    report.totals = bench.compute_totals(report.seeds)

    se = report.seeds[0].spoiler_eval
    assert se is not None
    assert se["sphere1_collected"] == 1 and se["sphere1_total"] == 1
    assert se["sphere2_collected"] == 0 and se["sphere2_total"] == 1
    assert se["items"][1]["why"].startswith("nav_failed_in_Landing Site")

    baseline = {
        "totals": {
            "rooms_visited": 1,
            "doors_discovered": 1,
            "items_collected": 0,
            "bosses_defeated": 0,
            "steps_failed": 2,
            "wall_s": 6.0,
            "pass_rate": 0.5,
        },
        "seeds": [
            {
                "seed_id": "seed_1",
                "rooms_visited_count": 1,
                "doors_discovered": 1,
                "items_collected": [],
                "steps_failed": 2,
                "wall_s": 6.0,
            }
        ],
    }
    diff = bench.compare_reports(report.to_dict(), baseline)
    assert diff["totals"]["rooms"] == 1
    assert diff["totals"]["items"] == 1
    assert diff["totals"]["failures"] == -1
    assert diff["totals"]["wall_s"] == -1.5

    table = bench.format_scoreboard(report, comparison=diff, baseline_label="base.json")
    assert "seed_1" in table
    assert "space_jump" in table
    assert "Delta vs base.json:" in table
    assert "Post-run spoiler eval" in table


# ---------------------------------------------------------------------------
# Track A regressions: safe-return ranking, entrance preservation, junctions,
# directed retries, resource budgets, arrival locks, Mother Brain unification
# ---------------------------------------------------------------------------


def test_seed3_bubble_mountain_misleading_alternate_exit_and_space_jump_unlock() -> None:
    RoomLogicIndex, InventorySnapshot = _load_real_logic()
    assert RoomLogicIndex is not None and InventorySnapshot is not None
    logic = RoomLogicIndex.load_default()

    r_ls = 0x91F8
    r_bm = 0xACB3
    world = BlindWorldGraph(logic)
    world.observe_room(r_ls, 5)
    world.observe_transition(r_ls, 2, r_bm, 6, bidirectional=True)
    world.observe_room(r_bm, 6, door_locks={1: "yellow", 2: "red"})

    inv_start = InventorySnapshot()

    # Without Space Jump: n7 (door, return_to_entry=True, safety_tier=0) MUST beat
    # n8 (Power Bomb item, return_to_entry=False, unexplored exit n3, safety_tier=1)
    # under BOTH require_safe_return=True and require_safe_return=False!
    for req_safe in (True, False):
        plan = world.choose_next_goal(r_bm, 6, inv_start, require_safe_return=req_safe)
        assert plan is not None
        assert plan.goal_kind == "door"
        assert (plan.target_room, plan.target_node) == (r_bm, 7)
        assert plan.can_return is True

    # With Space Jump: n8 has return_to_entry=True (safety_tier=0) and beats doors!
    inv_sj = inv_start.with_item("SpaceJump")
    plan_sj = world.choose_next_goal(r_bm, 6, inv_sj, require_safe_return=True)
    assert plan_sj is not None
    assert plan_sj.goal_kind == "item"
    assert (plan_sj.target_room, plan_sj.target_node) == (r_bm, 8)
    assert plan_sj.can_return is True


def test_bubble_mountain_safe_detour_when_alternate_exit_links_to_safe_room() -> None:
    RoomLogicIndex, InventorySnapshot = _load_real_logic()
    assert RoomLogicIndex is not None and InventorySnapshot is not None
    logic = RoomLogicIndex.load_default()

    r_ls = 0x91F8
    r_bm = 0xACB3
    world = BlindWorldGraph(logic)
    world.observe_room(r_ls, 5)
    world.observe_transition(r_ls, 2, r_bm, 6, bidirectional=True)
    # Alternate exit n3 is ALREADY linked back to Landing Site (safe room)!
    world.observe_transition(r_bm, 3, r_ls, 4, bidirectional=True)
    world.observe_room(r_bm, 6, door_locks={1: "yellow", 2: "red"})

    inv_start = InventorySnapshot()
    plan = world.choose_next_goal(r_bm, 6, inv_start, require_safe_return=True)
    assert plan is not None
    assert plan.goal_kind == "item"
    assert (plan.target_room, plan.target_node) == (r_bm, 8)
    assert plan.can_return is True


def test_useful_one_way_item_fallback_and_safety_tier_ordering() -> None:
    RoomLogicIndex, InventorySnapshot = _load_real_logic()
    assert RoomLogicIndex is not None and InventorySnapshot is not None
    logic = RoomLogicIndex.load_default()

    r_ls = 0x91F8
    r_bm = 0xACB3
    r_wg = 0xA15B  # Wave Gate Energy Tank Room
    world = BlindWorldGraph(logic)
    world.observe_room(r_ls, 5)
    # Mark Landing Site's other doors closed so only Bubble Mountain remains.
    world.observe_room(r_ls, 5, door_locks={1: "wall", 3: "wall", 4: "wall", 6: "wall"})
    world.observe_transition(r_ls, 2, r_bm, 6, bidirectional=True)
    world.observe_transition(r_bm, 7, r_wg, 1, bidirectional=True)
    world.observe_room(r_wg, 1)
    world.observe_item_collected(r_wg, 2, "Nothing")
    world.observe_room(r_bm, 6, door_locks={1: "yellow", 2: "red"})

    inv_start = InventorySnapshot()
    # No safety_tier=0 goals remain -> require_safe_return=True returns None.
    assert world.choose_next_goal(r_bm, 6, inv_start, require_safe_return=True) is None

    # Fallback with require_safe_return=False picks safety_tier=1 item n8 ahead of door n3.
    fallback = world.choose_next_goal(r_bm, 6, inv_start, require_safe_return=False)
    assert fallback is not None
    assert fallback.goal_kind == "item"
    assert (fallback.target_room, fallback.target_node) == (r_bm, 8)
    assert fallback.can_return is False

    # Verify safety_tier=1 (unexplored alternate exit) strictly beats safety_tier=2 (dead-end pit).
    from super_metroid.maprando.logic import NodeReach

    class _TierLogic(StubRoomLogicIndex):
        def reachable_in_room(self, room_id, entry_node_id, inv, *, door_locks=None, cleared_obstacles=frozenset()):
            del inv, door_locks, cleared_obstacles
            return StubRoomReachability(
                room_id=room_id,
                entry_node_id=entry_node_id,
                reachable_nodes={
                    1: NodeReach(1, True, 0, {}, (), frozenset(), return_to_entry=True, return_exit_nodes=(1,)),
                    # Item 2: dead-end pit (tier 2)
                    2: NodeReach(2, False, 0, {}, ("Pit",), frozenset(), return_to_entry=False, return_exit_nodes=()),
                    # Door 3: unexplored alternate exit (tier 1)
                    3: NodeReach(3, False, 0, {}, ("Drop",), frozenset(), return_to_entry=False, return_exit_nodes=(3,)),
                },
            )

    tlogic = _TierLogic()
    tlogic.add_room(
        StubRoom(
            99,
            0x9C00,
            "Tier Room",
            nodes={
                1: StubNode(1, "Start", "utility"),
                2: StubNode(2, "Pit Item", "item"),
                3: StubNode(3, "Alt Exit", "door"),
            },
        )
    )
    tworld = BlindWorldGraph(tlogic)
    tworld.observe_room(0x9C00, 1)
    assert tworld.choose_next_goal(0x9C00, 1, StubInventory(), require_safe_return=True) is None
    p_tier = tworld.choose_next_goal(0x9C00, 1, StubInventory(), require_safe_return=False)
    assert p_tier is not None
    assert (p_tier.target_room, p_tier.target_node) == (0x9C00, 3)


def test_entrance_preserved_across_intermediate_junctions() -> None:
    """Stepping through an unsafe junction must never promote an item to safety_tier=0."""
    from super_metroid.maprando.logic import NodeReach

    r = 0x9D00

    class _JunctionLogic(StubRoomLogicIndex):
        def reachable_in_room(self, room_id, entry_node_id, inv, *, door_locks=None, cleared_obstacles=frozenset()):
            del inv, door_locks, cleared_obstacles
            if entry_node_id == 1:
                return StubRoomReachability(
                    room_id=room_id,
                    entry_node_id=1,
                    reachable_nodes={
                        1: NodeReach(1, True, 0, {}, (), frozenset(), return_to_entry=True, return_exit_nodes=(1,)),
                        # Junction 2 cannot return to entry 1; only reaches unexplored exit 4.
                        2: NodeReach(2, True, 0, {}, ("Drop",), frozenset(), return_to_entry=False, return_exit_nodes=(4,)),
                        # Safe door 5 CAN return to entry 1.
                        5: NodeReach(5, True, 0, {}, ("Safe",), frozenset(), return_to_entry=True, return_exit_nodes=(1, 5)),
                    },
                )
            if entry_node_id == 2:
                return StubRoomReachability(
                    room_id=room_id,
                    entry_node_id=2,
                    reachable_nodes={
                        2: NodeReach(2, True, 0, {}, (), frozenset(), return_to_entry=True, return_exit_nodes=(4,)),
                        # Item 3 can return to junction 2, NOT to actual room entrance 1!
                        3: NodeReach(3, True, 0, {}, ("Walk",), frozenset(), return_to_entry=True, return_exit_nodes=(4,)),
                    },
                )
            return StubRoomReachability(room_id=room_id, entry_node_id=entry_node_id, reachable_nodes={})

    jlogic = _JunctionLogic()
    jlogic.add_room(
        StubRoom(
            98,
            r,
            "Junction Trap Room",
            nodes={
                1: StubNode(1, "Start", "utility"),
                2: StubNode(2, "Main Junction", "junction"),
                3: StubNode(3, "Trap Item", "item"),
                4: StubNode(4, "Unexplored Bottom Door", "door"),
                5: StubNode(5, "Safe Upper Door", "door"),
            },
        )
    )
    world = BlindWorldGraph(jlogic)
    world.observe_room(r, 1)

    # Safe door 5 (tier 0) must beat item 3 (tier 1 via unsafe junction 2).
    p_safe = world.choose_next_goal(r, 1, StubInventory(), require_safe_return=True)
    assert p_safe is not None
    assert (p_safe.target_room, p_safe.target_node) == (r, 5)

    p_any = world.choose_next_goal(r, 1, StubInventory(), require_safe_return=False)
    assert p_any is not None
    assert (p_any.target_room, p_any.target_node) == (r, 5)


def test_p0_bubble_mountain_junction_routing_never_emits_intra_door_to_n9() -> None:
    RoomLogicIndex, InventorySnapshot = _load_real_logic()
    assert RoomLogicIndex is not None and InventorySnapshot is not None
    logic = RoomLogicIndex.load_default()

    r_bm = 0xACB3
    room = logic.by_snes_room_id(r_bm)
    assert room is not None
    assert BlindWorldGraph._intra_step_kind(room.nodes[9]) == "intra_waypoint"
    assert BlindWorldGraph._intra_step_kind(None) == "intra_waypoint"
    assert BlindWorldGraph._intra_step_kind(room.nodes[3]) == "intra_door"

    world = BlindWorldGraph(logic)
    world.observe_room(r_bm, 8, door_locks={1: "yellow", 2: "red"})
    world.observe_item_collected(r_bm, 8, "PowerBomb")
    world.observe_execution_failure(r_bm, 8, 3)
    world.observe_execution_failure(r_bm, 3, 3)

    inv = InventorySnapshot(
        items=frozenset({"PowerBomb"}),
        energy=39,
        max_energy=99,
        power_bombs=5,
        max_power_bombs=5,
    )

    # With max_retries=2 and 1 failure each on n8->n3 and n3->n3, plan goes directly
    # n8 -> n3 and NEVER emits intra_door to junction n9!
    plan = world.choose_next_goal(r_bm, 8, inv, max_retries=2)
    assert plan is not None
    assert plan.goal_kind == "door"
    assert (plan.target_room, plan.target_node) == (r_bm, 3)
    assert all(not (s.kind == "intra_door" and s.to_node == 9) for s in plan.steps)
    assert plan.steps[0].from_node == 8
    assert plan.steps[0].to_node == 3
    assert plan.steps[0].kind == "intra_door"
    assert plan.steps[1].kind == "cross_door"

    # A second failure on n8->n3 exhausts that approach without bouncing through n9.
    world.observe_execution_failure(r_bm, 8, 3)
    assert world.choose_next_goal(r_bm, 8, inv, max_retries=2) is None

    # Crossing n3 from a different approach (n6 with Space Jump) remains eligible!
    inv_sj = inv.with_item("SpaceJump")
    world.observe_room(r_bm, 6, door_locks={1: "yellow", 2: "red", 6: "wall", 7: "wall"})
    plan_n3_alt = world.choose_next_goal(r_bm, 6, inv_sj, max_retries=2)
    assert plan_n3_alt is not None
    assert (plan_n3_alt.target_room, plan_n3_alt.target_node) == (r_bm, 3)


def test_p0_directed_retry_exhaustion_on_existing_door_links_and_goals() -> None:
    RoomLogicIndex, InventorySnapshot = _load_real_logic()
    assert RoomLogicIndex is not None and InventorySnapshot is not None
    logic = RoomLogicIndex.load_default()

    r_ls = 0x91F8
    r_spazer = 0xA447
    world = BlindWorldGraph(logic)
    world.observe_room(r_ls, 5)
    world.observe_transition(r_ls, 2, r_spazer, 1, bidirectional=True)
    world.observe_room(r_spazer, 1)
    world.observe_item_collected(r_spazer, 2, "SpaceJump")

    # Record two failed crossings on (Spazer, 1, 1).
    world.observe_execution_failure(r_spazer, 1, 1)
    world.observe_execution_failure(r_spazer, 1, 1)

    inv = InventorySnapshot().with_item("SpaceJump")
    # Exhausted crossing must NOT be picked when max_retries=2.
    assert world.choose_next_goal(r_spazer, 1, inv, max_retries=2) is None

    # build_adventure_edges respects directed retry counts: Spazer->LS omitted, LS->Spazer kept.
    edges = world.build_adventure_edges(inv, max_retries=2)
    edge_ids = {e.edge_id for e in edges}
    assert f"door:{node_key(r_spazer, 1)}->{node_key(r_ls, 2)}" not in edge_ids
    assert f"door:{node_key(r_ls, 2)}->{node_key(r_spazer, 1)}" in edge_ids

    # Exhausting self-retry (r, n, n) also suppresses item and boss goal candidates.
    world2 = BlindWorldGraph(logic)
    world2.observe_room(r_spazer, 1)
    world2.observe_execution_failure(r_spazer, 2, 2)
    world2.observe_execution_failure(r_spazer, 2, 2)
    p_after_item_exhaust = world2.choose_next_goal(r_spazer, 1, inv, max_retries=2)
    assert p_after_item_exhaust is None or p_after_item_exhaust.goal_kind != "item"


def test_landing_site_failed_refill_does_not_bypass_via_other_doors() -> None:
    RoomLogicIndex, InventorySnapshot = _load_real_logic()
    assert RoomLogicIndex is not None and InventorySnapshot is not None
    logic = RoomLogicIndex.load_default()

    r_ls = 0x91F8
    world = BlindWorldGraph(logic)
    world.observe_room(r_ls, 2)

    low_inv = InventorySnapshot(energy=19, max_energy=99)

    # After 1 failed n2 -> n5 refill with max_retries=2, planner retries n2 -> n5 directly
    # without routing n2 -> n3 -> n5!
    world.observe_execution_failure(r_ls, 2, 5)
    p1 = world.choose_next_goal(r_ls, 2, low_inv, max_retries=2)
    assert p1 is not None
    assert p1.goal_kind == "utility"
    assert (p1.target_room, p1.target_node) == (r_ls, 5)
    assert p1.steps == (
        GoalStep(
            room_id=r_ls,
            from_node=2,
            to_node=5,
            kind="intra_refill",
            strat_names=p1.steps[0].strat_names,
            node_sub_type="ship",
        ),
    )

    # After a 2nd failure on n2 -> n5 (reaches max_retries=2), planner must NOT bypass via n3!
    world.observe_execution_failure(r_ls, 2, 5)
    p2 = world.choose_next_goal(r_ls, 2, low_inv, max_retries=2)
    assert p2 is None or (p2.goal_kind != "utility")


def test_multi_room_cumulative_energy_and_ammo_cost_pruning() -> None:
    from super_metroid.maprando.logic import NodeReach

    r1, r2, r3 = 0x9E01, 0x9E02, 0x9E03

    class _ResourceLogic(StubRoomLogicIndex):
        def reachable_in_room(self, room_id, entry_node_id, inv, *, door_locks=None, cleared_obstacles=frozenset()):
            del inv, door_locks, cleared_obstacles
            if room_id == r1 and entry_node_id == 1:
                return StubRoomReachability(
                    room_id=r1,
                    entry_node_id=1,
                    reachable_nodes={
                        1: NodeReach(1, True, 0, {}, (), frozenset(), return_to_entry=True),
                        2: NodeReach(
                            2, True, 0, {"Missile": 3}, ("Hit1",), frozenset(),
                            return_to_entry=True, min_energy_damage=60,
                        ),
                    },
                )
            if room_id == r2 and entry_node_id == 1:
                return StubRoomReachability(
                    room_id=r2,
                    entry_node_id=1,
                    reachable_nodes={
                        1: NodeReach(1, True, 0, {}, (), frozenset(), return_to_entry=True),
                        2: NodeReach(
                            2, True, 0, {"Missile": 3}, ("Hit2",), frozenset(),
                            return_to_entry=True, min_energy_damage=60,
                        ),
                    },
                )
            if room_id == r3 and entry_node_id == 1:
                return StubRoomReachability(
                    room_id=r3,
                    entry_node_id=1,
                    reachable_nodes={
                        1: NodeReach(1, True, 0, {}, (), frozenset(), return_to_entry=True),
                        2: NodeReach(2, True, 0, {}, ("Grab",), frozenset(), return_to_entry=True),
                    },
                )
            return StubRoomReachability(room_id=room_id, entry_node_id=entry_node_id, reachable_nodes={})

    rlogic = _ResourceLogic()
    rlogic.add_room(StubRoom(1, r1, "R1", nodes={1: StubNode(1, "Start", "utility"), 2: StubNode(2, "Out", "door")}))
    rlogic.add_room(StubRoom(2, r2, "R2", nodes={1: StubNode(1, "In", "door"), 2: StubNode(2, "Out", "door")}))
    rlogic.add_room(StubRoom(3, r3, "R3", nodes={1: StubNode(1, "In", "door"), 2: StubNode(2, "Prize", "item")}))

    world = BlindWorldGraph(rlogic)
    world.observe_room(r1, 1)
    world.observe_transition(r1, 2, r2, 1, bidirectional=True)
    world.observe_transition(r2, 2, r3, 1, bidirectional=True)

    # 99 HP + 10 Missiles: each room costs 60 HP individually, but 60 + 60 = 120 >= 99 -> pruned!
    low_hp = StubInventory(energy=99, max_energy=99, missiles=10, max_missiles=10)
    assert world.choose_next_goal(r1, 1, low_hp) is None

    # 199 HP + 4 Missiles: 3 + 3 = 6 > 4 Missiles -> pruned!
    low_ammo = StubInventory(energy=199, max_energy=199, missiles=4, max_missiles=5)
    assert world.choose_next_goal(r1, 1, low_ammo) is None

    # 199 HP + 6 Missiles: cumulative energy (120 < 199) and ammo (6 <= 6) fit -> Prize reachable!
    ok_inv = StubInventory(energy=199, max_energy=199, missiles=6, max_missiles=10)
    plan = world.choose_next_goal(r1, 1, ok_inv)
    assert plan is not None
    assert (plan.target_room, plan.target_node) == (r3, 2)


def test_observe_transition_preserves_arrival_locks_and_one_way() -> None:
    logic = StubRoomLogicIndex()
    r1, r2 = 0x91F8, 0x92FD
    logic.add_room(StubRoom(1, r1, "A", nodes={1: StubNode(1, "D1", "door"), 2: StubNode(2, "D2", "door")}))
    logic.add_room(StubRoom(2, r2, "B", nodes={1: StubNode(1, "D1", "door"), 2: StubNode(2, "D2", "door")}))

    world = BlindWorldGraph(logic)
    world.observe_room(r1, 1, door_locks={1: "blue", 2: "blue"})
    world.observe_transition(r1, 1, r2, 1, bidirectional=True)
    # Arrival room reports a live red lock on the arrival side -> must NOT be clobbered to blue!
    world.observe_room(r2, 1, door_locks={1: "red"})
    assert world.door_locks[(r2, 1)] == "red"
    assert (r2, 1) not in world.opened_doors
    # Source side was genuinely opened from r1 -> stays blue even if r1 reports red later.
    world.observe_room(r1, 1, door_locks={1: "red"})
    assert world.door_locks[(r1, 1)] == "blue"

    # bidirectional=False must NOT create a reverse link or open destination.
    world.observe_transition(r1, 2, r2, 2, bidirectional=False)
    assert (r1, 2) in world.one_way_links
    assert (r2, 2) not in world.door_links
    assert (r2, 2) not in world.opened_doors


def test_mother_brain_flag_unification_combat_adapter_to_world() -> None:
    from super_metroid.maprando import combat_adapter

    assert combat_adapter.FLAG_MOTHER_BRAIN == FLAG_MOTHER_BRAIN == "f_DefeatedMotherBrain"
    assert combat_adapter.BOSS_ROOM_MAP[ROOM_MOTHER_BRAIN].flag_name == FLAG_MOTHER_BRAIN

    logic = StubRoomLogicIndex()
    r_hub = 0x91F8
    r_mb = ROOM_MOTHER_BRAIN
    logic.add_room(StubRoom(8, r_hub, "Hub", nodes={1: StubNode(1, "To MB", "door")}))
    logic.add_room(
        StubRoom(
            238,
            r_mb,
            "Mother Brain Room",
            nodes={1: StubNode(1, "Entry", "door"), 2: StubNode(2, "MB", "event", "boss")},
        )
    )
    logic.add_edge(r_mb, 1, 2)

    world = BlindWorldGraph(logic)
    world.observe_room(r_hub, 1)
    world.observe_transition(r_hub, 1, r_mb, 1)

    all4_flags = frozenset(
        {"f_DefeatedKraid", "f_DefeatedPhantoon", "f_DefeatedDraygon", "f_DefeatedRidley"}
    )

    # Not combat-ready (only 99 HP, no Varia) -> ready_boss_rooms omits MB -> planner skips MB!
    weak_inv = StubInventory(flags=all4_flags, energy=99, max_energy=99)
    weak_ready = combat_adapter.ready_boss_rooms(weak_inv, defeated_flags=weak_inv.flags)
    assert r_mb not in weak_ready
    assert world.choose_next_goal(r_hub, 1, weak_inv, boss_ready_rooms=weak_ready) is None

    # Combat-ready loadout + all 4 objectives -> ready_boss_rooms includes MB -> planner selects MB!
    ready_inv = StubInventory(
        items=frozenset({"Varia", "Morph", "Bombs", "HiJump", "Charge", "Ice"}),
        flags=all4_flags,
        energy=399,
        max_energy=399,
        supers=20,
        max_supers=20,
    )
    ready_rooms = combat_adapter.ready_boss_rooms(ready_inv, defeated_flags=ready_inv.flags)
    assert r_mb in ready_rooms
    p_mb = world.choose_next_goal(r_hub, 1, ready_inv, boss_ready_rooms=ready_rooms)
    assert p_mb is not None
    assert p_mb.goal_kind == "boss"
    assert (p_mb.target_room, p_mb.target_node) == (r_mb, 2)

    # Feed the adapter's exact flag_name back into inv.flags -> MB is deactivated in BOTH modules!
    adapter_mb_flag = combat_adapter.BOSS_ROOM_MAP[r_mb].flag_name
    defeated_inv = ready_inv.with_flag(adapter_mb_flag)
    assert r_mb not in combat_adapter.ready_boss_rooms(defeated_inv, defeated_flags=defeated_inv.flags)
    assert world._is_boss_room_active(r_mb, defeated_inv, frozenset({r_mb})) is False
    assert world.choose_next_goal(r_hub, 1, defeated_inv, boss_ready_rooms=frozenset({r_mb})) is None


def test_observe_room_unlocking_gray_door_restores_bidirectional_link() -> None:
    logic = StubRoomLogicIndex()
    r1, r2 = 0x91F8, 0x9804
    logic.add_room(StubRoom(8, r1, "Landing Site", nodes={4: StubNode(4, "Right", "door")}))
    logic.add_room(StubRoom(19, r2, "Bomb Torizo Room", nodes={1: StubNode(1, "Left", "door")}))
    world = BlindWorldGraph(logic)
    world.observe_room(r1, 4)
    world.observe_room(r2, 1, door_locks={1: "gray"})
    world.observe_transition(r1, 4, r2, 1, bidirectional=False)
    assert (r1, 4) in world.one_way_links
    assert (r2, 1) not in world.door_links
    # Once boss dies and door 1 reports blue, one-way link upgrades to bidirectional!
    world.observe_room(r2, 1, door_locks={1: "blue"})
    assert world.door_locks[(r2, 1)] == "blue"
    assert (r1, 4) not in world.one_way_links
    assert world.door_links[(r2, 1)] == (r1, 4)


def test_escape_active_prioritizes_ship_and_skips_items_and_doors() -> None:
    logic = StubRoomLogicIndex()
    r_hall = 0xDE4D
    r_ship = ROOM_LANDING_SITE
    logic.add_room(
        StubRoom(
            239,
            r_hall,
            "Escape Hall",
            nodes={
                1: StubNode(1, "Entry", "junction"),
                2: StubNode(2, "Optional Item", "item", "visible", "Missile"),
                3: StubNode(3, "Unexplored Door", "door"),
                4: StubNode(4, "One-Way To Landing Site", "door"),
            },
        )
    )
    logic.add_edge(r_hall, 1, 2)
    logic.add_edge(r_hall, 1, 3)
    logic.add_edge(r_hall, 1, 4)
    logic.add_room(
        StubRoom(
            8,
            r_ship,
            "Landing Site",
            nodes={
                2: StubNode(2, "Bottom Left Door", "door"),
                5: StubNode(5, "Ship", "utility", "ship"),
            },
        )
    )
    logic.add_edge(r_ship, 2, 5)

    world = BlindWorldGraph(logic)
    world.observe_room(r_hall, 1, visible_items={2: "Missile"})
    inv = StubInventory(energy=199, max_energy=199)

    # Without ship linked yet, escape skips optional items and picks unexplored doors.
    p_explore = world.choose_next_goal(r_hall, 1, inv, escape_active=True)
    assert p_explore is not None
    assert p_explore.goal_kind == "door"
    assert p_explore.target_node == 3

    # Once a one-way route to Landing Site Ship exists, escape rushes straight to Ship.
    world.observe_transition(r_hall, 4, r_ship, 2, bidirectional=False)
    p_escape = world.choose_next_goal(r_hall, 1, inv, escape_active=True)
    assert p_escape is not None
    assert p_escape.goal_kind == "escape"
    assert (p_escape.target_room, p_escape.target_node) == (r_ship, 5)
    assert p_escape.steps[-1].kind == "escape_ship"


def test_objective_ready_mother_brain_prioritized_over_unexplored_doors() -> None:
    logic = StubRoomLogicIndex()
    r_hub = 0x91F8
    r_mb = ROOM_MOTHER_BRAIN
    logic.add_room(
        StubRoom(
            8,
            r_hub,
            "Hub",
            nodes={
                1: StubNode(1, "Start", "junction"),
                2: StubNode(2, "Unexplored", "door"),
                3: StubNode(3, "To MB", "door"),
            },
        )
    )
    logic.add_edge(r_hub, 1, 2)
    logic.add_edge(r_hub, 1, 3)
    logic.add_room(
        StubRoom(
            238,
            r_mb,
            "Mother Brain Room",
            nodes={
                1: StubNode(1, "Entry", "door"),
                2: StubNode(2, "Mother Brain", "event", "boss"),
            },
        )
    )
    logic.add_edge(r_mb, 1, 2)

    world = BlindWorldGraph(logic)
    world.observe_room(r_hub, 1)
    world.observe_transition(r_hub, 3, r_mb, 1)

    inv_all4 = (
        StubInventory(energy=299, max_energy=299)
        .with_flag("f_DefeatedKraid")
        .with_flag("f_DefeatedPhantoon")
        .with_flag("f_DefeatedDraygon")
        .with_flag("f_DefeatedRidley")
    )
    p_mb = world.choose_next_goal(r_hub, 1, inv_all4, boss_ready_rooms=frozenset({r_mb}))
    assert p_mb is not None
    assert p_mb.goal_kind == "boss"
    assert (p_mb.target_room, p_mb.target_node) == (r_mb, 2)

    # When ammo refill is needed, MB is no longer promoted ahead of unexplored doors.
    p_door = world.choose_next_goal(
        r_hub, 1, inv_all4, boss_ready_rooms=frozenset({r_mb}), need_ammo_refill=True
    )
    assert p_door is not None
    assert p_door.goal_kind == "door"
    assert p_door.target_node == 2


def test_refill_no_progress_streak_breaks_multi_room_ping_pong() -> None:
    logic = StubRoomLogicIndex()
    r_ship = ROOM_LANDING_SITE
    r_item = 0x9E9F
    logic.add_room(
        StubRoom(
            8, r_ship, "Landing Site",
            nodes={
                1: StubNode(1, "Exit", "door"),
                5: StubNode(5, "Ship", "utility", "ship"),
            },
        )
    )
    logic.add_edge(r_ship, 1, 5)
    logic.add_room(
        StubRoom(
            40, r_item, "Morph Ball Room",
            nodes={
                1: StubNode(1, "Entry", "door"),
                5: StubNode(5, "Super", "item", "visible", "Super"),
            },
        )
    )
    logic.add_edge(r_item, 1, 5)

    world = BlindWorldGraph(logic)
    world.observe_room(r_ship, 5)
    world.observe_transition(r_ship, 1, r_item, 1)
    world.observe_room(r_item, 1, visible_items={5: "Super"})
    low_inv = StubInventory(energy=19, max_energy=99)

    # First time at 19 HP: critical refill wins over item.
    world.observe_refill_used(r_ship, 5)
    world.observe_room(r_item, 1, visible_items={5: "Super"})
    p1 = world.choose_next_goal(r_item, 1, low_inv)
    assert p1 is not None and p1.goal_kind == "utility" and p1.target_room == r_ship

    # Second refill at the exact same progress signature increments streak and demotes it!
    world.observe_refill_used(r_ship, 5)
    restored = BlindWorldGraph.from_dict(world.to_dict(), logic)
    p2 = restored.choose_next_goal(r_item, 1, low_inv)
    assert p2 is not None and p2.goal_kind == "item" and (p2.target_room, p2.target_node) == (r_item, 5)

    # Collecting the item resets the streak so critical refill works normally again.
    restored.observe_item_collected(r_item, 5, "Super")
    assert restored._refill_no_progress_streak == {}


def test_maridia_tube_break_event_prioritized_until_flag_set() -> None:
    logic = StubRoomLogicIndex()
    r_tube = 0xCEFB
    logic.add_room(
        StubRoom(
            188, r_tube, "Maridia Tube",
            nodes={
                1: StubNode(1, "Left Doorway", "door"),
                5: StubNode(5, "Inside Maridia Tube Junction", "junction"),
            },
        )
    )
    logic.add_edge(r_tube, 1, 5)
    world = BlindWorldGraph(logic)
    world.observe_room(r_tube, 1)
    # Mark door 1 linked so break_tube is chosen instead of exploring door 1.
    world.door_links[(r_tube, 1)] = (0x9999, 1)

    # Without Morph + PB, no break_tube goal.
    inv_no_pb = StubInventory(items=frozenset({"Morph"}), power_bombs=0, max_power_bombs=5)
    assert world.choose_next_goal(r_tube, 1, inv_no_pb) is None

    # With Morph + PB >= 1 and tube intact, selects break_tube event at n5.
    inv_pb = StubInventory(items=frozenset({"Morph"}), power_bombs=3, max_power_bombs=5)
    plan = world.choose_next_goal(r_tube, 1, inv_pb)
    assert plan is not None
    assert plan.goal_kind == "event"
    assert (plan.target_room, plan.target_node) == (r_tube, 5)
    assert plan.steps[-1].kind == "break_tube"

    # Once f_MaridiaTubeBroken is set, break_tube goal disappears.
    assert world.choose_next_goal(r_tube, 1, inv_pb.with_flag("f_MaridiaTubeBroken")) is None


def test_cleared_kill_room_flag_unblocks_obstacles_in_baby_kraid() -> None:
    from super_metroid.maprando.logic import InventorySnapshot, RoomLogicIndex

    logic = RoomLogicIndex.load_default()
    world = BlindWorldGraph(logic)
    r_bk = 0xA521
    world.observe_room(r_bk, 1, door_locks={1: "blue", 2: "blue"})
    # Link n1 so only n2 is an unexplored door target.
    world.door_links[(r_bk, 1)] = (0xA4DA, 2)

    inv_dry = InventorySnapshot(
        items=frozenset(
            {"Morph", "Missile", "Super", "PowerBomb", "Varia", "Gravity", "SpaceJump", "HiJump", "SpringBall"}
        ),
        energy=277, max_energy=299, missiles=2, max_missiles=30,
        supers=0, max_supers=5, power_bombs=0, max_power_bombs=10,
    )
    assert world.choose_next_goal(r_bk, 1, inv_dry) is None

    inv_cleared = InventorySnapshot(
        items=inv_dry.items, energy=277, max_energy=299,
        missiles=3, max_missiles=30, supers=0, max_supers=5,
        power_bombs=0, max_power_bombs=10, flags=frozenset({"f_ClearedBabyKraidRoom"}),
    )
    plan = world.choose_next_goal(r_bk, 1, inv_cleared)
    assert plan is not None
    assert plan.goal_kind == "door"
    assert (plan.target_room, plan.target_node) == (r_bk, 2)

    # Planning from outside (0xA4DA:n2) refuses when Samus lacks weapons/ammo for 0xA521,
    # routes through Baby Kraid n1 -> n2 once stocked, and stops after a recorded clear failure.
    r_wk = 0xA4DA
    world.observe_room(r_wk, 2, door_locks={1: "red", 2: "blue", 3: "red"})
    world.observe_transition(r_wk, 2, r_bk, 1, bidirectional=True)
    world.door_links[(r_wk, 1)] = (0x9991, 1)
    world.door_links[(r_wk, 3)] = (0x9992, 1)
    assert world.choose_next_goal(r_wk, 2, inv_dry) is None

    inv_stocked = InventorySnapshot(
        items=inv_dry.items, energy=277, max_energy=299,
        missiles=10, max_missiles=30, supers=0, max_supers=5,
        power_bombs=0, max_power_bombs=10,
    )
    plan_from_outside = world.choose_next_goal(r_wk, 2, inv_stocked)
    assert plan_from_outside is not None
    assert plan_from_outside.goal_kind == "door"
    assert (plan_from_outside.target_room, plan_from_outside.target_node) == (r_bk, 2)

    bk_model = logic.by_snes_room_id(r_bk)
    assert world._cleared_obstacles_for_room(r_bk, bk_model, inv_stocked, allow_auto_clear=True, entry_node=1) == frozenset({"A"})
    world.observe_execution_failure(r_bk, 1, 1)
    assert world._cleared_obstacles_for_room(r_bk, bk_model, inv_stocked, allow_auto_clear=True, entry_node=1) == frozenset()

    # Metal Pirates Room (0xB62B) requires Plasma, Charge+(Spazer|Wave), Spazer+Ice+Wave, 6S, or 36M.
    from super_metroid.maprando.world import _can_auto_clear_kill_room

    inv_mp_low = InventorySnapshot(
        items=frozenset({"Morph", "Missile", "Super", "Varia", "Gravity", "ScrewAttack"}),
        energy=186, max_energy=199, missiles=9, max_missiles=10, supers=4, max_supers=5,
    )
    assert _can_auto_clear_kill_room(0xB62B, inv_mp_low) is False
    inv_mp_s6 = InventorySnapshot(
        items=inv_mp_low.items, energy=186, max_energy=199, missiles=9, max_missiles=10, supers=6, max_supers=10,
    )
    assert _can_auto_clear_kill_room(0xB62B, inv_mp_s6) is True
    inv_mp_plasma = InventorySnapshot(
        items=inv_mp_low.items | {"Plasma"}, energy=186, max_energy=199, missiles=0, max_missiles=10, supers=0, max_supers=5,
    )
    assert _can_auto_clear_kill_room(0xB62B, inv_mp_plasma) is True
    assert _can_auto_clear_kill_room(0xD2AA, InventorySnapshot(items=frozenset({"Morph", "Missile"}))) is False
    assert _can_auto_clear_kill_room(0xD2AA, InventorySnapshot(items=frozenset({"Plasma"}))) is True


def test_observe_transition_never_overwrites_existing_door_link() -> None:
    logic = StubRoomLogicIndex()
    r_src, r_real, r_wrong = 0xD7E4, 0x957D, 0xD898
    logic.add_room(StubRoom(1, r_src, "Botwoon ETank", nodes={4: StubNode(4, "Right", "door"), 5: StubNode(5, "Item", "item")}))
    logic.add_room(StubRoom(2, r_real, "Crab Maze", nodes={2: StubNode(2, "Left", "door")}))
    logic.add_room(StubRoom(3, r_wrong, "Aqueduct Drop", nodes={3: StubNode(3, "Top", "entrance")}))
    world = BlindWorldGraph(logic)
    world.observe_transition(r_src, 4, r_real, 2, bidirectional=True)
    # Mis-attributed exit (e.g. accidental sandpit drop) must NOT overwrite door_links or mark n4 one-way.
    world.observe_transition(r_src, 4, r_wrong, 3, bidirectional=False)
    assert world.door_links[(r_src, 4)] == (r_real, 2)
    assert (r_src, 4) not in world.one_way_links
    assert r_wrong in world.visited_rooms
    assert 3 in world._visited_entries[r_wrong]


def test_execution_stats_steers_world_planner_away_from_high_failure_and_slow_edges() -> None:
    from super_metroid.maprando.world import ExecutionStats

    logic = StubRoomLogicIndex()
    r_hub, r_risky, r_safe1, r_safe2, r_goal = 0x91F8, 0x9201, 0x9202, 0x9203, 0x9204
    logic.add_room(
        StubRoom(
            1, r_hub, "Landing Site",
            nodes={
                5: StubNode(5, "Ship", "utility", "ship"),
                1: StubNode(1, "Risky Exit", "door"),
                2: StubNode(2, "Safe Exit", "door"),
            },
        )
    )
    logic.add_edge(r_hub, 5, 1)
    logic.add_edge(r_hub, 5, 2)
    logic.add_room(StubRoom(2, r_risky, "Risky Room", nodes={1: StubNode(1, "L", "door"), 2: StubNode(2, "R", "door")}))
    logic.add_edge(r_risky, 1, 2)
    logic.add_room(StubRoom(3, r_safe1, "Safe Room 1", nodes={1: StubNode(1, "L", "door"), 2: StubNode(2, "R", "door")}))
    logic.add_edge(r_safe1, 1, 2)
    logic.add_room(StubRoom(4, r_safe2, "Safe Room 2", nodes={1: StubNode(1, "L", "door"), 2: StubNode(2, "R", "door")}))
    logic.add_edge(r_safe2, 1, 2)
    logic.add_room(
        StubRoom(
            5, r_goal, "Vault",
            nodes={
                1: StubNode(1, "From Risky", "door"),
                2: StubNode(2, "From Safe", "door"),
                3: StubNode(3, "Prize", "item"),
            },
        )
    )
    logic.add_edge(r_goal, 1, 3)
    logic.add_edge(r_goal, 2, 3)

    world = BlindWorldGraph(logic)
    world.observe_room(r_hub, 5)
    world.observe_transition(r_hub, 1, r_risky, 1)
    world.observe_transition(r_risky, 2, r_goal, 1)
    world.observe_transition(r_hub, 2, r_safe1, 1)
    world.observe_transition(r_safe1, 2, r_safe2, 1)
    world.observe_transition(r_safe2, 2, r_goal, 2)

    inv = StubInventory()
    # Baseline (no execution_stats): chooses shorter 2-room path via r_risky.
    base_plan = world.choose_next_goal(r_hub, 5, inv)
    assert base_plan is not None
    assert any(st.room_id == r_risky for st in base_plan.steps)

    # With high failure rate + slow search on r_risky (1->2), planner detours via r_safe1 -> r_safe2!
    stats = ExecutionStats()
    for _ in range(4):
        stats.record_step(r_risky, 1, 2, success=False, search_wall_s=45.0, unrecoverable=True)
    risk_plan = world.choose_next_goal(r_hub, 5, inv, execution_stats=stats)
    assert risk_plan is not None
    assert risk_plan.target_room == r_goal
    assert all(st.room_id != r_risky for st in risk_plan.steps)
    assert any(st.room_id == r_safe1 for st in risk_plan.steps)
    assert any(st.room_id == r_safe2 for st in risk_plan.steps)

    # Serialization roundtrip & from_steps contract.
    reloaded = ExecutionStats.from_dict(stats.to_dict())
    assert reloaded.edge_risk_penalty(r_risky, 1, 2) == pytest.approx(stats.edge_risk_penalty(r_risky, 1, 2))
    assert reloaded.overall_risk_level() > 0.5
    from_steps = ExecutionStats.from_steps(
        [
            {"room_id": r_risky, "from_node": 1, "to_node": 2, "success": False, "search_wall_s": 30.0},
            {"room_id": r_safe1, "from_node": 1, "to_node": 2, "success": True, "controller_wall_s": 0.4},
        ]
    )
    assert from_steps.edge_risk_penalty(r_risky, 1, 2) > from_steps.edge_risk_penalty(r_safe1, 1, 2)


def test_execution_stats_prioritizes_space_jump_and_etank_in_blind_world() -> None:
    from super_metroid.maprando.world import ExecutionStats

    logic = StubRoomLogicIndex()
    r_hub, r_close, r_mid, r_sj = 0x91F8, 0x9210, 0x9211, 0x9212
    logic.add_room(
        StubRoom(
            1, r_hub, "Landing Site",
            nodes={
                5: StubNode(5, "Ship", "utility", "ship"),
                1: StubNode(1, "Left", "door"),
                2: StubNode(2, "Right", "door"),
            },
        )
    )
    logic.add_edge(r_hub, 5, 1)
    logic.add_edge(r_hub, 5, 2)
    logic.add_room(StubRoom(2, r_close, "Close Room", nodes={1: StubNode(1, "D", "door"), 2: StubNode(2, "Missile", "item")}))
    logic.add_edge(r_close, 1, 2)
    logic.add_room(StubRoom(3, r_mid, "Mid Room", nodes={1: StubNode(1, "L", "door"), 2: StubNode(2, "R", "door")}))
    logic.add_edge(r_mid, 1, 2)
    logic.add_room(StubRoom(4, r_sj, "SJ Room", nodes={1: StubNode(1, "D", "door"), 2: StubNode(2, "SpaceJump", "item")}))
    logic.add_edge(r_sj, 1, 2)

    world = BlindWorldGraph(logic)
    world.observe_room(r_hub, 5)
    world.observe_transition(r_hub, 1, r_close, 1)
    world.observe_room(r_close, 1, visible_items={2: "Missile"})
    world.observe_transition(r_hub, 2, r_mid, 1)
    world.observe_transition(r_mid, 2, r_sj, 1)
    world.observe_room(r_sj, 1, visible_items={2: "SpaceJump"})

    inv = StubInventory()
    # Without execution_stats, closer Missile wins over 2-hop SpaceJump.
    p_base = world.choose_next_goal(r_hub, 5, inv)
    assert p_base is not None and p_base.target_room == r_close

    # Under high execution risk, SpaceJump bonus overcomes 1 extra hop!
    high_risk = ExecutionStats()
    for _ in range(5):
        high_risk.record_step(0x9999, 1, 2, success=False, search_wall_s=60.0, unrecoverable=True)
    p_risk = world.choose_next_goal(r_hub, 5, inv, execution_stats=high_risk)
    assert p_risk is not None and p_risk.target_room == r_sj


def test_metroid_kill_rooms_and_waterway_entry_obstacles() -> None:
    from super_metroid.maprando.logic import InventorySnapshot, RoomLogicIndex
    from super_metroid.maprando.world import _can_auto_clear_kill_room

    logic = RoomLogicIndex.load_default()
    world = BlindWorldGraph(logic)

    # Waterway Energy Tank Room (0xA0D2): starting at item node n2 carries obstacle 'A' from entry door n1.
    inv_ww = InventorySnapshot(
        items=frozenset({"Morph", "SpeedBooster", "Gravity", "Varia", "SpaceJump"}),
        energy=199, max_energy=199,
    )
    ww_room = logic.by_snes_room_id(0xA0D2)
    assert ww_room is not None
    obs_ww = world._cleared_obstacles_for_room(
        0xA0D2, ww_room, inv_ww, entry_node=2, carry_entry_obstacles=True
    )
    assert "A" in obs_ww
    reach_ww = logic.reachable_in_room(0xA0D2, 2, inv_ww, cleared_obstacles=obs_ww)
    assert 1 in reach_ww.reachable_nodes

    # Metroid Rooms 2/3/4: require Ice + enough ammo OR Morph + >=3 PB + >=250 HP.
    inv_no_kill = InventorySnapshot(items=frozenset({"Morph"}), energy=199, max_energy=199, power_bombs=1, max_power_bombs=5)
    assert _can_auto_clear_kill_room(0xDB31, inv_no_kill) is False
    assert _can_auto_clear_kill_room(0xDB7D, inv_no_kill) is False
    assert _can_auto_clear_kill_room(0xDBCD, inv_no_kill) is False

    inv_ice = InventorySnapshot(
        items=frozenset({"Ice", "Missile", "Super"}),
        energy=199, max_energy=199, missiles=10, max_missiles=20, supers=3, max_supers=5,
    )
    assert _can_auto_clear_kill_room(0xDB31, inv_ice) is True
    assert _can_auto_clear_kill_room(0xDB7D, inv_ice) is True
    assert _can_auto_clear_kill_room(0xDBCD, inv_ice) is True
    opt_inv = world._optimistic_inv_for_room(0xDB7D, inv_ice, entry_node=1)
    assert "f_KilledMetroidRoom3" in opt_inv.flags

    inv_pb = InventorySnapshot(
        items=frozenset({"Morph", "PowerBomb"}),
        energy=399, max_energy=399, power_bombs=5, max_power_bombs=10,
    )
    assert _can_auto_clear_kill_room(0xDB7D, inv_pb) is True


def test_shinespark_route_ok_enforces_main_energy_floor() -> None:
    from super_metroid.maprando.world import _shinespark_route_ok

    # Non-shinespark damage uses normal effective energy (reserve allowed).
    assert _shinespark_route_ok(145, reserve_energy=100, strat_names=("Base",), energy_damage=40) is True
    # Shinespark drains main HP down to 29 and cannot consume reserve energy.
    assert _shinespark_route_ok(145, reserve_energy=100, strat_names=("Shinespark",), energy_damage=40) is False
    assert _shinespark_route_ok(168, reserve_energy=100, strat_names=("Shinespark",), energy_damage=40) is False
    assert _shinespark_route_ok(169, reserve_energy=100, strat_names=("Shinespark",), energy_damage=40) is True
    assert _shinespark_route_ok(69, reserve_energy=0, strat_names=("Diagonal Shinespark to the Top",), energy_damage=40) is True
    assert _shinespark_route_ok(49, reserve_energy=0, strat_names=("Shinespark",), energy_damage=40) is False



def test_ammo_refill_keeps_farm_failures() -> None:
    from types import SimpleNamespace

    world = BlindWorldGraph(SimpleNamespace(by_snes_room_id=lambda _r: None))
    world.observe_farm_failure(1, 5)
    world.reset_failures_on_inventory_gain(["PowerBomb"], forgive_farms=False)
    assert world.farm_failures(1, 5) == 1
    world.reset_failures_on_inventory_gain(["PowerBomb"])
    assert world.farm_failures(1, 5) == 0


def test_reset_failures_boss_vs_door_lock_and_etank_alias() -> None:
    from types import SimpleNamespace

    world = BlindWorldGraph(SimpleNamespace(by_snes_room_id=lambda _r: None))
    # Boss room failure (Kraid 0xA59F) + door lock failure (0x91F8) + non-door nav failure (Bowling Alley 0xC98E).
    world.door_locks[(0xA59F, 1)] = "red"
    world.door_locks[(0x91F8, 2)] = "red"
    world.observe_execution_failure(0xA59F, 1, 1)
    world.observe_execution_failure(0x91F8, 2, 2)
    world.observe_execution_failure(0xC98E, 2, 5)

    # Missile pickup clears colored door failure (0x91F8, 2, 2), NOT Kraid boss failure or Bowling Alley nav!
    world.reset_failures_on_inventory_gain(["Missile"], forgive_farms=False)
    assert (0x91F8, 2, 2) not in world.failed_attempts
    assert world.failed_attempts[(0xA59F, 1, 1)] == 1
    assert world.failed_attempts[(0xC98E, 2, 5)] == 1

    # energy_tank alias (sm:etank) clears boss combat failure AND incoming boss-entry door
    # failure (Seed 17 #119 Pre-Map Flyway -> Mother Brain) while preserving unrelated nav failure!
    world.door_links[(0x98E2, 1)] = (0xDD58, 2)
    world.observe_execution_failure(0x98E2, 2, 1)
    world.reset_failures_on_inventory_gain(["energy_tank"], forgive_farms=False)
    assert (0xA59F, 1, 1) not in world.failed_attempts
    assert (0x98E2, 2, 1) not in world.failed_attempts
    assert world.failed_attempts[(0xC98E, 2, 5)] == 1


def test_execution_stats_pb_loss_roundtrip_and_edge_scoping() -> None:
    from super_metroid.maprando.world import ExecutionStats

    stats = ExecutionStats()
    stats.record_step(0x9D19, 8, 4, success=True, energy_loss=10, pb_loss=2)
    stats.record_step(0x9D19, 8, 4, success=True, energy_loss=12, pb_loss=2)
    stats.record_step(0x9D19, 5, 8, success=True, energy_loss=0, pb_loss=0)
    assert stats.edge_high_pb_loss(0x9D19, 8, 4) == 2
    assert stats.edge_high_pb_loss(0x9D19, 5, 8) == 0
    # Unseen sibling edge in same room must NOT inherit room-wide PB loss.
    assert stats.edge_high_pb_loss(0x9D19, 1, 2) == 0

    reloaded = ExecutionStats.from_dict(stats.to_dict())
    assert reloaded.edge_high_pb_loss(0x9D19, 8, 4) == 2
    assert reloaded.edge_high_pb_loss(0x9D19, 1, 2) == 0

    from_steps = ExecutionStats.from_steps(
        [
            {
                "room_id": 0x9D19, "from_node": 8, "to_node": 4, "action_kind": "intra_door",
                "success": True, "energy_before": 299, "energy_after": 299,
                "power_bombs_before": 5, "power_bombs_after": 3,
            }
        ]
    )
    assert from_steps.edge_high_pb_loss(0x9D19, 8, 4) == 2


def test_critical_energy_prefers_nearby_safe_ship_over_in_room_farm() -> None:
    """At E=19 in Bubble Mountain 1 door from Ship, prefer Ship refill over Cacatac enemy farming (#134)."""
    RoomLogicIndex, InventorySnapshot = _load_real_logic()
    assert RoomLogicIndex is not None and InventorySnapshot is not None
    logic = RoomLogicIndex.load_default()

    r_ls = 0x91F8
    r_bm = 0xACB3
    world = BlindWorldGraph(logic)
    world.observe_room(r_ls, 5)
    world.observe_transition(r_ls, 2, r_bm, 6, bidirectional=True)
    world.observe_room(r_bm, 6, door_locks={1: "yellow", 2: "red", 7: "blue"}, visible_items={8: "power_bomb"})
    world.observe_item_collected(r_bm, 8, "power_bomb")

    inv_crit = InventorySnapshot(
        items=frozenset({"SpaceJump", "PowerBomb"}),
        energy=19,
        max_energy=99,
        power_bombs=5,
        max_power_bombs=5,
    )
    plan = world.choose_next_goal(r_bm, 8, inv_crit, require_safe_return=True, low_energy_threshold=98)
    assert plan is not None
    assert plan.goal_kind == "utility"
    assert (plan.target_room, plan.target_node) == (r_ls, 5)
    assert plan.steps[-1].kind == "intra_refill"

    # When Ship is unavailable (already used), critical-energy enemy farm still serves as fallback.
    world.observe_refill_used(r_ls, 5)
    plan_fallback = world.choose_next_goal(r_bm, 8, inv_crit, require_safe_return=True, low_energy_threshold=98)
    assert plan_fallback is not None
    assert plan_fallback.goal_kind == "farm"
    assert plan_fallback.steps[-1].node_sub_type == "Energy"
