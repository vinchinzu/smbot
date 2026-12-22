"""Searched Maridia legs (rows 200, 219, 222): leg starts and the chain of climb seats. No emulator."""

from __future__ import annotations

from super_metroid.routes.rooms.maridia import halls_searched, main_street


def test_main_street_legs_join_end_to_start_and_finish_at_the_hatch() -> None:
    legs = main_street.MAIN_STREET_CLIMB
    assert legs[0].guide[0] == (395, 1979)
    for leg, following in zip(legs, legs[1:]):
        gx, gy = following.guide[0]
        assert leg.goal_x[0] <= gx <= leg.goal_x[1] and leg.goal_y[0] <= gy <= leg.goal_y[1]
        assert leg.goal == "region" and leg.max_drop
    assert legs[-1].goal == "door"


def test_the_short_halls_start_where_the_rows_enter() -> None:
    for specs, (x, y) in ((halls_searched.BUTTERFLY_WEST, (216, 144)), (halls_searched.TUTORIAL_EAST, (39, 119))):
        for spec in specs:
            gx, gy = spec.guide[0]
            assert abs(gx - x) <= 8 and abs(gy - y) <= 8
