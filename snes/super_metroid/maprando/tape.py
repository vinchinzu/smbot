"""Bank and replay committed SNES-12 frames for a single Map Rando ROM."""

from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path
import tempfile
from typing import Any

import numpy as np


def ram_digest(env: Any) -> str:
    return sha256(env.get_ram().tobytes()).hexdigest()


class RouteTape:
    def __init__(self, path: Path, rom: Path) -> None:
        self.path = path
        self.rom_sha256 = sha256(rom.read_bytes()).hexdigest()
        self.frames: list[np.ndarray] = []
        self.boundaries: list[dict[str, Any]] = []
        self.checkpoint: dict[str, Any] = {}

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

    def append(self, action: np.ndarray) -> None:
        self.frames.append(np.array(action, dtype=np.uint8, copy=True))

    def save(self, env: Any, checkpoint: dict[str, Any]) -> None:
        self.boundaries.append({"end_frame": len(self.frames), "ram_sha256": ram_digest(env)})
        meta = {
            "version": 1,
            "rom_sha256": self.rom_sha256,
            "boundaries": self.boundaries,
            "checkpoint": checkpoint,
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=self.path.parent, suffix=".npz", delete=False) as tmp:
            tmp_path = Path(tmp.name)
        try:
            np.savez_compressed(
                tmp_path, actions=np.asarray(self.frames, dtype=np.uint8).reshape(-1, 12),
                metadata=json.dumps(meta),
            )
            tmp_path.replace(self.path)
        finally:
            tmp_path.unlink(missing_ok=True)

    def replay(self, env: Any) -> None:
        env.reset()
        start = 0
        for boundary in self.boundaries:
            end = boundary["end_frame"]
            for index in range(start, end):
                env.step(self.frames[index])
            if ram_digest(env) != boundary["ram_sha256"]:
                raise ValueError(f"Replay diverged at frame {end}")
            start = end
