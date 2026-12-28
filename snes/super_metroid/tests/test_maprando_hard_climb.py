"""Unit and real-ROM tests for Map Rando Hard climb, IBJ, Spring Ball, and frozen-enemy solvers."""

from __future__ import annotations

from collections import defaultdict
import inspect
from pathlib import Path
import time
from types import SimpleNamespace

import numpy as np
import pytest

from retro_harness.actions import buttons, idle_action
from super_metroid import ram
from super_metroid.maprando import hard_climb_solvers as hcs
from super_metroid.maprando import reactive_nav, runner, skills
from super_metroid.maprando.gym import DEFAULT_ROM, LOADOUTS, RoomGym
from super_metroid.maprando.skill_index import MockLoadout


# ---------------------------------------------------------------------------
# Offline unit tests (no ROM required)
# ---------------------------------------------------------------------------


def _put_u16(buf: np.ndarray, addr: int, val: int) -> None:
    buf[addr] = val & 0xFF
    buf[addr + 1] = (val >> 8) & 0xFF


def test_zero_ram_writes_in_hard_climb_solvers() -> None:
    """Enforce Clean contract: hard_climb_solvers.py must never write WRAM."""
    src = Path(inspect.getfile(hcs)).read_text(encoding="utf-8")
    forbidden = (
        "write_wram_",
        ".memory.assign",
        "env.wram[",
        "ram_buf[",
        "set_ram(",
    )
    for token in forbidden:
        assert token not in src, f"Forbidden RAM write token {token!r} found in hard_climb_solvers.py"


def test_bomb_slots_and_projectile_count_parsing() -> None:
    buf = np.zeros(0x2000, dtype=np.uint8)
    _put_u16(buf, hcs._ADDR_PROJ_COUNT, 2)
    # Slot 5: armed morph bomb with fuse 8 at (456, 620)
    _put_u16(buf, hcs._ADDR_PROJ_TYPE + 10, hcs._PROJ_TYPE_MORPH_BOMB)
    _put_u16(buf, hcs._ADDR_PROJ_TIMER + 10, 8)
    _put_u16(buf, hcs._ADDR_PROJ_X + 10, 456)
    _put_u16(buf, hcs._ADDR_PROJ_Y + 10, 620)
    # Slot 6: exploding morph bomb at (456, 650)
    _put_u16(buf, hcs._ADDR_PROJ_TYPE + 12, hcs._PROJ_TYPE_MORPH_BOMB_BLAST)
    _put_u16(buf, hcs._ADDR_PROJ_TIMER + 12, 0)
    _put_u16(buf, hcs._ADDR_PROJ_X + 12, 456)
    _put_u16(buf, hcs._ADDR_PROJ_Y + 12, 650)

    assert hcs.projectile_count_from_ram(buf) == 2
    slots = hcs.bomb_slots_from_ram(buf)
    assert len(slots) == 2
    assert slots[0] == hcs.BombSlot(slot=5, proj_type=0x0500, fuse=8, x=456, y=620)
    assert slots[0].armed and not slots[0].exploding
    assert slots[1].exploding and not slots[1].armed
    assert hcs.bomb_slots_from_ram(None) == ()
    assert hcs.projectile_count_from_ram(None) == 0


def test_can_handle_hard_climb_rooms_and_strat_names() -> None:
    for rid in hcs.HARD_CLIMB_ROOMS:
        assert hcs.can_handle_hard_climb(room_id=rid)

    for strat in (
        "canIBJ",
        "IBJ with Power Bomb",
        "Ceiling Item Jump Into IBJ",
        "Horizontal Bomb Jump",
        "canSpringBallJumpMidAir",
        "Wall Jump Instant Morph",
        "Top Item Frozen Sova",
        "Mochtroid Ice Clip",
        "Top Door Snailstep",
        "Walljump Climb Using the Kamer",
        "Alcatraz Escape",
        "Return Through Crumble Blocks",
        "Sunken 1-Tile Wide Wall Climb",
        "Crouch Jump Down Grab",
        "Two Tile Squeeze",
    ):
        assert hcs.can_handle_hard_climb(room_id=0xFFFF, strat_names=(strat,)), strat

    assert not hcs.can_handle_hard_climb(room_id=0xFFFF, strat_names=("Base",))


def test_try_hard_climb_solver_guards_room_and_deadline() -> None:
    fake_ses = SimpleNamespace(
        state=SimpleNamespace(room_id=0x91F8, health=99, morph_ball=False, equipped_items=0, collected_items=0),
        frame=0,
        frames=[],
        env=SimpleNamespace(em=SimpleNamespace(get_state=lambda: b"snap", set_state=lambda _b: None)),
    )
    ok, used, det = hcs.try_hard_climb_solver(
        fake_ses, (100, 100), room_id=0xB283, from_node=1, to_node=3, goal_kind="item"
    )
    assert (ok, used, det) == (False, 0, "room_id_mismatch")

    ok2, used2, det2 = hcs.try_hard_climb_solver(
        fake_ses,
        (100, 100),
        room_id=0x91F8,
        deadline=time.monotonic() - 1.0,
    )
    assert (ok2, used2, det2) == (False, 0, "deadline_exceeded")


# ---------------------------------------------------------------------------
# Real ROM test harness (RoomGym warps on seed_5)
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def rom_gym() -> tuple[RoomGym, dict[int, list[int]]]:
    if not DEFAULT_ROM.exists():
        pytest.skip(f"Map Rando ROM not present: {DEFAULT_ROM}")
    gym = RoomGym(DEFAULT_ROM)
    by_dst: dict[int, list[int]] = defaultdict(list)
    for ptr in gym.door_ptrs():
        base = 0x10000 + (ptr & 0xFFFF)
        dst = int.from_bytes(gym.rom_bytes[base : base + 2], "little")
        by_dst[dst].append(ptr)
    yield gym, by_dst
    gym.env.close()


def _warp_room_node(
    rom_gym: tuple[RoomGym, dict[int, list[int]]],
    room_id: int,
    node_id: int,
    loadout: MockLoadout,
) -> tuple[runner.MapRandoSession, runner.RoomPerception]:
    gym, by_dst = rom_gym
    for ptr in by_dst.get(room_id, ()):
        if gym.warp(ptr, loadout):
            perc = runner.perceive_room(gym.env, gym.logic)
            if perc.room_id == room_id and perc.node_id == node_id:
                return gym.session(), perc
    pytest.fail(f"Could not warp to room 0x{room_id:04X} node {node_id} on {gym.rom}")


# ---------------------------------------------------------------------------
# Category 1: Vertical IBJ (canIBJ / canLongIBJ / JumpIntoIBJ / PowerBombMidIBJ)
#             & Horizontal Bomb Jump (canBombHorizontally, Golden Torizo)
# ---------------------------------------------------------------------------


@pytest.mark.rom
def test_rom_vertical_ibj_long_climb_red_tower(rom_gym: tuple[RoomGym, dict[int, list[int]]]) -> None:
    ses, _ = _warp_room_node(rom_gym, 0xA253, 4, LOADOUTS["morph"])
    for _ in range(90):
        if abs(int(ses.state.samus_x) - 130) <= 4:
            break
        ses.step(buttons("LEFT" if int(ses.state.samus_x) > 130 else "RIGHT"), "align")
    y0 = int(ses.state.samus_y)
    ok, used, det = hcs.perform_vertical_ibj(
        ses,
        target_y=y0 - 380,
        target_x=130,
        x_tol=2,
        max_frames=950,
        deadline=time.monotonic() + 20.0,
    )
    assert ok, f"Long IBJ failed: {det}, end_y={ses.state.samus_y} (start={y0})"
    assert int(ses.state.samus_y) <= y0 - 380
    assert used > 0


@pytest.mark.rom
def test_rom_golden_torizo_hbj_both_ways(rom_gym: tuple[RoomGym, dict[int, list[int]]]) -> None:
    lo = MockLoadout(items=("Varia", "Morph", "Bombs"), energy=299, max_energy=299)
    ses, perc = _warp_room_node(rom_gym, hcs.ROOM_GOLDEN_TORIZO, 1, lo)
    ib0 = hcs.item_bits_snapshot(ses.env)

    # n1 -> n3 (collect Top Left Item across 6-tile crumble pit with Morph+Bombs ONLY)
    ok1, _, det1 = hcs.try_hard_climb_solver(
        ses,
        perc.item_positions_px[3],
        room_id=hcs.ROOM_GOLDEN_TORIZO,
        from_node=1,
        to_node=3,
        goal_kind="item",
        strat_names=("Bomb Boost to Left Item", "Horizontal Bomb Jump"),
        item_plm_slot=perc.item_plm_slots.get(3),
        deadline=time.monotonic() + 20.0,
    )
    assert ok1, f"GT HBJ n1->n3 failed: {det1}"
    assert hcs.item_bits_snapshot(ses.env) != ib0, "GT n3 item bit not set"

    # n3 -> n1 (HBJ back across crumble pit and exit through Left Door n1)
    ok2, _, det2 = hcs.try_hard_climb_solver(
        ses,
        perc.door_positions_px[1],
        room_id=hcs.ROOM_GOLDEN_TORIZO,
        from_node=3,
        to_node=1,
        goal_kind="door",
        strat_names=("Bomb Boost from Left Item", "Horizontal Bomb Jump"),
        deadline=time.monotonic() + 20.0,
    )
    assert ok2, f"GT HBJ n3->n1 failed: {det2}"
    assert int(ses.state.room_id) != hcs.ROOM_GOLDEN_TORIZO or int(ses.state.door_transition) != 0


# ---------------------------------------------------------------------------
# Category 2: Mid-Air Spring Ball, JumpIntoIBJ, PowerBombMidIBJ
# ---------------------------------------------------------------------------


@pytest.mark.rom
def test_rom_midair_spring_ball_height_and_blue_brinstar_n3(rom_gym: tuple[RoomGym, dict[int, list[int]]]) -> None:
    # 1. Verify raw Mid-Air Spring Ball vertical gain (> 200 px, > 12.5 tiles without HiJump/SpaceJump!)
    lo_sb = MockLoadout(items=("Morph", "SpringBall"), energy=199, max_energy=199)
    ses_rt, _ = _warp_room_node(rom_gym, 0xA253, 4, lo_sb)
    for _ in range(90):
        if abs(int(ses_rt.state.samus_x) - 130) <= 4:
            break
        ses_rt.step(buttons("LEFT" if int(ses_rt.state.samus_x) > 130 else "RIGHT"), "align")
    y0 = int(ses_rt.state.samus_y)
    ok_h, _, det_h = hcs.perform_midair_spring_ball_jump(
        ses_rt,
        target_y=y0 - 205,
        jump_hold_frames=2,
        gs18_a_delay=4,
        steer_x=130,
        deadline=time.monotonic() + 15.0,
    )
    assert ok_h, f"Mid-Air Spring Ball height gain failed: {det_h}"

    # 2. Verify Blue Brinstar E-Tank n1 -> n3 with Morph+SpringBall ONLY!
    ses, perc = _warp_room_node(rom_gym, hcs.ROOM_BLUE_BRINSTAR_ETANK, 1, lo_sb)
    ib0 = hcs.item_bits_snapshot(ses.env)
    ok, _, det = hcs.try_hard_climb_solver(
        ses,
        perc.item_positions_px[3],
        room_id=hcs.ROOM_BLUE_BRINSTAR_ETANK,
        from_node=1,
        to_node=3,
        goal_kind="item",
        strat_names=("canSpringBallJumpMidAir",),
        item_plm_slot=perc.item_plm_slots.get(3),
        deadline=time.monotonic() + 20.0,
    )
    assert ok, f"Blue Brinstar n1->n3 Mid-Air Spring Ball failed: {det}"
    assert hcs.item_bits_snapshot(ses.env) != ib0


@pytest.mark.rom
def test_rom_blue_brinstar_n3_jump_into_ibj_and_pb_mid_ibj(rom_gym: tuple[RoomGym, dict[int, list[int]]]) -> None:
    lo_pb = MockLoadout(items=("Morph", "Bombs"), energy=199, max_energy=199, power_bombs=5, max_power_bombs=5)

    # 1. JumpIntoIBJ (Morph+Bombs ONLY, no PB used!)
    ses1, perc1 = _warp_room_node(
        rom_gym, hcs.ROOM_BLUE_BRINSTAR_ETANK, 1, MockLoadout(items=("Morph", "Bombs"), energy=199, max_energy=199)
    )
    ib1 = hcs.item_bits_snapshot(ses1.env)
    ok1, _, det1 = hcs.try_hard_climb_solver(
        ses1,
        perc1.item_positions_px[3],
        room_id=hcs.ROOM_BLUE_BRINSTAR_ETANK,
        from_node=1,
        to_node=3,
        goal_kind="item",
        strat_names=("Ceiling Item Jump Into IBJ",),
        item_plm_slot=perc1.item_plm_slots.get(3),
        deadline=time.monotonic() + 25.0,
    )
    assert ok1 and hcs.item_bits_snapshot(ses1.env) != ib1, f"JumpIntoIBJ failed: {det1}"

    # 2. PowerBombMidIBJ (Morph+Bombs+PB!)
    ses2, perc2 = _warp_room_node(rom_gym, hcs.ROOM_BLUE_BRINSTAR_ETANK, 1, lo_pb)
    ib2 = hcs.item_bits_snapshot(ses2.env)
    ok2, _, det2 = hcs.try_hard_climb_solver(
        ses2,
        perc2.item_positions_px[3],
        room_id=hcs.ROOM_BLUE_BRINSTAR_ETANK,
        from_node=1,
        to_node=3,
        goal_kind="item",
        strat_names=("IBJ with Power Bomb",),
        item_plm_slot=perc2.item_plm_slots.get(3),
        deadline=time.monotonic() + 25.0,
    )
    assert ok2 and hcs.item_bits_snapshot(ses2.env) != ib2, f"PowerBombMidIBJ failed: {det2}"


# ---------------------------------------------------------------------------
# Category 3: Frozen-Enemy Climbing & Snail / Mochtroid / Kamer Notables
# ---------------------------------------------------------------------------


@pytest.mark.rom
def test_rom_crumble_shaft_frozen_sova(rom_gym: tuple[RoomGym, dict[int, list[int]]]) -> None:
    lo = MockLoadout(items=("Varia",), beams=("Ice",), energy=199, max_energy=199)
    ses, perc = _warp_room_node(rom_gym, hcs.ROOM_CRUMBLE_SHAFT, 1, lo)
    ib0 = hcs.item_bits_snapshot(ses.env)
    ok, _, det = hcs.try_hard_climb_solver(
        ses,
        perc.item_positions_px[3],
        room_id=hcs.ROOM_CRUMBLE_SHAFT,
        from_node=1,
        to_node=3,
        goal_kind="item",
        strat_names=("Top Item Frozen Sova",),
        item_plm_slot=perc.item_plm_slots.get(3),
        deadline=time.monotonic() + 25.0,
    )
    assert ok, f"Crumble Shaft Frozen Sova failed: {det}"
    assert hcs.item_bits_snapshot(ses.env) != ib0


@pytest.mark.rom
def test_rom_double_chamber_kamer_climb(rom_gym: tuple[RoomGym, dict[int, list[int]]]) -> None:
    lo = MockLoadout(items=("Varia",), energy=199, max_energy=199)
    ses, perc = _warp_room_node(rom_gym, hcs.ROOM_DOUBLE_CHAMBER, 2, lo)
    ok, _, det = hcs.try_hard_climb_solver(
        ses,
        perc.door_positions_px[1],
        room_id=hcs.ROOM_DOUBLE_CHAMBER,
        from_node=2,
        to_node=1,
        goal_kind="door",
        strat_names=("Walljump Climb Using the Kamer",),
        deadline=time.monotonic() + 30.0,
        jobs=4,
    )
    assert ok, f"Double Chamber Kamer climb failed: {det}"
    assert int(ses.state.room_id) != hcs.ROOM_DOUBLE_CHAMBER or int(ses.state.door_transition) != 0


@pytest.mark.rom
def test_rom_botwoon_hallway_mochtroid_ice_clip(rom_gym: tuple[RoomGym, dict[int, list[int]]]) -> None:
    lo = MockLoadout(items=("Gravity", "HiJump"), beams=("Ice",), energy=299, max_energy=299)
    ses1, perc1 = _warp_room_node(rom_gym, hcs.ROOM_BOTWOON_HALLWAY, 1, lo)
    ok1, _, det1 = hcs.try_hard_climb_solver(
        ses1,
        perc1.door_positions_px[2],
        room_id=hcs.ROOM_BOTWOON_HALLWAY,
        from_node=1,
        to_node=2,
        goal_kind="door",
        strat_names=("Mochtroid Ice Clip (Left to Right)",),
        deadline=time.monotonic() + 30.0,
        jobs=4,
    )
    assert ok1, f"Botwoon Hallway Mochtroid Ice Clip n1->n2 failed: {det1}"

    ses2, perc2 = _warp_room_node(rom_gym, hcs.ROOM_BOTWOON_HALLWAY, 2, lo)
    ok2, _, det2 = hcs.try_hard_climb_solver(
        ses2,
        perc2.door_positions_px[1],
        room_id=hcs.ROOM_BOTWOON_HALLWAY,
        from_node=2,
        to_node=1,
        goal_kind="door",
        strat_names=("Mochtroid Ice Clip (With Jump Assist)",),
        deadline=time.monotonic() + 30.0,
        jobs=4,
    )
    assert ok2, f"Botwoon Hallway Mochtroid Ice Clip n2->n1 failed: {det2}"


@pytest.mark.rom
def test_rom_aqueduct_top_door_snail_step(rom_gym: tuple[RoomGym, dict[int, list[int]]]) -> None:
    # Suitless Aqueduct n9 -> n6 Top Door Snail Step (no Gravity, no SpaceJump!)
    lo = MockLoadout(items=("HiJump",), energy=299, max_energy=299)
    ses, perc = _warp_room_node(rom_gym, hcs.ROOM_AQUEDUCT, 6, lo)
    # Land on n9 platform directly below n6 (165, 155)
    for _ in range(45):
        ses.step(buttons("RIGHT"), "seat_n9")
    for _ in range(55):
        ses.step(idle_action(), "settle_n9")
    ok, _, det = hcs.try_hard_climb_solver(
        ses,
        perc.door_positions_px[6],
        room_id=hcs.ROOM_AQUEDUCT,
        from_node=9,
        to_node=6,
        goal_kind="door",
        strat_names=("Top Door Snailstep",),
        deadline=time.monotonic() + 35.0,
    )
    assert ok, f"Aqueduct Top Door Snail Step failed: {det}"


# ---------------------------------------------------------------------------
# Category 4: Hard Wall-Jump & Crumble-Return Notables
# ---------------------------------------------------------------------------


@pytest.mark.rom
def test_rom_green_hill_zone_top_right_walljump(rom_gym: tuple[RoomGym, dict[int, list[int]]]) -> None:
    # ZERO items!
    ses, perc = _warp_room_node(rom_gym, hcs.ROOM_GREEN_HILL, 1, MockLoadout(items=(), energy=199, max_energy=199))
    ok, _, det = hcs.try_hard_climb_solver(
        ses,
        perc.door_positions_px[2],
        room_id=hcs.ROOM_GREEN_HILL,
        from_node=1,
        to_node=2,
        goal_kind="door",
        strat_names=("Wall Jump to Top Right Door",),
        deadline=time.monotonic() + 25.0,
    )
    assert ok, f"Green Hill Zone n1->n2 bare wall-jump failed: {det}"
    assert int(ses.state.room_id) != hcs.ROOM_GREEN_HILL or int(ses.state.door_transition) != 0


@pytest.mark.rom
def test_rom_parlor_alcatraz_escape(rom_gym: tuple[RoomGym, dict[int, list[int]]]) -> None:
    # Morph ONLY (no Bombs, no HiJump, no SpaceJump!)
    lo = MockLoadout(items=("Morph",), energy=199, max_energy=199)
    ses, _ = _warp_room_node(rom_gym, hcs.ROOM_PARLOR, 5, lo)
    ok, _, det = hcs.try_hard_climb_solver(
        ses,
        (760, 176),
        room_id=hcs.ROOM_PARLOR,
        from_node=5,
        to_node=8,
        goal_kind="region",
        strat_names=("Alcatraz Escape",),
        deadline=time.monotonic() + 35.0,
        jobs=4,
    )
    assert ok, f"Parlor Alcatraz Escape failed: {det}"
    assert int(ses.state.samus_x) <= 788 and int(ses.state.samus_y) <= 215


@pytest.mark.rom
def test_rom_fish_tank_top_left_direct_jump(rom_gym: tuple[RoomGym, dict[int, list[int]]]) -> None:
    # Fish Tank (0xD017) Top Left Direct Jump with Gravity (NO HiJump, NO SpaceJump, NO WallJump!)
    ses, perc = _warp_room_node(
        rom_gym, hcs.ROOM_FISH_TANK, 4, MockLoadout(items=("Gravity",), energy=299, max_energy=299)
    )
    reactive_nav.run_reactive_nav(
        ses,
        (212, 107),
        goal_kind="region",
        goal_radius_px=24.0,
        max_frames=480,
        restore_on_fail=False,
    )
    assert int(ses.state.samus_y) <= 170, f"Did not seat on n5: {ses.state.samus_x},{ses.state.samus_y}"
    ok, _, det = hcs.try_hard_climb_solver(
        ses,
        perc.door_positions_px[4],
        room_id=hcs.ROOM_FISH_TANK,
        from_node=5,
        to_node=4,
        goal_kind="door",
        strat_names=("Top Left Direct Jump with Gravity",),
        deadline=time.monotonic() + 25.0,
        jobs=4,
    )
    assert ok, f"Fish Tank [Gravity] n5->n4 failed: {det}"
    assert int(ses.state.room_id) != hcs.ROOM_FISH_TANK or int(ses.state.door_transition) != 0


@pytest.mark.rom
def test_rom_return_through_crumble_blocks_all_three(rom_gym: tuple[RoomGym, dict[int, list[int]]]) -> None:
    # 1. Blue Brinstar E-Tank (0x9F64 n4 -> n2, Morph+Bombs ONLY, no PB/SJ/HJ!)
    lo_bb = MockLoadout(items=("Morph", "Bombs"), energy=199, max_energy=199)
    ses_bb, perc_bb = _warp_room_node(rom_gym, hcs.ROOM_BLUE_BRINSTAR_ETANK, 2, lo_bb)
    for _ in range(120):
        if int(ses_bb.state.samus_x) >= 631:
            break
        ses_bb.step(buttons("RIGHT"), "bb_to_shaft")
    skills._morph_down(ses_bb)
    for f in range(260):
        if int(ses_bb.state.samus_y) >= 640:
            break
        dx = ("RIGHT",) if int(ses_bb.state.samus_x) < 631 else (("LEFT",) if int(ses_bb.state.samus_x) > 633 else ())
        btns = (*dx, "X") if (f % 45 == 0 and int(ses_bb.state.samus_y) < 165) else dx
        ses_bb.step(buttons(*btns) if btns else idle_action(), "bb_drop")
    skills._stand_up(ses_bb)
    for _ in range(120):
        if int(ses_bb.state.samus_x) >= 736:
            break
        ses_bb.step(buttons("RIGHT"), "bb_break_crumble")
    ok_bb, _, det_bb = hcs.try_hard_climb_solver(
        ses_bb,
        perc_bb.door_positions_px[2],
        room_id=hcs.ROOM_BLUE_BRINSTAR_ETANK,
        from_node=4,
        to_node=2,
        goal_kind="door",
        strat_names=("Return Through Crumble Blocks",),
        deadline=time.monotonic() + 25.0,
    )
    assert ok_bb, f"Blue Brinstar E-Tank crumble return failed: {det_bb}"

    # 2. Big Pink (0x9D19 n13 -> n4, Morph ONLY, no PB!)
    lo_m = MockLoadout(items=("Morph",), energy=199, max_energy=199)
    ses_bp, perc_bp = _warp_room_node(rom_gym, hcs.ROOM_BIG_PINK, 4, lo_m)
    skills._morph_down(ses_bp)
    for _ in range(120):
        if int(ses_bp.state.samus_y) >= 980 and int(ses_bp.state.samus_x) >= 624:
            break
        ses_bp.step(buttons("RIGHT"), "bp_break_crumble")
    skills._stand_up(ses_bp)
    for _ in range(30):
        if int(ses_bp.state.vertical_direction) == 0:
            break
        ses_bp.step(idle_action(), "bp_settle")
    ok_bp, _, det_bp = hcs.try_hard_climb_solver(
        ses_bp,
        perc_bp.door_positions_px[4],
        room_id=hcs.ROOM_BIG_PINK,
        from_node=13,
        to_node=4,
        goal_kind="door",
        strat_names=("Return Through Crumble Blocks",),
        deadline=time.monotonic() + 25.0,
    )
    assert ok_bp, f"Big Pink crumble return failed: {det_bp}"

    # 3. Hi-Jump E-Tank (0xAA41 n5 -> n2, Morph ONLY, no Bombs!)
    ses_hj, perc_hj = _warp_room_node(rom_gym, hcs.ROOM_HIJUMP_ETANK, 2, lo_m)
    for _ in range(220):
        st = ses_hj.state
        if int(st.samus_y) >= 180 and int(st.vertical_direction) == 0:
            break
        if 385 <= int(st.samus_x) <= 410 and int(st.vertical_direction) == 0:
            for _ in range(16):
                ses_hj.step(buttons("LEFT", "A"), "hj_hop_pedestal")
        elif int(st.samus_x) > 344:
            ses_hj.step(buttons("LEFT"), "hj_to_crumble")
        elif int(st.samus_x) < 340:
            ses_hj.step(buttons("RIGHT"), "hj_center_crumble")
        else:
            ses_hj.step(idle_action(), "hj_wait_crumble")
    assert int(ses_hj.state.samus_y) >= 176, f"Did not drop through crumble in Hi-Jump E-Tank: {ses_hj.state.samus_y}"
    ok_hj, _, det_hj = hcs.try_hard_climb_solver(
        ses_hj,
        perc_hj.door_positions_px[2],
        room_id=hcs.ROOM_HIJUMP_ETANK,
        from_node=5,
        to_node=2,
        goal_kind="door",
        strat_names=("Return Through Crumble Blocks",),
        deadline=time.monotonic() + 25.0,
    )
    assert ok_hj, f"Hi-Jump E-Tank crumble return failed: {det_hj}"


# ---------------------------------------------------------------------------
# Category 5: M9 Climb Walls & Space Gym Fails
# ---------------------------------------------------------------------------


@pytest.mark.rom
def test_rom_screw_attack_room_n1_to_n2_no_sj(rom_gym: tuple[RoomGym, dict[int, list[int]]]) -> None:
    lo = MockLoadout(items=("Varia", "Gravity", "Morph", "Bombs", "SpeedBooster"), beams=("Ice",), energy=99, max_energy=99)
    ses, perc = _warp_room_node(rom_gym, hcs.ROOM_SCREW_ATTACK, 1, lo)
    ok, _, det = hcs.try_hard_climb_solver(
        ses,
        perc.door_positions_px[2],
        room_id=hcs.ROOM_SCREW_ATTACK,
        from_node=1,
        to_node=2,
        goal_kind="door",
        strat_names=("Base", "Bomb", "Base"),
        deadline=time.monotonic() + 30.0,
        jobs=4,
    )
    assert ok, f"Screw Attack Room n1->n2 (no SJ) failed: {det}"


@pytest.mark.rom
def test_rom_worst_room_space_climb(rom_gym: tuple[RoomGym, dict[int, list[int]]]) -> None:
    ses, perc = _warp_room_node(rom_gym, hcs.ROOM_WORST_ROOM, 2, LOADOUTS["space"])
    ok, _, det = hcs.try_hard_climb_solver(
        ses,
        perc.door_positions_px[3],
        room_id=hcs.ROOM_WORST_ROOM,
        from_node=2,
        to_node=3,
        goal_kind="door",
        strat_names=("Base",),
        deadline=time.monotonic() + 180.0,
        jobs=4,
    )
    assert ok, f"Worst Room n2->n3 (space) failed: {det}"
    assert (
        int(ses.state.room_id) != hcs.ROOM_WORST_ROOM
        or int(ses.state.door_transition) != 0
        or int(ses.state.game_state) != ram.GS_ORDINARY
    )


# ---------------------------------------------------------------------------
# Wave 2.5 Hard RoomGym Climb Polish Regressions
# ---------------------------------------------------------------------------


@pytest.mark.rom
def test_rom_double_chamber_all_hard_edges(rom_gym: tuple[RoomGym, dict[int, list[int]]]) -> None:
    """Verify Double Chamber (0xADAD) n2->n1/n4/n3, n1->n4/n3, n3->n4/n1 on early + suitless."""
    for fn, tn, lo_name in (
        (2, 1, "early"),
        (2, 4, "early"),
        (2, 3, "early"),
        (1, 4, "early"),
        (3, 4, "early"),
        (3, 1, "early"),
        (3, 4, "suitless"),
    ):
        ses, perc = _warp_room_node(rom_gym, hcs.ROOM_DOUBLE_CHAMBER, fn, LOADOUTS[lo_name])
        gk = "item" if tn == 4 else "door"
        tpx = perc.item_positions_px[tn] if tn == 4 else perc.door_positions_px[tn]
        ib0 = hcs.item_bits_snapshot(ses.env) if gk == "item" else b""
        ok, _, det = hcs.try_hard_climb_solver(
            ses,
            tpx,
            room_id=hcs.ROOM_DOUBLE_CHAMBER,
            from_node=fn,
            to_node=tn,
            goal_kind=gk,
            deadline=time.monotonic() + 20.0,
            jobs=4,
        )
        assert ok, f"Double Chamber n{fn}->n{tn} [{lo_name}] failed: {det}"
        if gk == "item":
            assert hcs.item_bits_snapshot(ses.env) != ib0
        else:
            assert int(ses.state.room_id) != hcs.ROOM_DOUBLE_CHAMBER or int(ses.state.door_transition) != 0


@pytest.mark.rom
def test_rom_bubble_mountain_hard_ibj_routes(rom_gym: tuple[RoomGym, dict[int, list[int]]]) -> None:
    """Verify Bubble Mountain (0xACB3) n1->n6/n7, n3->n1, n4->n1/n6, n6->n1, n7->n1."""
    for fn, tn, lo_name in (
        (1, 6, "early"),
        (1, 7, "early"),
        (3, 1, "ice"),
        (4, 1, "early"),
        (6, 1, "early"),
        (7, 1, "suitless"),
    ):
        ses, perc = _warp_room_node(rom_gym, hcs.ROOM_BUBBLE_MOUNTAIN, fn, LOADOUTS[lo_name])
        ok, _, det = hcs.try_hard_climb_solver(
            ses,
            perc.door_positions_px[tn],
            room_id=hcs.ROOM_BUBBLE_MOUNTAIN,
            from_node=fn,
            to_node=tn,
            goal_kind="door",
            deadline=time.monotonic() + 20.0,
            jobs=4,
        )
        assert ok, f"Bubble Mountain n{fn}->n{tn} [{lo_name}] failed: {det}"
        assert int(ses.state.room_id) != hcs.ROOM_BUBBLE_MOUNTAIN or int(ses.state.door_transition) != 0


@pytest.mark.rom
def test_rom_halfie_climb_n3_sunken_and_oums(rom_gym: tuple[RoomGym, dict[int, list[int]]]) -> None:
    """Verify Halfie Climb (0xD913) n1/n2/n4->n3 using canSunkenTileWideWallClimb + Oum clearing."""
    for fn, lo_name in ((1, "early"), (2, "early"), (4, "early"), (2, "suitless")):
        ses, perc = _warp_room_node(rom_gym, hcs.ROOM_HALFIE_CLIMB, fn, LOADOUTS[lo_name])
        ok, _, det = hcs.try_hard_climb_solver(
            ses,
            perc.door_positions_px[3],
            room_id=hcs.ROOM_HALFIE_CLIMB,
            from_node=fn,
            to_node=3,
            goal_kind="door",
            deadline=time.monotonic() + 20.0,
            jobs=4,
        )
        assert ok, f"Halfie Climb n{fn}->n3 [{lo_name}] failed: {det}"
        assert int(ses.state.room_id) != hcs.ROOM_HALFIE_CLIMB or int(ses.state.door_transition) != 0


@pytest.mark.rom
def test_rom_screw_attack_n3_and_botwoon_suitless(rom_gym: tuple[RoomGym, dict[int, list[int]]]) -> None:
    """Verify Screw Attack Room (0xB6C1) n1/n2->n3 and Botwoon Hallway (0xD617) suitless n1->n2."""
    for fn in (1, 2):
        ses, perc = _warp_room_node(rom_gym, hcs.ROOM_SCREW_ATTACK, fn, LOADOUTS["early"])
        ok, _, det = hcs.try_hard_climb_solver(
            ses,
            perc.door_positions_px[3],
            room_id=hcs.ROOM_SCREW_ATTACK,
            from_node=fn,
            to_node=3,
            goal_kind="door",
            deadline=time.monotonic() + 20.0,
            jobs=4,
        )
        assert ok, f"Screw Attack n{fn}->n3 [early] failed: {det}"
        assert int(ses.state.room_id) != hcs.ROOM_SCREW_ATTACK or int(ses.state.door_transition) != 0

    ses_b, perc_b = _warp_room_node(rom_gym, hcs.ROOM_BOTWOON_HALLWAY, 1, LOADOUTS["suitless"])
    ok_b, _, det_b = hcs.try_hard_climb_solver(
        ses_b,
        perc_b.door_positions_px[2],
        room_id=hcs.ROOM_BOTWOON_HALLWAY,
        from_node=1,
        to_node=2,
        goal_kind="door",
        strat_names=("Mochtroid Ice Clip (Left to Right)",),
        deadline=time.monotonic() + 30.0,
        jobs=4,
    )
    assert ok_b, f"Botwoon Hallway [suitless] n1->n2 failed: {det_b}"
    assert int(ses_b.state.room_id) != hcs.ROOM_BOTWOON_HALLWAY or int(ses_b.state.door_transition) != 0


# ---------------------------------------------------------------------------
# Wave 3 Sphere-1 Hard Sprint Regressions
# ---------------------------------------------------------------------------


@pytest.mark.rom
def test_rom_landing_site_over_the_top_and_gauntlet(rom_gym: tuple[RoomGym, dict[int, list[int]]]) -> None:
    """Verify Landing Site (0x91F8) Over the Top & Gauntlet Walljumps across bare/Screw/IBJ/Space loadouts."""
    cases = (
        (2, 4, MockLoadout(items=("SpeedBooster",), energy=99, max_energy=99), ("Over the Top",)),
        (4, 1, MockLoadout(items=("ScrewAttack",), energy=99, max_energy=99), ("Base", "Gauntlet Walljumps", "Base")),
        (2, 1, LOADOUTS["morph"], ("Gauntlet Walljumps",)),
        (4, 2, LOADOUTS["speed"], ("Over the Top",)),
        (4, 1, LOADOUTS["space"], ("Gauntlet Walljumps",)),
    )
    for fn, tn, lo, strats in cases:
        ses, perc = _warp_room_node(rom_gym, hcs.ROOM_LANDING_SITE, fn, lo)
        ok, _, det = hcs.try_hard_climb_solver(
            ses,
            perc.door_positions_px[tn],
            room_id=hcs.ROOM_LANDING_SITE,
            from_node=fn,
            to_node=tn,
            goal_kind="door",
            strat_names=strats,
            deadline=time.monotonic() + 15.0,
        )
        assert ok, f"Landing Site n{fn}->n{tn} failed: {det}"
        assert int(ses.state.room_id) != hcs.ROOM_LANDING_SITE or int(ses.state.door_transition) != 0


@pytest.mark.rom
def test_rom_colosseum_gravity_only_n1_to_n3_and_n2(rom_gym: tuple[RoomGym, dict[int, list[int]]]) -> None:
    """Verify Colosseum (0xD72A) n1->n3 and n1->n2 with Gravity-only (62 HP)."""
    lo_grav = MockLoadout(items=("Gravity",), energy=62, max_energy=99)
    for tn in (3, 2):
        ses, perc = _warp_room_node(rom_gym, hcs.ROOM_COLOSSEUM, 1, lo_grav)
        ok, _, det = hcs.try_hard_climb_solver(
            ses,
            perc.door_positions_px[tn],
            room_id=hcs.ROOM_COLOSSEUM,
            from_node=1,
            to_node=tn,
            goal_kind="door",
            strat_names=("Base",),
            deadline=time.monotonic() + 15.0,
        )
        assert ok, f"Colosseum [Gravity] n1->n{tn} failed: {det}"
        assert int(ses.state.room_id) != hcs.ROOM_COLOSSEUM or int(ses.state.door_transition) != 0


@pytest.mark.rom
def test_rom_hijump_etank_n2_to_n4_morph_speed(rom_gym: tuple[RoomGym, dict[int, list[int]]]) -> None:
    """Verify Hi Jump Energy Tank Room (0xAA41) n2->n4 with Morph+Speed ONLY (no Bombs/ammo)."""
    lo = MockLoadout(items=("Morph", "SpeedBooster"), energy=99, max_energy=99)
    ses, perc = _warp_room_node(rom_gym, hcs.ROOM_HIJUMP_ETANK, 2, lo)
    ib0 = hcs.item_bits_snapshot(ses.env)
    ok, _, det = hcs.try_hard_climb_solver(
        ses,
        perc.item_positions_px[4],
        room_id=hcs.ROOM_HIJUMP_ETANK,
        from_node=2,
        to_node=4,
        goal_kind="item",
        strat_names=("Base",),
        deadline=time.monotonic() + 15.0,
    )
    assert ok, f"Hi Jump E-Tank n2->n4 [Morph+Speed] failed: {det}"
    assert hcs.item_bits_snapshot(ses.env) != ib0


@pytest.mark.rom
def test_rom_green_hill_blue_gate_to_n3(rom_gym: tuple[RoomGym, dict[int, list[int]]]) -> None:
    """Verify Green Hill Zone (0x9E52) crossing through Blue Gate (99, 55) into n3."""
    lo = MockLoadout(items=("Morph", "SpeedBooster"), beams=("Wave",), energy=99, max_energy=99)
    ses, perc = _warp_room_node(rom_gym, hcs.ROOM_GREEN_HILL, 1, lo)
    ok, _, det = hcs.try_hard_climb_solver(
        ses,
        perc.door_positions_px[3],
        room_id=hcs.ROOM_GREEN_HILL,
        from_node=4,
        to_node=3,
        goal_kind="door",
        strat_names=("Base",),
        deadline=time.monotonic() + 15.0,
    )
    assert ok, f"Green Hill Zone ->n3 Blue Gate failed: {det}"
    assert int(ses.state.room_id) != hcs.ROOM_GREEN_HILL or int(ses.state.door_transition) != 0
