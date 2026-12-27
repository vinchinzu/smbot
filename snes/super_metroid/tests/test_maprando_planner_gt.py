"""Offline unit tests for come_in_running gating, low-HP/heat routing, and GT fast-beam budget."""

from __future__ import annotations

import inspect
from types import SimpleNamespace
from typing import Any

import pytest

from super_metroid.maprando import combat_adapter as ca
from super_metroid.maprando.logic import (
    EXECUTABLE_LEAVE_RUNWAY_MAX_TILES,
    InventorySnapshot,
    RoomLogicIndex,
    strat_requires_come_in_running,
)
from super_metroid.maprando.spoiler_guide import SpoilerGuide
from super_metroid.maprando.world import (
    BlindWorldGraph,
    ExecutionStats,
    ROOM_LANDING_SITE,
    SHIP_NODE_ID,
)
from super_metroid.ram import GameplayPhase, SuperMetroidState


@pytest.fixture(scope="module")
def logic() -> RoomLogicIndex:
    return RoomLogicIndex.load_default()


# ---------------------------------------------------------------------------
# Target 1: come_in_running gating & stationary preference
# ---------------------------------------------------------------------------


def test_botwoon_etank_speed_runway_not_scheduled_from_stationary_room(logic: RoomLogicIndex) -> None:
    """Landing Site n2 (45-tile runway) -> Botwoon E-Tank n4 must NOT dispatch 11-tile speed Run Through."""
    r_bot = 0xD7E4  # Botwoon Energy Tank Room: n4->n1 Run Through requires 11.0 tiles + SpeedBooster
    door_links = {
        (ROOM_LANDING_SITE, 2): (r_bot, 4),
        (r_bot, 4): (ROOM_LANDING_SITE, 2),
    }
    guide = SpoilerGuide(
        logic,
        door_links=door_links,
        one_way_links=frozenset(),
        door_locks={},
        item_locations={(r_bot, 5): "Wave"},
        item_spheres={(r_bot, 5): 2},
        objectives=("f_DefeatedKraid",),
        escape_rooms=(),
        refills={(ROOM_LANDING_SITE, SHIP_NODE_ID): "ship"},
    )
    world = BlindWorldGraph(logic)
    guide.seed_world(world)

    # Seed 11/14 wall loadout: Morph + Gravity + SpeedBooster, 0 PBs, no Bombs/SpringBall/SJ.
    inv = InventorySnapshot(
        items=frozenset({"Morph", "Gravity", "SpeedBooster"}),
        flags=frozenset({"f_TourianOpen"}),
        energy=199,
        max_energy=199,
    )
    assert EXECUTABLE_LEAVE_RUNWAY_MAX_TILES < 11.0
    assert guide.choose_next_goal(world, ROOM_LANDING_SITE, 2, inv) is None
    assert guide.choose_next_goal(world, r_bot, 4, inv, entry_runway_tiles=0.0) is None

    # Short non-speed comeInRunning (The Moat n1->n3, 3.0 tiles) STILL plans from Landing Site n4!
    r_moat = 0x95FF
    moat_links = {
        (ROOM_LANDING_SITE, 4): (r_moat, 1),
        (r_moat, 1): (ROOM_LANDING_SITE, 4),
    }
    moat_guide = SpoilerGuide(
        logic,
        door_links=moat_links,
        one_way_links=frozenset(),
        door_locks={},
        item_locations={(r_moat, 3): "SpaceJump"},
        item_spheres={(r_moat, 3): 1},
        objectives=("f_DefeatedKraid",),
        escape_rooms=(),
        refills={(ROOM_LANDING_SITE, SHIP_NODE_ID): "ship"},
    )
    w_moat = BlindWorldGraph(logic)
    moat_guide.seed_world(w_moat)
    inv0 = InventorySnapshot(items=frozenset(), flags=frozenset({"f_TourianOpen"}), energy=99, max_energy=99)
    p_moat = moat_guide.choose_next_goal(w_moat, ROOM_LANDING_SITE, 4, inv0)
    assert p_moat is not None
    assert p_moat.goal_kind == "item"
    assert (p_moat.target_room, p_moat.target_node) == (r_moat, 3)


def test_incoming_and_entry_runway_blocked_on_locked_or_non_door_node(logic: RoomLogicIndex) -> None:
    """Locked destination door or non-door current node must never grant comeInRunning runway."""
    r_moat = 0x95FF
    door_links = {
        (ROOM_LANDING_SITE, 4): (r_moat, 1),
        (r_moat, 1): (ROOM_LANDING_SITE, 4),
    }
    # Destination side (r_moat, 1) is red-locked while source side (Landing Site, 4) is blue.
    guide = SpoilerGuide(
        logic,
        door_links=door_links,
        one_way_links=frozenset(),
        door_locks={(r_moat, 1): "red"},
        item_locations={(r_moat, 3): "SpaceJump"},
        item_spheres={(r_moat, 3): 1},
        objectives=("f_DefeatedKraid",),
        escape_rooms=(),
        refills={(ROOM_LANDING_SITE, SHIP_NODE_ID): "ship"},
    )
    world = BlindWorldGraph(logic)
    guide.seed_world(world)
    inv_m = InventorySnapshot(
        items=frozenset({"Missile"}),
        flags=frozenset({"f_TourianOpen"}),
        energy=99,
        max_energy=99,
        missiles=5,
        max_missiles=5,
    )
    # Neither cross-door from Landing Site n4 nor stale entry_runway_tiles at locked n1 may run through.
    assert guide.choose_next_goal(world, ROOM_LANDING_SITE, 4, inv_m) is None
    assert guide.choose_next_goal(world, r_moat, 1, inv_m, entry_runway_tiles=4.0) is None

    # Non-door node (item node n3) rejects entry_runway_tiles cleanly even if n3 is already collected
    # and we try to reach an item at another node via comeInRunning.
    r_bot = 0xD7E4
    bot_guide = SpoilerGuide(
        logic,
        door_links={(ROOM_LANDING_SITE, 2): (r_bot, 4), (r_bot, 4): (ROOM_LANDING_SITE, 2)},
        one_way_links=frozenset(),
        door_locks={},
        item_locations={(r_bot, 5): "Wave"},
        item_spheres={(r_bot, 5): 2},
        objectives=("f_DefeatedKraid",),
        escape_rooms=(),
        refills={(ROOM_LANDING_SITE, SHIP_NODE_ID): "ship"},
    )
    w_bot = BlindWorldGraph(logic)
    bot_guide.seed_world(w_bot)
    inv_bot = InventorySnapshot(
        items=frozenset({"Morph", "Gravity", "SpeedBooster"}),
        flags=frozenset({"f_TourianOpen"}),
        energy=199,
        max_energy=199,
    )
    # Junction n6 is NOT a door node, so passing stale entry_runway_tiles=20.0 must be ignored.
    assert bot_guide.choose_next_goal(w_bot, r_bot, 6, inv_bot, entry_runway_tiles=20.0) is None


def test_stationary_strat_preferred_over_come_in_running_in_logic(logic: RoomLogicIndex) -> None:
    """When stationary and comeInRunning strats both reach a target at equal cost, stationary wins."""
    rm_bot = logic.by_snes_room_id(0xD7E4)
    assert strat_requires_come_in_running(rm_bot, 4, "Run Through") == (True, True)
    rm_moat = logic.by_snes_room_id(0x95FF)
    assert strat_requires_come_in_running(rm_moat, 1, "Run Through Door") == (True, False)
    assert strat_requires_come_in_running(rm_bot, 4, "Base") == (False, False)

    # With Gravity + SpaceJump + Morph + SpringBall + SpeedBooster, n4->n5 has a stationary
    # zero-ammo route (n4->n6->n5) that should beat comeInRunning Run Through even at runway=20.
    inv_full = InventorySnapshot(
        items=frozenset({"Morph", "Gravity", "SpringBall", "SpaceJump", "SpeedBooster"}),
        energy=199,
        max_energy=199,
    )
    reach = logic.reachable_in_room(0xD7E4, 4, inv_full, entry_runway_tiles=20.0)
    assert 5 in reach.reachable_nodes
    assert reach.reachable_nodes[5].strat_names[0] != "Run Through"


# ---------------------------------------------------------------------------
# Target 2: Low-HP & suitless heated room routing
# ---------------------------------------------------------------------------


def test_suitless_low_hp_blocks_heated_room_entry_but_allows_escape(logic: RoomLogicIndex) -> None:
    """At HP<=26 without Varia, neither SpoilerGuide nor BlindWorldGraph may enter a heated room,
    while escaping out of a heated room into a cool room remains allowed."""
    r_bc = 0xA7DE  # Business Center (cool)
    r_gt = 0xB283  # Golden Torizo's Room (heated)
    door_links = {
        (ROOM_LANDING_SITE, 2): (r_bc, 1),
        (r_bc, 1): (ROOM_LANDING_SITE, 2),
        (r_bc, 6): (r_gt, 1),
        (r_gt, 1): (r_bc, 6),
    }
    guide = SpoilerGuide(
        logic,
        door_links=door_links,
        one_way_links=frozenset(),
        door_locks={},
        item_locations={(r_gt, 3): "ScrewAttack"},
        item_spheres={(r_gt, 3): 1},
        objectives=("f_DefeatedKraid",),
        escape_rooms=(),
        refills={(ROOM_LANDING_SITE, SHIP_NODE_ID): "ship"},
    )
    world = BlindWorldGraph(logic)
    guide.seed_world(world)

    # At HP=20 without Varia (even with SpaceJump so n1->n3 could otherwise exist), entering GT is blocked.
    inv_low = InventorySnapshot(
        items=frozenset({"SpaceJump", "SpeedBooster"}),
        flags=frozenset({"f_TourianOpen"}),
        energy=20,
        max_energy=99,
    )
    plan_sg = guide.choose_next_goal(world, r_bc, 6, inv_low, require_safe_return=False)
    assert plan_sg is not None
    assert plan_sg.target_room == ROOM_LANDING_SITE
    assert all(st.target_room != r_gt for st in plan_sg.steps)

    # BlindWorldGraph must also refuse to cross into known heated GT at HP=20 without Varia.
    w_blind = BlindWorldGraph(logic)
    w_blind.observe_room(ROOM_LANDING_SITE, 2)
    w_blind.observe_room(r_bc, 1)
    w_blind.observe_transition(ROOM_LANDING_SITE, 2, r_bc, 1, bidirectional=True)
    w_blind.observe_room(r_gt, 1)
    w_blind.observe_transition(r_bc, 6, r_gt, 1, bidirectional=True)
    w_blind.seen_items[(r_gt, 3)] = "ScrewAttack"
    plan_blind = w_blind.choose_next_goal(r_bc, 6, inv_low, require_safe_return=False)
    assert plan_blind is not None
    assert all(st.target_room != r_gt for st in plan_blind.steps)

    # If Samus is ALREADY trapped inside heated GT n1 at HP=8, exiting to cool Business Center -> Ship works!
    inv_8 = InventorySnapshot(
        items=frozenset({"SpeedBooster"}),
        flags=frozenset({"f_TourianOpen"}),
        energy=8,
        max_energy=99,
    )
    plan_esc = guide.choose_next_goal(world, r_gt, 1, inv_8, require_safe_return=True)
    assert plan_esc is not None
    assert plan_esc.goal_kind == "utility"
    assert plan_esc.target_room == ROOM_LANDING_SITE
    assert plan_esc.steps[0].kind == "cross_door" and plan_esc.steps[0].target_room == r_bc


def test_spoiler_guide_raises_refill_threshold_from_current_room_damage(logic: RoomLogicIndex) -> None:
    """Observed high damage in the current room must raise SpoilerGuide's refill threshold."""
    r_ws = 0xCAF6  # Wrecked Ship Main Shaft
    r_item = 0x9BC8  # Early Supers Room
    door_links = {
        (ROOM_LANDING_SITE, 2): (r_ws, 1),
        (r_ws, 1): (ROOM_LANDING_SITE, 2),
        (r_ws, 5): (r_item, 1),
        (r_item, 1): (r_ws, 5),
    }
    guide = SpoilerGuide(
        logic,
        door_links=door_links,
        one_way_links=frozenset(),
        door_locks={},
        item_locations={(r_item, 4): "HiJump"},
        item_spheres={(r_item, 4): 1},
        objectives=("f_DefeatedKraid",),
        escape_rooms=(),
        refills={(ROOM_LANDING_SITE, SHIP_NODE_ID): "ship"},
    )
    world = BlindWorldGraph(logic)
    guide.seed_world(world)

    stats = ExecutionStats()
    for _ in range(4):
        stats.record_step(r_ws, 1, 5, success=True, energy_loss=35)

    inv = InventorySnapshot(
        items=frozenset({"Morph", "SpeedBooster"}),
        flags=frozenset({"f_TourianOpen"}),
        energy=50,
        max_energy=199,
    )
    # Without stats, HP=50 > base threshold 40 -> goes for HiJump.
    p_nostats = guide.choose_next_goal(world, r_ws, 1, inv)
    assert p_nostats is not None and p_nostats.goal_kind == "item"

    # With observed 35 HP damage in r_ws -> dynamic threshold >= 60 -> refills at Ship BEFORE pushing deeper!
    p_stats = guide.choose_next_goal(world, r_ws, 1, inv, execution_stats=stats)
    assert p_stats is not None
    assert p_stats.goal_kind == "utility"
    assert (p_stats.target_room, p_stats.target_node) == (ROOM_LANDING_SITE, SHIP_NODE_ID)


def test_local_reserve_tank_does_not_preempt_low_hp_ship_refill(logic: RoomLogicIndex) -> None:
    """An empty ReserveTank in the current room must not preempt a low-HP Ship refill at tier 0."""
    r_es = 0x9BC8  # Early Supers Room (n1 door -> n3/n4 items)
    door_links = {
        (ROOM_LANDING_SITE, 2): (r_es, 1),
        (r_es, 1): (ROOM_LANDING_SITE, 2),
    }
    guide = SpoilerGuide(
        logic,
        door_links=door_links,
        one_way_links=frozenset(),
        door_locks={},
        item_locations={(r_es, 3): "ReserveTank"},
        item_spheres={(r_es, 3): 5},
        objectives=("f_DefeatedKraid",),
        escape_rooms=(),
        refills={(ROOM_LANDING_SITE, SHIP_NODE_ID): "ship"},
    )
    world = BlindWorldGraph(logic)
    guide.seed_world(world)

    inv = InventorySnapshot(
        items=frozenset({"Morph", "Bombs", "SpeedBooster"}),
        flags=frozenset({"f_TourianOpen"}),
        energy=35,
        max_energy=99,
    )
    plan = guide.choose_next_goal(world, r_es, 1, inv, low_energy_threshold=40)
    assert plan is not None
    assert plan.goal_kind == "utility"
    assert (plan.target_room, plan.target_node) == (ROOM_LANDING_SITE, SHIP_NODE_ID)


# ---------------------------------------------------------------------------
# Target 3: Golden Torizo fast-beam deterministic budget
# ---------------------------------------------------------------------------


def _fake_gt_state(frame: int = 0, hp: int = 499) -> SuperMetroidState:
    return SuperMetroidState(
        frame=frame,
        game_state=8,
        phase=GameplayPhase.ORDINARY_GAMEPLAY,
        room_id=ca.ROOM_GOLDEN_TORIZO,
        area_index=2,
        door_transition=0,
        transition_direction=0,
        samus_x=330,
        samus_y=240,
        velocity_x=0,
        velocity_y=0,
        pose=1,
        health=hp,
        max_health=499,
        reserve_health=0,
        max_reserve_health=0,
        missiles=40,
        max_missiles=40,
        super_missiles=15,
        max_super_missiles=15,
        power_bombs=10,
        max_power_bombs=10,
        selected_item=0,
        equipped_items=ca.ITEM_VARIA,
        collected_items=ca.ITEM_VARIA,
        equipped_beams=ca.BEAM_CHARGE | ca.BEAM_ICE | ca.BEAM_SPAZER,
        collected_beams=ca.BEAM_CHARGE | ca.BEAM_ICE | ca.BEAM_SPAZER,
        timer_type=0,
        escape_timer_frames=0,
        escape_timer_seconds=0,
        escape_timer_minutes=0,
        num_enemies=1,
        enemies_killed=0,
        enemy0_x=200,
        enemy0_y=240,
        enemy0_hp=13500,
        enemy0_spritemap=0,
        event_flags=(0,) * 8,
        boss_bits=(0,) * 8,
        vertical_direction=0,
        facing=8,
        movement_type=0,
    )


def test_gt_and_kraid_fast_beam_have_generous_wall_and_deterministic_sim_cap() -> None:
    sig_gt = inspect.signature(ca._play_gt_fast_beam)
    assert "max_sim_frames" in sig_gt.parameters
    assert sig_gt.parameters["max_sim_frames"].default is None
    assert sig_gt.parameters["max_wall_s"].default >= 240.0

    sig_kr = inspect.signature(ca._play_kraid_fast_beam)
    assert "max_sim_frames" in sig_kr.parameters
    assert sig_kr.parameters["max_wall_s"].default >= 200.0


def test_gt_fast_beam_survives_simulated_cpu_starvation_and_honors_sim_frame_cap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Under heavy parallel CPU load (simulated via monotonic jumps), GT fast beam still
    converges deterministically; max_sim_frames enforces an exact deterministic cap."""
    wram = bytearray(0x20000)
    # GT already awake (y=240 > 145) with HP=13500
    wram[0x0F7E : 0x0F80] = (240).to_bytes(2, "little")
    wram[0x0F8C : 0x0F8E] = (13500).to_bytes(2, "little")

    class _FakeEm:
        def get_state(self) -> bytes:
            return bytes(wram[0x0F8C : 0x0F8E])

        def set_state(self, blob: bytes) -> None:
            wram[0x0F8C : 0x0F8E] = blob

    class _FakeEnv:
        def __init__(self) -> None:
            self.wram = wram
            self.em = _FakeEm()
            self.data = SimpleNamespace(memory=SimpleNamespace(blocks={0x7E0000: wram}))

        def get_ram(self) -> bytearray:
            return wram[:0x2000]

    class _FakeSession:
        def __init__(self) -> None:
            self.env = _FakeEnv()
            self.frame = 0
            self.state = _fake_gt_state()

        def step(self, action: Any, reason: str = "") -> SuperMetroidState:
            self.frame += 1
            return self.state

        def sync_state(self) -> SuperMetroidState:
            return self.state

    monkeypatch.setattr(ca, "_drop_into_golden_torizo_pit", lambda s: None)

    def _fake_chunk(ses: Any, woke_frame: int, mode: int, chunk: int) -> bool:
        ses.frame += chunk
        cur_hp = int.from_bytes(wram[0x0F8C : 0x0F8E], "little")
        dmg = 5000 if mode == 2 else 1000
        nxt_hp = max(0, cur_hp - dmg)
        wram[0x0F8C : 0x0F8E] = nxt_hp.to_bytes(2, "little")
        if isinstance(ses, _FakeSession) and nxt_hp == 0:
            wram[ca.ADDR_BOSS_BITS + 2] = 0x04
        return nxt_hp == 0

    monkeypatch.setattr(ca, "_step_gt_beam_chunk", _fake_chunk)
    monkeypatch.setattr(ca, "_ScratchEnvSession", lambda env, fr: SimpleNamespace(frame=fr, state=_fake_gt_state(fr)))

    # 1. With max_wall_s=None, even if monotonic clock jumps +100s per call, search finishes deterministically.
    ticks = iter(float(i * 100) for i in range(1, 500))
    import time as _time_mod

    monkeypatch.setattr(_time_mod, "monotonic", lambda: next(ticks))
    sess = _FakeSession()
    st_out = ca._play_gt_fast_beam(sess, width=2, chunk=220, max_chunks=10, max_wall_s=None)
    assert ca.is_boss_defeated(sess.env, ca.ROOM_GOLDEN_TORIZO) is True
    assert st_out.room_id == ca.ROOM_GOLDEN_TORIZO

    # 2. Tight deterministic max_sim_frames raises TimeoutError with sim_frames diagnostics and restores snapshot.
    wram[0x0F8C : 0x0F8E] = (13500).to_bytes(2, "little")
    wram[ca.ADDR_BOSS_BITS + 2] = 0
    sess2 = _FakeSession()
    with pytest.raises(TimeoutError, match=r"sim_frames="):
        ca._play_gt_fast_beam(sess2, width=2, chunk=220, max_chunks=10, max_sim_frames=220, max_wall_s=None)
    assert int.from_bytes(wram[0x0F8C : 0x0F8E], "little") == 13500


# ---------------------------------------------------------------------------
# Wave #31: Map Rando Basic v123 logic accuracy + sealed boss back-doors + Ridley fast beam
# ---------------------------------------------------------------------------


def test_maprando_helper_overrides(logic: RoomLogicIndex) -> None:
    """Map Rando helper overrides: h_lavaProof / h_fullEnemyDamageReduction require both Varia
    and Gravity, and h_EverestMorphTunnelExpanded is unconditionally free."""
    inv_none = InventorySnapshot()
    inv_v = InventorySnapshot(items=frozenset({"Varia"}))
    inv_g = InventorySnapshot(items=frozenset({"Gravity"}))
    inv_vg = InventorySnapshot(items=frozenset({"Varia", "Gravity"}))

    from super_metroid.maprando.logic import _EvalCtx

    for helper in ("h_lavaProof", "h_fullEnemyDamageReduction"):
        assert not logic._eval_req(helper, _EvalCtx(inv_g, frozenset(), frozenset(), 1)).ok
        assert not logic._eval_req(helper, _EvalCtx(inv_v, frozenset(), frozenset(), 1)).ok
        assert logic._eval_req(helper, _EvalCtx(inv_vg, frozenset(), frozenset(), 1)).ok

    assert logic._eval_req("h_EverestMorphTunnelExpanded", _EvalCtx(inv_none, frozenset(), frozenset(), 1)).ok


def test_lava_acid_and_metroid_frames_enforce_basic_v123_rules(logic: RoomLogicIndex) -> None:
    """Basic v123 blocks suitless/single-suit lavaFrames (no canSuitlessLavaDive),
    applies resource_multiplier=4.0 to acidFrames/metroidFrames, and fixes hazard base damages."""
    from super_metroid.maprando.logic import _EvalCtx

    # Rising Tide (0xAFA3) n2->n1 requires lavaFrames without Plasma/Ice/canDodgeWhileShooting:
    # blocked on early (Varia only, 199 HP) and on Gravity-only; allowed with Varia+Gravity.
    inv_early = InventorySnapshot(
        items=frozenset({"Varia", "Morph", "Bombs", "Missile", "Super", "PowerBomb", "ETank"}),
        energy=199,
        max_energy=199,
        missiles=10,
        max_missiles=10,
        supers=5,
        max_supers=5,
        power_bombs=5,
        max_power_bombs=5,
    )
    r_early = logic.reachable_in_room(0xAFA3, 2, inv_early)
    assert 1 not in r_early.reachable_nodes

    inv_grav_only = InventorySnapshot(items=frozenset({"Gravity", "Morph", "Bombs"}), energy=499, max_energy=499)
    ev_lava_g = logic._eval_req({"lavaFrames": 40}, _EvalCtx(inv_grav_only, frozenset(), frozenset(), 1))
    assert not ev_lava_g.ok and ev_lava_g.missing == ("Varia",)

    inv_vg = inv_early.with_item("Gravity")
    r_vg = logic.reachable_in_room(0xAFA3, 2, inv_vg)
    assert 1 in r_vg.reachable_nodes

    # Metroid Room 2 (0xDB31) n1->n2 (80 metroidFrames -> 80 * 4 * 0.75 = 240 dmg suitless) blocked at 99 HP.
    r_m2_99 = logic.reachable_in_room(0xDB31, 1, InventorySnapshot(energy=99, max_energy=99))
    assert 2 not in r_m2_99.reachable_nodes

    # Metroid Room 3 (0xDB7D) n2->n1 (600 metroidFrames -> 600 * 4 * 0.75 * 0.5 = 900 dmg Varia) blocked at 199 HP.
    r_m3_early = logic.reachable_in_room(0xDB7D, 2, inv_early)
    assert 1 not in r_m3_early.reachable_nodes

    # acidFrames scales by 4.0 (40 frames with Varia = 40 * 0.75 * 4 = 120 dmg).
    ev_acid = logic._eval_req({"acidFrames": 40}, _EvalCtx(inv_early, frozenset(), frozenset(), 1))
    assert ev_acid.ok and ev_acid.energy_damage == 120


def test_mother_brain_escape_shortcut_requires_morph_from_right_door(logic: RoomLogicIndex) -> None:
    """In Mother Brain Room (0xDD58), crossing n2->n1 post-MB requires Morph for the 1-tile tunnels,
    while escaping from inside the MB chamber (n4->n1) or with Morph from n2 stays allowed."""
    inv_no_morph = InventorySnapshot(flags=frozenset({"f_DefeatedMotherBrain"}))
    r_n2_no_morph = logic.reachable_in_room(0xDD58, 2, inv_no_morph)
    assert 1 not in r_n2_no_morph.reachable_nodes

    r_n4_no_morph = logic.reachable_in_room(0xDD58, 4, inv_no_morph)
    assert 1 in r_n4_no_morph.reachable_nodes

    r_n2_morph = logic.reachable_in_room(0xDD58, 2, inv_no_morph.with_item("Morph"))
    assert 1 in r_n2_morph.reachable_nodes


@pytest.mark.parametrize(
    ("boss_room", "sealed_node", "arena_node"),
    [
        (ca.ROOM_CROCOMIRE, 1, 2),
        (ca.ROOM_BOTWOON, 2, 1),
    ],
)
def test_sealed_crocomire_and_botwoon_back_doors_excluded_for_boss_goals(
    logic: RoomLogicIndex,
    boss_room: int,
    sealed_node: int,
    arena_node: int,
) -> None:
    """Crocomire Left Door (n1) and Botwoon Right Door (n2) sit behind solid terrain while the boss
    is alive: neither SpoilerGuide nor BlindWorldGraph may dispatch a boss goal at those doors."""
    door_links = {
        (ROOM_LANDING_SITE, 1): (boss_room, sealed_node),
        (boss_room, sealed_node): (ROOM_LANDING_SITE, 1),
        (ROOM_LANDING_SITE, 2): (boss_room, arena_node),
        (boss_room, arena_node): (ROOM_LANDING_SITE, 2),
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
        items=frozenset({"Varia", "Gravity", "SpaceJump", "Charge", "Morph", "Bombs", "Super", "Missile"}),
        energy=499,
        max_energy=499,
        missiles=40,
        max_missiles=40,
        supers=15,
        max_supers=15,
    )
    # 1. With both doors open, SpoilerGuide routes to the arena door (not the sealed back door).
    p_ok = guide.choose_next_goal(world, ROOM_LANDING_SITE, SHIP_NODE_ID, inv, boss_ready_rooms={boss_room})
    assert p_ok is not None and p_ok.goal_kind == "boss"
    assert p_ok.target_room == boss_room and p_ok.target_node == arena_node

    # 2. If the arena door is banned, neither SpoilerGuide nor BlindWorldGraph dispatches boss at sealed_node.
    world.ban_edge(ROOM_LANDING_SITE, SHIP_NODE_ID, 2, max_retries=99)
    world.ban_edge(boss_room, arena_node, arena_node, max_retries=99)
    p_guided = guide.choose_next_goal(world, ROOM_LANDING_SITE, SHIP_NODE_ID, inv, boss_ready_rooms={boss_room})
    assert p_guided is None or not (
        p_guided.goal_kind == "boss" and p_guided.target_room == boss_room and p_guided.target_node == sealed_node
    ), p_guided
    p_blind = world.choose_next_goal(ROOM_LANDING_SITE, SHIP_NODE_ID, inv, boss_ready_rooms={boss_room})
    assert p_blind is None or not (
        p_blind.goal_kind == "boss" and p_blind.target_room == boss_room and p_blind.target_node == sealed_node
    ), p_blind


def test_ridley_fast_beam_signature_has_deterministic_sim_cap() -> None:
    sig = inspect.signature(ca._play_ridley_fast_beam)
    assert "max_sim_frames" in sig.parameters
    assert sig.parameters["max_sim_frames"].default is None
    assert sig.parameters["max_wall_s"].default >= 180.0


# ---------------------------------------------------------------------------
# Wave #57: Full Rust MapRandomizer Basic v123 alignment
# ---------------------------------------------------------------------------


def test_heat_frames_4x_vs_unscaled_simple_heat_frames(logic: RoomLogicIndex) -> None:
    """Regular heatFrames/suitlessHeatFrames scale by 4.0x (1 HP/f); simpleHeatFrames stays unscaled (0.25 HP/f)."""
    from super_metroid.maprando.logic import _EvalCtx, heat_frames_to_hp, simple_heat_frames_to_hp

    assert heat_frames_to_hp(100) == 100
    assert simple_heat_frames_to_hp(188) == 47

    inv_99 = InventorySnapshot(energy=99, max_energy=99)
    inv_199 = InventorySnapshot(energy=199, max_energy=199)
    inv_v = InventorySnapshot(items=frozenset({"Varia"}), energy=99, max_energy=99)

    # Regular heatFrames: 150f = 150 HP -> blocked at 99 HP, ok at 199 HP, free with Varia.
    assert not logic._eval_req({"heatFrames": 150}, _EvalCtx(inv_99, frozenset(), frozenset(), 1)).ok
    ev_h = logic._eval_req({"heatFrames": 150}, _EvalCtx(inv_199, frozenset(), frozenset(), 1))
    assert ev_h.ok and ev_h.heat_frames == 150
    ev_hv = logic._eval_req({"heatFrames": 150}, _EvalCtx(inv_v, frozenset(), frozenset(), 1))
    assert ev_hv.ok and ev_hv.heat_frames == 0

    # simpleHeatFrames: 188f = ceil(188 * 0.25) = 47 HP -> ok at 99 HP (NOT 188 HP!), free with Varia.
    ev_sh = logic._eval_req({"simpleHeatFrames": 188}, _EvalCtx(inv_99, frozenset(), frozenset(), 1))
    assert ev_sh.ok and ev_sh.energy_damage == 47 and ev_sh.heat_frames == 0
    ev_shv = logic._eval_req({"simpleHeatFrames": 188}, _EvalCtx(inv_v, frozenset(), frozenset(), 1))
    assert ev_shv.ok and ev_shv.energy_damage == 0

    # suitlessHeatFrames scales by 4.0x and drains even when Varia is held.
    assert not logic._eval_req({"suitlessHeatFrames": 150}, _EvalCtx(inv_v, frozenset(), frozenset(), 1)).ok
    ev_sl = logic._eval_req({"suitlessHeatFrames": 150}, _EvalCtx(inv_199.with_item("Varia"), frozenset(), frozenset(), 1))
    assert ev_sl.ok and ev_sl.energy_damage == 150


def test_maprando_nerfed_gravity_suit_damage_factor(logic: RoomLogicIndex) -> None:
    """In Map Rando, Gravity alone halves damage (0.5x); both Varia and Gravity are needed for 0.25x."""
    from super_metroid.maprando.logic import _EvalCtx

    inv_none = InventorySnapshot(energy=199, max_energy=199)
    inv_v = InventorySnapshot(items=frozenset({"Varia"}), energy=199, max_energy=199)
    inv_g = InventorySnapshot(items=frozenset({"Gravity"}), energy=199, max_energy=199)
    inv_vg = InventorySnapshot(items=frozenset({"Varia", "Gravity"}), energy=199, max_energy=199)

    assert logic._suit_damage_factor(inv_none) == 1.0
    assert logic._suit_damage_factor(inv_v) == 0.5
    assert logic._suit_damage_factor(inv_g) == 0.5
    assert logic._suit_damage_factor(inv_vg) == 0.25

    # 1 spikeHit (base 60): suitless=60, Varia=30, Gravity-only=30, Varia+Gravity=15.
    assert logic._eval_req({"spikeHits": 1}, _EvalCtx(inv_none, frozenset(), frozenset(), 1)).energy_damage == 60
    assert logic._eval_req({"spikeHits": 1}, _EvalCtx(inv_v, frozenset(), frozenset(), 1)).energy_damage == 30
    assert logic._eval_req({"spikeHits": 1}, _EvalCtx(inv_g, frozenset(), frozenset(), 1)).energy_damage == 30
    assert logic._eval_req({"spikeHits": 1}, _EvalCtx(inv_vg, frozenset(), frozenset(), 1)).energy_damage == 15


def test_basic_notables_and_qol_helpers_enabled(logic: RoomLogicIndex) -> None:
    """Basic.json notables (Shaktool Room:Reverse, Crab Hole:Gravity Space Jump Climb) and
    Basic v123 QoL helpers (h_ClimbWithoutLava, fast elevators, Acid Chozo) work room-scoped."""
    from super_metroid.maprando.logic import _EvalCtx

    inv_pb = InventorySnapshot(
        items=frozenset({"Morph", "PowerBomb"}),
        energy=99, max_energy=99,
        power_bombs=5, max_power_bombs=5,
    )
    # Shaktool Room (0xD8C5) n2->n1 Reverse notable succeeds with Morph+PB.
    r_shak = logic.reachable_in_room(0xD8C5, 2, inv_pb)
    assert 1 in r_shak.reachable_nodes
    assert "Reverse" in r_shak.reachable_nodes[1].strat_names

    # Room-scoped: "Reverse" notable must NOT unlock in any other room!
    assert not logic._eval_req({"notable": "Reverse"}, _EvalCtx(inv_pb, frozenset(), frozenset(), 1, room_id=0x91F8)).ok
    assert logic._eval_req({"notable": "Reverse"}, _EvalCtx(inv_pb, frozenset(), frozenset(), 2, room_id=0xD8C5)).ok
    assert logic._eval_req(
        {"notable": "Gravity Space Jump Climb"}, _EvalCtx(inv_pb, frozenset(), frozenset(), 2, room_id=0xD21C)
    ).ok

    # QoL helper overrides in Basic v123.
    inv_99 = InventorySnapshot(energy=99, max_energy=99)
    assert logic._eval_req("h_ClimbWithoutLava", _EvalCtx(inv_99, frozenset(), frozenset(), 1)).ok
    assert logic._eval_req("h_activateAcidChozo", _EvalCtx(inv_99, frozenset(), frozenset(), 1)).ok
    ev_mh = logic._eval_req("h_MainHallElevatorFrames", _EvalCtx(inv_99, frozenset(), frozenset(), 4))
    assert ev_mh.ok and ev_mh.energy_damage == 47


def test_unheated_crocomire_ready_without_varia_at_99_or_299_hp() -> None:
    """Crocomire's Room (0xA98D) is unheated: suitless readiness unlocks Seed 25 Sphere 9 Varia."""
    inv_s25 = SimpleNamespace(
        collected_items=0x0004,
        collected_beams=ca.BEAM_CHARGE,
        health=199,
        max_health=199,
        reserve_health=100,
        missiles=20,
        super_missiles=5,
    )
    r = ca.boss_readiness(ca.ROOM_CROCOMIRE, inv_s25)
    assert r.ready is True
    assert r.min_energy == 99
    assert r.strategy == "crocomire_push"


def test_self_unlocking_varia_inside_heated_room_and_high_hp_cache(logic: RoomLogicIndex) -> None:
    """Under 4.0x heatFrames, SpoilerGuide must allow collecting Varia inside a heated room
    when entry HP covers only the inbound leg (Varia grants 0-heat return), while still
    blocking a non-Varia item at the same HP, and never colliding _reach_cache above 500 HP."""
    r_mm = 0xB40A  # Mickey Mouse Room (heated: n2->n3 290f, n3->n2 370f -> 660 HP round-trip)
    door_links = {
        (ROOM_LANDING_SITE, 2): (r_mm, 2),
        (r_mm, 2): (ROOM_LANDING_SITE, 2),
    }
    base_items = frozenset({"Morph", "Bombs", "Super", "SpeedBooster", "Gravity", "ETank"})

    # 1. Varia at n3: E=399 covers 290f inbound (< 660f round-trip), Varia makes return 0 heat -> SAFE!
    guide_v = SpoilerGuide(
        logic,
        door_links=door_links,
        one_way_links=frozenset(),
        door_locks={},
        item_locations={(r_mm, 3): "Varia"},
        item_spheres={(r_mm, 3): 4},
        objectives=("f_DefeatedKraid",),
        escape_rooms=(),
        refills={(ROOM_LANDING_SITE, SHIP_NODE_ID): "ship"},
    )
    w_v = BlindWorldGraph(logic)
    guide_v.seed_world(w_v)
    inv_399 = InventorySnapshot(
        items=base_items, energy=399, max_energy=399, missiles=10, max_missiles=10, supers=10, max_supers=10
    )
    p_v = guide_v.choose_next_goal(w_v, ROOM_LANDING_SITE, SHIP_NODE_ID, inv_399, require_safe_return=True)
    assert p_v is not None and p_v.target_room == r_mm and p_v.target_node == 3

    # 2. Non-Varia item (Super) at n3: E=399 and E=500 both fail 660f round-trip -> BLOCKED,
    #    then E=799 on the SAME SpoilerGuide instance MUST NOT hit a stale 500-HP cache entry!
    guide_s = SpoilerGuide(
        logic,
        door_links=door_links,
        one_way_links=frozenset(),
        door_locks={},
        item_locations={(r_mm, 3): "Super"},
        item_spheres={(r_mm, 3): 4},
        objectives=("f_DefeatedKraid",),
        escape_rooms=(),
        refills={(ROOM_LANDING_SITE, SHIP_NODE_ID): "ship"},
    )
    w_s = BlindWorldGraph(logic)
    guide_s.seed_world(w_s)
    assert guide_s.choose_next_goal(w_s, ROOM_LANDING_SITE, SHIP_NODE_ID, inv_399, require_safe_return=True) is None
    inv_500 = InventorySnapshot(
        items=base_items, energy=500, max_energy=500, missiles=10, max_missiles=10, supers=10, max_supers=10
    )
    assert guide_s.choose_next_goal(w_s, ROOM_LANDING_SITE, SHIP_NODE_ID, inv_500, require_safe_return=True) is None
    inv_799 = InventorySnapshot(
        items=base_items, energy=799, max_energy=799, missiles=10, max_missiles=10, supers=10, max_supers=10
    )
    p_799 = guide_s.choose_next_goal(w_s, ROOM_LANDING_SITE, SHIP_NODE_ID, inv_799, require_safe_return=True)
    assert p_799 is not None and p_799.target_room == r_mm and p_799.target_node == 3


# ---------------------------------------------------------------------------
# Wave #81: M7 blind holdout audit fixes (Big Boy Room drain, Spore Spawn HP,
# phantom-refill backtrack cascade suppression, in-room farm retry propagation)
# ---------------------------------------------------------------------------


def test_big_boy_room_drain_priced_in_logic_and_blocks_1hp_spore_spawn_transit(logic: RoomLogicIndex) -> None:
    """Big Boy Room (0xDCB1) n2->n1 'Get Drained' must price RegularEnergy drain to 1 HP
    so SpoilerGuide never routes straight through it into Spore Spawn without refilling."""
    inv = InventorySnapshot(
        items=frozenset({"Morph", "Bombs", "Varia", "Gravity", "Missile", "Super"}),
        energy=199,
        max_energy=199,
        missiles=20,
        max_missiles=20,
        supers=5,
        max_supers=5,
    )
    r_bb = logic.reachable_in_room(0xDCB1, 2, inv)
    assert 1 in r_bb.reachable_nodes
    assert r_bb.reachable_nodes[1].min_energy_damage == 198

    # Spore Spawn readiness requires >= 99 HP (blocks E=1 post-Big-Boy-Room suicide!).
    assert ca.boss_readiness(ca.ROOM_SPORE_SPAWN, SimpleNamespace(
        collected_items=0x0004, collected_beams=ca.BEAM_CHARGE, health=1, max_health=199, reserve_health=0, missiles=20, super_missiles=5
    )).ready is False
    assert ca.boss_readiness(ca.ROOM_SPORE_SPAWN, SimpleNamespace(
        collected_items=0x0004, collected_beams=ca.BEAM_CHARGE, health=80, max_health=199, reserve_health=0, missiles=20, super_missiles=5
    )).ready is False
    assert ca.boss_readiness(ca.ROOM_SPORE_SPAWN, SimpleNamespace(
        collected_items=0x0004, collected_beams=ca.BEAM_CHARGE, health=99, max_health=199, reserve_health=0, missiles=20, super_missiles=5
    )).ready is True
    assert ca.boss_readiness(ca.ROOM_BOMB_TORIZO, SimpleNamespace(
        collected_items=0x0004, collected_beams=ca.BEAM_CHARGE, health=1, max_health=199, reserve_health=0, missiles=20, super_missiles=5
    )).ready is False

    # Routing from Landing Site -> Big Boy Room n2->n1 -> Spore Spawn n2 directly must NOT
    # dispatch Spore Spawn when Big Boy Room drains Samus to 1 HP before the boss!
    r_bb_id = 0xDCB1
    r_ss = ca.ROOM_SPORE_SPAWN
    door_links = {
        (ROOM_LANDING_SITE, 2): (r_bb_id, 2),
        (r_bb_id, 2): (ROOM_LANDING_SITE, 2),
        (r_bb_id, 1): (r_ss, 2),
        (r_ss, 2): (r_bb_id, 1),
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
    p = guide.choose_next_goal(
        world, ROOM_LANDING_SITE, SHIP_NODE_ID, inv, boss_ready_rooms=frozenset({r_ss}), require_safe_return=False
    )
    assert p is None or p.goal_kind != "boss", f"Should not route 1-HP post-Big-Boy Samus into Spore Spawn: {p}"


def test_phantom_refill_suppressed_when_all_real_goals_banned_but_preserved_when_unlocks_goal(
    logic: RoomLogicIndex,
) -> None:
    """On a constrained graph where all real goals are behind banned edges, SpoilerGuide returns
    None instead of emitting phantom refill/farm goals; when refilling genuinely unlocks a real
    goal (e.g. boss readiness), the refill goal is preserved."""
    r_hub = 0x9D19  # Green Hill Zone
    r_item = 0x9BC8  # Early Supers Room (n1 door -> n3 item)
    door_links = {
        (ROOM_LANDING_SITE, 2): (r_hub, 1),
        (r_hub, 1): (ROOM_LANDING_SITE, 2),
        (r_hub, 2): (r_item, 1),
        (r_item, 1): (r_hub, 2),
    }
    guide = SpoilerGuide(
        logic,
        door_links=door_links,
        one_way_links=frozenset(),
        door_locks={},
        item_locations={(r_item, 3): "Morph"},
        item_spheres={(r_item, 3): 1},
        objectives=("f_DefeatedKraid",),
        escape_rooms=(),
        refills={(ROOM_LANDING_SITE, SHIP_NODE_ID): "ship"},
    )
    world = BlindWorldGraph(logic)
    guide.seed_world(world)
    inv_low = InventorySnapshot(items=frozenset(), energy=25, max_energy=99)

    # 1. With item branch UNBANNED, low HP -> refills at Ship first (real goal exists at full HP!).
    p_refill = guide.choose_next_goal(world, r_hub, 1, inv_low, low_energy_threshold=40)
    assert p_refill is not None and p_refill.goal_kind == "utility" and p_refill.target_room == ROOM_LANDING_SITE

    # 2. Ban the ONLY path to the item -> even at full HP, zero real goals exist -> returns None!
    world.ban_edge(r_hub, 1, 2, max_retries=99)
    assert guide.choose_next_goal(world, r_hub, 1, inv_low, low_energy_threshold=40) is None


def test_in_room_farm_failure_blocks_alternate_node_farm_hop_in_same_room(logic: RoomLogicIndex) -> None:
    """When farming at current_node in current_room already hit max_retries, SpoilerGuide must not
    hop to another farm node inside the same room (M7 seed_37 Plasma Spark n3->n3 -> n3->n1)."""
    r_ps = 0xD340  # Plasma Spark Room (has Choot Energy farm at both n3 and n1)
    r_adj = 0xA9E5  # Hi Jump Boots Room (no Ship refill, no Energy farm)
    guide = SpoilerGuide(
        logic,
        door_links={(r_ps, 3): (r_adj, 1), (r_adj, 1): (r_ps, 3)},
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
    inv_low = InventorySnapshot(
        items=frozenset({"Morph", "Bombs", "Gravity", "SpaceJump"}),
        energy=25,
        max_energy=199,
    )
    # Before failing n3, Plasma Spark farm is available (n3 or n1).
    p0 = guide.choose_next_goal(world, r_ps, 3, inv_low, low_energy_threshold=40, require_safe_return=False, max_retries=2)
    assert p0 is not None and p0.goal_kind == "farm" and p0.target_room == r_ps

    # After 2 failures at (r_ps, 3), hopping to (r_ps, 1) to farm the same room is blocked!
    world.observe_farm_failure(r_ps, 3)
    world.observe_farm_failure(r_ps, 3)
    p1 = guide.choose_next_goal(world, r_ps, 3, inv_low, low_energy_threshold=40, require_safe_return=False, max_retries=2)
    assert p1 is None or not (p1.goal_kind == "farm" and p1.target_room == r_ps), p1


# ---------------------------------------------------------------------------
# Wave #98 (Wave 6): M8 blind holdout fixes (Cosine Room collected-item farm
# loop, Golden Torizo 0xB283:n4 pit trap, cross-door farm ping-pong symmetry,
# suitless heated non-speed incoming_runway ping-pong)
# ---------------------------------------------------------------------------


def test_cosine_room_collected_item_farm_collapses_to_farm_step(logic: RoomLogicIndex) -> None:
    """Cosine Room (0xAB3B) n2 is an item node with Gamet Farm; once collected,
    SpoilerGuide must emit a single collapsed 'farm' step n1->n2 (never 'intra_item'
    which caused seed_41's 4,942-step already_collected infinite loop)."""
    r_cos = 0xAB3B  # Cosine Room (n1 door -> n2 item + Gamet Farm)
    r_adj = 0xA9E5  # Hi Jump Boots Room (no Ship/refill)
    guide = SpoilerGuide(
        logic,
        door_links={(r_adj, 1): (r_cos, 1), (r_cos, 1): (r_adj, 1)},
        one_way_links=frozenset(),
        door_locks={},
        item_locations={(r_cos, 2): "Plasma"},
        item_spheres={(r_cos, 2): 3},
        objectives=("f_DefeatedKraid",),
        escape_rooms=(),
        refills={},
    )
    world = BlindWorldGraph(logic)
    guide.seed_world(world)
    world.collected_items.add((r_cos, 2))
    world.collected_items.add((r_adj, 2))
    inv = InventorySnapshot(
        items=frozenset({"Morph", "PowerBomb", "Varia", "Plasma", "Missile"}),
        energy=219,
        max_energy=299,
        missiles=0,
        max_missiles=5,
        power_bombs=3,
        max_power_bombs=5,
    )
    p = guide.choose_next_goal(
        world, r_cos, 1, inv, need_ammo_refill=True, require_safe_return=False
    )
    assert p is not None and p.goal_kind == "farm"
    assert len(p.steps) == 1
    assert p.steps[0].kind == "farm"
    assert p.steps[0].room_id == r_cos and p.steps[0].from_node == 1 and p.steps[0].to_node == 2


def test_golden_torizo_hidden_right_item_blocked_until_gt_defeated(logic: RoomLogicIndex) -> None:
    """Golden Torizo's Room (0xB283) n4 ('Hidden Right Item') exits only via gray door n2
    (f_DefeatedGoldenTorizo). Under return_analysis='none' AND even when 0xB283 is in
    boss_ready_rooms, n4 must NEVER be planned as goal_kind='item' while GT is alive
    (M8 seed_40 3x pit trap), while Top Left Item n3 stays safely collectible."""
    r_gt = ca.ROOM_GOLDEN_TORIZO
    r_exit = 0xA322  # Caterpillar Room (arbitrary room behind GT n2)
    inv_no_gt = InventorySnapshot(
        items=frozenset({
            "Varia", "Gravity", "Morph", "Bombs", "HiJump", "SpaceJump",
            "ScrewAttack", "Plasma", "Missile", "Super", "PowerBomb",
        }),
        flags=frozenset(),
        energy=387,
        max_energy=399,
        reserve_energy=100,
        missiles=75,
        max_missiles=75,
        supers=15,
        max_supers=15,
        power_bombs=15,
        max_power_bombs=15,
    )
    # 1. Logic check: return_analysis='none' keeps n3 reachable and blocks n4 without GT flag.
    reach = logic.reachable_in_room(r_gt, 1, inv_no_gt, return_analysis="none")
    assert 3 in reach.reachable_nodes
    assert 4 not in reach.reachable_nodes
    assert "f_DefeatedGoldenTorizo" in reach.blocked_nodes.get(4, ())

    # 2. Planner check: even with 0xB283 in boss_ready_rooms, n4 is NEVER chosen as intra_item.
    guide = SpoilerGuide(
        logic,
        door_links={
            (ROOM_LANDING_SITE, 2): (r_gt, 1),
            (r_gt, 1): (ROOM_LANDING_SITE, 2),
            (r_gt, 2): (r_exit, 2),
            (r_exit, 2): (r_gt, 2),
            (r_exit, 1): (ROOM_LANDING_SITE, 3),
            (ROOM_LANDING_SITE, 3): (r_exit, 1),
        },
        one_way_links=frozenset(),
        door_locks={},
        item_locations={(r_gt, 3): "Missile", (r_gt, 4): "Missile"},
        item_spheres={(r_gt, 3): 6, (r_gt, 4): 7},
        objectives=("f_DefeatedKraid",),
        escape_rooms=(),
        refills={(ROOM_LANDING_SITE, SHIP_NODE_ID): "ship"},
    )
    world = BlindWorldGraph(logic)
    guide.seed_world(world)
    world.collected_items.add((r_gt, 3))
    for req_safe in (True, False):
        for br in (frozenset(), frozenset({r_gt})):
            p = guide.choose_next_goal(
                world, ROOM_LANDING_SITE, 2, inv_no_gt,
                boss_ready_rooms=br, require_safe_return=req_safe,
            )
            assert p is None or p.goal_kind != "item", f"Leaked GT pit item n4: {p}"

    # 3. Once f_DefeatedGoldenTorizo is set, n4 is cleanly reachable and collectible.
    inv_gt_dead = inv_no_gt.with_flag("f_DefeatedGoldenTorizo")
    p_after = guide.choose_next_goal(
        world, ROOM_LANDING_SITE, 2, inv_gt_dead, require_safe_return=True
    )
    assert p_after is not None and p_after.goal_kind == "item" and (p_after.target_room, p_after.target_node) == (r_gt, 4)


def test_cross_door_farm_failure_is_position_invariant(logic: RoomLogicIndex) -> None:
    """Failing a farm at an entry door (e.g. Colosseum 0xD72A:n1) must block alternate
    farm nodes entered via that door BOTH inside the room AND from the adjacent room,
    eliminating 2-step cross_door farm ping-pongs (M8 seed_39 & seed_42)."""
    r_col = 0xD72A  # Colosseum (Mochtroid Farm at n1, n2, n3)
    r_adj = 0x9A44  # Final Missile Bombway (adjacent to Colosseum n1)
    guide = SpoilerGuide(
        logic,
        door_links={(r_adj, 2): (r_col, 1), (r_col, 1): (r_adj, 2)},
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
    inv_low = InventorySnapshot(
        items=frozenset({"Morph", "Bombs", "Gravity", "SpaceJump", "Missile"}),
        energy=25,
        max_energy=299,
        missiles=10,
        max_missiles=20,
    )
    world.observe_farm_failure(r_col, 1)
    world.observe_farm_failure(r_col, 1)
    # Neither inside Colosseum n1 nor outside at adjacent Final Missile Bombway n2
    # should SpoilerGuide route back into Colosseum via n1 to farm n2/n3.
    p_in = guide.choose_next_goal(
        world, r_col, 1, inv_low, low_energy_threshold=40, require_safe_return=False, max_retries=2
    )
    p_out = guide.choose_next_goal(
        world, r_adj, 2, inv_low, low_energy_threshold=40, require_safe_return=False, max_retries=2
    )
    assert p_in is None or not (p_in.goal_kind == "farm" and p_in.target_room == r_col), p_in
    assert p_out is None or not (p_out.goal_kind == "farm" and p_out.target_room == r_col), p_out

