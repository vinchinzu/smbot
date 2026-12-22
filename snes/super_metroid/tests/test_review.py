"""ROM-free tests for the review pipeline (findings, captions, notes, sidebar)."""

from __future__ import annotations

import numpy as np
import pytest

from super_metroid.review import findings, report, video
from super_metroid.review.telemetry import Telemetry

ROOM_A, ROOM_B = 0x92FD, 0x96BA


def make_tape(n: int = 600, **overrides: np.ndarray) -> Telemetry:
    cols = {name: np.zeros(n, dtype=np.uint16) for name in (
        "room", "door", "gs", "items", "beams", "energy", "max_energy", "missiles",
        "max_missiles", "supers", "max_supers", "pbs", "max_pbs", "selected",
        "pose", "vdir", "bombs", "invuln",
    )}
    cols["room"][:] = ROOM_A
    cols["gs"][:] = 8
    cols["energy"][:] = 99
    cols["pose"][:] = 1
    cols["x"] = (100 + 3 * np.arange(n)).astype("f4")
    cols["y"] = np.full(n, 500, dtype="f4")
    cols.update(overrides)
    rows = [{"row": 7, "room": "0x92FD", "frames": n // 2}, {"row": 8, "room": "0x92FD", "frames": n - n // 2}]
    splits = {"ceres_control_frame": 0, "splits": {"bomb": {"rta_frames": 400, "row": 8}}}
    return Telemetry(cols, np.zeros((n, 12), dtype=np.int8), rows, splits, "fake_clean")


def test_pause_is_anchored_to_row_offset() -> None:
    t = make_tape()
    t.cols["x"][400:460] = t.cols["x"][400]
    (found,) = findings.pauses(t)
    assert (found.row, found.offset, found.cost) == (8, 101, 59)
    assert "fanfare" not in found.tags


def test_pause_after_pickup_is_tagged_fanfare() -> None:
    t = make_tape()
    t.cols["x"][200:320] = t.cols["x"][200]
    t.cols["max_missiles"][195:] = 5
    (found,) = findings.pauses(t)
    assert "fanfare" in found.tags


def test_fallback_in_a_climb_is_reported_once() -> None:
    n = 600
    y = np.concatenate([
        np.linspace(1000, 700, 150),  # climb
        np.linspace(700, 860, 60),    # miss the jump
        np.linspace(860, 690, 90),    # regain
        np.linspace(690, 400, n - 300),
    ]).astype("f4")
    (found,) = findings.fallbacks(make_tape(n, y=y))
    assert found.cost > 90
    assert "fell 160 px" in found.detail


def test_descent_is_not_a_fallback() -> None:
    y = np.linspace(200, 1800, 600).astype("f4")
    assert findings.fallbacks(make_tape(600, y=y)) == []


def test_damage_groups_hits_and_flags_drain() -> None:
    t = make_tape()
    t.cols["energy"][100:] = 79
    t.cols["energy"][130:] = 59
    for k, i in enumerate(range(400, 420)):
        t.cols["energy"][i:] = 58 - k
    hit, drain = findings.damage(t)
    assert hit.detail.startswith("-40 energy (hit)")
    assert drain.tags == ("drain",)


def test_bomb_jump_needs_a_live_bomb_and_upward_morph() -> None:
    t = make_tape()
    t.cols["items"][:] = 0x1004
    t.cols["pose"][200:240] = 30
    t.cols["vdir"][200:220] = 1
    t.cols["y"][200:220] = np.linspace(500, 470, 20)
    assert findings.bomb_jumps(t) == []
    t.cols["bombs"][150:201] = 1
    (jump,) = findings.bomb_jumps(t)
    assert jump.kind == "bombjump" and jump.start < 200


def test_room_visits_count_repeat_crossings() -> None:
    room = np.array([ROOM_A] * 100 + [ROOM_B] * 100 + [ROOM_A] * 100 + [ROOM_B] * 100, dtype=np.uint16)
    visits = findings.room_visits(make_tape(400, room=room))
    assert [v.key for v in visits][:3] == [(ROOM_A, ROOM_B, 0), (ROOM_B, ROOM_A, 0), (ROOM_A, ROOM_B, 1)]


def test_report_compares_against_a_baseline() -> None:
    t = make_tape()
    base = make_tape()
    base.splits["splits"]["bomb"]["rta_frames"] = 460
    (split,) = report.split_table(t, base)
    assert split["delta_base"] == -60
    text = report.markdown(t, findings.find_all(t), base, base_label="V9")
    assert "## Splits" in text and "-1.00s" in text


def test_notes_become_row_anchored_commentary(tmp_path) -> None:
    t = make_tape()
    entries = video.notes_to_commentary(t, "- 0:06.00 the wall jump misses\nnot a note\n")
    assert entries == [{
        "row": 8, "offset": 60, "frames": 240, "text": "the wall jump misses",
        "kind": "note", "video_time": "0:06.00", "room": "0x92FD",
    }]
    path = tmp_path / "c.json"
    path.write_text('[{"row": 8, "offset": 60, "text": "hi"}, {"row": 99, "text": "gone"}]')
    (caption,) = video.load_captions(t, path)
    assert (caption["start"], caption["end"]) == (360, 600)


def test_compose_gives_the_info_strip_at_most_a_quarter_of_the_frame() -> None:
    t = make_tape()
    sidebar = video.Sidebar(t, None, "V10", "test")
    frame = video._compose(sidebar, np.zeros((224, 256, 3), dtype=np.uint8), 450, [
        {"start": 440, "end": 460, "text": "caption", "kind": "pause"},
    ], "")
    assert frame.shape == (video.H, video.W, 3) == (896, 1280, 3)
    assert video.SIDE_W * video.H <= frame.shape[0] * frame.shape[1] / 4
    assert frame[:, video.SIDE_X:].max() > 100


def test_row_span_rejects_unknown_rows() -> None:
    t = make_tape()
    assert video.row_span(t, 8, 8) == (300, 600)
    with pytest.raises(KeyError):
        video.row_span(t, 20, 21)


def test_target_segments_scale_the_reference_to_55_minutes() -> None:
    targets = report.target_segments()
    assert sum(targets.values()) == pytest.approx(55 * 60 * 60)
    assert targets["ceres_station"] == pytest.approx(91.31 * 60 * 3300 / 3388.88)


def test_split_totals_follow_the_order_this_route_reaches_them() -> None:
    t = make_tape(40_000)
    t.splits["splits"] = {
        "ceres_station": {"rta_frames": 6000, "row": 7},
        "ice_beam": {"rta_frames": 9000, "row": 7},
        "morph_ball": {"rta_frames": 20_000, "row": 8},
    }
    targets = report.target_segments()
    first, ice, morph = report.split_table(t)
    assert not first["shifted"] and ice["shifted"] and morph["shifted"]
    assert ice["delta_target_segment"] == pytest.approx(3000 - targets["ice_beam"])
    assert morph["delta_target"] == pytest.approx(
        20_000 - targets["ceres_station"] - targets["ice_beam"] - targets["morph_ball"]
    )
    assert "## Segments against 55:00" in report.markdown(t, [])


def test_video_starts_at_ceres_entry_and_notes_count_from_it() -> None:
    t = make_tape()
    assert t.video_start == 0
    t = make_tape()
    t.cols["room"][100:] = 0xDF45
    t.cols["gs"][:130] = 31  # loading: Ceres is not on screen yet
    assert t.video_start == 130
    (entry,) = video.notes_to_commentary(t, "0:04.00 late wall jump")
    assert (entry["row"], entry["offset"]) == (8, 130 + 240 - 300)


def test_run_clock_stops_at_boarding_not_the_launch() -> None:
    assert make_tape().boarding is None  # no ship split
    t = make_tape()
    t.splits["ship_abs_frame"] = 560
    t.cols["room"][:] = 0x91F8
    t.cols["pose"][50:80] = 0x9B  # leaving the ship at R12 faces forward too
    t.cols["pose"][500:] = 0x9B
    t.cols["gs"][540:] = 38
    assert t.boarding == 501


def test_strip_splits_and_room_pace_are_against_the_wr(tmp_path, monkeypatch) -> None:
    csv_path = tmp_path / "wr.csv"
    csv_path.write_text(
        "row,from_room,wr_start,wr_end\n"
        f"7,0x92FD,{video.WR_ORIGIN},{video.WR_ORIGIN + 250}\n"
        f"8,0x92FD,{video.WR_ORIGIN + 250},{video.WR_ORIGIN + 500}\n"
    )
    monkeypatch.setattr(video, "WR_CSV", csv_path)
    t = make_tape()
    sidebar = video.Sidebar(t, None, "V10", "test")
    assert sidebar.wr == {7: (0, 250), 8: (250, 500)}
    (bomb,) = sidebar.splits
    assert (bomb["wr_frames"], bomb["delta_wr"]) == (500, 100)  # row 8 is left at 600, the WR at 500
    before, after = (video._compose(sidebar, np.zeros((224, 256, 3), dtype=np.uint8), i, [], "") for i in (100, 450))
    lines = (slice(video._SPLIT_Y + 18, video._ROLL_HEAD_Y - 8), slice(video.SIDE_X, video.W))
    assert (before[lines] != after[lines]).any()  # Bomb is split at frame 400
    pace = (slice(video._PACE_Y, video._ROOM_Y - 10), slice(video.SIDE_X, video.W))
    assert (before[pace] != after[pace]).any()  # row 8 starts 50 frames behind the WR


def test_input_roll_scrolls_presses_down_past_the_now_line() -> None:
    actions = np.zeros((300, 12), dtype=np.int8)
    actions[100, 0] = 1  # B
    lane = [i for i, (_g, index, _c) in enumerate(video._LANES) if index == 0][0]
    col = lane * video._LANE_W + 2
    now_row = video._FUTURE * video._CELL + 1
    roll = video.input_roll(actions, 100)
    assert roll.shape == ((video._FUTURE + 1 + video._PAST) * video._CELL, len(video._LANES) * video._LANE_W, 3)
    assert roll[now_row, col].max() > 200
    later = video.input_roll(actions, 110)
    assert later[now_row, col].max() < 60
    assert later[now_row + 10 * video._CELL, col].max() > 150

