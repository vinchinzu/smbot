"""Reference traces and plans for the TAS-follow skill (no emulator)."""

from __future__ import annotations

import pytest

from super_metroid.routes.skills import tas_follow as tf


def _row(pad: int = 0, gs: int = 8, x: int = 100, **fields: int) -> dict[str, int]:
    row = dict.fromkeys(tf.FIELDS, 0)
    row.update(pad=pad, gs=gs, x=x, **fields)
    return row


def test_pad_word_maps_to_the_snes12_row() -> None:
    # $008B: bit 15 is B, bit 9 is Left, bit 4 is the R shoulder.
    action = tf.pad_action((1 << 15) | (1 << 9) | (1 << 4))
    assert [i for i, held in enumerate(action) if held] == [0, 6, 11]


def test_room_drops_lag_repeats_and_keeps_the_door_tail() -> None:
    rows = [
        _row(pad=1, x=100),
        _row(pad=1, x=100),  # lag: same state, same pad
        _row(pad=2, x=100),  # same state, new pad: a real frame
        _row(pad=2, x=104),
        _row(pad=3, gs=9, x=108),
        _row(pad=4, gs=11, x=108),
        _row(pad=5, gs=8, x=39),  # next room has control
    ]
    room = tf.TasRoom.from_rows(0xDE4D, rows)
    assert room.pads == (1, 2, 2)
    assert room.frames == (0, 2, 3)
    assert room.raw_pads == (1, 1, 2, 2)
    assert len(room.raw) == len(room.raw_pads) + 1  # the frame each last pad leads to
    assert room.tail == (3, 4)
    assert room.entry.x == 39


def test_signed_fall_speed_and_spring_ball_pose() -> None:
    motion = tf.movie_motion(_row(velocity_y=0xFFFE, velocity_y_sub=0x8000, pose=0x7D))
    assert motion.vy == -1.5
    assert motion.pose == 0x31


@pytest.mark.parametrize("room", [0xDE4D, 0xDE7A, 0xDEA7, 0xDEDE])
def test_escape_slices_load_and_chain(room: int) -> None:
    ref = tf.TasRoom.load(room)
    assert ref.room == room
    assert len(ref.states) == len(ref.pads) == len(ref.frames) > 50
    assert len(ref.raw) == len(ref.raw_pads) + 1
    assert tf.cost(ref.states[0], ref.states[0]) == 0


def test_room_four_plan_stays_inside_the_trace() -> None:
    from super_metroid.combat.escape import _escape_four_steps

    steps = _escape_four_steps()
    last = len(tf.TasRoom.load(0xDEDE).states)
    goals = [step.goal for step in steps[:-1]]
    assert goals == sorted(goals) and goals[-1] < last
    assert isinstance(steps[-1], tf.Finish)
    assert steps[-1].legs[-1].goal == "door"
