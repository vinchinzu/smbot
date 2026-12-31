"""Tests for the Super Norfair v1.1 HELL Mode RBO route package and profile."""

from __future__ import annotations

import json

import numpy as np
import pytest

from retro_harness.actions import idle_action
from super_metroid.paths import SUPER_NORFAIR_ROM
from super_metroid.ram import (
    ADDR_EVENT_FLAGS,
    ADDR_GAME_STATE,
    ADDR_HEALTH,
    ADDR_MAX_HEALTH,
    ADDR_ROOM_ID,
    EVENT_MOTHER_BRAIN_DEFEATED,
    SNES_WRAM_BANK,
    parse_env_state,
)
from super_metroid.routes.super_norfair_rbo import (
    PROFILE_PATH,
    ROUTE_PLAN_PATH,
    make_super_norfair_env,
)
from super_metroid.routes.super_norfair_rbo.boot import (
    ADDR_HEAT_PRESET,
    HEAT_PRESET_HELL,
    play_boot_hell_mode,
    read_heat_preset,
)
from super_metroid.routes.super_norfair_rbo.runner import (
    _BOSS_AREA_OFFSETS,
    _LiveSession,
    _check_leg_contract,
    _replay_actions_checked,
    build_power_on_tape,
    check_rbo_boss_order,
    mother_brain_defeated,
)
from super_metroid.splice.assemble import _guard_writes
from super_metroid.splice.route_policy import load_policy, resolve_skill


def _write_u16(buf: bytearray, addr: int, val: int) -> None:
    buf[addr] = val & 0xFF
    buf[addr + 1] = (val >> 8) & 0xFF


class _FakeMemory:
    def __init__(self, wram: bytearray) -> None:
        self.blocks = {SNES_WRAM_BANK: wram}


class _FakeData:
    def __init__(self, wram: bytearray) -> None:
        self.memory = _FakeMemory(wram)

    def update_ram(self) -> None:
        pass


class _FakeEm:
    def __init__(self, env: _FakeEnv) -> None:
        self._env = env

    def set_button_mask(self, action: np.ndarray, player: int = 0) -> None:
        self._env.recorded.append(np.asarray(action, dtype=np.int8).copy())

    def step(self) -> None:
        self._env.step_idx += 1
        if self._env.on_step is not None:
            self._env.on_step(self._env, self._env.step_idx)

    def get_state(self) -> bytes:
        return bytes(self._env.wram[:64])


class _FakeEnv:
    def __init__(
        self,
        *,
        room_id: int = 0x91F8,
        game_state: int = 8,
        health: int = 99,
        max_health: int = 99,
        heat_preset: int = HEAT_PRESET_HELL,
        bosses: tuple[str, ...] = (),
        mb_defeated: bool = False,
        on_step=None,
    ) -> None:
        self.wram = bytearray(0x20000)
        _write_u16(self.wram, ADDR_ROOM_ID, room_id)
        _write_u16(self.wram, ADDR_GAME_STATE, game_state)
        _write_u16(self.wram, ADDR_HEALTH, health)
        _write_u16(self.wram, ADDR_MAX_HEALTH, max_health)
        _write_u16(self.wram, ADDR_HEAT_PRESET, heat_preset)
        for name in bosses:
            self.wram[_BOSS_AREA_OFFSETS[name]] |= 0x01
        if mb_defeated:
            self.wram[ADDR_EVENT_FLAGS + (EVENT_MOTHER_BRAIN_DEFEATED >> 3)] |= 1 << (
                EVENT_MOTHER_BRAIN_DEFEATED & 7
            )
        self.data = _FakeData(self.wram)
        self.em = _FakeEm(self)
        self.recorded: list[np.ndarray] = []
        self.step_idx = 0
        self.on_step = on_step
        self.closed = False

    def reset(self) -> None:
        self.step_idx = 0

    def get_ram(self) -> np.ndarray:
        return np.frombuffer(self.wram, dtype=np.uint8, count=0x2000)

    def step(self, action: np.ndarray) -> tuple[None, float, bool, bool, dict]:
        self.em.set_button_mask(action, 0)
        self.em.step()
        return None, 0.0, False, False, {}

    def close(self) -> None:
        self.closed = True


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


def test_check_leg_contract_ordinary_and_ending_or_credits() -> None:
    all_bosses = ("ridley", "draygon", "phantoon", "kraid")

    # Ordinary leg passes on settled gs=8, fails on gs=38.
    env = _FakeEnv(room_id=0x92FD, game_state=8, health=77, max_health=99)
    meta_ord = {"from_room": "0x91F8", "to_room": "0x92FD"}
    assert _check_leg_contract(meta_ord, parse_env_state(env, mode="nav"), env) == []

    _write_u16(env.wram, ADDR_GAME_STATE, 38)
    assert any("bad leave" in e for e in _check_leg_contract(meta_ord, parse_env_state(env, mode="nav"), env))

    # Ending leg with to_room=None or "0x91F8" passes when gs=38, HELL=7, E>0, 4 bosses + MB event 0x0E.
    env_end = _FakeEnv(
        room_id=0x91F8,
        game_state=38,
        health=142,
        max_health=599,
        bosses=all_bosses,
        mb_defeated=True,
    )
    assert mother_brain_defeated(env_end) is True
    for to_room in (None, "0x91F8"):
        meta_end = {"from_room": "0x91F8", "to_room": to_room, "goal_phase": "ending_or_credits"}
        assert _check_leg_contract(meta_end, parse_env_state(env_end, mode="nav"), env_end) == []

    meta_end = {"from_room": "0x91F8", "to_room": None, "goal_phase": "ending_or_credits"}

    # Fails if still in ordinary gameplay (gs=8).
    env_gs8 = _FakeEnv(room_id=0x91F8, game_state=8, health=142, bosses=all_bosses, mb_defeated=True)
    assert any(
        "ending_or_credits" in e
        for e in _check_leg_contract(meta_end, parse_env_state(env_gs8, mode="nav"), env_gs8)
    )

    # Fails if wrong room.
    env_room = _FakeEnv(room_id=0x92FD, game_state=38, health=142, bosses=all_bosses, mb_defeated=True)
    assert any(
        "bad ending leave" in e
        for e in _check_leg_contract(meta_end, parse_env_state(env_room, mode="nav"), env_room)
    )

    # Fails if HEAT preset != HELL (7).
    env_heat = _FakeEnv(
        room_id=0x91F8, game_state=38, health=142, heat_preset=5, bosses=all_bosses, mb_defeated=True
    )
    assert any(
        "HEAT preset" in e
        for e in _check_leg_contract(meta_end, parse_env_state(env_heat, mode="nav"), env_heat)
    )

    # Fails if Samus died (E == 0).
    env_dead = _FakeEnv(room_id=0x91F8, game_state=38, health=0, bosses=all_bosses, mb_defeated=True)
    assert any(
        "Samus died" in e
        for e in _check_leg_contract(meta_end, parse_env_state(env_dead, mode="nav"), env_dead)
    )

    # Fails if any major RBO boss is missing.
    env_no_kraid = _FakeEnv(
        room_id=0x91F8,
        game_state=38,
        health=142,
        bosses=("ridley", "draygon", "phantoon"),
        mb_defeated=True,
    )
    assert any(
        "missing RBO bosses: kraid" in e
        for e in _check_leg_contract(meta_end, parse_env_state(env_no_kraid, mode="nav"), env_no_kraid)
    )

    # Fails if Mother Brain event 0x0E ($D821 & 0x40) is unset.
    env_no_mb = _FakeEnv(
        room_id=0x91F8, game_state=38, health=142, bosses=all_bosses, mb_defeated=False
    )
    assert mother_brain_defeated(env_no_mb) is False
    assert any(
        "Mother Brain defeat event 0x0E" in e
        for e in _check_leg_contract(meta_end, parse_env_state(env_no_mb, mode="nav"), env_no_mb)
    )


def test_replay_actions_checked_rejects_mid_row_death() -> None:
    def _inject_death(env: _FakeEnv, step_idx: int) -> None:
        # Hit death state on frame 17, then return to gs=8 by frame 32.
        gs = 26 if step_idx == 17 else 8
        _write_u16(env.wram, ADDR_GAME_STATE, gs)

    env = _FakeEnv(room_id=0x91F8, game_state=8, on_step=_inject_death)
    actions = np.zeros((32, 12), dtype=np.int8)
    with pytest.raises(RuntimeError, match="death/game-over"):
        _replay_actions_checked(env, actions, row=5, frame_offset=100, death_check_stride=16)


def test_build_power_on_tape_ending_appends_credits_tail_and_emits_proof_fields(
    tmp_path, monkeypatch
) -> None:
    import super_metroid.routes.super_norfair_rbo.runner as runner_mod

    plan_path = tmp_path / "plan.json"
    policy_path = tmp_path / "policy.json"
    scratch_dir = tmp_path / "scratch"
    scratch_dir.mkdir()

    plan_path.write_text(
        json.dumps(
            {
                "legs": [
                    {
                        "row": 0,
                        "from_room": "0x91F8",
                        "to_room": None,
                        "goal_phase": "ending_or_credits",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    policy_path.write_text(
        json.dumps(
            {
                "policy_id": "test_sn_end",
                "route_variant": "super_norfair_rbo",
                "rules": [
                    {
                        "rule_id": "sn_rbo_escape_ship_launch",
                        "name": "Ship launch",
                        "start_row": 0,
                        "end_row": 0,
                        "from_room": "0x91F8",
                        "to_room": None,
                        "mode": "skill",
                        "target": "super_metroid.combat.escape:play_ship_launch",
                        "enabled": True,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    row_actions = np.zeros((10, 12), dtype=np.int8)
    row_actions[0, 7] = 1  # RIGHT
    np.save(scratch_dir / "row000_actions.npy", row_actions)

    def _on_step(env: _FakeEnv, step_idx: int) -> None:
        if step_idx >= 10:
            _write_u16(env.wram, ADDR_GAME_STATE, 38)
        if step_idx >= 15:
            _write_u16(env.wram, ADDR_GAME_STATE, 39)
            _write_u16(env.wram, 0x1F51, 0xE7BA)
            _write_u16(env.wram, 0x1997, 0xFFB0)

    fake_env = _FakeEnv(
        room_id=0x91F8,
        game_state=8,
        health=155,
        max_health=599,
        bosses=("ridley", "draygon", "phantoon", "kraid"),
        mb_defeated=True,
        on_step=_on_step,
    )
    monkeypatch.setattr(runner_mod, "make_super_norfair_env", lambda: fake_env)

    # Confirm play_credits_tail runs inside _guard_writes and appends 5 idle frames.
    npz_path, json_path = build_power_on_tape(
        0,
        stem=tmp_path / "ending_clean",
        plan_path=plan_path,
        policy_path=policy_path,
        scratch_dir=scratch_dir,
    )
    assert fake_env.closed is True
    tape = np.load(npz_path)["actions"]
    assert tape.shape == (15, 12)
    assert np.array_equal(tape[:10], row_actions)
    assert np.all(tape[10:] == 0)

    report = json.loads(json_path.read_text(encoding="utf-8"))
    assert report["credits_complete"] is True
    assert report["credits_tail_frames"] == 5
    assert report["total_frames"] == 15
    assert report["deaths"] == 0
    assert report["zero_ram_writes"] is True
    assert report["zero_state_loads"] is True
    assert report["sha256"] == report["tape_sha256"]
    assert len(report["endpoint_sha256"]) == 64
    assert report["final_state"]["game_state"] == 39
    assert report["rows"][0]["goal_phase"] == "ending_or_credits"

    # Reject if credits_complete(env) is still False after play_credits_tail returns.
    fake_env2 = _FakeEnv(
        room_id=0x91F8,
        game_state=38,
        health=155,
        max_health=599,
        bosses=("ridley", "draygon", "phantoon", "kraid"),
        mb_defeated=True,
    )
    monkeypatch.setattr(runner_mod, "make_super_norfair_env", lambda: fake_env2)
    monkeypatch.setattr(runner_mod, "play_credits_tail", lambda env: np.zeros((2, 12), dtype=np.int8))
    with pytest.raises(RuntimeError, match="without credits_complete"):
        build_power_on_tape(
            0,
            stem=tmp_path / "ending_fail",
            plan_path=plan_path,
            policy_path=policy_path,
            scratch_dir=scratch_dir,
        )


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
