"""What a run really did, kept outside the state that a rewind throws away.

Automatic backtracking truncates the tape, the step log and the world graph together, so
anything derived from them describes only the branch that survived. Three things must
outlive a rewind, and this module owns them:

- :class:`EffortMemory`: which searches already failed, so a new branch does not pay again.
- :class:`RunLedger`: true wall time, every attempt, and the entry state of every failure.
- segment provenance (:func:`new_segment`), stored inside the tape so copying or renaming
  the file keeps it: which code, options and process produced each stretch of a run.

``python -m super_metroid.maprando.bench --report TAPE_OR_DIR ...`` prints the table.
``python -m super_metroid.maprando.gym cases DIR ...`` replays the failures.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import time
from typing import Any
import zlib

import numpy as np

from super_metroid.maprando.live import FPS_NOMINAL
from super_metroid.paths import GAME_DIR, REPO_DIR

#: Budget for an edge whose search already failed: enough for the no-search controller and
#: the bank, whose outcome can change with enemy positions, but not for another search.
KNOWN_FAILURE_SECONDS = 12.0
#: First search of a problem. 97.5% of 11,193 successful steps finish inside this, while
#: failures ran to the full cap and took 73% of the wall time (2026-12-26).
FIRST_SEARCH_SECONDS = 15.0
#: Each further try at the same problem gets this many times the budget it last failed at.
SEARCH_GROWTH = 4.0
#: Each escalation doubles the step cap. Four take 120 s to 32 min.
MAX_EFFORT_LEVEL = 4

_CODE_DIRS = ("maprando", "combat", "rooms", "routes")


# ---------------------------------------------------------------------------
# Effort memory
# ---------------------------------------------------------------------------


@dataclass
class EffortMemory:
    """Largest budget each search has failed at, keyed by the physical problem.

    The key is the goal, the entry cell and what Samus has: another door or ledge, a new
    item, a tank more or the first Power Bomb makes it a new problem. Planner bookkeeping
    (which goal wanted the edge, which checkpoint we came from) is left out on purpose.

    Budgets deepen per problem: 15 s, 60 s, then the full step cap. An edge that ran out of
    time short of the full cap is ``unsettled``: the planner may route around it, but it is
    no evidence of a dead end, so it is reopened before any branch is given up.
    """

    level: int = 0
    failed_at: dict[tuple[Any, ...], float] = field(default_factory=dict)
    unsettled: set[tuple[int, int, int]] = field(default_factory=set)
    #: Whether the current step failed that way.
    last_unsettled: bool = False

    @staticmethod
    def key(state: Any, goal_kind: str, target_px: tuple[int, int]) -> tuple[Any, ...]:
        return (
            int(state.room_id), str(goal_kind), int(target_px[0]) // 16, int(target_px[1]) // 16,
            int(state.samus_x) // 16, int(state.samus_y) // 16,
            int(state.equipped_items), int(state.equipped_beams), int(state.health) // 100,
            int(state.missiles) > 0, int(state.super_missiles) > 0, int(state.power_bombs) > 0,
        )

    def budget(self, key: tuple[Any, ...], base_seconds: float, *, deepen: bool = True) -> float:
        """Seconds to allow now. Zero means no cap, as in ``--step-seconds 0``."""
        if base_seconds <= 0.0:
            return base_seconds
        want = base_seconds * 2.0 ** self.level
        spent = self.failed_at.get(key, 0.0)
        if spent >= 0.9 * want:
            return min(want, KNOWN_FAILURE_SECONDS)
        return min(want, max(FIRST_SEARCH_SECONDS, SEARCH_GROWTH * spent)) if deepen else want

    def note_failure(
        self, key: tuple[Any, ...], budget_seconds: float, *,
        base_seconds: float = 0.0, edge: tuple[int, int, int] | None = None, timed_out: bool = False,
    ) -> None:
        spent = self.failed_at[key] = max(self.failed_at.get(key, 0.0), float(budget_seconds))
        self.last_unsettled = edge is not None and timed_out and spent < 0.9 * base_seconds * 2.0 ** self.level
        if self.last_unsettled:
            self.unsettled.add(edge)
        else:
            self.unsettled.discard(edge)

    def reopen(self, failed_attempts: dict[tuple[int, int, int], int], *, keep: set[tuple[int, int, int]]) -> dict[tuple[int, int, int], int]:
        """Remove the unsettled edges from the planner's failures; returns what was removed."""
        # A timeout is also charged to its target node, as (room, to, to).
        keys = {k for r, u, v in self.unsettled for k in ((r, u, v), (r, v, v))} - keep
        return {k: failed_attempts.pop(k) for k in keys if k in failed_attempts}


# ---------------------------------------------------------------------------
# Provenance
# ---------------------------------------------------------------------------


def code_version() -> dict[str, Any]:
    """Git revision plus a digest of the solver source, which also catches uncommitted edits."""
    h = sha256()
    for name in _CODE_DIRS:
        for path in sorted((GAME_DIR / name).rglob("*.py")):
            h.update(str(path.relative_to(GAME_DIR)).encode())
            h.update(path.read_bytes())
    try:
        rev = subprocess.run(
            ["git", "-C", str(REPO_DIR), "rev-parse", "--short", "HEAD"],
            capture_output=True, text=True, timeout=5.0, check=True,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        rev = None
    return {"rev": rev, "source_sha": h.hexdigest()[:16]}


def new_segment(*, start_frame: int, start_step: int, options: dict[str, Any]) -> dict[str, Any]:
    """Provenance of one process's contribution to a tape."""
    return {
        "started_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "code": code_version(), "options": options,
        "start_frame": int(start_frame), "start_step": int(start_step),
        "wall_s": 0.0, "attempts": 0, "failures": 0, "backtracks": 0, "effort_level": 0,
    }


def is_single_shot(segments: Sequence[dict[str, Any]] | None) -> bool | None:
    """True if one process played the whole tape from power-on; None if the tape does not say."""
    if not segments or any("code" not in s for s in segments):
        return None
    return len(segments) == 1 and segments[0]["start_frame"] == 0


# ---------------------------------------------------------------------------
# Run ledger
# ---------------------------------------------------------------------------


class RunLedger:
    """Counts what one process spent, and writes attempts and failure cases beside the tape."""

    def __init__(self, tape_path: Path | None, segment: dict[str, Any]) -> None:
        self.segment = segment
        self._t0 = time.monotonic()
        self._path = tape_path.with_suffix(".ledger.jsonl") if tape_path is not None else None
        self._cases = tape_path.with_suffix(".cases") if tape_path is not None else None
        self._case_budget: dict[tuple[Any, ...], float] = {}
        self._write({"event": "segment", **segment})

    def _write(self, row: dict[str, Any]) -> None:
        if self._path is None:
            return
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with self._path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"t": round(time.monotonic() - self._t0, 2), **row}) + "\n")

    @property
    def wall_s(self) -> float:
        return time.monotonic() - self._t0

    def touch(self) -> dict[str, Any]:
        """Refresh and return the segment, for storing in the tape."""
        self.segment["wall_s"] = round(self.wall_s, 1)
        return self.segment

    def attempt(self, *, ok: bool, wall_s: float, **row: Any) -> None:
        self.segment["attempts"] += 1
        self.segment["failures"] += 0 if ok else 1
        self._write({"event": "attempt", "ok": ok, "wall_s": round(wall_s, 3), **row})

    def backtrack(self, event: dict[str, Any]) -> None:
        self.segment["backtracks"] += 1
        self._write({"event": "backtrack", **event})

    def escalate(self, level: int, reason: str) -> None:
        self.segment["effort_level"] = int(level)
        self._write({"event": "escalate", "level": int(level), "reason": reason})

    def end(self, reason: str) -> None:
        self.touch()
        self._write({"event": "end", "reason": reason, "wall_s": round(self.wall_s, 1)})

    def save_case(self, key: tuple[Any, ...], state: bytes, meta: dict[str, Any]) -> None:
        """Keep one entry state per failed problem, from the attempt with the largest budget."""
        if self._cases is None or meta["budget_s"] <= self._case_budget.get(key, 0.0):
            return
        self._case_budget[key] = meta["budget_s"]
        path = self._cases / f"{meta['room_id']:04X}_{sha256(repr(key).encode()).hexdigest()[:12]}.npz"
        self._cases.mkdir(parents=True, exist_ok=True)
        np.savez(path, state=np.frombuffer(zlib.compress(state, 6), dtype=np.uint8), meta=json.dumps(meta))


@dataclass(frozen=True)
class FailureCase:
    path: Path
    state: bytes
    meta: dict[str, Any]


def load_cases(paths: Iterable[Path]) -> list[FailureCase]:
    """Read failure cases from files or, recursively, from directories."""
    files: set[Path] = set()
    for p in paths:
        files.update(p.glob("**/*.cases/*.npz") if p.is_dir() and p.suffix != ".cases" else
                     p.glob("*.npz") if p.is_dir() else [p])
    out = []
    for f in sorted(files):
        with np.load(f, allow_pickle=False) as npz:
            out.append(FailureCase(f, zlib.decompress(npz["state"].tobytes()), json.loads(npz["meta"].item())))
    return out


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------


def summarize_tape(path: Path) -> dict[str, Any]:
    """Read one tape's provenance and true cost."""
    with np.load(path, allow_pickle=False) as npz:
        meta = json.loads(npz["metadata"].item())
        frames = int(npz["actions"].shape[0])
    ck = meta["checkpoint"]
    segs = meta.get("segments")
    known = is_single_shot(segs) is not None
    steps = ck.get("steps", [])
    rows = _rows(path.with_suffix(".ledger.jsonl"))
    ends = [r["reason"] for r in rows if r["event"] == "end"]
    wall = None
    if known:
        # A killed run never stored its last search; the ledger's last line is closer.
        last = max(segs[-1]["wall_s"], rows[-1]["t"] if rows else 0.0)
        wall = sum(s["wall_s"] for s in segs[:-1]) + last
    return {
        "tape": str(path), "stop": ends[-1] if ends else "?", "frames": frames,
        "gameplay_min": frames / FPS_NOMINAL / 60.0,
        "wall_min": wall / 60.0 if wall is not None else None,
        "realtime": frames / FPS_NOMINAL / wall if wall else None,
        "rooms": len(ck["world"]["visited_rooms"]), "items": len(ck.get("items", ())), "bosses": len(ck.get("bosses", ())),
        "kept_steps": len(steps),
        "attempts": sum(s["attempts"] for s in segs) if known else None,
        "backtracks": sum(s["backtracks"] for s in segs) if known else None,
        "segments": len(segs) if known else None,
        "code_versions": len({s["code"]["source_sha"] for s in segs}) if known else None,
        "single_shot": is_single_shot(segs),
        "holdout": bool(known and all(s["options"].get("holdout") for s in segs)),
        "seen_rows": sum(s["options"].get("seen_rows", 0) for s in segs) if known else None,
    }


def _rows(ledger: Path) -> list[dict[str, Any]]:
    if not ledger.is_file():
        return []
    return [json.loads(ln) for ln in ledger.read_text(encoding="utf-8").splitlines() if ln.strip()]


def find_tapes(paths: Iterable[Path]) -> list[Path]:
    """Tapes as given, and every ``run*.npz`` under a directory."""
    return [t for p in paths for t in (sorted(p.glob("**/run*.npz")) if p.is_dir() else [p])]


def format_report(tapes: Sequence[Path], *, top: int = 15) -> str:
    def f(value: float | int | None, spec: str) -> str:
        return format(value, spec) if value is not None else "?"

    lines = [f"{'tape':44} {'stop':20} {'wall':>6} {'RT':>6} {'kept/tried':>11} {'bt':>3} {'rooms':>5} {'items':>5} "
             f"{'boss':>4} {'seg':>3} {'code':>4}  shot"]
    burn: Counter[tuple[str, str]] = Counter()
    tries: Counter[tuple[str, str]] = Counter()
    for path in tapes:
        s = summarize_tape(path)
        shot = {True: "single", False: "RESUMED", None: "unknown"}[s["single_shot"]] + (
            "" if not s["holdout"] else " seen-before" if s["seen_rows"] else " blind"
        )
        lines.append(
            f"{'/'.join(path.parts[-2:])[-44:]:44} {s['stop'][:20]:20} {f(s['wall_min'], '5.1f'):>5}m {f(s['realtime'], '5.2f'):>5}x "
            f"{s['kept_steps']:>5}/{f(s['attempts'], 'd'):<5} {f(s['backtracks'], 'd'):>3} {s['rooms']:5} {s['items']:5} "
            f"{s['bosses']:4} {f(s['segments'], 'd'):>3} {f(s['code_versions'], 'd'):>4}  {shot}"
        )
        for r in _rows(path.with_suffix(".ledger.jsonl")):
            if r["event"] == "attempt" and not r["ok"]:
                k = (r["room"], f"n{r['from_node']}->n{r['to_node']} {r['detail'][:24]}")
                burn[k] += r["wall_s"]
                tries[k] += 1
    if burn:
        lines.append(f"\nFailed attempts by wall time ({sum(burn.values()) / 60:.0f} min in all, rewound ones included):")
        lines += [f"  {sec:7.0f}s {tries[k]:3}x  {k[0]} {k[1]}" for k, sec in burn.most_common(top)]
    return "\n".join(lines)
