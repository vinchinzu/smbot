"""Tests for Map Rando solver infrastructure: G2 tank-as-refill, T1 farm_kill,
T3 damage model, T4 real-time gate, T5 fork/ban, T6 repro, and T8 background planner.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from super_metroid import ram
from super_metroid.maprando import __main__ as mr_cli
from super_metroid.maprando import skills as mr_skills
from super_metroid.maprando.live import (
    FPS_NOMINAL,
    LiveGuardEnv,
    REALTIME_FRAME_MS,
    StepCostTelemetry,
    build_failure_diagnostic,
    summarize_execution_costs,
)
from super_metroid.maprando.logic import InventorySnapshot, RoomLogicIndex
from super_metroid.maprando.planner_worker import (
    BackgroundPlanner,
    PlanLookupKey,
    PlannerSnapshot,
    clip_digest,
    compute_ready_plans,
    energy_band,
)
from super_metroid.maprando.spoiler_guide import SpoilerGuide
from super_metroid.maprando.tape import RouteTape
from super_metroid.maprando.world import (
    BlindWorldGraph,
    EdgeExecutionStat,
    ExecutionStats,
    ROOM_LANDING_SITE,
    SHIP_NODE_ID,
    parse_edge_spec,
)


@pytest.fixture(scope="module")
def logic() -> RoomLogicIndex:
    return RoomLogicIndex.load_default()


# ---------------------------------------------------------------------------
# G2: Tank as refill & small local-room detour
# ---------------------------------------------------------------------------


def test_tank_as_refill_competes_with_refill_station_by_route_cost(logic: RoomLogicIndex) -> None:
    # Landing Site (Ship n5) <-> Flyway (0x9879) <-> Big Pink (0x9D19, ETank at n11).
    # At Big Pink n10 with 20/99 E (critical), ETank at n11 is in the SAME room while
    # Ship is 2 rooms away -> must pick Big Pink n11 ETank as refill, not walk to Ship!
    door_links = {
        (ROOM_LANDING_SITE, 2): (0x9879, 1),
        (0x9879, 1): (ROOM_LANDING_SITE, 2),
        (0x9879, 2): (0x9D19, 8),
        (0x9D19, 8): (0x9879, 2),
    }
    guide = SpoilerGuide(
        logic,
        door_links=door_links,
        one_way_links=frozenset(),
        door_locks={},
        item_locations={(0x9D19, 11): "ETank", (0x9D19, 10): "Nothing"},
        item_spheres={(0x9D19, 11): 3},
        objectives=("f_DefeatedKraid",),
        escape_rooms=(),
        refills={(ROOM_LANDING_SITE, SHIP_NODE_ID): "ship"},
    )
    world = BlindWorldGraph(logic)
    guide.seed_world(world)
    world.observe_item_collected(0x9D19, 10, "Super")
    inv_crit = InventorySnapshot(
        items=frozenset({"Morph", "Bombs", "SpaceJump", "Gravity", "Varia", "Missile", "Super"}),
        flags=frozenset({"f_TourianOpen"}),
        energy=20,
        max_energy=99,
        missiles=10,
        max_missiles=10,
        supers=5,
        max_supers=5,
    )
    plan = guide.choose_next_goal(world, 0x9D19, 10, inv_crit)
    assert plan is not None
    assert plan.goal_kind == "item"
    assert (plan.target_room, plan.target_node) == (0x9D19, 11)
    assert "tank-refill" in plan.reason

    # Same scenario in BlindWorldGraph: known ETank in seen_items beats distant Ship at critical HP.
    blind_world = BlindWorldGraph(logic)
    blind_world.door_links.update(door_links)
    blind_world.visited_rooms.update({ROOM_LANDING_SITE, 0x9879, 0x9D19})
    blind_world.known_refills[(ROOM_LANDING_SITE, SHIP_NODE_ID)] = "ship"
    blind_world.seen_items[(0x9D19, 11)] = "ETank"
    blind_plan = blind_world.choose_next_goal(0x9D19, 10, inv_crit)
    assert blind_plan is not None
    assert (blind_plan.target_room, blind_plan.target_node) == (0x9D19, 11)


def test_local_detour_takes_big_pink_etank_at_63e(logic: RoomLogicIndex) -> None:
    # Mirrors Seed 4 step 101: at Big Pink n10 with 63/199 E, a tier-1 core item (Charge)
    # sits in another room, while a 0-ammo ETank sits at Big Pink n11 in the SAME room.
    door_links = {
        (ROOM_LANDING_SITE, 2): (0x9D19, 8),
        (0x9D19, 8): (ROOM_LANDING_SITE, 2),
        (ROOM_LANDING_SITE, 4): (0x9E9F, 3),
        (0x9E9F, 3): (ROOM_LANDING_SITE, 4),
    }
    guide = SpoilerGuide(
        logic,
        door_links=door_links,
        one_way_links=frozenset(),
        door_locks={},
        item_locations={(0x9D19, 11): "ETank", (0x9E9F, 4): "Charge"},
        item_spheres={(0x9D19, 11): 5, (0x9E9F, 4): 2},
        objectives=("f_DefeatedKraid",),
        escape_rooms=(),
        refills={(ROOM_LANDING_SITE, SHIP_NODE_ID): "ship"},
    )
    world = BlindWorldGraph(logic)
    guide.seed_world(world)
    world.observe_item_collected(0x9D19, 10, "Super")
    inv = InventorySnapshot(
        items=frozenset({"Morph", "SpaceJump", "Gravity", "Varia", "Missile", "Super", "PowerBomb", "ETank"}),
        flags=frozenset({"f_TourianOpen"}),
        energy=63,
        max_energy=199,
        missiles=5,
        max_missiles=5,
        supers=4,
        max_supers=5,
        power_bombs=2,
        max_power_bombs=5,
    )
    plan = guide.choose_next_goal(world, 0x9D19, 10, inv)
    assert plan is not None
    assert plan.goal_kind == "item"
    assert (plan.target_room, plan.target_node) == (0x9D19, 11)
    assert "local-detour" in plan.reason


# ---------------------------------------------------------------------------
# T3: Damage model in ExecutionStats & planner
# ---------------------------------------------------------------------------


def test_execution_stats_damage_model_pooling_and_dynamic_refill(logic: RoomLogicIndex) -> None:
    st1 = ExecutionStats.from_steps(
        [
            {
                "room_id": 0xA011,
                "from_node": 3,
                "to_node": 4,
                "action_kind": "intra_door",
                "success": True,
                "energy_before": 99,
                "energy_after": 59,  # loss 40
            },
            {
                "room_id": 0xA011,
                "from_node": 3,
                "to_node": 4,
                "action_kind": "intra_door",
                "success": True,
                "energy_before": 99,
                "energy_after": 39,  # loss 60
            },
            # Refill and ETank collection must NOT pollute damage samples.
            {
                "room_id": 0x91F8,
                "from_node": 1,
                "to_node": 5,
                "action_kind": "intra_refill",
                "success": True,
                "energy_before": 30,
                "energy_after": 99,
            },
            {
                "room_id": 0x9D19,
                "from_node": 10,
                "to_node": 11,
                "action_kind": "intra_item",
                "success": True,
                "item_collected": "ETank",
                "energy_before": 63,
                "energy_after": 199,
            },
        ]
    )
    st2 = ExecutionStats()
    st2.record_step(0xA011, 3, 4, success=True, energy_loss=20)
    st1.merge(st2)

    edge = st1.edges[(0xA011, 3, 4)]
    assert isinstance(edge, EdgeExecutionStat)
    assert edge.energy_losses == [40, 60, 20]
    assert pytest.approx(edge.mean_energy_loss, abs=1e-6) == 40.0
    assert edge.high_energy_loss(0.80) >= 50.0
    assert st1.edge_high_damage(0xA011, 3, 4) >= 52
    # Refill room should have zero damage samples.
    assert st1.rooms[0x91F8].energy_losses == []
    assert st1.rooms[0x9D19].energy_losses == []

    # Round-trip serialization preserves energy losses.
    reloaded = ExecutionStats.from_dict(st1.to_dict())
    assert reloaded.edges[(0xA011, 3, 4)].energy_losses == [40, 60, 20]

    # Dynamic refill threshold rises above 40 E when observed damage is ~52 E.
    dyn = reloaded.recommended_refill_threshold(40, current_room=0xA011, max_energy=199)
    assert dyn >= 70
    # Empty stats stays at base 40 E.
    assert ExecutionStats().recommended_refill_threshold(40, current_room=0xA011, max_energy=199) == 40

    # Planner avoids a high-damage room when a safe alternate path exists.
    r_dmg = 0x9879  # Flyway
    r_s1 = 0x990D   # Terminator
    r_s2 = 0x95FF   # Moat
    r_dst = 0x9E9F  # Morph Ball Room
    door_links = {
        (ROOM_LANDING_SITE, 2): (r_dmg, 1),
        (r_dmg, 1): (ROOM_LANDING_SITE, 2),
        (r_dmg, 2): (r_dst, 3),
        (r_dst, 3): (r_dmg, 2),
        (ROOM_LANDING_SITE, 4): (r_s1, 1),
        (r_s1, 1): (ROOM_LANDING_SITE, 4),
        (r_s1, 2): (r_s2, 1),
        (r_s2, 1): (r_s1, 2),
        (r_s2, 2): (r_dst, 2),
        (r_dst, 2): (r_s2, 2),
    }
    guide = SpoilerGuide(
        logic,
        door_links=door_links,
        one_way_links=frozenset(),
        door_locks={},
        item_locations={(r_dst, 4): "Charge"},
        item_spheres={(r_dst, 4): 1},
        objectives=("f_DefeatedKraid",),
        escape_rooms=(),
        refills={(ROOM_LANDING_SITE, SHIP_NODE_ID): "ship"},
    )
    world = BlindWorldGraph(logic)
    guide.seed_world(world)
    world.observe_item_collected(0x9D19, 10, "Super")
    inv = InventorySnapshot(
        items=frozenset({"Morph", "Bombs", "SpaceJump", "Gravity", "Varia"}),
        flags=frozenset({"f_TourianOpen"}),
        energy=70,
        max_energy=99,
    )
    dmg_stats = ExecutionStats()
    for _ in range(4):
        dmg_stats.record_step(r_dmg, 1, 2, success=True, energy_loss=80)
    plan = guide.choose_next_goal(world, ROOM_LANDING_SITE, SHIP_NODE_ID, inv, execution_stats=dmg_stats)
    assert plan is not None
    # At 70 E, Flyway costs 80 E -> safety check blocks Flyway and takes Terminator->Moat!
    assert all(st.room_id != r_dmg for st in plan.steps)


# ---------------------------------------------------------------------------
# T1: farmCycleDrops logic, planned farm goal, and farm_kill skill
# ---------------------------------------------------------------------------


def test_logic_loads_farm_cycle_drops_and_plans_pb_farm(logic: RoomLogicIndex) -> None:
    # Green Brinstar Fireflea Room (0x9C5E) has a Fireflea PB farm at n1.
    inv = InventorySnapshot(
        items=frozenset({"Morph", "Bombs", "SpaceJump", "Gravity", "Varia", "PowerBomb"}),
        flags=frozenset({"f_TourianOpen", "h_ZebesIsAwake"}),
        energy=199,
        max_energy=199,
        power_bombs=0,
        max_power_bombs=5,
    )
    spots = logic.farm_spots_in_room(0x9C5E, 1, inv, resource="PowerBomb")
    assert spots, "Expected PowerBomb farmCycleDrops in Green Brinstar Fireflea Room"
    assert spots[0].expected_yield > 0.0

    # Planned farm goal: when out of Power Bombs (0/5) and Ship is not connected,
    # SpoilerGuide routes to the PB farm room with goal_kind='farm'.
    r_farm = 0x9C5E
    door_links = {
        (0x9879, 2): (r_farm, 1),
        (r_farm, 1): (0x9879, 2),
    }
    guide = SpoilerGuide(
        logic,
        door_links=door_links,
        one_way_links=frozenset(),
        door_locks={},
        item_locations={},
        item_spheres={},
        objectives=("f_DefeatedKraid",),
        escape_rooms=(),
        refills={},
    )
    world = BlindWorldGraph(logic)
    guide.seed_world(world)
    world.observe_item_collected(0x9D19, 10, "Super")
    plan = guide.choose_next_goal(
        world, 0x9879, 1, inv, require_safe_return=False, need_ammo_refill=True
    )
    assert plan is not None
    assert plan.goal_kind == "farm"
    assert plan.target_room == r_farm
    assert plan.steps[-1].kind == "farm"
    assert plan.steps[-1].node_sub_type == "PowerBomb"


def test_farm_kill_fires_beam_and_collects_drop_live(monkeypatch: pytest.MonkeyPatch) -> None:
    # Fake session where firing X kills an enemy on shot 2, spawns a PB drop,
    # and walking right collects +1 PB with zero state restores.
    wram = np.zeros(0x20000, dtype=np.uint8)

    def _put16(addr: int, val: int) -> None:
        wram[addr] = val & 0xFF
        wram[addr + 1] = (val >> 8) & 0xFF

    _put16(ram.ADDR_GAME_STATE, ram.GS_ORDINARY)
    _put16(ram.ADDR_ROOM_ID, 0x9C5E)
    _put16(ram.ADDR_HEALTH, 99)
    _put16(ram.ADDR_MAX_HEALTH, 99)
    _put16(ram.ADDR_SAMUS_X, 100)
    _put16(ram.ADDR_SAMUS_Y, 120)
    _put16(ram.ADDR_MAX_POWER_BOMBS, 5)
    _put16(ram.ADDR_POWER_BOMBS, 0)

    state_box = {"enemy_hp": 20, "drop_live": False, "shots_fired": 0, "samus_x": 100}

    class _FakeSession:
        def __init__(self) -> None:
            self.frame = 0
            self.env = SimpleNamespace(
                em=SimpleNamespace(get_state=lambda: bytes(wram), set_state=lambda _b: None),
                data=SimpleNamespace(update_ram=lambda: None, memory=SimpleNamespace(blocks={ram.SNES_WRAM_BANK: wram})),
                get_ram=lambda: wram[:0x2000],
                rom_path="/tmp/fake.sfc",
            )
            self.state = ram.parse_env_state(self.env, frame=0)

        def sync_state(self) -> Any:
            self.state = ram.parse_env_state(self.env, frame=self.frame)
            return self.state

        def step(self, action: np.ndarray, _reason: str = "") -> Any:
            self.frame += 1
            # SNES X button is index 9 in retro_harness.controls; check via buttons("X")
            if int(action[9]) == 1 and state_box["enemy_hp"] > 0:
                state_box["shots_fired"] += 1
                state_box["enemy_hp"] = max(0, state_box["enemy_hp"] - 10)
                if state_box["enemy_hp"] == 0:
                    state_box["drop_live"] = True
            # Move right when RIGHT (index 7) pressed.
            if int(action[7]) == 1:
                state_box["samus_x"] += 8
                _put16(ram.ADDR_SAMUS_X, state_box["samus_x"])
            if state_box["drop_live"] and abs(state_box["samus_x"] - 140) <= 12:
                state_box["drop_live"] = False
                _put16(ram.ADDR_POWER_BOMBS, 1)
            self.state = ram.parse_env_state(self.env, frame=self.frame)
            return self.state

    monkeypatch.setattr(
        mr_skills,
        "enemies_from_ram",
        lambda _buf: [SimpleNamespace(enemy_id=0xD000, x=140, y=120, hp=state_box["enemy_hp"])] if state_box["enemy_hp"] > 0 else [],
    )
    monkeypatch.setattr(
        mr_skills.beam,
        "live_drops",
        lambda _buf: [(3, 140, 120)] if state_box["drop_live"] else [],
    )

    sess = _FakeSession()
    ok, used, detail = mr_skills.farm_kill(
        sess, resource="PowerBomb", target_gain=1, live_mode=True, max_cycles=1
    )
    assert ok is True
    assert used > 0
    assert state_box["shots_fired"] >= 2
    assert sess.state.power_bombs == 1
    assert "PowerBomb+1" in detail


# ---------------------------------------------------------------------------
# T5 (--fork-step / --ban-edge) & T6 (repro & enriched FailureDiagnostic)
# ---------------------------------------------------------------------------


def test_parse_edge_spec_and_persistent_ban_edge(logic: RoomLogicIndex) -> None:
    assert parse_edge_spec("0x9D19:10:8") == (0x9D19, 10, 8)
    assert parse_edge_spec("0x9D19:n10->n8") == (0x9D19, 10, 8)
    assert parse_edge_spec("0x9D19:n10:n8") == (0x9D19, 10, 8)
    with pytest.raises(ValueError):
        parse_edge_spec("bad_spec")

    world = BlindWorldGraph(logic)
    world.ban_edge(0x9D19, 10, 8, max_retries=3)
    assert world.is_edge_banned(0x9D19, 10, 8)
    # Survives inventory gain reset and serialization round-trip.
    world.reset_failures_on_inventory_gain()
    assert world.is_edge_banned(0x9D19, 10, 8)
    assert world.failed_attempts[(0x9D19, 10, 8)] >= 3
    reloaded = BlindWorldGraph.from_dict(world.to_dict(), logic)
    assert reloaded.is_edge_banned(0x9D19, 10, 8)


def test_tape_find_boundary_fork_and_extract_step_repro(tmp_path: Path) -> None:
    rom = tmp_path / "seed.sfc"
    rom.write_bytes(b"FAKE_ROM_BYTES")
    tape_path = tmp_path / "run.npz"

    class _DummyEnv:
        def __init__(self) -> None:
            self.n = 0
            self.em = self

        def reset(self) -> None:
            self.n = 0

        def step(self, _act: np.ndarray) -> None:
            self.n += 1

        def get_ram(self) -> np.ndarray:
            arr = np.zeros(64, dtype=np.uint8)
            arr[0] = self.n & 0xFF
            return arr

        def get_state(self) -> bytes:
            return bytes([self.n & 0xFF]) * 32

    env = _DummyEnv()
    tape = RouteTape(tape_path, rom)
    act = np.zeros(12, dtype=np.uint8)
    # Boundary 0 (step_count 0): boot
    for _ in range(3):
        env.step(act)
        tape.append(act)
    tape.save(
        env,
        {"world": {}, "location": [0x91F8, 0, 5], "steps": [], "total_frames": 3, "items": [], "bosses": []},
        save_fork_checkpoint=True,
    )
    # Boundary 1 (step_count 1): step 1 ok
    for _ in range(4):
        env.step(act)
        tape.append(act)
    step1 = {"step_index": 1, "room_id": 0x91F8, "room_name": "Landing Site", "from_node": 5, "to_node": 2, "action_kind": "intra_door", "success": True, "detail": "ok"}
    tape.save(
        env,
        {"world": {}, "location": [0x91F8, 0, 2], "steps": [step1], "total_frames": 7, "items": [], "bosses": []},
        save_fork_checkpoint=True,
    )
    # Boundary 2 (step_count 2): step 2 failed
    for _ in range(2):
        env.step(act)
        tape.append(act)
    step2 = {"step_index": 2, "room_id": 0x9879, "room_name": "Flyway", "from_node": 1, "to_node": 2, "action_kind": "intra_door", "success": False, "detail": "stalled"}
    tape.save(
        env,
        {"world": {}, "location": [0x9879, 0, 1], "steps": [step1, step2], "total_frames": 9, "items": [], "bosses": []},
        save_fork_checkpoint=True,
    )

    loaded = RouteTape(tape_path, rom)
    loaded.load()
    assert loaded.find_boundary_for_step(1) == 1
    assert loaded.find_last_failed_step_index() == 2

    # Extract repro for last failed step (-1 -> step 2, entry boundary 1 -> frame 7).
    repro_dir = tmp_path / "repro"
    info = loaded.extract_step_repro(_DummyEnv(), -1, repro_dir, rom_path=rom)
    assert info["step_index"] == 2
    assert info["entry_boundary"] == 1
    assert info["entry_frame"] == 7
    assert Path(info["state_path"]).read_bytes() == bytes([7]) * 32
    assert "--steps 1" in info["command"]
    assert Path(info["repro_json"]).is_file()

    # CLI --fork-step with --steps 0 forks cleanly without starting the emulator.
    fork_out = tmp_path / "forked.npz"
    rc = mr_cli.main(["--rom", str(rom), "--resume", str(tape_path), "--fork-step", "1", "--fork-out", str(fork_out), "--steps", "0"])
    assert rc == 0
    forked = RouteTape(fork_out, rom)
    forked.load()
    assert len(forked.frames) == 7
    assert len(forked.boundaries) == 2

    # FailureDiagnostic carries seed, frame, and tape_boundary.
    diag = build_failure_diagnostic(
        room_id=0x9879, room_name="Flyway", from_node=1, to_node=2,
        inventory={}, energy=50, intended_strat="Base", attempted_controller="reactive",
        detail="stalled", seed="maprando_basic_seed4", frame=1234, tape_boundary=12,
    )
    assert diag.seed == "maprando_basic_seed4"
    assert diag.frame == 1234
    assert diag.tape_boundary == 12


# ---------------------------------------------------------------------------
# T4: Real-time 60 Hz pacer, stall histogram, and strict live_compliant gate
# ---------------------------------------------------------------------------


def test_realtime_pacer_histogram_and_strict_live_compliant() -> None:
    class _RawEnv:
        def step(self, _a: np.ndarray) -> None:
            return None

    now = [0.0]
    sleeps: list[float] = []

    def _clock() -> float:
        return now[0]

    def _sleep(sec: float) -> None:
        sleeps.append(sec)
        now[0] += sec

    guard = LiveGuardEnv(_RawEnv(), clock=_clock, sleep=_sleep, pace_realtime=True)
    act = np.zeros(12, dtype=np.uint8)

    # Frame 1: 0ms work inside step() -> sleeps full 1/60 s, no drop.
    now[0] = 0.002
    guard.step(act)
    assert guard.dropped_realtime_frames == 0
    assert len(sleeps) == 1
    assert pytest.approx(sleeps[0], abs=1e-4) == (1.0 / FPS_NOMINAL)

    # Frame 2: 4ms work after due_ts -> sleeps ~12.67ms, no drop.
    now[0] += 0.004
    guard.step(act)
    assert guard.dropped_realtime_frames == 0
    assert pytest.approx(sleeps[1], abs=1e-4) == (1.0 / FPS_NOMINAL) - 0.004
    assert guard.stall_histogram["le_8ms"] == 2

    # Frame 3: 30ms stall (> 16.67ms) -> dropped frame, no sleep, recorded in 16_67_to_50ms!
    now[0] += 0.030
    guard.step(act)
    assert guard.dropped_realtime_frames == 1
    assert guard.stall_histogram["16_67_to_50ms"] == 1
    rep = guard.realtime_report()
    assert rep["pace_realtime"] is True
    assert rep["dropped_realtime_frames"] == 1
    assert rep["max_frame_stall_ms"] >= 29.9

    # Strict live_compliant: even 16x average speed FAILS if max_frame_stall_ms > 16.67 ms!
    stalled_live = [
        StepCostTelemetry(controller_wall_s=0.1, committed_frames=100, max_frame_stall_ms=250.0),
    ]
    summary = summarize_execution_costs(stalled_live, live_mode=True)
    assert summary["realtime_ratio"] > 10.0
    assert summary["stalled_steps"] == 1
    assert summary["step_stall_histogram"]["gt_200ms"] == 1
    assert summary["live_compliant"] is False

    # True 60 Hz paced run (~1.0x realtime, 0 drops, max stall 10 ms) PASSES live_compliant!
    clean_paced = [
        StepCostTelemetry(controller_wall_s=1.01, committed_frames=60, max_frame_stall_ms=10.0),
    ]
    ok_summary = summarize_execution_costs(clean_paced, live_mode=True)
    assert ok_summary["max_frame_stall_ms"] <= REALTIME_FRAME_MS
    assert ok_summary["live_compliant"] is True


# ---------------------------------------------------------------------------
# T8: Background planner worker process, speculative arrival table & nav field
# ---------------------------------------------------------------------------


def test_background_planner_speculative_table_and_worker_process(logic: RoomLogicIndex) -> None:
    assert energy_band(20, 99) == "critical"
    assert energy_band(35, 99, low_threshold=40) == "low"
    assert energy_band(60, 99, low_threshold=40) == "mid"
    assert energy_band(99, 99, low_threshold=40) == "high"

    # Build a 2-room world: Landing Site (0x91F8) <-> Flyway (0x9879) <-> Morph Ball Room (0x9E9F).
    world = BlindWorldGraph(logic)
    world.observe_room(ROOM_LANDING_SITE, SHIP_NODE_ID)
    world.observe_transition(ROOM_LANDING_SITE, 2, 0x9879, 1, bidirectional=True)
    world.observe_room(0x9879, 1)
    world.observe_transition(0x9879, 2, 0x9E9F, 3, bidirectional=True)
    world.observe_room(0x9E9F, 3)

    inv = InventorySnapshot(
        items=frozenset({"Morph", "Bombs", "SpaceJump", "Gravity", "Varia"}),
        flags=frozenset({"f_TourianOpen"}),
        energy=99,
        max_energy=99,
    )
    active = world.choose_next_goal(ROOM_LANDING_SITE, SHIP_NODE_ID, inv)
    assert active is not None

    # Pure function unit check: computes ready plans for arrival at Flyway n1 + low energy.
    snap = PlannerSnapshot(
        version=1,
        current_room=ROOM_LANDING_SITE,
        current_node=SHIP_NODE_ID,
        inv=inv,
        world_dict=world.to_dict(),
        active_plan=active,
        speculative=True,
    )
    table = compute_ready_plans(logic, None, snap)
    assert table.scenarios_computed >= 2
    arr_key = PlanLookupKey.from_state(0x9879, 1, inv)
    assert arr_key in table.plans

    # Fallback continuation walks along last_plan suffix when next edge is still legal.
    cont = BackgroundPlanner.fallback_next_step(active, 0x9879, 1, world)
    assert cont is not None
    assert cont.steps[0].room_id == 0x9879

    # Real spawned multiprocessing worker: warms up, serves non-blocking lookup hit,
    # validates clip_digest on prebuilt nav field, and shuts down cleanly.
    with BackgroundPlanner() as bp:
        assert bp.warmup_ms >= 0.0
        ver = bp.submit(
            current_room=ROOM_LANDING_SITE,
            current_node=SHIP_NODE_ID,
            inv=inv,
            world_dict=world.to_dict(),
            active_plan=active,
            speculative=True,
        )
        assert bp.wait_for_version(ver, timeout_s=15.0) is True
        hit, ready_plan = bp.lookup(0x9879, 1, inv)
        assert hit is True
        assert ready_plan is not None
        assert bp.stats_dict()["hits"] == 1
        assert bp.stats_dict()["hit_rate"] == 1.0

        # Clip digest invalidates mismatched clipdata.
        clip_a = np.full((16, 16), 0x8, dtype=np.uint8)
        clip_a[2:14, 2:14] = 0x0
        clip_b = clip_a.copy()
        clip_b[10, 10] = 0x8
        assert clip_digest(clip_a) != clip_digest(clip_b)


# ---------------------------------------------------------------------------
# G4: Multi-resource Pareto Dijkstra (PB preservation + refill/pickup transitions)
# ---------------------------------------------------------------------------


def test_g4_pareto_keeps_pb_preserving_route_over_cheaper_pb_route(logic: RoomLogicIndex) -> None:
    # Route A (short, 1 yellow door spending 1 PB): Landing Site n2 -> Morph Ball Room n3
    # Route B (longer, 0 PB): Landing Site n4 -> Flyway (0x9879) -> Terminator (0x990D) -> Morph Ball Room n2
    # With only 1/1 PB and a yellow door on the return edge, Route A leaves 0 PB (unsafe return),
    # whereas G4 keeps the non-dominated 0-PB Route B label and safely collects Charge!
    r_mid1 = 0x9879  # Flyway
    r_mid2 = 0x990D  # Terminator
    r_dst = 0x9E9F   # Morph Ball Room
    door_links = {
        (ROOM_LANDING_SITE, 2): (r_dst, 3),
        (r_dst, 3): (ROOM_LANDING_SITE, 2),
        (ROOM_LANDING_SITE, 4): (r_mid1, 1),
        (r_mid1, 1): (ROOM_LANDING_SITE, 4),
        (r_mid1, 2): (r_mid2, 1),
        (r_mid2, 1): (r_mid1, 2),
        (r_mid2, 2): (r_dst, 2),
    }
    # Short route uses a yellow door; long route is all blue, while return from r_dst n2 -> r_mid2 is one-way
    # so returning MUST cross the yellow door at r_dst n3 (1 PB).
    guide = SpoilerGuide(
        logic,
        door_links=door_links,
        one_way_links=frozenset({(r_mid2, 2)}),
        door_locks={(ROOM_LANDING_SITE, 2): "yellow", (r_dst, 3): "yellow"},
        item_locations={(r_dst, 4): "Charge", (r_dst, 5): "Nothing", (r_mid2, 3): "Nothing"},
        item_spheres={(r_dst, 4): 1},
        objectives=("f_DefeatedKraid",),
        escape_rooms=(),
        refills={(ROOM_LANDING_SITE, SHIP_NODE_ID): "ship"},
    )
    world = BlindWorldGraph(logic)
    guide.seed_world(world)
    inv = InventorySnapshot(
        items=frozenset({"Morph", "Bombs", "SpaceJump", "Gravity", "Varia", "PowerBomb"}),
        flags=frozenset({"f_TourianOpen"}),
        energy=199,
        max_energy=199,
        power_bombs=1,
        max_power_bombs=1,
    )
    plan = guide.choose_next_goal(world, ROOM_LANDING_SITE, SHIP_NODE_ID, inv, require_safe_return=True)
    assert plan is not None
    assert plan.goal_kind == "item"
    assert (plan.target_room, plan.target_node) == (r_dst, 4)
    # Must take the longer 0-PB forward route (via Flyway) to keep the 1 PB for the yellow return!
    assert any(st.room_id == r_mid1 for st in plan.steps)


def test_g4_refill_then_cross_high_damage_room(logic: RoomLogicIndex) -> None:
    # Samus starts at Flyway n1 at 35/99 E. Landing Site Ship is adjacent behind her;
    # Morph Ball Room (Charge) sits ahead past a 60-damage Flyway crossing.
    # G4 plans "walk to Ship -> refill to 99 E -> cross Flyway -> collect Charge" in one search!
    r_dmg = 0x9879  # Flyway
    r_dst = 0x9E9F  # Morph Ball Room
    door_links = {
        (ROOM_LANDING_SITE, 2): (r_dmg, 1),
        (r_dmg, 1): (ROOM_LANDING_SITE, 2),
        (r_dmg, 2): (r_dst, 3),
        (r_dst, 3): (r_dmg, 2),
    }
    guide = SpoilerGuide(
        logic,
        door_links=door_links,
        one_way_links=frozenset(),
        door_locks={},
        item_locations={(r_dst, 4): "Charge", (r_dst, 5): "Nothing"},
        item_spheres={(r_dst, 4): 1},
        objectives=("f_DefeatedKraid",),
        escape_rooms=(),
        refills={(ROOM_LANDING_SITE, SHIP_NODE_ID): "ship"},
    )
    world = BlindWorldGraph(logic)
    guide.seed_world(world)
    inv = InventorySnapshot(
        items=frozenset({"Morph", "Bombs", "SpaceJump", "Gravity", "Varia"}),
        flags=frozenset({"f_TourianOpen"}),
        energy=35,
        max_energy=99,
    )
    dmg_stats = ExecutionStats()
    for _ in range(4):
        dmg_stats.record_step(r_dmg, 1, 2, success=True, energy_loss=60)
    # With low_energy_threshold=20 (so standalone refill is NOT forced at 35 E),
    # only G4 refill-then-cross can reach Charge safely across the 60-dmg edge.
    plan = guide.choose_next_goal(
        world, r_dmg, 1, inv, low_energy_threshold=20, execution_stats=dmg_stats
    )
    assert plan is not None
    assert any(st.kind == "intra_refill" and st.room_id == ROOM_LANDING_SITE for st in plan.steps)


def test_low_yield_super_farm_loses_to_ship_refill(logic: RoomLogicIndex) -> None:
    # Main Street n3 has Skultera Farm (Single Skultera, Super yield=0.0196, cyc=0).
    # When supers=0 and Ship is a few hops away, yield-aware overhead must pick Ship
    # refill instead of grinding a 2% drop rate Skultera.
    r_main = 0xCFC9   # Main Street
    r_mid = 0x9879    # Flyway
    door_links = {
        (ROOM_LANDING_SITE, 2): (r_mid, 1),
        (r_mid, 1): (ROOM_LANDING_SITE, 2),
        (r_mid, 2): (r_main, 3),
        (r_main, 3): (r_mid, 2),
    }
    guide = SpoilerGuide(
        logic,
        door_links=door_links,
        one_way_links=frozenset(),
        door_locks={},
        item_locations={},
        item_spheres={},
        objectives=("f_DefeatedKraid",),
        escape_rooms=(),
        refills={(ROOM_LANDING_SITE, SHIP_NODE_ID): "ship"},
    )
    world = BlindWorldGraph(logic)
    guide.seed_world(world)
    inv = InventorySnapshot(
        items=frozenset({"Gravity", "Super"}),
        flags=frozenset({"f_TourianOpen"}),
        energy=99,
        max_energy=99,
        supers=0,
        max_supers=5,
    )
    plan = guide.choose_next_goal(
        world, r_main, 3, inv, require_safe_return=True, need_ammo_refill=True
    )
    assert plan is not None
    assert plan.goal_kind == "utility"
    assert (plan.target_room, plan.target_node) == (ROOM_LANDING_SITE, SHIP_NODE_ID)


def test_reactive_super_door_cooldown_prevents_double_spend() -> None:
    from super_metroid.maprando import reactive_nav
    from super_metroid.rooms.pathfind import InventoryCaps

    ov = reactive_nav._OverlayState(initial_pbs=0)
    caps = InventoryCaps()
    base_state = SimpleNamespace(
        game_state=ram.GS_ORDINARY,
        door_transition=0,
        samus_x=100,
        samus_y=120,
        facing=ram.FACING_RIGHT,
        vertical_direction=0,
        velocity_x=0,
        momentum_x=0,
        velocity_y=0,
        movement_type=0,
        pose=1,
        selected_item=reactive_nav._WEAPON_SUPER,
        missiles=0,
        super_missiles=2,
        power_bombs=0,
        equipped_items=0,
        timer_type=0,
    )
    # Frame 0: facing red door 40px away with 2 Supers -> fires 1 Super.
    act0 = reactive_nav._apply_overlays(
        np.zeros(reactive_nav.N_BUTTONS, dtype=np.int8),
        base_state,
        caps,
        dir_x=1.0,
        dir_y=0.0,
        target_px=(140, 120),
        goal_kind="door",
        lock_color="red",
        is_elevator=False,
        elevator_dir=None,
        upcoming_req=0,
        step_idx=0,
        ov=ov,
    )
    assert int(act0[reactive_nav.BTN["X"]]) == 1

    # Frame 1..30: Super count dropped 2 -> 1; must NOT fire a 2nd Super while 1st opens door.
    after_shot = SimpleNamespace(**{**base_state.__dict__, "super_missiles": 1})
    for step_idx in range(1, 31):
        act = reactive_nav._apply_overlays(
            np.zeros(reactive_nav.N_BUTTONS, dtype=np.int8),
            after_shot,
            caps,
            dir_x=1.0,
            dir_y=0.0,
            target_px=(130, 120),
            goal_kind="door",
            lock_color="red",
            is_elevator=False,
            elevator_dir=None,
            upcoming_req=0,
            step_idx=step_idx,
            ov=ov,
        )
        assert int(act[reactive_nav.BTN["X"]]) == 0, f"Unexpected 2nd Super shot at frame {step_idx}"


def test_eval_and_ammo_monotonicity_across_multiple_enemy_kills(logic: RoomLogicIndex) -> None:
    # Lower Norfair Fireflea Room (0xB6EE) n2->n3 'Kill Enemies' has two Fune enemyKill
    # clauses in one AND list. Having MORE Supers (1 Super + 5 PB) must never make n3
    # unreachable compared to having 0 Supers + 5 PB (which uses 2 PB).
    inv_s0 = InventorySnapshot(
        items=frozenset({"Gravity", "Morph", "PowerBomb", "Super"}),
        flags=frozenset(),
        energy=99,
        max_energy=99,
        supers=0,
        max_supers=5,
        power_bombs=5,
        max_power_bombs=5,
    )
    inv_s1 = InventorySnapshot(
        items=frozenset({"Gravity", "Morph", "PowerBomb", "Super"}),
        flags=frozenset(),
        energy=99,
        max_energy=99,
        supers=1,
        max_supers=5,
        power_bombs=5,
        max_power_bombs=5,
    )
    r0 = logic.reachable_in_room(0xB6EE, 2, inv_s0)
    r1 = logic.reachable_in_room(0xB6EE, 2, inv_s1)
    assert 3 in r0.reachable_nodes
    assert 3 in r1.reachable_nodes


def test_farm_failure_does_not_block_cross_door_and_ship_beats_low_yield_pb_farm(
    logic: RoomLogicIndex,
) -> None:
    # Butterfly Room (0xD5EC) has Zoa Farm (yield ~0.12) at n1 & n2.
    # 1. Failing a farm twice at n1/n2 must NOT ban crossing door n1 or n2!
    # 2. When E=31/99 and PB=0/5 and Ship is reachable, Ship beats 12% Zoa Farm.
    r_bf = 0xD5EC  # Butterfly Room
    r_mid = 0x9879  # Flyway
    door_links = {
        (ROOM_LANDING_SITE, 2): (r_mid, 1),
        (r_mid, 1): (ROOM_LANDING_SITE, 2),
        (r_mid, 2): (r_bf, 1),
        (r_bf, 1): (r_mid, 2),
    }
    guide = SpoilerGuide(
        logic,
        door_links=door_links,
        one_way_links=frozenset(),
        door_locks={},
        item_locations={},
        item_spheres={},
        objectives=("f_DefeatedKraid",),
        escape_rooms=(),
        refills={(ROOM_LANDING_SITE, SHIP_NODE_ID): "ship"},
    )
    world = BlindWorldGraph(logic)
    guide.seed_world(world)
    world.observe_farm_failure(r_bf, 1)
    world.observe_farm_failure(r_bf, 1)
    world.observe_farm_failure(r_bf, 2)
    world.observe_farm_failure(r_bf, 2)
    assert world.farm_failures(r_bf, 1) == 2
    assert world.failed_attempts.get((r_bf, 1, 1), 0) == 0
    reloaded = BlindWorldGraph.from_dict(world.to_dict(), logic)
    guide.seed_world(reloaded)
    assert reloaded.farm_failures(r_bf, 1) == 2

    inv = InventorySnapshot(
        items=frozenset({"Morph", "SpaceJump", "Gravity", "Varia", "Super", "PowerBomb"}),
        flags=frozenset({"f_TourianOpen"}),
        energy=31,
        max_energy=99,
        supers=4,
        max_supers=5,
        power_bombs=0,
        max_power_bombs=5,
    )
    plan = guide.choose_next_goal(
        reloaded, r_bf, 1, inv, max_retries=2, require_safe_return=True, need_ammo_refill=True
    )
    assert plan is not None
    assert plan.goal_kind == "utility"
    assert (plan.target_room, plan.target_node) == (ROOM_LANDING_SITE, SHIP_NODE_ID)

    # Even with zero farm failures, Ship (full HP + 5 PB) beats low-yield Zoa Farm at 31/99 E.
    fresh_world = BlindWorldGraph(logic)
    guide.seed_world(fresh_world)
    plan_fresh = guide.choose_next_goal(
        fresh_world, r_bf, 1, inv, max_retries=2, require_safe_return=True, need_ammo_refill=True
    )
    assert plan_fresh is not None
    assert plan_fresh.goal_kind == "utility"
    assert (plan_fresh.target_room, plan_fresh.target_node) == (ROOM_LANDING_SITE, SHIP_NODE_ID)


def test_spoiler_guide_keeps_same_room_cross_room_door_links(logic: RoomLogicIndex) -> None:
    # Green Brinstar Main Shaft (mr room_id=44, snes 0x9AD9) has an internal door link n7 <-> n9
    # tagged "Base (Cross Room)" in spoiler.json. SpoilerGuide.from_dict must preserve it while
    # still ignoring normal intra-room logic links.
    raw = {
        "game_data": {
            "vertices": [
                {"room_id": 44, "node_id": 7, "obstacle_mask": 0, "actions": []},
                {"room_id": 44, "node_id": 9, "obstacle_mask": 0, "actions": []},
                {"room_id": 44, "node_id": 1, "obstacle_mask": 0, "actions": []},
            ],
            "links": [
                {"from_vertex_id": 0, "to_vertex_id": 1, "strat_id": None, "strat_name": "Base (Cross Room)"},
                {"from_vertex_id": 1, "to_vertex_id": 0, "strat_id": None, "strat_name": "Base (Cross Room)"},
                {"from_vertex_id": 2, "to_vertex_id": 0, "strat_id": 1, "strat_name": "Base"},
            ],
        },
        "summary": [],
        "details": [],
        "all_items": [],
        "objectives": ["f_DefeatedKraid"],
        "escape": {},
    }
    guide = SpoilerGuide.from_dict(raw, logic)
    assert guide.door_links.get((0x9AD9, 7)) == (0x9AD9, 9)
    assert guide.door_links.get((0x9AD9, 9)) == (0x9AD9, 7)
    assert (0x9AD9, 1) not in guide.door_links


def test_background_planner_nav_field_roundtrip_and_boot_warmup(logic: RoomLogicIndex) -> None:
    clip = np.full((16, 16), 0x8, dtype=np.uint8)
    clip[2:14, 2:14] = 0x0
    bts = np.zeros((16, 16), dtype=np.uint8)
    caps_a = {"morph": False, "space_jump": False}
    caps_b = {"morph": True, "space_jump": True}

    with BackgroundPlanner() as bp:
        digest = bp.submit_nav_field(
            room_id=0x91F8,
            target_px=(120, 120),
            clip=clip,
            bts=bts,
            caps_kwargs=caps_a,
            goal_kind="door",
            allow_spikes=False,
            water_y_px=None,
        )
        assert digest == clip_digest(clip, bts)
        # Poll until worker delivers the real LiveNavField.
        nf = None
        for _ in range(100):
            nf = bp.lookup_nav_field(
                0x91F8,
                (120, 120),
                clip,
                bts=bts,
                goal_kind="door",
                allow_spikes=False,
                water_y_px=None,
                caps_kwargs=caps_a,
            )
            if nf is not None:
                break
            import time as _t
            _t.sleep(0.02)
        assert nf is not None
        assert nf.width == 16 and nf.height == 16
        # Mismatched caps or modified clip/bts must miss!
        assert (
            bp.lookup_nav_field(
                0x91F8, (120, 120), clip, bts=bts, goal_kind="door", caps_kwargs=caps_b
            )
            is None
        )
        clip_mod = clip.copy()
        clip_mod[5, 5] = 0x8
        assert (
            bp.lookup_nav_field(
                0x91F8, (120, 120), clip_mod, bts=bts, goal_kind="door", caps_kwargs=caps_a
            )
            is None
        )


def test_mother_brain_room_left_escape_door_reachable_after_defeat(logic: RoomLogicIndex) -> None:
    # Seed 9: after defeating Mother Brain (0xDD58), Left Blast Door n1 must be reachable
    # from Right Door n2 so escape routing can exit through n1 instead of backtracking n2.
    inv_post_mb = InventorySnapshot(
        items=frozenset({"Morph", "SpaceJump", "Gravity", "Varia"}),
        flags=frozenset({"f_DefeatedMotherBrain"}),
        energy=299,
        max_energy=299,
    )
    reach = logic.reachable_in_room(0xDD58, 2, inv_post_mb)
    assert 1 in reach.reachable_nodes


# ---------------------------------------------------------------------------
# Stream Plan Steps 2 & 4: RouteTape truncation, CLI backtrack flags, and
# bank-guided donor prefix / guide extraction
# ---------------------------------------------------------------------------


def test_tape_truncate_to_boundary_in_place_and_replay_fidelity(tmp_path: Path) -> None:
    rom = tmp_path / "seed.sfc"
    rom.write_bytes(b"TRUNC_TEST_ROM")
    tape_path = tmp_path / "run.npz"

    class _DetEnv:
        def __init__(self) -> None:
            self.n = 0
            self.acc = 0

        def reset(self) -> None:
            self.n = 0
            self.acc = 0

        def step(self, act: np.ndarray) -> None:
            self.n += 1
            self.acc = (self.acc + int(act[0]) * 7 + int(act[1]) * 13 + 1) & 0xFF

        def get_ram(self) -> np.ndarray:
            arr = np.zeros(64, dtype=np.uint8)
            arr[0] = self.n & 0xFF
            arr[1] = self.acc & 0xFF
            return arr

    env = _DetEnv()
    tape = RouteTape(tape_path, rom)
    frames_alias = tape.frames  # simulates MapRandoSession.frames aliasing tape.frames

    act_a = np.zeros(12, dtype=np.uint8)
    act_a[0] = 1
    act_b = np.zeros(12, dtype=np.uint8)
    act_b[1] = 1

    # Boundary 0 (3 frames, step 0)
    for _ in range(3):
        env.step(act_a)
        tape.append(act_a)
    tape.save(
        env,
        {"world": {"k": 0}, "location": [0x91F8, 0, 5], "steps": [], "total_frames": 3, "items": [], "bosses": []},
        save_fork_checkpoint=True,
    )
    snap0_n, snap0_acc = env.n, env.acc

    # Boundary 1 (dead-end branch, +4 frames, step 1)
    for _ in range(4):
        env.step(act_a)
        tape.append(act_a)
    s_dead = {"step_index": 1, "room_id": 0x9879, "success": True}
    tape.save(
        env,
        {"world": {"k": 1}, "location": [0x9879, 0, 1], "steps": [s_dead], "total_frames": 7, "items": [], "bosses": []},
        save_fork_checkpoint=True,
    )
    assert len(tape.frames) == 7 and len(tape.boundaries) == 2 and len(tape.step_checkpoints) == 2

    # Truncate in-place back to boundary 0
    restored = tape.truncate_to_boundary(0)
    assert tape.frames is frames_alias
    assert len(tape.frames) == 3
    assert len(tape.boundaries) == 1
    assert len(tape.step_checkpoints) == 1
    assert restored["steps"] == []
    assert restored["world"] == {"k": 0}

    # Continue along alternate branch from boundary 0
    env.n, env.acc = snap0_n, snap0_acc
    for _ in range(5):
        env.step(act_b)
        tape.append(act_b)
    s_good = {"step_index": 1, "room_id": 0x95FF, "success": True}
    tape.save(
        env,
        {"world": {"k": 2}, "location": [0x95FF, 0, 2], "steps": [s_good], "total_frames": 8, "items": [], "bosses": []},
        save_fork_checkpoint=True,
    )

    # Fresh reload & power-on replay must pass with 100% matching RAM digests!
    reloaded = RouteTape(tape_path, rom)
    reloaded.load()
    assert len(reloaded.frames) == 8
    assert len(reloaded.boundaries) == 2
    assert len(reloaded.step_checkpoints) == 2
    assert reloaded.checkpoint["steps"] == [s_good]
    reloaded.replay(_DetEnv())


def test_cli_auto_backtrack_flags_and_live_guard(tmp_path: Path) -> None:
    rom = tmp_path / "seed.sfc"
    parser = mr_cli.build_parser()
    ns_default = parser.parse_args(["--rom", str(rom)])
    assert ns_default.auto_backtrack is None
    assert ns_default.max_backtracks == 12

    ns_off = parser.parse_args(["--rom", str(rom), "--no-auto-backtrack", "--max-backtracks", "4"])
    assert ns_off.auto_backtrack is False
    assert ns_off.max_backtracks == 4

    # --live with explicit --auto-backtrack is rejected.
    with pytest.raises(SystemExit):
        mr_cli.main(["--rom", str(rom), "--live", "--auto-backtrack"])


def test_sample_donor_guide_and_try_bank_exposes_best_prefix_and_guide(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from super_metroid.maprando import solution_bank as sb

    # 1. sample_donor_guide decimates in-room trace points and appends target_px.
    trace = np.zeros((101, 6), dtype=np.int32)
    for i in range(101):
        trace[i] = (100 + i * 4, 200 - (i // 2), 9, 2, 0, 1 if i < 95 else 0)
    guide = sb.sample_donor_guide(trace, start_idx=30, target_px=(520, 140), step_px=32.0)
    assert len(guide) >= 3
    assert guide[0] == (100 + 30 * 4, 200 - 15)
    assert guide[-1] == (520, 140)

    # 2. try_bank miss with an on-track prefix exposes best_prefix_actions + best_donor_guide_px
    # while leaving the session cleanly restored to its exact starting state.
    wram = np.zeros(0x20000, dtype=np.uint8)

    def _put16(addr: int, val: int) -> None:
        wram[addr] = val & 0xFF
        wram[addr + 1] = (val >> 8) & 0xFF

    _put16(ram.ADDR_GAME_STATE, ram.GS_ORDINARY)
    _put16(ram.ADDR_ROOM_ID, 0x91F8)
    _put16(ram.ADDR_HEALTH, 99)
    _put16(ram.ADDR_MAX_HEALTH, 99)
    _put16(ram.ADDR_SAMUS_X, 100)
    _put16(ram.ADDR_SAMUS_Y, 200)
    _put16(ram.ADDR_SAMUS_POSE, 9)

    class _BankStubEnv:
        def __init__(self) -> None:
            self.wram = wram.copy()
            self.em = self
            self.step_i = 0
            self.data = SimpleNamespace(
                update_ram=lambda: None,
                memory=SimpleNamespace(blocks={ram.SNES_WRAM_BANK: self.wram}),
            )

        def get_ram(self) -> np.ndarray:
            return self.wram[:0x2000]

        def get_state(self) -> bytes:
            return bytes(self.wram) + self.step_i.to_bytes(4, "little")

        def set_state(self, blob: bytes) -> None:
            self.wram[:] = np.frombuffer(blob[:-4], dtype=np.uint8)
            self.step_i = int.from_bytes(blob[-4:], "little")

        def step(self, _act: np.ndarray) -> None:
            self.step_i += 1
            # Track donor closely for first 52 frames, then drift far away so replay fails.
            if self.step_i <= 52:
                x = 100 + self.step_i * 4
                y = 200 - (self.step_i // 2)
            else:
                x = 100 + self.step_i * 4 + 300
                y = 500
            self.wram[ram.ADDR_SAMUS_X] = x & 0xFF
            self.wram[ram.ADDR_SAMUS_X + 1] = (x >> 8) & 0xFF
            self.wram[ram.ADDR_SAMUS_Y] = y & 0xFF
            self.wram[ram.ADDR_SAMUS_Y + 1] = (y >> 8) & 0xFF

    env = _BankStubEnv()
    sess = SimpleNamespace(
        env=env,
        frame=0,
        frames=[],
        state=ram.parse_env_state(env, frame=0),
    )

    def _sync() -> Any:
        sess.state = ram.parse_env_state(env, frame=sess.frame)
        return sess.state

    def _step(act: np.ndarray, _reason: str = "") -> Any:
        env.step(act)
        sess.frames.append(np.array(act, dtype=np.uint8, copy=True))
        sess.frame += 1
        return _sync()

    sess.sync_state = _sync
    sess.step = _step

    bank = sb.SolutionBank(tmp_path / "bank.sqlite")
    edge = sb.EdgeKey.of(0x91F8, "door", (520, 140))
    actions = np.zeros((100, 12), dtype=np.uint8)
    actions[:, 7] = 1  # RIGHT
    donor = sb.Solution(
        edge=edge, items=0, beams=0, actions=actions, trace=trace, exit_ptr=0x8916, tier="beam", origin="seed_a",
    )
    assert bank.add(donor)

    # Make prefix+controller fail so try_bank falls back to returning best_prefix + donor guide.
    monkeypatch.setattr(
        sb.reactive_nav,
        "run_reactive_nav",
        lambda *a, **kw: SimpleNamespace(reached=False, reason="stalled", frames=5, last_in_room_px=None),
    )

    snap_before = env.get_state()
    attempt = sb.try_bank(sess, bank, (520, 140), goal_kind="door", max_trials=4)
    assert attempt.ok is False
    assert attempt.best_prefix_progress >= 0.4
    assert len(attempt.best_prefix_actions) >= 30
    assert len(attempt.best_donor_guide_px) >= 3
    assert attempt.best_donor_guide_px[-1] == (520, 140)
    assert attempt.best_donor_row_id > 0
    # Session and emulator must be cleanly restored on miss.
    assert sess.frame == 0
    assert sess.frames == []
    assert env.get_state() == snap_before
    bank.close()





