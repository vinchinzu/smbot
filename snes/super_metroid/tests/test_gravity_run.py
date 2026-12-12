"""Searched Wrecked Ship to Gravity legs: no emulator."""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace

import pytest

from super_metroid.routes import controller_common
from super_metroid.routes.kpdr.wrecked_ship import gravity_run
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
    assert pressed == [("A",), (), ()]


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
