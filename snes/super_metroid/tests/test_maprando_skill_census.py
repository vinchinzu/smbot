"""Full Map Rando Basic + Intermediate (Medium) room/skill index & live ROM census tests.

Offline tests verify that all 261 rooms, all 579 incoming door pointers, all 14 Basic
(9 Implicit + 5 Basic) skills, all 17 Intermediate (Map Rando ``Medium``) skills, and
all 12 core Map Rando execution mechanics are indexed and mapped 1-to-1 to census probes.

ROM tests (``-m rom``) boot generated mock room save states on the real SNES emulator
and execute every single Basic skill, Intermediate skill, and core mechanic. Known
unimplemented gaps are marked ``xfail(strict=True)`` so implementing a missing skill
immediately flags ``XPASS`` for promotion into the passing baseline.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from retro_harness.env import read_state_bytes
from super_metroid import ram
from super_metroid.dev.common import make_search_env
from super_metroid.maprando import skill_index as si
from super_metroid.maprando.logic import TECH_CATALOG_PATH


# ---------------------------------------------------------------------------
# Offline index & contract tests
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def built_index() -> dict[str, Any]:
    return si.load_skill_index()


def test_skill_index_covers_all_261_rooms_and_incoming_door_ptrs(built_index: dict[str, Any]) -> None:
    summary = built_index["summary"]
    assert summary["roomCount"] == 261
    assert summary["roomsWithIncomingDoorPtr"] == 261
    assert summary["totalIncomingDoorPtrs"] >= 570
    assert set(summary["areaCounts"].keys()) == {
        "Brinstar",
        "Ceres Station",
        "Crateria",
        "Maridia",
        "Norfair",
        "Tourian",
        "Wrecked Ship",
    }
    assert summary["basicStratCount"] > 0
    assert summary["intermediateStratCount"] >= summary["basicStratCount"]

    rooms = built_index["rooms"]
    assert len(rooms) == 261
    seen_snes: set[int] = set()
    for room in rooms:
        rid = int(room["snesRoomId"])
        assert rid not in seen_snes
        seen_snes.add(rid)
        assert room["incomingDoorPtrs"], f"Room {room['name']} missing incoming door_ptr"
        assert room["intermediate"]["stratCount"] >= room["basic"]["stratCount"]


def test_skill_index_covers_all_basic_and_intermediate_techs(built_index: dict[str, Any]) -> None:
    tc = json.loads(TECH_CATALOG_PATH.read_text(encoding="utf-8"))
    expected_implicit = {t["name"] for t in tc["techs"] if t["maprandoDifficulty"] == "Implicit"}
    expected_basic = {t["name"] for t in tc["techs"] if t["maprandoDifficulty"] == "Basic"}
    expected_medium = {t["name"] for t in tc["techs"] if t["maprandoDifficulty"] == "Medium"}

    assert len(expected_implicit) == 9
    assert len(expected_basic) == 5
    assert len(expected_medium) == 17

    sc = built_index["summary"]["skillCounts"]
    assert sc["implicit"] == 9
    assert sc["basic"] == 5
    assert sc["medium"] == 17
    assert sc["total"] == 31

    indexed_by_tier: dict[str, set[str]] = {"Implicit": set(), "Basic": set(), "Medium": set()}
    for entry in built_index["skills"]:
        indexed_by_tier[entry["tier"]].add(entry["name"])
        assert entry["maprandoWired"] in ("wired", "partial", "unwired")
        assert entry["censusId"] in si.CENSUS_BY_ID

    assert indexed_by_tier["Implicit"] == expected_implicit
    assert indexed_by_tier["Basic"] == expected_basic
    assert indexed_by_tier["Medium"] == expected_medium


def test_every_skill_and_mechanic_has_valid_census_scenario(built_index: dict[str, Any]) -> None:
    incoming = si.load_incoming_door_ptrs()
    skill_ids = {s["censusId"] for s in built_index["skills"]}
    mech_ids = {m["censusId"] for m in built_index["mechanics"]}
    scenario_ids = {s.scenario_id for s in si.CENSUS_SCENARIOS}

    assert skill_ids <= scenario_ids
    assert mech_ids <= scenario_ids
    assert len(si.CENSUS_SCENARIOS) == len(skill_ids) + len(mech_ids) == 43

    rooms_by_id = {int(r["snesRoomId"]): r for r in built_index["rooms"]}
    for sc in si.CENSUS_SCENARIOS:
        assert sc.room_id in rooms_by_id, f"{sc.scenario_id}: unknown room 0x{sc.room_id:04X}"
        assert (sc.room_id, sc.entry_node_id) in incoming, (
            f"{sc.scenario_id}: missing incoming door_ptr for 0x{sc.room_id:04X}:n{sc.entry_node_id}"
        )
        assert sc.probe_name in si._PROBES, f"{sc.scenario_id}: unknown probe {sc.probe_name!r}"
        assert sc.expected_status in ("pass", "gap")


def test_priority_gaps_rank_basic_before_intermediate(built_index: dict[str, Any]) -> None:
    gaps = built_index["priorityGaps"]
    assert gaps, "Expected non-empty priorityGaps list for Map Rando bot"
    seen_intermediate = False
    for g in gaps:
        assert g["maprandoWired"] != "wired"
        if g["group"] == "intermediate":
            seen_intermediate = True
        else:
            assert not seen_intermediate, "Basic-group gaps must be ranked ahead of intermediate-group gaps"


def test_mock_loadout_rejects_unknown_item_and_beam() -> None:
    class _DummyEnv:
        pass

    with pytest.raises(ValueError, match="unknown item"):
        si.apply_mock_loadout(_DummyEnv(), si.MockLoadout(items=("FakeSuit",)))
    with pytest.raises(ValueError, match="unknown beam"):
        si.apply_mock_loadout(_DummyEnv(), si.MockLoadout(beams=("HyperFake",)))


# ---------------------------------------------------------------------------
# Live ROM census tests (Basic 14 + Intermediate 17 + Core Mechanics 12)
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def rom_census_env() -> Any:
    si.generate_census_saves(overwrite=False)
    env = make_search_env()
    try:
        yield env
    finally:
        env.close()


def _param(sc: si.CensusScenario) -> Any:
    if sc.expected_status == "gap":
        return pytest.param(
            sc,
            id=sc.scenario_id,
            marks=pytest.mark.xfail(strict=True, reason=sc.description),
        )
    return pytest.param(sc, id=sc.scenario_id)


_BASIC_PARAMS = [_param(s) for s in si.CENSUS_SCENARIOS if s.group == "basic"]
_INTERMEDIATE_PARAMS = [_param(s) for s in si.CENSUS_SCENARIOS if s.group == "intermediate"]
_MECHANIC_PARAMS = [_param(s) for s in si.CENSUS_SCENARIOS if s.group == "mechanics"]


@pytest.mark.rom
def test_rom_census_mock_saves_boot_cleanly(rom_census_env: Any) -> None:
    seen_slugs: set[str] = set()
    for sc in si.CENSUS_SCENARIOS:
        if sc.save_slug in seen_slugs:
            continue
        seen_slugs.add(sc.save_slug)
        path = si.save_path_for_scenario(sc)
        assert path.is_file(), f"Missing generated mock save {path}"
        rom_census_env.reset()
        rom_census_env.em.set_state(read_state_bytes(path))
        st = ram.parse_env_state(rom_census_env)
        assert int(st.room_id) == sc.room_id, f"{sc.save_slug}: room mismatch"
        assert int(st.game_state) == ram.GS_ORDINARY, f"{sc.save_slug}: not gs=8"
        assert int(st.health) > 0, f"{sc.save_slug}: dead save"
        assert 16 <= int(st.samus_x) < 60_000, f"{sc.save_slug}: wrapped/OOB samus_x={int(st.samus_x)}"
        assert 16 <= int(st.samus_y) < 60_000, f"{sc.save_slug}: wrapped/OOB samus_y={int(st.samus_y)}"


@pytest.mark.rom
@pytest.mark.parametrize("scenario", _BASIC_PARAMS)
def test_rom_skill_census_basic(rom_census_env: Any, scenario: si.CensusScenario) -> None:
    outcome = si.run_census_scenario(scenario, env=rom_census_env, auto_generate=True)
    assert outcome.passed, f"{scenario.scenario_id} [{outcome.actual_status}]: {outcome.detail}"


@pytest.mark.rom
@pytest.mark.parametrize("scenario", _INTERMEDIATE_PARAMS)
def test_rom_skill_census_intermediate(rom_census_env: Any, scenario: si.CensusScenario) -> None:
    outcome = si.run_census_scenario(scenario, env=rom_census_env, auto_generate=True)
    assert outcome.passed, f"{scenario.scenario_id} [{outcome.actual_status}]: {outcome.detail}"


@pytest.mark.rom
@pytest.mark.parametrize("scenario", _MECHANIC_PARAMS)
def test_rom_skill_census_mechanics(rom_census_env: Any, scenario: si.CensusScenario) -> None:
    outcome = si.run_census_scenario(scenario, env=rom_census_env, auto_generate=True)
    assert outcome.passed, f"{scenario.scenario_id} [{outcome.actual_status}]: {outcome.detail}"
