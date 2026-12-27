"""Offline unit tests for Map Rando variable-loadout boss/escape adapter & combat rom_path plumbing."""

from __future__ import annotations

import inspect
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any

import pytest

from super_metroid.combat import kraid, metal_pirates, phantoon, ridley
from super_metroid.combat.enemies.scan import Enemy
from super_metroid.combat.primitives import PICKUP_BIG_ENERGY, Pickup
from super_metroid.maprando.combat_adapter import (
    BEAM_CHARGE,
    BEAM_ICE,
    BEAM_PLASMA,
    BEAM_SPAZER,
    BEAM_WAVE,
    BOSS_ROOM_MAP,
    FLAG_MOTHER_BRAIN,
    ITEM_BOMBS,
    ITEM_GRAPPLE,
    ITEM_GRAVITY,
    ITEM_HI_JUMP,
    ITEM_MORPH,
    ITEM_SPACE_JUMP,
    ITEM_SPEED_BOOSTER,
    ITEM_VARIA,
    ROOM_BOMB_TORIZO,
    ROOM_BOTWOON,
    ROOM_CROCOMIRE,
    ROOM_DRAYGON,
    ROOM_GOLDEN_TORIZO,
    ROOM_KRAID,
    ROOM_MOTHER_BRAIN,
    ROOM_PHANTOON,
    ROOM_RIDLEY,
    ROOM_SPORE_SPAWN,
    WEAPON_BEAM,
    WEAPON_MISSILES,
    WEAPON_SUPERS,
    boss_readiness,
    choose_generic_weapon,
    escape_readiness,
    generic_boss_step_action,
    is_boss_defeated,
    play_boss_adaptive,
    play_generic_boss_fight,
    ready_boss_rooms,
)
from super_metroid.ram import (
    ADDR_BOSS_BITS,
    ADDR_EVENT_FLAGS,
    ADDR_TIMER_TYPE,
    EVENT_MOTHER_BRAIN_DEFEATED,
    GameplayPhase,
    SuperMetroidState,
)


@dataclass
class FakeInventory:
    """Duck-typed stand-in for Map Rando InventorySnapshot."""

    items: int = 0
    collected_beams: int = 0
    energy: int = 99
    reserve_energy: int = 0
    missiles: int = 0
    supers: int = 0
    power_bombs: int = 0


def _make_sm_state(
    *,
    room_id: int = ROOM_KRAID,
    items: int = 0,
    beams: int = 0,
    health: int = 99,
    max_health: int = 99,
    reserve_health: int = 0,
    missiles: int = 0,
    supers: int = 0,
    power_bombs: int = 0,
    selected_item: int = 0,
    samus_x: int = 100,
    samus_y: int = 180,
    facing: int = 8,
    movement_type: int = 0,
    vertical_direction: int = 0,
    velocity_y: int = 0,
    boss_bits: tuple[int, ...] = (0, 0, 0, 0, 0, 0, 0, 0),
) -> SuperMetroidState:
    return SuperMetroidState(
        frame=0,
        game_state=8,
        phase=GameplayPhase.ORDINARY_GAMEPLAY,
        room_id=room_id,
        area_index=0,
        door_transition=0,
        transition_direction=0,
        samus_x=samus_x,
        samus_y=samus_y,
        velocity_x=0,
        velocity_y=velocity_y,
        pose=1,
        health=health,
        max_health=max_health,
        reserve_health=reserve_health,
        max_reserve_health=reserve_health,
        missiles=missiles,
        max_missiles=missiles,
        super_missiles=supers,
        max_super_missiles=supers,
        power_bombs=power_bombs,
        max_power_bombs=power_bombs,
        selected_item=selected_item,
        equipped_items=items,
        collected_items=items,
        equipped_beams=beams,
        collected_beams=beams,
        timer_type=0,
        escape_timer_frames=0,
        escape_timer_seconds=0,
        escape_timer_minutes=0,
        num_enemies=1,
        enemies_killed=0,
        enemy0_x=200,
        enemy0_y=180,
        enemy0_hp=1000,
        enemy0_spritemap=0,
        event_flags=(0,) * 8,
        boss_bits=boss_bits,
        vertical_direction=vertical_direction,
        facing=facing,
        movement_type=movement_type,
    )


# ---------------------------------------------------------------------------
# BOSS_ROOM_MAP & is_boss_defeated
# ---------------------------------------------------------------------------


def test_boss_room_map_covers_all_ten_zebes_bosses() -> None:
    expected_rooms = {
        0x9804, 0x9DC7, 0xA59F, 0xCD13, 0xD95E,
        0xDA60, 0xA98D, 0xB283, 0xB32E, 0xDD58,
    }
    assert set(BOSS_ROOM_MAP.keys()) == expected_rooms
    for room_id, meta in BOSS_ROOM_MAP.items():
        assert meta.room_id == room_id
        assert meta["boss_id"] == meta.boss_id
        assert meta["flag_name"].startswith("f_")
        assert 0 <= meta.boss_area_idx <= 5
        assert meta.boss_bit_mask in (0x01, 0x02, 0x04)


@pytest.mark.parametrize("room_id", sorted(BOSS_ROOM_MAP.keys()))
def test_is_boss_defeated_synthetic_wram(room_id: int) -> None:
    meta = BOSS_ROOM_MAP[room_id]
    wram = bytearray(0x20000)
    assert is_boss_defeated(wram, room_id) is False

    # Set only this boss's exact bit in $7E:D828 + area_idx
    wram[ADDR_BOSS_BITS + meta.boss_area_idx] = meta.boss_bit_mask
    assert is_boss_defeated(wram, room_id) is True

    # Ensure unrelated boss rooms are unaffected
    for other_room in BOSS_ROOM_MAP:
        if other_room != room_id:
            assert is_boss_defeated(wram, other_room) is False

    # Also verify SuperMetroidState.boss_bits path
    bits = [0] * 8
    bits[meta.boss_area_idx] = meta.boss_bit_mask
    st = _make_sm_state(room_id=room_id, boss_bits=tuple(bits))
    assert is_boss_defeated(st, room_id) is True


def test_is_boss_defeated_unknown_room_returns_false() -> None:
    wram = bytearray(0x20000)
    wram[ADDR_BOSS_BITS : ADDR_BOSS_BITS + 8] = b"\xff" * 8
    assert is_boss_defeated(wram, 0x91F8) is False


def test_mother_brain_event_and_timer_defeat_detection_and_unified_flag() -> None:
    assert FLAG_MOTHER_BRAIN == "f_DefeatedMotherBrain"
    assert BOSS_ROOM_MAP[ROOM_MOTHER_BRAIN].flag_name == FLAG_MOTHER_BRAIN

    # Event flag bit in WRAM detects Mother Brain defeat even before boss_bits is set.
    wram_ev = bytearray(0x20000)
    byte_idx, bit_idx = divmod(EVENT_MOTHER_BRAIN_DEFEATED, 8)
    wram_ev[ADDR_EVENT_FLAGS + byte_idx] = 1 << bit_idx
    assert is_boss_defeated(wram_ev, ROOM_MOTHER_BRAIN) is True
    assert is_boss_defeated(wram_ev, ROOM_KRAID) is False

    # Active escape timer in WRAM also detects Mother Brain defeat.
    wram_timer = bytearray(0x20000)
    wram_timer[ADDR_TIMER_TYPE] = 2
    assert is_boss_defeated(wram_timer, ROOM_MOTHER_BRAIN) is True

    # SuperMetroidState path recognizes both event_flags and timer_type.
    ev_flags = [0] * 8
    ev_flags[byte_idx] = 1 << bit_idx
    st_ev = _make_sm_state(room_id=ROOM_MOTHER_BRAIN)
    st_ev = SuperMetroidState(**{**st_ev.__dict__, "event_flags": tuple(ev_flags)})
    assert is_boss_defeated(st_ev, ROOM_MOTHER_BRAIN) is True

    st_timer = _make_sm_state(room_id=ROOM_MOTHER_BRAIN)
    st_timer = SuperMetroidState(**{**st_timer.__dict__, "timer_type": 2})
    assert is_boss_defeated(st_timer, ROOM_MOTHER_BRAIN) is True

    # ready_boss_rooms respects both canonical and legacy Mother Brain flags.
    mb_inv = FakeInventory(
        items=ITEM_VARIA | ITEM_MORPH | ITEM_BOMBS | ITEM_HI_JUMP,
        collected_beams=BEAM_CHARGE | BEAM_ICE,
        energy=399,
        supers=20,
    )
    assert ROOM_MOTHER_BRAIN in ready_boss_rooms(mb_inv)
    assert ROOM_MOTHER_BRAIN not in ready_boss_rooms(mb_inv, defeated_flags={FLAG_MOTHER_BRAIN})
    assert ROOM_MOTHER_BRAIN not in ready_boss_rooms(mb_inv, defeated_flags={"f_BeatSuperMetroid"})


# ---------------------------------------------------------------------------
# boss_readiness across variable Map Rando loadouts
# ---------------------------------------------------------------------------


def test_bomb_torizo_space_jump_first_and_clean() -> None:
    # Space Jump first with only 5 missiles (no Bombs, no Morph, no Charge)
    sj_inv = FakeInventory(items=ITEM_SPACE_JUMP, missiles=5)
    r = boss_readiness(ROOM_BOMB_TORIZO, sj_inv)
    assert r.ready is True
    assert r.strategy == "generic_variable"
    assert r.flag_name == "f_DefeatedBombTorizo"

    # 5 missiles alone without Space Jump or Morph is blocked
    bare = FakeInventory(missiles=5)
    r_blocked = boss_readiness(ROOM_BOMB_TORIZO, bare)
    assert r_blocked.ready is False
    assert r_blocked.strategy == "blocked"
    assert r_blocked.missing_requirements

    # Standard Bombs + 10 Missiles uses bomb_torizo_clean
    clean = _make_sm_state(items=ITEM_MORPH | ITEM_BOMBS, missiles=10)
    r_clean = boss_readiness(ROOM_BOMB_TORIZO, clean)
    assert r_clean.ready is True
    assert r_clean.strategy == "bomb_torizo_clean"


def test_spore_spawn_requires_morph() -> None:
    no_morph = FakeInventory(collected_beams=BEAM_CHARGE, missiles=20)
    assert boss_readiness(ROOM_SPORE_SPAWN, no_morph).ready is False

    with_morph_charge = FakeInventory(items=ITEM_MORPH, collected_beams=BEAM_CHARGE)
    r = boss_readiness(ROOM_SPORE_SPAWN, with_morph_charge)
    assert r.ready is True
    assert r.strategy == "generic_variable"

    with_morph_supers = FakeInventory(items=ITEM_MORPH, supers=4)
    r2 = boss_readiness(ROOM_SPORE_SPAWN, with_morph_supers)
    assert r2.ready is True
    assert r2.strategy == "spore_spawn_clean"


def test_kraid_adaptive_quick_and_generic() -> None:
    # Charge + 1000 ammo eq -> adaptive kill even at 99 energy
    r_adapt = boss_readiness(ROOM_KRAID, FakeInventory(collected_beams=BEAM_CHARGE, missiles=10))
    assert r_adapt.ready is True
    assert r_adapt.strategy == "kraid_adaptive_kill"

    # No Charge, 3 Supers + 1 Missile -> quick kill no hijump
    r_qk = boss_readiness(ROOM_KRAID, FakeInventory(supers=3, missiles=1))
    assert r_qk.ready is True
    assert r_qk.strategy == "kraid_quick_kill_no_hijump"

    # No Charge, Missiles only: Phase 2 cannot be won (Seed 2: 12 and 20 Missiles both stall),
    # so the planner must fetch Supers or Charge first.
    for missiles in (12, 20):
        r_ms = boss_readiness(ROOM_KRAID, FakeInventory(energy=299, missiles=missiles))
        assert r_ms.ready is False
        assert r_ms.strategy == "blocked"


def test_phantoon_charge_vs_missile_only_vs_charge_only() -> None:
    # Charge + ammo + 199 HP -> phantoon_search
    r_search = boss_readiness(
        ROOM_PHANTOON,
        FakeInventory(energy=99, reserve_energy=100, collected_beams=BEAM_CHARGE, missiles=5),
    )
    assert r_search.ready is True
    assert r_search.strategy == "phantoon_search"

    # No Charge, Missiles >= 25 + 199 HP -> phantoon_doppler
    r_dop = boss_readiness(ROOM_PHANTOON, FakeInventory(energy=199, missiles=25))
    assert r_dop.ready is True
    assert r_dop.strategy == "phantoon_doppler"

    # Charge-only (0 ammo) + 199 HP -> generic_variable
    r_chg_only = boss_readiness(ROOM_PHANTOON, FakeInventory(energy=199, collected_beams=BEAM_CHARGE))
    assert r_chg_only.ready is True
    assert r_chg_only.strategy == "generic_variable"

    # Low HP -> blocked even with Charge
    r_low = boss_readiness(ROOM_PHANTOON, FakeInventory(energy=99, collected_beams=BEAM_CHARGE, missiles=30))
    assert r_low.ready is False
    assert r_low.strategy == "blocked"


def test_botwoon_and_draygon_gravity_and_no_speed_booster() -> None:
    # Without Gravity, both Botwoon and Draygon are blocked
    no_grav = FakeInventory(items=ITEM_SPEED_BOOSTER, collected_beams=BEAM_CHARGE, energy=499, supers=20)
    assert boss_readiness(ROOM_BOTWOON, no_grav).ready is False
    assert boss_readiness(ROOM_DRAYGON, no_grav).ready is False

    # Gravity + Speed Booster -> draygon_shinespark
    with_speed = FakeInventory(items=ITEM_GRAVITY | ITEM_SPEED_BOOSTER, energy=299)
    r_spark = boss_readiness(ROOM_DRAYGON, with_speed)
    assert r_spark.ready is True
    assert r_spark.strategy == "draygon_shinespark"

    # Gravity + Grapple (with or without Speed Booster) -> draygon_grapple (restore-free, 0 ammo)
    with_grapple = FakeInventory(items=ITEM_GRAVITY | ITEM_GRAPPLE, energy=299)
    r_grap = boss_readiness(ROOM_DRAYGON, with_grapple)
    assert r_grap.ready is True
    assert r_grap.strategy == "draygon_grapple"

    with_both = FakeInventory(items=ITEM_GRAVITY | ITEM_SPEED_BOOSTER | ITEM_GRAPPLE, energy=299)
    r_both = boss_readiness(ROOM_DRAYGON, with_both)
    assert r_both.ready is True
    assert r_both.strategy == "draygon_grapple"

    # Gravity without Speed Booster or Grapple, with 6000 ammo eq -> generic_variable
    with_ammo = FakeInventory(items=ITEM_GRAVITY, energy=299, supers=20)
    r_ammo = boss_readiness(ROOM_DRAYGON, with_ammo)
    assert r_ammo.ready is True
    assert r_ammo.strategy == "generic_variable"

    # Botwoon with Gravity + 299 HP + 10 Supers -> botwoon_clean
    r_bot = boss_readiness(ROOM_BOTWOON, FakeInventory(items=ITEM_GRAVITY, energy=299, supers=10))
    assert r_bot.ready is True
    assert r_bot.strategy == "botwoon_clean"


def test_crocomire_and_golden_torizo() -> None:
    # Crocomire's Room is unheated: ready without Varia at 99+ HP with Charge or 15M/5S.
    r_croc = boss_readiness(ROOM_CROCOMIRE, FakeInventory(energy=99, collected_beams=BEAM_CHARGE))
    assert r_croc.ready is True
    assert r_croc.strategy == "generic_variable"

    r_croc_push = boss_readiness(ROOM_CROCOMIRE, FakeInventory(energy=199, missiles=20))
    assert r_croc_push.ready is True
    assert r_croc_push.strategy == "crocomire_push"

    # Crocomire blocked when < 99 HP or lacking offense (Charge / 15 Missiles / 5 Supers).
    assert boss_readiness(ROOM_CROCOMIRE, FakeInventory(energy=50, missiles=20)).ready is False
    assert boss_readiness(ROOM_CROCOMIRE, FakeInventory(energy=199, missiles=10)).ready is False

    # Golden Torizo: Charge + Plasma + Varia + 399 HP -> golden_torizo_clean
    r_gt_clean = boss_readiness(
        ROOM_GOLDEN_TORIZO,
        FakeInventory(items=ITEM_VARIA, collected_beams=BEAM_CHARGE | BEAM_PLASMA, energy=399),
    )
    assert r_gt_clean.ready is True
    assert r_gt_clean.strategy == "golden_torizo_clean"

    # Golden Torizo: No Charge, 25 Supers -> generic_variable
    r_gt_sup = boss_readiness(ROOM_GOLDEN_TORIZO, FakeInventory(items=ITEM_VARIA, energy=399, supers=25))
    assert r_gt_sup.ready is True
    assert r_gt_sup.strategy == "generic_variable"


def test_ridley_plasma_without_spazer_and_low_hp() -> None:
    # Plasma without Spazer (no Wave/Ice/Spazer required!) -> ready & ridley_steer
    plasma_no_spazer = FakeInventory(
        items=ITEM_VARIA,
        collected_beams=BEAM_CHARGE | BEAM_PLASMA,
        energy=499,
    )
    r_pl = boss_readiness(ROOM_RIDLEY, plasma_no_spazer)
    assert r_pl.ready is True
    assert r_pl.strategy == "ridley_steer"

    # Charge + Spazer without Plasma -> ridley_search
    spazer_only = FakeInventory(
        items=ITEM_VARIA,
        collected_beams=BEAM_CHARGE | BEAM_SPAZER,
        energy=399,
        reserve_energy=100,
    )
    r_sp = boss_readiness(ROOM_RIDLEY, spazer_only)
    assert r_sp.ready is True
    assert r_sp.strategy == "ridley_search"

    # No Charge, pure ammo >= 18000 (e.g. 60 Supers) -> generic_variable
    ammo_only = FakeInventory(items=ITEM_VARIA, energy=599, supers=60)
    r_ao = boss_readiness(ROOM_RIDLEY, ammo_only)
    assert r_ao.ready is True
    assert r_ao.strategy == "generic_variable"

    # Insufficient HP for Ridley (< 499) -> blocked
    low_hp = FakeInventory(items=ITEM_VARIA, collected_beams=BEAM_CHARGE | BEAM_PLASMA, energy=399)
    r_low = boss_readiness(ROOM_RIDLEY, low_hp)
    assert r_low.ready is False
    assert r_low.strategy == "blocked"
    assert any("499" in req for req in r_low.missing_requirements)


def test_mother_brain_rainbow_hp_and_variable_loadouts() -> None:
    # Varia + 340 HP + 4500 ammo + Zeb-skip kit (Morph+Bombs+HiJump+Ice) + Charge -> mother_brain_full
    full_mb = FakeInventory(
        items=ITEM_VARIA | ITEM_MORPH | ITEM_BOMBS | ITEM_HI_JUMP,
        collected_beams=BEAM_CHARGE | BEAM_ICE,
        energy=340,
        supers=15,
    )
    r_full = boss_readiness(ROOM_MOTHER_BRAIN, full_mb)
    assert r_full.ready is True
    assert r_full.strategy == "mother_brain_full"
    assert r_full.flag_name == FLAG_MOTHER_BRAIN
    assert FLAG_MOTHER_BRAIN == "f_DefeatedMotherBrain"

    # Without Zeb-skip (no Ice/HiJump), requires >= 8500 ammo eq for Zebetites + Glass + MB1
    var_mb_low_ammo = FakeInventory(
        items=ITEM_VARIA | ITEM_SPACE_JUMP,
        collected_beams=BEAM_CHARGE,
        energy=340,
        missiles=45,
    )
    assert boss_readiness(ROOM_MOTHER_BRAIN, var_mb_low_ammo).ready is False

    var_mb = FakeInventory(
        items=ITEM_VARIA | ITEM_SPACE_JUMP,
        collected_beams=BEAM_CHARGE,
        energy=340,
        missiles=85,
    )
    r_var = boss_readiness(ROOM_MOTHER_BRAIN, var_mb)
    assert r_var.ready is True
    assert r_var.strategy == "generic_variable"

    # Insufficient HP (< 340 even with Varia) -> blocked
    low_mb = FakeInventory(
        items=ITEM_VARIA | ITEM_MORPH | ITEM_BOMBS | ITEM_HI_JUMP,
        collected_beams=BEAM_CHARGE | BEAM_ICE,
        energy=315,
        supers=20,
    )
    assert boss_readiness(ROOM_MOTHER_BRAIN, low_mb).ready is False

    # No Varia reports Energy>=640 requirement (Rainbow deals 600 suitless)
    no_varia = FakeInventory(
        items=ITEM_MORPH | ITEM_BOMBS | ITEM_HI_JUMP,
        collected_beams=BEAM_CHARGE | BEAM_ICE,
        energy=500,
        supers=20,
    )
    r_nv = boss_readiness(ROOM_MOTHER_BRAIN, no_varia)
    assert r_nv.ready is False
    assert r_nv.min_energy == 640

    # No Charge requires >= 18000 ammo eq for MB2
    no_chg_low = FakeInventory(items=ITEM_VARIA, energy=499, supers=20)
    assert boss_readiness(ROOM_MOTHER_BRAIN, no_chg_low).ready is False

    no_chg_ok = FakeInventory(items=ITEM_VARIA, energy=499, supers=60)
    r_nc = boss_readiness(ROOM_MOTHER_BRAIN, no_chg_ok)
    assert r_nc.ready is True
    assert r_nc.strategy == "generic_variable"


def test_duck_typed_string_item_set_loadout() -> None:
    inv = SimpleNamespace(
        items={"Varia", "Gravity", "Morph", "SpaceJump", "Charge", "Plasma"},
        energy=599,
        reserve_energy=0,
        missiles=30,
        supers=15,
        power_bombs=5,
    )
    assert boss_readiness(ROOM_RIDLEY, inv).ready is True
    assert boss_readiness(ROOM_DRAYGON, inv).ready is True
    assert escape_readiness(inv) == "space_jump"


def test_ready_boss_rooms_filters_defeated() -> None:
    inv = FakeInventory(
        items=ITEM_VARIA | ITEM_MORPH | ITEM_BOMBS,
        collected_beams=BEAM_CHARGE,
        energy=299,
        missiles=15,
        supers=5,
    )
    rooms = ready_boss_rooms(inv)
    assert ROOM_BOMB_TORIZO in rooms
    assert ROOM_SPORE_SPAWN in rooms
    assert ROOM_KRAID in rooms
    assert ROOM_PHANTOON in rooms
    assert ROOM_CROCOMIRE in rooms
    assert ROOM_DRAYGON not in rooms  # no Gravity
    assert ROOM_RIDLEY not in rooms   # < 499 HP

    filtered = ready_boss_rooms(inv, defeated_flags=frozenset({"f_DefeatedKraid", "f_DefeatedPhantoon"}))
    assert ROOM_KRAID not in filtered
    assert ROOM_PHANTOON not in filtered
    assert ROOM_BOMB_TORIZO in filtered


# ---------------------------------------------------------------------------
# escape_readiness
# ---------------------------------------------------------------------------


def test_escape_readiness_variants() -> None:
    assert escape_readiness(FakeInventory(items=0)) == "basic"
    assert escape_readiness(FakeInventory(items=ITEM_HI_JUMP)) == "basic"
    assert escape_readiness(FakeInventory(items=ITEM_SPEED_BOOSTER)) == "speed_spark"
    assert escape_readiness(FakeInventory(items=ITEM_SPACE_JUMP)) == "space_jump"
    assert escape_readiness(FakeInventory(items=ITEM_SPACE_JUMP | ITEM_SPEED_BOOSTER)) == "space_jump"


# ---------------------------------------------------------------------------
# Generic weapon selection, step action, and fallback dispatch
# ---------------------------------------------------------------------------


def test_choose_generic_weapon_avoids_raging_phantoon() -> None:
    inv = FakeInventory(collected_beams=BEAM_CHARGE, missiles=10, supers=5)
    # Above 600 HP on Phantoon: use Missiles instead of Supers!
    assert choose_generic_weapon(inv, ROOM_PHANTOON, target_hp=1200) == WEAPON_MISSILES
    # At or below 600 HP on Phantoon: finish with Supers!
    assert choose_generic_weapon(inv, ROOM_PHANTOON, target_hp=600) == WEAPON_SUPERS
    # On other bosses: Supers first
    assert choose_generic_weapon(inv, ROOM_KRAID, target_hp=1000) == WEAPON_SUPERS
    # Without ammo: Beam
    inv_beam = FakeInventory(collected_beams=BEAM_CHARGE, missiles=0, supers=0)
    assert choose_generic_weapon(inv_beam, ROOM_PHANTOON, target_hp=1200) == WEAPON_BEAM


def test_generic_boss_step_action_space_jump_and_pickup_sweep() -> None:
    boss = Enemy(slot=0, enemy_id=0xE13F, x=140, y=160, hp=800, freeze_timer=0, x_radius=24, y_radius=32)

    # Space Jump dodging when boss is close
    st_sj = _make_sm_state(
        room_id=ROOM_BOMB_TORIZO,
        items=ITEM_SPACE_JUMP,
        beams=BEAM_CHARGE,
        samus_x=110,
        samus_y=180,
        vertical_direction=0,
    )
    btns, reason = generic_boss_step_action(
        st_sj, room_id=ROOM_BOMB_TORIZO, enemies=(boss,), pickups=(), frame_index=0, jump_held=False, charge=60,
    )
    assert reason == "generic_fight"
    assert "LEFT" in btns  # move away from close boss
    assert "A" in btns     # initiate Space Jump

    # Low HP sweeps safe pickup away from boss
    st_low = _make_sm_state(
        room_id=ROOM_KRAID,
        beams=BEAM_CHARGE,
        health=30,
        max_health=199,
        samus_x=100,
        samus_y=180,
    )
    safe_drop = Pickup(slot=0, kind=PICKUP_BIG_ENERGY, x=60, y=180)
    far_boss = Enemy(slot=0, enemy_id=0xE2BF, x=260, y=180, hp=1000, freeze_timer=0, x_radius=30, y_radius=40)
    btns_p, reason_p = generic_boss_step_action(
        st_low, room_id=ROOM_KRAID, enemies=(far_boss,), pickups=(safe_drop,), frame_index=1, jump_held=False,
    )
    assert reason_p == "generic_pickup"
    assert "LEFT" in btns_p


def test_play_boss_adaptive_falls_back_to_generic_on_specialized_error(monkeypatch: pytest.MonkeyPatch) -> None:
    wram = bytearray(0x20000)
    steps = {"count": 0}

    class FakeEnv:
        rom_path = "/tmp/fake_maprando.sfc"

        def __init__(self) -> None:
            self.data = SimpleNamespace(memory=SimpleNamespace(blocks={0x7E0000: wram}))

        def get_ram(self) -> bytearray:
            return wram[:0x2000]

    class FakeSession:
        def __init__(self) -> None:
            self.env = FakeEnv()
            self.frame = 0
            self.state = _make_sm_state(
                room_id=ROOM_KRAID,
                beams=BEAM_CHARGE,
                health=199,
                max_health=199,
                missiles=15,
            )

        def step(self, action: Any, reason: str = "") -> SuperMetroidState:
            self.frame += 1
            steps["count"] += 1
            if steps["count"] >= 3:
                wram[ADDR_BOSS_BITS + 1] = 0x01  # Set Kraid boss bit
            return self.state

    # Force specialized Kraid controller to fail precondition check
    def _boom(session: Any, *, rom_path: str | None = None) -> Any:
        assert rom_path == "/tmp/fake_maprando.sfc"
        raise RuntimeError("precondition mismatch in randomized seed")

    monkeypatch.setattr(kraid, "play_kraid_adaptive_kill", _boom)

    sess = FakeSession()
    final_state = play_boss_adaptive(sess, ROOM_KRAID, max_frames=20)
    assert final_state.room_id == ROOM_KRAID
    assert is_boss_defeated(sess.env, ROOM_KRAID) is True
    assert steps["count"] == 3


def test_play_generic_boss_fight_exits_when_boss_already_defeated() -> None:
    wram = bytearray(0x20000)
    wram[ADDR_BOSS_BITS + 3] = 0x01  # Phantoon already defeated

    class FakeEnv:
        def __init__(self) -> None:
            self.data = SimpleNamespace(memory=SimpleNamespace(blocks={0x7E0000: wram}))

    class FakeSession:
        def __init__(self) -> None:
            self.env = FakeEnv()
            self.frame = 0
            self.state = _make_sm_state(room_id=ROOM_PHANTOON)

        def step(self, action: Any, reason: str = "") -> SuperMetroidState:
            raise AssertionError("should not step when boss is already defeated")

    sess = FakeSession()
    out = play_generic_boss_fight(sess, ROOM_PHANTOON, max_frames=10)
    assert out.room_id == ROOM_PHANTOON


# ---------------------------------------------------------------------------
# rom_path plumbing verification across kraid, phantoon, ridley, metal_pirates
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "fn",
    [
        kraid.search_kraid_kill,
        kraid.play_kraid_adaptive_kill,
        phantoon.search_phantoon_fight,
        phantoon.play_phantoon_search_fight,
        phantoon.play_phantoon_fast_exit,
        phantoon._search_doppler,
        ridley.play_ridley_search,
        ridley._plan_ridley_fight,
        metal_pirates.play_metal_pirates_echo_room,
        metal_pirates._plan_echo_kill,
        metal_pirates._planning_env,
    ],
)
def test_combat_functions_accept_optional_rom_path(fn: Any) -> None:
    sig = inspect.signature(fn)
    assert "rom_path" in sig.parameters, f"{fn.__qualname__} missing rom_path kwarg"
    param = sig.parameters["rom_path"]
    assert param.default is None


def test_phantoon_doppler_pool_key_includes_rom_path(monkeypatch: pytest.MonkeyPatch) -> None:
    import retro_harness.fastcore.pool as pool_mod
    import super_metroid.dev.common as common_mod

    captured: dict[str, Any] = {}

    class StopEarly(Exception):
        pass

    class DummyFactory:
        def __init__(self, backend: str, skip_dsp: bool = False, rom_path: str | None = None) -> None:
            captured["factory"] = (backend, skip_dsp, rom_path)

    def fake_get_pool(key: Any, jobs: int, factory: Any) -> Any:
        captured["key"] = key
        captured["jobs"] = jobs
        raise StopEarly

    monkeypatch.setattr(pool_mod, "get_pool", fake_get_pool)
    monkeypatch.setattr(common_mod, "SearchEnvFactory", DummyFactory)

    with pytest.raises(StopEarly):
        phantoon._search_doppler(b"\x00" * 16, phantoon.PhantoonSearchConfig(jobs=2), 1, None, rom_path="/tmp/r.sfc")

    assert captured["key"] == ("snes9x", True, "/tmp/r.sfc")
    assert captured["factory"] == ("snes9x", True, "/tmp/r.sfc")

    # Without rom_path: preserves legacy 2-tuple key and omits rom_path kwarg
    captured.clear()
    with pytest.raises(StopEarly):
        phantoon._search_doppler(b"\x00" * 16, phantoon.PhantoonSearchConfig(jobs=2), 1, None)

    assert captured["key"] == ("snes9x", True)
    assert captured["factory"] == ("snes9x", True, None)


def test_bomb_torizo_power_beam_space_jump_readiness_and_wakeup_kite() -> None:
    # Seed 4 Sphere 1: Space Jump + 0 missiles + no Charge is ready for Power Beam BT kill.
    sj_only = FakeInventory(items=ITEM_SPACE_JUMP, missiles=0)
    r = boss_readiness(ROOM_BOMB_TORIZO, sj_only)
    assert r.ready is True
    assert r.strategy == "generic_variable"
    assert r.min_ammo_eq == 0

    bt_dormant = Enemy(slot=0, enemy_id=0xEEFF, x=219, y=179, hp=800, freeze_timer=0, x_radius=18, y_radius=48)
    st_right = _make_sm_state(room_id=ROOM_BOMB_TORIZO, items=ITEM_SPACE_JUMP, samus_x=180, samus_y=187)
    btns_w, reason_w = generic_boss_step_action(
        st_right, room_id=ROOM_BOMB_TORIZO, enemies=(bt_dormant,), pickups=(), frame_index=0, jump_held=False,
    )
    assert reason_w == "generic_fight"
    assert "LEFT" in btns_w

    bt_active = Enemy(slot=0, enemy_id=0xEEFF, x=190, y=160, hp=600, freeze_timer=0, x_radius=18, y_radius=48)
    st_kite = _make_sm_state(room_id=ROOM_BOMB_TORIZO, items=ITEM_SPACE_JUMP, samus_x=80, samus_y=187)
    btns_k, reason_k = generic_boss_step_action(
        st_kite, room_id=ROOM_BOMB_TORIZO, enemies=(bt_active,), pickups=(), frame_index=0, jump_held=False,
    )
    assert reason_k == "generic_fight"
    assert "X" in btns_k
    assert "A" not in btns_k


# ---------------------------------------------------------------------------
# Endgame: Mother Brain Map Rando, Ship Boarding/Credits, Kill Rooms
# ---------------------------------------------------------------------------


def test_escape_active_and_ship_boarding_helpers() -> None:
    from super_metroid.maprando.combat_adapter import (
        ROOM_LANDING_SITE,
        SHIP_POSE,
        is_escape_active,
        is_ship_boarded,
    )

    st_idle = _make_sm_state(room_id=ROOM_LANDING_SITE)
    assert is_escape_active(st_idle) is False
    assert is_ship_boarded(st_idle) is False

    st_esc = SuperMetroidState(**{**st_idle.__dict__, "timer_type": 6})
    assert is_escape_active(st_esc) is True
    assert is_ship_boarded(st_esc) is False

    st_board = SuperMetroidState(**{**st_esc.__dict__, "pose": SHIP_POSE})
    assert is_ship_boarded(st_board) is True

    wram = bytearray(0x20000)
    wram[ADDR_TIMER_TYPE] = 6
    assert is_escape_active(wram) is True
    wram[0x079B : 0x079D] = ROOM_LANDING_SITE.to_bytes(2, "little")
    wram[0x0A1C : 0x0A1E] = SHIP_POSE.to_bytes(2, "little")
    assert is_ship_boarded(wram) is True


def test_play_ship_boarding_and_credits_wait() -> None:
    from super_metroid.maprando.combat_adapter import (
        ROOM_LANDING_SITE,
        SHIP_POS_PX,
        SHIP_POSE,
        play_escape_ship_and_credits,
    )

    wram = bytearray(0x20000)
    wram[ADDR_TIMER_TYPE] = 6

    class FakeEnv:
        def __init__(self) -> None:
            self.data = SimpleNamespace(memory=SimpleNamespace(blocks={0x7E0000: wram}))

        def get_ram(self) -> bytearray:
            return wram

    class FakeSession:
        def __init__(self) -> None:
            self.env = FakeEnv()
            self.frame = 0
            self.actions: list[Any] = []
            self.state = SuperMetroidState(
                **{
                    **_make_sm_state(
                        room_id=ROOM_LANDING_SITE,
                        samus_x=SHIP_POS_PX[0] - 10,
                        samus_y=SHIP_POS_PX[1],
                    ).__dict__,
                    "timer_type": 6,
                }
            )

        def step(self, action: Any, reason: str = "") -> SuperMetroidState:
            self.frame += 1
            self.actions.append((action, reason))
            if self.frame == 1:
                self.state = SuperMetroidState(**{**self.state.__dict__, "samus_x": SHIP_POS_PX[0]})
            elif self.frame == 2:
                self.state = SuperMetroidState(**{**self.state.__dict__, "pose": SHIP_POSE})
            elif self.frame == 3:
                self.state = SuperMetroidState(
                    **{**self.state.__dict__, "game_state": 39, "phase": GameplayPhase.ENDING_OR_CREDITS}
                )
                wram[0x0998 : 0x099A] = (39).to_bytes(2, "little")
            elif self.frame == 5:
                wram[0x1F51 : 0x1F53] = (0xE7BA).to_bytes(2, "little")
                wram[0x1997 : 0x1999] = (0xFFB0).to_bytes(2, "little")
                wram[0x19CD:0x19D5] = b"\x00" * 8
            return self.state

    sess = FakeSession()
    play_escape_ship_and_credits(sess, board_timeout=20, credits_timeout=20)
    assert sess.frame == 5
    # Verify final action reached credits cleanly
    assert sess.actions[-1][1] == "maprando_credits_wait"


def test_play_mother_brain_maprando_exits_to_random_room() -> None:
    from super_metroid.maprando.combat_adapter import (
        ROOM_METROID_2,
        play_mother_brain_maprando,
    )

    wram = bytearray(0x20000)
    byte_idx, bit_idx = divmod(EVENT_MOTHER_BRAIN_DEFEATED, 8)
    wram[ADDR_EVENT_FLAGS + byte_idx] = 1 << bit_idx
    wram[ADDR_TIMER_TYPE] = 6

    class FakeEnv:
        def __init__(self) -> None:
            self.data = SimpleNamespace(memory=SimpleNamespace(blocks={0x7E0000: wram}))

        def get_ram(self) -> bytearray:
            return wram

    class FakeSession:
        def __init__(self) -> None:
            self.env = FakeEnv()
            self.frame = 0
            self.state = SuperMetroidState(
                **{
                    **_make_sm_state(room_id=ROOM_MOTHER_BRAIN, samus_x=100, samus_y=160).__dict__,
                    "timer_type": 6,
                }
            )

        def step(self, action: Any, reason: str = "") -> SuperMetroidState:
            self.frame += 1
            if self.frame >= 4:
                # Exit to Seed 1's randomized destination (Metroid Room 2), NOT vanilla 0xDE4D
                self.state = SuperMetroidState(
                    **{**self.state.__dict__, "room_id": ROOM_METROID_2, "phase": GameplayPhase.ORDINARY_GAMEPLAY}
                )
            return self.state

    sess = FakeSession()
    out = play_mother_brain_maprando(sess)
    assert out.room_id == ROOM_METROID_2
    assert sess.frame == 4


def test_play_boss_adaptive_routes_mother_brain_to_maprando(monkeypatch: pytest.MonkeyPatch) -> None:
    from super_metroid.maprando import combat_adapter as ca

    called: list[str] = []

    def fake_mb(session: Any, *, max_frames: int = 24_000) -> SuperMetroidState:
        called.append("maprando")
        return _make_sm_state(room_id=ca.ROOM_METROID_2)

    monkeypatch.setattr(ca, "play_mother_brain_maprando", fake_mb)

    wram = bytearray(0x20000)

    class FakeEnv:
        def __init__(self) -> None:
            self.data = SimpleNamespace(memory=SimpleNamespace(blocks={0x7E0000: wram}))

        def get_ram(self) -> bytearray:
            return wram

    class FakeSession:
        def __init__(self) -> None:
            self.env = FakeEnv()
            self.frame = 0
            # Variable loadout missing Ice & HiJump — still routes to play_mother_brain_maprando
            self.state = _make_sm_state(room_id=ROOM_MOTHER_BRAIN, items=ITEM_VARIA, beams=BEAM_CHARGE, health=350)

    out = ca.play_boss_adaptive(FakeSession(), ROOM_MOTHER_BRAIN)
    assert called == ["maprando"]
    assert out.room_id == ca.ROOM_METROID_2


def test_room_clear_metroid_freezes_then_fires_missile() -> None:
    from super_metroid.maprando.combat_adapter import (
        MANDATORY_CLEAR_ROOMS,
        ROOM_METAL_PIRATES,
        ROOM_METROID_1,
        _room_clear_step_action,
        is_room_cleared,
    )

    assert ROOM_METAL_PIRATES in MANDATORY_CLEAR_ROOMS
    assert ROOM_METROID_1 in MANDATORY_CLEAR_ROOMS

    # Kill quota check in WRAM
    wram = bytearray(0x20000)
    wram[0x0E52 : 0x0E54] = (2).to_bytes(2, "little")
    wram[0x0E50 : 0x0E52] = (1).to_bytes(2, "little")
    assert is_room_cleared(wram) is False
    wram[0x0E50 : 0x0E52] = (2).to_bytes(2, "little")
    assert is_room_cleared(wram) is True

    # Unfrozen real Metroid (0xDD7F, 500 HP) prioritized over closer respawning Rinka (0xD23F)
    rinka = Enemy(slot=4, enemy_id=0xD23F, x=120, y=180, hp=10, freeze_timer=0, x_radius=8, y_radius=8)
    metroid_unfrozen = Enemy(slot=0, enemy_id=0xDD7F, x=180, y=180, hp=500, freeze_timer=0, x_radius=16, y_radius=16)
    st_ice = _make_sm_state(room_id=ROOM_METROID_1, beams=BEAM_ICE, missiles=10, selected_item=WEAPON_MISSILES)
    btns, reason = _room_clear_step_action(
        st_ice, room_id=ROOM_METROID_1, enemies=(rinka, metroid_unfrozen), frame_index=0, jump_held=False,
    )
    assert reason == "room_clear_select"
    assert btns == ("Y",)

    # Frozen Metroid with Beam selected -> switches to Missiles to kill
    metroid_frozen = Enemy(slot=0, enemy_id=0xDD7F, x=180, y=180, hp=500, freeze_timer=120, x_radius=16, y_radius=16)
    st_beam = _make_sm_state(room_id=ROOM_METROID_1, beams=BEAM_ICE, missiles=10, selected_item=WEAPON_BEAM)
    btns2, reason2 = _room_clear_step_action(
        st_beam, room_id=ROOM_METROID_1, enemies=(rinka, metroid_frozen), frame_index=0, jump_held=False,
    )
    assert reason2 == "room_clear_select"
    assert btns2 == ("SELECT",)

    # Unfrozen Metroid with Beam selected and Rinka closer behind -> runs RIGHT toward Metroid (not LEFT toward Rinka)
    rinka_close = Enemy(slot=4, enemy_id=0xD23F, x=80, y=180, hp=10, freeze_timer=0, x_radius=8, y_radius=8)
    metroid_far = Enemy(slot=0, enemy_id=0xDD7F, x=260, y=180, hp=500, freeze_timer=0, x_radius=16, y_radius=16)
    st_aim = _make_sm_state(room_id=ROOM_METROID_1, beams=BEAM_ICE, missiles=10, samus_x=100, samus_y=180, selected_item=WEAPON_BEAM)
    btns3, reason3 = _room_clear_step_action(
        st_aim, room_id=ROOM_METROID_1, enemies=(rinka_close, metroid_far), frame_index=0, jump_held=False,
    )
    assert reason3 == "room_clear_fight"
    assert "RIGHT" in btns3
    assert "LEFT" not in btns3


def test_tape_fork_events_and_opposing_dpad(tmp_path: Any) -> None:
    import numpy as np
    from retro_harness.controls import SNES_LEFT, SNES_RIGHT
    from super_metroid.maprando.tape import RouteTape, opposing_dpad_frames

    rom = tmp_path / "seed.sfc"
    rom.write_bytes(b"fake-rom-bytes")
    tape_path = tmp_path / "route.npz"

    buf = bytearray(16)

    class FakeEnv:
        def reset(self) -> None:
            buf[:] = b"\x00" * 16

        def step(self, action: Any) -> None:
            buf[0] = (buf[0] + 1) & 0xFF

        def get_ram(self) -> np.ndarray:
            return np.frombuffer(bytes(buf), dtype=np.uint8)

    env = FakeEnv()
    tape = RouteTape(tape_path, rom)
    act_r = np.zeros(12, dtype=np.uint8)
    act_r[SNES_RIGHT] = 1
    for _ in range(3):
        env.step(act_r)
        tape.append(act_r)
    tape.save(
        env,
        {"world": {"visited_rooms": [1]}, "location": [1, 0, 1], "steps": [{"s": 1}], "total_frames": 3, "items": [], "bosses": []},
        events=["boss:kraid"],
        save_fork_checkpoint=True,
    )
    for _ in range(2):
        env.step(act_r)
        tape.append(act_r)
    tape.save(
        env,
        {"world": {"visited_rooms": [1, 2]}, "location": [2, 0, 2], "steps": [{"s": 1}, {"s": 2}], "total_frames": 5, "items": ["ETank"], "bosses": ["kraid"]},
        save_fork_checkpoint=True,
    )

    loaded = RouteTape(tape_path, rom)
    loaded.load()
    assert loaded.boundaries[0]["events"] == ["boss:kraid"]
    ckpt0 = loaded.load_checkpoint_at(0)
    assert ckpt0 is not None
    assert ckpt0["world"] == {"visited_rooms": [1]}
    assert ckpt0["steps"] == [{"s": 1}]

    fork_path = tmp_path / "fork.npz"
    forked = loaded.fork(fork_path, boundary_index=0)
    assert len(forked.frames) == 3
    seen_frames: list[int] = []
    forked.replay(env, on_frame=lambda f, e: seen_frames.append(f))
    assert seen_frames == [1, 2, 3]

    bad = np.zeros((2, 12), dtype=np.uint8)
    bad[1, SNES_LEFT] = 1
    bad[1, SNES_RIGHT] = 1
    assert opposing_dpad_frames(bad) == 1


def test_verify_poweron_milestone_tracker_detects_full_clear() -> None:
    from super_metroid.maprando import verify_poweron as mod

    objs = ["f_DefeatedKraid", "f_DefeatedPhantoon", "f_DefeatedDraygon", "f_DefeatedRidley"]
    tracker = mod._MilestoneTracker(objs)

    wram = bytearray(0x20000)
    # Frame 1: pre-boot garbage WRAM (game_state=0, room_id=0) must be ignored
    wram[ADDR_BOSS_BITS + 1] = 0xFF
    wram[ADDR_BOSS_BITS + 2] = 0xFF
    wram[ADDR_BOSS_BITS + 3] = 0xFF
    wram[ADDR_BOSS_BITS + 4] = 0xFF
    wram[ADDR_TIMER_TYPE] = 6
    tracker.observe_wram(1, wram)
    assert tracker.objective_frames == {}
    assert tracker.mother_brain_defeated_frame is None
    assert tracker.escape_start is None

    # Clean booted state at Landing Site (game_state=8, room_id=0x91F8)
    wram = bytearray(0x20000)
    wram[0x079B : 0x079D] = (0x91F8).to_bytes(2, "little")
    wram[0x0998 : 0x099A] = (8).to_bytes(2, "little")
    tracker.observe_wram(5, wram)
    assert tracker.gameplay_started is True

    # Frame 10: Kraid
    wram[ADDR_BOSS_BITS + 1] = 0x01
    tracker.observe_wram(10, wram)
    # Frame 20: Phantoon, Draygon, Ridley
    wram[ADDR_BOSS_BITS + 3] = 0x01
    wram[ADDR_BOSS_BITS + 4] = 0x01
    wram[ADDR_BOSS_BITS + 2] = 0x01
    tracker.observe_wram(20, wram)
    assert tracker.all_objectives_frame == 20

    # Frame 30: MB defeated + escape starts inside MB room
    wram[0x079B : 0x079D] = ROOM_MOTHER_BRAIN.to_bytes(2, "little")
    byte_idx, bit_idx = divmod(EVENT_MOTHER_BRAIN_DEFEATED, 8)
    wram[ADDR_EVENT_FLAGS + byte_idx] = 1 << bit_idx
    wram[ADDR_TIMER_TYPE] = 6
    wram[0x0947] = 3
    wram[0x0946] = 40
    tracker.observe_wram(30, wram)
    assert tracker.mother_brain_defeated_frame == 30
    assert tracker.escape_start is not None and tracker.escape_start["frame"] == 30

    # Frame 40: exit MB into randomized room (0xDB31)
    wram[0x079B : 0x079D] = (0xDB31).to_bytes(2, "little")
    wram[0x0998 : 0x099A] = (8).to_bytes(2, "little")
    tracker.observe_wram(40, wram)
    assert tracker.escape_exited_mb == {"frame": 40, "room_id": "0xDB31"}

    # Frame 50: board ship at Landing Site
    wram[0x079B : 0x079D] = (0x91F8).to_bytes(2, "little")
    wram[0x0A1C : 0x0A1E] = (0x9B).to_bytes(2, "little")
    wram[0x0946] = 12
    tracker.observe_wram(50, wram)
    assert tracker.ship_boarded_info is not None and tracker.ship_boarded_info["frame"] == 50

    # Frame 60: credits complete
    wram[0x0998 : 0x099A] = (39).to_bytes(2, "little")
    wram[0x1F51 : 0x1F53] = (0xE7BA).to_bytes(2, "little")
    wram[0x1997 : 0x1999] = (0xFFB0).to_bytes(2, "little")
    wram[0x19CD:0x19D5] = b"\x00" * 8
    tracker.observe_wram(60, wram)
    assert tracker.credits_frame == 60


def test_mother_brain_mb1_fallback_aborts_when_out_of_ammo() -> None:
    from super_metroid.maprando.combat_adapter import play_mother_brain_maprando

    wram = bytearray(0x20000)
    # MB1 alive in slot 1 with HP=200
    wram[0x0F78 + 0x40 + 0x14 : 0x0F78 + 0x40 + 0x16] = (200).to_bytes(2, "little")

    class FakeEnv:
        def __init__(self) -> None:
            self.data = SimpleNamespace(memory=SimpleNamespace(blocks={0x7E0000: wram}))

        def get_ram(self) -> bytearray:
            return wram

    class FakeSession:
        def __init__(self) -> None:
            self.env = FakeEnv()
            self.frame = 0
            # Already on ledge (x=193), 0 Missiles, 0 Supers
            self.state = _make_sm_state(
                room_id=ROOM_MOTHER_BRAIN,
                samus_x=193,
                samus_y=155,
                health=463,
                missiles=0,
                supers=0,
                beams=BEAM_CHARGE | BEAM_PLASMA,
            )

        def step(self, action: Any, reason: str = "") -> SuperMetroidState:
            self.frame += 1
            return self.state

    with pytest.raises(RuntimeError, match="out of ammo with MB1 HP=200"):
        play_mother_brain_maprando(FakeSession())


def test_play_room_clear_combat_delegates_metal_pirates(monkeypatch: pytest.MonkeyPatch) -> None:
    from super_metroid.combat import metal_pirates as mp
    from super_metroid.maprando.combat_adapter import ROOM_METAL_PIRATES, play_room_clear_combat

    wram = bytearray(0x20000)
    wram[0x0E52 : 0x0E54] = (2).to_bytes(2, "little")
    wram[0x0E50 : 0x0E52] = (0).to_bytes(2, "little")
    called: list[dict[str, Any]] = []

    def fake_mp(
        session: Any,
        *,
        stand_distance: int = 125,
        max_fight_frames: int = 3600,
        max_exit_frames: int = 700,
    ) -> SuperMetroidState:
        called.append(
            {
                "stand_distance": stand_distance,
                "max_fight_frames": max_fight_frames,
                "max_exit_frames": max_exit_frames,
            }
        )
        wram[0x0E50 : 0x0E52] = (2).to_bytes(2, "little")
        raise TimeoutError("no exit needed in Map Rando")

    monkeypatch.setattr(mp, "play_metal_pirates_clean_room", fake_mp)

    class FakeEnv:
        def __init__(self) -> None:
            self.data = SimpleNamespace(memory=SimpleNamespace(blocks={0x7E0000: wram}))

        def get_ram(self) -> bytearray:
            return wram

    class FakeSession:
        def __init__(self) -> None:
            self.env = FakeEnv()
            self.frame = 0
            self.state = _make_sm_state(room_id=ROOM_METAL_PIRATES, beams=mp.REQUIRED_BEAMS, health=199)

        def step(self, action: Any, reason: str = "") -> SuperMetroidState:
            self.frame += 1
            return self.state

    out = play_room_clear_combat(FakeSession(), ROOM_METAL_PIRATES, max_frames=2400)
    assert out.room_id == ROOM_METAL_PIRATES
    assert called == [{"stand_distance": 100, "max_fight_frames": 4800, "max_exit_frames": 1}]


def test_play_boss_adaptive_prefers_ridley_steer_below_499_hp(monkeypatch: pytest.MonkeyPatch) -> None:
    from super_metroid.combat import ridley
    from super_metroid.maprando import combat_adapter as ca

    wram = bytearray(0x20000)
    called: list[str] = []

    def fake_steer(session: Any, *, rom_path: str | None = None) -> None:
        called.append("ridley_steer")
        wram[ADDR_BOSS_BITS + 2] = 0x01  # Ridley defeated

    monkeypatch.setattr(ridley, "play_ridley_steer", fake_steer)

    class FakeEnv:
        def __init__(self) -> None:
            self.data = SimpleNamespace(memory=SimpleNamespace(blocks={0x7E0000: wram}))

        def get_ram(self) -> bytearray:
            return wram

    class FakeSession:
        def __init__(self) -> None:
            self.env = FakeEnv()
            self.frame = 0
            # Varia+Charge+Plasma at E=364 (< 499 planner gate)
            self.state = _make_sm_state(
                room_id=ROOM_RIDLEY,
                items=ITEM_VARIA,
                beams=BEAM_CHARGE | BEAM_PLASMA,
                health=364,
            )

    out = ca.play_boss_adaptive(FakeSession(), ROOM_RIDLEY)
    assert called == ["ridley_steer"]
    assert out.room_id == ROOM_RIDLEY


def test_play_boss_live_dispatches_restore_free_controllers(monkeypatch: pytest.MonkeyPatch) -> None:
    from super_metroid.combat import phantoon as ph_mod
    from super_metroid.combat import ridley as ri_mod
    from super_metroid.maprando import combat_adapter as ca

    calls: list[str] = []

    def _make_sess(room_id: int, **kw: Any) -> tuple[Any, bytearray]:
        wram = bytearray(0x20000)

        class FakeEnv:
            def __init__(self) -> None:
                self.data = SimpleNamespace(memory=SimpleNamespace(blocks={0x7E0000: wram}))
                self.em = SimpleNamespace(
                    set_state=lambda *a, **k: (_ for _ in ()).throw(AssertionError("set_state forbidden in live mode"))
                )

            def get_ram(self) -> bytearray:
                return wram

        class FakeSession:
            def __init__(self) -> None:
                self.env = FakeEnv()
                self.frame = 0
                self.state = _make_sm_state(room_id=room_id, **kw)

            def step(self, action: Any, reason: str = "") -> SuperMetroidState:
                self.frame += 1
                return self.state

        return FakeSession(), wram

    def fake_kraid(session: Any, *, max_frames: int = 6000) -> SuperMetroidState:
        calls.append("kraid_live")
        session.env.get_ram()[ADDR_BOSS_BITS + 1] = 0x01
        return session.state

    def fake_draygon(session: Any, *, max_frames: int = 7200) -> SuperMetroidState:
        calls.append("draygon_grapple")
        session.env.get_ram()[ADDR_BOSS_BITS + 4] = 0x01
        return session.state

    def fake_phantoon_clean(session: Any) -> Any:
        calls.append("phantoon_clean")
        session.env.get_ram()[ADDR_BOSS_BITS + 3] = 0x01
        return SimpleNamespace(outcome="phantoon_defeated")

    class FakeRidleyAutopilot:
        def __init__(self, session: Any, *, allow_fast_path: bool = False) -> None:
            assert allow_fast_path is False
            self._s = session

        def run(self) -> SuperMetroidState:
            calls.append("ridley_autopilot")
            self._s.env.get_ram()[ADDR_BOSS_BITS + 2] = 0x01
            return self._s.state

    def fake_mb(session: Any, *, max_frames: int = 24_000, live_mode: bool = False) -> SuperMetroidState:
        assert live_mode is True
        calls.append("mb_live")
        return session.state

    monkeypatch.setattr(ca, "play_kraid_live_fight", fake_kraid)
    monkeypatch.setattr(ca, "play_draygon_grapple_fight", fake_draygon)
    monkeypatch.setattr(ph_mod, "play_phantoon_clean_fight", fake_phantoon_clean)
    monkeypatch.setattr(ri_mod, "RidleyAutopilot", FakeRidleyAutopilot)
    monkeypatch.setattr(ca, "play_mother_brain_maprando", fake_mb)

    s_k, _ = _make_sess(ROOM_KRAID, health=99, missiles=5, supers=4)
    ca.play_boss_live(s_k, ROOM_KRAID)
    s_d, _ = _make_sess(ROOM_DRAYGON, items=ITEM_GRAVITY | ITEM_GRAPPLE, health=299)
    ca.play_boss_live(s_d, ROOM_DRAYGON)
    s_p, _ = _make_sess(ROOM_PHANTOON, health=299, beams=BEAM_CHARGE)
    ca.play_boss_live(s_p, ROOM_PHANTOON)
    s_r, _ = _make_sess(ROOM_RIDLEY, items=ITEM_VARIA, beams=BEAM_CHARGE | BEAM_SPAZER, health=499)
    ca.play_boss_live(s_r, ROOM_RIDLEY)
    s_mb, _ = _make_sess(ROOM_MOTHER_BRAIN, items=ITEM_VARIA, beams=BEAM_CHARGE, health=499)
    ca.play_boss_live(s_mb, ROOM_MOTHER_BRAIN)

    assert calls == ["kraid_live", "draygon_grapple", "phantoon_clean", "ridley_autopilot", "mb_live"]


def test_ridley_west_door_and_phantoon_search_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    from super_metroid.combat import phantoon as ph_mod
    from super_metroid.combat import ridley as ri_mod
    from super_metroid.maprando import combat_adapter as ca

    events: list[str] = []
    wram = bytearray(0x20000)

    class FakeEnv:
        def __init__(self) -> None:
            self.data = SimpleNamespace(memory=SimpleNamespace(blocks={0x7E0000: wram}))

        def get_ram(self) -> bytearray:
            return wram

    class FakeSession:
        def __init__(self, room_id: int, *, sx: int, sy: int) -> None:
            self.env = FakeEnv()
            self.frame = 0
            self.state = _make_sm_state(room_id=room_id, samus_x=sx, samus_y=sy, health=299)

        def step(self, action: Any, reason: str = "") -> SuperMetroidState:
            self.frame += 1
            return self.state

    # Ridley west-door entry (n1: x=24, y=378) bypasses east-door search and uses RidleyAutopilot
    def boom_search(*a: Any, **k: Any) -> None:
        raise AssertionError("east-door play_ridley_search should not run on west-door entry")

    class FakeAP:
        def __init__(self, session: Any, *, allow_fast_path: bool = False) -> None:
            self._s = session

        def run(self) -> SuperMetroidState:
            events.append("ridley_west_ap")
            wram[ADDR_BOSS_BITS + 2] = 0x01
            return self._s.state

    monkeypatch.setattr(ri_mod, "play_ridley_search", boom_search)
    monkeypatch.setattr(ri_mod, "RidleyAutopilot", FakeAP)
    assert ca._dispatch_specialized(FakeSession(ROOM_RIDLEY, sx=24, sy=378), ROOM_RIDLEY, "ridley_search", None) is True

    # Phantoon search error falls back cleanly to restore-free play_phantoon_clean_fight
    monkeypatch.setattr(ph_mod, "play_phantoon_search_fight", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no plan")))

    def fake_ph_clean(session: Any) -> Any:
        events.append("phantoon_clean_fb")
        wram[ADDR_BOSS_BITS + 3] = 0x01
        return SimpleNamespace(outcome="phantoon_defeated")

    monkeypatch.setattr(ph_mod, "play_phantoon_clean_fight", fake_ph_clean)
    assert ca._dispatch_specialized(FakeSession(ROOM_PHANTOON, sx=39, sy=124), ROOM_PHANTOON, "phantoon_search", None) is True
    assert events == ["ridley_west_ap", "phantoon_clean_fb"]



def test_play_room_clear_combat_navigates_to_distant_enemy(monkeypatch: pytest.MonkeyPatch) -> None:
    from super_metroid.maprando import combat_adapter as ca
    from super_metroid.maprando import reactive_nav as rn

    wram = bytearray(0x20000)
    wram[0x0E52 : 0x0E54] = (5).to_bytes(2, "little")
    wram[0x0E50 : 0x0E52] = (4).to_bytes(2, "little")
    far_enemy = Enemy(slot=1, enemy_id=0xF353, x=697, y=83, hp=20, freeze_timer=0, x_radius=16, y_radius=24)
    nav_calls: list[dict[str, Any]] = []

    def fake_list_enemies(session: Any) -> tuple[Enemy, ...]:
        return () if nav_calls else (far_enemy,)

    def fake_nav(session: Any, target_px: tuple[int, int], **kwargs: Any) -> Any:
        nav_calls.append({"target_px": target_px, **kwargs})
        wram[0x0E50 : 0x0E52] = (5).to_bytes(2, "little")
        return SimpleNamespace(reached=True)

    monkeypatch.setattr(ca, "list_enemies", fake_list_enemies)
    monkeypatch.setattr(rn, "run_reactive_nav", fake_nav)

    class FakeEnv:
        def __init__(self) -> None:
            self.data = SimpleNamespace(memory=SimpleNamespace(blocks={0x7E0000: wram}))

        def get_ram(self) -> bytearray:
            return wram

    class FakeSession:
        def __init__(self) -> None:
            self.env = FakeEnv()
            self.frame = 0
            self.state = _make_sm_state(room_id=ca.ROOM_PIT, samus_x=101, samus_y=435, health=299)

        def step(self, action: Any, reason: str = "") -> SuperMetroidState:
            self.frame += 1
            return self.state

    out = ca.play_room_clear_combat(FakeSession(), ca.ROOM_PIT, max_frames=100)
    assert out.room_id == ca.ROOM_PIT
    assert len(nav_calls) == 1
    assert nav_calls[0]["target_px"] == (697, 83)
    assert nav_calls[0]["restore_on_fail"] is False
    assert nav_calls[0]["capture_best_snapshot"] is False


def test_play_room_clear_combat_aborts_on_power_beam_immune_pirates(monkeypatch: pytest.MonkeyPatch) -> None:
    from super_metroid.maprando import combat_adapter as ca

    wram = bytearray(0x20000)
    wram[0x0E52 : 0x0E54] = (4).to_bytes(2, "little")
    wram[0x0E50 : 0x0E52] = (1).to_bytes(2, "little")
    green_pirate = Enemy(slot=1, enemy_id=0xF693, x=288, y=160, hp=90, freeze_timer=0, x_radius=16, y_radius=24)
    monkeypatch.setattr(ca, "list_enemies", lambda _s: (green_pirate,))

    class FakeEnv:
        def __init__(self) -> None:
            self.data = SimpleNamespace(memory=SimpleNamespace(blocks={0x7E0000: wram}))

        def get_ram(self) -> bytearray:
            return wram

    class FakeSession:
        def __init__(self) -> None:
            self.env = FakeEnv()
            self.frame = 0
            # Seed 3 Baby Kraid repro: 0 ammo, 0 beams, no Bombs/Screw/Speed
            self.state = _make_sm_state(
                room_id=ca.ROOM_BABY_KRAID,
                items=ITEM_VARIA | ITEM_MORPH | ITEM_HI_JUMP | ITEM_SPACE_JUMP,
                beams=0,
                missiles=0,
                supers=0,
                power_bombs=0,
                health=272,
            )

        def step(self, action: Any, reason: str = "") -> SuperMetroidState:
            raise AssertionError("should fast-abort instead of shooting immune pirate")

    sess = FakeSession()
    out = ca.play_room_clear_combat(sess, ca.ROOM_BABY_KRAID, max_frames=500)
    assert out.room_id == ca.ROOM_BABY_KRAID
    assert sess.frame == 0
    assert ca.is_room_cleared(sess, ca.ROOM_BABY_KRAID) is False

    # Seed 5 Metal Pirates repro: 9M + 4S = 2100 ammo-eq < 3600 HP, no Charge/Plasma/Spazer
    metal_pirate = Enemy(slot=0, enemy_id=0xF593, x=231, y=176, hp=1800, freeze_timer=0, x_radius=24, y_radius=32)
    monkeypatch.setattr(ca, "list_enemies", lambda _s: (metal_pirate,))
    st_mp_low = _make_sm_state(room_id=ca.ROOM_METAL_PIRATES, beams=0, missiles=9, supers=4, health=186)
    sess_mp = FakeSession()
    sess_mp.state = st_mp_low
    out_mp = ca.play_room_clear_combat(sess_mp, ca.ROOM_METAL_PIRATES, max_frames=500)
    assert out_mp.room_id == ca.ROOM_METAL_PIRATES
    assert sess_mp.frame == 0
    assert out_mp.missiles == 9 and out_mp.super_missiles == 4


def test_dispatch_specialized_handles_all_evidence_shapes(monkeypatch: pytest.MonkeyPatch) -> None:
    from super_metroid.combat import bomb_torizo, botwoon, crocomire, draygon, spore_spawn
    from super_metroid.maprando import combat_adapter as ca

    wram = bytearray(0x20000)

    class FakeEnv:
        def __init__(self) -> None:
            self.data = SimpleNamespace(memory=SimpleNamespace(blocks={0x7E0000: wram}))

        def get_ram(self) -> bytearray:
            return wram

    class FakeSession:
        def __init__(self, room_id: int) -> None:
            self.env = FakeEnv()
            self.frame = 0
            self.state = _make_sm_state(room_id=room_id)

    monkeypatch.setattr(
        spore_spawn,
        "play_spore_spawn_fight",
        lambda _s: SimpleNamespace(boss_bit_frame=123),  # no boss_bit_set attr!
    )
    assert ca._dispatch_specialized(FakeSession(ROOM_SPORE_SPAWN), ROOM_SPORE_SPAWN, "spore_spawn_clean", None) is True

    monkeypatch.setattr(
        bomb_torizo,
        "play_bomb_torizo_fight",
        lambda _s, require_active=False: SimpleNamespace(boss_bit_frame=456),  # no boss_bit_set attr!
    )
    assert ca._dispatch_specialized(FakeSession(ROOM_BOMB_TORIZO), ROOM_BOMB_TORIZO, "bomb_torizo_clean", None) is True

    monkeypatch.setattr(
        botwoon,
        "play_botwoon_clean_fight",
        lambda _s: SimpleNamespace(outcome="botwoon_cleared", boss_bit_set=True),
    )
    assert ca._dispatch_specialized(FakeSession(ROOM_BOTWOON), ROOM_BOTWOON, "botwoon_clean", None) is True

    monkeypatch.setattr(
        draygon,
        "play_draygon_clean_fight_and_exit",
        lambda _s: SimpleNamespace(outcome="draygon_cleared", boss_bit_frame=789),
    )
    assert ca._dispatch_specialized(FakeSession(ROOM_DRAYGON), ROOM_DRAYGON, "draygon_shinespark", None) is True

    monkeypatch.setattr(
        crocomire,
        "play_crocomire_fight",
        lambda _s: SimpleNamespace(boss_bit_set=True, boss_bit_frame=999),
    )
    assert ca._dispatch_specialized(FakeSession(ROOM_CROCOMIRE), ROOM_CROCOMIRE, "crocomire_push", None) is True


def test_auto_reserve_refill_not_treated_as_death() -> None:
    from super_metroid.maprando import combat_adapter as ca

    # health=0 with reserve_health>0 in ordinary gameplay is Auto-Reserve refill, NOT death.
    st_refill = _make_sm_state(room_id=ROOM_MOTHER_BRAIN, health=0, max_health=199, reserve_health=300)
    assert ca._is_samus_dead(st_refill) is False
    assert ca._is_auto_reserve_refilling(st_refill) is True

    # health=0 with reserve_health=0 IS death.
    st_dead = _make_sm_state(room_id=ROOM_MOTHER_BRAIN, health=0, max_health=199, reserve_health=0)
    assert ca._is_samus_dead(st_dead) is True
    assert ca._is_auto_reserve_refilling(st_dead) is False

    # Explicit DEATH_OR_GAME_OVER phase IS death even if reserve_health>0 (manual reserve).
    st_manual_dead = SuperMetroidState(
        **{**st_refill.__dict__, "game_state": 26, "phase": GameplayPhase.DEATH_OR_GAME_OVER}
    )
    assert ca._is_samus_dead(st_manual_dead) is True


def test_dispatch_specialized_stops_before_vanilla_exit_on_boss_bit(monkeypatch: pytest.MonkeyPatch) -> None:
    from super_metroid.combat import draygon, ridley
    from super_metroid.maprando import combat_adapter as ca

    wram = bytearray(0x20000)
    vanilla_exit_called = {"ridley": False, "draygon": False}

    class FakeEnv:
        def __init__(self) -> None:
            self.data = SimpleNamespace(memory=SimpleNamespace(blocks={0x7E0000: wram}))

        def get_ram(self) -> bytearray:
            return wram

    class FakeSession:
        def __init__(self, room_id: int) -> None:
            self.env = FakeEnv()
            self.frame = 0
            self.state = _make_sm_state(room_id=room_id, health=199)

        def step(self, action: Any, reason: str = "") -> SuperMetroidState:
            self.frame += 1
            return self.state

    def fake_ridley(session: Any, *, rom_path: str | None = None) -> None:
        wram[ADDR_BOSS_BITS + 2] = 0x01
        session.step((), "ridley_search:wait_drops")
        vanilla_exit_called["ridley"] = True  # Should never be reached!

    def fake_draygon(session: Any) -> Any:
        wram[ADDR_BOSS_BITS + 4] = 0x01
        session.step((), "draygon_death_wait")
        vanilla_exit_called["draygon"] = True  # Should never be reached!

    monkeypatch.setattr(ridley, "play_ridley_search", fake_ridley)
    monkeypatch.setattr(draygon, "play_draygon_clean_fight_and_exit", fake_draygon)

    sess_r = FakeSession(ROOM_RIDLEY)
    assert ca._dispatch_specialized(sess_r, ROOM_RIDLEY, "ridley_search", None) is True
    assert vanilla_exit_called["ridley"] is False

    sess_d = FakeSession(ROOM_DRAYGON)
    assert ca._dispatch_specialized(sess_d, ROOM_DRAYGON, "draygon_shinespark", None) is True
    assert vanilla_exit_called["draygon"] is False


def test_draygon_grapple_aim_dodge_and_adaptive_dispatch(monkeypatch: pytest.MonkeyPatch) -> None:
    from super_metroid.maprando import combat_adapter as ca

    tl = (40, 184)
    # Grabbed facing left (pose 186) at horizontal level with TL -> HORIZ
    assert ca._draygon_grapple_aim(160, 192, 186, (tl,)) == ("HORIZ", True)
    # Grabbed facing left below-right at 45 deg -> R (up-left)
    assert ca._draygon_grapple_aim(140, 280, 187, (tl,)) == ("R", True)
    # Grabbed facing left above-right at 45 deg -> L (down-left)
    assert ca._draygon_grapple_aim(115, 130, 189, (tl,)) == ("L", True)
    # Grabbed facing right (pose 236) with only left-wall turret broken -> no same-side turret (mash out)
    assert ca._draygon_grapple_aim(200, 192, 236, (tl,)) == (None, False)
    # Grabbed facing right with broken BR turret (472, 344) -> HORIZ right
    assert ca._draygon_grapple_aim(360, 350, 236, (tl, (472, 344))) == ("HORIZ", True)

    # Analytical turret-shot dodger steps out of a shot heading right into Samus
    opt, min_d = ca._draygon_pick_dodge(
        240, 443, 0, [(210, 400, 2.0, 2.0)], want_x=240.0,
    )
    assert opt != "IDLE"
    assert min_d > 20.0

    # play_boss_adaptive routes Gravity+Grapple+Speed loadout to play_draygon_grapple_fight
    wram = bytearray(0x20000)
    called: list[str] = []

    def fake_grapple(session: Any, *, max_frames: int = 7200) -> SuperMetroidState:
        called.append("draygon_grapple")
        wram[ADDR_BOSS_BITS + 4] = 0x01
        return session.state

    monkeypatch.setattr(ca, "play_draygon_grapple_fight", fake_grapple)

    class FakeEnv:
        def __init__(self) -> None:
            self.data = SimpleNamespace(memory=SimpleNamespace(blocks={0x7E0000: wram}))

        def get_ram(self) -> bytearray:
            return wram

    class FakeSession:
        def __init__(self) -> None:
            self.env = FakeEnv()
            self.frame = 0
            self.state = _make_sm_state(
                room_id=ROOM_DRAYGON,
                items=ITEM_GRAVITY | ITEM_SPEED_BOOSTER | ITEM_GRAPPLE,
                beams=BEAM_CHARGE | BEAM_WAVE | BEAM_ICE,
                health=299,
                max_health=299,
                missiles=2,
                supers=0,
            )

    out = ca.play_boss_adaptive(FakeSession(), ROOM_DRAYGON)
    assert called == ["draygon_grapple"]
    assert out.room_id == ROOM_DRAYGON


def test_drop_into_golden_torizo_pit_from_east_ledge() -> None:
    from super_metroid.maprando import combat_adapter as ca

    wram = bytearray(0x20000)

    class FakeEnv:
        def __init__(self) -> None:
            self.data = SimpleNamespace(memory=SimpleNamespace(blocks={0x7E0000: wram}))

        def get_ram(self) -> bytearray:
            return wram

    class FakeSession:
        def __init__(self) -> None:
            self.env = FakeEnv()
            self.frame = 0
            self.state = _make_sm_state(room_id=ca.ROOM_GOLDEN_TORIZO, samus_x=212, samus_y=124)

        def step(self, action: Any, reason: str = "") -> SuperMetroidState:
            self.frame += 1
            x, y = int(self.state.samus_x), int(self.state.samus_y)
            # Walking left onto crumble bridge (104..136) drops Samus into pit (y >= 200).
            if action[6]:  # LEFT
                x = max(120, x - 4)
            if 104 <= x <= 136:
                y = min(210, y + 12)
            self.state = SuperMetroidState(**{**self.state.__dict__, "samus_x": x, "samus_y": y})
            return self.state

    sess = FakeSession()
    ca._drop_into_golden_torizo_pit(sess)
    assert sess.state.samus_y >= 200
    assert 104 <= sess.state.samus_x <= 136


def test_is_any_morph_recognizes_spring_ball_without_false_positive_on_crouch() -> None:
    from super_metroid.maprando import combat_adapter as ca

    # Standard morph ball
    st_m = SuperMetroidState(**{**_make_sm_state(). __dict__, "pose": 0x1D, "movement_type": 4})
    assert ca._is_any_morph(st_m) is True

    # Spring Ball morph poses (0x79..0x80) and movement types (17, 18, 19)
    for pose in (0x79, 0x7A, 0x7B, 0x7C, 0x80):
        st_sb = SuperMetroidState(**{**_make_sm_state().__dict__, "pose": pose, "movement_type": 17})
        assert ca._is_any_morph(st_sb) is True

    # Crouch transition (pose=0x36, mt=15) and crouched left (pose=0x28, mt=5) MUST NOT be treated as morph!
    st_crouch_tr = SuperMetroidState(**{**_make_sm_state().__dict__, "pose": 0x36, "movement_type": 15})
    assert ca._is_any_morph(st_crouch_tr) is False
    st_crouch = SuperMetroidState(**{**_make_sm_state().__dict__, "pose": 0x28, "movement_type": 5})
    assert ca._is_any_morph(st_crouch) is False


def test_kraid_live_seed5_minimal_no_charge_conserves_missiles_and_no_set_state() -> None:
    from super_metroid.maprando import combat_adapter as ca

    wram = bytearray(0x20000)
    # Place Kraid already in Phase 2 (e1y=251 <= 265, e1x=300) with mouth CLOSED (an=0x96DA)
    # and Samus with Seed 5 live loadout (no Charge, 98 E, 1 Missile, 1 Super = 400 dmg == 400 HP -> 0 spare eye missiles!)
    wram[0x0F78 + 0x40 + 2 : 0x0F78 + 0x40 + 4] = (300).to_bytes(2, "little")
    wram[0x0F78 + 0x40 + 6 : 0x0F78 + 0x40 + 8] = (251).to_bytes(2, "little")
    wram[0x0FA8 : 0x0FAA] = (0xAEA4).to_bytes(2, "little")
    wram[0x0FAA : 0x0FAC] = (0x96DA).to_bytes(2, "little")

    class FakeEnv:
        def __init__(self) -> None:
            self.data = SimpleNamespace(memory=SimpleNamespace(blocks={0x7E0000: wram}))
            self.em = SimpleNamespace(
                set_state=lambda *a, **k: (_ for _ in ()).throw(AssertionError("set_state forbidden in live mode"))
            )

        def get_ram(self) -> bytearray:
            return wram

    fired_x: list[int] = []

    class FakeSession:
        def __init__(self) -> None:
            self.env = FakeEnv()
            self.frame = 0
            self.state = SuperMetroidState(
                **{
                    **_make_sm_state(
                        room_id=ROOM_KRAID,
                        items=ITEM_VARIA | ITEM_GRAVITY | ITEM_MORPH | ITEM_SPACE_JUMP,
                        beams=0,
                        health=98,
                        max_health=99,
                        missiles=1,
                        supers=1,
                        selected_item=WEAPON_SUPERS,
                        samus_x=150,
                        samus_y=221,
                    ).__dict__,
                    "enemy0_hp": 400,
                }
            )

        def step(self, action: Any, reason: str = "") -> SuperMetroidState:
            self.frame += 1
            if action[9]:  # X button
                fired_x.append(self.frame)
            if self.frame >= 15:
                wram[ADDR_BOSS_BITS + 1] = 0x01  # Kraid defeated
            return self.state

    sess = FakeSession()
    ca.play_boss_live(sess, ROOM_KRAID, max_frames=30)
    assert ca.is_boss_defeated(sess.env, ROOM_KRAID) is True
    # Must NOT burn the only Missile on Kraid's closed eye when ammo_dmg (400) == hp (400)!
    assert fired_x == []


def test_ridley_death_grab_accepts_0xbab7_and_exits_on_boss_bit(monkeypatch: pytest.MonkeyPatch) -> None:
    from super_metroid.combat import ridley as ri_mod
    from super_metroid.maprando import combat_adapter as ca

    wram = bytearray(0x20000)
    seen_reasons: list[str] = []

    class FakeEnv:
        def __init__(self) -> None:
            self.data = SimpleNamespace(memory=SimpleNamespace(blocks={0x7E0000: wram}))

        def get_ram(self) -> bytearray:
            return wram

    class FakeSession:
        def __init__(self) -> None:
            self.env = FakeEnv()
            self.frame = 0
            self.state = SuperMetroidState(
                **{
                    **_make_sm_state(room_id=ROOM_RIDLEY, samus_x=100, samus_y=411, health=150).__dict__,
                    "enemy0_hp": 0,
                }
            )

        def step(self, action: Any, reason: str = "") -> SuperMetroidState:
            self.frame += 1
            seen_reasons.append(reason)
            if self.frame == 3:
                wram[ADDR_BOSS_BITS + 2] = 0x01  # Ridley boss bit set
            return self.state

    def fake_obs(_env: Any) -> Any:
        # Frame 0: 0xBAB7 dive-to-grab at rx=160 -> Samus walks RIGHT under Ridley
        # Frame 1+: 0xC588 death animation -> Samus waits neutrally
        ai = 0xBAB7 if sess.frame == 0 else 0xC588
        return SimpleNamespace(ai=ai, rx=160, ry=250, hp=0)

    monkeypatch.setattr(ri_mod, "observe_ridley", fake_obs)
    sess = FakeSession()
    ca._play_ridley_death_grab(sess, max_frames=10)
    assert ca.is_boss_defeated(sess.env, ROOM_RIDLEY) is True
    assert seen_reasons[0] == "ridley_death_under"
    assert seen_reasons[1] == "ridley_death_wait"


def test_play_boss_live_draygon_without_grapple_uses_draygon_gun(monkeypatch: pytest.MonkeyPatch) -> None:
    from super_metroid.maprando import combat_adapter as ca

    wram = bytearray(0x20000)
    called: list[str] = []

    def fake_gun(session: Any, *, max_frames: int = 7200) -> SuperMetroidState:
        called.append("draygon_gun")
        wram[ADDR_BOSS_BITS + 4] = 0x01
        return session.state

    monkeypatch.setattr(ca, "_play_draygon_gun_fight", fake_gun)

    class FakeEnv:
        def __init__(self) -> None:
            self.data = SimpleNamespace(memory=SimpleNamespace(blocks={0x7E0000: wram}))

        def get_ram(self) -> bytearray:
            return wram

    class FakeSession:
        def __init__(self) -> None:
            self.env = FakeEnv()
            self.frame = 0
            self.state = _make_sm_state(room_id=ROOM_DRAYGON, items=ITEM_GRAVITY, beams=BEAM_CHARGE, health=399)

    ca.play_boss_live(FakeSession(), ROOM_DRAYGON)
    assert called == ["draygon_gun"]


def test_phantoon_offline_fast_path_wins_and_restores_on_miss(monkeypatch: pytest.MonkeyPatch) -> None:
    from super_metroid.combat import phantoon as ph_mod
    from super_metroid.maprando import combat_adapter as ca

    wram = bytearray(0x20000)
    calls: list[str] = []

    class FakeEm:
        def __init__(self) -> None:
            self.restored = 0

        def get_state(self) -> bytes:
            return bytes(wram[ADDR_BOSS_BITS : ADDR_BOSS_BITS + 8])

        def set_state(self, snap: bytes) -> None:
            self.restored += 1
            wram[ADDR_BOSS_BITS : ADDR_BOSS_BITS + 8] = snap

    class FakeEnv:
        def __init__(self) -> None:
            self.em = FakeEm()
            self.data = SimpleNamespace(memory=SimpleNamespace(blocks={0x7E0000: wram}))

        def get_ram(self) -> bytearray:
            return wram

    class FakeSession:
        def __init__(self) -> None:
            self.env = FakeEnv()
            self.frame = 10
            self.frames = [0] * 10
            self.state = _make_sm_state(room_id=ROOM_PHANTOON, health=299, beams=BEAM_CHARGE, missiles=10)

        def step(self, action: Any, reason: str = "") -> SuperMetroidState:
            self.frame += 1
            self.frames.append(1)
            return self.state

        def sync_state(self) -> None:
            pass

    # 1. Fast path succeeds -> never invokes slow play_phantoon_search_fight!
    def clean_win(session: Any) -> Any:
        calls.append("clean_win")
        session.step((), "ph")
        wram[ADDR_BOSS_BITS + 3] = 0x01
        return SimpleNamespace(outcome="phantoon_defeated")

    monkeypatch.setattr(ph_mod, "play_phantoon_clean_fight", clean_win)
    monkeypatch.setattr(
        ph_mod,
        "play_phantoon_search_fight",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("search should not run when clean fast path wins")),
    )
    sess1 = FakeSession()
    assert ca._dispatch_specialized(sess1, ROOM_PHANTOON, "phantoon_search", None) is True
    assert calls == ["clean_win"]
    assert sess1.env.em.restored == 0

    # 2. Fast path misses -> restores snapshot + frame count and falls back to play_phantoon_search_fight!
    wram[:] = b"\x00" * len(wram)
    calls.clear()

    def clean_fail(session: Any) -> Any:
        calls.append("clean_fail")
        session.step((), "ph")
        raise RuntimeError("clean missed")

    def search_win(session: Any, *, rom_path: str | None = None) -> tuple[Any, Any]:
        calls.append("search_win")
        wram[ADDR_BOSS_BITS + 3] = 0x01
        return SimpleNamespace(outcome="phantoon_defeated"), None

    monkeypatch.setattr(ph_mod, "play_phantoon_clean_fight", clean_fail)
    monkeypatch.setattr(ph_mod, "play_phantoon_search_fight", search_win)
    sess2 = FakeSession()
    assert ca._dispatch_specialized(sess2, ROOM_PHANTOON, "phantoon_search", None) is True
    assert calls == ["clean_fail", "search_win"]
    assert sess2.env.em.restored == 1
    assert sess2.frame == 10
    assert len(sess2.frames) == 10


def test_draygon_belly_aim_respects_head_shield_and_goop() -> None:
    from super_metroid.maprando import combat_adapter as ca

    # Horizontal shot at belly center (dy+12) hits cleanly when facing Draygon
    assert ca._draygon_belly_aim(300, 380, 1, 410, 360, "goop_r", []) == "H"
    # Goop directly on the horizontal ray blocks ammo when ignore_goops=False, passes when ignore_goops=True
    assert ca._draygon_belly_aim(300, 380, 1, 410, 360, "goop_r", [(360, 368)], ignore_goops=False) is None
    assert ca._draygon_belly_aim(300, 380, 1, 410, 360, "goop_r", [(360, 368)], ignore_goops=True) == "H"
    # Facing away from Draygon returns None
    assert ca._draygon_belly_aim(300, 380, -1, 410, 360, "goop_r", []) is None
    # UP shot hits directly overhead swoop when allow_up=True
    assert ca._draygon_belly_aim(256, 443, 1, 256, 220, "swoop_rl_desc", [], allow_up=True) == "UP"


def test_ridley_fast_floor_choice_matches_reactive_fighter_exact() -> None:
    from super_metroid.combat import ridley as ri_mod
    from super_metroid.maprando import combat_adapter as ca

    plan = ri_mod.AutopilotPlan("ar136", opener_supers=8, intro_x=136)
    f_ref = ri_mod.ReactiveFighter(plan)
    f_fast = ri_mod.ReactiveFighter(plan)
    objs = [
        (140.0, 340.0, -2, 3, 18.0, 24.0),
        (165.0, 392.0, -3, 1, 14.0, 14.0),
        (110.0, 395.0, 2, 0, 8.0, 8.0),
    ]
    for sx, facing in ((100, 8), (136, 4), (178, 8)):
        st = _make_sm_state(room_id=ROOM_RIDLEY, samus_x=sx, samus_y=411, facing=facing)
        ref_out = f_ref.floor_choice(objs, st, 150)
        fast_out = ca._ridley_fast_floor_choice(f_fast, objs, st, 150)
        assert fast_out[0] == ref_out[0]
        assert fast_out[1] == pytest.approx(ref_out[1])


def test_mb2_live_action_avoids_bomb_columns_and_respects_no_wave_pose() -> None:
    from super_metroid.maprando import combat_adapter as ca

    # Bomb at x=212 -> safe_x stays >= 220 (picks 234), moves RIGHT away from bomb & MB2 head.
    st_floor = _make_sm_state(
        room_id=ROOM_MOTHER_BRAIN,
        items=ITEM_VARIA | ITEM_SPACE_JUMP,
        beams=BEAM_CHARGE | BEAM_PLASMA | BEAM_WAVE,
        samus_x=224,
        samus_y=195,
        facing=4,
    )
    btns, _, reason, _ = ca._choose_mb2_live_action(
        st_floor, [(0xCB59, 212, 180)], (110, 120), 60, False, has_sj=True, has_wave=True,
    )
    assert reason in ("turn_jump", "runup", "dodge_high", "pos_r")
    assert "RIGHT" in btns

    # Pressed against the right arena wall (x=235, pose=137) under a bomb -> NEVER stalls running RIGHT!
    st_wall = SuperMetroidState(
        **{
            **_make_sm_state(
                room_id=ROOM_MOTHER_BRAIN,
                items=ITEM_VARIA | ITEM_SPACE_JUMP,
                beams=BEAM_CHARGE | BEAM_ICE | BEAM_SPAZER,
                samus_x=235,
                samus_y=195,
                facing=8,
                movement_type=21,
            ).__dict__,
            "pose": 137,
        }
    )
    btns_w, _, reason_w, _ = ca._choose_mb2_live_action(
        st_wall, [(0x966C, 225, 208)], (110, 120), 60, False, has_sj=True, has_wave=False,
    )
    assert "RIGHT" not in btns_w
    assert reason_w in ("turn_jump", "dodge_high")

    # Without Wave Beam, charged shot at pose=1 (standing) aims R first when aligned instead of firing un-angled
    st_nowave = _make_sm_state(
        room_id=ROOM_MOTHER_BRAIN,
        items=ITEM_VARIA | ITEM_SPACE_JUMP,
        beams=BEAM_CHARGE | BEAM_ICE | BEAM_SPAZER,
        samus_x=220,
        samus_y=195,
        facing=4,
    )
    btns_nw, _, reason_nw, hold_nw = ca._choose_mb2_live_action(
        st_nowave, [], (110, 73), 60, False, has_sj=True, has_wave=False,
    )
    assert reason_nw == "aim_r"
    assert btns_nw == ("R", "X")
    assert hold_nw == 1


def test_mother_brain_offline_fast_path_wins_and_restores_on_miss(monkeypatch: pytest.MonkeyPatch) -> None:
    from super_metroid.maprando import combat_adapter as ca

    wram = bytearray(0x20000)
    calls: list[bool] = []
    byte_idx, bit_idx = divmod(EVENT_MOTHER_BRAIN_DEFEATED, 8)

    class FakeEm:
        def __init__(self) -> None:
            self.restored = 0

        def get_state(self) -> bytes:
            return bytes(wram[ADDR_EVENT_FLAGS : ADDR_EVENT_FLAGS + 8])

        def set_state(self, snap: bytes) -> None:
            self.restored += 1
            wram[ADDR_EVENT_FLAGS : ADDR_EVENT_FLAGS + 8] = snap

    class FakeEnv:
        def __init__(self) -> None:
            self.em = FakeEm()
            self.data = SimpleNamespace(memory=SimpleNamespace(blocks={0x7E0000: wram}))

        def get_ram(self) -> bytearray:
            return wram

    class FakeSession:
        def __init__(self) -> None:
            self.env = FakeEnv()
            self.frame = 12
            self.frames = [0] * 12
            self.state = _make_sm_state(
                room_id=ROOM_MOTHER_BRAIN,
                items=ITEM_VARIA | ITEM_MORPH | ITEM_BOMBS | ITEM_HI_JUMP | ITEM_SPACE_JUMP,
                beams=BEAM_CHARGE | BEAM_ICE | BEAM_WAVE | BEAM_PLASMA,
                health=799,
                missiles=60,
                supers=25,
            )

        def step(self, action: Any, reason: str = "") -> SuperMetroidState:
            self.frame += 1
            self.frames.append(1)
            return self.state

        def sync_state(self) -> None:
            pass

    # 1. Live fast path succeeds -> offline fallback never runs, no restore.
    def fake_mb_live_win(session: Any, *, max_frames: int = 24_000, live_mode: bool = False) -> SuperMetroidState:
        calls.append(live_mode)
        assert live_mode is True
        session.step((), "mb_live")
        wram[ADDR_EVENT_FLAGS + byte_idx] = 1 << bit_idx
        return session.state

    monkeypatch.setattr(ca, "play_mother_brain_maprando", fake_mb_live_win)
    sess1 = FakeSession()
    ca.play_boss_adaptive(sess1, ROOM_MOTHER_BRAIN)
    assert calls == [True]
    assert sess1.env.em.restored == 0
    assert sess1.frame == 13

    # 2. Live fast path misses -> restores snapshot/frame and falls back to offline (live_mode=False).
    wram[:] = b"\x00" * len(wram)
    calls.clear()

    def fake_mb_live_miss_then_offline(
        session: Any, *, max_frames: int = 24_000, live_mode: bool = False
    ) -> SuperMetroidState:
        calls.append(live_mode)
        session.step((), "mb_attempt")
        if live_mode:
            raise RuntimeError("live zeb1 miss")
        wram[ADDR_EVENT_FLAGS + byte_idx] = 1 << bit_idx
        return session.state

    monkeypatch.setattr(ca, "play_mother_brain_maprando", fake_mb_live_miss_then_offline)
    sess2 = FakeSession()
    ca.play_boss_adaptive(sess2, ROOM_MOTHER_BRAIN)
    assert calls == [True, False]
    assert sess2.env.em.restored == 1
    assert sess2.frame == 13
    assert len(sess2.frames) == 13








def test_spore_spawn_fight_is_bounded_by_real_frames(monkeypatch) -> None:
    """A seat routine that never seats Samus must not multiply the frame cap."""
    from types import SimpleNamespace

    from super_metroid.combat import spore_spawn

    state = SimpleNamespace(
        room_id=spore_spawn.ROOM_SPORE_SPAWN,
        missiles=5,
        enemy0_hp=960,
        enemy0_x=0,
        enemy0_spritemap=0,
    )
    session = SimpleNamespace(state=state, frame=0)

    def slow_seat(sess, strategy) -> None:
        sess.frame += 500

    monkeypatch.setattr(spore_spawn, "_go_to_seat", slow_seat)
    monkeypatch.setattr(spore_spawn, "_keep_seat", slow_seat)
    monkeypatch.setattr(spore_spawn, "seated", lambda *a: False)
    monkeypatch.setattr(spore_spawn, "on_left_ledge", lambda *a: False)
    monkeypatch.setattr(spore_spawn, "mouth_open", lambda *a: False)
    monkeypatch.setattr(spore_spawn, "ensure_weapon", lambda *a: None)
    monkeypatch.setattr(spore_spawn, "_dead", lambda *a: False)

    ev = spore_spawn.play_spore_spawn_fight(
        session, strategy=spore_spawn.SporeSpawnStrategy(max_fight_frames=2_000)
    )

    assert ev.outcome == "timeout"
    assert ev.action_frames <= 3_000


def test_room_clear_step_action_guards_door_edges_and_metroid_shafts() -> None:
    from super_metroid.maprando.combat_adapter import (
        ROOM_METROID_2,
        ROOM_PIT,
        _room_clear_step_action,
    )

    # Near left door edge (sx=41) with enemy at x=104 (dist=63 < standoff=64): MUST NOT back left out door!
    zeela = Enemy(slot=0, enemy_id=0xF653, x=104, y=128, hp=20, freeze_timer=0, x_radius=12, y_radius=12)
    st_pit = _make_sm_state(
        room_id=ROOM_PIT,
        items=ITEM_SPACE_JUMP,
        beams=BEAM_CHARGE,
        samus_x=41,
        samus_y=135,
        facing=8,
        supers=15,
        selected_item=WEAPON_BEAM,
    )
    btns, reason = _room_clear_step_action(
        st_pit, room_id=ROOM_PIT, enemies=(zeela,), frame_index=0, jump_held=False, room_w_px=768,
    )
    assert reason == "room_clear_fight"
    assert "LEFT" not in btns
    assert "X" in btns  # uses Beam on 20 HP enemy instead of wasting Supers

    # Near right door edge (sx=216 in 256px Metroid 2 shaft) with Metroid below -> steer toward shaft center (LEFT), never RIGHT out door!
    met_below = Enemy(slot=0, enemy_id=0xDD7F, x=152, y=277, hp=500, freeze_timer=0, x_radius=16, y_radius=16)
    st_m2 = _make_sm_state(
        room_id=ROOM_METROID_2,
        items=ITEM_SPACE_JUMP,
        beams=BEAM_ICE,
        samus_x=216,
        samus_y=139,
        facing=4,
        supers=10,
        selected_item=WEAPON_BEAM,
    )
    btns_m2, reason_m2 = _room_clear_step_action(
        st_m2, room_id=ROOM_METROID_2, enemies=(met_below,), frame_index=0, jump_held=False, room_w_px=256,
    )
    assert reason_m2 == "room_clear_shaft"
    assert "LEFT" in btns_m2
    assert "RIGHT" not in btns_m2

    # Frozen Metroid with Super already in flight -> waits instead of dumping redundant Supers
    met_frozen = Enemy(slot=0, enemy_id=0xDD7F, x=180, y=139, hp=500, freeze_timer=120, x_radius=16, y_radius=16)
    st_m2_s = _make_sm_state(
        room_id=ROOM_METROID_2,
        beams=BEAM_ICE,
        samus_x=110,
        samus_y=151,
        facing=8,
        supers=10,
        selected_item=WEAPON_SUPERS,
    )
    btns_w, reason_w = _room_clear_step_action(
        st_m2_s,
        room_id=ROOM_METROID_2,
        enemies=(met_frozen,),
        frame_index=0,
        jump_held=False,
        room_w_px=256,
        ammo_in_flight=True,
    )
    assert reason_w == "room_clear_wait_flight"
    assert "X" not in btns_w


def test_play_boss_live_dispatches_all_minibosses_without_set_state(monkeypatch: pytest.MonkeyPatch) -> None:
    from super_metroid.combat import botwoon, crocomire, golden_torizo, spore_spawn
    from super_metroid.maprando import combat_adapter as ca

    calls: list[str] = []

    def _make_sess(room_id: int, **kw: Any) -> Any:
        wram = bytearray(0x20000)

        class FakeEnv:
            def __init__(self) -> None:
                self.data = SimpleNamespace(memory=SimpleNamespace(blocks={0x7E0000: wram}))
                self.em = SimpleNamespace(
                    set_state=lambda *a, **k: (_ for _ in ()).throw(AssertionError("set_state forbidden in live mode"))
                )

            def get_ram(self) -> bytearray:
                return wram

        class FakeSession:
            def __init__(self) -> None:
                self.env = FakeEnv()
                self.frame = 0
                self.state = _make_sm_state(room_id=room_id, **kw)

            def step(self, action: Any, reason: str = "") -> SuperMetroidState:
                self.frame += 1
                return self.state

        return FakeSession()

    def fake_bt(s: Any, *, max_frames: int = 7200) -> SuperMetroidState:
        calls.append("bomb_torizo")
        s.env.get_ram()[ADDR_BOSS_BITS + 0] = 0x04
        return s.state

    def fake_ss(s: Any) -> Any:
        calls.append("spore_spawn")
        s.env.get_ram()[ADDR_BOSS_BITS + 1] = 0x02
        return SimpleNamespace(boss_bit_frame=10)

    def fake_bw(s: Any) -> Any:
        calls.append("botwoon")
        s.env.get_ram()[ADDR_BOSS_BITS + 4] = 0x02
        return SimpleNamespace(outcome="botwoon_cleared")

    def fake_cr(s: Any) -> Any:
        calls.append("crocomire")
        s.env.get_ram()[ADDR_BOSS_BITS + 2] = 0x02
        return SimpleNamespace(boss_bit_set=True)

    def fake_gt_drop(s: Any) -> None:
        calls.append("gt_drop")

    def fake_gt(s: Any, **kw: Any) -> SuperMetroidState:
        assert kw.get("_probe") is False
        assert kw.get("exit_room") is False
        calls.append("golden_torizo")
        s.env.get_ram()[ADDR_BOSS_BITS + 2] = 0x04
        return s.state

    monkeypatch.setattr(ca, "play_bomb_torizo_maprando", fake_bt)
    monkeypatch.setattr(spore_spawn, "play_spore_spawn_fight", fake_ss)
    monkeypatch.setattr(botwoon, "play_botwoon_clean_fight", fake_bw)
    monkeypatch.setattr(crocomire, "play_crocomire_fight", fake_cr)
    monkeypatch.setattr(ca, "_drop_into_golden_torizo_pit", fake_gt_drop)
    monkeypatch.setattr(golden_torizo, "play_golden_torizo_clean_room", fake_gt)

    ca.play_boss_live(_make_sess(ROOM_BOMB_TORIZO, health=99), ROOM_BOMB_TORIZO)
    ca.play_boss_live(_make_sess(ROOM_SPORE_SPAWN, items=ITEM_MORPH, health=99), ROOM_SPORE_SPAWN)
    ca.play_boss_live(_make_sess(ROOM_BOTWOON, items=ITEM_GRAVITY, health=299), ROOM_BOTWOON)
    ca.play_boss_live(_make_sess(ROOM_CROCOMIRE, items=ITEM_VARIA, health=399), ROOM_CROCOMIRE)
    ca.play_boss_live(
        _make_sess(ROOM_GOLDEN_TORIZO, items=ITEM_VARIA, beams=BEAM_CHARGE | BEAM_PLASMA, health=799),
        ROOM_GOLDEN_TORIZO,
    )
    assert calls == ["bomb_torizo", "spore_spawn", "botwoon", "crocomire", "gt_drop", "golden_torizo"]


def test_ridley_fast_beam_dispatch_skips_slow_search_on_fastcore(monkeypatch: pytest.MonkeyPatch) -> None:
    from super_metroid.combat import ridley as ri_mod
    from super_metroid.maprando import combat_adapter as ca

    wram = bytearray(0x20000)
    calls: list[str] = []

    class FakeEm:
        def get_state(self) -> bytes:
            return bytes(wram[ADDR_BOSS_BITS : ADDR_BOSS_BITS + 8])

        def set_state(self, snap: bytes) -> None:
            wram[ADDR_BOSS_BITS : ADDR_BOSS_BITS + 8] = snap

    class FakeFastEnv:
        def __init__(self) -> None:
            self.wram = wram
            self.em = FakeEm()
            self.data = SimpleNamespace(memory=SimpleNamespace(blocks={0x7E0000: wram}))

        def get_ram(self) -> bytearray:
            return wram

    class FakeSession:
        def __init__(self) -> None:
            self.env = FakeFastEnv()
            self.frame = 0
            self.state = _make_sm_state(
                room_id=ROOM_RIDLEY,
                items=ITEM_VARIA,
                beams=BEAM_CHARGE | BEAM_SPAZER,
                health=499,
                samus_x=220,
                samus_y=411,
            )

        def sync_state(self) -> None:
            pass

    def fake_fast_beam(session: Any) -> SuperMetroidState:
        calls.append("fast_beam")
        raise TimeoutError("simulated fast-beam budget miss")

    def fake_live(session: Any) -> SuperMetroidState:
        calls.append("ridley_live")
        wram[ADDR_BOSS_BITS + 2] = 0x01
        return session.state

    monkeypatch.setattr(ca, "_play_ridley_fast_beam", fake_fast_beam)
    monkeypatch.setattr(ca, "_play_ridley_live_fight", fake_live)
    # Keep real module name on play_ridley_search to exercise the fastcore path without invoking slow search
    assert ri_mod.play_ridley_search.__module__ == "super_metroid.combat.ridley"

    sess = FakeSession()
    assert ca._dispatch_specialized(sess, ROOM_RIDLEY, "ridley_search", None) is True
    assert calls == ["fast_beam", "ridley_live"]


def test_crocomire_mouth_open_helper() -> None:
    from super_metroid.combat.crocomire import _croc_mouth_open

    st_open1 = SuperMetroidState(**{**_make_sm_state(room_id=ROOM_CROCOMIRE).__dict__, "enemy0_spritemap": 0xC5AE})
    st_open2 = SuperMetroidState(**{**_make_sm_state(room_id=ROOM_CROCOMIRE).__dict__, "enemy0_spritemap": 0xC5E8})
    st_closed = SuperMetroidState(**{**_make_sm_state(room_id=ROOM_CROCOMIRE).__dict__, "enemy0_spritemap": 0xC500})
    assert _croc_mouth_open(None, st_open1) is True
    assert _croc_mouth_open(None, st_open2) is True
    assert _croc_mouth_open(None, st_closed) is False


def test_kraid_seed17_space_charge_99e_readiness() -> None:
    # Seed 17 Sphere 4 exact loadout: Morph+Bombs+SpaceJump+Charge+5M, E=99 -> ready via kraid_space_charge.
    seed17 = FakeInventory(
        items=ITEM_MORPH | ITEM_BOMBS | ITEM_SPACE_JUMP,
        collected_beams=BEAM_CHARGE,
        energy=99,
        missiles=5,
    )
    r = boss_readiness(ROOM_KRAID, seed17)
    assert r.ready is True
    assert r.strategy == "kraid_space_charge"
    assert r.min_energy == 99
    assert r.min_ammo_eq == 500

    # Without Space Jump at E=99 + 5M -> blocked.
    no_sj = FakeInventory(items=ITEM_MORPH | ITEM_BOMBS, collected_beams=BEAM_CHARGE, energy=99, missiles=5)
    assert boss_readiness(ROOM_KRAID, no_sj).ready is False

    # With Space Jump + Charge at E=99 and 0 Missiles -> blocked (requires >=500 ammo_eq).
    zero_m = FakeInventory(items=ITEM_MORPH | ITEM_BOMBS | ITEM_SPACE_JUMP, collected_beams=BEAM_CHARGE, energy=99)
    assert boss_readiness(ROOM_KRAID, zero_m).ready is False


def test_phantoon_no_charge_missile_floor_and_super_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    from super_metroid.combat import phantoon as ph_mod
    from super_metroid.maprando import combat_adapter as ca

    # Seed 7 repro: 10M+5S without Charge (2500 AmmoEq, but only 10 Missiles -> 0/3 on ROM) must be blocked.
    r_10m5s = boss_readiness(ROOM_PHANTOON, FakeInventory(energy=179, missiles=10, supers=5))
    assert r_10m5s.ready is False
    assert r_10m5s.strategy == "blocked"

    # 15M+5S without Charge is still below the >=20 Missile floor.
    assert boss_readiness(ROOM_PHANTOON, FakeInventory(energy=179, missiles=15, supers=5)).ready is False

    # 20M+5S without Charge meets missiles>=20 & ammo_eq>=2500 (3/3 on ROM).
    r_20m5s = boss_readiness(ROOM_PHANTOON, FakeInventory(energy=199, missiles=20, supers=5))
    assert r_20m5s.ready is True
    assert r_20m5s.strategy == "generic_variable"

    # choose_generic_weapon: with 0 Missiles and no Charge, must allow Supers on Phantoon instead of 0-dmg beam.
    assert choose_generic_weapon(FakeInventory(missiles=0, supers=5), ROOM_PHANTOON, target_hp=1800) == WEAPON_SUPERS
    # With Charge available and 0 Missiles, still prefer Beam over raging Phantoon above 600 HP.
    assert (
        choose_generic_weapon(
            FakeInventory(collected_beams=BEAM_CHARGE, missiles=0, supers=5), ROOM_PHANTOON, target_hp=1800
        )
        == WEAPON_BEAM
    )

    # play_boss_adaptive routes 20M+5S no-Charge to play_phantoon_clean_fight before generic fallback.
    wram = bytearray(0x20000)
    called: list[str] = []

    def fake_ph_clean(session: Any) -> Any:
        called.append("phantoon_clean")
        wram[ADDR_BOSS_BITS + 3] = 0x01
        return SimpleNamespace(outcome="phantoon_defeated")

    monkeypatch.setattr(ph_mod, "play_phantoon_clean_fight", fake_ph_clean)

    class FakeEnv:
        def __init__(self) -> None:
            self.data = SimpleNamespace(memory=SimpleNamespace(blocks={0x7E0000: wram}))

        def get_ram(self) -> bytearray:
            return wram

    class FakeSession:
        def __init__(self) -> None:
            self.env = FakeEnv()
            self.frame = 0
            self.state = _make_sm_state(room_id=ROOM_PHANTOON, health=199, missiles=20, supers=5)

    ca.play_boss_adaptive(FakeSession(), ROOM_PHANTOON)
    assert called == ["phantoon_clean"]


def test_ship_board_buttons_waits_grounded_uncrouched_and_standing_still() -> None:
    from super_metroid.maprando.combat_adapter import (
        ROOM_LANDING_SITE,
        SHIP_POS_PX,
        _ship_board_buttons,
    )

    ship_x, ship_y = SHIP_POS_PX
    base = _make_sm_state(room_id=ROOM_LANDING_SITE, samus_x=ship_x, samus_y=ship_y)

    # Airborne over hatch -> wait grounded, never press DOWN.
    st_air = SuperMetroidState(**{**base.__dict__, "vertical_direction": 2, "pose": 0x81})
    assert _ship_board_buttons(st_air, down_held=False) == ()

    # Grounded at ship_x but still running (Seed 5 step 314 bug: mtype=1 or velocity_x!=0) -> wait still!
    st_run = SuperMetroidState(**{**base.__dict__, "movement_type": 1, "samus_x": ship_x + 2})
    assert _ship_board_buttons(st_run, down_held=False) == ()
    st_vel = SuperMetroidState(**{**base.__dict__, "movement_type": 0, "velocity_x": 1})
    assert _ship_board_buttons(st_vel, down_held=False) == ()

    # Crouched (pose=0x28, mtype=5) or Spring Ball morphed (pose=0x7A, mtype=17) -> tap UP (rising edge).
    st_crouch = SuperMetroidState(**{**base.__dict__, "pose": 0x28, "movement_type": 5})
    assert _ship_board_buttons(st_crouch, down_held=False, up_held=False) == ("UP",)
    assert _ship_board_buttons(st_crouch, down_held=False, up_held=True) == ()

    st_spring = SuperMetroidState(**{**base.__dict__, "pose": 0x7A, "movement_type": 17})
    assert _ship_board_buttons(st_spring, down_held=False, up_held=False) == ("UP",)
    assert _ship_board_buttons(st_spring, down_held=False, up_held=True) == ()

    # Grounded, standing still (mtype=0, velocity_x=0), aligned within +-2 -> tap DOWN to board.
    st_still = SuperMetroidState(**{**base.__dict__, "movement_type": 0, "velocity_x": 0, "pose": 1})
    assert _ship_board_buttons(st_still, down_held=False) == ("DOWN",)
    assert _ship_board_buttons(st_still, down_held=True) == ()


def test_mother_brain_charge_wave_plasma_no_ice_not_mistaken_for_hyper_beam() -> None:
    """Seed 17 regression: Charge+Wave+Plasma without Ice has equipped_beams==0x1009 before Hyper Beam."""
    from super_metroid.maprando import combat_adapter as ca

    wram = bytearray(0x20000)

    class FakeEnv:
        def __init__(self) -> None:
            self.data = SimpleNamespace(memory=SimpleNamespace(blocks={0x7E0000: wram}))

        def get_ram(self) -> bytearray:
            return wram

    env = FakeEnv()
    assert (BEAM_CHARGE | BEAM_WAVE | BEAM_PLASMA) == ca._HYPER_BEAM_EQUIPPED
    # WRAM $7E:0A76 == 0 -> Hyper Beam is NOT active even when equipped_beams == 0x1009.
    assert ca._is_hyper_beam_active(env) is False
    # WRAM $7E:0A76 == 0x8000 -> Hyper Beam IS active.
    wram[ca._ADDR_HYPER_BEAM : ca._ADDR_HYPER_BEAM + 2] = (0x8000).to_bytes(2, "little")
    assert ca._is_hyper_beam_active(env) is True
    assert ca._is_hyper_beam_active(None) is False


# ---------------------------------------------------------------------------
# Real-ROM boss & kill-room integration tests (-m rom)
# ---------------------------------------------------------------------------


def _require_maprando_gym() -> Any:
    from super_metroid.maprando import gym as gym_mod

    if not gym_mod.DEFAULT_ROM.is_file() or not gym_mod.DEFAULT_TEMPLATE_TAPE.is_file():
        pytest.skip("Map Rando Seed 5 ROM or template tape not present")
    return gym_mod


@pytest.mark.rom
@pytest.mark.parametrize(
    ("boss_id", "node_id", "loadout", "max_de"),
    [
        ("bomb_torizo", 1, "minimal", 50),
        ("spore_spawn", 2, "minimal", 80),
        ("kraid", 2, "normal", 0),
        ("botwoon", 1, "weak", 100),
        ("crocomire", 2, "weak", 80),
        ("golden_torizo", 1, "strong", 200),
        ("draygon", 2, "normal", 250),
    ],
)
def test_rom_bosses_live_clear(boss_id: str, node_id: int, loadout: str, max_de: int) -> None:
    from super_metroid.maprando import combat_adapter as ca

    gym_mod = _require_maprando_gym()
    g = gym_mod.RoomGym(gym_mod.DEFAULT_ROM)
    try:
        doors = gym_mod.boss_door_ptrs(g.rom_bytes, g.logic, g.templates, [boss_id], all_doors=True)
        rid, dptr = next((r, p) for b, r, n, p in doors if b == boss_id and n == node_id)
        g.warp_boss(dptr, rid, gym_mod.BOSS_LOADOUTS[loadout], rng_wait_frames=0)
        ses = g.session()
        hp0 = int(ses.state.health) + int(ses.state.reserve_health)
        ca.play_boss_live(ses, rid, max_frames=12_000)
        st1 = ses.sync_state()
        assert ca.is_boss_defeated(g.env, rid) is True
        assert ca._is_samus_dead(st1) is False
        assert hp0 - (int(st1.health) + int(st1.reserve_health)) <= max_de
    finally:
        g.env.close()


@pytest.mark.rom
def test_rom_ridley_fast_beam_and_west_door_live() -> None:
    from super_metroid.maprando import combat_adapter as ca

    gym_mod = _require_maprando_gym()
    g = gym_mod.RoomGym(gym_mod.DEFAULT_ROM)
    try:
        doors = gym_mod.boss_door_ptrs(g.rom_bytes, g.logic, g.templates, ["ridley"], all_doors=True)
        rid, ptr_n2 = next((r, p) for b, r, n, p in doors if b == "ridley" and n == 2)
        _, ptr_n1 = next((r, p) for b, r, n, p in doors if b == "ridley" and n == 1)

        # Offline fast-beam on strong n2 clears cleanly with low damage
        g.warp_boss(ptr_n2, rid, gym_mod.BOSS_LOADOUTS["strong"], rng_wait_frames=0)
        ses_off = g.session()
        ca.play_boss_adaptive(ses_off, rid, max_frames=12_000)
        st_off = ses_off.sync_state()
        assert ca.is_boss_defeated(g.env, rid) is True
        assert ca._is_samus_dead(st_off) is False

        # Restore-free live Ridley from alternate west door (n1) clears cleanly
        g.warp_boss(ptr_n1, rid, gym_mod.BOSS_LOADOUTS["strong"], rng_wait_frames=0)
        ses_live = g.session()
        ca.play_boss_live(ses_live, rid, max_frames=12_000)
        st_live = ses_live.sync_state()
        assert ca.is_boss_defeated(g.env, rid) is True
        assert ca._is_samus_dead(st_live) is False
    finally:
        g.env.close()


@pytest.mark.rom
def test_rom_mother_brain_strong_live_exits_room() -> None:
    from super_metroid.maprando import combat_adapter as ca

    gym_mod = _require_maprando_gym()
    g = gym_mod.RoomGym(gym_mod.DEFAULT_ROM)
    try:
        doors = gym_mod.boss_door_ptrs(g.rom_bytes, g.logic, g.templates, ["mother_brain"], all_doors=False)
        rid, dptr = doors[0][1], doors[0][3]
        g.warp_boss(dptr, rid, gym_mod.BOSS_LOADOUTS["strong"], rng_wait_frames=0)
        ses = g.session()
        ca.play_boss_live(ses, rid, max_frames=24_000)
        st1 = ses.sync_state()
        assert ca.is_boss_defeated(g.env, rid) is True
        assert ca._is_samus_dead(st1) is False
        assert int(st1.room_id) != rid
    finally:
        g.env.close()


@pytest.mark.rom
@pytest.mark.parametrize(
    ("room_id", "door_idx", "loadout"),
    [
        (0x975C, 0, "normal"),  # Pit Room
        (0xA521, 0, "normal"),  # Baby Kraid Room
        (0xB62B, 0, "normal"),  # Metal Pirates (Super Missile timing)
        (0xDB31, 0, "normal"),  # Metroid Room 2 (shaft + freeze + Super)
    ],
)
def test_rom_mandatory_kill_rooms_clear(room_id: int, door_idx: int, loadout: str) -> None:
    import numpy as np
    from super_metroid import ram
    from super_metroid.maprando import combat_adapter as ca
    from super_metroid.maprando.skill_index import apply_mock_loadout

    gym_mod = _require_maprando_gym()
    g = gym_mod.RoomGym(gym_mod.DEFAULT_ROM)
    try:
        dptrs = [
            d
            for d in g.door_ptrs()
            if (g.rom_bytes[0x10000 + (d & 0xFFFF)] | (g.rom_bytes[0x10000 + (d & 0xFFFF) + 1] << 8)) == room_id
        ]
        dptr = dptrs[door_idx]
        env = g.env
        env.em.set_state(g.templates[gym_mod.door_group(g.rom_bytes, dptr)])
        apply_mock_loadout(env, gym_mod.BOSS_LOADOUTS[loadout])
        for area in range(8):
            ram.write_wram_u8(env, ram.ADDR_BOSS_BITS + area, 0xFF)
        for off in range(32):
            ram.write_wram_u8(env, ram.ADDR_DOOR_BITS + off, 0xFF)
        for off in range(8):
            ram.write_wram_u8(env, ram.ADDR_EVENT_FLAGS + off, 0)
        ram.write_wram_u8(env, ram.ADDR_EVENT_FLAGS + 1, 0x0C)
        ram.write_wram_u16(env, ram.ADDR_DOOR_DEF_PTR, dptr)
        idle = np.zeros(12, dtype=np.uint8)
        for frame in range(900):
            env.step(idle)
            if (
                frame > 20
                and ram.read_wram_u16(env, ram.ADDR_GAME_STATE) == 8
                and ram.read_wram_u16(env, ram.ADDR_DOOR_TRANSITION) == 0
            ):
                for _ in range(2):
                    env.step(idle)
                break
        ses = g.session()
        ca.play_room_clear_combat(ses, room_id, max_frames=2400)
        assert ca.is_room_cleared(ses, room_id) or not ca.list_enemies(ses)
    finally:
        g.env.close()


@pytest.mark.rom
def test_rom_kraid_seed17_space_charge_99e_clear() -> None:
    """Seed 17 Sphere 4 loadout (Bombs+Charge+Morph+SpaceJump+5M, E=99) clears Kraid from n1 & n2."""
    from super_metroid.maprando import combat_adapter as ca
    from super_metroid.maprando.skill_index import MockLoadout

    gym_mod = _require_maprando_gym()
    seed17_lo = MockLoadout(
        items=("Morph", "Bombs", "SpaceJump"),
        beams=("Charge",),
        energy=99,
        max_energy=99,
        missiles=5,
        max_missiles=5,
    )
    g = gym_mod.RoomGym(gym_mod.DEFAULT_ROM)
    try:
        doors = gym_mod.boss_door_ptrs(g.rom_bytes, g.logic, g.templates, ["kraid"], all_doors=True)
        for node_id in (1, 2):
            rid, dptr = next((r, p) for b, r, n, p in doors if b == "kraid" and n == node_id)
            g.warp_boss(dptr, rid, seed17_lo, rng_wait_frames=0)
            ses = g.session()
            ca.play_boss_adaptive(ses, rid, max_frames=12_000)
            st1 = ses.sync_state()
            assert ca.is_boss_defeated(g.env, rid) is True, f"Kraid n{node_id} not defeated"
            assert ca._is_samus_dead(st1) is False, f"Samus died on Kraid n{node_id}"
            assert int(st1.health) > 0
    finally:
        g.env.close()


@pytest.mark.rom
def test_rom_golden_torizo_normal_no_plasma_clear() -> None:
    """Golden Torizo normal (Charge+Ice+Spazer, no Plasma, E=499) clears cleanly from n1 & n2."""
    from super_metroid.maprando import combat_adapter as ca

    gym_mod = _require_maprando_gym()
    g = gym_mod.RoomGym(gym_mod.DEFAULT_ROM)
    try:
        doors = gym_mod.boss_door_ptrs(g.rom_bytes, g.logic, g.templates, ["golden_torizo"], all_doors=True)
        for node_id in (1, 2):
            rid, dptr = next((r, p) for b, r, n, p in doors if b == "golden_torizo" and n == node_id)
            g.warp_boss(dptr, rid, gym_mod.BOSS_LOADOUTS["normal"], rng_wait_frames=0)
            ses = g.session()
            hp0 = int(ses.state.health) + int(ses.state.reserve_health)
            ca.play_boss_adaptive(ses, rid, max_frames=12_000)
            st1 = ses.sync_state()
            assert ca.is_boss_defeated(g.env, rid) is True, f"Golden Torizo normal n{node_id} not defeated"
            assert ca._is_samus_dead(st1) is False, f"Samus died on Golden Torizo normal n{node_id}"
            assert hp0 - (int(st1.health) + int(st1.reserve_health)) <= 300
    finally:
        g.env.close()


@pytest.mark.rom
def test_rom_draygon_seed17_bare_charge_clear() -> None:
    """Seed 17 Draygon loadout (Gravity+SpaceJump+Morph+Bombs+Charge+10M+4S, E=328, no Varia/HiJump/Grapple) clears n1 & n2 live."""
    from super_metroid.maprando import combat_adapter as ca
    from super_metroid.maprando.skill_index import MockLoadout

    gym_mod = _require_maprando_gym()
    seed17_draygon = MockLoadout(
        items=("Morph", "Bombs", "Gravity", "SpaceJump"),
        beams=("Charge",),
        energy=328,
        max_energy=399,
        missiles=10,
        max_missiles=10,
        supers=4,
        max_supers=5,
    )
    g = gym_mod.RoomGym(gym_mod.DEFAULT_ROM)
    try:
        doors = gym_mod.boss_door_ptrs(g.rom_bytes, g.logic, g.templates, ["draygon"], all_doors=True)
        for node_id in (1, 2):
            rid, dptr = next((r, p) for b, r, n, p in doors if b == "draygon" and n == node_id)
            g.warp_boss(dptr, rid, seed17_draygon, rng_wait_frames=0)
            ses = g.session()
            ca.play_boss_live(ses, rid, max_frames=58_000)
            st1 = ses.sync_state()
            assert ca.is_boss_defeated(g.env, rid) is True, f"Draygon Seed 17 n{node_id} not defeated"
            assert ca._is_samus_dead(st1) is False, f"Samus died on Draygon Seed 17 n{node_id}"
            assert int(st1.health) > 0
    finally:
        g.env.close()


@pytest.mark.rom
def test_rom_mother_brain_charge_wave_plasma_no_ice_clear() -> None:
    """Seed 17 MB regression: Charge+Wave+Plasma without Ice (0x1009) clears MB1/MB2/MB3 and exits to escape live."""
    from super_metroid.maprando import combat_adapter as ca
    from super_metroid.maprando.skill_index import MockLoadout

    gym_mod = _require_maprando_gym()
    lo_1009 = MockLoadout(
        items=("Varia", "Gravity", "Morph", "Bombs", "SpaceJump", "SpeedBooster", "ScrewAttack"),
        beams=("Charge", "Wave", "Plasma"),
        energy=799,
        max_energy=799,
        missiles=25,
        max_missiles=25,
        supers=25,
        max_supers=25,
        power_bombs=5,
        max_power_bombs=5,
    )
    g = gym_mod.RoomGym(gym_mod.DEFAULT_ROM)
    try:
        doors = gym_mod.boss_door_ptrs(g.rom_bytes, g.logic, g.templates, ["mother_brain"], all_doors=False)
        rid, dptr = doors[0][1], doors[0][3]
        g.warp_boss(dptr, rid, lo_1009, rng_wait_frames=0)
        ses = g.session()
        ca.play_boss_live(ses, rid, max_frames=24_000)
        st1 = ses.sync_state()
        assert ca.is_boss_defeated(g.env, rid) is True
        assert ca._is_samus_dead(st1) is False
        assert int(st1.room_id) != rid
    finally:
        g.env.close()


def test_spore_spawn_open_bottom_hatch_detection_and_metroid_acid_guard() -> None:
    """Unit regression for #157 (0x9DC7 open bottom hatch PLM check) and #166 (0xDAE1 acid + frozen Metroid)."""
    from super_metroid.combat import spore_spawn as ss
    from super_metroid.maprando.combat_adapter import ROOM_METROID_1, _room_clear_step_action

    # 1. Spore Spawn open bottom-hatch detection: row 46 col 7 air without 0xC8C2 cap at 0x05CC
    wram = bytearray(0x20000)

    class _FakeEnv:
        def __init__(self, buf: bytearray) -> None:
            self.wram = buf

        def get_ram(self) -> bytearray:
            return self.wram

    st_ss = _make_sm_state(room_id=ss.ROOM_SPORE_SPAWN, samus_x=138, samus_y=713)
    sess = SimpleNamespace(env=_FakeEnv(wram), state=st_ss)
    assert ss._bottom_hatch_open(sess) is True

    # Standard blue closing cap PLM 0xC8C2 at 0x05CC -> closes on frame 11 -> NOT an open Map Rando pit
    wram[0x1C37:0x1C39] = (0xC8C2).to_bytes(2, "little")
    wram[0x1C87:0x1C89] = (0x05CC).to_bytes(2, "little")
    assert ss._bottom_hatch_open(sess) is False

    # Clear 0xC8C2, set solid cap tile 0xC000 at (col=7, row=46) -> closed floor
    wram[0x1C37:0x1C39] = (0xFA0C).to_bytes(2, "little")
    wram[ss._HATCH_TILE_RAM_OFF : ss._HATCH_TILE_RAM_OFF + 2] = (0xC000).to_bytes(2, "little")
    assert ss._bottom_hatch_open(sess) is False

    # 2. Metroid Room 1 acid-pit escape: running spin/Space Jump launch with no aim/shoot buttons
    met_unfrozen = Enemy(slot=0, enemy_id=0xDD7F, x=900, y=160, hp=500, freeze_timer=0, x_radius=16, y_radius=16)
    st_acid_stand = _make_sm_state(
        room_id=ROOM_METROID_1,
        items=ITEM_SPACE_JUMP,
        beams=BEAM_ICE,
        samus_x=820,
        samus_y=219,
        facing=8,
        movement_type=0,
        supers=10,
        selected_item=WEAPON_BEAM,
    )
    btns_stand, reason_stand = _room_clear_step_action(
        st_acid_stand,
        room_id=ROOM_METROID_1,
        enemies=(met_unfrozen,),
        frame_index=0,
        jump_held=False,
        room_w_px=1536,
        liquid_y=208,
    )
    assert reason_stand == "room_clear_acid_escape"
    assert "LEFT" in btns_stand and "B" in btns_stand
    assert "A" not in btns_stand and "X" not in btns_stand and "R" not in btns_stand

    st_acid_run = _make_sm_state(
        room_id=ROOM_METROID_1,
        items=ITEM_SPACE_JUMP,
        beams=BEAM_ICE,
        samus_x=820,
        samus_y=219,
        facing=8,
        movement_type=1,
        supers=10,
        selected_item=WEAPON_BEAM,
    )
    btns_acid, reason_acid = _room_clear_step_action(
        st_acid_run,
        room_id=ROOM_METROID_1,
        enemies=(met_unfrozen,),
        frame_index=0,
        jump_held=False,
        room_w_px=1536,
        liquid_y=208,
    )
    assert reason_acid == "room_clear_acid_escape"
    assert "A" in btns_acid and "LEFT" in btns_acid and "B" in btns_acid
    assert "X" not in btns_acid and "R" not in btns_acid and "L" not in btns_acid

    # Frozen Metroid out of 45° angle (dist_x=90, gun_dy=-24): hops/closes to fire Super cleanly
    met_frozen = Enemy(slot=0, enemy_id=0xDD7F, x=1230, y=135, hp=500, freeze_timer=300, x_radius=16, y_radius=16)
    st_frz = _make_sm_state(
        room_id=ROOM_METROID_1,
        items=ITEM_SPACE_JUMP,
        beams=BEAM_ICE,
        samus_x=1320,
        samus_y=171,
        facing=4,
        supers=16,
        selected_item=WEAPON_SUPERS,
    )
    btns_frz, _ = _room_clear_step_action(
        st_frz,
        room_id=ROOM_METROID_1,
        enemies=(met_frozen,),
        frame_index=0,
        jump_held=False,
        room_w_px=1536,
        liquid_y=208,
    )
    assert "A" in btns_frz or "LEFT" in btns_frz


@pytest.mark.rom
def test_rom_spore_spawn_open_bottom_hatch_first_visit() -> None:
    """Seed 2/7/13 regression (#157): 0x9DC7 n2 with door_bits=0x00 (open 0xFA0C floor pit) clears live & adaptive."""
    import numpy as np
    from super_metroid import ram
    from super_metroid.maprando import combat_adapter as ca
    from super_metroid.maprando.skill_index import MockLoadout

    gym_mod = _require_maprando_gym()
    seed7_lo = MockLoadout(
        items=("Bombs", "Grapple", "Gravity", "HiJump", "Morph", "SpaceJump", "SpeedBooster", "SpringBall", "Varia", "XRayScope"),
        beams=("Charge", "Ice", "Plasma", "Wave"),
        energy=112,
        max_energy=1199,
        missiles=70,
        max_missiles=135,
        supers=20,
        max_supers=35,
        power_bombs=17,
        max_power_bombs=35,
    )
    g = gym_mod.RoomGym(gym_mod.DEFAULT_ROM)
    try:
        doors = gym_mod.boss_door_ptrs(g.rom_bytes, g.logic, g.templates, ["spore_spawn"], all_doors=True)
        rid, dptr = next((r, p) for b, r, n, p in doors if b == "spore_spawn" and n == 2)
        idle = np.zeros(12, dtype=np.uint8)
        for label, lo, live in [
            ("minimal_live", gym_mod.BOSS_LOADOUTS["minimal"], True),
            ("normal_live", gym_mod.BOSS_LOADOUTS["normal"], True),
            ("seed7_adaptive", seed7_lo, False),
        ]:
            g.env.em.set_state(g.templates[gym_mod.door_group(g.rom_bytes, dptr)])
            gym_mod.apply_mock_loadout(g.env, lo)
            for area in range(8):
                ram.write_wram_u8(g.env, ram.ADDR_BOSS_BITS + area, 0x00 if area == 1 else 0xFF)
            for off in range(32):
                ram.write_wram_u8(g.env, ram.ADDR_DOOR_BITS + off, 0x00)
            ram.write_wram_u16(g.env, ram.ADDR_DOOR_DEF_PTR, dptr)
            for frame in range(900):
                g.env.step(idle)
                if (
                    frame > 20
                    and ram.read_wram_u16(g.env, ram.ADDR_GAME_STATE) == ram.GS_ORDINARY
                    and ram.read_wram_u16(g.env, ram.ADDR_DOOR_TRANSITION) == 0
                    and ram.read_wram_u16(g.env, gym_mod._ADDR_ELEVATOR_STATUS) == 0
                ):
                    break
            ses = g.session()
            if live:
                ca.play_boss_live(ses, rid, rom_path=str(gym_mod.DEFAULT_ROM))
            else:
                ca.play_boss_adaptive(ses, rid, rom_path=str(gym_mod.DEFAULT_ROM))
            st1 = ses.sync_state()
            assert ca.is_boss_defeated(g.env, rid) is True, f"Spore Spawn db=0x00 failed for {label}"
            assert int(st1.room_id) == rid, f"Fell out bottom hatch for {label}: room=0x{st1.room_id:04X}"
            assert ca._is_samus_dead(st1) is False, f"Samus died for {label}"
    finally:
        g.env.close()


@pytest.mark.rom
def test_rom_metroid_room_1_seed18_n2_clear() -> None:
    """Seed 18 regression (#166): Metroid Room 1 (0xDAE1) east n2 entry at E=198 clears all 4 Metroids cleanly."""
    import numpy as np
    from super_metroid import ram
    from super_metroid.maprando import combat_adapter as ca
    from super_metroid.maprando.skill_index import MockLoadout

    gym_mod = _require_maprando_gym()
    s18_lo = MockLoadout(
        items=("Bombs", "Grapple", "Gravity", "HiJump", "Morph", "SpaceJump", "SpeedBooster", "SpringBall", "Varia", "XRayScope"),
        beams=("Charge", "Ice", "Plasma", "Wave"),
        energy=198,
        max_energy=1199,
        missiles=70,
        max_missiles=135,
        supers=17,
        max_supers=35,
        power_bombs=15,
        max_power_bombs=35,
    )
    g = gym_mod.RoomGym(gym_mod.DEFAULT_ROM)
    try:
        dptr = next(
            n.door_ptr
            for room in g.logic.rooms.values()
            for n in room.nodes.values()
            if n.door_ptr is not None
            and int.from_bytes(g.rom_bytes[0x10000 + (n.door_ptr & 0xFFFF) : 0x10000 + (n.door_ptr & 0xFFFF) + 2], "little")
            == ca.ROOM_METROID_1
            and g.rom_bytes[0x10000 + (n.door_ptr & 0xFFFF) + 3] == 5  # east entry (n2)
        )
        idle = np.zeros(12, dtype=np.uint8)
        g.env.em.set_state(g.templates[gym_mod.door_group(g.rom_bytes, dptr)])
        gym_mod.apply_mock_loadout(g.env, s18_lo)
        for off in range(8):
            ram.write_wram_u8(g.env, ram.ADDR_EVENT_FLAGS + off, 0)
        ram.write_wram_u16(g.env, ram.ADDR_DOOR_DEF_PTR, dptr)
        for frame in range(900):
            g.env.step(idle)
            if (
                frame > 20
                and ram.read_wram_u16(g.env, ram.ADDR_GAME_STATE) == ram.GS_ORDINARY
                and ram.read_wram_u16(g.env, ram.ADDR_DOOR_TRANSITION) == 0
            ):
                break
        ses = g.session()
        ca.play_room_clear_combat(ses, ca.ROOM_METROID_1, max_frames=3600)
        st1 = ses.sync_state()
        mets_left = [e for e in ca.list_enemies(ses) if int(e.enemy_id) == ca._ENEMY_ID_METROID]
        assert ca._is_samus_dead(st1) is False
        assert len(mets_left) == 0
        assert ca.is_room_cleared(g.env, ca.ROOM_METROID_1) is True
    finally:
        g.env.close()
