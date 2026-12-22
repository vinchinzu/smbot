"""Unit tests for KPDR segment benchmarking and swappable route policies."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from super_metroid.splice.benchmark import (
    KPDR_REFERENCE_SPLITS,
    SUB55_BUDGET_FRAMES,
    build_benchmark_report,
    format_benchmark_report,
    format_rta,
    parse_rta_seconds,
    record_benchmark_history,
)
from super_metroid.splice.route_policy import (
    SKILL_REGISTRY,
    RoutePolicy,
    SegmentRule,
    list_policy_ids,
    load_policy,
    resolve_skill,
)


def test_reference_splits_match_target_image() -> None:
    assert len(KPDR_REFERENCE_SPLITS) == 23
    assert KPDR_REFERENCE_SPLITS[0].id == "ceres_station"
    assert KPDR_REFERENCE_SPLITS[-1].id == "ship"
    assert format_rta(KPDR_REFERENCE_SPLITS[-1].ref_run_seconds) == "56:28.88"
    assert format_rta(KPDR_REFERENCE_SPLITS[-1].ref_pb_seconds) == "57:11.75"
    assert SUB55_BUDGET_FRAMES == 198_000
    # Reference times are strictly increasing.
    run_times = [s.ref_run_seconds for s in KPDR_REFERENCE_SPLITS]
    assert run_times == sorted(run_times)


def test_rta_parse_and_format_roundtrip() -> None:
    assert parse_rta_seconds("01:31.31") == pytest.approx(91.31)
    assert parse_rta_seconds("1:58:13.95") == pytest.approx(7093.95)
    assert format_rta(91.31) == "01:31.31"
    assert format_rta(7093.95) == "1:58:13.95"
    assert format_rta(-42.87, signed=True) == "-00:42.87"
    assert format_rta(42.87, signed=True) == "+00:42.87"


def test_benchmark_report_detects_route_order_shifts_and_history(tmp_path: Path) -> None:
    stem = tmp_path / "dummy_clean"
    master = {
        "tape_sha256": "abc123",
        "total_frames": 220_000,
        "credits_complete": True,
        "rows": [
            {"row": 1, "room": "0x0000", "to_room": "0xDF45", "name": "?", "frames": 10000, "method": "tape+idle:0", "energy": 99},
            {"row": 2, "room": "0xDF45", "to_room": "0x91F8", "name": "Ceres", "frames": 6000, "method": "tape+idle:0", "energy": 99},
            {"row": 3, "room": "0xA890", "to_room": None, "name": "Ice Beam Room", "frames": 100000, "method": "room-controller", "energy": 200},
            {"row": 4, "room": "0xD2AA", "to_room": None, "name": "Plasma Room", "frames": 90000, "method": "override:tape+idle:0", "energy": 200},
            {"row": 5, "room": "0x91F8", "to_room": None, "name": "Landing Site", "frames": 14000, "method": "room-controller", "energy": 450, "goal_phase": "ending_or_credits"},
        ],
    }
    stem.with_suffix(".json").write_text(json.dumps(master))
    splits = {
        "kind": "kpdr_splits_scan",
        "tape_sha256": "abc123",
        "ceres_control_frame": 10000,
        "rta_ship_frames": 210_000,
        "credits_complete": True,
        "splits": {
            "ceres_station": {"rta_frames": 6000, "rta_seconds": 100.0, "row": 2},
            # Early Ice before Plasma should be flagged as route_order_shifts!
            "ice_beam": {"rta_frames": 106000, "rta_seconds": 1766.67, "row": 3},
            "plasma_beam": {"rta_frames": 196000, "rta_seconds": 3266.67, "row": 4},
            "mother_brain_1": {"rta_frames": 200000, "rta_seconds": 3333.33, "row": 5},
            "mother_brain_2": {"rta_frames": 204000, "rta_seconds": 3400.0, "row": 5},
            "ship": {"rta_frames": 210000, "rta_seconds": 3500.0, "row": 5},
        },
    }
    bench = build_benchmark_report(stem, splits_data=splits)
    assert "ice_beam" in bench["route_order_shifts"]
    assert bench["rta_ship"] == "58:20.00"
    assert bench["overall_policy_coverage"]["skill_pct"] > 50.0
    segments = {seg["id"]: seg for seg in bench["actual_segments"]}
    assert not segments["ice_beam"]["same_start_split"]
    assert segments["ice_beam"]["seg_frames"] == 100_000
    assert segments["mother_brain_2"]["total_frames"] == 4_000
    assert segments["mother_brain_2"]["start_row"] == segments["mother_brain_2"]["end_row"] == 5
    assert sum(seg["total_frames"] for seg in segments.values()) == 210_000

    hist_path = tmp_path / "history.json"
    hist = record_benchmark_history(bench, label="v0", notes="init", history_path=hist_path)
    assert len(hist) == 1
    assert hist[0]["split_frames"]["ship"] == 210_000
    # Re-recording same label + hash is idempotent.
    hist2 = record_benchmark_history(bench, label="v0", notes="init", history_path=hist_path)
    assert len(hist2) == 1
    md = format_benchmark_report(bench, history=hist2)
    assert "Standard KPDR Splits vs. Reference Image" in md
    assert "Longitudinal Progress History" in md
    assert "Ice Beam †" in md


def test_route_policy_inheritance_and_rollback_toggles(tmp_path: Path) -> None:
    ids = list_policy_ids()
    assert "prkd_v5" in ids
    assert "v11_mainline" in ids
    assert "sniq_any_lsnes" in ids
    assert "sniq_100_lsnes" in ids

    # Single-parent inheritance and rule overrides work cleanly via load_policy().
    (tmp_path / "base.json").write_text(json.dumps({
        "policy_id": "base",
        "description": "base",
        "rules": [
            {"rule_id": "r1", "start_row": 10, "end_row": 12, "from_room": "0xA7DE", "to_room": "0xB167",
             "mode": "skill", "target": "norfair.business_to_frog", "enabled": True},
            {"rule_id": "r2", "start_row": 20, "end_row": 20, "from_room": "0xACB3", "to_room": "0xAEDF",
             "mode": "skill", "target": "norfair.bubble_floor_exit", "enabled": False},
        ],
    }))
    (tmp_path / "child.json").write_text(json.dumps({
        "policy_id": "child",
        "description": "child",
        "parent": "base",
        "rules": [
            {"rule_id": "r3", "start_row": 30, "end_row": 30, "from_room": "0xDD58", "to_room": "0xDD58",
             "mode": "skill", "target": "tourian.mother_brain_phase12", "enabled": True},
        ],
    }))
    child = load_policy("child", profiles_dir=tmp_path)
    assert [r.rule_id for r in child.active_rules()] == ["r1", "r3"]

    # Instant rollback to tape via with_toggles(use_tape=...).
    rolled_back = child.with_toggles(use_tape=["r1"])
    assert rolled_back.rule_by_id("r1").mode == "tape"
    assert not rolled_back.rule_by_id("r1").is_active()
    assert [r.rule_id for r in rolled_back.active_rules()] == ["r3"]

    # Enable / disable toggles preserve rule definitions.
    toggled = child.with_toggles(enable=["r2"], disable=["r3"])
    assert [r.rule_id for r in toggled.active_rules()] == ["r1", "r2"]

    for skill in (
        "maridia.halfie_climb_wj",
        "wrecked_ship.west_ocean_late_spark",
        "wrecked_ship.phantoon_clean",
        "wrecked_ship.attic_beam_harvest",
        "maridia.botwoon_clean",
        "norfair.golden_torizo_clean",
        "norfair.metal_pirates_clean",
        "norfair.ridley_autopilot",
        "norfair.ridley_autopilot_reactive",
        "norfair.spring_ball_maze_direct",
        "tourian.landing_site_direct",
    ):
        assert skill in SKILL_REGISTRY
        assert callable(resolve_skill(skill)[0])


def test_metal_pirates_window_timing_model() -> None:
    from super_metroid.combat.metal_pirates import _shot_flight, _window_times

    # East pirate fire animation: raised-arm windows open 29 and 62 frames after the start.
    assert _window_times({"ai": 0xF352, "timer": 5}) == [29, 62]
    assert _window_times({"ai": 0xF37A, "timer": 2}) == [33]
    # West pirate fires once.
    assert _window_times({"ai": 0xF3BA, "timer": 5}) == [29]
    assert _window_times({"ai": 0xF50A, "timer": 10}) == []
    # Measured flights: d=160 -> 24f, d=123 -> 17f, d=93 -> 11f.
    assert (_shot_flight(160), _shot_flight(123), _shot_flight(93)) == (24, 17, 11)


def test_overlapping_active_rules_fail_closed() -> None:
    pol = RoutePolicy(
        policy_id="bad",
        description="overlap",
        rules=(
            SegmentRule("a", 10, 15, "0xA7DE", "0xB167", mode="skill", target="norfair.business_to_frog", enabled=True),
            SegmentRule("b", 15, 20, "0xB167", "0xB106", mode="skill", target="norfair.business_to_frog", enabled=True),
        ),
    )
    with pytest.raises(ValueError, match="overlapping active rules"):
        pol.active_rules()


def test_policy_starts_from_actual_predecessor_after_collapsed_rows() -> None:
    from super_metroid.splice.route_policy import _policy_predecessor

    slices = {
        299: (0, 2900, {"replaced_rows": [299, 301]}),
        302: (2900, 472, {}),
    }
    assert _policy_predecessor(SegmentRule("hellway", 302, 302, "0xA2F7", "0xA322"), slices) == 299
    with pytest.raises(ValueError, match="row 300 is absent"):
        _policy_predecessor(SegmentRule("cut", 300, 301, "0x9FBA", "0xA2F7"), slices)
    with pytest.raises(ValueError, match="row 300 is not a source tape boundary"):
        _policy_predecessor(SegmentRule("partial", 299, 300, "0xA253", "0xA253"), slices)


def test_registered_skills_resolve() -> None:
    for skill_id in SKILL_REGISTRY:
        fn, resolved = resolve_skill(skill_id)
        assert callable(fn)
        assert resolved == skill_id


def test_policy_list_and_ab_format() -> None:
    from super_metroid.splice.route_policy import format_ab_report, format_policy_list

    text = format_policy_list()
    assert "prkd_v5" in text
    assert "v11_mainline" in text
    assert "norfair.business_to_frog" in text
    assert "tourian.first_room_direct" in text

    dummy_ab = {
        "rule": {
            "rule_id": "business_to_frog_r237",
            "start_row": 237,
            "end_row": 239,
            "from_room": "0xA7DE",
            "to_room": "0xB167",
            "mode": "skill",
            "target": "norfair.business_to_frog",
        },
        "verdict": "PASS",
        "error": None,
        "checkpoint": "row236_leave.state",
        "entry": {"energy": 168, "max_energy": 399, "missiles": 35, "supers": 2, "power_bombs": 5},
        "baseline": {"segment_frames": 6650, "total_frames": 7938},
        "candidate": {"segment_frames": 1172, "total_frames": 2461},
        "local_frames_saved": 5478,
        "local_seconds_saved": 91.3,
        "net_frames_saved": 5477,
        "net_seconds_saved": 91.28,
        "energy_delta_at_end": -20,
        "downstream_results": [
            {"row": 240, "name": "Frog Savestation", "ok": True, "method": "saved+idle:0", "baseline_frames": 300, "candidate_frames": 301},
        ],
    }
    ab_text = format_ab_report(dummy_ab)
    assert "PASS" in ab_text
    assert "+91.28s" in ab_text


def test_row_crossing_matches_single_and_multi_row_policy() -> None:
    from super_metroid.splice.assemble import _row_crossing_matches

    # Single-row rule still requires a direct source -> target transition.
    ok, detour = _row_crossing_matches(
        {"row": 100},
        [{"source_room_id": 0xDAE1, "target_room_id": 0xDB31}],
        0xDAE1,
        0xDB31,
    )
    assert (ok, detour) == (True, False)

    # Single-row rule rejects chained multi-hop transition without replaced_rows span.
    chained_obs = [
        {"source_room_id": 0xDAE1, "target_room_id": 0xDB31},
        {"source_room_id": 0xDB31, "target_room_id": 0xDB7D},
        {"source_room_id": 0xDB7D, "target_room_id": 0xDBCD},
        {"source_room_id": 0xDBCD, "target_room_id": 0xDC19},
    ]
    ok_single, _ = _row_crossing_matches({"row": 316}, chained_obs, 0xDAE1, 0xDC19)
    assert ok_single is False

    # Multi-row policy rule (replaced_rows [316, 319]) accepts a connected 4-hop chain with no detour.
    ok_multi, detour_multi = _row_crossing_matches(
        {"row": 316, "replaced_rows": [316, 319]},
        chained_obs,
        0xDAE1,
        0xDC19,
    )
    assert (ok_multi, detour_multi) == (True, False)

    # Multi-row policy rule still rejects broken chains.
    broken_obs = [
        {"source_room_id": 0xDAE1, "target_room_id": 0xDB31},
        {"source_room_id": 0xFFFF, "target_room_id": 0xDC19},
    ]
    ok_broken, _ = _row_crossing_matches(
        {"row": 316, "replaced_rows": [316, 319]},
        broken_obs,
        0xDAE1,
        0xDC19,
    )
    assert ok_broken is False


def test_post_ridley_shared_helpers_and_entry_guards() -> None:
    from dataclasses import replace
    import numpy as np

    from super_metroid.ram import GameplayPhase, parse_state
    from super_metroid.routes.controller_common import (
        ITEM_SPACE_JUMP,
        check_alive_and_room,
        moonwalk_steer,
        space_jump_want_a,
    )
    from super_metroid.routes.rooms.norfair.ridley_return import (
        ROOM_RIDLEY_TANK,
        _require_post_ridley_gear,
        play_ridley_tank_roundtrip,
    )
    from super_metroid.routes.rooms.tourian.entry import (
        _PLM_RED_DOOR_LEFT_FACING,
        play_green_pirates_fast,
        play_statues_room_to_tourian,
    )

    def _mk(**kw: object):
        base = parse_state(np.zeros(0x2000, dtype=np.uint8))
        defaults = dict(
            game_state=8,
            phase=GameplayPhase.ORDINARY_GAMEPLAY,
            health=400,
            max_health=499,
            equipped_items=0x332D,
            collected_items=0x332D,
            equipped_beams=0x100B,
            collected_beams=0x100F,
            power_bombs=5,
            super_missiles=9,
            facing=8,
            vertical_direction=0,
        )
        defaults.update(kw)
        return replace(base, **defaults)

    # Moonwalk-safe steering: turning on ground never presses B on the turn frame.
    assert moonwalk_steer(_mk(samus_x=100, facing=8), 102, tol=4) == ()
    assert moonwalk_steer(_mk(samus_x=100, facing=8), 200, dash=True) == ("RIGHT", "B")
    assert moonwalk_steer(_mk(samus_x=200, facing=8), 100, dash=True) == ("LEFT",)
    assert moonwalk_steer(_mk(samus_x=200, facing=4), 100, dash=True) == ("LEFT", "B")

    # Space Jump cadence: holds A while rising, taps when falling >= fall_speed, releases when held.
    assert space_jump_want_a(_mk(movement_type=3, vertical_direction=1, velocity_y=4), True) is True
    assert space_jump_want_a(_mk(movement_type=3, vertical_direction=2, velocity_y=2), False, fall_speed=2) is True
    assert space_jump_want_a(_mk(movement_type=3, vertical_direction=2, velocity_y=2), True, fall_speed=2) is False
    assert space_jump_want_a(_mk(movement_type=3, vertical_direction=2, velocity_y=1), False, fall_speed=2) is False
    assert space_jump_want_a(_mk(movement_type=1, vertical_direction=0), False) is True

    class _DummyEnv:
        def __init__(self, *, lock_red_door: bool = False) -> None:
            self._ram = np.zeros(0x2000, dtype=np.uint8)
            if lock_red_door:
                self._ram[0x1C37] = _PLM_RED_DOOR_LEFT_FACING & 0xFF
                self._ram[0x1C38] = (_PLM_RED_DOOR_LEFT_FACING >> 8) & 0xFF

        def get_ram(self) -> np.ndarray:
            return self._ram

    class _DummySession:
        def __init__(self, st: object, *, lock_red_door: bool = False) -> None:
            self.state = st
            self.frame = 0
            self.env = _DummyEnv(lock_red_door=lock_red_door)

    # check_alive_and_room rejects death and wrong rooms immediately.
    assert check_alive_and_room(_DummySession(_mk(room_id=ROOM_RIDLEY_TANK)), (ROOM_RIDLEY_TANK,), label="ok").room_id == ROOM_RIDLEY_TANK
    with pytest.raises(RuntimeError, match="died"):
        check_alive_and_room(_DummySession(_mk(health=0, room_id=ROOM_RIDLEY_TANK)), (ROOM_RIDLEY_TANK,), label="dead")
    with pytest.raises(RuntimeError, match="unexpected room"):
        check_alive_and_room(_DummySession(_mk(room_id=0xB32E)), (ROOM_RIDLEY_TANK,), label="bad_room")

    # _require_post_ridley_gear rejects missing Space Jump, Morph+Bombs, or PB.
    _require_post_ridley_gear(_mk(), label="ok", need_morph_bombs=True, need_pb=1)
    with pytest.raises(RuntimeError, match="Space Jump"):
        _require_post_ridley_gear(_mk(equipped_items=0x332D & ~ITEM_SPACE_JUMP), label="no_sj")
    with pytest.raises(RuntimeError, match="PB >="):
        _require_post_ridley_gear(_mk(power_bombs=0), label="no_pb", need_pb=1)

    # Top-level skills fail closed at frame 0 on wrong room or missing Supers.
    with pytest.raises(RuntimeError, match="expected room"):
        play_ridley_tank_roundtrip(_DummySession(_mk(room_id=0xB32E)))
    with pytest.raises(RuntimeError, match="expected room"):
        play_statues_room_to_tourian(_DummySession(_mk(room_id=0xA5ED)))
    with pytest.raises(RuntimeError, match="Super"):
        play_green_pirates_fast(_DummySession(_mk(room_id=0x99BD, super_missiles=0, samus_x=216, samus_y=1163), lock_red_door=True))


def test_state_contract_and_rule_roundtrip() -> None:
    from super_metroid.splice.route_policy import StateContract

    raw = {
        "room": "0xA6A1",
        "min_energy": 80,
        "min_missiles": 2,
        "min_supers": 2,
        "items_mask": "0x1004",
        "beams_mask": "0x1000",
        "forbid_beams_mask": "0x0004",
        "x_range": [20, 60],
        "require_settled": True,
    }
    contract = StateContract.from_dict(raw)
    assert contract.to_dict()["room"] == "0xA6A1"
    assert contract.to_dict()["forbid_beams_mask"] == "0x0004"

    good = {
        "room": "0xA6A1",
        "xy": [39, 139],
        "game_state": 8,
        "door_transition": 0,
        "energy": 142,
        "missiles": 2,
        "max_missiles": 10,
        "supers": 2,
        "max_supers": 5,
        "power_bombs": 0,
        "items": "0x1004",
        "beams": "0x1000",
    }
    assert contract.check(good) == []

    bad = dict(good, room="0xCF80", energy=40, supers=1, beams="0x1004", xy=[200, 139], door_transition=1)
    errs = contract.check(bad)
    joined = " | ".join(errs)
    assert "room 0xCF80 != expected 0xA6A1" in joined
    assert "E=40 < required 80" in joined
    assert "S=1 < required 2" in joined
    assert "forbidden mask 0x0004" in joined
    assert "x=200 outside [20, 60]" in joined
    assert "unsettled/dead state" in joined

    rule = SegmentRule.from_dict({
        "rule_id": "test_contract_rule",
        "start_row": 48,
        "end_row": 60,
        "from_room": "0x9E52",
        "to_room": "0xA6A1",
        "mode": "skill",
        "target": "brinstar.post_charge_to_warehouse_no_spazer",
        "enabled": True,
        "exit_contract": raw,
    })
    assert rule.exit_contract is not None
    assert rule.to_dict()["exit_contract"]["forbid_beams_mask"] == "0x0004"


def test_summarize_tape_dependencies() -> None:
    from super_metroid.splice.route_policy import summarize_tape_dependencies

    source_rows = [
        {"row": 35, "frames": 1000, "method": "tape+idle:0", "tape": "s6/tape.json"},
        {"row": 36, "frames": 730, "method": "entry-pulse:32", "tape": "s6/tape.json"},
        {"row": 37, "frames": 465, "method": "saved+idle:6", "tape": "s6/tape.json"},
        {"row": 38, "frames": 384, "method": "tape+idle:0", "tape": "s6/tape.json"},
        {"row": 39, "frames": 4460, "method": "room-controller", "tape": None},
        {"row": 40, "frames": 1172, "method": "override:big_pink_entry.npz", "tape": None},
    ]
    built_rows = [
        {"row": 35, "frames": 900, "method": "tape+idle:0", "tape": "s6/tape.json"},
        {
            "row": 36,
            "replaced_rows": [36, 38],
            "frames": 1696,
            "method": "room-controller",
            "policy_rule_id": "green_pirates_to_main_shaft_r36_38",
        },
        {"row": 39, "frames": 4471, "method": "saved+idle:11", "tape": "s7/tape.json"},
        {
            "row": 40,
            "replaced_rows": [40, 40],
            "frames": 1269,
            "method": "skill:brinstar.dachora_to_big_pink",
            "policy_rule_id": "dachora_r40",
        },
    ]
    dep = summarize_tape_dependencies(built_rows, source_rows=source_rows)
    assert dep["controller_frames"] == 1696 + 1269
    assert dep["tape_frames"] == 900 + 4471
    assert dep["override_frames"] == 0
    assert dep["surviving_tape_row_count"] == 2
    assert dep["replaced_span_baseline_tape_frames"] == 730 + 465 + 384 + 1172
    assert dep["replaced_span_skill_frames"] == 1696 + 1269


def test_early_brinstar_skills_profile_and_entry_guards() -> None:
    from dataclasses import replace
    import numpy as np

    from super_metroid.ram import GameplayPhase, parse_state
    from super_metroid.routes.rooms.brinstar.early_brinstar import (
        _require_early_gear,
        play_dachora_to_big_pink,
        play_green_pirates_to_main_shaft,
        play_post_charge_to_warehouse,
    )

    expected_skills = (
        "brinstar.green_pirates_to_mushrooms",
        "brinstar.green_pirates_to_main_shaft",
        "brinstar.dachora_to_big_pink",
        "brinstar.post_charge_to_warehouse",
        "brinstar.post_charge_to_warehouse_no_spazer",
        "norfair.speed_hall_to_speed_room",
    )
    for sid in expected_skills:
        assert sid in SKILL_REGISTRY
        fn, resolved = resolve_skill(sid)
        assert callable(fn) and resolved == sid

    def _mk(**kw: object):
        base = parse_state(np.zeros(0x2000, dtype=np.uint8))
        defaults = dict(
            game_state=8,
            phase=GameplayPhase.ORDINARY_GAMEPLAY,
            health=120,
            max_health=199,
            collected_items=0x1004,
            collected_beams=0x1000,
            super_missiles=4,
        )
        defaults.update(kw)
        return replace(base, **defaults)

    _require_early_gear(_mk(), label="ok", need_morph_bombs=True, need_charge=True, min_supers=4)
    with pytest.raises(RuntimeError, match="not alive"):
        _require_early_gear(_mk(health=0), label="dead")
    with pytest.raises(RuntimeError, match="Morph\\+Bombs"):
        _require_early_gear(_mk(collected_items=0x0004), label="no_bombs")
    with pytest.raises(RuntimeError, match="Charge Beam"):
        _require_early_gear(_mk(collected_beams=0x0000), label="no_charge", need_charge=True)
    with pytest.raises(RuntimeError, match="Supers"):
        _require_early_gear(_mk(super_missiles=0), label="no_supers", min_supers=1)

    class _StubSession:
        def __init__(self, st: object) -> None:
            self.state = st
            self.frame = 0
            self.env = None

    with pytest.raises(RuntimeError, match="expected room"):
        play_green_pirates_to_main_shaft(_StubSession(_mk(room_id=0x990D)))
    with pytest.raises(RuntimeError, match="expected room"):
        play_dachora_to_big_pink(_StubSession(_mk(room_id=0x9AD9)))
    with pytest.raises(RuntimeError, match="expected room"):
        play_post_charge_to_warehouse(_StubSession(_mk(room_id=0x9D19)))


def test_red_tower_maridia_and_tube_skills_registered_and_guarded() -> None:
    from dataclasses import replace
    import numpy as np

    from super_metroid.ram import GameplayPhase, parse_state
    from super_metroid.routes.rooms.maridia.entry import ROOM_TUBE, play_tube_direct
    from super_metroid.routes.rooms.red_tower.red_stack import play_red_tower_hellway_to_skree_maridia

    for sid in (
        "red_tower.hellway_to_skree_maridia",
        "maridia.tube_direct",
        "maridia.everest_short_sparks",
        "maridia.crab_shaft_direct",
        "maridia.aqueduct_short_spark",
        "maridia.botwoon_hallway_direct",
    ):
        assert sid in SKILL_REGISTRY
        fn, resolved = resolve_skill(sid)
        assert callable(fn) and resolved == sid

    class _StubSession:
        def __init__(self, st: object) -> None:
            self.state = st
            self.frame = 0
            self.env = None

    base = parse_state(np.zeros(0x2000, dtype=np.uint8))
    st_wrong = replace(base, game_state=8, phase=GameplayPhase.ORDINARY_GAMEPLAY, room_id=0x9FBA, health=100, max_health=399)
    with pytest.raises(RuntimeError, match="expected room"):
        play_red_tower_hellway_to_skree_maridia(_StubSession(st_wrong))
    st_no_pb = replace(base, game_state=8, phase=GameplayPhase.ORDINARY_GAMEPLAY, room_id=ROOM_TUBE, health=200, max_health=399, power_bombs=0)
    with pytest.raises(RuntimeError, match="Power Bomb"):
        play_tube_direct(_StubSession(st_no_pb))


def test_below_spazer_skip_never_enters_the_spazer_detour(monkeypatch: pytest.MonkeyPatch) -> None:
    from dataclasses import replace
    import numpy as np

    from super_metroid.ram import GameplayPhase, parse_state
    from super_metroid.routes.rooms.brinstar import early_brinstar
    from super_metroid.routes.rooms.red_tower import below_spazer_west
    from super_metroid.routes.rooms.spazer import detour

    called: list[str] = []
    monkeypatch.setattr(detour, "play_spazer_detour", lambda s: called.append("detour"))
    monkeypatch.setattr(below_spazer_west, "play_below_spazer_pits_to_west", lambda s: called.append("pits"))
    monkeypatch.setattr(early_brinstar, "ensure_beam_ready", lambda *a, **k: None)

    class _Session:
        frame = 0
        env = None
        state = replace(
            parse_state(np.zeros(0x2000, dtype=np.uint8)),
            game_state=8, phase=GameplayPhase.ORDINARY_GAMEPLAY, room_id=0xA408, health=189,
            max_health=199, collected_items=0x1004, collected_beams=0x1000, super_missiles=2,
            samus_x=39, samus_y=395, vertical_direction=0,
        )

    early_brinstar.play_below_spazer_to_west_clean(_Session(), collect_spazer=False)
    assert called == ["pits"]
    early_brinstar.play_below_spazer_to_west_clean(_Session())
    assert called == ["pits", "detour"]


def test_kraid_and_norfair_skills_and_entry_guards() -> None:
    from dataclasses import replace
    import numpy as np

    from super_metroid.ram import GameplayPhase, parse_state
    from super_metroid.routes.rooms.kraid.from_kraid import play_baby_kraid_clean
    from super_metroid.routes.rooms.kraid.to_kraid import play_eye_to_kraid_reactive
    from super_metroid.routes.rooms.norfair.rising_tide import play_cathedral_hijump_clean

    for sid in (
        "kraid.zeela_to_kihunter_clean",
        "kraid.kihunter_to_baby",
        "kraid.baby_kraid_to_eye_clean",
        "kraid.baby_kraid_return_clean",
        "kraid.eye_door_reactive",
        "kraid.quick_kill_no_hijump",
        "kraid.varia_collect",
        "kraid.kihunter_return_clean",
        "kraid.zeela_to_etank_clean",
        "kraid.zeela_return_clean",
        "norfair.cathedral_hijump_clean",
        "norfair.bubble_to_bat_hijump_clean",
        "norfair.bat_cave_to_speed_clean",
        "norfair.speed_hall_to_speed",
        "norfair.speed_room_to_bat_cave",
        "norfair.bat_cave_return_clean",
        "norfair.speedway_to_business",
    ):
        assert sid in SKILL_REGISTRY
        fn, resolved = resolve_skill(sid)
        assert callable(fn) and resolved == sid

    class _StubSession:
        def __init__(self, st: object) -> None:
            self.state = st
            self.frame = 0
            self.env = None

    base = parse_state(np.zeros(0x2000, dtype=np.uint8))
    st_wrong = replace(base, game_state=8, phase=GameplayPhase.ORDINARY_GAMEPLAY, room_id=0x91F8, health=100, max_health=199)
    with pytest.raises(ValueError, match="direction"):
        play_baby_kraid_clean(_StubSession(st_wrong), direction="UP")
    st_eye_no_super = replace(base, game_state=8, phase=GameplayPhase.ORDINARY_GAMEPLAY, room_id=0xA56B, health=100, max_health=199, super_missiles=0)
    with pytest.raises(RuntimeError, match="Super"):
        play_eye_to_kraid_reactive(_StubSession(st_eye_no_super))
    st_cath_no_super = replace(base, game_state=8, phase=GameplayPhase.ORDINARY_GAMEPLAY, room_id=0xA788, health=200, max_health=399, super_missiles=0)
    with pytest.raises(RuntimeError, match="Super"):
        play_cathedral_hijump_clean(_StubSession(st_cath_no_super))
