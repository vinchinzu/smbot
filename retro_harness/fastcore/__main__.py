"""Check or train the fast core.

    python -m retro_harness.fastcore verify --rom ROM [--frames N] STATE...
    python -m retro_harness.fastcore bench  --rom ROM STATE...
    python -m retro_harness.fastcore train  --rom ROM STATE...   (build.sh --pgo runs this)

``verify`` plays the same seeded random buttons on the stock stable-retro core
and the fast core from each state and compares the whole save state after every
frame. The only byte allowed to differ is ``PPU.RecomputeClipWindows``, which
only the renderer reads.
"""

from __future__ import annotations

import argparse
import gzip
import sys
import time
from pathlib import Path

import numpy as np

from retro_harness.fastcore import make_fast_env

# Held buttons a search tries: runs, jumps, shots, morph, aim, item select.
_CHORDS = (
    0, 1 << 7, 1 << 6, (1 << 7) | 1, (1 << 6) | 1, 1 << 8, (1 << 7) | (1 << 8), (1 << 6) | (1 << 8),
    (1 << 7) | 1 | (1 << 8), 1 << 5, (1 << 7) | (1 << 5), 1 << 4, 1 << 9, (1 << 7) | (1 << 9),
    (1 << 8) | (1 << 9), 1 << 10, 1 << 11, (1 << 7) | (1 << 11), 1 << 1, 1 << 2,
)


def _read_state(path: str) -> bytes:
    raw = Path(path).read_bytes()
    return gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw


def render_flag_offset(blob: bytes) -> int:
    """Offset of PPU.RecomputeClipWindows: 51 bytes before the end of the PPU block."""
    at = blob.index(b"\n") + 1
    while at < len(blob):
        name, size = blob[at : at + 3], int(blob[at + 4 : at + 10])
        if name == b"PPU":
            return at + 11 + size - 51
        at += 11 + size
    raise ValueError("no PPU block in state")


def snd_block_range(blob: bytes) -> tuple[int, int]:
    """Byte range of the SND block (APU RAM + SMP + DSP)."""
    at = blob.index(b"\n") + 1
    while at < len(blob):
        name, size = blob[at : at + 3], int(blob[at + 4 : at + 10])
        if name == b"SND":
            return at + 11, at + 11 + size
        at += 11 + size
    raise ValueError("no SND block in state")


# Inside SND block:
#   0..65536:     APU RAM (64 KiB — SPC_DSP writes its echo ring buffer directly here)
#   65536..65700: SMP registers, timers, and clock (41 * 4B — bit-exact even with skip_dsp=True)
#   65700..66340: DSP::save_state (640B)
#   66340..66348: spc::reference_time + spc::remainder (8B — bit-exact even with skip_dsp=True)
#   66348..66352: SNES::dsp.clock (4B)
#   66352..66356: SNES::cpu.registers (4B CPU-APU ports — bit-exact even with skip_dsp=True)
_APU_RAM_SIZE = 65536
_SMP_STATE_SIZE = _APU_RAM_SIZE + 41 * 4
_DSP_STATE_SIZE = 640


def snd_dsp_ranges(blob: bytes) -> tuple[tuple[int, int], tuple[int, int], tuple[int, int]]:
    """Byte ranges inside SND touched by SPC_DSP synthesis: APU RAM (echo buffer), DSP state, dsp.clock.

    Leaves SMP registers/timers/clock, spc::reference_time/remainder, and CPU-APU ports
    completely unmasked and verified even in ``--skip-dsp`` mode.
    """
    snd_lo, _snd_hi = snd_block_range(blob)
    ram_range = (snd_lo, snd_lo + _APU_RAM_SIZE)
    dsp_lo = snd_lo + _SMP_STATE_SIZE
    dsp_hi = dsp_lo + _DSP_STATE_SIZE
    clk_lo = dsp_hi + 8  # after reference_time (4) + remainder (4)
    clk_hi = clk_lo + 4
    return ram_range, (dsp_lo, dsp_hi), (clk_lo, clk_hi)


def _masks(frames: int, seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    held = rng.choice(np.array(_CHORDS, dtype=np.uint16), size=frames // 4 + 1)
    return np.repeat(held, 4)[:frames]


def _row(mask: int) -> np.ndarray:
    return np.array([(mask >> i) & 1 for i in range(12)], dtype=np.uint8)


def verify(rom: str, states: list[str], frames: int, seed: int, idle_loop: int, skip_dsp: bool = False) -> int:
    import stable_retro

    stock = stable_retro.RetroEmulator(rom)
    fast = make_fast_env(rom, idle_loop=idle_loop, skip_dsp=skip_dsp).em
    bad = 0
    for path in states:
        start = _read_state(path)
        skip = render_flag_offset(start)
        dsp_ranges = snd_dsp_ranges(start)
        stock.set_state(start)
        if not fast.set_state(start):
            raise RuntimeError(f"fastcore: restore failed on {path}")
        masks = _masks(frames, seed)
        first = None
        for frame, mask in enumerate(masks):
            row = _row(int(mask))
            stock.set_button_mask(row, 0)
            stock.step()
            fast.set_button_mask(row, 0)
            fast.step()
            a, b = bytearray(stock.get_state()), bytearray(fast.get_state())
            a[skip] = b[skip] = 0
            if skip_dsp:
                for lo, hi in dsp_ranges:
                    a[lo:hi] = b[lo:hi] = b"\x00" * (hi - lo)
            if a != b:
                first = frame
                break
        bad += first is not None
        scope = "exact (bar 1B renderer flag)" if not skip_dsp else "CPU/WRAM/VRAM/PPU/DMA/SRAM/SMP/ports (bar DSP+echo + 1B renderer)"
        print(f"{'OK ' if first is None else 'BAD'} {Path(path).name}: "
              f"{frames if first is None else first} frames identical [{scope}]", flush=True)
    print(f"idle-loop passes skipped: cpu={fast.idle_passes_skipped()} smp={fast.smp_idle_passes_skipped()} dsp_reads={fast.dsp_read_count()}")
    return bad


def bench(rom: str, states: list[str], frames: int, idle_loop: int, skip_dsp: bool = False) -> None:
    import stable_retro

    stock = stable_retro.RetroEmulator(rom)
    fast = make_fast_env(rom, idle_loop=idle_loop, skip_dsp=skip_dsp).em
    for name, em in (("stock", stock), ("fast", fast)):
        best = 0.0
        for path in states:
            start = _read_state(path)
            masks = [_row(int(m)) for m in _masks(frames, 7)]
            took = []
            for _rep in range(3):
                em.set_state(start)
                t = time.perf_counter()
                for row in masks:
                    em.set_button_mask(row, 0)
                    em.step()
                took.append(time.perf_counter() - t)
            best += min(took)
        n = frames * len(states)
        t = time.perf_counter()
        for _ in range(200):
            em.set_state(start)
        restore = (time.perf_counter() - t) / 200
        print(f"{name:5s}: {n / best:7.0f} frames/s  {best / n * 1e6:6.0f} us/frame  "
              f"restore {restore * 1e6:.0f} us", flush=True)


def train(
    rom: str,
    states: list[str],
    frames: int,
    idle_loop: int,
    skip_dsp: bool = False,
    max_states: int = 8,
) -> None:
    from retro_harness.fastcore import STEP_STOP_DEAD, STEP_STOP_GS, StateSlots

    if max_states > 0 and len(states) > max_states:
        step = len(states) / max_states
        states = [states[int(i * step)] for i in range(max_states)]
    env = make_fast_env(rom, idle_loop=idle_loop, skip_dsp=skip_dsp)
    em = env.em
    addrs = np.array([0x0AF6, 0x0AFA, 0x0998, 0x079B, 0x09C2, 0x0A1C], dtype=np.uint32)
    out = np.zeros(len(addrs), dtype=np.uint16)
    slots = StateSlots.create(em.fast_state_size, 4)
    try:
        modes = (True,) if skip_dsp else (False, True)
        for use_skip in modes:
            em.set_skip_dsp(use_skip)
            for i, path in enumerate(states):
                start = _read_state(path)
                for seed in range(2):
                    if not em.set_state(start):
                        raise RuntimeError(f"fastcore train: restore failed on {path}")
                    slots.save(env, 0)
                    masks = _masks(frames, 100 * i + seed)
                    for idx in range(0, len(masks), 8):
                        chunk = np.ascontiguousarray(masks[idx : idx + 8], dtype=np.uint16)
                        if (idx // 8) & 1 == 0 and hasattr(em, "step_until_u16"):
                            em.step_until_u16(
                                chunk.ctypes.data, len(chunk), len(chunk),
                                STEP_STOP_GS | STEP_STOP_DEAD,
                                0, 0, 0, 0, 0,
                                addrs.ctypes.data, len(addrs), out.ctypes.data,
                            )
                        else:
                            for j, m in enumerate(chunk):
                                if j & 3 == 0:
                                    em.step_read_u16(int(m), addrs.ctypes.data, len(addrs), out.ctypes.data)
                                else:
                                    em.step_mask(int(m))
                    for s_idx in range(4):
                        slots.load(env, 0)
                        slots.save(env, slots.slot(1, s_idx))
                    for _ in range(4):
                        em.set_state(start)
                        em.get_state()
    finally:
        slots.close()


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m retro_harness.fastcore")
    parser.add_argument("command", choices=("verify", "bench", "train"))
    parser.add_argument("states", nargs="+")
    parser.add_argument("--rom", required=True)
    parser.add_argument("--frames", type=int, default=0)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--idle-loop", type=lambda v: int(v, 16), default=0,
                        help="wait-for-NMI loop address in hex, e.g. 808343 for Super Metroid")
    parser.add_argument("--skip-dsp", action="store_true",
                        help="skip SPC_DSP synthesis (compares all non-SND blocks in verify)")
    parser.add_argument("--max-states", type=int, default=8,
                        help="max states sampled during PGO train (0 = all)")
    args = parser.parse_args()
    if args.command == "verify":
        sys.exit(1 if verify(args.rom, args.states, args.frames or 3000, args.seed, args.idle_loop, args.skip_dsp) else 0)
    if args.command == "bench":
        bench(args.rom, args.states, args.frames or 600, args.idle_loop, args.skip_dsp)
    else:
        train(args.rom, args.states, args.frames or 300, args.idle_loop, args.skip_dsp, args.max_states)


if __name__ == "__main__":
    main()
