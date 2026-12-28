"""Unit and real-ROM tests for the Map Rando Red Tower (0xA253) solver."""

from __future__ import annotations

import ast
import dataclasses
import inspect
from pathlib import Path
import subprocess
import sys
import time
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from super_metroid import ram
from super_metroid.maprando import red_tower as rt

REPO_ROOT = Path(__file__).resolve().parents[3]
SEED5_ROM = REPO_ROOT / "roms" / "maprando" / "seed_5" / "maprando_basic_seed5.sfc"
BENCH_ROOT = REPO_ROOT / "snes" / "super_metroid" / "recordings" / "maprando_bench"

# Incoming door_ptrs into Red Tower (0xA253) on seed_5 (neighbor exit -> 0xA253 node).
_SEED5_INCOMING = {
    1: 0x9162,
    2: 0x94C2,
    3: 0xA468,
    4: 0x995A,
    5: 0x99AE,
}


# ---------------------------------------------------------------------------
# Offline unit tests (no ROM required)
# ---------------------------------------------------------------------------


def test_zero_ram_writes_static_audit() -> None:
    """Verify red_tower.py performs zero WRAM/memory writes (100% Clean inputs + read-only RAM)."""
    src = inspect.getsource(rt)
    tree = ast.parse(src)

    forbidden_calls = {
        "write_wram",
        "write_u8",
        "write_u16",
        "write_bytes",
        "set_memory",
        "set_ram",
        "poke",
        "assign",
    }
    found_forbidden: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            fn = node.func
            name = fn.attr if isinstance(fn, ast.Attribute) else (fn.id if isinstance(fn, ast.Name) else "")
            if name in forbidden_calls:
                found_forbidden.append(f"line {node.lineno}: {name}()")
        elif isinstance(node, ast.Assign):
            for tgt in node.targets:
                if isinstance(tgt, ast.Subscript):
                    seg = ast.get_source_segment(src, tgt) or ""
                    if any(tok in seg for tok in ("memory", "blocks", "wram", "get_ram")):
                        found_forbidden.append(f"line {node.lineno}: subscript write {seg}")
    assert not found_forbidden, f"Forbidden RAM write(s) in red_tower.py: {found_forbidden}"


def test_red_tower_doors_geometry_and_resolution() -> None:
    assert set(rt.RED_TOWER_DOORS.keys()) == {1, 2, 3, 4, 5}
    assert rt.RED_TOWER_DOORS[1].door_ptr == 0x902A
    assert rt.RED_TOWER_DOORS[2].door_ptr == 0x9036
    assert rt.RED_TOWER_DOORS[3].door_ptr == 0x904E
    assert rt.RED_TOWER_DOORS[4].door_ptr == 0x9042
    assert rt.RED_TOWER_DOORS[5].door_ptr == 0x901E

    # Exact node resolution.
    for nid, door in rt.RED_TOWER_DOORS.items():
        assert rt.resolve_red_tower_door(None, to_node=nid) == door
        assert rt.resolve_red_tower_door(door.pos_px) == door
        assert rt.resolve_red_tower_door((door.pos_px[0] + 12, door.pos_px[1] - 10)) == door

    # Out-of-range coordinates or missing target return None.
    assert rt.resolve_red_tower_door(None) is None
    assert rt.resolve_red_tower_door((128, 700)) is None
    assert rt.resolve_red_tower_door(None, to_node=99) is None


def test_can_handle_red_tower() -> None:
    st_rt = SimpleNamespace(room_id=rt.ROOM_RED_TOWER)
    st_other = SimpleNamespace(room_id=0x91F8)
    sess_rt = SimpleNamespace(state=st_rt)

    assert rt.can_handle_red_tower(st_rt, (248, 136), goal_kind="door")
    assert rt.can_handle_red_tower(sess_rt, None, goal_kind="door", to_node=5)
    assert rt.can_handle_red_tower(sess_rt, (8, 1160), goal_kind="door", from_node=4, lock_color="yellow")

    assert not rt.can_handle_red_tower(st_other, (248, 136), goal_kind="door")
    assert not rt.can_handle_red_tower(st_rt, (248, 136), goal_kind="item")
    assert not rt.can_handle_red_tower(st_rt, (128, 800), goal_kind="door")
    assert not rt.can_handle_red_tower(None, (248, 136), goal_kind="door")


@pytest.mark.parametrize(
    ("x", "y", "expected"),
    [
        (176, 139, "top"),
        (96, 587, "upper_shaft"),
        (48, 1163, "n1"),
        (144, 1387, "mid_shaft"),
        (48, 1675, "n2"),
        (126, 1611, "mid_junction"),
        (156, 1755, "upper_sbend"),
        (104, 1883, "lower_sbend"),
        (204, 2443, "bottom"),
    ],
)
def test_classify_zone_boundaries(x: int, y: int, expected: str) -> None:
    assert rt.classify_zone(x, y) == expected


def test_solve_red_tower_guards_and_snapshot_restore() -> None:
    class _FakeEm:
        def __init__(self) -> None:
            self.saved = b"snap-0"
            self.restored: list[bytes] = []

        def get_state(self) -> bytes:
            return self.saved

        def set_state(self, blob: bytes) -> None:
            self.restored.append(blob)

    class _FakeEnv:
        def __init__(self) -> None:
            self.em = _FakeEm()
            self._ram = bytearray(0x20000)

        def get_ram(self) -> bytearray:
            return self._ram

    def _mk_state(**overrides: Any) -> SimpleNamespace:
        base = dict(
            room_id=rt.ROOM_RED_TOWER,
            samus_x=204,
            samus_y=2443,
            health=99,
            dead=False,
            equipped_items=0,
            equipped_beams=0,
            power_bombs=0,
            super_missiles=0,
            missiles=0,
            vertical_direction=0,
            velocity_y=0,
            velocity_x=0,
            pose=0x01,
            movement_type=0x00,
            facing_right=False,
            door_def_ptr=0x9042,
        )
        base.update(overrides)
        return SimpleNamespace(**base)

    class _FakeSession:
        def __init__(self, state: Any, env: Any | None = None) -> None:
            self.env = env if env is not None else _FakeEnv()
            self.state = state
            self.frame = 7
            self.frames = [np.zeros(12, dtype=np.uint8) for _ in range(7)]

        def sync_state(self) -> Any:
            return self.state

    # 1. Missing env.
    ok, f, det = rt.solve_red_tower(SimpleNamespace(state=_mk_state()), None, to_node=5)
    assert (ok, f, det) == (False, 0, "missing_env")

    # 2. Deadline already expired.
    ok, f, det = rt.solve_red_tower(_FakeSession(_mk_state()), None, to_node=5, deadline=time.monotonic() - 1.0)
    assert (ok, f, det) == (False, 0, "deadline_exceeded")

    # 3. Unsupported goal kind / wrong room / unknown door.
    ok, f, det = rt.solve_red_tower(_FakeSession(_mk_state()), None, goal_kind="item", to_node=5)
    assert (ok, f, det) == (False, 0, "unsupported_goal_kind")

    ok, f, det = rt.solve_red_tower(_FakeSession(_mk_state(room_id=0x91F8)), None, to_node=5)
    assert (ok, f, det) == (False, 0, "wrong_room")

    ok, f, det = rt.solve_red_tower(_FakeSession(_mk_state()), (128, 800), to_node=None)
    assert (ok, f, det) == (False, 0, "unknown_red_tower_door")

    # 4. Physically impossible lower-shaft climb with zero items restores snapshot cleanly.
    sess_bare = _FakeSession(_mk_state(equipped_items=0, equipped_beams=0))
    ok, f, det = rt.solve_red_tower(sess_bare, None, to_node=5)
    assert (ok, f, det) == (False, 0, "lower_shaft_impossible_loadout")
    assert sess_bare.env.em.restored == [b"snap-0"]
    assert sess_bare.frame == 7

    # 5. LiveGuardEnv safety: _can_rollout returns False and never invokes set_state.
    from super_metroid.maprando.live import LiveGuardEnv

    guarded_env = LiveGuardEnv(_FakeEnv())
    sess_live = _FakeSession(_mk_state(equipped_items=0, equipped_beams=0), env=guarded_env)
    assert not rt._can_rollout(sess_live)
    ok, f, det = rt.solve_red_tower(sess_live, None, to_node=5)
    assert (ok, f, det) == (False, 0, "lower_shaft_impossible_loadout")


# ---------------------------------------------------------------------------
# Real ROM tests (marked @pytest.mark.rom)
# ---------------------------------------------------------------------------


def _run_case_dir_subprocess(case_dir: Path) -> list[dict[str, Any]]:
    """Replay all A253_*.npz cases in ``case_dir`` inside a fresh subprocess.

    Fastcore caches one ROM image per process, so isolating each seed ROM in a
    subprocess allows testing all four benchmark ROMs inside one pytest run.
    """
    script = """
import json, sys, time
from pathlib import Path
from super_metroid.dev.common import make_maprando_env
from super_metroid.maprando import ledger, runner, red_tower as rt

d = Path(sys.argv[1])
cases = ledger.load_cases(sorted(d.glob("A253_*.npz")))
env = make_maprando_env(cases[0].meta["rom"], skip_dsp=True)
sess = runner.MapRandoSession(env)
out = []
for c in cases:
    env.em.set_state(c.state)
    sess.frame = 0
    sess.sync_state()
    hp0 = int(sess.state.health)
    t0 = time.monotonic()
    ok, frames, det = rt.solve_red_tower(
        sess,
        c.meta.get("target_px"),
        to_node=c.meta.get("to_node"),
        from_node=c.meta.get("from_node"),
        lock_color=c.meta.get("lock_color"),
        deadline=t0 + 25.0,
    )
    dt = time.monotonic() - t0
    out.append({
        "case": c.path.name,
        "from_node": c.meta.get("from_node"),
        "to_node": c.meta.get("to_node"),
        "ok": bool(ok),
        "frames": int(frames),
        "hp0": hp0,
        "hp1": int(sess.state.health),
        "dmg": max(0, hp0 - int(sess.state.health)),
        "room_id": int(sess.state.room_id),
        "door_ptr": int(sess.state.door_def_ptr),
        "wall_s": round(dt, 3),
        "detail": det,
    })
env.close()
print(json.dumps(out))
"""
    raw = subprocess.check_output([sys.executable, "-c", script, str(case_dir)], text=True)
    import json

    return json.loads(raw.strip().splitlines()[-1])


@pytest.mark.rom
def test_rom_room_gym_loadouts_and_edges() -> None:
    """Verify Red Tower traversal via RoomGym across all 9 loadouts & key directed edges."""
    if not SEED5_ROM.exists():
        pytest.skip(f"Missing seed_5 ROM: {SEED5_ROM}")

    from super_metroid.maprando import gym, runner

    rg = gym.RoomGym(SEED5_ROM)
    try:
        sess = runner.MapRandoSession(rg.env)
        loadouts = {
            "start": gym.LOADOUTS["start"],
            "morph": gym.LOADOUTS["morph"],
            "early": gym.LOADOUTS["early"],
            "ice": gym.LOADOUTS["ice"],
            "speed": gym.LOADOUTS["speed"],
            "suitless": gym.LOADOUTS["suitless"],
            "space": gym.LOADOUTS["space"],
            "hijump": dataclasses.replace(gym.LOADOUTS["early"], items=("Morph", "Bombs", "HiJump"), beams=()),
            "full": gym.LOADOUTS["full"],
        }
        # Representative matrix covering every vertical/horizontal/PB/drop/loadout mechanism.
        matrix: dict[str, list[tuple[int, int]]] = {
            "start": [(3, 4), (4, 3), (5, 1), (5, 3), (1, 4)],
            "morph": [(4, 1), (3, 1), (5, 3)],
            "early": [(4, 5), (3, 2), (2, 3), (1, 5), (5, 2)],
            "ice": [(4, 5), (3, 1), (4, 2), (2, 5), (1, 5)],
            "speed": [(4, 5), (3, 5), (1, 5)],
            "suitless": [(4, 5), (3, 2), (1, 5)],
            "space": [(4, 5), (3, 5), (2, 5), (1, 5), (5, 4)],
            "hijump": [(4, 5), (3, 1), (1, 5)],
            "full": [(4, 5), (3, 5), (2, 5), (1, 5), (5, 1), (5, 2), (5, 3), (1, 2)],
        }
        failures: list[str] = []
        for lname, edges in matrix.items():
            lo = loadouts[lname]
            for fn, tn in edges:
                rg.warp(_SEED5_INCOMING[fn], lo)
                sess.frame = 0
                sess.sync_state()
                t0 = time.monotonic()
                ok, frames, det = rt.solve_red_tower(
                    sess, None, to_node=tn, from_node=fn, deadline=t0 + 25.0,
                )
                dt = time.monotonic() - t0
                want_ptr = rt.RED_TOWER_DOORS[tn].door_ptr
                if (
                    not ok
                    or int(sess.state.room_id) == rt.ROOM_RED_TOWER
                    or int(sess.state.door_def_ptr) != want_ptr
                    or int(sess.state.health) <= 0
                ):
                    failures.append(
                        f"{lname} n{fn}->n{tn}: ok={ok} det={det} f={frames} "
                        f"room=0x{int(sess.state.room_id):04X} ptr=0x{int(sess.state.door_def_ptr):04X} "
                        f"hp={int(sess.state.health)} wall={dt:.2f}s"
                    )
        assert not failures, "RoomGym Red Tower failures:\n" + "\n".join(failures)

        # Verify physically impossible zero-item bottom climb fails fast & restores snapshot cleanly.
        rg.warp(_SEED5_INCOMING[4], gym.LOADOUTS["start"])
        sess.frame = 0
        sess.sync_state()
        x0, y0, hp0 = int(sess.state.samus_x), int(sess.state.samus_y), int(sess.state.health)
        ok_imp, frames_imp, det_imp = rt.solve_red_tower(sess, None, to_node=5, from_node=4)
        assert not ok_imp
        assert frames_imp == 0
        assert det_imp == "lower_shaft_impossible_loadout"
        assert (int(sess.state.samus_x), int(sess.state.samus_y), int(sess.state.health)) == (x0, y0, hp0)
    finally:
        rg.env.close()


@pytest.mark.rom
@pytest.mark.parametrize(
    ("rel_dir", "expected_count"),
    [
        ("blind_m7_s34_38_w20/seed_37/run.cases", 1),
        ("blind_m9_s44_48_w22/seed_46/run.cases", 9),
        ("blind_m9_s44_48_w22/seed_48/run.cases", 8),
        ("walls_2026-12-26/seed3/run.cases", 5),
    ],
)
def test_rom_replay_all_23_real_failure_cases(rel_dir: str, expected_count: int) -> None:
    """Replay all 23 recorded real Red Tower failure .npz cases — require 100% pass & fast wall time."""
    case_dir = BENCH_ROOT / rel_dir
    if not case_dir.exists() or not list(case_dir.glob("A253_*.npz")):
        pytest.skip(f"Missing recorded cases dir: {case_dir}")

    results = _run_case_dir_subprocess(case_dir)
    assert len(results) == expected_count
    failed = [r for r in results if not r["ok"] or r["room_id"] == rt.ROOM_RED_TOWER or r["hp1"] <= 0]
    assert not failed, f"Failed cases in {rel_dir}: {failed}"
    slow = [r for r in results if r["wall_s"] > 15.0]
    assert not slow, f"Slow cases (>15s) in {rel_dir}: {slow}"
