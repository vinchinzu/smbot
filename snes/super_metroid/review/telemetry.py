"""Per-frame telemetry of a Clean tape, from one guarded power-on replay.

The replay is :func:`splice.benchmark.scan_master_splits`, so one pass yields
the split sidecar, row-leave checkpoints (shared with ``policy build``) and the
columns here. Everything is read from WRAM; nothing is written to the core.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from typing import Any

import numpy as np

from super_metroid.paths import GAME_DIR

REVIEW_DIR = GAME_DIR / "recordings" / "review"
CERES_ELEVATOR = 0xDF45
LANDING_SITE = 0x91F8
FACING_FORWARD = 0x9B  # boarding pose: the human timer stops on its first frame

# column -> (WRAM address, dtype)
_WORDS: dict[str, tuple[int, str]] = {
    "room": (0x079B, "u2"), "door": (0x0797, "u2"), "gs": (0x0998, "u2"),
    "items": (0x09A4, "u2"), "beams": (0x09A8, "u2"),
    "energy": (0x09C2, "u2"), "max_energy": (0x09C4, "u2"),
    "missiles": (0x09C6, "u2"), "max_missiles": (0x09C8, "u2"),
    "supers": (0x09CA, "u2"), "max_supers": (0x09CC, "u2"),
    "pbs": (0x09CE, "u2"), "max_pbs": (0x09D0, "u2"),
    "selected": (0x09D2, "u2"), "pose": (0x0A1C, "u2"),
    "vdir": (0x0B36, "u2"), "bombs": (0x0CD2, "u2"),
    "invuln": (0x18A8, "u2"),
    "rng": (0x05E5, "u2"),
}


@dataclass
class Telemetry:
    """Columns of one replayed tape; index ``i`` is the state after input ``i``."""

    cols: dict[str, np.ndarray]
    actions: np.ndarray
    rows: list[dict[str, Any]]
    splits: dict[str, Any]
    stem: str

    def __len__(self) -> int:
        return len(self.cols["room"])

    @cached_property
    def video_start(self) -> int:
        """First frame Ceres Station is on screen: where a video begins, its time zero.

        0 when the tape never shows it (a partial or synthetic tape).
        """
        shown = np.nonzero((self.cols["room"] == CERES_ELEVATOR) & np.isin(self.cols["gs"], (7, 8)))[0]
        return int(shown[0]) if len(shown) else 0

    @cached_property
    def boarding(self) -> int | None:
        """Frames from power-on to boarding, where the human timer stops.

        The first frame of Samus's last forward-facing run in Landing Site
        before the ship split (gs 38), counted like a row end (index + 1).
        Samus also faces forward leaving the ship at R12, so only the final run
        counts. ``None`` when the tape never boards.
        """
        ship = self.splits.get("ship_abs_frame")
        if ship is None:
            return None
        hits = (self.cols["room"][:ship] == LANDING_SITE) & (self.cols["pose"][:ship] == FACING_FORWARD) & (self.cols["gs"][:ship] == 8)
        found = np.flatnonzero(hits)
        if not len(found):
            return None
        first = int(found[-1])
        while first > 0 and hits[first - 1]:
            first -= 1
        return first + 1

    def __getattr__(self, name: str) -> np.ndarray:
        cols = self.__dict__.get("cols", {})
        if name in cols:
            return cols[name]
        raise AttributeError(name)

    def row_bounds(self) -> list[tuple[int, int, dict[str, Any]]]:
        """``(first_frame_index, end_exclusive, ledger_row)`` for every replayed row."""
        out, start = [], 0
        for row in self.rows:
            end = start + int(row["frames"])
            if start >= len(self):
                break
            out.append((start, min(end, len(self)), row))
            start = end
        return out

    def locate(self, index: int) -> tuple[dict[str, Any], int]:
        """Ledger row containing frame ``index`` and the offset inside it.

        The credits tail follows the last row and counts as part of it.
        """
        bounds = self.row_bounds()
        if bounds and 0 <= index < len(self):
            for start, end, row in bounds:
                if start <= index < end:
                    return row, index - start
            start, _end, row = bounds[-1]
            return row, index - start
        raise IndexError(f"frame {index} is outside the traced tape ({len(self)})")

    def row_start(self, row_num: int) -> int:
        for start, _end, row in self.row_bounds():
            if int(row["row"]) == row_num:
                return start
        raise KeyError(f"row {row_num} is not in the traced tape")


def review_dir(stem: Path) -> Path:
    return REVIEW_DIR / stem.name


def load_tape(stem: Path) -> tuple[dict[str, Any], np.ndarray]:
    report = json.loads(stem.with_suffix(".json").read_text())
    with np.load(stem.with_suffix(".npz")) as data:
        actions = data["actions"]
    return report, actions


def trace(stem: Path, *, through_row: int | None = None, checkpoints: bool = True) -> Telemetry:
    """Replay ``stem`` from power-on and cache telemetry under ``recordings/review``."""
    from super_metroid.splice.benchmark import scan_master_splits

    report, actions = load_tape(stem)
    total = len(actions)
    if through_row is not None:
        total = sum(int(r["frames"]) for r in report["rows"] if int(r["row"]) <= through_row)
    cols = {name: np.zeros(total, dtype=dtype) for name, (_, dtype) in _WORDS.items()}
    cols["x"] = np.zeros(total, dtype="f4")
    cols["y"] = np.zeros(total, dtype="f4")

    def on_frame(frame: int, _row: int, ram: Any, _env: Any) -> None:
        i = frame - 1
        for name, (addr, _dtype) in _WORDS.items():
            cols[name][i] = int(ram[addr]) | int(ram[addr + 1]) << 8
        cols["x"][i] = (int(ram[0x0AF6]) | int(ram[0x0AF7]) << 8) + (int(ram[0x0AF9]) / 256)
        cols["y"][i] = (int(ram[0x0AFA]) | int(ram[0x0AFB]) << 8) + (int(ram[0x0AFD]) / 256)

    splits = scan_master_splits(
        stem,
        save_checkpoints=checkpoints,
        through_row=through_row,
        write_sidecar=False,
        on_frame=on_frame,
    )
    cols["vdir"] &= 0xFF
    out = review_dir(stem)
    out.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(out / "telemetry.npz", **cols)
    meta = {
        "stem": str(stem),
        "tape_sha256": report["tape_sha256"],
        "through_row": through_row,
        "frames": total,
        "splits": splits,
    }
    (out / "telemetry.json").write_text(json.dumps(meta, indent=2) + "\n")
    return load(stem)


def load(stem: Path) -> Telemetry:
    """Cached telemetry for ``stem``; raises when missing or from another tape."""
    out = review_dir(stem)
    meta_path = out / "telemetry.json"
    if not meta_path.is_file():
        raise FileNotFoundError(f"no telemetry for {stem.name}; run `review trace {stem}`")
    meta = json.loads(meta_path.read_text())
    report, actions = load_tape(stem)
    if meta["tape_sha256"] != report["tape_sha256"]:
        raise ValueError(f"telemetry for {stem.name} is from another tape; re-run `review trace`")
    with np.load(out / "telemetry.npz") as data:
        cols = {name: data[name] for name in data.files}
    n = len(cols["room"])
    return Telemetry(cols, actions[:n], report["rows"], meta["splits"], str(stem))


__all__ = ["REVIEW_DIR", "Telemetry", "load", "load_tape", "review_dir", "trace"]
