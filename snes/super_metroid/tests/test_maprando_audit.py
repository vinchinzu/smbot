"""Unit and banked-tape tests for the T2 Map Rando resource audit."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from super_metroid.maprando.audit import (
    TapeResourceAudit,
    audit_steps,
    audit_tape_or_progress,
    main as audit_main,
)
from super_metroid.maprando.logic import RoomLogicIndex
from super_metroid.paths import GAME_DIR

_BENCH_DIR = GAME_DIR / "recordings" / "maprando_bench"
_BANKED_TAPES = [
    (_BENCH_DIR / f"seed{i}_guided" / f"seed{i}_clean.npz")
    for i in range(1, 6)
]


def test_audit_steps_detects_damage_passed_tank_and_refills() -> None:
    logic = RoomLogicIndex.load_default()
    # Big Pink (0x9D19): n10 -> n8 crosses without taking reachable ETank at n11.
    steps = [
        {
            "step_index": 1,
            "room_id": 0x9D19,
            "room_name": "Big Pink",
            "from_node": 10,
            "to_node": 8,
            "action_kind": "intra_door",
            "success": True,
            "frames": 180,
            "energy_before": 45,
            "energy_after": 30,
            "missiles_before": 5,
            "missiles_after": 5,
            "detail": "ok",
        },
        {
            "step_index": 2,
            "room_id": 0x91F8,
            "room_name": "Landing Site",
            "from_node": 1,
            "to_node": 5,
            "action_kind": "intra_refill",
            "success": True,
            "frames": 240,
            "energy_before": 30,
            "energy_after": 99,
            "detail": "ok",
        },
    ]
    audit = audit_steps(
        steps,
        source_path="<synthetic>",
        logic=logic,
        item_locations={(0x9D19, 11): "ETank"},
    )
    assert isinstance(audit, TapeResourceAudit)
    assert audit.total_steps == 2
    assert audit.successful_steps == 2
    assert audit.steps_below_50e == 2
    assert audit.damaged_crossings == 1
    assert audit.total_actual_damage == 15
    assert audit.zero_predicted_damaged_crossings == 1
    assert audit.refill_steps == 1
    assert audit.refill_successes == 1
    assert len(audit.tanks_passed) == 1
    assert audit.tanks_passed[0].room_id == 0x9D19
    assert audit.tanks_passed[0].tank_node == 11
    assert audit.tanks_passed[0].item_name == "ETank"
    assert audit.edge_damage[0].losses == (15,)
    assert audit.edge_damage[0].p80_loss == 15.0
    summary_text = audit.format_summary()
    assert "Big Pink" in summary_text
    assert "ETank" in summary_text
    d = audit.to_dict()
    assert d["total_actual_damage"] == 15
    assert d["steps"][0]["missiles_before"] == 5


def test_audit_steps_does_not_flag_tank_taken_on_next_step() -> None:
    logic = RoomLogicIndex.load_default()
    steps = [
        {
            "step_index": 1,
            "room_id": 0x9D19,
            "room_name": "Big Pink",
            "from_node": 9,
            "to_node": 10,
            "action_kind": "intra_item",
            "success": True,
            "frames": 150,
            "energy_before": 66,
            "energy_after": 63,
            "item_collected": "Super",
            "detail": "ok",
        },
        {
            "step_index": 2,
            "room_id": 0x9D19,
            "room_name": "Big Pink",
            "from_node": 10,
            "to_node": 11,
            "action_kind": "intra_item",
            "success": True,
            "frames": 120,
            "energy_before": 63,
            "energy_after": 199,
            "item_collected": "ETank",
            "detail": "ok",
        },
    ]
    audit = audit_steps(
        steps,
        source_path="<synthetic>",
        logic=logic,
        item_locations={(0x9D19, 11): "ETank"},
    )
    assert audit.tanks_collected == 1
    assert all(ev.tank_node != 11 for ev in audit.tanks_passed)


@pytest.mark.parametrize(
    ("seed_idx", "tape_path"),
    [(i + 1, p) for i, p in enumerate(_BANKED_TAPES)],
    ids=[f"seed{i}" for i in range(1, 6)],
)
def test_audit_banked_guided_tape(seed_idx: int, tape_path: Path) -> None:
    if not tape_path.is_file():
        pytest.skip(f"Local banked tape not present: {tape_path}")
    audit = audit_tape_or_progress(tape_path)
    assert audit.total_steps > 50
    assert audit.successful_steps > 0
    assert audit.total_frames > 0
    assert audit.total_actual_damage > 0
    assert len(audit.steps) == audit.total_steps
    # Seed 4 specifically documents the Big Pink n10->n11 ETank walked past at 63 E.
    if seed_idx == 4:
        big_pink_hits = [
            t for t in audit.tanks_passed
            if t.room_id == 0x9D19 and t.tank_node == 11 and t.from_node == 10
        ]
        assert big_pink_hits, "Expected audit to catch Seed 4 Big Pink n10->n11 passed ETank"


def test_audit_cli_json_output(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    prog = tmp_path / "run_progress.json"
    prog.write_text(
        json.dumps(
            {
                "steps": [
                    {
                        "step_index": 1,
                        "room_id": 0x91F8,
                        "room_name": "Landing Site",
                        "from_node": 5,
                        "to_node": 1,
                        "action_kind": "intra_door",
                        "success": True,
                        "frames": 100,
                        "energy_before": 99,
                        "energy_after": 99,
                        "detail": "ok",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    rc = audit_main([str(prog), "--json"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["total_steps"] == 1
    assert out["total_actual_damage"] == 0
