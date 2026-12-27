"""Bank and replay committed SNES-12 frames for a single Map Rando ROM."""

from __future__ import annotations

import atexit
from collections.abc import Callable
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import tempfile
import time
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


class WriteBudget:
    """Lets a file that grows with the run be rewritten often, for a bounded share of the time.

    Rewriting everything after each step costs a run of n steps O(n^2): by step 1,400 a tape
    took 5.7 s to save, more than most steps take to play.
    """

    def __init__(self, share: float = 0.04, free_s: float = 0.1) -> None:
        self.share, self.free_s = share, free_s
        self.cost_s, self._ended = 0.0, 0.0

    def due(self) -> bool:
        return self.cost_s <= self.free_s or time.monotonic() - self._ended >= self.cost_s / self.share

    def charge(self, t0: float) -> None:
        self._ended = time.monotonic()
        self.cost_s = self._ended - t0


class RouteTape:
    def __init__(self, path: Path, rom: Path) -> None:
        self._budget = WriteBudget()
        self._unsaved = False
        self.path = path
        self.rom_sha256 = sha256(rom.read_bytes()).hexdigest()
        self.frames: list[np.ndarray] = []
        self.boundaries: list[dict[str, Any]] = []
        self.checkpoint: dict[str, Any] = {}
        self.step_checkpoints: list[dict[str, Any]] = []
        #: One provenance record per process that extended this tape (``ledger.new_segment``).
        self.segments: list[dict[str, Any]] = []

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
        # Tapes older than 2026-12-26 do not say how many processes made them.
        self.segments = list(meta.get("segments", ({"unknown": True},)))

    def append(self, action: np.ndarray) -> None:
        self.frames.append(np.array(action, dtype=np.uint8, copy=True))

    def _compact_checkpoint(
        self,
        end_frame: int,
        checkpoint: dict[str, Any],
        *,
        boundary_index: int | None = None,
    ) -> dict[str, Any]:
        """Store a compact forkable snapshot without duplicating the cumulative ``steps`` log."""
        steps = checkpoint.get("steps", ())
        out: dict[str, Any] = {
            "end_frame": int(end_frame),
            "world": deepcopy(checkpoint["world"]),
            "location": deepcopy(checkpoint["location"]),
            "total_frames": checkpoint["total_frames"],
            "items": deepcopy(list(checkpoint.get("items", ()))),
            "bosses": deepcopy(list(checkpoint.get("bosses", ()))),
            "step_count": len(steps),
        }
        if boundary_index is not None:
            out["boundary_index"] = int(boundary_index)
        return out

    def load_checkpoint_at(self, boundary_index: int) -> dict[str, Any] | None:
        """Reconstruct a full checkpoint dict at ``boundary_index``, if stored."""
        if boundary_index < 0 or boundary_index >= len(self.boundaries):
            raise IndexError(f"boundary_index out of range: {boundary_index}")
        end_frame = self.boundaries[boundary_index]["end_frame"]
        exact: dict[str, Any] | None = None
        last_frame_match: dict[str, Any] | None = None
        for snap in self.step_checkpoints:
            if snap.get("boundary_index") is not None and int(snap["boundary_index"]) == int(boundary_index):
                exact = snap
                break
            if int(snap["end_frame"]) == int(end_frame):
                last_frame_match = snap
        chosen = exact if exact is not None else last_frame_match
        if chosen is not None:
            step_count = int(chosen.get("step_count", 0))
            return {
                "world": chosen["world"],
                "location": chosen["location"],
                "steps": list(self.checkpoint.get("steps", ()))[:step_count],
                "total_frames": chosen["total_frames"],
                "items": list(chosen.get("items", ())),
                "bosses": list(chosen.get("bosses", ())),
            }
        if boundary_index == len(self.boundaries) - 1 and self.checkpoint:
            return dict(self.checkpoint)
        return None

    def _write_or_defer(self) -> None:
        """Persist now if the write budget allows, else at a later save, :meth:`flush` or exit."""
        if self._budget.due():
            self._write_npz()
        elif not self._unsaved:
            self._unsaved = True
            atexit.register(self.flush)

    def flush(self) -> None:
        """Write a deferred save. The file on disk is a complete, older tape until then."""
        if self._unsaved:
            self._write_npz()

    def close(self) -> None:
        """Write the final file, including what the run learned about itself after its last step."""
        if self.boundaries:
            self._write_npz()

    def _write_npz(self) -> None:
        t0 = time.monotonic()
        # The session appends to ``frames`` while a save is pending. A tape ends on a boundary.
        frames = self.frames[:self.boundaries[-1]["end_frame"]] if self.boundaries else self.frames
        meta: dict[str, Any] = {
            "version": 1,
            "rom_sha256": self.rom_sha256,
            "boundaries": self.boundaries,
            "checkpoint": self.checkpoint,
        }
        if self.step_checkpoints:
            meta["step_checkpoints"] = self.step_checkpoints
        if self.segments:
            meta["segments"] = self.segments
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=self.path.parent, suffix=".npz", delete=False) as tmp:
            tmp_path = Path(tmp.name)
        try:
            np.savez_compressed(
                tmp_path,
                actions=np.asarray(frames, dtype=np.uint8).reshape(-1, 12),
                metadata=json.dumps(meta),
            )
            tmp_path.replace(self.path)
        finally:
            tmp_path.unlink(missing_ok=True)
        self._budget.charge(t0)
        if self._unsaved:
            self._unsaved = False
            atexit.unregister(self.flush)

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
            self.step_checkpoints.append(
                self._compact_checkpoint(
                    len(self.frames),
                    checkpoint,
                    boundary_index=len(self.boundaries) - 1,
                )
            )
        self._write_or_defer()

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
        forked._budget, forked._unsaved = WriteBudget(), False
        forked.path = Path(dest_path)
        forked.rom_sha256 = self.rom_sha256
        forked.frames = [np.array(a, dtype=np.uint8, copy=True) for a in self.frames[:end_frame]]
        forked.boundaries = [dict(b) for b in self.boundaries[: idx + 1]]
        forked.checkpoint = fork_ckpt
        forked.segments = [deepcopy(s) for s in self.segments if int(s.get("start_frame", 0)) <= end_frame]
        forked.step_checkpoints = [
            dict(c)
            for c in self.step_checkpoints
            if int(c["end_frame"]) <= end_frame
            and (c.get("boundary_index") is None or int(c["boundary_index"]) <= idx)
        ]
        forked._write_npz()
        return forked

    def truncate_to_boundary(self, boundary_index: int) -> dict[str, Any]:
        """Truncate this tape in-place to ``boundary_index``; the file follows within the write budget.

        Mutates ``self.frames`` in-place so any :class:`MapRandoSession` aliasing
        ``tape.frames`` stays synchronized. Returns a deep copy of the restored
        checkpoint dictionary.
        """
        idx = int(boundary_index)
        if idx < 0 or idx >= len(self.boundaries):
            raise IndexError(f"boundary_index out of range: {idx}")
        ckpt = self.load_checkpoint_at(idx)
        if ckpt is None:
            raise ValueError(
                f"No forkable checkpoint stored at boundary {idx} (end_frame={self.boundaries[idx]['end_frame']})"
            )
        end_frame = int(self.boundaries[idx]["end_frame"])
        del self.frames[end_frame:]
        self.boundaries = [dict(b) for b in self.boundaries[: idx + 1]]
        self.step_checkpoints = [
            deepcopy(c)
            for c in self.step_checkpoints
            if int(c["end_frame"]) <= end_frame
            and (c.get("boundary_index") is None or int(c["boundary_index"]) <= idx)
        ]
        self.checkpoint = deepcopy(ckpt)
        self._write_or_defer()
        return deepcopy(ckpt)

    def find_boundary_for_step(self, step_count: int) -> int:
        """Return the boundary index whose stored checkpoint has ``step_count`` completed steps.

        Falls back to the latest boundary with ``step_count <= target`` if an exact
        match is absent. Raises :class:`ValueError` if no forkable boundary qualifies.
        """
        target = int(step_count)
        if target < 0:
            raise ValueError(f"step_count must be >= 0, got {target}")
        end_to_idx = {int(b["end_frame"]): idx for idx, b in enumerate(self.boundaries)}
        best_idx: int | None = None
        best_steps = -1
        for snap in self.step_checkpoints:
            sc = int(snap.get("step_count", -1))
            ef = int(snap.get("end_frame", -1))
            b_idx = snap.get("boundary_index")
            if b_idx is not None and 0 <= int(b_idx) < len(self.boundaries):
                idx = int(b_idx)
            else:
                idx = end_to_idx.get(ef)
            if idx is None:
                continue
            if sc == target:
                return idx
            if sc < target and sc > best_steps:
                best_steps = sc
                best_idx = idx
        if target == len(self.checkpoint.get("steps", ())) and self.boundaries:
            return len(self.boundaries) - 1
        if best_idx is not None:
            return best_idx
        raise ValueError(f"No forkable checkpoint found at or before step {target}")

    def find_last_failed_step_index(self) -> int | None:
        """Return the 1-based ``step_index`` of the most recent failed step in the checkpoint."""
        steps = self.checkpoint.get("steps", ())
        for idx in range(len(steps) - 1, -1, -1):
            st = steps[idx]
            if isinstance(st, dict) and not bool(st.get("success", True)):
                return int(st.get("step_index", idx + 1))
        return None

    def replay(
        self,
        env: Any,
        *,
        on_frame: Callable[[int, Any], None] | None = None,
        stop_boundary: int | None = None,
    ) -> None:
        env.reset()
        limit = len(self.boundaries) if stop_boundary is None else int(stop_boundary) + 1
        if limit < 0 or limit > len(self.boundaries):
            raise IndexError(f"stop_boundary out of range: {stop_boundary}")
        start = 0
        for boundary in self.boundaries[:limit]:
            end = boundary["end_frame"]
            for index in range(start, end):
                env.step(self.frames[index])
                if on_frame is not None:
                    on_frame(index + 1, env)
            if ram_digest(env) != boundary["ram_sha256"]:
                raise ValueError(f"Replay diverged at frame {end}")
            start = end

    def extract_step_repro(
        self,
        env: Any,
        step_index: int,
        out_dir: Path,
        *,
        rom_path: Path | None = None,
        spoiler_path: Path | None = None,
    ) -> dict[str, Any]:
        """Replay to the entry boundary of ``step_index`` (1-based), dump ``.state``, and build a 1-edge repro command."""
        steps = list(self.checkpoint.get("steps", ()))
        if step_index == -1:
            last_fail = self.find_last_failed_step_index()
            if last_fail is None:
                raise ValueError("Tape has no failed steps to reproduce")
            step_index = last_fail
        if step_index < 1 or step_index > len(steps):
            raise ValueError(f"step_index {step_index} out of range 1..{len(steps)}")
        step_rec = steps[step_index - 1]
        entry_boundary = self.find_boundary_for_step(step_index - 1)
        self.replay(env, stop_boundary=entry_boundary)
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        state_path = out_dir / f"{self.path.stem}_step{step_index}_entry.state"
        em = getattr(env, "em", env)
        state_bytes = em.get_state()
        state_path.write_bytes(state_bytes)

        rom_arg = str(rom_path) if rom_path is not None else "<ROM>"
        cmd_parts = [
            "QT_QPA_PLATFORM=offscreen SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy",
            "uv run python -m super_metroid.maprando",
            f"--rom {rom_arg}",
            f"--state {state_path}",
            "--steps 1",
        ]
        if spoiler_path is not None:
            cmd_parts.append(f"--spoiler {spoiler_path}")
        repro_cmd = " ".join(cmd_parts)
        info = {
            "tape_path": str(self.path),
            "step_index": int(step_index),
            "entry_boundary": int(entry_boundary),
            "entry_frame": int(self.boundaries[entry_boundary]["end_frame"]),
            "state_path": str(state_path),
            "room_id": int(step_rec.get("room_id", 0)),
            "room_hex": f"0x{int(step_rec.get('room_id', 0)):04X}",
            "room_name": str(step_rec.get("room_name", "")),
            "from_node": step_rec.get("from_node"),
            "to_node": step_rec.get("to_node"),
            "action_kind": str(step_rec.get("action_kind", "")),
            "detail": str(step_rec.get("detail", "")),
            "command": repro_cmd,
        }
        meta_path = out_dir / f"{self.path.stem}_step{step_index}_repro.json"
        meta_path.write_text(json.dumps(info, indent=2) + "\n", encoding="utf-8")
        info["repro_json"] = str(meta_path)
        return info
