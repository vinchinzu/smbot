"""Offline unit tests for Map Rando benchmark accounting and monotonic beam deadlines."""

from __future__ import annotations

import ctypes
import json
import os
from pathlib import Path
import stat
import sys
import time
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from super_metroid.maprando import bench
from super_metroid.routes.skills import beam


# ---------------------------------------------------------------------------
# Helpers & fixtures
# ---------------------------------------------------------------------------


def _v3_synthetic_seeds() -> list[dict[str, Any]]:
    """Synthetic fixture mirroring the 5 rows of recordings/maprando_bench/v3_hybrid.json."""
    return [
        {
            "seed_id": "seed_1",
            "idx": 1,
            "status": "ok",
            "steps_requested": 20,
            "steps_executed": 6,
            "steps_succeeded": 6,
            "steps_failed": 0,
            "stopped_reason": "time_budget_reached",
        },
        {
            "seed_id": "seed_2",
            "idx": 2,
            "status": "ok",
            "steps_requested": 20,
            "steps_executed": 7,
            "steps_succeeded": 7,
            "steps_failed": 0,
            "stopped_reason": "time_budget_reached",
        },
        {
            "seed_id": "seed_3",
            "idx": 3,
            "status": "ok",
            "steps_requested": 20,
            "steps_executed": 5,
            "steps_succeeded": 2,
            "steps_failed": 3,
            "stopped_reason": "no_reachable_goals",
        },
        {
            "seed_id": "seed_4",
            "idx": 4,
            "status": "ok",
            "steps_requested": 20,
            "steps_executed": 6,
            "steps_succeeded": 5,
            "steps_failed": 1,
            "stopped_reason": "time_budget_reached",
        },
        {
            "seed_id": "seed_5",
            "idx": 5,
            "status": "timeout",
            "steps_requested": 20,
            "steps_executed": 0,
            "steps_succeeded": 0,
            "steps_failed": 0,
            "stopped_reason": "timeout_180s",
        },
    ]


def _make_target(tmp_path: Path, seed_id: str = "seed_1", idx: int = 1) -> bench.SeedTarget:
    rom = tmp_path / f"{seed_id}.sfc"
    rom.write_bytes(b"\x00" * 16)
    return bench.SeedTarget(seed_id=seed_id, idx=idx, rom_path=rom)


def _write_fake_python_wrapper(tmp_path: Path, script_body: str, name: str = "fake_python.py") -> Path:
    """Create an executable script that mimics ``python -m super_metroid.maprando ...``."""
    wrapper = tmp_path / name
    wrapper.write_text(f"#!{sys.executable}\n{script_body}\n", encoding="utf-8")
    wrapper.chmod(wrapper.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return wrapper


# ---------------------------------------------------------------------------
# 1. Outcome classification (v3_hybrid.json + synthetic + edge cases)
# ---------------------------------------------------------------------------


def test_classify_seed_outcome_v3_synthetic_and_real_report() -> None:
    def _assert_v3_outcomes(seed_dicts: list[dict[str, Any]]) -> None:
        classes = [bench.classify_seed_outcome(s) for s in seed_dicts]
        assert classes == [
            "budget_stop",
            "budget_stop",
            "exhausted_frontier",
            "budget_stop",
            "hard_timeout",
        ]
        assert classes.count("budget_stop") == 3
        assert classes.count("exhausted_frontier") == 1
        assert classes.count("hard_timeout") == 1
        assert classes.count("completed_horizon") == 0

    _assert_v3_outcomes(_v3_synthetic_seeds())

    v3_path = bench.DEFAULT_BENCH_DIR / "v3_hybrid.json"
    if v3_path.is_file():
        data = json.loads(v3_path.read_text(encoding="utf-8"))
        _assert_v3_outcomes(data["seeds"])

    ab_path = bench.DEFAULT_BENCH_DIR / "ab_hybrid_s12.json"
    if ab_path.is_file():
        ab_data = json.loads(ab_path.read_text(encoding="utf-8"))
        assert [bench.classify_seed_outcome(s) for s in ab_data["seeds"]] == [
            "completed_horizon",
            "completed_horizon",
        ]


def test_classify_seed_outcome_edge_cases() -> None:
    assert bench.classify_seed_outcome(
        {"status": "ok", "stopped_reason": "max_steps_reached", "steps_executed": 20, "steps_requested": 20}
    ) == "completed_horizon"
    # Stopped with max_steps_reached but fewer steps than requested -> NOT completed_horizon!
    assert bench.classify_seed_outcome(
        {"status": "ok", "stopped_reason": "max_steps_reached", "steps_executed": 10, "steps_requested": 20}
    ) == "other"
    for win_reason in ("credits", "victory", "escape_complete"):
        assert bench.classify_seed_outcome(
            {"status": "ok", "stopped_reason": win_reason, "steps_executed": 5, "steps_requested": 100}
        ) == "victory"
    assert bench.classify_seed_outcome(
        {"status": "error", "stopped_reason": "subprocess_error_1", "steps_executed": 2, "steps_requested": 20}
    ) == "error"
    assert bench.classify_seed_outcome(
        {"status": "timeout", "stopped_reason": "timeout_180s", "steps_executed": 2, "steps_requested": 20}
    ) == "hard_timeout"


# ---------------------------------------------------------------------------
# 2. Failure aggregation without truncation, step metrics, totals & spheres 1..6
# ---------------------------------------------------------------------------


def test_compute_totals_aggregates_all_failure_reasons_without_truncation(tmp_path: Path) -> None:
    t1 = _make_target(tmp_path, "seed_1", 1)
    t2 = _make_target(tmp_path, "seed_2", 2)

    # Seed 1 has 5 distinct failure reasons. Top-3 on seed_1 are f_a(4), f_b(3), f_c(2),
    # while f_d(2) and f_e(1) fall outside top_failure_reasons[:3] (tie-broken alphabetically).
    steps_s1 = (
        [{"step_index": i, "action_kind": "intra_door", "room_id": 0x91F8, "to_node": 2, "success": False, "detail": "f_a"} for i in range(4)]
        + [{"step_index": i, "action_kind": "intra_door", "room_id": 0x91F8, "to_node": 2, "success": False, "detail": "f_b"} for i in range(3)]
        + [{"step_index": i, "action_kind": "intra_door", "room_id": 0x91F8, "to_node": 2, "success": False, "detail": "f_c"} for i in range(2)]
        + [{"step_index": i, "action_kind": "intra_door", "room_id": 0x91F8, "to_node": 2, "success": False, "detail": "f_d"} for i in range(2)]
        + [{"step_index": 99, "action_kind": "intra_door", "room_id": 0x91F8, "to_node": 2, "success": False, "detail": "f_e"}]
    )
    # Seed 2 has 5 distinct failure reasons too; f_d(2) and f_e(2) are again outside top-3!
    steps_s2 = (
        [{"step_index": i, "action_kind": "intra_door", "room_id": 0x91F8, "to_node": 2, "success": False, "detail": "f_x"} for i in range(4)]
        + [{"step_index": i, "action_kind": "intra_door", "room_id": 0x91F8, "to_node": 2, "success": False, "detail": "f_y"} for i in range(3)]
        + [{"step_index": i, "action_kind": "intra_door", "room_id": 0x91F8, "to_node": 2, "success": False, "detail": "f_z"} for i in range(3)]
        + [{"step_index": i, "action_kind": "intra_door", "room_id": 0x91F8, "to_node": 2, "success": False, "detail": "f_d"} for i in range(2)]
        + [{"step_index": i, "action_kind": "intra_door", "room_id": 0x91F8, "to_node": 2, "success": False, "detail": "f_e"} for i in range(2)]
    )

    r1 = bench._build_seed_result_from_report(
        t1,
        {"steps": steps_s1, "steps_executed": len(steps_s1), "stopped_reason": "time_budget_reached"},
        steps_requested=20,
        wall_s=50.0,
    )
    r2 = bench._build_seed_result_from_report(
        t2,
        {"steps": steps_s2, "steps_executed": len(steps_s2), "stopped_reason": "no_reachable_goals"},
        steps_requested=20,
        wall_s=45.0,
    )

    # Per-seed top_failure_reasons stays top-3 for backward compat, while failure_reasons_counts keeps all 5.
    assert len(r1.top_failure_reasons) == 3
    assert len(r2.top_failure_reasons) == 3
    assert r1.failure_reasons_counts == {"f_a": 4, "f_b": 3, "f_c": 2, "f_d": 2, "f_e": 1}
    assert r2.failure_reasons_counts == {"f_x": 4, "f_y": 3, "f_z": 3, "f_d": 2, "f_e": 2}

    # Aggregate totals MUST include f_d (total=4) and f_e (total=3) without pre-aggregation loss!
    totals = bench.compute_totals([r1, r2], batch_wall_s=52.5)
    assert totals["failure_reasons_counts"]["f_d"] == 4
    assert totals["failure_reasons_counts"]["f_e"] == 3
    top_map = {x["reason"]: x["count"] for x in totals["top_failure_reasons"]}
    assert top_map["f_d"] == 4
    assert totals["wall_s"] == 95.0
    assert totals["sum_seed_wall_s"] == 95.0
    assert totals["batch_wall_s"] == 52.5
    assert totals["seeds_budget_stop"] == 1
    assert totals["seeds_exhausted_frontier"] == 1
    assert totals["seeds_completed_horizon"] == 0
    assert totals["steps_requested"] == 40


def test_step_metrics_traversed_exits_unique_locations_and_no_progress_streak(tmp_path: Path) -> None:
    target = _make_target(tmp_path)
    payload = {
        "steps_executed": 7,
        "rooms_visited_int": [0x91F8, 0xA447],
        "doors_discovered": 2,
        "items_collected": [
            {"room_id": 0xA447, "room_name": "Spazer Room", "node_id": 2, "item": "space_jump", "frames": 80}
        ],
        "bosses_defeated": [],
        "stopped_reason": "max_steps_reached",
        "steps": [
            # Step 1: cross Landing(4) -> Spazer(1): new room + new link (progress)
            {"step_index": 1, "action_kind": "cross_door", "room_id": 0x91F8, "to_node": 4, "dst_room_id": 0xA447, "dst_node": 1, "success": True, "detail": "ok"},
            # Step 2: collect item in Spazer(2): new item (progress)
            {"step_index": 2, "action_kind": "intra_item", "room_id": 0xA447, "to_node": 2, "item_collected": "space_jump", "success": True, "detail": "ok"},
            # Step 3: walk back Spazer(1) -> Landing(4): known link, known room (no progress -> streak=1)
            {"step_index": 3, "action_kind": "cross_door", "room_id": 0xA447, "to_node": 1, "dst_room_id": 0x91F8, "dst_node": 4, "success": True, "detail": "ok"},
            # Step 4: walk forward Landing(4) -> Spazer(1) again: known link (no progress -> streak=2)
            {"step_index": 4, "action_kind": "cross_door", "room_id": 0x91F8, "to_node": 4, "dst_room_id": 0xA447, "dst_node": 1, "success": True, "detail": "ok"},
            # Step 5: fail door (no progress -> streak=3)
            {"step_index": 5, "action_kind": "intra_door", "room_id": 0xA447, "to_node": 3, "success": False, "detail": "leg_0_no_hit"},
            # Step 6: interrupted step (no progress -> streak=4; NOT counted as failure!)
            {"step_index": 6, "action_kind": "intra_door", "room_id": 0xA447, "to_node": 3, "success": False, "interrupted": True, "detail": "interrupted"},
            # Step 7: boss kill (progress -> streak resets)
            {"step_index": 7, "action_kind": "boss", "room_id": 0xA59F, "to_node": 2, "success": True, "detail": "defeated_kraid"},
        ],
    }

    res = bench._build_seed_result_from_report(target, payload, steps_requested=7, wall_s=12.0)
    assert res.completed_horizon is True
    assert res.outcome_class == "completed_horizon"
    assert res.traversed_exits == 2  # (0x91F8, 4) and (0xA447, 1)
    assert res.unique_locations == 2  # (0xA447, 2) item + (0xA59F, 2) boss
    assert res.longest_no_progress_streak == 4
    assert res.steps_succeeded == 5
    assert res.steps_failed == 1
    assert res.steps_interrupted == 1
    assert res.failure_reasons_counts == {"leg_0_no_hit": 1}


def test_spoiler_eval_supports_spheres_1_to_6_and_unevaluated_seeds(tmp_path: Path) -> None:
    spoiler = tmp_path / "spoiler.json"
    spoiler.write_text(
        json.dumps(
            {
                "game_data": {
                    "rooms": [
                        {"room_id": 10 + s, "name": f"Room {s}"} for s in range(1, 7)
                    ]
                },
                "details": [
                    {
                        "step": s,
                        "items": [
                            {
                                "item": f"Item{s}",
                                "location": {"room_id": 10 + s, "room": f"Room {s}", "node_id": 2},
                                "obtain_route": [],
                            }
                        ],
                    }
                    for s in range(1, 7)
                ],
            }
        ),
        encoding="utf-8",
    )

    class _LogicStub:
        def by_maprando_id(self, mr_id: int) -> Any:
            return SimpleNamespace(snes_room_id=0x9000 + mr_id)

    raw_report = {
        "rooms_visited_int": [0x900B, 0x900D, 0x9010],
        "items_collected": [
            {"room_id": 0x900B, "room_name": "Room 1", "node_id": 2, "item": "Item1"},
            {"room_id": 0x900D, "room_name": "Room 3", "node_id": 2, "item": "Item3"},
            {"room_id": 0x9010, "room_name": "Room 6", "node_id": 2, "item": "Item6"},
        ],
        "steps": [],
    }
    se = bench.evaluate_against_spoiler(spoiler, raw_report, logic=_LogicStub(), max_sphere=6)
    assert se["available"] is True
    assert se["sphere1_collected"] == 1 and se["sphere1_total"] == 1
    assert se["sphere2_collected"] == 0 and se["sphere2_total"] == 1
    assert se["spheres"]["3"] == {"collected": 1, "total": 1}
    assert se["spheres"]["4"] == {"collected": 0, "total": 1}
    assert se["spheres"]["6"] == {"collected": 1, "total": 1}

    t1 = _make_target(tmp_path, "seed_1", 1)
    t2 = _make_target(tmp_path, "seed_2", 2)
    r1 = bench._build_seed_result_from_report(t1, raw_report, steps_requested=20, wall_s=10.0)
    r1.spoiler_eval = se
    r2 = bench._empty_seed_result(
        t2,
        status="timeout",
        steps_requested=20,
        wall_s=180.0,
        stopped_reason="timeout_180s",
        error="Timed out",
    )
    totals = bench.compute_totals([r1, r2])
    assert totals["spoiler_eval"]["evaluated_seeds"] == 1
    assert totals["spoiler_eval"]["unevaluated_seeds"] == 1
    assert totals["spoiler_eval"]["spheres"]["3"] == {"collected": 1, "total": 1}
    assert totals["spoiler_eval"]["spheres"]["6"] == {"collected": 1, "total": 1}


# ---------------------------------------------------------------------------
# 3. Subprocess timeout / crash partial-progress recovery & process-group reaping
# ---------------------------------------------------------------------------


def _pid_exists(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def test_subprocess_timeout_recovers_progress_and_reaps_process_group(tmp_path: Path) -> None:
    target = _make_target(tmp_path, "seed_timeout", 5)
    child_pid_file = tmp_path / "child_pid.txt"

    script = f"""
import json, os, subprocess, sys, time
from pathlib import Path

args = sys.argv[1:]
prog_path = Path(args[args.index("--progress-file") + 1])

# Spawn a detached child process in the SAME process group to prove killpg reaps it!
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
Path({str(child_pid_file)!r}).write_text(str(child.pid), encoding="utf-8")

partial = {{
    "steps_executed": 2,
    "total_frames": 450,
    "rooms_visited": ["0x91F8", "0xA447"],
    "rooms_visited_int": [0x91F8, 0xA447],
    "doors_discovered": 2,
    "items_collected": [
        {{"room_id": 0xA447, "room_name": "Spazer Room", "node_id": 2, "item": "space_jump", "frames": 120}}
    ],
    "bosses_defeated": [],
    "stopped_reason": "in_progress",
    "final_room_hex": "0xA447",
    "final_room_name": "Spazer Room",
    "active_goal": {{"goal_kind": "door", "room_id": 0xA447, "to_node": 1}},
    "steps": [
        {{"step_index": 1, "action_kind": "cross_door", "room_id": 0x91F8, "to_node": 4, "dst_room_id": 0xA447, "dst_node": 1, "success": True, "frames": 200, "detail": "ok"}},
        {{"step_index": 2, "action_kind": "intra_item", "room_id": 0xA447, "to_node": 2, "item_collected": "space_jump", "success": True, "frames": 250, "detail": "ok"}},
    ],
    "frontier": {{"blocked_by_item_hist": {{}}, "failed_edges_count": 0}},
}}
tmp_file = prog_path.with_suffix(".tmp")
tmp_file.write_text(json.dumps(partial), encoding="utf-8")
os.replace(tmp_file, prog_path)

# Block until killed by parent timeout
time.sleep(60)
"""
    fake_py = _write_fake_python_wrapper(tmp_path, script, "fake_timeout_runner.py")
    res, recovered = bench.run_seed_subprocess(
        target,
        steps=20,
        timeout=1.5,
        python_executable=str(fake_py),
    )

    assert res.status == "timeout"
    assert res.outcome_class == "hard_timeout"
    assert res.partial_progress_recovered is True
    assert res.missing_report is False
    assert res.steps_executed == 2
    assert res.steps_succeeded == 2
    assert res.steps_failed == 0
    assert res.steps_interrupted == 1  # active_goal was in-flight
    assert res.failure_reasons_counts == {}
    assert res.top_failure_reasons == []
    assert res.items_collected == ["space_jump"]
    assert res.traversed_exits == 1
    assert recovered is not None and len(recovered["steps"]) == 2

    # Confirm the child process inside the subprocess's process group was reaped!
    child_pid = int(child_pid_file.read_text(encoding="utf-8").strip())
    deadline = time.monotonic() + 2.0
    while _pid_exists(child_pid) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not _pid_exists(child_pid), f"Orphan child PID {child_pid} survived process-group reaping!"


def test_subprocess_crash_recovers_partial_progress_without_fabricated_failure(tmp_path: Path) -> None:
    target = _make_target(tmp_path, "seed_crash", 4)
    script = """
import json, os, sys
from pathlib import Path

args = sys.argv[1:]
prog_path = Path(args[args.index("--progress-file") + 1])
partial = {
    "steps_executed": 2,
    "total_frames": 300,
    "rooms_visited": ["0x91F8", "0x95FF"],
    "rooms_visited_int": [0x91F8, 0x95FF],
    "doors_discovered": 2,
    "items_collected": [],
    "bosses_defeated": [],
    "stopped_reason": "in_progress",
    "steps": [
        {"step_index": 1, "action_kind": "cross_door", "room_id": 0x91F8, "to_node": 2, "dst_room_id": 0x95FF, "dst_node": 1, "success": True, "frames": 150, "detail": "ok"},
        {"step_index": 2, "action_kind": "cross_door", "room_id": 0x95FF, "to_node": 1, "dst_room_id": 0x91F8, "dst_node": 2, "success": True, "frames": 150, "detail": "ok"},
    ],
    "frontier": {},
}
prog_path.write_text(json.dumps(partial), encoding="utf-8")
print("simulated crash", file=sys.stderr)
sys.exit(2)
"""
    fake_py = _write_fake_python_wrapper(tmp_path, script, "fake_crash_runner.py")
    res, recovered = bench.run_seed_subprocess(
        target,
        steps=10,
        timeout=5.0,
        python_executable=str(fake_py),
    )

    assert res.status == "error"
    assert res.outcome_class == "error"
    assert res.partial_progress_recovered is True
    assert res.missing_report is False
    assert res.steps_executed == 2
    assert res.steps_succeeded == 2
    assert res.steps_failed == 0
    assert res.failure_reasons_counts == {}
    assert res.top_failure_reasons == []
    assert recovered is not None


def test_subprocess_timeout_without_progress_marks_missing_report(tmp_path: Path) -> None:
    target = _make_target(tmp_path, "seed_silent", 5)
    script = "import time; time.sleep(30)"
    fake_py = _write_fake_python_wrapper(tmp_path, script, "fake_silent_runner.py")
    res, recovered = bench.run_seed_subprocess(
        target,
        steps=10,
        timeout=0.5,
        python_executable=str(fake_py),
    )

    assert res.status == "timeout"
    assert res.outcome_class == "hard_timeout"
    assert res.missing_report is True
    assert res.partial_progress_recovered is False
    assert res.steps_executed == 0
    assert recovered is None


# ---------------------------------------------------------------------------
# 4. compare_reports config comparability & format_scoreboard
# ---------------------------------------------------------------------------


def _sample_report_dict(
    *,
    seed_ids: tuple[str, ...] = ("seed_1", "seed_2"),
    steps: int = 20,
    timeout: float = 180.0,
    width: int = 160,
    jobs_per_seed: int = 5,
    use_reactive: bool = True,
) -> dict[str, Any]:
    return {
        "version": 1,
        "timestamp_utc": "2026-12-12T20:00:00+00:00",
        "config": {
            "steps": steps,
            "timeout": timeout,
            "width": width,
            "jobs_per_seed": jobs_per_seed,
            "use_reactive": use_reactive,
        },
        "totals": {
            "rooms_visited": 5,
            "doors_discovered": 8,
            "items_collected": 2,
            "bosses_defeated": 0,
            "steps_failed": 1,
            "wall_s": 100.0,
            "pass_rate": 0.9,
        },
        "seeds": [
            {
                "seed_id": sid,
                "rooms_visited_count": 2,
                "doors_discovered": 4,
                "items_collected": ["space_jump"],
                "steps_failed": 0,
                "wall_s": 50.0,
            }
            for sid in seed_ids
        ],
    }


def test_compare_reports_detects_all_config_and_seed_mismatches() -> None:
    base = _sample_report_dict()
    same = _sample_report_dict()
    ok_diff = bench.compare_reports(same, base)
    assert ok_diff["comparable"] is True
    assert ok_diff["config_mismatches"] == []
    assert ok_diff["matched_seeds"] == ["seed_1", "seed_2"]

    cases = [
        ("steps", {"steps": 60}),
        ("timeout", {"timeout": 300.0}),
        ("width", {"width": 224}),
        ("jobs_per_seed", {"jobs_per_seed": 8}),
        ("use_reactive", {"use_reactive": False}),
        ("seeds", {"seed_ids": ("seed_1", "seed_3")}),
    ]
    for label, override in cases:
        cur = _sample_report_dict(**override)
        diff = bench.compare_reports(cur, base)
        assert diff["comparable"] is False, f"Expected mismatch for {label}"
        assert any(label in m for m in diff["config_mismatches"]), (
            f"Expected {label!r} in {diff['config_mismatches']}"
        )


def test_format_scoreboard_displays_outcomes_timing_and_mismatch_warning(tmp_path: Path) -> None:
    t1 = _make_target(tmp_path, "seed_1", 1)
    t2 = _make_target(tmp_path, "seed_2", 2)
    r1 = bench._build_seed_result_from_report(
        t1,
        {
            "steps_executed": 8,
            "rooms_visited_int": [0x91F8, 0xA447],
            "doors_discovered": 2,
            "items_collected": [{"room_id": 0xA447, "node_id": 2, "item": "space_jump"}],
            "stopped_reason": "max_steps_reached",
            "steps": [
                {"step_index": 1, "action_kind": "cross_door", "room_id": 0x91F8, "to_node": 4, "dst_room_id": 0xA447, "dst_node": 1, "success": True, "detail": "ok"},
            ],
        },
        steps_requested=8,
        wall_s=40.0,
    )
    r2 = bench._empty_seed_result(
        t2,
        status="timeout",
        steps_requested=8,
        wall_s=180.0,
        stopped_reason="timeout_180s",
        error="Timed out",
    )
    totals = bench.compute_totals([r1, r2], batch_wall_s=180.5)
    report = bench.BenchmarkReport(
        timestamp_utc="2026-12-12T20:00:00+00:00",
        config={"steps": 8, "timeout": 180.0, "width": 160, "jobs_per_seed": 5, "use_reactive": True},
        seeds=[r1, r2],
        totals=totals,
    )
    diff = bench.compare_reports(report.to_dict(), _sample_report_dict(steps=20))
    table = bench.format_scoreboard(report, comparison=diff, baseline_label="v3_hybrid.json")

    assert "completed_horizon=1" in table
    assert "budget_stop=0" in table
    assert "exhausted_frontier=0" in table
    assert "hard_timeout=1" in table
    assert "batch_wall_s=180.50s" in table
    assert "sum_wall_s=220.00s" in table
    assert "traversed_exits=1" in table
    assert "NON-COMPARABLE CONFIG" in table
    assert "steps: current=8 vs baseline=20" in table


# ---------------------------------------------------------------------------
# 5. Monotonic beam deadlines (no pool launch on expired deadline + mid-search stop)
# ---------------------------------------------------------------------------


def _dummy_spec(**kw: Any) -> beam.BeamSpec:
    base = dict(
        room=0x91F8,
        guide=((100, 100), (300, 100)),
        chords=("R",),
        goal_x=(280, 320),
        goal_y=(80, 120),
        chunk=3,
        max_frames=30,
        extra_frames=12,
    )
    return beam.BeamSpec(**(base | kw))


def test_beam_search_expired_deadline_exits_without_launching_pool(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _fail_pool(*_a: Any, **_kw: Any) -> Any:
        raise AssertionError("get_pool must not be called when deadline is already expired")

    monkeypatch.setattr(beam, "get_pool", _fail_pool)
    logs: list[str] = []
    hits = beam.beam_search(
        b"dummy_state",
        _dummy_spec(),
        log=logs.append,
        deadline=time.monotonic() - 1.0,
    )
    assert hits == []
    assert any("deadline" in line for line in logs)


def test_beam_search_mid_search_deadline_returns_hits_found_and_cleans_up(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    closed = {"pool": False}
    now = {"t": 100.0}

    class _FakePool:
        def apply(self, _fn: Any, _args: Any) -> dict[str, Any]:
            return {"x": 100.0, "y": 100.0, "vdir": 0, "yspd": 0.0, "pose": 1, "E": 99}

        def map(self, _fn: Any, batch: list[Any], chunksize: int = 1) -> list[Any]:
            del chunksize
            # Advance clock past deadline during first depth expansion!
            now["t"] = 200.0
            feat = {"x": 290.0, "y": 100.0, "E": 99, "spd": 2.0}
            return [(0, b"blob1", 99, [(0, 2, 99, feat)], []) for _ in batch]

        def close(self) -> None:
            closed["pool"] = True

        def join(self) -> None:
            pass

    monkeypatch.setattr(beam.time, "monotonic", lambda: now["t"])
    monkeypatch.setattr(beam, "get_pool", lambda *_a, **_kw: (_FakePool(), True))
    monkeypatch.setattr("super_metroid.dev.common.state_backend", lambda _b: "lsnes")
    monkeypatch.setattr("super_metroid.dev.common.rollout_jobs", lambda _b, _j: 1)

    logs: list[str] = []
    hits = beam.beam_search(
        b"dummy_state",
        _dummy_spec(),
        log=logs.append,
        deadline=150.0,
    )
    assert len(hits) == 1
    assert hits[0].frames == 2
    assert closed["pool"] is True
    assert any("deadline" in line for line in logs)


def test_sweep_drops_and_clear_room_expired_deadline_avoid_pool(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _fail_pool(*_a: Any, **_kw: Any) -> Any:
        raise AssertionError("get_pool must not be called when deadline is already expired")

    monkeypatch.setattr(beam, "get_pool", _fail_pool)
    fake_session = SimpleNamespace(env=SimpleNamespace(em=SimpleNamespace(get_state=lambda: b"s")), state="st")

    with pytest.raises(TimeoutError, match="deadline"):
        beam.sweep_drops(
            fake_session,
            label="test_sweep",
            exit_x=100,
            deadline=time.monotonic() - 1.0,
        )

    clear_spec = beam.ClearSpec(room=0x91F8, targets=(0x1234,), exit_x=100)
    with pytest.raises(TimeoutError, match="deadline"):
        beam.clear_room(
            fake_session,
            clear_spec,
            label="test_clear",
            deadline=time.monotonic() - 1.0,
        )


# ---------------------------------------------------------------------------
# 6. Fix D: Climbing false-stall guard, batched pool.map IPC, raw-buffer expand
# ---------------------------------------------------------------------------


def test_beam_search_climbing_footing_progress_resets_stall_count(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _run_case(*, climbing: bool, keep_climbing: bool) -> tuple[list[beam.BeamHit], list[str], list[int], int]:
        depth_counter = {"d": 0}
        chunksizes: list[int] = []

        class _FakePool:
            def apply(self, _fn: Any, _args: Any) -> dict[str, Any]:
                return {"x": 100.0, "y": 900.0, "vdir": 0, "yspd": 0.0, "pose": 1, "E": 99}

            def map(self, _fn: Any, batch: list[Any], chunksize: int = 1) -> list[Any]:
                depth_counter["d"] += 1
                d = depth_counter["d"]
                chunksizes.append(chunksize)
                # Depth 1 spikes score to 500.0 (simulating fake overhead `along` projection),
                # then all later depths stay at 120.0 (< 500 + 16).
                if d == 1:
                    score = 500.0
                    fy = 900
                else:
                    score = 120.0
                    # Climb by 16 px every 2 depths when keep_climbing is True.
                    fy = 900 - 16 * (d // 2) if keep_climbing else 900

                results = []
                for job in batch:
                    idx_in_batch = job[0]
                    if d == 8 and idx_in_batch == 0:
                        feat = {"x": 290.0, "y": float(fy), "E": 99, "spd": 2.0}
                        results.append((idx_in_batch, f"b{d}_{idx_in_batch}".encode(), 99, [(0, 2, 99, feat)], []))
                    else:
                        # Emit 16 distinct cells on depth 1 to exercise batched chunksize on depth 2.
                        n_children = 16 if d == 1 else 1
                        cands = []
                        for k in range(n_children):
                            stance = beam.Footing(100 + k * 24, fy, False, fy, 0, False, False, fy)
                            key = (
                                (100 + k * 24) // 3,
                                fy // 3,
                                1,
                                0,
                                0,
                                0,
                                0,
                                99,
                                None,
                                None,
                                fy // 16,
                                False,
                            )
                            cands.append((score - 0.1 * k, key, 0, stance, 0))
                        results.append((idx_in_batch, f"b{d}_{idx_in_batch}".encode(), 99, [], cands))
                return results

            def close(self) -> None:
                pass

            def join(self) -> None:
                pass

        monkeypatch.setattr(beam, "get_pool", lambda *_a, **_kw: (_FakePool(), True))
        monkeypatch.setattr("super_metroid.dev.common.state_backend", lambda _b: "lsnes")
        monkeypatch.setattr("super_metroid.dev.common.rollout_jobs", lambda _b, _j: 2)

        spec = _dummy_spec(
            guide=((100, 900), (100, 700)),
            width=16,
            max_frames=36,
            extra_frames=3,
            stall_depths=3,
            max_drop=32 if climbing else 0,
            footing_quota=0.3 if climbing else 0.0,
        )
        logs: list[str] = []
        hits = beam.beam_search(b"dummy_state", spec, log=logs.append)
        return hits, logs, chunksizes, depth_counter["d"]

    # Active climb: footing.y improves by >= 16 every 2 depths -> stall_count resets, finds hit at depth 8!
    hits, logs, chunksizes, depths = _run_case(climbing=True, keep_climbing=True)
    assert len(hits) == 1
    assert depths >= 8
    assert not any("stalled" in line for line in logs)
    # Depth 2 has batch size 16 and jobs=2 -> chunksize = max(1, 16 // (2 * 2)) = 4.
    assert chunksizes[0] == 1
    assert chunksizes[1] == 4

    # Flat climb (no footing.y progress and no score progress) -> still stalls after stall_depths=3.
    hits_flat, logs_flat, _cs_flat, depths_flat = _run_case(climbing=True, keep_climbing=False)
    assert hits_flat == []
    assert depths_flat == 4
    assert any("stalled" in line for line in logs_flat)

    # Non-climbing spec with the same fake score spike -> stalls after stall_depths=3.
    hits_nc, logs_nc, _cs_nc, depths_nc = _run_case(climbing=False, keep_climbing=True)
    assert hits_nc == []
    assert depths_nc == 4
    assert any("stalled" in line for line in logs_nc)


def test_beam_expand_raw_step_matches_dict_step_for_climbing_and_goals(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _make_words(
        *,
        x: int = 100,
        xsub: int = 0,
        y: int = 900,
        ysub: int = 0,
        gs: int = 8,
        room: int = 0xA7DE,
        E: int = 99,
        pose: int = 1,
        vdir: int = 0,
        mx: int = 0,
        items: int = 0,
        beams: int = 0,
        max_missiles: int = 0,
        max_energy: int = 99,
        max_power_bombs: int = 0,
        spd_i: int = 0,
        vy: int = 0,
        yspd_sub: int = 0,
        max_supers: int = 0,
        max_reserve: int = 0,
    ) -> np.ndarray:
        w = np.zeros(len(beam._FEAT_ADDRS), dtype=np.uint16)
        w[0], w[1], w[2], w[3] = x, xsub, y, ysub
        w[4], w[5], w[6], w[7] = gs, room, E, pose
        w[8], w[9] = vdir, mx
        w[10], w[11], w[12], w[13], w[14] = items, beams, max_missiles, max_energy, max_power_bombs
        w[15] = spd_i
        w[19] = vy & 0xFFFF
        w[20] = yspd_sub
        w[21], w[22] = max_supers, max_reserve
        return w

    # 1. Verify _is_goal_words matches is_goal across all goal types & subpixel boundaries.
    goal_cases = [
        ("region", 0, False, _make_words(x=290, xsub=0, y=100, room=0xA7DE, gs=8)),
        ("region", 0, False, _make_words(x=320, xsub=1, y=100, room=0xA7DE, gs=8)),  # 320 + 1/65536 > 320!
        ("region", 0, True, _make_words(x=290, y=100, room=0xA7DE, gs=8, vdir=2, vy=1)),
        ("region", 0, True, _make_words(x=290, y=100, room=0xA7DE, gs=8, vdir=0, vy=0, yspd_sub=1)),
        ("door", 0, False, _make_words(x=290, y=100, room=0xA7DE, gs=9)),
        ("door", 0, False, _make_words(x=290, y=100, room=0xA7DE, gs=11)),
        ("door", 0, False, _make_words(x=290, y=100, room=0xA7DE, gs=8)),
        ("item", 0x0004, False, _make_words(room=0xA7DE, items=0x0005)),
        ("item", 0, False, _make_words(room=0xA7DE, items=1)),
        ("power_bombs", 5, False, _make_words(room=0xA7DE, max_power_bombs=5)),
        ("beam", 0x0001, False, _make_words(room=0xA7DE, beams=0x1001)),
        ("missiles", 20, False, _make_words(room=0xA7DE, max_missiles=20)),
        ("supers", 5, False, _make_words(room=0xA7DE, max_supers=5)),
        ("energy", 199, False, _make_words(room=0xA7DE, max_energy=199)),
        ("reserve", 100, False, _make_words(room=0xA7DE, max_reserve=100)),
        ("pickup", 0, False, _make_words(room=0xA7DE)),
    ]
    for goal, goal_items, grounded, w in goal_cases:
        sp = _dummy_spec(
            room=0xA7DE,
            goal=goal,
            goal_items=goal_items,
            goal_grounded=grounded,
            goal_words=((0x09C2, 1, 99),) if goal == "pickup" else (),
        )
        feat = beam._features_from_words(w)
        assert beam._is_goal_words(sp, w) == beam.is_goal(sp, feat), f"mismatch for {goal}"
        assert beam._is_goal_words(sp, memoryview(w)) == beam.is_goal(sp, feat), f"mv mismatch for {goal}"

    # 2. Verify _expand with step_read_u16 produces identical results to dict-stepping _features.
    # Four chords mapped by button mask:
    #   L     -> climbs with wall kick then lands higher (survives chunk=4 -> candidate)
    #   R     -> falls below max_drop on frame 1 (rejected)
    #   A     -> takes damage on frame 1 with no_damage=True (rejected)
    #   L+A   -> hits goal on intermediate frame 2 (hit=2)
    chords = ("L", "R", "A", "L+A")
    m_l, m_r, m_a, m_la = (beam._row_mask(beam.chord(c)) for c in chords)
    scripts = {
        m_l: [
            _make_words(x=100, y=880, pose=25, vdir=1, vy=-3),
            _make_words(x=104, y=860, pose=0x83, vdir=1, vy=-2),
            _make_words(x=108, y=840, pose=0x83, vdir=1, vy=-1),
            _make_words(x=112, y=845, pose=1, vdir=0, vy=0, spd_i=2),
        ],
        m_r: [
            _make_words(x=105, y=910, pose=25, vdir=2, vy=2),
            _make_words(x=105, y=950, pose=25, vdir=2, vy=3),  # drop 50 > max_drop=32
            _make_words(x=105, y=900, pose=1, vdir=0, vy=0),
            _make_words(x=105, y=900, pose=1, vdir=0, vy=0),
        ],
        m_a: [
            _make_words(x=100, y=890, E=95, pose=25, vdir=1, vy=-1),  # damage!
            _make_words(x=100, y=880, E=99, pose=1, vdir=0, vy=0),
            _make_words(x=100, y=870, E=99, pose=1, vdir=0, vy=0),
            _make_words(x=100, y=860, E=99, pose=1, vdir=0, vy=0),
        ],
        m_la: [
            _make_words(x=200, y=880, pose=25, vdir=1, vy=-2),
            _make_words(x=295, y=860, pose=25, vdir=1, vy=-1, spd_i=3),  # in goal box!
            _make_words(x=310, y=850, pose=1, vdir=0, vy=0),
            _make_words(x=310, y=850, pose=1, vdir=0, vy=0),
        ],
    }

    def _write_wram(wram: bytearray, w: np.ndarray) -> None:
        for addr, val in zip(beam._FEAT_ADDRS, w):
            iv = int(val)
            wram[int(addr)] = iv & 0xFF
            wram[int(addr) + 1] = (iv >> 8) & 0xFF

    entry_w = _make_words(x=100, y=900, E=99, pose=1, vdir=0, vy=0)

    def _run_expand(*, with_step_read_u16: bool) -> tuple[Any, ...]:
        wram = bytearray(0x20000)
        _write_wram(wram, entry_w)
        step_idx = {"n": 0, "mask": 0}

        def _advance(mask: int) -> np.ndarray:
            w = scripts[mask][step_idx["n"]]
            step_idx["n"] += 1
            _write_wram(wram, w)
            return w

        class _BaseEm:
            def set_state(self, _blob: bytes) -> None:
                step_idx["n"] = 0
                _write_wram(wram, entry_w)

            def set_button_mask(self, action: np.ndarray, _p: int) -> None:
                step_idx["mask"] = beam._row_mask(action)

            def step(self) -> None:
                _advance(step_idx["mask"])

        class _FastEm(_BaseEm):
            def step_read_u16(self, mask: int, _addrs_ptr: int, _n: int, out_ptr: int) -> None:
                w = _advance(mask)
                ctypes.memmove(out_ptr, w.ctypes.data, w.nbytes)

        em = _FastEm() if with_step_read_u16 else _BaseEm()
        env = SimpleNamespace(em=em, wram=wram)
        spec = _dummy_spec(
            room=0xA7DE,
            guide=((100, 900), (100, 800), (300, 800)),
            chords=chords,
            goal_x=(280, 320),
            goal_y=(840, 880),
            chunk=4,
            no_damage=True,
            max_drop=32,
            miss_cost=60.0,
        )
        ctx = beam._build_beam_ctx(spec)
        monkeypatch.setattr(beam, "_WORKER", {"env": env, **ctx})
        job = (0, b"entry", None, beam.start_footing(beam._features_from_words(entry_w)), 0, (None, 0, None), None)
        return beam._expand(job)

    raw_res = _run_expand(with_step_read_u16=True)
    dict_res = _run_expand(with_step_read_u16=False)
    assert raw_res == dict_res
    # Confirm expected semantics: chord 3 (L+A) hit on frame 2, chord 0 (L) survived as candidate,
    # chords 1 (R, fell) and 2 (A, damaged) were both rejected.
    _, _, energy0, hits, cands = raw_res
    assert energy0 == 99
    assert [(idx, hit, e) for idx, hit, e, _f in hits] == [(3, 2, 99)]
    assert [c[-1] for c in cands] == [0]
    assert cands[0][3].y == 845 and cands[0][3].misses == 0


# ---------------------------------------------------------------------------
# 7. Discovery bench: seed sets, failure mining, live/cost totals & CLI flags
# ---------------------------------------------------------------------------


def test_aggregate_failures_by_mechanic_with_diagnostics_and_legacy_fallback(
    tmp_path: Path,
) -> None:
    # Seed 1: modern structured failure_diagnostic entries (one recovered, one unrecoverable).
    s1_payload = {
        "seed_id": "seed_1",
        "steps_executed": 4,
        "stopped_reason": "max_steps_reached",
        "steps": [
            {
                "step_index": 1,
                "action_kind": "intra_door",
                "room_id": 0xB510,
                "room_name": "Spring Ball Maze",
                "from_node": 1,
                "to_node": 2,
                "success": False,
                "detail": "walljump_failed",
                "search_wall_s": 12.5,
                "recovery_attempts": 1,
                "recovery_succeeded": True,
                "failure_diagnostic": {
                    "room_id": 0xB510,
                    "room_name": "Spring Ball Maze",
                    "from_node": 1,
                    "to_node": 2,
                    "failure_class": "walljump_failed",
                    "search_wall_s": 12.5,
                    "recovery_attempted": True,
                    "recovery_succeeded": True,
                    "detail": "walljump_failed",
                },
            },
            {
                "step_index": 2,
                "action_kind": "intra_door",
                "room_id": 0x9E11,
                "room_name": "Mission Impossible",
                "from_node": 3,
                "to_node": 2,
                "success": False,
                "detail": "leg_0_no_hit",
                "search_wall_s": 80.0,
                "recovery_attempts": 1,
                "recovery_succeeded": False,
                "failure_diagnostic": {
                    "room_id": 0x9E11,
                    "room_name": "Mission Impossible",
                    "from_node": 3,
                    "to_node": 2,
                    "failure_class": "beam_search_no_hit",
                    "search_wall_s": 80.0,
                    "recovery_attempted": True,
                    "recovery_succeeded": False,
                    "detail": "leg_0_no_hit",
                },
            },
        ],
    }

    # Seed 2: legacy progress format (no failure_diagnostic, no search_wall_s; uses detail/reactive_stop/wall_s).
    s2_payload = {
        "seed_id": "seed_2",
        "steps_executed": 3,
        "stopped_reason": "time_budget_reached",
        "steps": [
            {
                "step_index": 1,
                "action_kind": "intra_door",
                "room_id": 0xB510,
                "room_name": "Spring Ball Maze",
                "from_node": 1,
                "to_node": 2,
                "success": False,
                "detail": "leg_0_no_hit",
                "reactive_stop": "stalled",
                "nav_tier": "reactive",
                "wall_s": 150.0,
            },
            {
                "step_index": 2,
                "action_kind": "intra_item",
                "room_id": 0xD5A7,
                "room_name": "Aqueduct",
                "from_node": 5,
                "to_node": 7,
                "success": False,
                "detail": "no_grid_path",
                "wall_s": 0.05,
            },
            {
                "step_index": 3,
                "action_kind": "intra_door",
                "room_id": 0x91F8,
                "room_name": "Landing Site",
                "from_node": 1,
                "to_node": 2,
                "success": False,
                "interrupted": True,
                "detail": "interrupted",
                "wall_s": 2.0,
            },
        ],
    }

    ranked = bench.aggregate_failures_by_mechanic([s1_payload, s2_payload])
    # beam_search_no_hit blocks 2 seeds (P0), ranked #1 ahead of single-seed mechanics!
    assert ranked[0]["mechanic"] == "beam_search_no_hit"
    assert ranked[0]["priority"] == "P0"
    assert ranked[0]["seeds_blocked"] == 2
    assert ranked[0]["seed_ids"] == ["seed_1", "seed_2"]
    assert ranked[0]["occurrences"] == 2
    assert ranked[0]["unrecoverable_count"] == 2
    assert ranked[0]["total_search_wall_s"] == pytest.approx(230.0)
    assert ranked[0]["reactive_stops"] == {"stalled": 1}
    assert ranked[0]["nav_tiers"] == {"reactive": 1}

    by_mech = {item["mechanic"]: item for item in ranked}
    assert by_mech["walljump_failed"]["recovery_attempts"] == 1
    assert by_mech["walljump_failed"]["recovery_succeeded"] == 1
    assert by_mech["walljump_failed"]["recovery_rate"] == pytest.approx(1.0)
    assert by_mech["walljump_failed"]["unrecoverable_count"] == 0
    assert by_mech["walljump_failed"]["priority"] == "P2"
    assert by_mech["no_grid_path"]["priority"] == "P1"
    assert by_mech["no_grid_path"]["seeds_blocked"] == 1

    # Interrupted step must NOT appear in failure mining.
    assert "interrupted" not in by_mech

    # Also works directly on SeedBenchResult objects built via _build_seed_result_from_report!
    r1 = bench._build_seed_result_from_report(
        _make_target(tmp_path, "seed_1", 1), s1_payload, steps_requested=4, wall_s=95.0
    )
    r2 = bench._build_seed_result_from_report(
        _make_target(tmp_path, "seed_2", 2), s2_payload, steps_requested=3, wall_s=155.0
    )
    ranked_res = bench.aggregate_failures_by_mechanic([r1, r2])
    assert [x["mechanic"] for x in ranked_res] == [x["mechanic"] for x in ranked]

    table = bench.format_failure_mining_table(ranked_res)
    assert "beam_search_no_hit" in table
    assert "P0" in table
    assert "230.0s" in table


def test_compute_totals_surfaces_live_and_execution_cost_metrics(tmp_path: Path) -> None:
    t1 = _make_target(tmp_path, "seed_1", 1)
    t2 = _make_target(tmp_path, "seed_2", 2)

    p1 = {
        "steps_executed": 2,
        "total_frames": 600,
        "stopped_reason": "max_steps_reached",
        "live_mode": True,
        "execution_summary": {
            "controller_wall_s": 5.0,
            "search_wall_s": 0.0,
            "simulated_frames": 0,
            "state_restores": 0,
            "committed_frames": 600,
            "realtime_ratio": 2.0,
            "max_frame_stall_ms": 8.5,
            "recovery_attempts": 1,
            "recovery_succeeded": 1,
            "unrecoverable_failures": 0,
            "live_compliant": True,
        },
        "steps": [
            {"step_index": 1, "action_kind": "intra_door", "room_id": 0x91F8, "success": True, "frames": 300, "detail": "ok"},
            {"step_index": 2, "action_kind": "intra_door", "room_id": 0x92FD, "success": True, "frames": 300, "detail": "ok"},
        ],
    }
    p2 = {
        "steps_executed": 2,
        "total_frames": 300,
        "stopped_reason": "time_budget_reached",
        "live_mode": True,
        "execution_summary": {
            "controller_wall_s": 3.0,
            "search_wall_s": 12.0,
            "simulated_frames": 5000,
            "state_restores": 2,
            "committed_frames": 300,
            "realtime_ratio": 0.3333,
            "max_frame_stall_ms": 42.0,
            "recovery_attempts": 2,
            "recovery_succeeded": 0,
            "unrecoverable_failures": 1,
            "live_compliant": False,
        },
        "steps": [
            {"step_index": 1, "action_kind": "intra_door", "room_id": 0x91F8, "success": True, "frames": 300, "detail": "ok"},
            {"step_index": 2, "action_kind": "intra_door", "room_id": 0x92FD, "success": False, "frames": 0, "detail": "leg_0_no_hit"},
        ],
    }

    r1 = bench._build_seed_result_from_report(t1, p1, steps_requested=2, wall_s=5.0)
    r2 = bench._build_seed_result_from_report(t2, p2, steps_requested=2, wall_s=15.0)
    totals = bench.compute_totals([r1, r2], batch_wall_s=15.5)

    assert totals["controller_wall_s"] == pytest.approx(8.0)
    assert totals["search_wall_s"] == pytest.approx(12.0)
    assert totals["state_restores"] == 2
    assert totals["committed_frames"] == 900
    # 900 frames / 60 fps = 15.0s gameplay over 20.0s total exec wall = 0.75x
    assert totals["realtime_ratio"] == pytest.approx(0.75)
    assert totals["recovery_attempts"] == 3
    assert totals["recovery_succeeded"] == 1
    assert totals["unrecoverable_failures"] == 1
    assert totals["live_compliant_seeds"] == 1

    report = bench.BenchmarkReport(
        timestamp_utc="2026-12-21T00:00:00+00:00",
        config={"steps": 2, "seed_set": "discovery", "live_mode": True},
        seeds=[r1, r2],
        totals=totals,
        seed_set="discovery",
    )
    out = report.to_dict()
    assert out["seed_set"] == "discovery"
    board = bench.format_scoreboard(report)
    assert "Seed set: discovery" in board
    assert "Live/exec costs:" in board
    assert "live_compliant=1/2" in board
    assert "Failure mining by mechanic:" in board


def test_cli_flags_seed_set_live_and_spoiler_dir_passthrough(tmp_path: Path) -> None:
    parser = bench.build_parser()
    args = parser.parse_args(
        ["--seeds", "1-2", "--seed-set", "holdout", "--live", "--spoiler-dir", str(tmp_path)]
    )
    assert args.seed_set == "holdout"
    assert args.live is True
    assert args.spoiler_dir == tmp_path

    # Verify child subprocess receives --live ONLY when live_mode=True, and --spoiler when spoiler_dir resolves.
    seed_dir = tmp_path / "seed_1"
    seed_dir.mkdir()
    rom = seed_dir / "seed_1.sfc"
    rom.write_bytes(b"\x00" * 16)
    spoiler_file = seed_dir / "spoiler.json"
    spoiler_file.write_text("{}", encoding="utf-8")
    target = bench.SeedTarget(seed_id="seed_1", idx=1, rom_path=rom, spoiler_path=spoiler_file)

    captured_args_file = tmp_path / "captured_args.json"
    script = f"""
import json, sys
from pathlib import Path
Path({str(captured_args_file)!r}).write_text(json.dumps(sys.argv[1:]), encoding="utf-8")
print(json.dumps({{
    "steps_executed": 1,
    "total_frames": 60,
    "rooms_visited_int": [0x91F8],
    "doors_discovered": 0,
    "items_collected": [],
    "bosses_defeated": [],
    "stopped_reason": "max_steps_reached",
    "live_mode": "--live" in sys.argv,
    "steps": [{{"step_index": 1, "action_kind": "intra_door", "room_id": 0x91F8, "success": True, "frames": 60, "detail": "ok"}}],
}}))
"""
    fake_py = _write_fake_python_wrapper(tmp_path, script, "fake_cli_echo.py")

    # 1. Default (live_mode=False, spoiler_dir=None): neither --live nor --spoiler passed.
    res_off, _ = bench.run_seed_subprocess(
        target, steps=1, timeout=5.0, python_executable=str(fake_py)
    )
    argv_off = json.loads(captured_args_file.read_text(encoding="utf-8"))
    assert "--live" not in argv_off
    assert "--spoiler" not in argv_off
    assert res_off.live_mode is False

    # 2. With live_mode=True and spoiler_dir=tmp_path: both --live and --spoiler passed!
    res_on, _ = bench.run_seed_subprocess(
        target,
        steps=1,
        timeout=5.0,
        python_executable=str(fake_py),
        live_mode=True,
        spoiler_dir=tmp_path,
    )
    argv_on = json.loads(captured_args_file.read_text(encoding="utf-8"))
    assert "--live" in argv_on
    assert "--spoiler" in argv_on
    assert argv_on[argv_on.index("--spoiler") + 1] == str(spoiler_file.resolve())
    assert res_on.live_mode is True
