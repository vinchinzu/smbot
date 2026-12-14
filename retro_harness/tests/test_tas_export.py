"""Unit tests for TASVideos movie export (.bk2, .lsmv, .smv) and round-trip parsing."""

from __future__ import annotations

import hashlib
import json
import zipfile
from pathlib import Path

import numpy as np
import pytest

from retro_harness.bk2 import parse_bk2
from retro_harness.cores import resolve_movie_backend
from retro_harness.tas_export import (
    MovieExportMetadata,
    MovieSubtitle,
    default_bk2_core_for_backend,
    default_format_for_backend,
    export_movie,
    write_bk2,
    write_lsmv,
    write_smv,
)
from super_metroid.tas.lsmv import parse_lsmv
from super_metroid.tas.smv import parse_smv_env


def _sample_frames() -> tuple[list[list[int]], list[bool]]:
    # SNES-12 order: [B, Y, Select, Start, Up, Down, Left, Right, A, X, L, R]
    frames = [
        [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],  # idle
        [0, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0],  # Start
        [1, 0, 0, 0, 0, 0, 0, 1, 0, 0, 0, 0],  # B + Right
        [0, 1, 0, 0, 1, 0, 1, 0, 1, 1, 1, 1],  # Y + Up + Left + A + X + L + R
        [0, 0, 1, 0, 0, 1, 1, 1, 0, 0, 0, 0],  # Select + Down + L+R (opposing D-pad)
        [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],  # reset frame
        [1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1],  # all 12 buttons
    ]
    resets = [False, False, False, False, False, True, False]
    return frames, resets


def test_write_bk2_roundtrip_and_sync_settings(tmp_path: Path) -> None:
    frames, resets = _sample_frames()
    out = tmp_path / "run_v115.bk2"
    meta = MovieExportMetadata(
        author="tester",
        game_name="Super Metroid (Japan, USA) (En,Ja)",
        rom_sha1="da957f0d63d14cb441d215462904c4fa8519c613",
        rerecord_count=42,
        backend="bsnes",
        comments=["Clean power-on export"],
        subtitles=[MovieSubtitle(frame=2, duration=60, text="Ceres")],
    )
    write_bk2(frames, out, resets=resets, meta=meta)

    parsed = parse_bk2(out)
    assert parsed.frames == frames
    assert parsed.header["Author"] == "tester"
    assert parsed.header["Core"] == "BSNESv115+"
    assert parsed.header["SHA1"] == "DA957F0D63D14CB441D215462904C4FA8519C613"
    assert parsed.header["rerecordCount"] == "42"
    assert resolve_movie_backend(out) == "bsnes"

    with zipfile.ZipFile(out) as zf:
        names = set(zf.namelist())
        assert {"Header.txt", "Input Log.txt", "Comments.txt", "Subtitles.txt", "SyncSettings.json"} <= names
        sync = json.loads(zf.read("SyncSettings.json").decode("utf-8"))
        assert "BsnesCore+SnesSyncSettings" in sync["o"]["$type"]
        assert sync["o"]["Entropy"] == 0
        log_lines = zf.read("Input Log.txt").decode("utf-8").splitlines()
        assert log_lines[0] == "[Input]"
        assert log_lines[-1] == "[/Input]"
        assert log_lines[2 + 5].startswith("|R.|")
        assert "subtitle 2 0 0 60 FFFFFFFF Ceres" in zf.read("Subtitles.txt").decode("utf-8")


def test_write_bk2_legacy_bsnes_core_includes_p2_and_resolves_v085(tmp_path: Path) -> None:
    frames, _ = _sample_frames()
    out = tmp_path / "run_compat.bk2"
    write_bk2(frames, out, meta=MovieExportMetadata(backend="bsnes_v085"))

    parsed = parse_bk2(out)
    assert parsed.frames == frames
    assert parsed.header["Core"] == "BSNES"
    assert resolve_movie_backend(out) == "bsnes_v085"

    with zipfile.ZipFile(out) as zf:
        sync = json.loads(zf.read("SyncSettings.json").decode("utf-8"))
        assert "LibsnesCore+SnesSyncSettings" in sync["o"]["$type"]
        assert sync["o"]["Profile"] == "Compatibility"
        assert "#P2 Up|" in zf.read("Input Log.txt").decode("utf-8")


def test_write_lsmv_roundtrip_and_members(tmp_path: Path) -> None:
    frames, resets = _sample_frames()
    out = tmp_path / "run.lsmv"
    sha256 = "12b77c4bc9c1832cee8881244659065ee1d84c70c3d29e6eaf92e6798cc2ca72"
    meta = MovieExportMetadata(
        author="tester",
        game_name="Super Metroid (Japan, USA) (En,Ja)",
        rom_sha256=sha256,
        rerecord_count=123,
        subtitles=[MovieSubtitle(frame=0, duration=90, text="Intro")],
    )
    write_lsmv(frames, out, resets=resets, meta=meta)

    parsed = parse_lsmv(out)
    assert parsed.frames == frames
    assert parsed.resets == resets
    assert not parsed.has_subframes
    assert parsed.author == "tester"
    assert parsed.meta["systemid"] == "lsnes-rr1"
    assert parsed.meta["gametype"] == "snes_ntsc"
    assert parsed.meta["coreversion"] == "bsnes v085 (Compatibility core)"
    assert parsed.meta["rom.sha256"] == sha256
    assert parsed.meta["rerecords"] == "123"
    assert resolve_movie_backend(out) == "bsnes_v085"
    assert resolve_movie_backend(out, prefer_in_process=False) == "lsnes"

    with zipfile.ZipFile(out) as zf:
        assert "0 90 Intro" in zf.read("subtitles").decode("utf-8")
        assert zf.read("controlsversion").decode("utf-8").strip() == "0"
        assert zf.read("starttime.second").decode("utf-8").strip() == "1000000000"


@pytest.mark.parametrize("smv_version", [4, 5])
def test_write_smv_roundtrip(tmp_path: Path, smv_version: int) -> None:
    frames, resets = _sample_frames()
    out = tmp_path / f"run_v{smv_version}.smv"
    meta = MovieExportMetadata(
        author="tester",
        game_name="Super Metroid",
        rom_crc32="D63ED5F8",
        rerecord_count=77,
        smv_version=smv_version,
    )
    write_smv(frames, out, resets=resets, meta=meta)

    parsed = parse_smv_env(out)
    assert parsed.raw.version == smv_version
    assert parsed.raw.author == "tester"
    assert parsed.raw.rom_crc32 == "D63ED5F8"
    assert parsed.raw.rom_name == "Super Metroid"
    assert parsed.raw.rerecord_count == 77
    assert parsed.raw.starts_from_reset is True
    assert parsed.frames == frames
    assert [w == 0xFFFF for w in parsed.raw.p1_words] == resets
    assert resolve_movie_backend(out) == "snes9x"


def test_strip_opposing_dpad_and_prepend_idle(tmp_path: Path) -> None:
    frames = [[0, 0, 0, 0, 1, 1, 1, 1, 1, 0, 0, 0]]  # U+D + L+R + A
    out = tmp_path / "sanitized.lsmv"
    export_movie(frames, out, strip_opposing_dpad=True, prepend_idle=2)
    parsed = parse_lsmv(out)
    assert parsed.num_frames == 3
    assert parsed.frames[0] == [0] * 12
    assert parsed.frames[1] == [0] * 12
    assert parsed.frames[2] == [0, 0, 0, 0, 0, 0, 0, 0, 1, 0, 0, 0]


def test_super_metroid_export_cli_from_master_tape(tmp_path: Path) -> None:
    from super_metroid.tas.export import main as export_main

    frames, _ = _sample_frames()
    arr = np.asarray(frames[:5], dtype=np.int8)
    stem = tmp_path / "demo_tape"
    np.savez_compressed(stem.with_suffix(".npz"), actions=arr)
    report = {
        "backend": "bsnes_v085",
        "tape_sha256": hashlib.sha256(arr.tobytes()).hexdigest(),
        "rom_sha1": "da957f0d63d14cb441d215462904c4fa8519c613",
        "rom_sha256": "12b77c4bc9c1832cee8881244659065ee1d84c70c3d29e6eaf92e6798cc2ca72",
        "rollout_restores": 19,
        "credits_complete": True,
        "rows": [
            {"segment": "s1", "room": "0xDF45", "name": "Ceres Elevator", "frames": 2},
            {"segment": "s1", "room": "0xDF8D", "name": "Falling Tile", "frames": 3},
        ],
    }
    stem.with_suffix(".json").write_text(json.dumps(report), encoding="utf-8")

    for ext in ("lsmv", "bk2", "smv"):
        out = tmp_path / f"exported.{ext}"
        rc = export_main(
            [
                "--tape",
                str(stem),
                "--out",
                str(out),
                "--subtitles",
                "--verify",
            ]
        )
        assert rc == 0
        assert out.is_file()

    assert default_format_for_backend("bsnes_v085") == "lsmv"
    assert default_format_for_backend("bsnes") == "bk2"
    assert default_bk2_core_for_backend("snes9x") == "Snes9x"
