"""Natural Pillar Room exits for the PRKD left-wall Power Bomb climb."""

import numpy as np
import pytest


@pytest.mark.rom
@pytest.mark.parametrize("name", ["prkd_v10_rows", "prkd_v11b_rows"])
def test_worst_room_left_open(name):
    from retro_harness.env import read_state_bytes
    from super_metroid.routes.kpdr.norfair import prkd_gauntlet as route
    from super_metroid.splice import bank

    entry = bank.entry_path(bank.bank_dir(name), 115)
    if not entry.exists():
        pytest.skip(f"requires {name}")
    env = bank._env()
    try:
        start = read_state_bytes(entry)
        bank._load(env, start)
        actions = route._worst_left_open(env, (92, 35, 90))
        assert actions and len(actions) <= 390
        bank.check_dpad(np.asarray(actions), "left wall")

        bank._load(env, start)
        session = bank._recorder(env)
        initial = session.state
        drops = []
        kicked_left = False
        for action in actions:
            prev = session.state
            st = session.step(action, "climb")
            assert st.health == initial.health
            if st.power_bombs < prev.power_bombs:
                drops.append((st.samus_x, st.samus_y))
            if st.samus_x <= 50 and st.samus_y < 1170 and st.vertical_direction == 1:
                kicked_left = True
        assert len(drops) == 1
        x, y = drops[0]
        assert 85 <= x <= 115 and 1100 <= y <= 1135
        assert kicked_left
        assert st.room_id == route.g.ROOM_WORST_ROOM
        assert st.samus_y <= 920 and st.vertical_direction == 1
        assert st.power_bombs == initial.power_bombs - 1
        assert (st.missiles, st.super_missiles) == (initial.missiles, initial.super_missiles)
    finally:
        env.close()


@pytest.mark.rom
@pytest.mark.parametrize("name", ["prkd_v11b_rows", "prkd_worst_boost_rows"])
def test_worst_room_handoff_to_wasteland(name):
    """The changed lag frame must not shorten the run-up to the Kzan boost."""
    from retro_harness.env import read_state_bytes
    from super_metroid.routes.kpdr.norfair import prkd_gauntlet as route
    from super_metroid.splice import bank

    source = bank.bank_dir(name)
    entry = bank.entry_path(source, 118)
    tape = bank.row_path(source, 118)
    if not entry.exists() or not tape.exists():
        pytest.skip(f"requires {name}")
    env = bank._env()
    try:
        bank._load(env, read_state_bytes(entry))
        session = bank._recorder(env)
        for action in np.load(tape):
            st = session.step(action, "tunnel")
            if st.samus_x <= 954 and not route.is_morph(st.pose):
                break
        else:
            pytest.fail("missed the second tunnel exit")
        actions = route._wasteland_running_jump(env, (693, 673, 597))
        assert actions and len(actions) in (120, 121)
        bank.check_dpad(np.asarray(actions), "west")
        end = route.RolloutSession(env).state
        assert end.health == st.health
        assert end.samus_x == 433 and end.samus_y == 107 and end.vertical_direction == 0
    finally:
        env.close()
