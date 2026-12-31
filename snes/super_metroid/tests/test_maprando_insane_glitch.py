"""Unit + real-ROM tests for Map Rando Insane+ major-glitch solvers.

Covers all 8 Insane+ major-glitch skills implemented in
:mod:`super_metroid.maprando.insane_glitch_solvers`:
1. X-Ray Climb (``canXRayClimb``): Below Spazer -> Etecoon Energy Tank Room
2. Grapple Teleport (``canGrappleTeleport`` / ``canGrappleBombHang``): Halfie Climb -> Acid Statue Room
3. Grapple Floor Clip (``canGrappleClip``): Red Brinstar Fireflea Room
4. Suitless Grapple Jump (``canGrappleJump``): Mt. Everest
5. Bomb-into-Crystal Flash Clip (``canBombIntoCrystalFlashClip``): Botwoon Hallway
6. Crystal Spark -> Blue Suit (``canCrystalSpark``): Landing Site
7. Super Sink (``canSuperSink``): Mt. Everest
8. Suitless Heated Crystal Flash (``canHeatedCrystalFlash``): Lower Norfair Farming Room

All ROM tests warp into real rooms on ``DEFAULT_ROM`` via :class:`RoomGym`
(practice setup only) and run solvers with 100% Clean SNES-12 inputs, ZERO RAM
writes, and ZERO opposing D-pad frames.
"""

from __future__ import annotations

import ast
import inspect
from pathlib import Path
import re
import time
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from super_metroid import ram
from super_metroid.maprando import insane_glitch_solvers as igs
from super_metroid.maprando import insane_registry
from super_metroid.maprando import runner
from super_metroid.maprando.gym import DEFAULT_ROM, LOADOUTS, RoomGym
from super_metroid.maprando.live import LiveGuardEnv
from super_metroid.maprando.showcase import count_opposing_dpad
from super_metroid.maprando.skill_index import MockLoadout

# Verified incoming bank-$83 door pointers on DEFAULT_ROM (seed_5).
_DOOR_BELOW_SPAZER = 0x8F52
_DOOR_HALFIE_CLIMB = 0x9846
_DOOR_FIREFLEA = 0x92E2
_DOOR_MT_EVEREST = 0x8E56
_DOOR_BOTWOON_HALLWAY = 0x90F6
_DOOR_LANDING_SITE = 0x89CA
_DOOR_LN_FARMING = 0x992A


def _assert_clean_frames(ses: runner.MapRandoSession) -> None:
    arr = np.asarray(ses.frames, dtype=np.uint8)
    assert arr.ndim == 2 and arr.shape[1] == 12 and arr.shape[0] > 0
    assert int(arr.min()) >= 0 and int(arr.max()) <= 1
    assert count_opposing_dpad(arr) == 0, "Opposing D-pad detected in solver frames!"


# ---------------------------------------------------------------------------
# Offline unit & Clean-track contract tests (no ROM required)
# ---------------------------------------------------------------------------


def test_insane_glitch_solvers_has_zero_ram_writes() -> None:
    """Clean-track contract: insane_glitch_solvers.py must contain ZERO RAM writes."""
    src_path = Path(igs.__file__).resolve()
    src = src_path.read_text(encoding="utf-8")

    forbidden_re = (
        r"\bwrite_wram_",
        r"\bwrite_state_bytes\b",
        r"\.memory\.assign\b",
        r"\bwram\s*\[[^\]]+\]\s*=",
        r"\bset_memory\b",
        r"\b_poke\b",
    )
    for pat in forbidden_re:
        assert re.search(pat, src) is None, f"Forbidden RAM write pattern {pat!r} in insane_glitch_solvers.py"

    tree = ast.parse(src)
    forbidden_calls = {
        "write_wram_u8",
        "write_wram_u16",
        "write_state_bytes",
        "apply_mock_loadout",
        "place_samus",
        "door_warp",
        "assign",
        "set_value",
        "_poke",
    }
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            fn = node.func
            name = fn.attr if isinstance(fn, ast.Attribute) else (fn.id if isinstance(fn, ast.Name) else "")
            if name in forbidden_calls:
                found.append(f"line {node.lineno}: {name}()")
        elif isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Store):
            val = node.value
            if isinstance(val, ast.Attribute) and val.attr in {"wram", "blocks", "memory"}:
                found.append(f"line {node.lineno}: subscript write to .{val.attr}")
    assert not found, f"Forbidden RAM writes in insane_glitch_solvers.py: {found}"


def test_dispatch_contract_and_registry_discovery() -> None:
    sig_can = inspect.signature(igs.can_handle_insane_glitch)
    for name in ("room_id", "from_node", "to_node", "goal_kind", "strat_names"):
        assert name in sig_can.parameters

    sig_try = inspect.signature(igs.try_insane_glitch_solver)
    for name in (
        "session",
        "target_px",
        "room_id",
        "from_node",
        "to_node",
        "goal_kind",
        "strat_names",
        "lock_color",
        "item_plm_slot",
        "deadline",
        "jobs",
    ):
        assert name in sig_try.parameters

    assert "insane_glitch" in insane_registry.available_insane_solvers(refresh=True)

    # Specialized rooms and strat-driven routing.
    assert igs.can_handle_insane_glitch(igs.ROOM_BELOW_SPAZER, to_node=2)
    assert igs.can_handle_insane_glitch(igs.ROOM_HALFIE_CLIMB, to_node=1)
    assert igs.can_handle_insane_glitch(igs.ROOM_MT_EVEREST, from_node=7, to_node=2)
    assert igs.can_handle_insane_glitch(igs.ROOM_MT_EVEREST, from_node=2, to_node=4)
    assert igs.can_handle_insane_glitch(igs.ROOM_MT_EVEREST, from_node=5, to_node=6)
    assert igs.can_handle_insane_glitch(igs.ROOM_ETECOON_ETANK, from_node=1, to_node=4)
    assert igs.can_handle_insane_glitch(igs.ROOM_ETECOON_ETANK, from_node=3, to_node=5, goal_kind="item")
    assert igs.can_handle_insane_glitch(igs.ROOM_ETECOON_ETANK, from_node=4, to_node=2)
    assert igs.can_handle_insane_glitch(igs.ROOM_RED_BRINSTAR_FIREFLEA, from_node=1, to_node=2)
    assert igs.can_handle_insane_glitch(igs.ROOM_RED_BRINSTAR_FIREFLEA, from_node=2, to_node=1)
    assert igs.can_handle_insane_glitch(igs.ROOM_LN_FARMING, from_node=1, to_node=2, strat_names=("Base",))
    assert igs.can_handle_insane_glitch(igs.ROOM_LN_FARMING, from_node=2, to_node=1, strat_names=("Base",))
    assert igs.can_handle_insane_glitch(igs.ROOM_BOTWOON_HALLWAY, goal_kind="door")
    assert igs.can_handle_insane_glitch(igs.ROOM_LANDING_SITE, strat_names=("Crystal Spark",))
    assert not igs.can_handle_insane_glitch(igs.ROOM_LANDING_SITE, strat_names=("Base",))
    assert igs.can_handle_insane_glitch(igs.ROOM_LN_FARMING, strat_names=("Heated Crystal Flash",))
    assert not igs.can_handle_insane_glitch(igs.ROOM_LN_FARMING, strat_names=("Base",))
    assert igs.can_handle_insane_glitch(0x9999, strat_names=("X-Ray Climb",))
    assert igs.can_handle_insane_glitch(0x9999, strat_names=("Super Sink",))
    assert not igs.can_handle_insane_glitch(0x9999, strat_names=("Base",))


def test_try_insane_glitch_solver_handles_missing_env_and_expired_deadline() -> None:
    dummy = SimpleNamespace(env=None, frame=0, frames=[])
    ok, frames, det = igs.try_insane_glitch_solver(
        dummy,
        (100, 100),
        room_id=igs.ROOM_BELOW_SPAZER,
        to_node=2,
        goal_kind="door",
    )
    assert not ok and frames == 0 and "no_rollout" in det

    ok2, frames2, det2 = igs.try_insane_glitch_solver(
        dummy,
        (100, 100),
        room_id=igs.ROOM_BELOW_SPAZER,
        to_node=2,
        deadline=time.monotonic() - 1.0,
    )
    assert not ok2 and frames2 == 0 and det2 == "deadline"

    guarded_dummy = SimpleNamespace(env=LiveGuardEnv(SimpleNamespace()), frame=0, frames=[])
    ok3, frames3, _ = insane_registry.try_insane_solvers(
        guarded_dummy,
        (100, 100),
        room_id=igs.ROOM_BELOW_SPAZER,
        to_node=2,
        refresh=True,
    )
    assert not ok3 and frames3 == 0


# ---------------------------------------------------------------------------
# Real ROM test harness (RoomGym warps setup only; solvers do 0 RAM writes)
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def gym_ctx() -> Any:
    if not DEFAULT_ROM.is_file():
        pytest.skip(f"Map Rando ROM not available: {DEFAULT_ROM}")
    gym = RoomGym(DEFAULT_ROM)
    yield gym
    gym.env.close()


# ---------------------------------------------------------------------------
# Skill 1: X-Ray Climb (`canXRayClimb`)
# ---------------------------------------------------------------------------


@pytest.mark.rom
def test_below_spazer_to_etecoon_xray_climb(gym_ctx: RoomGym) -> None:
    """Below Spazer (0xA408) -> Etecoon (0xA011): door-stuck + 247px full-screen X-Ray Climb + clean exit."""
    assert gym_ctx.warp(_DOOR_BELOW_SPAZER, LOADOUTS["hard_mid"])
    ses = gym_ctx.session()
    ok, frames, det = igs.solve_below_spazer_to_etecoon_xray_climb(
        ses,
        target_y_max=140,
        exit_wall=True,
        deadline=time.monotonic() + 30.0,
    )
    st = ses.sync_state()
    assert ok and frames > 0, f"X-Ray Climb failed: {det} room=0x{st.room_id:04X} xy=({st.samus_x},{st.samus_y})"
    assert st.room_id == igs.ROOM_ETECOON_ETANK
    assert st.samus_y <= 145 and st.samus_x >= 60 and st.health > 0
    _assert_clean_frames(ses)


# ---------------------------------------------------------------------------
# Skill 2: Grapple Teleport (`canGrappleTeleport`, `canGrappleBombHang`)
# ---------------------------------------------------------------------------


@pytest.mark.rom
def test_halfie_climb_grapple_teleport(gym_ctx: RoomGym) -> None:
    """Halfie Climb (0xD913) -> Acid Statue (0xB1E5): Glitched Grapple Hang across door -> 675px diagonal teleport."""
    assert gym_ctx.warp(_DOOR_HALFIE_CLIMB, LOADOUTS["full"])
    ses = gym_ctx.session()
    ok, frames, det = igs.solve_halfie_climb_grapple_teleport(
        ses,
        deadline=time.monotonic() + 30.0,
    )
    st = ses.sync_state()
    assert ok and frames > 0, f"Grapple Teleport failed: {det} room=0x{st.room_id:04X} xy=({st.samus_x},{st.samus_y})"
    assert st.room_id == igs.ROOM_ACID_STATUE
    assert st.samus_x <= 40 and st.samus_y >= 600 and st.health > 0
    _assert_clean_frames(ses)


# ---------------------------------------------------------------------------
# Skill 3: Grapple Floor Clip (`canGrappleClip`)
# ---------------------------------------------------------------------------


@pytest.mark.rom
def test_fireflea_grapple_floor_clip(gym_ctx: RoomGym) -> None:
    """Red Brinstar Fireflea (0xA293): Bomb + overhead Grapple clips Samus straight down through solid floor (+256px)."""
    assert gym_ctx.warp(_DOOR_FIREFLEA, LOADOUTS["full"])
    ses = gym_ctx.session()
    ok, frames, det = igs.solve_fireflea_grapple_floor_clip(
        ses,
        target_y_min=340,
        deadline=time.monotonic() + 30.0,
    )
    st = ses.sync_state()
    assert ok and frames > 0, f"Grapple Floor Clip failed: {det} xy=({st.samus_x},{st.samus_y})"
    assert st.room_id == igs.ROOM_RED_BRINSTAR_FIREFLEA
    assert st.samus_y >= 340 and st.health > 0
    _assert_clean_frames(ses)


# ---------------------------------------------------------------------------
# Skill 4: Suitless Grapple Jump (`canGrappleJump`)
# ---------------------------------------------------------------------------


@pytest.mark.rom
def test_mt_everest_suitless_grapple_jump(gym_ctx: RoomGym) -> None:
    """Mt. Everest (0xD0B9): Suitless (NO Gravity/SJ) Grapple Jump ($0A58==0x946E) climbs 227px out of water!"""
    assert gym_ctx.warp(_DOOR_MT_EVEREST, LOADOUTS["hard_mid"])
    ses = gym_ctx.session()
    ok, frames, det = igs.solve_mt_everest_grapple_jump(
        ses,
        target_y_max=75,
        deadline=time.monotonic() + 30.0,
    )
    st = ses.sync_state()
    assert ok and frames > 0, f"Grapple Jump failed: {det} xy=({st.samus_x},{st.samus_y})"
    assert st.room_id == igs.ROOM_MT_EVEREST
    assert st.samus_y <= 75 and st.health > 0
    assert not igs.is_grapple_jump_active(ses), "Grapple Jump handler should be cancelled cleanly at apex"
    _assert_clean_frames(ses)


# ---------------------------------------------------------------------------
# Skill 5: Bomb-into-Crystal Flash Clip (`canBombIntoCrystalFlashClip`)
# ---------------------------------------------------------------------------


@pytest.mark.rom
def test_botwoon_hallway_bomb_into_cf_clip(gym_ctx: RoomGym) -> None:
    """Botwoon Hallway (0xD617): 3-tile tunnel double-bomb mid-air CF Clip + Grapple pop onto upper hallway."""
    loadout = MockLoadout(
        items=("Varia", "Gravity", "Morph", "Bombs", "HiJump", "Grapple"),
        beams=("Wave", "Plasma"),
        energy=45,
        max_energy=299,
        missiles=20,
        max_missiles=20,
        supers=15,
        max_supers=15,
        power_bombs=15,
        max_power_bombs=15,
    )
    assert gym_ctx.warp(_DOOR_BOTWOON_HALLWAY, loadout)
    ses = gym_ctx.session()
    ok, frames, det = igs.solve_botwoon_hallway_bomb_cf_clip(
        ses,
        deadline=time.monotonic() + 30.0,
    )
    st = ses.sync_state()
    assert ok and frames > 0, f"Bomb-into-CF Clip failed: {det} xy=({st.samus_x},{st.samus_y}) hp={st.health}"
    assert st.room_id == igs.ROOM_BOTWOON_HALLWAY
    assert st.samus_y <= 150 and st.health >= 200
    _assert_clean_frames(ses)


# ---------------------------------------------------------------------------
# Skill 6: Crystal Spark -> Permanent Blue Suit (`canCrystalSpark`)
# ---------------------------------------------------------------------------


@pytest.mark.rom
def test_landing_site_crystal_spark_blue_suit(gym_ctx: RoomGym) -> None:
    """Landing Site (0x91F8): Floating PB -> shinespark-windup CF -> Blue Suit ($0B3F==4) -> zero-runway vertical spark."""
    loadout = MockLoadout(
        items=("Varia", "Morph", "Bombs", "SpeedBooster"),
        beams=("Charge",),
        energy=45,
        max_energy=299,
        missiles=20,
        max_missiles=20,
        supers=15,
        max_supers=15,
        power_bombs=15,
        max_power_bombs=15,
    )
    assert gym_ctx.warp(_DOOR_LANDING_SITE, loadout)
    ses = gym_ctx.session()
    ok, frames, det = igs.solve_landing_site_crystal_spark(
        ses,
        deadline=time.monotonic() + 30.0,
    )
    st = ses.sync_state()
    assert ok and frames > 0, f"Crystal Spark failed: {det} xy=({st.samus_x},{st.samus_y}) hp={st.health}"
    assert st.room_id == igs.ROOM_LANDING_SITE
    assert st.health >= 200 and st.samus_y <= 100
    _assert_clean_frames(ses)


# ---------------------------------------------------------------------------
# Skill 7: Super Sink (`canSuperSink`) + insane_registry dispatch
# ---------------------------------------------------------------------------


@pytest.mark.rom
def test_mt_everest_super_sink_via_registry(gym_ctx: RoomGym) -> None:
    """Mt. Everest (0xD0B9): 360-deg grapple pump + Spring Ball pause unequip -> vy=32 blasts through 10 solid tiles!"""
    assert gym_ctx.warp(_DOOR_MT_EVEREST, LOADOUTS["full"])
    ses = gym_ctx.session()
    ok, frames, det = insane_registry.try_insane_solvers(
        ses,
        (720, 920),
        room_id=igs.ROOM_MT_EVEREST,
        from_node=7,
        to_node=2,
        goal_kind="door",
        strat_names=("Super Sink",),
        deadline=time.monotonic() + 30.0,
        jobs=4,
        refresh=True,
    )
    st = ses.sync_state()
    assert ok and frames > 0, f"Super Sink via registry failed: {det} xy=({st.samus_x},{st.samus_y})"
    assert "insane_glitch:super_sink_ok" in det
    assert st.room_id == igs.ROOM_MT_EVEREST
    assert st.samus_y >= 900 and st.health > 0
    _assert_clean_frames(ses)


# ---------------------------------------------------------------------------
# Skill 8: Suitless Heated Crystal Flash (`canHeatedCrystalFlash`)
# ---------------------------------------------------------------------------


@pytest.mark.rom
def test_lower_norfair_heated_crystal_flash(gym_ctx: RoomGym) -> None:
    """Lower Norfair Farming Room (0xB37A): Suitless PB lay >50 HP -> heat drains HP -> Heated CF refills to 299 HP."""
    loadout = MockLoadout(
        items=("Morph", "Bombs", "HiJump"),
        beams=("Charge",),
        energy=72,
        max_energy=299,
        missiles=20,
        max_missiles=20,
        supers=15,
        max_supers=15,
        power_bombs=15,
        max_power_bombs=15,
    )
    assert gym_ctx.warp(_DOOR_LN_FARMING, loadout)
    ses = gym_ctx.session()
    ok, frames, det = igs.try_insane_glitch_solver(
        ses,
        None,
        room_id=igs.ROOM_LN_FARMING,
        strat_names=("Heated Crystal Flash",),
        deadline=time.monotonic() + 30.0,
    )
    st = ses.sync_state()
    assert ok and frames > 0, f"Heated Crystal Flash failed: {det} hp={st.health}"
    assert st.room_id == igs.ROOM_LN_FARMING
    assert st.health >= 250 and st.game_state not in ram.GS_DEAD
    assert "lay_hp=" in det and int(det.split("lay_hp=")[1].split(":")[0]) > 50
    _assert_clean_frames(ses)


# ---------------------------------------------------------------------------
# Phase 2 Insane+ RoomGym Wall-Breaker Solvers
# ---------------------------------------------------------------------------


@pytest.mark.rom
def test_mt_everest_suitless_hub_edges(gym_ctx: RoomGym) -> None:
    """Mt. Everest (0xD0B9): suitless bottom climb -> full room crossing (n2->n4), floor bomb (n3->n2), PB tunnel (n5->n6)."""
    cases = (
        (0xA3F0, "insane_low", 2, 4, 0xA253),  # full bottom->Peak0->Peak2->(13,5)->n1->n9->(44..79,5)->n4
        (0xA3FC, "insane_cf", 3, 2, 0xD017),   # Peak0 -> floor bomb drop -> n2
        (0x8E56, "insane_cf", 5, 6, 0xD765),   # n5 drop -> Peak2 -> PB tunnel -> n6
    )
    for dp, lo, fn, tn, dst in cases:
        assert gym_ctx.warp(dp, LOADOUTS[lo])
        ses = gym_ctx.session()
        ok, frames, det = igs.try_insane_glitch_solver(
            ses,
            None,
            room_id=igs.ROOM_MT_EVEREST,
            from_node=fn,
            to_node=tn,
            goal_kind="door",
            deadline=time.monotonic() + 20.0,
        )
        st = ses.sync_state()
        assert ok and frames > 0, f"Mt. Everest n{fn}->n{tn} [{lo}] failed: {det}"
        assert st.room_id == dst and st.health > 0 and st.game_state not in ram.GS_DEAD
        _assert_clean_frames(ses)


@pytest.mark.rom
def test_etecoon_beetom_xray_ceiling_clip_and_n1_to_n4(gym_ctx: RoomGym) -> None:
    """Etecoon (0xA011): Beetom X-Ray Ceiling Clip (n3->n5 item, n4->n2 door) + n1->n4 crossing."""
    # n3 -> n5 item via Beetom X-Ray Stand Up through r15 + r11
    assert gym_ctx.warp(0x911A, LOADOUTS["insane_mid"])
    ses = gym_ctx.session()
    bits0 = bytes(ram.read_wram_u8(gym_ctx.env, 0xD870 + i) for i in range(0x20))
    ok, frames, det = igs.try_insane_glitch_solver(
        ses,
        None,
        room_id=igs.ROOM_ETECOON_ETANK,
        from_node=3,
        to_node=5,
        goal_kind="item",
        strat_names=("Very Deep Stuck X-Ray Climb", "Base"),
        deadline=time.monotonic() + 20.0,
    )
    st = ses.sync_state()
    bits1 = bytes(ram.read_wram_u8(gym_ctx.env, 0xD870 + i) for i in range(0x20))
    assert ok and frames > 0 and bits1 != bits0 and st.health > 0, f"Etecoon n3->n5 failed: {det}"
    _assert_clean_frames(ses)

    # n4 -> n2 door via macro beam left + Beetom X-Ray Ceiling Clip
    assert gym_ctx.warp(0x9312, LOADOUTS["insane_mid"])
    ses2 = gym_ctx.session()
    ok2, f2, det2 = igs.try_insane_glitch_solver(
        ses2,
        None,
        room_id=igs.ROOM_ETECOON_ETANK,
        from_node=4,
        to_node=2,
        goal_kind="door",
        deadline=time.monotonic() + 20.0,
    )
    st2 = ses2.sync_state()
    assert ok2 and f2 > 0 and st2.room_id == 0xAE07 and st2.health > 0, f"Etecoon n4->n2 failed: {det2}"
    _assert_clean_frames(ses2)

    # n1 -> n4 door on insane_low
    assert gym_ctx.warp(0x9126, LOADOUTS["insane_low"])
    ses3 = gym_ctx.session()
    ok3, f3, det3 = igs.try_insane_glitch_solver(
        ses3,
        None,
        room_id=igs.ROOM_ETECOON_ETANK,
        from_node=1,
        to_node=4,
        goal_kind="door",
        deadline=time.monotonic() + 20.0,
    )
    st3 = ses3.sync_state()
    assert ok3 and f3 > 0 and st3.room_id == 0xA815 and st3.health > 0, f"Etecoon n1->n4 failed: {det3}"
    _assert_clean_frames(ses3)


@pytest.mark.rom
def test_fireflea_grapple_and_spike_pillars(gym_ctx: RoomGym) -> None:
    """Red Brinstar Fireflea (0xA293): bidirectional Grapple Swing Chain + r11 spike-pillar crossing."""
    for dp, lo, fn, tn, dst in (
        (0x92E2, "insane_cf", 1, 2, 0x9AD9),
        (0x8D12, "insane_mid", 2, 1, 0xA7DE),
    ):
        assert gym_ctx.warp(dp, LOADOUTS[lo])
        ses = gym_ctx.session()
        ok, frames, det = igs.try_insane_glitch_solver(
            ses,
            None,
            room_id=igs.ROOM_RED_BRINSTAR_FIREFLEA,
            from_node=fn,
            to_node=tn,
            goal_kind="door",
            deadline=time.monotonic() + 20.0,
        )
        st = ses.sync_state()
        assert ok and frames > 0, f"Fireflea n{fn}->n{tn} [{lo}] failed: {det}"
        assert st.room_id == dst and st.health > 0 and st.game_state not in ram.GS_DEAD
        _assert_clean_frames(ses)


@pytest.mark.rom
def test_ln_farming_heated_crossing(gym_ctx: RoomGym) -> None:
    """Lower Norfair Farming Room (0xB37A): bidirectional suitless heated sprint crossing (insane_cf)."""
    for dp, fn, tn, dst in (
        (0x9A7A, 1, 2, 0xB40A),
        (0x992A, 2, 1, 0xB6C1),
    ):
        assert gym_ctx.warp(dp, LOADOUTS["insane_cf"])
        ses = gym_ctx.session()
        ok, frames, det = igs.try_insane_glitch_solver(
            ses,
            None,
            room_id=igs.ROOM_LN_FARMING,
            from_node=fn,
            to_node=tn,
            goal_kind="door",
            strat_names=("Base",),
            deadline=time.monotonic() + 20.0,
        )
        st = ses.sync_state()
        assert ok and frames > 0, f"LN Farming n{fn}->n{tn} failed: {det}"
        assert st.room_id == dst and st.health > 0 and st.game_state not in ram.GS_DEAD
        _assert_clean_frames(ses)
