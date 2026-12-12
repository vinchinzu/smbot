"""Persistent spawn worker pool for rollout searches.

Spawning 28 Python workers + loading the ROM costs ~1.5-2.0s per search; over
a 200-room PRKD build or batch factory sweep that adds 5+ minutes of pure
startup overhead. :class:`SearchPool` keeps one ``spawn`` pool alive per
``(factory_key, jobs)`` for the lifetime of the process and passes per-search
configuration through a tiny shared-memory file (``/dev/shm``) read once per
worker per search.

Set ``FASTCORE_PERSIST_POOL=0`` to disable reuse (always spawn a fresh pool).
"""

from __future__ import annotations

import atexit
import multiprocessing
import os
import pickle
import tempfile
from pathlib import Path
from typing import Any, Callable

_WORKER: dict[str, Any] = {}
_POOLS: dict[tuple[Any, int], Any] = {}
_CTX_SEQ = 0


def _shm_root() -> Path:
    return Path("/dev/shm") if Path("/dev/shm").is_dir() else Path(tempfile.gettempdir())


def _worker_init(env_factory: Callable[[], Any]) -> None:
    env = env_factory()
    env.reset()
    _WORKER.clear()
    _WORKER["env"] = env
    _WORKER["ctx_id"] = -1
    _WORKER["ctx"] = None


def worker_env() -> Any:
    """The persistent search emulator owned by this worker process."""
    return _WORKER["env"]


def worker_ctx(ctx_id: int, ctx_path: str, build_fn: Callable[[Any], Any] | None = None) -> Any:
    """Return this search's cached per-worker context, loading it once from ``ctx_path``."""
    if _WORKER.get("ctx_id") != ctx_id:
        data = pickle.loads(Path(ctx_path).read_bytes())
        _WORKER["ctx"] = build_fn(data) if build_fn is not None else data
        _WORKER["ctx_id"] = ctx_id
    return _WORKER["ctx"]


def _close_pool(pool: Any) -> None:
    try:
        pool.terminate()
        pool.join()
    except Exception:
        pass


def shutdown_pools() -> None:
    """Terminate all cached worker pools (registered with ``atexit``)."""
    for pool in list(_POOLS.values()):
        _close_pool(pool)
    _POOLS.clear()


atexit.register(shutdown_pools)


def _persist_enabled() -> bool:
    return os.environ.get("FASTCORE_PERSIST_POOL", "1") != "0"


def get_pool(key: Any, jobs: int, env_factory: Callable[[], Any]) -> tuple[Any, bool]:
    """Return ``(pool, owned)``; when ``owned`` is True the caller must close it."""
    if not _persist_enabled():
        pool = multiprocessing.get_context("spawn").Pool(jobs, initializer=_worker_init, initargs=(env_factory,))
        return pool, True
    pool_key = (key, jobs)
    pool = _POOLS.get(pool_key)
    if pool is not None:
        return pool, False
    # Keep at most one active persistent pool so varying job counts never leak idle workers.
    shutdown_pools()
    pool = multiprocessing.get_context("spawn").Pool(jobs, initializer=_worker_init, initargs=(env_factory,))
    _POOLS[pool_key] = pool
    return pool, False


class SearchContext:
    """Context manager publishing one search's config in ``/dev/shm`` for persistent workers."""

    def __init__(self, payload: Any) -> None:
        global _CTX_SEQ
        _CTX_SEQ += 1
        self.ctx_id = _CTX_SEQ
        root = _shm_root()
        self.path = str(root / f"fastcore-ctx-{os.getpid()}-{self.ctx_id}.pkl")
        self._payload = payload

    def __enter__(self) -> tuple[int, str]:
        Path(self.path).write_bytes(pickle.dumps(self._payload, protocol=pickle.HIGHEST_PROTOCOL))
        return self.ctx_id, self.path

    def __exit__(self, *_exc: Any) -> None:
        try:
            os.unlink(self.path)
        except OSError:
            pass


__all__ = ["SearchContext", "get_pool", "shutdown_pools", "worker_ctx", "worker_env"]
