"""ROM regression for ShinyZeni's two-hunter echo from the record's Amphitheatre climb."""

import numpy as np
import pytest


@pytest.mark.rom
def test_echo_pair_from_amphitheatre():
    from retro_harness.env import read_state_bytes
    from super_metroid.routes.kpdr.norfair import prkd_gauntlet as route
    from super_metroid.splice import bank

    source = bank.bank_dir("prkd_v11b_rows")
    entry = bank.entry_path(source, 116)
    if not entry.exists() or not bank.row_path(source, 116).exists():
        pytest.skip("requires the local PRKD v11 pass 2 bank")

    env = bank._env()
    try:
        bank._load(env, read_state_bytes(entry))
        session = bank._recorder(env)
        for action in np.load(bank.row_path(source, 116)):
            st = session.step(action, "climb")
            if 535 <= st.samus_x <= 650 and 172 <= st.samus_y <= 214 and st.vertical_direction == 0:
                break
        else:
            pytest.fail("banked climb missed the ramp approach")
        assert route._carry_charge(session, "test_ramp")
        start = session.state
        assert start.room_id == route.g.ROOM_RED_KIHUNTER and start.speed_counter == 4
        end = route.play_prkd_red_kihunter(session)
        assert end.room_id == route.g.ROOM_WASTELAND
        assert end.health - start.health == 19
        assert end.super_missiles - start.super_missiles == 1
        assert end.missiles == start.missiles
        assert end.power_bombs == start.power_bombs - 2 >= 1
        bank.check_dpad(np.asarray(session.actions), "echo")
    finally:
        env.close()
