"""Fast core plumbing that needs no ROM: shared state slots and the button mask."""

from __future__ import annotations

import ctypes
import os

import numpy as np
import pytest

from retro_harness.fastcore import FastEmulator, FastEnv, SLOT_ALIGN, SRAM_SIZE, StateSlots, WRAM_SIZE


class _BytesEmulator:
    """The stable-retro ``em`` interface: states as bytes, no addresses."""

    def __init__(self) -> None:
        self.state = b""

    def set_state(self, blob: bytes) -> bool:
        self.state = bytes(blob)
        return True

    def get_state(self) -> bytes:
        return self.state


class _Env:
    def __init__(self) -> None:
        self.em = _BytesEmulator()


def test_state_slots_round_trip_through_a_worker_view() -> None:
    owner = StateSlots.create(8, 3)
    try:
        assert (owner.size, owner.count) == (8, 3)
        assert owner.slot(1, 2) == 5
        owner.put(owner.slot(0, 1), b"parent-1")
        worker = StateSlots.attach(owner.path)
        assert StateSlots.attach(owner.path) is worker
        assert (worker.size, worker.count) == (8, 3)
        env = _Env()
        worker.load(env, 1)
        assert env.em.state == b"parent-1"
        env.em.state = b"child-04"
        worker.save(env, worker.slot(1, 1))
        worker.copy(4, 0)
        assert bytes(owner.mm[0:8]) == b"child-04"
        worker.close()
        worker.close()  # idempotent
    finally:
        owner.close()
    assert not os.path.exists(owner.path)


def test_create_removes_files_left_by_dead_processes() -> None:
    owner = StateSlots.create(4, 1)
    stale = owner.path.replace(f"fastcore-{os.getpid()}-", "fastcore-999999999-")
    try:
        with open(stale, "wb") as out:
            out.write(b"\0" * 8)
        again = StateSlots.create(4, 1)
        again.close()
        assert not os.path.exists(stale)
        assert os.path.exists(owner.path)  # a live process keeps its file
    finally:
        owner.close()
        if os.path.exists(stale):
            os.unlink(stale)


def test_button_mask_is_one_bit_per_pressed_button() -> None:
    sent: list[tuple[int, int]] = []

    class Lib:
        def fs_state_size(self) -> int:
            return 1

        def fs_set_buttons(self, player: int, bits: int) -> None:
            sent.append((player, bits))

    em = FastEmulator(Lib())  # type: ignore[arg-type]
    row = np.zeros(12, dtype=np.int8)
    row[[0, 7, 11]] = 1
    em.set_button_mask(row, 0)
    em.set_button_mask(row, 0)  # cached
    em.set_button_mask(np.zeros(12, dtype=np.int8), 1)
    assert sent == [(0, 0x881), (0, 0x881), (1, 0)]


def test_fast_env_step_and_get_ram_match_blocks() -> None:
    import ctypes
    from retro_harness.fastcore import FastEnv, SRAM_SIZE, WRAM_SIZE

    wram_buf = (ctypes.c_uint8 * WRAM_SIZE)()
    sram_buf = (ctypes.c_uint8 * SRAM_SIZE)()
    wram_buf[0] = 0x12
    wram_buf[0x1FFF] = 0x34
    wram_buf[0x2000] = 0x56
    sram_buf[0] = 0x78
    stepped: list[int] = []
    saved_fast: list[tuple[int, int]] = []

    class Lib:
        def fs_state_size(self) -> int:
            return 32

        def fs_fast_state_size(self) -> int:
            return 16

        def fs_wram(self) -> int:
            return ctypes.addressof(wram_buf)

        def fs_sram(self) -> int:
            return ctypes.addressof(sram_buf)

        def fs_step_mask(self, bits: int) -> None:
            stepped.append(bits)

        def fs_save_fast(self, ptr: ctypes.c_void_p, size: int) -> int:
            saved_fast.append((int(ptr.value or 0), size))
            return 1

    env = FastEnv(Lib(), "/tmp/fake.sfc")  # type: ignore[arg-type]
    act = np.zeros(12, dtype=np.int8)
    act[[0, 7, 11]] = 1
    env.step(act)
    env.step(act)  # cached
    env.step([1, 0, 0, 0, 0, 0, 0, 0, 1, 0, 0, 0])
    assert stepped == [0x881, 0x881, 0x101]

    ram = env.get_ram()
    expected = np.concatenate(
        [np.frombuffer(env.data.memory.blocks[k], dtype=np.uint8) for k in sorted(env.data.memory.blocks)]
    )
    assert np.array_equal(ram, expected)
    env.em.save_into(0x1000)
    assert saved_fast == [(0x1000, 16)]
    env.em.save_into(0x2000, 32)
    assert saved_fast[-1] == (0x2000, 32)
    with pytest.raises(ValueError, match="slot capacity"):
        env.em.save_into(0x2000, 8)


def test_state_slots_aligns_odd_size_and_supports_compact_seed() -> None:
    # 430,181 is odd (snes9x portable state size); every slot in both banks must be 64-byte aligned.
    seed = b"P" * 100
    owner = StateSlots.create(37, 8, seed=seed)
    try:
        assert owner.size == 37
        assert owner.stride >= 37 and owner.stride % SLOT_ALIGN == 0
        assert owner.seed_size == 100
        assert owner.slot_address(StateSlots.SEED) % SLOT_ALIGN == 0
        for bank in (0, 1):
            for idx in range(8):
                assert owner.slot_address(owner.slot(bank, idx)) % SLOT_ALIGN == 0

        worker = StateSlots.attach(owner.path)
        assert (worker.size, worker.stride, worker.count, worker.seed_size) == (
            owner.size, owner.stride, owner.count, owner.seed_size,
        )
        env = _Env()
        worker.load(env, StateSlots.SEED)
        assert env.em.state == seed
        env.em.state = b"R" * 37
        worker.save(env, worker.slot(1, 7))
        env.em.state = b""
        worker.load(env, worker.slot(1, 7))
        assert env.em.state == b"R" * 37

        with pytest.raises(ValueError, match="exceeds slot size"):
            owner.put(0, b"X" * 38)
        with pytest.raises(IndexError):
            owner.put(16, b"X" * 37)
        worker.close()
    finally:
        owner.close()


def test_snapshot_save_and_restore_failures_raise() -> None:
    class FailingLib:
        def fs_state_size(self) -> int:
            return 16

        def fs_fast_state_size(self) -> int:
            return 8

        def fs_save(self, _ptr: object, _sz: int) -> int:
            return 0

        def fs_save_fast(self, _ptr: object, _sz: int) -> int:
            return 0

        def fs_restore(self, _ptr: object, _sz: int) -> int:
            return 0

    em = FastEmulator(FailingLib())  # type: ignore[arg-type]
    with pytest.raises(RuntimeError, match="save failed"):
        em.get_state()
    with pytest.raises(RuntimeError, match="fast save failed"):
        em.get_fast_state()
    with pytest.raises(RuntimeError, match="fast save failed"):
        em.save_into(0x1000, 16)
    with pytest.raises(RuntimeError, match="restore failed"):
        em.restore_from(0x1000, 16)

    class FailRestoreEm:
        def set_state(self, _blob: bytes) -> bool:
            return False

    class NoneRestoreEm:
        def set_state(self, _blob: bytes) -> None:
            return None

    slots = StateSlots.create(8, 1)
    try:
        slots.put(0, b"12345678")
        with pytest.raises(RuntimeError, match="restore failed"):
            slots.load(type("E", (), {"em": FailRestoreEm()})(), 0)
        # lsnes-style set_state returning None must not raise
        slots.load(type("E", (), {"em": NoneRestoreEm()})(), 0)
    finally:
        slots.close()


def test_button_mask_cache_avoids_dtype_shape_and_nonbinary_collisions() -> None:
    sent_buttons: list[tuple[int, int]] = []
    stepped_masks: list[int] = []
    step_calls: list[int] = []
    wram_buf = (ctypes.c_uint8 * WRAM_SIZE)()
    sram_buf = (ctypes.c_uint8 * SRAM_SIZE)()

    class Lib:
        def fs_state_size(self) -> int:
            return 16

        def fs_wram(self) -> int:
            return ctypes.addressof(wram_buf)

        def fs_sram(self) -> int:
            return ctypes.addressof(sram_buf)

        def fs_set_buttons(self, player: int, bits: int) -> None:
            sent_buttons.append((player, bits))

        def fs_step(self) -> None:
            step_calls.append(sent_buttons[-1][1])

        def fs_step_mask(self, bits: int) -> None:
            stepped_masks.append(bits)

    env = FastEnv(Lib(), "/tmp/fake.sfc")  # type: ignore[arg-type]

    # Identical 8 raw bytes (00 00 01 00 00 00 00 00) under int16 vs uint8 -> different buttons!
    a_i16 = np.array([0, 1, 0, 0], dtype=np.int16)
    a_u8 = np.array([0, 0, 1, 0, 0, 0, 0, 0], dtype=np.uint8)
    assert a_i16.tobytes() == a_u8.tobytes()

    env.em.set_button_mask(a_i16, 0)
    env.em.set_button_mask(a_u8, 0)
    assert sent_buttons == [(0, 1 << 1), (0, 1 << 2)]

    # 12-byte int8 vs 12-element int16 vs 2D (3,4) int8 vs non-binary int8
    b_i8 = np.zeros(12, dtype=np.int8)
    b_i8[3] = 1
    b_bool = np.zeros(12, dtype=np.bool_)
    b_bool[3] = True
    b_2d = b_i8.reshape(3, 4)
    b_nonbin = np.zeros(12, dtype=np.int8)
    b_nonbin[0] = 2  # non-binary: must bypass fast binary cache and follow action_to_array fallback

    env.step(b_i8)
    env.step(b_bool)
    assert stepped_masks == [1 << 3, 1 << 3]

    stepped_masks.clear()
    env.step(a_i16)
    env.step(a_u8)
    env.step(b_nonbin)
    # Fallback matches action_to_array: a_i16 -> bit 1, a_u8 -> bit 2, [2,0,...] -> bit 1 (int(2) << 0)
    assert stepped_masks == [1 << 1, 1 << 2, 1 << 1]

    sent_buttons.clear()
    env.em.set_button_mask(b_2d, 0)
    assert sent_buttons == [(0, 1 << 3)]


def test_pool_make_state_slots_uses_compact_layout_and_persist_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    from retro_harness.fastcore import pool as pool_mod

    class FakePool:
        def apply(self, fn, args):
            return 128

    slots, root = pool_mod.make_state_slots(b"P" * 300, 4, pool=FakePool())
    try:
        assert root == StateSlots.SEED
        assert slots.size == 128
        assert slots.stride == 128
        assert slots.seed_size == 300
    finally:
        slots.close()

    monkeypatch.setenv("FASTCORE_PERSIST_POOL", "0")
    assert not pool_mod._persist_enabled()
    monkeypatch.setenv("FASTCORE_PERSIST_POOL", "1")
    assert pool_mod._persist_enabled()
