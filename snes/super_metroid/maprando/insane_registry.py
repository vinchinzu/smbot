"""Thin Clean dispatcher for Map Rando Insane+ skill solver modules.

Routes room/edge attempts across the 4 modular Insane+ solver packages:
- ``insane_glitch_solvers`` (`can_handle_insane_glitch` / `try_insane_glitch_solver`)
- ``insane_exotic_solvers`` (`can_handle_insane_exotic` / `try_insane_exotic_solver`)
- ``insane_speed_solvers`` (`can_handle_insane_speed` / `try_insane_speed_solver`)
- ``insane_movement_solvers`` (`can_handle_insane_movement` / `try_insane_movement_solver`)

Strict invariants:
- ZERO RAM writes (state snapshot/restore only on miss, never under ``LiveGuardEnv``).
- Resilient dynamic imports so plumbing and partial builds work cleanly before all
  4 sibling modules exist, and automatically discover each module as soon as it lands.
- Caps parallel rollout workers to ``1 <= jobs <= 4``.
"""

from __future__ import annotations

from dataclasses import dataclass
import importlib
import time
from typing import Any, Callable, Sequence

from super_metroid.maprando.live import is_live_guarded_env


@dataclass(frozen=True)
class InsaneSolverSpec:
    """Metadata describing one Insane+ solver module."""

    tag: str
    module_name: str
    can_handle_attr: str
    try_solver_attr: str


INSANE_SOLVER_SPECS: tuple[InsaneSolverSpec, ...] = (
    InsaneSolverSpec(
        tag="insane_glitch",
        module_name="super_metroid.maprando.insane_glitch_solvers",
        can_handle_attr="can_handle_insane_glitch",
        try_solver_attr="try_insane_glitch_solver",
    ),
    InsaneSolverSpec(
        tag="insane_exotic",
        module_name="super_metroid.maprando.insane_exotic_solvers",
        can_handle_attr="can_handle_insane_exotic",
        try_solver_attr="try_insane_exotic_solver",
    ),
    InsaneSolverSpec(
        tag="insane_speed",
        module_name="super_metroid.maprando.insane_speed_solvers",
        can_handle_attr="can_handle_insane_speed",
        try_solver_attr="try_insane_speed_solver",
    ),
    InsaneSolverSpec(
        tag="insane_movement",
        module_name="super_metroid.maprando.insane_movement_solvers",
        can_handle_attr="can_handle_insane_movement",
        try_solver_attr="try_insane_movement_solver",
    ),
)

_LOADED_MODULES: dict[str, Any] = {}


def _clamp_jobs(jobs: int) -> int:
    return max(1, min(4, int(jobs) if jobs else 4))


def _deadline_exceeded(deadline: float | None) -> bool:
    return deadline is not None and time.monotonic() >= float(deadline)


def load_insane_modules(
    *,
    refresh: bool = False,
    specs: Sequence[InsaneSolverSpec] = INSANE_SOLVER_SPECS,
) -> list[tuple[InsaneSolverSpec, Any]]:
    """Import and return all currently available Insane+ solver modules.

    Missing sibling modules are ignored until they exist on disk; once imported,
    modules are cached unless ``refresh=True``.
    """
    if refresh:
        _LOADED_MODULES.clear()
    loaded: list[tuple[InsaneSolverSpec, Any]] = []
    for spec in specs:
        mod = _LOADED_MODULES.get(spec.module_name)
        if mod is None:
            try:
                mod = importlib.import_module(spec.module_name)
            except ModuleNotFoundError as exc:
                if exc.name == spec.module_name:
                    continue
                raise
            _LOADED_MODULES[spec.module_name] = mod
        if callable(getattr(mod, spec.try_solver_attr, None)):
            loaded.append((spec, mod))
    return loaded


def available_insane_solvers(*, refresh: bool = False) -> tuple[str, ...]:
    """Return the tags of all currently importable Insane+ solver modules."""
    return tuple(spec.tag for spec, _ in load_insane_modules(refresh=refresh))


def _module_claims_edge(
    spec: InsaneSolverSpec,
    mod: Any,
    *,
    room_id: int,
    from_node: int | None,
    to_node: int | None,
    goal_kind: str,
    strat_names: Sequence[str],
) -> bool:
    guard = getattr(mod, spec.can_handle_attr, None)
    if not callable(guard):
        return True
    try:
        return bool(
            guard(
                int(room_id),
                from_node=from_node,
                to_node=to_node,
                goal_kind=goal_kind,
                strat_names=strat_names,
            )
        )
    except TypeError:
        return bool(
            guard(
                room_id=int(room_id),
                from_node=from_node,
                to_node=to_node,
                goal_kind=goal_kind,
                strat_names=strat_names,
            )
        )


def can_handle_insane(
    room_id: int,
    from_node: int | None = None,
    to_node: int | None = None,
    goal_kind: str = "door",
    strat_names: Sequence[str] = (),
    *,
    refresh: bool = False,
) -> bool:
    """Return True if any loaded Insane+ solver module claims this room/edge."""
    for spec, mod in load_insane_modules(refresh=refresh):
        if _module_claims_edge(
            spec,
            mod,
            room_id=room_id,
            from_node=from_node,
            to_node=to_node,
            goal_kind=goal_kind,
            strat_names=strat_names,
        ):
            return True
    return False


def iter_insane_candidates(
    session: Any,
    target_px: tuple[int, int] | None,
    *,
    room_id: int,
    from_node: int | None = None,
    to_node: int | None = None,
    goal_kind: str = "door",
    strat_names: Sequence[str] = (),
    lock_color: str | None = None,
    item_plm_slot: int | None = None,
    jobs: int = 4,
    refresh: bool = False,
) -> list[tuple[str, Callable[[float | None], tuple[bool, int, str]]]]:
    """Build ``(tag, run_with_deadline)`` callables for all matching Insane+ modules.

    Intended for direct inclusion inside ``runner._try_hard_room_solvers`` so every
    Insane+ module inherits bit-exact snapshot/restore, door/item verification,
    reactive follow-through, and ``nav_meta["tier"]`` attribution.
    """
    eff_jobs = _clamp_jobs(jobs)
    candidates: list[tuple[str, Callable[[float | None], tuple[bool, int, str]]]] = []
    for spec, mod in load_insane_modules(refresh=refresh):
        if not _module_claims_edge(
            spec,
            mod,
            room_id=room_id,
            from_node=from_node,
            to_node=to_node,
            goal_kind=goal_kind,
            strat_names=strat_names,
        ):
            continue
        solver_fn = getattr(mod, spec.try_solver_attr)

        def _make_runner(fn: Any) -> Callable[[float | None], tuple[bool, int, str]]:
            def _run(dl: float | None) -> tuple[bool, int, str]:
                return fn(
                    session,
                    target_px,
                    room_id=int(room_id),
                    from_node=from_node,
                    to_node=to_node,
                    goal_kind=goal_kind,
                    strat_names=strat_names,
                    lock_color=lock_color,
                    item_plm_slot=item_plm_slot,
                    deadline=dl,
                    jobs=eff_jobs,
                )

            return _run

        candidates.append((spec.tag, _make_runner(solver_fn)))
    return candidates


def _restore_session(session: Any, snap: bytes, frame0: int) -> None:
    env = getattr(session, "env", None)
    if env is not None and hasattr(env, "em"):
        env.em.set_state(snap)
    if getattr(session, "frames", None) is not None:
        del session.frames[frame0:]
    if hasattr(session, "frame"):
        session.frame = frame0
    if hasattr(session, "sync_state"):
        session.sync_state()


def try_insane_solvers(
    session: Any,
    target_px: tuple[int, int] | None,
    *,
    room_id: int,
    from_node: int | None = None,
    to_node: int | None = None,
    goal_kind: str = "door",
    strat_names: Sequence[str] = (),
    lock_color: str | None = None,
    item_plm_slot: int | None = None,
    deadline: float | None = None,
    jobs: int = 4,
    refresh: bool = False,
) -> tuple[bool, int, str]:
    """Run matching Insane+ solver modules sequentially with bit-exact rollback on miss.

    Returns ``(ok, frames_used, detail)``. Always skips under ``LiveGuardEnv``.
    ZERO RAM writes.
    """
    env = getattr(session, "env", None)
    if env is None or not hasattr(env, "em") or is_live_guarded_env(env) or _deadline_exceeded(deadline):
        return False, 0, ""

    candidates = iter_insane_candidates(
        session,
        target_px,
        room_id=room_id,
        from_node=from_node,
        to_node=to_node,
        goal_kind=goal_kind,
        strat_names=strat_names,
        lock_color=lock_color,
        item_plm_slot=item_plm_slot,
        jobs=jobs,
        refresh=refresh,
    )
    if not candidates:
        return False, 0, ""

    for idx_c, (tag, run_fn) in enumerate(candidates):
        if _deadline_exceeded(deadline):
            break
        snap = env.em.get_state()
        f0 = int(getattr(session, "frame", 0))
        now = time.monotonic()
        rem = (deadline - now) if deadline is not None else 30.0
        if rem <= 0.15:
            break
        n_rem = len(candidates) - idx_c
        slice_s = rem if n_rem <= 1 else min(rem, max(4.0, min(14.0, rem * 0.70)))
        sub_dl = min(deadline, now + slice_s) if deadline is not None else (now + 20.0)
        try:
            ok, used, det = run_fn(sub_dl)
        except Exception:
            _restore_session(session, snap, f0)
            continue
        if ok:
            used_tot = max(int(used), max(0, int(getattr(session, "frame", f0)) - f0))
            return True, used_tot, f"{tag}:{det}" if det else tag
        _restore_session(session, snap, f0)

    return False, 0, ""


__all__ = [
    "INSANE_SOLVER_SPECS",
    "InsaneSolverSpec",
    "available_insane_solvers",
    "can_handle_insane",
    "iter_insane_candidates",
    "load_insane_modules",
    "try_insane_solvers",
]
