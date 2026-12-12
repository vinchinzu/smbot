"""Fast snes9x for rollout workers: same emulation, no drawing, no Python frontend.

``build.sh`` compiles stable-retro's own snes9x source (the commit in the venv's
wheel) with ``fastsnes.cpp`` for this CPU. A worker loads it with
:func:`make_fast_env`, which returns an object shaped like the parts of a
stable-retro ``RetroEnv`` that workers use: ``em.set_state``, ``em.get_state``,
``em.step``, ``em.set_button_mask``, ``step``, ``data.memory.blocks`` (``bytes``
copies, as in stable-retro), ``data.update_ram``, ``get_ram`` and ``reset``.
Anything else (the screen, audio, scenario variables) is missing on purpose, so
code that needs it fails loudly. ``wram`` is a live view of bank $7E/$7F for hot
loops that read it at once.

:class:`StateSlots` keeps a search's frontier states in shared memory, so a
worker restores a node and saves its children without a state crossing a pipe.

Set ``FASTCORE=0`` to fall back to stable-retro everywhere.
``python -m retro_harness.fastcore verify --rom ROM STATE...`` checks the core
against the stock one, the whole save state after every frame.
"""

from __future__ import annotations

import ctypes
import mmap
import os
import tempfile
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

import numpy as np

LIB_PATH = Path(os.environ.get("FASTCORE_LIB") or Path(__file__).with_name("snes9x_fast_libretro.so"))
WRAM_SIZE = 0x20000
SRAM_SIZE = 0x2000  # what stable-retro maps at $70:0000 for an 8 KiB-SRAM cart
_BITS = 1 << np.arange(16, dtype=np.int64)
_STEP_RESULT = (None, 0.0, False, False, {})


def available() -> bool:
    """True when the built core exists and ``FASTCORE`` is not ``0``."""
    return os.environ.get("FASTCORE", "1") != "0" and LIB_PATH.exists()


class FastEmulator:
    """The ``env.em`` half: state, buttons and frames."""

    def __init__(self, lib: ctypes.CDLL) -> None:
        self._lib = lib
        self.state_size = int(lib.fs_state_size())
        self.fast_state_size = int(lib.fs_fast_state_size()) if hasattr(lib, "fs_fast_state_size") else self.state_size
        self._out = ctypes.create_string_buffer(self.state_size)
        self._fast_out = ctypes.create_string_buffer(self.fast_state_size)
        self._masks: dict[bytes, int] = {}

    def set_state(self, blob: bytes) -> bool:
        return bool(self._lib.fs_restore(blob, len(blob)))

    def get_state(self) -> bytes:
        self._lib.fs_save(self._out, self.state_size)
        return self._out.raw

    def get_fast_state(self) -> bytes:
        """Raw binary snapshot (~10x faster save/restore; accepted by ``set_state``)."""
        if hasattr(self._lib, "fs_save_fast"):
            self._lib.fs_save_fast(self._fast_out, self.fast_state_size)
            return self._fast_out.raw
        return self.get_state()

    def save_into(self, address: int) -> None:
        """Serialize straight into ``state_size`` bytes at ``address`` (shared memory)."""
        if hasattr(self._lib, "fs_save_fast"):
            self._lib.fs_save_fast(ctypes.c_void_p(address), self.state_size)
        else:
            self._lib.fs_save(ctypes.c_void_p(address), self.state_size)

    def restore_from(self, address: int) -> None:
        if not self._lib.fs_restore(ctypes.c_void_p(address), self.state_size):
            raise RuntimeError("fastcore: restore failed")

    def set_button_mask(self, mask: Any, player: int = 0) -> None:
        row = np.asarray(mask)
        key = row.tobytes()
        bits = self._masks.get(key)
        if bits is None:
            bits = self._masks[key] = int(_BITS[: len(row)][row[:16] != 0].sum())
        self._lib.fs_set_buttons(player, bits)

    def step(self) -> None:
        self._lib.fs_step()

    def set_render(self, on: bool) -> None:
        self._lib.fs_set_render(1 if on else 0)

    def set_smp_idle_skip(self, on: bool) -> None:
        self._lib.fs_set_smp_idle_skip(1 if on else 0)

    def set_skip_dsp(self, on: bool) -> None:
        self._lib.fs_set_skip_dsp(1 if on else 0)

    def set_idle_loop(self, pc: int) -> None:
        self._lib.fs_set_idle_loop(pc)

    def idle_passes_skipped(self) -> int:
        return int(self._lib.fs_idle_skipped())

    def smp_idle_passes_skipped(self) -> int:
        return int(self._lib.fs_smp_idle_skipped())

    def dsp_read_count(self) -> int:
        return int(self._lib.fs_dsp_read_count())

    def step_mask(self, mask: int) -> None:
        self._lib.fs_step_mask(mask)

    def step_read_u16(self, mask: int, addrs_ptr: int, n_addrs: int, out_ptr: int) -> None:
        self._lib.fs_step_read_u16(mask, ctypes.c_void_p(addrs_ptr), n_addrs, ctypes.c_void_p(out_ptr))

    def rollout_u16(
        self,
        state_addr: int,
        masks_ptr: int,
        cycle_len: int,
        frames: int,
        addrs_ptr: int,
        n_addrs: int,
        out_ptr: int,
    ) -> bool:
        return bool(
            self._lib.fs_rollout_u16(
                ctypes.c_void_p(state_addr) if state_addr else None,
                self.state_size,
                ctypes.c_void_p(masks_ptr),
                cycle_len,
                frames,
                ctypes.c_void_p(addrs_ptr),
                n_addrs,
                ctypes.c_void_p(out_ptr),
            )
        )


class _Blocks(Mapping):
    """Address -> RAM block; every read is a ``bytes`` copy, as stable-retro returns."""

    def __init__(self, views: dict[int, memoryview]) -> None:
        self._views = views

    def __getitem__(self, address: int) -> bytes:
        return bytes(self._views[address])

    def __iter__(self) -> Iterator[int]:
        return iter(self._views)

    def __len__(self) -> int:
        return len(self._views)


class _Memory:
    def __init__(self, blocks: _Blocks) -> None:
        self.blocks = blocks


class _Data:
    def __init__(self, memory: _Memory) -> None:
        self.memory = memory

    def update_ram(self) -> None:
        """Reads copy straight from the core."""


class FastEnv:
    """A headless emulator for one worker process."""

    def __init__(self, lib: ctypes.CDLL, rom_path: str | Path) -> None:
        self.rom_path: Path = Path(rom_path).resolve()
        self.em = FastEmulator(lib)
        self.wram = memoryview((ctypes.c_uint8 * WRAM_SIZE).from_address(lib.fs_wram())).cast("B")
        sram = memoryview((ctypes.c_uint8 * SRAM_SIZE).from_address(lib.fs_sram())).cast("B")
        self._wram_arr = np.frombuffer(self.wram, dtype=np.uint8)
        self._sram_arr = np.frombuffer(sram, dtype=np.uint8)
        self._step_masks: dict[bytes, int] = {}
        self.data = _Data(_Memory(_Blocks({0x0: self.wram[:0x2000], 0x700000: sram, 0x7E0000: self.wram})))
        self.backend = "snes9x"
        self.players, self.num_buttons, self.movie = 1, 12, None

    def reset(self) -> None:
        """Loading already reset the core and ran one idle frame, as RetroEnv.reset does."""

    def action_to_array(self, action: Any) -> list[np.ndarray]:
        """RetroEnv.action_to_array under ``Actions.ALL``, bit for bit."""
        bits = 0
        for i, pressed in enumerate(action[: self.num_buttons]):
            bits |= int(pressed) << i
        return [((bits >> np.arange(self.num_buttons)) & 1).astype(np.uint8)]

    def step(self, action: Any) -> tuple:
        """RetroEnv.step: same buttons and frame; no screen, reward or scenario info."""
        if isinstance(action, np.ndarray):
            key = action.tobytes()
            bits = self._step_masks.get(key)
            if bits is None:
                n = min(len(action), self.num_buttons)
                bits = int(_BITS[:n][action[:n] != 0].sum())
                self._step_masks[key] = bits
        else:
            bits = 0
            for i, pressed in enumerate(action[: self.num_buttons]):
                if pressed:
                    bits |= 1 << i
        self.em._lib.fs_step_mask(bits)
        return _STEP_RESULT

    def get_ram(self) -> np.ndarray:
        """stable-retro's layout: blocks by address, concatenated (a copy)."""
        out = np.empty(0x2000 + SRAM_SIZE + WRAM_SIZE, dtype=np.uint8)
        out[:0x2000] = self._wram_arr[:0x2000]
        out[0x2000 : 0x2000 + SRAM_SIZE] = self._sram_arr
        out[0x2000 + SRAM_SIZE :] = self._wram_arr
        return out

    def close(self) -> None:
        """The core lives as long as the process."""


_ENV: FastEnv | None = None
_LOADED_ROM: Path | None = None


def make_fast_env(
    rom_path: str | Path, *, render: bool = False, idle_loop: int = 0, skip_dsp: bool = False
) -> FastEnv:
    """The process's fast emulator (snes9x keeps global state, so one per process).

    ``idle_loop`` is the address (bank << 16 | pc) of the game's wait-for-NMI
    ``LDA abs; BNE -5``; the core fast-forwards it exactly (see fastsnes.cpp).
    ``skip_dsp`` skips SPC_DSP audio synthesis (CPU, WRAM, PPU and SMP stay
    identical on games whose SMP does not read DSP output registers).
    """
    global _ENV, _LOADED_ROM
    resolved = Path(rom_path).resolve()
    if _ENV is not None:
        if _LOADED_ROM is not None and _LOADED_ROM != resolved:
            raise RuntimeError(
                f"fastcore already loaded {_LOADED_ROM}; cannot switch to {resolved} "
                "in the same process (use a subprocess or pool key)"
            )
    else:
        lib = ctypes.CDLL(str(LIB_PATH))
        lib.fs_open.argtypes = [ctypes.c_char_p, ctypes.c_size_t, ctypes.c_char_p]
        lib.fs_set_buttons.argtypes = [ctypes.c_uint, ctypes.c_uint]
        lib.fs_set_render.argtypes = [ctypes.c_int]
        lib.fs_set_smp_idle_skip.argtypes = [ctypes.c_int]
        lib.fs_set_skip_dsp.argtypes = [ctypes.c_int]
        lib.fs_step_mask.argtypes = [ctypes.c_uint16]
        lib.fs_step_read_u16.argtypes = [ctypes.c_uint16, ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p]
        lib.fs_rollout_u16.argtypes = [
            ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_int, ctypes.c_int,
            ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p,
        ]
        lib.fs_rollout_u16.restype = ctypes.c_int
        lib.fs_state_size.restype = ctypes.c_size_t
        if hasattr(lib, "fs_fast_state_size"):
            lib.fs_fast_state_size.restype = ctypes.c_size_t
        lib.fs_save.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
        if hasattr(lib, "fs_save_fast"):
            lib.fs_save_fast.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
        lib.fs_restore.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
        lib.fs_wram.restype = ctypes.c_void_p
        lib.fs_sram.restype = ctypes.c_void_p
        lib.fs_set_idle_loop.argtypes = [ctypes.c_uint32]
        lib.fs_idle_skipped.restype = ctypes.c_uint64
        lib.fs_smp_idle_skipped.restype = ctypes.c_uint64
        lib.fs_dsp_read_count.restype = ctypes.c_uint64
        rom = resolved.read_bytes()
        if not lib.fs_open(rom, len(rom), str(resolved).encode()):
            raise RuntimeError(f"fastcore: could not load {resolved}")
        _ENV = FastEnv(lib, resolved)
        _LOADED_ROM = resolved
    _ENV.em.set_render(render)
    _ENV.em.set_idle_loop(idle_loop)
    _ENV.em.set_smp_idle_skip(True)
    _ENV.em.set_skip_dsp(skip_dsp)
    return _ENV


class StateSlots:
    """Fixed-size save states in one shared file (``/dev/shm``), two banks of ``count``.

    A search layer restores its parents from one bank and saves its nodes into
    the other, so no state is pickled. Slot ``bank * count + i``. The creator
    passes ``path`` to workers, which :meth:`attach`; it :meth:`close` s and
    unlinks the file when the search ends.
    """

    _made = 0

    def __init__(self, path: str, size: int, count: int, *, create: bool = False) -> None:
        self.path, self.size, self.count = path, size, count
        fd = os.open(path, os.O_RDWR | (os.O_CREAT | os.O_EXCL if create else 0), 0o600)
        try:
            if create:
                os.ftruncate(fd, 2 * count * size)
            self.mm = mmap.mmap(fd, 2 * count * size)
        finally:
            os.close(fd)
        self._pin = ctypes.c_char.from_buffer(self.mm)
        self.base = ctypes.addressof(self._pin)
        self.owner = create

    @classmethod
    def create(cls, size: int, count: int) -> StateSlots:
        """A new slot file; first deletes any left by a search whose process died."""
        root = Path("/dev/shm") if Path("/dev/shm").is_dir() else Path(tempfile.gettempdir())
        for old in root.glob("fastcore-*"):
            try:
                os.kill(int(old.name.split("-")[1]), 0)
            except ProcessLookupError:
                old.unlink(missing_ok=True)
            except (PermissionError, ValueError):
                pass
        cls._made += 1
        return cls(str(root / f"fastcore-{os.getpid()}-{cls._made}-{size}-{count}"), size, count, create=True)

    _attached: StateSlots | None = None

    @classmethod
    def attach(cls, path: str) -> StateSlots:
        """The worker's view of the creator's file (kept until another search's file comes)."""
        held = cls._attached
        if held is None or held.path != path:
            if held is not None:
                held.close()
            size, count = map(int, path.rsplit("-", 2)[1:])
            held = cls._attached = cls(path, size, count)
        return held

    def slot(self, bank: int, index: int) -> int:
        # An index past the bank would make the fast core write outside the file.
        if not (0 <= index < self.count and bank in (0, 1)):
            raise IndexError(f"state slot {index} in bank {bank} outside {self.count} slots")
        return bank * self.count + index

    def put(self, slot: int, blob: bytes) -> int:
        self.mm[slot * self.size : (slot + 1) * self.size] = blob
        return slot

    def copy(self, src: int, dst: int) -> None:
        self.mm[dst * self.size : (dst + 1) * self.size] = self.mm[src * self.size : (src + 1) * self.size]

    def load(self, env: Any, slot: int) -> None:
        if hasattr(env.em, "restore_from"):
            env.em.restore_from(self.base + slot * self.size)
        else:
            env.em.set_state(self.mm[slot * self.size : (slot + 1) * self.size])

    def save(self, env: Any, slot: int) -> None:
        if hasattr(env.em, "save_into"):
            env.em.save_into(self.base + slot * self.size)
        else:
            self.put(slot, env.em.get_state())

    def close(self) -> None:
        if self.mm.closed:
            return
        del self._pin
        self.mm.close()
        if self.owner:
            os.unlink(self.path)


__all__ = ["FastEmulator", "FastEnv", "LIB_PATH", "StateSlots", "available", "make_fast_env"]
