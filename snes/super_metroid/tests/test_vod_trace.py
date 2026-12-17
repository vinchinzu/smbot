"""Unit tests for VOD path tracer, focus-room finder, and pose/button classifier."""

from __future__ import annotations

import json

import numpy as np
import pytest
import torch

from super_metroid.review.vod_model import (
    CROP_SIZE,
    LOC_H,
    LOC_W,
    POSE_CLASSES,
    POSE_TO_IDX,
    SNES12_NAMES,
    PoseButtonNet,
    SamusLocatorNet,
    estimate_button_offset,
    map_coarse_pose,
    shift_buttons,
)
from super_metroid.review.vod_trace import (
    VOD2_SPLITS_JSON,
    _diagnose_differences,
    _export_beam_guide,
    _path_distance,
    _spatial_divergence,
    _trim_active_gameplay,
    find_focus_rooms,
    load_vod_source,
)


def test_sparse_room_alignment_preserves_route_branches(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr("super_metroid.review.vod_trace.YT_REF_DIR", tmp_path)
    root = tmp_path / "reference"
    video = root / "video" / "ref.mp4"
    video.parent.mkdir(parents=True)
    video.touch()
    rooms = [
        {"prkd_row": 1, "vod_enter_frame": 10, "vod_exit_frame": 30},
        {"prkd_row": None, "vod_enter_frame": 40, "vod_exit_frame": 60},
        {"prkd_row": 3, "vod_enter_frame": 70, "vod_exit_frame": 90},
    ]
    (root / "room_splits.json").write_text(json.dumps({"rooms": rooms}))
    (root / "vod_manifest.json").write_text(json.dumps({
        "video_rel": "video/ref.mp4", "game_box": [0, 0, 256, 224],
        "splits_rel": "room_splits.json", "room_alignment": "prkd_row",
    }))
    vod = load_vod_source("reference")
    assert vod.video_id == "reference"
    assert vod.room_window_frames(1) == (10, 30)
    assert vod.room_window_frames(3) == (70, 90)
    with pytest.raises(ValueError, match="row 2 has no aligned visit"):
        vod.room_window_frames(2)


def test_map_coarse_pose_covers_core_states() -> None:
    assert map_coarse_pose(0x01, 0x00) == POSE_TO_IDX["stand"]
    assert map_coarse_pose(0x09, 0x01) == POSE_TO_IDX["run"]
    assert map_coarse_pose(0x14, 0x02) == POSE_TO_IDX["jump"]
    assert map_coarse_pose(0x19, 0x03) == POSE_TO_IDX["spin_jump"]
    assert map_coarse_pose(0x83, 0x14) == POSE_TO_IDX["wall_jump"]
    assert map_coarse_pose(0x29, 0x06) == POSE_TO_IDX["fall"]
    assert map_coarse_pose(0x27, 0x05) == POSE_TO_IDX["crouch"]
    assert map_coarse_pose(0x1E, 0x04) == POSE_TO_IDX["morph_ball"]
    assert map_coarse_pose(0xC9, 0x1A) == POSE_TO_IDX["speed_spark"]
    assert map_coarse_pose(0x09, 0x01, speed_counter=0x0400) == POSE_TO_IDX["speed_spark"]
    assert map_coarse_pose(0x25, 0x0E) == POSE_TO_IDX["turn"]
    assert map_coarse_pose(0x89, 0x15) == POSE_TO_IDX["knockback"]


def test_model_forward_shapes() -> None:
    loc = SamusLocatorNet().eval()
    x_loc = torch.rand(2, 9, LOC_H, LOC_W)
    hm, xy, vis = loc(x_loc)
    assert hm.shape == (2, 1, 24, 32)
    assert xy.shape == (2, 2)
    assert vis.shape == (2,)
    assert torch.all((xy >= 0.0) & (xy <= 1.0))

    pb = PoseButtonNet(n_fine=49).eval()
    tight = torch.rand(2, 15, CROP_SIZE, CROP_SIZE)
    wide = torch.rand(2, 15, CROP_SIZE, CROP_SIZE)
    out = pb(tight, wide)
    assert out["pose_coarse"].shape == (2, len(POSE_CLASSES))
    assert out["pose_fine"].shape == (2, 49)
    assert out["facing"].shape == (2, 2)
    assert out["buttons"].shape == (2, len(SNES12_NAMES))
    assert out["vel_xy"].shape == (2, 2)


@pytest.mark.parametrize("true_lag", [-5, 0, 4])
def test_estimate_button_offset_recovers_lag(true_lag: int) -> None:
    rng = np.random.default_rng(123 + true_lag)
    n = 400
    # Create structured bursts for Left, Right, A (Jump), X (Shoot)
    base = np.zeros((n, 12), dtype=np.uint8)
    for t in range(0, n, 24):
        base[t : t + 10, 7] = 1
        base[t + 12 : t + 20, 6] = 1
        base[t + 3 : t + 8, 8] = 1
        if (t // 24) % 2 == 0:
            base[t + 1 : t + 3, 9] = 1

    # Overlay lags behind game by true_lag: overlay[t + true_lag] = base[t]
    overlay = shift_buttons(base, -true_lag)
    # Noisy visual probability predictions at true game time
    pred = np.clip(base.astype(np.float32) * 0.75 + rng.uniform(0.0, 0.25, size=base.shape), 0, 1)

    res = estimate_button_offset(pred, overlay, max_lag=10)
    assert res["best_lag"] == true_lag
    assert res["best_score"] > 0.7

    aligned = shift_buttons(overlay, res["best_lag"])
    # Interior frames match original ground truth exactly
    assert np.array_equal(aligned[10:-10], base[10:-10])


def test_path_metrics_and_beam_guide() -> None:
    ox = np.linspace(0.0, 200.0, 101, dtype=np.float32)
    oy = np.full_like(ox, 100.0)
    zx = np.linspace(0.0, 200.0, 51, dtype=np.float32)
    zy = np.full_like(zx, 160.0)

    assert _path_distance(ox, oy) == pytest.approx(200.0, abs=1e-3)
    div = _spatial_divergence(ox, oy, zx, zy)
    assert div["mean_px"] == pytest.approx(60.0, abs=1.0)
    assert len(div["hotspots"]) >= 1

    guide = _export_beam_guide(zx, zy, step_px=50.0)
    assert guide[0] == [0, 160]
    assert guide[-1] == [200, 160]
    assert 4 <= len(guide) <= 6

    tags = _diagnose_differences(
        100, 50, 300.0, 200.0, div,
        {"stand": 0.20, "knockback": 0.05, "speed_spark": 0.0},
        {"stand": 0.02, "knockback": 0.0, "speed_spark": 0.25},
    )
    assert "our_knockback_hits" in tags
    assert "excess_standing_idle" in tags
    assert "zeni_uses_speed_or_shinespark" in tags
    assert "different_route_geometry" in tags


def test_trim_active_gameplay_removes_black_fades() -> None:
    frames = np.zeros((60, 224, 256, 3), dtype=np.uint8)
    rng = np.random.default_rng(7)
    # Active gameplay frames 10..49 with textured playfield and bright HUD
    frames[10:50, 6:28, 12:180] = 180
    frames[10:50, 32:224, :] = rng.integers(30, 220, size=(40, 192, 256, 3), dtype=np.uint8)
    s, e = _trim_active_gameplay(frames)
    assert 10 <= s <= 13
    assert 47 <= e <= 50


def test_find_focus_rooms_when_local_refs_present() -> None:
    if not VOD2_SPLITS_JSON.is_file():
        pytest.skip("local yt_reference/dbDYK6db_uo not present")
    rep = find_focus_rooms(min_pct=0.10)
    assert rep["total_rooms"] == 202
    assert rep["focus_count"] > 0
    assert all(r["pct_diff_e2e"] > 10.0 for r in rep["focus_rooms"])
