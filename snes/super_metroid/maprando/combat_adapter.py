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
    ADDR_TIMER_TYPE,
    EVENT_MOTHER_BRAIN_DEFEATED,
    GameplayPhase,
    SuperMetroidState,
    read_bank7e_wram,
    read_wram_u16,
)
from super_metroid.routes.controller_common import is_morph, space_jump_want_a, unmorph
from super_metroid.routes.runtime import ControllerSession, hold

# Boss room IDs (all 10 Zebes bosses)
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
        if (has_charge or ammo_eq >= 1200) and total_hp >= 199:
            return BossReadiness(
                boss_id=meta.boss_id,
                room_id=meta.room_id,
                flag_name=meta.flag_name,
                ready=True,
                strategy="generic_variable",
                missing_requirements=(),
                min_energy=199,
                min_ammo_eq=0 if has_charge else 1200,
            )
        if not (has_charge or ammo_eq >= 1200):
            missing.append("Charge or AmmoEq>=1200 or 3+Supers")
        if total_hp < 199:
            missing.append("Energy>=199 (or quick-kill ammo)")
        return BossReadiness(
            boss_id=meta.boss_id,
            room_id=meta.room_id,
            flag_name=meta.flag_name,
            ready=False,
            strategy="blocked",
            missing_requirements=tuple(missing),
            min_energy=199,
            min_ammo_eq=1000 if has_charge else 1200,
        )

    if room_id == ROOM_PHANTOON:
        if not (has_charge or ammo_eq >= 2500):
            missing.append("Charge or AmmoEq>=2500")
        if total_hp < 199:
            missing.append("Energy>=199")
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
            min_energy=199,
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
    req_hp = 315 if has_varia else 399
    if not has_varia:
        missing.append("Varia")
    if total_hp < req_hp:
        missing.append(f"Energy>={req_hp}")
    if ammo_eq < 4500:
        missing.append("AmmoEq>=4500 (Glass+MB1)")
    if not (has_charge or ammo_eq >= 18000):
        missing.append("Charge or AmmoEq>=18000 (MB2)")
    if not missing:
        if has_varia and has_morph and has_bombs and has_hijump and has_charge and has_ice:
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
        min_ammo_eq=4500 if has_charge else 18000,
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
        if int(st.health) <= 0 or st.phase is GameplayPhase.DEATH_OR_GAME_OVER:
            raise RuntimeError(f"generic_boss({boss_tag}): Samus died at frame {session.frame}")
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
        return ev.boss_bit_set

    if strategy == "spore_spawn_clean":
        from super_metroid.combat.spore_spawn import play_spore_spawn_fight

        ev = play_spore_spawn_fight(session)
        return ev.boss_bit_set

    if strategy == "kraid_adaptive_kill":
        from super_metroid.combat.kraid import play_kraid_adaptive_kill

        play_kraid_adaptive_kill(session, rom_path=rom_path)
        return True

    if strategy == "kraid_quick_kill_no_hijump":
        from super_metroid.combat.kraid import play_kraid_quick_kill_no_hijump

        play_kraid_quick_kill_no_hijump(session)
        return True

    if strategy == "phantoon_search":
        from super_metroid.combat.phantoon import play_phantoon_search_fight

        res, _ = play_phantoon_search_fight(session, rom_path=rom_path)
        return res.outcome == "phantoon_defeated"

    if strategy == "phantoon_doppler":
        from super_metroid.combat.phantoon_doppler import play_phantoon_doppler_fight

        ev = play_phantoon_doppler_fight(session)
        return ev.boss_bit_set

    if strategy == "botwoon_clean":
        from super_metroid.combat.botwoon import play_botwoon_clean_fight

        res = play_botwoon_clean_fight(session)
        return res.outcome == "botwoon_defeated"

    if strategy == "draygon_shinespark":
        from super_metroid.combat.draygon import play_draygon_clean_fight_and_exit

        res = play_draygon_clean_fight_and_exit(session)
        return getattr(res, "outcome", "") in ("draygon_defeated", "exited")

    if strategy == "crocomire_push":
        from super_metroid.combat.crocomire import play_crocomire_fight

        ev = play_crocomire_fight(session)
        return ev.boss_bit_set

    if strategy == "golden_torizo_clean":
        from super_metroid.combat.golden_torizo import play_golden_torizo_clean_room

        play_golden_torizo_clean_room(session)
        return True

    if strategy == "ridley_steer":
        from super_metroid.combat.ridley import play_ridley_steer

        play_ridley_steer(session, rom_path=rom_path)
        return True

    if strategy == "ridley_search":
        from super_metroid.combat.ridley import play_ridley_search

        play_ridley_search(session, rom_path=rom_path)
        return True

    if strategy == "mother_brain_full":
        from super_metroid.combat.mother_brain import play_mother_brain_full

        res = play_mother_brain_full(session)
        return getattr(res, "outcome", "") in ("mother_brain_defeated", "escape_started")

    return False


def play_boss_adaptive(
    session: ControllerSession,
    room_id: int,
    *,
    rom_path: str | None = None,
    max_frames: int = 7200,
) -> SuperMetroidState:
    """Defeat the boss in ``room_id`` by dispatching to the best controller or generic fallback."""
    resolved_rom = _resolve_rom_path(getattr(session, "env", None), rom_path)
    if _boss_cleared(session, room_id):
        return session.state

    readiness = boss_readiness(room_id, session.state)
    if readiness.strategy not in ("generic_variable", "blocked"):
        try:
            done = _dispatch_specialized(session, room_id, readiness.strategy, resolved_rom)
            if done or _boss_cleared(session, room_id) or int(session.state.room_id) != int(room_id):
                return session.state
        except (RuntimeError, ValueError, TimeoutError, KeyError):
            if _boss_cleared(session, room_id):
                return session.state
            st = session.state
            if int(st.health) <= 0 or st.phase is GameplayPhase.DEATH_OR_GAME_OVER:
                raise
            if int(st.room_id) != int(room_id):
                return st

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
    "ROOM_BOMB_TORIZO",
    "ROOM_BOTWOON",
    "ROOM_CROCOMIRE",
    "ROOM_DRAYGON",
    "ROOM_GOLDEN_TORIZO",
    "ROOM_KRAID",
    "ROOM_MOTHER_BRAIN",
    "ROOM_PHANTOON",
    "ROOM_RIDLEY",
    "ROOM_SPORE_SPAWN",
    "BossMeta",
    "BossReadiness",
    "boss_readiness",
    "choose_generic_weapon",
    "escape_readiness",
    "generic_boss_step_action",
    "is_boss_defeated",
    "play_boss_adaptive",
    "play_generic_boss_fight",
    "ready_boss_rooms",
]
