"""Multi-seed blind Map Rando benchmark & incremental progress tracker CLI.

Runs each seed in an isolated subprocess (required because ``fastcore`` loads
one ROM per process), aggregates discovery/item/boss/failure metrics, compares
against saved baselines, and optionally performs strictly post-run offline
spoiler diagnostics (NEVER passed to the blind solver).

Usage::

    python -m super_metroid.maprando.bench --seeds 1,2,3,4,5 --steps 10 --parallel 2
    python -m super_metroid.maprando.bench --seeds 1-5 --steps 20 --out run1.json --spoiler-eval
    python -m super_metroid.maprando.bench --seeds 1-5 --steps 20 --compare run1.json --out run2.json
"""

from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
from typing import Any, Mapping, Sequence

from super_metroid.maprando.ledger import find_tapes, format_report
from super_metroid.maprando.live import (
    FPS_NOMINAL,
    classify_failure,
    summarize_execution_costs,
)
from super_metroid.maprando.logic import normalize_preset_name, preset_slug
from super_metroid.maprando.world import node_key
from super_metroid.paths import RECORDINGS_DIR, REPO_DIR

DEFAULT_MANIFEST_PATH = REPO_DIR / "roms" / "maprando" / "manifest.json"
DEFAULT_MEDIUM_MANIFEST_PATH = REPO_DIR / "roms" / "maprando_medium" / "manifest.json"
DEFAULT_HARD_MANIFEST_PATH = REPO_DIR / "roms" / "maprando_hard" / "manifest.json"
DEFAULT_INSANE_PLUS_MANIFEST_PATH = REPO_DIR / "roms" / "maprando_insane_plus" / "manifest.json"
DEFAULT_BENCH_DIR = RECORDINGS_DIR / "maprando_bench"
VALID_SEED_SETS: tuple[str, ...] = (
    "dev",
    "regression",
    "discovery",
    "holdout",
    "dev_hard",
    "holdout_hard",
    "dev_insane_plus",
    "holdout_insane_plus",
)


def default_manifest_for_preset(preset: str = "Basic") -> Path:
    """Return the default manifest path for any v123b preset (``Basic`` .. ``Insane+``)."""
    canonical = normalize_preset_name(preset)
    if canonical == "Basic":
        return DEFAULT_MANIFEST_PATH
    if canonical == "Hard":
        return DEFAULT_HARD_MANIFEST_PATH
    if canonical == "Medium":
        return DEFAULT_MEDIUM_MANIFEST_PATH
    if canonical == "Insane+":
        return DEFAULT_INSANE_PLUS_MANIFEST_PATH
    return REPO_DIR / "roms" / f"maprando_{preset_slug(canonical)}" / "manifest.json"


@dataclass(frozen=True)
class SeedTarget:
    """One Map Rando seed to benchmark in an isolated subprocess."""

    seed_id: str
    rom_path: Path
    idx: int | None = None
    state_path: Path | None = None
    spoiler_path: Path | None = None
    seed_hash: str = ""


@dataclass
class SeedBenchResult:
    """Structured benchmark metrics for one seed run."""

    seed_id: str
    idx: int | None
    rom_path: str
    state_path: str | None
    status: str  # "ok" | "timeout" | "error"
    steps_requested: int
    steps_executed: int
    steps_succeeded: int
    steps_failed: int
    pass_rate: float
    rooms_visited_count: int
    rooms_visited: list[str]
    rooms_visited_int: list[int]
    doors_discovered: int
    items_collected: list[str]
    items_collected_detail: list[dict[str, Any]]
    bosses_defeated: list[str]
    total_frames: int
    wall_s: float
    top_failure_reasons: list[tuple[str, int]]
    blocked_by_item_hist: dict[str, int]
    failed_edges_count: int
    stopped_reason: str
    final_room_hex: str = ""
    final_room_name: str = ""
    error: str = ""
    spoiler_eval: dict[str, Any] | None = None
    outcome_class: str = "other"  # "completed_horizon" | "victory" | "budget_stop" | "exhausted_frontier" | "hard_timeout" | "error" | "other"
    steps_interrupted: int = 0
    completed_horizon: bool = False
    victory: bool = False
    missing_report: bool = False
    partial_progress_recovered: bool = False
    failure_reasons_counts: dict[str, int] = field(default_factory=dict)
    traversed_exits: int = 0
    unique_locations: int = 0
    longest_no_progress_streak: int = 0
    live_mode: bool = False
    live_compliant: bool = False
    controller_wall_s: float = 0.0
    search_wall_s: float = 0.0
    simulated_frames: int = 0
    state_restores: int = 0
    committed_frames: int = 0
    realtime_ratio: float = 0.0
    max_frame_stall_ms: float = 0.0
    recovery_attempts: int = 0
    recovery_succeeded: int = 0
    unrecoverable_failures: int = 0
    has_execution_metrics: bool = False
    step_failures: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["top_failure_reasons"] = [
            {"reason": reason, "count": count} for reason, count in self.top_failure_reasons
        ]
        return data


def classify_seed_outcome(seed: SeedBenchResult | Mapping[str, Any]) -> str:
    """Classify gameplay/process outcome for a ``SeedBenchResult`` or legacy seed dict."""
    if isinstance(seed, Mapping):
        status = str(seed.get("status", ""))
        stopped_reason = str(seed.get("stopped_reason", ""))
        steps_executed = int(seed.get("steps_executed", 0))
        steps_requested = int(seed.get("steps_requested", 0))
    else:
        status = str(seed.status)
        stopped_reason = str(seed.stopped_reason)
        steps_executed = int(seed.steps_executed)
        steps_requested = int(seed.steps_requested)

    if status == "timeout":
        return "hard_timeout"
    if status == "error":
        return "error"
    if stopped_reason in ("credits", "victory", "escape_complete"):
        return "victory"
    if stopped_reason == "max_steps_reached" and steps_executed >= steps_requested:
        return "completed_horizon"
    if stopped_reason == "time_budget_reached":
        return "budget_stop"
    if stopped_reason == "no_reachable_goals":
        return "exhausted_frontier"
    return "other"


@dataclass
class BenchmarkReport:
    """Aggregate multi-seed benchmark snapshot."""

    timestamp_utc: str
    config: dict[str, Any]
    seeds: list[SeedBenchResult] = field(default_factory=list)
    totals: dict[str, Any] = field(default_factory=dict)
    seed_set: str | None = None

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "version": 1,
            "timestamp_utc": self.timestamp_utc,
            "config": dict(self.config),
            "totals": dict(self.totals),
            "seeds": [s.to_dict() for s in self.seeds],
        }
        resolved_set = self.seed_set or self.config.get("seed_set")
        if resolved_set is not None:
            out["seed_set"] = str(resolved_set)
        return out


# ---------------------------------------------------------------------------
# Seed discovery & CLI parsing helpers
# ---------------------------------------------------------------------------


def parse_seed_spec(spec: str) -> list[int]:
    """Parse comma-separated indices and inclusive ranges (e.g. ``'1,2,4-5'``)."""
    indices: list[int] = []
    for raw_part in spec.split(","):
        part = raw_part.strip()
        if not part:
            continue
        if "-" in part:
            lo_s, hi_s = part.split("-", 1)
            lo, hi = int(lo_s.strip()), int(hi_s.strip())
            if lo > hi:
                raise ValueError(f"invalid seed range: {part!r}")
            indices.extend(range(lo, hi + 1))
        else:
            indices.append(int(part))
    # Preserve order while deduplicating.
    return list(dict.fromkeys(indices))


def _resolve_repo_path(raw: str | Path, *, base_dir: Path | None = None) -> Path:
    path = Path(raw)
    if path.is_absolute():
        return path
    if base_dir is not None and (base_dir / path).exists():
        return (base_dir / path).resolve()
    return (REPO_DIR / path).resolve()


def _detect_state_path(
    rom_path: Path,
    *,
    explicit_state: Path | None,
    no_state: bool,
) -> Path | None:
    if no_state:
        return None
    if explicit_state is not None:
        if explicit_state.is_file():
            return explicit_state.resolve()
        candidate = rom_path.parent / explicit_state.name
        if candidate.is_file():
            return candidate.resolve()
        return explicit_state.resolve()
    default_state = rom_path.parent / "boot_landing.state"
    return default_state.resolve() if default_state.is_file() else None


def discover_seeds(
    *,
    manifest_path: Path = DEFAULT_MANIFEST_PATH,
    seed_spec: str | None = None,
    roms: Sequence[Path] = (),
    explicit_state: Path | None = None,
    no_state: bool = False,
) -> list[SeedTarget]:
    """Discover Map Rando ROMs from ``--rom`` arguments or ``manifest.json``."""
    targets: list[SeedTarget] = []
    if roms:
        for i, raw_rom in enumerate(roms, start=1):
            rom_path = _resolve_repo_path(raw_rom)
            seed_id = rom_path.parent.name if rom_path.parent.name.startswith("seed_") else rom_path.stem
            if any(t.seed_id == seed_id for t in targets):
                seed_id = f"{seed_id}_{i}"
            spoiler = rom_path.parent / "spoiler.json"
            targets.append(
                SeedTarget(
                    seed_id=seed_id,
                    idx=i,
                    rom_path=rom_path,
                    state_path=_detect_state_path(
                        rom_path,
                        explicit_state=explicit_state,
                        no_state=no_state,
                    ),
                    spoiler_path=spoiler.resolve() if spoiler.is_file() else None,
                )
            )
        return targets

    if not manifest_path.is_file():
        raise FileNotFoundError(
            f"Map Rando manifest not found at {manifest_path}; pass --rom or --manifest."
        )

    entries = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(entries, list):
        raise ValueError(f"Expected JSON list in {manifest_path}")

    wanted: set[int] | None = set(parse_seed_spec(seed_spec)) if seed_spec else None
    ordered_wanted = parse_seed_spec(seed_spec) if seed_spec else []
    by_idx: dict[int, SeedTarget] = {}

    for entry in entries:
        idx = int(entry["idx"])
        if wanted is not None and idx not in wanted:
            continue
        rom_path = _resolve_repo_path(entry["rom_path"], base_dir=manifest_path.parent)
        spoiler = rom_path.parent / "spoiler.json"
        by_idx[idx] = SeedTarget(
            seed_id=f"seed_{idx}",
            idx=idx,
            rom_path=rom_path,
            state_path=_detect_state_path(
                rom_path,
                explicit_state=explicit_state,
                no_state=no_state,
            ),
            spoiler_path=spoiler.resolve() if spoiler.is_file() else None,
            seed_hash=str(entry.get("seed_hash", "")),
        )

    if ordered_wanted:
        for idx in ordered_wanted:
            if idx in by_idx:
                targets.append(by_idx[idx])
        missing = [idx for idx in ordered_wanted if idx not in by_idx]
        if missing:
            raise ValueError(f"Seed indices not found in {manifest_path}: {missing}")
    else:
        for idx in sorted(by_idx):
            targets.append(by_idx[idx])
    return targets


def partition_jobs(total_jobs: int, parallel: int) -> int:
    """Partition beam-search ``--jobs`` cleanly across ``--parallel`` seed workers."""
    workers = max(1, int(parallel))
    if total_jobs <= 0:
        cpu = os.cpu_count() or 1
        return max(1, cpu // workers)
    return max(1, int(total_jobs) // workers)


def resolve_bench_out_path(out_arg: Path | str, *, bench_dir: Path = DEFAULT_BENCH_DIR) -> Path:
    """Resolve ``--out`` path (bare filenames default under ``recordings/maprando_bench/``)."""
    path = Path(out_arg)
    if path.is_absolute() or path.parent != Path("."):
        return path
    return bench_dir / path


def resolve_compare_path(compare_arg: Path | str, *, bench_dir: Path = DEFAULT_BENCH_DIR) -> Path:
    """Resolve ``--compare`` baseline JSON path."""
    path = Path(compare_arg)
    if path.is_file():
        return path
    candidate = bench_dir / path
    if candidate.is_file():
        return candidate
    return path


# ---------------------------------------------------------------------------
# Subprocess runner (strictly isolated per ROM; zero spoiler access)
# ---------------------------------------------------------------------------


def _parse_json_stdout(stdout: str) -> dict[str, Any]:
    text = stdout.strip()
    if not text:
        raise ValueError("empty stdout from maprando subprocess")
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass
    brace = text.find("{")
    if brace >= 0:
        parsed = json.loads(text[brace:])
        if isinstance(parsed, dict):
            return parsed
    raise ValueError("could not parse JSON report from maprando subprocess stdout")


def _is_interrupted_step(step: Mapping[str, Any]) -> bool:
    if step.get("interrupted"):
        return True
    detail = str(step.get("detail") or "")
    return detail in ("interrupted", "deadline_reached")


def _compute_step_metrics(
    steps: Sequence[Mapping[str, Any]],
    items_detail: Sequence[Any],
    bosses_defeated: Sequence[str],
) -> tuple[int, int, int]:
    """Compute ``(traversed_exits, unique_locations, longest_no_progress_streak)``."""
    traversed_exit_set: set[tuple[int, int]] = set()
    unique_locs: set[tuple[Any, ...]] = set()

    for it in items_detail:
        if isinstance(it, Mapping):
            if "room_id" in it and "node_id" in it:
                unique_locs.add((int(it["room_id"]), int(it["node_id"])))
            elif "room_name" in it and "node_id" in it:
                unique_locs.add((str(it["room_name"]), int(it["node_id"])))

    seen_rooms: set[int] = set()
    if steps and steps[0].get("room_id") is not None:
        seen_rooms.add(int(steps[0]["room_id"]))
    seen_links: set[frozenset[tuple[int, int]]] = set()
    seen_directed_exits: set[tuple[int, int]] = set()
    seen_items: set[tuple[int, int]] = set()
    seen_bosses: set[str] = set()
    boss_step_seen = False

    streak = 0
    longest_streak = 0

    for s in steps:
        made_progress = False
        if s.get("success"):
            room_id_raw = s.get("room_id")
            src_room = int(room_id_raw) if room_id_raw is not None else -1
            if src_room >= 0 and src_room not in seen_rooms:
                seen_rooms.add(src_room)
                made_progress = True

            dst_room_raw = s.get("dst_room_id")
            if dst_room_raw is not None or s.get("action_kind") == "cross_door":
                exit_node_raw = s.get("observed_exit_node")
                if exit_node_raw is None:
                    exit_node_raw = s.get("to_node")
                if exit_node_raw is None:
                    exit_node_raw = s.get("from_node")
                if src_room >= 0 and exit_node_raw is not None:
                    exit_key = (src_room, int(exit_node_raw))
                    traversed_exit_set.add(exit_key)
                    if dst_room_raw is not None:
                        dst_room = int(dst_room_raw)
                        if dst_room not in seen_rooms:
                            seen_rooms.add(dst_room)
                            made_progress = True
                        dst_node_raw = s.get("dst_node")
                        if dst_node_raw is not None:
                            undirected = frozenset((exit_key, (dst_room, int(dst_node_raw))))
                            if undirected not in seen_links:
                                seen_links.add(undirected)
                                made_progress = True
                        elif exit_key not in seen_directed_exits:
                            made_progress = True
                    elif exit_key not in seen_directed_exits:
                        made_progress = True
                    seen_directed_exits.add(exit_key)

            if s.get("action_kind") == "intra_item" or s.get("item_collected"):
                to_node_raw = s.get("to_node")
                if src_room >= 0 and to_node_raw is not None:
                    loc = (src_room, int(to_node_raw))
                    unique_locs.add(loc)
                    if loc not in seen_items:
                        seen_items.add(loc)
                        made_progress = True

            if s.get("action_kind") == "boss":
                boss_step_seen = True
                to_node_raw = s.get("to_node")
                if src_room >= 0:
                    unique_locs.add((src_room, int(to_node_raw) if to_node_raw is not None else -1))
                bkey = str(s.get("detail") or f"boss_{src_room}")
                if bkey not in seen_bosses:
                    seen_bosses.add(bkey)
                    made_progress = True

        if made_progress:
            streak = 0
        else:
            streak += 1
            if streak > longest_streak:
                longest_streak = streak

    if not boss_step_seen:
        for boss_name in bosses_defeated:
            unique_locs.add(("boss", str(boss_name)))

    return len(traversed_exit_set), len(unique_locs), longest_streak


def _empty_seed_result(
    target: SeedTarget,
    *,
    status: str,
    steps_requested: int,
    wall_s: float,
    stopped_reason: str,
    error: str,
    missing_report: bool = True,
    partial_progress_recovered: bool = False,
) -> SeedBenchResult:
    outcome_class = classify_seed_outcome(
        {
            "status": status,
            "stopped_reason": stopped_reason,
            "steps_executed": 0,
            "steps_requested": steps_requested,
        }
    )
    return SeedBenchResult(
        seed_id=target.seed_id,
        idx=target.idx,
        rom_path=str(target.rom_path),
        state_path=str(target.state_path) if target.state_path is not None else None,
        status=status,
        steps_requested=steps_requested,
        steps_executed=0,
        steps_succeeded=0,
        steps_failed=0,
        pass_rate=0.0,
        rooms_visited_count=0,
        rooms_visited=[],
        rooms_visited_int=[],
        doors_discovered=0,
        items_collected=[],
        items_collected_detail=[],
        bosses_defeated=[],
        total_frames=0,
        wall_s=round(wall_s, 2),
        top_failure_reasons=[],
        blocked_by_item_hist={},
        failed_edges_count=0,
        stopped_reason=stopped_reason,
        error=error,
        outcome_class=outcome_class,
        steps_interrupted=0,
        completed_horizon=False,
        victory=False,
        missing_report=missing_report,
        partial_progress_recovered=partial_progress_recovered,
        failure_reasons_counts={},
        traversed_exits=0,
        unique_locations=0,
        longest_no_progress_streak=0,
    )


def _build_seed_result_from_report(
    target: SeedTarget,
    payload: Mapping[str, Any],
    *,
    steps_requested: int,
    wall_s: float,
    status: str = "ok",
    stopped_reason_override: str | None = None,
    error: str = "",
    partial_progress_recovered: bool = False,
    missing_report: bool = False,
) -> SeedBenchResult:
    steps = list(payload.get("steps", ()))
    steps_executed = int(payload.get("steps_executed", len(steps)))
    steps_succeeded = sum(1 for s in steps if s.get("success"))
    interrupted_in_steps = sum(1 for s in steps if not s.get("success") and _is_interrupted_step(s))
    steps_failed = sum(1 for s in steps if not s.get("success") and not _is_interrupted_step(s))
    steps_interrupted = int(payload.get("steps_interrupted", interrupted_in_steps))
    if partial_progress_recovered and payload.get("active_goal") and steps_interrupted == 0:
        steps_interrupted = 1
    pass_rate = (steps_succeeded / steps_executed) if steps_executed > 0 else 0.0

    fail_counter: Counter[str] = Counter()
    step_failures: list[dict[str, Any]] = []
    for s in steps:
        if not s.get("success") and not _is_interrupted_step(s):
            detail = str(s.get("detail") or "unknown")
            fail_counter[detail] += 1
            step_failures.append(_extract_step_failure_record(s))
    failure_reasons_counts = {
        reason: int(cnt) for reason, cnt in sorted(fail_counter.items(), key=lambda kv: (-kv[1], kv[0]))
    }
    top_failures = fail_counter.most_common(3)

    live_mode = bool(payload.get("live_mode", False))
    exec_summary_raw = payload.get("execution_summary")
    step_has_exec = any(
        isinstance(s, Mapping)
        and any(
            k in s
            for k in (
                "controller_wall_s",
                "search_wall_s",
                "state_restores",
                "recovery_attempts",
                "max_frame_stall_ms",
            )
        )
        for s in steps
    )
    has_exec_metrics = bool(isinstance(exec_summary_raw, Mapping) and exec_summary_raw) or step_has_exec or live_mode
    exec_summary: dict[str, Any] = {}
    if isinstance(exec_summary_raw, Mapping) and exec_summary_raw:
        exec_summary = dict(exec_summary_raw)
    elif has_exec_metrics:
        exec_summary = summarize_execution_costs(steps, live_mode=live_mode)

    items_detail = list(payload.get("items_collected", ()))
    items_names = [
        str(it.get("item") or "unknown") if isinstance(it, Mapping) else str(it)
        for it in items_detail
    ]
    bosses_defeated = [str(b) for b in payload.get("bosses_defeated", ())]
    rooms_hex = [str(r) for r in payload.get("rooms_visited", ())]
    rooms_int = [int(r) for r in payload.get("rooms_visited_int", ())]
    if not rooms_int and rooms_hex:
        rooms_int = [int(r, 16) for r in rooms_hex]
    elif not rooms_hex and rooms_int:
        rooms_hex = [f"0x{r:04X}" for r in rooms_int]

    frontier = payload.get("frontier") or {}
    blocked_hist_raw = frontier.get("blocked_by_item_hist") or {}
    blocked_hist = {str(k): int(v) for k, v in blocked_hist_raw.items()}
    failed_edges_count = int(
        frontier.get("failed_edges_count", len(frontier.get("failed_attempts") or {}))
    )

    traversed_exits, unique_locations, longest_no_progress_streak = _compute_step_metrics(
        steps, items_detail, bosses_defeated
    )
    if not steps and "traversed_exits" in payload:
        traversed_exits = int(payload.get("traversed_exits", 0))

    stopped_reason = (
        stopped_reason_override
        if stopped_reason_override is not None
        else str(payload.get("stopped_reason", "unknown"))
    )
    outcome_class = classify_seed_outcome(
        {
            "status": status,
            "stopped_reason": stopped_reason,
            "steps_executed": steps_executed,
            "steps_requested": steps_requested,
        }
    )
    victory = outcome_class == "victory"
    completed_horizon = outcome_class in ("completed_horizon", "victory")

    return SeedBenchResult(
        seed_id=target.seed_id,
        idx=target.idx,
        rom_path=str(target.rom_path),
        state_path=str(target.state_path) if target.state_path is not None else None,
        status=status,
        steps_requested=steps_requested,
        steps_executed=steps_executed,
        steps_succeeded=steps_succeeded,
        steps_failed=steps_failed,
        pass_rate=round(pass_rate, 4),
        rooms_visited_count=len(rooms_int) if rooms_int else len(rooms_hex),
        rooms_visited=rooms_hex,
        rooms_visited_int=rooms_int,
        doors_discovered=int(payload.get("doors_discovered", 0)),
        items_collected=items_names,
        items_collected_detail=items_detail,
        bosses_defeated=bosses_defeated,
        total_frames=int(payload.get("total_frames", 0)),
        wall_s=round(wall_s, 2),
        top_failure_reasons=top_failures,
        blocked_by_item_hist=blocked_hist,
        failed_edges_count=failed_edges_count,
        stopped_reason=stopped_reason,
        final_room_hex=str(payload.get("final_room_hex", "")),
        final_room_name=str(payload.get("final_room_name", "")),
        error=error,
        outcome_class=outcome_class,
        steps_interrupted=steps_interrupted,
        completed_horizon=completed_horizon,
        victory=victory,
        missing_report=missing_report,
        partial_progress_recovered=partial_progress_recovered,
        failure_reasons_counts=failure_reasons_counts,
        traversed_exits=traversed_exits,
        unique_locations=unique_locations,
        longest_no_progress_streak=longest_no_progress_streak,
        live_mode=live_mode,
        live_compliant=bool(exec_summary.get("live_compliant", False)),
        controller_wall_s=round(float(exec_summary.get("controller_wall_s", 0.0) or 0.0), 4),
        search_wall_s=round(float(exec_summary.get("search_wall_s", 0.0) or 0.0), 4),
        simulated_frames=int(exec_summary.get("simulated_frames", 0) or 0),
        state_restores=int(exec_summary.get("state_restores", 0) or 0),
        committed_frames=int(exec_summary.get("committed_frames", 0) or 0),
        realtime_ratio=round(float(exec_summary.get("realtime_ratio", 0.0) or 0.0), 4),
        max_frame_stall_ms=round(float(exec_summary.get("max_frame_stall_ms", 0.0) or 0.0), 3),
        recovery_attempts=int(exec_summary.get("recovery_attempts", 0) or 0),
        recovery_succeeded=int(exec_summary.get("recovery_succeeded", 0) or 0),
        unrecoverable_failures=int(exec_summary.get("unrecoverable_failures", 0) or 0),
        has_execution_metrics=has_exec_metrics,
        step_failures=step_failures,
    )


def _terminate_process_group(proc: subprocess.Popen[str], *, grace_s: float = 2.0) -> tuple[str, str]:
    """Terminate an entire subprocess session group (SIGTERM -> grace -> SIGKILL) and reap cleanly."""
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError, OSError):
        pass
    try:
        out, err = proc.communicate(timeout=grace_s)
        return out or "", err or ""
    except subprocess.TimeoutExpired:
        pass
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError):
        pass
    try:
        out, err = proc.communicate(timeout=5.0)
        return out or "", err or ""
    except subprocess.TimeoutExpired:
        proc.kill()
        try:
            out, err = proc.communicate(timeout=2.0)
            return out or "", err or ""
        except subprocess.TimeoutExpired:
            return "", ""


def _read_progress_file(progress_path: Path) -> dict[str, Any] | None:
    """Read and validate an atomic per-seed progress JSON snapshot if present."""
    if not progress_path.is_file():
        return None
    try:
        parsed = json.loads(progress_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, ValueError):
        return None
    return parsed if isinstance(parsed, dict) else None


def _resolve_spoiler_override(
    target: SeedTarget,
    spoiler_dir: Path | None,
) -> Path | None:
    """Resolve an optional ``--spoiler-dir`` path for ``target``."""
    if spoiler_dir is None:
        return None
    if spoiler_dir.is_file():
        return spoiler_dir.resolve()
    candidates = [
        spoiler_dir / target.seed_id / "spoiler.json",
        spoiler_dir / f"{target.seed_id}_spoiler.json",
        spoiler_dir / f"{target.seed_id}.json",
    ]
    if target.idx is not None:
        candidates.append(spoiler_dir / f"seed_{target.idx}" / "spoiler.json")
    for cand in candidates:
        if cand.is_file():
            return cand.resolve()
    return target.spoiler_path


def run_seed_subprocess(
    target: SeedTarget,
    *,
    steps: int = 10,
    width: int = 160,
    jobs: int = 1,
    timeout: float = 180.0,
    use_reactive: bool = True,
    save_graphs_dir: Path | None = None,
    python_executable: str = sys.executable,
    live_mode: bool = False,
    spoiler_dir: Path | None = None,
    preset: str = "Basic",
) -> tuple[SeedBenchResult, dict[str, Any] | None]:
    """Execute one seed blindly in an isolated subprocess and parse its JSON report."""
    canonical_preset = normalize_preset_name(preset)
    env = os.environ.copy()
    env.setdefault("QT_QPA_PLATFORM", "offscreen")
    env.setdefault("SDL_VIDEODRIVER", "dummy")
    env.setdefault("SDL_AUDIODRIVER", "dummy")

    with tempfile.TemporaryDirectory(prefix=f"maprando_bench_{target.seed_id}_") as tmp_dir:
        progress_path = Path(tmp_dir) / "progress.json"
        cmd = [
            python_executable,
            "-m",
            "super_metroid.maprando",
            "--rom",
            str(target.rom_path),
            "--steps",
            str(steps),
            "--width",
            str(width),
            "--jobs",
            str(jobs),
            "--progress-file",
            str(progress_path),
            "--json",
        ]
        if canonical_preset != "Basic":
            cmd.extend(["--preset", canonical_preset])
        if not use_reactive:
            cmd.append("--no-reactive")
        if live_mode:
            cmd.append("--live")
        resolved_spoiler = _resolve_spoiler_override(target, spoiler_dir)
        if resolved_spoiler is not None:
            cmd.extend(["--spoiler", str(resolved_spoiler)])
        if timeout > 25.0:
            cmd.extend(["--max-seconds", f"{max(10.0, timeout - 25.0):.1f}"])
        if target.state_path is not None:
            cmd.extend(["--state", str(target.state_path)])
        if save_graphs_dir is not None:
            save_graphs_dir.mkdir(parents=True, exist_ok=True)
            cmd.extend(["--save-graph", str(save_graphs_dir / f"{target.seed_id}_graph.json")])

        t0 = time.monotonic()
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
            start_new_session=True,
        )
        try:
            stdout, stderr = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            _out, raw_err = _terminate_process_group(proc, grace_s=2.0)
            wall_s = time.monotonic() - t0
            recovered = _read_progress_file(progress_path)
            if recovered is not None:
                n_steps = len(recovered.get("steps", ()))
                return (
                    _build_seed_result_from_report(
                        target,
                        recovered,
                        steps_requested=steps,
                        wall_s=wall_s,
                        status="timeout",
                        stopped_reason_override=f"timeout_{int(timeout)}s",
                        error=f"Timed out after {timeout:.1f}s (recovered {n_steps} steps)",
                        partial_progress_recovered=True,
                        missing_report=False,
                    ),
                    recovered,
                )
            err_lines = [ln for ln in (raw_err or "").strip().splitlines() if ln.strip()]
            err_tail = err_lines[-1] if err_lines else ""
            return (
                _empty_seed_result(
                    target,
                    status="timeout",
                    steps_requested=steps,
                    wall_s=wall_s,
                    stopped_reason=f"timeout_{int(timeout)}s",
                    error=err_tail or f"Timed out after {timeout:.1f}s",
                    missing_report=True,
                    partial_progress_recovered=False,
                ),
                None,
            )
        except BaseException:
            if proc.poll() is None:
                _terminate_process_group(proc, grace_s=1.0)
            raise

        wall_s = time.monotonic() - t0
        if proc.returncode != 0:
            err_lines = [ln for ln in (stderr or "").strip().splitlines() if ln.strip()]
            err_tail = err_lines[-1] if err_lines else f"exit_code_{proc.returncode}"
            recovered = _read_progress_file(progress_path)
            if recovered is not None:
                n_steps = len(recovered.get("steps", ()))
                return (
                    _build_seed_result_from_report(
                        target,
                        recovered,
                        steps_requested=steps,
                        wall_s=wall_s,
                        status="error",
                        stopped_reason_override=f"subprocess_error_{proc.returncode}",
                        error=f"{err_tail} (recovered {n_steps} steps)",
                        partial_progress_recovered=True,
                        missing_report=False,
                    ),
                    recovered,
                )
            return (
                _empty_seed_result(
                    target,
                    status="error",
                    steps_requested=steps,
                    wall_s=wall_s,
                    stopped_reason=f"subprocess_error_{proc.returncode}",
                    error=err_tail,
                    missing_report=True,
                    partial_progress_recovered=False,
                ),
                None,
            )

        try:
            payload = _parse_json_stdout(stdout or "")
        except Exception as exc:
            recovered = _read_progress_file(progress_path)
            if recovered is not None:
                n_steps = len(recovered.get("steps", ()))
                return (
                    _build_seed_result_from_report(
                        target,
                        recovered,
                        steps_requested=steps,
                        wall_s=wall_s,
                        status="error",
                        stopped_reason_override="json_parse_error",
                        error=f"{exc} (recovered {n_steps} steps)",
                        partial_progress_recovered=True,
                        missing_report=False,
                    ),
                    recovered,
                )
            return (
                _empty_seed_result(
                    target,
                    status="error",
                    steps_requested=steps,
                    wall_s=wall_s,
                    stopped_reason="json_parse_error",
                    error=str(exc),
                    missing_report=True,
                    partial_progress_recovered=False,
                ),
                None,
            )

        return (
            _build_seed_result_from_report(
                target,
                payload,
                steps_requested=steps,
                wall_s=wall_s,
            ),
            payload,
        )


@dataclass(frozen=True)
class RecordOptions:
    """A campaign: power-on tapes, ledgers and logs kept under ``out_dir/<seed>/``."""

    out_dir: Path
    bank: Path | None = None
    step_seconds: float = 120.0
    max_backtracks: int = 25
    holdout: bool = False

    def tape(self, target: SeedTarget) -> Path:
        return self.out_dir / target.seed_id / "run.npz"


def run_recorded_seed(
    target: SeedTarget, rec: RecordOptions, *, steps: int, width: int, jobs: int, timeout: float,
    spoiler_dir: Path | None = None, python_executable: str = sys.executable, preset: str = "Basic",
) -> tuple[SeedBenchResult, dict[str, Any] | None]:
    """Play one seed from power-on into its own directory. ``timeout`` is the solver's whole budget."""
    canonical_preset = normalize_preset_name(preset)
    tape = rec.tape(target)
    if tape.exists():
        raise FileExistsError(f"{tape}: a campaign never overwrites or resumes a tape")
    tape.parent.mkdir(parents=True, exist_ok=True)
    progress = tape.with_name("progress.json")
    cmd = [
        python_executable, "-m", "super_metroid.maprando", "--rom", str(target.rom_path), "--record", str(tape),
        "--steps", str(steps), "--width", str(width), "--jobs", str(jobs), "--max-seconds", f"{timeout:.0f}",
        "--step-seconds", f"{rec.step_seconds:g}", "--max-backtracks", str(rec.max_backtracks),
        "--progress-file", str(progress),
    ]
    if canonical_preset != "Basic":
        cmd += ["--preset", canonical_preset]
    spoiler = _resolve_spoiler_override(target, spoiler_dir) or target.spoiler_path
    if spoiler is not None:
        cmd += ["--spoiler", str(spoiler)]
    if rec.bank is not None:
        cmd += ["--bank", str(rec.bank)]
    if rec.holdout:
        cmd.append("--holdout")
    env = os.environ | {"QT_QPA_PLATFORM": "offscreen", "SDL_VIDEODRIVER": "dummy", "SDL_AUDIODRIVER": "dummy",
                        "OMP_NUM_THREADS": "1"}
    t0 = time.monotonic()
    with tape.with_name("run.log").open("w", encoding="utf-8") as log:
        proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, env=env, start_new_session=True)
        try:
            code = proc.wait(timeout=timeout + 300.0)  # boss fights and the final report may overrun the budget
        except BaseException as exc:
            _terminate_process_group(proc, grace_s=2.0)
            if not isinstance(exc, subprocess.TimeoutExpired):
                raise
            code = None
    wall_s = time.monotonic() - t0
    payload = _read_progress_file(progress)
    if payload is None:
        return _empty_seed_result(
            target, status="error", steps_requested=steps, wall_s=wall_s, stopped_reason=f"exit_{code}",
            error=f"no progress file; see {log.name}", missing_report=True, partial_progress_recovered=False,
        ), None
    failed = {} if code == 0 else dict(
        status="timeout" if code is None else "error", stopped_reason_override=f"exit_{code}",
        error=f"see {log.name}", partial_progress_recovered=True, missing_report=False,
    )
    return _build_seed_result_from_report(target, payload, steps_requested=steps, wall_s=wall_s, **failed), payload


# ---------------------------------------------------------------------------
# Strictly post-run offline spoiler evaluation (NEVER passed to solver)
# ---------------------------------------------------------------------------


def evaluate_against_spoiler(
    spoiler_path: Path,
    raw_report: Mapping[str, Any],
    *,
    logic: Any | None = None,
    max_sphere: int = 6,
    preset: str | None = None,
) -> dict[str, Any]:
    """Post-run offline diagnostic comparing blind run results to spoiler Step 1..N spheres."""
    if not spoiler_path.is_file():
        return {"available": False, "reason": "spoiler_not_found"}

    spoiler = json.loads(spoiler_path.read_text(encoding="utf-8"))

    if logic is None:
        from super_metroid.maprando.logic import RoomLogicIndex
        from super_metroid.maprando.spoiler_guide import detect_spoiler_preset

        resolved_preset = (
            normalize_preset_name(preset)
            if preset is not None
            else detect_spoiler_preset(spoiler, spoiler_path=spoiler_path)
        )
        logic = RoomLogicIndex.load_preset(resolved_preset)

    mr_to_snes: dict[int, int] = {}
    for mr_room in spoiler.get("game_data", {}).get("rooms", ()):
        mr_id = int(mr_room["room_id"])
        model = logic.by_maprando_id(mr_id)
        if model is not None:
            mr_to_snes[mr_id] = int(model.snes_room_id)

    def _to_snes(mr_id: int) -> int | None:
        if mr_id in mr_to_snes:
            return mr_to_snes[mr_id]
        model = logic.by_maprando_id(mr_id)
        if model is not None:
            mr_to_snes[mr_id] = int(model.snes_room_id)
            return int(model.snes_room_id)
        return None

    visited_snes: set[int] = {int(r) for r in raw_report.get("rooms_visited_int", ())}
    if not visited_snes:
        visited_snes = {int(str(r), 16) for r in raw_report.get("rooms_visited", ())}

    collected_locs: set[tuple[int, int]] = set()
    collected_by_name: set[tuple[str, int]] = set()
    for it in raw_report.get("items_collected", ()):
        if isinstance(it, Mapping):
            if "room_id" in it and "node_id" in it:
                collected_locs.add((int(it["room_id"]), int(it["node_id"])))
            if "room_name" in it and "node_id" in it:
                collected_by_name.add((str(it["room_name"]), int(it["node_id"])))

    steps = list(raw_report.get("steps", ()))
    frontier = raw_report.get("frontier") or {}
    blockers = frontier.get("blockers") or {}

    # Prefer `details` (which includes obtain_route); fall back to `summary`.
    sphere_sources = spoiler.get("details") or spoiler.get("summary") or ()
    sphere_items: list[dict[str, Any]] = []

    for sphere_entry in sphere_sources:
        step_num = int(sphere_entry.get("step", 0))
        if step_num < 1 or step_num > max_sphere:
            continue
        for item_entry in sphere_entry.get("items", ()):
            loc = item_entry.get("location") or {}
            item_name = str(item_entry.get("item", "unknown"))
            mr_room_id = int(loc.get("room_id", -1))
            room_name = str(loc.get("room", f"mr_{mr_room_id}"))
            node_id = int(loc.get("node_id", -1))
            snes_room_id = _to_snes(mr_room_id)
            obtain_route = item_entry.get("obtain_route") or ()

            collected = (
                (snes_room_id is not None and (snes_room_id, node_id) in collected_locs)
                or (room_name, node_id) in collected_by_name
            )
            room_visited = snes_room_id is not None and snes_room_id in visited_snes

            if collected:
                status = "collected"
                why = "collected"
            elif room_visited and snes_room_id is not None:
                status = "room_visited_not_collected"
                item_fails = [
                    str(s.get("detail") or "failed")
                    for s in steps
                    if not s.get("success")
                    and int(s.get("room_id", -1)) == snes_room_id
                    and s.get("action_kind") == "intra_item"
                    and int(s.get("to_node") or -1) == node_id
                ]
                nk = node_key(snes_room_id, node_id)
                if item_fails:
                    why = f"item_attempt_failed:{item_fails[-1]}"
                elif nk in blockers:
                    why = f"blocked_by:{','.join(str(x) for x in blockers[nk])}"
                else:
                    why = "visited_room_never_attempted_item"
            else:
                status = "missed"
                # Walk obtain_route to locate the furthest visited room along the true route.
                furthest_room_name = "start"
                furthest_snes_id: int | None = None
                next_door_node: int | None = None
                for seg in obtain_route:
                    seg_mr = int(seg.get("room_id", -1))
                    seg_snes = _to_snes(seg_mr)
                    if seg_snes is not None and seg_snes in visited_snes:
                        furthest_snes_id = seg_snes
                        furthest_room_name = str(seg.get("room") or f"0x{seg_snes:04X}")
                        if seg.get("strat_name") == "Base (Unlock Door)" or (
                            seg.get("from_node_id") != seg.get("to_node_id")
                        ):
                            next_door_node = int(seg.get("to_node_id", -1))
                if furthest_snes_id is not None:
                    room_fails = [
                        (s.get("to_node"), str(s.get("detail") or "failed"))
                        for s in steps
                        if not s.get("success") and int(s.get("room_id", -1)) == furthest_snes_id
                    ]
                    door_blocker_key = (
                        node_key(furthest_snes_id, next_door_node)
                        if next_door_node is not None and next_door_node >= 0
                        else ""
                    )
                    if door_blocker_key and door_blocker_key in blockers:
                        why = f"door_blocked_in_{furthest_room_name}:{','.join(str(x) for x in blockers[door_blocker_key])}"
                    elif room_fails:
                        why = f"nav_failed_in_{furthest_room_name}:{room_fails[-1][1]}"
                    else:
                        why = f"not_reached_past_{furthest_room_name}"
                else:
                    why = "start_room_not_visited"

            sphere_items.append(
                {
                    "sphere": step_num,
                    "item": item_name,
                    "room_name": room_name,
                    "snes_room_hex": f"0x{snes_room_id:04X}" if snes_room_id is not None else "",
                    "node_id": node_id,
                    "status": status,
                    "why": why,
                }
            )

    spheres: dict[str, dict[str, int]] = {}
    for step_num in range(1, max(2, int(max_sphere)) + 1):
        in_sphere = [it for it in sphere_items if it["sphere"] == step_num]
        if in_sphere or step_num <= 2:
            spheres[str(step_num)] = {
                "collected": sum(1 for it in in_sphere if it["status"] == "collected"),
                "total": len(in_sphere),
            }
    return {
        "available": True,
        "max_sphere": int(max_sphere),
        "sphere1_collected": spheres["1"]["collected"],
        "sphere1_total": spheres["1"]["total"],
        "sphere2_collected": spheres["2"]["collected"],
        "sphere2_total": spheres["2"]["total"],
        "spheres": spheres,
        "items": sphere_items,
    }


# ---------------------------------------------------------------------------
# Aggregation, baseline diffing & scoreboard formatting
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Structured failure mining & aggregation
# ---------------------------------------------------------------------------


def _extract_step_failure_record(step: Mapping[str, Any]) -> dict[str, Any]:
    """Normalize one failed step (new ``failure_diagnostic`` or legacy progress record)."""
    diag = step.get("failure_diagnostic")
    diag_map = diag if isinstance(diag, Mapping) else {}
    action_kind = str(step.get("action_kind") or "")
    detail = str(diag_map.get("detail") or step.get("detail") or "unknown")
    reactive_stop = step.get("reactive_stop")
    nav_tier = step.get("nav_tier")

    raw_class = str(diag_map.get("failure_class") or "").strip()
    if raw_class:
        mechanic = raw_class
    else:
        mechanic = classify_failure(detail, action_kind=action_kind)
        if mechanic in ("unknown_failure", "unknown") and reactive_stop:
            mechanic = classify_failure(str(reactive_stop), action_kind=action_kind)

    room_id_raw = diag_map.get("room_id", step.get("room_id"))
    room_id = int(room_id_raw) if room_id_raw is not None else -1
    room_name = str(diag_map.get("room_name") or step.get("room_name") or (f"0x{room_id:04X}" if room_id >= 0 else "unknown"))
    from_node = diag_map.get("from_node", step.get("from_node"))
    to_node = diag_map.get("to_node", step.get("to_node"))

    srch_raw = diag_map.get("search_wall_s", step.get("search_wall_s"))
    search_wall_s = float(srch_raw) if srch_raw is not None else 0.0
    if search_wall_s <= 0.0:
        wall_s = float(step.get("wall_s", 0.0) or 0.0)
        nav_meta = step.get("nav_meta") if isinstance(step.get("nav_meta"), Mapping) else {}
        meta_srch = float(nav_meta.get("search_wall_s", 0.0) or 0.0)
        if meta_srch > 0.0:
            search_wall_s = meta_srch
        elif wall_s > 0.0 and (
            mechanic in ("beam_search_no_hit", "walljump_failed", "timeout_or_deadline")
            or "no_hit" in detail
            or "leg_" in detail
        ):
            search_wall_s = wall_s

    rec_attempted = bool(
        diag_map.get("recovery_attempted")
        or int(step.get("recovery_attempts", 0) or 0) > 0
    )
    rec_succeeded = bool(
        diag_map.get("recovery_succeeded")
        or step.get("recovery_succeeded", False)
    )
    attempted_controller = str(
        diag_map.get("attempted_controller")
        or (f"tier:{nav_tier}" if nav_tier else "")
        or (f"reactive:{reactive_stop}" if reactive_stop else "")
        or action_kind
        or "unknown"
    )
    return {
        "mechanic": mechanic,
        "room_id": room_id,
        "room_hex": f"0x{room_id:04X}" if room_id >= 0 else "",
        "room_name": room_name,
        "from_node": from_node,
        "to_node": to_node,
        "detail": detail,
        "action_kind": action_kind,
        "reactive_stop": str(reactive_stop) if reactive_stop else None,
        "nav_tier": str(nav_tier) if nav_tier else None,
        "attempted_controller": attempted_controller,
        "intended_strat": str(diag_map.get("intended_strat") or action_kind),
        "search_wall_s": round(max(0.0, search_wall_s), 4),
        "recovery_attempted": rec_attempted,
        "recovery_succeeded": rec_succeeded,
    }


def _infer_seed_id(entry: SeedBenchResult | Mapping[str, Any], index: int) -> str:
    if isinstance(entry, SeedBenchResult):
        return entry.seed_id
    if entry.get("seed_id"):
        return str(entry["seed_id"])
    rom_path = str(entry.get("rom_path") or "")
    if rom_path:
        p = Path(rom_path)
        if p.parent.name.startswith("seed_"):
            return p.parent.name
        return p.stem
    return f"seed_{index + 1}"


def _assign_mechanic_priority(
    *,
    mechanic: str,
    seeds_blocked: int,
    unrecoverable_count: int,
    total_search_wall_s: float,
    occurrences: int,
) -> str:
    if (
        mechanic == "live_restore_violation"
        or seeds_blocked >= 2
        or unrecoverable_count >= 3
        or total_search_wall_s >= 120.0
    ):
        return "P0"
    if seeds_blocked >= 1 and (
        occurrences >= 2 or unrecoverable_count >= 1 or total_search_wall_s >= 15.0
    ):
        return "P1"
    return "P2"


def aggregate_failures_by_mechanic(
    seed_results: Sequence[SeedBenchResult | Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Group failed steps by underlying mechanic/failure-class and rank by ``seeds_blocked``.

    Accepts :class:`SeedBenchResult` objects, serialized seed dicts, or raw progress/run
    JSON payloads containing ``steps``. Inspects ``failure_diagnostic`` first and falls
    back cleanly to ``detail``/``reactive_stop``/``nav_tier`` for legacy progress files.
    """
    buckets: dict[str, dict[str, Any]] = {}

    def _add_record(seed_id: str, rec: Mapping[str, Any]) -> None:
        mech = str(rec.get("mechanic") or "unknown_failure")
        b = buckets.setdefault(
            mech,
            {
                "mechanic": mech,
                "seed_ids": set(),
                "occurrences": 0,
                "unrecoverable_count": 0,
                "recovery_attempts": 0,
                "recovery_succeeded": 0,
                "total_search_wall_s": 0.0,
                "room_counts": Counter(),
                "reactive_stops": Counter(),
                "nav_tiers": Counter(),
                "sample_details": [],
            },
        )
        b["seed_ids"].add(seed_id)
        b["occurrences"] += 1
        rec_att = bool(rec.get("recovery_attempted", False))
        rec_ok = bool(rec.get("recovery_succeeded", False))
        if rec_att:
            b["recovery_attempts"] += 1
        if rec_ok:
            b["recovery_succeeded"] += 1
        else:
            b["unrecoverable_count"] += 1
        b["total_search_wall_s"] += float(rec.get("search_wall_s", 0.0) or 0.0)

        rname = str(rec.get("room_name") or "")
        rhex = str(rec.get("room_hex") or "")
        if rname or rhex:
            b["room_counts"][(rhex, rname)] += 1
        if rec.get("reactive_stop"):
            b["reactive_stops"][str(rec["reactive_stop"])] += 1
        if rec.get("nav_tier"):
            b["nav_tiers"][str(rec["nav_tier"])] += 1
        sample = (
            f"{rname}({rhex} n{rec.get('from_node')}->n{rec.get('to_node')}): "
            f"{rec.get('detail')}"
        )
        if sample not in b["sample_details"] and len(b["sample_details"]) < 3:
            b["sample_details"].append(sample)

    for idx, entry in enumerate(seed_results):
        seed_id = _infer_seed_id(entry, idx)
        if isinstance(entry, SeedBenchResult):
            if entry.step_failures:
                for rec in entry.step_failures:
                    _add_record(seed_id, rec)
            elif entry.failure_reasons_counts:
                for detail, cnt in entry.failure_reasons_counts.items():
                    mech = classify_failure(detail)
                    for _ in range(int(cnt)):
                        _add_record(
                            seed_id,
                            {
                                "mechanic": mech,
                                "detail": detail,
                                "room_name": "",
                                "room_hex": "",
                                "search_wall_s": 0.0,
                                "recovery_attempted": False,
                                "recovery_succeeded": False,
                            },
                        )
            continue

        if not isinstance(entry, Mapping):
            continue
        if isinstance(entry.get("step_failures"), Sequence) and entry["step_failures"]:
            for rec in entry["step_failures"]:
                if isinstance(rec, Mapping):
                    _add_record(seed_id, rec)
        elif isinstance(entry.get("steps"), Sequence):
            for s in entry["steps"]:
                if isinstance(s, Mapping) and not s.get("success") and not _is_interrupted_step(s):
                    _add_record(seed_id, _extract_step_failure_record(s))
        elif isinstance(entry.get("failure_reasons_counts"), Mapping):
            for detail, cnt in entry["failure_reasons_counts"].items():
                mech = classify_failure(str(detail))
                for _ in range(int(cnt)):
                    _add_record(
                        seed_id,
                        {
                            "mechanic": mech,
                            "detail": str(detail),
                            "room_name": "",
                            "room_hex": "",
                            "search_wall_s": 0.0,
                            "recovery_attempted": False,
                            "recovery_succeeded": False,
                        },
                    )

    ranked: list[dict[str, Any]] = []
    for mech, b in buckets.items():
        seeds_blocked = len(b["seed_ids"])
        rec_att = int(b["recovery_attempts"])
        rec_ok = int(b["recovery_succeeded"])
        rec_rate = round(rec_ok / rec_att, 4) if rec_att > 0 else 0.0
        srch_s = round(float(b["total_search_wall_s"]), 2)
        unrec = int(b["unrecoverable_count"])
        occ = int(b["occurrences"])
        priority = _assign_mechanic_priority(
            mechanic=mech,
            seeds_blocked=seeds_blocked,
            unrecoverable_count=unrec,
            total_search_wall_s=srch_s,
            occurrences=occ,
        )
        rooms = [
            {"room_hex": rhex, "room_name": rname, "count": int(cnt)}
            for (rhex, rname), cnt in b["room_counts"].most_common(5)
        ]
        ranked.append(
            {
                "mechanic": mech,
                "priority": priority,
                "seeds_blocked": seeds_blocked,
                "seed_ids": sorted(b["seed_ids"]),
                "occurrences": occ,
                "unrecoverable_count": unrec,
                "recovery_attempts": rec_att,
                "recovery_succeeded": rec_ok,
                "recovery_rate": rec_rate,
                "total_search_wall_s": srch_s,
                "rooms": rooms,
                "reactive_stops": dict(b["reactive_stops"]),
                "nav_tiers": dict(b["nav_tiers"]),
                "sample_details": list(b["sample_details"]),
            }
        )

    ranked.sort(
        key=lambda item: (
            -int(item["seeds_blocked"]),
            -int(item["unrecoverable_count"]),
            -float(item["total_search_wall_s"]),
            -int(item["occurrences"]),
            str(item["mechanic"]),
        )
    )
    return ranked


def format_failure_mining_table(ranked: Sequence[Mapping[str, Any]]) -> str:
    """Format ``aggregate_failures_by_mechanic`` output as a compact ASCII table."""
    if not ranked:
        return "Failure mining by mechanic: (no failures)"
    headers = [
        "prio",
        "mechanic",
        "seeds",
        "occ",
        "unrec",
        "rec_rate",
        "search_s",
        "top_rooms",
    ]
    rows: list[list[str]] = []
    for item in ranked:
        rooms = item.get("rooms") or ()
        top_rooms = ", ".join(
            f"{r.get('room_name') or r.get('room_hex')}({r.get('count')})" for r in rooms[:2]
        ) or "-"
        rec_att = int(item.get("recovery_attempts", 0))
        rec_str = f"{float(item.get('recovery_rate', 0.0)) * 100:.0f}%({int(item.get('recovery_succeeded', 0))}/{rec_att})" if rec_att > 0 else "0%(0/0)"
        rows.append(
            [
                str(item.get("priority", "P2")),
                str(item.get("mechanic", "unknown")),
                str(int(item.get("seeds_blocked", 0))),
                str(int(item.get("occurrences", 0))),
                str(int(item.get("unrecoverable_count", 0))),
                rec_str,
                f"{float(item.get('total_search_wall_s', 0.0)):.1f}s",
                top_rooms,
            ]
        )
    all_rows = [headers, *rows]
    widths = [max(len(r[i]) for r in all_rows) for i in range(len(headers))]

    def _fmt(cols: Sequence[str]) -> str:
        return " | ".join(
            cols[i].rjust(widths[i]) if i in (2, 3, 4, 6) else cols[i].ljust(widths[i])
            for i in range(len(cols))
        )

    sep = "-+-".join("-" * w for w in widths)
    lines = [_fmt(headers), sep, *(_fmt(r) for r in rows)]
    return "\n".join(lines)


def compute_totals(
    results: Sequence[SeedBenchResult],
    *,
    batch_wall_s: float | None = None,
) -> dict[str, Any]:
    """Compute aggregate totals across all benchmarked seeds."""
    total_requested = sum(r.steps_requested for r in results)
    total_steps = sum(r.steps_executed for r in results)
    total_ok = sum(r.steps_succeeded for r in results)
    total_fail = sum(r.steps_failed for r in results)
    total_interrupted = sum(r.steps_interrupted for r in results)
    pass_rate = (total_ok / total_steps) if total_steps > 0 else 0.0

    fail_counter: Counter[str] = Counter()
    blocker_counter: Counter[str] = Counter()
    outcomes = [classify_seed_outcome(r) for r in results]
    for r in results:
        if r.failure_reasons_counts:
            for reason, cnt in r.failure_reasons_counts.items():
                fail_counter[str(reason)] += int(cnt)
        else:
            for reason, cnt in r.top_failure_reasons:
                fail_counter[str(reason)] += int(cnt)
        for item, cnt in r.blocked_by_item_hist.items():
            blocker_counter[item] += cnt

    sum_seed_wall_s = round(sum(r.wall_s for r in results), 2)
    resolved_batch_wall_s = round(float(batch_wall_s), 2) if batch_wall_s is not None else sum_seed_wall_s

    totals: dict[str, Any] = {
        "seeds_total": len(results),
        "seeds_ok": sum(1 for r in results if r.status == "ok"),
        "seeds_timeout": sum(1 for r in results if r.status == "timeout"),
        "seeds_error": sum(1 for r in results if r.status == "error"),
        "seeds_completed_horizon": sum(
            1 for r, oc in zip(results, outcomes) if r.completed_horizon or oc in ("completed_horizon", "victory")
        ),
        "seeds_victory": sum(1 for r, oc in zip(results, outcomes) if r.victory or oc == "victory"),
        "seeds_budget_stop": sum(1 for oc in outcomes if oc == "budget_stop"),
        "seeds_exhausted_frontier": sum(1 for oc in outcomes if oc == "exhausted_frontier"),
        "seeds_hard_timeout": sum(1 for oc in outcomes if oc == "hard_timeout"),
        "seeds_missing_report": sum(1 for r in results if r.missing_report),
        "steps_requested": total_requested,
        "steps_executed": total_steps,
        "steps_succeeded": total_ok,
        "steps_failed": total_fail,
        "steps_interrupted": total_interrupted,
        "pass_rate": round(pass_rate, 4),
        "rooms_visited": sum(r.rooms_visited_count for r in results),
        "doors_discovered": sum(r.doors_discovered for r in results),
        "traversed_exits": sum(r.traversed_exits for r in results),
        "items_collected": sum(len(r.items_collected) for r in results),
        "unique_locations": sum(r.unique_locations for r in results),
        "bosses_defeated": sum(len(r.bosses_defeated) for r in results),
        "total_frames": sum(r.total_frames for r in results),
        "wall_s": sum_seed_wall_s,
        "sum_seed_wall_s": sum_seed_wall_s,
        "batch_wall_s": resolved_batch_wall_s,
        "failed_edges_count": sum(r.failed_edges_count for r in results),
        "failure_reasons_counts": {
            reason: int(count)
            for reason, count in sorted(fail_counter.items(), key=lambda kv: (-kv[1], kv[0]))
        },
        "top_failure_reasons": [
            {"reason": reason, "count": count} for reason, count in fail_counter.most_common(5)
        ],
        "blocked_by_item_hist": {
            k: int(v) for k, v in sorted(blocker_counter.items(), key=lambda kv: (-kv[1], kv[0]))
        },
    }

    has_any_exec = any(
        r.has_execution_metrics
        or r.live_mode
        or r.controller_wall_s > 0.0
        or r.search_wall_s > 0.0
        or r.state_restores > 0
        or r.committed_frames > 0
        or r.recovery_attempts > 0
        or r.unrecoverable_failures > 0
        for r in results
    )
    if has_any_exec:
        tot_ctrl_s = round(sum(r.controller_wall_s for r in results), 4)
        tot_srch_s = round(sum(r.search_wall_s for r in results), 4)
        tot_restores = sum(r.state_restores for r in results)
        tot_committed = sum(r.committed_frames for r in results)
        tot_rec_att = sum(r.recovery_attempts for r in results)
        tot_rec_ok = sum(r.recovery_succeeded for r in results)
        tot_unrec = sum(r.unrecoverable_failures for r in results)
        live_compliant_seeds = sum(1 for r in results if r.live_compliant)
        tot_exec_wall = tot_ctrl_s + tot_srch_s
        if tot_exec_wall <= 0.0:
            tot_exec_wall = sum(r.wall_s for r in results)
        if tot_committed > 0 and tot_exec_wall > 0.0:
            agg_rt_ratio = round((tot_committed / FPS_NOMINAL) / tot_exec_wall, 4)
        elif tot_committed > 0:
            agg_rt_ratio = 1.0
        else:
            agg_rt_ratio = 0.0
        totals.update(
            {
                "controller_wall_s": tot_ctrl_s,
                "search_wall_s": tot_srch_s,
                "state_restores": int(tot_restores),
                "committed_frames": int(tot_committed),
                "realtime_ratio": agg_rt_ratio,
                "recovery_attempts": int(tot_rec_att),
                "recovery_succeeded": int(tot_rec_ok),
                "unrecoverable_failures": int(tot_unrec),
                "live_compliant_seeds": int(live_compliant_seeds),
            }
        )

    failures_by_mechanic = aggregate_failures_by_mechanic(results)
    if failures_by_mechanic:
        totals["failures_by_mechanic"] = failures_by_mechanic

    spoiler_runs = [r.spoiler_eval for r in results if r.spoiler_eval and r.spoiler_eval.get("available")]
    if spoiler_runs:
        spheres_agg: dict[str, dict[str, int]] = {}
        for s in spoiler_runs:
            per_s = s.get("spheres")
            if isinstance(per_s, Mapping):
                for k, v in per_s.items():
                    key = str(k)
                    entry = spheres_agg.setdefault(key, {"collected": 0, "total": 0})
                    entry["collected"] += int(v.get("collected", 0))
                    entry["total"] += int(v.get("total", 0))
            else:
                for k, ck, tk in (
                    ("1", "sphere1_collected", "sphere1_total"),
                    ("2", "sphere2_collected", "sphere2_total"),
                ):
                    if ck in s or tk in s:
                        entry = spheres_agg.setdefault(k, {"collected": 0, "total": 0})
                        entry["collected"] += int(s.get(ck, 0))
                        entry["total"] += int(s.get(tk, 0))
        spheres_sorted = {k: spheres_agg[k] for k in sorted(spheres_agg, key=lambda x: int(x))}
        totals["spoiler_eval"] = {
            "evaluated_seeds": len(spoiler_runs),
            "unevaluated_seeds": len(results) - len(spoiler_runs),
            "sphere1_collected": sum(int(s.get("sphere1_collected", 0)) for s in spoiler_runs),
            "sphere1_total": sum(int(s.get("sphere1_total", 0)) for s in spoiler_runs),
            "sphere2_collected": sum(int(s.get("sphere2_collected", 0)) for s in spoiler_runs),
            "sphere2_total": sum(int(s.get("sphere2_total", 0)) for s in spoiler_runs),
            "spheres": spheres_sorted,
        }
    return totals


def compare_reports(
    current: Mapping[str, Any],
    baseline: Mapping[str, Any],
) -> dict[str, Any]:
    """Compute exact aggregate and per-seed deltas vs a saved baseline report."""
    cur_t = current.get("totals") or {}
    base_t = baseline.get("totals") or {}

    cur_cfg = current.get("config") or {}
    base_cfg = baseline.get("config") or {}
    config_mismatches: list[str] = []

    cur_seed_ids = [str(s["seed_id"]) for s in current.get("seeds", ()) if "seed_id" in s]
    base_seed_ids = [str(s["seed_id"]) for s in baseline.get("seeds", ()) if "seed_id" in s]
    base_seed_set = set(base_seed_ids)
    matched_seeds = [sid for sid in cur_seed_ids if sid in base_seed_set]
    if set(cur_seed_ids) != base_seed_set:
        config_mismatches.append(f"seeds: current={cur_seed_ids} vs baseline={base_seed_ids}")

    if cur_cfg and base_cfg:
        for key in ("steps", "timeout", "width", "jobs_per_seed", "use_reactive"):
            cur_has = key in cur_cfg
            base_has = key in base_cfg
            if cur_has and base_has:
                cv, bv = cur_cfg[key], base_cfg[key]
                if key == "timeout":
                    diff_flag = abs(float(cv) - float(bv)) > 1e-6
                elif key == "use_reactive":
                    diff_flag = bool(cv) != bool(bv)
                else:
                    diff_flag = int(cv) != int(bv)
                if diff_flag:
                    config_mismatches.append(f"{key}: current={cv} vs baseline={bv}")
            elif cur_has != base_has:
                config_mismatches.append(f"{key}: current={cur_cfg.get(key)} vs baseline={base_cfg.get(key)}")
        cur_preset = normalize_preset_name(str(cur_cfg.get("preset", "Basic")))
        base_preset = normalize_preset_name(str(base_cfg.get("preset", "Basic")))
        if cur_preset != base_preset:
            config_mismatches.append(f"preset: current={cur_preset} vs baseline={base_preset}")
    elif bool(cur_cfg) != bool(base_cfg):
        missing_side = "baseline" if cur_cfg else "current"
        config_mismatches.append(f"config: missing in {missing_side}")

    agg_delta = {
        "rooms": int(cur_t.get("rooms_visited", 0)) - int(base_t.get("rooms_visited", 0)),
        "doors": int(cur_t.get("doors_discovered", 0)) - int(base_t.get("doors_discovered", 0)),
        "items": int(cur_t.get("items_collected", 0)) - int(base_t.get("items_collected", 0)),
        "bosses": int(cur_t.get("bosses_defeated", 0)) - int(base_t.get("bosses_defeated", 0)),
        "failures": int(cur_t.get("steps_failed", 0)) - int(base_t.get("steps_failed", 0)),
        "wall_s": round(float(cur_t.get("wall_s", 0.0)) - float(base_t.get("wall_s", 0.0)), 2),
        "pass_rate": round(float(cur_t.get("pass_rate", 0.0)) - float(base_t.get("pass_rate", 0.0)), 4),
    }

    base_by_seed = {str(s["seed_id"]): s for s in baseline.get("seeds", ()) if "seed_id" in s}
    per_seed: list[dict[str, Any]] = []
    for cur_s in current.get("seeds", ()):
        sid = str(cur_s.get("seed_id", ""))
        if sid not in base_by_seed:
            continue
        bs = base_by_seed[sid]
        per_seed.append(
            {
                "seed_id": sid,
                "rooms": int(cur_s.get("rooms_visited_count", 0)) - int(bs.get("rooms_visited_count", 0)),
                "doors": int(cur_s.get("doors_discovered", 0)) - int(bs.get("doors_discovered", 0)),
                "items": len(cur_s.get("items_collected", ())) - len(bs.get("items_collected", ())),
                "failures": int(cur_s.get("steps_failed", 0)) - int(bs.get("steps_failed", 0)),
                "wall_s": round(float(cur_s.get("wall_s", 0.0)) - float(bs.get("wall_s", 0.0)), 2),
            }
        )

    return {
        "comparable": len(config_mismatches) == 0,
        "config_mismatches": config_mismatches,
        "matched_seeds": matched_seeds,
        "totals": agg_delta,
        "per_seed": per_seed,
    }


def _fmt_signed_int(val: int) -> str:
    return f"+{val}" if val >= 0 else str(val)


def _fmt_signed_float(val: float, suffix: str = "") -> str:
    sign = "+" if val >= 0 else ""
    return f"{sign}{val:.2f}{suffix}"


def format_scoreboard(
    report: BenchmarkReport,
    *,
    comparison: Mapping[str, Any] | None = None,
    baseline_label: str | None = None,
) -> str:
    """Format a compact aligned ASCII scoreboard table with totals and optional deltas."""
    headers = [
        "seed",
        "steps",
        "rooms",
        "doors",
        "exits",
        "items",
        "bosses",
        "frames",
        "wall_s",
        "pass%",
        "top_failures",
        "outcome",
        "stopped",
    ]
    rows: list[list[str]] = []
    for r in report.seeds:
        items_str = ",".join(r.items_collected) if r.items_collected else "-"
        bosses_str = ",".join(r.bosses_defeated) if r.bosses_defeated else "-"
        fail_str = (
            ", ".join(f"{reason}({cnt})" for reason, cnt in r.top_failure_reasons)
            if r.top_failure_reasons
            else "-"
        )
        outcome_str = classify_seed_outcome(r)
        rows.append(
            [
                r.seed_id,
                f"{r.steps_executed}/{r.steps_requested}",
                str(r.rooms_visited_count),
                str(r.doors_discovered),
                str(r.traversed_exits),
                items_str,
                bosses_str,
                str(r.total_frames),
                f"{r.wall_s:.1f}s",
                f"{r.pass_rate * 100:.0f}%",
                fail_str,
                outcome_str,
                r.stopped_reason,
            ]
        )

    t = report.totals
    agg_fails = ", ".join(
        f"{x['reason']}({x['count']})" for x in (t.get("top_failure_reasons") or ())[:3]
    ) or "-"
    seeds_total = int(t.get("seeds_total", len(report.seeds)))
    completed_h = int(t.get("seeds_completed_horizon", 0))
    total_row = [
        "TOTAL",
        f"{t.get('steps_executed', 0)}/{t.get('steps_requested', 0)} ({t.get('steps_failed', 0)}F)",
        str(t.get("rooms_visited", 0)),
        str(t.get("doors_discovered", 0)),
        str(t.get("traversed_exits", 0)),
        str(t.get("items_collected", 0)),
        str(t.get("bosses_defeated", 0)),
        str(t.get("total_frames", 0)),
        f"{float(t.get('wall_s', 0.0)):.1f}s",
        f"{float(t.get('pass_rate', 0.0)) * 100:.0f}%",
        agg_fails,
        f"horizon={completed_h}/{seeds_total}",
        f"ok={t.get('seeds_ok', 0)}/{seeds_total}",
    ]

    all_rows = [headers, *rows, total_row]
    widths = [max(len(row[i]) for row in all_rows) for i in range(len(headers))]

    def _fmt_row(cols: Sequence[str]) -> str:
        return " | ".join(
            cols[i].rjust(widths[i]) if i in (2, 3, 4, 7, 8, 9) else cols[i].ljust(widths[i])
            for i in range(len(cols))
        )

    sep = "-+-".join("-" * w for w in widths)
    lines = [_fmt_row(headers), sep]
    for row in rows:
        lines.append(_fmt_row(row))
    lines.append(sep)
    lines.append(_fmt_row(total_row))

    seed_set_val = report.seed_set or report.config.get("seed_set")
    if seed_set_val:
        lines.append(f"Seed set: {seed_set_val}")

    sum_wall_s = float(t.get("sum_seed_wall_s", t.get("wall_s", 0.0)))
    batch_wall_s = float(t.get("batch_wall_s", sum_wall_s))
    lines.append(
        f"Outcomes: completed_horizon={completed_h} "
        f"victory={int(t.get('seeds_victory', 0))} "
        f"budget_stop={int(t.get('seeds_budget_stop', 0))} "
        f"exhausted_frontier={int(t.get('seeds_exhausted_frontier', 0))} "
        f"hard_timeout={int(t.get('seeds_hard_timeout', t.get('seeds_timeout', 0)))} "
        f"error={int(t.get('seeds_error', 0))} "
        f"missing_report={int(t.get('seeds_missing_report', 0))}"
    )
    lines.append(
        f"Timing & progress: batch_wall_s={batch_wall_s:.2f}s sum_wall_s={sum_wall_s:.2f}s "
        f"traversed_exits={int(t.get('traversed_exits', 0))} "
        f"unique_locations={int(t.get('unique_locations', 0))} "
        f"interrupted_steps={int(t.get('steps_interrupted', 0))}"
    )
    if "controller_wall_s" in t or "search_wall_s" in t:
        lines.append(
            f"Live/exec costs: ctrl={float(t.get('controller_wall_s', 0.0)):.2f}s "
            f"search={float(t.get('search_wall_s', 0.0)):.2f}s "
            f"restores={int(t.get('state_restores', 0))} "
            f"committed={int(t.get('committed_frames', 0))}f "
            f"realtime={float(t.get('realtime_ratio', 0.0)):.2f}x "
            f"recovery={int(t.get('recovery_succeeded', 0))}/{int(t.get('recovery_attempts', 0))} "
            f"unrec={int(t.get('unrecoverable_failures', 0))} "
            f"live_compliant={int(t.get('live_compliant_seeds', 0))}/{seeds_total}"
        )

    failures_by_mech = t.get("failures_by_mechanic") or ()
    if failures_by_mech:
        lines.append("Failure mining by mechanic:")
        lines.append(format_failure_mining_table(failures_by_mech))

    blocked_hist = t.get("blocked_by_item_hist") or {}
    if blocked_hist:
        hist_str = ", ".join(f"{k}:{v}" for k, v in list(blocked_hist.items())[:8])
        lines.append(f"Blocked frontier by item: {hist_str}")

    if comparison is not None:
        dt = comparison.get("totals") or {}
        label = baseline_label or "baseline"
        mismatches = list(comparison.get("config_mismatches") or ())
        if mismatches or comparison.get("comparable") is False:
            lines.append(
                f"WARNING [NON-COMPARABLE CONFIG vs {label}]: "
                + "; ".join(mismatches if mismatches else ["config mismatch"])
            )
        lines.append(
            f"Delta vs {label}: "
            f"rooms={_fmt_signed_int(int(dt.get('rooms', 0)))} "
            f"doors={_fmt_signed_int(int(dt.get('doors', 0)))} "
            f"items={_fmt_signed_int(int(dt.get('items', 0)))} "
            f"bosses={_fmt_signed_int(int(dt.get('bosses', 0)))} "
            f"failures={_fmt_signed_int(int(dt.get('failures', 0)))} "
            f"wall_s={_fmt_signed_float(float(dt.get('wall_s', 0.0)), 's')} "
            f"pass_rate={_fmt_signed_float(float(dt.get('pass_rate', 0.0)) * 100.0, '%')}"
        )
        per_seed = comparison.get("per_seed") or ()
        if per_seed:
            parts = [
                f"{ps['seed_id']}(R{_fmt_signed_int(int(ps['rooms']))},I{_fmt_signed_int(int(ps['items']))},"
                f"F{_fmt_signed_int(int(ps['failures']))},{_fmt_signed_float(float(ps['wall_s']), 's')})"
                for ps in per_seed
            ]
            lines.append("  Per-seed delta: " + "  ".join(parts))

    spoiler_totals = t.get("spoiler_eval")
    if spoiler_totals:
        spheres_map = spoiler_totals.get("spheres") or {}
        if spheres_map:
            sphere_bits = " ".join(
                f"Sphere{k}={v['collected']}/{v['total']}"
                for k, v in sorted(spheres_map.items(), key=lambda kv: int(kv[0]))
            )
        else:
            sphere_bits = (
                f"Sphere1={spoiler_totals['sphere1_collected']}/{spoiler_totals['sphere1_total']} "
                f"Sphere2={spoiler_totals['sphere2_collected']}/{spoiler_totals['sphere2_total']}"
            )
        eval_suffix = ""
        if "evaluated_seeds" in spoiler_totals:
            eval_suffix = (
                f" (evaluated={spoiler_totals['evaluated_seeds']} "
                f"unevaluated={spoiler_totals.get('unevaluated_seeds', 0)})"
            )
        lines.append(f"Post-run spoiler eval (offline ONLY): {sphere_bits}{eval_suffix}")
        for r in report.seeds:
            se = r.spoiler_eval
            if not se or not se.get("available"):
                continue
            item_bits = [
                f"S{it['sphere']}:{it['item']}@{it['room_name']}[{it['why']}]"
                for it in se.get("items", ())
            ]
            lines.append(f"  {r.seed_id}: " + "; ".join(item_bits))

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Benchmark orchestration & CLI entrypoint
# ---------------------------------------------------------------------------


def run_benchmark(
    targets: Sequence[SeedTarget],
    *,
    steps: int = 10,
    width: int = 160,
    jobs: int = 0,
    parallel: int = 1,
    timeout: float = 180.0,
    use_reactive: bool = True,
    save_graphs_dir: Path | None = None,
    spoiler_eval: bool = False,
    quiet: bool = False,
    seed_set: str | None = None,
    live_mode: bool = False,
    spoiler_dir: Path | None = None,
    record: RecordOptions | None = None,
    preset: str = "Basic",
) -> BenchmarkReport:
    """Run all ``targets`` in isolated subprocesses and collect a ``BenchmarkReport``."""
    canonical_preset = normalize_preset_name(preset)
    if seed_set is not None and seed_set not in VALID_SEED_SETS:
        raise ValueError(f"invalid seed_set {seed_set!r}; expected one of {VALID_SEED_SETS}")
    worker_count = max(1, min(int(parallel), max(1, len(targets))))
    worker_jobs = partition_jobs(jobs, worker_count)

    results_by_id: dict[str, SeedBenchResult] = {}
    raw_reports_by_id: dict[str, dict[str, Any] | None] = {}

    if not quiet:
        print(
            f"[bench] running {len(targets)} seed(s): preset={canonical_preset} steps={steps} width={width} "
            f"parallel={worker_count} jobs/seed={worker_jobs} timeout={timeout:.0f}s "
            f"reactive={use_reactive}"
            + (f" seed_set={seed_set}" if seed_set else "")
            + (" live=True" if live_mode else ""),
            file=sys.stderr,
            flush=True,
        )

    def _run_one(target: SeedTarget) -> tuple[SeedTarget, SeedBenchResult, dict[str, Any] | None]:
        if record is not None:
            return (target, *run_recorded_seed(
                target,
                record,
                steps=steps,
                width=width,
                jobs=worker_jobs,
                timeout=timeout,
                spoiler_dir=spoiler_dir,
                preset=canonical_preset,
            ))
        res, raw = run_seed_subprocess(
            target,
            steps=steps,
            width=width,
            jobs=worker_jobs,
            timeout=timeout,
            use_reactive=use_reactive,
            save_graphs_dir=save_graphs_dir,
            live_mode=live_mode,
            spoiler_dir=spoiler_dir,
            preset=canonical_preset,
        )
        return target, res, raw

    batch_t0 = time.monotonic()
    if worker_count == 1:
        for target in targets:
            _, res, raw = _run_one(target)
            results_by_id[target.seed_id] = res
            raw_reports_by_id[target.seed_id] = raw
            if not quiet:
                print(
                    f"[bench] {res.seed_id}: status={res.status} outcome={res.outcome_class} "
                    f"rooms={res.rooms_visited_count} items={len(res.items_collected)} "
                    f"wall={res.wall_s:.1f}s ({res.stopped_reason})",
                    file=sys.stderr,
                    flush=True,
                )
    else:
        with ThreadPoolExecutor(max_workers=worker_count) as pool:
            futures = [pool.submit(_run_one, target) for target in targets]
            for fut in as_completed(futures):
                target, res, raw = fut.result()
                results_by_id[target.seed_id] = res
                raw_reports_by_id[target.seed_id] = raw
                if not quiet:
                    print(
                        f"[bench] {res.seed_id}: status={res.status} outcome={res.outcome_class} "
                        f"rooms={res.rooms_visited_count} items={len(res.items_collected)} "
                        f"wall={res.wall_s:.1f}s ({res.stopped_reason})",
                        file=sys.stderr,
                        flush=True,
                    )
    batch_wall_s = time.monotonic() - batch_t0

    ordered_results = [results_by_id[t.seed_id] for t in targets]

    # Strictly post-run offline spoiler evaluation AFTER all blind subprocesses finish.
    if spoiler_eval:
        logic = None
        for target, res in zip(targets, ordered_results):
            raw = raw_reports_by_id.get(target.seed_id)
            if raw is None or target.spoiler_path is None:
                continue
            if logic is None:
                from super_metroid.maprando.logic import RoomLogicIndex

                logic = RoomLogicIndex.load_preset(canonical_preset)
            res.spoiler_eval = evaluate_against_spoiler(
                target.spoiler_path,
                raw,
                logic=logic,
                max_sphere=6,
                preset=canonical_preset,
            )

    cfg: dict[str, Any] = {
        "preset": canonical_preset,
        "steps": steps,
        "width": width,
        "jobs": jobs,
        "jobs_per_seed": worker_jobs,
        "parallel": worker_count,
        "timeout": timeout,
        "use_reactive": use_reactive,
        "spoiler_eval": spoiler_eval,
    }
    if seed_set is not None:
        cfg["seed_set"] = seed_set
    if live_mode:
        cfg["live_mode"] = True
    if spoiler_dir is not None:
        cfg["spoiler_dir"] = str(spoiler_dir)
    if record is not None:
        cfg["record"] = {k: str(v) if isinstance(v, Path) else v for k, v in asdict(record).items()}

    report = BenchmarkReport(
        timestamp_utc=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        config=cfg,
        seeds=ordered_results,
        totals=compute_totals(ordered_results, batch_wall_s=batch_wall_s),
        seed_set=seed_set,
    )
    return report


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m super_metroid.maprando.bench",
        description=(
            "Multi-seed blind Map Rando benchmark & incremental progress tracker. "
            "Runs each seed in an isolated subprocess."
        ),
    )
    parser.add_argument(
        "--preset",
        default="Basic",
        help="Skill-assumption preset: Basic .. Insane+ (default: Basic; derives --manifest from preset).",
    )
    parser.add_argument(
        "--hard",
        action="store_true",
        help="Shortcut for --preset Hard (points default --manifest at roms/maprando_hard/manifest.json).",
    )
    parser.add_argument(
        "--insane-plus",
        action="store_true",
        help="Shortcut for --preset Insane+ (points default --manifest at roms/maprando_insane_plus/manifest.json).",
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=None,
        help="Path to Map Rando seeds manifest.json (default: derived from --preset).",
    )
    parser.add_argument(
        "--seeds",
        default=None,
        help="Comma-separated seed indices or ranges from manifest (e.g. '1,2,3,4,5' or '1-5').",
    )
    parser.add_argument(
        "--rom",
        action="append",
        type=Path,
        default=[],
        help="Direct path to a Map Rando .sfc ROM (repeatable; overrides --manifest/--seeds).",
    )
    parser.add_argument(
        "--state",
        type=Path,
        default=None,
        help="Explicit .state file (or state filename within each seed dir). Defaults to boot_landing.state if present.",
    )
    parser.add_argument(
        "--no-state",
        action="store_true",
        help="Ignore boot_landing.state and boot each ROM from power-on.",
    )
    parser.add_argument("--steps", type=int, default=None, help="Exploration steps per seed (default: 10; 5000 with --record-dir).")
    parser.add_argument("--width", type=int, default=160, help="Beam search frontier width (default: 160).")
    parser.add_argument(
        "--jobs",
        type=int,
        default=0,
        help="Total worker processes for beam search (0 = auto; partitioned across --parallel).",
    )
    parser.add_argument(
        "--parallel",
        type=int,
        default=1,
        help="Number of seeds to benchmark concurrently in separate subprocesses (default: 1).",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=None,
        help="Per-seed wall-clock timeout in seconds (default: 180; 3000 with --record-dir).",
    )
    parser.add_argument(
        "--compare",
        type=Path,
        default=None,
        help="Optional baseline benchmark JSON to diff against (+rooms, +items, -failures, -wall_s).",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Optional JSON snapshot output path (bare filenames save under recordings/maprando_bench/).",
    )
    parser.add_argument(
        "--save-graphs",
        type=Path,
        default=None,
        help="Optional directory to save per-seed discovered BlindWorldGraph JSON files.",
    )
    parser.add_argument(
        "--no-reactive",
        action="store_true",
        help="Disable Tier-0 DirectWeightReactiveNet (deterministic skills + beam search only).",
    )
    parser.add_argument(
        "--seed-set",
        choices=VALID_SEED_SETS,
        default=None,
        help="Optional benchmark seed-set classification (dev, regression, discovery, holdout).",
    )
    parser.add_argument(
        "--live",
        action="store_true",
        help="Pass --live to each child runner (strict real-time mode; zero state restores/search).",
    )
    parser.add_argument(
        "--spoiler-dir",
        type=Path,
        default=None,
        help="Optional directory (or single spoiler.json) passed via --spoiler to child runners for guided discovery.",
    )
    parser.add_argument(
        "--report",
        nargs="+",
        type=Path,
        metavar="PATH",
        help="Print true speed, attempts, resumes and wasted time for recorded tapes or directories, then exit.",
    )
    parser.add_argument(
        "--record-dir",
        type=Path,
        default=None,
        help="Campaign mode: play each seed from power-on to a tape, ledger and log in DIR/<seed>/ (--timeout is the budget).",
    )
    parser.add_argument("--bank", type=Path, default=None, help="Campaign mode: solution bank to use and extend.")
    parser.add_argument("--step-seconds", type=float, default=120.0, help="Campaign mode: search cap per step (default: 120).")
    parser.add_argument("--max-backtracks", type=int, default=25, help="Campaign mode: rewinds per effort level (default: 25).")
    parser.add_argument("--holdout", action="store_true", help="Campaign mode: hide what the bank already knows of each seed.")
    parser.add_argument(
        "--spoiler-eval",
        action="store_true",
        help="Post-run offline diagnostic ONLY: compare finished blind runs against spoiler Step 1-2 spheres.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit the full benchmark report as JSON on stdout instead of the scoreboard table.",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="Suppress per-seed progress lines on stderr.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    if args.report:
        print(format_report(find_tapes(args.report)))
        return 0
    try:
        raw_preset = "Insane+" if getattr(args, "insane_plus", False) else ("Hard" if args.hard else args.preset)
        canonical_preset = normalize_preset_name(raw_preset)
    except ValueError as exc:
        parser.error(str(exc))
    manifest_path = args.manifest if args.manifest is not None else default_manifest_for_preset(canonical_preset)
    campaign = args.record_dir is not None
    if args.steps is None:
        args.steps = 5000 if campaign else 10
    if args.timeout is None:
        args.timeout = 3000.0 if campaign else 180.0
    if args.record_dir is None and (args.bank is not None or args.holdout):
        parser.error("--bank and --holdout need --record-dir")
    if args.record_dir is not None and (args.live or args.state is not None):
        parser.error("--record-dir plays from power-on with search: drop --live and --state")
    targets = discover_seeds(
        manifest_path=manifest_path,
        seed_spec=args.seeds,
        roms=args.rom,
        explicit_state=args.state,
        no_state=args.no_state or args.record_dir is not None,
    )
    if not targets:
        print("[bench] no seeds discovered", file=sys.stderr)
        return 1

    record = None if args.record_dir is None else RecordOptions(
        out_dir=args.record_dir.resolve(), bank=args.bank.resolve() if args.bank is not None else None,
        step_seconds=args.step_seconds, max_backtracks=args.max_backtracks, holdout=args.holdout,
    )
    report = run_benchmark(
        targets,
        steps=args.steps,
        width=args.width,
        jobs=args.jobs,
        parallel=args.parallel,
        timeout=args.timeout,
        use_reactive=not args.no_reactive,
        save_graphs_dir=args.save_graphs,
        spoiler_eval=args.spoiler_eval,
        quiet=args.quiet or args.json,
        seed_set=args.seed_set,
        live_mode=args.live,
        spoiler_dir=args.spoiler_dir,
        record=record,
        preset=canonical_preset,
    )

    report_dict = report.to_dict()
    comparison: dict[str, Any] | None = None
    baseline_label: str | None = None
    if args.compare is not None:
        base_path = resolve_compare_path(args.compare)
        baseline_data = json.loads(base_path.read_text(encoding="utf-8"))
        comparison = compare_reports(report_dict, baseline_data)
        baseline_label = base_path.name
        report_dict["comparison"] = comparison

    if args.out is not None:
        out_path = resolve_bench_out_path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report_dict, indent=2) + "\n", encoding="utf-8")
        if not args.json and not args.quiet:
            print(f"[bench] saved snapshot to {out_path}", file=sys.stderr, flush=True)

    if args.json:
        print(json.dumps(report_dict, indent=2))
    else:
        print(format_scoreboard(report, comparison=comparison, baseline_label=baseline_label))
        if record is not None:
            print("\n" + format_report([t for t in map(record.tape, targets) if t.exists()]))
    return 0


if __name__ == "__main__":
    sys.exit(main())


__all__ = [
    "BenchmarkReport",
    "DEFAULT_BENCH_DIR",
    "DEFAULT_HARD_MANIFEST_PATH",
    "DEFAULT_INSANE_PLUS_MANIFEST_PATH",
    "DEFAULT_MANIFEST_PATH",
    "DEFAULT_MEDIUM_MANIFEST_PATH",
    "SeedBenchResult",
    "SeedTarget",
    "VALID_SEED_SETS",
    "aggregate_failures_by_mechanic",
    "build_parser",
    "classify_seed_outcome",
    "compare_reports",
    "compute_totals",
    "default_manifest_for_preset",
    "discover_seeds",
    "evaluate_against_spoiler",
    "format_failure_mining_table",
    "format_scoreboard",
    "main",
    "parse_seed_spec",
    "partition_jobs",
    "resolve_bench_out_path",
    "resolve_compare_path",
    "run_benchmark",
    "run_seed_subprocess",
]
