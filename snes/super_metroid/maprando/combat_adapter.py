"""Variable-loadout boss readiness, adaptive dispatch, generic fighter, and escape helper for Map Rando.

Evaluates boss readiness across arbitrary randomized item/beam/ammo combinations
(Basic Map Rando logic), dispatches to the strongest existing specialized boss
controller when its preconditions hold, and falls back to a RAM-driven generic
variable-loadout boss fighter when loadouts or entry states diverge from vanilla.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable
from dataclasses import dataclass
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
_ENEMY_ID_METROID = 0xDD7F
_ENEMY_ID_BABY_METROID = 0xECBF
_HYPER_BEAM_EQUIPPED = 0x1009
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


def boss_readiness(room_id: int, state_or_inv: Any) -> BossReadiness:
    """Evaluate Basic Map Rando boss readiness and pick the best strategy for ``room_id``."""
    meta = BOSS_ROOM_MAP.get(int(room_id))
    if meta is None:
        raise KeyError(f"Unknown boss room_id: 0x{int(room_id):04X}")

    lo = _extract_loadout(state_or_inv)
    items, beams = lo.items, lo.beams
    total_hp = lo.total_hp
    ammo_eq = lo.ammo_eq
    missiles, supers = lo.missiles, lo.supers

    has_varia = bool(items & ITEM_VARIA)
    has_gravity = bool(items & ITEM_GRAVITY)
    has_morph = bool(items & ITEM_MORPH)
    has_bombs = bool(items & ITEM_BOMBS)
    has_hijump = bool(items & ITEM_HI_JUMP)
    has_space_jump = bool(items & ITEM_SPACE_JUMP)
    has_speed = bool(items & ITEM_SPEED_BOOSTER)
    has_grapple = bool(items & ITEM_GRAPPLE)

    has_charge = bool(beams & BEAM_CHARGE)
    has_ice = bool(beams & BEAM_ICE)
    has_wave = bool(beams & BEAM_WAVE)
    has_spazer = bool(beams & BEAM_SPAZER)
    has_plasma = bool(beams & BEAM_PLASMA)

    missing: list[str] = []

    if room_id == ROOM_BOMB_TORIZO:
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
            min_energy=99,
            min_ammo_eq=0 if (has_charge or has_space_jump) else (500 if has_morph else 1000),
        )

    if room_id == ROOM_SPORE_SPAWN:
        if not has_morph:
            missing.append("Morph")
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
        if (has_charge or ammo_eq >= 1200) and total_hp >= 150:
            return BossReadiness(
                boss_id=meta.boss_id,
                room_id=meta.room_id,
                flag_name=meta.flag_name,
                ready=True,
                strategy="generic_variable",
                missing_requirements=(),
                min_energy=150,
                min_ammo_eq=0 if has_charge else 1200,
            )
        if not (has_charge or ammo_eq >= 1200):
            missing.append("Charge or AmmoEq>=1200 or 3+Supers")
        if total_hp < 150:
            missing.append("Energy>=150 (or quick-kill ammo)")
        return BossReadiness(
            boss_id=meta.boss_id,
            room_id=meta.room_id,
            flag_name=meta.flag_name,
            ready=False,
            strategy="blocked",
            missing_requirements=tuple(missing),
            min_energy=150,
            min_ammo_eq=1000 if has_charge else 1200,
        )

    if room_id == ROOM_PHANTOON:
        if not (has_charge or ammo_eq >= 2500):
            missing.append("Charge or AmmoEq>=2500")
        if total_hp < 150:
            missing.append("Energy>=150")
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
            min_energy=150,
            min_ammo_eq=0 if has_charge else 2500,
        )

    if room_id == ROOM_BOTWOON:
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
        if not (has_varia or total_hp >= 399):
            missing.append("Varia or Energy>=399")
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
            min_energy=99 if has_varia else 399,
            min_ammo_eq=0 if has_charge else 1500,
        )

    if room_id == ROOM_GOLDEN_TORIZO:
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
        if not has_varia:
            missing.append("Varia")
        if total_hp < 499:
            missing.append("Energy>=499")
        has_beam_dps = has_charge and (has_plasma or has_spazer)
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
            min_energy=499,
            min_ammo_eq=0 if has_beam_dps else 18000,
        )

    # ROOM_MOTHER_BRAIN (0xDD58)
    # Rainbow Beam deals 300 dmg with Varia (600 without); match mother_brain.py MB_MIN_SURVIVAL_HP=340.
    req_hp = 340 if has_varia else 640
    has_zeb_skip = has_morph and has_bombs and has_hijump and has_ice
    req_mb1_ammo = 4500 if has_zeb_skip else 8500
    if not has_varia:
        missing.append("Varia")
    if total_hp < req_hp:
        missing.append(f"Energy>={req_hp}")
    if ammo_eq < req_mb1_ammo:
        label = "Glass+MB1" if has_zeb_skip else "Zebetites+Glass+MB1"
        missing.append(f"AmmoEq>={req_mb1_ammo} ({label})")
    if not (has_charge or ammo_eq >= 18000):
        missing.append("Charge or AmmoEq>=18000 (MB2)")
    if not missing:
        if has_varia and has_zeb_skip and has_charge:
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
        min_ammo_eq=req_mb1_ammo if has_charge else max(req_mb1_ammo, 18000),
    )


def ready_boss_rooms(
    state_or_inv: Any,
    defeated_flags: Collection[str] = frozenset(),
) -> frozenset[int]:
    """Return all undefeated boss ``room_id``s currently ready for ``state_or_inv``."""
    defeated = frozenset(defeated_flags)
    ready: list[int] = []
    for room_id, meta in BOSS_ROOM_MAP.items():
        if meta.flag_name in defeated or meta.boss_id in defeated:
            continue
        if room_id == ROOM_MOTHER_BRAIN and (defeated & _MOTHER_BRAIN_LEGACY_FLAGS):
            continue
        if boss_readiness(room_id, state_or_inv).ready:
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

    Avoids raging Phantoon with Supers while ``target_hp > 600``.
    """
    lo = _extract_loadout(state_or_inv)
    if lo.supers > 0 and not (room_id == ROOM_PHANTOON and target_hp > 600):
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

        if is_morph(int(st.pose)):
            jump_held = False
            try:
                unmorph(session)
            except Exception:
                hold(session, 1, "UP", reason=f"generic_{boss_tag}_unmorph")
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
) -> tuple[str, float]:
    """Analytical restore-free turret-shot dodge scorer for Draygon's Room."""
    shots = tuple(shots_v)
    if not shots:
        if samus_x < want_x - 20:
            return "RIGHT", 9999.0
        if samus_x > want_x + 20:
            return "LEFT", 9999.0
        return "IDLE", 9999.0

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
    if same_side and ady <= 22 and adx <= 185:
        return "HORIZ", True
    if same_side and ddy < -12 and abs(adx - ady) <= 26 and dist <= 195:
        return "R", True
    if same_side and ddy > 12 and abs(adx - ady) <= 26 and dist <= 195:
        return "L", True
    if adx <= 22 and -185 <= ddy <= -8:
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
    """Restore-free, zero-ammo, entry-door-agnostic Draygon Grapple Electrocution fight.

    Works from either Draygon entry door (n1 left or n2 right), requires zero Missiles/Supers,
    performs zero live state restores (``--live`` compliant), dodges turret shots analytically,
    electrocutes Draygon on the sparking broken turret once grabbed, and sweeps drops until
    ``$7E:D82C`` bit 0 sets.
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
        morphed = int(st.pose) in _DRAYGON_MORPH_POSES or is_morph(int(st.pose))

        # Boss HP hit 0: dodge remaining turret shots & sweep drops until boss bit sets.
        if bhp == 0:
            fire_hold, last_aim = 0, None
            if morphed:
                hold(session, 1, *(("UP",) if frame_index % 2 == 0 else ()), reason="draygon_grapple_unmorph")
                continue
            drop_xy = _nearest_safe_drop(ram, int(st.samus_x), int(st.samus_y), dx, dy)
            drops = list_pickups(env)
            want_x = (
                float(drop_xy[0])
                if drop_xy is not None
                else (float(min(drops, key=lambda p: abs(p.x - int(st.samus_x))).x) if drops else 260.0)
            )
            if shots_v:
                opt, _ = _draygon_pick_dodge(int(st.samus_x), int(st.samus_y), int(st.vertical_direction), shots_v, want_x=want_x)
                _draygon_apply_dodge(session, opt, reason="draygon_grapple_death_dodge")
            elif (drop_xy is not None or drops) and abs(want_x - int(st.samus_x)) > 8:
                hold(session, 1, "RIGHT" if want_x > int(st.samus_x) else "LEFT", "B", reason="draygon_grapple_drop")
            else:
                hold(session, 1, reason="draygon_grapple_death_wait")
            continue

        # Pre-select Grapple Beam whenever upright.
        if int(st.selected_item) != _DRAYGON_WEAPON_GRAPPLE and not morphed:
            if frame_index % 2 == 0:
                hold(session, 1, "SELECT", reason="draygon_grapple_sel")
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
            aim, has_same_side = _draygon_grapple_aim(int(st.samus_x), int(st.samus_y), int(st.pose), broken)
            if not has_same_side:
                grab_mash += 1
                hold(session, 1, "LEFT" if grab_mash % 2 else "RIGHT", reason="draygon_grapple_mash")
                continue
            if gfn == _DRAYGON_GRAPPLE_EXTEND and fire_hold < 18:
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
            if phase.startswith("swoop") and dy >= 275 and abs(dx - int(st.samus_x)) < 155:
                if not morphed and frame_index % 2 == 0:
                    hold(session, 1, "DOWN", reason="draygon_grapple_morph")
                else:
                    hold(session, 1, reason="draygon_grapple_morph_wait")
                continue
            if morphed:
                hold(session, 1, *(("UP",) if frame_index % 2 == 0 else ()), reason="draygon_grapple_unmorph")
                continue
            # If entering from vanilla right door (n2 top-right ledge), step off left onto floor.
            if int(st.samus_y) < 200 and int(st.samus_x) > 395:
                hold(session, 1, "LEFT", "B", reason="draygon_grapple_drop_ledge")
                continue
            opt, _ = _draygon_pick_dodge(int(st.samus_x), int(st.samus_y), int(st.vertical_direction), shots_v, want_x=260.0)
            _draygon_apply_dodge(session, opt, reason="draygon_grapple_dodge")
        elif phase in ("goop_l", "goop_r"):
            if morphed:
                hold(session, 1, *(("UP",) if frame_index % 2 == 0 else ()), reason="draygon_grapple_unmorph")
                continue
            # Prefer goop_r grab (Draygon carries Samus facing LEFT toward broken TL turret).
            tx_g = 250.0 if phase == "goop_r" else 160.0
            if shots_v:
                opt, min_d = _draygon_pick_dodge(int(st.samus_x), int(st.samus_y), int(st.vertical_direction), shots_v, want_x=tx_g)
                if min_d < 56.0:
                    _draygon_apply_dodge(session, opt, reason="draygon_grapple_goop_dodge")
                    continue
            if int(st.samus_x) < tx_g - 8:
                hold(session, 1, "RIGHT", "B", reason="draygon_grapple_goop_pos")
            elif int(st.samus_x) > tx_g + 8:
                hold(session, 1, "LEFT", "B", reason="draygon_grapple_goop_pos")
            else:
                hold(session, 1, reason="draygon_grapple_goop_wait")
        elif phase == "chase":
            if morphed:
                hold(session, 1, *(("UP",) if frame_index % 2 == 0 else ()), reason="draygon_grapple_unmorph")
                continue
            if int(st.samus_x) < dx - 6:
                hold(session, 1, "RIGHT", "B", reason="draygon_grapple_chase")
            elif int(st.samus_x) > dx + 6:
                hold(session, 1, "LEFT", "B", reason="draygon_grapple_chase")
            else:
                hold(session, 1, reason="draygon_grapple_chase_wait")
        else:
            hold(session, 1, reason="draygon_grapple_idle")

    return session.state


def play_kraid_live_fight(
    session: ControllerSession,
    *,
    max_frames: int = 6000,
) -> SuperMetroidState:
    """Restore-free, closed-loop Kraid fight (0 ``set_state`` calls, any loadout).

    Phase 1 (left entry ledge): opens Kraid's mouth with Charge Beam (if owned) or
    1 Missile, then lands 2 Supers on the wide half-open mouth window for 600 dmg
    (1000 -> 400 HP) with zero damage taken.
    Phase 2 (full-height Kraid, or any loadout/entry that didn't finish in Phase 1):
    tracks Kraid's live head coordinates (enemy slot 1), uses Space Jump (or grounded
    hops) to hover at mouth height (``e1y - 41``) when his mouth is open and eye height
    (``e1y - 60``) with Beam when closed (also harvesting free rock/claw drops), firing
    Supers/Missiles/Charge into the open mouth until ``$7E:D829`` bit 0 sets.
    """
    from super_metroid.combat.kraid import (
        KRAID_ANIMATION,
        KRAID_FUNCTION,
        KRAID_HALF_OPEN_MOUTH,
        KRAID_PHASE_ONE_THINKING,
        body_hp,
    )

    env = getattr(session, "env", None)
    start_frame = int(session.frame)
    mouth_open_anims = frozenset({0x96F4, 0x96FC, 0x9704})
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

    # Phase 1 left-ledge opener when entering from left door (x < 140) and Kraid hasn't risen yet.
    if (
        not _done_or_check()
        and int(st0.samus_x) < 140
        and body_hp(st0) > 0
        and env is not None
        and read_wram_u16(env, 0x0F78 + 0x40 + 6) > 300
    ):
        for _ in range(60):
            if _done_or_check():
                return session.state
            st = session.state
            if 60 <= int(st.samus_x) <= 64 and st.vertical_direction == 0 and int(st.velocity_x) == 0:
                break
            if int(st.samus_x) < 60:
                hold(session, 1, "RIGHT", reason="kraid_live_ledge")
            elif int(st.samus_x) > 64:
                hold(session, 1, "LEFT", reason="kraid_live_ledge")
            else:
                hold(session, 1, reason="kraid_live_ledge")
        if not session.state.facing_right:
            hold(session, 1, "RIGHT", reason="kraid_live_face")

        eye_w = WEAPON_BEAM if has_charge else (WEAPON_MISSILES if int(session.state.missiles) > 0 else WEAPON_SUPERS)
        for f in range(16):
            if int(session.state.selected_item) == eye_w:
                break
            btn = "Y" if (eye_w == WEAPON_BEAM or int(session.state.selected_item) > eye_w) else "SELECT"
            hold(session, 1, *(("Y",) if (btn == "Y" and f % 2 == 0) else (("SELECT",) if f % 2 == 0 else ())), reason="kraid_live_sel_eye")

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
            hold(session, 14, *(("X",) if has_charge else ()), reason="kraid_live_eye_wait")
            for k in range(22):
                if _done_or_check():
                    return session.state
                keys: list[str] = []
                if k < 16:
                    keys.append("A")
                if has_charge:
                    if k < 14:
                        keys.append("X")
                elif k == 12:
                    keys.append("X")
                hold(session, 1, *keys, reason="kraid_live_eye_shot")

            mouth_w = (
                WEAPON_SUPERS
                if int(session.state.super_missiles) > 0
                else (WEAPON_MISSILES if int(session.state.missiles) > 0 else WEAPON_BEAM)
            )
            mouth_ready = False
            for f in range(200):
                if _done_or_check():
                    return session.state
                if int(session.state.selected_item) != mouth_w:
                    btn = "Y" if (mouth_w == WEAPON_BEAM or int(session.state.selected_item) > mouth_w) else "SELECT"
                    hold(session, 1, *((btn,) if f % 2 == 0 else ()), reason="kraid_live_sel_mouth")
                    continue
                if read_wram_u16(env, KRAID_ANIMATION) == KRAID_HALF_OPEN_MOUTH:
                    mouth_ready = True
                    break
                hold(session, 1, reason="kraid_live_mouth_wait")

            if mouth_ready and mouth_w in (WEAPON_SUPERS, WEAPON_MISSILES):
                hold(session, 8, reason="kraid_live_p1_lead")
                for _ in range(2):
                    if _done_or_check() or body_hp(session.state) == 0:
                        break
                    for _ in range(30):
                        if session.state.vertical_direction == 0 or _done_or_check():
                            break
                        hold(session, 1, reason="kraid_live_p1_land")
                    cur_an = read_wram_u16(env, KRAID_ANIMATION) if env is not None else 0
                    if cur_an not in mouth_open_anims or body_hp(session.state) == 0:
                        break
                    for k in range(6):
                        if _done_or_check() or body_hp(session.state) == 0:
                            break
                        keys = (["A"] if k < 5 else []) + (["X"] if k == 5 else [])
                        hold(session, 1, *keys, reason="kraid_live_p1_volley")

    # Phase 2 closed-loop combat (works with any loadout, Space Jump or grounded, left or right entry).
    jh = False
    fall_f = 0
    last_shot_f = -100
    f_idx = 0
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
        if is_morph(int(st.pose)):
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
            jh = False
            hold(session, 1, reason="kraid_live_wait_p2")
            continue

        mouth_open = (an in mouth_open_anims) or (fn in mouth_open_funcs)
        wait_roar = (not mouth_open) and (not has_charge) and int(st.missiles) == 0
        if mouth_open:
            want_w = (
                WEAPON_SUPERS
                if (int(st.super_missiles) > 0 and (hp > 100 or int(st.missiles) == 0))
                else (WEAPON_MISSILES if int(st.missiles) > 0 else WEAPON_BEAM)
            )
        elif wait_roar:
            # No Charge or Missiles left to pop eye: hold at mouth height with Supers ready for Kraid's roar!
            want_w = WEAPON_SUPERS if int(st.super_missiles) > 0 else WEAPON_BEAM
        else:
            # Never waste Supers on a closed mouth; use Charge or Missiles to open.
            want_w = (
                WEAPON_BEAM
                if has_charge
                else (WEAPON_MISSILES if int(st.missiles) > 0 else WEAPON_BEAM)
            )

        sel_btn: str | None = None
        if int(st.selected_item) != want_w and f_idx % 2 == 0:
            sel_btn = "Y" if (want_w == WEAPON_BEAM or int(st.selected_item) > want_w) else "SELECT"

        target_x = max(70, e1x - 160)
        target_y = (e1y - 32) if (mouth_open or wait_roar) else (e1y - 72)
        fall_f = (fall_f + 1) if st.vertical_direction == 2 else 0

        if has_space_jump:
            cooldown = 20 if mouth_open else 48
            y_tol = 10 if mouth_open else 5
            if (
                sel_btn is None
                and int(st.selected_item) == want_w
                and (mouth_open or (not wait_roar and e1x >= 280))
                and abs(int(st.samus_y) - target_y) <= y_tol
                and e1x - 205 <= int(st.samus_x) < e1x - 80
                and (f_idx - last_shot_f) >= cooldown
            ):
                last_shot_f = f_idx
                jh = False
                if want_w == WEAPON_BEAM and has_charge:
                    hold(session, 1, "RIGHT", reason="kraid_live_fire")
                elif mouth_open and want_w == WEAPON_SUPERS:
                    # Fire up to 2 Supers in the same open-mouth window (rise to -52, drift through -32 at k>=16).
                    s0 = int(session.state.super_missiles)
                    hold(session, 1, "RIGHT", "A", "X", reason="kraid_live_fire")
                    for k in range(32):
                        if _done_or_check() or body_hp(session.state) == 0:
                            break
                        cur_st = session.state
                        cur_y = int(cur_st.samus_y)
                        btns_f = ["RIGHT"]
                        if cur_y > e1y - 52 and int(cur_st.vertical_direction) == 1:
                            btns_f.append("A")
                        if (
                            k >= 16
                            and int(cur_st.super_missiles) > 0
                            and int(cur_st.super_missiles) >= s0 - 1
                            and abs(cur_y - (e1y - 32)) <= 12
                            and k % 2 == 0
                        ):
                            btns_f.append("X")
                        hold(session, 1, *btns_f, reason="kraid_live_fire")
                        if int(session.state.super_missiles) <= s0 - 2:
                            break
                else:
                    # Single clean shot (conserves Missiles when opening Kraid's eye).
                    hold(session, 1, "RIGHT", "X", reason="kraid_live_fire")
                    hold(session, 1, "RIGHT", reason="kraid_live_fire")
                continue
            if st.vertical_direction == 0:
                # Commit to one ground run direction (no left/right dithering on Kraid's platforms!).
                d = "LEFT" if int(st.samus_x) > e1x - 110 else "RIGHT"
            else:
                d = "RIGHT" if int(st.samus_x) < target_x - 20 else ("LEFT" if int(st.samus_x) > target_x + 20 else "RIGHT")
            facing_d = st.facing_right if d == "RIGHT" else st.facing_left
            if st.vertical_direction == 0:
                # Require _RUNNING (mtype==1) facing d before pressing A so Samus always launches a true Spin Jump!
                want_a = facing_d and int(st.movement_type) == 1 and (not jh)
            elif int(st.movement_type) not in (3, 20):
                # Cut any accidental plain jump immediately so Samus lands and relaunches Spin Jump.
                want_a = False
            elif st.vertical_direction == 1:
                want_a = int(st.samus_y) > target_y - 24
            else:
                want_a = (int(st.samus_y) > target_y - 6) and (fall_f >= 2) and (not jh)
            jh = want_a
            btns = [d] + (["B"] if facing_d else []) + (["A"] if want_a else [])
            if sel_btn is not None:
                btns.append(sel_btn)
            elif want_w == WEAPON_BEAM and has_charge:
                btns.append("X")
            hold(session, 1, *btns, reason="kraid_live_hover")
        else:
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
                chg = read_wram_u16(env, _ADDR_BEAM_CHARGE) if env is not None else 0
                if chg < _CHARGE_READY:
                    btns_g.append("X")
            elif f_idx % 4 < 2:
                btns_g.append("X")
            hold(session, 1, *dict.fromkeys(btns_g), reason="kraid_live_ground")

    return session.state


def _dispatch_specialized(
    session: ControllerSession,
    room_id: int,
    strategy: str,
    rom_path: str | None,
) -> bool:
    """Try a specialized boss controller; return True if executed cleanly, False to fall back."""
    if strategy == "bomb_torizo_clean":
        from super_metroid.combat.bomb_torizo import play_bomb_torizo_fight

        ev = play_bomb_torizo_fight(session, require_active=False)
        return bool(getattr(ev, "boss_bit_set", False)) or getattr(ev, "boss_bit_frame", None) is not None or _boss_cleared(session, ROOM_BOMB_TORIZO)

    if strategy == "spore_spawn_clean":
        from super_metroid.combat.spore_spawn import play_spore_spawn_fight

        ev = play_spore_spawn_fight(session)
        return bool(getattr(ev, "boss_bit_set", False)) or getattr(ev, "boss_bit_frame", None) is not None or _boss_cleared(session, ROOM_SPORE_SPAWN)

    if strategy == "kraid_adaptive_kill":
        from super_metroid.combat.kraid import play_kraid_adaptive_kill

        play_kraid_adaptive_kill(session, rom_path=rom_path)
        return True

    if strategy == "kraid_quick_kill_no_hijump":
        from super_metroid.combat.kraid import play_kraid_quick_kill_no_hijump

        play_kraid_quick_kill_no_hijump(session)
        return True

    if strategy == "phantoon_search":
        from super_metroid.combat.phantoon import play_phantoon_clean_fight, play_phantoon_search_fight

        for _ in range(30):
            if int(session.state.game_state) == 8 and int(session.state.door_transition) == 0:
                break
            hold(session, 1, reason="phantoon_door_settle")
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
        from super_metroid.combat.phantoon_doppler import play_phantoon_doppler_fight

        ev = play_phantoon_doppler_fight(session)
        return bool(getattr(ev, "boss_bit_set", False)) or getattr(ev, "boss_bit_frame", None) is not None or _boss_cleared(session, ROOM_PHANTOON)

    if strategy == "botwoon_clean":
        from super_metroid.combat.botwoon import play_botwoon_clean_fight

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

    if strategy == "golden_torizo_clean":
        from super_metroid.combat.golden_torizo import play_golden_torizo_clean_room

        _drop_into_golden_torizo_pit(session)
        _run_with_boss_bit_stop(
            session,
            ROOM_GOLDEN_TORIZO,
            lambda: play_golden_torizo_clean_room(session, _probe=False),
            require_exit_reason=True,
        )
        return _boss_cleared(session, ROOM_GOLDEN_TORIZO) or int(session.state.room_id) != ROOM_GOLDEN_TORIZO

    if strategy in ("ridley_steer", "ridley_search"):
        from super_metroid.combat.ridley import RidleyAutopilot, play_ridley_search, play_ridley_steer

        # West-door entry (n1, x < 80, y > 300) diverges from vanilla east-door intro volley;
        # use the door-agnostic restore-free RidleyAutopilot directly.
        west_door = int(session.state.samus_x) < 80 and int(session.state.samus_y) > 300
        if not west_door:
            fn = play_ridley_steer if strategy == "ridley_steer" else play_ridley_search
            try:
                _run_with_boss_bit_stop(session, ROOM_RIDLEY, lambda: fn(session, rom_path=rom_path))
                if _boss_cleared(session, ROOM_RIDLEY) or int(session.state.room_id) != ROOM_RIDLEY:
                    return True
            except (RuntimeError, ValueError, TimeoutError, KeyError):
                if _boss_cleared(session, ROOM_RIDLEY):
                    return True
                if _is_samus_dead(session.state) or int(session.state.room_id) != ROOM_RIDLEY:
                    raise
        _run_with_boss_bit_stop(
            session, ROOM_RIDLEY, lambda: RidleyAutopilot(session, allow_fast_path=False).run(),
        )
        return _boss_cleared(session, ROOM_RIDLEY) or int(session.state.room_id) != ROOM_RIDLEY

    if strategy == "mother_brain_full":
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


def _ship_board_buttons(state: SuperMetroidState, *, down_held: bool) -> tuple[str, ...]:
    """Steer horizontally onto the Landing Site gunship hatch and press DOWN to board."""
    sx, sy = int(state.samus_x), int(state.samus_y)
    ship_x, ship_y = SHIP_POS_PX
    # If Samus is still below the ship runway (e.g. entering from bottom doors), hop toward ship.
    if sy > ship_y + 40:
        direction = "RIGHT" if sx < ship_x else "LEFT"
        items = int(state.equipped_items) | int(state.collected_items)
        if items & ITEM_SPACE_JUMP:
            return (direction, "B", "A")
        return (direction, "B", "A") if state.vertical_direction == 0 else (direction, "B")
    if sx < ship_x - 2:
        return ("RIGHT", "B") if abs(ship_x - sx) > 36 else ("RIGHT",)
    if sx > ship_x + 2:
        return ("LEFT", "B") if abs(sx - ship_x) > 36 else ("LEFT",)
    if state.vertical_direction != 0:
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
            btns = _ship_board_buttons(st, down_held=down_held)
        else:
            btns = ()
        down_held = "DOWN" in btns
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
    standoff = 72 if not is_metroid else 56
    if dist_x < standoff:
        btns.append(away)
        if state.vertical_direction == 0:
            btns.append("B")
    elif dist_x > standoff + 80:
        btns.append(toward)
        if state.vertical_direction == 0:
            btns.append("B")
    else:
        facing_ok = (toward == "RIGHT" and state.facing_right) or (toward == "LEFT" and state.facing_left)
        if not facing_ok:
            btns.append(toward)

    if has_space_jump and (dist_x < standoff + 16 or dy < -16 or (state.vertical_direction != 0 and dy < 12)) and space_jump_want_a(state, jump_held):
        btns.append("A")
    elif not has_space_jump and dist_x < standoff and (frame_index % 40) < 12:
        btns.append("A")

    aim_btn: str | None = None
    if dist_x <= 24 and dy < -18:
        aim_btn = "UP"
    elif dy < -20 and dist_x > 16:
        aim_btn = "R"
    elif dy > 24 and dist_x > 16:
        aim_btn = "L"
    if aim_btn is not None:
        btns.append(aim_btn)

    facing_ok = (toward == "RIGHT" and state.facing_right) or (toward == "LEFT" and state.facing_left)
    if want_weapon in (WEAPON_SUPERS, WEAPON_MISSILES):
        aligned = (
            (aim_btn is None and facing_ok and abs(dy) <= 24)
            or (aim_btn == "UP" and dist_x <= 24)
            or (aim_btn in ("R", "L") and facing_ok and abs(dist_x - abs(dy)) <= 32)
        )
        if aligned and frame_index % 10 == 0:
            btns.append("X")
    elif has_charge and not (is_metroid and target.freeze_timer == 0):
        if charge < _CHARGE_READY:
            btns.append("X")
    elif frame_index % 4 < 2:
        btns.append("X")
    return tuple(dict.fromkeys(btns)), "room_clear_fight"


def _has_weapon_for_enemy(state: SuperMetroidState, enemy_id: int) -> bool:
    """Return False when Samus mathematically cannot damage ``enemy_id`` (sm-json-data invul)."""
    items = int(state.equipped_items) | int(state.collected_items)
    beams = int(state.equipped_beams) | int(state.collected_beams)
    has_ammo = int(state.missiles) > 0 or int(state.super_missiles) > 0
    if enemy_id == _ENEMY_ID_METROID:
        return has_ammo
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
    # when beam loadout satisfies Charge+(Plasma|Spazer)+Ice+Wave; stop once cleared inside
    # 0xB62B instead of forcing vanilla exit to Plowerhouse (0xB482).
    if int(room_id) == ROOM_METAL_PIRATES and env is not None:
        st0 = session.state
        beams = int(st0.equipped_beams) | int(st0.collected_beams)
        try:
            from super_metroid.combat import metal_pirates as mp

            if (beams & mp.REQUIRED_BEAMS) == mp.REQUIRED_BEAMS or (beams & mp.PRKD_BEAMS) == mp.PRKD_BEAMS:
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
        except (RuntimeError, ValueError, KeyError):
            if int(session.state.health) <= 0 or session.state.phase is GameplayPhase.DEATH_OR_GAME_OVER:
                raise
            if is_room_cleared(session, ROOM_METAL_PIRATES) or int(session.state.room_id) != ROOM_METAL_PIRATES:
                return session.state

    # Plasma Room (0xD2AA): reuse the existing searched beam-only Space Jump clear controller
    # (kills all 6 pirates 0xF453/0xF753 with zero ammo spent; passes rom_path for Map Rando).
    if int(room_id) == ROOM_PLASMA and env is not None:
        st0 = session.state
        items = int(st0.equipped_items) | int(st0.collected_items)
        if items & ITEM_SPACE_JUMP:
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

    jump_held = False
    charge_fallback = 0
    seen_enemies = False
    empty_frames = 0
    nav_attempts = 0
    anchor_x = int(session.state.samus_x)
    anchor_y = int(session.state.samus_y)
    stall_frames = 0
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
        if is_morph(int(st.pose)):
            jump_held = False
            try:
                unmorph(session)
            except Exception:
                hold(session, 1, "UP", reason="room_clear_unmorph")
            continue
        enemies = list_enemies(session)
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
            # Wait briefly only if a shot or Power Bomb blast ($0CE2) is already active.
            has_flight = read_wram_u16(env, 0x0CE2) != 0 or any(
                (read_wram_u16(env, 0x0C18 + 2 * j) & 0x0F00) in (0x0100, 0x0200)
                for j in range(5)
            )
            if not has_flight:
                return st
        # Navigate around walls/shafts to reach distant or stalled targets (e.g., Pit Room
        # 0x975C pirate on top-right ledge after collecting the lower-left item).
        if enemies and env is not None and nav_attempts < 4:
            sx, sy = int(st.samus_x), int(st.samus_y)
            if abs(sx - anchor_x) + abs(sy - anchor_y) > 24:
                anchor_x, anchor_y, stall_frames = sx, sy, 0
            else:
                stall_frames += 1
            cands = enemies
            if int(room_id) in METROID_ROOMS:
                mets = tuple(e for e in enemies if int(e.enemy_id) == _ENEMY_ID_METROID)
                if mets:
                    cands = mets
            tgt = min(cands, key=lambda e: abs(e.x - sx) + abs(e.y - sy))
            dist = ((tgt.x - sx) ** 2 + (tgt.y - sy) ** 2) ** 0.5
            if (dist > 200.0 and nav_attempts == 0) or (dist > 96.0 and stall_frames >= 90):
                nav_attempts += 1
                stall_frames = 0
                try:
                    from super_metroid.maprando.reactive_nav import run_reactive_nav

                    run_reactive_nav(
                        session,
                        (int(tgt.x), int(tgt.y)),
                        goal_kind="region",
                        goal_radius_px=72.0,
                        max_frames=600,
                        stall_frames=180,
                        capture_best_snapshot=False,
                        restore_on_fail=False,
                    )
                    anchor_x, anchor_y = int(session.state.samus_x), int(session.state.samus_y)
                    continue
                except Exception:
                    pass
        charge = charge_fallback
        if env is not None:
            try:
                charge = read_wram_u16(env, _ADDR_BEAM_CHARGE)
            except Exception:
                charge = charge_fallback
        btns, reason = _room_clear_step_action(
            st, room_id=int(room_id), enemies=enemies, frame_index=frame_index,
            jump_held=jump_held, charge=charge,
        )
        jump_held = "A" in btns
        charge_fallback = charge_fallback + 1 if ("X" in btns and int(st.selected_item) == WEAPON_BEAM) else 0
        if btns:
            hold(session, 1, *btns, reason=reason)
        else:
            hold(session, 1, reason=reason)
    return session.state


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


def _play_zeb_skip_maprando(session: ControllerSession, *, live_mode: bool = False) -> None:
    """Live-session Ice Zeb Skip -> MB1 ledge without spawning vanilla-ROM ``beam_search``."""
    from super_metroid.combat import mother_brain as mb

    if live_mode:
        # Restore-free single-shot Ice Zeb1 Skip (works with Speed/Gravity/HiJump/SpaceJump).
        mb.fast_select_weapon(session, 0, label="mb_z_live_init")
        if mb.is_morph(session.state.pose) or session.state.pose in mb.CROUCH_POSES:
            mb.stand_fully(session, label="mb_z_live_stand", attempts=12)
        if not mb._mb_zeb1_attempt(session, jump_x=920, peak_y=58):
            if session.state.samus_x >= 805:
                raise RuntimeError(f"zeb_skip_mr_live: failed at ({session.state.samus_x},{session.state.samus_y})")
    else:
        mb.play_zeb1_skip(session)
    has_sj = bool((int(session.state.equipped_items) | int(session.state.collected_items)) & ITEM_SPACE_JUMP)
    jump_held = False
    for f in range(180):
        s = session.state
        if _is_samus_dead(s):
            raise RuntimeError(f"zeb_skip_mr[to_plat1]: Samus died at frame {session.frame}")
        if _is_auto_reserve_refilling(s):
            hold(session, 1, reason="mb_mr_z_reserve")
            continue
        if s.samus_x <= 725 and s.samus_y <= 145 and s.vertical_direction == 0:
            break
        if has_sj and s.samus_x > 745 and s.samus_y > 110:
            want_a = (s.vertical_direction == 0 and not jump_held) or (
                s.vertical_direction != 0 and space_jump_want_a(s, jump_held)
            )
        else:
            want_a = s.samus_y > 142 and (
                (s.vertical_direction == 0 and f % 2 == 0)
                or (s.vertical_direction == 1 and s.samus_y > 105)
            )
        jump_held = want_a
        hold(session, 1, "LEFT", "B", *(("A",) if want_a else ()), reason="mb_mr_to_plat1")
    if live_mode:
        ok_t1 = mb._mb_run_morph_tunnel(
            session, jump_x=695, a_hold=4, morph_delay=8, exit_x=616, max_roll=44, tag="tun1_live", check_alive=True,
        )
        if ok_t1:
            mb.stand_fully(session, label="mb_tun1_live_unm", attempts=10)
        else:
            mb._mb_tunnel_bomb_fallback(session, wait_x=648, exit_x=616, tag="tun1_fb")
    elif not mb._mb_try_midair_morph_tunnel(session, edge_x=688, exit_x=616, tag="tun1"):
        mb._mb_tunnel_bomb_fallback(session, wait_x=648, exit_x=616, tag="tun1_fb")

    stuck, prev_x, jump_held = 0, session.state.samus_x, False
    for _ in range(360):
        s = session.state
        if _is_samus_dead(s):
            raise RuntimeError(f"zeb_skip_mr[to_plat3]: Samus died at frame {session.frame}")
        if _is_auto_reserve_refilling(s):
            hold(session, 1, reason="mb_mr_z_reserve")
            continue
        if s.samus_x <= 345 and s.samus_y <= 145 and s.vertical_direction == 0:
            break
        stuck = stuck + 1 if s.samus_x >= prev_x - 1 else 0
        prev_x = s.samus_x
        if stuck >= 14 and s.samus_x > 360:
            hold(session, 12, "RIGHT", "B", reason="mb_mr_tp3_unstick_r")
            hold(session, 1, "LEFT", "B", reason="mb_mr_tp3_unstick_t")
            hold(session, 16, "LEFT", "B", "A", reason="mb_mr_tp3_unstick_j")
            stuck, jump_held = 0, False
            continue
        if has_sj and s.samus_x > 360 and s.samus_y > 105:
            want_a = (s.vertical_direction == 0 and not jump_held) or (
                s.vertical_direction != 0 and space_jump_want_a(s, jump_held)
            )
        else:
            want_a = (
                (
                    s.vertical_direction == 0
                    and not jump_held
                    and (s.samus_y > 165 or (590 <= s.samus_x <= 622) or (496 <= s.samus_x <= 520) or (410 <= s.samus_x <= 435))
                )
                or (s.vertical_direction == 1 and ((385 <= s.samus_x <= 525 and s.samus_y > 96) or s.samus_y > 132))
            )
        hold(session, 1, "LEFT", "B", *(("A",) if want_a else ()), reason="mb_mr_to_plat3")
        jump_held = want_a

    if live_mode:
        ok_t2 = mb._mb_run_morph_tunnel(
            session, jump_x=311, a_hold=4, morph_delay=8, exit_x=214, max_roll=48, tag="tun2_live", check_alive=True,
        )
        if ok_t2:
            mb.stand_fully(session, label="mb_tun2_live_unm", attempts=10)
        else:
            mb._mb_tunnel_bomb_fallback(session, wait_x=264, exit_x=236, tag="tun2_fb")
    elif not mb._mb_try_midair_morph_tunnel(session, edge_x=304, exit_x=214, tag="tun2", max_roll=46):
        if not mb._mb_try_midair_morph_tunnel(session, edge_x=304, exit_x=236, tag="tun2_short"):
            mb._mb_tunnel_bomb_fallback(session, wait_x=264, exit_x=236, tag="tun2_fb")
    mb._mb_align_dry_ledge(session, "ledge")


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
        has_zeb_skip = (
            (items & (ITEM_MORPH | ITEM_BOMBS | ITEM_HI_JUMP)) == (ITEM_MORPH | ITEM_BOMBS | ITEM_HI_JUMP)
            and bool(beams & BEAM_ICE)
        )
        # Stage 1: cross the east corridor past Zebetites to the MB1 glass ledge (x <= 204).
        if int(st.samus_x) > 215 and int(st.equipped_beams) != _HYPER_BEAM_EQUIPPED:
            if has_zeb_skip and int(st.samus_x) >= 940:
                try:
                    _play_zeb_skip_maprando(session, live_mode=live_mode)
                except (RuntimeError, TimeoutError, ValueError):
                    _check_alive("zeb_skip")
            # Fallback: advance left, actively targeting live Zebetites (0xE27F) with Supers/Missiles
            # at matching Y (jumping/aiming up-left as needed) until past x <= 204.
            jump_held = False
            for f in range(min(max_frames, 4800)):
                cur = _check_alive("corridor")
                if int(cur.room_id) != ROOM_MOTHER_BRAIN or int(cur.samus_x) <= 204 or _boss_cleared(session, ROOM_MOTHER_BRAIN):
                    break
                if int(cur.pose) in _MB_RAINBOW_POSES or int(cur.equipped_beams) == _HYPER_BEAM_EQUIPPED:
                    break
                cur_enemies = list_enemies(session)
                zebs = [e for e in cur_enemies if int(e.enemy_id) == _ENEMY_ID_ZEBETITE and e.hp > 0 and e.x < int(cur.samus_x) + 12]
                target_zeb = max(zebs, key=lambda e: e.x) if zebs else None
                if target_zeb is not None:
                    # Zebetites are immune to Beams: always use Missiles/Supers!
                    if int(cur.super_missiles) > 0:
                        want_w = WEAPON_SUPERS
                    elif int(cur.missiles) > 0:
                        want_w = WEAPON_MISSILES
                    else:
                        want_w = WEAPON_BEAM
                else:
                    want_w = choose_generic_weapon(cur, ROOM_MOTHER_BRAIN, 1000)
                if int(cur.selected_item) != want_w and f % 2 == 0:
                    btn = "Y" if (want_w == WEAPON_BEAM or int(cur.selected_item) > want_w) else "SELECT"
                    hold(session, 1, btn, reason="mb_mr_select")
                    continue
                if target_zeb is not None and (int(cur.samus_x) - int(target_zeb.x)) <= 160:
                    dx_z = int(cur.samus_x) - int(target_zeb.x)
                    btns_z: list[str] = []
                    has_sj = bool((int(cur.equipped_items) | int(cur.collected_items)) & ITEM_SPACE_JUMP)
                    if dx_z > 96:
                        btns_z.append("LEFT")
                    elif dx_z < 64:
                        btns_z.append("RIGHT")
                    elif not cur.facing_left:
                        btns_z.append("LEFT")
                    # Stay out of acid (y <= 144) — standing on the platforms (dx=64..96, y≈139)
                    # hits Zebetites (y=88..134) cleanly with horizontal rapid-fire (beats regen!).
                    if int(cur.samus_y) > 144:
                        if has_sj and space_jump_want_a(cur, jump_held):
                            btns_z.append("A")
                        elif not has_sj and cur.vertical_direction == 0:
                            btns_z.append("A")
                    in_spin_z = int(cur.movement_type) in (3, 0x14)
                    if want_w in (WEAPON_SUPERS, WEAPON_MISSILES):
                        if cur.facing_left and not in_spin_z and 96 <= int(cur.samus_y) <= 144 and f % 4 == 0:
                            btns_z.append("X")
                    elif f % 4 < 2:
                        btns_z.append("X")
                    jump_held = "A" in btns_z
                    hold(session, 1, *dict.fromkeys(btns_z), reason="mb_mr_zebetite")
                    continue
                btns = ["LEFT", "B"]
                has_sj = bool((int(cur.equipped_items) | int(cur.collected_items)) & ITEM_SPACE_JUMP)
                if has_sj and int(cur.samus_y) > 150 and space_jump_want_a(cur, jump_held):
                    btns.append("A")
                elif not has_sj and f % 48 < 14 and cur.vertical_direction == 0:
                    btns.append("A")
                if want_w in (WEAPON_SUPERS, WEAPON_MISSILES):
                    if f % 12 == 0:
                        btns.append("X")
                elif f % 4 < 2:
                    btns.append("X")
                jump_held = "A" in btns
                hold(session, 1, *btns, reason="mb_mr_corridor")

        # Stage 2: break glass + defeat MB1 (when still in MB1 and MB2 has not spawned yet).
        cur = _check_alive("pre_mb1")
        if (
            int(cur.room_id) == ROOM_MOTHER_BRAIN
            and not _boss_cleared(session, ROOM_MOTHER_BRAIN)
            and int(cur.pose) not in _MB_RAINBOW_POSES
            and int(cur.equipped_beams) != _HYPER_BEAM_EQUIPPED
            and 0 < _mb_slot_hp(env, 1) <= 3000
        ):
            try:
                if int(cur.missiles) > 0 or int(cur.super_missiles) > 0:
                    mb.play_mb1_standing_r(session, live_mode=live_mode)
            except (RuntimeError, TimeoutError, ValueError):
                _check_alive("mb1_standing")
            for f in range(min(max_frames, 3600)):
                cur = _check_alive("mb1_fallback")
                if int(cur.room_id) != ROOM_MOTHER_BRAIN or _boss_cleared(session, ROOM_MOTHER_BRAIN):
                    break
                cur_mb1_hp = _mb_slot_hp(env, 1)
                if cur_mb1_hp == 0 or cur_mb1_hp > 3000 or int(cur.pose) in _MB_RAINBOW_POSES or int(cur.equipped_beams) == _HYPER_BEAM_EQUIPPED:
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

        # Stage 3: MB2 combat on live session until Rainbow kneel or Hyper Beam.
        cur = _check_alive("pre_mb2")
        jump_held = False
        charge_fb = 0
        for f in range(min(max_frames, 16_000)):
            cur = _check_alive("mb2")
            if _is_auto_reserve_refilling(cur):
                jump_held = False
                hold(session, 1, reason="mb_mr_auto_reserve")
                continue
            if int(cur.room_id) != ROOM_MOTHER_BRAIN or _boss_cleared(session, ROOM_MOTHER_BRAIN):
                break
            if int(cur.pose) in _MB_RAINBOW_POSES or int(cur.equipped_beams) == _HYPER_BEAM_EQUIPPED:
                break
            # If MB2 HP hit 0, hold near the Rainbow target zone waiting for kneel.
            head_hp = _mb_slot_hp(env, 1)
            if head_hp == 0:
                steer = ("RIGHT",) if int(cur.samus_x) < 210 else ("LEFT",) if int(cur.samus_x) > 234 else ()
                hold(session, 1, *steer, reason="mb_mr_wait_rainbow")
                continue
            cur_beams = int(cur.equipped_beams) | int(cur.collected_beams)
            has_charge = bool(cur_beams & BEAM_CHARGE)
            want_w = WEAPON_BEAM if has_charge else choose_generic_weapon(cur, ROOM_MOTHER_BRAIN, head_hp)
            if int(cur.selected_item) != want_w and f % 2 == 0:
                btn = "Y" if (want_w == WEAPON_BEAM or int(cur.selected_item) > want_w) else "SELECT"
                hold(session, 1, btn, reason="mb_mr_mb2_sel")
                continue
            try:
                projs = mb._mb_active_projs(env)
                head_xy = mb._mb_head_xy(env)
            except Exception:
                projs = []
                head_xy = (110, 120)
            plan = mb.classify_mb2_threats(projs, int(cur.samus_x), 0, samus_y=int(cur.samus_y))
            if has_charge and (int(cur.equipped_items) & ITEM_SPACE_JUMP):
                try:
                    chg = read_wram_u16(env, _ADDR_BEAM_CHARGE) if env is not None else charge_fb
                except Exception:
                    chg = charge_fb
                btns_t, jump_held, reason = mb.choose_mb2_action(
                    cur, head_xy=head_xy, charge=chg, plan=plan, can_fire=True, jump_held=jump_held,
                )
                charge_fb = charge_fb + 1 if "X" in btns_t else 0
                if btns_t:
                    hold(session, 1, *btns_t, reason=f"mb_mr_{reason}")
                else:
                    hold(session, 1, reason=f"mb_mr_{reason}")
                continue
            # Fallback for non-Charge or non-SpaceJump loadouts.
            btns_fb: list[str] = []
            if plan.want_high and cur.vertical_direction == 0:
                btns_fb.append("A")
            if int(cur.samus_x) < 214:
                btns_fb.append("RIGHT")
            elif int(cur.samus_x) > 234:
                btns_fb.append("LEFT")
            elif not cur.facing_left:
                btns_fb.append("LEFT")
            else:
                btns_fb.append("R")
                if want_w in (WEAPON_SUPERS, WEAPON_MISSILES):
                    if f % 8 == 0:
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
            hold(session, 1, *dict.fromkeys(btns_fb), reason="mb_mr_mb2_fb")

        # Stage 4: Wait for Hyper Beam (post-Rainbow/Baby Metroid cutscene), then kill MB3.
        for _ in range(8500):
            cur = _check_alive("wait_hyper")
            if int(cur.room_id) != ROOM_MOTHER_BRAIN or _boss_cleared(session, ROOM_MOTHER_BRAIN):
                break
            if (
                int(cur.equipped_beams) == _HYPER_BEAM_EQUIPPED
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


def _drop_into_golden_torizo_pit(session: ControllerSession) -> None:
    """Walk onto Golden Torizo's crumble bridge (from n1 or n3) so Samus drops into the pit."""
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
    for _ in range(120):
        st = session.state
        if int(st.room_id) != ROOM_GOLDEN_TORIZO or _is_samus_dead(st) or _boss_cleared(session, ROOM_GOLDEN_TORIZO):
            return
        if int(st.enemy0_y) > 145 or int(st.samus_x) <= 350:
            return
        hold(session, 1, "LEFT", "B", "X", reason="gt_pit_wake_left")


def play_boss_live(
    session: ControllerSession,
    room_id: int,
    *,
    rom_path: str | None = None,
    max_frames: int = 7200,
) -> SuperMetroidState:
    """Strict restore-free (``--live``) boss dispatcher: ZERO ``set_state`` calls or search pools.

    Dispatches each Zebes boss to its strongest 100% live-session controller and falls back
    to :func:`play_generic_boss_fight` if needed.
    """
    rid = int(room_id)
    if rid == ROOM_MOTHER_BRAIN:
        if _boss_cleared(session, rid) and int(session.state.room_id) != ROOM_MOTHER_BRAIN:
            return session.state
        return play_mother_brain_maprando(session, max_frames=max(max_frames, 24_000), live_mode=True)
    if _boss_cleared(session, rid):
        return session.state

    try:
        if rid == ROOM_KRAID:
            play_kraid_live_fight(session, max_frames=max(max_frames, 6000))
        elif rid == ROOM_DRAYGON:
            lo = _extract_loadout(session.state)
            if lo.items & ITEM_GRAPPLE:
                play_draygon_grapple_fight(session, max_frames=max_frames)
        elif rid == ROOM_PHANTOON:
            from super_metroid.combat.phantoon import play_phantoon_clean_fight

            play_phantoon_clean_fight(session)
        elif rid == ROOM_RIDLEY:
            from super_metroid.combat.ridley import RidleyAutopilot

            _run_with_boss_bit_stop(
                session, ROOM_RIDLEY, lambda: RidleyAutopilot(session, allow_fast_path=False).run(),
            )
        elif rid == ROOM_CROCOMIRE:
            from super_metroid.combat.crocomire import play_crocomire_fight

            play_crocomire_fight(session)
        elif rid == ROOM_GOLDEN_TORIZO:
            _drop_into_golden_torizo_pit(session)
            lo = _extract_loadout(session.state)
            if (lo.beams & BEAM_CHARGE) and (lo.beams & BEAM_PLASMA):
                from super_metroid.combat.golden_torizo import play_golden_torizo_clean_room

                _run_with_boss_bit_stop(
                    session,
                    ROOM_GOLDEN_TORIZO,
                    lambda: play_golden_torizo_clean_room(session, _probe=False),
                    require_exit_reason=True,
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
) -> SuperMetroidState:
    """Defeat the boss in ``room_id`` by dispatching to the best controller or generic fallback."""
    resolved_rom = _resolve_rom_path(getattr(session, "env", None), rom_path)
    if int(room_id) == ROOM_MOTHER_BRAIN:
        if _boss_cleared(session, room_id) and int(session.state.room_id) != ROOM_MOTHER_BRAIN:
            return session.state
        return play_mother_brain_maprando(session, max_frames=max(max_frames, 24_000))
    if _boss_cleared(session, room_id):
        return session.state

    readiness = boss_readiness(room_id, session.state)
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

    if int(room_id) == ROOM_KRAID:
        try:
            play_kraid_live_fight(session, max_frames=max(max_frames, 6000))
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
    "SHIP_BOARDING_POSES",
    "SHIP_POSE",
    "SHIP_POS_PX",
    "BossMeta",
    "BossReadiness",
    "boss_readiness",
    "choose_generic_weapon",
    "escape_readiness",
    "generic_boss_step_action",
    "is_boss_defeated",
    "is_escape_active",
    "is_room_cleared",
    "is_ship_boarded",
    "play_boss_adaptive",
    "play_boss_live",
    "play_credits_wait",
    "play_draygon_grapple_fight",
    "play_escape_ship_and_credits",
    "play_generic_boss_fight",
    "play_kraid_live_fight",
    "play_mother_brain_maprando",
    "play_room_clear_combat",
    "play_ship_boarding",
    "ready_boss_rooms",
]
