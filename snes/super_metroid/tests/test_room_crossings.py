"""Unit tests for route-agnostic room crossings and unified PRKD v3 targets."""

from __future__ import annotations

import importlib
import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from super_metroid.ram import GameplayPhase, parse_state
from super_metroid.routes.rooms import ROOM_CROSSINGS, play_room_crossing
from super_metroid.routes.rooms.hellway import (
    ROOM_CATERPILLAR,
    ROOM_HELLWAY,
    ROOM_RED_TOWER,
    _HELLWAY_EAST_BOOST,
    _spec_for_inventory,
    hellway_spike_damage,
)


def _state(**overrides):
    base = parse_state(np.zeros(0x2000, dtype=np.uint8), frame=0)
    fields = dict(
        phase=GameplayPhase.ORDINARY_GAMEPLAY,
        room_id=ROOM_HELLWAY,
        samus_x=44,
        samus_y=139,
    )
    fields.update(overrides)
    return replace(base, **fields)


def test_hellway_spike_damage_by_suit() -> None:
    assert hellway_spike_damage(0x0000) == 16  # suitless
    assert hellway_spike_damage(0x0001) == 8   # Varia
    assert hellway_spike_damage(0x0020) == 4   # Gravity
    assert hellway_spike_damage(0x0021) == 4   # Varia + Gravity


def test_hellway_spec_caps_two_dboosts_and_drops_to_safe_on_low_hp() -> None:
    suitless = _spec_for_inventory(_HELLWAY_EAST_BOOST, _state(health=54, equipped_items=0x0000))
    assert suitless.no_damage is False
    assert suitless.max_damage == 32  # 2 * 16 HP
    assert suitless.guide[0] == (44, 139)

    gravity = _spec_for_inventory(_HELLWAY_EAST_BOOST, _state(health=47, equipped_items=0x0020))
    assert gravity.no_damage is False
    assert gravity.max_damage == 8  # 2 * 4 HP

    one_hit = _spec_for_inventory(_HELLWAY_EAST_BOOST, _state(health=35, equipped_items=0x0000))
    assert one_hit.no_damage is False
    assert one_hit.max_damage == 19  # capped by min_exit_hp=16 -> at most 1 spike

    low_hp = _spec_for_inventory(_HELLWAY_EAST_BOOST, _state(health=25, equipped_items=0x0000))
    assert low_hp.no_damage is True
    assert low_hp.max_damage == 0


def test_room_crossings_registry_and_unknown_room_error() -> None:
    assert (ROOM_HELLWAY, ROOM_CATERPILLAR) in ROOM_CROSSINGS
    assert (ROOM_HELLWAY, ROOM_RED_TOWER) in ROOM_CROSSINGS
    assert (0xDF45, 0xDF8D) in ROOM_CROSSINGS
    assert (0xDF45, 0x91F8) in ROOM_CROSSINGS
    sess = SimpleNamespace(state=_state(room_id=0x91F8))
    with pytest.raises(KeyError, match="0x91F8 -> 0xA322"):
        play_room_crossing(sess, ROOM_CATERPILLAR)  # type: ignore[arg-type]


@pytest.mark.parametrize("profile_name", ["prkd_v5.json"])
def test_prkd_profile_skill_targets_resolve(profile_name: str) -> None:
    from super_metroid.splice.route_policy import SKILL_REGISTRY

    root = Path(__file__).resolve().parents[1]
    data = json.loads((root / "policies" / "route_profiles" / profile_name).read_text())
    for rule in data["rules"]:
        if rule.get("mode") != "skill":
            continue
        target = rule["target"]
        if ":" in target:
            mod_name, func_name = target.split(":", 1)
            mod = importlib.import_module(mod_name)
            assert callable(getattr(mod, func_name)), f"broken target {target} in {profile_name}"
        else:
            assert target in SKILL_REGISTRY, f"unknown skill_id {target} in {profile_name}"
