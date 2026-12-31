"""Map Rando Basic & Intermediate (Medium) room/skill index, mock-save generator, and live ROM census.

Provides three reusable capabilities for the blind Map Rando bot:

1. **Room x Skill Index** (``build_skill_index`` / ``maps/maprando_skill_index.json``):
   Indexes all 261 rooms in ``refs/sm-json-data`` and all 31 Map Rando Basic
   (9 Implicit + 5 Basic) and Intermediate / ``Medium`` (17 Medium) skills plus
   12 core execution mechanics, recording per-room strats, techs used, incoming
   bank-``$83`` door pointers (all 579 entries), and current bot integration status.
2. **Generalized Room & Mock Save Generator** (``generate_room_mock_save``):
   Door-warps into any of the 261 rooms at any entry node on the vanilla ROM
   with an exact WRAM inventory/beam/ammo/energy/flag loadout and saves settled
   ``gs=8`` fixtures under ``custom_integrations/SuperMetroid-Snes/maprando_census/``.
3. **Full Live ROM Skill Census** (``run_skill_census`` / ``CENSUS_SCENARIOS``):
   Executes real SNES ROM probes across all 31 Basic + Intermediate skills and
   12 core Map Rando mechanics so baseline capabilities and real gaps stay measurable.
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import time
from typing import Any

from retro_harness.actions import buttons, idle_action
from retro_harness.env import read_state_bytes, write_state_bytes
from super_metroid import plm, ram
from super_metroid.combat.enemies.scan import enemies_from_ram
from super_metroid.dev.common import boot_from_state, door_warp, make_dev_env, make_search_env, place_samus
from super_metroid.maprando import combat_adapter, runner


def _reactive_nav() -> Any:
    from super_metroid.maprando import reactive_nav

    return reactive_nav


def _mr_skills() -> Any:
    from super_metroid.maprando import skills

    return skills
from super_metroid.maprando.logic import (
    CANONICAL_ITEMS,
    InventorySnapshot,
    RoomLogicIndex,
    SM_JSON_DATA_DIR,
    TECH_CATALOG_PATH,
    VALID_PRESETS,
    _EvalCtx,
    load_skill_preset,
    normalize_preset_name,
)
from super_metroid.paths import INTEGRATION_DIR, MAPS_DIR
from super_metroid.routes.controller_common import is_morph
from super_metroid.routes.skills import basic_moves, knockback, shinespark, walljump

SKILL_INDEX_PATH = MAPS_DIR / "maprando_skill_index.json"
SKILL_CENSUS_PATH = MAPS_DIR / "maprando_skill_census.json"
CENSUS_SAVES_DIR = INTEGRATION_DIR / "maprando_census"
CENSUS_MANIFEST_PATH = CENSUS_SAVES_DIR / "manifest.json"

BASIC_TIERS: frozenset[str] = frozenset({"Implicit", "Basic"})
INTERMEDIATE_TIERS: frozenset[str] = frozenset({"Implicit", "Basic", "Medium"})
INSANE_PLUS_TIERS: frozenset[str] = frozenset(
    {"Implicit", *VALID_PRESETS}
)
_ADDR_RESERVE_MODE = 0x09C0  # 0 = none/uninit, 1 = AUTO, 2 = MANUAL

_NORMAL_EC: frozenset[str] = frozenset({"comeInNormally", "comesThroughToilet", "comesInHeated"})
_MEDIUM_EC: frozenset[str] = _NORMAL_EC | frozenset(
    {
        "comeInRunning", "comeInJumping", "comeInShinecharging",
        "comeInShinecharged", "comeInWithSpark", "comeInGettingBlueSpeed",
    }
)
_NORMAL_XC: frozenset[str] = frozenset({"leaveNormally"})
_MEDIUM_XC: frozenset[str] = _NORMAL_XC | frozenset(
    {"leaveWithRunway", "leaveShinecharged", "leaveWithSpark", "leaveSpinning", "leaveSpaceJumping"}
)

_ITEM_NAME_TO_MASK: dict[str, int] = {
    "Varia": ram.VARIA_MASK, "SpringBall": ram.SPRING_BALL_MASK, "Morph": ram.MORPH_BALL_MASK,
    "ScrewAttack": ram.SCREW_ATTACK_MASK, "Gravity": ram.GRAVITY_MASK, "HiJump": ram.HI_JUMP_MASK,
    "SpaceJump": ram.SPACE_JUMP_MASK, "Bombs": ram.BOMBS_MASK, "SpeedBooster": ram.SPEED_BOOSTER_MASK,
    "Grapple": ram.GRAPPLE_MASK, "XRayScope": ram.XRAY_MASK,
}
_BEAM_NAME_TO_MASK: dict[str, int] = {
    "Wave": ram.WAVE_BEAM_MASK, "Ice": ram.ICE_BEAM_MASK, "Spazer": ram.SPAZER_BEAM_MASK,
    "Plasma": ram.PLASMA_BEAM_MASK, "Charge": ram.CHARGE_BEAM_MASK,
}
_BOOT_CANDIDATES: tuple[Path, ...] = (
    INTEGRATION_DIR / "natural_post_spore_spawn.state",
    INTEGRATION_DIR / "dev_b1_supers_natural.state",
    INTEGRATION_DIR / "dev_kpdr_red_tower.state",
    INTEGRATION_DIR / "dev_phantoon_entry.state",
    INTEGRATION_DIR / "dev_route_full.state",
)

# name -> (maprando_wired, maprando_surface, builder_surface)
_SKILL_SURFACES: dict[str, tuple[str, str, str]] = {
    # Implicit (9)
    "canDash": ("wired", "maprando.reactive_nav (B dash), maprando.runner", "routes.skills.basic_moves.dash"),
    "canStopOnADime": ("partial", "maprando.skills._stand_up / elevator align", "routes.skills.basic_moves.stop_on_a_dime"),
    "canTrivialMidAirMorph": ("partial", "maprando.reactive_nav morph overlay, beam chords", "routes.skills.basic_moves.mid_air_morph"),
    "canTurnaroundSpinJump": ("wired", "maprando.skills.climb_wall_jump_leg, reactive_nav", "routes.skills.walljump"),
    "canUseEnemies": ("partial", "combat.enemies.scan.enemies_from_ram, combat_adapter", "routes.skills.walljump.damage_boost_hold"),
    "canEscapeEnemyGrab": ("unwired", "", "routes.skills.knockback.escape_kb"),
    "canSpecialBeamAttack": ("unwired", "", ""),
    "canUseGrapple": ("partial", "maprando.skills.ensure_weapon_selected(GRAPPLE), pathfind cap", ""),
    "canTrivialUseFrozenEnemies": ("unwired", "", ""),
    # Basic (5)
    "canWallJump": ("wired", "maprando.skills.climb_wall_jump_leg", "routes.skills.walljump.walljump_once"),
    "canShinespark": ("unwired", "maprando.logic (planned only; unwired in runner)", "routes.skills.shinespark.charge_store_activate"),
    "canMidAirMorph": ("partial", "maprando.runner beam chords (D+A)", "routes.skills.basic_moves.mid_air_morph"),
    "canHeatRun": ("wired", "maprando.logic (heat budget), maprando.runner/reactive_nav", "routes.kpdr heat legs"),
    "canUseFrozenEnemies": ("unwired", "", ""),
    # Medium / Intermediate (17)
    "canPreciseWallJump": ("partial", "maprando.skills.climb_wall_jump_leg (beam fallback)", "routes.skills.walljump.precise_walljump_once"),
    "canConsecutiveWallJump": ("wired", "maprando.skills.climb_wall_jump_leg", "routes.skills.walljump.consecutive_walljumps"),
    "canHorizontalShinespark": ("unwired", "", "routes.skills.shinespark.activate_shinespark"),
    "canShinechargeMovement": ("unwired", "", "routes.skills.shinespark.charge_until_boost"),
    "canMidairShinespark": ("unwired", "", "routes.skills.shinespark.store_then_spin_unspin_activate"),
    "canCrouchJump": ("unwired", "", "routes.skills.basic_moves.crouch_jump"),
    "canDownGrab": ("unwired", "", "routes.skills.basic_moves.down_grab"),
    "canSpeedyJump": ("unwired", "", "routes.skills.basic_moves.speedy_jump"),
    "canCarefulJump": ("wired", "maprando.reactive_nav + maprando.runner beam search", "routes.skills.geometry"),
    "canIBJ": ("unwired", "", "routes.skills.morph_bomb.morph_bomb_hole_climb (hole-only)"),
    "canBombHorizontally": ("unwired", "", "routes.skills.morph_bomb.morph_roll_to_window (partial)"),
    "canSuitlessMaridia": ("partial", "rooms.pathfind (water caps), maprando.reactive_nav", ""),
    "canSpaceJumpWaterBounce": ("unwired", "", ""),
    "canDisableEquipment": ("unwired", "", ""),
    "canGravityJump": ("unwired", "", ""),
    "canSpringBallJumpMidAir": ("unwired", "", ""),
    "canAwakenZebes": ("wired", "maprando.runner (item pickup & event flag tracking)", "routes.continuous"),
}
SKILL_SURFACE_MAP: dict[str, dict[str, str]] = {
    k: {"maprando_wired": w, "maprando_surface": ms, "builder_surface": bs}
    for k, (w, ms, bs) in _SKILL_SURFACES.items()
}

# mech_id -> (display_name, maprando_wired, maprando_surface)
_MECHANIC_SURFACES: dict[str, tuple[str, str, str]] = {
    "mech_door_blue": ("Blue Door Unlock", "wired", "maprando.skills.open_locked_door_at_cap('blue')"),
    "mech_door_red": ("Red (Missile) Door Unlock", "wired", "maprando.skills.open_locked_door_at_cap('red')"),
    "mech_door_green": ("Green (Super) Door Unlock", "wired", "maprando.skills.open_locked_door_at_cap('green')"),
    "mech_door_yellow": ("Yellow (Power Bomb) Door Unlock", "wired", "maprando.skills.open_locked_door_at_cap('yellow')"),
    "mech_door_gray_clear": ("Gray Enemy-Locked Door Clear", "wired", "maprando.skills.clear_gray_door_room"),
    "mech_elevator_ride": ("Elevator Board & Ride", "wired", "maprando.skills.board_and_ride_elevator"),
    "mech_refill_station": ("Gunship / Refill Station Dock", "wired", "maprando.skills.use_refill_station"),
    "mech_morph_bomb_blocks": ("Morph + Bomb Block Tunneling", "partial", "maprando.reactive_nav bomb overlay + beam fallback"),
    "mech_space_jump_climb": ("Space Jump Vertical Traversal", "wired", "maprando.reactive_nav (Space Jump overlay)"),
    "mech_speed_booster_blocks": ("Speed Booster Block Break", "unwired", "rooms.pathfind cap only; no speed-block runner skill"),
    "mech_weapon_select": ("HUD Weapon Cycling & Cancel", "wired", "maprando.skills.ensure_weapon_selected"),
    "mech_boss_combat": ("Boss Readiness & Adaptive Combat", "wired", "maprando.combat_adapter.boss_readiness + play_boss_adaptive"),
}
MECHANIC_SURFACE_MAP: dict[str, dict[str, str]] = {
    k: {"name": n, "maprando_wired": w, "maprando_surface": ms}
    for k, (n, w, ms) in _MECHANIC_SURFACES.items()
}


# ---------------------------------------------------------------------------
# 1. Room x Skill Indexer (Basic + Intermediate / Medium)
# ---------------------------------------------------------------------------


def load_incoming_door_ptrs(sm_json_dir: Path = SM_JSON_DATA_DIR) -> dict[tuple[int, int], int]:
    """Map ``(target_snes_room_id, target_node_id) -> incoming bank-$83 door_ptr``."""
    mr_to_snes: dict[int, int] = {}
    node_addr: dict[tuple[int, int], int] = {}
    for path in sorted((sm_json_dir / "region").glob("**/*.json")):
        if path.name == "roomDiagrams.json":
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or "roomAddress" not in data or "nodes" not in data:
            continue
        mr_id = int(data["id"])
        mr_to_snes[mr_id] = int(data["roomAddress"], 16) & 0xFFFF
        for raw_node in data.get("nodes", ()):
            addr_raw = raw_node.get("nodeAddress")
            if addr_raw:
                node_addr[(mr_id, int(raw_node["id"]))] = int(str(addr_raw), 16) & 0xFFFF

    incoming: dict[tuple[int, int], int] = {}
    for path in sorted((sm_json_dir / "connection").glob("**/*.json")):
        for conn in json.loads(path.read_text(encoding="utf-8")).get("connections", ()):
            nodes = conn.get("nodes", ())
            if len(nodes) != 2:
                continue
            a_key = (int(nodes[0]["roomid"]), int(nodes[0]["nodeid"]))
            b_key = (int(nodes[1]["roomid"]), int(nodes[1]["nodeid"]))
            direction = str(conn.get("direction", "Bidirectional"))
            if a_key in node_addr and b_key[0] in mr_to_snes:
                incoming[(mr_to_snes[b_key[0]], b_key[1])] = node_addr[a_key]
            if direction == "Bidirectional" and b_key in node_addr and a_key[0] in mr_to_snes:
                incoming[(mr_to_snes[a_key[0]], a_key[1])] = node_addr[b_key]
    return incoming


def _extract_req_tokens(
    req: Any,
    *,
    helpers: Mapping[str, list[Any]],
    all_techs: Mapping[str, str],
    seen_helpers: frozenset[str] = frozenset(),
) -> tuple[set[str], set[str], set[str]]:
    techs: set[str] = set()
    items: set[str] = set()
    mechs: set[str] = set()
    if isinstance(req, str):
        if req in all_techs:
            techs.add(req)
        elif req in CANONICAL_ITEMS:
            items.add(req)
        elif req in helpers and req not in seen_helpers:
            st, si, sm = _extract_req_tokens(helpers[req], helpers=helpers, all_techs=all_techs, seen_helpers=seen_helpers | {req})
            techs |= st; items |= si; mechs |= sm
    elif isinstance(req, (list, tuple)):
        for elem in req:
            st, si, sm = _extract_req_tokens(elem, helpers=helpers, all_techs=all_techs, seen_helpers=seen_helpers)
            techs |= st; items |= si; mechs |= sm
    elif isinstance(req, dict):
        for key, val in req.items():
            if key in ("and", "or"):
                st, si, sm = _extract_req_tokens(val, helpers=helpers, all_techs=all_techs, seen_helpers=seen_helpers)
                techs |= st; items |= si; mechs |= sm
            elif key == "tech" and isinstance(val, str):
                techs.add(val)
            elif key == "helper" and isinstance(val, str) and val in helpers and val not in seen_helpers:
                st, si, sm = _extract_req_tokens(helpers[val], helpers=helpers, all_techs=all_techs, seen_helpers=seen_helpers | {val})
                techs |= st; items |= si; mechs |= sm
            elif key == "ammo" and isinstance(val, dict) and str(val.get("type", "")) in CANONICAL_ITEMS:
                items.add(str(val["type"]))
            elif key == "heatFrames":
                techs.add("canHeatRun"); mechs.add("heat_run")
            elif key == "shinespark":
                techs.add("canShinespark"); items.add("SpeedBooster"); mechs.add("shinespark")
            elif key in ("canShineCharge", "getBlueSpeed"):
                techs.add("canDash"); items.add("SpeedBooster"); mechs.add("speed_booster")
            elif key == "disableEquipment":
                techs.add("canDisableEquipment"); mechs.add("disable_equipment")
            elif key == "enemyKill":
                mechs.add("enemy_kill")
            elif key in ("acidFrames", "lavaFrames", "draygonElectricityFrames"):
                mechs.add("hazard_damage")
    return techs, items, mechs


def _make_tier_logic(
    allowed_tiers: frozenset[str],
    *,
    sm_json_dir: Path = SM_JSON_DATA_DIR,
    tech_catalog_path: Path = TECH_CATALOG_PATH,
) -> RoomLogicIndex:
    logic = RoomLogicIndex(sm_json_dir=sm_json_dir, tech_catalog_path=tech_catalog_path)
    tc_data = json.loads(tech_catalog_path.read_text(encoding="utf-8"))
    logic.basic_techs = frozenset(
        str(e["name"]) for e in tc_data.get("techs", ()) if e.get("maprandoDifficulty", "") in allowed_tiers
    )
    return logic


def _eval_strat_admissible(
    logic: RoomLogicIndex,
    reqs: Sequence[Any],
    *,
    all_obstacles: frozenset[str],
    all_door_ids: frozenset[int],
    from_node: int,
    ec: Mapping[str, Any] | None,
    xc: Mapping[str, Any] | None,
    allowed_ec: frozenset[str],
    allowed_xc: frozenset[str],
) -> bool:
    if ec and not (set(ec.keys()) <= allowed_ec):
        return False
    if xc and not (set(xc.keys()) <= allowed_xc):
        return False
    ctx = _EvalCtx(logic._max_basic_inv, all_obstacles, all_door_ids, from_node, ignore_obstacles=True)
    return logic._eval_and(reqs, ctx).ok


def build_skill_index(
    *,
    sm_json_dir: Path = SM_JSON_DATA_DIR,
    tech_catalog_path: Path = TECH_CATALOG_PATH,
) -> dict[str, Any]:
    """Build the complete Map Rando Basic + Intermediate (Medium) room & skill index."""
    tc_data = json.loads(tech_catalog_path.read_text(encoding="utf-8"))
    tech_meta: dict[str, dict[str, Any]] = {}
    diff_by_tech: dict[str, str] = {}
    for entry in tc_data.get("techs", ()):
        name = str(entry["name"])
        diff = str(entry.get("maprandoDifficulty", "Unlisted"))
        diff_by_tech[name] = diff
        if diff in INTERMEDIATE_TIERS:
            tech_meta[name] = entry

    basic_tech_set = frozenset(n for n, d in diff_by_tech.items() if d in BASIC_TIERS)
    medium_only_set = frozenset(n for n, d in diff_by_tech.items() if d == "Medium")
    interm_tech_set = basic_tech_set | medium_only_set

    basic_logic = _make_tier_logic(BASIC_TIERS, sm_json_dir=sm_json_dir, tech_catalog_path=tech_catalog_path)
    interm_logic = _make_tier_logic(INTERMEDIATE_TIERS, sm_json_dir=sm_json_dir, tech_catalog_path=tech_catalog_path)
    incoming_ptrs = load_incoming_door_ptrs(sm_json_dir)

    skill_basic_rooms: dict[str, set[int]] = defaultdict(set)
    skill_basic_strats: Counter[str] = Counter()
    skill_basic_ess_rooms: dict[str, set[int]] = defaultdict(set)
    skill_interm_rooms: dict[str, set[int]] = defaultdict(set)
    skill_interm_strats: Counter[str] = Counter()
    skill_interm_ess_rooms: dict[str, set[int]] = defaultdict(set)
    skill_room_strats: dict[str, Counter[int]] = defaultdict(Counter)
    mechanic_rooms: dict[str, set[int]] = defaultdict(set)

    rooms_out: list[dict[str, Any]] = []
    area_counts: Counter[str] = Counter()
    total_raw = total_basic = total_interm = 0

    for path in sorted((sm_json_dir / "region").glob("**/*.json")):
        if path.name == "roomDiagrams.json":
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or "roomAddress" not in data or "nodes" not in data:
            continue

        mr_id = int(data["id"])
        snes_id = int(data["roomAddress"], 16) & 0xFFFF
        room_name, area, subarea = str(data["name"]), str(data.get("area", "")), str(data.get("subarea", ""))
        area_counts[area] += 1
        mask = data.get("mapTileMask") or [[]]
        height_screens, width_screens = len(mask), (len(mask[0]) if mask else 0)
        heated = any(bool(e.get("heated")) for e in (data.get("roomEnvironments") or ()))

        nodes = data.get("nodes") or ()
        door_ids: list[int] = []
        item_ids: list[int] = []
        has_elevator = has_refill = has_boss = has_gray = has_water = False
        door_colors: set[str] = set()

        for rn in nodes:
            nid = int(rn["id"])
            ntype, nsub = str(rn.get("nodeType", "")), str(rn.get("nodeSubType", "")).lower()
            if ntype in ("door", "exit", "entrance"):
                door_ids.append(nid)
                if nsub == "elevator":
                    has_elevator = True
                elif nsub in ("blue", "red", "green", "yellow", "gray"):
                    door_colors.add(nsub)
                if nsub == "gray":
                    has_gray = True
            elif ntype == "item":
                item_ids.append(nid)
            elif ntype == "utility" and nsub in ("energy", "missile", "ship"):
                has_refill = True
            elif ntype == "boss" or (ntype == "event" and "boss" in nsub):
                has_boss = True
            if snes_id == 0x91F8 and nid == 5:
                has_refill = True
            if any(str(de.get("physics", "air")).lower() == "water" for de in (rn.get("doorEnvironments") or ())):
                has_water = True
            if any(str(lk.get("lockType", "")).lower() == "gameflag" for lk in (rn.get("locks") or ())):
                has_gray = True

        room_incoming = {
            str(nid): f"0x{incoming_ptrs[(snes_id, nid)]:04X}"
            for nid in sorted(door_ids) if (snes_id, nid) in incoming_ptrs
        }
        all_obstacles = frozenset(str(o["id"]) for o in data.get("obstacles", ()) if "id" in o)
        all_door_ids = frozenset(door_ids)

        b_cnt = i_cnt = i_self = i_carry = 0
        b_pairs: set[tuple[int, int]] = set()
        i_pairs: set[tuple[int, int]] = set()
        b_techs: set[str] = set(); b_ess: set[str] = set(); b_items: set[str] = set(); b_mechs: set[str] = set()
        i_med: set[str] = set(); i_all: set[str] = set(); i_ess: set[str] = set(); i_items: set[str] = set(); i_mechs: set[str] = set()

        raw_strats = data.get("strats") or ()
        total_raw += len(raw_strats)
        for rs in raw_strats:
            link = rs.get("link") or (0, 0)
            fn, tn = int(link[0]), int(link[1])
            reqs = tuple(rs.get("requires") or ())
            ec, xc = rs.get("entranceCondition"), rs.get("exitCondition")

            t_tok, it_tok, m_tok = _extract_req_tokens(reqs, helpers=basic_logic._helpers, all_techs=diff_by_tech)
            if ec and any(k in ec for k in ("comeInShinecharging", "comeInShinecharged", "comeInWithSpark")):
                t_tok.add("canShinechargeMovement")
            if xc and any(k in xc for k in ("leaveShinecharged", "leaveWithSpark")):
                t_tok.add("canShinechargeMovement")

            is_b = _eval_strat_admissible(
                basic_logic, reqs, all_obstacles=all_obstacles, all_door_ids=all_door_ids,
                from_node=fn, ec=ec, xc=xc, allowed_ec=_NORMAL_EC, allowed_xc=_NORMAL_XC,
            )
            is_i_self = _eval_strat_admissible(
                interm_logic, reqs, all_obstacles=all_obstacles, all_door_ids=all_door_ids,
                from_node=fn, ec=ec, xc=xc, allowed_ec=_NORMAL_EC, allowed_xc=_NORMAL_XC,
            )
            is_i = is_i_self or _eval_strat_admissible(
                interm_logic, reqs, all_obstacles=all_obstacles, all_door_ids=all_door_ids,
                from_node=fn, ec=ec, xc=xc, allowed_ec=_MEDIUM_EC, allowed_xc=_MEDIUM_XC,
            )

            if is_b:
                b_cnt += 1; b_pairs.add((fn, tn))
                ub = t_tok & basic_tech_set
                b_techs |= ub; b_items |= it_tok; b_mechs |= m_tok
                for t in ub:
                    skill_basic_rooms[t].add(snes_id); skill_basic_strats[t] += 1; skill_room_strats[t][snes_id] += 1
                    saved = basic_logic.basic_techs; basic_logic.basic_techs = saved - {t}
                    ok_without = _eval_strat_admissible(
                        basic_logic, reqs, all_obstacles=all_obstacles, all_door_ids=all_door_ids,
                        from_node=fn, ec=ec, xc=xc, allowed_ec=_NORMAL_EC, allowed_xc=_NORMAL_XC,
                    )
                    basic_logic.basic_techs = saved
                    if not ok_without:
                        b_ess.add(t); skill_basic_ess_rooms[t].add(snes_id)

            if is_i:
                i_cnt += 1
                if is_i_self:
                    i_self += 1
                else:
                    i_carry += 1
                i_pairs.add((fn, tn))
                ui = t_tok & interm_tech_set
                i_all |= ui; i_med |= ui & medium_only_set; i_items |= it_tok; i_mechs |= m_tok
                for t in ui:
                    skill_interm_rooms[t].add(snes_id); skill_interm_strats[t] += 1
                    if t in medium_only_set:
                        skill_room_strats[t][snes_id] += 1
                    saved = interm_logic.basic_techs; interm_logic.basic_techs = saved - {t}
                    ok_without = _eval_strat_admissible(
                        interm_logic, reqs, all_obstacles=all_obstacles, all_door_ids=all_door_ids,
                        from_node=fn, ec=ec, xc=xc, allowed_ec=_MEDIUM_EC, allowed_xc=_MEDIUM_XC,
                    )
                    interm_logic.basic_techs = saved
                    if not ok_without:
                        i_ess.add(t); skill_interm_ess_rooms[t].add(snes_id)

        total_basic += b_cnt; total_interm += i_cnt
        for col, mid in (("blue", "mech_door_blue"), ("red", "mech_door_red"), ("green", "mech_door_green"), ("yellow", "mech_door_yellow")):
            if col in door_colors:
                mechanic_rooms[mid].add(snes_id)
        if has_gray: mechanic_rooms["mech_door_gray_clear"].add(snes_id)
        if has_elevator: mechanic_rooms["mech_elevator_ride"].add(snes_id)
        if has_refill: mechanic_rooms["mech_refill_station"].add(snes_id)
        if "Bombs" in i_items or "PowerBomb" in i_items: mechanic_rooms["mech_morph_bomb_blocks"].add(snes_id)
        if "SpaceJump" in i_items or height_screens >= 2: mechanic_rooms["mech_space_jump_climb"].add(snes_id)
        if "SpeedBooster" in i_items or "speed_booster" in i_mechs: mechanic_rooms["mech_speed_booster_blocks"].add(snes_id)
        if {"Missile", "Super", "PowerBomb", "Grapple"} & i_items: mechanic_rooms["mech_weapon_select"].add(snes_id)
        if has_boss or snes_id in combat_adapter.BOSS_ROOM_MAP: mechanic_rooms["mech_boss_combat"].add(snes_id)

        rooms_out.append({
            "maprandoId": mr_id, "snesRoomId": snes_id, "snesRoomIdHex": f"0x{snes_id:04X}",
            "name": room_name, "area": area, "subarea": subarea,
            "refPath": str(path.relative_to(sm_json_dir)),
            "widthScreens": width_screens, "heightScreens": height_screens,
            "heated": heated, "hasWater": has_water, "nodeCount": len(nodes),
            "doorNodeIds": sorted(door_ids), "itemNodeIds": sorted(item_ids),
            "doorColors": sorted(door_colors), "hasElevator": has_elevator,
            "hasRefill": has_refill, "hasBoss": has_boss or snes_id in combat_adapter.BOSS_ROOM_MAP,
            "hasGrayDoor": has_gray, "incomingDoorPtrs": room_incoming, "rawStratCount": len(raw_strats),
            "basic": {
                "stratCount": b_cnt, "nodePairs": len(b_pairs), "techsUsed": sorted(b_techs),
                "essentialTechs": sorted(b_ess), "itemsUsed": sorted(b_items), "mechanics": sorted(b_mechs),
            },
            "intermediate": {
                "stratCount": i_cnt, "selfContainedStratCount": i_self, "carryInStratCount": i_carry,
                "deltaOverBasic": i_cnt - b_cnt, "nodePairs": len(i_pairs),
                "mediumTechsUsed": sorted(i_med), "allTechsUsed": sorted(i_all),
                "essentialTechs": sorted(i_ess), "itemsUsed": sorted(i_items), "mechanics": sorted(i_mechs),
            },
        })

    rooms_by_id = {r["snesRoomId"]: r for r in rooms_out}
    rooms_out.sort(key=lambda r: (r["area"], r["subarea"], r["maprandoId"]))

    tier_order = {"Implicit": 0, "Basic": 1, "Medium": 2}
    skills_out: list[dict[str, Any]] = []
    for name, meta in sorted(tech_meta.items(), key=lambda kv: (tier_order[kv[1]["maprandoDifficulty"]], int(kv[1]["id"]))):
        tier = str(meta["maprandoDifficulty"])
        group = "basic" if tier in BASIC_TIERS else "intermediate"
        surf = SKILL_SURFACE_MAP.get(name, {})
        top_rooms = [
            {"snesRoomIdHex": f"0x{rid:04X}", "name": rooms_by_id[rid]["name"], "area": rooms_by_id[rid]["area"], "strats": cnt}
            for rid, cnt in skill_room_strats[name].most_common(8) if rid in rooms_by_id
        ]
        skills_out.append({
            "id": int(meta["id"]), "name": name, "tier": tier, "group": group,
            "category": str(meta.get("category", "")), "parent": meta.get("parent"),
            "techRequires": list(meta.get("techRequires") or ()), "otherRequires": list(meta.get("otherRequires") or ()),
            "note": str(meta.get("note", "")), "url": str(meta.get("url", "")),
            "basicRoomCount": len(skill_basic_rooms[name]), "basicStratCount": int(skill_basic_strats[name]),
            "basicEssentialRoomCount": len(skill_basic_ess_rooms[name]),
            "intermediateRoomCount": len(skill_interm_rooms[name]), "intermediateStratCount": int(skill_interm_strats[name]),
            "intermediateEssentialRoomCount": len(skill_interm_ess_rooms[name]),
            "sampleRooms": top_rooms,
            "maprandoWired": surf.get("maprando_wired", "unwired"),
            "maprandoSurface": surf.get("maprando_surface", ""),
            "builderSurface": surf.get("builder_surface", ""),
            "censusId": f"skill_{name}",
        })

    mechanics_out = [
        {
            "id": mid, "name": surf["name"], "roomCount": len(mechanic_rooms[mid]),
            "maprandoWired": surf["maprando_wired"], "maprandoSurface": surf["maprando_surface"],
            "censusId": mid,
            "sampleRooms": [
                {"snesRoomIdHex": f"0x{rid:04X}", "name": rooms_by_id[rid]["name"]}
                for rid in sorted(mechanic_rooms[mid])[:6] if rid in rooms_by_id
            ],
        }
        for mid, surf in MECHANIC_SURFACE_MAP.items()
    ]

    priority_gaps = sorted(
        [s for s in skills_out if s["maprandoWired"] != "wired"],
        key=lambda s: (0 if s["group"] == "basic" else 1, -s["basicRoomCount"], -s["intermediateRoomCount"], s["name"]),
    )

    return {
        "schemaVersion": 1,
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "tierMapping": {
            "basic": ["Implicit", "Basic"],
            "intermediate": ["Implicit", "Basic", "Medium"],
            "note": "Map Rando labels the tier above Basic as 'Medium'; this index maps Intermediate = Map Rando Medium.",
        },
        "summary": {
            "roomCount": len(rooms_out),
            "roomsWithIncomingDoorPtr": sum(1 for r in rooms_out if r["incomingDoorPtrs"]),
            "totalIncomingDoorPtrs": len(incoming_ptrs),
            "areaCounts": dict(sorted(area_counts.items())),
            "rawStratCount": total_raw,
            "basicStratCount": total_basic,
            "intermediateStratCount": total_interm,
            "intermediateDeltaStrats": total_interm - total_basic,
            "skillCounts": {
                "total": len(skills_out),
                "implicit": sum(1 for s in skills_out if s["tier"] == "Implicit"),
                "basic": sum(1 for s in skills_out if s["tier"] == "Basic"),
                "medium": sum(1 for s in skills_out if s["tier"] == "Medium"),
                "basicGroupTotal": sum(1 for s in skills_out if s["group"] == "basic"),
                "intermediateGroupTotal": sum(1 for s in skills_out if s["group"] == "intermediate"),
            },
            "maprandoWiring": {
                "all": dict(Counter(s["maprandoWired"] for s in skills_out)),
                "basicGroup": dict(Counter(s["maprandoWired"] for s in skills_out if s["group"] == "basic")),
                "intermediateGroup": dict(Counter(s["maprandoWired"] for s in skills_out if s["group"] == "intermediate")),
            },
            "mechanicCount": len(mechanics_out),
        },
        "priorityGaps": [
            {
                "name": s["name"], "tier": s["tier"], "group": s["group"],
                "maprandoWired": s["maprandoWired"], "basicRoomCount": s["basicRoomCount"],
                "intermediateRoomCount": s["intermediateRoomCount"], "builderSurface": s["builderSurface"],
            }
            for s in priority_gaps
        ],
        "skills": skills_out,
        "mechanics": mechanics_out,
        "rooms": rooms_out,
    }


def write_skill_index(out_path: Path = SKILL_INDEX_PATH) -> tuple[Path, dict[str, Any]]:
    payload = build_skill_index()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return out_path, payload


def load_skill_index(path: Path = SKILL_INDEX_PATH) -> dict[str, Any]:
    if not path.is_file():
        _, payload = write_skill_index(path)
        return payload
    return json.loads(path.read_text(encoding="utf-8"))


def build_preset_skill_summary(preset: str = "Insane+") -> dict[str, Any]:
    """Summarize all active techs, notables, and strats for any v123b preset (Basic .. Insane+)."""
    canonical = normalize_preset_name(preset)
    logic = RoomLogicIndex.load_preset(canonical)
    pc = load_skill_preset(canonical)
    return {
        "preset": canonical,
        "presetTechCount": len(logic.preset_techs),
        "activeTechCount": len(logic.active_techs),
        "notableCount": len(logic.enabled_notables),
        "roomCount": len(logic.rooms),
        "activeStratCount": sum(len(r.active_strats) for r in logic.rooms.values()),
        "resourceMultiplier": pc.resource_multiplier,
        "shinesparkTiles": pc.shinespark_tiles,
        "heatedShinesparkTiles": pc.heated_shinespark_tiles,
        "speedBallTiles": pc.speed_ball_tiles,
        "escapeTimerMultiplier": pc.escape_timer_multiplier,
        "flashSuitDistance": pc.flash_suit_distance,
        "blueSuitDistance": pc.blue_suit_distance,
        "bossProficiencies": {
            "phantoon": pc.phantoon_proficiency,
            "draygon": pc.draygon_proficiency,
            "ridley": pc.ridley_proficiency,
            "botwoon": pc.botwoon_proficiency,
            "mother_brain": pc.mother_brain_proficiency,
        },
        "enabledTechs": sorted(logic.preset_techs),
    }


# ---------------------------------------------------------------------------
# 2. Generalized Room & Mock Save State Generator
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class MockLoadout:
    items: tuple[str, ...] = ()
    beams: tuple[str, ...] = ()
    energy: int = 99
    max_energy: int = 99
    reserve_energy: int = 0
    max_reserve_energy: int = 0
    missiles: int = 0
    max_missiles: int = 0
    supers: int = 0
    max_supers: int = 0
    power_bombs: int = 0
    max_power_bombs: int = 0
    selected_weapon: int = 0
    zebes_awake: bool = True
    boss_bits: tuple[tuple[int, int], ...] = ()
    clear_item_bits: bool = True
    clear_door_bits: bool = False
    place_xy: tuple[int, int] | None = None
    facing: str | None = None
    reserve_mode: int | None = None


def _default_boot_state() -> Path:
    for candidate in _BOOT_CANDIDATES:
        if candidate.is_file():
            return candidate
    raise FileNotFoundError("No vanilla base save state found under custom_integrations/SuperMetroid-Snes/")


def apply_mock_loadout(env: Any, loadout: MockLoadout) -> None:
    """Write an exact, deterministic inventory/resource/flag state into WRAM (stock env)."""
    item_mask = 0
    for name in loadout.items:
        if name not in _ITEM_NAME_TO_MASK:
            raise ValueError(f"unknown item in MockLoadout: {name!r}")
        item_mask |= _ITEM_NAME_TO_MASK[name]
    beam_mask = 0
    for name in loadout.beams:
        if name not in _BEAM_NAME_TO_MASK:
            raise ValueError(f"unknown beam in MockLoadout: {name!r}")
        beam_mask |= _BEAM_NAME_TO_MASK[name]

    ram.write_wram_u16(env, ram.ADDR_COLLECTED_ITEMS, item_mask)
    ram.write_wram_u16(env, ram.ADDR_EQUIPPED_ITEMS, item_mask)
    ram.write_wram_u16(env, ram.ADDR_COLLECTED_BEAMS, beam_mask)
    ram.write_wram_u16(env, ram.ADDR_EQUIPPED_BEAMS, beam_mask)

    max_e = max(99, int(loadout.max_energy), int(loadout.energy))
    ram.write_wram_u16(env, ram.ADDR_MAX_HEALTH, max_e)
    ram.write_wram_u16(env, ram.ADDR_HEALTH, min(max_e, max(1, int(loadout.energy))))
    max_r = max(int(loadout.max_reserve_energy), int(loadout.reserve_energy))
    ram.write_wram_u16(env, ram.ADDR_MAX_RESERVE_HEALTH, max_r)
    ram.write_wram_u16(env, ram.ADDR_RESERVE_HEALTH, min(max_r, max(0, int(loadout.reserve_energy))))
    if loadout.reserve_mode is not None:
        ram.write_wram_u16(env, _ADDR_RESERVE_MODE, int(loadout.reserve_mode))

    max_m = max(int(loadout.max_missiles), int(loadout.missiles))
    max_s = max(int(loadout.max_supers), int(loadout.supers))
    max_pb = max(int(loadout.max_power_bombs), int(loadout.power_bombs))
    ram.write_wram_u16(env, ram.ADDR_MAX_MISSILES, max_m)
    ram.write_wram_u16(env, ram.ADDR_MISSILES, min(max_m, max(0, int(loadout.missiles))))
    ram.write_wram_u16(env, ram.ADDR_MAX_SUPER_MISSILES, max_s)
    ram.write_wram_u16(env, ram.ADDR_SUPER_MISSILES, min(max_s, max(0, int(loadout.supers))))
    ram.write_wram_u16(env, ram.ADDR_MAX_POWER_BOMBS, max_pb)
    ram.write_wram_u16(env, ram.ADDR_POWER_BOMBS, min(max_pb, max(0, int(loadout.power_bombs))))
    ram.write_wram_u16(env, ram.ADDR_SELECTED_ITEM, int(loadout.selected_weapon))

    wram7e = ram.read_bank7e_wram(env)
    ev0 = int(wram7e[ram.ADDR_EVENT_FLAGS])
    ram.write_wram_u8(env, ram.ADDR_EVENT_FLAGS, (ev0 | 0x01) if loadout.zebes_awake else (ev0 & ~0x01))

    for area_idx in range(8):
        ram.write_wram_u8(env, ram.ADDR_BOSS_BITS + area_idx, 0)
    for area_idx, bit_mask in loadout.boss_bits:
        cur = int(ram.read_bank7e_wram(env)[ram.ADDR_BOSS_BITS + area_idx])
        ram.write_wram_u8(env, ram.ADDR_BOSS_BITS + area_idx, (cur | bit_mask) & 0xFF)

    if loadout.clear_item_bits:
        for off in range(32):
            ram.write_wram_u8(env, ram.ADDR_ITEM_BITS + off, 0)
    if loadout.clear_door_bits:
        for off in range(32):
            ram.write_wram_u8(env, ram.ADDR_DOOR_BITS + off, 0)


def _clear_kinematics(env: Any, *, facing: str | None = None) -> None:
    for addr in (
        ram.ADDR_VELOCITY_X, ram.ADDR_VELOCITY_X_SUB, ram.ADDR_MOMENTUM_X, ram.ADDR_MOMENTUM_X_SUB,
        ram.ADDR_VELOCITY_Y, ram.ADDR_VELOCITY_Y_SUB, ram.ADDR_SPEED_COUNTER, ram.ADDR_SPEED_FLAG,
        ram.ADDR_SHINESPARK_TIMER, ram.ADDR_INVINCIBILITY_TIMER, ram.ADDR_KNOCKBACK_TIMER,
    ):
        ram.write_wram_u16(env, addr, 0)
    if facing == "right":
        ram.write_wram_u16(env, ram.ADDR_SAMUS_POSE, 1)
    elif facing == "left":
        ram.write_wram_u16(env, ram.ADDR_SAMUS_POSE, 2)


def generate_room_mock_save(
    room_id: int,
    entry_node_id: int,
    *,
    loadout: MockLoadout = MockLoadout(),
    out_path: Path,
    env: Any | None = None,
    incoming_ptrs: Mapping[tuple[int, int], int] | None = None,
    boot_state: Path | None = None,
    settle_idle_frames: int = 12,
) -> dict[str, Any]:
    """Warp into any of the 261 rooms at ``entry_node_id`` with ``loadout`` and save ``.state``."""
    ptrs = incoming_ptrs if incoming_ptrs is not None else load_incoming_door_ptrs()
    key = (int(room_id) & 0xFFFF, int(entry_node_id))
    if key not in ptrs:
        raise KeyError(f"No incoming door_ptr found for room=0x{key[0]:04X} node={key[1]}")
    door_ptr = ptrs[key]

    owns_env = env is None
    if owns_env:
        env = make_dev_env()
    try:
        boot_from_state(env, boot_state or _default_boot_state(), settle_frames=2)
        apply_mock_loadout(env, loadout)
        st = door_warp(env, door_ptr, settle_frames=900, expected_room=key[0])
        if int(st.room_id) != key[0] or int(st.game_state) != ram.GS_ORDINARY:
            raise RuntimeError(
                f"door_warp failed for 0x{key[0]:04X}:n{key[1]} ptr=0x{door_ptr:04X}: "
                f"landed 0x{int(st.room_id):04X} gs={int(st.game_state)}"
            )

        apply_mock_loadout(env, loadout)
        if loadout.place_xy is not None:
            place_samus(env, int(loadout.place_xy[0]), int(loadout.place_xy[1]), camera=True)
            _clear_kinematics(env, facing=loadout.facing)
        else:
            # Automatically unwrap door-shell spawns (x > 60000 or embedded in room edge walls).
            cd = ram.read_room_clipdata(env)
            w_px = max(256, int(cd.width) * 16) if cd.width else 256
            h_px = max(256, int(cd.height) * 16) if cd.height else 256
            sx, sy = int(st.samus_x), int(st.samus_y)
            fixed_x, fixed_y = sx, sy
            auto_facing = loadout.facing
            if sx > 60_000 or sx < 24:
                fixed_x = 56
                auto_facing = auto_facing or "right"
            elif sx >= w_px - 24:
                fixed_x = max(56, w_px - 56)
                auto_facing = auto_facing or "left"
            if sy > 60_000 or sy < 24:
                fixed_y = 72
            elif sy >= h_px - 16:
                fixed_y = max(72, h_px - 48)
            if (fixed_x, fixed_y) != (sx, sy):
                place_samus(env, fixed_x, fixed_y, camera=True)
                _clear_kinematics(env, facing=auto_facing)
            elif loadout.facing is not None:
                _clear_kinematics(env, facing=loadout.facing)

        idle = idle_action()
        max_settle = max(45 if loadout.place_xy is not None else settle_idle_frames, settle_idle_frames)
        for f in range(max_settle):
            env.step(idle)
            st = ram.parse_env_state(env)
            if f >= settle_idle_frames and int(st.vertical_direction) == 0 and int(st.velocity_y) == 0:
                break
        if loadout.facing is not None:
            _clear_kinematics(env, facing=loadout.facing)
            env.step(idle)
        max_e = max(99, int(loadout.max_energy), int(loadout.energy))
        ram.write_wram_u16(env, ram.ADDR_HEALTH, min(max_e, max(1, int(loadout.energy))))
        st = ram.parse_env_state(env)
        if int(st.room_id) != key[0] or int(st.game_state) != ram.GS_ORDINARY or int(st.health) <= 0:
            raise RuntimeError(f"mock save unstable for 0x{key[0]:04X}:n{key[1]} gs={int(st.game_state)} hp={int(st.health)}")

        blob = env.em.get_state()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        write_state_bytes(out_path, blob)
        return {
            "statePath": str(out_path.relative_to(INTEGRATION_DIR)) if out_path.is_relative_to(INTEGRATION_DIR) else str(out_path),
            "roomId": key[0], "roomIdHex": f"0x{key[0]:04X}", "entryNodeId": key[1],
            "doorPtrHex": f"0x{door_ptr:04X}", "samusX": int(st.samus_x), "samusY": int(st.samus_y),
            "pose": int(st.pose), "health": int(st.health), "maxHealth": int(st.max_health),
            "items": list(loadout.items), "beams": list(loadout.beams),
            "missiles": int(st.missiles), "supers": int(st.super_missiles), "powerBombs": int(st.power_bombs),
            "sha256": hashlib.sha256(blob).hexdigest(),
        }
    finally:
        if owns_env:
            env.close()


# ---------------------------------------------------------------------------
# 3. Full Live ROM Skill & Mechanic Census (43 scenarios)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class CensusOutcome:
    scenario_id: str
    skill_name: str
    tier: str
    group: str
    room_id: int
    room_name: str
    expected_status: str
    actual_status: str
    passed: bool
    maprando_wired: str
    frames: int
    wall_s: float
    bot_surface: str
    detail: str


@dataclass(frozen=True)
class CensusScenario:
    scenario_id: str
    skill_name: str
    tier: str
    group: str
    room_id: int
    room_name: str
    entry_node_id: int
    save_slug: str
    loadout: MockLoadout
    expected_status: str
    probe_name: str
    description: str


def _probe_dash(session: runner.MapRandoSession, _s: CensusScenario) -> tuple[bool, str]:
    x0 = int(session.state.samus_x)
    basic_moves.dash(session, direction="RIGHT", frames=32)
    dx = int(session.state.samus_x) - x0
    vx, mx = int(session.state.velocity_x), int(getattr(session.state, "momentum_x", 0))
    ok = dx >= 48 and (vx >= 1 or mx >= 1)
    return ok, f"dx={dx}px vx={vx} mx={mx} sc={int(session.state.speed_counter)}"


def _probe_stop_on_a_dime(session: runner.MapRandoSession, _s: CensusScenario) -> tuple[bool, str]:
    basic_moves.dash(session, direction="RIGHT", frames=28)
    spd_before = int(session.state.velocity_x) + int(getattr(session.state, "momentum_x", 0))
    basic_moves.stop_on_a_dime(session, frames=10, aim="UP")
    spd_after = int(session.state.velocity_x) + int(getattr(session.state, "momentum_x", 0))
    ok = spd_before >= 1 and spd_after == 0
    return ok, f"spd:{spd_before}->{spd_after}"


def _probe_mid_air_morph(session: runner.MapRandoSession, _s: CensusScenario) -> tuple[bool, str]:
    for _ in range(10):
        session.step(buttons("A"), "jump")
    vd_before = int(session.state.vertical_direction)
    basic_moves.mid_air_morph(session)
    morphed = is_morph(int(session.state.pose))
    ok = morphed and vd_before != 0
    return ok, f"morphed={morphed} vd_before={vd_before} pose=0x{int(session.state.pose):02X}"


def _probe_turnaround_spin_jump(session: runner.MapRandoSession, _s: CensusScenario) -> tuple[bool, str]:
    # 3 frames of horizontal run establish momentum so pressing A enters spin-jump (mt == 3).
    for _ in range(3):
        session.step(buttons("RIGHT", "B"), "run_start")
    saw_spin = False
    for _ in range(14):
        session.step(buttons("RIGHT", "A", "B"), "spin_right")
        if int(session.state.movement_type) == 3:
            saw_spin = True
    x_peak = int(session.state.samus_x)
    for _ in range(20):
        session.step(buttons("LEFT", "A"), "turn_left")
        if int(session.state.movement_type) == 3:
            saw_spin = True
    x_end = int(session.state.samus_x)
    return bool(saw_spin and x_end < x_peak), f"saw_spin={saw_spin} x_peak={x_peak} x_end={x_end} dx={x_end - x_peak}"


def _probe_use_enemies(session: runner.MapRandoSession, _s: CensusScenario) -> tuple[bool, str]:
    for _ in range(20):
        session.step(idle_action(), "wait_spawn")
    enemies = enemies_from_ram(session.env.get_ram())
    sample = [(hex(e.enemy_id), e.x, e.y, e.hp) for e in enemies[:3]]
    return len(enemies) >= 1, f"enemies={len(enemies)} sample={sample}"


def _probe_escape_enemy_grab(session: runner.MapRandoSession, _s: CensusScenario) -> tuple[bool, str]:
    x0 = int(session.state.samus_x)
    knockback.escape_kb(session, label="census_kb", prefer="RIGHT", run_frames=8, spin_frames=14)
    dx = abs(int(session.state.samus_x) - x0)
    return bool(dx >= 16 and int(session.state.health) > 0), f"escape_kb dx={dx}px hp={int(session.state.health)}"


def _probe_wall_jump(session: runner.MapRandoSession, _s: CensusScenario) -> tuple[bool, str]:
    x0, y0 = int(session.state.samus_x), int(session.state.samus_y)
    target = (1640, 1020)
    ok, frames, reason = _mr_skills().climb_wall_jump_leg(
        session, guide=[(x0, y0), (1608, 1080), target], target_px=target, goal_kind="region",
        width=48, max_frames=360, jobs=4, deadline=time.monotonic() + 25.0,
    )
    gain = y0 - int(session.state.samus_y)
    return bool(ok and gain >= 80), f"ok={ok} gain={gain}px frames={frames} reason={reason}"


def _probe_shinespark(session: runner.MapRandoSession, _s: CensusScenario) -> tuple[bool, str]:
    y0 = int(session.state.samus_y)
    res = shinespark.charge_store_activate(
        session, direction="LEFT", charge_budget=300, store_max_frames=24,
        aim_buttons=("UP",), travel_budget=140, label="census_vert_spark",
    )
    gain = y0 - int(session.state.samus_y)
    return bool(res.get("ok") and gain >= 120), f"ok={res.get('ok')} gain={gain}px"


def _probe_heat_run(session: runner.MapRandoSession, _s: CensusScenario) -> tuple[bool, str]:
    logic = RoomLogicIndex.load_default()
    low_inv = InventorySnapshot(items=frozenset(), energy=99, max_energy=99)
    # Cathedral (0xA788) n1->n2 requires 430 heatFrames = 430 HP under Basic v123 4.0x heat scaling.
    hi_inv = InventorySnapshot(items=frozenset({"SpaceJump"}), energy=499, max_energy=499)
    r_hi = logic.reachable_in_room(0xA788, 1, hi_inv)
    r_low = logic.reachable_in_room(0xA788, 1, low_inv)
    logic_ok = (2 in r_hi.reachable_nodes) and (2 not in r_low.reachable_nodes or r_low.reachable_nodes[2].min_heat_frames > 0)

    x0, hp0 = int(session.state.samus_x), int(session.state.health)
    nav = _reactive_nav().run_reactive_nav(
        session, target_px=(680, 390), goal_kind="door", goal_radius_px=48.0, max_frames=240, restore_on_fail=False
    )
    dx, hp1 = int(session.state.samus_x) - x0, int(session.state.health)
    ok = logic_ok and hp1 < hp0 and hp1 > 50 and (nav.reached or dx >= 120)
    return ok, f"logic_ok={logic_ok} hp:{hp0}->{hp1} dx={dx}px reached={nav.reached} reason={nav.reason}"


def _probe_precise_wall_jump(session: runner.MapRandoSession, _s: CensusScenario) -> tuple[bool, str]:
    y0 = int(session.state.samus_y)
    for _ in range(16):
        session.step(buttons("RIGHT", "A", "B"), "approach_wall")
    timing = walljump.PreciseWallJumpTiming(into="RIGHT", away="LEFT", into_frames=4, release_frames=2, jump_frames=6)
    walljump.precise_walljump_once(session, timing, reason="census_pwj")
    gain = y0 - int(session.state.samus_y)
    return gain >= 40, f"y0={y0} y1={int(session.state.samus_y)} gain={gain}px"


def _probe_consecutive_wall_jump(session: runner.MapRandoSession, _s: CensusScenario) -> tuple[bool, str]:
    x0, y0 = int(session.state.samus_x), int(session.state.samus_y)
    # Bare 0-item single jump is ~64px; climbing >= 140px up the east spire requires >= 2 consecutive wall-jumps.
    target = (1640, 1020)
    ok, frames, reason = _mr_skills().climb_wall_jump_leg(
        session, guide=[(x0, y0), (1608, 1080), target], target_px=target,
        goal_kind="region", width=48, max_frames=240, jobs=4, deadline=time.monotonic() + 25.0,
    )
    gain = y0 - int(session.state.samus_y)
    return bool(ok and gain >= 140), f"ok={ok} gain={gain}px (>2x bare jump) frames={frames} reason={reason}"


def _probe_shinecharge_movement(session: runner.MapRandoSession, _s: CensusScenario) -> tuple[bool, str]:
    res = shinespark.charge_until_boost(session, direction="LEFT", budget=280, label="census_charge")
    ok = bool(res.get("ok")) and int(session.state.speed_counter) >= 4
    return ok, f"ok={res.get('ok')} sc={int(session.state.speed_counter)} frames={res.get('frames')}"


def _probe_horizontal_shinespark(session: runner.MapRandoSession, _s: CensusScenario) -> tuple[bool, str]:
    ch = shinespark.charge_until_boost(session, direction="LEFT", budget=280, label="census_hspark_ch")
    if not ch.get("ok"):
        return False, f"charge_failed sc={int(session.state.speed_counter)}"
    st_res = shinespark.crouch_store(session, max_frames=24, label="census_hspark_st")
    x0 = int(session.state.samus_x)
    act = shinespark.activate_shinespark(session, "RIGHT", travel_budget=120, label="census_hspark_act")
    dx = int(session.state.samus_x) - x0
    return bool(st_res.get("ok") and dx >= 160), f"stored={st_res.get('ok')} act={act.get('ok')} dx={dx}px"


def _probe_midair_shinespark(session: runner.MapRandoSession, _s: CensusScenario) -> tuple[bool, str]:
    ch = shinespark.charge_until_boost(session, direction="LEFT", budget=280, label="census_mspark_ch")
    if not ch.get("ok"):
        return False, "charge_failed"
    st_res = shinespark.crouch_store(session, max_frames=24, label="census_mspark_st")
    x0 = int(session.state.samus_x)
    act = shinespark.store_then_spin_unspin_activate(
        session, stand_frames=6, hop_frames=14, hop_direction="RIGHT",
        unspin_frames=4, aim_buttons=("RIGHT",), travel_budget=120, label="census_mspark_act",
    )
    dx = int(session.state.samus_x) - x0
    return bool(st_res.get("ok") and dx >= 120), f"stored={st_res.get('ok')} act={act.get('ok')} dx={dx}px"


def _probe_crouch_jump(session: runner.MapRandoSession, _s: CensusScenario) -> tuple[bool, str]:
    y0 = int(session.state.samus_y)
    basic_moves.crouch_jump(session, crouch_frames=4, jump_frames=14, direction="RIGHT")
    gain = y0 - int(session.state.samus_y)
    return gain >= 32, f"y0={y0} y1={int(session.state.samus_y)} gain={gain}px"


def _probe_down_grab(session: runner.MapRandoSession, _s: CensusScenario) -> tuple[bool, str]:
    y0 = int(session.state.samus_y)
    for _ in range(12):
        session.step(buttons("RIGHT", "A"), "jump_toward_lip")
    basic_moves.down_grab(session, frames=14, direction="RIGHT")
    return bool(int(session.state.health) > 0 and int(session.state.samus_y) != y0), f"y:{y0}->{int(session.state.samus_y)} pose=0x{int(session.state.pose):02X}"


def _probe_speedy_jump(session: runner.MapRandoSession, _s: CensusScenario) -> tuple[bool, str]:
    x0, y0 = int(session.state.samus_x), int(session.state.samus_y)
    basic_moves.speedy_jump(session, direction="RIGHT", dash_frames=24, jump_frames=16, keep_dash=True)
    dx, gain = int(session.state.samus_x) - x0, y0 - int(session.state.samus_y)
    return bool(dx >= 65 and gain >= 32), f"dx={dx}px gain={gain}px"


def _probe_careful_jump(session: runner.MapRandoSession, _s: CensusScenario) -> tuple[bool, str]:
    x0, y0 = int(session.state.samus_x), int(session.state.samus_y)
    nav = _reactive_nav().run_reactive_nav(
        session, target_px=(x0 + 180, y0), goal_kind="waypoint", goal_radius_px=36.0, max_frames=180, restore_on_fail=False
    )
    dx = int(session.state.samus_x) - x0
    return bool(nav.reached or dx >= 140), f"reached={nav.reached} dx={dx}px reason={nav.reason}"


def _probe_suitless_maridia(session: runner.MapRandoSession, _s: CensusScenario) -> tuple[bool, str]:
    x0, y0 = int(session.state.samus_x), int(session.state.samus_y)
    nav = _reactive_nav().run_reactive_nav(
        session, target_px=(x0 + 110, max(64, y0 - 48)), goal_kind="waypoint", goal_radius_px=44.0, max_frames=260, restore_on_fail=False
    )
    dx, dy = int(session.state.samus_x) - x0, y0 - int(session.state.samus_y)
    return bool(nav.reached or dx >= 48 or dy >= 32), f"reached={nav.reached} dx={dx}px dy={dy}px reason={nav.reason}"


def _probe_awaken_zebes(session: runner.MapRandoSession, _s: CensusScenario) -> tuple[bool, str]:
    flag0 = bool(int(ram.read_bank7e_wram(session.env)[ram.ADDR_EVENT_FLAGS]) & 0x01)
    nav = _reactive_nav().run_reactive_nav(
        session, target_px=(1112, 664), goal_kind="item", goal_radius_px=24.0, max_frames=240, restore_on_fail=False
    )
    for _ in range(180):
        if int(session.state.collected_items) & ram.MORPH_BALL_MASK:
            break
        session.step(idle_action(), "wait_item")
    got_morph = bool(int(session.state.collected_items) & ram.MORPH_BALL_MASK)
    flag1 = bool(int(ram.read_bank7e_wram(session.env)[ram.ADDR_EVENT_FLAGS]) & 0x01)
    return bool(got_morph and not flag0), f"got_morph={got_morph} zebes:{flag0}->{flag1} nav={nav.reason}"


def _probe_gap(_session: runner.MapRandoSession, s: CensusScenario) -> tuple[bool, str]:
    surf = SKILL_SURFACE_MAP.get(s.skill_name) or MECHANIC_SURFACE_MAP.get(s.scenario_id) or {}
    return False, f"GAP: no executable skill for {s.skill_name} (maprando_wired={surf.get('maprando_wired', 'unwired')})"


def _probe_weapon_select(session: runner.MapRandoSession, _s: CensusScenario) -> tuple[bool, str]:
    sk = _mr_skills()
    targets = (
        sk.WEAPON_MISSILE, sk.WEAPON_SUPER, sk.WEAPON_POWER_BOMB,
        sk.WEAPON_GRAPPLE, sk.WEAPON_XRAY, sk.WEAPON_BEAM,
    )
    results = []
    for target in targets:
        ok, _f = sk.ensure_weapon_selected(session, target, max_frames=90)
        results.append((target, bool(ok and int(session.state.selected_item) == target)))
    return all(ok for _, ok in results), f"targets={results}"


def _probe_door_color(session: runner.MapRandoSession, lock_color: str, *, fallback_cap: tuple[int, int] | None = None) -> tuple[bool, str]:
    doors = [d for d in plm.door_plms(session.env.get_ram()) if d.color == lock_color]
    if doors:
        d = min(doors, key=lambda x: abs(x.px - int(session.state.samus_x)) + abs(x.py - int(session.state.samus_y)))
        cap_px = (d.px, d.py)
    elif fallback_cap is not None:
        cap_px = fallback_cap
    else:
        return False, f"no {lock_color} door PLM found in 0x{int(session.state.room_id):04X}"
    direction = "RIGHT" if cap_px[0] > int(session.state.samus_x) else "LEFT"
    ok, frames = _mr_skills().open_locked_door_at_cap(session, cap_px, lock_color, door_direction=direction, max_frames=360)
    return bool(ok), f"lock={lock_color} ok={ok} frames={frames} cap={cap_px}"


def _probe_door_blue(session: runner.MapRandoSession, _s: CensusScenario) -> tuple[bool, str]:
    return _probe_door_color(session, "blue", fallback_cap=(16, 1144))


def _probe_door_red(session: runner.MapRandoSession, _s: CensusScenario) -> tuple[bool, str]:
    return _probe_door_color(session, "red")


def _probe_door_green(session: runner.MapRandoSession, _s: CensusScenario) -> tuple[bool, str]:
    return _probe_door_color(session, "green")


def _probe_door_yellow(session: runner.MapRandoSession, _s: CensusScenario) -> tuple[bool, str]:
    return _probe_door_color(session, "yellow")


def _probe_door_gray_clear(session: runner.MapRandoSession, _s: CensusScenario) -> tuple[bool, str]:
    ok, frames, reason = _mr_skills().clear_gray_door_room(
        session, exit_x=232, width=24, max_frames=360, jobs=2, exit_reach=96, deadline=time.monotonic() + 30.0,
    )
    return bool(ok), f"ok={ok} frames={frames} reason={reason}"


def _probe_elevator_ride(session: runner.MapRandoSession, _s: CensusScenario) -> tuple[bool, str]:
    start_room = int(session.state.room_id)
    ok, frames, reason = _mr_skills().board_and_ride_elevator(
        session, pad_px=(128, 171), start_room_id=start_room, direction="DOWN", max_ride_frames=540
    )
    end_room = int(session.state.room_id)
    return bool(ok and end_room != start_room), f"ok={ok} 0x{start_room:04X}->0x{end_room:04X} frames={frames} reason={reason}"


def _probe_refill_station(session: runner.MapRandoSession, _s: CensusScenario) -> tuple[bool, str]:
    hp0, m0 = int(session.state.health), int(session.state.missiles)
    ok, frames, reason = _mr_skills().use_refill_station(session, pad_px=(1152, 1088), station_kind="ship", max_frames=1000)
    hp1, m1 = int(session.state.health), int(session.state.missiles)
    return bool(ok and hp1 > hp0 and m1 >= m0), f"ok={ok} hp:{hp0}->{hp1} m:{m0}->{m1} frames={frames} reason={reason}"


def _probe_morph_bomb_blocks(session: runner.MapRandoSession, _s: CensusScenario) -> tuple[bool, str]:
    x0 = int(session.state.samus_x)
    nav = _reactive_nav().run_reactive_nav(
        session, target_px=(488, 120), goal_kind="item", goal_radius_px=28.0, max_frames=420, restore_on_fail=False
    )
    dx = int(session.state.samus_x) - x0
    return bool(nav.reached or dx >= 56), f"reached={nav.reached} dx={dx}px x={int(session.state.samus_x)} reason={nav.reason}"


def _probe_space_jump_climb(session: runner.MapRandoSession, _s: CensusScenario) -> tuple[bool, str]:
    y0 = int(session.state.samus_y)
    nav = _reactive_nav().run_reactive_nav(
        session, target_px=(1200, 620), goal_kind="waypoint", goal_radius_px=72.0, max_frames=360, restore_on_fail=False
    )
    gain = y0 - int(session.state.samus_y)
    return bool(nav.reached or gain >= 260), f"reached={nav.reached} gain={gain}px frames={nav.frames} reason={nav.reason}"


def _probe_boss_combat(session: runner.MapRandoSession, _s: CensusScenario) -> tuple[bool, str]:
    inv = InventorySnapshot.from_state(session.state)
    rd = combat_adapter.boss_readiness(int(session.state.room_id), inv)
    if not rd.ready:
        return False, f"not_ready: {rd.reason}"
    enemies = enemies_from_ram(session.env.get_ram())
    btns, reason = combat_adapter.generic_boss_step_action(
        session.state, room_id=int(session.state.room_id), enemies=enemies, pickups=(), frame_index=0, jump_held=False
    )
    return bool(rd.ready and (btns or reason)), f"strategy={rd.strategy} enemies={len(enemies)} step={reason} btns={btns}"


_PROBES: dict[str, Callable[[runner.MapRandoSession, CensusScenario], tuple[bool, str]]] = {
    "dash": _probe_dash, "stop_on_a_dime": _probe_stop_on_a_dime, "mid_air_morph": _probe_mid_air_morph,
    "turnaround_spin_jump": _probe_turnaround_spin_jump, "use_enemies": _probe_use_enemies,
    "escape_enemy_grab": _probe_escape_enemy_grab, "wall_jump": _probe_wall_jump, "shinespark": _probe_shinespark,
    "heat_run": _probe_heat_run, "precise_wall_jump": _probe_precise_wall_jump,
    "consecutive_wall_jump": _probe_consecutive_wall_jump, "shinecharge_movement": _probe_shinecharge_movement,
    "horizontal_shinespark": _probe_horizontal_shinespark, "midair_shinespark": _probe_midair_shinespark,
    "crouch_jump": _probe_crouch_jump, "down_grab": _probe_down_grab, "speedy_jump": _probe_speedy_jump,
    "careful_jump": _probe_careful_jump, "suitless_maridia": _probe_suitless_maridia,
    "awaken_zebes": _probe_awaken_zebes, "gap": _probe_gap, "weapon_select": _probe_weapon_select,
    "door_blue": _probe_door_blue, "door_red": _probe_door_red, "door_green": _probe_door_green,
    "door_yellow": _probe_door_yellow, "door_gray_clear": _probe_door_gray_clear,
    "elevator_ride": _probe_elevator_ride, "refill_station": _probe_refill_station,
    "morph_bomb_blocks": _probe_morph_bomb_blocks, "space_jump_climb": _probe_space_jump_climb,
    "boss_combat": _probe_boss_combat,
}


def _sc(
    sid: str, name: str, tier: str, group: str, rid: int, rname: str, node: int,
    slug: str, loadout: MockLoadout, expected: str, probe: str, desc: str,
) -> CensusScenario:
    return CensusScenario(sid, name, tier, group, rid, rname, node, slug, loadout, expected, probe, desc)


_L_BARE_FLAT = MockLoadout(place_xy=(960, 1179), facing="right")
_L_EAST_SPIRE = MockLoadout(place_xy=(1550, 1209), facing="right")
_L_SPARK_RUNWAY = MockLoadout(items=("SpeedBooster",), energy=299, max_energy=299, place_xy=(1310, 1179), facing="left")

# Canonical 43-scenario skill & mechanic census (100% of Implicit + Basic + Medium + Core Mechanics).
CENSUS_SCENARIOS: tuple[CensusScenario, ...] = (
    # Implicit (9)
    _sc("skill_canDash", "canDash", "Implicit", "basic", 0x91F8, "Landing Site", 2, "landing_flat_bare", _L_BARE_FLAT, "pass", "dash", "Hold B+RIGHT dash across Landing Site floor."),
    _sc("skill_canStopOnADime", "canStopOnADime", "Implicit", "basic", 0x91F8, "Landing Site", 2, "landing_flat_bare", _L_BARE_FLAT, "pass", "stop_on_a_dime", "Angle-hold stop kills horizontal speed & momentum to 0."),
    _sc("skill_canTrivialMidAirMorph", "canTrivialMidAirMorph", "Implicit", "basic", 0x9F64, "Blue Brinstar Energy Tank Room", 1, "blue_etank_morph", MockLoadout(items=("Morph",), place_xy=(120, 443), facing="right"), "pass", "mid_air_morph", "Jump and morph cleanly while airborne."),
    _sc("skill_canTurnaroundSpinJump", "canTurnaroundSpinJump", "Implicit", "basic", 0x91F8, "Landing Site", 2, "landing_flat_bare", _L_BARE_FLAT, "pass", "turnaround_spin_jump", "Spin jump RIGHT and reverse trajectory LEFT mid-air."),
    _sc("skill_canUseEnemies", "canUseEnemies", "Implicit", "basic", 0xA253, "Red Tower", 4, "red_tower_rippers", MockLoadout(items=("Morph",), beams=("Ice",), energy=199, max_energy=199), "pass", "use_enemies", "Read live Ripper enemy slots from WRAM in Red Tower."),
    _sc("skill_canEscapeEnemyGrab", "canEscapeEnemyGrab", "Implicit", "basic", 0x99BD, "Green Pirates Shaft", 3, "green_pirates_grab", MockLoadout(items=("Morph", "Bombs"), energy=199, max_energy=199), "pass", "escape_enemy_grab", "Execute knockback/grab escape burst via knockback.escape_kb."),
    _sc("skill_canSpecialBeamAttack", "canSpecialBeamAttack", "Implicit", "basic", 0x9DC7, "Spore Spawn Room", 1, "spore_spawn_sba", MockLoadout(items=("Morph",), beams=("Charge", "Wave"), power_bombs=5, max_power_bombs=5, energy=199, max_energy=199), "gap", "gap", "GAP: No Charge+PowerBomb Special Beam Attack skill implemented."),
    _sc("skill_canUseGrapple", "canUseGrapple", "Implicit", "basic", 0xAC00, "Grapple Tutorial Room 1", 1, "grapple_tut1", MockLoadout(items=("Grapple", "Varia"), energy=199, max_energy=199), "gap", "gap", "GAP: Grapple weapon selection exists, but no Grapple-swing traversal skill yet."),
    _sc("skill_canTrivialUseFrozenEnemies", "canTrivialUseFrozenEnemies", "Implicit", "basic", 0xA253, "Red Tower", 4, "red_tower_rippers", MockLoadout(items=("Morph",), beams=("Ice",), energy=199, max_energy=199), "gap", "gap", "GAP: No Ice-Beam freeze-and-step-on-enemy platform skill."),
    # Basic (5)
    _sc("skill_canWallJump", "canWallJump", "Basic", "basic", 0x91F8, "Landing Site", 2, "landing_east_spire", _L_EAST_SPIRE, "pass", "wall_jump", "Climb Landing Site east spire via maprando.skills.climb_wall_jump_leg (0 items)."),
    _sc("skill_canShinespark", "canShinespark", "Basic", "basic", 0x91F8, "Landing Site", 2, "landing_spark_runway", _L_SPARK_RUNWAY, "pass", "shinespark", "Charge, store, and fire vertical shinespark via routes.skills.shinespark."),
    _sc("skill_canMidAirMorph", "canMidAirMorph", "Basic", "basic", 0x9AD9, "Green Brinstar Main Shaft", 4, "green_brinstar_morph", MockLoadout(items=("Morph",), energy=199, max_energy=199), "pass", "mid_air_morph", "Mid-air morph via routes.skills.basic_moves.mid_air_morph."),
    _sc("skill_canHeatRun", "canHeatRun", "Basic", "basic", 0xA788, "Cathedral", 1, "cathedral_heat_novaria", MockLoadout(items=("SpaceJump",), energy=299, max_energy=299), "pass", "heat_run", "Verify RoomLogicIndex heat budget + live Varia-less heated Cathedral traversal."),
    _sc("skill_canUseFrozenEnemies", "canUseFrozenEnemies", "Basic", "basic", 0x9E52, "Green Hill Zone", 1, "ghz_ice_freeze", MockLoadout(beams=("Ice",), energy=199, max_energy=199), "gap", "gap", "GAP: No Ice-Beam enemy freeze-climb builder or Map Rando skill."),
    # Intermediate / Medium (17)
    _sc("skill_canPreciseWallJump", "canPreciseWallJump", "Medium", "intermediate", 0x91F8, "Landing Site", 2, "landing_east_spire", _L_EAST_SPIRE, "pass", "precise_wall_jump", "Single release-edged wall-jump via walljump.precise_walljump_once."),
    _sc("skill_canConsecutiveWallJump", "canConsecutiveWallJump", "Medium", "intermediate", 0x91F8, "Landing Site", 2, "landing_east_spire", _L_EAST_SPIRE, "pass", "consecutive_wall_jump", "Chained multi-kick wall-jump climb >= 170px via climb_wall_jump_leg."),
    _sc("skill_canHorizontalShinespark", "canHorizontalShinespark", "Medium", "intermediate", 0x91F8, "Landing Site", 2, "landing_spark_runway", _L_SPARK_RUNWAY, "pass", "horizontal_shinespark", "Horizontal shinespark activation via shinespark.activate_shinespark."),
    _sc("skill_canShinechargeMovement", "canShinechargeMovement", "Medium", "intermediate", 0x91F8, "Landing Site", 2, "landing_spark_runway", _L_SPARK_RUNWAY, "pass", "shinecharge_movement", "Charge to full blue speed while running via shinespark.charge_until_boost."),
    _sc("skill_canMidairShinespark", "canMidairShinespark", "Medium", "intermediate", 0x91F8, "Landing Site", 2, "landing_spark_runway", _L_SPARK_RUNWAY, "pass", "midair_shinespark", "Store spark, spin jump, unspin, and trigger mid-air spark."),
    _sc("skill_canCrouchJump", "canCrouchJump", "Medium", "intermediate", 0x91F8, "Landing Site", 2, "landing_flat_bare", _L_BARE_FLAT, "pass", "crouch_jump", "Crouch then jump via routes.skills.basic_moves.crouch_jump."),
    _sc("skill_canDownGrab", "canDownGrab", "Medium", "intermediate", 0x9E9F, "Morph Ball Room", 3, "morph_room_bare", MockLoadout(energy=199, max_energy=199), "pass", "down_grab", "Hold DOWN after jump via routes.skills.basic_moves.down_grab."),
    _sc("skill_canSpeedyJump", "canSpeedyJump", "Medium", "intermediate", 0x91F8, "Landing Site", 2, "landing_speed_right", MockLoadout(items=("SpeedBooster",), place_xy=(900, 1179), facing="right"), "pass", "speedy_jump", "Dash + high-momentum horizontal jump via basic_moves.speedy_jump."),
    _sc("skill_canCarefulJump", "canCarefulJump", "Medium", "intermediate", 0x91F8, "Landing Site", 2, "landing_flat_bare", _L_BARE_FLAT, "pass", "careful_jump", "Controlled bare-item platform navigation via maprando.reactive_nav."),
    _sc("skill_canIBJ", "canIBJ", "Medium", "intermediate", 0x9E9F, "Morph Ball Room", 3, "morph_room_bombs", MockLoadout(items=("Morph", "Bombs"), energy=199, max_energy=199), "gap", "gap", "GAP: No general vertical Infinite Bomb Jump height climber."),
    _sc("skill_canBombHorizontally", "canBombHorizontally", "Medium", "intermediate", 0x9AD9, "Green Brinstar Main Shaft", 4, "green_brinstar_bombs", MockLoadout(items=("Morph", "Bombs"), energy=199, max_energy=199), "gap", "gap", "GAP: No general horizontal bomb-jump gap-crossing skill."),
    _sc("skill_canSuitlessMaridia", "canSuitlessMaridia", "Medium", "intermediate", 0xCFC9, "Main Street", 1, "main_street_suitless", MockLoadout(items=("HiJump", "Morph", "Bombs"), energy=299, max_energy=299), "pass", "suitless_maridia", "Underwater navigation in Main Street without Gravity Suit via reactive_nav."),
    _sc("skill_canSpaceJumpWaterBounce", "canSpaceJumpWaterBounce", "Medium", "intermediate", 0xD1DD, "The Beach", 1, "beach_sj_suitless", MockLoadout(items=("SpaceJump", "HiJump"), energy=299, max_energy=299), "gap", "gap", "GAP: No Space Jump underwater surface-bounce cadence skill."),
    _sc("skill_canDisableEquipment", "canDisableEquipment", "Medium", "intermediate", 0x91F8, "Landing Site", 2, "landing_equip_toggle", MockLoadout(items=("Gravity", "HiJump", "SpaceJump"), place_xy=(960, 1179), facing="right"), "gap", "gap", "GAP: No pause-menu equipment toggle skill ($09A2 unequip/re-equip)."),
    _sc("skill_canGravityJump", "canGravityJump", "Medium", "intermediate", 0x94FD, "East Ocean", 1, "east_ocean_grav", MockLoadout(items=("Gravity", "HiJump"), energy=299, max_energy=299), "gap", "gap", "GAP: Requires canDisableEquipment pause-toggle + water jump timing."),
    _sc("skill_canSpringBallJumpMidAir", "canSpringBallJumpMidAir", "Medium", "intermediate", 0x9F64, "Blue Brinstar Energy Tank Room", 1, "blue_etank_springball", MockLoadout(items=("Morph", "SpringBall"), place_xy=(120, 443), facing="right"), "gap", "gap", "GAP: No mid-air Spring Ball bounce / unequip-re-equip skill."),
    _sc("skill_canAwakenZebes", "canAwakenZebes", "Medium", "intermediate", 0x9E9F, "Morph Ball Room", 3, "morph_room_asleep", MockLoadout(zebes_awake=False, clear_item_bits=True, place_xy=(1200, 699), facing="left"), "pass", "awaken_zebes", "Collect Morph Ball from asleep-Zebes room via maprando.reactive_nav."),
    # Core Map Rando Execution Mechanics (12)
    _sc("mech_door_blue", "mech_door_blue", "Mechanic", "mechanics", 0x91F8, "Landing Site", 2, "landing_door_blue", MockLoadout(place_xy=(64, 1147), facing="left"), "pass", "door_blue", "Shoot and unlock a blue door cap via open_locked_door_at_cap."),
    _sc("mech_door_red", "mech_door_red", "Mechanic", "mechanics", 0x9F11, "Construction Zone", 1, "cz_red_door", MockLoadout(missiles=15, max_missiles=15, clear_door_bits=True, place_xy=(184, 139), facing="right"), "pass", "door_red", "Select Missiles and open Construction Zone red door cap."),
    _sc("mech_door_green", "mech_door_green", "Mechanic", "mechanics", 0x91F8, "Landing Site", 4, "landing_door_green", MockLoadout(supers=5, max_supers=5, clear_door_bits=True, place_xy=(2216, 1147), facing="right"), "pass", "door_green", "Select Super Missiles and open Landing Site green door cap."),
    _sc("mech_door_yellow", "mech_door_yellow", "Mechanic", "mechanics", 0x91F8, "Landing Site", 3, "landing_door_yellow", MockLoadout(items=("Morph",), power_bombs=5, max_power_bombs=5, clear_door_bits=True, place_xy=(2216, 443), facing="right"), "pass", "door_yellow", "Morph, lay Power Bomb, and open Landing Site yellow door cap."),
    _sc("mech_door_gray_clear", "mech_door_gray_clear", "Mechanic", "mechanics", 0xA4B1, "Warehouse Energy Tank Room", 1, "warehouse_etank_gray", MockLoadout(items=("Morph", "SpaceJump", "ScrewAttack"), beams=("Charge", "Wave", "Plasma"), missiles=15, max_missiles=15, energy=299, max_energy=299, zebes_awake=True, clear_door_bits=True, place_xy=(44, 155), facing="right"), "pass", "door_gray_clear", "Clear enemies to unlock Warehouse Energy Tank Room gray door."),
    _sc("mech_elevator_ride", "mech_elevator_ride", "Mechanic", "mechanics", 0x97B5, "Blue Brinstar Elevator Room", 1, "blue_elev_top", MockLoadout(place_xy=(128, 171), facing="right"), "pass", "elevator_ride", "Board and ride Blue Brinstar Elevator down into Morph Ball Room."),
    _sc("mech_refill_station", "mech_refill_station", "Mechanic", "mechanics", 0x91F8, "Landing Site", 2, "landing_ship_refill", MockLoadout(energy=45, max_energy=199, missiles=2, max_missiles=15, place_xy=(1152, 1083), facing="right"), "pass", "refill_station", "Dock on Gunship, dismiss Save? box, and restore HP & Missiles."),
    _sc("mech_morph_bomb_blocks", "mech_morph_bomb_blocks", "Mechanic", "mechanics", 0x9C07, "Brinstar Reserve Tank Room", 1, "brinstar_reserve_bombs", MockLoadout(items=("Morph", "Bombs", "SpaceJump"), energy=199, max_energy=199, place_xy=(384, 139), facing="right"), "pass", "morph_bomb_blocks", "Morph and clear bomb blocks inside Brinstar Reserve Tank Room."),
    _sc("mech_space_jump_climb", "mech_space_jump_climb", "Mechanic", "mechanics", 0x91F8, "Landing Site", 2, "landing_space_jump", MockLoadout(items=("SpaceJump",), place_xy=(1152, 1179), facing="right"), "pass", "space_jump_climb", "Vertical Space Jump climb >= 260px via maprando.reactive_nav."),
    _sc("mech_speed_booster_blocks", "mech_speed_booster_blocks", "Mechanic", "mechanics", 0xACF0, "Speed Booster Hall", 1, "speed_hall_blocks", MockLoadout(items=("SpeedBooster", "Varia"), energy=299, max_energy=299), "gap", "gap", "GAP: No Map Rando Speed-Booster block-breaking navigation skill wired."),
    _sc("mech_weapon_select", "mech_weapon_select", "Mechanic", "mechanics", 0x91F8, "Landing Site", 2, "landing_all_weapons", MockLoadout(items=("Morph", "Grapple", "XRayScope"), missiles=10, max_missiles=10, supers=5, max_supers=5, power_bombs=5, max_power_bombs=5, place_xy=(960, 1179), facing="right"), "pass", "weapon_select", "Cycle HUD weapons across Missile, Super, PB, Grapple, X-Ray, and Beam."),
    _sc("mech_boss_combat", "mech_boss_combat", "Mechanic", "mechanics", 0x9804, "Bomb Torizo Room", 1, "bomb_torizo_fight", MockLoadout(items=("Morph", "SpaceJump"), missiles=20, max_missiles=20, energy=199, max_energy=199, clear_item_bits=True), "pass", "boss_combat", "Verify boss_readiness and live generic_boss_step_action in Bomb Torizo Room."),
)

CENSUS_BY_ID: dict[str, CensusScenario] = {s.scenario_id: s for s in CENSUS_SCENARIOS}


def save_path_for_scenario(scenario: CensusScenario, saves_dir: Path = CENSUS_SAVES_DIR) -> Path:
    return saves_dir / f"{scenario.save_slug}.state"


def generate_census_saves(
    *,
    scenarios: Sequence[CensusScenario] = CENSUS_SCENARIOS,
    saves_dir: Path = CENSUS_SAVES_DIR,
    overwrite: bool = True,
) -> dict[str, dict[str, Any]]:
    """Generate all unique mock room `.state` fixtures needed by ``scenarios``."""
    incoming_ptrs = load_incoming_door_ptrs()
    saves_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = saves_dir / "manifest.json"
    manifest: dict[str, dict[str, Any]] = (
        json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.is_file() else {}
    )
    unique: dict[str, CensusScenario] = {}
    for s in scenarios:
        unique.setdefault(s.save_slug, s)

    env = make_dev_env()
    try:
        for slug, s in unique.items():
            out_path = saves_dir / f"{slug}.state"
            if not overwrite and out_path.is_file() and slug in manifest:
                continue
            rec = generate_room_mock_save(
                s.room_id, s.entry_node_id, loadout=s.loadout, out_path=out_path, env=env, incoming_ptrs=incoming_ptrs
            )
            rec["saveSlug"] = slug
            rec["roomName"] = s.room_name
            manifest[slug] = rec
    finally:
        env.close()

    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def run_census_scenario(
    scenario: CensusScenario,
    *,
    env: Any | None = None,
    saves_dir: Path = CENSUS_SAVES_DIR,
    auto_generate: bool = True,
) -> CensusOutcome:
    """Execute one live ROM skill/mechanic census scenario and return its outcome."""
    t0 = time.monotonic()
    surf = SKILL_SURFACE_MAP.get(scenario.skill_name) or MECHANIC_SURFACE_MAP.get(scenario.scenario_id) or {}
    wired = surf.get("maprando_wired", "unwired")
    bot_surface = surf.get("maprando_surface") or surf.get("builder_surface") or ""

    if scenario.probe_name == "gap":
        return CensusOutcome(
            scenario.scenario_id, scenario.skill_name, scenario.tier, scenario.group,
            scenario.room_id, scenario.room_name, scenario.expected_status, "gap", False,
            wired, 0, round(time.monotonic() - t0, 3), bot_surface, scenario.description,
        )

    state_path = save_path_for_scenario(scenario, saves_dir)
    owns_env = env is None
    if owns_env:
        env = make_search_env()
    try:
        if not state_path.is_file():
            if not auto_generate:
                raise FileNotFoundError(f"Missing census mock save: {state_path}")
            generate_room_mock_save(scenario.room_id, scenario.entry_node_id, loadout=scenario.loadout, out_path=state_path)

        env.reset()
        env.em.set_state(read_state_bytes(state_path))
        session = runner.MapRandoSession(env)
        try:
            ok, detail = _PROBES[scenario.probe_name](session, scenario)
        except Exception as exc:
            ok, detail = False, f"ERROR: {type(exc).__name__}: {exc}"

        return CensusOutcome(
            scenario.scenario_id, scenario.skill_name, scenario.tier, scenario.group,
            scenario.room_id, scenario.room_name, scenario.expected_status,
            "pass" if ok else "fail", bool(ok), wired, int(session.frame),
            round(time.monotonic() - t0, 3), bot_surface, detail,
        )
    finally:
        if owns_env:
            env.close()


def run_skill_census(
    *,
    scenarios: Sequence[CensusScenario] = CENSUS_SCENARIOS,
    saves_dir: Path = CENSUS_SAVES_DIR,
    out_path: Path | None = SKILL_CENSUS_PATH,
    auto_generate: bool = True,
    verbose: bool = False,
) -> dict[str, Any]:
    """Run the full live ROM census across ``scenarios`` using one fastcore env."""
    if auto_generate:
        generate_census_saves(scenarios=scenarios, saves_dir=saves_dir, overwrite=False)

    env = make_search_env()
    outcomes: list[CensusOutcome] = []
    t_start = time.monotonic()
    try:
        for s in scenarios:
            out = run_census_scenario(s, env=env, saves_dir=saves_dir, auto_generate=auto_generate)
            outcomes.append(out)
            if verbose:
                print(
                    f"  [{out.actual_status.upper():4s}] [{out.tier:8s}] {out.skill_name:28s} "
                    f"wired={out.maprando_wired:7s} ({out.frames:4d}f, {out.wall_s:4.2f}s) {out.detail}",
                    flush=True,
                )
    finally:
        env.close()

    by_group = {
        grp: {
            "total": len(gr := [o for o in outcomes if o.group == grp]),
            "pass": sum(1 for o in gr if o.actual_status == "pass"),
            "fail": sum(1 for o in gr if o.actual_status == "fail"),
            "gap": sum(1 for o in gr if o.actual_status == "gap"),
            "maprandoWired": sum(1 for o in gr if o.maprando_wired == "wired"),
            "maprandoPartial": sum(1 for o in gr if o.maprando_wired == "partial"),
            "maprandoUnwired": sum(1 for o in gr if o.maprando_wired == "unwired"),
        }
        for grp in ("basic", "intermediate", "mechanics")
    }
    payload = {
        "schemaVersion": 1,
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "wallSeconds": round(time.monotonic() - t_start, 2),
        "summary": {
            "total": len(outcomes),
            "pass": sum(1 for o in outcomes if o.actual_status == "pass"),
            "fail": sum(1 for o in outcomes if o.actual_status == "fail"),
            "gap": sum(1 for o in outcomes if o.actual_status == "gap"),
            "byGroup": by_group,
        },
        "outcomes": [asdict(o) for o in outcomes],
    }
    if out_path is not None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return payload


def render_census_markdown(index: Mapping[str, Any], census: Mapping[str, Any]) -> str:
    """Render a durable Markdown census report from the room/skill index and ROM census JSON."""
    s = index["summary"]
    cs = census["summary"]
    by_id = {o["scenario_id"]: o for o in census.get("outcomes", ())}

    lines: list[str] = [
        "# Map Rando Room & Skill Census (Basic → Intermediate)",
        "",
        "Generated from [`maps/maprando_skill_index.json`](../maps/maprando_skill_index.json) and",
        "[`maps/maprando_skill_census.json`](../maps/maprando_skill_census.json) via",
        "`python -m super_metroid.maprando.skill_index --build --census --markdown`.",
        "",
        "Map Rando labels the difficulty tier above **Basic** as **Medium**; this census maps",
        "**Basic** = `Implicit + Basic` (14 techs) and **Intermediate** = `Medium` (+17 techs, 31 total),",
        "plus **12** core room execution mechanics.",
        "",
        "## Summary",
        "",
        f"- **Rooms indexed:** **{s['roomCount']}** (`{s['roomsWithIncomingDoorPtr']}/{s['roomCount']}` warpable via **{s['totalIncomingDoorPtrs']}** incoming bank-`$83` door pointers)",
        f"- **Admissible strats:** **{s['basicStratCount']}** Basic · **{s['intermediateStratCount']}** Intermediate (`+{s['intermediateDeltaStrats']}`) out of **{s['rawStratCount']}** total `sm-json-data` strats",
        f"- **Live ROM census ({census.get('wallSeconds', 0)}s):** **{cs['pass']} PASS**, **{cs['fail']} FAIL**, **{cs['gap']} GAP** / **{cs['total']}** scenarios",
        "",
        "| Group | Total | ROM PASS | ROM FAIL | Tracked GAP | Wired in `maprando` | Partial | Unwired |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for grp, label in (("basic", "Basic (`Implicit` + `Basic`)"), ("intermediate", "Intermediate (`Medium`)"), ("mechanics", "Core Room Mechanics")):
        g = cs["byGroup"][grp]
        lines.append(
            f"| {label} | {g['total']} | **{g['pass']}** | {g['fail']} | {g['gap']} | "
            f"{g['maprandoWired']} | {g['maprandoPartial']} | {g['maprandoUnwired']} |"
        )

    lines += [
        "",
        "## Area Room Coverage (All 261 Rooms)",
        "",
        "| Area | Rooms | Doors | Items | Basic Strats | Intermediate Strats | Heated | Water | Bosses | Elevators |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    by_area: dict[str, Counter[str]] = defaultdict(Counter)
    for r in index["rooms"]:
        a = r["area"]
        by_area[a]["rooms"] += 1
        by_area[a]["doors"] += len(r["doorNodeIds"])
        by_area[a]["items"] += len(r["itemNodeIds"])
        by_area[a]["basic"] += r["basic"]["stratCount"]
        by_area[a]["interm"] += r["intermediate"]["stratCount"]
        by_area[a]["heated"] += int(r["heated"])
        by_area[a]["water"] += int(r["hasWater"])
        by_area[a]["boss"] += int(r["hasBoss"])
        by_area[a]["elev"] += int(r["hasElevator"])
    for area, c in sorted(by_area.items()):
        lines.append(
            f"| {area} | {c['rooms']} | {c['doors']} | {c['items']} | {c['basic']} | {c['interm']} | "
            f"{c['heated']} | {c['water']} | {c['boss']} | {c['elev']} |"
        )

    for grp, heading in (
        ("basic", "## Basic Skills (`Implicit` + `Basic`, 14 Techs)"),
        ("intermediate", "## Intermediate Skills (Map Rando `Medium`, 17 Techs)"),
    ):
        lines += [
            "",
            heading,
            "",
            "| Tier | Skill | Basic Rooms (Strats) | Interm Rooms (Strats) | ROM Census | Map Rando Wiring | Bot / Builder Surface | ROM Evidence |",
            "|---|---|---:|---:|---|---|---|---|",
        ]
        for sk in index["skills"]:
            if sk["group"] != grp:
                continue
            o = by_id.get(sk["censusId"], {})
            status = str(o.get("actual_status", "n/a")).upper()
            surf = sk["maprandoSurface"] or sk["builderSurface"] or "—"
            ev = str(o.get("detail", "")).replace("|", "/")
            lines.append(
                f"| {sk['tier']} | `{sk['name']}` | {sk['basicRoomCount']} ({sk['basicStratCount']}) | "
                f"{sk['intermediateRoomCount']} ({sk['intermediateStratCount']}) | **{status}** | "
                f"`{sk['maprandoWired']}` | `{surf}` | {ev} |"
            )

    lines += [
        "",
        "## Core Map Rando Execution Mechanics (12 Checks)",
        "",
        "| Mechanic | Rooms | ROM Census | Map Rando Wiring | Surface | ROM Evidence |",
        "|---|---:|---|---|---|---|",
    ]
    for m in index["mechanics"]:
        o = by_id.get(m["censusId"], {})
        status = str(o.get("actual_status", "n/a")).upper()
        ev = str(o.get("detail", "")).replace("|", "/")
        lines.append(
            f"| `{m['id']}` ({m['name']}) | {m['roomCount']} | **{status}** | "
            f"`{m['maprandoWired']}` | `{m['maprandoSurface']}` | {ev} |"
        )

    lines += [
        "",
        "## Highest-Impact Rooms by Skill Density",
        "",
        "Top Basic-skill rooms:",
        "",
        "| Room | Area | Basic Strats | Basic Techs Used |",
        "|---|---|---:|---|",
    ]
    for r in sorted(index["rooms"], key=lambda x: (-len(x["basic"]["techsUsed"]), -x["basic"]["stratCount"]))[:10]:
        lines.append(
            f"| `{r['snesRoomIdHex']}` {r['name']} | {r['area']} | {r['basic']['stratCount']} | "
            f"{', '.join(f'`{t}`' for t in r['basic']['techsUsed'])} |"
        )

    lines += [
        "",
        "Top Intermediate (`Medium`)-skill rooms:",
        "",
        "| Room | Area | +Med Strats | Medium Techs Used |",
        "|---|---|---:|---|",
    ]
    for r in sorted(index["rooms"], key=lambda x: (-len(x["intermediate"]["mediumTechsUsed"]), -x["intermediate"]["deltaOverBasic"]))[:10]:
        lines.append(
            f"| `{r['snesRoomIdHex']}` {r['name']} | {r['area']} | +{r['intermediate']['deltaOverBasic']} | "
            f"{', '.join(f'`{t}`' for t in r['intermediate']['mediumTechsUsed'])} |"
        )

    lines += [
        "",
        "## Reproduce & Generate Mock Room Saves",
        "",
        "```bash",
        "QT_QPA_PLATFORM=offscreen SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy \\",
        "  uv run python -m super_metroid.maprando.skill_index --build --gen-saves --census \\",
        "  --markdown snes/super_metroid/docs/MAPRANDO_SKILL_CENSUS.md",
        "",
        "# Generate a custom mock save for any of the 261 rooms + entry node + loadout",
        "QT_QPA_PLATFORM=offscreen SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy \\",
        "  uv run python -m super_metroid.maprando.skill_index --room 0xD0B9 --node 1 --items Morph,HiJump,SpaceJump --beams Ice",
        "",
        "# Run the full offline + live ROM pytest census (49 tests)",
        "QT_QPA_PLATFORM=offscreen SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy \\",
        "  uv run pytest snes/super_metroid/tests/test_maprando_skill_census.py -m 'rom or not rom'",
        "```",
        "",
    ]
    return "\n".join(lines)


def _print_summary(index: dict[str, Any]) -> None:
    s = index["summary"]
    sc = s["skillCounts"]
    mw = s["maprandoWiring"]
    print(
        f"Map Rando Room & Skill Index: {s['roomCount']} rooms "
        f"({s['roomsWithIncomingDoorPtr']}/{s['roomCount']} warpable, {s['totalIncomingDoorPtrs']} door entries)"
    )
    print(f"Strats: raw={s['rawStratCount']} | Basic={s['basicStratCount']} | Intermediate(Medium)={s['intermediateStratCount']} (+{s['intermediateDeltaStrats']})")
    print(f"Skills: {sc['total']} total (Basic={sc['basicGroupTotal']}[{sc['implicit']} Implicit + {sc['basic']} Basic], Intermediate={sc['medium']} Medium) + {s['mechanicCount']} core mechanics")
    print(f"Bot wiring (Basic): {mw['basicGroup']} | (Intermediate): {mw['intermediateGroup']}")
    print("\nTop Map Rando skill gaps (ranked by room impact):")
    for g in index["priorityGaps"][:12]:
        print(f"  [{g['tier']:8s}] {g['name']:28s} wired={g['maprandoWired']:7s} basic_rooms={g['basicRoomCount']:3d} interm_rooms={g['intermediateRoomCount']:3d}")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m super_metroid.maprando.skill_index",
        description="Build Map Rando Basic+Intermediate room/skill index, generate mock saves, and run live ROM census.",
    )
    parser.add_argument("--build", action="store_true", help="Rebuild maps/maprando_skill_index.json.")
    parser.add_argument("--gen-saves", action="store_true", help="Generate all census room mock .state fixtures.")
    parser.add_argument("--census", action="store_true", help="Run the live ROM skill & mechanic census.")
    parser.add_argument("--group", choices=("basic", "intermediate", "mechanics"), default=None)
    parser.add_argument("--only", nargs="*", default=None, help="Filter census scenario IDs.")
    parser.add_argument("--summary", action="store_true", help="Print index summary.")
    parser.add_argument("--markdown", type=Path, default=None, help="Write Markdown census report to path.")
    parser.add_argument("--room", default=None, help="Ad-hoc mock save SNES room ID (e.g. 0x91F8).")
    parser.add_argument("--node", type=int, default=1, help="Entry node ID for --room.")
    parser.add_argument("--items", default="", help="Comma-separated items for --room mock save.")
    parser.add_argument("--beams", default="", help="Comma-separated beams for --room mock save.")
    parser.add_argument("--out", type=Path, default=None, help="Output .state path for --room.")
    args = parser.parse_args(list(argv) if argv is not None else None)

    if args.room is not None:
        rid = int(args.room, 16) if str(args.room).lower().startswith("0x") else int(args.room)
        items = tuple(x.strip() for x in args.items.split(",") if x.strip())
        beams = tuple(x.strip() for x in args.beams.split(",") if x.strip())
        out_p = args.out or (CENSUS_SAVES_DIR / f"adhoc_0x{rid:04X}_n{args.node}.state")
        print(json.dumps(generate_room_mock_save(rid, args.node, loadout=MockLoadout(items=items, beams=beams), out_path=out_p), indent=2))
        return 0

    ran_any = False
    if args.build or not (args.gen_saves or args.census or args.summary):
        path, idx = write_skill_index()
        print(f"wrote {path}")
        if args.summary or not (args.gen_saves or args.census):
            _print_summary(idx)
        ran_any = True
    elif args.summary:
        _print_summary(load_skill_index())
        ran_any = True

    selected = list(CENSUS_SCENARIOS)
    if args.group:
        selected = [s for s in selected if s.group == args.group]
    if args.only:
        wanted = set(args.only)
        selected = [s for s in selected if s.scenario_id in wanted or s.skill_name in wanted]

    if args.gen_saves:
        manifest = generate_census_saves(scenarios=selected, overwrite=True)
        print(f"generated {len(manifest)} mock saves under {CENSUS_SAVES_DIR}")
        ran_any = True

    if args.census:
        report = run_skill_census(scenarios=selected, verbose=True)
        sm = report["summary"]
        print(f"\nCensus complete in {report['wallSeconds']}s: PASS={sm['pass']} FAIL={sm['fail']} GAP={sm['gap']} / {sm['total']}")
        ran_any = True

    if args.markdown is not None:
        idx_data = load_skill_index()
        census_data = json.loads(SKILL_CENSUS_PATH.read_text(encoding="utf-8"))
        args.markdown.parent.mkdir(parents=True, exist_ok=True)
        args.markdown.write_text(render_census_markdown(idx_data, census_data), encoding="utf-8")
        print(f"wrote {args.markdown}")
        ran_any = True

    return 0 if ran_any else 1


if __name__ == "__main__":
    raise SystemExit(main())
