"""Tests for MapRandomizer v123b Hard/Medium skill-assumption presets, logic, guide, seed factory, gym, bench, and CLI."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest

from super_metroid.maprando import __main__ as mr_cli
from super_metroid.maprando import bench, gym, seed_factory as sf
from super_metroid.maprando.logic import (
    InventorySnapshot,
    RoomLogicIndex,
    _EvalCtx,
    heat_frames_to_hp,
    load_skill_preset,
    normalize_preset_name,
)
from super_metroid.maprando.spoiler_guide import (
    SpoilerGuide,
    detect_spoiler_preset,
    ready_boss_rooms_for_preset,
)
from super_metroid.maprando.world import (
    BlindWorldGraph,
    FLAG_MOTHER_BRAIN,
    ROOM_LANDING_SITE,
    SHIP_NODE_ID,
    _sealed_boss_back_doors_for,
)


@pytest.fixture(scope="module")
def basic_logic() -> RoomLogicIndex:
    return RoomLogicIndex.load_preset("Basic")


@pytest.fixture(scope="module")
def medium_logic() -> RoomLogicIndex:
    return RoomLogicIndex.load_preset("Medium")


@pytest.fixture(scope="module")
def hard_logic() -> RoomLogicIndex:
    return RoomLogicIndex.load_preset("Hard")


# ---------------------------------------------------------------------------
# 1. Preset scalars, techs, notables & embedded fallback parity
# ---------------------------------------------------------------------------


def test_preset_scalars_techs_notables_match_v123b(
    basic_logic: RoomLogicIndex,
    medium_logic: RoomLogicIndex,
    hard_logic: RoomLogicIndex,
) -> None:
    assert normalize_preset_name("basic") == "Basic"
    assert normalize_preset_name("MEDIUM") == "Medium"
    assert normalize_preset_name("Hard") == "Hard"
    assert normalize_preset_name("Extreme") == "Extreme"
    assert normalize_preset_name("insane+") == "Insane+"
    assert normalize_preset_name("insane_plus") == "Insane+"
    with pytest.raises(ValueError):
        normalize_preset_name("NonExistentPreset")

    # Scalars match MapRandomizer v123b presets
    for idx, mult, shine, h_shine, sb, sc_len, max_sc, esc in (
        (basic_logic, 4.0, 33.0, 33.0, 65.0, 120, 60, 3.6),
        (medium_logic, 2.5, 25.0, 29.0, 50.0, 90, 90, 2.0),
        (hard_logic, 1.75, 20.0, 24.0, 35.0, 60, 120, 1.6),
    ):
        pc = idx.preset_config
        assert idx.resource_multiplier == pytest.approx(mult)
        assert pc.shinespark_tiles == pytest.approx(shine)
        assert pc.heated_shinespark_tiles == pytest.approx(h_shine)
        assert pc.speed_ball_tiles == pytest.approx(sb)
        assert pc.shinecharge_leniency_frames == sc_len
        assert pc.max_shinecharge_frames == max_sc
        assert pc.escape_timer_multiplier == pytest.approx(esc)

    # Tech & notable counts
    assert len(basic_logic.preset_techs) == 5
    assert len(basic_logic.active_techs) == 14
    assert len(basic_logic.enabled_notables) == 2

    assert len(medium_logic.preset_techs) == 22
    assert len(medium_logic.active_techs) == 31
    assert len(medium_logic.enabled_notables) == 9

    assert len(hard_logic.preset_techs) == 61
    assert len(hard_logic.active_techs) == 70
    assert len(hard_logic.enabled_notables) == 38

    # Hard boss proficiencies
    hpc = hard_logic.preset_config
    assert hpc.phantoon_proficiency == pytest.approx(0.5)
    assert hpc.draygon_proficiency == pytest.approx(0.5)
    assert hpc.ridley_proficiency == pytest.approx(0.3)
    assert hpc.botwoon_proficiency == pytest.approx(0.3)
    assert hpc.mother_brain_proficiency == pytest.approx(0.5)

    # Strats strictly expand from Basic -> Medium -> Hard and keep room.basic_strats synced
    n_basic = sum(len(r.active_strats) for r in basic_logic.rooms.values())
    n_med = sum(len(r.active_strats) for r in medium_logic.rooms.values())
    n_hard = sum(len(r.active_strats) for r in hard_logic.rooms.values())
    assert n_basic < n_med < n_hard
    for room in hard_logic.rooms.values():
        assert room.active_strats == room.basic_strats


def test_embedded_preset_fallback_matches_json(tmp_path: Path) -> None:
    for name in ("Basic", "Medium", "Hard"):
        from_json = load_skill_preset(name)
        from_embedded = load_skill_preset(name, preset_dir=tmp_path)
        assert from_embedded.resource_multiplier == pytest.approx(from_json.resource_multiplier)
        assert from_embedded.shinespark_tiles == pytest.approx(from_json.shinespark_tiles)
        assert from_embedded.heated_shinespark_tiles == pytest.approx(from_json.heated_shinespark_tiles)
        assert from_embedded.speed_ball_tiles == pytest.approx(from_json.speed_ball_tiles)
        assert from_embedded.shinecharge_leniency_frames == from_json.shinecharge_leniency_frames
        assert from_embedded.escape_timer_multiplier == pytest.approx(from_json.escape_timer_multiplier)
        assert from_embedded.enabled_techs == from_json.enabled_techs
        assert from_embedded.enabled_notables == from_json.enabled_notables


def test_load_default_honors_env_var(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MAPRANDO_PRESET", "Hard")
    assert RoomLogicIndex.load_default().preset == "Hard"
    assert RoomLogicIndex.load_default("Basic").preset == "Basic"
    monkeypatch.delenv("MAPRANDO_PRESET", raising=False)
    assert RoomLogicIndex.load_default().preset == "Basic"


# ---------------------------------------------------------------------------
# 2. Hard requirement evaluation (heat, shinespark, notables, CF, cross-room)
# ---------------------------------------------------------------------------


def test_heat_acid_lava_metroid_scale_by_resource_multiplier(
    basic_logic: RoomLogicIndex,
    hard_logic: RoomLogicIndex,
) -> None:
    assert heat_frames_to_hp(400, 4.0) == 400
    assert heat_frames_to_hp(400, 2.5) == 250
    assert heat_frames_to_hp(400, 1.75) == 175

    # 350 HP without Varia: Cathedral (0xA788 n1->n2) fails under Basic 4.0x, passes under Hard 1.75x.
    inv_350 = InventorySnapshot(energy=350, max_energy=350)
    r_basic = basic_logic.reachable_in_room(0xA788, 1, inv_350)
    r_hard = hard_logic.reachable_in_room(0xA788, 1, inv_350)
    assert 2 not in r_basic.reachable_nodes
    assert 2 in r_hard.reachable_nodes

    # Acid / Lava / Metroid frame requirements scale with resource_multiplier.
    inv_200 = InventorySnapshot(items=frozenset({"Varia"}), energy=200, max_energy=200)
    ctx_b = _EvalCtx(inv_200, frozenset(), frozenset({1}), 1, room_id=0xB1E5, room_heated=True)
    ctx_h = _EvalCtx(inv_200, frozenset(), frozenset({1}), 1, room_id=0xB1E5, room_heated=True)
    # 100 acidFrames * 1.5 hp/frame * 0.5 (Varia) = 75 base -> Basic 4.0x = 300 (>200), Hard 1.75x = 132 (<200)
    assert not basic_logic._eval_req({"acidFrames": 100}, ctx_b).ok
    assert hard_logic._eval_req({"acidFrames": 100}, ctx_h).ok
    # Suitless lavaFrames requires canSuitlessLavaDive (enabled in Hard, disabled in Basic).
    ev_lava_b = basic_logic._eval_req({"lavaFrames": 100}, ctx_b)
    ev_lava_h = hard_logic._eval_req({"lavaFrames": 100}, ctx_h)
    assert not ev_lava_b.ok and "Gravity" in ev_lava_b.missing
    assert ev_lava_h.ok
    # Metroid frames also scale with resource_multiplier (4.0x vs 1.75x).
    inv_500 = InventorySnapshot(items=frozenset({"Varia"}), energy=500, max_energy=500)
    ctx_m = _EvalCtx(inv_500, frozenset(), frozenset({1}), 1, room_id=0xDAE1, room_heated=False)
    ev_met_b = basic_logic._eval_req({"metroidFrames": 80}, ctx_m)
    ev_met_h = hard_logic._eval_req({"metroidFrames": 80}, ctx_m)
    assert ev_met_b.ok and ev_met_h.ok
    assert ev_met_h.energy_damage < ev_met_b.energy_damage


def test_shinecharge_speedball_shinespark_and_reserves_in_hard(
    basic_logic: RoomLogicIndex,
    hard_logic: RoomLogicIndex,
) -> None:
    inv_sb = InventorySnapshot(
        items=frozenset({"SpeedBooster", "Morph"}),
        energy=99,
        max_energy=99,
        reserve_energy=200,
    )
    ctx = _EvalCtx(inv_sb, frozenset(), frozenset({1}), 1, room_id=0x91F8, room_heated=False)

    # 21-tile runway: passes Hard (20 tiles), fails Basic (33 tiles)
    req_21 = {"canShineCharge": {"usedTiles": 21, "openEnd": 1}}
    assert not basic_logic._eval_req(req_21, ctx).ok
    assert hard_logic._eval_req(req_21, ctx).ok

    # Heated 24-tile runway without Varia: passes Hard (24 tiles), fails with openEnd=0 (24 - 9/16 < 24)
    ctx_hot = _EvalCtx(inv_sb, frozenset(), frozenset({1}), 1, room_id=0xA788, room_heated=True)
    assert hard_logic._eval_req({"canShineCharge": {"usedTiles": 24, "openEnd": 1}}, ctx_hot).ok
    assert not hard_logic._eval_req({"canShineCharge": {"usedTiles": 24, "openEnd": 0}}, ctx_hot).ok

    # speedBall requires canSpeedball tech (disabled in Basic/Hard v123b; scalar 35 vs 65 still tracked)
    req_sb = {"speedBall": {"usedTiles": 36, "openEnd": 1}}
    assert not basic_logic._eval_req(req_sb, ctx).ok
    assert not hard_logic._eval_req(req_sb, ctx).ok
    assert hard_logic.preset_config.speed_ball_tiles == pytest.approx(35.0)
    assert basic_logic.preset_config.speed_ball_tiles == pytest.approx(65.0)

    # shineChargeFrames 100: passes Hard (max 120), fails Basic (max 60)
    assert not basic_logic._eval_req({"shineChargeFrames": 100}, ctx).ok
    assert hard_logic._eval_req({"shineChargeFrames": 100}, ctx).ok

    # shinespark using reserves (99 main + 200 reserve = 299 eff; 120 frames requires > 99 main)
    req_spark = {"shinespark": {"frames": 120, "excessFrames": 0}}
    assert not basic_logic._eval_req(req_spark, ctx).ok
    assert hard_logic._eval_req(req_spark, ctx).ok


def test_hard_notables_crystal_flash_disable_equipment_and_pure_tech(
    basic_logic: RoomLogicIndex,
    hard_logic: RoomLogicIndex,
) -> None:
    inv_cf = InventorySnapshot(
        items=frozenset({"Morph", "Missile", "Super", "PowerBomb", "HiJump"}),
        energy=199,
        max_energy=199,
        missiles=15,
        max_missiles=15,
        supers=10,
        max_supers=10,
        power_bombs=11,
        max_power_bombs=11,
    )
    ctx = _EvalCtx(inv_cf, frozenset(), frozenset({1}), 1, room_id=0xCEFB, room_heated=False)

    # Tube Clip notable is enabled in Hard, disabled in Basic
    assert not basic_logic._eval_req({"notable": "Tube Clip"}, ctx).ok
    assert hard_logic._eval_req({"notable": "Tube Clip"}, ctx).ok

    # Crystal Flash + disableEquipment + autoReserveTrigger
    assert hard_logic._eval_req("canCrystalFlash", ctx).ok
    assert not basic_logic._eval_req("canCrystalFlash", ctx).ok
    assert hard_logic._eval_req({"disableEquipment": "HiJump"}, ctx).ok
    assert not basic_logic._eval_req({"disableEquipment": "HiJump"}, ctx).ok
    assert not hard_logic._eval_req({"autoReserveTrigger": {}}, ctx).ok
    inv_res = inv_cf.with_item("ReserveTank")
    ctx_res = _EvalCtx(inv_res, frozenset(), frozenset({1}), 1, room_id=0xB1E5, room_heated=True)
    assert hard_logic._eval_req({"autoReserveTrigger": {}}, ctx_res).ok

    # Pure tech dict {"tech": "canSpeedyJump"} does NOT require SpeedBooster item (Rust get_tech_requirement(..., false))
    assert hard_logic._eval_req({"tech": "canSpeedyJump"}, ctx).ok
    assert hard_logic._eval_req("canCrossRoomJumpIntoWater", ctx).ok
    # Crab Shaft n1->n4 Cross Room Jump with HiJump works with Business Center 5-tile runway & NO SpeedBooster!
    bc_rw, bc_caps = hard_logic.exit_capabilities_for_door(0xA7DE, 6, inv_cf)
    assert bc_rw >= 2.0 and "leaveWithRunway" in bc_caps
    cs_reach = hard_logic.reachable_in_room(
        0xD1A3, 1, inv_cf, entry_runway_tiles=bc_rw, entry_capabilities=bc_caps
    )
    assert 4 in cs_reach.reachable_nodes


def test_hard_intra_room_acid_statue_flag_and_cross_room_conditions(
    hard_logic: RoomLogicIndex,
) -> None:
    # Acid Statue Room (0xB1E5): n1 -> n3 -> Use Acid Statue (sets f_UsedAcidChozoStatue) -> n4 -> n2!
    inv_acid = InventorySnapshot(
        items=frozenset({"Varia", "SpaceJump", "Morph", "Bombs", "PowerBomb"}),
        energy=299,
        max_energy=299,
        power_bombs=5,
        max_power_bombs=5,
    )
    asr = hard_logic.reachable_in_room(0xB1E5, 1, inv_acid)
    assert 2 in asr.reachable_nodes
    assert "Use Acid Statue" in asr.reachable_nodes[2].strat_names

    # Cross-room entrance conditions check
    room = hard_logic.by_snes_room_id(0x91F8)
    assert room is not None
    inv_speed = InventorySnapshot(
        items=frozenset({"SpeedBooster", "Morph", "Bombs", "Grapple"}),
        energy=299,
        max_energy=299,
    )
    from super_metroid.maprando.logic import StratModel

    def _dummy_strat(ec: str, meta: dict[str, Any] | None = None) -> StratModel:
        return StratModel(
            strat_id=1,
            name=ec,
            from_node=1,
            to_node=2,
            requires=(),
            clears_obstacles=(),
            resets_obstacles=(),
            unlocks_doors=(),
            collects_items=(),
            sets_flags=(),
            is_basic=True,
            entrance_condition=ec,
            entrance_meta=meta or {},
        )

    assert hard_logic._strat_entrance_ok(
        _dummy_strat("comeInWithSpark"), room, inv_speed,
        entry_node_id=1, entry_runway_tiles=0.0, entry_capabilities=frozenset({"leaveWithSpark"}),
    )
    assert hard_logic._strat_entrance_ok(
        _dummy_strat("comeInWithBombBoost"), room, inv_speed,
        entry_node_id=1, entry_runway_tiles=2.0, entry_capabilities=frozenset({"leaveWithRunway"}),
    )
    assert hard_logic._strat_entrance_ok(
        _dummy_strat("comeInWithDoorStuckSetup"), room, inv_speed,
        entry_node_id=1, entry_runway_tiles=2.0, entry_capabilities=frozenset({"leaveWithRunway"}),
    )
    assert hard_logic._strat_entrance_ok(
        _dummy_strat("comeInWithStoredFallSpeed"), room, inv_speed,
        entry_node_id=1, entry_runway_tiles=0.0, entry_capabilities=frozenset({"leaveWithStoredFallSpeed"}),
    )
    assert not hard_logic._strat_entrance_ok(
        _dummy_strat("comeInWithStoredFallSpeed"), room, inv_speed,
        entry_node_id=1, entry_runway_tiles=0.0, entry_capabilities=frozenset(),
    )

    # Chained cross-room shinecharge: Landing Site n3 runway -> Boyon Gate Hall n1->n2 -> leaveShinecharged
    # -> Botwoon Energy Tank Room n1->n5 Cross Room Jump Shinespark!
    bgh = next(r for r in hard_logic.rooms.values() if r.name == "Boyon Gate Hall")
    ls_rw, ls_caps = hard_logic.exit_capabilities_for_door(0x91F8, 3, inv_speed)
    assert ls_rw >= 20.0 and "leaveShinecharged" in ls_caps
    _, bgh_caps = hard_logic.exit_capabilities_for_door(
        bgh.snes_room_id,
        2,
        inv_speed,
        incoming_runway={(bgh.snes_room_id, 1): ls_rw},
        incoming_caps={(bgh.snes_room_id, 1): ls_caps},
    )
    assert "leaveShinecharged" in bgh_caps
    bet_reach = hard_logic.reachable_in_room(
        0xD7E4, 1, inv_speed, entry_capabilities=bgh_caps
    )
    assert 5 in bet_reach.reachable_nodes


def test_hard_big_boy_drain_and_return_splice_safety(hard_logic: RoomLogicIndex) -> None:
    # Big Boy Room (0xDCB1) n2->n1 Get Drained sets main energy to 1 without killing Samus
    # even after earlier damage in a multi-room route.
    inv_bb = InventorySnapshot(
        items=frozenset({"Morph", "Bombs", "SpeedBooster"}),
        flags=frozenset({"f_TourianOpen"}),
        energy=499,
        max_energy=499,
        reserve_energy=100,
    )
    bb_reach = hard_logic.reachable_in_room(0xDCB1, 2, inv_bb)
    assert 1 in bb_reach.reachable_nodes
    assert "Get Drained" in bb_reach.reachable_nodes[1].strat_names

    # Return safety via Big Boy Room n2->n1 back to Landing Site Ship succeeds at 499E+100R
    # even when the room before Big Boy deals 100 damage.
    door_links = {
        (ROOM_LANDING_SITE, 1): (0xDCB1, 1),
        (0xDCB1, 1): (ROOM_LANDING_SITE, 1),
        (0xDCB1, 2): (0xA447, 1),
        (0xA447, 1): (0xDCB1, 2),
    }
    guide = SpoilerGuide(
        hard_logic,
        door_links=door_links,
        one_way_links=frozenset(),
        door_locks={},
        item_locations={(0xA447, 2): "Wave"},
        item_spheres={(0xA447, 2): 1},
        objectives=("f_DefeatedKraid",),
        escape_rooms=(),
        refills={(ROOM_LANDING_SITE, SHIP_NODE_ID): "ship"},
        preset="Hard",
    )
    world = BlindWorldGraph(hard_logic)
    guide.seed_world(world)
    ret_res: dict[tuple[int, int], tuple[int, int, int, int, int]] = {}
    ret_set = guide._compute_ship_return_set(
        world,
        inv_bb,
        2,
        lambda rr, nn: hard_logic.reachable_in_room(rr, nn, inv_bb),
        out_return_res=ret_res,
    )
    assert (0xDCB1, 2) in ret_set
    assert ret_res[(0xDCB1, 2)][1] == 0  # pre-drain leg doesn't double-count 498 drain dmg


def test_hard_boss_proficiencies_and_botwoon_backside_unsealing(
    basic_logic: RoomLogicIndex,
    hard_logic: RoomLogicIndex,
) -> None:
    # Phantoon with Charge + Varia + 699E: Hard (prof=0.5) passes with far less energy than Basic (prof=0.0)
    inv_ph = InventorySnapshot(items=frozenset({"Charge", "Varia"}), energy=699, max_energy=699)
    ev_b = basic_logic._eval_boss_enemy_kill("Phantoon", inv_ph)
    ev_h = hard_logic._eval_boss_enemy_kill("Phantoon", inv_ph)
    assert ev_h.ok
    assert (not ev_b.ok) or (ev_h.energy_damage < ev_b.energy_damage)

    # Draygon Grapple kill readiness under Hard (Grapple + Gravity + 299E, no Charge/Plasma)
    inv_dg = InventorySnapshot(
        items=frozenset({"Grapple", "Gravity", "Varia", "Morph"}),
        energy=299,
        max_energy=299,
    )
    ready_hard = ready_boss_rooms_for_preset(inv_dg, inv_dg.flags, preset="Hard")
    assert 0xDA60 in ready_hard  # Draygon's Room

    # Botwoon back door (0xD95E:n2) is sealed in Basic, unsealed in Hard with Charge + Wave (Back-Side Fight)
    inv_bw = InventorySnapshot(
        items=frozenset({"Gravity", "SpeedBooster", "Charge", "Wave", "Morph"}),
        energy=399,
        max_energy=399,
    )
    assert (0xD95E, 2) in _sealed_boss_back_doors_for(basic_logic, inv_bw)
    assert (0xD95E, 2) not in _sealed_boss_back_doors_for(hard_logic, inv_bw)


# ---------------------------------------------------------------------------
# 3. SpoilerGuide preset auto-detection & dev_hard offline Credits
# ---------------------------------------------------------------------------


def test_detect_spoiler_preset_from_escape_multiplier_and_settings() -> None:
    assert detect_spoiler_preset({"escape": {"difficulty_multiplier": 3.6}}) == "Basic"
    assert detect_spoiler_preset({"escape": {"difficulty_multiplier": 2.0}}) == "Medium"
    assert detect_spoiler_preset({"escape": {"difficulty_multiplier": 1.6}}) == "Hard"
    assert (
        detect_spoiler_preset(
            {"settings": {"skill_assumption_settings": {"preset": "Hard"}}}
        )
        == "Hard"
    )


@pytest.mark.parametrize("seed_idx", list(range(1, 11)))
def test_spoiler_guide_clears_dev_hard_seeds_to_credits(
    seed_idx: int,
    hard_logic: RoomLogicIndex,
) -> None:
    """Verify all 10 dev_hard seeds (seed_1..10) reach Credits offline.

    NEVER reads holdout_hard (seed_11..15) spoilers!
    """
    spoiler_path = Path(f"roms/maprando_hard/seed_{seed_idx}/spoiler.json")
    if not spoiler_path.is_file():
        pytest.skip(f"Local {spoiler_path} not present")
    res = sf.verify_spoiler_offline(spoiler_path, logic=hard_logic, preset="Hard")
    assert res["spoiler_ok"] is True, f"Hard seed_{seed_idx} failed: {res}"
    assert res["credits"] is True
    assert res["objectives_ok"] is True


# ---------------------------------------------------------------------------
# 4. Seed factory, Gym, Bench & CLI Hard wiring
# ---------------------------------------------------------------------------


def test_seed_factory_hard_preset_settings_and_defaults() -> None:
    out_dir, manifest, settings_path = sf.preset_defaults("Hard")
    assert out_dir.name == "maprando_hard"
    assert manifest.name == "manifest.json"
    assert settings_path.name == "hard_v123_settings.json"
    assert sf.rom_filename_for_seed(3, preset="Hard") == "maprando_hard_seed3.sfc"
    assert sf.rom_filename_for_seed(3, preset="Basic") == "maprando_basic_seed3.sfc"
    assert sf.split_label(1, preset="Hard") == "dev_hard"
    assert sf.split_label(11, preset="Hard") == "holdout_hard"

    if sf.DEFAULT_SETTINGS_PATH.is_file():
        built = sf.build_preset_settings("Hard")
        assert built["version"] == 123
        assert built["name"] == "Custom"
        sas = built["skill_assumption_settings"]
        assert sas["preset"] == "Hard"
        assert sas["resource_multiplier"] == pytest.approx(1.75)
        assert sum(1 for t in sas["tech_settings"] if t.get("enabled")) == 61
        assert sum(1 for n in sas["notable_settings"] if n.get("enabled")) == 38


def test_gym_hard_loadouts_and_cli_preset() -> None:
    for name in ("ice", "speed", "suitless", "hard_mid"):
        assert name in gym.LOADOUTS
    assert "Ice" in gym.LOADOUTS["ice"].beams
    assert "SpeedBooster" in gym.LOADOUTS["speed"].items
    assert "HiJump" in gym.LOADOUTS["speed"].items
    for name in ("suitless", "hard_mid"):
        lo = gym.LOADOUTS[name]
        assert "Gravity" not in lo.items
        assert "SpaceJump" not in lo.items
        assert {"Varia", "Morph", "Bombs", "HiJump", "SpeedBooster", "SpringBall", "Grapple", "XRayScope"} <= set(lo.items)
        assert {"Ice", "Charge"} <= set(lo.beams)


def test_bench_and_cli_preset_support(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert bench.default_manifest_for_preset("Basic") == bench.DEFAULT_MANIFEST_PATH
    assert bench.default_manifest_for_preset("Hard") == bench.DEFAULT_HARD_MANIFEST_PATH
    assert bench.default_manifest_for_preset("Medium") == bench.DEFAULT_MEDIUM_MANIFEST_PATH

    parser = bench.build_parser()
    ns = parser.parse_args(["--preset", "Hard", "--seeds", "1-5"])
    assert ns.preset == "Hard"
    ns_hard = parser.parse_args(["--hard"])
    assert ns_hard.hard is True

    # compare_reports flags Basic vs Hard preset mismatch
    cur = {"config": {"preset": "Hard", "steps": 10}, "totals": {}, "seeds": []}
    base = {"config": {"preset": "Basic", "steps": 10}, "totals": {}, "seeds": []}
    cmp = bench.compare_reports(cur, base)
    assert cmp["comparable"] is False
    assert any("preset" in m for m in cmp["config_mismatches"])

    # CLI __main__ parses --preset and temporarily sets MAPRANDO_PRESET
    seen_env: list[str | None] = []

    def _fake_run(*_a: Any, **_k: Any) -> Any:
        seen_env.append(os.environ.get("MAPRANDO_PRESET"))
        from types import SimpleNamespace

        return SimpleNamespace(
            stopped_reason="max_steps_reached",
            steps_executed=0,
            steps_requested=0,
            total_frames=0,
            rooms_visited=[],
            doors_discovered=0,
            items_collected=[],
            final_room_id=0x91F8,
            final_room_name="Landing Site",
            final_node_id=5,
            live_mode=False,
            execution_summary={},
            to_dict=lambda: {"ok": True},
        )

    monkeypatch.setattr(mr_cli, "run_blind_maprando", _fake_run)
    prev = os.environ.get("MAPRANDO_PRESET")
    rom = tmp_path / "dummy.sfc"
    rom.write_bytes(b"\x00" * 16)
    rc = mr_cli.main(["--rom", str(rom), "--preset", "Hard", "--steps", "0", "--json"])
    assert rc == 0
    assert seen_env == ["Hard"]
    assert os.environ.get("MAPRANDO_PRESET") == prev
