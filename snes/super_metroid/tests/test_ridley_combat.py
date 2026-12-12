"""Unit tests for the development-only Ridley strategy (no emulator)."""

from __future__ import annotations

from dataclasses import replace

import numpy as np

from super_metroid.combat.ridley import (
    DROP_BIG_ENERGY,
    DROP_POWER_BOMB,
    DROP_SMALL_ENERGY,
    DROP_SUPER_MISSILE,
    ROOM_RIDLEY,
    RidleyEvidence,
    RidleyStrategy,
    ensure_plasma_equipped,
    fight_ridley_action,
    predict_c551_drops,
    sim_c538_duration,
    sm_rng_step,
)
from super_metroid.ram import GameplayPhase, parse_state

def _state(**overrides):
    ram = np.zeros(0x2000, dtype=np.uint8)
    base = parse_state(ram, frame=0)
    return replace(
        base,
        phase=GameplayPhase.ORDINARY_GAMEPLAY,
        room_id=ROOM_RIDLEY,
        enemy0_spritemap=0xABCD,
        num_enemies=1,
        **overrides,
    )

def test_active_enemy_action_faces_and_fires_sometimes() -> None:
    state = _state(samus_x=100, enemy0_x=300, enemy0_y=200, enemy0_hp=18000)
    strategy = RidleyStrategy(fire_period=3)
    actions = [fight_ridley_action(state, frame, strategy) for frame in range(3)]
    assert any("RIGHT" in action for action in actions)
    assert any("X" in action for action in actions)

def test_defeated_enemy_returns_empty_actions() -> None:
    state = _state(enemy0_hp=0)
    assert fight_ridley_action(state, frame_index=0) == ()

def test_evidence_dict_keys_are_stable() -> None:
    evidence = RidleyEvidence(
        start_frame=10,
        body_zero_frame=80,
        boss_bit_frame=90,
        end_frame=90,
        peak_body_hp=18000,
        min_body_hp=0,
        action_frames=80,
        final_body_hp=0,
        boss_bit_set=True,
        outcome="ridley_defeated",
    )
    assert set(evidence.to_dict()) == {
        "start_frame",
        "body_zero_frame",
        "boss_bit_frame",
        "end_frame",
        "peak_body_hp",
        "min_body_hp",
        "action_frames",
        "final_body_hp",
        "boss_bit_set",
        "outcome",
    }

def test_active_enemy_action_becomes_empty_at_hp_zero() -> None:
    active = _state(samus_x=100, enemy0_x=300, enemy0_hp=1)
    assert "X" in fight_ridley_action(active, frame_index=0)
    assert fight_ridley_action(replace(active, enemy0_hp=0), frame_index=0) == ()


def test_ridley_prng_and_c538_carry_model() -> None:
    # Exact $80:8111 step and $A6:C538 carry duration verified against ROM traces.
    assert sm_rng_step(0x3110) == 0xF661
    assert sim_c538_duration(193, 19200, 309, 61440, 135, 64759) == 115
    assert sim_c538_duration(169, 56320, 358, 39168, 417, 64847) == 115


def test_predict_c551_drops_respects_low_energy_hysteresis_and_missile_weights() -> None:
    # At E<30, $86:F136 forces 100% energy drops (0 PB, 0 Super).
    low_e = predict_c551_drops(0xCC57, energy=25, max_energy=399, supers=3, power_bombs=0)
    assert len(low_e) == 16
    assert all(kd in (DROP_SMALL_ENERGY, DROP_BIG_ENERGY) for kd, _, _ in low_e)

    # In the [30, 49] hysteresis band, low_energy_flag=False still rolls normal PB/Super drops.
    mid_normal = predict_c551_drops(
        0xCC57, energy=48, max_energy=399, missiles=19, max_missiles=20, supers=3, power_bombs=0, low_energy_flag=False
    )
    mid_low = predict_c551_drops(
        0xCC57, energy=48, max_energy=399, missiles=19, max_missiles=20, supers=3, power_bombs=0, low_energy_flag=True
    )
    assert any(kd in (DROP_POWER_BOMB, DROP_SUPER_MISSILE) for kd, _, _ in mid_normal)
    assert all(kd in (DROP_SMALL_ENERGY, DROP_BIG_ENERGY) for kd, _, _ in mid_low)

    # $86:F106 missile weight is binary (missiles < max_missiles): M=19/20 and M=0/20 roll identically.
    d19 = predict_c551_drops(0xCC57, energy=250, max_energy=399, missiles=19, max_missiles=20, supers=3, power_bombs=0)
    d0 = predict_c551_drops(0xCC57, energy=250, max_energy=399, missiles=0, max_missiles=20, supers=3, power_bombs=0)
    assert d19 == d0


def test_ensure_plasma_equipped_noop_when_already_equipped_or_uncollected() -> None:
    class _StubEnv:
        def __init__(self, collected: int, equipped: int) -> None:
            self._ram = bytearray(0x2000)
            self._ram[0x09A8:0x09AA] = collected.to_bytes(2, "little")
            self._ram[0x09A6:0x09A8] = equipped.to_bytes(2, "little")
            self.steps = 0

        def get_ram(self) -> bytes:
            return bytes(self._ram)

        def step(self, _act) -> None:
            self.steps += 1

    env_eq = _StubEnv(0x100F, 0x100B)
    acts: list = []
    assert ensure_plasma_equipped(env_eq, acts) == 0
    assert env_eq.steps == 0 and acts == []

    env_uncol = _StubEnv(0x1007, 0x1007)
    assert ensure_plasma_equipped(env_uncol, acts) == 0
    assert env_uncol.steps == 0 and acts == []


def test_autopilot_dispatcher_plan_choice() -> None:
    from super_metroid.combat.ridley import choose_plan

    assert choose_plan(_state(health=303, super_missiles=9)).opener_supers == 6
    assert choose_plan(_state(health=303, super_missiles=7)).opener_supers == 4
    assert choose_plan(_state(health=303, super_missiles=4)).name == "charge_only"
    assert choose_plan(_state(health=303, super_missiles=0)).opener_supers == 0
    assert choose_plan(_state(health=90, super_missiles=9)).name == "low_health"


def test_autopilot_drop_targets_follow_downstream_needs() -> None:
    from types import SimpleNamespace

    from super_metroid.combat.ridley import ResourceTargets, RidleyAutopilot

    drops = [(DROP_POWER_BOMB, 100, 340), (DROP_SUPER_MISSILE, 120, 350), (DROP_SMALL_ENERGY, 90, 330), (8, 80, 330)]
    me = SimpleNamespace(targets=ResourceTargets())
    want = RidleyAutopilot.wanted_drops(me, _state(health=250, power_bombs=2, super_missiles=1), drops)
    assert {d[0] for d in want} == {DROP_POWER_BOMB, DROP_SUPER_MISSILE}  # no missiles, no energy at E250
    want = RidleyAutopilot.wanted_drops(me, _state(health=40, power_bombs=5, super_missiles=3), drops)
    assert {d[0] for d in want} == {DROP_SMALL_ENERGY}


def test_autopilot_fast_path_fingerprint_schema() -> None:
    from super_metroid.combat.ridley import FAST_PATH_FINGERPRINT

    names = [n for n, _ in FAST_PATH_FINGERPRINT]
    assert len(names) == len(set(names)) == 24
    for required in ("samus_x_sub", "rng", "ridley_ai", "ridley_hp", "supers", "power_bombs", "beams", "charge"):
        assert required in names


def test_ridley_rom_hitboxes_decode() -> None:
    import pytest

    from super_metroid.combat.ridley import enemy_hitboxes
    from super_metroid.paths import SHARED_ROM

    if not SHARED_ROM.is_file():
        pytest.skip("ROM not present")
    boxes = enemy_hitboxes(0xA6, 0xE9A5)  # hover spritemap measured in Ridley's room
    assert boxes == ((-25, 12, 2, 24), (9, 5, 22, 16), (-29, -22, -2, 21), (-9, -49, 14, -11), (15, -19, 27, -4))
    assert enemy_hitboxes(0xA6, 0x0000) == ()
