"""Real-ROM critical multi-room combos and coupled handoff regression suite.

Tests real Map Rando movement/skill/navigation combos mined from Room Gym failures
and full-seed repros: door entry -> tricky traversal/pickup/shutter/hazard/speed-booster
-> exact exit door transition -> follow-up room entry, ammo/HP conservation, and
deterministic action replay.

All tests are marked ``@pytest.mark.rom``. Single-ROM combos share one module-scoped
``RoomGym(DEFAULT_ROM)`` fixture (matching fastcore's single-ROM-per-process invariant);
cross-seed repros run in isolated subprocesses.
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest

from retro_harness import fastcore
from super_metroid import ram
from super_metroid.maprando import gym, reactive_nav, runner, skills
from super_metroid.maprando.skill_index import MockLoadout
from super_metroid.rooms import pathfind

pytestmark = pytest.mark.rom

_REPO_ROOT = Path(__file__).resolve().parents[3]
_REPROS_DIR = _REPO_ROOT / "snes" / "super_metroid" / "recordings" / "maprando_swarm" / "repros"


def _require_fastcore_and_default_rom() -> None:
    if not fastcore.available():
        pytest.skip("fast core not built: retro_harness/fastcore/build.sh")
    if not gym.DEFAULT_ROM.is_file():
        pytest.skip(f"DEFAULT_ROM missing: {gym.DEFAULT_ROM}")


@pytest.fixture(scope="module")
def room_gym() -> Any:
    """Module-scoped RoomGym on DEFAULT_ROM (seed_5) to respect fastcore's 1-ROM/process limit."""
    _require_fastcore_and_default_rom()
    g = gym.RoomGym(gym.DEFAULT_ROM)
    yield g
    g.env.close()


def _nav_door_step(
    g: gym.RoomGym,
    to_node: int,
    *,
    live_mode: bool = True,
    timeout_s: float = 20.0,
) -> tuple[bool, int, str, ram.SuperMetroidState, list[Any]]:
    perc = runner.perceive_room(g.env, g.logic)
    room = g.logic.by_snes_room_id(perc.room_id)
    assert room is not None
    node = room.nodes[to_node]
    target = perc.door_positions_px.get(to_node) or runner._fallback_target_px(room, to_node)
    assert target is not None, f"missing target_px for 0x{perc.room_id:04X}:n{to_node}"
    lift = gym.skills.is_elevator_node(room, to_node)
    lift_dir = gym.skills.elevator_direction_for_node(room, to_node) if lift else None
    ses = g.session()
    ok, _frames, detail = runner.navigate_in_room(
        ses,
        target,
        goal_kind="door",
        lock_color=perc.door_locks.get(to_node),
        rom_path=str(g.rom),
        is_elevator=lift,
        elevator_direction=lift_dir,
        door_direction=str(node.door_orientation or "").lower() or None,
        live_mode=live_mode,
        jobs=1,
        deadline=time.monotonic() + timeout_s,
    )
    return ok, int(ses.frame), detail, ses.sync_state(), list(ses.frames)


def _nav_item_step(
    g: gym.RoomGym,
    to_node: int,
    *,
    live_mode: bool = True,
    timeout_s: float = 20.0,
) -> tuple[bool, int, str, ram.SuperMetroidState, list[Any]]:
    perc = runner.perceive_room(g.env, g.logic)
    room = g.logic.by_snes_room_id(perc.room_id)
    assert room is not None
    target = perc.item_positions_px.get(to_node) or runner._fallback_target_px(room, to_node)
    assert target is not None, f"missing item target_px for 0x{perc.room_id:04X}:n{to_node}"
    ses = g.session()
    base = runner._capture_step_item_baseline(
        g.env,
        ses.state,
        room_id=perc.room_id,
        slot=perc.item_plm_slots.get(to_node),
        item_arg=perc.item_plm_args.get(to_node),
        item_name=perc.visible_items.get(to_node),
    )
    ok, _frames, detail = runner.navigate_in_room(
        ses,
        target,
        goal_kind="item",
        item_plm_slot=perc.item_plm_slots.get(to_node),
        item_name=perc.visible_items.get(to_node),
        rom_path=str(g.rom),
        live_mode=live_mode,
        jobs=1,
        deadline=time.monotonic() + timeout_s,
    )
    st = ses.sync_state()
    if ok:
        assert runner._verify_step_item_collected(g.env, st, base), (
            f"item 0x{perc.room_id:04X}:n{to_node} reported ok but failed RAM verification"
        )
    return ok, int(ses.frame), detail, st, list(ses.frames)


def _assert_deterministic_replay(
    g: gym.RoomGym,
    snap: bytes,
    frames: list[Any],
    expected_room: int,
    expected_xy: tuple[int, int],
) -> None:
    g.env.em.set_state(snap)
    ses2 = g.session()
    for act in frames:
        ses2.step(act, "replay")
    st2 = ses2.sync_state()
    assert int(st2.room_id) == expected_room
    assert (int(st2.samus_x), int(st2.samus_y)) == expected_xy


# ---------------------------------------------------------------------------
# 1. Seed 5 M1 Blocker: X-Ray Scope Room (PB tunnel + 0xD53F shutter + IBJ + 1-tile pit)
# ---------------------------------------------------------------------------


def test_rom_combo_xray_scope_shutter_ibj_and_followup_entry(room_gym: gym.RoomGym) -> None:
    state_path = _REPROS_DIR / "seed5_xray_s175" / "run_step175_entry.state"
    if not state_path.is_file():
        pytest.skip(f"repro state missing: {state_path}")
    snap = state_path.read_bytes()
    room_gym.env.em.set_state(snap)
    st0 = ram.parse_env_state(room_gym.env)
    assert int(st0.room_id) == 0xA2CE
    hp0, pb0 = int(st0.health), int(st0.power_bombs)

    ok, frames, detail, st_end, rec = _nav_door_step(
        room_gym, 1, live_mode=False, timeout_s=25.0
    )
    assert ok, f"X-Ray Scope Room n2->n1 failed: {detail} frames={frames}"
    assert int(st_end.room_id) == 0x9AD9  # Green Brinstar Main Shaft
    assert int(st_end.door_def_ptr) == 0x9072
    assert pb0 - int(st_end.power_bombs) <= 1
    assert hp0 - int(st_end.health) == 0

    # Coupled follow-up perception in destination room
    perc2 = runner.perceive_room(room_gym.env, room_gym.logic)
    assert perc2.room_id == 0x9AD9
    assert perc2.node_id == 10

    _assert_deterministic_replay(
        room_gym, snap, rec, int(st_end.room_id), (int(st_end.samus_x), int(st_end.samus_y))
    )


# ---------------------------------------------------------------------------
# 2. Warehouse Entrance 1-Super Conservation + Follow-up Room Entry
# ---------------------------------------------------------------------------


def test_rom_combo_warehouse_entrance_1super_conservation_and_followup(
    room_gym: gym.RoomGym,
) -> None:
    assert room_gym.warp(0xA990, gym.LOADOUTS["space"])
    snap = room_gym.env.em.get_state()
    st0 = ram.parse_env_state(room_gym.env)
    assert int(st0.room_id) == 0xA6A1
    s0, hp0 = int(st0.super_missiles), int(st0.health)

    ok, frames, detail, st_end, rec = _nav_door_step(room_gym, 3, live_mode=True)
    assert ok, f"Warehouse Entrance n2->n3 failed: {detail} frames={frames}"
    assert int(st_end.room_id) != 0xA6A1
    assert s0 - int(st_end.super_missiles) == 1, (
        f"Expected exactly 1 Super spent (floor-row skip + morph), got {s0}->{st_end.super_missiles}"
    )
    assert hp0 - int(st_end.health) == 0

    perc2 = runner.perceive_room(room_gym.env, room_gym.logic)
    assert perc2.room_id == int(st_end.room_id)
    assert perc2.node_id is not None

    _assert_deterministic_replay(
        room_gym, snap, rec, int(st_end.room_id), (int(st_end.samus_x), int(st_end.samus_y))
    )


# ---------------------------------------------------------------------------
# 3. Green Brinstar Main Shaft Intra-Room Scroll Door + Coupled Follow-up Exit
# ---------------------------------------------------------------------------


def test_rom_combo_green_brinstar_scroll_door_and_followup(room_gym: gym.RoomGym) -> None:
    assert room_gym.warp(0x9072, gym.LOADOUTS["space"])
    st0 = ram.parse_env_state(room_gym.env)
    assert int(st0.room_id) == 0x9AD9

    # Leg 1: intra-room scroll door n10 -> n9 (must complete inside 0x9AD9, never mis-match elevator)
    ok1, f1, det1, st1, _ = _nav_door_step(room_gym, 9, live_mode=True)
    assert ok1, f"GB Main Shaft n10->n9 scroll failed: {det1} frames={f1}"
    assert int(st1.room_id) == 0x9AD9
    assert int(st1.samus_x) < 260

    # Leg 2 (coupled handoff): continue from post-scroll state out exit n6 into follow-up room
    ok2, f2, det2, st2, _ = _nav_door_step(room_gym, 6, live_mode=True)
    assert ok2, f"GB Main Shaft coupled follow-up n9->n6 failed: {det2} frames={f2}"
    assert int(st2.room_id) != 0x9AD9


# ---------------------------------------------------------------------------
# 4. Maridia Quicksand Escapes: Colosseum + Botwoon Energy Tank Room
# ---------------------------------------------------------------------------


def test_rom_combo_colosseum_and_botwoon_quicksand_escape(room_gym: gym.RoomGym) -> None:
    assert room_gym.warp(0x8976, gym.LOADOUTS["space"])
    assert int(ram.parse_env_state(room_gym.env).room_id) == 0xD72A
    ok_c, fc, det_c, st_c, _ = _nav_door_step(room_gym, 3, live_mode=True)
    assert ok_c, f"Colosseum n1->n3 quicksand failed: {det_c} frames={fc}"
    assert int(st_c.room_id) != 0xD72A

    assert room_gym.warp(0x8AAE, gym.LOADOUTS["space"])
    assert int(ram.parse_env_state(room_gym.env).room_id) == 0xD7E4
    ok_b, fb, det_b, st_b, _ = _nav_door_step(room_gym, 1, live_mode=True)
    assert ok_b, f"Botwoon ETank n4->n1 quicksand failed: {det_b} frames={fb}"
    assert int(st_b.room_id) != 0xD7E4


# ---------------------------------------------------------------------------
# 5. Solid Closed-Shutter Reroute (Ice Beam Gate) + Low-Headroom Overhang (Parlor n5)
# ---------------------------------------------------------------------------


def test_rom_combo_ice_beam_gate_shutter_and_parlor_n5_overhang(
    room_gym: gym.RoomGym,
) -> None:
    assert room_gym.warp(0x8F46, gym.LOADOUTS["space"])
    assert int(ram.parse_env_state(room_gym.env).room_id) == 0xA815
    ok_i, fi, det_i, st_i, _ = _nav_door_step(room_gym, 4, live_mode=True)
    assert ok_i, f"Ice Beam Gate n1->n4 failed: {det_i} frames={fi}"
    assert int(st_i.room_id) != 0xA815

    assert room_gym.warp(0xA540, gym.LOADOUTS["space"])
    assert int(ram.parse_env_state(room_gym.env).room_id) == 0x92FD
    ok_p, fp, det_p, st_p, _ = _nav_door_step(room_gym, 1, live_mode=True)
    assert ok_p, f"Parlor n5->n1 ceiling overhang failed: {det_p} frames={fp}"
    assert int(st_p.room_id) != 0x92FD


# ---------------------------------------------------------------------------
# 6. Coupled Mid-Air Alcove Pickup -> Exit (Mama Turtle) + Chozo Statue Ride (Bowling Alley)
# ---------------------------------------------------------------------------


def test_rom_combo_mama_turtle_pickup_exit_and_bowling_chozo_ride(
    room_gym: gym.RoomGym,
) -> None:
    # Mama Turtle Room: mid-air 1-tile alcove pickup n3, then coupled exit back out n1
    assert room_gym.warp(0x92CA, gym.LOADOUTS["space"])
    assert int(ram.parse_env_state(room_gym.env).room_id) == 0xD055
    ok_m1, fm1, det_m1, st_m1, _ = _nav_item_step(room_gym, 3, live_mode=True)
    assert ok_m1, f"Mama Turtle n1->n3 alcove pickup failed: {det_m1} frames={fm1}"
    assert int(st_m1.room_id) == 0xD055
    ok_m2, fm2, det_m2, st_m2, _ = _nav_door_step(room_gym, 1, live_mode=True)
    assert ok_m2, f"Mama Turtle post-pickup exit n3->n1 failed: {det_m2} frames={fm2}"
    assert int(st_m2.room_id) != 0xD055

    # Bowling Alley: Chozo statue transport ride n2 -> n3
    assert room_gym.warp(0x937E, gym.LOADOUTS["space"])
    st_b0 = ram.parse_env_state(room_gym.env)
    assert int(st_b0.room_id) == 0xC98E
    hp_b0 = int(st_b0.health)
    ok_ba, fba, det_ba, st_ba, _ = _nav_door_step(
        room_gym, 3, live_mode=False, timeout_s=25.0
    )
    assert ok_ba, f"Bowling Alley n2->n3 Chozo ride failed: {det_ba} frames={fba}"
    assert int(st_ba.room_id) != 0xC98E
    assert hp_b0 - int(st_ba.health) == 0


# ---------------------------------------------------------------------------
# 7. Coupled Speed-Booster Corridor Pickup -> Exit (Waterway Energy Tank Room)
# ---------------------------------------------------------------------------


def test_rom_combo_waterway_speed_corridor_pickup_and_exit(room_gym: gym.RoomGym) -> None:
    lo_speed = MockLoadout(
        items=("Morph", "Bombs", "Varia", "Gravity", "SpeedBooster"),
        energy=199,
        max_energy=199,
        missiles=10,
        max_missiles=10,
        supers=5,
        max_supers=5,
        power_bombs=5,
        max_power_bombs=5,
    )
    assert room_gym.warp(0x9666, lo_speed)
    st0 = ram.parse_env_state(room_gym.env)
    assert int(st0.room_id) == 0xA0D2
    ok1, f1, det1, st1, _ = _nav_item_step(room_gym, 2, live_mode=False, timeout_s=25.0)
    assert ok1, f"Waterway n1->n2 SpeedBooster pickup failed: {det1} frames={f1}"
    assert int(st1.room_id) == 0xA0D2
    ok2, f2, det2, st2, _ = _nav_door_step(room_gym, 1, live_mode=True)
    assert ok2, f"Waterway post-pickup exit n2->n1 failed: {det2} frames={f2}"
    assert int(st2.room_id) != 0xA0D2


# ---------------------------------------------------------------------------
# 8. Tourian Escape 3, Noob Bridge, Ice Beam Snake, Boyon 0-PB Conservation
# ---------------------------------------------------------------------------


def test_rom_combo_escape3_noob_bridge_ice_snake_and_boyon_zero_pb(
    room_gym: gym.RoomGym,
) -> None:
    # Tourian Escape Room 3 n2 -> n1 (leech-ID filter prevents Pirate false morph-bombing)
    assert room_gym.warp(0xA1F8, gym.LOADOUTS["space"])
    assert int(ram.parse_env_state(room_gym.env).room_id) == 0xDEA7
    ok_t, ft, det_t, st_t, _ = _nav_door_step(room_gym, 1, live_mode=True)
    assert ok_t, f"Tourian Escape 3 n2->n1 failed: {det_t} frames={ft}"
    assert int(st_t.room_id) != 0xDEA7

    # Noob Bridge n1 -> n2 (crumble-bridge sprint under ceiling spikes)
    assert room_gym.warp(0xA264, gym.LOADOUTS["space"])
    assert int(ram.parse_env_state(room_gym.env).room_id) == 0x9FBA
    ok_n, fn, det_n, st_n, _ = _nav_door_step(room_gym, 2, live_mode=True)
    assert ok_n, f"Noob Bridge n1->n2 failed: {det_n} frames={fn}"
    assert int(st_n.room_id) != 0x9FBA

    # Ice Beam Snake Room n3 -> n1 (1-tile diagonal pinch routing)
    assert room_gym.warp(0x8FEE, gym.LOADOUTS["space"])
    st_s0 = ram.parse_env_state(room_gym.env)
    assert int(st_s0.room_id) == 0xA8B9
    ok_s, fs, det_s, st_s, _ = _nav_door_step(room_gym, 1, live_mode=True)
    assert ok_s, f"Ice Beam Snake n3->n1 failed: {det_s} frames={fs}"
    assert int(st_s.room_id) != 0xA8B9

    # Boyon Gate Hall n3 -> n1 with Morph+PB & NO Bombs -> 0 PBs burned!
    lo_nobomb = MockLoadout(
        items=("Morph", "Varia", "Gravity", "SpaceJump"),
        energy=199,
        max_energy=199,
        missiles=10,
        max_missiles=10,
        supers=5,
        max_supers=5,
        power_bombs=5,
        max_power_bombs=5,
    )
    assert room_gym.warp(0x895E, lo_nobomb)
    st_by0 = ram.parse_env_state(room_gym.env)
    assert int(st_by0.room_id) == 0xCF80
    pb_by0 = int(st_by0.power_bombs)
    ok_by, fby, det_by, st_by, _ = _nav_door_step(room_gym, 1, live_mode=True)
    assert ok_by, f"Boyon Gate Hall n3->n1 failed: {det_by} frames={fby}"
    assert int(st_by.room_id) != 0xCF80
    assert int(st_by.power_bombs) == pb_by0, (
        f"Expected 0 PBs spent in Boyon Gate Hall, got {pb_by0}->{st_by.power_bombs}"
    )


# ---------------------------------------------------------------------------
# 9. Cross-Seed Subprocess Combos: Seed 8 (Landing Site n3 Shinespark @199HP & @99HP + Lower Mushrooms)
# ---------------------------------------------------------------------------


def test_rom_combo_seed8_landing_site_n3_shinespark_and_lower_mushrooms_zero_super() -> None:
    if not fastcore.available():
        pytest.skip("fast core not built: retro_harness/fastcore/build.sh")
    rom = _REPO_ROOT / "roms" / "maprando" / "seed_8" / "maprando_basic_seed8.sfc"
    s_land = _REPROS_DIR / "seed8_landing_n3_s40" / "run_step40_entry.state"
    s_mush = _REPROS_DIR / "seed8_lowermush_s45" / "run_step45_entry.state"
    if not (rom.is_file() and s_land.is_file() and s_mush.is_file()):
        pytest.skip("seed_8 ROM or repro states missing")

    script = f"""
if __name__ == "__main__":
    import json, time
    from pathlib import Path
    from super_metroid import ram
    from super_metroid.dev.common import make_maprando_env
    from super_metroid.maprando import runner, skills
    from super_metroid.maprando.logic import RoomLogicIndex

    rom = Path({str(rom)!r}).resolve()
    logic = RoomLogicIndex.load_default()
    env = make_maprando_env(rom, skip_dsp=True)
    env.reset()

    # 1. Landing Site n5 -> n3 at 199 HP via prepare_room_approach (shinespark_landing_site_east_upper)
    blob_l = Path({str(s_land)!r}).read_bytes()
    env.em.set_state(blob_l)
    perc_l = runner.perceive_room(env, logic)
    ses1 = runner.MapRandoSession(env); ses1.frames = []
    ok1, f1, det1 = runner.navigate_in_room(
        ses1, perc_l.door_positions_px[3], goal_kind="door",
        lock_color=perc_l.door_locks.get(3), rom_path=str(rom),
        door_direction="right", live_mode=False, jobs=1, deadline=time.monotonic() + 20.0,
    )
    st1 = ses1.sync_state()

    # 2. Landing Site n5 -> n3 at 99 HP (0 E-Tanks, unseen Seeds 11/16/20 parity!)
    env.em.set_state(blob_l)
    env.wram[0x09C2] = 99; env.wram[0x09C3] = 0
    env.wram[0x09C4] = 99; env.wram[0x09C5] = 0
    ses2 = runner.MapRandoSession(env); ses2.frames = []
    used99 = skills.shinespark_landing_site_east_upper(ses2, min_health=95, deadline=time.monotonic() + 15.0)
    ok2, f2, det2 = (False, 0, "no_spark")
    if used99 > 0:
        ok2, f2, det2 = runner.navigate_in_room(
            ses2, perc_l.door_positions_px[3], goal_kind="door",
            lock_color=perc_l.door_locks.get(3), rom_path=str(rom),
            door_direction="right", live_mode=True, deadline=time.monotonic() + 15.0,
        )
    st2 = ses2.sync_state()

    # 3. Lower Mushrooms n2 -> n1: 0 Supers burned on 0xE7FF mushroom platforms!
    blob_m = Path({str(s_mush)!r}).read_bytes()
    env.em.set_state(blob_m)
    perc_m = runner.perceive_room(env, logic)
    ses3 = runner.MapRandoSession(env); ses3.frames = []
    s0 = int(ses3.state.super_missiles)
    ok3, f3, det3 = runner.navigate_in_room(
        ses3, perc_m.door_positions_px[1], goal_kind="door",
        lock_color=perc_m.door_locks.get(1), rom_path=str(rom),
        door_direction="left", live_mode=True, deadline=time.monotonic() + 15.0,
    )
    st3 = ses3.sync_state()
    env.close()

    print(json.dumps({{
        "land199_ok": ok1, "land199_room": int(st1.room_id), "land199_hp": int(st1.health), "land199_det": det1,
        "land99_ok": ok2, "land99_room": int(st2.room_id), "land99_hp": int(st2.health), "land99_used": used99,
        "mush_ok": ok3, "mush_room": int(st3.room_id), "mush_s0": s0, "mush_s1": int(st3.super_missiles),
    }}))
"""
    proc = subprocess.run(
        [sys.executable, "-c", script], check=True, capture_output=True, text=True
    )
    payload = json.loads(proc.stdout.strip().splitlines()[-1])
    assert payload["land199_ok"] is True, payload
    assert payload["land199_room"] == 0xDC65
    assert payload["land99_ok"] is True, payload
    assert payload["land99_room"] == 0xDC65
    assert payload["land99_hp"] >= 29
    assert payload["mush_ok"] is True, payload
    assert payload["mush_room"] == 0xCF80
    assert payload["mush_s1"] == payload["mush_s0"]


# ---------------------------------------------------------------------------
# 10. Cross-Seed Subprocess Combo: Seed 7 Hi Jump Energy Tank Elevated PB Pickup
# ---------------------------------------------------------------------------


def test_rom_combo_seed7_hijump_etank_elevated_pb_pickup() -> None:
    if not fastcore.available():
        pytest.skip("fast core not built: retro_harness/fastcore/build.sh")
    rom = _REPO_ROOT / "roms" / "maprando" / "seed_7" / "maprando_basic_seed7.sfc"
    s_hj = _REPROS_DIR / "seed7_hijump_s28" / "run_step28_entry.state"
    if not (rom.is_file() and s_hj.is_file()):
        pytest.skip("seed_7 ROM or repro state missing")

    script = f"""
if __name__ == "__main__":
    import json, time
    from pathlib import Path
    from super_metroid import ram
    from super_metroid.dev.common import make_maprando_env
    from super_metroid.maprando import runner
    from super_metroid.maprando.logic import RoomLogicIndex

    rom = Path({str(rom)!r}).resolve()
    logic = RoomLogicIndex.load_default()
    env = make_maprando_env(rom, skip_dsp=True)
    env.reset()
    env.em.set_state(Path({str(s_hj)!r}).read_bytes())
    perc = runner.perceive_room(env, logic)
    ses = runner.MapRandoSession(env); ses.frames = []
    hp0, pb0 = int(ses.state.health), int(ses.state.power_bombs)
    base = runner._capture_step_item_baseline(
        env, ses.state, room_id=perc.room_id, slot=perc.item_plm_slots.get(4),
        item_arg=perc.item_plm_args.get(4), item_name=perc.visible_items.get(4),
    )
    ok, frames, det = runner.navigate_in_room(
        ses, perc.item_positions_px[4], goal_kind="item",
        item_plm_slot=perc.item_plm_slots.get(4), item_name=perc.visible_items.get(4),
        rom_path=str(rom), live_mode=True, deadline=time.monotonic() + 20.0,
    )
    st = ses.sync_state()
    collected = runner._verify_step_item_collected(env, st, base) if ok else False
    env.close()
    print(json.dumps({{
        "ok": ok, "collected": collected, "frames": int(ses.frame), "det": det,
        "hp0": hp0, "hp1": int(st.health), "pb0": pb0, "pb1": int(st.power_bombs),
    }}))
"""
    proc = subprocess.run(
        [sys.executable, "-c", script], check=True, capture_output=True, text=True
    )
    payload = json.loads(proc.stdout.strip().splitlines()[-1])
    assert payload["ok"] is True, payload
    assert payload["collected"] is True
    assert payload["hp0"] - payload["hp1"] == 0
    assert payload["pb0"] - payload["pb1"] == 1


# ---------------------------------------------------------------------------
# 11. Crateria Power Bomb Room (0x93AA): Acid FX1 + Coupled Pickup->Exit + Seed 13 Repro
# ---------------------------------------------------------------------------


def test_rom_combo_crateria_pb_room_acid_and_seed13_repro(room_gym: gym.RoomGym) -> None:
    # 1. Coupled n1 -> n2 (item pickup) -> n1 (door exit) on DEFAULT_ROM with Space Jump
    assert room_gym.warp(0xA7EC, gym.LOADOUTS["space"])
    st0 = ram.parse_env_state(room_gym.env)
    assert int(st0.room_id) == 0x93AA

    ok1, f1, det1, st_mid, _ = _nav_item_step(room_gym, 2, live_mode=True)
    assert ok1, f"Crateria PB Room n1->n2 item failed: {det1} f={f1}"
    hp_mid = int(st_mid.health)

    ok2, f2, det2, st_end, _ = _nav_door_step(room_gym, 1, live_mode=True)
    assert ok2, f"Crateria PB Room n2->n1 exit failed: {det2} f={f2}"
    assert int(st_end.room_id) != 0x93AA
    assert hp_mid - int(st_end.health) == 0, f"expected 0 dmg on n2->n1, lost {hp_mid - int(st_end.health)}"

    # 2. Cross-seed subprocess: exact Seed 13 repro (SpaceJump-only at low HP E=49 -> n1 exit)
    rom13 = _REPO_ROOT / "roms" / "maprando" / "seed_13" / "maprando_basic_seed13.sfc"
    s13 = _REPROS_DIR / "seed13_crateriapb_s4" / "run_step4_entry.state"
    if rom13.is_file() and s13.is_file():
        script = f"""
if __name__ == "__main__":
    import json, time
    from pathlib import Path
    from super_metroid import ram
    from super_metroid.dev.common import make_maprando_env
    from super_metroid.maprando import runner
    from super_metroid.maprando.logic import RoomLogicIndex

    rom = Path({str(rom13)!r}).resolve()
    logic = RoomLogicIndex.load_default()
    env = make_maprando_env(rom, skip_dsp=True)
    env.reset()
    env.em.set_state(Path({str(s13)!r}).read_bytes())
    perc = runner.perceive_room(env, logic)
    ses = runner.MapRandoSession(env); ses.frames = []
    hp0 = int(ses.state.health)
    ok, frames, det = runner.navigate_in_room(
        ses, perc.door_positions_px[1], goal_kind="door",
        lock_color=perc.door_locks.get(1), rom_path=str(rom),
        door_direction="left", live_mode=True, deadline=time.monotonic() + 15.0,
    )
    st = ses.sync_state()
    env.close()
    print(json.dumps({{
        "ok": ok, "room": int(st.room_id), "hp0": hp0, "hp1": int(st.health),
        "frames": int(ses.frame), "det": det,
    }}))
"""
        proc = subprocess.run(
            [sys.executable, "-c", script], check=True, capture_output=True, text=True
        )
        payload = json.loads(proc.stdout.strip().splitlines()[-1])
        assert payload["ok"] is True, payload
        assert payload["room"] == 0x91F8
        assert payload["hp1"] == payload["hp0"]


# ---------------------------------------------------------------------------
# 12. Landing Site (0x91F8) East Spire 4-Overhang Wall-Jump Climb (0 Items)
# ---------------------------------------------------------------------------


def test_rom_combo_landing_site_east_spire_overhang_walljump(room_gym: gym.RoomGym) -> None:
    assert room_gym.warp(0x93F6, gym.LOADOUTS["start"])
    snap = room_gym.env.em.get_state()
    st0 = ram.parse_env_state(room_gym.env)
    assert int(st0.room_id) == 0x91F8
    assert int(st0.collected_items) == 0

    ok, frames, det, st_end, rec = _nav_door_step(room_gym, 4, live_mode=False, timeout_s=15.0)
    assert ok, f"Landing Site n2->n4 (start) failed: {det} frames={frames}"
    assert int(st_end.room_id) != 0x91F8
    assert int(st_end.health) == int(st0.health)
    _assert_deterministic_replay(
        room_gym, snap, rec, int(st_end.room_id), (int(st_end.samus_x), int(st_end.samus_y))
    )


# ---------------------------------------------------------------------------
# 13. Landing Site (0x91F8) -> n1 West Spire (Seed 8 n3/n4 Bomb Wall + Seed 14 99HP Shinespark)
# ---------------------------------------------------------------------------


def test_rom_combo_landing_site_west_n1_all_entries_and_seed14_repro(
    room_gym: gym.RoomGym,
) -> None:
    seed8_lo = MockLoadout(
        items=("Morph", "Bombs", "SpeedBooster", "Gravity"),
        missiles=20, supers=5, energy=199,
    )
    for label, ptr in (("n3->n1", 0x89CA), ("n4->n1", 0x91E6)):
        assert room_gym.warp(ptr, seed8_lo)
        hp0 = int(ram.parse_env_state(room_gym.env).health)
        ok, frames, det, st_end, _ = _nav_door_step(
            room_gym, 1, live_mode=False, timeout_s=15.0
        )
        assert ok, f"Landing Site {label} failed: {det} frames={frames}"
        assert int(st_end.room_id) != 0x91F8
        assert int(st_end.health) == hp0

    # Cross-seed subprocess: exact Seed 14 repro (Morph+PB+SpeedBooster at E=99, no Bombs)
    rom14 = _REPO_ROOT / "roms" / "maprando" / "seed_14" / "maprando_basic_seed14.sfc"
    s14 = _REPROS_DIR / "seed14_landing_n1_s9" / "run_step9_entry.state"
    if rom14.is_file() and s14.is_file():
        script = f"""
if __name__ == "__main__":
    import json, time
    from pathlib import Path
    from super_metroid import ram
    from super_metroid.dev.common import make_maprando_env
    from super_metroid.maprando import runner
    from super_metroid.maprando.logic import RoomLogicIndex

    rom = Path({str(rom14)!r}).resolve()
    logic = RoomLogicIndex.load_default()
    env = make_maprando_env(rom, skip_dsp=True)
    env.reset()
    env.em.set_state(Path({str(s14)!r}).read_bytes())
    perc = runner.perceive_room(env, logic)
    ses = runner.MapRandoSession(env); ses.frames = []
    ok, frames, det = runner.navigate_in_room(
        ses, perc.door_positions_px[1], goal_kind="door",
        lock_color=perc.door_locks.get(1), rom_path=str(rom),
        door_direction="left", live_mode=False, jobs=1, deadline=time.monotonic() + 15.0,
    )
    st = ses.sync_state()
    env.close()
    print(json.dumps({{
        "ok": ok, "room": int(st.room_id), "hp": int(st.health),
        "frames": int(ses.frame), "det": det,
    }}))
"""
        proc = subprocess.run(
            [sys.executable, "-c", script], check=True, capture_output=True, text=True
        )
        payload = json.loads(proc.stdout.strip().splitlines()[-1])
        assert payload["ok"] is True, payload
        assert payload["room"] == 0xA1D8
        assert payload["hp"] >= 29


# ---------------------------------------------------------------------------
# 14. Wave 7: Kassiuz Room (0xD387 n1->n2) & Mama Turtle (0xD055 n1->n3) Overhang WJ (No SJ/HJ)
# ---------------------------------------------------------------------------


def test_rom_combo_kassiuz_and_mama_turtle_overhang_walljump_no_sj_hj(
    room_gym: gym.RoomGym,
) -> None:
    # 1. Kassiuz Room n1 -> n2 with early loadout (no Space Jump, no Hi-Jump): 0 PBs burned!
    assert room_gym.warp(0xA948, gym.LOADOUTS["early"])
    st_k0 = ram.parse_env_state(room_gym.env)
    assert int(st_k0.room_id) == 0xD387
    pb_k0 = int(st_k0.power_bombs)
    ok_k, fk, det_k, st_k1, _ = _nav_door_step(
        room_gym, 2, live_mode=False, timeout_s=15.0
    )
    assert ok_k, f"Kassiuz Room n1->n2 (early) failed: {det_k} frames={fk}"
    assert int(st_k1.room_id) != 0xD387
    assert int(st_k1.power_bombs) == pb_k0
    assert int(st_k1.health) >= 100

    # 2. Mama Turtle Room n1 -> n3 with early+Gravity (no Space Jump, no Hi-Jump):
    #    clears (44, 42) ceiling overhang, shoots hidden wall block (44, 29), grabs item n3!
    lo_mt = MockLoadout(
        items=("Morph", "Bombs", "Varia", "Gravity"),
        energy=199,
        max_energy=199,
        missiles=20,
        max_missiles=20,
        supers=5,
        max_supers=5,
    )
    assert room_gym.warp(0x92CA, lo_mt)
    assert int(ram.parse_env_state(room_gym.env).room_id) == 0xD055
    ok_m, fm, det_m, st_m1, _ = _nav_item_step(
        room_gym, 3, live_mode=False, timeout_s=15.0
    )
    assert ok_m, f"Mama Turtle n1->n3 (no SJ/HJ) failed: {det_m} frames={fm}"
    assert int(st_m1.room_id) == 0xD055


# ---------------------------------------------------------------------------
# 15. Wave 7 (#75): Wrecked Ship Main Shaft (0xCAF6 n6->n2) Unpowered PB-Only (0 dmg!)
# ---------------------------------------------------------------------------


def test_rom_combo_ws_main_shaft_unpowered_pb_only(room_gym: gym.RoomGym) -> None:
    lo_s13 = MockLoadout(
        items=("Morph", "SpaceJump"),
        beams=("Wave",),
        energy=99,
        max_energy=99,
        missiles=10,
        max_missiles=10,
        power_bombs=5,
        max_power_bombs=5,
    )
    # Phantoon alive (boss_bits_map={}) — exact Seed 13 unpowered WS condition!
    assert room_gym._warp_impl(0xA840, lo_s13, boss_bits_map={})
    st0 = ram.parse_env_state(room_gym.env)
    assert int(st0.room_id) == 0xCAF6
    hp0 = int(st0.health)
    ok, frames, det, st1, _ = _nav_door_step(
        room_gym, 2, live_mode=True, timeout_s=15.0
    )
    assert ok, f"WS Main Shaft n6->n2 unpowered PB-only failed: {det} frames={frames}"
    assert int(st1.room_id) != 0xCAF6
    assert int(st1.health) == hp0


# ---------------------------------------------------------------------------
# 16. Wave 7 (#78 P1): West Ocean (0x93FE) Suitless Underwater Roundtrip (n1->n11->n1)
# ---------------------------------------------------------------------------


def test_rom_combo_west_ocean_suitless_underwater_roundtrip(room_gym: gym.RoomGym) -> None:
    lo_wo = MockLoadout(
        items=("Morph", "Bombs", "SpaceJump"),
        beams=("Charge",),
        energy=99,
        max_energy=99,
        missiles=10,
        max_missiles=10,
    )
    assert room_gym.warp(0x893A, lo_wo)
    snap0 = room_gym.env.em.get_state()
    st0 = ram.parse_env_state(room_gym.env)
    assert int(st0.room_id) == 0x93FE
    hp0 = int(st0.health)

    ok1, f1, det1, st1, rec1 = _nav_item_step(
        room_gym, 11, live_mode=True, timeout_s=20.0
    )
    assert ok1, f"West Ocean n1->n11 suitless underwater failed: {det1} f={f1}"
    assert int(st1.health) == hp0

    ok2, f2, det2, st2, rec2 = _nav_door_step(
        room_gym, 1, live_mode=True, timeout_s=20.0
    )
    assert ok2, f"West Ocean n11->n1 suitless mound escape failed: {det2} f={f2}"
    assert int(st2.room_id) != 0x93FE
    assert int(st2.health) == hp0

    _assert_deterministic_replay(
        room_gym, snap0, rec1 + rec2, int(st2.room_id), (int(st2.samus_x), int(st2.samus_y))
    )


# ---------------------------------------------------------------------------
# 17. Wave 7 (#68 + #78 P0/P1): Unseen Seed 17 Runway Moat + West Ocean + Power-On --replay
# ---------------------------------------------------------------------------


def test_rom_combo_seed17_runway_moat_west_ocean_and_poweron_replay(tmp_path: Path) -> None:
    if not fastcore.available():
        pytest.skip("fast core not built: retro_harness/fastcore/build.sh")
    rom17 = _REPO_ROOT / "roms" / "maprando" / "seed_17" / "maprando_basic_seed17.sfc"
    spoiler17 = _REPO_ROOT / "roms" / "maprando" / "seed_17" / "spoiler.json"
    if not (rom17.is_file() and spoiler17.is_file()):
        pytest.skip("seed_17 ROM or spoiler missing")

    tape_path = tmp_path / "seed17_wave7_verify.npz"
    run_cmd = [
        sys.executable, "-m", "super_metroid.maprando",
        "--rom", str(rom17),
        "--spoiler", str(spoiler17),
        "--steps", "12",
        "--bank",
        "--jobs", "4",
        "--record", str(tape_path),
    ]
    proc_run = subprocess.run(run_cmd, capture_output=True, text=True, timeout=90)
    assert proc_run.returncode == 0, f"Seed 17 run failed:\n{proc_run.stdout}\n{proc_run.stderr}"
    assert "steps=12/12" in proc_run.stdout, proc_run.stdout
    assert "space_jump@The Moat" in proc_run.stdout, proc_run.stdout
    assert "missile@West Ocean" in proc_run.stdout, proc_run.stdout

    replay_cmd = [
        sys.executable, "-m", "super_metroid.maprando",
        "--rom", str(rom17),
        "--replay", str(tape_path),
    ]
    proc_rep = subprocess.run(replay_cmd, capture_output=True, text=True, timeout=60)
    assert proc_rep.returncode == 0, f"Seed 17 replay failed:\n{proc_rep.stdout}\n{proc_rep.stderr}"
    assert "replay verified" in proc_rep.stdout, proc_rep.stdout


# ---------------------------------------------------------------------------
# 18. Wave 8 (#88): Full-Kit Endgame Blockers (Red Tower n2->n5/n1, Dachora n3->n2, Three Musketeers n1->n3)
# ---------------------------------------------------------------------------


def test_rom_combo_endgame_red_tower_dachora_and_three_musketeers(
    room_gym: gym.RoomGym,
) -> None:
    lo_end = MockLoadout(
        items=(
            "Morph", "Bombs", "SpringBall", "HiJump", "SpaceJump",
            "SpeedBooster", "Varia", "Gravity", "ScrewAttack",
        ),
        beams=("Charge", "Ice", "Wave", "Plasma"),
        energy=599,
        max_energy=599,
        missiles=50,
        max_missiles=50,
        supers=20,
        max_supers=20,
        power_bombs=15,
        max_power_bombs=15,
    )

    # 1. Red Tower n2 -> n5 and n2 -> n1: 1 PB only (never wastes PBs on F05 shelves), 0 dmg!
    for to_n in (5, 1):
        assert room_gym.warp(0x94C2, lo_end)
        snap = room_gym.env.em.get_state()
        st0 = ram.parse_env_state(room_gym.env)
        assert int(st0.room_id) == 0xA253
        hp0, pb0 = int(st0.health), int(st0.power_bombs)
        ok, frames, det, st1, rec = _nav_door_step(
            room_gym, to_n, live_mode=True, timeout_s=15.0
        )
        assert ok, f"Red Tower n2->n{to_n} failed: {det} frames={frames}"
        assert int(st1.room_id) != 0xA253
        assert int(st1.health) == hp0
        assert pb0 - int(st1.power_bombs) <= 1
        _assert_deterministic_replay(
            room_gym, snap, rec, int(st1.room_id), (int(st1.samus_x), int(st1.samus_y))
        )

    # 2. Dachora Room n3 -> n2: horizontal Speed-Booster dash through 0xB:0x84 floor blocks, 0 dmg!
    assert room_gym.warp(0x8A66, lo_end)
    snap_d = room_gym.env.em.get_state()
    st_d0 = ram.parse_env_state(room_gym.env)
    assert int(st_d0.room_id) == 0x9CB3
    hp_d0 = int(st_d0.health)
    ok_d, fd, det_d, st_d1, rec_d = _nav_door_step(
        room_gym, 2, live_mode=False, timeout_s=15.0
    )
    assert ok_d, f"Dachora Room n3->n2 failed: {det_d} frames={fd}"
    assert int(st_d1.room_id) != 0x9CB3
    assert int(st_d1.health) == hp_d0
    _assert_deterministic_replay(
        room_gym, snap_d, rec_d, int(st_d1.room_id), (int(st_d1.samus_x), int(st_d1.samus_y))
    )

    # 3. Three Musketeers' Room n1 -> n3: 3 stacked 1-tile drop chutes + crumble-wall item route!
    assert room_gym.warp(0x8E26, lo_end)
    snap_m = room_gym.env.em.get_state()
    assert int(ram.parse_env_state(room_gym.env).room_id) == 0xB656
    ok_m, fm, det_m, st_m1, rec_m = _nav_item_step(
        room_gym, 3, live_mode=True, timeout_s=15.0
    )
    assert ok_m, f"Three Musketeers n1->n3 failed: {det_m} frames={fm}"
    assert int(st_m1.room_id) == 0xB656
    _assert_deterministic_replay(
        room_gym, snap_m, rec_m, int(st_m1.room_id), (int(st_m1.samus_x), int(st_m1.samus_y))
    )


# ---------------------------------------------------------------------------
# 19. Wave 9 (#91): Far-Side Closed Gate Detour (Double Chamber) + Multi-Screen Scale (Speed Booster Hall)
# ---------------------------------------------------------------------------


def test_rom_combo_double_chamber_gate_detour_and_speed_booster_hall(
    room_gym: gym.RoomGym,
) -> None:
    # 1. Double Chamber n3 -> n1 WITHOUT Wave Beam (`space`): far-side blue gate (26,6..9)
    #    is masked solid so Tier 0 detours cleanly underneath with 0 dmg!
    assert room_gym.warp(0xA984, gym.LOADOUTS["space"])
    snap_dc = room_gym.env.em.get_state()
    st_dc0 = ram.parse_env_state(room_gym.env)
    assert int(st_dc0.room_id) == 0xADAD
    hp_dc0 = int(st_dc0.health)
    ok_dc, f_dc, det_dc, st_dc1, rec_dc = _nav_door_step(
        room_gym, 1, live_mode=True, timeout_s=15.0
    )
    assert ok_dc, f"Double Chamber n3->n1 (no Wave) failed: {det_dc} frames={f_dc}"
    assert int(st_dc1.room_id) != 0xADAD
    assert hp_dc0 - int(st_dc1.health) <= 15, f"Double Chamber unexpected dmg: {hp_dc0}->{st_dc1.health}"
    _assert_deterministic_replay(
        room_gym, snap_dc, rec_dc, int(st_dc1.room_id), (int(st_dc1.samus_x), int(st_dc1.samus_y))
    )

    # 2. Speed Booster Hall n2 -> n1 (192-tile-wide multi-screen hall): Tier 0 scales
    #    eff_max_frames with start_dist and exits cleanly in ~1s without beam search!
    assert room_gym.warp(0x9342, gym.LOADOUTS["space"])
    snap_sb = room_gym.env.em.get_state()
    assert int(ram.parse_env_state(room_gym.env).room_id) == 0xACF0
    ok_sb, f_sb, det_sb, st_sb1, rec_sb = _nav_door_step(
        room_gym, 1, live_mode=True, timeout_s=15.0
    )
    assert ok_sb, f"Speed Booster Hall n2->n1 failed: {det_sb} frames={f_sb}"
    assert int(st_sb1.room_id) != 0xACF0
    _assert_deterministic_replay(
        room_gym, snap_sb, rec_sb, int(st_sb1.room_id), (int(st_sb1.samus_x), int(st_sb1.samus_y))
    )


# ---------------------------------------------------------------------------
# 20. Wave 10 (#97, #98): Aerial Far-Side Wave Gate (0xA130), Frozen Work Robot (0xCA52),
#     and Overhang Stalactite Space-Jump Descent (East Cactus Alley 0xDA2B)
# ---------------------------------------------------------------------------


def test_rom_combo_wave_gate_attic_frozen_robot_and_east_cactus_overhang(
    room_gym: gym.RoomGym,
) -> None:
    lo_s7 = MockLoadout(
        items=(
            "Morph", "Bombs", "SpringBall", "HiJump", "SpaceJump",
            "SpeedBooster", "Varia", "Gravity", "ScrewAttack",
        ),
        beams=("Charge", "Ice", "Wave", "Spazer"),
        energy=499,
        max_energy=499,
        missiles=50,
        max_missiles=50,
        supers=20,
        max_supers=20,
        power_bombs=15,
        max_power_bombs=15,
    )
    lo_wp = MockLoadout(
        items=lo_s7.items,
        beams=("Charge", "Ice", "Wave", "Plasma"),
        energy=499,
        max_energy=499,
        missiles=50,
        max_missiles=50,
        supers=20,
        max_supers=20,
        power_bombs=15,
        max_power_bombs=15,
    )

    # 1. Pink Brinstar Wave Gate Room (0xA130 n1 -> n2): aerial far-side blue gate (0xC:0x47)
    #    opened cleanly in Tier 0 live_reactive with both Ice+Wave+Spazer AND Wave+Plasma!
    for lo_label, lo_cur in (("Ice+Wave+Spazer", lo_s7), ("Charge+Ice+Wave+Plasma", lo_wp)):
        assert room_gym.warp(0xA348, lo_cur)
        snap_wg = room_gym.env.em.get_state()
        assert int(ram.parse_env_state(room_gym.env).room_id) == 0xA130
        ok_wg, f_wg, det_wg, st_wg1, rec_wg = _nav_door_step(
            room_gym, 2, live_mode=True, timeout_s=15.0
        )
        assert ok_wg, f"Pink Brinstar Wave Gate ({lo_label}) failed: {det_wg} frames={f_wg}"
        assert int(st_wg1.room_id) != 0xA130
        _assert_deterministic_replay(
            room_gym, snap_wg, rec_wg, int(st_wg1.room_id), (int(st_wg1.samus_x), int(st_wg1.samus_y))
        )

    # 2. Attic (0xCA52 n3 -> n1) with Ice+Wave+Spazer: beam-immune frozen Work Robot (0xEB3F)
    #    is hopped cleanly over in Space Jump with 0 damage!
    assert room_gym.warp(0x98A6, lo_s7)
    snap_at = room_gym.env.em.get_state()
    st_at0 = ram.parse_env_state(room_gym.env)
    assert int(st_at0.room_id) == 0xCA52
    hp_at0 = int(st_at0.health)
    ok_at, f_at, det_at, st_at1, rec_at = _nav_door_step(
        room_gym, 1, live_mode=True, timeout_s=15.0
    )
    assert ok_at, f"Attic n3->n1 (Ice+Wave+Spazer) failed: {det_at} frames={f_at}"
    assert int(st_at1.room_id) != 0xCA52
    assert int(st_at1.health) == hp_at0
    _assert_deterministic_replay(
        room_gym, snap_at, rec_at, int(st_at1.room_id), (int(st_at1.samus_x), int(st_at1.samus_y))
    )

    # 3. East Cactus Alley (0xDA2B n2 -> n1): Space Jump ducks cleanly under the (25,22)
    #    overhang lip without oscillating and exits n1 in Tier 0 live_reactive!
    assert room_gym.warp(0x9702, lo_wp)
    snap_ec = room_gym.env.em.get_state()
    assert int(ram.parse_env_state(room_gym.env).room_id) == 0xDA2B
    ok_ec, f_ec, det_ec, st_ec1, rec_ec = _nav_door_step(
        room_gym, 1, live_mode=True, timeout_s=15.0
    )
    assert ok_ec, f"East Cactus Alley n2->n1 failed: {det_ec} frames={f_ec}"
    assert int(st_ec1.room_id) != 0xDA2B
    assert f_ec < 1300, f"East Cactus Alley regressed frame budget: {f_ec}"
    _assert_deterministic_replay(
        room_gym, snap_ec, rec_ec, int(st_ec1.room_id), (int(st_ec1.samus_x), int(st_ec1.samus_y))
    )


# ---------------------------------------------------------------------------
# 21. Wave 11 (#104, #105, #106): Wasteland Low-HP Piston Shaft (0xB5D5),
#     Wrecked Ship PB-Only Morph Shaft (0xCAF6), Spring Ball Maze PB-Only (0xB510),
#     and Ice Beam Gate Room Shutter Bypass & Detour Stall Reset (0xA815)
# ---------------------------------------------------------------------------


def test_rom_combo_wasteland_ws_pb_spring_ball_maze_pb_and_ice_beam_gate(
    room_gym: gym.RoomGym,
) -> None:
    lo_s1_41 = MockLoadout(
        items=(
            "Morph", "Bombs", "SpringBall", "HiJump", "SpaceJump",
            "ScrewAttack", "Varia", "Gravity", "SpeedBooster",
        ),
        beams=("Charge", "Ice", "Wave", "Plasma"),
        energy=41,
        max_energy=999,
        missiles=100,
        max_missiles=100,
        supers=25,
        max_supers=25,
        power_bombs=15,
        max_power_bombs=15,
    )
    lo_s1_no_charge_41 = MockLoadout(
        items=("Morph", "Bombs", "SpaceJump", "ScrewAttack", "Varia", "Gravity"),
        beams=("Wave",),
        energy=41,
        max_energy=999,
        missiles=100,
        max_missiles=100,
        supers=25,
        max_supers=25,
        power_bombs=15,
        max_power_bombs=15,
    )
    lo_s13_pb = MockLoadout(
        items=("Varia", "Gravity", "Morph", "SpaceJump"),
        beams=("Charge", "Ice", "Wave"),
        energy=299,
        max_energy=299,
        missiles=20,
        max_missiles=20,
        supers=10,
        max_supers=10,
        power_bombs=10,
        max_power_bombs=10,
    )
    lo_hj_pb = MockLoadout(
        items=("Varia", "Gravity", "Morph", "HiJump"),
        beams=("Charge", "Ice", "Wave"),
        energy=299,
        max_energy=299,
        missiles=20,
        max_missiles=20,
        supers=10,
        max_supers=10,
        power_bombs=10,
        max_power_bombs=10,
    )

    # 1a. Wasteland (0xB5D5) n2 -> n1 at E=41 (Seed 1 M1 #2 unlocker):
    #     rides solid pistons, waits in safe alcove, exits n1 with <= 15 damage!
    assert room_gym.warp(0x99EA, lo_s1_41)
    snap_wl = room_gym.env.em.get_state()
    assert int(ram.parse_env_state(room_gym.env).room_id) == 0xB5D5
    ok_wl, f_wl, det_wl, st_wl1, rec_wl = _nav_door_step(
        room_gym, 1, live_mode=True, timeout_s=15.0
    )
    assert ok_wl, f"Wasteland n2->n1 [E=41] failed: {det_wl} frames={f_wl}"
    assert int(st_wl1.room_id) != 0xB5D5
    assert int(st_wl1.health) >= 26, f"Wasteland n2->n1 took too much dmg: HP={st_wl1.health}"
    _assert_deterministic_replay(
        room_gym, snap_wl, rec_wl, int(st_wl1.room_id), (int(st_wl1.samus_x), int(st_wl1.samus_y))
    )

    # 1b. Wasteland (0xB5D5) chained n2 -> n3 (hidden 0xB:0x45 item) -> n1 at E=41!
    assert room_gym.warp(0x99EA, lo_s1_no_charge_41)
    sess_wl_c = room_gym.session()
    ok_i, f_i, det_i = runner.navigate_in_room(
        sess_wl_c, (120, 136), goal_kind="item", live_mode=True, deadline=time.monotonic() + 15.0,
    )
    assert ok_i, f"Wasteland n2->n3 [E=41] failed: {det_i} frames={f_i}"
    ok_e, f_e, det_e = runner.navigate_in_room(
        sess_wl_c, (264, 640), goal_kind="door", live_mode=True, deadline=time.monotonic() + 15.0,
    )
    assert ok_e, f"Wasteland n3->n1 [chained E=41] failed: {det_e} frames={f_e}"
    assert int(sess_wl_c.state.room_id) != 0xB5D5

    # 2. Wrecked Ship Main Shaft (0xCAF6) n2 -> n7 & n5 -> n7 with PB-only (NO Bombs):
    #    blasts 0xC shot blocks inside 2-tile-ceiling morph shaft using Power Bomb with 0 dmg!
    for label, dp in (("n2->n7", 0xAB1C), ("n5->n7", 0xA528)):
        assert room_gym.warp(dp, lo_s13_pb)
        snap_ws = room_gym.env.em.get_state()
        st_ws0 = ram.parse_env_state(room_gym.env)
        assert int(st_ws0.room_id) == 0xCAF6
        hp_ws0 = int(st_ws0.health)
        ok_ws, f_ws, det_ws, st_ws1, rec_ws = _nav_door_step(
            room_gym, 7, live_mode=True, timeout_s=15.0
        )
        assert ok_ws, f"WS Main Shaft {label} [PB-only] failed: {det_ws} frames={f_ws}"
        assert int(st_ws1.room_id) != 0xCAF6
        assert int(st_ws1.health) == hp_ws0
        _assert_deterministic_replay(
            room_gym, snap_ws, rec_ws, int(st_ws1.room_id), (int(st_ws1.samus_x), int(st_ws1.samus_y))
        )

    # 3. Lower Norfair Spring Ball Maze (0xB510) n1 -> n2 with PB-only (NO Bombs, NO SpringBall):
    #    works with SpaceJump (Seed 13 Ridley path) AND with HiJump-only (NO SpaceJump)!
    for label, lo_m in (("s13_pb", lo_s13_pb), ("hj_no_sj_pb", lo_hj_pb)):
        assert room_gym.warp(0x901E, lo_m)
        snap_sbm = room_gym.env.em.get_state()
        assert int(ram.parse_env_state(room_gym.env).room_id) == 0xB510
        sess_sbm = room_gym.session()
        caps_m = pathfind.inventory_caps_from_state(sess_sbm.state)
        app_m, used_m = skills.prepare_room_approach(
            sess_sbm, (1152, 248), goal_kind="door", caps=caps_m,
            needs_bomb=True, deadline=time.monotonic() + 25.0,
        )
        assert app_m == "spring_ball_maze" and used_m > 0, f"0xB510 [{label}] approach failed: {app_m}"
        r_sbm = reactive_nav.run_reactive_nav(
            sess_sbm, (1152, 248), goal_kind="door", max_frames=1600, stall_frames=400,
        )
        assert r_sbm.reached, f"0xB510 [{label}] n2 exit failed: {r_sbm.reason}"
        st_sbm1 = ram.parse_env_state(room_gym.env)
        assert int(st_sbm1.room_id) != 0xB510
        _assert_deterministic_replay(
            room_gym, snap_sbm, list(sess_sbm.frames),
            int(st_sbm1.room_id), (int(st_sbm1.samus_x), int(st_sbm1.samus_y)),
        )

    # 4. Ice Beam Gate Room (0xA815) n3 -> n4 (Seed 17 #106):
    #    masks closed 0xD4FF shutters dynamically and resets detour stall baseline so Samus
    #    takes the y=35 morph bypass tunnel straight to n4 in Tier 0 live_mode!
    assert room_gym.warp(0x950A, gym.LOADOUTS["full"])
    snap_ig = room_gym.env.em.get_state()
    assert int(ram.parse_env_state(room_gym.env).room_id) == 0xA815
    ok_ig, f_ig, det_ig, st_ig1, rec_ig = _nav_door_step(
        room_gym, 4, live_mode=True, timeout_s=15.0
    )
    assert ok_ig, f"Ice Beam Gate Room n3->n4 failed: {det_ig} frames={f_ig}"
    assert int(st_ig1.room_id) != 0xA815
    _assert_deterministic_replay(
        room_gym, snap_ig, rec_ig, int(st_ig1.room_id), (int(st_ig1.samus_x), int(st_ig1.samus_y))
    )


# ---------------------------------------------------------------------------
# 22. Wave 12 (#106): Botwoon Hallway Speed Booster Runway (0xD617 n1->n2)
#     and Shaktool Room Both Directions (0xD8C5 n2->n1 Reverse Yard-Dig & n1->n2 Forward)
# ---------------------------------------------------------------------------


def test_rom_combo_botwoon_hallway_speed_and_shaktool_both_directions(
    room_gym: gym.RoomGym,
) -> None:
    lo_hj_spd = MockLoadout(
        items=("Varia", "Gravity", "Morph", "Bombs", "HiJump", "SpeedBooster"),
        beams=(),
        energy=299,
        max_energy=299,
        missiles=10,
        max_missiles=10,
        supers=5,
        max_supers=5,
        power_bombs=5,
        max_power_bombs=5,
    )

    # 1. Botwoon Hallway (0xD617) n1 -> n2 with full AND Grav+HiJump+SpeedBooster (NO SpaceJump!):
    #    exercises shin-level 0xC crouch-shoot + lower y=11..13 Speed Booster dash through 0xB:0x0F.
    for label, lo_bw in (("full", gym.LOADOUTS["full"]), ("grav_hj_spd", lo_hj_spd)):
        assert room_gym.warp(0x9762, lo_bw)
        snap_bw = room_gym.env.em.get_state()
        st_bw0 = ram.parse_env_state(room_gym.env)
        assert int(st_bw0.room_id) == 0xD617
        hp_bw0 = int(st_bw0.health)
        ses_bw = room_gym.session()
        caps_bw = pathfind.inventory_caps_from_state(ses_bw.state)
        app_bw, used_bw = skills.prepare_room_approach(
            ses_bw, (1016, 136), goal_kind="door", caps=caps_bw,
            needs_bomb=False, deadline=time.monotonic() + 25.0,
        )
        assert app_bw == "botwoon_hallway_speed" and used_bw > 0, f"Botwoon [{label}] approach failed: {app_bw}"
        r_bw = reactive_nav.run_reactive_nav(
            ses_bw, (1016, 136), goal_kind="door", max_frames=1200, stall_frames=300,
        )
        assert r_bw.reached, f"Botwoon [{label}] n2 exit failed: {r_bw.reason}"
        st_bw1 = ram.parse_env_state(room_gym.env)
        assert int(st_bw1.room_id) != 0xD617
        assert int(st_bw1.health) == hp_bw0, f"Botwoon [{label}] unexpected dmg: {hp_bw0}->{st_bw1.health}"
        _assert_deterministic_replay(
            room_gym, snap_bw, list(ses_bw.frames),
            int(st_bw1.room_id), (int(st_bw1.samus_x), int(st_bw1.samus_y)),
        )

    # 2. Shaktool Room (0xD8C5) n2 -> n1 Reverse Yard-dig (space 0 dmg + early suitless!):
    #    bottom Yard (0xDBBF) digs y=10 tunnel right-to-left while Samus follows morphed facing RIGHT.
    for label, lo_sh, req_zero_dmg in (
        ("space", gym.LOADOUTS["space"], True),
        ("early", gym.LOADOUTS["early"], False),
    ):
        assert room_gym.warp(0x8BCE, lo_sh)
        snap_sr = room_gym.env.em.get_state()
        st_sr0 = ram.parse_env_state(room_gym.env)
        assert int(st_sr0.room_id) == 0xD8C5
        hp_sr0 = int(st_sr0.health)
        ses_sr = room_gym.session()
        caps_sr = pathfind.inventory_caps_from_state(ses_sr.state)
        app_sr, used_sr = skills.prepare_room_approach(
            ses_sr, (8, 128), goal_kind="door", caps=caps_sr,
            needs_bomb=False, deadline=time.monotonic() + 25.0,
        )
        assert app_sr == "shaktool_room" and used_sr > 0, f"Shaktool rev [{label}] approach failed: {app_sr}"
        r_sr = reactive_nav.run_reactive_nav(
            ses_sr, (8, 128), goal_kind="door", max_frames=1200, stall_frames=300,
        )
        assert r_sr.reached, f"Shaktool rev [{label}] n1 exit failed: {r_sr.reason}"
        st_sr1 = ram.parse_env_state(room_gym.env)
        assert int(st_sr1.room_id) != 0xD8C5
        if req_zero_dmg:
            assert int(st_sr1.health) == hp_sr0, f"Shaktool rev [{label}] unexpected dmg: {hp_sr0}->{st_sr1.health}"
        _assert_deterministic_replay(
            room_gym, snap_sr, list(ses_sr.frames),
            int(st_sr1.room_id), (int(st_sr1.samus_x), int(st_sr1.samus_y)),
        )

    # 3. Shaktool Room (0xD8C5) n1 -> n2 Forward Shaktool-dig (full w/ Screw Attack — never kills Shaktool!):
    assert room_gym.warp(0xA4C8, gym.LOADOUTS["full"])
    snap_sf = room_gym.env.em.get_state()
    assert int(ram.parse_env_state(room_gym.env).room_id) == 0xD8C5
    ses_sf = room_gym.session()
    caps_sf = pathfind.inventory_caps_from_state(ses_sf.state)
    app_sf, used_sf = skills.prepare_room_approach(
        ses_sf, (1016, 128), goal_kind="door", caps=caps_sf,
        needs_bomb=False, deadline=time.monotonic() + 25.0,
    )
    assert app_sf == "shaktool_room" and used_sf > 0, f"Shaktool fwd [full] approach failed: {app_sf}"
    r_sf = reactive_nav.run_reactive_nav(
        ses_sf, (1016, 128), goal_kind="door", max_frames=1200, stall_frames=300,
    )
    assert r_sf.reached, f"Shaktool fwd [full] n2 exit failed: {r_sf.reason}"
    st_sf1 = ram.parse_env_state(room_gym.env)
    assert int(st_sf1.room_id) != 0xD8C5
    _assert_deterministic_replay(
        room_gym, snap_sf, list(ses_sf.frames),
        int(st_sf1.room_id), (int(st_sf1.samus_x), int(st_sf1.samus_y)),
    )


# ---------------------------------------------------------------------------
# 23. Wave 13 (#112): Halfie Climb Room (0xD913) Oum bait-and-retreat + Volcano Room (0xAE32)
# ---------------------------------------------------------------------------


def test_rom_combo_halfie_climb_oum_bait_and_volcano_room_drop(
    room_gym: gym.RoomGym,
) -> None:
    lo_grav_morph = MockLoadout(
        items=("Gravity", "Morph"),
        beams=(),
        energy=599,
        max_energy=599,
        missiles=10,
        max_missiles=10,
        supers=5,
        max_supers=5,
        power_bombs=0,
        max_power_bombs=0,
    )

    # 1. Volcano Room (0xAE32) n1 -> n2 on full (Screw Attack + Space Jump) and space (0 dmg!).
    for label, lo_v in (("full", gym.LOADOUTS["full"]), ("space", gym.LOADOUTS["space"])):
        assert room_gym.warp(0x8F0A, lo_v)
        snap_v = room_gym.env.em.get_state()
        st_v0 = ram.parse_env_state(room_gym.env)
        assert int(st_v0.room_id) == 0xAE32
        hp_v0 = int(st_v0.health)
        perc_v = runner.perceive_room(room_gym.env, room_gym.logic)
        ses_v = room_gym.session()
        r_v = reactive_nav.run_reactive_nav(
            ses_v,
            perc_v.door_positions_px[2],
            goal_kind="door",
            lock_color=perc_v.door_locks.get(2),
            max_frames=1800,
            stall_frames=300,
            restore_on_fail=False,
        )
        assert r_v.reached, f"Volcano n1->n2 [{label}] failed: {r_v.reason}"
        st_v1 = ram.parse_env_state(room_gym.env)
        assert int(st_v1.room_id) != 0xAE32
        assert int(st_v1.health) == hp_v0, f"Volcano [{label}] dmg: {hp_v0}->{st_v1.health}"
        if label == "full":
            _assert_deterministic_replay(
                room_gym, snap_v, list(ses_v.frames),
                int(st_v1.room_id), (int(st_v1.samus_x), int(st_v1.samus_y)),
            )

    # 2. Halfie Climb Room (0xD913) n4->n3, n2->n3, n1->n3 on full (0 dmg) + n4->n3 bare
    #    Gravity+Morph (NO Bombs/HiJump/SpaceJump, 0 dmg!) + reverse n3->n2 (space).
    hc_cases = [
        ("n4->n3_full", 0x9402, 3, gym.LOADOUTS["full"], True, True),
        ("n2->n3_full", 0x9846, 3, gym.LOADOUTS["full"], True, False),
        ("n1->n3_full", 0xA1BC, 3, gym.LOADOUTS["full"], True, False),
        ("n4->n3_grav_morph", 0x9402, 3, lo_grav_morph, True, True),
        ("n3->n2_space", 0xA894, 2, gym.LOADOUTS["space"], False, False),
    ]
    for label, ptr, dst, lo_h, req_zero_dmg, check_replay in hc_cases:
        assert room_gym.warp(ptr, lo_h)
        snap_h = room_gym.env.em.get_state()
        st_h0 = ram.parse_env_state(room_gym.env)
        assert int(st_h0.room_id) == 0xD913
        hp_h0 = int(st_h0.health)
        perc_h = runner.perceive_room(room_gym.env, room_gym.logic)
        ses_h = room_gym.session()
        r_h = reactive_nav.run_reactive_nav(
            ses_h,
            perc_h.door_positions_px[dst],
            goal_kind="door",
            lock_color=perc_h.door_locks.get(dst),
            max_frames=2400,
            stall_frames=360,
            restore_on_fail=False,
        )
        assert r_h.reached, f"Halfie Climb [{label}] failed: {r_h.reason}"
        st_h1 = ram.parse_env_state(room_gym.env)
        assert int(st_h1.room_id) != 0xD913
        if req_zero_dmg:
            assert int(st_h1.health) == hp_h0, f"Halfie Climb [{label}] dmg: {hp_h0}->{st_h1.health}"
        if check_replay:
            _assert_deterministic_replay(
                room_gym, snap_h, list(ses_h.frames),
                int(st_h1.room_id), (int(st_h1.samus_x), int(st_h1.samus_y)),
            )


# ---------------------------------------------------------------------------
# 24. Wave 14 (#119): Wasteland (0xB5D5) Upward Piston Climb + Dachora Room (0x9CB3) Shinespark
# ---------------------------------------------------------------------------


def test_rom_combo_wasteland_climb_and_dachora_shinespark(
    room_gym: gym.RoomGym,
) -> None:
    # 1. Wasteland (0xB5D5) n1 -> n2 & n2 -> n1 on seed_5 (full + replay):
    #    exercises upward spike-shaft PD centering, airborne piston alcove yield,
    #    and vertical overhang guard (<=15 dmg!).
    for label, ptr, dst in (("n1->n2", 0x8C9A, 2), ("n2->n1", 0x99EA, 1)):
        assert room_gym.warp(ptr, gym.LOADOUTS["full"])
        snap_w = room_gym.env.em.get_state()
        st_w0 = ram.parse_env_state(room_gym.env)
        assert int(st_w0.room_id) == 0xB5D5
        hp_w0 = int(st_w0.health)
        perc_w = runner.perceive_room(room_gym.env, room_gym.logic)
        ses_w = room_gym.session()
        r_w = reactive_nav.run_reactive_nav(
            ses_w,
            perc_w.door_positions_px[dst],
            goal_kind="door",
            lock_color=perc_w.door_locks.get(dst),
            max_frames=1800,
            stall_frames=300,
            restore_on_fail=False,
        )
        assert r_w.reached, f"Wasteland {label} [full] failed: {r_w.reason}"
        st_w1 = ram.parse_env_state(room_gym.env)
        assert int(st_w1.room_id) != 0xB5D5
        assert hp_w0 - int(st_w1.health) <= 30, f"Wasteland {label} high dmg: {hp_w0}->{st_w1.health}"
        _assert_deterministic_replay(
            room_gym, snap_w, list(ses_w.frames),
            int(st_w1.room_id), (int(st_w1.samus_x), int(st_w1.samus_y)),
        )

    # 2. Dachora Room (0x9CB3) n2 -> n3 & n2 -> n1 upward 0xB:0x84 vertical shinespark:
    #    works with full kit AND bare SpeedBooster-only (NO SpaceJump/HiJump/Gravity),
    #    and cleanly refuses on low HP (E=99) without losing health.
    lo_spd_only = MockLoadout(
        items=("SpeedBooster",),
        beams=(),
        energy=299,
        max_energy=299,
        missiles=10,
        max_missiles=10,
        supers=5,
        max_supers=5,
        power_bombs=0,
        max_power_bombs=0,
    )
    lo_spd_bomb = MockLoadout(
        items=("SpeedBooster", "Morph", "Bombs"),
        beams=(),
        energy=299,
        max_energy=299,
        missiles=10,
        max_missiles=10,
        supers=5,
        max_supers=5,
        power_bombs=0,
        max_power_bombs=0,
    )
    lo_low_hp = MockLoadout(
        items=("SpeedBooster",),
        beams=(),
        energy=99,
        max_energy=99,
        missiles=10,
        max_missiles=10,
        supers=5,
        max_supers=5,
        power_bombs=0,
        max_power_bombs=0,
    )
    for label, dst, lo_d, check_replay in (
        ("n2->n3_full", 3, gym.LOADOUTS["full"], True),
        ("n2->n3_spd_only", 3, lo_spd_only, True),
        ("n2->n1_spd_bomb", 1, lo_spd_bomb, False),
    ):
        assert room_gym.warp(0xA3C0, lo_d)
        snap_d = room_gym.env.em.get_state()
        assert int(ram.parse_env_state(room_gym.env).room_id) == 0x9CB3
        perc_d = runner.perceive_room(room_gym.env, room_gym.logic)
        target_d = perc_d.door_positions_px[dst]
        ses_d = room_gym.session()
        caps_d = pathfind.inventory_caps_from_state(ses_d.state)
        app_d, used_d = skills.prepare_room_approach(
            ses_d, target_d, goal_kind="door", caps=caps_d,
            needs_bomb=False, deadline=time.monotonic() + 20.0,
        )
        assert app_d == "speed_ceiling_shinespark" and used_d > 0, f"Dachora [{label}] approach failed: {app_d}"
        r_d = reactive_nav.run_reactive_nav(
            ses_d, target_d, goal_kind="door", max_frames=1400, stall_frames=300,
        )
        assert r_d.reached, f"Dachora [{label}] exit failed: {r_d.reason}"
        st_d1 = ram.parse_env_state(room_gym.env)
        assert int(st_d1.room_id) != 0x9CB3
        if check_replay:
            _assert_deterministic_replay(
                room_gym, snap_d, list(ses_d.frames),
                int(st_d1.room_id), (int(st_d1.samus_x), int(st_d1.samus_y)),
            )

    assert room_gym.warp(0xA3C0, lo_low_hp)
    perc_dl = runner.perceive_room(room_gym.env, room_gym.logic)
    ses_dl = room_gym.session()
    caps_dl = pathfind.inventory_caps_from_state(ses_dl.state)
    app_dl, used_dl = skills.prepare_room_approach(
        ses_dl, perc_dl.door_positions_px[3], goal_kind="door", caps=caps_dl,
        needs_bomb=False, deadline=time.monotonic() + 10.0,
    )
    assert app_dl == "" and used_dl == 0 and int(ram.parse_env_state(room_gym.env).health) == 99

    # 3. Cross-seed exact Seed 1 P0 M1 #2 repro: Wasteland (0xB5D5) n1 -> n2
    #    (wasteland_n1_999hp.state) in isolated subprocess (fastcore 1-ROM/process).
    seed1_rom = _REPO_ROOT / "roms" / "maprando" / "seed_1" / "maprando_basic_seed1.sfc"
    seed1_st = _REPROS_DIR / "seed1_wasteland_n1_n2" / "wasteland_n1_999hp.state"
    if seed1_rom.is_file() and seed1_st.is_file():
        code = (
            "import gzip, pathlib\n"
            "from retro_harness import fastcore\n"
            "from super_metroid import ram\n"
            "from super_metroid.maprando import logic, reactive_nav, runner\n"
            f"rom = pathlib.Path({str(seed1_rom)!r})\n"
            f"raw = gzip.decompress(pathlib.Path({str(seed1_st)!r}).read_bytes())\n"
            "env = fastcore.make_fast_env(rom, skip_dsp=True)\n"
            "env.reset()\n"
            "env.em.set_state(raw)\n"
            "cls = [getattr(logic, n) for n in dir(logic) if hasattr(getattr(logic, n), 'load_default')][0]\n"
            "lg = cls.load_default()\n"
            "try:\n"
            "    perc = runner.perceive_room(env, lg)\n"
            "    ses = runner.MapRandoSession(env)\n"
            "    res = reactive_nav.run_reactive_nav(ses, perc.door_positions_px[2], goal_kind='door', lock_color=perc.door_locks.get(2), max_frames=1800, stall_frames=300, restore_on_fail=False)\n"
            "    st1 = ram.parse_env_state(env)\n"
            "    assert res.reached and int(st1.room_id) != 0xB5D5 and res.damage_taken <= 30, (res.reached, res.reason, res.damage_taken, hex(st1.room_id))\n"
            "finally:\n"
            "    env.close()\n"
        )
        proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=30)
        assert proc.returncode == 0, f"Seed 1 Wasteland repro failed:\n{proc.stdout}\n{proc.stderr}"


# ---------------------------------------------------------------------------
# 25. Wave 15 (#142): Non-SJ Single-Wall Climbs, Horizontal Piston Corridor,
#     Item Pedestal Fix, Quicksand Sink Guard, Slope-Corner Bomb-Hop, PB Wall Drop
# ---------------------------------------------------------------------------


def test_rom_combo_wave15_non_sj_climbs_pistons_quicksand_and_bomb_walls(
    room_gym: gym.RoomGym,
) -> None:
    lo_early_spd = MockLoadout(
        items=("Varia", "Morph", "Bombs", "SpeedBooster"),
        beams=(),
        energy=199,
        max_energy=199,
        missiles=10,
        max_missiles=10,
        supers=5,
        max_supers=5,
        power_bombs=5,
        max_power_bombs=5,
    )

    # 1. Hi Jump Energy Tank Room (0xAA41) n1 -> n4 [morph] (Seed 23 repro):
    #    single-wall wall-jump climb + un-gated elevated 1-tile morph tunnel entry.
    assert room_gym.warp(0xA288, gym.LOADOUTS["morph"])
    snap_hj = room_gym.env.em.get_state()
    assert int(ram.parse_env_state(room_gym.env).room_id) == 0xAA41
    perc_hj = runner.perceive_room(room_gym.env, room_gym.logic)
    ses_hj = room_gym.session()
    r_hj = reactive_nav.run_reactive_nav(
        ses_hj, perc_hj.item_positions_px[4], goal_kind="item",
        item_plm_slot=perc_hj.item_plm_slots.get(4), item_name=perc_hj.visible_items.get(4),
        max_frames=2000, stall_frames=420, restore_on_fail=False,
    )
    assert r_hj.reached, f"Hi Jump ETank n1->n4 [morph] failed: {r_hj.reason}"
    st_hj1 = ram.parse_env_state(room_gym.env)
    _assert_deterministic_replay(
        room_gym, snap_hj, list(ses_hj.frames),
        int(st_hj1.room_id), (int(st_hj1.samus_x), int(st_hj1.samus_y)),
    )

    # 2. Early Supers Room (0x9BC8) n1->n4, n2->n4, and n2->n1 [early+SpeedBooster]:
    #    verifies 0xB:0x45 item pedestal exclusion from crumble_mask + 1-tile pedestal hop.
    for label, dp, tn, kind in (
        ("n1->n4", 0x9522, 4, "item"),
        ("n2->n4", 0x9216, 4, "item"),
        ("n2->n1", 0x9216, 1, "door"),
    ):
        assert room_gym.warp(dp, lo_early_spd)
        snap_es = room_gym.env.em.get_state()
        assert int(ram.parse_env_state(room_gym.env).room_id) == 0x9BC8
        perc_es = runner.perceive_room(room_gym.env, room_gym.logic)
        tgt_es = (perc_es.item_positions_px if kind == "item" else perc_es.door_positions_px)[tn]
        ses_es = room_gym.session()
        r_es = reactive_nav.run_reactive_nav(
            ses_es, tgt_es, goal_kind=kind,
            item_plm_slot=perc_es.item_plm_slots.get(tn) if kind == "item" else None,
            item_name=perc_es.visible_items.get(tn) if kind == "item" else None,
            max_frames=2000, stall_frames=420, restore_on_fail=False,
        )
        assert r_es.reached, f"Early Supers {label} failed: {r_es.reason}"
        if label == "n2->n1":
            st_es1 = ram.parse_env_state(room_gym.env)
            assert int(st_es1.room_id) != 0x9BC8
            _assert_deterministic_replay(
                room_gym, snap_es, list(ses_es.frames),
                int(st_es1.room_id), (int(st_es1.samus_x), int(st_es1.samus_y)),
            )

    # 3. Wrecked Ship Main Shaft (0xCAF6) n6 -> n8 [early] (Seed 24 crusher corridor)
    #    and n6 -> n1 [early] (full vertical shaft climb without Space Jump).
    assert room_gym.warp(0xA840, gym.LOADOUTS["early"])
    snap_ws8 = room_gym.env.em.get_state()
    assert int(ram.parse_env_state(room_gym.env).room_id) == 0xCAF6
    perc_ws8 = runner.perceive_room(room_gym.env, room_gym.logic)
    ses_ws8 = room_gym.session()
    r_ws8 = reactive_nav.run_reactive_nav(
        ses_ws8, perc_ws8.item_positions_px[8], goal_kind="item",
        item_plm_slot=perc_ws8.item_plm_slots.get(8), item_name=perc_ws8.visible_items.get(8),
        max_frames=2400, stall_frames=420, restore_on_fail=False,
    )
    assert r_ws8.reached, f"WS Main Shaft n6->n8 [early] failed: {r_ws8.reason}"
    st_ws8 = ram.parse_env_state(room_gym.env)
    _assert_deterministic_replay(
        room_gym, snap_ws8, list(ses_ws8.frames),
        int(st_ws8.room_id), (int(st_ws8.samus_x), int(st_ws8.samus_y)),
    )

    assert room_gym.warp(0xA840, gym.LOADOUTS["early"])
    perc_ws1 = runner.perceive_room(room_gym.env, room_gym.logic)
    ses_ws1 = room_gym.session()
    r_ws1 = reactive_nav.run_reactive_nav(
        ses_ws1, perc_ws1.door_positions_px[1], goal_kind="door",
        max_frames=3200, stall_frames=420, restore_on_fail=False,
    )
    assert r_ws1.reached and int(ram.parse_env_state(room_gym.env).room_id) != 0xCAF6

    # 4. Botwoon Energy Tank Room (0xD7E4) n1 -> n2 [space] (quicksand sink guard),
    #    Crab Maze (0x957D) n1 -> n2 [space] (slope-corner bomb-hop),
    #    and Gauntlet Entrance (0x92B3) n2 -> n1 [space] (PB wall drop without bounce).
    for label, dp, rid, dst in (
        ("BotwoonETank n1->n2", 0xA5C4, 0xD7E4, 2),
        ("CrabMaze n1->n2", 0x949E, 0x957D, 2),
        ("GauntletEnt n2->n1", 0xA954, 0x92B3, 1),
    ):
        assert room_gym.warp(dp, gym.LOADOUTS["space"])
        snap_sp = room_gym.env.em.get_state()
        assert int(ram.parse_env_state(room_gym.env).room_id) == rid
        perc_sp = runner.perceive_room(room_gym.env, room_gym.logic)
        ses_sp = room_gym.session()
        r_sp = reactive_nav.run_reactive_nav(
            ses_sp, perc_sp.door_positions_px[dst], goal_kind="door",
            max_frames=2600, stall_frames=420, restore_on_fail=False,
        )
        assert r_sp.reached, f"{label} [space] failed: {r_sp.reason}"
        st_sp1 = ram.parse_env_state(room_gym.env)
        assert int(st_sp1.room_id) != rid
        _assert_deterministic_replay(
            room_gym, snap_sp, list(ses_sp.frames),
            int(st_sp1.room_id), (int(st_sp1.samus_x), int(st_sp1.samus_y)),
        )

    # 5. West Ocean (0x93FE) n5 -> n11 [early] (grounded suitless underwater progress)
    #    and Big Pink (0x9D19) n9 -> n8 [early] (0 damage!).
    assert room_gym.warp(0x8AC6, gym.LOADOUTS["early"])
    perc_wo = runner.perceive_room(room_gym.env, room_gym.logic)
    ses_wo = room_gym.session()
    r_wo = reactive_nav.run_reactive_nav(
        ses_wo, perc_wo.item_positions_px[11], goal_kind="item",
        item_plm_slot=perc_wo.item_plm_slots.get(11), item_name=perc_wo.visible_items.get(11),
        max_frames=3200, stall_frames=420, restore_on_fail=False,
    )
    assert r_wo.reached, f"West Ocean n5->n11 [early] failed: {r_wo.reason}"

    assert room_gym.warp(0x8BDA, gym.LOADOUTS["early"])
    st_bp0 = ram.parse_env_state(room_gym.env)
    perc_bp = runner.perceive_room(room_gym.env, room_gym.logic)
    ses_bp = room_gym.session()
    r_bp = reactive_nav.run_reactive_nav(
        ses_bp, perc_bp.door_positions_px[8], goal_kind="door",
        max_frames=2000, stall_frames=420, restore_on_fail=False,
    )
    assert r_bp.reached and int(ram.parse_env_state(room_gym.env).room_id) != 0x9D19
    assert int(ram.parse_env_state(room_gym.env).health) == int(st_bp0.health)


# ---------------------------------------------------------------------------
# 26. Wave 15 (#142 P0.4): ROM Drop/Vuln Table-Driven skills.farm_kill
#     (Pipe Spawners, Kago Hive, Burrowed Sand Zoa, Sciser vs Skultera, Mellow)
# ---------------------------------------------------------------------------


def test_rom_combo_wave15_farm_kill_rom_tables_pipes_and_kago(
    room_gym: gym.RoomGym,
) -> None:
    rom_str = str(room_gym.rom)
    # 1. Verify ROM $A0/$B4 enemy drop & vulnerability decoding on real ROM.
    zeb_meta = skills._read_rom_enemy_meta(rom_str, 0xF193)
    sbug_meta = skills._read_rom_enemy_meta(rom_str, 0xD87F)
    sciser_meta = skills._read_rom_enemy_meta(rom_str, 0xD77F)
    skultera_meta = skills._read_rom_enemy_meta(rom_str, 0xD6FF)
    assert zeb_meta is not None and skills._enemy_drop_weight(zeb_meta[0], "PowerBomb") > 0
    assert sbug_meta is not None and skills._enemy_drop_weight(sbug_meta[0], "any") == 0
    assert sciser_meta is not None and skills._enemy_drop_weight(sciser_meta[0], "PowerBomb") >= 150
    assert skultera_meta is not None and skills._enemy_drop_weight(skultera_meta[0], "PowerBomb") == 0

    # 2. Prove live farm_kill across all 6 real-seed problem farm rooms (offline + live Below Botwoon).
    lo_land = MockLoadout(
        items=("Varia", "Morph", "Bombs"),
        beams=(),
        energy=90, max_energy=199,
        missiles=2, max_missiles=10,
        supers=0, max_supers=5,
        power_bombs=0, max_power_bombs=5,
    )
    lo_maridia = MockLoadout(
        items=("Varia", "Gravity", "Morph", "Bombs"),
        beams=(),
        energy=199, max_energy=299,
        missiles=2, max_missiles=10,
        supers=0, max_supers=5,
        power_bombs=0, max_power_bombs=5,
    )
    farm_cases = [
        ("KraidEyeDoor n1 PB", 0xA3B4, lo_land, "PowerBomb", False),
        ("EarlySupers n1 E", 0x9522, lo_land, "Energy", False),
        ("LowerMushrooms n1 PB", 0xAA5C, lo_land, "PowerBomb", False),
        ("BelowBotwoon n1 PB (live)", 0xA5A0, lo_maridia, "PowerBomb", True),
        ("MainStreet n4 PB", 0x8DBA, lo_maridia, "PowerBomb", False),
        ("Flyway n1 E", 0xA54C, lo_land, "Energy", False),
    ]
    for label, dp, lo_f, resource, live in farm_cases:
        assert room_gym.warp(dp, lo_f)
        snap_f = room_gym.env.em.get_state()
        ses_f = room_gym.session()
        ok_f, used_f, det_f = skills.farm_kill(
            ses_f,
            resource=resource,
            target_gain=1,
            max_cycles=4,
            rom_path=rom_str,
            jobs=1,
            live_mode=live,
            deadline=time.monotonic() + 20.0,
        )
        assert ok_f and used_f > 0, f"farm_kill {label} failed: {det_f} used={used_f}"
        st_f1 = ses_f.sync_state()
        if resource == "PowerBomb":
            assert int(st_f1.power_bombs) >= 1, f"{label} did not gain PB"
        else:
            assert int(st_f1.health) > lo_f.energy, f"{label} did not gain Energy"
        if live:
            _assert_deterministic_replay(
                room_gym, snap_f, list(ses_f.frames),
                int(st_f1.room_id), (int(st_f1.samus_x), int(st_f1.samus_y)),
            )









