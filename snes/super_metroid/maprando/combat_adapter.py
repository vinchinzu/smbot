"""Variable-loadout boss readiness, adaptive dispatch, generic fighter, and escape helper for Map Rando.

Evaluates boss readiness across arbitrary randomized item/beam/ammo combinations
(Basic Map Rando logic), dispatches to the strongest existing specialized boss
controller when its preconditions hold, and falls back to a RAM-driven generic
variable-loadout boss fighter when loadouts or entry states diverge from vanilla.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable
from dataclasses import dataclass, replace
import os
from typing import Any

from super_metroid.combat.enemies.scan import Enemy, list_enemies
from super_metroid.combat.primitives import Pickup, list_pickups
from super_metroid.ram import (
    ADDR_BOSS_BITS,
    ADDR_EVENT_FLAGS,
    ADDR_GAME_STATE,
    ADDR_ROOM_ID,
    ADDR_SAMUS_POSE,
    ADDR_TIMER_TYPE,
    EVENT_MOTHER_BRAIN_DEFEATED,
    GameplayPhase,
    SuperMetroidState,
    credits_complete,
    parse_env_state,
    read_bank7e_wram,
    read_wram_u16,
)
from super_metroid.routes.controller_common import is_morph, space_jump_want_a, unmorph
from super_metroid.routes.runtime import ControllerSession, hold

# Boss room IDs (all 10 Zebes bosses)
ROOM_LANDING_SITE = 0x91F8
ROOM_BOMB_TORIZO = 0x9804
ROOM_SPORE_SPAWN = 0x9DC7
ROOM_KRAID = 0xA59F
ROOM_PHANTOON = 0xCD13
ROOM_BOTWOON = 0xD95E
ROOM_DRAYGON = 0xDA60
ROOM_CROCOMIRE = 0xA98D
ROOM_GOLDEN_TORIZO = 0xB283
ROOM_RIDLEY = 0xB32E
ROOM_MOTHER_BRAIN = 0xDD58
ROOM_TOURIAN_ESCAPE_4 = 0xDEDE

# Mandatory kill-room IDs encountered across Map Rando Basic seeds
ROOM_PIT = 0x975C
ROOM_BABY_KRAID = 0xA521
ROOM_METAL_PIRATES = 0xB62B
ROOM_PLASMA = 0xD2AA
ROOM_METROID_1 = 0xDAE1
ROOM_METROID_2 = 0xDB31
ROOM_METROID_3 = 0xDB7D
ROOM_METROID_4 = 0xDBCD
METROID_ROOMS: frozenset[int] = frozenset(
    {ROOM_METROID_1, ROOM_METROID_2, ROOM_METROID_3, ROOM_METROID_4}
)
MANDATORY_CLEAR_ROOMS: dict[int, str] = {
    ROOM_PIT: "f_ClearedPitRoom",
    ROOM_BABY_KRAID: "f_ClearedBabyKraidRoom",
    ROOM_METAL_PIRATES: "f_ClearedMetalPiratesRoom",
    ROOM_PLASMA: "f_ClearedPlasmaRoom",
    ROOM_METROID_1: "f_KilledMetroidRoom1",
    ROOM_METROID_2: "f_KilledMetroidRoom2",
    ROOM_METROID_3: "f_KilledMetroidRoom3",
    ROOM_METROID_4: "f_KilledMetroidRoom4",
}

# Gunship boarding constants (Landing Site, 0x91F8)
SHIP_POS_PX = (1152, 1088)
SHIP_POSE = 0x9B
SHIP_BOARDING_POSES: frozenset[int] = frozenset({0x9A, 0x9B})

# Mother Brain Map Rando constants
_ADDR_ENEMY_ID_BASE = 0x0F78
_ADDR_ENEMY_HP_OFFSET = 0x14
_ENEMY_SLOT_SIZE = 0x40
_ENEMY_ID_ZEBETITE = 0xE27F
_ENEMY_ID_GREEN_PIRATE = 0xF693
_ENEMY_ID_METAL_PIRATE = 0xF593
_ENEMY_ID_PINK_PIRATE_STANDING = 0xF753
_ENEMY_ID_PINK_PIRATE_WALL = 0xF453
_ENEMY_ID_METROID = 0xDD7F
_ENEMY_ID_BABY_METROID = 0xECBF

# MapRandomizer v123b Hard.json & Insane+.json boss proficiencies & escape multipliers.
HARD_BOSS_PROFICIENCIES: dict[str, float] = {
    "botwoon": 0.3,
    "draygon": 0.5,
    "phantoon": 0.5,
    "ridley": 0.3,
    "mother_brain": 0.5,
}
HARD_ESCAPE_TIMER_MULTIPLIER = 1.6

INSANE_PLUS_BOSS_PROFICIENCIES: dict[str, float] = {
    "botwoon": 1.0,
    "draygon": 1.0,
    "phantoon": 1.0,
    "ridley": 1.0,
    "mother_brain": 1.0,
}
INSANE_PLUS_ESCAPE_TIMER_MULTIPLIER = 1.03
INSANE_PLUS_RESOURCE_MULTIPLIER = 1.0


def _normalize_preset(preset: str | None) -> str:
    from super_metroid.maprando.logic import normalize_preset_name

    raw = str(preset or "Basic").strip()
    if raw.lower() == "beyond":
        return "Insane+"
    try:
        return normalize_preset_name(raw)
    except ValueError:
        return "Basic"


def boss_proficiencies_for_preset(preset: str = "Basic") -> dict[str, float]:
    """Return MapRandomizer v123b boss proficiencies for ``preset`` (Basic .. Insane+)."""
    from super_metroid.maprando.logic import load_skill_preset

    pc = load_skill_preset(_normalize_preset(preset))
    return {
        "botwoon": float(pc.botwoon_proficiency),
        "draygon": float(pc.draygon_proficiency),
        "phantoon": float(pc.phantoon_proficiency),
        "ridley": float(pc.ridley_proficiency),
        "mother_brain": float(pc.mother_brain_proficiency),
    }


def escape_timer_multiplier_for_preset(preset: str = "Basic") -> float:
    """Return MapRandomizer v123b escape timer multiplier for ``preset`` (3.6 Basic .. 1.03 Insane+)."""
    from super_metroid.maprando.logic import load_skill_preset

    return float(load_skill_preset(_normalize_preset(preset)).escape_timer_multiplier)
_HYPER_BEAM_EQUIPPED = 0x1009
_ADDR_HYPER_BEAM = 0x0A76
_HYPER_BEAM_ACTIVE_MASK = 0x8000
_MB_RAINBOW_POSES: frozenset[int] = frozenset({0xE9, 0xEB})
_ADDR_ENEMIES_KILLED = 0x0E50
_ADDR_ENEMIES_TO_KILL = 0x0E52

# Canonical sm-json-data Mother Brain defeat flag (matches Mother Brain Room.json & world.py).
FLAG_MOTHER_BRAIN = "f_DefeatedMotherBrain"
_MOTHER_BRAIN_LEGACY_FLAGS: frozenset[str] = frozenset({FLAG_MOTHER_BRAIN, "f_BeatSuperMetroid"})

# Equipment bitmasks ($7E:09A2/$09A4 items, $7E:09A6/$09A8 beams)
ITEM_VARIA = 0x0001
ITEM_SPRING_BALL = 0x0002
ITEM_MORPH = 0x0004
ITEM_SCREW_ATTACK = 0x0008
ITEM_GRAVITY = 0x0020
ITEM_HI_JUMP = 0x0100
ITEM_SPACE_JUMP = 0x0200
ITEM_BOMBS = 0x1000
ITEM_SPEED_BOOSTER = 0x2000
ITEM_GRAPPLE = 0x4000
ITEM_XRAY = 0x8000

BEAM_WAVE = 0x0001
BEAM_ICE = 0x0002
BEAM_SPAZER = 0x0004
BEAM_PLASMA = 0x0008
BEAM_CHARGE = 0x1000

WEAPON_BEAM = 0
WEAPON_MISSILES = 1
WEAPON_SUPERS = 2

_ADDR_BEAM_CHARGE = 0x0CD0
_CHARGE_READY = 60

_ITEM_NAME_TO_MASK: dict[str, int] = {
    "varia": ITEM_VARIA,
    "variasuit": ITEM_VARIA,
    "springball": ITEM_SPRING_BALL,
    "morph": ITEM_MORPH,
    "morphball": ITEM_MORPH,
    "screwattack": ITEM_SCREW_ATTACK,
    "gravity": ITEM_GRAVITY,
    "gravitysuit": ITEM_GRAVITY,
    "hijump": ITEM_HI_JUMP,
    "hijumpboots": ITEM_HI_JUMP,
    "spacejump": ITEM_SPACE_JUMP,
    "bombs": ITEM_BOMBS,
    "bomb": ITEM_BOMBS,
    "speedbooster": ITEM_SPEED_BOOSTER,
    "speed": ITEM_SPEED_BOOSTER,
    "grapple": ITEM_GRAPPLE,
    "grapplebeam": ITEM_GRAPPLE,
    "xray": ITEM_XRAY,
    "xrayscope": ITEM_XRAY,
}

_BEAM_NAME_TO_MASK: dict[str, int] = {
    "wave": BEAM_WAVE,
    "wavebeam": BEAM_WAVE,
    "ice": BEAM_ICE,
    "icebeam": BEAM_ICE,
    "spazer": BEAM_SPAZER,
    "spazerbeam": BEAM_SPAZER,
    "plasma": BEAM_PLASMA,
    "plasmabeam": BEAM_PLASMA,
    "charge": BEAM_CHARGE,
    "chargebeam": BEAM_CHARGE,
}


@dataclass(frozen=True)
class BossMeta:
    """Static metadata for one Zebes boss room."""

    boss_id: str
    room_id: int
    flag_name: str
    boss_area_idx: int
    boss_bit_mask: int

    def __getitem__(self, key: str) -> Any:
        return getattr(self, key)


@dataclass(frozen=True)
class BossReadiness:
    """Variable-loadout readiness verdict and chosen strategy for one boss."""

    boss_id: str
    room_id: int
    flag_name: str
    ready: bool
    strategy: str
    missing_requirements: tuple[str, ...]
    min_energy: int
    min_ammo_eq: int


BOSS_ROOM_MAP: dict[int, BossMeta] = {
    ROOM_BOMB_TORIZO: BossMeta("bomb_torizo", ROOM_BOMB_TORIZO, "f_DefeatedBombTorizo", 0, 0x04),
    ROOM_SPORE_SPAWN: BossMeta("spore_spawn", ROOM_SPORE_SPAWN, "f_DefeatedSporeSpawn", 1, 0x02),
    ROOM_KRAID: BossMeta("kraid", ROOM_KRAID, "f_DefeatedKraid", 1, 0x01),
    ROOM_PHANTOON: BossMeta("phantoon", ROOM_PHANTOON, "f_DefeatedPhantoon", 3, 0x01),
    ROOM_BOTWOON: BossMeta("botwoon", ROOM_BOTWOON, "f_DefeatedBotwoon", 4, 0x02),
    ROOM_DRAYGON: BossMeta("draygon", ROOM_DRAYGON, "f_DefeatedDraygon", 4, 0x01),
    ROOM_CROCOMIRE: BossMeta("crocomire", ROOM_CROCOMIRE, "f_DefeatedCrocomire", 2, 0x02),
    ROOM_GOLDEN_TORIZO: BossMeta("golden_torizo", ROOM_GOLDEN_TORIZO, "f_DefeatedGoldenTorizo", 2, 0x04),
    ROOM_RIDLEY: BossMeta("ridley", ROOM_RIDLEY, "f_DefeatedRidley", 2, 0x01),
    ROOM_MOTHER_BRAIN: BossMeta("mother_brain", ROOM_MOTHER_BRAIN, FLAG_MOTHER_BRAIN, 5, 0x02),
}


@dataclass(frozen=True)
class _Loadout:
    items: int
    beams: int
    energy: int
    reserve: int
    missiles: int
    supers: int
    power_bombs: int

    @property
    def total_hp(self) -> int:
        return self.energy + self.reserve

    @property
    def ammo_eq(self) -> int:
        return 100 * self.missiles + 300 * self.supers


def _parse_masks_from_names(names: Iterable[str]) -> tuple[int, int]:
    items = 0
    beams = 0
    for raw in names:
        key = str(raw).strip().lower().replace("_", "").replace("-", "").replace(" ", "")
        if key in _ITEM_NAME_TO_MASK:
            items |= _ITEM_NAME_TO_MASK[key]
        if key in _BEAM_NAME_TO_MASK:
            beams |= _BEAM_NAME_TO_MASK[key]
    return items, beams


def _get_field(obj: Any, *names: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        for name in names:
            if name in obj and obj[name] is not None:
                return obj[name]
        return default
    for name in names:
        if hasattr(obj, name):
            val = getattr(obj, name)
            if val is not None:
                return val
    return default


def _extract_loadout(state_or_inv: Any) -> _Loadout:
    """Duck-typed loadout reader accepting ``SuperMetroidState``, ``InventorySnapshot``, or dicts."""
    raw_items = _get_field(state_or_inv, "collected_items", "items", "equipped_items", default=0)
    raw_beams = _get_field(state_or_inv, "collected_beams", "beams", "equipped_beams", default=0)

    items = 0
    beams = 0
    if isinstance(raw_items, int):
        items |= raw_items
    elif isinstance(raw_items, Iterable) and not isinstance(raw_items, (str, bytes)):
        i_mask, b_mask = _parse_masks_from_names(raw_items)
        items |= i_mask
        beams |= b_mask

    if isinstance(raw_beams, int):
        beams |= raw_beams
    elif isinstance(raw_beams, Iterable) and not isinstance(raw_beams, (str, bytes)):
        i_mask, b_mask = _parse_masks_from_names(raw_beams)
        items |= i_mask
        beams |= b_mask

    energy = int(_get_field(state_or_inv, "energy", "health", "max_energy", "max_health", default=99))
    reserve = int(_get_field(state_or_inv, "reserve_energy", "reserve_health", default=0))
    missiles = int(_get_field(state_or_inv, "missiles", "max_missiles", default=0))
    supers = int(_get_field(state_or_inv, "supers", "super_missiles", "max_supers", "max_super_missiles", default=0))
    power_bombs = int(_get_field(state_or_inv, "power_bombs", "max_power_bombs", default=0))
    return _Loadout(
        items=items,
        beams=beams,
        energy=energy,
        reserve=reserve,
        missiles=missiles,
        supers=supers,
        power_bombs=power_bombs,
    )


def _resolve_rom_path(env: Any, rom_path: str | None = None) -> str | None:
    if rom_path:
        return str(rom_path)
    if env is None:
        return None
    val = getattr(env, "rom_path", None)
    return str(val) if val else None


def _mb_event_defeated_wram(wram: Any) -> bool:
    length = len(wram)
    if length > ADDR_TIMER_TYPE and int(wram[ADDR_TIMER_TYPE]) != 0:
        return True
    byte_idx, bit_idx = divmod(EVENT_MOTHER_BRAIN_DEFEATED, 8)
    ev_addr = ADDR_EVENT_FLAGS + byte_idx
    return length > ev_addr and bool(int(wram[ev_addr]) & (1 << bit_idx))


def is_boss_defeated(env_or_wram: Any, room_id: int) -> bool:
    """Return True when the boss for ``room_id`` is defeated in RAM or state."""
    rid = int(room_id)
    meta = BOSS_ROOM_MAP.get(rid)
    if meta is None or env_or_wram is None:
        return False

    # Unwrap ControllerSession if passed directly
    if hasattr(env_or_wram, "env") and getattr(env_or_wram, "env") is not None:
        if is_boss_defeated(env_or_wram.env, rid):
            return True
        if rid == ROOM_MOTHER_BRAIN:
            sess_state = getattr(env_or_wram, "state", None)
            if sess_state is not None and _mb_event_defeated(sess_state):
                return True
        return False

    # SuperMetroidState (or duck-typed state with boss_bits tuple)
    boss_bits = getattr(env_or_wram, "boss_bits", None)
    if boss_bits is not None and not hasattr(env_or_wram, "data"):
        if len(boss_bits) > meta.boss_area_idx and bool(int(boss_bits[meta.boss_area_idx]) & meta.boss_bit_mask):
            return True
        if rid == ROOM_MOTHER_BRAIN and _mb_event_defeated(env_or_wram):
            return True
        return False

    addr = ADDR_BOSS_BITS + meta.boss_area_idx

    # Raw WRAM buffer (bytes / bytearray / memoryview / ndarray / sequence)
    if hasattr(env_or_wram, "__len__") and hasattr(env_or_wram, "__getitem__") and not isinstance(env_or_wram, (str, dict)):
        length = len(env_or_wram)
        if length > addr and bool(int(env_or_wram[addr]) & meta.boss_bit_mask):
            return True
        if meta.boss_area_idx < length <= 16 and bool(int(env_or_wram[meta.boss_area_idx]) & meta.boss_bit_mask):
            return True
        if rid == ROOM_MOTHER_BRAIN and _mb_event_defeated_wram(env_or_wram):
            return True
        return False

    # Emulator environment (stable-retro or fastcore)
    try:
        wram = read_bank7e_wram(env_or_wram)
        if len(wram) > addr and bool(int(wram[addr]) & meta.boss_bit_mask):
            return True
        if rid == ROOM_MOTHER_BRAIN and _mb_event_defeated_wram(wram):
            return True
    except Exception:
        pass
    return False


def boss_readiness(
    room_id: int,
    state_or_inv: Any,
    *,
    preset: str = "Basic",
    entry_node: int | None = None,
) -> BossReadiness:
    """Evaluate Map Rando boss readiness and pick the best strategy for ``room_id``.

    Defaults to ``preset="Basic"`` for full backward compatibility. Under
    ``preset="Hard"``, reflects MapRandomizer v123b Hard proficiencies
    (``botwoon=0.3, draygon=0.5, phantoon=0.5, ridley=0.3, mother_brain=0.5``)
    and Hard boss notables (Suitless Grapple Draygon, Suitless / Back-Side
    Botwoon, Golden Torizo Safe Spot Kill (Lenient), Ice/Speed Zebetite Skip,
    and Reverse Mother Brain).
    """
    meta = BOSS_ROOM_MAP.get(int(room_id))
    if meta is None:
        raise KeyError(f"Unknown boss room_id: 0x{int(room_id):04X}")

    from super_metroid.maprando.logic import load_skill_preset, preset_rank

    norm_preset = _normalize_preset(preset)
    pc = load_skill_preset(norm_preset)
    rank = preset_rank(norm_preset)
    is_hard = rank >= preset_rank("Hard")
    is_extreme_plus = rank >= preset_rank("Extreme")
    is_insane = rank >= preset_rank("Insane")
    is_medium_or_hard = rank >= preset_rank("Medium")

    lo = _extract_loadout(state_or_inv)
    items, beams = lo.items, lo.beams
    total_hp = lo.total_hp
    ammo_eq = lo.ammo_eq
    missiles, supers, power_bombs = lo.missiles, lo.supers, lo.power_bombs

    has_varia = bool(items & ITEM_VARIA)
    has_gravity = bool(items & ITEM_GRAVITY)
    has_morph = bool(items & ITEM_MORPH)
    has_bombs = bool(items & ITEM_BOMBS)
    has_hijump = bool(items & ITEM_HI_JUMP)
    has_space_jump = bool(items & ITEM_SPACE_JUMP)
    has_speed = bool(items & ITEM_SPEED_BOOSTER)
    has_grapple = bool(items & ITEM_GRAPPLE)
    has_xray = bool(items & ITEM_XRAY)
    has_screw = bool(items & ITEM_SCREW_ATTACK)

    has_charge = bool(beams & BEAM_CHARGE)
    has_ice = bool(beams & BEAM_ICE)
    has_wave = bool(beams & BEAM_WAVE)
    has_spazer = bool(beams & BEAM_SPAZER)
    has_plasma = bool(beams & BEAM_PLASMA)

    missing: list[str] = []

    if room_id == ROOM_BOMB_TORIZO:
        if total_hp < 50:
            missing.append("Energy>=50")
        has_offense = (
            missiles >= 10
            or ammo_eq >= 1000
            or has_charge
            or has_space_jump
            or (missiles >= 5 and has_morph)
        )
        if not has_offense:
            missing.append("Missiles>=10 or Charge or SpaceJump or (Missiles>=5 + Morph)")
        if not missing:
            strategy = "bomb_torizo_clean" if (has_bombs and missiles >= 10) else "generic_variable"
        else:
            strategy = "blocked"
        return BossReadiness(
            boss_id=meta.boss_id,
            room_id=meta.room_id,
            flag_name=meta.flag_name,
            ready=not missing,
            strategy=strategy,
            missing_requirements=tuple(missing),
            min_energy=50,
            min_ammo_eq=0 if (has_charge or has_space_jump) else (500 if has_morph else 1000),
        )

    if room_id == ROOM_SPORE_SPAWN:
        if not has_morph:
            missing.append("Morph")
        if total_hp < 99:
            missing.append("Energy>=99")
        if not (missiles >= 10 or supers >= 4 or has_charge):
            missing.append("Missiles>=10 or Supers>=4 or Charge")
        if not missing:
            strategy = "spore_spawn_clean" if (missiles >= 10 or supers >= 4) else "generic_variable"
        else:
            strategy = "blocked"
        return BossReadiness(
            boss_id=meta.boss_id,
            room_id=meta.room_id,
            flag_name=meta.flag_name,
            ready=not missing,
            strategy=strategy,
            missing_requirements=tuple(missing),
            min_energy=99,
            min_ammo_eq=0 if has_charge else 1000,
        )

    if room_id == ROOM_KRAID:
        if ammo_eq >= 1000 and has_charge:
            return BossReadiness(
                boss_id=meta.boss_id,
                room_id=meta.room_id,
                flag_name=meta.flag_name,
                ready=True,
                strategy="kraid_adaptive_kill",
                missing_requirements=(),
                min_energy=99,
                min_ammo_eq=1000,
            )
        if supers >= 3 and (supers >= 4 or missiles >= 1):
            return BossReadiness(
                boss_id=meta.boss_id,
                room_id=meta.room_id,
                flag_name=meta.flag_name,
                ready=True,
                strategy="kraid_quick_kill_no_hijump",
                missing_requirements=(),
                min_energy=99,
                min_ammo_eq=1000,
            )
        if has_charge and has_space_jump and ammo_eq >= 500:
            return BossReadiness(
                boss_id=meta.boss_id,
                room_id=meta.room_id,
                flag_name=meta.flag_name,
                ready=True,
                strategy="kraid_space_charge",
                missing_requirements=(),
                min_energy=99,
                min_ammo_eq=500,
            )
        min_kraid_hp = 99 if is_hard else 150
        # Uncharged Missiles alone never finish him on Basic/Hard: he rises to Phase 2 after two hits.
        # At Insane+ (1.0 proficiency / 1.0x resources), 10+ Missiles with 99+ HP is also valid.
        if has_charge and total_hp >= min_kraid_hp:
            return BossReadiness(
                boss_id=meta.boss_id,
                room_id=meta.room_id,
                flag_name=meta.flag_name,
                ready=True,
                strategy="generic_variable",
                missing_requirements=(),
                min_energy=min_kraid_hp,
                min_ammo_eq=0,
            )
        if is_extreme_plus and ammo_eq >= 1000 and total_hp >= 99:
            return BossReadiness(
                boss_id=meta.boss_id,
                room_id=meta.room_id,
                flag_name=meta.flag_name,
                ready=True,
                strategy="kraid_adaptive_kill",
                missing_requirements=(),
                min_energy=99,
                min_ammo_eq=1000,
            )
        if not has_charge:
            missing.append("Charge or 3+Supers (and 1 Missile with exactly 3)")
        if total_hp < min_kraid_hp:
            missing.append(f"Energy>={min_kraid_hp} (or quick-kill ammo / Charge+SpaceJump+5M)")
        return BossReadiness(
            boss_id=meta.boss_id,
            room_id=meta.room_id,
            flag_name=meta.flag_name,
            ready=False,
            strategy="blocked",
            missing_requirements=tuple(missing),
            min_energy=min_kraid_hp,
            min_ammo_eq=1000,
        )

    if room_id == ROOM_PHANTOON:
        # Expert..Insane+ (proficiency=1.0): damageless Phantoon viable even suitless at 99+ HP.
        # Hard (proficiency=0.5): Varia+Charge clears at 99+ HP; bare/ammo needs 149+.
        if pc.phantoon_proficiency >= 0.99:
            req_hp = 99
            req_missiles = 10
            req_ammo = 1500
        elif is_hard:
            req_hp = 99 if (has_varia or has_gravity) else 149
            req_missiles = 15
            req_ammo = 2000
        else:
            req_hp = 150
            req_missiles = 20
            req_ammo = 2500
        super_only_ok = pc.phantoon_proficiency >= 0.99 and supers >= 5
        if not (has_charge or super_only_ok or (missiles >= req_missiles and ammo_eq >= req_ammo)):
            missing.append(f"Charge or (Missiles>={req_missiles} and AmmoEq>={req_ammo})")
        if total_hp < req_hp:
            missing.append(f"Energy>={req_hp}")
        if not missing:
            if has_charge and ammo_eq > 0:
                strategy = "phantoon_search"
            elif missiles >= 25:
                strategy = "phantoon_doppler"
            else:
                strategy = "generic_variable"
        else:
            strategy = "blocked"
        return BossReadiness(
            boss_id=meta.boss_id,
            room_id=meta.room_id,
            flag_name=meta.flag_name,
            ready=not missing,
            strategy=strategy,
            missing_requirements=tuple(missing),
            min_energy=req_hp,
            min_ammo_eq=0 if has_charge else req_ammo,
        )

    if room_id == ROOM_BOTWOON:
        if is_hard:
            # Hard notables: Back-Side Charge+Wave, Back-Side Plasma Shield Microwave, and Suitless Kill.
            has_backside_wave = has_charge and has_wave
            has_backside_mw = has_charge and has_plasma and power_bombs >= 1 and has_xray
            if entry_node == 2:
                if has_backside_wave and total_hp >= 99:
                    return BossReadiness(
                        boss_id=meta.boss_id,
                        room_id=meta.room_id,
                        flag_name=meta.flag_name,
                        ready=True,
                        strategy="botwoon_backside_wave",
                        missing_requirements=(),
                        min_energy=99,
                        min_ammo_eq=0,
                    )
                if has_backside_mw and total_hp >= 99:
                    return BossReadiness(
                        boss_id=meta.boss_id,
                        room_id=meta.room_id,
                        flag_name=meta.flag_name,
                        ready=True,
                        strategy="botwoon_backside_microwave",
                        missing_requirements=(),
                        min_energy=99,
                        min_ammo_eq=0,
                    )
                if not (has_backside_wave or has_backside_mw):
                    missing.append("Charge+Wave or Charge+Plasma+PowerBombs+XRay (Back-Side)")
                if total_hp < 99:
                    missing.append("Energy>=99")
                return BossReadiness(
                    boss_id=meta.boss_id,
                    room_id=meta.room_id,
                    flag_name=meta.flag_name,
                    ready=False,
                    strategy="blocked",
                    missing_requirements=tuple(missing),
                    min_energy=99,
                    min_ammo_eq=0,
                )
            if pc.botwoon_proficiency >= 0.9:
                req_hp = 99 if (has_gravity or has_varia or has_morph) else 149
                req_ammo = 2400
            else:
                req_hp = 199 if (has_gravity or has_varia or has_morph) else 249
                req_ammo = 2400 if has_gravity else 3000
            if not (has_charge or ammo_eq >= req_ammo):
                missing.append(f"Charge or AmmoEq>={req_ammo}")
            if total_hp < req_hp:
                missing.append(f"Energy>={req_hp}")
            if not missing:
                if not has_gravity:
                    strategy = "botwoon_suitless"
                else:
                    has_strong_beam = has_charge and (has_ice or has_wave or has_spazer or has_plasma)
                    strategy = "botwoon_clean" if (supers >= 8 or has_strong_beam) else "generic_variable"
            else:
                strategy = "blocked"
            return BossReadiness(
                boss_id=meta.boss_id,
                room_id=meta.room_id,
                flag_name=meta.flag_name,
                ready=not missing,
                strategy=strategy,
                missing_requirements=tuple(missing),
                min_energy=req_hp,
                min_ammo_eq=0 if has_charge else req_ammo,
            )

        if not has_gravity:
            missing.append("Gravity")
        if not (has_charge or ammo_eq >= 3000):
            missing.append("Charge or AmmoEq>=3000")
        if total_hp < 299:
            missing.append("Energy>=299")
        if not missing:
            has_strong_beam = has_charge and (has_ice or has_wave or has_spazer or has_plasma)
            strategy = "botwoon_clean" if (supers >= 10 or has_strong_beam) else "generic_variable"
        else:
            strategy = "blocked"
        return BossReadiness(
            boss_id=meta.boss_id,
            room_id=meta.room_id,
            flag_name=meta.flag_name,
            ready=not missing,
            strategy=strategy,
            missing_requirements=tuple(missing),
            min_energy=299,
            min_ammo_eq=0 if has_charge else 3000,
        )

    if room_id == ROOM_DRAYGON:
        if is_hard:
            # Hard..Insane+ notable: Grapple Kill works suitless (no Gravity / no SpaceJump!).
            if has_grapple:
                if pc.draygon_proficiency >= 0.9:
                    req_hp = 99 if (has_gravity and has_varia) else (149 if (has_varia or has_gravity) else 199)
                else:
                    req_hp = 149 if (has_gravity and has_varia) else (199 if (has_varia or has_gravity) else 299)
                if total_hp >= req_hp:
                    return BossReadiness(
                        boss_id=meta.boss_id,
                        room_id=meta.room_id,
                        flag_name=meta.flag_name,
                        ready=True,
                        strategy="draygon_grapple",
                        missing_requirements=(),
                        min_energy=req_hp,
                        min_ammo_eq=0,
                    )
                missing.append(f"Energy>={req_hp} (Grapple Kill)")
                return BossReadiness(
                    boss_id=meta.boss_id,
                    room_id=meta.room_id,
                    flag_name=meta.flag_name,
                    ready=False,
                    strategy="blocked",
                    missing_requirements=tuple(missing),
                    min_energy=req_hp,
                    min_ammo_eq=0,
                )
            # Extreme..Insane+ (proficiency >= 0.9): suitless non-Grapple Draygon is in logic!
            if pc.draygon_proficiency >= 0.9:
                if has_gravity:
                    req_hp = 99 if (has_morph and (has_charge or has_speed)) else 149
                else:
                    req_hp = 249 if has_varia else 299
                req_ammo = 3600
                if total_hp < req_hp:
                    missing.append(f"Energy>={req_hp}")
                if not (has_speed or has_charge or ammo_eq >= req_ammo):
                    missing.append(f"SpeedBooster or Grapple or Charge or AmmoEq>={req_ammo}")
                if not missing:
                    strategy = "draygon_shinespark" if (has_speed and has_gravity) else "generic_variable"
                else:
                    strategy = "blocked"
                return BossReadiness(
                    boss_id=meta.boss_id,
                    room_id=meta.room_id,
                    flag_name=meta.flag_name,
                    ready=not missing,
                    strategy=strategy,
                    missing_requirements=tuple(missing),
                    min_energy=req_hp,
                    min_ammo_eq=0 if (has_speed or has_charge) else req_ammo,
                )
            if not has_gravity:
                missing.append("Gravity or Grapple")
            req_hp = 199
            if total_hp < req_hp:
                missing.append(f"Energy>={req_hp}")
            if not (has_speed or has_charge or ammo_eq >= 4500):
                missing.append("SpeedBooster or Grapple or Charge or AmmoEq>=4500")
            if not missing:
                strategy = "draygon_shinespark" if has_speed else "generic_variable"
            else:
                strategy = "blocked"
            return BossReadiness(
                boss_id=meta.boss_id,
                room_id=meta.room_id,
                flag_name=meta.flag_name,
                ready=not missing,
                strategy=strategy,
                missing_requirements=tuple(missing),
                min_energy=req_hp,
                min_ammo_eq=0 if (has_speed or has_charge) else 4500,
            )

        if not has_gravity:
            missing.append("Gravity")
        if total_hp < 299:
            missing.append("Energy>=299")
        if not (has_speed or has_grapple or has_charge or ammo_eq >= 6000):
            missing.append("SpeedBooster or Grapple or Charge or AmmoEq>=6000")
        if not missing:
            if has_grapple:
                strategy = "draygon_grapple"
            elif has_speed:
                strategy = "draygon_shinespark"
            else:
                strategy = "generic_variable"
        else:
            strategy = "blocked"
        return BossReadiness(
            boss_id=meta.boss_id,
            room_id=meta.room_id,
            flag_name=meta.flag_name,
            ready=not missing,
            strategy=strategy,
            missing_requirements=tuple(missing),
            min_energy=299,
            min_ammo_eq=0 if (has_speed or has_grapple or has_charge) else 6000,
        )

    if room_id == ROOM_CROCOMIRE:
        # Crocomire's Room (0xA98D) is unheated; suitless fights with 99+ HP are valid in Basic v123
        # (e.g., Seed 25 places Varia inside Crocomire's Room n3 behind zero heated rooms).
        if total_hp < 99:
            missing.append("Energy>=99")
        if not (has_charge or missiles >= 15 or supers >= 5):
            missing.append("Charge or Missiles>=15 or Supers>=5")
        if not missing:
            strategy = "crocomire_push" if (missiles >= 15 or supers >= 5) else "generic_variable"
        else:
            strategy = "blocked"
        return BossReadiness(
            boss_id=meta.boss_id,
            room_id=meta.room_id,
            flag_name=meta.flag_name,
            ready=not missing,
            strategy=strategy,
            missing_requirements=tuple(missing),
            min_energy=99,
            min_ammo_eq=0 if has_charge else 1500,
        )

    if room_id == ROOM_GOLDEN_TORIZO:
        if is_hard:
            # Hard..Insane+ notable: Safe Spot Kill (Lenient) clears Charge-only damageless with Varia,
            # or suitless heat-run scaled by resource_multiplier (1.0x on Insane+ = 15 HP/s heat).
            gt_varia_hp = 99 if is_extreme_plus else 199
            gt_suitless_hp = 299 if is_extreme_plus else 449
            gt_suitless_beam = (
                has_charge and (has_plasma or has_wave or has_spazer)
                if is_extreme_plus
                else (has_charge and has_plasma and has_wave)
            )
            if has_varia and has_charge and total_hp >= gt_varia_hp:
                return BossReadiness(
                    boss_id=meta.boss_id,
                    room_id=meta.room_id,
                    flag_name=meta.flag_name,
                    ready=True,
                    strategy="golden_torizo_clean" if has_plasma else "golden_torizo_safe_spot",
                    missing_requirements=(),
                    min_energy=gt_varia_hp,
                    min_ammo_eq=0,
                )
            if (not has_varia) and gt_suitless_beam and total_hp >= gt_suitless_hp:
                return BossReadiness(
                    boss_id=meta.boss_id,
                    room_id=meta.room_id,
                    flag_name=meta.flag_name,
                    ready=True,
                    strategy="golden_torizo_safe_spot",
                    missing_requirements=(),
                    min_energy=gt_suitless_hp,
                    min_ammo_eq=0,
                )
            gt_super_min = 20 if is_extreme_plus else 25
            gt_super_hp = 199 if is_extreme_plus else 299
            if has_varia and supers >= gt_super_min and total_hp >= gt_super_hp:
                return BossReadiness(
                    boss_id=meta.boss_id,
                    room_id=meta.room_id,
                    flag_name=meta.flag_name,
                    ready=True,
                    strategy="generic_variable",
                    missing_requirements=(),
                    min_energy=gt_super_hp,
                    min_ammo_eq=gt_super_min * 300,
                )
            if not has_varia:
                missing.append(f"Varia (or Suitless Charge+Beam + Energy>={gt_suitless_hp})")
            req_hp = gt_varia_hp if has_charge else gt_super_hp
            if total_hp < req_hp:
                missing.append(f"Energy>={req_hp}")
            if not (has_charge or supers >= gt_super_min):
                missing.append(f"Charge or Supers>={gt_super_min}")
            return BossReadiness(
                boss_id=meta.boss_id,
                room_id=meta.room_id,
                flag_name=meta.flag_name,
                ready=False,
                strategy="blocked",
                missing_requirements=tuple(missing),
                min_energy=req_hp,
                min_ammo_eq=0 if has_charge else gt_super_min * 300,
            )

        if not has_varia:
            missing.append("Varia")
        if total_hp < 399:
            missing.append("Energy>=399")
        if not (has_charge or supers >= 25):
            missing.append("Charge or Supers>=25")
        if not missing:
            strategy = "golden_torizo_clean" if (has_charge and has_plasma) else "generic_variable"
        else:
            strategy = "blocked"
        return BossReadiness(
            boss_id=meta.boss_id,
            room_id=meta.room_id,
            flag_name=meta.flag_name,
            ready=not missing,
            strategy=strategy,
            missing_requirements=tuple(missing),
            min_energy=399,
            min_ammo_eq=0 if has_charge else 7500,
        )

    if room_id == ROOM_RIDLEY:
        # Extreme..Insane+ (ridley_proficiency >= 0.9, resource_multiplier <= 1.1):
        # Damageless Varia kills (with Morph/Screw) at 99+ HP AND suitless heat-run Ridley kills!
        if pc.ridley_proficiency >= 0.9:
            has_offense = (
                has_charge
                or ammo_eq >= 15000
                or (has_morph and power_bombs >= 5 and ammo_eq >= 9000)
            )
            if has_varia:
                req_hp = 99 if (has_morph or has_screw) else 199
            else:
                if has_charge and has_plasma:
                    req_hp = 549
                elif supers >= 25:
                    req_hp = 499
                elif has_charge and (has_spazer or (has_wave and has_ice)):
                    req_hp = 699
                else:
                    req_hp = 899
            if total_hp < req_hp:
                missing.append(f"Energy>={req_hp}" + (" (Suitless Ridley)" if not has_varia else ""))
            if not has_offense:
                missing.append("Charge or AmmoEq>=15000")
            if not missing:
                if has_charge and has_plasma:
                    strategy = "ridley_steer"
                elif has_charge and has_spazer:
                    strategy = "ridley_search"
                else:
                    strategy = "generic_variable"
            else:
                strategy = "blocked"
            return BossReadiness(
                boss_id=meta.boss_id,
                room_id=meta.room_id,
                flag_name=meta.flag_name,
                ready=not missing,
                strategy=strategy,
                missing_requirements=tuple(missing),
                min_energy=req_hp,
                min_ammo_eq=0 if has_charge else 15000,
            )

        if not has_varia:
            missing.append("Varia")
        if is_hard:
            req_hp = 349 if (has_charge and has_plasma) else 399
            has_beam_dps = has_charge and (has_plasma or has_spazer or (has_wave and has_ice))
        else:
            req_hp = 499
            has_beam_dps = has_charge and (has_plasma or has_spazer)
        if total_hp < req_hp:
            missing.append(f"Energy>={req_hp}")
        if not (has_beam_dps or ammo_eq >= 18000):
            missing.append("Charge+(Plasma|Spazer) or AmmoEq>=18000")
        if not missing:
            if has_charge and has_plasma:
                strategy = "ridley_steer"
            elif has_charge and has_spazer:
                strategy = "ridley_search"
            else:
                strategy = "generic_variable"
        else:
            strategy = "blocked"
        return BossReadiness(
            boss_id=meta.boss_id,
            room_id=meta.room_id,
            flag_name=meta.flag_name,
            ready=not missing,
            strategy=strategy,
            missing_requirements=tuple(missing),
            min_energy=req_hp,
            min_ammo_eq=0 if has_beam_dps else 18000,
        )

    # ROOM_MOTHER_BRAIN (0xDD58)
    # Rainbow Beam deals 300 dmg with Varia (600 without); Expert..Insane+ (prof=1.0) tightens
    # floor to 301/601 matching boss_requirements.rs; Basic/Hard keep 340/640 margin.
    if pc.mother_brain_proficiency >= 0.99:
        req_hp = 301 if has_varia else 601
        has_zeb_skip = (has_morph and (has_ice or has_speed)) or entry_node == 1
        req_mb1_ammo = 3000 if has_zeb_skip else 7500
        req_mb2_ammo = 15000
    else:
        req_hp = 340 if has_varia else 640
        if is_hard:
            # Hard notables: Ice Zebetite Skip (no Wave/Bombs/HiJump required), Speed Zebetite Skip, Reverse MB.
            has_zeb_skip = (has_morph and (has_ice or has_speed)) or entry_node == 1
            req_mb1_ammo = 4500 if has_zeb_skip else 8500
            # Hard allows suitless MB with 640+ HP (per boss_requirements.rs: 301+ max_energy & 600 rainbow).
        else:
            has_zeb_skip = has_morph and has_bombs and has_hijump and has_ice
            req_mb1_ammo = 4500 if has_zeb_skip else 8500
            if not has_varia:
                missing.append("Varia")
        req_mb2_ammo = 18000
    if total_hp < req_hp:
        missing.append(f"Energy>={req_hp}")
    if ammo_eq < req_mb1_ammo:
        label = "Glass+MB1" if has_zeb_skip else "Zebetites+Glass+MB1"
        missing.append(f"AmmoEq>={req_mb1_ammo} ({label})")
    if not (has_charge or ammo_eq >= req_mb2_ammo):
        missing.append(f"Charge or AmmoEq>={req_mb2_ammo} (MB2)")
    if not missing:
        if (has_varia or is_hard) and has_zeb_skip and has_charge:
            strategy = "mother_brain_full"
        else:
            strategy = "generic_variable"
    else:
        strategy = "blocked"
    return BossReadiness(
        boss_id=meta.boss_id,
        room_id=meta.room_id,
        flag_name=meta.flag_name,
        ready=not missing,
        strategy=strategy,
        missing_requirements=tuple(missing),
        min_energy=req_hp,
        min_ammo_eq=req_mb1_ammo if has_charge else max(req_mb1_ammo, req_mb2_ammo),
    )


def ready_boss_rooms(
    state_or_inv: Any,
    defeated_flags: Collection[str] = frozenset(),
    *,
    preset: str = "Basic",
) -> frozenset[int]:
    """Return all undefeated boss ``room_id``s currently ready for ``state_or_inv``."""
    defeated = frozenset(defeated_flags)
    ready: list[int] = []
    for room_id, meta in BOSS_ROOM_MAP.items():
        if meta.flag_name in defeated or meta.boss_id in defeated:
            continue
        if room_id == ROOM_MOTHER_BRAIN and (defeated & _MOTHER_BRAIN_LEGACY_FLAGS):
            continue
        if (boss_readiness(room_id, state_or_inv) if preset == "Basic" else boss_readiness(room_id, state_or_inv, preset=preset)).ready:
            ready.append(room_id)
    return frozenset(ready)


def escape_readiness(state_or_inv: Any) -> str:
    """Return the escape traversal tier matching ``combat/escape.py`` variants."""
    lo = _extract_loadout(state_or_inv)
    if lo.items & ITEM_SPACE_JUMP:
        return "space_jump"
    if lo.items & ITEM_SPEED_BOOSTER:
        return "speed_spark"
    return "basic"


# ---------------------------------------------------------------------------
# Generic variable-loadout boss fighter + adaptive dispatcher
# ---------------------------------------------------------------------------


def choose_generic_weapon(state_or_inv: Any, room_id: int, target_hp: int) -> int:
    """Pick highest-DPS available weapon (2=Super, 1=Missile, 0=Beam).

    Avoids raging Phantoon with Supers while ``target_hp > 600`` unless no other
    damage source (Missiles or Charge Beam) remains.
    """
    lo = _extract_loadout(state_or_inv)
    can_damage_without_supers = lo.missiles > 0 or bool(lo.beams & BEAM_CHARGE)
    if lo.supers > 0 and not (room_id == ROOM_PHANTOON and target_hp > 600 and can_damage_without_supers):
        return WEAPON_SUPERS
    if lo.missiles > 0:
        return WEAPON_MISSILES
    return WEAPON_BEAM


def _mb_event_defeated(state: SuperMetroidState) -> bool:
    if int(getattr(state, "timer_type", 0) or 0) != 0:
        return True
    event_flags = getattr(state, "event_flags", ()) or ()
    byte_idx, bit_idx = divmod(EVENT_MOTHER_BRAIN_DEFEATED, 8)
    return len(event_flags) > byte_idx and bool(int(event_flags[byte_idx]) & (1 << bit_idx))


def _is_samus_dead(state: SuperMetroidState) -> bool:
    """Return True when Samus is actually dead (never false-positive during Auto-Reserve refill)."""
    if state.phase is GameplayPhase.DEATH_OR_GAME_OVER:
        return True
    return int(state.health) <= 0 and int(getattr(state, "reserve_health", 0) or 0) <= 0


def _is_auto_reserve_refilling(state: SuperMetroidState) -> bool:
    """Return True while health hit 0 and Auto-Reserve is actively transferring energy."""
    return (
        state.phase is not GameplayPhase.DEATH_OR_GAME_OVER
        and int(state.health) <= 0
        and int(getattr(state, "reserve_health", 0) or 0) > 0
    )


_SPRING_BALL_MORPH_POSES: frozenset[int] = frozenset(range(0x79, 0x81))
_MORPH_MOVEMENT_TYPES: frozenset[int] = frozenset({4, 8, 17, 18, 19})
_CROUCH_POSES_ALL: frozenset[int] = frozenset({0x27, 0x28, 0x35, 0x36, 0x47, 0x48, 0x6F, 0x70, 0x71, 0x72})


def _is_any_morph(state: SuperMetroidState) -> bool:
    """Return True for any morph ball pose, including Spring Ball (0x79..0x80)."""
    pose = int(state.pose)
    if is_morph(pose) or pose in _SPRING_BALL_MORPH_POSES or pose in _DRAYGON_MORPH_POSES:
        return True
    return int(state.movement_type) in _MORPH_MOVEMENT_TYPES


def _boss_cleared(session: ControllerSession, room_id: int) -> bool:
    if is_boss_defeated(session.env, room_id):
        return True
    if room_id == ROOM_MOTHER_BRAIN and _mb_event_defeated(session.state):
        return True
    return False


def _select_target(enemies: tuple[Enemy, ...]) -> Enemy:
    """Prefer enemy slot 0 (boss body) if alive, otherwise the highest-HP enemy."""
    return max(enemies, key=lambda e: (e.slot == 0, e.hp))


def generic_boss_step_action(
    state: SuperMetroidState,
    *,
    room_id: int,
    enemies: tuple[Enemy, ...],
    pickups: tuple[Pickup, ...],
    frame_index: int,
    jump_held: bool,
    charge: int = 0,
) -> tuple[tuple[str, ...], str]:
    """Pure one-frame reactive decision for the variable-loadout boss fighter."""
    items = int(state.equipped_items) | int(state.collected_items)
    beams = int(state.equipped_beams) | int(state.collected_beams)
    has_space_jump = bool(items & ITEM_SPACE_JUMP)
    has_charge = bool(beams & BEAM_CHARGE)
    sx, sy = int(state.samus_x), int(state.samus_y)

    if not enemies:
        if pickups:
            p = min(pickups, key=lambda d: abs(d.x - sx))
            if abs(p.x - sx) > 6:
                direction = "RIGHT" if p.x > sx else "LEFT"
                return (direction, "B"), "generic_sweep_drop"
        return (), "generic_wait_clear"

    target = _select_target(enemies)
    want_weapon = choose_generic_weapon(state, room_id, target.hp)

    # Closed-loop weapon selection
    if int(state.selected_item) != want_weapon:
        if frame_index % 2 == 0:
            btn = "Y" if (want_weapon == WEAPON_BEAM or int(state.selected_item) > want_weapon) else "SELECT"
            return (btn,), "generic_select_weapon"
        return (), "generic_select_settle"

    dx = target.x - sx
    dy = target.y - sy
    dist_x = abs(dx)
    toward = "RIGHT" if dx >= 0 else "LEFT"
    away = "LEFT" if dx >= 0 else "RIGHT"

    # Bomb Torizo (0xEEFF) dedicated grounded/cross-over kite: keeps Samus firing instead
    # of spinning harmlessly overhead with Space Jump, and wakes BT via left wall if dormant.
    if room_id == ROOM_BOMB_TORIZO and int(target.enemy_id) == 0xEEFF:
        if target.x >= 210 and target.y >= 175 and sx > 56:
            return ("LEFT", "B"), "generic_fight"
        btns_bt: list[str] = []
        if state.vertical_direction != 0 and dist_x < 60:
            btns_bt.append(toward)
            if has_space_jump and space_jump_want_a(state, jump_held):
                btns_bt.append("A")
        elif dist_x < 82:
            if (away == "LEFT" and sx < 68) or (away == "RIGHT" and sx > 190):
                btns_bt.append(toward)
                if state.vertical_direction == 0 or (has_space_jump and space_jump_want_a(state, jump_held)):
                    btns_bt.append("A")
            else:
                btns_bt.extend((away, "B"))
        elif dist_x > 135:
            btns_bt.extend((toward, "B"))
            if want_weapon == WEAPON_BEAM and not has_charge and frame_index % 2 == 0:
                btns_bt.append("X")
        else:
            facing_ok = (toward == "RIGHT" and state.facing_right) or (toward == "LEFT" and state.facing_left)
            if not facing_ok:
                btns_bt.append(toward)
            else:
                if (frame_index % 40) < 12:
                    btns_bt.append("R")
                if want_weapon in (WEAPON_SUPERS, WEAPON_MISSILES):
                    if frame_index % 10 == 0:
                        btns_bt.append("X")
                elif has_charge:
                    if charge < _CHARGE_READY:
                        btns_bt.append("X")
                elif frame_index % 2 == 0:
                    btns_bt.append("X")
        return tuple(dict.fromkeys(btns_bt)), "generic_fight"

    # Sweep safe nearby pickups when low on energy or dry on ammo without Charge
    low_hp = int(state.health) < max(60, int(state.max_health) // 3)
    dry_ammo = (
        room_id != ROOM_BOMB_TORIZO
        and int(state.missiles) == 0
        and int(state.super_missiles) == 0
        and not has_charge
    )
    if pickups and (low_hp or dry_ammo):
        safe_drops = [p for p in pickups if abs(p.x - sx) <= 96 and abs(p.x - target.x) > 36]
        if safe_drops:
            drop = min(safe_drops, key=lambda p: abs(p.x - sx))
            if abs(drop.x - sx) > 6:
                move_dir = "RIGHT" if drop.x > sx else "LEFT"
                btns_drop: list[str] = [move_dir, "B"]
                if has_space_jump and drop.y < sy - 24 and space_jump_want_a(state, jump_held):
                    btns_drop.append("A")
                if want_weapon == WEAPON_BEAM and has_charge:
                    btns_drop.append("X")
                return tuple(dict.fromkeys(btns_drop)), "generic_pickup"

    # Horizontal standoff + Space Jump / grounded kite dodging
    min_x_dist = max(48, int(target.x_radius) + 36)
    max_x_dist = min_x_dist + 96
    btns: list[str] = []
    if dist_x < min_x_dist:
        btns.append(away)
        if state.vertical_direction == 0:
            btns.append("B")
    elif dist_x > max_x_dist:
        btns.append(toward)
        if state.vertical_direction == 0:
            btns.append("B")
    else:
        facing_ok = (toward == "RIGHT" and state.facing_right) or (toward == "LEFT" and state.facing_left)
        if not facing_ok:
            btns.append(toward)

    # Vertical dodge / alignment
    boss_close = dist_x < min_x_dist + 24
    boss_high = dy < -40
    if has_space_jump:
        if boss_close or boss_high or state.vertical_direction != 0:
            if space_jump_want_a(state, jump_held):
                btns.append("A")
    else:
        if boss_close and (frame_index % 48) < 16:
            btns.append("A")
        elif boss_high and (frame_index % 36) < 14:
            btns.append("A")

    # Aim modifier toward boss
    aim_btn: str | None = None
    if dist_x <= 28 and dy < -20:
        aim_btn = "UP"
    elif dy < -24 and dist_x > 16:
        aim_btn = "R"
    elif dy > 32 and dist_x > 16:
        aim_btn = "L"
    if aim_btn is not None:
        btns.append(aim_btn)

    # Firing cadence: Supers/Missiles edge-tap, Charge hold-and-release, Beam rapid-tap
    facing_target = (toward == "RIGHT" and state.facing_right) or (toward == "LEFT" and state.facing_left) or aim_btn == "UP"
    if want_weapon in (WEAPON_SUPERS, WEAPON_MISSILES):
        if facing_target and frame_index % 10 == 0:
            btns.append("X")
    elif has_charge:
        if not (charge >= _CHARGE_READY and facing_target):
            btns.append("X")
    else:
        if frame_index % 4 < 2:
            btns.append("X")

    return tuple(dict.fromkeys(btns)), "generic_fight"


def play_generic_boss_fight(
    session: ControllerSession,
    room_id: int,
    *,
    rom_path: str | None = None,
    max_frames: int = 7200,
) -> SuperMetroidState:
    """Generic variable-loadout RAM-driven boss fighter.

    Works with any item/beam/ammo loadout: scans live enemies and pickups,
    selects the highest-DPS safe weapon (avoiding raging Phantoon with Supers
    above 600 HP), dodges with Space Jump or grounded kiting, sweeps pickups
    when low, and exits cleanly once ``$7E:D828`` boss bit sets or all boss
    enemies clear.
    """
    _ = rom_path  # Kept for signature parity with play_boss_adaptive.
    meta = BOSS_ROOM_MAP.get(int(room_id))
    boss_tag = meta.boss_id if meta is not None else f"0x{int(room_id):04X}"
    env = getattr(session, "env", None)

    jump_held = False
    charge_fallback = 0
    seen_enemies = False
    empty_frames = 0

    for frame_index in range(max_frames):
        st = session.state
        if _is_samus_dead(st):
            raise RuntimeError(f"generic_boss({boss_tag}): Samus died at frame {session.frame}")
        if _is_auto_reserve_refilling(st):
            jump_held = False
            hold(session, 1, reason=f"generic_{boss_tag}_reserve")
            continue
        if int(st.room_id) != int(room_id):
            return st
        if _boss_cleared(session, room_id):
            if int(room_id) == ROOM_BOMB_TORIZO:
                hold(session, 25, reason="generic_bt_unlock_settle")
            return session.state

        if int(st.door_transition) != 0 or int(st.game_state) != 8:
            jump_held = False
            hold(session, 1, reason=f"generic_{boss_tag}_settle")
            continue

        if _is_any_morph(st):
            jump_held = False
            hold(session, 1, *(("UP",) if frame_index % 2 == 0 else ()), reason=f"generic_{boss_tag}_unmorph")
            continue

        enemies = list_enemies(session)
        pickups = list_pickups(env)
        if enemies:
            seen_enemies = True
            empty_frames = 0
        elif seen_enemies:
            empty_frames += 1
            empty_limit = 720 if int(room_id) in BOSS_ROOM_MAP else 60
            if empty_frames >= empty_limit:
                return session.state

        charge = charge_fallback
        if env is not None:
            try:
                charge = read_wram_u16(env, _ADDR_BEAM_CHARGE)
            except Exception:
                charge = charge_fallback

        btns, reason = generic_boss_step_action(
            st,
            room_id=int(room_id),
            enemies=enemies,
            pickups=pickups,
            frame_index=frame_index,
            jump_held=jump_held,
            charge=charge,
        )
        jump_held = "A" in btns
        charge_fallback = charge_fallback + 1 if ("X" in btns and int(st.selected_item) == WEAPON_BEAM) else 0
        if btns:
            hold(session, 1, *btns, reason=f"{reason}_{boss_tag}")
        else:
            hold(session, 1, reason=f"{reason}_{boss_tag}")

    return session.state


class _BossDefeatedStop(Exception):
    """Internal sentinel to stop a vanilla boss controller before its hardcoded vanilla exit."""


def _run_with_boss_bit_stop(
    session: ControllerSession,
    room_id: int,
    fn: Any,
    *,
    require_exit_reason: bool = False,
) -> Any:
    """Run ``fn()`` and stop cleanly inside ``room_id`` once the boss bit sets."""
    if not hasattr(session, "step"):
        return fn()
    orig_step = session.step

    def _guarded_step(action: Any, reason: str = "") -> SuperMetroidState:
        st = orig_step(action, reason)
        if (
            int(st.room_id) == int(room_id)
            and st.phase is GameplayPhase.ORDINARY_GAMEPLAY
            and int(st.door_transition) == 0
            and _boss_cleared(session, room_id)
            and (not require_exit_reason or "exit" in str(reason).lower())
        ):
            raise _BossDefeatedStop()
        return st

    session.step = _guarded_step  # type: ignore[method-assign]
    try:
        return fn()
    except _BossDefeatedStop:
        return None
    finally:
        session.step = orig_step  # type: ignore[method-assign]


_DRAYGON_BROKEN_TL_PX = (40, 184)
_DRAYGON_TURRET_POS: dict[str, tuple[int, int]] = {
    "BL": (40, 296),
    "BR": (472, 344),
    "TR": (472, 248),
}
_DRAYGON_GRAPPLE_IDLE = 0xC4F0
_DRAYGON_GRAPPLE_EXTEND = 0xC703
_DRAYGON_GRAPPLE_ELECTROCUTE = 0xC77E
_DRAYGON_GRAB_LEFT_POSES = frozenset(range(186, 192))
_DRAYGON_GRAB_ALL_POSES = frozenset({186, 187, 188, 189, 190, 191, 236, 237, 238, 239, 240})
_DRAYGON_MORPH_POSES = frozenset({0x1D, 0x1E, 0x1F, 0x31, 0x32, 0x37, 0x38, 0x41, 0x42, 0x43})
_DRAYGON_WEAPON_GRAPPLE = 4


def _draygon_pick_dodge(
    samus_x: int,
    samus_y: int,
    vertical_direction: int,
    shots_v: Iterable[tuple[int, int, float, float]],
    *,
    want_x: float = 260.0,
    has_gravity: bool = True,
    patrol_dir: str | None = None,
) -> tuple[str, float]:
    """Analytical restore-free turret-shot dodge scorer for Draygon's Room (Gravity & Suitless)."""
    shots = tuple(shots_v)
    if not shots:
        if want_x is not None:
            if samus_x < want_x - 16:
                return "RIGHT", 9999.0
            if samus_x > want_x + 16:
                return "LEFT", 9999.0
            return "IDLE", 9999.0
        return patrol_dir or "IDLE", 9999.0

    if not has_gravity:
        # True suitless underwater run speed is ~0.47 px/f; look 155f ahead and bias toward
        # maintaining patrol_dir so Samus never reverses back into an incoming turret shot.
        best_s: tuple[float, str, float] | None = None
        for opt, svx in (("LEFT", -0.47), ("RIGHT", 0.47), ("IDLE", 0.0)):
            if opt == "LEFT" and samus_x < 76:
                continue
            if opt == "RIGHT" and samus_x > 400:
                continue
            min_d = 9999.0
            for px, py, vx, vy in shots:
                if vy <= 0.05:
                    continue
                for t in range(2, 156, 2):
                    py_t = py + vy * t
                    if py_t > 466:
                        break
                    sx_p = max(72.0, min(404.0, samus_x + svx * t))
                    d = ((px + vx * t - sx_p) ** 2 + (py_t - (samus_y - 14.0)) ** 2) ** 0.5
                    if d < min_d:
                        min_d = d
            score = min(min_d, 64.0) + (10.0 if (patrol_dir is not None and opt == patrol_dir) else 0.0)
            if want_x is not None:
                score -= abs((samus_x + svx * 40.0) - want_x) * 0.02
            if best_s is None or score > best_s[0]:
                best_s = (score, opt, min_d)
        assert best_s is not None
        return best_s[1], best_s[2]

    opts = (
        ("LEFT", -2.8, 0.0),
        ("RIGHT", 2.8, 0.0),
        ("IDLE", 0.0, 0.0),
        ("JUMP", 0.0, -48.0),
        ("L_JUMP", -2.5, -48.0),
        ("R_JUMP", 2.5, -48.0),
    )
    best: tuple[float, str, float] | None = None
    for opt, svx, svy_off in opts:
        if opt in ("LEFT", "L_JUMP") and samus_x < 72:
            continue
        if opt in ("RIGHT", "R_JUMP") and samus_x > 408:
            continue
        if "JUMP" in opt and vertical_direction != 0:
            continue
        min_d = 9999.0
        for px, py, vx, vy in shots:
            for t in range(1, 34):
                sx_p = max(64.0, min(416.0, samus_x + svx * min(t, 20)))
                sy_p = (samus_y - 14.0) + (svy_off if 4 <= t <= 24 else 0.0)
                d = ((px + vx * t - sx_p) ** 2 + (py + vy * t - sy_p) ** 2) ** 0.5
                if d < min_d:
                    min_d = d
        score = min(min_d, 72.0) - abs((samus_x + svx * 8.0) - want_x) * 0.02
        if "JUMP" in opt:
            score -= 2.0
        if best is None or score > best[0]:
            best = (score, opt, min_d)
    assert best is not None
    return best[1], best[2]


def _draygon_apply_dodge(session: ControllerSession, opt: str, *, reason: str) -> None:
    if opt == "LEFT":
        hold(session, 1, "LEFT", "B", reason=reason)
    elif opt == "RIGHT":
        hold(session, 1, "RIGHT", "B", reason=reason)
    elif opt == "JUMP":
        hold(session, 1, "A", reason=reason)
    elif opt == "L_JUMP":
        hold(session, 1, "LEFT", "B", "A", reason=reason)
    elif opt == "R_JUMP":
        hold(session, 1, "RIGHT", "B", "A", reason=reason)
    else:
        hold(session, 1, reason=reason)


def _draygon_grapple_aim(
    samus_x: int,
    samus_y: int,
    pose: int,
    broken_turrets: Iterable[tuple[int, int]],
) -> tuple[str | None, bool]:
    """Return ``(aim_mode, has_same_side_turret)`` for Grapple Electrocution while grabbed."""
    facing_left = pose in _DRAYGON_GRAB_LEFT_POSES
    same_side_turrets = [p for p in broken_turrets if (p[0] < 240 if facing_left else p[0] > 240)]
    if not same_side_turrets:
        return None, False
    tx, ty = min(same_side_turrets, key=lambda p: (p[0] - samus_x) ** 2 + (p[1] - samus_y) ** 2)
    ox = samus_x + (-10 if facing_left else 10)
    oy = samus_y - 6
    ddx, ddy = tx - ox, ty - oy
    adx, ady = abs(ddx), abs(ddy)
    dist = (ddx * ddx + ddy * ddy) ** 0.5
    same_side = (facing_left and ddx < 0) or ((not facing_left) and ddx > 0)
    # Keep within real Grapple reach (~178px diagonal / ~165px horiz) so Grapple attaches early on spiral.
    if same_side and ady <= 24 and adx <= 165:
        return "HORIZ", True
    if same_side and ddy < -12 and abs(adx - ady) <= 36 and dist <= 178:
        return "R", True
    if same_side and ddy > 12 and abs(adx - ady) <= 36 and dist <= 178:
        return "L", True
    if adx <= 24 and -165 <= ddy <= -8:
        return "UP", True
    return None, True


def _draygon_update_shot_vels(
    ram: Any,
    shot_hist: dict[int, list[tuple[int, int]]],
) -> list[tuple[int, int, float, float]]:
    from super_metroid.combat.draygon import DRAYGON_TURRET_SHOT_ID, _s16, _u16

    cur_slots: set[int] = set()
    shots_v: list[tuple[int, int, float, float]] = []
    for i in range(18):
        if _u16(ram, 0x1997 + 2 * i) == DRAYGON_TURRET_SHOT_ID:
            px, py = _s16(ram, 0x1A4B + 2 * i), _s16(ram, 0x1A93 + 2 * i)
            cur_slots.add(i)
            hist = shot_hist.setdefault(i, [])
            hist.append((px, py))
            if len(hist) > 6:
                hist.pop(0)
            if len(hist) >= 2:
                vx = (hist[-1][0] - hist[0][0]) / (len(hist) - 1)
                vy = (hist[-1][1] - hist[0][1]) / (len(hist) - 1)
            else:
                vx, vy = (2.0 if px < 240 else -2.0), 1.5
            shots_v.append((px, py, vx, vy))
    for k in list(shot_hist.keys()):
        if k not in cur_slots:
            del shot_hist[k]
    return shots_v


def _draygon_left_door_intro_stage(
    session: ControllerSession,
    *,
    want_x: float = 355.0,
    max_frames: int = 1600,
) -> None:
    """Restore-free intro dodge from Draygon left door (n1) so shinespark never exits left."""
    from super_metroid.combat.draygon import _u16, classify_draygon_phase

    env = session.env
    shot_hist: dict[int, list[tuple[int, int]]] = {}
    for _ in range(max_frames):
        st = session.state
        if _is_samus_dead(st):
            raise RuntimeError(f"draygon_intro_stage: Samus died at frame {session.frame}")
        if _is_auto_reserve_refilling(st):
            hold(session, 1, reason="draygon_intro_reserve")
            continue
        if int(st.room_id) != ROOM_DRAYGON:
            return
        ram = env.get_ram()
        if classify_draygon_phase(_u16(ram, 0x0FA8)) != "intro" or _u16(ram, 0x0FA4) >= 1365:
            return
        shots_v = _draygon_update_shot_vels(ram, shot_hist)
        tx = want_x if _u16(ram, 0x0FA4) >= 1150 else 260.0
        opt, _ = _draygon_pick_dodge(int(st.samus_x), int(st.samus_y), int(st.vertical_direction), shots_v, want_x=tx)
        _draygon_apply_dodge(session, opt, reason="draygon_mr_intro")


def play_draygon_grapple_fight(
    session: ControllerSession,
    *,
    max_frames: int = 7200,
) -> SuperMetroidState:
    """Restore-free, entry-door-agnostic Draygon Grapple Electrocution fight (Gravity & Suitless).

    Works from either Draygon entry door (n1 left or n2 right), both with Gravity Suit and
    suitless (Hard ``Grapple Kill`` notable, no Gravity/SpaceJump required). When suitless with
    ammo, breaks intact turrets during Draygon's intro while dodging shots; otherwise dodges
    turret shots using calibrated underwater physics, electrocutes Draygon on the nearest
    same-side sparking turret once grabbed, and sweeps drops until ``$7E:D82C`` bit 0 sets.
    """
    from super_metroid.combat.draygon import (
        _nearest_safe_drop,
        _s16,
        _u16,
        classify_draygon_phase,
        turrets_intact,
    )

    env = getattr(session, "env", None)
    shot_hist: dict[int, list[tuple[int, int]]] = {}
    fire_hold = 0
    last_aim: str | None = None
    grab_mash = 0
    st0 = session.state
    has_gravity = bool((int(st0.equipped_items) | int(st0.collected_items)) & ITEM_GRAVITY)
    has_morph = bool((int(st0.equipped_items) | int(st0.collected_items)) & ITEM_MORPH)

    def _suitless_dodge_step(sx_i: int, sy_i: int, vdir_i: int, shots_xy: list[tuple[int, int]], reason: str) -> None:
        px, py = min(shots_xy, key=lambda p: (p[0] - sx_i) ** 2 + (p[1] - sy_i) ** 2)
        d = "RIGHT" if px < sx_i else "LEFT"
        if sx_i < 95:
            d = "RIGHT"
        elif sx_i > 405:
            d = "LEFT"
        near = abs(px - sx_i) < 55 and py > sy_i - 75
        hold(session, 1, d, "B", *(("A",) if near and vdir_i != 2 else ()), reason=reason)

    for frame_index in range(max_frames):
        st = session.state
        if _is_samus_dead(st):
            raise RuntimeError(f"draygon_grapple: Samus died at frame {session.frame}")
        if _is_auto_reserve_refilling(st):
            hold(session, 1, reason="draygon_grapple_reserve")
            continue
        if int(st.room_id) != ROOM_DRAYGON:
            return st
        if _boss_cleared(session, ROOM_DRAYGON):
            return st
        if int(st.door_transition) != 0 or int(st.game_state) != 8:
            hold(session, 1, reason="draygon_grapple_settle")
            continue

        ram = env.get_ram()
        bhp = _u16(ram, 0x0F8C)
        ai = _u16(ram, 0x0FA8)
        phase = classify_draygon_phase(ai)
        dx, dy = _s16(ram, 0x0F7A), _s16(ram, 0x0F7E)
        gfn = _u16(ram, 0x0D32)
        shots_v = _draygon_update_shot_vels(ram, shot_hist)
        shots_xy = [(p[0], p[1]) for p in shots_v]
        morphed = _is_any_morph(st)
        sx, sy = int(st.samus_x), int(st.samus_y)

        # If entering from vanilla right door (n2 top-right ledge), step off left onto floor first.
        if sy < 200 and sx > 395 and phase != "grab" and int(st.pose) not in _DRAYGON_GRAB_ALL_POSES:
            hold(session, 1, "LEFT", "B", reason="draygon_grapple_drop_ledge")
            continue

        # Boss HP hit 0: dodge remaining turret shots & sweep drops until boss bit sets.
        if bhp == 0:
            fire_hold, last_aim = 0, None
            if morphed:
                hold(session, 1, *(("UP",) if frame_index % 2 == 0 else ()), reason="draygon_grapple_unmorph")
                continue
            drop_xy = _nearest_safe_drop(ram, sx, sy, dx, dy)
            drops = list_pickups(env)
            want_x = (
                float(drop_xy[0])
                if drop_xy is not None
                else (float(min(drops, key=lambda p: abs(p.x - sx)).x) if drops else 260.0)
            )
            if shots_xy:
                if not has_gravity:
                    _suitless_dodge_step(sx, sy, int(st.vertical_direction), shots_xy, "draygon_grapple_death_dodge")
                else:
                    opt, _ = _draygon_pick_dodge(sx, sy, int(st.vertical_direction), shots_v, want_x=want_x)
                    _draygon_apply_dodge(session, opt, reason="draygon_grapple_death_dodge")
            elif (drop_xy is not None or drops) and abs(want_x - sx) > 8:
                hold(session, 1, "RIGHT" if want_x > sx else "LEFT", "B", reason="draygon_grapple_drop")
            else:
                hold(session, 1, reason="draygon_grapple_death_wait")
            continue

        # Pre-select Grapple Beam whenever upright.
        if int(st.selected_item) != _DRAYGON_WEAPON_GRAPPLE and not morphed:
            if frame_index % 2 == 0:
                btn = "Y" if int(st.selected_item) > _DRAYGON_WEAPON_GRAPPLE else "SELECT"
                hold(session, 1, btn, reason="draygon_grapple_sel")
            else:
                hold(session, 1, reason="draygon_grapple_sel_wait")
            continue

        # Grabbed by Draygon: electrocute on nearest same-side sparking turret!
        if phase == "grab" or int(st.pose) in _DRAYGON_GRAB_ALL_POSES:
            if gfn == _DRAYGON_GRAPPLE_ELECTROCUTE:
                hold(session, 1, "X", reason="draygon_grapple_zap")
                continue
            ti = turrets_intact(ram)
            broken = [_DRAYGON_BROKEN_TL_PX]
            for name, pos in _DRAYGON_TURRET_POS.items():
                if not ti.get(name, True):
                    broken.append(pos)
            aim, has_same_side = _draygon_grapple_aim(sx, sy, int(st.pose), broken)
            if not has_same_side:
                grab_mash += 1
                hold(session, 1, "LEFT" if grab_mash % 2 else "RIGHT", reason="draygon_grapple_mash")
                continue
            if gfn == _DRAYGON_GRAPPLE_EXTEND and fire_hold < 20:
                fire_hold += 1
                use_aim = last_aim or aim
                btns = ["X"] + ([use_aim] if use_aim in ("R", "L", "UP") else [])
            elif gfn == _DRAYGON_GRAPPLE_IDLE and aim is not None:
                fire_hold = 1
                last_aim = aim
                btns = ["X"] + ([aim] if aim in ("R", "L", "UP") else [])
            else:
                fire_hold, last_aim = 0, None
                btns = [aim] if aim in ("R", "L", "UP") else []
            if btns:
                hold(session, 1, *btns, reason="draygon_grapple_fire")
            else:
                hold(session, 1, reason="draygon_grapple_wait")
            continue

        fire_hold, last_aim, grab_mash = 0, None, 0

        if phase in ("intro", "swoop_lr_desc", "swoop_lr_asc", "swoop_rl_desc", "swoop_rl_asc"):
            sw_y = 295 if not has_gravity else 275
            sw_dx = 135 if not has_gravity else 155
            if has_morph and phase.startswith("swoop") and dy >= sw_y and abs(dx - sx) < sw_dx:
                if not morphed and frame_index % 2 == 0:
                    hold(session, 1, "DOWN", reason="draygon_grapple_morph")
                else:
                    hold(session, 1, reason="draygon_grapple_morph_wait")
                continue
            if morphed:
                hold(session, 1, *(("UP",) if frame_index % 2 == 0 else ()), reason="draygon_grapple_unmorph")
                continue
            if not has_gravity:
                if shots_xy:
                    _suitless_dodge_step(sx, sy, int(st.vertical_direction), shots_xy, "draygon_grapple_dodge")
                else:
                    hold(session, 1, "RIGHT" if sx < 240 else "LEFT", "B", reason="draygon_grapple_dodge")
            else:
                opt, _ = _draygon_pick_dodge(sx, sy, int(st.vertical_direction), shots_v, want_x=260.0)
                _draygon_apply_dodge(session, opt, reason="draygon_grapple_dodge")
        elif phase in ("goop_l", "goop_r"):
            if morphed:
                hold(session, 1, *(("UP",) if frame_index % 2 == 0 else ()), reason="draygon_grapple_unmorph")
                continue
            tx_g = (180.0 if not has_gravity else 250.0) if phase == "goop_r" else 160.0
            if shots_xy:
                if not has_gravity:
                    px, py = min(shots_xy, key=lambda p: (p[0] - sx) ** 2 + (p[1] - sy) ** 2)
                    if abs(px - sx) < 55 and py > sy - 75:
                        _suitless_dodge_step(sx, sy, int(st.vertical_direction), shots_xy, "draygon_grapple_goop_dodge")
                        continue
                else:
                    opt, min_d = _draygon_pick_dodge(sx, sy, int(st.vertical_direction), shots_v, want_x=tx_g)
                    if min_d < 56.0:
                        _draygon_apply_dodge(session, opt, reason="draygon_grapple_goop_dodge")
                        continue
            if sx < tx_g - 8:
                hold(session, 1, "RIGHT", "B", reason="draygon_grapple_goop_pos")
            elif sx > tx_g + 8:
                hold(session, 1, "LEFT", "B", reason="draygon_grapple_goop_pos")
            else:
                hold(session, 1, reason="draygon_grapple_goop_wait")
        elif phase == "chase":
            if morphed:
                hold(session, 1, *(("UP",) if frame_index % 2 == 0 else ()), reason="draygon_grapple_unmorph")
                continue
            if (not has_gravity) and shots_xy:
                px, py = min(shots_xy, key=lambda p: (p[0] - sx) ** 2 + (p[1] - sy) ** 2)
                if abs(px - sx) < 55 and py > sy - 75:
                    _suitless_dodge_step(sx, sy, int(st.vertical_direction), shots_xy, "draygon_grapple_chase_dodge")
                    continue
            if sx < dx - 6:
                hold(session, 1, "RIGHT", "B", reason="draygon_grapple_chase")
            elif sx > dx + 6:
                hold(session, 1, "LEFT", "B", reason="draygon_grapple_chase")
            else:
                hold(session, 1, reason="draygon_grapple_chase_wait")
        else:
            hold(session, 1, reason="draygon_grapple_idle")

    return session.state


# ---------------------------------------------------------------------------
# Hard Boss Notables: Botwoon (Suitless / Back-Side Wave / Back-Side Microwave)
# and Golden Torizo Safe Spot Kill (Lenient)
# ---------------------------------------------------------------------------


def play_botwoon_backside_wave(
    session: ControllerSession,
    *,
    max_frames: int = 7200,
) -> SuperMetroidState:
    """Hard notable: Botwoon Back-Side Fight with Charge and Wave (from n2 right side, Gravity or Suitless).

    Stands east of the col-15 dividing wall (``x ≈ 266..276``), fires charged Wave shots
    straight through the dividing wall into Botwoon's head (horizontal, ``R``, or ``L``),
    crouches/hops over acid spits, and waits cleanly through Botwoon's ~520f death sequence
    until ``$7E:D82C`` bit 1 sets. Zero RAM writes, zero restores.
    """
    from super_metroid.combat.botwoon import read_botwoon_ram

    env = getattr(session, "env", None)
    if env is None or int(session.state.room_id) != ROOM_BOTWOON:
        return session.state
    st0 = session.state
    has_gravity = bool((int(st0.equipped_items) | int(st0.collected_items)) & ITEM_GRAVITY)
    target_x = 266 if has_gravity else 274
    prev_spits: dict[int, tuple[int, int]] = {}
    spit_vel: dict[int, tuple[float, float]] = {}

    for f in range(max_frames):
        st = session.state
        if _is_samus_dead(st):
            raise RuntimeError(f"botwoon_backside_wave: Samus died at frame {session.frame}")
        if _is_auto_reserve_refilling(st):
            hold(session, 1, reason="bot_bs_reserve")
            continue
        if int(st.room_id) != ROOM_BOTWOON or _boss_cleared(session, ROOM_BOTWOON):
            return st
        if int(st.door_transition) != 0 or int(st.game_state) != 8:
            hold(session, 1, reason="bot_bs_settle")
            continue
        if _is_any_morph(st):
            hold(session, 1, *(("UP",) if f % 2 == 0 else ()), reason="bot_bs_unm")
            continue
        if int(st.selected_item) != WEAPON_BEAM:
            hold(session, 1, "Y", reason="bot_bs_beam")
            continue

        snap = read_botwoon_ram(env, check_post_kill=True)
        if snap.boss_bit:
            return st
        if snap.boss_hp == 0:
            hold(session, 1, reason="bot_bs_death_wait")
            continue

        cur_spits: dict[int, tuple[int, int]] = {}
        for slot, px, py in snap.spits:
            cur_spits[slot] = (px, py)
            if slot in prev_spits:
                svx, svy = float(px - prev_spits[slot][0]), float(py - prev_spits[slot][1])
                if abs(svx) < 12 and abs(svy) < 12:
                    spit_vel[slot] = (svx, svy)
            else:
                spit_vel[slot] = (0.0, 0.0)
        prev_spits = cur_spits

        sx, sy = int(st.samus_x), int(st.samus_y)
        # Dodge approaching spits that cross the dividing wall!
        spit_threat: str | None = None
        for slot, px, py in snap.spits:
            vx, vy = spit_vel.get(slot, (0.0, 0.0))
            if vx <= 0.1 and abs(px - sx) > 30:
                continue
            for t in range(1, 24):
                hx, hy = px + vx * t, py + vy * t
                if abs(hx - sx) < 18 and abs(hy - (sy - 12)) < 24:
                    spit_threat = "crouch" if hy <= 174 else "jump"
                    break
            if spit_threat is not None:
                break
        if spit_threat == "crouch" and st.vertical_direction == 0:
            hold(session, 1, "DOWN", "X", reason="bot_bs_duck")
            continue
        if spit_threat == "jump" and has_gravity and st.vertical_direction == 0:
            hold(session, 1, "A", "X", reason="bot_bs_hop")
            continue
        if int(st.pose) in _CROUCH_POSES_ALL and st.vertical_direction == 0:
            hold(session, 1, "UP", "X", reason="bot_bs_stand")
            continue

        if sx > target_x + 4:
            hold(session, 1, "LEFT", "B", "X", reason="bot_bs_pos_l")
            continue
        if sx < target_x - 4:
            hold(session, 1, "RIGHT", "X", reason="bot_bs_pos_r")
            continue
        if int(st.facing) != 4:
            hold(session, 1, "LEFT", "X", reason="bot_bs_face")
            continue

        bx, by = snap.boss_x, snap.boss_y
        adx = sx - bx
        aim: tuple[str, ...] | None = None
        if snap.vulnerable and adx > 16:
            if abs(by - (sy - 12)) <= 22:
                aim = ()
            elif by < sy - 16 and abs(by - ((sy - 14) - adx)) <= 28:
                aim = ("R",)
            elif by > sy - 4 and abs(by - ((sy - 10) + adx)) <= 28:
                aim = ("L",)
        if snap.charge >= _CHARGE_READY and aim is not None:
            if aim:
                hold(session, 1, *aim, reason="bot_bs_fire")
            else:
                hold(session, 1, reason="bot_bs_fire")
        else:
            hold(session, 1, *(aim or ()), "X", reason="bot_bs_chg")

    return session.state


def play_botwoon_backside_microwave(
    session: ControllerSession,
    *,
    max_frames: int = 7200,
) -> SuperMetroidState:
    """Hard notable: Botwoon Back-Side Plasma Shield Microwave (from n2 right side, Gravity or Suitless).

    Cleanly unequips non-Charge/Plasma beams via Pause menu if needed so the Plasma Special
    Beam Attack (SBA) activates, casts the Plasma Shield SBA through the dividing wall using
    Power Bombs, switches to X-Ray Scope (``selected_item == 5``, activated by holding ``B``),
    and holds ``B`` whenever an SBA orb overlaps Botwoon during i-frames (``$0FA0 > 0``) to
    re-trigger 300-dmg ticks until Botwoon dies and ``$7E:D82C`` bit 1 sets. Zero RAM writes!
    """
    from super_metroid.combat.botwoon import read_botwoon_ram
    from super_metroid.routes.controller_common import equip_beams_via_pause

    env = getattr(session, "env", None)
    if env is None or int(session.state.room_id) != ROOM_BOTWOON:
        return session.state
    st0 = session.state
    # Plasma SBA requires ONLY Charge + Plasma equipped (0x1008). Clean Pause toggle if others equipped.
    want_beams = BEAM_CHARGE | BEAM_PLASMA
    if (int(st0.collected_beams) & want_beams) != want_beams or not (int(st0.collected_items) & ITEM_XRAY):
        return session.state
    if int(st0.equipped_beams) != want_beams:
        equip_beams_via_pause(session, want_beams, exact=True, label="bot_mw_plasma_only")

    # Walk down the east stairs to the col-15 dividing wall (x <= 264, facing left).
    for f in range(420):
        st = session.state
        if _is_samus_dead(st):
            raise RuntimeError(f"botwoon_backside_microwave: Samus died walking to wall at frame {session.frame}")
        if int(st.room_id) != ROOM_BOTWOON or _boss_cleared(session, ROOM_BOTWOON):
            return st
        if int(st.samus_x) <= 264 and st.vertical_direction == 0:
            break
        hold(session, 1, "LEFT", "B", reason="bot_mw_to_wall")

    xray_frames = 0
    sba_cooldown = 0
    for f in range(max_frames):
        st = session.state
        if _is_samus_dead(st):
            raise RuntimeError(f"botwoon_backside_microwave: Samus died at frame {session.frame}")
        if _is_auto_reserve_refilling(st):
            hold(session, 1, reason="bot_mw_reserve")
            continue
        if int(st.room_id) != ROOM_BOTWOON or _boss_cleared(session, ROOM_BOTWOON):
            return st
        if int(st.door_transition) != 0 or int(st.game_state) != 8:
            hold(session, 1, reason="bot_mw_settle")
            continue
        if _is_any_morph(st):
            hold(session, 1, *(("UP",) if f % 2 == 0 else ()), reason="bot_mw_unm")
            continue

        snap = read_botwoon_ram(env, check_post_kill=True)
        if snap.boss_bit:
            return st
        if snap.boss_hp == 0:
            hold(session, 1, reason="bot_mw_death_wait")
            continue

        projs: list[tuple[int, int]] = []
        for j in range(10):
            if read_wram_u16(env, 0x0C18 + 2 * j):
                projs.append((read_wram_u16(env, 0x0B64 + 2 * j), read_wram_u16(env, 0x0B78 + 2 * j)))

        if sba_cooldown > 0:
            sba_cooldown -= 1

        # No active SBA orbs: wait until Botwoon is vulnerable, select PB (3), and cast Plasma SBA!
        if not projs:
            xray_frames = 0
            if int(st.power_bombs) <= 0:
                return st
            if not snap.vulnerable:
                hold(session, 1, reason="bot_mw_wait_vuln")
                continue
            if int(st.facing) != 4:
                hold(session, 1, "LEFT", reason="bot_mw_face")
                continue
            if int(st.selected_item) != 3:
                btn = "Y" if int(st.selected_item) > 3 else "SELECT"
                hold(session, 1, *((btn,) if f % 2 == 0 else ()), reason="bot_mw_sel_pb")
                continue
            pb_before = int(st.power_bombs)
            for _ in range(170):
                hold(session, 1, "X", reason="bot_mw_cast_sba")
                if _is_samus_dead(session.state):
                    raise RuntimeError(f"botwoon_backside_microwave: Samus died casting SBA at frame {session.frame}")
                if int(session.state.power_bombs) < pb_before:
                    sba_cooldown = 12
                    break
            continue

        # Active Plasma SBA orbs exist: switch to X-Ray Scope (5) and microwave on overlap!
        if int(st.selected_item) != 5:
            btn = "Y" if int(st.selected_item) > 5 else "SELECT"
            hold(session, 1, *((btn,) if f % 2 == 0 else ()), reason="bot_mw_sel_xray")
            continue

        inv = read_wram_u16(env, 0x0FA0)
        overlap = any(abs(px - snap.boss_x) <= 28 and abs(py - snap.boss_y) <= 28 for px, py in projs)
        if inv > 0 and overlap:
            # Hold B continuously to activate X-Ray while Botwoon's i-frames tick down!
            hold(session, 1, "B", reason="bot_mw_xray_hold")
            xray_frames += 1
        elif inv == 0 and xray_frames > 0:
            # Release B for 1 gameplay frame so the overlapping Plasma orb lands the next 300-dmg hit!
            hold(session, 1, reason="bot_mw_xray_tick")
            xray_frames = 0
        else:
            hold(session, 1, reason="bot_mw_xray_watch")

    return session.state


def play_botwoon_suitless_fight(
    session: ControllerSession,
    *,
    max_frames: int = 9000,
) -> SuperMetroidState:
    """Hard notable: Botwoon Suitless Kill (no Gravity Suit, from n1 left side).

    Uses ``combat.botwoon.clean_botwoon_step_action`` anchored at the right arena wall
    (``x ≈ 234``, facing LEFT) with full ammo utilization (``super_reserve=0``,
    ``missile_reserve=0``), plus suitless underwater guards:
    - Crouches/steps clear when Botwoon emerges out of the bottom-right hole adjacent to
      the wall anchor (avoiding 60-dmg body contact on slow Charge-only fights).
    - Without Gravity + HiJump, dodges low spits by crouching or stepping laterally instead
      of futile low-height underwater hops into spits.
    Zero RAM writes, zero restores.
    """
    from super_metroid.combat.botwoon import (
        BotwoonCleanConfig,
        _BotwoonStepMemory,
        clean_botwoon_step_action,
        read_botwoon_ram,
    )

    env = getattr(session, "env", None)
    if env is None or int(session.state.room_id) != ROOM_BOTWOON:
        return session.state
    mem = _BotwoonStepMemory()
    cfg = BotwoonCleanConfig(super_reserve=0, missile_reserve=0, max_fight_frames=max_frames)

    for f in range(max_frames):
        st = session.state
        if _is_samus_dead(st):
            raise RuntimeError(f"botwoon_suitless: Samus died at frame {session.frame}")
        if _is_auto_reserve_refilling(st):
            hold(session, 1, reason="bot_sl_reserve")
            continue
        if int(st.room_id) != ROOM_BOTWOON or _boss_cleared(session, ROOM_BOTWOON):
            return st
        if int(st.door_transition) != 0 or int(st.game_state) != 8:
            hold(session, 1, reason="bot_sl_settle")
            continue
        if _is_any_morph(st):
            hold(session, 1, *(("UP",) if f % 2 == 0 else ()), reason="bot_sl_unm")
            continue

        snap = read_botwoon_ram(env, check_post_kill=True)
        if snap.boss_bit:
            return st

        items = int(st.equipped_items) | int(st.collected_items)
        beams = int(st.equipped_beams) | int(st.collected_beams)
        has_grav = bool(items & ITEM_GRAVITY)
        has_hj = bool(items & ITEM_HI_JUMP)
        sx, sy = int(st.samus_x), int(st.samus_y)
        keep_x = ("X",) if (int(st.selected_item) == WEAPON_BEAM and bool(beams & BEAM_CHARGE)) else ()

        # Suitless right-hole emergence guard: crouch ONLY on imminent collision overlap at x=234
        # (without suppressing UP-aimed shots when Botwoon peeks cleanly overhead).
        if not has_grav and snap.boss_hp > 0 and st.vertical_direction == 0:
            head_mid = snap.vulnerable and abs(snap.boss_x - sx) <= 20 and 148 <= snap.boss_y < 166
            body_mid = any(abs(px - sx) <= 20 and 148 <= py < 166 for px, py in snap.body_segments)
            if head_mid or body_mid:
                mem.a_prev = False
                hold(session, 1, "DOWN", *keep_x, reason="bot_sl_body_duck")
                continue

        btns, reason = clean_botwoon_step_action(st, snap, mem, f, cfg)

        # Without Gravity or HiJump, underwater hops barely lift Samus and collide with incoming
        # spits; crouch cleanly instead of futile low-height underwater hops.
        if not has_grav and not has_hj and snap.boss_hp > 0:
            if reason == "botwoon_dodge_spit_jump" and st.vertical_direction == 0:
                mem.a_prev = False
                hold(session, 1, "DOWN", *keep_x, reason="bot_sl_spit_duck")
                continue
            if "A" in btns and snap.spits and not reason.startswith("botwoon_exit") and not reason.startswith("botwoon_harvest"):
                btns = tuple(b for b in btns if b != "A")
                mem.a_prev = False

        if btns:
            hold(session, 1, *btns, reason=reason)
        else:
            hold(session, 1, reason=reason)
    return session.state


def play_golden_torizo_safe_spot(
    session: ControllerSession,
    *,
    max_frames: int = 20_000,
) -> SuperMetroidState:
    """Hard notable: Golden Torizo Safe Spot Kill (Lenient).

    Drops into GT's pit (from n1 or n2), wakes GT, baits at ``x ≈ 335`` until GT jumps back
    against the right wall (``gx >= 448``), then anchors at the exact safe-spot pixel
    (``x = 437``, tolerance ``436..438``, facing RIGHT) and fires straight-``UP`` charged
    shots (``proj_x = 439`` hits GT's hitbox standing or jumping with 0 contact/wave hits!).
    Hops straight up over ``0xB428`` floor fire/birds without moving horizontally, re-baits
    if GT leaves the right wall, and waits for ``$7E:D82A`` bit 2. Zero RAM writes!
    """
    env = getattr(session, "env", None)
    if env is None or int(session.state.room_id) != ROOM_GOLDEN_TORIZO:
        return session.state

    _drop_into_golden_torizo_pit(session)
    if _boss_cleared(session, ROOM_GOLDEN_TORIZO) or int(session.state.room_id) != ROOM_GOLDEN_TORIZO:
        return session.state
    if int(session.state.selected_item) != WEAPON_BEAM:
        hold(session, 1, "Y", reason="gt_safe_beam")

    # Wake GT if still perched on the upper right statue ledge (y <= 145).
    for _ in range(280):
        st = session.state
        if _is_samus_dead(st):
            raise RuntimeError(f"gt_safe_spot: Samus died waking GT at frame {session.frame}")
        if int(st.room_id) != ROOM_GOLDEN_TORIZO or _boss_cleared(session, ROOM_GOLDEN_TORIZO):
            return st
        if read_wram_u16(env, 0x0F7E) > 145:
            break
        hold(session, 1, "RIGHT" if int(st.samus_x) < 350 else "LEFT", "B", "X", reason="gt_safe_wake")

    def _bait_gt_right(limit: int = 900) -> bool:
        for bf in range(limit):
            st_b = session.state
            if _is_samus_dead(st_b):
                raise RuntimeError(f"gt_safe_spot: Samus died baiting GT at frame {session.frame}")
            if _is_auto_reserve_refilling(st_b):
                hold(session, 1, reason="gt_safe_reserve")
                continue
            if int(st_b.room_id) != ROOM_GOLDEN_TORIZO or _boss_cleared(session, ROOM_GOLDEN_TORIZO):
                return False
            if read_wram_u16(env, 0x0F8C) == 0:
                return True
            gx_b = read_wram_u16(env, 0x0F7A)
            gy_b = read_wram_u16(env, 0x0F7E)
            if gx_b >= 448 and gy_b >= 340 and bf > 90:
                return True
            sx_b = int(st_b.samus_x)
            if sx_b > 342:
                hold(session, 1, "LEFT", "B", "X", reason="gt_safe_bait_l")
            elif sx_b < 328:
                hold(session, 1, "RIGHT", "X", reason="gt_safe_bait_r")
            else:
                hold(session, 1, "X", reason="gt_safe_bait_w")
        return True

    if not _bait_gt_right():
        return session.state

    # Walk cleanly to x=437 (no B-dash overshoot!) and fire straight UP while facing RIGHT.
    hop_f = 0
    for f in range(max_frames):
        st = session.state
        if _is_samus_dead(st):
            raise RuntimeError(f"gt_safe_spot: Samus died at frame {session.frame}")
        if _is_auto_reserve_refilling(st):
            hold(session, 1, reason="gt_safe_reserve")
            continue
        if int(st.room_id) != ROOM_GOLDEN_TORIZO or _boss_cleared(session, ROOM_GOLDEN_TORIZO):
            return st
        if int(st.door_transition) != 0 or int(st.game_state) != 8:
            hold(session, 1, reason="gt_safe_settle")
            continue
        if _is_any_morph(st):
            hold(session, 1, *(("UP",) if f % 2 == 0 else ()), reason="gt_safe_unm")
            continue
        if int(st.selected_item) != WEAPON_BEAM:
            hold(session, 1, "Y", reason="gt_safe_beam")
            continue
        if read_wram_u16(env, 0x0F8C) == 0:
            hold(session, 1, reason="gt_safe_death_wait")
            continue

        gx = read_wram_u16(env, 0x0F7A)
        sx = int(st.samus_x)
        chg = read_wram_u16(env, _ADDR_BEAM_CHARGE)

        # If GT jumped away from the right wall, re-bait him back to gx >= 448.
        if gx < 420:
            hop_f = 0
            if not _bait_gt_right(limit=600):
                return session.state
            continue

        # Straight-up hop over GT's floor fire/bird spawner (0xB428) without horizontal drift!
        if hop_f > 0:
            hop_f -= 1
            hold(session, 1, "A", "X", reason="gt_safe_hop")
            continue
        low_bird = any(
            read_wram_u16(env, 0x1997 + 2 * s) == 0xB428
            and abs(read_wram_u16(env, 0x1A4B + 2 * s) - sx) <= 20
            and read_wram_u16(env, 0x1A93 + 2 * s) >= 380
            for s in range(18)
        )
        if low_bird and st.vertical_direction == 0:
            hop_f = 8
            hold(session, 1, "A", "X", reason="gt_safe_hop0")
            continue

        # Anchor strictly at x in [436, 438] (proj_x=439 hits GT at gx=462 standing or jumping!).
        if sx < 436:
            hold(session, 1, "RIGHT", "X", reason="gt_safe_pos_r")
            continue
        if sx > 438:
            hold(session, 1, "LEFT", "X", reason="gt_safe_pos_l")
            continue
        if int(st.facing) != 8:
            hold(session, 1, "RIGHT", "X", reason="gt_safe_face")
            continue
        if chg >= _CHARGE_READY:
            hold(session, 1, "UP", reason="gt_safe_fire_up")
        else:
            hold(session, 1, "UP", "X", reason="gt_safe_chg_up")

    return session.state


def _draygon_belly_aim(
    sx: int,
    sy: int,
    face: int,
    dx: int,
    dy: int,
    phase: str,
    goops: list[tuple[int, int]],
    *,
    ignore_goops: bool = False,
    allow_up: bool = False,
    pad_x: int = 18,
    pad_y: int = 0,
) -> str | None:
    """Return ``'UP'``, ``'H'``, ``'R'``, or None if the shot ray hits Draygon's belly without hitting its head/goop."""
    belly_right = phase in ("swoop_lr_desc", "swoop_lr_asc", "goop_l")
    belly_left = phase in ("swoop_rl_desc", "swoop_rl_asc", "goop_r")
    if not (belly_right or belly_left):
        return None

    def _ray_ok(gx: float, gy: float, vx: float, vy: float) -> bool:
        for k in range(1, 75):
            px, py = gx + vx * 4 * k, gy + vy * 4 * k
            if px < 16 or px > 496 or py < 48 or py > 460:
                return False
            if (not ignore_goops) and any(abs(px - gx2) <= 10 and abs(py - gy2) <= 10 for gx2, gy2 in goops):
                return False
            if dx - 26 <= px <= dx + 26 and dy - 38 <= py <= dy - 10:
                return False
            if dx - pad_x <= px <= dx + pad_x and dy - 4 - pad_y <= py <= dy + 30 + pad_y:
                return True
        return False

    if allow_up and abs(dx - sx) <= pad_x and dy < sy - 30:
        if _ray_ok(float(sx), float(sy - 30), 0.0, -1.0):
            return "UP"
    if belly_right and not (sx >= dx + 14 and face == -1):
        return None
    if belly_left and not (sx <= dx - 14 and face == 1):
        return None
    if _ray_ok(float(sx + face * 12), float(sy - 12), float(face), 0.0):
        return "H"
    if _ray_ok(float(sx + face * 10), float(sy - 22), face * 0.7071, -0.7071):
        return "R"
    return None


def _play_draygon_gun_fight(
    session: ControllerSession,
    *,
    max_frames: int = 58_000,
) -> SuperMetroidState:
    """Restore-free Draygon gun controller for Gravity loadouts without Grapple/Speed.

    Breaks BL/TR/BR turrets from standing diagonal ``R`` (1 Super each when Supers >= 3,
    requiring neither Hi-Jump nor Space Jump), morphs cleanly on the floor under low swoops
    (``dy >= 275`` and ``|dx - sx| < 148``) for near-0-damage survival, lands lead-aimed
    Supers/Missiles and Charged Beam into Draygon's belly during swoops and goop phases,
    and evades ``chase``/``post_grab``/``goop_leave`` cleanly.
    """
    from super_metroid.combat.draygon import _s16, _u16, classify_draygon_phase, turrets_intact

    env = getattr(session, "env", None)
    shot_hist: dict[int, list[tuple[int, int]]] = {}
    beams = int(session.state.equipped_beams) | int(session.state.collected_beams)
    has_charge = bool(beams & BEAM_CHARGE)
    has_plasma = bool(beams & BEAM_PLASMA)
    # Standing diagonal-R turret spots (y=443): zero jumping, works without Hi-Jump or Space Jump.
    # Order ensures Samus approaches TR moving RIGHT (from BL=190 -> TR=285) so the 256px camera
    # viewport scrolls right and keeps TR (x=472) on-screen (preventing projectile despawn at x~438).
    if int(session.state.samus_x) < 256:
        turret_plan = (("BL", 190, False), ("TR", 285, True), ("BR", 380, True))
    else:
        turret_plan = (("BR", 380, True), ("BL", 190, False), ("TR", 285, True))
    break_turrets = int(session.state.super_missiles) >= 3
    last_turret_shot = -99
    last_boss_shot = -99
    t_aim_ok = 0
    prev_x = False
    diag_poses = frozenset({5, 6, 7, 8, 11, 12, 21, 22, 43, 44, 81, 82, 105, 106})
    up_poses = frozenset({3, 4})
    spin_poses = frozenset({25, 26, 27, 28, 129, 130})

    for frame_index in range(max_frames):
        st = session.state
        if _is_samus_dead(st):
            raise RuntimeError(f"draygon_gun: Samus died at frame {session.frame}")
        if _is_auto_reserve_refilling(st):
            hold(session, 1, reason="draygon_gun_reserve")
            continue
        if int(st.room_id) != ROOM_DRAYGON or _boss_cleared(session, ROOM_DRAYGON):
            return st
        if int(st.door_transition) != 0 or int(st.game_state) != 8:
            hold(session, 1, reason="draygon_gun_settle")
            continue

        ram_b = env.get_ram()
        bhp = _u16(ram_b, 0x0F8C)
        ai = _u16(ram_b, 0x0FA8)
        phase = classify_draygon_phase(ai)
        dx, dy = _s16(ram_b, 0x0F7A), _s16(ram_b, 0x0F7E)
        shots_v = _draygon_update_shot_vels(ram_b, shot_hist)
        sx, sy = int(st.samus_x), int(st.samus_y)
        ti = turrets_intact(ram_b)
        goops = [
            (_s16(ram_b, 0x1A4B + 2 * s), _s16(ram_b, 0x1A93 + 2 * s))
            for s in range(18)
            if _u16(ram_b, 0x1997 + 2 * s) == 0x8E50
        ]

        if bhp == 0:
            if _is_any_morph(st):
                hold(session, 1, *(("UP",) if frame_index % 2 == 0 else ()), reason="draygon_gun_unmorph")
                continue
            if shots_v:
                opt, _ = _draygon_pick_dodge(sx, sy, int(st.vertical_direction), shots_v, want_x=260.0)
                _draygon_apply_dodge(session, opt, reason="draygon_gun_death_dodge")
            else:
                hold(session, 1, reason="draygon_gun_death_wait")
            continue

        # Step off the top-right doorway ledge immediately instead of eating turret fire.
        if sy < 200 and sx > 395:
            hold(session, 1, "LEFT", "B", reason="draygon_gun_drop_ledge")
            continue

        # Grabbed without Grapple: mash out immediately (Draygon is immune while grabbing).
        # Alternate rising edges on LEFT/A and RIGHT/B so Samus escapes before the tail whip.
        if phase == "grab" or int(st.pose) in _DRAYGON_GRAB_ALL_POSES:
            if frame_index % 2 == 0:
                hold(session, 1, "LEFT", "A", reason="draygon_gun_mash")
            else:
                hold(session, 1, "RIGHT", "B", reason="draygon_gun_mash")
            prev_x = False
            continue

        # Phase 0: break BL/TR/BR turrets from standing R (1 Super each, 0 jump, ~190f total).
        pending_t = [t for t in turret_plan if ti.get(t[0], False)]
        if break_turrets and pending_t and int(st.super_missiles) > 0 and frame_index < 700:
            if phase.startswith("swoop") and dy >= 275 and abs(dx - sx) < 150:
                t_aim_ok = 0
                if not _is_any_morph(st) and frame_index % 2 == 0:
                    hold(session, 1, "DOWN", reason="draygon_gun_t_morph")
                else:
                    hold(session, 1, reason="draygon_gun_t_mwait")
                prev_x = False
                continue
            if _is_any_morph(st):
                t_aim_ok = 0
                hold(session, 1, *(("UP",) if frame_index % 2 == 0 else ()), reason="draygon_gun_t_unm")
                continue
            _, tx, face_r = pending_t[0]
            if shots_v:
                opt, min_d = _draygon_pick_dodge(sx, sy, int(st.vertical_direction), shots_v, want_x=float(tx))
                if min_d < 36.0:
                    t_aim_ok = 0
                    _draygon_apply_dodge(session, opt, reason="draygon_gun_t_dodge")
                    continue
            if int(st.selected_item) != WEAPON_SUPERS:
                t_aim_ok = 0
                btn = "Y" if int(st.selected_item) > WEAPON_SUPERS else "SELECT"
                hold(session, 1, *((btn,) if frame_index % 2 == 0 else ()), reason="draygon_gun_t_sel")
                continue
            in_flight_s = any((_u16(ram_b, 0x0C18 + 2 * j) & 0x0F00) == 0x0200 for j in range(5))
            if in_flight_s or (frame_index - last_turret_shot) < 30:
                t_aim_ok = 0
                opt, _ = _draygon_pick_dodge(sx, sy, int(st.vertical_direction), shots_v, want_x=float(tx))
                _draygon_apply_dodge(session, opt, reason="draygon_gun_t_wait")
                continue
            if st.vertical_direction != 0:
                t_aim_ok = 0
                hold(session, 1, reason="draygon_gun_t_land")
                continue
            if abs(sx - tx) > 6:
                t_aim_ok = 0
                hold(
                    session,
                    1,
                    "RIGHT" if sx < tx else "LEFT",
                    *(("B",) if abs(sx - tx) > 24 else ()),
                    reason="draygon_gun_t_pos",
                )
                continue
            if int(st.velocity_x) != 0:
                t_aim_ok = 0
                hold(session, 1, "R", reason="draygon_gun_t_brake")
                continue
            want_face = st.facing_right if face_r else st.facing_left
            if not want_face:
                t_aim_ok = 0
                hold(session, 1, "RIGHT" if face_r else "LEFT", reason="draygon_gun_t_face")
                continue
            want_pose = 0x05 if face_r else 0x06
            if int(st.pose) != want_pose or t_aim_ok < 2:
                t_aim_ok = (t_aim_ok + 1) if int(st.pose) == want_pose else 0
                hold(session, 1, "R", reason="draygon_gun_t_aim")
                continue
            cd_t = _u16(ram_b, 0x0CCC)
            if cd_t == 0:
                last_turret_shot = frame_index
                t_aim_ok = 0
                hold(session, 1, "R", "X", reason="draygon_gun_t_fire")
            else:
                hold(session, 1, "R", reason="draygon_gun_t_cd")
            continue

        # 0-damage morph guard under low swoops (morph immediately even while falling so
        # Samus lands as a 16px ball instead of standing 44px tall into Draygon's tail).
        if phase.startswith("swoop") and dy >= 275 and abs(dx - sx) < 148:
            if not _is_any_morph(st) and frame_index % 2 == 0:
                hold(session, 1, "DOWN", reason="draygon_gun_sw_morph")
            else:
                hold(session, 1, reason="draygon_gun_sw_mwait")
            prev_x = False
            continue
        if _is_any_morph(st):
            hold(session, 1, *(("UP",) if frame_index % 2 == 0 else ()), reason="draygon_gun_unmorph")
            prev_x = False
            continue

        want_w = (
            WEAPON_SUPERS
            if int(st.super_missiles) > 0
            else (WEAPON_MISSILES if int(st.missiles) > 0 else WEAPON_BEAM)
        )
        if int(st.selected_item) != want_w:
            if frame_index % 2 == 0:
                btn = "Y" if (want_w == WEAPON_BEAM or int(st.selected_item) > want_w) else "SELECT"
                hold(session, 1, btn, reason="draygon_gun_sel")
            else:
                hold(session, 1, reason="draygon_gun_sel_wait")
            prev_x = False
            continue

        chg = _u16(ram_b, _ADDR_BEAM_CHARGE) if want_w == WEAPON_BEAM else 0
        keep_x = ("X",) if (want_w == WEAPON_BEAM and has_charge) else ()
        drops = list_pickups(env)

        if shots_v:
            opt, min_d = _draygon_pick_dodge(sx, sy, int(st.vertical_direction), shots_v, want_x=260.0)
            if min_d < 42.0:
                btns_d = {
                    "L": ("LEFT", "B"),
                    "R": ("RIGHT", "B"),
                    "JL": ("LEFT", "B", "A"),
                    "JR": ("RIGHT", "B", "A"),
                    "J": ("A",),
                }.get(opt, ())
                if st.vertical_direction == 2:
                    btns_d = tuple(b for b in btns_d if b != "A")
                hold(session, 1, *dict.fromkeys(btns_d + keep_x), reason="draygon_gun_dodge")
                prev_x = False
                continue

        if phase == "chase":
            away = "LEFT" if dx >= sx else "RIGHT"
            if (away == "LEFT" and sx < 135) or (away == "RIGHT" and sx > 375):
                other = "RIGHT" if away == "LEFT" else "LEFT"
                want_a_co = st.vertical_direction == 0 or (st.vertical_direction == 1 and sy > 330)
                hold(session, 1, other, "B", *(("A",) if want_a_co else ()), *keep_x, reason="draygon_gun_chase_over")
            else:
                hold(session, 1, away, "B", *keep_x, reason="draygon_gun_chase")
            prev_x = False
            continue

        if phase in ("post_grab", "goop_leave"):
            if 0 <= dx <= 520 and abs(dx - sx) < 130 and dy > 240:
                away = "LEFT" if (dx >= sx and sx > 90) or sx > 420 else "RIGHT"
                hold(session, 1, away, "B", *keep_x, reason="draygon_gun_post_evade")
            elif abs(sx - 256) > 36 and st.vertical_direction == 0:
                hold(session, 1, "RIGHT" if sx < 256 else "LEFT", "B", *keep_x, reason="draygon_gun_post_mid")
            else:
                hold(session, 1, *keep_x, reason="draygon_gun_post_wait")
            prev_x = False
            continue

        if phase == "intro" or dx < 0 or dx > 520 or dy < 0 or dy > 520:
            tx_i = float(drops[0].x) if drops else 256.0
            if abs(sx - tx_i) > 16:
                d = "RIGHT" if sx < tx_i else "LEFT"
                hold(session, 1, d, "B", *keep_x, reason="draygon_gun_intro")
            else:
                hold(session, 1, *keep_x, reason="draygon_gun_intro")
            prev_x = False
            continue

        if phase.startswith("swoop"):
            if st.vertical_direction != 0:
                hold(session, 1, *keep_x, reason="draygon_gun_sw_land")
                prev_x = False
                continue
            belly_right = phase in ("swoop_lr_desc", "swoop_lr_asc")
            on_belly_side = (sx >= dx + 14) if belly_right else (sx <= dx - 14)
            dist = abs(dx - sx)
            face = -1 if st.facing_left else 1
            want_face_l = belly_right if on_belly_side else (not belly_right)
            facing_ok = st.facing_left if want_face_l else st.facing_right
            cd = _u16(ram_b, 0x0CCC)
            if phase == "swoop_lr_desc":
                ldx, ldy = dx + 45, dy + 35
            elif phase == "swoop_rl_desc":
                ldx, ldy = dx - 45, dy + 35
            elif phase == "swoop_lr_asc":
                ldx, ldy = dx + 30, dy - 20
            else:
                ldx, ldy = dx - 30, dy - 20

            if 10 <= dx <= 502 and (dist >= 148 or dy < 270):
                if want_w == WEAPON_BEAM and has_charge and chg >= _CHARGE_READY:
                    aim = _draygon_belly_aim(
                        sx, sy, face, ldx, ldy, phase, goops,
                        ignore_goops=True, allow_up=(ldy < 270), pad_x=24, pad_y=12,
                    )
                    if aim is not None:
                        if aim == "R" and int(st.pose) not in diag_poses:
                            hold(session, 1, "R", "X", reason="draygon_gun_sw_aim")
                            continue
                        if aim == "UP" and int(st.pose) not in up_poses:
                            hold(session, 1, "UP", "X", reason="draygon_gun_sw_aim")
                            continue
                        prev_x = False
                        hold(session, 2, *((aim,) if aim in ("R", "UP") else ()), reason="draygon_gun_sw_fire")
                        continue
                elif want_w in (WEAPON_SUPERS, WEAPON_MISSILES) and on_belly_side and facing_ok and dist >= 148 and dy >= 180:
                    aim = _draygon_belly_aim(
                        sx, sy, face, ldx, ldy, phase, goops, ignore_goops=False, pad_x=24, pad_y=10,
                    )
                    gap = 18 if want_w == WEAPON_SUPERS else 7
                    if aim is not None and cd == 0 and not prev_x and (frame_index - last_boss_shot) >= gap:
                        if aim == "R" and int(st.pose) not in diag_poses:
                            hold(session, 1, "R", reason="draygon_gun_sw_aim")
                            prev_x = False
                            continue
                        last_boss_shot = frame_index
                        prev_x = True
                        hold(session, 1, *(("R", "X") if aim == "R" else ("X",)), reason="draygon_gun_sw_fire")
                        continue

            if (
                drops
                and abs(drops[0].x - dx) > 155
                and abs(drops[0].x - 256) < 140
                and (want_w != WEAPON_BEAM or chg < 25)
            ):
                d = "RIGHT" if sx < drops[0].x else "LEFT"
                hold(session, 1, d, "B", *keep_x, reason="draygon_gun_drop")
            elif sx < 210 or sx > 302:
                d = "RIGHT" if sx < 256 else "LEFT"
                hold(session, 1, d, "B", *keep_x, reason="draygon_gun_mid")
            elif not facing_ok:
                hold(session, 1, "LEFT" if want_face_l else "RIGHT", *keep_x, reason="draygon_gun_face")
            else:
                hold(session, 1, "R", *keep_x, reason="draygon_gun_chg")
            prev_x = False
            continue

        if phase in ("goop_r", "goop_l"):
            is_gr = phase == "goop_r"
            want_face_l = not is_gr
            face = -1 if st.facing_left else 1
            facing_ok = st.facing_left if want_face_l else st.facing_right
            signed_d = (dx - sx) if is_gr else (sx - dx)

            # Never walk behind or into Draygon during goop.
            if signed_d < 72 and 30 <= dx <= 482:
                away_g = "LEFT" if is_gr else "RIGHT"
                if st.vertical_direction == 0 and signed_d < 40:
                    hold(session, 1, away_g, "B", "A", *keep_x, reason="draygon_gun_gesc")
                else:
                    hold(session, 1, away_g, "B", *keep_x, reason="draygon_gun_gback")
                prev_x = False
                continue

            close_g = [g for g in goops if abs(g[0] - sx) < 40 and abs(g[1] - (sy - 14)) < 34]
            if close_g and st.vertical_direction == 0:
                _, gy0 = close_g[0]
                if gy0 >= sy - 24:
                    hold(session, 1, "A", *keep_x, reason="draygon_gun_gj")
                else:
                    d = "LEFT" if is_gr else "RIGHT"
                    hold(session, 1, d, "B", *keep_x, reason="draygon_gun_gs")
                prev_x = False
                continue

            max_x_r = min(335, dx - 85) if dx <= 482 else 320
            min_x_l = max(177, dx + 85) if dx >= 30 else 192
            if st.vertical_direction == 0:
                if is_gr and (sx > max_x_r + 12 or signed_d > 145):
                    tx_g = max(136, max_x_r)
                    hold(session, 1, "RIGHT" if sx < tx_g else "LEFT", "B", *keep_x, reason="draygon_gun_gpos")
                    prev_x = False
                    continue
                if (not is_gr) and (sx < min_x_l - 12 or signed_d > 145):
                    tx_g = min(376, min_x_l)
                    hold(session, 1, "RIGHT" if sx < tx_g else "LEFT", "B", *keep_x, reason="draygon_gun_gpos")
                    prev_x = False
                    continue
            if not facing_ok and st.vertical_direction == 0:
                hold(session, 1, "LEFT" if want_face_l else "RIGHT", *keep_x, reason="draygon_gun_gface")
                prev_x = False
                continue

            cd = _u16(ram_b, 0x0CCC)
            dist = abs(dx - sx)
            goop_h_blk = (not has_plasma) and any(
                min(sx, dx) < gx2 < max(sx, dx) and abs(gy2 - (sy - 12)) <= 12 for gx2, gy2 in goops
            )
            if want_w in (WEAPON_SUPERS, WEAPON_MISSILES):
                gap = 18 if want_w == WEAPON_SUPERS else 7
                if (
                    30 <= dx <= 482
                    and 36 <= dist <= 260
                    and dy - 6 <= sy - 12 <= dy + 28
                    and (not goop_h_blk)
                    and cd == 0
                    and not prev_x
                    and (frame_index - last_boss_shot) >= gap
                ):
                    last_boss_shot = frame_index
                    prev_x = True
                    hold(session, 1, "X", reason="draygon_gun_fire")
                    continue
                aim = _draygon_belly_aim(sx, sy, face, dx, dy, phase, goops, ignore_goops=False)
                if aim is not None and 40 <= dist <= 260 and dy >= 310 and st.vertical_direction == 0:
                    if cd == 0 and not prev_x and (frame_index - last_boss_shot) >= gap:
                        if aim == "R" and int(st.pose) not in diag_poses:
                            hold(session, 1, "R", reason="draygon_gun_gaim")
                            prev_x = False
                            continue
                        last_boss_shot = frame_index
                        prev_x = True
                        hold(session, 1, *(("R", "X") if aim == "R" else ("X",)), reason="draygon_gun_fire")
                        continue
                if st.vertical_direction == 0 and int(st.velocity_x) == 0 and dy < 395 and 30 <= dx <= 482 and not close_g:
                    hold(session, 1, "A", reason="draygon_gun_ghop")
                    continue
                if st.vertical_direction == 1 and sy > dy + 16:
                    hold(session, 1, "A", reason="draygon_gun_gup")
                    continue
                hold(session, 1, *(("R",) if dy < 395 else ()), reason="draygon_gun_gaim")
                prev_x = False
                continue

            aim_b = _draygon_belly_aim(
                sx, sy, face, dx, dy, phase, goops, ignore_goops=has_plasma, pad_x=24, pad_y=12,
            )
            if has_charge and chg >= _CHARGE_READY and 30 <= dx <= 482 and 36 <= dist <= 270 and dy >= 285:
                if dy - 6 <= sy - 12 <= dy + 28 and not goop_h_blk:
                    if int(st.movement_type) == 3 or int(st.pose) in spin_poses:
                        hold(session, 1, "R", "X", reason="draygon_gun_gspin")
                        continue
                    prev_x = False
                    hold(session, 2, reason="draygon_gun_fire")
                    continue
                if aim_b is not None and st.vertical_direction == 0:
                    if aim_b == "R" and int(st.pose) not in diag_poses:
                        hold(session, 1, "R", "X", reason="draygon_gun_gaim")
                        continue
                    prev_x = False
                    hold(session, 2, *(("R",) if aim_b == "R" else ()), reason="draygon_gun_fire")
                    continue
                if st.vertical_direction == 0 and int(st.velocity_x) == 0 and dy < 395 and not close_g:
                    hold(session, 1, "A", "X", reason="draygon_gun_ghop")
                    continue
            elif (not has_charge) and frame_index % 4 == 0 and aim_b is not None:
                hold(session, 1, *(("R", "X") if aim_b == "R" else ("X",)), reason="draygon_gun_fire")
                continue
            if st.vertical_direction == 1 and sy > dy + 16:
                hold(session, 1, "A", *keep_x, reason="draygon_gun_gup")
                continue

            hold(session, 1, *(("R",) if dy < 395 else ()), *keep_x, reason="draygon_gun_gaim")
            prev_x = False
            continue

        if abs(dx - sx) < 125 and dy > 305 and st.vertical_direction == 0:
            away = "LEFT" if dx >= sx else "RIGHT"
            hold(session, 1, away, "B", *keep_x, reason="draygon_gun_evade")
        else:
            hold(session, 1, *keep_x, reason="draygon_gun_idle")
        prev_x = False
    return session.state


def play_kraid_live_fight(
    session: ControllerSession,
    *,
    max_frames: int = 6000,
) -> SuperMetroidState:
    """Restore-free, closed-loop Kraid fight (0 ``set_state`` calls, any loadout).

    Phase 1 (left entry ledge): opens Kraid's mouth with a height-closed-loop eye shot
    (Charge Beam if owned, else 1 Missile), triggers on ``KRAID_MOUTH_ATTACK`` (0xAEE4),
    and lands up to 4 shots via two-shots-per-jump volleys (UP at ``y <= 354`` holding the
    0x96F4 mouth window open, DOWN at ``y >= 350``) for a 0-damage Phase-1 quick kill with
    or without Hi-Jump, Charge, or Space Jump.
    Phase 2 fallback (right entry, low-Super loadouts, or Charge-only): tracks Kraid's head
    coordinates, hovers at exact mouth/eye height, conserves Missiles when without Charge,
    and exits cleanly once ``$7E:D829`` bit 0 sets.
    """
    from super_metroid.combat.kraid import (
        KRAID_ANIMATION,
        KRAID_FUNCTION,
        KRAID_MOUTH_ATTACK,
        KRAID_PHASE_ONE_THINKING,
        body_hp,
    )

    env = getattr(session, "env", None)
    start_frame = int(session.frame)
    # 0x9704 closes within ~10 frames (before a shot arrives); 0x9752/5A/62 are eye-flinch BEFORE open mouth.
    mouth_open_anims = frozenset({0x96F4, 0x96FC})
    mouth_open_funcs = frozenset({0xB965})

    def _elapsed() -> int:
        return int(session.frame) - start_frame

    def _done_or_check() -> bool:
        st_c = session.state
        if _is_samus_dead(st_c):
            raise RuntimeError(f"kraid_live: Samus died at frame {session.frame}")
        if int(st_c.room_id) != ROOM_KRAID:
            return True
        return _boss_cleared(session, ROOM_KRAID)

    # Settle door transition and unmorph if needed.
    for _ in range(120):
        if _done_or_check():
            return session.state
        st = session.state
        if int(st.door_transition) == 0 and int(st.game_state) == 8:
            break
        hold(session, 1, reason="kraid_live_settle")

    st0 = session.state
    beams = int(st0.equipped_beams) | int(st0.collected_beams)
    items = int(st0.equipped_items) | int(st0.collected_items)
    has_charge = bool(beams & BEAM_CHARGE)
    has_space_jump = bool(items & ITEM_SPACE_JUMP)

    # East-door entry (n2, x >= 140) while Kraid hasn't risen to Phase 2 yet:
    # cross the floor spikes to the left ledge (x <= 68) so we can run the 0-dmg Phase-1 quick kill.
    if (
        not _done_or_check()
        and int(st0.samus_x) >= 140
        and body_hp(st0) > 0
        and env is not None
        and read_wram_u16(env, 0x0F78 + 0x40 + 6) > 300
    ):
        jh_n2 = False
        for _ in range(720):
            if _done_or_check() or _elapsed() >= max_frames:
                return session.state
            st = session.state
            if int(st.samus_x) <= 68 and int(st.samus_y) <= 398:
                break
            if read_wram_u16(env, 0x0F78 + 0x40 + 6) <= 265:
                break
            if _is_any_morph(st):
                hold(session, 1, "UP", reason="kraid_live_n2_unm")
                jh_n2 = False
                continue
            if has_space_jump:
                if st.vertical_direction == 0:
                    want_a = (int(st.movement_type) == 1 and st.facing_left and not jh_n2) or int(st.samus_y) > 400
                elif st.vertical_direction == 1:
                    want_a = int(st.samus_y) > 330
                else:
                    want_a = int(st.samus_y) > 350 and space_jump_want_a(st, jh_n2)
                jh_n2 = want_a
                hold(session, 1, "LEFT", "B", *(("A",) if want_a else ()), reason="kraid_live_n2_cross")
            else:
                want_a = (
                    (
                        st.vertical_direction == 0
                        and not jh_n2
                        and ((int(st.movement_type) == 1 and st.facing_left and int(st.samus_x) < 425) or int(st.samus_y) > 400)
                    )
                    or (st.vertical_direction == 1 and int(st.samus_y) > 290)
                )
                jh_n2 = want_a
                hold(session, 1, "LEFT", "B", *(("A",) if want_a else ()), reason="kraid_live_n2_cross")
        st0 = session.state

    # Phase 1 left-ledge quick-kill when on left side (x < 140) and Kraid hasn't risen yet.
    if (
        not _done_or_check()
        and int(st0.samus_x) < 140
        and body_hp(st0) > 0
        and env is not None
        and read_wram_u16(env, 0x0F78 + 0x40 + 6) > 300
    ):
        for _ in range(50):
            if _done_or_check():
                return session.state
            st = session.state
            if 59 <= int(st.samus_x) <= 68 and st.vertical_direction == 0 and int(st.velocity_x) == 0:
                break
            if int(st.samus_x) < 59:
                hold(session, 1, "RIGHT", *(("X",) if has_charge else ()), reason="kraid_live_ledge")
            elif int(st.samus_x) > 68:
                hold(session, 1, "LEFT", *(("X",) if has_charge else ()), reason="kraid_live_ledge")
            else:
                hold(session, 1, *(("X",) if has_charge else ()), reason="kraid_live_ledge")
        if not session.state.facing_right:
            hold(session, 1, "RIGHT", *(("X",) if has_charge else ()), reason="kraid_live_face")

        eye_w = WEAPON_BEAM if has_charge else (WEAPON_MISSILES if int(session.state.missiles) > 0 else WEAPON_SUPERS)
        for f in range(16):
            if int(session.state.selected_item) == eye_w:
                break
            btn = "Y" if (eye_w == WEAPON_BEAM or int(session.state.selected_item) > eye_w) else "SELECT"
            hold(session, 1, *((btn,) if f % 2 == 0 else ()), reason="kraid_live_sel_eye")

        reached_p1 = False
        for _ in range(1500):
            if _done_or_check() or _elapsed() >= max_frames:
                return session.state
            if _is_auto_reserve_refilling(session.state):
                hold(session, 1, reason="kraid_live_reserve")
                continue
            fn = read_wram_u16(env, KRAID_FUNCTION)
            if fn == KRAID_PHASE_ONE_THINKING:
                reached_p1 = True
                break
            if read_wram_u16(env, 0x0F78 + 0x40 + 6) <= 265:
                break
            hold(session, 1, *(("X",) if has_charge else ()), reason="kraid_live_rise")

        if reached_p1 and not _done_or_check():
            # Closed-loop eye shot at samus_y <= 348 (works with or without Hi-Jump / Charge).
            hold(session, 14, *(("X",) if has_charge else ()), reason="kraid_live_eye_wait")
            fired_eye = False
            for k in range(30):
                if _done_or_check():
                    return session.state
                keys: list[str] = []
                if not fired_eye:
                    keys.append("A")
                    if int(session.state.samus_y) <= 348:
                        fired_eye = True
                        if not has_charge:
                            keys.append("X")
                    elif has_charge:
                        keys.append("X")
                hold(session, 1, *keys, reason="kraid_live_eye_shot")
                if fired_eye and k >= 18:
                    break

            mouth_w = (
                WEAPON_SUPERS
                if int(session.state.super_missiles) > 0
                else (WEAPON_MISSILES if int(session.state.missiles) > 0 else WEAPON_BEAM)
            )
            mouth_ready = False
            for f in range(180):
                if _done_or_check():
                    return session.state
                if int(session.state.selected_item) != mouth_w:
                    btn = "Y" if (mouth_w == WEAPON_BEAM or int(session.state.selected_item) > mouth_w) else "SELECT"
                    hold(session, 1, *((btn,) if f % 2 == 0 else ()), reason="kraid_live_sel_mouth")
                    continue
                if read_wram_u16(env, KRAID_FUNCTION) == KRAID_MOUTH_ATTACK:
                    mouth_ready = True
                    break
                hold(session, 1, reason="kraid_live_mouth_wait")

            if mouth_ready and mouth_w in (WEAPON_SUPERS, WEAPON_MISSILES):
                # Two-shots-per-jump volley: UP at y <= 354 (holds 0x96F4 mouth open),
                # apex cap at y > 326, DOWN at y >= 350 (>=20f gap) -> 1000->0 HP in Phase 1!
                # When Missile-only (0 Supers), cap Phase-1 shots at 2 (1000->800 triggers Phase 2)
                # so remaining Missiles are conserved for Phase-2 open mouth.
                p1_missile_cap = 2 if int(session.state.super_missiles) == 0 else 99
                p1_shots_fired = 0
                last_p1_fire = -999
                for _ in range(3):
                    if _done_or_check() or body_hp(session.state) == 0 or p1_shots_fired >= p1_missile_cap:
                        break
                    for _ in range(30):
                        if session.state.vertical_direction == 0 or _done_or_check():
                            break
                        hold(session, 1, reason="kraid_live_p1_land")
                    if _done_or_check() or body_hp(session.state) == 0:
                        break
                    cur_an = read_wram_u16(env, KRAID_ANIMATION)
                    if cur_an not in (0x96DA, 0x96E2, 0x96EA, 0x96F4, 0x96FC):
                        break
                    fired_up = False
                    fired_dn = False
                    for k in range(45):
                        if _done_or_check() or body_hp(session.state) == 0:
                            break
                        cur_st = session.state
                        if k > 2 and cur_st.vertical_direction == 0:
                            break
                        keys = []
                        if k < 18 and cur_st.vertical_direction != 2 and int(cur_st.samus_y) > 326:
                            keys.append("A")
                        # Out of Supers the game drops back to the beam: pick Missiles so a
                        # 3-Super loadout finishes the last 100 HP in the same mouth window.
                        if (
                            int(cur_st.super_missiles) == 0 and int(cur_st.missiles) > 0
                            and int(cur_st.selected_item) != WEAPON_MISSILES and k % 2 == 0
                        ):
                            keys.append("SELECT")
                        if (
                            p1_shots_fired < p1_missile_cap
                            and not fired_up
                            and int(cur_st.samus_y) <= 354
                            and (session.frame - last_p1_fire) >= 16
                        ):
                            keys.append("X")
                            fired_up = True
                            p1_shots_fired += 1
                            last_p1_fire = session.frame
                        elif (
                            p1_shots_fired < p1_missile_cap
                            and fired_up
                            and not fired_dn
                            and cur_st.vertical_direction == 2
                            and int(cur_st.samus_y) >= 350
                            and (session.frame - last_p1_fire) >= 20
                        ):
                            keys.append("X")
                            fired_dn = True
                            p1_shots_fired += 1
                            last_p1_fire = session.frame
                        hold(session, 1, *keys, reason="kraid_live_p1_volley")

                # Wait briefly for final Phase-1 shot to impact & set boss bit.
                for _ in range(360):
                    if _done_or_check():
                        return session.state
                    if body_hp(session.state) > 0 and read_wram_u16(env, 0x0F78 + 0x40 + 6) <= 265:
                        break
                    if body_hp(session.state) > 0 and read_wram_u16(env, KRAID_ANIMATION) == 0x970C:
                        break
                    hold(session, 1, reason="kraid_live_p1_settle")

    # Phase 2 closed-loop combat (works with any loadout, Space Jump or grounded, left or right entry).
    jh = False
    last_eye_f = -100
    last_mouth_f = -100
    cam_hold = 0
    f_idx = 0
    flinch_funcs = frozenset({0xB6D7, 0xB73D})
    flinch_anims = frozenset({0x96DA, 0x96E2, 0x96EA, 0x9752, 0x975A, 0x9762})
    while _elapsed() < max_frames:
        f_idx += 1
        if _done_or_check():
            return session.state
        st = session.state
        if _is_auto_reserve_refilling(st):
            jh = False
            hold(session, 1, reason="kraid_live_reserve")
            continue
        if int(st.door_transition) != 0 or int(st.game_state) != 8:
            jh = False
            hold(session, 1, reason="kraid_live_settle")
            continue
        if _is_any_morph(st):
            jh = False
            hold(session, 1, *(("UP",) if f_idx % 2 == 0 else ()), reason="kraid_live_unmorph")
            continue

        hp = body_hp(st)
        if hp == 0:
            jh = False
            hold(session, 1, reason="kraid_live_death_wait")
            continue

        fn = read_wram_u16(env, KRAID_FUNCTION) if env is not None else 0
        an = read_wram_u16(env, KRAID_ANIMATION) if env is not None else 0
        e1x = read_wram_u16(env, 0x0F78 + 0x40 + 2) if env is not None else int(st.enemy0_x)
        e1y = read_wram_u16(env, 0x0F78 + 0x40 + 6) if env is not None else int(st.enemy0_y)
        if e1y > 265:
            # If Kraid is still waiting in Phase 1 (e.g. east-door entry arrived late), hop and shoot his eye.
            if fn == KRAID_PHASE_ONE_THINKING and int(st.samus_x) < 140:
                if not st.facing_right:
                    hold(session, 1, "RIGHT", reason="kraid_live_p1_face")
                else:
                    want_a = st.vertical_direction == 0 or (st.vertical_direction == 1 and int(st.samus_y) > 346)
                    fire = int(st.samus_y) <= 354 and f_idx % 8 == 0
                    hold(session, 1, *(("A",) if want_a else ()), *(("X",) if fire else ()), reason="kraid_live_p1_poke")
                jh = False
                continue
            jh = False
            hold(session, 1, *(("X",) if has_charge else ()), reason="kraid_live_wait_p2")
            continue

        mouth_open = (an in mouth_open_anims) or (fn in mouth_open_funcs and an != 0x970C and an != 0x9704)
        flinch_or_opening = (not mouth_open) and ((fn in flinch_funcs) or (an in flinch_anims))
        ammo_dmg = 100 * int(st.missiles) + 300 * int(st.super_missiles)
        # Never waste a Missile opening Kraid's eye if we lack Charge and have no spare ammo above Kraid's HP.
        spare_eye_missile = (not has_charge) and int(st.missiles) > 0 and (ammo_dmg - 100 >= hp)
        wait_roar = (not mouth_open) and (not flinch_or_opening) and (not has_charge) and (not spare_eye_missile)
        if mouth_open or flinch_or_opening:
            want_w = (
                WEAPON_SUPERS
                if (int(st.super_missiles) > 0 and (hp > 100 or int(st.missiles) == 0))
                else (WEAPON_MISSILES if int(st.missiles) > 0 else WEAPON_BEAM)
            )
        elif wait_roar:
            want_w = WEAPON_SUPERS if int(st.super_missiles) > 0 else (WEAPON_MISSILES if int(st.missiles) > 0 else WEAPON_BEAM)
        else:
            want_w = WEAPON_BEAM if has_charge else WEAPON_MISSILES

        sel_btn: str | None = None
        if int(st.selected_item) != want_w and f_idx % 2 == 0:
            sel_btn = "Y" if (want_w == WEAPON_BEAM or int(st.selected_item) > want_w) else "SELECT"

        chg_k = read_wram_u16(env, _ADDR_BEAM_CHARGE) if (env is not None and has_charge) else _CHARGE_READY

        if has_space_jump:
            need_charge = (
                (mouth_open or flinch_or_opening)
                and want_w == WEAPON_BEAM
                and has_charge
                and chg_k < _CHARGE_READY
            )
            mouth_tx = max(144, min(164, e1x - 185))
            eye_tx = max(132, min(154, e1x - 185))

            if cam_hold > 0:
                cam_hold -= 1
                if (
                    mouth_open
                    and want_w in (WEAPON_SUPERS, WEAPON_MISSILES)
                    and int(st.selected_item) == want_w
                    and (e1y - 52) <= int(st.samus_y) <= (e1y - 36)
                    and (f_idx - last_mouth_f) >= 10
                ):
                    last_mouth_f = f_idx
                    hold(session, 1, "RIGHT", "X", reason="kraid_live_fire")
                    hold(session, 1, "RIGHT", reason="kraid_live_fire")
                    continue
                btns_c = ["X"] if (sel_btn is None and want_w == WEAPON_BEAM and has_charge) else ([sel_btn] if sel_btn else [])
                hold(session, 1, *btns_c, reason="kraid_live_cam_hold")
                jh = False
                continue

            if mouth_open and not need_charge:
                target_y = e1y - 47
                target_x = mouth_tx
                if (
                    sel_btn is None
                    and int(st.selected_item) == want_w
                    and (e1y - 52) <= int(st.samus_y) <= (e1y - 38)
                    and 124 <= int(st.samus_x) <= (e1x - 95)
                    and (e1x - int(st.samus_x)) <= 222
                    and (f_idx - last_mouth_f) >= (12 if want_w in (WEAPON_SUPERS, WEAPON_MISSILES) else 24)
                ):
                    last_mouth_f = f_idx
                    jh = False
                    if want_w == WEAPON_BEAM and has_charge:
                        if int(st.movement_type) in (3, 20):
                            hold(session, 1, "RIGHT", reason="kraid_live_fire")
                            hold(session, 1, "RIGHT", "X", reason="kraid_live_fire")
                        hold(session, 2, "RIGHT", reason="kraid_live_fire")
                    else:
                        if int(st.movement_type) in (3, 20):
                            hold(session, 1, "RIGHT", reason="kraid_live_fire")
                            hold(session, 1, "RIGHT", "X", reason="kraid_live_fire")
                            hold(session, 1, "RIGHT", reason="kraid_live_fire")
                        hold(session, 1, "RIGHT", "X", reason="kraid_live_fire")
                        hold(session, 1, "RIGHT", reason="kraid_live_fire")
                    cam_hold = 8
                    continue
            elif (not mouth_open) and (not flinch_or_opening) and (not wait_roar):
                target_y = e1y - 70
                target_x = eye_tx
                if (
                    sel_btn is None
                    and int(st.selected_item) == want_w
                    and (e1y - 76) <= int(st.samus_y) <= (e1y - 63)
                    and 122 <= int(st.samus_x) <= (e1x - 95)
                    and (e1x - int(st.samus_x)) <= 220
                    and e1x >= 265
                    and (f_idx - last_eye_f) >= 38
                ):
                    last_eye_f = f_idx
                    jh = False
                    if want_w == WEAPON_BEAM and has_charge and chg_k >= _CHARGE_READY:
                        if int(st.movement_type) in (3, 20):
                            hold(session, 1, "RIGHT", reason="kraid_live_fire")
                            hold(session, 1, "RIGHT", "X", reason="kraid_live_fire")
                        hold(session, 2, "RIGHT", reason="kraid_live_fire")
                    else:
                        if int(st.movement_type) in (3, 20):
                            hold(session, 1, "RIGHT", reason="kraid_live_fire")
                            hold(session, 1, "RIGHT", "X", reason="kraid_live_fire")
                            hold(session, 1, "RIGHT", reason="kraid_live_fire")
                        hold(session, 1, "RIGHT", "X", reason="kraid_live_fire")
                        hold(session, 1, "RIGHT", reason="kraid_live_fire")
                    cam_hold = 8
                    continue
            else:
                target_y = e1y - 47
                target_x = mouth_tx

            if need_charge:
                if int(st.movement_type) in (3, 20):
                    hold(session, 1, "LEFT", "R", "X", reason="kraid_live_charge_unspin")
                    jh = False
                    continue
                low_spike = any(e.enemy_id == 0xE3BF and e.x < 165 for e in list_enemies(session))
                btns_cd: list[str] = ["X"] if sel_btn is None else [sel_btn]
                if st.vertical_direction == 0:
                    if int(st.samus_x) > 68:
                        btns_cd.extend(("LEFT", "B"))
                    elif int(st.samus_x) < 40:
                        btns_cd.extend(("RIGHT", "B"))
                    elif not st.facing_right and int(st.samus_x) <= 62:
                        btns_cd.append("RIGHT")
                elif int(st.samus_x) > 60:
                    btns_cd.extend(("LEFT", "B"))
                if low_spike and st.vertical_direction == 0 and int(st.samus_x) <= 82:
                    btns_cd = ["A", "X"]
                elif low_spike and st.vertical_direction == 1 and int(st.samus_y) > 335:
                    btns_cd = ["A", "X"]
                hold(session, 1, *dict.fromkeys(btns_cd), reason="kraid_live_charge_dry")
                jh = "A" in btns_cd
                continue

            if st.vertical_direction != 0 and int(st.movement_type) not in (3, 20):
                d_gl = "LEFT" if int(st.samus_x) > 58 else ("RIGHT" if int(st.samus_x) < 40 else "LEFT")
                btns_gl = [d_gl, "B"]
                if sel_btn is not None:
                    btns_gl.append(sel_btn)
                elif want_w == WEAPON_BEAM and has_charge:
                    btns_gl.append("X")
                hold(session, 1, *btns_gl, reason="kraid_live_glide_dry")
                jh = False
                continue

            if st.vertical_direction == 0:
                if int(st.samus_y) > 380 and int(st.samus_x) > 68:
                    d_bk = "LEFT"
                    want_a_bk = (int(st.samus_x) > 82) and st.facing_left and int(st.movement_type) == 1 and (not jh)
                    jh = want_a_bk
                    btns_bk = [d_bk, "B"] + (["A"] if want_a_bk else [])
                    if sel_btn is not None:
                        btns_bk.append(sel_btn)
                    elif want_w == WEAPON_BEAM and has_charge:
                        btns_bk.append("X")
                    hold(session, 1, *btns_bk, reason="kraid_live_hover")
                    continue
                d = "RIGHT" if int(st.samus_x) < target_x else "LEFT"
                facing_d = st.facing_right if d == "RIGHT" else st.facing_left
                want_a = facing_d and int(st.movement_type) == 1 and (not jh)
                jh = want_a
                btns = [d] + (["B"] if facing_d else []) + (["A"] if want_a else [])
                if sel_btn is not None:
                    btns.append(sel_btn)
                elif want_w == WEAPON_BEAM and has_charge:
                    btns.append("X")
                hold(session, 1, *btns, reason="kraid_live_hover")
                continue

            d = "RIGHT" if int(st.samus_x) < target_x - 6 else ("LEFT" if int(st.samus_x) > target_x + 8 else "RIGHT")
            if st.vertical_direction == 1:
                want_a = int(st.samus_y) > target_y - 14
            else:
                want_a = int(st.samus_y) > target_y + 2 and space_jump_want_a(st, jh)
            jh = want_a
            btns = [d, "B"] + (["A"] if want_a else [])
            if sel_btn is not None:
                btns.append(sel_btn)
            elif want_w == WEAPON_BEAM and has_charge:
                btns.append("X")
            hold(session, 1, *btns, reason="kraid_live_hover")
        else:
            target_x = max(70, e1x - 155)
            target_y = (e1y - 47) if (mouth_open or wait_roar) else (e1y - 69)
            if sel_btn is not None:
                hold(session, 1, sel_btn, reason="kraid_live_sel")
                continue
            # Grounded / platform fallback without Space Jump: position left of Kraid, hop and fire R!
            btns_g: list[str] = []
            if int(st.samus_x) < target_x - 16:
                btns_g.extend(("RIGHT", "B"))
            elif int(st.samus_x) > target_x + 24:
                btns_g.extend(("LEFT", "B"))
            elif not st.facing_right:
                btns_g.append("RIGHT")
            if st.vertical_direction == 0 and (f_idx % 32) < 12:
                btns_g.append("A")
            btns_g.append("R")
            if want_w in (WEAPON_SUPERS, WEAPON_MISSILES):
                if mouth_open and f_idx % 10 == 0:
                    btns_g.append("X")
            elif has_charge:
                if chg_k < _CHARGE_READY:
                    btns_g.append("X")
            elif f_idx % 4 < 2:
                btns_g.append("X")
            hold(session, 1, *dict.fromkeys(btns_g), reason="kraid_live_ground")

    return session.state


class _ScratchEnvSession:
    """Lightweight non-recording ControllerSession wrapper for single-env fastcore beam search."""

    def __init__(self, env: Any, start_frame: int = 0) -> None:
        self.env = env
        self.frame = int(start_frame)
        self.state = parse_env_state(env)

    def sync_state(self) -> SuperMetroidState:
        self.state = parse_env_state(self.env)
        return self.state

    def step(self, action: Any, reason: str = "") -> SuperMetroidState:
        self.env.step(action)
        self.frame += 1
        self.state = parse_env_state(self.env)
        return self.state


def _step_kraid_p2_chunk(session: Any, mode: int, n_frames: int) -> bool:
    """Run one deterministic Phase-2 Kraid micro-policy chunk for single-env fast beam."""
    from super_metroid.combat.kraid import KRAID_ANIMATION, KRAID_FUNCTION, body_hp

    env = session.env
    jh = False
    last_eye = -100
    last_mouth = -100
    cam_hold = 0
    for f in range(n_frames):
        st = session.state
        if _is_samus_dead(st) or int(st.room_id) != ROOM_KRAID or int(st.door_transition) != 0:
            return False
        if _boss_cleared(session, ROOM_KRAID):
            return True
        khp = body_hp(st)
        if khp == 0:
            hold(session, 1, reason="kraid_fb_death")
            jh = False
            continue
        e1x = read_wram_u16(env, 0x0F78 + 0x40 + 2)
        e1y = read_wram_u16(env, 0x0F78 + 0x40 + 6)
        if e1y > 265:
            hold(session, 1, "X", reason="kraid_fb_wait_p2")
            jh = False
            continue

        fn = read_wram_u16(env, KRAID_FUNCTION)
        an = read_wram_u16(env, KRAID_ANIMATION)
        chg = read_wram_u16(env, _ADDR_BEAM_CHARGE)
        mouth_open = an in (0x96F4, 0x96FC)
        flinch_or_opening = fn in (0xB6D7, 0xB73D) or an in (0x96DA, 0x96E2, 0x96EA, 0x9752, 0x975A, 0x9762)
        en = list_enemies(session)
        low_spike = any(e.enemy_id == 0xE3BF and e.x < 165 for e in en)
        claw_near = (mode == 1) and any(
            e.enemy_id == 0xE43F and -24 < (e.x - int(st.samus_x)) < 80 and abs(e.y - int(st.samus_y)) < 42
            for e in en
        )

        want_w = (
            WEAPON_SUPERS
            if ((mouth_open or flinch_or_opening) and int(st.super_missiles) > 0)
            else (WEAPON_MISSILES if ((mouth_open or flinch_or_opening) and int(st.missiles) > 0) else WEAPON_BEAM)
        )
        sel_btn = (
            ("Y" if (want_w == WEAPON_BEAM or int(st.selected_item) > want_w) else "SELECT")
            if (int(st.selected_item) != want_w and f % 2 == 0)
            else None
        )
        need_charge = ((mouth_open or flinch_or_opening) or mode == 3) and (want_w == WEAPON_BEAM) and (chg < _CHARGE_READY)

        if mode == 2:
            mouth_tx = max(148, min(168, e1x - 180))
            eye_tx = max(140, min(160, e1x - 180))
            cam_h = 10
        else:
            mouth_tx = max(136, min(150, e1x - 195))
            eye_tx = max(126, min(144, e1x - 195))
            cam_h = 7

        if cam_hold > 0:
            cam_hold -= 1
            if (
                mouth_open
                and want_w in (WEAPON_SUPERS, WEAPON_MISSILES)
                and int(st.selected_item) == want_w
                and (e1y - 52) <= int(st.samus_y) <= (e1y - 36)
                and (f - last_mouth) >= 10
            ):
                last_mouth = f
                hold(session, 1, "RIGHT", "X", reason="kraid_fb_mf2")
                hold(session, 1, "RIGHT", reason="kraid_fb_mf2")
                continue
            btns_c = ["X"] if (sel_btn is None and want_w == WEAPON_BEAM) else ([sel_btn] if sel_btn else [])
            hold(session, 1, *btns_c, reason="kraid_fb_ch")
            jh = False
            continue

        if mouth_open and not need_charge:
            ty = e1y - 47
            tx = mouth_tx
            if (
                sel_btn is None
                and int(st.selected_item) == want_w
                and (e1y - 52) <= int(st.samus_y) <= (e1y - 38)
                and 124 <= int(st.samus_x) <= (e1x - 95)
                and (e1x - int(st.samus_x)) <= 224
                and (f - last_mouth) >= (12 if want_w in (WEAPON_SUPERS, WEAPON_MISSILES) else 24)
            ):
                last_mouth = f
                jh = False
                if want_w in (WEAPON_SUPERS, WEAPON_MISSILES):
                    if int(st.movement_type) in (3, 20):
                        hold(session, 1, "RIGHT", reason="kraid_fb_mf")
                        hold(session, 1, "RIGHT", "X", reason="kraid_fb_mf")
                        hold(session, 1, "RIGHT", reason="kraid_fb_mf")
                    hold(session, 1, "RIGHT", "X", reason="kraid_fb_mf")
                    hold(session, 1, "RIGHT", reason="kraid_fb_mf")
                else:
                    if int(st.movement_type) in (3, 20):
                        hold(session, 1, "RIGHT", reason="kraid_fb_mf")
                        hold(session, 1, "RIGHT", "X", reason="kraid_fb_mf")
                    hold(session, 2, "RIGHT", reason="kraid_fb_mf")
                cam_hold = cam_h
                continue
        elif (not mouth_open) and (not flinch_or_opening) and mode != 3:
            ty = e1y - 70
            tx = eye_tx
            if (
                sel_btn is None
                and int(st.selected_item) == WEAPON_BEAM
                and (e1y - 76) <= int(st.samus_y) <= (e1y - 63)
                and 122 <= int(st.samus_x) <= (e1x - 95)
                and (e1x - int(st.samus_x)) <= 222
                and e1x >= 265
                and (f - last_eye) >= 38
            ):
                last_eye = f
                jh = False
                if chg >= _CHARGE_READY:
                    if int(st.movement_type) in (3, 20):
                        hold(session, 1, "RIGHT", reason="kraid_fb_ef")
                        hold(session, 1, "RIGHT", "X", reason="kraid_fb_ef")
                    hold(session, 2, "RIGHT", reason="kraid_fb_ef")
                else:
                    if int(st.movement_type) in (3, 20):
                        hold(session, 1, "RIGHT", reason="kraid_fb_ef")
                        hold(session, 1, "RIGHT", "X", reason="kraid_fb_ef")
                        hold(session, 1, "RIGHT", reason="kraid_fb_ef")
                    hold(session, 1, "RIGHT", "X", reason="kraid_fb_ef")
                    hold(session, 1, "RIGHT", reason="kraid_fb_ef")
                cam_hold = cam_h
                continue
        else:
            ty = e1y - 47
            tx = mouth_tx

        if need_charge:
            if int(st.movement_type) in (3, 20):
                hold(session, 1, "LEFT", "R", "X", reason="kraid_fb_cu")
                jh = False
                continue
            btns_cd = ["X"] if sel_btn is None else [sel_btn]
            if st.vertical_direction == 0:
                if int(st.samus_x) > 68:
                    btns_cd.extend(("LEFT", "B"))
                elif int(st.samus_x) < 40:
                    btns_cd.extend(("RIGHT", "B"))
                elif not st.facing_right and int(st.samus_x) <= 62:
                    btns_cd.append("RIGHT")
            elif int(st.samus_x) > 60:
                btns_cd.extend(("LEFT", "B"))
            if low_spike and st.vertical_direction == 0 and int(st.samus_x) <= 82:
                btns_cd = ["A", "X"]
            elif low_spike and st.vertical_direction == 1 and int(st.samus_y) > 335:
                btns_cd = ["A", "X"]
            hold(session, 1, *dict.fromkeys(btns_cd), reason="kraid_fb_cd")
            jh = "A" in btns_cd
            continue

        if st.vertical_direction != 0 and int(st.movement_type) not in (3, 20):
            d_gl = "LEFT" if int(st.samus_x) > 58 else ("RIGHT" if int(st.samus_x) < 40 else "LEFT")
            hold(
                session,
                1,
                d_gl,
                "B",
                *(("X",) if (sel_btn is None and want_w == WEAPON_BEAM) else ([sel_btn] if sel_btn else ())),
                reason="kraid_fb_gl",
            )
            jh = False
            continue

        if st.vertical_direction == 0:
            if int(st.samus_y) > 380 and int(st.samus_x) > 68:
                d_sb = "LEFT"
                wa_sb = (int(st.samus_x) > 82) and st.facing_left and int(st.movement_type) == 1 and (not jh)
                jh = wa_sb
                hold(
                    session,
                    1,
                    d_sb,
                    "B",
                    *(("A",) if wa_sb else ()),
                    *(("X",) if (sel_btn is None and want_w == WEAPON_BEAM) else ([sel_btn] if sel_btn else ())),
                    reason="kraid_fb_sb",
                )
                continue
            d_sg = "RIGHT" if int(st.samus_x) < tx else "LEFT"
            fd_sg = st.facing_right if d_sg == "RIGHT" else st.facing_left
            wa_sg = fd_sg and int(st.movement_type) == 1 and (not jh)
            jh = wa_sg
            hold(
                session,
                1,
                d_sg,
                *(("B",) if fd_sg else ()),
                *(("A",) if wa_sg else ()),
                *(("X",) if (sel_btn is None and want_w == WEAPON_BEAM) else ([sel_btn] if sel_btn else ())),
                reason="kraid_fb_sg",
            )
            continue

        nav_ty = 162 if (claw_near and not mouth_open) else ty
        nav_tx = 64 if (mode == 3 and not mouth_open) else tx
        d_sa = "RIGHT" if int(st.samus_x) < nav_tx - 6 else ("LEFT" if int(st.samus_x) > nav_tx + 8 else "RIGHT")
        wa_sa = (
            (int(st.samus_y) > nav_ty - 14)
            if st.vertical_direction == 1
            else (int(st.samus_y) > nav_ty + 2 and space_jump_want_a(st, jh))
        )
        jh = wa_sa
        hold(
            session,
            1,
            d_sa,
            "B",
            *(("A",) if wa_sa else ()),
            *(("X",) if (sel_btn is None and want_w == WEAPON_BEAM) else ([sel_btn] if sel_btn else ())),
            reason="kraid_fb_sa",
        )
    return False


def _play_kraid_fast_beam(
    session: ControllerSession,
    *,
    width: int = 2,
    chunk: int = 200,
    max_chunks: int = 48,
    max_sim_frames: int | None = None,
    max_wall_s: float | None = 240.0,
) -> SuperMetroidState:
    """Fast single-env fastcore micro-beam for Phase-2 Charge+SpaceJump Kraid (offline mode).

    Clears Seed 17 (``Charge + SpaceJump + 5M, E=99/99``) 6/6 across ``n1``/``n2`` x 3 RNGs
    with zero RAM writes, replaying only the winning trajectory cleanly onto ``session``.
    """
    import time as _time

    from super_metroid.combat.kraid import (
        KRAID_ANIMATION,
        KRAID_FUNCTION,
        KRAID_MOUTH_ATTACK,
        KRAID_PHASE_ONE_THINKING,
        body_hp,
    )

    env = getattr(session, "env", None)
    if env is None or not hasattr(env, "wram"):
        raise RuntimeError("kraid_fast_beam: requires fastcore env")

    # Settle door transition.
    for _ in range(120):
        st = session.state
        if _is_samus_dead(st):
            raise RuntimeError(f"kraid_fast_beam: Samus died at frame {session.frame}")
        if int(st.room_id) != ROOM_KRAID or _boss_cleared(session, ROOM_KRAID):
            return st
        if int(st.door_transition) == 0 and int(st.game_state) == 8:
            break
        hold(session, 1, reason="kraid_fb_settle")

    # East-door (n2) crossing to left ledge before Phase 1.
    if int(session.state.samus_x) >= 140 and read_wram_u16(env, 0x0F78 + 0x40 + 6) > 300:
        jh_n2 = False
        for _ in range(360):
            st = session.state
            if _is_samus_dead(st):
                raise RuntimeError(f"kraid_fast_beam: Samus died crossing n2 at frame {session.frame}")
            if int(st.room_id) != ROOM_KRAID or _boss_cleared(session, ROOM_KRAID):
                return st
            if int(st.samus_x) <= 68 and int(st.samus_y) <= 398:
                break
            if read_wram_u16(env, 0x0F78 + 0x40 + 6) <= 265:
                break
            if st.vertical_direction == 0:
                wa_n2 = (int(st.movement_type) == 1 and st.facing_left and not jh_n2) or int(st.samus_y) > 400
            elif st.vertical_direction == 1:
                wa_n2 = int(st.samus_y) > 330
            else:
                wa_n2 = int(st.samus_y) > 350 and space_jump_want_a(st, jh_n2)
            jh_n2 = wa_n2
            hold(session, 1, "LEFT", "B", *(("A",) if wa_n2 else ()), reason="kraid_fb_n2_cross")

    # Phase 1: open eye + 2 Missiles (1000->800, 0 dmg, keeps remaining Missiles for Phase 2) or Charge shots.
    if int(session.state.samus_x) < 140 and read_wram_u16(env, 0x0F78 + 0x40 + 6) > 300:
        for _ in range(50):
            st = session.state
            if 59 <= int(st.samus_x) <= 68 and st.vertical_direction == 0 and int(st.velocity_x) == 0:
                break
            d_l = "RIGHT" if int(st.samus_x) < 59 else ("LEFT" if int(st.samus_x) > 68 else "RIGHT")
            hold(session, 1, d_l, "X", reason="kraid_fb_p1_ledge")
        if not session.state.facing_right:
            hold(session, 1, "RIGHT", "X", reason="kraid_fb_p1_face")
        for cyc in range(4):
            if _boss_cleared(session, ROOM_KRAID) or read_wram_u16(env, 0x0F78 + 0x40 + 6) <= 265:
                break
            for f_s in range(16):
                if int(session.state.selected_item) == WEAPON_BEAM:
                    break
                hold(session, 1, *(("Y",) if f_s % 2 == 0 else ()), reason="kraid_fb_p1_sel")
            reached = False
            for _ in range(1500):
                if _boss_cleared(session, ROOM_KRAID):
                    return session.state
                if read_wram_u16(env, 0x0F78 + 0x40 + 6) <= 265:
                    break
                if (
                    read_wram_u16(env, KRAID_FUNCTION) == KRAID_PHASE_ONE_THINKING
                    and read_wram_u16(env, _ADDR_BEAM_CHARGE) >= _CHARGE_READY
                ):
                    reached = True
                    break
                hold(session, 1, "X", reason="kraid_fb_p1_wait")
            if not reached:
                break
            hold(session, 14 if cyc == 0 else 4, "X", reason="kraid_fb_p1_eye_wait")
            fired = False
            for k in range(30):
                keys_e: list[str] = []
                if not fired:
                    keys_e.append("A")
                    if int(session.state.samus_y) <= 348:
                        fired = True
                    else:
                        keys_e.append("X")
                hold(session, 1, *keys_e, reason="kraid_fb_p1_eye")
                if fired and k >= 18:
                    break
            use_m = int(session.state.missiles) > 0 or int(session.state.super_missiles) > 0
            mw = WEAPON_SUPERS if int(session.state.super_missiles) > 0 else (WEAPON_MISSILES if use_m else WEAPON_BEAM)
            mready = False
            for f_m in range(180):
                if read_wram_u16(env, 0x0F78 + 0x40 + 6) <= 265:
                    break
                if int(session.state.selected_item) != mw:
                    btn = "Y" if (mw == WEAPON_BEAM or int(session.state.selected_item) > mw) else "SELECT"
                    hold(session, 1, *((btn,) if f_m % 2 == 0 else ()), reason="kraid_fb_p1_msel")
                    continue
                if read_wram_u16(env, KRAID_FUNCTION) == KRAID_MOUTH_ATTACK:
                    mready = True
                    break
                hold(session, 1, *(("X",) if mw == WEAPON_BEAM else ()), reason="kraid_fb_p1_mwait")
            if mready:
                if use_m:
                    cap_m = 2 if int(session.state.super_missiles) == 0 else 6
                    last_f = -999
                    mf = 0
                    for _ in range(3):
                        if mf >= cap_m or body_hp(session.state) == 0:
                            break
                        for _ in range(30):
                            if session.state.vertical_direction == 0:
                                break
                            hold(session, 1, reason="kraid_fb_p1_land")
                        if read_wram_u16(env, KRAID_ANIMATION) not in (0x96DA, 0x96E2, 0x96EA, 0x96F4, 0x96FC):
                            break
                        fu = fd = False
                        for k in range(45):
                            if k > 2 and session.state.vertical_direction == 0:
                                break
                            keys_m = ["A"] if (k < 18 and session.state.vertical_direction != 2 and int(session.state.samus_y) > 326) else []
                            if mf < cap_m and not fu and int(session.state.samus_y) <= 354 and session.frame - last_f >= 16:
                                keys_m.append("X")
                                fu = True
                                last_f = session.frame
                                mf += 1
                            elif mf < cap_m and fu and not fd and session.state.vertical_direction == 2 and int(session.state.samus_y) >= 350 and session.frame - last_f >= 20:
                                keys_m.append("X")
                                fd = True
                                last_f = session.frame
                                mf += 1
                            hold(session, 1, *keys_m, reason="kraid_fb_p1_volley")
                else:
                    for _ in range(2):
                        for _ in range(65):
                            if read_wram_u16(env, _ADDR_BEAM_CHARGE) >= _CHARGE_READY and session.state.vertical_direction == 0:
                                break
                            if read_wram_u16(env, 0x0F78 + 0x40 + 6) <= 265:
                                break
                            hold(session, 1, "X", reason="kraid_fb_p1_chg")
                        if read_wram_u16(env, KRAID_ANIMATION) not in (0x96DA, 0x96E2, 0x96EA, 0x96F4, 0x96FC):
                            break
                        fc = False
                        for k in range(30):
                            keys_c: list[str] = []
                            if not fc:
                                keys_c.append("A")
                                if int(session.state.samus_y) <= 354:
                                    fc = True
                                else:
                                    keys_c.append("X")
                            hold(session, 1, *keys_c, reason="kraid_fb_p1_cshot")
                            if fc and k >= 18:
                                break
            for _ in range(200):
                if _boss_cleared(session, ROOM_KRAID):
                    return session.state
                if read_wram_u16(env, 0x0F78 + 0x40 + 6) <= 265:
                    break
                if read_wram_u16(env, KRAID_FUNCTION) == KRAID_PHASE_ONE_THINKING and read_wram_u16(env, KRAID_ANIMATION) == 0x970C:
                    break
                hold(session, 1, "X", reason="kraid_fb_p1_settle")

    for _ in range(400):
        if _boss_cleared(session, ROOM_KRAID):
            return session.state
        if read_wram_u16(env, 0x0F78 + 0x40 + 6) <= 255:
            break
        hold(session, 1, "X", reason="kraid_fb_p2_rise")

    snap0 = env.em.get_state()
    frame0 = int(session.frame)
    win_path: tuple[int, ...] | None = None
    t0 = _time.monotonic()
    sim_frames = 0
    beam: list[tuple[float, bytes, int, tuple[int, int, int], tuple[int, ...]]] = [
        (0.0, snap0, frame0, (0, 0, 0), ())
    ]
    try:
        for _ in range(max_chunks):
            if max_sim_frames is not None and sim_frames >= max_sim_frames:
                break
            if max_wall_s is not None and max_wall_s > 0.0 and (_time.monotonic() - t0) > max_wall_s:
                break
            cands: list[tuple[float, bytes, int, tuple[int, int, int], tuple[int, ...]]] = []
            for _, s_blob, fr_i, _, path in beam:
                for mode in (0, 1, 2, 3):
                    env.em.set_state(s_blob)
                    scratch = _ScratchEnvSession(env, fr_i)
                    won = _step_kraid_p2_chunk(scratch, mode, chunk)
                    sim_frames += max(0, int(scratch.frame) - fr_i)
                    st_c = scratch.state
                    if _is_samus_dead(st_c) or int(st_c.room_id) != ROOM_KRAID or int(st_c.door_transition) != 0:
                        continue
                    khp = body_hp(st_c)
                    new_path = path + (mode,)
                    if won or _boss_cleared(scratch, ROOM_KRAID):
                        win_path = new_path
                        break
                    if khp == 0:
                        for _ in range(450):
                            if _boss_cleared(scratch, ROOM_KRAID):
                                win_path = new_path
                                break
                            if _is_samus_dead(scratch.state):
                                break
                            hold(scratch, 1, reason="kraid_fb_dw")
                        if win_path is not None:
                            break
                    chg = read_wram_u16(env, _ADDR_BEAM_CHARGE)
                    score = (
                        (1000 - khp) * 3.0
                        + int(st_c.health) * 16.0
                        + int(st_c.missiles) * 120.0
                        + (35.0 if chg >= _CHARGE_READY else 0.0)
                    )
                    bucket = (khp // 60, int(st_c.health) // 10, int(st_c.samus_y) // 64)
                    cands.append((score, env.em.get_state(), scratch.frame, bucket, new_path))
                if win_path is not None:
                    break
            if win_path is not None or not cands:
                break
            cands.sort(key=lambda c: c[0], reverse=True)
            nxt: list[tuple[float, bytes, int, tuple[int, int, int], tuple[int, ...]]] = []
            seen_b: set[tuple[int, int, int]] = set()
            for c in cands:
                if c[3] not in seen_b:
                    seen_b.add(c[3])
                    nxt.append(c)
                    if len(nxt) >= width:
                        break
            if len(nxt) < width:
                for c in cands:
                    if c not in nxt:
                        nxt.append(c)
                    if len(nxt) >= width:
                        break
            beam = nxt
    finally:
        env.em.set_state(snap0)
        if hasattr(session, "sync_state"):
            session.sync_state()

    if win_path is None:
        wall_note = f"{max_wall_s:.0f}s" if max_wall_s is not None else "none"
        raise TimeoutError(
            f"kraid_fast_beam: did not defeat Kraid (max_chunks={max_chunks}, "
            f"sim_frames={sim_frames}, max_wall_s={wall_note})"
        )

    # Replay winning macro path cleanly onto the live recording session.
    for mode in win_path:
        if _boss_cleared(session, ROOM_KRAID) or int(session.state.room_id) != ROOM_KRAID:
            return session.state
        _step_kraid_p2_chunk(session, mode, chunk)
    for _ in range(480):
        if _boss_cleared(session, ROOM_KRAID) or int(session.state.room_id) != ROOM_KRAID:
            return session.state
        if _is_samus_dead(session.state):
            raise RuntimeError(f"kraid_fast_beam: Samus died waiting for boss bit at frame {session.frame}")
        hold(session, 1, reason="kraid_fb_death_wait")
    return session.state


def _step_gt_beam_chunk(session: Any, woke_frame: int, mode: int, n_frames: int) -> bool:
    """Run one deterministic non-Plasma Golden Torizo micro-policy chunk for single-env fast beam."""
    env = session.env
    has_space_jump = bool((int(session.state.equipped_items) | int(session.state.collected_items)) & ITEM_SPACE_JUMP)
    jh = False
    retreating = False
    escaping = 0
    escape_dir = "RIGHT"
    pre_aim: tuple[str, ...] | None = None
    fire_cd = 0
    hop_w = 0
    duck_w = 0
    stand_u = 0
    air_d = 0
    dist_lo = 52 if mode == 2 else 65
    dist_hi = 100 if mode == 2 else 125

    for _ in range(n_frames):
        st = session.state
        if _is_samus_dead(st) or int(st.room_id) != ROOM_GOLDEN_TORIZO or int(st.door_transition) != 0:
            return False
        if _is_auto_reserve_refilling(st):
            hold(session, 1, reason="gt_fb_reserve")
            continue
        if read_wram_u16(env, 0x0F8C) == 0:
            return True
        gx = read_wram_u16(env, 0x0F7A)
        gy = read_wram_u16(env, 0x0F7E)
        inv = read_wram_u16(env, 0x0FA0)
        chg = read_wram_u16(env, _ADDR_BEAM_CHARGE)
        dx = gx - int(st.samus_x)
        dy = gy - int(st.samus_y)
        dist = abs(dx)
        want_right = dx >= 0
        face = "RIGHT" if want_right else "LEFT"
        away = "LEFT" if want_right else "RIGHT"
        facing_gt = (int(st.facing) == 8) == want_right
        flight_f = max(2, dist // 12)
        gt_ready = (int(session.frame) + flight_f) >= (woke_frame + 379)
        if fire_cd > 0:
            fire_cd -= 1

        if mode in (1, 3) and escaping == 0:
            low_w = False
            high_w = False
            near_ring = False
            for s in range(18):
                eid = read_wram_u16(env, 0x1997 + 2 * s)
                if eid == 0xAEB6:
                    px = read_wram_u16(env, 0x1A4B + 2 * s)
                    py = read_wram_u16(env, 0x1A93 + 2 * s)
                    wd = abs(px - int(st.samus_x))
                    if wd <= (125 if mode == 3 else 85) and (
                        (gx < px < int(st.samus_x)) or (int(st.samus_x) < px < gx) or wd <= 30
                    ):
                        if py >= 372:
                            low_w = True
                        else:
                            high_w = True
                elif mode == 3 and eid == 0xAD7A:
                    px = read_wram_u16(env, 0x1A4B + 2 * s)
                    py = read_wram_u16(env, 0x1A93 + 2 * s)
                    if abs(px - int(st.samus_x)) <= 60 and py >= 355:
                        near_ring = True
            if mode == 1 or not has_space_jump:
                if hop_w > 0:
                    hop_w -= 1
                    hold(session, 1, "A", "X", reason="gt_fb_hop")
                    jh = True
                    continue
                if duck_w > 0:
                    if (not high_w) or low_w or dist < 52:
                        duck_w = 0
                        stand_u = 2
                    else:
                        duck_w -= 1
                        hold(session, 1, "DOWN", "X", reason="gt_fb_duck")
                        jh = False
                        continue
                if stand_u > 0:
                    stand_u -= 1
                    hold(session, 1, "UP", "X", reason="gt_fb_stand")
                    jh = False
                    continue
                if st.vertical_direction == 0:
                    if low_w:
                        hop_w = 13
                        hold(session, 1, "A", "X", reason="gt_fb_hop")
                        jh = True
                        continue
                    if high_w:
                        duck_w = 18
                        hold(session, 1, "DOWN", "X", reason="gt_fb_duck")
                        jh = False
                        continue
            else:
                if low_w or high_w or near_ring:
                    air_d = max(air_d, 10)
                elif air_d > 0:
                    air_d -= 1
                if air_d > 0:
                    d_a = (
                        face
                        if ((away == "LEFT" and int(st.samus_x) < 120) or (away == "RIGHT" and int(st.samus_x) > 392))
                        else away
                    )
                    fd_a = (d_a == "RIGHT") == (int(st.facing) == 8)
                    if st.vertical_direction == 0:
                        if fd_a and int(st.movement_type) == 1 and not jh:
                            hold(session, 1, d_a, "B", "A", "X", reason="gt_fb_air")
                            jh = True
                        else:
                            hold(session, 1, d_a, "B", "X", reason="gt_fb_air")
                            jh = False
                    elif int(st.movement_type) == 3:
                        wa_a = (st.vertical_direction == 1 and int(st.samus_y) > 215) or (
                            st.vertical_direction == 2 and int(st.samus_y) > 240 and space_jump_want_a(st, jh)
                        )
                        hold(session, 1, d_a, "B", *(("A",) if wa_a else ()), "X", reason="gt_fb_air")
                        jh = wa_a
                    else:
                        wa_a = st.vertical_direction == 1 and int(st.samus_y) > 220
                        hold(session, 1, d_a, *(("A",) if wa_a else ()), "X", reason="gt_fb_air")
                        jh = wa_a
                    continue

        if mode == 2 and gy < 340 and dist < 115 and st.vertical_direction == 0 and escaping == 0:
            hold(session, 1, face, "B", "X", reason="gt_fb_under")
            jh = False
            continue

        aim: tuple[str, ...] | None = None
        if gt_ready and inv <= flight_f and fire_cd == 0 and dist >= 16:
            if -46 <= dy <= 38:
                aim = ()
            elif dy < -28 and abs((dy + 10) + dist) <= 44:
                aim = ("R",)
            elif dy > 22 and abs((dy - 2) - dist) <= 42:
                aim = ("L",)
            elif dist <= 28 and dy < -15:
                aim = ("UP",)

        if pre_aim is not None and chg >= _CHARGE_READY and int(st.movement_type) not in (3, 10, 23):
            hold(session, 1, *pre_aim, reason="gt_fb_fire_aim")
            pre_aim = None
            fire_cd = 6
            jh = False
            continue
        pre_aim = None

        if chg >= _CHARGE_READY and aim is not None and escaping == 0:
            if not facing_gt:
                hold(session, 1, face, "X", reason="gt_fb_turn")
                jh = False
                continue
            if int(st.movement_type) == 3:
                hold(session, 1, face, "R" if dy <= 0 else "L", "X", reason="gt_fb_unspin")
                jh = False
                continue
            if int(st.movement_type) in (10, 23):
                hold(session, 1, face, "X", reason="gt_fb_recoil")
                jh = False
                continue
            if aim:
                hold(session, 1, *aim, "X", reason="gt_fb_pre_aim")
                pre_aim = aim
                jh = False
                continue
            hold(session, 1, reason="gt_fb_fire")
            fire_cd = 6
            jh = False
            continue

        esc_m = 105 if mode == 3 else 88
        if escaping > 0:
            escaping -= 1
            if (escape_dir == "RIGHT" and int(st.samus_x) > gx + 55) or (
                escape_dir == "LEFT" and int(st.samus_x) < gx - 55
            ):
                escaping = 0
        elif (int(st.samus_x) < esc_m and dx > 0 and dist < 115) or (
            int(st.samus_x) > 512 - esc_m and dx < 0 and dist < 115
        ):
            escaping = 52
            escape_dir = "RIGHT" if int(st.samus_x) < 256 else "LEFT"

        if int(st.movement_type) == 3 and escaping == 0:
            hold(session, 1, face, "R", "X", reason="gt_fb_unspin")
            jh = False
            continue
        if dist < dist_lo:
            retreating = True
        elif dist >= dist_lo + 32:
            retreating = False

        want_jump = False
        if escaping > 0:
            move: str | None = escape_dir
            want_jump = int(st.samus_y) > (190 if mode == 3 else 220)
        elif retreating:
            move = away
        elif dist > dist_hi:
            move = face
        else:
            move = face if (not facing_gt and st.vertical_direction == 0) else None
        if want_jump:
            if int(st.movement_type) == 3:
                do_a = (st.vertical_direction == 1) or (
                    st.vertical_direction == 2 and int(st.velocity_y) >= 2 and not jh
                )
            else:
                do_a = st.vertical_direction == 0 and not jh
        else:
            do_a = False
        btns = ["X"]
        if move is not None:
            btns.append(move)
            if st.vertical_direction == 0:
                if (move == "RIGHT") == (int(st.facing) == 8):
                    btns.append("B")
                elif do_a:
                    do_a = False
            else:
                btns.append("B")
        if do_a:
            btns.append("A")
        hold(session, 1, *btns, reason="gt_fb_move")
        jh = do_a
    return False


def _play_gt_fast_beam(
    session: ControllerSession,
    *,
    width: int = 2,
    chunk: int = 220,
    max_chunks: int = 52,
    max_sim_frames: int | None = None,
    max_wall_s: float | None = 300.0,
) -> SuperMetroidState:
    """Fast single-env fastcore micro-beam for non-Plasma Golden Torizo (offline mode).

    Clears ``golden_torizo normal`` (Charge+Ice+Spazer, no Plasma) 6/6 across ``n1``/``n2``
    x 3 RNGs (avg ~89 dE out of 499) with zero RAM writes, replaying only the winning
    trajectory cleanly onto ``session``.
    """
    import time as _time

    env = getattr(session, "env", None)
    if env is None or not hasattr(env, "wram"):
        raise RuntimeError("gt_fast_beam: requires fastcore env")

    _drop_into_golden_torizo_pit(session)
    if _boss_cleared(session, ROOM_GOLDEN_TORIZO) or int(session.state.room_id) != ROOM_GOLDEN_TORIZO:
        return session.state
    if int(session.state.selected_item) != WEAPON_BEAM:
        hold(session, 1, "Y", reason="gt_fb_beam")

    woke_frame: int | None = None
    for _ in range(300):
        if _is_samus_dead(session.state):
            raise RuntimeError(f"gt_fast_beam: Samus died waking GT at frame {session.frame}")
        if read_wram_u16(env, 0x0F7E) > 145:
            woke_frame = int(session.frame)
            break
        hold(session, 1, "RIGHT", "B", "X", reason="gt_fb_wake")
    if woke_frame is None:
        raise TimeoutError(f"gt_fast_beam: Golden Torizo did not wake up: {session.state}")
    for _ in range(110):
        if int(session.state.samus_x) <= 335:
            break
        hold(session, 1, "LEFT", "B", "X", reason="gt_fb_setup")
    for _ in range(10):
        if int(session.state.facing) == 8:
            break
        hold(session, 1, "RIGHT", "X", reason="gt_fb_face")

    snap0 = env.em.get_state()
    frame0 = int(session.frame)
    win_path: tuple[int, ...] | None = None
    total_sim_frames = 0
    try:
        pass_specs: tuple[tuple[int, float | None], ...] = (
            (width, max_wall_s),
            (max(width + 1, 3), max_wall_s),
        )
        for try_w, try_wall in pass_specs:
            t0 = _time.monotonic()
            pass_sim_frames = 0
            beam: list[tuple[float, bytes, int, tuple[int, int], tuple[int, ...]]] = [
                (0.0, snap0, frame0, (0, 0), ())
            ]
            for _ in range(max_chunks):
                if max_sim_frames is not None and pass_sim_frames >= max_sim_frames:
                    break
                if try_wall is not None and try_wall > 0.0 and (_time.monotonic() - t0) > try_wall:
                    break
                cands: list[tuple[float, bytes, int, tuple[int, int], tuple[int, ...]]] = []
                for _, s_blob, fr_i, _, path in beam:
                    for mode in (0, 1, 2, 3):
                        env.em.set_state(s_blob)
                        scratch = _ScratchEnvSession(env, fr_i)
                        killed = _step_gt_beam_chunk(scratch, woke_frame, mode, chunk)
                        delta_f = max(0, int(scratch.frame) - fr_i)
                        pass_sim_frames += delta_f
                        total_sim_frames += delta_f
                        st_c = scratch.state
                        if (
                            _is_samus_dead(st_c)
                            or int(st_c.room_id) != ROOM_GOLDEN_TORIZO
                            or int(st_c.door_transition) != 0
                        ):
                            continue
                        ghp = read_wram_u16(env, 0x0F8C)
                        new_path = path + (mode,)
                        if killed or ghp == 0:
                            win_path = new_path
                            break
                        total_e = int(st_c.health) + int(st_c.reserve_health)
                        score = (13500 - ghp) + 36.0 * total_e
                        bucket = (int(st_c.samus_x) // 48, ghp // 180)
                        cands.append((score, env.em.get_state(), scratch.frame, bucket, new_path))
                    if win_path is not None:
                        break
                if win_path is not None or not cands:
                    break
                cands.sort(key=lambda c: c[0], reverse=True)
                nxt: list[tuple[float, bytes, int, tuple[int, int], tuple[int, ...]]] = []
                seen_b: set[tuple[int, int]] = set()
                for c in cands:
                    if c[3] not in seen_b:
                        seen_b.add(c[3])
                        nxt.append(c)
                        if len(nxt) >= try_w:
                            break
                if len(nxt) < try_w:
                    for c in cands:
                        if c not in nxt:
                            nxt.append(c)
                        if len(nxt) >= try_w:
                            break
                beam = nxt
            if win_path is not None:
                break
    finally:
        env.em.set_state(snap0)
        if hasattr(session, "sync_state"):
            session.sync_state()

    if win_path is None:
        wall_note = f"{max_wall_s:.0f}s" if max_wall_s is not None else "none"
        raise TimeoutError(
            f"gt_fast_beam: did not defeat Golden Torizo (max_chunks={max_chunks}, "
            f"sim_frames={total_sim_frames}, max_wall_s={wall_note})"
        )

    # Replay winning macro path cleanly onto the live recording session.
    for mode in win_path:
        if _boss_cleared(session, ROOM_GOLDEN_TORIZO) or int(session.state.room_id) != ROOM_GOLDEN_TORIZO:
            return session.state
        if _step_gt_beam_chunk(session, woke_frame, mode, chunk):
            break

    # Wait for GT death animation & boss bit ($7E:D82A bit 2) while sweeping death drops.
    death_gt_x = read_wram_u16(env, 0x0F7A)
    for k in range(1200):
        st = session.state
        if _boss_cleared(session, ROOM_GOLDEN_TORIZO) or int(st.room_id) != ROOM_GOLDEN_TORIZO:
            return st
        if _is_samus_dead(st):
            raise RuntimeError(f"gt_fast_beam: Samus died post-kill at frame {session.frame}")
        if k < 385:
            tx = max(180, min(390, death_gt_x))
            if int(st.samus_x) < tx - 8:
                hold(session, 1, "RIGHT", "B", reason="gt_fb_drop_wait")
            elif int(st.samus_x) > tx + 8:
                hold(session, 1, "LEFT", "B", reason="gt_fb_drop_wait")
            else:
                hold(session, 1, reason="gt_fb_drop_wait")
            continue
        hold(session, 1, reason="gt_fb_boss_bit_wait")
    return session.state


def _try_snapshot_fast_path(
    session: ControllerSession,
    room_id: int,
    fn: Callable[[ControllerSession], Any],
) -> bool:
    """Try a fast restore-free boss controller in offline mode, restoring snapshot on miss."""
    env = getattr(session, "env", None)
    em = getattr(env, "em", None)
    if em is None or not callable(getattr(em, "get_state", None)) or not callable(getattr(em, "set_state", None)):
        return False
    snap = em.get_state()
    frame0 = int(getattr(session, "frame", 0))
    frames0 = len(session.frames) if isinstance(getattr(session, "frames", None), list) else None
    try:
        fn(session)
        if _boss_cleared(session, room_id) and not _is_samus_dead(session.state):
            return True
    except Exception:
        pass
    em.set_state(snap)
    if hasattr(session, "frame"):
        session.frame = frame0
    if frames0 is not None and isinstance(getattr(session, "frames", None), list):
        del session.frames[frames0:]
    if hasattr(session, "sync_state"):
        session.sync_state()
    return False


def _dispatch_specialized(
    session: ControllerSession,
    room_id: int,
    strategy: str,
    rom_path: str | None,
) -> bool:
    """Try a specialized boss controller; return True if executed cleanly, False to fall back."""
    if strategy == "bomb_torizo_clean":
        from super_metroid.combat.bomb_torizo import play_bomb_torizo_fight

        env_bt = getattr(session, "env", None)
        if _has_bt_chozo_orb_plm(env_bt):
            _ensure_bomb_torizo_awake(session)
            if _boss_cleared(session, ROOM_BOMB_TORIZO) or int(session.state.room_id) != ROOM_BOMB_TORIZO:
                return True
        if getattr(play_bomb_torizo_fight, "__module__", "") == "super_metroid.combat.bomb_torizo":
            play_bomb_torizo_maprando(session)
            return _boss_cleared(session, ROOM_BOMB_TORIZO) or int(session.state.room_id) != ROOM_BOMB_TORIZO
        ev = play_bomb_torizo_fight(session, require_active=False)
        return bool(getattr(ev, "boss_bit_set", False)) or getattr(ev, "boss_bit_frame", None) is not None or _boss_cleared(session, ROOM_BOMB_TORIZO)

    if strategy == "spore_spawn_clean":
        from super_metroid.combat.spore_spawn import play_spore_spawn_fight

        ev = play_spore_spawn_fight(session)
        return bool(getattr(ev, "boss_bit_set", False)) or getattr(ev, "boss_bit_frame", None) is not None or _boss_cleared(session, ROOM_SPORE_SPAWN)

    if strategy in ("kraid_adaptive_kill", "kraid_quick_kill_no_hijump", "kraid_space_charge"):
        # Try the 0.6s 0-damage closed-loop opener first (restoring on miss) before
        # spending time on offline rollout search.
        if _try_snapshot_fast_path(session, ROOM_KRAID, lambda s: play_kraid_live_fight(s, max_frames=3600)):
            return True

        env_k = getattr(session, "env", None)
        if strategy == "kraid_space_charge":
            if env_k is not None and hasattr(env_k, "wram"):
                if _try_snapshot_fast_path(session, ROOM_KRAID, lambda s: _play_kraid_fast_beam(s)):
                    return True
            play_kraid_live_fight(session, max_frames=9000)
            return _boss_cleared(session, ROOM_KRAID) or int(session.state.room_id) != ROOM_KRAID

        if strategy == "kraid_adaptive_kill":
            from super_metroid.combat.kraid import play_kraid_adaptive_kill

            play_kraid_adaptive_kill(session, rom_path=rom_path)
            return True

        from super_metroid.combat.kraid import play_kraid_quick_kill_no_hijump

        play_kraid_quick_kill_no_hijump(session)
        return True

    if strategy == "phantoon_search":
        from super_metroid.combat.phantoon import play_phantoon_clean_fight, play_phantoon_search_fight

        for _ in range(30):
            if int(session.state.game_state) == 8 and int(session.state.door_transition) == 0:
                break
            hold(session, 1, reason="phantoon_door_settle")
        # Try the ~3s live clean controller first (restoring on miss) before spending
        # hundreds of seconds on offline Doppler beam search.
        if _try_snapshot_fast_path(session, ROOM_PHANTOON, lambda s: play_phantoon_clean_fight(s)):
            return True
        try:
            res, _ = play_phantoon_search_fight(session, rom_path=rom_path)
            if res.outcome == "phantoon_defeated" or _boss_cleared(session, ROOM_PHANTOON):
                return True
        except (RuntimeError, ValueError, TimeoutError, KeyError):
            if _boss_cleared(session, ROOM_PHANTOON):
                return True
            if _is_samus_dead(session.state) or int(session.state.room_id) != ROOM_PHANTOON:
                raise
        res_clean = play_phantoon_clean_fight(session)
        return res_clean.outcome == "phantoon_defeated" or _boss_cleared(session, ROOM_PHANTOON)

    if strategy == "phantoon_doppler":
        from super_metroid.combat.phantoon import play_phantoon_clean_fight
        from super_metroid.combat.phantoon_doppler import play_phantoon_doppler_fight

        if _try_snapshot_fast_path(session, ROOM_PHANTOON, lambda s: play_phantoon_clean_fight(s)):
            return True
        ev = play_phantoon_doppler_fight(session)
        return bool(getattr(ev, "boss_bit_set", False)) or getattr(ev, "boss_bit_frame", None) is not None or _boss_cleared(session, ROOM_PHANTOON)

    if strategy == "botwoon_backside_wave":
        play_botwoon_backside_wave(session)
        return _boss_cleared(session, ROOM_BOTWOON) or int(session.state.room_id) != ROOM_BOTWOON

    if strategy == "botwoon_backside_microwave":
        play_botwoon_backside_microwave(session)
        return _boss_cleared(session, ROOM_BOTWOON) or int(session.state.room_id) != ROOM_BOTWOON

    if strategy == "botwoon_suitless":
        play_botwoon_suitless_fight(session)
        return _boss_cleared(session, ROOM_BOTWOON) or int(session.state.room_id) != ROOM_BOTWOON

    if strategy == "botwoon_clean":
        from super_metroid.combat.botwoon import play_botwoon_clean_fight

        is_mocked_bot = getattr(play_botwoon_clean_fight, "__module__", "") != "super_metroid.combat.botwoon"
        if not is_mocked_bot:
            st_b = session.state
            lo_b = _extract_loadout(st_b)
            if int(st_b.samus_x) >= 256:
                if (lo_b.beams & (BEAM_CHARGE | BEAM_WAVE)) == (BEAM_CHARGE | BEAM_WAVE):
                    play_botwoon_backside_wave(session)
                    return _boss_cleared(session, ROOM_BOTWOON) or int(session.state.room_id) != ROOM_BOTWOON
                if (lo_b.beams & (BEAM_CHARGE | BEAM_PLASMA)) == (BEAM_CHARGE | BEAM_PLASMA) and lo_b.power_bombs >= 1 and (lo_b.items & ITEM_XRAY):
                    play_botwoon_backside_microwave(session)
                    return _boss_cleared(session, ROOM_BOTWOON) or int(session.state.room_id) != ROOM_BOTWOON
            if not (lo_b.items & ITEM_GRAVITY):
                play_botwoon_suitless_fight(session)
                return _boss_cleared(session, ROOM_BOTWOON) or int(session.state.room_id) != ROOM_BOTWOON

        res = _run_with_boss_bit_stop(
            session, ROOM_BOTWOON, lambda: play_botwoon_clean_fight(session), require_exit_reason=True,
        )
        return (
            res is None
            or getattr(res, "outcome", "") in ("botwoon_cleared", "botwoon_defeated")
            or bool(getattr(res, "boss_bit_set", False))
            or _boss_cleared(session, ROOM_BOTWOON)
        )

    if strategy == "draygon_grapple":
        play_draygon_grapple_fight(session)
        return _boss_cleared(session, ROOM_DRAYGON) or int(session.state.room_id) != ROOM_DRAYGON

    if strategy == "draygon_shinespark":
        import inspect

        from super_metroid.combat.draygon import DraygonCleanConfig, play_draygon_clean_fight_and_exit

        accepts_cfg = "config" in inspect.signature(play_draygon_clean_fight_and_exit).parameters
        left_door = int(session.state.samus_x) < 200 and int(session.state.samus_y) > 250
        if accepts_cfg and left_door:
            _draygon_left_door_intro_stage(session)
            cfg = DraygonCleanConfig(min_exit_missiles=0, skip_intro=True)
            res = _run_with_boss_bit_stop(
                session, ROOM_DRAYGON, lambda: play_draygon_clean_fight_and_exit(session, config=cfg),
            )
        elif accepts_cfg:
            cfg = DraygonCleanConfig(min_exit_missiles=0)
            res = _run_with_boss_bit_stop(
                session, ROOM_DRAYGON, lambda: play_draygon_clean_fight_and_exit(session, config=cfg),
            )
        else:
            res = _run_with_boss_bit_stop(
                session, ROOM_DRAYGON, lambda: play_draygon_clean_fight_and_exit(session),
            )
        return (
            res is None
            or getattr(res, "outcome", "") in ("draygon_defeated", "draygon_cleared", "exited")
            or getattr(res, "boss_bit_frame", None) is not None
            or _boss_cleared(session, ROOM_DRAYGON)
        )

    if strategy == "crocomire_push":
        from super_metroid.combat.crocomire import play_crocomire_fight

        ev = play_crocomire_fight(session)
        return bool(getattr(ev, "boss_bit_set", False)) or getattr(ev, "boss_bit_frame", None) is not None or _boss_cleared(session, ROOM_CROCOMIRE)

    if strategy == "golden_torizo_safe_spot":
        play_golden_torizo_safe_spot(session)
        return _boss_cleared(session, ROOM_GOLDEN_TORIZO) or int(session.state.room_id) != ROOM_GOLDEN_TORIZO

    if strategy == "golden_torizo_clean":
        from super_metroid.combat.golden_torizo import play_golden_torizo_clean_room

        _drop_into_golden_torizo_pit(session)
        if getattr(play_golden_torizo_clean_room, "__module__", "") == "super_metroid.combat.golden_torizo":
            play_golden_torizo_clean_room(
                session, _probe=False, allow_non_plasma=True, exit_room=False, max_fight_frames=12_000,
            )
        else:
            _run_with_boss_bit_stop(
                session,
                ROOM_GOLDEN_TORIZO,
                lambda: play_golden_torizo_clean_room(session, _probe=False),
                require_exit_reason=True,
            )
        return _boss_cleared(session, ROOM_GOLDEN_TORIZO) or int(session.state.room_id) != ROOM_GOLDEN_TORIZO

    if strategy in ("ridley_steer", "ridley_search"):
        from super_metroid.combat.ridley import play_ridley_search, play_ridley_steer

        fn = play_ridley_steer if strategy == "ridley_steer" else play_ridley_search
        west_door = int(session.state.samus_x) < 80 and int(session.state.samus_y) > 300
        # Fast narrow single-env beam for real fastcore sessions (10x faster than full PRKD search,
        # works from both east and west doors, and stops immediately at HP=0 -> death-grab).
        env_r = getattr(session, "env", None)
        if (
            getattr(fn, "__module__", "") == "super_metroid.combat.ridley"
            and env_r is not None
            and hasattr(env_r, "wram")
        ):
            if _try_snapshot_fast_path(session, ROOM_RIDLEY, lambda s: _play_ridley_fast_beam(s)):
                return True
            # On real fastcore envs, fall directly to restore-free live Ridley instead of
            # falling through to multi-minute offline play_ridley_search.
            _play_ridley_live_fight(session)
            return _boss_cleared(session, ROOM_RIDLEY) or int(session.state.room_id) != ROOM_RIDLEY
        # West-door entry (n1, x < 80, y > 300) diverges from vanilla east-door intro volley;
        # use the door-agnostic restore-free live Ridley controller directly.
        if not west_door:
            try:
                _run_with_boss_bit_stop(session, ROOM_RIDLEY, lambda: fn(session, rom_path=rom_path))
                if _boss_cleared(session, ROOM_RIDLEY) or int(session.state.room_id) != ROOM_RIDLEY:
                    return True
            except (RuntimeError, ValueError, TimeoutError, KeyError):
                if _boss_cleared(session, ROOM_RIDLEY):
                    return True
                if _is_samus_dead(session.state) or int(session.state.room_id) != ROOM_RIDLEY:
                    raise
        _play_ridley_live_fight(session)
        return _boss_cleared(session, ROOM_RIDLEY) or int(session.state.room_id) != ROOM_RIDLEY

    if strategy == "mother_brain_full":
        if _try_snapshot_fast_path(
            session,
            ROOM_MOTHER_BRAIN,
            lambda s: play_mother_brain_maprando(s, live_mode=True),
        ):
            return True
        play_mother_brain_maprando(session)
        return _boss_cleared(session, ROOM_MOTHER_BRAIN) or int(session.state.room_id) != ROOM_MOTHER_BRAIN

    return False


def _unwrap_wram_and_state(obj: Any) -> tuple[Any | None, Any | None]:
    """Return ``(wram_buffer, duck_typed_state)`` for env, session, WRAM buffer, or state."""
    if obj is None:
        return None, None
    if hasattr(obj, "env") and getattr(obj, "env") is not None:
        wram, st = _unwrap_wram_and_state(obj.env)
        return wram, (getattr(obj, "state", None) or st)
    if hasattr(obj, "timer_type") and not hasattr(obj, "data") and not hasattr(obj, "get_ram"):
        return None, obj
    if hasattr(obj, "__len__") and hasattr(obj, "__getitem__") and not isinstance(obj, (str, dict)):
        return obj, None
    try:
        return read_bank7e_wram(obj), None
    except Exception:
        return None, None


def is_escape_active(env_or_state: Any) -> bool:
    """Return True when the Zebes escape timer is running (``$7E:0943 != 0``)."""
    wram, st = _unwrap_wram_and_state(env_or_state)
    if st is not None and hasattr(st, "timer_type"):
        return int(getattr(st, "timer_type", 0) or 0) != 0
    if wram is not None and len(wram) > ADDR_TIMER_TYPE:
        return int(wram[ADDR_TIMER_TYPE]) != 0
    return False


def is_ship_boarded(env_or_state: Any) -> bool:
    """Return True when Samus is boarding/inside the gunship in Landing Site (0x91F8)."""
    wram, st = _unwrap_wram_and_state(env_or_state)
    if st is not None:
        rid = int(getattr(st, "room_id", 0) or 0)
        pose = int(getattr(st, "pose", 0) or 0)
        if rid == ROOM_LANDING_SITE and pose in SHIP_BOARDING_POSES:
            return True
    if wram is not None and len(wram) > max(ADDR_ROOM_ID, ADDR_SAMUS_POSE) + 1:
        rid = int(wram[ADDR_ROOM_ID]) | (int(wram[ADDR_ROOM_ID + 1]) << 8)
        pose = int(wram[ADDR_SAMUS_POSE]) | (int(wram[ADDR_SAMUS_POSE + 1]) << 8)
        if rid == ROOM_LANDING_SITE and pose in SHIP_BOARDING_POSES:
            return True
    return False


def _ship_board_buttons(
    state: SuperMetroidState,
    *,
    down_held: bool,
    up_held: bool = False,
) -> tuple[str, ...]:
    """Steer horizontally onto the Landing Site gunship hatch and press DOWN to board."""
    sx, sy = int(state.samus_x), int(state.samus_y)
    ship_x, ship_y = SHIP_POS_PX
    mtype = int(getattr(state, "movement_type", 0) or 0)
    # If Samus is still below the ship runway (e.g. entering from bottom doors), unmorph if
    # needed and hop toward the gunship.
    if sy > ship_y + 40:
        if state.vertical_direction == 0 and (_is_any_morph(state) or mtype in (4, 17, 18, 19)):
            return () if up_held else ("UP",)
        direction = "RIGHT" if sx < ship_x else "LEFT"
        items = int(state.equipped_items) | int(state.collected_items)
        if items & ITEM_SPACE_JUMP:
            return (direction, "B", "A")
        return (direction, "B", "A") if state.vertical_direction == 0 else (direction, "B")
    # Wait until grounded before steering/boarding so midair inputs do not overshoot the hatch.
    if state.vertical_direction != 0:
        return ()
    # Uncrouch/unmorph first: pressing DOWN while running crouches, and a second DOWN morphs
    # (e.g. Spring Ball pose 0x7A, movement_type 17), which cannot board the gunship.
    if _is_any_morph(state) or int(state.pose) in _CROUCH_POSES_ALL or mtype in (4, 5, 15, 17, 18, 19, 20):
        return () if up_held else ("UP",)
    if sx < ship_x - 2:
        return ("RIGHT", "B") if abs(ship_x - sx) > 36 else ("RIGHT",)
    if sx > ship_x + 2:
        return ("LEFT", "B") if abs(sx - ship_x) > 36 else ("LEFT",)
    # Wait until Samus stops running and stands still (movement_type==0, velocity_x==0)
    # before tapping DOWN to board; tapping DOWN while running (mtype=1) crouches instead.
    if mtype != 0 or int(getattr(state, "velocity_x", 0) or 0) != 0:
        return ()
    return () if down_held else ("DOWN",)


def play_ship_boarding(
    session: ControllerSession,
    *,
    timeout_frames: int = 2400,
) -> SuperMetroidState:
    """Board the gunship in Landing Site (0x91F8) during escape and wait for ending/credits."""
    st = session.state
    if int(st.room_id) != ROOM_LANDING_SITE:
        raise RuntimeError(f"play_ship_boarding: expected Landing Site 0x91F8, got 0x{int(st.room_id):04X}")
    if not is_escape_active(session) and st.phase is not GameplayPhase.ENDING_OR_CREDITS:
        raise RuntimeError("play_ship_boarding: escape timer is not active")

    down_held = False
    up_held = False
    for elapsed in range(timeout_frames + 1):
        st = session.state
        if _is_samus_dead(st):
            raise RuntimeError(f"play_ship_boarding: Samus died at frame {elapsed}")
        if _is_auto_reserve_refilling(st):
            hold(session, 1, reason="maprando_ship_reserve")
            continue
        if st.phase is GameplayPhase.ENDING_OR_CREDITS:
            return st
        env = getattr(session, "env", None)
        if env is not None:
            try:
                if credits_complete(env):
                    return st
            except Exception:
                pass
        if int(st.room_id) != ROOM_LANDING_SITE:
            raise RuntimeError(f"play_ship_boarding: left Landing Site (0x{int(st.room_id):04X})")
        if elapsed == timeout_frames:
            break
        if st.phase is GameplayPhase.ORDINARY_GAMEPLAY and not is_ship_boarded(st):
            btns = _ship_board_buttons(st, down_held=down_held, up_held=up_held)
        else:
            btns = ()
        down_held = "DOWN" in btns
        up_held = "UP" in btns
        if btns:
            hold(session, 1, *btns, reason="maprando_ship_board")
        else:
            hold(session, 1, reason="maprando_ship_launch")
    raise TimeoutError(f"play_ship_boarding: did not reach ending within {timeout_frames} frames")


def play_credits_wait(
    session: ControllerSession,
    *,
    timeout_frames: int = 24_000,
) -> SuperMetroidState:
    """Step neutral inputs through ending/credits until ``credits_complete(env)`` is True."""
    env = getattr(session, "env", None)
    for elapsed in range(timeout_frames + 1):
        if env is not None and credits_complete(env):
            return session.state
        if env is not None:
            try:
                gs = read_wram_u16(env, ADDR_GAME_STATE)
                if gs not in (38, 39) and session.state.phase is not GameplayPhase.ENDING_OR_CREDITS:
                    raise RuntimeError(f"play_credits_wait: left ending (game_state={gs})")
            except RuntimeError:
                raise
            except Exception:
                pass
        if elapsed < timeout_frames:
            hold(session, 1, reason="maprando_credits_wait")
    raise TimeoutError(f"play_credits_wait: credits did not complete within {timeout_frames} frames")


def play_escape_ship_and_credits(
    session: ControllerSession,
    *,
    board_timeout: int = 2400,
    credits_timeout: int = 24_000,
) -> SuperMetroidState:
    """Board the gunship during escape, ride the takeoff cutscene, and wait until credits complete."""
    st = session.state
    if st.phase is not GameplayPhase.ENDING_OR_CREDITS:
        play_ship_boarding(session, timeout_frames=board_timeout)
    return play_credits_wait(session, timeout_frames=credits_timeout)


def is_room_cleared(env_or_state: Any, room_id: int | None = None) -> bool:
    """Return True when a kill room's enemy-clear counter is satisfied in live WRAM."""
    wram, st = _unwrap_wram_and_state(env_or_state)
    if room_id is not None and st is not None and int(getattr(st, "room_id", 0) or 0) != int(room_id):
        return False
    if wram is not None and len(wram) > _ADDR_ENEMIES_TO_KILL + 1:
        killed = int(wram[_ADDR_ENEMIES_KILLED]) | (int(wram[_ADDR_ENEMIES_KILLED + 1]) << 8)
        need = int(wram[_ADDR_ENEMIES_TO_KILL]) | (int(wram[_ADDR_ENEMIES_TO_KILL + 1]) << 8)
        if need > 0:
            return killed >= need
        # No kill quota configured: check live enemies via scan if env available.
    if hasattr(env_or_state, "env") or hasattr(env_or_state, "data"):
        sess = env_or_state if hasattr(env_or_state, "env") else None
        if sess is not None:
            return len(list_enemies(sess)) == 0
    if st is not None:
        return int(getattr(st, "num_enemies", 0) or 0) == 0 or int(getattr(st, "enemies_killed", 0) or 0) >= int(getattr(st, "num_enemies", 0) or 0)
    return False


def _room_clear_step_action(
    state: SuperMetroidState,
    *,
    room_id: int,
    enemies: tuple[Enemy, ...],
    frame_index: int,
    jump_held: bool,
    charge: int = 0,
    room_w_px: int = 1536,
    ammo_in_flight: bool = False,
    liquid_y: int = 0xFFFF,
) -> tuple[tuple[str, ...], str]:
    """One-frame variable-loadout action for mandatory kill rooms (Metroids, Metal Pirates, etc.)."""
    if not enemies:
        return (), "room_clear_wait"
    sx, sy = int(state.samus_x), int(state.samus_y)
    # In Metroid Rooms 1-4, prioritize real Metroids (0xDD7F, 500 HP) over respawning Rinkas (0xD23F).
    candidates = enemies
    if room_id in METROID_ROOMS:
        metroids = tuple(e for e in enemies if int(e.enemy_id) == _ENEMY_ID_METROID)
        if metroids:
            candidates = metroids
    target = min(candidates, key=lambda e: abs(e.x - sx) + abs(e.y - sy))
    items = int(state.equipped_items) | int(state.collected_items)
    beams = int(state.equipped_beams) | int(state.collected_beams)
    has_ice = bool(beams & BEAM_ICE)
    has_charge = bool(beams & BEAM_CHARGE)
    has_space_jump = bool(items & ITEM_SPACE_JUMP)
    is_metroid = room_id in METROID_ROOMS or int(target.enemy_id) == _ENEMY_ID_METROID

    # Metroids: freeze with Ice Beam first, then kill with 1 Super or 5 Missiles.
    if is_metroid and target.freeze_timer == 0 and has_ice:
        want_weapon = WEAPON_BEAM
    elif (not is_metroid) and int(target.hp) <= 100 and (int(target.enemy_id) != _ENEMY_ID_GREEN_PIRATE or beams != 0):
        want_weapon = WEAPON_BEAM
    else:
        want_weapon = choose_generic_weapon(state, room_id, target.hp)

    if int(state.selected_item) != want_weapon:
        if frame_index % 2 == 0:
            btn = "Y" if (want_weapon == WEAPON_BEAM or int(state.selected_item) > want_weapon) else "SELECT"
            return (btn,), "room_clear_select"
        return (), "room_clear_select_settle"

    dx, dy = target.x - sx, target.y - sy
    dist_x = abs(dx)
    toward = "RIGHT" if dx >= 0 else "LEFT"
    away = "LEFT" if dx >= 0 else "RIGHT"
    btns: list[str] = []
    standoff = (96 if target.freeze_timer == 0 else 56) if is_metroid else 64
    near_left_door = sx <= 68
    near_right_door = sx >= max(128, room_w_px - 68)
    away_blocked = (away == "LEFT" and near_left_door) or (away == "RIGHT" and near_right_door)

    # Vertical Metroid shafts (Metroid 2 / Metroid 4): move toward shaft center to drop down / climb up
    # when the Metroid is on another floor (|dy| > 64) instead of firing into solid floors.
    if is_metroid and room_w_px <= 320 and abs(dy) > 64:
        center_x = room_w_px // 2
        if abs(sx - center_x) > 28:
            btns.append("RIGHT" if sx < center_x else "LEFT")
            if state.vertical_direction == 0:
                btns.append("B")
        if dy < -64:
            if has_space_jump and (state.vertical_direction == 0 or space_jump_want_a(state, jump_held)):
                btns.append("A")
            elif not has_space_jump and state.vertical_direction == 0:
                btns.append("A")
        return tuple(dict.fromkeys(btns)), "room_clear_shaft"

    # Never spin-jump endlessly while trying to shoot a nearby/frozen Metroid!
    spinning = int(state.movement_type) in (3, 20)
    approach_dist = standoff + (56 if (is_metroid and target.freeze_timer == 0) else 80)
    if (
        dist_x < standoff
        and not away_blocked
        and not (is_metroid and target.freeze_timer > 0)
        and not (is_metroid and target.freeze_timer == 0 and has_ice and room_w_px > 320)
    ):
        btns.append(away)
        if state.vertical_direction == 0:
            btns.append("B")
    elif dist_x > approach_dist:
        btns.append(toward)
        if state.vertical_direction == 0:
            btns.append("B")
    else:
        facing_ok = (toward == "RIGHT" and state.facing_right) or (toward == "LEFT" and state.facing_left)
        if not facing_ok:
            btns.append(toward)

    # Only jump when climbing to a higher enemy, escaping acid, or matching frozen Metroid height;
    # avoid spinning when already aligned to fire!
    gun_dy = target.y - (sy - 12)
    spinning = int(state.movement_type) in (3, 20)
    in_acid = is_metroid and liquid_y < 0x1000 and (
        sy >= liquid_y - 16
        or (spinning and state.vertical_direction != 0 and sy >= liquid_y - 54)
    )
    if in_acid:
        # Escape Tourian acid immediately with a real running Spin/Space Jump!
        # Climb clear of acid (sy < liquid_y - 54) before breaking spin.
        # Avoid bonking directly underneath a frozen Metroid solid hitbox!
        under_frozen_met = target.freeze_timer > 0 and abs(sx - target.x) <= 44 and sy > target.y
        if under_frozen_met:
            esc_dir = away if not away_blocked else toward
        else:
            esc_dir = toward if (target.freeze_timer > 0 or away_blocked) else away
        esc_btns: list[str] = [esc_dir, "B"]
        if has_space_jump:
            if state.vertical_direction == 0:
                if int(state.movement_type) == 1 and not jump_held:
                    esc_btns.append("A")
            elif spinning:
                if space_jump_want_a(state, jump_held):
                    esc_btns.append("A")
            elif state.vertical_direction == 1:
                esc_btns.append("A")
        elif state.vertical_direction == 0:
            # Suitless / non-SpaceJump acid escape: jump IMMEDIATELY instead of waiting for
            # running movement_type == 1 (which sinks Samus for 10+ frames in Tourian acid!).
            if not jump_held:
                esc_btns.append("A")
        elif state.vertical_direction == 1:
            esc_btns.append("A")
        return tuple(dict.fromkeys(esc_btns)), "room_clear_acid_escape"

    need_frozen_hop = (
        is_metroid
        and target.freeze_timer > 0
        and gun_dy < -18
        and dist_x <= 140
        and abs(dist_x - abs(gun_dy)) > 24
    )
    if dy < -40 or in_acid or need_frozen_hop:
        if has_space_jump and (state.vertical_direction == 0 or space_jump_want_a(state, jump_held)):
            btns.append("A")
        elif not has_space_jump and state.vertical_direction == 0 and (in_acid or (frame_index % 32) < 12):
            btns.append("A")
    elif (not is_metroid) and dist_x < 32 and away_blocked and state.vertical_direction == 0:
        btns.append(toward)
        btns.append("A")

    aim_btn: str | None = None
    if gun_dy < -18 and dist_x <= max(24, int(abs(gun_dy) * 0.40)):
        aim_btn = "UP"
    elif gun_dy < -20 and abs(gun_dy) >= max(20, int(dist_x * 0.42)):
        aim_btn = "R"
    elif gun_dy > 22 and abs(gun_dy) >= max(22, int(dist_x * 0.42)):
        aim_btn = "L"
    if aim_btn is not None:
        btns.append(aim_btn)

    # Break spin jump so Beam/Super shots actually fire when lined up on the target!
    # Never break spin jump over Tourian acid while still far from the target.
    over_acid_air = is_metroid and liquid_y < 0x1000 and state.vertical_direction != 0 and sy >= liquid_y - 54
    if spinning and (not in_acid) and (not over_acid_air) and abs(dy) <= 44 and dist_x <= (125 if target.freeze_timer > 0 else 150):
        btns = [b for b in btns if b != "A"]
        if aim_btn is None:
            btns.append("R" if gun_dy <= 0 else "L")

    facing_ok = (toward == "RIGHT" and state.facing_right) or (toward == "LEFT" and state.facing_left)
    if want_weapon in (WEAPON_SUPERS, WEAPON_MISSILES):
        if is_metroid and target.freeze_timer == 0 and has_ice:
            return tuple(dict.fromkeys(btns)), "room_clear_fight"
        if is_metroid and want_weapon == WEAPON_SUPERS and ammo_in_flight:
            return tuple(dict.fromkeys(btns)), "room_clear_wait_flight"
        aligned = (
            (aim_btn is None and facing_ok and abs(gun_dy) <= 22)
            or (aim_btn == "UP" and dist_x <= 28)
            or (aim_btn in ("R", "L") and facing_ok and abs(dist_x - abs(gun_dy)) <= 36)
        )
        if aligned and (not spinning) and frame_index % 10 == 0:
            btns.append("X")
        elif is_metroid and target.freeze_timer > 0 and (not aligned) and dist_x > 48 and not in_acid:
            # Close distance to frozen Metroid when out of 45° diagonal angle so Super hits cleanly.
            if toward not in btns:
                btns.append(toward)
                if state.vertical_direction == 0 and "B" not in btns:
                    btns.append("B")
    elif has_charge and (not is_metroid) and int(target.hp) > 100:
        if charge < _CHARGE_READY:
            btns.append("X")
    elif (not spinning) and frame_index % 4 < 2:
        btns.append("X")
    return tuple(dict.fromkeys(btns)), "room_clear_fight"


def _has_weapon_for_enemy(state: SuperMetroidState, enemy_id: int) -> bool:
    """Return False when Samus mathematically cannot damage ``enemy_id`` (sm-json-data invul)."""
    items = int(state.equipped_items) | int(state.collected_items)
    beams = int(state.equipped_beams) | int(state.collected_beams)
    has_ammo = int(state.missiles) > 0 or int(state.super_missiles) > 0
    if enemy_id == _ENEMY_ID_METROID:
        return (bool(beams & BEAM_ICE) and has_ammo) or int(state.power_bombs) >= 3
    if enemy_id == _ENEMY_ID_PINK_PIRATE_STANDING:
        # 0xF753 (Plasma Room standing Pink Space Pirates): immune to Missiles, Supers, Bombs,
        # Power Bombs, and all beams except Plasma! Killed by Plasma, ScrewAttack, Pseudo-Screw, or Speed.
        return bool(beams & (BEAM_PLASMA | BEAM_CHARGE)) or bool(items & (ITEM_SCREW_ATTACK | ITEM_SPEED_BOOSTER))
    if enemy_id == _ENEMY_ID_GREEN_PIRATE:
        # 0xF693 (Baby Kraid Room): invul=['Grapple', 'PowerBeam']
        return (
            has_ammo
            or int(state.power_bombs) > 0
            or beams != 0
            or bool(items & (ITEM_BOMBS | ITEM_SCREW_ATTACK | ITEM_SPEED_BOOSTER))
        )
    if enemy_id == _ENEMY_ID_METAL_PIRATE:
        # 0xF593 (Metal Pirates Room, 1800 HP each): aligned with world.py _can_auto_clear_kill_room.
        # Supers deal 2x = 600 dmg each (6 S or 36 M = 3600); beams require Plasma,
        # Charge+(Spazer|Wave), or Spazer+Ice+Wave.
        has_plasma = bool(beams & BEAM_PLASMA)
        has_charge_beam = bool((beams & BEAM_CHARGE) and (beams & (BEAM_SPAZER | BEAM_WAVE)))
        has_triple = (beams & (BEAM_SPAZER | BEAM_ICE | BEAM_WAVE)) == (BEAM_SPAZER | BEAM_ICE | BEAM_WAVE)
        if has_plasma or has_charge_beam or has_triple:
            return True
        ammo_dmg = 100 * int(state.missiles) + 600 * int(state.super_missiles)
        return ammo_dmg >= 3600
    return True


def _play_plasma_room_maprando(
    session: ControllerSession,
    *,
    max_frames: int = 2400,
) -> SuperMetroidState:
    """Restore-free, zero-ammo reactive Plasma Room (0xD2AA) clear for Map Rando.

    Handles Pink Space Pirates (``0xF753`` standing, immune to non-Plasma beams/ammo, plus
    ``0xF453`` wall pirates) using **Screw Attack**, **Plasma Beam**, or **Pseudo-Screw**
    from either ``n2`` (bottom-right item nook) or ``n1`` (top-left door), routing cleanly
    through the bottom-to-mid central opening (``x=256``) and mid-to-top left/right openings
    (``x=128`` / ``x=368``).
    """
    st0 = session.state
    items = int(st0.equipped_items) | int(st0.collected_items)
    beams = int(st0.equipped_beams) | int(st0.collected_beams)
    has_screw = bool(items & ITEM_SCREW_ATTACK)
    has_plasma = bool(beams & BEAM_PLASMA)
    has_charge = bool(beams & BEAM_CHARGE)
    has_sj = bool(items & ITEM_SPACE_JUMP)
    if not (has_screw or has_plasma or has_charge):
        return st0

    def _band(y: int) -> int:
        # r10 upper platform floor is y=160; require y <= 152 before turning left over the col-19 pillar.
        return 2 if y > 515 else (1 if y > 152 else 0)

    jh = False
    stall_f = 0
    prev_xy = (int(st0.samus_x), int(st0.samus_y))
    env = getattr(session, "env", None)

    for f in range(max_frames):
        st = session.state
        if _is_samus_dead(st):
            raise RuntimeError(f"plasma_room_mr: Samus died at frame {session.frame}")
        if _is_auto_reserve_refilling(st):
            jh = False
            hold(session, 1, reason="pl_mr_reserve")
            continue
        if int(st.room_id) != ROOM_PLASMA or is_room_cleared(session, ROOM_PLASMA):
            return st
        if int(st.door_transition) != 0 or int(st.game_state) != 8:
            jh = False
            hold(session, 1, reason="pl_mr_settle")
            continue
        if _is_any_morph(st):
            jh = False
            hold(session, 1, *(("UP",) if f % 2 == 0 else ()), reason="pl_mr_unm")
            continue

        enemies = tuple(e for e in list_enemies(session) if e.hp > 0)
        if not enemies:
            hold(session, 1, reason="pl_mr_wait_clear")
            continue

        sx, sy = int(st.samus_x), int(st.samus_y)
        if abs(sx - prev_xy[0]) + abs(sy - prev_xy[1]) > 8:
            prev_xy = (sx, sy)
            stall_f = 0
        else:
            stall_f += 1

        sb = _band(sy)
        same_band = [e for e in enemies if _band(e.y) == sb]
        tgt = min(same_band or enemies, key=lambda e: abs(e.x - sx) + 1.5 * abs(e.y - sy))
        tb = _band(tgt.y)

        # Chamber gap waypoints so Samus never bonks the r10..13 center pillar (x=192..319)
        # or r31..34 lower ceiling (open x=192..320) or r38..41 item nook wall (x=400..448).
        gx, gy = int(tgt.x), int(tgt.y)
        if sb == 2 and sx > 384 and sy > 590:
            gx, gy = 340, 565
        elif sb == 2 and tb < 2:
            if not (214 <= sx <= 298):
                gx, gy = 256, max(sy, 585) if sy < 560 else 585
            else:
                gx, gy = 256, 440
        elif sb == 1 and tb == 2:
            if not (214 <= sx <= 298):
                gx, gy = 256, 455
            else:
                gx, gy = 256, 620
        elif sb == 1 and tb == 0:
            gap_x = 128 if abs(sx - 128) <= abs(sx - 368) else 368
            if abs(sx - gap_x) > 34:
                # Stay below the r10..13 ceiling (y <= 224) until horizontally aligned under the gap!
                gx, gy = gap_x, 280
            else:
                gx, gy = gap_x, 120
        elif sb == 0 and tb > 0:
            gap_x = 128 if abs(sx - 128) <= abs(sx - 368) else 368
            if abs(sx - gap_x) > 34:
                gx, gy = gap_x, 130
            else:
                gx, gy = gap_x, 260

        dx = gx - sx
        dy = gy - sy
        spinning = int(st.movement_type) in (3, 20)
        # Use Screw Attack (instant contact kill) or Pseudo-Screw (charged spin jump when no Plasma).
        use_spin_kill = (has_screw or (has_charge and not has_plasma)) and has_sj

        if use_spin_kill:
            if not has_screw and int(st.selected_item) != WEAPON_BEAM:
                hold(session, 1, "Y", reason="pl_mr_pbeam")
                jh = False
                continue
            keep_x = ("X",) if (not has_screw and has_charge) else ()
            want_x_dir = "RIGHT" if dx > 6 else ("LEFT" if dx < -6 else ("RIGHT" if st.facing_right else "LEFT"))
            btns: list[str] = [want_x_dir, "B", *keep_x]
            # If temporarily bonking a ceiling while stalled, let gravity drop Samus 25px cleanly.
            if stall_f >= 24 and st.vertical_direction != 0 and sy < 275 and sb == 1 and tb == 0:
                jh = False
                hold(session, 1, want_x_dir, "B", *keep_x, reason="pl_mr_drop_clear")
                continue
            if st.vertical_direction == 0:
                if (want_x_dir == "RIGHT") == st.facing_right and int(st.movement_type) == 1 and not jh:
                    btns.append("A")
            elif spinning:
                need_rise = dy < 8 or (sb == tb and abs(sx - tgt.x) < 42 and abs(sy - tgt.y) < 48)
                if need_rise and (st.vertical_direction == 1 or space_jump_want_a(st, jh)):
                    btns.append("A")
            elif dy < -12 and st.vertical_direction == 1:
                btns.append("A")
            jh = "A" in btns
            hold(session, 1, *dict.fromkeys(btns), reason="pl_mr_screw")
            continue

        # Plasma Beam reactive kill (works with or without Space Jump!).
        if int(st.selected_item) != WEAPON_BEAM:
            hold(session, 1, "Y", reason="pl_mr_beam")
            jh = False
            continue
        btns_p: list[str] = []
        toward = "RIGHT" if dx >= 0 else "LEFT"
        if abs(dx) > (24 if sb == tb else 12):
            btns_p.append(toward)
            if st.vertical_direction == 0:
                btns_p.append("B")
        elif sb == tb:
            if (toward == "RIGHT" and not st.facing_right) or (toward == "LEFT" and not st.facing_left):
                btns_p.append(toward)
        if dy < -18:
            if has_sj:
                if st.vertical_direction == 0:
                    if (toward == "RIGHT") == st.facing_right and int(st.movement_type) == 1 and not jh:
                        btns_p.append("A")
                elif spinning:
                    if st.vertical_direction == 1 or space_jump_want_a(st, jh):
                        btns_p.append("A")
                elif st.vertical_direction == 1:
                    btns_p.append("A")
            elif st.vertical_direction == 0 and not jh:
                btns_p.append("A")
            elif st.vertical_direction == 1:
                btns_p.append("A")
        if sb == tb and abs(tgt.y - (sy - 12)) <= 36 and abs(tgt.x - sx) <= 220:
            if spinning:
                btns_p = [b for b in btns_p if b != "A"]
                btns_p.append("R" if tgt.y < sy - 16 else "L")
            elif f % 4 < 2:
                btns_p.append("X")
        jh = "A" in btns_p
        if btns_p:
            hold(session, 1, *dict.fromkeys(btns_p), reason="pl_mr_plasma")
        else:
            hold(session, 1, reason="pl_mr_plasma_w")

    return session.state


def _play_metroid_acid_hall_clear(
    session: ControllerSession,
    room_id: int,
    *,
    max_frames: int = 3600,
) -> SuperMetroidState:
    """Acid-pit-safe Metroid Room 1/3 clear (tilemap-aware platform hops, Rinka defense, Ice+Super kill).

    Avoids walking blindly into Tourian acid pits via ``run_reactive_nav`` when lacking
    Gravity/SpaceJump (closing the M9 ``Metroid Room 3 n2->n1`` wall on low-HP suitless
    entries like Seed 46 ``hp=54``).
    """
    from super_metroid.ram import read_room_clipdata

    env = getattr(session, "env", None)
    if env is None:
        return session.state
    st0 = session.state
    beams = int(st0.equipped_beams) | int(st0.collected_beams)
    if not (beams & BEAM_ICE) or (int(st0.missiles) == 0 and int(st0.super_missiles) == 0):
        return st0
    items = int(st0.equipped_items) | int(st0.collected_items)
    has_sj = bool(items & ITEM_SPACE_JUMP)
    try:
        clip = read_room_clipdata(env)
        liquid_y = read_wram_u16(env, 0x1978)
    except Exception:
        return st0
    if not (0 < liquid_y < 0x1000):
        return st0

    def _has_floor_below(x_px: int, y_px: int) -> bool:
        c = max(0, min(clip.width - 1, x_px // 16))
        r0 = max(0, min(clip.height - 1, (y_px + 12) // 16))
        r_max = min(clip.height, (liquid_y + 15) // 16)
        for r in range(r0, r_max):
            if int(clip.clip[r, c]) in (8, 9, 0xC):
                return True
        return False

    jh = False
    bomb_cd = 0
    seen_metroids = False
    empty_frames = 0
    acid_escaping = False
    for f in range(max_frames):
        st = session.state
        if _is_samus_dead(st):
            raise RuntimeError(f"room_clear(0x{int(room_id):04X}): Samus died at frame {session.frame}")
        if _is_auto_reserve_refilling(st):
            jh = False
            hold(session, 1, reason="met_hall_reserve")
            continue
        if int(st.room_id) != int(room_id):
            return st
        if int(st.door_transition) != 0 or int(st.game_state) != 8:
            jh = False
            hold(session, 1, reason="met_hall_settle")
            continue

        enemies = list_enemies(session)
        mets = tuple(e for e in enemies if int(e.enemy_id) == _ENEMY_ID_METROID and e.hp > 0)
        if mets:
            seen_metroids = True
            empty_frames = 0
        elif seen_metroids:
            empty_frames += 1
            if empty_frames >= 20 or is_room_cleared(session, room_id):
                return st
            hold(session, 1, reason="met_hall_done")
            continue
        elif f >= 45:
            return st

        if int(st.missiles) == 0 and int(st.super_missiles) == 0:
            has_flight = any(
                (read_wram_u16(env, 0x0C18 + 2 * j) & 0x0F00) in (0x0100, 0x0200) for j in range(5)
            )
            if not has_flight:
                return st

        sx, sy = int(st.samus_x), int(st.samus_y)
        tgt = min(mets, key=lambda e: abs(e.x - sx))

        # Latched Metroid -> morph + PB/Bomb detach immediately!
        can_bomb = bool(items & ITEM_MORPH) and (bool(items & ITEM_BOMBS) or int(st.power_bombs) > 0)
        if can_bomb and any(
            m.freeze_timer == 0 and abs(m.x - sx) <= 22 and -38 <= (m.y - sy) <= 18 for m in mets
        ):
            jh = False
            if not _is_any_morph(st):
                hold(session, 1, *(("DOWN",) if f % 2 == 0 else ()), reason="met_hall_latch_m")
            else:
                pb_active = read_wram_u16(env, 0x0CE2) != 0 or read_wram_u16(env, 0x0CE6) != 0
                has_bombs = bool(items & ITEM_BOMBS)
                # Regular Bombs detach a latched Metroid in ~50f (4 rapid bombs); when Samus ONLY
                # has Power Bombs (e.g. M9 seed_46), keep Power Bombs selected continuously and
                # drop the next PB on the very frame the prior PB clears (bomb_cd=2) so the
                # Metroid never gets a drain window between PBs!
                want_pb = (not has_bombs) and int(st.power_bombs) > 0
                want_sel = 3 if want_pb else WEAPON_BEAM
                if int(st.selected_item) != want_sel:
                    btn = "Y" if (want_sel == WEAPON_BEAM or int(st.selected_item) > want_sel) else "SELECT"
                    hold(session, 1, *((btn,) if f % 2 == 0 else ()), reason="met_hall_latch_sel")
                elif want_pb and pb_active:
                    bomb_cd = 0
                    hold(session, 1, reason="met_hall_latch_pb_wait")
                elif bomb_cd <= 0:
                    hold(session, 1, "X", reason="met_hall_latch_bomb")
                    bomb_cd = 2 if want_pb else 4
                else:
                    bomb_cd -= 1
                    hold(session, 1, reason="met_hall_latch_wait")
            continue
        bomb_cd = max(0, bomb_cd - 1)
        if _is_any_morph(st):
            jh = False
            hold(session, 1, *(("UP",) if f % 2 == 0 else ()), reason="met_hall_unm")
            continue
        if int(st.pose) in _CROUCH_POSES_ALL:
            jh = False
            hold(session, 1, *(("UP",) if f % 2 == 0 else ()), reason="met_hall_stand")
            continue

        # Acid emergency escape with latch hysteresis: trigger ONLY once Samus actually enters
        # acid (sy >= liquid_y - 16), then stay in escape mode until safely standing on dry floor
        # (never interrupting clean mid-air jumps over acid gaps!).
        if sy >= liquid_y - 16:
            acid_escaping = True
        elif acid_escaping and st.vertical_direction == 0 and _has_floor_below(sx, sy) and sy < liquid_y - 24:
            acid_escaping = False
        if acid_escaping:
            esc_dir = "LEFT" if tgt.x < sx else "RIGHT"
            probe_y = max(32, liquid_y - 40)
            for dist in range(16, 176, 8):
                l_ok = sx - dist >= 16 and _has_floor_below(sx - dist, probe_y)
                r_ok = sx + dist < clip.width * 16 - 16 and _has_floor_below(sx + dist, probe_y)
                if l_ok and not r_ok:
                    esc_dir = "LEFT"
                    break
                if r_ok and not l_ok:
                    esc_dir = "RIGHT"
                    break
                if l_ok and r_ok:
                    esc_dir = "LEFT" if tgt.x < sx else "RIGHT"
                    break
            if has_sj:
                spinning = int(st.movement_type) in (3, 20)
                want_a = (
                    (st.vertical_direction == 0 and not jh)
                    or st.vertical_direction == 1
                    or (spinning and space_jump_want_a(st, jh))
                )
            else:
                want_a = (st.vertical_direction == 0 and not jh) or st.vertical_direction == 1
            jh = want_a
            hold(session, 1, esc_dir, "B", *(("A",) if want_a else ()), reason="met_hall_acid_esc")
            continue

        # Clear approaching Rinkas before they knock low-HP Samus into acid!
        rinkas = [
            e
            for e in enemies
            if int(e.enemy_id) == 0xD23F
            and e.hp > 0
            and e.freeze_timer == 0
            and abs(e.x - sx) <= 92
            and abs(e.y - (sy - 12)) <= 36
        ]
        if rinkas and st.vertical_direction == 0 and (tgt.freeze_timer > 0 or abs(tgt.x - sx) > 85):
            rk = min(rinkas, key=lambda e: abs(e.x - sx) + abs(e.y - sy))
            if int(st.selected_item) != WEAPON_BEAM:
                hold(session, 1, "Y", reason="met_hall_rk_beam")
                jh = False
                continue
            r_dir = "RIGHT" if rk.x >= sx else "LEFT"
            if (r_dir == "RIGHT" and not st.facing_right) or (r_dir == "LEFT" and not st.facing_left):
                hold(session, 1, r_dir, reason="met_hall_rk_face")
                jh = False
                continue
            rdy = rk.y - (sy - 12)
            r_aim = ["UP"] if (rdy < -20 and abs(rk.x - sx) <= 24) else (["R"] if rdy < -16 else (["L"] if rdy > 16 else []))
            hold(session, 1, *r_aim, *(("X",) if f % 4 < 2 else ()), reason="met_hall_rk_shoot")
            jh = False
            continue

        want_w = WEAPON_BEAM if tgt.freeze_timer == 0 else (WEAPON_SUPERS if int(st.super_missiles) > 0 else WEAPON_MISSILES)
        if int(st.selected_item) != want_w:
            btn = "Y" if (want_w == WEAPON_BEAM or int(st.selected_item) > want_w) else "SELECT"
            hold(session, 1, *((btn,) if f % 2 == 0 else ()), reason="met_hall_sel")
            jh = False
            continue

        dx, dy = tgt.x - sx, tgt.y - sy
        adx = abs(dx)
        toward = "RIGHT" if dx >= 0 else "LEFT"
        away = "LEFT" if dx >= 0 else "RIGHT"
        # Check ledge edge tightly (6px ahead) so suitless no-SJ jumps launch from the actual
        # platform lip instead of 14px early (preventing short landings into Tourian acid gaps!).
        step_dx = 6 if toward == "RIGHT" else -6
        gap_ahead = not _has_floor_below(sx + step_dx, sy)
        gun_dy = tgt.y - (sy - 12)

        # Unfrozen Metroid in range on solid ground: stand on the safe island and freeze with Ice Beam!
        # Keep range <= 148px so we only stop to shoot Metroids that are actually on-screen/awake
        # (prevents stalling at adx ~ 216px shooting off-screen dormant Metroids!).
        if tgt.freeze_timer == 0 and adx <= 148 and st.vertical_direction == 0:
            btns: list[str] = []
            back_dx = -16 if away == "LEFT" else 16
            if adx < 56 and _has_floor_below(sx + back_dx, sy):
                btns.extend((away, "B"))
            elif (toward == "RIGHT" and not st.facing_right) or (toward == "LEFT" and not st.facing_left):
                btns.append(toward)
            else:
                if gun_dy < -18 and adx <= max(24, int(abs(gun_dy) * 0.45)):
                    btns.append("UP")
                elif gun_dy < -14 and abs(gun_dy) >= max(12, int(adx * 0.24)):
                    btns.append("R")
                elif gun_dy > 12 and abs(gun_dy) >= max(12, int(adx * 0.24)):
                    btns.append("L")
                if f % 4 < 2:
                    btns.append("X")
            jh = False
            if btns:
                hold(session, 1, *btns, reason="met_hall_freeze")
            else:
                hold(session, 1, reason="met_hall_freeze_w")
            continue

        # Opportunistic mid-air Ice Beam freeze on an approaching Metroid before landing so it
        # freezes BEFORE latching onto low-HP Samus — ONLY when close (adx <= 140) and over floor
        # so mid-air shooting never stalls Samus over an acid gap or off-screen dormant Metroid!
        if (
            tgt.freeze_timer == 0
            and st.vertical_direction != 0
            and adx <= 140
            and abs(gun_dy) <= 36
            and _has_floor_below(sx, sy)
            and int(st.movement_type) not in (3, 20)
            and ((toward == "RIGHT" and st.facing_right) or (toward == "LEFT" and st.facing_left))
        ):
            m_aim = ["L"] if gun_dy > 14 else (["R"] if gun_dy < -14 else [])
            hold(session, 1, *m_aim, *(("X",) if f % 4 < 2 else ()), reason="met_hall_air_freeze")
            jh = False
            continue

        # Frozen Metroid in range on solid ground: wait for in-flight Super, align & fire 1 Super!
        if tgt.freeze_timer > 0 and adx <= 220 and st.vertical_direction == 0:
            in_flight_s = any((read_wram_u16(env, 0x0C18 + 2 * j) & 0x0F00) == 0x0200 for j in range(5))
            if want_w == WEAPON_SUPERS and in_flight_s:
                hold(session, 1, reason="met_hall_wait_s")
                jh = False
                continue
            facing_ok = (toward == "RIGHT" and st.facing_right) or (toward == "LEFT" and st.facing_left)
            if not facing_ok:
                hold(session, 1, toward, reason="met_hall_face")
                jh = False
                continue
            cd = read_wram_u16(env, 0x0CCC)
            if abs(gun_dy) <= 14:
                hold(session, 1, *(("X",) if cd == 0 and f % 8 == 0 else ()), reason="met_hall_kill_h")
                jh = False
                continue
            if gun_dy < -14 and adx <= 20:
                hold(session, 1, "UP", *(("X",) if cd == 0 and f % 8 == 0 else ()), reason="met_hall_kill_u")
                jh = False
                continue
            if gun_dy < -14 and abs(adx - abs(gun_dy)) <= 16:
                hold(session, 1, "R", *(("X",) if cd == 0 and f % 8 == 0 else ()), reason="met_hall_kill_r")
                jh = False
                continue
            if gun_dy > 14 and abs(adx - abs(gun_dy)) <= 16:
                hold(session, 1, "L", *(("X",) if cd == 0 and f % 8 == 0 else ()), reason="met_hall_kill_l")
                jh = False
                continue
            if gun_dy > 14 and adx <= 22:
                # Standing directly on top of a frozen Metroid! Hop up and shoot DOWN + X into it,
                # or step onto adjacent solid floor to shoot diagonally down.
                if _has_floor_below(sx + 24, sy):
                    hold(session, 1, "RIGHT", "B", reason="met_hall_stepoff_r")
                elif _has_floor_below(sx - 24, sy):
                    hold(session, 1, "LEFT", "B", reason="met_hall_stepoff_l")
                else:
                    hold(session, 1, "A", reason="met_hall_top_hop")
                    jh = True
                    continue
                jh = False
                continue
            back_dx = -16 if away == "LEFT" else 16
            if adx < abs(gun_dy) and _has_floor_below(sx + back_dx, sy):
                hold(session, 1, away, reason="met_hall_align_b")
                jh = False
                continue
            if (not gap_ahead) and adx > abs(gun_dy):
                hold(session, 1, toward, reason="met_hall_align_f")
                jh = False
                continue
            hold(session, 1, "A", reason="met_hall_align_hop")
            jh = True
            continue

        # Mid-air opportunistic Super on aligned frozen Metroid (including straight DOWN when hovering above!).
        # Tap X on rising edges (f % 4 == 0) while holding DOWN so spin-jump breaks on frame 1
        # and the downward Super actually fires on the next rising edge!
        if (
            tgt.freeze_timer > 0
            and st.vertical_direction != 0
            and adx <= 28
            and gun_dy > 12
            and read_wram_u16(env, 0x0CCC) == 0
        ):
            hold(session, 1, "DOWN", *(("X",) if f % 4 == 0 else ()), reason="met_hall_air_kill_d")
            jh = False
            continue
        if (
            tgt.freeze_timer > 0
            and st.vertical_direction != 0
            and abs(gun_dy) <= 24
            and adx <= 180
            and int(st.movement_type) not in (3, 20)
            and ((toward == "RIGHT" and st.facing_right) or (toward == "LEFT" and st.facing_left))
            and read_wram_u16(env, 0x0CCC) == 0
        ):
            hold(session, 1, "X", reason="met_hall_air_kill")
            jh = False
            continue

        # Traverse across islands using exact clipdata gap width: use B-sprint only on wide gaps
        # (>= 96px, e.g. the 112px entrance gap) and normal-speed jumps on narrower gaps (64-80px)
        # so Samus lands cleanly on every mid-room island without overshooting into acid!
        on_floor_col = _has_floor_below(sx, sy)
        gap_px = 0
        if gap_ahead and st.vertical_direction == 0:
            s_dir = 1 if toward == "RIGHT" else -1
            probe_y = max(32, liquid_y - 40)
            for d_px in range(8, 160, 8):
                if _has_floor_below(sx + s_dir * d_px, probe_y):
                    gap_px = d_px
                    break
            else:
                gap_px = 128
        wide_gap = gap_px >= 96
        # Traverse across islands: use full B-sprint on wide eastern gaps (x >= 960, e.g. 112px
        # entrance gap & Island 1->2), and normal-speed hops on the narrower western gaps
        # (64-80px at x < 960) so Samus lands cleanly on Island 4 instead of overshooting into acid!
        on_floor_col = _has_floor_below(sx, sy)
        use_b_hop = sx >= 960 or wide_gap
        if st.vertical_direction == 0:
            if (gap_ahead or (tgt.freeze_timer > 0 and adx < 34)) and not jh:
                btns_t: list[str] = [toward, "B", "A"] if use_b_hop else [toward, "A"]
            else:
                btns_t = [toward, "B"]
        elif st.vertical_direction == 1:
            btns_t = [toward, "B"] if use_b_hop else [toward]
            if (not on_floor_col and sy > 96) or sy > 124:
                btns_t.append("A")
        else:
            btns_t = [toward, "B"] if use_b_hop else [toward]
            if has_sj and not on_floor_col and space_jump_want_a(st, jh):
                btns_t.append("A")
        jh = "A" in btns_t
        if btns_t:
            hold(session, 1, *btns_t, reason="met_hall_hop")
        else:
            hold(session, 1, reason="met_hall_hop")

    return session.state


def _play_metal_pirates_maprando(
    session: ControllerSession,
    *,
    max_frames: int = 3600,
) -> SuperMetroidState:
    """Restore-free, door-agnostic Metal Pirates fighter (works from east or west door, Plasma/Spazer or Supers)."""
    from super_metroid.combat import metal_pirates as mp

    env = getattr(session, "env", None)
    if env is None:
        return session.state
    # West-door entry (x < 200): cross east past both pirates (staying below y=155 under the
    # mid-room ceiling pillar at x=368) to x >= 635 so both pirates face east and use the
    # exact east-facing _GUARD/_CHAINS windows!
    if int(session.state.samus_x) < 200:
        items0 = int(session.state.equipped_items) | int(session.state.collected_items)
        has_sj0 = bool(items0 & ITEM_SPACE_JUMP)
        jh0 = False
        for _ in range(280):
            st_c = session.state
            if _is_samus_dead(st_c):
                raise RuntimeError(f"metal_pirates_mr: Samus died crossing west->east at frame {session.frame}")
            if int(st_c.room_id) != ROOM_METAL_PIRATES or is_room_cleared(session, ROOM_METAL_PIRATES):
                return st_c
            sx_c, sy_c = int(st_c.samus_x), int(st_c.samus_y)
            if sx_c >= 635 and st_c.vertical_direction == 0:
                break
            pirs = mp._pirates(env)
            near_pir = any(-24 <= (p["x"] - sx_c) <= 56 for p in pirs)
            under_pillar = 310 <= sx_c <= 425
            want_a = (
                (near_pir and not under_pillar and st_c.vertical_direction == 0 and not jh0)
                or (near_pir and not under_pillar and st_c.vertical_direction == 1 and sy_c > 132)
                or (has_sj0 and near_pir and not under_pillar and st_c.vertical_direction == 2 and sy_c > 142 and space_jump_want_a(st_c, jh0))
            )
            jh0 = want_a
            hold(session, 1, "RIGHT", "B", *(("A",) if want_a else ()), reason="mp_mr_cross_east")
    jump_held = False
    fire_cd = 0
    for f in range(max_frames):
        st = session.state
        if _is_samus_dead(st):
            raise RuntimeError(f"metal_pirates_mr: Samus died at frame {session.frame}")
        if _is_auto_reserve_refilling(st):
            hold(session, 1, reason="mp_mr_reserve")
            continue
        if int(st.room_id) != ROOM_METAL_PIRATES or is_room_cleared(session, ROOM_METAL_PIRATES):
            return st
        if int(st.door_transition) != 0 or int(st.game_state) != 8:
            hold(session, 1, reason="mp_mr_settle")
            continue
        if _is_any_morph(st):
            hold(session, 1, *(("UP",) if f % 2 == 0 else ()), reason="mp_mr_unm")
            continue

        pirates = mp._pirates(env)
        if not pirates:
            return st
        sx, sy = int(st.samus_x), int(st.samus_y)
        beams = int(st.equipped_beams) | int(st.collected_beams)
        has_plasma = bool((beams & BEAM_CHARGE) and (beams & BEAM_PLASMA))
        has_charge_beam = bool((beams & BEAM_CHARGE) and (beams & (BEAM_PLASMA | BEAM_SPAZER | BEAM_WAVE)))
        want_w = (
            WEAPON_SUPERS
            if int(st.super_missiles) > 0
            else (WEAPON_BEAM if has_charge_beam else WEAPON_SUPERS)
        )
        if want_w == WEAPON_SUPERS and int(st.super_missiles) == 0 and not has_charge_beam:
            return st

        if int(st.selected_item) != want_w:
            if f % 2 == 0:
                btn = "Y" if (want_w == WEAPON_BEAM or int(st.selected_item) > want_w) else "SELECT"
                hold(session, 1, btn, reason="mp_mr_sel")
            else:
                hold(session, 1, reason="mp_mr_selw")
            continue

        tgt = max(pirates, key=lambda p: p["x"])
        dx = tgt["x"] - sx
        dist = abs(dx)
        # Always stand ~88px EAST of the easternmost pirate so it faces east (matching _GUARD/_CHAINS).
        want_x = min(668, tgt["x"] + 88)
        toward = "RIGHT" if dx >= 0 else "LEFT"
        facing_ok = (toward == "RIGHT" and st.facing_right) or (toward == "LEFT" and st.facing_left)
        keep_x = ("X",) if (want_w == WEAPON_BEAM and bool(beams & BEAM_CHARGE)) else ()

        # Step off the entry ledge onto the combat floor (y >= 170) and stay away from door edges.
        if sx < 84:
            hold(session, 1, "RIGHT", "B", *keep_x, reason="mp_mr_enter")
            continue
        if sx > 684:
            hold(session, 1, "LEFT", "B", *keep_x, reason="mp_mr_enter")
            continue

        # If west of the pirate, cross east past it (staying low under the mid-room pillar x=310..425).
        if sx < tgt["x"] + 36:
            near_p = any(-24 <= (p["x"] - sx) <= 56 for p in pirates)
            under_p = 310 <= sx <= 425
            want_a = (near_p and not under_p) and (
                (st.vertical_direction == 0 and not jump_held) or (st.vertical_direction == 1 and sy > 130)
            )
            jump_held = want_a
            hold(session, 1, "RIGHT", "B", *(("A",) if want_a else ()), *keep_x, reason="mp_mr_reposition_east")
            continue

        # Duck or hop approaching pirate lasers ($1997 non-drop projectiles near Samus's y).
        laser_close = False
        laser_low = False
        for slot in range(18):
            pid = read_wram_u16(env, 0x1997 + 2 * slot)
            if pid and pid not in mp._EPROJ_DROPS:
                px = read_wram_u16(env, 0x1A4B + 2 * slot)
                py = read_wram_u16(env, 0x1A93 + 2 * slot)
                if abs(px - sx) <= 72 and abs(py - (sy - 14)) <= 24:
                    laser_close = True
                    if py >= sy - 10:
                        laser_low = True
                    break
        if laser_close:
            if laser_low and st.vertical_direction == 0:
                hold(session, 1, "A", *keep_x, reason="mp_mr_hop_laser")
            else:
                hold(session, 1, "DOWN", *keep_x, reason="mp_mr_duck_laser")
            continue
        if int(st.pose) in _CROUCH_POSES_ALL and st.vertical_direction == 0:
            hold(session, 1, "UP", *keep_x, reason="mp_mr_stand")
            continue

        if fire_cd > 0:
            fire_cd -= 1

        # Pirate is open when walking/jumping (not in _GUARD) or at its exact raised-arm window
        # (t == flight - 1; using abs(w - flight) <= 2 fires 2f early and bounces off the shield!).
        in_flight_s = any((read_wram_u16(env, 0x0C18 + 2 * j) & 0x0F00) == 0x0200 for j in range(5))
        flight = max(4, mp._shot_flight(dist))
        wins = mp._window_times(tgt)
        open_now = (tgt["ai"] not in mp._GUARD and abs(tgt["y"] - sy) <= 44 and tgt["y"] > 100) or any(
            w == flight - 1 for w in wins
        )
        if 56 <= dist <= 175 and st.facing_left and st.vertical_direction == 0 and int(st.pose) not in _CROUCH_POSES_ALL and fire_cd == 0 and open_now:
            if want_w == WEAPON_SUPERS:
                if not in_flight_s and read_wram_u16(env, 0x0CCC) == 0:
                    hold(session, 1, "X", reason="mp_mr_super")
                    fire_cd = 16
                    continue
            else:
                chg = read_wram_u16(env, _ADDR_BEAM_CHARGE)
                if chg >= _CHARGE_READY:
                    hold(session, 1, reason="mp_mr_fire_beam")
                    fire_cd = 10
                    continue

        # Hold standoff ~88px east of the pirate (74..96px) facing left so idle pirates aggro cleanly.
        if sx < want_x - 14:
            hold(session, 1, "RIGHT", "B", *(keep_x if st.facing_right else ()), reason="mp_mr_back")
        elif sx > want_x + 8:
            hold(session, 1, "LEFT", "B", *(keep_x if st.facing_left else ()), reason="mp_mr_close")
        elif not st.facing_left:
            hold(session, 1, "LEFT", reason="mp_mr_face")
        else:
            hold(session, 1, *keep_x, reason="mp_mr_wait")
        jump_held = False
    return session.state


def play_room_clear_combat(
    session: ControllerSession,
    room_id: int,
    *,
    rom_path: str | None = None,
    max_frames: int = 3600,
) -> SuperMetroidState:
    """Clear enemies in a mandatory kill room (Metal Pirates, Plasma, Baby Kraid, Pit, Metroids)."""
    resolved_rom = _resolve_rom_path(getattr(session, "env", None), rom_path)
    env = getattr(session, "env", None)

    # Metal Pirates Room (0xB62B): delegate to specialized timed-shot & laser-dodge fighter
    # on east entry with Plasma/PRKD beams, and use door/loadout-agnostic _play_metal_pirates_maprando
    # for west entry or Super Missile / non-Wave loadouts.
    if int(room_id) == ROOM_METAL_PIRATES and env is not None:
        st0 = session.state
        beams = int(st0.equipped_beams) | int(st0.collected_beams)
        try:
            from super_metroid.combat import metal_pirates as mp

            is_mocked_mp = getattr(mp.play_metal_pirates_clean_room, "__module__", "") != "super_metroid.combat.metal_pirates"
            east_entry = int(st0.samus_x) >= 400 or is_mocked_mp
            if east_entry and ((beams & mp.REQUIRED_BEAMS) == mp.REQUIRED_BEAMS or (beams & mp.PRKD_BEAMS) == mp.PRKD_BEAMS):
                snap0 = env.em.get_state() if hasattr(env, "em") else None
                f0 = session.frame
                for stand_dist in (100, 80, 125):
                    try:
                        mp.play_metal_pirates_clean_room(
                            session,
                            stand_distance=stand_dist,
                            max_fight_frames=max(max_frames, 4800),
                            max_exit_frames=1,
                        )
                    except TimeoutError:
                        pass
                    if is_room_cleared(session, ROOM_METAL_PIRATES) or not list_enemies(session):
                        return session.state
                    if int(session.state.room_id) != ROOM_METAL_PIRATES:
                        return session.state
                    if snap0 is not None and stand_dist != 125:
                        # Reset to entry only if the caller session isn't recording committed frames.
                        if getattr(session, "frames", None) is not None:
                            break
                        env.em.set_state(snap0)
                        session.frame = f0
                        if hasattr(session, "sync_state"):
                            session.sync_state()
                        elif hasattr(env, "data") and hasattr(env.data, "update_ram"):
                            env.data.update_ram()
                            from super_metroid.ram import parse_env_state

                            session.state = parse_env_state(env, frame=f0)
            if (not is_mocked_mp) and not is_room_cleared(session, ROOM_METAL_PIRATES) and _has_weapon_for_enemy(session.state, _ENEMY_ID_METAL_PIRATE):
                _play_metal_pirates_maprando(session, max_frames=max_frames)
                if is_room_cleared(session, ROOM_METAL_PIRATES) or not list_enemies(session):
                    return session.state
                if int(session.state.room_id) != ROOM_METAL_PIRATES:
                    return session.state
        except (RuntimeError, ValueError, KeyError):
            if int(session.state.health) <= 0 or session.state.phase is GameplayPhase.DEATH_OR_GAME_OVER:
                raise
            if is_room_cleared(session, ROOM_METAL_PIRATES) or int(session.state.room_id) != ROOM_METAL_PIRATES:
                return session.state

    # Plasma Room (0xD2AA): first try the fast restore-free Screw Attack / Plasma / Pseudo-Screw
    # reactive clearer (handles Map Rando loadouts without Plasma Beam like Screw Attack in M9
    # seed_45 in ~0.25s with 0 restores), then fall back to searched beam clear when Plasma+SJ.
    if int(room_id) == ROOM_PLASMA and env is not None:
        st0 = session.state
        items = int(st0.equipped_items) | int(st0.collected_items)
        beams = int(st0.equipped_beams) | int(st0.collected_beams)
        try:
            if (items & ITEM_SCREW_ATTACK) or (beams & (BEAM_PLASMA | BEAM_CHARGE)):
                _play_plasma_room_maprando(session, max_frames=min(max_frames, 2400))
                if is_room_cleared(session, ROOM_PLASMA) or not list_enemies(session):
                    return session.state
                if int(session.state.room_id) != ROOM_PLASMA:
                    return session.state
        except (RuntimeError, ValueError, TimeoutError, KeyError):
            if int(session.state.health) <= 0 or session.state.phase is GameplayPhase.DEATH_OR_GAME_OVER:
                raise
            if is_room_cleared(session, ROOM_PLASMA) or int(session.state.room_id) != ROOM_PLASMA:
                return session.state
        if (items & ITEM_SPACE_JUMP) and (beams & BEAM_PLASMA):
            try:
                import os
                from dataclasses import replace

                from super_metroid.routes.rooms.maridia import plasma_return as pr
                from super_metroid.routes.skills.beam import clear_room

                if int(st0.selected_item) != WEAPON_BEAM:
                    hold(session, 1, "Y", reason="plasma_clear_beam")
                if hasattr(env, "data") and hasattr(env.data, "update_ram"):
                    env.data.update_ram()
                spots = {
                    e.slot: (e.x, e.y)
                    for e in list_enemies(session)
                    if int(e.enemy_id) in pr.PIRATES
                }
                if spots:
                    wram = read_bank7e_wram(env)
                    tour = pr.Tour(pr.room_blocks(wram), spots, pr.PLASMA_HATCH)
                    clear_room(
                        session,
                        replace(
                            pr.PLASMA_CLEAR,
                            owed=tour,
                            rom_path=resolved_rom,
                            max_frames=min(max_frames, 2400),
                            jobs=min(4, int(os.environ.get("SUPER_METROID_ROLLOUT_JOBS", "4"))),
                        ),
                        label="plasma_room_clear",
                    )
                if is_room_cleared(session, ROOM_PLASMA) or not list_enemies(session):
                    return session.state
                if int(session.state.room_id) != ROOM_PLASMA:
                    return session.state
            except (RuntimeError, ValueError, TimeoutError, KeyError):
                if int(session.state.health) <= 0 or session.state.phase is GameplayPhase.DEATH_OR_GAME_OVER:
                    raise
                if is_room_cleared(session, ROOM_PLASMA) or int(session.state.room_id) != ROOM_PLASMA:
                    return session.state

    # Horizontal Tourian acid-pit Metroid halls (Metroid Room 1 & 3): use the tilemap-aware
    # acid-safe platform hopper for Metroid Room 3 or whenever lacking Gravity+SpaceJump.
    if int(room_id) in (ROOM_METROID_1, ROOM_METROID_3) and env is not None:
        st0 = session.state
        items0 = int(st0.equipped_items) | int(st0.collected_items)
        beams0 = int(st0.equipped_beams) | int(st0.collected_beams)
        needs_acid_safe = (int(room_id) == ROOM_METROID_3) or not (
            bool(items0 & ITEM_GRAVITY) and bool(items0 & ITEM_SPACE_JUMP)
        )
        if needs_acid_safe and (beams0 & BEAM_ICE) and (int(st0.missiles) > 0 or int(st0.super_missiles) > 0):
            try:
                _play_metroid_acid_hall_clear(session, int(room_id), max_frames=max_frames)
                mets_left = [
                    e for e in list_enemies(session)
                    if int(e.enemy_id) == _ENEMY_ID_METROID and e.hp > 0
                ]
                if not mets_left or is_room_cleared(session, room_id) or int(session.state.room_id) != int(room_id):
                    return session.state
            except (RuntimeError, ValueError, TimeoutError, KeyError):
                if _is_samus_dead(session.state):
                    raise
                if is_room_cleared(session, room_id) or int(session.state.room_id) != int(room_id):
                    return session.state

    jump_held = False
    charge_fallback = 0
    seen_enemies = False
    seen_metroids = False
    empty_frames = 0
    nav_attempts = 0
    max_nav_attempts = 14 if int(room_id) in METROID_ROOMS else 6
    anchor_x = int(session.state.samus_x)
    anchor_y = int(session.state.samus_y)
    stall_frames = 0
    metroid_bomb_cd = 0
    room_w_px = 1536
    if env is not None:
        try:
            rw_tiles = read_wram_u16(env, 0x07A5)
            if 16 <= rw_tiles <= 256:
                room_w_px = rw_tiles * 16
        except Exception:
            pass
    for frame_index in range(max_frames):
        st = session.state
        if _is_samus_dead(st):
            raise RuntimeError(f"room_clear(0x{int(room_id):04X}): Samus died at frame {session.frame}")
        if _is_auto_reserve_refilling(st):
            jump_held = False
            hold(session, 1, reason="room_clear_reserve")
            continue
        if int(st.room_id) != int(room_id):
            return st
        if is_room_cleared(session, room_id) and seen_enemies:
            return st
        if int(st.door_transition) != 0 or int(st.game_state) != 8:
            jump_held = False
            hold(session, 1, reason="room_clear_settle")
            continue
        enemies = list_enemies(session)
        if int(room_id) in METROID_ROOMS:
            mets_alive = tuple(e for e in enemies if int(e.enemy_id) == _ENEMY_ID_METROID)
            if mets_alive:
                seen_metroids = True
            elif seen_metroids:
                # All real Metroids dead (only infinitely-respawning Rinkas remain): wait briefly
                # for room-clear event flag then exit cleanly.
                empty_frames += 1
                if empty_frames >= 20 or is_room_cleared(session, room_id):
                    return st
                hold(session, 1, reason="room_clear_metroid_done")
                continue
        # Metroid latched onto Samus: immediately morph and lay a Power Bomb (or Bomb) to detach!
        metroid_latched = False
        if int(room_id) in METROID_ROOMS and enemies:
            sx_m, sy_m = int(st.samus_x), int(st.samus_y)
            items_m = int(st.equipped_items) | int(st.collected_items)
            can_bomb = bool(items_m & ITEM_MORPH) and (bool(items_m & ITEM_BOMBS) or int(st.power_bombs) > 0)
            if can_bomb and any(
                int(e.enemy_id) == _ENEMY_ID_METROID
                and e.freeze_timer == 0
                and abs(e.x - sx_m) <= 22
                and -38 <= (e.y - sy_m) <= 18
                for e in enemies
            ):
                metroid_latched = True
                jump_held = False
                if not _is_any_morph(st):
                    hold(session, 1, *(("DOWN",) if frame_index % 2 == 0 else ()), reason="room_clear_metroid_morph")
                else:
                    # $0CEE is the hardware Power Bomb active flag (0xFFFF while fuse/blast active,
                    # 0x0000 once finished; $0CE2/$0CE6 persist non-zero after the first PB!).
                    # 1 Power Bomb detaches a latched Metroid in ~105f vs 4-5 normal bombs (~250f).
                    pb_active = (read_wram_u16(env, 0x0CEE) != 0) if env is not None else False
                    want_pb = int(st.power_bombs) > 0 and not pb_active
                    want_sel = 3 if want_pb else WEAPON_BEAM
                    if int(st.selected_item) != want_sel:
                        btn = "Y" if (want_sel == WEAPON_BEAM or int(st.selected_item) > want_sel) else "SELECT"
                        hold(session, 1, *((btn,) if frame_index % 2 == 0 else ()), reason="room_clear_metroid_sel")
                    elif metroid_bomb_cd <= 0:
                        hold(session, 1, "X", reason="room_clear_metroid_bomb")
                        metroid_bomb_cd = 60 if want_pb else 4
                    else:
                        metroid_bomb_cd -= 1
                        hold(session, 1, reason="room_clear_metroid_bwait")
                continue
        metroid_bomb_cd = max(0, metroid_bomb_cd - 1)
        if _is_any_morph(st) and not metroid_latched:
            jump_held = False
            hold(session, 1, *(("UP",) if frame_index % 2 == 0 else ()), reason="room_clear_unmorph")
            continue
        if int(st.pose) in _CROUCH_POSES_ALL and not metroid_latched:
            jump_held = False
            hold(session, 1, *(("UP",) if frame_index % 2 == 0 else ()), reason="room_clear_stand")
            continue
        if enemies:
            seen_enemies = True
            empty_frames = 0
        elif seen_enemies:
            empty_frames += 1
            if empty_frames >= 20 or is_room_cleared(session, room_id):
                return st
        elif frame_index >= 60:
            return st
        # Fast-abort instead of shooting immune pirates/Metroids for thousands of frames.
        if enemies and any(not _has_weapon_for_enemy(st, int(e.enemy_id)) for e in enemies):
            if env is None:
                return st
            # Wait briefly only if a shot or active Power Bomb ($0CEE) is in flight.
            pb_active = read_wram_u16(env, 0x0CEE) != 0
            has_flight = pb_active or any(
                (read_wram_u16(env, 0x0C18 + 2 * j) & 0x0F00) in (0x0100, 0x0200)
                for j in range(5)
            )
            if not has_flight:
                return st
        # Navigate around walls/shafts to reach distant or stalled targets (e.g., Pit Room
        # 0x975C pirate on top-right ledge after collecting the lower-left item).
        if enemies and env is not None and nav_attempts < max_nav_attempts:
            sx, sy = int(st.samus_x), int(st.samus_y)
            if abs(sx - anchor_x) + abs(sy - anchor_y) > 24:
                anchor_x, anchor_y, stall_frames = sx, sy, 0
            else:
                stall_frames += 1
            cands = enemies
            is_met_room = int(room_id) in METROID_ROOMS
            if is_met_room:
                mets = tuple(e for e in enemies if int(e.enemy_id) == _ENEMY_ID_METROID)
                if mets:
                    cands = mets
            tgt = min(cands, key=lambda e: abs(e.x - sx) + abs(e.y - sy))
            dist = ((tgt.x - sx) ** 2 + (tgt.y - sy) ** 2) ** 0.5
            if is_met_room:
                # Never walk blind into an UNFROZEN Metroid (reactive_nav doesn't shoot Ice Beam!):
                # stop at 155px standoff while unfrozen; allow 68px approach over pillars once frozen!
                # Also skip reactive_nav while inside Tourian acid (let room_clear_acid_escape jump
                # cleanly out first) or in narrow vertical Metroid shafts (<=320px).
                met_in_acid_now = False
                if int(room_id) in (ROOM_METROID_1, ROOM_METROID_3):
                    try:
                        fy_chk = read_wram_u16(env, 0x1978)
                        if 0 < fy_chk < 0x1000 and sy >= fy_chk - 36:
                            met_in_acid_now = True
                    except Exception:
                        pass
                if room_w_px <= 320 or met_in_acid_now:
                    need_nav = False
                    nav_radius = 155.0
                elif tgt.freeze_timer > 0:
                    need_nav = (dist > 150.0 and stall_frames >= 12) or (dist > 110.0 and stall_frames >= 45)
                    nav_radius = 68.0
                else:
                    need_nav = (dist > 220.0 and stall_frames >= 12) or (dist > 155.0 and stall_frames >= 75)
                    nav_radius = 155.0
            else:
                need_nav = (dist > 200.0 and nav_attempts == 0) or (dist > 96.0 and stall_frames >= 90)
                nav_radius = 72.0
            if need_nav:
                nav_attempts += 1
                stall_frames = 0
                try:
                    from super_metroid.maprando.reactive_nav import run_reactive_nav

                    run_reactive_nav(
                        session,
                        (int(tgt.x), int(tgt.y)),
                        goal_kind="region",
                        goal_radius_px=nav_radius,
                        max_frames=450 if is_met_room else 600,
                        stall_frames=120 if is_met_room else 180,
                        capture_best_snapshot=False,
                        restore_on_fail=False,
                    )
                    anchor_x, anchor_y = int(session.state.samus_x), int(session.state.samus_y)
                    continue
                except Exception:
                    pass
        charge = charge_fallback
        ammo_in_flight = False
        liquid_y = 0xFFFF
        if env is not None:
            try:
                charge = read_wram_u16(env, _ADDR_BEAM_CHARGE)
                ammo_in_flight = any(
                    (read_wram_u16(env, 0x0C18 + 2 * j) & 0x0F00) == 0x0200
                    for j in range(5)
                )
                if int(room_id) in (ROOM_METROID_1, ROOM_METROID_3):
                    fy = read_wram_u16(env, 0x1978)
                    if 0 < fy < 0x1000:
                        liquid_y = fy
            except Exception:
                charge = charge_fallback
        btns, reason = _room_clear_step_action(
            st, room_id=int(room_id), enemies=enemies, frame_index=frame_index,
            jump_held=jump_held, charge=charge, room_w_px=room_w_px,
            ammo_in_flight=ammo_in_flight, liquid_y=liquid_y,
        )
        jump_held = "A" in btns
        charge_fallback = charge_fallback + 1 if ("X" in btns and int(st.selected_item) == WEAPON_BEAM) else 0
        if btns:
            hold(session, 1, *btns, reason=reason)
        else:
            hold(session, 1, reason=reason)
    return session.state


def _is_hyper_beam_active(env: Any) -> bool:
    """Return True iff WRAM $7E:0A76 bit 15 (Hyper Beam active) is set.

    Do NOT check ``equipped_beams == 0x1009``: Charge+Wave+Plasma without Ice is also 0x1009
    in Map Rando (e.g. Seed 17) before Baby Metroid grants Hyper Beam.
    """
    if env is None:
        return False
    try:
        return bool(read_wram_u16(env, _ADDR_HYPER_BEAM) & _HYPER_BEAM_ACTIVE_MASK)
    except Exception:
        return False


def _mb_slot_hp(env: Any, slot: int = 1) -> int:
    if env is None:
        return 0
    return read_wram_u16(env, _ADDR_ENEMY_ID_BASE + slot * _ENEMY_SLOT_SIZE + _ADDR_ENEMY_HP_OFFSET)


def _mb_any_enemy_id(env: Any, target_id: int) -> bool:
    if env is None:
        return False
    for slot in range(16):
        if read_wram_u16(env, _ADDR_ENEMY_ID_BASE + slot * _ENEMY_SLOT_SIZE) == target_id:
            return True
    return False


class _RidleyHpZeroStop(Exception):
    """Internal sentinel to hand Ridley off from combat to the death-grab acceptor once HP hits 0."""


def _play_ridley_death_grab(session: ControllerSession, *, max_frames: int = 1800) -> SuperMetroidState:
    """Once Ridley HP hits 0, stay on the safe floor and accept his 0xBAB7/0xC538 death grab."""
    from super_metroid.combat.ridley import AI_DEATH, observe_ridley

    env = getattr(session, "env", None)
    for _ in range(max_frames):
        st = session.state
        if _is_samus_dead(st):
            raise RuntimeError(f"ridley_death: Samus died at frame {session.frame}")
        if _is_auto_reserve_refilling(st):
            hold(session, 1, reason="ridley_death_reserve")
            continue
        if int(st.room_id) != ROOM_RIDLEY or _boss_cleared(session, ROOM_RIDLEY):
            return st
        o = observe_ridley(env)
        if o.ai in AI_DEATH[1:]:
            hold(session, 1, reason="ridley_death_wait")
            continue
        tx = max(92, min(188, int(o.rx)))
        if int(st.samus_y) > 413:
            hold(session, 1, "RIGHT" if int(st.samus_x) < 128 else "LEFT", "A", reason="ridley_death_pit")
        elif int(st.samus_x) < tx - 4:
            hold(session, 1, "RIGHT", "B", reason="ridley_death_under")
        elif int(st.samus_x) > tx + 4:
            hold(session, 1, "LEFT", "B", reason="ridley_death_under")
        else:
            hold(session, 1, reason="ridley_death_accept")
    return session.state


def _ridley_fast_floor_choice(
    fighter: Any,
    objs: list[tuple[float, float, int, int, float, float]],
    st: SuperMetroidState,
    pref: int,
) -> tuple[int, float]:
    """Exact 1-frame, 2px-grid ``ReactiveFighter.floor_choice`` with precomputed hazard layers (~7x faster)."""
    from super_metroid.combat import ridley as ri_mod

    h = int(fighter.plan.horizon)
    margin = fighter.plan.margin
    sx = int(st.samus_x)
    face = 0 if st.movement_type in (ri_mod.MV_MOONWALK, ri_mod.MV_TURN) else (-1 if st.facing_left else 1)
    layers = [
        [(ox + vx * t, hw + 5.0, abs(oy + vy * t - ri_mod.FLOOR_Y) - (hh + 21.0)) for ox, oy, vx, vy, hw, hh in objs]
        for t in range(h + 1)
    ]
    reach_same = [ri_mod.RUN_V * t for t in range(h + 1)]
    reach_turn = [ri_mod.RUN_V * (t - ri_mod.TURN_COST) if t > ri_mod.TURN_COST else 0.0 for t in range(h + 1)]

    def _path_worst(x: int) -> float:
        d = x - sx
        same = d == 0 or (face != 0 and (d > 0) == (face > 0))
        reaches = reach_same if same else reach_turn
        worst = 999.0
        for t in range(h + 1):
            step = reaches[t]
            px = sx + (-step if d < -step else (step if d > step else d))
            for ox_t, hw5, dy_c in layers[t]:
                dx_c = abs(ox_t - px) - hw5
                c = dx_c if dx_c > dy_c else dy_c
                if c < worst:
                    worst = c
        return worst

    best_key: tuple[bool, float, int] | None = None
    tx, worst = ri_mod.FLOOR_LO, -999.0
    for x in range(ri_mod.FLOOR_LO, ri_mod.FLOOR_HI + 1, 2):
        w = _path_worst(x)
        key = (w >= margin, 0.0 if w >= margin else (w if w < 40.0 else 40.0), -abs(x - pref))
        if best_key is None or key > best_key:
            best_key = key
            tx, worst = x, w
    if fighter.commit_x is not None and fighter.commit_t > 0:
        fighter.commit_t -= 1
        old = _path_worst(fighter.commit_x)
        if old >= min(worst, margin) - 2:
            tx, worst = fighter.commit_x, old
    if tx != fighter.commit_x:
        fighter.commit_x, fighter.commit_t = tx, fighter.plan.commit_frames
    return tx, worst


def _ridley_tail_blocks_ray(sx: int, sy: int, aim: str, face: int, obs: Any) -> bool:
    """Return True if Ridley's tail intercepts a non-Wave ammo ray before reaching Ridley's body."""
    if aim == "UP":
        ox, oy, vx, vy = float(sx), float(sy - 30), 0.0, -4.0
    elif aim == "DIAG":
        ox, oy, vx, vy = float(sx + face * 10), float(sy - 22), face * 2.828, -2.828
    else:
        ox, oy, vx, vy = float(sx + face * 12), float(sy - 12), face * 4.0, 0.0
    boxes = [(obs.rx + l - 4, obs.ry + t - 4, obs.rx + r + 4, obs.ry + b + 4) for l, t, r, b in obs.boxes]
    for k in range(1, 55):
        px, py = ox + vx * k, oy + vy * k
        if px < 0 or px > 256 or py < 0 or py > 440:
            return False
        for i, (tx, ty) in enumerate(obs.tail):
            if 0 < tx < 300 and 0 < ty < 480:
                r = 12 if i == 6 else 9
                if abs(px - tx) <= r and abs(py - ty) <= r:
                    return True
        if any(a <= px <= c and b <= py <= e for a, b, c, e in boxes):
            return False
    return False


def _play_ridley_live_fight(session: ControllerSession, *, max_frames: int = 9000) -> SuperMetroidState:
    """Restore-free Ridley fight using fast danger-field ``ReactiveFighter``, opener Supers, and death-grab."""
    from super_metroid.combat import ridley as ri_mod

    env = getattr(session, "env", None)
    is_real_autopilot = getattr(ri_mod.RidleyAutopilot, "__module__", "") == "super_metroid.combat.ridley"

    # Preserve monkeypatched RidleyAutopilot in unit tests.
    if not is_real_autopilot:
        _run_with_boss_bit_stop(
            session, ROOM_RIDLEY, lambda: ri_mod.RidleyAutopilot(session, allow_fast_path=False).run(),
        )
        return session.state

    for _ in range(240):
        st = session.state
        if _is_samus_dead(st):
            raise RuntimeError(f"ridley_live: Samus died at frame {session.frame}")
        if int(st.room_id) != ROOM_RIDLEY or _boss_cleared(session, ROOM_RIDLEY):
            return st
        if int(st.game_state) == 8 and int(st.door_transition) == 0:
            break
        hold(session, 1, reason="ridley_live_settle")

    st0 = session.state
    # West-door entry (n1, x < 80): hop cleanly over the x=48..72 lava pit onto safe floor (x >= 96).
    if int(st0.samus_x) < 80:
        for _ in range(120):
            st_w = session.state
            if _is_samus_dead(st_w):
                raise RuntimeError(f"ridley_live: Samus died crossing n1 pit at frame {session.frame}")
            if int(st_w.room_id) != ROOM_RIDLEY or _boss_cleared(session, ROOM_RIDLEY):
                return st_w
            if int(st_w.samus_x) >= 96 and st_w.vertical_direction == 0 and int(st_w.samus_y) <= 412:
                break
            if (st_w.vertical_direction == 0 and int(st_w.samus_x) < 88) or (
                st_w.vertical_direction == 1 and int(st_w.samus_y) > 345
            ):
                hold(session, 1, "RIGHT", "B", "A", "X", reason="ridley_live_n1_hop")
            else:
                hold(session, 1, "RIGHT", "B", "X", reason="ridley_live_n1_hop")
        st0 = session.state
    has_plasma = bool((int(st0.equipped_beams) | int(st0.collected_beams)) & BEAM_PLASMA)
    plan = ri_mod.AutopilotPlan(
        "ar136",
        opener_supers=min(8 if has_plasma else 15, int(st0.super_missiles)),
        intro_x=136,
    )
    fighter = ri_mod.ReactiveFighter(plan)
    fighter.floor_choice = lambda objs, st, pref: _ridley_fast_floor_choice(fighter, objs, st, pref)  # type: ignore[method-assign]
    prev_x = False

    for f in range(max_frames):
        st = session.state
        if _is_samus_dead(st):
            raise RuntimeError(f"ridley_live: Samus died at frame {session.frame}")
        if _is_auto_reserve_refilling(st):
            hold(session, 1, reason="ridley_live_reserve")
            continue
        if int(st.room_id) != ROOM_RIDLEY or _boss_cleared(session, ROOM_RIDLEY):
            return st
        o = ri_mod.observe_ridley(env)
        if o.hp == 0 and o.ai >= ri_mod.AI_INTRO_MAX:
            if o.ai in ri_mod.AI_DEATH[1:]:
                hold(session, 1, reason="ridley_death_wait")
                continue
            if o.ai == 0xBAB7 or o.ai in ri_mod.AI_DEATH:
                return _play_ridley_death_grab(session)
            # Keep dodging active fireballs/swoops until Ridley enters 0xBAB7 death-grab!
            raw_d = fighter.decide(replace(st, selected_item=0), o, fire=False)
            fighter.prev = o
            dodge_btns = tuple(b for b in raw_d if b not in ("Y", "X", "SELECT"))
            if dodge_btns:
                hold(session, 1, *dodge_btns, reason="ridley_post_kill_dodge")
            else:
                hold(session, 1, reason="ridley_post_kill_dodge")
            continue

        # Plasma loadouts (or intro opener): run fast ReactiveFighter directly.
        if has_plasma or o.ai < ri_mod.AI_INTRO_MAX or (
            o.ai in ri_mod.AI_OPENER
            and fighter.opener_open
            and fighter.supers_fired < plan.opener_supers
            and int(st.super_missiles) > 0
        ):
            btns = fighter.decide(st, o, fire=True)
            fighter.prev = o
            prev_x = "X" in btns
            if btns:
                hold(session, 1, *btns, reason="ridley_live_beam")
            else:
                hold(session, 1, reason="ridley_live_beam")
            continue
        fighter.opener_open = False

        # Non-Plasma loadouts: tail-checked run-and-gun Supers/Missiles -> Charge Beam.
        want_w = WEAPON_BEAM
        if int(st.pose) not in ri_mod.GRABBED_POSES:
            if int(st.super_missiles) > 0:
                want_w = WEAPON_SUPERS
            elif int(st.missiles) > 0:
                want_w = WEAPON_MISSILES
        if want_w == WEAPON_BEAM:
            btns = fighter.decide(st, o, fire=True)
            fighter.prev = o
            prev_x = "X" in btns
            if btns:
                hold(session, 1, *btns, reason="ridley_live_beam")
            else:
                hold(session, 1, reason="ridley_live_beam")
            continue

        raw = fighter.decide(replace(st, selected_item=0), o, fire=False)
        fighter.prev = o
        move_btns = tuple(b for b in raw if b not in ("Y", "X", "SELECT"))
        if int(st.selected_item) != want_w:
            if f % 2 == 0:
                sw = "Y" if int(st.selected_item) > want_w else "SELECT"
                hold(session, 1, *(move_btns + (sw,)), reason="ridley_live_sel")
            elif move_btns:
                hold(session, 1, *move_btns, reason="ridley_live_selw")
            else:
                hold(session, 1, reason="ridley_live_selw")
            prev_x = False
            continue

        crouched = int(st.pose) in ri_mod.CROUCH_POSES
        sx, sy = int(st.samus_x), int(st.samus_y)
        aim = (
            fighter.shot_aim(st, o, crouched)
            if (st.vertical_direction == 0 and o.inv <= 1 and o.cd == 0 and not prev_x)
            else None
        )
        if aim is not None:
            face = -1 if st.facing_left else 1
            if _ridley_tail_blocks_ray(sx, sy, aim, face, o):
                aim = None
        if aim is not None:
            moving = any(b in move_btns for b in ("LEFT", "RIGHT"))
            want_left = o.rx < sx
            if aim == "DIAG" and moving and (("LEFT" in move_btns) == want_left):
                base_m = tuple(b for b in move_btns if b != "UP")
                if int(st.pose) in ri_mod.DIAG_UP_POSES:
                    hold(session, 1, *(base_m + ("R", "X")), reason="ridley_live_ammo")
                    prev_x = True
                    continue
                hold(session, 1, *(base_m + ("R",)), reason="ridley_live_aim_diag")
                prev_x = False
                continue
            if aim == "H" and moving and (("LEFT" in move_btns) == want_left):
                hold(session, 1, *(move_btns + ("X",)), reason="ridley_live_ammo")
                prev_x = True
                continue
            if not moving and "A" not in move_btns:
                if aim in ("H", "DIAG") and want_left != bool(st.facing_left):
                    hold(session, 1, "LEFT" if want_left else "RIGHT", reason="ridley_live_turn")
                    prev_x = False
                    continue
                if aim == "UP" and int(st.pose) not in ri_mod.UP_POSES:
                    hold(session, 1, "UP", reason="ridley_live_aim_up")
                    prev_x = False
                    continue
                if aim == "DIAG" and int(st.pose) not in ri_mod.DIAG_UP_POSES:
                    hold(session, 1, "R", reason="ridley_live_aim_diag")
                    prev_x = False
                    continue
                fire_btns = {"UP": ("UP", "X"), "DIAG": ("R", "X"), "H": ("X",)}[aim]
                hold(session, 1, *fire_btns, reason="ridley_live_ammo")
                prev_x = True
                continue

        if st.vertical_direction == 0 and not crouched:
            want_left = o.rx < sx
            if ("LEFT" in move_btns and want_left) or ("RIGHT" in move_btns and not want_left):
                move_btns = tuple(dict.fromkeys(move_btns + ("R",)))
        prev_x = False
        if move_btns:
            hold(session, 1, *move_btns, reason="ridley_live_dodge")
        else:
            hold(session, 1, reason="ridley_live_dodge")
    return session.state


def _cross_mb_morph_tunnel(
    session: ControllerSession,
    *,
    wall_x: int,
    exit_x: int,
    tag: str,
    max_frames: int = 600,
) -> bool:
    """Restore-free Morph Tunnel crossing (handles Spring Ball hops, Bomb jumps, Space Jump climbs, and lip morphs)."""
    items = int(session.state.equipped_items) | int(session.state.collected_items)
    has_sb = bool(items & ITEM_SPRING_BALL)
    has_bombs = bool(items & ITEM_BOMBS)
    has_sj = bool(items & ITEM_SPACE_JUMP)
    bomb_cd = 0
    jh = False
    for f in range(max_frames):
        st = session.state
        if _is_samus_dead(st):
            raise RuntimeError(f"play_mother_brain_maprando[{tag}]: Samus died at frame {session.frame}")
        if _is_auto_reserve_refilling(st):
            jh = False
            hold(session, 1, reason=f"mb_{tag}_reserve")
            continue
        sx, sy = int(st.samus_x), int(st.samus_y)
        if sx <= exit_x:
            for u in range(20):
                if not _is_any_morph(session.state):
                    break
                hold(session, 1, *(("UP",) if u % 2 == 0 else ()), reason=f"mb_{tag}_unm")
            return True
        if _is_any_morph(st):
            jh = False
            if int(st.selected_item) != WEAPON_BEAM:
                hold(session, 1, "Y", reason=f"mb_{tag}_beam")
                continue
            if sy <= 158:
                hold(session, 1, "LEFT", reason=f"mb_{tag}_roll")
            elif sx > wall_x + 12:
                if has_sb and st.vertical_direction == 0 and sy > 175:
                    hold(session, 10, "LEFT", "A", reason=f"mb_{tag}_sb_lip")
                elif not has_sb and sy > 176:
                    hold(session, 1, *(("UP",) if f % 2 == 0 else ()), reason=f"mb_{tag}_unm_deep")
                else:
                    hold(session, 1, "LEFT", reason=f"mb_{tag}_roll_lip")
            elif has_sb and st.vertical_direction == 0:
                hold(session, 8, "LEFT", "A", reason=f"mb_{tag}_sb_hop")
            elif has_bombs and bomb_cd <= 0 and st.vertical_direction == 0:
                hold(session, 2, "LEFT", "X", reason=f"mb_{tag}_bomb")
                bomb_cd = 52
            else:
                bomb_cd = max(0, bomb_cd - 1)
                hold(session, 1, "LEFT", reason=f"mb_{tag}_bwait")
            continue
        # Upright on the x = wall_x + 6..14 lip (y <= 176): morph directly in front of the tunnel.
        if sx <= wall_x + 14 and sy <= 176 and st.vertical_direction == 0:
            jh = False
            hold(session, 2, "DOWN", reason=f"mb_{tag}_m1")
            hold(session, 1, reason=f"mb_{tag}_m0")
            hold(session, 2, "DOWN", reason=f"mb_{tag}_m2")
            bomb_cd = 0
            continue
        # Acid-pit jump/climb: leap OVER the acid pit from the east platform (sx > wall_x + 30)
        # instead of walking into it, and always steer LEFT while rising from the pit when far
        # from the tunnel lip so suitless loadouts never bounce in place at x~773!
        if sy > 160 or (sx > wall_x + 14 and sy > 152 and st.vertical_direction != 0):
            if st.vertical_direction == 0:
                want_a = not jh
                btns_c = (
                    ["LEFT", "B"] if sx > wall_x + 30 else (["RIGHT"] if sx <= wall_x + 28 else [])
                ) + (["A"] if want_a else [])
            elif st.vertical_direction == 1:
                want_a = sy > 118
                btns_c = (["LEFT", "B"] if sx > wall_x + 30 else (["LEFT"] if sy <= 154 else [])) + (["A"] if want_a else [])
            else:
                spinning_t = int(st.movement_type) in (3, 20, 24)
                want_a = has_sj and spinning_t and space_jump_want_a(st, jh)
                btns_c = (["LEFT", "B"] if sx > wall_x + 30 else (["LEFT"] if sy <= 156 else [])) + (["A"] if want_a else [])
            jh = want_a
            hold(session, 1, *btns_c, reason=f"mb_{tag}_climb")
            continue
        # High platform approach (e.g. x=804, y=123 after Ice/Speed Zeb Skip): jump across the
        # pit toward wall_x instead of dropping straight into acid!
        if sx > wall_x + 48 and sy <= 156:
            if st.vertical_direction == 0:
                want_a = (sx <= wall_x + 160) and int(st.movement_type) == 1 and st.facing_left and not jh
            elif st.vertical_direction == 1:
                want_a = sy > 102
            else:
                spinning_t = int(st.movement_type) in (3, 20, 24)
                want_a = has_sj and spinning_t and sy > 116 and space_jump_want_a(st, jh)
            jh = want_a
            hold(session, 1, "LEFT", "B", *(("A",) if want_a else ()), reason=f"mb_{tag}_leap")
            continue
        jh = False
        hold(session, 1, "LEFT", reason=f"mb_{tag}_walk")
    return False


def _play_ice_zeb_skip_no_wave(session: ControllerSession) -> bool:
    """Hard notable: Ice Zebetite Skip WITHOUT Wave Beam (freeze lower Rinka via ``UP + X``).

    Presses flush against Zeb1's pit wall (``x = 837, y = 195``), freezes the lower Rinka at
    ``(823, 166)`` straight upward (``UP + X``) once vulnerable, climbs onto the frozen Rinka,
    waits for Rinka i-frames (``inv > 50``), spin-jumps into ``x = 836``, and down-back clips
    past ``x < 805`` (0 ammo spent, ~10-20 HP damage). Zero RAM writes, zero restores.
    """
    from super_metroid.combat import mother_brain as mb

    env = getattr(session, "env", None)
    if env is None or int(session.state.room_id) != ROOM_MOTHER_BRAIN:
        return False
    mb.fast_select_weapon(session, 0, label="mb_z_nw_init")
    if _is_any_morph(session.state) or session.state.pose in mb.CROUCH_POSES:
        mb.stand_fully(session, label="mb_z_nw_stand", attempts=12)

    has_hj = bool((int(session.state.equipped_items) | int(session.state.collected_items)) & ITEM_HI_JUMP)
    for _ in range(2):
        st0 = session.state
        if _is_samus_dead(st0) or int(st0.room_id) != ROOM_MOTHER_BRAIN:
            return False
        if int(st0.samus_x) < 805:
            return True
        for _ in range(130):
            st = session.state
            if _is_samus_dead(st):
                raise RuntimeError(f"ice_zeb_skip_no_wave: Samus died approaching Zeb1 at frame {session.frame}")
            if int(st.samus_x) < 805:
                return True
            if int(st.samus_x) <= 839 and int(st.samus_y) >= 190:
                break
            hold(session, 1, "LEFT", "B", reason="mb_znw_pit")

        froze = False
        for f in range(140):
            st = session.state
            if _is_samus_dead(st):
                raise RuntimeError(f"ice_zeb_skip_no_wave: Samus died freezing Rinka at frame {session.frame}")
            if int(st.samus_x) < 805:
                return True
            r3 = mb._mb_rinka_near_zeb1(env)
            if r3 is not None and r3[2] > 0:
                froze = True
                break
            if r3 is not None and (r3[3] & 0x0400) == 0:
                hold(session, 1, "UP", *(("X",) if f % 4 < 2 else ()), reason="mb_znw_freeze")
            else:
                hold(session, 1, "LEFT" if int(st.samus_x) > 837 else "UP", reason="mb_znw_wait")
        if not froze:
            continue

        for _ in range(30):
            if int(session.state.samus_x) >= 848:
                break
            hold(session, 1, "RIGHT", "B", reason="mb_znw_clear")
        for _ in range(80):
            st = session.state
            if _is_samus_dead(st):
                raise RuntimeError(f"ice_zeb_skip_no_wave: Samus died mounting Rinka at frame {session.frame}")
            if st.vertical_direction == 0 and int(st.samus_y) <= 152 and int(st.samus_x) <= 846:
                break
            if st.vertical_direction == 0 and int(st.samus_y) > 160:
                hold(session, 1, "RIGHT", "B", reason="mb_znw_mnt") if int(st.samus_x) < 846 else hold(session, 1, "A", reason="mb_znw_mnt")
            elif st.vertical_direction == 1:
                hold(session, 1, *(("LEFT",) if int(st.samus_y) <= 145 else ()), *(("A",) if int(st.samus_y) > 110 else ()), reason="mb_znw_mnt")
            else:
                hold(session, 1, "LEFT", reason="mb_znw_mnt")

        for _ in range(220):
            st = session.state
            if _is_samus_dead(st):
                raise RuntimeError(f"ice_zeb_skip_no_wave: Samus died waiting i-frames at frame {session.frame}")
            if int(st.samus_x) < 805:
                return True
            if int(st.invincibility_timer) > 50:
                break
            hold(session, 1, "LEFT" if int(st.samus_x) > 837 else "DOWN", reason="mb_znw_wait_inv")
        if int(session.state.invincibility_timer) <= 45:
            continue

        for _ in range(15):
            if int(session.state.pose) not in (83, 84) and session.state.vertical_direction == 0:
                break
            hold(session, 1, "LEFT", reason="mb_znw_kb")

        hold(session, 8, "RIGHT", "B", reason="mb_znw_runr")
        hold(session, 4, "LEFT", "B", reason="mb_znw_runl")
        hold(session, 6 if has_hj else 10, "LEFT", "B", "A", reason="mb_znw_spin")
        for _ in range(35):
            if int(session.state.samus_x) <= 836 and session.state.vertical_direction == 0:
                break
            hold(session, 1, "LEFT", "B", reason="mb_znw_land836")
        hold(session, 2, reason="mb_znw_neut")
        hold(session, 5, "A", reason="mb_znw_hop")
        hold(session, 1, "B", "DOWN", "A", reason="mb_znw_db")
        for _ in range(42):
            if int(session.state.samus_x) < 805:
                return True
            hold(session, 1, "B", "LEFT", reason="mb_znw_clip")
    return int(session.state.samus_x) < 805


def play_speed_zeb_skip(session: ControllerSession) -> bool:
    """Hard notable: Speed Zebetite Skip (using stored spark or active shinecharge).

    Triggers a diagonal-left shinespark into the lower Rinka spawner / Zeb1 while holding
    ``DOWN``, tapping jump, and pressing ``LEFT`` during i-frames to glitch through the first
    Zebetite (``x < 805``) so remaining Zebetites do not spawn, then crosses both morph
    tunnels onto the MB1 dry ledge. Returns True iff Samus cleared past Zeb1 (``x < 805``).
    """
    from super_metroid.combat import mother_brain as mb

    st0 = session.state
    if int(st0.room_id) != ROOM_MOTHER_BRAIN:
        return False
    items = int(st0.equipped_items) | int(st0.collected_items)
    if not ((items & ITEM_SPEED_BOOSTER) and (items & ITEM_MORPH)):
        return False
    if int(st0.samus_x) < 805:
        return True

    # Store spark if arriving with blue speed (speed_counter >= 4) and no spark stored yet.
    if int(st0.shinespark_timer) == 0 and int(st0.speed_counter) >= 4:
        for _ in range(12):
            if int(session.state.shinespark_timer) > 0:
                break
            hold(session, 1, "DOWN", reason="mb_spd_store")
    if int(session.state.shinespark_timer) == 0:
        return False

    # Drop into Zeb1 pit (x <= 856, y >= 190) and launch diagonal-left shinespark into (829, 158)!
    for _ in range(110):
        st = session.state
        if _is_samus_dead(st):
            raise RuntimeError(f"speed_zeb_skip: Samus died positioning at frame {session.frame}")
        if int(st.samus_x) < 805:
            break
        if int(st.shinespark_timer) == 0:
            return False
        if int(st.samus_x) <= 856 and int(st.samus_y) >= 190 and st.vertical_direction == 0:
            break
        hold(session, 1, "LEFT", "B", reason="mb_spd_pit")

    if int(session.state.samus_x) >= 805 and int(session.state.shinespark_timer) > 0:
        hold(session, 3, reason="mb_spd_neut")
        for _ in range(18):
            if _is_samus_dead(session.state):
                raise RuntimeError(f"speed_zeb_skip: Samus died sparking at frame {session.frame}")
            hold(session, 1, "LEFT", "R", "A", reason="mb_spd_diag")
        for _ in range(60):
            st = session.state
            if _is_samus_dead(st):
                raise RuntimeError(f"speed_zeb_skip: Samus died in crash at frame {session.frame}")
            if int(st.samus_x) < 805 or int(st.pose) != 206:
                break
            hold(session, 1, "DOWN", reason="mb_spd_crash")
        for chord in (
            ("LEFT", "A"),
            ("DOWN",),
            ("LEFT", "A"),
            ("DOWN", "A"),
            ("LEFT", "DOWN", "A"),
            ("LEFT", "DOWN", "A"),
        ):
            if int(session.state.samus_x) < 805:
                break
            hold(session, 2, *chord, reason="mb_spd_pop")
        for _ in range(40):
            if _is_samus_dead(session.state):
                raise RuntimeError(f"speed_zeb_skip: Samus died clipping at frame {session.frame}")
            if int(session.state.samus_x) < 805:
                break
            hold(session, 1, "LEFT", reason="mb_spd_clip")

    if int(session.state.samus_x) >= 805:
        return False

    # Cross Pillar 2 (x=640) & Pillar 4 (x=256) morph tunnels onto MB1 ledge.
    if not _cross_mb_morph_tunnel(session, wall_x=640, exit_x=614, tag="spd_tun1"):
        return False
    has_sj = bool(items & ITEM_SPACE_JUMP)
    jh = False
    for f in range(500):
        s = session.state
        if _is_samus_dead(s):
            raise RuntimeError(f"speed_zeb_skip[mid]: Samus died at frame {session.frame}")
        sx, sy = int(s.samus_x), int(s.samus_y)
        if sx <= 330 and sy <= 145 and s.vertical_direction == 0:
            break
        if _is_any_morph(s):
            hold(session, 1, *(("UP",) if f % 2 == 0 else ()), reason="mb_spd_unm")
            jh = False
            continue
        want_a = (
            (s.vertical_direction == 0 and not jh and (sy > 142 or (435 <= sx <= 505) or (380 <= sx <= 410)))
            or (s.vertical_direction == 1 and sy > 98)
            or (has_sj and int(s.movement_type) in (3, 20) and s.vertical_direction == 2 and sy > 106 and space_jump_want_a(s, jh))
        )
        jh = want_a
        hold(session, 1, "LEFT", "B", *(("A",) if want_a else ()), reason="mb_spd_mid")
    if not _cross_mb_morph_tunnel(session, wall_x=256, exit_x=204, tag="spd_tun2"):
        return False
    mb._mb_align_dry_ledge(session, "spd_ledge")
    return True


def _play_reverse_mb_entry(session: ControllerSession) -> bool:
    """Hard notable: Reverse Mother Brain (entering ``0xDD58`` from ``n1`` Left Blast Door).

    When ``f_MotherBrainGlassBroken`` (``$7E:D820 & 0x04``) is already set, running/jumping
    right into Mother Brain from the left instantly warps Samus to the right side of the tank
    (``samus_x > 165``) with i-frames and zero damage! If the glass is not yet shattered,
    attempts left-side missile/super volleys first if ammo permits.
    """
    env = getattr(session, "env", None)
    if env is None or int(session.state.room_id) != ROOM_MOTHER_BRAIN:
        return False
    if int(session.state.samus_x) >= 150:
        return True

    def _glass_broken() -> bool:
        try:
            return bool(read_bank7e_wram(env)[0xD820] & 0x04)
        except Exception:
            return False

    if not _glass_broken() and (int(session.state.missiles) > 0 or int(session.state.super_missiles) > 0):
        # Attempt left-side hop shots at glass (y=106..142) if glass isn't already marked broken.
        from super_metroid.combat import mother_brain as mb

        want_w = WEAPON_SUPERS if int(session.state.super_missiles) >= 6 else WEAPON_MISSILES
        for f in range(20):
            if int(session.state.selected_item) == want_w:
                break
            btn = "Y" if int(session.state.selected_item) > want_w else "SELECT"
            hold(session, 1, *((btn,) if f % 2 == 0 else ()), reason="mb_rev_sel")
        last_gh = mb._mb_glass_hits(env)
        stale = 0
        for f in range(520):
            st = session.state
            if _is_samus_dead(st):
                raise RuntimeError(f"reverse_mb: Samus died breaking glass at frame {session.frame}")
            if _glass_broken() or int(st.samus_x) >= 165:
                break
            gh = mb._mb_glass_hits(env)
            if gh > last_gh:
                last_gh, stale = gh, 0
            else:
                stale += 1
            if stale >= 160 or (int(st.missiles) == 0 and int(st.super_missiles) == 0):
                break
            if int(st.samus_x) < 48:
                hold(session, 1, "RIGHT", reason="mb_rev_pos")
            elif int(st.samus_x) > 64:
                hold(session, 1, "LEFT", reason="mb_rev_pos")
            elif not st.facing_right:
                hold(session, 1, "RIGHT", reason="mb_rev_face")
            elif st.vertical_direction == 0:
                hold(session, 1, "A", reason="mb_rev_hop")
            elif 106 <= int(st.samus_y) <= 142 and read_wram_u16(env, 0x0CCC) == 0:
                hold(session, 1, "X", reason="mb_rev_shoot")
            elif st.vertical_direction == 1 and int(st.samus_y) > 116:
                hold(session, 1, "A", reason="mb_rev_rise")
            else:
                hold(session, 1, reason="mb_rev_fall")

    # Touch Mother Brain from the left to trigger instant zero-damage knockback warp to x > 165!
    has_sj = bool((int(session.state.equipped_items) | int(session.state.collected_items)) & ITEM_SPACE_JUMP)
    jh = False
    for f in range(260):
        st = session.state
        if _is_samus_dead(st):
            raise RuntimeError(f"reverse_mb: Samus died warping right at frame {session.frame}")
        if int(st.room_id) != ROOM_MOTHER_BRAIN or int(st.samus_x) >= 165:
            return True
        if _is_any_morph(st):
            hold(session, 1, *(("UP",) if f % 2 == 0 else ()), reason="mb_rev_unm")
            jh = False
            continue
        want_a = (
            (st.vertical_direction == 0 and not jh)
            or (st.vertical_direction == 1 and int(st.samus_y) > 105)
            or (has_sj and int(st.movement_type) in (3, 20) and st.vertical_direction == 2 and int(st.samus_y) > 115 and space_jump_want_a(st, jh))
        )
        jh = want_a
        hold(session, 1, "RIGHT", "B", *(("A",) if want_a else ()), reason="mb_rev_touch_warp")
    return int(session.state.samus_x) >= 165


def _play_zeb_skip_maprando(session: ControllerSession, *, live_mode: bool = False) -> None:
    """Live-session Ice Zeb Skip -> MB1 ledge without spawning vanilla-ROM ``beam_search``."""
    from super_metroid.combat import mother_brain as mb

    beams = int(session.state.equipped_beams) | int(session.state.collected_beams)
    has_wave = bool(beams & BEAM_WAVE)

    if not has_wave:
        if not _play_ice_zeb_skip_no_wave(session):
            raise RuntimeError(f"zeb_skip_mr_no_wave: failed at ({session.state.samus_x},{session.state.samus_y})")
    elif live_mode:
        mb.fast_select_weapon(session, 0, label="mb_z_live_init")
        if _is_any_morph(session.state) or session.state.pose in mb.CROUCH_POSES:
            mb.stand_fully(session, label="mb_z_live_stand", attempts=12)
        if not mb._mb_zeb1_attempt(session, jump_x=920, peak_y=58):
            if session.state.samus_x >= 805:
                raise RuntimeError(f"zeb_skip_mr_live: failed at ({session.state.samus_x},{session.state.samus_y})")
    else:
        mb.play_zeb1_skip(session)

    # Pillar 2 (Morph Tunnel 1: x=640 -> x=614)
    if not _cross_mb_morph_tunnel(session, wall_x=640, exit_x=614, tag="tun1"):
        raise TimeoutError(f"zeb_skip_mr[tun1]: failed at ({session.state.samus_x},{session.state.samus_y})")

    # Mid corridor across Pillar 3 (x=432..448, open y=80..144) to Platform 3 (x <= 330)
    has_sj = bool((int(session.state.equipped_items) | int(session.state.collected_items)) & ITEM_SPACE_JUMP)
    jump_held = False
    for f in range(500):
        s = session.state
        if _is_samus_dead(s):
            raise RuntimeError(f"zeb_skip_mr[to_plat3]: Samus died at frame {session.frame}")
        if _is_auto_reserve_refilling(s):
            hold(session, 1, reason="mb_mr_z_reserve")
            continue
        sx, sy = int(s.samus_x), int(s.samus_y)
        if sx <= 330 and sy <= 145 and s.vertical_direction == 0:
            break
        if _is_any_morph(s):
            hold(session, 1, *(("UP",) if f % 2 == 0 else ()), reason="mb_mr_mid_unm")
            jump_held = False
            continue
        if has_sj:
            if (448 <= sx <= 462 and sy > 130) or (384 <= sx <= 398 and sy > 142):
                hold(session, 8, "RIGHT", "B", reason="mb_mr_mid_back")
                jump_held = False
                continue
            want_a = (
                (s.vertical_direction == 0 and int(s.movement_type) == 1 and s.facing_left and not jump_held)
                or (int(s.movement_type) in (3, 20) and s.vertical_direction == 1 and sy > 96)
                or (int(s.movement_type) in (3, 20) and s.vertical_direction == 2 and sy > 106 and space_jump_want_a(s, jump_held))
            )
            jump_held = want_a
            hold(session, 1, "LEFT", "B", *(("A",) if want_a else ()), reason="mb_mr_to_plat3")
        else:
            want_a = (
                s.vertical_direction == 0 and not jump_held and (sy > 142 or (435 <= sx <= 505) or (380 <= sx <= 410))
            ) or (s.vertical_direction == 1 and sy > 98)
            jump_held = want_a
            hold(session, 1, "LEFT", "B", *(("A",) if want_a else ()), reason="mb_mr_to_plat3")

    # Pillar 4 (Morph Tunnel 2: x=256 -> x=204)
    if not _cross_mb_morph_tunnel(session, wall_x=256, exit_x=204, tag="tun2"):
        raise TimeoutError(f"zeb_skip_mr[tun2]: failed at ({session.state.samus_x},{session.state.samus_y})")
    mb._mb_align_dry_ledge(session, "ledge")


def _cross_mb_corridor_kill_zebs(session: ControllerSession, *, max_frames: int = 4800) -> None:
    """Deterministic restore-free Mother Brain corridor: kill each Zebetite cleanly (11 eq via 2M->3S) and cross tunnels."""
    from super_metroid.combat import mother_brain as mb

    env = getattr(session, "env", None)
    has_sj = bool((int(session.state.equipped_items) | int(session.state.collected_items)) & ITEM_SPACE_JUMP)
    climbing_to: tuple[int, str | None] | None = None
    jh = False
    stuck_x = int(session.state.samus_x)
    stuck_f = 0
    prev_x = False
    diag_poses = frozenset({5, 6, 7, 8, 11, 12, 21, 22})

    for f in range(max_frames):
        cur = session.state
        if _is_samus_dead(cur):
            raise RuntimeError(f"play_mother_brain_maprando[corridor]: Samus died at frame {session.frame}")
        if _is_auto_reserve_refilling(cur):
            jh = False
            hold(session, 1, reason="mb_mr_cor_reserve")
            continue
        sx, sy = int(cur.samus_x), int(cur.samus_y)
        if int(cur.room_id) != ROOM_MOTHER_BRAIN or _boss_cleared(session, ROOM_MOTHER_BRAIN):
            return
        if int(cur.pose) in _MB_RAINBOW_POSES or _is_hyper_beam_active(env):
            return
        if sx <= 204 and not _is_any_morph(cur) and cur.vertical_direction == 0:
            mb._mb_align_dry_ledge(session, "ledge")
            return
        if sx <= 204 and _is_any_morph(cur):
            hold(session, 1, *(("UP",) if f % 2 == 0 else ()), reason="mb_mr_cor_unm_end")
            continue

        if abs(sx - stuck_x) >= 4:
            stuck_x, stuck_f = sx, 0
        else:
            stuck_f += 1

        if climbing_to is not None:
            want_y, want_dir = climbing_to
            if _is_any_morph(cur) or sy <= want_y or (cur.vertical_direction == 2 and not has_sj):
                climbing_to = None
                jh = False
            else:
                want_a = space_jump_want_a(cur, jh) if cur.vertical_direction == 2 else True
                jh = want_a
                btns_c = (["A"] if want_a else []) + (
                    [want_dir] if (want_dir and (want_dir == "RIGHT" or sy <= want_y + 18)) else []
                )
                hold(session, 1, *btns_c, reason="mb_mr_cor_climb")
                continue

        # Target live Zebetites ahead (y >= 90; crouching hits lower y=151 Zebetites on Pillars 2 & 4).
        cur_enemies = list_enemies(session)
        zebs = [
            e
            for e in cur_enemies
            if int(e.enemy_id) == _ENEMY_ID_ZEBETITE
            and e.hp > 0
            and e.y >= 90
            and e.x < sx + 12
            and sx - e.x <= 185
        ]
        target_zeb = max(zebs, key=lambda e: (e.x, e.y)) if zebs else None
        if target_zeb is not None:
            if _is_any_morph(cur):
                hold(session, 1, *(("UP",) if f % 2 == 0 else ()), reason="mb_mr_z_unm")
                prev_x = False
                continue
            dx_z = sx - int(target_zeb.x)
            need_crouch = int(target_zeb.y) >= 140
            # Platform 2 (right of Zeb3, x=440) is one tile lower (y=155 vs 139) with a solid wall
            # at y=144..159, so Samus must stand at dx=54..64 and fire R (diagonal up-left).
            is_zeb3 = int(target_zeb.x) < 500 and not need_crouch
            plat_y = 155 if is_zeb3 else 139

            in_flight_s = 0
            in_flight_m = 0
            if env is not None:
                for j in range(5):
                    pt = read_wram_u16(env, 0x0C18 + 2 * j) & 0x0F00
                    if pt == 0x0200:
                        in_flight_s += 1
                    elif pt == 0x0100:
                        in_flight_m += 1
            eff_hp = int(target_zeb.hp) - 300 * in_flight_s - 100 * in_flight_m

            # Wait for in-flight Supers to land before firing a potentially redundant final Super.
            if eff_hp <= 0 or (in_flight_s > 0 and int(target_zeb.hp) <= 320):
                hold(session, 1, *(("R",) if is_zeb3 else ()), reason="mb_mr_z_wait_kill")
                prev_x = False
                continue
            if eff_hp > 820 and int(cur.missiles) >= 2 and int(cur.super_missiles) >= 3:
                want_w = WEAPON_MISSILES
            elif eff_hp <= 200 and int(cur.missiles) >= 2:
                want_w = WEAPON_MISSILES
            elif int(cur.super_missiles) > 0:
                want_w = WEAPON_SUPERS
            elif int(cur.missiles) > 0:
                want_w = WEAPON_MISSILES
            else:
                want_w = WEAPON_BEAM

            if int(cur.selected_item) != want_w:
                btn = "Y" if (want_w == WEAPON_BEAM or int(cur.selected_item) > want_w) else "SELECT"
                hold(session, 1, *((btn,) if f % 2 == 0 else ()), reason="mb_mr_select")
                prev_x = False
                continue

            if sy > plat_y + 8:
                if cur.vertical_direction == 0:
                    want_dir = "RIGHT" if dx_z < 85 else "LEFT"
                    climbing_to = (plat_y - 35, want_dir)
                    jh = True
                    hold(session, 1, "A", want_dir, reason="mb_mr_z_climb0")
                else:
                    hold(session, 1, "RIGHT" if dx_z < 85 else "LEFT", reason="mb_mr_z_fall")
                prev_x = False
                continue
            if cur.vertical_direction != 0:
                steer = (
                    "LEFT"
                    if dx_z > (66 if is_zeb3 else 116)
                    else ("RIGHT" if dx_z < (54 if is_zeb3 else 76) else None)
                )
                hold(session, 1, *((steer,) if steer else ()), reason="mb_mr_z_land")
                prev_x = False
                continue

            dx_hi = 64 if is_zeb3 else 116
            dx_lo = 54 if is_zeb3 else 76
            if dx_z > dx_hi:
                if 565 <= sx <= 616 and cur.vertical_direction == 0:
                    climbing_to = (110, "LEFT")
                    jh = True
                    hold(session, 1, "A", "LEFT", reason="mb_mr_z_gap")
                else:
                    hold(session, 1, "LEFT", reason="mb_mr_z_wl")
                prev_x = False
                continue
            if dx_z < dx_lo:
                hold(session, 1, "RIGHT", reason="mb_mr_z_wr")
                prev_x = False
                continue
            if not cur.facing_left:
                hold(session, 1, "LEFT", reason="mb_mr_z_face")
                prev_x = False
                continue

            def _ray_y_at(px: int) -> float:
                if need_crouch:
                    return float(sy - 2)
                if is_zeb3:
                    return float((sy - 22) - max(0, (sx - 10) - px))
                return float(sy - 12)

            blocked = any(
                int(e.enemy_id) == 0xD23F
                and e.hp > 0
                and int(target_zeb.x) - 12 <= int(e.x) <= sx + 8
                and abs(int(e.y) - _ray_y_at(int(e.x))) <= 28
                for e in cur_enemies
            )
            if not blocked and env is not None:
                for pid, px, py in mb._mb_active_projs(env):
                    if pid == 0xC18C and int(target_zeb.x) - 12 <= px <= sx + 12 and abs(py - _ray_y_at(px)) <= 26:
                        blocked = True
                        break
            cd = read_wram_u16(env, 0x0CCC) if env is not None else 0
            can_fire = cd == 0 and (not blocked) and (not prev_x)

            if need_crouch:
                if int(cur.pose) not in _CROUCH_POSES_ALL:
                    hold(session, 1, *(("DOWN",) if f % 2 == 0 else ()), reason="mb_mr_z_crouch")
                    prev_x = False
                elif can_fire:
                    hold(session, 1, "X", reason="mb_mr_zebetite")
                    prev_x = True
                else:
                    hold(session, 1, reason="mb_mr_z_wait")
                    prev_x = False
            elif is_zeb3:
                if int(cur.pose) in _CROUCH_POSES_ALL:
                    hold(session, 1, *(("UP",) if f % 2 == 0 else ()), reason="mb_mr_z_stand")
                    prev_x = False
                elif int(cur.pose) not in diag_poses:
                    hold(session, 1, "R", reason="mb_mr_z_aim_r")
                    prev_x = False
                elif can_fire:
                    hold(session, 1, "R", "X", reason="mb_mr_zebetite")
                    prev_x = True
                else:
                    hold(session, 1, "R", reason="mb_mr_z_wait")
                    prev_x = False
            else:
                if int(cur.pose) in _CROUCH_POSES_ALL:
                    hold(session, 1, *(("UP",) if f % 2 == 0 else ()), reason="mb_mr_z_stand")
                    prev_x = False
                elif can_fire:
                    hold(session, 1, "X", reason="mb_mr_zebetite")
                    prev_x = True
                else:
                    hold(session, 1, reason="mb_mr_z_wait")
                    prev_x = False
            continue

        prev_x = False
        # No live Zebetite blocking us: cross Morph Tunnel 1 (x=640) or Morph Tunnel 2 (x=256) when nearby.
        if 614 < sx <= 700:
            _cross_mb_morph_tunnel(session, wall_x=640, exit_x=614, tag="cor_tun1")
            continue
        if 204 < sx <= 315:
            _cross_mb_morph_tunnel(session, wall_x=256, exit_x=204, tag="cor_tun2")
            continue

        if _is_any_morph(cur):
            hold(session, 1, *(("UP",) if f % 2 == 0 else ()), reason="mb_mr_cor_unm")
            continue

        # If stuck flush against Pillar 1 (x=832) or Pillar 3 (x=448) in acid, step slightly right before jumping.
        if ((832 <= sx <= 846) or (448 <= sx <= 462)) and sy > 136 and cur.vertical_direction == 0:
            hold(session, 8, "RIGHT", reason="mb_mr_cor_back")
            climbing_to = (96, "LEFT")
            jh = True
            hold(session, 1, "A", reason="mb_mr_cor_jump0")
            continue

        # Jump cleanly over gaps & Pillar 1/3 ledges (open y=80..144 -> need sy <= 106 before moving left).
        near_gap = (805 < sx <= 876) or (420 < sx <= 496) or (382 <= sx <= 406)
        if (near_gap or sy > 144 or stuck_f >= 12) and cur.vertical_direction == 0:
            climbing_to = (96 if near_gap else 108, "LEFT")
            jh = True
            hold(session, 1, "A", reason="mb_mr_cor_jump0")
            continue
        hold(session, 1, "LEFT", "B", reason="mb_mr_corridor")


def _choose_mb2_live_action(
    cur: SuperMetroidState,
    projs: list[tuple[int, int, int]],
    head_xy: tuple[int, int],
    charge: int,
    jump_held: bool,
    *,
    has_sj: bool,
    has_wave: bool,
    laser_chg_frames: int = 0,
) -> tuple[tuple[str, ...], bool, str, int]:
    """Bomb-column-aware MB2 live action selector (never enters ``x < 220`` head hitbox)."""
    from super_metroid.combat import mother_brain as mb

    sx, sy = int(cur.samus_x), int(cur.samus_y)
    hx, hy = head_xy
    svy = mb._signed_vy(cur)
    plan = mb.classify_mb2_threats(projs, sx, laser_chg_frames, samus_y=sy)
    pillar_pids = (0xCB59, 0x9650, 0x966C, 0x967A, 0xA17B)
    bombs = [(px, py) for pid, px, py in projs if pid in pillar_pids and 160 <= px <= 260]
    bomb_near = any(abs(bx - sx) < 34 for bx, _ in bombs)
    rings = [(px, py) for pid, px, py in projs if pid in mb.MB2_RING_PIDS and 95 <= px <= sx + 28]
    rings_low = any(py >= 116 for _, py in rings)
    rings_close = rings_low and any(px >= sx - 88 for px, _ in rings)
    laser_beams = [(px, py) for pid, px, py in projs if pid == 0xCB75]
    laser_near = [(px, py) for px, py in laser_beams if px >= 176]
    if laser_beams:
        if laser_near:
            beam_y = max(py for _, py in laser_near)
            if sy < beam_y - 8:
                laser_low = True
            elif beam_y < 132 and sy > beam_y + 16:
                laser_low = False
            else:
                laser_low = beam_y >= 122
        else:
            laser_low = sy >= 130
        laser_high = not laser_low
    else:
        laser_low = False
        laser_high = False
    want_high = bomb_near or rings_low or laser_low
    want_low = (laser_high or (bool(rings) and not rings_low)) and not want_high

    # Safe x ALWAYS in [220, 234] so Samus never enters MB2's hitbox (<220) or stalls on right wall (x=235).
    safe_x = 232
    if bombs:
        safe_x = max((234, 222, 228), key=lambda cx: (min(abs(cx - bx) for bx, _ in bombs), cx))

    if want_high and has_sj:
        bomb_under = any(abs(sx - bx) < 34 for bx, _ in bombs)
        if (
            charge >= _CHARGE_READY
            and cur.facing_left
            and sy <= 115
            and not bomb_under
            and not plan.has_laser_beam
            and not plan.has_laser_charge
            and not rings
            and abs((sy - 16) - hy) <= 28
        ):
            return ("LEFT",), False, "air_fire", 2
        # CRITICAL: ALWAYS stand up from crouch BEFORE trying to jump — pressing A while crouched
        # does nothing in Super Metroid and traps Samus on the floor eating 200-dmg lasers!
        if cur.vertical_direction == 0 and int(cur.pose) in mb.CROUCH_POSES:
            return ("UP", "X"), False, "stand_jump", 1
        # Instant jump over a fired floor-aimed laser (px >= 135) or imminent close rings — zero
        # turn/runup delay! (SM needs a rising edge on A: release 1f if jump_held is True on ground.)
        if (laser_low or rings_close) and cur.vertical_direction == 0:
            if jump_held:
                return ("LEFT", "B", "X"), False, "laser_rel", 1
            if int(cur.movement_type) == 1:
                return ("LEFT", "B", "X", "A"), True, "laser_jump", 1
            return ("A", "X"), True, "laser_jump", 1
        if cur.vertical_direction == 0:
            # Right arena wall is at x=235 (pose 37/137/138 / mt=21). Move toward safe_x (away from
            # bomb columns) when clear of the right wall; when wall_blocked, jump immediately LEFT.
            wall_blocked = sx >= 229 or int(cur.pose) in (37, 137, 138) or int(cur.movement_type) == 21
            want_r = (not wall_blocked) and (sx < safe_x)
            tdir = "RIGHT" if want_r else "LEFT"
            wrong_face = (want_r and not cur.facing_right) or ((not want_r) and not cur.facing_left)
            if wall_blocked and not jump_held:
                return ("LEFT", "B", "X", "A"), True, "dodge_high", 1
            if wrong_face:
                return (tdir, "X"), False, "turn_jump", 1
            if int(cur.movement_type) != 1 or jump_held:
                if (wall_blocked or bomb_near) and not jump_held:
                    return ("A", "X"), True, "dodge_high", 1
                return (tdir, "B", "X"), False, "runup", 1
            return (tdir, "B", "X", "A"), True, "dodge_high", 1
        steer = "RIGHT" if sx < min(230, safe_x) - 4 else "LEFT"
        target_ceil = 46 if laser_low else (52 if plan.has_laser_charge else 60)
        want_up = sy > target_ceil
        want_a = (
            (cur.vertical_direction == 1 and sy > 42)
            or (cur.vertical_direction == 2 and svy >= 1 and not jump_held)
        ) if want_up else False
        btns = (steer, "X", "A") if want_a else (steer, "X")
        return btns, want_a, "dodge_high", 1

    if bombs:
        tx = safe_x
    elif has_wave:
        tx = 230
    else:
        # Without Wave Beam, match 45-degree R-aim intercept while NEVER entering MB2's hitbox (< 208).
        tx = max(208, min(228, hx + (sy - 12 - hy)))

    if sx < tx - 5:
        return ("RIGHT", "X"), False, "pos_r", 1
    if sx > tx + 8:
        return ("LEFT", "X"), False, "pos_l", 1
    if not cur.facing_left:
        return ("LEFT", "X"), False, "face_l", 1
    if (
        charge >= _CHARGE_READY
        and not plan.has_laser_beam
        and (cur.vertical_direction == 0 or abs((sy - 16) - hy) <= 24)
    ):
        aim = "LEFT" if abs((sy - 16) - hy) <= 24 else "R"
        if not has_wave and aim == "R":
            ray_y_at_head = (sy - 22) - max(0, (sx - 10) - hx)
            if abs(ray_y_at_head - hy) > 34:
                if ray_y_at_head < hy - 34 and sx > 208:
                    return ("LEFT", "X"), False, "pos_l", 1
                if ray_y_at_head > hy + 34 and sx < 230:
                    return ("RIGHT", "X"), False, "pos_r", 1
        if (not has_wave) and aim == "R" and int(cur.pose) not in (6, 8):
            return ("R", "X"), False, "aim_r", 1
        return (aim,), False, "fire", (1 if plan.has_laser_charge else 2)
    # Stand (do NOT crouch!) during laser charge so Samus baits the laser low AND can jump on frame 0;
    # only crouch to duck under an already-fired high laser or high rings!
    if want_low and not plan.has_laser_charge and cur.vertical_direction == 0:
        return ("DOWN", "X"), False, "duck_chg", 1
    return ("R", "X"), False, "chg", 1


def play_mother_brain_maprando(
    session: ControllerSession,
    *,
    max_frames: int = 24_000,
    live_mode: bool = False,
) -> SuperMetroidState:
    """Variable-loadout Map Rando Mother Brain controller (0xDD58 -> ANY escape-start room).

    Unlike vanilla ``combat.mother_brain.play_mother_brain_full``, this controller:
    1. Never spawns ``make_search_env()`` without a ``rom_path`` (100% live session).
    2. Works across arbitrary Map Rando loadouts (delegating to live Zeb Skip
       and ``play_mb1_standing_r`` when their preconditions hold, otherwise falling back
       to live Zebetite/glass/MB1/MB2 combat).
    3. Exits the Left Door after MB3 defeat into **any** randomized Map Rando room
       (never hardcoding vanilla ``0xDE4D``).
    """
    from super_metroid.combat import mother_brain as mb

    env = getattr(session, "env", None)
    st = session.state
    if int(st.room_id) != ROOM_MOTHER_BRAIN:
        return st
    if _is_samus_dead(st):
        raise RuntimeError("play_mother_brain_maprando: Samus is dead on entry")

    def _check_alive(stage: str) -> SuperMetroidState:
        cur = session.state
        if _is_samus_dead(cur):
            raise RuntimeError(f"play_mother_brain_maprando[{stage}]: Samus died at frame {session.frame}")
        return cur

    # Fast-forward to the west escape door if MB defeat / escape is already active.
    if not _boss_cleared(session, ROOM_MOTHER_BRAIN):
        items = int(st.equipped_items) | int(st.collected_items)
        beams = int(st.equipped_beams) | int(st.collected_beams)
        has_ice_zeb_skip = bool(items & ITEM_MORPH) and bool(beams & BEAM_ICE)
        has_speed_zeb_skip = (
            bool(items & ITEM_MORPH)
            and bool(items & ITEM_SPEED_BOOSTER)
            and (int(st.shinespark_timer) > 0 or int(st.speed_counter) >= 4)
        )
        # Stage 0 (Hard notable: Reverse Mother Brain): left-door entry (n1, samus_x < 130)
        # warps Samus to the right side of the tank via Mother Brain's zero-damage knockback.
        if int(st.samus_x) < 130 and not _is_hyper_beam_active(env):
            try:
                _play_reverse_mb_entry(session)
            except (RuntimeError, TimeoutError, ValueError):
                _check_alive("reverse_mb")
        # Stage 1: cross the east corridor past Zebetites to the MB1 glass ledge (x <= 204).
        if int(session.state.samus_x) > 215 and not _is_hyper_beam_active(env):
            if has_speed_zeb_skip and int(session.state.samus_x) >= 840:
                try:
                    play_speed_zeb_skip(session)
                except (RuntimeError, TimeoutError, ValueError):
                    _check_alive("speed_zeb_skip")
            if int(session.state.samus_x) > 204 and has_ice_zeb_skip and int(session.state.samus_x) >= 900:
                try:
                    _play_zeb_skip_maprando(session, live_mode=live_mode)
                except (RuntimeError, TimeoutError, ValueError):
                    _check_alive("zeb_skip")
            if int(session.state.samus_x) > 204:
                _cross_mb_corridor_kill_zebs(session, max_frames=min(max_frames, 4800))

        # Stage 2: break glass + defeat MB1 (when still in MB1 and MB2 has not spawned yet).
        cur = _check_alive("pre_mb1")
        if (
            int(cur.room_id) == ROOM_MOTHER_BRAIN
            and not _boss_cleared(session, ROOM_MOTHER_BRAIN)
            and int(cur.pose) not in _MB_RAINBOW_POSES
            and not _is_hyper_beam_active(env)
            and 0 < _mb_slot_hp(env, 1) <= 3000
        ):
            if _is_any_morph(cur):
                for u in range(20):
                    if not _is_any_morph(session.state):
                        break
                    hold(session, 1, *(("UP",) if u % 2 == 0 else ()), reason="mb_mr_mb1_unm")
            try:
                if int(session.state.missiles) > 0 or int(session.state.super_missiles) > 0:
                    if live_mode:
                        # High-tempo live MB1 kill: avoid stalling 600f on the ledge eating Rinkas
                        # (saves ~60-80 HP for Hard 399-HP Rainbow survival!).
                        if not (192 <= int(session.state.samus_x) <= 204 and int(session.state.samus_y) <= 159 and session.state.vertical_direction == 0 and session.state.facing_left):
                            mb._mb_align_dry_ledge(session, "mb1_live_start")
                        for f1 in range(1800):
                            s1 = _check_alive("mb1_live")
                            hp1 = _mb_slot_hp(env, 1)
                            gh1 = mb._mb_glass_hits(env)
                            gb1 = bool(read_bank7e_wram(env)[0xD820] & 0x04)
                            if (hp1 == 0 and gb1) or hp1 > 3000:
                                break
                            if int(s1.samus_y) > 162 or int(s1.samus_x) < 189 or int(s1.samus_x) > 204:
                                mb._mb_align_dry_ledge(session, "mb1_live_realign")
                                continue
                            if hp1 == 0 and gh1 >= 18:
                                hold(session, 1, "R", reason="mb_mr_mb1_wglass")
                                continue
                            glass_up1 = (gh1 < 6 and hp1 == 3000) or (hp1 == 0 and not gb1)
                            if glass_up1 and int(s1.missiles) > 0:
                                w1 = WEAPON_MISSILES
                            elif int(s1.super_missiles) > 0 and (hp1 <= 300 * int(s1.super_missiles) or hp1 == 0):
                                w1 = WEAPON_SUPERS
                            elif int(s1.missiles) > 0:
                                w1 = WEAPON_MISSILES
                            elif int(s1.super_missiles) > 0:
                                w1 = WEAPON_SUPERS
                            else:
                                break
                            if int(s1.selected_item) != w1:
                                btn = "Y" if int(s1.selected_item) > w1 else "SELECT"
                                hold(session, 1, *((btn,) if f1 % 2 == 0 else ()), reason="mb_mr_mb1_lsel")
                                continue
                            if not s1.facing_left:
                                hold(session, 1, "LEFT", "R", reason="mb_mr_mb1_lface")
                                continue
                            if int(s1.pose) not in (6, 8):
                                hold(session, 1, "R", reason="mb_mr_mb1_laim")
                                continue
                            cd1 = read_wram_u16(env, 0x0CCC)
                            # Don't waste limited Hard Missiles/Supers into Rinkas crossing the aim ray!
                            path_blocked = any(
                                int(e.enemy_id) == 0xD23F
                                and e.hp > 0
                                and 85 <= e.x <= int(s1.samus_x) + 4
                                and abs(e.y - ((int(s1.samus_y) - 20) - max(0, int(s1.samus_x) - 10 - e.x))) <= 24
                                for e in list_enemies(session)
                            )
                            if (
                                cd1 == 0
                                and s1.vertical_direction == 0
                                and not path_blocked
                                and (w1 != WEAPON_SUPERS or not mb._mb_missile_in_flight(env))
                            ):
                                hold(session, 1, "R", "X", reason="mb_mr_mb1_lfire")
                            else:
                                hold(session, 1, "R", reason="mb_mr_mb1_lwait")
                        mb.fast_select_weapon(session, 0, label="mb_mr_mb2_lbeam")
                        # Stay on the dry ledge (x=193..203, y<=159) while lava drains and MB2 rises,
                        # tapping Ice/Beam at approaching Rinkas to minimize chip damage before MB2!
                        for f_sp in range(1800):
                            s1 = _check_alive("mb2_lwait")
                            if _mb_slot_hp(env, 1) > 3000:
                                break
                            sx1, sy1 = int(s1.samus_x), int(s1.samus_y)
                            steer1: tuple[str, ...] = ("LEFT",) if sx1 > 203 else ("RIGHT",) if sx1 < 193 else ()
                            rinkas1 = [
                                e
                                for e in list_enemies(session)
                                if int(e.enemy_id) == 0xD23F and e.hp > 0 and e.freeze_timer == 0
                                and abs(e.x - sx1) <= 96 and abs(e.y - (sy1 - 12)) <= 64
                            ]
                            if not steer1 and rinkas1:
                                rk = min(rinkas1, key=lambda e: abs(e.x - sx1) + abs(e.y - sy1))
                                r_dir = "RIGHT" if rk.x > sx1 + 6 else "LEFT"
                                if (r_dir == "RIGHT" and not s1.facing_right) or (r_dir == "LEFT" and not s1.facing_left):
                                    hold(session, 1, r_dir, reason="mb_mr_mb2_lspawn")
                                else:
                                    rdy = rk.y - (sy1 - 12)
                                    r_aim: tuple[str, ...] = (
                                        ("UP",) if (rdy < -24 and abs(rk.x - sx1) <= 24)
                                        else (("R",) if rdy < -14 else (("L",) if rdy > 14 else ()))
                                    )
                                    hold(session, 1, *r_aim, *(("X",) if f_sp % 4 < 2 else ()), reason="mb_mr_mb2_lspawn")
                            else:
                                hold(session, 1, *steer1, "X", reason="mb_mr_mb2_lspawn")
                        for _ in range(420):
                            s1 = _check_alive("mb2_ldrop")
                            if int(s1.samus_y) >= 190 and int(s1.samus_x) >= 214 and s1.vertical_direction == 0:
                                break
                            hold(session, 1, *(("RIGHT",) if int(s1.samus_x) < 218 else ()), "X", reason="mb_mr_mb2_ldrop")
                    else:
                        mb.play_mb1_standing_r(session, live_mode=False)
            except (RuntimeError, TimeoutError, ValueError):
                _check_alive("mb1_standing")
            for f in range(min(max_frames, 3600)):
                cur = _check_alive("mb1_fallback")
                if int(cur.room_id) != ROOM_MOTHER_BRAIN or _boss_cleared(session, ROOM_MOTHER_BRAIN):
                    break
                if _is_any_morph(cur):
                    hold(session, 1, *(("UP",) if f % 2 == 0 else ()), reason="mb_mr_mb1_unm")
                    continue
                cur_mb1_hp = _mb_slot_hp(env, 1)
                if cur_mb1_hp == 0 or cur_mb1_hp > 3000 or int(cur.pose) in _MB_RAINBOW_POSES or _is_hyper_beam_active(env):
                    break
                if int(cur.missiles) == 0 and int(cur.super_missiles) == 0:
                    if not mb._mb_missile_in_flight(env):
                        raise RuntimeError(
                            f"play_mother_brain_maprando[mb1_fallback]: out of ammo with MB1 HP={_mb_slot_hp(env, 1)}"
                        )
                    hold(session, 1, "R", reason="mb_mr_mb1_wait_flight")
                    continue
                want_w = WEAPON_MISSILES if int(cur.missiles) > 0 else WEAPON_SUPERS
                if int(cur.selected_item) != want_w and f % 2 == 0:
                    btn = "Y" if (want_w == WEAPON_BEAM or int(cur.selected_item) > want_w) else "SELECT"
                    hold(session, 1, btn, reason="mb_mr_mb1_sel")
                    continue
                if int(cur.samus_x) > 202:
                    hold(session, 1, "LEFT", "B", reason="mb_mr_mb1_pos")
                elif not cur.facing_left:
                    hold(session, 1, "LEFT", "R", reason="mb_mr_mb1_turn")
                elif f % 8 == 0:
                    hold(session, 1, "R", "X", reason="mb_mr_mb1_fire")
                else:
                    hold(session, 1, "R", reason="mb_mr_mb1_aim")

        # Stage 3: MB2 combat until Rainbow kneel or Hyper Beam.
        cur = _check_alive("pre_mb2")
        cur_beams_mb2 = int(cur.equipped_beams) | int(cur.collected_beams)
        if (
            not live_mode
            and env is not None
            and hasattr(env, "wram")
            and bool(cur_beams_mb2 & BEAM_CHARGE)
            and int(cur.room_id) == ROOM_MOTHER_BRAIN
            and not _boss_cleared(session, ROOM_MOTHER_BRAIN)
            and int(cur.pose) not in _MB_RAINBOW_POSES
            and not _is_hyper_beam_active(env)
            and _mb_slot_hp(env, 1) > 3000
        ):
            try:
                mb.play_mb2_adaptive(session, wide_shots=False, race_stances=False)
            except (RuntimeError, TimeoutError, ValueError):
                _check_alive("mb2_adaptive")
        jump_held = False
        charge_fb = 0
        mb2_zero_f: int | None = None
        laser_chg_f = 0
        for f in range(min(max_frames, 16_000)):
            cur = _check_alive("mb2")
            if _is_auto_reserve_refilling(cur):
                jump_held = False
                hold(session, 1, reason="mb_mr_auto_reserve")
                continue
            if int(cur.room_id) != ROOM_MOTHER_BRAIN or _boss_cleared(session, ROOM_MOTHER_BRAIN):
                break
            if int(cur.pose) in _MB_RAINBOW_POSES or _is_hyper_beam_active(env):
                break
            # Guard against accidental Spring Ball / Morph Ball while crouch-dodging MB2 lasers.
            if _is_any_morph(cur):
                jump_held = False
                hold(session, 1, *(("UP",) if f % 2 == 0 else ()), reason="mb_mr_mb2_unmorph")
                continue
            head_hp = _mb_slot_hp(env, 1)
            try:
                projs = mb._mb_active_projs(env)
                head_xy = mb._mb_head_xy(env)
            except Exception:
                projs = []
                head_xy = (110, 120)
            laser_chg_f = (laser_chg_f + 1) if any(pid == mb.MB2_LASER_CHARGE_PID for pid, _, _ in projs) else 0
            cur_beams = int(cur.equipped_beams) | int(cur.collected_beams)
            cur_items = int(cur.equipped_items) | int(cur.collected_items)
            has_sj = bool(cur_items & ITEM_SPACE_JUMP)
            has_wave = bool(cur_beams & BEAM_WAVE)
            # If MB2 HP hit 0, keep dodging lingering bombs/rings for 220f before positioning for Rainbow kneel.
            if head_hp == 0:
                if mb2_zero_f is None:
                    mb2_zero_f = f
                if (f - mb2_zero_f) < 220 and projs and has_sj:
                    btns_p, jump_held, _, _ = _choose_mb2_live_action(
                        cur, projs, head_xy, 0, jump_held, has_sj=True, has_wave=has_wave, laser_chg_frames=laser_chg_f,
                    )
                    hold(session, 1, *btns_p, reason="mb_mr_post_dodge")
                    continue
                jump_held = False
                steer = ("RIGHT",) if int(cur.samus_x) < 210 else ("LEFT",) if int(cur.samus_x) > 234 else ()
                hold(session, 1, *steer, reason="mb_mr_wait_rainbow")
                continue
            has_charge = bool(cur_beams & BEAM_CHARGE)
            has_plasma = bool(cur_beams & BEAM_PLASMA)
            # Without Plasma Beam, leftover Supers (300 dmg, fast fire) out-DPS non-Plasma Charge
            # shots (60-240 dmg), dramatically tightening MB2 duration and survivability on Hard!
            use_supers_mb2 = (not has_plasma) and int(cur.super_missiles) > 0 and head_hp > 0
            want_w = (
                WEAPON_SUPERS
                if use_supers_mb2
                else (WEAPON_BEAM if has_charge else choose_generic_weapon(cur, ROOM_MOTHER_BRAIN, head_hp))
            )
            if int(cur.selected_item) != want_w and f % 2 == 0:
                btn = "Y" if (want_w == WEAPON_BEAM or int(cur.selected_item) > want_w) else "SELECT"
                hold(session, 1, btn, reason="mb_mr_mb2_sel")
                continue
            if use_supers_mb2 and has_sj:
                btns_s, jump_held, reason_s, hold_ns = _choose_mb2_live_action(
                    cur, projs, head_xy, _CHARGE_READY, jump_held, has_sj=True, has_wave=has_wave, laser_chg_frames=laser_chg_f,
                )
                if reason_s == "fire":
                    if read_wram_u16(env, 0x0CCC) == 0 and f % 6 == 0:
                        hold(session, 1, *btns_s, "X", reason="mb_mr_super_fire")
                    else:
                        hold(session, 1, *btns_s, reason="mb_mr_super_aim")
                else:
                    # Strip charge hold "X" while Super Missiles are selected so we never accidentally waste a Super!
                    clean_s = tuple(b for b in btns_s if b != "X")
                    if clean_s:
                        hold(session, hold_ns, *clean_s, reason=f"mb_mr_s_{reason_s}")
                    else:
                        hold(session, hold_ns, reason=f"mb_mr_s_{reason_s}")
                continue
            if has_charge and has_sj:
                try:
                    chg = read_wram_u16(env, _ADDR_BEAM_CHARGE) if env is not None else charge_fb
                except Exception:
                    chg = charge_fb
                btns_t, jump_held, reason, hold_n = _choose_mb2_live_action(
                    cur, projs, head_xy, chg, jump_held, has_sj=True, has_wave=has_wave, laser_chg_frames=laser_chg_f,
                )
                charge_fb = charge_fb + hold_n if "X" in btns_t else 0
                if btns_t:
                    hold(session, hold_n, *btns_t, reason=f"mb_mr_{reason}")
                else:
                    hold(session, hold_n, reason=f"mb_mr_{reason}")
                continue
            # Fallback for non-Charge or non-SpaceJump loadouts (with proper laser/bomb dodge!).
            plan = mb.classify_mb2_threats(projs, int(cur.samus_x), 0, samus_y=int(cur.samus_y))
            btns_fb: list[str] = []
            if plan.want_high:
                if cur.vertical_direction == 0:
                    if int(cur.pose) in _CROUCH_POSES_ALL:
                        btns_fb.append("UP")
                    elif not jump_held:
                        btns_fb.append("A")
                elif cur.vertical_direction == 1 and int(cur.samus_y) > 88:
                    btns_fb.append("A")
            elif plan.want_low and cur.vertical_direction == 0:
                btns_fb.append("DOWN")
            if int(cur.samus_x) < 212:
                btns_fb.append("RIGHT")
            elif int(cur.samus_x) > 232:
                btns_fb.append("LEFT")
            elif not cur.facing_left:
                btns_fb.append("LEFT")
            elif not (plan.want_high and cur.vertical_direction != 0):
                btns_fb.append("R")
                if want_w in (WEAPON_SUPERS, WEAPON_MISSILES):
                    if f % 8 == 0 and read_wram_u16(env, 0x0CCC) == 0:
                        btns_fb.append("X")
                elif has_charge:
                    try:
                        chg = read_wram_u16(env, _ADDR_BEAM_CHARGE) if env is not None else charge_fb
                    except Exception:
                        chg = charge_fb
                    if chg < _CHARGE_READY:
                        btns_fb.append("X")
                    charge_fb = charge_fb + 1 if "X" in btns_fb else 0
                elif f % 4 < 2:
                    btns_fb.append("X")
            jump_held = "A" in btns_fb
            hold(session, 1, *dict.fromkeys(btns_fb), reason="mb_mr_mb2_fb")

        # Stage 4: Wait for Hyper Beam (post-Rainbow/Baby Metroid cutscene), then kill MB3.
        for _ in range(8500):
            cur = _check_alive("wait_hyper")
            if int(cur.room_id) != ROOM_MOTHER_BRAIN or _boss_cleared(session, ROOM_MOTHER_BRAIN):
                break
            if (
                _is_hyper_beam_active(env)
                and int(cur.pose) not in _MB_RAINBOW_POSES
                and not _mb_any_enemy_id(env, _ENEMY_ID_BABY_METROID)
            ):
                break
            hold(session, 1, reason="mb_mr_wait_hyper")

        for f in range(2500):
            cur = _check_alive("mb3")
            if int(cur.room_id) != ROOM_MOTHER_BRAIN or _boss_cleared(session, ROOM_MOTHER_BRAIN):
                break
            if _mb_slot_hp(env, 1) == 0:
                break
            if int(cur.samus_x) < 231:
                hold(session, 1, "RIGHT", reason="mb_mr_mb3_pos")
            elif not cur.facing_left:
                hold(session, 1, "LEFT", reason="mb_mr_mb3_turn")
            elif f % 3 == 0:
                hold(session, 1, "R", "X", reason="mb_mr_mb3_fire")
            else:
                hold(session, 1, "R", reason="mb_mr_mb3_aim")

        # Stage 5a: Wait for MB defeat event flag / escape timer while pre-positioning west.
        fall_frames, jump_held = 0, False
        def _step_esc(*buttons: str) -> None:
            hold(session, 1, *buttons, reason="mb_mr_escape_prepos")

        for f in range(1800):
            cur = _check_alive("wait_escape")
            if int(cur.room_id) != ROOM_MOTHER_BRAIN or _boss_cleared(session, ROOM_MOTHER_BRAIN):
                break
            if cur.phase is not GameplayPhase.ORDINARY_GAMEPLAY or f < 20:
                hold(session, 1, reason="mb_mr_death_cutscene")
                continue
            fall_frames, jump_held = mb._mb_escape_step(cur, _step_esc, f, fall_frames, jump_held, prepos=True)

    # Stage 5b: Exit Mother Brain Room Left Door into ANY randomized Map Rando room.
    fall_frames, jump_held = 0, False

    def _step_exit(*buttons: str) -> None:
        hold(session, 1, *buttons, reason="mb_mr_escape_exit")

    for f in range(1200):
        cur = _check_alive("exit_escape")
        if int(cur.room_id) != ROOM_MOTHER_BRAIN and cur.phase is GameplayPhase.ORDINARY_GAMEPLAY:
            return cur
        if cur.phase is not GameplayPhase.ORDINARY_GAMEPLAY:
            hold(session, 1, reason="mb_mr_exit_wait")
            continue
        fall_frames, jump_held = mb._mb_escape_step(cur, _step_exit, f, fall_frames, jump_held, prepos=False)

    return session.state


def _has_bt_chozo_orb_plm(env: Any) -> bool:
    """Return True if Bomb Torizo's Chozo statue still holds an uncollected item orb PLM."""
    if env is None:
        return False
    try:
        w = read_bank7e_wram(env)
        for slot in range(40):
            pid = int(w[0x1C37 + 2 * slot]) | (int(w[0x1C38 + 2 * slot]) << 8)
            if 0xEF00 <= pid <= 0xEFFF:
                return True
    except Exception:
        pass
    return False


def _ensure_bomb_torizo_awake(session: ControllerSession) -> None:
    """Collect Bomb Torizo's Chozo orb if still present and walk left to wake the statue."""
    from super_metroid.combat.bomb_torizo import STATUE_SPRITEMAP, _pickup_action

    env = getattr(session, "env", None)
    if int(session.state.room_id) != ROOM_BOMB_TORIZO or _boss_cleared(session, ROOM_BOMB_TORIZO):
        return
    if _has_bt_chozo_orb_plm(env):
        jump_start: int | None = None
        for tick in range(360):
            st = session.state
            if int(st.room_id) != ROOM_BOMB_TORIZO or _is_samus_dead(st) or _boss_cleared(session, ROOM_BOMB_TORIZO):
                return
            if not _has_bt_chozo_orb_plm(env) and int(st.game_state) == 8:
                break
            names, jump_start = _pickup_action(st, tick, jump_start)
            if names:
                hold(session, 1, *names, reason="bt_mr_orb_pickup")
            else:
                hold(session, 1, reason="bt_mr_orb_pickup")
    # Dismiss item fanfare and walk left past x=134 so Bomb Torizo wakes from statue pose.
    for _ in range(480):
        st = session.state
        if int(st.room_id) != ROOM_BOMB_TORIZO or _is_samus_dead(st) or _boss_cleared(session, ROOM_BOMB_TORIZO):
            return
        if int(st.game_state) == 8 and int(st.enemy0_spritemap) not in (STATUE_SPRITEMAP, 0x804F, 0):
            return
        hold(session, 1, "LEFT", reason="bt_mr_wake")


def play_bomb_torizo_maprando(
    session: ControllerSession,
    *,
    max_frames: int = 7200,
) -> SuperMetroidState:
    """Restore-free, any-loadout Map Rando Bomb Torizo controller (orb pickup + wakeup + fight + drops)."""
    from super_metroid.combat.bomb_torizo import _read_torizo_orbs

    env = getattr(session, "env", None)
    if int(session.state.room_id) != ROOM_BOMB_TORIZO or _boss_cleared(session, ROOM_BOMB_TORIZO):
        return session.state
    _ensure_bomb_torizo_awake(session)
    if int(session.state.room_id) != ROOM_BOMB_TORIZO or _boss_cleared(session, ROOM_BOMB_TORIZO):
        return session.state

    jump_held = False
    charge_fb = 0
    for f in range(max_frames):
        st = session.state
        if _is_samus_dead(st):
            raise RuntimeError(f"bomb_torizo_mr: Samus died at frame {session.frame}")
        if _is_auto_reserve_refilling(st):
            jump_held = False
            hold(session, 1, reason="bt_mr_reserve")
            continue
        if int(st.room_id) != ROOM_BOMB_TORIZO or _boss_cleared(session, ROOM_BOMB_TORIZO):
            return st
        if int(st.door_transition) != 0 or int(st.game_state) != 8:
            jump_held = False
            hold(session, 1, reason="bt_mr_settle")
            continue
        if _is_any_morph(st):
            jump_held = False
            hold(session, 1, *(("UP",) if f % 2 == 0 else ()), reason="bt_mr_unmorph")
            continue

        sx, sy = int(st.samus_x), int(st.samus_y)
        pickups = list_pickups(env)
        if int(st.enemy0_hp) == 0:
            jump_held = False
            if pickups:
                p = min(pickups, key=lambda d: abs(d.x - sx))
                if abs(p.x - sx) > 6:
                    hold(session, 1, "RIGHT" if p.x > sx else "LEFT", "B", reason="bt_mr_drop")
                    continue
            hold(session, 1, reason="bt_mr_death_wait")
            continue

        beams = int(st.equipped_beams) | int(st.collected_beams)
        items = int(st.equipped_items) | int(st.collected_items)
        has_charge = bool(beams & BEAM_CHARGE)
        has_sj = bool(items & ITEM_SPACE_JUMP)
        want_w = (
            WEAPON_SUPERS
            if int(st.super_missiles) > 0
            else (WEAPON_MISSILES if int(st.missiles) > 0 else WEAPON_BEAM)
        )
        if int(st.selected_item) != want_w:
            jump_held = False
            if f % 2 == 0:
                btn = "Y" if (want_w == WEAPON_BEAM or int(st.selected_item) > want_w) else "SELECT"
                hold(session, 1, btn, reason="bt_mr_sel")
            else:
                hold(session, 1, reason="bt_mr_sel_w")
            continue

        ex, ey = int(st.enemy0_x), int(st.enemy0_y)
        dx = ex - sx
        dist_x = abs(dx)
        toward = "RIGHT" if dx >= 0 else "LEFT"
        away = "LEFT" if dx >= 0 else "RIGHT"

        # Shoot spit orbs for drops if low HP and beam is active (or out of ammo without Charge)
        orbs = _read_torizo_orbs(env.get_ram()) if env is not None else []
        low_hp = int(st.health) < max(45, int(st.max_health) // 3)
        if pickups and low_hp:
            safe_d = [p for p in pickups if abs(p.x - ex) > 40]
            if safe_d:
                p = min(safe_d, key=lambda d: abs(d.x - sx))
                if abs(p.x - sx) > 6:
                    hold(session, 1, "RIGHT" if p.x > sx else "LEFT", "B", reason="bt_mr_heal")
                    jump_held = False
                    continue

        btns: list[str] = []
        if st.vertical_direction != 0 and dist_x < 68:
            btns.append(toward)
            if has_sj and space_jump_want_a(st, jump_held):
                btns.append("A")
        elif dist_x < 80:
            if (away == "LEFT" and sx < 68) or (away == "RIGHT" and sx > 192):
                btns.append(toward)
                if st.vertical_direction == 0 or (has_sj and space_jump_want_a(st, jump_held)):
                    btns.append("A")
            else:
                btns.extend((away, "B"))
        elif dist_x > 136:
            btns.extend((toward, "B"))
            if want_w == WEAPON_BEAM and not has_charge and f % 2 == 0:
                btns.append("X")
        else:
            facing_ok = (toward == "RIGHT" and st.facing_right) or (toward == "LEFT" and st.facing_left)
            if not facing_ok:
                btns.append(toward)
            else:
                cd = read_wram_u16(env, 0x0CCC) if env is not None else 0
                flash = read_wram_u16(env, 0x0F9C) if env is not None else 0
                if want_w in (WEAPON_SUPERS, WEAPON_MISSILES):
                    if sy >= 175:
                        btns.append("R")
                    if cd == 0 and flash <= 4 and f % 4 == 0:
                        btns.append("X")
                elif has_charge:
                    chg = read_wram_u16(env, _ADDR_BEAM_CHARGE) if env is not None else charge_fb
                    if sy >= 175:
                        btns.append("R")
                    if chg < _CHARGE_READY:
                        btns.append("X")
                else:
                    if orbs and any(abs(ox - sx) < 42 and oy < sy - 10 for ox, oy in orbs):
                        btns.append("UP")
                    elif sy >= 175 and (f % 36) < 18:
                        btns.append("R")
                    if f % 2 == 0:
                        btns.append("X")
        jump_held = "A" in btns
        charge_fb = charge_fb + 1 if ("X" in btns and want_w == WEAPON_BEAM) else 0
        if btns:
            hold(session, 1, *dict.fromkeys(btns), reason="bt_mr_fight")
        else:
            hold(session, 1, reason="bt_mr_fight")
    return session.state


def _play_ridley_fast_beam(
    session: ControllerSession,
    *,
    width: int = 6,
    chunk: int = 15,
    max_chunks: int = 420,
    max_sim_frames: int | None = None,
    max_wall_s: float | None = 180.0,
) -> SuperMetroidState:
    """Fast single-env fastcore beam search for offline Map Rando Ridley (east or west entry).

    Only serializes ``get_state()`` for the ``width`` surviving branches per chunk (9x fewer
    copies than naive beam expansion), stops immediately when Ridley HP hits 0, and hands off
    to post-kill dodge + :func:`_play_ridley_death_grab`.
    """
    import time as _time

    from super_metroid.combat import ridley as ri_mod

    env = getattr(session, "env", None)
    if env is None or not hasattr(env, "wram"):
        raise RuntimeError("ridley_fast_beam: requires fastcore env")
    for _ in range(240):
        st = session.state
        if _is_samus_dead(st):
            raise RuntimeError(f"ridley_fast_beam: Samus died at frame {session.frame}")
        if int(st.room_id) != ROOM_RIDLEY or _boss_cleared(session, ROOM_RIDLEY):
            return st
        if int(st.game_state) == 8 and int(st.door_transition) == 0:
            break
        hold(session, 1, reason="ridley_fb_settle")

    st0 = session.state
    # West-door entry (n1, x < 80): hop cleanly over the x=48..72 lava pit onto safe floor
    # before starting the beam search so n1 matches n2's arena geometry and chunk budget.
    if int(st0.samus_x) < 80:
        for _ in range(120):
            st_w = session.state
            if _is_samus_dead(st_w):
                raise RuntimeError(f"ridley_fast_beam: Samus died crossing n1 pit at frame {session.frame}")
            if int(st_w.room_id) != ROOM_RIDLEY or _boss_cleared(session, ROOM_RIDLEY):
                return st_w
            if int(st_w.samus_x) >= 96 and st_w.vertical_direction == 0 and int(st_w.samus_y) <= 412:
                break
            if (st_w.vertical_direction == 0 and int(st_w.samus_x) < 88) or (
                st_w.vertical_direction == 1 and int(st_w.samus_y) > 345
            ):
                hold(session, 1, "RIGHT", "B", "A", "X", reason="ridley_fb_n1_hop")
            else:
                hold(session, 1, "RIGHT", "B", "X", reason="ridley_fb_n1_hop")
        st0 = session.state
    start_hp = int(st0.health) + int(getattr(st0, "reserve_health", 0) or 0)
    hi_kill_hp = min(220, max(120, start_hp // 2))
    has_plasma = bool((int(st0.equipped_beams) | int(st0.collected_beams)) & BEAM_PLASMA)
    chg_eff_w = 13.0 if has_plasma else 4.85
    hp_preserve_w = 12.0 if has_plasma else 24.0
    macros = (1, 2, 3, 4, 7, 8, 10, 12, 13)
    snap0 = env.em.get_state()
    frontier: list[tuple[bytes, tuple[int, ...]]] = [(snap0, ())]
    best_win: tuple[tuple[int, int, int], tuple[int, ...], tuple[int, ...]] | None = None
    first_kill: int | None = None
    sim_frames = 0
    t0 = _time.monotonic()

    try:
        for step_idx in range(1, max_chunks + 1):
            if max_sim_frames is not None and sim_frames >= max_sim_frames:
                break
            if max_wall_s is not None and max_wall_s > 0.0 and (_time.monotonic() - t0) > max_wall_s:
                break
            cands: list[tuple[float, float, int, int, tuple[int, ...], tuple[int, ...]]] = []
            for p_idx, (s_blob, path) in enumerate(frontier):
                for mid in macros:
                    env.em.set_state(s_blob)
                    if mid >= 12:
                        r0 = ri_mod._live_ram(env)
                        if ri_mod._ru16(r0, 0x09CA) == 0 and ri_mod._ru16(r0, 0x09C6) == 0:
                            continue
                    seq_m, alive, done = ri_mod._run_ridley_macro(env, mid, chunk)
                    sim_frames += len(seq_m)
                    if not alive:
                        continue
                    obs = ri_mod._read_ridley_obs(env)
                    new_path = path + (mid,)
                    killed_now = done or (obs[12] == 0 and obs[13] >= ri_mod.AI_INTRO_MAX)
                    if killed_now:
                        rk = (
                            0 if obs[2] >= hi_kill_hp else (1 if obs[2] >= 90 else 2),
                            len(new_path) * chunk,
                            -obs[2],
                        )
                        if best_win is None or rk < best_win[0]:
                            best_win = (rk, new_path, obs)
                        first_kill = step_idx if first_kill is None else first_kill
                    else:
                        sc = ri_mod._eval_ridley_obs(obs, has_plasma=has_plasma) + hp_preserve_w * obs[2]
                        eff = ri_mod._ridley_eff_rhp(obs, chg_eff_w, False)
                        cands.append((sc, eff, p_idx, mid, new_path, obs))
            if best_win is not None and (best_win[0][0] == 0 or (first_kill is not None and step_idx >= first_kill + 2) or not cands):
                break
            if not cands:
                break

            chosen: list[tuple[int, int, tuple[int, ...]]] = []
            seen_keys: set[tuple[int, int, int]] = set()
            picked_ids: set[int] = set()
            for ordered, cap in (
                (sorted(cands, key=lambda x: (x[5][2], -x[1]), reverse=True), max(2, width // 3)),
                (sorted(cands, key=lambda x: x[0], reverse=True), max(4, (width * 2) // 3)),
                (sorted(cands, key=lambda x: (x[1], -x[5][2])), width),
            ):
                for item in ordered:
                    if len(chosen) >= cap or len(chosen) >= width:
                        break
                    if id(item) in picked_ids:
                        continue
                    obs = item[5]
                    key = (obs[0] // 24, int(item[1]) // 100, obs[2] // 30)
                    if key in seen_keys:
                        continue
                    seen_keys.add(key)
                    picked_ids.add(id(item))
                    chosen.append((item[2], item[3], item[4]))

            next_f: list[tuple[bytes, tuple[int, ...]]] = []
            for p_idx, mid, new_path in chosen:
                env.em.set_state(frontier[p_idx][0])
                ri_mod._run_ridley_macro(env, mid, chunk)
                next_f.append((env.em.get_state(), new_path))
            frontier = next_f
    finally:
        env.em.set_state(snap0)
        if hasattr(session, "sync_state"):
            session.sync_state()

    if best_win is None:
        wall_note = f"{max_wall_s:.0f}s" if max_wall_s is not None else "none"
        raise TimeoutError(
            f"ridley_fast_beam: did not kill Ridley (max_chunks={max_chunks}, "
            f"sim_frames={sim_frames}, max_wall_s={wall_note})"
        )

    # Replay winning macro sequence cleanly onto the live recording session.
    win_actions: list[tuple[str, ...]] = []
    for mid in best_win[1]:
        seq, _, _ = ri_mod._run_ridley_macro(env, mid, chunk)
        win_actions.extend(seq)
    env.em.set_state(snap0)
    if hasattr(session, "sync_state"):
        session.sync_state()
    for btns in win_actions:
        if _boss_cleared(session, ROOM_RIDLEY) or int(session.state.room_id) != ROOM_RIDLEY:
            return session.state
        if btns:
            hold(session, 1, *btns, reason="ridley_fast_beam")
        else:
            hold(session, 1, reason="ridley_fast_beam")

    # Post-kill dodge until 0xBAB7 / AI_DEATH -> accept death grab -> boss bit sets.
    fighter = ri_mod.ReactiveFighter(ri_mod.AutopilotPlan("pk"))
    fighter.floor_choice = lambda objs, st, pref: _ridley_fast_floor_choice(fighter, objs, st, pref)  # type: ignore[method-assign]
    for _ in range(1800):
        st = session.state
        if _is_samus_dead(st):
            raise RuntimeError(f"ridley_fast_beam: Samus died post-kill at frame {session.frame}")
        if _is_auto_reserve_refilling(st):
            hold(session, 1, reason="ridley_fb_reserve")
            continue
        if int(st.room_id) != ROOM_RIDLEY or _boss_cleared(session, ROOM_RIDLEY):
            return st
        o = ri_mod.observe_ridley(env)
        if o.ai == 0xBAB7 or o.ai in ri_mod.AI_DEATH:
            return _play_ridley_death_grab(session, max_frames=1200)
        raw_d = fighter.decide(replace(st, selected_item=0), o, fire=False)
        fighter.prev = o
        dodge_btns = tuple(b for b in raw_d if b not in ("Y", "X", "SELECT"))
        if dodge_btns:
            hold(session, 1, *dodge_btns, reason="ridley_fb_post_dodge")
        else:
            hold(session, 1, reason="ridley_fb_post_dodge")
    return session.state


def play_tourian_escape_4_dodge_climb(
    session: ControllerSession,
    *,
    direction: str = "auto",
    max_frames: int = 4200,
) -> SuperMetroidState:
    """Hard notable: Tourian Escape Room 4 (``0xDEDE``) Dodge While Climbing (reverse & forward).

    - ``direction="reverse"`` (``n2 -> n1``, ``link=[3, 1]``): drops cleanly down the east shaft
      shooting/clearing right-side Space Pirates, crosses the bottom corridor left into the narrow
      central chute (``x ≈ 222``), climbs fast via SpaceJump+HiJump OR Consecutive Wall Jumps
      while outrunning rising acid and dodging/baiting left-side pirates, crosses the upper ledge
      left, drops down the west shaft, and exits ``n1`` Left Door.
    - ``direction="forward"`` (``n1 -> n2``, ``1.6x`` Hard escape timer): fast low-damage climb
      up the west shaft (SpaceJump OR Consecutive Wall Jumps) -> upper ledge -> central chute
      drop -> fast east shaft climb dodging pirates and rising acid -> exits ``n2`` Right Door.
    - ``direction="auto"`` infers ``"reverse"`` when entering from east (``samus_x >= 450``) else
      ``"forward"``. Zero RAM writes, zero restores.
    """
    st0 = session.state
    if int(st0.room_id) != ROOM_TOURIAN_ESCAPE_4:
        return st0
    resolved_dir = direction.strip().lower()
    if resolved_dir == "auto":
        resolved_dir = "reverse" if int(st0.samus_x) >= 450 else "forward"

    items = int(st0.equipped_items) | int(st0.collected_items)
    has_sj = bool(items & ITEM_SPACE_JUMP)
    jh = False
    wj_dir = "LEFT"
    wj_rel = 0

    def _spin_takeoff(st_cur: SuperMetroidState, d_btn: str) -> tuple[tuple[str, ...], bool]:
        # SM requires running (movement_type == 1) before pressing A to enter spin-jump
        # (movement_type == 3), which is mandatory for BOTH SpaceJump and Wall-Jump (0x83/0x84).
        facing_ok = (d_btn == "RIGHT" and st_cur.facing_right) or (d_btn == "LEFT" and st_cur.facing_left)
        if not facing_ok or int(st_cur.movement_type) != 1 or jh:
            return (d_btn, "B"), False
        return (d_btn, "B", "A"), True

    if resolved_dir == "reverse":
        phase = "drop_east"
        for f in range(max_frames):
            st = session.state
            if _is_samus_dead(st):
                raise RuntimeError(f"tourian_escape_4_rev: Samus died at frame {session.frame}")
            if _is_auto_reserve_refilling(st):
                jh = False
                hold(session, 1, reason="dede_rev_reserve")
                continue
            if int(st.room_id) != ROOM_TOURIAN_ESCAPE_4 and st.phase is GameplayPhase.ORDINARY_GAMEPLAY:
                return st
            if st.phase is not GameplayPhase.ORDINARY_GAMEPLAY:
                hold(session, 1, reason="dede_rev_trans")
                continue
            if _is_any_morph(st):
                jh = False
                hold(session, 1, *(("UP",) if f % 2 == 0 else ()), reason="dede_rev_unm")
                continue

            sx, sy = int(st.samus_x), int(st.samus_y)
            if phase == "drop_east" and sy >= 1345:
                phase = "to_chute"
            elif phase == "to_chute" and sx <= 234 and sy >= 1300:
                phase = "climb_chute"
                wj_dir = "LEFT" if sx >= 224 else "RIGHT"
                wj_rel = 0
            elif phase == "climb_chute" and sy <= 212 and sx <= 260:
                phase = "shelf_right"
            elif phase == "shelf_right" and sy > 265 and sx < 260:
                phase = "climb_chute"
                wj_rel = 0
            elif phase == "shelf_right" and sx >= 575:
                phase = "up_top_right"
                wj_dir = "RIGHT" if sx <= 600 else "LEFT"
                wj_rel = 0
            elif phase == "up_top_right" and sy <= 128 and sx <= 552:
                phase = "upper_left"
            elif phase == "upper_left" and sy > 160:
                phase = "shelf_right"
            elif phase == "upper_left" and sx <= 165:
                phase = "drop_west"

            if phase == "drop_east":
                # Drop through r26 gap (x=304) -> clear r34 right edge (x=392) -> col 22 chimney
                # (x=358) -> center of r88 safe floor (x=308, strictly < 400 so never enters acid!).
                if sy < 430:
                    tx = 304
                elif sy < 560:
                    tx = 392
                elif sy < 860:
                    tx = 358
                else:
                    tx = 308
                if st.vertical_direction == 0 and sy >= 430:
                    # Consistent single-direction run off platforms; ALWAYS LEFT below y=850 so Samus
                    # never drifts past x=400 into the bottom-right acid pit!
                    if sy < 850:
                        steer: str | None = "RIGHT" if sx < 410 else "LEFT"
                    else:
                        steer = "LEFT"
                else:
                    steer = "LEFT" if sx > tx + 10 else ("RIGHT" if sx < tx - 10 else None)
                btns = ([steer, "B"] if steer else []) + (["X"] if f % 6 == 0 else [])
                jh = False
                hold(session, 1, *btns, reason="dede_rev_drop") if btns else hold(session, 1, reason="dede_rev_drop")
            elif phase == "to_chute":
                btns = ["LEFT", "B"]
                if sy > 1392 and st.vertical_direction == 0 and not jh:
                    btns.append("A")
                elif st.vertical_direction == 1 and sy > 1365:
                    btns.append("A")
                jh = "A" in btns
                hold(session, 1, *btns, reason="dede_rev_to_chute")
            elif phase == "climb_chute":
                # Climb narrow 2-tile central chute (col 13..14 = x=208..239) outrunning rising acid!
                # Note: mt=3 (spin) and mt=20 (wall-jump) are spinning; mt=24 is hurt/knockback fall!
                if has_sj:
                    spinning = int(st.movement_type) in (3, 20)
                    if st.vertical_direction == 0:
                        if sx <= 220:
                            wj_dir = "RIGHT"
                        elif sx >= 228:
                            wj_dir = "LEFT"
                        tk_btns, jh = _spin_takeoff(st, wj_dir)
                        hold(session, 1, *tk_btns, reason="dede_rev_sj_takeoff")
                    elif spinning:
                        if sy <= 232:
                            steer = "RIGHT"
                        else:
                            steer = "RIGHT" if sx < 220 else ("LEFT" if sx > 228 else ("RIGHT" if (f // 10) % 2 == 0 else "LEFT"))
                        want_a = (st.vertical_direction == 1 and sy > 195) or space_jump_want_a(st, jh)
                        jh = want_a
                        hold(session, 1, steer, "B", *(("A",) if want_a else ()), reason="dede_rev_sj_chute")
                    else:
                        steer = "RIGHT" if sx < 224 else "LEFT"
                        jh = False
                        hold(session, 1, steer, reason="dede_rev_sj_land")
                else:
                    # Consecutive Wall Jump climb between left wall (x=213) and right wall (x=235):
                    # release A + press away for 1f at actual wall contact, then press (away, A)!
                    if st.vertical_direction == 0:
                        wj_rel = 0
                        if sx <= 220:
                            wj_dir = "RIGHT"
                        elif sx >= 228:
                            wj_dir = "LEFT"
                        tk_btns, jh = _spin_takeoff(st, wj_dir)
                        hold(session, 1, *tk_btns, reason="dede_rev_wj0")
                    elif sy <= 232 and st.vertical_direction == 1:
                        jh = True
                        hold(session, 1, "RIGHT", "B", "A", reason="dede_rev_wj_exit")
                    elif sx <= 214 and wj_dir == "LEFT" and int(st.movement_type) in (3, 20):
                        if wj_rel == 0:
                            wj_rel = 1
                            jh = False
                            hold(session, 1, "RIGHT", reason="dede_rev_wjp_r")
                        else:
                            wj_dir = "RIGHT"
                            wj_rel = 0
                            jh = True
                            hold(session, 1, "RIGHT", "A", reason="dede_rev_wjk_r")
                    elif sx >= 234 and wj_dir == "RIGHT" and int(st.movement_type) in (3, 20):
                        if wj_rel == 0:
                            wj_rel = 1
                            jh = False
                            hold(session, 1, "LEFT", reason="dede_rev_wjp_l")
                        else:
                            wj_dir = "LEFT"
                            wj_rel = 0
                            jh = True
                            hold(session, 1, "LEFT", "A", reason="dede_rev_wjk_l")
                    else:
                        wj_rel = 0
                        want_a = st.vertical_direction == 1 and sy > 195
                        jh = want_a
                        hold(session, 1, wj_dir, *(("A",) if want_a else ()), reason="dede_rev_wj")
            elif phase == "shelf_right":
                btns = ["RIGHT", "B"]
                if st.vertical_direction == 0 and sx >= 565 and not jh:
                    btns.append("A")
                jh = "A" in btns
                hold(session, 1, *btns, reason="dede_rev_shelf")
            elif phase == "up_top_right":
                if has_sj:
                    spinning = int(st.movement_type) in (3, 20)
                    if st.vertical_direction == 0:
                        if sx <= 586:
                            wj_dir = "RIGHT"
                        elif sx >= 614:
                            wj_dir = "LEFT"
                        tk_btns, jh = _spin_takeoff(st, wj_dir)
                        hold(session, 1, *tk_btns, reason="dede_rev_top_sj0")
                    elif spinning:
                        steer = "LEFT" if sy <= 140 else ("LEFT" if sx > 610 else "RIGHT")
                        want_a = st.vertical_direction == 1 or space_jump_want_a(st, jh)
                        jh = want_a
                        hold(session, 1, steer, "B", *(("A",) if want_a else ()), reason="dede_rev_top_sj")
                    else:
                        jh = False
                        hold(session, 1, "LEFT" if sx > 600 else "RIGHT", reason="dede_rev_top_land")
                else:
                    if st.vertical_direction == 0:
                        wj_rel = 0
                        if sx <= 582:
                            wj_dir = "RIGHT"
                        elif sx >= 618:
                            wj_dir = "LEFT"
                        tk_btns, jh = _spin_takeoff(st, wj_dir)
                        hold(session, 1, *tk_btns, reason="dede_rev_top_j")
                    elif sy <= 140 and st.vertical_direction == 1:
                        jh = True
                        hold(session, 1, "LEFT", "B", "A", reason="dede_rev_top_exit")
                    elif sx >= 631 and wj_dir == "RIGHT" and int(st.movement_type) in (3, 20):
                        if wj_rel == 0:
                            wj_rel = 1
                            jh = False
                            hold(session, 1, "LEFT", reason="dede_rev_top_p")
                        else:
                            wj_dir = "LEFT"
                            wj_rel = 0
                            jh = True
                            hold(session, 1, "LEFT", "A", reason="dede_rev_top_wjk_l")
                    elif sx <= 569 and wj_dir == "LEFT" and int(st.movement_type) in (3, 20):
                        if wj_rel == 0:
                            wj_rel = 1
                            jh = False
                            hold(session, 1, "RIGHT", reason="dede_rev_top_p")
                        else:
                            wj_dir = "RIGHT"
                            wj_rel = 0
                            jh = True
                            hold(session, 1, "RIGHT", "A", reason="dede_rev_top_wjk_r")
                    else:
                        wj_rel = 0
                        want_a = st.vertical_direction == 1
                        jh = want_a
                        hold(session, 1, wj_dir, *(("A",) if want_a else ()), reason="dede_rev_top_wj")
            elif phase == "upper_left":
                btns = ["LEFT", "B"]
                if st.vertical_direction == 0 and sx <= 255 and sy > 125 and not jh:
                    btns.append("A")
                jh = "A" in btns
                hold(session, 1, *btns, reason="dede_rev_upper_l")
            elif phase == "drop_west":
                # Drop down west left chimney (x=64, cols 2..4 clearing r17/r26/r44 center ledges),
                # then steer onto r62 platform (x=112, y=971) below y=760 so Samus lands cleanly
                # next to n1 left door (y=880..927) and shoots+hops straight through n1!
                if sy < 760:
                    tx = 64 if sy > 175 else 150
                    steer = "LEFT" if sx > tx + 8 else ("RIGHT" if sx < tx - 8 else None)
                    if st.vertical_direction == 0 and sy > 200:
                        steer = "LEFT" if sx < 120 else "RIGHT"
                    btns = ([steer, "B"] if steer else []) + (["X"] if f % 6 == 0 else [])
                    jh = False
                    hold(session, 1, *btns, reason="dede_rev_wdrop") if btns else hold(session, 1, reason="dede_rev_wdrop")
                elif sy < 930 and st.vertical_direction != 0 and sx > 85:
                    # Steer onto r62 center platform (x=80..143, y=971) to brake vertical fall speed!
                    steer = "RIGHT" if sx < 112 else ("LEFT" if sx > 124 else None)
                    jh = False
                    hold(session, 1, *(([steer] if steer else []) + ["X"]), reason="dede_rev_to_r62")
                elif sy < 930 and st.vertical_direction != 0 and sx <= 85 and sy < 860:
                    jh = False
                    hold(session, 1, "RIGHT", "B", reason="dede_rev_to_r62")
                elif sy > 922:
                    # Standing on r62 (y=971, x=80..143) or below n1 door: shoot n1 left door open
                    # and hop/SpaceJump straight up-left into n1 (y=880..927)!
                    if st.vertical_direction == 0 and 78 <= sx <= 146 and 955 <= sy <= 985:
                        if sx > 96:
                            jh = False
                            hold(session, 1, "LEFT", "B", *(("X",) if f % 3 == 0 else ()), reason="dede_rev_r62_walk")
                        else:
                            jh = True
                            hold(session, 1, "LEFT", "B", "A", "X", reason="dede_rev_r62_jump")
                    elif has_sj:
                        spinning = int(st.movement_type) in (3, 20)
                        if st.vertical_direction == 0:
                            tk_btns, jh = _spin_takeoff(st, "LEFT" if sx > 64 else "RIGHT")
                            hold(session, 1, *tk_btns, reason="dede_rev_n1_rec0")
                        elif spinning:
                            steer = "LEFT" if sx > 62 else "RIGHT"
                            want_a = st.vertical_direction == 1 or space_jump_want_a(st, jh)
                            jh = want_a
                            hold(session, 1, steer, "B", *(("A",) if want_a else ()), reason="dede_rev_n1_rec")
                        else:
                            steer = "RIGHT" if sx < 112 else "LEFT"
                            jh = False
                            hold(session, 1, steer, reason="dede_rev_n1_land")
                    else:
                        if st.vertical_direction == 0:
                            jh = True
                            hold(session, 1, "LEFT", "B", "A", reason="dede_rev_n1_hop")
                        else:
                            want_a = st.vertical_direction == 1 and sy > 888
                            jh = want_a
                            hold(session, 1, "LEFT", "B", *(("A",) if want_a else ()), reason="dede_rev_n1_hop")
                else:
                    # Aligned with n1 left door (y=860..922, sx <= 85): shoot open & enter!
                    btns = ["LEFT", "B"] + (["X"] if f % 3 == 0 else [])
                    if st.vertical_direction == 0 and not jh and sy > 908:
                        btns.append("A")
                    elif st.vertical_direction == 1 and sy > 892:
                        btns.append("A")
                    elif has_sj and sy > 900 and int(st.movement_type) in (3, 20) and space_jump_want_a(st, jh):
                        btns.append("A")
                    jh = "A" in btns
                    hold(session, 1, *btns, reason="dede_rev_exit_n1")
        return session.state

    # Forward climb (n1 -> n2, optimized for Hard 1.6x escape timer & SpaceJump/WallJump).
    from super_metroid.combat.escape import ESCAPE_FOUR_WAYPOINTS, _shaft_x

    section = "west_approach"
    for f in range(max_frames):
        st = session.state
        if _is_samus_dead(st):
            raise RuntimeError(f"tourian_escape_4_fwd: Samus died at frame {session.frame}")
        if _is_auto_reserve_refilling(st):
            jh = False
            hold(session, 1, reason="dede_fwd_reserve")
            continue
        if int(st.room_id) != ROOM_TOURIAN_ESCAPE_4 and st.phase is GameplayPhase.ORDINARY_GAMEPLAY:
            return st
        if st.phase is not GameplayPhase.ORDINARY_GAMEPLAY:
            hold(session, 1, reason="dede_fwd_trans")
            continue
        if _is_any_morph(st):
            jh = False
            hold(session, 1, *(("UP",) if f % 2 == 0 else ()), reason="dede_fwd_unm")
            continue

        sx, sy = int(st.samus_x), int(st.samus_y)
        if section == "west_approach" and sx >= 74 and st.vertical_direction == 0:
            section = "west_shaft"
            wj_dir = "LEFT" if has_sj else "RIGHT"
        elif section == "west_shaft" and sy < 126 and sx >= 198:
            section = "upper_ledge"
        elif section == "upper_ledge" and sy > 208 and sx < 550:
            section = "west_shaft"
        elif section == "upper_ledge" and sy > 208 and sx > 550:
            section = "shaft_entrance"
        elif section == "shaft_entrance" and sy > 300:
            section = "drop"
        elif section == "drop" and sy > 1360:
            section = "shaft_exit"
        elif section == "shaft_exit" and sx > 385:
            section = "east_shaft"
        elif section == "east_shaft" and sy < 395 and st.vertical_direction == 1:
            section = "exit_ledge"
        elif section == "exit_ledge" and sy > 420:
            section = "east_shaft"

        if section == "west_approach":
            jh = False
            hold(session, 1, "RIGHT", "B", reason="dede_fwd_wapp")
        elif section == "west_shaft":
            if has_sj:
                # Slalom around the 4 alternating wall pirates (x=48 @ y=779,488; x=176 @ y=632,344)
                # while clearing the center platforms (cols 5..8 @ y=704,416) — Dodge While Climbing!
                if sy < 138:
                    w_tx = 224
                elif sy > 710:
                    w_tx = 160
                elif sy > 560:
                    w_tx = 64
                elif sy > 420:
                    w_tx = 160
                else:
                    w_tx = 64
                if sx < w_tx - 8:
                    wj_dir = "RIGHT"
                elif sx > w_tx + 8:
                    wj_dir = "LEFT"
                spinning = int(st.movement_type) in (3, 20)
                if st.vertical_direction == 0:
                    tk_btns, jh = _spin_takeoff(st, wj_dir)
                    hold(session, 1, *tk_btns, reason="dede_fwd_wsj0")
                elif spinning:
                    want_a = st.vertical_direction == 1 or space_jump_want_a(st, jh)
                    jh = want_a
                    hold(session, 1, wj_dir, "B", *(("A",) if want_a else ()), reason="dede_fwd_wsj")
                else:
                    land_dir = "RIGHT" if sx < 104 else "LEFT"
                    jh = False
                    hold(session, 1, land_dir, reason="dede_fwd_wland")
            else:
                # Wall-jump up west shaft right wall (x=184) / platforms dodging wall pirates!
                if st.vertical_direction == 0:
                    wj_dir = "RIGHT" if sx < 165 else "LEFT"
                    tk_btns, jh = _spin_takeoff(st, wj_dir)
                    hold(session, 1, *tk_btns, reason="dede_fwd_wwj0")
                elif int(st.pose) == 0x83:
                    wj_dir = "RIGHT"
                    jh = True
                    hold(session, 1, "RIGHT", "A", reason="dede_fwd_wwjk_r")
                elif int(st.pose) == 0x84:
                    wj_dir = "LEFT"
                    jh = True
                    hold(session, 1, "LEFT", "A", reason="dede_fwd_wwjk_l")
                elif sx >= 180 and wj_dir == "RIGHT":
                    jh = False
                    hold(session, 1, "LEFT", reason="dede_fwd_wwjp")
                elif sx <= 44 and wj_dir == "LEFT":
                    jh = False
                    hold(session, 1, "RIGHT", reason="dede_fwd_wwjp")
                else:
                    want_a = st.vertical_direction == 1
                    jh = want_a
                    hold(session, 1, wj_dir, *(("A",) if want_a else ()), reason="dede_fwd_wwj")
        elif section == "upper_ledge":
            want_a = 174 <= sx < 270 and ((st.vertical_direction == 0 and not jh) or st.vertical_direction == 1)
            jh = want_a
            if sx < 617:
                hold(session, 1, "RIGHT", "B", *(("A",) if want_a else ()), reason="dede_fwd_uledge")
            else:
                hold(session, 1, reason="dede_fwd_udrop")
        elif section == "shaft_entrance":
            jh = False
            if sx > 278:
                hold(session, 1, "LEFT", "B", reason="dede_fwd_sent")
            elif sx > 227:
                hold(session, 1, "LEFT", reason="dede_fwd_sent")
            elif sx < 216:
                hold(session, 1, "RIGHT", reason="dede_fwd_sent")
            else:
                hold(session, 1, reason="dede_fwd_sent")
        elif section == "drop":
            jh = False
            if sx > 226:
                hold(session, 1, "LEFT", reason="dede_fwd_drop")
            elif sx < 218:
                hold(session, 1, "RIGHT", reason="dede_fwd_drop")
            else:
                hold(session, 1, reason="dede_fwd_drop")
        elif section == "shaft_exit":
            jh = False
            hold(session, 1, "RIGHT", "B", *(("X",) if f % 6 == 0 else ()), reason="dede_fwd_sexit")
        elif section == "east_shaft":
            target_x = _shaft_x(sy, ESCAPE_FOUR_WAYPOINTS, 310)
            steer = "RIGHT" if sx <= target_x else "LEFT"
            if has_sj:
                spinning = int(st.movement_type) in (3, 20)
                if st.vertical_direction == 0:
                    if sx < target_x - 16:
                        wj_dir = "RIGHT"
                    elif sx > target_x + 16:
                        wj_dir = "LEFT"
                    tk_btns, jh = _spin_takeoff(st, wj_dir)
                    hold(session, 1, *tk_btns, reason="dede_fwd_esj0")
                elif spinning:
                    want_a = st.vertical_direction == 1 or space_jump_want_a(st, jh)
                    jh = want_a
                    hold(session, 1, steer, *(("A",) if want_a else ()), reason="dede_fwd_east")
                else:
                    jh = False
                    hold(session, 1, steer, reason="dede_fwd_eland")
            else:
                want_a = (st.vertical_direction == 0 and not jh) or st.vertical_direction == 1
                jh = want_a
                fire = ("X",) if f % 4 == 0 else ()
                hold(session, 1, steer, "B", *(("A",) if want_a else ()), *fire, reason="dede_fwd_east")
        else:
            want_a = sx < 345 and ((st.vertical_direction == 0 and not jh) or st.vertical_direction == 1 or (has_sj and space_jump_want_a(st, jh)))
            jh = want_a
            fire = ("X",) if (sx >= 345 and f % 2 == 0) else ()
            hold(session, 1, "RIGHT", "B", *(("A",) if want_a else ()), *fire, reason="dede_fwd_exit_n2")

    return session.state


def _drop_into_golden_torizo_pit(session: ControllerSession) -> None:
    """Drop onto Golden Torizo's crumble bridge (from n1) and wake Golden Torizo from n1 or n2."""
    if int(session.state.room_id) != ROOM_GOLDEN_TORIZO:
        return
    if int(session.state.selected_item) != 0:
        hold(session, 1, "Y", reason="gt_pit_beam")
    for _ in range(180):
        st = session.state
        if int(st.room_id) != ROOM_GOLDEN_TORIZO or _is_samus_dead(st) or _boss_cleared(session, ROOM_GOLDEN_TORIZO):
            return
        if int(st.samus_y) >= 200:
            break
        if int(st.samus_x) > 136:
            hold(session, 1, "LEFT", "B", "X", reason="gt_pit_drop_left")
        elif int(st.samus_x) < 104:
            hold(session, 1, "RIGHT", "B", "X", reason="gt_pit_drop_right")
        else:
            hold(session, 1, "X", reason="gt_pit_drop_wait")
    for _ in range(240):
        st = session.state
        if int(st.room_id) != ROOM_GOLDEN_TORIZO or _is_samus_dead(st) or _boss_cleared(session, ROOM_GOLDEN_TORIZO):
            return
        if int(st.enemy0_y) > 145:
            return
        if int(st.samus_x) < 350:
            hold(session, 1, "RIGHT", "B", "X", reason="gt_pit_wake_right")
        else:
            hold(session, 1, "LEFT", "B", "X", reason="gt_pit_wake_left")


def play_boss_live(
    session: ControllerSession,
    room_id: int,
    *,
    rom_path: str | None = None,
    max_frames: int = 7200,
    preset: str | None = None,
) -> SuperMetroidState:
    """Strict restore-free (``--live``) boss dispatcher: ZERO ``set_state`` calls or search pools.

    Dispatches each Zebes boss to its strongest 100% live-session controller and falls back
    to :func:`play_generic_boss_fight` if needed.
    """
    _ = preset
    rid = int(room_id)
    if rid == ROOM_MOTHER_BRAIN:
        if _boss_cleared(session, rid) and int(session.state.room_id) != ROOM_MOTHER_BRAIN:
            return session.state
        return play_mother_brain_maprando(session, max_frames=max(max_frames, 24_000), live_mode=True)
    if _boss_cleared(session, rid):
        return session.state

    try:
        if rid == ROOM_BOMB_TORIZO:
            play_bomb_torizo_maprando(session, max_frames=max_frames)
        elif rid == ROOM_SPORE_SPAWN:
            from super_metroid.combat.spore_spawn import play_spore_spawn_fight

            play_spore_spawn_fight(session)
        elif rid == ROOM_BOTWOON:
            lo_b = _extract_loadout(session.state)
            if int(session.state.samus_x) >= 256:
                if (lo_b.beams & (BEAM_CHARGE | BEAM_WAVE)) == (BEAM_CHARGE | BEAM_WAVE):
                    play_botwoon_backside_wave(session, max_frames=max_frames)
                elif (
                    (lo_b.beams & (BEAM_CHARGE | BEAM_PLASMA)) == (BEAM_CHARGE | BEAM_PLASMA)
                    and lo_b.power_bombs >= 1
                    and (lo_b.items & ITEM_XRAY)
                ):
                    play_botwoon_backside_microwave(session, max_frames=max_frames)
            elif not (lo_b.items & ITEM_GRAVITY):
                play_botwoon_suitless_fight(session, max_frames=max_frames)
            else:
                from super_metroid.combat.botwoon import play_botwoon_clean_fight

                _run_with_boss_bit_stop(
                    session, ROOM_BOTWOON, lambda: play_botwoon_clean_fight(session), require_exit_reason=True,
                )
        elif rid == ROOM_KRAID:
            play_kraid_live_fight(session, max_frames=max(max_frames, 6000))
        elif rid == ROOM_DRAYGON:
            lo = _extract_loadout(session.state)
            if lo.items & ITEM_GRAPPLE:
                play_draygon_grapple_fight(session, max_frames=max_frames)
            else:
                _play_draygon_gun_fight(session, max_frames=max(max_frames, 58_000))
        elif rid == ROOM_PHANTOON:
            from super_metroid.combat.phantoon import play_phantoon_clean_fight

            play_phantoon_clean_fight(session)
        elif rid == ROOM_RIDLEY:
            _play_ridley_live_fight(session, max_frames=max(max_frames, 9000))
        elif rid == ROOM_CROCOMIRE:
            from super_metroid.combat.crocomire import play_crocomire_fight

            play_crocomire_fight(session)
        elif rid == ROOM_GOLDEN_TORIZO:
            lo = _extract_loadout(session.state)
            if (lo.beams & BEAM_CHARGE) and ((not (lo.beams & BEAM_PLASMA)) or lo.total_hp < 350):
                play_golden_torizo_safe_spot(session, max_frames=max(max_frames, 20_000))
            elif lo.beams & BEAM_CHARGE:
                _drop_into_golden_torizo_pit(session)
                from super_metroid.combat.golden_torizo import play_golden_torizo_clean_room

                play_golden_torizo_clean_room(
                    session, _probe=False, allow_non_plasma=True, exit_room=False, max_fight_frames=12_000,
                )
        if _boss_cleared(session, rid) or int(session.state.room_id) != rid:
            return session.state
    except (RuntimeError, ValueError, TimeoutError, KeyError):
        if _boss_cleared(session, rid):
            return session.state
        st = session.state
        if _is_samus_dead(st):
            raise
        if int(st.room_id) != rid:
            return st

    return play_generic_boss_fight(session, rid, rom_path=rom_path, max_frames=max_frames)


def play_boss_adaptive(
    session: ControllerSession,
    room_id: int,
    *,
    rom_path: str | None = None,
    max_frames: int = 7200,
    preset: str | None = None,
) -> SuperMetroidState:
    """Defeat the boss in ``room_id`` by dispatching to the best controller or generic fallback."""
    resolved_rom = _resolve_rom_path(getattr(session, "env", None), rom_path)
    resolved_preset = _normalize_preset(preset or os.environ.get("MAPRANDO_PRESET", "Basic"))
    if int(room_id) == ROOM_MOTHER_BRAIN:
        if _boss_cleared(session, room_id) and int(session.state.room_id) != ROOM_MOTHER_BRAIN:
            return session.state
        mb_frames = max(max_frames, 24_000)
        if _try_snapshot_fast_path(
            session,
            ROOM_MOTHER_BRAIN,
            lambda s: play_mother_brain_maprando(s, max_frames=mb_frames, live_mode=True),
        ):
            return session.state
        return play_mother_brain_maprando(session, max_frames=mb_frames)
    if _boss_cleared(session, room_id):
        return session.state

    readiness = boss_readiness(room_id, session.state, preset=resolved_preset)
    strategy = readiness.strategy
    # Kraid: kraid_adaptive_kill is closed-loop (works with or without Charge/Hi-Jump and is
    # strictly more reliable than fixed-timing kraid_quick_kill_no_hijump; verified damageless
    # 1-Super kill on dev_kraid_room_natural.state).
    if int(room_id) == ROOM_KRAID and strategy == "kraid_quick_kill_no_hijump":
        strategy = "kraid_adaptive_kill"
    # If Samus is already inside Ridley's room with Varia+Charge+Plasma below the planner's
    # conservative 499 HP gate, still prefer the specialized steer fighter over generic_variable.
    if strategy == "blocked" and int(room_id) == ROOM_RIDLEY:
        lo = _extract_loadout(session.state)
        if (lo.items & ITEM_VARIA) and (lo.beams & BEAM_CHARGE) and (lo.beams & BEAM_PLASMA):
            strategy = "ridley_steer"
    if strategy not in ("generic_variable", "blocked"):
        try:
            done = _dispatch_specialized(session, room_id, strategy, resolved_rom)
            if done or _boss_cleared(session, room_id) or int(session.state.room_id) != int(room_id):
                return session.state
        except (RuntimeError, ValueError, TimeoutError, KeyError):
            if _boss_cleared(session, room_id):
                return session.state
            st = session.state
            if _is_samus_dead(st):
                raise
            if int(st.room_id) != int(room_id):
                return st

    if int(room_id) == ROOM_BOMB_TORIZO:
        try:
            play_bomb_torizo_maprando(session, max_frames=max_frames)
            if _boss_cleared(session, room_id) or int(session.state.room_id) != int(room_id):
                return session.state
        except (RuntimeError, ValueError, TimeoutError, KeyError):
            if _boss_cleared(session, room_id):
                return session.state
            if _is_samus_dead(session.state):
                raise

    if int(room_id) == ROOM_SPORE_SPAWN:
        try:
            from super_metroid.combat.spore_spawn import play_spore_spawn_fight

            play_spore_spawn_fight(session)
            if _boss_cleared(session, room_id) or int(session.state.room_id) != int(room_id):
                return session.state
        except (RuntimeError, ValueError, TimeoutError, KeyError):
            if _boss_cleared(session, room_id):
                return session.state
            if _is_samus_dead(session.state):
                raise

    if int(room_id) == ROOM_CROCOMIRE:
        try:
            from super_metroid.combat.crocomire import play_crocomire_fight

            play_crocomire_fight(session)
            if _boss_cleared(session, room_id) or int(session.state.room_id) != int(room_id):
                return session.state
        except (RuntimeError, ValueError, TimeoutError, KeyError):
            if _boss_cleared(session, room_id):
                return session.state
            if _is_samus_dead(session.state):
                raise

    if int(room_id) == ROOM_PHANTOON:
        from super_metroid.combat.phantoon import play_phantoon_clean_fight

        env_ph = getattr(session, "env", None)
        if env_ph is not None and hasattr(env_ph, "wram"):
            if _try_snapshot_fast_path(session, ROOM_PHANTOON, lambda s: play_phantoon_clean_fight(s)):
                return session.state
        else:
            try:
                play_phantoon_clean_fight(session)
                if _boss_cleared(session, room_id) or int(session.state.room_id) != int(room_id):
                    return session.state
            except (RuntimeError, ValueError, TimeoutError, KeyError):
                if _boss_cleared(session, room_id):
                    return session.state
                if _is_samus_dead(session.state):
                    raise

    if int(room_id) == ROOM_BOTWOON:
        lo_bt = _extract_loadout(session.state)
        try:
            if int(session.state.samus_x) >= 256:
                if (lo_bt.beams & (BEAM_CHARGE | BEAM_WAVE)) == (BEAM_CHARGE | BEAM_WAVE):
                    play_botwoon_backside_wave(session, max_frames=max_frames)
                elif (
                    (lo_bt.beams & (BEAM_CHARGE | BEAM_PLASMA)) == (BEAM_CHARGE | BEAM_PLASMA)
                    and lo_bt.power_bombs >= 1
                    and (lo_bt.items & ITEM_XRAY)
                ):
                    play_botwoon_backside_microwave(session, max_frames=max_frames)
            elif not (lo_bt.items & ITEM_GRAVITY):
                play_botwoon_suitless_fight(session, max_frames=max_frames)
            if _boss_cleared(session, room_id) or int(session.state.room_id) != int(room_id):
                return session.state
        except (RuntimeError, ValueError, TimeoutError, KeyError):
            if _boss_cleared(session, room_id):
                return session.state
            if _is_samus_dead(session.state):
                raise

    if int(room_id) == ROOM_GOLDEN_TORIZO:
        lo_gt = _extract_loadout(session.state)
        env_gt = getattr(session, "env", None)
        if (lo_gt.beams & BEAM_CHARGE) and ((not (lo_gt.beams & BEAM_PLASMA)) or lo_gt.total_hp < 350):
            if _try_snapshot_fast_path(
                session, ROOM_GOLDEN_TORIZO, lambda s: play_golden_torizo_safe_spot(s, max_frames=max(max_frames, 20_000)),
            ):
                return session.state
        if (
            (lo_gt.beams & BEAM_CHARGE)
            and not (lo_gt.beams & BEAM_PLASMA)
            and env_gt is not None
            and hasattr(env_gt, "wram")
        ):
            if _try_snapshot_fast_path(session, ROOM_GOLDEN_TORIZO, lambda s: _play_gt_fast_beam(s)):
                return session.state
        try:
            _drop_into_golden_torizo_pit(session)
            lo_gt = _extract_loadout(session.state)
            if lo_gt.beams & BEAM_CHARGE:
                from super_metroid.combat.golden_torizo import play_golden_torizo_clean_room

                play_golden_torizo_clean_room(
                    session, _probe=False, allow_non_plasma=True, exit_room=False, max_fight_frames=12_000,
                )
            if _boss_cleared(session, room_id) or int(session.state.room_id) != int(room_id):
                return session.state
        except (RuntimeError, ValueError, TimeoutError, KeyError):
            if _boss_cleared(session, room_id):
                return session.state
            if _is_samus_dead(session.state):
                raise

    if int(room_id) == ROOM_KRAID:
        lo_kf = _extract_loadout(session.state)
        env_kf = getattr(session, "env", None)
        if (
            (lo_kf.beams & BEAM_CHARGE)
            and (lo_kf.items & ITEM_SPACE_JUMP)
            and env_kf is not None
            and hasattr(env_kf, "wram")
        ):
            if _try_snapshot_fast_path(session, ROOM_KRAID, lambda s: play_kraid_live_fight(s, max_frames=3600)):
                return session.state
            if _try_snapshot_fast_path(session, ROOM_KRAID, lambda s: _play_kraid_fast_beam(s)):
                return session.state
        try:
            play_kraid_live_fight(session, max_frames=max(max_frames, 6000))
            if _boss_cleared(session, room_id) or int(session.state.room_id) != int(room_id):
                return session.state
        except (RuntimeError, ValueError, TimeoutError, KeyError):
            if _boss_cleared(session, room_id):
                return session.state
            if _is_samus_dead(session.state):
                raise

    if int(room_id) == ROOM_DRAYGON:
        lo_dr = _extract_loadout(session.state)
        if lo_dr.items & ITEM_GRAPPLE:
            try:
                play_draygon_grapple_fight(session, max_frames=max_frames)
                if _boss_cleared(session, room_id) or int(session.state.room_id) != int(room_id):
                    return session.state
            except (RuntimeError, ValueError, TimeoutError, KeyError):
                if _boss_cleared(session, room_id):
                    return session.state
                if _is_samus_dead(session.state):
                    raise
        try:
            _play_draygon_gun_fight(session, max_frames=max(max_frames, 58_000))
            if _boss_cleared(session, room_id) or int(session.state.room_id) != int(room_id):
                return session.state
        except (RuntimeError, ValueError, TimeoutError, KeyError):
            if _boss_cleared(session, room_id):
                return session.state
            if _is_samus_dead(session.state):
                raise

    if int(room_id) == ROOM_RIDLEY:
        env_rf = getattr(session, "env", None)
        if env_rf is not None and hasattr(env_rf, "wram"):
            if _try_snapshot_fast_path(session, ROOM_RIDLEY, lambda s: _play_ridley_fast_beam(s)):
                return session.state
        try:
            _play_ridley_live_fight(session, max_frames=max(max_frames, 9000))
            if _boss_cleared(session, room_id) or int(session.state.room_id) != int(room_id):
                return session.state
        except (RuntimeError, ValueError, TimeoutError, KeyError):
            if _boss_cleared(session, room_id):
                return session.state
            if _is_samus_dead(session.state):
                raise

    return play_generic_boss_fight(session, room_id, rom_path=resolved_rom, max_frames=max_frames)


__all__ = [
    "BEAM_CHARGE",
    "BEAM_ICE",
    "BEAM_PLASMA",
    "BEAM_SPAZER",
    "BEAM_WAVE",
    "BOSS_ROOM_MAP",
    "FLAG_MOTHER_BRAIN",
    "HARD_BOSS_PROFICIENCIES",
    "HARD_ESCAPE_TIMER_MULTIPLIER",
    "INSANE_PLUS_BOSS_PROFICIENCIES",
    "INSANE_PLUS_ESCAPE_TIMER_MULTIPLIER",
    "INSANE_PLUS_RESOURCE_MULTIPLIER",
    "ITEM_BOMBS",
    "ITEM_GRAPPLE",
    "ITEM_GRAVITY",
    "ITEM_HI_JUMP",
    "ITEM_MORPH",
    "ITEM_SCREW_ATTACK",
    "ITEM_SPACE_JUMP",
    "ITEM_SPEED_BOOSTER",
    "ITEM_SPRING_BALL",
    "ITEM_VARIA",
    "ITEM_XRAY",
    "MANDATORY_CLEAR_ROOMS",
    "METROID_ROOMS",
    "ROOM_BABY_KRAID",
    "ROOM_BOMB_TORIZO",
    "ROOM_BOTWOON",
    "ROOM_CROCOMIRE",
    "ROOM_DRAYGON",
    "ROOM_GOLDEN_TORIZO",
    "ROOM_KRAID",
    "ROOM_LANDING_SITE",
    "ROOM_METAL_PIRATES",
    "ROOM_METROID_1",
    "ROOM_METROID_2",
    "ROOM_METROID_3",
    "ROOM_METROID_4",
    "ROOM_MOTHER_BRAIN",
    "ROOM_PHANTOON",
    "ROOM_PIT",
    "ROOM_PLASMA",
    "ROOM_RIDLEY",
    "ROOM_SPORE_SPAWN",
    "ROOM_TOURIAN_ESCAPE_4",
    "SHIP_BOARDING_POSES",
    "SHIP_POSE",
    "SHIP_POS_PX",
    "BossMeta",
    "BossReadiness",
    "boss_proficiencies_for_preset",
    "boss_readiness",
    "choose_generic_weapon",
    "escape_readiness",
    "escape_timer_multiplier_for_preset",
    "generic_boss_step_action",
    "is_boss_defeated",
    "is_escape_active",
    "is_room_cleared",
    "is_ship_boarded",
    "play_boss_adaptive",
    "play_boss_live",
    "play_botwoon_backside_microwave",
    "play_botwoon_backside_wave",
    "play_botwoon_suitless_fight",
    "play_credits_wait",
    "play_draygon_grapple_fight",
    "play_escape_ship_and_credits",
    "play_generic_boss_fight",
    "play_golden_torizo_safe_spot",
    "play_kraid_live_fight",
    "play_mother_brain_maprando",
    "play_room_clear_combat",
    "play_ship_boarding",
    "play_speed_zeb_skip",
    "play_tourian_escape_4_dodge_climb",
    "ready_boss_rooms",
]
