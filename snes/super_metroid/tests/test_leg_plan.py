"""Contracts for the PRKD profile and the legacy splice replay."""

from __future__ import annotations

import json

import pytest

from super_metroid.paths import FULL_ROOM_GRAPH_PATH, GAME_DIR
from super_metroid.routes.leg_plan import LegPlan
from super_metroid.splice.assemble import _row_crossing_matches
from super_metroid.splice.route_policy import load_policy


@pytest.mark.parametrize("profile, missiles", [("prkd_v5", 20), ("prkd_v8", 15)])
def test_prkd_has_its_own_ordered_room_legs_and_pinned_opening(profile, missiles) -> None:
    policy = load_policy(profile)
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
    assert rows[82]["loadout_on_exit"]["max_missiles"] == missiles
    assert rows[86]["loadout_on_exit"]["beams_mask"] == "0x1006"
    assert rows[90]["loadout_on_exit"] == rows[91]["loadout_on_entry"]
    assert rows[103]["loadout_on_exit"]["max_missiles"] == missiles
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


def test_prkd_wr_visits_cover_profile_and_skill_catalog():
    from collections import Counter

    from super_metroid.scripts.tools.prkd_room_compare import wr_reference
    from super_metroid.splice.route_policy import resolve_skill

    policy = load_policy("prkd_v8")
    data = json.loads((GAME_DIR / policy.leg_plan.plan).read_text())
    refs = wr_reference()
    rules = sorted(policy.active_rules(), key=lambda rule: rule.start_row)
    assert len({r["from_room"] for r in refs}) == 128
    cumulative = 0
    for rule, ref, leg in zip(rules, refs, data["legs"], strict=True):
        assert rule.start_row == rule.end_row == int(ref["row"])
        assert rule.mode == "skill" and rule.target == ref["target"]
        play, _ = resolve_skill(rule.target)
        assert callable(play)
        path = play.__module__.removeprefix("super_metroid.").replace(".", "/")
        assert ref["owner"] == f"{path}.py:{play.__name__}"
        assert ref["required_skills"].split() == leg["required_skills"]
        assert ref["review"] and ref["focus"]
        frames = int(ref["v8_f"])
        assert frames == int(ref["v8_end"]) - int(ref["v8_start"])
        assert frames == int(ref["v8_dwell_f"]) + int(ref["v8_transition_f"])
        assert int(ref["v8_dwell_f"]) == 1 + int(ref["v8_still_f"]) + int(ref["v8_moving_f"])
        assert frames - int(ref["wr_f"]) == int(ref["gap_f"])
        assert frames - int(ref["v7p3_f"]) == int(ref["delta_v7p3_f"])
        assert int(ref["delta_v7p3_f"]) == sum(
            int(ref[f"delta_{part}_vs_v7p3_f"]) for part in ("moving", "still", "transition")
        )
        cumulative += int(ref["gap_f"])
        assert cumulative == int(ref["cumulative_f"])
    assert cumulative == 7794
    assert sum(int(r["v8_ledger_f"]) for r in refs) == 153515
    catalog = data["skill_catalog"]
    assert {c["skill_id"] for c in catalog} == {k for l in data["legs"] for k in l["required_skills"]}
    assert Counter(c["builder_status"] for c in catalog) == Counter(data["summary"]["skills_by_status"])
    for c in catalog:
        legs = [l for l in data["legs"] if c["skill_id"] in l["required_skills"]]
        assert c["prkd_leg_count"] == len(legs)
        assert c["prkd_unique_rooms"] == len({l["from_room"] for l in legs})
        for indexed, leg in zip(c["prkd_legs"], legs, strict=True):
            assert indexed == {key: leg[key] for key in indexed}


@pytest.mark.parametrize("changes, flag", [
    ((-100, 60, -5), True),  # One bad visit despite faster total and segment.
    ((-100, 30, 30), True),  # Two smaller losses in the same segment.
    ((-10, 5, 6), True),     # One frame slower overall.
    ((-100, 30, 29), False),
])
def test_prkd_wr_regression_review(changes, flag, tmp_path, monkeypatch):
    from super_metroid.scripts.tools import prkd_room_compare as compare

    refs = compare.wr_reference()[26:29]  # R27 ends s01, R28 and R29 open s02.
    candidate, base = tmp_path / "candidate", tmp_path / "base"

    def visits(stem, refs):
        return [
            dict(row=int(r["row"]), name=r["name"], segment=r["segment"],
                 frames=int(r["v8_f"]) + (delta if stem == candidate else 0),
                 entry=r["v8_entry"], exit=r["v8_exit"], travel_px=0, still_f=0,
                 moving_f=0, moving_px_per_f=0, transition_f=0)
            for r, delta in zip(refs, changes, strict=True)
        ]

    monkeypatch.setattr(compare, "wr_reference", lambda: refs)
    monkeypatch.setattr(compare, "timed_visits", visits)
    report = tmp_path / "review.md"
    args = (candidate, base, tmp_path / "visits.csv", report)
    if flag:
        with pytest.raises(SystemExit, match="Review slower"):
            compare.compare_wr(*args, check=True)
    else:
        compare.compare_wr(*args, check=True)
    assert "## All visits" in report.read_text()


@pytest.mark.rom
def test_rom_prkd_wr_visits_from_ceres():
    """Replay the timed chain, including post-settle pickups and first boarding."""
    from retro_harness.env import read_state_bytes
    from super_metroid.dev.common import make_search_env
    from super_metroid.paths import SCRATCH_STATE_DIR
    from super_metroid.review import telemetry
    from super_metroid.scripts.tools.prkd_room_compare import WR_STEM, timed_visits, wr_reference

    pin = SCRATCH_STATE_DIR / "prkd_v8_p1_rows/v4_row_001_entry.state"
    if not all(p.is_file() for p in (pin, WR_STEM.with_suffix(".json"), WR_STEM.with_suffix(".npz"),
                                     telemetry.review_dir(WR_STEM) / "telemetry.npz")):
        pytest.skip("needs the local PRKD v8 pass 1 tape, Ceres entry and review trace")
    refs = wr_reference()
    visits = timed_visits(WR_STEM, refs)
    tape = telemetry.load(WR_STEM)
    env = make_search_env(skip_dsp=False)
    try:
        env.reset()
        env.em.set_state(read_state_bytes(pin))
        env.data.update_ram()
        for row, ref in zip(visits, refs, strict=True):
            start, end = row["start"], row["end"]
            assert (start, end, row["exit"]) == (int(ref["v8_start"]), int(ref["v8_end"]), ref["v8_exit"])
            assert (row["entry"], row["rng"]) == (ref["v8_entry"], ref["v8_entry_rng"])
            assert row["travel_px"] == int(ref["v8_path_px"])
            assert row["still_f"] == int(ref["v8_still_f"])
            assert row["moving_px_per_f"] == float(ref["v8_moving_px_per_f"])
            assert row["transition_f"] == int(ref["v8_transition_f"])
            for action in tape.actions[start:end]:
                env.em.set_button_mask(action, 0)
                env.em.step()
            env.data.update_ram()
            ram = env.data.memory.blocks[0x7E0000]
            for key in ("room", "door", "gs", "pose", "rng", "energy", "missiles", "supers", "pbs"):
                addr = telemetry._WORDS[key][0]
                value = int(ram[addr]) | int(ram[addr + 1]) << 8
                assert value == tape.cols[key][end - 1], (row["row"], key)
    finally:
        env.close()
