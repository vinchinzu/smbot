"""Unit tests for full-knowledge Kraid Super-spray policy (no emulator)."""

from __future__ import annotations

from dataclasses import replace

import numpy as np

from super_metroid.combat.kraid import (
    ROOM_KRAID,
    ROOM_VARIA,
    VARIA_MASK,
    KraidEvidence,
    KraidStrategy,
    KraidVariaEvidence,
    VariaEvidence,
    body_hp,
    fight_kraid_action,
)
from super_metroid.combat.protocol import wrap_kraid_as_boss_strategy
from super_metroid.ram import GameplayPhase, parse_state
from super_metroid.routes.skills.beam import live_drops

def _state(**overrides):
    ram = np.zeros(0x2000, dtype=np.uint8)
    base = parse_state(ram, frame=0)
    return replace(
        base,
        phase=GameplayPhase.ORDINARY_GAMEPLAY,
        room_id=ROOM_KRAID,
        **overrides,
    )

def test_body_hp_reads_enemy0() -> None:
    assert body_hp(_state(enemy0_hp=1000)) == 1000
    assert body_hp(_state(enemy0_hp=237, enemy0_x=475, enemy0_y=240)) == 237

def test_entry_lane_walks_right_when_near_door() -> None:
    """Doorway entry (~x=39) should walk right into the arena."""
    state = _state(samus_x=39, samus_y=395, enemy0_hp=1000)
    action = fight_kraid_action(state, frame_index=0)
    assert "RIGHT" in action

def test_too_far_right_backs_off() -> None:
    state = _state(samus_x=320, samus_y=395, enemy0_hp=800)
    action = fight_kraid_action(state, frame_index=0)
    assert "LEFT" in action

def test_mid_lane_faces_and_fires() -> None:
    strategy = KraidStrategy(fire_period=12, fire_hold_frames=6, jump_period=50, jump_hold_frames=10)
    state = _state(samus_x=120, samus_y=395, enemy0_hp=800)
    # Frame 0: jump + fire window.
    action = fight_kraid_action(state, frame_index=0, strategy=strategy)
    assert "RIGHT" in action
    assert "A" in action
    assert "X" in action
    # Frame 12: fire, no jump, dash allowed.
    action_fire = fight_kraid_action(state, frame_index=12, strategy=strategy)
    assert "RIGHT" in action_fire
    assert "X" in action_fire
    assert "A" not in action_fire
    assert "B" in action_fire

def test_low_hp_body_still_uses_spray_action() -> None:
    state = _state(samus_x=120, samus_y=395, enemy0_hp=1)
    action = fight_kraid_action(state, frame_index=0)
    assert "X" in action
    assert "RIGHT" in action

def test_zero_hp_body_dead_action_is_exit_oriented_not_fire() -> None:
    state = _state(samus_x=150, samus_y=395, enemy0_hp=0, pose=1)
    action = fight_kraid_action(state, frame_index=100, body_dead=True)
    assert "RIGHT" in action
    assert "X" not in action

def test_mid_arena_y_band_keeps_fire_or_horizontal_control() -> None:
    for y in (250, 320, 395, 460):
        state = _state(samus_x=120, samus_y=y, enemy0_hp=500)
        action = fight_kraid_action(state, frame_index=12)
        assert "X" in action or "RIGHT" in action

def test_offmap_idles() -> None:
    state = _state(samus_x=65000, samus_y=395, enemy0_hp=1000)
    assert fight_kraid_action(state, 0) == ()

def test_kraid_varia_evidence_success_flag() -> None:
    fight = KraidEvidence(
        start_frame=0,
        body_zero_frame=1321,
        boss_bit_frame=1520,
        end_frame=1520,
        peak_body_hp=1000,
        min_body_hp=0,
        action_frames=1520,
        final_body_hp=0,
        boss_bit_set=True,
        outcome="kraid_defeated",
    )
    varia = VariaEvidence(
        start_frame=1520,
        varia_room_frame=1635,
        collect_frame=1975,
        end_frame=2475,
        final_items=0x1105,
        final_room_id=ROOM_VARIA,
        samus_x=118,
        samus_y=127,
        outcome="varia_collected",
    )
    assert KraidVariaEvidence(fight=fight, varia=varia).to_dict()["success"] is True


def test_kraid_boss_strategy_protocol_smoke() -> None:
    strategy = wrap_kraid_as_boss_strategy()
    assert strategy.boss_id == "kraid"
    assert strategy.catalog.primary_weapon == "supers"
    assert strategy.catalog.max_hp == 1000
    assert strategy.entry.matches(_state())


def test_death_drops_are_classified_by_animation_range() -> None:
    """Pickup kinds measured on the ROM: the instruction pointer walks a range."""
    ram = np.zeros(0x2000, dtype=np.uint8)

    def put(address: int, value: int) -> None:
        ram[address], ram[address + 1] = value & 0xFF, value >> 8

    # mid-animation small energy, big energy, missiles, Supers, and a spent slot
    for slot, ilist in enumerate((0xED95, 0xEDAB, 0xEDC1, 0xEDE5, 0xECA7)):
        put(0x1997 + 2 * slot, 0xF337)
        put(0x1B47 + 2 * slot, ilist)
        put(0x1A4B + 2 * slot, 100 + slot)
        put(0x1A93 + 2 * slot, 380)
    assert live_drops(ram) == [(0, 100, 380), (0, 101, 380), (1, 102, 380), (2, 103, 380)]
