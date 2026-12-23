"""Offline and live ROM tests for the Map Rando runner, perception, beam goals, and CLI."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from retro_harness import fastcore
from super_metroid import plm, ram
from super_metroid.maprando import (
    BlindWorldGraph,
    MapRandoRunReport,
    RoomLogicIndex,
    RoomPerception,
    StepRecord,
    navigate_in_room,
    perceive_room,
    run_blind_maprando,
)
from super_metroid.maprando import __main__ as mr_cli
from super_metroid.maprando import runner as mr_runner
from super_metroid.rooms import pathfind
from super_metroid.routes.skills import beam


def _put_u16(buf: np.ndarray, addr: int, val: int) -> None:
    buf[addr] = val & 0xFF
    buf[addr + 1] = (val >> 8) & 0xFF


class _FakeEnv:
    """Minimal in-memory WRAM emulator stub for offline runner tests."""

    def __init__(self, wram: np.ndarray, *, rom_path: str = "/tmp/fake.sfc") -> None:
        self.wram = wram
        self.rom_path = rom_path
        self.snapshots: list[bytes] = []
        self.step_count = 0
        self.em = self
        self.data = SimpleNamespace(
            memory=SimpleNamespace(blocks={ram.SNES_WRAM_BANK: self.wram}),
            update_ram=lambda: None,
        )

    def get_ram(self) -> np.ndarray:
        return self.wram[:0x2000]

    def get_state(self) -> bytes:
        return bytes(self.wram)

    def set_state(self, blob: bytes) -> None:
        self.wram[:] = np.frombuffer(blob, dtype=np.uint8)

    def reset(self) -> tuple[np.ndarray, dict[str, Any]]:
        return np.zeros((1, 1, 3), dtype=np.uint8), {}

    def step(self, _action: np.ndarray) -> tuple[np.ndarray, float, bool, bool, dict[str, Any]]:
        self.step_count += 1
        return np.zeros((1, 1, 3), dtype=np.uint8), 0.0, False, False, {}


def _make_wram_room(
    *,
    room_id: int,
    width: int,
    height: int,
    samus_x: int,
    samus_y: int,
    health: int = 99,
    max_health: int = 99,
    door_def_ptr: int = 0,
    collected_items: int = 0,
    collected_beams: int = 0,
    missiles: int = 0,
    max_missiles: int = 0,
    supers: int = 0,
    max_supers: int = 0,
    pbs: int = 0,
    max_pbs: int = 0,
    reserve: int = 0,
    max_reserve: int = 0,
) -> np.ndarray:
    wram = np.zeros(0x20000, dtype=np.uint8)
    _put_u16(wram, ram.ADDR_GAME_STATE, ram.GS_ORDINARY)
    _put_u16(wram, ram.ADDR_ROOM_ID, room_id)
    _put_u16(wram, ram.ADDR_ROOM_WIDTH, width)
    _put_u16(wram, ram.ADDR_ROOM_HEIGHT, height)
    _put_u16(wram, ram.ADDR_SAMUS_X, samus_x)
    _put_u16(wram, ram.ADDR_SAMUS_Y, samus_y)
    _put_u16(wram, ram.ADDR_HEALTH, health)
    _put_u16(wram, ram.ADDR_MAX_HEALTH, max_health)
    _put_u16(wram, ram.ADDR_DOOR_DEF_PTR, door_def_ptr)
    _put_u16(wram, ram.ADDR_COLLECTED_ITEMS, collected_items)
    _put_u16(wram, ram.ADDR_EQUIPPED_ITEMS, collected_items)
    _put_u16(wram, ram.ADDR_COLLECTED_BEAMS, collected_beams)
    _put_u16(wram, ram.ADDR_EQUIPPED_BEAMS, collected_beams)
    _put_u16(wram, ram.ADDR_MISSILES, missiles)
    _put_u16(wram, ram.ADDR_MAX_MISSILES, max_missiles)
    _put_u16(wram, ram.ADDR_SUPER_MISSILES, supers)
    _put_u16(wram, ram.ADDR_MAX_SUPER_MISSILES, max_supers)
    _put_u16(wram, ram.ADDR_POWER_BOMBS, pbs)
    _put_u16(wram, ram.ADDR_MAX_POWER_BOMBS, max_pbs)
    _put_u16(wram, ram.ADDR_RESERVE_HEALTH, reserve)
    _put_u16(wram, ram.ADDR_MAX_RESERVE_HEALTH, max_reserve)
    _put_u16(wram, mr_runner._ADDR_SAMUS_INPUT_HANDLER, mr_runner._SAMUS_INPUT_NORMAL)
    return wram


def _set_clip_tile(wram: np.ndarray, width: int, bx: int, by: int, clip_nibble: int, bts: int = 0) -> None:
    idx = by * width + bx
    _put_u16(wram, ram.ADDR_LEVEL_DATA + 2 * idx, (clip_nibble & 0xF) << 12)
    wram[ram.ADDR_BTS_DATA + idx] = bts & 0xFF


def _add_plm(wram: np.ndarray, width: int, slot: int, plm_id: int, bx: int, by: int, arg: int = 0) -> None:
    _put_u16(wram, plm.ADDR_PLM_ID + 2 * slot, plm_id)
    _put_u16(wram, plm.ADDR_PLM_BLOCK + 2 * slot, (by * width + bx) * 2)
    _put_u16(wram, plm.ADDR_PLM_INST + 2 * slot, 0xE000)
    _put_u16(wram, plm.ADDR_PLM_ROOM_ARG + 2 * slot, arg)


# ---------------------------------------------------------------------------
# Offline tests: beam.py goal extensions
# ---------------------------------------------------------------------------


def test_beam_features_and_new_goal_types() -> None:
    wram = _make_wram_room(
        room_id=0xACB3,
        width=16,
        height=16,
        samus_x=100,
        samus_y=100,
        max_supers=10,
        max_pbs=10,
        max_reserve=100,
        collected_items=ram.VARIA_MASK,
    )
    env = _FakeEnv(wram)
    feat = beam._features(env)
    assert feat["max_supers"] == 10
    assert feat["max_reserve"] == 100
    assert feat["max_power_bombs"] == 10

    words = np.array(
        [int(wram[a]) | (int(wram[a + 1]) << 8) for a in beam._FEAT_ADDRS],
        dtype=np.uint16,
    )
    feat_w = beam._features_from_words(words)
    assert feat_w["max_supers"] == 10
    assert feat_w["max_reserve"] == 100
    assert feat_w["max_power_bombs"] == 10

    base = dict(
        room=0xACB3,
        guide=((100, 100), (120, 100)),
        chords=("-",),
        goal_x=(80, 140),
        goal_y=(80, 140),
    )

    # power_bombs: backward-compatible with goal_items=0 AND supports 2nd+ pack
    assert beam.is_goal(beam.BeamSpec(**base, goal="power_bombs", goal_items=0), feat) is True
    assert beam.is_goal(beam.BeamSpec(**base, goal="power_bombs", goal_items=10), feat) is True
    assert beam.is_goal(beam.BeamSpec(**base, goal="power_bombs", goal_items=15), feat) is False

    # supers & reserve
    assert beam.is_goal(beam.BeamSpec(**base, goal="supers", goal_items=0), feat) is True
    assert beam.is_goal(beam.BeamSpec(**base, goal="supers", goal_items=10), feat) is True
    assert beam.is_goal(beam.BeamSpec(**base, goal="supers", goal_items=15), feat) is False
    assert beam.is_goal(beam.BeamSpec(**base, goal="reserve", goal_items=0), feat) is True
    assert beam.is_goal(beam.BeamSpec(**base, goal="reserve", goal_items=100), feat) is True
    assert beam.is_goal(beam.BeamSpec(**base, goal="reserve", goal_items=200), feat) is False

    # pickup: requires non-empty goal_words + matching room
    assert beam.is_goal(beam.BeamSpec(**base, goal="pickup", goal_words=()), feat) is False
    assert beam.is_goal(beam.BeamSpec(**base, goal="pickup", goal_words=((0xD870, 1, 1),)), feat) is True
    assert beam.is_goal(beam.BeamSpec(**{**base, "room": 0x91F8}, goal="pickup", goal_words=((0xD870, 1, 1),)), feat) is False

    # item: preserves bitmask and handles goal_items=0
    assert beam.is_goal(beam.BeamSpec(**base, goal="item", goal_items=ram.VARIA_MASK), feat) is True
    assert beam.is_goal(beam.BeamSpec(**base, goal="item", goal_items=ram.MORPH_BALL_MASK), feat) is False
    assert beam.is_goal(beam.BeamSpec(**base, goal="item", goal_items=0), feat) is True
    empty_feat = {**feat, "items": 0}
    assert beam.is_goal(beam.BeamSpec(**base, goal="item", goal_items=0), empty_feat) is False
    assert beam.is_goal(beam.BeamSpec(**base, goal="item", goal_items=0, goal_words=((0xD870, 1, 1),)), empty_feat) is True


# ---------------------------------------------------------------------------
# Offline tests: perceive_room
# ---------------------------------------------------------------------------


def test_perceive_room_landing_site_ship_and_doors() -> None:
    logic = RoomLogicIndex.load_default()
    wram = _make_wram_room(
        room_id=0x91F8,
        width=144,
        height=80,
        samus_x=1152,
        samus_y=1088,
        door_def_ptr=0x8AEA,  # Moat door ptr (unrelated to Landing Site)
    )
    # 4 doors in clipdata
    for bx, by in ((0, 40), (0, 72), (143, 24), (143, 72)):
        for dy in range(4):
            _set_clip_tile(wram, 144, bx, by - 2 + dy, 0x9)
    # Add a yellow lock on Bottom Right Door (142, 70) and green lock on Top Left (1, 38)
    _add_plm(wram, 144, 0, 0xC85A, 142, 70)
    _add_plm(wram, 144, 1, 0xC878, 1, 38)
    # Mark Kraid defeated in boss bits ($7E:D828 + 1, mask 0x01)
    wram[ram.ADDR_BOSS_BITS + 1] = 0x01

    env = _FakeEnv(wram)
    perc = perceive_room(env, logic, previous_room=None)
    assert isinstance(perc, RoomPerception)
    assert perc.room_id == 0x91F8
    assert perc.room_name == "Landing Site"
    assert perc.node_id == 5  # Ship!
    assert perc.door_locks == {4: "yellow", 1: "green"}
    assert set(perc.door_positions_px.keys()) == {1, 2, 3, 4}
    assert "f_DefeatedKraid" in perc.defeated_boss_flags


def test_perceive_room_randomized_door_ptr_uses_proximity_and_items() -> None:
    logic = RoomLogicIndex.load_default()
    # The Moat (0x95FF): width=32, height=32, Samus arrives at Right Door (472, 139)
    # while $7E:078D still holds Landing Site's outgoing door pointer (0x8916)!
    wram = _make_wram_room(
        room_id=0x95FF,
        width=32,
        height=32,
        samus_x=472,
        samus_y=139,
        door_def_ptr=0x8916,
    )
    for dy in range(4):
        _set_clip_tile(wram, 32, 0, 6 + dy, 0x9)   # Left Door (node 1)
        _set_clip_tile(wram, 32, 31, 6 + dy, 0x9)  # Right Door (node 2)
    # Blue closing door behind Samus (should be ignored in door_locks)
    _add_plm(wram, 32, 38, 0xC8BA, 30, 6)
    # Visible Varia Suit at (14, 9)
    _add_plm(wram, 32, 39, 0xEF07, 14, 9, arg=4)

    env = _FakeEnv(wram)
    perc = perceive_room(env, logic, previous_room=0x91F8, previous_door_ptr=0x8916)
    assert perc.room_id == 0x95FF
    assert perc.node_id == 2  # Right Door by proximity, not fooled by 0x8916
    assert perc.door_locks == {}  # blue closing door excluded
    assert perc.visible_items == {3: "varia_suit"}
    assert perc.item_positions_px == {3: (14 * 16 + 8, 9 * 16 + 8)}
    assert perc.item_plm_slots == {3: 39}
    assert perc.item_plm_args == {3: 4}


# ---------------------------------------------------------------------------
# Offline tests: navigate_in_room helpers & specs
# ---------------------------------------------------------------------------


def test_item_goal_config_all_item_kinds() -> None:
    wram = _make_wram_room(
        room_id=0xACB3,
        width=32,
        height=64,
        samus_x=100,
        samus_y=100,
        max_missiles=5,
        max_supers=5,
        max_pbs=5,
        max_health=199,
        max_reserve=100,
    )
    _add_plm(wram, 32, 39, 0xF700, 20, 60, arg=0x40)
    env = _FakeEnv(wram)
    st = ram.parse_env_state(env)

    assert mr_runner._item_goal_config(env, st, item_plm_slot=39, item_name="varia_suit") == ("item", ram.VARIA_MASK, ())
    assert mr_runner._item_goal_config(env, st, item_plm_slot=39, item_name="charge_beam") == ("beam", ram.CHARGE_BEAM_MASK, ())
    assert mr_runner._item_goal_config(env, st, item_plm_slot=39, item_name="missile") == ("missiles", 10, ())
    assert mr_runner._item_goal_config(env, st, item_plm_slot=39, item_name="super_missile") == ("supers", 10, ())
    assert mr_runner._item_goal_config(env, st, item_plm_slot=39, item_name="power_bomb") == ("power_bombs", 10, ())
    assert mr_runner._item_goal_config(env, st, item_plm_slot=39, item_name="energy_tank") == ("energy", 299, ())
    assert mr_runner._item_goal_config(env, st, item_plm_slot=39, item_name="reserve_tank") == ("reserve", 200, ())

    # Map Rando "nothing" uses $7E:D870 item bit word goal!
    goal, gitems, gwords = mr_runner._item_goal_config(env, st, item_plm_slot=39, item_name="nothing")
    assert goal == "pickup"
    assert gitems == 0
    assert gwords == ((ram.ADDR_ITEM_BITS + (0x40 >> 3), 1, 1 << (0x40 & 7)),)


def test_build_leg_spec_and_long_leg_splitting() -> None:
    wram = _make_wram_room(
        room_id=0xACB3,
        width=16,
        height=16,
        samus_x=40,
        samus_y=40,
        health=99,
        collected_items=ram.MORPH_BALL_MASK,
        pbs=5,
        max_pbs=5,
    )
    # Place a floor shot block (0xC) at (5, 6)
    _set_clip_tile(wram, 16, 5, 6, 0xC, 0x00)
    env = _FakeEnv(wram)
    cd = ram.read_room_clipdata(env)
    caps = pathfind.inventory_caps_from_state(ram.parse_env_state(env))

    desc_leg = pathfind.GuideLeg(
        guide=((88, 40), (88, 120)),
        ascending=False,
        needs_morph=False,
        needs_bomb=False,
        needs_shoot=True,
        needs_power_bomb=False,
        needs_super=False,
        goal_x=(64, 112),
        goal_y=(96, 144),
    )
    spec = mr_runner._build_leg_spec(
        env,
        cd,
        caps,
        desc_leg,
        start_room_id=0xACB3,
        target_px=(88, 120),
        is_final=True,
        goal_kind="door",
        item_plm_slot=None,
        item_name=None,
        lock_color="yellow",
        width=160,
        max_frames=600,
        tube=64.0,
        rom_path="/tmp/fake.sfc",
        jobs=2,
    )
    assert spec.goal == "door"
    assert "D+X" in spec.chords
    assert "X/-/-" in spec.chords
    assert "SE/-/-" in spec.chords
    assert spec.max_damage == 79
    assert any(addr == mr_runner._block_wram_addr(5, 6, 16) for addr, *_ in spec.reward)

    pb_leg = pathfind.GuideLeg(
        guide=((88, 120), (88, 40)),
        ascending=True, needs_morph=True, needs_bomb=False, needs_shoot=True,
        needs_power_bomb=True, needs_super=False,
        goal_x=(64, 112), goal_y=(16, 64),
    )
    pb_spec = mr_runner._build_leg_spec(
        env, cd, caps, pb_leg, start_room_id=0xB3A5, target_px=(88, 40),
        is_final=True, goal_kind="door", item_plm_slot=None, item_name=None,
        lock_color=None, width=160, max_frames=600, tube=64.0,
        rom_path="/tmp/fake.sfc", jobs=2,
    )
    assert (ram.ADDR_POWER_BOMBS, 1) in pb_spec.watch
    assert pb_spec.stall_depths == 75
    assert pb_spec.need == ()

    # Non-PB red door leg protects remaining Power Bombs (1..5), while allowing Supers.
    wram_red = _make_wram_room(
        room_id=0xA471, width=16, height=16, samus_x=40, samus_y=40,
        health=51, collected_items=ram.MORPH_BALL_MASK,
        missiles=0, max_missiles=0, supers=2, max_supers=5, pbs=1, max_pbs=5,
    )
    env_red = _FakeEnv(wram_red)
    cd_red = ram.read_room_clipdata(env_red)
    red_leg = pathfind.GuideLeg(
        guide=((40, 40), (16, 40)), ascending=False, needs_morph=False,
        needs_bomb=False, needs_shoot=True, needs_power_bomb=False, needs_super=False,
        goal_x=(0, 40), goal_y=(16, 64),
    )
    red_spec = mr_runner._build_leg_spec(
        env_red, cd_red, caps, red_leg, start_room_id=0xA471, target_px=(16, 40),
        is_final=True, goal_kind="door", item_plm_slot=None, item_name=None,
        lock_color="red", width=160, max_frames=600, tube=64.0,
        rom_path="/tmp/fake.sfc", jobs=2,
    )
    assert red_spec.need == tuple((ram.ADDR_POWER_BOMBS, 1, v) for v in range(1, 6))

    # Blue door leg with PB=0 protects remaining Supers (2..5).
    wram_blue = _make_wram_room(
        room_id=0xA7DE, width=16, height=16, samus_x=40, samus_y=40,
        health=51, collected_items=ram.MORPH_BALL_MASK,
        missiles=0, max_missiles=0, supers=2, max_supers=5, pbs=0, max_pbs=5,
    )
    env_blue = _FakeEnv(wram_blue)
    blue_spec = mr_runner._build_leg_spec(
        env_blue, ram.read_room_clipdata(env_blue), caps, red_leg,
        start_room_id=0xA7DE, target_px=(16, 40), is_final=True, goal_kind="door",
        item_plm_slot=None, item_name=None, lock_color="blue",
        width=160, max_frames=600, tube=64.0, rom_path="/tmp/fake.sfc", jobs=2,
    )
    assert blue_spec.need == tuple((ram.ADDR_SUPER_MISSILES, 1, v) for v in range(2, 6))

    # Long ascending leg splits at base of climb
    long_leg = pathfind.GuideLeg(
        guide=((40, 1160), (600, 1160), (1500, 1100), (1600, 900), (1700, 620)),
        ascending=True,
        needs_morph=False,
        needs_bomb=False,
        needs_shoot=False,
        needs_power_bomb=False,
        needs_super=False,
        goal_x=(1676, 1724),
        goal_y=(596, 644),
    )
    split = mr_runner._split_long_legs([long_leg])
    assert len(split) >= 2
    assert split[0].ascending is False
    assert split[-1].ascending is True
    assert split[0].guide[0] == long_leg.guide[0]
    assert split[-1].guide[-1] == long_leg.guide[-1]


def test_navigate_in_room_sealed_room_returns_no_grid_path() -> None:
    wram = _make_wram_room(room_id=0x91F8, width=8, height=8, samus_x=24, samus_y=24)
    # Fill entire room with solid 0x8 tiles
    for y in range(8):
        for x in range(8):
            _set_clip_tile(wram, 8, x, y, 0x8)
    env = _FakeEnv(wram)
    session = mr_runner.MapRandoSession(env)
    ok, frames, detail = navigate_in_room(session, (104, 104), goal_kind="door")
    assert (ok, frames, detail) == (False, 0, "no_grid_path")


# ---------------------------------------------------------------------------
# Offline test: run_blind_maprando loop + rollback + CLI
# ---------------------------------------------------------------------------


def test_run_blind_maprando_loop_rollback_and_graph_save(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    rom_path = tmp_path / "seed.sfc"
    rom_path.write_bytes(b"\x00" * 16)
    state_path = tmp_path / "start.state"
    graph_path = tmp_path / "graph.json"

    # Start in Spazer Room (0xA447) at Left Door (node 1) with Space Jump (node 2)
    wram = _make_wram_room(room_id=0xA447, width=16, height=16, samus_x=39, samus_y=134)
    for dy in range(4):
        _set_clip_tile(wram, 16, 0, 6 + dy, 0x9)
    _add_plm(wram, 16, 39, 0xEF6F, 11, 9, arg=42)
    state_path.write_bytes(bytes(wram))

    fake_env = _FakeEnv(wram.copy(), rom_path=str(rom_path))
    monkeypatch.setattr(mr_runner.common, "make_maprando_env", lambda p, **kw: fake_env)

    calls: list[str] = []

    def fake_nav(session: Any, target_px: tuple[int, int], *, goal_kind: str, **kw: Any) -> tuple[bool, int, str]:
        calls.append(goal_kind)
        if len(calls) == 1:
            # First attempt fails and takes damage -> runner must roll back HP cleanly!
            _put_u16(session.env.wram, ram.ADDR_HEALTH, 25)
            return False, 50, "leg_0_no_hit"
        if goal_kind == "item":
            # Second attempt collects Space Jump and clears PLM
            _put_u16(session.env.wram, ram.ADDR_COLLECTED_ITEMS, ram.SPACE_JUMP_MASK)
            _put_u16(session.env.wram, plm.ADDR_PLM_ID + 2 * 39, 0)
            _put_u16(session.env.wram, ram.ADDR_SAMUS_X, 184)
            _put_u16(session.env.wram, ram.ADDR_SAMUS_Y, 152)
            return True, 90, "ok"
        # Door step transitions to Landing Site (0x91F8) Bottom Right Door (node 4)
        new_wram = _make_wram_room(
            room_id=0x91F8,
            width=144,
            height=80,
            samus_x=2270,
            samus_y=1160,
            collected_items=ram.SPACE_JUMP_MASK,
        )
        for bx, by in ((0, 40), (0, 72), (143, 24), (143, 72)):
            for dy in range(4):
                _set_clip_tile(new_wram, 144, bx, by - 2 + dy, 0x9)
        session.env.wram[:] = new_wram
        return True, 110, "ok"

    monkeypatch.setattr(mr_runner, "navigate_in_room", fake_nav)

    report = run_blind_maprando(
        rom_path,
        start_state_path=state_path,
        max_steps=3,
        save_graph_path=graph_path,
    )
    assert isinstance(report, MapRandoRunReport)
    assert report.steps_executed == 3
    assert report.steps[0].success is False
    assert report.steps[0].state_restores >= 1
    assert report.steps[0].failure_diagnostic is not None
    assert report.steps[0].failure_diagnostic["detail"] == "leg_0_no_hit"
    assert report.steps[1].success is True
    assert report.steps[1].item_collected == "space_jump"
    assert report.steps[2].success is True
    assert report.steps[2].dst_room_id == 0x91F8
    assert report.final_inventory["energy"] == 99  # Rolled back from failed step's damage!
    assert "SpaceJump" in report.final_inventory["items"]
    assert report.doors_discovered == 2
    assert graph_path.is_file()
    saved = json.loads(graph_path.read_text(encoding="utf-8"))
    assert "0xA447:n1" in saved["door_links"]
    assert saved["collected_items"] == ["0xA447:n2"]
    report_dict = report.to_dict()
    assert isinstance(report_dict, dict)
    assert report_dict["live_mode"] is False
    assert report_dict["execution_summary"]["state_restores"] >= 1
    assert report_dict["execution_summary"]["live_compliant"] is False
    assert report_dict["execution_stats"]["rooms"]["0xA447"]["attempts"] == 3
    assert report_dict["execution_stats"]["rooms"]["0xA447"]["failures"] == 1


def test_cli_parser_and_json_output(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    parser = mr_cli.build_parser()
    ns = parser.parse_args(
        ["--rom", "seed.sfc", "--state", "s.state", "--steps", "4", "--width", "120", "--jobs", "2", "--json"]
    )
    assert ns.rom == Path("seed.sfc")
    assert ns.state == Path("s.state")
    assert ns.steps == 4
    assert ns.width == 120
    assert ns.jobs == 2
    assert ns.json is True

    dummy = MapRandoRunReport(
        rom_path="/tmp/seed.sfc",
        start_state_path=None,
        steps_requested=1,
        steps_executed=1,
        total_frames=100,
        rooms_visited=[0x91F8],
        doors_discovered=0,
        items_collected=[],
        bosses_defeated=[],
        final_room_id=0x91F8,
        final_room_name="Landing Site",
        final_node_id=5,
        final_inventory={"items": []},
        stopped_reason="max_steps_reached",
        steps=[StepRecord(1, "intra_door", 0x91F8, "Landing Site", 5, 2, True, 100, "ok")],
        frontier={},
    )
    monkeypatch.setattr(mr_cli, "run_blind_maprando", lambda *a, **kw: dummy)
    rc = mr_cli.main(["--rom", "seed.sfc", "--steps", "1", "--json"])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["final_room_hex"] == "0x91F8"
    assert payload["total_frames"] == 100


def test_item_goal_config_byte_31_items_248_to_255() -> None:
    wram = _make_wram_room(room_id=0xACB3, width=32, height=64, samus_x=100, samus_y=100)
    # Item index 250 -> byte_off=31, bit=2 -> word at ADDR_ITEM_BITS+30, bit (2+8)=10 -> 0x0400
    _add_plm(wram, 32, 39, 0xF700, 20, 60, arg=250)
    env = _FakeEnv(wram)
    st = ram.parse_env_state(env)
    goal, gitems, gwords = mr_runner._item_goal_config(env, st, item_plm_slot=39, item_name="nothing")
    assert goal == "pickup"
    assert gitems == 0
    assert gwords == ((ram.ADDR_ITEM_BITS + 30, 1, 1 << 10),)


def test_uncollapsed_intra_door_stays_in_room_and_waypoint_executes_region(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from super_metroid.maprando.world import ExplorationPlan, GoalStep

    rom_path = tmp_path / "seed.sfc"
    rom_path.write_bytes(b"\x00" * 16)
    state_path = tmp_path / "start.state"

    # Landing Site (0x91F8) starting at n2 (Bottom Left Door) with low HP (E19).
    wram = _make_wram_room(room_id=0x91F8, width=144, height=80, samus_x=32, samus_y=1160, health=19)
    for bx, by in ((0, 40), (0, 72), (143, 24), (143, 72)):
        for dy in range(4):
            _set_clip_tile(wram, 144, bx, by - 2 + dy, 0x9)
    state_path.write_bytes(bytes(wram))

    fake_env = _FakeEnv(wram.copy(), rom_path=str(rom_path))
    monkeypatch.setattr(mr_runner.common, "make_maprando_env", lambda p, **kw: fake_env)

    # Plan 1: uncollapsed intra_door n2 -> n3 followed by intra_refill n3 -> n5 (failed refill detour).
    # Plan 2: intra_waypoint n3 -> n5 (region waypoint).
    plans = [
        ExplorationPlan(
            goal_kind="utility", target_room=0x91F8, target_node=5,
            steps=(
                GoalStep(0x91F8, 2, 3, "intra_door"),
                GoalStep(0x91F8, 3, 5, "intra_refill", node_sub_type="ship"),
            ),
            cost=2.0, reason="refill_via_n3", can_return=True,
        ),
        ExplorationPlan(
            goal_kind="utility", target_room=0x91F8, target_node=5,
            steps=(GoalStep(0x91F8, 3, 5, "intra_waypoint"),),
            cost=1.0, reason="waypoint_to_ship", can_return=True,
        ),
    ]
    plan_idx = {"i": 0}
    orig_choose = BlindWorldGraph.choose_next_goal

    def _fake_choose(self: BlindWorldGraph, room_id: int, cur_node: int, *a: Any, **kw: Any) -> Any:
        i = plan_idx["i"]
        if i < len(plans):
            plan_idx["i"] += 1
            return plans[i]
        return None

    monkeypatch.setattr(BlindWorldGraph, "choose_next_goal", _fake_choose)

    nav_calls: list[tuple[str, tuple[int, int]]] = []

    def _fake_nav(session: Any, target_px: tuple[int, int], *, goal_kind: str, **kw: Any) -> tuple[bool, int, str]:
        nav_calls.append((goal_kind, target_px))
        # Stay in Landing Site!
        _put_u16(session.env.wram, ram.ADDR_SAMUS_X, target_px[0])
        _put_u16(session.env.wram, ram.ADDR_SAMUS_Y, target_px[1])
        return True, 45, "ok"

    monkeypatch.setattr(mr_runner, "navigate_in_room", _fake_nav)

    report = run_blind_maprando(rom_path, start_state_path=state_path, max_steps=2)
    assert [c[0] for c in nav_calls] == ["region", "region"]
    assert report.steps_executed == 2
    assert all(s.success for s in report.steps)
    assert report.final_room_id == 0x91F8  # Stayed in Landing Site!
    assert report.final_node_id == 5
    assert report.doors_discovered == 0  # No transition recorded for uncollapsed intra_door or waypoint!
    _ = orig_choose


def test_uncollapsed_intra_door_accidental_room_change_rolls_back(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from super_metroid.maprando.world import ExplorationPlan, GoalStep

    rom_path = tmp_path / "seed.sfc"
    rom_path.write_bytes(b"\x00" * 16)
    state_path = tmp_path / "start.state"

    wram = _make_wram_room(room_id=0x91F8, width=144, height=80, samus_x=32, samus_y=1160)
    for bx, by in ((0, 40), (0, 72), (143, 24), (143, 72)):
        for dy in range(4):
            _set_clip_tile(wram, 144, bx, by - 2 + dy, 0x9)
    state_path.write_bytes(bytes(wram))

    fake_env = _FakeEnv(wram.copy(), rom_path=str(rom_path))
    monkeypatch.setattr(mr_runner.common, "make_maprando_env", lambda p, **kw: fake_env)
    monkeypatch.setattr(
        BlindWorldGraph,
        "choose_next_goal",
        lambda self, *a, **kw: ExplorationPlan(
            goal_kind="utility", target_room=0x91F8, target_node=5,
            steps=(
                GoalStep(0x91F8, 2, 3, "intra_door"),
                GoalStep(0x91F8, 3, 5, "intra_refill"),
            ),
            cost=2.0, reason="detour", can_return=True,
        ),
    )

    def _accidental_exit(session: Any, target_px: tuple[int, int], *, goal_kind: str, **kw: Any) -> tuple[bool, int, str]:
        assert goal_kind == "region"
        _put_u16(session.env.wram, ram.ADDR_ROOM_ID, 0x95FF)
        session.frame += 30
        return True, 30, "ok"

    monkeypatch.setattr(mr_runner, "navigate_in_room", _accidental_exit)
    report = run_blind_maprando(rom_path, start_state_path=state_path, max_steps=1)
    assert report.steps[0].success is False
    assert report.steps[0].detail == "accidental_room_change"
    assert report.final_room_id == 0x91F8  # Rolled back into Landing Site!
    assert report.doors_discovered == 0
    assert report.total_frames == 0


def test_collapsed_intra_door_approach_failure_does_not_poison_crossing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from super_metroid.maprando.world import ExplorationPlan, GoalStep

    rom_path = tmp_path / "seed.sfc"
    rom_path.write_bytes(b"\x00" * 16)
    state_path = tmp_path / "start.state"

    # Bubble Mountain (0xACB3) at n6 -> collapsed intra_door(6->3) + cross_door(3->3).
    wram = _make_wram_room(room_id=0xACB3, width=32, height=64, samus_x=32, samus_y=120)
    for dy in range(4):
        _set_clip_tile(wram, 32, 0, 6 + dy, 0x9)
        _set_clip_tile(wram, 32, 0, 40 + dy, 0x9)
    state_path.write_bytes(bytes(wram))

    fake_env = _FakeEnv(wram.copy(), rom_path=str(rom_path))
    monkeypatch.setattr(mr_runner.common, "make_maprando_env", lambda p, **kw: fake_env)

    captured_world: list[BlindWorldGraph] = []
    orig_obs = BlindWorldGraph.observe_room

    def _spy_obs(self: BlindWorldGraph, *a: Any, **kw: Any) -> None:
        if not captured_world:
            captured_world.append(self)
        orig_obs(self, *a, **kw)

    monkeypatch.setattr(BlindWorldGraph, "observe_room", _spy_obs)
    monkeypatch.setattr(
        BlindWorldGraph,
        "choose_next_goal",
        lambda self, *a, **kw: ExplorationPlan(
            goal_kind="door", target_room=0xACB3, target_node=3,
            steps=(
                GoalStep(0xACB3, 6, 3, "intra_door"),
                GoalStep(0xACB3, 3, 3, "cross_door"),
            ),
            cost=1.5, reason="exit_n3", can_return=True,
        ),
    )

    seen_kinds: list[str] = []

    def _fail_approach(session: Any, target_px: tuple[int, int], *, goal_kind: str, **kw: Any) -> tuple[bool, int, str]:
        seen_kinds.append(goal_kind)
        return False, 40, "leg_0_walljump_no_hit"

    monkeypatch.setattr(mr_runner, "navigate_in_room", _fail_approach)
    report = run_blind_maprando(rom_path, start_state_path=state_path, max_steps=1)
    assert seen_kinds == ["door"]
    assert report.steps[0].success is False
    assert report.steps[0].detail == "leg_0_walljump_no_hit"
    world = captured_world[0]
    assert world.failed_attempts.get((0xACB3, 6, 3)) == 1
    assert world.failed_attempts.get((0xACB3, 3, 3), 0) == 0  # Crossing NOT poisoned on approach fail!


def test_false_positive_item_collection_rolls_back_without_credit(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    rom_path = tmp_path / "seed.sfc"
    rom_path.write_bytes(b"\x00" * 16)
    state_path = tmp_path / "start.state"

    # Spazer Room (0xA447) at Left Door (n1), Power Bomb at n2 (slot 39, arg=42).
    wram = _make_wram_room(room_id=0xA447, width=16, height=16, samus_x=39, samus_y=134, health=99)
    for dy in range(4):
        _set_clip_tile(wram, 16, 0, 6 + dy, 0x9)
    _add_plm(wram, 16, 39, 0xEEDF, 11, 9, arg=42)
    state_path.write_bytes(bytes(wram))

    fake_env = _FakeEnv(wram.copy(), rom_path=str(rom_path))
    monkeypatch.setattr(mr_runner.common, "make_maprando_env", lambda p, **kw: fake_env)

    captured_world: list[BlindWorldGraph] = []
    orig_obs = BlindWorldGraph.observe_room

    def _spy_obs(self: BlindWorldGraph, *a: Any, **kw: Any) -> None:
        if not captured_world:
            captured_world.append(self)
        orig_obs(self, *a, **kw)

    monkeypatch.setattr(BlindWorldGraph, "observe_room", _spy_obs)

    def _false_positive_nav(session: Any, target_px: tuple[int, int], *, goal_kind: str, **kw: Any) -> tuple[bool, int, str]:
        # Simulate a region hit near the item WITHOUT collecting it (PLM intact, capacity 0, bit 0).
        session.frame += 60
        _put_u16(session.env.wram, ram.ADDR_SAMUS_X, 176)
        _put_u16(session.env.wram, ram.ADDR_HEALTH, 55)
        return True, 60, "ok"

    monkeypatch.setattr(mr_runner, "navigate_in_room", _false_positive_nav)
    report = run_blind_maprando(rom_path, start_state_path=state_path, max_steps=1)
    assert report.steps_executed == 1
    assert report.steps[0].success is False
    assert report.steps[0].detail == "item_not_collected"
    assert report.steps[0].item_collected is None
    assert report.items_collected == []
    assert report.total_frames == 0
    assert report.final_inventory["energy"] == 99  # Rolled back!
    assert report.final_inventory["max_power_bombs"] == 0
    world = captured_world[0]
    assert (0xA447, 2) not in world.collected_items
    assert world.failed_attempts[(0xA447, 1, 2)] == 1


def test_wrong_exit_and_unknown_arrival_never_fabricates_node1(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from super_metroid.maprando.world import ExplorationPlan, GoalStep

    rom_path = tmp_path / "seed.sfc"
    rom_path.write_bytes(b"\x00" * 16)
    state_path = tmp_path / "start.state"

    # Start in Landing Site (0x91F8) at Ship (n5).
    wram = _make_wram_room(room_id=0x91F8, width=144, height=80, samus_x=1152, samus_y=1088)
    for bx, by in ((0, 40), (0, 72), (143, 24), (143, 72)):
        for dy in range(4):
            _set_clip_tile(wram, 144, bx, by - 2 + dy, 0x9)
    state_path.write_bytes(bytes(wram))

    fake_env = _FakeEnv(wram.copy(), rom_path=str(rom_path))
    monkeypatch.setattr(mr_runner.common, "make_maprando_env", lambda p, **kw: fake_env)

    captured_world: list[BlindWorldGraph] = []
    orig_obs = BlindWorldGraph.observe_room

    def _spy_obs(self: BlindWorldGraph, *a: Any, **kw: Any) -> None:
        if not captured_world:
            captured_world.append(self)
        orig_obs(self, *a, **kw)

    monkeypatch.setattr(BlindWorldGraph, "observe_room", _spy_obs)

    # Step 1: Plan requests n5 -> n2 (Bottom Left), but Samus exits at n4 (Bottom Right, x=2290, y=1160)
    # and arrives in The Moat (0x95FF) n2 with a GRAY lock behind her!
    # Step 2: Plan requests n2 -> n1 in The Moat, arrives in an unknown room (0xFFFF) with arrival.node_id == None!
    plans = [
        ExplorationPlan(
            goal_kind="door", target_room=0x91F8, target_node=2,
            steps=(GoalStep(0x91F8, 5, 2, "intra_door"), GoalStep(0x91F8, 2, 2, "cross_door")),
            cost=1.5, reason="try_n2", can_return=True,
        ),
        ExplorationPlan(
            goal_kind="door", target_room=0x95FF, target_node=1,
            steps=(GoalStep(0x95FF, 2, 1, "intra_door"), GoalStep(0x95FF, 1, 1, "cross_door")),
            cost=1.5, reason="try_moat_n1", can_return=True,
        ),
    ]
    pi = {"i": 0}

    def _fake_choose(self: BlindWorldGraph, *a: Any, **kw: Any) -> Any:
        if pi["i"] < len(plans):
            p = plans[pi["i"]]
            pi["i"] += 1
            return p
        return None

    monkeypatch.setattr(BlindWorldGraph, "choose_next_goal", _fake_choose)

    step_n = {"n": 0}

    def _fake_nav(session: Any, target_px: tuple[int, int], *, goal_kind: str, nav_meta: dict[str, Any] | None = None, **kw: Any) -> tuple[bool, int, str]:
        step_n["n"] += 1
        if step_n["n"] == 1:
            if nav_meta is not None:
                nav_meta["last_in_room_px"] = [2288, 1152]  # Right beside n4 (Bottom Right), far from n2!
            moat = _make_wram_room(room_id=0x95FF, width=32, height=32, samus_x=472, samus_y=139)
            for dy in range(4):
                _set_clip_tile(moat, 32, 0, 6 + dy, 0x9)
                _set_clip_tile(moat, 32, 31, 6 + dy, 0x9)
            # Gray lock PLM on Right Door (30, 6) -> arrival door n2 is gray, so link MUST be one-way!
            _add_plm(moat, 32, 38, 0xC842, 30, 6)
            session.env.wram[:] = moat
            return True, 80, "ok"
        # Step 2: exit correctly at n1 (left door) into unknown room 0xFFFF with no doors -> arrival.node_id is None!
        if nav_meta is not None:
            nav_meta["last_in_room_px"] = [16, 128]
        unk = _make_wram_room(room_id=0xFFFF, width=16, height=16, samus_x=100, samus_y=100)
        session.env.wram[:] = unk
        return True, 60, "ok"

    monkeypatch.setattr(mr_runner, "navigate_in_room", _fake_nav)
    report = run_blind_maprando(rom_path, start_state_path=state_path, max_steps=2)
    world = captured_world[0]

    # Step 1: wrong exit recorded ACTUAL link (0x91F8, 4) -> (0x95FF, 2) as ONE-WAY, did NOT corrupt (0x91F8, 2)!
    assert report.steps[0].success is False
    assert report.steps[0].detail == "wrong_exit"
    assert report.steps[0].observed_exit_node == 4
    assert world.door_links.get((0x91F8, 4)) == (0x95FF, 2)
    assert (0x91F8, 2) not in world.door_links
    assert (0x95FF, 2) not in world.door_links  # Conservative one-way because arrival door was gray!
    assert (0x91F8, 4) in world.one_way_links

    # Step 2: unknown arrival did NOT fabricate dst_node=1 or write a bogus link!
    assert report.steps[1].dst_room_id == 0xFFFF
    assert report.steps[1].dst_node is None
    assert (0x95FF, 1) not in world.door_links


def test_elevator_direction_threaded_through_both_reactive_calls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    wram = _make_wram_room(room_id=0x9E9F, width=16, height=16, samus_x=32, samus_y=104)
    env = _FakeEnv(wram)
    sess = mr_runner.MapRandoSession(env)

    leg1 = pathfind.GuideLeg(
        guide=((32, 104), (80, 104)), ascending=False, needs_morph=False, needs_bomb=False,
        needs_shoot=False, needs_power_bomb=False, needs_super=False, goal_x=(56, 104), goal_y=(80, 128),
    )
    leg2 = pathfind.GuideLeg(
        guide=((80, 104), (128, 104)), ascending=False, needs_morph=False, needs_bomb=False,
        needs_shoot=False, needs_power_bomb=False, needs_super=False, goal_x=(104, 152), goal_y=(80, 128),
    )
    monkeypatch.setattr(mr_runner, "_plan_guide_legs", lambda *a, **kw: [leg1, leg2])

    seen_dirs: list[str | None] = []

    def _fake_reactive(session: Any, target_px: tuple[int, int], *, elevator_dir: str | None = "DOWN", **kw: Any) -> Any:
        seen_dirs.append(elevator_dir)
        reached = len(seen_dirs) >= 2
        return mr_runner.reactive_nav.ReactiveNavResult(
            reached=reached, frames=5, reason="door_entered" if reached else "stalled",
            actions=np.zeros((0, 12), dtype=np.int8), best_dist_tiles=10.0, start_dist_tiles=10.0,
            best_snapshot=None, best_actions_prefix_len=0, damage_taken=0,
        )

    monkeypatch.setattr(mr_runner.reactive_nav, "run_reactive_nav", _fake_reactive)
    monkeypatch.setattr(
        beam, "beam_search",
        lambda *a, **kw: [beam.BeamHit(frames=2, actions=np.zeros((2, 12), dtype=np.int8), energy=99, features={})],
    )

    ok, _f, detail = navigate_in_room(
        sess, (128, 104), goal_kind="door", is_elevator=True, elevator_direction="UP", use_reactive=True
    )
    assert (ok, detail) == (True, "ok")
    assert seen_dirs == ["UP", "UP"]

    seen_dirs.clear()
    ok2, _f2, detail2 = navigate_in_room(
        sess, (128, 104), goal_kind="door", is_elevator=True, elevator_direction=None, use_reactive=True
    )
    assert (ok2, detail2) == (True, "ok")
    assert seen_dirs == [None, None]


def test_walljump_detail_preserved_and_final_item_goal_passed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    wram = _make_wram_room(room_id=0xACB3, width=16, height=16, samus_x=40, samus_y=180)
    # Chozo Power Bomb item at slot 39
    _add_plm(wram, 16, 39, 0xEF83, 5, 4, arg=12)
    env = _FakeEnv(wram)
    sess = mr_runner.MapRandoSession(env)
    cd = ram.read_room_clipdata(env)
    caps = pathfind.inventory_caps_from_state(sess.state)
    wj_leg = pathfind.GuideLeg(
        guide=((40, 180), (88, 72)), ascending=True, needs_morph=False, needs_bomb=False,
        needs_shoot=False, needs_power_bomb=False, needs_super=False, needs_wall_jump=True,
        goal_x=(64, 112), goal_y=(48, 96),
    )

    seen_kw: list[dict[str, Any]] = []

    def _fake_wj(session: Any, guide: Any, tgt: Any, **kw: Any) -> tuple[bool, int, str]:
        seen_kw.append(kw)
        return False, 0, "wall_jump_door_timeout"

    monkeypatch.setattr(mr_runner.skills, "climb_wall_jump_leg", _fake_wj)
    meta: dict[str, Any] = {}
    ok, _f, err, _done = mr_runner._execute_legs_tier1(
        sess, [wj_leg], clipdata=cd, caps=caps, start_room_id=0xACB3,
        target_px=(88, 72), goal_kind="item", use_rom="/tmp/fake.sfc",
        item_plm_slot=39, item_name="power_bomb", lock_color=None,
        is_elevator=False, use_reactive=False, width=160, max_frames_per_leg=600,
        jobs=2, log=None, nav_meta=meta,
    )
    assert ok is False
    assert err == "leg_0_walljump_door_timeout"
    assert meta["wj_detail"] == "wall_jump_door_timeout"
    assert seen_kw[0]["goal"] == "power_bombs"
    assert seen_kw[0]["goal_items"] == 5
    assert seen_kw[0]["include_shoot"] is True  # Chozo orb!


def test_deadline_interrupts_cleanly_and_progress_file_atomic(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    rom_path = tmp_path / "seed.sfc"
    rom_path.write_bytes(b"\x00" * 16)
    state_path = tmp_path / "start.state"
    prog_path = tmp_path / "progress.json"

    # CLI parser accepts --progress-file
    ns = mr_cli.build_parser().parse_args(["--rom", str(rom_path), "--progress-file", str(prog_path)])
    assert ns.progress_file == prog_path

    wram = _make_wram_room(room_id=0xA447, width=16, height=16, samus_x=39, samus_y=134, health=99)
    for dy in range(4):
        _set_clip_tile(wram, 16, 0, 6 + dy, 0x9)
    _add_plm(wram, 16, 39, 0xEF6F, 11, 9, arg=42)
    state_path.write_bytes(bytes(wram))

    fake_env = _FakeEnv(wram.copy(), rom_path=str(rom_path))
    monkeypatch.setattr(mr_runner.common, "make_maprando_env", lambda p, **kw: fake_env)

    captured_world: list[BlindWorldGraph] = []
    orig_obs = BlindWorldGraph.observe_room

    def _spy_obs(self: BlindWorldGraph, *a: Any, **kw: Any) -> None:
        if not captured_world:
            captured_world.append(self)
        orig_obs(self, *a, **kw)

    monkeypatch.setattr(BlindWorldGraph, "observe_room", _spy_obs)

    call_n = {"n": 0}
    mid_progress_snapshot: list[dict[str, Any]] = []

    def _nav_one_then_deadline(session: Any, target_px: tuple[int, int], *, goal_kind: str, nav_meta: dict[str, Any] | None = None, **kw: Any) -> tuple[bool, int, str]:
        call_n["n"] += 1
        assert kw.get("deadline") is not None
        if call_n["n"] == 1:
            # Progress file must already exist with active_goal before step 1 finishes!
            mid_progress_snapshot.append(json.loads(prog_path.read_text(encoding="utf-8")))
            _put_u16(session.env.wram, ram.ADDR_COLLECTED_ITEMS, ram.SPACE_JUMP_MASK)
            _put_u16(session.env.wram, plm.ADDR_PLM_ID + 2 * 39, 0)
            session.frame += 80
            if nav_meta is not None:
                nav_meta["tier"] = "reactive:item_collected"
                nav_meta["reactive_stop"] = "item_collected"
            return True, 80, "ok"
        # Step 2 hits deadline mid-search after mutating HP and frame -> must roll back cleanly!
        _put_u16(session.env.wram, ram.ADDR_HEALTH, 10)
        session.frame += 999
        return False, 999, "deadline_exceeded"

    monkeypatch.setattr(mr_runner, "navigate_in_room", _nav_one_then_deadline)
    report = run_blind_maprando(
        rom_path, start_state_path=state_path, max_steps=5, max_seconds=60.0, progress_file=prog_path
    )
    assert report.stopped_reason == "time_budget_reached"
    assert report.steps_executed == 1  # Step 1 retained, NO fabricated failure for step 2!
    assert report.steps[0].success is True
    assert report.steps[0].nav_tier == "reactive:item_collected"
    assert report.steps[0].reactive_stop == "item_collected"
    assert report.steps[0].energy_before == 99
    assert report.steps[0].energy_after == 99
    assert report.total_frames == 80
    assert report.final_inventory["energy"] == 99  # Step 2 mutation rolled back!
    assert captured_world[0].failed_attempts == {}  # No failure charged on budget interruption!

    assert mid_progress_snapshot[0]["in_progress"] is True
    assert mid_progress_snapshot[0]["active_goal"]["action_kind"] == "intra_item"
    final_prog = json.loads(prog_path.read_text(encoding="utf-8"))
    assert final_prog["in_progress"] is False
    assert final_prog["stopped_reason"] == "time_budget_reached"
    assert final_prog["steps_executed"] == 1


def test_failed_boss_rollout_restores_frames_and_backs_off(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    rom_path = tmp_path / "seed.sfc"
    rom_path.write_bytes(b"\x00" * 16)
    state_path = tmp_path / "start.state"

    # Kraid's Room (0xA59F) with full loadout
    wram = _make_wram_room(room_id=0xA59F, width=32, height=32, samus_x=40, samus_y=200, health=99, max_health=99, missiles=20, max_missiles=20, supers=10, max_supers=10)
    for dy in range(4):
        _set_clip_tile(wram, 32, 0, 10 + dy, 0x9)
    state_path.write_bytes(bytes(wram))

    fake_env = _FakeEnv(wram.copy(), rom_path=str(rom_path))
    monkeypatch.setattr(mr_runner.common, "make_maprando_env", lambda p, **kw: fake_env)
    monkeypatch.setattr(mr_runner.combat_adapter, "is_boss_defeated", lambda env, rid: False)
    monkeypatch.setattr(mr_runner.combat_adapter, "boss_readiness", lambda rid, st: SimpleNamespace(ready=True))

    boss_calls = {"n": 0}

    def _fail_boss(session: Any, rid: int, **kw: Any) -> None:
        boss_calls["n"] += 1
        session.frame += 500
        _put_u16(session.env.wram, ram.ADDR_HEALTH, 5)

    monkeypatch.setattr(mr_runner.combat_adapter, "play_boss_adaptive", _fail_boss)
    monkeypatch.setattr(BlindWorldGraph, "choose_next_goal", lambda self, *a, **kw: None)

    report = run_blind_maprando(rom_path, start_state_path=state_path, max_steps=2)
    assert boss_calls["n"] == 1  # Backed off after step 1 failure instead of retrying on step 2!
    assert report.steps_executed == 1  # One decision per step (no double-logging on step 1)!
    assert report.steps[0].action_kind == "boss"
    assert report.steps[0].success is False
    assert report.total_frames == 0  # Rolled back frames not added!
    assert report.final_inventory["energy"] == 99  # Rolled back state!
    assert report.stopped_reason == "no_reachable_goals"


def test_need_ammo_refill_detects_empty_supers_and_power_bombs() -> None:
    inv_ok = mr_runner.InventorySnapshot(
        items=frozenset(), missiles=5, max_missiles=5, supers=5, max_supers=5, power_bombs=5, max_power_bombs=5
    )
    assert mr_runner._need_ammo_refill(inv_ok) is False
    inv_no_pb = mr_runner.InventorySnapshot(
        items=frozenset(), missiles=5, max_missiles=5, supers=5, max_supers=5, power_bombs=0, max_power_bombs=5
    )
    assert mr_runner._need_ammo_refill(inv_no_pb) is True
    inv_no_super = mr_runner.InventorySnapshot(
        items=frozenset(), missiles=5, max_missiles=5, supers=0, max_supers=5, power_bombs=5, max_power_bombs=5
    )
    assert mr_runner._need_ammo_refill(inv_no_super) is True
    inv_low_m_no_s = mr_runner.InventorySnapshot(
        items=frozenset(), missiles=3, max_missiles=30, supers=0, max_supers=5, power_bombs=5, max_power_bombs=5
    )
    assert mr_runner._need_ammo_refill(inv_low_m_no_s) is True
    inv_low_m_with_s = mr_runner.InventorySnapshot(
        items=frozenset(), missiles=3, max_missiles=30, supers=1, max_supers=5, power_bombs=5, max_power_bombs=5
    )
    assert mr_runner._need_ammo_refill(inv_low_m_with_s) is False
    inv_unowned = mr_runner.InventorySnapshot(
        items=frozenset(), missiles=5, max_missiles=5, supers=0, max_supers=0, power_bombs=0, max_power_bombs=0
    )
    assert mr_runner._need_ammo_refill(inv_unowned) is False


def test_escape_ship_and_credits_stop_cleanly(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    rom_path = tmp_path / "seed.sfc"
    rom_path.write_bytes(b"\x00" * 16)
    state_path = tmp_path / "start.state"

    wram = _make_wram_room(
        room_id=0x91F8, width=144, height=80, samus_x=1152, samus_y=1088, health=199, max_health=199
    )
    wram[0x0943] = 6  # Active escape timer type
    for bx, by in ((0, 40), (0, 72), (143, 24), (143, 72)):
        for dy in range(4):
            _set_clip_tile(wram, 144, bx, by - 2 + dy, 0x9)
    state_path.write_bytes(bytes(wram))

    fake_env = _FakeEnv(wram.copy(), rom_path=str(rom_path))
    monkeypatch.setattr(mr_runner.common, "make_maprando_env", lambda p, **kw: fake_env)

    def _fake_nav(session: Any, target_px: tuple[int, int], **kw: Any) -> tuple[bool, int, str]:
        session.frame += 10
        return True, 10, "ok"

    def _fake_credits(session: Any, **kw: Any) -> tuple[bool, int, str]:
        _put_u16(session.env.wram, ram.ADDR_GAME_STATE, 39)
        session.frame += 25
        return True, 25, "credits_reached"

    monkeypatch.setattr(mr_runner, "navigate_in_room", _fake_nav)
    monkeypatch.setattr(mr_runner, "_board_escape_ship_and_credits", _fake_credits)

    report = run_blind_maprando(rom_path, start_state_path=state_path, max_steps=5)
    assert report.stopped_reason == "credits_reached"
    assert report.steps_executed == 1
    assert report.steps[0].action_kind == "escape_ship"
    assert report.steps[0].success is True
    assert report.total_frames == 35


def test_open_doors_upgraded_from_locked_in_perceive_room() -> None:
    logic = RoomLogicIndex.load_default()
    wram = _make_wram_room(room_id=0x91F8, width=144, height=80, samus_x=1152, samus_y=1088)
    for bx, by in ((0, 40), (0, 72), (143, 24), (143, 72)):
        for dy in range(4):
            _set_clip_tile(wram, 144, bx, by - 2 + dy, 0x9)
    # Yellow lock on n4 (142, 70), opened gray door (0xBAF4 -> clip 0x0) on n1 (1, 38)
    _add_plm(wram, 144, 0, 0xC85A, 142, 70)
    _add_plm(wram, 144, 1, 0xBAF4, 1, 38)
    _set_clip_tile(wram, 144, 1, 38, 0x0)
    env = _FakeEnv(wram)
    perc = perceive_room(env, logic, previous_room=None)
    assert perc.door_locks == {4: "yellow", 1: "blue"}
    assert 1 in perc.open_doors

    # In Bomb Torizo Room (0x9804), PLM 0xBAF4 with clip=0 must stay "gray" while BT is undefeated.
    bt_wram = _make_wram_room(room_id=0x9804, width=16, height=16, samus_x=187, samus_y=187)
    for dy in range(4):
        _set_clip_tile(bt_wram, 16, 0, 6 + dy, 0x9)
    _add_plm(bt_wram, 16, 0, 0xBAF4, 1, 6)
    _set_clip_tile(bt_wram, 16, 1, 6, 0x0)
    bt_env = _FakeEnv(bt_wram)
    bt_perc = perceive_room(bt_env, logic, previous_room=None)
    assert bt_perc.door_locks.get(1) == "gray"
    assert 1 not in bt_perc.open_doors
    bt_wram[ram.ADDR_BOSS_BITS] |= 0x04  # Bomb Torizo defeated
    bt_perc_dead = perceive_room(bt_env, logic, previous_room=None)
    assert bt_perc_dead.door_locks.get(1) == "blue"
    assert 1 in bt_perc_dead.open_doors


def test_mother_brain_victory_exit_updates_room_and_enters_escape(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    rom_path = tmp_path / "seed.sfc"
    rom_path.write_bytes(b"\x00" * 16)
    state_path = tmp_path / "start.state"

    # Start in Mother Brain Room (0xDD58) with Right Door (n2) at x=976
    wram = _make_wram_room(
        room_id=0xDD58, width=64, height=16, samus_x=960, samus_y=180, health=299, max_health=299
    )
    for dy in range(4):
        _set_clip_tile(wram, 64, 0, 10 + dy, 0x9)
        _set_clip_tile(wram, 64, 63, 10 + dy, 0x9)
    state_path.write_bytes(bytes(wram))

    fake_env = _FakeEnv(wram.copy(), rom_path=str(rom_path))
    monkeypatch.setattr(mr_runner.common, "make_maprando_env", lambda p, **kw: fake_env)
    mb_defeated = {"done": False}
    monkeypatch.setattr(
        mr_runner.combat_adapter,
        "is_boss_defeated",
        lambda env, rid: mb_defeated["done"] if rid == 0xDD58 else False,
    )
    monkeypatch.setattr(
        mr_runner.combat_adapter,
        "boss_readiness",
        lambda rid, st: SimpleNamespace(ready=True),
    )
    monkeypatch.setattr(
        mr_runner.combat_adapter,
        "is_escape_active",
        lambda env: mb_defeated["done"],
    )

    def _beat_mb(session: Any, rid: int, **kw: Any) -> None:
        assert rid == 0xDD58
        mb_defeated["done"] = True
        session.frame += 120
        # Transition out MB Left Door into Landing Site (0x91F8) near bottom-left door
        dst = _make_wram_room(
            room_id=0x91F8, width=144, height=80, samus_x=40, samus_y=1150, health=250, max_health=299
        )
        dst[0x0943] = 6
        for bx, by in ((0, 40), (0, 72), (143, 24), (143, 72)):
            for dy in range(4):
                _set_clip_tile(dst, 144, bx, by - 2 + dy, 0x9)
        session.env.wram = dst

    monkeypatch.setattr(mr_runner.combat_adapter, "play_boss_adaptive", _beat_mb)
    monkeypatch.setattr(BlindWorldGraph, "choose_next_goal", lambda self, *a, **kw: None)

    report = run_blind_maprando(rom_path, start_state_path=state_path, max_steps=2)
    assert report.steps_executed == 1
    assert report.steps[0].action_kind == "boss"
    assert report.steps[0].success is True
    assert report.steps[0].dst_room_id == 0x91F8
    assert report.final_room_id == 0x91F8
    assert report.stopped_reason == "no_reachable_goals"
    assert "mother_brain" in report.bosses_defeated


def test_board_escape_ship_and_credits_delegates_with_exact_kwargs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    wram = _make_wram_room(room_id=0x91F8, width=144, height=80, samus_x=1152, samus_y=1088)
    fake_env = _FakeEnv(wram)
    sess = mr_runner.MapRandoSession(fake_env)
    seen: dict[str, Any] = {}

    def _fake_play(session: Any, *, board_timeout: int = 2400, credits_timeout: int = 24_000) -> Any:
        seen["board_timeout"] = board_timeout
        seen["credits_timeout"] = credits_timeout
        session.frame += 42
        _put_u16(session.env.wram, ram.ADDR_GAME_STATE, 39)
        _put_u16(session.env.wram, 0x1F51, 0xE7BA)
        _put_u16(session.env.wram, 0x1997, 0xFFB0)
        return session.sync_state()

    monkeypatch.setattr(mr_runner.combat_adapter, "play_escape_ship_and_credits", _fake_play)
    ok, used, detail = mr_runner._board_escape_ship_and_credits(sess, board_timeout=100, credits_timeout=200)
    assert ok is True
    assert used == 42
    assert detail == "credits_reached"
    assert seen == {"board_timeout": 100, "credits_timeout": 200}


def test_locked_door_approach_uses_standing_y_and_skips_wide_retry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    wram = _make_wram_room(
        room_id=0xCFC9, width=40, height=130, samus_x=400, samus_y=1928,
        health=99, missiles=5, max_missiles=5,
    )
    # Place red door PLM on TOP tile (30, 118) -> px (488, 1896), target center (504, 1928)
    _add_plm(wram, 40, 0, 0xC842, 30, 118)
    env = _FakeEnv(wram)
    sess = mr_runner.MapRandoSession(env)
    cd = ram.read_room_clipdata(env)
    caps = pathfind.inventory_caps_from_state(ram.parse_env_state(env))
    leg = pathfind.GuideLeg(
        guide=((400, 1928), (504, 1928)),
        ascending=False, needs_morph=False, needs_bomb=False, needs_shoot=True,
        needs_power_bomb=False, needs_super=False,
        goal_x=(480, 528), goal_y=(1904, 1952),
    )

    specs: list[mr_runner.beam.BeamSpec] = []

    def _fake_beam(snap: bytes, spec: mr_runner.beam.BeamSpec, **kw: Any) -> list[Any]:
        specs.append(spec)
        if len(specs) == 2:  # approach leg succeeds!
            return [SimpleNamespace(actions=np.zeros((2, 12), dtype=np.uint8))]
        if len(specs) == 3:  # post-unlock enter succeeds!
            return [SimpleNamespace(actions=np.zeros((2, 12), dtype=np.uint8))]
        return []

    seen_dir: list[str | None] = []
    monkeypatch.setattr(mr_runner.beam, "beam_search", _fake_beam)
    monkeypatch.setattr(
        mr_runner.skills,
        "open_locked_door_at_cap",
        lambda *a, **kw: (seen_dir.append(kw.get("door_direction")) or (True, 10)),
    )

    ok, used, reason, _done = mr_runner._execute_legs_tier1(
        sess, [leg], clipdata=cd, caps=caps, start_room_id=0xCFC9,
        target_px=(504, 1928), goal_kind="door", use_rom=None,
        item_plm_slot=None, item_name=None, lock_color="red",
        is_elevator=False, use_reactive=False, width=160,
        max_frames_per_leg=600, jobs=1, door_direction="right", log=None,
    )
    assert ok is True, reason
    assert used == 14
    # Spec 0 = initial door beam (missed), Spec 1 = approach (region clamped to 4-tile hatch span), Spec 2 = post-unlock blue door
    assert len(specs) == 3
    assert specs[1].goal == "region"
    assert specs[1].goal_x == (488 - 32, 488 + 32)
    assert specs[1].goal_y == (1896, 1944)
    assert specs[2].goal == "door"
    assert seen_dir == ["right"]


def test_locked_ceiling_hatch_approach_stages_beneath_hatch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    wram = _make_wram_room(
        room_id=0xD1A3, width=16, height=16, samus_x=128, samus_y=120,
        health=299, max_health=299, supers=10, max_supers=10,
    )
    # Red ceiling hatch PLM on left edge (6, 2) -> cap_px (104, 40), target_px (128, 8)
    _add_plm(wram, 16, 0, 0xC842, 6, 2)
    env = _FakeEnv(wram)
    sess = mr_runner.MapRandoSession(env)
    cd = ram.read_room_clipdata(env)
    caps = pathfind.InventoryCaps(space_jump=True, gravity=True, supers=True)
    leg = pathfind.GuideLeg(
        guide=((128, 120), (128, 8)), ascending=True, needs_morph=False,
        needs_bomb=False, needs_shoot=True, needs_power_bomb=False, needs_super=False,
        goal_x=(104, 152), goal_y=(-16, 32),
    )
    specs: list[mr_runner.beam.BeamSpec] = []

    def _fake_beam(snap: bytes, spec: mr_runner.beam.BeamSpec, **kw: Any) -> list[Any]:
        specs.append(spec)
        if len(specs) in (2, 3):
            return [SimpleNamespace(actions=np.zeros((2, 12), dtype=np.uint8))]
        return []

    seen_dir: list[str | None] = []
    monkeypatch.setattr(mr_runner.beam, "beam_search", _fake_beam)
    monkeypatch.setattr(
        mr_runner.skills,
        "open_locked_door_at_cap",
        lambda *a, **kw: (seen_dir.append(kw.get("door_direction")) or (True, 12)),
    )
    ok, _used, reason, _done = mr_runner._execute_legs_tier1(
        sess, [leg], clipdata=cd, caps=caps, start_room_id=0xD1A3,
        target_px=(128, 8), goal_kind="door", use_rom=None,
        item_plm_slot=None, item_name=None, lock_color="red",
        is_elevator=False, use_reactive=False, width=160,
        max_frames_per_leg=600, jobs=1, door_direction="up", log=None,
    )
    assert ok is True, reason
    assert specs[1].goal == "region"
    assert specs[1].goal_x == (128 - 48, 128 + 48)
    assert specs[1].goal_y == (88 - 48, 88 + 48)  # beneath y=32 ceiling, NOT inside ceiling!
    assert seen_dir == ["up"]


def test_locked_floor_hatch_approach_stages_above_hatch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    wram = _make_wram_room(
        room_id=0xA4DA, width=16, height=20, samus_x=136, samus_y=120,
        health=277, max_health=299, missiles=10, max_missiles=30,
    )
    # Red floor hatch PLM on left edge (6, 12) -> cap_px (104, 200), target_px (136, 248)
    _add_plm(wram, 16, 0, 0xC842, 6, 12)
    env = _FakeEnv(wram)
    sess = mr_runner.MapRandoSession(env)
    cd = ram.read_room_clipdata(env)
    caps = pathfind.InventoryCaps(space_jump=True, gravity=True, missiles=True)
    leg = pathfind.GuideLeg(
        guide=((136, 120), (136, 248)), ascending=False, needs_morph=False,
        needs_bomb=False, needs_shoot=True, needs_power_bomb=False, needs_super=False,
        goal_x=(112, 160), goal_y=(224, 272),
    )
    specs: list[mr_runner.beam.BeamSpec] = []

    def _fake_beam(snap: bytes, spec: mr_runner.beam.BeamSpec, **kw: Any) -> list[Any]:
        specs.append(spec)
        if len(specs) in (2, 3):
            return [SimpleNamespace(actions=np.zeros((2, 12), dtype=np.uint8))]
        return []

    seen_dir: list[str | None] = []
    monkeypatch.setattr(mr_runner.beam, "beam_search", _fake_beam)
    monkeypatch.setattr(
        mr_runner.skills,
        "open_locked_door_at_cap",
        lambda *a, **kw: (seen_dir.append(kw.get("door_direction")) or (True, 12)),
    )
    ok, _used, reason, _done = mr_runner._execute_legs_tier1(
        sess, [leg], clipdata=cd, caps=caps, start_room_id=0xA4DA,
        target_px=(136, 248), goal_kind="door", use_rom=None,
        item_plm_slot=None, item_name=None, lock_color="red",
        is_elevator=False, use_reactive=False, width=160,
        max_frames_per_leg=600, jobs=1, door_direction="down", log=None,
    )
    assert ok is True, reason
    assert specs[1].goal == "region"
    assert specs[1].goal_x == (128 - 48, 128 + 48)
    assert specs[1].goal_y == (168 - 48, 168 + 48)  # on top of y=192 hatch, NOT below at y=248!
    assert seen_dir == ["down"]


def test_resolve_refill_station_px_uses_live_plms_for_both_pods() -> None:
    wram = _make_wram_room(room_id=0xA641, width=16, height=16, samus_x=24, samus_y=135)
    # Match live Kraid Recharge Station pods: Energy 0xB6DF at (7,10), Missile 0xB6EB at (9,10)
    _set_clip_tile(wram, 16, 7, 10, 0x8)
    _set_clip_tile(wram, 16, 9, 10, 0x8)
    _add_plm(wram, 16, 38, 0xB6DF, 7, 10)
    _add_plm(wram, 16, 39, 0xB6EB, 9, 10)
    env = _FakeEnv(wram)
    logic = RoomLogicIndex.load_default()
    rm = logic.by_snes_room_id(0xA641)
    assert mr_runner._resolve_refill_station_px(env, 0xA641, rm, 2, "energy") == ((95, 171), "energy")
    assert mr_runner._resolve_refill_station_px(env, 0xA641, rm, 3, "missile") == ((177, 171), "missile")


def test_refill_timeout_charges_station_node_not_approach_edge(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    rom_path = tmp_path / "seed.sfc"
    rom_path.write_bytes(b"\x00" * 16)
    state_path = tmp_path / "start.state"
    wram = _make_wram_room(
        room_id=0xA641, width=16, height=16, samus_x=24, samus_y=135,
        health=99, max_health=99, missiles=0, max_missiles=5,
    )
    for dy in range(4):
        _set_clip_tile(wram, 16, 0, 6 + dy, 0x9)
    _add_plm(wram, 16, 39, 0xB6EB, 9, 10)
    state_path.write_bytes(bytes(wram))
    fake_env = _FakeEnv(wram.copy(), rom_path=str(rom_path))
    monkeypatch.setattr(mr_runner.common, "make_maprando_env", lambda p, **kw: fake_env)
    monkeypatch.setattr(mr_runner, "navigate_in_room", lambda *a, **kw: (True, 10, "ok"))
    monkeypatch.setattr(mr_runner.skills, "use_refill_station", lambda *a, **kw: (False, 50, "refill_timeout"))

    captured_worlds: list[BlindWorldGraph] = []
    orig_choose = BlindWorldGraph.choose_next_goal

    def _spy_choose(self: BlindWorldGraph, *a: Any, **kw: Any) -> Any:
        captured_worlds.append(self)
        if self.failed_attempts.get((0xA641, 3, 3), 0) >= 1:
            return None
        return orig_choose(self, *a, **kw)

    monkeypatch.setattr(BlindWorldGraph, "choose_next_goal", _spy_choose)
    report = run_blind_maprando(rom_path, start_state_path=state_path, max_steps=3)
    assert report.steps[0].action_kind == "intra_refill"
    assert report.steps[0].detail == "refill_timeout"
    # Charged station self-node (3, 3), NOT approach edge (1, 3)!
    assert captured_worlds[-1].failed_attempts.get((0xA641, 3, 3)) == 1
    assert captured_worlds[-1].failed_attempts.get((0xA641, 1, 3), 0) == 0


def test_reactive_heavy_damage_races_tier1_and_preserves_tape(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert mr_runner._reactive_damage_is_heavy(99, 19, 40) is True
    assert mr_runner._reactive_damage_is_heavy(99, 80, 40) is False
    assert mr_runner._reactive_damage_is_heavy(199, 70, 40) is True  # 65% loss

    rx_act = np.ones((12,), dtype=np.uint8)
    rx_act[0] = 0
    t1_act = np.zeros((12,), dtype=np.uint8)
    t1_act[7] = 1

    for t1_wins in (True, False):
        wram = _make_wram_room(room_id=0xCFC9, width=12, height=8, samus_x=24, samus_y=80, health=99, max_health=99)
        env = _FakeEnv(wram.copy())
        sess = mr_runner.MapRandoSession(env)
        sess.frames = []
        sess.frame = 0

        def _fake_rx(session: Any, *a: Any, **kw: Any) -> Any:
            _put_u16(session.env.wram, ram.ADDR_HEALTH, 19)
            session.frames.extend([rx_act.copy(), rx_act.copy(), rx_act.copy()])
            session.frame += 3
            session.sync_state()
            return SimpleNamespace(
                reached=True, reason="door_entered", frames=3,
                last_in_room_px=(100, 80), best_snapshot=None,
                start_dist_tiles=10.0, best_dist_tiles=0.0,
                actions=np.repeat(rx_act[np.newaxis, :], 3, axis=0), best_actions_prefix_len=0,
            )

        def _fake_t1(session: Any, *a: Any, **kw: Any) -> tuple[bool, int, str, bool]:
            assert kw.get("use_reactive") is False
            if t1_wins:
                _put_u16(session.env.wram, ram.ADDR_HEALTH, 92)
                session.frames.extend([t1_act.copy(), t1_act.copy()])
                session.frame += 2
                session.sync_state()
                return True, 2, "ok", True
            return False, 0, "leg_0_no_hit", False

        monkeypatch.setattr(mr_runner.reactive_nav, "run_reactive_nav", _fake_rx)
        monkeypatch.setattr(mr_runner, "_execute_legs_tier1", _fake_t1)
        monkeypatch.setattr(mr_runner, "_wait_samus_controllable", lambda *a, **kw: 0)
        monkeypatch.setattr(mr_runner.skills, "prepare_room_approach", lambda *a, **kw: ("", 0))
        nav_meta: dict[str, Any] = {}
        ok, frames, detail = mr_runner.navigate_in_room(
            sess, (140, 80), goal_kind="door", low_energy_threshold=40, nav_meta=nav_meta,
        )
        assert ok is True and detail == "ok"
        if t1_wins:
            assert frames == 2
            assert int(sess.sync_state().health) == 92
            assert sess.frame == 2 and len(sess.frames) == 2
            assert np.array_equal(sess.frames[0], t1_act)
            assert nav_meta["tier"].endswith("+saved_hp")
            assert nav_meta["reactive_hp"] == 19 and nav_meta["beam_hp"] == 92
        else:
            assert frames == 3
            assert int(sess.sync_state().health) == 19
            assert sess.frame == 3 and len(sess.frames) == 3
            assert np.array_equal(sess.frames[0], rx_act)
            assert nav_meta["tier"] == "reactive:door_entered"
            assert nav_meta["last_in_room_px"] == [100, 80]


def test_navigate_in_room_general_ceiling_hatch_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    wram = _make_wram_room(room_id=0xCEFB, width=16, height=16, samus_x=120, samus_y=120)
    # Seal row y=2 with 0x8 ceiling hatch blocks so _plan_guide_legs returns []
    for bx in range(16):
        _set_clip_tile(wram, 16, bx, 2, 0x8, 0x43 if bx == 6 else 0x00)
    env = _FakeEnv(wram)
    sess = mr_runner.MapRandoSession(env)
    seen: list[tuple[str, tuple[int, int]]] = []

    def _fake_plan(clip: Any, bts: Any, start: Any, tgt: Any, caps: Any, **_kw: Any) -> list[Any]:
        seen.append(("plan", tgt))
        return [] if tgt[1] <= 16 else [SimpleNamespace(needs_bomb=False)]

    monkeypatch.setattr(mr_runner, "_plan_guide_legs", _fake_plan)
    monkeypatch.setattr(mr_runner, "_wait_samus_controllable", lambda *a, **kw: 0)
    monkeypatch.setattr(mr_runner.skills, "prepare_room_approach", lambda *a, **kw: ("", 0))
    monkeypatch.setattr(
        mr_runner.reactive_nav,
        "run_reactive_nav",
        lambda *a, **kw: SimpleNamespace(reached=True, reason="region_reached", frames=12, last_in_room_px=(120, 68)),
    )
    monkeypatch.setattr(
        mr_runner.skills,
        "search_ceiling_hatch",
        lambda *a, **kw: (seen.append(("hatch", a[1])) or 30),
    )

    nav_meta: dict[str, Any] = {}
    ok, frames, detail = mr_runner.navigate_in_room(
        sess, (120, 8), goal_kind="door", lock_color="blue", nav_meta=nav_meta,
    )
    assert ok is True and detail == "ok"
    assert frames == 42
    assert nav_meta["tier"] == "ceiling_hatch"
    assert ("hatch", (120, 8)) in seen


def test_navigate_in_room_locked_ceiling_hatch_unlocks_then_exits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    wram = _make_wram_room(
        room_id=0xD017, width=16, height=16, samus_x=136, samus_y=120,
        health=146, max_health=199, missiles=10, max_missiles=10,
    )
    _put_u16(wram, ram.ADDR_COLLECTED_ITEMS, ram.GRAVITY_MASK | ram.SPACE_JUMP_MASK)
    # Red ceiling hatch PLM on left edge (6, 2) -> cap_px (104, 40), target_px (136, 8)
    _add_plm(wram, 16, 0, 0xC842, 6, 2)
    env = _FakeEnv(wram)
    sess = mr_runner.MapRandoSession(env)
    events: list[tuple[Any, ...]] = []

    monkeypatch.setattr(
        mr_runner,
        "_plan_guide_legs",
        lambda *a, **kw: [SimpleNamespace(needs_bomb=False)],
    )
    monkeypatch.setattr(mr_runner, "_wait_samus_controllable", lambda *a, **kw: 0)
    monkeypatch.setattr(mr_runner.skills, "prepare_room_approach", lambda *a, **kw: ("", 0))
    monkeypatch.setattr(
        mr_runner,
        "_execute_legs_tier1",
        lambda *a, **kw: (False, 100, "beam_no_hit", False),
    )
    monkeypatch.setattr(
        mr_runner.reactive_nav,
        "run_reactive_nav",
        lambda *a, **kw: SimpleNamespace(
            reached=(kw.get("goal_kind") == "region"),
            reason="region_reached" if kw.get("goal_kind") == "region" else "no_path",
            frames=15,
            best_snapshot=None,
            last_in_room_px=(136, 68),
        ),
    )
    monkeypatch.setattr(
        mr_runner.skills,
        "open_locked_door_at_cap",
        lambda *a, **kw: (events.append(("unlock", a[1], a[2], kw.get("door_direction"))) or (True, 25)),
    )
    monkeypatch.setattr(
        mr_runner.skills,
        "search_ceiling_hatch",
        lambda *a, **kw: (events.append(("hatch", a[1])) or 35),
    )

    nav_meta: dict[str, Any] = {}
    ok, frames, detail = mr_runner.navigate_in_room(
        sess, (136, 8), goal_kind="door", lock_color="red", door_direction="up", nav_meta=nav_meta,
    )
    assert ok is True and detail == "ok"
    assert frames == 75  # 15 approach + 25 unlock + 35 hatch
    assert nav_meta["tier"] == "ceiling_hatch"
    assert events == [("unlock", (104, 40), "red", "up"), ("hatch", (136, 8))]


def test_suitless_water_doubles_leg_frame_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    wram = _make_wram_room(room_id=0xD5A7, width=40, height=16, samus_x=40, samus_y=120)
    env = _FakeEnv(wram)
    sess = mr_runner.MapRandoSession(env)
    cd = ram.read_room_clipdata(env)
    caps = pathfind.InventoryCaps(space_jump=True, gravity=False)
    leg = pathfind.GuideLeg(
        guide=((40, 120), (540, 120)),
        ascending=False, needs_morph=False, needs_bomb=False, needs_shoot=False,
        needs_power_bomb=False, needs_super=False,
        goal_x=(516, 564), goal_y=(96, 144),
    )
    seen_mf: list[int] = []

    def _fake_beam(snap: bytes, spec: mr_runner.beam.BeamSpec, **kw: Any) -> list[Any]:
        seen_mf.append(spec.max_frames)
        return [SimpleNamespace(actions=np.zeros((1, 12), dtype=np.uint8))]

    monkeypatch.setattr(mr_runner.beam, "beam_search", _fake_beam)
    ok_dry, _f, _r, _d = mr_runner._execute_legs_tier1(
        sess, [leg], clipdata=cd, caps=caps, start_room_id=0xD5A7,
        target_px=(540, 120), goal_kind="region", use_rom=None,
        item_plm_slot=None, item_name=None, lock_color=None,
        is_elevator=False, use_reactive=False, width=160,
        max_frames_per_leg=900, jobs=1, suitless_water=False, log=None,
    )
    ok_wet, _f2, _r2, _d2 = mr_runner._execute_legs_tier1(
        sess, [leg], clipdata=cd, caps=caps, start_room_id=0xD5A7,
        target_px=(540, 120), goal_kind="region", use_rom=None,
        item_plm_slot=None, item_name=None, lock_color=None,
        is_elevator=False, use_reactive=False, width=160,
        max_frames_per_leg=900, jobs=1, suitless_water=True, log=None,
    )
    assert ok_dry is True and ok_wet is True
    assert seen_mf[0] == 425  # int(500 * 0.85)
    assert seen_mf[1] == 800  # int(500 * 1.6)


def test_perceive_room_matches_sandpit_entrance_node() -> None:
    logic = RoomLogicIndex.load_default()
    # East Sand Hall (0xD4C2): width=48, height=16; doors at left (0,8) and right (47,8).
    # Dropping through Top Sand Entrance (n3) lands at (369, 84) with no 0x9 tile at top.
    wram = _make_wram_room(room_id=0xD4C2, width=48, height=16, samus_x=369, samus_y=84)
    for dy in range(4):
        _set_clip_tile(wram, 48, 0, 6 + dy, 0x9)
        _set_clip_tile(wram, 48, 47, 6 + dy, 0x9)
    env = _FakeEnv(wram)
    perc = perceive_room(env, logic, previous_room=0xD48E)
    assert perc.room_id == 0xD4C2
    assert perc.node_id == 3  # Top Sand Entrance, NOT Left Door n1!


def test_navigate_in_room_scales_reactive_stall_frames_for_large_rooms(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[int] = []
    monkeypatch.setattr(mr_runner, "_wait_samus_controllable", lambda *a, **kw: 0)
    monkeypatch.setattr(mr_runner.skills, "prepare_room_approach", lambda *a, **kw: ("", 0))
    monkeypatch.setattr(
        mr_runner, "_plan_guide_legs", lambda *a, **kw: [SimpleNamespace(needs_bomb=False)],
    )

    def _fake_rx(*a: Any, **kw: Any) -> Any:
        seen.append(kw.get("stall_frames"))
        return SimpleNamespace(reached=True, reason="door_entered", frames=5, last_in_room_px=(100, 100))

    monkeypatch.setattr(mr_runner.reactive_nav, "run_reactive_nav", _fake_rx)

    for w, h in ((16, 16), (64, 128)):
        wram = _make_wram_room(room_id=0x9D19, width=w, height=h, samus_x=40, samus_y=40)
        sess = mr_runner.MapRandoSession(_FakeEnv(wram))
        ok, _f, _d = mr_runner.navigate_in_room(sess, (100, 100), goal_kind="door")
        assert ok is True

    assert seen == [135, 450]


def test_no_reachable_goals_farms_drops_to_unblock_ammo(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    rom_path = tmp_path / "seed.sfc"
    rom_path.write_bytes(b"\x00" * 16)
    state_path = tmp_path / "start.state"
    wram = _make_wram_room(
        room_id=0xAB64, width=48, height=32, samus_x=80, samus_y=360,
        health=199, max_health=199, missiles=0, max_missiles=0,
        supers=0, max_supers=5, pbs=0, max_pbs=5,
    )
    for dy in range(4):
        _set_clip_tile(wram, 48, 0, 20 + dy, 0x9)
    state_path.write_bytes(bytes(wram))
    fake_env = _FakeEnv(wram.copy(), rom_path=str(rom_path))
    monkeypatch.setattr(mr_runner.common, "make_maprando_env", lambda p, **kw: fake_env)
    monkeypatch.setattr(mr_runner, "list_enemies", lambda sess: [SimpleNamespace(x=800, y=1353, hp=20)])
    nav_seen: list[tuple[int, int]] = []
    monkeypatch.setattr(
        mr_runner.reactive_nav,
        "run_reactive_nav",
        lambda sess, tgt, **kw: (nav_seen.append(tgt) or SimpleNamespace(reached=True, reason="region_reached", frames=30)),
    )

    calls = {"farm": 0, "choose": 0}

    def _fake_farm(session: Any, **kw: Any) -> tuple[bool, int, str]:
        calls["farm"] += 1
        session.frame += 120
        _put_u16(session.env.wram, ram.ADDR_SUPER_MISSILES, 1)
        session.sync_state()
        return True, 120, "ok"

    def _fake_choose(self: BlindWorldGraph, *a: Any, **kw: Any) -> Any:
        calls["choose"] += 1
        return None  # stop after farming once on step 2 (no further farm gain)

    monkeypatch.setattr(mr_runner.skills, "farm_health_or_ammo", _fake_farm)
    monkeypatch.setattr(BlindWorldGraph, "choose_next_goal", _fake_choose)
    report = run_blind_maprando(rom_path, start_state_path=state_path, max_steps=3)
    assert calls["farm"] == 2
    assert nav_seen == [(800, 1353), (800, 1353)]
    assert report.steps_executed == 1
    assert report.steps[0].action_kind == "farm"
    assert report.steps[0].success is True
    assert report.steps[0].detail == "farmed:Super"
    assert report.final_inventory["supers"] == 1
    assert report.total_frames == 150
    assert report.stopped_reason == "no_reachable_goals"


def test_no_reachable_goals_hops_open_door_to_farm_drops(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    rom_path = tmp_path / "seed.sfc"
    rom_path.write_bytes(b"\x00" * 16)
    state_path = tmp_path / "start.state"
    # Big Pink (0x9D19, 80x160) at n9 left door (0, 136)
    wram = _make_wram_room(
        room_id=0x9D19, width=80, height=160, samus_x=42, samus_y=2176,
        health=30, max_health=199, missiles=0, max_missiles=5,
        supers=0, max_supers=5, pbs=0, max_pbs=5,
    )
    for dy in range(4):
        _set_clip_tile(wram, 80, 0, 134 + dy, 0x9)
    state_path.write_bytes(bytes(wram))
    fake_env = _FakeEnv(wram.copy(), rom_path=str(rom_path))
    monkeypatch.setattr(mr_runner.common, "make_maprando_env", lambda p, **kw: fake_env)

    orig_observe_room = BlindWorldGraph.observe_room

    def _seed_link(self: BlindWorldGraph, room_id: int, node_id: int, **kw: Any) -> None:
        orig_observe_room(self, room_id, node_id, **kw)
        if room_id == 0x9D19 and (0x9D19, 9) not in self.door_links:
            self.observe_transition(0x9D19, 9, 0x948C, 2, bidirectional=True)
            self.door_locks[(0x9D19, 9)] = "blue"

    monkeypatch.setattr(BlindWorldGraph, "observe_room", _seed_link)

    def _enemies(sess: Any) -> list[Any]:
        rid = int(sess.sync_state().room_id)
        if rid == 0x9D19:
            return [SimpleNamespace(x=821, y=1449, hp=20)]  # unreachable inside Big Pink
        if rid == 0x948C:
            return [SimpleNamespace(x=660, y=128, hp=40)]  # reachable Kihunter right inside door
        return []

    monkeypatch.setattr(mr_runner, "list_enemies", _enemies)
    monkeypatch.setattr(
        mr_runner.reactive_nav,
        "run_reactive_nav",
        lambda sess, tgt, **kw: SimpleNamespace(reached=False, reason="no_path", frames=0),
    )

    def _fake_nav(session: Any, target_px: tuple[int, int], *, goal_kind: str, **kw: Any) -> tuple[bool, int, str]:
        assert goal_kind == "door"
        assert kw.get("lock_color") == "blue"
        dst = _make_wram_room(
            room_id=0x948C, width=48, height=48, samus_x=720, samus_y=128,
            health=30, max_health=199, missiles=0, max_missiles=5,
            supers=0, max_supers=5, pbs=0, max_pbs=5,
        )
        for dy in range(4):
            _set_clip_tile(dst, 48, 47, 6 + dy, 0x9)
        session.env.wram[:] = dst
        session.frame += 45
        session.sync_state()
        return True, 45, "ok"

    farm_rooms: list[int] = []

    def _fake_farm(session: Any, **kw: Any) -> tuple[bool, int, str]:
        rid = int(session.sync_state().room_id)
        farm_rooms.append(rid)
        if rid == 0x9D19:
            return False, 0, "no_drops"
        session.frame += 90
        _put_u16(session.env.wram, ram.ADDR_POWER_BOMBS, 1)
        session.sync_state()
        return True, 90, "ok"

    reset_calls: list[list[str]] = []
    orig_reset = BlindWorldGraph.reset_failures_on_inventory_gain

    def _track_reset(self: BlindWorldGraph, gained: Any = None) -> None:
        if gained is not None:
            reset_calls.append(list(gained))
        orig_reset(self, gained)

    monkeypatch.setattr(mr_runner, "navigate_in_room", _fake_nav)
    monkeypatch.setattr(mr_runner.skills, "farm_health_or_ammo", _fake_farm)
    monkeypatch.setattr(BlindWorldGraph, "reset_failures_on_inventory_gain", _track_reset)
    monkeypatch.setattr(BlindWorldGraph, "choose_next_goal", lambda self, *a, **kw: None)

    logs: list[str] = []
    report = run_blind_maprando(rom_path, start_state_path=state_path, max_steps=2, log=logs.append)
    assert farm_rooms == [0x9D19, 0x948C, 0x948C]
    assert report.steps_executed == 1
    assert report.steps[0].action_kind == "farm"
    assert report.steps[0].success is True
    assert report.steps[0].detail == "farm_hop:0x9D19->0x948C:PowerBomb"
    assert report.steps[0].dst_room_id == 0x948C
    assert report.steps[0].dst_node == 2
    assert report.final_room_id == 0x948C
    assert report.final_inventory["power_bombs"] == 1
    assert report.total_frames == 135
    assert reset_calls == [["PowerBomb"]]
    assert any("farm_miss" in line for line in logs)
    assert any("farm_hop:0x9D19->0x948C:PowerBomb" in line for line in logs)


def test_perceive_room_reads_maridia_tube_broken_flag() -> None:
    logic = RoomLogicIndex.load_default()
    wram = _make_wram_room(room_id=0xCEFB, width=16, height=48, samus_x=40, samus_y=384)
    _set_clip_tile(wram, 16, 8, 26, 0x8)  # intact glass floor
    env = _FakeEnv(wram)
    assert "f_MaridiaTubeBroken" not in perceive_room(env, logic).defeated_boss_flags
    wram[ram.ADDR_EVENT_FLAGS + 1] = 0x08
    assert "f_MaridiaTubeBroken" in perceive_room(env, logic).defeated_boss_flags
    # Also detects broken glass via clip[26, 8] == 0 before event bit finishes flipping.
    wram[ram.ADDR_EVENT_FLAGS + 1] = 0x00
    _set_clip_tile(wram, 16, 8, 26, 0x0)
    assert "f_MaridiaTubeBroken" in perceive_room(env, logic).defeated_boss_flags


def test_break_tube_step_runs_and_clears_event(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    rom_path = tmp_path / "seed.sfc"
    rom_path.write_bytes(b"\x00" * 16)
    state_path = tmp_path / "start.state"
    wram = _make_wram_room(
        room_id=0xCEFB, width=16, height=48, samus_x=40, samus_y=384,
        health=195, max_health=199, collected_items=ram.MORPH_BALL_MASK,
        pbs=3, max_pbs=5,
    )
    for dy in range(4):
        _set_clip_tile(wram, 16, 0, 22 + dy, 0x9)
    _set_clip_tile(wram, 16, 8, 26, 0x8)  # intact glass floor
    state_path.write_bytes(bytes(wram))
    fake_env = _FakeEnv(wram.copy(), rom_path=str(rom_path))
    monkeypatch.setattr(mr_runner.common, "make_maprando_env", lambda p, **kw: fake_env)
    monkeypatch.setattr(mr_runner, "navigate_in_room", lambda *a, **kw: (True, 20, "ok"))

    def _fake_break(session: Any, **kw: Any) -> tuple[bool, int, str]:
        session.env.wram[ram.ADDR_EVENT_FLAGS + 1] |= 0x08
        session.frame += 110
        return True, 110, "tube_broken"

    monkeypatch.setattr(mr_runner, "_break_maridia_tube", _fake_break)
    report = run_blind_maprando(rom_path, start_state_path=state_path, max_steps=1)
    assert report.steps_executed == 1
    assert report.steps[0].action_kind == "break_tube"
    assert report.steps[0].success is True
    assert report.steps[0].detail == "tube_broken"
    assert report.total_frames == 130
    assert "f_MaridiaTubeBroken" in report.final_inventory["flags"]

    # Entering from n4 (above the intact glass ceiling, samus_y < 336) aims at (128, 304).
    wram_top = _make_wram_room(
        room_id=0xCEFB, width=16, height=48, samus_x=138, samus_y=95,
        health=41, max_health=399, collected_items=ram.MORPH_BALL_MASK | ram.GRAVITY_MASK | ram.SPACE_JUMP_MASK,
        pbs=1, max_pbs=5,
    )
    _set_clip_tile(wram_top, 16, 8, 26, 0x8)
    _set_clip_tile(wram_top, 16, 6, 0, 0x9)
    state_top = tmp_path / "start_top.state"
    state_top.write_bytes(bytes(wram_top))
    env_top = _FakeEnv(wram_top.copy(), rom_path=str(rom_path))
    monkeypatch.setattr(mr_runner.common, "make_maprando_env", lambda p, **kw: env_top)
    seen_targets: list[tuple[int, int]] = []
    monkeypatch.setattr(
        mr_runner, "navigate_in_room",
        lambda sess, tgt, **kw: (seen_targets.append(tgt) or (True, 20, "ok")),
    )
    from super_metroid.maprando.world import GoalStep

    monkeypatch.setattr(
        BlindWorldGraph, "choose_next_goal",
        lambda self, *a, **kw: None if env_top.wram[ram.ADDR_EVENT_FLAGS + 1] & 0x08 else mr_runner.ExplorationPlan(
            goal_kind="event", target_room=0xCEFB, target_node=5,
            steps=(GoalStep(room_id=0xCEFB, from_node=4, to_node=5, kind="break_tube", node_sub_type="power_bomb"),),
            cost=1.0, reason="break tube", can_return=True,
        ),
    )
    rep_top = run_blind_maprando(rom_path, start_state_path=state_top, max_steps=1)
    assert rep_top.steps[0].success is True
    assert seen_targets == [(128, 304)]


def test_mandatory_kill_room_auto_clears_gray_doors(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    rom_path = tmp_path / "seed.sfc"
    rom_path.write_bytes(b"\x00" * 16)
    state_path = tmp_path / "start.state"
    # Pit Room (0x975C) with locked gray door on Left (n1)
    wram = _make_wram_room(
        room_id=0x975C, width=48, height=32, samus_x=80, samus_y=120,
        health=299, max_health=299, missiles=19, max_missiles=25, supers=5, max_supers=5,
    )
    for dy in range(4):
        _set_clip_tile(wram, 48, 0, 6 + dy, 0x9)
    _add_plm(wram, 48, 0, 0xC848, 1, 6)  # gray door PLM
    state_path.write_bytes(bytes(wram))
    fake_env = _FakeEnv(wram.copy(), rom_path=str(rom_path))
    monkeypatch.setattr(mr_runner.common, "make_maprando_env", lambda p, **kw: fake_env)

    cleared = {"done": False}
    monkeypatch.setattr(
        mr_runner.combat_adapter,
        "MANDATORY_CLEAR_ROOMS",
        {0x975C: "pit_room"},
        raising=False,
    )
    monkeypatch.setattr(
        mr_runner.combat_adapter,
        "is_room_cleared",
        lambda env, rid: cleared["done"],
        raising=False,
    )

    def _fake_clear(session: Any, rid: int, **kw: Any) -> None:
        assert rid == 0x975C
        cleared["done"] = True
        session.frame += 200
        # Unlock gray door PLM
        _put_u16(session.env.wram, plm.ADDR_PLM_ID, 0)

    monkeypatch.setattr(mr_runner.combat_adapter, "play_room_clear_combat", _fake_clear, raising=False)
    monkeypatch.setattr(BlindWorldGraph, "choose_next_goal", lambda self, *a, **kw: None)

    report = run_blind_maprando(rom_path, start_state_path=state_path, max_steps=2)
    assert report.steps_executed == 1
    assert report.steps[0].action_kind == "room_clear"
    assert report.steps[0].success is True
    assert report.steps[0].detail == "cleared_0x975C"
    assert report.total_frames == 200
    assert report.stopped_reason == "no_reachable_goals"
    # Once room is cleared, perceive_room upgrades gray door locks to blue automatically.
    perc_after = perceive_room(fake_env, RoomLogicIndex.load_default())
    _add_plm(fake_env.wram, 48, 0, 0xC848, 1, 6)
    perc_cleared = perceive_room(fake_env, RoomLogicIndex.load_default())
    assert perc_cleared.door_locks.get(1) == "blue"
    assert 1 in perc_cleared.open_doors
    assert "pit_room" in perc_cleared.defeated_boss_flags


def test_cross_door_conflicting_exit_preserves_existing_link_and_marks_wrong_exit(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from super_metroid.maprando.world import GoalStep

    rom_path = tmp_path / "seed.sfc"
    rom_path.write_bytes(b"\x00" * 16)
    state_path = tmp_path / "start.state"
    # Botwoon Energy Tank Room (0xD7E4, 112x16) near n4 right door (111, 8)
    wram = _make_wram_room(
        room_id=0xD7E4, width=112, height=16, samus_x=1720, samus_y=128,
        health=150, max_health=199,
    )
    for dy in range(4):
        _set_clip_tile(wram, 112, 111, 6 + dy, 0x9)
    state_path.write_bytes(bytes(wram))
    fake_env = _FakeEnv(wram.copy(), rom_path=str(rom_path))
    monkeypatch.setattr(mr_runner.common, "make_maprando_env", lambda p, **kw: fake_env)

    captured: list[BlindWorldGraph] = []
    orig_observe_room = BlindWorldGraph.observe_room

    def _seed_link(self: BlindWorldGraph, room_id: int, node_id: int, **kw: Any) -> None:
        orig_observe_room(self, room_id, node_id, **kw)
        if not captured:
            captured.append(self)
        if room_id == 0xD7E4 and (0xD7E4, 4) not in self.door_links:
            self.observe_transition(0xD7E4, 4, 0x957D, 2, bidirectional=True)

    monkeypatch.setattr(BlindWorldGraph, "observe_room", _seed_link)

    def _fake_nav(session: Any, target_px: tuple[int, int], *, nav_meta: dict[str, Any] | None = None, **kw: Any) -> tuple[bool, int, str]:
        # Simulate accidentally dropping into 0xD898:n3 with no last_in_room_px override.
        dst = _make_wram_room(room_id=0xD898, width=32, height=32, samus_x=40, samus_y=128, health=150, max_health=199)
        for dy in range(4):
            _set_clip_tile(dst, 32, 0, 6 + dy, 0x9)
        session.env.wram[:] = dst
        session.frame += 40
        session.sync_state()
        return True, 40, "ok"

    monkeypatch.setattr(mr_runner, "navigate_in_room", _fake_nav)
    monkeypatch.setattr(
        BlindWorldGraph, "choose_next_goal",
        lambda self, *a, **kw: mr_runner.ExplorationPlan(
            goal_kind="door", target_room=0x957D, target_node=2,
            steps=(GoalStep(room_id=0xD7E4, from_node=4, to_node=4, kind="cross_door"),),
            cost=1.0, reason="cross n4", can_return=True,
        ),
    )

    report = run_blind_maprando(rom_path, start_state_path=state_path, max_steps=1)
    assert report.steps_executed == 1
    assert report.steps[0].success is False
    assert report.steps[0].detail == "wrong_exit"
    assert captured[0].door_links[(0xD7E4, 4)] == (0x957D, 2)
    assert (0xD7E4, 4) not in captured[0].one_way_links


# ---------------------------------------------------------------------------
# Live ROM verification tests (@pytest.mark.rom, subprocess-isolated)
# ---------------------------------------------------------------------------


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


@pytest.mark.rom
def test_rom_bubble_mountain_seed3_power_bomb() -> None:
    """Live ROM verification: Bubble Mountain (Seed 3) bottom-right Power Bomb pickup."""
    if not fastcore.available():
        pytest.skip("fast core not built: retro_harness/fastcore/build.sh")
    root = _repo_root()
    seed3_rom = root / "roms" / "maprando" / "seed_3" / "maprando_basic_seed3.sfc"
    room2_state = root / "roms" / "maprando" / "seed_3" / "room2_from_left.state"
    if not (seed3_rom.is_file() and room2_state.is_file()):
        pytest.skip("roms/maprando/seed_3 ROM or state not present")

    script = f"""
if __name__ == "__main__":
    import json
    from pathlib import Path
    from retro_harness.env import read_state_bytes
    from super_metroid.dev.common import make_maprando_env
    from super_metroid.maprando.logic import RoomLogicIndex
    from super_metroid.maprando.runner import MapRandoSession, perceive_room, navigate_in_room

    rom = Path({str(seed3_rom)!r}).resolve()
    env = make_maprando_env(rom, skip_dsp=True)
    env.reset()
    env.em.set_state(read_state_bytes(Path({str(room2_state)!r})))
    session = MapRandoSession(env)
    logic = RoomLogicIndex.load_default()
    perc = perceive_room(env, logic)
    nid = next(iter(perc.visible_items))
    ok, frames, detail = navigate_in_room(
        session,
        perc.item_positions_px[nid],
        goal_kind="item",
        rom_path=str(rom),
        item_plm_slot=perc.item_plm_slots[nid],
        item_name=perc.visible_items[nid],
        width=160,
        max_frames_per_leg=900,
    )
    st = session.state
    print(json.dumps({{
        "room_id": perc.room_id,
        "node_id": perc.node_id,
        "item": perc.visible_items[nid],
        "ok": ok,
        "frames": frames,
        "detail": detail,
        "pb": st.power_bombs,
        "max_pb": st.max_power_bombs,
        "health": st.health,
    }}))
"""
    proc = subprocess.run([sys.executable, "-c", script], check=True, capture_output=True, text=True)
    payload = json.loads(proc.stdout.strip().splitlines()[-1])
    assert payload["room_id"] == 0xACB3
    assert payload["node_id"] == 6
    assert payload["item"] == "power_bomb"
    assert payload["ok"] is True
    assert payload["detail"] == "ok"
    assert payload["pb"] == 5
    assert payload["max_pb"] == 5
    assert payload["health"] > 0


@pytest.mark.rom
def test_rom_blind_seed1_multi_room(tmp_path: Path) -> None:
    """Bank Seed 1's opening wall jump, resume through Space Jump, and replay."""
    if not fastcore.available():
        pytest.skip("fast core not built: retro_harness/fastcore/build.sh")
    root = _repo_root()
    seed1_rom = root / "roms" / "maprando" / "seed_1" / "maprando_basic_seed1.sfc"
    if not seed1_rom.is_file():
        pytest.skip("roms/maprando/seed_1 ROM not present")

    graph_out = tmp_path / "seed1_graph.json"
    tape = tmp_path / "seed1_route.npz"
    command = [sys.executable, "-m", "super_metroid.maprando", "--rom", str(seed1_rom)]
    subprocess.run(
        [*command, "--record", str(tape), "--steps", "3", "--jobs", "8"],
        check=True, capture_output=True, text=True,
    )
    proc = subprocess.run(
        [*command, "--resume", str(tape), "--steps", "4", "--save-graph", str(graph_out), "--json"],
        check=True,
        capture_output=True,
        text=True,
    )
    payload = json.loads(proc.stdout)
    assert payload["steps_executed"] == 4
    assert len(payload["rooms_visited_int"]) >= 3
    assert payload["doors_discovered"] >= 4
    assert any(it["item"] == "space_jump" for it in payload["items_collected"])
    assert "SpaceJump" in payload["final_inventory"]["items"]
    assert graph_out.is_file()
    replay = subprocess.run([*command, "--replay", str(tape)], check=True, capture_output=True, text=True)
    assert "at 5 boundaries" in replay.stdout


@pytest.mark.rom
def test_rom_seed3_exits_bubble_mountain_after_pickup() -> None:
    """Pin the Bubble Mountain n6->n8 pickup and n8->n3 wall-jump + upward-shot exit."""
    seed = _repo_root() / "roms" / "maprando" / "seed_3"
    rom, state = seed / "maprando_basic_seed3.sfc", seed / "boot_landing.state"
    if not (fastcore.available() and rom.is_file() and state.is_file()):
        pytest.skip("seed 3 or fastcore not available")
    script = """
import json, sys
from pathlib import Path
from super_metroid import ram
from super_metroid.dev import common
from super_metroid.maprando import logic, runner

rom_path, state_path = sys.argv[1], sys.argv[2]
idx = logic.RoomLogicIndex.load_default()
env = common.make_maprando_env(rom_path, skip_dsp=True)
try:
    env.reset()
    env.em.set_state(runner.read_state_bytes(Path(state_path)))
    sess = runner.MapRandoSession(env)
    runner._wait_samus_controllable(sess)
    # 1. Landing Site n5 -> n2 (Bubble Mountain n6)
    p0 = runner.perceive_room(env, idx, previous_room=None)
    ok1, f1, d1 = runner.navigate_in_room(
        sess, p0.door_positions_px[2], goal_kind="door", lock_color=p0.door_locks.get(2),
        rom_path=rom_path, width=160, jobs=5,
    )
    assert ok1 and int(sess.state.room_id) == 0xACB3, (ok1, f1, d1, hex(int(sess.state.room_id)))
    # 2. Bubble Mountain n6 -> n8 (Power Bomb pickup)
    p1 = runner.perceive_room(env, idx, previous_room=0x91F8)
    ok2, f2, d2 = runner.navigate_in_room(
        sess, p1.item_positions_px[8], goal_kind="item",
        item_plm_slot=p1.item_plm_slots.get(8), item_name=p1.visible_items.get(8),
        rom_path=rom_path, width=160, jobs=5,
    )
    assert ok2 and int(sess.state.max_power_bombs) == 5, (ok2, f2, d2, int(sess.state.max_power_bombs))
    # 3. Bubble Mountain n8 -> n3 (wall-jump climb with regenerating overhead shot blocks -> Plowerhouse)
    p2 = runner.perceive_room(env, idx, previous_room=0x91F8)
    ok3, f3, d3 = runner.navigate_in_room(
        sess, p2.door_positions_px[3], goal_kind="door", lock_color=p2.door_locks.get(3),
        rom_path=rom_path, width=160, jobs=5,
    )
    st = sess.state
    print(json.dumps({
        "ok": [ok1, ok2, ok3],
        "details": [d1, d2, d3],
        "room_id": int(st.room_id),
        "game_state": int(st.game_state),
        "energy": int(st.health),
        "power_bombs": int(st.power_bombs),
    }))
finally:
    env.close()
"""
    proc = subprocess.run(
        [sys.executable, "-c", script, str(rom), str(state)],
        check=False, capture_output=True, text=True, timeout=180,
    )
    assert proc.returncode == 0, proc.stderr
    res = json.loads(proc.stdout)
    assert res["ok"] == [True, True, True], res
    assert res["room_id"] == 0xB482, res
    assert res["game_state"] == ram.GS_ORDINARY, res
    assert res["energy"] > 0, res
    assert res["power_bombs"] == 5, res


@pytest.mark.rom
def test_rom_seed3_safe_return_opening_and_ship_refill() -> None:
    """Natural seed 3 opening collects Space Jump then Power Bomb, returns, refills at ship, and exits."""
    seed = _repo_root() / "roms" / "maprando" / "seed_3"
    rom, state = seed / "maprando_basic_seed3.sfc", seed / "boot_landing.state"
    if not (fastcore.available() and rom.is_file() and state.is_file()):
        pytest.skip("seed 3 or fastcore not available")
    proc = subprocess.run(
        [
            sys.executable, "-m", "super_metroid.maprando",
            "--rom", str(rom), "--state", str(state), "--steps", "8",
            "--low-energy-threshold", "98",
            "--width", "160", "--jobs", "4", "--json",
        ],
        check=True, capture_output=True, text=True, timeout=420,
    )
    run = json.loads(proc.stdout)
    assert len(run["steps"]) == 8 and all(step["success"] for step in run["steps"]), run["steps"]
    items = [it["item"] for it in run["items_collected"]]
    assert items[:2] == ["space_jump", "power_bomb"], items
    assert any(s["action_kind"] == "intra_refill" and s["energy_after"] == 99 for s in run["steps"])
    assert run["final_room_id"] == 0x9C07
    assert run["final_inventory"]["energy"] == 99
    assert run["final_inventory"]["power_bombs"] == 5


def test_yellow_lock_door_prefers_approach_unlock_before_direct_door_beam(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    wram = _make_wram_room(
        room_id=0xB4AD, width=16, height=96, samus_x=104, samus_y=920,
        health=19,
        collected_items=ram.MORPH_BALL_MASK | ram.SPACE_JUMP_MASK | ram.GRAVITY_MASK,
    )
    _put_u16(wram, ram.ADDR_POWER_BOMBS, 5)
    _put_u16(wram, ram.ADDR_MAX_POWER_BOMBS, 5)
    _add_plm(wram, 16, 0, 0xC85A, 1, 86)
    env = _FakeEnv(wram)
    sess = mr_runner.MapRandoSession(env)
    cd = ram.read_room_clipdata(env)
    caps = pathfind.inventory_caps_from_state(ram.parse_env_state(env))
    leg = pathfind.GuideLeg(
        guide=((104, 920), (56, 1416), (8, 1416)),
        ascending=False, needs_morph=False, needs_bomb=False, needs_shoot=False,
        needs_power_bomb=False, needs_super=False,
        goal_x=(0, 32), goal_y=(1392, 1440),
    )
    specs: list[mr_runner.beam.BeamSpec] = []

    def _fake_beam(snap: bytes, spec: mr_runner.beam.BeamSpec, **kw: Any) -> list[Any]:
        specs.append(spec)
        return [SimpleNamespace(actions=np.zeros((2, 12), dtype=np.uint8))]

    def _fake_open(s: Any, cap_px: Any, lock_color: str, **kw: Any) -> tuple[bool, int]:
        assert lock_color == "yellow"
        _put_u16(s.env.wram, ram.ADDR_ROOM_ID, 0xCFC9)
        s.sync_state()
        return True, 120

    monkeypatch.setattr(mr_runner.beam, "beam_search", _fake_beam)
    monkeypatch.setattr(mr_runner.skills, "open_locked_door_at_cap", _fake_open)
    ok, _f, err, done = mr_runner._execute_legs_tier1(
        sess, [leg], clipdata=cd, caps=caps, start_room_id=0xB4AD,
        target_px=(8, 1416), goal_kind="door", use_rom="/tmp/fake.sfc",
        item_plm_slot=None, item_name=None, lock_color="yellow",
        is_elevator=False, use_reactive=False, width=160, max_frames_per_leg=600,
        jobs=2, log=None,
    )
    assert ok is True and done is True and err == "ok"
    # First (and only) beam spec must be the deterministic "region" approach, never a stalled "door" search.
    assert len(specs) == 1
    assert specs[0].goal == "region"


def test_wall_jump_enables_shoot_chords_on_kill_strat_and_enemy_escalation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    wram = _make_wram_room(room_id=0xB6EE, width=48, height=64, samus_x=369, samus_y=483, health=99)
    # Place one live enemy along the climb leg
    base = 0x0F78
    _put_u16(wram, base, 0xDFBF)
    _put_u16(wram, base + 0x02, 438)
    _put_u16(wram, base + 0x06, 464)
    _put_u16(wram, base + 0x14, 20)
    env = _FakeEnv(wram)
    sess = mr_runner.MapRandoSession(env)
    cd = ram.read_room_clipdata(env)
    caps = pathfind.inventory_caps_from_state(ram.parse_env_state(env))
    wj_leg = pathfind.GuideLeg(
        guide=((369, 483), (472, 360), (408, 232)),
        ascending=True, needs_morph=False, needs_bomb=False, needs_shoot=False,
        needs_power_bomb=False, needs_super=False, needs_wall_jump=True,
        goal_x=(384, 432), goal_y=(208, 256),
    )
    seen: list[bool] = []

    def _fake_wj(s: Any, guide: Any, tgt: Any, **kw: Any) -> tuple[bool, int, str]:
        seen.append(bool(kw.get("include_shoot")))
        return (len(seen) >= 2), 10, "ok" if len(seen) >= 2 else "wall_jump_no_hit"

    monkeypatch.setattr(mr_runner.skills, "climb_wall_jump_leg", _fake_wj)
    # 1. With no Kill strat and high HP: first pass omits shoot, local escalation enables shoot for climb enemies.
    ok1, _, _, _ = mr_runner._execute_legs_tier1(
        sess, [wj_leg], clipdata=cd, caps=caps, start_room_id=0xB6EE,
        target_px=(408, 232), goal_kind="region", use_rom="/tmp/fake.sfc",
        item_plm_slot=None, item_name=None, lock_color=None,
        is_elevator=False, use_reactive=False, width=160, max_frames_per_leg=600,
        jobs=2, strat_names=("Dodge Everything",), log=None,
    )
    assert ok1 is True
    assert seen == [False, True]

    # 2. With 'Kill Enemies' in strat_names: first pass immediately enables shoot.
    seen.clear()
    ok2, _, _, _ = mr_runner._execute_legs_tier1(
        sess, [wj_leg], clipdata=cd, caps=caps, start_room_id=0xB6EE,
        target_px=(408, 232), goal_kind="region", use_rom="/tmp/fake.sfc",
        item_plm_slot=None, item_name=None, lock_color=None,
        is_elevator=False, use_reactive=False, width=160, max_frames_per_leg=600,
        jobs=2, strat_names=("Dodge Everything", "Kill Enemies"), log=None,
    )
    assert ok2 is True
    assert seen == [True, True] or seen[0] is True


# ---------------------------------------------------------------------------
# Stream Plan Step 4: Automatic whole-seed backtracking tests
# ---------------------------------------------------------------------------


def _make_two_branch_hub_env(rom_path: Path) -> Any:
    """Deterministic stub env with Landing Site (n5 -> n2 dead-end Flyway, n5 -> n4 good Moat)."""
    hub_wram = _make_wram_room(
        room_id=0x91F8, width=144, height=80, samus_x=1152, samus_y=1088, health=99, max_health=99,
    )
    for bx, by in ((0, 40), (0, 72), (143, 24), (143, 72)):
        for dy in range(4):
            _set_clip_tile(hub_wram, 144, bx, by - 2 + dy, 0x9)

    dead_wram = _make_wram_room(
        room_id=0x9879, width=48, height=16, samus_x=40, samus_y=128, health=99, max_health=99,
    )
    for dy in range(4):
        _set_clip_tile(dead_wram, 48, 0, 6 + dy, 0x9)

    good_wram = _make_wram_room(
        room_id=0x95FF, width=32, height=32, samus_x=472, samus_y=139, health=99, max_health=99,
    )
    for dy in range(4):
        _set_clip_tile(good_wram, 32, 0, 6 + dy, 0x9)
        _set_clip_tile(good_wram, 32, 31, 6 + dy, 0x9)

    class _BranchEnv(_FakeEnv):
        def __init__(self) -> None:
            super().__init__(hub_wram.copy(), rom_path=str(rom_path))
            self._init_wram = hub_wram.copy()

        def reset(self) -> tuple[np.ndarray, dict[str, Any]]:
            self.wram[:] = self._init_wram
            self.step_count = 0
            return np.zeros((1, 1, 3), dtype=np.uint8), {}

        def step(self, action: np.ndarray) -> tuple[np.ndarray, float, bool, bool, dict[str, Any]]:
            self.step_count += 1
            # Deterministic WRAM evolution from button inputs so RouteTape.replay matches 100%!
            if int(action[6]) == 1:  # LEFT -> enter dead-end Flyway (0x9879)
                self.wram[:] = dead_wram
            elif int(action[7]) == 1:  # RIGHT -> enter good Moat (0x95FF)
                self.wram[:] = good_wram
            elif int(action[8]) == 1:  # A -> enter dead-end Flyway at critical 15 HP
                self.wram[:] = dead_wram
                _put_u16(self.wram, ram.ADDR_HEALTH, 15)
            # Encode step counter in unused WRAM byte so every boundary has a distinct RAM hash.
            self.wram[0x0010] = (int(self.wram[0x0010]) + 1 + sum(int(x) for x in action)) & 0xFF
            return np.zeros((1, 1, 3), dtype=np.uint8), 0.0, False, False, {}

    return _BranchEnv


def test_auto_backtrack_on_no_reachable_goals_truncates_tape_and_takes_alternate_branch(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from super_metroid.maprando.tape import RouteTape
    from super_metroid.maprando.world import GoalStep

    rom_path = tmp_path / "seed.sfc"
    rom_path.write_bytes(b"AUTO_BT_ROM_DATA")
    tape_path = tmp_path / "run_bt.npz"
    env_cls = _make_two_branch_hub_env(rom_path)
    live_env = env_cls()

    monkeypatch.setattr(mr_runner.common, "make_maprando_env", lambda p, **kw: live_env)

    # Planner: in Landing Site (0x91F8 n5), prefers door n2 (dead end) unless banned,
    # then falls back to door n4 (good branch). In Flyway (0x9879), returns None (dead end).
    # In Moat (0x95FF), returns None after arriving so run stops cleanly after verifying arrival.
    def _branch_choose(self: BlindWorldGraph, room_id: int, node_id: int, *a: Any, **kw: Any) -> Any:
        if room_id == 0x91F8:
            if not self.is_edge_banned(0x91F8, 5, 2) and self.failed_attempts.get((0x91F8, 5, 2), 0) < 2:
                return mr_runner.ExplorationPlan(
                    goal_kind="door", target_room=0x91F8, target_node=2,
                    steps=(
                        GoalStep(room_id=0x91F8, from_node=5, to_node=2, kind="intra_door"),
                        GoalStep(room_id=0x91F8, from_node=2, to_node=2, kind="cross_door"),
                    ),
                    cost=1.0, reason="try_dead_end_n2", can_return=True,
                )
            if not self.is_edge_banned(0x91F8, 5, 4) and self.failed_attempts.get((0x91F8, 5, 4), 0) < 2:
                return mr_runner.ExplorationPlan(
                    goal_kind="door", target_room=0x91F8, target_node=4,
                    steps=(
                        GoalStep(room_id=0x91F8, from_node=5, to_node=4, kind="intra_door"),
                        GoalStep(room_id=0x91F8, from_node=4, to_node=4, kind="cross_door"),
                    ),
                    cost=2.0, reason="try_good_branch_n4", can_return=True,
                )
        return None

    def _branch_nav(session: Any, target_px: tuple[int, int], **kw: Any) -> tuple[bool, int, str]:
        # Door n2 is on left (x < 500), Door n4 is on right (x > 1500).
        act = np.zeros(12, dtype=np.uint8)
        if target_px[0] < 500:
            act[6] = 1  # LEFT -> dead-end Flyway
        else:
            act[7] = 1  # RIGHT -> good Moat
        for _ in range(4):
            session.step(act, "test_nav")
        return True, 4, "ok"

    monkeypatch.setattr(BlindWorldGraph, "choose_next_goal", _branch_choose)
    monkeypatch.setattr(mr_runner, "navigate_in_room", _branch_nav)

    report = run_blind_maprando(rom_path, tape_path=tape_path, max_steps=2, auto_backtrack=True)

    assert report.execution_summary["backtracks_performed"] == 1
    ev = report.execution_summary["backtrack_events"][0]
    assert ev["reason"] == "no_reachable_goals"
    assert ev["to_step"] == 0
    assert [0x91F8, 5, 2] in ev["banned_edges"]
    assert report.final_room_id == 0x95FF  # Ended on the good branch!
    assert len(report.steps) == 1  # Dead-end step was truncated cleanly!
    assert report.steps[0].dst_room_id == 0x95FF

    # Verify the saved tape replays cleanly from power-on with 100% matching RAM digests!
    loaded = RouteTape(tape_path, rom_path)
    loaded.load()
    assert len(loaded.boundaries) == 2  # boot boundary + 1 winning step boundary
    assert len(loaded.step_checkpoints) == 2
    assert len(loaded.checkpoint["steps"]) == 1
    replay_env = env_cls()
    loaded.replay(replay_env)
    assert int(ram.parse_env_state(replay_env).room_id) == 0x95FF


def test_auto_backtrack_on_repeated_failures_and_exhaustion_stops_cleanly(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from super_metroid.maprando.world import GoalStep

    rom_path = tmp_path / "seed.sfc"
    rom_path.write_bytes(b"REPEAT_FAIL_ROM")
    state_path = tmp_path / "start.state"
    env_cls = _make_two_branch_hub_env(rom_path)
    live_env = env_cls()
    state_path.write_bytes(live_env.get_state())
    monkeypatch.setattr(mr_runner.common, "make_maprando_env", lambda p, **kw: live_env)

    # Hub (0x91F8 n5) has two branches: n2 -> Flyway (0x9879), n4 -> Moat (0x95FF).
    # Both destination rooms have edges that ALWAYS fail navigation -> after 3 failures
    # in Flyway, backtrack rewinds to Landing Site, bans n2, enters Moat, fails 3 times,
    # tries to backtrack again, sees all branches exhausted, and stops cleanly!
    def _fail_choose(self: BlindWorldGraph, room_id: int, node_id: int, *a: Any, **kw: Any) -> Any:
        if room_id == 0x91F8:
            if not self.is_edge_banned(0x91F8, 5, 2):
                return mr_runner.ExplorationPlan(
                    goal_kind="door", target_room=0x91F8, target_node=2,
                    steps=(
                        GoalStep(room_id=0x91F8, from_node=5, to_node=2, kind="intra_door"),
                        GoalStep(room_id=0x91F8, from_node=2, to_node=2, kind="cross_door"),
                    ),
                    cost=1.0, reason="enter_flyway", can_return=True,
                )
            if not self.is_edge_banned(0x91F8, 5, 4):
                return mr_runner.ExplorationPlan(
                    goal_kind="door", target_room=0x91F8, target_node=4,
                    steps=(
                        GoalStep(room_id=0x91F8, from_node=5, to_node=4, kind="intra_door"),
                        GoalStep(room_id=0x91F8, from_node=4, to_node=4, kind="cross_door"),
                    ),
                    cost=2.0, reason="enter_moat", can_return=True,
                )
            return None
        # Inside destination rooms, keep returning an intra_door that always fails.
        if not self.is_edge_banned(room_id, node_id, 99):
            return mr_runner.ExplorationPlan(
                goal_kind="door", target_room=room_id, target_node=99,
                steps=(GoalStep(room_id=room_id, from_node=node_id, to_node=99, kind="intra_door"),),
                cost=1.0, reason="stuck_edge", can_return=True,
            )
        return None

    def _nav_hub_ok_else_fail(session: Any, target_px: tuple[int, int], **kw: Any) -> tuple[bool, int, str]:
        if int(session.state.room_id) == 0x91F8:
            act = np.zeros(12, dtype=np.uint8)
            act[6 if target_px[0] < 500 else 7] = 1
            session.step(act, "hub_cross")
            return True, 1, "ok"
        return False, 10, "stalled"

    monkeypatch.setattr(BlindWorldGraph, "choose_next_goal", _fail_choose)
    monkeypatch.setattr(mr_runner, "navigate_in_room", _nav_hub_ok_else_fail)

    report = run_blind_maprando(
        rom_path,
        start_state_path=state_path,
        max_steps=12,
        max_retries=10,
        auto_backtrack=True,
        max_backtracks=5,
        backtrack_failure_streak=3,
    )
    # Exactly 1 backtrack (from Flyway back to Landing Site -> Moat); after Moat also fails,
    # Landing Site has no untried branches left so it does NOT loop infinitely!
    assert report.execution_summary["backtracks_performed"] == 1
    assert report.execution_summary["backtrack_events"][0]["reason"] == "repeated_failures"
    assert report.final_room_id == 0x95FF
    assert report.stopped_reason in ("no_progress_stalled", "no_reachable_goals", "max_steps_reached")


def test_auto_backtrack_on_critical_energy_rewinds_to_healthier_checkpoint(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from super_metroid.maprando.world import GoalStep

    rom_path = tmp_path / "seed.sfc"
    rom_path.write_bytes(b"CRIT_E_ROM")
    state_path = tmp_path / "start.state"
    env_cls = _make_two_branch_hub_env(rom_path)
    live_env = env_cls()
    state_path.write_bytes(live_env.get_state())
    monkeypatch.setattr(mr_runner.common, "make_maprando_env", lambda p, **kw: live_env)

    def _crit_choose(self: BlindWorldGraph, room_id: int, node_id: int, *a: Any, **kw: Any) -> Any:
        if room_id == 0x91F8:
            if not self.is_edge_banned(0x91F8, 5, 2):
                return mr_runner.ExplorationPlan(
                    goal_kind="door", target_room=0x91F8, target_node=2,
                    steps=(
                        GoalStep(room_id=0x91F8, from_node=5, to_node=2, kind="intra_door"),
                        GoalStep(room_id=0x91F8, from_node=2, to_node=2, kind="cross_door"),
                    ),
                    cost=1.0, reason="damaging_branch", can_return=True,
                )
            if not self.is_edge_banned(0x91F8, 5, 4):
                return mr_runner.ExplorationPlan(
                    goal_kind="door", target_room=0x91F8, target_node=4,
                    steps=(
                        GoalStep(room_id=0x91F8, from_node=5, to_node=4, kind="intra_door"),
                        GoalStep(room_id=0x91F8, from_node=4, to_node=4, kind="cross_door"),
                    ),
                    cost=2.0, reason="safe_branch", can_return=True,
                )
            return None
        if room_id == 0x9879:
            return mr_runner.ExplorationPlan(
                goal_kind="door", target_room=0x9879, target_node=2,
                steps=(GoalStep(room_id=0x9879, from_node=1, to_node=2, kind="intra_door"),),
                cost=1.0, reason="unsafe_trap_step", can_return=False,
            )
        return None

    def _crit_nav(session: Any, target_px: tuple[int, int], **kw: Any) -> tuple[bool, int, str]:
        act = np.zeros(12, dtype=np.uint8)
        # Entering n2 uses action[8] (drops HP to 15 in Flyway!); entering n4 keeps 99 HP in Moat!
        act[8 if target_px[0] < 500 else 7] = 1
        session.step(act, "crit_nav")
        return True, 1, "ok"

    monkeypatch.setattr(BlindWorldGraph, "choose_next_goal", _crit_choose)
    monkeypatch.setattr(mr_runner, "navigate_in_room", _crit_nav)

    report = run_blind_maprando(
        rom_path, start_state_path=state_path, max_steps=3, auto_backtrack=True, critical_energy_floor=25,
    )
    assert report.execution_summary["backtracks_performed"] == 1
    assert report.execution_summary["backtrack_events"][0]["reason"] == "critical_energy"
    assert report.execution_summary["backtrack_events"][0]["energy_before"] == 15
    assert report.execution_summary["backtrack_events"][0]["energy_restored"] == 99
    assert report.final_room_id == 0x95FF
    assert report.final_inventory["energy"] == 99


def test_live_mode_never_backtracks(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from super_metroid.maprando.world import GoalStep

    rom_path = tmp_path / "seed.sfc"
    rom_path.write_bytes(b"LIVE_NO_BT_ROM")
    state_path = tmp_path / "start.state"
    env_cls = _make_two_branch_hub_env(rom_path)
    live_env = env_cls()
    state_path.write_bytes(live_env.get_state())
    monkeypatch.setattr(mr_runner.common, "make_maprando_env", lambda p, **kw: live_env)

    def _live_choose(self: BlindWorldGraph, room_id: int, node_id: int, *a: Any, **kw: Any) -> Any:
        if room_id == 0x91F8 and not self.is_edge_banned(0x91F8, 5, 2):
            return mr_runner.ExplorationPlan(
                goal_kind="door", target_room=0x91F8, target_node=2,
                steps=(
                    GoalStep(room_id=0x91F8, from_node=5, to_node=2, kind="intra_door"),
                    GoalStep(room_id=0x91F8, from_node=2, to_node=2, kind="cross_door"),
                ),
                cost=1.0, reason="dead_end_live", can_return=True,
            )
        return None

    def _live_nav(session: Any, target_px: tuple[int, int], **kw: Any) -> tuple[bool, int, str]:
        act = np.zeros(12, dtype=np.uint8)
        act[6] = 1
        session.step(act, "live_nav")
        return True, 1, "ok"

    monkeypatch.setattr(BlindWorldGraph, "choose_next_goal", _live_choose)
    monkeypatch.setattr(mr_runner, "navigate_in_room", _live_nav)

    report = run_blind_maprando(
        rom_path, start_state_path=state_path, max_steps=3, live_mode=True, auto_backtrack=True,
    )
    assert report.live_mode is True
    assert report.execution_summary["backtracks_performed"] == 0
    assert report.final_room_id == 0x9879
    assert report.stopped_reason == "no_reachable_goals"


# ---------------------------------------------------------------------------
# Stream Plan Step 2: Bank-guided repair search in navigate_in_room
# ---------------------------------------------------------------------------


def test_bank_guided_repair_clears_before_cold_search_and_restores_on_miss(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from super_metroid.maprando.solution_bank import BankAttempt, SolutionBank

    wram = _make_wram_room(room_id=0x91F8, width=32, height=16, samus_x=80, samus_y=128, health=99)
    for x in range(32):
        _set_clip_tile(wram, 32, x, 10, 0x8)  # flat floor
    bank = SolutionBank(tmp_path / "b.sqlite")
    cold_leg = pathfind.GuideLeg(
        guide=((80, 128), (400, 128)),
        ascending=False, needs_morph=False, needs_bomb=False, needs_shoot=False,
        needs_power_bomb=False, needs_super=False,
        goal_x=(376, 424), goal_y=(104, 152),
    )
    monkeypatch.setattr(mr_runner, "_plan_guide_legs", lambda *a, **kw: [cold_leg])
    monkeypatch.setattr(mr_runner.skills, "prepare_room_approach", lambda *a, **kw: ("", 0))
    monkeypatch.setattr(
        mr_runner.reactive_nav,
        "run_reactive_nav",
        lambda *a, **kw: SimpleNamespace(
            reached=False, reason="stalled", frames=10, last_in_room_px=None,
            best_snapshot=None, start_dist_tiles=20.0, best_dist_tiles=20.0,
            actions=np.zeros((0, 12), dtype=np.uint8), best_actions_prefix_len=0,
        ),
    )

    prefix_actions = tuple(np.zeros(12, dtype=np.uint8) for _ in range(24))
    donor_guide = ((180, 128), (260, 112), (340, 120), (400, 128))

    def _fake_try_bank(*a: Any, **kw: Any) -> BankAttempt:
        return BankAttempt(
            ok=False, donors=1, trials=4, simulated_frames=120, wall_s=0.05,
            best_prefix_actions=prefix_actions,
            best_donor_guide_px=donor_guide,
            best_prefix_progress=0.45,
            best_donor_row_id=7,
        )

    monkeypatch.setattr(mr_runner, "try_bank", _fake_try_bank)

    # Case 1: Bank-guided repair succeeds BEFORE cold search runs!
    t1_guides: list[tuple[tuple[int, int], ...]] = []

    def _repair_succeeds(session: Any, legs_arg: Any, **kw: Any) -> tuple[bool, int, str, bool]:
        t1_guides.append(tuple(legs_arg[0].guide))
        for _ in range(5):
            session.step(np.zeros(12, dtype=np.uint8), "repair_beam")
        return True, 5, "ok", True

    monkeypatch.setattr(mr_runner, "_execute_legs_tier1", _repair_succeeds)
    env1 = _FakeEnv(wram.copy())
    sess1 = mr_runner.MapRandoSession(env1)
    sess1.frames = []
    meta1: dict[str, Any] = {}
    ok1, frames1, detail1 = navigate_in_room(
        sess1, (400, 128), goal_kind="door", bank=bank, nav_meta=meta1,
    )
    assert ok1 is True and detail1 == "ok"
    assert frames1 == 29  # 24 prefix + 5 repair beam
    assert meta1["tier"] == "bank:prefix+beam"
    assert meta1["bank"]["repair"] == "ok"
    assert len(t1_guides) == 1  # Cold search was NEVER called!
    # Repair leg guide must include donor polyline points (260, 112) & (340, 120).
    assert (260, 112) in t1_guides[0] and (340, 120) in t1_guides[0]

    # Case 2: Bank-guided repair misses -> cleanly restores session and falls through to cold search!
    t1_calls: list[dict[str, Any]] = []

    def _repair_miss_then_cold_ok(session: Any, legs_arg: Any, **kw: Any) -> tuple[bool, int, str, bool]:
        call_i = len(t1_calls)
        t1_calls.append({"frame_at_entry": session.frame, "guide": tuple(legs_arg[0].guide)})
        if call_i == 0:
            # Repair attempt mutates HP and steps frames, then misses.
            _put_u16(session.env.wram, ram.ADDR_HEALTH, 12)
            session.step(np.zeros(12, dtype=np.uint8), "repair_miss")
            return False, 1, "leg_0_no_hit", False
        # Cold search must see cleanly restored state (frame 0, health 99)!
        assert session.frame == 0
        assert int(session.state.health) == 99
        for _ in range(8):
            session.step(np.zeros(12, dtype=np.uint8), "cold_beam")
        return True, 8, "ok", True

    monkeypatch.setattr(mr_runner, "_execute_legs_tier1", _repair_miss_then_cold_ok)
    env2 = _FakeEnv(wram.copy())
    sess2 = mr_runner.MapRandoSession(env2)
    sess2.frames = []
    meta2: dict[str, Any] = {}
    ok2, frames2, detail2 = navigate_in_room(
        sess2, (400, 128), goal_kind="door", bank=bank, nav_meta=meta2,
    )
    assert ok2 is True and detail2 == "ok"
    assert frames2 == 8
    assert len(t1_calls) == 2
    assert t1_calls[0]["frame_at_entry"] == 24  # Prefix was replayed before repair search
    assert t1_calls[1]["frame_at_entry"] == 0   # Cleanly restored before cold search!
    assert meta2["bank"]["repair"] == "leg_0_no_hit"
    assert len(sess2.frames) == 8
    bank.close()


def test_build_leg_spec_watches_bomb_counter_without_flat_footing_penalty() -> None:
    """Flat bomb legs watch active bomb counter (0x0CD2) and avoid climbing miss penalties."""
    wram = _make_wram_room(room_id=0x91F8, width=32, height=16, samus_x=64, samus_y=128)
    env = _FakeEnv(wram)
    cd = ram.read_room_clipdata(env)
    caps = pathfind.InventoryCaps(morph=True, bombs=True)
    flat_bomb_leg = pathfind.GuideLeg(
        guide=((64, 128), (192, 128)),
        ascending=False, needs_morph=True, needs_bomb=True, needs_shoot=False,
        needs_power_bomb=False, needs_super=False, goal_x=(168, 216), goal_y=(104, 152),
    )
    spec = mr_runner._build_leg_spec(
        env, cd, caps, flat_bomb_leg,
        start_room_id=0x91F8, target_px=(192, 128), is_final=True, goal_kind="region",
        item_plm_slot=None, item_name=None, lock_color=None, width=160, max_frames=300,
        tube=64.0, rom_path=None, jobs=1,
    )
    assert (mr_runner.skills.ADDR_BOMB_COUNTER, 1) in spec.watch
    assert spec.miss_cost == 0.0
    assert spec.footing_quota == 0.0


def test_auto_backtrack_escapes_low_hp_farm_failure_loop_to_healthier_checkpoint(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Repeated failed farm attempts at critical HP rewind past low-HP checkpoints to a healthy one."""
    from super_metroid.maprando.world import GoalStep

    rom_path = tmp_path / "seed.sfc"
    rom_path.write_bytes(b"LOW_HP_FARM_ROM")
    state_path = tmp_path / "start.state"
    env_cls = _make_two_branch_hub_env(rom_path)
    live_env = env_cls()
    state_path.write_bytes(live_env.get_state())
    monkeypatch.setattr(mr_runner.common, "make_maprando_env", lambda p, **kw: live_env)

    # Hub (E=99) enters Flyway at E=15 (action A). Inside Flyway, planner tries farming
    # (which is a recovery plan!) twice and both fail -> must rewind all the way back to
    # Hub at E=99 and take the safe Moat branch instead of rewinding to E=15!
    def _choose_farm_loop(self: BlindWorldGraph, room_id: int, node_id: int, *a: Any, **kw: Any) -> Any:
        if room_id == 0x91F8:
            if not self.is_edge_banned(0x91F8, 5, 2):
                return mr_runner.ExplorationPlan(
                    goal_kind="door", target_room=0x91F8, target_node=2,
                    steps=(
                        GoalStep(room_id=0x91F8, from_node=5, to_node=2, kind="intra_door"),
                        GoalStep(room_id=0x91F8, from_node=2, to_node=2, kind="cross_door"),
                    ),
                    cost=1.0, reason="enter_low_hp_trap", can_return=True,
                )
            if not self.is_edge_banned(0x91F8, 5, 4):
                return mr_runner.ExplorationPlan(
                    goal_kind="door", target_room=0x91F8, target_node=4,
                    steps=(
                        GoalStep(room_id=0x91F8, from_node=5, to_node=4, kind="intra_door"),
                        GoalStep(room_id=0x91F8, from_node=4, to_node=4, kind="cross_door"),
                    ),
                    cost=2.0, reason="safe_moat_branch", can_return=True,
                )
            return None
        if room_id == 0x9879:
            return mr_runner.ExplorationPlan(
                goal_kind="farm", target_room=0x9879, target_node=1,
                steps=(GoalStep(room_id=0x9879, from_node=node_id, to_node=1, kind="farm", node_sub_type="Energy"),),
                cost=1.0, reason="guided farm Energy in Flyway", can_return=True,
            )
        return None

    def _nav_low_hp(session: Any, target_px: tuple[int, int], **kw: Any) -> tuple[bool, int, str]:
        act = np.zeros(12, dtype=np.uint8)
        act[8 if target_px[0] < 500 else 7] = 1  # A -> Flyway at E=15; RIGHT -> Moat at E=99
        session.step(act, "hub_move")
        return True, 1, "ok"

    monkeypatch.setattr(BlindWorldGraph, "choose_next_goal", _choose_farm_loop)
    monkeypatch.setattr(mr_runner, "navigate_in_room", _nav_low_hp)
    monkeypatch.setattr(mr_runner.skills, "farm_kill", lambda *a, **kw: (False, 5, "no_resource_gained"))

    report = run_blind_maprando(
        rom_path,
        start_state_path=state_path,
        max_steps=6,
        max_retries=5,
        auto_backtrack=True,
        max_backtracks=5,
        critical_energy_floor=25,
    )
    assert report.execution_summary["backtracks_performed"] >= 1
    ev = report.execution_summary["backtrack_events"][0]
    assert ev["reason"] == "critical_energy"
    assert ev["energy_before"] == 15
    assert ev["energy_restored"] == 99
    assert report.final_room_id == 0x95FF


def test_auto_backtrack_persists_downstream_dead_end_bans_across_hub_rewind(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Exhausted edges in a dead-end room remain banned in cand_world after rewinding to a hub."""
    from super_metroid.maprando.world import GoalStep

    rom_path = tmp_path / "seed.sfc"
    rom_path.write_bytes(b"DOWNSTREAM_BAN_ROM")
    state_path = tmp_path / "start.state"
    env_cls = _make_two_branch_hub_env(rom_path)
    live_env = env_cls()
    state_path.write_bytes(live_env.get_state())
    monkeypatch.setattr(mr_runner.common, "make_maprando_env", lambda p, **kw: live_env)

    seen_flyway_banned_at_hub: list[bool] = []

    def _choose_downstream(self: BlindWorldGraph, room_id: int, node_id: int, *a: Any, **kw: Any) -> Any:
        if room_id == 0x91F8:
            seen_flyway_banned_at_hub.append(self.failed_attempts.get((0x9879, 1, 2), 0) >= 2)
            if not self.is_edge_banned(0x91F8, 5, 2):
                return mr_runner.ExplorationPlan(
                    goal_kind="door", target_room=0x91F8, target_node=2,
                    steps=(
                        GoalStep(room_id=0x91F8, from_node=5, to_node=2, kind="intra_door"),
                        GoalStep(room_id=0x91F8, from_node=2, to_node=2, kind="cross_door"),
                    ),
                    cost=1.0, reason="enter_flyway", can_return=True,
                )
            if not self.is_edge_banned(0x91F8, 5, 4):
                return mr_runner.ExplorationPlan(
                    goal_kind="door", target_room=0x91F8, target_node=4,
                    steps=(
                        GoalStep(room_id=0x91F8, from_node=5, to_node=4, kind="intra_door"),
                        GoalStep(room_id=0x91F8, from_node=4, to_node=4, kind="cross_door"),
                    ),
                    cost=2.0, reason="enter_moat", can_return=True,
                )
            return None
        if room_id == 0x9879 and self.failed_attempts.get((0x9879, 1, 2), 0) < 2:
            return mr_runner.ExplorationPlan(
                goal_kind="door", target_room=0x9879, target_node=2,
                steps=(GoalStep(room_id=0x9879, from_node=1, to_node=2, kind="intra_door"),),
                cost=1.0, reason="dead_end_edge", can_return=True,
            )
        return None

    def _nav_downstream(session: Any, target_px: tuple[int, int], **kw: Any) -> tuple[bool, int, str]:
        if int(session.state.room_id) == 0x91F8:
            act = np.zeros(12, dtype=np.uint8)
            act[6 if target_px[0] < 500 else 7] = 1
            session.step(act, "hub_move")
            return True, 1, "ok"
        return False, 5, "stalled"

    monkeypatch.setattr(BlindWorldGraph, "choose_next_goal", _choose_downstream)
    monkeypatch.setattr(mr_runner, "navigate_in_room", _nav_downstream)

    report = run_blind_maprando(
        rom_path,
        start_state_path=state_path,
        max_steps=8,
        max_retries=2,
        auto_backtrack=True,
        max_backtracks=5,
        backtrack_failure_streak=5,
    )
    assert report.execution_summary["backtracks_performed"] == 1
    ev = report.execution_summary["backtrack_events"][0]
    assert ev["reason"] == "no_reachable_goals"
    assert [0x9879, 1, 2] in ev["banned_edges"]
    assert any(seen_flyway_banned_at_hub)
    assert report.final_room_id == 0x95FF


def test_auto_backtrack_persists_failed_farm_spots_across_rewinds(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Failed farm spots are persisted in cand_world.failed_farms so rewinds skip dead farms."""
    from super_metroid.maprando.world import GoalStep

    rom_path = tmp_path / "seed.sfc"
    rom_path.write_bytes(b"FARM_BAN_ROM")
    state_path = tmp_path / "start.state"
    env_cls = _make_two_branch_hub_env(rom_path)
    live_env = env_cls()
    state_path.write_bytes(live_env.get_state())
    monkeypatch.setattr(mr_runner.common, "make_maprando_env", lambda p, **kw: live_env)

    seen_farm_banned: list[bool] = []

    def _choose_farm_dead(self: BlindWorldGraph, room_id: int, node_id: int, *a: Any, **kw: Any) -> Any:
        if room_id == 0x91F8:
            seen_farm_banned.append(self.farm_failures(0x9879, 4) >= 2)
            if not self.is_edge_banned(0x91F8, 5, 2) and self.farm_failures(0x9879, 4) < 2:
                return mr_runner.ExplorationPlan(
                    goal_kind="door", target_room=0x91F8, target_node=2,
                    steps=(
                        GoalStep(room_id=0x91F8, from_node=5, to_node=2, kind="intra_door"),
                        GoalStep(room_id=0x91F8, from_node=2, to_node=2, kind="cross_door"),
                    ),
                    cost=1.0, reason="enter_bad_farm_room", can_return=True,
                )
            if not self.is_edge_banned(0x91F8, 5, 4):
                return mr_runner.ExplorationPlan(
                    goal_kind="door", target_room=0x91F8, target_node=4,
                    steps=(
                        GoalStep(room_id=0x91F8, from_node=5, to_node=4, kind="intra_door"),
                        GoalStep(room_id=0x91F8, from_node=4, to_node=4, kind="cross_door"),
                    ),
                    cost=2.0, reason="enter_good_moat", can_return=True,
                )
            return None
        if room_id == 0x9879 and self.farm_failures(0x9879, 4) < 2:
            return mr_runner.ExplorationPlan(
                goal_kind="farm", target_room=0x9879, target_node=4,
                steps=(GoalStep(room_id=0x9879, from_node=node_id, to_node=4, kind="farm", node_sub_type="PowerBomb"),),
                cost=1.0, reason="bad_pb_farm", can_return=True,
            )
        return None

    def _nav_farm_dead(session: Any, target_px: tuple[int, int], **kw: Any) -> tuple[bool, int, str]:
        act = np.zeros(12, dtype=np.uint8)
        act[6 if target_px[0] < 500 else 7] = 1
        session.step(act, "hub_move")
        return True, 1, "ok"

    monkeypatch.setattr(BlindWorldGraph, "choose_next_goal", _choose_farm_dead)
    monkeypatch.setattr(mr_runner, "navigate_in_room", _nav_farm_dead)
    monkeypatch.setattr(mr_runner.skills, "farm_kill", lambda *a, **kw: (False, 4, "no_resource_gained"))

    report = run_blind_maprando(
        rom_path,
        start_state_path=state_path,
        max_steps=8,
        max_retries=2,
        auto_backtrack=True,
        max_backtracks=5,
        backtrack_failure_streak=5,
    )
    assert report.execution_summary["backtracks_performed"] == 1
    assert any(seen_farm_banned)
    assert report.final_room_id == 0x95FF


def test_same_room_door_perception_and_spring_ball_morph_poses() -> None:
    from super_metroid.routes.controller_common import MORPH_POSES, is_morph

    for pose in range(0x79, 0x81):
        assert pose in MORPH_POSES
        assert is_morph(pose)

    logic = RoomLogicIndex.load_default()
    # Green Brinstar Main Shaft (0x9AD9): n7 (0x8CEE) at (248,1928) <-> n9 (0x8D06) at (264,1928).
    room_model = logic.by_snes_room_id(0x9AD9)
    assert room_model is not None
    doors = {7: (248, 1928), 9: (264, 1928), 8: (8, 2696), 10: (520, 2952)}

    # Exited n7 (0x8CEE), physically landed at (297, 1927) right next to n9 (264, 1928).
    assert mr_runner._match_samus_node(
        0x9AD9, room_model, samus_px=(297, 1927), width_blocks=64, height_blocks=192,
        door_positions_px=doors, door_def_ptr=0x8CEE, previous_room=None,
        previous_door_ptr=None, logic=logic,
    ) == 9
    assert mr_runner._match_samus_node(
        0x9AD9, room_model, samus_px=(297, 1927), width_blocks=64, height_blocks=192,
        door_positions_px=doors, door_def_ptr=0x8CEE, previous_room=0x9AD9,
        previous_door_ptr=0x8C3A, logic=logic,
    ) == 9

    # Exited n9 (0x8D06), physically landed at (216, 1931) right next to n7 (248, 1928).
    assert mr_runner._match_samus_node(
        0x9AD9, room_model, samus_px=(216, 1931), width_blocks=64, height_blocks=192,
        door_positions_px=doors, door_def_ptr=0x8D06, previous_room=None,
        previous_door_ptr=None, logic=logic,
    ) == 7
    assert mr_runner._match_samus_node(
        0x9AD9, room_model, samus_px=(216, 1931), width_blocks=64, height_blocks=192,
        door_positions_px=doors, door_def_ptr=0x8D06, previous_room=0x9AD9,
        previous_door_ptr=0x8CEE, logic=logic,
    ) == 7


def test_same_room_door_transition_accepted_by_runner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from super_metroid.maprando.world import GoalStep

    rom_path = tmp_path / "seed.sfc"
    rom_path.write_bytes(b"\x00" * 16)
    state_path = tmp_path / "start.state"

    def _gbms_wram(sx: int, sy: int, dptr: int) -> bytearray:
        wram = _make_wram_room(
            room_id=0x9AD9, width=48, height=192, samus_x=sx, samus_y=sy, door_def_ptr=dptr
        )
        # Put 0x9 door tiles with distinct door BTS indices at n8, n7, n9, n10
        for d_idx, (bx, by) in enumerate(((0, 168), (15, 120), (16, 120), (32, 184))):
            for dy in range(4):
                _set_clip_tile(wram, 48, bx, by - 2 + dy, 0x9, bts=d_idx)
        return wram

    w_start = _gbms_wram(41, 2695, 0x8C3A)  # at n8
    w_arrived = _gbms_wram(297, 1927, 0x8CEE)  # crossed n7 -> arrived at n9 in SAME room 0x9AD9

    class _SameRoomEnv:
        def __init__(self) -> None:
            self.wram = bytearray(w_start)
            self.em = self

        def get_ram(self) -> np.ndarray:
            return np.frombuffer(self.wram, dtype=np.uint8)

        def get_state(self) -> bytes:
            return bytes(self.wram)

        def set_state(self, data: bytes) -> None:
            self.wram = bytearray(data)

        def reset(self) -> tuple[None, dict[str, Any]]:
            return None, {}

        def step(self, action: Any) -> tuple[None, float, bool, bool, dict[str, Any]]:
            return None, 0.0, False, False, {}

        def close(self) -> None:
            pass

    live_env = _SameRoomEnv()
    state_path.write_bytes(live_env.get_state())
    monkeypatch.setattr(mr_runner.common, "make_maprando_env", lambda p, **kw: live_env)

    calls = {"n": 0}

    def _choose_same_room(self: BlindWorldGraph, room_id: int, node_id: int, *a: Any, **kw: Any) -> Any:
        calls["n"] += 1
        if calls["n"] == 1:
            assert room_id == 0x9AD9 and node_id == 8
            return mr_runner.ExplorationPlan(
                goal_kind="door", target_room=0x9AD9, target_node=7,
                steps=(
                    GoalStep(room_id=0x9AD9, from_node=8, to_node=7, kind="intra_door"),
                    GoalStep(room_id=0x9AD9, from_node=7, to_node=7, kind="cross_door"),
                ),
                cost=1.0, reason="cross_same_room_n7", can_return=True,
            )
        return None

    def _nav_same_room(session: Any, target_px: tuple[int, int], **kw: Any) -> tuple[bool, int, str]:
        nav_meta = kw.get("nav_meta")
        if isinstance(nav_meta, dict):
            nav_meta["last_in_room_px"] = (240, 1928)
        live_env.wram = bytearray(w_arrived)
        session.sync_state()
        return True, 12, "ok"

    monkeypatch.setattr(BlindWorldGraph, "choose_next_goal", _choose_same_room)
    monkeypatch.setattr(mr_runner, "navigate_in_room", _nav_same_room)

    report = run_blind_maprando(
        rom_path, start_state_path=state_path, max_steps=4, max_retries=1,
    )
    assert len(report.steps) == 1
    assert report.steps[0].success is True
    assert report.steps[0].detail != "door_no_room_change"
    assert report.steps[0].dst_room_id == 0x9AD9
    assert report.steps[0].dst_node == 9
    assert report.final_room_id == 0x9AD9
    assert report.final_node_id == 9




