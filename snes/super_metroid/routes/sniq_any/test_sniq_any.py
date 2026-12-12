"""Unit tests for the Sniq Any% (#3653M, KRDP) route package and profile."""

from __future__ import annotations

import json
from pathlib import Path

from super_metroid.routes.sniq_any import PROFILE_PATH, ROUTE_PLAN_PATH, SLICES_DIR
from super_metroid.routes.sniq_any.slices import load_route_plan, load_row_slice, sanitize_pad, slice_path
from super_metroid.splice.route_policy import load_policy, resolve_skill


def test_sanitize_pad_clears_only_opposing_dpad_pairs() -> None:
    lr = (1 << 9) | (1 << 8)
    ud = (1 << 11) | (1 << 10)
    run_right_jump = (1 << 15) | (1 << 8) | (1 << 7)
    assert sanitize_pad(run_right_jump) == run_right_jump
    assert sanitize_pad(lr | (1 << 15)) == (1 << 15)
    assert sanitize_pad(ud | (1 << 7)) == (1 << 7)
    assert sanitize_pad(lr | ud | (1 << 6)) == (1 << 6)


def test_profile_binds_to_sniq_any_plan_and_resolves_all_skills() -> None:
    plan = load_route_plan(ROUTE_PLAN_PATH)
    policy = load_policy(PROFILE_PATH)
    assert policy.policy_id == "sniq_any_v1"
    assert policy.route_variant == "sniq_any"
    assert policy.leg_plan is not None
    assert policy.leg_plan.plan == "docs/routes/sniq_any_route.json"
    assert len(plan["legs"]) == 198  # 197 door crossings + Gunship finish

    legs = plan["legs"]
    seen_rows: set[int] = set()
    for rule in policy.rules:
        assert rule.mode == "skill", f"{rule.rule_id} must be a live skill, not {rule.mode}"
        assert rule.start_row == rule.end_row
        assert rule.start_row not in seen_rows
        seen_rows.add(rule.start_row)
        leg = legs[rule.start_row - 1]
        assert rule.from_room == leg["from_room"], f"row {rule.start_row} from_room mismatch"
        assert rule.to_room == leg["to_room"], f"row {rule.start_row} to_room mismatch"
        fn, _ = resolve_skill(rule.target)
        assert callable(fn)


def test_exported_slices_load_cleanly_and_sanitize_illegal_dpad() -> None:
    plan = load_route_plan(ROUTE_PLAN_PATH)
    legs = plan["legs"]
    for row in (35, 36, 37, 43, 46, 51):
        room = int(legs[row - 1]["from_room"], 16)
        p = slice_path(row, room, SLICES_DIR)
        assert p.is_file(), f"missing slice {p}"
        ref = load_row_slice(row, room, slices_dir=SLICES_DIR, sanitize=True)
        assert ref.room == room
        assert len(ref.states) > 10
        for pad in (*ref.raw_pads, *ref.pads, *ref.tail):
            assert (pad & 0x0300) != 0x0300, f"row {row} still has L+R"
            assert (pad & 0x0C00) != 0x0C00, f"row {row} still has U+D"
