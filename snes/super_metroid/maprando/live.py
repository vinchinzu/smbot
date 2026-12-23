"""Strict live real-time guard, execution cost telemetry, failure diagnostics, and Skill contract.

Enforces the M2+ live execution contract at the emulator boundary:
- zero live state restores (``set_state``, ``em.set_state``, ``restore_from``)
- zero live RAM writes (``data.memory.assign``, ``data.set_value``, direct WRAM mutation)
- continuous committed-frame and per-frame latency accounting (60 Hz = 16.67 ms/frame)
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import asdict, dataclass
import gc
import math
import time
from typing import Any, Protocol, runtime_checkable

import numpy as np

from retro_harness.actions import buttons, idle_action
from super_metroid import ram
from super_metroid.routes.controller_common import CROUCH_POSES, is_morph, space_jump_want_a

FPS_NOMINAL: float = 60.0
REALTIME_FRAME_MS: float = 16.67


class LiveRestoreViolation(RuntimeError):
    """Raised when live-mode execution attempts a state restore or RAM write."""


class _ReadOnlyWramView(np.ndarray):
    """Zero-copy read-only WRAM view that raises :class:`LiveRestoreViolation` on write."""

    def __new__(cls, raw: Any) -> "_ReadOnlyWramView":
        arr = np.frombuffer(raw, dtype=np.uint8).view(cls)
        arr.setflags(write=False)
        return arr

    def __setitem__(self, key: Any, value: Any) -> None:
        raise LiveRestoreViolation("LiveGuardEnv: direct WRAM write is forbidden in --live mode")


class _ReadOnlyBlocks(Mapping[int, Any]):
    """Read-only mapping over ``env.data.memory.blocks`` forbidding RAM writes."""

    def __init__(self, blocks: Mapping[int, Any], guard: "LiveGuardEnv") -> None:
        self._blocks = blocks
        self._guard = guard

    def __getitem__(self, key: int) -> Any:
        raw = self._blocks[key]
        if isinstance(raw, bytes):
            return raw
        if isinstance(raw, (bytearray, memoryview, np.ndarray)):
            return _ReadOnlyWramView(raw)
        return raw

    def __setitem__(self, key: Any, value: Any) -> None:
        self._guard._violation(f"data.memory.blocks[{key!r}] write")

    def __iter__(self) -> Iterator[int]:
        return iter(self._blocks)

    def __len__(self) -> int:
        return len(self._blocks)


class _LiveGuardMemory:
    """Proxy around ``env.data.memory`` that allows reads and blocks all writes."""

    def __init__(self, memory: Any, guard: "LiveGuardEnv") -> None:
        self._memory = memory
        self._guard = guard

    @property
    def blocks(self) -> Mapping[int, Any]:
        return _ReadOnlyBlocks(self._memory.blocks, self._guard)

    def assign(self, *args: Any, **kwargs: Any) -> None:
        self._guard._violation("data.memory.assign")

    def write(self, *args: Any, **kwargs: Any) -> None:
        self._guard._violation("data.memory.write")

    def set_value(self, *args: Any, **kwargs: Any) -> None:
        self._guard._violation("data.memory.set_value")

    def __setitem__(self, key: Any, value: Any) -> None:
        self._guard._violation("data.memory.__setitem__")

    def __getattr__(self, name: str) -> Any:
        return getattr(self._memory, name)


class _LiveGuardData:
    """Proxy around ``env.data`` that forwards RAM sync/reads and blocks RAM writes."""

    def __init__(self, data: Any, guard: "LiveGuardEnv") -> None:
        self._data = data
        self._guard = guard

    @property
    def memory(self) -> _LiveGuardMemory:
        return _LiveGuardMemory(self._data.memory, self._guard)

    def update_ram(self) -> Any:
        fn = getattr(self._data, "update_ram", None)
        return fn() if callable(fn) else None

    def set_value(self, *args: Any, **kwargs: Any) -> None:
        self._guard._violation("data.set_value")

    def __getattr__(self, name: str) -> Any:
        return getattr(self._data, name)


class _LiveGuardEmulator:
    """Proxy around ``env.em`` that blocks state restoration while tracking stepped frames."""

    def __init__(self, em: Any, guard: "LiveGuardEnv") -> None:
        self._em = em
        self._guard = guard

    def set_state(self, *args: Any, **kwargs: Any) -> None:
        self._guard._violation("em.set_state")

    def restore_from(self, *args: Any, **kwargs: Any) -> None:
        self._guard._violation("em.restore_from")

    def set_value(self, *args: Any, **kwargs: Any) -> None:
        self._guard._violation("em.set_value")

    def write_ram(self, *args: Any, **kwargs: Any) -> None:
        self._guard._violation("em.write_ram")

    def step(self, *args: Any, **kwargs: Any) -> Any:
        return self._guard._timed_frame(lambda: self._em.step(*args, **kwargs), frames=1)

    def step_mask(self, *args: Any, **kwargs: Any) -> Any:
        return self._guard._timed_frame(lambda: self._em.step_mask(*args, **kwargs), frames=1)

    def run_cycle(self, masks_ptr: Any, cycle_len: int, frames: int) -> Any:
        return self._guard._timed_frame(
            lambda: self._em.run_cycle(masks_ptr, cycle_len, frames),
            frames=max(0, int(frames)),
        )

    def __getattr__(self, name: str) -> Any:
        return getattr(self._em, name)


def _stall_bucket(ms: float) -> str:
    if ms <= 8.0:
        return "le_8ms"
    if ms <= REALTIME_FRAME_MS:
        return "8_to_16_67ms"
    if ms <= 50.0:
        return "16_67_to_50ms"
    if ms <= 200.0:
        return "50_to_200ms"
    return "gt_200ms"


def _empty_stall_histogram() -> dict[str, int]:
    return {
        "le_8ms": 0,
        "8_to_16_67ms": 0,
        "16_67_to_50ms": 0,
        "50_to_200ms": 0,
        "gt_200ms": 0,
    }


class LiveGuardEnv:
    """Strict live-mode emulator wrapper forbidding state restores and RAM writes.

    Counts committed ``step()`` calls, tracks per-frame wall-clock latency
    (``max_frame_stall_ms``, ``dropped_realtime_frames``, ``stall_histogram``),
    and optionally paces frames to true 60 Hz (``pace_realtime=True``).
    """

    def __init__(
        self,
        env: Any,
        *,
        clock: Callable[[], float] | None = None,
        sleep: Callable[[float], None] | None = None,
        pace_realtime: bool = False,
        realtime_frame_ms: float = REALTIME_FRAME_MS,
    ) -> None:
        if isinstance(env, LiveGuardEnv):
            env = env._env
        self._env = env
        self._clock: Callable[[], float] = clock if clock is not None else time.perf_counter
        self._sleep: Callable[[float], None] = sleep if sleep is not None else time.sleep
        self.pace_realtime: bool = bool(pace_realtime)
        self.realtime_frame_ms: float = float(realtime_frame_ms)
        self.committed_frames: int = 0
        self.state_restores_blocked: int = 0
        self.max_frame_stall_ms: float = 0.0
        self.dropped_realtime_frames: int = 0
        self.last_frame_ms: float = 0.0
        self.stall_histogram: dict[str, int] = _empty_stall_histogram()
        self.stall_overruns: list[dict[str, Any]] = []
        self.paced_sleep_s: float = 0.0
        self._last_frame_ts: float | None = None
        self._step_max_frame_stall_ms: float = 0.0
        self._step_dropped_realtime_frames: int = 0
        self._step_start_frames: int = 0
        self._timing_suspended_depth: int = 0
        self._suspend_start_ts: float | None = None
        self.suspended_wall_s: float = 0.0
        self._em_proxy = _LiveGuardEmulator(env.em, self) if hasattr(env, "em") else None
        self._data_proxy = _LiveGuardData(env.data, self) if hasattr(env, "data") else None
        self.gc_frozen_objects: int = 0
        self._post_setup_heap_frozen: bool = False
        if self.pace_realtime:
            self.freeze_heap()

    def freeze_heap(self) -> int:
        """Move setup-time objects (logic index, ROM data) out of cyclic GC before the frame loop.

        A full gen-2 collection over ~280k tracked setup objects takes ~175 ms, which would drop
        ~10 frames whenever it fires mid-run. Freezing them keeps later collections small.
        """
        gc.collect()
        gc.freeze()
        self.gc_frozen_objects = gc.get_freeze_count()
        return self.gc_frozen_objects

    def _violation(self, op: str) -> None:
        self.state_restores_blocked += 1
        raise LiveRestoreViolation(f"LiveGuardEnv: {op}() is forbidden in --live mode")

    def pause_timing(self) -> None:
        """Pause inter-frame stall timing during non-gameplay offline I/O (e.g. tape save)."""
        if self._timing_suspended_depth == 0:
            self._suspend_start_ts = self._clock()
        self._timing_suspended_depth += 1

    def resume_timing(self) -> None:
        """Resume inter-frame stall timing, excluding the paused interval from cadence."""
        if self._timing_suspended_depth <= 0:
            return
        self._timing_suspended_depth -= 1
        if self._timing_suspended_depth == 0 and self._suspend_start_ts is not None:
            paused_s = max(0.0, self._clock() - self._suspend_start_ts)
            self.suspended_wall_s += paused_s
            if self._last_frame_ts is not None:
                self._last_frame_ts += paused_s
            self._suspend_start_ts = None

    @contextmanager
    def suspend_timing(self) -> Iterator[None]:
        """Context manager excluding offline debug/tape I/O from ``max_frame_stall_ms``."""
        self.pause_timing()
        try:
            yield
        finally:
            self.resume_timing()

    def _timed_frame(self, fn: Callable[[], Any], *, frames: int = 1) -> Any:
        t0 = self._clock()
        out = fn()
        t1 = self._clock()
        if frames > 0:
            step_ms = max(0.0, (t1 - t0) * 1000.0)
            if self._last_frame_ts is not None and self._timing_suspended_depth == 0:
                cadence_ms = max(0.0, (t1 - self._last_frame_ts) * 1000.0)
                frame_ms = max(step_ms, cadence_ms)
            else:
                frame_ms = step_ms
            per_frame_ms = frame_ms / frames if frames > 1 else frame_ms
            self.committed_frames += frames
            self.last_frame_ms = frame_ms
            self.stall_histogram[_stall_bucket(per_frame_ms)] += frames
            if frame_ms > self.max_frame_stall_ms:
                self.max_frame_stall_ms = frame_ms
            if frame_ms > self._step_max_frame_stall_ms:
                self._step_max_frame_stall_ms = frame_ms
            if per_frame_ms > self.realtime_frame_ms:
                self.dropped_realtime_frames += frames
                self._step_dropped_realtime_frames += frames
                if len(self.stall_overruns) < 16:
                    self.stall_overruns.append(
                        {
                            "frame": self.committed_frames,
                            "frame_ms": round(frame_ms, 3),
                            "step_ms": round(step_ms, 3),
                        }
                    )

            if self.pace_realtime and self._timing_suspended_depth == 0:
                target_period_s = frames / FPS_NOMINAL
                base_ts = self._last_frame_ts if self._last_frame_ts is not None else t0
                due_ts = base_ts + target_period_s
                rem_s = due_ts - t1
                if rem_s > 0.0:
                    self._sleep(rem_s)
                    self.paced_sleep_s += rem_s
                    self._last_frame_ts = due_ts
                else:
                    self._last_frame_ts = t1
            else:
                self._last_frame_ts = t1
        return out

    def realtime_report(self) -> dict[str, Any]:
        """Return a structured real-time cadence report (T4)."""
        return {
            "committed_frames": self.committed_frames,
            "dropped_realtime_frames": self.dropped_realtime_frames,
            "max_frame_stall_ms": round(self.max_frame_stall_ms, 3),
            "pace_realtime": self.pace_realtime,
            "paced_sleep_s": round(self.paced_sleep_s, 4),
            "stall_histogram": dict(self.stall_histogram),
            "stall_overruns": list(self.stall_overruns),
            "gc_frozen_objects": self.gc_frozen_objects,
        }

    def begin_step_metrics(self) -> None:
        """Reset per-step latency counters while keeping continuous frame cadence."""
        # Freeze setup-time objects (e.g. RoomLogicIndex + SpoilerGuide allocated after
        # LiveGuardEnv construction) right before the very first live frame so gen-2 GC
        # cannot stall the frame loop mid-run (both paced and unpaced --live modes).
        if (
            not self._post_setup_heap_frozen
            and self.committed_frames == 0
            and self._last_frame_ts is None
            and self._clock is time.perf_counter
        ):
            self.freeze_heap()
            self._post_setup_heap_frozen = True
        self._step_max_frame_stall_ms = 0.0
        self._step_dropped_realtime_frames = 0
        self._step_start_frames = self.committed_frames

    @property
    def step_max_frame_stall_ms(self) -> float:
        return self._step_max_frame_stall_ms

    @property
    def step_dropped_realtime_frames(self) -> int:
        return self._step_dropped_realtime_frames

    @property
    def step_committed_frames(self) -> int:
        return max(0, self.committed_frames - self._step_start_frames)

    @property
    def em(self) -> Any:
        if self._em_proxy is None:
            raise AttributeError("underlying env has no 'em' attribute")
        return self._em_proxy

    @property
    def data(self) -> Any:
        if self._data_proxy is None:
            raise AttributeError("underlying env has no 'data' attribute")
        return self._data_proxy

    @property
    def wram(self) -> Any:
        raw = getattr(self._env, "wram")
        return _ReadOnlyWramView(raw)

    def step(self, action: Any) -> Any:
        return self._timed_frame(lambda: self._env.step(action), frames=1)

    def reset(self, *args: Any, **kwargs: Any) -> Any:
        self._last_frame_ts = None
        return self._env.reset(*args, **kwargs)

    def get_ram(self) -> Any:
        return self._env.get_ram()

    def get_state(self) -> bytes:
        return self._env.get_state()

    def set_state(self, *args: Any, **kwargs: Any) -> None:
        self._violation("env.set_state")

    def restore_from(self, *args: Any, **kwargs: Any) -> None:
        self._violation("env.restore_from")

    def set_value(self, *args: Any, **kwargs: Any) -> None:
        self._violation("env.set_value")

    def write_ram(self, *args: Any, **kwargs: Any) -> None:
        self._violation("env.write_ram")

    def close(self) -> Any:
        fn = getattr(self._env, "close", None)
        return fn() if callable(fn) else None

    def __getattr__(self, name: str) -> Any:
        return getattr(self._env, name)


def is_live_guarded_env(env: Any) -> bool:
    """Return True when ``env`` is wrapped in :class:`LiveGuardEnv`."""
    return isinstance(env, LiveGuardEnv)


@dataclass
class StepCostTelemetry:
    """Per-step execution cost breakdown separating live control from offline search."""

    controller_wall_s: float = 0.0
    search_wall_s: float = 0.0
    simulated_frames: int = 0
    state_restores: int = 0
    committed_frames: int = 0
    recovery_attempts: int = 0
    recovery_succeeded: bool = False
    max_frame_stall_ms: float = 0.0

    @property
    def total_wall_s(self) -> float:
        return self.controller_wall_s + self.search_wall_s

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class FailureDiagnostic:
    """Structured failure diagnostic emitted on every unsuccessful Map Rando step."""

    room_id: int
    room_name: str
    from_node: int | None
    to_node: int | None
    inventory: dict[str, Any]
    energy: int
    intended_strat: str
    attempted_controller: str
    failure_class: str
    search_wall_s: float = 0.0
    recovery_attempted: bool = False
    recovery_succeeded: bool = False
    detail: str = ""
    seed: str = ""
    frame: int | None = None
    tape_boundary: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@runtime_checkable
class Skill(Protocol):
    """Continuous non-blocking skill contract for real-time (~60 Hz) Map Rando execution."""

    def applicable(self, obs: Any, goal: Any) -> bool:
        """Return True when this skill can execute from ``obs`` toward ``goal``."""
        ...

    def next_action(self, obs: Any, goal: Any) -> np.ndarray:
        """Compute one SNES-12 action for the current live frame without blocking."""
        ...

    def succeeded(self, obs: Any, goal: Any) -> bool:
        """Return True once the observable postcondition for ``goal`` holds."""
        ...

    def stalled(self, obs: Any, goal: Any) -> bool:
        """Return True when the skill has stalled and should invoke recovery or hand off."""
        ...

    def recover(self, obs: Any, goal: Any) -> np.ndarray | bool | None:
        """Perform non-rewinding live recovery (action, success flag, or reset signal)."""
        ...


def classify_failure(detail: str, *, action_kind: str = "") -> str:
    """Map a runner step failure detail string onto a canonical failure class."""
    d = (detail or "").strip().lower()
    if not d:
        return f"{action_kind}_failed" if action_kind else "unknown_failure"
    if "live_restore" in d or "liverestoreviolation" in d:
        return "live_restore_violation"
    if "deadline" in d or "timeout" in d:
        return "timeout_or_deadline"
    if "walljump" in d or "wall_jump" in d:
        return "walljump_failed"
    if "no_grid_path" in d or "no_path" in d:
        return "no_grid_path"
    if "wrong_exit" in d or "wrong_door" in d:
        return "wrong_exit"
    if "accidental_room_change" in d:
        return "accidental_room_change"
    if "door_no_room_change" in d or "door_transition" in d or "gray_door" in d:
        return "door_transition_failed"
    if "elevator" in d:
        return "elevator_failed"
    if "item_not_collected" in d or "item_plm_missing" in d:
        return "item_pickup_failed"
    if "boss" in d or action_kind == "boss":
        return "boss_failed"
    if "room_clear" in d or "room_not_cleared" in d or action_kind == "room_clear":
        return "room_clear_failed"
    if "refill" in d or action_kind == "intra_refill":
        return "refill_failed"
    if "tube" in d or action_kind == "break_tube":
        return "break_tube_failed"
    if "live_reactive" in d or "stalled" in d or "damage_abort" in d:
        return "reactive_nav_failed"
    if "no_hit" in d or "beam" in d:
        return "beam_search_no_hit"
    if "missing" in d:
        return "missing_target_geometry"
    if "unsupported" in d:
        return "unsupported_step_kind"
    return d.split(":", 1)[0]


def build_failure_diagnostic(
    *,
    room_id: int,
    room_name: str,
    from_node: int | None,
    to_node: int | None,
    inventory: dict[str, Any],
    energy: int,
    intended_strat: str,
    attempted_controller: str,
    detail: str,
    action_kind: str = "",
    search_wall_s: float = 0.0,
    recovery_attempted: bool = False,
    recovery_succeeded: bool = False,
    seed: str = "",
    frame: int | None = None,
    tape_boundary: int | None = None,
) -> FailureDiagnostic:
    """Create a populated :class:`FailureDiagnostic` for a failed step."""
    return FailureDiagnostic(
        room_id=int(room_id),
        room_name=str(room_name),
        from_node=from_node,
        to_node=to_node,
        inventory=dict(inventory),
        energy=int(energy),
        intended_strat=intended_strat or action_kind,
        attempted_controller=attempted_controller or "unknown",
        failure_class=classify_failure(detail, action_kind=action_kind),
        search_wall_s=round(float(search_wall_s), 4),
        recovery_attempted=bool(recovery_attempted),
        recovery_succeeded=bool(recovery_succeeded),
        detail=str(detail),
        seed=str(seed),
        frame=int(frame) if frame is not None else None,
        tape_boundary=int(tape_boundary) if tape_boundary is not None else None,
    )


def estimate_beam_simulated_frames(spec: Any, hits: Sequence[Any]) -> int:
    """Conservatively estimate frames simulated by a :func:`beam.beam_search` call."""
    if hits:
        first_feat = getattr(hits[0], "features", None)
        if isinstance(first_feat, Mapping) and "simulated_frames" in first_feat:
            return max(0, int(first_feat["simulated_frames"]))
    chunk = max(1, int(getattr(spec, "chunk", 3)))
    width = max(1, int(getattr(spec, "width", 1)))
    n_chords = max(1, len(getattr(spec, "chords", ())))
    max_frames = max(chunk, int(getattr(spec, "max_frames", chunk)))
    extra = max(0, int(getattr(spec, "extra_frames", 0)))
    stall_depths = int(getattr(spec, "stall_depths", 0))
    if hits:
        hit_frames = max(chunk, int(getattr(hits[0], "frames", chunk)))
        depths = max(1, min(max_frames, hit_frames + extra) // chunk)
    else:
        max_depths = max(1, max_frames // chunk)
        depths = min(max_depths, stall_depths) if stall_depths > 0 else max_depths
    frontier = 1
    total = 0
    for _ in range(depths):
        total += frontier * n_chords * chunk
        if frontier < width:
            frontier = min(width, frontier * n_chords)
    return int(total)


def _field(step: Any, name: str, default: Any = None) -> Any:
    if isinstance(step, Mapping):
        return step.get(name, default)
    return getattr(step, name, default)


def summarize_execution_costs(
    steps: Sequence[Any],
    *,
    live_mode: bool,
) -> dict[str, Any]:
    """Aggregate execution cost metrics across step records or telemetry entries."""
    controller_wall_s = 0.0
    search_wall_s = 0.0
    simulated_frames = 0
    state_restores = 0
    committed_frames = 0
    total_wall_s = 0.0
    max_step_wall_s = 0.0
    max_frame_stall_ms = 0.0
    dropped_realtime_frames = 0
    stalled_steps = 0
    step_stall_histogram = _empty_stall_histogram()
    recovery_attempts = 0
    recovery_succeeded = 0
    unrecoverable_failures = 0

    for step in steps:
        ctrl = max(0.0, float(_field(step, "controller_wall_s", 0.0) or 0.0))
        srch = max(0.0, float(_field(step, "search_wall_s", 0.0) or 0.0))
        raw_wall = _field(step, "wall_s", None)
        step_wall = (
            max(0.0, float(raw_wall))
            if raw_wall is not None and float(raw_wall) > 0.0
            else (ctrl + srch)
        )
        if ctrl == 0.0 and srch == 0.0 and step_wall > 0.0:
            ctrl = step_wall
        elif step_wall < ctrl + srch:
            step_wall = ctrl + srch

        sim_f = max(0, int(_field(step, "simulated_frames", 0) or 0))
        restores = max(0, int(_field(step, "state_restores", 0) or 0))
        rec_att = max(0, int(_field(step, "recovery_attempts", 0) or 0))
        rec_ok = bool(_field(step, "recovery_succeeded", False))
        stall_ms = max(0.0, float(_field(step, "max_frame_stall_ms", 0.0) or 0.0))
        step_dropped = max(0, int(_field(step, "dropped_realtime_frames", 0) or 0))
        success = _field(step, "success", True)

        explicit_committed = _field(step, "committed_frames", None)
        if explicit_committed is not None:
            step_committed = max(0, int(explicit_committed))
        else:
            raw_frames = max(0, int(_field(step, "frames", 0) or 0))
            if success or live_mode or restores == 0:
                step_committed = raw_frames
            else:
                step_committed = 0

        controller_wall_s += ctrl
        search_wall_s += srch
        simulated_frames += sim_f
        state_restores += restores
        committed_frames += step_committed
        total_wall_s += step_wall
        if step_wall > max_step_wall_s:
            max_step_wall_s = step_wall
        if stall_ms > max_frame_stall_ms:
            max_frame_stall_ms = stall_ms
        if stall_ms > REALTIME_FRAME_MS:
            stalled_steps += 1
        step_stall_histogram[_stall_bucket(stall_ms)] += 1
        dropped_realtime_frames += step_dropped
        recovery_attempts += rec_att
        if rec_ok:
            recovery_succeeded += 1
        if success is False and not rec_ok:
            unrecoverable_failures += 1

    gameplay_s = committed_frames / FPS_NOMINAL
    if total_wall_s > 0.0:
        realtime_ratio = gameplay_s / total_wall_s
    elif committed_frames > 0:
        realtime_ratio = 1.0
    else:
        realtime_ratio = 0.0

    live_compliant = bool(
        live_mode
        and state_restores == 0
        and search_wall_s == 0.0
        and simulated_frames == 0
        and dropped_realtime_frames == 0
        and max_frame_stall_ms <= REALTIME_FRAME_MS
        and (committed_frames == 0 or realtime_ratio >= 0.95)
    )

    return {
        "controller_wall_s": round(controller_wall_s, 4),
        "search_wall_s": round(search_wall_s, 4),
        "simulated_frames": int(simulated_frames),
        "state_restores": int(state_restores),
        "committed_frames": int(committed_frames),
        "gameplay_s": round(gameplay_s, 4),
        "total_wall_s": round(total_wall_s, 4),
        "realtime_ratio": round(realtime_ratio, 4),
        "max_step_wall_s": round(max_step_wall_s, 4),
        "max_frame_stall_ms": round(max_frame_stall_ms, 3),
        "dropped_realtime_frames": int(dropped_realtime_frames),
        "stalled_steps": int(stalled_steps),
        "step_stall_histogram": step_stall_histogram,
        "recovery_attempts": int(recovery_attempts),
        "recovery_succeeded": int(recovery_succeeded),
        "unrecoverable_failures": int(unrecoverable_failures),
        "live_compliant": live_compliant,
    }


# ---------------------------------------------------------------------------
# General restore-free live recovery controller (Priority #7)
# ---------------------------------------------------------------------------

_MORPH_MOVEMENT_TYPES: frozenset[int] = frozenset({0x04, 0x07, 0x08, 0x11, 0x12, 0x13})
_SOLID_CLIPS: frozenset[int] = frozenset({0x8, 0xA, 0xE})


@dataclass(frozen=True)
class LiveRecoveryResult:
    """Outcome of one restore-free live recovery maneuver."""

    attempted: bool
    succeeded: bool
    mode: str
    frames: int
    start_px: tuple[int, int]
    end_px: tuple[int, int]
    displacement_px: float
    detail: str


def _is_morphed_state(st: Any) -> bool:
    pose = int(getattr(st, "pose", 0))
    mtype = int(getattr(st, "movement_type", 0))
    return is_morph(pose) or mtype in _MORPH_MOVEMENT_TYPES


def _is_low_state(st: Any) -> bool:
    pose = int(getattr(st, "pose", 0))
    return _is_morphed_state(st) or pose in CROUCH_POSES


def _probe_local_geometry(
    env: Any, samus_px: tuple[int, int], *, clipdata: Any | None = None
) -> tuple[bool, bool, bool, bool]:
    """Return ``(solid_left, solid_right, solid_above, breakable_adj)`` from live clipdata."""
    if clipdata is not None:
        cd = clipdata
    else:
        try:
            cd = ram.read_room_clipdata(env)
        except Exception:
            return False, False, False, False
    if cd.clip.size == 0 or cd.width <= 0 or cd.height <= 0:
        return False, False, False, False
    bx = max(0, min(cd.width - 1, int(samus_px[0]) // 16))
    by = max(0, min(cd.height - 1, int(samus_px[1]) // 16))

    def _tile(tx: int, ty: int) -> int:
        if 0 <= tx < cd.width and 0 <= ty < cd.height:
            return int(cd.clip[ty, tx])
        return 0x8

    solid_left = _tile(bx - 1, by) in _SOLID_CLIPS
    solid_right = _tile(bx + 1, by) in _SOLID_CLIPS
    solid_above = _tile(bx, by - 1) in _SOLID_CLIPS
    breakable_adj = any(
        _tile(nx, ny) in (0xC, 0xF)
        for nx, ny in ((bx - 1, by), (bx + 1, by), (bx, by - 1), (bx, by + 1))
    )
    return solid_left, solid_right, solid_above, breakable_adj


def _classify_recovery_mode(
    st: Any,
    *,
    target_px: tuple[int, int],
    caps: Any,
    last_stop_reason: str,
    water_room: bool,
    solid_left: bool,
    solid_right: bool,
    solid_above: bool,
) -> str:
    """Identify the active stall/disturbance mode from live state and room geometry."""
    reason = (last_stop_reason or "").strip().lower()
    knockback = int(getattr(st, "knockback_timer", 0))
    invinc = int(getattr(st, "invincibility_timer", 0))
    if "damage" in reason or knockback > 0 or invinc > 24:
        return "enemy_knockback"
    if _is_morphed_state(st):
        return "morphed_tunnel" if solid_above else "morphed_stuck"
    sy = int(getattr(st, "samus_y", 0))
    ty = int(target_px[1])
    has_gravity = bool(getattr(caps, "gravity", False))
    if water_room and not has_gravity and ty < sy - 24:
        return "underwater_pit"
    if ty < sy - 28:
        return "missed_elevated_ledge"
    if solid_left or solid_right:
        return "stalled_in_corner"
    return "general_reposition"


def run_live_recovery_maneuver(
    session: Any,
    *,
    target_px: tuple[int, int],
    caps: Any,
    last_stop_reason: str = "stalled",
    max_frames: int = 120,
    water_room: bool = False,
    deadline: float | None = None,
) -> LiveRecoveryResult:
    """Execute a short, restore-free live recovery maneuver from a stalled/disturbed pose.

    Never calls ``set_state`` or mutates RAM. Re-establishes upright posture, clears
    corners/pits/water via walk-back + jump or Space Jump lift-out, and hands control
    back to the navigator from Samus's real live position.
    """
    st0 = session.sync_state() if hasattr(session, "sync_state") else session.state
    start_room = int(st0.room_id)
    start_px = (int(st0.samus_x), int(st0.samus_y))
    if int(st0.health) <= 0 or bool(getattr(st0, "dead", False)):
        return LiveRecoveryResult(
            attempted=False, succeeded=False, mode="dead", frames=0,
            start_px=start_px, end_px=start_px, displacement_px=0.0, detail="samus_died",
        )
    if max_frames <= 0 or (deadline is not None and time.monotonic() >= deadline):
        return LiveRecoveryResult(
            attempted=False, succeeded=False, mode="skipped", frames=0,
            start_px=start_px, end_px=start_px, displacement_px=0.0, detail="budget_exhausted",
        )

    env = getattr(session, "env", None)
    solid_left, solid_right, solid_above, breakable_adj = _probe_local_geometry(env, start_px)
    mode = _classify_recovery_mode(
        st0,
        target_px=target_px,
        caps=caps,
        last_stop_reason=last_stop_reason,
        water_room=water_room,
        solid_left=solid_left,
        solid_right=solid_right,
        solid_above=solid_above,
    )

    was_morphed = _is_morphed_state(st0)
    has_space_jump = bool(getattr(caps, "space_jump", False))
    has_bombs = bool(getattr(caps, "bombs", False))
    tx, ty = int(target_px[0]), int(target_px[1])
    toward_dir = "RIGHT" if tx >= start_px[0] else "LEFT"
    if solid_right and not solid_left:
        away_dir = "LEFT"
    elif solid_left and not solid_right:
        away_dir = "RIGHT"
    else:
        away_dir = "LEFT" if toward_dir == "RIGHT" else "RIGHT"

    frames = 0
    prev_a = False

    def _stop_now() -> str | None:
        if deadline is not None and time.monotonic() >= deadline:
            return "deadline_exceeded"
        cur = session.state
        if int(cur.health) <= 0 or bool(getattr(cur, "dead", False)):
            return "samus_died"
        if int(cur.room_id) != start_room:
            return "room_changed"
        return None

    def _step_btns(*names: str, reason: str = "live_recovery") -> str | None:
        nonlocal frames
        if frames >= max_frames:
            return "frame_cap"
        stop = _stop_now()
        if stop is not None:
            return stop
        act = buttons(*names) if names else idle_action()
        session.step(act, reason)
        frames += 1
        return _stop_now()

    abort_reason: str | None = None

    if mode == "enemy_knockback":
        # Settle out of knockback, unmorph if needed, then lift/step clear of the threat.
        for i in range(min(24, max_frames)):
            cur = session.state
            if int(getattr(cur, "knockback_timer", 0)) == 0 and int(cur.vertical_direction) == 0:
                break
            abort_reason = _step_btns(away_dir, reason="live_rec_knockback")
            if abort_reason is not None:
                break
        if abort_reason is None and _is_low_state(session.state):
            for i in range(min(18, max_frames - frames)):
                if not _is_low_state(session.state):
                    break
                abort_reason = _step_btns(*(("UP",) if i % 2 == 0 else ()), reason="live_rec_stand")
                if abort_reason is not None:
                    break
        if abort_reason is None and frames < max_frames:
            for i in range(min(48, max_frames - frames)):
                cur = session.state
                if has_space_jump:
                    want_a = space_jump_want_a(cur, prev_a, fall_speed=1, cut_vy=2)
                    btns = [away_dir] + (["A"] if want_a else [])
                    prev_a = want_a
                else:
                    btns = [away_dir, "A"] if i < 14 else [away_dir]
                abort_reason = _step_btns(*btns, reason="live_rec_disengage")
                if abort_reason is not None or int(session.state.samus_y) <= start_px[1] - 40:
                    break

    elif mode in ("morphed_stuck", "morphed_tunnel"):
        # If overhead is blocked, roll out toward open space (or bomb adjacent 0xF) before unmorphing.
        if mode == "morphed_tunnel":
            try:
                tunnel_cd = ram.read_room_clipdata(env)
            except Exception:
                tunnel_cd = None
            for i in range(min(42, max_frames)):
                cur = session.state
                if i > 0 and has_bombs and i % 12 == 0:
                    try:
                        tunnel_cd = ram.read_room_clipdata(env)
                    except Exception:
                        pass
                _, _, ceil_blocked, brk = _probe_local_geometry(
                    env, (int(cur.samus_x), int(cur.samus_y)), clipdata=tunnel_cd
                )
                if not ceil_blocked:
                    break
                if brk and has_bombs and i % 18 == 0:
                    abort_reason = _step_btns("X", reason="live_rec_morph_bomb")
                else:
                    abort_reason = _step_btns(away_dir, reason="live_rec_morph_roll")
                if abort_reason is not None:
                    break
        if abort_reason is None:
            for i in range(min(28, max_frames - frames)):
                if not _is_low_state(session.state):
                    break
                abort_reason = _step_btns(*(("UP",) if i % 2 == 0 else ()), reason="live_rec_unmorph")
                if abort_reason is not None:
                    break
        if abort_reason is None and not _is_low_state(session.state) and frames < max_frames:
            # Small clearing hop toward open side to re-establish launch footing.
            for i in range(min(24, max_frames - frames)):
                btns = [away_dir, "A"] if i < 10 else [away_dir]
                abort_reason = _step_btns(*btns, reason="live_rec_post_unmorph")
                if abort_reason is not None:
                    break

    elif mode in ("underwater_pit", "missed_elevated_ledge"):
        # Unmorph if needed, clear blocking overhang, then lift out (Space Jump or run-up jump).
        if _is_low_state(session.state):
            for i in range(min(20, max_frames - frames)):
                if not _is_low_state(session.state):
                    break
                abort_reason = _step_btns(*(("UP",) if i % 2 == 0 else ()), reason="live_rec_stand_pit")
                if abort_reason is not None:
                    break
        if abort_reason is None:
            backoff_n = 16 if (solid_left or solid_right) else 10
            for _ in range(min(backoff_n, max_frames - frames)):
                abort_reason = _step_btns(away_dir, reason="live_rec_pit_backoff")
                if abort_reason is not None:
                    break
        if abort_reason is None:
            lift_budget = max_frames - frames
            for i in range(lift_budget):
                cur = session.state
                if int(cur.samus_y) <= start_px[1] - 48 and int(cur.vertical_direction) == 0:
                    break
                steer = away_dir if i < 18 else toward_dir
                if has_space_jump:
                    if int(cur.vertical_direction) == 0:
                        want_a = (i % 4) < 2
                    else:
                        want_a = space_jump_want_a(cur, prev_a, fall_speed=1, cut_vy=2)
                    btns = [steer] + (["A"] if want_a else [])
                    prev_a = want_a
                else:
                    # Full high jump with brief re-jump pulse if grounded again.
                    btns = [steer, "B", "A"] if (i % 34) < 18 else [steer]
                abort_reason = _step_btns(*btns, reason="live_rec_pit_lift")
                if abort_reason is not None:
                    break

    else:
        # Stalled in corner / general reposition: stand up, back off wall, short hop, re-settle.
        if _is_low_state(session.state):
            for i in range(min(20, max_frames - frames)):
                if not _is_low_state(session.state):
                    break
                abort_reason = _step_btns(*(("UP",) if i % 2 == 0 else ()), reason="live_rec_corner_stand")
                if abort_reason is not None:
                    break
        if abort_reason is None:
            for _ in range(min(22, max_frames - frames)):
                abort_reason = _step_btns(away_dir, "B", reason="live_rec_corner_backoff")
                if abort_reason is not None:
                    break
        if abort_reason is None:
            for i in range(min(36, max_frames - frames)):
                cur = session.state
                if has_space_jump and ty < int(cur.samus_y) - 16:
                    want_a = space_jump_want_a(cur, prev_a, fall_speed=1, cut_vy=2)
                    btns = [toward_dir] + (["A"] if want_a else [])
                    prev_a = want_a
                else:
                    btns = [toward_dir, "A"] if i < 14 else [toward_dir]
                abort_reason = _step_btns(*btns, reason="live_rec_corner_hop")
                if abort_reason is not None:
                    break

    end_st = session.sync_state() if hasattr(session, "sync_state") else session.state
    end_px = (int(end_st.samus_x), int(end_st.samus_y))
    disp = math.hypot(end_px[0] - start_px[0], end_px[1] - start_px[1])
    gained_y = start_px[1] - end_px[1]

    if abort_reason == "samus_died" or int(end_st.health) <= 0 or bool(getattr(end_st, "dead", False)):
        return LiveRecoveryResult(
            attempted=True, succeeded=False, mode=mode, frames=frames,
            start_px=start_px, end_px=end_px, displacement_px=round(disp, 2), detail="samus_died",
        )
    if abort_reason == "room_changed" or int(end_st.room_id) != start_room:
        return LiveRecoveryResult(
            attempted=True, succeeded=True, mode=mode, frames=frames,
            start_px=start_px, end_px=end_px, displacement_px=round(disp, 2), detail="room_changed",
        )
    if abort_reason == "deadline_exceeded":
        return LiveRecoveryResult(
            attempted=True, succeeded=False, mode=mode, frames=frames,
            start_px=start_px, end_px=end_px, displacement_px=round(disp, 2), detail="deadline_exceeded",
        )

    unmorphed = was_morphed and not _is_morphed_state(end_st)
    knockback_cleared = (mode == "enemy_knockback") and int(getattr(end_st, "knockback_timer", 0)) == 0
    repositioned = disp >= 12.0 or gained_y >= 16 or unmorphed or knockback_cleared
    return LiveRecoveryResult(
        attempted=True,
        succeeded=bool(repositioned),
        mode=mode,
        frames=frames,
        start_px=start_px,
        end_px=end_px,
        displacement_px=round(disp, 2),
        detail="repositioned" if repositioned else "no_displacement",
    )


__all__ = [
    "FPS_NOMINAL",
    "FailureDiagnostic",
    "LiveGuardEnv",
    "LiveRecoveryResult",
    "LiveRestoreViolation",
    "REALTIME_FRAME_MS",
    "Skill",
    "StepCostTelemetry",
    "build_failure_diagnostic",
    "classify_failure",
    "estimate_beam_simulated_frames",
    "is_live_guarded_env",
    "run_live_recovery_maneuver",
    "summarize_execution_costs",
]
