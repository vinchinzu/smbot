"""Background planning worker process for zero-stall 60 Hz Map Rando execution (T8).

Runs graph/logic route planning and live nav-field builds in a dedicated
``multiprocessing`` (``spawn``) worker process so the main emulator loop never
blocks on Python GIL or Dijkstra/reach-cache computation.

Uses the room graph and sm-json-data logic only (no background emulator),
fitting the strict live contract while sharing the exact same interface in
offline runs.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from hashlib import sha256
import multiprocessing
from multiprocessing.connection import Connection
from pathlib import Path
import time
from typing import Any

import numpy as np

from super_metroid.maprando.logic import InventorySnapshot, RoomLogicIndex
from super_metroid.maprando.spoiler_guide import SpoilerGuide
from super_metroid.maprando.world import (
    BOSS_ROOM_FLAGS,
    BlindWorldGraph,
    CRITICAL_ENERGY_THRESHOLD,
    ExecutionStats,
    ExplorationPlan,
    FLAG_MOTHER_BRAIN,
    ROOM_LANDING_SITE,
    SHIP_NODE_ID,
)

_MAX_SPECULATIVE_SCENARIOS = 12

_ALL_BOSS_FLAGS: dict[int, str] = {
    **BOSS_ROOM_FLAGS,
    0x9804: "f_DefeatedBombTorizo",
    0x9DC7: "f_DefeatedSporeSpawn",
    0xA98D: "f_DefeatedCrocomire",
    0xD95E: "f_DefeatedBotwoon",
    0xB283: "f_DefeatedGoldenTorizo",
    0xDD58: FLAG_MOTHER_BRAIN,
}


def energy_band(
    energy: int,
    max_energy: int,
    *,
    low_threshold: int = 40,
) -> str:
    """Discretize energy into coarse planning bands for arrival-table lookup."""
    e = int(energy)
    me = max(1, int(max_energy))
    if e <= CRITICAL_ENERGY_THRESHOLD and e < me:
        return "critical"
    if e <= int(low_threshold) and e < me:
        return "low"
    if e < int(me * 0.75):
        return "mid"
    return "high"


def clip_digest(clip: np.ndarray, bts: np.ndarray | None = None) -> str:
    """Fast digest of live room clipdata (+ optional BTS) for validating prebuilt nav fields."""
    h = sha256(np.ascontiguousarray(clip, dtype=np.uint8).tobytes())
    if bts is not None:
        h.update(np.ascontiguousarray(bts, dtype=np.uint8).tobytes())
    return h.hexdigest()[:16]


def _caps_key(caps_kwargs: Mapping[str, Any] | None) -> tuple[tuple[str, Any], ...]:
    if not caps_kwargs:
        return ()
    return tuple(sorted((str(k), v) for k, v in caps_kwargs.items()))


@dataclass(frozen=True)
class PlanLookupKey:
    """Cache key matching a precomputed arrival plan against live arrival state."""

    room_id: int
    node_id: int
    items: frozenset[str]
    flags: frozenset[str]
    energy_band: str
    escape_active: bool = False
    need_ammo_refill: bool = False

    @classmethod
    def from_state(
        cls,
        room_id: int,
        node_id: int,
        inv: InventorySnapshot,
        *,
        escape_active: bool = False,
        low_energy_threshold: int = 40,
        need_ammo_refill: bool = False,
    ) -> PlanLookupKey:
        return cls(
            room_id=int(room_id),
            node_id=int(node_id),
            items=frozenset(inv.items),
            flags=frozenset(inv.flags),
            energy_band=energy_band(
                inv.energy, inv.max_energy, low_threshold=low_energy_threshold
            ),
            escape_active=bool(escape_active),
            need_ammo_refill=bool(need_ammo_refill),
        )


@dataclass(frozen=True)
class PlannerSnapshot:
    """Small versioned planning snapshot sent from the main loop to the worker."""

    version: int
    current_room: int
    current_node: int
    inv: InventorySnapshot
    world_dict: dict[str, Any]
    active_plan: ExplorationPlan | None = None
    stats_dict: dict[str, Any] | None = None
    boss_ready_rooms: frozenset[int] = frozenset()
    max_retries: int = 2
    low_energy_threshold: int = 40
    need_ammo_refill: bool = False
    escape_active: bool = False
    speculative: bool = True


@dataclass(frozen=True)
class ReadyPlanTable:
    """Table of precomputed plans returned asynchronously by the worker."""

    version: int
    plans: dict[PlanLookupKey, ExplorationPlan | None]
    compute_ms: float
    scenarios_computed: int


@dataclass(frozen=True)
class NavFieldRequest:
    """Request to prebuild or refresh a live nav field off the frame loop."""

    version: int
    room_id: int
    target_px: tuple[int, int]
    clip_bytes: bytes
    width: int
    height: int
    clip_sha256: str
    caps_kwargs: dict[str, Any]
    goal_kind: str = "door"
    bts_bytes: bytes | None = None
    allow_spikes: bool = False
    water_y_px: int | None = None


@dataclass(frozen=True)
class NavFieldResponse:
    """Prebuilt nav-field payload returned by the worker, keyed by clip+BTS+caps."""

    version: int
    room_id: int
    target_px: tuple[int, int]
    clip_sha256: str
    nav_field: Any
    compute_ms: float
    goal_kind: str = "door"
    allow_spikes: bool = False
    water_y_px: int | None = None
    caps_sig: tuple[tuple[str, Any], ...] = ()


def _plan_once(
    world: BlindWorldGraph,
    guide: SpoilerGuide | None,
    room_id: int,
    node_id: int,
    inv: InventorySnapshot,
    *,
    boss_ready_rooms: frozenset[int],
    max_retries: int,
    low_energy_threshold: int,
    need_ammo_refill: bool,
    escape_active: bool,
    execution_stats: ExecutionStats | None,
) -> ExplorationPlan | None:
    if guide is not None:
        return guide.choose_next_goal(
            world,
            room_id,
            node_id,
            inv,
            boss_ready_rooms=boss_ready_rooms,
            max_retries=max_retries,
            low_energy_threshold=low_energy_threshold,
            need_ammo_refill=need_ammo_refill,
            escape_active=escape_active,
            execution_stats=execution_stats,
        ) or guide.choose_next_goal(
            world,
            room_id,
            node_id,
            inv,
            boss_ready_rooms=boss_ready_rooms,
            require_safe_return=False,
            max_retries=max_retries,
            low_energy_threshold=low_energy_threshold,
            need_ammo_refill=need_ammo_refill,
            escape_active=escape_active,
            execution_stats=execution_stats,
        )
    return world.choose_next_goal(
        room_id,
        node_id,
        inv,
        boss_ready_rooms=boss_ready_rooms,
        max_retries=max_retries,
        low_energy_threshold=low_energy_threshold,
        need_ammo_refill=need_ammo_refill,
        escape_active=escape_active,
        execution_stats=execution_stats,
    ) or world.choose_next_goal(
        room_id,
        node_id,
        inv,
        boss_ready_rooms=boss_ready_rooms,
        require_safe_return=False,
        max_retries=max_retries,
        low_energy_threshold=low_energy_threshold,
        need_ammo_refill=need_ammo_refill,
        escape_active=escape_active,
        execution_stats=execution_stats,
    )


def _with_energy(inv: InventorySnapshot, new_energy: int) -> InventorySnapshot:
    clamped = max(1, min(int(inv.max_energy), int(new_energy)))
    return InventorySnapshot(
        items=inv.items,
        flags=inv.flags,
        energy=clamped,
        max_energy=inv.max_energy,
        reserve_energy=inv.reserve_energy,
        missiles=inv.missiles,
        max_missiles=inv.max_missiles,
        supers=inv.supers,
        max_supers=inv.max_supers,
        power_bombs=inv.power_bombs,
        max_power_bombs=inv.max_power_bombs,
    )


def compute_ready_plans(
    logic: RoomLogicIndex,
    guide: SpoilerGuide | None,
    snapshot: PlannerSnapshot,
    *,
    max_scenarios: int = _MAX_SPECULATIVE_SCENARIOS,
    on_entry: Callable[[PlanLookupKey, ExplorationPlan | None, float, bool], None] | None = None,
    should_abort: Callable[[], bool] | None = None,
) -> ReadyPlanTable:
    """Compute a prioritized table of ready plans for ``snapshot`` (runs in worker process).

    When ``on_entry`` is provided, each scenario is streamed as soon as it finishes so
    the main 60 Hz loop never waits behind lower-priority speculative scenarios.
    When ``should_abort`` returns True between scenarios, remaining speculative work is
    preempted immediately in favor of newer snapshots or urgent nav-field requests.
    """
    t0 = time.perf_counter()
    world = BlindWorldGraph.from_dict(snapshot.world_dict, logic)
    if guide is not None:
        guide.seed_world(world)
    stats = ExecutionStats.from_dict(snapshot.stats_dict) if snapshot.stats_dict else None
    world.execution_stats = stats
    if guide is not None:
        guide.execution_stats = stats

    eff_low_thresh = (
        stats.recommended_refill_threshold(
            snapshot.low_energy_threshold,
            current_room=None,
            max_energy=snapshot.inv.max_energy,
        )
        if stats is not None
        else snapshot.low_energy_threshold
    )

    plans: dict[PlanLookupKey, ExplorationPlan | None] = {}
    computed = 0
    aborted = False

    def _add_scenario(
        r: int,
        n: int,
        sc_inv: InventorySnapshot,
        sc_world: BlindWorldGraph,
        *,
        need_ammo: bool = snapshot.need_ammo_refill,
        escape_active: bool = snapshot.escape_active,
    ) -> ExplorationPlan | None:
        nonlocal computed, aborted
        if aborted or computed >= max_scenarios:
            return None
        if computed > 0 and should_abort is not None and should_abort():
            aborted = True
            return None
        key = PlanLookupKey.from_state(
            r,
            n,
            sc_inv,
            escape_active=escape_active,
            low_energy_threshold=snapshot.low_energy_threshold,
            need_ammo_refill=need_ammo,
        )
        if key in plans:
            return plans[key]
        plan = _plan_once(
            sc_world,
            guide,
            r,
            n,
            sc_inv,
            boss_ready_rooms=snapshot.boss_ready_rooms,
            max_retries=snapshot.max_retries,
            low_energy_threshold=snapshot.low_energy_threshold,
            need_ammo_refill=need_ammo,
            escape_active=escape_active,
            execution_stats=stats,
        )
        is_first = computed == 0
        plans[key] = plan
        computed += 1
        if on_entry is not None:
            on_entry(key, plan, round((time.perf_counter() - t0) * 1000.0, 2), is_first)
        return plan

    # 1. Current position (needed immediately on boot or cache miss).
    cur_plan = snapshot.active_plan
    if cur_plan is None or not snapshot.speculative:
        cur_plan = _add_scenario(snapshot.current_room, snapshot.current_node, snapshot.inv, world)

    if not snapshot.speculative or aborted:
        dt_ms = (time.perf_counter() - t0) * 1000.0
        return ReadyPlanTable(
            version=snapshot.version,
            plans=plans,
            compute_ms=round(dt_ms, 2),
            scenarios_computed=computed,
        )

    # 2. Speculative arrival scenarios along the active plan (most likely first).
    if cur_plan is not None and cur_plan.steps:
        step0 = cur_plan.steps[0]
        step1 = cur_plan.steps[1] if len(cur_plan.steps) >= 2 else None

        # Determine expected arrival (room, node) after step0 (+ collapsed cross_door).
        dest_room: int | None = None
        dest_node: int | None = None
        if (
            step0.kind == "intra_door"
            and step1 is not None
            and step1.kind == "cross_door"
            and step1.target_room is not None
            and step1.target_node is not None
        ):
            dest_room, dest_node = int(step1.target_room), int(step1.target_node)
        elif step0.kind == "cross_door" and step0.target_room is not None and step0.target_node is not None:
            dest_room, dest_node = int(step0.target_room), int(step0.target_node)
        elif step0.kind in ("intra_item", "intra_door", "intra_waypoint", "intra_refill"):
            dest_room, dest_node = int(step0.room_id), int(step0.to_node)
        elif step0.kind in ("farm", "boss", "room_clear"):
            dest_room, dest_node = int(step0.room_id), int(step0.from_node)

        if dest_room is not None and dest_node is not None:
            arr_world = BlindWorldGraph.from_dict(snapshot.world_dict, logic)
            if guide is not None:
                guide.seed_world(arr_world)
            arr_inv = snapshot.inv
            arr_need_ammo = snapshot.need_ammo_refill
            arr_escape = snapshot.escape_active
            if step0.kind == "intra_item":
                item_name = (
                    (guide.item_locations.get((dest_room, dest_node)) if guide is not None else None)
                    or arr_world.seen_items.get((dest_room, dest_node))
                )
                arr_world.observe_item_collected(dest_room, dest_node, item_name)
                if item_name and item_name != "Nothing":
                    arr_inv = arr_inv.with_item(item_name)
                    if item_name in ("Missile", "Super", "PowerBomb"):
                        arr_need_ammo = False
            elif step0.kind == "intra_refill":
                arr_world.observe_refill_used(dest_room, dest_node)
                arr_inv = _with_energy(arr_inv, arr_inv.max_energy)
                if (step0.node_sub_type or "").lower() in ("ship", "missile"):
                    arr_need_ammo = False
            elif step0.kind == "farm":
                f_res = (step0.node_sub_type or "").strip().lower()
                if f_res in ("energy", "hp"):
                    arr_inv = _with_energy(arr_inv, arr_inv.max_energy)
                elif f_res in ("missile", "super", "powerbomb", "power_bomb", "pb"):
                    arr_need_ammo = False
            elif step0.kind == "boss":
                b_flag = _ALL_BOSS_FLAGS.get(int(step0.room_id))
                if b_flag:
                    arr_inv = arr_inv.with_flag(b_flag)
                    if b_flag == FLAG_MOTHER_BRAIN:
                        arr_escape = True
                # Bosses often spend missiles/supers; also precompute low-ammo arrival.
                if not arr_need_ammo and not arr_escape:
                    _add_scenario(
                        dest_room,
                        dest_node,
                        arr_inv,
                        arr_world,
                        need_ammo=True,
                        escape_active=arr_escape,
                    )

            # 2a. Arrived as planned at expected energy.
            _add_scenario(
                dest_room,
                dest_node,
                arr_inv,
                arr_world,
                need_ammo=arr_need_ammo,
                escape_active=arr_escape,
            )

            # 2b. Arrived as planned in mid-energy band (normal chip damage) or high band (drop heal).
            arr_band = energy_band(
                arr_inv.energy, arr_inv.max_energy, low_threshold=snapshot.low_energy_threshold
            )
            mid_lo = max(snapshot.low_energy_threshold + 1, CRITICAL_ENERGY_THRESHOLD + 1)
            mid_hi = int(arr_inv.max_energy * 0.75) - 1
            if not aborted and arr_band == "high" and mid_lo <= mid_hi:
                mid_inv = _with_energy(arr_inv, (mid_lo + mid_hi) // 2)
                _add_scenario(
                    dest_room,
                    dest_node,
                    mid_inv,
                    arr_world,
                    need_ammo=arr_need_ammo,
                    escape_active=arr_escape,
                )
            elif not aborted and arr_band == "mid":
                high_inv = _with_energy(arr_inv, arr_inv.max_energy)
                _add_scenario(
                    dest_room,
                    dest_node,
                    high_inv,
                    arr_world,
                    need_ammo=arr_need_ammo,
                    escape_active=arr_escape,
                )

            # 2c. Arrived as planned at low energy (if we could drop into low band).
            if not aborted and arr_inv.energy > eff_low_thresh and arr_inv.max_energy > eff_low_thresh:
                low_inv = _with_energy(arr_inv, min(eff_low_thresh, snapshot.low_energy_threshold))
                _add_scenario(
                    dest_room,
                    dest_node,
                    low_inv,
                    arr_world,
                    need_ammo=arr_need_ammo,
                    escape_active=arr_escape,
                )

            # 2d. Arrived as planned at critical energy.
            if not aborted and arr_inv.energy > CRITICAL_ENERGY_THRESHOLD:
                crit_inv = _with_energy(arr_inv, min(25, CRITICAL_ENERGY_THRESHOLD))
                _add_scenario(
                    dest_room,
                    dest_node,
                    crit_inv,
                    arr_world,
                    need_ammo=arr_need_ammo,
                    escape_active=arr_escape,
                )

            # 2e. Door crossing spent Samus's last Super/PB/Missile -> ammo refill needed on arrival.
            if (
                not aborted
                and not arr_need_ammo
                and not snapshot.escape_active
                and step0.kind in ("intra_door", "cross_door")
                and (
                    (arr_inv.max_supers > 0 and arr_inv.supers <= 1)
                    or (arr_inv.max_power_bombs > 0 and arr_inv.power_bombs <= 1)
                    or (arr_inv.max_missiles > 0 and arr_inv.missiles <= 5)
                )
            ):
                _add_scenario(dest_room, dest_node, arr_inv, arr_world, need_ammo=True)

        # 3. This edge failed: alternative plan from current room/node.
        if not aborted:
            fail_world = BlindWorldGraph.from_dict(snapshot.world_dict, logic)
            if guide is not None:
                guide.seed_world(fail_world)
            if step0.kind == "farm":
                fail_world.observe_farm_failure(step0.room_id, step0.to_node)
            else:
                fail_world.observe_execution_failure(step0.room_id, step0.from_node, step0.to_node)
            _add_scenario(snapshot.current_room, snapshot.current_node, snapshot.inv, fail_world)

    # 4. Came out of a wrong door: one plan per other linked exit from current_room.
    for (src_r, _src_n), (alt_r, alt_n) in sorted(world.door_links.items()):
        if aborted or computed >= max_scenarios:
            break
        if src_r != snapshot.current_room or (alt_r == snapshot.current_room and alt_n == snapshot.current_node):
            continue
        _add_scenario(alt_r, alt_n, snapshot.inv, world)

    # 5. Energy or ammo fell below the refill line at current room.
    if not aborted and computed < max_scenarios and not snapshot.escape_active:
        low_cur = _with_energy(snapshot.inv, min(25, snapshot.low_energy_threshold))
        _add_scenario(snapshot.current_room, snapshot.current_node, low_cur, world, need_ammo=True)

    dt_ms = (time.perf_counter() - t0) * 1000.0
    return ReadyPlanTable(
        version=snapshot.version,
        plans=plans,
        compute_ms=round(dt_ms, 2),
        scenarios_computed=computed,
    )


def _safe_send(conn: Connection, payload: Any) -> bool:
    try:
        conn.send(payload)
        return True
    except (EOFError, BrokenPipeError, OSError):
        return False


def _handle_nav_field(conn: Connection, req: NavFieldRequest) -> bool:
    t0 = time.perf_counter()
    try:
        from super_metroid.maprando import reactive_nav
        from super_metroid.rooms.pathfind import InventoryCaps

        clip = np.frombuffer(req.clip_bytes, dtype=np.uint8).reshape((req.height, req.width))
        bts = (
            np.frombuffer(req.bts_bytes, dtype=np.uint8).reshape((req.height, req.width))
            if req.bts_bytes is not None
            else None
        )
        caps = InventoryCaps(**req.caps_kwargs)
        nf = reactive_nav.build_live_nav_field(
            clip,
            bts,
            caps,
            req.target_px,
            goal_kind=req.goal_kind,
            allow_spikes=req.allow_spikes,
            water_y_px=req.water_y_px,
        )
        dt_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return _safe_send(
            conn,
            (
                "nav_field_ready",
                NavFieldResponse(
                    version=req.version,
                    room_id=req.room_id,
                    target_px=req.target_px,
                    clip_sha256=req.clip_sha256,
                    nav_field=nf,
                    compute_ms=dt_ms,
                    goal_kind=req.goal_kind,
                    allow_spikes=req.allow_spikes,
                    water_y_px=req.water_y_px,
                    caps_sig=_caps_key(req.caps_kwargs),
                ),
            ),
        )
    except (EOFError, BrokenPipeError, OSError):
        return False
    except Exception:
        return True


def _worker_main(
    conn: Connection,
    spoiler_path: str | None,
    warmup_room: int,
    warmup_node: int,
) -> None:
    """Entrypoint for the spawned background planner process."""
    t_boot = time.perf_counter()
    logic = RoomLogicIndex.load_default()
    guide = SpoilerGuide.from_file(spoiler_path, logic) if spoiler_path else None

    # Warm reach cache and pre-populate the boot plan so Step 1 is an instant HIT.
    warm_inv = InventorySnapshot(energy=99, max_energy=99)
    initial_plans: dict[PlanLookupKey, ExplorationPlan | None] = {}
    try:
        logic.reachable_in_room(warmup_room, warmup_node, warm_inv)
        if guide is not None:
            w = BlindWorldGraph(logic)
            guide.seed_world(w)
            boot_plan = guide.choose_next_goal(w, warmup_room, warmup_node, warm_inv)
            if boot_plan is not None:
                initial_plans[PlanLookupKey.from_state(warmup_room, warmup_node, warm_inv)] = boot_plan
    except Exception:
        pass
    warmup_ms = round((time.perf_counter() - t_boot) * 1000.0, 2)
    if not _safe_send(conn, ("ready", {"warmup_ms": warmup_ms, "initial_plans": initial_plans})):
        return

    pending_plan: PlannerSnapshot | None = None
    pending_navs: list[NavFieldRequest] = []
    stop_requested = False

    def _drain_inbox(*, block: bool) -> None:
        nonlocal pending_plan, stop_requested
        if block and pending_plan is None and not pending_navs and not stop_requested:
            try:
                msg = conn.recv()
            except (EOFError, OSError):
                stop_requested = True
                return
            _ingest(msg)
        while not stop_requested:
            try:
                if not conn.poll(0.0):
                    break
                msg = conn.recv()
            except (EOFError, OSError):
                stop_requested = True
                break
            _ingest(msg)

    def _ingest(msg: Any) -> None:
        nonlocal pending_plan, stop_requested
        if not isinstance(msg, tuple) or not msg:
            return
        kind = msg[0]
        if kind == "stop":
            stop_requested = True
        elif kind == "plan":
            pending_plan = msg[1]
        elif kind == "nav_field":
            req: NavFieldRequest = msg[1]
            # Keep only the latest nav_field request per (room_id, target_px, goal_kind, allow_spikes).
            dedup_k = (req.room_id, req.target_px, req.goal_kind, req.allow_spikes)
            pending_navs[:] = [
                r for r in pending_navs
                if (r.room_id, r.target_px, r.goal_kind, r.allow_spikes) != dedup_k
            ]
            pending_navs.append(req)

    def _flush_navs() -> bool:
        nonlocal stop_requested
        while pending_navs and not stop_requested:
            req = pending_navs.pop(0)
            if not _handle_nav_field(conn, req):
                stop_requested = True
                return False
            _drain_inbox(block=False)
        return not stop_requested

    while not stop_requested:
        _drain_inbox(block=True)
        if stop_requested:
            break
        if pending_navs and not _flush_navs():
            break
        if pending_plan is not None:
            snapshot = pending_plan
            pending_plan = None
            preempted = False

            def _on_entry(
                key: PlanLookupKey,
                plan: ExplorationPlan | None,
                elapsed_ms: float,
                is_first: bool,
            ) -> None:
                nonlocal stop_requested
                if not _safe_send(
                    conn, ("plan_entry", (snapshot.version, key, plan, elapsed_ms, is_first))
                ):
                    stop_requested = True

            def _should_abort() -> bool:
                nonlocal preempted
                _drain_inbox(block=False)
                if pending_navs:
                    _flush_navs()
                if stop_requested or pending_plan is not None:
                    preempted = True
                    return True
                return False

            table = compute_ready_plans(
                logic,
                guide,
                snapshot,
                on_entry=_on_entry,
                should_abort=_should_abort,
            )
            if not stop_requested and not preempted:
                if not _safe_send(
                    conn, ("plan_table_done", (table.version, table.compute_ms, table.scenarios_computed))
                ):
                    break


def _nav_worker_main(conn: Connection) -> None:
    """Dedicated lightweight worker process for live nav-field builds.

    Isolates fast 4-13 ms nav-field builds from 200-1000 ms route Dijkstra runs so
    room-entry and mid-room clipdata refreshes never queue behind ``compute_ready_plans``.
    """
    t0 = time.perf_counter()
    try:
        from super_metroid.maprando import reactive_nav as _rn  # noqa: F401
        from super_metroid.rooms.pathfind import InventoryCaps as _ic  # noqa: F401
    except Exception:
        pass
    warmup_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    if not _safe_send(conn, ("nav_ready", {"warmup_ms": warmup_ms})):
        return

    pending: list[NavFieldRequest] = []
    stop_requested = False

    def _ingest(msg: Any) -> None:
        nonlocal stop_requested
        if not isinstance(msg, tuple) or not msg:
            return
        kind = msg[0]
        if kind == "stop":
            stop_requested = True
        elif kind == "nav_field":
            req: NavFieldRequest = msg[1]
            dedup_k = (req.room_id, req.target_px, req.goal_kind, req.allow_spikes)
            pending[:] = [
                r for r in pending
                if (r.room_id, r.target_px, r.goal_kind, r.allow_spikes) != dedup_k
            ]
            pending.append(req)

    while not stop_requested:
        if not pending:
            try:
                msg = conn.recv()
            except (EOFError, OSError):
                break
            _ingest(msg)
        while not stop_requested:
            try:
                if not conn.poll(0.0):
                    break
                msg = conn.recv()
            except (EOFError, OSError):
                stop_requested = True
                break
            _ingest(msg)
        if stop_requested:
            break
        if pending:
            req = pending.pop(0)
            if not _handle_nav_field(conn, req):
                break


class BackgroundPlanner:
    """Non-blocking client for the spawned background planner + nav-field worker processes."""

    def __init__(
        self,
        *,
        spoiler_path: str | Path | None = None,
        warmup_room: int = ROOM_LANDING_SITE,
        warmup_node: int = SHIP_NODE_ID,
    ) -> None:
        self.spoiler_path: str | None = str(Path(spoiler_path).resolve()) if spoiler_path is not None else None
        self.warmup_room = int(warmup_room)
        self.warmup_node = int(warmup_node)
        self._ctx = multiprocessing.get_context("spawn")
        self._parent_conn: Connection | None = None
        self._proc: Any = None
        self._nav_conn: Connection | None = None
        self._nav_proc: Any = None
        self._version: int = 0
        self._ready_plans: dict[PlanLookupKey, ExplorationPlan | None] = {}
        self._active_plans_version: int = 0
        self._ready_nav_fields: dict[tuple[Any, ...], Any] = {}
        self._inflight_nav_fields: set[tuple[Any, ...]] = set()
        self.warmup_ms: float = 0.0
        self.nav_warmup_ms: float = 0.0
        self.last_table_version: int = 0
        self.last_compute_ms: float = 0.0
        self.hits: int = 0
        self.misses: int = 0
        self.fallback_continuations: int = 0
        self.idle_wait_frames: int = 0
        self.nav_field_hits: int = 0
        self.nav_field_misses: int = 0
        self.nav_field_inflight_polls: int = 0
        self.nav_field_prebuilds: int = 0
        self.nav_field_wait_frames: int = 0
        self.miss_log: list[dict[str, Any]] = []

    def start(self, *, timeout_s: float = 30.0) -> float:
        """Start the planner + nav-field worker processes and wait for warm-up (before power-on)."""
        if self._proc is not None and self._proc.is_alive():
            return self.warmup_ms
        parent_conn, child_conn = self._ctx.Pipe(duplex=True)
        proc = self._ctx.Process(
            target=_worker_main,
            args=(child_conn, self.spoiler_path, self.warmup_room, self.warmup_node),
            daemon=True,
        )
        nav_parent_conn, nav_child_conn = self._ctx.Pipe(duplex=True)
        nav_proc = self._ctx.Process(
            target=_nav_worker_main,
            args=(nav_child_conn,),
            daemon=True,
        )
        proc.start()
        nav_proc.start()
        child_conn.close()
        nav_child_conn.close()
        self._parent_conn = parent_conn
        self._proc = proc
        self._nav_conn = nav_parent_conn
        self._nav_proc = nav_proc

        if not parent_conn.poll(timeout_s):
            self.close()
            raise TimeoutError(f"BackgroundPlanner worker failed to warm up within {timeout_s}s")
        tag, payload = parent_conn.recv()
        if tag != "ready":
            self.close()
            raise RuntimeError(f"Unexpected worker startup message: {tag!r}")
        self.warmup_ms = float(payload.get("warmup_ms", 0.0))
        init_plans = payload.get("initial_plans")
        if isinstance(init_plans, Mapping) and init_plans:
            self._ready_plans.update(init_plans)

        if nav_parent_conn.poll(min(15.0, timeout_s)):
            ntag, npayload = nav_parent_conn.recv()
            if ntag == "nav_ready" and isinstance(npayload, Mapping):
                self.nav_warmup_ms = float(npayload.get("warmup_ms", 0.0))
        return self.warmup_ms

    def close(self) -> None:
        """Gracefully terminate the planner and nav-field worker processes."""
        for conn_attr, proc_attr in (("_parent_conn", "_proc"), ("_nav_conn", "_nav_proc")):
            conn = getattr(self, conn_attr, None)
            proc = getattr(self, proc_attr, None)
            setattr(self, conn_attr, None)
            setattr(self, proc_attr, None)
            if conn is not None:
                try:
                    conn.send(("stop",))
                except Exception:
                    pass
                try:
                    conn.close()
                except Exception:
                    pass
            if proc is not None:
                try:
                    proc.join(timeout=2.0)
                    if proc.is_alive():
                        proc.terminate()
                        proc.join(timeout=1.0)
                except Exception:
                    pass

    def __enter__(self) -> BackgroundPlanner:
        self.start()
        return self

    def __exit__(self, *_exc: Any) -> None:
        self.close()

    def __del__(self) -> None:
        try:
            self.close()
        except Exception:
            pass

    def submit(
        self,
        *,
        current_room: int,
        current_node: int,
        inv: InventorySnapshot,
        world_dict: dict[str, Any],
        active_plan: ExplorationPlan | None = None,
        stats_dict: dict[str, Any] | None = None,
        boss_ready_rooms: frozenset[int] = frozenset(),
        max_retries: int = 2,
        low_energy_threshold: int = 40,
        need_ammo_refill: bool = False,
        escape_active: bool = False,
        speculative: bool = True,
    ) -> int:
        """Submit a versioned planning snapshot without blocking the emulator."""
        if self._parent_conn is None:
            raise RuntimeError("BackgroundPlanner has not been started")
        self._version += 1
        snap = PlannerSnapshot(
            version=self._version,
            current_room=int(current_room),
            current_node=int(current_node),
            inv=inv,
            world_dict=world_dict,
            active_plan=active_plan,
            stats_dict=stats_dict,
            boss_ready_rooms=frozenset(boss_ready_rooms),
            max_retries=int(max_retries),
            low_energy_threshold=int(low_energy_threshold),
            need_ammo_refill=bool(need_ammo_refill),
            escape_active=bool(escape_active),
            speculative=bool(speculative),
        )
        self._parent_conn.send(("plan", snap))
        return self._version

    @staticmethod
    def _nav_cache_key(
        room_id: int,
        target_px: tuple[int, int],
        digest: str,
        *,
        goal_kind: str = "door",
        allow_spikes: bool = False,
        water_y_px: int | None = None,
        caps_sig: tuple[tuple[str, Any], ...] = (),
    ) -> tuple[Any, ...]:
        return (
            int(room_id),
            (int(target_px[0]), int(target_px[1])),
            str(digest),
            str(goal_kind),
            bool(allow_spikes),
            None if water_y_px is None else int(water_y_px),
            caps_sig,
        )

    def submit_nav_field(
        self,
        *,
        room_id: int,
        target_px: tuple[int, int],
        clip: np.ndarray,
        caps_kwargs: Mapping[str, Any],
        goal_kind: str = "door",
        bts: np.ndarray | None = None,
        allow_spikes: bool = False,
        water_y_px: int | None = None,
    ) -> str:
        """Queue an asynchronous nav-field build/refresh in the worker process (idempotent)."""
        if self._parent_conn is None:
            raise RuntimeError("BackgroundPlanner has not been started")
        arr = np.ascontiguousarray(clip, dtype=np.uint8)
        bts_arr = None if bts is None else np.ascontiguousarray(bts, dtype=np.uint8)
        digest = clip_digest(arr, bts_arr)
        csig = _caps_key(caps_kwargs)
        nkey = self._nav_cache_key(
            room_id,
            target_px,
            digest,
            goal_kind=goal_kind,
            allow_spikes=allow_spikes,
            water_y_px=water_y_px,
            caps_sig=csig,
        )
        if nkey in self._ready_nav_fields or nkey in self._inflight_nav_fields:
            return digest
        self._inflight_nav_fields.add(nkey)
        self._version += 1
        req = NavFieldRequest(
            version=self._version,
            room_id=int(room_id),
            target_px=(int(target_px[0]), int(target_px[1])),
            clip_bytes=arr.tobytes(),
            width=int(arr.shape[1]),
            height=int(arr.shape[0]),
            clip_sha256=digest,
            caps_kwargs=dict(caps_kwargs),
            goal_kind=str(goal_kind),
            bts_bytes=None if bts_arr is None else bts_arr.tobytes(),
            allow_spikes=bool(allow_spikes),
            water_y_px=None if water_y_px is None else int(water_y_px),
        )
        nav_target_conn = self._nav_conn if self._nav_conn is not None else self._parent_conn
        if nav_target_conn is None:
            raise RuntimeError("BackgroundPlanner has not been started")
        nav_target_conn.send(("nav_field", req))
        return digest

    def _drain_conn(self, conn: Connection | None) -> int:
        if conn is None:
            return 0
        received = 0
        while conn.poll(0.0):
            try:
                tag, payload = conn.recv()
            except (EOFError, OSError):
                break
            received += 1
            if tag == "plan_entry":
                ver, key, plan, elapsed_ms, is_first = payload
                if ver > self._active_plans_version:
                    self._ready_plans = {key: plan}
                    self._active_plans_version = ver
                elif ver == self._active_plans_version:
                    self._ready_plans[key] = plan
                self.last_compute_ms = float(elapsed_ms)
            elif tag == "plan_table_done":
                ver, elapsed_ms, _count = payload
                if ver >= self.last_table_version:
                    self.last_table_version = ver
                    self.last_compute_ms = float(elapsed_ms)
            elif tag == "plan_table" and isinstance(payload, ReadyPlanTable):
                if payload.version >= self.last_table_version:
                    self._ready_plans = dict(payload.plans)
                    self._active_plans_version = payload.version
                    self.last_table_version = payload.version
                    self.last_compute_ms = payload.compute_ms
            elif tag == "nav_field_ready" and isinstance(payload, NavFieldResponse):
                nkey = self._nav_cache_key(
                    payload.room_id,
                    payload.target_px,
                    payload.clip_sha256,
                    goal_kind=payload.goal_kind,
                    allow_spikes=payload.allow_spikes,
                    water_y_px=payload.water_y_px,
                    caps_sig=payload.caps_sig,
                )
                self._inflight_nav_fields.discard(nkey)
                self._ready_nav_fields[nkey] = payload.nav_field
                self.nav_field_prebuilds += 1
                if len(self._ready_nav_fields) > 48:
                    oldest = next(iter(self._ready_nav_fields))
                    del self._ready_nav_fields[oldest]
        return received

    def poll(self) -> int:
        """Drain all completed planner and nav-field worker responses without blocking."""
        return self._drain_conn(self._nav_conn) + self._drain_conn(self._parent_conn)

    def lookup(
        self,
        room_id: int,
        node_id: int,
        inv: InventorySnapshot,
        *,
        escape_active: bool = False,
        low_energy_threshold: int = 40,
        need_ammo_refill: bool = False,
        record_metric: bool = True,
    ) -> tuple[bool, ExplorationPlan | None]:
        """O(1) non-blocking lookup of a ready plan matching live arrival state."""
        self.poll()
        key = PlanLookupKey.from_state(
            room_id,
            node_id,
            inv,
            escape_active=escape_active,
            low_energy_threshold=low_energy_threshold,
            need_ammo_refill=need_ammo_refill,
        )
        # A cached ``None`` was computed from a pre-arrival world snapshot (before live door,
        # lock, and room-clear perception on arrival), so it never proves "no goals": treat it
        # as a miss and let the caller request a fresh plan from the live world.
        cached = self._ready_plans.get(key)
        if cached is not None:
            if record_metric:
                self.hits += 1
            return True, cached
        if record_metric:
            self.misses += 1
            near = sorted(
                {
                    k.energy_band + ("+ammo" if k.need_ammo_refill else "")
                    for k in self._ready_plans
                    if k.room_id == key.room_id and k.node_id == key.node_id
                }
            )
            self.miss_log.append(
                {
                    "room": f"0x{key.room_id:04X}",
                    "node": key.node_id,
                    "band": key.energy_band,
                    "need_ammo": key.need_ammo_refill,
                    "cached_none": key in self._ready_plans,
                    "same_node_keys": near,
                    "table_version": self._active_plans_version,
                }
            )
            if len(self.miss_log) > 32:
                del self.miss_log[0]
        return False, None

    def lookup_nav_field(
        self,
        room_id: int,
        target_px: tuple[int, int],
        clip: np.ndarray,
        *,
        bts: np.ndarray | None = None,
        goal_kind: str = "door",
        allow_spikes: bool = False,
        water_y_px: int | None = None,
        caps_kwargs: Mapping[str, Any] | None = None,
        record_metric: bool = False,
    ) -> Any | None:
        """Return a prebuilt nav field only if its clipdata+BTS+caps still match live state."""
        self.poll()
        digest = clip_digest(clip, bts)
        nkey = self._nav_cache_key(
            room_id,
            target_px,
            digest,
            goal_kind=goal_kind,
            allow_spikes=allow_spikes,
            water_y_px=water_y_px,
            caps_sig=_caps_key(caps_kwargs),
        )
        nf = self._ready_nav_fields.get(nkey)
        if record_metric:
            if nf is not None:
                self.nav_field_hits += 1
            elif nkey in self._inflight_nav_fields:
                self.nav_field_inflight_polls += 1
            else:
                self.nav_field_misses += 1
        return nf

    def wait_for_version(self, target_version: int, *, timeout_s: float = 10.0) -> bool:
        """Wait until the worker publishes a table at or beyond ``target_version``."""
        deadline = time.monotonic() + max(0.01, float(timeout_s))
        while self.last_table_version < target_version:
            if self._parent_conn is None:
                return False
            rem = deadline - time.monotonic()
            if rem <= 0.0:
                return False
            if self._parent_conn.poll(min(0.05, rem)):
                self.poll()
        return True

    @staticmethod
    def fallback_next_step(
        last_plan: ExplorationPlan | None,
        room_id: int,
        node_id: int,
        world: BlindWorldGraph,
        *,
        max_retries: int = 2,
    ) -> ExplorationPlan | None:
        """Continue along ``last_plan`` suffix if its next step at ``(room_id, node_id)`` is still legal."""
        if last_plan is None or not last_plan.steps:
            return None
        for idx, st in enumerate(last_plan.steps):
            if st.room_id == room_id and st.from_node == node_id:
                # Never blindly replay a completed boss/room_clear step as a 0-frame cached
                # continuation (otherwise the post-boss frame repeats the already-dead boss
                # back-to-back without stepping frames, piling up inter-frame stalls).
                if st.kind in ("boss", "room_clear"):
                    continue
                if st.kind == "farm":
                    if world.farm_failures(st.room_id, st.to_node) >= max_retries:
                        return None
                elif world.failed_attempts.get((st.room_id, st.from_node, st.to_node), 0) >= max_retries:
                    return None
                if world.is_edge_banned(st.room_id, st.from_node, st.to_node):
                    return None
                suffix = last_plan.steps[idx:]
                return ExplorationPlan(
                    goal_kind=last_plan.goal_kind,
                    target_room=last_plan.target_room,
                    target_node=last_plan.target_node,
                    steps=suffix,
                    cost=last_plan.cost,
                    reason=f"cached-continuation:{last_plan.reason}",
                    can_return=last_plan.can_return,
                )
        return None

    def stats_dict(self) -> dict[str, Any]:
        total = self.hits + self.misses
        return {
            "warmup_ms": round(self.warmup_ms, 2),
            "hits": self.hits,
            "misses": self.misses,
            "hit_rate": round((self.hits / total) if total > 0 else 1.0, 4),
            "fallback_continuations": self.fallback_continuations,
            "idle_wait_frames": self.idle_wait_frames,
            "last_compute_ms": round(self.last_compute_ms, 2),
            "nav_field_prebuilds": self.nav_field_prebuilds,
            "nav_field_hits": self.nav_field_hits,
            "nav_field_misses": self.nav_field_misses,
            "nav_field_inflight_polls": self.nav_field_inflight_polls,
            "nav_field_wait_frames": self.nav_field_wait_frames,
            "nav_warmup_ms": round(self.nav_warmup_ms, 2),
            "miss_log": list(self.miss_log),
        }


__all__ = [
    "BackgroundPlanner",
    "NavFieldRequest",
    "NavFieldResponse",
    "PlanLookupKey",
    "PlannerSnapshot",
    "ReadyPlanTable",
    "clip_digest",
    "compute_ready_plans",
    "energy_band",
]
