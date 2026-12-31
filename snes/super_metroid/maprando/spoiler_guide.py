"""Spoiler-guided route planner for Map Rando skill development and clearing.

Reads a Map Rando ``spoiler.json`` to obtain the complete physical door graph,
initial door locks, item locations, objectives, and escape path, then selects
minimal winning routes through progression upgrades, readiness stock, all
objective bosses, Mother Brain, and the Zebes escape back to the Gunship.

Execution stays 100% Clean on the live emulator (input-only power-on tapes,
zero state loads, zero RAM writes); the spoiler replaces blind exploration
so every room traversal, boss fight, and escape skill can be exercised and
verified across seeds quickly.
"""

from __future__ import annotations

from collections import defaultdict, deque
from heapq import heappop, heappush
import inspect
import json
import math
from pathlib import Path
from typing import Any, Mapping

from super_metroid.maprando import combat_adapter
from super_metroid.maprando.logic import (
    BASIC_RESOURCE_MULTIPLIER,
    EXECUTABLE_LEAVE_RUNWAY_MAX_TILES,
    InventorySnapshot,
    RoomLogicIndex,
    SkillPresetConfig,
    VALID_PRESETS,
    heat_frames_to_hp,
    load_skill_preset,
    normalize_preset_name,
    preset_rank,
    strat_requires_come_in_running,
)
from super_metroid.maprando.world import (
    BASIC_HEAT_MARGIN_HP,
    BOSS_ROOM_FLAGS,
    BlindWorldGraph,
    CRITICAL_ENERGY_THRESHOLD,
    CROSS_DOOR_COST,
    DEFAULT_OBJECTIVES,
    ExecutionStats,
    ExplorationPlan,
    FLAG_MARIDIA_TUBE_BROKEN,
    GoalStep,
    LOCAL_ROOM_BONUS,
    MARIDIA_TUBE_NODE_ID,
    ROOM_LANDING_SITE,
    ROOM_MARIDIA_TUBE,
    ROOM_MOTHER_BRAIN,
    SHIP_NODE_ID,
    InventorySnapshotLike,
    RoomLogicIndexLike,
    _KILL_ROOM_CLEAR_FLAGS,
    _MOTHER_BRAIN_DEFEATED_FLAGS,
    _SEALED_BOSS_BACK_DOORS,
    _ammo_breakdown,
    _ammo_cost,
    _available_ammo,
    _energy_route_ok,
    _is_item_node,
    _is_traversable_door_node,
    _node_sub_type_for,
    _refill_kind_for,
    _sealed_boss_back_doors_for,
    _shinespark_route_ok,
    can_open_door_lock,
    node_key,
    normalize_door_lock,
)

# Route cost up to which a boss-prep top-up still preempts core items.
BOSS_PREP_REFILL_NEAR_COST = 12.0

ROOM_TOILET_BOWL = 0xD408

# Movement/suit items that Hyper Beam does NOT grant during the Zebes escape.
_ESCAPE_MOVEMENT_ITEMS: frozenset[str] = frozenset(
    {
        "Morph",
        "SpaceJump",
        "HiJump",
        "Gravity",
        "Varia",
        "SpeedBooster",
        "Grapple",
        "SpringBall",
        "ScrewAttack",
    }
)

# Flags cleared automatically during Map Rando escape (enemies/mini-bosses despawned).
_ESCAPE_CLEARED_FLAGS: frozenset[str] = (
    frozenset(_KILL_ROOM_CLEAR_FLAGS.values())
    | frozenset(
        {
            "f_DefeatedCrocomire",
            "f_DefeatedSporeSpawn",
            "f_DefeatedBotwoon",
            "f_DefeatedGoldenTorizo",
            "f_DefeatedBombTorizo",
            "f_DefeatedMotherBrain",
        }
    )
)


def _escape_effective_inv(inv: InventorySnapshotLike) -> InventorySnapshot:
    """Return escape-effective inventory reflecting Map Rando Hyper Beam & cleared enemies.

    During Zebes escape, Hyper Beam includes Wave+Plasma+Charge and breaks Bomb/Super/PB
    blocks and colored doors without consuming ammo, while regular enemies/mini-bosses are
    despawned. Actual movement/suit upgrades (SpeedBooster, SpaceJump, Gravity, Morph, ...)
    and real energy/reserve HP are preserved faithfully.
    """
    base_items = frozenset(getattr(inv, "items", frozenset()))
    base_flags = frozenset(getattr(inv, "flags", frozenset()))
    energy = int(getattr(inv, "energy", 99))
    max_energy = max(energy, int(getattr(inv, "max_energy", energy)))
    reserve_energy = int(getattr(inv, "reserve_energy", 0))
    hyper_items = frozenset({"Wave", "Plasma", "Charge", "Bombs", "Missile", "Super", "PowerBomb"})
    return InventorySnapshot(
        items=base_items | hyper_items,
        flags=base_flags | _ESCAPE_CLEARED_FLAGS,
        energy=energy,
        max_energy=max_energy,
        reserve_energy=reserve_energy,
        missiles=max(50, int(getattr(inv, "missiles", 0))),
        max_missiles=max(50, int(getattr(inv, "max_missiles", 0))),
        supers=max(20, int(getattr(inv, "supers", 0))),
        max_supers=max(20, int(getattr(inv, "max_supers", 0))),
        power_bombs=max(10, int(getattr(inv, "power_bombs", 0))),
        max_power_bombs=max(10, int(getattr(inv, "max_power_bombs", 0))),
    )


# Major unique progression / combat items worth collecting when reachable.
_CORE_PROG_ITEMS: frozenset[str] = frozenset(
    {
        "Morph",
        "Bombs",
        "SpaceJump",
        "Varia",
        "Gravity",
        "Charge",
        "SpeedBooster",
        "Plasma",
        "Spazer",
        "Wave",
        "Ice",
        "ScrewAttack",
        "Grapple",
        "HiJump",
    }
)
# Higher-priority movement/combat items get a small cost bonus so routes pick them
# up eagerly before tackling late-game rooms or bosses.
_ITEM_BONUS: dict[str, float] = {
    "SpaceJump": 6.0,
    "Morph": 6.0,
    "Bombs": 5.5,
    "Varia": 5.5,
    "Gravity": 5.5,
    "Charge": 5.5,
    "Plasma": 5.0,
    "Spazer": 4.5,
    "SpeedBooster": 4.5,
    "ScrewAttack": 4.0,
    "Ice": 3.5,
    "Wave": 3.5,
    "Grapple": 3.0,
    "HiJump": 3.0,
    "PowerBomb": 5.0,
    "Super": 5.5,
    "ETank": 4.5,
    "ReserveTank": 4.0,
    "Missile": 0.5,
}
_OPTIONAL_ITEMS: frozenset[str] = frozenset({"XRayScope", "SpringBall"})
_SKIP_ITEMS: frozenset[str] = frozenset({"Nothing"})

# Map Rando PascalCase item names -> canonical item names in InventorySnapshot.items.
_INV_ITEM_CHECK: dict[str, str] = {
    "Morph": "Morph",
    "Bombs": "Bombs",
    "SpaceJump": "SpaceJump",
    "Varia": "Varia",
    "Gravity": "Gravity",
    "Charge": "Charge",
    "SpeedBooster": "SpeedBooster",
    "Plasma": "Plasma",
    "Spazer": "Spazer",
    "Wave": "Wave",
    "Ice": "Ice",
    "ScrewAttack": "ScrewAttack",
    "Grapple": "Grapple",
    "HiJump": "HiJump",
    "SpringBall": "SpringBall",
    "XRayScope": "XRayScope",
}

_MINI_BOSS_ROOMS: frozenset[int] = frozenset(
    {
        combat_adapter.ROOM_BOMB_TORIZO,
        combat_adapter.ROOM_SPORE_SPAWN,
        combat_adapter.ROOM_BOTWOON,
        combat_adapter.ROOM_CROCOMIRE,
        combat_adapter.ROOM_GOLDEN_TORIZO,
    }
)


_HEATED_ELEVATOR_RIDE_HEAT_FRAMES = 420
# Doors whose entry physics immediately carry Samus away from the door so turning around
# on the same node is impossible (e.g. Toilet Bowl 0xD408 n2 bottom upward pipe current, #72).
_NO_TURNBACK_ENTRY_DOORS: frozenset[tuple[int, int]] = frozenset({(0xD408, 2)})


def _energy_bucket(e_val: int, *, has_varia: bool) -> int:
    """Cache-key bucket for effective energy across ``_reach_cache`` / ``_spec_reach_cache``.

    Without Varia under Basic 4.0x ``heatFrames`` (1 HP/frame), heat runs span 100..1500+ HP,
    so keep exact HP up to 1899 to prevent stale unreachable-room cache collisions.
    """
    clamped = min(1899, max(0, int(e_val)))
    return (clamped // 10) if has_varia else clamped


def _heated_elevator_extra_heat(step_heat: int) -> int:
    """Extra heat-HP equivalent frames for aligning/riding a fast elevator without Varia.

    With ``heat_frames_to_hp`` at Basic 4.0x (1 HP/frame) and ``fast_elevators=True``:
    - Tiny heated elevator vestibules (e.g. Lower Norfair Elevator 0xAF3F, 30-45f) add +10 HP
      (matching 30-48 unscaled ``simpleHeatFrames`` = 8-12 HP) so 99-HP routes stay viable.
    - Large heated elevator halls (e.g. Main Hall 0xB236, 220-480f) add ~50-105 HP
      (matching 188 unscaled ``simpleHeatFrames`` = 47 HP plus boarding alignment).
    """
    if step_heat <= 0:
        return 0
    if step_heat < 100:
        return 10
    return min(105, int(step_heat * 0.20) + 15)


_ROOM_BIG_BOY = 0xDCB1


def _is_big_boy_drain(room_id: int, nr: Any) -> bool:
    """True when ``nr`` is the Big Boy Room Baby Metroid regular-energy drain (sets main HP to 1)."""
    return room_id == _ROOM_BIG_BOY and "Get Drained" in (getattr(nr, "strat_names", ()) or ())


def _is_elevator_node(node: Any) -> bool:
    return node is not None and "elevator" in str(getattr(node, "node_sub_type", "") or "").lower()


def _canonical_item_name(raw: str | None) -> str:
    if not raw:
        return "Nothing"
    s = str(raw).strip()
    return s if s else "Nothing"


def _boss_flag_to_room() -> dict[str, int]:
    return {flag: rid for rid, flag in BOSS_ROOM_FLAGS.items()}


_FLAG_TO_BOSS_ROOM = _boss_flag_to_room()


def _is_boss_loadout(
    items: Any,
    max_hp: int,
    max_supers: int,
    *,
    preset: str = "Basic",
) -> bool:
    """Sufficient loadout to prioritize objective bosses ahead of remaining non-essential upgrades."""
    item_set = set(items)
    rk = preset_rank(preset)
    if rk >= preset_rank("Extreme"):
        return {"Charge", "Varia"} <= item_set and max_hp >= 299 and max_supers >= 5
    if rk >= preset_rank("Hard"):
        return {"Charge", "Varia"} <= item_set and max_hp >= 399 and max_supers >= 10
    if rk >= preset_rank("Medium"):
        return {"Charge", "Varia", "Gravity"} <= item_set and max_hp >= 399 and max_supers >= 10
    return {"Charge", "Varia", "Gravity"} <= item_set and max_hp >= 499 and max_supers >= 10


# Ordered (escape_timer_multiplier, preset_name) reference points from MapRandomizer v123b.
_ESCAPE_MULT_PRESETS: tuple[tuple[float, str], ...] = (
    (1.03, "Insane+"),
    (1.06, "Insane"),
    (1.10, "Extreme+"),
    (1.15, "Extreme"),
    (1.20, "Expert+"),
    (1.25, "Expert"),
    (1.40, "Very Hard"),
    (1.60, "Hard"),
    (2.00, "Medium"),
    (3.60, "Basic"),
)


def detect_spoiler_preset(
    data: Mapping[str, Any],
    *,
    spoiler_path: Path | str | None = None,
) -> str:
    """Auto-detect Map Randomizer skill preset (``Basic`` .. ``Insane+``) from ``spoiler.json``."""
    valid_lower = {x.lower() for x in VALID_PRESETS}
    # 1. Explicit embedded settings if present.
    for container in (data, data.get("settings")):
        if isinstance(container, Mapping):
            sas = container.get("skill_assumption_settings")
            if isinstance(sas, Mapping):
                p = sas.get("preset")
                if isinstance(p, str) and p.strip().lower() in valid_lower:
                    return normalize_preset_name(p)

    # 2. Sibling settings.json if present next to spoiler.json.
    if spoiler_path:
        sp = Path(spoiler_path)
        sibling = sp.with_name("settings.json")
        if sibling.is_file():
            try:
                sdata = json.loads(sibling.read_text(encoding="utf-8"))
                p = (sdata.get("skill_assumption_settings") or {}).get("preset")
                if isinstance(p, str) and p.strip().lower() in valid_lower:
                    return normalize_preset_name(p)
            except (OSError, json.JSONDecodeError, ValueError):
                pass

    # 3. Escape difficulty multiplier (v123b strictly monotonic: 3.6 Basic -> 1.03 Insane+).
    esc = data.get("escape")
    if isinstance(esc, Mapping):
        raw_mult = esc.get("difficulty_multiplier")
        if isinstance(raw_mult, (int, float)) and raw_mult > 0:
            mult = float(raw_mult)
            best_mult, best_name = min(_ESCAPE_MULT_PRESETS, key=lambda pair: abs(mult - pair[0]))
            _ = best_mult
            return best_name

    # 4. Fallback: highest item difficulty tier recorded in details.
    rank = {p: i for i, p in enumerate(VALID_PRESETS)}
    best_p = "Basic"
    for step in data.get("details") or ():
        for entry in (step.get("items") or ()) if isinstance(step, Mapping) else ():
            diff = str(entry.get("difficulty") or "").strip() if isinstance(entry, Mapping) else ""
            if diff in rank and rank[diff] > rank[best_p]:
                best_p = diff
    return best_p


def _combat_boss_readiness(
    room_id: int,
    state_or_inv: Any,
    *,
    preset: str = "Basic",
) -> combat_adapter.BossReadiness:
    """Evaluate boss readiness for ``preset``, delegating to ``combat_adapter`` when it supports ``preset``."""
    canonical = normalize_preset_name(preset)
    try:
        sig = inspect.signature(combat_adapter.boss_readiness)
        if "preset" in sig.parameters:
            return combat_adapter.boss_readiness(room_id, state_or_inv, preset=canonical)
    except (TypeError, ValueError):
        pass

    base = combat_adapter.boss_readiness(room_id, state_or_inv)
    if canonical == "Basic" or base.ready:
        return base

    # Fallback Medium/Hard boss readiness aligned with MapRandomizer v123b proficiencies
    # & notables when combat_adapter does not yet accept `preset`.
    if isinstance(state_or_inv, Mapping):
        items = frozenset(state_or_inv.get("items") or ())
        energy = int(state_or_inv.get("energy", 99))
        reserve = int(state_or_inv.get("reserve_energy", 0))
        missiles = int(state_or_inv.get("missiles", 0))
        supers = int(state_or_inv.get("supers", 0))
        pbs = int(state_or_inv.get("power_bombs", 0))
    else:
        items = frozenset(getattr(state_or_inv, "items", ()))
        energy = int(getattr(state_or_inv, "energy", getattr(state_or_inv, "health", 99)))
        reserve = int(getattr(state_or_inv, "reserve_energy", getattr(state_or_inv, "reserve_health", 0)))
        missiles = _available_ammo(state_or_inv, "Missile")
        supers = _available_ammo(state_or_inv, "Super")
        pbs = _available_ammo(state_or_inv, "PowerBomb")
    total_hp = energy + reserve
    ammo_eq = 100 * missiles + 300 * supers
    has_charge = "Charge" in items
    has_varia = "Varia" in items
    has_gravity = "Gravity" in items
    has_grapple = "Grapple" in items
    has_morph = "Morph" in items
    has_ice = "Ice" in items
    has_wave = "Wave" in items
    has_plasma = "Plasma" in items
    has_speed = "SpeedBooster" in items
    has_xray = "XRayScope" in items
    is_hard = preset_rank(canonical) >= preset_rank("Hard")

    meta = combat_adapter.BOSS_ROOM_MAP[int(room_id)]
    if room_id == combat_adapter.ROOM_PHANTOON:
        hp_min = 99 if is_hard else 149
        if total_hp >= hp_min and (has_charge or missiles >= 15 or supers >= 5 or ammo_eq >= 2000):
            return combat_adapter.BossReadiness(meta.boss_id, meta.room_id, meta.flag_name, True, "phantoon_hard", (), hp_min, 0)
    elif room_id == combat_adapter.ROOM_BOTWOON:
        hp_min = 149 if is_hard else 199
        can_back = (has_charge and has_wave) or (is_hard and has_charge and has_plasma and has_xray and pbs >= 3)
        if total_hp >= hp_min and (has_charge or ammo_eq >= 3000 or can_back):
            return combat_adapter.BossReadiness(meta.boss_id, meta.room_id, meta.flag_name, True, "botwoon_hard", (), hp_min, 0)
    elif room_id == combat_adapter.ROOM_DRAYGON:
        hp_min = 199 if is_hard else 249
        if has_grapple and total_hp >= hp_min:
            return combat_adapter.BossReadiness(meta.boss_id, meta.room_id, meta.flag_name, True, "draygon_grapple", (), hp_min, 0)
        if has_gravity and total_hp >= hp_min and (has_speed or has_charge or ammo_eq >= 5000):
            return combat_adapter.BossReadiness(meta.boss_id, meta.room_id, meta.flag_name, True, "draygon_hard", (), hp_min, 0)
    elif room_id == combat_adapter.ROOM_GOLDEN_TORIZO:
        hp_min = 199 if is_hard else 299
        if has_varia and total_hp >= hp_min and (has_charge or supers >= 15):
            return combat_adapter.BossReadiness(meta.boss_id, meta.room_id, meta.flag_name, True, "golden_torizo_safe_spot", (), hp_min, 0)
    elif room_id == combat_adapter.ROOM_RIDLEY:
        hp_min = (299 if has_varia else 799) if is_hard else 399
        offense_ok = has_charge or ammo_eq >= 12000 or (has_morph and pbs >= 5 and ammo_eq >= 6000)
        if (has_varia or is_hard) and total_hp >= hp_min and offense_ok:
            return combat_adapter.BossReadiness(meta.boss_id, meta.room_id, meta.flag_name, True, "ridley_hard", (), hp_min, 0)
    elif room_id == ROOM_MOTHER_BRAIN:
        hp_min = 301 if has_varia else 601
        has_zeb_skip = (has_morph and (has_ice or has_speed)) if is_hard else False
        ammo_min = 3000 if has_zeb_skip else 6000
        if total_hp >= hp_min and ammo_eq >= ammo_min and (has_charge or ammo_eq >= 12000):
            return combat_adapter.BossReadiness(meta.boss_id, meta.room_id, meta.flag_name, True, "mother_brain_hard", (), hp_min, ammo_min)
    return base


def ready_boss_rooms_for_preset(
    state_or_inv: Any,
    defeated_flags: Any = frozenset(),
    *,
    preset: str = "Basic",
) -> frozenset[int]:
    """Return undefeated boss room IDs ready under ``preset``."""
    canonical = normalize_preset_name(preset)
    if canonical == "Basic":
        return combat_adapter.ready_boss_rooms(state_or_inv, defeated_flags)
    try:
        sig = inspect.signature(combat_adapter.ready_boss_rooms)
        if "preset" in sig.parameters:
            return combat_adapter.ready_boss_rooms(state_or_inv, defeated_flags, preset=canonical)
    except (TypeError, ValueError):
        pass
    defeated = frozenset(defeated_flags)
    ready: list[int] = []
    for rid, meta in combat_adapter.BOSS_ROOM_MAP.items():
        if meta.flag_name in defeated or meta.boss_id in defeated:
            continue
        if rid == ROOM_MOTHER_BRAIN and (defeated & _MOTHER_BRAIN_DEFEATED_FLAGS):
            continue
        if _combat_boss_readiness(rid, state_or_inv, preset=canonical).ready:
            ready.append(rid)
    return frozenset(ready)


class SpoilerGuide:
    """Complete-map spoiler planner that drives :func:`run_blind_maprando` cleanly."""

    def __init__(
        self,
        logic: RoomLogicIndexLike,
        *,
        door_links: dict[tuple[int, int], tuple[int, int]],
        one_way_links: frozenset[tuple[int, int]],
        door_locks: dict[tuple[int, int], str],
        item_locations: dict[tuple[int, int], str],
        item_spheres: dict[tuple[int, int], int],
        objectives: tuple[str, ...],
        escape_rooms: tuple[int, ...],
        refills: dict[tuple[int, int], str],
        spoiler_path: str = "",
        execution_stats: ExecutionStats | None = None,
        preset: str | None = None,
    ) -> None:
        self.logic = logic
        self.preset: str = (
            normalize_preset_name(preset)
            if preset is not None
            else str(getattr(logic, "preset", "Basic"))
        )
        self._preset_config: SkillPresetConfig = getattr(
            logic, "preset_config", load_skill_preset(self.preset)
        )
        self._resource_multiplier: float = float(
            getattr(logic, "resource_multiplier", self._preset_config.resource_multiplier)
        )
        self._heat_margin_hp: int = int(self._preset_config.heat_margin_hp)
        self._can_manage_reserves: bool = "canManageReserves" in getattr(
            logic, "basic_techs", ()
        )
        self.door_links = door_links
        self.one_way_links = one_way_links
        self.door_locks = door_locks
        self.item_locations = item_locations
        self.item_spheres = item_spheres
        self.objectives = objectives
        self.escape_rooms = escape_rooms
        self.refills = refills
        self.spoiler_path = spoiler_path
        self.execution_stats: ExecutionStats | None = execution_stats
        self._reach_cache: dict[tuple[Any, ...], Any] = {}
        self._spec_reach_cache: dict[tuple[Any, ...], Any] = {}
        self._exit_caps_cache: dict[tuple[Any, ...], tuple[float, frozenset[str]]] = {}
        raw_rooms = getattr(logic, "rooms", None)
        if isinstance(raw_rooms, Mapping):
            self._farm_rooms: frozenset[int] | None = frozenset(
                rid
                for rid, rm in raw_rooms.items()
                if any(getattr(st, "farm_cycle_drops", ()) for st in (getattr(rm, "basic_strats", ()) or ()))
            )
        else:
            self._farm_rooms = None

    @classmethod
    def from_file(
        cls,
        spoiler_path: Path | str,
        logic: RoomLogicIndexLike | None = None,
        *,
        preset: str | None = None,
        execution_stats: ExecutionStats | None = None,
    ) -> SpoilerGuide:
        """Parse a Map Rando ``spoiler.json`` into SNES room/node graph structures."""
        path = Path(spoiler_path)
        data = json.loads(path.read_text(encoding="utf-8"))
        return cls.from_dict(
            data,
            logic,
            preset=preset,
            spoiler_path=str(path),
            execution_stats=execution_stats,
        )

    @classmethod
    def from_dict(
        cls,
        data: Mapping[str, Any],
        logic: RoomLogicIndexLike | None = None,
        *,
        preset: str | None = None,
        spoiler_path: str = "",
        execution_stats: ExecutionStats | None = None,
    ) -> SpoilerGuide:
        """Construct a :class:`SpoilerGuide` from parsed ``spoiler.json`` data."""
        detected_preset = detect_spoiler_preset(data, spoiler_path=spoiler_path or None)
        resolved_preset = (
            normalize_preset_name(preset) if preset is not None else detected_preset
        )
        if logic is None:
            logic = RoomLogicIndex.load_preset(resolved_preset)
        elif (
            isinstance(logic, RoomLogicIndex)
            and logic.preset != resolved_preset
            and (preset is not None or detected_preset != "Basic")
        ):
            logic = RoomLogicIndex.load_preset(resolved_preset)
        game_data = data.get("game_data") or {}
        vertices = game_data.get("vertices") or []
        raw_links = game_data.get("links") or []

        mr_to_snes: dict[int, int] = {}

        def _to_snes(mr_room_id: int) -> int | None:
            if mr_room_id not in mr_to_snes:
                rm = logic.by_maprando_id(int(mr_room_id))
                mr_to_snes[mr_room_id] = rm.snes_room_id if rm is not None else -1
            val = mr_to_snes[mr_room_id]
            return None if val < 0 else val

        # 1. Physical door links, including same-room door transitions such as
        # Green Brinstar Main Shaft n7 <-> n9 (prefer Toilet Bowl 0xD408 over virtual shortcuts).
        door_links: dict[tuple[int, int], tuple[int, int]] = {}
        for lk in raw_links:
            vu = vertices[int(lk["from_vertex_id"])]
            vv = vertices[int(lk["to_vertex_id"])]
            if vu["room_id"] == vv["room_id"] and (
                lk.get("strat_name") != "Base (Cross Room)" or vu["node_id"] == vv["node_id"]
            ):
                continue
            sr = _to_snes(int(vu["room_id"]))
            dr = _to_snes(int(vv["room_id"]))
            if sr is None or dr is None:
                continue
            src = (sr, int(vu["node_id"]))
            dst = (dr, int(vv["node_id"]))
            existing = door_links.get(src)
            if existing is None or dst[0] == ROOM_TOILET_BOWL:
                door_links[src] = dst

        one_way_set: set[tuple[int, int]] = {
            src for src, dst in door_links.items() if door_links.get(dst) != src
        }
        one_way_set.add((ROOM_MOTHER_BRAIN, 1))

        # 2. Door lock colors from summary/details, applied to both sides of bidirectional doors.
        door_locks: dict[tuple[int, int], str] = {}
        for bucket_name in ("summary", "details"):
            for step in data.get(bucket_name) or ():
                for dr in step.get("doors") or ():
                    loc = dr.get("location") or {}
                    mr_id = loc.get("room_id")
                    nid = loc.get("node_id")
                    if mr_id is None or nid is None:
                        continue
                    sr = _to_snes(int(mr_id))
                    if sr is None:
                        continue
                    color = normalize_door_lock(dr.get("door_type"))
                    key = (sr, int(nid))
                    door_locks[key] = color
                    peer = door_links.get(key)
                    if peer is not None and door_links.get(peer) == key and peer not in door_locks:
                        door_locks[peer] = color

        # Mother Brain's left door is gray-locked until escape_active.
        mb_left = (ROOM_MOTHER_BRAIN, 1)
        door_locks[mb_left] = "gray"
        mb_peer = door_links.get(mb_left)
        if mb_peer is not None:
            door_locks[mb_peer] = "gray"

        # 3. All item locations and their progression spheres.
        item_locations: dict[tuple[int, int], str] = {}
        for entry in data.get("all_items") or ():
            loc = entry.get("location") or {}
            mr_id = loc.get("room_id")
            nid = loc.get("node_id")
            if mr_id is None or nid is None:
                continue
            sr = _to_snes(int(mr_id))
            if sr is None:
                continue
            item_locations[(sr, int(nid))] = _canonical_item_name(entry.get("item"))

        item_spheres: dict[tuple[int, int], int] = {}
        for step in data.get("summary") or ():
            sphere_idx = int(step.get("step", 99))
            for entry in step.get("items") or ():
                loc = entry.get("location") or {}
                mr_id = loc.get("room_id")
                nid = loc.get("node_id")
                if mr_id is None or nid is None:
                    continue
                sr = _to_snes(int(mr_id))
                if sr is None:
                    continue
                key = (sr, int(nid))
                item_spheres[key] = min(sphere_idx, item_spheres.get(key, 99))
                if key not in item_locations:
                    item_locations[key] = _canonical_item_name(entry.get("item"))

        # 4. Objectives and escape rooms.
        raw_objs = data.get("objectives") or DEFAULT_OBJECTIVES
        objectives = tuple(str(o) for o in raw_objs) if raw_objs else DEFAULT_OBJECTIVES

        name_to_snes: dict[str, int] = {}
        all_snes_rooms: set[int] = {sr for sr, _ in door_links} | {dr for dr, _ in door_links.values()}
        refills: dict[tuple[int, int], str] = {}
        for rid in all_snes_rooms:
            rm = logic.by_snes_room_id(rid)
            if rm is None:
                continue
            name_to_snes[rm.name] = rid
            for nid, node in rm.nodes.items():
                rkind = _refill_kind_for(rid, nid, node)
                if rkind is not None:
                    refills[(rid, nid)] = rkind

        escape_rooms_list: list[int] = []
        esc = data.get("escape") or {}
        for hop in esc.get("ship_route") or ():
            rname = (hop.get("from") or {}).get("room")
            if rname and rname in name_to_snes:
                rid = name_to_snes[rname]
                if not escape_rooms_list or escape_rooms_list[-1] != rid:
                    escape_rooms_list.append(rid)

        return cls(
            logic,
            door_links=door_links,
            one_way_links=frozenset(one_way_set),
            door_locks=door_locks,
            item_locations=item_locations,
            item_spheres=item_spheres,
            objectives=objectives,
            escape_rooms=tuple(escape_rooms_list),
            refills=refills,
            spoiler_path=spoiler_path,
            execution_stats=execution_stats,
            preset=resolved_preset,
        )

    def seed_world(self, world: BlindWorldGraph) -> None:
        """Populate ``world`` with the spoiler's known graph without clobbering live state."""
        if self.objectives:
            world.objectives = self.objectives
        for src, dst in self.door_links.items():
            world.door_links.setdefault(src, dst)
        for src in self.one_way_links:
            world.one_way_links.add(src)
        for key, color in self.door_locks.items():
            if key in world.opened_doors:
                continue
            peer = world.door_links.get(key)
            if (
                color not in ("gray", "wall")
                and peer is not None
                and world.door_links.get(peer) == key
                and peer in world.opened_doors
            ):
                world.opened_doors.add(key)
                world.door_locks[key] = "blue"
                continue
            world.door_locks.setdefault(key, color)
        for key, name in self.item_locations.items():
            world.seen_items.setdefault(key, name)
        for key, rkind in self.refills.items():
            world.known_refills.setdefault(key, rkind)

    # ------------------------------------------------------------------
    # Dynamic stock targets & item valuation
    # ------------------------------------------------------------------

    def _stock_targets(
        self,
        inv: InventorySnapshotLike,
        *,
        risk_level: float = 0.0,
    ) -> tuple[int, int, int, int, int]:
        """Return ``(target_hp, target_ammo_eq, target_supers, target_missiles, target_pbs)``."""
        flags = getattr(inv, "flags", frozenset())
        items = getattr(inv, "items", frozenset())
        rem_objs = [f for f in self.objectives if f not in flags]
        need_ridley = "f_DefeatedRidley" in rem_objs
        has_charge = "Charge" in items
        has_ridley_beam = has_charge and ("Plasma" in items or "Spazer" in items)

        # Target capacity cushion so bosses + Mother Brain are comfortable & reliable.
        if self.preset == "Hard":
            target_hp = 499 if need_ridley else 399
        else:
            target_hp = 599 if need_ridley else 499
        if risk_level > 0.0:
            extra_tanks = 2 if risk_level >= 0.35 else 1
            target_hp += 100 * extra_tanks
        target_ammo_eq = 10000 if has_charge else (14000 if self.preset == "Hard" else 19000)
        if need_ridley and not has_ridley_beam:
            target_ammo_eq = max(target_ammo_eq, 14000 if self.preset == "Hard" else 19000)
        target_supers = (15 if has_charge else 25) if self.preset == "Hard" else (20 if has_charge else 30)
        target_missiles = (20 if has_charge else 35) if self.preset == "Hard" else (25 if has_charge else 45)
        target_pbs = 11 if self.preset == "Hard" else 5
        return target_hp, target_ammo_eq, target_supers, target_missiles, target_pbs

    def _classify_item_priority(
        self,
        item_name: str,
        sphere: int,
        inv: InventorySnapshotLike,
        *,
        risk_level: float = 0.0,
    ) -> tuple[int, float] | None:
        """Return ``(goal_tier, bonus)`` for an uncollected item, or ``None`` to skip it.

        Lower ``goal_tier`` is chosen first:
          1 = essential movement / suit / beam / first ammo pack
          3 = needed energy / ammo capacity stock for remaining bosses & Mother Brain
          5 = optional utility / extra stock (only if nothing better)
        """
        if item_name in _SKIP_ITEMS:
            return None
        items = getattr(inv, "items", frozenset())
        max_hp = int(getattr(inv, "max_energy", 99)) + int(getattr(inv, "reserve_energy", 0))
        max_m = int(getattr(inv, "max_missiles", 0))
        max_s = int(getattr(inv, "max_supers", 0))
        max_pb = int(getattr(inv, "max_power_bombs", 0))
        max_ammo_eq = 100 * max_m + 300 * max_s
        target_hp, target_ammo_eq, target_s, target_m, target_pb = self._stock_targets(
            inv, risk_level=risk_level
        )

        # Essential unique upgrades we don't own yet.
        if item_name in _CORE_PROG_ITEMS:
            inv_key = _INV_ITEM_CHECK.get(item_name, item_name)
            if inv_key in items:
                return None
            # Sphere 1-7 items unlock the early graph quickly.
            sphere_bonus = max(0.0, 4.0 - 0.3 * sphere)
            bonus = _ITEM_BONUS.get(item_name, 3.0) + sphere_bonus
            # Early Space Jump dramatically simplifies live platforming under high failure risk.
            if item_name == "SpaceJump" and risk_level > 0.0:
                bonus += 6.0 * risk_level
            # A loadout that already wins fights goes to the bosses first; keep Morph,
            # SpaceJump, and a Ridley beam (Plasma/Spazer when Ridley remains and neither
            # is owned yet — matches combat_adapter's verified Ridley Charge+Plasma/Spazer
            # readiness) at tier 1, while other remaining upgrades drop to tier 3.
            flags = getattr(inv, "flags", frozenset())
            need_ridley_beam = (
                "f_DefeatedRidley" in self.objectives
                and "f_DefeatedRidley" not in flags
                and "Plasma" not in items
                and "Spazer" not in items
                and item_name in ("Plasma", "Spazer")
            )
            if (
                item_name not in ("Morph", "SpaceJump")
                and not need_ridley_beam
                and _is_boss_loadout(items, max_hp, max_s, preset=self.preset)
            ):
                return (3, bonus)
            return (1, bonus)

        # First pack of each ammo type is critical progression.
        if item_name == "Missile" and max_m == 0:
            return (1, 5.5)
        if item_name == "Super" and max_s == 0:
            return (1, 6.0)
        if item_name == "PowerBomb" and max_pb == 0:
            return (1, 6.0)

        # Needed stock for remaining bosses & Mother Brain.
        if item_name in ("ETank", "ReserveTank"):
            if max_hp < target_hp:
                etank_bonus = _ITEM_BONUS.get(item_name, 2.0) + (4.0 * risk_level)
                # Under high execution risk, prioritize early safety E-Tanks ahead of bosses.
                tier = 2 if (risk_level >= 0.3 and max_hp < 399 and item_name == "ETank") else 3
                return (tier, etank_bonus)
            return None
        if item_name == "Super":
            if max_s < target_s or max_ammo_eq < target_ammo_eq:
                return (3, _ITEM_BONUS["Super"])
            return None
        if item_name == "Missile":
            if max_m < target_m or max_ammo_eq < target_ammo_eq:
                # Prefer Super packs (3x ammo_eq per pickup) over extra Missile packs once >=15 Missiles.
                tier = 3 if max_m < 15 else 4
                return (tier, _ITEM_BONUS["Missile"])
            return None
        if item_name == "PowerBomb":
            if max_pb < target_pb:
                return (3, _ITEM_BONUS["PowerBomb"])
            return None

        if item_name in _OPTIONAL_ITEMS:
            inv_key = _INV_ITEM_CHECK.get(item_name, item_name)
            if inv_key not in items:
                return (5, 0.5)
        return None

    def _effective_door_lock(
        self,
        world: BlindWorldGraph,
        room_id: int,
        node_id: int,
        *,
        escape_active: bool,
    ) -> str:
        key = (room_id, node_id)
        if escape_active and key == (ROOM_MOTHER_BRAIN, 1):
            return "blue"
        if key in world.opened_doors:
            return "blue"
        color = world.door_locks.get(key)
        if color is None:
            color = self.door_locks.get(key, "blue")
        # During Map Rando escape, Hyper Beam opens red/green/yellow doors with 0 ammo
        # and enemy kill-room gray locks are unlocked; only true walls remain blocked.
        if escape_active and color not in ("wall", "closed", "closedwall"):
            return "blue"
        # If the opposite side of a bidirectional colored door was already opened, both sides are blue.
        if color not in ("blue", "gray", "wall"):
            peer = world.door_links.get(key)
            if peer is not None and world.door_links.get(peer) == key and peer in world.opened_doors:
                return "blue"
        return color

    def _can_cross_door(
        self,
        world: BlindWorldGraph,
        room_id: int,
        node_id: int,
        inv: InventorySnapshotLike,
        *,
        escape_active: bool,
    ) -> tuple[bool, tuple[str, ...]]:
        lock = self._effective_door_lock(world, room_id, node_id, escape_active=escape_active)
        if lock == "blue":
            return True, ()
        if lock == "gray":
            clear_flag = combat_adapter.MANDATORY_CLEAR_ROOMS.get(room_id)
            if clear_flag is not None and clear_flag in getattr(inv, "flags", frozenset()):
                return True, ()
        return can_open_door_lock(lock, inv)

    def _room_locks_map(
        self,
        world: BlindWorldGraph,
        room_id: int,
        *,
        escape_active: bool,
    ) -> dict[int, str]:
        locks: dict[int, str] = {}
        room = self.logic.by_snes_room_id(room_id)
        if room is None:
            return locks
        for nid in room.nodes:
            c = self._effective_door_lock(world, room_id, nid, escape_active=escape_active)
            if c != "blue":
                locks[nid] = c
        return locks

    def _boss_refill_needs(
        self,
        boss_room: int,
        inv: InventorySnapshotLike,
    ) -> tuple[bool, bool]:
        """Return ``(needs_energy, needs_ammo)`` when max capacity satisfies ``boss_room`` but current stock does not."""
        items = getattr(inv, "items", frozenset())
        cur_e = int(getattr(inv, "energy", 99))
        max_e = int(getattr(inv, "max_energy", 99))
        res_e = int(getattr(inv, "reserve_energy", 0))
        # Mother Brain without Plasma takes ~234 dE in MB2 + 300 Rainbow (#25 verified):
        # require full >=499 effective HP when capacity allows it (Basic/Medium).
        if (
            self.preset == "Basic"
            and boss_room == ROOM_MOTHER_BRAIN
            and "Plasma" not in items
            and (max_e + res_e) >= 499
            and (cur_e + res_e) < 499
        ):
            return True, False
        cur_r = _combat_boss_readiness(boss_room, inv, preset=self.preset)
        if cur_r.ready:
            return False, False
        cur_m = int(getattr(inv, "missiles", 0))
        max_m = int(getattr(inv, "max_missiles", 0))
        cur_s = int(getattr(inv, "supers", 0))
        max_s = int(getattr(inv, "max_supers", 0))
        cur_pb = int(getattr(inv, "power_bombs", 0))
        max_pb = int(getattr(inv, "max_power_bombs", 0))
        full_probe = {
            "items": items,
            "energy": max_e,
            "reserve_energy": res_e,
            "missiles": max_m,
            "supers": max_s,
            "power_bombs": max_pb,
        }
        if not _combat_boss_readiness(boss_room, full_probe, preset=self.preset).ready:
            return False, False
        ammo_only_probe = {
            "items": items,
            "energy": cur_e,
            "reserve_energy": res_e,
            "missiles": max_m,
            "supers": max_s,
            "power_bombs": max_pb,
        }
        energy_only_probe = {
            "items": items,
            "energy": max_e,
            "reserve_energy": res_e,
            "missiles": cur_m,
            "supers": cur_s,
            "power_bombs": cur_pb,
        }
        need_e = not _combat_boss_readiness(boss_room, ammo_only_probe, preset=self.preset).ready
        need_a = not _combat_boss_readiness(boss_room, energy_only_probe, preset=self.preset).ready
        return need_e, need_a

    def _boss_needs_refill_only(
        self,
        boss_room: int,
        inv: InventorySnapshotLike,
    ) -> bool:
        """True when max capacity/items satisfy ``boss_room`` but current HP/ammo is too low."""
        need_e, need_a = self._boss_refill_needs(boss_room, inv)
        return need_e or need_a

    # ------------------------------------------------------------------
    # Guided goal selection over the full spoiler graph
    # ------------------------------------------------------------------

    def choose_next_goal(
        self,
        world: BlindWorldGraph,
        current_room: int,
        current_node: int,
        inv: InventorySnapshotLike,
        *,
        boss_ready_rooms: frozenset[int] = frozenset(),
        require_safe_return: bool = True,
        max_retries: int = 3,
        low_energy_threshold: int = 40,
        need_ammo_refill: bool = False,
        escape_active: bool = False,
        execution_stats: ExecutionStats | None = None,
        entry_runway_tiles: float = 0.0,
        _ignore_stats: bool = False,
        _allow_recovery_only: bool = True,
    ) -> ExplorationPlan | None:
        """Select the highest-priority guided goal over the complete spoiler graph."""
        self.seed_world(world)
        if escape_active:
            require_safe_return = False
            inv = _escape_effective_inv(inv)

        raw_stats = (
            execution_stats
            if execution_stats is not None
            else (self.execution_stats if self.execution_stats is not None else world.execution_stats)
        )
        active_stats = None if _ignore_stats else raw_stats
        risk_level = active_stats.overall_risk_level() if active_stats is not None else 0.0

        inv_items_key = frozenset(getattr(inv, "items", frozenset()))
        inv_flags_key = frozenset(getattr(inv, "flags", frozenset()))
        has_varia = "Varia" in inv_items_key
        energy = int(getattr(inv, "energy", 99))
        max_energy = int(getattr(inv, "max_energy", 99))
        reserve_energy = int(getattr(inv, "reserve_energy", 0))
        effective_energy = int(
            getattr(inv, "effective_energy", energy + reserve_energy)
        )
        max_eff_energy = max(effective_energy, max_energy + reserve_energy)
        avail_m = _available_ammo(inv, "Missile")
        avail_s = _available_ammo(inv, "Super")
        avail_pb = _available_ammo(inv, "PowerBomb")
        max_missiles = max(avail_m, int(getattr(inv, "max_missiles", avail_m)))
        max_supers = max(avail_s, int(getattr(inv, "max_supers", avail_s)))
        max_power_bombs = max(avail_pb, int(getattr(inv, "max_power_bombs", avail_pb)))

        inv_ammo_key = (
            min(10, avail_m),
            min(5, avail_s),
            min(5, avail_pb),
            _energy_bucket(effective_energy, has_varia=has_varia),
        )
        local_reach_cache: dict[tuple[int, int, tuple[int, int, int, int]], Any] = {}
        refreshed_inv_cache: dict[tuple[int, int, int, int], InventorySnapshotLike] = {}

        def _inv_for_rem(
            rem_e: int, rem_m: int, rem_s: int, rem_pb: int
        ) -> tuple[InventorySnapshotLike, tuple[int, int, int, int]]:
            if (
                rem_e <= effective_energy
                and rem_m <= avail_m
                and rem_s <= avail_s
                and rem_pb <= avail_pb
            ):
                return inv, inv_ammo_key
            rkey = (
                min(10, max(avail_m, rem_m)),
                min(5, max(avail_s, rem_s)),
                min(5, max(avail_pb, rem_pb)),
                _energy_bucket(max(effective_energy, rem_e), has_varia=has_varia),
            )
            cached_inv = refreshed_inv_cache.get(rkey)
            if cached_inv is None:
                cached_inv = InventorySnapshot(
                    items=inv_items_key,
                    flags=inv_flags_key,
                    energy=max(energy, rem_e - reserve_energy),
                    max_energy=max(max_energy, rem_e - reserve_energy),
                    reserve_energy=reserve_energy,
                    missiles=max(avail_m, rem_m),
                    max_missiles=max(max_missiles, rem_m),
                    supers=max(avail_s, rem_s),
                    max_supers=max(max_supers, rem_s),
                    power_bombs=max(avail_pb, rem_pb),
                    max_power_bombs=max(max_power_bombs, rem_pb),
                )
                refreshed_inv_cache[rkey] = cached_inv
            return cached_inv, rkey

        fast_reach = bool(getattr(self.logic, "_supports_fast_reach", False))
        farm_fn = getattr(self.logic, "farm_spots_in_room", None)
        local_farm_cache: dict[tuple[int, int, str, tuple[int, int, int, int]], tuple[Any, ...]] = {}

        def _get_farm_spots(
            room_id: int,
            node_id: int,
            use_inv: InventorySnapshotLike,
            ammo_key: tuple[int, int, int, int],
            resource: str,
        ) -> tuple[Any, ...]:
            if not callable(farm_fn):
                return ()
            if self._farm_rooms is not None and room_id not in self._farm_rooms:
                return ()
            fkey = (room_id, node_id, resource, ammo_key)
            cached_sp = local_farm_cache.get(fkey)
            if cached_sp is None:
                locks_f = self._room_locks_map(world, room_id, escape_active=False)
                cached_sp = tuple(
                    farm_fn(room_id, node_id, use_inv, resource=resource, door_locks=locks_f) or ()
                )
                local_farm_cache[fkey] = cached_sp
            return cached_sp

        # Precompute incoming cross-room runway lengths and exit capabilities for blue/open physical door links.
        # In Basic, cap runway to EXECUTABLE_LEAVE_RUNWAY_MAX_TILES (7.5 tiles).
        # In Medium/Hard, unlock full physical runway lengths and cross-room exit capabilities
        # (leaveWithSpark, leaveShinecharged, leaveWithMockball, leaveWithPlatformBelow, etc.)
        # evaluated against current inventory so Hard cross-room strats are faithfully modeled.
        incoming_runway: dict[tuple[int, int], float] = {}
        incoming_caps: dict[tuple[int, int], frozenset[str]] = {}
        exit_caps_fn = getattr(self.logic, "exit_capabilities_for_door", None)
        if fast_reach:
            for (sr, sn), (dr, dn) in world.door_links.items():
                if self.preset == "Basic":
                    if self._effective_door_lock(world, sr, sn, escape_active=escape_active) != "blue":
                        continue
                    if self._effective_door_lock(world, dr, dn, escape_active=escape_active) != "blue":
                        continue
                else:
                    if not self._can_cross_door(world, sr, sn, inv, escape_active=escape_active)[0]:
                        continue
                    dst_lk = self._effective_door_lock(world, dr, dn, escape_active=escape_active)
                    if dst_lk in ("gray", "grey", "wall", "closed", "closedwall"):
                        continue
                srm = self.logic.by_snes_room_id(sr)
                if srm is None:
                    continue
                if self.preset == "Basic":
                    rlen = min(
                        EXECUTABLE_LEAVE_RUNWAY_MAX_TILES,
                        float((getattr(srm, "leave_runway_tiles", None) or {}).get(sn, 0.0)),
                    )
                    caps_here: frozenset[str] = frozenset()
                elif callable(exit_caps_fn):
                    ck = (sr, sn, inv_items_key, inv_flags_key)
                    cached_ec = self._exit_caps_cache.get(ck)
                    if cached_ec is None:
                        inv_snap = (
                            inv
                            if isinstance(inv, InventorySnapshot)
                            else InventorySnapshot(
                                items=inv_items_key,
                                flags=inv_flags_key,
                                energy=energy,
                                max_energy=max_energy,
                                reserve_energy=reserve_energy,
                                missiles=avail_m,
                                max_missiles=max_missiles,
                                supers=avail_s,
                                max_supers=max_supers,
                                power_bombs=avail_pb,
                                max_power_bombs=max_power_bombs,
                            )
                        )
                        cached_ec = exit_caps_fn(sr, sn, inv_snap)
                        if len(self._exit_caps_cache) > 8000:
                            self._exit_caps_cache.clear()
                        self._exit_caps_cache[ck] = cached_ec
                    rlen, caps_here = cached_ec
                else:
                    rlen = float((getattr(srm, "leave_runway_max_tiles", None) or getattr(srm, "leave_runway_tiles", None) or {}).get(sn, 0.0))
                    caps_here = frozenset((getattr(srm, "leave_conditions", None) or {}).get(sn, ()))
                if rlen > 0.0 and rlen > incoming_runway.get((dr, dn), 0.0):
                    incoming_runway[(dr, dn)] = rlen
                if caps_here:
                    prev_c = incoming_caps.get((dr, dn), frozenset())
                    incoming_caps[(dr, dn)] = prev_c | caps_here

            # Pass 2 (Medium/Hard): propagate chained entrance->exit strats (e.g.
            # Landing Site leaveWithRunway -> Boyon Gate Hall Come In Shinecharging, Leave Shinecharged).
            if self.preset != "Basic" and callable(exit_caps_fn):
                inv_snap_p2 = (
                    inv
                    if isinstance(inv, InventorySnapshot)
                    else InventorySnapshot(
                        items=inv_items_key,
                        flags=inv_flags_key,
                        energy=energy,
                        max_energy=max_energy,
                        reserve_energy=reserve_energy,
                        missiles=avail_m,
                        max_missiles=max_missiles,
                        supers=avail_s,
                        max_supers=max_supers,
                        power_bombs=avail_pb,
                        max_power_bombs=max_power_bombs,
                    )
                )
                for _chain_pass in range(2):
                    changed = False
                    for (sr, sn), (dr, dn) in world.door_links.items():
                        srm = self.logic.by_snes_room_id(sr)
                        if srm is None:
                            continue
                        ex_strats = getattr(srm, "exit_strats", ())
                        if not any(
                            st.to_node == sn and st.entrance_condition not in (None, "comeInNormally")
                            for st in ex_strats
                        ):
                            continue
                        if not self._can_cross_door(world, sr, sn, inv, escape_active=escape_active)[0]:
                            continue
                        dst_lk = self._effective_door_lock(world, dr, dn, escape_active=escape_active)
                        if dst_lk in ("gray", "grey", "wall", "closed", "closedwall"):
                            continue
                        rlen2, caps2 = exit_caps_fn(
                            sr, sn, inv_snap_p2, incoming_runway=incoming_runway, incoming_caps=incoming_caps
                        )
                        if rlen2 > incoming_runway.get((dr, dn), 0.0):
                            incoming_runway[(dr, dn)] = rlen2
                            changed = True
                        prev_c = incoming_caps.get((dr, dn), frozenset())
                        if caps2 and not caps2.issubset(prev_c):
                            incoming_caps[(dr, dn)] = prev_c | caps2
                            changed = True
                    if not changed:
                        break

        cur_room_model_init = self.logic.by_snes_room_id(current_room)
        cur_node_model_init = (
            cur_room_model_init.nodes.get(current_node)
            if cur_room_model_init is not None
            else None
        )
        cur_entry_runway_valid = (
            cur_node_model_init is not None
            and _is_traversable_door_node(cur_node_model_init)
            and self._effective_door_lock(
                world, current_room, current_node, escape_active=escape_active
            ) == "blue"
        )
        validated_entry_runway = (
            max(0.0, float(entry_runway_tiles)) if cur_entry_runway_valid else 0.0
        )

        def get_reach(
            room_id: int,
            entry_node: int,
            *,
            use_inv: InventorySnapshotLike = inv,
            ammo_key: tuple[int, int, int, int] = inv_ammo_key,
        ) -> Any:
            runway_t = (
                validated_entry_runway
                if (room_id == current_room and entry_node == current_node)
                else incoming_runway.get((room_id, entry_node), 0.0)
            )
            entry_caps = (
                frozenset()
                if (room_id == current_room and entry_node == current_node)
                else incoming_caps.get((room_id, entry_node), frozenset())
            )
            key = (room_id, entry_node, ammo_key, runway_t, entry_caps)
            if key not in local_reach_cache:
                room = self.logic.by_snes_room_id(room_id)
                if room is None:
                    local_reach_cache[key] = None
                else:
                    eff_inv = world._optimistic_inv_for_room(room_id, use_inv, entry_node=entry_node)
                    eff_flags_key = (
                        inv_flags_key
                        if eff_inv is use_inv
                        else frozenset(getattr(eff_inv, "flags", frozenset()))
                    )
                    cleared_obs = world._cleared_obstacles_for_room(
                        room_id,
                        room,
                        eff_inv,
                        allow_auto_clear=(room_id != current_room),
                        entry_node=entry_node,
                        carry_entry_obstacles=(room_id == current_room and entry_node == current_node),
                    )
                    locks_map = self._room_locks_map(world, room_id, escape_active=escape_active)
                    gkey = (
                        room_id,
                        entry_node,
                        inv_items_key,
                        eff_flags_key,
                        ammo_key,
                        tuple(sorted(locks_map.items())),
                        cleared_obs,
                        runway_t,
                        entry_caps,
                    )
                    cached = self._reach_cache.get(gkey)
                    if cached is None:
                        reach_kw: dict[str, Any] = {"door_locks": locks_map}
                        if cleared_obs:
                            reach_kw["cleared_obstacles"] = cleared_obs
                        if fast_reach:
                            reach_kw["return_analysis"] = "none"
                            reach_kw["compute_blocked"] = False
                            if runway_t > 0.0:
                                reach_kw["entry_runway_tiles"] = runway_t
                            if entry_caps:
                                reach_kw["entry_capabilities"] = entry_caps
                        cached = self.logic.reachable_in_room(room_id, entry_node, eff_inv, **reach_kw)
                        if len(self._reach_cache) > 8000:
                            self._reach_cache.clear()
                        self._reach_cache[gkey] = cached
                    local_reach_cache[key] = cached
            return local_reach_cache[key]

        start_boss_actually_ready: dict[int, bool] = {
            br: _combat_boss_readiness(br, inv, preset=self.preset).ready for br in boss_ready_rooms
        }

        def _boss_ready_at(boss_r: int, rem_tuple: tuple[int, int, int, int]) -> bool:
            """Check whether ``boss_r`` remains ready after en-route HP/ammo costs."""
            if boss_r not in boss_ready_rooms:
                return False
            re, rm, rs, rpb = rem_tuple
            # Verified #25 thresholds under Basic: no-Plasma Mother Brain needs >=499 arrival HP when
            # capacity has headroom (>=599), or >=440 when capped at 499; Golden Torizo needs Charge+Plasma/beams.
            if (
                self.preset == "Basic"
                and boss_r == ROOM_MOTHER_BRAIN
                and "Plasma" not in inv_items_key
                and max_eff_energy >= 499
            ):
                mb_arr_floor = 499 if max_eff_energy >= 599 else 440
                if re < mb_arr_floor:
                    return False
            if (
                self.preset == "Basic"
                and boss_r == combat_adapter.ROOM_GOLDEN_TORIZO
                and not (
                    (
                        "Charge" in inv_items_key
                        and (
                            "Plasma" in inv_items_key
                            or (re >= 499 and bool(inv_items_key & {"Ice", "Spazer", "Wave"}))
                        )
                    )
                    or rs >= 25
                )
            ):
                return False
            if not start_boss_actually_ready.get(boss_r, False):
                return True
            if re >= effective_energy and rm >= avail_m and rs >= avail_s and rpb >= avail_pb:
                return True
            main_e = min(max_energy, max(0, re))
            res_e = max(0, re - main_e)
            arr_probe = {
                "items": inv_items_key,
                "energy": main_e,
                "reserve_energy": res_e,
                "missiles": rm,
                "supers": rs,
                "power_bombs": rpb,
            }
            return _combat_boss_readiness(boss_r, arr_probe, preset=self.preset).ready

        # Multi-resource Pareto Dijkstra (G4): retain up to MAX_LABELS non-dominated
        # remaining-resource outcomes (rem_e, rem_m, rem_s, rem_pb) per state, with
        # refills, resource pickups, and Energy/PB/Super/empty-Missile farms modeled as
        # in-search transitions.
        _MAX_LABELS = 4
        _REFILL_TRANSITION_COST = 1.5
        _REPL_E = 1
        _REPL_MS = 2
        _REPL_PB1 = 4
        _REPL_PB2 = 8
        _REPL_S = 16
        start_state = (current_room, current_node, current_node)
        start_rem = (effective_energy, avail_m, avail_s, avail_pb)

        label_state: list[tuple[int, int, int]] = [start_state]
        label_cost: list[float] = [0.0]
        label_rem: list[tuple[int, int, int, int]] = [start_rem]
        label_dmg: list[int] = [0]
        label_parent: list[tuple[int, GoalStep] | None] = [None]
        label_is_replenish: list[bool] = [False]
        label_replenish_mask: list[int] = [0]
        label_obs: list[frozenset[str]] = [frozenset()]
        accepted: dict[tuple[int, int, int], list[int]] = defaultdict(list)
        # Track queued/accepted (cost, rem) pairs per state so dominated pushes never bloat the heap.
        queued_best: dict[tuple[int, int, int], list[tuple[float, tuple[int, int, int, int]]]] = defaultdict(list)
        queued_best[start_state].append((0.0, start_rem))

        def _is_dominated(state_key: tuple[int, int, int], rem: tuple[int, int, int, int]) -> bool:
            existing = accepted.get(state_key)
            if not existing:
                return False
            re, rm, rs, rpb = rem
            for lid in existing:
                ae, am, as_, apb = label_rem[lid]
                if ae >= re and am >= rm and as_ >= rs and apb >= rpb:
                    return True
            return len(existing) >= _MAX_LABELS

        def _push_label(
            nxt_state: tuple[int, int, int],
            nxt_cost: float,
            nxt_rem: tuple[int, int, int, int],
            nxt_dmg: int,
            parent_lid: int,
            step: GoalStep,
            *,
            is_replenish: bool = False,
            replenish_bits: int = 0,
            cleared_obs: frozenset[str] = frozenset(),
        ) -> None:
            if _is_dominated(nxt_state, nxt_rem):
                return
            re, rm, rs, rpb = nxt_rem
            qlist = queued_best[nxt_state]
            for qc, (qe, qm, qs, qpb) in qlist:
                if qc <= nxt_cost and qe >= re and qm >= rm and qs >= rs and qpb >= rpb:
                    return
            # Evict any queued entries strictly dominated by this cheaper/richer label.
            qlist[:] = [
                entry
                for entry in qlist
                if not (
                    nxt_cost <= entry[0]
                    and re >= entry[1][0]
                    and rm >= entry[1][1]
                    and rs >= entry[1][2]
                    and rpb >= entry[1][3]
                )
            ]
            qlist.append((nxt_cost, nxt_rem))
            lid = len(label_state)
            label_state.append(nxt_state)
            label_cost.append(nxt_cost)
            label_rem.append(nxt_rem)
            label_dmg.append(nxt_dmg)
            label_parent.append((parent_lid, step))
            label_is_replenish.append(is_replenish)
            label_replenish_mask.append(label_replenish_mask[parent_lid] | replenish_bits)
            label_obs.append(cleared_obs)
            heappush(heap, (nxt_cost, lid))

        heap: list[tuple[float, int]] = [(0.0, 0)]
        escape_room_set = frozenset(self.escape_rooms)
        blocked_boss_rooms_reached: set[int] = set()
        drained_boss_rooms_reached: set[int] = set()
        sealed_boss_doors = _sealed_boss_back_doors_for(self.logic, inv)

        while heap:
            cost, lid = heappop(heap)
            state = label_state[lid]
            rem = label_rem[lid]
            if _is_dominated(state, rem):
                continue
            accepted[state].append(lid)

            room_id, node_id, entry_node = state
            rem_e, rem_m, rem_s, rem_pb = rem
            cur_dmg = label_dmg[lid]
            cur_inv, cur_ammo_key = _inv_for_rem(rem_e, rem_m, rem_s, rem_pb)

            room = self.logic.by_snes_room_id(room_id)
            cur_node_model = room.nodes.get(node_id) if room is not None else None

            # In-search resource replenishment transitions (at most once for Energy/Missile
            # and up to twice for PB when depleted across multi-room bomb-block gauntlets).
            cur_rmask = label_replenish_mask[lid]
            pb_next_bit = (
                _REPL_PB1
                if not (cur_rmask & _REPL_PB1)
                else (_REPL_PB2 if (not (cur_rmask & _REPL_PB2) and rem_pb <= max(1, max_power_bombs - 2)) else 0)
            )
            if not escape_active and cur_node_model is not None:
                self_f = world.failed_attempts.get((room_id, node_id, node_id), 0)
                if self_f < max_retries:
                    rk = _refill_kind_for(room_id, node_id, cur_node_model)
                    if rk is not None and (room_id, node_id) not in world._refill_used_since_move:
                        if rk == "ship":
                            new_rem = (
                                max(rem_e, max_eff_energy),
                                max(rem_m, max_missiles),
                                max(rem_s, max_supers),
                                max(rem_pb, max_power_bombs),
                            )
                            can_gain = (
                                (new_rem[0] > rem_e and not (cur_rmask & _REPL_E))
                                or ((new_rem[1] > rem_m or new_rem[2] > rem_s) and not (cur_rmask & _REPL_MS))
                                or (new_rem[3] > rem_pb and pb_next_bit != 0)
                            )
                            set_bits = _REPL_E | _REPL_MS | (pb_next_bit if new_rem[3] > rem_pb else 0)
                        elif rk == "energy":
                            new_rem = (max(rem_e, max_eff_energy), rem_m, rem_s, rem_pb)
                            can_gain = new_rem[0] > rem_e and not (cur_rmask & _REPL_E)
                            set_bits = _REPL_E
                        elif rk == "missile":
                            new_rem = (rem_e, max(rem_m, max_missiles), rem_s, rem_pb)
                            can_gain = new_rem[1] > rem_m and not (cur_rmask & _REPL_MS)
                            set_bits = _REPL_MS
                        else:
                            new_rem = rem
                            can_gain = False
                            set_bits = 0
                        if new_rem != rem and can_gain:
                            _push_label(
                                (room_id, node_id, node_id),
                                cost + _REFILL_TRANSITION_COST + 2.5 * self_f,
                                new_rem,
                                0 if rk in ("ship", "energy") else cur_dmg,
                                lid,
                                GoalStep(
                                    room_id=room_id,
                                    from_node=node_id,
                                    to_node=node_id,
                                    kind="intra_refill",
                                    node_sub_type=rk,
                                ),
                                is_replenish=True,
                                replenish_bits=set_bits,
                            )
                    elif (
                        _is_item_node(cur_node_model)
                        and (room_id, node_id) not in world.collected_items
                    ):
                        iname = self.item_locations.get((room_id, node_id))
                        need_etank = iname == "ETank" and rem_e < max_eff_energy and not (cur_rmask & _REPL_E)
                        need_pb = iname == "PowerBomb" and rem_pb < max_power_bombs and pb_next_bit != 0
                        need_s = iname == "Super" and rem_s < max_supers and rem_s < 3 and not (cur_rmask & _REPL_MS)
                        need_m = iname == "Missile" and rem_m < max_missiles and rem_m < 10 and not (cur_rmask & _REPL_MS)
                        if need_etank or need_pb or need_s or need_m:
                            if iname == "ETank":
                                new_rem = (max(rem_e, max_eff_energy + 100), rem_m, rem_s, rem_pb)
                                set_bits = _REPL_E
                            elif iname == "PowerBomb":
                                new_rem = (rem_e, rem_m, rem_s, max(rem_pb, max_power_bombs) + 5)
                                set_bits = pb_next_bit
                            elif iname == "Super":
                                new_rem = (rem_e, rem_m, max(rem_s, max_supers) + 5, rem_pb)
                                set_bits = _REPL_MS
                            else:
                                new_rem = (rem_e, max(rem_m, max_missiles) + 5, rem_s, rem_pb)
                                set_bits = _REPL_MS
                            if new_rem != rem:
                                _push_label(
                                    (room_id, node_id, node_id),
                                    cost + _REFILL_TRANSITION_COST + 2.5 * self_f,
                                    new_rem,
                                    0 if iname == "ETank" else cur_dmg,
                                    lid,
                                    GoalStep(
                                        room_id=room_id,
                                        from_node=node_id,
                                        to_node=node_id,
                                        kind="intra_item",
                                        node_sub_type=_node_sub_type_for(room_id, node_id, cur_node_model),
                                    ),
                                    is_replenish=True,
                                    replenish_bits=set_bits,
                                )
                    elif callable(farm_fn) and (
                        (self._farm_rooms is not None and room_id in self._farm_rooms)
                        or (
                            self._farm_rooms is None
                            and (
                                not getattr(room, "basic_strats", None)
                                or any(getattr(st, "farm_cycle_drops", ()) for st in room.basic_strats)
                            )
                        )
                    ):
                        farm_f = max(
                            world.farm_failures(room_id, node_id),
                            world.farm_failures(room_id, entry_node),
                        )
                        if farm_f < max_retries:
                            # Prefer entry-door farm nodes over internal junction nodes (e.g. Double Chamber n5).
                            non_entry_pen = 4.0 if node_id != entry_node else 0.0
                            if (
                                rem_pb < max_power_bombs
                                and (rem_pb <= 1 or rem_pb <= max_power_bombs - 2)
                                and pb_next_bit != 0
                            ):
                                pb_spots = _get_farm_spots(room_id, node_id, cur_inv, cur_ammo_key, "PowerBomb")
                                if pb_spots:
                                    best_pb_spot = min(
                                        pb_spots,
                                        key=lambda sp: self._farm_spot_overhead(
                                            sp, 2.0, "PowerBomb", inv=cur_inv
                                        ),
                                    )
                                    pb_farm_overhead = self._farm_spot_overhead(
                                        best_pb_spot, 2.0, "PowerBomb", inv=cur_inv
                                    )
                                    _push_label(
                                        (room_id, node_id, node_id),
                                        cost + _REFILL_TRANSITION_COST + pb_farm_overhead + non_entry_pen + 2.5 * farm_f,
                                        (rem_e, rem_m, rem_s, max_power_bombs),
                                        cur_dmg,
                                        lid,
                                        GoalStep(
                                            room_id=room_id,
                                            from_node=node_id,
                                            to_node=node_id,
                                            kind="farm",
                                            node_sub_type="PowerBomb",
                                        ),
                                        is_replenish=True,
                                        replenish_bits=pb_next_bit,
                                    )
                            if (
                                max_eff_energy - rem_e >= 40
                                and rem_e < (min(max_eff_energy, 250) if has_varia else max_eff_energy)
                                and not (cur_rmask & _REPL_E)
                            ):
                                e_spots = _get_farm_spots(room_id, node_id, cur_inv, cur_ammo_key, "Energy")
                                if e_spots:
                                    best_e_spot = min(
                                        e_spots,
                                        key=lambda sp: self._farm_spot_overhead(
                                            sp, 4.0, "Energy", inv=cur_inv
                                        ),
                                    )
                                    e_farm_overhead = self._farm_spot_overhead(
                                        best_e_spot, 4.0, "Energy", inv=cur_inv
                                    )
                                    _push_label(
                                        (room_id, node_id, node_id),
                                        cost + _REFILL_TRANSITION_COST + e_farm_overhead + non_entry_pen + 2.5 * farm_f,
                                        (max_eff_energy, rem_m, rem_s, rem_pb),
                                        0,
                                        lid,
                                        GoalStep(
                                            room_id=room_id,
                                            from_node=node_id,
                                            to_node=node_id,
                                            kind="farm",
                                            node_sub_type="Energy",
                                        ),
                                        is_replenish=True,
                                        replenish_bits=_REPL_E,
                                    )
                            if (
                                rem_s < max_supers
                                and max_supers >= 3
                                and (rem_s == 0 or ("Charge" not in inv_items_key and rem_s < 4))
                                and not (cur_rmask & _REPL_S)
                            ):
                                s_spots = _get_farm_spots(room_id, node_id, cur_inv, cur_ammo_key, "Super")
                                if s_spots:
                                    best_s_spot = min(
                                        s_spots,
                                        key=lambda sp: self._farm_spot_overhead(
                                            sp, 4.0, "Super", inv=cur_inv
                                        ),
                                    )
                                    s_farm_overhead = self._farm_spot_overhead(
                                        best_s_spot, 4.0, "Super", inv=cur_inv
                                    )
                                    _push_label(
                                        (room_id, node_id, node_id),
                                        cost + _REFILL_TRANSITION_COST + s_farm_overhead + non_entry_pen + 2.5 * farm_f,
                                        (rem_e, rem_m, max_supers, rem_pb),
                                        cur_dmg,
                                        lid,
                                        GoalStep(
                                            room_id=room_id,
                                            from_node=node_id,
                                            to_node=node_id,
                                            kind="farm",
                                            node_sub_type="Super",
                                        ),
                                        is_replenish=True,
                                        replenish_bits=_REPL_S,
                                    )
                            if rem_m == 0 and max_missiles > 0 and not (cur_rmask & _REPL_MS):
                                m_spots = _get_farm_spots(room_id, node_id, cur_inv, cur_ammo_key, "Missile")
                                if m_spots:
                                    best_m_spot = min(
                                        m_spots,
                                        key=lambda sp: self._farm_spot_overhead(
                                            sp, 4.0, "Missile", inv=cur_inv
                                        ),
                                    )
                                    m_farm_overhead = self._farm_spot_overhead(
                                        best_m_spot, 4.0, "Missile", inv=cur_inv
                                    )
                                    _push_label(
                                        (room_id, node_id, node_id),
                                        cost + _REFILL_TRANSITION_COST + m_farm_overhead + non_entry_pen + 2.5 * farm_f,
                                        (rem_e, max_missiles, rem_s, rem_pb),
                                        cur_dmg,
                                        lid,
                                        GoalStep(
                                            room_id=room_id,
                                            from_node=node_id,
                                            to_node=node_id,
                                            kind="farm",
                                            node_sub_type="Missile",
                                        ),
                                        is_replenish=True,
                                        replenish_bits=_REPL_MS,
                                    )

            has_transitive = bool(getattr(room, "basic_strats", ())) if room is not None else False
            expand_intra = (node_id == entry_node) or (not has_transitive)
            reach = get_reach(room_id, node_id, use_inv=cur_inv, ammo_key=cur_ammo_key) if expand_intra else None

            if reach is not None:
                for target_id, node_reach in sorted(reach.reachable_nodes.items()):
                    if target_id == node_id:
                        continue
                    fails = max(
                        world.failed_attempts.get((room_id, node_id, target_id), 0),
                        world.failed_attempts.get((room_id, entry_node, target_id), 0),
                    )
                    if fails >= max_retries:
                        continue

                    step_heat = max(0, int(getattr(node_reach, "min_heat_frames", 0) or 0))
                    target_nd_for_heat = room.nodes.get(target_id) if room is not None else None
                    # Riding an elevator in a heated room (e.g. Main Hall 0xB236 n4) without
                    # Varia drains ~105 HP during the elevator cutscene on top of intra-room walk heat.
                    if (
                        not has_varia
                        and step_heat > 0
                        and (_is_elevator_node(cur_node_model) or _is_elevator_node(target_nd_for_heat))
                    ):
                        step_heat += _heated_elevator_extra_heat(step_heat)
                    logic_dmg = max(0, int(getattr(node_reach, "min_energy_damage", 0) or 0))
                    obs_mean_dmg = (
                        active_stats.edge_expected_damage(room_id, node_id, target_id)
                        if active_stats is not None
                        else 0.0
                    )
                    # Always honor observed heat-run drain without Varia (even under _ignore_stats
                    # fallback) so proven lethal heat-run traps like 0xB40A are never re-entered
                    # until Varia or enough E-Tanks are collected.
                    if step_heat > 0 and not has_varia:
                        obs_high_dmg = (
                            raw_stats.edge_high_damage(room_id, node_id, target_id)
                            if raw_stats is not None
                            else 0
                        )
                    else:
                        obs_high_dmg = (
                            active_stats.edge_high_damage(room_id, node_id, target_id)
                            if active_stats is not None
                            else 0
                        )
                    heat_hp = (
                        0
                        if (step_heat <= 0 or has_varia)
                        else heat_frames_to_hp(step_heat, self._resource_multiplier)
                    )
                    # Observed energy loss on a heated edge already includes heat drain; avoid
                    # double-counting heat_hp + obs_high_dmg while enforcing max(heat+logic, obs).
                    step_dmg = (
                        max(logic_dmg, obs_high_dmg - heat_hp)
                        if (step_heat > 0 and not has_varia)
                        else max(logic_dmg, obs_high_dmg)
                    )
                    if _is_big_boy_drain(room_id, node_reach):
                        # Baby Metroid drains only remaining regular energy down to 1 HP,
                        # leaving reserves intact (never double-counting earlier damage).
                        post_drain_e = 1 + min(reserve_energy, max(0, rem_e - 1))
                        step_dmg = max(0, rem_e - post_drain_e)
                    step_m, step_s, step_pb = _ammo_breakdown(getattr(node_reach, "min_ammo", None))
                    if raw_stats is not None and "Bombs" not in inv_items_key:
                        obs_pb = raw_stats.edge_high_pb_loss(room_id, node_id, target_id)
                        if obs_pb > step_pb:
                            step_pb = obs_pb
                    next_m = rem_m - step_m
                    next_s = rem_s - step_s
                    next_pb = rem_pb - step_pb
                    if next_m < 0 or next_s < 0 or next_pb < 0:
                        continue
                    if not _energy_route_ok(
                        rem_e,
                        has_varia=has_varia,
                        heat_frames=step_heat,
                        energy_damage=step_dmg,
                        resource_multiplier=self._resource_multiplier,
                    ):
                        continue
                    if not _shinespark_route_ok(
                        rem_e,
                        reserve_energy=reserve_energy,
                        strat_names=getattr(node_reach, "strat_names", ()) or (),
                        energy_damage=logic_dmg,
                        can_manage_reserves=self._can_manage_reserves,
                    ):
                        continue
                    next_e = rem_e - heat_hp - step_dmg

                    ammo = _ammo_cost(node_reach.min_ammo)
                    pb_weight = 6.0 if "Bombs" not in inv_items_key else 2.0
                    risk_pen = (
                        active_stats.edge_risk_penalty(room_id, node_id, target_id)
                        if active_stats is not None
                        else 0.0
                    )
                    obs_dmg_cost = 0.02 * obs_mean_dmg + 0.01 * obs_high_dmg
                    # During escape inside Landing Site, keep Ship failure penalty tiny so a
                    # transient ship-boarding error retries directly instead of leaving the room.
                    fail_pen = (
                        0.1 * fails
                        if (escape_active and room_id == ROOM_LANDING_SITE and target_id == SHIP_NODE_ID)
                        else 2.5 * fails
                    )
                    nr_strats = tuple(str(s) for s in (getattr(node_reach, "strat_names", ()) or ()))
                    cir_pen = 0.0
                    if nr_strats:
                        req_cir, cir_speed = strat_requires_come_in_running(room, node_id, nr_strats[0])
                        if req_cir:
                            cir_pen = 12.0 if cir_speed else 2.0
                    step_cost = (
                        1.0
                        + 0.001 * step_heat
                        + 0.005 * logic_dmg
                        + obs_dmg_cost
                        + 0.05 * ammo
                        + pb_weight * step_pb
                        + fail_pen
                        + risk_pen
                        + cir_pen
                    )
                    if escape_active and room_id in escape_room_set:
                        step_cost *= 0.85
                    next_cost = cost + step_cost
                    next_state = (room_id, target_id, entry_node)
                    target_node_model = room.nodes.get(target_id) if room is not None else None
                    target_lock = (
                        self._effective_door_lock(world, room_id, target_id, escape_active=escape_active)
                        if (target_node_model is not None and _is_traversable_door_node(target_node_model))
                        else None
                    )
                    step_kind = world._intra_step_kind(target_node_model)
                    if step_kind == "intra_item" and (room_id, target_id) in world.collected_items:
                        step_kind = "intra_waypoint"
                    _push_label(
                        next_state,
                        next_cost,
                        (next_e, next_m, next_s, next_pb),
                        cur_dmg + step_dmg,
                        lid,
                        GoalStep(
                            room_id=room_id,
                            from_node=node_id,
                            to_node=target_id,
                            kind=step_kind,
                            strat_names=tuple(
                                str(s) for s in (getattr(node_reach, "strat_names", ()) or ())
                            ),
                            node_sub_type=_node_sub_type_for(
                                room_id, target_id, target_node_model, live_lock=target_lock
                            ),
                        ),
                        cleared_obs=frozenset(getattr(node_reach, "obstacles_cleared", ()) or ()),
                    )

            # Expand inter-room door link.
            src_node_model = cur_node_model
            can_originate = (
                src_node_model is not None and _is_traversable_door_node(src_node_model)
            ) if room is not None else True
            if (room_id, node_id) in _NO_TURNBACK_ENTRY_DOORS and entry_node == node_id:
                can_originate = False
            dest = world.door_links.get((room_id, node_id)) if can_originate else None
            if dest is not None:
                cross_fails = world.failed_attempts.get((room_id, node_id, node_id), 0)
                if cross_fails >= max_retries:
                    continue
                if not self._can_cross_door(world, room_id, node_id, cur_inv, escape_active=escape_active)[0]:
                    continue
                dst_room, dst_node = dest
                dst_room_model = self.logic.by_snes_room_id(dst_room)
                dst_node_model = (
                    dst_room_model.nodes.get(dst_node)
                    if dst_room_model is not None
                    else None
                )
                # Never route into a heated room without Varia when remaining HP cannot
                # survive even the Basic heat margin (leaving heated rooms to cool rooms
                # stays unrestricted so low-HP Samus can immediately escape).
                if (
                    not escape_active
                    and not has_varia
                    and dst_room_model is not None
                    and bool(getattr(dst_room_model, "heated", False))
                    and _refill_kind_for(dst_room, dst_node, dst_node_model) not in ("ship", "energy")
                    and not _energy_route_ok(
                        rem_e,
                        has_varia=False,
                        heat_frames=self._heat_margin_hp,
                        energy_damage=0,
                        resource_multiplier=self._resource_multiplier,
                    )
                ):
                    continue
                # Avoid walking blindly into an unready boss room unless we're escaping.
                # Bomb Torizo stays dormant until its item is taken, and Golden Torizo's
                # top-left entry (n1) reaches top-left item n3 without waking the boss.
                # Also reject arrival labels whose en-route HP/Super drain dropped below
                # boss readiness so Pareto search prefers refill/farm -> boss instead.
                if (
                    not escape_active
                    and dst_room in combat_adapter.BOSS_ROOM_MAP
                    and dst_room != combat_adapter.ROOM_BOMB_TORIZO
                    and not (dst_room == combat_adapter.ROOM_GOLDEN_TORIZO and dst_node == 1)
                    and (dst_room, dst_node) not in sealed_boss_doors
                    and not combat_adapter.is_boss_defeated(
                        type("_S", (), {"boss_bits": ()})(), dst_room
                    )
                    and combat_adapter.BOSS_ROOM_MAP[dst_room].flag_name not in getattr(inv, "flags", frozenset())
                ):
                    if dst_room not in boss_ready_rooms:
                        blocked_boss_rooms_reached.add(dst_room)
                        continue
                    if not _boss_ready_at(dst_room, rem):
                        drained_boss_rooms_reached.add(dst_room)
                        continue

                cross_risk_pen = (
                    active_stats.edge_risk_penalty(room_id, node_id, node_id)
                    if active_stats is not None
                    else 0.0
                )
                eff_door_lock = self._effective_door_lock(
                    world, room_id, node_id, escape_active=escape_active
                )
                next_cost = (
                    cost
                    + CROSS_DOOR_COST
                    + 2.5 * cross_fails
                    + cross_risk_pen
                )
                if escape_active and dst_room in escape_room_set:
                    next_cost -= 0.15
                next_state = (dst_room, dst_node, dst_node)
                src_sub_type = _node_sub_type_for(
                    room_id,
                    node_id,
                    src_node_model,
                    live_lock=eff_door_lock,
                )
                _push_label(
                    next_state,
                    next_cost,
                    rem,
                    cur_dmg,
                    lid,
                    GoalStep(
                        room_id=room_id,
                        from_node=node_id,
                        to_node=node_id,
                        kind="cross_door",
                        target_room=dst_room,
                        target_node=dst_node,
                        node_sub_type=src_sub_type,
                    ),
                )

        # Collect accepted Pareto labels per (room_id, node_id), ordered by ascending cost.
        node_labels: dict[tuple[int, int], list[int]] = defaultdict(list)
        for st_key, lids in accepted.items():
            node_labels[(st_key[0], st_key[1])].extend(lids)
        for lids in node_labels.values():
            lids.sort(key=lambda idx: label_cost[idx])

        def _reconstruct(lid: int) -> tuple[GoalStep, ...]:
            raw_steps: list[GoalStep] = []
            cur: int | None = lid
            while cur is not None:
                par = label_parent[cur]
                if par is None:
                    break
                prev_lid, step = par
                raw_steps.append(step)
                cur = prev_lid
            raw_steps.reverse()
            # Collapse an intra-room move immediately followed by an in-place refill/pickup/farm at the same node.
            tube_broken_in_plan = FLAG_MARIDIA_TUBE_BROKEN in inv_flags_key
            merged: list[GoalStep] = []
            for stp in raw_steps:
                if (
                    not tube_broken_in_plan
                    and stp.room_id == ROOM_MARIDIA_TUBE
                    and stp.kind in ("intra_door", "intra_waypoint")
                    and any("break the tube" in str(s).lower() for s in stp.strat_names)
                ):
                    # Explicitly shatter the intact glass tube before traversing across it
                    # (e.g. n4 -> n1/n3 or n1/n3 -> n4; Seed 1 #80 step 306).
                    break_to = 2 if stp.from_node == 2 else MARIDIA_TUBE_NODE_ID
                    merged.append(
                        GoalStep(
                            room_id=ROOM_MARIDIA_TUBE,
                            from_node=stp.from_node,
                            to_node=break_to,
                            kind="break_tube",
                            strat_names=stp.strat_names,
                            node_sub_type="power_bomb",
                        )
                    )
                    if stp.to_node != break_to:
                        merged.append(
                            GoalStep(
                                room_id=stp.room_id,
                                from_node=break_to,
                                to_node=stp.to_node,
                                kind=stp.kind,
                                strat_names=stp.strat_names,
                                node_sub_type=stp.node_sub_type,
                            )
                        )
                    tube_broken_in_plan = True
                    continue
                if (
                    merged
                    and stp.kind in ("intra_refill", "intra_item", "farm")
                    and stp.from_node == stp.to_node
                    and merged[-1].room_id == stp.room_id
                    and merged[-1].to_node == stp.to_node
                    and (
                        merged[-1].kind not in ("cross_door", "intra_refill", "intra_item", "farm")
                        or (
                            merged[-1].kind == "intra_item"
                            and stp.kind != "intra_item"
                            and (merged[-1].room_id, merged[-1].to_node) in world.collected_items
                        )
                    )
                ):
                    prev = merged[-1]
                    merged[-1] = GoalStep(
                        room_id=prev.room_id,
                        from_node=prev.from_node,
                        to_node=prev.to_node,
                        kind=stp.kind,
                        strat_names=prev.strat_names,
                        node_sub_type=stp.node_sub_type,
                    )
                else:
                    merged.append(stp)
            return tuple(merged)

        def _with_terminal_step(
            base_steps: tuple[GoalStep, ...],
            r: int,
            n: int,
            kind: str,
            sub_type: str,
        ) -> tuple[GoalStep, ...]:
            if not base_steps:
                return (GoalStep(room_id=r, from_node=n, to_node=n, kind=kind, node_sub_type=sub_type),)
            last = base_steps[-1]
            if last.room_id == r and last.to_node == n and last.kind == kind:
                return base_steps
            if last.room_id == r and (
                last.kind not in ("cross_door", "intra_refill", "intra_item")
                or (
                    last.kind == "intra_item"
                    and kind != "intra_item"
                    and (r, last.to_node) in world.collected_items
                )
            ):
                return base_steps[:-1] + (
                    GoalStep(
                        room_id=last.room_id,
                        from_node=last.from_node,
                        to_node=last.to_node,
                        kind=kind,
                        strat_names=last.strat_names,
                        node_sub_type=sub_type,
                    ),
                )
            return base_steps + (
                GoalStep(room_id=r, from_node=n, to_node=n, kind=kind, node_sub_type=sub_type),
            )

        # Compute reverse reachability back to Ship (0x91F8:n5) for safe-return check.
        # When forward search explored replenished states (e.g. Energy/PB farm or refill),
        # evaluate reverse return reachability at max capacity so _select_best_label can
        # accurately validate each forward label's actual remaining resources.
        has_any_replenished = any(label_replenish_mask)
        if has_any_replenished and (
            max_eff_energy > effective_energy
            or max_missiles > avail_m
            or max_supers > avail_s
            or max_power_bombs > avail_pb
        ):
            ret_inv, ret_ammo_key = _inv_for_rem(
                max_eff_energy, max_missiles, max_supers, max_power_bombs
            )
            ret_get_reach = lambda rr, nn: get_reach(
                rr, nn, use_inv=ret_inv, ammo_key=ret_ammo_key
            )
            base_local_reach: dict[tuple[int, int], Any] = {
                (r, n): val
                for (r, n, ak, _rt, _ec), val in local_reach_cache.items()
                if ak == ret_ammo_key
            }
        else:
            ret_inv = inv
            ret_get_reach = get_reach
            base_local_reach = {
                (r, n): val
                for (r, n, ak, _rt, _ec), val in local_reach_cache.items()
                if ak == inv_ammo_key
            }
        can_return_to_ship: set[tuple[int, int]] = set()
        ship_return_res: dict[tuple[int, int], tuple[int, int, int, int, int]] = {}
        if not escape_active and require_safe_return:
            can_return_to_ship = self._compute_ship_return_set(
                world,
                ret_inv,
                max_retries,
                ret_get_reach,
                reached_nodes=frozenset(node_labels.keys()),
                local_reach_cache=base_local_reach,
                current_pos=(current_room, current_node),
                out_return_res=ship_return_res,
                execution_stats=raw_stats,
            )

        def _select_best_label(
            r: int,
            n: int,
            *,
            item_at_node: str | None = None,
            rkind: str | None = None,
            extra_pb: int = 0,
            require_safe: bool = require_safe_return,
            skip_self_replenish: bool = False,
        ) -> tuple[int | None, bool]:
            """Pick the cheapest Pareto label at ``(r, n)`` that satisfies return safety."""
            lids = node_labels.get((r, n))
            if not lids:
                return None, False
            candidates_lids = [
                idx for idx in lids if not (skip_self_replenish and label_is_replenish[idx])
            ]
            if not candidates_lids:
                return None, False
            if not require_safe:
                return candidates_lids[0], True
            if (r, n) not in can_return_to_ship:
                return candidates_lids[0], False
            ret_res = ship_return_res.get((r, n))
            if ret_res is None or rkind == "ship":
                return candidates_lids[0], True
            ret_heat, ret_dmg, ret_m, ret_s, ret_pb = ret_res
            pb_covered = item_at_node in ("PowerBomb", "Bombs")
            exact_fallback_lid: int | None = None
            for idx in candidates_lids:
                re, rm, rs, rpb = label_rem[idx]
                eff_re = max(re, max_eff_energy + (100 if item_at_node == "ETank" else 0)) if (
                    item_at_node == "ETank" or rkind == "energy"
                ) else re
                has_varia_after = has_varia or item_at_node == "Varia"
                if not _energy_route_ok(
                    eff_re,
                    has_varia=has_varia_after,
                    heat_frames=ret_heat,
                    energy_damage=ret_dmg,
                    resource_multiplier=self._resource_multiplier,
                ):
                    continue
                if not pb_covered:
                    pb_need = extra_pb + ret_pb
                    if rpb < pb_need:
                        continue
                    spent_pb = max(0, avail_pb - rpb)
                    pb_margin = (
                        1
                        if (
                            "Bombs" not in inv_items_key
                            and spent_pb > 0
                            and ret_pb > 0
                            and max_power_bombs >= pb_need + 1
                        )
                        else 0
                    )
                    if rpb < pb_need + pb_margin:
                        if exact_fallback_lid is None:
                            exact_fallback_lid = idx
                        continue
                return idx, True
            if exact_fallback_lid is not None:
                return exact_fallback_lid, True
            return candidates_lids[0], False

        # ------------------------------------------------------------------
        # 1. ESCAPE MODE: shortest path straight to Landing Site Ship n5.
        # ------------------------------------------------------------------
        if escape_active:
            ship_lids = node_labels.get((ROOM_LANDING_SITE, SHIP_NODE_ID))
            if ship_lids:
                best_lid = ship_lids[0]
                steps = _with_terminal_step(
                    _reconstruct(best_lid), ROOM_LANDING_SITE, SHIP_NODE_ID, "escape_ship", "ship"
                )
                return ExplorationPlan(
                    goal_kind="escape",
                    target_room=ROOM_LANDING_SITE,
                    target_node=SHIP_NODE_ID,
                    steps=steps,
                    cost=label_cost[best_lid],
                    reason="spoiler-guided escape to Landing Site Ship (0x91F8:n5)",
                    can_return=True,
                )
            return None

        flags = inv_flags_key
        missiles = int(getattr(inv, "missiles", 0))
        supers = int(getattr(inv, "supers", 0))
        power_bombs = int(getattr(inv, "power_bombs", 0))

        all_objs_done = all(obj in flags for obj in self.objectives)
        mb_done = bool(flags & _MOTHER_BRAIN_DEFEATED_FLAGS)
        undefeated_obj_rooms = [
            _FLAG_TO_BOSS_ROOM[f]
            for f in self.objectives
            if f not in flags and f in _FLAG_TO_BOSS_ROOM
        ]

        # Pre-Mother Brain escape viability gate: never fight Mother Brain if our current
        # movement kit cannot actually complete the escape from MB's exit to Landing Site Ship
        # while an uncollected movement upgrade (e.g. SpeedBooster on Seed 7) still exists!
        mb_escape_blocked = False
        if (
            all_objs_done
            and not mb_done
            and ROOM_MOTHER_BRAIN in boss_ready_rooms
            and self.escape_rooms
            and (ROOM_MOTHER_BRAIN, 1) in world.door_links
            and (
                ROOM_MOTHER_BRAIN in drained_boss_rooms_reached
                or any(r == ROOM_MOTHER_BRAIN for (r, _n) in node_labels)
            )
        ):
            missing_esc_moves = [
                it for (ir, inid), it in self.item_locations.items()
                if it in _ESCAPE_MOVEMENT_ITEMS
                and it not in inv_items_key
                and (ir, inid) not in world.collected_items
            ]
            if missing_esc_moves:
                mb_exit_r, mb_exit_n = world.door_links[(ROOM_MOTHER_BRAIN, 1)]
                esc_probe = self.choose_next_goal(
                    world,
                    mb_exit_r,
                    mb_exit_n,
                    inv,
                    max_retries=max_retries,
                    escape_active=True,
                    _ignore_stats=True,
                )
                if esc_probe is None:
                    mb_escape_blocked = True

        # Check if any REACHABLE undefeated objective boss (or MB when ready) only needs a refill.
        boss_energy_refill_needed = False
        boss_ammo_refill_needed = False
        target_boss_rooms = [ROOM_MOTHER_BRAIN] if (all_objs_done and not mb_done) else undefeated_obj_rooms
        for br in target_boss_rooms:
            if br in blocked_boss_rooms_reached or any(r == br for (r, _n) in node_labels):
                b_need_e, b_need_a = self._boss_refill_needs(br, inv)
                boss_energy_refill_needed = boss_energy_refill_needed or b_need_e
                boss_ammo_refill_needed = boss_ammo_refill_needed or b_need_a
            elif br in drained_boss_rooms_reached:
                # En-route doors/damage drained HP or ammo below this boss's threshold.
                if energy < max_energy:
                    boss_energy_refill_needed = True
                if (max_supers > 0 and supers < max_supers) or (max_missiles > 0 and missiles < max_missiles):
                    boss_ammo_refill_needed = True
        # Also top up HP before entering a ready boss if currently below 75% max HP and < 350.
        ready_obj_boss_exists = any(
            br in boss_ready_rooms and any(r == br for (r, _n) in node_labels)
            for br in target_boss_rooms
        )
        # Reserve tanks count: enemy drops move energy around the 75% line and a station
        # detour that flips on and off walks the planner back and forth short of the boss.
        if (
            ready_obj_boss_exists
            and energy < min(max_energy, 350)
            and effective_energy < int(max_energy * 0.75)
        ):
            boss_energy_refill_needed = True

        eff_low_energy_threshold = (
            active_stats.recommended_refill_threshold(
                low_energy_threshold,
                current_room=current_room,
                max_energy=max_energy,
            )
            if active_stats is not None
            else low_energy_threshold
        )
        needs_energy = (
            (effective_energy <= eff_low_energy_threshold and energy < max_energy)
            or boss_energy_refill_needed
        )
        crit_energy = effective_energy <= CRITICAL_ENERGY_THRESHOLD and energy < max_energy
        low_energy_noncrit = effective_energy <= eff_low_energy_threshold and energy < max_energy
        any_ammo_below = (
            (max_missiles > 0 and missiles < max_missiles)
            or (max_supers > 0 and supers < max_supers)
            or (max_power_bombs > 0 and power_bombs < max_power_bombs)
        )
        wants_refill = needs_energy or ((need_ammo_refill or boss_ammo_refill_needed) and any_ammo_below)

        # Priority tuple: (safety_tier, goal_tier, score_cost, room_id, node_id)
        #   goal_tier:
        #    -1 = critical survival refill
        #     0 = Mother Brain (when all objectives complete & ready) or boss-prep refill
        #     1 = core progression item (unique upgrades & first ammo packs)
        #     2 = ready objective boss (Kraid / Phantoon / Draygon / Ridley)
        #     3 = needed stock (ETank / ReserveTank / Super / Missile / PB) or non-crit refill
        #     4 = Maridia Tube break or ready mini-boss blocking progression
        #     5 = optional item / fallback uncollected item
        candidates: list[tuple[tuple[int, int, float, int, int], ExplorationPlan]] = []

        # Planned farming candidates (T1): when out of Power Bombs/Supers/Missiles or low
        # energy, consider sm-json-data farmCycleDrops spots as explicit goals (not last resort).
        wanted_farm_resource: str | None = None
        uncharged_needs_supers = (
            "Charge" not in inv_items_key
            and max_supers >= 3
            and supers < 3
            and bool(undefeated_obj_rooms)
            and not any(br in boss_ready_rooms for br in undefeated_obj_rooms)
        )
        boss_wants_super_farm = (
            boss_ammo_refill_needed
            and max_supers >= 3
            and supers < max_supers
        )
        if not escape_active and callable(farm_fn):
            low_pb_no_bombs = (
                "Bombs" not in inv_items_key
                and max_power_bombs >= 2
                and power_bombs <= 1
                and (
                    need_ammo_refill
                    or (require_safe_return and (current_room, current_node) not in can_return_to_ship)
                )
            )
            if max_power_bombs > 0 and (power_bombs == 0 or low_pb_no_bombs):
                wanted_farm_resource = "PowerBomb"
            elif (
                (need_ammo_refill and max_supers > 0 and supers == 0)
                or boss_wants_super_farm
                or uncharged_needs_supers
            ):
                wanted_farm_resource = "Super"
            elif need_ammo_refill and max_missiles > 0 and missiles == 0:
                wanted_farm_resource = "Missile"
            elif crit_energy:
                wanted_farm_resource = "Energy"

        for (r, n) in sorted(node_labels.keys()):
            room = self.logic.by_snes_room_id(r)
            if room is None:
                continue
            node = room.nodes.get(n)
            if node is None:
                continue
            self_fails = world.failed_attempts.get((r, n, n), 0)
            if self_fails >= max_retries:
                continue

            rkind = _refill_kind_for(r, n, node)
            item_at_node = (
                self.item_locations.get((r, n))
                if (r, n) not in world.collected_items
                else None
            )
            extra_pb = (
                1
                if (
                    r == ROOM_MARIDIA_TUBE
                    and n in (MARIDIA_TUBE_NODE_ID, 2)
                    and FLAG_MARIDIA_TUBE_BROKEN not in flags
                )
                else 0
            )
            best_lid, is_safe = _select_best_label(
                r,
                n,
                item_at_node=item_at_node,
                rkind=rkind,
                extra_pb=extra_pb,
                require_safe=require_safe_return,
                skip_self_replenish=True,
            )
            if best_lid is None:
                continue
            node_cost = label_cost[best_lid]
            rem_e_at, rem_m_at, rem_s_at, rem_pb_at = label_rem[best_lid]
            dmg_at = label_dmg[best_lid]
            spent_m_at = max(0, avail_m - rem_m_at)
            spent_s_at = max(0, avail_s - rem_s_at)
            spent_pb_at = max(0, avail_pb - rem_pb_at)

            is_active_boss = (
                r in combat_adapter.BOSS_ROOM_MAP
                and r in boss_ready_rooms
                and world._is_boss_room_active(r, inv, boss_ready_rooms)
                and (r, n) not in sealed_boss_doors
                and not (
                    r == current_room
                    and world.failed_attempts.get((r, current_node, current_node), 0) >= max_retries
                )
            )
            boss_is_safe = is_safe
            if require_safe_return and not boss_is_safe and is_active_boss and r != ROOM_MOTHER_BRAIN:
                # Defeating the boss unlocks its exit door(s) (e.g. Draygon n1->n2 or Bomb Torizo n1).
                # Keep boss_is_safe separate from is_safe so an intra_item plan inside a boss room
                # (e.g. Golden Torizo 0xB283:n4) is never mistaken for safe without fighting the boss.
                if r == current_room or self._can_return_after_boss(
                    world,
                    r,
                    n,
                    inv,
                    max_retries,
                    get_reach,
                    can_return_to_ship,
                    ship_return_res=ship_return_res,
                ):
                    boss_is_safe = True
            is_tube_break_node = (
                r == ROOM_MARIDIA_TUBE
                and n in (MARIDIA_TUBE_NODE_ID, 2)
                and FLAG_MARIDIA_TUBE_BROKEN not in flags
                and "Morph" in inv_items_key
                and rem_pb_at >= 1
            )
            if require_safe_return and not is_safe and is_tube_break_node and hasattr(inv, "with_flag"):
                # Breaking Maridia Tube from Top Door (n4->n5) sets f_MaridiaTubeBroken,
                # unlocking the bottom exit doors (n2) that lead back to Ship.
                inv_after_tube = InventorySnapshot(
                    items=inv_items_key,
                    flags=inv_flags_key | frozenset({FLAG_MARIDIA_TUBE_BROKEN}),
                    energy=min(max_energy, max(1, rem_e_at)),
                    max_energy=max_energy,
                    reserve_energy=max(0, rem_e_at - min(max_energy, max(1, rem_e_at))),
                    missiles=rem_m_at,
                    max_missiles=max_missiles,
                    supers=rem_s_at,
                    max_supers=max_supers,
                    power_bombs=max(0, rem_pb_at - 1),
                    max_power_bombs=max_power_bombs,
                )
                if self._can_return_with_inv(
                    world,
                    r,
                    n,
                    inv_after_tube,
                    max_retries,
                    can_return_to_ship,
                    ship_return_res=ship_return_res,
                ):
                    is_safe = True
            if (
                require_safe_return
                and not is_safe
                and item_at_node is not None
                and item_at_node not in _SKIP_ITEMS
                and hasattr(inv, "with_item")
                and (
                    item_at_node == "ETank"
                    or self._classify_item_priority(
                        item_at_node, self.item_spheres.get((r, n), 12), inv, risk_level=risk_level
                    )
                    is not None
                )
                and (
                    item_at_node not in inv_items_key
                    or item_at_node == "ETank"
                    or (item_at_node == "PowerBomb" and rem_pb_at < 3)
                    or (item_at_node == "Super" and rem_s_at < 3)
                    or (item_at_node == "Missile" and rem_m_at < 5 and rem_s_at == 0)
                )
            ):
                # Collecting the item itself may unlock a safe return path (e.g. Super opening
                # a green exit door in Botwoon ETank Room, or farming PBs at Big Pink n13 before
                # grabbing Missile at n12 on Seed 13 #83). Check all Pareto labels at (r, n) so
                # a replenished label (e.g. PB=4 after farming) succeeds even when lids[0] (PB=0) traps!
                for cand_lid in node_labels.get((r, n), (best_lid,)):
                    c_re, c_rm, c_rs, c_rpb = label_rem[cand_lid]
                    if c_re > reserve_energy:
                        c_res = reserve_energy
                        c_main = min(max_energy, max(1, c_re - reserve_energy))
                    else:
                        c_res = 0
                        c_main = min(max_energy, max(1, c_re))
                    inv_at_node = InventorySnapshot(
                        items=inv_items_key,
                        flags=inv_flags_key,
                        energy=c_main,
                        max_energy=max_energy,
                        reserve_energy=c_res,
                        missiles=c_rm,
                        max_missiles=max_missiles,
                        supers=c_rs,
                        max_supers=max_supers,
                        power_bombs=c_rpb,
                        max_power_bombs=max_power_bombs,
                    )
                    inv_after_item = inv_at_node.with_item(item_at_node)
                    if self._can_return_with_inv(
                        world,
                        r,
                        n,
                        inv_after_item,
                        max_retries,
                        can_return_to_ship,
                        ship_return_res=ship_return_res,
                        start_cleared_obstacles=label_obs[cand_lid],
                    ):
                        best_lid = cand_lid
                        node_cost = label_cost[best_lid]
                        rem_e_at, rem_m_at, rem_s_at, rem_pb_at = c_re, c_rm, c_rs, c_rpb
                        dmg_at = label_dmg[best_lid]
                        spent_m_at = max(0, avail_m - rem_m_at)
                        spent_s_at = max(0, avail_s - rem_s_at)
                        spent_pb_at = max(0, avail_pb - rem_pb_at)
                        is_safe = True
                        break
            # E. Planned enemy farmCycleDrops goal (T1) when ammo/energy is needed.
            # Evaluate before the pre-replenish safety gate because farming replenishes the
            # needed resource (e.g. PB=0 -> Viola Farm in 0xAB07:n3 -> safe return with PB=5),
            # and never chain an earlier in-search replenish onto another farm goal.
            if wanted_farm_resource is not None and callable(farm_fn):
                unreplenished_lids = [
                    idx for idx in node_labels.get((r, n), ()) if label_replenish_mask[idx] == 0
                ]
                if unreplenished_lids:
                    farm_lid = unreplenished_lids[0]
                    farm_entry_node = label_state[farm_lid][2]
                    farm_fails = max(
                        world.farm_failures(r, n),
                        world.farm_failures(r, farm_entry_node),
                    )
                else:
                    farm_lid = -1
                    farm_fails = max_retries
                if unreplenished_lids and farm_fails < max_retries:
                    farm_spots = _get_farm_spots(r, n, inv, inv_ammo_key, wanted_farm_resource)
                    if farm_spots:
                        f_re, f_rm, f_rs, f_rpb = label_rem[farm_lid]
                        if wanted_farm_resource == "PowerBomb":
                            pf_re, pf_rm, pf_rs, pf_rpb = f_re, f_rm, f_rs, max(f_rpb, max_power_bombs)
                        elif wanted_farm_resource == "Energy":
                            pf_re, pf_rm, pf_rs, pf_rpb = max(f_re, max_eff_energy), f_rm, f_rs, f_rpb
                        elif wanted_farm_resource == "Super":
                            pf_re, pf_rm, pf_rs, pf_rpb = f_re, f_rm, max(f_rs, max_supers), f_rpb
                        elif wanted_farm_resource == "Missile":
                            pf_re, pf_rm, pf_rs, pf_rpb = f_re, max(f_rm, max_missiles), f_rs, f_rpb
                        else:
                            pf_re, pf_rm, pf_rs, pf_rpb = f_re, f_rm, f_rs, f_rpb
                        farm_safe = not require_safe_return
                        if require_safe_return:
                            if (r, n) in can_return_to_ship:
                                ret_res_f = ship_return_res.get((r, n))
                                if ret_res_f is None or (
                                    _energy_route_ok(
                                        pf_re,
                                        has_varia=has_varia,
                                        heat_frames=ret_res_f[0],
                                        energy_damage=ret_res_f[1],
                                        resource_multiplier=self._resource_multiplier,
                                    )
                                    and pf_rpb >= ret_res_f[4]
                                ):
                                    farm_safe = True
                            if not farm_safe and ret_inv is inv:
                                inv_after_farm = InventorySnapshot(
                                    items=inv_items_key,
                                    flags=inv_flags_key,
                                    energy=min(max_energy, max(1, pf_re)),
                                    max_energy=max_energy,
                                    reserve_energy=max(0, pf_re - min(max_energy, max(1, pf_re))),
                                    missiles=pf_rm,
                                    max_missiles=max_missiles,
                                    supers=pf_rs,
                                    max_supers=max_supers,
                                    power_bombs=pf_rpb,
                                    max_power_bombs=max_power_bombs,
                                )
                                farm_safe = self._can_return_with_inv(
                                    world,
                                    r,
                                    n,
                                    inv_after_farm,
                                    max_retries,
                                    can_return_to_ship,
                                    ship_return_res=ship_return_res,
                                )
                        if farm_safe or not require_safe_return:
                            if wanted_farm_resource == "Super":
                                if supers == 0 and need_ammo_refill:
                                    # Keep behind Ship refill (gtier 0) so 2% Skultera never beats Ship.
                                    farm_gtier = 1
                                elif boss_wants_super_farm or uncharged_needs_supers:
                                    # Same near/far cutoff as boss-prep refill stations:
                                    # nearby farm/Ship is tier 0 (with Ship cheaper by overhead),
                                    # distant farm/Ship drops to tier 2 behind core upgrades (Charge).
                                    farm_gtier = 0 if label_cost[farm_lid] <= BOSS_PREP_REFILL_NEAR_COST else 2
                                else:
                                    farm_gtier = 3
                                base_overhead = 4.0
                            elif wanted_farm_resource == "PowerBomb":
                                # When low on HP too, Ship/ETank refill (gtier <= 0) fixes both
                                # energy and PBs; keep ammo-only PB farm behind it at tier 1.
                                if needs_energy:
                                    farm_gtier = 1
                                else:
                                    farm_gtier = (
                                        0
                                        if (
                                            need_ammo_refill
                                            or power_bombs == 0
                                            or (require_safe_return and (current_room, current_node) not in can_return_to_ship)
                                        )
                                        else 3
                                    )
                                base_overhead = 2.0
                            elif crit_energy and wanted_farm_resource == "Energy":
                                farm_gtier = -1
                                base_overhead = 4.0
                            elif wanted_farm_resource == "Missile" and supers >= 2:
                                # Supers already open red doors: don't preempt items, Missile
                                # packs, or Ship refill with enemy Missile farming.
                                farm_gtier = 4
                                base_overhead = 4.0
                            else:
                                farm_gtier = 3
                                base_overhead = 4.0
                            best_spot = min(
                                farm_spots,
                                key=lambda sp: self._farm_spot_overhead(
                                    sp, base_overhead, wanted_farm_resource, inv=inv
                                ),
                            )
                            spot_rate = self._effective_farm_rate(best_spot, wanted_farm_resource)
                            if wanted_farm_resource in ("PowerBomb", "Super") and spot_rate < 0.2:
                                # Keep low-odds (<20%/cycle, e.g. 4% Zoa/Choot PB) farms behind
                                # real refills, ETanks, and high-yield farms (Viola/Puyo/Sciser).
                                farm_gtier = max(farm_gtier, 2)
                            farm_overhead = self._farm_spot_overhead(
                                best_spot, base_overhead, wanted_farm_resource, inv=inv
                            )
                            yield_bonus = min(2.0, 0.4 * spot_rate)
                            # Award local-room bonus only when farming at Samus's current node;
                            # cross-room farm nodes (e.g. 2->1) must beat in-place spots honestly.
                            farm_local_bonus = (
                                LOCAL_ROOM_BONUS if (r == current_room and n == current_node) else 0.0
                            )
                            farm_steps = _with_terminal_step(_reconstruct(farm_lid), r, n, "farm", wanted_farm_resource)
                            farm_total_cost = label_cost[farm_lid] + farm_overhead + 2.5 * farm_fails
                            farm_score = max(0.0, farm_total_cost - farm_local_bonus - yield_bonus)
                            candidates.append(
                                (
                                    (0 if farm_safe else 1, farm_gtier, farm_score, r, n),
                                    ExplorationPlan(
                                        goal_kind="farm",
                                        target_room=r,
                                        target_node=n,
                                        steps=farm_steps,
                                        cost=farm_total_cost,
                                        reason=(
                                            f"guided farm {wanted_farm_resource} ({best_spot.strat_name}, "
                                            f"yield={best_spot.expected_yield:.2f}) in {room.name} ({node_key(r, n)})"
                                        ),
                                        can_return=farm_safe,
                                    ),
                                )
                            )

            safety_tier = 0 if is_safe else 1
            # Mother Brain's one-way exit is fine (escape handles the return). The static
            # graph also often cannot prove a way back out of an objective boss; a full
            # loadout takes the fight anyway and backtracking covers a wrong call.
            boss_first = r == ROOM_MOTHER_BRAIN or (
                is_active_boss
                and r in undefeated_obj_rooms
                and _is_boss_loadout(
                    inv_items_key,
                    int(getattr(inv, "max_energy", 99)) + reserve_energy,
                    max_supers,
                    preset=self.preset,
                )
            )
            non_boss_allowed = (not require_safe_return) or (safety_tier == 0)
            boss_allowed = is_active_boss and (
                (not require_safe_return) or boss_is_safe or boss_first
            )
            if not non_boss_allowed and not boss_allowed:
                continue

            local_bonus = LOCAL_ROOM_BONUS if r == current_room else 0.0
            base_steps = _reconstruct(best_lid)

            # A. Refills (critical, boss-prep, or low-energy/ammo).
            if non_boss_allowed and rkind is not None and (r, n) not in world._refill_used_since_move:
                use_refill = False
                if rkind == "ship" and wants_refill:
                    use_refill = True
                elif rkind == "energy" and needs_energy:
                    use_refill = True
                elif rkind == "missile" and (need_ammo_refill or boss_ammo_refill_needed) and max_missiles > 0 and missiles < max_missiles:
                    use_refill = True
                if use_refill:
                    streak = world._refill_no_progress_streak.get((r, n), 0)
                    refill_dmg = dmg_at
                    in_room_useful = (
                        r == current_room and needs_energy and energy <= max_energy - 25
                    )
                    urgent_ship_pb = (
                        rkind == "ship" and max_power_bombs > 0 and power_bombs == 0
                    )
                    allow_streak = (
                        streak == 0
                        or (streak == 1 and refill_dmg == 0 and needs_energy and energy <= max_energy - 25)
                        or crit_energy
                        or in_room_useful
                        or urgent_ship_pb
                    )
                    demoted_streak = (not allow_streak) and (streak >= 2)
                    if allow_streak or demoted_streak:
                        if crit_energy and rkind in ("ship", "energy"):
                            gtier = -1
                        elif low_energy_noncrit and rkind in ("ship", "energy"):
                            gtier = 0
                        elif (
                            (boss_energy_refill_needed and (rkind == "ship" or (rkind == "energy" and energy < max_energy)))
                            or (boss_ammo_refill_needed and rkind in ("ship", "missile"))
                            or (uncharged_needs_supers and rkind == "ship")
                        ):
                            # A nearby top-up is free; a distant one ranks with bosses,
                            # behind core items, so it cannot preempt the upgrade that
                            # removes the need (Charge) and ping-pong after each Super door.
                            gtier = 0 if node_cost <= BOSS_PREP_REFILL_NEAR_COST else 2
                        elif rkind == "ship" and need_ammo_refill and (
                            (max_power_bombs > 0 and power_bombs == 0)
                            or (max_supers > 0 and supers == 0)
                        ):
                            gtier = 0
                        else:
                            gtier = 3
                        if demoted_streak:
                            gtier = max(gtier, 3)
                        steps = _with_terminal_step(base_steps, r, n, "intra_refill", rkind)
                        dmg_pen = 0.4 * refill_dmg + (
                            100.0 if (refill_dmg > 0 and energy - refill_dmg < 20) else 0.0
                        )
                        streak_pen = (8.0 if demoted_streak else 6.0) * streak
                        dual_bonus = 3.0 if (rkind == "ship" and needs_energy and max_power_bombs > 0 and power_bombs == 0) else 0.0
                        total_cost = node_cost + 2.5 * self_fails + dmg_pen + streak_pen
                        candidates.append(
                            (
                                (safety_tier, gtier, max(0.0, total_cost - local_bonus - dual_bonus), r, n),
                                ExplorationPlan(
                                    goal_kind="utility",
                                    target_room=r,
                                    target_node=n,
                                    steps=steps,
                                    cost=total_cost,
                                    reason=f"guided refill {rkind} in {room.name} ({node_key(r, n)})",
                                    can_return=is_safe,
                                ),
                            )
                        )

            # B. Mother Brain & Objective Bosses.
            if boss_allowed:
                boss_can_return = boss_is_safe
                if r == combat_adapter.ROOM_GOLDEN_TORIZO and n != 2:
                    # Fighting Golden Torizo from top-left door n1 (or ledge n3) drops Samus
                    # down a one-way crumble pit onto the arena floor: return safety MUST be
                    # evaluated from bottom exit n2 after defeating GT (Seed 28 #153).
                    boss_can_return = self._can_return_after_boss(
                        world,
                        r,
                        2,
                        inv,
                        max_retries,
                        get_reach,
                        can_return_to_ship,
                        ship_return_res=ship_return_res,
                    )
                if r == ROOM_MOTHER_BRAIN:
                    # Without Plasma, prefer collecting >=499 max HP (or Plasma) before MB if available.
                    mb_low_no_plasma = (
                        "Plasma" not in inv_items_key
                        and max_eff_energy < 499
                        and any(
                            it in ("ETank", "ReserveTank", "Plasma")
                            and (ir, inid) not in world.collected_items
                            for (ir, inid), it in self.item_locations.items()
                        )
                    )
                    if mb_escape_blocked:
                        gtier = 99
                    elif mb_low_no_plasma:
                        gtier = 4
                    else:
                        gtier = 0
                elif r in undefeated_obj_rooms:
                    gtier = 2
                elif r in _MINI_BOSS_ROOMS:
                    # If currently inside a mini-boss room (e.g. Bomb Torizo locking the door),
                    # defeat the mini-boss immediately to unlock the room exit.
                    if r == current_room:
                        gtier = 1
                    elif (
                        self.preset == "Basic"
                        and r == combat_adapter.ROOM_GOLDEN_TORIZO
                        and not (
                            (
                                "Charge" in inv_items_key
                                and (
                                    "Plasma" in inv_items_key
                                    or (rem_e_at >= 499 and bool(inv_items_key & {"Ice", "Spazer", "Wave"}))
                                )
                            )
                            or rem_s_at >= 25
                        )
                    ):
                        # Bare Charge without beam upgrades or 25 Supers skips proactive GT entry;
                        # Charge+(Ice|Spazer|Wave) at E>=499 (#54 6/6) and Charge+Plasma are ready.
                        gtier = 99
                    else:
                        # Only target a mini-boss explicitly if it has an uncollected item or unvisited exit.
                        has_uncollected_inside = any(
                            (r, nid) in self.item_locations and (r, nid) not in world.collected_items
                            for nid in room.nodes
                        )
                        has_other_door = sum(
                            1 for nd in room.nodes.values() if _is_traversable_door_node(nd)
                        ) >= 2
                        if not (has_uncollected_inside or has_other_door):
                            gtier = 99
                        else:
                            gtier = 4
                            if (
                                r == combat_adapter.ROOM_BOMB_TORIZO
                                and (r, 2) in self.item_locations
                                and (r, 2) not in world.collected_items
                            ):
                                bt_item = self.item_locations[(r, 2)]
                                bt_cl = self._classify_item_priority(
                                    bt_item,
                                    self.item_spheres.get((r, 2), 12),
                                    inv,
                                    risk_level=risk_level,
                                )
                                if bt_cl is not None:
                                    gtier = min(gtier, bt_cl[0])
                else:
                    gtier = 99

                if require_safe_return and not boss_can_return and r != ROOM_MOTHER_BRAIN:
                    gtier = 99

                if gtier < 99:
                    boss_sub = _node_sub_type_for(r, n, node)
                    steps = _with_terminal_step(base_steps, r, n, "boss", boss_sub)
                    total_cost = node_cost + 2.5 * self_fails
                    boss_safety_tier = 0 if (boss_first or boss_can_return) else 1
                    candidates.append(
                        (
                            (boss_safety_tier, gtier, max(0.0, total_cost - local_bonus), r, n),
                            ExplorationPlan(
                                goal_kind="boss",
                                target_room=r,
                                target_node=n,
                                steps=steps,
                                cost=total_cost,
                                reason=f"guided boss {room.name} ({node_key(r, n)})",
                                can_return=boss_can_return,
                            ),
                        )
                    )

            # C. Uncollected items scored by spoiler progression & combat stock need.
            if non_boss_allowed and _is_item_node(node) and (r, n) not in world.collected_items:
                item_name = self.item_locations.get((r, n)) or world.seen_items.get((r, n)) or node.vanilla_item or "Nothing"
                # Never spend our last Power Bomb without Bombs unless a 0-PB escape path
                # exists to Ship, another PB/Bombs pickup, or a PB farm (prevents both
                # 0-exit alcoves like Big Pink n12 #83 and one-way pockets like Toilet Bowl
                # -> East Sand Pit on Seed 21).
                if (
                    not escape_active
                    and "Bombs" not in inv_items_key
                    and item_name not in ("PowerBomb", "Bombs")
                    and power_bombs > 0
                    and rem_pb_at == 0
                ):
                    inv_zero_pb = InventorySnapshot(
                        items=inv_items_key,
                        flags=inv_flags_key,
                        energy=min(max_energy, max(1, rem_e_at)),
                        max_energy=max_energy,
                        reserve_energy=max(0, rem_e_at - min(max_energy, max(1, rem_e_at))),
                        missiles=rem_m_at,
                        max_missiles=max_missiles,
                        supers=rem_s_at,
                        max_supers=max_supers,
                        power_bombs=0,
                        max_power_bombs=max_power_bombs,
                    )
                    if item_name not in _SKIP_ITEMS and hasattr(inv_zero_pb, "with_item"):
                        inv_zero_pb_after = inv_zero_pb.with_item(item_name)
                        if inv_zero_pb_after.power_bombs > 0:
                            inv_zero_pb_after = InventorySnapshot(
                                items=inv_zero_pb_after.items,
                                flags=inv_zero_pb_after.flags,
                                energy=inv_zero_pb_after.energy,
                                max_energy=inv_zero_pb_after.max_energy,
                                reserve_energy=inv_zero_pb_after.reserve_energy,
                                missiles=inv_zero_pb_after.missiles,
                                max_missiles=inv_zero_pb_after.max_missiles,
                                supers=inv_zero_pb_after.supers,
                                max_supers=inv_zero_pb_after.max_supers,
                                power_bombs=0,
                                max_power_bombs=inv_zero_pb_after.max_power_bombs,
                            )
                    else:
                        inv_zero_pb_after = inv_zero_pb
                    if not self._has_zero_pb_escape(world, r, n, inv_zero_pb_after, max_retries):
                        continue
                sphere = self.item_spheres.get((r, n), 12)
                classified = self._classify_item_priority(
                    item_name, sphere, inv, risk_level=risk_level
                )
                # Tank as refill: an Energy Tank refills HP to full (+100 max HP), so even
                # if above target_hp, treat it as an energy refill when low on HP.
                item_as_refill = (
                    item_name == "ETank"
                    and is_safe
                    and (crit_energy or low_energy_noncrit or boss_energy_refill_needed)
                )
                if classified is not None or item_as_refill:
                    gtier, bonus = classified if classified is not None else (3, 2.0)
                    refill_dmg = dmg_at
                    dmg_pen = 0.0
                    reason_tag = f"S{sphere}"
                    if (
                        mb_escape_blocked
                        and item_name in _ESCAPE_MOVEMENT_ITEMS
                        and item_name not in inv_items_key
                    ):
                        gtier = min(gtier, 1)
                        bonus = max(bonus, 6.0)
                        reason_tag = "escape-req"
                    if item_as_refill:
                        refill_gtier = -1 if crit_energy else 0
                        if refill_gtier < gtier:
                            gtier = refill_gtier
                            # Compare directly by route cost against refill stations, with a
                            # modest preference for permanent +100 max HP + full heal.
                            bonus = 1.5
                            dmg_pen = 0.4 * refill_dmg + (
                                100.0 if (refill_dmg > 0 and energy - refill_dmg < 20) else 0.0
                            )
                            reason_tag = "tank-refill"
                    # Opportunistic small-detour pickup in the current room: grab a safe
                    # Energy/Reserve Tank or low-stock ammo pack right here before leaving.
                    # Never promote an item node that already failed from any node in this room.
                    item_edge_failed = any(
                        cnt > 0
                        for (fr, _fu, fv), cnt in world.failed_attempts.items()
                        if fr == r and fv == n
                    )
                    if (
                        r == current_room
                        and is_safe
                        and gtier > 0
                        and self_fails == 0
                        and not item_edge_failed
                        and len(base_steps) <= 1
                        and dmg_at <= 30
                    ):
                        local_etank = (
                            item_name == "ETank"
                            and spent_pb_at == 0
                        )
                        local_reserve = (
                            item_name == "ReserveTank"
                            and spent_m_at == 0
                            and spent_s_at == 0
                            and spent_pb_at == 0
                        )
                        local_needed_pack = (
                            (item_name == "PowerBomb" and power_bombs <= 1)
                            or (item_name == "Super" and spent_pb_at == 0 and supers <= 2)
                            or (item_name == "Missile" and spent_pb_at == 0 and missiles <= 5)
                        )
                        if local_etank or local_reserve or local_needed_pack:
                            prev_gtier = gtier
                            # Energy Tanks heal immediately, so they can tie/beat refills at tier 0;
                            # Reserve Tanks arrive empty (+0 current HP) and must not preempt low-HP refills.
                            promote_t0 = local_etank or (
                                local_reserve and not (crit_energy or low_energy_noncrit)
                            )
                            gtier = 0 if promote_t0 else min(gtier, 1)
                            bonus = max(bonus, 1.5)
                            # Never relabel a tier-1 core progression item (e.g. first PowerBomb,
                            # Super, or Missile) as a disposable "(local-detour)", which would
                            # slash its runner step budget to 25s and 1-strike-ban it on timeout.
                            if prev_gtier > 1:
                                reason_tag = "local-detour"
                    item_sub = _node_sub_type_for(r, n, node)
                    steps = _with_terminal_step(base_steps, r, n, "intra_item", item_sub)
                    total_cost = node_cost + 2.5 * self_fails + dmg_pen
                    score = max(0.0, total_cost - local_bonus - bonus)
                    candidates.append(
                        (
                            (safety_tier, gtier, score, r, n),
                            ExplorationPlan(
                                goal_kind="item",
                                target_room=r,
                                target_node=n,
                                steps=steps,
                                cost=total_cost,
                                reason=f"guided collect {item_name} ({reason_tag}) in {room.name} ({node_key(r, n)})",
                                can_return=is_safe,
                            ),
                        )
                    )

            # D. Maridia Tube break when Morph + PB available and tube intact.
            # Can be broken from inside the tube (n5) OR from bottom-right door (n2).
            if (
                non_boss_allowed
                and r == ROOM_MARIDIA_TUBE
                and n in (MARIDIA_TUBE_NODE_ID, 2)
                and FLAG_MARIDIA_TUBE_BROKEN not in flags
                and "Morph" in inv_items_key
                and rem_pb_at >= 1
            ):
                steps = _with_terminal_step(base_steps, r, n, "break_tube", "power_bomb")
                total_cost = node_cost + 2.5 * self_fails
                candidates.append(
                    (
                        (safety_tier, 4, max(0.0, total_cost - local_bonus), r, n),
                        ExplorationPlan(
                            goal_kind="event",
                            target_room=r,
                            target_node=n,
                            steps=steps,
                            cost=total_cost,
                            reason=f"guided break Maridia Tube ({node_key(r, n)})",
                            can_return=is_safe,
                        ),
                    )
                )

        if not candidates:
            # Fallback: allow any safe reachable non-Nothing item using the same unified
            # Pareto return-safety check (no duplicated PB round-trip patch).
            for (r, n) in sorted(node_labels.keys()):
                room = self.logic.by_snes_room_id(r)
                if room is None:
                    continue
                node = room.nodes.get(n)
                if node is None or not _is_item_node(node) or (r, n) in world.collected_items:
                    continue
                if world.failed_attempts.get((r, n, n), 0) >= max_retries:
                    continue
                item_name = self.item_locations.get((r, n)) or "Nothing"
                if item_name in _SKIP_ITEMS:
                    continue
                fb_lid, fb_safe = _select_best_label(
                    r,
                    n,
                    item_at_node=item_name,
                    require_safe=require_safe_return,
                    skip_self_replenish=True,
                )
                if fb_lid is None or (require_safe_return and not fb_safe):
                    continue
                fb_re, fb_rm, fb_rs, fb_rpb = label_rem[fb_lid]
                if (
                    not escape_active
                    and "Bombs" not in inv_items_key
                    and item_name not in ("PowerBomb", "Bombs")
                    and power_bombs > 0
                    and fb_rpb == 0
                ):
                    fb_inv0 = InventorySnapshot(
                        items=inv_items_key,
                        flags=inv_flags_key,
                        energy=min(max_energy, max(1, fb_re)),
                        max_energy=max_energy,
                        reserve_energy=max(0, fb_re - min(max_energy, max(1, fb_re))),
                        missiles=fb_rm,
                        max_missiles=max_missiles,
                        supers=fb_rs,
                        max_supers=max_supers,
                        power_bombs=0,
                        max_power_bombs=max_power_bombs,
                    )
                    if hasattr(fb_inv0, "with_item"):
                        fb_inv0 = fb_inv0.with_item(item_name)
                    if not self._has_zero_pb_escape(world, r, n, fb_inv0, max_retries):
                        continue
                base_steps = _reconstruct(fb_lid)
                steps = _with_terminal_step(base_steps, r, n, "intra_item", _node_sub_type_for(r, n, node))
                candidates.append(
                    (
                        (0, 6, label_cost[fb_lid], r, n),
                        ExplorationPlan(
                            goal_kind="item",
                            target_room=r,
                            target_node=n,
                            steps=steps,
                            cost=label_cost[fb_lid],
                            reason=f"guided fallback {item_name} in {room.name} ({node_key(r, n)})",
                            can_return=fb_safe,
                        ),
                    )
                )

        if not _allow_recovery_only:
            candidates = [c for c in candidates if c[1].goal_kind not in ("utility", "farm")]
        elif (
            candidates
            and not escape_active
            and (world.failed_attempts or world.banned_edges)
            and all(pl.goal_kind in ("utility", "farm") for _, pl in candidates)
        ):
            # When every real progression goal is behind failed/banned edges, do not emit
            # a phantom refill/farm goal that immediately hits no_reachable_goals on arrival
            # and causes backtrack cascades (M7 seed_34 BT#23..35, seed_38 BT#1..3).
            cur_rm_obj = self.logic.by_snes_room_id(current_room)
            in_heated_suitless = (
                not has_varia
                and cur_rm_obj is not None
                and bool(getattr(cur_rm_obj, "heated", False))
            )
            if not in_heated_suitless:
                full_inv = InventorySnapshot(
                    items=inv_items_key,
                    flags=inv_flags_key,
                    energy=max_energy,
                    max_energy=max_energy,
                    reserve_energy=reserve_energy,
                    missiles=max_missiles,
                    max_missiles=max_missiles,
                    supers=max_supers,
                    max_supers=max_supers,
                    power_bombs=max_power_bombs,
                    max_power_bombs=max_power_bombs,
                )
                full_boss_ready = frozenset(
                    ready_boss_rooms_for_preset(full_inv, inv_flags_key, preset=self.preset)
                ) | frozenset(boss_ready_rooms)
                probe_real = self.choose_next_goal(
                    world,
                    current_room,
                    current_node,
                    full_inv,
                    boss_ready_rooms=full_boss_ready,
                    require_safe_return=require_safe_return,
                    max_retries=max_retries,
                    low_energy_threshold=low_energy_threshold,
                    need_ammo_refill=False,
                    escape_active=False,
                    execution_stats=raw_stats,
                    entry_runway_tiles=entry_runway_tiles,
                    _ignore_stats=_ignore_stats,
                    _allow_recovery_only=False,
                )
                if probe_real is None:
                    candidates = []

        if not candidates:
            if active_stats is not None and not _ignore_stats:
                return self.choose_next_goal(
                    world,
                    current_room,
                    current_node,
                    inv,
                    boss_ready_rooms=boss_ready_rooms,
                    require_safe_return=require_safe_return,
                    max_retries=max_retries,
                    low_energy_threshold=low_energy_threshold,
                    need_ammo_refill=need_ammo_refill,
                    escape_active=escape_active,
                    execution_stats=raw_stats,
                    entry_runway_tiles=entry_runway_tiles,
                    _ignore_stats=True,
                    _allow_recovery_only=_allow_recovery_only,
                )
            return None

        # Never let risky enemy Energy farming preempt a reachable nearby safe Ship or
        # Energy Station refill when critically low on HP.
        if crit_energy and wanted_farm_resource == "Energy":
            has_nearby_safe_energy_refill = any(
                key[0] == 0
                and key[1] == -1
                and pl.goal_kind == "utility"
                and pl.steps
                and pl.steps[-1].kind == "intra_refill"
                and pl.steps[-1].node_sub_type in ("ship", "energy")
                and pl.cost <= 8.0
                for key, pl in candidates
            )
            if has_nearby_safe_energy_refill:
                candidates = [
                    ((key[0], 0, key[2], key[3], key[4]), pl)
                    if (key[1] == -1 and pl.goal_kind == "farm")
                    else (key, pl)
                    for key, pl in candidates
                ]

        candidates.sort(key=lambda item: item[0])
        return candidates[0][1]

    @staticmethod
    def _effective_farm_rate(spot: Any, resource: str) -> float:
        """Normalize a ``FarmSpot`` to expected drops-per-300f (~5s) cycle units."""
        raw = max(0.0, float(getattr(spot, "expected_yield", 0.0) or 0.0))
        cyc = int(getattr(spot, "cycle_frames", 0) or 0)
        per_300f = raw * (300.0 / max(20, cyc)) if cyc > 0 else raw
        if resource == "Energy":
            return per_300f / 10.0
        if resource == "Missile":
            return per_300f / 2.0
        return per_300f

    def _farm_spot_combat_penalty(
        self,
        spot: Any,
        inv: InventorySnapshotLike | None,
    ) -> float:
        """Penalize tanky, high-contact-damage, or self-destructing farm enemies."""
        if inv is None:
            return 0.0
        enemies_map = getattr(self.logic, "_enemies", None)
        spot_enemies = tuple(getattr(spot, "enemies", ()) or ())
        if not enemies_map or not spot_enemies:
            return 0.0
        items = getattr(inv, "items", frozenset())
        cur_hp = int(getattr(inv, "energy", 99)) + int(getattr(inv, "reserve_energy", 0))
        if "Plasma" in items or "ScrewAttack" in items:
            beam_dmg = 150.0
        elif "Wave" in items and "Spazer" in items:
            beam_dmg = 70.0
        elif "Spazer" in items:
            beam_dmg = 60.0
        elif "Wave" in items:
            beam_dmg = 50.0
        elif "Ice" in items:
            beam_dmg = 30.0
        else:
            beam_dmg = 20.0

        max_hp = 0
        max_contact = 0
        enemy_names: list[str] = []
        for ename, _cnt in spot_enemies:
            enemy_names.append(str(ename))
            einfo = enemies_map.get(ename)
            if einfo is None:
                continue
            max_hp = max(max_hp, int(getattr(einfo, "hp", 0) or 0))
            attacks = getattr(einfo, "attacks", None) or {}
            max_contact = max(max_contact, int(attacks.get("contact", 0) or 0))

        pen = 0.0
        shots = max_hp / beam_dmg if max_hp > 0 else 0.0
        if shots > 4.0:
            # Tanky enemies (e.g. 200-HP Sciser or 300-HP Skultera with Power Beam) take long cycles.
            pen += min(18.0, (shots - 4.0) * 2.0)
        if max_contact > 0 and cur_hp <= max_contact:
            # One contact hit is fatal (e.g. 60-dmg Geruta at 28 E, 80-dmg Choot at 31 E).
            pen += 25.0
        if enemy_names and all(n.lower() == "skree" for n in enemy_names):
            # Skrees dive and self-destruct into the floor with 55% noDrop.
            pen += 12.0
        return pen

    def _farm_spot_overhead(
        self,
        spot: Any,
        base_overhead: float,
        resource: str,
        *,
        inv: InventorySnapshotLike | None = None,
    ) -> float:
        """Price low-yield, tanky, or lethal farm spots steeply so safe refills win."""
        rate = self._effective_farm_rate(spot, resource)
        combat_pen = self._farm_spot_combat_penalty(spot, inv)
        if rate >= 0.5:
            return base_overhead + combat_pen
        # e.g. rate=0.02 (Skultera 2%) -> +40.0; rate=0.12 (Zoa 12%) -> +20.8; rate=0.25 -> +10.0.
        low_yield_pen = min(40.0, 2.5 / max(0.01, rate))
        return base_overhead + low_yield_pen + combat_pen

    def _can_return_after_boss(
        self,
        world: BlindWorldGraph,
        boss_room: int,
        boss_node: int,
        inv: InventorySnapshotLike,
        max_retries: int,
        get_reach: Any,
        can_return_to_ship: set[tuple[int, int]],
        *,
        ship_return_res: Mapping[tuple[int, int], tuple[int, int, int, int, int]] | None = None,
    ) -> bool:
        """Return True if defeating the boss in ``boss_room`` opens a resource-safe path to Ship."""
        info = combat_adapter.BOSS_ROOM_MAP.get(boss_room)
        if info is None or not hasattr(inv, "with_flag"):
            return False
        return self._can_return_with_inv(
            world,
            boss_room,
            boss_node,
            inv.with_flag(info.flag_name),
            max_retries,
            can_return_to_ship,
            ship_return_res=ship_return_res,
            get_reach_fallback=get_reach,
        )

    def _can_return_with_inv(
        self,
        world: BlindWorldGraph,
        start_room: int,
        start_node: int,
        inv_after: InventorySnapshotLike,
        max_retries: int,
        can_return_to_ship: set[tuple[int, int]],
        *,
        ship_return_res: Mapping[tuple[int, int], tuple[int, int, int, int, int]] | None = None,
        get_reach_fallback: Any = None,
        start_cleared_obstacles: frozenset[str] = frozenset(),
    ) -> bool:
        """Return True if ``inv_after`` at ``(start_room, start_node)`` has a resource-safe path to Ship.

        Models in-graph Energy Refill stations and Energy/PB/Super farm replenishment along
        the return leg, room-entry obstacle auto-clears, and obstacles already cleared while
        entering ``(start_room, start_node)``.
        """
        has_varia = "Varia" in getattr(inv_after, "items", frozenset())
        max_main_e = int(getattr(inv_after, "max_energy", int(getattr(inv_after, "energy", 99))))
        res_e_a = int(getattr(inv_after, "reserve_energy", 0))
        effective_energy = int(
            getattr(
                inv_after,
                "effective_energy",
                int(getattr(inv_after, "energy", 99)) + res_e_a,
            )
        )
        max_eff_e = max(effective_energy, max_main_e + res_e_a)
        avail_m = _available_ammo(inv_after, "Missile")
        avail_s = _available_ammo(inv_after, "Super")
        avail_pb = _available_ammo(inv_after, "PowerBomb")
        max_m = max(avail_m, int(getattr(inv_after, "max_missiles", 0)))
        max_s = max(avail_s, int(getattr(inv_after, "max_supers", 0)))
        max_pb = max(avail_pb, int(getattr(inv_after, "max_power_bombs", 0)))
        after_items_key = frozenset(getattr(inv_after, "items", frozenset()))
        after_flags_key = frozenset(getattr(inv_after, "flags", frozenset()))
        after_reach_cache: dict[tuple[int, int, tuple[int, int, int, int], frozenset[str]], Any] = {}
        farm_fn = getattr(self.logic, "farm_spots_in_room", None)
        farm_check_cache: dict[tuple[int, int, str], bool] = {}

        fast_spec_reach = bool(getattr(self.logic, "_supports_fast_reach", False))

        def _cap_for_mask(mask: int) -> int:
            if mask & 4:
                return max_eff_e
            if mask & 2:
                return max(effective_energy, max_main_e)
            return effective_energy

        def _inv_for_rem_ret(rm_v: int, rs_v: int, rpb_v: int, e_cap: int = effective_energy) -> InventorySnapshot:
            if (
                e_cap == effective_energy
                and rm_v == avail_m
                and rs_v == avail_s
                and rpb_v == avail_pb
                and isinstance(inv_after, InventorySnapshot)
            ):
                return inv_after
            if e_cap > res_e_a:
                em = min(max_main_e, max(1, e_cap - res_e_a))
                er = res_e_a
            else:
                em = min(max_main_e, max(1, e_cap))
                er = 0
            return InventorySnapshot(
                items=after_items_key,
                flags=after_flags_key,
                energy=em,
                max_energy=max_main_e,
                reserve_energy=er,
                missiles=rm_v,
                max_missiles=max_m,
                supers=rs_v,
                max_supers=max_s,
                power_bombs=rpb_v,
                max_power_bombs=max_pb,
            )

        def _after_reach(
            rr: int,
            nn: int,
            *,
            rm_v: int = avail_m,
            rs_v: int = avail_s,
            rpb_v: int = avail_pb,
            e_cap: int = effective_energy,
        ) -> Any:
            rm_obj = self.logic.by_snes_room_id(rr)
            if rm_obj is None:
                return None
            base_inv = _inv_for_rem_ret(rm_v, rs_v, rpb_v, e_cap)
            eff_use_inv = world._optimistic_inv_for_room(rr, base_inv, entry_node=nn)
            eff_f_key = (
                after_flags_key
                if eff_use_inv is base_inv
                else frozenset(getattr(eff_use_inv, "flags", frozenset()))
            )
            cleared_obs = world._cleared_obstacles_for_room(
                rr,
                rm_obj,
                eff_use_inv,
                allow_auto_clear=(rr != start_room),
                entry_node=nn,
            )
            if rr == start_room and nn == start_node and start_cleared_obstacles:
                cleared_obs = cleared_obs | start_cleared_obstacles
            runway_t = 0.0
            entry_caps: frozenset[str] = frozenset()
            if (rr, nn) != (start_room, start_node) and fast_spec_reach:
                rw_cap_fn = getattr(self.logic, "exit_capabilities_for_door", None)
                src_peer = world.door_links.get((rr, nn))
                if src_peer is not None and callable(rw_cap_fn):
                    sr_id, sn_id = src_peer
                    if self.preset == "Basic":
                        if (
                            self._effective_door_lock(world, rr, nn, escape_active=False) == "blue"
                            and self._effective_door_lock(world, sr_id, sn_id, escape_active=False) == "blue"
                        ):
                            src_rm = self.logic.by_snes_room_id(sr_id)
                            if src_rm is not None:
                                runway_t = min(
                                    7.5,
                                    float(getattr(src_rm, "leave_runway_tiles", {}).get(sn_id, 0.0)),
                                )
                    else:
                        dst_lk_ret = self._effective_door_lock(world, rr, nn, escape_active=False)
                        if (
                            dst_lk_ret not in ("gray", "grey", "wall", "closed", "closedwall")
                            and self._can_cross_door(world, sr_id, sn_id, base_inv, escape_active=False)[0]
                        ):
                            runway_t, entry_caps = rw_cap_fn(sr_id, sn_id, base_inv)
            ak = (min(10, rm_v), min(5, rs_v), min(5, rpb_v), _energy_bucket(e_cap, has_varia=has_varia))
            key = (rr, nn, ak, cleared_obs, runway_t, entry_caps)
            if key in after_reach_cache:
                return after_reach_cache[key]
            locks = self._room_locks_map(world, rr, escape_active=False)
            gkey = (
                rr,
                nn,
                after_items_key,
                eff_f_key,
                ak,
                tuple(sorted(locks.items())),
                cleared_obs,
                runway_t,
                entry_caps,
            )
            res = self._reach_cache.get(gkey)
            spec_key = (gkey, "door_only") if fast_spec_reach else gkey
            if res is None:
                res = self._spec_reach_cache.get(spec_key)
            if res is None:
                reach_kw: dict[str, Any] = {"door_locks": locks}
                if cleared_obs:
                    reach_kw["cleared_obstacles"] = cleared_obs
                if fast_spec_reach:
                    reach_kw["return_analysis"] = "none"
                    reach_kw["compute_blocked"] = False
                    if runway_t > 0.0:
                        reach_kw["entry_runway_tiles"] = runway_t
                    if entry_caps:
                        reach_kw["entry_capabilities"] = entry_caps
                res = self.logic.reachable_in_room(rr, nn, eff_use_inv, **reach_kw)
                if len(self._spec_reach_cache) > 16000:
                    self._spec_reach_cache.clear()
                self._spec_reach_cache[spec_key] = res
            # A return path through an undefeated ready boss/mini-boss (e.g. Maridia Tube ->
            # Spore Spawn Room n2 -> defeat Spore Spawn -> n1 -> Ship) unlocks its exit door
            # when a fight strat setting the boss flag is reachable from entry node nn.
            boss_meta = combat_adapter.BOSS_ROOM_MAP.get(rr)
            bflag = boss_meta.flag_name if boss_meta is not None else None
            if (
                bflag is not None
                and rr != ROOM_MOTHER_BRAIN
                and bflag not in eff_f_key
                and hasattr(eff_use_inv, "with_flag")
                and res is not None
                and _combat_boss_readiness(rr, base_inv, preset=self.preset).ready
            ):
                room_strats = getattr(rm_obj, "basic_strats", ())
                can_trigger_boss = any(
                    bflag in getattr(st, "sets_flags", ()) and st.from_node in res.reachable_nodes
                    for st in room_strats
                )
                if can_trigger_boss:
                    reach_kw_b: dict[str, Any] = {"door_locks": locks}
                    if cleared_obs:
                        reach_kw_b["cleared_obstacles"] = cleared_obs
                    if fast_spec_reach:
                        reach_kw_b["return_analysis"] = "none"
                        reach_kw_b["compute_blocked"] = False
                    res = self.logic.reachable_in_room(rr, nn, eff_use_inv.with_flag(bflag), **reach_kw_b)
            after_reach_cache[key] = res
            return res

        def _has_farm_at(rr: int, nn: int, resource: str, cur_inv_obj: InventorySnapshot) -> bool:
            if not callable(farm_fn):
                return False
            if self._farm_rooms is not None and rr not in self._farm_rooms:
                return False
            if world.farm_failures(rr, nn) >= max_retries:
                return False
            ck = (rr, nn, resource)
            hit = farm_check_cache.get(ck)
            if hit is not None:
                return hit
            locks = self._room_locks_map(world, rr, escape_active=False)
            spots = farm_fn(rr, nn, cur_inv_obj, resource=resource, door_locks=locks)
            if resource in ("PowerBomb", "Super"):
                # Require a reliable farm (>= 0.2 effective drops/300f, e.g. Zeb/Viola/Puyo/Sciser)
                # so return safety never gambles on a <2% Zeela drop behind a PB wall.
                ok = any(self._effective_farm_rate(sp, resource) >= 0.2 for sp in spots)
            else:
                ok = bool(spots)
            farm_check_cache[ck] = ok
            return ok

        def _combines_to_ship(
            node: tuple[int, int],
            ch: int,
            cd: int,
            rm_v: int,
            rs_v: int,
            rpb_v: int,
            nmask: int,
        ) -> bool:
            if node == (ROOM_LANDING_SITE, SHIP_NODE_ID):
                return True
            if node not in can_return_to_ship:
                return False
            if node != (start_room, start_node):
                rm_chk = self.logic.by_snes_room_id(node[0])
                nd_chk = rm_chk.nodes.get(node[1]) if rm_chk is not None else None
                if not (
                    nd_chk is not None
                    and (
                        _is_traversable_door_node(nd_chk)
                        or _refill_kind_for(node[0], node[1], nd_chk) == "energy"
                    )
                ):
                    return False
            rem = ship_return_res.get(node) if ship_return_res is not None else None
            if rem is None:
                return ch == 0 and cd == 0 and rm_v >= avail_m and rs_v >= avail_s and rpb_v >= avail_pb
            rh, rd, rm_a, rs_a, rpb_a = rem
            if rm_v < rm_a or rs_v < rs_a or rpb_v < rpb_a:
                return False
            return _energy_route_ok(
                _cap_for_mask(nmask),
                has_varia=has_varia,
                heat_frames=ch + rh,
                energy_damage=cd + rd,
                resource_multiplier=self._resource_multiplier,
            )

        visited_cost: dict[tuple[int, int, int], int] = {(start_room, start_node, 0): 0}
        queue: deque[tuple[int, int, int, int, int, int, int, int]] = deque()
        # Seed queue with initial node (start_room, start_node) so start-node farms &
        # multi-room paths use the exact same unified transition loop.
        if _combines_to_ship((start_room, start_node), 0, 0, avail_m, avail_s, avail_pb, 0):
            return True
        queue.append((start_room, start_node, 0, 0, avail_m, avail_s, avail_pb, 0))

        def _enqueue_state(
            rr: int,
            nn: int,
            nh: int,
            ndmg: int,
            nrm: int,
            nrs: int,
            nrpb: int,
            nmask: int,
        ) -> bool:
            if _combines_to_ship((rr, nn), nh, ndmg, nrm, nrs, nrpb, nmask):
                return True
            e_cost = ndmg + (
                0 if (nh <= 0 or has_varia) else heat_frames_to_hp(nh, self._resource_multiplier)
            )
            vkey = (rr, nn, nmask)
            if e_cost < visited_cost.get(vkey, 10**9):
                visited_cost[vkey] = e_cost
                queue.append((rr, nn, nh, ndmg, nrm, nrs, nrpb, nmask))
            return False

        def _try_return_farms(
            rr: int,
            nn: int,
            nh: int,
            ndmg: int,
            nrm: int,
            nrs: int,
            nrpb: int,
            nmask: int,
        ) -> bool:
            # Energy Refill Station resets accumulated return heat/damage up to max_main_e.
            rm_r = self.logic.by_snes_room_id(rr)
            nd_r = rm_r.nodes.get(nn) if rm_r is not None else None
            if (
                nd_r is not None
                and not (nmask & 6)
                and _refill_kind_for(rr, nn, nd_r) == "energy"
                and world.failed_attempts.get((rr, nn, nn), 0) < max_retries
                and (nh > 0 or ndmg > 0 or max_main_e > effective_energy)
            ):
                if _enqueue_state(rr, nn, 0, 0, nrm, nrs, nrpb, nmask | 2):
                    return True
            if not callable(farm_fn):
                return False
            if self._farm_rooms is not None and rr not in self._farm_rooms:
                return False
            e_cap = _cap_for_mask(nmask)
            cur_inv_obj: InventorySnapshot | None = None
            if not (nmask & 4) and (nh > 0 or ndmg > 0 or max_eff_e > e_cap):
                cur_inv_obj = cur_inv_obj or _inv_for_rem_ret(nrm, nrs, nrpb, e_cap)
                if _has_farm_at(rr, nn, "Energy", cur_inv_obj):
                    if _enqueue_state(rr, nn, 0, 0, nrm, nrs, nrpb, nmask | 4):
                        return True
            if nmask & 1:
                return False
            if nrpb < max_pb and ("Bombs" not in after_items_key or nrpb == 0):
                cur_inv_obj = cur_inv_obj or _inv_for_rem_ret(nrm, nrs, nrpb, e_cap)
                if _has_farm_at(rr, nn, "PowerBomb", cur_inv_obj):
                    if _enqueue_state(rr, nn, nh, ndmg, nrm, nrs, max_pb, nmask | 1):
                        return True
            if nrs == 0 and max_s > 0:
                cur_inv_obj = cur_inv_obj or _inv_for_rem_ret(nrm, nrs, nrpb, e_cap)
                if _has_farm_at(rr, nn, "Super", cur_inv_obj):
                    if _enqueue_state(rr, nn, nh, ndmg, nrm, max_s, nrpb, nmask | 1):
                        return True
            return False

        while queue:
            r, n, cur_heat, cur_dmg, cur_rm, cur_rs, cur_rpb, cur_mask = queue.popleft()
            if _combines_to_ship((r, n), cur_heat, cur_dmg, cur_rm, cur_rs, cur_rpb, cur_mask):
                return True
            if _try_return_farms(r, n, cur_heat, cur_dmg, cur_rm, cur_rs, cur_rpb, cur_mask):
                return True
            rm = self.logic.by_snes_room_id(r)
            if rm is None:
                continue
            cur_e_cap = _cap_for_mask(cur_mask)
            if get_reach_fallback is not None and cur_mask == 0 and (r, n) != (start_room, start_node):
                r_reach = get_reach_fallback(r, n)
            else:
                r_reach = _after_reach(r, n, rm_v=cur_rm, rs_v=cur_rs, rpb_v=cur_rpb, e_cap=cur_e_cap)
            if r_reach is None:
                continue
            step_inv_for_door = _inv_for_rem_ret(cur_rm, cur_rs, cur_rpb, cur_e_cap)
            for tn, nr in r_reach.reachable_nodes.items():
                step_heat = max(0, int(getattr(nr, "min_heat_frames", 0) or 0))
                step_dmg = max(0, int(getattr(nr, "min_energy_damage", 0) or 0))
                if _is_big_boy_drain(r, nr):
                    cur_rem_e = cur_e_cap - cur_dmg - (
                        0 if (cur_heat <= 0 or has_varia) else heat_frames_to_hp(cur_heat, self._resource_multiplier)
                    )
                    if cur_rem_e < 1:
                        continue
                    post_drain_e = 1 + min(int(getattr(inv_after, "reserve_energy", 0)), max(0, cur_rem_e - 1))
                    step_dmg = max(0, cur_rem_e - post_drain_e)
                sm, ss, spb = _ammo_breakdown(getattr(nr, "min_ammo", None))
                nh, ndmg = cur_heat + step_heat, cur_dmg + step_dmg
                nrm, nrs, nrpb = cur_rm - sm, cur_rs - ss, cur_rpb - spb
                if nrm < 0 or nrs < 0 or nrpb < 0:
                    continue
                if not _energy_route_ok(
                    cur_e_cap,
                    has_varia=has_varia,
                    heat_frames=nh,
                    energy_damage=ndmg,
                    resource_multiplier=self._resource_multiplier,
                ):
                    continue
                if _combines_to_ship((r, tn), nh, ndmg, nrm, nrs, nrpb, cur_mask):
                    return True
                if tn != n and _try_return_farms(r, tn, nh, ndmg, nrm, nrs, nrpb, cur_mask):
                    return True
                nd = rm.nodes.get(tn)
                if nd is None or not _is_traversable_door_node(nd):
                    continue
                if (r, tn) in _NO_TURNBACK_ENTRY_DOORS and tn == n:
                    continue
                if world.failed_attempts.get((r, tn, tn), 0) >= max_retries:
                    continue
                if not self._can_cross_door(world, r, tn, step_inv_for_door, escape_active=False)[0]:
                    continue
                dst = world.door_links.get((r, tn))
                if dst is not None:
                    if _enqueue_state(dst[0], dst[1], nh, ndmg, nrm, nrs, nrpb, cur_mask):
                        return True
        return False

    def _has_zero_pb_escape(
        self,
        world: BlindWorldGraph,
        start_room: int,
        start_node: int,
        inv_zero_pb: InventorySnapshot,
        max_retries: int,
    ) -> bool:
        """Return True iff from ``(start_room, start_node)`` with 0 PBs (and no Bombs),
        Samus can reach Ship, an uncollected PowerBomb/Bombs pickup, or a PB farm
        using strictly 0 Power Bombs.
        """
        farm_fn = getattr(self.logic, "farm_spots_in_room", None)
        fast_spec_reach = bool(getattr(self.logic, "_supports_fast_reach", False))
        seen: set[tuple[int, int]] = {(start_room, start_node)}
        queue: deque[tuple[int, int]] = deque([(start_room, start_node)])

        def _is_pb_recovery(rr: int, nn: int) -> bool:
            if (rr, nn) == (ROOM_LANDING_SITE, SHIP_NODE_ID):
                return True
            if (rr, nn) not in world.collected_items:
                it_here = self.item_locations.get((rr, nn))
                if it_here in ("PowerBomb", "Bombs"):
                    return True
            if callable(farm_fn) and (self._farm_rooms is None or rr in self._farm_rooms):
                if world.farm_failures(rr, nn) < max_retries:
                    locks = self._room_locks_map(world, rr, escape_active=False)
                    spots = farm_fn(rr, nn, inv_zero_pb, resource="PowerBomb", door_locks=locks)
                    if any(self._effective_farm_rate(sp, "PowerBomb") >= 0.2 for sp in spots):
                        return True
            return False

        if _is_pb_recovery(start_room, start_node):
            return True

        while queue:
            r, n = queue.popleft()
            rm = self.logic.by_snes_room_id(r)
            if rm is None:
                continue
            locks = self._room_locks_map(world, r, escape_active=False)
            if fast_spec_reach:
                reach = self.logic.reachable_in_room(
                    r, n, inv_zero_pb, door_locks=locks, return_analysis="none", compute_blocked=False
                )
            else:
                reach = self.logic.reachable_in_room(r, n, inv_zero_pb, door_locks=locks)
            for tn, nr in reach.reachable_nodes.items():
                _sm, _ss, spb = _ammo_breakdown(getattr(nr, "min_ammo", None))
                if spb > 0:
                    continue
                if _is_pb_recovery(r, tn):
                    return True
                nd = rm.nodes.get(tn)
                if nd is None or not _is_traversable_door_node(nd):
                    continue
                if (r, tn) in _NO_TURNBACK_ENTRY_DOORS and tn == n:
                    continue
                if world.failed_attempts.get((r, tn, tn), 0) >= max_retries:
                    continue
                if not self._can_cross_door(world, r, tn, inv_zero_pb, escape_active=False)[0]:
                    continue
                dst = world.door_links.get((r, tn))
                if dst is not None and dst not in seen:
                    seen.add(dst)
                    queue.append(dst)
        return False

    def _compute_ship_return_set(
        self,
        world: BlindWorldGraph,
        inv: InventorySnapshotLike,
        max_retries: int,
        get_reach: Any,
        *,
        reached_nodes: frozenset[tuple[int, int]] | None = None,
        local_reach_cache: Mapping[tuple[int, int], Any] | None = None,
        current_pos: tuple[int, int] | None = None,
        out_return_res: dict[tuple[int, int], tuple[int, int, int, int, int]] | None = None,
        execution_stats: ExecutionStats | None = None,
    ) -> set[tuple[int, int]]:
        """Energy/ammo-aware reverse Dijkstra over the forward-reachable graph back to Ship."""
        anchors: set[tuple[int, int]] = {(ROOM_LANDING_SITE, SHIP_NODE_ID)}
        reached_by_room: dict[int, set[int]] = defaultdict(set)
        if reached_nodes is not None:
            for r, n in reached_nodes:
                reached_by_room[r].add(n)

        has_varia = "Varia" in getattr(inv, "items", frozenset())
        has_bombs = "Bombs" in getattr(inv, "items", frozenset())
        max_energy = int(getattr(inv, "max_energy", int(getattr(inv, "energy", 99))))
        effective_energy = int(
            getattr(
                inv,
                "effective_energy",
                int(getattr(inv, "energy", 99)) + int(getattr(inv, "reserve_energy", 0)),
            )
        )
        avail_m = _available_ammo(inv, "Missile")
        avail_s = _available_ammo(inv, "Super")
        avail_pb = _available_ammo(inv, "PowerBomb")

        reverse_links: dict[tuple[int, int], list[tuple[int, int]]] = defaultdict(list)
        incoming_doors: dict[int, set[int]] = defaultdict(set)

        for (sr, sn), (dr, dn) in sorted(world.door_links.items()):
            if reached_nodes is not None and (sr, sn) not in reached_nodes:
                continue
            incoming_doors[dr].add(dn)
            if world.failed_attempts.get((sr, sn, sn), 0) >= max_retries:
                continue
            if not self._can_cross_door(world, sr, sn, inv, escape_active=False)[0]:
                continue
            reverse_links[(dr, dn)].append((sr, sn))

        _INF_RANK = (10**9, 10**9)
        best_rank: dict[tuple[int, int], tuple[int, int]] = {a: (0, 0) for a in sorted(anchors)}
        best_res: dict[tuple[int, int], tuple[int, int, int, int, int]] = {
            a: (0, 0, 0, 0, 0) for a in sorted(anchors)
        }
        # Heap: (e_cost, ammo_total, heat, dmg, m, s, pb, room_id, node_id)
        heap: list[tuple[int, int, int, int, int, int, int, int, int]] = [
            (0, 0, 0, 0, 0, 0, 0, a[0], a[1]) for a in sorted(anchors)
        ]
        while heap:
            e_cost, ammo_tot, r_heat, r_dmg, r_m, r_s, r_pb, rb, nb = heappop(heap)
            cur_rank = (e_cost, ammo_tot)
            if cur_rank > best_rank.get((rb, nb), _INF_RANK):
                continue
            for ra, na in reverse_links.get((rb, nb), ()):
                if current_pos == (ra, na) and (ra, na) in _NO_TURNBACK_ENTRY_DOORS:
                    continue
                if cur_rank < best_rank.get((ra, na), _INF_RANK):
                    best_rank[(ra, na)] = cur_rank
                    best_res[(ra, na)] = (r_heat, r_dmg, r_m, r_s, r_pb)
                    heappush(heap, (e_cost, ammo_tot, r_heat, r_dmg, r_m, r_s, r_pb, ra, na))
            room_b = self.logic.by_snes_room_id(rb)
            if room_b is None:
                continue
            nb_nd = room_b.nodes.get(nb)
            if not (
                (rb, nb) == (ROOM_LANDING_SITE, SHIP_NODE_ID)
                or (nb_nd is not None and _is_traversable_door_node(nb_nd))
                or (nb_nd is not None and _refill_kind_for(rb, nb, nb_nd) == "energy")
            ):
                continue
            if reached_nodes is not None:
                cand_nodes = sorted(reached_by_room.get(rb, ()))
            else:
                cand_nodes = sorted(
                    set(incoming_doors.get(rb, ()))
                    | {
                        nid
                        for nid, nd in room_b.nodes.items()
                        if _is_item_node(nd) or nid == MARIDIA_TUBE_NODE_ID
                    }
                )
            nb_cached = local_reach_cache.get((rb, nb)) if local_reach_cache is not None else None
            for u in cand_nodes:
                if best_rank.get((rb, u), _INF_RANK) <= cur_rank:
                    continue
                u_nd = room_b.nodes.get(u)
                is_door = _is_traversable_door_node(u_nd) if u_nd is not None else False
                # Skip internal junction nodes that are neither doors, items, refills, bosses, nor current pose.
                if u_nd is not None and (rb, u) != current_pos:
                    is_item = _is_item_node(u_nd)
                    if not (
                        is_door
                        or (is_item and (rb, u) not in world.collected_items)
                        or _refill_kind_for(rb, u, u_nd) is not None
                        or (rb == ROOM_MARIDIA_TUBE and u == MARIDIA_TUBE_NODE_ID)
                        or rb in combat_adapter.BOSS_ROOM_MAP
                    ):
                        continue
                if world.failed_attempts.get((rb, u, nb), 0) >= max_retries:
                    continue

                step_heat = 0
                step_dmg = 0
                sm, ss, spb = 0, 0, 0
                obs_rev_pb = (
                    execution_stats.edge_high_pb_loss(rb, u, nb)
                    if (execution_stats is not None and not has_bombs)
                    else 0
                )
                shortcut_ok = False
                if (
                    nb_cached is not None
                    and not is_door
                    and obs_rev_pb == 0
                    and self._effective_door_lock(world, rb, nb, escape_active=False) == "blue"
                ):
                    nr_fwd = nb_cached.reachable_nodes.get(u)
                    if (
                        nr_fwd is not None
                        and bool(getattr(nr_fwd, "return_to_entry", False))
                        and int(getattr(nr_fwd, "min_heat_frames", 0) or 0) == 0
                        and int(getattr(nr_fwd, "min_energy_damage", 0) or 0) == 0
                        and _ammo_cost(getattr(nr_fwd, "min_ammo", None)) == 0
                    ):
                        shortcut_ok = True

                is_bb_drain = False
                if not shortcut_ok:
                    u_reach = get_reach(rb, u)
                    if u_reach is None or nb not in u_reach.reachable_nodes:
                        continue
                    nr_rev = u_reach.reachable_nodes[nb]
                    step_heat = max(0, int(getattr(nr_rev, "min_heat_frames", 0) or 0))
                    step_dmg = max(0, int(getattr(nr_rev, "min_energy_damage", 0) or 0))
                    is_bb_drain = _is_big_boy_drain(rb, nr_rev)
                    sm, ss, spb = _ammo_breakdown(getattr(nr_rev, "min_ammo", None))
                nb_nd = room_b.nodes.get(nb)
                if (
                    not has_varia
                    and step_heat > 0
                    and (_is_elevator_node(u_nd) or _is_elevator_node(nb_nd))
                ):
                    step_heat += _heated_elevator_extra_heat(step_heat)
                if step_heat > 0 and not has_varia and execution_stats is not None:
                    obs_rev_heat = (
                        execution_stats.edge_high_damage(rb, u, nb)
                        if (rb, u, nb) in execution_stats.edges
                        else (
                            execution_stats.edge_high_damage(rb, nb, u)
                            if (rb, nb, u) in execution_stats.edges
                            else 0
                        )
                    )
                    heat_hp_rev = heat_frames_to_hp(step_heat, self._resource_multiplier)
                    if obs_rev_heat > heat_hp_rev:
                        step_dmg = max(step_dmg, obs_rev_heat - heat_hp_rev)
                if obs_rev_pb > spb:
                    spb = obs_rev_pb

                nh = r_heat + step_heat
                ndmg = r_dmg + step_dmg
                nm = r_m + sm
                ns = r_s + ss
                npb = r_pb + spb
                if nm > avail_m or ns > avail_s or npb > avail_pb:
                    continue
                if is_bb_drain:
                    # Big Boy Room drains main energy to 1 HP while preserving reserves;
                    # any arrival HP >= 1 survives if (1 + reserve_energy) covers the downstream leg.
                    post_drain_cap = 1 + int(getattr(inv, "reserve_energy", 0))
                    if not _energy_route_ok(
                        post_drain_cap,
                        has_varia=has_varia,
                        heat_frames=r_heat,
                        energy_damage=r_dmg,
                        resource_multiplier=self._resource_multiplier,
                    ):
                        continue
                    prop_h, prop_dmg = 0, 0
                else:
                    if not _energy_route_ok(
                        effective_energy,
                        has_varia=has_varia,
                        heat_frames=nh,
                        energy_damage=ndmg,
                        resource_multiplier=self._resource_multiplier,
                    ):
                        continue
                    # Reaching a working Energy Refill station whose return leg to Ship fits in
                    # main max_energy resets remaining energy return cost for upstream nodes.
                    if (
                        _refill_kind_for(rb, u, u_nd) == "energy"
                        and world.failed_attempts.get((rb, u, u), 0) < max_retries
                        and _energy_route_ok(
                            max_energy,
                            has_varia=has_varia,
                            heat_frames=nh,
                            energy_damage=ndmg,
                            resource_multiplier=self._resource_multiplier,
                        )
                    ):
                        prop_h, prop_dmg = 0, 0
                    else:
                        prop_h, prop_dmg = nh, ndmg
                next_e_cost = prop_dmg + (
                    0 if (prop_h <= 0 or has_varia) else heat_frames_to_hp(prop_h, self._resource_multiplier)
                )
                next_ammo_tot = nm + 3 * ns + 10 * npb
                next_rank = (next_e_cost, next_ammo_tot)
                if next_rank < best_rank.get((rb, u), _INF_RANK):
                    best_rank[(rb, u)] = next_rank
                    best_res[(rb, u)] = (prop_h, prop_dmg, nm, ns, npb)
                    heappush(heap, (next_e_cost, next_ammo_tot, prop_h, prop_dmg, nm, ns, npb, rb, u))
        if out_return_res is not None:
            out_return_res.update(best_res)
        return set(best_rank.keys())


__all__ = ["SpoilerGuide", "detect_spoiler_preset", "ready_boss_rooms_for_preset"]
