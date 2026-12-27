"""What a rewind must not erase: failed searches, true cost, failure states and provenance."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from super_metroid.maprando import runner as mr_runner
from super_metroid.maprando.ledger import (
    FIRST_SEARCH_SECONDS,
    KNOWN_FAILURE_SECONDS,
    EffortMemory,
    format_report,
    is_single_shot,
    load_cases,
    summarize_tape,
)
from super_metroid.maprando.runner import run_blind_maprando
from super_metroid.maprando.solution_bank import EdgeKey, Solution, SolutionBank
from super_metroid.maprando.tape import RouteTape
from super_metroid.maprando.world import BlindWorldGraph, GoalStep
from super_metroid.tests.test_maprando_runner import _make_two_branch_hub_env


def _samus(**kw: Any) -> SimpleNamespace:
    base = dict(room_id=0x9D19, samus_x=100, samus_y=200, equipped_items=4, equipped_beams=0, health=99,
                missiles=0, super_missiles=0, power_bombs=0)
    return SimpleNamespace(**{**base, **kw})


def test_effort_memory_skips_a_failed_search_until_the_budget_grows() -> None:
    mem = EffortMemory()
    key = mem.key(_samus(), "door", (900, 300))
    assert [mem.budget(key, 55.0), mem.budget(key, 55.0, deepen=False)] == [FIRST_SEARCH_SECONDS, 55.0]
    mem.note_failure(key, 55.0)
    assert mem.budget(key, 55.0) == KNOWN_FAILURE_SECONDS
    assert mem.budget(key, 120.0) == 120.0  # a larger budget is a new question
    mem.note_failure(key, 120.0)
    mem.note_failure(key, 12.0)  # the short re-check must not lower what is known
    assert mem.budget(key, 120.0) == KNOWN_FAILURE_SECONDS
    mem.level = 1
    assert mem.budget(key, 120.0) == 240.0
    assert mem.budget(key, 0.0) == 0.0  # no cap stays no cap


@pytest.mark.parametrize("change", [
    {"samus_x": 400}, {"equipped_items": 5}, {"health": 199}, {"power_bombs": 5}, {"room_id": 0x9AD9},
])
def test_effort_memory_treats_a_new_situation_as_a_new_problem(change: dict[str, int]) -> None:
    assert EffortMemory.key(_samus(), "door", (900, 300)) != EffortMemory.key(_samus(**change), "door", (900, 300))


def _solution(origin: str, x: int) -> Solution:
    trace = np.zeros((4, 6), dtype=np.int32)
    trace[:, 0], trace[:, 5] = x, 1
    return Solution(edge=EdgeKey(1, "door", 2, 3), items=0, beams=0, actions=np.zeros((3, 12), dtype=np.uint8),
                    trace=trace, exit_ptr=7, origin=origin)


def test_holdout_hides_only_what_the_seed_solved_before(tmp_path: Path) -> None:
    bank = SolutionBank(tmp_path / "b.sqlite")
    bank.add(_solution("seed_a", 10))
    bank.add(_solution("seed_b", 40))
    assert bank.hold_out("seed_a") == 1
    bank.add(_solution("seed_a", 90))
    found = bank.lookup(EdgeKey(1, "door", 2, 3), items=0, pos=(0, 0))
    assert sorted((s.origin, int(s.trace[0][0])) for s in found) == [("seed_a", 90), ("seed_b", 40)]


def test_single_shot_needs_provenance() -> None:
    seg = {"code": {}, "start_frame": 0}
    assert is_single_shot([seg]) is True
    assert is_single_shot([seg, {**seg, "start_frame": 900}]) is False
    assert is_single_shot([{"unknown": True}]) is None
    assert is_single_shot([{"unknown": True}, seg]) is None
    assert is_single_shot([]) is None


def _door_plan(room: int, frm: int, to: int) -> mr_runner.ExplorationPlan:
    return mr_runner.ExplorationPlan(
        goal_kind="door", target_room=room, target_node=to, cost=1.0, reason=f"n{to}", can_return=True,
        steps=(GoalStep(room_id=room, from_node=frm, to_node=to, kind="intra_door"),
               GoalStep(room_id=room, from_node=to, to_node=to, kind="cross_door")),
    )


@pytest.fixture
def one_hard_door(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> SimpleNamespace:
    """Landing Site with one useful door (n4) that opens only to a search of at least 200 s."""
    rom = tmp_path / "seed.sfc"
    rom.write_bytes(b"HARD_DOOR")
    env = _make_two_branch_hub_env(rom)()
    monkeypatch.setattr(mr_runner.common, "make_maprando_env", lambda p, **kw: env)
    seen: list[float] = []

    def choose(self: BlindWorldGraph, room_id: int, node_id: int, *a: Any, **kw: Any) -> Any:
        if room_id == 0x91F8 and self.failed_attempts.get((room_id, 5, 4), 0) < 2 and self.failed_attempts.get((room_id, 4, 4), 0) < 2:
            return _door_plan(room_id, 5, 4)
        return None

    def nav(session: Any, target_px: tuple[int, int], *, deadline: float, **kw: Any) -> tuple[bool, int, str]:
        seen.append(round(deadline - mr_runner.time.monotonic()))
        if seen[-1] < 200:
            return False, 0, "deadline_exceeded"
        act = np.zeros(12, dtype=np.uint8)
        act[7] = 1
        session.step(act, "test")
        return True, 1, "ok"

    monkeypatch.setattr(BlindWorldGraph, "choose_next_goal", choose)
    monkeypatch.setattr(mr_runner, "navigate_in_room", nav)
    return SimpleNamespace(rom=rom, tape=tmp_path / "run.npz", budgets=seen)


def test_run_escalates_instead_of_stopping_with_time_left(one_hard_door: SimpleNamespace) -> None:
    h = one_hard_door
    report = run_blind_maprando(h.rom, tape_path=h.tape, max_steps=10, step_seconds=120.0, max_seconds=3000.0)
    assert report.final_room_id == 0x95FF
    # Deepened in place to the step cap, a short check of the now known failure, then escalated.
    assert h.budgets == [15, 60, 120, 12, 240]
    assert report.execution_summary["effort_level"] >= 1

    s = summarize_tape(h.tape)
    assert s["single_shot"] is True and s["code_versions"] == 1
    assert s["attempts"] == report.execution_summary["attempts"] > sum(x.success for x in report.steps)
    assert "n5->n4 step_time_cap" in format_report([h.tape])


def test_time_after_the_last_step_is_counted(one_hard_door: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
    h = one_hard_door
    monkeypatch.setattr(mr_runner.RunLedger, "wall_s", property(lambda self: 600.0 if self.segment["failures"] else 1.0))
    run_blind_maprando(h.rom, tape_path=h.tape, max_steps=10, step_seconds=120.0)
    assert summarize_tape(h.tape)["wall_min"] == pytest.approx(10.0)


def test_without_a_time_budget_the_run_still_stops(one_hard_door: SimpleNamespace) -> None:
    h = one_hard_door
    report = run_blind_maprando(h.rom, tape_path=h.tape, max_steps=10, step_seconds=120.0)
    assert report.stopped_reason == "no_reachable_goals"
    assert report.execution_summary["effort_level"] == 0


def test_failure_state_is_saved_once_and_loads_back(one_hard_door: SimpleNamespace) -> None:
    h = one_hard_door
    run_blind_maprando(h.rom, tape_path=h.tape, max_steps=10, step_seconds=120.0, max_seconds=3000.0)
    cases = load_cases([h.tape.parent])
    assert len(cases) == 1  # both retries and both effort levels are one problem
    assert cases[0].meta["to_node"] == 4 and cases[0].meta["kind"] == "door"
    assert len(cases[0].state) > 0 and cases[0].meta["budget_s"] == 120.0  # the hardest failed try, not the first


def test_resume_adds_a_segment_and_holdout_refuses_it(one_hard_door: SimpleNamespace) -> None:
    h = one_hard_door
    run_blind_maprando(h.rom, tape_path=h.tape, max_steps=1, step_seconds=120.0)
    run_blind_maprando(h.rom, tape_path=h.tape, max_steps=2, step_seconds=120.0, resume=True)
    tape = RouteTape(h.tape, h.rom)
    tape.load()
    assert len(tape.segments) == 2 and is_single_shot(tape.segments) is False
    with pytest.raises(ValueError, match="holdout"):
        run_blind_maprando(h.rom, tape_path=h.tape, max_steps=3, resume=True, holdout=True)


def test_old_tapes_do_not_claim_to_be_single_shot(one_hard_door: SimpleNamespace) -> None:
    h = one_hard_door
    run_blind_maprando(h.rom, tape_path=h.tape, max_steps=1, step_seconds=120.0)
    with np.load(h.tape) as npz:
        actions, meta = npz["actions"], json.loads(npz["metadata"].item())
    del meta["segments"]
    np.savez(h.tape, actions=actions, metadata=json.dumps(meta))
    s = summarize_tape(h.tape)
    assert s["single_shot"] is None and s["wall_min"] is None


def test_campaign_records_each_seed_and_never_overwrites(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from super_metroid.maprando import bench

    stub = tmp_path / "python"
    stub.write_text(
        "#!/bin/sh\n"
        'while [ $# -gt 0 ]; do case "$1" in --progress-file) p=$2;; --record) t=$2;; --holdout) h=1;; esac; shift; done\n'
        'echo "{\\"steps\\": [], \\"stopped_reason\\": \\"holdout=$h\\"}" > "$p"; : > "$t"\n',
        encoding="utf-8",
    )
    stub.chmod(0o755)
    target = bench.SeedTarget(seed_id="seed_7", rom_path=tmp_path / "x.sfc")
    rec = bench.RecordOptions(out_dir=tmp_path / "camp", holdout=True)
    run = lambda: bench.run_recorded_seed(target, rec, steps=5, width=160, jobs=1, timeout=30.0, python_executable=str(stub))
    res, payload = run()
    assert payload is not None and res.stopped_reason == "holdout=1"
    assert (tmp_path / "camp" / "seed_7" / "run.log").exists()
    with pytest.raises(FileExistsError):
        run()


class _RamEnv:
    def __init__(self) -> None:
        self.ram = np.zeros(16, dtype=np.uint8)

    def get_ram(self) -> np.ndarray:
        return self.ram


def test_a_large_tape_defers_saves_and_flushes_a_valid_file(tmp_path: Path) -> None:
    rom = tmp_path / "r.sfc"
    rom.write_bytes(b"R")
    tape, env = RouteTape(tmp_path / "run.npz", rom), _RamEnv()

    def ckpt(n: int) -> dict[str, Any]:
        return {"world": {}, "location": [], "total_frames": n, "steps": [], "items": [], "bosses": []}

    def on_disk() -> RouteTape:
        t = RouteTape(tape.path, rom)
        t.load()
        return t

    tape.append(np.zeros(12))
    tape.save(env, ckpt(1), save_fork_checkpoint=True)
    tape._budget.cost_s = 5.0  # as a 1,400-step tape
    tape.append(np.ones(12))
    tape.save(env, ckpt(2), save_fork_checkpoint=True)
    assert len(on_disk().frames) == 1  # an older tape, still whole
    tape.append(np.ones(12))  # inputs of the next, unfinished step
    tape.flush()
    assert len(on_disk().frames) == 2 and on_disk().checkpoint["total_frames"] == 2
    tape._budget.cost_s = 5.0
    del tape.frames[2:]
    tape.truncate_to_boundary(0)
    tape.flush()
    assert len(on_disk().frames) == 1 and len(on_disk().step_checkpoints) == 1


def test_campaign_mode_is_not_cut_short_by_the_quick_bench_defaults(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from super_metroid.maprando import bench

    seen: dict[str, Any] = {}

    class _Stop(Exception):
        pass

    def fake(targets: Any, **kw: Any) -> None:
        seen.update(kw)
        raise _Stop

    monkeypatch.setattr(bench, "run_benchmark", fake)
    monkeypatch.setattr(bench, "discover_seeds", lambda **_: [bench.SeedTarget(seed_id="seed_7", rom_path=tmp_path / "x.sfc")])
    for argv, steps, timeout in ((["--record-dir", str(tmp_path)], 5000, 3000.0), ([], 10, 180.0)):
        with pytest.raises(_Stop):
            bench.main(argv)
        assert (seen["steps"], seen["timeout"]) == (steps, timeout)


def test_only_a_search_cut_short_is_reopened() -> None:
    mem, key = EffortMemory(), EffortMemory.key(_samus(), "door", (900, 300))
    failed = {(1, 5, 4): 2, (1, 4, 4): 2, (1, 5, 3): 2}
    mem.note_failure(key, 15.0, base_seconds=120.0, edge=(1, 5, 4), timed_out=True)
    assert mem.last_unsettled
    assert mem.reopen(dict(failed), keep={(1, 4, 4)}) == {(1, 5, 4): 2}
    assert mem.reopen(failed, keep=set()) == {(1, 5, 4): 2, (1, 4, 4): 2} and failed == {(1, 5, 3): 2}
    mem.note_failure(key, 60.0, base_seconds=120.0, edge=(1, 5, 4), timed_out=False)  # ran out of ideas, not time
    assert not mem.last_unsettled and not mem.unsettled
