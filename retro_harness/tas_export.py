"""TASVideos-compatible SNES movie exporters (``.bk2``, ``.lsmv``, ``.smv``).

Writes shareable, power-on TAS movie files from standard harness SNES-12
action streams (button order ``[B, Y, Select, Start, Up, Down, Left, Right,
A, X, L, R]``):

* **BizHawk ``.bk2``** (``BSNESv115+``, ``BSNES`` Compatibility, ``Snes9x``,
  ``Mesen-S``) with ``Header.txt``, ``Input Log.txt``, core-matched
  ``SyncSettings.json``, ``Comments.txt``, and ``Subtitles.txt``.
  Spec: https://tasvideos.org/Bizhawk/BK2Format
* **lsnes ``.lsmv``** (``bsnes v085 (Compatibility core)``, ``lsnes-rr1``)
  with ``systemid``, ``controlsversion``, ``coreversion``, ``gametype``,
  ``authors``, ``gamename``, ``projectid``, ``rerecords``, ``rom.sha256``,
  ``rom.hint``, ``starttime.*``, ``subtitles``, ``branchname.0``, and
  ``input``.
  Spec: https://tasvideos.org/EmulatorResources/Lsnes/LSMV
* **Snes9x ``.smv``** (v4 / Snes9x 1.51 and v5 / Snes9x 1.52+) binary container
  with 64-byte header, UTF-16LE author metadata, 30-byte ROM info (CRC32 +
  name), gzipped blank SRAM, and 2-byte P1 controller words.
  Spec: https://tasvideos.org/EmulatorResources/Snes9x/SMV
"""

from __future__ import annotations

import gzip
import hashlib
import json
import struct
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Mapping, Sequence

from retro_harness.actions import SNES_ACTION_SIZE
from retro_harness.controls import SNES_BUTTON_NAME_TO_INDEX

MovieFormat = Literal["bk2", "lsmv", "smv"]

# BizHawk 2.x SNES LogKey mnemonic order and character symbols.
BK2_BUTTON_ORDER: tuple[tuple[str, str, int], ...] = (
    ("Up", "U", SNES_BUTTON_NAME_TO_INDEX["UP"]),
    ("Down", "D", SNES_BUTTON_NAME_TO_INDEX["DOWN"]),
    ("Left", "L", SNES_BUTTON_NAME_TO_INDEX["LEFT"]),
    ("Right", "R", SNES_BUTTON_NAME_TO_INDEX["RIGHT"]),
    ("Select", "s", SNES_BUTTON_NAME_TO_INDEX["SELECT"]),
    ("Start", "S", SNES_BUTTON_NAME_TO_INDEX["START"]),
    ("Y", "Y", SNES_BUTTON_NAME_TO_INDEX["Y"]),
    ("B", "B", SNES_BUTTON_NAME_TO_INDEX["B"]),
    ("X", "X", SNES_BUTTON_NAME_TO_INDEX["X"]),
    ("A", "A", SNES_BUTTON_NAME_TO_INDEX["A"]),
    ("L", "l", SNES_BUTTON_NAME_TO_INDEX["L"]),
    ("R", "r", SNES_BUTTON_NAME_TO_INDEX["R"]),
)

# lsnes LSMV gamepad button characters in harness SNES-12 order:
# [B, Y, Select, Start, Up, Down, Left, Right, A, X, L, R]
LSMV_BUTTON_CHARS: tuple[str, ...] = (
    "B", "Y", "s", "S", "u", "d", "l", "r", "A", "X", "L", "R",
)

# SMV normalized 12-bit button order (inverse of super_metroid.tas.smv.parse_smv):
# bits 0..7  -> high byte: Right, Left, Down, Up, Start, Select, Y, B
# bits 8..11 -> low byte upper nibble (bits 4..7): R, L, X, A
SMV_BIT_TO_ENV: tuple[int, ...] = (
    SNES_BUTTON_NAME_TO_INDEX["RIGHT"],
    SNES_BUTTON_NAME_TO_INDEX["LEFT"],
    SNES_BUTTON_NAME_TO_INDEX["DOWN"],
    SNES_BUTTON_NAME_TO_INDEX["UP"],
    SNES_BUTTON_NAME_TO_INDEX["START"],
    SNES_BUTTON_NAME_TO_INDEX["SELECT"],
    SNES_BUTTON_NAME_TO_INDEX["Y"],
    SNES_BUTTON_NAME_TO_INDEX["B"],
    SNES_BUTTON_NAME_TO_INDEX["R"],
    SNES_BUTTON_NAME_TO_INDEX["L"],
    SNES_BUTTON_NAME_TO_INDEX["X"],
    SNES_BUTTON_NAME_TO_INDEX["A"],
)

_IDX_UP = SNES_BUTTON_NAME_TO_INDEX["UP"]
_IDX_DOWN = SNES_BUTTON_NAME_TO_INDEX["DOWN"]
_IDX_LEFT = SNES_BUTTON_NAME_TO_INDEX["LEFT"]
_IDX_RIGHT = SNES_BUTTON_NAME_TO_INDEX["RIGHT"]

_SMV_SIGNATURE = b"SMV\x1a"
_DEFAULT_BIZHAWK_EMU_VERSION = "Version 2.11.1"


@dataclass(frozen=True)
class MovieSubtitle:
    """One timed text subtitle for ``.bk2`` or ``.lsmv``."""

    frame: int
    duration: int
    text: str
    x: int = 0
    y: int = 0
    color: str = "FFFFFFFF"


@dataclass
class MovieExportMetadata:
    """Header, ROM, and provenance metadata for exported TAS movies."""

    author: str = "retro_harness"
    game_name: str = "Super Metroid (Japan, USA) (En,Ja)"
    rom_sha1: str | None = None
    rom_sha256: str | None = None
    rom_crc32: str | None = None
    rerecord_count: int = 0
    pal: bool = False
    backend: str | None = None
    core: str | None = None
    emu_version: str | None = None
    board_name: str | None = "LOROM-RAM"
    project_id: str | None = None
    comments: list[str] = field(default_factory=list)
    subtitles: list[MovieSubtitle] = field(default_factory=list)
    sync_settings: Mapping[str, Any] | None = None
    include_p2: bool | None = None
    smv_version: int = 4  # 4 = Snes9x 1.51, 5 = Snes9x 1.52+
    lsmv_core_version: str = "bsnes v085 (Compatibility core)"
    lsmv_start_second: int = 1000000000
    lsmv_start_subsecond: int = 0


def default_format_for_backend(backend: str | None) -> MovieFormat:
    """Choose the primary TASVideos container format for a given core backend."""
    if backend in ("bsnes_v085", "lsnes"):
        return "lsmv"
    if backend in ("bsnes", "mesen_s"):
        return "bk2"
    if backend in ("snes9x", "snes9x_libretro", "smedit_snes9x"):
        return "bk2"
    return "bk2"


def default_bk2_core_for_backend(backend: str | None) -> str:
    """Map a ``retro_harness`` backend ID to its BizHawk ``Header.txt`` ``Core`` name."""
    mapping = {
        "bsnes": "BSNESv115+",
        "bsnes_v085": "BSNES",
        "lsnes": "BSNES",
        "snes9x": "Snes9x",
        "snes9x_libretro": "Snes9x",
        "smedit_snes9x": "Snes9x",
        "mesen_s": "Mesen-S",
    }
    return mapping.get(backend or "", "BSNESv115+")


def default_bk2_sync_settings(core: str, *, pal: bool = False) -> dict[str, Any] | None:
    """Return BizHawk 2.x ``SyncSettings.json`` matching our deterministic core options."""
    norm = core.strip().lower()
    if norm == "bsnesv115+":
        return {
            "o": {
                "$type": "BizHawk.Emulation.Cores.Nintendo.BSNES.BsnesCore+SnesSyncSettings, BizHawk.Emulation.Cores",
                "LeftPort": 1,
                "RightPort": 0,
                "LimitAnalogChangeSensitivity": True,
                "Entropy": 0,  # 0 = None (matches bsnes_entropy=None)
                "RegionOverride": 2 if pal else 0,
                "Hotfixes": False,
                "FastPPU": False,
                "FastDSP": False,
                "FastCoprocessors": False,
                "UseSGB2": True,
                "SatellaviewCartridge": 0,
                "UseRealTime": False,
                "InitialTime": "2010-01-01T00:00:00",
            }
        }
    if norm == "bsnes":
        return {
            "o": {
                "$type": "BizHawk.Emulation.Cores.Nintendo.SNES.LibsnesCore+SnesSyncSettings, BizHawk.Emulation.Cores",
                "Profile": "Compatibility",
            }
        }
    if norm == "snes9x":
        return {
            "o": {
                "$type": "BizHawk.Emulation.Cores.Nintendo.SNES9X.Snes9x+SyncSettings, BizHawk.Emulation.Cores",
            }
        }
    return None


def _normalize_frame(frame: Sequence[int], *, strip_opposing_dpad: bool = False) -> list[int]:
    out = [1 if int(v) else 0 for v in frame[:SNES_ACTION_SIZE]]
    if len(out) < SNES_ACTION_SIZE:
        out.extend([0] * (SNES_ACTION_SIZE - len(out)))
    if strip_opposing_dpad:
        if out[_IDX_LEFT] and out[_IDX_RIGHT]:
            out[_IDX_LEFT] = 0
            out[_IDX_RIGHT] = 0
        if out[_IDX_UP] and out[_IDX_DOWN]:
            out[_IDX_UP] = 0
            out[_IDX_DOWN] = 0
    return out


def _normalize_frames_and_resets(
    frames: Sequence[Sequence[int]],
    resets: Sequence[bool] | None = None,
    *,
    strip_opposing_dpad: bool = False,
    prepend_idle: int = 0,
) -> tuple[list[list[int]], list[bool]]:
    if prepend_idle < 0:
        raise ValueError(f"prepend_idle must be >= 0, got {prepend_idle}")
    norm_frames = [[0] * SNES_ACTION_SIZE for _ in range(prepend_idle)]
    norm_frames.extend(
        _normalize_frame(fr, strip_opposing_dpad=strip_opposing_dpad) for fr in frames
    )
    if not norm_frames:
        raise ValueError("cannot export a TAS movie with 0 input frames")
    if resets is None:
        norm_resets = [False] * len(norm_frames)
    else:
        if len(resets) != len(frames):
            raise ValueError(f"resets length ({len(resets)}) != frames length ({len(frames)})")
        norm_resets = [False] * prepend_idle + [bool(r) for r in resets]
    return norm_frames, norm_resets


def frame_to_bk2_p1(frame: Sequence[int]) -> str:
    """Format one SNES-12 frame as a 12-char BizHawk P1 mnemonic string."""
    return "".join(ch if int(frame[idx]) else "." for _, ch, idx in BK2_BUTTON_ORDER)


def frame_to_lsmv_p1(frame: Sequence[int]) -> str:
    """Format one SNES-12 frame as a 12-char lsnes P1 button string."""
    return "".join(
        LSMV_BUTTON_CHARS[i] if int(frame[i]) else "." for i in range(SNES_ACTION_SIZE)
    )


def frame_to_smv_bytes(frame: Sequence[int], *, reset: bool = False) -> bytes:
    """Encode one SNES-12 frame (or reset) as a 2-byte Snes9x ``.smv`` P1 sample."""
    if reset:
        return b"\xff\xff"
    word = 0
    for bit, env_idx in enumerate(SMV_BIT_TO_ENV):
        if int(frame[env_idx]):
            word |= 1 << bit
    low = (word >> 4) & 0xF0
    high = word & 0xFF
    return bytes((low, high))


def _zip_write_bytes(zf: zipfile.ZipFile, name: str, data: bytes) -> None:
    info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = 0o644 << 16
    zf.writestr(info, data)


def _zip_write_text(zf: zipfile.ZipFile, name: str, text: str) -> None:
    _zip_write_bytes(zf, name, text.encode("utf-8"))


def write_bk2(
    frames: Sequence[Sequence[int]],
    output_path: Path | str,
    *,
    resets: Sequence[bool] | None = None,
    meta: MovieExportMetadata | None = None,
    strip_opposing_dpad: bool = False,
    prepend_idle: int = 0,
) -> Path:
    """Write a TASVideos-compatible BizHawk ``.bk2`` archive."""
    m = meta or MovieExportMetadata()
    norm_frames, norm_resets = _normalize_frames_and_resets(
        frames, resets, strip_opposing_dpad=strip_opposing_dpad, prepend_idle=prepend_idle
    )
    core = m.core or default_bk2_core_for_backend(m.backend)
    emu_version = m.emu_version or _DEFAULT_BIZHAWK_EMU_VERSION
    include_p2 = m.include_p2 if m.include_p2 is not None else (core.strip().lower() == "bsnes")

    header_lines = [
        "MovieVersion BizHawk v2.0.0",
        f"Author {m.author or 'retro_harness'}",
        f"emuVersion {emu_version}",
        f"OriginalEmuVersion {emu_version}",
        "Platform SNES",
        f"GameName {m.game_name}",
    ]
    if m.rom_sha1:
        header_lines.append(f"SHA1 {m.rom_sha1.strip().upper()}")
    if m.board_name:
        header_lines.append(f"BoardName {m.board_name}")
    header_lines.append(f"Core {core}")
    header_lines.append(f"rerecordCount {int(m.rerecord_count)}")
    header_lines.append("StartsFromSavestate False")
    if m.pal:
        header_lines.append("PAL True")

    p1_key = "".join(f"#P1 {name}|" for name, _, _ in BK2_BUTTON_ORDER)
    p2_key = "".join(f"#P2 {name}|" for name, _, _ in BK2_BUTTON_ORDER) if include_p2 else ""
    log_key = f"LogKey:#Reset|Power|{p1_key}{p2_key}"

    input_lines = ["[Input]", log_key]
    p2_suffix = "............|" if include_p2 else ""
    for fr, is_reset in zip(norm_frames, norm_resets):
        ctrl = "R." if is_reset else ".."
        input_lines.append(f"|{ctrl}|{frame_to_bk2_p1(fr)}|{p2_suffix}")
    input_lines.append("[/Input]")

    sub_lines = [
        f"subtitle {sub.frame} {sub.x} {sub.y} {sub.duration} {sub.color} {sub.text}"
        for sub in m.subtitles
    ]
    comments_text = "\r\n".join(m.comments) + "\r\n" if m.comments else "\r\n"
    subtitles_text = "\r\n".join(sub_lines) + "\r\n" if sub_lines else "\r\n"

    sync_obj = m.sync_settings if m.sync_settings is not None else default_bk2_sync_settings(core, pal=m.pal)

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w") as zf:
        _zip_write_text(zf, "Header.txt", "\r\n".join(header_lines) + "\r\n")
        _zip_write_text(zf, "Input Log.txt", "\r\n".join(input_lines) + "\r\n")
        _zip_write_text(zf, "Comments.txt", comments_text)
        _zip_write_text(zf, "Subtitles.txt", subtitles_text)
        if sync_obj is not None:
            _zip_write_text(zf, "SyncSettings.json", json.dumps(sync_obj, separators=(",", ":")) + "\r\n")
    return out


def _encode_lsmv_rrdata(rerecord_count: int, seed_hex: str) -> bytes:
    """Encode an lsnes ``rrdata`` binary stream whose decoded count equals ``rerecord_count``."""
    count = max(0, int(rerecord_count))
    if count == 0:
        return b""
    # lsnes rrdata_set::count returns (sum(repeats) - 1), so emit total = count + 1.
    remaining = count + 1
    base = int.from_bytes(hashlib.sha256(seed_hex.encode("utf-8")).digest(), "big")
    out = bytearray()
    max_run = 16843009
    while remaining > 0:
        rep = min(remaining, max_run)
        raw32 = (base & ((1 << 256) - 1)).to_bytes(32, "big")
        if rep == 1:
            out.append(0x00)
            out.extend(raw32)
        elif rep <= 257:
            out.append(0x20)
            out.extend(raw32)
            out.append(rep - 2)
        elif rep <= 65793:
            out.append(0x40)
            out.extend(raw32)
            n = rep - 258
            out.extend(((n >> 8) & 0xFF, n & 0xFF))
        else:
            out.append(0x60)
            out.extend(raw32)
            n = rep - 65794
            out.extend(((n >> 16) & 0xFF, (n >> 8) & 0xFF, n & 0xFF))
        base += rep
        remaining -= rep
    return bytes(out)


def write_lsmv(
    frames: Sequence[Sequence[int]],
    output_path: Path | str,
    *,
    resets: Sequence[bool] | None = None,
    meta: MovieExportMetadata | None = None,
    strip_opposing_dpad: bool = False,
    prepend_idle: int = 0,
) -> Path:
    """Write a TASVideos-compatible lsnes ``.lsmv`` archive (``bsnes v085``)."""
    m = meta or MovieExportMetadata()
    norm_frames, norm_resets = _normalize_frames_and_resets(
        frames, resets, strip_opposing_dpad=strip_opposing_dpad, prepend_idle=prepend_idle
    )

    input_lines = [
        f"{'FR' if is_reset else 'F.'} 0 0|{frame_to_lsmv_p1(fr)}"
        for fr, is_reset in zip(norm_frames, norm_resets)
    ]
    input_text = "\n".join(input_lines) + "\n"

    project_id = m.project_id
    if not project_id:
        h = hashlib.sha1()
        h.update((m.rom_sha256 or m.rom_sha1 or m.game_name).encode("utf-8"))
        h.update(input_text.encode("utf-8"))
        project_id = h.hexdigest()

    gametype = "snes_pal" if m.pal else "snes_ntsc"
    sub_lines = [f"{sub.frame} {sub.duration} {sub.text}" for sub in m.subtitles]
    subtitles_text = "\n".join(sub_lines) + ("\n" if sub_lines else "")

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w") as zf:
        _zip_write_text(zf, "systemid", "lsnes-rr1\n")
        _zip_write_text(zf, "controlsversion", "0\n")
        _zip_write_text(zf, "coreversion", f"{m.lsmv_core_version}\n")
        _zip_write_text(zf, "gametype", f"{gametype}\n")
        _zip_write_text(zf, "authors", f"{m.author}\n" if m.author else "")
        _zip_write_text(zf, "gamename", f"{m.game_name}\n")
        _zip_write_text(zf, "projectid", f"{project_id}\n")
        _zip_write_text(zf, "rerecords", f"{int(m.rerecord_count)}\n")
        _zip_write_bytes(zf, "rrdata", _encode_lsmv_rrdata(int(m.rerecord_count), project_id))
        if m.rom_sha256:
            _zip_write_text(zf, "rom.sha256", f"{m.rom_sha256.strip().lower()}\n")
        _zip_write_text(zf, "rom.hint", f"{m.game_name}\n")
        _zip_write_text(zf, "starttime.second", f"{int(m.lsmv_start_second)}\n")
        _zip_write_text(zf, "starttime.subsecond", f"{int(m.lsmv_start_subsecond)}\n")
        _zip_write_text(zf, "branchname.0", "\n")
        _zip_write_text(zf, "subtitles", subtitles_text)
        _zip_write_text(zf, "input", input_text)
    return out


def write_smv(
    frames: Sequence[Sequence[int]],
    output_path: Path | str,
    *,
    resets: Sequence[bool] | None = None,
    meta: MovieExportMetadata | None = None,
    strip_opposing_dpad: bool = False,
    prepend_idle: int = 0,
) -> Path:
    """Write a TASVideos-compatible Snes9x ``.smv`` binary movie (v4 / v5)."""
    m = meta or MovieExportMetadata()
    version = int(m.smv_version)
    if version not in (4, 5):
        raise ValueError(f"unsupported SMV export version {version}; expected 4 (1.51) or 5 (1.52+)")

    norm_frames, norm_resets = _normalize_frames_and_resets(
        frames, resets, strip_opposing_dpad=strip_opposing_dpad, prepend_idle=prepend_idle
    )

    controller_data = b"".join(
        frame_to_smv_bytes(fr, reset=is_reset)
        for fr, is_reset in zip(norm_frames, norm_resets)
    )
    uid = struct.unpack(
        "<I",
        hashlib.sha256(controller_data).digest()[:4],
    )[0]

    author_bytes = (m.author or "retro_harness").encode("utf-16le") + b"\x00\x00"

    has_rom_info = bool(m.rom_crc32 or m.game_name)
    rom_info = b""
    sync_flags = 0x00
    if has_rom_info:
        sync_flags = 0x41  # bit0 (data_exists) + bit6 (has_rom_info)
        crc_val = int(m.rom_crc32, 16) if m.rom_crc32 else 0
        rom_name_ascii = (m.game_name or "Super Metroid").encode("ascii", errors="replace")[:23]
        rom_name_padded = rom_name_ascii.ljust(23, b"\x00")
        rom_info = b"\x00\x00\x00" + struct.pack("<I", crc_val & 0xFFFFFFFF) + rom_name_padded
        assert len(rom_info) == 30

    header_size = 64
    savestate_offset = header_size + len(author_bytes) + len(rom_info)
    # Power-on reset SMV embeds gzipped initial SRAM (empty = blank battery RAM).
    sram_gz = gzip.compress(b"", mtime=0)
    controller_data_offset = savestate_offset + len(sram_gz)

    movie_options = 0x01 | (0x02 if m.pal else 0x00)  # bit0 = starts_from_reset, bit1 = PAL
    header = bytearray(header_size)
    header[0:4] = _SMV_SIGNATURE
    struct.pack_into("<I", header, 0x04, version)
    struct.pack_into("<I", header, 0x08, uid)
    struct.pack_into("<I", header, 0x0C, int(m.rerecord_count) & 0xFFFFFFFF)
    struct.pack_into("<I", header, 0x10, max(0, len(norm_frames) - 1))
    header[0x14] = 0x01  # P1 controller enabled
    header[0x15] = movie_options
    header[0x16] = 0x00
    header[0x17] = sync_flags
    struct.pack_into("<I", header, 0x18, savestate_offset)
    struct.pack_into("<I", header, 0x1C, controller_data_offset)
    struct.pack_into("<I", header, 0x20, len(norm_frames))  # num_samples (v4/v5)
    header[0x24] = 0x01  # Port 1: standard joypad
    header[0x25] = 0x00  # Port 2: none

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(bytes(header) + author_bytes + rom_info + sram_gz + controller_data)
    return out


def infer_movie_format(path: Path | str) -> MovieFormat:
    """Infer TAS movie format from file extension (``.bk2``, ``.lsmv``, ``.smv``)."""
    suffix = Path(path).suffix.lower()
    if suffix == ".bk2":
        return "bk2"
    if suffix == ".lsmv":
        return "lsmv"
    if suffix == ".smv":
        return "smv"
    raise ValueError(f"unsupported TAS movie extension {suffix!r}; expected .bk2, .lsmv, or .smv")


def export_movie(
    frames: Sequence[Sequence[int]],
    output_path: Path | str,
    *,
    fmt: MovieFormat | None = None,
    resets: Sequence[bool] | None = None,
    meta: MovieExportMetadata | None = None,
    strip_opposing_dpad: bool = False,
    prepend_idle: int = 0,
) -> Path:
    """Export SNES-12 frames to a TASVideos-compatible ``.bk2``, ``.lsmv``, or ``.smv`` file."""
    target = Path(output_path)
    resolved_fmt = fmt or infer_movie_format(target)
    if resolved_fmt == "bk2":
        return write_bk2(
            frames,
            target,
            resets=resets,
            meta=meta,
            strip_opposing_dpad=strip_opposing_dpad,
            prepend_idle=prepend_idle,
        )
    if resolved_fmt == "lsmv":
        return write_lsmv(
            frames,
            target,
            resets=resets,
            meta=meta,
            strip_opposing_dpad=strip_opposing_dpad,
            prepend_idle=prepend_idle,
        )
    if resolved_fmt == "smv":
        return write_smv(
            frames,
            target,
            resets=resets,
            meta=meta,
            strip_opposing_dpad=strip_opposing_dpad,
            prepend_idle=prepend_idle,
        )
    raise ValueError(f"unsupported movie format {resolved_fmt!r}")


__all__ = [
    "BK2_BUTTON_ORDER",
    "LSMV_BUTTON_CHARS",
    "MovieExportMetadata",
    "MovieFormat",
    "MovieSubtitle",
    "SMV_BIT_TO_ENV",
    "default_bk2_core_for_backend",
    "default_bk2_sync_settings",
    "default_format_for_backend",
    "export_movie",
    "frame_to_bk2_p1",
    "frame_to_lsmv_p1",
    "frame_to_smv_bytes",
    "infer_movie_format",
    "write_bk2",
    "write_lsmv",
    "write_smv",
]
