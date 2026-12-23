"""Tests for the cross-seed solution bank and the room gym."""

from __future__ import annotations

import multiprocessing as mp
from pathlib import Path

import numpy as np
import pytest

from super_metroid import ram
from super_metroid.maprando import __main__ as mr_cli
from super_metroid.maprando import gym as mr_gym
from super_metroid.maprando import solution_bank as sb

EDGE = sb.EdgeKey.of(0x91F8, "door", (40, 650))


def _solution(
    *, frames: int = 50, x: int = 100, y: int = 200, items: int = 0, tier: str = "beam", origin: str = "a", seed: int = 0,
) -> sb.Solution:
    rng = np.random.default_rng(seed)
    trace = np.zeros((frames + 1, 6), dtype=np.int32)
    trace[:, 0], trace[:, 1], trace[:, 2], trace[:, 5] = x + np.arange(frames + 1), y, 9, 1
    trace[:, 3] = -2
    return sb.Solution(
        edge=EDGE, items=items, beams=0, actions=rng.integers(0, 2, (frames, 12), dtype=np.uint8),
        trace=trace, exit_ptr=0x8916, energy_lost=5, ammo_used=(1, 0, 2), tier=tier, origin=origin,
    )


def test_solution_survives_storage(tmp_path: Path) -> None:
    bank, want = sb.SolutionBank(tmp_path / "b.sqlite"), _solution(seed=3)
    assert bank.add(want)
    [got] = bank.lookup(EDGE, items=0, pos=(100, 200))
    np.testing.assert_array_equal(got.actions, want.actions)
    np.testing.assert_array_equal(got.trace, want.trace)
    assert (got.exit_ptr, got.energy_lost, got.ammo_used, got.origin) == (0x8916, 5, (1, 0, 2), "a")


def test_bank_keeps_the_shorter_of_two_solutions_from_one_entry(tmp_path: Path) -> None:
    bank = sb.SolutionBank(tmp_path / "b.sqlite")
    assert bank.add(_solution(frames=80, seed=1))
    assert not bank.add(_solution(frames=90, x=104, seed=2))
    assert bank.add(_solution(frames=60, x=104, seed=3))
    assert [len(s.actions) for s in bank.lookup(EDGE, items=0, pos=(100, 200))] == [60]


def test_full_edge_drops_controller_clears_before_searched_ones(tmp_path: Path) -> None:
    bank = sb.SolutionBank(tmp_path / "b.sqlite")
    for i in range(sb._PER_LOADOUT_CAP):
        tier = "reactive:door" if i == 4 else "beam"
        assert bank.add(_solution(x=100 + 20 * i, tier=tier, seed=i))
    assert bank.add(_solution(x=2000, seed=99))
    assert len(bank) == sb._PER_LOADOUT_CAP
    assert bank.stats()["searched"] == len(bank)


def test_lookup_ranks_same_items_first_and_can_hide_a_seed(tmp_path: Path) -> None:
    bank = sb.SolutionBank(tmp_path / "b.sqlite")
    bank.add(_solution(items=ram.SPACE_JUMP_MASK, origin="jumper", seed=1))
    bank.add(_solution(items=0, origin="plain", x=110, seed=2))
    assert [s.origin for s in bank.lookup(EDGE, items=0, pos=(100, 200))] == ["plain", "jumper"]
    assert [s.origin for s in bank.lookup(EDGE, items=0, pos=(100, 200), exclude_origin="plain")] == ["jumper"]


def test_join_frames_ignore_a_donor_from_another_door() -> None:
    trace = _solution(x=100).trace
    assert sb._join_frames((112, 200, 9, -2, 0, 1), trace)[0] == 12
    assert sb._join_frames((900, 200, 9, -2, 0, 1), trace) == []


def _add_one(job: tuple[str, int]) -> bool:
    return sb.SolutionBank(job[0]).add(_solution(x=100 + 20 * job[1], items=job[1], seed=job[1]))


def test_many_lanes_can_open_and_write_a_new_bank_at_once(tmp_path: Path) -> None:
    path = str(tmp_path / "b.sqlite")
    with mp.get_context("spawn").Pool(6) as pool:
        assert all(pool.map(_add_one, [(path, i) for i in range(12)], chunksize=1))
    assert len(sb.SolutionBank(path)) == 12


def test_live_mode_refuses_the_bank(tmp_path: Path) -> None:
    with pytest.raises(SystemExit):
        mr_cli.main(["--rom", str(tmp_path / "x.sfc"), "--live", "--bank"])


def _result(ok: bool, to_node: int = 2) -> mr_gym.GymResult:
    return mr_gym.GymResult(
        door_ptr=0x8916, loadout="early", room_id=0x91F8, room="Landing Site", from_node=1, to_node=to_node,
        kind="door", ok=ok, tier="controller", detail="" if ok else "live_reactive:stalled", frames=10, wall_s=1.0,
        energy_lost=0,
    )


def test_report_names_edges_that_broke() -> None:
    text = mr_gym.format_report([_result(False), _result(True, 3)], [_result(True), _result(False, 3)])
    assert "2 shared, 1 fixed, 1 broken" in text
    assert "Landing Site n1->n2 [early] live_reactive:stalled" in text


def test_boss_alive_bitmasks_clears_target_boss_and_mb_tourian_bits() -> None:
    from super_metroid.maprando import combat_adapter as ca

    for room_id, meta in ca.BOSS_ROOM_MAP.items():
        masks = mr_gym.boss_alive_bitmasks(room_id)
        assert set(masks.keys()) == set(range(8))
        for area in range(8):
            if area == meta.boss_area_idx:
                assert (masks[area] & meta.boss_bit_mask) == 0
                if room_id == ca.ROOM_MOTHER_BRAIN:
                    # Tourian bit 0 (0x01) must also be cleared so room load doesn't set MB defeated event.
                    assert (masks[area] & 0x03) == 0
            else:
                assert masks[area] == 0xFF
        wram = bytearray(0x20000)
        for area, val in masks.items():
            wram[ram.ADDR_BOSS_BITS + area] = val
        assert ca.is_boss_defeated(wram, room_id) is False

    with pytest.raises(KeyError):
        mr_gym.boss_alive_bitmasks(0x91F8)


def test_boss_selection_and_loadout_tiers() -> None:
    assert mr_gym.resolve_boss_selection("objectives") == ("kraid", "phantoon", "draygon", "ridley")
    assert mr_gym.resolve_boss_selection("endgame") == ("kraid", "phantoon", "draygon", "ridley", "mother_brain")
    assert len(mr_gym.resolve_boss_selection("all")) == 10
    assert mr_gym.resolve_boss_selection("kraid,ridley,kraid") == ("kraid", "ridley")
    with pytest.raises(ValueError, match="unknown boss"):
        mr_gym.resolve_boss_selection("kraid,not_a_boss")

    assert {"minimal", "weak", "normal", "strong"} <= set(mr_gym.BOSS_LOADOUTS.keys())
    assert mr_gym.BOSS_LOADOUTS["minimal"].energy < mr_gym.BOSS_LOADOUTS["weak"].energy
    assert mr_gym.BOSS_LOADOUTS["weak"].energy < mr_gym.BOSS_LOADOUTS["normal"].energy
    assert mr_gym.BOSS_LOADOUTS["normal"].energy < mr_gym.BOSS_LOADOUTS["strong"].energy
    assert "Charge" in mr_gym.BOSS_LOADOUTS["strong"].beams
    assert "Plasma" in mr_gym.BOSS_LOADOUTS["strong"].beams


def _boss_res(
    boss_id: str,
    loadout: str,
    *,
    mode: str = "live",
    rng: int = 0,
    ok: bool = True,
    frames: int = 1400,
    de: int = 0,
    detail: str = "ok",
) -> mr_gym.BossResult:
    return mr_gym.BossResult(
        boss_id=boss_id,
        room_id=mr_gym.BOSS_ID_TO_ROOM[boss_id],
        room=boss_id,
        entry_node=1,
        door_ptr=0x93BA,
        loadout=loadout,
        mode=mode,
        rng_offset=rng,
        strategy="kraid_adaptive_kill",
        ready=True,
        ok=ok,
        detail=detail,
        frames=frames,
        wall_s=0.5,
        energy_before=399,
        energy_after=399 - de,
        energy_lost=de,
    )


def test_boss_report_formatting_and_jsonl_roundtrip(tmp_path: Path) -> None:
    import json
    from dataclasses import asdict

    before = [
        _boss_res("kraid", "weak", rng=0, ok=False, frames=9000, de=399, detail="RuntimeError: died"),
        _boss_res("ridley", "strong", rng=0, ok=True, frames=5900, de=700),
    ]
    after = [
        _boss_res("kraid", "weak", rng=0, ok=True, frames=1400, de=0),
        _boss_res("ridley", "strong", rng=0, ok=False, frames=9000, de=700, detail="boss_not_defeated"),
    ]
    text = mr_gym.format_boss_report(after, before)
    assert "kraid" in text and "1/1" in text and "100%" in text
    assert "2 shared, 1 fixed, 1 broken" in text
    assert "fixed   kraid n1 [weak/live rng=0] 1400f dE=0" in text
    assert "broken  ridley n1 [strong/live rng=0] boss_not_defeated" in text

    p = tmp_path / "bosses.jsonl"
    p.write_text("".join(json.dumps(asdict(r)) + "\n" for r in after), encoding="utf-8")
    loaded = mr_gym.load_boss_results(p)
    assert loaded == after
    assert mr_gym.main(["report", str(p)]) == 0


# ---------------------------------------------------------------------------
# Real ROM
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def gym() -> mr_gym.RoomGym:
    if not mr_gym.DEFAULT_ROM.is_file() or not mr_gym.DEFAULT_TEMPLATE_TAPE.is_file():
        pytest.skip("needs the Seed 5 ROM and its banked tape")
    return mr_gym.RoomGym()


@pytest.mark.rom
def test_warps_reach_almost_every_room_with_the_loadout_held(gym: mr_gym.RoomGym) -> None:
    rooms = set()
    for ptr in gym.door_ptrs():
        if gym.warp(ptr, mr_gym.LOADOUTS["space"]):
            state = ram.parse_env_state(gym.env)
            rooms.add(int(state.room_id))
            assert int(state.equipped_items) & ram.SPACE_JUMP_MASK and int(state.max_health) == 299
    assert len(rooms) >= 250


@pytest.mark.rom
def test_banked_solution_replays_and_a_miss_leaves_no_trace(gym: mr_gym.RoomGym, tmp_path: Path) -> None:
    """Solve an edge with the controller, then clear it from the bank alone."""
    bank = sb.SolutionBank(tmp_path / "b.sqlite")
    solved = None
    for ptr in gym.door_ptrs():
        for res in mr_gym.run_entry(gym, ptr, "space", bank, mr_gym.SweepOptions(rom=str(gym.rom), kinds=("door",))):
            if res.ok and solved is None:
                solved = res
        if solved is not None:
            break
    assert solved is not None and len(bank) >= 1

    assert gym.warp(solved.door_ptr, mr_gym.LOADOUTS["space"])
    perc = mr_gym.runner.perceive_room(gym.env, gym.logic)
    ses = gym.session()
    before = gym.env.em.get_state()
    miss = sb.try_bank(ses, bank, (8, 8), goal_kind="door")
    assert not miss.ok and ses.frame == 0 and ses.frames == [] and gym.env.em.get_state() == before

    target = perc.door_positions_px[solved.to_node]
    hit = sb.try_bank(ses, bank, target, goal_kind="door")
    assert hit.ok and hit.how == "replay" and hit.frames == ses.frame == len(ses.frames)
    end = ram.read_bank7e_wram(gym.env)
    assert int(ses.state.room_id) != perc.room_id

    gym.env.em.set_state(before)  # the committed inputs alone must reproduce the crossing
    for act in ses.frames:
        gym.env.step(act)
    np.testing.assert_array_equal(ram.read_bank7e_wram(gym.env), end)
