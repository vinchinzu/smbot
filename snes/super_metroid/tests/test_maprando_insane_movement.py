"""Unit and real-ROM tests for Map Rando Insane+ acrobatic movement solvers.

All ROM tests warp into real rooms on ``DEFAULT_ROM`` via :class:`RoomGym`
(test setup only) and execute :mod:`super_metroid.maprando.insane_movement_solvers`
using 100% Clean SNES-12 inputs with ZERO RAM writes and ZERO opposing D-pad
frames in solver code.
"""

from __future__ import annotations

import ast
from collections import defaultdict
from pathlib import Path
from types import SimpleNamespace
import time

import numpy as np
import pytest

from retro_harness.controls import SNES_DOWN, SNES_LEFT, SNES_RIGHT, SNES_UP
from super_metroid import ram
from super_metroid.maprando import insane_movement_solvers as ims
from super_metroid.maprando import insane_registry, runner
from super_metroid.maprando.gym import DEFAULT_ROM, LOADOUTS, RoomGym
from super_metroid.maprando.live import LiveGuardEnv
from super_metroid.maprando.skill_index import MockLoadout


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


def test_zero_ram_writes_in_insane_movement_solvers() -> None:
    """Verify insane_movement_solvers.py performs ZERO WRAM/memory write calls."""
    src_path = Path(ims.__file__).resolve()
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
    assert not found, f"Forbidden RAM writes in insane_movement_solvers.py: {found}"


def test_can_handle_insane_movement_routing() -> None:
    # Specialized Insane+ movement rooms & node edges.
    assert ims.can_handle_insane_movement(ims.ROOM_THE_MOAT, 1, 2, "door")
    assert ims.can_handle_insane_movement(ims.ROOM_THE_MOAT, 1, 3, "item")
    assert not ims.can_handle_insane_movement(ims.ROOM_THE_MOAT, 2, 1, "door", strat_names=("Base",))
    assert ims.can_handle_insane_movement(ims.ROOM_MT_EVEREST, 2, 5, "door")
    assert ims.can_handle_insane_movement(ims.ROOM_CRAB_SHAFT, 1, 4, "door")
    assert ims.can_handle_insane_movement(ims.ROOM_ACID_STATUE, 1, 3, "door")
    assert ims.can_handle_insane_movement(ims.ROOM_BOULDER_ROOM, 3, 2, "door")
    assert not ims.can_handle_insane_movement(ims.ROOM_BOULDER_ROOM, 2, 1, "door", strat_names=("Base",))
    assert ims.can_handle_insane_movement(ims.ROOM_CRUMBLE_SHAFT, 2, 1, "door")
    assert ims.can_handle_insane_movement(ims.ROOM_CLIMB_SUPERS, 1, 6, "item")
    # Phase 2 wall-breaker rooms & exact edges (zero sibling overlap).
    assert ims.can_handle_insane_movement(ims.ROOM_RED_FISH_ROOM, 2, 1, "door")
    assert not ims.can_handle_insane_movement(ims.ROOM_RED_FISH_ROOM, 1, 2, "door", strat_names=("Base",))
    assert ims.can_handle_insane_movement(ims.ROOM_CLIMB, 5, 3, "door")
    assert ims.can_handle_insane_movement(ims.ROOM_CLIMB, 4, 3, "door")
    assert not ims.can_handle_insane_movement(ims.ROOM_CLIMB, 5, 1, "door", strat_names=("Base",))
    assert ims.can_handle_insane_movement(ims.ROOM_ICE_BEAM_SNAKE, 1, 2, "door")
    assert ims.can_handle_insane_movement(ims.ROOM_ICE_BEAM_SNAKE, 2, 3, "door")
    assert not ims.can_handle_insane_movement(ims.ROOM_ICE_BEAM_SNAKE, 2, 1, "door", strat_names=("Base",))
    # Explicit exclusion of sibling-owned rooms (Double Chamber n3->n4/n2 owned by tricks-exotic).
    assert not ims.can_handle_insane_movement(0xADAD, 3, 4, "item", strat_names=("Base",))
    assert not ims.can_handle_insane_movement(0xADAD, 3, 2, "door", strat_names=("Base",))

    # Generic rooms match via Insane+ movement strat keywords and reject unrelated strats.
    assert ims.can_handle_insane_movement(0x91F8, 1, 2, "door", strat_names=("Spring Fling",))
    assert ims.can_handle_insane_movement(0x91F8, 1, 2, "door", strat_names=("Gravity Jump",))
    assert ims.can_handle_insane_movement(0x91F8, 1, 2, "door", strat_names=("Bootless 2-Wide UWJ",))
    assert ims.can_handle_insane_movement(0x91F8, 1, 2, "door", strat_names=("Ceiling Bomb Jump",))
    assert ims.can_handle_insane_movement(0x91F8, 1, 2, "door", strat_names=("Bomb Jump Water Escape",))
    assert ims.can_handle_insane_movement(0x91F8, 1, 2, "door", strat_names=("Consecutive Crumble Jump",))
    assert ims.can_handle_insane_movement(0x91F8, 1, 2, "door", strat_names=("Diagonal Bomb Jump",))
    assert not ims.can_handle_insane_movement(0x91F8, 1, 2, "door", strat_names=("Base",))


def test_registry_discovers_insane_movement_and_respects_guards() -> None:
    avail = insane_registry.available_insane_solvers(refresh=True)
    assert "insane_movement" in avail
    assert insane_registry.can_handle_insane(ims.ROOM_THE_MOAT, 1, 2, "door", refresh=True)
    assert insane_registry.can_handle_insane(ims.ROOM_CRAB_SHAFT, 1, 4, "door")
    assert insane_registry.can_handle_insane(0x91F8, 1, 2, "door", strat_names=("Gravity Jump",))

    # Deadline / room mismatch / live guard checks fail cleanly without touching emulator.
    dummy_ses = SimpleNamespace(
        env=SimpleNamespace(),
        state=SimpleNamespace(room_id=ims.ROOM_THE_MOAT),
        frame=0,
        frames=[],
    )
    ok, used, det = ims.try_insane_movement_solver(
        dummy_ses, (476, 139), room_id=ims.ROOM_THE_MOAT, deadline=time.monotonic() - 1.0
    )
    assert (ok, used, det) == (False, 0, "deadline_exceeded")

    ok2, used2, det2 = ims.try_insane_movement_solver(
        dummy_ses, (476, 139), room_id=ims.ROOM_CRAB_SHAFT
    )
    assert (ok2, used2, det2) == (False, 0, "room_id_mismatch")

    live_ses = SimpleNamespace(
        env=LiveGuardEnv(SimpleNamespace()),
        state=SimpleNamespace(room_id=ims.ROOM_CRUMBLE_SHAFT),
        frame=0,
        frames=[],
    )
    ok3, used3, det3 = ims.try_insane_movement_solver(
        live_ses, (248, 136), room_id=ims.ROOM_CRUMBLE_SHAFT, from_node=2, to_node=1
    )
    assert not ok3 and used3 == 0 and "live_guard" in det3


# ---------------------------------------------------------------------------
# Real ROM Tests (RoomGym setup only; solver runs 100% Clean inputs)
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def rom_gym() -> tuple[RoomGym, dict[int, list[int]]]:
    if not DEFAULT_ROM.exists():
        pytest.skip(f"Map Rando ROM not present: {DEFAULT_ROM}")
    gym = RoomGym(DEFAULT_ROM, preset="Insane+")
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
) -> runner.MapRandoSession:
    gym, by_dst = rom_gym
    for ptr in by_dst.get(room_id, ()):
        if gym.warp(ptr, loadout):
            perc = runner.perceive_room(gym.env, gym.logic)
            if perc.room_id == room_id and perc.node_id == node_id:
                return gym.session()
    pytest.fail(f"Could not warp to room 0x{room_id:04X} node {node_id} on {gym.rom}")


@pytest.mark.rom
def test_rom_moat_double_spring_fling(rom_gym: tuple[RoomGym, dict[int, list[int]]]) -> None:
    """The Moat (0x95FF n1->n2): Morph+SpringBall ONLY crosses entire Moat + grabs item."""
    ses = _warp_room_node(rom_gym, ims.ROOM_THE_MOAT, 1, MockLoadout(items=frozenset({"Morph", "SpringBall"})))
    w0 = ram.read_bank7e_wram(ses.env)
    bits0 = bytes(w0[ram.ADDR_ITEM_BITS : ram.ADDR_ITEM_BITS + 32])

    ok, used, det = ims.try_insane_movement_solver(
        ses,
        (476, 139),
        room_id=ims.ROOM_THE_MOAT,
        from_node=1,
        to_node=2,
        goal_kind="door",
        strat_names=("Spring Fling",),
    )
    assert ok, f"Moat Double Spring Fling failed: {det}"
    assert used > 0
    _assert_clean_frames(ses.frames)
    w1 = ram.read_bank7e_wram(ses.env)
    bits1 = bytes(w1[ram.ADDR_ITEM_BITS : ram.ADDR_ITEM_BITS + 32])
    assert bits1 != bits0, "expected Moat pillar item to be collected mid-flight"
    assert int(ses.state.room_id) != ims.ROOM_THE_MOAT or int(ses.state.samus_x) >= 416


@pytest.mark.rom
def test_rom_mt_everest_gravity_jump(rom_gym: tuple[RoomGym, dict[int, list[int]]]) -> None:
    """Mt. Everest (0xD0B9 n2): Gravity ONLY rockets 397px straight onto central peak."""
    ses = _warp_room_node(rom_gym, ims.ROOM_MT_EVEREST, 2, MockLoadout(items=frozenset({"Gravity"})))
    y0 = int(ses.state.samus_y)

    ok, used, det = ims.try_insane_movement_solver(
        ses,
        (493, 558),
        room_id=ims.ROOM_MT_EVEREST,
        from_node=2,
        to_node=5,
        goal_kind="door",
        strat_names=("Gravity Jump",),
    )
    assert ok, f"Mt. Everest Gravity Jump failed: {det}"
    assert used > 0
    _assert_clean_frames(ses.frames)
    assert y0 - int(ses.state.samus_y) >= 350, f"expected >=350px climb, got {y0 - int(ses.state.samus_y)}"
    assert int(ses.state.health) == 99


@pytest.mark.rom
def test_rom_crab_shaft_bootless_2wide_uwj(rom_gym: tuple[RoomGym, dict[int, list[int]]]) -> None:
    """Crab Shaft (0xD1A3 n1->n4): ZERO ITEMS climbs entire 2-wide underwater shaft damageless."""
    ses = _warp_room_node(rom_gym, ims.ROOM_CRAB_SHAFT, 1, MockLoadout(items=frozenset()))

    ok, used, det = ims.try_insane_movement_solver(
        ses,
        (107, 139),
        room_id=ims.ROOM_CRAB_SHAFT,
        from_node=1,
        to_node=4,
        goal_kind="door",
        strat_names=("Bootless 2-Wide UWJ",),
    )
    assert ok, f"Crab Shaft Bootless 2-Wide UWJ failed: {det}"
    assert used > 0
    _assert_clean_frames(ses.frames)
    assert int(ses.state.samus_y) <= 180
    assert int(ses.state.health) == 99


@pytest.mark.rom
def test_rom_acid_statue_ceiling_bomb_jump(rom_gym: tuple[RoomGym, dict[int, list[int]]]) -> None:
    """Acid Statue Room (0xB1E5 n1->n3): Varia+Morph+Bombs ONLY glides 241px damageless."""
    ses = _warp_room_node(
        rom_gym,
        ims.ROOM_ACID_STATUE,
        1,
        MockLoadout(items=frozenset({"Varia", "Morph", "Bombs"}), energy=199, max_energy=199),
    )

    ok, used, det = ims.try_insane_movement_solver(
        ses,
        (117, 185),
        room_id=ims.ROOM_ACID_STATUE,
        from_node=1,
        to_node=3,
        goal_kind="door",
        strat_names=("Ceiling Bomb Jump",),
    )
    assert ok, f"Acid Statue Ceiling Bomb Jump failed: {det}"
    assert used > 0
    _assert_clean_frames(ses.frames)
    assert int(ses.state.samus_x) <= 140
    assert int(ses.state.health) == 199


@pytest.mark.rom
def test_rom_boulder_room_water_escape(rom_gym: tuple[RoomGym, dict[int, list[int]]]) -> None:
    """Blue Brinstar Boulder Room (0xA1AD): Morph+Bombs ONLY escapes tide via IBJ out right door."""
    ses = _warp_room_node(
        rom_gym, ims.ROOM_BOULDER_ROOM, 2, MockLoadout(items=frozenset({"Morph", "Bombs"}))
    )

    ok, used, det = ims.try_insane_movement_solver(
        ses,
        (480, 139),
        room_id=ims.ROOM_BOULDER_ROOM,
        from_node=3,
        to_node=2,
        goal_kind="door",
        strat_names=("Bomb Jump Water Escape",),
    )
    assert ok, f"Boulder Room Water Escape failed: {det}"
    assert used > 0
    _assert_clean_frames(ses.frames)
    assert int(ses.state.room_id) != ims.ROOM_BOULDER_ROOM or int(ses.state.game_state) in (9, 10, 11)
    assert int(ses.state.health) == 99


@pytest.mark.rom
def test_rom_crumble_shaft_consecutive_jumps(rom_gym: tuple[RoomGym, dict[int, list[int]]]) -> None:
    """Crumble Shaft (0xA8F8 n2->n1): Varia ONLY climbs all 10 crumble platforms & exits n1."""
    ses = _warp_room_node(
        rom_gym,
        ims.ROOM_CRUMBLE_SHAFT,
        2,
        MockLoadout(items=frozenset({"Varia"}), energy=199, max_energy=199),
    )

    ok, used, det = ims.try_insane_movement_solver(
        ses,
        (248, 136),
        room_id=ims.ROOM_CRUMBLE_SHAFT,
        from_node=2,
        to_node=1,
        goal_kind="door",
        strat_names=("Consecutive Crumble Jump",),
    )
    assert ok, f"Crumble Shaft Consecutive Jumps failed: {det}"
    assert used > 0
    _assert_clean_frames(ses.frames)
    assert int(ses.state.room_id) != ims.ROOM_CRUMBLE_SHAFT or int(ses.state.game_state) in (9, 10, 11)
    assert int(ses.state.health) == 199


@pytest.mark.rom
def test_rom_climb_supers_diagonal_bomb_jump(rom_gym: tuple[RoomGym, dict[int, list[int]]]) -> None:
    """Climb Supers Room (0x99F9): Morph+Bombs ONLY open-air Diagonal Bomb Jump over spikes."""
    ses = _warp_room_node(
        rom_gym, ims.ROOM_CLIMB_SUPERS, 1, MockLoadout(items=frozenset({"Morph", "Bombs"}))
    )

    ok, used, det = ims.try_insane_movement_solver(
        ses,
        (195, 78),
        room_id=ims.ROOM_CLIMB_SUPERS,
        from_node=1,
        to_node=6,
        goal_kind="item",
        strat_names=("Diagonal Bomb Jump",),
    )
    assert ok, f"Climb Supers Diagonal Bomb Jump failed: {det}"
    assert used > 0
    _assert_clean_frames(ses.frames)
    assert int(ses.state.samus_x) >= 190
    assert int(ses.state.samus_y) <= 82
    assert int(ses.state.health) == 99


@pytest.mark.rom
def test_rom_red_fish_room_insane_n2_to_n1(rom_gym: tuple[RoomGym, dict[int, list[int]]]) -> None:
    """Red Fish Room (0xD104 n2->n1): suitless beam ascent + tunnel exit damageless."""
    gym, _ = rom_gym
    rf_ptrs = {nid: n.door_ptr for nid, n in gym.logic.by_snes_room_id(ims.ROOM_RED_FISH_ROOM).nodes.items()}
    ses = _warp_room_node(rom_gym, ims.ROOM_RED_FISH_ROOM, 2, LOADOUTS["insane_cf"])

    ok, used, det = ims.try_insane_movement_solver(
        ses,
        (8, 136),
        room_id=ims.ROOM_RED_FISH_ROOM,
        from_node=2,
        to_node=1,
        goal_kind="door",
        jobs=1,
    )
    assert ok, f"Red Fish Room n2->n1 failed: {det}"
    assert used > 0
    _assert_clean_frames(ses.frames)
    assert int(ses.state.room_id) != ims.ROOM_RED_FISH_ROOM
    assert int(ses.state.door_def_ptr) == rf_ptrs[1]
    assert int(ses.state.health) == 49


@pytest.mark.rom
@pytest.mark.parametrize(("from_node", "loadout_name"), [(5, "insane_cf"), (4, "insane_low")])
def test_rom_climb_insane_to_n3(
    rom_gym: tuple[RoomGym, dict[int, list[int]]], from_node: int, loadout_name: str
) -> None:
    """Climb (0x96BA n5/n4 -> n3): PB-gated shaft rollout climb exits top-right door."""
    gym, _ = rom_gym
    cl_ptrs = {nid: n.door_ptr for nid, n in gym.logic.by_snes_room_id(ims.ROOM_CLIMB).nodes.items()}
    ses = _warp_room_node(rom_gym, ims.ROOM_CLIMB, from_node, LOADOUTS[loadout_name])

    ok, used, det = ims.try_insane_movement_solver(
        ses,
        (760, 136),
        room_id=ims.ROOM_CLIMB,
        from_node=from_node,
        to_node=3,
        goal_kind="door",
    )
    assert ok, f"Climb n{from_node}->n3 failed: {det}"
    assert used > 0
    _assert_clean_frames(ses.frames)
    assert int(ses.state.room_id) != ims.ROOM_CLIMB
    assert int(ses.state.door_def_ptr) == cl_ptrs[3]
    assert int(ses.state.health) > 0


@pytest.mark.rom
@pytest.mark.parametrize(
    ("from_node", "to_node", "loadout_name"),
    [(1, 2, "insane_low"), (2, 3, "insane_cf")],
)
def test_rom_ice_beam_snake_insane(
    rom_gym: tuple[RoomGym, dict[int, list[int]]],
    from_node: int,
    to_node: int,
    loadout_name: str,
) -> None:
    """Ice Beam Snake Room (0xA8B9 n1->n2 & n2->n3): heated traversal w/ Manual Reserve."""
    gym, _ = rom_gym
    sn_ptrs = {nid: n.door_ptr for nid, n in gym.logic.by_snes_room_id(ims.ROOM_ICE_BEAM_SNAKE).nodes.items()}
    ses = _warp_room_node(rom_gym, ims.ROOM_ICE_BEAM_SNAKE, from_node, LOADOUTS[loadout_name])

    ok, used, det = ims.try_insane_movement_solver(
        ses,
        None,
        room_id=ims.ROOM_ICE_BEAM_SNAKE,
        from_node=from_node,
        to_node=to_node,
        goal_kind="door",
    )
    assert ok, f"Ice Beam Snake n{from_node}->n{to_node} failed: {det}"
    assert used > 0
    _assert_clean_frames(ses.frames)
    assert int(ses.state.room_id) != ims.ROOM_ICE_BEAM_SNAKE
    assert int(ses.state.door_def_ptr) == sn_ptrs[to_node]
    assert int(ses.state.health) > 0
