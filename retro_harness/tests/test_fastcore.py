"""Fast core plumbing that needs no ROM: shared state slots and the button mask."""

from __future__ import annotations

import os

import numpy as np

from retro_harness.fastcore import FastEmulator, StateSlots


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
    assert saved_fast == [(0x1000, 32)]
