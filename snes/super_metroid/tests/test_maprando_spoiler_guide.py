"""Offline unit tests for SpoilerGuide and Map Rando unlocked door overrides."""

from __future__ import annotations

from pathlib import Path
import pytest

from super_metroid.maprando import combat_adapter
from super_metroid.maprando.logic import InventorySnapshot, RoomLogicIndex
from super_metroid.maprando.spoiler_guide import ROOM_TOILET_BOWL, SpoilerGuide
from super_metroid.maprando.world import (
    BlindWorldGraph,
    ExecutionStats,
    FLAG_MARIDIA_TUBE_BROKEN,
    FLAG_MOTHER_BRAIN,
    ROOM_LANDING_SITE,
    ROOM_MOTHER_BRAIN,
    SHIP_NODE_ID,
)

_SEED5_SPOILER = Path("roms/maprando/seed_5/spoiler.json")


@pytest.fixture(scope="module")
def logic() -> RoomLogicIndex:
    return RoomLogicIndex.load_default()


def test_maprando_unlocks_non_boss_vanilla_boss_doors(logic: RoomLogicIndex) -> None:
    inv = InventorySnapshot(
        items=frozenset({"Morph", "Bombs", "SpaceJump", "Gravity", "Varia", "SpeedBooster", "Super", "Missile"}),
        flags=frozenset({"f_TourianOpen"}),
        energy=299,
        max_energy=299,
        missiles=20,
        max_missiles=20,
        supers=10,
        max_supers=10,
    )
    # Attic n2 -> n1 and n3 must be reachable BEFORE f_DefeatedPhantoon in Map Rando.
    attic = logic.reachable_in_room(0xCA52, 2, inv)
    assert 1 in attic.reachable_nodes
    assert 3 in attic.reachable_nodes

    # Wrecked Ship Main Shaft n1 -> n3 and n5 must be reachable BEFORE f_DefeatedPhantoon.
    ws_shaft = logic.reachable_in_room(0xCAF6, 1, inv)
    assert 3 in ws_shaft.reachable_nodes
    assert 5 in ws_shaft.reachable_nodes

    # Actual boss room door locks MUST remain gated by their boss flag.
    kraid = logic.reachable_in_room(0xA59F, 1, inv)
    assert 2 not in kraid.reachable_nodes


@pytest.mark.skipif(not _SEED5_SPOILER.exists(), reason="Local seed_5 spoiler.json not present")
def test_spoiler_guide_parses_seed5_and_routes_escape(logic: RoomLogicIndex) -> None:
    guide = SpoilerGuide.from_file(_SEED5_SPOILER, logic)
    assert len(guide.door_links) >= 500
    assert guide.objectives == (
        "f_DefeatedKraid",
        "f_DefeatedPhantoon",
        "f_DefeatedDraygon",
        "f_DefeatedRidley",
    )
    # Toilet Bowl physical link preferred over virtual Aqueduct shortcut.
    assert guide.door_links[(0xAA82, 2)] == (ROOM_TOILET_BOWL, 1)
    assert guide.door_links[(0xD5A7, 6)] == (ROOM_TOILET_BOWL, 2)
    assert (ROOM_MOTHER_BRAIN, 1) in guide.one_way_links

    world = BlindWorldGraph(logic)
    guide.seed_world(world)

    # Opening step from Landing Site Ship picks SpaceJump or ETank cleanly (not Nothing).
    start_inv = InventorySnapshot(items=frozenset(), flags=frozenset({"f_TourianOpen"}), energy=99, max_energy=99)
    plan0 = guide.choose_next_goal(world, ROOM_LANDING_SITE, SHIP_NODE_ID, start_inv)
    assert plan0 is not None
    assert plan0.goal_kind == "item"
    assert guide.item_locations[(plan0.target_room, plan0.target_node)] in {"SpaceJump", "ETank"}

    # During escape from Seaweed Room (0xDCFF:n1), routes straight to Landing Site Ship n5.
    esc_inv = InventorySnapshot(
        items=frozenset({"Morph", "Bombs", "SpaceJump", "Gravity", "Varia", "SpeedBooster", "PowerBomb", "Super", "Missile", "Charge"}),
        flags=frozenset({"f_TourianOpen", *guide.objectives, "f_DefeatedMotherBrain"}),
        energy=299,
        max_energy=299,
        missiles=20,
        max_missiles=20,
        supers=10,
        max_supers=10,
        power_bombs=5,
        max_power_bombs=5,
    )
    esc_plan = guide.choose_next_goal(world, 0xDCFF, 1, esc_inv, escape_active=True)
    assert esc_plan is not None
    assert esc_plan.goal_kind == "escape"
    assert (esc_plan.target_room, esc_plan.target_node) == (ROOM_LANDING_SITE, SHIP_NODE_ID)
    assert esc_plan.steps[-1].kind == "escape_ship"

    # Once all 4 objectives are complete and ready, routes directly to Mother Brain.
    mb_inv = InventorySnapshot(
        items=frozenset({"Morph", "Bombs", "SpaceJump", "Gravity", "Varia", "Charge", "Super", "Missile", "PowerBomb"}),
        flags=frozenset({"f_TourianOpen", *guide.objectives}),
        energy=499,
        max_energy=499,
        missiles=35,
        max_missiles=35,
        supers=20,
        max_supers=20,
        power_bombs=5,
        max_power_bombs=5,
    )
    boss_ready = combat_adapter.ready_boss_rooms(mb_inv, mb_inv.flags)
    assert ROOM_MOTHER_BRAIN in boss_ready
    mb_plan = guide.choose_next_goal(
        world, ROOM_LANDING_SITE, SHIP_NODE_ID, mb_inv, boss_ready_rooms=boss_ready
    )
    assert mb_plan is not None
    assert mb_plan.goal_kind == "boss"
    assert mb_plan.target_room == ROOM_MOTHER_BRAIN


def _simulate_spoiler_to_credits(
    spoiler_path: Path,
    logic: RoomLogicIndex,
    *,
    max_goals: int = 200,
) -> dict[str, object]:
    guide = SpoilerGuide.from_file(spoiler_path, logic)
    world = BlindWorldGraph(logic)
    guide.seed_world(world)
    inv = InventorySnapshot(
        items=frozenset(),
        flags=frozenset({"f_TourianOpen"}),
        energy=99,
        max_energy=99,
    )
    cur_room, cur_node = ROOM_LANDING_SITE, SHIP_NODE_ID
    escape_active = False
    visited_rooms = {cur_room}
    items_got: list[str] = []
    bosses_got: list[str] = []
    steps_taken = 0

    for g in range(max_goals):
        ready = combat_adapter.ready_boss_rooms(inv, inv.flags)
        plan = guide.choose_next_goal(
            world,
            cur_room,
            cur_node,
            inv,
            boss_ready_rooms=ready,
            escape_active=escape_active,
        )
        if plan is None:
            return {
                "credits": False,
                "goals": g,
                "steps": steps_taken,
                "rooms": len(visited_rooms),
                "items": len(items_got),
                "bosses": bosses_got,
                "stalled_at": (cur_room, cur_node),
            }
        steps_taken += len(plan.steps)
        for st in plan.steps:
            visited_rooms.add(st.room_id)
            if st.kind == "cross_door":
                world.opened_doors.add((st.room_id, st.from_node))
                if st.target_room is not None and st.target_node is not None:
                    cur_room, cur_node = st.target_room, st.target_node
                    world._last_room_entry[cur_room] = cur_node
                    visited_rooms.add(cur_room)
                    peer = world.door_links.get((st.room_id, st.from_node))
                    if peer == (cur_room, cur_node) and world.door_links.get(peer) == (st.room_id, st.from_node):
                        world.opened_doors.add(peer)
            elif st.kind == "intra_item":
                cur_room, cur_node = st.room_id, st.to_node
                item_name = guide.item_locations.get((cur_room, cur_node), "Nothing")
                world.observe_item_collected(cur_room, cur_node, item_name)
                if item_name != "Nothing":
                    inv = inv.with_item(item_name)
                    items_got.append(item_name)
            elif st.kind == "intra_refill":
                cur_room, cur_node = st.room_id, st.to_node
                world.observe_refill_used(cur_room, cur_node)
                inv = InventorySnapshot(
                    items=inv.items,
                    flags=inv.flags,
                    energy=inv.max_energy,
                    max_energy=inv.max_energy,
                    reserve_energy=inv.reserve_energy,
                    missiles=inv.max_missiles,
                    max_missiles=inv.max_missiles,
                    supers=inv.max_supers,
                    max_supers=inv.max_supers,
                    power_bombs=inv.max_power_bombs,
                    max_power_bombs=inv.max_power_bombs,
                )
            elif st.kind == "break_tube":
                cur_room, cur_node = st.room_id, st.to_node
                inv = inv.with_flag(FLAG_MARIDIA_TUBE_BROKEN)
            elif st.kind == "boss":
                cur_room, cur_node = st.room_id, st.to_node
                info = combat_adapter.BOSS_ROOM_MAP.get(cur_room)
                if info is not None:
                    inv = inv.with_flag(info.flag_name)
                    bosses_got.append(info.flag_name)
                if cur_room == ROOM_MOTHER_BRAIN:
                    inv = inv.with_flag(FLAG_MOTHER_BRAIN)
                    escape_active = True
            elif st.kind == "escape_ship":
                return {
                    "credits": True,
                    "goals": g + 1,
                    "steps": steps_taken,
                    "rooms": len(visited_rooms),
                    "items": len(items_got),
                    "bosses": bosses_got,
                    "objectives": guide.objectives,
                }
            else:
                cur_room, cur_node = st.room_id, st.to_node

    return {
        "credits": False,
        "goals": max_goals,
        "steps": steps_taken,
        "rooms": len(visited_rooms),
        "items": len(items_got),
        "bosses": bosses_got,
        "stalled_at": (cur_room, cur_node),
    }


@pytest.mark.parametrize("seed_idx", [1, 2, 3, 4, 5])
def test_spoiler_guide_clears_all_five_seeds_to_credits(
    seed_idx: int,
    logic: RoomLogicIndex,
) -> None:
    spoiler_path = Path(f"roms/maprando/seed_{seed_idx}/spoiler.json")
    if not spoiler_path.is_file():
        pytest.skip(f"Local {spoiler_path} not present")
    sim = _simulate_spoiler_to_credits(spoiler_path, logic)
    assert sim["credits"] is True, f"Seed {seed_idx} failed to reach Credits: {sim}"
    bosses = set(sim["bosses"])  # type: ignore[arg-type]
    for obj in sim["objectives"]:  # type: ignore[union-attr]
        assert obj in bosses, f"Seed {seed_idx} missing objective {obj}"
    assert FLAG_MOTHER_BRAIN in bosses


def test_spoiler_guide_waterway_entry_obstacles_and_metroid_rooms(logic: RoomLogicIndex) -> None:
    # Minimal graph: Landing Site (0x91F8) <-> Waterway (0xA0D2) <-> Metroid Room 3 (0xDB7D) <-> Spazer Room (0xA447).
    door_links = {
        (ROOM_LANDING_SITE, 2): (0xA0D2, 1),
        (0xA0D2, 1): (ROOM_LANDING_SITE, 2),
        (ROOM_LANDING_SITE, 4): (0xDB7D, 1),
        (0xDB7D, 1): (ROOM_LANDING_SITE, 4),
        (0xDB7D, 2): (0xA447, 1),
        (0xA447, 1): (0xDB7D, 2),
    }
    guide = SpoilerGuide(
        logic,
        door_links=door_links,
        one_way_links=frozenset(),
        door_locks={},
        item_locations={(0xA0D2, 2): "ETank", (0xA447, 2): "Wave"},
        item_spheres={(0xA0D2, 2): 1, (0xA447, 2): 2},
        objectives=("f_DefeatedKraid",),
        escape_rooms=(),
        refills={(ROOM_LANDING_SITE, SHIP_NODE_ID): "ship"},
    )
    world = BlindWorldGraph(logic)
    guide.seed_world(world)
    world.observe_item_collected(0xA0D2, 2, "ETank")

    inv = InventorySnapshot(
        items=frozenset({"Morph", "SpeedBooster", "Gravity", "Varia", "SpaceJump", "Ice", "Missile", "Super"}),
        flags=frozenset({"f_TourianOpen"}),
        energy=299,
        max_energy=299,
        missiles=20,
        max_missiles=20,
        supers=5,
        max_supers=5,
    )
    # Starting at Waterway item node 0xA0D2:n2 MUST carry obstacle 'A' back to n1 and reach Wave past Metroid Room 3!
    plan = guide.choose_next_goal(world, 0xA0D2, 2, inv)
    assert plan is not None
    assert plan.goal_kind == "item"
    assert (plan.target_room, plan.target_node) == (0xA447, 2)
    assert any(st.room_id == 0xDB7D and st.from_node == 1 and st.to_node == 2 for st in plan.steps)


def test_spoiler_guide_trapped_bomb_torizo_room_fights_boss(logic: RoomLogicIndex) -> None:
    door_links = {
        (ROOM_LANDING_SITE, 2): (0x9804, 1),
        (0x9804, 1): (ROOM_LANDING_SITE, 2),
    }
    guide = SpoilerGuide(
        logic,
        door_links=door_links,
        one_way_links=frozenset(),
        door_locks={},
        item_locations={(0x9804, 2): "Super"},
        item_spheres={(0x9804, 2): 1},
        objectives=("f_DefeatedKraid",),
        escape_rooms=(),
        refills={(ROOM_LANDING_SITE, SHIP_NODE_ID): "ship"},
    )
    world = BlindWorldGraph(logic)
    guide.seed_world(world)
    world.observe_item_collected(0x9804, 2, "Super")
    inv = InventorySnapshot(
        items=frozenset({"Morph", "Bombs", "Missile", "Super"}),
        flags=frozenset({"f_TourianOpen"}),
        energy=199,
        max_energy=199,
        missiles=10,
        max_missiles=10,
        supers=5,
        max_supers=5,
    )
    ready = combat_adapter.ready_boss_rooms(inv, inv.flags)
    assert 0x9804 in ready
    plan = guide.choose_next_goal(world, 0x9804, 2, inv, boss_ready_rooms=ready)
    assert plan is not None
    assert plan.goal_kind == "boss"
    assert plan.target_room == 0x9804


def test_spoiler_guide_execution_stats_avoids_risky_edges_and_prioritizes_safety(
    logic: RoomLogicIndex,
) -> None:
    # Two paths from Landing Site (0x91F8) to Morph Ball Room (0x9E9F:n4):
    #   Route A (short, 1 room): Landing(n2) -> Flyway(0x9879) -> Morph Ball Room(0x9E9F n1)
    #   Route B (longer, 2 rooms): Landing(n4) -> Terminator(0x990D) -> The Moat(0x95FF) -> Morph Ball Room(0x9E9F n2)
    r_risky = 0x9879  # Flyway (n1 <-> n2)
    r_safe1 = 0x990D  # Terminator Room (n1 <-> n2)
    r_safe2 = 0x95FF  # The Moat (n1 <-> n2)
    r_dest = 0x9E9F   # Morph Ball Room (n1 <-> n2 <-> item n4)
    door_links = {
        (ROOM_LANDING_SITE, 2): (r_risky, 1),
        (r_risky, 1): (ROOM_LANDING_SITE, 2),
        (r_risky, 2): (r_dest, 3),
        (r_dest, 3): (r_risky, 2),
        (ROOM_LANDING_SITE, 4): (r_safe1, 1),
        (r_safe1, 1): (ROOM_LANDING_SITE, 4),
        (r_safe1, 2): (r_safe2, 1),
        (r_safe2, 1): (r_safe1, 2),
        (r_safe2, 2): (r_dest, 2),
        (r_dest, 2): (r_safe2, 2),
    }
    guide = SpoilerGuide(
        logic,
        door_links=door_links,
        one_way_links=frozenset(),
        door_locks={},
        item_locations={
            (r_dest, 4): "Charge",
            (r_dest, 5): "Nothing",
            (r_safe1, 3): "Nothing",
            (r_safe2, 3): "Nothing",
        },
        item_spheres={(r_dest, 4): 1},
        objectives=("f_DefeatedKraid",),
        escape_rooms=(),
        refills={(ROOM_LANDING_SITE, SHIP_NODE_ID): "ship"},
    )
    world = BlindWorldGraph(logic)
    guide.seed_world(world)
    inv = InventorySnapshot(
        items=frozenset({"Morph", "Bombs", "SpaceJump", "Gravity", "Varia"}),
        flags=frozenset({"f_TourianOpen"}),
        energy=199,
        max_energy=199,
    )

    # Without ExecutionStats: takes shorter Route A through Flyway (r_risky).
    p_base = guide.choose_next_goal(world, ROOM_LANDING_SITE, SHIP_NODE_ID, inv)
    assert p_base is not None
    assert p_base.target_room == r_dest
    assert any(st.room_id == r_risky for st in p_base.steps)

    # With high failure & slow search on Flyway (r_risky 1->2): detours through r_safe1 -> r_safe2!
    stats = ExecutionStats()
    for _ in range(5):
        stats.record_step(r_risky, 1, 2, success=False, search_wall_s=60.0, unrecoverable=True)
    p_safe = guide.choose_next_goal(
        world, ROOM_LANDING_SITE, SHIP_NODE_ID, inv, execution_stats=stats
    )
    assert p_safe is not None
    assert p_safe.target_room == r_dest
    assert all(st.room_id != r_risky for st in p_safe.steps)
    assert any(st.room_id == r_safe1 for st in p_safe.steps)
    assert any(st.room_id == r_safe2 for st in p_safe.steps)

    # High risk raises HP safety cushion & prioritizes ETank + early SpaceJump.
    low_hp_inv = InventorySnapshot(
        items=frozenset({"Morph", "Bombs", "Varia", "Charge", "Missile", "Super"}),
        flags=frozenset({"f_TourianOpen"}),
        energy=299,
        max_energy=299,
        missiles=20,
        max_missiles=20,
        supers=10,
        max_supers=10,
    )
    base_hp = guide._stock_targets(low_hp_inv, risk_level=0.0)[0]
    high_hp = guide._stock_targets(low_hp_inv, risk_level=0.6)[0]
    assert high_hp >= base_hp + 200

    etank_base = guide._classify_item_priority("ETank", 2, low_hp_inv, risk_level=0.0)
    etank_risk = guide._classify_item_priority("ETank", 2, low_hp_inv, risk_level=0.6)
    assert etank_base is not None and etank_risk is not None
    assert etank_risk[0] < etank_base[0]  # promoted from tier 3 -> tier 2 under high risk
    assert etank_risk[1] > etank_base[1]

    sj_base = guide._classify_item_priority("SpaceJump", 3, low_hp_inv, risk_level=0.0)
    sj_risk = guide._classify_item_priority("SpaceJump", 3, low_hp_inv, risk_level=0.6)
    assert sj_base is not None and sj_risk is not None
    assert sj_risk[1] > sj_base[1] + 2.0


def test_unreachable_boss_does_not_trigger_refill_yoyo() -> None:
    """An unreachable objective boss that only needs HP/ammo must not preempt reachable items."""
    logic = RoomLogicIndex.load_default()
    r_item = 0x9E9F  # Morph Ball Room (doors 2 & 3, item node 4)
    door_links = {
        (ROOM_LANDING_SITE, 2): (r_item, 3),
        (r_item, 3): (ROOM_LANDING_SITE, 2),
    }
    guide = SpoilerGuide(
        logic,
        door_links=door_links,
        one_way_links=frozenset(),
        door_locks={},
        item_locations={(r_item, 4): "Charge", (r_item, 5): "Nothing"},
        item_spheres={(r_item, 4): 1},
        objectives=("f_DefeatedPhantoon",),  # Phantoon is NOT in door_links (unreachable!)
        escape_rooms=(),
        refills={(ROOM_LANDING_SITE, SHIP_NODE_ID): "ship"},
    )
    world = BlindWorldGraph(logic)
    guide.seed_world(world)
    # 120/199 HP: Phantoon would be ready at 199/199 but not at 120/199, yet Phantoon is unreachable!
    inv = InventorySnapshot(
        items=frozenset({"Morph", "Bombs", "SpaceJump", "Varia", "Gravity", "Missile", "Super"}),
        flags=frozenset(),
        energy=120,
        max_energy=199,
        missiles=20,
        max_missiles=20,
        supers=5,
        max_supers=5,
    )
    plan = guide.choose_next_goal(world, r_item, 3, inv)
    assert plan is not None
    assert plan.goal_kind == "item"
    assert plan.target_room == r_item
    assert plan.target_node == 4

    # When Phantoon IS reachable across a door, 120/199 HP triggers a boss-prep refill at Ship.
    door_links_boss = dict(door_links)
    door_links_boss[(r_item, 2)] = (0xCD13, 1)  # Phantoon's Room
    guide_boss = SpoilerGuide(
        logic,
        door_links=door_links_boss,
        one_way_links=frozenset(),
        door_locks={},
        item_locations={(r_item, 4): "Charge", (r_item, 5): "Nothing"},
        item_spheres={(r_item, 4): 1},
        objectives=("f_DefeatedPhantoon",),
        escape_rooms=(),
        refills={(ROOM_LANDING_SITE, SHIP_NODE_ID): "ship"},
    )
    world_boss = BlindWorldGraph(logic)
    guide_boss.seed_world(world_boss)
    plan_boss = guide_boss.choose_next_goal(world_boss, r_item, 3, inv)
    assert plan_boss is not None
    assert plan_boss.goal_kind == "utility"
    assert plan_boss.target_room == ROOM_LANDING_SITE


def test_yellow_door_debits_pb_in_forward_dijkstra() -> None:
    """Crossing two unopened yellow doors in a single trip requires at least 2 Power Bombs."""
    logic = RoomLogicIndex.load_default()
    r1 = 0x9879  # Flyway (n1 <-> n2)
    r_item = 0x9E9F  # Morph Ball Room (doors 2 & 3, item 4)
    door_links = {
        (ROOM_LANDING_SITE, 2): (r1, 1),
        (r1, 1): (ROOM_LANDING_SITE, 2),
        (r1, 2): (r_item, 3),
        (r_item, 3): (r1, 2),
    }
    guide = SpoilerGuide(
        logic,
        door_links=door_links,
        one_way_links=frozenset(),
        door_locks={(ROOM_LANDING_SITE, 2): "yellow", (r1, 2): "yellow"},
        item_locations={(r_item, 4): "Charge", (r_item, 5): "Nothing"},
        item_spheres={(r_item, 4): 1},
        objectives=("f_DefeatedKraid",),
        escape_rooms=(),
        refills={(ROOM_LANDING_SITE, SHIP_NODE_ID): "ship"},
    )
    world = BlindWorldGraph(logic)
    guide.seed_world(world)
    inv_1pb = InventorySnapshot(
        items=frozenset({"Morph", "Bombs", "SpaceJump", "Varia", "Gravity", "PowerBomb"}),
        flags=frozenset(),
        energy=199,
        max_energy=199,
        power_bombs=1,
        max_power_bombs=5,
    )
    # Only 1 PB available -> cannot cross two unopened yellow doors in one trip.
    assert guide.choose_next_goal(world, ROOM_LANDING_SITE, SHIP_NODE_ID, inv_1pb, require_safe_return=False) is None

    inv_2pb = InventorySnapshot(
        items=frozenset({"Morph", "Bombs", "SpaceJump", "Varia", "Gravity", "PowerBomb"}),
        flags=frozenset(),
        energy=199,
        max_energy=199,
        power_bombs=2,
        max_power_bombs=5,
    )
    plan = guide.choose_next_goal(world, ROOM_LANDING_SITE, SHIP_NODE_ID, inv_2pb, require_safe_return=False)
    assert plan is not None
    assert plan.target_room == r_item
    assert plan.target_node == 4


