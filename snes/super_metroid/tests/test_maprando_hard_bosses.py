"""Tests for Map Rando Hard boss notables, Hard readiness presets, and M9 kill-room fixes.

Unit tests verify ``ready_boss_rooms(..., preset="Hard")`` vs ``"Basic"`` compatibility,
weapon checks, and the zero-RAM-write invariant in ``combat_adapter.py``.
``@pytest.mark.rom`` tests verify every Hard boss notable and kill-room fix on real ROM states
via ``RoomGym`` without RAM writes in ``combat_adapter.py``.
"""

from __future__ import annotations

import inspect
import pathlib

import numpy as np
import pytest

from super_metroid import ram
from super_metroid.maprando import combat_adapter as ca
from super_metroid.maprando.combat_adapter import (
    BEAM_CHARGE,
    BEAM_ICE,
    BEAM_PLASMA,
    BEAM_SPAZER,
    BEAM_WAVE,
    ITEM_BOMBS,
    ITEM_GRAPPLE,
    ITEM_GRAVITY,
    ITEM_HI_JUMP,
    ITEM_MORPH,
    ITEM_SCREW_ATTACK,
    ITEM_SPACE_JUMP,
    ITEM_SPEED_BOOSTER,
    ITEM_VARIA,
    ITEM_XRAY,
    ROOM_BOTWOON,
    ROOM_DRAYGON,
    ROOM_GOLDEN_TORIZO,
    ROOM_METROID_3,
    ROOM_MOTHER_BRAIN,
    ROOM_PHANTOON,
    ROOM_PLASMA,
    ROOM_RIDLEY,
    ROOM_TOURIAN_ESCAPE_4,
    boss_readiness,
    is_boss_defeated,
    is_room_cleared,
    play_boss_adaptive,
    play_boss_live,
    play_room_clear_combat,
    play_speed_zeb_skip,
    play_tourian_escape_4_dodge_climb,
    ready_boss_rooms,
)
from super_metroid.ram import (
    ADDR_BOSS_BITS,
    ADDR_DOOR_BITS,
    ADDR_DOOR_DEF_PTR,
    ADDR_EVENT_FLAGS,
    ADDR_TIMER_TYPE,
    GameplayPhase,
    SuperMetroidState,
)


def _inv(
    *,
    items: int = 0,
    beams: int = 0,
    energy: int = 99,
    reserve_energy: int = 0,
    missiles: int = 0,
    supers: int = 0,
    power_bombs: int = 0,
) -> SuperMetroidState:
    return SuperMetroidState(
        frame=0,
        game_state=8,
        phase=GameplayPhase.ORDINARY_GAMEPLAY,
        room_id=0x91F8,
        area_index=0,
        door_transition=0,
        transition_direction=0,
        samus_x=100,
        samus_y=180,
        velocity_x=0,
        velocity_y=0,
        pose=1,
        health=energy,
        max_health=energy,
        reserve_health=reserve_energy,
        max_reserve_health=reserve_energy,
        missiles=missiles,
        max_missiles=missiles,
        super_missiles=supers,
        max_super_missiles=supers,
        power_bombs=power_bombs,
        max_power_bombs=power_bombs,
        selected_item=0,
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
        boss_bits=(0,) * 8,
        vertical_direction=0,
        facing=8,
        movement_type=0,
    )


# ---------------------------------------------------------------------------
# Fast offline unit tests (Hard readiness, presets, kill-room weapons, zero RAM writes)
# ---------------------------------------------------------------------------


def test_combat_adapter_contains_zero_ram_writes() -> None:
    """Hard rule: combat_adapter.py must never write WRAM directly."""
    src = inspect.getsource(ca)
    for forbidden in ("write_wram", "write_u8", "write_u16"):
        assert forbidden not in src, f"Forbidden RAM write symbol {forbidden!r} found in combat_adapter.py"


def test_ready_boss_rooms_default_preset_is_basic_compatible() -> None:
    """Omitting ``preset`` must match ``preset='Basic'`` identically."""
    for st in (
        _inv(items=ITEM_VARIA | ITEM_MORPH | ITEM_GRAPPLE, energy=199),
        _inv(items=ITEM_VARIA | ITEM_MORPH | ITEM_HI_JUMP, beams=BEAM_CHARGE | BEAM_ICE, energy=199),
        _inv(
            items=ITEM_VARIA | ITEM_GRAVITY | ITEM_MORPH | ITEM_BOMBS | ITEM_HI_JUMP | ITEM_SPACE_JUMP,
            beams=BEAM_CHARGE | BEAM_ICE | BEAM_WAVE | BEAM_PLASMA,
            energy=499,
            missiles=30,
            supers=15,
        ),
    ):
        assert ready_boss_rooms(st) == ready_boss_rooms(st, preset="Basic")


def test_hard_readiness_draygon_suitless_grapple() -> None:
    """Under Hard, Grapple Kill unlocks Draygon without Gravity or SpaceJump."""
    varia_grapple = _inv(items=ITEM_VARIA | ITEM_MORPH | ITEM_GRAPPLE, energy=199)
    assert not boss_readiness(ROOM_DRAYGON, varia_grapple, preset="Basic").ready
    r_hard = boss_readiness(ROOM_DRAYGON, varia_grapple, preset="Hard")
    assert r_hard.ready
    assert r_hard.strategy == "draygon_grapple"
    assert ROOM_DRAYGON in ready_boss_rooms(varia_grapple, preset="Hard")
    assert ROOM_DRAYGON not in ready_boss_rooms(varia_grapple, preset="Basic")

    bare_grapple_low = _inv(items=ITEM_MORPH | ITEM_GRAPPLE, energy=199)
    assert not boss_readiness(ROOM_DRAYGON, bare_grapple_low, preset="Hard").ready
    bare_grapple_ok = _inv(items=ITEM_MORPH | ITEM_GRAPPLE, energy=299)
    assert boss_readiness(ROOM_DRAYGON, bare_grapple_ok, preset="Hard").ready


def test_hard_readiness_botwoon_suitless_and_backside() -> None:
    """Under Hard, Botwoon unlocks suitless (n1) and Charge+Wave / Plasma Microwave (n2)."""
    suitless_n1 = _inv(items=ITEM_VARIA | ITEM_MORPH | ITEM_HI_JUMP, beams=BEAM_CHARGE | BEAM_ICE, energy=199)
    assert not boss_readiness(ROOM_BOTWOON, suitless_n1, preset="Basic").ready
    r_sl = boss_readiness(ROOM_BOTWOON, suitless_n1, preset="Hard", entry_node=1)
    assert r_sl.ready
    assert r_sl.strategy == "botwoon_suitless"

    backside_wave = _inv(items=ITEM_VARIA | ITEM_MORPH, beams=BEAM_CHARGE | BEAM_WAVE, energy=99)
    r_bw = boss_readiness(ROOM_BOTWOON, backside_wave, preset="Hard", entry_node=2)
    assert r_bw.ready
    assert r_bw.strategy == "botwoon_backside_wave"

    backside_mw = _inv(
        items=ITEM_VARIA | ITEM_MORPH | ITEM_XRAY,
        beams=BEAM_CHARGE | BEAM_PLASMA,
        energy=99,
        power_bombs=1,
    )
    r_mw = boss_readiness(ROOM_BOTWOON, backside_mw, preset="Hard", entry_node=2)
    assert r_mw.ready
    assert r_mw.strategy == "botwoon_backside_microwave"

    backside_blocked = _inv(items=ITEM_VARIA | ITEM_MORPH, beams=BEAM_CHARGE | BEAM_ICE, energy=199)
    assert not boss_readiness(ROOM_BOTWOON, backside_blocked, preset="Hard", entry_node=2).ready


def test_hard_readiness_golden_torizo_safe_spot_and_suitless() -> None:
    """Under Hard, GT unlocks at 199 HP Charge-only (safe spot) or 449 HP suitless Charge+Wave+Plasma."""
    weak_gt = _inv(items=ITEM_VARIA | ITEM_MORPH, beams=BEAM_CHARGE, energy=199)
    assert not boss_readiness(ROOM_GOLDEN_TORIZO, weak_gt, preset="Basic").ready
    r_gt = boss_readiness(ROOM_GOLDEN_TORIZO, weak_gt, preset="Hard")
    assert r_gt.ready
    assert r_gt.strategy == "golden_torizo_safe_spot"

    suitless_gt = _inv(items=ITEM_MORPH, beams=BEAM_CHARGE | BEAM_WAVE | BEAM_PLASMA, energy=449)
    r_sl_gt = boss_readiness(ROOM_GOLDEN_TORIZO, suitless_gt, preset="Hard")
    assert r_sl_gt.ready
    assert r_sl_gt.strategy == "golden_torizo_safe_spot"


def test_hard_readiness_phantoon_ridley_and_mother_brain() -> None:
    """Hard lowers Phantoon/Ridley HP thresholds and unlocks Ice/Speed Zeb Skip, Reverse MB, and suitless MB."""
    ph_99 = _inv(items=ITEM_VARIA, beams=BEAM_CHARGE, energy=99)
    assert not boss_readiness(ROOM_PHANTOON, ph_99, preset="Basic").ready
    assert boss_readiness(ROOM_PHANTOON, ph_99, preset="Hard").ready

    rid_349 = _inv(items=ITEM_VARIA, beams=BEAM_CHARGE | BEAM_PLASMA, energy=349)
    assert not boss_readiness(ROOM_RIDLEY, rid_349, preset="Basic").ready
    assert boss_readiness(ROOM_RIDLEY, rid_349, preset="Hard").ready

    # Mother Brain Ice Zeb Skip without Bombs/HiJump (4500 ammo_eq instead of 8500)
    mb_ice_skip = _inv(items=ITEM_VARIA | ITEM_MORPH, beams=BEAM_CHARGE | BEAM_ICE, energy=399, missiles=15, supers=10)
    assert not boss_readiness(ROOM_MOTHER_BRAIN, mb_ice_skip, preset="Basic").ready
    assert boss_readiness(ROOM_MOTHER_BRAIN, mb_ice_skip, preset="Hard").ready

    # Mother Brain Speed Zeb Skip (Morph + Speed, no Ice)
    mb_spd_skip = _inv(items=ITEM_VARIA | ITEM_MORPH | ITEM_SPEED_BOOSTER, beams=BEAM_CHARGE, energy=399, missiles=15, supers=10)
    assert not boss_readiness(ROOM_MOTHER_BRAIN, mb_spd_skip, preset="Basic").ready
    assert boss_readiness(ROOM_MOTHER_BRAIN, mb_spd_skip, preset="Hard").ready

    # Reverse Mother Brain (entry_node=1, no Zebetites to cross)
    mb_rev = _inv(items=ITEM_VARIA, beams=BEAM_CHARGE, energy=399, missiles=15, supers=10)
    assert boss_readiness(ROOM_MOTHER_BRAIN, mb_rev, preset="Hard", entry_node=1).ready

    # Suitless Mother Brain (640+ HP survives 600-dmg suitless Rainbow Beam)
    mb_suitless = _inv(items=ITEM_MORPH, beams=BEAM_CHARGE | BEAM_ICE, energy=699, missiles=15, supers=10)
    assert not boss_readiness(ROOM_MOTHER_BRAIN, mb_suitless, preset="Basic").ready
    assert boss_readiness(ROOM_MOTHER_BRAIN, mb_suitless, preset="Hard").ready


def test_has_weapon_for_enemy_plasma_pirate_and_metroid() -> None:
    """Pink Standing Pirate (0xF753) recognizes Screw Attack/Plasma (immune to Missiles/Supers); Metroid needs Ice+ammo."""
    st_screw = _inv(items=ITEM_SCREW_ATTACK)
    assert ca._has_weapon_for_enemy(st_screw, 0xF753)
    st_plasma = _inv(beams=BEAM_PLASMA)
    assert ca._has_weapon_for_enemy(st_plasma, 0xF753)
    st_ammo_only = _inv(missiles=50, supers=10)
    assert not ca._has_weapon_for_enemy(st_ammo_only, 0xF753)

    st_met_ok = _inv(beams=BEAM_ICE, supers=1)
    assert ca._has_weapon_for_enemy(st_met_ok, 0xDD7F)
    st_met_no_ice = _inv(beams=BEAM_PLASMA, supers=10)
    assert not ca._has_weapon_for_enemy(st_met_no_ice, 0xDD7F)


# ---------------------------------------------------------------------------
# Real ROM tests (RoomGym.warp_boss / RoomGym.warp; zero RAM writes in combat_adapter.py)
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def boss_gym():
    from super_metroid.maprando import gym

    if not gym.DEFAULT_ROM.exists():
        pytest.skip(f"Map Rando ROM not found at {gym.DEFAULT_ROM}")
    g = gym.RoomGym()
    entries = {
        (bid, nid): (rid, ptr)
        for bid, rid, nid, ptr in gym.boss_door_ptrs(
            g.rom_bytes,
            g.logic,
            g.templates,
            ("draygon", "botwoon", "golden_torizo", "mother_brain"),
            all_doors=True,
        )
    }
    yield g, entries
    g.env.close()


def _warp_reverse_mb(g, lo) -> bool:
    """Test harness helper: warp into 0xDD58 n1 (0xAA50) with glass broken (event 0x02) and MB alive."""
    from super_metroid.maprando import gym

    g.env.em.set_state(g.templates[gym.door_group(g.rom_bytes, 0xAA50)])
    gym.apply_mock_loadout(g.env, lo)
    boss_map = gym.boss_alive_bitmasks(ROOM_MOTHER_BRAIN)
    for area in range(8):
        ram.write_wram_u8(g.env, ADDR_BOSS_BITS + area, int(boss_map.get(area, 0xFF)))
    for off in range(32):
        ram.write_wram_u8(g.env, ADDR_DOOR_BITS + off, 0xFF)
    for off in range(8):
        ram.write_wram_u8(g.env, ADDR_EVENT_FLAGS + off, 0)
    ram.write_wram_u8(g.env, ADDR_EVENT_FLAGS, 0x04)  # f_MotherBrainGlassBroken
    ram.write_wram_u8(g.env, ADDR_EVENT_FLAGS + 1, 0x0C)
    ram.write_wram_u8(g.env, ADDR_EVENT_FLAGS + 2, 0x0F)
    ram.write_wram_u8(g.env, ADDR_TIMER_TYPE, 0)
    ram.write_wram_u16(g.env, ADDR_DOOR_DEF_PTR, 0xAA50)
    idle = np.zeros(12, dtype=np.uint8)
    for _ in range(900):
        g.env.step(idle)
        st = ram.parse_env_state(g.env)
        if int(st.room_id) == ROOM_MOTHER_BRAIN and st.phase is GameplayPhase.ORDINARY_GAMEPLAY:
            return True
    return False


@pytest.mark.rom
def test_rom_draygon_suitless_grapple_kill(boss_gym) -> None:
    """Hard notable: Draygon Grapple Kill wins suitless with 0 ammo (Varia 199, Varia+3S 199, Bare 299)."""
    from super_metroid.maprando.skill_index import MockLoadout

    g, entries = boss_gym
    rid, ptr_n2 = entries[("draygon", 2)]
    for label, lo in (
        ("varia_0ammo_199", MockLoadout(items=("Varia", "Morph", "Grapple"), beams=(), energy=199, max_energy=199)),
        ("varia_3S_199", MockLoadout(items=("Varia", "Morph", "Grapple"), beams=(), energy=199, max_energy=199, supers=3, max_supers=3)),
        ("bare_0ammo_299", MockLoadout(items=("Morph", "Grapple"), beams=(), energy=299, max_energy=299)),
    ):
        assert g.warp_boss(ptr_n2, rid, lo), f"warp failed for {label}"
        ses = g.session()
        play_boss_live(ses, rid, rom_path=str(g.rom), max_frames=12_000)
        st1 = ses.sync_state()
        assert is_boss_defeated(g.env, rid), f"Draygon not defeated for {label}"
        assert not ca._is_samus_dead(st1), f"Samus died for {label}"


@pytest.mark.rom
def test_rom_botwoon_suitless_and_backside_notables(boss_gym) -> None:
    """Hard notables: Botwoon Suitless Kill (n1), Back-Side Charge+Wave (n2), Back-Side Microwave (n2)."""
    from super_metroid.maprando.skill_index import MockLoadout

    g, entries = boss_gym
    rid, ptr_n1 = entries[("botwoon", 1)]
    _, ptr_n2 = entries[("botwoon", 2)]

    cases = (
        ("n1_suitless_chg_ice", ptr_n1, MockLoadout(items=("Varia", "Morph", "HiJump"), beams=("Charge", "Ice"), energy=199, max_energy=199, missiles=15, max_missiles=15, supers=5, max_supers=5)),
        ("n2_backside_grav_wave", ptr_n2, MockLoadout(items=("Varia", "Gravity", "Morph"), beams=("Charge", "Wave"), energy=199, max_energy=199)),
        ("n2_backside_suitless_wave", ptr_n2, MockLoadout(items=("Varia", "Morph"), beams=("Charge", "Wave"), energy=199, max_energy=199)),
        ("n2_backside_suitless_wave_pl_99", ptr_n2, MockLoadout(items=("Varia", "Morph"), beams=("Charge", "Wave", "Plasma"), energy=99, max_energy=99)),
        ("n2_backside_microwave_grav", ptr_n2, MockLoadout(items=("Varia", "Gravity", "Morph", "XRayScope"), beams=("Charge", "Plasma"), energy=199, max_energy=199, power_bombs=5, max_power_bombs=5)),
        ("n2_backside_microwave_suitless_ice", ptr_n2, MockLoadout(items=("Varia", "Morph", "XRayScope"), beams=("Charge", "Plasma", "Ice"), energy=199, max_energy=199, power_bombs=5, max_power_bombs=5)),
    )
    for label, ptr, lo in cases:
        assert g.warp_boss(ptr, rid, lo), f"warp failed for {label}"
        ses = g.session()
        play_boss_live(ses, rid, rom_path=str(g.rom), max_frames=12_000)
        st1 = ses.sync_state()
        assert is_boss_defeated(g.env, rid), f"Botwoon not defeated for {label}"
        assert not ca._is_samus_dead(st1), f"Samus died for {label}"


@pytest.mark.rom
def test_rom_golden_torizo_safe_spot_kill_lenient(boss_gym) -> None:
    """Hard notable: Golden Torizo Safe Spot Kill (Lenient) wins at 199 HP Charge-only from n1 & n2."""
    from super_metroid.maprando.skill_index import MockLoadout

    g, entries = boss_gym
    for nid in (1, 2):
        rid, ptr = entries[("golden_torizo", nid)]
        for label, beams in (("charge_only", ("Charge",)), ("charge_ice_spazer", ("Charge", "Ice", "Spazer"))):
            lo = MockLoadout(items=("Varia", "Morph", "HiJump"), beams=beams, energy=199, max_energy=199)
            assert g.warp_boss(ptr, rid, lo), f"warp failed for gt n{nid} {label}"
            ses = g.session()
            play_boss_live(ses, rid, rom_path=str(g.rom), max_frames=20_000)
            st1 = ses.sync_state()
            assert is_boss_defeated(g.env, rid), f"GT not defeated for n{nid} {label}"
            assert not ca._is_samus_dead(st1), f"Samus died for n{nid} {label}"


@pytest.mark.rom
def test_rom_mother_brain_ice_and_speed_zebetite_skips(boss_gym) -> None:
    """Hard notables: No-Wave Ice Zebetite Skip and Speed Zebetite Skip both clip Zeb1 with 0 ammo."""
    from super_metroid.maprando.skill_index import MockLoadout

    g, entries = boss_gym
    rid, ptr_mb = entries[("mother_brain", 2)]

    # 1. No-Wave Ice Zebetite Skip (both Varia and suitless)
    for label, items in (
        ("ice_varia_hj", ("Varia", "Morph", "Bombs", "HiJump")),
        ("ice_suitless_hj", ("Morph", "Bombs", "HiJump")),
    ):
        lo = MockLoadout(items=items, beams=("Charge", "Ice"), energy=299, max_energy=299, missiles=10, max_missiles=10)
        assert g.warp_boss(ptr_mb, rid, lo), f"warp failed for {label}"
        ses = g.session()
        ok = ca._play_ice_zeb_skip_no_wave(ses)
        st1 = ses.sync_state()
        assert ok and int(st1.samus_x) < 805, f"No-Wave Ice Zeb Skip failed for {label}: pos=({st1.samus_x},{st1.samus_y})"
        assert int(st1.missiles) == 10, f"Ice Zeb Skip spent ammo unexpectedly for {label}"

    # 2. Speed Zebetite Skip (entering with stored shinespark, 0 ammo spent!)
    lo_spd = MockLoadout(
        items=("Varia", "Morph", "Bombs", "HiJump", "SpeedBooster"),
        beams=("Charge",),
        energy=299,
        max_energy=299,
        missiles=10,
        max_missiles=10,
    )
    assert g.warp_boss(ptr_mb, rid, lo_spd)
    # Test setup ONLY: simulate entering 0xDD58 carrying a shinespark charge from Tourian Eye Door Room.
    ram.write_wram_u16(g.env, 0x0A68, 160)
    ses = g.session()
    ok_spd = play_speed_zeb_skip(ses)
    st_spd = ses.sync_state()
    assert ok_spd and int(st_spd.samus_x) < 805, f"Speed Zeb Skip failed: pos=({st_spd.samus_x},{st_spd.samus_y})"
    assert int(st_spd.missiles) == 10, "Speed Zeb Skip spent ammo unexpectedly"


@pytest.mark.rom
def test_rom_mother_brain_hard_and_reverse_kills(boss_gym) -> None:
    """Hard notables: Hard low-HP MB (499 live) & Reverse MB (n1 glass-broken -> zero-dmg warp -> kill)."""
    from super_metroid.maprando.skill_index import MockLoadout

    g, entries = boss_gym
    rid, ptr_mb = entries[("mother_brain", 2)]

    # Hard low-HP MB (499 HP, 20M/10S, live mode)
    lo_hard = MockLoadout(
        items=("Varia", "Morph", "Bombs", "HiJump", "SpaceJump"),
        beams=("Charge", "Ice", "Wave", "Plasma"),
        energy=499,
        max_energy=499,
        missiles=20,
        max_missiles=20,
        supers=10,
        max_supers=10,
    )
    assert g.warp_boss(ptr_mb, rid, lo_hard)
    ses = g.session()
    play_boss_live(ses, rid, rom_path=str(g.rom), max_frames=24_000)
    st1 = ses.sync_state()
    assert is_boss_defeated(g.env, rid) and not ca._is_samus_dead(st1)

    # Reverse Mother Brain (n1 left entry 0xAA50 with pre-broken glass -> zero-dmg warp -> full kill!)
    lo_rev = MockLoadout(
        items=("Varia", "Morph", "Bombs", "HiJump", "SpaceJump"),
        beams=("Charge", "Ice", "Wave", "Plasma"),
        energy=499,
        max_energy=499,
        missiles=30,
        max_missiles=30,
        supers=15,
        max_supers=15,
    )
    assert _warp_reverse_mb(g, lo_rev)
    ses_rev = g.session()
    assert int(ses_rev.state.samus_x) < 130
    play_boss_adaptive(ses_rev, rid, rom_path=str(g.rom), max_frames=24_000)
    st_rev = ses_rev.sync_state()
    assert is_boss_defeated(g.env, rid) and not ca._is_samus_dead(st_rev)


@pytest.mark.rom
def test_rom_tourian_escape_4_dodge_while_climbing(boss_gym) -> None:
    """Hard notable: Tourian Escape Room 4 (0xDEDE) Dodge While Climbing exits fast in both directions."""
    from super_metroid.maprando.skill_index import MockLoadout

    g, _ = boss_gym
    lo = MockLoadout(
        items=("Varia", "Morph", "HiJump", "SpaceJump"),
        beams=("Charge", "Ice", "Wave", "Plasma"),
        energy=299,
        max_energy=299,
    )
    for label, ptr, direction in (
        ("reverse_n2_to_n1", 0x92A6, "reverse"),
        ("forward_n1_to_n2", 0x934E, "forward"),
    ):
        assert g.warp(ptr, lo), f"warp failed for 0xDEDE {label}"
        hp0 = int(ram.parse_env_state(g.env).health)
        ses = g.session()
        play_tourian_escape_4_dodge_climb(ses, direction=direction, max_frames=3600)
        st1 = ses.sync_state()
        assert int(st1.room_id) != ROOM_TOURIAN_ESCAPE_4, f"0xDEDE {label} did not exit"
        assert not ca._is_samus_dead(st1), f"Samus died in 0xDEDE {label}"
        assert hp0 - int(st1.health) <= 80, f"0xDEDE {label} took excessive damage: {hp0 - int(st1.health)}"


@pytest.mark.rom
def test_rom_m9_kill_rooms_plasma_and_metroid_3(boss_gym) -> None:
    """M9 wall fixes: Plasma Room (0xD2AA) with Screw Attack (no Plasma) & Metroid Room 3 (0xDB7D) suitless."""
    from super_metroid.maprando import gym
    from super_metroid.maprando.skill_index import MockLoadout

    g, _ = boss_gym
    by_dst: dict[int, list[tuple[int, int]]] = {}
    for room in g.logic.rooms.values():
        for node in room.nodes.values():
            ptr = node.door_ptr
            if ptr is None or gym.door_group(g.rom_bytes, ptr) not in g.templates:
                continue
            base = 0x10000 + (ptr & 0xFFFF)
            dst_room = int.from_bytes(g.rom_bytes[base : base + 2], "little")
            direction, is_lift = gym.door_group(g.rom_bytes, ptr)
            if not is_lift:
                by_dst.setdefault(dst_room, []).append((ptr, direction))

    # 1. Plasma Room (0xD2AA) with Screw Attack + no Plasma (M9 seed_45 failure archetype)
    plasma_ptrs = [ptr for ptr, _ in by_dst.get(ROOM_PLASMA, ())]
    assert plasma_ptrs, "No warpable door pointer found for Plasma Room (0xD2AA)"
    lo_pl = MockLoadout(
        items=("Varia", "Gravity", "Morph", "HiJump", "SpaceJump", "ScrewAttack"),
        beams=("Charge", "Ice", "Wave"),
        energy=399,
        max_energy=399,
        missiles=20,
        max_missiles=20,
        supers=10,
        max_supers=10,
    )
    assert g.warp(plasma_ptrs[0], lo_pl)
    ses = g.session()
    play_room_clear_combat(ses, ROOM_PLASMA, max_frames=3600)
    st1 = ses.sync_state()
    assert is_room_cleared(ses, ROOM_PLASMA) and not ca._is_samus_dead(st1)

    # 2. Metroid Room 3 (0xDB7D) suitless low-HP from east door (b3=5 entering left, M9 seed_46 archetype)
    # Clear event_flags before door transition so all 3 Metroids spawn live (matching test_maprando_combat.py).
    met3_entries = by_dst.get(ROOM_METROID_3, [])
    assert met3_entries, "No warpable door pointer found for Metroid Room 3 (0xDB7D)"
    east_ptrs = [ptr for ptr, d in met3_entries if d == 1] or [met3_entries[0][0]]
    lo_m3 = MockLoadout(
        items=("Varia", "Morph", "HiJump", "SpeedBooster"),
        beams=("Charge", "Ice"),
        energy=99,
        max_energy=99,
        missiles=10,
        max_missiles=10,
        supers=5,
        max_supers=5,
        power_bombs=5,
        max_power_bombs=5,
    )
    g.env.em.set_state(g.templates[gym.door_group(g.rom_bytes, east_ptrs[0])])
    gym.apply_mock_loadout(g.env, lo_m3)
    for off in range(8):
        ram.write_wram_u8(g.env, ADDR_EVENT_FLAGS + off, 0)
    ram.write_wram_u16(g.env, ADDR_DOOR_DEF_PTR, east_ptrs[0])
    idle = np.zeros(12, dtype=np.uint8)
    for frame in range(900):
        g.env.step(idle)
        st_w = ram.parse_env_state(g.env)
        if frame > 20 and int(st_w.room_id) == ROOM_METROID_3 and st_w.phase is GameplayPhase.ORDINARY_GAMEPLAY:
            break
    ses2 = g.session()
    play_room_clear_combat(ses2, ROOM_METROID_3, max_frames=3600)
    st2 = ses2.sync_state()
    assert is_room_cleared(ses2, ROOM_METROID_3) and not ca._is_samus_dead(st2)
