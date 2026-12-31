"""Unit and real-ROM tests for Map Rando Insane+ exotic tech & glitch solvers.

All ROM tests warp into real rooms on ``DEFAULT_ROM`` via :class:`RoomGym`
(test setup only) and execute :mod:`super_metroid.maprando.insane_exotic_solvers`
using 100% Clean SNES-12 inputs with ZERO RAM writes and ZERO opposing D-pad
frames in solver code.
"""

from __future__ import annotations

import ast
from pathlib import Path
from types import SimpleNamespace
import time

import numpy as np
import pytest

from retro_harness.controls import SNES_DOWN, SNES_LEFT, SNES_RIGHT, SNES_UP
from super_metroid import ram
from super_metroid.maprando import insane_exotic_solvers as ies
from super_metroid.maprando import insane_registry
from super_metroid.maprando.gym import DEFAULT_ROM, LOADOUTS, RoomGym
from super_metroid.maprando.live import LiveGuardEnv
from super_metroid.maprando.skill_index import MockLoadout

# Verified incoming bank-$83 door pointers on DEFAULT_ROM (seed_5).
_DOOR_SINGLE_CHAMBER_LEFT = 0xA7F8   # Single Chamber (0xAD5E) left door (to Colosseum 0xD72A)
_DOOR_COLOSSEUM_N1 = 0x8976          # Colosseum (0xD72A) n1 (left top door)
_DOOR_COLOSSEUM_N2 = 0x95CA          # Colosseum (0xD72A) n2 (bottom-right door)
_DOOR_CRAB_HOLE_N2 = 0x8B86          # Crab Hole (0xD21C) n2 (bottom-left door)
_DOOR_CRAB_HOLE_N3 = 0x9AB6          # Crab Hole (0xD21C) n3 (bottom-right door)
_DOOR_EARLY_SUPERS_N1 = 0x9522       # Early Supers Room (0x9BC8) n1 (left door)
_DOOR_BOTWOON_ETANK_N1 = 0xA5C4      # Botwoon Energy Tank Room (0xD7E4) n1 (left door)
_DOOR_AQUEDUCT_N1 = 0x97C2           # Aqueduct (0xD5A7) n1 (middle-left door)
_DOOR_AQUEDUCT_N6 = 0xA600           # Aqueduct (0xD5A7) n6 (top door)
_DOOR_PARLOR_N2 = 0x9882             # Parlor and Alcatraz (0x92FD) n2 (middle-left door)
_DOOR_PARLOR_N5 = 0xA540             # Parlor and Alcatraz (0x92FD) n5 (Alcatraz bottom-right door)
_DOOR_PARLOR_N6 = 0xA7E0             # Parlor and Alcatraz (0x92FD) n6 (bottom door)
_DOOR_SINGLE_CHAMBER_N2 = 0x9282     # Single Chamber (0xAD5E) n2 (bottom-right shaft door)
_DOOR_SINGLE_CHAMBER_N4 = 0x94FE     # Single Chamber (0xAD5E) n4 (middle-right shaft door)
_DOOR_CROCOMIRE_ESCAPE_N2 = 0x8DF6   # Crocomire Escape (0xAA0E) n2 (bottom-right door)
_DOOR_DOUBLE_CHAMBER_N3 = 0xA984     # Double Chamber (0xADAD) n3 (top-right door)


def _assert_clean_frames(frames: list[np.ndarray]) -> None:
    assert len(frames) > 0, "expected at least one recorded controller frame"
    arr = np.asarray(frames, dtype=np.uint8)
    assert arr.ndim == 2 and arr.shape[1] == 12
    assert int(arr.min()) >= 0 and int(arr.max()) <= 1
    opp = int(
        np.count_nonzero(
            ((arr[:, SNES_UP] != 0) & (arr[:, SNES_DOWN] != 0))
            | ((arr[:, SNES_LEFT] != 0) & (arr[:, SNES_RIGHT] != 0))
        )
    )
    assert opp == 0, f"opposing D-pad detected on {opp} frame(s)"


# ---------------------------------------------------------------------------
# Offline Unit Tests (fast, no ROM required)
# ---------------------------------------------------------------------------


def test_zero_ram_writes_in_insane_exotic_solvers() -> None:
    """Verify insane_exotic_solvers.py performs ZERO WRAM/memory write calls."""
    src_path = Path(ies.__file__).resolve()
    tree = ast.parse(src_path.read_text(encoding="utf-8"))
    forbidden_names = {
        "write_wram_u8",
        "write_wram_u16",
        "write_state_bytes",
        "apply_mock_loadout",
        "place_samus",
        "door_warp",
        "assign",
        "set_value",
        "_poke",
    }
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            fn = node.func
            name = fn.attr if isinstance(fn, ast.Attribute) else (fn.id if isinstance(fn, ast.Name) else "")
            if name in forbidden_names:
                found.append(f"line {node.lineno}: {name}()")
        elif isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Store):
            val = node.value
            if isinstance(val, ast.Attribute) and val.attr in {"wram", "blocks", "memory"}:
                found.append(f"line {node.lineno}: subscript write to .{val.attr}")
    assert not found, f"Forbidden RAM writes in insane_exotic_solvers.py: {found}"


def test_can_handle_insane_exotic_routing() -> None:
    # Specialized exotic rooms match cleanly (target-aware).
    assert ies.can_handle_insane_exotic(ies.ROOM_AQUEDUCT, 1, 3, "door")
    assert ies.can_handle_insane_exotic(ies.ROOM_AQUEDUCT, 6, 4, "door")
    assert not ies.can_handle_insane_exotic(ies.ROOM_AQUEDUCT, 1, 5, "door", strat_names=("Base",))
    assert ies.can_handle_insane_exotic(ies.ROOM_SINGLE_CHAMBER, 1, 2, "door")
    assert ies.can_handle_insane_exotic(ies.ROOM_SINGLE_CHAMBER, 4, 2, "door")
    assert ies.can_handle_insane_exotic(ies.ROOM_SINGLE_CHAMBER, 2, 3, "door")
    assert not ies.can_handle_insane_exotic(ies.ROOM_SINGLE_CHAMBER, 4, 5, "door", strat_names=("Base",))
    assert ies.can_handle_insane_exotic(ies.ROOM_PARLOR, 5, 2, "door")
    assert ies.can_handle_insane_exotic(ies.ROOM_PARLOR, 2, 1, "door")
    assert ies.can_handle_insane_exotic(ies.ROOM_PARLOR, 6, 1, "door")
    assert not ies.can_handle_insane_exotic(ies.ROOM_PARLOR, 1, 2, "door", strat_names=("Base",))
    assert ies.can_handle_insane_exotic(ies.ROOM_CROCOMIRE_ESCAPE, 2, 3, "item")
    assert ies.can_handle_insane_exotic(ies.ROOM_CROCOMIRE_ESCAPE, 2, 1, "door")
    assert not ies.can_handle_insane_exotic(ies.ROOM_CROCOMIRE_ESCAPE, 1, 2, "door", strat_names=("Base",))
    assert ies.can_handle_insane_exotic(ies.ROOM_DOUBLE_CHAMBER, 3, 4, "item")
    assert not ies.can_handle_insane_exotic(ies.ROOM_DOUBLE_CHAMBER, 2, 1, "door", strat_names=("Base",))
    assert ies.can_handle_insane_exotic(ies.ROOM_COLOSSEUM, 1, 1, "door")
    assert ies.can_handle_insane_exotic(ies.ROOM_COLOSSEUM, 2, 1, "door")
    assert ies.can_handle_insane_exotic(ies.ROOM_CRAB_HOLE, 2, 1, "door")
    assert ies.can_handle_insane_exotic(ies.ROOM_CRAB_HOLE, 3, 2, "door")
    assert ies.can_handle_insane_exotic(ies.ROOM_EARLY_SUPERS, 1, 2, "door")
    assert ies.can_handle_insane_exotic(ies.ROOM_BOTWOON_ETANK, 1, 5, "item")
    assert ies.can_handle_insane_exotic(ies.ROOM_BOTWOON_ETANK, 1, 2, "door", strat_names=("Sand Bomb Boost",))

    # Generic rooms match via exotic strat keywords and reject unrelated strats.
    assert ies.can_handle_insane_exotic(0x91F8, 1, 2, "door", strat_names=("Direct G-Mode Setup",))
    assert ies.can_handle_insane_exotic(0x91F8, 1, 2, "door", strat_names=("Artificial Morph Entry",))
    assert ies.can_handle_insane_exotic(0x91F8, 1, 2, "door", strat_names=("R-Mode Dark Room",))
    assert ies.can_handle_insane_exotic(0x91F8, 1, 2, "door", strat_names=("Cross Room Jump with Kago",))
    assert ies.can_handle_insane_exotic(0x91F8, 1, 2, "door", strat_names=("Crouch Gate Clip",))
    assert ies.can_handle_insane_exotic(0x91F8, 1, 2, "door", strat_names=("Sand Bomb Boost",))
    assert not ies.can_handle_insane_exotic(0x91F8, 1, 2, "door", strat_names=("Base",))


def test_registry_discovers_insane_exotic_and_respects_guards() -> None:
    avail = insane_registry.available_insane_solvers(refresh=True)
    assert "insane_exotic" in avail
    assert insane_registry.can_handle_insane(ies.ROOM_EARLY_SUPERS, 1, 2, "door", refresh=True)
    assert insane_registry.can_handle_insane(0x91F8, 1, 2, "door", strat_names=("Sand Bomb Boost",))

    # Expired deadline and missing/live-guarded env fail cleanly without touching emulator.
    dummy_ses = SimpleNamespace(env=None, frame=0, frames=[])
    ok, used, det = ies.try_insane_exotic_solver(
        dummy_ses,
        None,
        room_id=ies.ROOM_CRAB_HOLE,
        from_node=2,
        to_node=1,
        deadline=time.monotonic() - 1.0,
    )
    assert not ok and used == 0 and det == "deadline"

    live_ses = SimpleNamespace(env=LiveGuardEnv(SimpleNamespace()), frame=0, frames=[])
    ok2, used2, det2 = ies.try_insane_exotic_solver(
        live_ses,
        None,
        room_id=ies.ROOM_CRAB_HOLE,
        from_node=2,
        to_node=1,
    )
    assert not ok2 and used2 == 0 and det2 == "no_env_or_live_guarded"


# ---------------------------------------------------------------------------
# Real-ROM Integration Tests (100% Clean Inputs, 0 RAM Writes in Solvers)
# ---------------------------------------------------------------------------


@pytest.mark.rom
def test_rom_direct_gmode_and_artificial_morph() -> None:
    """Single Chamber -> Colosseum: Direct G-Mode ($1C23==0) + Artificial Morph without Morph Ball!"""
    gym = RoomGym(DEFAULT_ROM)
    try:
        # Test WITH reserve_mode=0 so pause-menu AUTO reserve toggle is also exercised!
        loadout = MockLoadout(
            items=("XRayScope",),
            beams=(),
            energy=40,
            max_energy=199,
            reserve_energy=4,
            max_reserve_energy=100,
            reserve_mode=0,
        )
        assert gym.warp(_DOOR_SINGLE_CHAMBER_LEFT, loadout)
        ses = gym.session()
        ok, frames_used, det = ies.try_insane_exotic_solver(
            ses,
            None,
            room_id=ies.ROOM_SINGLE_CHAMBER,
            from_node=1,
            to_node=2,
            strat_names=("Direct G-Mode", "Artificial Morph"),
            deadline=time.monotonic() + 30.0,
        )
        assert ok, f"Direct G-Mode + Artificial Morph failed: {det}"
        assert frames_used > 0
        _assert_clean_frames(ses.frames)

        st = ram.parse_env_state(gym.env)
        assert int(st.room_id) == ies.ROOM_COLOSSEUM
        assert ies.is_gmode_active(ses), "expected Direct G-Mode ($1C23==0, $0A7A==5, $0070==0x7322)"
        assert ies.is_artificial_morph_active(ses), f"expected Artificial Morph pose without Morph Ball, got pose=0x{st.pose:02X}"
        assert (int(st.equipped_items) & ram.MORPH_BALL_MASK) == 0
    finally:
        gym.env.close()


@pytest.mark.rom
def test_rom_rmode_dark_entry() -> None:
    """Single Chamber -> Colosseum: R-Mode entry (darkened room with PLMs re-enabled $1C23==0x8000)."""
    gym = RoomGym(DEFAULT_ROM)
    try:
        loadout = MockLoadout(
            items=("XRayScope",),
            beams=(),
            energy=40,
            max_energy=199,
            reserve_energy=4,
            max_reserve_energy=100,
            reserve_mode=1,
        )
        assert gym.warp(_DOOR_SINGLE_CHAMBER_LEFT, loadout)
        ses = gym.session()
        ok, frames_used, det = ies.try_insane_exotic_solver(
            ses,
            None,
            room_id=ies.ROOM_SINGLE_CHAMBER,
            from_node=1,
            to_node=2,
            strat_names=("R-Mode Dark Room Entry",),
            deadline=time.monotonic() + 30.0,
        )
        assert ok, f"R-Mode entry failed: {det}"
        assert frames_used > 0
        _assert_clean_frames(ses.frames)

        st = ram.parse_env_state(gym.env)
        assert int(st.room_id) == ies.ROOM_COLOSSEUM
        assert int(st.health) > 0
        assert ies.is_rmode_active(ses), "expected R-Mode ($1C23==0x8000, $0A7A==5, $0070==0x7322)"
    finally:
        gym.env.close()


@pytest.mark.rom
def test_rom_crab_hole_morph_kago() -> None:
    """Crab Hole n2: Morph-Kago straight through Sciser hitbox with ZERO knockback."""
    gym = RoomGym(DEFAULT_ROM)
    try:
        loadout = MockLoadout(
            items=("Varia", "Gravity", "Morph", "HiJump"),
            beams=(),
            energy=299,
            max_energy=299,
        )
        assert gym.warp(_DOOR_CRAB_HOLE_N2, loadout)
        ses = gym.session()
        ok, frames_used, det = ies.try_insane_exotic_solver(
            ses,
            None,
            room_id=ies.ROOM_CRAB_HOLE,
            from_node=2,
            to_node=1,
            strat_names=("Cross Room Jump with Kago (No Speedbooster)",),
            deadline=time.monotonic() + 25.0,
        )
        assert ok, f"Crab Hole Morph-Kago failed: {det}"
        assert frames_used > 0
        _assert_clean_frames(ses.frames)

        st = ram.parse_env_state(gym.env)
        assert int(st.room_id) == ies.ROOM_CRAB_HOLE
        assert int(st.samus_x) >= 135
        assert int(ram.read_wram_u16(gym.env, ram.ADDR_KNOCKBACK_TIMER)) == 0
    finally:
        gym.env.close()


@pytest.mark.rom
def test_rom_colosseum_frozen_enemy_grapple_hang() -> None:
    """Colosseum n1: Freeze Mochtroid beside c=3 Grapple wall, wall-clip & Glitched Grapple Hang."""
    gym = RoomGym(DEFAULT_ROM)
    try:
        loadout = MockLoadout(
            items=("Varia", "Gravity", "HiJump", "Grapple"),
            beams=("Ice", "Charge"),
            energy=299,
            max_energy=299,
        )
        assert gym.warp(_DOOR_COLOSSEUM_N1, loadout)
        ses = gym.session()
        ok, frames_used, det = ies.try_insane_exotic_solver(
            ses,
            None,
            room_id=ies.ROOM_COLOSSEUM,
            from_node=1,
            to_node=1,
            strat_names=("Leave With Grapple Teleport (Frozen Mochtroid, Bottom Position)",),
            deadline=time.monotonic() + 30.0,
        )
        assert ok, f"Frozen Enemy Grapple Hang failed: {det}"
        assert frames_used > 0
        _assert_clean_frames(ses.frames)

        st = ram.parse_env_state(gym.env)
        assert int(st.room_id) == ies.ROOM_COLOSSEUM
        assert ies.is_glitched_grapple_hang_active(ses), f"expected Glitched Grapple Hang, got pose=0x{st.pose:02X}"
        assert int(st.samus_y) <= 250
    finally:
        gym.env.close()


@pytest.mark.rom
def test_rom_early_supers_crouch_gate_clip() -> None:
    """Early Supers n1: Morphless, Speedless Crouch Gate Clip straight through Gate 0."""
    gym = RoomGym(DEFAULT_ROM)
    try:
        loadout = MockLoadout(items=("Varia",), beams=(), energy=199, max_energy=199)
        assert gym.warp(_DOOR_EARLY_SUPERS_N1, loadout)
        ses = gym.session()
        ok, frames_used, det = ies.try_insane_exotic_solver(
            ses,
            None,
            room_id=ies.ROOM_EARLY_SUPERS,
            from_node=1,
            to_node=2,
            strat_names=("Crouch Gate Clip",),
            deadline=time.monotonic() + 25.0,
        )
        assert ok, f"Early Supers Crouch Gate Clip failed: {det}"
        assert frames_used > 0
        _assert_clean_frames(ses.frames)

        st = ram.parse_env_state(gym.env)
        assert int(st.room_id) == ies.ROOM_EARLY_SUPERS
        assert (int(st.equipped_items) & ram.MORPH_BALL_MASK) == 0
        assert (int(st.equipped_items) & ram.SPEED_BOOSTER_MASK) == 0
        assert int(st.samus_x) >= 490 and int(st.samus_y) <= 358
    finally:
        gym.env.close()


@pytest.mark.rom
def test_rom_botwoon_etank_suitless_sand_bomb_boost() -> None:
    """Botwoon Energy Tank n1: Suitless Sand Bomb Boost launches Samus to peak_y <= 128."""
    gym = RoomGym(DEFAULT_ROM)
    try:
        loadout = MockLoadout(
            items=("Varia", "Morph", "Bombs"),
            beams=("Wave", "Plasma"),
            energy=399,
            max_energy=399,
            power_bombs=5,
            max_power_bombs=5,
        )
        assert gym.warp(_DOOR_BOTWOON_ETANK_N1, loadout)
        ses = gym.session()
        ok, frames_used, det = ies.try_insane_exotic_solver(
            ses,
            None,
            room_id=ies.ROOM_BOTWOON_ETANK,
            from_node=1,
            to_node=2,
            strat_names=("Suitless Sand Bomb Boost",),
            deadline=time.monotonic() + 30.0,
        )
        assert ok, f"Botwoon ETank Suitless Sand Bomb Boost failed: {det}"
        assert frames_used > 0
        _assert_clean_frames(ses.frames)

        st = ram.parse_env_state(gym.env)
        assert int(st.room_id) == ies.ROOM_BOTWOON_ETANK
        assert (int(st.equipped_items) & ram.GRAVITY_MASK) == 0
        assert (int(st.equipped_items) & ram.HI_JUMP_MASK) == 0
        assert (int(st.equipped_items) & ram.SPACE_JUMP_MASK) == 0
        assert "peak_y=" in det
    finally:
        gym.env.close()


@pytest.mark.rom
def test_rom_aqueduct_sand_pit_exits() -> None:
    """Aqueduct (0xD5A7): Suitless n1/n6 -> Left & Right Sand Pit exits (insane_low)."""
    gym = RoomGym(DEFAULT_ROM, preset="Insane+")
    try:
        for ptr, from_n, to_n, want_room in (
            (_DOOR_AQUEDUCT_N1, 1, 4, 0xD86E),
            (_DOOR_AQUEDUCT_N1, 1, 3, 0xD54D),
            (_DOOR_AQUEDUCT_N6, 6, 4, 0xD86E),
            (_DOOR_AQUEDUCT_N6, 6, 3, 0xD54D),
        ):
            assert gym.warp(ptr, LOADOUTS["insane_low"])
            ses = gym.session()
            ok, frames_used, det = ies.try_insane_exotic_solver(
                ses,
                None,
                room_id=ies.ROOM_AQUEDUCT,
                from_node=from_n,
                to_node=to_n,
                goal_kind="door",
                deadline=time.monotonic() + 30.0,
            )
            assert ok, f"Aqueduct n{from_n}->n{to_n} failed: {det}"
            assert frames_used > 0
            _assert_clean_frames(ses.frames)
            st = ram.parse_env_state(gym.env)
            assert int(st.room_id) == want_room
            assert int(st.health) > 0
    finally:
        gym.env.close()


@pytest.mark.rom
def test_rom_botwoon_etank_suitless_item_n5() -> None:
    """Botwoon ETank n1 -> n5 item: Suitless Bomb+SpringBall into r=5 tunnel (insane_low & insane_mid)."""
    gym = RoomGym(DEFAULT_ROM, preset="Insane+")
    try:
        for lo in ("insane_low", "insane_mid"):
            assert gym.warp(_DOOR_BOTWOON_ETANK_N1, LOADOUTS[lo])
            bits0 = ram.read_item_bits(gym.env)
            ses = gym.session()
            ok, frames_used, det = ies.try_insane_exotic_solver(
                ses,
                (808, 88),
                room_id=ies.ROOM_BOTWOON_ETANK,
                from_node=1,
                to_node=5,
                goal_kind="item",
                strat_names=("Suitless Jump Assist",),
                deadline=time.monotonic() + 30.0,
            )
            assert ok, f"Botwoon ETank n1->n5 ({lo}) failed: {det}"
            assert frames_used > 0
            _assert_clean_frames(ses.frames)
            assert ram.read_item_bits(gym.env) != bits0
    finally:
        gym.env.close()


@pytest.mark.rom
def test_rom_crab_hole_n3_to_n2_and_colosseum_n2_to_n1() -> None:
    """Crab Hole n3->n2 (insane_low) and Colosseum n2->n1 (Gravity+SpaceJump seed_1 wall)."""
    gym = RoomGym(DEFAULT_ROM, preset="Insane+")
    try:
        assert gym.warp(_DOOR_CRAB_HOLE_N3, LOADOUTS["insane_low"])
        ses = gym.session()
        ok, frames_used, det = ies.try_insane_exotic_solver(
            ses,
            (8, 360),
            room_id=ies.ROOM_CRAB_HOLE,
            from_node=3,
            to_node=2,
            goal_kind="door",
            deadline=time.monotonic() + 25.0,
        )
        assert ok, f"Crab Hole n3->n2 failed: {det}"
        assert frames_used > 0
        _assert_clean_frames(ses.frames)
        st = ram.parse_env_state(gym.env)
        assert int(st.room_id) != ies.ROOM_CRAB_HOLE and int(st.health) > 0

        assert gym.warp(_DOOR_COLOSSEUM_N2, LOADOUTS["space"])
        ses2 = gym.session()
        ok2, frames_used2, det2 = ies.try_insane_exotic_solver(
            ses2,
            (8, 104),
            room_id=ies.ROOM_COLOSSEUM,
            from_node=2,
            to_node=1,
            goal_kind="door",
            deadline=time.monotonic() + 25.0,
        )
        assert ok2, f"Colosseum n2->n1 failed: {det2}"
        assert frames_used2 > 0
        _assert_clean_frames(ses2.frames)
        st2 = ram.parse_env_state(gym.env)
        assert int(st2.room_id) != ies.ROOM_COLOSSEUM and int(st2.health) > 0
    finally:
        gym.env.close()


@pytest.mark.rom
def test_rom_parlor_insane_all5() -> None:
    """Parlor and Alcatraz (0x92FD): all 5 Insane+ baseline failing edges pass cleanly."""
    gym = RoomGym(DEFAULT_ROM, preset="Insane+")
    try:
        cases = (
            (_DOOR_PARLOR_N5, 5, 2, "insane_cf", (264, 640)),
            (_DOOR_PARLOR_N5, 5, 2, "insane_mid", (264, 640)),
            (_DOOR_PARLOR_N2, 2, 1, "insane_low", (8, 128)),
            (_DOOR_PARLOR_N2, 2, 4, "insane_low", (1272, 128)),
            (_DOOR_PARLOR_N6, 6, 1, "insane_mid", (8, 128)),
        )
        for ptr, fn, tn, lo, tpx in cases:
            assert gym.warp(ptr, LOADOUTS[lo])
            ses = gym.session()
            ok, frames_used, det = ies.try_insane_exotic_solver(
                ses,
                tpx,
                room_id=ies.ROOM_PARLOR,
                from_node=fn,
                to_node=tn,
                goal_kind="door",
                deadline=time.monotonic() + 25.0,
            )
            assert ok, f"Parlor n{fn}->n{tn} ({lo}) failed: {det}"
            assert frames_used > 0
            _assert_clean_frames(ses.frames)
            st = ram.parse_env_state(gym.env)
            assert int(st.room_id) != ies.ROOM_PARLOR and int(st.room_id) != 0x91F8
            assert int(st.health) + int(st.reserve_health) > 0
    finally:
        gym.env.close()


@pytest.mark.rom
def test_rom_single_chamber_shaft_edges() -> None:
    """Single Chamber (0xAD5E): heated shaft drops & climbs (n4->n2 x2, n2->n3, n4->n1)."""
    gym = RoomGym(DEFAULT_ROM, preset="Insane+")
    try:
        cases = (
            (_DOOR_SINGLE_CHAMBER_N4, 4, 2, "insane_low", (248, 896)),
            (_DOOR_SINGLE_CHAMBER_N4, 4, 2, "insane_cf", (248, 896)),
            (_DOOR_SINGLE_CHAMBER_N2, 2, 3, "insane_cf", (248, 640)),
            (_DOOR_SINGLE_CHAMBER_N4, 4, 1, "insane_low", (8, 128)),
        )
        for ptr, fn, tn, lo, tpx in cases:
            assert gym.warp(ptr, LOADOUTS[lo])
            ses = gym.session()
            ok, frames_used, det = ies.try_insane_exotic_solver(
                ses,
                tpx,
                room_id=ies.ROOM_SINGLE_CHAMBER,
                from_node=fn,
                to_node=tn,
                goal_kind="door",
                deadline=time.monotonic() + 25.0,
            )
            assert ok, f"Single Chamber n{fn}->n{tn} ({lo}) failed: {det}"
            assert frames_used > 0
            _assert_clean_frames(ses.frames)
            st = ram.parse_env_state(gym.env)
            assert int(st.room_id) != ies.ROOM_SINGLE_CHAMBER and int(st.room_id) != 0x91F8
            assert int(st.health) + int(st.reserve_health) > 0
    finally:
        gym.env.close()


@pytest.mark.rom
def test_rom_crocomire_escape_n2_grapple_and_gate() -> None:
    """Crocomire Escape (0xAA0E): n2->n3 (item) & n2->n1 (door) on insane_mid & insane_low."""
    gym = RoomGym(DEFAULT_ROM, preset="Insane+")
    try:
        for lo in ("insane_mid", "insane_low"):
            assert gym.warp(_DOOR_CROCOMIRE_ESCAPE_N2, LOADOUTS[lo])
            bits0 = ram.read_item_bits(gym.env)
            ses = gym.session()
            ok_i, fi, det_i = ies.try_insane_exotic_solver(
                ses,
                (216, 152),
                room_id=ies.ROOM_CROCOMIRE_ESCAPE,
                from_node=2,
                to_node=3,
                goal_kind="item",
                deadline=time.monotonic() + 30.0,
                jobs=4,
            )
            assert ok_i, f"Crocomire Escape n2->n3 ({lo}) failed: {det_i}"
            assert fi > 0
            _assert_clean_frames(ses.frames)
            assert ram.read_item_bits(gym.env) != bits0

            assert gym.warp(_DOOR_CROCOMIRE_ESCAPE_N2, LOADOUTS[lo])
            ses2 = gym.session()
            ok_d, fd, det_d = ies.try_insane_exotic_solver(
                ses2,
                (8, 128),
                room_id=ies.ROOM_CROCOMIRE_ESCAPE,
                from_node=2,
                to_node=1,
                goal_kind="door",
                deadline=time.monotonic() + 30.0,
                jobs=4,
            )
            assert ok_d, f"Crocomire Escape n2->n1 ({lo}) failed: {det_d}"
            assert fd > 0
            _assert_clean_frames(ses2.frames)
            st = ram.parse_env_state(gym.env)
            assert int(st.room_id) != ies.ROOM_CROCOMIRE_ESCAPE and int(st.room_id) != 0x91F8
            assert int(st.health) + int(st.reserve_health) > 0
    finally:
        gym.env.close()


@pytest.mark.rom
def test_rom_double_chamber_n3_to_n4_insane_cf() -> None:
    """Double Chamber (0xADAD): n3->n4 heated low-HP traverse on insane_cf."""
    gym = RoomGym(DEFAULT_ROM, preset="Insane+")
    try:
        assert gym.warp(_DOOR_DOUBLE_CHAMBER_N3, LOADOUTS["insane_cf"])
        bits0 = ram.read_item_bits(gym.env)
        ses = gym.session()
        ok, frames_used, det = ies.try_insane_exotic_solver(
            ses,
            (504, 152),
            room_id=ies.ROOM_DOUBLE_CHAMBER,
            from_node=3,
            to_node=4,
            goal_kind="item",
            deadline=time.monotonic() + 30.0,
            jobs=4,
        )
        assert ok, f"Double Chamber n3->n4 (insane_cf) failed: {det}"
        assert frames_used > 0
        _assert_clean_frames(ses.frames)
        assert ram.read_item_bits(gym.env) != bits0
    finally:
        gym.env.close()
