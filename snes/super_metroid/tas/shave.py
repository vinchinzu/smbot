"""TAS frame-shaving toolkit for Super Metroid (``bsnes_v085`` / ``.lsmv``).

Single reproducible module implementing the E0–E4 frame-shaving workflow:

* ``export`` — patch an existing ``.lsmv`` archive while preserving Sniq's
  verbatim ``rrdata``, ``projectid``, ``rom.sha256``, ``rom.hint``,
  ``coreversion``, and ``starttime.*`` (never stripping opposing D-pad frames,
  never putting tool names in ``authors``, and omitting subtitles by default).
* ``diff`` — compare two ``.lsmv`` movies (input diffs, opposing-D-pad audit,
  and TASVideos metadata check).
* ``verify`` — cold power-on replay on ``bsnes_v085`` (or any registered
  multi-core backend) asserting ship boarding (``pose == 0x009B``), takeoff
  (``gs == 0x26``), credits (``gs == 0x27``), and per-room lag counts; can also
  dump per-room/periodic savestates and compact WRAM traces.
* ``cross-core`` — replay original and shaved movies from power-on across
  multiple SNES cores (e.g. ``bsnes_v085`` Compatibility, ``bsnes_v085``
  Accuracy via ``--accuracy-core``, ``bsnes`` v115+, ``mesen_s``, ``snes9x``)
  to verify the frame gap is real hardware/gameplay behavior, not an emulator
  artifact.
* ``sweep`` — parallel zero-RNG-shift lag-dodge sweep from a saved room state.
* ``repair`` — automatic downstream single-lag repair when a local shave
  causes a downstream NMI/DMA phase lag frame.

Run from the ``multicore`` worktree (or with it first on ``PYTHONPATH``) when
using ``bsnes_v085`` / ``bsnes`` / ``mesen_s``::

    PYTHONPATH=/path/to/super_metroid-multicore:$PWD:$PWD/snes \\
      QT_QPA_PLATFORM=offscreen SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy \\
      .venv/bin/python -m super_metroid.tas.shave verify \\
        snes/super_metroid/recordings/sniq_any_3653M_shaved_minus6f.lsmv
"""

from __future__ import annotations

import argparse
import collections
import concurrent.futures
import difflib
import json
import os
import sys
import time
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np

from retro_harness.actions import SNES_ACTION_SIZE
from retro_harness.controls import SNES_BUTTON_NAME_TO_INDEX, SNES_BUTTON_NAMES
from super_metroid.tas.lsmv import LsmvMovie, _open_lsmv_zip, parse_lsmv

# lsnes LSMV P1 button characters in harness SNES-12 order:
# [B, Y, Select, Start, Up, Down, Left, Right, A, X, L, R]
LSMV_BUTTON_CHARS: tuple[str, ...] = (
    "B", "Y", "s", "S", "u", "d", "l", "r", "A", "X", "L", "R",
)
_BITS_U16 = (1 << np.arange(16, dtype=np.int64)).astype(np.int64)

# Standard 16-bit WRAM addresses traced during power-on replay & sweeps.
TRACE_ADDRS: dict[str, int] = {
    "room": 0x079B,
    "gs": 0x0998,
    "pose": 0x0A1C,
    "rng": 0x05E5,
    "fcnt": 0x05B6,
    "fcnt_lag": 0x05B8,
    "x": 0x0AF6,
    "x_sub": 0x0AF8,
    "y": 0x0AFA,
    "y_sub": 0x0AFC,
    "vx": 0x0B42,
    "vy": 0x0B2E,
    "energy": 0x09C2,
    "timer": 0x0943,
}

DEFAULT_TAIL_FRAMES = 700
SHIP_BOARD_POSE = 0x009B
GS_PLAY = 0x0008
GS_DOOR_START = 0x0009
GS_TAKEOFF = 0x0026
GS_CREDITS = 0x0027

# Low-side-effect buttons used for zero-RNG lag-dodge sweeps & repairs.
DEFAULT_FUZZ_BUTTONS: tuple[str, ...] = ("Y", "SELECT", "L", "R", "X", "UP")


def frame_to_mask(frame: Sequence[int]) -> int:
    """Convert a 12-element SNES action vector to a libretro/fastcore uint16 bitmask."""
    mask = 0
    for i, v in enumerate(frame[:SNES_ACTION_SIZE]):
        if int(v):
            mask |= 1 << i
    return mask


def mask_to_frame(mask: int) -> list[int]:
    """Convert a uint16 SNES button bitmask back to a 12-element SNES action list."""
    return [1 if (mask & (1 << i)) else 0 for i in range(SNES_ACTION_SIZE)]


def frames_to_masks(frames: Sequence[Sequence[int]], *, tail: int = 0) -> np.ndarray:
    """Pack a sequence of SNES-12 frames into a contiguous uint16 mask array."""
    n = len(frames)
    arr = np.zeros(n + max(0, tail), dtype=np.uint16)
    if n:
        mat = np.asarray(frames, dtype=np.uint8)
        if mat.ndim == 2 and mat.shape[1] >= SNES_ACTION_SIZE:
            arr[:n] = ((mat[:, :SNES_ACTION_SIZE] != 0) * _BITS_U16[:SNES_ACTION_SIZE]).sum(
                axis=1, dtype=np.uint16
            )
        else:
            for i, fr in enumerate(frames):
                arr[i] = frame_to_mask(fr)
    return arr


def frame_to_lsmv_p1(frame: Sequence[int]) -> str:
    """Format one SNES-12 frame as a 12-char lsnes P1 button string."""
    return "".join(
        LSMV_BUTTON_CHARS[i] if int(frame[i]) else "." for i in range(SNES_ACTION_SIZE)
    )


def button_names_to_mask(buttons: Sequence[str] | str) -> int:
    """Parse ``"Y+X"`` or ``["Y", "X"]`` into a uint16 button bitmask."""
    if isinstance(buttons, str):
        parts = [p.strip().upper() for p in buttons.replace(",", "+").split("+") if p.strip()]
    else:
        parts = [str(p).strip().upper() for p in buttons if str(p).strip()]
    mask = 0
    for name in parts:
        if name not in SNES_BUTTON_NAME_TO_INDEX:
            raise ValueError(f"unknown SNES button {name!r}; known: {SNES_BUTTON_NAMES}")
        mask |= 1 << SNES_BUTTON_NAME_TO_INDEX[name]
    return mask


def mask_to_button_names(mask: int) -> str:
    """Format a uint16 button mask as e.g. ``"B+LEFT+L"`` or ``"."``."""
    names = [SNES_BUTTON_NAMES[i] for i in range(SNES_ACTION_SIZE) if mask & (1 << i)]
    return "+".join(names) if names else "."


def count_opposing_dpad(masks: np.ndarray | Sequence[int]) -> tuple[int, int]:
    """Return ``(left_right_count, up_down_count)`` across an input stream."""
    lr_bits = (1 << SNES_BUTTON_NAME_TO_INDEX["LEFT"]) | (1 << SNES_BUTTON_NAME_TO_INDEX["RIGHT"])
    ud_bits = (1 << SNES_BUTTON_NAME_TO_INDEX["UP"]) | (1 << SNES_BUTTON_NAME_TO_INDEX["DOWN"])
    arr = np.asarray(masks, dtype=np.uint16)
    lr = int(np.count_nonzero((arr & lr_bits) == lr_bits))
    ud = int(np.count_nonzero((arr & ud_bits) == ud_bits))
    return lr, ud


@dataclass(frozen=True)
class InputEdit:
    """Atomic edit applied to a movie's uint16 input stream.

    * ``op="xor"`` — XOR ``mask`` into ``frames[frame : frame + dur]``
    * ``op="set"`` — OR ``mask`` into ``frames[frame : frame + dur]``
    * ``op="clear"`` — AND ``~mask`` into ``frames[frame : frame + dur]``
    * ``op="replace"`` — set ``frames[frame : frame + dur] = mask``
    * ``op="delete"`` — remove ``dur`` frames starting at ``frame``
    * ``op="insert"`` — insert ``dur`` copies of ``mask`` before ``frame``
    """

    op: str
    frame: int
    mask: int = 0
    dur: int = 1


def apply_edits(masks: np.ndarray, edits: Sequence[InputEdit]) -> np.ndarray:
    """Apply a sequence of :class:`InputEdit` operations in order, returning a new array."""
    buf = [int(x) for x in masks]
    for ed in edits:
        f = int(ed.frame)
        d = max(1, int(ed.dur))
        if ed.op == "xor":
            for i in range(f, min(len(buf), f + d)):
                buf[i] ^= int(ed.mask)
        elif ed.op == "set":
            for i in range(f, min(len(buf), f + d)):
                buf[i] |= int(ed.mask)
        elif ed.op == "clear":
            inv = (~int(ed.mask)) & 0xFFFF
            for i in range(f, min(len(buf), f + d)):
                buf[i] &= inv
        elif ed.op == "replace":
            for i in range(f, min(len(buf), f + d)):
                buf[i] = int(ed.mask) & 0xFFFF
        elif ed.op == "delete":
            del buf[f : f + d]
        elif ed.op == "insert":
            buf[f:f] = [int(ed.mask) & 0xFFFF] * d
        else:
            raise ValueError(f"unsupported edit op: {ed.op!r}")
    return np.asarray(buf, dtype=np.uint16)


# ---- Metadata-preserving .lsmv export & audit -------------------------------


def _detect_input_prefix(raw_input_text: str) -> str:
    """Preserve the base movie's exact port header prefix (e.g. ``'F. 0 0|'``)."""
    for line in raw_input_text.splitlines():
        if "|" in line and line.startswith("F"):
            head, _, _ = line.partition("|")
            # Replace reset flag char (index 1) with placeholder '.'.
            if len(head) >= 2:
                return f"F.{head[2:]}|"
            return "F.|"
    return "F. 0 0|"


def export_patched_lsmv(
    base_lsmv: Path | str,
    frames: Sequence[Sequence[int]] | np.ndarray,
    output_path: Path | str,
    *,
    authors: str | None = None,
    rerecords: int | None = None,
    extra_rerecords: int = 0,
    resets: Sequence[bool] | None = None,
    subtitles: Sequence[tuple[int, int, str]] | None = None,
    strip_subtitles: bool = True,
    preserve_rrdata: bool = True,
) -> Path:
    """Write a modified ``.lsmv`` by cloning ``base_lsmv`` verbatim and updating ``input``.

    Preserves ``rrdata`` (e.g. Sniq's 20,601-byte rerecord log), ``projectid``,
    ``rom.sha256``, ``rom.hint``, ``coreversion``, ``gametype``, ``starttime.*``,
    and all other base members byte-for-byte. Opposing D-pad inputs are NEVER
    stripped.
    """
    base_path = Path(base_lsmv)
    out_path = Path(output_path)

    if isinstance(frames, np.ndarray) and frames.ndim == 1:
        frame_rows = [mask_to_frame(int(m)) for m in frames]
    else:
        frame_rows = [[1 if int(v) else 0 for v in fr[:SNES_ACTION_SIZE]] for fr in frames]

    if not frame_rows:
        raise ValueError("cannot export .lsmv with 0 frames")

    if resets is None:
        norm_resets = [False] * len(frame_rows)
    else:
        if len(resets) != len(frame_rows):
            raise ValueError(f"resets length ({len(resets)}) != frames length ({len(frame_rows)})")
        norm_resets = [bool(r) for r in resets]

    with _open_lsmv_zip(base_path) as src:
        base_members = {info.filename: src.read(info.filename) for info in src.infolist()}

    base_input_text = base_members["input"].decode("utf-8", errors="replace")
    prefix = _detect_input_prefix(base_input_text)
    head_tail = prefix[2:-1]  # e.g. " 0 0"
    input_lines = [
        f"{'FR' if is_reset else 'F.'}{head_tail}|{frame_to_lsmv_p1(fr)}"
        for fr, is_reset in zip(frame_rows, norm_resets)
    ]
    new_input_bytes = ("\n".join(input_lines) + "\n").encode("utf-8")

    if not preserve_rrdata:
        raise ValueError("preserve_rrdata=False is disabled to comply with TASVideos metadata rules")

    base_rr = int(base_members.get("rerecords", b"0").decode("utf-8", errors="replace").strip() or "0")
    if rerecords is not None:
        final_rr = int(rerecords)
    else:
        final_rr = base_rr + int(extra_rerecords)

    if subtitles is not None:
        sub_text = "".join(f"{int(f)} {int(d)} {t}\n" for f, d, t in subtitles)
        new_sub_bytes = sub_text.encode("utf-8")
    elif strip_subtitles:
        new_sub_bytes = b""
    else:
        new_sub_bytes = base_members.get("subtitles", b"")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED) as dst:
        for name, data in base_members.items():
            if name == "input":
                dst.writestr(name, new_input_bytes)
            elif name == "authors" and authors is not None:
                text = authors.strip()
                dst.writestr(name, (text + "\n").encode("utf-8") if text else b"")
            elif name == "rerecords":
                dst.writestr(name, f"{final_rr}\n".encode("utf-8"))
            elif name == "subtitles":
                dst.writestr(name, new_sub_bytes)
            else:
                dst.writestr(name, data)
        if "authors" not in base_members and authors is not None:
            text = authors.strip()
            dst.writestr("authors", (text + "\n").encode("utf-8") if text else b"")
    return out_path


def audit_lsmv_pair(base_path: Path | str, edited_path: Path | str) -> dict[str, Any]:
    """Compare ``edited_path`` against ``base_path`` for input diffs and TASVideos metadata."""
    base = parse_lsmv(base_path)
    edited = parse_lsmv(edited_path)

    with _open_lsmv_zip(Path(base_path)) as zb:
        base_files = {i.filename: zb.read(i.filename) for i in zb.infolist()}
    with _open_lsmv_zip(Path(edited_path)) as ze:
        edit_files = {i.filename: ze.read(i.filename) for i in ze.infolist()}

    base_masks = frames_to_masks(base.frames)
    edit_masks = frames_to_masks(edited.frames)
    base_lr, base_ud = count_opposing_dpad(base_masks)
    edit_lr, edit_ud = count_opposing_dpad(edit_masks)

    # Locate changed span quickly (exact prefix & suffix match)
    n_min = min(len(base.raw_p1), len(edited.raw_p1))
    prefix_eq = 0
    while prefix_eq < n_min and base.raw_p1[prefix_eq] == edited.raw_p1[prefix_eq]:
        prefix_eq += 1
    suffix_eq = 0
    while (
        suffix_eq < (n_min - prefix_eq)
        and base.raw_p1[-1 - suffix_eq] == edited.raw_p1[-1 - suffix_eq]
    ):
        suffix_eq += 1

    b_slice = base.raw_p1[prefix_eq : len(base.raw_p1) - suffix_eq]
    e_slice = edited.raw_p1[prefix_eq : len(edited.raw_p1) - suffix_eq]
    sm = difflib.SequenceMatcher(None, b_slice, e_slice, autojunk=False)
    hunks = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        hunks.append(
            {
                "op": tag,
                "base_range": [prefix_eq + i1, prefix_eq + i2],
                "edit_range": [prefix_eq + j1, prefix_eq + j2],
                "base_p1": b_slice[i1:i2],
                "edit_p1": e_slice[j1:j2],
            }
        )

    issues: list[str] = []
    if base_files.get("rrdata") != edit_files.get("rrdata"):
        issues.append(
            f"rrdata mismatch: base={len(base_files.get('rrdata', b''))}B "
            f"edited={len(edit_files.get('rrdata', b''))}B"
        )
    if base_files.get("rom.sha256") != edit_files.get("rom.sha256"):
        issues.append("rom.sha256 mismatch")
    if base_files.get("coreversion") != edit_files.get("coreversion"):
        issues.append("coreversion mismatch")
    if any(k.startswith("savestate") or k.startswith("sram") for k in edit_files):
        issues.append("contains savestate or SRAM (not power-on)")
    authors_str = edit_files.get("authors", b"").decode("utf-8", errors="replace").strip()
    if "retro_harness" in authors_str.lower() or "shave" in authors_str.lower():
        issues.append(f"authors mentions tool/edit label: {authors_str!r}")
    sub_str = edit_files.get("subtitles", b"").decode("utf-8", errors="replace").strip()
    if sub_str:
        issues.append(f"non-empty subtitles ({len(sub_str.splitlines())} lines)")

    return {
        "base_frames": base.num_frames,
        "edited_frames": edited.num_frames,
        "frame_delta": edited.num_frames - base.num_frames,
        "prefix_identical_frames": prefix_eq,
        "suffix_identical_frames": suffix_eq,
        "hunks": hunks,
        "base_opposing_dpad": {"lr": base_lr, "ud": base_ud},
        "edited_opposing_dpad": {"lr": edit_lr, "ud": edit_ud},
        "rrdata_bytes": {
            "base": len(base_files.get("rrdata", b"")),
            "edited": len(edit_files.get("rrdata", b"")),
            "identical": base_files.get("rrdata") == edit_files.get("rrdata"),
        },
        "rerecords": {
            "base": base.meta.get("rerecords"),
            "edited": edited.meta.get("rerecords"),
        },
        "authors": authors_str,
        "subtitles_lines": len(sub_str.splitlines()) if sub_str else 0,
        "metadata_issues": issues,
    }


# ---- Multi-core emulator loading & replay -----------------------------------


def _load_multicore_libretro():
    """Import ``(cores_mod, libretro_mod)`` from current tree or sibling ``multicore`` worktree."""
    try:
        import retro_harness.cores as cores_mod
        import retro_harness.libretro as libretro_mod

        return cores_mod, libretro_mod
    except ImportError:
        pass

    import importlib.util

    candidates: list[Path] = []
    env_dir = os.environ.get("RETRO_MULTICORE_DIR")
    if env_dir:
        candidates.append(Path(env_dir).expanduser())
    repo_root = Path(__file__).resolve().parents[3]
    candidates.append(repo_root.parent / f"{repo_root.name}-multicore")

    for root in candidates:
        cores_py = root / "retro_harness" / "cores.py"
        libretro_py = root / "retro_harness" / "libretro.py"
        if cores_py.is_file() and libretro_py.is_file():
            if "retro_harness.cores" not in sys.modules:
                spec_c = importlib.util.spec_from_file_location("retro_harness.cores", cores_py)
                assert spec_c and spec_c.loader
                mod_c = importlib.util.module_from_spec(spec_c)
                sys.modules["retro_harness.cores"] = mod_c
                spec_c.loader.exec_module(mod_c)
            else:
                mod_c = sys.modules["retro_harness.cores"]
            if "retro_harness.libretro" not in sys.modules:
                spec_l = importlib.util.spec_from_file_location("retro_harness.libretro", libretro_py)
                assert spec_l and spec_l.loader
                mod_l = importlib.util.module_from_spec(spec_l)
                sys.modules["retro_harness.libretro"] = mod_l
                spec_l.loader.exec_module(mod_l)
            else:
                mod_l = sys.modules["retro_harness.libretro"]
            return mod_c, mod_l
    return None, None


def _open_env(
    backend: str = "bsnes_v085",
    *,
    rom_path: Path | str | None = None,
    core_path: Path | str | None = None,
    movie_path: Path | str | None = None,
):
    """Open an emulator environment for ``backend`` (supports custom ``core_path``)."""
    from super_metroid.paths import SHARED_ROM

    rom = str(rom_path or SHARED_ROM)
    if backend == "lsnes":
        from super_metroid.dev.common import make_dev_env

        return make_dev_env(backend="lsnes", rom_path=rom, movie=movie_path)

    cores_mod, libretro_mod = _load_multicore_libretro()
    if cores_mod is not None and libretro_mod is not None:
        spec = cores_mod.get_core(backend)
        if spec.kind == "libretro":
            return libretro_mod.make_libretro_env(
                rom,
                backend=backend,
                core_path=core_path,
                render=False,
                audio=False,
            )

    from super_metroid.dev.common import make_search_env

    return make_search_env(backend=backend, rom_path=rom)


@dataclass
class ReplayResult:
    """Summary of a power-on movie replay."""

    movie: str
    backend: str
    core_path: str | None
    num_input_frames: int
    elapsed_s: float
    board_frame: int | None
    takeoff_frame: int | None
    credits_frame: int | None
    final_room: int
    final_gs: int
    final_pose: int
    final_x: int
    final_y: int
    total_play_lags: int
    escape_play_lags: dict[str, int] = field(default_factory=dict)
    wram_sha256: str = ""
    ok: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "movie": self.movie,
            "backend": self.backend,
            "core_path": self.core_path,
            "num_input_frames": self.num_input_frames,
            "elapsed_s": round(self.elapsed_s, 2),
            "board_frame": self.board_frame,
            "takeoff_frame": self.takeoff_frame,
            "credits_frame": self.credits_frame,
            "final_room": f"0x{self.final_room:04X}",
            "final_gs": f"0x{self.final_gs:02X}",
            "final_pose": f"0x{self.final_pose:04X}",
            "final_x": self.final_x,
            "final_y": self.final_y,
            "total_play_lags": self.total_play_lags,
            "escape_play_lags": self.escape_play_lags,
            "wram_sha256": self.wram_sha256,
            "ok": self.ok,
        }


def find_play_lags(
    trace: Mapping[str, np.ndarray],
    *,
    start: int = 1,
    end: int | None = None,
    exclude_elevators: bool = True,
) -> list[int]:
    """Return frame indices where gameplay (``gs == 0x08``) lagged (``$05B6`` frozen)."""
    gs = trace["gs"]
    fcnt = trace["fcnt"]
    fcnt_lag = trace["fcnt_lag"]
    pose = trace["pose"]
    stop = len(gs) if end is None else min(len(gs), end)
    lags: list[int] = []
    for i in range(max(1, start), stop):
        if int(gs[i]) != GS_PLAY:
            continue
        if int(fcnt[i]) == int(fcnt[i - 1]):
            if exclude_elevators and int(pose[i]) in (0x0000, 0x009B):
                continue
            lags.append(i)
    return lags


def replay_masks(
    masks: np.ndarray,
    *,
    backend: str = "bsnes_v085",
    rom_path: Path | str | None = None,
    core_path: Path | str | None = None,
    tail: int = DEFAULT_TAIL_FRAMES,
    checkpoint_frames: Sequence[int] = (),
    dump_dir: Path | str | None = None,
    trace_out: Path | str | None = None,
    movie_label: str = "<memory>",
    addrs: Mapping[str, int] = TRACE_ADDRS,
) -> tuple[ReplayResult, dict[str, np.ndarray]]:
    """Cold power-on replay of uint16 ``masks`` + ``tail`` idle frames on ``backend``."""
    import hashlib

    n_input = len(masks)
    full_masks = np.zeros(n_input + max(0, tail), dtype=np.uint16)
    full_masks[:n_input] = masks

    addr_names = list(addrs.keys())
    addr_arr = np.array([addrs[k] for k in addr_names], dtype=np.uint32)
    out = np.zeros((len(full_masks), len(addr_arr)), dtype=np.uint16)

    ckpts = sorted({int(f) for f in checkpoint_frames if 0 <= int(f) <= len(full_masks)})
    dump_path = Path(dump_dir) if dump_dir is not None else None
    if dump_path is not None:
        dump_path.mkdir(parents=True, exist_ok=True)

    t0 = time.time()
    env = _open_env(backend, rom_path=rom_path, core_path=core_path)
    try:
        env.reset()
        # Step in segments between requested checkpoint frames using rollout_u16.
        cuts = sorted(set(ckpts + [len(full_masks)]))
        pos = 0
        for cut in cuts:
            if cut > pos:
                seg_len = cut - pos
                seg_masks = np.ascontiguousarray(full_masks[pos:cut], dtype=np.uint16)
                seg_out = np.zeros((seg_len, len(addr_arr)), dtype=np.uint16)
                ok_roll = env.em.rollout_u16(
                    0,
                    seg_masks.ctypes.data,
                    seg_len,
                    seg_len,
                    addr_arr.ctypes.data,
                    len(addr_arr),
                    seg_out.ctypes.data,
                )
                if not ok_roll:
                    # Fallback for cores whose WRAM lives in a memory map (e.g. bsnes v115+).
                    blocks = env.data.memory.blocks
                    wram_mv = blocks.get(0x7E0000) or max(blocks.values(), key=len)
                    addr_list = [int(a) for a in addr_arr]
                    for fi in range(seg_len):
                        env.em.step_mask(int(seg_masks[fi]))
                        for ai, a in enumerate(addr_list):
                            seg_out[fi, ai] = wram_mv[a] | (wram_mv[a + 1] << 8)
                out[pos:cut] = seg_out
                pos = cut
            if dump_path is not None and cut in ckpts:
                (dump_path / f"f{cut:06d}.state").write_bytes(env.em.get_state())
        wram_hash = hashlib.sha256(bytes(env.get_ram())).hexdigest()
    finally:
        env.close()
    elapsed = time.time() - t0

    col = {name: out[:, i] for i, name in enumerate(addr_names)}
    if trace_out is not None:
        p = Path(trace_out)
        p.parent.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(p, out=out, names=np.array(addr_names), n_input=n_input)

    # Detect boarding, takeoff, and credits strictly past the escape climb.
    esc_lo = max(0, n_input - 500)
    board_hits = np.nonzero(
        (col["room"][esc_lo:] == 0x91F8) & (col["pose"][esc_lo:] == SHIP_BOARD_POSE)
    )[0]
    board_frame = int(esc_lo + board_hits[0]) if len(board_hits) else None

    takeoff_hits = np.nonzero(col["gs"][esc_lo:] == GS_TAKEOFF)[0]
    takeoff_frame = int(esc_lo + takeoff_hits[0]) if len(takeoff_hits) else None

    credits_hits = np.nonzero(col["gs"][esc_lo:] == GS_CREDITS)[0]
    credits_frame = int(esc_lo + credits_hits[0]) if len(credits_hits) else None

    # Count gameplay lags overall and in Escape rooms (post f126,200).
    all_lags = find_play_lags(col, start=1, end=n_input)
    esc_lag_counts: dict[str, int] = collections.Counter()
    esc_start = max(1, n_input - 4000)
    for f in all_lags:
        if f >= esc_start:
            esc_lag_counts[f"0x{int(col['room'][f]):04X}"] += 1

    last_idx = n_input - 1
    res = ReplayResult(
        movie=movie_label,
        backend=backend,
        core_path=str(core_path) if core_path else None,
        num_input_frames=n_input,
        elapsed_s=elapsed,
        board_frame=board_frame,
        takeoff_frame=takeoff_frame,
        credits_frame=credits_frame,
        final_room=int(col["room"][last_idx]),
        final_gs=int(col["gs"][last_idx]),
        final_pose=int(col["pose"][last_idx]),
        final_x=int(col["x"][last_idx]),
        final_y=int(col["y"][last_idx]),
        total_play_lags=len(all_lags),
        escape_play_lags=dict(sorted(esc_lag_counts.items())),
        wram_sha256=wram_hash,
        ok=(board_frame is not None and takeoff_frame is not None and credits_frame is not None),
    )
    return res, col


def replay_movie(
    movie_path: Path | str,
    *,
    backend: str = "bsnes_v085",
    rom_path: Path | str | None = None,
    core_path: Path | str | None = None,
    tail: int = DEFAULT_TAIL_FRAMES,
    checkpoint_frames: Sequence[int] = (),
    dump_dir: Path | str | None = None,
    trace_out: Path | str | None = None,
) -> tuple[ReplayResult, dict[str, np.ndarray]]:
    """Load an ``.lsmv`` movie and run a cold power-on replay."""
    mv = parse_lsmv(movie_path)
    masks = frames_to_masks(mv.frames)
    return replay_masks(
        masks,
        backend=backend,
        rom_path=rom_path,
        core_path=core_path,
        tail=tail,
        checkpoint_frames=checkpoint_frames,
        dump_dir=dump_dir,
        trace_out=trace_out,
        movie_label=str(movie_path),
    )


def compare_traces(
    base_col: Mapping[str, np.ndarray],
    edit_col: Mapping[str, np.ndarray],
    *,
    keys: Sequence[str] = ("room", "gs", "pose", "rng", "fcnt", "x", "y"),
) -> dict[str, Any]:
    """Find first frame where two power-on traces diverge and check tail shift alignment."""
    n = min(len(base_col["room"]), len(edit_col["room"]))
    first_div = None
    for i in range(n):
        if any(int(base_col[k][i]) != int(edit_col[k][i]) for k in keys):
            first_div = i
            break
    div_info = None
    if first_div is not None:
        div_info = {
            "frame": first_div,
            "base": {k: int(base_col[k][first_div]) for k in keys},
            "edit": {k: int(edit_col[k][first_div]) for k in keys},
        }
    return {"first_divergence": div_info}


def verify_cross_core(
    orig_path: Path | str,
    shaved_path: Path | str,
    *,
    targets: Sequence[tuple[str, str | None]],
    rom_path: Path | str | None = None,
    tail: int = DEFAULT_TAIL_FRAMES,
) -> list[dict[str, Any]]:
    """Run both movies from power-on across ``targets`` = ``[(backend, core_path), ...]``."""
    results: list[dict[str, Any]] = []
    for backend, core_path in targets:
        r_orig, t_orig = replay_movie(
            orig_path, backend=backend, rom_path=rom_path, core_path=core_path, tail=tail
        )
        r_shav, t_shav = replay_movie(
            shaved_path, backend=backend, rom_path=rom_path, core_path=core_path, tail=tail
        )
        cmp = compare_traces(t_orig, t_shav)
        board_delta = (
            (r_shav.board_frame - r_orig.board_frame)
            if (r_orig.board_frame is not None and r_shav.board_frame is not None)
            else None
        )
        credits_delta = (
            (r_shav.credits_frame - r_orig.credits_frame)
            if (r_orig.credits_frame is not None and r_shav.credits_frame is not None)
            else None
        )
        # Identify first frame where this core diverges from expected gameplay if both desync
        same_desync = (
            not r_orig.ok
            and not r_shav.ok
            and (
                cmp["first_divergence"] is None
                or cmp["first_divergence"]["frame"] >= 126540
            )
        )
        results.append(
            {
                "backend": backend,
                "core_path": core_path,
                "orig": r_orig.to_dict(),
                "shaved": r_shav.to_dict(),
                "board_delta": board_delta,
                "credits_delta": credits_delta,
                "first_orig_vs_shaved_div": cmp["first_divergence"],
                "same_prefix_before_edit": (
                    cmp["first_divergence"] is None
                    or cmp["first_divergence"]["frame"] >= 126541
                ),
                "both_desync_identically": same_desync,
            }
        )
    return results


# ---- Parallel lag-dodge sweep & cascaded downstream repair ------------------


_WORKER_ENV = None
_WORKER_STATE: bytes | None = None
_WORKER_ADDRS: np.ndarray | None = None


def _init_worker(backend: str, rom_path: str, core_path: str | None, state_bytes: bytes) -> None:
    global _WORKER_ENV, _WORKER_STATE, _WORKER_ADDRS
    _WORKER_ENV = _open_env(backend, rom_path=rom_path, core_path=core_path)
    _WORKER_ENV.reset()
    _WORKER_STATE = state_bytes
    _WORKER_ADDRS = np.array(
        [TRACE_ADDRS[k] for k in ("room", "gs", "pose", "rng", "fcnt", "fcnt_lag", "x", "y")],
        dtype=np.uint32,
    )


def _eval_candidate_worker(
    args: tuple[
        str,
        np.ndarray,
        int,
        int,
        int,
        int,
    ],
) -> dict[str, Any] | None:
    """Roll out a candidate mask array from ``_WORKER_STATE`` and check target room entry."""
    label, cand_masks, target_room, base_entry_rel, target_rng, target_fcnt = args
    assert _WORKER_ENV is not None and _WORKER_STATE is not None and _WORKER_ADDRS is not None
    _WORKER_ENV.em.set_state(_WORKER_STATE)
    n = len(cand_masks)
    out = np.zeros((n, len(_WORKER_ADDRS)), dtype=np.uint16)
    ok = _WORKER_ENV.em.rollout_u16(
        0,
        cand_masks.ctypes.data,
        n,
        n,
        _WORKER_ADDRS.ctypes.data,
        len(_WORKER_ADDRS),
        out.ctypes.data,
    )
    if not ok:
        return None
    rooms = out[:, 0]
    gs = out[:, 1]
    hits = np.nonzero((rooms == target_room) & (gs == GS_PLAY))[0]
    if not len(hits):
        return None
    entry = int(hits[0])
    if entry >= base_entry_rel:
        return None
    rng = int(out[entry, 3])
    fcnt = int(out[entry, 4])
    return {
        "label": label,
        "entry_rel": entry,
        "gain": base_entry_rel - entry,
        "rng": rng,
        "fcnt": fcnt,
        "rng_exact": rng == target_rng,
        "fcnt_exact": fcnt == target_fcnt,
        "x": int(out[entry, 6]),
        "y": int(out[entry, 7]),
        "pose": int(out[entry, 2]),
    }


def sweep_room_lags(
    state_path: Path | str,
    state_frame: int,
    masks: np.ndarray,
    lag_frames: Sequence[int],
    *,
    target_room: int,
    base_entry_frame: int,
    target_rng: int,
    target_fcnt: int,
    buttons: Sequence[str] = DEFAULT_FUZZ_BUTTONS,
    lookback: int = 9,
    durs: Sequence[int] = (1,),
    backend: str = "bsnes_v085",
    rom_path: Path | str | None = None,
    core_path: Path | str | None = None,
    jobs: int = 16,
) -> list[dict[str, Any]]:
    """Parallel zero-RNG lag-dodge sweep from a saved room state."""
    from super_metroid.paths import SHARED_ROM

    rom = str(rom_path or SHARED_ROM)
    state_bytes = Path(state_path).read_bytes()
    base_entry_rel = base_entry_frame - state_frame
    roll_len = base_entry_rel + 40
    base_seg = np.ascontiguousarray(masks[state_frame : state_frame + roll_len], dtype=np.uint16)

    tasks = []
    for lag_f in lag_frames:
        lag_rel = lag_f - state_frame
        if lag_rel <= 0 or lag_rel >= len(base_seg):
            continue
        for dt in range(1, lookback + 1):
            ed_rel = lag_rel - dt
            if ed_rel < 0:
                continue
            for btn in buttons:
                bmask = button_names_to_mask(btn)
                for dur in durs:
                    cand = apply_edits(
                        base_seg,
                        [
                            InputEdit("xor", ed_rel, bmask, dur),
                            InputEdit("delete", lag_rel, 0, 1),
                        ],
                    )
                    label = f"xor@{state_frame + ed_rel} {btn}x{dur} del@{lag_f}"
                    tasks.append(
                        (
                            label,
                            cand,
                            target_room,
                            base_entry_rel,
                            target_rng,
                            target_fcnt,
                        )
                    )

    hits: list[dict[str, Any]] = []
    if not tasks:
        return hits
    with concurrent.futures.ProcessPoolExecutor(
        max_workers=max(1, jobs),
        initializer=_init_worker,
        initargs=(backend, rom, str(core_path) if core_path else None, state_bytes),
    ) as pool:
        for res in pool.map(_eval_candidate_worker, tasks, chunksize=8):
            if res is not None:
                hits.append(res)
    hits.sort(key=lambda r: (not (r["rng_exact"] and r["fcnt_exact"]), -r["gain"], r["label"]))
    return hits


def _eval_repair_worker(
    args: tuple[str, np.ndarray, int, int, int, int, int],
) -> dict[str, Any] | None:
    """Check whether a downstream repair restores exact (rng, fcnt, x, y) + boarding."""
    label, cand_masks, check_rel, target_rng, target_fcnt, target_x, target_y = args
    assert _WORKER_ENV is not None and _WORKER_STATE is not None and _WORKER_ADDRS is not None
    _WORKER_ENV.em.set_state(_WORKER_STATE)
    n = len(cand_masks)
    out = np.zeros((n, len(_WORKER_ADDRS)), dtype=np.uint16)
    ok = _WORKER_ENV.em.rollout_u16(
        0,
        cand_masks.ctypes.data,
        n,
        n,
        _WORKER_ADDRS.ctypes.data,
        len(_WORKER_ADDRS),
        out.ctypes.data,
    )
    if not ok or check_rel >= n:
        return None
    if (
        int(out[check_rel, 3]) == target_rng
        and int(out[check_rel, 4]) == target_fcnt
        and int(out[check_rel, 6]) == target_x
        and int(out[check_rel, 7]) == target_y
    ):
        return {"label": label, "check_rel": check_rel, "exact": True}
    return None


def repair_downstream_lag(
    state_path: Path | str,
    state_frame: int,
    cand_masks: np.ndarray,
    div_frame: int,
    *,
    check_frame: int,
    target_rng: int,
    target_fcnt: int,
    target_x: int,
    target_y: int,
    buttons: Sequence[str] = ("Y", "X", "L", "R", "SELECT"),
    lookback: int = 15,
    backend: str = "bsnes_v085",
    rom_path: Path | str | None = None,
    core_path: Path | str | None = None,
    jobs: int = 16,
) -> list[dict[str, Any]]:
    """Try 1-frame button toggles in ``[div_frame - lookback, div_frame - 1]`` to cancel a downstream lag."""
    from super_metroid.paths import SHARED_ROM

    rom = str(rom_path or SHARED_ROM)
    state_bytes = Path(state_path).read_bytes()
    check_rel = check_frame - state_frame
    div_rel = div_frame - state_frame
    base_seg = np.ascontiguousarray(
        cand_masks[state_frame : check_frame + 5], dtype=np.uint16
    )

    tasks = []
    for dt in range(1, lookback + 1):
        ed_rel = div_rel - dt
        if ed_rel < 0 or ed_rel >= len(base_seg):
            continue
        for btn in buttons:
            bmask = button_names_to_mask(btn)
            cand = apply_edits(base_seg, [InputEdit("xor", ed_rel, bmask, 1)])
            label = f"repair xor@{state_frame + ed_rel} {btn}"
            tasks.append(
                (label, cand, check_rel, target_rng, target_fcnt, target_x, target_y)
            )

    hits: list[dict[str, Any]] = []
    if not tasks:
        return hits
    with concurrent.futures.ProcessPoolExecutor(
        max_workers=max(1, jobs),
        initializer=_init_worker,
        initargs=(backend, rom, str(core_path) if core_path else None, state_bytes),
    ) as pool:
        for res in pool.map(_eval_repair_worker, tasks, chunksize=4):
            if res is not None:
                hits.append(res)
    return hits


# ---- E1: Lag-slack profiler parser & runner ---------------------------------

PROF_RECORD_DTYPE = np.dtype(
    [
        ("frame_idx", "<u4"),
        ("first_idle_v", "<i4"),
        ("first_idle_h", "<i4"),
        ("nmi_lag", "<i4"),
        ("nmi_pc", "<u4"),
        ("idle_hits", "<u4"),
        ("total_insts", "<u4"),
        ("total_clocks", "<u4"),
        ("bank_clocks", "<u4", (64,)),
    ]
)

SM_BANK_NAMES: dict[int, str] = {
    0x80: "sys/NMI/DMA",
    0x81: "menus/minimap",
    0x82: "main_loop",
    0x84: "PLM",
    0x86: "enemy_proj",
    0x88: "HDMA/FX",
    0x8F: "room_code",
    0x90: "samus_phys",
    0x91: "samus_pose",
    0x93: "samus_proj",
    0x94: "collision",
    0xA0: "enemies_mgr",
    0xB4: "sprite_obj/expl",
}


def bank_label(bank: int) -> str:
    if bank in SM_BANK_NAMES:
        return f"${bank:02X}({SM_BANK_NAMES[bank]})"
    if 0xA1 <= bank <= 0xB3:
        return f"${bank:02X}(enemy)"
    return f"${bank:02X}"


def parse_lag_profile(path: Path | str) -> np.ndarray:
    """Load binary records written by ``libsnes_prof.so`` (``BSNES_PROF_OUT``)."""
    raw = Path(path).read_bytes()
    n = len(raw) // PROF_RECORD_DTYPE.itemsize
    return np.frombuffer(raw[: n * PROF_RECORD_DTYPE.itemsize], dtype=PROF_RECORD_DTYPE).copy()


def summarize_lag_profile(
    prof: np.ndarray,
    trace: Mapping[str, np.ndarray],
    *,
    start_frame: int = 0,
    top_banks: int = 4,
) -> list[dict[str, Any]]:
    """Pair profiler frames with WRAM trace to report exact overrun & dominant ROM banks."""
    n = min(len(prof), len(trace["room"]))
    rows: list[dict[str, Any]] = []
    for i in range(1, n):
        is_play_lag = (
            int(trace["gs"][i]) == GS_PLAY
            and int(trace["fcnt"][i]) == int(trace["fcnt"][i - 1])
            and int(trace["pose"][i]) not in (0x0000, 0x009B)
        )
        if not is_play_lag:
            continue
        rec = prof[i]
        # On a lag frame i, the game loop finishes on frame i+1 (or later) at first_idle_v/h.
        finish_v = int(prof[i + 1]["first_idle_v"]) if i + 1 < n else -1
        finish_h = int(prof[i + 1]["first_idle_h"]) if i + 1 < n else -1
        # NMI fires at v=225; if finish_v >= 225 it finished during VBlank of frame i,
        # otherwise it wrapped past scanline 262 into frame i+1.
        if int(rec["first_idle_v"]) >= 225:
            overrun_lines = (int(rec["first_idle_v"]) - 225) + int(rec["first_idle_h"]) / 1364.0
        elif finish_v >= 0:
            if finish_v >= 225:
                overrun_lines = (finish_v - 225) + finish_h / 1364.0
            else:
                overrun_lines = (262 - 225 + finish_v) + finish_h / 1364.0
        else:
            overrun_lines = -1.0

        bc = rec["bank_clocks"]
        total = max(1, int(rec["total_clocks"]))
        order = np.argsort(bc)[::-1][:top_banks]
        banks = [
            {
                "bank": bank_label(0x80 + int(b)),
                "clocks": int(bc[b]),
                "pct": round(100.0 * int(bc[b]) / total, 1),
            }
            for b in order
            if int(bc[b]) > 0
        ]
        rows.append(
            {
                "frame": start_frame + i,
                "room": f"0x{int(trace['room'][i]):04X}",
                "x": int(trace["x"][i]),
                "y": int(trace["y"][i]),
                "pose": f"0x{int(trace['pose'][i]):04X}",
                "nmi_lag": int(rec["nmi_lag"]),
                "nmi_pc": f"${int(rec['nmi_pc']):06X}",
                "idle_v_this": int(rec["first_idle_v"]),
                "idle_v_next": finish_v,
                "idle_h_next": finish_h,
                "overrun_scanlines": round(overrun_lines, 2),
                "total_clocks": int(rec["total_clocks"]),
                "top_banks": banks,
            }
        )
    return rows


# ---- CLI --------------------------------------------------------------------


def _cmd_diff(args: argparse.Namespace) -> int:
    report = audit_lsmv_pair(args.base, args.edited)
    print(json.dumps(report, indent=2))
    return 0


def _cmd_export(args: argparse.Namespace) -> int:
    mv = parse_lsmv(args.source)
    masks = frames_to_masks(mv.frames)
    out = export_patched_lsmv(
        args.base,
        masks,
        args.out,
        authors=args.authors,
        rerecords=args.rerecords,
        extra_rerecords=args.extra_rerecords,
        resets=mv.resets,
        strip_subtitles=not args.keep_subtitles,
    )
    report = audit_lsmv_pair(args.base, out)
    print(f"Wrote {out}")
    print(json.dumps(report, indent=2))
    return 0


def _cmd_verify(args: argparse.Namespace) -> int:
    ckpts = [int(x) for x in args.checkpoints.split(",") if x.strip()] if args.checkpoints else []
    res, _ = replay_movie(
        args.movie,
        backend=args.backend,
        core_path=args.core_path,
        tail=args.tail,
        checkpoint_frames=ckpts,
        dump_dir=args.dump_dir,
        trace_out=args.trace_out,
    )
    print(json.dumps(res.to_dict(), indent=2))
    return 0 if res.ok else 1


def _cmd_cross_core(args: argparse.Namespace) -> int:
    targets: list[tuple[str, str | None]] = []
    for item in args.target:
        if "=" in item:
            b, p = item.split("=", 1)
            targets.append((b.strip(), p.strip()))
        else:
            targets.append((item.strip(), None))
    rows = verify_cross_core(
        args.orig,
        args.shaved,
        targets=targets,
        tail=args.tail,
    )
    print(json.dumps(rows, indent=2))
    if args.json_out:
        Path(args.json_out).write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="python -m super_metroid.tas.shave",
        description="Super Metroid TAS frame-shaving, verification, and metadata-safe .lsmv export.",
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    p_diff = sub.add_parser("diff", help="Diff two .lsmv movies and audit TASVideos metadata")
    p_diff.add_argument("base", type=Path)
    p_diff.add_argument("edited", type=Path)
    p_diff.set_defaults(func=_cmd_diff)

    p_exp = sub.add_parser("export", help="Write metadata-clean .lsmv preserving base rrdata")
    p_exp.add_argument("--base", type=Path, required=True, help="Original published .lsmv")
    p_exp.add_argument("--source", type=Path, required=True, help=".lsmv whose input stream to take")
    p_exp.add_argument("--out", type=Path, required=True, help="Destination .lsmv path")
    p_exp.add_argument("--authors", type=str, required=True, help="Human author credit line")
    p_exp.add_argument("--rerecords", type=int, default=None, help="Explicit rerecord count")
    p_exp.add_argument("--extra-rerecords", type=int, default=0, help="Added to base rerecords")
    p_exp.add_argument("--keep-subtitles", action="store_true", help="Keep base subtitles")
    p_exp.set_defaults(func=_cmd_export)

    p_ver = sub.add_parser("verify", help="Cold power-on replay and ending verification")
    p_ver.add_argument("movie", type=Path)
    p_ver.add_argument("--backend", default="bsnes_v085")
    p_ver.add_argument("--core-path", default=None)
    p_ver.add_argument("--tail", type=int, default=DEFAULT_TAIL_FRAMES)
    p_ver.add_argument("--checkpoints", default="", help="Comma-separated frame numbers to dump")
    p_ver.add_argument("--dump-dir", type=Path, default=None)
    p_ver.add_argument("--trace-out", type=Path, default=None)
    p_ver.set_defaults(func=_cmd_verify)

    p_cc = sub.add_parser("cross-core", help="Replay orig & shaved on multiple cores")
    p_cc.add_argument("orig", type=Path)
    p_cc.add_argument("shaved", type=Path)
    p_cc.add_argument(
        "--target",
        action="append",
        required=True,
        help="Backend or backend=/path/to/core.so (repeatable)",
    )
    p_cc.add_argument("--tail", type=int, default=DEFAULT_TAIL_FRAMES)
    p_cc.add_argument("--json-out", type=Path, default=None)
    p_cc.set_defaults(func=_cmd_cross_core)

    return p


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
