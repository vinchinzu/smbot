"""Unit tests for the Attic beam clear + drop harvest controller (no emulator)."""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest

from super_metroid.combat.enemies import Enemy
from super_metroid.ram import GameplayPhase, parse_state
from super_metroid.routes.rooms.room_ids import ROOM_WS_ATTIC
from super_metroid.routes.rooms.wrecked_ship.gravity_collect import (
    ATTIC_ATOMIC_ID,
    ATTIC_HAZARDS,
    ATTIC_KIHUNTER_ID,
    ATTIC_KIHUNTER_WINGS_ID,
    AtticBeamParams,
    _AtticBeamMemory,
    _attic_aim,
    _attic_exit_action,
    _attic_seat,
    attic_beam_action,
    attic_drops,
    attic_kill_targets,
    play_attic_beam_harvest,
)

COVERN_ID = 0xEA3F
P = AtticBeamParams()


def _state(**overrides):
    base = parse_state(np.zeros(0x2000, dtype=np.uint8), frame=0)
    values = {
        "phase": GameplayPhase.ORDINARY_GAMEPLAY,
        "room_id": ROOM_WS_ATTIC,
        "game_state": 8,
        "samus_x": 1000,
        "samus_y": 203,
        "pose": 1,
        "facing": 8,
        "movement_type": 0,
        "health": 75,
        "max_health": 399,
    }
    values.update(overrides)
    return replace(base, **values)


def _enemy(eid: int, x: int, y: int, hp: int = 250, slot: int = 6) -> Enemy:
    return Enemy(
        slot=slot, enemy_id=eid, x=x, y=y, hp=hp, freeze_timer=0, extra_props=0,
        x_radius=8, y_radius=8 if eid == ATTIC_ATOMIC_ID else 18, spritemap=0,
    )


def test_kill_targets_skip_coverns_wings_and_dead() -> None:
    live = attic_kill_targets(
        [
            _enemy(ATTIC_KIHUNTER_ID, 1049, 206, 360, slot=0),
            _enemy(ATTIC_KIHUNTER_WINGS_ID, 496, 157, 360, slot=3),
            _enemy(ATTIC_ATOMIC_ID, 850, 97, 0, slot=7),
            _enemy(COVERN_ID, 880, 216, 80, slot=16),
            _enemy(ATTIC_ATOMIC_ID, 147, 124, 250, slot=9),
        ]
    )
    assert [e.slot for e in live] == [0, 9]


def test_aim_lines_straight_diagonal_and_up() -> None:
    st = _state()
    assert _attic_aim(st, _enemy(ATTIC_KIHUNTER_ID, 1060, 206), "RIGHT", P) == ()
    assert _attic_aim(st, _enemy(ATTIC_ATOMIC_ID, 1100, 100), "RIGHT", P) == ("R",)
    assert _attic_aim(st, _enemy(ATTIC_ATOMIC_ID, 1004, 100), "LEFT", P) == ("UP",)
    assert _attic_aim(st, _enemy(ATTIC_KIHUNTER_ID, 900, 206), "RIGHT", P) is None


@pytest.mark.parametrize("x,y", [(556, 96), (850, 97), (147, 124), (1423, 90), (700, 206)])
def test_seats_stay_out_of_floor_hazard_columns(x: int, y: int) -> None:
    for sx in (200, 700, 1150):
        seat = _attic_seat(_state(samus_x=sx), _enemy(ATTIC_ATOMIC_ID, x, y), P)
        assert all(
            abs(seat - hx) >= P.seat_clear for hx, hy in ATTIC_HAZARDS if hy >= 176
        ), (x, y, sx, seat)


def test_exit_runs_jumps_onto_ledge_and_shoots_door() -> None:
    mem = _AtticBeamMemory()
    assert _attic_exit_action(400, True, mem, ("X",), P) == ("LEFT", "B", "X")
    assert _attic_exit_action(90, True, mem, (), P) == ("LEFT", "A")
    mem.last_a = True
    assert _attic_exit_action(90, True, mem, (), P) == ("LEFT",)
    assert _attic_exit_action(40, False, mem, ("X",), P) == ("LEFT", "B", "X")


def test_action_jumps_instead_of_walking_into_floor_covern() -> None:
    # Floor Covern box at (880,216); Samus walking west on the floor beside it.
    st = _state(samus_x=900, facing=4)
    mem = _AtticBeamMemory(t=1, prev_x=903, prev_y=203)
    target = _enemy(ATTIC_ATOMIC_ID, 556, 96, slot=8)
    buttons, why = attic_beam_action(st, (target,), (), mem, P)
    assert why == "seat8"
    assert "LEFT" not in buttons
    assert "A" in buttons


def test_action_harvests_drop_with_a_jump() -> None:
    st = _state(samus_x=860)
    mem = _AtticBeamMemory(t=1, prev_x=860, prev_y=203)
    buttons, why = attic_beam_action(st, (), ((858, 106),), mem, P)
    assert why == "drop"
    assert "A" in buttons


def test_attic_drops_reads_live_drop_projectiles() -> None:
    ram = np.zeros(0x2000, dtype=np.uint8)

    def put(addr: int, value: int) -> None:
        ram[addr], ram[addr + 1] = value & 0xFF, value >> 8

    put(0x1997 + 2 * 3, 0xF345)
    put(0x1A4B + 2 * 3, 1218)
    put(0x1A93 + 2 * 3, 206)
    put(0x1B47 + 2 * 3, 0xED91)
    put(0x1997 + 2 * 4, 0xF345)  # spent drop
    put(0x1A4B + 2 * 4, 900)
    put(0x1B47 + 2 * 4, 0xECA7)
    put(0x1997 + 2 * 5, 0xF498)  # Kihunter acid, not a drop
    put(0x1A4B + 2 * 5, 700)
    session = SimpleNamespace(env=SimpleNamespace(get_ram=lambda: ram))
    assert attic_drops(session) == ((1218, 206),)


def test_play_requires_attic() -> None:
    session = SimpleNamespace(state=_state(room_id=0x93FE), env=None, frame=0)
    with pytest.raises(RuntimeError, match="attic_beam_harvest"):
        play_attic_beam_harvest(session)
