"""Tests for the sm-json-data Basic Map Rando logic engine & room-node reachability."""

from __future__ import annotations

import json
from types import SimpleNamespace

import numpy as np
import pytest

from super_metroid.maprando import (
    InventorySnapshot,
    NodeModel,
    NodeReach,
    RoomLogicIndex,
    RoomLogicModel,
    RoomReachability,
    StratModel,
)
from super_metroid.paths import REPO_DIR


@pytest.fixture(scope="module")
def logic_index() -> RoomLogicIndex:
    return RoomLogicIndex.load_default()


# ---------------------------------------------------------------------------
# InventorySnapshot tests
# ---------------------------------------------------------------------------


def test_inventory_snapshot_from_state_bitmasks_and_capabilities() -> None:
    fake_state = SimpleNamespace(
        collected_items=0x0001 | 0x0004 | 0x0200 | 0x1000 | 0x2000 | 0x8000,
        collected_beams=0x0001 | 0x0002 | 0x1000,
        health=150,
        max_health=199,
        reserve_health=100,
        max_reserve_health=100,
        missiles=10,
        max_missiles=15,
        super_missiles=5,
        max_super_missiles=5,
        power_bombs=0,
        max_power_bombs=5,
    )
    inv = InventorySnapshot.from_state(
        fake_state, flags=("f_DefeatedKraid", "f_ZebesAwake")
    )
    assert inv.items == frozenset(
        {
            "Varia",
            "Morph",
            "SpaceJump",
            "Bombs",
            "SpeedBooster",
            "XRayScope",
            "Wave",
            "Ice",
            "Charge",
            "Missile",
            "Super",
            "PowerBomb",
            "ETank",
            "ReserveTank",
        }
    )
    assert inv.flags == frozenset({"f_DefeatedKraid", "f_ZebesAwake"})
    assert inv.effective_energy == 250
    assert inv.missiles == 10 and inv.max_missiles == 15
    assert inv.power_bombs == 0 and inv.max_power_bombs == 5

    caps = inv.to_capabilities()
    assert {
        "sm:varia",
        "sm:morph",
        "sm:space_jump",
        "sm:bombs",
        "sm:speed_booster",
        "sm:xray",
        "sm:wave",
        "sm:ice",
        "sm:charge",
        "sm:missiles",
        "sm:super_missiles",
        "sm:power_bombs",
        "sm:etank",
        "sm:reserve_tank",
        "sm:flag_defeated_kraid",
        "sm:flag_zebes_awake",
    }.issubset(caps)


def test_inventory_snapshot_with_item_and_flag() -> None:
    inv = InventorySnapshot()
    assert inv.effective_energy == 99

    inv = (
        inv.with_item("Missile")
        .with_item("Super")
        .with_item("PowerBomb")
        .with_item("ETank")
        .with_item("ReserveTank")
        .with_item("Morph")
        .with_flag("f_DefeatedBombTorizo")
    )
    assert inv.missiles == 5 and inv.max_missiles == 5
    assert inv.supers == 5 and inv.max_supers == 5
    assert inv.power_bombs == 5 and inv.max_power_bombs == 5
    assert inv.max_energy == 199 and inv.energy == 199
    assert inv.reserve_energy == 100
    assert inv.effective_energy == 299
    assert "Morph" in inv.items
    assert "f_DefeatedBombTorizo" in inv.flags


# ---------------------------------------------------------------------------
# Catalog & room loading tests
# ---------------------------------------------------------------------------


def test_loads_all_261_rooms_and_14_basic_techs(logic_index: RoomLogicIndex) -> None:
    assert RoomLogicIndex.load_default() is logic_index
    assert len(logic_index.rooms) == 261
    assert len(logic_index.basic_techs) == 14
    assert {
        "canHeatRun",
        "canWallJump",
        "canMidAirMorph",
        "canUseFrozenEnemies",
        "canShinespark",
        "canDash",
        "canUseGrapple",
    }.issubset(logic_index.basic_techs)

    expected_rooms = {
        0x91F8: "Landing Site",
        0x95FF: "The Moat",
        0xA447: "Spazer Room",
        0x9E11: "Mission Impossible Room",
        0xA15B: "Wave Gate Energy Tank Room",
        0xACB3: "Bubble Mountain",
        0xB3A5: "Fast Pillars Setup Room",
        0x9804: "Bomb Torizo Room",
        0xA9E5: "Hi Jump Boots Room",
        0xA5ED: "Statues Hallway",
    }
    for snes_id, expected_name in expected_rooms.items():
        room = logic_index.by_snes_room_id(snes_id)
        assert isinstance(room, RoomLogicModel)
        assert room.name == expected_name
        assert logic_index.by_maprando_id(room.maprando_id) is room
        assert len(room.nodes) >= 2
        assert len(room.basic_strats) >= 2
        for node in room.nodes.values():
            assert isinstance(node, NodeModel)
        for strat in room.basic_strats:
            assert isinstance(strat, StratModel)
            assert strat.is_basic is True


# ---------------------------------------------------------------------------
# Mission Impossible (0x9E11) softlock / Morph+Bombs guard tests
# ---------------------------------------------------------------------------


def test_mission_impossible_blocks_item_without_morph_bombs(
    logic_index: RoomLogicIndex,
) -> None:
    # Empty starting inventory: item node 3 must be blocked citing Morph & Bombs.
    reach_empty = logic_index.reachable_in_room(0x9E11, 1, InventorySnapshot())
    assert isinstance(reach_empty, RoomReachability)
    assert 3 not in reach_empty.reachable_nodes
    assert 3 in reach_empty.blocked_nodes
    assert "Morph" in reach_empty.blocked_nodes[3]
    assert "Bombs" in reach_empty.blocked_nodes[3]

    # Super only (can physically reach node 3 via 1->4->3, but CANNOT escape 3->2!):
    # Softlock protection MUST keep item node 3 out of reachable_nodes and in blocked_nodes!
    inv_super_only = InventorySnapshot().with_item("Super")
    reach_super = logic_index.reachable_in_room(0x9E11, 1, inv_super_only)
    assert 3 not in reach_super.reachable_nodes
    assert 3 in reach_super.blocked_nodes
    assert "Morph" in reach_super.blocked_nodes[3]
    assert "Bombs" in reach_super.blocked_nodes[3]

    # With Super + Morph + Bombs: item node 3 IS reachable AND safe (escapes via blue door 2).
    inv_ready = (
        InventorySnapshot()
        .with_item("Super")
        .with_item("Morph")
        .with_item("Bombs")
    )
    reach_ready = logic_index.reachable_in_room(0x9E11, 1, inv_ready)
    assert 3 in reach_ready.reachable_nodes
    assert isinstance(reach_ready.reachable_nodes[3], NodeReach)
    assert reach_ready.reachable_nodes[3].can_return is True
    assert 3 not in reach_ready.blocked_nodes
    # Bottom Right Door (2) is a one-way exit from Top Right Door (1).
    assert 2 in reach_ready.reachable_nodes
    assert reach_ready.reachable_nodes[2].can_return is False


# ---------------------------------------------------------------------------
# Landing Site (0x91F8) door locks & one-way tests
# ---------------------------------------------------------------------------


def test_landing_site_seed3_yellow_door_lock(logic_index: RoomLogicIndex) -> None:
    inv = InventorySnapshot()
    reach = logic_index.reachable_in_room(
        0x91F8, 5, inv, door_locks={4: "yellow"}
    )
    # Bottom-Right door (4) is blocked citing PowerBomb.
    assert 4 not in reach.reachable_nodes
    assert 4 in reach.blocked_nodes
    assert "PowerBomb" in reach.blocked_nodes[4]

    # Bottom-Left door (2) is reachable and returnable.
    assert 2 in reach.reachable_nodes
    assert reach.reachable_nodes[2].can_return is True

    # With Morph + PowerBomb, Bottom-Right door (4) becomes reachable.
    inv_pb = inv.with_item("Morph").with_item("PowerBomb")
    reach_pb = logic_index.reachable_in_room(
        0x91F8, 5, inv_pb, door_locks={4: "yellow"}
    )
    assert 4 in reach_pb.reachable_nodes
    assert reach_pb.reachable_nodes[4].min_ammo.get("PowerBomb", 0) >= 1

    # One-way drop from Top-Right Door (3) to Bottom-Right Door (4) without SpaceJump.
    reach_drop = logic_index.reachable_in_room(0x91F8, 3, inv)
    assert 4 in reach_drop.reachable_nodes
    assert reach_drop.reachable_nodes[4].can_return is False


# ---------------------------------------------------------------------------
# Logic Step 1 rooms: Spazer, Wave Gate E-Tank, Bomb Torizo, Hi Jump, Moat
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("room_id", "entry_node", "item_node"),
    [
        (0xA447, 1, 2),  # Spazer Room
        (0xA15B, 1, 2),  # Wave Gate Energy Tank Room
        (0x9804, 1, 2),  # Bomb Torizo Room (no Bombs => door stays open)
        (0xA9E5, 1, 2),  # Hi Jump Boots Room
    ],
)
def test_step1_single_room_items_reachable_and_returnable(
    logic_index: RoomLogicIndex,
    room_id: int,
    entry_node: int,
    item_node: int,
) -> None:
    reach = logic_index.reachable_in_room(room_id, entry_node, InventorySnapshot())
    assert item_node in reach.reachable_nodes
    assert reach.reachable_nodes[item_node].can_return is True


def test_moat_bubble_mountain_and_statues_hallway(
    logic_index: RoomLogicIndex,
) -> None:
    inv_start = InventorySnapshot()
    inv_sj = inv_start.with_item("SpaceJump")

    # The Moat (0x95FF): from Right Door (2) with SpaceJump, item (3) & Left Door (1) reachable.
    moat_empty = logic_index.reachable_in_room(0x95FF, 2, inv_start)
    assert 3 not in moat_empty.reachable_nodes
    moat_sj = logic_index.reachable_in_room(0x95FF, 2, inv_sj)
    assert 3 in moat_sj.reachable_nodes
    assert moat_sj.reachable_nodes[3].can_return is True
    assert 1 in moat_sj.reachable_nodes
    assert moat_sj.reachable_nodes[1].can_return is True

    # Bubble Mountain (0xACB3): Seed 3 Step 1 goes Middle Right (6) -> Top Right (7)
    bm_start = logic_index.reachable_in_room(0xACB3, 6, inv_start)
    assert 7 in bm_start.reachable_nodes
    assert bm_start.reachable_nodes[7].can_return is True

    # Seed 3 Step 2: with SpaceJump, Bottom Right Item (8) is reachable & returnable.
    bm_sj = logic_index.reachable_in_room(0xACB3, 6, inv_sj)
    assert 8 in bm_sj.reachable_nodes
    assert bm_sj.reachable_nodes[8].can_return is True

    # Statues Hallway (0xA5ED): Left Door (1) -> Right Door (2)
    sh = logic_index.reachable_in_room(0xA5ED, 1, inv_start)
    assert 2 in sh.reachable_nodes
    assert sh.reachable_nodes[2].can_return is True


# ---------------------------------------------------------------------------
# Heated Norfair room tests (Cathedral 0xA788 & Fast Pillars Setup 0xB3A5)
# ---------------------------------------------------------------------------


def test_heated_norfair_cathedral_varia_and_heat_run(
    logic_index: RoomLogicIndex,
) -> None:
    # 99 HP, no Varia: cannot survive 300+ heat frames in Cathedral (0xA788)
    inv_99 = InventorySnapshot()
    r_99 = logic_index.reachable_in_room(0xA788, 1, inv_99)
    assert 2 not in r_99.reachable_nodes
    assert 2 in r_99.blocked_nodes
    assert "Varia" in r_99.blocked_nodes[2]

    # Gravity Suit alone does NOT prevent heat damage in Map Rando!
    r_grav = logic_index.reachable_in_room(0xA788, 1, inv_99.with_item("Gravity"))
    assert 2 not in r_grav.reachable_nodes
    assert "Varia" in r_grav.blocked_nodes[2]

    # Varia Suit: 0 heat frames, right door (2) reachable & returnable.
    r_varia = logic_index.reachable_in_room(0xA788, 1, inv_99.with_item("Varia"))
    assert 2 in r_varia.reachable_nodes
    assert r_varia.reachable_nodes[2].min_heat_frames == 0
    assert r_varia.reachable_nodes[2].can_return is True

    # High HP heat run under Basic 4.0x heatFrames (itemless Cathedral n1->n2 550f + n2->n1 690f + 60 Geruta dmg = 1300 HP):
    # 599 HP can reach n2 one-way but cannot return; 1399 HP is reachable & returnable with heat cost!
    inv_oneway = InventorySnapshot(energy=599, max_energy=599)
    r_oneway = logic_index.reachable_in_room(0xA788, 1, inv_oneway)
    assert 2 in r_oneway.reachable_nodes
    assert r_oneway.reachable_nodes[2].can_return is False

    inv_high_hp = InventorySnapshot(energy=1399, max_energy=1399)
    r_hp = logic_index.reachable_in_room(0xA788, 1, inv_high_hp)
    assert 2 in r_hp.reachable_nodes
    assert r_hp.reachable_nodes[2].min_heat_frames > 0
    assert r_hp.reachable_nodes[2].can_return is True

    # Fast Pillars Setup (0xB3A5) is marked heated
    fp = logic_index.by_snes_room_id(0xB3A5)
    assert fp is not None and fp.heated is True


# ---------------------------------------------------------------------------
# Live room coordinate matching (door_targets_from_clip, match_door/item_node)
# ---------------------------------------------------------------------------


def test_door_targets_from_clip_and_node_matching(
    logic_index: RoomLogicIndex,
) -> None:
    # Synthetic clip grid for Landing Site (9x5 screens = 144x80 blocks)
    clip = np.zeros((80, 144), dtype=np.uint16)
    bts = np.zeros((80, 144), dtype=np.uint8)
    # Top Left Door (N1): screen (0, 2), left edge (bx=0, by=38..41)
    clip[38:42, 0] = 0x9000
    bts[38:42, 0] = 0
    # Bottom Left Door (N2): screen (0, 4), left edge (bx=0, by=70..73)
    clip[70:74, 0] = 0x9000
    bts[70:74, 0] = 1
    # Top Right Door (N3): screen (8, 1), right edge (bx=143, by=22..25)
    clip[22:26, 143] = 0x9000
    bts[22:26, 143] = 2
    # Bottom Right Door (N4): screen (8, 4), right edge (bx=143, by=70..73)
    clip[70:74, 143] = 0x9000
    bts[70:74, 143] = 3

    targets = logic_index.door_targets_from_clip(0x91F8, clip, bts)
    assert set(targets.keys()) == {1, 2, 3, 4}
    assert targets[1][0] == 0 and 38 <= targets[1][1] <= 41
    assert targets[2][0] == 0 and 70 <= targets[2][1] <= 73
    assert targets[3][0] == 143 and 22 <= targets[3][1] <= 25
    assert targets[4][0] == 143 and 70 <= targets[4][1] <= 73

    # Also test 4-bit nibble clip grid on Bubble Mountain (2x4 screens = 32x64 blocks)
    # where N4 (left) and N5 (down) share screen (0, 3)!
    bm_clip = np.zeros((64, 32), dtype=np.uint8)
    bm_bts = np.zeros((64, 32), dtype=np.uint8)
    bm_clip[54:58, 0] = 0x9  # N4: Left Side - Bottom Door (left edge of screen 0,3)
    bm_bts[54:58, 0] = 1
    bm_clip[63, 6:10] = 0x9  # N5: Bottom Door (bottom edge of screen 0,3)
    bm_bts[63, 6:10] = 2
    bm_clip[22:26, 31] = 0x9  # N6: Middle Right Door (right edge of screen 1,1)
    bm_bts[22:26, 31] = 3

    bm_targets = logic_index.door_targets_from_clip(0xACB3, bm_clip, bm_bts)
    assert bm_targets[4][0] == 0
    assert bm_targets[5][1] == 63
    assert bm_targets[6][0] == 31

    # match_door_node by door_ptr (both 16-bit SNES ptr and PC address) and by coords
    assert logic_index.match_door_node(0x9E11, bx=31, by=8, width=32, height=32, door_ptr=0x8E62) == 1
    assert logic_index.match_door_node(0x9E11, bx=31, by=24, width=32, height=32, door_ptr=0x0018E6E) == 2
    assert logic_index.match_door_node(0x9E11, bx=31, by=24, width=32, height=32) == 2

    # match_item_node on multi-item room (Brinstar Reserve Tank Room 0x9C07)
    assert logic_index.match_item_node(0x9C07, bx=11, by=7, width=32, height=16) == 2
    assert logic_index.match_item_node(0x9C07, bx=25, by=7, width=32, height=16) == 3
    assert logic_index.match_item_node(0x9C07, bx=30, by=7, width=32, height=16) == 4


# ---------------------------------------------------------------------------
# Bonus cross-check against all 5 Map Rando seed spoilers (Logic Step 1)
# ---------------------------------------------------------------------------


def test_cross_check_all_5_seeds_logic_step_1(logic_index: RoomLogicIndex) -> None:
    seed1_spoiler = REPO_DIR / "roms" / "maprando" / "seed_1" / "spoiler.json"
    if not seed1_spoiler.is_file():
        pytest.skip("roms/maprando/seed_1/spoiler.json not present")

    checked_segments = 0
    for seed_num in range(1, 6):
        spoiler_path = (
            REPO_DIR / "roms" / "maprando" / f"seed_{seed_num}" / "spoiler.json"
        )
        if not spoiler_path.is_file():
            continue
        spoiler = json.loads(spoiler_path.read_text(encoding="utf-8"))
        step1 = spoiler["details"][0]
        st = step1["start_state"]
        inv = InventorySnapshot(
            items=frozenset(st["items"]),
            flags=frozenset(st["flags"]),
            energy=st["max_energy"],
            max_energy=st["max_energy"],
            reserve_energy=st["max_reserves"],
            missiles=st["max_missiles"],
            max_missiles=st["max_missiles"],
            supers=st["max_supers"],
            max_supers=st["max_supers"],
            power_bombs=st["max_power_bombs"],
            max_power_bombs=st["max_power_bombs"],
        )
        for item_entry in step1["items"]:
            by_room: dict[int, list[tuple[int, int]]] = {}
            for hop in item_entry["obtain_route"]:
                if hop.get("strat_id") is None:
                    continue
                by_room.setdefault(int(hop["room_id"]), []).append(
                    (int(hop["from_node_id"]), int(hop["to_node_id"]))
                )
            for mr_id, edges in by_room.items():
                entry_n = edges[0][0]
                target_n = edges[-1][1]
                reach = logic_index.reachable_in_room(mr_id, entry_n, inv)
                assert target_n in reach.reachable_nodes, (
                    f"seed_{seed_num} room {mr_id} ({entry_n}->{target_n}) blocked: "
                    f"{reach.blocked_nodes.get(target_n)}"
                )
                assert reach.reachable_nodes[target_n].can_return is True
                checked_segments += 1

    assert checked_segments >= 10


# ---------------------------------------------------------------------------
# Safe-return tracking: return_to_entry, return_exit_nodes, min_energy_damage
# ---------------------------------------------------------------------------


def test_node_reach_return_to_entry_exits_and_energy_damage(
    logic_index: RoomLogicIndex,
) -> None:
    inv0 = InventorySnapshot()

    # Seed 3 Bubble Mountain (0xACB3) from Middle Right Door (n6) without Space Jump:
    # - n7 (Top Right Door) can return directly to n6.
    # - n8 (Bottom Right Item) CANNOT return to n6, only reaches alternate exit n3 (and n2 if blue).
    bm_no_sj = logic_index.reachable_in_room(
        0xACB3, 6, inv0, door_locks={1: "yellow", 2: "red"}
    )
    assert bm_no_sj.reachable_nodes[7].return_to_entry is True
    assert 6 in bm_no_sj.reachable_nodes[7].return_exit_nodes
    assert bm_no_sj.reachable_nodes[7].can_return is True

    assert bm_no_sj.reachable_nodes[8].return_to_entry is False
    assert bm_no_sj.reachable_nodes[8].return_exit_nodes == (3,)
    assert bm_no_sj.reachable_nodes[8].can_return is True

    assert bm_no_sj.reachable_nodes[9].return_to_entry is False
    assert bm_no_sj.reachable_nodes[9].return_exit_nodes == (3,)

    # With Space Jump, n8 CAN return specifically to entry n6.
    bm_sj = logic_index.reachable_in_room(
        0xACB3, 6, inv0.with_item("SpaceJump"), door_locks={1: "yellow", 2: "red"}
    )
    assert bm_sj.reachable_nodes[8].return_to_entry is True
    assert 6 in bm_sj.reachable_nodes[8].return_exit_nodes

    # Non-door entry (item n8): return_to_entry accurately checks reaching n8 itself.
    bm_from_item = logic_index.reachable_in_room(
        0xACB3, 8, inv0, door_locks={1: "yellow", 2: "red"}
    )
    assert bm_from_item.reachable_nodes[3].return_to_entry is True
    assert bm_from_item.reachable_nodes[9].return_to_entry is True
    assert bm_from_item.reachable_nodes[8].return_to_entry is True

    # Mission Impossible (0x9E11): item n3 escapes via blue door n2 only (cannot return to n1).
    inv_mi = inv0.with_item("Super").with_item("Morph").with_item("Bombs")
    mi = logic_index.reachable_in_room(0x9E11, 1, inv_mi)
    assert mi.reachable_nodes[3].return_to_entry is False
    assert mi.reachable_nodes[3].return_exit_nodes == (2,)
    assert mi.reachable_nodes[3].can_return is True
    assert mi.reachable_nodes[2].return_to_entry is False
    assert mi.reachable_nodes[2].can_return is False

    # Direct energy damage is carried on NodeReach (Gauntlet Entrance 0x92B3 n1 -> n2).
    inv_tank = InventorySnapshot(
        items=frozenset({"Varia", "Morph", "Bombs", "SpaceJump"}),
        energy=499,
        max_energy=499,
    )
    gauntlet = logic_index.reachable_in_room(0x92B3, 1, inv_tank)
    assert 2 in gauntlet.reachable_nodes
    assert gauntlet.reachable_nodes[2].min_energy_damage > 0
