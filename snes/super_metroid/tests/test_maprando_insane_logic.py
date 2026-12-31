"""Tests for MapRandomizer v123b Insane+ preset parity, infrastructure, combat, and registry dispatch."""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import types
from typing import Any

import pytest

from super_metroid.maprando import (
    __main__ as mr_cli,
    bench,
    combat_adapter,
    gym,
    insane_registry,
    seed_factory as sf,
    skill_index as si,
)
from super_metroid.maprando.logic import (
    MAPRANDO_PRESETS_DIR,
    VALID_PRESETS,
    InventorySnapshot,
    RoomLogicIndex,
    _EvalCtx,
    load_skill_preset,
    normalize_preset_name,
    preset_rank,
    preset_slug,
)
from super_metroid.maprando.spoiler_guide import (
    detect_spoiler_preset,
    ready_boss_rooms_for_preset,
)
from super_metroid.maprando.world import ROOM_MOTHER_BRAIN, _sealed_boss_back_doors_for


@pytest.fixture(scope="module")
def insane_plus_logic() -> RoomLogicIndex:
    return RoomLogicIndex.load_preset("Insane+")


# ---------------------------------------------------------------------------
# 1. Exact v123b Preset Parity (Basic .. Insane+)
# ---------------------------------------------------------------------------


def test_all_ten_v123b_presets_match_json_and_embedded_fallbacks(tmp_path: Path) -> None:
    expected = (
        "Basic",
        "Medium",
        "Hard",
        "Very Hard",
        "Expert",
        "Expert+",
        "Extreme",
        "Extreme+",
        "Insane",
        "Insane+",
    )
    assert VALID_PRESETS == expected
    assert sf.VALID_PRESETS == expected

    # Aliases and slugs
    assert normalize_preset_name("very_hard") == "Very Hard"
    assert normalize_preset_name("expert_plus") == "Expert+"
    assert normalize_preset_name("extreme_plus") == "Extreme+"
    assert normalize_preset_name("insane_plus") == "Insane+"
    assert normalize_preset_name("INSANE+") == "Insane+"
    assert preset_slug("Insane+") == "insane_plus"
    assert preset_slug("Very Hard") == "very_hard"
    assert preset_rank("Basic") == 0
    assert preset_rank("Insane+") == 9
    with pytest.raises(ValueError):
        normalize_preset_name("UnknownPreset")

    for name in expected:
        from_json = load_skill_preset(name)
        from_emb = load_skill_preset(name, preset_dir=tmp_path)
        assert from_emb.preset == from_json.preset == name
        assert from_emb.resource_multiplier == pytest.approx(from_json.resource_multiplier)
        assert from_emb.shinespark_tiles == pytest.approx(from_json.shinespark_tiles)
        assert from_emb.heated_shinespark_tiles == pytest.approx(from_json.heated_shinespark_tiles)
        assert from_emb.speed_ball_tiles == pytest.approx(from_json.speed_ball_tiles)
        assert from_emb.shinecharge_leniency_frames == from_json.shinecharge_leniency_frames
        assert from_emb.farm_time_limit == pytest.approx(from_json.farm_time_limit)
        assert from_emb.gate_glitch_leniency == from_json.gate_glitch_leniency
        assert from_emb.door_stuck_leniency == from_json.door_stuck_leniency
        assert from_emb.bomb_into_cf_leniency == from_json.bomb_into_cf_leniency
        assert from_emb.jump_into_cf_leniency == from_json.jump_into_cf_leniency
        assert from_emb.flash_suit_distance == from_json.flash_suit_distance
        assert from_emb.blue_suit_distance == from_json.blue_suit_distance
        assert from_emb.spike_suit_leniency == from_json.spike_suit_leniency
        assert from_emb.spike_xmode_leniency == from_json.spike_xmode_leniency
        assert from_emb.spike_speed_keep_leniency == from_json.spike_speed_keep_leniency
        assert from_emb.elevator_cf_leniency == from_json.elevator_cf_leniency
        assert from_emb.crystal_spark_leniency == from_json.crystal_spark_leniency
        assert from_emb.escape_timer_multiplier == pytest.approx(from_json.escape_timer_multiplier)
        assert from_emb.phantoon_proficiency == pytest.approx(from_json.phantoon_proficiency)
        assert from_emb.draygon_proficiency == pytest.approx(from_json.draygon_proficiency)
        assert from_emb.ridley_proficiency == pytest.approx(from_json.ridley_proficiency)
        assert from_emb.botwoon_proficiency == pytest.approx(from_json.botwoon_proficiency)
        assert from_emb.mother_brain_proficiency == pytest.approx(from_json.mother_brain_proficiency)
        assert from_emb.enabled_techs == from_json.enabled_techs


def test_insane_plus_exact_parameters_techs_and_notables(insane_plus_logic: RoomLogicIndex) -> None:
    pc = insane_plus_logic.preset_config
    assert insane_plus_logic.preset == "Insane+"
    assert pc.shinespark_tiles == pytest.approx(13.0)
    assert pc.heated_shinespark_tiles == pytest.approx(14.0)
    assert pc.speed_ball_tiles == pytest.approx(15.0)
    assert pc.shinecharge_leniency_frames == 0
    assert pc.max_shinecharge_frames == 180
    assert pc.resource_multiplier == pytest.approx(1.0)
    assert pc.farm_time_limit == pytest.approx(240.0)
    assert pc.gate_glitch_leniency == 0
    assert pc.door_stuck_leniency == 0
    assert pc.bomb_into_cf_leniency == 1
    assert pc.jump_into_cf_leniency == 2
    assert pc.flash_suit_distance == 255
    assert pc.blue_suit_distance == 255
    assert pc.spike_suit_leniency == 0
    assert pc.spike_xmode_leniency == 0
    assert pc.spike_speed_keep_leniency == 0
    assert pc.elevator_cf_leniency == 2
    assert pc.crystal_spark_leniency == 1
    assert pc.escape_timer_multiplier == pytest.approx(1.03)
    assert pc.phantoon_proficiency == pytest.approx(1.0)
    assert pc.draygon_proficiency == pytest.approx(1.0)
    assert pc.ridley_proficiency == pytest.approx(1.0)
    assert pc.botwoon_proficiency == pytest.approx(1.0)
    assert pc.mother_brain_proficiency == pytest.approx(1.0)

    # Exact counts from Insane+.json
    assert len(insane_plus_logic.preset_techs) == 231
    assert len(insane_plus_logic.active_techs) == 240  # 231 + 9 Implicit
    if (MAPRANDO_PRESETS_DIR / "Insane+.json").is_file():
        assert len(insane_plus_logic.enabled_notables) == 432

    # Key Insane+ techs are enabled
    for tech in (
        "canCWJ",
        "canBootless2WideUWJ",
        "canHBJ",
        "canSpeedball",
        "canStutterWaterShineCharge",
        "canTemporaryBlue",
        "canSpikeSuit",
        "canSlopeSpark",
        "canCarryFlashSuit",
        "canCarryBlueSuit",
        "canXRayClimb",
        "canGrappleClip",
        "canGrappleTeleport",
        "canCrystalSpark",
        "canSuperSink",
        "canGMode",
        "canRMode",
        "canXMode",
        "canKago",
        "canExtendedMoondance",
    ):
        assert tech in insane_plus_logic.active_techs

    # Strats strictly expand over Hard
    hard_logic = RoomLogicIndex.load_preset("Hard")
    n_hard = sum(len(r.active_strats) for r in hard_logic.rooms.values())
    n_insane = sum(len(r.active_strats) for r in insane_plus_logic.rooms.values())
    assert n_insane > n_hard


def test_insane_plus_logic_requirements_flash_blue_suit_speedball_and_spark(
    insane_plus_logic: RoomLogicIndex,
) -> None:
    hard_logic = RoomLogicIndex.load_preset("Hard")
    inv_sb = InventorySnapshot(
        items=frozenset({"SpeedBooster", "Morph"}),
        energy=199,
        max_energy=199,
        reserve_energy=100,
    )
    ctx = _EvalCtx(inv_sb, frozenset(), frozenset({1}), 1, room_id=0x91F8, room_heated=False)
    ctx_hot = _EvalCtx(inv_sb, frozenset(), frozenset({1}), 1, room_id=0xA788, room_heated=True)

    # 13-tile shinespark / 14-tile heated shinespark / 15-tile speedball
    assert insane_plus_logic._eval_req({"canShineCharge": {"usedTiles": 13, "openEnd": 1}}, ctx).ok
    assert not hard_logic._eval_req({"canShineCharge": {"usedTiles": 13, "openEnd": 1}}, ctx).ok
    assert insane_plus_logic._eval_req({"canShineCharge": {"usedTiles": 14, "openEnd": 1}}, ctx_hot).ok
    assert not insane_plus_logic._eval_req({"canShineCharge": {"usedTiles": 13, "openEnd": 1}}, ctx_hot).ok
    assert insane_plus_logic._eval_req({"speedBall": {"length": 15, "openEnd": 1}}, ctx).ok
    assert not hard_logic._eval_req({"speedBall": {"length": 15, "openEnd": 1}}, ctx).ok
    assert insane_plus_logic._eval_req({"shineChargeFrames": 180}, ctx).ok

    # Flash Suit & Blue Suit: gain* requires tech+SpeedBooster; use*/have* require active suit flag
    for key in ("gainFlashSuit", "gainBlueSuit"):
        assert insane_plus_logic._eval_req({key: {}}, ctx).ok
        assert not hard_logic._eval_req({key: {}}, ctx).ok
    for key in ("useFlashSuit", "haveBlueSuit", "blueSuitShinecharge"):
        assert not insane_plus_logic._eval_req({key: {}}, ctx).ok
        assert not hard_logic._eval_req({key: {}}, ctx).ok
    inv_suits = inv_sb.with_flag("f_HaveFlashSuit").with_flag("f_HaveBlueSuit")
    ctx_suits = _EvalCtx(inv_suits, frozenset(), frozenset({1}), 1, room_id=0x91F8, room_heated=False)
    for key in ("useFlashSuit", "haveBlueSuit", "blueSuitShinecharge"):
        assert insane_plus_logic._eval_req({key: {}}, ctx_suits).ok
        assert not hard_logic._eval_req({key: {}}, ctx_suits).ok

    # Reverse Mother Brain back door (n1) unsealed in Insane+
    assert (ROOM_MOTHER_BRAIN, 1) not in _sealed_boss_back_doors_for(insane_plus_logic, inv_sb)


# ---------------------------------------------------------------------------
# 2. Combat, SpoilerGuide, SeedFactory, SkillIndex, Gym, Bench, CLI
# ---------------------------------------------------------------------------


def test_combat_insane_plus_proficiency_and_low_resource_bosses() -> None:
    assert combat_adapter.boss_proficiencies_for_preset("Insane+") == combat_adapter.INSANE_PLUS_BOSS_PROFICIENCIES
    assert combat_adapter.escape_timer_multiplier_for_preset("Insane+") == pytest.approx(1.03)
    assert combat_adapter.escape_timer_multiplier_for_preset("Hard") == pytest.approx(1.6)

    # Phantoon suitless 99 HP + Charge is ready on Insane+, blocked on Basic
    inv_ph = InventorySnapshot(items=frozenset({"Charge"}), energy=99, max_energy=99)
    assert combat_adapter.boss_readiness(combat_adapter.ROOM_PHANTOON, inv_ph, preset="Insane+").ready
    assert not combat_adapter.boss_readiness(combat_adapter.ROOM_PHANTOON, inv_ph, preset="Basic").ready

    # Suitless Draygon with Grapple at 199 HP is ready on Insane+, blocked on Basic
    inv_dg = InventorySnapshot(items=frozenset({"Grapple", "Morph"}), energy=199, max_energy=199)
    rd_dg = combat_adapter.boss_readiness(combat_adapter.ROOM_DRAYGON, inv_dg, preset="Insane+")
    assert rd_dg.ready and rd_dg.strategy == "draygon_grapple"
    assert not combat_adapter.boss_readiness(combat_adapter.ROOM_DRAYGON, inv_dg, preset="Basic").ready

    # Suitless Ridley with Charge+Plasma at 599 HP is ready on Insane+, blocked on Hard
    inv_rid = InventorySnapshot(items=frozenset({"Charge", "Plasma", "Morph"}), energy=599, max_energy=599)
    assert combat_adapter.boss_readiness(combat_adapter.ROOM_RIDLEY, inv_rid, preset="Insane+").ready
    assert not combat_adapter.boss_readiness(combat_adapter.ROOM_RIDLEY, inv_rid, preset="Hard").ready

    # Varia + Morph + Charge Ridley at 99 HP is ready on Insane+ (proficiency=1.0)
    inv_rid_low = InventorySnapshot(items=frozenset({"Varia", "Morph", "Charge"}), energy=99, max_energy=99)
    assert combat_adapter.boss_readiness(combat_adapter.ROOM_RIDLEY, inv_rid_low, preset="Insane+").ready
    assert combat_adapter.ROOM_RIDLEY in ready_boss_rooms_for_preset(inv_rid_low, preset="Insane+")

    # Suitless Golden Torizo with Charge+Wave at 299 HP is ready on Insane+
    inv_gt = InventorySnapshot(items=frozenset({"Charge", "Wave"}), energy=299, max_energy=299)
    assert combat_adapter.boss_readiness(combat_adapter.ROOM_GOLDEN_TORIZO, inv_gt, preset="Insane+").ready

    # Mother Brain at 301 HP + Varia + Charge + Ice + Morph + 10 Supers (3000 ammo_eq) ready on Insane+
    inv_mb = InventorySnapshot(
        items=frozenset({"Varia", "Charge", "Ice", "Morph"}),
        energy=301, max_energy=301, supers=10, max_supers=10,
    )
    assert combat_adapter.boss_readiness(combat_adapter.ROOM_MOTHER_BRAIN, inv_mb, preset="Insane+").ready


def test_detect_spoiler_preset_all_ten_escape_multipliers() -> None:
    expected_mults = [
        (3.6, "Basic"),
        (2.0, "Medium"),
        (1.6, "Hard"),
        (1.4, "Very Hard"),
        (1.25, "Expert"),
        (1.2, "Expert+"),
        (1.15, "Extreme"),
        (1.1, "Extreme+"),
        (1.06, "Insane"),
        (1.03, "Insane+"),
    ]
    for mult, preset_name in expected_mults:
        assert detect_spoiler_preset({"escape": {"difficulty_multiplier": mult}}) == preset_name
        assert (
            detect_spoiler_preset({"settings": {"skill_assumption_settings": {"preset": preset_name}}})
            == preset_name
        )


def test_seed_factory_bench_gym_skill_index_insane_plus_wiring() -> None:
    out_dir, manifest, settings_path = sf.preset_defaults("Insane+")
    assert out_dir.name == "maprando_insane_plus"
    assert manifest.name == "manifest.json"
    assert settings_path.name == "insane_plus_v123_settings.json"
    assert sf.rom_filename_for_seed(1, preset="Insane+") == "maprando_insane_plus_seed1.sfc"
    assert sf.split_label(1, preset="Insane+") == "dev_insane_plus"
    assert sf.split_label(11, preset="Insane+") == "holdout_insane_plus"

    if sf.DEFAULT_SETTINGS_PATH.is_file():
        built = sf.build_preset_settings("Insane+")
        assert built["version"] == 123
        assert built["name"] == "Custom"
        sas = built["skill_assumption_settings"]
        assert sas["preset"] == "Insane+"
        assert sas["resource_multiplier"] == pytest.approx(1.0)
        assert sas["shinespark_tiles"] == 13
        assert sas["heated_shinespark_tiles"] == 14
        assert sas["speed_ball_tiles"] == 15
        assert sas["escape_timer_multiplier"] == pytest.approx(1.03)
        assert sas["flash_suit_distance"] == 255
        assert sas["blue_suit_distance"] == 255
        assert sum(1 for t in sas["tech_settings"] if t.get("enabled")) == 231
        assert sum(1 for n in sas["notable_settings"] if n.get("enabled")) == 432

    # Bench defaults & CLI
    assert bench.default_manifest_for_preset("Insane+") == bench.DEFAULT_INSANE_PLUS_MANIFEST_PATH
    assert "dev_insane_plus" in bench.VALID_SEED_SETS
    assert "holdout_insane_plus" in bench.VALID_SEED_SETS
    parser = bench.build_parser()
    ns = parser.parse_args(["--insane-plus", "--seeds", "1-5"])
    assert ns.insane_plus is True

    # Gym Insane+ loadouts
    for lo_name in ("insane_low", "insane_mid", "insane_cf"):
        assert lo_name in gym.LOADOUTS
    for blo_name in ("insane_low", "insane_suitless"):
        assert blo_name in gym.BOSS_LOADOUTS

    # Skill index summary
    summary = si.build_preset_skill_summary("Insane+")
    assert summary["preset"] == "Insane+"
    assert summary["presetTechCount"] == 231
    assert summary["notableCount"] == 432
    assert summary["escapeTimerMultiplier"] == pytest.approx(1.03)

    # CLI __main__ parser accepts --preset Insane+
    cli_p = mr_cli.build_parser()
    cli_ns = cli_p.parse_args(["--rom", "dummy.sfc", "--preset", "Insane+"])
    assert normalize_preset_name(cli_ns.preset) == "Insane+"


# ---------------------------------------------------------------------------
# 3. Insane Registry Dispatcher Unit Tests (Clean Rollback + Resilient Import)
# ---------------------------------------------------------------------------


def test_insane_registry_dispatches_and_restores_on_miss(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, int, int]] = []

    mod_fail = types.ModuleType("super_metroid.maprando.insane_glitch_solvers")
    mod_fail.can_handle_insane_glitch = lambda room_id, **kw: room_id == 0x95FF  # type: ignore[attr-defined]

    def _fail_solver(session: Any, target_px: Any, **kw: Any) -> tuple[bool, int, str]:
        calls.append(("glitch", kw["room_id"], kw["jobs"]))
        session.frame += 10
        session.frames.extend([0] * 10)
        return False, 10, "miss"

    mod_fail.try_insane_glitch_solver = _fail_solver  # type: ignore[attr-defined]

    mod_ok = types.ModuleType("super_metroid.maprando.insane_movement_solvers")
    mod_ok.can_handle_insane_movement = lambda room_id, **kw: room_id == 0x95FF  # type: ignore[attr-defined]

    def _ok_solver(session: Any, target_px: Any, **kw: Any) -> tuple[bool, int, str]:
        calls.append(("movement", kw["room_id"], kw["jobs"]))
        session.frame += 42
        session.frames.extend([1] * 42)
        return True, 42, "moat_cwj"

    mod_ok.try_insane_movement_solver = _ok_solver  # type: ignore[attr-defined]

    monkeypatch.setitem(sys.modules, "super_metroid.maprando.insane_glitch_solvers", mod_fail)
    monkeypatch.setitem(sys.modules, "super_metroid.maprando.insane_movement_solvers", mod_ok)
    insane_registry._LOADED_MODULES.clear()

    class _FakeEm:
        def __init__(self) -> None:
            self.restores = 0

        def get_state(self) -> bytes:
            return b"SNAP0"

        def set_state(self, _blob: bytes) -> None:
            self.restores += 1

    class _FakeEnv:
        def __init__(self) -> None:
            self.em = _FakeEm()

    class _FakeSession:
        def __init__(self) -> None:
            self.env = _FakeEnv()
            self.frame = 5
            self.frames = [9, 9, 9, 9, 9]

        def sync_state(self) -> None:
            return None

    ses = _FakeSession()
    assert insane_registry.can_handle_insane(0x95FF, refresh=True)
    ok, frames, det = insane_registry.try_insane_solvers(
        ses, (100, 100), room_id=0x95FF, from_node=1, to_node=2, jobs=16,
    )
    assert ok is True
    assert frames == 42
    assert det == "insane_movement:moat_cwj"
    assert ses.env.em.restores == 1  # rolled back glitch miss before trying movement
    assert ses.frame == 47
    assert len(ses.frames) == 47
    assert calls == [("glitch", 0x95FF, 4), ("movement", 0x95FF, 4)]  # jobs clamped to 4
    insane_registry._LOADED_MODULES.clear()


def test_insane_registry_discovers_all_four_real_modules() -> None:
    insane_registry._LOADED_MODULES.clear()
    avail = set(insane_registry.available_insane_solvers(refresh=True))
    expected = {spec.tag for spec in insane_registry.INSANE_SOLVER_SPECS}
    assert avail == expected, f"Expected all 4 Insane+ solver modules {expected}, got {avail}"


@pytest.mark.parametrize("seed_idx", list(range(1, 11)))
def test_spoiler_guide_clears_dev_insane_plus_seeds_to_credits(
    seed_idx: int,
    insane_plus_logic: RoomLogicIndex,
) -> None:
    """Verify all 10 dev_insane_plus seeds (seed_1..10) reach Credits offline.

    NEVER reads holdout_insane_plus (seed_11..15) spoilers!
    """
    spoiler_path = Path(f"roms/maprando_insane_plus/seed_{seed_idx}/spoiler.json")
    if not spoiler_path.is_file():
        pytest.skip(f"Local {spoiler_path} not present")
    res = sf.verify_spoiler_offline(spoiler_path, logic=insane_plus_logic, preset="Insane+")
    assert res["spoiler_ok"] is True, f"Insane+ seed_{seed_idx} failed: {res}"
    assert res["credits"] is True
    assert res["objectives_ok"] is True
