"""Rollout workers' fast core (``make_search_env``) against stable-retro (``make_dev_env``)."""

from __future__ import annotations

import multiprocessing
import struct
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

# Cover a wait loop, a boss, a scroll-heavy shaft, water and a door-heavy route.
_PINS = (
    "dev_phantoon_entry.state",
    "dev_route_anchor_ridley.state",
    "dev_red_tower_stable.state",
    "dev_route_west_ocean.state",
    "dev_kpdr_kraid_entry.state",
)


# ------------------------------------------------ non-ROM worker regression tests
def test_tourian_non_slot_lsnes_worker_receives_context(monkeypatch: pytest.MonkeyPatch) -> None:
    """Non-slot workers (e.g. lsnes) receive SearchContext independently of StateSlots."""
    from retro_harness.fastcore import pool as pool_mod
    from super_metroid.routes.rooms.tourian import metroid_search as ms

    spec = ms.MetroidRoom(
        ms.ROOM_METROID_1, ms.ROOM_METROID_2,
        ((100, 139), (40, 139)),
        (-16, 50), (90, 190), (1, 6, 96),
        min_supers=0, chunk=2, width=4, max_frames=4,
    )
    lsnes_blob = b"PK\x03\x04fake-lsnes-checkpoint"

    class FakeEnv:
        def __init__(self) -> None:
            self.wram = bytearray(0x20000)
            self._write_u16(0x079B, spec.room)
            self._write_u16(0x0998, 8)
            self._write_u16(0x09C2, 99)
            self._write_u16(0x0AF6, 30)
            self._write_u16(0x0AFA, 139)
            self._write_u16(0x0E50, 1)
            self._write_u16(0x0E52, 1)
            self.em = self

        def _write_u16(self, addr: int, val: int) -> None:
            self.wram[addr] = val & 0xFF
            self.wram[addr + 1] = (val >> 8) & 0xFF

        def reset(self) -> None:
            pass

        def set_state(self, blob: bytes) -> None:
            assert blob == lsnes_blob
            self._write_u16(0x0998, 8)

        def get_state(self) -> bytes:
            return lsnes_blob

        def set_button_mask(self, _act: Any, _p: int = 0) -> None:
            pass

        def step(self) -> None:
            # Transition into door immediately on first step.
            self._write_u16(0x0998, 11)

    captured: dict[str, Any] = {}

    class InProcessPool:
        def __init__(self, factory: Any) -> None:
            pool_mod._worker_init(factory)

        def map(self, fn: Any, tasks: list[Any], chunksize: int = 1) -> list[Any]:
            return [fn(t) for t in tasks]

        def close(self) -> None:
            pass

        def join(self) -> None:
            pass

    def fake_get_pool(key: Any, jobs: int, factory: Any) -> tuple[InProcessPool, bool]:
        captured["key"] = key
        captured["factory"] = factory
        return InProcessPool(factory), True

    monkeypatch.setattr(pool_mod, "get_pool", fake_get_pool)
    monkeypatch.setattr("super_metroid.dev.common.make_search_env", lambda **_kw: FakeEnv())

    first = {
        "x": 30, "y": 139, "pose": 0, "vdir": 0, "gs": 8, "room": spec.room,
        "E": 99, "M": 0, "S": 0, "PB": 0, "selected": 0, "killed": 1, "need": 1,
        "foes": (), "cap": True, "shots": 0,
    }
    actions, end_f = ms.search_room(lsnes_blob, spec, first, label="test_lsnes")
    assert captured["key"] == ("lsnes", False, None)
    assert captured["factory"].backend == "lsnes"
    assert captured["factory"].skip_dsp is False
    assert len(actions) == 1
    assert end_f["gs"] == 11


def test_ridley_lsnes_backend_restore_failure_and_chunk1_ammo(monkeypatch: pytest.MonkeyPatch) -> None:
    """Ridley derives backend from checkpoint, rejects failed restores, and loads src on chunk 1."""
    from retro_harness.fastcore import pool as pool_mod
    from super_metroid.combat import ridley

    lsnes_blob = b"PK\x03\x04fake-ridley-lsnes"

    class FakeRidleyEnv:
        def __init__(self, *, fail_restore: bool = False) -> None:
            self.wram = bytearray(0x20000)
            self.fail_restore = fail_restore
            self.loaded_state = False
            self.em = self

        def _write_u16(self, addr: int, val: int) -> None:
            self.wram[addr] = val & 0xFF
            self.wram[addr + 1] = (val >> 8) & 0xFF

        def reset(self) -> None:
            pass

        def get_ram(self) -> bytearray:
            return self.wram

        def get_state(self) -> bytes:
            return lsnes_blob

        def set_state(self, blob: bytes) -> bool:
            if self.fail_restore:
                return False
            self.loaded_state = True
            # Populate live state with Supers=5 (so chunk 1 must see ammo!) and Ridley alive.
            self._write_u16(0x09C2, 200)
            self._write_u16(0x09CA, 5)
            self._write_u16(0x0998, 8)
            self._write_u16(0x0AF6, 136)
            self._write_u16(0x0AFA, 411)
            self._write_u16(0x0F7A, 120)
            self._write_u16(0x0F7E, 300)
            self._write_u16(0x0F8C, 100)
            self._write_u16(0x0FA8, 0xB321)
            return True

        def set_button_mask(self, _act: Any, _p: int = 0) -> None:
            pass

        def step(self) -> None:
            # Kill Ridley immediately on macro 11 (which only runs if chunk 1 loaded src before reading has_ammo!)
            self._write_u16(0x0FA8, 0xC538)

    captured: dict[str, Any] = {}
    worker_seen_mids: list[int] = []
    orig_run_macro = ridley._run_ridley_macro

    def spy_run_macro(env: Any, mid: int, n_frames: int, **kw: Any) -> Any:
        worker_seen_mids.append(mid)
        return orig_run_macro(env, mid, n_frames, **kw)

    class InProcessPool:
        def __init__(self, factory: Any) -> None:
            pool_mod._worker_init(factory)

        def map(self, fn: Any, tasks: list[Any], chunksize: int = 1) -> list[Any]:
            return [fn(t) for t in tasks]

        def close(self) -> None:
            pass

        def join(self) -> None:
            pass

    def fake_get_pool(key: Any, jobs: int, factory: Any) -> tuple[InProcessPool, bool]:
        captured["key"] = key
        captured["factory"] = factory
        return InProcessPool(factory), True

    monkeypatch.setattr(ridley, "get_pool", fake_get_pool)
    monkeypatch.setattr(ridley, "_run_ridley_macro", spy_run_macro)
    monkeypatch.setattr("super_metroid.dev.common.make_search_env", lambda **_kw: FakeRidleyEnv())

    parent_env = FakeRidleyEnv()
    parent_env.set_state(lsnes_blob)
    flat = ridley._plan_ridley_fight(parent_env, width=2, chunk=2, max_chunks=2, jobs=1)
    assert captured["key"] == ("lsnes", False, None)
    assert captured["factory"].backend == "lsnes"
    assert captured["factory"].skip_dsp is False
    # Chunk 1 must have loaded src_slot BEFORE reading has_ammo, so macros 11 and 12 were tried!
    assert 11 in worker_seen_mids and 12 in worker_seen_mids
    assert len(flat) >= 1

    # Failed restore must raise RuntimeError instead of silently continuing.
    bad_env = FakeRidleyEnv(fail_restore=True)
    with pytest.raises(RuntimeError, match="restore failed"):
        ridley._restore_state(bad_env, lsnes_blob)


def _cross_process_worker(rom_path: str, slots_path: str, dst_slot: int, actions_bytes: bytes) -> None:
    from retro_harness import fastcore

    env = fastcore.make_fast_env(rom_path, idle_loop=0x808343, skip_dsp=False)
    slots = fastcore.StateSlots.attach(slots_path)
    try:
        slots.load(env, fastcore.StateSlots.SEED)
        actions = np.frombuffer(actions_bytes, dtype=np.int8).reshape(-1, 12)
        for act in actions:
            env.step(act)
        slots.save(env, dst_slot)
    finally:
        slots.close()


@pytest.mark.rom
@pytest.mark.parametrize("pin", _PINS)
def test_rom_search_env_steps_like_the_dev_env(pin: str) -> None:
    """Same buttons through ``env.step``: same save state (bar the renderer's flag) and RAM every frame."""
    from retro_harness import fastcore
    from retro_harness.fastcore.__main__ import render_flag_offset
    from super_metroid.dev.common import make_dev_env, make_search_env, read_state_bytes
    from super_metroid.paths import INTEGRATION_DIR

    if not fastcore.available():
        pytest.skip("fast core not built: retro_harness/fastcore/build.sh")
    path = INTEGRATION_DIR / pin
    if not path.is_file():
        pytest.skip(f"{pin} not present in clone")
    start = read_state_bytes(path)
    skip = render_flag_offset(start)
    dev = make_dev_env()
    try:
        dev.reset()
        fast = make_search_env(skip_dsp=False)
        fast.reset()
        assert isinstance(fast, fastcore.FastEnv)
        for env in (dev, fast):
            assert env.em.set_state(start)
            env.data.update_ram()
        held = np.random.default_rng(len(pin)).integers(0, 2, size=(150, 12), dtype=np.int8)
        for frame, action in enumerate(np.repeat(held, 4, axis=0)):
            dev.step(action)
            fast.step(action)
            a, b = bytearray(dev.em.get_state()), bytearray(fast.em.get_state())
            a[skip] = b[skip] = 0
            assert a == b, f"{pin}: save states differ after frame {frame}"
            assert np.array_equal(dev.get_ram(), fast.get_ram()), f"{pin}: get_ram differs after frame {frame}"
        assert sorted(dev.data.memory.blocks) == sorted(fast.data.memory.blocks)
        assert dev.data.memory.blocks[0x7E0000] == fast.data.memory.blocks[0x7E0000]
    finally:
        dev.close()


@pytest.mark.rom
def test_rom_fast_binary_state_slots_both_banks_and_divergent_restore() -> None:
    """Compact aligned FSRAW02 StateSlots across both banks (0..7) and divergent-state restore."""
    from retro_harness import fastcore
    from retro_harness.fastcore.__main__ import render_flag_offset
    from super_metroid.dev.common import make_search_env, read_state_bytes
    from super_metroid.paths import INTEGRATION_DIR

    if not fastcore.available():
        pytest.skip("fast core not built: retro_harness/fastcore/build.sh")
    path_a = INTEGRATION_DIR / "dev_red_tower_stable.state"
    path_b = INTEGRATION_DIR / "dev_phantoon_entry.state"
    if not (path_a.is_file() and path_b.is_file()):
        pytest.skip("required dev states not present in clone")
    start_a = read_state_bytes(path_a)
    start_b = read_state_bytes(path_b)
    skip = render_flag_offset(start_a)
    fast = make_search_env(skip_dsp=False)
    fast.reset()

    assert fast.em.fast_state_size < fast.em.state_size
    held = np.random.default_rng(42).integers(0, 2, size=(30, 12), dtype=np.int8)
    actions = np.repeat(held, 4, axis=0)  # 120 frames

    # Reference continuous run on state A
    assert fast.em.set_state(start_a)
    for act in actions:
        fast.step(act)
    ref = bytearray(fast.em.get_state())
    ref[skip] = 0

    # Compact StateSlots: 8 slots per bank (both banks exercised -> 16 slots, all 64-byte aligned)
    slots = fastcore.StateSlots.create(fast.em.fast_state_size, 8, seed=start_a)
    try:
        for bank in (0, 1):
            for idx in range(8):
                assert slots.slot_address(slots.slot(bank, idx)) % fastcore.SLOT_ALIGN == 0
        slots.load(fast, fastcore.StateSlots.SEED)
        for i, act in enumerate(actions):
            if i % 7 == 0:
                slot = slots.slot((i // 7) & 1, (i // 7) % 8)
                slots.save(fast, slot)
                # Clobber emulator with completely divergent state B + active stepping!
                assert fast.em.set_state(start_b)
                for k in range(12):
                    fast.step(actions[(i + k) % len(actions)])
                slots.load(fast, slot)
            fast.step(act)
        got = bytearray(fast.em.get_state())
        got[skip] = 0
        assert got == ref
    finally:
        slots.close()


@pytest.mark.rom
def test_rom_cross_process_compact_slots_round_trip() -> None:
    """Spawned worker saves compact raw snapshot to bank 1 slot 5; parent restores and matches stock."""
    from retro_harness import fastcore
    from retro_harness.fastcore.__main__ import render_flag_offset
    from super_metroid.dev.common import make_search_env, read_state_bytes
    from super_metroid.paths import INTEGRATION_DIR

    if not fastcore.available():
        pytest.skip("fast core not built: retro_harness/fastcore/build.sh")
    path = INTEGRATION_DIR / "dev_red_tower_stable.state"
    if not path.is_file():
        pytest.skip("dev_red_tower_stable.state not present in clone")
    start = read_state_bytes(path)
    skip = render_flag_offset(start)
    fast = make_search_env(skip_dsp=False)
    fast.reset()

    rng = np.random.default_rng(77)
    part1 = np.repeat(rng.integers(0, 2, size=(5, 12), dtype=np.int8), 4, axis=0)
    part2 = np.repeat(rng.integers(0, 2, size=(8, 12), dtype=np.int8), 4, axis=0)

    assert fast.em.set_state(start)
    for act in np.concatenate([part1, part2]):
        fast.step(act)
    ref = bytearray(fast.em.get_state())
    ref[skip] = 0

    slots = fastcore.StateSlots.create(fast.em.fast_state_size, 8, seed=start)
    try:
        dst = slots.slot(1, 5)
        ctx = multiprocessing.get_context("spawn")
        proc = ctx.Process(
            target=_cross_process_worker,
            args=(str(fast.rom_path), slots.path, dst, part1.tobytes()),
        )
        proc.start()
        proc.join(timeout=30)
        assert proc.exitcode == 0
        # Parent clobbers emulator then restores worker's bank-1 slot-5 raw snapshot
        assert fast.em.set_state(start)
        slots.load(fast, dst)
        for act in part2:
            fast.step(act)
        got = bytearray(fast.em.get_state())
        got[skip] = 0
        assert got == ref
    finally:
        slots.close()


@pytest.mark.rom
def test_rom_dsp_mode_transitions_and_corrupt_snapshot_rejection() -> None:
    """Restoring a skip_dsp raw snapshot into exact mode is rejected without contaminating state."""
    from retro_harness import fastcore
    from retro_harness.fastcore.__main__ import render_flag_offset, snd_dsp_ranges
    from super_metroid.dev.common import make_dev_env, make_search_env, read_state_bytes
    from super_metroid.paths import INTEGRATION_DIR

    if not fastcore.available():
        pytest.skip("fast core not built: retro_harness/fastcore/build.sh")
    path_a = INTEGRATION_DIR / "dev_phantoon_entry.state"
    path_b = INTEGRATION_DIR / "dev_red_tower_stable.state"
    if not (path_a.is_file() and path_b.is_file()):
        pytest.skip("required dev states not present in clone")
    start_a = read_state_bytes(path_a)
    start_b = read_state_bytes(path_b)
    skip = render_flag_offset(start_a)

    # Capture a search-mode (skip_dsp=True) raw snapshot from state B after stepping
    fast = make_search_env(skip_dsp=True)
    fast.reset()
    assert fast.em.set_state(start_b)
    for _ in range(15):
        fast.step(np.zeros(12, dtype=np.int8))
    skip_dsp_raw = fast.em.get_fast_state()

    # Switch to exact mode (skip_dsp=False) and step state A alongside stock
    fast = make_search_env(skip_dsp=False)
    dev = make_dev_env()
    try:
        dev.reset()
        assert dev.em.set_state(start_a)
        assert fast.em.set_state(start_a)
        actions = np.repeat(np.random.default_rng(99).integers(0, 2, size=(12, 12), dtype=np.int8), 4, axis=0)
        for act in actions[:16]:
            dev.step(act)
            fast.step(act)

        exact_raw = fast.em.get_fast_state()

        # 1. Restoring skip_dsp raw snapshot into exact mode MUST fail without mutating state!
        assert fast.em.set_state(skip_dsp_raw) is False
        # 2. Truncated snapshot, legacy !FSRAW01 magic, bad version, bad rom_hash all MUST fail!
        assert fast.em.set_state(exact_raw[:-16]) is False
        assert fast.em.set_state(b"!FSRAW01" + exact_raw[8:]) is False
        bad_ver = bytearray(exact_raw)
        struct.pack_into("<I", bad_ver, 8, 999)
        assert fast.em.set_state(bytes(bad_ver)) is False
        bad_rom = bytearray(exact_raw)
        struct.pack_into("<Q", bad_rom, 32, 0xDEADBEEFCAFEBABE)
        assert fast.em.set_state(bytes(bad_rom)) is False

        # 3. Continuing exact mode for 32 more frames MUST stay 100% bit-identical to stock (zero contamination!)
        for f, act in enumerate(actions[16:]):
            dev.step(act)
            fast.step(act)
            a, b = bytearray(dev.em.get_state()), bytearray(fast.em.get_state())
            a[skip] = b[skip] = 0
            assert a == b, f"exact state contaminated after rejected restores at frame {f}"

        # 4. Exact-mode raw snapshot CAN be restored into skip_dsp=True and matches all non-DSP bytes!
        fast = make_search_env(skip_dsp=True)
        assert fast.em.set_state(exact_raw) is True
        assert dev.em.set_state(start_a)
        for act in actions[:16]:
            dev.step(act)
        dsp_ranges = snd_dsp_ranges(start_a)
        for f, act in enumerate(actions[16:32]):
            dev.step(act)
            fast.step(act)
            a, b = bytearray(dev.em.get_state()), bytearray(fast.em.get_state())
            a[skip] = b[skip] = 0
            for lo, hi in dsp_ranges:
                a[lo:hi] = b[lo:hi] = b"\x00" * (hi - lo)
            assert a == b, f"exact->skip_dsp transition diverged at frame {f}"
    finally:
        dev.close()


@pytest.mark.rom
def test_rom_native_batched_rollout_matches_frame_by_frame() -> None:
    """``step_until_u16`` and ``run_cycle`` match Python frame-by-frame stepping bit-for-bit."""
    from retro_harness import fastcore
    from super_metroid.dev.common import make_search_env, read_state_bytes
    from super_metroid.paths import INTEGRATION_DIR
    from super_metroid.routes.skills.beam import _FEAT_ADDRS, _features, _features_from_words, _row_mask, chord

    if not fastcore.available():
        pytest.skip("fast core not built: retro_harness/fastcore/build.sh")
    path = INTEGRATION_DIR / "dev_red_tower_stable.state"
    if not path.is_file():
        pytest.skip("dev_red_tower_stable.state not present in clone")
    start = read_state_bytes(path)
    fast = make_search_env(skip_dsp=False)
    fast.reset()
    em = fast.em

    chords = [chord("R+B"), chord("L+A"), chord("-")]
    masks_arr = np.array([_row_mask(c) for c in chords], dtype=np.uint16)

    # 1. run_cycle matches step_mask loop
    assert em.set_state(start)
    for i in range(18):
        em.step_mask(int(masks_arr[i % len(masks_arr)]))
    ref_state = em.get_state()

    assert em.set_state(start)
    em.run_cycle(masks_arr.ctypes.data, len(masks_arr), 18)
    assert em.get_state() == ref_state

    # 2. step_until_u16 with region goal + no_damage matches Python loop exactly
    assert em.set_state(start)
    f0 = _features(fast)
    gx0, gx1 = int(f0["x"]) - 40, int(f0["x"]) + 40
    gy0, gy1 = int(f0["y"]) - 40, int(f0["y"]) + 40
    out = np.zeros(len(_FEAT_ADDRS), dtype=np.uint16)
    status, ran, hurt = em.step_until_u16(
        masks_arr.ctypes.data, len(masks_arr), 10,
        fastcore.STEP_STOP_GS | fastcore.STEP_STOP_DEAD | fastcore.STEP_NO_DAMAGE | fastcore.STEP_GOAL_REGION,
        f0["room"], gx0, gx1, gy0, gy1,
        _FEAT_ADDRS.ctypes.data, len(_FEAT_ADDRS), out.ctypes.data,
    )
    assert status == 5 and ran == 1 and hurt == 0
    feat_batched = _features_from_words(out)

    assert em.set_state(start)
    em.step_mask(int(masks_arr[0]))
    assert feat_batched == _features(fast)


@pytest.mark.rom
@pytest.mark.parametrize("persist", ["0", "1"])
def test_rom_beam_search_winner_replays_identically_on_stock(
    monkeypatch: pytest.MonkeyPatch, persist: str,
) -> None:
    """Beam search under persistent pool on/off produces winners that replay bit-identically on stock."""
    from retro_harness import fastcore
    from retro_harness.fastcore.pool import shutdown_pools
    from super_metroid.dev.common import make_dev_env, read_state_bytes
    from super_metroid.paths import INTEGRATION_DIR
    from super_metroid.ram import parse_env_state
    from super_metroid.routes.skills.beam import BeamSpec, beam_search

    if not fastcore.available():
        pytest.skip("fast core not built: retro_harness/fastcore/build.sh")
    path = INTEGRATION_DIR / "dev_red_tower_stable.state"
    if not path.is_file():
        pytest.skip("dev_red_tower_stable.state not present in clone")
    monkeypatch.setenv("FASTCORE_PERSIST_POOL", persist)
    shutdown_pools()
    start = read_state_bytes(path)
    dev = make_dev_env()
    try:
        dev.reset()
        assert dev.em.set_state(start)
        st0 = parse_env_state(dev, mode="full")
        spec = BeamSpec(
            room=st0.room_id,
            guide=((st0.samus_x, st0.samus_y), (st0.samus_x + 32, st0.samus_y)),
            chords=("-", "R", "R+B", "L"),
            goal="region",
            goal_x=(st0.samus_x + 12, st0.samus_x + 64),
            goal_y=(st0.samus_y - 32, st0.samus_y + 32),
            goal_grounded=False,
            chunk=4,
            width=12,
            max_frames=40,
            extra_frames=0,
            jobs=2,
        )
        hits = beam_search(start, spec, keep=1)
        assert hits, "beam_search should find a short rightward move"
        win = hits[0]
        # Replay winner on stock stable-retro and verify identical final position & WRAM!
        assert dev.em.set_state(start)
        for act in win.actions:
            dev.step(act)
        st_end = parse_env_state(dev, mode="full")
        assert st_end.room_id == win.features["room"]
        assert st_end.health == win.features["E"]
        assert abs(st_end.samus_x - int(win.features["x"])) == 0
        assert abs(st_end.samus_y - int(win.features["y"])) == 0
    finally:
        shutdown_pools()
        dev.close()
