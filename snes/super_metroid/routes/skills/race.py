"""Race a button routine over many settings from one live snapshot.

A beam finds movement chunk by chunk; a short charge or a door shot is instead a
few numbers on a fixed routine. :func:`race` plays the routine for every setting
in worker emulators and returns the fastest one that finishes, for the caller to
replay through its session. Nothing writes RAM.
"""

from __future__ import annotations

import multiprocessing
from typing import Any, Callable

import numpy as np

from retro_harness.fastcore.pool import SearchContext, get_pool, worker_ctx, worker_env
from super_metroid.ram import SuperMetroidState, parse_env_state
from super_metroid.dev.common import SearchEnvFactory, make_search_env, rollout_jobs, state_backend
from super_metroid.routes.runtime import ControllerSession


class RolloutSession:
    """Bare session over a worker emulator, so a trial runs the route's own code."""

    def __init__(self, env: Any) -> None:
        self.env, self.frame = env, 0
        self.state = parse_env_state(env, mode="nav")

    def step(self, action: np.ndarray, reason: str) -> SuperMetroidState:
        self.env.step(action)
        self.frame += 1
        self.state = parse_env_state(self.env, frame=self.frame, mode="nav")
        return self.state


_WORKER: dict[str, Any] = {}
_ORIG_GET_CONTEXT = multiprocessing.get_context


def _env_rom_path(env: Any) -> str | None:
    from super_metroid.dev import common

    fn = getattr(common, "env_rom_path", None)
    if fn is not None:
        return fn(env)
    return getattr(env, "rom_path", None)


def _init(start: bytes, rom_path: str | None = None) -> None:
    backend = state_backend(start)
    env = (
        make_search_env(backend=backend, skip_dsp=(backend == "snes9x"))
        if rom_path is None
        else make_search_env(backend=backend, skip_dsp=(backend == "snes9x"), rom_path=rom_path)
    )
    env.reset()
    _WORKER.update(env=env, start=start)


def _resolve_worker(ctx_info: tuple[int, str] | None) -> tuple[Any, bytes]:
    if ctx_info is None:
        return _WORKER["env"], _WORKER["start"]
    return worker_env(), worker_ctx(ctx_info[0], ctx_info[1])


def _trial(task: tuple) -> int | None:
    play, job = task[0], task[1]
    ctx_info = task[2] if len(task) > 2 else None
    env, start = _resolve_worker(ctx_info)
    env.em.set_state(start)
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
    use_rom = rom_path if rom_path is not None else _env_rom_path(session.env)
    backend = state_backend(start)
    n_jobs = rollout_jobs(backend)
    if multiprocessing.get_context is not _ORIG_GET_CONTEXT:
        context = multiprocessing.get_context("spawn")
        with context.Pool(n_jobs, _init, (start, use_rom)) as pool:
            frames = pool.map(_trial, [(play, job) for job in jobs])
    else:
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
    fn, job = task[0], task[1]
    ctx_info = task[2] if len(task) > 2 else None
    env, start = _resolve_worker(ctx_info)
    env.em.set_state(start)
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
    use_rom = rom_path if rom_path is not None else _env_rom_path(session.env)
    backend = state_backend(start)
    n_jobs = rollout_jobs(backend)
    if multiprocessing.get_context is not _ORIG_GET_CONTEXT:
        context = multiprocessing.get_context("spawn")
        with context.Pool(n_jobs, _init, (start, use_rom)) as pool:
            return pool.map(_apply, [(fn, job) for job in jobs], chunksize=1)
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
