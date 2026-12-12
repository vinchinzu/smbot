"""Contracts for the PRKD profile and the legacy splice replay."""

from __future__ import annotations

import json

import pytest

from super_metroid.paths import FULL_ROOM_GRAPH_PATH, GAME_DIR
from super_metroid.routes.leg_plan import LegPlan
from super_metroid.splice.assemble import _row_crossing_matches
from super_metroid.splice.route_policy import load_policy


def test_prkd_has_its_own_ordered_room_legs_and_pinned_opening() -> None:
    policy = load_policy("prkd_v5")
    assert policy.route_variant == "prkd"
    assert load_policy("v11_mainline").leg_plan is None
    plan = policy.leg_plan
    assert plan is not None
    last_frame = plan.prefix_end_frames[-1]
    with pytest.raises(ValueError, match="pinned prefix"):
        plan.project("another tape", last_frame)

    rows = plan.project(plan.source_sha256, last_frame)["rows"]
    boot, *legs = rows
    assert boot["row"] == 0 and boot["to_room"] == legs[0]["room"]
    assert len(legs) == 202
    assert sum(row["frames"] for row in rows) == last_frame
    assert all(row["row"] == row["leg_index"] + 1 for row in legs)
    assert legs[-1]["goal_phase"] == "ending_or_credits"

    graph = json.loads(FULL_ROOM_GRAPH_PATH.read_text())
    doors = {
        (edge["connectionId"], edge["source"]["roomIdHex"], edge["target"]["roomIdHex"])
        for edge in graph["edges"]
    }
    for row in legs[:-1]:
        assert row["edge_ids"]
        assert all((cid, row["room"], row["to_room"]) in doors for cid in row["edge_ids"])

    for rule in policy.active_rules():
        row = rows[rule.start_row]
        assert row["frames"] == 0
        assert rule.start_row == rule.end_row
        assert (rule.from_room, rule.to_room) == (row["room"], row["to_room"])

    assert rows[80]["loadout_on_exit"]["max_energy"] == 199
    assert rows[81]["loadout_on_exit"]["max_energy"] == 199
    assert rows[82]["loadout_on_exit"]["max_energy"] == 299
    assert rows[82]["loadout_on_exit"]["max_missiles"] == 20
    assert rows[86]["loadout_on_exit"]["beams_mask"] == "0x1006"
    assert rows[90]["loadout_on_exit"] == rows[91]["loadout_on_entry"]
    assert rows[103]["loadout_on_exit"]["max_missiles"] == 20
    assert LegPlan.from_dict(plan.to_dict()) == plan


def test_one_room_leg_rejects_extra_crossings_but_legacy_rows_allow_detours() -> None:
    direct = {"source_room_id": 1, "target_room_id": 2}
    detour = [direct, {"source_room_id": 2, "target_room_id": 3},
              {"source_room_id": 3, "target_room_id": 2}]
    assert _row_crossing_matches({"leg_index": 0}, [direct], 1, 2) == (True, False)
    assert _row_crossing_matches({"leg_index": 0}, detour, 1, 2) == (False, True)
    assert _row_crossing_matches({}, detour, 1, 2) == (True, True)
    recharge_dip = [
        {"source_room_id": 0xDCFF, "target_room_id": 0xDD2E},
        {"source_room_id": 0xDD2E, "target_room_id": 0xDCFF},
        {"source_room_id": 0xDCFF, "target_room_id": 0xDDC4},
    ]
    assert _row_crossing_matches({"leg_index": 191}, recharge_dip, 0xDCFF, 0xDDC4) == (False, True)
    assert _row_crossing_matches(
        {"leg_index": 191, "allowed_detour_rooms": ["0xDD2E"]}, recharge_dip, 0xDCFF, 0xDDC4
    ) == (True, True)
    assert _row_crossing_matches(
        {"leg_index": 191, "allowed_detour_rooms": ["0xDD2E"]},
        [{"source_room_id": 0xDCFF, "target_room_id": 0xDDC4}],
        0xDCFF, 0xDDC4,
    ) == (True, False)


def test_sniq_route_keeps_all_pickups_and_the_same_room_door() -> None:
    policy = load_policy("sniq_100_v1")
    plan = policy.leg_plan
    assert plan is not None
    reference = json.loads((GAME_DIR / plan.plan).read_text())
    rows = plan.project(plan.source_sha256, plan.prefix_end_frames[-1])["rows"]
    assert rows[34]["to_room"] == rows[35]["room"] == "0x9BC8"
    assert rows[34]["frames"] > 0 and rows[35]["frames"] == 0
    assert rows[35]["to_room"] == "0x9C07"
    assert sum(len(leg["pickups"]) for leg in reference["legs"]) == 100
    assert rows[-1]["loadout_on_exit"] == reference["final_loadout"] == {
        "items_mask": "0xF32F", "beams_mask": "0x100F", "max_energy": 1499,
        "max_missiles": 230, "max_supers": 50, "max_power_bombs": 50, "max_reserve": 400,
    }
    same_room = next(row for row in rows if row["room"] == row["to_room"] == "0x9AD9")
    assert same_room["door_on_exit"] == "0x8D06"
    shaft = 0x9AD9
    crossing = {"source_room_id": shaft, "target_room_id": shaft}
    assert _row_crossing_matches(same_room, [], shaft, shaft) == (False, False)
    assert _row_crossing_matches(same_room, [crossing], shaft, shaft) == (True, False)
