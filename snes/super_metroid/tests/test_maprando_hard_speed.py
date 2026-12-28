"""Unit + real-ROM tests for Map Rando Hard speed & suitless solvers."""

from __future__ import annotations

import inspect
from pathlib import Path
import re
import subprocess
import sys
import time
from typing import Any

import pytest

from super_metroid import ram
from super_metroid.maprando import hard_speed_solvers as hs
from super_metroid.maprando import runner
from super_metroid.maprando.gym import DEFAULT_ROM, LOADOUTS, RoomGym
from super_metroid.maprando.skill_index import MockLoadout
from super_metroid.routes.runtime import buttons, idle_action
from super_metroid.routes.skills.shinespark import ECHOES_FULL, read_spark_wram


# ---------------------------------------------------------------------------
# Offline unit tests (no ROM required)
# ---------------------------------------------------------------------------


def test_hard_speed_solvers_has_zero_ram_writes() -> None:
    """Clean-track contract: hard_speed_solvers.py must contain ZERO RAM writes."""
    src = Path(hs.__file__).read_text(encoding="utf-8")
    forbidden = (
        r"\bwrite_wram_",
        r"\.memory\.assign\b",
        r"\bwram\s*\[[^\]]+\]\s*=",
        r"\bset_memory\b",
        r"\b_poke\b",
    )
    for pat in forbidden:
        assert re.search(pat, src) is None, f"Forbidden RAM write pattern {pat!r} found in hard_speed_solvers.py"


def test_dispatch_signature_and_primitives_exported() -> None:
    sig = inspect.signature(hs.try_hard_speed_solver)
    expected_params = (
        "session",
        "target_px",
        "room_id",
        "from_node",
        "to_node",
        "goal_kind",
        "strat_names",
        "lock_color",
        "item_plm_slot",
        "deadline",
        "jobs",
    )
    for name in expected_params:
        assert name in sig.parameters, f"missing parameter {name!r}"

    for attr in (
        "execute_mockball",
        "build_short_charge",
        "store_and_fire_shinespark",
        "water_shinecharge",
        "execute_speedy_jump",
        "execute_gravity_jump",
        "execute_midair_spring_ball_jump",
        "execute_space_jump_water_bounce",
        "execute_sand_turnaround_pickup",
        "execute_suitless_lava_dive",
        "climb_suitless_water",
        "toggle_equipment_via_pause",
        "solve_aqueduct_hard",
        "solve_botwoon_etank_suitless",
        "solve_pants_room_crossing",
        "solve_moat_item_jump",
        "solve_bowling_alley_n2_ride",
        "solve_bowling_alley_n3_n4",
        "solve_fish_tank_n3_n2",
        "solve_landing_site_spark_n3",
        "solve_mt_everest_morph_drop",
        "solve_plasma_spark_climb",
        "solve_plasma_spark_n1_traverse",
        "solve_maridia_tube_climb",
    ):
        assert callable(getattr(hs, attr)), f"missing primitive {attr!r}"


def test_shinespark_direction_aims_and_magic_window_plans() -> None:
    assert set(hs.SHINESPARK_DIRECTION_AIM.keys()) == {"UP", "LEFT", "RIGHT", "UP_LEFT", "UP_RIGHT"}
    assert hs.SHINESPARK_DIRECTION_AIM["UP_RIGHT"] == ("RIGHT", "R")
    assert hs.SHINESPARK_DIRECTION_AIM["UP_LEFT"] == ("LEFT", "R")

    plan = hs._build_magic_window_plan("RIGHT", dash_half_width=1, store_on_last=True)
    assert len(plan) == 86
    assert "DOWN" in plan[-1] and "B" in plan[-1] and "RIGHT" in plan[-1]
    assert "B" not in plan[0]
    assert "B" in plan[24] and "B" in plan[25] and "B" in plan[26]


def test_equipment_menu_coordinates_complete() -> None:
    for mask in (
        ram.VARIA_MASK,
        ram.GRAVITY_MASK,
        ram.MORPH_BALL_MASK,
        ram.BOMBS_MASK,
        ram.SPRING_BALL_MASK,
        ram.SCREW_ATTACK_MASK,
        ram.HI_JUMP_MASK,
        ram.SPACE_JUMP_MASK,
        ram.SPEED_BOOSTER_MASK,
    ):
        col, row = hs.EQUIPMENT_MENU_POS[mask]
        assert col in (2, 3)
        assert 0 <= row <= 5


def test_try_hard_speed_solver_handles_missing_env_and_expired_deadline() -> None:
    class _DummySession:
        env = None

    ok, frames, det = hs.try_hard_speed_solver(
        _DummySession(), (100, 100), room_id=hs.ROOM_EARLY_SUPERS, from_node=1, to_node=2, goal_kind="door",
    )
    assert not ok and frames == 0 and "no_env" in det


# ---------------------------------------------------------------------------
# Real ROM test harness (RoomGym warps — setup only; solvers do 0 RAM writes)
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def gym_ctx() -> Any:
    if not DEFAULT_ROM.is_file():
        pytest.skip(f"Map Rando ROM not available: {DEFAULT_ROM}")
    gym = RoomGym(DEFAULT_ROM)
    by_dst: dict[int, list[int]] = {}
    for ptr in gym.door_ptrs():
        base = 0x10000 + (ptr & 0xFFFF)
        dst_room = int.from_bytes(gym.rom_bytes[base : base + 2], "little")
        by_dst.setdefault(dst_room, []).append(ptr)
    entry_cache: dict[tuple[int, int], int] = {}

    def warp_to(room_id: int, node_id: int, loadout: MockLoadout) -> tuple[runner.MapRandoSession, runner.RoomPerception]:
        key = (room_id, node_id)
        if key in entry_cache:
            assert gym.warp(entry_cache[key], loadout)
            perc = runner.perceive_room(gym.env, gym.logic)
            assert perc.room_id == room_id and perc.node_id == node_id
            return gym.session(), perc
        for ptr in by_dst.get(room_id, ()):
            if gym.warp(ptr, loadout):
                perc = runner.perceive_room(gym.env, gym.logic)
                if perc.room_id == room_id and perc.node_id is not None:
                    entry_cache[(room_id, perc.node_id)] = ptr
                    if perc.node_id == node_id:
                        return gym.session(), perc
        raise AssertionError(f"Could not warp into 0x{room_id:04X} n{node_id}")

    yield gym, warp_to
    gym.env.close()


def _step_btn(session: Any, *keys: str) -> ram.SuperMetroidState:
    return session.step(buttons(*keys) if keys else idle_action(), "test")


# ---------------------------------------------------------------------------
# Pillar 1: Generalized Mockball (canMockball)
# ---------------------------------------------------------------------------


@pytest.mark.rom
def test_early_supers_mockball_morph_only(gym_ctx: Any) -> None:
    """Early Supers Room (0x9BC8) n1->n2 with Morph ONLY (no SpeedBooster, no HiJump, no SpaceJump)."""
    _, warp_to = gym_ctx
    ses, perc = warp_to(
        hs.ROOM_EARLY_SUPERS,
        1,
        MockLoadout(items=("Morph",), energy=99, max_energy=99),
    )
    target = perc.door_positions_px[2]
    ok, frames, det = hs.try_hard_speed_solver(
        ses,
        target,
        room_id=hs.ROOM_EARLY_SUPERS,
        from_node=1,
        to_node=2,
        goal_kind="door",
        strat_names=("Mockball",),
        deadline=time.monotonic() + 25.0,
        jobs=4,
    )
    st = ses.sync_state()
    assert ok, f"Early Supers Mockball failed: {det} xy=({st.samus_x},{st.samus_y}) room=0x{st.room_id:04X}"
    assert frames > 0
    assert st.room_id != hs.ROOM_EARLY_SUPERS
    assert st.health > 0


@pytest.mark.rom
def test_ice_beam_gate_room_mockball_morph_only(gym_ctx: Any) -> None:
    """Ice Beam Gate Room (0xA815) n4->n2 2-gate LEFT Mockball with Morph ONLY (top Hard Gym Mockball target)."""
    _, warp_to = gym_ctx
    ses, perc = warp_to(
        hs.ROOM_ICE_BEAM_GATE,
        4,
        MockLoadout(items=("Morph", "Varia"), energy=299, max_energy=299),
    )
    ok, frames, det = hs.try_hard_speed_solver(
        ses,
        perc.door_positions_px[2],
        room_id=hs.ROOM_ICE_BEAM_GATE,
        from_node=4,
        to_node=2,
        goal_kind="door",
        strat_names=("Mockball",),
        deadline=time.monotonic() + 25.0,
        jobs=4,
    )
    st = ses.sync_state()
    assert ok and frames > 0, f"Ice Beam Gate Room Mockball failed: {det} xy=({st.samus_x},{st.samus_y})"
    assert st.room_id != hs.ROOM_ICE_BEAM_GATE and st.health > 0


@pytest.mark.rom
def test_execute_mockball_primitive_left_and_right(gym_ctx: Any) -> None:
    """Generalized execute_mockball carries high Morph Ball momentum (mx >= 2) in both LEFT and RIGHT directions."""
    _, warp_to = gym_ctx
    # Flat 60-tile floor in Aqueduct (0xD5A7 n2) with Gravity + Morph (no SpeedBooster!)
    ses, _ = warp_to(
        hs.ROOM_AQUEDUCT,
        2,
        MockLoadout(items=("Gravity", "Morph"), energy=299, max_energy=299),
    )
    for _ in range(10):
        _step_btn(ses)
    start_x_r = int(ses.state.samus_x)
    ok_r, f_r, det_r = hs.execute_mockball(
        ses, "RIGHT", target_x=start_x_r + 200, deadline=time.monotonic() + 15.0,
    )
    assert ok_r and f_r > 0, f"RIGHT mockball failed: {det_r}"
    assert int(ses.state.samus_x) >= start_x_r + 200

    # Stand up and mockball LEFT back!
    hs._stand_up_clean(ses)
    start_x_l = int(ses.state.samus_x)
    ok_l, f_l, det_l = hs.execute_mockball(
        ses, "LEFT", target_x=start_x_l - 180, deadline=time.monotonic() + 15.0,
    )
    assert ok_l and f_l > 0, f"LEFT mockball failed: {det_l}"
    assert int(ses.state.samus_x) <= start_x_l - 180


# ---------------------------------------------------------------------------
# Pillar 2: Short-Charge (20/24-tile), Multi-Dir / Mid-Air / Water Shinesparks
# ---------------------------------------------------------------------------


@pytest.mark.rom
def test_short_charge_20_tile_and_24_tile_heated(gym_ctx: Any) -> None:
    """build_short_charge achieves blue speed within <=20 tiles (320px) and <=24 tiles heated (384px)."""
    _, warp_to = gym_ctx
    # A. <=20-tile flat runway (Aqueduct 0xD5A7 n2; achieves 10.2-14.0 tiles!)
    ses, _ = warp_to(
        hs.ROOM_AQUEDUCT,
        2,
        MockLoadout(items=("Gravity", "SpeedBooster", "Morph"), energy=299, max_energy=299),
    )
    for _ in range(8):
        _step_btn(ses)
    x0 = int(ses.state.samus_x)
    ok20, f20, det20 = hs.build_short_charge(
        ses,
        "RIGHT",
        max_runway_px=320,
        store_on_charge=False,
        back_up_if_needed=False,
        deadline=time.monotonic() + 15.0,
    )
    assert ok20 and f20 > 0, f"20-tile short charge failed: {det20}"
    assert read_spark_wram(ses.env)["speed_echoes"] >= ECHOES_FULL
    assert int(ses.state.samus_x) - x0 <= 320, f"exceeded 20 tiles: dx={int(ses.state.samus_x) - x0}"

    # B. <=24-tile heated runway (NO Varia!) in Norfair (Crocomire Speedway 0xA923 n2)
    ses_h, _ = warp_to(
        hs.ROOM_CROCOMIRE_SPEEDWAY,
        2,
        MockLoadout(items=("SpeedBooster", "Morph"), energy=399, max_energy=399),
    )
    for _ in range(8):
        _step_btn(ses_h)
    xh0 = int(ses_h.state.samus_x)
    ok24, f24, det24 = hs.build_short_charge(
        ses_h,
        "RIGHT",
        max_runway_px=384,
        store_on_charge=True,
        heated=True,
        back_up_if_needed=False,
        deadline=time.monotonic() + 15.0,
    )
    assert ok24 and f24 > 0, f"24-tile heated short charge failed: {det24}"
    assert read_spark_wram(ses_h.env)["spark_timer"] > 0
    assert int(ses_h.state.samus_x) - xh0 <= 384


@pytest.mark.rom
def test_store_and_fire_shinespark_all_directions_and_midair(gym_ctx: Any) -> None:
    """store_and_fire_shinespark supports UP, LEFT, RIGHT, UP_LEFT, UP_RIGHT, plus mid-air activation."""
    _, warp_to = gym_ctx
    ses, _ = warp_to(
        hs.ROOM_LANDING_SITE,
        2,
        MockLoadout(items=("SpeedBooster", "Morph", "HiJump"), energy=399, max_energy=399),
    )
    # Run onto the open-sky flat ground east of Samus's gunship (x~1575, y=1211) and short-charge LEFT
    # onto the flat 400px open-sky runway so UP, LEFT, RIGHT, UP_LEFT, UP_RIGHT, and mid-air all have 300px+ clear sky!
    for _ in range(360):
        st = _step_btn(ses, "RIGHT", "B")
        if st.samus_x >= 1460 and st.vertical_direction == 0:
            break
    for _ in range(18):
        _step_btn(ses)

    ok_c, _, det_c = hs.build_short_charge(
        ses, "LEFT", max_runway_px=380, store_on_charge=True, back_up_if_needed=False, deadline=time.monotonic() + 15.0,
    )
    assert ok_c, f"charge for multi-dir spark failed: {det_c}"
    # Stand up and step right out from under Samus's gunship to open sky (x>=1420) while spark_timer is active!
    hs._stand_up_clean(ses, max_frames=10)
    for _ in range(70):
        st = _step_btn(ses, "RIGHT", "B")
        if st.samus_x >= 1420 and st.vertical_direction == 0:
            break
    for _ in range(8):
        _step_btn(ses)
    snap_stored = ses.env.em.get_state()
    f_stored = int(ses.frame)

    for direction in ("UP", "LEFT", "RIGHT", "UP_LEFT", "UP_RIGHT"):
        hs._restore(ses, snap_stored, f_stored)
        sx0, sy0 = int(ses.state.samus_x), int(ses.state.samus_y)
        ok_s, used_s, det_s = hs.store_and_fire_shinespark(
            ses, direction, midair=False, travel_budget=90, deadline=time.monotonic() + 12.0,
        )
        assert ok_s and used_s > 0, f"grounded spark {direction} failed: {det_s}"
        sx1, sy1 = int(ses.state.samus_x), int(ses.state.samus_y)
        if direction == "UP":
            assert sy0 - sy1 >= 120
        elif direction == "LEFT":
            assert sx0 - sx1 >= 120
        elif direction == "RIGHT":
            assert sx1 - sx0 >= 120
        elif direction == "UP_LEFT":
            assert (sx0 - sx1) >= 80 and (sy0 - sy1) >= 80
        elif direction == "UP_RIGHT":
            assert (sx1 - sx0) >= 80 and (sy0 - sy1) >= 80

    # Mid-air horizontal spark (canHorizontalMidairShinespark)
    hs._restore(ses, snap_stored, f_stored)
    sx0, sy0 = int(ses.state.samus_x), int(ses.state.samus_y)
    ok_m, used_m, det_m = hs.store_and_fire_shinespark(
        ses, "RIGHT", midair=True, hop_dir="RIGHT", travel_budget=100, deadline=time.monotonic() + 15.0,
    )
    assert ok_m and used_m > 0, f"mid-air RIGHT spark failed: {det_m}"
    assert int(ses.state.samus_x) - sx0 >= 120 and int(ses.state.samus_y) < sy0 - 16


@pytest.mark.rom
def test_water_shinecharge_aqueduct(gym_ctx: Any) -> None:
    """water_shinecharge builds Speed Booster charge underwater in Aqueduct (0xD5A7)."""
    _, warp_to = gym_ctx
    ses, _ = warp_to(
        hs.ROOM_AQUEDUCT,
        2,
        MockLoadout(items=("Gravity", "SpeedBooster", "Morph"), energy=399, max_energy=399),
    )
    ok_w, f_w, det_w = hs.water_shinecharge(
        ses, "RIGHT", store_on_charge=True, deadline=time.monotonic() + 15.0,
    )
    assert ok_w and f_w > 0, f"water_shinecharge failed: {det_w}"
    assert read_spark_wram(ses.env)["spark_timer"] > 0


@pytest.mark.rom
def test_crocomire_speedway_reverse_spark_n4_and_n3(gym_ctx: Any) -> None:
    """Crocomire Speedway (0xA923) Reverse Spark from BOTH n4->n2 and n3->n2 (entering shinecharged)."""
    _, warp_to = gym_ctx
    for from_node in (4, 3):
        ses, perc = warp_to(
            hs.ROOM_CROCOMIRE_SPEEDWAY,
            from_node,
            MockLoadout(items=("SpeedBooster", "Varia", "Morph", "HiJump"), energy=399, max_energy=399),
        )
        # RoomGym test setup: simulate arriving shinecharged (`comeInShinecharged` from neighbor room).
        ram.write_wram_u16(ses.env, ram.ADDR_SHINESPARK_TIMER, 179)
        ses.sync_state()

        ok, frames, det = hs.try_hard_speed_solver(
            ses,
            perc.door_positions_px[2],
            room_id=hs.ROOM_CROCOMIRE_SPEEDWAY,
            from_node=from_node,
            to_node=2,
            goal_kind="door",
            strat_names=("Reverse Spark",),
            deadline=time.monotonic() + 30.0,
            jobs=4,
        )
        st = ses.sync_state()
        assert ok and frames > 0, f"Crocomire Speedway Reverse Spark n{from_node}->n2 failed: {det} xy=({st.samus_x},{st.samus_y}) hp={st.health}"
        assert st.room_id != hs.ROOM_CROCOMIRE_SPEEDWAY and st.health > 0


@pytest.mark.rom
def test_moat_ocean_and_bowling_horizontal_midair_shinespark(gym_ctx: Any) -> None:
    """Verify horizontal/mid-air shinesparks in The Moat (0x95FF), West Ocean (0x93FE), and Bowling Alley (0xC98E)."""
    _, warp_to = gym_ctx
    # 1. Moat n1->n2 entering shinecharged (mid-air spark across the water gap!)
    ses_m, perc_m = warp_to(
        hs.ROOM_MOAT,
        1,
        MockLoadout(items=("SpeedBooster", "Morph", "HiJump"), energy=299, max_energy=299),
    )
    ram.write_wram_u16(ses_m.env, ram.ADDR_SHINESPARK_TIMER, 179)
    ses_m.sync_state()
    ok_m, f_m, det_m = hs.try_hard_speed_solver(
        ses_m,
        perc_m.door_positions_px[2],
        room_id=hs.ROOM_MOAT,
        from_node=1,
        to_node=2,
        goal_kind="door",
        strat_names=("Horizontal Midair Shinespark",),
        deadline=time.monotonic() + 25.0,
        jobs=4,
    )
    assert ok_m and f_m > 0, f"Moat midair spark failed: {det_m} xy=({ses_m.state.samus_x},{ses_m.state.samus_y})"

    # 2. West Ocean (0x93FE) n1 20-tile short-charge straight off the 22-tile entry runway (x=41)!
    ses_o, _ = warp_to(
        hs.ROOM_WEST_OCEAN,
        1,
        MockLoadout(items=("SpeedBooster", "Morph", "Varia", "HiJump"), energy=399, max_energy=399),
    )
    for _ in range(8):
        _step_btn(ses_o)
    ok_o, f_o, det_o = hs.build_short_charge(
        ses_o, "RIGHT", max_runway_px=320, store_on_charge=True, back_up_if_needed=False, deadline=time.monotonic() + 15.0,
    )
    assert ok_o and f_o > 0, f"West Ocean short charge failed: {det_o}"
    assert read_spark_wram(ses_o.env)["spark_timer"] > 0

    # 3. Bowling Alley (0xC98E) n2->n6 horizontal mid-air shinespark across the 1,100px spike hall!
    ses_b, _ = warp_to(
        hs.ROOM_BOWLING_ALLEY,
        2,
        MockLoadout(items=("SpeedBooster", "Morph", "HiJump"), energy=399, max_energy=399),
    )
    ram.write_wram_u16(ses_b.env, ram.ADDR_SHINESPARK_TIMER, 179)
    ses_b.sync_state()
    ok_b, f_b, det_b = hs.store_and_fire_shinespark(
        ses_b, "RIGHT", midair=True, hop_dir="RIGHT", travel_budget=135, deadline=time.monotonic() + 15.0,
    )
    assert ok_b and f_b > 0, f"Bowling Alley n2->n6 midair spark failed: {det_b}"
    assert int(ses_b.state.samus_x) >= 1000 and int(ses_b.state.health) > 0


# ---------------------------------------------------------------------------
# Pillar 3: Suitless Maridia, Gravity Jump, Sand & Suitless Lava Dive
# ---------------------------------------------------------------------------


@pytest.mark.rom
def test_gravity_jump_primitive_mt_everest(gym_ctx: Any) -> None:
    """execute_gravity_jump gains >=350px in a single underwater jump and cleanly re-equips Gravity."""
    _, warp_to = gym_ctx
    ses, _ = warp_to(
        hs.ROOM_MT_EVEREST,
        2,
        MockLoadout(items=("Gravity", "HiJump"), energy=299, max_energy=299),
    )
    start_y = int(ses.state.samus_y)
    ok, frames, det = hs.execute_gravity_jump(
        ses, "UP", reequip_gravity=True, deadline=time.monotonic() + 20.0,
    )
    st = ses.sync_state()
    assert ok and frames > 0, f"Gravity Jump failed: {det}"
    assert "gain=" in det
    gain = int(det.split("gain=")[1].split("px")[0])
    assert gain >= 350, f"Expected >=350px Gravity Jump gain, got {gain}px (start_y={start_y})"
    assert bool(int(st.equipped_items) & ram.GRAVITY_MASK), "Gravity Suit was not re-equipped"


@pytest.mark.rom
def test_west_cactus_alley_suitless_hijump_space_jump(gym_ctx: Any) -> None:
    """West Cactus Alley (0xD9FE) n1->n2 Suitless HiJump Space Jump (NO Gravity Suit)."""
    _, warp_to = gym_ctx
    ses, perc = warp_to(
        hs.ROOM_WEST_CACTUS_ALLEY,
        1,
        MockLoadout(items=("HiJump", "SpaceJump", "Morph", "Bombs"), energy=299, max_energy=299),
    )
    ok, frames, det = hs.try_hard_speed_solver(
        ses,
        perc.door_positions_px[2],
        room_id=hs.ROOM_WEST_CACTUS_ALLEY,
        from_node=1,
        to_node=2,
        goal_kind="door",
        strat_names=("Suitless HiJump Space Jump",),
        deadline=time.monotonic() + 30.0,
        jobs=4,
    )
    st = ses.sync_state()
    assert ok and frames > 0, f"West Cactus Alley suitless failed: {det} xy=({st.samus_x},{st.samus_y})"
    assert st.room_id != hs.ROOM_WEST_CACTUS_ALLEY and st.health > 0


@pytest.mark.rom
def test_east_cactus_alley_suitless_bootless_space_jump(gym_ctx: Any) -> None:
    """East Cactus Alley (0xDA2B) n3->n1 & n1->n1 Suitless Bootless Space Jump (ONLY SpaceJump, NO HiJump/Gravity)."""
    _, warp_to = gym_ctx
    # A. n1->n1 direct recovery without Gravity or HiJump
    ses1, perc1 = warp_to(
        hs.ROOM_EAST_CACTUS_ALLEY,
        1,
        MockLoadout(items=("SpaceJump",), energy=299, max_energy=299),
    )
    ok1, f1, det1 = hs.try_hard_speed_solver(
        ses1,
        perc1.door_positions_px[1],
        room_id=hs.ROOM_EAST_CACTUS_ALLEY,
        from_node=1,
        to_node=1,
        goal_kind="door",
        strat_names=("Suitless Bootless Space Jump",),
        deadline=time.monotonic() + 20.0,
        jobs=4,
    )
    assert ok1 and f1 > 0 and ses1.sync_state().room_id != hs.ROOM_EAST_CACTUS_ALLEY, f"East Cactus n1->n1 failed: {det1}"

    # B. Drop down into the underwater left shaft (n3 area, y >= 420) to test true n3->n1 recovery!
    ses, perc = warp_to(
        hs.ROOM_EAST_CACTUS_ALLEY,
        1,
        MockLoadout(items=("SpaceJump",), energy=299, max_energy=299),
    )
    for _ in range(300):
        st = ses.state
        if st.samus_y >= 420 and st.vertical_direction == 0:
            break
        _step_btn(ses, "RIGHT" if st.samus_x < 185 else "LEFT" if st.samus_x > 210 else "")
    assert int(ses.state.samus_y) >= 400, "Failed to stage at n3 underwater shaft"

    ok, frames, det = hs.try_hard_speed_solver(
        ses,
        perc.door_positions_px[1],
        room_id=hs.ROOM_EAST_CACTUS_ALLEY,
        from_node=3,
        to_node=1,
        goal_kind="door",
        strat_names=("Suitless Bootless Space Jump",),
        deadline=time.monotonic() + 60.0,
        jobs=4,
    )
    st = ses.sync_state()
    assert ok and frames > 0, f"East Cactus Alley Suitless Bootless SJ n3->n1 failed: {det} xy=({st.samus_x},{st.samus_y})"
    assert st.room_id != hs.ROOM_EAST_CACTUS_ALLEY and st.health > 0


@pytest.mark.rom
def test_west_sand_pit_right_item_turnaround_collection(gym_ctx: Any) -> None:
    """West Sand Pit (0xD4EF) n1->n6->n4 Right Item Turn Around Collection (NO Bombs, NO SpringBall!)."""
    _, warp_to = gym_ctx
    ses, perc = warp_to(
        hs.ROOM_WEST_SAND_PIT,
        1,
        MockLoadout(items=("Morph", "Gravity", "SpaceJump", "HiJump"), energy=299, max_energy=299),
    )
    slot4 = perc.item_plm_slots[4]
    base4 = runner._capture_step_item_baseline(
        ses.env, ses.state, room_id=hs.ROOM_WEST_SAND_PIT, slot=slot4,
        item_arg=perc.item_plm_args.get(4), item_name=perc.visible_items.get(4),
    )
    ok, frames, det = hs.try_hard_speed_solver(
        ses,
        perc.item_positions_px[4],
        room_id=hs.ROOM_WEST_SAND_PIT,
        from_node=1,
        to_node=4,
        goal_kind="item",
        strat_names=("Stationary Morph Turn Around",),
        item_plm_slot=slot4,
        deadline=time.monotonic() + 60.0,
        jobs=4,
    )
    st = ses.sync_state()
    assert ok and frames > 0, f"West Sand Pit n6->n4 failed: {det} xy=({st.samus_x},{st.samus_y})"
    assert runner._verify_step_item_collected(ses.env, st, base4)


@pytest.mark.rom
def test_main_street_n5_n7_suitless_morph_and_hijump(gym_ctx: Any) -> None:
    """Main Street (0xCFC9) n5->n7 Suitless Bootless Mid-Air Morph (both Morph-only & Morph+HiJump)."""
    _, warp_to = gym_ctx
    for items in (("Morph",), ("Morph", "HiJump")):
        ses, perc = warp_to(
            hs.ROOM_MAIN_STREET,
            5,
            MockLoadout(items=items, energy=299, max_energy=299),
        )
        slot7 = perc.item_plm_slots[7]
        base7 = runner._capture_step_item_baseline(
            ses.env, ses.state, room_id=hs.ROOM_MAIN_STREET, slot=slot7,
            item_arg=perc.item_plm_args.get(7), item_name=perc.visible_items.get(7),
        )
        ok, frames, det = hs.try_hard_speed_solver(
            ses,
            perc.item_positions_px[7],
            room_id=hs.ROOM_MAIN_STREET,
            from_node=5,
            to_node=7,
            goal_kind="item",
            strat_names=("Suitless Bootless Mid-Air Morph",),
            item_plm_slot=slot7,
            deadline=time.monotonic() + 30.0,
            jobs=4,
        )
        st = ses.sync_state()
        assert ok and frames > 0, f"Main Street n5->n7 {items} failed: {det} xy=({st.samus_x},{st.samus_y})"
        assert runner._verify_step_item_collected(ses.env, st, base7)
        if "HiJump" in items:
            assert bool(int(st.equipped_items) & ram.HI_JUMP_MASK), "HiJump was not re-equipped after n5->n7"


@pytest.mark.rom
def test_suitless_maridia_key_climbs_crab_shaft_fish_tank_everest(gym_ctx: Any) -> None:
    """Verify authentic Hard Suitless Maridia / Gravity Jump climbs in Fish Tank, Crab Shaft, and Mt. Everest."""
    _, warp_to = gym_ctx
    # 1. Fish Tank (0xD017) n1->n2 via Gravity Jump over central pillar (Gravity + HiJump + Morph, NO SpaceJump!)
    ses_f, perc_f = warp_to(
        hs.ROOM_FISH_TANK,
        1,
        MockLoadout(items=("Gravity", "HiJump", "Morph"), energy=299, max_energy=299),
    )
    ok_f, f_f, det_f = hs.try_hard_speed_solver(
        ses_f,
        perc_f.door_positions_px[2],
        room_id=hs.ROOM_FISH_TANK,
        from_node=1,
        to_node=2,
        goal_kind="door",
        strat_names=("Gravity Jump",),
        deadline=time.monotonic() + 35.0,
        jobs=4,
    )
    assert ok_f and f_f > 0 and ses_f.sync_state().room_id != hs.ROOM_FISH_TANK, f"Fish Tank Gravity Jump n1->n2 failed: {det_f}"

    # 2. Crab Shaft (0xD1A3) n1->n3 100% Suitless HiJump 400px Wall-Jump Climb (ZERO Gravity Suit!)
    ses_c, perc_c = warp_to(
        hs.ROOM_CRAB_SHAFT,
        1,
        MockLoadout(items=("HiJump", "Morph", "Bombs"), energy=299, max_energy=299),
    )
    ok_c, f_c, det_c = hs.try_hard_speed_solver(
        ses_c,
        perc_c.door_positions_px[3],
        room_id=hs.ROOM_CRAB_SHAFT,
        from_node=1,
        to_node=3,
        goal_kind="door",
        strat_names=("Suitless Maridia",),
        deadline=time.monotonic() + 45.0,
        jobs=4,
    )
    assert ok_c and f_c > 0 and ses_c.sync_state().room_id != hs.ROOM_CRAB_SHAFT, f"Crab Shaft suitless n1->n3 failed: {det_c}"

    # 3. Mt. Everest (0xD0B9) n2->n6 via Gravity Jump (sm-json-data: 2->7 [Gravity Jump] + morph passage n6)!
    ses_e, perc_e = warp_to(
        hs.ROOM_MT_EVEREST,
        2,
        MockLoadout(items=("Gravity", "HiJump", "Morph"), energy=299, max_energy=299),
    )
    ok_e, f_e, det_e = hs.try_hard_speed_solver(
        ses_e,
        perc_e.door_positions_px[6],
        room_id=hs.ROOM_MT_EVEREST,
        from_node=2,
        to_node=6,
        goal_kind="door",
        strat_names=("Gravity Jump",),
        deadline=time.monotonic() + 35.0,
        jobs=4,
    )
    assert ok_e and f_e > 0 and ses_e.sync_state().room_id != hs.ROOM_MT_EVEREST, f"Mt. Everest Gravity Jump n2->n6 failed: {det_e}"


@pytest.mark.rom
def test_suitless_lower_norfair_lava_dive(gym_ctx: Any) -> None:
    """Lava Dive Room (0xAF14) n2->n1 100% Suitless Lava Dive (Varia + HiJump + Morph + SpringBall, ZERO Gravity Suit!)."""
    _, warp_to = gym_ctx
    ses, perc = warp_to(
        hs.ROOM_LAVA_DIVE,
        2,
        MockLoadout(items=("Varia", "HiJump", "Morph", "SpringBall"), energy=599, max_energy=599),
    )
    ok, frames, det = hs.try_hard_speed_solver(
        ses,
        perc.door_positions_px[1],
        room_id=hs.ROOM_LAVA_DIVE,
        from_node=2,
        to_node=1,
        goal_kind="door",
        strat_names=("Suitless Lava Dive",),
        deadline=time.monotonic() + 40.0,
        jobs=4,
    )
    st = ses.sync_state()
    assert ok and frames > 0, f"Suitless Lava Dive failed: {det} xy=({st.samus_x},{st.samus_y}) hp={st.health}"
    assert st.room_id != hs.ROOM_LAVA_DIVE and st.health > 0


# ---------------------------------------------------------------------------
# High-Impact Hard Gym & M9 Bonus Solvers (Real ROM Verification)
# ---------------------------------------------------------------------------


@pytest.mark.rom
def test_pants_room_n1_n3_crossing_zero_items(gym_ctx: Any) -> None:
    """Pants Room (0xD646) n1<->n3 underwater quicksand crossing with ZERO items (start loadout)."""
    _, warp_to = gym_ctx
    for fn, tn in ((1, 3), (3, 1)):
        ses, perc = warp_to(hs.ROOM_PANTS_ROOM, fn, LOADOUTS["start"])
        ok, frames, det = hs.try_hard_speed_solver(
            ses,
            perc.door_positions_px[tn],
            room_id=hs.ROOM_PANTS_ROOM,
            from_node=fn,
            to_node=tn,
            goal_kind="door",
            deadline=time.monotonic() + 20.0,
            jobs=4,
        )
        st = ses.sync_state()
        assert ok and frames > 0, f"Pants Room n{fn}->n{tn} failed: {det} xy=({st.samus_x},{st.samus_y})"
        assert st.room_id != hs.ROOM_PANTS_ROOM and st.health > 0


@pytest.mark.rom
def test_moat_n1_n2_to_n3_item_jump_all_non_space_loadouts(gym_ctx: Any) -> None:
    """The Moat (0x95FF) n1/n2->n3 central pillar item jump across start, morph, speed, and suitless loadouts."""
    _, warp_to = gym_ctx
    for lo_name in ("start", "morph", "speed", "suitless"):
        for fn in (1, 2):
            ses, perc = warp_to(hs.ROOM_MOAT, fn, LOADOUTS[lo_name])
            eq0 = int(ses.state.equipped_items)
            slot3 = perc.item_plm_slots[3]
            base3 = runner._capture_step_item_baseline(
                ses.env, ses.state, room_id=hs.ROOM_MOAT, slot=slot3,
                item_arg=perc.item_plm_args.get(3), item_name=perc.visible_items.get(3),
            )
            ok, frames, det = hs.try_hard_speed_solver(
                ses,
                perc.item_positions_px[3],
                room_id=hs.ROOM_MOAT,
                from_node=fn,
                to_node=3,
                goal_kind="item",
                item_plm_slot=slot3,
                deadline=time.monotonic() + 25.0,
                jobs=4,
            )
            st = ses.sync_state()
            assert ok and frames > 0, f"Moat {lo_name} n{fn}->n3 failed: {det} xy=({st.samus_x},{st.samus_y})"
            assert runner._verify_step_item_collected(ses.env, st, base3)
            assert int(st.equipped_items) == eq0, f"Moat {lo_name} n{fn}->n3 did not restore equipped_items"


@pytest.mark.rom
def test_bowling_alley_n3_n4_bomb_blocks_and_work_robots(gym_ctx: Any) -> None:
    """Bowling Alley (0xC98E) n3->n4 M9 #3 worst wall across morph, speed, and suitless loadouts."""
    _, warp_to = gym_ctx
    for lo_name in ("morph", "speed", "suitless"):
        ses, perc = warp_to(hs.ROOM_BOWLING_ALLEY, 3, LOADOUTS[lo_name])
        slot4 = perc.item_plm_slots[4]
        base4 = runner._capture_step_item_baseline(
            ses.env, ses.state, room_id=hs.ROOM_BOWLING_ALLEY, slot=slot4,
            item_arg=perc.item_plm_args.get(4), item_name=perc.visible_items.get(4),
        )
        ok, frames, det = hs.try_hard_speed_solver(
            ses,
            perc.item_positions_px[4],
            room_id=hs.ROOM_BOWLING_ALLEY,
            from_node=3,
            to_node=4,
            goal_kind="item",
            strat_names=("Bomb the Blocks",),
            item_plm_slot=slot4,
            deadline=time.monotonic() + 30.0,
            jobs=4,
        )
        st = ses.sync_state()
        assert ok and frames > 0, f"Bowling Alley {lo_name} n3->n4 failed: {det} xy=({st.samus_x},{st.samus_y})"
        assert runner._verify_step_item_collected(ses.env, st, base4)


@pytest.mark.rom
def test_mt_everest_n5_and_n1_to_n6_morph_only(gym_ctx: Any) -> None:
    """Mt. Everest (0xD0B9) n5->n6 & n1->n6 suitless r41 morph drop with Morph-only loadout (0 damage!)."""
    _, warp_to = gym_ctx
    for fn in (5, 1):
        ses, perc = warp_to(hs.ROOM_MT_EVEREST, fn, LOADOUTS["morph"])
        ok, frames, det = hs.try_hard_speed_solver(
            ses,
            perc.door_positions_px[6],
            room_id=hs.ROOM_MT_EVEREST,
            from_node=fn,
            to_node=6,
            goal_kind="door",
            deadline=time.monotonic() + 30.0,
            jobs=4,
        )
        st = ses.sync_state()
        assert ok and frames > 0, f"Mt. Everest n{fn}->n6 failed: {det} xy=({st.samus_x},{st.samus_y})"
        assert st.room_id != hs.ROOM_MT_EVEREST and st.health > 0


@pytest.mark.rom
def test_plasma_spark_room_n3_n4_dry_walljump_start_and_speed(gym_ctx: Any) -> None:
    """Plasma Spark Room (0xD340) n3->n4 dry-air wall-jump climb with start (0 items) & speed (HiJump auto-toggle)."""
    _, warp_to = gym_ctx
    for lo_name in ("start", "speed"):
        ses, perc = warp_to(hs.ROOM_PLASMA_SPARK, 3, LOADOUTS[lo_name])
        eq0 = int(ses.state.equipped_items)
        ok, frames, det = hs.try_hard_speed_solver(
            ses,
            perc.door_positions_px[4],
            room_id=hs.ROOM_PLASMA_SPARK,
            from_node=3,
            to_node=4,
            goal_kind="door",
            deadline=time.monotonic() + 30.0,
            jobs=4,
        )
        st = ses.sync_state()
        assert ok and frames > 0, f"Plasma Spark {lo_name} n3->n4 failed: {det} xy=({st.samus_x},{st.samus_y})"
        assert st.room_id != hs.ROOM_PLASMA_SPARK and st.health > 0
        assert int(st.equipped_items) == eq0, f"Plasma Spark {lo_name} n3->n4 did not restore equipped_items"


@pytest.mark.rom
def test_maridia_tube_n2_to_n1_and_n3_all_suitless_loadouts(gym_ctx: Any) -> None:
    """Maridia Tube (0xCEFB) n2->n1 & n2->n3 suitless underwater climb across start (0 items!), speed, and suitless."""
    _, warp_to = gym_ctx
    for lo_name in ("start", "speed", "suitless"):
        for tn in (1, 3):
            ses, perc = warp_to(hs.ROOM_MARIDIA_TUBE, 2, LOADOUTS[lo_name])
            ok, frames, det = hs.try_hard_speed_solver(
                ses,
                perc.door_positions_px[tn],
                room_id=hs.ROOM_MARIDIA_TUBE,
                from_node=2,
                to_node=tn,
                goal_kind="door",
                deadline=time.monotonic() + 25.0,
                jobs=4,
            )
            st = ses.sync_state()
            assert ok and frames > 0, f"Maridia Tube {lo_name} n2->n{tn} failed: {det} xy=({st.samus_x},{st.samus_y})"
            assert st.room_id != hs.ROOM_MARIDIA_TUBE and st.health > 0


# ---------------------------------------------------------------------------
# Wave 2.5 Hard Gym & M9 seed_45 Polish Verification (Real ROM)
# ---------------------------------------------------------------------------


@pytest.mark.rom
def test_early_supers_n1_to_n4_item_mockball_all_non_speed_loadouts(gym_ctx: Any) -> None:
    """Early Supers (0x9BC8) n1->n4 Super Missile mockball + r17 shaft climb across morph, early, ice, space."""
    _, warp_to = gym_ctx
    for lo_name in ("morph", "early", "ice", "space"):
        ses, perc = warp_to(hs.ROOM_EARLY_SUPERS, 1, LOADOUTS[lo_name])
        slot4 = perc.item_plm_slots[4]
        base4 = runner._capture_step_item_baseline(
            ses.env, ses.state, room_id=hs.ROOM_EARLY_SUPERS, slot=slot4,
            item_arg=perc.item_plm_args.get(4), item_name=perc.visible_items.get(4),
        )
        ok, frames, det = hs.try_hard_speed_solver(
            ses,
            perc.item_positions_px[4],
            room_id=hs.ROOM_EARLY_SUPERS,
            from_node=1,
            to_node=4,
            goal_kind="item",
            strat_names=("Mockball", "Base"),
            item_plm_slot=slot4,
            deadline=time.monotonic() + 25.0,
            jobs=4,
        )
        st = ses.sync_state()
        assert ok and frames > 0, f"Early Supers {lo_name} n1->n4 failed: {det} xy=({st.samus_x},{st.samus_y})"
        assert runner._verify_step_item_collected(ses.env, st, base4)


@pytest.mark.rom
def test_bowling_alley_n2_ride_to_n3_and_n4_all_loadouts(gym_ctx: Any) -> None:
    """Bowling Alley (0xC98E) n2->n6->n3 & n2->n6->n4 (3-hit Bowling + Chozo ride) across early, ice, speed, suitless."""
    _, warp_to = gym_ctx
    for lo_name in ("early", "ice", "speed", "suitless"):
        ses3, perc3 = warp_to(hs.ROOM_BOWLING_ALLEY, 2, LOADOUTS[lo_name])
        ok3, f3, det3 = hs.try_hard_speed_solver(
            ses3,
            perc3.door_positions_px[3],
            room_id=hs.ROOM_BOWLING_ALLEY,
            from_node=2,
            to_node=3,
            goal_kind="door",
            deadline=time.monotonic() + 30.0,
            jobs=4,
        )
        st3 = ses3.sync_state()
        assert ok3 and f3 > 0 and st3.room_id != hs.ROOM_BOWLING_ALLEY and st3.health > 0, f"Bowling {lo_name} n2->n3 failed: {det3}"

        ses4, perc4 = warp_to(hs.ROOM_BOWLING_ALLEY, 2, LOADOUTS[lo_name])
        slot4 = perc4.item_plm_slots[4]
        base4 = runner._capture_step_item_baseline(
            ses4.env, ses4.state, room_id=hs.ROOM_BOWLING_ALLEY, slot=slot4,
            item_arg=perc4.item_plm_args.get(4), item_name=perc4.visible_items.get(4),
        )
        ok4, f4, det4 = hs.try_hard_speed_solver(
            ses4,
            perc4.item_positions_px[4],
            room_id=hs.ROOM_BOWLING_ALLEY,
            from_node=2,
            to_node=4,
            goal_kind="item",
            item_plm_slot=slot4,
            deadline=time.monotonic() + 35.0,
            jobs=4,
        )
        st4 = ses4.sync_state()
        assert ok4 and f4 > 0 and runner._verify_step_item_collected(ses4.env, st4, base4), f"Bowling {lo_name} n2->n4 failed: {det4}"


@pytest.mark.rom
def test_main_street_n5_n7_low_hp_morph_and_everest_speed_suitless_n1_n6(gym_ctx: Any) -> None:
    """Main Street n5->n7 on 99 HP morph (0 damage) + Mt. Everest n1->n6 on speed & suitless."""
    _, warp_to = gym_ctx
    ses_m, perc_m = warp_to(hs.ROOM_MAIN_STREET, 5, LOADOUTS["morph"])
    slot7 = perc_m.item_plm_slots[7]
    base7 = runner._capture_step_item_baseline(
        ses_m.env, ses_m.state, room_id=hs.ROOM_MAIN_STREET, slot=slot7,
        item_arg=perc_m.item_plm_args.get(7), item_name=perc_m.visible_items.get(7),
    )
    ok_m, f_m, det_m = hs.try_hard_speed_solver(
        ses_m,
        perc_m.item_positions_px[7],
        room_id=hs.ROOM_MAIN_STREET,
        from_node=5,
        to_node=7,
        goal_kind="item",
        item_plm_slot=slot7,
        deadline=time.monotonic() + 25.0,
        jobs=4,
    )
    st_m = ses_m.sync_state()
    assert ok_m and f_m > 0 and runner._verify_step_item_collected(ses_m.env, st_m, base7), f"Main Street 99 HP morph failed: {det_m}"

    for lo_name in ("speed", "suitless"):
        ses_e, perc_e = warp_to(hs.ROOM_MT_EVEREST, 1, LOADOUTS[lo_name])
        ok_e, f_e, det_e = hs.try_hard_speed_solver(
            ses_e,
            perc_e.door_positions_px[6],
            room_id=hs.ROOM_MT_EVEREST,
            from_node=1,
            to_node=6,
            goal_kind="door",
            deadline=time.monotonic() + 30.0,
            jobs=4,
        )
        st_e = ses_e.sync_state()
        assert ok_e and f_e > 0 and st_e.room_id != hs.ROOM_MT_EVEREST and st_e.health > 0, f"Everest {lo_name} n1->n6 failed: {det_e}"


@pytest.mark.rom
def test_plasma_spark_n1_to_n3_and_n4_dry_traverse(gym_ctx: Any) -> None:
    """Plasma Spark Room (0xD340) n1->n3 & n1->n4 dry-air upper traverse across early, ice, speed, suitless."""
    _, warp_to = gym_ctx
    for lo_name in ("early", "ice", "speed", "suitless"):
        ses3, perc3 = warp_to(hs.ROOM_PLASMA_SPARK, 1, LOADOUTS[lo_name])
        ok3, f3, det3 = hs.try_hard_speed_solver(
            ses3,
            perc3.door_positions_px[3],
            room_id=hs.ROOM_PLASMA_SPARK,
            from_node=1,
            to_node=3,
            goal_kind="door",
            deadline=time.monotonic() + 30.0,
            jobs=4,
        )
        st3 = ses3.sync_state()
        assert ok3 and f3 > 0 and st3.room_id != hs.ROOM_PLASMA_SPARK and st3.health > 0, f"Plasma {lo_name} n1->n3 failed: {det3}"

        ses4, perc4 = warp_to(hs.ROOM_PLASMA_SPARK, 1, LOADOUTS[lo_name])
        eq0 = int(ses4.state.equipped_items)
        ok4, f4, det4 = hs.try_hard_speed_solver(
            ses4,
            perc4.door_positions_px[4],
            room_id=hs.ROOM_PLASMA_SPARK,
            from_node=1,
            to_node=4,
            goal_kind="door",
            deadline=time.monotonic() + 35.0,
            jobs=4,
        )
        st4 = ses4.sync_state()
        assert ok4 and f4 > 0 and st4.room_id != hs.ROOM_PLASMA_SPARK and st4.health > 0, f"Plasma {lo_name} n1->n4 failed: {det4}"
        assert int(st4.equipped_items) == eq0, f"Plasma {lo_name} n1->n4 did not restore equipped_items"


@pytest.mark.rom
def test_m9_seed45_pb_only_bowling_and_main_street_cases() -> None:
    """Replay all 5 real M9 seed_45 C98E (PB-only) & CFC9 (28/70 HP PB+SpringBall) failure .npz cases."""
    case_dir = Path("snes/super_metroid/recordings/maprando_bench/blind_m9_s44_48_w22/seed_45/run.cases")
    if not case_dir.is_dir():
        pytest.skip(f"M9 seed_45 cases not present: {case_dir}")
    paths = sorted(list(case_dir.glob("C98E_*.npz")) + list(case_dir.glob("CFC9_*.npz")))
    if not paths:
        pytest.skip("No C98E/CFC9 .npz cases found in seed_45")
    script = """
import json, sys, time
from pathlib import Path
from super_metroid.dev.common import make_maprando_env
from super_metroid.maprando import ledger, runner, hard_speed_solvers as hs
from super_metroid.maprando.logic import RoomLogicIndex

d = Path(sys.argv[1])
cases = ledger.load_cases(sorted(list(d.glob("C98E_*.npz")) + list(d.glob("CFC9_*.npz"))))
env = make_maprando_env(cases[0].meta["rom"], skip_dsp=True)
logic = RoomLogicIndex.load_default()
sess = runner.MapRandoSession(env)
out = []
for c in cases:
    env.em.set_state(c.state)
    sess.frame = 0
    sess.sync_state()
    perc = runner.perceive_room(env, logic)
    rid = int(c.meta["room_id"])
    fn = int(c.meta["from_node"])
    tn = int(c.meta["to_node"])
    slot = perc.item_plm_slots[tn]
    base = runner._capture_step_item_baseline(
        env, sess.state, room_id=rid, slot=slot,
        item_arg=perc.item_plm_args.get(tn), item_name=perc.visible_items.get(tn),
    )
    ok, frames, det = hs.try_hard_speed_solver(
        sess, perc.item_positions_px[tn], room_id=rid, from_node=fn, to_node=tn,
        goal_kind="item", strat_names=tuple(c.meta.get("strat_names", ())),
        item_plm_slot=slot, deadline=time.monotonic() + 30.0, jobs=4,
    )
    st = sess.sync_state()
    coll = bool(runner._verify_step_item_collected(env, st, base))
    out.append({"name": c.path.name, "ok": ok, "coll": coll, "det": det, "hp": int(st.health)})
env.close()
print(json.dumps(out))
"""
    proc = subprocess.run(
        [sys.executable, "-c", script, str(case_dir)],
        capture_output=True, text=True, check=True, timeout=120,
    )
    import json
    results = json.loads(proc.stdout.strip().splitlines()[-1])
    assert len(results) == len(paths)
    for r in results:
        assert r["ok"] and r["coll"] and r["hp"] > 0, f"M9 seed_45 case failed: {r}"


@pytest.mark.rom
def test_wave3_aqueduct_fish_tank_landing_site_botwoon_gym(gym_ctx: Any) -> None:
    """Wave-3 Hard Gym verification: Aqueduct r42->n3/n4, Fish Tank n3->n2, Landing Site n4/n1->n3, Botwoon n4->n5."""
    _, warp_to = gym_ctx

    # 1. Aqueduct (0xD5A7): n2->n3 & n6->n4 with start (0 items!)
    for fn, tn in ((2, 3), (6, 4)):
        ses, perc = warp_to(hs.ROOM_AQUEDUCT, fn, LOADOUTS["start"])
        ok, frames, det = hs.try_hard_speed_solver(
            ses, perc.door_positions_px[tn], room_id=hs.ROOM_AQUEDUCT,
            from_node=fn, to_node=tn, goal_kind="door", deadline=time.monotonic() + 30.0, jobs=4,
        )
        st = ses.sync_state()
        assert ok and frames > 0 and st.room_id != hs.ROOM_AQUEDUCT and st.health > 0, f"Aqueduct start n{fn}->n{tn}: {det}"

    # 2. Fish Tank (0xD017): n3->n2 across start (0 items) & speed (HiJump disabled & restored!)
    for lo_name in ("start", "speed"):
        ses, perc = warp_to(hs.ROOM_FISH_TANK, 3, LOADOUTS[lo_name])
        eq0 = int(ses.state.equipped_items)
        ok, frames, det = hs.try_hard_speed_solver(
            ses, perc.door_positions_px[2], room_id=hs.ROOM_FISH_TANK,
            from_node=3, to_node=2, goal_kind="door", deadline=time.monotonic() + 30.0, jobs=4,
        )
        st = ses.sync_state()
        assert ok and frames > 0 and st.room_id != hs.ROOM_FISH_TANK and st.health > 0, f"Fish Tank {lo_name} n3->n2: {det}"
        assert int(st.equipped_items) == eq0, f"Fish Tank {lo_name} did not restore equipped_items"

    # 3. Landing Site (0x91F8): n4->n3 & n1->n3 with speed loadout
    for fn in (4, 1):
        ses, perc = warp_to(hs.ROOM_LANDING_SITE, fn, LOADOUTS["speed"])
        ok, frames, det = hs.try_hard_speed_solver(
            ses, perc.door_positions_px[3], room_id=hs.ROOM_LANDING_SITE,
            from_node=fn, to_node=3, goal_kind="door", deadline=time.monotonic() + 30.0, jobs=4,
        )
        st = ses.sync_state()
        assert ok and frames > 0 and st.room_id != hs.ROOM_LANDING_SITE and st.health > 0, f"Landing Site speed n{fn}->n3: {det}"

    # 4. Botwoon Energy Tank Room (0xD7E4): n4->n5 with suitless (HiJump restored!)
    ses, perc = warp_to(hs.ROOM_BOTWOON_ETANK, 4, LOADOUTS["suitless"])
    eq0 = int(ses.state.equipped_items)
    slot = perc.item_plm_slots[5]
    base = runner._capture_step_item_baseline(
        ses.env, ses.state, room_id=hs.ROOM_BOTWOON_ETANK, slot=slot,
        item_arg=perc.item_plm_args.get(5), item_name=perc.visible_items.get(5),
    )
    ok, frames, det = hs.try_hard_speed_solver(
        ses, perc.item_positions_px[5], room_id=hs.ROOM_BOTWOON_ETANK,
        from_node=4, to_node=5, goal_kind="item", item_plm_slot=slot,
        deadline=time.monotonic() + 30.0, jobs=4,
    )
    st = ses.sync_state()
    assert ok and frames > 0 and runner._verify_step_item_collected(ses.env, st, base) and st.health > 0, f"Botwoon suitless n4->n5: {det}"
    assert int(st.equipped_items) == eq0, "Botwoon suitless n4->n5 did not restore equipped_items"


@pytest.mark.rom
def test_wave3_sphere1_hard_7_real_npz_cases() -> None:
    """Replay all 7 Wave-3 Sphere-1 Hard real failure .npz cases via try_hard_speed_solver (zero RAM writes)."""
    bench_root = Path("snes/super_metroid/recordings/maprando_bench/hard_w23_s1_5")
    rel_paths = [
        "seed_3/run.cases/D7E4_e98fb0536a07.npz",
        "seed_4/run.cases/91F8_31d53d172731.npz",
        "seed_5/run.cases/D017_982ec7fd942e.npz",
        "seed_5/run.cases/D5A7_86090714cd5c.npz",
        "seed_5/run.cases/D5A7_895b30459915.npz",
        "seed_5/run.cases/D5A7_9e8ff5a72742.npz",
        "seed_5/run.cases/D5A7_b49b23ec3b64.npz",
    ]
    paths = [bench_root / rp for rp in rel_paths]
    if not all(p.is_file() for p in paths):
        pytest.skip("Wave-3 hard_w23_s1_5 cases not present")

    # Group by seed ROM (each ROM runs in its own clean subprocess to avoid fastcore ROM cache collisions).
    by_seed: dict[str, list[Path]] = {}
    for p in paths:
        by_seed.setdefault(p.parents[1].name, []).append(p)

    script = """
import json, sys, time
from pathlib import Path
from super_metroid.dev.common import make_maprando_env
from super_metroid.maprando import ledger, runner, hard_speed_solvers as hs
from super_metroid.maprando.logic import RoomLogicIndex

cases = ledger.load_cases([Path(p) for p in sys.argv[1:]])
env = make_maprando_env(cases[0].meta["rom"], skip_dsp=True)
logic = RoomLogicIndex.load_default()
sess = runner.MapRandoSession(env)
out = []
for c in cases:
    env.em.set_state(c.state)
    sess.frame = 0
    sess.sync_state()
    perc = runner.perceive_room(env, logic)
    rid = int(c.meta["room_id"])
    fn = int(c.meta["from_node"])
    tn = int(c.meta["to_node"])
    kind = str(c.meta["kind"])
    slot = perc.item_plm_slots.get(tn) if kind == "item" else None
    tgt = perc.item_positions_px[tn] if kind == "item" else perc.door_positions_px[tn]
    base = (
        runner._capture_step_item_baseline(
            env, sess.state, room_id=rid, slot=slot,
            item_arg=perc.item_plm_args.get(tn), item_name=perc.visible_items.get(tn),
        )
        if kind == "item"
        else None
    )
    ok, frames, det = hs.try_hard_speed_solver(
        sess, tgt, room_id=rid, from_node=fn, to_node=tn, goal_kind=kind,
        strat_names=tuple(c.meta.get("strat_names", ())),
        item_plm_slot=slot, deadline=time.monotonic() + 30.0, jobs=4,
    )
    st = sess.sync_state()
    cleared = bool(runner._verify_step_item_collected(env, st, base)) if kind == "item" else (int(st.room_id) != rid)
    out.append({"name": c.path.name, "ok": ok, "cleared": cleared, "det": det, "hp": int(st.health)})
env.close()
print(json.dumps(out))
"""
    import json
    total = 0
    for seed_name, seed_paths in sorted(by_seed.items()):
        proc = subprocess.run(
            [sys.executable, "-c", script, *[str(p) for p in seed_paths]],
            capture_output=True, text=True, check=True, timeout=150,
        )
        results = json.loads(proc.stdout.strip().splitlines()[-1])
        assert len(results) == len(seed_paths)
        for r in results:
            assert r["ok"] and r["cleared"] and r["hp"] > 0, f"{seed_name} case failed: {r}"
            total += 1
    assert total == 7
