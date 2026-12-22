"""Targeted tests for V7 reactive finish controllers, guards, fallbacks, and policy."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import numpy as np
import pytest

from super_metroid.combat.mother_brain import (
    MB2_BOMB_PIDS,
    MB2_LASER_BEAM_PID,
    MB2_LASER_CHARGE_PID,
    MB2_RING_PIDS,
    MB_MIN_AMMO_EQ,
    MB_MIN_SURVIVAL_HP,
    MB_REQUIRED_BEAMS,
    ROOM_MOTHER_BRAIN,
    WEAPON_MISSILES,
    WEAPON_SUPERS,
    MB2ThreatPlan,
    check_mother_brain_phase12_entry,
    choose_mb1_weapon,
    choose_mb2_action,
    classify_mb2_threats,
    play_mother_brain_phase12,
)
from super_metroid.paths import SHARED_ROM
from super_metroid.ram import (
    BOMBS_MASK,
    MORPH_BALL_MASK,
    VARIA_MASK,
    GameplayPhase,
    parse_state,
)
from super_metroid.routes.controller_common import (
    fast_select_weapon,
    morph_pose_confirmed,
    signed_vertical_velocity,
    stand_fully,
)
from super_metroid.routes.rooms.norfair.to_bat_cave import (
    ROOM_BUBBLE,
    bubble_floor_entry_phase,
    bubble_floor_space_jump_buttons,
    bubble_left_shaft_target_x,
    bubble_lower_drop_target_x,
    check_bubble_floor_exit_entry,
    play_bubble_floor_exit,
)
from super_metroid.routes.rooms.tourian.entry import (
    ROOM_GREEN_PIRATES,
    check_green_pirates_entry,
    green_pirates_run_buttons,
    green_pirates_target_x,
    play_green_pirates_to_statues,
)
from super_metroid.splice.route_policy import (
    SKILL_REGISTRY,
    RoutePolicy,
    SegmentRule,
    resolve_skill,
)

_FULL_ITEMS = 0x332D  # Varia+Spring(off)/Morph+Bombs+HiJump+SpaceJump+Speed+Gravity+Screw


def _state(**overrides: Any) -> Any:
    base = parse_state(np.zeros(0x2000, dtype=np.uint8))
    defaults: dict[str, Any] = {
        "game_state": 8,
        "phase": GameplayPhase.ORDINARY_GAMEPLAY,
        "health": 400,
        "max_health": 499,
        "reserve_health": 0,
        "equipped_items": _FULL_ITEMS,
        "collected_items": _FULL_ITEMS,
        "equipped_beams": 0x100F,
        "collected_beams": 0x100F,
    }
    defaults.update(overrides)
    return replace(base, **defaults)


def test_signed_vertical_velocity() -> None:
    assert signed_vertical_velocity(_state(vertical_direction=0, velocity_y=5)) == 0
    assert signed_vertical_velocity(_state(vertical_direction=1, velocity_y=4)) == -4
    assert signed_vertical_velocity(_state(vertical_direction=2, velocity_y=3)) == 3


def test_shared_weapon_morph_and_stand_helpers(monkeypatch: pytest.MonkeyPatch) -> None:
    from super_metroid.routes import controller_common as cc

    class _SeqSession:
        def __init__(self, states: list[Any]) -> None:
            self._states = list(states)
            self._idx = 0
            self.state = self._states[0]
            self.calls: list[tuple[int, tuple[str, ...]]] = []

        def advance(self, frames: int, buttons: tuple[str, ...]) -> Any:
            self.calls.append((frames, buttons))
            for _ in range(frames):
                if self._idx + 1 < len(self._states):
                    self._idx += 1
                    self.state = self._states[self._idx]
            return self.state

    def _fake_hold(sess: Any, frames: int, *buttons: str, reason: str = "") -> Any:
        del reason
        return sess.advance(frames, buttons)

    monkeypatch.setattr(cc, "hold", _fake_hold)

    # fast_select_weapon cancels directly to beam with Y.
    s_beam = _SeqSession([_state(selected_item=2), _state(selected_item=0)])
    fast_select_weapon(s_beam, 0, label="t")
    assert s_beam.state.selected_item == 0 and s_beam.calls[0][1] == ("Y",)

    # fast_select_weapon cycles SELECT until target matches, or raises on timeout.
    s_sel = _SeqSession([_state(selected_item=0), _state(selected_item=1), _state(selected_item=2)])
    fast_select_weapon(s_sel, 2, label="t")
    assert s_sel.state.selected_item == 2
    s_stuck = _SeqSession([_state(selected_item=0)])
    with pytest.raises(RuntimeError, match="could not select weapon 3"):
        fast_select_weapon(s_stuck, 3, label="t", max_cycles=2)

    # morph_pose_confirmed confirms morph pose or raises TimeoutError.
    s_morph = _SeqSession([_state(pose=2), _state(pose=2), _state(pose=2), _state(pose=31)])
    assert morph_pose_confirmed(s_morph, label="t", attempts=2).pose == 31
    with pytest.raises(TimeoutError, match="failed to morph"):
        morph_pose_confirmed(_SeqSession([_state(pose=2)]), label="t", attempts=1)

    # stand_fully exits both morph (31) and crouch (39) poses or raises TimeoutError.
    s_stand = _SeqSession([_state(pose=31), _state(pose=39), _state(pose=39), _state(pose=39), _state(pose=2)])
    assert stand_fully(s_stand, label="t", attempts=4).pose == 2
    with pytest.raises(TimeoutError, match="failed to unmorph/stand"):
        stand_fully(_SeqSession([_state(pose=39)]), label="t", attempts=2)


def test_bubble_floor_exit_entry_guards_and_phases() -> None:
    ok_state = _state(
        room_id=ROOM_BUBBLE,
        samus_x=472,
        samus_y=395,
        health=176,
        power_bombs=1,
    )
    assert check_bubble_floor_exit_entry(ok_state) == []

    # Rejects wrong room, dead, wrong game_state, missing Morph/Bombs/SJ, and PB=0 above r42.
    assert any("0xACB3" in f for f in check_bubble_floor_exit_entry(replace(ok_state, room_id=0xAD5E)))
    assert any("alive" in f for f in check_bubble_floor_exit_entry(replace(ok_state, health=0)))
    assert any("game_state=8" in f for f in check_bubble_floor_exit_entry(replace(ok_state, game_state=11)))
    assert any("Morph Ball" in f for f in check_bubble_floor_exit_entry(replace(ok_state, equipped_items=BOMBS_MASK | 0x0200)))
    assert any("Bombs" in f for f in check_bubble_floor_exit_entry(replace(ok_state, equipped_items=MORPH_BALL_MASK | 0x0200)))
    assert any("Space Jump" in f for f in check_bubble_floor_exit_entry(replace(ok_state, equipped_items=MORPH_BALL_MASK | BOMBS_MASK)))
    assert any("Power Bombs >= 1" in f for f in check_bubble_floor_exit_entry(replace(ok_state, power_bombs=0)))

    # Route-compatible alternatives: PB=0 allowed when PB block already open or already in lower chamber.
    assert check_bubble_floor_exit_entry(replace(ok_state, power_bombs=0), pb_block_open=True) == []
    assert check_bubble_floor_exit_entry(replace(ok_state, samus_x=80, samus_y=700, power_bombs=0)) == []
    # Left shaft entry does not require Space Jump.
    assert check_bubble_floor_exit_entry(
        replace(ok_state, samus_x=120, samus_y=500, equipped_items=MORPH_BALL_MASK | BOMBS_MASK)
    ) == []

    # All 5 phase dispatch regions.
    assert bubble_floor_entry_phase(472, 395) == "right_shaft"
    assert bubble_floor_entry_phase(340, 130) == "top_cross"
    assert bubble_floor_entry_phase(130, 420) == "left_drop"
    assert bubble_floor_entry_phase(80, 640, pb_block_open=False) == "pb_place"
    assert bubble_floor_entry_phase(80, 640, pb_block_open=True) == "lower_drop"
    assert bubble_floor_entry_phase(120, 700) == "lower_drop"

    # Left-shaft and lower-drop waypoints stay clear of west doors (x>32) and thread r47 c04.
    for y in (160, 500, 550, 590, 640):
        assert 70 <= bubble_left_shaft_target_x(y) <= 136
    assert bubble_lower_drop_target_x(700) == 71
    assert bubble_lower_drop_target_x(800) == 122


def test_bubble_floor_space_jump_buttons_moonwalk_and_cadence() -> None:
    # Grounded facing left, steered right -> 1f moonwalk-safe turn without B or A.
    st_turn = _state(vertical_direction=0, facing=4, movement_type=0, pose=2)
    btns, held, sub = bubble_floor_space_jump_buttons(st_turn, ("RIGHT",), True, False)
    assert btns == ("RIGHT",) and held is False and sub == "turn"

    # Aligned on ground, stationary -> 1f runup with B before jump.
    st_runup = _state(vertical_direction=0, facing=8, movement_type=0, pose=1)
    btns, held, sub = bubble_floor_space_jump_buttons(st_runup, ("RIGHT",), True, False)
    assert btns == ("RIGHT", "B") and held is False and sub == "runup"

    # Running on ground -> jump takeoff with A.
    st_go = _state(vertical_direction=0, facing=8, movement_type=1, pose=9)
    btns, held, sub = bubble_floor_space_jump_buttons(st_go, ("RIGHT",), True, False)
    assert "A" in btns and "RIGHT" in btns and held is True and sub == "sj"

    # Midair falling: svy=1 does NOT trigger SJ; svy=2 DOES trigger SJ when jump_held=False.
    st_fall1 = _state(vertical_direction=2, velocity_y=1, facing=8, pose=25)
    btns1, held1, _ = bubble_floor_space_jump_buttons(st_fall1, ("RIGHT",), True, False)
    assert "A" not in btns1 and held1 is False

    st_fall2 = _state(vertical_direction=2, velocity_y=2, facing=8, pose=25)
    btns2, held2, _ = bubble_floor_space_jump_buttons(st_fall2, ("RIGHT",), True, False)
    assert "A" in btns2 and held2 is True


def test_green_pirates_guards_and_navigation() -> None:
    ok_super = _state(room_id=ROOM_GREEN_PIRATES, super_missiles=1, missiles=0)
    ok_missile = _state(room_id=ROOM_GREEN_PIRATES, super_missiles=0, missiles=5)
    ok_open = _state(room_id=ROOM_GREEN_PIRATES, super_missiles=0, missiles=0)
    bad_ammo = _state(room_id=ROOM_GREEN_PIRATES, super_missiles=0, missiles=4)

    assert check_green_pirates_entry(ok_super) == []
    assert check_green_pirates_entry(ok_missile) == []
    assert check_green_pirates_entry(ok_open, red_door_open=True) == []
    assert any("Super >= 1 or Missiles >= 5" in f for f in check_green_pirates_entry(bad_ammo))
    assert any("0x99BD" in f for f in check_green_pirates_entry(replace(ok_super, room_id=0xA5ED)))
    assert any("alive" in f for f in check_green_pirates_entry(replace(ok_super, health=0)))

    # Alternating zigzag shafts down to bottom-east door approach.
    assert green_pirates_target_x(1180) == 64
    assert green_pirates_target_x(1250) == 196
    assert green_pirates_target_x(1330) == 64
    assert green_pirates_target_x(1410) == 196
    assert green_pirates_target_x(1490) == 64
    assert green_pirates_target_x(1570) == 196
    assert green_pirates_target_x(1675) == 210

    # Moonwalk-safe turn vs dash vs deadband.
    assert green_pirates_run_buttons(_state(samus_x=100, vertical_direction=0, facing=4), 196) == ("RIGHT",)
    assert green_pirates_run_buttons(_state(samus_x=100, vertical_direction=0, facing=8), 196) == ("RIGHT", "B")
    assert green_pirates_run_buttons(_state(samus_x=194, vertical_direction=0, facing=8), 196) == ()


def test_mother_brain_phase12_guards_and_weapon_choice() -> None:
    ok_mb = _state(
        room_id=ROOM_MOTHER_BRAIN,
        health=498,
        reserve_health=0,
        missiles=30,
        super_missiles=7,
    )
    assert check_mother_brain_phase12_entry(ok_mb) == []
    # Reserve energy counts toward survival threshold.
    assert check_mother_brain_phase12_entry(replace(ok_mb, health=250, reserve_health=100)) == []

    # Rejects missing beams, missing items, low ammo, low survival HP.
    assert any("beams" in f for f in check_mother_brain_phase12_entry(replace(ok_mb, equipped_beams=MB_REQUIRED_BEAMS ^ 0x0008)))
    assert any("items" in f for f in check_mother_brain_phase12_entry(replace(ok_mb, equipped_items=VARIA_MASK)))
    low_ammo = replace(ok_mb, missiles=14, super_missiles=7)  # 14 + 21 = 35 < 38
    assert (14 + 3 * 7) < MB_MIN_AMMO_EQ
    assert any("ammo" in f for f in check_mother_brain_phase12_entry(low_ammo))
    low_hp = replace(ok_mb, health=MB_MIN_SURVIVAL_HP - 1, reserve_health=0)
    assert any("survival energy" in f for f in check_mother_brain_phase12_entry(low_hp))

    # MB1 weapon selection + fallback + exhaustion error.
    assert choose_mb1_weapon(glass_hits=2, mb_hp=3000, missiles=20, supers=7) == WEAPON_MISSILES
    assert choose_mb1_weapon(glass_hits=6, mb_hp=3000, missiles=20, supers=7) == WEAPON_SUPERS
    assert choose_mb1_weapon(glass_hits=6, mb_hp=200, missiles=5, supers=2) == WEAPON_MISSILES
    assert choose_mb1_weapon(glass_hits=6, mb_hp=200, missiles=0, supers=2) == WEAPON_SUPERS
    with pytest.raises(RuntimeError, match="Out of ammo"):
        choose_mb1_weapon(glass_hits=6, mb_hp=500, missiles=0, supers=0)


def test_mother_brain_phase2_threat_classification_and_actions() -> None:
    # 1. Laser charge baits LOW on floor.
    p_chg = classify_mb2_threats([(MB2_LASER_CHARGE_PID, 100, 100)], samus_x=232, laser_chg_frames=5, samus_y=195)
    assert p_chg.has_laser_charge and p_chg.want_low and not p_chg.want_high

    # 2. Frame-0 laser spawn (rb_x <= lb_x + 10) jumps opposite samus_y!
    p_f0_low = classify_mb2_threats([(MB2_LASER_BEAM_PID, 102, 105)], samus_x=232, laser_chg_frames=20, samus_y=195)
    assert p_f0_low.has_laser_beam and p_f0_low.want_high and not p_f0_low.want_low
    p_f0_high = classify_mb2_threats([(MB2_LASER_BEAM_PID, 102, 105)], samus_x=232, laser_chg_frames=20, samus_y=75)
    assert p_f0_high.has_laser_beam and p_f0_high.want_low and not p_f0_high.want_high

    # 3. Extrapolated laser slope: low beam -> want_high, high beam -> want_low.
    p_slope_low = classify_mb2_threats([(MB2_LASER_BEAM_PID, 100, 105), (MB2_LASER_BEAM_PID, 160, 150)], 232, 0, samus_y=195)
    assert p_slope_low.want_high
    p_slope_high = classify_mb2_threats([(MB2_LASER_BEAM_PID, 100, 100), (MB2_LASER_BEAM_PID, 160, 100)], 232, 0, samus_y=195)
    assert p_slope_high.want_low

    # 4. Bomb overrides laser charge and forces want_high.
    bomb_pid = next(iter(MB2_BOMB_PIDS))
    p_bomb = classify_mb2_threats([(MB2_LASER_CHARGE_PID, 100, 100), (bomb_pid, 180, 195)], 232, 10, samus_y=195)
    assert p_bomb.bomb_threat and p_bomb.want_high and not p_bomb.want_low

    # 5. High ring vs descending/low ring.
    ring_pid = next(iter(MB2_RING_PIDS))
    p_ring_hi = classify_mb2_threats([(ring_pid, 160, 90)], 232, 0, samus_y=195)
    assert p_ring_hi.want_low and not p_ring_hi.ring_threat
    p_ring_lo = classify_mb2_threats([(ring_pid, 120, 90)], 232, 0, samus_y=195)
    assert p_ring_lo.ring_threat and p_ring_lo.want_high

    # 6. Action selection: crouch stands first, x<215 jumps right, svy>=2 triggers SJ, laser holds fire.
    hi_plan = MB2ThreatPlan(True, False, False, False, True, False)
    btns, held, why = choose_mb2_action(
        _state(samus_x=232, samus_y=195, vertical_direction=0, pose=39, facing=4),
        head_xy=(100, 110), charge=60, plan=hi_plan, can_fire=True, jump_held=False,
    )
    assert why == "mb2_stand_jump" and "UP" in btns and held is False

    btns, held, why = choose_mb2_action(
        _state(samus_x=200, samus_y=195, vertical_direction=0, pose=2, facing=4, movement_type=0),
        head_xy=(100, 110), charge=60, plan=hi_plan, can_fire=True, jump_held=False,
    )
    assert why == "mb2_turn_jump" and "RIGHT" in btns and held is False

    btns_no_sj, held_no_sj, _ = choose_mb2_action(
        _state(samus_x=225, samus_y=120, vertical_direction=2, velocity_y=1, pose=25, facing=4),
        head_xy=(100, 110), charge=60, plan=hi_plan, can_fire=True, jump_held=False,
    )
    assert "A" not in btns_no_sj and held_no_sj is False

    btns_sj, held_sj, _ = choose_mb2_action(
        _state(samus_x=225, samus_y=120, vertical_direction=2, velocity_y=2, pose=25, facing=4),
        head_xy=(100, 110), charge=60, plan=hi_plan, can_fire=True, jump_held=False,
    )
    assert "A" in btns_sj and held_sj is True

    # On floor with charge=60 and clear plan -> fire; with active laser -> do not fire.
    clear_plan = MB2ThreatPlan(False, False, False, False, False, False)
    btns_fire, _, why_fire = choose_mb2_action(
        _state(samus_x=232, samus_y=195, vertical_direction=0, pose=6, facing=4),
        head_xy=(100, 110), charge=60, plan=clear_plan, can_fire=True, jump_held=False,
    )
    assert why_fire == "mb2_fire" and btns_fire == ("R",)

    laser_low_plan = MB2ThreatPlan(False, True, True, False, False, False)
    btns_duck, _, why_duck = choose_mb2_action(
        _state(samus_x=232, samus_y=195, vertical_direction=0, pose=6, facing=4),
        head_xy=(100, 110), charge=60, plan=laser_low_plan, can_fire=True, jump_held=False,
    )
    assert why_duck == "mb2_duck_chg" and btns_duck == ("DOWN", "X")


def test_reactive_finish_skill_registration_and_rollback_toggles() -> None:
    for skill_id in (
        "norfair.bubble_floor_exit",
        "tourian.green_pirates_to_statues",
        "tourian.mother_brain_phase12",
    ):
        assert skill_id in SKILL_REGISTRY
        fn, resolved = resolve_skill(skill_id)
        assert callable(fn) and resolved == skill_id

    pol = RoutePolicy(
        policy_id="reactive_finish_check",
        description="inline toggle check",
        rules=(
            SegmentRule("bubble_floor_exit_r284", 284, 284, "0xACB3", "0xAEDF", mode="skill", target="norfair.bubble_floor_exit"),
            SegmentRule("green_pirates_r310", 310, 310, "0x99BD", "0xA66A", mode="skill", target="tourian.green_pirates_to_statues"),
            SegmentRule("mother_brain_phase12_r331", 331, 331, "0xDD58", "0xDD58", mode="skill", target="tourian.mother_brain_phase12"),
        ),
    )
    assert [r.start_row for r in pol.active_rules()] == [284, 310, 331]
    rolled = pol.with_toggles(use_tape=["bubble_floor_exit_r284", "mother_brain_phase12_r331"])
    assert [r.start_row for r in rolled.active_rules()] == [310]


@pytest.mark.rom
def test_rom_reactive_skills_reject_invalid_power_on_entry_without_ram_writes() -> None:
    """All three new skills fail closed immediately on wrong room with zero RAM writes."""
    if not SHARED_ROM.is_file():
        pytest.skip("vanilla ROM required")
    from super_metroid.dev.common import make_dev_env
    from super_metroid.splice.assemble import _chain_session, _guard_writes

    env = make_dev_env()
    try:
        env.reset()
        restore = _guard_writes(env)
        try:
            sess = _chain_session(env)
            for fn in (play_bubble_floor_exit, play_green_pirates_to_statues, play_mother_brain_phase12):
                with pytest.raises(RuntimeError, match="entry guard failed"):
                    fn(sess)
            assert sess.frame == 0
        finally:
            restore()
    finally:
        env.close()
