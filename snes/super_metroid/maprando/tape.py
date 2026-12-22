"""Bank and replay committed SNES-12 frames for a single Map Rando ROM."""

from __future__ import annotations

from collections.abc import Callable
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import tempfile
from typing import Any

import numpy as np

from retro_harness.controls import SNES_DOWN, SNES_LEFT, SNES_RIGHT, SNES_UP


def ram_digest(env: Any) -> str:
    return sha256(env.get_ram().tobytes()).hexdigest()


def opposing_dpad_frames(actions: np.ndarray | list[np.ndarray]) -> int:
    """Count SNES-12 frames that press UP+DOWN or LEFT+RIGHT simultaneously."""
    arr = np.asarray(actions)
    if arr.size == 0:
        return 0
    return int(np.count_nonzero(
        (arr[:, SNES_UP] & arr[:, SNES_DOWN])
        | (arr[:, SNES_LEFT] & arr[:, SNES_RIGHT])
    ))


class RouteTape:
    def __init__(self, path: Path, rom: Path) -> None:
        self.path = path
        self.rom_sha256 = sha256(rom.read_bytes()).hexdigest()
        self.frames: list[np.ndarray] = []
        self.boundaries: list[dict[str, Any]] = []
        self.checkpoint: dict[str, Any] = {}
        self.step_checkpoints: list[dict[str, Any]] = []

    def load(self) -> None:
        with np.load(self.path, allow_pickle=False) as tape:
            meta = json.loads(tape["metadata"].item())
            frames = tape["actions"]
        if meta["version"] != 1 or meta["rom_sha256"] != self.rom_sha256:
            raise ValueError("Tape format or seed ROM does not match")
        if frames.dtype != np.uint8 or frames.ndim != 2 or frames.shape[1] != 12 or np.any(frames > 1):
            raise ValueError("Invalid SNES-12 action array")
        self.boundaries = meta["boundaries"]
        counts = [boundary["end_frame"] for boundary in self.boundaries]
        if not counts or counts != sorted(counts) or counts[0] < 0 or counts[-1] != len(frames):
            raise ValueError("Invalid tape frame boundaries")
        self.frames = list(frames)
        self.checkpoint = meta["checkpoint"]
        self.step_checkpoints = list(meta.get("step_checkpoints", ()))

    def append(self, action: np.ndarray) -> None:
        self.frames.append(np.array(action, dtype=np.uint8, copy=True))

    def _compact_checkpoint(self, end_frame: int, checkpoint: dict[str, Any]) -> dict[str, Any]:
        """Store a compact forkable snapshot without duplicating the cumulative ``steps`` log."""
        steps = checkpoint.get("steps", ())
        return {
            "end_frame": int(end_frame),
            "world": deepcopy(checkpoint["world"]),
            "location": deepcopy(checkpoint["location"]),
            "total_frames": checkpoint["total_frames"],
            "items": deepcopy(list(checkpoint.get("items", ()))),
            "bosses": deepcopy(list(checkpoint.get("bosses", ()))),
            "step_count": len(steps),
        }

    def load_checkpoint_at(self, boundary_index: int) -> dict[str, Any] | None:
        """Reconstruct a full checkpoint dict at ``boundary_index``, if stored."""
        if boundary_index < 0 or boundary_index >= len(self.boundaries):
            raise IndexError(f"boundary_index out of range: {boundary_index}")
        end_frame = self.boundaries[boundary_index]["end_frame"]
        for snap in self.step_checkpoints:
            if int(snap["end_frame"]) == int(end_frame):
                step_count = int(snap.get("step_count", 0))
                return {
                    "world": snap["world"],
                    "location": snap["location"],
                    "steps": list(self.checkpoint.get("steps", ()))[:step_count],
                    "total_frames": snap["total_frames"],
                    "items": list(snap.get("items", ())),
                    "bosses": list(snap.get("bosses", ())),
                }
        if boundary_index == len(self.boundaries) - 1 and self.checkpoint:
            return dict(self.checkpoint)
        return None

    def _write_npz(self) -> None:
        meta: dict[str, Any] = {
            "version": 1,
            "rom_sha256": self.rom_sha256,
            "boundaries": self.boundaries,
            "checkpoint": self.checkpoint,
        }
        if self.step_checkpoints:
            meta["step_checkpoints"] = self.step_checkpoints
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=self.path.parent, suffix=".npz", delete=False) as tmp:
            tmp_path = Path(tmp.name)
        try:
            np.savez_compressed(
                tmp_path,
                actions=np.asarray(self.frames, dtype=np.uint8).reshape(-1, 12),
                metadata=json.dumps(meta),
            )
            tmp_path.replace(self.path)
        finally:
            tmp_path.unlink(missing_ok=True)

    def save(
        self,
        env: Any,
        checkpoint: dict[str, Any],
        *,
        events: list[str] | tuple[str, ...] | None = None,
        save_fork_checkpoint: bool = False,
    ) -> None:
        boundary: dict[str, Any] = {"end_frame": len(self.frames), "ram_sha256": ram_digest(env)}
        if events:
            boundary["events"] = [str(ev) for ev in events]
        self.boundaries.append(boundary)
        self.checkpoint = checkpoint
        if save_fork_checkpoint and "world" in checkpoint and "location" in checkpoint and "total_frames" in checkpoint:
            self.step_checkpoints.append(self._compact_checkpoint(len(self.frames), checkpoint))
        self._write_npz()

    def fork(
        self,
        dest_path: Path,
        *,
        boundary_index: int | None = None,
        checkpoint: dict[str, Any] | None = None,
    ) -> RouteTape:
        """Write a new independent tape forked at ``boundary_index`` (default: tip)."""
        idx = len(self.boundaries) - 1 if boundary_index is None else int(boundary_index)
        if idx < 0 or idx >= len(self.boundaries):
            raise IndexError(f"boundary_index out of range: {idx}")
        fork_ckpt = checkpoint if checkpoint is not None else self.load_checkpoint_at(idx)
        if fork_ckpt is None:
            raise ValueError(f"No forkable checkpoint stored at boundary {idx} (end_frame={self.boundaries[idx]['end_frame']})")
        end_frame = int(self.boundaries[idx]["end_frame"])
        forked = RouteTape.__new__(RouteTape)
        forked.path = Path(dest_path)
        forked.rom_sha256 = self.rom_sha256
        forked.frames = [np.array(a, dtype=np.uint8, copy=True) for a in self.frames[:end_frame]]
        forked.boundaries = [dict(b) for b in self.boundaries[: idx + 1]]
        forked.checkpoint = fork_ckpt
        forked.step_checkpoints = [dict(c) for c in self.step_checkpoints if int(c["end_frame"]) <= end_frame]
        forked._write_npz()
        return forked

    def replay(
        self,
        env: Any,
        *,
        on_frame: Callable[[int, Any], None] | None = None,
    ) -> None:
        env.reset()
        start = 0
        for boundary in self.boundaries:
            end = boundary["end_frame"]
            for index in range(start, end):
                env.step(self.frames[index])
                if on_frame is not None:
                    on_frame(index + 1, env)
            if ram_digest(env) != boundary["ram_sha256"]:
                raise ValueError(f"Replay diverged at frame {end}")
            start = end
