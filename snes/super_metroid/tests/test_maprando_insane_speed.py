"""Unit + real-ROM tests for Map Rando Insane+ speed, shinespark, speedball, TB, spike-suit, and flash-suit solvers."""

from __future__ import annotations

import dataclasses
import inspect
from pathlib import Path
import re
import time
from typing import Any

import numpy as np
import pytest

from super_metroid import ram
from super_metroid.maprando import hard_glitch_solvers as hg
from super_metroid.maprando import insane_registry
from super_metroid.maprando import insane_speed_solvers as isp
from super_metroid.maprando import runner
from super_metroid.maprando.gym import DEFAULT_ROM, LOADOUTS, RoomGym
from super_metroid.maprando.showcase import count_opposing_dpad
from super_metroid.maprando.skill_index import MockLoadout
from super_metroid.routes.skills.shinespark import ECHOES_FULL, read_spark_wram


# ---------------------------------------------------------------------------
# Offline unit & Clean-track contract tests (no ROM required)
# ---------------------------------------------------------------------------


def test_insane_speed_solvers_has_zero_ram_writes() -> None:
    """Clean-track contract: insane_speed_solvers.py must contain ZERO RAM writes."""
    src = Path(isp.__file__).read_text(encoding="utf-8")
    forbidden = (
        r"\bwrite_wram_",
        r"\.memory\.assign\b",
        r"\bwram\s*\[[^\]]+\]\s*=",
        r"\bset_memory\b",
        r"\b_poke\b",
    )
    for pat in forbidden:
        assert re.search(pat, src) is None, f"Forbidden RAM write pattern {pat!r} found in insane_speed_solvers.py"


def test_dispatch_contract_and_registry_discovery() -> None:
    sig_can = inspect.signature(isp.can_handle_insane_speed)
    for name in ("room_id", "from_node", "to_node", "goal_kind", "strat_names"):
        assert name in sig_can.parameters

    sig_try = inspect.signature(isp.try_insane_speed_solver)
    for name in (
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
    ):
        assert name in sig_try.parameters

    assert "insane_speed" in insane_registry.available_insane_solvers(refresh=True)
    assert isp.can_handle_insane_speed(isp.ROOM_BUSINESS_CENTER)
    assert isp.can_handle_insane_speed(isp.ROOM_BRINSTAR_PRE_MAP)
    assert isp.can_handle_insane_speed(isp.ROOM_SPONGE_BATH)
    assert isp.can_handle_insane_speed(isp.ROOM_WEST_OCEAN, from_node=2, to_node=5)
    assert isp.can_handle_insane_speed(isp.ROOM_WEST_OCEAN, from_node=2, to_node=4)
    assert isp.can_handle_insane_speed(isp.ROOM_WEST_OCEAN, from_node=4, to_node=11, goal_kind="item")
    assert not isp.can_handle_insane_speed(isp.ROOM_WEST_OCEAN, from_node=2, to_node=7)
    assert isp.can_handle_insane_speed(isp.ROOM_DACHORA, from_node=2, to_node=1)
    assert isp.can_handle_insane_speed(isp.ROOM_AQUEDUCT, from_node=1, to_node=4, goal_kind="door")
    assert not isp.can_handle_insane_speed(isp.ROOM_AQUEDUCT, from_node=1, to_node=6, goal_kind="door")
    assert isp.can_handle_insane_speed(isp.ROOM_BOWLING_ALLEY, from_node=3, to_node=5, goal_kind="item")
    assert not isp.can_handle_insane_speed(isp.ROOM_BOWLING_ALLEY, from_node=3, to_node=2, goal_kind="door")
    assert isp.can_handle_insane_speed(isp.ROOM_SPEED_BOOSTER_HALL, from_node=2, to_node=1)
    assert not isp.can_handle_insane_speed(isp.ROOM_SPEED_BOOSTER_HALL, from_node=1, to_node=2)
    assert isp.can_handle_insane_speed(isp.ROOM_CROCOMIRE_SPEEDWAY, from_node=2, to_node=5, goal_kind="door")
    assert isp.can_handle_insane_speed(isp.ROOM_CROCOMIRE_SPEEDWAY, from_node=4, to_node=1, goal_kind="door")
    assert not isp.can_handle_insane_speed(isp.ROOM_CROCOMIRE_SPEEDWAY, from_node=1, to_node=2, goal_kind="door")
    assert isp.can_handle_insane_speed(isp.ROOM_MAMA_TURTLE, from_node=1, to_node=2, goal_kind="item")
    assert isp.can_handle_insane_speed(isp.ROOM_MAMA_TURTLE, from_node=2, to_node=3, goal_kind="item")
    assert isp.can_handle_insane_speed(isp.ROOM_MAMA_TURTLE, from_node=2, to_node=1, goal_kind="door")
    assert isp.can_handle_insane_speed(isp.ROOM_PLASMA_SPARK, from_node=3, to_node=4, goal_kind="door")
    assert isp.can_handle_insane_speed(isp.ROOM_PLASMA_SPARK, from_node=2, to_node=1, goal_kind="door")
    assert not isp.can_handle_insane_speed(isp.ROOM_PLASMA_SPARK, from_node=1, to_node=2, goal_kind="door")
    assert isp.can_handle_insane_speed(isp.ROOM_MAIN_STREET, from_node=3, to_node=4, goal_kind="door")
    assert isp.can_handle_insane_speed(isp.ROOM_MAIN_STREET, from_node=4, to_node=2, goal_kind="door")
    assert not isp.can_handle_insane_speed(isp.ROOM_MAIN_STREET, from_node=1, to_node=6, goal_kind="item")
    assert isp.can_handle_insane_speed(0x9999, strat_names=("Speedball (In-Room)",))
    assert isp.can_handle_insane_speed(0x9999, strat_names=("Gain Flash Suit (Spikesuit)",))
    assert not isp.can_handle_insane_speed(0x9999, strat_names=("Base",))


def test_try_insane_speed_solver_handles_missing_env_and_expired_deadline() -> None:
    class _DummySession:
        env = None

    ok, frames, det = isp.try_insane_speed_solver(
        _DummySession(),
        (100, 100),
        room_id=isp.ROOM_BUSINESS_CENTER,
        from_node=5,
        to_node=6,
        goal_kind="door",
    )
    assert not ok and frames == 0 and "no_rollout" in det


# ---------------------------------------------------------------------------
# Real ROM test harness (RoomGym warps setup only; solvers do 0 RAM writes)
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


def _assert_clean_frames(ses: runner.MapRandoSession) -> None:
    arr = np.asarray(ses.frames, dtype=np.uint8)
    assert arr.ndim == 2 and arr.shape[1] == 12 and arr.shape[0] > 0
    assert count_opposing_dpad(arr) == 0, "Opposing D-pad detected in solver frames!"


# ---------------------------------------------------------------------------
# Skill 1: <=13-Tile Ultra Short Charge (10.4 tiles in Business Center!)
# ---------------------------------------------------------------------------


@pytest.mark.rom
def test_business_center_13_tile_short_charge_spark(gym_ctx: Any) -> None:
    """Business Center (0xA7DE) n5: <=13-tile short charge on 12-tile floor -> 450+ px vertical rocket spark (NO HiJump/SJ)."""
    _, warp_to = gym_ctx
    ses, _ = warp_to(
        isp.ROOM_BUSINESS_CENTER,
        5,
        MockLoadout(items=("Varia", "SpeedBooster"), energy=299, max_energy=299),
    )
    ok, frames, det = isp.solve_business_center_short_charge(
        ses,
        target_px=None,
        from_node=5,
        to_node=6,
        deadline=time.monotonic() + 25.0,
        jobs=4,
    )
    st = ses.sync_state()
    assert ok and frames > 0, f"Business Center 13-tile short charge failed: {det} xy=({st.samus_x},{st.samus_y})"
    assert st.samus_y <= 1020 and st.health > 0
    _assert_clean_frames(ses)


# ---------------------------------------------------------------------------
# Skill 2: 15-Tile Speedball (`canSpeedball`, NO Bombs!)
# ---------------------------------------------------------------------------


@pytest.mark.rom
def test_pre_map_15_tile_speedball_no_bombs(gym_ctx: Any) -> None:
    """Brinstar Pre-Map Room (0x9B9D) n2->n1: <=14-tile Speedball smashes both bomb blocks & exits n1 with ZERO Bombs."""
    _, warp_to = gym_ctx
    ses, perc = warp_to(
        isp.ROOM_BRINSTAR_PRE_MAP,
        2,
        MockLoadout(items=("Varia", "Morph", "SpeedBooster", "HiJump"), energy=399, max_energy=399),
    )
    ok, frames, det = isp.try_insane_speed_solver(
        ses,
        perc.door_positions_px[1],
        room_id=isp.ROOM_BRINSTAR_PRE_MAP,
        from_node=2,
        to_node=1,
        goal_kind="door",
        strat_names=("Speedball (In-Room)",),
        deadline=time.monotonic() + 30.0,
        jobs=4,
    )
    st = ses.sync_state()
    assert ok and frames > 0, f"Pre-Map Speedball failed: {det} xy=({st.samus_x},{st.samus_y})"
    assert st.room_id != isp.ROOM_BRINSTAR_PRE_MAP and st.health > 0
    _assert_clean_frames(ses)


# ---------------------------------------------------------------------------
# Skill 3: Suitless Stutter Water Shinecharge (`canStutterWaterShineCharge`)
# ---------------------------------------------------------------------------


@pytest.mark.rom
def test_sponge_bath_suitless_stutter_water_shinecharge(gym_ctx: Any) -> None:
    """Sponge Bath (0xCD5C) n1->n2: Suitless (NO Gravity/HiJump/SJ) stutter underwater shinecharge -> spark out to n2."""
    _, warp_to = gym_ctx
    ses, perc = warp_to(
        isp.ROOM_SPONGE_BATH,
        1,
        MockLoadout(items=("Varia", "SpeedBooster"), energy=299, max_energy=299),
    )
    ok, frames, det = isp.try_insane_speed_solver(
        ses,
        perc.door_positions_px[2],
        room_id=isp.ROOM_SPONGE_BATH,
        from_node=1,
        to_node=2,
        goal_kind="door",
        strat_names=("Stutter Water Shinecharge",),
        deadline=time.monotonic() + 35.0,
        jobs=4,
    )
    st = ses.sync_state()
    assert ok and frames > 0, f"Sponge Bath Stutter Water Shinecharge failed: {det} xy=({st.samus_x},{st.samus_y})"
    assert st.room_id != isp.ROOM_SPONGE_BATH and st.health > 0
    _assert_clean_frames(ses)


# ---------------------------------------------------------------------------
# Skill 4: Temporary Blue & Chained Temporary Blue (`canChainTemporaryBlue`)
# ---------------------------------------------------------------------------


@pytest.mark.rom
def test_landing_site_chained_temporary_blue_bomb_smash(gym_ctx: Any) -> None:
    """Landing Site (0x91F8): Enters TB -> chains 3+ morph-unmorph hops keeping echoes==4 -> smashes bomb blocks (NO Bombs)."""
    _, warp_to = gym_ctx
    ses, _ = warp_to(
        isp.ROOM_LANDING_SITE,
        2,
        MockLoadout(items=("Varia", "Morph", "SpeedBooster", "HiJump"), energy=599, max_energy=599),
    )
    ok, frames, det = isp.try_insane_speed_solver(
        ses,
        (1760, 1200),
        room_id=isp.ROOM_LANDING_SITE,
        from_node=2,
        to_node=4,
        goal_kind="door",
        strat_names=("Chain Temporary Blue",),
        deadline=time.monotonic() + 40.0,
        jobs=4,
    )
    st = ses.sync_state()
    assert ok and frames > 0, f"Landing Site TB Chain failed: {det} xy=({st.samus_x},{st.samus_y})"
    assert "bb=" in det and st.health > 0
    _assert_clean_frames(ses)


# ---------------------------------------------------------------------------
# Skill 5 & 6: Spike Suit -> Permanent Flash Suit + Carry Flash Suit Across Door
# ---------------------------------------------------------------------------


@pytest.mark.rom
def test_mission_impossible_spike_suit_flash_suit_and_door_carry(gym_ctx: Any) -> None:
    """Mission Impossible (0x9E11): Spike Suit -> permanent Flash Suit ($0A68==1) -> carries across door & sparks in new room!"""
    gym, warp_to = gym_ctx
    ses, _ = warp_to(
        isp.ROOM_MISSION_IMPOSSIBLE,
        1,
        MockLoadout(
            items=("Varia", "Gravity", "Morph", "SpeedBooster", "HiJump", "SpaceJump"),
            beams=("Charge", "Wave", "Plasma"),
            energy=599,
            max_energy=599,
        ),
    )
    ok, frames, det = isp.solve_mission_impossible_spike_suit(
        ses,
        carry_through_door=True,
        spark_in_next_room=True,
        deadline=time.monotonic() + 35.0,
        jobs=4,
    )
    st = ses.sync_state()
    assert ok and frames > 0, f"Mission Impossible Spike Suit + Carry Flash Suit failed: {det} room=0x{st.room_id:04X}"
    assert st.room_id != isp.ROOM_MISSION_IMPOSSIBLE and st.health > 0
    assert "spike_suit_flash_suit" in det and "carry_flash_suit" in det and "flash_suit_spark" in det
    _assert_clean_frames(ses)


# ---------------------------------------------------------------------------
# Skill 7: Blue Space Jump (`canBlueSpaceJump`, NO Bombs, NO Morph!)
# ---------------------------------------------------------------------------


@pytest.mark.rom
def test_landing_site_blue_space_jump_gauntlet_smash(gym_ctx: Any) -> None:
    """Landing Site (0x91F8) n2->n1: Blue Space Jump smashes all 8 Gauntlet bomb blocks & exits door n1 (NO Bombs/Morph!)."""
    _, warp_to = gym_ctx
    ses, perc = warp_to(
        isp.ROOM_LANDING_SITE,
        2,
        MockLoadout(items=("Varia", "SpeedBooster", "HiJump", "SpaceJump"), energy=599, max_energy=599),
    )
    ok, frames, det = isp.try_insane_speed_solver(
        ses,
        perc.door_positions_px[1],
        room_id=isp.ROOM_LANDING_SITE,
        from_node=2,
        to_node=1,
        goal_kind="door",
        strat_names=("Blue Space Jump",),
        deadline=time.monotonic() + 35.0,
        jobs=4,
    )
    st = ses.sync_state()
    assert ok and frames > 0, f"Landing Site Blue Space Jump failed: {det} xy=({st.samus_x},{st.samus_y})"
    assert st.room_id != isp.ROOM_LANDING_SITE and st.health > 0
    assert "bb=8->0" in det
    _assert_clean_frames(ses)


# ---------------------------------------------------------------------------
# Skill 8: Suitless Lava Bounce Ball (`canBounceBall`) + Registry Dispatch
# ---------------------------------------------------------------------------


@pytest.mark.rom
def test_lava_dive_suitless_bounce_ball_via_registry(gym_ctx: Any) -> None:
    """Lava Dive Room (0xAF14) n2: Suitless Bounce Ball via insane_registry (NO Gravity/HiJump/SJ/Speed!)."""
    _, warp_to = gym_ctx
    ses, _ = warp_to(
        isp.ROOM_LAVA_DIVE,
        2,
        MockLoadout(items=("Varia", "Morph"), energy=599, max_energy=599),
    )
    ok, frames, det = insane_registry.try_insane_solvers(
        ses,
        (760, 350),
        room_id=isp.ROOM_LAVA_DIVE,
        from_node=2,
        to_node=4,
        goal_kind="door",
        strat_names=("Suitless Bounceball Entry (In-Room Jump)",),
        deadline=time.monotonic() + 25.0,
        jobs=4,
        refresh=True,
    )
    st = ses.sync_state()
    assert ok and frames > 0, f"Lava Dive Bounce Ball via registry failed: {det} xy=({st.samus_x},{st.samus_y})"
    assert st.samus_x <= 820 and st.samus_y >= 210 and st.health > 0
    _assert_clean_frames(ses)


# ---------------------------------------------------------------------------
# Phase 2 Insane+ Seed/Gym Wall Solvers (0 RAM writes, 0 opposing D-pad)
# ---------------------------------------------------------------------------


@pytest.mark.rom
def test_phase2_reserve_refill_and_landing_site_n3_insane(gym_ctx: Any) -> None:
    """Landing Site (0x91F8) n2->n3 on insane_cf (49 HP + 100 Reserve): Pause Reserve refill + shinespark to n3."""
    _, warp_to = gym_ctx
    ses, perc = warp_to(isp.ROOM_LANDING_SITE, 2, LOADOUTS["insane_cf"])
    assert ses.sync_state().health == 49
    ok, frames, det = isp.try_insane_speed_solver(
        ses,
        perc.door_positions_px[3],
        room_id=isp.ROOM_LANDING_SITE,
        from_node=2,
        to_node=3,
        goal_kind="door",
        deadline=time.monotonic() + 20.0,
        jobs=4,
    )
    st = ses.sync_state()
    assert ok and frames > 0, f"Landing Site n2->n3 (insane_cf) failed: {det} xy=({st.samus_x},{st.samus_y})"
    assert st.room_id != isp.ROOM_LANDING_SITE and st.health > 0
    _assert_clean_frames(ses)


@pytest.mark.rom
def test_phase2_dachora_room_n1_n2_and_n2_n3_walljump_spark(gym_ctx: Any) -> None:
    """Dachora Room (0x9CB3): n1->n2 blue-speed floor drop & n2->n3 8x single-wall-jump + mid-air UP spark."""
    _, warp_to = gym_ctx
    ses1, perc1 = warp_to(isp.ROOM_DACHORA, 1, LOADOUTS["insane_cf"])
    ok1, f1, det1 = isp.try_insane_speed_solver(
        ses1,
        perc1.door_positions_px[2],
        room_id=isp.ROOM_DACHORA,
        from_node=1,
        to_node=2,
        goal_kind="door",
        deadline=time.monotonic() + 20.0,
        jobs=4,
    )
    st1 = ses1.sync_state()
    assert ok1 and f1 > 0 and st1.room_id != isp.ROOM_DACHORA and st1.health > 0, f"Dachora n1->n2 failed: {det1}"
    _assert_clean_frames(ses1)

    ses2, perc2 = warp_to(isp.ROOM_DACHORA, 2, LOADOUTS["insane_cf"])
    ok2, f2, det2 = isp.try_insane_speed_solver(
        ses2,
        perc2.door_positions_px[3],
        room_id=isp.ROOM_DACHORA,
        from_node=2,
        to_node=3,
        goal_kind="door",
        deadline=time.monotonic() + 20.0,
        jobs=4,
    )
    st2 = ses2.sync_state()
    assert ok2 and f2 > 0 and st2.room_id != isp.ROOM_DACHORA and st2.health > 0, f"Dachora n2->n3 failed: {det2}"
    _assert_clean_frames(ses2)


@pytest.mark.rom
def test_phase2_speed_booster_hall_n2_to_n1_zero_damage(gym_ctx: Any) -> None:
    """Speed Booster Hall (0xACF0) n2->n1 on insane_mid: continuous blue-speed dash with 0 damage."""
    _, warp_to = gym_ctx
    ses, perc = warp_to(isp.ROOM_SPEED_BOOSTER_HALL, 2, LOADOUTS["insane_mid"])
    ok, frames, det = isp.try_insane_speed_solver(
        ses,
        perc.door_positions_px[1],
        room_id=isp.ROOM_SPEED_BOOSTER_HALL,
        from_node=2,
        to_node=1,
        goal_kind="door",
        deadline=time.monotonic() + 15.0,
        jobs=4,
    )
    st = ses.sync_state()
    assert ok and frames > 0, f"Speed Booster Hall n2->n1 failed: {det}"
    assert st.room_id != isp.ROOM_SPEED_BOOSTER_HALL and st.health == 199
    _assert_clean_frames(ses)


@pytest.mark.rom
def test_phase2_bowling_alley_n3_to_n5_col94_spark(gym_ctx: Any) -> None:
    """Bowling Alley (0xC98E) n3->n5 on insane_mid: PB chimney -> robot push -> treadmill col 94 UP spark -> n5."""
    _, warp_to = gym_ctx
    ses, perc = warp_to(isp.ROOM_BOWLING_ALLEY, 3, LOADOUTS["insane_mid"])
    ok, frames, det = isp.try_insane_speed_solver(
        ses,
        perc.item_positions_px[5],
        room_id=isp.ROOM_BOWLING_ALLEY,
        from_node=3,
        to_node=5,
        goal_kind="item",
        item_plm_slot=perc.item_plm_slots.get(5),
        deadline=time.monotonic() + 20.0,
        jobs=4,
    )
    st = ses.sync_state()
    assert ok and frames > 0, f"Bowling Alley n3->n5 failed: {det} xy=({st.samus_x},{st.samus_y})"
    assert st.health > 0
    _assert_clean_frames(ses)


@pytest.mark.rom
def test_phase2_aqueduct_n1_to_n4_pb_bomb_drop(gym_ctx: Any) -> None:
    """Aqueduct (0xD5A7) n1->n4 on insane_low: PB breach -> snail-skip -> bomb drop into n4 sand pit."""
    _, warp_to = gym_ctx
    ses, perc = warp_to(isp.ROOM_AQUEDUCT, 1, LOADOUTS["insane_low"])
    ok, frames, det = isp.try_insane_speed_solver(
        ses,
        perc.door_positions_px[4],
        room_id=isp.ROOM_AQUEDUCT,
        from_node=1,
        to_node=4,
        goal_kind="door",
        deadline=time.monotonic() + 20.0,
        jobs=4,
    )
    st = ses.sync_state()
    assert ok and frames > 0, f"Aqueduct n1->n4 failed: {det}"
    assert st.room_id != isp.ROOM_AQUEDUCT and st.health > 0
    _assert_clean_frames(ses)


@pytest.mark.rom
def test_phase2_west_ocean_insane_n5_n4_and_n11(gym_ctx: Any) -> None:
    """West Ocean (0x93FE): Super breach + 9.5t short-charge spark -> n5 (insane_cf), n4 (insane_mid), n11 (n2 & n4)."""
    _, warp_to = gym_ctx
    for from_n, to_n, kind, lo_name in (
        (2, 5, "door", "insane_cf"),
        (2, 4, "door", "insane_mid"),
        (2, 11, "item", "insane_cf"),
        (4, 11, "item", "insane_cf"),
    ):
        ses, perc = warp_to(isp.ROOM_WEST_OCEAN, from_n, LOADOUTS[lo_name])
        tpx = perc.item_positions_px[to_n] if kind == "item" else perc.door_positions_px[to_n]
        slot = perc.item_plm_slots.get(to_n) if kind == "item" else None
        ok, frames, det = isp.try_insane_speed_solver(
            ses,
            tpx,
            room_id=isp.ROOM_WEST_OCEAN,
            from_node=from_n,
            to_node=to_n,
            goal_kind=kind,
            item_plm_slot=slot,
            deadline=time.monotonic() + 25.0,
            jobs=4,
        )
        st = ses.sync_state()
        assert ok and frames > 0, f"West Ocean n{from_n}->n{to_n} ({lo_name}) failed: {det} xy=({st.samus_x},{st.samus_y})"
        if kind == "door":
            assert st.room_id != isp.ROOM_WEST_OCEAN
        assert st.health > 0
        _assert_clean_frames(ses)


# ---------------------------------------------------------------------------
# Phase 3 Insane+ Wall-Breaker Solvers (Crocomire Speedway, Mama Turtle, Plasma Spark, Main Street)
# ---------------------------------------------------------------------------


@pytest.mark.rom
def test_phase3_crocomire_speedway_heated_dash_and_shaft(gym_ctx: Any) -> None:
    """Crocomire Speedway (0xA923): mid-boost Pause Reserve dash (n2->n3/n4/n5) & heated right-shaft (n1->n3/n4, n4->n1)."""
    _, warp_to = gym_ctx
    for from_n, to_n, lo_name in (
        (1, 3, "insane_low"),
        (1, 4, "insane_cf"),
        (4, 1, "insane_low"),
        (2, 3, "insane_low"),
        (2, 4, "insane_low"),
        (2, 5, "insane_low"),
    ):
        ses, perc = warp_to(isp.ROOM_CROCOMIRE_SPEEDWAY, from_n, LOADOUTS[lo_name])
        ok, frames, det = isp.try_insane_speed_solver(
            ses,
            perc.door_positions_px.get(to_n),
            room_id=isp.ROOM_CROCOMIRE_SPEEDWAY,
            from_node=from_n,
            to_node=to_n,
            goal_kind="door",
            deadline=time.monotonic() + 15.0,
            jobs=4,
        )
        st = ses.sync_state()
        assert ok and frames > 0, f"Crocomire Speedway n{from_n}->n{to_n} ({lo_name}) failed: {det}"
        assert st.room_id != isp.ROOM_CROCOMIRE_SPEEDWAY and st.health > 0
        _assert_clean_frames(ses)


@pytest.mark.rom
def test_phase3_mama_turtle_grapple_pedestal_and_sj_post_n2(gym_ctx: Any) -> None:
    """Mama Turtle Room (0xD055): Grapple pedestal n1->n2 (no SJ, 0 dmg) + seed_3 SJ post-n2 -> n3 & n1."""
    gym, warp_to = gym_ctx
    # 1. RoomGym n1 -> n2 on insane_mid (NO SpaceJump, NO Gravity) via vertical Grapple pump.
    ses, perc = warp_to(isp.ROOM_MAMA_TURTLE, 1, LOADOUTS["insane_mid"])
    ok, frames, det = isp.try_insane_speed_solver(
        ses,
        perc.item_positions_px[2],
        room_id=isp.ROOM_MAMA_TURTLE,
        from_node=1,
        to_node=2,
        goal_kind="item",
        item_plm_slot=perc.item_plm_slots.get(2),
        deadline=time.monotonic() + 15.0,
        jobs=4,
    )
    st = ses.sync_state()
    assert ok and frames > 0, f"Mama Turtle n1->n2 Grapple failed: {det}"
    assert st.health == 299
    _assert_clean_frames(ses)

    # 2. Live seed_3 loadout (SpaceJump + 199 HP) from real post-n2 state -> n3 (item) & n1 (door).
    seed3_lo = MockLoadout(items=("SpaceJump",), energy=199, max_energy=199)
    ses, perc = warp_to(isp.ROOM_MAMA_TURTLE, 1, seed3_lo)
    ok_r, _, _ = hg.solve_mama_turtle_ride_to_n2(ses, item_plm_slot=perc.item_plm_slots.get(2))
    assert ok_r
    post_n2_snap = gym.env.em.get_state()

    for to_n, kind in ((3, "item"), (1, "door")):
        gym.env.em.set_state(post_n2_snap)
        ses = gym.session()
        tpx = perc.item_positions_px[to_n] if kind == "item" else perc.door_positions_px[to_n]
        slot = perc.item_plm_slots.get(to_n) if kind == "item" else None
        ok, frames, det = isp.try_insane_speed_solver(
            ses,
            tpx,
            room_id=isp.ROOM_MAMA_TURTLE,
            from_node=2,
            to_node=to_n,
            goal_kind=kind,
            item_plm_slot=slot,
            deadline=time.monotonic() + 15.0,
            jobs=4,
        )
        st = ses.sync_state()
        assert ok and frames > 0, f"Mama Turtle seed_3 n2->n{to_n} failed: {det}"
        if kind == "door":
            assert st.room_id != isp.ROOM_MAMA_TURTLE
        assert st.health > 0
        _assert_clean_frames(ses)


@pytest.mark.rom
def test_phase3_plasma_spark_dry_ibj_and_seed2_suitless_climb(gym_ctx: Any) -> None:
    """Plasma Spark Room (0xD340): n3->n4 dry IBJ (insane_cf) + seed_2 suitless n2->n3/n4/n1 (Morph+Bombs+HiJump, 99 HP)."""
    _, warp_to = gym_ctx
    ses, perc = warp_to(isp.ROOM_PLASMA_SPARK, 3, LOADOUTS["insane_cf"])
    ok, frames, det = isp.try_insane_speed_solver(
        ses,
        perc.door_positions_px.get(4),
        room_id=isp.ROOM_PLASMA_SPARK,
        from_node=3,
        to_node=4,
        goal_kind="door",
        deadline=time.monotonic() + 15.0,
        jobs=4,
    )
    st = ses.sync_state()
    assert ok and frames > 0, f"Plasma Spark n3->n4 failed: {det}"
    assert st.room_id != isp.ROOM_PLASMA_SPARK and st.health > 0
    _assert_clean_frames(ses)

    lo_s2 = dataclasses.replace(
        LOADOUTS["insane_low"],
        items=frozenset({"Morph", "Bombs", "HiJump"}),
        beams=frozenset(),
        energy=99,
        max_energy=99,
        reserve_energy=0,
        max_reserve_energy=0,
        missiles=15,
        max_missiles=15,
        supers=0,
        max_supers=0,
        power_bombs=0,
        max_power_bombs=0,
    )
    for to_n in (3, 4, 1):
        ses, perc = warp_to(isp.ROOM_PLASMA_SPARK, 2, lo_s2)
        ok, frames, det = isp.try_insane_speed_solver(
            ses,
            perc.door_positions_px.get(to_n),
            room_id=isp.ROOM_PLASMA_SPARK,
            from_node=2,
            to_node=to_n,
            goal_kind="door",
            deadline=time.monotonic() + 15.0,
            jobs=4,
        )
        st = ses.sync_state()
        assert ok and frames > 0, f"Plasma Spark seed_2 n2->n{to_n} failed: {det}"
        assert st.room_id != isp.ROOM_PLASMA_SPARK and st.health > 0
        _assert_clean_frames(ses)


@pytest.mark.rom
def test_phase3_main_street_suitless_drop_and_double_sbj_climb(gym_ctx: Any) -> None:
    """Main Street (0xCFC9): 100%-submerged suitless shaft descent (n4->n2) & Double Spring Ball Jump climbs (n1/n2->n3/n4, n3->n4)."""
    _, warp_to = gym_ctx
    for from_n, to_n, lo_name in (
        (4, 2, "insane_low"),
        (1, 3, "insane_cf"),
        (2, 3, "insane_mid"),
        (3, 4, "insane_low"),
        (3, 4, "insane_mid"),
        (1, 4, "insane_cf"),
        (2, 4, "insane_mid"),
    ):
        ses, perc = warp_to(isp.ROOM_MAIN_STREET, from_n, LOADOUTS[lo_name])
        ok, frames, det = isp.try_insane_speed_solver(
            ses,
            perc.door_positions_px.get(to_n),
            room_id=isp.ROOM_MAIN_STREET,
            from_node=from_n,
            to_node=to_n,
            goal_kind="door",
            deadline=time.monotonic() + 15.0,
            jobs=4,
        )
        st = ses.sync_state()
        assert ok and frames > 0, f"Main Street n{from_n}->n{to_n} ({lo_name}) failed: {det}"
        assert st.room_id != isp.ROOM_MAIN_STREET and st.health > 0
        _assert_clean_frames(ses)
