"""Tests for TAS room breakdown, guide extraction, and reusable movement primitives."""

from __future__ import annotations

import pytest

from super_metroid.paths import TAS_SLICE_DIR
from super_metroid.tas.breakdown import (
    breakdown_slice,
    guide_from_slice,
    resolve_slice_path,
)


def test_breakdown_hj_boots_slice():
    path = TAS_SLICE_DIR / "hijump_4010M" / "A9E5.json"
    if not path.exists():
        pytest.skip("hijump_4010M slice not present")
    bd = breakdown_slice(path)
    assert bd.room == 0xA9E5
    assert bd.box_frames == 399
    assert bd.move_frames < 200
    assert "item_box" in bd.techniques
    assert "down_shot" in bd.techniques
    assert any(ph.kind == "item_box" and ph.frames == 399 for ph in bd.phases)
    summary = bd.format_summary()
    assert "0xA9E5" in summary
    assert "item_box" in summary


def test_breakdown_business_center_moonfall():
    path = TAS_SLICE_DIR / "warehouse_exit_4010M" / "A7DE.json"
    if not path.exists():
        pytest.skip("warehouse_exit_4010M slice not present")
    bd = breakdown_slice(path)
    assert bd.room == 0xA7DE
    assert bd.elevator_frames > 400
    assert "moonfall" in bd.techniques
    # Guide skipping elevator starts near the elevator stop (~y=680), not at y=0.
    guide = guide_from_slice(path, step_px=40.0)
    assert len(guide) >= 5
    assert guide[0][1] >= 650
    assert guide[-1][1] >= 1390


def test_breakdown_hijump_return_two_boxes():
    path = TAS_SLICE_DIR / "hijump_back_4010M" / "AA41.json"
    if not path.exists():
        pytest.skip("hijump_back_4010M slice not present")
    bd = breakdown_slice(path)
    assert bd.room == 0xAA41
    boxes = [ph for ph in bd.phases if ph.kind == "item_box"]
    assert len(boxes) == 2
    assert "wall_kick" in bd.techniques
    assert "morph_roll" in bd.techniques


def test_guide_from_slice_skips_boxes():
    path = TAS_SLICE_DIR / "hijump_4010M" / "A9E5.json"
    if not path.exists():
        pytest.skip("hijump_4010M slice not present")
    g_in = guide_from_slice(path, start=0, end=78, step_px=32.0)
    g_out = guide_from_slice(path, start=477, step_px=32.0)
    assert g_in[0][0] > 180 and g_in[-1][0] < 90
    assert g_out[0][0] < 90 and g_out[-1][0] > 200


def test_resolve_slice_path_relative():
    path = TAS_SLICE_DIR / "hijump_4010M" / "A9E5.json"
    if not path.exists():
        pytest.skip("hijump_4010M slice not present")
    assert resolve_slice_path("hijump_4010M/A9E5") == path
    assert resolve_slice_path("hijump_4010M/A9E5.json") == path
