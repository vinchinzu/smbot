"""Searched Metroid rooms (rows 316-319): room chain, ranking and the exit rule. No emulator."""

from __future__ import annotations

from super_metroid.routes.rooms.tourian import metroid_search as ms


def _features(spec: ms.MetroidRoom, **changes) -> dict:
    x, y = spec.guide[0]
    base = {
        "x": x, "y": y, "pose": 1, "vdir": 0, "gs": 8, "room": spec.room, "E": 400, "M": 20, "S": 9,
        "PB": 5, "selected": 0, "killed": 0, "need": 4, "foes": ((0, 500, 1200, 140, 0),), "cap": False,
        "shots": 0,
    }
    return base | changes


def test_rooms_chain_from_the_first_to_the_hopper_room() -> None:
    assert [spec.room for spec in ms.ROOMS[1:]] == [spec.dest for spec in ms.ROOMS[:-1]]
    assert ms.ROOMS[-1].dest == ms.ROOM_HOPPER
    # Mother Brain and the doors before her need nine Supers out of the last room.
    assert ms.ROOMS[-1].min_supers == 9


def test_a_frozen_metroid_with_a_super_selected_outranks_an_unfrozen_one() -> None:
    spec = ms.ROOMS[0]
    start = _features(spec)
    unfrozen = _features(spec, x=1300, y=140)
    frozen = _features(spec, x=1300, y=140, selected=2, foes=((0, 500, 1200, 140, 300),))
    assert ms.score(spec, frozen, start) > ms.score(spec, unfrozen, start)


def test_energy_drained_by_a_latched_metroid_costs_score() -> None:
    spec = ms.ROOMS[0]
    start = _features(spec)
    assert ms.score(spec, _features(spec, E=360), start) < ms.score(spec, start, start)


def test_an_open_hatch_earns_points_only_once_the_room_is_clear() -> None:
    spec = ms.ROOMS[3]
    start = _features(spec, need=3)
    cleared = _features(spec, need=3, killed=3, foes=(), cap=True)
    shut = cleared | {"cap": False}
    assert ms.score(spec, cleared, start) > ms.score(spec, shut, start)


def test_exit_needs_every_kill_the_super_floor_and_the_hatch_box() -> None:
    spec = ms.ROOMS[0]
    at_door = _features(spec, x=10, y=139, gs=9, killed=4, foes=(), S=spec.min_supers)
    assert ms._is_exit(spec, at_door)
    assert not ms._is_exit(spec, at_door | {"killed": 3})
    assert not ms._is_exit(spec, at_door | {"S": spec.min_supers - 1})
    assert not ms._is_exit(spec, at_door | {"x": 700})
    assert not ms._is_exit(spec, at_door | {"gs": 8})


def test_weapon_taps_press_for_one_frame() -> None:
    table = ms.macros(8)
    assert all(macro.shape == (8, 12) for macro in table)
    select_taps = [macro for macro in table if macro[:, 2].any()]
    assert select_taps and all(
        1 <= int(macro[:, 2].sum()) <= 2 and not bool((macro[:-1, 2] & macro[1:, 2]).any())
        for macro in select_taps
    )
    zm_table = ms.macros(8, zero_missiles=True)
    single_se = [m for m in zm_table if int(m[:, 2].sum()) == 1]
    assert len(single_se) > 1
    assert any(m[:, 6].any() and m[:, 9].any() for m in single_se)  # L + X + single SELECT combo


def test_delay_probes_use_rollout_env_without_mutating_live_session(monkeypatch) -> None:
    from contextlib import contextmanager
    from types import SimpleNamespace
    import numpy as np

    spec = ms.ROOMS[0]
    wram = bytearray(0x20000)

    def set_u16(addr: int, val: int) -> None:
        wram[addr] = val & 0xFF
        wram[addr + 1] = (val >> 8) & 0xFF

    set_u16(0x079B, spec.room)
    set_u16(0x09C2, 200)
    set_u16(0x09C4, 399)
    set_u16(0x09CA, 5)
    set_u16(0x09CC, 10)

    def _forbid(*_a, **_kw):
        raise AssertionError("live session env must not be restored or stepped during delay probes")

    live_env = SimpleNamespace(
        em=SimpleNamespace(get_state=lambda: b"live_start", set_state=_forbid),
        data=SimpleNamespace(update_ram=lambda: None, memory=SimpleNamespace(blocks={0x7E0000: wram})),
        step=_forbid,
        rom_path=None,
    )
    trial_steps = []
    trial_restores = []
    trial_env = SimpleNamespace(
        em=SimpleNamespace(
            get_state=lambda: f"delay_{len(trial_steps)}".encode(),
            set_state=lambda b: (trial_restores.append(b), True)[1],
        ),
        data=SimpleNamespace(update_ram=lambda: None, memory=SimpleNamespace(blocks={0x7E0000: wram})),
        step=lambda act: trial_steps.append(act),
    )

    @contextmanager
    def fake_rollout_env(_session):
        yield trial_env, b"live_start"

    seen_snaps = []

    def fake_search_room(snap, _spec, _first, **_kw):
        seen_snaps.append(snap)
        if len(seen_snaps) == 1:
            raise TimeoutError("delay 0 miss")
        return np.zeros((3, 12), dtype=np.int8), {"E": 200, "M": 5, "S": 6, "PB": 2}

    session_steps = []
    session = SimpleNamespace(
        env=live_env,
        state=SimpleNamespace(room_id=spec.room, health=200),
        step=lambda act, reason="": session_steps.append((act, reason)),
    )

    monkeypatch.setattr("super_metroid.routes.skills.race.rollout_env", fake_rollout_env)
    monkeypatch.setattr(ms, "search_room", fake_search_room)
    monkeypatch.setattr(ms, "wait_ordinary_room", lambda _s, dest, **_kw: SimpleNamespace(room_id=dest))

    out = ms.play_metroid_room_searched(session, spec)
    assert out.room_id == spec.dest
    assert seen_snaps == [b"live_start", b"delay_2"]
    assert trial_restores == [b"live_start"] and len(trial_steps) == 2
    assert len(session_steps) == 2 + 3  # 2 delay frames + 3 action frames replayed on live session
