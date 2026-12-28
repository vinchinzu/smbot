"""Offline unit tests for SpoilerGuide and Map Rando unlocked door overrides."""

from __future__ import annotations

from pathlib import Path
import pytest

from super_metroid.maprando import combat_adapter
from super_metroid.maprando.logic import InventorySnapshot, RoomLogicIndex
from unittest.mock import patch

from super_metroid.maprando import spoiler_guide as spoiler_guide_module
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


@pytest.mark.parametrize("seed_idx", list(range(1, 11)))
def test_spoiler_guide_clears_all_seeds_to_credits(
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
    inv_1pb_cap1 = InventorySnapshot(
        items=frozenset({"Morph", "Bombs", "SpaceJump", "Varia", "Gravity", "PowerBomb"}),
        flags=frozenset(),
        energy=199,
        max_energy=199,
        power_bombs=1,
        max_power_bombs=1,
    )
    # Only 1 PB capacity (Ship refill cannot grant 2) -> cannot cross two unopened yellow doors.
    assert guide.choose_next_goal(world, ROOM_LANDING_SITE, SHIP_NODE_ID, inv_1pb_cap1, require_safe_return=False) is None

    inv_1pb_refill = InventorySnapshot(
        items=frozenset({"Morph", "Bombs", "SpaceJump", "Varia", "Gravity", "PowerBomb"}),
        flags=frozenset(),
        energy=199,
        max_energy=199,
        power_bombs=1,
        max_power_bombs=5,
    )
    # G4 refill-then-cross: 1/5 PB at Ship plans Ship refill first, then crosses both yellow doors.
    plan_refill = guide.choose_next_goal(world, ROOM_LANDING_SITE, SHIP_NODE_ID, inv_1pb_refill, require_safe_return=False)
    assert plan_refill is not None
    assert plan_refill.target_room == r_item
    assert plan_refill.steps[0].kind == "intra_refill"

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
    assert plan.steps[0].kind != "intra_refill"


def test_pb_farm_goal_credits_post_farm_return_safety() -> None:
    """With 0 PB behind a yellow return door, Viola Farm (0xAB07:n3) is chosen directly, not chained to another farm."""
    logic = RoomLogicIndex.load_default()
    r_shaft = 0xAB07  # Post Crocomire Shaft (n3 = Viola Farm, 99.6% PB drop)
    r_boa = 0xD7E4    # Botwoon Energy Tank Room (n4 = Zoa Farm)
    door_links = {
        (ROOM_LANDING_SITE, 2): (r_shaft, 2),
        (r_shaft, 2): (ROOM_LANDING_SITE, 2),
        (r_shaft, 1): (r_boa, 1),
        (r_boa, 1): (r_shaft, 1),
    }
    guide = SpoilerGuide(
        logic,
        door_links=door_links,
        one_way_links=frozenset(),
        door_locks={(r_shaft, 2): "yellow"},
        item_locations={},
        item_spheres={},
        objectives=("f_DefeatedKraid",),
        escape_rooms=(),
        refills={(ROOM_LANDING_SITE, SHIP_NODE_ID): "ship"},
    )
    world = BlindWorldGraph(logic)
    guide.seed_world(world)
    inv_0pb = InventorySnapshot(
        items=frozenset({"Morph", "Gravity", "HiJump", "SpaceJump", "Varia", "PowerBomb", "Super", "Missile"}),
        flags=frozenset(),
        energy=250,
        max_energy=299,
        missiles=30,
        max_missiles=35,
        supers=2,
        max_supers=5,
        power_bombs=0,
        max_power_bombs=5,
    )
    plan = guide.choose_next_goal(world, r_shaft, 2, inv_0pb, need_ammo_refill=True, require_safe_return=True)
    assert plan is not None
    assert plan.goal_kind == "farm"
    assert plan.target_room == r_shaft
    assert plan.target_node == 3
    assert plan.can_return is True
    assert plan.steps[-1].kind == "farm"
    assert plan.steps[-1].node_sub_type == "PowerBomb"


def test_farm_spot_overhead_penalizes_tanky_lethal_and_low_odds_farms() -> None:
    """High-HP/lethal/Skree/4%-PB farm spots must be priced well above safe fast farms (Viola)."""
    from super_metroid.maprando.logic import FarmSpot

    logic = RoomLogicIndex.load_default()
    guide = SpoilerGuide(
        logic,
        door_links={},
        one_way_links=frozenset(),
        door_locks={},
        item_locations={},
        item_spheres={},
        objectives=("f_DefeatedKraid",),
        escape_rooms=(),
        refills={},
    )
    inv_low_power = InventorySnapshot(
        items=frozenset({"Morph", "Bombs", "Varia", "PowerBomb"}),
        energy=28,
        max_energy=99,
        power_bombs=0,
        max_power_bombs=5,
    )
    inv_plasma = InventorySnapshot(
        items=frozenset({"Morph", "Bombs", "Varia", "Plasma", "PowerBomb"}),
        energy=299,
        max_energy=299,
        power_bombs=0,
        max_power_bombs=5,
    )
    viola = FarmSpot(0xAB07, 3, 3, "Viola Farm", "PowerBomb", (("Viola", 4),), 1.016, 0)
    sciser = FarmSpot(0xD21C, 1, 1, "Sciser Farm", "PowerBomb", (("Sciser", 3),), 1.812, 0)
    geruta = FarmSpot(0xAC83, 1, 1, "Geruta Farm", "Energy", (("Geruta", 1),), 5.882, 320)
    zoa_pb = FarmSpot(0xD5EC, 1, 1, "Zoa Farm", "PowerBomb", (("Zoa", 3),), 0.118, 0)
    skree = FarmSpot(0xA3DD, 2, 2, "Skree Farm", "Missile", (("Skree", 2),), 1.333, 0)

    c_viola = guide._farm_spot_overhead(viola, 2.0, "PowerBomb", inv=inv_low_power)
    c_sciser_pb = guide._farm_spot_overhead(sciser, 2.0, "PowerBomb", inv=inv_low_power)
    c_sciser_plasma = guide._farm_spot_overhead(sciser, 2.0, "PowerBomb", inv=inv_plasma)
    c_geruta = guide._farm_spot_overhead(geruta, 4.0, "Energy", inv=inv_low_power)
    c_zoa_pb = guide._farm_spot_overhead(zoa_pb, 2.0, "PowerBomb", inv=inv_low_power)
    c_skree = guide._farm_spot_overhead(skree, 4.0, "Missile", inv=inv_low_power)

    # Viola (30 HP, 15 contact, 101% PB) has zero penalty; Sciser (200 HP, 120 lethal contact) is penalized heavily.
    assert c_viola == pytest.approx(2.0)
    assert c_sciser_pb > c_viola + 30.0
    # With Plasma + 299 HP, Sciser is no longer tanky or lethal.
    assert c_sciser_plasma < c_sciser_pb - 25.0
    # Lethal Geruta (60 dmg at 28 E), 4% Zoa PB, and self-destructing Skree all carry steep penalties.
    assert c_geruta > 28.0
    assert c_zoa_pb > 20.0
    assert c_skree > 14.0


def test_boss_ammo_only_refill_does_not_detour_to_energy_recharge(logic: RoomLogicIndex) -> None:
    """When a reachable boss only needs ammo (not HP), 494/499 HP must go to Ship, not an Energy Recharge."""
    r_hub = 0x9D19     # Big Pink (doors n1, n2, n9)
    r_erefill = 0xB026 # Nutella Refill (energy-only refill n3, door n1)
    r_kraid = 0xA59F   # Kraid's Room (door n1)
    r_mid = 0x9879     # Flyway (adds 1 extra hop to Ship so Energy Recharge is strictly closer!)
    door_links = {
        (r_hub, 1): (r_erefill, 1),
        (r_erefill, 1): (r_hub, 1),
        (r_hub, 2): (r_mid, 1),
        (r_mid, 1): (r_hub, 2),
        (r_mid, 2): (ROOM_LANDING_SITE, 2),
        (ROOM_LANDING_SITE, 2): (r_mid, 2),
        (r_hub, 9): (r_kraid, 1),
        (r_kraid, 1): (r_hub, 9),
    }
    guide = SpoilerGuide(
        logic,
        door_links=door_links,
        one_way_links=frozenset(),
        door_locks={},
        item_locations={(r_hub, 10): "Nothing", (r_hub, 11): "Nothing", (r_hub, 12): "Nothing"},
        item_spheres={},
        objectives=("f_DefeatedKraid",),
        escape_rooms=(),
        refills={(ROOM_LANDING_SITE, SHIP_NODE_ID): "ship", (r_erefill, 3): "energy"},
    )
    world = BlindWorldGraph(logic)
    guide.seed_world(world)
    # 494/499 HP (plenty for Kraid!), 0/10 Missiles, 2/5 Supers (needs ammo only; no Charge).
    inv = InventorySnapshot(
        items=frozenset({"Morph", "Bombs", "SpaceJump", "Gravity", "Varia", "Missile", "Super"}),
        flags=frozenset(),
        energy=494,
        max_energy=499,
        missiles=0,
        max_missiles=10,
        supers=2,
        max_supers=5,
    )
    assert guide._boss_refill_needs(r_kraid, inv) == (False, True)
    plan = guide.choose_next_goal(world, r_hub, 2, inv, need_ammo_refill=True)
    assert plan is not None
    assert plan.goal_kind == "utility"
    assert plan.target_room == ROOM_LANDING_SITE
    assert plan.target_node == SHIP_NODE_ID


def test_distant_boss_prep_refill_does_not_preempt_core_item(logic: RoomLogicIndex) -> None:
    """A far ship top-up for a boss must rank behind a nearby Charge Beam (Seed 1 ping-pong)."""
    r_hub = 0x9D19  # Big Pink (doors n1, n2, n9)
    r_mid = 0x9879  # Flyway, chained to put the Ship far away
    r_item = 0x9E9F  # Morph Ball Room (doors n2/n3, item n4)
    r_kraid = 0xA59F
    door_links = {
        (r_hub, 1): (r_item, 3),
        (r_item, 3): (r_hub, 1),
        (r_hub, 2): (r_mid, 1),
        (r_mid, 1): (r_hub, 2),
        (r_mid, 2): (ROOM_LANDING_SITE, 2),
        (ROOM_LANDING_SITE, 2): (r_mid, 2),
        (r_hub, 9): (r_kraid, 1),
        (r_kraid, 1): (r_hub, 9),
    }
    guide = SpoilerGuide(
        logic,
        door_links=door_links,
        one_way_links=frozenset(),
        door_locks={},
        item_locations={
            (r_item, 4): "Charge",
            (r_item, 5): "Nothing",
            (r_hub, 10): "Nothing",
            (r_hub, 11): "Nothing",
            (r_hub, 12): "Nothing",
        },
        item_spheres={(r_item, 4): 1},
        objectives=("f_DefeatedKraid",),
        escape_rooms=(),
        refills={(ROOM_LANDING_SITE, SHIP_NODE_ID): "ship"},
    )
    world = BlindWorldGraph(logic)
    guide.seed_world(world)
    inv = InventorySnapshot(
        items=frozenset({"Morph", "Bombs", "SpaceJump", "Gravity", "Varia", "Missile", "Super"}),
        flags=frozenset(),
        energy=494,
        max_energy=499,
        missiles=0,
        max_missiles=10,
        supers=2,
        max_supers=5,
    )
    with patch.object(spoiler_guide_module, "BOSS_PREP_REFILL_NEAR_COST", 0.0):
        plan = guide.choose_next_goal(world, r_hub, 2, inv, need_ammo_refill=True)
    assert plan is not None
    assert plan.goal_kind == "item"
    assert plan.target_room == r_item


def test_in_search_energy_and_pb_farm_escapes_high_damage_pb_bottleneck(
    logic: RoomLogicIndex,
) -> None:
    """Low HP + 0 PB behind Red Kihunter Shaft (150 dmg, 3 PB) plans farm Energy+PB to reach Ship/item."""
    r_farm = 0xA7B3  # Cathedral Entrance (n2 = Sova & Dessgeega Energy + PB farm)
    r_rks = 0xB585   # Red Kihunter Shaft (n2 -> n4 requires 3 PB + 150 dmg)
    r_dest = 0x9E9F  # Morph Ball Room (item n4)
    door_links = {
        (r_farm, 2): (r_rks, 2),
        (r_rks, 2): (r_farm, 2),
        (r_rks, 4): (ROOM_LANDING_SITE, 2),
        (ROOM_LANDING_SITE, 2): (r_rks, 4),
        (ROOM_LANDING_SITE, 4): (r_dest, 3),
        (r_dest, 3): (ROOM_LANDING_SITE, 4),
    }
    guide = SpoilerGuide(
        logic,
        door_links=door_links,
        one_way_links=frozenset(),
        door_locks={},
        item_locations={(r_dest, 4): "Bombs", (r_dest, 5): "Nothing"},
        item_spheres={(r_dest, 4): 1},
        objectives=("f_DefeatedKraid",),
        escape_rooms=(),
        refills={(ROOM_LANDING_SITE, SHIP_NODE_ID): "ship"},
    )
    world = BlindWorldGraph(logic)
    guide.seed_world(world)
    # 113/299 HP (<150 dmg) and 0/5 PB (<3 PB), no Bombs -> must farm Energy + PB at 0xA7B3:n2 first!
    inv = InventorySnapshot(
        items=frozenset({"Morph", "SpaceJump", "Gravity", "Varia", "Charge", "Spazer", "PowerBomb", "Missile", "Super"}),
        flags=frozenset(),
        energy=113,
        max_energy=299,
        missiles=7,
        max_missiles=10,
        supers=4,
        max_supers=10,
        power_bombs=0,
        max_power_bombs=5,
    )
    plan = guide.choose_next_goal(world, r_farm, 2, inv, need_ammo_refill=True, require_safe_return=True)
    assert plan is not None
    assert plan.can_return is True
    assert any(st.room_id == r_farm and st.kind == "farm" for st in plan.steps)
    assert plan.target_room in (r_dest, ROOM_LANDING_SITE)


def test_shinespark_route_requires_main_energy_not_reserve(logic: RoomLogicIndex) -> None:
    """Aqueduct n2->n7 shinespark (40 dmg) cannot run at 45 main HP even with 100 reserve HP."""
    r_aq = 0xD5A7  # Aqueduct (n2 -> n7 Shinespark, frames=40)
    door_links = {
        (ROOM_LANDING_SITE, 2): (r_aq, 2),
        (r_aq, 2): (ROOM_LANDING_SITE, 2),
    }
    guide = SpoilerGuide(
        logic,
        door_links=door_links,
        one_way_links=frozenset(),
        door_locks={},
        item_locations={(r_aq, 7): "Wave", (r_aq, 8): "Nothing"},
        item_spheres={(r_aq, 7): 1},
        objectives=("f_DefeatedKraid",),
        escape_rooms=(),
        refills={(ROOM_LANDING_SITE, SHIP_NODE_ID): "ship"},
    )
    world = BlindWorldGraph(logic)
    guide.seed_world(world)

    # 45 main HP + 100 reserve HP: cannot directly shinespark n2->n7; must refill at Ship first!
    inv_low_main = InventorySnapshot(
        items=frozenset({"Morph", "Bombs", "Gravity", "Varia", "SpeedBooster", "SpaceJump"}),
        flags=frozenset(),
        energy=45,
        max_energy=99,
        reserve_energy=100,
    )
    plan_low = guide.choose_next_goal(world, r_aq, 2, inv_low_main)
    assert plan_low is not None
    assert not (
        plan_low.steps[0].room_id == r_aq
        and plan_low.steps[0].from_node == 2
        and plan_low.steps[0].to_node == 7
    )
    assert any(st.kind == "intra_refill" and st.room_id == ROOM_LANDING_SITE for st in plan_low.steps)

    # 75 main HP (0 reserve): directly shinesparks n2->n7 without leaving Aqueduct!
    inv_ok_main = InventorySnapshot(
        items=frozenset({"Morph", "Bombs", "Gravity", "Varia", "SpeedBooster", "SpaceJump"}),
        flags=frozenset(),
        energy=75,
        max_energy=99,
        reserve_energy=0,
    )
    plan_ok = guide.choose_next_goal(world, r_aq, 2, inv_ok_main)
    assert plan_ok is not None
    assert plan_ok.target_room == r_aq
    assert plan_ok.target_node == 7
    assert plan_ok.steps[0].room_id == r_aq
    assert plan_ok.steps[0].to_node == 7







def test_reserves_count_before_a_boss_prep_energy_detour(logic: RoomLogicIndex) -> None:
    """136/199 HP with a full reserve goes to Kraid; station detours flipped on and off (Seed 2)."""
    r_hub, r_erefill, r_kraid = 0x9D19, 0xB026, 0xA59F
    door_links = {
        (r_hub, 1): (r_erefill, 1),
        (r_erefill, 1): (r_hub, 1),
        (r_hub, 2): (r_kraid, 1),
        (r_kraid, 1): (r_hub, 2),
    }
    guide = SpoilerGuide(
        logic,
        door_links=door_links,
        one_way_links=frozenset(),
        door_locks={},
        item_locations={(r_hub, 10): "Nothing", (r_hub, 11): "Nothing", (r_hub, 12): "Nothing"},
        item_spheres={},
        objectives=("f_DefeatedKraid",),
        escape_rooms=(),
        refills={(r_erefill, 3): "energy"},
    )
    world = BlindWorldGraph(logic)
    guide.seed_world(world)
    inv = InventorySnapshot(
        items=frozenset({"Morph", "Bombs", "SpaceJump", "Gravity", "Varia", "Missile", "Super", "ETank"}),
        flags=frozenset(),
        energy=136,
        max_energy=199,
        reserve_energy=100,
        missiles=15,
        max_missiles=15,
        supers=3,
        max_supers=5,
    )
    plan = guide.choose_next_goal(
        world, r_hub, 1, inv, boss_ready_rooms=frozenset({r_kraid}), require_safe_return=False,
    )
    assert plan is not None
    assert (plan.goal_kind, plan.target_room) == ("boss", r_kraid)


def test_strong_loadout_demotes_remaining_upgrades_below_bosses() -> None:
    from super_metroid.maprando.spoiler_guide import _is_boss_loadout

    strong = {"Charge", "Varia", "Gravity", "Morph"}
    assert _is_boss_loadout(strong, 499, 10)
    assert not _is_boss_loadout(strong, 399, 10)
    assert not _is_boss_loadout(strong - {"Charge"}, 499, 10)
    assert not _is_boss_loadout(strong, 499, 5)


def test_uncharged_kraid_short_of_supers_farms_them_first(logic: RoomLogicIndex) -> None:
    """With no Ship route, 1 Super and no ready objective, the next goal is a Super farm (Seed 2)."""
    r_hub, r_farm, r_kraid = 0x9D19, 0xACB3, 0xA59F
    door_links = {
        (r_hub, 1): (r_farm, 7),
        (r_farm, 7): (r_hub, 1),
        (r_hub, 2): (r_kraid, 1),
        (r_kraid, 1): (r_hub, 2),
    }
    guide = SpoilerGuide(
        logic,
        door_links=door_links,
        one_way_links=frozenset(),
        door_locks={},
        item_locations={},
        item_spheres={},
        objectives=("f_DefeatedKraid",),
        escape_rooms=(),
        refills={},
    )
    world = BlindWorldGraph(logic)
    guide.seed_world(world)
    inv = InventorySnapshot(
        items=frozenset({"Morph", "Bombs", "SpaceJump", "Gravity", "Varia", "Missile", "Super"}),
        flags=frozenset(),
        energy=299,
        max_energy=299,
        missiles=20,
        max_missiles=20,
        supers=1,
        max_supers=5,
    )
    plan = guide.choose_next_goal(world, r_hub, 1, inv, require_safe_return=False)
    assert plan is not None
    assert (plan.goal_kind, plan.steps[-1].node_sub_type) == ("farm", "Super")


def test_maprando_logic_unlocks_runway_shinespark_and_pb_preference(logic: RoomLogicIndex) -> None:
    # 1. Tourian Escape Room 1 n1 (vanilla closedWall) is a normal randomized blue door in Map Rando.
    te1 = logic.by_snes_room_id(0xDE4D)
    assert te1 is not None
    assert te1.nodes[1].node_sub_type.lower() == "blue"
    # 2. Pit Room Left (0x975C:n1) is unlocked without Zebes Awake / Morph+Missile.
    base_inv = InventorySnapshot(items=frozenset(), flags=frozenset({"f_TourianOpen"}), energy=99, max_energy=99)
    pit_r = logic.reachable_in_room(0x975C, 2, base_inv)
    assert 1 in pit_r.reachable_nodes
    # 3. Landing Site n5 -> n3 Shinespark honors excessFrames at 99 HP.
    sp_inv = InventorySnapshot(
        items=frozenset({"SpeedBooster"}), flags=frozenset({"f_TourianOpen"}), energy=99, max_energy=99,
    )
    ls_r = logic.reachable_in_room(ROOM_LANDING_SITE, SHIP_NODE_ID, sp_inv)
    assert 3 in ls_r.reachable_nodes
    # 4. Basic leaveWithRunway -> comeInRunning (The Moat n1 -> n3 Run Through Door, minTiles=3.0).
    moat_no_rw = logic.reachable_in_room(0x95FF, 1, base_inv, entry_runway_tiles=0.0)
    moat_with_rw = logic.reachable_in_room(0x95FF, 1, base_inv, entry_runway_tiles=3.0)
    assert 3 not in moat_no_rw.reachable_nodes
    assert 3 in moat_with_rw.reachable_nodes
    # 5. Bomb-less Morph Ball Room n1 -> n5 avoids 3-PB Sidehopper Kill and succeeds with 1 PB Run Through.
    pb_inv = InventorySnapshot(
        items=frozenset({"Morph", "PowerBomb", "Gravity"}),
        flags=frozenset({"f_TourianOpen"}),
        energy=199, max_energy=199, power_bombs=5, max_power_bombs=5,
    )
    mb_r = logic.reachable_in_room(0x9E9F, 1, pb_inv)
    assert 5 in mb_r.reachable_nodes
    assert mb_r.reachable_nodes[5].min_ammo.get("PowerBomb", 0) <= 2
    pb1_inv = InventorySnapshot(
        items=frozenset({"Morph", "PowerBomb", "Varia", "Gravity"}),
        flags=frozenset({"f_TourianOpen"}),
        energy=199, max_energy=199, power_bombs=1, max_power_bombs=5,
    )
    mb_r1 = logic.reachable_in_room(0x9E9F, 1, pb1_inv)
    assert 5 in mb_r1.reachable_nodes
    assert mb_r1.reachable_nodes[5].min_ammo.get("PowerBomb", 0) == 1


def test_arrival_state_boss_readiness_refills_before_green_door_kraid(logic: RoomLogicIndex) -> None:
    """When crossing a green door drops Supers below Kraid readiness (3->2), refill/farm first (Seed 2)."""
    r_hub, r_kraid = 0x9D19, 0xA59F
    door_links = {
        (ROOM_LANDING_SITE, 2): (r_hub, 1),
        (r_hub, 1): (ROOM_LANDING_SITE, 2),
        (r_hub, 2): (r_kraid, 1),
        (r_kraid, 1): (r_hub, 2),
    }
    guide = SpoilerGuide(
        logic,
        door_links=door_links,
        one_way_links=frozenset(),
        door_locks={(r_hub, 2): "green"},
        item_locations={(r_hub, 10): "Nothing", (r_hub, 11): "Nothing", (r_hub, 12): "Nothing"},
        item_spheres={},
        objectives=("f_DefeatedKraid",),
        escape_rooms=(),
        refills={(ROOM_LANDING_SITE, SHIP_NODE_ID): "ship"},
    )
    world = BlindWorldGraph(logic)
    guide.seed_world(world)
    # 3/5 Supers: ready at hub, but opening green door (r_hub, 2) leaves only 2 Supers at Kraid!
    inv = InventorySnapshot(
        items=frozenset({"Morph", "Bombs", "SpaceJump", "Gravity", "Varia", "Missile", "Super"}),
        flags=frozenset(),
        energy=299, max_energy=299, missiles=10, max_missiles=10, supers=3, max_supers=5,
    )
    boss_ready = combat_adapter.ready_boss_rooms(inv, inv.flags)
    assert r_kraid in boss_ready
    plan = guide.choose_next_goal(world, r_hub, 1, inv, boss_ready_rooms=boss_ready)
    assert plan is not None
    # Must visit Ship to top up Supers to 5 BEFORE fighting Kraid (never walk straight into Kraid with 2S!).
    kraid_idx = next((i for i, st in enumerate(plan.steps) if st.room_id == r_kraid), None)
    refill_idx = next((i for i, st in enumerate(plan.steps) if st.kind == "intra_refill"), None)
    assert refill_idx is not None
    if kraid_idx is not None:
        assert refill_idx < kraid_idx


def test_local_detour_suppressed_after_edge_failure_and_observed_pb_burn(logic: RoomLogicIndex) -> None:
    """Failed local-detour item node stops preempting core items; observed bomb-less PB burn is priced in."""
    r_hj, r_core = 0xAA41, 0xA107
    door_links = {
        (ROOM_LANDING_SITE, 2): (r_hj, 2),
        (r_hj, 2): (ROOM_LANDING_SITE, 2),
        (r_hj, 1): (r_core, 1),
        (r_core, 1): (r_hj, 1),
    }
    guide = SpoilerGuide(
        logic,
        door_links=door_links,
        one_way_links=frozenset(),
        door_locks={},
        item_locations={(r_hj, 3): "Spazer", (r_hj, 4): "ReserveTank", (r_core, 2): "Gravity"},
        item_spheres={(r_hj, 3): 2, (r_hj, 4): 4, (r_core, 2): 3},
        objectives=("f_DefeatedKraid",),
        escape_rooms=(),
        refills={(ROOM_LANDING_SITE, SHIP_NODE_ID): "ship"},
    )
    world = BlindWorldGraph(logic)
    guide.seed_world(world)
    world.observe_item_collected(r_hj, 3, "Spazer")
    # Record a failure reaching ReserveTank n4 from n2; standing at n3 must NOT boost n4 as local-detour!
    world.observe_execution_failure(r_hj, 2, 4)
    inv_no_bombs = InventorySnapshot(
        items=frozenset({"Morph", "SpaceJump", "PowerBomb", "Super", "Missile", "Spazer"}),
        flags=frozenset(),
        energy=299, max_energy=299, missiles=10, max_missiles=10, supers=5, max_supers=5,
        power_bombs=1, max_power_bombs=5,
    )
    plan = guide.choose_next_goal(world, r_hj, 3, inv_no_bombs)
    assert plan is not None
    assert (plan.target_room, plan.target_node) == (r_core, 2)

    # Observed bomb-less PB drain (2 PBs on r_hj 2->1) makes 1-PB crossing to r_core infeasible until Bombs!
    stats = ExecutionStats()
    stats.record_step(r_hj, 2, 1, success=True, pb_loss=2)
    plan_pb_short = guide.choose_next_goal(
        world, r_hj, 2, inv_no_bombs, execution_stats=stats, require_safe_return=True,
    )
    # With only 1 PB and observed 2-PB cost on 2->1, cannot step straight across r_hj 2->1 without refilling!
    assert plan_pb_short is None or not (
        plan_pb_short.steps[0].room_id == r_hj
        and plan_pb_short.steps[0].from_node == 2
        and plan_pb_short.steps[0].to_node == 1
    )
    # Once Bombs are owned, bomb-less PB burn no longer blocks r_hj 2->1!
    inv_with_bombs = inv_no_bombs.with_item("Bombs")
    plan_bombs = guide.choose_next_goal(
        world, r_hj, 2, inv_with_bombs, execution_stats=stats, require_safe_return=True,
    )
    assert plan_bombs is not None
    assert (plan_bombs.target_room, plan_bombs.target_node) == (r_core, 2)


def test_refill_streak_never_hard_bans_ship_when_pb_zero_or_in_room(logic: RoomLogicIndex) -> None:
    """High refill streak must not hard-ban Ship refill when PB==0 or standing in Landing Site (Seed 7)."""
    r_hub = 0x9D19
    door_links = {
        (ROOM_LANDING_SITE, 2): (r_hub, 1),
        (r_hub, 1): (ROOM_LANDING_SITE, 2),
    }
    guide = SpoilerGuide(
        logic,
        door_links=door_links,
        one_way_links=frozenset(),
        door_locks={},
        item_locations={},
        item_spheres={},
        objectives=("f_DefeatedKraid",),
        escape_rooms=(),
        refills={(ROOM_LANDING_SITE, SHIP_NODE_ID): "ship"},
    )
    world = BlindWorldGraph(logic)
    guide.seed_world(world)
    world._refill_no_progress_streak[(ROOM_LANDING_SITE, SHIP_NODE_ID)] = 3
    inv = InventorySnapshot(
        items=frozenset({"Morph", "SpaceJump", "PowerBomb"}),
        flags=frozenset(),
        energy=120, max_energy=299, power_bombs=0, max_power_bombs=5,
    )
    plan = guide.choose_next_goal(world, ROOM_LANDING_SITE, 2, inv, need_ammo_refill=True)
    assert plan is not None
    assert plan.goal_kind == "utility"
    assert (plan.target_room, plan.target_node) == (ROOM_LANDING_SITE, SHIP_NODE_ID)


def test_maridia_tube_n2_break_and_golden_torizo_n1_safe_entry(logic: RoomLogicIndex) -> None:
    """Maridia Tube breaks from n2 as well as n5; Golden Torizo n1 is enterable without GT readiness."""
    r_tube, r_gt = 0xCEFB, 0xB283
    door_links = {
        (ROOM_LANDING_SITE, 2): (r_tube, 2),
        (r_tube, 2): (ROOM_LANDING_SITE, 2),
        (ROOM_LANDING_SITE, 4): (r_gt, 1),
        (r_gt, 1): (ROOM_LANDING_SITE, 4),
    }
    guide = SpoilerGuide(
        logic,
        door_links=door_links,
        one_way_links=frozenset(),
        door_locks={},
        item_locations={(r_gt, 3): "Wave"},
        item_spheres={(r_gt, 3): 1},
        objectives=("f_DefeatedKraid",),
        escape_rooms=(),
        refills={(ROOM_LANDING_SITE, SHIP_NODE_ID): "ship"},
    )
    world = BlindWorldGraph(logic)
    guide.seed_world(world)
    # 1. Golden Torizo n1->n3 item is reachable even with empty boss_ready_rooms!
    inv_gt = InventorySnapshot(
        items=frozenset({"Morph", "Bombs", "SpaceJump", "Gravity", "Varia", "Missile"}),
        flags=frozenset(),
        energy=99, max_energy=99, missiles=10, max_missiles=10,
    )
    plan_gt = guide.choose_next_goal(world, ROOM_LANDING_SITE, SHIP_NODE_ID, inv_gt, boss_ready_rooms=frozenset())
    assert plan_gt is not None
    assert (plan_gt.target_room, plan_gt.target_node) == (r_gt, 3)

    # 2. Maridia Tube break planned from n2 when PB is owned and item is already collected.
    world.observe_item_collected(r_gt, 3, "Wave")
    inv_pb = InventorySnapshot(
        items=frozenset({"Morph", "PowerBomb", "SpaceJump"}),
        flags=frozenset(),
        energy=199, max_energy=199, power_bombs=5, max_power_bombs=5,
    )
    plan_tube = guide.choose_next_goal(world, ROOM_LANDING_SITE, SHIP_NODE_ID, inv_pb, boss_ready_rooms=frozenset())
    assert plan_tube is not None
    assert plan_tube.goal_kind == "event"
    assert plan_tube.steps[-1].kind == "break_tube"
    assert plan_tube.target_room == r_tube
    assert plan_tube.target_node in (2, 5)


def test_escape_hyper_beam_clears_all_20_seeds_even_with_zero_ammo(logic: RoomLogicIndex) -> None:
    """With Map Rando Hyper Beam escape rules, every seed 1-20 escapes to Ship even at 0 ammo."""
    checked = 0
    for seed_idx in range(1, 21):
        sp = Path(f"roms/maprando/seed_{seed_idx}/spoiler.json")
        if not sp.is_file():
            continue
        checked += 1
        guide = SpoilerGuide.from_file(sp, logic)
        world = BlindWorldGraph(logic)
        guide.seed_world(world)
        mb_exit = world.door_links.get((ROOM_MOTHER_BRAIN, 1))
        assert mb_exit is not None, f"Seed {seed_idx} missing MB exit"
        # Dry post-MB kit: 0 Missiles, 0 Supers, 0 PBs, no Wave/Plasma/Crocomire/MetalPirates!
        dry_inv = InventorySnapshot(
            items=frozenset({"Morph", "SpaceJump", "Gravity", "Varia", "SpeedBooster"}),
            flags=frozenset({"f_TourianOpen", *guide.objectives, FLAG_MOTHER_BRAIN, FLAG_MARIDIA_TUBE_BROKEN}),
            energy=150, max_energy=499, missiles=0, max_missiles=20, supers=0, max_supers=10, power_bombs=0, max_power_bombs=5,
        )
        plan = guide.choose_next_goal(world, mb_exit[0], mb_exit[1], dry_inv, escape_active=True)
        assert plan is not None, f"Seed {seed_idx} failed zero-ammo escape from 0x{mb_exit[0]:04X}:n{mb_exit[1]}"
        assert plan.goal_kind == "escape"
        assert (plan.target_room, plan.target_node) == (ROOM_LANDING_SITE, SHIP_NODE_ID)
        assert plan.steps[-1].kind == "escape_ship"
    if checked == 0:
        pytest.skip("No local spoiler.json files present")


def test_pre_mb_escape_viability_gate_fetches_speedbooster_on_seed7(logic: RoomLogicIndex) -> None:
    """Before fighting Mother Brain, verify current movement kit can actually escape (Seed 7 needs SpeedBooster)."""
    sp7 = Path("roms/maprando/seed_7/spoiler.json")
    if not sp7.is_file():
        pytest.skip("Local seed_7 spoiler.json not present")
    guide = SpoilerGuide.from_file(sp7, logic)
    world = BlindWorldGraph(logic)
    guide.seed_world(world)
    inv_no_sb = InventorySnapshot(
        items=frozenset({"Morph", "Bombs", "SpaceJump", "Gravity", "Varia", "Charge", "Super", "Missile", "PowerBomb"}),
        flags=frozenset({"f_TourianOpen", *guide.objectives, FLAG_MARIDIA_TUBE_BROKEN}),
        energy=499, max_energy=499, missiles=35, max_missiles=35, supers=20, max_supers=20, power_bombs=5, max_power_bombs=5,
    )
    boss_ready = combat_adapter.ready_boss_rooms(inv_no_sb, inv_no_sb.flags)
    assert ROOM_MOTHER_BRAIN in boss_ready
    # Without SpeedBooster, Seed 7's escape cannot clear Early Supers -> must fetch escape movement item first!
    p_before = guide.choose_next_goal(world, ROOM_LANDING_SITE, SHIP_NODE_ID, inv_no_sb, boss_ready_rooms=boss_ready)
    assert p_before is not None
    assert p_before.goal_kind == "item"
    assert "escape-req" in p_before.reason

    # Once SpeedBooster is collected, routes straight into Mother Brain!
    inv_with_sb = inv_no_sb.with_item("SpeedBooster")
    p_after = guide.choose_next_goal(
        world, ROOM_LANDING_SITE, SHIP_NODE_ID, inv_with_sb,
        boss_ready_rooms=combat_adapter.ready_boss_rooms(inv_with_sb, inv_with_sb.flags),
    )
    assert p_after is not None
    assert (p_after.goal_kind, p_after.target_room) == ("boss", ROOM_MOTHER_BRAIN)


def test_boss_loadout_keeps_ridley_beam_at_tier1_until_owned(logic: RoomLogicIndex) -> None:
    """When Ridley remains and neither Plasma nor Spazer is owned, keep them tier 1."""
    guide = SpoilerGuide(
        logic,
        door_links={}, one_way_links=frozenset(), door_locks={},
        item_locations={}, item_spheres={},
        objectives=("f_DefeatedKraid", "f_DefeatedRidley"),
        escape_rooms=(), refills={},
    )
    inv_no_beam = InventorySnapshot(
        items=frozenset({"Morph", "SpaceJump", "Varia", "Gravity", "Charge", "Super", "Missile"}),
        flags=frozenset({"f_TourianOpen"}),
        energy=499, max_energy=499, missiles=20, max_missiles=20, supers=10, max_supers=10,
    )
    assert guide._classify_item_priority("Plasma", 5, inv_no_beam)[0] == 1
    assert guide._classify_item_priority("Spazer", 5, inv_no_beam)[0] == 1
    assert guide._classify_item_priority("XRayScope", 5, inv_no_beam)[0] == 5
    assert guide._classify_item_priority("ScrewAttack", 5, inv_no_beam)[0] == 3
    inv_with_spazer = inv_no_beam.with_item("Spazer")
    assert guide._classify_item_priority("Plasma", 5, inv_with_spazer)[0] == 3


def test_boss_readiness_alignment_no_plasma_mb_and_golden_torizo(logic: RoomLogicIndex) -> None:
    """Match #25 verified thresholds: no-Plasma MB tops up to >=499 HP; GT requires Charge+Plasma."""
    r_gt = combat_adapter.ROOM_GOLDEN_TORIZO
    door_links = {
        (ROOM_LANDING_SITE, 2): (ROOM_MOTHER_BRAIN, 2),
        (ROOM_MOTHER_BRAIN, 2): (ROOM_LANDING_SITE, 2),
        (ROOM_LANDING_SITE, 4): (r_gt, 2),
        (r_gt, 2): (ROOM_LANDING_SITE, 4),
    }
    guide = SpoilerGuide(
        logic,
        door_links=door_links, one_way_links=frozenset(), door_locks={},
        item_locations={(r_gt, 4): "ETank"}, item_spheres={(r_gt, 4): 5},
        objectives=("f_DefeatedKraid",), escape_rooms=(),
        refills={(ROOM_LANDING_SITE, SHIP_NODE_ID): "ship"},
    )
    world = BlindWorldGraph(logic)
    guide.seed_world(world)

    # 1. No-Plasma Mother Brain at 380/599 HP must refill at Ship to >=499 before entering MB!
    inv_mb_low = InventorySnapshot(
        items=frozenset({"Morph", "Bombs", "SpaceJump", "Gravity", "Varia", "Charge", "Super", "Missile", "PowerBomb"}),
        flags=frozenset({"f_TourianOpen", "f_DefeatedKraid"}),
        energy=380, max_energy=599, missiles=35, max_missiles=35, supers=20, max_supers=20, power_bombs=5, max_power_bombs=5,
    )
    br_mb = combat_adapter.ready_boss_rooms(inv_mb_low, inv_mb_low.flags)
    assert ROOM_MOTHER_BRAIN in br_mb
    p_mb = guide.choose_next_goal(world, ROOM_LANDING_SITE, 2, inv_mb_low, boss_ready_rooms=br_mb)
    assert p_mb is not None
    assert any(st.kind == "intra_refill" for st in p_mb.steps)

    # 2. Golden Torizo without Plasma is NOT proactively targeted from Landing Site even when in boss_ready_rooms!
    inv_gt_no_plasma = InventorySnapshot(
        items=frozenset({"Morph", "Bombs", "SpaceJump", "Gravity", "Varia", "Charge", "Super", "Missile"}),
        flags=frozenset({"f_TourianOpen"}),
        energy=499, max_energy=499, missiles=20, max_missiles=20, supers=10, max_supers=10,
    )
    br_gt = combat_adapter.ready_boss_rooms(inv_gt_no_plasma, inv_gt_no_plasma.flags)
    assert r_gt in br_gt
    p_gt_skip = guide.choose_next_goal(world, ROOM_LANDING_SITE, SHIP_NODE_ID, inv_gt_no_plasma, boss_ready_rooms=br_gt)
    assert p_gt_skip is None or p_gt_skip.target_room != r_gt

    # With Charge + Ice + Spazer at E>=499 (#54 normal 6/6), GT is ready and targeted cleanly.
    inv_gt_normal = inv_gt_no_plasma.with_item("Ice").with_item("Spazer")
    p_gt_normal = guide.choose_next_goal(
        world, ROOM_LANDING_SITE, SHIP_NODE_ID, inv_gt_normal,
        boss_ready_rooms=combat_adapter.ready_boss_rooms(inv_gt_normal, inv_gt_normal.flags),
    )
    assert p_gt_normal is not None and p_gt_normal.goal_kind == "boss" and p_gt_normal.target_room == r_gt

    # With Charge + Plasma, GT becomes ready and is targeted cleanly.
    inv_gt_plasma = inv_gt_no_plasma.with_item("Plasma")
    p_gt_ok = guide.choose_next_goal(
        world, ROOM_LANDING_SITE, SHIP_NODE_ID, inv_gt_plasma,
        boss_ready_rooms=combat_adapter.ready_boss_rooms(inv_gt_plasma, inv_gt_plasma.flags),
    )
    assert p_gt_ok is not None and p_gt_ok.goal_kind == "boss" and p_gt_ok.target_room == r_gt


def test_escape_ship_retry_stays_inside_landing_site_after_one_failure(logic: RoomLogicIndex) -> None:
    """During escape in Landing Site, a single Ship failure must retry 1->5 directly instead of leaving."""
    r_adj = 0xA9E5  # Hi Jump Boots Room (adjacent door)
    door_links = {
        (ROOM_LANDING_SITE, 2): (r_adj, 1),
        (r_adj, 1): (ROOM_LANDING_SITE, 2),
    }
    guide = SpoilerGuide(
        logic,
        door_links=door_links, one_way_links=frozenset(), door_locks={},
        item_locations={}, item_spheres={}, objectives=("f_DefeatedKraid",),
        escape_rooms=(ROOM_LANDING_SITE,),
        refills={(ROOM_LANDING_SITE, SHIP_NODE_ID): "ship"},
    )
    world = BlindWorldGraph(logic)
    guide.seed_world(world)
    world.observe_execution_failure(ROOM_LANDING_SITE, 1, SHIP_NODE_ID)

    inv = InventorySnapshot(
        items=frozenset({"Morph", "SpaceJump", "Gravity", "Varia", "Charge", "Wave", "Plasma"}),
        flags=frozenset({"f_DefeatedKraid", "f_DefeatedMotherBrain"}),
        energy=499, max_energy=499, missiles=0, max_missiles=20, supers=0, max_supers=10, power_bombs=0, max_power_bombs=5,
    )
    plan = guide.choose_next_goal(world, ROOM_LANDING_SITE, 1, inv, escape_active=True)
    assert plan is not None
    assert plan.goal_kind == "escape"
    assert len(plan.steps) == 1
    assert plan.steps[0].room_id == ROOM_LANDING_SITE
    assert plan.steps[0].from_node == 1
    assert plan.steps[0].to_node == SHIP_NODE_ID
    assert plan.steps[0].kind == "escape_ship"


def test_core_progression_item_in_room_not_tagged_local_detour(logic: RoomLogicIndex) -> None:
    """First PowerBomb (tier-1 core item) in Mama Turtle Room must NOT be tagged (local-detour)."""
    r_mt = 0xD055  # Mama Turtle Room (n1 door, n3 hidden right item)
    r_hj = 0xAA41  # Hi Jump Energy Tank Room (n2 door, n4 item)
    door_links = {
        (ROOM_LANDING_SITE, 3): (r_mt, 1),
        (r_mt, 1): (ROOM_LANDING_SITE, 3),
        (ROOM_LANDING_SITE, 2): (r_hj, 2),
        (r_hj, 2): (ROOM_LANDING_SITE, 2),
    }
    guide = SpoilerGuide(
        logic,
        door_links=door_links, one_way_links=frozenset(), door_locks={},
        item_locations={(r_mt, 3): "PowerBomb", (r_hj, 4): "ReserveTank"},
        item_spheres={(r_mt, 3): 5, (r_hj, 4): 8},
        objectives=("f_DefeatedKraid",), escape_rooms=(),
        refills={(ROOM_LANDING_SITE, SHIP_NODE_ID): "ship"},
    )
    world = BlindWorldGraph(logic)
    guide.seed_world(world)

    inv = InventorySnapshot(
        items=frozenset({"Morph", "Bombs", "Super", "SpeedBooster", "Gravity", "ETank"}),
        energy=199, max_energy=199, missiles=0, max_missiles=0, supers=10, max_supers=10,
        power_bombs=0, max_power_bombs=0,
    )
    p_pb = guide.choose_next_goal(world, r_mt, 1, inv)
    assert p_pb is not None and p_pb.target_room == r_mt and p_pb.target_node == 3
    assert "(local-detour)" not in p_pb.reason
    assert "(S5)" in p_pb.reason

    # Optional ReserveTank (tier-3) in current room IS still tagged (local-detour).
    world.observe_item_collected(r_hj, 3, "ETank")
    p_rt = guide.choose_next_goal(world, r_hj, 2, inv)
    assert p_rt is not None and p_rt.target_room == r_hj and p_rt.target_node == 4
    assert "(local-detour)" in p_rt.reason


def test_observed_heat_run_drain_marks_unsafe_even_under_ignore_stats(logic: RoomLogicIndex) -> None:
    """Observed 130 HP heat drain on 0xB40A n2->n3 blocks unsafe re-entry at E=199 without Varia."""
    from super_metroid.maprando.world import ExecutionStats

    r_mm = 0xB40A  # Mickey Mouse Room (heated; n2 door, n3 item)
    door_links = {
        (ROOM_LANDING_SITE, 2): (r_mm, 2),
        (r_mm, 2): (ROOM_LANDING_SITE, 2),
    }
    guide = SpoilerGuide(
        logic,
        door_links=door_links, one_way_links=frozenset(), door_locks={},
        item_locations={(r_mm, 3): "Super"},
        item_spheres={(r_mm, 3): 9},
        objectives=("f_DefeatedKraid",), escape_rooms=(),
        refills={(ROOM_LANDING_SITE, SHIP_NODE_ID): "ship"},
    )
    world = BlindWorldGraph(logic)
    guide.seed_world(world)

    stats = ExecutionStats()
    stats.record_step(r_mm, 2, 3, success=True, energy_loss=130)
    world.execution_stats = stats
    guide.execution_stats = stats

    inv_199 = InventorySnapshot(
        items=frozenset({"Morph", "Bombs", "Super", "SpeedBooster", "Gravity", "ETank"}),
        energy=199, max_energy=199, missiles=10, max_missiles=10, supers=10, max_supers=10,
    )
    # At E=199 without Varia, 130 HP in + 130 HP back is unsafe even when falling back to _ignore_stats.
    assert guide.choose_next_goal(world, ROOM_LANDING_SITE, SHIP_NODE_ID, inv_199, require_safe_return=True) is None

    # Under Basic 4.0x heatFrames (Mickey Mouse n2->n3 290f + n3->n2 370f = 660 HP),
    # sufficient HP (E=799) OR Varia makes 0xB40A:n3 safe again!
    inv_799 = InventorySnapshot(
        items=inv_199.items, energy=799, max_energy=799, missiles=10, max_missiles=10, supers=10, max_supers=10,
    )
    p_799 = guide.choose_next_goal(world, ROOM_LANDING_SITE, SHIP_NODE_ID, inv_799, require_safe_return=True)
    assert p_799 is not None and p_799.target_room == r_mm and p_799.target_node == 3

    inv_varia = inv_199.with_item("Varia")
    p_varia = guide.choose_next_goal(world, ROOM_LANDING_SITE, SHIP_NODE_ID, inv_varia, require_safe_return=True)
    assert p_varia is not None and p_varia.target_room == r_mm and p_varia.target_node == 3


def test_entry_runway_tiles_unblocks_come_in_running_in_current_room(logic: RoomLogicIndex) -> None:
    """When Samus enters The Moat (0x95FF n1) via leaveWithRunway, entry_runway_tiles keeps n1->n3 reachable (#68)."""
    r_moat = 0x95FF  # The Moat: n1 Left Door -> n3 Item via Run Through Door (3.0 tiles)
    door_links = {
        (ROOM_LANDING_SITE, 4): (r_moat, 1),
        (r_moat, 1): (ROOM_LANDING_SITE, 4),
    }
    guide = SpoilerGuide(
        logic,
        door_links=door_links, one_way_links=frozenset(), door_locks={},
        item_locations={(r_moat, 3): "SpaceJump"},
        item_spheres={(r_moat, 3): 1},
        objectives=("f_DefeatedKraid",), escape_rooms=(),
        refills={(ROOM_LANDING_SITE, SHIP_NODE_ID): "ship"},
    )
    world = BlindWorldGraph(logic)
    guide.seed_world(world)

    inv0 = InventorySnapshot(items=frozenset(), energy=99, max_energy=99)
    # Without entry runway, 0x95FF n1->n3 is unreachable with 0 items.
    assert guide.choose_next_goal(world, r_moat, 1, inv0, entry_runway_tiles=0.0) is None
    # With entry_runway_tiles=4.0 carried from Landing Site n4, n1->n3 (SpaceJump) is cleanly planned!
    plan = guide.choose_next_goal(world, r_moat, 1, inv0, entry_runway_tiles=4.0)
    assert plan is not None
    assert plan.goal_kind == "item"
    assert plan.target_room == r_moat and plan.target_node == 3
    assert plan.steps[0].kind == "intra_item"


def test_heated_elevator_ride_without_varia_requires_extra_hp(logic: RoomLogicIndex) -> None:
    """Heated elevator rides (Main Hall 0xB236 n2->n4) without Varia must price elevator cutscene heat (#67)."""
    r_mh = 0xB236  # Main Hall (heated; n2 Right Door, n4 Elevator)
    r_dst = 0x9938  # Green Brinstar Elevator Room (n2 Elevator, n1 Door)
    r_goal = 0xA15B  # Wave Gate Energy Tank Room (n1 Door, n2 Item)
    door_links = {
        (ROOM_LANDING_SITE, 2): (r_mh, 2),
        (r_mh, 2): (ROOM_LANDING_SITE, 2),
        (r_mh, 4): (r_dst, 2),
        (r_dst, 2): (r_mh, 4),
        (r_dst, 1): (r_goal, 1),
        (r_goal, 1): (r_dst, 1),
    }
    guide = SpoilerGuide(
        logic,
        door_links=door_links, one_way_links=frozenset(), door_locks={},
        item_locations={(r_goal, 2): "Super"},
        item_spheres={(r_goal, 2): 3},
        objectives=("f_DefeatedKraid",), escape_rooms=(),
        refills={(ROOM_LANDING_SITE, SHIP_NODE_ID): "ship"},
    )
    world = BlindWorldGraph(logic)
    guide.seed_world(world)

    base_items = frozenset({"Morph", "SpaceJump", "Gravity"})
    # At E=104 or E=163 without Varia, Main Hall n2->n4 elevator kills Samus -> must NOT take n2->n4!
    for low_hp in (104, 163):
        inv_low = InventorySnapshot(items=base_items, energy=low_hp, max_energy=low_hp)
        assert guide.choose_next_goal(world, r_mh, 2, inv_low, require_safe_return=False) is None

    # With Varia (0 heat) OR sufficient HP (E=299 one-way / E=499 round-trip), Main Hall n2->n4 is allowed!
    inv_varia = InventorySnapshot(items=base_items | {"Varia"}, energy=104, max_energy=104)
    p_varia = guide.choose_next_goal(world, r_mh, 2, inv_varia, require_safe_return=True)
    assert p_varia is not None and p_varia.target_room == r_goal and p_varia.target_node == 2

    inv_high = InventorySnapshot(items=base_items, energy=799, max_energy=799)
    p_high = guide.choose_next_goal(world, r_mh, 2, inv_high, require_safe_return=True)
    assert p_high is not None and p_high.target_room == r_goal and p_high.target_node == 2


def test_toilet_bowl_bottom_entry_never_plans_turnback_cross_door(logic: RoomLogicIndex) -> None:
    """Entering Toilet Bowl (0xD408) at n2 cannot turn back down n2 (#72); falling from n1->n2 still works."""
    r_tb = 0xD408  # Toilet Bowl (n1 top, n2 bottom upward pipe current)
    r_top = 0x9879  # Flyway (connected to n1)
    r_bot = 0xA9E5  # Hi Jump Boots Room (connected to n2, has item n2)
    door_links = {
        (ROOM_LANDING_SITE, 2): (r_top, 1),
        (r_top, 1): (ROOM_LANDING_SITE, 2),
        (r_top, 2): (r_tb, 1),
        (r_tb, 1): (r_top, 2),
        (r_tb, 2): (r_bot, 1),
        (r_bot, 1): (r_tb, 2),
    }
    guide = SpoilerGuide(
        logic,
        door_links=door_links, one_way_links=frozenset(), door_locks={},
        item_locations={(r_bot, 2): "Super"},
        item_spheres={(r_bot, 2): 2},
        objectives=("f_DefeatedKraid",), escape_rooms=(),
        refills={(ROOM_LANDING_SITE, SHIP_NODE_ID): "ship"},
    )
    world = BlindWorldGraph(logic)
    guide.seed_world(world)
    inv = InventorySnapshot(items=frozenset({"Morph", "SpaceJump", "Gravity"}), energy=199, max_energy=199)

    # Entering Toilet Bowl from bottom n2 MUST ride up n2->n1 (never immediate cross_door n2!).
    p_bot = guide.choose_next_goal(world, r_tb, 2, inv, require_safe_return=True)
    assert p_bot is not None
    assert p_bot.steps[0].room_id == r_tb
    assert p_bot.steps[0].from_node == 2 and p_bot.steps[0].to_node == 1
    assert p_bot.steps[0].kind == "intra_door"

    # Entering Toilet Bowl from top n1 CAN still drop 1->2 and cross n2 into r_bot!
    p_top = guide.choose_next_goal(world, r_tb, 1, inv, require_safe_return=True)
    assert p_top is not None
    assert p_top.steps[0].room_id == r_tb and p_top.steps[0].from_node == 1 and p_top.steps[0].to_node == 2
    assert p_top.steps[1].room_id == r_tb and p_top.steps[1].from_node == 2 and p_top.steps[1].kind == "cross_door"


def test_reserve_energy_counts_against_low_energy_refill_abort(logic: RoomLogicIndex) -> None:
    """With E=39 + 100 Reserve (effective=139), SpoilerGuide must NOT panic-abort to Ship (#75)."""
    r_gbt = 0xAC83  # Green Bubbles Tunnel (heated; n2 door, n3 item)
    door_links = {
        (ROOM_LANDING_SITE, 2): (r_gbt, 2),
        (r_gbt, 2): (ROOM_LANDING_SITE, 2),
    }
    guide = SpoilerGuide(
        logic,
        door_links=door_links, one_way_links=frozenset(), door_locks={},
        item_locations={(r_gbt, 3): "Varia"},
        item_spheres={(r_gbt, 3): 4},
        objectives=("f_DefeatedKraid",), escape_rooms=(),
        refills={(ROOM_LANDING_SITE, SHIP_NODE_ID): "ship"},
    )
    world = BlindWorldGraph(logic)
    guide.seed_world(world)

    inv_res = InventorySnapshot(
        items=frozenset({"Morph", "SpaceJump", "PowerBomb", "ReserveTank"}),
        energy=39, max_energy=99, reserve_energy=300,
        power_bombs=4, max_power_bombs=5,
    )
    plan = guide.choose_next_goal(world, r_gbt, 2, inv_res, low_energy_threshold=40, require_safe_return=True)
    assert plan is not None
    assert plan.goal_kind == "item"
    assert plan.target_room == r_gbt and plan.target_node == 3


def test_maridia_tube_n4_to_n1_emits_break_tube_before_intra_door(logic: RoomLogicIndex) -> None:
    """Traversing intact Maridia Tube (0xCEFB) n4->n1 with PB must emit break_tube first (Seed 1 #80)."""
    r_tube = 0xCEFB
    r_dst = 0xA9E5  # Hi Jump Boots Room (n1 door, n2 item)
    door_links = {
        (ROOM_LANDING_SITE, 2): (r_tube, 4),
        (r_tube, 4): (ROOM_LANDING_SITE, 2),
        (ROOM_LANDING_SITE, 4): (r_tube, 3),
        (r_tube, 3): (ROOM_LANDING_SITE, 4),
        (r_tube, 1): (r_dst, 1),
        (r_dst, 1): (r_tube, 1),
    }
    guide = SpoilerGuide(
        logic,
        door_links=door_links, one_way_links=frozenset(), door_locks={},
        item_locations={(r_dst, 2): "Super"},
        item_spheres={(r_dst, 2): 7},
        objectives=("f_DefeatedKraid",), escape_rooms=(),
        refills={(ROOM_LANDING_SITE, SHIP_NODE_ID): "ship"},
    )
    world = BlindWorldGraph(logic)
    guide.seed_world(world)

    inv = InventorySnapshot(
        items=frozenset({"Morph", "Bombs", "PowerBomb", "SpaceJump", "Gravity"}),
        energy=499, max_energy=499, power_bombs=11, max_power_bombs=15,
    )
    plan = guide.choose_next_goal(world, r_tube, 4, inv, require_safe_return=True)
    assert plan is not None and plan.target_room == r_dst and plan.target_node == 2
    assert plan.steps[0].room_id == r_tube and plan.steps[0].kind == "break_tube"
    assert plan.steps[0].from_node == 4 and plan.steps[0].to_node == 5
    assert plan.steps[1].room_id == r_tube and plan.steps[1].kind == "intra_door"
    assert plan.steps[1].from_node == 5 and plan.steps[1].to_node == 1

    # Once f_MaridiaTubeBroken is set, n4->n1 goes directly via intra_door without break_tube.
    inv_broken = inv.with_flag("f_MaridiaTubeBroken")
    plan_b = guide.choose_next_goal(world, r_tube, 4, inv_broken, require_safe_return=True)
    assert plan_b is not None and plan_b.steps[0].kind == "intra_door"
    assert plan_b.steps[0].from_node == 4 and plan_b.steps[0].to_node == 1


def test_bombless_last_pb_farms_instead_of_trapping_in_big_pink_n12(logic: RoomLogicIndex) -> None:
    """Without Bombs at PB=1 in Big Pink n11, farm PBs and never trap inside n12 at PB=0 (#83)."""
    sp13 = Path("roms/maprando/seed_13/spoiler.json")
    if not sp13.is_file():
        pytest.skip("Local seed_13 spoiler.json not present")
    guide = SpoilerGuide.from_file(sp13, logic)
    world = BlindWorldGraph(logic)
    guide.seed_world(world)
    world.observe_item_collected(0x9D19, 10, "ETank")
    world.observe_item_collected(0x9D19, 11, "Spazer")

    inv = InventorySnapshot(
        items=frozenset({"SpaceJump", "Morph", "PowerBomb", "Wave", "ETank", "Varia", "ReserveTank", "Gravity", "Spazer"}),
        energy=296, max_energy=299, power_bombs=1, max_power_bombs=5,
    )
    # Safe-return planning must proactively farm PowerBombs FIRST (multi-step farm -> item or direct PB farm)!
    p_safe = guide.choose_next_goal(world, 0x9D19, 11, inv, require_safe_return=True)
    assert p_safe is not None and p_safe.can_return is True
    assert p_safe.steps[0].kind == "farm" and p_safe.steps[0].node_sub_type == "PowerBomb"

    # Even under require_safe_return=False, never walk into Big Pink n12 spending the last PB into a 0-exit trap!
    p_unsafe = guide.choose_next_goal(world, 0x9D19, 11, inv, require_safe_return=False)
    assert p_unsafe is None or not (
        p_unsafe.target_room == 0x9D19
        and p_unsafe.target_node == 12
        and p_unsafe.steps[0].kind != "farm"
    )


def test_maprando_unlocks_metroid_rooms_1_to_4(logic: RoomLogicIndex) -> None:
    """Map Rando removes vanilla killEnemies gray locks on Metroid Rooms 1-4 while honoring explicit door_locks."""
    inv = InventorySnapshot(
        items=frozenset({"Morph", "SpaceJump", "Gravity", "Varia", "Ice", "Charge"}),
        flags=frozenset({"f_TourianOpen"}),
        energy=499,
        max_energy=499,
    )
    assert 1 in logic.reachable_in_room(0xDAE1, 2, inv).reachable_nodes  # Metroid Room 1 Left
    assert 2 in logic.reachable_in_room(0xDB31, 1, inv).reachable_nodes  # Metroid Room 2 Bottom Right
    assert 2 in logic.reachable_in_room(0xDB7D, 1, inv).reachable_nodes  # Metroid Room 3 Right
    assert 2 in logic.reachable_in_room(0xDBCD, 1, inv).reachable_nodes  # Metroid Room 4 Bottom

    # Explicit Map Rando randomized colored lock still gates Metroid Room 3 Right when lacking Super.
    assert 2 not in logic.reachable_in_room(0xDB7D, 1, inv, door_locks={2: "green"}).reachable_nodes
    assert 2 in logic.reachable_in_room(
        0xDB7D, 1, inv.with_item("Super"), door_locks={2: "green"}
    ).reachable_nodes


def test_maridia_tube_top_entry_break_tube_post_flag_return_and_no_dup(logic: RoomLogicIndex) -> None:
    """Entering Maridia Tube from Top Door (n4->n5) validates returnability AFTER break_tube with 1 step (Seed 25)."""
    r_tube = 0xCEFB
    # One-way entry into Maridia Tube Top Door (n4); return back to Landing Site ONLY via n2 (unlocked by break_tube).
    door_links = {
        (ROOM_LANDING_SITE, 2): (r_tube, 4),
        (r_tube, 2): (ROOM_LANDING_SITE, 4),
    }
    guide = SpoilerGuide(
        logic,
        door_links=door_links,
        one_way_links=frozenset({(ROOM_LANDING_SITE, 2)}),
        door_locks={},
        item_locations={},
        item_spheres={},
        objectives=("f_DefeatedKraid",),
        escape_rooms=(),
        refills={(ROOM_LANDING_SITE, SHIP_NODE_ID): "ship"},
    )
    world = BlindWorldGraph(logic)
    guide.seed_world(world)

    inv = InventorySnapshot(
        items=frozenset({"Morph", "Bombs", "PowerBomb", "SpaceJump", "Gravity"}),
        flags=frozenset({"f_TourianOpen"}),
        energy=499,
        max_energy=499,
        power_bombs=10,
        max_power_bombs=10,
    )
    plan = guide.choose_next_goal(world, ROOM_LANDING_SITE, SHIP_NODE_ID, inv, require_safe_return=True)
    assert plan is not None
    assert plan.goal_kind == "event"
    assert plan.target_room == r_tube and plan.target_node == 5
    assert plan.can_return is True
    break_steps = [st for st in plan.steps if st.kind == "break_tube"]
    assert len(break_steps) == 1, plan.steps


def test_return_leg_farm_replenishment_unblocks_seed21_botwoon_etank(logic: RoomLogicIndex) -> None:
    """Botwoon ETank (0xD7E4:n5) spending 3/5 PBs returns safely via adjacent Kraid Eye Door Zeb Farm (Seed 21)."""
    sp21 = Path("roms/maprando/seed_21/spoiler.json")
    if not sp21.is_file():
        pytest.skip("Local seed_21 spoiler.json not present")
    guide = SpoilerGuide.from_file(sp21, logic)
    world = BlindWorldGraph(logic)
    guide.seed_world(world)
    world.observe_item_collected(0x9C07, 2, "Morph")
    world.observe_item_collected(0x9C07, 3, "PowerBomb")
    world.observe_item_collected(0x9C07, 4, "Gravity")
    world.opened_doors.add((0x91F8, 4))
    world.opened_doors.add((0x9C07, 1))

    inv = InventorySnapshot(
        items=frozenset({"Morph", "PowerBomb", "Gravity"}),
        flags=frozenset({"f_TourianOpen"}),
        energy=99,
        max_energy=99,
        power_bombs=5,
        max_power_bombs=5,
    )
    plan = guide.choose_next_goal(world, 0x9C07, 4, inv, require_safe_return=True)
    assert plan is not None
    assert plan.goal_kind == "item"
    assert (plan.target_room, plan.target_node) == (0xD7E4, 5)
    assert plan.can_return is True


def test_bombless_last_pb_blocks_one_way_toilet_bowl_softlock_even_unsafe(logic: RoomLogicIndex) -> None:
    """Without Bombs at PB=1, never spend the last PB into a one-way pocket with no 0-PB escape (Seed 21)."""
    r_ws = 0xCAF6
    r_tb = ROOM_TOILET_BOWL
    r_esp = 0xD51E  # East Sand Pit
    # WS Main Shaft n4 -> n7 costs 1 PB (yellow lock, leaving PB=0) -> one-way Toilet Bowl n1->n2 -> East Sand Pit n1->n3 (trapped).
    door_links = {
        (r_ws, 7): (r_tb, 1),
        (r_tb, 2): (r_esp, 1),
        (r_esp, 1): (r_tb, 2),
    }
    guide = SpoilerGuide(
        logic,
        door_links=door_links,
        one_way_links=frozenset({(r_ws, 7)}),
        door_locks={(r_ws, 7): "yellow"},
        item_locations={(r_esp, 3): "Super"},
        item_spheres={(r_esp, 3): 4},
        objectives=("f_DefeatedKraid",),
        escape_rooms=(),
        refills={(ROOM_LANDING_SITE, SHIP_NODE_ID): "ship"},
    )
    world = BlindWorldGraph(logic)
    guide.seed_world(world)

    inv = InventorySnapshot(
        items=frozenset({"Morph", "PowerBomb", "Gravity", "SpaceJump"}),
        flags=frozenset({"f_TourianOpen"}),
        energy=99,
        max_energy=99,
        power_bombs=1,
        max_power_bombs=5,
    )
    p_unsafe = guide.choose_next_goal(world, r_ws, 4, inv, require_safe_return=False)
    assert p_unsafe is None or (p_unsafe.target_room, p_unsafe.target_node) != (r_esp, 3)


def test_critical_energy_prefers_nearby_safe_ship_over_enemy_farm(logic: RoomLogicIndex) -> None:
    """At critical HP 1 door from Landing Site Ship, prefer Ship refill over risky enemy Energy farming."""
    r_es = 0x9BC8  # Early Supers Room (has Zeb Farm at n1)
    door_links = {
        (ROOM_LANDING_SITE, 2): (r_es, 1),
        (r_es, 1): (ROOM_LANDING_SITE, 2),
    }
    guide = SpoilerGuide(
        logic,
        door_links=door_links,
        one_way_links=frozenset(),
        door_locks={},
        item_locations={},
        item_spheres={},
        objectives=("f_DefeatedKraid",),
        escape_rooms=(),
        refills={(ROOM_LANDING_SITE, SHIP_NODE_ID): "ship"},
    )
    world = BlindWorldGraph(logic)
    guide.seed_world(world)

    inv = InventorySnapshot(
        items=frozenset({"SpeedBooster"}),
        flags=frozenset({"f_TourianOpen"}),
        energy=25,
        max_energy=99,
    )
    plan = guide.choose_next_goal(world, r_es, 1, inv, require_safe_return=True)
    assert plan is not None
    assert plan.goal_kind == "utility"
    assert (plan.target_room, plan.target_node) == (ROOM_LANDING_SITE, SHIP_NODE_ID)
    assert plan.steps[-1].kind == "intra_refill"


def test_golden_torizo_n1_drop_checks_n2_return_safety_without_blocking_n3(logic: RoomLogicIndex) -> None:
    """Golden Torizo from top-left n1 must verify post-GT return from n2 while still allowing n3 pickup (#153)."""
    r_gt = 0xB283
    r_rt = 0xA253  # Red Tower n2 is PB-block walled without Power Bombs (Seed 28 trap!)
    door_links = {
        (ROOM_LANDING_SITE, 2): (r_gt, 1),
        (r_gt, 1): (ROOM_LANDING_SITE, 2),
        (r_gt, 2): (r_rt, 2),
        (r_rt, 2): (r_gt, 2),
        (r_rt, 1): (ROOM_LANDING_SITE, 4),
        (ROOM_LANDING_SITE, 4): (r_rt, 1),
    }
    guide = SpoilerGuide(
        logic,
        door_links=door_links,
        one_way_links=frozenset(),
        door_locks={},
        item_locations={(r_gt, 3): "Morph", (r_gt, 4): "Super"},
        item_spheres={(r_gt, 3): 1, (r_gt, 4): 5},
        objectives=("f_DefeatedKraid",),
        escape_rooms=(),
        refills={(ROOM_LANDING_SITE, SHIP_NODE_ID): "ship"},
    )
    world = BlindWorldGraph(logic)
    guide.seed_world(world)

    inv_no_pb = InventorySnapshot(
        items=frozenset({"SpaceJump", "Charge", "Plasma", "Varia", "Ice", "Bombs", "Morph"}),
        flags=frozenset({"f_TourianOpen"}),
        energy=499,
        max_energy=499,
        supers=25,
        max_supers=25,
    )
    # 1. Top-left item n3 is still safe to collect (exits back out n1 without dropping).
    world.observe_item_collected(r_gt, 3, "Morph")
    # 2. Without Power Bombs, n2 -> Red Tower n2 cannot return to Ship -> NEVER drop to fight GT!
    p_no_pb = guide.choose_next_goal(
        world, r_gt, 1, inv_no_pb, boss_ready_rooms={r_gt}, require_safe_return=True
    )
    assert p_no_pb is None or p_no_pb.goal_kind != "boss", p_no_pb

    # 3. With Power Bombs, n2 -> Red Tower n2 -> n1 -> Ship IS safe -> GT boss is allowed!
    inv_pb = inv_no_pb.with_item("PowerBomb")
    p_pb = guide.choose_next_goal(
        world, r_gt, 1, inv_pb, boss_ready_rooms={r_gt}, require_safe_return=True
    )
    assert p_pb is not None and p_pb.goal_kind == "boss" and p_pb.target_room == r_gt and p_pb.can_return is True


def test_spore_spawn_sealed_top_door_excluded_while_alive() -> None:
    """Spore Spawn (0x9DC7) top door n1 sits above solid ceiling y=480..511 while alive;
    both SpoilerGuide and BlindWorldGraph must only target bottom arena door n2 for boss."""
    logic = RoomLogicIndex.load_default()
    r_ss = 0x9DC7
    door_links = {
        (ROOM_LANDING_SITE, 1): (r_ss, 1),
        (r_ss, 1): (ROOM_LANDING_SITE, 1),
        (ROOM_LANDING_SITE, 2): (r_ss, 2),
        (r_ss, 2): (ROOM_LANDING_SITE, 2),
    }
    guide = SpoilerGuide(
        logic,
        door_links=door_links,
        one_way_links=frozenset(),
        door_locks={},
        item_locations={},
        item_spheres={},
        objectives=("f_DefeatedKraid",),
        escape_rooms=(),
        refills={(ROOM_LANDING_SITE, SHIP_NODE_ID): "ship"},
    )
    world = BlindWorldGraph(logic)
    guide.seed_world(world)
    inv = InventorySnapshot(
        items=frozenset({"SpaceJump", "Charge", "Varia", "Morph", "Bombs"}),
        flags=frozenset(),
        energy=499,
        max_energy=499,
        missiles=50,
        max_missiles=50,
        supers=10,
        max_supers=10,
    )
    # 1. With both n1 and n2 reachable, SpoilerGuide must route to n2 (not sealed top n1).
    plan_ok = guide.choose_next_goal(
        world, ROOM_LANDING_SITE, SHIP_NODE_ID, inv, boss_ready_rooms={r_ss}
    )
    assert plan_ok is not None and plan_ok.goal_kind == "boss"
    assert plan_ok.target_room == r_ss and plan_ok.target_node == 2

    # 2. If n2 is banned, neither SpoilerGuide nor BlindWorldGraph may dispatch boss at n1!
    world.ban_edge(ROOM_LANDING_SITE, SHIP_NODE_ID, 2, max_retries=99)
    world.ban_edge(r_ss, 2, 2, max_retries=99)
    plan_guided = guide.choose_next_goal(
        world, ROOM_LANDING_SITE, SHIP_NODE_ID, inv, boss_ready_rooms={r_ss}
    )
    assert plan_guided is None or not (
        plan_guided.goal_kind == "boss" and plan_guided.target_room == r_ss and plan_guided.target_node == 1
    ), plan_guided
    plan_blind = world.choose_next_goal(
        ROOM_LANDING_SITE, SHIP_NODE_ID, inv, boss_ready_rooms={r_ss}
    )
    assert plan_blind is None or not (
        plan_blind.goal_kind == "boss" and plan_blind.target_room == r_ss and plan_blind.target_node == 1
    ), plan_blind


def test_spoiler_guide_auto_detects_hard_preset_from_dict() -> None:
    basic_logic = RoomLogicIndex.load_preset("Basic")
    hard_payload = {
        "escape": {"difficulty_multiplier": 1.6},
        "objectives": ["Kraid", "Phantoon", "Draygon", "Ridley"],
        "game_data": {"rooms": [], "nodes": [], "vertices": [], "links": []},
        "summary": [],
        "details": [],
    }
    guide = SpoilerGuide.from_dict(hard_payload, basic_logic)
    assert guide.preset == "Hard"
    assert guide.logic.preset == "Hard"
    assert guide._resource_multiplier == pytest.approx(1.75)

