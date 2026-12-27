"""Unit tests for Map Rando solution-bank transfer/repair and non-SJ climb search."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
import time
from typing import Any

import numpy as np
import pytest

from super_metroid import plm, ram
from super_metroid.maprando import runner, skills, solution_bank as sb
from super_metroid.rooms import pathfind
from super_metroid.routes.skills import beam


def _put_u16(wram: np.ndarray | bytearray, addr: int, val: int) -> None:
    wram[addr] = val & 0xFF
    wram[addr + 1] = (val >> 8) & 0xFF


def _make_stub_wram(
    *,
    room_id: int = 0x91F8,
    width: int = 32,
    height: int = 16,
    samus_x: int = 100,
    samus_y: int = 200,
    pose: int = 9,
    health: int = 99,
    game_state: int = ram.GS_ORDINARY,
    door_transition: int = 0,
    items: int = 0,
) -> np.ndarray:
    wram = np.zeros(0x20000, dtype=np.uint8)
    _put_u16(wram, ram.ADDR_GAME_STATE, game_state)
    _put_u16(wram, ram.ADDR_DOOR_TRANSITION, door_transition)
    _put_u16(wram, ram.ADDR_ROOM_ID, room_id)
    _put_u16(wram, ram.ADDR_ROOM_WIDTH, width)
    _put_u16(wram, ram.ADDR_ROOM_HEIGHT, height)
    _put_u16(wram, ram.ADDR_LEVEL_DATA_SIZE, width * height * 2)
    _put_u16(wram, ram.ADDR_SAMUS_X, samus_x)
    _put_u16(wram, ram.ADDR_SAMUS_Y, samus_y)
    _put_u16(wram, ram.ADDR_SAMUS_POSE, pose)
    _put_u16(wram, ram.ADDR_HEALTH, health)
    _put_u16(wram, ram.ADDR_MAX_HEALTH, health)
    _put_u16(wram, ram.ADDR_EQUIPPED_ITEMS, items)
    _put_u16(wram, ram.ADDR_COLLECTED_ITEMS, items)
    _put_u16(wram, 0x0A42, 0xE695)
    return wram


class _StubEnv:
    def __init__(self, wram: np.ndarray, *, on_step: Any = None) -> None:
        self.wram = wram.copy()
        self.em = self
        self.step_i = 0
        self.on_step = on_step
        self.rom_path = "/tmp/fake.sfc"
        self.data = SimpleNamespace(
            update_ram=lambda: None,
            memory=SimpleNamespace(blocks={ram.SNES_WRAM_BANK: self.wram}),
        )

    def get_ram(self) -> np.ndarray:
        return self.wram[:0x2000]

    def get_state(self) -> bytes:
        return bytes(self.wram) + self.step_i.to_bytes(4, "little")

    def set_state(self, blob: bytes) -> bool:
        self.wram[:] = np.frombuffer(blob[:-4], dtype=np.uint8)
        self.step_i = int.from_bytes(blob[-4:], "little")
        return True

    def step(self, act: np.ndarray) -> None:
        self.step_i += 1
        if self.on_step is not None:
            self.on_step(self, act)

    def close(self) -> None:
        pass


def _make_session(env: _StubEnv) -> Any:
    sess = SimpleNamespace(
        env=env,
        frame=0,
        frames=[],
        state=ram.parse_env_state(env, frame=0),
    )

    def _sync() -> ram.SuperMetroidState:
        sess.state = ram.parse_env_state(env, frame=sess.frame)
        return sess.state

    def _step(act: np.ndarray, _reason: str = "") -> ram.SuperMetroidState:
        env.step(act)
        sess.frames.append(np.array(act, dtype=np.uint8, copy=True))
        sess.frame += 1
        return _sync()

    sess.sync_state = _sync
    sess.step = _step
    return sess


# ---------------------------------------------------------------------------
# 1. Solution bank transfer & generalization tests
# ---------------------------------------------------------------------------


def test_item_mismatch_penalty_ignores_varia_and_dry_room_gravity() -> None:
    lacks_varia, pen_varia = sb._item_mismatch_penalty(ram.VARIA_MASK, 0, has_liquid=False)
    assert lacks_varia == 0
    assert pen_varia < 10.0

    lacks_dry_g, pen_dry_g = sb._item_mismatch_penalty(ram.GRAVITY_MASK, 0, has_liquid=False)
    assert lacks_dry_g == 0
    assert pen_dry_g == 0.0

    lacks_wet_g, pen_wet_g = sb._item_mismatch_penalty(ram.GRAVITY_MASK, 0, has_liquid=True)
    assert lacks_wet_g == 1
    assert pen_wet_g >= 384.0

    lacks_sj, pen_sj = sb._item_mismatch_penalty(ram.SPACE_JUMP_MASK, 0, has_liquid=False)
    assert lacks_sj == 1
    assert pen_sj >= 384.0


def test_effective_donor_items_drops_unused_morph_spring_and_speed() -> None:
    edge = sb.EdgeKey.of(0xA253, "door", (248, 136))
    acts = np.zeros((20, 12), dtype=np.uint8)
    trace = np.zeros((21, 6), dtype=np.int32)
    trace[:, 0] = 100
    trace[:, 1] = 200
    trace[:, 2] = 0x1B  # Space Jump pose only (never morphed)
    trace[:, 3] = 2  # normal horizontal speed (< 5)
    trace[:, 5] = 1

    all_items = (
        ram.SPACE_JUMP_MASK | ram.MORPH_BALL_MASK | ram.BOMBS_MASK
        | ram.SPRING_BALL_MASK | ram.SPEED_BOOSTER_MASK
    )
    sol = sb.Solution(edge=edge, items=all_items, beams=0, actions=acts, trace=trace, exit_ptr=0x9000)
    eff = sb._effective_donor_items(sol)
    assert eff & ram.SPACE_JUMP_MASK
    assert not (eff & ram.MORPH_BALL_MASK)
    assert not (eff & ram.BOMBS_MASK)
    assert not (eff & ram.SPRING_BALL_MASK)
    assert not (eff & ram.SPEED_BOOSTER_MASK)

    # Morphed trace without Spring Ball keeps Morph+Bombs but drops Spring Ball.
    trace_m = trace.copy()
    trace_m[5, 2] = 0x1D  # Morph pose
    trace_m[6, 3] = 6  # Speed Booster run
    sol_m = replace(sol, trace=trace_m)
    eff_m = sb._effective_donor_items(sol_m)
    assert eff_m & ram.MORPH_BALL_MASK
    assert eff_m & ram.BOMBS_MASK
    assert eff_m & ram.SPEED_BOOSTER_MASK
    assert not (eff_m & ram.SPRING_BALL_MASK)


def test_join_frames_searches_full_trace_past_400_frames() -> None:
    trace = np.zeros((700, 6), dtype=np.int32)
    trace[:, 0] = 900
    trace[:, 1] = 900
    trace[:, 2] = 9
    trace[:, 5] = 1
    # Donor passes through Samus's mid-room position at frame 620.
    trace[620] = (320, 440, 9, 0, 0, 1)
    picks = sb._join_frames((320, 440, 9, 0, 0, 1), trace)
    assert picks and picks[0] == 620
    assert sb._join_frames((50, 50, 9, 0, 0, 1), trace) == []


def test_try_bank_settles_pending_door_transition_and_commits_settle_frames(tmp_path: Path) -> None:
    room_id = 0xA7DE
    exit_ptr = 0x92E2
    target_px = (248, 1672)
    edge = sb.EdgeKey.of(room_id, "door", target_px)

    # Donor starts settled at (39, 1163) and exits the room after 8 steps.
    acts = np.zeros((8, 12), dtype=np.uint8)
    acts[:, 7] = 1
    trace = np.zeros((9, 6), dtype=np.int32)
    for i in range(9):
        trace[i] = (39 + i * 2, 1163, 9, 2, 0, 1 if i < 7 else 0)
    bank = sb.SolutionBank(tmp_path / "b.sqlite")
    assert bank.add(sb.Solution(edge=edge, items=0, beams=0, actions=acts, trace=trace, exit_ptr=exit_ptr, origin="gym"))

    def _step(e: _StubEnv, act: np.ndarray) -> None:
        if e.step_i < 4:
            return
        if e.step_i == 4:
            # Door transition finishes at frame 4 into Business Center (39, 1163).
            _put_u16(e.wram, ram.ADDR_GAME_STATE, ram.GS_ORDINARY)
            _put_u16(e.wram, ram.ADDR_DOOR_TRANSITION, 0)
            _put_u16(e.wram, ram.ADDR_SAMUS_X, 39)
            _put_u16(e.wram, ram.ADDR_SAMUS_Y, 1163)
            _put_u16(e.wram, ram.ADDR_SAMUS_POSE, 9)
            return
        if int(act[7]) == 1:
            sx = int(e.wram[ram.ADDR_SAMUS_X]) | (int(e.wram[ram.ADDR_SAMUS_X + 1]) << 8)
            _put_u16(e.wram, ram.ADDR_SAMUS_X, sx + 2)
            if sx + 2 >= 53:
                _put_u16(e.wram, ram.ADDR_ROOM_ID, 0xAF14)
                _put_u16(e.wram, ram.ADDR_DOOR_DEF_PTR, exit_ptr)

    wram = _make_stub_wram(
        room_id=room_id, samus_x=1774, samus_y=139, pose=0xB,
        game_state=11, door_transition=1,
    )
    env = _StubEnv(wram, on_step=_step)
    sess = _make_session(env)
    attempt = sb.try_bank(sess, bank, target_px, goal_kind="door", max_trials=12)
    assert attempt.ok is True
    assert attempt.how == "replay"
    assert attempt.frames == sess.frame == len(sess.frames)
    assert attempt.frames >= 11  # 4 settle frames + donor replay
    assert int(sess.state.room_id) == 0xAF14
    bank.close()


def test_try_bank_unlocks_colored_door_after_donor_approach(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    room_id = 0x94CC
    exit_ptr = 0x8AA0
    target_px = (136, 8)
    edge = sb.EdgeKey.of(room_id, "door", target_px)

    acts = np.zeros((30, 12), dtype=np.uint8)
    acts[:, 4] = 1
    trace = np.zeros((31, 6), dtype=np.int32)
    for i in range(31):
        trace[i] = (136, max(16, 166 - i * 5), 9, 0, -2, 1 if i < 28 else 0)
    bank = sb.SolutionBank(tmp_path / "b.sqlite")
    assert bank.add(sb.Solution(edge=edge, items=0, beams=0, actions=acts, trace=trace, exit_ptr=exit_ptr, origin="gym"))

    door_open = {"open": False}

    def _step(e: _StubEnv, _act: np.ndarray) -> None:
        sy = int(e.wram[ram.ADDR_SAMUS_Y]) | (int(e.wram[ram.ADDR_SAMUS_Y + 1]) << 8)
        if not door_open["open"]:
            # Approaches up to y=60 (52px from ceiling hatch) then bounces off closed red cap.
            ny = max(60, sy - 5) if e.step_i <= 22 else min(190, sy + 10)
            _put_u16(e.wram, ram.ADDR_SAMUS_Y, ny)
        else:
            _put_u16(e.wram, ram.ADDR_ROOM_ID, 0x9500)
            _put_u16(e.wram, ram.ADDR_DOOR_DEF_PTR, exit_ptr)

    wram = _make_stub_wram(room_id=room_id, samus_x=136, samus_y=166)
    # Place red door PLM near ceiling hatch (6, 2) -> (104, 40)
    _put_u16(wram, plm.ADDR_PLM_ID, 0xC88A)
    _put_u16(wram, plm.ADDR_PLM_BLOCK, 2 * (2 * 32 + 6))
    env = _StubEnv(wram, on_step=_step)
    sess = _make_session(env)

    unlock_calls: list[tuple[str, str | None]] = []

    def _fake_unlock(s: Any, _cap: Any, color: str, **kw: Any) -> tuple[bool, int]:
        unlock_calls.append((color, kw.get("door_direction")))
        door_open["open"] = True
        s.step(np.zeros(12, dtype=np.uint8), "unlock")
        return True, 1

    monkeypatch.setattr(sb.skills, "open_locked_door_at_cap", _fake_unlock)
    monkeypatch.setattr(sb.reactive_nav, "_wait_door_transition_recorded", lambda *a, **kw: (True, 0))

    attempt = sb.try_bank(sess, bank, target_px, goal_kind="door", lock_color="red", max_trials=6)
    assert attempt.ok is True
    assert attempt.how == "prefix+unlock"
    assert unlock_calls == [("red", "up")]
    bank.close()


def test_try_bank_exposes_compatible_donor_guide_on_early_drift_and_respects_holdout(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    edge = sb.EdgeKey.of(0x91F8, "door", (520, 140))
    acts = np.zeros((80, 12), dtype=np.uint8)
    trace = np.zeros((81, 6), dtype=np.int32)
    for i in range(81):
        trace[i] = (100 + i * 5, 200, 9, 2, 0, 1 if i < 78 else 0)
    bank = sb.SolutionBank(tmp_path / "b.sqlite")
    assert bank.add(sb.Solution(edge=edge, items=0, beams=0, actions=acts, trace=trace, exit_ptr=0x8916, origin="seed_a"))

    def _step_drift(e: _StubEnv, _act: np.ndarray) -> None:
        # Immediately drifts > 96px on frame 4 so open-loop replay yields no >30f prefix.
        if e.step_i >= 4:
            _put_u16(e.wram, ram.ADDR_SAMUS_X, 900)

    wram = _make_stub_wram(room_id=0x91F8, samus_x=100, samus_y=200)
    env = _StubEnv(wram, on_step=_step_drift)
    sess = _make_session(env)
    monkeypatch.setattr(
        sb.reactive_nav,
        "run_reactive_nav",
        lambda *a, **kw: SimpleNamespace(reached=False, reason="stalled", frames=0, last_in_room_px=None),
    )

    snap0 = env.get_state()
    attempt = sb.try_bank(sess, bank, (520, 140), goal_kind="door", max_trials=6)
    assert attempt.ok is False
    assert attempt.best_donor_compatible is True
    assert len(attempt.best_donor_guide_px) >= 3
    assert attempt.best_donor_guide_px[-1] == (520, 140)
    assert env.get_state() == snap0 and sess.frame == 0 and sess.frames == []

    # Holdout still hides seed_a rows cleanly.
    assert bank.hold_out("seed_a") == 1
    assert bank.lookup(edge, items=0, pos=(100, 200)) == []
    bank.close()


# ---------------------------------------------------------------------------
# 2. Non-SJ climb search & runner integration tests
# ---------------------------------------------------------------------------


def test_wait_samus_controllable_settles_gs11_and_elevator_arrival() -> None:
    wram = _make_stub_wram(room_id=0xA7DE, game_state=11, door_transition=1)

    def _step(e: _StubEnv, _act: np.ndarray) -> None:
        if e.step_i == 3:
            _put_u16(e.wram, ram.ADDR_GAME_STATE, ram.GS_ORDINARY)
            _put_u16(e.wram, ram.ADDR_DOOR_TRANSITION, 0)
            _put_u16(e.wram, skills._ADDR_ELEVATOR_STATUS, 3)
        elif e.step_i == 5:
            _put_u16(e.wram, skills._ADDR_ELEVATOR_STATUS, 0)

    env = _StubEnv(wram, on_step=_step)
    sess = _make_session(env)
    waited = runner._wait_samus_controllable(sess, max_frames=20)
    assert waited == 5
    assert int(sess.state.game_state) == ram.GS_ORDINARY
    assert int(sess.state.door_transition) == 0


def test_build_wall_jump_chords_morph_bomb_and_budget_width_scaling() -> None:
    chords = skills.build_wall_jump_chords(include_morph=True, include_bomb=True)
    for required in ("D/-/-", "D+A", "U/-/-", "X/-/-"):
        assert required in chords
    assert len(chords) == len(set(chords))

    # No deadline or generous deadline keeps full width.
    assert skills._budget_aware_beam_width(160, jobs=1, n_chords=14, max_frames=480, chunk=3, deadline=None) == 160
    assert skills._budget_aware_beam_width(
        160, jobs=4, n_chords=14, max_frames=480, chunk=3, deadline=time.monotonic() + 40.0,
    ) == 160
    # Tight 1-core deadline shrinks width while keeping floor >= 36.
    tight_w = skills._budget_aware_beam_width(
        160, jobs=1, n_chords=14, max_frames=480, chunk=3, deadline=time.monotonic() + 8.0,
    )
    assert 36 <= tight_w < 160


def test_climb_wall_jump_leg_threads_morph_bomb_iframe_watch_and_energy_weight(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: list[beam.BeamSpec] = []

    def _fake_search(start: bytes, spec: beam.BeamSpec, **kwargs: Any) -> list[beam.BeamHit]:
        _ = start, kwargs
        captured.append(spec)
        return [beam.BeamHit(frames=2, actions=np.zeros((2, 12), dtype=np.int8), energy=99, features={})]

    monkeypatch.setattr(beam, "beam_search", _fake_search)
    monkeypatch.setattr(skills, "_try_closed_loop_walljump_climb", lambda *a, **kw: (False, 0, "skip"))

    wram = _make_stub_wram(room_id=0x92FD, width=48, height=48, samus_x=400, samus_y=500, health=99)
    # Place live enemy along climb corridor.
    base = 0x0F78 + 1 * 0x40
    _put_u16(wram, base, 0xDFBF)
    _put_u16(wram, base + 0x02, 410)
    _put_u16(wram, base + 0x06, 380)
    _put_u16(wram, base + 0x14, 20)
    env = _StubEnv(wram)
    sess = _make_session(env)

    ok, _f, _det = skills.climb_wall_jump_leg(
        sess,
        [(400, 500), (400, 260)],
        (400, 260),
        goal_kind="region",
        include_morph=True,
        include_bomb=True,
    )
    assert ok is True
    spec = captured[-1]
    assert "D/-/-" in spec.chords and "X/-/-" in spec.chords
    assert (skills.ADDR_BOMB_COUNTER, 1) in spec.watch
    assert (0x18A8, 4) in spec.watch
    assert spec.stall_depths >= 75
    assert spec.energy_weight < 25.0


def test_build_donor_repair_legs_marks_non_sj_climb_walljump_and_hybrid_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    wram = _make_stub_wram(room_id=0x92FD, width=32, height=32, samus_x=200, samus_y=400, health=99)
    env = _StubEnv(wram)
    cd = ram.read_room_clipdata(env)

    climb_guide = ((200, 400), (200, 320), (200, 220))
    no_sj_legs = runner._build_donor_repair_legs(climb_guide, cd, pathfind.InventoryCaps(), (200, 220))
    assert no_sj_legs and no_sj_legs[0].needs_wall_jump is True

    sj_legs = runner._build_donor_repair_legs(climb_guide, cd, pathfind.InventoryCaps(space_jump=True), (200, 220))
    assert sj_legs and sj_legs[0].needs_wall_jump is False

    flat_legs = runner._build_donor_repair_legs(((100, 200), (300, 200)), cd, pathfind.InventoryCaps(), (300, 200))
    assert flat_legs and flat_legs[0].needs_wall_jump is False

    # Hybrid morph+walljump leg falls through to regular beam search when climb_wall_jump_leg misses.
    sess = _make_session(env)
    hybrid_leg = pathfind.GuideLeg(
        guide=((200, 400), (200, 260)),
        ascending=True, needs_morph=True, needs_bomb=False, needs_shoot=False,
        needs_power_bomb=False, needs_super=False, needs_wall_jump=True,
        goal_x=(176, 224), goal_y=(236, 284),
    )
    wj_called: list[bool] = []
    beam_called: list[bool] = []
    monkeypatch.setattr(
        runner.skills,
        "climb_wall_jump_leg",
        lambda *a, **kw: (wj_called.append(bool(kw.get("include_morph"))) or (False, 0, "wall_jump_no_hit")),
    )
    monkeypatch.setattr(
        runner.beam,
        "beam_search",
        lambda *a, **kw: (beam_called.append(True) or [SimpleNamespace(actions=np.zeros((2, 12), dtype=np.uint8))]),
    )
    ok, frames, reason, _done = runner._execute_legs_tier1(
        sess, [hybrid_leg], clipdata=cd, caps=pathfind.InventoryCaps(morph=True),
        start_room_id=0x92FD, target_px=(200, 260), goal_kind="region",
        use_rom=None, item_plm_slot=None, item_name=None, lock_color=None,
        is_elevator=False, use_reactive=False, width=160, max_frames_per_leg=400, jobs=1, log=None,
    )
    assert ok is True and reason == "" and frames == 2
    assert wj_called and all(wj_called)
    assert beam_called == [True]


def _nested_child_probe() -> bool:
    return True


def _case_job_spawns_child(job: Any) -> list[dict[str, Any]]:
    import multiprocessing as mp
    import os

    opts, cases = job
    # Verify worker is non-daemonic and can spawn a nested pool (as beam_search does).
    assert not mp.current_process().daemon
    with mp.get_context("spawn").Pool(1) as nested:
        assert nested.apply(_nested_child_probe) is True
    return [{"case": str(c.path), "rom": opts.rom, "max_jobs": os.environ.get("RETRO_SM_MAX_JOBS")} for c in cases]


def test_gym_run_cases_uses_non_daemonic_workers_and_single_rollout_env(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    import multiprocessing as mp
    import os
    from super_metroid.maprando import gym as mr_gym
    from super_metroid.maprando.ledger import FailureCase

    # 1. _case_job sets RETRO_SM_MAX_JOBS=1 and SUPER_METROID_ROLLOUT_JOBS=1 before running.
    monkeypatch.delenv("RETRO_SM_MAX_JOBS", raising=False)
    monkeypatch.delenv("SUPER_METROID_ROLLOUT_JOBS", raising=False)

    class _FakeGym:
        def __init__(self, *a: Any, **kw: Any) -> None:
            self.env = SimpleNamespace(em=SimpleNamespace(set_state=lambda _b: None), close=lambda: None)
            self.logic = None

    monkeypatch.setattr(mr_gym, "RoomGym", _FakeGym)
    monkeypatch.setattr(mr_gym.runner, "perceive_room", lambda *a, **kw: None)
    monkeypatch.setattr(mr_gym, "_attempt", lambda *a, **kw: (True, "controller", "ok", 10, None))

    fc = FailureCase(
        path=tmp_path / "c1.npz",
        state=b"s",
        meta={
            "rom": str(tmp_path / "seed1.sfc"), "room": "Test", "room_id": 0x91F8,
            "from_node": 1, "to_node": 2, "kind": "door", "strat_names": [], "detail": "step_time_cap",
        },
    )
    opts = mr_gym.SweepOptions(rom=str(tmp_path / "seed1.sfc"), tier="controller", bank_path=str(tmp_path / "b.sqlite"))
    rows_direct = mr_gym._case_job((opts, [fc]))
    assert len(rows_direct) == 1 and rows_direct[0]["ok"] is True
    assert os.environ.get("RETRO_SM_MAX_JOBS") == "1"
    assert os.environ.get("SUPER_METROID_ROLLOUT_JOBS") == "1"

    # 2. run_cases spawns non-daemonic ctx.Process workers (verified via spy Process wrapper
    # AND live _case_worker running a nested spawn Pool inside a real non-daemonic child!).
    seen_daemons: list[bool | None] = []
    orig_ctx = mp.get_context("spawn")

    class _SpyCtx:
        def Queue(self) -> Any:
            return orig_ctx.Queue()

        def Process(self, *a: Any, **kw: Any) -> Any:
            seen_daemons.append(kw.get("daemon"))
            # Run _case_job_spawns_child inside the real spawned non-daemonic child process.
            job_arg, q_arg = kw["args"]
            return orig_ctx.Process(target=_run_nested_case_worker, args=(job_arg, q_arg), daemon=kw.get("daemon"))

    monkeypatch.setattr(mr_gym.mp, "get_context", lambda *_a, **_kw: _SpyCtx())
    out = list(mr_gym.run_cases([fc], tier="search", bank_path=tmp_path / "b.sqlite", step_seconds=5.0, jobs=2))
    assert seen_daemons == [False]
    assert len(out) == 1 and out[0]["ok"] is True


def _run_nested_case_worker(job: Any, results: Any) -> None:
    import multiprocessing as mp

    assert not mp.current_process().daemon
    with mp.get_context("spawn").Pool(1) as nested:
        assert nested.apply(_nested_child_probe) is True
    results.put((True, [{"case": str(job[1][0].path), "ok": True}]))


# ---------------------------------------------------------------------------
# 3. Wave 3 regression guards, proven-donor ranking, restaging & stepped climb
# ---------------------------------------------------------------------------


def test_try_bank_rejects_post_settle_death_and_restores_cleanly(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    room_id = 0xAC83
    exit_ptr = 0x9444
    target_px = (248, 136)
    edge = sb.EdgeKey.of(room_id, "door", target_px)

    acts = np.zeros((10, 12), dtype=np.uint8)
    acts[:, 7] = 1
    trace = np.zeros((11, 6), dtype=np.int32)
    for i in range(11):
        trace[i] = (40 + i * 2, 136, 9, 2, 0, 1 if i < 9 else 0)
    bank = sb.SolutionBank(tmp_path / "b.sqlite")
    assert bank.add(sb.Solution(edge=edge, items=0, beams=0, actions=acts, trace=trace, exit_ptr=exit_ptr, origin="gym"))

    def _step(e: _StubEnv, act: np.ndarray) -> None:
        if int(act[7]) == 1 and e.step_i >= 8:
            _put_u16(e.wram, ram.ADDR_ROOM_ID, 0xAC90)
            _put_u16(e.wram, ram.ADDR_DOOR_DEF_PTR, exit_ptr)
            _put_u16(e.wram, ram.ADDR_HEALTH, 5)

    def _kill_on_settle(s: Any, *_a: Any, **_kw: Any) -> tuple[bool, int]:
        _put_u16(s.env.wram, ram.ADDR_HEALTH, 0)
        s.sync_state()
        return True, 2

    monkeypatch.setattr(sb.reactive_nav, "_wait_door_transition_recorded", _kill_on_settle)
    monkeypatch.setattr(
        sb.reactive_nav,
        "run_reactive_nav",
        lambda *a, **kw: SimpleNamespace(reached=False, reason="stalled", frames=0, last_in_room_px=None),
    )

    wram = _make_stub_wram(room_id=room_id, samus_x=40, samus_y=136, health=99)
    env = _StubEnv(wram, on_step=_step)
    sess = _make_session(env)
    snap0 = env.get_state()

    attempt = sb.try_bank(sess, bank, target_px, goal_kind="door", max_trials=6)
    assert attempt.ok is False
    assert attempt.how == ""
    assert attempt.row_id == 0
    assert env.get_state() == snap0 and sess.frame == 0 and sess.frames == []
    bank.close()


def test_try_bank_keeps_proven_hits_donor_over_late_grazes_and_sweeps_wait_grid(tmp_path: Path) -> None:
    room_id = 0xAD5E
    exit_ptr = 0x9555
    target_px = (500, 136)
    edge = sb.EdgeKey.of(room_id, "door", target_px)
    bank = sb.SolutionBank(tmp_path / "b.sqlite")

    # Add 10 unproven (hits=0) wrong-door donors that graze near (40, 136) only at frame 200+.
    for k in range(10):
        acts = np.zeros((240, 12), dtype=np.uint8)
        acts[:, 6] = 1
        trace = np.zeros((241, 6), dtype=np.int32)
        trace[:, 0] = 200 + k * 24
        trace[:, 1] = 300
        trace[:, 2] = 9
        trace[:, 5] = 1
        trace[200 + k] = (40 + (k % 3), 136, 9, 0, 0, 1)
        assert bank.add(sb.Solution(edge=edge, items=0, beams=0, actions=acts, trace=trace, exit_ptr=exit_ptr, origin=f"g{k}"))

    # Add 1 proven donor (lacks HiJump+SpaceJump) with hits=12 that only wins at wait=5, join=9.
    acts_ok = np.zeros((30, 12), dtype=np.uint8)
    acts_ok[9:, 7] = 1
    acts_ok[9:, 0] = 1  # distinct action marker from frame 9+
    trace_ok = np.zeros((31, 6), dtype=np.int32)
    for i in range(31):
        trace_ok[i] = (40 + (0 if i in (0, 3, 6, 9) else 20), 136, 9, 0, 0, 1 if i < 28 else 0)
    assert bank.add(
        sb.Solution(
            edge=edge,
            items=ram.HI_JUMP_MASK | ram.SPACE_JUMP_MASK,
            beams=0,
            actions=acts_ok,
            trace=trace_ok,
            exit_ptr=exit_ptr,
            origin="proven",
        )
    )
    cands = bank.lookup(edge, items=0, pos=(40, 136), limit=20, has_liquid=False)
    proven_row = next(d.row_id for d in cands if d.origin == "proven")
    for _ in range(12):
        bank.note_use([], proven_row)

    cands_after = bank.lookup(edge, items=0, pos=(40, 136), limit=20, has_liquid=False)
    assert next(d.hits for d in cands_after if d.row_id == proven_row) == 12

    def _step(e: _StubEnv, act: np.ndarray) -> None:
        # Succeed ONLY when 5 idle wait frames preceded the join=9 marker action.
        if e.step_i == 6 and int(act[0]) == 1 and int(act[7]) == 1:
            _put_u16(e.wram, ram.ADDR_ROOM_ID, 0xAD99)
            _put_u16(e.wram, ram.ADDR_DOOR_DEF_PTR, exit_ptr)

    wram = _make_stub_wram(room_id=room_id, samus_x=40, samus_y=136, health=99)
    env = _StubEnv(wram, on_step=_step)
    sess = _make_session(env)
    attempt = sb.try_bank(sess, bank, target_px, goal_kind="door", max_trials=150)
    assert attempt.ok is True
    assert attempt.how == "replay"
    assert attempt.row_id == proven_row
    bank.close()


def test_unlock_and_finish_door_restages_side_ledge_when_initial_unlock_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    room_id = 0xA1AD
    exit_ptr = 0x9111
    target_px = (504, 136)
    edge = sb.EdgeKey.of(room_id, "door", target_px)
    donor = sb.Solution(
        edge=edge,
        items=0,
        beams=0,
        actions=np.zeros((20, 12), dtype=np.uint8),
        trace=np.zeros((21, 6), dtype=np.int32),
        exit_ptr=exit_ptr,
    )
    goal = sb._Goal(edge=edge, target_px=target_px)

    wram = _make_stub_wram(room_id=room_id, width=32, height=16, samus_x=428, samus_y=187, health=99)
    # Red door cap PLM at tile (30, 6) -> (488, 104).
    _put_u16(wram, plm.ADDR_PLM_ID, 0xC88A)
    _put_u16(wram, plm.ADDR_PLM_BLOCK, 2 * (6 * 32 + 30))
    env = _StubEnv(wram)
    sess = _make_session(env)

    unlock_calls: list[tuple[int, int]] = []
    nav_targets: list[tuple[str, tuple[int, int]]] = []

    def _fake_unlock(s: Any, cap_px: tuple[int, int], _color: str, **_kw: Any) -> tuple[bool, int]:
        unlock_calls.append(cap_px)
        # First call fails while Samus is down in the pit (y=187); succeeds after restaging.
        return (int(s.sync_state().samus_y) <= 145), 10

    def _fake_nav(s: Any, tgt: tuple[int, int], **kw: Any) -> Any:
        gkind = kw.get("goal_kind", "region")
        nav_targets.append((gkind, tgt))
        if gkind == "region":
            _put_u16(s.env.wram, ram.ADDR_SAMUS_X, int(tgt[0]))
            _put_u16(s.env.wram, ram.ADDR_SAMUS_Y, int(tgt[1]))
            s.sync_state()
            return SimpleNamespace(reached=True, reason="ok", frames=20, last_in_room_px=tgt)
        _put_u16(s.env.wram, ram.ADDR_ROOM_ID, 0xA1B0)
        _put_u16(s.env.wram, ram.ADDR_DOOR_DEF_PTR, exit_ptr)
        s.sync_state()
        return SimpleNamespace(reached=True, reason="door_entered", frames=15, last_in_room_px=(496, 136))

    monkeypatch.setattr(sb.skills, "open_locked_door_at_cap", _fake_unlock)
    monkeypatch.setattr(sb.reactive_nav, "run_reactive_nav", _fake_nav)

    out = sb.BankAttempt()
    ok = sb._unlock_and_finish_door(
        sess, donor, 10, room_id, goal,
        lock_color="red", door_direction="right", hp0=99, allowed=98,
        stop_at=time.monotonic() + 5.0, out=out,
    )
    assert ok is True
    assert len(unlock_calls) == 2
    assert nav_targets[0][0] == "region" and nav_targets[0][1] == (460, 128)
    assert nav_targets[-1][0] == "door"


def test_stepped_climb_advances_when_samus_lands_above_checkpoint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from super_metroid.maprando import reactive_nav

    wram = _make_stub_wram(room_id=0xB2DA, width=48, height=64, samus_x=408, samus_y=900, health=99)
    env = _StubEnv(wram)
    sess = _make_session(env)
    clip = np.zeros((64, 48), dtype=np.uint8)
    clip[0, 0] = 0x8  # non-empty solid geometry
    cd = ram.RoomClipdata(width=48, height=64, clip=clip, bts=np.zeros_like(clip))

    guide = [(408, 900), (408, 792), (560, 760)]
    seen_targets: list[tuple[int, int]] = []

    def _fake_wj(*_a: Any, **_kw: Any) -> tuple[bool, int, str]:
        return False, 0, "wj_no_hit"

    def _fake_nav(s: Any, tgt: tuple[int, int], **_kw: Any) -> Any:
        seen_targets.append((int(tgt[0]), int(tgt[1])))
        if len(seen_targets) == 1:
            # Simulates Fireflea cp1: Samus jumps 35px ABOVE wp=(408,792) -> hypot=35.1 > 28!
            _put_u16(s.env.wram, ram.ADDR_SAMUS_X, 406)
            _put_u16(s.env.wram, ram.ADDR_SAMUS_Y, 757)
            s.sync_state()
            return SimpleNamespace(reached=False, reason="stalled", frames=30, last_in_room_px=(406, 757))
        _put_u16(s.env.wram, ram.ADDR_SAMUS_X, 560)
        _put_u16(s.env.wram, ram.ADDR_SAMUS_Y, 760)
        s.sync_state()
        return SimpleNamespace(reached=True, reason="ok", frames=25, last_in_room_px=(560, 760))

    monkeypatch.setattr(skills, "_try_closed_loop_walljump_climb", _fake_wj)
    monkeypatch.setattr(reactive_nav, "run_reactive_nav", _fake_nav)

    meta: dict[str, Any] = {}
    ok, frames, det = skills._try_closed_loop_stepped_climb(
        sess, guide, (560, 760), goal_kind="region", clipdata=cd,
        max_frames=300, deadline=time.monotonic() + 5.0, nav_meta=meta,
    )
    assert ok is True and det == "ok" and frames == 55
    assert seen_targets == [(408, 792), (560, 760)]
    assert meta.get("wj_tier") == "closed_loop_stepped"


# ---------------------------------------------------------------------------
# 4. Wave 4 macro_search speedup, tall WJ leg split, safe prefix & farm bail
# ---------------------------------------------------------------------------


def test_effective_donor_items_drops_unused_space_jump_without_sj_pose_or_reversal() -> None:
    edge = sb.EdgeKey.of(0x92FD, "door", (264, 904))
    acts = np.zeros((20, 12), dtype=np.uint8)
    # Downward / flat trace: no 0x1B/0x1C pose and no mid-air vy>0 -> vy<0 reversal.
    trace_flat = np.zeros((21, 6), dtype=np.int32)
    trace_flat[:, 0] = 500
    trace_flat[:, 1] = np.linspace(600, 900, 21, dtype=np.int32)
    trace_flat[:, 2] = 0x09  # running
    trace_flat[:, 4] = 2  # falling only
    trace_flat[:, 5] = 1
    sol_flat = sb.Solution(edge=edge, items=ram.SPACE_JUMP_MASK | ram.VARIA_MASK, beams=0, actions=acts, trace=trace_flat, exit_ptr=0x9001)
    assert not (sb._effective_donor_items(sol_flat) & ram.SPACE_JUMP_MASK)

    # Trace with mid-air falling->rising reversal (vy>0 -> vy<0) keeps SPACE_JUMP_MASK.
    trace_rev = trace_flat.copy()
    trace_rev[10, 4] = 3
    trace_rev[11, 4] = -4
    sol_rev = replace(sol_flat, trace=trace_rev)
    assert sb._effective_donor_items(sol_rev) & ram.SPACE_JUMP_MASK


def test_try_bank_prefers_safe_non_lethal_prefix_over_lethal_prefix(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    room_id = 0x9D19
    exit_ptr = 0x9777
    target_px = (1016, 136)
    edge = sb.EdgeKey.of(room_id, "door", target_px)
    bank = sb.SolutionBank(tmp_path / "b.sqlite")

    # Donor A (acts[:, 6]=1): stays on track 65f then takes lethal damage (hp -> 0) at frame 64.
    acts_a = np.zeros((80, 12), dtype=np.uint8)
    acts_a[:, 6] = 1
    trace_a = np.zeros((81, 6), dtype=np.int32)
    for i in range(81):
        trace_a[i] = (550, 646 - i * 4, 9, 0, 0, 1 if i < 78 else 0)
    assert bank.add(sb.Solution(edge=edge, items=0, beams=0, actions=acts_a, trace=trace_a, exit_ptr=exit_ptr, origin="lethal"))

    # Donor B (acts[:, 7]=1): stays on track 50f with 0 damage then drifts.
    acts_b = np.zeros((80, 12), dtype=np.uint8)
    acts_b[:, 7] = 1
    trace_b = np.zeros((81, 6), dtype=np.int32)
    for i in range(81):
        trace_b[i] = (550, 646 - i * 4, 9, 0, 0, 1 if i < 78 else 0)
    assert bank.add(sb.Solution(edge=edge, items=ram.VARIA_MASK, beams=0, actions=acts_b, trace=trace_b, exit_ptr=exit_ptr, origin="safe"))

    def _step(e: _StubEnv, act: np.ndarray) -> None:
        sy = int(e.wram[ram.ADDR_SAMUS_Y]) | (int(e.wram[ram.ADDR_SAMUS_Y + 1]) << 8)
        if int(act[6]) == 1:
            _put_u16(e.wram, ram.ADDR_SAMUS_Y, max(100, sy - 4))
            if e.step_i >= 62:
                _put_u16(e.wram, ram.ADDR_HEALTH, 0)
        elif int(act[7]) == 1:
            if e.step_i <= 50:
                _put_u16(e.wram, ram.ADDR_SAMUS_Y, max(100, sy - 4))
            else:
                _put_u16(e.wram, ram.ADDR_SAMUS_X, 900)

    seen_hp_on_stitch: list[int] = []

    def _fake_nav(s: Any, _tgt: Any, **kw: Any) -> Any:
        st_c = s.sync_state()
        seen_hp_on_stitch.append(int(st_c.health))
        if kw.get("goal_kind") == "door" and int(st_c.health) > 0:
            _put_u16(s.env.wram, ram.ADDR_ROOM_ID, 0x9D20)
            _put_u16(s.env.wram, ram.ADDR_DOOR_DEF_PTR, exit_ptr)
            s.sync_state()
            return SimpleNamespace(reached=True, reason="door_entered", frames=10, last_in_room_px=(1000, 136))
        return SimpleNamespace(reached=False, reason="stalled", frames=5, last_in_room_px=None)

    monkeypatch.setattr(sb.reactive_nav, "run_reactive_nav", _fake_nav)
    monkeypatch.setattr(sb, "_try_donor_stitch", lambda *a, **kw: False)

    wram = _make_stub_wram(room_id=room_id, samus_x=550, samus_y=646, health=21)
    env = _StubEnv(wram, on_step=_step)
    sess = _make_session(env)
    attempt = sb.try_bank(sess, bank, target_px, goal_kind="door", max_trials=16)
    assert attempt.ok is True
    assert attempt.how == "prefix+controller"
    assert seen_hp_on_stitch and seen_hp_on_stitch[0] == 21
    bank.close()


def test_filtered_macro_actions_and_split_tall_walljump_legs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    wram = _make_stub_wram(room_id=0x92FD, width=32, height=32, samus_x=100, samus_y=200, health=99)
    env = _StubEnv(wram)
    st_no_sj = ram.parse_env_state(env)
    monkeypatch.setattr(runner.macro_search, "shot_block_cells", lambda _e: np.array([], dtype=np.int64))

    m_no_sj = runner._filtered_macro_actions(env, pathfind.InventoryCaps(), st_no_sj, strat_names=("Base",))
    kinds_no_sj = {k for k, _ in m_no_sj}
    assert "sj" not in kinds_no_sj
    assert "super" not in kinds_no_sj
    assert "shoot" not in kinds_no_sj and "shootspin" not in kinds_no_sj
    assert "jump" in kinds_no_sj and "spin" in kinds_no_sj

    _put_u16(env.wram, ram.ADDR_SUPER_MISSILES, 5)
    st_sj = ram.parse_env_state(env)
    monkeypatch.setattr(runner.macro_search, "shot_block_cells", lambda _e: np.array([123], dtype=np.int64))
    m_sj = runner._filtered_macro_actions(env, pathfind.InventoryCaps(space_jump=True), st_sj, strat_names=("Base",))
    kinds_sj = {k for k, _ in m_sj}
    assert {"sj", "super", "shoot", "shootspin"} <= kinds_sj

    # Tall 1,536px vertical non-SJ wall-jump leg (Climb L4) splits into 4 reachable <=420px legs.
    tall_leg = pathfind.GuideLeg(
        guide=((456, 1864), (456, 328)),
        ascending=True, needs_morph=False, needs_bomb=False, needs_shoot=False,
        needs_power_bomb=False, needs_super=False, needs_wall_jump=True,
        goal_x=(432, 480), goal_y=(304, 352),
    )
    split = runner._split_tall_walljump_legs([tall_leg], caps=pathfind.InventoryCaps())
    assert len(split) == 4
    assert split[0].guide[0] == (456, 1864)
    assert split[-1].guide[-1] == (456, 328)
    assert all(l.needs_wall_jump and (l.guide[0][1] - l.guide[-1][1]) <= 420 for l in split)
    # Space Jump keeps the single leg intact.
    assert len(runner._split_tall_walljump_legs([tall_leg], caps=pathfind.InventoryCaps(space_jump=True))) == 1


def test_navigate_in_room_unstarves_macro_search_and_tries_handoff_prefix_first(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    wram = _make_stub_wram(room_id=0x92FD, width=48, height=80, samus_x=394, samus_y=1211, health=99)
    env = _StubEnv(wram)
    env.rom_path = str(tmp_path / "seed.sfc")
    sess = _make_session(env)

    # Reactive nav advances 10 tiles closer (producing best_prefix) then stalls.
    prefix_snap = env.get_state()
    best_acts = [np.zeros(12, dtype=np.uint8) for _ in range(5)]
    monkeypatch.setattr(runner.skills, "prepare_room_approach", lambda *a, **kw: ("", 0))
    monkeypatch.setattr(
        runner.reactive_nav,
        "run_reactive_nav",
        lambda *a, **kw: SimpleNamespace(
            reached=False, reason="stalled", frames=50, last_in_room_px=(405, 627),
            best_snapshot=prefix_snap, best_actions_prefix_len=5, actions=best_acts,
            start_dist_tiles=60.0, best_dist_tiles=30.0,
        ),
    )
    leg0 = pathfind.GuideLeg(
        guide=((394, 1211), (8, 136)),
        ascending=True, needs_morph=False, needs_bomb=False, needs_shoot=False,
        needs_power_bomb=False, needs_super=False, needs_wall_jump=True,
        goal_x=(0, 32), goal_y=(112, 160),
    )
    monkeypatch.setattr(runner, "_plan_guide_legs", lambda *a, **kw: [leg0])
    monkeypatch.setattr(runner, "_execute_legs_tier1", lambda *a, **kw: (False, 0, "walljump_no_hit", False))
    monkeypatch.setattr(runner.macro_search, "shot_block_cells", lambda _e: np.array([], dtype=np.int64))

    macro_calls: list[dict[str, Any]] = []

    def _fake_macro(s: Any, tgt: Any, fin: Any, **kw: Any) -> bool:
        _ = tgt, fin
        macro_calls.append({"frame": s.frame, **kw})
        return True

    monkeypatch.setattr(runner.macro_search, "search_macro_path", _fake_macro)

    meta: dict[str, Any] = {}
    ok, _f, det = runner.navigate_in_room(
        sess, (8, 136), goal_kind="door", deadline=time.monotonic() + 15.0, nav_meta=meta,
    )
    assert ok is True and det == "ok"
    assert meta.get("tier") == "handoff+macro_search"
    assert len(macro_calls) == 1
    assert macro_calls[0]["frame"] == 5  # replayed best_prefix before root!
    assert "sj" not in {k for k, _ in macro_calls[0]["macros"]}
    assert macro_calls[0]["min_gain_tiles"] >= 4.0


def test_farm_kill_bails_early_when_zero_kills_across_first_three_delays(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    wram = _make_stub_wram(room_id=0xA293, width=32, height=16, samus_x=200, samus_y=136, health=99)
    # Place 1 live farmable enemy nearby at (240, 136) with 500 HP that takes damage but never dies.
    base = 0x0F78
    _put_u16(wram, base, 0xDFBF)
    _put_u16(wram, base + 0x02, 240)
    _put_u16(wram, base + 0x06, 136)
    _put_u16(wram, base + 0x14, 500)

    def _step(e: _StubEnv, act: np.ndarray) -> None:
        if int(act[0]) == 1 or int(act[9]) == 1:
            hp_e = int(e.wram[base + 0x14]) | (int(e.wram[base + 0x15]) << 8)
            if hp_e > 400:
                _put_u16(e.wram, base + 0x14, hp_e - 1)

    env = _StubEnv(wram, on_step=_step)
    sess = _make_session(env)
    restore_calls = {"n": 0}
    orig_restore = skills._restore_snapshot

    def _spy_restore(s: Any, snap: bytes, f0: int) -> None:
        restore_calls["n"] += 1
        orig_restore(s, snap, f0)

    monkeypatch.setattr(skills, "_restore_snapshot", _spy_restore)
    monkeypatch.setattr(skills, "_read_rom_enemy_meta", lambda *_a, **_kw: ((0, 0, 50, 0), b"\x02" * 22))
    monkeypatch.setattr(skills, "_enemy_drop_weight", lambda *_a, **_kw: 50)
    monkeypatch.setattr(skills, "_enemy_beam_vuln", lambda *_a, **_kw: True)
    monkeypatch.setattr(skills, "_enemy_bomb_vuln", lambda *_a, **_kw: False)

    ok, _f, det = skills.farm_kill(
        sess, resource="Super", target_gain=1, max_cycles=1, max_frames_per_cycle=60,
    )
    assert ok is False and det == "no_resource_gained"
    # 3 delays tried (idx 0, 1, 2 -> 2 restores between attempts + 1 final restore = 3), not all 16!
    assert restore_calls["n"] <= 3


# ---------------------------------------------------------------------------
# 6. Wave 5 M7 generalization, Tourian leg-chain, backtrack hooks, and holdout CLI
# ---------------------------------------------------------------------------


def test_cross_big_boy_room_waits_for_sidehopper_at_low_hp(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    wram = _make_stub_wram(room_id=0xDCB1, width=64, height=16, samus_x=660, samus_y=182, health=7)
    # Place live Sidehopper (0xED7F) in x=550 initially; clear it after 130 frames.
    base = 0x0F78
    _put_u16(wram, base, 0xED7F)
    _put_u16(wram, base + 0x02, 550)
    _put_u16(wram, base + 0x06, 182)
    _put_u16(wram, base + 0x14, 100)

    def _step(e: _StubEnv, act: np.ndarray) -> None:
        if e.step_i >= 130:
            _put_u16(e.wram, base + 0x14, 0)  # Sidehopper cleared
        sx = int(e.wram[ram.ADDR_SAMUS_X]) | (int(e.wram[ram.ADDR_SAMUS_X + 1]) << 8)
        if int(act[6]) == 1:  # LEFT
            nx = max(100, sx - 10)
            _put_u16(e.wram, ram.ADDR_SAMUS_X, nx)
            # Walking into active Sidehopper at x <= 580 kills low-HP Samus.
            hp_h = int(e.wram[base + 0x14]) | (int(e.wram[base + 0x15]) << 8)
            if hp_h > 0 and nx <= 580:
                _put_u16(e.wram, ram.ADDR_HEALTH, 0)

    monkeypatch.setattr(
        runner.reactive_nav,
        "run_reactive_nav",
        lambda s, *_a, **_kw: SimpleNamespace(reached=True, reason="door_entered", frames=5, last_in_room_px=(100, 182)),
    )

    env = _StubEnv(wram, on_step=_step)
    sess = _make_session(env)
    ok, used, det = skills.cross_big_boy_room(sess, max_frames=400)
    assert ok is True and det == "ok"
    assert used >= 130
    assert int(sess.state.health) == 7


def test_stage_and_spark_aqueduct_item_stages_and_restores_correctly(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    items = ram.GRAVITY_MASK | ram.SPEED_BOOSTER_MASK
    wram = _make_stub_wram(room_id=0xD5A7, width=96, height=48, samus_x=41, samus_y=136, health=99, items=items)
    env = _StubEnv(wram)
    sess = _make_session(env)

    nav_targets: list[tuple[int, int]] = []
    spark_calls: list[dict[str, Any]] = []

    def _fake_nav(s: Any, tgt: tuple[int, int], **_kw: Any) -> Any:
        nav_targets.append((int(tgt[0]), int(tgt[1])))
        _put_u16(s.env.wram, ram.ADDR_SAMUS_X, 180)
        _put_u16(s.env.wram, ram.ADDR_SAMUS_Y, 650)
        s.step(np.zeros(12, dtype=np.uint8), "stage")
        return SimpleNamespace(reached=True, reason="region_reached", frames=1)

    def _fake_spark_ok(s: Any, **kw: Any) -> int:
        spark_calls.append(dict(kw))
        s.step(np.zeros(12, dtype=np.uint8), "spark")
        return 42

    monkeypatch.setattr(runner.reactive_nav, "run_reactive_nav", _fake_nav)
    monkeypatch.setattr(skills, "spark_up_runway", _fake_spark_ok)

    used = skills.stage_and_spark_aqueduct_item(sess, live_mode=False)
    assert used == 42
    assert nav_targets == [(180, 650)]
    assert spark_calls and spark_calls[0]["store_x"] == (1105, 1145) and spark_calls[0]["top_y"] == 112

    # Failure in non-live mode restores bit-exact start snapshot (x=41, y=136).
    env2 = _StubEnv(wram)
    sess2 = _make_session(env2)
    monkeypatch.setattr(skills, "spark_up_runway", lambda *_a, **_kw: 0)
    used_fail = skills.stage_and_spark_aqueduct_item(sess2, live_mode=False)
    assert used_fail == 0
    assert (int(sess2.state.samus_x), int(sess2.state.samus_y)) == (41, 136)

    # Failure in live mode never restores and returns committed staging frames.
    env3 = _StubEnv(wram)
    sess3 = _make_session(env3)
    used_live = skills.stage_and_spark_aqueduct_item(sess3, live_mode=True)
    assert used_live >= 1
    assert (int(sess3.state.samus_x), int(sess3.state.samus_y)) == (180, 650)


def test_join_frames_scored_guarantees_near_entry_frame() -> None:
    trace = np.zeros((80, 6), dtype=np.int16)
    trace[:, 5] = 1
    # Frame 0..5 are near entry (100, 200) with slightly different pose (pose=9 vs entry pose=81),
    # while frames 30..45 happen to pass through (100, 200) with exact pose=81.
    trace[:, 0] = 300
    trace[:, 1] = 300
    trace[:6, 0] = 102
    trace[:6, 1] = 200
    trace[:6, 2] = 9
    for idx in (25, 30, 35, 40, 45):
        trace[idx, 0] = 100
        trace[idx, 1] = 200
        trace[idx, 2] = 81
    entry = (100, 200, 81, 0, 0, 1)
    picks = sb._join_frames_scored(entry, trace, max_picks=4, start_idx=0)
    picked_idxs = [j for j, _c in picks]
    assert picked_idxs[0] in (25, 30, 35, 40, 45)
    assert any(j <= 10 for j in picked_idxs)


def test_lookup_low_hp_ranking_and_far_approach_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = sb.SolutionBank(tmp_path / "bank.sqlite")
    room_id = 0xD340
    target_px = (136, 760)
    edge = sb.EdgeKey.of(room_id, "door", target_px)
    acts = np.zeros((40, 12), dtype=np.uint8)
    # Donor 1: exact entry (100, 200) but loses 60 HP (lethal at hp=25).
    tr_lethal = np.zeros((41, 6), dtype=np.int16)
    tr_lethal[:, 0] = 100
    tr_lethal[:, 1] = 200
    tr_lethal[:, 5] = 1
    # Donor 2: 40px farther at (140, 200) but hitless (energy_lost=0).
    tr_safe = np.zeros((41, 6), dtype=np.int16)
    tr_safe[:, 0] = 140
    tr_safe[:, 1] = 200
    tr_safe[:, 5] = 1
    bank.add(sb.Solution(edge=edge, items=0, beams=0, actions=acts, trace=tr_lethal, exit_ptr=0xA5AC, energy_lost=60))
    bank.add(sb.Solution(edge=edge, items=0, beams=0, actions=acts, trace=tr_safe, exit_ptr=0xA5AC, energy_lost=0))

    low_hp_ranked = bank.lookup(edge, items=0, pos=(100, 200), hp=25)
    assert low_hp_ranked[0].energy_lost == 0
    high_hp_ranked = bank.lookup(edge, items=0, pos=(100, 200), hp=299)
    assert high_hp_ranked[0].energy_lost == 60

    # Cross-room far_approach_cands (> 500px away): try_bank hops via reactive_nav then stitches.
    bank2 = sb.SolutionBank(tmp_path / "bank2.sqlite")
    tr_far = np.zeros((50, 6), dtype=np.int16)
    tr_far[:, 0] = 1000
    tr_far[:, 1] = 650
    tr_far[:, 5] = 1
    bank2.add(sb.Solution(edge=edge, items=0, beams=0, actions=np.zeros((49, 12), dtype=np.uint8), trace=tr_far, exit_ptr=0xA5AC, energy_lost=0))

    wram = _make_stub_wram(room_id=room_id, samus_x=100, samus_y=200, health=99)
    env = _StubEnv(wram)
    sess = _make_session(env)
    app_calls: list[tuple[int, int]] = []

    def _fake_nav_far(s: Any, tgt: tuple[int, int], **_kw: Any) -> Any:
        app_calls.append((int(tgt[0]), int(tgt[1])))
        _put_u16(s.env.wram, ram.ADDR_SAMUS_X, 1000)
        _put_u16(s.env.wram, ram.ADDR_SAMUS_Y, 650)
        s.step(np.zeros(12, dtype=np.uint8), "far_hop")
        return SimpleNamespace(reached=True, reason="region_reached", frames=1, last_in_room_px=(1000, 650))

    monkeypatch.setattr(sb.reactive_nav, "run_reactive_nav", _fake_nav_far)
    monkeypatch.setattr(sb, "_try_donor_stitch", lambda *a, **kw: True)
    att = sb.try_bank(sess, bank2, target_px, goal_kind="door", max_wall_s=3.0)
    assert att.ok is True and att.how == "approach+replay"
    assert app_calls == [(1000, 650)]
    bank.close()
    bank2.close()


def test_run_reactive_leg_chain_preserves_chute_exit_corner_and_radius(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    wram = _make_stub_wram(room_id=0xDEDE, width=64, height=96, samus_x=241, samus_y=1387, health=293)
    env = _StubEnv(wram)
    sess = _make_session(env)
    legs = [
        pathfind.GuideLeg(
            guide=((248, 1384), (248, 1368), (280, 1368), (280, 936)),
            ascending=True, needs_morph=False, needs_bomb=False, needs_shoot=False,
            needs_power_bomb=False, needs_super=False, needs_wall_jump=False,
            goal_x=(264, 296), goal_y=(920, 952),
        ),
        pathfind.GuideLeg(
            guide=((280, 936), (312, 536)),
            ascending=True, needs_morph=False, needs_bomb=False, needs_shoot=False,
            needs_power_bomb=False, needs_super=False, needs_wall_jump=False,
            goal_x=(296, 328), goal_y=(520, 552),
        ),
        pathfind.GuideLeg(
            guide=((312, 536), (760, 392)),
            ascending=False, needs_morph=False, needs_bomb=False, needs_shoot=False,
            needs_power_bomb=False, needs_super=False, needs_wall_jump=False,
            goal_x=(744, 776), goal_y=(376, 408),
        ),
    ]
    seen_wps: list[tuple[tuple[int, int], float, str]] = []

    def _fake_nav(s: Any, wp: tuple[int, int], **kw: Any) -> Any:
        seen_wps.append(((int(wp[0]), int(wp[1])), float(kw["goal_radius_px"]), str(kw["goal_kind"])))
        _put_u16(s.env.wram, ram.ADDR_SAMUS_X, int(wp[0]))
        _put_u16(s.env.wram, ram.ADDR_SAMUS_Y, int(wp[1]))
        if kw["goal_kind"] == "door":
            _put_u16(s.env.wram, ram.ADDR_ROOM_ID, 0xA7B3)
        s.sync_state()
        return SimpleNamespace(reached=True, reason=("door_entered" if kw["goal_kind"] == "door" else "region_reached"), frames=20, last_in_room_px=wp)

    monkeypatch.setattr(runner.reactive_nav, "run_reactive_nav", _fake_nav)
    ok, frames, reason, _last_px = runner._run_reactive_leg_chain(
        sess, legs, (760, 392),
        goal_kind="door", lock_color=None, item_plm_slot=None, item_name=None,
        is_elevator=False, elevator_dir=None, start_room_id=0xDEDE,
    )
    assert ok is True and reason == "door_entered" and frames == 80
    # Must visit chute exit corner (280, 1368) with tight 14px radius BEFORE climbing to (280, 936)!
    assert seen_wps == [
        ((280, 1368), 14.0, "region"),
        ((280, 936), 32.0, "region"),
        ((312, 536), 32.0, "region"),
        ((760, 392), 36.0, "door"),
    ]


def test_plan_without_soft_failures_two_pass_sticky_and_preserve_farms() -> None:
    soft_edge = (0x91F8, 1, 2)
    sticky_edge = (0xD5A7, 1, 7)
    farm_key = (0x92FD, 5)
    world = SimpleNamespace(
        failed_attempts={soft_edge: 1, sticky_edge: 3},
        failed_farms={farm_key: 2},
        banned_edges={soft_edge, sticky_edge},
    )
    seen_calls: list[tuple[set[Any], set[Any]]] = []

    def _choose_soft_enough() -> Any:
        seen_calls.append((set(world.banned_edges), set(world.failed_farms)))
        return "plan_via_soft" if soft_edge not in world.banned_edges else None

    plan1 = runner._plan_without_soft_failures(
        world, _choose_soft_enough, sticky=(sticky_edge,), preserve_farms=True,
    )
    assert plan1 == "plan_via_soft"
    # Pass 1 kept sticky_edge banned AND preserved failed_farms!
    assert seen_calls == [({sticky_edge}, {farm_key})]
    assert sticky_edge in world.banned_edges
    assert farm_key in world.failed_farms

    # When Pass 1 fails (only sticky_edge leads out), Pass 2 relaxes sticky_edge while still preserving farms.
    world2 = SimpleNamespace(
        failed_attempts={soft_edge: 1, sticky_edge: 3},
        failed_farms={farm_key: 2},
        banned_edges={soft_edge, sticky_edge},
    )
    seen2: list[tuple[set[Any], set[Any]]] = []

    def _choose_needs_sticky() -> Any:
        seen2.append((set(world2.banned_edges), set(world2.failed_farms)))
        return "plan_via_sticky" if sticky_edge not in world2.banned_edges else None

    plan2 = runner._plan_without_soft_failures(
        world2, _choose_needs_sticky, sticky=(sticky_edge,), preserve_farms=True,
    )
    assert plan2 == "plan_via_sticky"
    assert seen2 == [({sticky_edge}, {farm_key}), (set(), {farm_key})]
    assert farm_key in world2.failed_farms


def test_gym_run_cases_include_holdout_opt_in(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from super_metroid.maprando import gym as mr_gym
    from super_metroid.maprando.ledger import FailureCase

    holdout_case = FailureCase(
        path=tmp_path / "h.npz",
        state=b"state",
        meta={"rom": str(tmp_path / "seed.sfc"), "holdout": True, "room": "Test", "room_id": 0x91F8, "from_node": 1, "to_node": 2, "kind": "door", "detail": "stalled", "strat_names": []},
    )
    # Default include_holdout=False skips holdout cases completely (yields 0 rows without spawning).
    rows_default = list(
        mr_gym.run_cases([holdout_case], tier="bank", bank_path=tmp_path / "b.sqlite", step_seconds=5.0, jobs=1)
    )
    assert rows_default == []

    # Opt-in include_holdout=True passes the case to the worker batch.
    launched: list[list[FailureCase]] = []

    class _FakeProc:
        def __init__(self, target: Any, args: Any, daemon: bool = False) -> None:
            _ = target, daemon
            self._job, self._q = args
            launched.append(list(self._job[1]))

        def start(self) -> None:
            self._q.put((True, [{"ok": True, "case": str(self._job[1][0].path)}]))

        def is_alive(self) -> bool:
            return False

        def join(self, timeout: float | None = None) -> None:
            _ = timeout

        def terminate(self) -> None:
            pass

    class _FakeQ:
        def __init__(self) -> None:
            self._items: list[Any] = []

        def put(self, item: Any) -> None:
            self._items.append(item)

        def get(self, timeout: float | None = None) -> Any:
            _ = timeout
            return self._items.pop(0)

        def close(self) -> None:
            pass

        def join_thread(self) -> None:
            pass

        def cancel_join_thread(self) -> None:
            pass

    fake_ctx = SimpleNamespace(Queue=_FakeQ, Process=_FakeProc)
    monkeypatch.setattr(mr_gym.mp, "get_context", lambda _mode: fake_ctx)
    rows_optin = list(
        mr_gym.run_cases(
            [holdout_case], tier="bank", bank_path=tmp_path / "b.sqlite",
            step_seconds=5.0, jobs=1, include_holdout=True,
        )
    )
    assert len(rows_optin) == 1 and rows_optin[0]["ok"] is True
    assert len(launched) == 1 and launched[0][0].path == holdout_case.path


# ---------------------------------------------------------------------------
# 7. Wave 6 deadline cap, seed_41 cycle breaker, real-run bank/recovery parity,
#    locked-door merged beam, and stitch initial approach / near-cap unlock
# ---------------------------------------------------------------------------


def test_navigate_in_room_unstarves_bank_budget_and_tries_live_recovery_on_stall(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    wram = _make_stub_wram(room_id=0x96BA, width=48, height=144, samus_x=100, samus_y=1200, health=299)
    env = _StubEnv(wram)
    env.rom_path = str(tmp_path / "seed.sfc")
    sess = _make_session(env)

    # 1. Verify search mode runs live_recovery_maneuver + rres2 on a real stalled reactive run (>= 60f).
    stall_acts = [np.zeros(12, dtype=np.uint8) for _ in range(70)]
    rx_calls = {"n": 0}

    def _fake_rx(s: Any, *_a: Any, **_kw: Any) -> Any:
        rx_calls["n"] += 1
        if rx_calls["n"] == 1:
            return SimpleNamespace(
                reached=False, reason="stalled", frames=70, last_in_room_px=(120, 1100),
                best_snapshot=None, best_actions_prefix_len=0, actions=stall_acts,
                start_dist_tiles=40.0, best_dist_tiles=38.0,
            )
        return SimpleNamespace(
            reached=True, reason="door_entered", frames=30, last_in_room_px=(10, 136),
            best_snapshot=None, best_actions_prefix_len=0, actions=[],
            start_dist_tiles=20.0, best_dist_tiles=0.0,
        )

    rec_calls = {"n": 0}

    def _fake_rec(*_a: Any, **_kw: Any) -> Any:
        rec_calls["n"] += 1
        return SimpleNamespace(attempted=True, mode="missed_elevated_ledge", frames=15, displacement_px=24.0, detail="ok")

    leg0 = pathfind.GuideLeg(
        guide=((100, 1200), (10, 136)),
        ascending=True, needs_morph=False, needs_bomb=False, needs_shoot=False,
        needs_power_bomb=False, needs_super=False, needs_wall_jump=False,
        goal_x=(0, 32), goal_y=(112, 160),
    )
    monkeypatch.setattr(runner.skills, "prepare_room_approach", lambda *a, **kw: ("", 0))
    monkeypatch.setattr(runner, "_plan_guide_legs", lambda *a, **kw: [leg0])
    monkeypatch.setattr(runner.reactive_nav, "run_reactive_nav", _fake_rx)
    monkeypatch.setattr(runner, "run_live_recovery_maneuver", _fake_rec)

    meta: dict[str, Any] = {}
    ok, _f, det = runner.navigate_in_room(
        sess, (10, 136), goal_kind="door", deadline=time.monotonic() + 15.0, nav_meta=meta,
    )
    assert ok is True and det == "ok"
    assert rec_calls["n"] == 1
    assert meta.get("tier") == "live_recovery+reactive:door_entered"

    # 2. Verify try_bank gets >= 5.5s (not starved 2.5s) on a 15s step budget.
    seen_bank_wall: list[float] = []

    def _fake_try_bank(*_a: Any, **kw: Any) -> sb.BankAttempt:
        seen_bank_wall.append(float(kw.get("max_wall_s", 0.0)))
        return sb.BankAttempt(ok=True, how="stitch+replay", frames=40, trials=10, row_id=1)

    monkeypatch.setattr(runner, "try_bank", _fake_try_bank)
    monkeypatch.setattr(
        runner.reactive_nav,
        "run_reactive_nav",
        lambda *_a, **_kw: SimpleNamespace(
            reached=False, reason="damage_abort", frames=40, last_in_room_px=None,
            best_snapshot=None, best_actions_prefix_len=0, actions=[],
            start_dist_tiles=40.0, best_dist_tiles=40.0,
        ),
    )
    env2 = _StubEnv(wram)
    env2.rom_path = str(tmp_path / "seed.sfc")
    sess2 = _make_session(env2)
    bank = sb.SolutionBank(tmp_path / "b.sqlite")
    meta2: dict[str, Any] = {}
    ok2, _f2, _d2 = runner.navigate_in_room(
        sess2, (10, 136), goal_kind="door", deadline=time.monotonic() + 14.0,
        nav_meta=meta2, bank=bank,
    )
    assert ok2 is True and meta2.get("tier") == "bank:stitch+replay"
    assert seen_bank_wall and seen_bank_wall[0] >= 5.5
    bank.close()


def test_merged_beam_uses_budget_aware_width_and_locked_door_unlock(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    wram = _make_stub_wram(room_id=0xA011, width=80, height=32, samus_x=1240, samus_y=395, health=79)
    _put_u16(wram, ram.ADDR_MISSILES, 0)
    _put_u16(wram, ram.ADDR_MAX_MISSILES, 5)
    _put_u16(wram, ram.ADDR_SUPER_MISSILES, 5)
    _put_u16(wram, ram.ADDR_MAX_SUPER_MISSILES, 5)
    # Place red door PLM at block (1, 22) -> px (24, 360) near left door (8, 392).
    _put_u16(wram, plm.ADDR_PLM_ID, 0xC848)
    _put_u16(wram, plm.ADDR_PLM_BLOCK, (22 * 80 + 1) * 2)

    env = _StubEnv(wram)
    sess = _make_session(env)
    cd = ram.read_room_clipdata(env)
    caps = pathfind.InventoryCaps(morph=True, bombs=True, supers=True)
    leg0 = pathfind.GuideLeg(
        guide=((1240, 392), (776, 472)), ascending=False, needs_morph=True,
        needs_bomb=False, needs_shoot=False, needs_power_bomb=False, needs_super=False,
        goal_x=(752, 800), goal_y=(448, 496),
    )
    leg1 = pathfind.GuideLeg(
        guide=((776, 472), (8, 392)), ascending=True, needs_morph=True,
        needs_bomb=False, needs_shoot=True, needs_power_bomb=False, needs_super=False,
        goal_x=(-16, 32), goal_y=(368, 416),
    )

    # _build_leg_spec watches ADDR_SUPER_MISSILES on a red door when missiles==0 and supers>0,
    # and includes run+shoot chords on leg.needs_shoot even for region approach.
    spec_red = runner._build_leg_spec(
        env, cd, caps, leg1, start_room_id=0xA011, target_px=(8, 392), is_final=True,
        goal_kind="door", item_plm_slot=None, item_name=None, lock_color="red",
        width=120, max_frames=400, tube=64.0, rom_path=None, jobs=1,
    )
    assert (ram.ADDR_SUPER_MISSILES, 1) in spec_red.watch
    spec_ap = runner._build_leg_spec(
        env, cd, caps, leg1, start_room_id=0xA011, target_px=(24, 392), is_final=True,
        goal_kind="region", item_plm_slot=None, item_name=None, lock_color=None,
        width=120, max_frames=400, tube=96.0, rom_path=None, jobs=1,
    )
    assert "L+B+X" in spec_ap.chords and "R+B+X" in spec_ap.chords

    # On multi-leg failure, merged_spec uses budget-aware width (<280 on tight deadline),
    # targets goal="region" approach_px for locked red door, and calls open_locked_door_at_cap.
    seen_specs: list[beam.BeamSpec] = []
    unlock_calls: list[tuple[tuple[int, int], str]] = []

    def _fake_beam(_snap: bytes, spec: beam.BeamSpec, **_kw: Any) -> list[Any]:
        seen_specs.append(spec)
        # Fail leg 0 (normal + wide) so merged_spec runs at index 2!
        if len(seen_specs) == 3:
            return [SimpleNamespace(actions=np.zeros((2, 12), dtype=np.uint8))]
        if len(seen_specs) == 4:
            return [SimpleNamespace(actions=np.zeros((2, 12), dtype=np.uint8))]
        return []

    def _fake_unlock(s: Any, cap_px: tuple[int, int], lcolor: str, **_kw: Any) -> tuple[bool, int]:
        unlock_calls.append((cap_px, lcolor))
        _put_u16(s.env.wram, ram.ADDR_ROOM_ID, 0xA051)
        s.sync_state()
        return True, 8

    monkeypatch.setattr(runner.beam, "beam_search", _fake_beam)
    monkeypatch.setattr(runner.skills, "open_locked_door_at_cap", _fake_unlock)

    ok, _used, det, done = runner._execute_legs_tier1(
        sess, [leg0, leg1], clipdata=cd, caps=caps, start_room_id=0xA011,
        target_px=(8, 392), goal_kind="door", use_rom=None, item_plm_slot=None,
        item_name=None, lock_color="red", is_elevator=False, use_reactive=False,
        width=160, max_frames_per_leg=600, jobs=1, door_direction="left",
        deadline=time.monotonic() + 8.0, log=None,
    )
    assert ok is True and det == "ok" and done is True
    assert len(seen_specs) >= 3
    merged_sp = seen_specs[2]
    assert merged_sp.goal == "region"
    assert merged_sp.width < 160  # budget-aware width capped tight 8s deadline!
    assert unlock_calls == [((24, 360), "red")]


def test_try_donor_stitch_initial_approach_and_locked_near_cap_unlock(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    room_id = 0xD6FD
    target_px = (504, 648)
    edge = sb.EdgeKey.of(room_id, "door", target_px)
    # Donor trace starts 180px away from Samus at (40, 890) and goes to target_px.
    trace = np.zeros((40, 6), dtype=np.int16)
    trace[:, 0] = np.linspace(40, 504, 40, dtype=np.int16)
    trace[:, 1] = np.linspace(890, 648, 40, dtype=np.int16)
    trace[:, 5] = 1
    donor = sb.Solution(
        edge=edge, items=0, beams=0, actions=np.zeros((39, 12), dtype=np.uint8),
        trace=trace, exit_ptr=0xA5AC, energy_lost=0,
    )
    goal = sb._Goal(edge=edge, target_px=target_px, item_base=None)

    wram = _make_stub_wram(room_id=room_id, samus_x=220, samus_y=890, health=99)
    env = _StubEnv(wram)
    sess = _make_session(env)
    hop_targets: list[tuple[int, int]] = []
    unlock_called = {"n": 0}

    def _fake_nav_hop(s: Any, wp: tuple[int, int], **_kw: Any) -> Any:
        hop_targets.append((int(wp[0]), int(wp[1])))
        # Simulate stalling 40px in front of the closed green door cap!
        _put_u16(s.env.wram, ram.ADDR_SAMUS_X, 470)
        _put_u16(s.env.wram, ram.ADDR_SAMUS_Y, 648)
        s.sync_state()
        return SimpleNamespace(reached=False, reason="stalled", frames=20, last_in_room_px=(470, 648))

    def _fake_unlock_finish(*_a: Any, **_kw: Any) -> bool:
        unlock_called["n"] += 1
        return True

    monkeypatch.setattr(sb.reactive_nav, "run_reactive_nav", _fake_nav_hop)
    monkeypatch.setattr(sb, "_unlock_and_finish_door", _fake_unlock_finish)

    out = sb.BankAttempt()
    ok = sb._try_donor_stitch(
        sess, donor, 0, (), room_id, goal,
        item_plm_slot=None, item_name=None, lock_color="green", door_direction="right",
        is_elevator=False, elevator_direction=None, hp0=99, allowed=98,
        stitch_deadline=time.monotonic() + 3.0, max_deadline=time.monotonic() + 5.0, out=out,
    )
    assert ok is True
    # Hop 0 must approach donor.trace[0] = (40, 890) directly (not skip it via _next_donor_anchor)!
    assert hop_targets[0] == (40, 890)
    # Even though nav_hop returned reached=False, stopping <= 128px from locked door triggers unlock!
    assert unlock_called["n"] == 1


def test_already_collected_transit_and_zero_progress_cycle_breaker(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    from super_metroid.maprando.world import BlindWorldGraph, ExplorationPlan, GoalStep

    room_id = 0xAB3B  # Cosine Room
    wram = _make_stub_wram(room_id=room_id, width=32, height=16, samus_x=40, samus_y=136, health=99)
    env = _StubEnv(wram)
    rom = tmp_path / "seed.sfc"
    rom.write_bytes(b"\x00" * 16)

    perc = runner.RoomPerception(
        room_id=room_id, room_name="Cosine Room", node_id=1,
        samus_px=(40, 136), width_blocks=32, height_blocks=16,
        door_positions_px={1: (8, 136)}, door_locks={1: "blue"},
        item_positions_px={2: (240, 136)}, item_plm_slots={}, visible_items={},
        item_plm_args={}, defeated_boss_flags=frozenset(),
    )
    monkeypatch.setattr(runner.common, "make_maprando_env", lambda *a, **kw: env)
    monkeypatch.setattr(runner, "boot_maprando_to_landing_site", lambda *a, **kw: 1)
    monkeypatch.setattr(runner, "perceive_room", lambda *a, **kw: perc)

    # Plan: walk n1 -> n2 (already-collected item node!) then farm at n2 (seed_41 exact repro!).
    plan_seq = [
        ExplorationPlan(
            goal_kind="farm", target_room=room_id, target_node=2, reason="guided farm Missile",
            steps=(
                GoalStep(room_id=room_id, kind="intra_item", from_node=1, to_node=2),
                GoalStep(room_id=room_id, kind="farm", from_node=2, to_node=2),
            ),
            cost=1.0, can_return=True,
        ),
    ]
    nav_calls: list[tuple[str, tuple[int, int]]] = []
    farm_calls = {"n": 0}

    def _choose(self: Any, cur_rm: int, cur_n: int, _inv: Any, **_kw: Any) -> ExplorationPlan | None:
        if (cur_rm, 2) in self.failed_farms:
            return None
        if cur_n == 1:
            return plan_seq[0]
        # Arrived at n2 -> execute farm!
        return ExplorationPlan(
            goal_kind="farm", target_room=room_id, target_node=2, reason="guided farm Missile",
            steps=(GoalStep(room_id=room_id, kind="farm", from_node=2, to_node=2),),
            cost=1.0, can_return=True,
        )

    def _fake_nav(_s: Any, tgt: tuple[int, int], **kw: Any) -> tuple[bool, int, str]:
        nav_calls.append((str(kw.get("goal_kind")), (int(tgt[0]), int(tgt[1]))))
        return True, 12, "ok"

    def _fake_farm(*_a: Any, **_kw: Any) -> tuple[bool, int, str]:
        farm_calls["n"] += 1
        return False, 5, "no_drops"

    monkeypatch.setattr(BlindWorldGraph, "choose_next_goal", _choose)
    monkeypatch.setattr(runner, "navigate_in_room", _fake_nav)
    monkeypatch.setattr(runner.skills, "farm_kill", _fake_farm)

    rep = runner.run_blind_maprando(rom, max_steps=12, step_seconds=30.0, auto_backtrack=False)
    # Must navigate n1->n2 as goal_kind="region" (already_collected_transit), advance to n2,
    # attempt farm, and exit cleanly well below max_steps (never a 4,942-step loop!).
    assert nav_calls == [("region", (240, 136))]
    assert farm_calls["n"] >= 1
    assert any(st.detail == "already_collected_transit" for st in rep.steps)
    assert len(rep.steps) < 12

    # Also verify general zero-progress repeat-step breaker stops any repeating 0-frame ok step!
    env2 = _StubEnv(wram)
    monkeypatch.setattr(runner.common, "make_maprando_env", lambda *a, **kw: env2)
    single_ac_plan = ExplorationPlan(
        goal_kind="item", target_room=room_id, target_node=2, reason="stuck single item",
        steps=(GoalStep(room_id=room_id, kind="intra_item", from_node=1, to_node=2),),
        cost=1.0, can_return=True,
    )

    def _choose_stuck(self: Any, cur_rm: int, _cur_n: int, _inv: Any, **_kw: Any) -> ExplorationPlan | None:
        if self.failed_attempts.get((cur_rm, 1, 2), 0) >= 2:
            return None
        return single_ac_plan

    monkeypatch.setattr(BlindWorldGraph, "choose_next_goal", _choose_stuck)
    rep2 = runner.run_blind_maprando(rom, max_steps=20, step_seconds=30.0, max_retries=2, auto_backtrack=False)
    assert rep2.stopped_reason == "no_reachable_goals"
    assert len(rep2.steps) <= 6  # Broke immediately on zero-progress repeat (not max_steps=20)!


def test_nav_caps_escalated_step_budget_and_settles_exhaustive_failure(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    from super_metroid.maprando.world import BlindWorldGraph, ExplorationPlan, GoalStep

    room_id = 0xA011
    wram = _make_stub_wram(room_id=room_id, width=80, height=32, samus_x=1240, samus_y=395, health=79)
    env = _StubEnv(wram)
    rom = tmp_path / "seed.sfc"
    rom.write_bytes(b"\x00" * 16)
    perc = runner.RoomPerception(
        room_id=room_id, room_name="Etecoon Energy Tank Room", node_id=4,
        samus_px=(1240, 395), width_blocks=80, height_blocks=32,
        door_positions_px={3: (8, 392), 4: (1272, 392)}, door_locks={3: "red", 4: "blue"},
        item_positions_px={}, item_plm_slots={}, visible_items={},
        item_plm_args={}, defeated_boss_flags=frozenset(),
    )
    monkeypatch.setattr(runner.common, "make_maprando_env", lambda *a, **kw: env)
    monkeypatch.setattr(runner, "boot_maprando_to_landing_site", lambda *a, **kw: 1)
    monkeypatch.setattr(runner, "perceive_room", lambda *a, **kw: perc)

    def _choose(self: Any, cur_rm: int, cur_n: int, _inv: Any, **_kw: Any) -> ExplorationPlan | None:
        if self.failed_attempts.get((cur_rm, 4, 3), 0) >= 2:
            return None
        return ExplorationPlan(
            goal_kind="door", target_room=cur_rm, target_node=3, reason="test wall",
            steps=(GoalStep(room_id=cur_rm, kind="intra_door", from_node=cur_n, to_node=3),),
            cost=1.0, can_return=True,
        )

    seen_budgets: list[int] = []

    def _fake_nav(_s: Any, _tgt: Any, **kw: Any) -> tuple[bool, int, str]:
        dl = kw.get("deadline")
        rem = round(dl - time.monotonic()) if dl is not None else -1
        seen_budgets.append(rem)
        # First 3 tries time out (step_time_cap -> deadline_exceeded); 4th try (at level 1)
        # finishes exhaustively with leg_1_no_hit -> subsequent escalations must drop to 12s!
        if len(seen_budgets) == 5:
            return False, 10, "leg_1_no_hit"
        return False, 10, "deadline_exceeded"

    monkeypatch.setattr(BlindWorldGraph, "choose_next_goal", _choose)
    monkeypatch.setattr(runner, "navigate_in_room", _fake_nav)

    rep = runner.run_blind_maprando(
        rom, max_steps=16, step_seconds=120.0, max_seconds=3000.0, max_retries=2, auto_backtrack=False,
    )
    assert rep.execution_summary["effort_level"] >= 2
    # No single step ever exceeds 240s (2x base), and after exhaustive leg_1_no_hit every
    # further escalation is capped at KNOWN_FAILURE_SECONDS (12s) instead of 480s/960s/1920s!
    assert max(seen_budgets) <= 241
    assert seen_budgets[:5] == [15, 60, 120, 12, 240]
    assert all(b <= 13 for b in seen_budgets[5:])


def test_try_bank_zero_candidates_does_not_step_emulator(tmp_path: Path) -> None:
    bank = sb.SolutionBank(tmp_path / "empty.sqlite")
    wram = _make_stub_wram(room_id=0x91F8, samus_x=100, samus_y=200, health=99)
    env = _StubEnv(wram)
    sess = _make_session(env)
    before = env.get_state()
    att = sb.try_bank(sess, bank, (8, 8), goal_kind="door")
    assert att.ok is False and att.donors == 0 and att.trials == 0
    assert env.step_i == 0 and sess.frame == 0 and env.get_state() == before
    bank.close()




