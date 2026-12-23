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





