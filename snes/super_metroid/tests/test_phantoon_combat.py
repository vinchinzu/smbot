"""Unit tests for Phantoon seat/window helpers and hop wiring (no emulator)."""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pytest

from super_metroid.combat.features import phantoon_catalog
from super_metroid.combat.phantoon import (
    ADDR_WS_BOSS_BITS,
    PHANTOON_BOSS_BIT,
    ROOM_PHANTOON,
    SEAT_X,
    VULNERABLE_SPRITEMAPS,
    WEAPON_MISSILES,
    eye_ilist_open,
    eye_open,
    func_vulnerable,
    charge_window_ok,
    rain_charge_ok,
    rain_phase,
    rain_vulnerable,
    right_park,
    seated,
)
from super_metroid.combat.protocol import wrap_phantoon_as_boss_strategy
from super_metroid.ram import GameplayPhase, parse_state
from super_metroid.routes.rooms.wrecked_ship.phantoon_fight import (
    phantoon_boss_bit_set,
    play_phantoon_room_fight,
    require_phantoon_defeated,
)


def _state(**overrides):
    ram = np.zeros(0x2000, dtype=np.uint8)
    base = parse_state(ram, frame=0)
    values = {
        "phase": GameplayPhase.ORDINARY_GAMEPLAY,
        "room_id": ROOM_PHANTOON,
        "samus_x": SEAT_X,
        "samus_y": 187,
        "pose": 1,
        "facing": 8,
        "enemy0_x": 120,
        "enemy0_y": 108,
        "enemy0_hp": 2500,
        "enemy0_spritemap": 0xDEDD,
        "missiles": 20,
        "max_missiles": 20,
        "selected_item": WEAPON_MISSILES,
        "num_enemies": 4,
        "health": 299,
        "max_health": 299,
    }
    values.update(overrides)
    return replace(base, **values)


class _Session:
    """Small deterministic session double for hop wiring."""

    def __init__(self, state, *, hp_after_step=None, set_boss_bit=False):
        self.state = state
        self.frame = state.frame
        self.actions = []
        self.hp_after_step = hp_after_step
        self.set_boss_bit = set_boss_bit
        self.env = None

    def step(self, action, reason):
        self.actions.append((action, reason))
        self.frame += 1
        updates = {"frame": self.frame}
        if self.hp_after_step is not None and len(self.actions) >= 8:
            updates["enemy0_hp"] = self.hp_after_step
        hp_now = updates.get("enemy0_hp", self.state.enemy0_hp)
        if self.set_boss_bit and hp_now == 0:
            bits = list(self.state.boss_bits)
            bits[3] |= 0x01
            updates["boss_bits"] = tuple(bits)
        self.state = replace(self.state, **updates)
        return self.state


def test_seated_is_standing_left_corner() -> None:
    assert seated(_state())
    assert not seated(_state(pose=29))
    assert not seated(_state(pose=81))
    assert not seated(_state(samus_x=90))
    assert not seated(_state(samus_y=120, pose=1))


def test_eye_open_uses_measured_body_spritemaps() -> None:
    assert 0xDEF1 in VULNERABLE_SPRITEMAPS
    assert eye_open(_state(enemy0_spritemap=0xDEF1))
    assert not eye_open(_state(enemy0_spritemap=0xDEDD))
    assert eye_ilist_open(0xCC53)
    assert eye_ilist_open(0xCCA1)
    assert not eye_ilist_open(0xCC7F)
    assert func_vulnerable(0xD60D)
    assert not func_vulnerable(0xD5E7)


def test_rain_vulnerable_is_d767_d788_not_figure8() -> None:
    assert rain_vulnerable(0xD788)
    assert rain_vulnerable(0xD767)
    assert not rain_vulnerable(0xD60D)
    assert not rain_vulnerable(0xD5E7)


def test_charge_window_ok_skips_rain_and_right_fig8() -> None:
    assert charge_window_ok(0xD60D, 120)
    assert charge_window_ok(0xD4A8, 120)
    assert not charge_window_ok(0xD60D, 203)
    assert not charge_window_ok(0xD788, 128)
    assert not charge_window_ok(0xD767, 128)
    assert not charge_window_ok(0xD82A, 203)
    assert not charge_window_ok(0xD788, 88)
    assert charge_window_ok(0xD767, 48, 96)
    assert not charge_window_ok(0xD767, 56, 113)
    assert not charge_window_ok(0xD788, 168)
    assert not charge_window_ok(0xD4A8, 53, 82)
    assert not charge_window_ok(0xD60D, 53, 82)
    assert not charge_window_ok(0xD4A8, 83, 64)


def test_rain_charge_ok_is_48_96_not_56_113() -> None:
    assert rain_charge_ok(48, 96)
    assert rain_charge_ok(56, 96)
    assert not rain_charge_ok(56, 113)
    assert not rain_charge_ok(48, 113)
    assert not rain_charge_ok(88, 96)
    assert not rain_charge_ok(128, 96)
    assert not rain_charge_ok(53, 82)


def test_rain_phase_is_cycle_not_fig8() -> None:
    assert rain_phase(0xD82A)
    assert rain_phase(0xD73F)
    assert rain_phase(0xD767)
    assert rain_phase(0xD788)
    assert rain_phase(0xD7D5)
    assert rain_phase(0xD7F7)
    assert not rain_phase(0xD60D)
    assert not rain_phase(0xD5E7)
    assert not rain_phase(0xD4A8)


def test_right_park() -> None:
    assert right_park(203)
    assert not right_park(120)


def test_phantoon_boss_bit_is_wrecked_ship_d82b() -> None:
    """Low WRAM parse never contains $D82B; fight peeks bank 7E like Kraid."""
    assert ADDR_WS_BOSS_BITS == 0xD82B
    assert PHANTOON_BOSS_BIT == 0x01


def test_wrapper_entry_room_and_catalog() -> None:
    strategy = wrap_phantoon_as_boss_strategy()
    assert strategy.entry.room_id == ROOM_PHANTOON
    assert strategy.catalog.name == "Phantoon"
    assert phantoon_catalog().max_hp == 2500


def test_play_phantoon_room_fight_wrong_room() -> None:
    session = _Session(_state(room_id=0xCA08))
    with pytest.raises(RuntimeError, match="phantoon_room_fight"):
        play_phantoon_room_fight(session)


def test_play_phantoon_room_fight_already_defeated() -> None:
    bits = (0, 0, 0, 0x01, 0, 0, 0, 0)
    session = _Session(_state(enemy0_hp=0, boss_bits=bits))
    assert phantoon_boss_bit_set(session)
    out = play_phantoon_room_fight(session)
    assert out.room_id == ROOM_PHANTOON
    assert out.enemy0_hp == 0
    assert session.actions == []


def test_play_phantoon_room_fight_rejects_timeout(monkeypatch) -> None:
    session = _Session(_state())

    class _Timeout:
        outcome = "timeout"

    monkeypatch.setattr(
        "super_metroid.combat.phantoon_doppler.play_phantoon_doppler_fight",
        lambda *args, **kwargs: _Timeout(),
    )
    with pytest.raises(RuntimeError, match="fight failed"):
        play_phantoon_room_fight(session)


def test_require_phantoon_defeated_after_hook() -> None:
    bits = (0, 0, 0, 0x01, 0, 0, 0, 0)
    ok = _Session(_state(enemy0_hp=0, boss_bits=bits))
    require_phantoon_defeated(ok, [], None)
    with pytest.raises(RuntimeError, match=r"\$D82B"):
        require_phantoon_defeated(_Session(_state()), [], None)


def test_read_phantoon_projectiles_separates_pickups_from_flames() -> None:
    from super_metroid.combat.phantoon import read_phantoon_projectiles
    from super_metroid.combat.primitives import (
        ADDR_PROJ_ID,
        ADDR_PROJ_ILIST,
        ADDR_PROJ_X,
        ADDR_PROJ_Y,
        ILIST_BIG_ENERGY,
        PICKUP_PROJ_ID,
    )

    ram = np.zeros(0x2000, dtype=np.uint8)

    def _put(slot: int, pid: int, x: int, y: int, ilist: int = 0) -> None:
        for base, val in (
            (ADDR_PROJ_ID, pid),
            (ADDR_PROJ_X, x),
            (ADDR_PROJ_Y, y),
            (ADDR_PROJ_ILIST, ilist),
        ):
            ram[base + slot * 2] = val & 0xFF
            ram[base + slot * 2 + 1] = (val >> 8) & 0xFF

    _put(0, 0x9C29, 180, 140)
    _put(1, PICKUP_PROJ_ID, 192, 186, ILIST_BIG_ENERGY)
    _put(2, 0xF345, 100, 100)  # ignored helper projectile

    class _Env:
        def get_ram(self):
            return ram

    flames, pickups = read_phantoon_projectiles(_Env())
    assert flames == ((0x9C29, 180, 140),)
    assert pickups == ((ILIST_BIG_ENERGY, 192, 186),)


def test_clean_phantoon_step_action_reactive_predicates() -> None:
    from super_metroid.combat.phantoon import (
        WEAPON_BEAM,
        WEAPON_SUPERS,
        clean_phantoon_step_action,
    )

    # 1. Death-animation curtain keeps UP+X active when flames linger & cancels non-beam.
    btns, reason, fired = clean_phantoon_step_action(
        _state(enemy0_hp=0, selected_item=WEAPON_BEAM, samus_x=217, samus_y=187),
        func=0,
        func_vuln=False,
        charge=0,
        eye_x=120,
        eye_y=100,
        flames=((0x9C29, 210, 120),),
        pickups=(),
        fight_frame=0,
        last_shot_frame=-99,
        a_prev=False,
    )
    assert btns == ("UP", "X")
    assert reason == "phan_clean_death_curtain"
    assert not fired

    # 2. Eye closed: low floor-skimming flame triggers horizontal clear when overhead is clear.
    btns, reason, _ = clean_phantoon_step_action(
        _state(selected_item=WEAPON_BEAM, samus_x=217, samus_y=187, facing=4),
        func=0xD5E7,
        func_vuln=False,
        charge=0,
        eye_x=120,
        eye_y=100,
        flames=((0x9C29, 188, 178),),
        pickups=(),
        fight_frame=0,
        last_shot_frame=-99,
        a_prev=False,
    )
    assert btns == ("X",)
    assert reason == "phan_clean_clear_low"

    # 3. Eye closed: nearby pickup is harvested when floor path is clear.
    btns, reason, _ = clean_phantoon_step_action(
        _state(selected_item=WEAPON_BEAM, samus_x=217, samus_y=187, facing=4, enemy0_y=80),
        func=0xD5E7,
        func_vuln=False,
        charge=0,
        eye_x=120,
        eye_y=80,
        flames=(),
        pickups=((0xEDA3, 192, 184),),
        fight_frame=0,
        last_shot_frame=-99,
        a_prev=False,
    )
    assert btns == ("LEFT", "B")
    assert reason == "phan_clean_grab_drop"

    # 4a. Open eye: far eye (> 74 px) with clear floor triggers safe short-beam dash.
    btns_dash, reason_dash, _ = clean_phantoon_step_action(
        _state(selected_item=WEAPON_BEAM, samus_x=217, samus_y=187, facing=4, missiles=2),
        func=0xD60D,
        func_vuln=True,
        charge=60,
        eye_x=120,
        eye_y=100,
        flames=(),
        pickups=(),
        fight_frame=10,
        last_shot_frame=-99,
        a_prev=False,
    )
    assert btns_dash == ("LEFT", "B", "X")
    assert reason_dash == "phan_clean_dash_range"

    # 4b. Open eye: charged shot in range holds X when a flame blocks horizontal LOS, releases when clear.
    btns_blk, reason_blk, _ = clean_phantoon_step_action(
        _state(selected_item=WEAPON_BEAM, samus_x=217, samus_y=130, facing=4, missiles=2),
        func=0xD60D,
        func_vuln=True,
        charge=60,
        eye_x=150,
        eye_y=110,
        flames=((0x9C29, 180, 114),),
        pickups=(),
        fight_frame=10,
        last_shot_frame=-99,
        a_prev=False,
    )
    assert "X" in btns_blk
    assert reason_blk == "phan_clean_hold_charged"

    btns_rel, reason_rel, _ = clean_phantoon_step_action(
        _state(selected_item=WEAPON_BEAM, samus_x=217, samus_y=130, facing=4, missiles=2),
        func=0xD60D,
        func_vuln=True,
        charge=60,
        eye_x=150,
        eye_y=110,
        flames=(),
        pickups=(),
        fight_frame=10,
        last_shot_frame=-99,
        a_prev=False,
    )
    assert "X" not in btns_rel
    assert reason_rel == "phan_clean_release_charged"

    # 5. Open eye: Super finisher only fires at <= 600 HP (never enrages above 600).
    btns_sup, reason_sup, fired_sup = clean_phantoon_step_action(
        _state(
            selected_item=WEAPON_SUPERS,
            samus_x=217,
            samus_y=130,
            facing=4,
            enemy0_hp=600,
            super_missiles=2,
            missiles=5,
        ),
        func=0xD60D,
        func_vuln=True,
        charge=0,
        eye_x=140,
        eye_y=110,
        flames=(),
        pickups=(),
        fight_frame=20,
        last_shot_frame=-99,
        a_prev=False,
    )
    assert "X" in btns_sup
    assert reason_sup == "phan_clean_fire_super"
    assert fired_sup

    # 6. Retreat guard shoots a floor flame directly ahead instead of walking into it.
    btns_rg, reason_rg, _ = clean_phantoon_step_action(
        _state(selected_item=WEAPON_BEAM, samus_x=160, samus_y=187, facing=8),
        func=0xD5E7,
        func_vuln=False,
        charge=10,
        eye_x=100,
        eye_y=80,
        flames=((0x9C29, 188, 175),),
        pickups=(),
        fight_frame=0,
        last_shot_frame=-99,
        a_prev=False,
    )
    assert btns_rg == ("RIGHT", "X")
    assert reason_rg == "phan_clean_retreat_shot"


def test_play_phantoon_clean_fight_and_exit_guards() -> None:
    from super_metroid.routes.rooms.wrecked_ship.phantoon_fight import (
        play_phantoon_clean_fight_and_exit,
    )

    with pytest.raises(RuntimeError, match="phantoon_clean_fight_and_exit"):
        play_phantoon_clean_fight_and_exit(_Session(_state(room_id=0xCA08)))


def test_phantoon_doppler_rng_and_wait_prediction() -> None:
    from super_metroid.combat.phantoon import (
        PhantoonNode,
        _APPEAR,
        _FADE,
        _HIDDEN,
        _next_rng,
        _predict_closed_wait,
    )

    # Bit-exact NextRandom ($80:8111) known transitions from Super Metroid sm_rev.
    assert _next_rng(0x0061) == 0x02F6
    assert _next_rng(0x0000) == 0x0111
    ram = bytearray(0x2000)
    # _APPEAR: fade_e=10, fc=1 -> remaining fade = 2*(15-10) - 1 = 9f, plus fig8 frames_to_window=60.
    ram[0x0FF0] = 10
    ram[0x05B6] = 1
    node_appear = PhantoonNode(2500, 99, 10, 1, 0, 120, 187, 0, _APPEAR, 140, 60, 0, 0x0061)
    assert _predict_closed_wait(ram, node_appear) == 69
    # _HIDDEN: deterministic analytical wait from rng + body_timer.
    node_hidden = PhantoonNode(1400, 58, 4, 1, 0, 120, 187, 0, _HIDDEN, 140, 0, 90, 0x1234)
    w_hidden = _predict_closed_wait(ram, node_hidden)
    assert w_hidden in (90 + 30 + 60, 90 + 30 + 360, 90 + 30 + 720)
    # _FADE: fade_e=15, fc=0 -> 0 fade frames + 120 hidden + 30 appear + timer.
    ram[0x0FF0] = 15
    ram[0x05B6] = 0
    node_fade = PhantoonNode(1400, 58, 4, 1, 0, 120, 187, 0, _FADE, 140, 0, 0, 0x1234)
    w_fade = _predict_closed_wait(ram, node_fade)
    assert w_fade in (150 + 60, 150 + 360, 150 + 720)


def test_phantoon_drop_supply_death_wait_and_exit_chunk() -> None:
    from super_metroid.combat.phantoon import (
        ADDR_PROJ_ID,
        ADDR_PROJ_ILIST,
        ADDR_PROJ_X,
        PICKUP_PROJ_ID,
        PhantoonNode,
        _CANCEL,
        _FIRE,
        _LEFT,
        _RUN,
        _UP,
        _Window,
        _death_wait_mask,
        _drop_supply,
        _exit_chunk,
        _unbiased_death_ok,
    )

    def _w(hp: int, bias: int) -> _Window:
        n = PhantoonNode(0, hp, 5, 0, 0, 120, 187, 0, 0xD678, 140, 0, 1, 0)
        return _Window(n, 120, 100, 1, 0, 0, 0, 0, bias, 0, 0, 0, 140, 0, 0, 0)

    assert _unbiased_death_ok(_w(50, 1))
    assert _unbiased_death_ok(_w(35, 0))
    assert not _unbiased_death_ok(_w(35, 1))
    assert not _unbiased_death_ok(_w(29, 0))

    ram = bytearray(0x2000)
    # Slot 0: Small Energy (+5), Slot 1: Big Energy (+20), Slot 2: Missile (+2), Slot 3: Super (+1), Slot 4: PB (+1)
    for idx, il in enumerate((0xED8D, 0xEDA3, 0xEDB9, 0xEDDD, 0xEDEB)):
        ram[ADDR_PROJ_ID + 2 * idx : ADDR_PROJ_ID + 2 * idx + 2] = PICKUP_PROJ_ID.to_bytes(2, "little")
        ram[ADDR_PROJ_ILIST + 2 * idx : ADDR_PROJ_ILIST + 2 * idx + 2] = il.to_bytes(2, "little")
        ram[ADDR_PROJ_X + 2 * idx : ADDR_PROJ_X + 2 * idx + 2] = (120).to_bytes(2, "little")
    assert _drop_supply(ram) == (25, 2, 1, 1)

    # _death_wait_mask cancels weapon first, then centers to x in [110, 122] facing left (4).
    ram[0x09D2] = 1
    assert _death_wait_mask(ram, 1) == _CANCEL
    ram[0x09D2] = 0
    ram[0x09C2] = 60
    ram[0x0AF6] = 150
    assert _death_wait_mask(ram, 2) == (_LEFT | _RUN)
    ram[0x0AF6] = 116
    ram[0x0A1E] = 8
    assert _death_wait_mask(ram, 3) == _LEFT
    ram[0x0A1E] = 4
    assert _death_wait_mask(ram, 4) == 0

    # _exit_chunk taps _FIRE on frame 0 only for rising-edge door shots.
    ch = _exit_chunk(10, 4)
    assert ch[0] & _FIRE
    assert all((m & _FIRE) == 0 for m in ch[1:])
    assert _UP != 0


def test_play_ws_basement_fast_entry_guards() -> None:
    from super_metroid.routes.rooms.wrecked_ship.ws_basement import (
        ROOM_WS_BASEMENT,
        play_ws_basement_fast_entry,
    )

    with pytest.raises(RuntimeError, match="ws_basement_fast_entry"):
        play_ws_basement_fast_entry(_Session(_state(room_id=0xCD13)))
    with pytest.raises(RuntimeError, match="Basement entry must have settled"):
        play_ws_basement_fast_entry(
            _Session(_state(room_id=ROOM_WS_BASEMENT, game_state=9))
        )
    with pytest.raises(RuntimeError, match="insufficient Gadora ammo"):
        play_ws_basement_fast_entry(
            _Session(_state(room_id=ROOM_WS_BASEMENT, game_state=8, missiles=2, super_missiles=0))
        )
