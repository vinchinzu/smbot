"""Botwoon Energy Tank on the way into Halfie Climb: no emulator."""

from __future__ import annotations

import json
from pathlib import Path

from super_metroid.routes.rooms.maridia import halfie_climb
from super_metroid.routes.skills.beam import BeamHit

_PROFILE = Path(__file__).parents[1] / "policies" / "route_profiles" / "v11_mainline.json"


def _hit(frames: int, x: float, pose: int) -> BeamHit:
    return BeamHit(frames, None, 499, {"x": x, "pose": pose})


def test_seats_keep_the_quickest_walks_spread_across_the_window() -> None:
    hits = [_hit(150, 497, 10), _hit(151, 498, 10), _hit(152, 499, 38), _hit(153, 496, 4),
            _hit(165, 465, 2)]
    assert [(h.frames, h.features["pose"]) for h in halfie_climb._seats(hits)] == [
        (165, 2), (150, 10), (152, 38),
    ]


def test_each_seat_window_gets_a_guide_that_runs_past_its_west_end() -> None:
    for window in halfie_climb._SEAT_WINDOWS:
        spec = halfie_climb._back_spec(window)
        assert spec.goal_x == window
        assert spec.guide[0] == halfie_climb.ETANK_BACK.guide[0]
        assert spec.guide[-1][0] < window[0]


def test_v11_takes_the_tank_on_rows_206_to_208() -> None:
    rules = json.loads(_PROFILE.read_text())["rules"]
    (rule,) = [r for r in rules if r.get("enabled", True) and r["start_row"] == 206]
    assert rule["end_row"] == 208
    assert rule["target"] == f"{halfie_climb.__name__}:play_etank_halfie_chain"
