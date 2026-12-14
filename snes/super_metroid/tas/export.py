"""Export Super Metroid tapes and recordings to TASVideos movie formats.

Exports master tapes (``.json`` + ``.npz``), raw ``.npz`` action tapes,
``snes12_rle`` JSON seeds, catalog slices, or existing TAS movies into
shareable, TASVideos-compliant containers:

* ``.bk2`` — BizHawk 2.x (``BSNESv115+``, ``BSNES`` Compatibility, ``Snes9x``,
  ``Mesen-S``) with ``Header.txt``, ``Input Log.txt``, ``SyncSettings.json``,
  ``Comments.txt``, and ``Subtitles.txt``.
* ``.lsmv`` — lsnes rr2 (``bsnes v085 (Compatibility core)``), directly
  playable in both standalone ``lsnes`` and in-process ``bsnes_v085``.
* ``.smv`` — Snes9x 1.51 / 1.52+ binary movie container (v4 / v5).

CLI examples::

    # Export Clean master tape to BizHawk .bk2 with room subtitles + round-trip check
    uv run python -m super_metroid.tas.export \\
        --tape master_tape_clean \\
        --out snes/super_metroid/recordings/master_tape_clean.bk2 \\
        --subtitles --verify

    # Export an lsnes / bsnes_v085 tape to .lsmv and verify power-on replay
    uv run python -m super_metroid.tas.export \\
        --tape path/to/lsnes_tape \\
        --out out.lsmv --verify --verify-replay

    # Cross-convert .lsmv → .bk2 (or .smv)
    uv run python -m super_metroid.tas.export \\
        --movie snes/super_metroid/tas/ref/sniq_any_3653M.lsmv \\
        --out /tmp/sniq_any.bk2 --verify
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np

from retro_harness.actions import SNES_ACTION_SIZE
from retro_harness.bk2 import parse_bk2
from retro_harness.cores import resolve_movie_backend
from retro_harness.tas_export import (
    MovieExportMetadata,
    MovieFormat,
    MovieSubtitle,
    default_bk2_core_for_backend,
    default_format_for_backend,
    export_movie,
    infer_movie_format,
)
from super_metroid.dev.common import (
    available_backends,
    endpoint_digest,
    make_dev_env,
    tape_backend,
)
from super_metroid.paths import GAME, GAME_DIR, RECORDINGS_DIR, SHARED_ROM, VANILLA_ROM_SHA1
from super_metroid.ram import parse_env_state
from super_metroid.tas.lsmv import parse_lsmv
from super_metroid.tas.rle import expand_snes12_rle, load_snes12_rle_seed
from super_metroid.tas.slice import SLICE_CATALOG, load_movie_frames, slice_frames
from super_metroid.tas.smv import parse_smv_env

DEFAULT_GAME_NAME = "Super Metroid (Japan, USA) (En,Ja)"


@dataclass
class LoadedTapeSource:
    """Normalized action stream and metadata loaded from a tape/seed/movie source."""

    source_label: str
    frames: list[list[int]]
    resets: list[bool]
    backend: str | None = None
    author: str | None = None
    game_name: str | None = None
    rerecord_count: int = 0
    pal: bool = False
    rom_sha1: str | None = None
    rom_sha256: str | None = None
    rom_crc32: str | None = None
    report: dict[str, Any] | None = None
    default_stem: str = "super_metroid_tas"


def _rom_hashes(rom_path: Path | None) -> tuple[str | None, str | None, str | None]:
    candidates = [rom_path] if rom_path is not None else [
        GAME_DIR / "custom_integrations" / GAME / "rom.sfc",
        SHARED_ROM,
    ]
    for cand in candidates:
        if cand is not None and cand.is_file():
            data = cand.read_bytes()
            sha1 = hashlib.sha1(data).hexdigest().upper()
            sha256 = hashlib.sha256(data).hexdigest().lower()
            crc32 = f"{zlib.crc32(data) & 0xFFFFFFFF:08X}"
            return sha1, sha256, crc32
    return None, None, None


def _resolve_tape_stem(stem_arg: Path | str) -> Path:
    stem = Path(stem_arg)
    if stem.suffix in (".json", ".npz"):
        stem = stem.with_suffix("")
    if stem.with_suffix(".npz").is_file() or stem.with_suffix(".json").is_file():
        return stem
    rel = RECORDINGS_DIR / stem
    if rel.with_suffix(".npz").is_file() or rel.with_suffix(".json").is_file():
        return rel
    raise FileNotFoundError(f"could not locate tape stem {stem_arg!r} (.npz/.json)")


def load_tape_source(
    *,
    tape: Path | str | None = None,
    npz: Path | str | None = None,
    seed: Path | str | None = None,
    movie: Path | str | None = None,
    slice_id: str | None = None,
    start: int | None = None,
    end: int | None = None,
) -> LoadedTapeSource:
    """Load SNES-12 frames + metadata from any supported repository source."""
    src: LoadedTapeSource
    if tape is not None:
        stem = _resolve_tape_stem(tape)
        npz_path = stem.with_suffix(".npz")
        json_path = stem.with_suffix(".json")
        if not npz_path.is_file():
            raise FileNotFoundError(f"tape .npz missing: {npz_path}")
        arr = np.load(npz_path)["actions"]
        if arr.ndim != 2 or arr.shape[1] != SNES_ACTION_SIZE:
            raise ValueError(f"expected (N, {SNES_ACTION_SIZE}) actions in {npz_path}, got {arr.shape}")
        report: dict[str, Any] | None = None
        if json_path.is_file():
            report = json.loads(json_path.read_text(encoding="utf-8"))
            expected_sha = report.get("tape_sha256")
            if expected_sha:
                got_sha = hashlib.sha256(arr.tobytes()).hexdigest()
                if got_sha != expected_sha:
                    raise ValueError(f"tape_sha256 mismatch for {stem}: {got_sha} != {expected_sha}")
        frames = [[1 if int(b) else 0 for b in row] for row in arr.tolist()]
        backend = tape_backend(report) if report else None
        rerecords = int((report or {}).get("rollout_restores") or 0)
        src = LoadedTapeSource(
            source_label=str(stem),
            frames=frames,
            resets=[False] * len(frames),
            backend=backend,
            rerecord_count=rerecords,
            rom_sha1=(report or {}).get("rom_sha1"),
            rom_sha256=(report or {}).get("rom_sha256"),
            report=report,
            default_stem=stem.name,
        )
    elif npz is not None:
        p = Path(npz)
        arr = np.load(p)["actions"]
        if arr.ndim != 2 or arr.shape[1] != SNES_ACTION_SIZE:
            raise ValueError(f"expected (N, {SNES_ACTION_SIZE}) actions in {p}, got {arr.shape}")
        frames = [[1 if int(b) else 0 for b in row] for row in arr.tolist()]
        src = LoadedTapeSource(
            source_label=str(p),
            frames=frames,
            resets=[False] * len(frames),
            default_stem=p.stem,
        )
    elif seed is not None:
        p = Path(seed)
        payload = load_snes12_rle_seed(p)
        frames = expand_snes12_rle(payload)
        src = LoadedTapeSource(
            source_label=str(p),
            frames=frames,
            resets=[False] * len(frames),
            default_stem=p.stem,
        )
    elif slice_id is not None:
        if slice_id not in SLICE_CATALOG:
            raise KeyError(f"unknown slice {slice_id!r}; known={sorted(SLICE_CATALOG)}")
        seed_path = GAME_DIR / "tas" / "slices" / f"{slice_id}.json"
        if seed_path.is_file():
            frames = expand_snes12_rle(load_snes12_rle_seed(seed_path))
        else:
            spec = SLICE_CATALOG[slice_id]
            all_fr = load_movie_frames(spec.movie, spec.kind)
            frames = slice_frames(all_fr, spec.start, spec.resolve_end(len(all_fr)))
        src = LoadedTapeSource(
            source_label=f"slice:{slice_id}",
            frames=frames,
            resets=[False] * len(frames),
            default_stem=slice_id,
        )
    elif movie is not None:
        p = Path(movie)
        suffix = p.suffix.lower()
        if suffix == ".lsmv":
            m = parse_lsmv(p)
            src = LoadedTapeSource(
                source_label=str(p),
                frames=m.frames,
                resets=list(m.resets),
                backend="bsnes_v085",
                author=m.author,
                game_name=m.gamename or m.meta.get("rom.hint"),
                rerecord_count=int(m.meta.get("rerecords") or 0),
                pal=(m.meta.get("gametype") or "").lower().endswith("pal"),
                rom_sha256=m.meta.get("rom.sha256"),
                default_stem=p.stem,
            )
        elif suffix == ".bk2":
            m = parse_bk2(p)
            src = LoadedTapeSource(
                source_label=str(p),
                frames=m.frames,
                resets=[False] * len(m.frames),
                backend=resolve_movie_backend(p),
                author=m.header.get("Author"),
                game_name=m.header.get("GameName"),
                rerecord_count=int(m.header.get("rerecordCount") or 0),
                pal=(m.header.get("PAL", "").lower() == "true"),
                rom_sha1=m.header.get("SHA1"),
                default_stem=p.stem,
            )
        elif suffix == ".smv":
            m = parse_smv_env(p)
            resets = [w == 0xFFFF for w in m.raw.p1_words]
            src = LoadedTapeSource(
                source_label=str(p),
                frames=m.frames,
                resets=resets,
                backend="snes9x",
                author=m.raw.author,
                game_name=m.raw.rom_name,
                rerecord_count=int(m.raw.rerecord_count),
                pal=bool(m.raw.pal),
                rom_crc32=m.raw.rom_crc32,
                default_stem=p.stem,
            )
        else:
            raise ValueError(f"unsupported source movie extension {suffix!r}: {p}")
    else:
        raise ValueError("provide one of tape, npz, seed, movie, or slice_id")

    lo = 0 if start is None else max(0, int(start))
    hi = len(src.frames) if end is None else min(len(src.frames), int(end))
    if lo > 0 or hi < len(src.frames):
        src.frames = src.frames[lo:hi]
        src.resets = src.resets[lo:hi]
        src.source_label = f"{src.source_label}[{lo}:{hi}]"
    return src


def build_room_subtitles(
    report: Mapping[str, Any] | None,
    *,
    duration: int = 120,
    prepend_idle: int = 0,
) -> list[MovieSubtitle]:
    """Generate timed room-transition subtitles from a master tape report's ``rows``."""
    if not report:
        return []
    rows = report.get("rows")
    if not isinstance(rows, list):
        return []
    subs: list[MovieSubtitle] = []
    frame = int(prepend_idle)
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        seg = row.get("segment") or ""
        room = row.get("room") or ""
        name = row.get("name") or ""
        label = f"{seg} {room}" if name in ("", "?") else f"{seg} {room} {name}"
        subs.append(MovieSubtitle(frame=frame, duration=duration, text=label.strip()))
        frame += int(row.get("frames") or 0)
    return subs


def verify_movie_roundtrip(
    movie_path: Path | str,
    expected_frames: Sequence[Sequence[int]],
    expected_resets: Sequence[bool] | None = None,
) -> dict[str, Any]:
    """Re-parse an exported ``.bk2`` / ``.lsmv`` / ``.smv`` and verify exact frame equality."""
    path = Path(movie_path)
    fmt = infer_movie_format(path)
    if fmt == "bk2":
        parsed = parse_bk2(path)
        got_frames = parsed.frames
        got_resets: list[bool] | None = None
    elif fmt == "lsmv":
        parsed = parse_lsmv(path)
        got_frames = parsed.frames
        got_resets = parsed.resets
    elif fmt == "smv":
        parsed = parse_smv_env(path)
        got_frames = parsed.frames
        got_resets = [w == 0xFFFF for w in parsed.raw.p1_words]
    else:
        raise ValueError(f"unsupported format {fmt!r}")

    if len(got_frames) != len(expected_frames):
        raise AssertionError(
            f"round-trip frame count mismatch for {path}: parsed {len(got_frames)} != expected {len(expected_frames)}"
        )
    for i, (g, e) in enumerate(zip(got_frames, expected_frames)):
        if list(g) != [1 if int(v) else 0 for v in e]:
            raise AssertionError(f"round-trip frame {i} mismatch in {path}: got {g} != want {list(e)}")

    if expected_resets is not None and got_resets is not None:
        if list(got_resets) != [bool(r) for r in expected_resets]:
            raise AssertionError(f"round-trip reset-frame mismatch in {path}")

    return {
        "format": fmt,
        "path": str(path),
        "frames_verified": len(got_frames),
        "resets_verified": got_resets is not None,
    }


def verify_movie_replay(
    movie_path: Path | str,
    *,
    backend: str | None = None,
    max_frames: int = 0,
    expected_endpoint_sha256: str | None = None,
) -> dict[str, Any]:
    """Boot ``backend`` from power-on, replay ``movie_path``, and inspect final WRAM."""
    path = Path(movie_path)
    fmt = infer_movie_format(path)
    resolved_backend = backend or resolve_movie_backend(path)
    if resolved_backend == "bsnes_v085":
        from retro_harness.libretro import find_libsnes_core

        if find_libsnes_core() is None:
            resolved_backend = "lsnes"

    resets: list[bool] | None = None
    if fmt == "lsmv":
        parsed = parse_lsmv(path)
        frames = parsed.frames
        resets = parsed.resets
    elif fmt == "bk2":
        parsed = parse_bk2(path)
        frames = parsed.frames
    elif fmt == "smv":
        parsed = parse_smv_env(path)
        frames = parsed.frames
        resets = [w == 0xFFFF for w in parsed.raw.p1_words]
    else:
        raise ValueError(f"unsupported format {fmt!r}")

    play = len(frames) if max_frames <= 0 else min(len(frames), int(max_frames))
    native_movie = path if (resolved_backend == "lsnes" and fmt == "lsmv") else None
    env = make_dev_env(backend=resolved_backend, movie=native_movie, render=False, audio=False)
    try:
        env.reset()
        idle = np.zeros(SNES_ACTION_SIZE, dtype=np.int8)
        for i in range(play):
            if native_movie is not None:
                env.step(idle)
                continue
            if resets is not None and resets[i]:
                reset_fn = getattr(env.em, "reset", None)
                if callable(reset_fn):
                    reset_fn()
            env.step(np.asarray(frames[i], dtype=np.int8))
        st = parse_env_state(env, frame=play)
        ep = endpoint_digest(env)
        ep_match = (ep == expected_endpoint_sha256) if (expected_endpoint_sha256 and play == len(frames)) else None
        return {
            "backend": resolved_backend,
            "frames_replayed": play,
            "full_movie": play == len(frames),
            "room": f"0x{st.room_id:04X}",
            "game_state": int(st.game_state),
            "x": int(st.samus_x),
            "y": int(st.samus_y),
            "energy": int(st.health),
            "items": f"0x{st.collected_items:04X}",
            "beams": f"0x{st.collected_beams:04X}",
            "endpoint_sha256": ep,
            "endpoint_matches_report": ep_match,
        }
    finally:
        env.close()


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--tape", help="Master tape stem (.json/.npz pair; relative to recordings/ or path)")
    src.add_argument("--npz", type=Path, help="Raw .npz file containing an (N, 12) 'actions' array")
    src.add_argument("--seed", type=Path, help="snes12_rle JSON seed file")
    src.add_argument("--movie", type=Path, help="Existing .lsmv / .bk2 / .smv movie to convert")
    src.add_argument("--slice", dest="slice_id", help="Catalog slice ID")

    ap.add_argument("--out", type=Path, default=None, help="Output path (.bk2, .lsmv, or .smv)")
    ap.add_argument(
        "--format",
        dest="fmt",
        choices=("auto", "bk2", "lsmv", "smv"),
        default="auto",
        help="Target TASVideos movie format (default: infer from --out or source backend)",
    )
    ap.add_argument("--core", default=None, help="Override BK2 Header Core (BSNESv115+, BSNES, Snes9x, Mesen-S)")
    ap.add_argument("--author", default=None, help="Author string in movie header")
    ap.add_argument("--game-name", default=None, help="GameName / rom.hint string")
    ap.add_argument("--rerecords", type=int, default=None, help="Override rerecord count")
    ap.add_argument("--rom", type=Path, default=None, help="ROM path for SHA-1 / SHA-256 / CRC32 header hashes")
    ap.add_argument("--start", type=int, default=None, help="Optional start frame crop")
    ap.add_argument("--end", type=int, default=None, help="Optional end frame crop (exclusive)")
    ap.add_argument("--subtitles", action="store_true", help="Include room-split subtitles from master tape report")
    ap.add_argument("--strip-opposing-dpad", action="store_true", help="Zero simultaneous L+R / U+D inputs")
    ap.add_argument("--prepend-idle", type=int, default=0, help="Prepend N idle frames at power-on")
    ap.add_argument("--smv-version", type=int, choices=(4, 5), default=4, help="SMV container version (4=1.51, 5=1.52+)")
    ap.add_argument("--verify", action="store_true", help="Re-parse exported movie and verify frame-by-frame equality")
    ap.add_argument("--verify-replay", action="store_true", help="Replay exported movie from power-on in target core")
    ap.add_argument(
        "--verify-backend",
        choices=("auto", *available_backends()),
        default="auto",
        help="Emulator backend for --verify-replay (default: auto)",
    )
    ap.add_argument("--verify-frames", type=int, default=0, help="Cap --verify-replay frames (0 = full movie)")
    ap.add_argument("--json", dest="as_json", action="store_true", help="Emit JSON summary")
    return ap


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    src = load_tape_source(
        tape=args.tape,
        npz=args.npz,
        seed=args.seed,
        movie=args.movie,
        slice_id=args.slice_id,
        start=args.start,
        end=args.end,
    )

    fmt: MovieFormat
    if args.fmt != "auto":
        fmt = args.fmt
    elif args.out is not None:
        fmt = infer_movie_format(args.out)
    else:
        fmt = default_format_for_backend(src.backend)

    out_path = args.out or (RECORDINGS_DIR / f"{src.default_stem}.{fmt}")
    rom_sha1, rom_sha256, rom_crc32 = _rom_hashes(args.rom)
    sha1 = (src.rom_sha1 or rom_sha1 or VANILLA_ROM_SHA1).upper()
    sha256 = (src.rom_sha256 or rom_sha256)
    crc32 = (src.rom_crc32 or rom_crc32)

    comments = [
        f"Source: {src.source_label}",
        f"AuthoringBackend: {src.backend or 'unknown'}",
        f"Frames: {len(src.frames) + int(args.prepend_idle)}",
    ]
    if src.report:
        if src.report.get("tape_sha256"):
            comments.append(f"TapeSHA256: {src.report['tape_sha256']}")
        if src.report.get("endpoint_sha256"):
            comments.append(f"EndpointSHA256: {src.report['endpoint_sha256']}")
        if src.report.get("credits_complete") is not None:
            comments.append(f"CreditsComplete: {src.report['credits_complete']}")

    subtitles = (
        build_room_subtitles(src.report, prepend_idle=int(args.prepend_idle))
        if args.subtitles
        else []
    )

    meta = MovieExportMetadata(
        author=args.author or src.author or "retro_harness",
        game_name=args.game_name or src.game_name or DEFAULT_GAME_NAME,
        rom_sha1=sha1,
        rom_sha256=sha256,
        rom_crc32=crc32,
        rerecord_count=args.rerecords if args.rerecords is not None else src.rerecord_count,
        pal=src.pal,
        backend=src.backend,
        core=args.core or (default_bk2_core_for_backend(src.backend) if fmt == "bk2" else None),
        comments=comments,
        subtitles=subtitles,
        smv_version=args.smv_version,
    )

    written = export_movie(
        src.frames,
        out_path,
        fmt=fmt,
        resets=src.resets,
        meta=meta,
        strip_opposing_dpad=args.strip_opposing_dpad,
        prepend_idle=args.prepend_idle,
    )

    expected_frames = [[0] * SNES_ACTION_SIZE for _ in range(args.prepend_idle)] + src.frames
    if args.strip_opposing_dpad:
        from retro_harness.tas_export import _normalize_frame

        expected_frames = [_normalize_frame(fr, strip_opposing_dpad=True) for fr in expected_frames]
    expected_resets = [False] * args.prepend_idle + src.resets

    result: dict[str, Any] = {
        "output": str(written),
        "format": fmt,
        "frames": len(expected_frames),
        "resets": sum(1 for r in expected_resets if r),
        "subtitles": len(subtitles),
        "source": src.source_label,
        "authoring_backend": src.backend,
        "target_core": meta.core if fmt == "bk2" else (meta.lsmv_core_version if fmt == "lsmv" else f"Snes9x v{meta.smv_version}"),
        "rom_sha1": sha1,
        "rom_sha256": sha256,
        "size_bytes": written.stat().st_size,
    }

    if args.verify:
        result["roundtrip"] = verify_movie_roundtrip(written, expected_frames, expected_resets)

    if args.verify_replay:
        replay_backend = None if args.verify_backend == "auto" else args.verify_backend
        ep_expected = (src.report or {}).get("endpoint_sha256")
        result["replay"] = verify_movie_replay(
            written,
            backend=replay_backend,
            max_frames=args.verify_frames,
            expected_endpoint_sha256=ep_expected,
        )

    if args.as_json:
        print(json.dumps(result, indent=2))
    else:
        print(
            f"exported {written} ({fmt}, {result['frames']} frames, "
            f"{result['size_bytes']} B, core={result['target_core']})"
        )
        if "roundtrip" in result:
            print(f"  roundtrip: PASS ({result['roundtrip']['frames_verified']} frames verified)")
        if "replay" in result:
            rp = result["replay"]
            print(
                f"  replay ({rp['backend']}): {rp['frames_replayed']} frames -> "
                f"room={rp['room']} gs={rp['game_state']} xy=({rp['x']},{rp['y']}) "
                f"energy={rp['energy']} endpoint_match={rp['endpoint_matches_report']}"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
