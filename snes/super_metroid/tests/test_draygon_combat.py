"""Unit tests for the development-only Draygon strategy (no emulator)."""

from __future__ import annotations

from dataclasses import replace

import numpy as np

from super_metroid.combat.draygon import (
    ROOM_DRAYGON,
    DraygonCleanConfig,
    DraygonStrategy,
    choose_short_charge_direction,
    classify_draygon_phase,
    draygon_gunk_clear_action,
    fight_draygon_action,
    predict_goop_y,
    select_shinespark_window,
    turrets_intact,
)
from super_metroid.combat.features import draygon_catalog
from super_metroid.combat.protocol import BossStrategy, wrap_draygon_as_boss_strategy
from super_metroid.ram import GameplayPhase, parse_state
from super_metroid.splice.route_policy import SKILL_REGISTRY, resolve_skill

def _state(**overrides):
    ram = np.zeros(0x2000, dtype=np.uint8)
    base = parse_state(ram, frame=0)
    return replace(
        base,
        phase=GameplayPhase.ORDINARY_GAMEPLAY,
        room_id=ROOM_DRAYGON,
        enemy0_spritemap=0xABCD,
        num_enemies=1,
        **overrides,
    )

def test_wrapper_is_pure_boss_strategy_for_draygon() -> None:
    strategy = wrap_draygon_as_boss_strategy()
    assert isinstance(strategy, BossStrategy)
    assert strategy.boss_id == "draygon"
    assert strategy.entry.room_id == ROOM_DRAYGON
    assert strategy.catalog == draygon_catalog()
    assert strategy.catalog.continuous_status == "deferred"

def test_active_enemy_action_faces_and_fires() -> None:
    state = _state(
        samus_x=100,
        enemy0_x=300,
        enemy0_y=200,
        enemy0_hp=6000,
    )
    action = fight_draygon_action(state, frame_index=0)
    assert "RIGHT" in action
    assert "X" in action

def test_defeated_enemy_returns_empty_actions() -> None:
    state = _state(enemy0_hp=0)
    assert fight_draygon_action(state, frame_index=0) == ()

def test_strategy_tuning_changes_fire_period() -> None:
    state = _state(samus_x=100, enemy0_x=300, enemy0_y=200, enemy0_hp=6000)
    strategy = DraygonStrategy(fire_period=5)
    assert "X" in fight_draygon_action(state, frame_index=0, strategy=strategy)
    assert "X" not in fight_draygon_action(state, frame_index=1, strategy=strategy)

def test_gunk_clear_is_noop_outside_contact_overlap() -> None:
    state = _state(
        samus_x=100,
        samus_y=100,
        enemy0_x=400,
        enemy0_y=100,
        enemy0_hp=6000,
    )
    assert draygon_gunk_clear_action(state, frame_index=0) == ()

def test_gunk_clear_jumps_away_and_fires_on_cadence() -> None:
    state = _state(
        samus_x=100,
        samus_y=100,
        enemy0_x=120,
        enemy0_y=100,
        enemy0_hp=6000,
    )
    strategy = DraygonStrategy(fire_period=3)
    assert draygon_gunk_clear_action(state, frame_index=0, strategy=strategy) == (
        "LEFT",
        "A",
        "X",
    )
    assert draygon_gunk_clear_action(state, frame_index=1, strategy=strategy) == (
        "LEFT",
        "A",
    )

def test_gunk_clear_escapes_left_when_enemy_is_left() -> None:
    state = _state(
        samus_x=200,
        samus_y=100,
        enemy0_x=180,
        enemy0_y=100,
        enemy0_hp=6000,
    )
    assert draygon_gunk_clear_action(state, frame_index=0)[:2] == ("RIGHT", "A")

def test_gunk_clear_is_empty_after_body_defeat() -> None:
    state = _state(
        samus_x=100,
        samus_y=100,
        enemy0_x=120,
        enemy0_y=100,
        enemy0_hp=0,
    )
    assert draygon_gunk_clear_action(state, frame_index=0) == ()


def test_classify_draygon_phase_covers_all_bank_a5_states() -> None:
    assert classify_draygon_phase(0x871B) == "intro"
    assert classify_draygon_phase(0x878B) == "intro"
    assert classify_draygon_phase(0x88B1) == "swoop_lr_desc"
    assert classify_draygon_phase(0x8951) == "swoop_lr_asc"
    assert classify_draygon_phase(0x8A00) == "swoop_rl_desc"
    assert classify_draygon_phase(0x8A90) == "swoop_rl_asc"
    assert classify_draygon_phase(0x8BAE) == "goop_l"
    assert classify_draygon_phase(0x8D30) == "goop_r"
    assert classify_draygon_phase(0x8C33) == "goop_leave"
    assert classify_draygon_phase(0x8DB2) == "goop_leave"
    assert classify_draygon_phase(0x8E19) == "chase"
    assert classify_draygon_phase(0x8F1E) == "grab"
    assert classify_draygon_phase(0x90D4) == "grab"
    assert classify_draygon_phase(0x9154) == "post_grab"
    assert classify_draygon_phase(0x9185) == "dying"
    assert classify_draygon_phase(0x92AB) == "dying"


def test_predict_goop_y_matches_bank_a0_cosine_extrema() -> None:
    assert predict_goop_y(0, lead_frames=0) == 416
    assert predict_goop_y(64, lead_frames=0) == 384
    assert predict_goop_y(128, lead_frames=0) == 352
    assert predict_goop_y(192, lead_frames=0) == 384


def test_choose_short_charge_direction_moves_away_from_next_swoop() -> None:
    # After L->R ascent, next attack arrives from right -> charge LEFT if room exists
    assert choose_short_charge_direction("swoop_lr_asc", 350) == "LEFT"
    assert choose_short_charge_direction("swoop_lr_asc", 120) == "RIGHT"
    # After R->L ascent, next attack arrives from left -> charge RIGHT if room exists
    assert choose_short_charge_direction("swoop_rl_asc", 120) == "RIGHT"
    assert choose_short_charge_direction("swoop_rl_asc", 360) == "LEFT"


def test_select_shinespark_window_guards_separation_timer_and_goop() -> None:
    assert select_shinespark_window("swoop_lr_desc", 385, 115, 300, 95, 0, False) == ("LEFT", 345)
    assert select_shinespark_window("swoop_lr_desc", 300, 150, 300, 95, 0, False) is None
    assert select_shinespark_window("swoop_rl_desc", 120, 390, 290, 95, 0, False) == ("RIGHT", 345)
    assert select_shinespark_window("swoop_rl_desc", 120, 390, 290, 20, 0, False) is None
    # Goop R fires RIGHT when clear of nearby goop, blocks when goop is in jump arc
    win = select_shinespark_window("goop_r", 150, 360, 384, 80, 64, False)
    assert win is not None and win[0] == "RIGHT" and 325 <= win[1] <= 365
    assert select_shinespark_window("goop_r", 150, 360, 384, 80, 64, True) is None


def test_turrets_intact_distinguishes_flashing_from_broken_sparking_loop() -> None:
    ram = np.zeros(0x2000, dtype=np.uint8)
    # Place 3 turret PLMs in slots 0..2: TR broken (0xDDF2), BR flashing (0xDDEC), BL idle (0xDCEA)
    # PLM arrays: ID $1C37, block_idx $1C87 (room width 32 tiles -> x=col*16+8, y=row*16+8), inst $1D27
    def put_plm(slot: int, plm_id: int, px: int, py: int, inst: int) -> None:
        blk = ((py // 16) * 32 + (px // 16)) * 2
        for base, val in ((0x1C37, plm_id), (0x1C87, blk), (0x1D27, inst)):
            ram[base + 2 * slot] = val & 0xFF
            ram[base + 2 * slot + 1] = (val >> 8) & 0xFF

    ram[0x07A5] = 32  # room width in blocks
    put_plm(0, 0xDF71, 472, 248, 0xDDF2)  # TR permanently sparking
    put_plm(1, 0xDF71, 472, 344, 0xDDEC)  # BR hit-flashing (still intact!)
    put_plm(2, 0xDF59, 40, 296, 0xDCEA)   # BL idle intact
    assert turrets_intact(ram) == {"TR": False, "BR": True, "BL": True}


def test_draygon_and_space_jump_skills_registered() -> None:
    for sid in ("maridia.draygon_clean", "maridia.space_jump_pickup"):
        assert sid in SKILL_REGISTRY
        fn, resolved = resolve_skill(sid)
        assert callable(fn) and resolved == sid
    cfg = DraygonCleanConfig()
    assert cfg.min_exit_missiles == 5 and cfg.break_br_turret is False
