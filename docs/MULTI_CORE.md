# Multi-Core Emulator Foundation & Community Integration

`retro_harness` now supports plugging in multiple SNES emulator cores alongside
the legacy `stable-retro` (`snes9x 1.54.1`) and `lsnes` (`bsnes v085`) backends,
so TAS movies, speedrun skills, and community ROM-hacking tools can run on their
native authoring cores at exact hardware timing (`21477272/357366 ≈ 60.098814 Hz`)
without 60 ↔ 60.1 Hz conversions.

## Architecture

| Module | Role |
|---|---|
| `retro_harness/cores.py` | `CoreSpec` registry, capability flags, `RHST\x01` state-envelope tagging/detection, exact rational SNES FPS (`NTSC_SNES_FPS`, `PAL_SNES_FPS`), and TAS movie header → core resolution. |
| `retro_harness/libretro_host.c` | Minimal in-process C host (`dlopen(..., RTLD_LOCAL)`) supporting both libretro v1 and `libsnes` v1.3 (`bsnes v085`) with zero per-frame Python callbacks, live WRAM/SRAM pointers, fast rollout primitives (`step_mask`, `rollout_u16`), RGB888 video, stereo s16le audio, and optional `super_metroid_editor` CPU debug symbols. |
| `retro_harness/libretro.py` | Auto-compiles `libretro_host.so`, discovers libretro and `libsnes` cores across RetroArch / `~/.smedit/cores` / `super_metroid_editor` / `lsnes` source paths, and exposes `LibretroEnv` with the same surface as `RetroEnv` + `FastEnv`. |
| `retro_harness/tas_export.py` | TASVideos-compatible movie writers for BizHawk `.bk2` (`BSNESv115+`, `BSNES`, `Snes9x`, `Mesen-S`), lsnes `.lsmv` (`bsnes v085`), and Snes9x `.smv` (v4/v5). |
| `snes/super_metroid/tas/export.py` | CLI (`python -m super_metroid.tas.export`) to export master tapes, `.npz` action arrays, seeds, or movies to `.bk2` / `.lsmv` / `.smv` with optional room subtitles, round-trip verification, and power-on replay verification. |
| `snes/super_metroid/dev/common.py` | Routes `make_dev_env`, `make_search_env`, `make_maprando_env`, `state_backend`, and capability queries (`supports_state_slots`, `supports_video`, `supports_fork`, `supports_skip_dsp`, `input_lag_offset`) through the core registry. |

## Built-in Backends

Inspect installed cores and verify save/restore determinism on your ROM:

```bash
uv run python -m retro_harness.cores
uv run python -m retro_harness.cores --verify --rom roms/SuperMetroid.sfc
```

| Backend ID | Core | Video/Audio | `StateSlots` (`/dev/shm`) | Opposing D-Pad (`L+R`) | Primary Use |
|---|---|---|---|---|---|
| `snes9x` | `stable-retro` Snes9x 1.54.1 (+ `fastcore`) | Yes | Yes | No | Existing Clean mainline (`v10_mainline`, `prkd`) |
| `lsnes` | `lsnes` rr2 (`bsnes v085 Compatibility`) | No | No | Yes | Reference standalone `.lsmv` playback via Xvfb + Lua |
| `bsnes_v085` | Patched `bsnes v085` `libsnes.so` (in-process) | Yes | Yes | Yes | In-process bit-exact `.lsmv` playback with video/audio + `StateSlots` |
| `bsnes` | `bsnes_libretro` (v115+) | Yes | Dynamic size (blob) | Yes | BizHawk `BSNESv115+` `.bk2` movies, modern accuracy |
| `mesen_s` | `mesen-s_libretro` | Yes | Yes | Yes | Cycle-accurate SNES core with live WRAM + fast search |
| `snes9x_libretro` | System `snes9x_libretro` (1.6x) | Yes | Yes | Yes | Modern Snes9x with `snes9x_up_down_allowed=enabled` |
| `smedit_snes9x` | `super_metroid_editor` `snes9x_libretro` | Yes | Yes | Yes | Shared core + optional 65816 CPU debugger ABI |

## Integrating with `super_metroid_editor` (SMEDIT)

Core discovery in `retro_harness/libretro.py` mirrors
[`super_metroid_editor`](https://github.com/vinchinzu/super_metroid_editor)'s
`LibretroCoreDiscovery.kt`:

- **Shared config & env vars:** reads `~/.smedit/config.json` (`libretroCorePath`),
  `SMEDIT_LIBRETRO_CORE`, `SMEDIT_CORES_DIR`, `SMEDIT_ROOT`, plus
  `RETRO_LIBRETRO_CORE`, `RETRO_CORES_DIR`, and per-core `RETRO_CORE_<ID>`.
- **Shared directories:** `~/.smedit/cores`, `<SMEDIT_ROOT>/tools/snes9x/libretro`,
  `/usr/lib/libretro`, `~/.config/retroarch/cores`, and macOS/Windows RetroArch paths.
- **Save-state exchange:** SMEDIT's `LibretroBackend` stores raw uncompressed
  `retro_serialize()` bytes in `<projectDir>/states/<name>.state` and
  `~/.smedit/states/libretro/<rom-stem>/<name>.state`. `LibretroEnv.em.set_state()`
  accepts raw SMEDIT states directly (and `unwrap_state(env.em.get_state())[1]`
  yields raw bytes to drop back into SMEDIT) whenever both tools run the same core.
- **CPU Debug API (`smedit_debug_*`):** When a loaded core exports
  `smedit_debug_api_version` (built from SMEDIT's `kennycason/snes9x`
  `smedit-debugger` submodule branch with `smedit_debug_*` in `link.T`),
  `LibretroEnv` exposes `supports_cpu_debugging`, `read_cpu_debug_state()`,
  `step_instruction()`, and `read_bus(address, size)` using the exact struct
  layout from SMEDIT's `LibretroApi.kt`.
- **In-process `bsnes v085` (`.lsmv`):** `retro_harness/libretro_host.c` also
  loads the patched `bsnes v085` `libsnes.so` directly (auto-discovered in
  `<SMEDIT_ROOT>/tools/lsnes/bsnes/out/libsnes.so`, `~/.local/src/lsnes-rr2-*/bsnes/out/libsnes.so`,
  `~/.smedit/cores/libsnes.so`, or `RETRO_CORE_BSNES_V085`), applies `lsnes`'s
  deterministic `SNES::config` + `0xFF` SRAM defaults, and matches standalone
  `lsnes` byte-for-byte across all 128 KiB WRAM with full RGB video, 32040.5 Hz
  stereo audio, and `/dev/shm` `StateSlots` — no Xvfb or Lua bridge needed.

## Adding a New Community Core

1. Drop `<name>_libretro.so` into `~/.smedit/cores/`, `cores/`, or `/usr/lib/libretro/`
   (or set `RETRO_CORE_<ID>=/path/to/core.so`).
2. Register a `CoreSpec` (either in `retro_harness/cores.py` or at runtime via
   `register_core(...)`):

```python
from retro_harness.cores import CoreSpec, NTSC_SNES_FPS, register_core

register_core(
    CoreSpec(
        id="bsnes_v085",
        display_name="bsnes v085 Compatibility (libretro)",
        kind="libretro",
        core_names=("bsnes_v085",),
        boot_idle_frames=0,
        input_lag_offset=0,
        native_fps=NTSC_SNES_FPS,
        movie_core_aliases=("bsnes v085",),
    )
)
```

3. Use it everywhere via `--backend <id>` or `RETRO_SM_BACKEND=<id>`, or let
   `tas.replay --backend auto --movie path/to/run.bk2` infer the authoring core
   automatically from the movie header.

## Exporting TASVideos Movies (`.bk2`, `.lsmv`, `.smv`)

Any master tape (`.json`/`.npz`), raw `.npz`, `snes12_rle` seed, catalog slice,
or existing movie can be exported to TASVideos-standard formats:

```bash
# Export a master tape to BizHawk .bk2 with room-split subtitles + round-trip check
uv run python -m super_metroid.tas.export \
    --tape master_tape_clean \
    --out snes/super_metroid/recordings/master_tape_clean.bk2 \
    --subtitles --verify

# Export a bsnes_v085 / lsnes tape to .lsmv and verify power-on replay
uv run python -m super_metroid.tas.export \
    --tape path/to/tape_stem \
    --out run.lsmv --verify --verify-replay

# Export to Snes9x .smv (v4 / 1.51 or v5 / 1.52+)
uv run python -m super_metroid.tas.export \
    --tape master_tape_clean \
    --out run.smv --smv-version 4 --verify

# Or export directly from a passing power-on audit
uv run python snes/super_metroid/scripts/tools/audit_master_tape.py \
    --stem master_tape_clean \
    --export-movie snes/super_metroid/recordings/master_tape_clean.bk2
```

- `.bk2` writes `Header.txt` (uppercase ROM SHA-1, `Core`, `rerecordCount`,
  `StartsFromSavestate False`), `Input Log.txt`, core-matched
  `SyncSettings.json`, `Comments.txt`, and `Subtitles.txt`.
- `.lsmv` writes `lsnes-rr1` archives (`bsnes v085 (Compatibility core)`) that
  boot natively in both standalone `lsnes` and in-process `bsnes_v085`.
- `.smv` writes Snes9x v4/v5 binary containers with UTF-16LE author, 30-byte
  ROM CRC32/name block, gzipped blank SRAM, and 2-byte P1 controller samples.

## Native Frame Rate (No 60 ↔ 60.1 Hz Conversion)

- `retro_harness.video.FrameVideoWriter` and `VideoCaptureConfig` accept exact
  rational FPS (`Fraction(21477272, 357366)` or `"21477272/357366"`) as well as
  floats/ints.
- Pass `--native-fps` to `audit_master_tape.py --video OUT.mp4` (or `fps=None`
  to `Replayer.audio_rate()`) to encode at the core's true screen rate with
  unmodified audio.

## Save-State Compatibility

- Legacy `snes9x` (`#!s9xsnp:`) and `lsnes` (`PK\x03\x04`) states keep raw bytes
  so existing checkpoints and endpoint digests stay bit-identical.
- New libretro cores tag saved states with a 6+N byte `RHST\x01` envelope
  carrying the backend ID so `state_backend(blob)` and `load_dev_state()` fail
  closed on cross-core mismatches, while `StateSlots` strips the envelope
  automatically for zero-copy `/dev/shm` rollouts.
