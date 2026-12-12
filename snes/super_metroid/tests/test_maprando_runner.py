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
    assert isinstance(report.to_dict(), dict)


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
    """Live ROM verification: blind multi-room discovery & Space Jump pickup on Seed 1."""
    if not fastcore.available():
        pytest.skip("fast core not built: retro_harness/fastcore/build.sh")
    root = _repo_root()
    seed1_rom = root / "roms" / "maprando" / "seed_1" / "maprando_basic_seed1.sfc"
    boot_state = root / "roms" / "maprando" / "seed_1" / "boot_landing.state"
    if not (seed1_rom.is_file() and boot_state.is_file()):
        pytest.skip("roms/maprando/seed_1 ROM or state not present")

    graph_out = tmp_path / "seed1_graph.json"
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "super_metroid.maprando",
            "--rom",
            str(seed1_rom),
            "--state",
            str(boot_state),
            "--steps",
            "4",
            "--width",
            "160",
            "--save-graph",
            str(graph_out),
            "--json",
        ],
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
