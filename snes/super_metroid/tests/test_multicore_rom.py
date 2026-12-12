"""ROM integration tests for multi-core libretro backends and native FPS recording."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from retro_harness.cores import NTSC_SNES_FPS, inspect_cores
from super_metroid.paths import SHARED_ROM

REPO_ROOT = Path(__file__).resolve().parents[3]


def _sub_env() -> dict[str, str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = f"{REPO_ROOT}{os.pathsep}{REPO_ROOT / 'snes'}"
    return env


def _available_libretro_ids() -> list[str]:
    return [r["id"] for r in inspect_cores() if r["kind"] == "libretro" and r["available"]]


@pytest.mark.rom
@pytest.mark.parametrize("backend", ["bsnes", "mesen_s", "snes9x_libretro", "smedit_snes9x"])
def test_libretro_core_boot_determinism_and_trace(backend: str, tmp_path: Path) -> None:
    if not SHARED_ROM.is_file():
        pytest.skip("vanilla ROM required")
    if backend not in _available_libretro_ids():
        pytest.skip(f"libretro core {backend!r} not installed on this host")

    # Run each core in an isolated subprocess (one libretro core per process).
    code = f"""
import numpy as np
from pathlib import Path
from retro_harness.cores import detect_state_backend, tag_state
from super_metroid.dev.common import make_dev_env, state_backend
from super_metroid.ram import parse_env_state

env = make_dev_env(backend={backend!r}, rom_path={str(SHARED_ROM)!r}, render=True, audio=True)
try:
    obs0, _ = env.reset()
    idle = np.zeros(12, dtype=np.int8)
    for _ in range(30):
        obs, *_ = env.step(idle)
    assert obs is not None and obs.ndim == 3 and obs.shape[2] == 3
    assert 59.5 < env.em.get_screen_rate() < 60.5
    assert env.em.get_audio_rate() > 30000

    snap = env.em.get_state()
    assert state_backend(snap) == {backend!r}

    # Cross-core envelope must fail closed.
    bad = tag_state("other_core", b"1234")
    try:
        env.em.set_state(bad)
        raise AssertionError("expected ValueError on wrong backend state")
    except ValueError:
        pass

    for _ in range(15):
        env.step(idle)
    st_a = parse_env_state(env, frame=45)
    wram_a = bytes(env.wram)

    env.em.set_state(snap)
    for _ in range(15):
        env.step(idle)
    st_b = parse_env_state(env, frame=45)
    wram_b = bytes(env.wram)

    assert wram_a == wram_b
    assert st_a.room_id == st_b.room_id and st_a.game_state == st_b.game_state
finally:
    env.close()
"""
    res = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=_sub_env())
    assert res.returncode == 0, f"{backend} failed:\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"


@pytest.mark.rom
def test_mesen_s_search_env_state_slots_and_rollout() -> None:
    if not SHARED_ROM.is_file() or "mesen_s" not in _available_libretro_ids():
        pytest.skip("vanilla ROM and mesen_s core required")

    code = f"""
import ctypes, numpy as np
from retro_harness.cores import raw_state_size
from retro_harness.fastcore import StateSlots
from super_metroid.dev.common import make_search_env

env = make_search_env(backend="mesen_s", rom_path={str(SHARED_ROM)!r})
try:
    env.reset()
    for _ in range(20):
        env.em.step_mask(0)
    snap = env.em.get_state()
    slots = StateSlots.create(raw_state_size(snap), 2)
    try:
        slots.put(0, snap)
        slots.load(env, 0)
        for _ in range(10):
            env.em.step_mask(0)
        wram_a = bytes(env.wram)
        slots.load(env, 0)
        addrs = np.array([0x05B6, 0x05E5, 0x0998], dtype=np.uint32)
        masks = np.array([0], dtype=np.uint16)
        out = np.zeros((10, 3), dtype=np.uint16)
        assert env.em.rollout_u16(
            slots.base, masks.ctypes.data, 1, 10, addrs.ctypes.data, 3, out.ctypes.data
        )
        assert bytes(env.wram) == wram_a
        assert int(out[-1, 0]) == (wram_a[0x05B6] | (wram_a[0x05B7] << 8))
    finally:
        slots.close()
finally:
    env.close()
"""
    res = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=_sub_env())
    assert res.returncode == 0, f"mesen_s rollout failed:\n{res.stdout}\n{res.stderr}"


@pytest.mark.rom
def test_native_fps_video_capture_without_audio_rescaling(tmp_path: Path) -> None:
    if not SHARED_ROM.is_file() or "mesen_s" not in _available_libretro_ids():
        pytest.skip("vanilla ROM and mesen_s core required")

    out_mp4 = tmp_path / "native_ntsc.mp4"
    code = f"""
import numpy as np
from pathlib import Path
from retro_harness.cores import NTSC_SNES_FPS
from retro_harness.video import FrameVideoWriter
from super_metroid.dev.common import make_dev_env

env = make_dev_env(backend="mesen_s", rom_path={str(SHARED_ROM)!r}, render=True, audio=True)
try:
    env.reset()
    idle = np.zeros(12, dtype=np.int8)
    obs, *_ = env.step(idle)
    h, w = obs.shape[:2]
    writer = FrameVideoWriter(
        Path({str(out_mp4)!r}),
        width=w,
        height=h,
        fps=NTSC_SNES_FPS,
        scale=1,
        preset="ultrafast",
        audio_rate=env.em.get_audio_rate(),
    )
    writer.write(obs, audio=env.em.get_audio(), action=idle, frame_index=0)
    for i in range(1, 30):
        obs, *_ = env.step(idle)
        writer.write(obs, audio=env.em.get_audio(), action=idle, frame_index=i)
    path = writer.close()
    assert path.is_file() and path.stat().st_size > 1000
finally:
    env.close()
"""
    res = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=_sub_env())
    assert res.returncode == 0, f"native fps video failed:\n{res.stdout}\n{res.stderr}"
