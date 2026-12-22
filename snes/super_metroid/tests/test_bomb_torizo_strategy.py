"""Unit tests for the full-knowledge Bomb Torizo action strategy."""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pytest

from super_metroid.combat.bomb_torizo import (
    ROOM_BOMB_TORIZO,
    SPAWN_SPRITEMAP,
    STATUE_SPRITEMAP,
    BombTorizoEvidence,
    BombTorizoStrategy,
    fight_bomb_torizo_action,
)
from super_metroid.combat.protocol import wrap_bomb_torizo_as_boss_strategy
from super_metroid.ram import GameplayPhase, parse_state

def _state(**overrides):
    ram = np.zeros(0x2000, dtype=np.uint8)
    base = parse_state(ram, frame=0)
    values = {
        "phase": GameplayPhase.ORDINARY_GAMEPLAY,
        "room_id": ROOM_BOMB_TORIZO,
        "enemy0_x": 200,
        "enemy0_y": 188,
        "enemy0_hp": 800,
        "enemy0_spritemap": 0xAA12,
        "num_enemies": 1,
    }
    values.update(overrides)
    return replace(
        base,
        **values,
    )

def test_statue_spritemap_seeks_activation() -> None:
    state = _state(enemy0_spritemap=STATUE_SPRITEMAP, samus_x=81)

    assert fight_bomb_torizo_action(state, frame_index=0) == ("RIGHT",)

def test_spawn_spritemap_seeks_activation() -> None:
    state = _state(enemy0_spritemap=SPAWN_SPRITEMAP, samus_x=81)

    assert fight_bomb_torizo_action(state, frame_index=0) == ("RIGHT",)

def test_active_fight_retreats_when_too_close() -> None:
    state = _state(samus_x=150, enemy0_x=200)

    action = fight_bomb_torizo_action(state, frame_index=1)

    assert "LEFT" in action
    assert "RIGHT" not in action

def test_active_fight_approaches_when_too_far() -> None:
    state = _state(samus_x=50, enemy0_x=200)

    action = fight_bomb_torizo_action(state, frame_index=1)

    assert "RIGHT" in action
    assert "LEFT" not in action

def test_mid_range_fires_on_fire_period_frames() -> None:
    strategy = BombTorizoStrategy(fire_period=3, jump_period=50, jump_hold_frames=0)
    state = _state(samus_x=100, enemy0_x=200)

    firing = fight_bomb_torizo_action(state, frame_index=0, strategy=strategy)
    cooldown = fight_bomb_torizo_action(state, frame_index=1, strategy=strategy)

    assert "RIGHT" in firing
    assert "X" in firing
    assert "RIGHT" in cooldown
    assert "X" not in cooldown

def test_zero_enemy_hp_returns_idle_actions() -> None:
    state = _state(enemy0_hp=0)

    assert fight_bomb_torizo_action(state, frame_index=0) == ()
    assert fight_bomb_torizo_action(state, frame_index=1) == ()

def test_evidence_to_dict_keys_are_stable() -> None:
    evidence = BombTorizoEvidence(
        start_frame=100,
        activation_seen=True,
        defeat_frame=250,
        end_frame=300,
        peak_hp=800,
        min_enemy_hp=0,
        action_frames=200,
        final_enemy_hp=0,
        outcome="bomb_torizo_defeated",
        boss_bit_frame=280,
    )

    assert set(evidence.to_dict()) == {
        "start_frame",
        "activation_seen",
        "defeat_frame",
        "boss_bit_frame",
        "end_frame",
        "peak_hp",
        "min_enemy_hp",
        "action_frames",
        "final_enemy_hp",
        "outcome",
    }

def test_strategy_defaults_are_clean_economy_kite() -> None:
    """Clean low-ammo defaults: wider band + longer jump holds."""
    strategy = BombTorizoStrategy()

    assert strategy.min_range >= 100
    assert strategy.max_range >= 160
    assert strategy.jump_hold_frames >= 28
    assert strategy.jump_period <= 40
    assert strategy.max_fight_frames >= 12_000

def test_open_bus_boss_bits_do_not_idle_active_fight() -> None:
    """Low-WRAM open-bus boss_bits must not suppress fire (enemy_defeated trap)."""
    # features_from_state would mark defeated if boss_bits[0] & 0x04 — open bus
    # often has 0xFF. Action path keys on enemy0_hp only.
    state = _state(
        samus_x=100,
        enemy0_x=200,
        enemy0_hp=800,
        boss_bits=(255, 0, 255, 0, 255, 0, 255, 0),
    )
    action = fight_bomb_torizo_action(state, frame_index=0)
    assert "X" in action
    assert action != ()

def test_bomb_torizo_boss_strategy_adapter_imports() -> None:
    strategy = wrap_bomb_torizo_as_boss_strategy()

    assert strategy.boss_id == "bomb_torizo"
    assert strategy.catalog.room_id == ROOM_BOMB_TORIZO
    assert strategy.entry.room_id == ROOM_BOMB_TORIZO


def test_pickup_action_arm_pumps_deselects_and_retries_hop() -> None:
    from super_metroid.combat.bomb_torizo import _pickup_action

    # Odd tick grounded before pedestal -> RIGHT + B + L arm-pump; deselects weapon on even tick
    s0 = _state(samus_x=60, samus_y=187, selected_item=1)
    act0, jf0 = _pickup_action(s0, tick=0, jump_start=None)
    assert "Y" in act0 and "RIGHT" in act0 and "B" in act0 and "L" not in act0 and jf0 is None

    act1, jf1 = _pickup_action(s0, tick=1, jump_start=None)
    assert "RIGHT" in act1 and "B" in act1 and "L" in act1 and jf1 is None

    # Approaching orb at x=165 grounded -> shoots X on even tick and starts short hop
    s1 = _state(samus_x=165, samus_y=187, selected_item=0)
    act2, jf2 = _pickup_action(s1, tick=20, jump_start=None)
    assert "X" in act2 and "A" in act2 and jf2 == 20

    # After landing back on floor past hold window, jump_start resets for retry
    act3, jf3 = _pickup_action(s1, tick=28, jump_start=20)
    assert "A" not in act3 and jf3 is None


def test_missile_fire_ready_respects_flash_and_active_missile_slot() -> None:
    from super_metroid.combat.bomb_torizo import (
        _ADDR_ENEMY0_FLASH,
        _ADDR_SAMUS_PROJ_TYPE,
        _missile_fire_ready,
    )

    ram = np.zeros(0x2000, dtype=np.uint8)
    # Close range (dx=24 -> lead=0), flash=0, grounded -> ready
    assert _missile_fire_ready(ram, dx=24, samus_y=187, tick=20, last_mf=10) is True
    # Too high airborne (y<152) -> blocked so missile won't sail over Torizo
    assert _missile_fire_ready(ram, dx=64, samus_y=140, tick=20, last_mf=10) is False
    # Flash still active above lead (dx=64 -> lead=5; flash=8 > 5) -> blocked
    ram[_ADDR_ENEMY0_FLASH] = 8
    assert _missile_fire_ready(ram, dx=64, samus_y=187, tick=20, last_mf=10) is False
    # Flash within flight lead (flash=4 <= 5) -> ready
    ram[_ADDR_ENEMY0_FLASH] = 4
    assert _missile_fire_ready(ram, dx=64, samus_y=187, tick=20, last_mf=10) is True
    # Missile already in flight ($0C18 bit 0x0100) -> blocked
    ram[_ADDR_SAMUS_PROJ_TYPE + 1] = 0x01
    assert _missile_fire_ready(ram, dx=64, samus_y=187, tick=20, last_mf=10) is False


def test_orb_aim_and_drop_readers_parse_ram_cleanly() -> None:
    from super_metroid.combat.bomb_torizo import (
        _ADDR_PROJ_DROP_KIND,
        _DROP_KIND_MISSILE,
        _DROP_SPENT_ILIST,
        _EPROJ_ORB_ID,
        _chase_drop_buttons,
        _orb_aim_button,
        _read_torizo_drops,
        _read_torizo_orbs,
    )
    from super_metroid.combat.primitives import (
        ADDR_PROJ_ID,
        ADDR_PROJ_ILIST,
        ADDR_PROJ_X,
        ADDR_PROJ_Y,
        PICKUP_PROJ_ID,
    )

    assert _orb_aim_button(25, aim_up_only=False) == "R"
    assert _orb_aim_button(25, aim_up_only=True) == "UP"
    assert _orb_aim_button(-25, aim_up_only=False) == "UP"

    ram = np.zeros(0x2000, dtype=np.uint8)

    def put_u16(addr: int, val: int) -> None:
        ram[addr] = val & 0xFF
        ram[addr + 1] = (val >> 8) & 0xFF

    # Slot 0: active orb at (170, 110)
    put_u16(ADDR_PROJ_ID, _EPROJ_ORB_ID)
    put_u16(ADDR_PROJ_X, 170)
    put_u16(ADDR_PROJ_Y, 110)
    # Slot 1: active missile drop at (154, 106)
    put_u16(ADDR_PROJ_ID + 2, PICKUP_PROJ_ID)
    put_u16(ADDR_PROJ_X + 2, 154)
    put_u16(ADDR_PROJ_Y + 2, 106)
    put_u16(_ADDR_PROJ_DROP_KIND + 2, _DROP_KIND_MISSILE)
    # Slot 2: spent drop (ignored)
    put_u16(ADDR_PROJ_ID + 4, PICKUP_PROJ_ID)
    put_u16(ADDR_PROJ_ILIST + 4, _DROP_SPENT_ILIST)
    put_u16(ADDR_PROJ_X + 4, 120)
    put_u16(ADDR_PROJ_Y + 4, 100)
    put_u16(_ADDR_PROJ_DROP_KIND + 4, _DROP_KIND_MISSILE)

    assert _read_torizo_orbs(ram) == [(170, 110)]
    assert _read_torizo_drops(ram) == [(_DROP_KIND_MISSILE, 154, 106)]

    # Grounded or rising below drop -> holds A; falling or at drop height -> releases A
    assert "A" in _chase_drop_buttons(_state(samus_x=154, samus_y=187, vertical_direction=0), 154, 106)
    assert "A" in _chase_drop_buttons(_state(samus_x=154, samus_y=140, vertical_direction=1), 154, 106)
    assert "A" not in _chase_drop_buttons(_state(samus_x=154, samus_y=108, vertical_direction=1), 154, 106)
    assert "A" not in _chase_drop_buttons(_state(samus_x=154, samus_y=140, vertical_direction=2), 154, 106)


@pytest.mark.rom
def test_play_bomb_torizo_room_beats_baseline_with_full_exit_missiles() -> None:
    """Unified reactive RNG-adaptive room clears PRKD R27 fast with M=5/5 and replays."""
    from retro_harness.env import read_state_bytes
    from super_metroid.combat.bomb_torizo import (
        bomb_torizo_boss_bit_set,
        play_bomb_torizo_room,
    )
    from super_metroid.dev.common import make_dev_env
    from super_metroid.paths import SCRATCH_STATE_DIR
    from super_metroid.ram import BOMBS_MASK, parse_env_state
    from super_metroid.routes.rooms.room_ids import ROOM_FLYWAY
    from super_metroid.routes.skills.race import RolloutSession

    source = SCRATCH_STATE_DIR / "prkd_v4_rows" / "v4_row_027_entry.state"
    if not source.is_file():
        pytest.skip("needs prkd_v4_rows/v4_row_027_entry.state")
    env = make_dev_env()
    try:
        env.reset()
        entry_bytes = read_state_bytes(source)
        env.em.set_state(entry_bytes)
        env.data.update_ram()

        class Recording(RolloutSession):
            def __init__(self, e) -> None:
                super().__init__(e)
                self.actions: list[np.ndarray] = []

            def step(self, action, reason=""):
                self.actions.append(np.asarray(action, dtype=np.int8).copy())
                return super().step(action, reason)

        sess = Recording(env)
        leave = play_bomb_torizo_room(sess)
        assert leave.room_id == ROOM_FLYWAY
        assert leave.collected_items & BOMBS_MASK
        assert leave.missiles == 5
        assert leave.health >= 80
        assert bomb_torizo_boss_bit_set(env)
        assert len(sess.actions) < 2500  # beats 2946f baseline by >440f

        # Verify loadless raw-button replay reproduces exact leave
        env.em.set_state(entry_bytes)
        for act in sess.actions:
            env.step(act)
        env.data.update_ram()
        rep = parse_env_state(env)
        assert rep.room_id == leave.room_id
        assert rep.health == leave.health
        assert rep.missiles == leave.missiles
        assert rep.samus_x == leave.samus_x
    finally:
        env.close()


@pytest.mark.rom
def test_search_rejects_dead_branch_and_replays_survivor_from_real_chain() -> None:
    """The low-ammo power-on leave defeats the boss after a failed branch."""
    from retro_harness.env import read_state_bytes
    from super_metroid.combat.bomb_torizo import (
        bomb_torizo_boss_bit_set,
        search_bomb_torizo_fight,
    )
    from super_metroid.dev.common import make_dev_env
    from super_metroid.paths import GAME_DIR
    from super_metroid.ram import parse_env_state

    source = GAME_DIR / "custom_integrations/SuperMetroid-Snes/human_prefix_s2_clean.state"
    if not source.is_file():
        pytest.skip("needs the natural human-tape power-on prefix checkpoint")
    env = make_dev_env()
    try:
        env.reset()
        env.em.set_state(read_state_bytes(source))

        class Session:
            frame = 0
            state = parse_env_state(env, mode="nav")

            def step(self, action, reason=""):
                env.step(action)
                self.frame += 1
                self.state = parse_env_state(env, mode="nav")
                return self.state

        session = Session()
        session.env = env
        assert session.state.health == 94 and session.state.missiles == 3
        result = search_bomb_torizo_fight(
            session,
            strategies=(
                BombTorizoStrategy(),
                BombTorizoStrategy(jump_hold_frames=12, jump_period=48),
            ),
        )
        assert result.rollout_restores == 3
        assert result.search_frames == 9160
        assert result.fight.outcome == "bomb_torizo_defeated"
        assert session.frame == 4823 and session.state.health == 28
        assert session.state.enemy0_hp == 0 and bomb_torizo_boss_bit_set(env)
    finally:
        env.close()
