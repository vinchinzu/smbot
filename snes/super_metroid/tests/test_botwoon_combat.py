"""Unit tests for Botwoon strategies and Clean reactive skill (no emulator)."""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest

from super_metroid.combat import botwoon
from super_metroid.combat.botwoon import (
    ADDR_BEAM_CHARGE,
    ADDR_ENEMY0_FUNC,
    ADDR_ENEMY0_HP,
    ADDR_ENEMY0_PROPS,
    ADDR_ENEMY0_X,
    ADDR_ENEMY0_Y,
    BODY_HIDDEN_ILIST,
    BOTWOON_BOSS_BIT,
    BOTWOON_FLOOR_Y,
    BOTWOON_WALL_X,
    PICKUP_SPENT_ILIST,
    PROJ_BOTWOON_BODY,
    PROJ_BOTWOON_SPIT,
    ROOM_BOTWOON,
    WEAPON_BEAM,
    WEAPON_MISSILES,
    WEAPON_SUPERS,
    BotwoonCleanConfig,
    BotwoonEvidence,
    BotwoonRamSnapshot,
    BotwoonStrategy,
    _BotwoonStepMemory,
    botwoon_boss_bit_set,
    clean_botwoon_step_action,
    fight_botwoon_action,
    play_botwoon_clean_fight_and_exit,
    play_botwoon_fight,
    read_botwoon_ram,
)
from super_metroid.combat.primitives import (
    ADDR_PROJ_ID,
    ADDR_PROJ_ILIST,
    ADDR_PROJ_X,
    ADDR_PROJ_Y,
    PICKUP_PROJ_ID,
)
from super_metroid.combat.protocol import wrap_botwoon_as_boss_strategy
from super_metroid.ram import GameplayPhase, parse_state


def _state(**overrides):
    ram = np.zeros(0x2000, dtype=np.uint8)
    base = parse_state(ram, frame=0)
    values = {
        "phase": GameplayPhase.ORDINARY_GAMEPLAY,
        "room_id": ROOM_BOTWOON,
        "game_state": 8,
        "samus_x": BOTWOON_WALL_X,
        "samus_y": BOTWOON_FLOOR_Y,
        "pose": 2,
        "facing": 4,
        "health": 286,
        "max_health": 399,
        "missiles": 16,
        "max_missiles": 20,
        "super_missiles": 4,
        "max_super_missiles": 5,
        "power_bombs": 2,
        "max_power_bombs": 5,
        "selected_item": WEAPON_BEAM,
        "enemy0_spritemap": 0xABCD,
        "enemy0_hp": 3000,
        "num_enemies": 1,
    }
    values.update(overrides)
    return replace(base, **values)


def _snap(**overrides) -> BotwoonRamSnapshot:
    values = {
        "boss_x": 128,
        "boss_y": 176,
        "props": 0x2800,
        "vulnerable": True,
        "boss_hp": 3000,
        "ai2": 0x0018,
        "ai3": 0x99E4,
        "func": 0x9EE0,
        "peeking": True,
        "charge": 0,
        "body_segments": (),
        "spits": (),
        "pickups": (),
        "boss_bit": False,
        "wall_open": False,
    }
    values.update(overrides)
    return BotwoonRamSnapshot(**values)


class _Session:
    """Deterministic session double for bounded Botwoon evidence tests."""

    def __init__(self, state):
        self.state = state
        self.frame = state.frame
        self.actions = []
        self.env = None

    def step(self, action, reason):
        self.actions.append((action, reason))
        self.frame += 1
        self.state = replace(self.state, frame=self.frame)
        return self.state


def test_active_enemy_action_faces_and_fires() -> None:
    state = _state(samus_x=100, enemy0_x=300, enemy0_y=200, enemy0_hp=1500)
    action = fight_botwoon_action(state, frame_index=0)
    assert "RIGHT" in action
    assert "X" in action


def test_kite_prefers_distance_band() -> None:
    strategy = BotwoonStrategy(min_range=100, max_range=200, jump_range=0)
    far = _state(samus_x=100, enemy0_x=350, enemy0_hp=1500)
    near = _state(samus_x=100, enemy0_x=120, enemy0_hp=1500)
    in_band = _state(samus_x=100, enemy0_x=220, enemy0_hp=1500)

    assert "RIGHT" in fight_botwoon_action(far, 1, strategy)
    assert "LEFT" in fight_botwoon_action(near, 1, strategy)
    assert fight_botwoon_action(in_band, 1, strategy) == ("RIGHT",)


def test_defeated_enemy_returns_empty_actions() -> None:
    state = _state(enemy0_hp=0)
    assert fight_botwoon_action(state, frame_index=0) == ()


def test_timeout_evidence_has_explicit_label_and_hp_extrema() -> None:
    session = _Session(
        _state(enemy0_hp=1500, selected_item=2, max_super_missiles=5)
    )
    evidence = play_botwoon_fight(
        session,
        strategy=BotwoonStrategy(max_fight_frames=3),
    )

    assert evidence.outcome == "botwoon_timeout"
    assert evidence.peak_enemy_hp == 1500
    assert evidence.min_enemy_hp == 1500
    assert evidence.final_enemy_hp == 1500
    assert evidence.action_frames == 3


def test_botwoon_evidence_dict_captures_hp_extrema() -> None:
    evidence = BotwoonEvidence(
        start_frame=10,
        defeat_frame=40,
        boss_bit_frame=41,
        end_frame=41,
        peak_enemy_hp=1500,
        min_enemy_hp=0,
        action_frames=31,
        final_enemy_hp=0,
        boss_bit_set=True,
        outcome="botwoon_defeated",
    )

    payload = evidence.to_dict()
    assert payload["peak_enemy_hp"] == 1500
    assert payload["min_enemy_hp"] == 0
    assert payload["outcome"] == "botwoon_defeated"


def test_wrapper_boss_id_and_entry_room() -> None:
    strategy = wrap_botwoon_as_boss_strategy()
    assert strategy.boss_id == "botwoon"
    assert strategy.entry.room_id == ROOM_BOTWOON


def test_read_botwoon_ram_filters_hidden_body_and_spent_pickups() -> None:
    ram = np.zeros(0x2000, dtype=np.uint8)

    def put(addr: int, value: int) -> None:
        ram[addr] = value & 0xFF
        ram[addr + 1] = (value >> 8) & 0xFF

    put(ADDR_ENEMY0_X, 160)
    put(ADDR_ENEMY0_Y, 96)
    put(ADDR_ENEMY0_PROPS, 0x2800)
    put(ADDR_ENEMY0_HP, 2400)
    put(ADDR_ENEMY0_FUNC, 0x9EE0)
    put(ADDR_BEAM_CHARGE, 60)

    # Slot 0: active spit
    put(ADDR_PROJ_ID + 0, PROJ_BOTWOON_SPIT)
    put(ADDR_PROJ_X + 0, 180)
    put(ADDR_PROJ_Y + 0, 140)
    # Slot 5: hidden body segment (ignored)
    put(ADDR_PROJ_ID + 10, PROJ_BOTWOON_BODY)
    put(ADDR_PROJ_X + 10, 120)
    put(ADDR_PROJ_Y + 10, 130)
    put(ADDR_PROJ_ILIST + 10, BODY_HIDDEN_ILIST)
    # Slot 6: emerged body segment (kept)
    put(ADDR_PROJ_ID + 12, PROJ_BOTWOON_BODY)
    put(ADDR_PROJ_X + 12, 110)
    put(ADDR_PROJ_Y + 12, 160)
    put(ADDR_PROJ_ILIST + 12, 0xE863)
    # Slot 1: live big-energy drop (kept), slot 2: spent drop (ignored)
    put(ADDR_PROJ_ID + 2, PICKUP_PROJ_ID)
    put(ADDR_PROJ_X + 2, 150)
    put(ADDR_PROJ_Y + 2, 170)
    put(ADDR_PROJ_ILIST + 2, 0xEDA7)
    put(ADDR_PROJ_ID + 4, PICKUP_PROJ_ID)
    put(ADDR_PROJ_X + 4, 140)
    put(ADDR_PROJ_Y + 4, 175)
    put(ADDR_PROJ_ILIST + 4, PICKUP_SPENT_ILIST)

    class _Env:
        def get_ram(self):
            return ram

    snap = read_botwoon_ram(_Env())
    assert snap.vulnerable is True
    assert snap.peeking is True
    assert snap.boss_hp == 2400
    assert snap.charge == 60
    assert snap.body_segments == ((110, 160),)
    assert snap.spits == ((0, 180, 140),)
    assert snap.pickups == ((0xEDA7, 150, 170),)


def test_clean_botwoon_step_action_reactive_states() -> None:
    cfg = BotwoonCleanConfig()

    # 1. Entry sprints to right wall without holding X (clean left turn on moonwalk=1).
    btns, why = clean_botwoon_step_action(
        _state(samus_x=60, facing=8),
        _snap(vulnerable=False, props=0x2C00),
        _BotwoonStepMemory(),
        0,
        cfg,
    )
    assert btns == ("RIGHT", "B")
    assert why == "botwoon_to_right_wall"

    # 2. Hidden behind wall at right wall: cancels to beam and pre-charges.
    btns, why = clean_botwoon_step_action(
        _state(selected_item=WEAPON_MISSILES),
        _snap(vulnerable=False, props=0x2C00),
        _BotwoonStepMemory(),
        10,
        cfg,
    )
    assert btns == ("Y",)
    assert why == "botwoon_hide_beam"

    btns, why = clean_botwoon_step_action(
        _state(selected_item=WEAPON_BEAM),
        _snap(vulnerable=False, props=0x2C00, boss_x=128, boss_y=176),
        _BotwoonStepMemory(),
        11,
        cfg,
    )
    assert "X" in btns
    assert why == "botwoon_hide_precharge"

    # 3. Charged beam aligned with right hole (224,144): pre-aims UP+X, then releases UP.
    mem = _BotwoonStepMemory(prev_bx=224, prev_by=144)
    btns_pre, why_pre = clean_botwoon_step_action(
        _state(pose=2),
        _snap(boss_x=224, boss_y=144, charge=60),
        mem,
        20,
        cfg,
    )
    assert btns_pre == ("UP", "X")
    assert why_pre == "botwoon_preaim_charged"

    btns_rel, why_rel = clean_botwoon_step_action(
        _state(pose=4),
        _snap(boss_x=224, boss_y=144, charge=60),
        mem,
        21,
        cfg,
    )
    assert btns_rel == ("UP",)
    assert why_rel == "botwoon_release_charged"

    # 4. Ammo reserves: at S==super_reserve and M==missile_reserve, stays on beam charge.
    btns_res, why_res = clean_botwoon_step_action(
        _state(super_missiles=cfg.super_reserve, missiles=cfg.missile_reserve, selected_item=WEAPON_BEAM),
        _snap(boss_x=128, boss_y=176, charge=10),
        _BotwoonStepMemory(prev_bx=128, prev_by=176),
        30,
        cfg,
    )
    assert "X" in btns_res
    assert why_res == "botwoon_charge_beam"

    # 5. Incoming low spit triggers jump dodge when sky is clear.
    mem_spit = _BotwoonStepMemory(
        prev_bx=128,
        prev_by=176,
        prev_spits={0: (188, 184)},
        spit_vel={0: (2.0, 0.0)},
    )
    btns_spit, why_spit = clean_botwoon_step_action(
        _state(),
        _snap(spits=((0, 190, 184),), charge=30),
        mem_spit,
        40,
        cfg,
    )
    assert "A" in btns_spit
    assert why_spit == "botwoon_dodge_spit_jump"

    # 6. Post-kill: steps clear of falling corpse, harvests drops, exits east when wall opens.
    mem_dead = _BotwoonStepMemory(prev_bx=236, prev_by=150, kill_frame=100)
    btns_corpse, why_corpse = clean_botwoon_step_action(
        _state(samus_x=234),
        _snap(boss_hp=0, vulnerable=False, boss_x=236, boss_y=155, wall_open=False),
        mem_dead,
        150,
        cfg,
    )
    assert btns_corpse == ("LEFT", "B")
    assert why_corpse == "botwoon_avoid_corpse"

    btns_drop, why_drop = clean_botwoon_step_action(
        _state(samus_x=200, health=250),
        _snap(boss_hp=0, vulnerable=False, pickups=((0xEDA7, 160, 184),), wall_open=False),
        mem_dead,
        300,
        cfg,
    )
    assert btns_drop == ("LEFT", "B")
    assert why_drop == "botwoon_harvest_drop"

    btns_exit, why_exit = clean_botwoon_step_action(
        _state(samus_x=265),
        _snap(boss_hp=0, vulnerable=False, wall_open=True, boss_bit=True),
        mem_dead,
        450,
        cfg,
    )
    assert "RIGHT" in btns_exit and "B" in btns_exit and "A" in btns_exit
    assert why_exit == "botwoon_exit_east"


def test_botwoon_clean_guards_and_boss_bit() -> None:
    from super_metroid.routes.rooms.maridia.entry import play_botwoon_clean_room

    bits = (0, 0, 0, 0, BOTWOON_BOSS_BIT, 0, 0, 0)
    assert botwoon_boss_bit_set(_Session(_state(boss_bits=bits)))
    assert not botwoon_boss_bit_set(_Session(_state()))

    with pytest.raises(RuntimeError, match="botwoon_clean"):
        play_botwoon_clean_fight_and_exit(_Session(_state(room_id=0xD617)))
    with pytest.raises(RuntimeError, match="botwoon_clean_room"):
        play_botwoon_clean_room(_Session(_state(room_id=0xD617)))


@pytest.mark.parametrize(("missiles", "supers", "want"), [(16, 4, (8, 3)), (5, 1, (5, 1))])
def test_stocked_botwoon_reserves_never_exceed_what_samus_brought(monkeypatch, missiles, supers, want) -> None:
    seen = {}

    def fight(session, *, config):
        seen["reserves"] = (config.missile_reserve, config.super_reserve)
        return session.state

    monkeypatch.setattr(botwoon, "play_botwoon_clean_fight_and_exit", fight)
    botwoon.play_botwoon_stocked(SimpleNamespace(state=SimpleNamespace(missiles=missiles, super_missiles=supers)))
    assert seen["reserves"] == want

