"""Unit and real-ROM tests for Map Rando Hard glitch, clip, Crystal Flash, gate, and pause-menu solvers.

All ROM tests warp into real rooms on ``DEFAULT_ROM`` via :class:`RoomGym`
(test setup only) and execute :mod:`super_metroid.maprando.hard_glitch_solvers`
using 100% Clean SNES-12 inputs with ZERO RAM writes in solver code.
"""

from __future__ import annotations

import ast
from pathlib import Path
from types import SimpleNamespace
import time

import numpy as np
import pytest

from retro_harness.actions import buttons, idle_action
from super_metroid import ram
from super_metroid.maprando import hard_glitch_solvers as hgs
from super_metroid.maprando.gym import DEFAULT_ROM, LOADOUTS, RoomGym, door_group
from super_metroid.maprando.skill_index import MockLoadout, apply_mock_loadout

# Incoming bank-$83 door pointers verified on DEFAULT_ROM (seed_5).
_DOOR_BIG_PINK_N1 = 0x940E
_DOOR_BIG_PINK_N6 = 0x8BE6
_DOOR_BIG_PINK_N8 = 0xA324
_DOOR_BIG_PINK_N9 = 0x8BDA
_DOOR_MISSION_IMPOSSIBLE_N2 = 0x959A
_DOOR_GREEN_HILL_ZONE_N3 = 0xA93C
_DOOR_BLUE_BRINSTAR_ETANK_N1 = 0x8AD2
_DOOR_ETECOON_ETANK_N3 = 0x911A
_DOOR_ETECOON_ETANK_N4 = 0x9312
_DOOR_WAVE_GATE_N1 = 0xA348
_DOOR_BLUE_BRINSTAR_BOULDER_N2 = 0xA1A4
_DOOR_KRONIC_BOOST_N1 = 0x8F8E
_DOOR_KRONIC_BOOST_N3 = 0x89BE
_DOOR_KRONIC_BOOST_N4 = 0x8B92
_DOOR_UN_FARMING_N1 = 0x97CE
_DOOR_UN_FARMING_N3 = 0xA57C
_DOOR_SPRING_BALL_MAZE_N2 = 0xAA08
_DOOR_MARIDIA_TUBE_N4 = 0xA39C
_DOOR_MAMA_TURTLE_N1 = 0x92CA
_DOOR_CRAB_GATE_N2 = 0x8CB2
_DOOR_EAST_PANTS_N1 = 0xA78C


# ---------------------------------------------------------------------------
# Offline Unit Tests (fast, no ROM required)
# ---------------------------------------------------------------------------


def test_zero_ram_writes_in_hard_glitch_solvers() -> None:
    """Verify hard_glitch_solvers.py performs ZERO WRAM/memory write calls."""
    src_path = Path(hgs.__file__).resolve()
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
    assert not found, f"Forbidden RAM writes in hard_glitch_solvers.py: {found}"


def test_can_crystal_flash_state_boundaries() -> None:
    def _mk(**kw: int | bool) -> SimpleNamespace:
        defaults = dict(
            morph_ball=True,
            health=50,
            reserve_health=0,
            missiles=10,
            super_missiles=10,
            power_bombs=11,
        )
        defaults.update(kw)
        return SimpleNamespace(**defaults)

    assert hgs.can_crystal_flash_state(_mk()) is True
    assert hgs.can_crystal_flash_state(_mk(health=51)) is False
    assert hgs.can_crystal_flash_state(_mk(reserve_health=1)) is False
    assert hgs.can_crystal_flash_state(_mk(missiles=9)) is False
    assert hgs.can_crystal_flash_state(_mk(super_missiles=9)) is False
    assert hgs.can_crystal_flash_state(_mk(power_bombs=10)) is False
    assert hgs.can_crystal_flash_state(_mk(morph_ball=False)) is False


def test_can_handle_hard_glitch_routing() -> None:
    # All 11 specialized rooms match directly by (room_id, from_node, to_node, goal_kind).
    assert hgs.can_handle_hard_glitch(hgs.ROOM_PINK_BRINSTAR_WAVE_GATE, 1, 2, "door")
    assert hgs.can_handle_hard_glitch(hgs.ROOM_CRAB_GATE, 2, 1, "door")
    assert hgs.can_handle_hard_glitch(hgs.ROOM_UN_FARMING, 1, 2, "door")
    assert hgs.can_handle_hard_glitch(hgs.ROOM_BIG_PINK, 13, 7, "door")
    assert hgs.can_handle_hard_glitch(hgs.ROOM_MAMA_TURTLE, 6, 3, "item")
    assert hgs.can_handle_hard_glitch(hgs.ROOM_MAMA_TURTLE, 1, 2, "item")
    assert hgs.can_handle_hard_glitch(hgs.ROOM_MAMA_TURTLE, 3, 2, "item")
    assert hgs.can_handle_hard_glitch(hgs.ROOM_MAMA_TURTLE, 3, 1, "door")
    assert hgs.can_handle_hard_glitch(hgs.ROOM_BLUE_BRINSTAR_BOULDER, 2, 2, "door")
    assert hgs.can_handle_hard_glitch(hgs.ROOM_BLUE_BRINSTAR_BOULDER, 3, 2, "door")
    assert hgs.can_handle_hard_glitch(hgs.ROOM_BLUE_BRINSTAR_ETANK, 1, 3, "item")
    assert hgs.can_handle_hard_glitch(hgs.ROOM_MISSION_IMPOSSIBLE, 2, 3, "item")
    assert hgs.can_handle_hard_glitch(hgs.ROOM_LN_SPRING_BALL_MAZE, 2, 5, "door")
    assert hgs.can_handle_hard_glitch(hgs.ROOM_MARIDIA_TUBE, 4, 1, "door")
    assert hgs.can_handle_hard_glitch(hgs.ROOM_ETECOON_ETANK, 3, 2, "door")
    assert hgs.can_handle_hard_glitch(hgs.ROOM_EAST_PANTS, 3, 2, "door")
    assert hgs.can_handle_hard_glitch(hgs.ROOM_GREEN_HILL_ZONE, 3, 1, "door")
    assert hgs.can_handle_hard_glitch(hgs.ROOM_KRONIC_BOOST, 1, 2, "door")

    # Generic rooms match via strat keywords and reject unrelated rooms.
    assert hgs.can_handle_hard_glitch(0x91F8, 1, 2, "door", strat_names=("Blue Gate Glitch",))
    assert hgs.can_handle_hard_glitch(0x91F8, 1, 2, "door", strat_names=("Hero Shot",))
    assert hgs.can_handle_hard_glitch(0x91F8, 1, 2, "door", strat_names=("Crystal Flash Clip",))
    assert not hgs.can_handle_hard_glitch(0x91F8, 1, 2, "door", strat_names=("Base",))


def test_toggle_equipment_rejects_spazer_plasma_conflict_and_expired_deadline() -> None:
    st = SimpleNamespace(
        collected_items=ram.HI_JUMP_MASK,
        equipped_items=ram.HI_JUMP_MASK,
        collected_beams=ram.SPAZER_BEAM_MASK | ram.PLASMA_BEAM_MASK,
        equipped_beams=ram.PLASMA_BEAM_MASK,
        max_reserve_health=0,
        reserve_health=0,
        health=99,
        max_health=99,
    )
    ses = SimpleNamespace(state=st, env=None, frame=0)

    ok, frames, msg = hgs.toggle_equipment_via_pause(ses, enable_beams=("Spazer", "Plasma"))
    assert not ok and frames == 0 and msg == "spazer_plasma_conflict"

    ok2, frames2, msg2 = hgs.try_hard_glitch_solver(
        ses,
        (100, 100),
        room_id=hgs.ROOM_CRAB_GATE,
        from_node=2,
        to_node=1,
        goal_kind="door",
        deadline=time.monotonic() - 1.0,
    )
    assert not ok2 and frames2 == 0 and msg2 == "deadline"


# ---------------------------------------------------------------------------
# Real-ROM Test Fixtures & Helpers
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def rom_gym() -> RoomGym:
    if not DEFAULT_ROM.exists():
        pytest.skip(f"Missing Map Rando test ROM: {DEFAULT_ROM}")
    gym = RoomGym(DEFAULT_ROM)
    yield gym
    gym.env.close()


def _warp_intact_maridia_tube(gym: RoomGym, door_ptr: int, loadout: MockLoadout) -> bool:
    """Warp into Maridia Tube with event flag 11 cleared (glass tube 100% intact)."""
    env = gym.env
    env.em.set_state(gym.templates[door_group(gym.rom_bytes, door_ptr)])
    apply_mock_loadout(env, loadout)
    for area in range(8):
        ram.write_wram_u8(env, ram.ADDR_BOSS_BITS + area, 0xFF)
    for off in range(32):
        ram.write_wram_u8(env, ram.ADDR_DOOR_BITS + off, 0xFF)
    for off in range(8):
        ram.write_wram_u8(env, ram.ADDR_EVENT_FLAGS + off, 0)
    # Set statues sunk (0x04) & Metroid halls (0x0F), leaving bit 0x08 (tube broken) CLEAR!
    ram.write_wram_u8(env, ram.ADDR_EVENT_FLAGS + 1, 0x04)
    ram.write_wram_u8(env, ram.ADDR_EVENT_FLAGS + 2, 0x0F)
    ram.write_wram_u16(env, ram.ADDR_DOOR_DEF_PTR, door_ptr)
    idle = np.zeros(12, dtype=np.uint8)
    for frame in range(900):
        env.step(idle)
        if (
            frame > 20
            and ram.read_wram_u16(env, ram.ADDR_GAME_STATE) == ram.GS_ORDINARY
            and ram.read_wram_u16(env, ram.ADDR_DOOR_TRANSITION) == 0
        ):
            env.step(idle)
            env.step(idle)
            return True
    return False


# ---------------------------------------------------------------------------
# Real-ROM Tests: 1. Pause Equipment & Reserve Management
# ---------------------------------------------------------------------------


@pytest.mark.rom
def test_rom_equipment_menu_toggle_items_beams_reserves_and_partial(rom_gym: RoomGym) -> None:
    """Verify Pause-menu toggling of items, beams, Auto/Manual Reserves, drain, and partial inventory."""
    # Case A: Full loadout -> disable HiJump, SpaceJump, Gravity, ScrewAttack, Wave, Ice, Charge -> re-enable!
    lo_full = MockLoadout(
        items=("Varia", "Gravity", "Morph", "Bombs", "SpringBall", "ScrewAttack", "HiJump", "SpaceJump", "SpeedBooster"),
        beams=("Charge", "Ice", "Wave", "Plasma"),
        energy=299,
        max_energy=499,
        reserve_energy=150,
        max_reserve_energy=200,
    )
    assert rom_gym.warp(_DOOR_BLUE_BRINSTAR_ETANK_N1, lo_full)
    ses = rom_gym.session()

    ok, f1, msg1 = hgs.toggle_equipment_via_pause(
        ses,
        disable_items=("HiJump", "SpaceJump", "Gravity", "ScrewAttack"),
        disable_beams=("Wave", "Ice", "Charge"),
        reserve_mode="manual",
    )
    assert ok, f"disable failed: {msg1}"
    assert f1 > 0
    assert int(ses.state.game_state) == ram.GS_ORDINARY
    eq_items = int(ses.state.equipped_items)
    eq_beams = int(ses.state.equipped_beams)
    assert (eq_items & ram.HI_JUMP_MASK) == 0
    assert (eq_items & ram.SPACE_JUMP_MASK) == 0
    assert (eq_items & ram.GRAVITY_MASK) == 0
    assert (eq_items & ram.SCREW_ATTACK_MASK) == 0
    assert (eq_items & ram.VARIA_MASK) != 0
    assert (eq_beams & ram.WAVE_BEAM_MASK) == 0
    assert (eq_beams & ram.ICE_BEAM_MASK) == 0
    assert (eq_beams & ram.CHARGE_BEAM_MASK) == 0
    assert (eq_beams & ram.PLASMA_BEAM_MASK) != 0
    assert ram.read_wram_u16(rom_gym.env, 0x09C0) == 2

    # Drain reserves manually into damaged HP (299 + 150 = 449 <= 499), and re-enable HiJump, Gravity, Ice!
    ok2, f2, msg2 = hgs.toggle_equipment_via_pause(
        ses,
        enable_items=("HiJump", "Gravity"),
        enable_beams=("Ice",),
        drain_reserves=True,
    )
    assert ok2, f"re-enable + drain failed: {msg2}"
    assert f2 > 0
    assert int(ses.state.game_state) == ram.GS_ORDINARY
    assert int(ses.state.reserve_health) == 0
    assert int(ses.state.health) >= 440
    assert (int(ses.state.equipped_items) & (ram.HI_JUMP_MASK | ram.GRAVITY_MASK)) == (ram.HI_JUMP_MASK | ram.GRAVITY_MASK)
    assert (int(ses.state.equipped_beams) & ram.ICE_BEAM_MASK) != 0

    # Switch Reserve Mode back to AUTO ($09C0 == 1).
    ok3, _, msg3 = hgs.set_reserve_mode_via_pause(ses, "auto")
    assert ok3, f"set auto reserve failed: {msg3}"
    assert ram.read_wram_u16(rom_gym.env, 0x09C0) == 1

    # Case B: Partial inventory + Spazer toggle (no Plasma, missing Gravity/SpaceJump/ScrewAttack).
    lo_partial = MockLoadout(
        items=("Varia", "Morph", "HiJump"),
        beams=("Ice", "Spazer"),
        energy=199,
        max_energy=199,
    )
    assert rom_gym.warp(_DOOR_BLUE_BRINSTAR_ETANK_N1, lo_partial)
    ses_p = rom_gym.session()
    ok4, _, msg4 = hgs.disable_equipment_via_pause(ses_p, items=("HiJump",), beams=("Spazer",))
    assert ok4, f"partial disable failed: {msg4}"
    assert (int(ses_p.state.equipped_items) & ram.HI_JUMP_MASK) == 0
    assert (int(ses_p.state.equipped_beams) & ram.SPAZER_BEAM_MASK) == 0
    ok5, _, msg5 = hgs.enable_equipment_via_pause(ses_p, items=("HiJump",), beams=("Spazer",))
    assert ok5, f"partial enable failed: {msg5}"
    assert (int(ses_p.state.equipped_items) & ram.HI_JUMP_MASK) != 0
    assert (int(ses_p.state.equipped_beams) & ram.SPAZER_BEAM_MASK) != 0


# ---------------------------------------------------------------------------
# Real-ROM Tests: 2. Gate Glitches, Off-Screen / Hero Shots & Damage Boosts
# ---------------------------------------------------------------------------


@pytest.mark.rom
def test_rom_wave_gate_reverse_glitch(rom_gym: RoomGym) -> None:
    """Pink Brinstar Wave Gate Room (0xA130) Reverse Gate Glitch opens (17, 4) without Wave."""
    lo = MockLoadout(
        items=("Varia", "Morph", "Bombs", "HiJump"),
        beams=(),
        energy=199,
        max_energy=199,
        supers=5,
        max_supers=5,
    )
    assert rom_gym.warp(_DOOR_WAVE_GATE_N1, lo)
    ses = rom_gym.session()
    gates = hgs.find_closed_gates(ses)
    assert gates, "Expected closed gate PLM in 0xA130"
    gate = gates[0]

    ok, frames, msg = hgs.try_hard_glitch_solver(
        ses,
        None,
        room_id=hgs.ROOM_PINK_BRINSTAR_WAVE_GATE,
        from_node=1,
        to_node=2,
        goal_kind="door",
        strat_names=("Reverse Gate Glitch",),
    )
    assert ok, f"Wave Gate Reverse Glitch failed: {msg}"
    assert frames > 0
    assert hgs.is_gate_opened(ses, gate)
    assert int(ram.read_room_clipdata(rom_gym.env).clip[gate.top_gy, gate.gx]) == 0


@pytest.mark.rom
def test_rom_crab_gate_suitless_green_gate_glitch(rom_gym: RoomGym) -> None:
    """Crab Gate Room (0xD08A n2->n1) Suitless Green Gate Glitch without Gravity or HiJump."""
    lo = MockLoadout(
        items=("Varia", "Morph", "Bombs"),
        beams=(),
        energy=199,
        max_energy=199,
        supers=5,
        max_supers=5,
    )
    assert rom_gym.warp(_DOOR_CRAB_GATE_N2, lo)
    ses = rom_gym.session()
    gates = hgs.find_closed_gates(ses)
    assert gates and gates[0].is_green
    gate = gates[0]

    ok, frames, msg = hgs.try_hard_glitch_solver(
        ses,
        None,
        room_id=hgs.ROOM_CRAB_GATE,
        from_node=2,
        to_node=1,
        goal_kind="door",
        strat_names=("Suitless Green Gate Glitch",),
    )
    assert ok, f"Crab Gate Suitless Glitch failed: {msg}"
    assert frames > 0
    assert hgs.is_gate_opened(ses, gate)
    assert int(ses.state.samus_x) < gate.gx * 16


@pytest.mark.rom
def test_rom_un_farming_gate_glitch_missile_and_super(rom_gym: RoomGym) -> None:
    """Upper Norfair Farming Room (0xAF72) Gate Glitch works with BOTH Missile and Super."""
    for use_super in (False, True):
        lo = MockLoadout(
            items=("Varia", "Morph", "Bombs", "HiJump"),
            beams=(),
            energy=199,
            max_energy=199,
            missiles=10 if not use_super else 0,
            max_missiles=10,
            supers=5 if use_super else 0,
            max_supers=5,
        )
        assert rom_gym.warp(_DOOR_UN_FARMING_N1, lo)
        ses = rom_gym.session()
        gates = hgs.find_closed_gates(ses)
        assert gates
        gate = gates[0]

        ok, frames, msg = hgs.solve_un_farming_gate_glitch(ses, farm_if_needed=False, prefer_super=use_super, walk_through=True)
        assert ok, f"UN Farming Gate Glitch (super={use_super}) failed: {msg}"
        assert frames > 0
        assert hgs.is_gate_opened(ses, gate)
        assert int(ses.state.samus_x) < gate.gx * 16


@pytest.mark.rom
def test_rom_green_hill_zone_gate_glitch_no_hijump(rom_gym: RoomGym) -> None:
    """Green Hill Zone (0x9E52 n3->n1) Blue Gate Glitch without HiJump or Wave (15 Hard Gym fails)."""
    lo = MockLoadout(
        items=("Varia", "Morph", "Bombs"),
        beams=(),
        energy=199,
        max_energy=199,
        missiles=10,
        max_missiles=10,
    )
    assert rom_gym.warp(_DOOR_GREEN_HILL_ZONE_N3, lo)
    ses = rom_gym.session()
    gates = hgs.find_closed_gates(ses)
    assert gates
    gate = gates[0]

    ok, frames, msg = hgs.try_hard_glitch_solver(
        ses,
        None,
        room_id=hgs.ROOM_GREEN_HILL_ZONE,
        from_node=3,
        to_node=1,
        goal_kind="door",
        strat_names=("Gate Glitch",),
    )
    assert ok, f"Green Hill Zone Gate Glitch failed: {msg}"
    assert frames > 0
    assert hgs.is_gate_opened(ses, gate)
    assert int(ses.state.samus_x) < gate.gx * 16


@pytest.mark.rom
def test_rom_kronic_boost_gate_glitch_n1_and_n4_no_hijump(rom_gym: RoomGym) -> None:
    """Kronic Boost Room (0xAE74 n1/n4->n2) Blue Gate Glitch without HiJump or Wave (15 Hard Gym fails)."""
    lo = MockLoadout(
        items=("Varia", "Morph", "Bombs"),
        beams=(),
        energy=199,
        max_energy=199,
        missiles=10,
        max_missiles=10,
    )
    for from_node, ptr in ((1, _DOOR_KRONIC_BOOST_N1), (4, _DOOR_KRONIC_BOOST_N4)):
        assert rom_gym.warp(ptr, lo)
        ses = rom_gym.session()
        gates = hgs.find_closed_gates(ses)
        assert gates
        gate = gates[0]

        ok, frames, msg = hgs.try_hard_glitch_solver(
            ses,
            None,
            room_id=hgs.ROOM_KRONIC_BOOST,
            from_node=from_node,
            to_node=2,
            goal_kind="door",
            strat_names=("Gate Glitch",),
        )
        assert ok, f"Kronic Boost (n{from_node}->n2) Gate Glitch failed: {msg}"
        assert frames > 0
        assert hgs.is_gate_opened(ses, gate)
        assert int(ses.state.samus_x) < gate.gx * 16


@pytest.mark.rom
def test_rom_big_pink_offscreen_super_block(rom_gym: RoomGym) -> None:
    """Big Pink (0x9D19 n13->n7) Off-Screen Super Block breaks (69, 87) off-screen."""
    lo = MockLoadout(
        items=("Varia", "Morph", "Bombs", "HiJump"),
        beams=(),
        energy=199,
        max_energy=199,
        supers=5,
        max_supers=5,
        power_bombs=5,
        max_power_bombs=5,
    )
    assert rom_gym.warp(_DOOR_BIG_PINK_N6, lo)
    ses = rom_gym.session()
    assert int(ram.read_room_clipdata(rom_gym.env).clip[87, 69]) != 0

    ok, frames, msg = hgs.try_hard_glitch_solver(
        ses,
        None,
        room_id=hgs.ROOM_BIG_PINK,
        from_node=13,
        to_node=7,
        goal_kind="door",
        strat_names=("Off-Screen Super Block",),
    )
    assert ok, f"Big Pink Off-Screen Super failed: {msg}"
    assert frames > 0
    assert int(ram.read_room_clipdata(rom_gym.env).clip[87, 69]) == 0


@pytest.mark.rom
def test_rom_mama_turtle_shoot_down_right_item(rom_gym: RoomGym) -> None:
    """Mama Turtle Room (0xD055 n6->n3) Shoot Down and Grab Right Item collects item 0x8B."""
    lo = MockLoadout(
        items=("Varia", "Gravity", "Morph", "Bombs", "HiJump", "SpaceJump"),
        beams=(),
        energy=299,
        max_energy=299,
    )
    assert rom_gym.warp(_DOOR_MAMA_TURTLE_N1, lo)
    ses = rom_gym.session()
    # Navigate cleanly with inputs from n1 (41, 903) -> open vertical shaft (x=420) -> n6 safe ledge (708, 298)!
    for _ in range(180):
        ses.step(buttons("RIGHT", "B"), "test_mama_walk_shaft")
        if int(ses.state.samus_x) >= 420:
            break
    ok_n6, _ = hgs._climb_spacejump_to(
        ses,
        ((460, 560), (540, 340), (708, 298)),
        max_frames=460,
    )
    # Settle cleanly onto n6 safe ledge (708, 298) above (44, 29).
    for _ in range(90):
        if int(ses.state.vertical_direction) == 0 and int(ses.state.samus_x) >= 696 and int(ses.state.samus_y) <= 320:
            break
        dx = 708 - int(ses.state.samus_x)
        ses.step(buttons("RIGHT") if dx > 3 else (buttons("LEFT") if dx < -3 else idle_action()), "test_mama_land")
    assert ok_n6 and int(ses.state.samus_x) >= 680 and int(ses.state.samus_y) <= 320, (
        f"Failed to reach n6 ledge: ({ses.state.samus_x}, {ses.state.samus_y})"
    )

    ok, frames, msg = hgs.try_hard_glitch_solver(
        ses,
        (712, 472),
        room_id=hgs.ROOM_MAMA_TURTLE,
        from_node=6,
        to_node=3,
        goal_kind="item",
        strat_names=("Shoot Down and Grab Right Item",),
    )
    assert ok, f"Mama Turtle Shoot Down failed: {msg}"
    assert frames > 0
    assert int(ram.read_room_clipdata(rom_gym.env).clip[29, 44]) != 0xC
    assert hgs._item_bit_collected(ses, 0x8B)


@pytest.mark.rom
def test_rom_blue_brinstar_ceiling_damage_boost_zero_items(rom_gym: RoomGym) -> None:
    """Blue Brinstar E-Tank (0x9F64 n1->n3) Ceiling Damage Boost collects item 0x1D with 0 ITEMS."""
    lo = MockLoadout(items=(), beams=(), energy=99, max_energy=99)
    assert rom_gym.warp(_DOOR_BLUE_BRINSTAR_ETANK_N1, lo)
    ses = rom_gym.session()
    assert int(ses.state.collected_items) == 0 and int(ses.state.collected_beams) == 0

    ok, frames, msg = hgs.try_hard_glitch_solver(
        ses,
        (456, 552),
        room_id=hgs.ROOM_BLUE_BRINSTAR_ETANK,
        from_node=1,
        to_node=3,
        goal_kind="item",
        strat_names=("Ceiling Damage Boost",),
    )
    assert ok, f"Blue Brinstar Ceiling Damage Boost failed: {msg}"
    assert frames > 0
    assert hgs._item_bit_collected(ses, 0x1D)


# ---------------------------------------------------------------------------
# Real-ROM Tests: 3. Crystal Flash, X-Ray & Hard Room Clips
# ---------------------------------------------------------------------------


@pytest.mark.rom
def test_rom_crystal_flash_primitive(rom_gym: RoomGym) -> None:
    """Exact NTSC Crystal Flash climbs HP from 40 -> 299 and consumes 10M/10S/11PB."""
    lo = MockLoadout(
        items=("Varia", "Morph", "Bombs"),
        beams=(),
        energy=40,
        max_energy=299,
        reserve_energy=0,
        max_reserve_energy=0,
        missiles=15,
        max_missiles=15,
        supers=15,
        max_supers=15,
        power_bombs=15,
        max_power_bombs=15,
    )
    assert rom_gym.warp(_DOOR_BLUE_BRINSTAR_ETANK_N1, lo)
    ses = rom_gym.session()
    assert hgs.can_crystal_flash_state(ses.state)

    ok, frames, msg = hgs.perform_crystal_flash(ses)
    assert ok, f"Crystal Flash failed: {msg}"
    assert frames > 200
    assert int(ses.state.health) >= 250
    assert int(ses.state.missiles) == 5
    assert int(ses.state.super_missiles) == 5
    assert int(ses.state.power_bombs) == 4


@pytest.mark.rom
def test_rom_mission_impossible_crystal_flash_clip(rom_gym: RoomGym) -> None:
    """Mission Impossible Room (0x9E11 n2->n3) Crystal Flash Clip collects item 0x18."""
    lo = MockLoadout(
        items=("Varia", "Morph", "Bombs"),
        beams=(),
        energy=40,
        max_energy=299,
        missiles=15,
        max_missiles=15,
        supers=15,
        max_supers=15,
        power_bombs=15,
        max_power_bombs=15,
    )
    assert rom_gym.warp(_DOOR_MISSION_IMPOSSIBLE_N2, lo)
    ses = rom_gym.session()

    ok, frames, msg = hgs.try_hard_glitch_solver(
        ses,
        (104, 376),
        room_id=hgs.ROOM_MISSION_IMPOSSIBLE,
        from_node=2,
        to_node=3,
        goal_kind="item",
        strat_names=("Crystal Flash Clip",),
    )
    assert ok, f"Mission Impossible CF Clip failed: {msg}"
    assert frames > 200
    assert hgs._item_bit_collected(ses, 0x18)


@pytest.mark.rom
def test_rom_spring_ball_maze_crystal_flash_clip(rom_gym: RoomGym) -> None:
    """Lower Norfair Spring Ball Maze (0xB510 n2->n5) Crystal Flash Clip reaches y <= 110."""
    lo = MockLoadout(
        items=("Varia", "Gravity", "Morph", "Bombs", "HiJump"),
        beams=(),
        energy=40,
        max_energy=299,
        missiles=15,
        max_missiles=15,
        supers=15,
        max_supers=15,
        power_bombs=15,
        max_power_bombs=15,
    )
    assert rom_gym.warp(_DOOR_SPRING_BALL_MAZE_N2, lo)
    ses = rom_gym.session()

    ok, frames, msg = hgs.try_hard_glitch_solver(
        ses,
        None,
        room_id=hgs.ROOM_LN_SPRING_BALL_MAZE,
        from_node=2,
        to_node=5,
        goal_kind="door",
        strat_names=("Crystal Flash Clip",),
    )
    assert ok, f"LN Spring Ball Maze CF Clip failed: {msg}"
    assert frames > 200
    assert int(ses.state.samus_y) <= 110


@pytest.mark.rom
def test_rom_maridia_tube_clip_intact_tube(rom_gym: RoomGym) -> None:
    """Maridia Tube (0xCEFB n4->n1 & n4->n3) clips inside the INTACT glass tube."""
    lo = MockLoadout(items=("Varia", "Morph", "Bombs"), beams=(), energy=199, max_energy=199)
    for to_node in (1, 3):
        assert _warp_intact_maridia_tube(rom_gym, _DOOR_MARIDIA_TUBE_N4, lo)
        # Confirm glass tube event bit 0x08 is genuinely CLEAR (tube intact!).
        assert (ram.read_wram_u8(rom_gym.env, ram.ADDR_EVENT_FLAGS + 1) & 0x08) == 0
        ses = rom_gym.session()

        ok, frames, msg = hgs.try_hard_glitch_solver(
            ses,
            None,
            room_id=hgs.ROOM_MARIDIA_TUBE,
            from_node=4,
            to_node=to_node,
            goal_kind="door",
            strat_names=("Tube Clip",),
        )
        assert ok, f"Maridia Tube Clip (to_node={to_node}) failed: {msg}"
        assert frames > 0
        assert int(ses.state.samus_y) >= 372
        if to_node == 1:
            assert int(ses.state.samus_x) <= 96
        else:
            assert int(ses.state.samus_x) >= 210


@pytest.mark.rom
def test_rom_etecoon_beetom_clip(rom_gym: RoomGym) -> None:
    """Etecoon Energy Tank Room (0xA011 n3->n2) Beetom Clip clips through intact r15 crumbles."""
    lo = MockLoadout(
        items=("Varia", "Morph", "Bombs", "HiJump", "XRayScope"),
        beams=("Ice", "Wave"),
        energy=599,
        max_energy=599,
    )
    assert rom_gym.warp(_DOOR_ETECOON_ETANK_N3, lo)
    ses = rom_gym.session()

    ok, frames, msg = hgs.try_hard_glitch_solver(
        ses,
        None,
        room_id=hgs.ROOM_ETECOON_ETANK,
        from_node=3,
        to_node=2,
        goal_kind="door",
        strat_names=("Beetom Clip",),
    )
    assert ok, f"Etecoon Beetom Clip failed: {msg}"
    assert frames > 0
    assert int(ses.state.samus_y) <= 232
    cd = ram.read_room_clipdata(rom_gym.env)
    assert int(cd.clip[15, 7]) == 0xB and int(cd.clip[15, 8]) == 0xB and int(cd.clip[15, 9]) == 0xB


@pytest.mark.rom
def test_rom_east_pants_puyo_clip(rom_gym: RoomGym) -> None:
    """East Pants Room (0xD69A n3->n2) Puyo Clip clips through intact r26 crumbles to n2."""
    lo = MockLoadout(
        items=("Varia", "Gravity", "Morph", "Bombs", "HiJump", "SpaceJump", "XRayScope"),
        beams=("Ice",),
        energy=599,
        max_energy=599,
    )
    assert rom_gym.warp(_DOOR_EAST_PANTS_N1, lo)
    ses = rom_gym.session()

    ok, frames, msg = hgs.try_hard_glitch_solver(
        ses,
        None,
        room_id=hgs.ROOM_EAST_PANTS,
        from_node=3,
        to_node=2,
        goal_kind="door",
        strat_names=("Puyo Clip with Morph and X-Ray",),
    )
    assert ok, f"East Pants Puyo Clip failed: {msg}"
    assert frames > 0
    assert int(ses.state.samus_y) <= 405
    assert int(ses.state.samus_x) >= 180
    cd = ram.read_room_clipdata(rom_gym.env)
    assert int(cd.clip[26, 5]) == 0xB and int(cd.clip[26, 6]) == 0xB


@pytest.mark.rom
def test_rom_xray_standup_wait_iframes_camera_and_hero_shot(rom_gym: RoomGym) -> None:
    """Verify xray_stand_up, xray_wait_for_iframes, scroll_camera_for_shot, and try_hero_shot live."""
    lo = MockLoadout(
        items=("Varia", "Morph", "Bombs", "HiJump", "XRayScope"),
        beams=("Ice",),
        energy=199,
        max_energy=199,
        supers=5,
        max_supers=5,
    )
    assert rom_gym.warp(_DOOR_BLUE_BRINSTAR_ETANK_N1, lo)
    ses = rom_gym.session()

    # 1) X-Ray Stand-Up forces crouch (yr=16) -> standing (yr=21) with B cancel + turnaround.
    ok_su, f_su, msg_su = hgs.xray_stand_up(ses)
    assert ok_su, f"xray_stand_up failed: {msg_su}"
    assert f_su > 0
    assert ram.read_wram_u16(rom_gym.env, 0x0B00) >= 20

    # 2) X-Ray Wait for I-Frames freezes gameplay ($0A78 == 1) and exits cleanly ($0A78 == 0).
    ok_if, f_if, msg_if = hgs.xray_wait_for_iframes(ses, max_hold_frames=24, min_hold_frames=12)
    assert ok_if, f"xray_wait_for_iframes failed: {msg_if}"
    assert f_if > 0
    assert ram.read_wram_u16(rom_gym.env, 0x0A78) == 0

    # 3) Camera Manipulation scrolls cam_x right in Blue Brinstar E-Tank room.
    ok_cam, f_cam, msg_cam = hgs.scroll_camera_for_shot(ses, "right", pixels=32, max_frames=90)
    assert ok_cam, f"scroll_camera_for_shot failed: {msg_cam}"
    assert f_cam > 0

    # 4) Hero Shot selects Super, fires right, and follows projectile forward.
    ok_hs, f_hs, msg_hs = hgs.try_hero_shot(
        ses,
        (int(ses.state.samus_x) + 180, int(ses.state.samus_y)),
        weapon=2,
        follow_frames=24,
    )
    assert ok_hs, f"try_hero_shot failed: {msg_hs}"
    assert f_hs > 0


# ---------------------------------------------------------------------------
# Real-ROM Tests: 4. Wave 2.5 Multi-Entry, Loadout & Post-Glitch Regressions
# ---------------------------------------------------------------------------


@pytest.mark.rom
def test_rom_wave25_big_pink_multi_door_and_hijump_tunnel_roll(rom_gym: RoomGym) -> None:
    """Big Pink (0x9D19 n1/n8/n9->n7) navigates to n13, breaks (69, 87), and rolls through r87."""
    for door_ptr, lo_name in (
        (_DOOR_BIG_PINK_N1, "speed"),
        (_DOOR_BIG_PINK_N8, "suitless"),
        (_DOOR_BIG_PINK_N9, "early"),
    ):
        assert rom_gym.warp(door_ptr, LOADOUTS[lo_name])
        ses = rom_gym.session()
        ok, frames, msg = hgs.try_hard_glitch_solver(
            ses,
            (1240, 1419),
            room_id=hgs.ROOM_BIG_PINK,
            from_node=None,
            to_node=7,
            goal_kind="door",
            strat_names=("Off-Screen Super Block",),
        )
        assert ok, f"Big Pink dp=0x{door_ptr:04X} [{lo_name}] failed: {msg}"
        assert frames > 0
        assert int(ram.read_room_clipdata(rom_gym.env).clip[87, 69]) == 0
        assert int(ses.state.samus_x) >= 1136 or int(ses.state.room_id) != hgs.ROOM_BIG_PINK


@pytest.mark.rom
def test_rom_wave25_wave_gate_un_farming_kronic_ghz_gym_loadouts(rom_gym: RoomGym) -> None:
    """Verify RoomGym Hard loadouts on Wave Gate, UN Farming n3/suitless, Kronic n3, and GHZ."""
    # 1) Wave Gate (0xA130 n1->n2) with missiles+HiJump (speed & suitless).
    for lo_name in ("speed", "suitless"):
        assert rom_gym.warp(_DOOR_WAVE_GATE_N1, LOADOUTS[lo_name])
        ses = rom_gym.session()
        gate = hgs.find_closed_gates(ses)[0]
        ok, _, msg = hgs.try_hard_glitch_solver(
            ses, None, room_id=hgs.ROOM_PINK_BRINSTAR_WAVE_GATE, from_node=1, to_node=2, goal_kind="door",
        )
        assert ok and hgs.is_gate_opened(ses, gate), f"Wave Gate [{lo_name}] failed: {msg}"

    # 2) UN Farming (0xAF72): n1->n2 [suitless] and n3->n2 [early, suitless].
    for door_ptr, lo_name in ((_DOOR_UN_FARMING_N1, "suitless"), (_DOOR_UN_FARMING_N3, "early"), (_DOOR_UN_FARMING_N3, "suitless")):
        assert rom_gym.warp(door_ptr, LOADOUTS[lo_name])
        ses = rom_gym.session()
        ok, _, msg = hgs.try_hard_glitch_solver(
            ses, (41, 391), room_id=hgs.ROOM_UN_FARMING, from_node=None, to_node=2, goal_kind="door",
        )
        assert ok, f"UN Farming dp=0x{door_ptr:04X} [{lo_name}] failed: {msg}"

    # 3) Kronic Boost (0xAE74): bottom entry n3->n2 [early, ice].
    for lo_name in ("early", "ice"):
        assert rom_gym.warp(_DOOR_KRONIC_BOOST_N3, LOADOUTS[lo_name])
        ses = rom_gym.session()
        ok, _, msg = hgs.try_hard_glitch_solver(
            ses, (41, 391), room_id=hgs.ROOM_KRONIC_BOOST, from_node=3, to_node=2, goal_kind="door",
        )
        assert ok, f"Kronic Boost n3->n2 [{lo_name}] failed: {msg}"

    # 4) Green Hill Zone (0x9E52): n3->n2 [speed] reaches n2 ledge & n3->n4 [space] reaches n4.
    assert rom_gym.warp(_DOOR_GREEN_HILL_ZONE_N3, LOADOUTS["speed"])
    ses = rom_gym.session()
    ok_g2, _, msg_g2 = hgs.try_hard_glitch_solver(
        ses, (472, 139), room_id=hgs.ROOM_GREEN_HILL_ZONE, from_node=3, to_node=2, goal_kind="door",
    )
    assert ok_g2, f"GHZ n3->n2 [speed] failed: {msg_g2}"
    assert int(ses.state.room_id) != hgs.ROOM_GREEN_HILL_ZONE or (int(ses.state.samus_y) <= 180 and int(ses.state.samus_x) >= 400)

    assert rom_gym.warp(_DOOR_GREEN_HILL_ZONE_N3, LOADOUTS["space"])
    ses = rom_gym.session()
    ok_g4, _, msg_g4 = hgs.try_hard_glitch_solver(
        ses, (984, 392), room_id=hgs.ROOM_GREEN_HILL_ZONE, from_node=3, to_node=4, goal_kind="item",
    )
    assert ok_g4, f"GHZ n3->n4 [space] failed: {msg_g4}"
    assert int(ses.state.samus_x) >= 960 and 360 <= int(ses.state.samus_y) <= 410


@pytest.mark.rom
def test_rom_wave25_etecoon_suitless_sbm_varia_drain_and_mama_turtle_n1_n3(rom_gym: RoomGym) -> None:
    """Verify plain-Ice Etecoon clip (n3 & n4), Varia-off SBM CF clip, and suitless Mama Turtle n1->n3."""
    # 1) Etecoon (0xA011) plain-Ice (NO Wave!) suitless Beetom Clip from n3 and n4.
    for from_node, door_ptr, to_node, gk in (
        (3, _DOOR_ETECOON_ETANK_N3, 5, "item"),
        (4, _DOOR_ETECOON_ETANK_N4, 1, "door"),
    ):
        assert rom_gym.warp(door_ptr, LOADOUTS["suitless"])
        ses = rom_gym.session()
        ok, _, msg = hgs.try_hard_glitch_solver(
            ses, None, room_id=hgs.ROOM_ETECOON_ETANK, from_node=from_node, to_node=to_node, goal_kind=gk,
        )
        assert ok, f"Etecoon n{from_node}->n{to_node} [suitless] failed: {msg}"
        assert int(ses.state.samus_y) <= 240

    # 2) LN Spring Ball Maze (0xB510) suitless starts at 399 HP -> pause-disables Varia to drain -> CF clip!
    assert rom_gym.warp(_DOOR_SPRING_BALL_MAZE_N2, LOADOUTS["suitless"])
    ses = rom_gym.session()
    assert int(ses.state.health) == 399
    ok_sbm, _, msg_sbm = hgs.try_hard_glitch_solver(
        ses, None, room_id=hgs.ROOM_LN_SPRING_BALL_MAZE, from_node=2, to_node=1, goal_kind="door",
    )
    assert ok_sbm, f"LN Spring Ball Maze [suitless] Varia-drain CF clip failed: {msg_sbm}"
    assert int(ses.state.samus_y) <= 110
    assert (int(ses.state.equipped_items) & ram.VARIA_MASK) != 0

    # 3) Mama Turtle (0xD055) suitless n1->n3 (Ride Mama Turtle + right walljump + shoot down -> 0x8B).
    for lo_name in ("early", "suitless"):
        assert rom_gym.warp(_DOOR_MAMA_TURTLE_N1, LOADOUTS[lo_name])
        ses = rom_gym.session()
        ok_mt, _, msg_mt = hgs.try_hard_glitch_solver(
            ses, (712, 472), room_id=hgs.ROOM_MAMA_TURTLE, from_node=1, to_node=3, goal_kind="item",
        )
        assert ok_mt, f"Mama Turtle n1->n3 [{lo_name}] failed: {msg_mt}"
        assert hgs._item_bit_collected(ses, 0x8B)


# ---------------------------------------------------------------------------
# Real-ROM Tests: 5. Wave 3 Sphere-1 Hard Regressions (D055 & A1AD)
# ---------------------------------------------------------------------------


@pytest.mark.rom
def test_rom_wave3_mama_turtle_n1_n2_n3_suitless_spacejump(rom_gym: RoomGym) -> None:
    """Mama Turtle (0xD055) suitless SpaceJump clears n1->n2, n3->n2, and n3->n1 zero-damage."""
    # 1) n1->n2 with SpaceJump ONLY (no Gravity, no HiJump, no Morph, 99 HP).
    lo_sj_only = MockLoadout(items=("SpaceJump",), beams=(), energy=99, max_energy=99)
    assert rom_gym.warp(_DOOR_MAMA_TURTLE_N1, lo_sj_only)
    ses1 = rom_gym.session()
    ok1, f1, msg1 = hgs.try_hard_glitch_solver(
        ses1,
        (504, 168),
        room_id=hgs.ROOM_MAMA_TURTLE,
        from_node=1,
        to_node=2,
        goal_kind="item",
        strat_names=("Ride Mama Turtle", "Space Jump"),
    )
    assert ok1, f"Mama Turtle n1->n2 [SpaceJump-only] failed: {msg1}"
    assert f1 > 0
    assert hgs._item_bit_collected(ses1, 0x8A)
    assert int(ses1.state.health) >= 99

    # 2) Real chained n1->n3 -> snapshot with awake patrolling Mama Turtle -> verify BOTH n3->n2 and n3->n1!
    lo_morph_sj = MockLoadout(items=("Morph", "SpaceJump"), beams=(), energy=99, max_energy=99)
    assert rom_gym.warp(_DOOR_MAMA_TURTLE_N1, lo_morph_sj)
    ses_chain = rom_gym.session()
    ok_n3, _, msg_n3 = hgs.try_hard_glitch_solver(
        ses_chain, (712, 472), room_id=hgs.ROOM_MAMA_TURTLE, from_node=1, to_node=3, goal_kind="item",
    )
    assert ok_n3 and hgs._item_bit_collected(ses_chain, 0x8B), f"Chain setup n1->n3 failed: {msg_n3}"
    hp_at_n3 = int(ses_chain.state.health)
    snap_n3 = rom_gym.env.em.get_state()

    # 2a) n3->n2 from awake-Mama-Turtle state.
    ses_32 = rom_gym.session()
    ok_32, f_32, msg_32 = hgs.try_hard_glitch_solver(
        ses_32, (504, 168), room_id=hgs.ROOM_MAMA_TURTLE, from_node=3, to_node=2, goal_kind="item",
    )
    assert ok_32, f"Mama Turtle n3->n2 failed: {msg_32}"
    assert f_32 > 0
    assert hgs._item_bit_collected(ses_32, 0x8A)
    assert int(ses_32.state.health) >= hp_at_n3

    # 2b) n3->n1 zero-damage door exit from awake-Mama-Turtle state.
    rom_gym.env.em.set_state(snap_n3)
    ses_31 = rom_gym.session()
    ok_31, f_31, msg_31 = hgs.try_hard_glitch_solver(
        ses_31, (41, 903), room_id=hgs.ROOM_MAMA_TURTLE, from_node=3, to_node=1, goal_kind="door",
    )
    assert ok_31, f"Mama Turtle n3->n1 failed: {msg_31}"
    assert f_31 > 0
    assert int(ses_31.state.room_id) != hgs.ROOM_MAMA_TURTLE or int(ses_31.state.door_transition) != 0
    assert int(ses_31.state.health) == hp_at_n3


@pytest.mark.rom
def test_rom_wave3_blue_brinstar_boulder_right_exit_suitless(rom_gym: RoomGym) -> None:
    """Blue Brinstar Boulder Room (0xA1AD n2->n2) escapes suitless via High-Tide Crouch Jump + Down Grab."""
    lo = MockLoadout(items=("Morph", "SpeedBooster"), beams=(), energy=99, max_energy=99)
    assert rom_gym.warp(_DOOR_BLUE_BRINSTAR_BOULDER_N2, lo)
    ses = rom_gym.session()

    ok, frames, msg = hgs.try_hard_glitch_solver(
        ses,
        (492, 128),
        room_id=hgs.ROOM_BLUE_BRINSTAR_BOULDER,
        from_node=2,
        to_node=2,
        goal_kind="door",
    )
    assert ok, f"Blue Brinstar Boulder n2->n2 failed: {msg}"
    assert frames > 0
    assert int(ses.state.room_id) != hgs.ROOM_BLUE_BRINSTAR_BOULDER or int(ses.state.door_transition) != 0
    assert int(ses.state.door_def_ptr) == 0x8FE2
    assert int(ses.state.health) == 99
