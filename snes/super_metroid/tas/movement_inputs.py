"""Frame-indexed button edits for deterministic movement trials."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import numpy as np

from retro_harness.controls import SNES_BUTTON_NAMES
from super_metroid.tas.lsmv import _open_lsmv_zip, parse_lsmv


@dataclass(frozen=True)
class ButtonEdit:
    """Edit one button over a half-open interval of zero-based inputs."""

    button: str
    start: int
    stop: int
    shift: int | None = None
    press: bool = False

    def apply(self, actions: np.ndarray) -> None:
        column = SNES_BUTTON_NAMES.index(self.button.upper())
        shift = self.shift or 0
        if not (0 <= self.start < self.stop <= len(actions)
                and 0 <= self.start + shift < self.stop + shift <= len(actions)):
            raise ValueError(f"button edit outside input array: {self}")
        if self.press and self.shift is not None:
            raise ValueError("a forced press cannot also shift an interval")
        original = actions[self.start:self.stop, column].copy()
        actions[self.start:self.stop, column] = self.press
        if self.shift is not None:
            actions[self.start + shift:self.stop + shift, column] |= original


def edit_lsmv(source: Path, output: Path, edits: list[ButtonEdit]) -> None:
    """Write a power-on movie variant, preserving metadata and other ports."""
    if source.resolve() == output.resolve():
        raise ValueError("write the variant to a different movie path")
    movie = parse_lsmv(source)
    if movie.has_subframes or any(movie.resets):
        raise ValueError("movie edits require frame-aligned inputs without resets")
    original = np.asarray(movie.frames, dtype=np.uint8)
    actions = original.copy()
    for edit in edits:
        edit.apply(actions)
    changed = np.flatnonzero(np.any(actions != original, axis=1))
    if not len(changed):
        raise ValueError(f"button edits did not change any controller inputs: {edits}")
    with _open_lsmv_zip(source) as template, ZipFile(output, "w", ZIP_DEFLATED) as out:
        if any(name in template.namelist() for name in ("savestate", "anchor")):
            raise ValueError("expected a power-on movie")
        lines = template.read("input").splitlines(keepends=True)
        indices = [i for i, line in enumerate(lines) if b"|" in line]
        if len(indices) != len(actions):
            raise ValueError("could not map movie inputs to archive lines")
        alphabet = b"BYsSudlrAXLR"
        for i in changed:
            head, sep, tail = lines[indices[i]].partition(b"|")
            if len(tail.rstrip(b"\r\n")) < len(alphabet):
                raise ValueError(f"short P1 field on movie input {i}")
            field = bytes(ch if pressed else ord(".") for ch, pressed in zip(alphabet, actions[i]))
            lines[indices[i]] = head + sep + field + tail[len(alphabet):]
        for info in template.infolist():
            out.writestr(info, b"".join(lines) if info.filename == "input" else template.read(info))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("movie", type=Path)
    parser.add_argument("trials", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    trials = json.loads(args.trials.read_text())
    for name, edits in trials.items():
        if not name.replace("-", "").isalnum():
            raise ValueError(f"invalid trial name: {name}")
        edit_lsmv(args.movie, args.out / f"{name}.lsmv", [ButtonEdit(**edit) for edit in edits])


if __name__ == "__main__":
    main()
