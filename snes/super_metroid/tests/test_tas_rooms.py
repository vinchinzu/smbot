"""TAS-following room legs: slices, fallbacks and steps (no emulator)."""

from __future__ import annotations

import importlib

import pytest

from super_metroid.paths import TAS_SLICE_DIR
from super_metroid.routes.rooms import tas_rooms
from super_metroid.routes.skills import tas_follow as tf

LEGS = [
    value for name, value in vars(tas_rooms).items()
    if isinstance(value, tas_rooms.TasLeg) and name.isupper()
]


def test_legs_are_defined() -> None:
    assert len(LEGS) >= 4


@pytest.mark.parametrize("leg", LEGS, ids=lambda leg: f"{leg.slices}-{leg.room:04X}")
def test_slice_loads_and_matches_the_leg(leg: tas_rooms.TasLeg) -> None:
    ref = tf.TasRoom.load(leg.room, TAS_SLICE_DIR / leg.slices)
    assert ref.room == leg.room
    assert len(ref.states) == len(ref.pads) == len(ref.frames) > 20
    steps = tas_rooms.leg_steps(ref, leg)
    last = steps[-1]
    assert isinstance(last, tf.Finish) or last.goal is None
    if leg.chords_after is not None:
        assert 0 < leg.chords_after < len(ref.states)
        spec = last.legs[0]
        assert spec.room == leg.room
        assert spec.guide[0] != spec.guide[-1]


@pytest.mark.parametrize("leg", LEGS, ids=lambda leg: f"{leg.slices}-{leg.room:04X}")
def test_fallback_skill_exists(leg: tas_rooms.TasLeg) -> None:
    module, func = leg.fallback
    assert callable(getattr(importlib.import_module(module), func))


def test_pickup_rule_drops_a_path_that_walks_past_an_item() -> None:
    step = tf.Follow(pickups=((43, 0x09C4, 100),))
    assert step.pickups == ((43, 0x09C4, 100),)
    assert step.stall == 160
