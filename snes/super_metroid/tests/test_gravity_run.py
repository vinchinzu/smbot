"""Searched Wrecked Ship to Gravity legs: no emulator."""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace

import pytest

from super_metroid.routes import controller_common
from super_metroid.routes.rooms.wrecked_ship import gravity_run
from super_metroid.routes.skills import beam
from super_metroid.routes.skills.beam import BeamSpec, ClearSpec


def test_block_words_address_level_data_row_major() -> None:
    watch, reward = gravity_run._blocks(80, ((66, 12),), 80.0)
    word = 0x10002 + 2 * (12 * 80 + 66)
    assert watch == ((word, 0x1000),)
    assert reward == ((word, 0x1000, 0, 80.0),)
    assert gravity_run._open_words(80, ((66, 12),)) == ((word, 0x1000, 0),)


def test_goal_words_must_all_hold() -> None:
    ram = bytearray(0x20000)
    env = SimpleNamespace(data=SimpleNamespace(memory=SimpleNamespace(blocks={0x7E0000: ram})))
    spec = BeamSpec(
        room=1, guide=((0, 0), (1, 0)), chords=("-",), goal_x=(0, 1), goal_y=(0, 1),
        goal_words=((0x10, 1, 7), (0x20, 0x1000, 0)),
    )
    ram[0x10] = 7
    assert beam._words_hold(env, spec)
    ram[0x21] = 0xC0  # that block is a shot block again
    assert not beam._words_hold(env, spec)


def test_damage_budget_drops_paths_that_lose_too_much(monkeypatch) -> None:
    """Two chords from the start: standing costs 40 and ends on frame 1, running costs 30 and ends on 2."""

    def feat(x: int, energy: int) -> dict:
        return {"x": x, "y": 0, "gs": 8, "room": 1, "E": energy, "pose": 0, "vdir": 0, "mx": 0,
                "spd": 0.0, "yspd": 0.0}

    played: list[int] = []

    class Emulator:
        """The stable-retro ``em`` shape; a restore rewinds the frame count."""

        def set_state(self, _blob: bytes) -> bool:
            played.clear()
            return True

        def get_state(self) -> bytes:
            return bytes(16)

    def step(_env, row) -> dict:
        played.append(int(row.any()))
        if not row.any():
            return feat(10, 60)
        return feat(10, 70) if len(played) > 1 else feat(30, 95)

    class Pool:
        """The real worker code, in this process."""

        def __init__(self, factory) -> None:
            from retro_harness.fastcore.pool import _worker_init

            _worker_init(factory)

        def close(self) -> None:
            pass

        def join(self) -> None:
            pass

        def apply(self, fn, args):
            if fn is beam._look:
                return feat(10, 100)
            return fn(*args)

        def map(self, fn, jobs, chunksize=1):
            return [fn(job) for job in jobs]

    monkeypatch.setattr(beam, "get_pool", lambda _key, _jobs, factory: (Pool(factory), True))
    monkeypatch.setattr("super_metroid.dev.common.make_search_env",
                        lambda **_kw: SimpleNamespace(em=Emulator(), reset=lambda: None))
    monkeypatch.setattr(beam, "_step", step)
    monkeypatch.setattr(beam, "_u16", lambda *_: 100)
    spec = BeamSpec(
        room=1, guide=((0, 0), (20, 0)), chords=("-", "R"), goal_x=(0, 20), goal_y=(0, 1),
        extra_frames=0, chunk=2,
    )
    assert [hit.energy for hit in beam.beam_search(bytes(16), spec)] == [60, 70]
    assert [hit.energy for hit in beam.beam_search(bytes(16), replace(spec, max_damage=35))] == [70]


def _room(x: int, killed: int, hps: tuple[tuple[int, int], ...], ammo=(299, 6, 2, 5)) -> dict:
    return {
        "x": x, "y": 190, "have": ammo, "selected": 0, "charge": 0, "killed": killed, "need": 2,
        "foes": tuple((slot, hp, ex, 100) for slot, (hp, ex) in enumerate(hps)),
    }


def test_clear_score_values_damage_then_the_walk_back_to_the_door() -> None:
    spec = ClearSpec(room=1, targets=(0xEB3F,), exit_x=0)
    start = _room(1000, 0, ((360, 1400), (250, 500)))
    score = lambda node: beam._clear_score(spec, node, start)
    assert score(_room(1000, 0, ((180, 1400), (250, 500)))) > score(start)
    # Closing on the far target before it dies beats walking away from it.
    assert score(_room(1304, 0, ((360, 1400), (250, 500)))) > score(_room(700, 0, ((360, 1400), (250, 500))))
    # Once the count is met only the door matters.
    done = ((0, 0), (0, 0))
    assert score(_room(100, 2, done)) > score(_room(900, 2, done))
    # A Super spent costs less than the damage it deals.
    assert score(_room(1000, 0, ((60, 1400), (250, 500)), ammo=(299, 6, 1, 5))) > score(start)


def test_attic_leaves_with_the_ammo_the_rows_back_press_select_past() -> None:
    spec = gravity_run.ATTIC_CLEAR
    assert spec.keep == (0, 1, 0)  # a Super never spent, so Select still passes three weapons
    assert all(floor <= leave for floor, leave in zip(spec.keep, spec.reserve))


def test_item_box_waits_for_the_box_then_the_suit(monkeypatch) -> None:
    handler = iter([0xE695, 0xE695, 0xE713, 0xE713, 0xE695])
    pressed: list[tuple[str, ...]] = []
    session = SimpleNamespace(env=None, frame=0, state=None)

    def hold(live, frames, *buttons, reason=""):
        pressed.append(buttons)
        live.frame += 1

    monkeypatch.setattr(controller_common, "read_wram_u16", lambda _env, _addr: next(handler))
    monkeypatch.setattr(controller_common, "hold", hold)
    closed = controller_common.wait_item_box(session, label="t")
    assert closed == 2 and session.frame == 3
    assert pressed == [("A",), ("A",), ()]

    handler2 = iter([0xE695, 0xE713, 0xE713, 0xE695])
    pressed2: list[tuple[str, ...]] = []
    session2 = SimpleNamespace(env=None, frame=0, state=None)

    def hold2(live, frames, *buttons, reason=""):
        pressed2.append(buttons)
        live.frame += 1

    monkeypatch.setattr(controller_common, "read_wram_u16", lambda _env, _addr: next(handler2))
    monkeypatch.setattr(controller_common, "hold", hold2)
    closed2 = controller_common.wait_item_box(session2, label="t", suit_buttons=("LEFT", "B"))
    assert closed2 == 1 and session2.frame == 2
    assert pressed2 == [("A",), ("LEFT", "B")]


def test_item_box_that_never_closes_is_an_error(monkeypatch) -> None:
    session = SimpleNamespace(env=None, frame=0, state=None)
    monkeypatch.setattr(controller_common, "read_wram_u16", lambda _env, _addr: 0xE695)
    monkeypatch.setattr(controller_common, "hold", lambda live, *_a, **_kw: None)
    with pytest.raises(TimeoutError, match="never closed"):
        controller_common.wait_item_box(session, label="t")


def test_aim_error_is_the_distance_to_a_firing_line() -> None:
    assert beam._aim_error(120, 0) == 0  # level
    assert beam._aim_error(80, -80) == 0  # diagonal
    assert beam._aim_error(3, -90) == 3  # straight up
    assert beam._aim_error(3, 90) == 87  # nothing fires straight down at a stand


def test_attic_alternatives_restore_after_failure_and_respect_reserves(monkeypatch) -> None:
    entry = dict(E=90, M=2, S=5, PB=3)
    env = SimpleNamespace(
        em=SimpleNamespace(get_state=lambda: b"entry", set_state=lambda state: setattr(env, "state", state)),
        data=SimpleNamespace(update_ram=lambda: None),
    )
    monkeypatch.setattr(gravity_run, "_attic_obs", lambda env: entry)
    attempts = []

    def volley(env, *, run_in, shots):
        assert env.state == b"entry"
        attempts.append(shots)
        env.state = b"failed"
        raise TimeoutError("miss")

    def leg(env, **kw):
        assert env.state == b"entry"
        attempts.append(0)
        assert kw["min_e"] == 1 and kw["exit_e"] == 160
        assert kw["keep_s"] >= 2
        env.state = b"failed"
        raise TimeoutError("miss")

    monkeypatch.setattr(gravity_run, "_attic_pb_volley", volley)
    monkeypatch.setattr(gravity_run, "_attic_search_leg", leg)
    for reserve in (3, 2):
        attempts.clear()
        assert not list(gravity_run.attic_alternatives(env, keep_pb=reserve, keep_s=2, exit_e=160))
        assert env.state == b"entry"
        assert 0 in attempts and 4 not in attempts
        assert (2 in attempts) == (reserve == 2)


@pytest.mark.rom
def test_attic_split_volley_kills_both_robots_from_the_banked_entry() -> None:
    from super_metroid.dev.common import make_search_env, read_state_bytes
    from super_metroid.splice import bank

    path = bank.entry_path(bank.bank_dir("prkd_v12_pass3_rows"), 58)
    if not path.exists():
        pytest.skip("local PRKD Attic entry unavailable")
    env = make_search_env(skip_dsp=True)
    try:
        bank._load(env, read_state_bytes(path))
        before = gravity_run._attic_obs(env)
        seq = gravity_run._attic_pb_volley(env, run_in=0, shots=4)
        after = gravity_run._attic_obs(env)
        assert "RIGHT" in seq[0]
        assert before["PB"] - after["PB"] == 1
        assert before["M"] - after["M"] == 4
        for _ in range(60):
            env.em.set_button_mask(gravity_run._attic_act(), 0)
            env.em.step()
        out = gravity_run._attic_obs(env)
        assert out["E"] >= before["E"]
        assert all(before["foes"][slot][0] and not out["foes"][slot][0] for slot in (0, 10))
    finally:
        env.close()


def test_bowling_wr_tapes_keep_their_length_and_legal_dpad() -> None:
    approach = gravity_run._runs_tape(gravity_run._BOWLING_WR_APPROACH)
    assert len(approach) == 352  # grab at 340f from the banked entry, 12 frames of slack
    assert len(gravity_run._runs_tape(gravity_run._BOWLING_WR_APPROACH, 3)) == 349
    waited = gravity_run._runs_tape(gravity_run._BOWLING_WR_EXIT, -2)
    assert len(waited) == 60 and not waited[:2].any()
    for tape in (approach, waited):
        assert not ((tape[:, 4] & tape[:, 5]) | (tape[:, 6] & tape[:, 7])).any()
