"""Unit tests for super_metroid.tas.shave (metadata preservation, edits, audit)."""

from __future__ import annotations

import zipfile
from pathlib import Path

import numpy as np
import pytest

from super_metroid.tas.lsmv import parse_lsmv
from super_metroid.tas.shave import (
    InputEdit,
    apply_edits,
    audit_lsmv_pair,
    button_names_to_mask,
    count_opposing_dpad,
    export_patched_lsmv,
    find_play_lags,
    frames_to_masks,
    mask_to_button_names,
)


def _make_sample_lsmv(path: Path, lines: list[str], *, rrdata: bytes = b"RRDATA_SAMPLE" * 100) -> Path:
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("systemid", "lsnes-rr1\n")
        zf.writestr("controlsversion", "0\n")
        zf.writestr("coreversion", "bsnes v085 (Compatibility core)\n")
        zf.writestr("gametype", "snes_ntsc\n")
        zf.writestr("authors", "")
        zf.writestr("projectid", "deadbeef" * 5 + "\n")
        zf.writestr("rerecords", "369385\n")
        zf.writestr("rrdata", rrdata)
        zf.writestr("rom.sha256", "a" * 64 + "\n")
        zf.writestr("rom.hint", "Super Metroid (Japan, USA) (En,Ja)\n")
        zf.writestr("starttime.second", "1000000000\n")
        zf.writestr("starttime.subsecond", "0\n")
        zf.writestr("branchname.0", "\n")
        zf.writestr("subtitles", "")
        zf.writestr("input", "\n".join(lines) + "\n")
    return path


def test_button_mask_roundtrip_and_opposing_dpad() -> None:
    m = button_names_to_mask("B+LEFT+RIGHT+Y")
    assert mask_to_button_names(m) == "B+Y+LEFT+RIGHT"
    lr, ud = count_opposing_dpad([0, m, button_names_to_mask("UP+DOWN")])
    assert lr == 1
    assert ud == 1


def test_apply_edits_sequence() -> None:
    base = np.array(
        [
            button_names_to_mask("B+LEFT"),
            button_names_to_mask("B+LEFT"),
            button_names_to_mask("B+LEFT"),
            button_names_to_mask("RIGHT"),
        ],
        dtype=np.uint16,
    )
    edited = apply_edits(
        base,
        [
            InputEdit("xor", 0, button_names_to_mask("Y"), 1),
            InputEdit("delete", 2, 0, 1),
        ],
    )
    assert len(edited) == 3
    assert mask_to_button_names(int(edited[0])) == "B+Y+LEFT"
    assert mask_to_button_names(int(edited[1])) == "B+LEFT"
    assert mask_to_button_names(int(edited[2])) == "RIGHT"


def test_export_preserves_rrdata_opposing_dpad_and_cleans_metadata(tmp_path: Path) -> None:
    base_lines = [
        "F. 0 0|B.....l.....",
        "F. 0 0|B.....lr....",  # intentional L+R frame (must be preserved!)
        "F. 0 0|B.....l.....",
        "F. 0 0|.......r....",
    ]
    rr_payload = bytes(range(256)) * 80  # 20,480 bytes
    base = _make_sample_lsmv(tmp_path / "base.lsmv", base_lines, rrdata=rr_payload)
    mv = parse_lsmv(base)
    masks = apply_edits(
        frames_to_masks(mv.frames),
        [
            InputEdit("xor", 0, button_names_to_mask("Y"), 1),
            InputEdit("delete", 2, 0, 1),
        ],
    )
    out = export_patched_lsmv(
        base,
        masks,
        tmp_path / "clean.lsmv",
        authors="Sniq, vinchinzu",
        rerecords=369385,
        strip_subtitles=True,
    )
    parsed = parse_lsmv(out)
    assert parsed.num_frames == 3
    assert parsed.raw_p1 == ["BY....l.....", "B.....lr....", ".......r...."]

    report = audit_lsmv_pair(base, out)
    assert report["frame_delta"] == -1
    assert report["rrdata_bytes"]["identical"] is True
    assert report["rrdata_bytes"]["edited"] == len(rr_payload)
    assert report["edited_opposing_dpad"] == {"lr": 1, "ud": 0}
    assert report["authors"] == "Sniq, vinchinzu"
    assert report["subtitles_lines"] == 0
    assert report["metadata_issues"] == []


def test_find_play_lags_excludes_elevators() -> None:
    trace = {
        "gs": np.array([8, 8, 8, 8, 9], dtype=np.uint16),
        "fcnt": np.array([10, 10, 11, 11, 11], dtype=np.uint16),
        "fcnt_lag": np.array([20, 21, 22, 23, 24], dtype=np.uint16),
        "pose": np.array([0x001A, 0x001A, 0x0000, 0x0000, 0x001A], dtype=np.uint16),
    }
    assert find_play_lags(trace, exclude_elevators=True) == [1]
    assert find_play_lags(trace, exclude_elevators=False) == [1, 3]
