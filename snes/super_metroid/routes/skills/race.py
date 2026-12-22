"""Race a button routine over many settings from one live snapshot.

A beam finds movement chunk by chunk; a short charge or a door shot is instead a
few numbers on a fixed routine. :func:`race` plays the routine for every setting
in worker emulators and returns the fastest one that finishes, for the caller to
replay through its session. Nothing writes RAM.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import numpy as np

from retro_harness.fastcore.pool import SearchContext, get_pool, worker_ctx, worker_env
from super_metroid.ram import SuperMetroidState, parse_env_state
from super_metroid.dev.common import SearchEnvFactory, rollout_jobs, state_backend
from super_metroid.routes.runtime import ControllerSession


class RolloutSession:
    """Bare session over a worker emulator, so a trial runs the route's own code."""

    def __init__(self, env: Any) -> None:
        self.env, self.frame = env, 0
        self.state = parse_env_state(env, mode="nav")

    def step(self, action: np.ndarray, reason: str = "") -> SuperMetroidState:
        self.env.step(action)
        self.frame += 1
        self.state = parse_env_state(self.env, frame=self.frame, mode="nav")
        return self.state


class RecordingRolloutSession(RolloutSession):
    """RolloutSession that records every stepped SNES-12 action for clean replay."""

    def __init__(self, env: Any) -> None:
        super().__init__(env)
        self.actions: list[np.ndarray] = []

    def step(self, action: np.ndarray, reason: str = "") -> SuperMetroidState:
        arr = np.asarray(action, dtype=np.int8)
        self.actions.append(arr.copy())
        return super().step(arr, reason)

    def actions_array(self) -> np.ndarray:
        if not self.actions:
            return np.zeros((0, 12), dtype=np.int8)
        return np.asarray(self.actions, dtype=np.int8)


def replay_actions(session: Any, actions: Iterable[np.ndarray], reason: str = "replay") -> None:
    """Step every recorded SNES-12 action through ``session``."""
    for act in actions:
        session.step(act, reason=reason)


@contextmanager
def rollout_env(
    session: Any,
    *,
    rom_path: str | None = None,
    env_factory: Callable[[], Any] | None = None,
) -> Iterator[tuple[Any, bytes]]:
    """Yield ``(trial_env, start_state)`` for lookahead rollouts without mutating ``session``.

    Creates a fresh search emulator when ``session.env`` is a live recording emulator
    (so the recording session is never restored). If ``trial_env`` aliases ``session.env``
    (e.g. nested inside the process-wide singleton ``FastEnv``), restores ``start_state``
    on exit so the caller's session remains intact.
    """
    live_env = session.env
    start = live_env.em.get_state()
    if env_factory is None:
        from super_metroid.dev.common import make_search_env

        use_rom = str(Path(rom_path).resolve()) if rom_path is not None else _env_rom_path(live_env)
        backend = state_backend(start)
        skip_dsp = backend == "snes9x"
        trial_env = make_search_env(backend=backend, skip_dsp=skip_dsp, rom_path=use_rom)
    else:
        trial_env = env_factory()

    try:
        yield trial_env, start
    finally:
        if trial_env is live_env:
            trial_env.em.set_state(start)
            trial_env.data.update_ram()
        else:
            close = getattr(trial_env, "close", None)
            if callable(close):
                close()


@dataclass(frozen=True)
class LineResult:
    """One completed rollout candidate from :func:`best_line`."""

    name: str
    frames: int
    score: float
    state: SuperMetroidState
    actions: np.ndarray


def _env_rom_path(env: Any) -> str | None:
    from super_metroid.dev import common

    fn = getattr(common, "env_rom_path", None)
    if fn is not None:
        return fn(env)
    p = getattr(env, "rom_path", None)
    return str(Path(p).resolve()) if p else None


def _resolve_worker(ctx_info: tuple[int, str]) -> tuple[Any, bytes]:
    return worker_env(), worker_ctx(ctx_info[0], ctx_info[1])


def _trial(task: tuple) -> int | None:
    play, job, ctx_info = task
    env, start = _resolve_worker(ctx_info)
    if env.em.set_state(start) is False:
        raise RuntimeError("race: restore failed")
    env.data.update_ram()
    session = RolloutSession(env)
    try:
        play(session, job)
    except (RuntimeError, TimeoutError):
        return None
    return session.frame


def race(
    session: ControllerSession,
    play: Callable[[Any, Any], None],
    jobs: list[Any],
    *,
    label: str,
    rom_path: str | None = None,
) -> tuple[Any, int, int]:
    """Try ``play(session, job)`` for every job in worker emulators from the live frame.

    Returns the fastest job that finished, its frame count and how many did.
    ``play`` must be a module-level function that raises ``RuntimeError`` or
    ``TimeoutError`` on a failed trial; the caller replays the winner.
    """
    start = session.env.em.get_state()
    use_rom = str(Path(rom_path).resolve()) if rom_path is not None else _env_rom_path(session.env)
    backend = state_backend(start)
    n_jobs = rollout_jobs(backend)
    skip_dsp = backend == "snes9x"
    pool, owned = get_pool(
        (backend, skip_dsp, use_rom),
        n_jobs,
        SearchEnvFactory(backend, skip_dsp=skip_dsp, rom_path=use_rom),
    )
    try:
        with SearchContext(start) as ctx_info:
            frames = pool.map(_trial, [(play, job, ctx_info) for job in jobs])
    finally:
        if owned:
            pool.close()
            pool.join()
    clears = [(n, index) for index, n in enumerate(frames) if n is not None]
    if not clears:
        raise TimeoutError(f"{label}: none of {len(jobs)} trials finished from {session.state}")
    best, index = min(clears)
    return jobs[index], best, len(clears)


def _apply(task: tuple) -> Any:
    fn, job, ctx_info = task
    env, start = _resolve_worker(ctx_info)
    if env.em.set_state(start) is False:
        raise RuntimeError("race_map: restore failed")
    env.data.update_ram()
    try:
        return fn(env, job)
    except (RuntimeError, TimeoutError):
        return None


def race_map(
    session: ControllerSession,
    fn: Callable[[Any, Any], Any],
    jobs: list[Any],
    *,
    rom_path: str | None = None,
) -> list[Any]:
    """``fn(env, job)`` for every job, each from a worker emulator restored to the live frame.

    Results come back in job order, None where ``fn`` raised ``RuntimeError`` or
    ``TimeoutError``. ``fn`` must be a module-level function; it steps ``env``
    directly, which is much cheaper than a session that parses state every frame.
    """
    start = session.env.em.get_state()
    use_rom = str(Path(rom_path).resolve()) if rom_path is not None else _env_rom_path(session.env)
    backend = state_backend(start)
    n_jobs = rollout_jobs(backend)
    skip_dsp = backend == "snes9x"
    pool, owned = get_pool(
        (backend, skip_dsp, use_rom),
        n_jobs,
        SearchEnvFactory(backend, skip_dsp=skip_dsp, rom_path=use_rom),
    )
    try:
        with SearchContext(start) as ctx_info:
            return pool.map(_apply, [(fn, job, ctx_info) for job in jobs], chunksize=1)
    finally:
        if owned:
            pool.close()
            pool.join()


def best_line(
    session: ControllerSession,
    candidates: Mapping[str, Callable[[RecordingRolloutSession], Any]]
    | Iterable[tuple[str, Callable[[RecordingRolloutSession], Any]]],
    cost: Callable[[int, SuperMetroidState, str], float] | None = None,
    *,
    label: str = "best_line",
    rom_path: str | None = None,
    replay: bool = True,
    env_factory: Callable[[], Any] | None = None,
) -> LineResult:
    """Play every candidate on a separate rollout from the live frame and replay the lowest-cost winner.

    Never restores the live ``session``: every trial runs on a fresh search emulator restored to
    ``session.env.em.get_state()``. When ``replay=True`` (default), the winning candidate's exact
    recorded button sequence is stepped through ``session`` without running a second search.
    """
    items = list(candidates.items()) if isinstance(candidates, Mapping) else list(candidates)
    if not items:
        raise ValueError(f"{label}: no candidates given")
    score_fn = cost if cost is not None else (lambda frames, _st, _name: float(frames))

    results: list[tuple[float, int, int, LineResult]] = []
    errors: list[str] = []
    with rollout_env(session, rom_path=rom_path, env_factory=env_factory) as (trial_env, start):
        for idx, (name, play) in enumerate(items):
            if trial_env.em.set_state(start) is False:
                raise RuntimeError(f"{label}: rollout restore failed for {name}")
            trial_env.data.update_ram()
            rollout = RecordingRolloutSession(trial_env)
            try:
                play(rollout)
            except (RuntimeError, TimeoutError) as exc:
                errors.append(f"{name}: {exc}")
                continue
            end_state = parse_env_state(trial_env, frame=rollout.frame, mode="full")
            score = float(score_fn(rollout.frame, end_state, name))
            res = LineResult(
                name=name,
                frames=rollout.frame,
                score=score,
                state=end_state,
                actions=rollout.actions_array(),
            )
            results.append((score, rollout.frame, idx, res))

    if not results:
        detail = "; ".join(errors[:4])
        raise TimeoutError(f"{label}: all {len(items)} candidates failed ({detail})")

    results.sort(key=lambda item: (item[0], item[1], item[2]))
    winner = results[0][3]
    summary = ", ".join(f"{r.name}={r.frames}f({r.score:.1f})" for _, _, _, r in results)
    print(f"[{label}] chose {winner.name} ({winner.frames}f) from [{summary}]", flush=True)
    if replay:
        replay_actions(session, winner.actions, reason=f"{label}:{winner.name}")
    return winner
