"""Unified emulator core registry, state-envelope tagging, and TAS core resolution.

Gives ``retro_harness`` and game packages (Super Metroid, community tools like
``super_metroid_editor``) a single source of truth for:

* Registered cores and their capabilities (video, audio, shared-memory
  ``StateSlots``, opposing D-pad support, boot idle-frame count, input lag
  offset, native rational FPS, CPU debugging API).
* Self-describing save-state envelopes (``RHST\\x01``) that stay 100%
  backward-compatible with legacy raw ``snes9x`` (``#!s9xsnp:``) and ``lsnes``
  (``PK\\x03\\x04``) states.
* Automatic TAS movie header → authoring core resolution (``.lsmv``, ``.bk2``,
  ``.smv``).

CLI::

    uv run python -m retro_harness.cores
    uv run python -m retro_harness.cores --verify --rom roms/SuperMetroid.sfc
"""

from __future__ import annotations

import argparse
import io
import json
import os
import zipfile
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path
from typing import Any, Literal, Mapping

# Exact SNES master-clock frame rates (rational, zero 60 vs 60.1 Hz drift).
NTSC_SNES_FPS = Fraction(21477272, 357366)  # ~60.0988138974405 Hz
PAL_SNES_FPS = Fraction(21281370, 425568)   # ~50.00697890818858 Hz

# Compact tagged state envelope for multi-core save states:
#   b"RHST\x01" + <1-byte id_len> + <utf-8 backend id> + <raw core bytes>
STATE_ENVELOPE_MAGIC = b"RHST\x01"

CoreKind = Literal["stable_retro", "libretro", "lsnes", "custom"]


@dataclass(frozen=True)
class CoreSpec:
    """Declarative metadata and capabilities for one emulator backend."""

    id: str
    display_name: str
    kind: CoreKind
    core_names: tuple[str, ...] = ()
    default_options: Mapping[str, str] = field(default_factory=dict)
    boot_idle_frames: int = 0
    input_lag_offset: int = 0
    native_fps: Fraction = NTSC_SNES_FPS
    supports_video: bool = True
    supports_audio: bool = True
    supports_state_slots: bool = True
    supports_skip_dsp: bool = False
    supports_fork: bool = False
    supports_wram_write: bool = True
    allow_opposing_dpad: bool = True
    default_rollout_jobs: int = 0  # 0 = auto (cpu_count - 4)
    state_magic: tuple[bytes, ...] = ()
    movie_core_aliases: tuple[str, ...] = ()
    tag_states: bool = True
    prefer_smedit: bool = False
    prefer_libsnes: bool = False

    @property
    def fps_float(self) -> float:
        return float(self.native_fps)

    @property
    def env_var(self) -> str:
        return f"RETRO_CORE_{self.id.upper().replace('-', '_')}"


def tag_state(backend_id: str, raw: bytes) -> bytes:
    """Wrap raw core bytes in an ``RHST\\x01`` self-describing envelope."""
    ident = backend_id.encode("utf-8")
    if not (1 <= len(ident) <= 255):
        raise ValueError(f"invalid backend id for state envelope: {backend_id!r}")
    return STATE_ENVELOPE_MAGIC + bytes([len(ident)]) + ident + raw


def unwrap_state(blob: bytes) -> tuple[str | None, bytes]:
    """Return ``(backend_id, raw_bytes)`` if ``blob`` has an ``RHST`` header, else ``(None, blob)``."""
    if blob.startswith(STATE_ENVELOPE_MAGIC) and len(blob) > len(STATE_ENVELOPE_MAGIC) + 1:
        n = blob[len(STATE_ENVELOPE_MAGIC)]
        start = len(STATE_ENVELOPE_MAGIC) + 1
        end = start + n
        if end <= len(blob):
            try:
                ident = blob[start:end].decode("utf-8")
                return ident, blob[end:]
            except UnicodeDecodeError:
                pass
    return None, blob


def raw_state_size(blob: bytes) -> int:
    """Raw emulator serialization size of ``blob`` (stripping ``RHST`` envelope if present)."""
    _, raw = unwrap_state(blob)
    return len(raw)


# ---- Built-in registry ------------------------------------------------------

_REGISTRY: dict[str, CoreSpec] = {}


def register_core(spec: CoreSpec, *, replace: bool = True) -> CoreSpec:
    """Register a core specification in the process-wide registry."""
    if not replace and spec.id in _REGISTRY:
        raise ValueError(f"core {spec.id!r} is already registered")
    _REGISTRY[spec.id] = spec
    return spec


def get_core(backend_id: str) -> CoreSpec:
    """Look up a registered core by backend ID."""
    try:
        return _REGISTRY[backend_id]
    except KeyError as exc:
        known = ", ".join(sorted(_REGISTRY))
        raise ValueError(f"unknown emulator backend {backend_id!r}; known: {known}") from exc


def registered_cores() -> dict[str, CoreSpec]:
    """Return a shallow copy of all registered core specs."""
    return dict(_REGISTRY)


def core_ids() -> tuple[str, ...]:
    """Return all registered backend IDs in registration order."""
    return tuple(_REGISTRY)


def detect_state_backend(blob: bytes, *, default: str = "snes9x") -> str:
    """Identify which backend produced ``blob`` (envelope first, then magic bytes)."""
    ident, _ = unwrap_state(blob)
    if ident is not None:
        return ident
    for spec in _REGISTRY.values():
        for magic in spec.state_magic:
            if magic and blob.startswith(magic):
                return spec.id
    return default


def resolve_movie_backend(movie_path: Path | str, *, prefer_in_process: bool = True) -> str:
    """Infer the authoring backend ID from a TAS movie header (``.lsmv`` / ``.bk2`` / ``.smv``)."""
    path = Path(movie_path)
    suffix = path.suffix.lower()
    if suffix == ".lsmv":
        with zipfile.ZipFile(path) as zf:
            names = set(zf.namelist())
            if "coreversion" not in names:
                nested = [n for n in names if n.lower().endswith(".lsmv")]
                if len(nested) == 1:
                    with zipfile.ZipFile(io.BytesIO(zf.read(nested[0]))) as inner:
                        core_ver = inner.read("coreversion").decode(errors="replace").strip() if "coreversion" in inner.namelist() else ""
                else:
                    core_ver = ""
            else:
                core_ver = zf.read("coreversion").decode(errors="replace").strip()
        fallback = "bsnes_v085" if (prefer_in_process and "bsnes_v085" in _REGISTRY) else "lsnes"
        return _match_movie_core(core_ver, fallback=fallback, prefer_in_process=prefer_in_process)

    if suffix == ".bk2":
        with zipfile.ZipFile(path) as zf:
            names = set(zf.namelist())
            header_core = ""
            if "Header.txt" in names:
                for line in zf.read("Header.txt").decode(errors="replace").splitlines():
                    if line.startswith("Core "):
                        header_core = line[5:].strip()
                        break
            sync_hint = ""
            if "SyncSettings.json" in names:
                sync_text = zf.read("SyncSettings.json").decode(errors="replace")
                if "LibsnesCore" in sync_text:
                    sync_hint = "libsnes"
            if header_core.lower() == "bsnes" and sync_hint:
                return _match_movie_core(sync_hint, fallback="bsnes", prefer_in_process=prefer_in_process)
            return _match_movie_core(header_core, fallback="bsnes", prefer_in_process=prefer_in_process)

    if suffix == ".smv":
        return "snes9x"

    raise ValueError(f"cannot infer backend for movie format {suffix!r}: {path}")


def _match_movie_core(core_str: str, *, fallback: str, prefer_in_process: bool = True) -> str:
    norm = core_str.strip().lower()
    if norm:
        specs = list(_REGISTRY.values())
        if prefer_in_process:
            specs.sort(key=lambda s: 1 if s.kind == "lsnes" else 0)
        else:
            specs.sort(key=lambda s: 0 if s.kind == "lsnes" else 1)
        for spec in specs:
            for alias in spec.movie_core_aliases:
                if alias.lower() in norm:
                    return spec.id
    return fallback


def _register_defaults() -> None:
    register_core(
        CoreSpec(
            id="snes9x",
            display_name="stable-retro Snes9x 1.54.1 (+ fastcore)",
            kind="stable_retro",
            boot_idle_frames=1,
            input_lag_offset=0,
            native_fps=NTSC_SNES_FPS,
            supports_video=True,
            supports_audio=True,
            supports_state_slots=True,
            supports_skip_dsp=True,
            supports_fork=True,
            supports_wram_write=True,
            allow_opposing_dpad=False,
            state_magic=(b"#!s9xsnp:",),
            movie_core_aliases=("snes9x 1.54",),
            tag_states=False,  # Keep raw bytes bit-identical to existing tapes/digests.
        )
    )
    register_core(
        CoreSpec(
            id="lsnes",
            display_name="lsnes rr2 (bsnes v085 Compatibility)",
            kind="lsnes",
            boot_idle_frames=0,
            input_lag_offset=1,
            native_fps=NTSC_SNES_FPS,
            supports_video=False,
            supports_audio=False,
            supports_state_slots=False,
            supports_skip_dsp=False,
            supports_fork=False,
            supports_wram_write=False,
            allow_opposing_dpad=True,
            default_rollout_jobs=2,
            state_magic=(b"PK\x03\x04",),
            movie_core_aliases=("bsnes v085", "libsnes"),
            tag_states=False,  # Native LSMV zip checkpoints.
        )
    )
    register_core(
        CoreSpec(
            id="bsnes_v085",
            display_name="bsnes v085 Compatibility (in-process libsnes)",
            kind="libretro",
            core_names=("bsnes_v085", "libsnes"),
            boot_idle_frames=0,
            input_lag_offset=1,
            native_fps=NTSC_SNES_FPS,
            supports_video=True,
            supports_audio=True,
            supports_state_slots=True,
            supports_skip_dsp=False,
            supports_fork=False,
            supports_wram_write=True,
            allow_opposing_dpad=True,
            movie_core_aliases=("bsnes v085", "libsnes"),
            tag_states=True,
            prefer_libsnes=True,
        )
    )
    register_core(
        CoreSpec(
            id="bsnes",
            display_name="bsnes (libretro v115+)",
            kind="libretro",
            core_names=("bsnes",),
            default_options={
                "bsnes_entropy": "None",
                "bsnes_hotfixes": "OFF",
                "bsnes_ppu_fast": "OFF",
                "bsnes_ppu_no_sprite_limit": "OFF",
                "bsnes_ppu_deinterlace": "OFF",
            },
            boot_idle_frames=0,
            input_lag_offset=0,
            native_fps=NTSC_SNES_FPS,
            supports_video=True,
            supports_audio=True,
            supports_state_slots=False,  # bsnes v115 retro_serialize_size varies per frame
            supports_skip_dsp=False,
            supports_fork=False,
            supports_wram_write=True,
            allow_opposing_dpad=True,
            state_magic=(b"BST1",),
            movie_core_aliases=("bsnesv115", "bsnes_libretro"),
            tag_states=True,
        )
    )
    register_core(
        CoreSpec(
            id="mesen_s",
            display_name="Mesen-S (libretro)",
            kind="libretro",
            core_names=("mesen-s", "mesen_s"),
            default_options={
                "mesen-s_region": "NTSC",
                "mesen-s_ntsc_filter": "Disabled",
            },
            boot_idle_frames=0,
            input_lag_offset=0,
            native_fps=NTSC_SNES_FPS,
            supports_video=True,
            supports_audio=True,
            supports_state_slots=True,
            supports_skip_dsp=False,
            supports_fork=False,
            supports_wram_write=True,
            allow_opposing_dpad=True,
            state_magic=(b"MSS",),
            movie_core_aliases=("mesen-s", "mesen_s"),
            tag_states=True,
        )
    )
    register_core(
        CoreSpec(
            id="snes9x_libretro",
            display_name="Snes9x (system libretro)",
            kind="libretro",
            core_names=("snes9x",),
            default_options={
                "snes9x_up_down_allowed": "enabled",
                "snes9x_region": "ntsc",
            },
            boot_idle_frames=0,
            input_lag_offset=0,
            native_fps=NTSC_SNES_FPS,
            supports_video=True,
            supports_audio=True,
            supports_state_slots=True,
            supports_skip_dsp=False,
            supports_fork=False,
            supports_wram_write=True,
            allow_opposing_dpad=True,
            movie_core_aliases=("snes9x",),
            tag_states=True,
        )
    )
    register_core(
        CoreSpec(
            id="smedit_snes9x",
            display_name="super_metroid_editor Snes9x (libretro + CPU debug API)",
            kind="libretro",
            core_names=("snes9x",),
            default_options={
                "snes9x_up_down_allowed": "enabled",
                "snes9x_region": "ntsc",
            },
            boot_idle_frames=0,
            input_lag_offset=0,
            native_fps=NTSC_SNES_FPS,
            supports_video=True,
            supports_audio=True,
            supports_state_slots=True,
            supports_skip_dsp=False,
            supports_fork=False,
            supports_wram_write=True,
            allow_opposing_dpad=True,
            tag_states=True,
            prefer_smedit=True,
        )
    )


_register_defaults()


def inspect_cores() -> list[dict[str, Any]]:
    """Return discovery and availability status for every registered core."""
    import shutil
    from retro_harness.libretro import find_libretro_core, find_libsnes_core, find_smedit_core

    rows: list[dict[str, Any]] = []
    for spec in _REGISTRY.values():
        path: str | None = None
        available = False
        if spec.kind == "stable_retro":
            try:
                import stable_retro  # noqa: F401
                available = True
                path = "stable-retro (built-in snes9x 1.54.1)"
            except ImportError:
                available = False
        elif spec.kind == "lsnes":
            exe = shutil.which(os.environ.get("RETRO_SM_LSNES", "lsnes"))
            xvfb = shutil.which("Xvfb")
            available = bool(exe and xvfb)
            path = exe
        elif spec.kind == "libretro":
            if spec.prefer_libsnes:
                found = find_libsnes_core(env_var=spec.env_var)
            elif spec.prefer_smedit:
                found = find_smedit_core()
            else:
                found = find_libretro_core(spec.core_names, env_var=spec.env_var, include_smedit=False)
            available = found is not None
            path = str(found) if found else None
        rows.append(
            {
                "id": spec.id,
                "display_name": spec.display_name,
                "kind": spec.kind,
                "available": available,
                "path": path,
                "native_fps": f"{spec.native_fps.numerator}/{spec.native_fps.denominator} ({spec.fps_float:.6f})",
                "boot_idle_frames": spec.boot_idle_frames,
                "input_lag_offset": spec.input_lag_offset,
                "supports_video": spec.supports_video,
                "supports_audio": spec.supports_audio,
                "supports_state_slots": spec.supports_state_slots,
                "allow_opposing_dpad": spec.allow_opposing_dpad,
            }
        )
    return rows


def _cli(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Inspect and verify registered emulator cores.")
    ap.add_argument("--json", action="store_true", help="Emit JSON output")
    ap.add_argument("--verify", action="store_true", help="Boot available libretro cores and verify determinism")
    ap.add_argument("--core", help="Verify only this core ID")
    ap.add_argument("--rom", type=Path, help="ROM path for --verify")
    ap.add_argument("--frames", type=int, default=30, help="Frames to step during --verify")
    args = ap.parse_args(argv)

    rows = inspect_cores()
    if args.json and not args.verify:
        print(json.dumps(rows, indent=2))
        return 0

    for row in rows:
        status = "OK" if row["available"] else "MISSING"
        print(f"{row['id']:16s} [{status:7s}] {row['display_name']}")
        if row["path"]:
            print(f"                  path: {row['path']}")

    if args.verify:
        if not args.rom or not args.rom.is_file():
            ap.error("--verify requires an existing --rom path")
        import subprocess
        import sys

        targets = [
            r["id"]
            for r in rows
            if r["kind"] == "libretro" and r["available"] and (args.core is None or r["id"] == args.core)
        ]
        if not targets:
            print("no available libretro cores matched")
            return 1
        failed = 0
        for cid in targets:
            # Run each core in a subprocess so one process never loads two libretro cores simultaneously.
            code = (
                "import sys, numpy as np\n"
                "from retro_harness.libretro import make_libretro_env\n"
                "from retro_harness.cores import get_core, detect_state_backend\n"
                f"spec = get_core({cid!r})\n"
                f"env = make_libretro_env({str(args.rom)!r}, backend={cid!r}, render=True, audio=True)\n"
                "try:\n"
                "    env.reset()\n"
                "    idle = np.zeros(12, dtype=np.int8)\n"
                f"    for _ in range({int(args.frames)}): obs, *_ = env.step(idle)\n"
                "    snap = env.em.get_state()\n"
                f"    assert detect_state_backend(snap) == {cid!r}, detect_state_backend(snap)\n"
                "    for _ in range(10): env.step(idle)\n"
                "    ram_a = bytes(env.wram)\n"
                "    env.em.set_state(snap)\n"
                "    for _ in range(10): env.step(idle)\n"
                "    ram_b = bytes(env.wram)\n"
                "    assert ram_a == ram_b, 'WRAM diverged after save/restore'\n"
                "    print(f'PASS {spec.id}: {env.library_name} {env.library_version} '"
                "          f'fps={env.em.get_screen_rate():.6f} audio={env.em.get_audio_rate():.1f} '"
                "          f'obs={None if obs is None else obs.shape} state={env.em.state_size}B '"
                "          f'smedit_debug={env.cpu_debug_api_version}')\n"
                "finally:\n"
                "    env.close()\n"
            )
            res = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
            if res.returncode == 0:
                print(res.stdout.strip())
            else:
                failed += 1
                print(f"FAIL {cid}: {res.stderr.strip() or res.stdout.strip()}")
        return 1 if failed else 0
    return 0


__all__ = [
    "CoreKind",
    "CoreSpec",
    "NTSC_SNES_FPS",
    "PAL_SNES_FPS",
    "STATE_ENVELOPE_MAGIC",
    "core_ids",
    "detect_state_backend",
    "get_core",
    "inspect_cores",
    "raw_state_size",
    "register_core",
    "registered_cores",
    "resolve_movie_backend",
    "tag_state",
    "unwrap_state",
]


if __name__ == "__main__":
    raise SystemExit(_cli())
