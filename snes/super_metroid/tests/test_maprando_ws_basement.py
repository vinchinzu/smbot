"""Wrecked Ship Main Shaft basement climb (Seed 2: Aqueduct re-entry under the shot blocks)."""

from __future__ import annotations

from types import SimpleNamespace

from super_metroid import ram
from super_metroid.maprando import skills


def _state(**kw: int) -> SimpleNamespace:
    base = {"room_id": 0xCAF6, "samus_y": 1970, "equipped_items": ram.SPRING_BALL_MASK | ram.BOMBS_MASK}
    return SimpleNamespace(**(base | kw))


def test_basement_climb_only_from_below_the_blocks_toward_a_higher_target() -> None:
    assert skills._needs_wrecked_ship_basement_climb(_state(), (1528, 1672))
    assert not skills._needs_wrecked_ship_basement_climb(_state(samus_y=1675), (40, 1432))
    assert not skills._needs_wrecked_ship_basement_climb(_state(), (1142, 1970))
    assert not skills._needs_wrecked_ship_basement_climb(_state(equipped_items=ram.BOMBS_MASK), (40, 1432))
    assert not skills._needs_wrecked_ship_basement_climb(_state(room_id=0xD5A7), (40, 1432))
