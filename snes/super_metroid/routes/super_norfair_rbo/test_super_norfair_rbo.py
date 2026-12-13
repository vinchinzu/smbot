"""Tests for the Super Norfair v1.1 HELL Mode RBO route package and profile."""

from __future__ import annotations

import json

import numpy as np
import pytest

from retro_harness.actions import idle_action
from super_metroid.paths import SUPER_NORFAIR_ROM
from super_metroid.ram import parse_env_state
from super_metroid.routes.super_norfair_rbo import (
    PROFILE_PATH,
    ROUTE_PLAN_PATH,
    make_super_norfair_env,
)
from super_metroid.routes.super_norfair_rbo.boot import (
    HEAT_PRESET_HELL,
    play_boot_hell_mode,
    read_heat_preset,
)
from super_metroid.routes.super_norfair_rbo.runner import (
    _LiveSession,
    check_rbo_boss_order,
)
from super_metroid.splice.assemble import _guard_writes
from super_metroid.splice.route_policy import load_policy, resolve_skill


def test_rbo_boss_order_guard() -> None:
    # Valid RBO progression: none -> Ridley -> +Draygon -> +Phantoon -> +Kraid
    for valid in (
        {"ridley": False, "draygon": False, "phantoon": False, "kraid": False},
        {"ridley": True, "draygon": False, "phantoon": False, "kraid": False},
        {"ridley": True, "draygon": True, "phantoon": False, "kraid": False},
        {"ridley": True, "draygon": True, "phantoon": True, "kraid": False},
        {"ridley": True, "draygon": True, "phantoon": True, "kraid": True},
    ):
        assert check_rbo_boss_order(valid) == []

    # Invalid orders (Kraid/Phantoon/Draygon early)
    assert check_rbo_boss_order({"ridley": False, "draygon": False, "phantoon": False, "kraid": True})
    assert check_rbo_boss_order({"ridley": False, "draygon": True, "phantoon": False, "kraid": False})
    assert check_rbo_boss_order({"ridley": True, "draygon": False, "phantoon": True, "kraid": False})


def test_profile_binds_to_route_plan_and_resolves_all_skills() -> None:
    plan = json.loads(ROUTE_PLAN_PATH.read_text(encoding="utf-8"))
    policy = load_policy(PROFILE_PATH)
    assert policy.policy_id == "super_norfair_rbo_v1"
    assert policy.route_variant == "super_norfair_rbo"
    assert plan["boss_order"] == ["ridley", "draygon", "phantoon", "kraid"]
    assert plan["rom"]["heat_preset"] == "HELL"
    assert plan["rom"]["heat_preset_ram_value"] == HEAT_PRESET_HELL

    legs_by_row = {int(leg["row"]): leg for leg in plan["legs"]}
    seen_rows: set[int] = set()
    for rule in policy.rules:
        assert rule.mode == "skill"
        assert rule.start_row == rule.end_row
        assert rule.start_row not in seen_rows
        seen_rows.add(rule.start_row)
        leg = legs_by_row[rule.start_row]
        assert rule.from_room == leg["from_room"]
        assert rule.to_room == leg["to_room"]
        fn, _ = resolve_skill(rule.target)
        assert callable(fn)


@pytest.mark.rom
@pytest.mark.skipif(not SUPER_NORFAIR_ROM.is_file(), reason="Super Norfair ROM not built")
def test_rom_boot_hell_mode_verified() -> None:
    env = make_super_norfair_env()
    try:
        env.reset()
        writes = [0]
        undo = _guard_writes(env, writes)
        try:
            sess = _LiveSession(env)
            st = play_boot_hell_mode(sess)
        finally:
            undo()
        assert writes[0] == 0
        assert st.room_id == 0x91F8
        assert st.game_state == 8
        assert read_heat_preset(env) == HEAT_PRESET_HELL
        e0 = st.health
        # Stand 10 seconds in Crateria and confirm ~1.3 E/s HELL drain (12-14 HP).
        idle = idle_action()
        for _ in range(600):
            env.em.set_button_mask(idle, 0)
            env.em.step()
        env.data.update_ram()
        e1 = parse_env_state(env, mode="nav").health
        drain = e0 - e1
        assert 12 <= drain <= 14, f"expected ~13 HP drain in 10s HELL Crateria, got {drain}"
        actions = np.stack(sess.actions)
        assert int(np.sum((actions[:, 6] == 1) & (actions[:, 7] == 1))) == 0
        assert int(np.sum((actions[:, 4] == 1) & (actions[:, 5] == 1))) == 0
    finally:
        env.close()
