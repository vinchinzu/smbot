"""Unit tests for strict live-mode guarding, cost telemetry, diagnostics, and live recovery."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from super_metroid import plm, ram
from super_metroid.maprando import __main__ as mr_cli
from super_metroid.maprando import runner as mr_runner
from super_metroid.maprando.live import (
    FailureDiagnostic,
    LiveGuardEnv,
    LiveRecoveryResult,
    LiveRestoreViolation,
    REALTIME_FRAME_MS,
    Skill,
    StepCostTelemetry,
    build_failure_diagnostic,
    classify_failure,
    estimate_beam_simulated_frames,
    run_live_recovery_maneuver,
    summarize_execution_costs,
)
from super_metroid.maprando.reactive_nav import ReactiveNavResult
from super_metroid.maprando.world import BlindWorldGraph, ExecutionStats
from super_metroid.rooms.pathfind import InventoryCaps


def _put_u16(buf: np.ndarray, addr: int, val: int) -> None:
    buf[addr] = val & 0xFF
    buf[addr + 1] = (val >> 8) & 0xFF


def _make_wram_room(
    *,
    room_id: int,
    width: int = 16,
    height: int = 16,
    samus_x: int = 40,
    samus_y: int = 134,
    health: int = 99,
    max_health: int = 99,
) -> np.ndarray:
    wram = np.zeros(0x20000, dtype=np.uint8)
    _put_u16(wram, ram.ADDR_GAME_STATE, ram.GS_ORDINARY)
    _put_u16(wram, ram.ADDR_ROOM_ID, room_id)
    _put_u16(wram, ram.ADDR_ROOM_WIDTH, width)
    _put_u16(wram, ram.ADDR_ROOM_HEIGHT, height)
    _put_u16(wram, ram.ADDR_SAMUS_X, samus_x)
    _put_u16(wram, ram.ADDR_SAMUS_Y, samus_y)
    _put_u16(wram, ram.ADDR_HEALTH, health)
    _put_u16(wram, ram.ADDR_MAX_HEALTH, max_health)
    _put_u16(wram, mr_runner._ADDR_SAMUS_INPUT_HANDLER, mr_runner._SAMUS_INPUT_NORMAL)
    return wram


def _set_clip_tile(wram: np.ndarray, width: int, bx: int, by: int, clip_nibble: int, bts: int = 0) -> None:
    idx = by * width + bx
    _put_u16(wram, ram.ADDR_LEVEL_DATA + 2 * idx, (clip_nibble & 0xF) << 12)
    wram[ram.ADDR_BTS_DATA + idx] = bts & 0xFF


def _add_plm(wram: np.ndarray, width: int, slot: int, plm_id: int, bx: int, by: int, arg: int = 0) -> None:
    _put_u16(wram, plm.ADDR_PLM_ID + 2 * slot, plm_id)
    _put_u16(wram, plm.ADDR_PLM_BLOCK + 2 * slot, (by * width + bx) * 2)
    _put_u16(wram, plm.ADDR_PLM_INST + 2 * slot, 0xE000)
    _put_u16(wram, plm.ADDR_PLM_ROOM_ARG + 2 * slot, arg)


class _MemoryStub:
    def __init__(self, wram: np.ndarray) -> None:
        self.blocks = {ram.SNES_WRAM_BANK: wram}
        self.assign_calls = 0

    def assign(self, _addr: int, _dtype: str, _val: int) -> None:
        self.assign_calls += 1


class _FakeEnv:
    def __init__(self, wram: np.ndarray, *, rom_path: str = "/tmp/fake.sfc") -> None:
        self.wram = wram
        self.rom_path = rom_path
        self.step_count = 0
        self.restore_count = 0
        self.em = self
        self._mem = _MemoryStub(wram)
        self.data = SimpleNamespace(
            memory=self._mem,
            update_ram=lambda: None,
            set_value=lambda *_a, **_kw: None,
        )

    def get_ram(self) -> np.ndarray:
        return self.wram[:0x2000]

    def get_state(self) -> bytes:
        return bytes(self.wram)

    def set_state(self, blob: bytes) -> None:
        self.restore_count += 1
        self.wram[:] = np.frombuffer(blob, dtype=np.uint8)

    def restore_from(self, _addr: int, _size: int | None = None) -> None:
        self.restore_count += 1

    def reset(self) -> tuple[np.ndarray, dict[str, Any]]:
        return np.zeros((1, 1, 3), dtype=np.uint8), {}

    def step(self, _action: np.ndarray) -> tuple[np.ndarray, float, bool, bool, dict[str, Any]]:
        self.step_count += 1
        return np.zeros((1, 1, 3), dtype=np.uint8), 0.0, False, False, {}


# ---------------------------------------------------------------------------
# LiveGuardEnv tests
# ---------------------------------------------------------------------------


def test_live_guard_blocks_state_restores_and_ram_writes_but_allows_reads() -> None:
    wram = _make_wram_room(room_id=0x91F8, samus_x=1152, samus_y=1088, health=99)
    raw = _FakeEnv(wram)
    guard = LiveGuardEnv(raw)
    snap = guard.em.get_state()
    assert len(snap) == len(wram)

    # Read-only RAM & state inspection work cleanly.
    st = ram.parse_env_state(guard)
    assert st.room_id == 0x91F8
    assert st.health == 99
    assert len(ram.read_bank7e_wram(guard)) == 0x20000
    assert guard.rom_path == "/tmp/fake.sfc"

    # All state restore paths raise LiveRestoreViolation.
    with pytest.raises(LiveRestoreViolation):
        guard.set_state(snap)
    with pytest.raises(LiveRestoreViolation):
        guard.em.set_state(snap)
    with pytest.raises(LiveRestoreViolation):
        guard.restore_from(0, 16)
    with pytest.raises(LiveRestoreViolation):
        guard.em.restore_from(0, 16)

    # All RAM write paths raise LiveRestoreViolation.
    with pytest.raises(LiveRestoreViolation):
        ram.write_wram_u8(guard, ram.ADDR_HEALTH, 50)
    with pytest.raises(LiveRestoreViolation):
        ram.write_wram_u16(guard, ram.ADDR_HEALTH, 50)
    with pytest.raises(LiveRestoreViolation):
        guard.data.set_value("health", 50)
    with pytest.raises(LiveRestoreViolation):
        guard.data.memory.blocks[ram.SNES_WRAM_BANK] = bytes(0x20000)
    with pytest.raises(LiveRestoreViolation):
        guard.wram[ram.ADDR_HEALTH] = 50
    with pytest.raises(LiveRestoreViolation):
        guard.write_ram(0, 1)

    assert raw.restore_count == 0
    assert raw._mem.assign_calls == 0
    assert guard.state_restores_blocked >= 9


def test_live_guard_counts_frames_and_tracks_frame_stall_and_drops() -> None:
    wram = _make_wram_room(room_id=0x91F8)
    raw = _FakeEnv(wram)
    # Injected monotonic clock (seconds):
    # frame 1: t0=0.000, t1=0.005 -> 5.0 ms (ok)
    # frame 2: t0=0.006, t1=0.010 -> cadence 5.0 ms, step 4.0 ms (ok)
    # frame 3: t0=0.035, t1=0.037 -> inter-frame stall 27.0 ms (> 16.67 ms -> dropped!)
    # frame 4 (next step window): t0=0.040, t1=0.060 -> 23.0 ms (> 16.67 ms -> dropped!)
    ticks = iter([0.000, 0.005, 0.006, 0.010, 0.035, 0.037, 0.040, 0.060])
    guard = LiveGuardEnv(raw, clock=lambda: next(ticks))
    act = np.zeros(12, dtype=np.uint8)

    guard.begin_step_metrics()
    guard.step(act)
    assert guard.committed_frames == 1
    assert guard.dropped_realtime_frames == 0
    assert pytest.approx(guard.max_frame_stall_ms, abs=1e-6) == 5.0

    guard.step(act)
    assert guard.committed_frames == 2
    assert guard.dropped_realtime_frames == 0
    assert pytest.approx(guard.max_frame_stall_ms, abs=1e-6) == 5.0

    guard.step(act)
    assert guard.committed_frames == 3
    assert guard.dropped_realtime_frames == 1
    assert pytest.approx(guard.max_frame_stall_ms, abs=1e-6) == 27.0
    assert pytest.approx(guard.step_max_frame_stall_ms, abs=1e-6) == 27.0
    assert guard.step_committed_frames == 3

    # New step window resets per-step peak while keeping cumulative totals.
    guard.begin_step_metrics()
    assert guard.step_max_frame_stall_ms == 0.0
    assert guard.step_committed_frames == 0
    guard.step(act)
    assert guard.committed_frames == 4
    assert guard.dropped_realtime_frames == 2
    assert pytest.approx(guard.step_max_frame_stall_ms, abs=1e-6) == 23.0
    assert pytest.approx(guard.max_frame_stall_ms, abs=1e-6) == 27.0
    assert guard.realtime_frame_ms == REALTIME_FRAME_MS


# ---------------------------------------------------------------------------
# Telemetry, FailureDiagnostic, Skill Protocol, summarize_execution_costs
# ---------------------------------------------------------------------------


def test_step_cost_telemetry_and_failure_diagnostic() -> None:
    tel = StepCostTelemetry(
        controller_wall_s=0.4,
        search_wall_s=1.6,
        simulated_frames=12000,
        state_restores=2,
        committed_frames=300,
        recovery_attempts=1,
        recovery_succeeded=False,
        max_frame_stall_ms=42.5,
    )
    assert pytest.approx(tel.total_wall_s, abs=1e-9) == 2.0
    d = tel.to_dict()
    assert d["simulated_frames"] == 12000
    assert d["state_restores"] == 2
    assert d["max_frame_stall_ms"] == 42.5

    diag = build_failure_diagnostic(
        room_id=0xACB3,
        room_name="Bubble Mountain",
        from_node=8,
        to_node=3,
        inventory={"items": ["Morph", "SpaceJump"], "energy": 45},
        energy=45,
        intended_strat="Base",
        attempted_controller="live_reactive",
        detail="live_reactive:stalled",
        action_kind="cross_door",
        search_wall_s=0.0,
        recovery_attempted=True,
        recovery_succeeded=True,
    )
    assert isinstance(diag, FailureDiagnostic)
    dd = diag.to_dict()
    assert dd["room_id"] == 0xACB3
    assert dd["room_name"] == "Bubble Mountain"
    assert dd["from_node"] == 8
    assert dd["to_node"] == 3
    assert dd["energy"] == 45
    assert dd["failure_class"] == "reactive_nav_failed"
    assert dd["recovery_attempted"] is True
    assert dd["recovery_succeeded"] is True
    assert classify_failure("leg_0_walljump_no_hit") == "walljump_failed"
    assert classify_failure("no_grid_path") == "no_grid_path"
    assert classify_failure("deadline_exceeded") == "timeout_or_deadline"


def test_skill_protocol_runtime_checkable() -> None:
    class _GoodSkill:
        def applicable(self, obs: Any, goal: Any) -> bool:
            return bool(obs) and bool(goal)

        def next_action(self, obs: Any, goal: Any) -> np.ndarray:
            return np.zeros(12, dtype=np.uint8)

        def succeeded(self, obs: Any, goal: Any) -> bool:
            return obs == goal

        def stalled(self, obs: Any, goal: Any) -> bool:
            return False

        def recover(self, obs: Any, goal: Any) -> np.ndarray | bool | None:
            return True

    class _IncompleteSkill:
        def applicable(self, obs: Any, goal: Any) -> bool:
            return True

    good = _GoodSkill()
    assert isinstance(good, Skill)
    assert not isinstance(_IncompleteSkill(), Skill)
    assert good.applicable({"x": 1}, {"x": 2}) is True
    assert good.next_action({"x": 1}, {"x": 2}).shape == (12,)
    assert good.succeeded({"x": 2}, {"x": 2}) is True
    assert good.stalled({"x": 1}, {"x": 2}) is False
    assert good.recover({"x": 1}, {"x": 2}) is True


def test_summarize_execution_costs_live_and_offline() -> None:
    live_steps = [
        mr_runner.StepRecord(
            1, "intra_door", 0x91F8, "Landing Site", 5, 2, True, 300, "ok",
            wall_s=0.5, controller_wall_s=0.5, search_wall_s=0.0,
            simulated_frames=0, state_restores=0, max_frame_stall_ms=8.2,
        ),
        mr_runner.StepRecord(
            2, "intra_item", 0xA447, "Spazer Room", 1, 2, False, 180, "live_reactive:stalled",
            wall_s=0.4, controller_wall_s=0.4, search_wall_s=0.0,
            simulated_frames=0, state_restores=0, recovery_attempts=1,
            recovery_succeeded=True, max_frame_stall_ms=11.4,
        ),
    ]
    s_live = summarize_execution_costs(live_steps, live_mode=True)
    assert s_live["committed_frames"] == 480
    assert pytest.approx(s_live["gameplay_s"], abs=1e-4) == 8.0
    assert pytest.approx(s_live["total_wall_s"], abs=1e-4) == 0.9
    assert s_live["realtime_ratio"] > 8.0
    assert s_live["state_restores"] == 0
    assert s_live["search_wall_s"] == 0.0
    assert s_live["simulated_frames"] == 0
    assert s_live["recovery_attempts"] == 1
    assert s_live["recovery_succeeded"] == 1
    assert s_live["unrecoverable_failures"] == 0
    assert pytest.approx(s_live["max_frame_stall_ms"], abs=1e-3) == 11.4
    assert s_live["live_compliant"] is True

    # Offline run with search & restores is NOT live_compliant.
    offline_steps = [
        mr_runner.StepRecord(
            1, "intra_door", 0x91F8, "Landing Site", 5, 2, False, 120, "leg_0_no_hit",
            wall_s=12.0, controller_wall_s=0.5, search_wall_s=11.5,
            simulated_frames=50000, state_restores=3, max_frame_stall_ms=5.0,
        ),
    ]
    s_off = summarize_execution_costs(offline_steps, live_mode=False)
    assert s_off["committed_frames"] == 0
    assert s_off["state_restores"] == 3
    assert s_off["search_wall_s"] == 11.5
    assert s_off["unrecoverable_failures"] == 1
    assert s_off["live_compliant"] is False

    # Slow live run (< 1.0x realtime_ratio) is not live_compliant.
    slow_live = [
        StepCostTelemetry(controller_wall_s=2.0, committed_frames=60, max_frame_stall_ms=33.3),
    ]
    s_slow = summarize_execution_costs(slow_live, live_mode=True)
    assert pytest.approx(s_slow["realtime_ratio"], abs=1e-4) == 0.5
    assert s_slow["live_compliant"] is False

    # Estimate helper sanity check
    spec = SimpleNamespace(chunk=3, width=10, chords=("L", "R"), max_frames=30, extra_frames=0, stall_depths=0)
    assert estimate_beam_simulated_frames(spec, [SimpleNamespace(frames=9, features={})]) > 0
    assert estimate_beam_simulated_frames(spec, [SimpleNamespace(frames=9, features={"simulated_frames": 777})]) == 777


# ---------------------------------------------------------------------------
# End-to-end live_mode=True runner & navigate_in_room zero-restore behavior
# ---------------------------------------------------------------------------


def test_navigate_in_room_live_mode_forbids_beam_and_restores(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    wram = _make_wram_room(room_id=0xA447, width=16, height=16, samus_x=40, samus_y=134)
    raw = _FakeEnv(wram)
    guard = LiveGuardEnv(raw)
    session = mr_runner.MapRandoSession(guard)

    beam_called = {"n": 0}
    seen_rx_kwargs: dict[str, Any] = {}

    def _forbid_beam(*_a: Any, **_kw: Any) -> list[Any]:
        beam_called["n"] += 1
        raise AssertionError("beam_search must never run in live_mode=True")

    def _fake_rx(sess: Any, _target: tuple[int, int], **kw: Any) -> ReactiveNavResult:
        seen_rx_kwargs.update(kw)
        sess.step(np.zeros(12, dtype=np.uint8), "rx_step")
        return ReactiveNavResult(
            reached=False,
            frames=1,
            reason="stalled",
            actions=np.zeros((1, 12), dtype=np.int8),
            best_dist_tiles=5.0,
            start_dist_tiles=10.0,
            best_snapshot=None,
            best_actions_prefix_len=0,
            damage_taken=0,
            last_in_room_px=(48, 134),
        )

    monkeypatch.setattr(mr_runner.beam, "beam_search", _forbid_beam)
    monkeypatch.setattr(mr_runner.reactive_nav, "run_reactive_nav", _fake_rx)

    meta: dict[str, Any] = {}
    ok, frames, detail = mr_runner.navigate_in_room(
        session, (184, 152), goal_kind="item", live_mode=True, nav_meta=meta,
    )
    assert ok is False
    assert frames == guard.committed_frames
    assert frames > 2  # initial attempt + live recovery maneuver + adjusted retry
    assert detail == "live_reactive:stalled"
    assert beam_called["n"] == 0
    assert seen_rx_kwargs["restore_on_fail"] is False
    assert seen_rx_kwargs["capture_best_snapshot"] is False
    assert meta["recovery_attempts"] == 1
    assert meta["recovery_succeeded"] is False
    assert raw.restore_count == 0


def test_run_live_recovery_maneuver_modes_zero_restores() -> None:
    # 1. Morphed stuck in open space -> pulses UP and unmorphs cleanly.
    wram = _make_wram_room(room_id=0x9F64, width=16, height=16, samus_x=120, samus_y=120)
    _put_u16(wram, ram.ADDR_SAMUS_POSE, 0x001D)  # morphed facing right
    raw = _FakeEnv(wram)
    orig_step = raw.step

    def _step_unmorph(act: np.ndarray) -> Any:
        out = orig_step(act)
        if int(act[4]):  # UP pressed -> stand upright
            _put_u16(raw.wram, ram.ADDR_SAMUS_POSE, 0x0001)
            _put_u16(raw.wram, ram.ADDR_SAMUS_X, 100)
        return out

    raw.step = _step_unmorph  # type: ignore[method-assign]
    guard = LiveGuardEnv(raw)
    session = mr_runner.MapRandoSession(guard)
    res_m = run_live_recovery_maneuver(
        session, target_px=(200, 120), caps=InventoryCaps(morph=True), last_stop_reason="stalled", max_frames=40,
    )
    assert isinstance(res_m, LiveRecoveryResult)
    assert res_m.attempted is True
    assert res_m.mode == "morphed_stuck"
    assert res_m.succeeded is True
    assert res_m.frames > 0
    assert raw.restore_count == 0

    # 2. Underwater pit with Space Jump -> backs off and lifts upward out of pit.
    wram_pit = _make_wram_room(room_id=0x93FE, width=16, height=16, samus_x=120, samus_y=200)
    _set_clip_tile(wram_pit, 16, 8, 12, 0x8)  # solid wall on right
    raw_pit = _FakeEnv(wram_pit)
    orig_pit_step = raw_pit.step

    def _step_lift(act: np.ndarray) -> Any:
        out = orig_pit_step(act)
        sy = int(raw_pit.wram[ram.ADDR_SAMUS_Y]) | (int(raw_pit.wram[ram.ADDR_SAMUS_Y + 1]) << 8)
        sx = int(raw_pit.wram[ram.ADDR_SAMUS_X]) | (int(raw_pit.wram[ram.ADDR_SAMUS_X + 1]) << 8)
        if int(act[8]):  # A pressed -> Space Jump ascent
            _put_u16(raw_pit.wram, ram.ADDR_SAMUS_Y, max(40, sy - 6))
        if int(act[6]):  # LEFT
            _put_u16(raw_pit.wram, ram.ADDR_SAMUS_X, max(16, sx - 2))
        return out

    raw_pit.step = _step_lift  # type: ignore[method-assign]
    guard_pit = LiveGuardEnv(raw_pit)
    sess_pit = mr_runner.MapRandoSession(guard_pit)
    res_pit = run_live_recovery_maneuver(
        sess_pit,
        target_px=(20, 80),
        caps=InventoryCaps(space_jump=True, gravity=False),
        last_stop_reason="stalled",
        max_frames=80,
        water_room=True,
    )
    assert res_pit.mode == "underwater_pit"
    assert res_pit.succeeded is True
    assert res_pit.end_px[1] < res_pit.start_px[1] - 40
    assert raw_pit.restore_count == 0

    # 3. Enemy knockback -> clears knockback and steps away cleanly.
    wram_kb = _make_wram_room(room_id=0x93FE, width=16, height=16, samus_x=120, samus_y=120)
    _put_u16(wram_kb, ram.ADDR_KNOCKBACK_TIMER, 10)
    raw_kb = _FakeEnv(wram_kb)
    orig_kb_step = raw_kb.step

    def _step_kb(act: np.ndarray) -> Any:
        out = orig_kb_step(act)
        kb = int(raw_kb.wram[ram.ADDR_KNOCKBACK_TIMER]) | (int(raw_kb.wram[ram.ADDR_KNOCKBACK_TIMER + 1]) << 8)
        if kb > 0:
            _put_u16(raw_kb.wram, ram.ADDR_KNOCKBACK_TIMER, kb - 1)
        sx = int(raw_kb.wram[ram.ADDR_SAMUS_X]) | (int(raw_kb.wram[ram.ADDR_SAMUS_X + 1]) << 8)
        if int(act[6]):
            _put_u16(raw_kb.wram, ram.ADDR_SAMUS_X, max(16, sx - 2))
        return out

    raw_kb.step = _step_kb  # type: ignore[method-assign]
    guard_kb = LiveGuardEnv(raw_kb)
    sess_kb = mr_runner.MapRandoSession(guard_kb)
    res_kb = run_live_recovery_maneuver(
        sess_kb, target_px=(200, 120), caps=InventoryCaps(), last_stop_reason="damage_abort", max_frames=40,
    )
    assert res_kb.mode == "enemy_knockback"
    assert res_kb.succeeded is True
    assert raw_kb.restore_count == 0


def test_navigate_in_room_live_recovery_retry_succeeds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    wram = _make_wram_room(room_id=0x9F64, width=16, height=16, samus_x=100, samus_y=134)
    raw = _FakeEnv(wram)
    orig_step = raw.step

    def _step_move(act: np.ndarray) -> Any:
        out = orig_step(act)
        sx = int(raw.wram[ram.ADDR_SAMUS_X]) | (int(raw.wram[ram.ADDR_SAMUS_X + 1]) << 8)
        if int(act[6]):
            _put_u16(raw.wram, ram.ADDR_SAMUS_X, max(16, sx - 2))
        elif int(act[7]):
            _put_u16(raw.wram, ram.ADDR_SAMUS_X, sx + 2)
        return out

    raw.step = _step_move  # type: ignore[method-assign]
    guard = LiveGuardEnv(raw)
    session = mr_runner.MapRandoSession(guard)

    rx_calls = {"n": 0}

    def _retry_rx(sess: Any, _target: tuple[int, int], **kw: Any) -> ReactiveNavResult:
        rx_calls["n"] += 1
        assert kw["restore_on_fail"] is False
        sess.step(np.zeros(12, dtype=np.uint8), "rx")
        if rx_calls["n"] == 1:
            return ReactiveNavResult(
                reached=False, frames=1, reason="stalled",
                actions=np.zeros((1, 12), dtype=np.int8),
                best_dist_tiles=4.0, start_dist_tiles=8.0,
                best_snapshot=None, best_actions_prefix_len=0, damage_taken=0,
                last_in_room_px=(100, 134),
            )
        return ReactiveNavResult(
            reached=True, frames=1, reason="item_collected",
            actions=np.zeros((1, 12), dtype=np.int8),
            best_dist_tiles=0.0, start_dist_tiles=4.0,
            best_snapshot=None, best_actions_prefix_len=0, damage_taken=0,
            last_in_room_px=(184, 152),
        )

    monkeypatch.setattr(mr_runner.reactive_nav, "run_reactive_nav", _retry_rx)
    meta: dict[str, Any] = {}
    ok, frames, detail = mr_runner.navigate_in_room(
        session, (184, 152), goal_kind="item", live_mode=True, nav_meta=meta,
    )
    assert ok is True
    assert detail == "ok"
    assert rx_calls["n"] == 2
    assert frames == guard.committed_frames
    assert meta["recovery_attempts"] == 1
    assert meta["recovery_succeeded"] is True
    assert meta["tier"] == "live_recovery+reactive:item_collected"
    assert raw.restore_count == 0


def test_navigate_in_room_live_ceiling_hatch_uses_allow_beam_fallback_false(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    wram = _make_wram_room(room_id=0xD5A7, width=32, height=40, samus_x=240, samus_y=520)
    _put_u16(wram, ram.ADDR_COLLECTED_ITEMS, ram.GRAVITY_MASK | ram.SPACE_JUMP_MASK)
    _put_u16(wram, ram.ADDR_EQUIPPED_ITEMS, ram.GRAVITY_MASK | ram.SPACE_JUMP_MASK)
    raw = _FakeEnv(wram)
    guard = LiveGuardEnv(raw)
    session = mr_runner.MapRandoSession(guard)

    def _rx_approach(sess: Any, _target: tuple[int, int], **kw: Any) -> ReactiveNavResult:
        assert kw["restore_on_fail"] is False
        sess.step(np.zeros(12, dtype=np.uint8), "ap")
        _put_u16(raw.wram, ram.ADDR_SAMUS_Y, 72)
        return ReactiveNavResult(
            reached=True, frames=1, reason="region_reached",
            actions=np.zeros((1, 12), dtype=np.int8),
            best_dist_tiles=0.0, start_dist_tiles=10.0,
            best_snapshot=None, best_actions_prefix_len=0, damage_taken=0,
        )

    seen_ch: dict[str, Any] = {}

    def _fake_ceiling_hatch(
        sess: Any, target_px: tuple[int, int], *, rom_path: str | None = None, jobs: int = 0,
        deadline: float | None = None, log: Any = None, allow_beam_fallback: bool = True,
    ) -> int:
        seen_ch["allow_beam_fallback"] = allow_beam_fallback
        seen_ch["target_px"] = target_px
        sess.step(np.zeros(12, dtype=np.uint8), "ch_up")
        _put_u16(raw.wram, ram.ADDR_ROOM_ID, 0xD617)
        return 1

    monkeypatch.setattr(mr_runner.reactive_nav, "run_reactive_nav", _rx_approach)
    monkeypatch.setattr(mr_runner.skills, "search_ceiling_hatch", _fake_ceiling_hatch)

    meta: dict[str, Any] = {}
    ok, frames, detail = mr_runner.navigate_in_room(
        session, (240, 8), goal_kind="door", door_direction="up", live_mode=True, nav_meta=meta,
    )
    assert ok is True
    assert detail == "ok"
    assert frames == 2
    assert seen_ch["allow_beam_fallback"] is False
    assert meta["tier"] == "live_ceiling_hatch"
    assert raw.restore_count == 0


def test_run_blind_maprando_feeds_execution_stats_into_choose_next_goal(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    rom_path = tmp_path / "seed.sfc"
    rom_path.write_bytes(b"\x00" * 16)
    state_path = tmp_path / "start.state"

    wram = _make_wram_room(room_id=0xA447, width=16, height=16, samus_x=39, samus_y=134, health=99)
    for dy in range(4):
        _set_clip_tile(wram, 16, 0, 6 + dy, 0x9)
    _add_plm(wram, 16, 39, 0xEF6F, 11, 9, arg=42)
    state_path.write_bytes(bytes(wram))

    raw_env = _FakeEnv(wram.copy(), rom_path=str(rom_path))
    monkeypatch.setattr(mr_runner.common, "make_maprando_env", lambda p, **kw: raw_env)

    seen_stats: list[tuple[int, int]] = []
    orig_choose = BlindWorldGraph.choose_next_goal

    def _spy_choose(self: BlindWorldGraph, *a: Any, **kw: Any) -> Any:
        es = kw.get("execution_stats")
        assert isinstance(es, ExecutionStats)
        seen_stats.append((len(es.edges), sum(s.attempts for s in es.rooms.values())))
        return orig_choose(self, *a, **kw)

    monkeypatch.setattr(BlindWorldGraph, "choose_next_goal", _spy_choose)

    step_n = {"n": 0}

    def _nav(session: Any, *_a: Any, **_kw: Any) -> tuple[bool, int, str]:
        step_n["n"] += 1
        session.step(np.zeros(12, dtype=np.uint8), "s")
        if step_n["n"] == 1:
            return False, 1, "live_reactive:stalled"
        _put_u16(raw_env.wram, ram.ADDR_COLLECTED_ITEMS, ram.SPACE_JUMP_MASK)
        _put_u16(raw_env.wram, plm.ADDR_PLM_ID + 2 * 39, 0)
        return True, 1, "ok"

    monkeypatch.setattr(mr_runner, "navigate_in_room", _nav)
    report = mr_runner.run_blind_maprando(
        rom_path, start_state_path=state_path, max_steps=2, live_mode=True,
    )
    assert len(seen_stats) >= 2
    assert seen_stats[0] == (0, 0)
    assert seen_stats[1][1] >= 1  # Step 1 recorded before step 2 chooses goal!
    assert "0xA447" in report.execution_stats.get("rooms", {})
    assert report.execution_stats["rooms"]["0xA447"]["attempts"] == 2
    assert report.execution_stats["rooms"]["0xA447"]["failures"] == 1
    assert report.to_dict()["execution_stats"]["rooms"]["0xA447"]["attempts"] == 2


def test_live_guard_suspend_timing_excludes_offline_io_from_frame_stall() -> None:
    wram = _make_wram_room(room_id=0x91F8)
    raw = _FakeEnv(wram)
    # Timeline (seconds):
    # frame 1: t0=1.000, t1=1.002 -> 2.0 ms
    # real work before IO: 2.0 ms (1.002 -> 1.004)
    # suspend_timing (e.g. tape.save): 1.004 -> 1.404 (400.0 ms excluded!)
    # nested suspend inside does not double-count
    # real work after IO: 3.0 ms (1.404 -> 1.407)
    # frame 2: t0=1.407, t1=1.408 -> cadence = (1.408 - (1.002 + 0.400)) = 6.0 ms (NOT 406 ms!)
    ticks = iter([1.000, 1.002, 1.004, 1.404, 1.407, 1.408])
    guard = LiveGuardEnv(raw, clock=lambda: next(ticks))
    act = np.zeros(12, dtype=np.uint8)

    guard.begin_step_metrics()
    guard.step(act)
    assert pytest.approx(guard.max_frame_stall_ms, abs=1e-6) == 2.0

    with guard.suspend_timing():
        with guard.suspend_timing():
            pass

    guard.step(act)
    assert guard.committed_frames == 2
    assert guard.dropped_realtime_frames == 0
    assert pytest.approx(guard.max_frame_stall_ms, abs=1e-6) == 6.0
    assert pytest.approx(guard.suspended_wall_s, abs=1e-6) == 0.4


def test_run_blind_maprando_live_suspends_timing_during_progress_io(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    import time as _time

    rom_path = tmp_path / "seed.sfc"
    rom_path.write_bytes(b"\x00" * 16)
    state_path = tmp_path / "start.state"
    prog_path = tmp_path / "progress.json"

    wram = _make_wram_room(room_id=0xA447, width=16, height=16, samus_x=39, samus_y=134, health=99)
    for dy in range(4):
        _set_clip_tile(wram, 16, 0, 6 + dy, 0x9)
    _add_plm(wram, 16, 39, 0xEF6F, 11, 9, arg=42)
    state_path.write_bytes(bytes(wram))

    raw_env = _FakeEnv(wram.copy(), rom_path=str(rom_path))
    monkeypatch.setattr(mr_runner.common, "make_maprando_env", lambda p, **kw: raw_env)

    orig_write = mr_runner._write_progress_file

    def _slow_progress_write(path: Path, payload: dict[str, Any]) -> None:
        _time.sleep(0.06)  # 60ms simulated disk I/O
        orig_write(path, payload)

    monkeypatch.setattr(mr_runner, "_write_progress_file", _slow_progress_write)

    calls = {"n": 0}

    def _fast_nav(session: Any, *_a: Any, **_kw: Any) -> tuple[bool, int, str]:
        calls["n"] += 1
        session.step(np.zeros(12, dtype=np.uint8), "f1")
        session.step(np.zeros(12, dtype=np.uint8), "f2")
        if calls["n"] == 1:
            return False, 2, "live_reactive:stalled"
        _put_u16(raw_env.wram, ram.ADDR_COLLECTED_ITEMS, ram.SPACE_JUMP_MASK)
        _put_u16(raw_env.wram, plm.ADDR_PLM_ID + 2 * 39, 0)
        return True, 2, "ok"

    monkeypatch.setattr(mr_runner, "navigate_in_room", _fast_nav)
    report = mr_runner.run_blind_maprando(
        rom_path, start_state_path=state_path, max_steps=2, live_mode=True, progress_file=prog_path,
    )
    # 60ms progress write ran between step 1 and step 2, yet must NOT pollute max_frame_stall_ms!
    assert report.execution_summary["max_frame_stall_ms"] < 45.0
    assert report.execution_summary["state_restores"] == 0


def test_live_boss_dispatch_uses_play_boss_live_and_guards_restore_violation(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    rom_path = tmp_path / "seed.sfc"
    rom_path.write_bytes(b"\x00" * 16)
    state_path = tmp_path / "kraid.state"

    # Kraid's Room (0xA59F) with missiles/energy ready for Kraid.
    wram = _make_wram_room(room_id=0xA59F, width=32, height=32, samus_x=40, samus_y=360, health=299, max_health=299)
    _put_u16(wram, ram.ADDR_MISSILES, 20)
    _put_u16(wram, ram.ADDR_MAX_MISSILES, 20)
    _put_u16(wram, ram.ADDR_SUPER_MISSILES, 10)
    _put_u16(wram, ram.ADDR_MAX_SUPER_MISSILES, 10)
    for dy in range(4):
        _set_clip_tile(wram, 32, 0, 21 + dy, 0x9)
    state_path.write_bytes(bytes(wram))

    # Case 1: play_boss_live exists -> called directly and defeats Kraid with 0 restores.
    raw_ok = _FakeEnv(wram.copy(), rom_path=str(rom_path))
    monkeypatch.setattr(mr_runner.common, "make_maprando_env", lambda p, **kw: raw_ok)
    live_boss_calls: list[int] = []

    def _fake_play_boss_live(session: Any, room_id: int, *, rom_path: str | None = None) -> Any:
        live_boss_calls.append(room_id)
        assert isinstance(session.env, LiveGuardEnv)
        session.step(np.zeros(12, dtype=np.uint8), "kraid_shot")
        # Set Kraid boss bit ($7E:D828 + 1, mask 0x01)
        raw_ok.wram[ram.ADDR_BOSS_BITS + 1] |= 0x01
        return session.sync_state()

    monkeypatch.setattr(mr_runner.combat_adapter, "play_boss_live", _fake_play_boss_live, raising=False)
    rep_ok = mr_runner.run_blind_maprando(
        rom_path, start_state_path=state_path, max_steps=1, live_mode=True,
    )
    assert live_boss_calls == [0xA59F]
    assert rep_ok.bosses_defeated == ["kraid"]
    assert rep_ok.steps[0].success is True
    assert rep_ok.execution_summary["state_restores"] == 0

    # Case 2: rogue boss controller tries em.set_state -> LiveRestoreViolation caught cleanly with 0 restores.
    raw_bad = _FakeEnv(wram.copy(), rom_path=str(rom_path))
    monkeypatch.setattr(mr_runner.common, "make_maprando_env", lambda p, **kw: raw_bad)

    def _rogue_boss(session: Any, room_id: int, *, rom_path: str | None = None) -> Any:
        session.step(np.zeros(12, dtype=np.uint8), "rogue")
        session.env.em.set_state(bytes(wram))
        return session.state

    monkeypatch.setattr(mr_runner.combat_adapter, "play_boss_live", _rogue_boss, raising=False)
    rep_bad = mr_runner.run_blind_maprando(
        rom_path, start_state_path=state_path, max_steps=1, live_mode=True,
    )
    assert rep_bad.steps[0].success is False
    assert rep_bad.steps[0].state_restores == 0
    assert rep_bad.steps[0].failure_diagnostic is not None
    assert rep_bad.steps[0].failure_diagnostic["failure_class"] == "live_restore_violation"
    assert raw_bad.restore_count == 1  # only initial start_state load before LiveGuardEnv
    assert rep_bad.execution_summary["state_restores"] == 0

    # Case 3: play_boss_live absent -> draygon_grapple routes to play_boss_adaptive.
    monkeypatch.delattr(mr_runner.combat_adapter, "play_boss_live", raising=False)
    wram_dr = _make_wram_room(room_id=0xDA60, width=32, height=32, samus_x=40, samus_y=360, health=299, max_health=299)
    _put_u16(wram_dr, ram.ADDR_COLLECTED_ITEMS, ram.GRAVITY_MASK | ram.GRAPPLE_MASK)
    _put_u16(wram_dr, ram.ADDR_EQUIPPED_ITEMS, ram.GRAVITY_MASK | ram.GRAPPLE_MASK)
    for dy in range(4):
        _set_clip_tile(wram_dr, 32, 0, 21 + dy, 0x9)
    dr_state = tmp_path / "draygon.state"
    dr_state.write_bytes(bytes(wram_dr))
    raw_dr = _FakeEnv(wram_dr.copy(), rom_path=str(rom_path))
    monkeypatch.setattr(mr_runner.common, "make_maprando_env", lambda p, **kw: raw_dr)
    adaptive_calls: list[int] = []

    def _fake_adaptive(session: Any, room_id: int, *, rom_path: str | None = None) -> Any:
        adaptive_calls.append(room_id)
        session.step(np.zeros(12, dtype=np.uint8), "grapple")
        raw_dr.wram[ram.ADDR_BOSS_BITS + 4] |= 0x01
        return session.sync_state()

    monkeypatch.setattr(mr_runner.combat_adapter, "play_boss_adaptive", _fake_adaptive)
    rep_dr = mr_runner.run_blind_maprando(
        rom_path, start_state_path=dr_state, max_steps=1, live_mode=True,
    )
    assert adaptive_calls == [0xDA60]
    assert rep_dr.bosses_defeated == ["draygon"]
    assert rep_dr.execution_summary["state_restores"] == 0


def test_run_blind_maprando_live_mode_zero_restores_and_live_recovery(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    rom_path = tmp_path / "seed.sfc"
    rom_path.write_bytes(b"\x00" * 16)
    state_path = tmp_path / "start.state"
    prog_path = tmp_path / "progress.json"

    # Spazer Room (0xA447) at Left Door (n1), Space Jump item at n2.
    wram = _make_wram_room(room_id=0xA447, width=16, height=16, samus_x=39, samus_y=134, health=99)
    for dy in range(4):
        _set_clip_tile(wram, 16, 0, 6 + dy, 0x9)
    _add_plm(wram, 16, 39, 0xEF6F, 11, 9, arg=42)
    state_path.write_bytes(bytes(wram))

    raw_env = _FakeEnv(wram.copy(), rom_path=str(rom_path))
    monkeypatch.setattr(mr_runner.common, "make_maprando_env", lambda p, **kw: raw_env)

    attempts = {"n": 0}

    def _live_fake_nav(session: Any, target_px: tuple[int, int], *, goal_kind: str, **kw: Any) -> tuple[bool, int, str]:
        attempts["n"] += 1
        assert kw.get("live_mode") is True
        assert isinstance(session.env, LiveGuardEnv)
        # Verify the live guard actively blocks restores on session.env!
        with pytest.raises(LiveRestoreViolation):
            session.env.em.set_state(bytes(wram))

        # Step real frames through session so LiveGuardEnv tracks committed frames.
        for _ in range(15):
            session.step(np.zeros(12, dtype=np.uint8), "fake_live")

        if attempts["n"] == 1:
            # Fail and take real damage (99 -> 72) — live mode MUST NOT rewind this damage!
            _put_u16(raw_env.wram, ram.ADDR_HEALTH, 72)
            _put_u16(raw_env.wram, ram.ADDR_SAMUS_X, 90)
            return False, 15, "live_reactive:stalled"

        if goal_kind == "item":
            _put_u16(raw_env.wram, ram.ADDR_COLLECTED_ITEMS, ram.SPACE_JUMP_MASK)
            _put_u16(raw_env.wram, plm.ADDR_PLM_ID + 2 * 39, 0)
            _put_u16(raw_env.wram, ram.ADDR_SAMUS_X, 184)
            _put_u16(raw_env.wram, ram.ADDR_SAMUS_Y, 152)
            return True, 15, "ok"

        return False, 15, "live_reactive:stalled"

    monkeypatch.setattr(mr_runner, "navigate_in_room", _live_fake_nav)

    report = mr_runner.run_blind_maprando(
        rom_path,
        start_state_path=state_path,
        max_steps=2,
        live_mode=True,
        progress_file=prog_path,
    )

    # Initial load calls set_state ONCE before LiveGuardEnv is attached; zero restores after that.
    assert raw_env.restore_count == 1
    assert report.live_mode is True
    assert report.steps_executed == 2
    assert report.steps[0].success is False
    assert report.steps[0].state_restores == 0
    assert report.steps[0].recovery_attempts == 1
    assert report.steps[0].recovery_succeeded is True
    assert report.steps[0].failure_diagnostic is not None
    assert report.steps[0].failure_diagnostic["failure_class"] == "reactive_nav_failed"
    assert report.steps[0].failure_diagnostic["recovery_succeeded"] is True
    assert report.steps[1].success is True
    assert report.steps[1].item_collected == "space_jump"
    # Damage from failed step 1 was NOT rewound!
    assert report.final_inventory["energy"] == 72
    assert report.total_frames == 30
    summary = report.execution_summary
    assert summary["state_restores"] == 0
    assert summary["search_wall_s"] == 0.0
    assert summary["simulated_frames"] == 0
    assert summary["committed_frames"] == 30
    assert summary["recovery_attempts"] == 1
    assert summary["recovery_succeeded"] == 1
    assert summary["unrecoverable_failures"] == 0
    assert summary["live_compliant"] is True

    # Progress JSON includes live_mode and execution_summary.
    prog = json.loads(prog_path.read_text(encoding="utf-8"))
    assert prog["live_mode"] is True
    assert prog["execution_summary"]["state_restores"] == 0
    assert prog["execution_summary"]["live_compliant"] is True


def test_run_blind_maprando_live_mode_stops_cleanly_on_samus_death(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    rom_path = tmp_path / "seed.sfc"
    rom_path.write_bytes(b"\x00" * 16)
    state_path = tmp_path / "start.state"

    wram = _make_wram_room(room_id=0xA447, width=16, height=16, samus_x=39, samus_y=134, health=20)
    for dy in range(4):
        _set_clip_tile(wram, 16, 0, 6 + dy, 0x9)
    _add_plm(wram, 16, 39, 0xEF6F, 11, 9, arg=42)
    state_path.write_bytes(bytes(wram))

    raw_env = _FakeEnv(wram.copy(), rom_path=str(rom_path))
    monkeypatch.setattr(mr_runner.common, "make_maprando_env", lambda p, **kw: raw_env)

    def _fatal_nav(session: Any, *_a: Any, **_kw: Any) -> tuple[bool, int, str]:
        for _ in range(10):
            session.step(np.zeros(12, dtype=np.uint8), "die")
        _put_u16(raw_env.wram, ram.ADDR_HEALTH, 0)
        return False, 10, "live_reactive:damage_abort"

    monkeypatch.setattr(mr_runner, "navigate_in_room", _fatal_nav)
    report = mr_runner.run_blind_maprando(
        rom_path, start_state_path=state_path, max_steps=5, live_mode=True,
    )
    assert report.stopped_reason == "samus_died"
    assert report.steps_executed == 1
    assert report.steps[0].recovery_attempts == 1
    assert report.steps[0].recovery_succeeded is False
    assert report.execution_summary["state_restores"] == 0
    assert report.execution_summary["unrecoverable_failures"] == 1


def test_cli_live_flag_forwarded(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    parser = mr_cli.build_parser()
    ns = parser.parse_args(["--rom", "seed.sfc", "--live", "--steps", "3", "--json"])
    assert ns.live is True

    captured: dict[str, Any] = {}

    def _fake_run(*_a: Any, **kw: Any) -> mr_runner.MapRandoRunReport:
        captured.update(kw)
        return mr_runner.MapRandoRunReport(
            rom_path="/tmp/seed.sfc",
            start_state_path=None,
            steps_requested=3,
            steps_executed=1,
            total_frames=120,
            rooms_visited=[0x91F8],
            doors_discovered=0,
            items_collected=[],
            bosses_defeated=[],
            final_room_id=0x91F8,
            final_room_name="Landing Site",
            final_node_id=5,
            final_inventory={"items": []},
            stopped_reason="max_steps_reached",
            steps=[mr_runner.StepRecord(1, "intra_door", 0x91F8, "Landing Site", 5, 2, True, 120, "ok", wall_s=0.1, controller_wall_s=0.1)],
            frontier={},
            live_mode=bool(kw.get("live_mode", False)),
        )

    monkeypatch.setattr(mr_cli, "run_blind_maprando", _fake_run)
    rc = mr_cli.main(["--rom", "seed.sfc", "--live", "--steps", "3", "--json"])
    assert rc == 0
    assert captured["live_mode"] is True
    payload = json.loads(capsys.readouterr().out)
    assert payload["live_mode"] is True
    assert payload["execution_summary"]["live_compliant"] is True
    assert payload["execution_summary"]["state_restores"] == 0


def test_live_guard_records_stall_overruns_in_realtime_report() -> None:
    wram = _make_wram_room(room_id=0x91F8)
    raw = _FakeEnv(wram)
    ticks = iter([0.000, 0.003, 0.025, 0.027])
    guard = LiveGuardEnv(raw, clock=lambda: next(ticks))
    act = np.zeros(12, dtype=np.uint8)
    guard.step(act)
    guard.step(act)
    rep = guard.realtime_report()
    assert rep["dropped_realtime_frames"] == 1
    assert len(rep["stall_overruns"]) == 1
    assert rep["stall_overruns"][0]["frame"] == 2
    assert rep["stall_overruns"][0]["frame_ms"] == pytest.approx(24.0, abs=1e-3)


def test_background_planner_dedicated_nav_worker_and_speculative_keys() -> None:
    from super_metroid.maprando.logic import InventorySnapshot, RoomLogicIndex
    from super_metroid.maprando.planner_worker import (
        BackgroundPlanner,
        PlanLookupKey,
        PlannerSnapshot,
        compute_ready_plans,
    )
    from super_metroid.maprando.world import ExplorationPlan, GoalStep, ROOM_LANDING_SITE

    logic = RoomLogicIndex.load_default()
    world = BlindWorldGraph(logic)
    # Connect Landing Site n2 <-> Crateria Tube n1 for speculative arrival tests.
    world.door_links[(ROOM_LANDING_SITE, 2)] = (0x95D4, 1)
    world.door_links[(0x95D4, 1)] = (ROOM_LANDING_SITE, 2)
    inv_mid_low_ammo = InventorySnapshot(
        items=frozenset({"Morph", "Super", "PowerBomb"}),
        energy=120,
        max_energy=199,
        supers=1,
        max_supers=5,
        power_bombs=1,
        max_power_bombs=5,
    )
    door_plan = ExplorationPlan(
        goal_kind="explore",
        target_room=0x95D4,
        target_node=2,
        steps=(
            GoalStep(ROOM_LANDING_SITE, 5, 2, "intra_door"),
            GoalStep(ROOM_LANDING_SITE, 2, 2, "cross_door", target_room=0x95D4, target_node=1),
        ),
        cost=5.0,
        reason="test",
        can_return=True,
    )
    snap = PlannerSnapshot(
        version=1,
        current_room=ROOM_LANDING_SITE,
        current_node=5,
        inv=inv_mid_low_ammo,
        world_dict=world.to_dict(),
        active_plan=door_plan,
        need_ammo_refill=False,
        speculative=True,
    )
    table = compute_ready_plans(logic, None, snap)
    # Speculative table must cover mid-band, drop-heal high-band, and post-door low-ammo need_ammo=True.
    k_mid = PlanLookupKey.from_state(0x95D4, 1, inv_mid_low_ammo, need_ammo_refill=False)
    k_high = PlanLookupKey(
        room_id=0x95D4, node_id=1, items=frozenset(inv_mid_low_ammo.items),
        flags=frozenset(), energy_band="high", need_ammo_refill=False,
    )
    k_ammo = PlanLookupKey.from_state(0x95D4, 1, inv_mid_low_ammo, need_ammo_refill=True)
    assert k_mid in table.plans
    assert k_high in table.plans
    assert k_ammo in table.plans

    # Dedicated nav-field worker builds and serves nav fields independently of the plan worker.
    clip = np.zeros((16, 16), dtype=np.uint8)
    clip[0, :] = 0x8
    clip[15, :] = 0x8
    clip[:, 0] = 0x8
    clip[:, 15] = 0x8
    with BackgroundPlanner() as bp:
        assert bp._nav_proc is not None and bp._nav_proc.is_alive()
        bp.submit_nav_field(
            room_id=0x95D4, target_px=(200, 136), clip=clip, caps_kwargs={"morph": True},
        )
        # Polling while inflight increments nav_field_inflight_polls (not misses).
        nf = None
        for _ in range(200):
            nf = bp.lookup_nav_field(
                0x95D4, (200, 136), clip, caps_kwargs={"morph": True}, record_metric=True,
            )
            if nf is not None:
                break
            import time as _t
            _t.sleep(0.01)
        assert nf is not None
        st = bp.stats_dict()
        assert st["nav_field_prebuilds"] >= 1
        assert st["nav_field_hits"] >= 1
        assert st["nav_field_misses"] == 0


def test_reactive_nav_waits_for_bg_nav_field_past_small_frame_count(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from super_metroid.maprando import reactive_nav as rnav

    wram = _make_wram_room(room_id=0x91F8, width=16, height=10, samus_x=64, samus_y=104)
    for x in range(16):
        _set_clip_tile(wram, 16, x, 0, 0x8)
        _set_clip_tile(wram, 16, x, 9, 0x8)
    for y in range(10):
        _set_clip_tile(wram, 16, 0, y, 0x8)
        _set_clip_tile(wram, 16, 15, y, 0x8)

    raw = _FakeEnv(wram)
    guard = LiveGuardEnv(raw)
    sess = mr_runner.MapRandoSession(guard)
    cd = ram.read_room_clipdata(guard)
    pre_nf = rnav.build_live_nav_field(
        cd.clip, cd.bts, InventoryCaps(), (200, 104), goal_kind="region",
    )

    class _SlowBgPlanner:
        def __init__(self) -> None:
            self.polls = 0
            self.nav_field_wait_frames = 0

        def lookup_nav_field(self, *_a: Any, **_kw: Any) -> Any | None:
            self.polls += 1
            # Return ready only after 45 polls (> default bg_field_wait_frames=30).
            return pre_nf if self.polls >= 45 else None

        def submit_nav_field(self, **_kw: Any) -> str:
            return "stub"

    sync_calls = {"n": 0}
    orig_build = rnav.build_live_nav_field

    def _forbid_sync_build(*a: Any, **kw: Any) -> Any:
        sync_calls["n"] += 1
        return orig_build(*a, **kw)

    monkeypatch.setattr(rnav, "build_live_nav_field", _forbid_sync_build)
    bp = _SlowBgPlanner()
    res = rnav.run_reactive_nav(
        sess, (200, 104), goal_kind="region", max_frames=3,
        restore_on_fail=False, capture_best_snapshot=False,
        bg_planner=bp, bg_field_wait_frames=30,
    )
    assert sync_calls["n"] == 0
    assert bp.nav_field_wait_frames == 44
    assert res.frames == 47


def test_background_planner_speculates_post_boss_flag_and_skips_boss_fallback() -> None:
    from super_metroid.maprando.logic import InventorySnapshot, RoomLogicIndex
    from super_metroid.maprando.planner_worker import (
        BackgroundPlanner,
        PlanLookupKey,
        PlannerSnapshot,
        compute_ready_plans,
    )
    from super_metroid.maprando.world import ExplorationPlan, GoalStep

    logic = RoomLogicIndex.load_default()
    world = BlindWorldGraph(logic)
    world.door_links[(0xA59F, 1)] = (0xA923, 5)
    world.door_links[(0xA59F, 2)] = (0x9804, 1)

    inv_pre = InventorySnapshot(
        items=frozenset({"Morph", "SpaceJump", "Super", "Missile"}),
        energy=150,
        max_energy=199,
        missiles=10,
        max_missiles=15,
        supers=5,
        max_supers=5,
    )
    boss_plan = ExplorationPlan(
        goal_kind="boss",
        target_room=0xA59F,
        target_node=1,
        steps=(GoalStep(0xA59F, 1, 1, "boss"),),
        cost=1.0,
        reason="boss_kraid",
        can_return=True,
    )
    snap = PlannerSnapshot(
        version=1,
        current_room=0xA59F,
        current_node=1,
        inv=inv_pre,
        world_dict=world.to_dict(),
        active_plan=boss_plan,
        speculative=True,
    )
    table = compute_ready_plans(logic, None, snap)
    inv_post = inv_pre.with_flag("f_DefeatedKraid")
    k_post = PlanLookupKey.from_state(0xA59F, 1, inv_post, need_ammo_refill=False)
    k_post_ammo = PlanLookupKey.from_state(0xA59F, 1, inv_post, need_ammo_refill=True)
    assert k_post in table.plans
    assert k_post_ammo in table.plans

    # fallback_next_step must NOT repeat a completed boss step at (0xA59F, 1).
    assert BackgroundPlanner.fallback_next_step(boss_plan, 0xA59F, 1, world) is None



