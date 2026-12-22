"""Zeni VOD ledger: HUD debouncing, pickup naming and room alignment (no video)."""

import numpy as np

from super_metroid.review.vod_ledger import align, classify, parse_ticker, room_events, stable_series


def _hud(rows):
    return np.array([[*r, 0, 1][:5] for r in rows], dtype=np.int32)


def test_short_glitch_is_ignored_and_a_shot_is_kept():
    start = [(199, 10, 5, 3)] * 10
    glitch = [(399, 10, 5, 3)] * 8  # an implausible +200 for a quarter second
    shot = [(199, 9, 5, 3)] * 6
    series = stable_series(_hud(start + glitch + start + shot))
    assert room_events(series, 5, len(series)) == [(len(start + glitch + start) + 2 - 4, "M", -1)]


def test_classify_names_spends_and_drops():
    assert classify("M", -1, "") == "spend_M"
    assert classify("M", 4, "") == "drop_Mx2"
    assert classify("E", 20, "") == "big_Ex1"
    assert classify("E", -30, "") == "damage"


def test_ticker_alias_and_alignment_skips_a_missed_room():
    names = ["Parlor and Alcatraz", "Climb", "Pit Room"]
    assert parse_ticker("Room Times: Parlor | RTA: 7531 (7.89 sec) | IGT: 7547", names) == ("Parlor and Alcatraz", 7.89)
    route = ["Climb", "Pit Room", "Climb"]
    assert align([("Climb", 3.8, 0), ("Climb", 12.1, 900)], route) == {0: 0, 2: 1}
