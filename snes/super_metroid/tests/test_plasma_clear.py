"""Searched Plasma Room clear (row 224): travel estimate, Space Jump cadence, macro table. No emulator."""

from __future__ import annotations

import math

import numpy as np

from super_metroid.routes.rooms.maridia import plasma_return as pr
from super_metroid.routes.skills import beam

# 12 x 8 blocks: a floor splits the room, open only at its right end; a hatch in the left wall.
ROOM = [
    "############",
    "##.........#",
    "##.........#",
    "#########..#",
    "##.........#",
    "##.........#",
    "##.........#",
    "############",
]
HATCH = (8, 24)


def _features(x: int, y: int, foes=(), killed: int = 0, need: int = 1) -> dict:
    return {"x": x, "y": y, "foes": tuple(foes), "killed": killed, "need": need}


def test_a_floor_is_walked_round_not_through() -> None:
    below = (56, 88)
    tour = pr.Tour(ROOM, {0: below}, HATCH, reach=0)
    above = _features(56, 24, foes=((0, 300, *below),))
    beside = _features(120, 88, foes=((0, 300, *below),))
    # 64 px apart vertically, but the way is out to the gap and back.
    assert tour(above) > tour(beside) + 100


def test_the_way_out_runs_through_the_shut_hatch() -> None:
    tour = pr.Tour(ROOM, {}, HATCH)
    owed = [tour(_features(x, 24, killed=1)) for x in (140, 80, 40, 12)]
    assert all(math.isfinite(value) for value in owed)
    assert owed == sorted(owed, reverse=True)


def test_a_dead_target_is_no_longer_owed() -> None:
    near, far = (56, 24), (168, 88)
    tour = pr.Tour(ROOM, {0: near, 1: far}, HATCH, reach=32)
    both = _features(88, 24, foes=((0, 300, *near), (1, 300, *far)), need=2)
    one = _features(88, 24, foes=((0, 300, *near),), killed=1, need=2)
    assert tour(one) < tour(both)


def test_a_shot_from_reach_away_costs_little_but_still_draws_closer() -> None:
    spot = (168, 24)
    tour = pr.Tour(ROOM, {0: spot}, HATCH, reach=96)
    here = lambda x: tour(_features(x, 24, foes=((0, 300, *spot),)))
    assert here(120) < here(88) < here(40)
    assert here(88) - here(120) < 32  # a quarter slope inside reach


def _ram(movement: int, direction: int, speed: int, held: bool) -> np.ndarray:
    ram = np.zeros(0x1000, dtype=np.uint8)
    ram[pr.ADDR_MOVEMENT_TYPE] = movement
    ram[pr.ADDR_VERTICAL_DIRECTION] = direction
    ram[pr.ADDR_VELOCITY_Y] = speed
    ram[pr.ADDR_CONTROLLER_HELD] = 0x80 if held else 0
    return ram


def test_space_jump_pilot_holds_while_rising_and_presses_anew_on_the_way_down() -> None:
    held = beam.chord("L+B")
    press = lambda *state: bool(pr.space_jump_pilot(_ram(*state), held)[pr.BUTTON_A])
    assert press(3, 1, 4, True)  # rising in a spin: keep holding
    assert press(3, 2, 3, False)  # falling fast enough: a new press
    assert not press(3, 2, 3, True)  # still held from the climb: let go first
    assert not press(3, 2, 1, False)  # too slow for a Space Jump
    assert press(1, 0, 0, False)  # running on the ground: take off
    assert not press(1, 0, 0, True)
    assert not held[pr.BUTTON_A]  # the macro row itself is untouched


def test_flown_macros_exist_only_for_a_spec_that_asks_for_them() -> None:
    table = beam._clear_table(pr.PLASMA_CLEAR)
    assert sum(flown for _rows, flown in table) == len(pr.PLASMA_CLEAR.flights)
    plain = beam.ClearSpec(room=pr.ROOM_PLASMA, targets=pr.PIRATES, exit_x=32)
    assert not any(flown for _rows, flown in beam._clear_table(plain))
    assert len(beam._clear_table(plain)) == len(beam._clear_macros(plain.chunk))
