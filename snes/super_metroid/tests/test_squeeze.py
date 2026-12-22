"""Row tape squeeze: legal mutants, lossless button words, and the exit rules."""

from __future__ import annotations

from dataclasses import replace

import numpy as np

from super_metroid.routes.skills import squeeze as sq


def _exit(**kw) -> sq.Exit:
    base = sq.Exit(400, 230, (99, 0, 5, 3, 1), (0,) * len(sq._FIXED), b"\x01", tuple(range(len(sq._KINEMATICS))))
    return replace(base, **kw)


def test_button_words_round_trip():
    acts = np.random.default_rng(0).integers(0, 2, (50, 12)).astype(np.int8)
    assert np.array_equal(sq.to_actions(sq.to_masks(acts)), acts)


def test_mutants_never_press_opposing_directions_or_touch_the_door_tail():
    rng = np.random.default_rng(1)
    tape = sq.to_masks(rng.integers(0, 2, (300, 12)))
    tape[(tape & sq._UD) == sq._UD] &= sq._ALL ^ sq._UD
    tape[(tape & sq._LR) == sq._LR] &= sq._ALL ^ sq._LR
    before = tape.copy()
    for _ in range(2000):
        m = sq.mutate(tape, rng, 200)
        assert m.dtype == np.uint16 and not (m & ~np.uint16(sq._ALL)).any()
        assert not ((m & sq._UD) == sq._UD).any() and not ((m & sq._LR) == sq._LR).any()
        assert np.array_equal(m[-30:], tape[-30:])
    assert np.array_equal(tape, before)


def test_exit_must_keep_resources_items_and_events():
    floor = _exit()
    assert sq._acceptable(_exit(resources=(120, 0, 5, 3, 1)), floor)
    assert not sq._acceptable(_exit(resources=(98, 0, 5, 3, 1)), floor)
    assert not sq._acceptable(_exit(resources=(120, 0, 5, 2, 1)), floor)
    assert not sq._acceptable(_exit(fixed=(1,) + (0,) * (len(sq._FIXED) - 1)), floor)
    assert not sq._acceptable(_exit(events=b"\x00"), floor)


def test_stance_guards_the_exit_when_the_next_room_has_no_tape():
    base = _exit()
    kin = list(base.kinematics)
    assert sq._same_stance(base, base)
    for index, value in ((2, 99), (4, 99), (6, 0), (11, 0)):  # height, pose, speed, boost count
        changed = list(kin)
        changed[index] = value
        assert not sq._same_stance(_exit(kinematics=tuple(changed)), base)
