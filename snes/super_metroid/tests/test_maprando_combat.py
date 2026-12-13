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

    # No Charge, 12 Missiles + 199 HP -> generic_variable
    r_gen = boss_readiness(ROOM_KRAID, FakeInventory(energy=199, missiles=12))
    assert r_gen.ready is True
    assert r_gen.strategy == "generic_variable"

    # No Charge, 12 Missiles but only 99 HP -> blocked
    r_low = boss_readiness(ROOM_KRAID, FakeInventory(energy=99, missiles=12))
    assert r_low.ready is False
    assert r_low.strategy == "blocked"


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

    # Gravity without Speed Booster, with Grapple -> generic_variable
    with_grapple = FakeInventory(items=ITEM_GRAVITY | ITEM_GRAPPLE, energy=299)
    r_grap = boss_readiness(ROOM_DRAYGON, with_grapple)
    assert r_grap.ready is True
    assert r_grap.strategy == "generic_variable"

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
    # Crocomire: heat tank without Varia (399 HP + Charge)
    r_croc = boss_readiness(ROOM_CROCOMIRE, FakeInventory(energy=399, collected_beams=BEAM_CHARGE))
    assert r_croc.ready is True
    assert r_croc.strategy == "generic_variable"

    # Crocomire blocked without Varia and < 399 HP
    assert boss_readiness(ROOM_CROCOMIRE, FakeInventory(energy=199, missiles=20)).ready is False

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
    # Varia + 315 HP + 4500 ammo + Charge + full standard kit -> mother_brain_full
    full_mb = FakeInventory(
        items=ITEM_VARIA | ITEM_MORPH | ITEM_BOMBS | ITEM_HI_JUMP,
        collected_beams=BEAM_CHARGE | BEAM_ICE,
        energy=315,
        supers=15,
    )
    r_full = boss_readiness(ROOM_MOTHER_BRAIN, full_mb)
    assert r_full.ready is True
    assert r_full.strategy == "mother_brain_full"
    assert r_full.flag_name == FLAG_MOTHER_BRAIN
    assert FLAG_MOTHER_BRAIN == "f_DefeatedMotherBrain"

    # Varia + 315 HP + Charge + 4500 ammo WITHOUT Ice/HiJump -> generic_variable
    var_mb = FakeInventory(
        items=ITEM_VARIA | ITEM_SPACE_JUMP,
        collected_beams=BEAM_CHARGE,
        energy=315,
        missiles=45,
    )
    r_var = boss_readiness(ROOM_MOTHER_BRAIN, var_mb)
    assert r_var.ready is True
    assert r_var.strategy == "generic_variable"

    # Insufficient HP (< 315 even with Varia) -> blocked
    low_mb = FakeInventory(
        items=ITEM_VARIA | ITEM_MORPH | ITEM_BOMBS | ITEM_HI_JUMP,
        collected_beams=BEAM_CHARGE | BEAM_ICE,
        energy=299,
        supers=20,
    )
    assert boss_readiness(ROOM_MOTHER_BRAIN, low_mb).ready is False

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
