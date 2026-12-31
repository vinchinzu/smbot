"""Live Map Rando room perception, intra-room navigation, and blind exploration runner.

Bridges the offline sm-json-data logic engine (:mod:`super_metroid.maprando.logic`),
online world-graph explorer (:mod:`super_metroid.maprando.world`), and variable-loadout
boss adapter (:mod:`super_metroid.maprando.combat_adapter`) onto live fastcore ROM
execution with zero spoiler peeking.
"""

from __future__ import annotations

from contextlib import nullcontext
from copy import deepcopy
from dataclasses import asdict, dataclass, field
import inspect
import json
import math
import os
from pathlib import Path
import time
from typing import Any, Callable, Sequence
import zlib

import numpy as np

from retro_harness.actions import buttons, idle_action
from retro_harness.env import read_state_bytes
from super_metroid import plm, ram
from super_metroid.combat.enemies.scan import list_enemies
from super_metroid.dev import common
from super_metroid.maprando import (
    combat_adapter,
    hard_climb_solvers,
    hard_glitch_solvers,
    hard_speed_solvers,
    insane_registry,
    macro_search,
    reactive_nav,
    red_tower,
    skills,
)
from super_metroid.maprando.ledger import KNOWN_FAILURE_SECONDS, MAX_EFFORT_LEVEL, EffortMemory, RunLedger, new_segment
from super_metroid.maprando.live import (
    FPS_NOMINAL,
    LiveGuardEnv,
    LiveRestoreViolation,
    build_failure_diagnostic,
    estimate_beam_simulated_frames,
    is_live_guarded_env,
    run_live_recovery_maneuver,
    summarize_execution_costs,
)
from super_metroid.maprando.logic import (
    EXECUTABLE_LEAVE_RUNWAY_MAX_TILES,
    InventorySnapshot,
    RoomLogicIndex,
    normalize_preset_name,
)
from super_metroid.maprando.planner_worker import BackgroundPlanner
from super_metroid.maprando.solution_bank import BankAttempt, EdgeKey, SolutionBank, capture_solution, try_bank
from super_metroid.maprando.spoiler_guide import SpoilerGuide, detect_spoiler_preset
from super_metroid.maprando.tape import RouteTape, WriteBudget, ram_digest
from super_metroid.maprando.world import (
    BlindWorldGraph,
    ExecutionStats,
    ExplorationPlan,
    _is_traversable_door_node,
)
from super_metroid.rooms import pathfind
from super_metroid.routes.skills import beam

ROOM_LANDING_SITE = 0x91F8
_SHIP_POS_PX = (1152, 1088)
_SHIP_RADIUS_PX = 128.0
_SHIP_NODE_ID = 5

_ADDR_GAME_CLOCK_FRAMES = 0x09DA
_ADDR_BEAM_DOOR_BITS = 0x1F76
_ADDR_SAMUS_INPUT_HANDLER = 0x0A42
_SAMUS_INPUT_LOCKED = 0xE8CD
_SAMUS_INPUT_NORMAL = 0xE695

_ITEM_BIT_BY_NAME: dict[str, int] = {
    "varia_suit": ram.VARIA_MASK, "varia": ram.VARIA_MASK,
    "spring_ball": ram.SPRING_BALL_MASK,
    "morph_ball": ram.MORPH_BALL_MASK, "morph": ram.MORPH_BALL_MASK,
    "screw_attack": ram.SCREW_ATTACK_MASK,
    "gravity_suit": ram.GRAVITY_MASK, "gravity": ram.GRAVITY_MASK,
    "hi_jump": ram.HI_JUMP_MASK, "space_jump": ram.SPACE_JUMP_MASK,
    "bombs": ram.BOMBS_MASK, "speed_booster": ram.SPEED_BOOSTER_MASK,
    "grapple_beam": ram.GRAPPLE_MASK, "grapple": ram.GRAPPLE_MASK,
    "xray_scope": ram.XRAY_MASK, "xray": ram.XRAY_MASK,
}
_BEAM_BIT_BY_NAME: dict[str, int] = {
    "wave_beam": ram.WAVE_BEAM_MASK, "wave": ram.WAVE_BEAM_MASK,
    "ice_beam": ram.ICE_BEAM_MASK, "ice": ram.ICE_BEAM_MASK,
    "spazer_beam": ram.SPAZER_BEAM_MASK, "spazer": ram.SPAZER_BEAM_MASK,
    "plasma_beam": ram.PLASMA_BEAM_MASK, "plasma": ram.PLASMA_BEAM_MASK,
    "charge_beam": ram.CHARGE_BEAM_MASK, "charge": ram.CHARGE_BEAM_MASK,
}
_RECORDED_LOCK_COLORS: frozenset[str] = frozenset({
    "red", "green", "yellow", "gray", "charge", "ice", "wave", "spazer", "plasma", "gadora", "wall", "beam",
})


class MapRandoSession:
    """Minimal :class:`ControllerSession` over a live Map Rando fastcore env."""

    def __init__(self, env: Any, tape: RouteTape | None = None) -> None:
        self.env = env
        self.frames = tape.frames if tape is not None else None
        self.frame = len(tape.frames) if tape is not None else 0
        self.state = ram.parse_env_state(env, frame=self.frame)
        self._step_max_frame_stall_ms: float = 0.0
        self._last_step_ts: float | None = None

    def begin_step_metrics(self) -> None:
        if isinstance(self.env, LiveGuardEnv):
            self.env.begin_step_metrics()
        self._step_max_frame_stall_ms = 0.0

    @property
    def step_max_frame_stall_ms(self) -> float:
        if isinstance(self.env, LiveGuardEnv):
            return self.env.step_max_frame_stall_ms
        return self._step_max_frame_stall_ms

    def sync_state(self) -> ram.SuperMetroidState:
        """Re-read WRAM into ``self.state`` (e.g. after restoring a snapshot)."""
        data = getattr(self.env, "data", None)
        if data is not None and hasattr(data, "update_ram"):
            data.update_ram()
        self.state = ram.parse_env_state(self.env, frame=self.frame)
        return self.state

    def step(self, action: np.ndarray, reason: str = "") -> ram.SuperMetroidState:
        _ = reason
        if isinstance(self.env, LiveGuardEnv):
            self.env.step(action)
        else:
            t0 = time.perf_counter()
            self.env.step(action)
            t1 = time.perf_counter()
            step_ms = max(0.0, (t1 - t0) * 1000.0)
            self._last_step_ts = t1
            if step_ms > self._step_max_frame_stall_ms:
                self._step_max_frame_stall_ms = step_ms
        if self.frames is not None:
            self.frames.append(np.array(action, dtype=np.uint8, copy=True))
        self.frame += 1
        self.state = ram.parse_env_state(self.env, frame=self.frame)
        return self.state


@dataclass(frozen=True)
class RoomPerception:
    """Live perception snapshot of Samus's current room, doors, items, and boss flags."""

    room_id: int
    room_name: str
    node_id: int | None
    samus_px: tuple[int, int]
    width_blocks: int
    height_blocks: int
    door_locks: dict[int, str]
    visible_items: dict[int, str]
    item_positions_px: dict[int, tuple[int, int]]
    item_plm_slots: dict[int, int]
    door_positions_px: dict[int, tuple[int, int]]
    defeated_boss_flags: frozenset[str]
    item_plm_args: dict[int, int] = field(default_factory=dict)
    door_cap_blocks: dict[int, tuple[int, int]] = field(default_factory=dict)
    open_doors: frozenset[int] = field(default_factory=frozenset)


@dataclass(frozen=True)
class StepRecord:
    """One executed step in a blind Map Rando run."""

    step_index: int
    action_kind: str
    room_id: int
    room_name: str
    from_node: int | None
    to_node: int | None
    success: bool
    frames: int
    detail: str
    dst_room_id: int | None = None
    dst_room_name: str | None = None
    dst_node: int | None = None
    item_collected: str | None = None
    nav_tier: str | None = None
    reactive_stop: str | None = None
    observed_exit_node: int | None = None
    wall_s: float = 0.0
    energy_before: int | None = None
    energy_after: int | None = None
    retry_attempt: int = 0
    nav_meta: dict[str, Any] | None = None
    controller_wall_s: float = 0.0
    search_wall_s: float = 0.0
    simulated_frames: int = 0
    state_restores: int = 0
    recovery_attempts: int = 0
    recovery_succeeded: bool = False
    max_frame_stall_ms: float = 0.0
    dropped_realtime_frames: int = 0
    missiles_before: int | None = None
    missiles_after: int | None = None
    supers_before: int | None = None
    supers_after: int | None = None
    power_bombs_before: int | None = None
    power_bombs_after: int | None = None
    failure_diagnostic: dict[str, Any] | None = None


@dataclass
class MapRandoRunReport:
    """Structured summary returned by :func:`run_blind_maprando`."""

    rom_path: str
    start_state_path: str | None
    steps_requested: int
    steps_executed: int
    total_frames: int
    rooms_visited: list[int]
    doors_discovered: int
    items_collected: list[dict[str, Any]]
    bosses_defeated: list[str]
    final_room_id: int
    final_room_name: str
    final_node_id: int | None
    final_inventory: dict[str, Any]
    stopped_reason: str
    steps: list[StepRecord]
    frontier: dict[str, Any]
    live_mode: bool = False
    execution_summary: dict[str, Any] = field(default_factory=dict)
    execution_stats: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        summary = (
            dict(self.execution_summary)
            if self.execution_summary
            else summarize_execution_costs(self.steps, live_mode=self.live_mode)
        )
        return {
            "rom_path": self.rom_path,
            "start_state_path": self.start_state_path,
            "steps_requested": self.steps_requested,
            "steps_executed": self.steps_executed,
            "total_frames": self.total_frames,
            "rooms_visited": [f"0x{r:04X}" for r in self.rooms_visited],
            "rooms_visited_int": list(self.rooms_visited),
            "doors_discovered": self.doors_discovered,
            "items_collected": list(self.items_collected),
            "bosses_defeated": list(self.bosses_defeated),
            "final_room_id": self.final_room_id,
            "final_room_hex": f"0x{self.final_room_id:04X}",
            "final_room_name": self.final_room_name,
            "final_node_id": self.final_node_id,
            "final_inventory": dict(self.final_inventory),
            "stopped_reason": self.stopped_reason,
            "steps": [asdict(s) for s in self.steps],
            "frontier": dict(self.frontier),
            "live_mode": self.live_mode,
            "execution_summary": summary,
            "execution_stats": dict(self.execution_stats),
        }


def _resolve_beam_door_color(door: plm.DoorPlm, ram_buf: np.ndarray) -> str:
    """Decode Map Rando custom beam door color (0xFCC0..0xFCD2) when possible."""
    raw = door.arg
    if raw == 0 and _ADDR_BEAM_DOOR_BITS + 1 < len(ram_buf):
        raw = int(ram_buf[_ADDR_BEAM_DOOR_BITS]) | (int(ram_buf[_ADDR_BEAM_DOOR_BITS + 1]) << 8)
    for mask, name in (
        (ram.CHARGE_BEAM_MASK, "charge"),
        (ram.ICE_BEAM_MASK, "ice"),
        (ram.WAVE_BEAM_MASK, "wave"),
        (ram.SPAZER_BEAM_MASK, "spazer"),
        (ram.PLASMA_BEAM_MASK, "plasma"),
    ):
        if raw & mask:
            return name
    # Map Rando also encodes beam door type in high/low arg nibble (0=charge..4=plasma)
    idx_map = {0x00: "charge", 0x01: "ice", 0x02: "wave", 0x03: "spazer", 0x04: "plasma"}
    if raw in idx_map:
        return idx_map[raw]
    return "charge"


def _match_samus_node(
    room_id: int,
    room_model: Any,
    *,
    samus_px: tuple[int, int],
    width_blocks: int,
    height_blocks: int,
    door_positions_px: dict[int, tuple[int, int]],
    door_def_ptr: int,
    previous_room: int | None,
    previous_door_ptr: int | None,
    logic: RoomLogicIndex,
) -> int | None:
    """Determine Samus's current sm-json-data node ID in ``room_id``."""
    sx, sy = samus_px
    if (
        room_id == ROOM_LANDING_SITE
        and previous_room is None
        and math.hypot(sx - _SHIP_POS_PX[0], sy - _SHIP_POS_PX[1]) < _SHIP_RADIUS_PX
    ):
        return _SHIP_NODE_ID

    # Only consider door_def_ptr if it actually belongs to THIS room and we did not just
    # cross a same-room door (in Super Metroid, $7E:078D holds the *outgoing* door pointer
    # of the door Samus just exited, so for same-room doors like Green Brinstar Main Shaft
    # n7 <-> n9 it matches the exit door rather than the arrival door).
    ptr_node_id: int | None = None
    if (
        room_model is not None
        and previous_room != room_id
        and door_def_ptr
        and door_def_ptr != previous_door_ptr
    ):
        ptr16 = int(door_def_ptr) & 0xFFFF
        matches = [
            n.node_id
            for n in room_model.nodes.values()
            if n.node_type in ("door", "exit", "entrance")
            and (n.door_ptr == ptr16 or n.node_address == int(door_def_ptr))
        ]
        if len(matches) == 1:
            ptr_node_id = matches[0]

    if door_positions_px:
        nearest_nid = min(
            door_positions_px,
            key=lambda nid: (
                math.hypot(sx - door_positions_px[nid][0], sy - door_positions_px[nid][1]),
                nid,
            ),
        )
        nearest_dist = math.hypot(
            sx - door_positions_px[nearest_nid][0],
            sy - door_positions_px[nearest_nid][1],
        )
        if ptr_node_id is not None and ptr_node_id in door_positions_px:
            ptr_dist = math.hypot(
                sx - door_positions_px[ptr_node_id][0],
                sy - door_positions_px[ptr_node_id][1],
            )
            if ptr_dist <= nearest_dist:
                return ptr_node_id
        # Sandpit / drop entrances have no 0x9 door tiles in clipdata; check them
        # when Samus is far from every 0x9 door.
        if room_model is not None and nearest_dist > 128.0:
            entrances = [
                n for n in room_model.nodes.values()
                if str(getattr(n, "node_type", "") or "").lower() == "entrance"
            ]
            if entrances:
                best_ent = min(
                    entrances,
                    key=lambda n: (
                        math.hypot(
                            sx - RoomLogicIndex._expected_door_block(n)[0] * 16.0,
                            sy - RoomLogicIndex._expected_door_block(n)[1] * 16.0,
                        ),
                        n.node_id,
                    ),
                )
                ex, ey = RoomLogicIndex._expected_door_block(best_ent)
                ent_dist = math.hypot(sx - ex * 16.0, sy - ey * 16.0)
                if ent_dist + 32.0 < nearest_dist:
                    return best_ent.node_id
        return nearest_nid

    return logic.match_door_node(
        room_id,
        bx=sx // 16,
        by=sy // 16,
        width=width_blocks,
        height=height_blocks,
        door_ptr=door_def_ptr if ptr_node_id is not None else None,
    )


def _read_defeated_flags(
    env: Any,
    *,
    room_id: int | None = None,
    clipdata: Any = None,
) -> frozenset[str]:
    """Read defeated boss, Maridia Tube, and cleared kill-room flags from live WRAM."""
    defeated_flags = frozenset(
        meta.flag_name
        for rid, meta in combat_adapter.BOSS_ROOM_MAP.items()
        if combat_adapter.is_boss_defeated(env, rid)
    )
    if (
        (ram.read_wram_u8(env, ram.ADDR_EVENT_FLAGS + 1) & 0x08)
        or (
            room_id == 0xCEFB
            and clipdata is not None
            and clipdata.height > 26
            and clipdata.width > 8
            and int(clipdata.clip[26, 8]) == 0
        )
    ):
        defeated_flags = defeated_flags | {"f_MaridiaTubeBroken"}

    mandatory_clear = getattr(combat_adapter, "MANDATORY_CLEAR_ROOMS", None)
    if (
        room_id is not None
        and isinstance(mandatory_clear, dict)
        and room_id in mandatory_clear
        and callable(getattr(combat_adapter, "is_room_cleared", None))
        and combat_adapter.is_room_cleared(env, room_id)
    ):
        defeated_flags = defeated_flags | {mandatory_clear[room_id]}
    return defeated_flags


def perceive_room(
    env: Any,
    logic: RoomLogicIndex,
    *,
    previous_room: int | None = None,
    previous_door_ptr: int | None = None,
) -> RoomPerception:
    """Read live RAM, clipdata, PLMs, and boss bits into a :class:`RoomPerception`."""
    state = ram.parse_env_state(env)
    clipdata = ram.read_room_clipdata(env)
    ram_buf = np.asarray(env.get_ram(), dtype=np.uint8)
    doors = plm.door_plms(ram_buf)
    items = plm.item_plms(ram_buf)

    room_id = int(state.room_id)
    room_model = logic.by_snes_room_id(room_id)
    room_name = room_model.name if room_model is not None else f"0x{room_id:04X}"

    defeated_flags = _read_defeated_flags(env, room_id=room_id, clipdata=clipdata)
    mandatory_clear = getattr(combat_adapter, "MANDATORY_CLEAR_ROOMS", None)
    room_cleared_here = bool(
        isinstance(mandatory_clear, dict)
        and room_id in mandatory_clear
        and mandatory_clear[room_id] in defeated_flags
    ) or bool(
        room_id == getattr(combat_adapter, "ROOM_PLASMA", 0xD2AA)
        and callable(getattr(combat_adapter, "is_room_cleared", None))
        and combat_adapter.is_room_cleared(env, room_id)
    )

    door_targets_blk = logic.door_targets_from_clip(room_id, clipdata.clip, clipdata.bts)
    door_positions_px: dict[int, tuple[int, int]] = {
        nid: (bx * 16 + 8, by * 16 + 8) for nid, (bx, by) in door_targets_blk.items()
    }
    for nid, door_px in door_positions_px.items():
        if skills.is_elevator_node(room_model, nid):
            door_positions_px[nid] = skills.elevator_boarding_position(env, door_px)

    door_locks: dict[int, str] = {}
    door_cap_blocks: dict[int, tuple[int, int]] = {}
    open_doors: set[int] = set()
    for d in doors:
        nid = logic.match_door_node(
            room_id,
            bx=d.bx,
            by=d.by,
            width=clipdata.width,
            height=clipdata.height,
        )
        if nid is None:
            continue
        door_cap_blocks[nid] = (d.bx, d.by)
        if d.color == "blue":
            open_doors.add(nid)
            continue
        color = _resolve_beam_door_color(d, ram_buf) if d.color == "beam" else d.color
        if color == "gray":
            boss_done = room_id in combat_adapter.BOSS_ROOM_MAP and combat_adapter.is_boss_defeated(env, room_id)
            cleared_done = room_cleared_here
            bt_open = (
                d.plm_id == 0xBAF4
                and room_id != combat_adapter.ROOM_BOMB_TORIZO
                and 0 <= d.by < clipdata.height
                and 0 <= d.bx < clipdata.width
                and int(clipdata.clip[d.by, d.bx]) == 0x0
            )
            if boss_done or cleared_done or bt_open:
                door_locks[nid] = "blue"
                open_doors.add(nid)
                continue
        if color in _RECORDED_LOCK_COLORS:
            door_locks[nid] = color

    visible_items: dict[int, str] = {}
    item_positions_px: dict[int, tuple[int, int]] = {}
    item_plm_slots: dict[int, int] = {}
    item_plm_args: dict[int, int] = {}
    for it in items:
        nid = logic.match_item_node(
            room_id,
            bx=it.bx,
            by=it.by,
            width=clipdata.width,
            height=clipdata.height,
        )
        if nid is None and room_model is not None:
            item_nodes = [n for n in room_model.nodes.values() if n.node_type == "item"]
            if item_nodes:
                nid = min(
                    item_nodes,
                    key=lambda n: (
                        min(
                            (
                                math.hypot(it.bx - (cx * 16 + 8), it.by - (cy * 16 + 8))
                                for cx, cy in n.screen_cells
                            ),
                            default=float("inf"),
                        ),
                        n.node_id,
                    ),
                ).node_id
        if nid is None:
            continue
        visible_items[nid] = it.item_name
        item_positions_px[nid] = (it.px, it.py)
        item_plm_slots[nid] = it.slot
        item_plm_args[nid] = it.arg

    samus_px = (int(state.samus_x), int(state.samus_y))
    node_id = _match_samus_node(
        room_id,
        room_model,
        samus_px=samus_px,
        width_blocks=clipdata.width,
        height_blocks=clipdata.height,
        door_positions_px=door_positions_px,
        door_def_ptr=int(state.door_def_ptr),
        previous_room=previous_room,
        previous_door_ptr=previous_door_ptr,
        logic=logic,
    )

    return RoomPerception(
        room_id=room_id,
        room_name=room_name,
        node_id=node_id,
        samus_px=samus_px,
        width_blocks=clipdata.width,
        height_blocks=clipdata.height,
        door_locks=door_locks,
        visible_items=visible_items,
        item_positions_px=item_positions_px,
        item_plm_slots=item_plm_slots,
        door_positions_px=door_positions_px,
        defeated_boss_flags=defeated_flags,
        item_plm_args=item_plm_args,
        door_cap_blocks=door_cap_blocks,
        open_doors=frozenset(open_doors),
    )


# ---------------------------------------------------------------------------
# Intra-room guide + beam navigation
# ---------------------------------------------------------------------------


def _block_wram_addr(bx: int, by: int, width_blocks: int) -> int:
    return ram.ADDR_LEVEL_DATA + 2 * (by * width_blocks + bx)


def _trace_leg_breakables(
    clip: np.ndarray,
    bts: np.ndarray,
    guide: Sequence[tuple[int, int]],
    *,
    upward_shots_only: bool = False,
) -> tuple[list[tuple[int, int]], bool, bool]:
    """Scan tiles along a leg's polyline for breakable blocks (0xC / 0xF) and shoot direction."""
    if clip.size == 0 or len(guide) < 2:
        return [], False, False
    height, width = clip.shape
    found: list[tuple[int, int]] = []
    seen: set[tuple[int, int]] = set()
    needs_down = False
    needs_up = False

    def _visit(bx: int, by: int, dy_dir: int) -> None:
        nonlocal needs_down, needs_up
        if not (0 <= bx < width and 0 <= by < height):
            return
        if upward_shots_only and dy_dir >= 0:
            return
        if (bx, by) in seen:
            return
        seen.add((bx, by))
        c, _b = pathfind._resolve_tile(clip, bts, bx, by)
        if upward_shots_only and not (c == 0xC and _b is not None and (_b <= 7 or 0x40 <= _b <= 0x43)):
            return
        if c in (0xC, 0xF):
            found.append((bx, by))
            if dy_dir > 0:
                needs_down = True
            elif dy_dir < 0:
                needs_up = True

    for (ax, ay), (bx_px, by_px) in zip(guide, guide[1:]):
        x0, y0 = int(ax) // 16, int(ay) // 16
        x1, y1 = int(bx_px) // 16, int(by_px) // 16
        steps = max(abs(x1 - x0), abs(y1 - y0), 1)
        dy_dir = 1 if y1 > y0 else (-1 if y1 < y0 else 0)
        for s in range(steps + 1):
            bx = int(round(x0 + (x1 - x0) * (s / steps)))
            by = int(round(y0 + (y1 - y0) * (s / steps)))
            _visit(bx, by, dy_dir)
            if dy_dir != 0:
                # Also check 1 tile left/right in narrow vertical shafts (e.g. Bubble Mountain)
                _visit(bx - 1, by, dy_dir)
                _visit(bx + 1, by, dy_dir)

    return found, needs_down, needs_up


def _item_goal_config(
    env: Any,
    state: ram.SuperMetroidState,
    *,
    item_plm_slot: int | None,
    item_name: str | None,
) -> tuple[str, int, tuple[tuple[int, int, int], ...]]:
    """Build ``(goal, goal_items, goal_words)`` for collecting one live item."""
    norm = (item_name or "").strip().lower().replace(" ", "_").replace("-", "_")
    if norm in _ITEM_BIT_BY_NAME:
        mask = _ITEM_BIT_BY_NAME[norm]
        if not (state.collected_items & mask):
            return "item", mask, ()
    if norm in _BEAM_BIT_BY_NAME:
        mask = _BEAM_BIT_BY_NAME[norm]
        if not (state.collected_beams & mask):
            return "beam", mask, ()
    if norm in ("missile", "missiles"):
        return "missiles", int(state.max_missiles) + 5, ()
    if norm in ("super_missile", "super", "supers"):
        return "supers", int(state.max_super_missiles) + 5, ()
    if norm in ("power_bomb", "power_bombs", "pb"):
        return "power_bombs", int(state.max_power_bombs) + 5, ()
    if norm in ("energy_tank", "etank", "e_tank"):
        return "energy", int(state.max_health) + 100, ()
    if norm in ("reserve_tank", "reserve"):
        return "reserve", int(state.max_reserve_health) + 100, ()

    # Generic fallback (works for Map Rando "Nothing" 0xF700, duplicates, or unnamed items):
    # Check the item's collection bit in $7E:D870 first (flips on exact touch frame),
    # else fall back to PLM slot ID clearing to 0.
    if item_plm_slot is not None:
        ram_buf = np.asarray(env.get_ram(), dtype=np.uint8)
        arg_addr = plm.ADDR_PLM_ROOM_ARG + 2 * item_plm_slot
        if arg_addr + 1 < len(ram_buf):
            item_idx = int(ram_buf[arg_addr]) | (int(ram_buf[arg_addr + 1]) << 8)
            byte_off = item_idx >> 3
            bit = 1 << (item_idx & 7)
            if 0 <= byte_off <= 31:
                wram = ram.read_bank7e_wram(env)
                if byte_off < 31:
                    word_addr = ram.ADDR_ITEM_BITS + byte_off
                    word_bit = bit
                else:
                    word_addr = ram.ADDR_ITEM_BITS + 30
                    word_bit = bit << 8
                cur_word = int(wram[word_addr]) | (int(wram[word_addr + 1]) << 8)
                if not (cur_word & word_bit):
                    return "pickup", 0, ((word_addr, 1, cur_word | word_bit),)
        return "pickup", 0, ((plm.ADDR_PLM_ID + 2 * item_plm_slot, 1, 0),)

    return "region", 0, ()


def _find_nearby_door_cap_block(
    env: Any,
    target_px: tuple[int, int],
) -> tuple[int, int] | None:
    ram_buf = np.asarray(env.get_ram(), dtype=np.uint8)
    best: tuple[float, int, int] | None = None
    for d in plm.door_plms(ram_buf):
        dist = math.hypot(d.px - target_px[0], d.py - target_px[1])
        if dist <= 64.0 and (best is None or dist < best[0]):
            best = (dist, d.bx, d.by)
    return (best[1], best[2]) if best is not None else None


def _is_chozo_or_hidden_item(env: Any, item_plm_slot: int | None) -> bool:
    if item_plm_slot is None:
        return False
    ram_buf = np.asarray(env.get_ram(), dtype=np.uint8)
    addr = plm.ADDR_PLM_ID + 2 * item_plm_slot
    if addr + 1 >= len(ram_buf):
        return False
    pid = int(ram_buf[addr]) | (int(ram_buf[addr + 1]) << 8)
    cls = plm.classify_item_plm(pid)
    return cls is not None and cls[1] in ("chozo", "hidden")


def _wait_samus_controllable(
    session: Any, *, max_frames: int = 420, deadline: float | None = None
) -> int:
    """Wait out pending door transitions, elevator arrivals, and locked-control cutscenes."""
    env = session.env

    def _busy() -> bool:
        if ram.read_wram_u16(env, _ADDR_SAMUS_INPUT_HANDLER) == _SAMUS_INPUT_LOCKED:
            return True
        st = ram.parse_env_state(env)
        if int(st.room_id) == 0 or int(st.health) <= 0:
            return False
        if int(st.game_state) != ram.GS_ORDINARY or int(st.door_transition) != 0:
            return True
        return int(ram.read_wram_u16(env, skills._ADDR_ELEVATOR_STATUS)) == 3

    if not _busy():
        return 0
    idle = idle_action()
    frames = 0
    for _ in range(max_frames):
        if skills._deadline_exceeded(deadline) or not _busy():
            break
        session.step(idle, "maprando_wait_control")
        frames += 1
    return frames


def _wait_item_fanfare(
    session: Any, *, max_frames: int = 480, deadline: float | None = None
) -> int:
    """Wait until an item fanfare / message box closes and Samus regains control."""
    env = session.env
    frames = 0
    for _ in range(2):
        session.step(idle_action(), "maprando_item_fanfare_pre")
        frames += 1

    igt_start = ram.read_wram_u16(env, _ADDR_GAME_CLOCK_FRAMES)
    y_action = buttons("Y")
    idle = idle_action()
    resumed = False
    for i in range(max_frames):
        if skills._deadline_exceeded(deadline):
            break
        if ram.read_wram_u16(env, _ADDR_GAME_CLOCK_FRAMES) != igt_start and session.state.game_state == 8:
            resumed = True
            break
        session.step(y_action if (i % 2 == 0) else idle, "maprando_item_fanfare")
        frames += 1

    if resumed:
        for _ in range(4):
            session.step(idle, "maprando_item_settle")
            frames += 1
    return frames


def _wait_door_transition(
    session: Any,
    start_room_id: int,
    *,
    max_frames: int = 320,
    deadline: float | None = None,
    hold_action: np.ndarray | None = None,
    settle_frames: int = 2,
) -> tuple[bool, int]:
    """Wait out a room transition until ordinary gameplay in a new room."""
    step_act = hold_action if hold_action is not None else idle_action()
    frames = 0
    for _ in range(max_frames):
        if skills._deadline_exceeded(deadline):
            return False, frames
        st = session.state
        if (
            st.room_id != start_room_id
            and st.game_state == ram.GS_ORDINARY
            and st.door_transition == 0
        ):
            settle_act = step_act
            if (
                hold_action is None
                and int(st.room_id) == 0x9DC7
                and 90 <= int(st.samus_x) <= 166
                and int(st.samus_y) >= 660
                and int(st.vertical_direction) == 1
            ):
                # Spore Spawn bottom open-hatch arrival: never release A on the first
                # ordinary frames or Samus cancels her upward door jump and falls back out!
                settle_act = buttons("RIGHT", "B", "A")
            for _ in range(max(0, int(settle_frames))):
                session.step(settle_act, "maprando_door_settle")
                frames += 1
            return True, frames
        if st.health <= 0 or st.dead:
            return False, frames
        session.step(step_act, "maprando_door_wait")
        frames += 1
    st = session.state
    ok = st.room_id != start_room_id and st.game_state == ram.GS_ORDINARY and st.door_transition == 0
    return ok, frames


def _build_leg_spec(
    env: Any,
    clipdata: ram.RoomClipdata,
    caps: pathfind.InventoryCaps,
    leg: pathfind.GuideLeg,
    *,
    start_room_id: int,
    target_px: tuple[int, int],
    is_final: bool,
    goal_kind: str,
    item_plm_slot: int | None,
    item_name: str | None,
    lock_color: str | None,
    width: int,
    max_frames: int,
    tube: float,
    rom_path: str | None,
    jobs: int,
    max_drop_override: int | None = None,
    segment_climbing_override: bool | None = None,
    include_down_shoot: bool = False,
    pad_override: int | None = None,
    goal_y_override: tuple[int, int] | None = None,
) -> beam.BeamSpec:
    cur_state = ram.parse_env_state(env)
    breakables, needs_down, needs_up = _trace_leg_breakables(clipdata.clip, clipdata.bts, leg.guide)
    if include_down_shoot:
        needs_down = True

    is_yellow_lock = is_final and goal_kind == "door" and lock_color == "yellow"
    is_ammo_lock = is_final and goal_kind == "door" and lock_color in {"red", "green", "yellow"}
    needs_select = bool(is_ammo_lock or leg.needs_super or leg.needs_power_bomb)
    starts_morphed = int(cur_state.movement_type) == 4 or int(cur_state.pose) in (
        29, 30, 31, 49, 50, 65, 121, 122, 123, 124, 125, 126, 127, 128
    )
    needs_morph = bool(
        leg.needs_morph or leg.needs_bomb or is_yellow_lock or leg.needs_power_bomb or starts_morphed
    )
    needs_bomb = bool(leg.needs_bomb or is_yellow_lock or leg.needs_power_bomb)

    chords = list(beam.inventory_chords(
        caps, ascending=leg.ascending, needs_morph=needs_morph,
        needs_bomb=needs_bomb, needs_shoot=True, needs_select=needs_select,
    ))
    if needs_morph and leg.ascending:
        chords.extend(("L+D+A", "R+D+A"))
    if needs_down:
        chords.extend(("D+X", "R+l+X", "L+l+X"))
    if needs_up:
        chords.extend(("U+X", "U+A+X"))
    if is_yellow_lock or leg.needs_power_bomb:
        chords.extend(("X/-/-", "D/-/-"))
    if is_final and goal_kind == "item" and _is_chozo_or_hidden_item(env, item_plm_slot):
        chords.extend(("X", "R+B+X", "L+B+X"))
    if is_final and (goal_kind == "door" or leg.needs_shoot):
        chords.extend(("R+B+X", "L+B+X"))
    chords = list(dict.fromkeys(chords))

    watch_list = list(beam.inventory_watch(needs_select=needs_select, needs_speed=caps.speed_booster, needs_spikes=True))
    if breakables or (is_final and goal_kind in ("door", "item")):
        watch_list.append((skills.ADDR_PROJECTILE_COUNT, 1))
    if needs_bomb and caps.bombs:
        watch_list.append((skills.ADDR_BOMB_COUNTER, 1))
    if (is_final and goal_kind == "door" and lock_color == "red" and cur_state.missiles > 0):
        watch_list.append((ram.ADDR_MISSILES, 1))
    if (
        (
            is_final
            and goal_kind == "door"
            and (lock_color == "green" or (lock_color == "red" and cur_state.missiles == 0))
        )
        or leg.needs_super
    ) and cur_state.super_missiles > 0:
        watch_list.append((ram.ADDR_SUPER_MISSILES, 1))
    if ((is_final and goal_kind == "door" and lock_color == "yellow") or leg.needs_power_bomb) and cur_state.power_bombs > 0:
        watch_list.append((ram.ADDR_POWER_BOMBS, 1))
    watch = tuple(dict.fromkeys(watch_list))

    reward_list = [(_block_wram_addr(bx, by, clipdata.width), 4096, 0, 120.0) for bx, by in breakables[:8]]
    if is_final and goal_kind == "door":
        cap_blk = _find_nearby_door_cap_block(env, target_px)
        if cap_blk is not None:
            reward_list.append((_block_wram_addr(cap_blk[0], cap_blk[1], clipdata.width), 4096, 0, 150.0))

    goal, goal_items, goal_words = "region", 0, ()
    gx, gy = target_px if is_final else leg.guide[-1]
    pad = 28
    if is_final and goal_kind == "door":
        goal, pad = "door", 56
    elif is_final and goal_kind == "item":
        goal, goal_items, goal_words = _item_goal_config(env, cur_state, item_plm_slot=item_plm_slot, item_name=item_name)
        pad = 48
    if pad_override is not None:
        pad = pad_override

    use_climbing = leg.ascending if segment_climbing_override is None else segment_climbing_override
    need_footing = use_climbing
    max_drop = (64 if max_drop_override is None else max_drop_override) if need_footing else 0
    miss_cost, footing_quota = (30.0, 0.25) if use_climbing else (0.0, 0.0)
    max_damage = max(1, cur_state.health - 20) if cur_state.health > 20 else max(1, cur_state.health - 1)
    energy_weight = 8.0 if int(cur_state.health) >= 60 else 15.0

    need_list: tuple[tuple[int, int, int], ...] = ()
    if (
        goal_kind != "item"
        and not is_yellow_lock
        and not leg.needs_power_bomb
        and cur_state.power_bombs > 0
        and cur_state.power_bombs <= cur_state.max_power_bombs
    ):
        need_list = tuple(
            (ram.ADDR_POWER_BOMBS, 1, v)
            for v in range(int(cur_state.power_bombs), int(cur_state.max_power_bombs) + 1)
        )
    elif (
        goal_kind != "item"
        and not leg.needs_super
        and not (is_final and goal_kind == "door" and lock_color in ("red", "green"))
        and cur_state.super_missiles > 0
        and cur_state.super_missiles <= cur_state.max_super_missiles
    ):
        need_list = tuple(
            (ram.ADDR_SUPER_MISSILES, 1, v)
            for v in range(int(cur_state.super_missiles), int(cur_state.max_super_missiles) + 1)
        )

    return beam.BeamSpec(
        room=start_room_id, guide=leg.guide, chords=tuple(chords),
        goal_x=(gx - pad, gx + pad),
        goal_y=goal_y_override if goal_y_override is not None else (gy - pad, gy + pad),
        goal=goal, goal_items=goal_items, goal_words=goal_words,
        width=width, tube=tube, energy_weight=energy_weight, max_damage=max_damage, max_frames=max_frames,
        jobs=jobs, watch=watch, reward=tuple(reward_list), need=need_list,
        max_drop=max_drop, miss_cost=miss_cost, footing_quota=footing_quota,
        segment_climbing=use_climbing, lookahead_segs=6, rom_path=rom_path,
        # Bomb fuses (~60f) and Power Bomb fuses (~110f) read as no progress; give bomb legs
        # the long stall window so a two-layer bomb floor is not pruned mid-fuse.
        stall_depths=75 if (leg.needs_power_bomb or is_yellow_lock or leg.needs_bomb) else 45,
    )


def _merge_guide_legs(legs: Sequence[pathfind.GuideLeg]) -> pathfind.GuideLeg:
    pts: list[tuple[int, int]] = []
    for leg in legs:
        for p in leg.guide:
            if not pts or pts[-1] != p:
                pts.append(p)
    if len(pts) == 1:
        pts.append(pts[0])
    gx, gy = pts[-1]
    return pathfind.GuideLeg(
        guide=tuple(pts),
        ascending=any(leg.ascending for leg in legs),
        needs_morph=any(leg.needs_morph for leg in legs),
        needs_bomb=any(leg.needs_bomb for leg in legs),
        needs_shoot=any(leg.needs_shoot for leg in legs),
        needs_power_bomb=any(leg.needs_power_bomb for leg in legs),
        needs_super=any(leg.needs_super for leg in legs),
        goal_x=(gx - 24, gx + 24),
        goal_y=(gy - 24, gy + 24),
    )


def _split_long_legs(
    legs: Sequence[pathfind.GuideLeg],
    *,
    max_arc_px: float = 1300.0,
) -> list[pathfind.GuideLeg]:
    """Split extra-long multi-screen legs (e.g. flat run + climb across Landing Site)."""
    out: list[pathfind.GuideLeg] = []

    def _split_one(leg: pathfind.GuideLeg) -> None:
        pts = leg.guide
        if len(pts) < 3:
            out.append(leg)
            return
        cum = [0.0]
        for (ax, ay), (bx, by) in zip(pts, pts[1:]):
            cum.append(cum[-1] + math.hypot(bx - ax, by - ay))
        total = cum[-1]
        if total <= max_arc_px:
            out.append(leg)
            return

        split_idx: int | None = None
        if leg.ascending:
            # Prefer splitting right at the base of a vertical climb after a long flat run.
            for i in range(1, len(pts) - 1):
                if cum[i] >= 400.0 and pts[i + 1][1] < pts[i][1] - 32:
                    split_idx = i
                    break
        if split_idx is None:
            half = total * 0.5
            split_idx = min(range(1, len(pts) - 1), key=lambda i: abs(cum[i] - half))

        first_pts = pts[: split_idx + 1]
        second_pts = pts[split_idx:]
        for sub_pts in (first_pts, second_pts):
            gx, gy = sub_pts[-1]
            sub_asc = sub_pts[-1][1] < sub_pts[0][1] - 32
            sub_leg = pathfind.GuideLeg(
                guide=sub_pts,
                ascending=sub_asc,
                needs_morph=leg.needs_morph,
                needs_bomb=leg.needs_bomb,
                needs_shoot=leg.needs_shoot,
                needs_power_bomb=leg.needs_power_bomb,
                needs_super=leg.needs_super,
                goal_x=(gx - 24, gx + 24),
                goal_y=(gy - 24, gy + 24),
            )
            _split_one(sub_leg)

    for leg in legs:
        _split_one(leg)
    return out


def _build_donor_repair_legs(
    guide_px: Sequence[tuple[int, int]],
    clipdata: ram.RoomClipdata,
    caps: pathfind.InventoryCaps,
    target_px: tuple[int, int],
    *,
    fallback_legs: Sequence[pathfind.GuideLeg] = (),
) -> list[pathfind.GuideLeg]:
    """Build bounded beam-repair leg(s) directly from a banked donor's remaining ``(x, y)`` trace."""
    pts = [(int(p[0]), int(p[1])) for p in guide_px]
    if not pts:
        return []
    tgt = (int(target_px[0]), int(target_px[1]))
    if len(pts) == 1:
        pts.append(tgt)
    elif math.hypot(pts[-1][0] - tgt[0], pts[-1][1] - tgt[1]) > 16.0:
        pts.append(tgt)

    ascending = (pts[-1][1] < pts[0][1] - 24) or any(
        y1 < y0 - 24 for (_, y0), (_, y1) in zip(pts, pts[1:])
    )
    breakables, _, _ = _trace_leg_breakables(clipdata.clip, clipdata.bts, pts)
    needs_shoot = bool(breakables) or any(getattr(l, "needs_shoot", False) for l in fallback_legs)
    needs_morph = any(getattr(l, "needs_morph", False) for l in fallback_legs)
    needs_bomb = any(getattr(l, "needs_bomb", False) for l in fallback_legs)
    needs_pb = any(getattr(l, "needs_power_bomb", False) for l in fallback_legs)
    needs_super = any(getattr(l, "needs_super", False) for l in fallback_legs)

    clip, bts = clipdata.clip, clipdata.bts
    if clip.size > 0:
        h, w = clip.shape
        for bx, by in breakables:
            if 0 <= bx < w and 0 <= by < h:
                c, b = pathfind._resolve_tile(clip, bts, bx, by)
                if c == 0xF:
                    needs_morph = needs_morph or caps.morph
                    needs_bomb = needs_bomb or caps.bombs
                elif c == 0xC and b is not None:
                    if b in (0x08, 0x09):
                        needs_pb = needs_pb or caps.power_bombs
                        needs_morph = needs_morph or caps.morph
                    elif b in (0x0A, 0x0B):
                        needs_super = needs_super or caps.supers
        if caps.morph and not needs_morph:
            for px, py in pts:
                bx, by = px // 16, py // 16
                if 0 <= bx < w and 1 <= by < h - 1:
                    above = int(clip[by - 1, bx])
                    below = int(clip[by + 1, bx])
                    if above in (0x8, 0xA, 0xB, 0xC, 0xF) and below in (0x8, 0xA, 0xB, 0xC, 0xF):
                        needs_morph = True
                        break

    gx, gy = pts[-1]
    climb_dy = max(0, pts[0][1] - min(y for _, y in pts))
    needs_wj = (not caps.space_jump) and ascending and climb_dy >= 80
    donor_leg = pathfind.GuideLeg(
        guide=tuple(pts),
        ascending=ascending,
        needs_morph=needs_morph,
        needs_bomb=needs_bomb,
        needs_shoot=needs_shoot,
        needs_power_bomb=needs_pb,
        needs_super=needs_super,
        needs_wall_jump=needs_wj,
        goal_x=(gx - 28, gx + 28),
        goal_y=(gy - 28, gy + 28),
    )
    split = _split_long_legs([donor_leg], max_arc_px=750.0)
    if needs_wj:
        out_legs: list[pathfind.GuideLeg] = []
        for sl in split:
            sub_dy = max(0, sl.guide[0][1] - min(y for _, y in sl.guide))
            out_legs.append(pathfind.GuideLeg(
                guide=sl.guide,
                ascending=sl.ascending,
                needs_morph=sl.needs_morph,
                needs_bomb=sl.needs_bomb,
                needs_shoot=sl.needs_shoot,
                needs_power_bomb=sl.needs_power_bomb,
                needs_super=sl.needs_super,
                needs_wall_jump=sl.ascending and sub_dy >= 64,
                goal_x=sl.goal_x,
                goal_y=sl.goal_y,
            ))
        return out_legs
    return split


def _add_meta_cost(
    nav_meta: dict[str, Any] | None,
    *,
    search_wall_s: float = 0.0,
    simulated_frames: int = 0,
    state_restores: int = 0,
) -> None:
    if nav_meta is None:
        return
    if search_wall_s > 0.0:
        nav_meta["search_wall_s"] = round(float(nav_meta.get("search_wall_s", 0.0)) + search_wall_s, 4)
    if simulated_frames > 0:
        nav_meta["simulated_frames"] = int(nav_meta.get("simulated_frames", 0)) + int(simulated_frames)
    if state_restores > 0:
        nav_meta["state_restores"] = int(nav_meta.get("state_restores", 0)) + int(state_restores)


def _restore_snapshot(
    session: Any,
    blob: bytes,
    frame: int | None = None,
    *,
    nav_meta: dict[str, Any] | None = None,
) -> None:
    prev_frame = int(getattr(session, "frame", 0))
    session.env.em.set_state(blob)
    if frame is not None:
        session.frame = frame
        rec = getattr(session, "frames", None)
        if isinstance(rec, list) and len(rec) > frame:
            del rec[frame:]
    rolled_back = max(0, prev_frame - int(frame)) if frame is not None else 0
    _add_meta_cost(nav_meta, simulated_frames=rolled_back, state_restores=1)
    if hasattr(session, "sync_state"):
        session.sync_state()
    else:
        session.state = ram.parse_env_state(session.env, frame=int(getattr(session, "frame", 0)))


def _run_beam_search(
    snap: bytes,
    spec: beam.BeamSpec,
    *,
    keep: int = 1,
    rom_path: str | None = None,
    log: Callable[[str], None] | None = None,
    deadline: float | None = None,
    nav_meta: dict[str, Any] | None = None,
) -> list[beam.BeamHit]:
    t0 = time.monotonic()
    dl_kw = skills._deadline_kwargs(beam.beam_search, deadline)
    hits = beam.beam_search(snap, spec, keep=keep, rom_path=rom_path, log=log, **dl_kw)
    _add_meta_cost(
        nav_meta,
        search_wall_s=time.monotonic() - t0,
        simulated_frames=estimate_beam_simulated_frames(spec, hits),
    )
    return hits


def _replay_actions(
    session: Any,
    actions: np.ndarray,
    label: str,
    *,
    start_room_id: int | None = None,
    nav_meta: dict[str, Any] | None = None,
) -> int:
    last_px: tuple[int, int] | None = None
    for row in actions:
        st = session.step(row, label)
        if (
            start_room_id is not None
            and int(st.room_id) == start_room_id
            and int(st.game_state) == ram.GS_ORDINARY
        ):
            last_px = (int(st.samus_x), int(st.samus_y))
    if nav_meta is not None and last_px is not None:
        nav_meta["last_in_room_px"] = list(last_px)
    return int(len(actions))


def _live_enemy_positions(session: Any) -> tuple[tuple[int, int], ...]:
    try:
        enemies = list_enemies(session)
    except Exception:
        return ()
    out: list[tuple[int, int]] = []
    for e in enemies:
        hp = int(getattr(e, "hp", 1) or 0)
        ex = getattr(e, "x", None)
        ey = getattr(e, "y", None)
        if hp > 0 and ex is not None and ey is not None:
            out.append((int(ex), int(ey)))
    return tuple(out)


def _split_tall_walljump_legs(
    legs: Sequence[pathfind.GuideLeg],
    *,
    caps: pathfind.InventoryCaps,
    max_dy_px: int = 420,
) -> list[pathfind.GuideLeg]:
    """Subdivide tall vertical non-SJ wall-jump legs (e.g. 1,500px Climb shaft) into reachable segments."""
    if caps.space_jump:
        return list(legs)
    out: list[pathfind.GuideLeg] = []
    for leg in legs:
        if not (leg.needs_wall_jump and leg.ascending and len(leg.guide) >= 2):
            out.append(leg)
            continue
        y0, y1 = int(leg.guide[0][1]), int(leg.guide[-1][1])
        dy = y0 - y1
        if dy < 512:
            out.append(leg)
            continue
        n_segs = max(2, int(math.ceil(dy / float(max_dy_px))))
        pts = [(int(p[0]), int(p[1])) for p in leg.guide]
        prev_pt = pts[0]
        for seg_i in range(1, n_segs + 1):
            frac = seg_i / float(n_segs)
            if seg_i == n_segs:
                end_pt = pts[-1]
            else:
                tgt_y = int(round(y0 - dy * frac))
                interp_x = pts[-1][0]
                for (ax, ay), (bx, by) in zip(pts, pts[1:]):
                    if (ay >= tgt_y >= by) or (by >= tgt_y >= ay):
                        t = (tgt_y - ay) / float(by - ay) if by != ay else 0.0
                        interp_x = int(round(ax + (bx - ax) * max(0.0, min(1.0, t))))
                        break
                end_pt = (interp_x, tgt_y)
            sub_pts = (prev_pt, end_pt)
            out.append(pathfind.GuideLeg(
                guide=sub_pts,
                ascending=(end_pt[1] < prev_pt[1] - 24),
                needs_morph=leg.needs_morph,
                needs_bomb=leg.needs_bomb,
                needs_shoot=leg.needs_shoot,
                needs_power_bomb=leg.needs_power_bomb,
                needs_super=leg.needs_super,
                needs_wall_jump=(end_pt[1] < prev_pt[1] - 48),
                goal_x=(end_pt[0] - 28, end_pt[0] + 28),
                goal_y=(end_pt[1] - 28, end_pt[1] + 28),
            ))
            prev_pt = end_pt
    return out


def _filtered_macro_actions(
    env: Any,
    caps: pathfind.InventoryCaps,
    state: ram.SuperMetroidState,
    strat_names: Sequence[str] = (),
) -> tuple[tuple[str, tuple[str, ...]], ...]:
    """Prune inapplicable macro_search actions (e.g. 70f SJ falls without Space Jump)."""
    all_macros = getattr(macro_search, "MACROS", ())
    if not all_macros:
        return ()
    has_shots = False
    try:
        has_shots = bool(macro_search.shot_block_cells(env).size > 0)
    except Exception:
        has_shots = True
    has_kill = any("kill" in str(s).lower() for s in strat_names)
    keep_shoot = has_shots or has_kill
    filtered = tuple(
        (kind, d)
        for kind, d in all_macros
        if not (kind == "sj" and not caps.space_jump)
        and not (kind == "super" and int(getattr(state, "super_missiles", 0)) <= 0)
        and not (kind in ("shoot", "shootA", "shootspin") and not keep_shoot)
    )
    return filtered or tuple(all_macros)


def _plan_guide_legs(
    clip: np.ndarray,
    bts: np.ndarray | None,
    start_px: tuple[int, int],
    target_px: tuple[int, int],
    caps: pathfind.InventoryCaps,
    *,
    max_arc_px: float = 900.0,
    avoid_px: Sequence[tuple[int, int]] = (),
) -> list[pathfind.GuideLeg]:
    legs = pathfind.build_guide_legs(
        clip, start_px, target_px, bts=bts, caps=caps, goal_radius_px=24
    ) or pathfind.build_guide_legs(
        clip, start_px, target_px, bts=bts, caps=caps, goal_radius_px=24, allow_spikes=True
    )
    if not legs:
        return []
    split = pathfind.split_long_guide_legs(
        clip, bts, legs, max_arc_px=max_arc_px, goal_radius_px=24, caps=caps, avoid_px=avoid_px
    )
    return _split_tall_walljump_legs(split, caps=caps)


def _execute_legs_tier1(
    session: Any,
    legs: Sequence[pathfind.GuideLeg],
    *,
    clipdata: ram.RoomClipdata,
    caps: pathfind.InventoryCaps,
    start_room_id: int,
    target_px: tuple[int, int],
    goal_kind: str,
    use_rom: str | None,
    item_plm_slot: int | None,
    item_name: str | None,
    lock_color: str | None,
    is_elevator: bool,
    use_reactive: bool,
    width: int,
    max_frames_per_leg: int,
    jobs: int,
    elevator_direction: str | None = None,
    door_direction: str | None = None,
    suitless_water: bool = False,
    strat_names: Sequence[str] = (),
    retry_attempt: int = 0,
    deadline: float | None = None,
    log: Callable[[str], None] | None,
    nav_meta: dict[str, Any] | None = None,
) -> tuple[bool, int, str, bool]:
    """Run Tier-1 deterministic skills + beam search over grounded guide legs."""
    env = session.env
    start_snap = env.em.get_state()
    start_frame = int(getattr(session, "frame", 0))
    total_frames, all_legs_ok, fail_reason, used_walljump = 0, True, "", False

    def _note_depth(n: int) -> None:
        if nav_meta is not None:
            nav_meta["search_depth"] = max(int(nav_meta.get("search_depth", 0)), int(n))

    def _mk_spec(
        use_leg: pathfind.GuideLeg,
        tgt: tuple[int, int],
        *,
        is_final: bool,
        gkind: str,
        w: int,
        mf: int,
        tube: float = 64.0,
        slot: int | None = item_plm_slot,
        iname: str | None = item_name,
        lcolor: str | None = lock_color,
        **extra: Any,
    ) -> beam.BeamSpec:
        return _build_leg_spec(
            env, clipdata, caps, use_leg,
            start_room_id=start_room_id, target_px=tgt, is_final=is_final, goal_kind=gkind,
            item_plm_slot=slot, item_name=iname, lock_color=lcolor,
            width=w, max_frames=mf, tube=tube, rom_path=use_rom, jobs=jobs, **extra,
        )

    def _compute_lock_approach_px() -> tuple[tuple[int, int], tuple[int, int], tuple[int, int] | None, bool]:
        cap_blk = _find_nearby_door_cap_block(env, target_px)
        cap_px = (cap_blk[0] * 16 + 8, cap_blk[1] * 16 + 8) if cap_blk is not None else target_px
        # Side door PLMs live on the top tile of a 4-tile hatch; keep Samus's standing Y
        # clamped inside the hatch span so she never stops beneath the door ledge.
        is_side_cap = (
            cap_blk is not None
            and abs(cap_px[1] - target_px[1]) <= 64
            and door_direction not in ("up", "down")
        )
        if is_side_cap and cap_blk is not None:
            approach_px = (cap_px[0], target_px[1])
            y_lo = max(target_px[1] - 48, cap_blk[1] * 16 + 8)
            y_hi = min(target_px[1] + 24, cap_blk[1] * 16 + 56)
            ap_goal_y: tuple[int, int] | None = (y_lo, y_hi) if y_lo <= y_hi else None
        elif cap_blk is not None and door_direction == "up":
            # Ceiling hatch PLM sits at the left edge of a 4-tile hatch; stage directly beneath it.
            approach_px = (cap_px[0] + 24, cap_blk[1] * 16 + 56)
            ap_goal_y = None
        elif cap_blk is not None and door_direction == "down":
            # Floor hatch PLM sits at the left edge of a 4-tile hatch; stage directly on top of it.
            approach_px = (cap_px[0] + 24, max(8, cap_blk[1] * 16 - 24))
            ap_goal_y = None
        else:
            approach_px = target_px
            ap_goal_y = None
        return cap_px, approach_px, ap_goal_y, is_side_cap

    def _unlock_and_enter_door(
        cap_px: tuple[int, int],
        *,
        tier_prefix: str,
    ) -> tuple[bool, int, list[Any]]:
        """Open a locked door cap and enter it via reactive nav or short blue-door beam."""
        assert lock_color is not None
        opened, open_f = skills.open_locked_door_at_cap(
            session, cap_px, lock_color, door_direction=door_direction, deadline=deadline,
        )
        added = open_f
        if not opened or skills._deadline_exceeded(deadline):
            return False, added, []
        if int(session.state.room_id) != start_room_id:
            if nav_meta is not None:
                nav_meta["tier"] = f"{tier_prefix}+unlock"
            return True, added, []
        if use_reactive:
            r_end = reactive_nav.run_reactive_nav(
                session, target_px, goal_kind="door", lock_color="blue",
                max_frames=240, restore_on_fail=True, capture_best_snapshot=False, deadline=deadline,
            )
            if r_end.reached:
                added += r_end.frames
                if nav_meta is not None:
                    nav_meta["tier"] = f"{tier_prefix}+unlock+reactive"
                    if r_end.last_in_room_px is not None:
                        nav_meta["last_in_room_px"] = list(r_end.last_in_room_px)
                return True, added, []
            _add_meta_cost(nav_meta, simulated_frames=r_end.frames, state_restores=1)
        if skills._deadline_exceeded(deadline):
            return False, added, []
        post_snap = env.em.get_state()
        post_leg = pathfind.GuideLeg(
            guide=((session.state.samus_x, session.state.samus_y), target_px),
            ascending=False, needs_morph=False, needs_bomb=False, needs_shoot=True,
            needs_power_bomb=False, needs_super=False,
            goal_x=(target_px[0] - 48, target_px[0] + 48),
            goal_y=(target_px[1] - 48, target_px[1] + 48),
        )
        post_spec = _mk_spec(
            post_leg, target_px, is_final=True, gkind="door", w=120, mf=240,
            tube=96.0, slot=None, iname=None, lcolor="blue",
        )
        post_hits = _run_beam_search(
            post_snap, post_spec, keep=6, rom_path=use_rom, log=log, deadline=deadline, nav_meta=nav_meta
        )
        return bool(post_hits), added, list(post_hits)

    def _commit_beam_hits(
        snap_before: bytes,
        frame_before: int,
        cand_hits: Sequence[Any],
        label: str,
        *,
        verify_door: bool,
    ) -> tuple[bool, int, bool, str]:
        """Replay beam hits; on final door legs verify door-transition survival across top hits."""
        if not cand_hits:
            return False, 0, False, ""
        if not verify_door:
            rf = _replay_actions(
                session, cand_hits[0].actions, label, start_room_id=start_room_id, nav_meta=nav_meta,
            )
            return True, rf, False, ""
        for h_i, hit in enumerate(cand_hits):
            if h_i > 0:
                _restore_snapshot(session, snap_before, frame_before, nav_meta=nav_meta)
            rf = _replay_actions(
                session, hit.actions, label, start_room_id=start_room_id, nav_meta=nav_meta,
            )
            st_post = session.state
            if (
                int(st_post.room_id) == start_room_id
                and int(st_post.game_state) == ram.GS_ORDINARY
                and int(st_post.door_transition) == 0
            ):
                # Mocked/non-transition replay (e.g. unit tests): let outer caller settle.
                return True, rf, False, ""
            if nav_meta is not None and int(st_post.room_id) == start_room_id:
                nav_meta["last_in_room_px"] = [int(st_post.samus_x), int(st_post.samus_y)]
            ok_d, wf = _wait_door_transition(session, start_room_id, deadline=deadline)
            if ok_d:
                return True, rf + wf, True, ""
            if skills._deadline_exceeded(deadline):
                _restore_snapshot(session, snap_before, frame_before, nav_meta=nav_meta)
                return False, rf + wf, False, "deadline_exceeded"
        _restore_snapshot(session, snap_before, frame_before, nav_meta=nav_meta)
        return False, 0, False, "door_transition_timeout"

    for idx, leg in enumerate(legs):
        if skills._deadline_exceeded(deadline):
            all_legs_ok, fail_reason = False, "deadline_exceeded"
            break
        is_final = idx == len(legs) - 1
        leg_goal_kind = ("region" if is_elevator else goal_kind) if is_final else "region"
        leg_target_px = target_px if is_final else leg.guide[-1]

        if idx > 0 and use_reactive and not leg.needs_wall_jump and lock_color != "gray":
            rres = reactive_nav.run_reactive_nav(
                session, target_px, goal_kind=goal_kind, lock_color=lock_color,
                item_plm_slot=item_plm_slot, item_name=item_name,
                is_elevator=is_elevator, elevator_dir=elevator_direction,
                max_frames=max(720, max_frames_per_leg), restore_on_fail=True,
                capture_best_snapshot=False, deadline=deadline,
            )
            if nav_meta is not None:
                nav_meta["post_leg_reactive_stop"] = rres.reason
                if rres.last_in_room_px is not None and rres.reached:
                    nav_meta["last_in_room_px"] = list(rres.last_in_room_px)
            if rres.reason == "deadline_exceeded":
                all_legs_ok, fail_reason = False, "deadline_exceeded"
                break
            if rres.reached:
                total_frames += rres.frames
                if nav_meta is not None:
                    nav_meta["tier"] = "walljump+reactive" if used_walljump else "beam+reactive"
                return True, total_frames, "ok", True
            _add_meta_cost(nav_meta, simulated_frames=rres.frames, state_restores=1)

        leg_arc = sum(math.hypot(bx - ax, by - ay) for (ax, ay), (bx, by) in zip(leg.guide, leg.guide[1:]))

        if leg.needs_wall_jump and not caps.space_jump:
            wj_budget = min(max_frames_per_leg, max(420, int(leg_arc * 0.95)))
            escalated = retry_attempt >= 1
            overhead_blocks: tuple[int, ...] = ()
            if leg.needs_shoot:
                live = ram.read_room_clipdata(env)
                blocks, _, _ = _trace_leg_breakables(live.clip, live.bts, leg.guide, upward_shots_only=True)
                overhead_blocks = tuple(_block_wram_addr(x, y, live.width) for x, y in blocks[:8])
            wj_locked_door = (
                is_final
                and leg_goal_kind == "door"
                and lock_color in {"red", "green", "yellow", "gadora"}
            )
            wj_cap_px = leg_target_px
            wj_climb_target = leg_target_px
            wj_climb_kind = leg_goal_kind
            if wj_locked_door:
                # Wall-jump chords have no weapon-select button, so climb to the ledge in front
                # of the locked cap first, then unlock + enter via the shared locked-door helper.
                wj_cap_px, wj_climb_target, _, _ = _compute_lock_approach_px()
                wj_climb_kind = "region"
            wj_goal, wj_goal_items, wj_goal_words, wj_shoot = None, 0, (), False
            if is_final and leg_goal_kind == "item":
                wj_goal, wj_goal_items, wj_goal_words = _item_goal_config(
                    env, ram.parse_env_state(env), item_plm_slot=item_plm_slot, item_name=item_name,
                )
                wj_shoot = _is_chozo_or_hidden_item(env, item_plm_slot) or leg.needs_shoot
            has_kill_strat = any("kill" in str(s).lower() for s in strat_names)
            g_xs = [int(p[0]) for p in leg.guide]
            g_ys = [int(p[1]) for p in leg.guide]
            live_foes_px = _live_enemy_positions(session)
            has_climb_enemies = bool(
                g_xs
                and any(
                    min(g_xs) - 64 <= ex <= max(g_xs) + 64 and min(g_ys) - 64 <= ey <= max(g_ys) + 64
                    for ex, ey in live_foes_px
                )
            )
            cur_hp_wj = int(ram.parse_env_state(env).health)
            if has_kill_strat or (has_climb_enemies and (escalated or cur_hp_wj <= 30)):
                wj_shoot = True
            wj_mf = int(wj_budget * 1.25) if escalated else wj_budget
            leg_dy = abs(int(leg.guide[0][1]) - int(leg.guide[-1][1]))
            base_max_drop = 128 if (escalated or leg_dy >= 240) else 80
            _note_depth(wj_mf)
            wj_t0 = time.monotonic()
            wj_ok, wj_frames, _wj_detail = skills.climb_wall_jump_leg(
                session, leg.guide, wj_climb_target,
                goal_kind=wj_climb_kind, goal=wj_goal, goal_items=wj_goal_items,
                goal_words=wj_goal_words, include_shoot=wj_shoot,
                include_morph=leg.needs_morph, include_bomb=(leg.needs_bomb and leg.needs_morph),
                overhead_blocks=overhead_blocks,
                rom_path=use_rom,
                width=min(max(int(width * 1.4), 220), 260) if escalated else max(width, 160),
                max_frames=wj_mf, jobs=jobs,
                stall_depths=75 if escalated else 55, simplify_eps=20.0 if escalated else 52.0,
                tube=128.0 if escalated else 96.0, max_drop=base_max_drop,
                deadline=deadline, log=log, nav_meta=nav_meta,
            )
            # Local per-leg escalation on wall-jump miss (mirrors regular beam wide_spec retry)
            # so solved prefix legs are not discarded when only one chimney leg needs wider search.
            # Skip redundant second pass on tight deadlines so macro_search gets time to run.
            if (
                not wj_ok
                and not escalated
                and _wj_detail != "deadline_exceeded"
                and not skills._deadline_exceeded(deadline)
                and (deadline is None or (deadline - time.monotonic()) >= 22.0)
            ):
                _add_meta_cost(nav_meta, state_restores=1)
                esc_mf = int(wj_budget * 1.35)
                _note_depth(esc_mf)
                wj_ok, wj_frames, _wj_detail = skills.climb_wall_jump_leg(
                    session, leg.guide, wj_climb_target,
                    goal_kind=wj_climb_kind, goal=wj_goal, goal_items=wj_goal_items,
                    goal_words=wj_goal_words, include_shoot=(wj_shoot or has_climb_enemies or has_kill_strat),
                    include_morph=leg.needs_morph, include_bomb=(leg.needs_bomb and leg.needs_morph),
                    overhead_blocks=overhead_blocks,
                    rom_path=use_rom,
                    width=min(max(int(width * 1.4), 220), 260),
                    max_frames=esc_mf, jobs=jobs,
                    stall_depths=75, simplify_eps=20.0,
                    tube=128.0, max_drop=144,
                    deadline=deadline, log=log, nav_meta=nav_meta,
                )
            wj_dt = time.monotonic() - wj_t0
            wj_closed_loop = "closed_loop" in str(_wj_detail) or (
                nav_meta is not None and nav_meta.get("tier") == "walljump_closed_loop"
            )
            if not wj_closed_loop:
                _add_meta_cost(
                    nav_meta,
                    search_wall_s=wj_dt,
                    state_restores=0 if wj_ok else 1,
                )
            if nav_meta is not None:
                nav_meta["wj_detail"] = _wj_detail
                nav_meta.setdefault("attempted_controller", "walljump")
            if wj_ok:
                total_frames += wj_frames
                used_walljump = True
                if wj_locked_door:
                    u_ok, u_f, u_hits = _unlock_and_enter_door(wj_cap_px, tier_prefix="walljump")
                    total_frames += u_f
                    if u_ok:
                        if u_hits:
                            post_snap = env.em.get_state()
                            post_frame = int(getattr(session, "frame", 0))
                            c_ok, c_f, _c_done, c_err = _commit_beam_hits(
                                post_snap, post_frame, u_hits, f"maprando_wj_unlock_{idx}",
                                verify_door=not is_elevator,
                            )
                            total_frames += c_f
                            if not c_ok:
                                all_legs_ok = False
                                fail_reason = c_err or "door_transition_timeout"
                                break
                        return True, total_frames, "ok", True
                    all_legs_ok = False
                    fail_reason = "deadline_exceeded" if skills._deadline_exceeded(deadline) else f"leg_{idx}_walljump_lock_open_failed"
                    break
                if is_final and leg_goal_kind == "door":
                    if nav_meta is not None:
                        nav_meta["tier"] = "walljump"
                    return True, total_frames, "ok", True
                continue
            if _wj_detail == "deadline_exceeded" or skills._deadline_exceeded(deadline):
                all_legs_ok = False
                fail_reason = "deadline_exceeded"
                break
            # Hybrid morph/bomb climbs (e.g. Parlor, Botwoon, GHZ) can fall through to full
            # inventory beam search when wall-jump search misses cleanly before the deadline.
            if not (leg.needs_morph or leg.needs_bomb):
                all_legs_ok = False
                fail_reason = f"leg_{idx}_walljump_{_wj_detail.removeprefix('wall_jump_') or 'no_hit'}"
                break

        if suitless_water:
            leg_budget = min(max_frames_per_leg * 2, max(360, int(leg_arc * 1.6)))
        else:
            leg_budget = min(max_frames_per_leg, max(240, int(leg_arc * 0.85)))
        if is_final and leg_goal_kind == "door" and lock_color == "yellow":
            # Power Bomb select + morph + ~110f fuse + walk-in needs extra headroom past approach.
            leg_budget = min(max_frames_per_leg, leg_budget + 180)
        leg_snap, leg_frame = env.em.get_state(), int(getattr(session, "frame", 0))
        _note_depth(leg_budget)
        if nav_meta is not None:
            nav_meta["attempted_controller"] = "beam"
        verify_final_door = is_final and leg_goal_kind == "door" and not is_elevator
        beam_keep = 6 if verify_final_door else 1
        is_locked_door = (
            is_final
            and leg_goal_kind == "door"
            and lock_color in {"red", "green", "yellow", "gadora", "charge", "ice", "wave", "spazer", "plasma"}
        )
        # Yellow (Power Bomb 110f fuse) and Gadora locks stall direct door beam searches;
        # approach the door cap first and unlock deterministically.
        prefer_approach_unlock = is_locked_door and lock_color in {"yellow", "gadora"}
        hits: list[Any] = []
        post_unlock_snap: tuple[bytes, int] | None = None
        if not prefer_approach_unlock:
            spec = _mk_spec(leg, leg_target_px, is_final=is_final, gkind=leg_goal_kind, w=width, mf=leg_budget)
            eff_w0 = skills._budget_aware_beam_width(
                spec.width, jobs=jobs, n_chords=len(spec.chords),
                max_frames=spec.max_frames, chunk=spec.chunk, deadline=deadline,
            )
            if eff_w0 != spec.width:
                spec = beam.replace(spec, width=eff_w0)
            spec0_dl = deadline
            if is_locked_door and deadline is not None:
                rem_ld = max(0.0, deadline - time.monotonic())
                if rem_ld > 2.0:
                    spec0_dl = min(deadline, time.monotonic() + rem_ld * 0.40)
            hits = _run_beam_search(leg_snap, spec, keep=beam_keep, rom_path=use_rom, log=log, deadline=spec0_dl, nav_meta=nav_meta)
            if not hits and skills._deadline_exceeded(deadline):
                all_legs_ok, fail_reason = False, "deadline_exceeded"
                break
        if not hits and not is_locked_door:
            airborne_start = int(ram.parse_env_state(env).vertical_direction) != 0
            wide_budget = min(
                max(int(leg_budget * 1.3), 420 if (leg_arc < 128.0 or airborne_start) else 0),
                max_frames_per_leg,
            )
            wide_tube = 384.0 if (leg_arc < 128.0 or airborne_start) else 96.0
            _note_depth(wide_budget)
            wide_spec = _mk_spec(
                leg, leg_target_px, is_final=is_final, gkind=leg_goal_kind,
                w=min(max(int(width * 1.5), 180), 240), mf=wide_budget, tube=wide_tube,
                max_drop_override=96 if leg.ascending else 0, include_down_shoot=not leg.ascending,
            )
            eff_ww = skills._budget_aware_beam_width(
                wide_spec.width, jobs=jobs, n_chords=len(wide_spec.chords),
                max_frames=wide_spec.max_frames, chunk=wide_spec.chunk, deadline=deadline,
            )
            if eff_ww != wide_spec.width:
                wide_spec = beam.replace(wide_spec, width=eff_ww)
            hits = _run_beam_search(leg_snap, wide_spec, keep=beam_keep, rom_path=use_rom, log=log, deadline=deadline, nav_meta=nav_meta)
            if not hits and skills._deadline_exceeded(deadline):
                all_legs_ok, fail_reason = False, "deadline_exceeded"
                break
        if (
            not hits
            and is_locked_door
            and not skills._deadline_exceeded(deadline)
        ):
            cap_px, approach_px, ap_goal_y, is_side_cap = _compute_lock_approach_px()
            ap_spec = _mk_spec(
                leg, approach_px, is_final=True, gkind="region", w=max(width, 160),
                mf=max_frames_per_leg, tube=96.0, slot=None, iname=None, lcolor=None,
                pad_override=32 if is_side_cap else 48, goal_y_override=ap_goal_y,
            )
            eff_wa = skills._budget_aware_beam_width(
                ap_spec.width, jobs=jobs, n_chords=len(ap_spec.chords),
                max_frames=ap_spec.max_frames, chunk=ap_spec.chunk, deadline=deadline,
            )
            if eff_wa != ap_spec.width:
                ap_spec = beam.replace(ap_spec, width=eff_wa)
            ap_hits = _run_beam_search(leg_snap, ap_spec, keep=1, rom_path=use_rom, log=log, deadline=deadline, nav_meta=nav_meta)
            if ap_hits and not skills._deadline_exceeded(deadline):
                total_frames += _replay_actions(
                    session, ap_hits[0].actions, f"maprando_lock_approach_{idx}",
                    start_room_id=start_room_id, nav_meta=nav_meta,
                )
                u_ok, u_f, u_hits = _unlock_and_enter_door(cap_px, tier_prefix="beam")
                total_frames += u_f
                if u_ok and not u_hits:
                    return True, total_frames, "ok", True
                hits = u_hits
                if hits:
                    post_unlock_snap = (env.em.get_state(), int(getattr(session, "frame", 0)))
                else:
                    _restore_snapshot(session, leg_snap, leg_frame, nav_meta=nav_meta)
        if not hits and prefer_approach_unlock and not skills._deadline_exceeded(deadline):
            spec = _mk_spec(leg, leg_target_px, is_final=is_final, gkind=leg_goal_kind, w=width, mf=leg_budget)
            eff_wf = skills._budget_aware_beam_width(
                spec.width, jobs=jobs, n_chords=len(spec.chords),
                max_frames=spec.max_frames, chunk=spec.chunk, deadline=deadline,
            )
            if eff_wf != spec.width:
                spec = beam.replace(spec, width=eff_wf)
            hits = _run_beam_search(leg_snap, spec, keep=beam_keep, rom_path=use_rom, log=log, deadline=deadline, nav_meta=nav_meta)
        if not hits:
            all_legs_ok = False
            fail_reason = "deadline_exceeded" if skills._deadline_exceeded(deadline) else f"leg_{idx}_no_hit"
            break
        commit_snap, commit_frame = post_unlock_snap if post_unlock_snap is not None else (leg_snap, leg_frame)
        c_ok, c_f, c_done, c_err = _commit_beam_hits(
            commit_snap, commit_frame, hits, f"maprando_leg_{idx}", verify_door=verify_final_door,
        )
        total_frames += c_f
        if not c_ok:
            if post_unlock_snap is not None:
                _restore_snapshot(session, leg_snap, leg_frame, nav_meta=nav_meta)
            all_legs_ok = False
            fail_reason = c_err or "door_transition_timeout"
            break
        if c_done:
            if nav_meta is not None and "tier" not in nav_meta:
                nav_meta["tier"] = "walljump+beam" if used_walljump else "beam"
            return True, total_frames, "ok", True

    if (
        not all_legs_ok
        and fail_reason != "deadline_exceeded"
        and not skills._deadline_exceeded(deadline)
        and len(legs) > 1
        and not any(l.needs_wall_jump for l in legs)
    ):
        _restore_snapshot(session, start_snap, start_frame, nav_meta=nav_meta)
        total_frames = 0
        merged = _merge_guide_legs(legs)
        merged_budget = min(2400, max_frames_per_leg * len(legs))
        _note_depth(merged_budget)
        verify_merged_door = goal_kind == "door" and not is_elevator
        merged_is_locked = (
            verify_merged_door
            and lock_color in {"red", "green", "yellow", "gadora", "charge", "ice", "wave", "spazer", "plasma"}
        )
        if merged_is_locked:
            m_cap_px, m_approach_px, m_goal_y, m_is_side = _compute_lock_approach_px()
            merged_spec = _mk_spec(
                merged, m_approach_px, is_final=True, gkind="region",
                w=min(max(width * 2, 220), 280), mf=merged_budget, tube=96.0,
                slot=None, iname=None, lcolor=None,
                pad_override=32 if m_is_side else 48, goal_y_override=m_goal_y,
                max_drop_override=96, segment_climbing_override=merged.ascending, include_down_shoot=merged.needs_shoot,
            )
        else:
            m_cap_px = target_px
            merged_spec = _mk_spec(
                merged, target_px, is_final=True, gkind=("region" if is_elevator else goal_kind),
                w=min(max(width * 2, 220), 280), mf=merged_budget, tube=96.0,
                max_drop_override=96, segment_climbing_override=merged.ascending, include_down_shoot=merged.needs_shoot,
            )
        eff_wm = skills._budget_aware_beam_width(
            merged_spec.width, jobs=jobs, n_chords=len(merged_spec.chords),
            max_frames=merged_spec.max_frames, chunk=merged_spec.chunk, deadline=deadline,
        )
        if eff_wm != merged_spec.width:
            merged_spec = beam.replace(merged_spec, width=eff_wm)
        hits = _run_beam_search(
            start_snap, merged_spec, keep=(1 if merged_is_locked else (6 if verify_merged_door else 1)),
            rom_path=use_rom, log=log, deadline=deadline, nav_meta=nav_meta,
        )
        if hits and merged_is_locked and not skills._deadline_exceeded(deadline):
            total_frames += _replay_actions(
                session, hits[0].actions, "maprando_merged_lock_approach",
                start_room_id=start_room_id, nav_meta=nav_meta,
            )
            u_ok, u_f, u_hits = _unlock_and_enter_door(m_cap_px, tier_prefix="beam")
            total_frames += u_f
            if u_ok and not u_hits:
                return True, total_frames, "ok", True
            if u_hits:
                post_m_snap, post_m_frame = env.em.get_state(), int(getattr(session, "frame", 0))
                c_ok, c_f, c_done, c_err = _commit_beam_hits(
                    post_m_snap, post_m_frame, u_hits, "maprando_merged_unlock", verify_door=True,
                )
                total_frames += c_f
                if c_ok:
                    all_legs_ok = True
                    if c_done:
                        if nav_meta is not None and "tier" not in nav_meta:
                            nav_meta["tier"] = "walljump+beam" if used_walljump else "beam"
                        return True, total_frames, "ok", True
                elif c_err:
                    fail_reason = c_err
            else:
                _restore_snapshot(session, start_snap, start_frame, nav_meta=nav_meta)
        elif hits:
            c_ok, c_f, c_done, c_err = _commit_beam_hits(
                start_snap, start_frame, hits, "maprando_merged", verify_door=verify_merged_door,
            )
            total_frames += c_f
            if c_ok:
                all_legs_ok = True
                if c_done:
                    if nav_meta is not None and "tier" not in nav_meta:
                        nav_meta["tier"] = "walljump+beam" if used_walljump else "beam"
                    return True, total_frames, "ok", True
            elif c_err:
                fail_reason = c_err
        elif skills._deadline_exceeded(deadline):
            fail_reason = "deadline_exceeded"

    if all_legs_ok and nav_meta is not None and "tier" not in nav_meta:
        nav_meta["tier"] = "walljump+beam" if used_walljump else "beam"
    return all_legs_ok, total_frames, fail_reason, False


def _reactive_damage_is_heavy(start_hp: int, end_hp: int, low_energy_threshold: int = 40) -> bool:
    """Return True if a reactive crossing lost heavy HP (e.g. >=50 and <=threshold or >=60%)."""
    dmg = max(0, int(start_hp) - int(end_hp))
    return dmg >= 50 and (int(end_hp) <= int(low_energy_threshold) or dmg * 100 >= int(start_hp) * 60)


def _call_ceiling_hatch_live(
    session: Any,
    target_px: tuple[int, int],
    *,
    use_rom: str | None,
    jobs: int,
    deadline: float | None,
    log: Callable[[str], None] | None,
) -> tuple[bool, int]:
    """Invoke the restore-free closed-loop ceiling-hatch ascent without beam fallback."""
    f0 = int(getattr(session, "frame", 0))
    fn = getattr(skills, "search_ceiling_hatch", None)
    try:
        if callable(fn):
            try:
                params = inspect.signature(fn).parameters
            except (TypeError, ValueError):
                params = {}
            supports_flag = "allow_beam_fallback" in params or any(
                p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()
            )
            if supports_flag:
                used = int(
                    fn(
                        session,
                        target_px,
                        rom_path=use_rom,
                        jobs=jobs,
                        deadline=deadline,
                        log=log,
                        allow_beam_fallback=False,
                    )
                )
                return used > 0, max(used, max(0, int(getattr(session, "frame", f0)) - f0))
        cl_fn = getattr(skills, "_try_closed_loop_ceiling_hatch", None)
        if callable(cl_fn):
            used = int(cl_fn(session, target_px, deadline=deadline))
            return used > 0, max(used, max(0, int(getattr(session, "frame", f0)) - f0))
    except LiveRestoreViolation:
        if hasattr(session, "sync_state"):
            session.sync_state()
        return False, max(0, int(getattr(session, "frame", f0)) - f0)
    return False, 0


def _try_live_room_approach(
    session: Any,
    target_px: tuple[int, int],
    *,
    goal_kind: str,
    caps: pathfind.InventoryCaps,
    deadline: float | None,
) -> tuple[str, int]:
    """Run only closed-loop, non-searching obstacle approaches safe under LiveGuardEnv."""
    st = session.state
    f0 = int(getattr(session, "frame", 0))
    try:
        if (
            int(st.room_id) == 0xCAF6
            and callable(getattr(skills, "climb_wrecked_ship_basement", None))
            and skills._needs_wrecked_ship_basement_climb(st, target_px)
        ):
            ok_ws, used_ws, _ = skills.climb_wrecked_ship_basement(session, deadline=deadline)
            return ("wrecked_ship_basement" if ok_ws else ""), max(used_ws, max(0, int(getattr(session, "frame", f0)) - f0))
        if (
            int(st.room_id) == 0x9E11
            and goal_kind == "door"
            and target_px[0] >= 460
            and target_px[1] >= 320
            and int(st.samus_x) <= 220
            and int(st.samus_y) >= 300
            and caps.morph
            and (caps.bombs or (caps.power_bombs and int(st.power_bombs) > 0))
            and callable(getattr(skills, "cross_mission_impossible_lower", None))
        ):
            ok_mi, used_mi, _ = skills.cross_mission_impossible_lower(session, deadline=deadline)
            return ("mission_impossible_lower" if ok_mi else ""), max(used_mi, max(0, int(getattr(session, "frame", f0)) - f0))
        if (
            int(st.room_id) == 0xDCB1
            and goal_kind == "door"
            and target_px[0] <= 100
            and int(st.samus_x) >= 400
            and callable(getattr(skills, "cross_big_boy_room", None))
        ):
            ok_bb, used_bb, _ = skills.cross_big_boy_room(session, deadline=deadline)
            return ("big_boy_cutscene" if ok_bb else ""), max(used_bb, max(0, int(getattr(session, "frame", f0)) - f0))
        if (
            int(st.room_id) == 0xB510
            and goal_kind == "door"
            and target_px[0] >= 1080
            and int(st.samus_x) < 1040
            and caps.morph
            and (caps.bombs or (caps.power_bombs and int(st.power_bombs) >= 1))
            and callable(getattr(skills, "_cross_spring_ball_maze", None))
        ):
            ok_sbm, used_sbm, _ = skills._cross_spring_ball_maze(session, deadline=deadline)
            return ("spring_ball_maze" if ok_sbm else ""), max(used_sbm, max(0, int(getattr(session, "frame", f0)) - f0))
        if (
            int(st.room_id) == 0xD617
            and goal_kind == "door"
            and target_px[0] >= 900
            and int(st.samus_x) < 860
            and caps.gravity
            and caps.speed_booster
            and callable(getattr(skills, "_cross_botwoon_hallway_speed", None))
        ):
            ok_bh, used_bh, _ = skills._cross_botwoon_hallway_speed(session, deadline=deadline)
            return ("botwoon_hallway_speed" if ok_bh else ""), max(used_bh, max(0, int(getattr(session, "frame", f0)) - f0))
        if (
            int(st.room_id) == 0xD8C5
            and goal_kind == "door"
            and caps.morph
            and callable(getattr(skills, "_cross_shaktool_room", None))
        ):
            ok_sh, used_sh, _ = skills._cross_shaktool_room(session, target_px, deadline=deadline)
            if ok_sh or used_sh > 0:
                return ("shaktool_room" if ok_sh else ""), max(used_sh, max(0, int(getattr(session, "frame", f0)) - f0))
        if (
            int(st.room_id) == 0xA253
            and goal_kind == "door"
            and target_px[1] <= 176
            and int(st.samus_y) >= 192
            and caps.space_jump
            and callable(getattr(skills, "_climb_red_tower_top_ceiling", None))
        ):
            ok_rt, used_rt, _ = skills._climb_red_tower_top_ceiling(session, deadline=deadline)
            return ("red_tower_top_ceiling" if ok_rt else ""), max(used_rt, max(0, int(getattr(session, "frame", f0)) - f0))
        if (
            caps.grapple
            and target_px[1] < int(st.samus_y) - 32
            and callable(getattr(skills, "break_grapple_block_overhead", None))
        ):
            ok_gb, used_gb, _ = skills.break_grapple_block_overhead(session, target_px, deadline=deadline)
            if ok_gb or used_gb > 0:
                return ("grapple_block_overhead" if ok_gb else ""), max(used_gb, max(0, int(getattr(session, "frame", f0)) - f0))
        env_gate = getattr(session, "env", None)
        if env_gate is not None and callable(getattr(skills, "_find_green_gate_switch", None)):
            try:
                cd_gate = ram.read_room_clipdata(env_gate)
            except Exception:
                cd_gate = None
            if cd_gate is not None:
                gate_hit = skills._find_green_gate_switch(cd_gate, (int(st.samus_x), int(st.samus_y)), target_px)
                if gate_hit is not None:
                    sw_bts_p = int(cd_gate.bts[gate_hit[0][1], gate_hit[0][0]]) if getattr(cd_gate, "bts", None) is not None else 0x4B
                    if sw_bts_p in (0x46, 0x47) or (caps.supers and int(st.super_missiles) >= 1):
                        ok_g, used_g, _ = skills.open_green_gate_switch(
                            session, gate_hit[0], gate_hit[1], deadline=deadline, live_mode=True,
                        )
                        return ("green_gate_switch" if ok_g else ""), max(used_g, max(0, int(getattr(session, "frame", f0)) - f0))
        if (
            caps.speed_booster
            and int(st.room_id) == 0xA815
            and goal_kind == "door"
            and int(st.samus_x) >= 1650
            and 600 <= int(st.samus_y) <= 675
            and target_px[0] <= 840
            and 580 <= target_px[1] <= 680
            and callable(getattr(skills, "boosted_run_to", None))
        ):
            used_ig = skills.boosted_run_to(
                session, 940, short_charge=False, cross_door=False, deadline=deadline, live_mode=True,
            )
            return ("ice_gate_speed_through" if used_ig > 0 else ""), max(used_ig, max(0, int(getattr(session, "frame", f0)) - f0))
        if caps.gravity and caps.speed_booster:
            if (
                goal_kind == "item"
                and int(st.room_id) == 0xD5A7
                and target_px[0] >= 1150
                and target_px[1] <= 175
                and callable(getattr(skills, "stage_and_spark_aqueduct_item", None))
            ):
                used_sp = skills.stage_and_spark_aqueduct_item(
                    session, deadline=deadline, live_mode=True,
                )
                return ("vertical_shinespark" if used_sp > 0 else ""), max(used_sp, max(0, int(getattr(session, "frame", f0)) - f0))
            if (
                int(st.room_id) == 0xD7E4
                and goal_kind == "door"
                and int(st.samus_x) < 150
                and target_px[0] > 1750
                and callable(getattr(skills, "boosted_run_to", None))
            ):
                used_br = skills.boosted_run_to(
                    session, target_px[0], short_charge=False, cross_door=True, deadline=deadline, live_mode=True,
                )
                return ("boosted_run_right" if used_br > 0 else ""), max(used_br, max(0, int(getattr(session, "frame", f0)) - f0))
    except LiveRestoreViolation:
        if hasattr(session, "sync_state"):
            session.sync_state()
        return "", max(0, int(getattr(session, "frame", f0)) - f0)
    return "", 0


def _run_reactive_leg_chain(
    session: Any,
    legs: Sequence[pathfind.GuideLeg],
    target_px: tuple[int, int],
    *,
    goal_kind: str,
    lock_color: str | None,
    item_plm_slot: int | None,
    item_name: str | None,
    is_elevator: bool,
    elevator_dir: str | None,
    start_room_id: int,
    max_total_frames: int = 4600,
    deadline: float | None = None,
    bg_planner: Any = None,
) -> tuple[bool, int, str, tuple[int, int] | None]:
    """Follow spaced multi-leg pathfind waypoints via restore-free ``reactive_nav``.

    Bridges winding multi-screen rooms (e.g. Tourian Escape Room 4) where single-shot
    ``reactive_nav`` stalls on a 180-degree U-turn or narrow vertical chute.
    """
    if is_elevator or len(legs) < 3:
        return False, 0, "too_few_legs", None
    waypoints: list[tuple[int, int]] = []
    for lg in legs[:-1]:
        if not lg.guide:
            continue
        # Preserve sharp initial L-turns inside a leg (e.g. exiting a narrow chute before
        # climbing) so reactive_nav clears the turn instead of aiming straight at the leg end.
        if len(lg.guide) >= 3:
            pn = lg.guide[-1]
            for k in (1, 2):
                if k >= len(lg.guide) - 1:
                    break
                p0, p1 = lg.guide[k - 1], lg.guide[k]
                d01 = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
                d1n = math.hypot(pn[0] - p1[0], pn[1] - p1[1])
                if d01 >= 24.0 and d1n >= 120.0:
                    cos_a = ((p1[0] - p0[0]) * (pn[0] - p1[0]) + (p1[1] - p0[1]) * (pn[1] - p1[1])) / (d01 * d1n)
                    if cos_a < 0.35 and math.hypot(p1[0] - target_px[0], p1[1] - target_px[1]) >= 96.0:
                        pt1 = (int(p1[0]), int(p1[1]))
                        if not waypoints or math.hypot(pt1[0] - waypoints[-1][0], pt1[1] - waypoints[-1][1]) >= 40.0:
                            waypoints.append(pt1)
                        break
        pt = (int(lg.guide[-1][0]), int(lg.guide[-1][1]))
        if math.hypot(pt[0] - target_px[0], pt[1] - target_px[1]) < 96.0:
            continue
        if not waypoints or math.hypot(pt[0] - waypoints[-1][0], pt[1] - waypoints[-1][1]) >= 40.0:
            waypoints.append(pt)
    waypoints.append((int(target_px[0]), int(target_px[1])))
    if len(waypoints) < 2:
        return False, 0, "collapsed_waypoints", None

    total_f = 0
    last_px: tuple[int, int] | None = None
    chain_cap = time.monotonic() + 5.5
    chain_dl = min(deadline, chain_cap) if deadline is not None else chain_cap
    for wi, wp in enumerate(waypoints):
        if skills._deadline_exceeded(chain_dl) or total_f >= max_total_frames:
            return False, total_f, ("deadline_exceeded" if skills._deadline_exceeded(deadline) else "chain_cap"), last_px
        is_last = wi == len(waypoints) - 1
        rem_f = max(200, max_total_frames - total_f)
        cur_w = session.sync_state() if hasattr(session, "sync_state") else session.state
        wp_dist = math.hypot(wp[0] - int(cur_w.samus_x), wp[1] - int(cur_w.samus_y))
        wp_radius = 36.0 if is_last else (14.0 if wp_dist < 96.0 else 32.0)
        rw = reactive_nav.run_reactive_nav(
            session,
            wp,
            goal_kind=(goal_kind if is_last else "region"),
            lock_color=(lock_color if is_last else None),
            item_plm_slot=(item_plm_slot if is_last else None),
            item_name=(item_name if is_last else None),
            goal_radius_px=wp_radius,
            is_elevator=False,
            elevator_dir=None,
            max_frames=min(1400, rem_f),
            stall_frames=260,
            restore_on_fail=False,
            capture_best_snapshot=False,
            deadline=chain_dl,
            bg_planner=bg_planner,
        )
        total_f += int(rw.frames)
        if rw.last_in_room_px is not None:
            last_px = rw.last_in_room_px
        if rw.reason == "deadline_exceeded" and skills._deadline_exceeded(deadline):
            return False, total_f, "deadline_exceeded", last_px
        cur_st = session.sync_state() if hasattr(session, "sync_state") else session.state
        if int(cur_st.health) <= 0 or bool(getattr(cur_st, "dead", False)):
            return False, total_f, "damage_abort", last_px
        if is_last:
            return bool(rw.reached), total_f, str(rw.reason), last_px
        if int(cur_st.room_id) != start_room_id:
            return False, total_f, "wrong_room", last_px
        if not rw.reached:
            return False, total_f, f"leg_{wi}_{rw.reason}", last_px
    return False, total_f, "chain_end", last_px


def _call_boss_readiness(
    room_id: int, state_or_inv: Any, *, preset: str = "Basic", entry_node: int | None = None,
) -> Any:
    fn = combat_adapter.boss_readiness
    try:
        sig = inspect.signature(fn).parameters
        kw: dict[str, Any] = {}
        if "preset" in sig:
            kw["preset"] = preset
        if "entry_node" in sig:
            kw["entry_node"] = entry_node
        return fn(room_id, state_or_inv, **kw)
    except (TypeError, ValueError):
        return fn(room_id, state_or_inv)


def _call_ready_boss_rooms(
    state_or_inv: Any, defeated_flags: Any, *, preset: str = "Basic",
) -> frozenset[int]:
    fn = combat_adapter.ready_boss_rooms
    try:
        sig = inspect.signature(fn).parameters
        if "preset" in sig:
            return frozenset(fn(state_or_inv, defeated_flags, preset=preset))
    except (TypeError, ValueError):
        pass
    return frozenset(fn(state_or_inv, defeated_flags))


def _try_hard_room_solvers(
    session: Any,
    target_px: tuple[int, int],
    *,
    start_room_id: int,
    goal_kind: str,
    from_node: int | None,
    to_node: int | None,
    strat_names: Sequence[str],
    lock_color: str | None,
    item_plm_slot: int | None,
    item_name: str | None,
    is_elevator: bool,
    elevator_direction: str | None,
    deadline: float | None,
    jobs: int,
    nav_meta: dict[str, Any] | None,
    red_tower_only: bool = False,
    skip_red_tower: bool = False,
) -> tuple[bool, int, str]:
    """Single dispatch hook for Red Tower + Hard glitch/speed/climb room solvers.

    Always restores bit-exact state on miss or failed post-condition verification.
    Skipped under ``LiveGuardEnv`` so strict live mode never triggers rollbacks.
    """
    env = getattr(session, "env", None)
    if (
        env is None
        or not hasattr(env, "em")
        or is_live_guarded_env(env)
        or is_elevator
        or lock_color == "gray"
        or goal_kind not in ("door", "item")
        or skills._deadline_exceeded(deadline)
    ):
        return False, 0, ""

    st0 = session.sync_state() if hasattr(session, "sync_state") else ram.parse_env_state(env)
    if int(st0.room_id) != start_room_id or int(st0.health) <= 0:
        return False, 0, ""

    expected_door_ptr: int | None = None
    from_door_ptr: int | None = None
    if goal_kind == "door" and to_node is not None:
        rm_chk = RoomLogicIndex.load_default().by_snes_room_id(start_room_id)
        if rm_chk is not None:
            if to_node in rm_chk.nodes:
                expected_door_ptr = rm_chk.nodes[to_node].door_ptr
            if from_node is not None and from_node in rm_chk.nodes:
                from_door_ptr = rm_chk.nodes[from_node].door_ptr

    item_base = (
        _capture_step_item_baseline(
            env, st0, room_id=start_room_id, slot=item_plm_slot, item_arg=None, item_name=item_name,
        )
        if goal_kind == "item"
        else None
    )

    eff_jobs = max(1, min(4, int(jobs) or 4))
    candidates: list[tuple[str, Callable[[float | None], tuple[bool, int, str]]]] = []

    if (
        not skip_red_tower
        and red_tower.can_handle_red_tower(
            st0, target_px, goal_kind=goal_kind, to_node=to_node, from_node=from_node, lock_color=lock_color,
        )
    ):
        candidates.append((
            "red_tower",
            lambda dl: red_tower.solve_red_tower(
                session, target_px, goal_kind=goal_kind, to_node=to_node, from_node=from_node,
                lock_color=lock_color, deadline=dl, jobs=eff_jobs,
            ),
        ))

    if not red_tower_only:
        candidates.extend(
            insane_registry.iter_insane_candidates(
                session,
                target_px,
                room_id=start_room_id,
                from_node=from_node,
                to_node=to_node,
                goal_kind=goal_kind,
                strat_names=strat_names,
                lock_color=lock_color,
                item_plm_slot=item_plm_slot,
                jobs=eff_jobs,
            )
        )
        if hard_glitch_solvers.can_handle_hard_glitch(
            start_room_id, from_node=from_node, to_node=to_node, goal_kind=goal_kind, strat_names=strat_names,
        ):
            candidates.append((
                "hard_glitch",
                lambda dl: hard_glitch_solvers.try_hard_glitch_solver(
                    session, target_px, room_id=start_room_id, from_node=from_node, to_node=to_node,
                    goal_kind=goal_kind, strat_names=strat_names, lock_color=lock_color,
                    item_plm_slot=item_plm_slot, deadline=dl, jobs=eff_jobs,
                ),
            ))
        candidates.append((
            "hard_speed",
            lambda dl: hard_speed_solvers.try_hard_speed_solver(
                session, target_px, room_id=start_room_id, from_node=from_node, to_node=to_node,
                goal_kind=goal_kind, strat_names=strat_names, lock_color=lock_color,
                item_plm_slot=item_plm_slot, deadline=dl, jobs=eff_jobs,
            ),
        ))
        if hard_climb_solvers.can_handle_hard_climb(
            room_id=start_room_id, from_node=from_node, to_node=to_node, goal_kind=goal_kind, strat_names=strat_names,
        ):
            candidates.append((
                "hard_climb",
                lambda dl: hard_climb_solvers.try_hard_climb_solver(
                    session, target_px, room_id=start_room_id, from_node=from_node, to_node=to_node,
                    goal_kind=goal_kind, strat_names=strat_names, lock_color=lock_color,
                    item_plm_slot=item_plm_slot, deadline=dl, jobs=eff_jobs,
                ),
            ))

    if not candidates:
        return False, 0, ""

    for idx_c, (tag, run_fn) in enumerate(candidates):
        if skills._deadline_exceeded(deadline):
            break
        hs_snap = env.em.get_state()
        hs_f0 = int(getattr(session, "frame", 0))
        now = time.monotonic()
        rem_left = (deadline - now) if deadline is not None else 30.0
        if rem_left <= 0.15:
            break
        n_rem = len(candidates) - idx_c
        slice_s = rem_left if n_rem <= 1 else min(rem_left, max(4.0, min(10.0, rem_left * 0.55)))
        sub_dl = min(deadline, now + slice_s) if deadline is not None else (now + 20.0)
        try:
            ok_s, _used_s, det_s = run_fn(sub_dl)
        except Exception:
            _restore_snapshot(session, hs_snap, hs_f0, nav_meta=nav_meta)
            continue

        if not ok_s:
            _restore_snapshot(session, hs_snap, hs_f0, nav_meta=nav_meta)
            continue

        st_a = session.sync_state() if hasattr(session, "sync_state") else ram.parse_env_state(env)
        if int(st_a.health) <= 0 or bool(getattr(st_a, "dead", False)):
            _restore_snapshot(session, hs_snap, hs_f0, nav_meta=nav_meta)
            continue

        if goal_kind == "door":
            if int(st_a.room_id) != start_room_id or int(st_a.game_state) in (9, 10, 11) or int(st_a.door_transition) != 0:
                if int(st_a.room_id) == start_room_id or int(st_a.game_state) != ram.GS_ORDINARY or int(st_a.door_transition) != 0:
                    ok_d, _wf = _wait_door_transition(session, start_room_id, deadline=deadline)
                    if not ok_d:
                        _restore_snapshot(session, hs_snap, hs_f0, nav_meta=nav_meta)
                        continue
                    st_a = session.sync_state()
                same_room_ok = (
                    int(st_a.room_id) == start_room_id
                    and expected_door_ptr is not None
                    and int(st_a.door_def_ptr) == expected_door_ptr
                    and from_door_ptr != expected_door_ptr
                )
                ptr_ok = expected_door_ptr is None or int(st_a.door_def_ptr) == expected_door_ptr
                if int(st_a.health) > 0 and ptr_ok and (int(st_a.room_id) != start_room_id or same_room_ok):
                    used_tot = max(0, int(getattr(session, "frame", hs_f0)) - hs_f0)
                    if nav_meta is not None:
                        nav_meta["tier"] = f"{tag}:{det_s}"
                    return True, used_tot, f"{tag}:{det_s}"
                _restore_snapshot(session, hs_snap, hs_f0, nav_meta=nav_meta)
                continue

            # Solver cleared the hard obstacle/gate/clip in-room; finish crossing the target door.
            fin_dl = min(deadline, time.monotonic() + 6.0) if deadline is not None else (time.monotonic() + 6.0)
            rfin = reactive_nav.run_reactive_nav(
                session, target_px, goal_kind="door", lock_color=lock_color,
                is_elevator=False, max_frames=1800, stall_frames=240,
                restore_on_fail=False, capture_best_snapshot=False, deadline=fin_dl,
            )
            st_a = session.sync_state()
            if int(st_a.room_id) == start_room_id and (int(st_a.game_state) in (9, 10, 11) or int(st_a.door_transition) != 0):
                _wait_door_transition(session, start_room_id, deadline=deadline)
                st_a = session.sync_state()
            same_room_ok = (
                int(st_a.room_id) == start_room_id
                and expected_door_ptr is not None
                and int(st_a.door_def_ptr) == expected_door_ptr
                and from_door_ptr != expected_door_ptr
            )
            ptr_ok = expected_door_ptr is None or int(st_a.door_def_ptr) == expected_door_ptr
            if rfin.reached and int(st_a.health) > 0 and ptr_ok and (int(st_a.room_id) != start_room_id or same_room_ok):
                used_tot = max(0, int(getattr(session, "frame", hs_f0)) - hs_f0)
                if nav_meta is not None:
                    nav_meta["tier"] = f"{tag}:{det_s}+reactive"
                    if rfin.last_in_room_px is not None:
                        nav_meta["last_in_room_px"] = list(rfin.last_in_room_px)
                return True, used_tot, f"{tag}:{det_s}+reactive"
            _restore_snapshot(session, hs_snap, hs_f0, nav_meta=nav_meta)
            continue

        # goal_kind == "item"
        got_it = _verify_step_item_collected(env, st_a, item_base)
        suffix = ""
        if not got_it and int(st_a.room_id) == start_room_id and not skills._deadline_exceeded(deadline):
            fin_dl = min(deadline, time.monotonic() + 6.0) if deadline is not None else (time.monotonic() + 6.0)
            rfin = reactive_nav.run_reactive_nav(
                session, target_px, goal_kind="item", item_plm_slot=item_plm_slot, item_name=item_name,
                max_frames=1200, stall_frames=180, restore_on_fail=False, capture_best_snapshot=False,
                deadline=fin_dl,
            )
            st_a = session.sync_state()
            got_it = _verify_step_item_collected(env, st_a, item_base)
            if rfin.reached:
                suffix = "+reactive"
        if got_it and int(st_a.health) > 0:
            _wait_item_fanfare(session, deadline=deadline)
            used_tot = max(0, int(getattr(session, "frame", hs_f0)) - hs_f0)
            if nav_meta is not None:
                nav_meta["tier"] = f"{tag}:{det_s}{suffix}"
            return True, used_tot, f"{tag}:{det_s}{suffix}"
        _restore_snapshot(session, hs_snap, hs_f0, nav_meta=nav_meta)

    return False, 0, ""


def navigate_in_room(
    session: Any,
    target_px: tuple[int, int],
    *,
    goal_kind: str,
    rom_path: str | None = None,
    item_plm_slot: int | None = None,
    item_name: str | None = None,
    lock_color: str | None = None,
    width: int = 160,
    max_frames_per_leg: int = 900,
    jobs: int = 0,
    use_reactive: bool = True,
    is_elevator: bool = False,
    elevator_direction: str | None = None,
    door_direction: str | None = None,
    water_room: bool = False,
    strat_names: Sequence[str] = (),
    retry_attempt: int = 0,
    low_energy_threshold: int = 40,
    live_mode: bool = False,
    deadline: float | None = None,
    nav_meta: dict[str, Any] | None = None,
    log: Callable[[str], None] | None = None,
    bg_planner: Any | None = None,
    bank: SolutionBank | None = None,
    leave_with_runway: bool = False,
    from_node: int | None = None,
    to_node: int | None = None,
    allow_hard_solvers: bool = False,
) -> tuple[bool, int, str]:
    """Navigate Samus inside the current room to ``target_px`` using hybrid NN + physics skills + beam search."""
    nav_t0 = time.monotonic()
    is_live = bool(live_mode or is_live_guarded_env(session.env))
    if nav_meta is not None and strat_names:
        nav_meta["strat_names"] = list(strat_names)

    def _ret(ok: bool, frames: int, detail: str) -> tuple[bool, int, str]:
        if nav_meta is not None:
            nav_meta["elapsed_s"] = round(time.monotonic() - nav_t0, 4)
        return ok, frames, detail

    if skills._deadline_exceeded(deadline):
        return _ret(False, 0, "deadline_exceeded")

    env = session.env
    use_rom = rom_path if rom_path is not None else common.env_rom_path(env)
    pre_wait = _wait_samus_controllable(session, deadline=deadline)
    if skills._deadline_exceeded(deadline):
        return _ret(False, pre_wait, "deadline_exceeded")
    start_state = ram.parse_env_state(env)
    start_room_id = int(start_state.room_id)
    caps = pathfind.inventory_caps_from_state(start_state)
    if pre_wait > 0 and goal_kind == "door" and (lock_color is None or lock_color == "blue"):
        from super_metroid.maprando.solution_bank import _detect_live_door_lock

        lock_color = _detect_live_door_lock(env, target_px, lock_color)
    if is_elevator:
        target_px = skills.elevator_boarding_position(env, target_px)

    if (
        start_room_id == red_tower.ROOM_RED_TOWER
        and (not is_live or allow_hard_solvers)
        and not leave_with_runway
        and not is_elevator
        and lock_color != "gray"
        and not is_live_guarded_env(env)
    ):
        ok_rt, rt_f, _rt_det = _try_hard_room_solvers(
            session, target_px, start_room_id=start_room_id, goal_kind=goal_kind,
            from_node=from_node, to_node=to_node, strat_names=strat_names, lock_color=lock_color,
            item_plm_slot=item_plm_slot, item_name=item_name, is_elevator=is_elevator,
            elevator_direction=elevator_direction, deadline=deadline, jobs=jobs,
            nav_meta=nav_meta, red_tower_only=True,
        )
        if ok_rt:
            return _ret(True, pre_wait + rt_f, "ok")

    if is_live:
        if nav_meta is not None:
            nav_meta["attempted_controller"] = "live_reactive"
        if not use_reactive:
            return _ret(False, pre_wait, "live_no_controller")
        if lock_color == "gray":
            return _ret(False, pre_wait, "live_gray_door_locked")

        committed = pre_wait
        pre_rx_snap = env.em.get_state() if (allow_hard_solvers and not is_live_guarded_env(env)) else None
        pre_rx_frame = int(getattr(session, "frame", 0))

        # 1. Restore-free closed-loop ceiling-hatch path (e.g. Aqueduct top exit).
        if (
            goal_kind == "door"
            and not is_elevator
            and target_px[1] <= 16
            and caps.gravity
            and caps.space_jump
            and lock_color in (None, "blue", "red", "green", "yellow")
            and (
                door_direction == "up"
                or (start_room_id == 0xD5A7 and start_state.samus_y >= 500)
            )
        ):
            if nav_meta is not None:
                nav_meta["attempted_controller"] = "live_ceiling_hatch"
            r_ap = reactive_nav.run_reactive_nav(
                session, (target_px[0], target_px[1] + 60), goal_kind="region",
                max_frames=max(1400, max_frames_per_leg), stall_frames=300,
                restore_on_fail=False, capture_best_snapshot=False, deadline=deadline,
                bg_planner=bg_planner,
            )
            committed += r_ap.frames
            if r_ap.reason == "deadline_exceeded":
                return _ret(False, committed, "deadline_exceeded")
            if r_ap.reached and int(session.state.room_id) == start_room_id:
                unlock_ok = True
                if lock_color in ("red", "green", "yellow"):
                    cap_blk = _find_nearby_door_cap_block(env, target_px)
                    cap_px = (cap_blk[0] * 16 + 8, cap_blk[1] * 16 + 8) if cap_blk is not None else target_px
                    unlock_ok, unlock_f = skills.open_locked_door_at_cap(
                        session, cap_px, lock_color, door_direction="up", deadline=deadline,
                    )
                    committed += unlock_f
                if unlock_ok and not skills._deadline_exceeded(deadline):
                    ch_ok, ch_f = _call_ceiling_hatch_live(
                        session, target_px, use_rom=use_rom, jobs=jobs, deadline=deadline, log=log,
                    )
                    committed += ch_f
                    if ch_ok:
                        if nav_meta is not None:
                            nav_meta["tier"] = "live_ceiling_hatch"
                        return _ret(True, committed, "ok")
            if int(session.state.room_id) != start_room_id:
                ok_d, wf = _wait_door_transition(session, start_room_id, deadline=deadline)
                committed += wf
                if ok_d:
                    if nav_meta is not None:
                        nav_meta["tier"] = "live_ceiling_hatch"
                    return _ret(True, committed, "ok")
            if skills._deadline_exceeded(deadline):
                return _ret(False, committed, "deadline_exceeded")
            if nav_meta is not None:
                nav_meta["attempted_controller"] = "live_reactive"

        # 2. Restore-free closed-loop obstacle approaches (no beam/search trials).
        live_app, app_used = _try_live_room_approach(
            session, target_px, goal_kind=goal_kind, caps=caps, deadline=deadline,
        )
        if app_used:
            committed += app_used
            if live_app and nav_meta is not None:
                nav_meta["approach"] = live_app
            if int(session.state.room_id) != start_room_id:
                ok_door, wait_f = _wait_door_transition(session, start_room_id, deadline=deadline)
                committed += wait_f
                if nav_meta is not None and live_app:
                    nav_meta["tier"] = live_app
                if not ok_door:
                    return _ret(False, committed, "deadline_exceeded" if skills._deadline_exceeded(deadline) else "door_transition_timeout")
                return _ret(True, committed, "ok")
            if skills._deadline_exceeded(deadline):
                return _ret(False, committed, "deadline_exceeded")

        # 3. Primary Tier-0 reactive navigation (restore-free).
        clipdata = ram.read_room_clipdata(env)
        rx_stall = 450 if (clipdata.width >= 48 or clipdata.height >= 48) else 135
        rx_max_frames = max(
            3600
            if (clipdata.width >= 128 or clipdata.height >= 128)
            else (
                3000
                if (clipdata.width >= 96 or clipdata.height >= 96)
                else 2400
            ),
            max_frames_per_leg,
        )
        rres = reactive_nav.run_reactive_nav(
            session, target_px, goal_kind=goal_kind, lock_color=lock_color,
            item_plm_slot=item_plm_slot, item_name=item_name,
            is_elevator=is_elevator, elevator_dir=elevator_direction,
            max_frames=rx_max_frames, stall_frames=rx_stall,
            restore_on_fail=False, capture_best_snapshot=False, deadline=deadline,
            bg_planner=bg_planner,
        )
        committed += rres.frames
        if nav_meta is not None:
            nav_meta["reactive_stop"] = rres.reason
            if rres.last_in_room_px is not None:
                nav_meta["last_in_room_px"] = list(rres.last_in_room_px)
        if rres.reason == "deadline_exceeded":
            return _ret(False, committed, "deadline_exceeded")
        if rres.reached:
            if nav_meta is not None:
                nav_meta["tier"] = f"reactive:{rres.reason}"
            return _ret(True, committed, "ok")

        # 3b. Restore-free multi-leg waypoint chain when single-shot reactive_nav stalled on a winding room.
        cur_st_ch = session.sync_state() if hasattr(session, "sync_state") else session.state
        if (
            rres.reason in ("stalled", "max_frames")
            and not is_elevator
            and int(cur_st_ch.room_id) == start_room_id
            and int(cur_st_ch.health) > 0
            and not bool(getattr(cur_st_ch, "dead", False))
            and not skills._deadline_exceeded(deadline)
        ):
            ch_clip = ram.read_room_clipdata(env)
            ch_caps = pathfind.inventory_caps_from_state(cur_st_ch)
            ch_legs = _plan_guide_legs(
                ch_clip.clip, ch_clip.bts, (int(cur_st_ch.samus_x), int(cur_st_ch.samus_y)), target_px, ch_caps,
                avoid_px=_live_enemy_positions(session),
            )
            if len(ch_legs) >= 3:
                ch_ok, ch_f, ch_reason, ch_last_px = _run_reactive_leg_chain(
                    session, ch_legs, target_px, goal_kind=goal_kind, lock_color=lock_color,
                    item_plm_slot=item_plm_slot, item_name=item_name,
                    is_elevator=is_elevator, elevator_dir=elevator_direction,
                    start_room_id=start_room_id, deadline=deadline, bg_planner=bg_planner,
                )
                committed += ch_f
                if ch_last_px is not None and nav_meta is not None:
                    nav_meta["last_in_room_px"] = list(ch_last_px)
                if ch_reason == "deadline_exceeded" and skills._deadline_exceeded(deadline):
                    return _ret(False, committed, "deadline_exceeded")
                if ch_ok:
                    if nav_meta is not None:
                        nav_meta["tier"] = f"reactive_chain:{ch_reason}"
                    return _ret(True, committed, "ok")

        # 4. General live recovery maneuver + ONE adjusted reactive retry before abandoning edge.
        cur_st = session.sync_state() if hasattr(session, "sync_state") else session.state
        if (
            rres.reason != "no_path"
            and int(cur_st.room_id) == start_room_id
            and int(cur_st.health) > 0
            and not bool(getattr(cur_st, "dead", False))
            and not skills._deadline_exceeded(deadline)
        ):
            rec_res = run_live_recovery_maneuver(
                session,
                target_px=target_px,
                caps=caps,
                last_stop_reason=rres.reason,
                max_frames=120,
                water_room=water_room,
                deadline=deadline,
            )
            committed += rec_res.frames
            if nav_meta is not None:
                nav_meta["recovery_attempts"] = int(nav_meta.get("recovery_attempts", 0)) + (1 if rec_res.attempted else 0)
                nav_meta["recovery_mode"] = rec_res.mode
                nav_meta["recovery_displacement_px"] = rec_res.displacement_px
            if rec_res.detail == "deadline_exceeded":
                if nav_meta is not None:
                    nav_meta["recovery_succeeded"] = False
                return _ret(False, committed, "deadline_exceeded")
            if rec_res.detail == "samus_died":
                if nav_meta is not None:
                    nav_meta["recovery_succeeded"] = False
                if (
                    pre_rx_snap is not None
                    and not is_live_guarded_env(env)
                    and not is_elevator
                    and not leave_with_runway
                    and not skills._deadline_exceeded(deadline)
                ):
                    _restore_snapshot(session, pre_rx_snap, pre_rx_frame, nav_meta=nav_meta)
                    ok_hs, hs_f, _hs_det = _try_hard_room_solvers(
                        session, target_px, start_room_id=start_room_id, goal_kind=goal_kind,
                        from_node=from_node, to_node=to_node, strat_names=strat_names, lock_color=lock_color,
                        item_plm_slot=item_plm_slot, item_name=item_name, is_elevator=is_elevator,
                        elevator_direction=elevator_direction, deadline=deadline, jobs=jobs,
                        nav_meta=nav_meta, skip_red_tower=True,
                    )
                    if ok_hs:
                        return _ret(True, pre_wait + hs_f, "ok")
                return _ret(False, committed, f"live_reactive:{rres.reason}")
            if rec_res.detail == "room_changed" and goal_kind == "door":
                ok_d, wf = _wait_door_transition(session, start_room_id, deadline=deadline)
                committed += wf
                if ok_d:
                    if nav_meta is not None:
                        nav_meta["recovery_succeeded"] = True
                        nav_meta["tier"] = f"live_recovery:{rec_res.mode}"
                    return _ret(True, committed, "ok")
            post_rec = session.sync_state() if hasattr(session, "sync_state") else session.state
            if (
                int(post_rec.room_id) == start_room_id
                and int(post_rec.health) > 0
                and not bool(getattr(post_rec, "dead", False))
                and not skills._deadline_exceeded(deadline)
            ):
                rres2 = reactive_nav.run_reactive_nav(
                    session, target_px, goal_kind=goal_kind, lock_color=lock_color,
                    item_plm_slot=item_plm_slot, item_name=item_name,
                    is_elevator=is_elevator, elevator_dir=elevator_direction,
                    max_frames=min(rx_max_frames, 1200),
                    stall_frames=min(rx_stall, 240),
                    restore_on_fail=False, capture_best_snapshot=False, deadline=deadline,
                    bg_planner=bg_planner,
                )
                committed += rres2.frames
                if nav_meta is not None:
                    nav_meta["reactive_stop"] = rres2.reason
                    if rres2.last_in_room_px is not None:
                        nav_meta["last_in_room_px"] = list(rres2.last_in_room_px)
                if rres2.reason == "deadline_exceeded":
                    if nav_meta is not None:
                        nav_meta["recovery_succeeded"] = False
                    return _ret(False, committed, "deadline_exceeded")
                if rres2.reached:
                    if nav_meta is not None:
                        nav_meta["recovery_succeeded"] = True
                        nav_meta["tier"] = f"live_recovery+reactive:{rres2.reason}"
                    return _ret(True, committed, "ok")
                if nav_meta is not None:
                    nav_meta["recovery_succeeded"] = False
                if (
                    pre_rx_snap is not None
                    and not is_live_guarded_env(env)
                    and not is_elevator
                    and not leave_with_runway
                    and not skills._deadline_exceeded(deadline)
                ):
                    _restore_snapshot(session, pre_rx_snap, pre_rx_frame, nav_meta=nav_meta)
                    ok_hs, hs_f, _hs_det = _try_hard_room_solvers(
                        session, target_px, start_room_id=start_room_id, goal_kind=goal_kind,
                        from_node=from_node, to_node=to_node, strat_names=strat_names, lock_color=lock_color,
                        item_plm_slot=item_plm_slot, item_name=item_name, is_elevator=is_elevator,
                        elevator_direction=elevator_direction, deadline=deadline, jobs=jobs,
                        nav_meta=nav_meta, skip_red_tower=True,
                    )
                    if ok_hs:
                        return _ret(True, pre_wait + hs_f, "ok")
                return _ret(False, committed, f"live_reactive:{rres2.reason}")

        if (
            pre_rx_snap is not None
            and not is_live_guarded_env(env)
            and not is_elevator
            and not leave_with_runway
            and not skills._deadline_exceeded(deadline)
        ):
            _restore_snapshot(session, pre_rx_snap, pre_rx_frame, nav_meta=nav_meta)
            ok_hs, hs_f, _hs_det = _try_hard_room_solvers(
                session, target_px, start_room_id=start_room_id, goal_kind=goal_kind,
                from_node=from_node, to_node=to_node, strat_names=strat_names, lock_color=lock_color,
                item_plm_slot=item_plm_slot, item_name=item_name, is_elevator=is_elevator,
                elevator_direction=elevator_direction, deadline=deadline, jobs=jobs,
                nav_meta=nav_meta, skip_red_tower=True,
            )
            if ok_hs:
                return _ret(True, pre_wait + hs_f, "ok")

        return _ret(False, committed, f"live_reactive:{rres.reason}")

    last_bank_attempt: BankAttempt | None = None

    def _try_solution_bank(max_energy_lost: int | None = None) -> tuple[bool, int]:
        """Replay a stored crossing of this edge; the session is untouched on a miss."""
        nonlocal last_bank_attempt
        # Never commit a stationary bank donor when the next room needs a leaveWithRunway entry!
        if bank is None or lock_color == "gray" or leave_with_runway or skills._deadline_exceeded(deadline):
            last_bank_attempt = None
            return False, 0
        bk_wall = 8.0
        if deadline is not None:
            rem_bk = max(0.0, deadline - time.monotonic())
            # Give the bank 55% of tight 12-15s budgets (up to 8s) instead of starving
            # stitch+replay / prefix+controller at 2.5s while leaving futile time to beam.
            bk_wall = min(8.0, max(5.5, rem_bk * 0.55))
            if rem_bk < 7.0:
                bk_wall = max(0.5, rem_bk - 1.5)
        got = try_bank(
            session, bank, target_px, goal_kind=goal_kind, item_plm_slot=item_plm_slot, item_name=item_name,
            lock_color=lock_color, door_direction=door_direction,
            is_elevator=is_elevator, elevator_direction=elevator_direction,
            max_energy_lost=max_energy_lost, max_wall_s=bk_wall, deadline=deadline,
        )
        last_bank_attempt = got
        if nav_meta is not None:
            nav_meta["bank"] = got.to_meta()
            if got.ok:
                nav_meta["tier"] = f"bank:{got.how}"
                if got.last_in_room_px is not None:
                    nav_meta["last_in_room_px"] = list(got.last_in_room_px)
        _add_meta_cost(nav_meta, simulated_frames=got.simulated_frames, state_restores=got.trials)
        return got.ok, got.frames

    def _try_bank_guided_repair(
        attempt: BankAttempt | None,
        fallback_legs: Sequence[pathfind.GuideLeg] = (),
        *,
        in_suitless_water: bool = False,
    ) -> tuple[bool, int]:
        """Play the best on-track donor prefix and run a bounded beam search along the donor's remaining trace."""
        if (
            attempt is None
            or attempt.ok
            or is_live
            or bank is None
            or lock_color == "gray"
            or skills._deadline_exceeded(deadline)
        ):
            return False, 0
        if len(attempt.best_donor_guide_px) < 2:
            return False, 0
        if not attempt.best_donor_compatible and (
            not attempt.best_prefix_actions or attempt.best_prefix_progress < 0.25
        ):
            return False, 0
        if not attempt.best_prefix_actions and not attempt.best_donor_compatible:
            return False, 0

        now = time.monotonic()
        if deadline is not None:
            rem_s = max(0.0, deadline - now)
            budget_s = min(18.0, rem_s * 0.30)
        else:
            budget_s = 18.0
        if budget_s < 1.0:
            return False, 0
        repair_deadline = now + budget_s
        if deadline is not None:
            repair_deadline = min(repair_deadline, deadline)

        rep_snap = env.em.get_state()
        rep_frame = int(getattr(session, "frame", 0))
        prev_tier = nav_meta.get("tier") if nav_meta is not None else None
        prev_last_px = list(nav_meta["last_in_room_px"]) if (nav_meta is not None and "last_in_room_px" in nav_meta) else None

        def _rollback_repair(reason: str) -> tuple[bool, int]:
            _restore_snapshot(session, rep_snap, rep_frame, nav_meta=nav_meta)
            if nav_meta is not None:
                if prev_tier is None:
                    nav_meta.pop("tier", None)
                else:
                    nav_meta["tier"] = prev_tier
                if prev_last_px is None:
                    nav_meta.pop("last_in_room_px", None)
                else:
                    nav_meta["last_in_room_px"] = prev_last_px
                if isinstance(nav_meta.get("bank"), dict):
                    nav_meta["bank"]["repair"] = reason
            return False, 0

        prefix_frames = 0
        if attempt.best_prefix_actions:
            prefix_arr = np.asarray(attempt.best_prefix_actions, dtype=np.uint8).reshape(-1, 12)
            prefix_frames = _replay_actions(
                session, prefix_arr, "maprando_bank_prefix", start_room_id=start_room_id, nav_meta=nav_meta,
            )
        post_st = session.sync_state()
        if int(post_st.health) <= 0 or bool(getattr(post_st, "dead", False)):
            return _rollback_repair("prefix_died")
        if int(post_st.room_id) != start_room_id:
            if goal_kind == "door" and not is_elevator:
                ok_d, wf = _wait_door_transition(session, start_room_id, deadline=repair_deadline)
                if ok_d:
                    if nav_meta is not None:
                        nav_meta["tier"] = "bank:prefix+beam"
                        if isinstance(nav_meta.get("bank"), dict):
                            nav_meta["bank"]["repair"] = "prefix_door"
                    if attempt.best_donor_row_id:
                        bank.note_use((), attempt.best_donor_row_id)
                    return True, prefix_frames + wf
            return _rollback_repair("prefix_left_room")

        guide_pts = list(attempt.best_donor_guide_px)
        cur_px = (int(post_st.samus_x), int(post_st.samus_y))
        if math.hypot(cur_px[0] - guide_pts[0][0], cur_px[1] - guide_pts[0][1]) > 8.0:
            guide_pts.insert(0, cur_px)

        rep_clip = ram.read_room_clipdata(env)
        rep_caps = pathfind.inventory_caps_from_state(post_st)
        repair_legs = _build_donor_repair_legs(
            guide_pts, rep_clip, rep_caps, target_px, fallback_legs=fallback_legs,
        )
        if not repair_legs:
            return _rollback_repair("empty_donor_guide")

        if nav_meta is not None:
            nav_meta["attempted_controller"] = "bank_guided_beam"
            nav_meta.pop("tier", None)
        ok_r, f_r, err_r, done_r = _execute_legs_tier1(
            session, repair_legs, clipdata=rep_clip, caps=rep_caps, start_room_id=start_room_id,
            target_px=target_px, goal_kind=goal_kind, use_rom=use_rom,
            item_plm_slot=item_plm_slot, item_name=item_name, lock_color=lock_color,
            is_elevator=is_elevator, use_reactive=use_reactive,
            width=min(width, 160), max_frames_per_leg=min(max_frames_per_leg, 720),
            jobs=jobs, elevator_direction=elevator_direction, door_direction=door_direction,
            suitless_water=in_suitless_water, strat_names=strat_names, retry_attempt=retry_attempt,
            deadline=repair_deadline, log=log, nav_meta=nav_meta,
        )
        if not ok_r:
            return _rollback_repair(err_r or "no_hit")

        total_r = prefix_frames + f_r
        if not done_r:
            if is_elevator:
                if nav_meta is not None and int(session.state.room_id) == start_room_id:
                    nav_meta["last_in_room_px"] = [int(session.state.samus_x), int(session.state.samus_y)]
                el_ok, el_f, el_d = skills.board_and_ride_elevator(
                    session, target_px, start_room_id, direction=elevator_direction, deadline=repair_deadline,
                )
                if not el_ok:
                    return _rollback_repair(f"elevator_{el_d}")
                total_r += el_f
            elif goal_kind == "item":
                total_r += _wait_item_fanfare(session, deadline=repair_deadline)
            elif goal_kind == "door":
                if nav_meta is not None and int(session.state.room_id) == start_room_id:
                    nav_meta["last_in_room_px"] = [int(session.state.samus_x), int(session.state.samus_y)]
                ok_d, wf = _wait_door_transition(session, start_room_id, deadline=repair_deadline)
                if not ok_d:
                    return _rollback_repair("door_transition_timeout")
                total_r += wf

        if nav_meta is not None:
            nav_meta["tier"] = "bank:prefix+beam"
            if isinstance(nav_meta.get("bank"), dict):
                nav_meta["bank"]["repair"] = "ok"
                nav_meta["bank"]["repair_frames"] = total_r
        if attempt.best_donor_row_id:
            bank.note_use((), attempt.best_donor_row_id)
        return True, total_r

    tried_ceiling_hatch = False

    def _try_ceiling_hatch() -> tuple[bool, int]:
        nonlocal tried_ceiling_hatch
        tried_ceiling_hatch = True
        snapshot, frame = env.em.get_state(), session.frame
        if nav_meta is not None:
            nav_meta["attempted_controller"] = "ceiling_hatch"
        sub_meta: dict[str, Any] = {}
        ok_ap, approach_frames, _ = navigate_in_room(
            session, (target_px[0], target_px[1] + 60), goal_kind="region", rom_path=use_rom,
            width=width, jobs=jobs, use_reactive=use_reactive, deadline=deadline, nav_meta=sub_meta, log=log,
        )
        _add_meta_cost(
            nav_meta,
            search_wall_s=float(sub_meta.get("search_wall_s", 0.0)),
            simulated_frames=int(sub_meta.get("simulated_frames", 0)),
            state_restores=int(sub_meta.get("state_restores", 0)),
        )
        if ok_ap:
            unlock_frames = 0
            if lock_color in ("red", "green", "yellow"):
                cap_blk = _find_nearby_door_cap_block(env, target_px)
                cap_px = (cap_blk[0] * 16 + 8, cap_blk[1] * 16 + 8) if cap_blk is not None else target_px
                opened, unlock_frames = skills.open_locked_door_at_cap(
                    session, cap_px, lock_color, door_direction="up", deadline=deadline,
                )
                if not opened or skills._deadline_exceeded(deadline):
                    _restore_snapshot(session, snapshot, frame, nav_meta=nav_meta)
                    return False, 0
            ch_t0 = time.monotonic()
            hatch_frames = skills.search_ceiling_hatch(
                session, target_px, rom_path=use_rom, jobs=jobs, deadline=deadline, log=log,
            )
            _add_meta_cost(
                nav_meta,
                search_wall_s=time.monotonic() - ch_t0,
                state_restores=0 if hatch_frames else 1,
            )
            if hatch_frames:
                if nav_meta is not None:
                    nav_meta["tier"] = "ceiling_hatch"
                return True, approach_frames + unlock_frames + hatch_frames
        _restore_snapshot(session, snapshot, frame, nav_meta=nav_meta)
        return False, 0

    if (
        goal_kind == "door"
        and not is_elevator
        and target_px[1] <= 16
        and caps.gravity
        and caps.space_jump
        and lock_color in (None, "blue", "red", "green", "yellow")
        and (
            door_direction == "up"
            or (start_room_id == 0xD5A7 and start_state.samus_y >= 500)
        )
    ):
        ok_bk, bk_frames = _try_solution_bank()
        if ok_bk:
            return _ret(True, pre_wait + bk_frames, "ok")
        ok_ch, ch_frames = _try_ceiling_hatch()
        if ok_ch:
            return _ret(True, pre_wait + ch_frames, "ok")
        if skills._deadline_exceeded(deadline):
            return _ret(False, pre_wait, "deadline_exceeded")
    clipdata = ram.read_room_clipdata(env)
    suitless_water = water_room and not caps.gravity
    leg_max_arc = 550.0 if suitless_water else 900.0
    legs = _plan_guide_legs(
        clipdata.clip, clipdata.bts, (start_state.samus_x, start_state.samus_y), target_px, caps,
        max_arc_px=leg_max_arc, avoid_px=_live_enemy_positions(session),
    )
    approach_kw: dict[str, Any] = {
        "goal_kind": goal_kind,
        "caps": caps,
        "needs_bomb": any(leg.needs_bomb for leg in legs),
        "deadline": deadline,
        "legs": legs,
    }
    if leave_with_runway:
        try:
            if "leave_with_runway" in inspect.signature(skills.prepare_room_approach).parameters:
                approach_kw["leave_with_runway"] = True
        except (TypeError, ValueError):
            pass
    approach, used = skills.prepare_room_approach(
        session, target_px, **approach_kw,
    )
    if used:
        pre_wait += used
        if nav_meta is not None:
            nav_meta["approach"] = approach
        if session.state.room_id != start_room_id:
            if leave_with_runway and door_direction in ("left", "right"):
                rw_hold = buttons(door_direction.upper(), "B")
                ok_door, wait_f = _wait_door_transition(
                    session, start_room_id, deadline=deadline, hold_action=rw_hold, settle_frames=0,
                )
            else:
                ok_door, wait_f = _wait_door_transition(session, start_room_id, deadline=deadline)
            pre_wait += wait_f
            if nav_meta is not None:
                nav_meta["tier"] = approach
            if not ok_door:
                return _ret(False, pre_wait, "deadline_exceeded" if skills._deadline_exceeded(deadline) else "door_transition_timeout")
            return _ret(True, pre_wait, "ok")
        clipdata = ram.read_room_clipdata(env)
        legs = _plan_guide_legs(
            clipdata.clip, clipdata.bts, (session.state.samus_x, session.state.samus_y), target_px, caps,
            max_arc_px=leg_max_arc, avoid_px=_live_enemy_positions(session),
        )
    if not legs:
        ok_bk, bk_frames = _try_solution_bank()
        if ok_bk:
            return _ret(True, pre_wait + bk_frames, "ok")
        if not leave_with_runway and not skills._deadline_exceeded(deadline):
            ok_hs, hs_f, _hs_det = _try_hard_room_solvers(
                session, target_px, start_room_id=start_room_id, goal_kind=goal_kind,
                from_node=from_node, to_node=to_node, strat_names=strat_names, lock_color=lock_color,
                item_plm_slot=item_plm_slot, item_name=item_name, is_elevator=is_elevator,
                elevator_direction=elevator_direction, deadline=deadline, jobs=jobs,
                nav_meta=nav_meta, skip_red_tower=True,
            )
            if ok_hs:
                return _ret(True, pre_wait + hs_f, "ok")
        ok_rep, rep_frames = _try_bank_guided_repair(last_bank_attempt, (), in_suitless_water=suitless_water)
        if ok_rep:
            return _ret(True, pre_wait + rep_frames, "ok")
        if skills._deadline_exceeded(deadline):
            return _ret(False, pre_wait, "deadline_exceeded")
        if goal_kind == "door" and not is_elevator:
            if target_px[1] <= 16 and lock_color in (None, "blue", "red", "green", "yellow"):
                ok_ch, ch_frames = _try_ceiling_hatch()
                if ok_ch:
                    return _ret(True, pre_wait + ch_frames, "ok")
                if skills._deadline_exceeded(deadline):
                    return _ret(False, pre_wait, "deadline_exceeded")
            if lock_color in (None, "blue"):
                used = skills.shoot_floor_hatch(session, target_px, deadline=deadline)
                if used:
                    if nav_meta is not None:
                        nav_meta["tier"] = "floor_hatch"
                    return _ret(True, pre_wait + used, "ok")
        return _ret(False, pre_wait, "no_grid_path")

    initial_snapshot, initial_frame = env.em.get_state(), int(getattr(session, "frame", 0))
    best_prefix: np.ndarray | None = None

    def _run_t1(
        use_legs: Sequence[pathfind.GuideLeg],
        use_clip: ram.RoomClipdata,
        use_caps: pathfind.InventoryCaps,
        *,
        t1_use_reactive: bool = use_reactive,
        t1_deadline: float | None = deadline,
    ) -> tuple[bool, int, str, bool]:
        if nav_meta is not None:
            nav_meta.pop("last_in_room_px", None)
        return _execute_legs_tier1(
            session, use_legs, clipdata=use_clip, caps=use_caps, start_room_id=start_room_id,
            target_px=target_px, goal_kind=goal_kind, use_rom=use_rom,
            item_plm_slot=item_plm_slot, item_name=item_name, lock_color=lock_color,
            is_elevator=is_elevator, use_reactive=t1_use_reactive, width=width,
            max_frames_per_leg=max_frames_per_leg, jobs=jobs, elevator_direction=elevator_direction,
            door_direction=door_direction, suitless_water=suitless_water,
            strat_names=strat_names, retry_attempt=retry_attempt,
            deadline=t1_deadline, log=log, nav_meta=nav_meta,
        )

    if use_reactive and lock_color != "gray":
        rx_start_hp = int(ram.parse_env_state(env).health)
        rx_stall = 450 if (clipdata.width >= 48 or clipdata.height >= 48) else 135
        rx_max_frames = max(
            3600
            if (clipdata.width >= 128 or clipdata.height >= 128)
            else (
                3000
                if (clipdata.width >= 96 or clipdata.height >= 96)
                else 2400
            ),
            max_frames_per_leg,
        )
        if nav_meta is not None:
            nav_meta["attempted_controller"] = "reactive"
        rres = reactive_nav.run_reactive_nav(
            session, target_px, goal_kind=goal_kind, lock_color=lock_color,
            item_plm_slot=item_plm_slot, item_name=item_name,
            is_elevator=is_elevator, elevator_dir=elevator_direction,
            max_frames=rx_max_frames, stall_frames=rx_stall,
            restore_on_fail=True, capture_best_snapshot=True, deadline=deadline,
        )
        if nav_meta is not None:
            nav_meta["reactive_stop"] = rres.reason
            if rres.reached and rres.last_in_room_px is not None:
                nav_meta["last_in_room_px"] = list(rres.last_in_room_px)
        if not rres.reached and rres.reason != "deadline_exceeded":
            _add_meta_cost(nav_meta, simulated_frames=rres.frames, state_restores=1)
        if rres.reason == "deadline_exceeded":
            if rres.frames > 0:
                _add_meta_cost(nav_meta, simulated_frames=rres.frames, state_restores=1)
            return _ret(False, pre_wait, "deadline_exceeded")
        if rres.reached:
            rx_end_hp = int(session.sync_state().health)
            if (
                not is_elevator
                and _reactive_damage_is_heavy(rx_start_hp, rx_end_hp, low_energy_threshold)
                and not skills._deadline_exceeded(deadline)
            ):
                rx_snap = env.em.get_state()
                rx_frame = int(getattr(session, "frame", 0))
                rec = getattr(session, "frames", None)
                rx_actions = list(rec[initial_frame:rx_frame]) if isinstance(rec, list) else None
                rx_last_px = list(nav_meta["last_in_room_px"]) if (nav_meta is not None and "last_in_room_px" in nav_meta) else None
                _restore_snapshot(session, initial_snapshot, initial_frame, nav_meta=nav_meta)
                ok_bk, bk_frames = _try_solution_bank(max_energy_lost=max(0, rx_start_hp - rx_end_hp - 1))
                if ok_bk:
                    return _ret(True, pre_wait + bk_frames, "ok")
                race_cap = time.monotonic() + (45.0 if rx_end_hp <= 25 else 25.0)
                t1_deadline = min(deadline, race_cap) if deadline is not None else race_cap
                ok_alt, f_alt, _err_alt, done_alt = _run_t1(
                    legs, clipdata, caps, t1_use_reactive=False, t1_deadline=t1_deadline,
                )
                alt_final_ok = ok_alt
                if ok_alt and not done_alt:
                    if goal_kind == "item":
                        f_alt += _wait_item_fanfare(session, deadline=t1_deadline)
                    elif goal_kind == "door":
                        if nav_meta is not None and int(session.state.room_id) == start_room_id:
                            nav_meta["last_in_room_px"] = [int(session.state.samus_x), int(session.state.samus_y)]
                        alt_final_ok, wait_f = _wait_door_transition(session, start_room_id, deadline=t1_deadline)
                        f_alt += wait_f
                alt_end_hp = int(session.sync_state().health) if alt_final_ok else -1
                if alt_final_ok and alt_end_hp > rx_end_hp:
                    if nav_meta is not None:
                        nav_meta["tier"] = f"{nav_meta.get('tier', 'beam')}+saved_hp"
                        nav_meta["reactive_hp"] = rx_end_hp
                        nav_meta["beam_hp"] = alt_end_hp
                    return _ret(True, pre_wait + f_alt, "ok")
                _restore_snapshot(session, rx_snap, initial_frame, nav_meta=nav_meta)
                session.frame = rx_frame
                if isinstance(rec, list) and rx_actions is not None:
                    rec[initial_frame:] = rx_actions
                session.sync_state()
                if nav_meta is not None:
                    if rx_last_px is not None:
                        nav_meta["last_in_room_px"] = rx_last_px
                    else:
                        nav_meta.pop("last_in_room_px", None)
            if nav_meta is not None:
                nav_meta["tier"] = f"reactive:{rres.reason}"
            return _ret(True, pre_wait + rres.frames, "ok")
        if rres.best_snapshot is not None and (rres.start_dist_tiles - rres.best_dist_tiles) >= 6.0:
            best_prefix = rres.actions[:rres.best_actions_prefix_len]
        if (
            not rres.reached
            and rres.reason in ("stalled", "max_frames")
            and not is_elevator
            and len(legs) >= 3
            and not skills._deadline_exceeded(deadline)
        ):
            ch_pre_f = 0
            ch_use_legs = legs
            if best_prefix is not None and len(best_prefix) > 0:
                ch_pre_f = _replay_actions(session, best_prefix, "maprando_reactive_chain_prefix")
                ch_st_s = session.sync_state() if hasattr(session, "sync_state") else ram.parse_env_state(env)
                if int(ch_st_s.room_id) == start_room_id and int(ch_st_s.health) > 0:
                    ch_cd_s = ram.read_room_clipdata(env)
                    ch_caps_s = pathfind.inventory_caps_from_state(ch_st_s)
                    ch_re = _plan_guide_legs(
                        ch_cd_s.clip, ch_cd_s.bts, (int(ch_st_s.samus_x), int(ch_st_s.samus_y)), target_px, ch_caps_s,
                        avoid_px=_live_enemy_positions(session),
                    )
                    if len(ch_re) >= 3:
                        ch_use_legs = ch_re
                    else:
                        _restore_snapshot(session, initial_snapshot, initial_frame, nav_meta=nav_meta)
                        ch_pre_f = 0
                else:
                    _restore_snapshot(session, initial_snapshot, initial_frame, nav_meta=nav_meta)
                    ch_pre_f = 0
            ch_ok, ch_f, ch_reason, ch_last_px = _run_reactive_leg_chain(
                session, ch_use_legs, target_px, goal_kind=goal_kind, lock_color=lock_color,
                item_plm_slot=item_plm_slot, item_name=item_name,
                is_elevator=is_elevator, elevator_dir=elevator_direction,
                start_room_id=start_room_id, deadline=deadline,
            )
            if ch_ok:
                if nav_meta is not None:
                    nav_meta["tier"] = f"reactive_chain:{ch_reason}"
                    if ch_last_px is not None:
                        nav_meta["last_in_room_px"] = list(ch_last_px)
                return _ret(True, pre_wait + ch_pre_f + ch_f, "ok")
            _restore_snapshot(session, initial_snapshot, initial_frame, nav_meta=nav_meta)
            _add_meta_cost(nav_meta, simulated_frames=ch_pre_f + ch_f, state_restores=1)
            if ch_reason == "deadline_exceeded" and skills._deadline_exceeded(deadline):
                return _ret(False, pre_wait, "deadline_exceeded")
        # Mirror live_mode's fast (~1.5s) recovery maneuver + reactive retry when a real
        # reactive attempt stalled on a missed ledge or obstacle, restoring cleanly on miss.
        if (
            not rres.reached
            and rres.reason in ("stalled", "max_frames")
            and rres.frames >= 60
            and len(rres.actions) >= 60
            and not is_elevator
            and not skills._deadline_exceeded(deadline)
            and (deadline is None or (deadline - time.monotonic()) >= 4.0)
        ):
            rec_cap = time.monotonic() + 2.5
            rec_dl = min(deadline, rec_cap) if deadline is not None else rec_cap
            rec_pre_f = _replay_actions(session, rres.actions, "maprando_reactive_stall_prefix")
            cur_rec_st = session.sync_state() if hasattr(session, "sync_state") else ram.parse_env_state(env)
            rec_sim_f = rec_pre_f
            if (
                int(cur_rec_st.room_id) == start_room_id
                and int(cur_rec_st.health) > 0
                and not bool(getattr(cur_rec_st, "dead", False))
                and not skills._deadline_exceeded(rec_dl)
            ):
                rec_res = run_live_recovery_maneuver(
                    session,
                    target_px=target_px,
                    caps=caps,
                    last_stop_reason=rres.reason,
                    max_frames=120,
                    water_room=water_room,
                    deadline=rec_dl,
                )
                rec_sim_f += rec_res.frames
                if rec_res.detail == "room_changed" and goal_kind == "door":
                    ok_rd, wf_rd = _wait_door_transition(session, start_room_id, deadline=rec_dl)
                    rec_sim_f += wf_rd
                    if ok_rd and int(session.sync_state().health) > 0:
                        if nav_meta is not None:
                            nav_meta["tier"] = f"live_recovery:{rec_res.mode}"
                        return _ret(True, pre_wait + rec_sim_f, "ok")
                post_rec_s = session.sync_state() if hasattr(session, "sync_state") else ram.parse_env_state(env)
                if (
                    rec_res.detail not in ("samus_died", "deadline_exceeded")
                    and int(post_rec_s.room_id) == start_room_id
                    and int(post_rec_s.health) > 0
                    and not bool(getattr(post_rec_s, "dead", False))
                    and not skills._deadline_exceeded(rec_dl)
                ):
                    rres2 = reactive_nav.run_reactive_nav(
                        session, target_px, goal_kind=goal_kind, lock_color=lock_color,
                        item_plm_slot=item_plm_slot, item_name=item_name,
                        is_elevator=is_elevator, elevator_dir=elevator_direction,
                        max_frames=min(rx_max_frames, 1200),
                        stall_frames=min(rx_stall, 240),
                        restore_on_fail=False, capture_best_snapshot=False, deadline=rec_dl,
                    )
                    rec_sim_f += rres2.frames
                    if rres2.reached and int(session.sync_state().health) > 0:
                        if nav_meta is not None:
                            nav_meta["tier"] = f"live_recovery+reactive:{rres2.reason}"
                            if rres2.last_in_room_px is not None:
                                nav_meta["last_in_room_px"] = list(rres2.last_in_room_px)
                        return _ret(True, pre_wait + rec_sim_f, "ok")
            _restore_snapshot(session, initial_snapshot, initial_frame, nav_meta=nav_meta)
            _add_meta_cost(nav_meta, simulated_frames=rec_sim_f, state_restores=1)
            if skills._deadline_exceeded(deadline):
                return _ret(False, pre_wait, "deadline_exceeded")

    ok_bk, bk_frames = _try_solution_bank()
    if ok_bk:
        return _ret(True, pre_wait + bk_frames, "ok")
    if not leave_with_runway and not skills._deadline_exceeded(deadline):
        ok_hs, hs_f, _hs_det = _try_hard_room_solvers(
            session, target_px, start_room_id=start_room_id, goal_kind=goal_kind,
            from_node=from_node, to_node=to_node, strat_names=strat_names, lock_color=lock_color,
            item_plm_slot=item_plm_slot, item_name=item_name, is_elevator=is_elevator,
            elevator_direction=elevator_direction, deadline=deadline, jobs=jobs,
            nav_meta=nav_meta, skip_red_tower=True,
        )
        if ok_hs:
            return _ret(True, pre_wait + hs_f, "ok")
    ok_rep, rep_frames = _try_bank_guided_repair(last_bank_attempt, legs, in_suitless_water=suitless_water)
    if ok_rep:
        return _ret(True, pre_wait + rep_frames, "ok")
    if skills._deadline_exceeded(deadline):
        return _ret(False, pre_wait, "deadline_exceeded")

    all_legs_ok, completed_directly, fail_reason, total_frames = False, False, "", pre_wait

    if best_prefix is not None and not skills._deadline_exceeded(deadline):
        prefix_frames = _replay_actions(session, best_prefix, "maprando_reactive_prefix")
        if nav_meta is not None:
            nav_meta["handoff"] = True
            nav_meta["handoff_prefix_frames"] = prefix_frames
        h_state, h_clip = ram.parse_env_state(env), ram.read_room_clipdata(env)
        h_caps = pathfind.inventory_caps_from_state(h_state)
        h_legs = _plan_guide_legs(
            h_clip.clip, h_clip.bts, (h_state.samus_x, h_state.samus_y), target_px, h_caps,
            avoid_px=_live_enemy_positions(session),
        )
        if h_legs:
            h_t0 = time.monotonic()
            # Cap handoff beam so a bad prefix never starves full-room beam or macro search.
            h_deadline = deadline
            if deadline is not None:
                rem_h = max(0.0, deadline - h_t0)
                if rem_h > 8.0:
                    h_deadline = min(deadline, h_t0 + min(26.0, rem_h * 0.30))
            ok_h, f_h, err_h, done_h = _run_t1(h_legs, h_clip, h_caps, t1_deadline=h_deadline)
            h_elapsed = time.monotonic() - h_t0
            if ok_h:
                all_legs_ok, completed_directly, total_frames = True, done_h, pre_wait + prefix_frames + f_h
                if nav_meta is not None:
                    nav_meta["tier"] = f"handoff+{nav_meta.get('tier', 'tier1')}"
            else:
                fail_reason = err_h
                _restore_snapshot(session, initial_snapshot, initial_frame, nav_meta=nav_meta)
                if (
                    (err_h == "deadline_exceeded" and skills._deadline_exceeded(deadline))
                    or ("walljump_" in err_h and h_elapsed >= 40.0)
                ):
                    return _ret(False, pre_wait + prefix_frames + f_h, err_h)

    macro_eligible = (
        not is_live
        and use_reactive
        and goal_kind in ("door", "item")
        and not is_elevator
        and lock_color != "gray"
        and callable(getattr(macro_search, "search_macro_path", None))
    )

    if not all_legs_ok:
        if skills._deadline_exceeded(deadline):
            _restore_snapshot(session, initial_snapshot, initial_frame, nav_meta=nav_meta)
            return _ret(False, total_frames, "deadline_exceeded")
        t1_full_deadline = deadline
        if macro_eligible and deadline is not None:
            rem_t1 = max(0.0, deadline - time.monotonic())
            if rem_t1 >= 10.0:
                macro_reserve = min(22.0, max(8.0, rem_t1 * 0.45))
                t1_full_deadline = min(deadline, time.monotonic() + max(3.5, rem_t1 - macro_reserve))
        ok_t1, f_t1, err_t1, done_t1 = _run_t1(legs, clipdata, caps, t1_deadline=t1_full_deadline)
        all_legs_ok, completed_directly, total_frames = ok_t1, done_t1, pre_wait + f_t1
        if not ok_t1:
            fail_reason = err_t1

    if not all_legs_ok and macro_eligible and not skills._deadline_exceeded(deadline):
        macro_cap_s = 22.0 if retry_attempt == 0 else 30.0
        rem_macro = macro_cap_s if deadline is None else max(0.0, deadline - time.monotonic())
        if rem_macro >= 3.5:
            # Prefer starting macro_search from reactive_nav's best_prefix (already halfway up
            # tall climbs like Parlor or on the floor in Post Crocomire), then fall back to root.
            macro_starts: list[tuple[str, Any | None]] = []
            if best_prefix is not None and len(best_prefix) > 0:
                macro_starts.append(("handoff+macro_search", best_prefix))
            macro_starts.append(("macro_search", None))
            total_m_budget = min(macro_cap_s, rem_macro)
            for ms_i, (ms_tier, ms_prefix) in enumerate(macro_starts):
                if skills._deadline_exceeded(deadline):
                    break
                rem_now = total_m_budget if deadline is None else max(0.0, deadline - time.monotonic())
                if rem_now < 3.0:
                    break
                frac_m = 0.55 if (ms_i == 0 and len(macro_starts) > 1 and rem_now >= 10.0) else 1.0
                m_budget = min(total_m_budget * frac_m, rem_now)
                _restore_snapshot(session, initial_snapshot, initial_frame, nav_meta=nav_meta)
                m_t0 = time.monotonic()
                m_f0 = int(getattr(session, "frame", initial_frame))
                if ms_prefix is not None:
                    _replay_actions(session, ms_prefix, "maprando_macro_prefix")
                m_st = session.sync_state()
                if int(m_st.room_id) != start_room_id or int(m_st.health) <= 0:
                    _restore_snapshot(session, initial_snapshot, initial_frame, nav_meta=nav_meta)
                    continue
                m_caps = pathfind.inventory_caps_from_state(m_st)
                m_macros = _filtered_macro_actions(env, m_caps, m_st, strat_names=strat_names)
                dist_tiles = math.hypot(target_px[0] - int(m_st.samus_x), target_px[1] - int(m_st.samus_y)) / 16.0
                min_gain = max(4.0, min(11.0, dist_tiles * 0.11))
                m_deadline = min(deadline, m_t0 + m_budget) if deadline is not None else (m_t0 + m_budget)

                def _macro_finisher(dl_ref: float = m_deadline) -> bool:
                    rfin = reactive_nav.run_reactive_nav(
                        session, target_px, goal_kind=goal_kind, lock_color=lock_color,
                        item_plm_slot=item_plm_slot, item_name=item_name,
                        is_elevator=False, max_frames=650, stall_frames=120,
                        restore_on_fail=False, capture_best_snapshot=False, deadline=dl_ref,
                    )
                    if rfin.reached and nav_meta is not None and rfin.last_in_room_px is not None:
                        nav_meta["last_in_room_px"] = list(rfin.last_in_room_px)
                    return bool(rfin.reached)

                if nav_meta is not None:
                    nav_meta["attempted_controller"] = ms_tier
                m_kwargs: dict[str, Any] = {
                    "goal_kind": goal_kind,
                    "deadline": m_deadline,
                    "max_seconds": m_budget,
                    "max_nodes": 1200,
                    "log": log,
                }
                try:
                    m_sig = inspect.signature(macro_search.search_macro_path).parameters
                    has_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in m_sig.values())
                    if "min_gain_tiles" in m_sig or has_var_kw:
                        m_kwargs["min_gain_tiles"] = min_gain
                    if ("macros" in m_sig or has_var_kw) and m_macros:
                        m_kwargs["macros"] = m_macros
                except (TypeError, ValueError):
                    pass
                ok_m = macro_search.search_macro_path(session, target_px, _macro_finisher, **m_kwargs)
                _add_meta_cost(nav_meta, search_wall_s=time.monotonic() - m_t0, state_restores=0 if ok_m else 1)
                if ok_m:
                    all_legs_ok = True
                    completed_directly = True
                    total_frames = pre_wait + max(0, int(getattr(session, "frame", m_f0)) - m_f0)
                    if nav_meta is not None:
                        nav_meta["tier"] = ms_tier
                    break
                _restore_snapshot(session, initial_snapshot, initial_frame, nav_meta=nav_meta)

    if not all_legs_ok:
        if (
            not tried_ceiling_hatch
            and goal_kind == "door"
            and not is_elevator
            and target_px[1] <= 16
            and door_direction == "up"
            and caps.gravity
            and caps.space_jump
            and lock_color in (None, "blue", "red", "green", "yellow")
            and not skills._deadline_exceeded(deadline)
        ):
            _restore_snapshot(session, initial_snapshot, initial_frame, nav_meta=nav_meta)
            ok_ch, ch_frames = _try_ceiling_hatch()
            if ok_ch:
                return _ret(True, pre_wait + ch_frames, "ok")
            if skills._deadline_exceeded(deadline):
                return _ret(False, pre_wait, "deadline_exceeded")
        return _ret(False, total_frames, fail_reason or "beam_no_hit")
    if completed_directly:
        return _ret(True, total_frames, "ok")

    if is_elevator:
        if nav_meta is not None and int(session.state.room_id) == start_room_id:
            nav_meta["last_in_room_px"] = [int(session.state.samus_x), int(session.state.samus_y)]
        el_ok, el_frames, el_detail = skills.board_and_ride_elevator(
            session, target_px, start_room_id, direction=elevator_direction, deadline=deadline,
        )
        total_frames += el_frames
        if not el_ok:
            return _ret(False, total_frames, "deadline_exceeded" if el_detail == "deadline_exceeded" else f"elevator_{el_detail}")
        return _ret(True, total_frames, "ok")

    if goal_kind == "item":
        total_frames += _wait_item_fanfare(session, deadline=deadline)
        return _ret(True, total_frames, "ok")

    if goal_kind == "door":
        if nav_meta is not None and int(session.state.room_id) == start_room_id:
            nav_meta["last_in_room_px"] = [int(session.state.samus_x), int(session.state.samus_y)]
        ok, wait_frames = _wait_door_transition(session, start_room_id, deadline=deadline)
        total_frames += wait_frames
        if not ok:
            return _ret(False, total_frames, "deadline_exceeded" if skills._deadline_exceeded(deadline) else "door_transition_timeout")
        return _ret(True, total_frames, "ok")

    return _ret(True, total_frames, "ok")


# ---------------------------------------------------------------------------
# Power-on boot + blind exploration loop
# ---------------------------------------------------------------------------


def boot_maprando_to_landing_site(env: Any, *, max_frames: int = 1800, tape: RouteTape | None = None) -> int:
    """Boot a fresh Map Rando ROM from power-on to Landing Site ordinary gameplay."""
    env.reset()
    start_act = buttons("START")
    a_act = buttons("A")
    idle = idle_action()
    for frame in range(1, max_frames + 1):
        if frame % 16 in (0, 1):
            act = start_act
        elif frame % 16 in (8, 9):
            act = a_act
        else:
            act = idle
        env.step(act)
        if tape is not None:
            tape.append(act)
        st = ram.parse_env_state(env, frame=frame)
        if (
            st.game_state == ram.GS_ORDINARY
            and st.room_id != 0
            and st.door_transition == 0
            and st.health > 0
            and ram.read_wram_u16(env, _ADDR_SAMUS_INPUT_HANDLER) == _SAMUS_INPUT_NORMAL
        ):
            for _ in range(5):
                env.step(idle)
                if tape is not None:
                    tape.append(idle)
            return frame + 5
    raise TimeoutError(f"Map Rando ROM did not reach ordinary gameplay within {max_frames} frames")


def _fallback_target_px(room_model: Any, node_id: int) -> tuple[int, int] | None:
    if room_model is None:
        return None
    if node_id in room_model.item_coords_blocks:
        bx, by = room_model.item_coords_blocks[node_id]
        return bx * 16 + 8, by * 16 + 8
    node = room_model.nodes.get(node_id)
    if node is None:
        return None
    ex, ey = RoomLogicIndex._expected_door_block(node)
    if ex > 0 or ey > 0:
        return int(round(ex * 16)), int(round(ey * 16))
    cells = getattr(node, "screen_cells", None) or ()
    if cells:
        avg_sx = sum(int(sx) for sx, _sy in cells) / len(cells)
        avg_sy = sum(int(sy) for _sx, sy in cells) / len(cells)
        return int(round(avg_sx * 256.0 + 128.0)), int(round(avg_sy * 256.0 + 128.0))
    return None


def _inventory_summary(inv: InventorySnapshot) -> dict[str, Any]:
    return {
        "items": sorted(inv.items),
        "flags": sorted(inv.flags),
        "energy": inv.energy,
        "max_energy": inv.max_energy,
        "reserve_energy": inv.reserve_energy,
        "missiles": inv.missiles,
        "max_missiles": inv.max_missiles,
        "supers": inv.supers,
        "max_supers": inv.max_supers,
        "power_bombs": inv.power_bombs,
        "max_power_bombs": inv.max_power_bombs,
    }


def _is_traversable_door(room_model: Any, node_id: int, perc: RoomPerception) -> bool:
    if room_model is None:
        return node_id in perc.door_positions_px
    node = room_model.nodes.get(node_id)
    if node is None:
        return False
    ntype = str(getattr(node, "node_type", "") or "").lower()
    sub = str(getattr(node, "node_sub_type", "") or "").lower()
    return ntype in ("door", "exit") and sub not in ("closed", "closedwall")


def _is_transition_bidirectional(
    src_model: Any,
    src_door: int,
    dst_model: Any,
    dst_node: int | None,
    arrival_locks: dict[int, str],
) -> bool:
    if dst_node is None:
        return False
    arr_lock = arrival_locks.get(dst_node)
    if arr_lock is not None and str(arr_lock).strip().lower() != "blue":
        return False
    if dst_model is not None:
        dnode = dst_model.nodes.get(dst_node)
        if dnode is None:
            return False
        if (
            str(getattr(dnode, "node_type", "") or "").lower() == "entrance"
            or str(getattr(dnode, "node_sub_type", "") or "").lower() in ("closed", "closedwall")
        ):
            return False
    if src_model is not None:
        snode = src_model.nodes.get(src_door)
        if snode is not None and (
            str(getattr(snode, "node_type", "") or "").lower() in ("exit", "entrance")
            or str(getattr(snode, "node_sub_type", "") or "").lower() in ("closed", "closedwall")
        ):
            return False
    return True


def _resolve_observed_exit_node(
    perc: RoomPerception,
    intended_node: int,
    last_px: Any,
) -> tuple[int | None, bool]:
    """Return ``(observed_exit_node, is_wrong_exit)`` by comparing ``last_px`` to room doors."""
    if last_px is None or not perc.door_positions_px:
        return intended_node, False
    lx, ly = int(last_px[0]), int(last_px[1])
    nearest_nid = min(
        perc.door_positions_px,
        key=lambda nid: (
            math.hypot(lx - perc.door_positions_px[nid][0], ly - perc.door_positions_px[nid][1]),
            nid,
        ),
    )
    d_nearest = math.hypot(
        lx - perc.door_positions_px[nearest_nid][0], ly - perc.door_positions_px[nearest_nid][1]
    )
    intended_pos = perc.door_positions_px.get(intended_node)
    d_intended = (
        math.hypot(lx - intended_pos[0], ly - intended_pos[1])
        if intended_pos is not None
        else float("inf")
    )
    if nearest_nid == intended_node:
        return intended_node, False
    if d_nearest <= 112.0 and d_nearest + 32.0 < d_intended:
        return nearest_nid, True
    if d_intended > 128.0:
        return None, True
    return intended_node, False


def _capture_step_item_baseline(
    env: Any,
    state: ram.SuperMetroidState,
    *,
    room_id: int,
    slot: int | None,
    item_arg: int | None,
    item_name: str | None,
) -> dict[str, Any]:
    plm_initial_id = 0
    if slot is not None:
        plm_initial_id = ram.read_wram_u16(env, plm.ADDR_PLM_ID + 2 * slot)
        if item_arg is None:
            item_arg = ram.read_wram_u16(env, plm.ADDR_PLM_ROOM_ARG + 2 * slot)
    bit_addr: int | None = None
    bit_mask = 0
    if item_arg is not None:
        byte_off = int(item_arg) >> 3
        mask = 1 << (int(item_arg) & 7)
        if 0 <= byte_off < 32:
            addr = ram.ADDR_ITEM_BITS + byte_off
            if not (ram.read_wram_u8(env, addr) & mask):
                bit_addr, bit_mask = addr, mask
    return {
        "room_id": int(room_id),
        "slot": slot,
        "plm_initial_id": plm_initial_id,
        "bit_addr": bit_addr,
        "bit_mask": bit_mask,
        "item_name": item_name,
        "collected_items": int(state.collected_items),
        "collected_beams": int(state.collected_beams),
        "max_missiles": int(state.max_missiles),
        "max_supers": int(state.max_super_missiles),
        "max_pbs": int(state.max_power_bombs),
        "max_health": int(state.max_health),
        "max_reserve": int(state.max_reserve_health),
    }


def _verify_step_item_collected(
    env: Any,
    post_state: ram.SuperMetroidState,
    base: dict[str, Any],
) -> bool:
    if int(post_state.room_id) != base["room_id"]:
        return False
    if base["bit_addr"] is not None and (ram.read_wram_u8(env, base["bit_addr"]) & base["bit_mask"]):
        return True
    if base["slot"] is not None and base["plm_initial_id"] != 0:
        return ram.read_wram_u16(env, plm.ADDR_PLM_ID + 2 * base["slot"]) == 0
    # Fallback only when no PLM slot / bit was available.
    norm = (base["item_name"] or "").strip().lower().replace(" ", "_").replace("-", "_")
    if norm in _ITEM_BIT_BY_NAME:
        m = _ITEM_BIT_BY_NAME[norm]
        return bool(int(post_state.collected_items) & m) and not (base["collected_items"] & m)
    if norm in _BEAM_BIT_BY_NAME:
        m = _BEAM_BIT_BY_NAME[norm]
        return bool(int(post_state.collected_beams) & m) and not (base["collected_beams"] & m)
    if norm in reactive_nav._CAP_ATTR_BY_NAME:
        st_attr, base_attr = reactive_nav._CAP_ATTR_BY_NAME[norm]
        return int(getattr(post_state, st_attr)) > int(base[base_attr])
    return (
        int(post_state.collected_items) != base["collected_items"]
        or int(post_state.collected_beams) != base["collected_beams"]
        or int(post_state.max_missiles) > base["max_missiles"]
        or int(post_state.max_super_missiles) > base["max_supers"]
        or int(post_state.max_power_bombs) > base["max_pbs"]
        or int(post_state.max_health) > base["max_health"]
        or int(post_state.max_reserve_health) > base["max_reserve"]
    )


def _verify_passive_item_collected(
    env: Any,
    post_state: ram.SuperMetroidState,
    base: dict[str, Any],
) -> bool:
    """Verify passive pickup of a room item during a non-``intra_item`` step.

    Works both in-room and across door exits (e.g. ``Gravity Suit Room n1->n2``
    passively grabbing ``PowerBomb`` on the way to the exit door) by checking the
    global WRAM item bit first, then in-room PLM disappearance, then specific
    item/beam/capacity delta when no WRAM bit was available.
    """
    if base["bit_addr"] is not None:
        return bool(ram.read_wram_u8(env, base["bit_addr"]) & base["bit_mask"])
    if int(post_state.room_id) == base["room_id"]:
        return _verify_step_item_collected(env, post_state, base)
    norm = (base["item_name"] or "").strip().lower().replace(" ", "_").replace("-", "_")
    if norm in _ITEM_BIT_BY_NAME:
        m = _ITEM_BIT_BY_NAME[norm]
        return bool(int(post_state.collected_items) & m) and not (base["collected_items"] & m)
    if norm in _BEAM_BIT_BY_NAME:
        m = _BEAM_BIT_BY_NAME[norm]
        return bool(int(post_state.collected_beams) & m) and not (base["collected_beams"] & m)
    if norm in reactive_nav._CAP_ATTR_BY_NAME:
        st_attr, base_attr = reactive_nav._CAP_ATTR_BY_NAME[norm]
        return int(getattr(post_state, st_attr)) > int(base[base_attr])
    return False


def _need_ammo_refill(inv: InventorySnapshot) -> bool:
    """Return True when any owned ammo pool is empty (or Missiles < 5 with 0 Supers for red doors)."""
    return bool(
        (inv.max_missiles > 0 and (inv.missiles == 0 or (inv.missiles < 5 and inv.supers == 0)))
        or (inv.max_supers > 0 and inv.supers == 0)
        or (inv.max_power_bombs > 0 and inv.power_bombs == 0)
    )


def _is_credits_reached(env: Any, state: ram.SuperMetroidState) -> bool:
    """Return True once the final credits screen has completed."""
    if int(state.game_state) != 39:
        return False
    return bool(ram.credits_complete(env))


def _is_escape_active(
    env: Any,
    state: ram.SuperMetroidState,
    defeated_flags: frozenset[str],
) -> bool:
    """Return True during the Zebes escape sequence after Mother Brain."""
    hook = getattr(combat_adapter, "is_escape_active", None)
    if callable(hook):
        return bool(hook(env))
    return bool(
        int(getattr(state, "timer_type", 0)) != 0
        or "f_DefeatedMotherBrain" in defeated_flags
        or "f_BeatSuperMetroid" in defeated_flags
        or combat_adapter.is_boss_defeated(env, combat_adapter.ROOM_MOTHER_BRAIN)
    )


def _board_escape_ship_and_credits(
    session: Any,
    *,
    deadline: float | None = None,
    board_timeout: int = 2400,
    credits_timeout: int = 24_000,
) -> tuple[bool, int, str]:
    """Board Samus's ship during Zebes escape and wait cleanly through credits."""
    _ = deadline
    hook = getattr(combat_adapter, "play_escape_ship_and_credits", None)
    if callable(hook):
        frame0 = int(getattr(session, "frame", 0))
        try:
            hook(session, board_timeout=board_timeout, credits_timeout=credits_timeout)
        except Exception as exc:
            used = max(0, int(getattr(session, "frame", 0)) - frame0)
            msg = str(exc).strip().replace("\n", " ")[:80]
            detail = f"escape_ship_error:{type(exc).__name__}:{msg}" if msg else f"escape_ship_error:{type(exc).__name__}"
            return False, used, detail
        used = max(0, int(getattr(session, "frame", 0)) - frame0)
        ok = _is_credits_reached(session.env, session.sync_state())
        return ok, used, "credits_reached" if ok else "credits_not_complete"

    env = session.env
    frames = 0
    down_act = buttons("DOWN")
    idle = idle_action()

    # Fallback: press DOWN while standing on/near the ship deck until ending starts.
    if int(session.state.game_state) not in (38, 39):
        for elapsed in range(board_timeout):
            if skills._deadline_exceeded(deadline):
                return False, frames, "deadline_exceeded"
            st = session.state
            if int(st.game_state) in (38, 39):
                break
            if int(st.room_id) != ROOM_LANDING_SITE or st.health <= 0 or st.dead:
                return False, frames, "ship_boarding_failed"
            act = down_act if (st.game_state == ram.GS_ORDINARY and elapsed % 2 == 0) else idle
            session.step(act, "maprando_escape_board_ship")
            frames += 1
        else:
            return False, frames, "ship_boarding_timeout"

    # Hold neutral inputs until the final credits screen finishes.
    for _ in range(credits_timeout):
        if skills._deadline_exceeded(deadline):
            return False, frames, "deadline_exceeded"
        st = session.state
        if _is_credits_reached(env, st):
            return True, frames, "credits_reached"
        if int(st.game_state) not in (38, 39):
            return False, frames, "credits_aborted"
        session.step(idle, "maprando_credits_wait")
        frames += 1
    return False, frames, "credits_timeout"


_PLM_ENERGY_REFILL = 0xB6DF
_PLM_MISSILE_REFILL = 0xB6EB


def _resolve_refill_station_px(
    env: Any,
    room_id: int,
    room_model: Any,
    target_node: int,
    sub_type: str | None,
) -> tuple[tuple[int, int] | None, str]:
    """Locate a Gunship or Energy/Missile refill pod from live PLMs and clipdata."""
    if room_id == ROOM_LANDING_SITE and target_node == _SHIP_NODE_ID:
        return _SHIP_POS_PX, "ship"
    kind = (sub_type or "auto").strip().lower()
    want_pid = (
        _PLM_ENERGY_REFILL
        if kind == "energy"
        else (_PLM_MISSILE_REFILL if kind == "missile" else None)
    )
    if want_pid is not None:
        buf = np.asarray(env.get_ram(), dtype=np.uint8)
        cd = ram.read_room_clipdata(env)
        for slot in range(40):
            id_addr = plm.ADDR_PLM_ID + 2 * slot
            blk_addr = plm.ADDR_PLM_BLOCK + 2 * slot
            if blk_addr + 1 >= len(buf) or id_addr + 1 >= len(buf):
                break
            pid = int(buf[id_addr]) | (int(buf[id_addr + 1]) << 8)
            if pid != want_pid:
                continue
            blk = int(buf[blk_addr]) | (int(buf[blk_addr + 1]) << 8)
            if cd.width <= 0:
                break
            bx, by = (blk // 2) % cd.width, (blk // 2) // cd.width
            px, py = bx * 16 + 8, by * 16 + 8
            left_open = 0 <= bx - 2 and 0 <= by < cd.height and int(cd.clip[by, bx - 2]) == 0x0
            right_open = bx + 2 < cd.width and 0 <= by < cd.height and int(cd.clip[by, bx + 2]) == 0x0
            if kind == "energy":
                if left_open:
                    return (px - 25, py + 3), kind
                if right_open:
                    return (px + 25, py + 3), kind
            else:
                if right_open:
                    return (px + 25, py + 3), kind
                if left_open:
                    return (px - 25, py + 3), kind
            return (px, py - 16), kind
    return _fallback_target_px(room_model, target_node), kind


def _is_maridia_tube_broken(env: Any) -> bool:
    if ram.read_wram_u8(env, ram.ADDR_EVENT_FLAGS + 1) & 0x08:
        return True
    st = ram.parse_env_state(env)
    if int(st.room_id) == 0xCEFB:
        cd = ram.read_room_clipdata(env)
        if cd.height > 26 and cd.width > 8 and int(cd.clip[26, 8]) == 0:
            return True
    return False


def _break_maridia_tube(
    session: Any,
    *,
    deadline: float | None = None,
    max_wait_frames: int = 440,
) -> tuple[bool, int, str]:
    """Break the Maridia Tube glass (0xCEFB) with 1 Power Bomb and cancel back to Beam."""
    env = session.env
    if _is_maridia_tube_broken(env):
        return True, 0, "tube_already_broken"
    frames = 0
    ok_sel, used = skills.ensure_weapon_selected(
        session, skills.WEAPON_POWER_BOMB, max_frames=40,
    )
    frames += used
    if not ok_sel:
        return False, frames, "pb_select_failed"
    idle = idle_action()
    # Settle onto the tube floor before double-tapping DOWN into Morph Ball.
    prev_y = int(session.state.samus_y)
    stable = 0
    for _ in range(48):
        if skills._deadline_exceeded(deadline):
            return False, frames, "deadline_exceeded"
        if skills._is_morphed_state(session.state):
            break
        session.step(idle, "maprando_tube_settle")
        frames += 1
        cur_y = int(session.state.samus_y)
        stable = stable + 1 if cur_y == prev_y else 0
        prev_y = cur_y
        if stable >= 4:
            break
    ok_m, used_m = skills._morph_down(session, max_frames=48)
    frames += used_m
    if not ok_m:
        return False, frames, "tube_morph_failed"
    pb_before = int(session.state.power_bombs)
    x_act = buttons("X")
    for _ in range(6):
        session.step(x_act, "maprando_tube_pb")
        frames += 1
        if int(session.state.power_bombs) < pb_before:
            break
    if int(session.state.power_bombs) >= pb_before:
        return False, frames, "tube_pb_not_laid"
    broken = False
    up_act = buttons("UP")
    a_act = buttons("A")
    for wait_i in range(max_wait_frames):
        if skills._deadline_exceeded(deadline):
            return False, frames, "deadline_exceeded"
        if _is_maridia_tube_broken(env):
            broken = True
            break
        if wait_i >= 100 and wait_i < 120 and skills._is_morphed_state(session.state):
            act = up_act
        elif wait_i >= 120 and (wait_i - 120) % 16 == 0:
            act = a_act
        else:
            act = idle
        session.step(act, "maprando_tube_wait")
        frames += 1
    if broken:
        _ok_b, used_b = skills.ensure_weapon_selected(session, skills.WEAPON_BEAM, max_frames=20)
        frames += used_b
        return True, frames, "tube_broken"
    return False, frames, "tube_break_timeout"


def _write_progress_file(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.parent / f".{path.name}.{os.getpid()}.tmp"
    tmp_path.write_text(json.dumps(payload) + "\n", encoding="utf-8")  # ``indent`` disables the C encoder
    os.replace(tmp_path, path)


def _read_escape_timer_seconds(env: Any, state: Any | None = None) -> float:
    """Return remaining escape timer seconds from WRAM BCD counters (0.0 if inactive)."""
    st = state if state is not None else ram.parse_env_state(env)
    if int(getattr(st, "timer_type", 0)) == 0:
        return 0.0
    try:
        m_bcd = int(ram.read_wram_u8(env, ram.ADDR_ESCAPE_TIMER_MINUTES))
        s_bcd = int(ram.read_wram_u8(env, ram.ADDR_ESCAPE_TIMER_SECONDS))
        f_bcd = int(ram.read_wram_u8(env, ram.ADDR_ESCAPE_TIMER_FRAMES))
        mins = (m_bcd >> 4) * 10 + (m_bcd & 0xF)
        secs = (s_bcd >> 4) * 10 + (s_bcd & 0xF)
        frms = (f_bcd >> 4) * 10 + (f_bcd & 0xF)
        return float(mins * 60 + secs) + (frms / 60.0)
    except Exception:
        return 0.0


def _is_boss_room_or_entry_edge(w: BlindWorldGraph, room_id: int, target_node: int) -> bool:
    """Return True if ``(room_id, *, target_node)`` is inside or leads directly into a boss room."""
    rid = int(room_id)
    if rid in combat_adapter.BOSS_ROOM_MAP:
        return True
    dst = w.door_links.get((rid, int(target_node)))
    return dst is not None and int(dst[0]) in combat_adapter.BOSS_ROOM_MAP


def _is_refill_edge_target(logic: RoomLogicIndex, room_id: int, node_id: int) -> bool:
    """Return True if ``(room_id, node_id)`` is Landing Site Ship or an Energy/Missile refill station."""
    if int(room_id) == ROOM_LANDING_SITE and int(node_id) == _SHIP_NODE_ID:
        return True
    rm = logic.by_snes_room_id(int(room_id))
    if rm is None:
        return False
    nd = rm.nodes.get(int(node_id))
    if nd is None:
        return False
    ntype = str(getattr(nd, "node_type", "") or "").lower()
    sub = str(getattr(nd, "node_sub_type", "") or "").lower()
    return ntype == "utility" and sub in ("ship", "energy", "missile", "recharge")


def _is_sole_room_exit(
    logic: RoomLogicIndex,
    world: BlindWorldGraph,
    room_id: int,
    from_node: int | None,
    step_kind: str,
    inv: InventorySnapshot | None = None,
    *,
    guide: SpoilerGuide | None = None,
    max_retries: int = 2,
    escape_active: bool = False,
) -> bool:
    """Return True when a door step is the sole reachable exit out of ``room_id``."""
    if step_kind not in ("intra_door", "cross_door"):
        return False
    rm = logic.by_snes_room_id(room_id)
    if rm is None:
        return False
    traversable_doors = [
        int(nid) for nid, nd in rm.nodes.items() if _is_traversable_door_node(nd)
    ]
    if len(traversable_doors) <= 1:
        return True
    if from_node is None or inv is None:
        return False
    try:
        locks_map = (
            guide._room_locks_map(world, room_id, escape_active=escape_active)
            if guide is not None
            else {n: c for (r, n), c in world.door_locks.items() if r == room_id}
        )
        reach = logic.reachable_in_room(
            room_id,
            int(from_node),
            inv,
            door_locks=locks_map,
            return_analysis="none",
            compute_blocked=False,
        )
    except Exception:
        return False
    open_exits: set[int] = set()
    for d in traversable_doors:
        if d != int(from_node):
            if d not in reach.reachable_nodes:
                continue
            if world.failed_attempts.get((room_id, int(from_node), d), 0) >= max_retries:
                continue
        if world.failed_attempts.get((room_id, d, d), 0) >= max_retries:
            continue
        if guide is not None:
            if (room_id, d) not in world.door_links:
                continue
            if not guide._can_cross_door(world, room_id, d, inv, escape_active=escape_active)[0]:
                continue
        else:
            lock = str(locks_map.get(d, "blue") or "blue").lower()
            if lock in ("wall", "closed", "closedwall", "gray"):
                continue
        open_exits.add(d)
    return len(open_exits) <= 1


def _effective_step_seconds(
    base_step_seconds: float,
    *,
    plan: ExplorationPlan | None,
    step_kind: str,
    retry_n: int,
    escape_active: bool,
    has_other_branch: bool,
    remaining_run_seconds: float | None = None,
    auto_backtrack: bool = False,
    sole_room_exit: bool = False,
) -> float:
    """Compute priority-tiered per-step wall budget capped by ``base_step_seconds``.

    Across real-ROM runs, >98% of succeeding steps finish inside 55s while >97% of
    failure wall burn comes from 120s flat timeouts on optional detours or doomed
    first-pass climbs. Tightening optional & try-0 budgets when alternatives exist
    reclaims 50-70% of wasted wall time while keeping full budget on retries, sole
    branches, sole exits of 1-door dead-end rooms, and escape so reachability is
    never sacrificed.
    """
    cap = float(base_step_seconds)
    if cap <= 0.0 and auto_backtrack and remaining_run_seconds is not None and has_other_branch:
        cap = min(120.0, max(15.0, float(remaining_run_seconds) * 0.4))
    if cap <= 0.0:
        return 0.0
    if escape_active or not has_other_branch or sole_room_exit:
        return cap
    reason = str(plan.reason or "") if plan is not None else ""
    goal_kind = str(plan.goal_kind or "") if plan is not None else ""
    if "(local-detour)" in reason:
        return min(cap, 25.0)
    if goal_kind in ("utility", "farm") or step_kind == "farm":
        return min(cap, 35.0 if retry_n == 0 else 60.0)
    if retry_n == 0:
        return min(cap, 55.0)
    return cap


@dataclass
class _RewindCheckpoint:
    """In-memory rewind point captured at a clean step boundary for automatic backtracking."""

    step_count: int
    frame: int
    total_frames: int
    boundary_index: int | None
    room_id: int
    room_name: str
    node_id: int
    energy: int
    max_energy: int
    inv: InventorySnapshot
    escape_active: bool
    boss_ready: frozenset[int]
    need_ammo: bool
    location: tuple[int | None, int | None, int | None]
    world_dict: dict[str, Any]
    items_log: list[dict[str, Any]]
    bosses_log: list[str]
    chosen_edge: tuple[int, int, int] | None
    chosen_kind: str
    env_state_z: bytes | None
    chosen_cross_door: tuple[int, int] | None = None
    chosen_goal: tuple[str, int, int] | None = None
    escape_timer_s: float = 0.0
    entry_runway_tiles: float = 0.0
    effort_level: int = 0


def _plan_primary_edge(plan: ExplorationPlan, room_id: int) -> tuple[int, int, int] | None:
    """Return ``(room_id, from_node, to_node)`` for the first executable step of ``plan``."""
    if not plan.steps:
        return None
    s0 = plan.steps[0]
    return (int(s0.room_id if s0.room_id else room_id), int(s0.from_node), int(s0.to_node))


def _plan_needs_leave_with_runway(
    logic: RoomLogicIndex,
    plan: ExplorationPlan,
    *,
    collapse_cross: bool,
) -> bool:
    """Return True when crossing the door must preserve running speed for a ``comeInRunning`` strat."""
    cross_idx = 1 if collapse_cross else 0
    if len(plan.steps) <= cross_idx + 1:
        return False
    cross_step = plan.steps[cross_idx]
    next_step = plan.steps[cross_idx + 1]
    if cross_step.kind != "cross_door" or cross_step.target_room is None:
        return False
    if next_step.room_id != cross_step.target_room or not next_step.strat_names:
        return False
    dst_room = logic.by_snes_room_id(int(cross_step.target_room))
    if dst_room is None:
        return False
    first_strat = next_step.strat_names[0]
    matching = [
        st for st in getattr(dst_room, "basic_strats", ())
        if st.from_node == next_step.from_node and st.name == first_strat
    ]
    if not matching:
        return False
    # Trigger leave_with_runway whenever the entry strat requires incoming runway speed
    # (comeInRunning, comeInShinecharging, comeInGettingBlueSpeed) and has no stationary twin.
    return any(st.come_in_running_min_tiles is not None for st in matching) and not any(
        st.come_in_running_min_tiles is None for st in matching
    )


def _is_recovery_plan(plan: ExplorationPlan) -> bool:
    """Return True when ``plan`` heads toward a refill station, farm spot, or Energy/Reserve Tank."""
    if plan.goal_kind in ("utility", "farm"):
        return True
    if plan.steps and plan.steps[0].kind in ("intra_refill", "farm", "utility"):
        return True
    reason_l = str(plan.reason or "").lower()
    return any(tok in reason_l for tok in ("refill", "etank", "e-tank", "reserve", "farm"))


def _plan_without_soft_failures(
    world: BlindWorldGraph,
    choose: Callable[[], ExplorationPlan | None],
    *,
    keep: Sequence[tuple[int, int, int]] = (),
    sticky: Sequence[tuple[int, int, int]] = (),
    preserve_farms: bool = False,
) -> ExplorationPlan | None:
    """Replan with soft failures forgiven except ``keep`` (and keeping ``sticky`` on pass 1).

    Backtracking and no-progress bans accumulate (a hub such as Crocomire
    Speedway can end up with most of its edges closed) and strand Samus behind
    the only way back (seed 4). When ``sticky`` or ``preserve_farms`` is set,
    forgive transient soft edges first while keeping proven heavy walls and
    dead farms closed, relaxing ``sticky`` only if nothing else is reachable.
    A real dead end still returns ``None`` and leaves the ledgers untouched.
    """
    saved_attempts = dict(world.failed_attempts)
    saved_farms = dict(world.failed_farms)
    saved_banned = set(world.banned_edges)
    kept = set(keep)
    sticky_set = {k for k in sticky if k not in kept}
    soft = [k for k in world.failed_attempts if k not in kept]
    if not soft and (preserve_farms or not saved_farms):
        return None

    def _restore_ledgers() -> None:
        world.failed_attempts.clear()
        world.failed_attempts.update(saved_attempts)
        world.failed_farms.clear()
        world.failed_farms.update(saved_farms)
        world.banned_edges.clear()
        world.banned_edges.update(saved_banned)

    # Pass 1: forgive only non-sticky soft edges, keeping proven sticky walls (and dead farms).
    if sticky_set:
        keep_p1 = kept | sticky_set
        soft_p1 = [k for k in saved_attempts if k not in keep_p1]
        if soft_p1:
            for key in soft_p1:
                world.failed_attempts.pop(key, None)
            world.banned_edges.intersection_update(keep_p1)
            if not preserve_farms:
                world.failed_farms.clear()
            plan = choose()
            if plan is not None:
                return plan
            _restore_ledgers()

    # Pass 2: forgive all soft edges except ``keep`` (still preserving dead farms if requested).
    for key in soft:
        world.failed_attempts.pop(key, None)
    world.banned_edges.intersection_update(kept)
    if not preserve_farms:
        world.failed_farms.clear()
    plan = choose()
    if plan is None and preserve_farms and saved_farms:
        world.failed_farms.clear()
        plan = choose()
    if plan is None:
        _restore_ledgers()
    return plan


def run_blind_maprando(
    rom_path: str | Path,
    *,
    start_state_path: str | Path | None = None,
    max_steps: int = 10,
    search_width: int = 160,
    jobs: int = 0,
    use_reactive: bool = True,
    max_seconds: float = 0.0,
    save_graph_path: str | Path | None = None,
    progress_file: str | Path | None = None,
    tape_path: str | Path | None = None,
    resume: bool = False,
    holdout: bool = False,
    low_energy_threshold: int = 40,
    max_retries: int = 2,
    spoiler_path: str | Path | None = None,
    live_mode: bool = False,
    stats_paths: Sequence[str | Path] | None = None,
    banned_edges: Sequence[tuple[int, int, int]] | None = None,
    max_no_progress_failures: int = 5,
    pace_realtime: bool = False,
    use_background_planner: bool = False,
    bank_path: str | Path | None = None,
    step_seconds: float = 0.0,
    auto_backtrack: bool = True,
    max_backtracks: int = 12,
    backtrack_failure_streak: int = 3,
    critical_energy_floor: int = 25,
    preset: str | None = None,
    log: Callable[[str], None] | None = None,
) -> MapRandoRunReport:
    """Run the blind Map Rando exploration loop on a live ROM with zero spoiler knowledge."""
    run_t0 = time.monotonic()
    hard_deadline: float | None = (run_t0 + max_seconds) if max_seconds > 0.0 else None
    effective_auto_backtrack = bool(auto_backtrack and not live_mode and max_backtracks > 0)
    initial_banned_edges: tuple[tuple[int, int, int], ...] = tuple(
        (int(r), int(u), int(v)) for (r, u, v) in (banned_edges or ())
    )
    resolved_rom = str(Path(rom_path).resolve())
    resolved_start = str(Path(start_state_path).resolve()) if start_state_path is not None else None
    prog_path = Path(progress_file) if progress_file is not None else None
    if holdout and resume:
        raise ValueError("A holdout run is one process from power-on, so it cannot resume")
    if (resume and tape_path is None) or (tape_path is not None and start_state_path is not None):
        raise ValueError("Tape recording requires power-on and resume requires a tape path")
    tape = RouteTape(Path(tape_path), Path(resolved_rom)) if tape_path is not None else None
    if tape is not None:
        if resume:
            tape.load()
        elif tape.path.exists():
            raise FileExistsError(tape.path)

    # T8: warm up the background planner worker process BEFORE power-on/gameplay.
    bg_planner: BackgroundPlanner | None = None
    if use_background_planner:
        bg_planner = BackgroundPlanner(spoiler_path=spoiler_path)
        bg_planner.start()

    env = common.make_maprando_env(resolved_rom, skip_dsp=True)
    resumed_frame_snaps: dict[int, tuple[bytes, ram.SuperMetroidState, frozenset[str]]] = {}
    if tape is not None and resume:
        if effective_auto_backtrack and tape.step_checkpoints:
            capture_frames = {int(s["end_frame"]) for s in tape.step_checkpoints[-24:] if int(s["end_frame"]) > 0}

            def _capture_resumed_frame(frame_idx: int, _env: Any) -> None:
                if frame_idx in capture_frames:
                    st_c = ram.parse_env_state(env, frame=frame_idx)
                    flags_c = _read_defeated_flags(env, room_id=int(st_c.room_id))
                    resumed_frame_snaps[frame_idx] = (
                        zlib.compress(env.em.get_state(), 1),
                        st_c,
                        flags_c,
                        _read_escape_timer_seconds(env, st_c),
                    )

            tape.replay(env, on_frame=_capture_resumed_frame)
        else:
            tape.replay(env)
    elif start_state_path is not None:
        env.reset()
        env.em.set_state(read_state_bytes(Path(start_state_path)))
    else:
        boot_maprando_to_landing_site(env, tape=tape)

    if live_mode:
        env = LiveGuardEnv(env, pace_realtime=pace_realtime)

    session = MapRandoSession(env, tape)
    # Live play cannot roll back, so it can neither try stored solutions nor trace new ones.
    bank = SolutionBank(bank_path) if bank_path is not None and not live_mode else None
    if bank is not None and session.frames is None:
        session.frames = []
    seen_rows = 0
    if bank is not None and holdout:
        seen_rows = bank.hold_out(Path(resolved_rom).stem)
        if log and seen_rows:
            log(f"[holdout] this seed is not blind: hiding {seen_rows} bank rows from earlier runs of it")
    saved = tape.checkpoint if tape is not None else {}
    total_frames = saved["total_frames"] if saved else _wait_samus_controllable(session, deadline=hard_deadline)
    if preset is not None:
        active_preset = normalize_preset_name(preset)
    elif spoiler_path is not None and Path(spoiler_path).is_file():
        try:
            sp_raw = json.loads(Path(spoiler_path).read_text(encoding="utf-8"))
            active_preset = normalize_preset_name(detect_spoiler_preset(sp_raw, spoiler_path=spoiler_path))
        except Exception:
            active_preset = normalize_preset_name(os.environ.get("MAPRANDO_PRESET", "Basic"))
    else:
        active_preset = normalize_preset_name(os.environ.get("MAPRANDO_PRESET", "Basic"))
    logic = RoomLogicIndex.load_preset(active_preset)
    world = BlindWorldGraph.from_dict(saved["world"], logic) if saved else BlindWorldGraph(logic)
    guide = SpoilerGuide.from_file(spoiler_path, logic) if spoiler_path is not None else None
    if guide is not None:
        guide.seed_world(world)
    if resume and saved:
        # Never carry a stale permanent ban or failed_attempts lock on any boss room,
        # incoming boss-entry door (e.g. Mother Brain #119, Spore Spawn #164), or
        # Metroid kill-room (e.g. Seed 18 0xDAE1 #163) across --resume.
        init_ban_set = set(initial_banned_edges)
        metroid_rooms_res = getattr(combat_adapter, "METROID_ROOMS", frozenset())

        def _is_boss_or_metroid_edge(r_e: int, v_e: int) -> bool:
            if _is_boss_room_or_entry_edge(world, r_e, v_e):
                return True
            if int(r_e) in metroid_rooms_res:
                return True
            dst_e = world.door_links.get((int(r_e), int(v_e)))
            return dst_e is not None and int(dst_e[0]) in metroid_rooms_res

        stale_bans = [
            bkey for bkey in world.banned_edges
            if bkey not in init_ban_set and _is_boss_or_metroid_edge(bkey[0], bkey[2])
        ]
        for bkey in stale_bans:
            world.banned_edges.discard(bkey)
            world.failed_attempts.pop(bkey, None)
        for fkey in list(world.failed_attempts):
            if fkey in init_ban_set:
                continue
            fr, _fu, fv = fkey
            if _is_boss_or_metroid_edge(fr, fv):
                del world.failed_attempts[fkey]

    previous_room, previous_door_ptr, tracked_node = saved.get("location", (None, None, None))
    steps_log = [StepRecord(**step) for step in saved.get("steps", ())]
    execution_stats = ExecutionStats.from_files(stats_paths) if stats_paths else ExecutionStats()
    if steps_log:
        execution_stats.merge(ExecutionStats.from_steps([asdict(s) for s in steps_log]))
    world.execution_stats = execution_stats
    if guide is not None:
        guide.execution_stats = execution_stats
    for b_room, b_from, b_to in initial_banned_edges:
        world.ban_edge(b_room, b_from, b_to, max_retries=max_retries)
    items_collected_log = list(saved.get("items", []))
    bosses_defeated_log = list(saved.get("bosses", []))
    stopped_reason = "max_steps_reached"
    samus_died = False
    saved_steps = len(steps_log) if saved else -1
    segment = new_segment(
        start_frame=len(tape.frames) if resume and tape is not None else 0,
        start_step=len(steps_log),
        options={
            "holdout": bool(holdout), "seen_rows": seen_rows, "live": bool(live_mode), "max_seconds": float(max_seconds),
            "step_seconds": float(step_seconds), "max_backtracks": int(max_backtracks), "width": int(search_width),
            "jobs": int(jobs), "bank_rows": len(bank) if bank is not None else 0,
            "spoiler": spoiler_path is not None, "banned_edges": len(initial_banned_edges),
        },
    )
    if tape is not None:
        tape.segments.append(segment)
    ledger = RunLedger(tape.path if tape is not None else None, segment)
    segment_start_frames = int(total_frames) if saved else 0
    effort = EffortMemory()
    progress_budget = WriteBudget()
    farm_attempts: dict[tuple[int, int], int] = {}
    farm_hop_attempts: dict[tuple[int, int, int], int] = {}
    failed_farm_sigs: set[tuple[int, int, int, int, int, int, int]] = set()
    no_progress_room: int | None = None
    no_progress_streak: int = 0
    consecutive_failures: int = 0
    last_executed_plan: ExplorationPlan | None = None
    last_progress_sig: tuple[int, int, int, int, int] = (
        len(world.collected_items),
        len(bosses_defeated_log),
        len(world.door_links),
        len(world.opened_doors),
        len(world.visited_rooms),
    )
    visit_counts_since_progress: dict[tuple[int, int, int, int], int] = {}
    last_zero_prog_sig: tuple[Any, ...] | None = None
    last_zero_prog_state: tuple[Any, ...] | None = None
    zero_prog_repeat_count: int = 0

    rewind_checkpoints: list[_RewindCheckpoint] = []
    branch_bans: dict[tuple[int, int, int, int], set[tuple[int, int, int]]] = {}
    persistent_dead_edges: dict[frozenset[str], set[tuple[int, int, int]]] = {}
    persistent_dead_farms: dict[frozenset[str], set[tuple[int, int]]] = {}
    heavy_failed_edges: dict[frozenset[str], set[tuple[int, int, int]]] = {}
    exhausted_checkpoints: set[tuple[int, int, int, int]] = set()
    forgiven_states: set[tuple[int, int, frozenset[str]]] = set()
    forgiven_dead_end_invs: set[frozenset[str]] = set()
    room_backtrack_hits: dict[int, int] = {}
    entered_runway_state: tuple[int, int, float] | None = None
    backtrack_events: list[dict[str, Any]] = []
    backtrack_count: int = 0

    if effective_auto_backtrack and tape is not None and resume and resumed_frame_snaps:
        end_to_bidx = {int(b["end_frame"]): bi for bi, b in enumerate(tape.boundaries)}
        for sc_snap in tape.step_checkpoints[-24:]:
            ef = int(sc_snap.get("end_frame", -1))
            sc_n = int(sc_snap.get("step_count", -1))
            b_idx = (
                int(sc_snap["boundary_index"])
                if sc_snap.get("boundary_index") is not None
                else end_to_bidx.get(ef)
            )
            if (
                ef not in resumed_frame_snaps
                or b_idx is None
                or b_idx >= len(tape.boundaries)
                or sc_n >= len(steps_log)
            ):
                continue
            blob_z, st_snap, flags_snap, esc_t_snap = resumed_frame_snaps[ef]
            next_rec = steps_log[sc_n]
            loc_raw = sc_snap.get("location", (None, None, None))
            r_id = int(next_rec.room_id)
            if int(st_snap.room_id) != r_id:
                continue
            n_id = next_rec.from_node if next_rec.from_node is not None else loc_raw[2]
            if n_id is None:
                continue
            inv_snap = InventorySnapshot.from_state(st_snap, flags=flags_snap)
            chosen_e = (
                (r_id, int(next_rec.from_node), int(next_rec.to_node))
                if (next_rec.from_node is not None and next_rec.to_node is not None)
                else None
            )
            chosen_cd = (
                (r_id, int(next_rec.to_node))
                if (next_rec.action_kind in ("intra_door", "cross_door") and next_rec.to_node is not None)
                else None
            )
            rewind_checkpoints.append(
                _RewindCheckpoint(
                    step_count=sc_n,
                    frame=ef,
                    total_frames=int(sc_snap.get("total_frames", ef)),
                    boundary_index=b_idx,
                    room_id=r_id,
                    room_name=str(next_rec.room_name),
                    node_id=int(n_id),
                    energy=int(st_snap.health),
                    max_energy=int(st_snap.max_health),
                    inv=inv_snap,
                    escape_active=bool(
                        int(getattr(st_snap, "timer_type", 0)) != 0
                        or "f_DefeatedMotherBrain" in flags_snap
                    ),
                    boss_ready=_call_ready_boss_rooms(st_snap, flags_snap, preset=active_preset),
                    need_ammo=_need_ammo_refill(inv_snap),
                    location=(loc_raw[0], loc_raw[1], loc_raw[2]),
                    world_dict=deepcopy(sc_snap["world"]),
                    items_log=deepcopy(list(sc_snap.get("items", ()))),
                    bosses_log=deepcopy(list(sc_snap.get("bosses", ()))),
                    chosen_edge=chosen_e,
                    chosen_kind=str(next_rec.action_kind),
                    env_state_z=blob_z,
                    chosen_cross_door=chosen_cd,
                    escape_timer_s=float(esc_t_snap),
                )
            )
        resumed_frame_snaps.clear()

    def _io_suspend() -> Any:
        return env.suspend_timing() if isinstance(env, LiveGuardEnv) else nullcontext()

    def _bank() -> None:
        nonlocal saved_steps
        if tape is not None and saved_steps != len(steps_log):
            if len(tape.frames) != session.frame:
                raise RuntimeError("Committed inputs do not match the session frame count")
            ledger.touch()
            with _io_suspend():
                tape.save(env, {
                    "world": world.to_dict(), "location": [previous_room, previous_door_ptr, tracked_node],
                    "steps": [asdict(step) for step in steps_log], "total_frames": total_frames,
                    "items": deepcopy(items_collected_log), "bosses": list(bosses_defeated_log),
                }, save_fork_checkpoint=True)
            saved_steps = len(steps_log)

    def _build_report(cur_perc: RoomPerception, cur_node: int | None, cur_inv: InventorySnapshot, stop_reason: str) -> MapRandoRunReport:
        exec_summary = summarize_execution_costs(steps_log, live_mode=live_mode)
        if isinstance(env, LiveGuardEnv):
            exec_summary["realtime_gate"] = env.realtime_report()
        if bg_planner is not None:
            exec_summary["background_planner"] = bg_planner.stats_dict()
        if not live_mode:
            # The step log only holds the surviving branch. Charge the run for everything it did.
            run_wall_s = ledger.wall_s
            exec_summary["kept_steps_realtime_ratio"] = exec_summary["realtime_ratio"]
            exec_summary["realtime_ratio"] = round(
                max(0, total_frames - segment_start_frames) / FPS_NOMINAL / max(run_wall_s, 1e-6), 4
            )
            exec_summary["run_wall_s"] = round(run_wall_s, 1)
        exec_summary["attempts"] = int(segment["attempts"])
        exec_summary["failed_attempts"] = int(segment["failures"])
        exec_summary["effort_level"] = effort.level
        exec_summary["backtracks_performed"] = len(backtrack_events)
        if backtrack_events:
            exec_summary["backtrack_events"] = list(backtrack_events)
        return MapRandoRunReport(
            rom_path=resolved_rom, start_state_path=resolved_start, steps_requested=max_steps,
            steps_executed=len(steps_log), total_frames=total_frames, rooms_visited=sorted(world.visited_rooms),
            doors_discovered=len(world.door_links), items_collected=items_collected_log,
            bosses_defeated=bosses_defeated_log, final_room_id=cur_perc.room_id, final_room_name=cur_perc.room_name,
            final_node_id=cur_node, final_inventory=_inventory_summary(cur_inv), stopped_reason=stop_reason,
            steps=steps_log, frontier=world.frontier_summary(cur_inv),
            live_mode=live_mode, execution_summary=exec_summary,
            execution_stats=execution_stats.to_dict(),
        )

    def _emit_progress(
        cur_perc: RoomPerception, cur_node: int | None, cur_inv: InventorySnapshot, *,
        in_progress: bool, active_goal: dict[str, Any] | None = None, stop_reason: str | None = None,
    ) -> None:
        # Off the live clock this file is a progress view, and rebuilding it grows with the run.
        if prog_path is None or (in_progress and not live_mode and not progress_budget.due()):
            return
        progress_t0 = time.monotonic()
        with _io_suspend():
            rep = _build_report(cur_perc, cur_node, cur_inv, stop_reason or ("in_progress" if in_progress else stopped_reason))
            payload = rep.to_dict()
            payload["in_progress"], payload["active_goal"] = in_progress, active_goal
            _write_progress_file(prog_path, payload)
        progress_budget.charge(progress_t0)

    def _append_step(
        step_index: int, action_kind: str, perc_obj: RoomPerception, from_node: int | None, to_node: int | None,
        success: bool, frames: int, detail: str, *, step_t0: float, energy_before: int, retry_attempt: int = 0,
        nav_meta: dict[str, Any] | None = None, dst_room_id: int | None = None, dst_room_name: str | None = None,
        dst_node: int | None = None, item_collected: str | None = None, observed_exit_node: int | None = None,
        recovery_attempts: int = 0, recovery_succeeded: bool = False,
        inv_snapshot: InventorySnapshot | None = None, intended_strat: str = "",
        attempted_controller: str | None = None,
    ) -> None:
        meta_copy = dict(nav_meta) if nav_meta else None
        wall_s = round(max(0.0, time.monotonic() - step_t0), 4)
        search_wall_s = round(min(wall_s, max(0.0, float(meta_copy.get("search_wall_s", 0.0)))) if meta_copy else 0.0, 4)
        if live_mode:
            search_wall_s = 0.0
        controller_wall_s = round(max(0.0, wall_s - search_wall_s), 4)
        simulated_frames = 0 if live_mode else int(meta_copy.get("simulated_frames", 0)) if meta_copy else 0
        state_restores = 0 if live_mode else int(meta_copy.get("state_restores", 0)) if meta_copy else 0
        total_rec_att = recovery_attempts + (int(meta_copy.get("recovery_attempts", 0)) if meta_copy else 0)
        total_rec_ok = bool(recovery_succeeded or (meta_copy.get("recovery_succeeded", False) if meta_copy else False))
        max_stall_ms = round(float(session.step_max_frame_stall_ms), 3)
        nav_tier = str(meta_copy["tier"]) if meta_copy and "tier" in meta_copy else None
        ctrl_name = attempted_controller or (
            str(meta_copy["attempted_controller"]) if meta_copy and "attempted_controller" in meta_copy else (nav_tier or action_kind)
        )
        strat_str = intended_strat or (
            ",".join(str(s) for s in meta_copy.get("strat_names", ())) if meta_copy else ""
        ) or action_kind
        energy_after = int(session.state.health)
        item_norm = str(item_collected or "").strip().lower().replace(" ", "")
        obs_energy_loss: int | None = None
        if (
            success
            and action_kind not in ("intra_refill", "boss", "farm", "escape_ship", "credits")
            and item_norm not in ("etank", "energytank")
        ):
            obs_energy_loss = max(0, int(energy_before) - energy_after)
        elif not success and detail == "elevator_dead" and int(energy_before) > 0:
            # Elevator death rolls back WRAM before logging; still record lethal energy drain.
            obs_energy_loss = int(energy_before)
        dropped_rt = int(env.step_dropped_realtime_frames) if isinstance(env, LiveGuardEnv) else 0
        m_before = int(inv_snapshot.missiles) if inv_snapshot is not None else None
        s_before = int(inv_snapshot.supers) if inv_snapshot is not None else None
        pb_before = int(inv_snapshot.power_bombs) if inv_snapshot is not None else None
        obs_pb_loss: int | None = None
        if (
            success
            and inv_snapshot is not None
            and "Bombs" not in inv_snapshot.items
            and pb_before is not None
            and pb_before > 0
            and action_kind not in ("intra_refill", "boss", "farm", "escape_ship", "credits")
            and item_norm not in ("powerbomb", "powerbombs", "power_bomb", "power_bombs")
        ):
            obs_pb_loss = max(0, pb_before - int(session.state.power_bombs))
        diag_dict: dict[str, Any] | None = None
        if not success:
            inv_dict = _inventory_summary(inv_snapshot) if inv_snapshot is not None else _inventory_summary(
                InventorySnapshot.from_state(session.state, flags=perc_obj.defeated_boss_flags)
            )
            diag_dict = build_failure_diagnostic(
                room_id=perc_obj.room_id, room_name=perc_obj.room_name,
                from_node=from_node, to_node=to_node, inventory=inv_dict,
                energy=int(energy_before), intended_strat=strat_str,
                attempted_controller=ctrl_name, detail=detail, action_kind=action_kind,
                search_wall_s=search_wall_s, recovery_attempted=total_rec_att > 0,
                recovery_succeeded=total_rec_ok,
                seed=Path(resolved_rom).stem,
                frame=int(session.frame),
                tape_boundary=len(tape.boundaries) if tape is not None else None,
            ).to_dict()
        execution_stats.record_step(
            perc_obj.room_id,
            from_node,
            to_node,
            success=success,
            search_wall_s=search_wall_s,
            controller_wall_s=controller_wall_s,
            unrecoverable=(not success) and (not total_rec_ok),
            energy_loss=obs_energy_loss,
            pb_loss=obs_pb_loss,
        )
        ledger.attempt(
            ok=success, wall_s=wall_s, kind=action_kind, room_id=perc_obj.room_id, room=perc_obj.room_name,
            from_node=from_node, to_node=to_node, detail=detail, tier=nav_tier, frames=int(frames),
            energy=int(energy_before), step=int(step_index), level=effort.level,
        )
        steps_log.append(StepRecord(
            step_index=step_index, action_kind=action_kind, room_id=perc_obj.room_id, room_name=perc_obj.room_name,
            from_node=from_node, to_node=to_node, success=success, frames=frames, detail=detail,
            dst_room_id=dst_room_id, dst_room_name=dst_room_name, dst_node=dst_node, item_collected=item_collected,
            nav_tier=nav_tier,
            reactive_stop=str(meta_copy["reactive_stop"]) if meta_copy and "reactive_stop" in meta_copy else None,
            observed_exit_node=observed_exit_node, wall_s=wall_s,
            energy_before=energy_before, energy_after=energy_after,
            retry_attempt=retry_attempt, nav_meta=meta_copy,
            controller_wall_s=controller_wall_s, search_wall_s=search_wall_s,
            simulated_frames=simulated_frames, state_restores=state_restores,
            recovery_attempts=total_rec_att, recovery_succeeded=total_rec_ok,
            max_frame_stall_ms=max_stall_ms, dropped_realtime_frames=dropped_rt,
            missiles_before=m_before, missiles_after=int(session.state.missiles),
            supers_before=s_before, supers_after=int(session.state.super_missiles),
            power_bombs_before=pb_before, power_bombs_after=int(session.state.power_bombs),
            failure_diagnostic=diag_dict,
        ))

    def _abort_on_deadline(pre_blob: bytes | None, pre_frame0: int, used_frames: int = 0) -> None:
        nonlocal total_frames, previous_room, tracked_node, stopped_reason
        if live_mode:
            committed = max(used_frames, max(0, session.frame - pre_frame0))
            total_frames += committed
            post_p = perceive_room(env, logic, previous_room=previous_room, previous_door_ptr=previous_door_ptr)
            previous_room, tracked_node = post_p.room_id, post_p.node_id
        elif pre_blob is not None:
            _restore_snapshot(session, pre_blob, pre_frame0)
        stopped_reason = "time_budget_reached"

    def _live_recover_after_failure(
        perc_obj: RoomPerception, from_n: int, to_n: int, *,
        frames: int, pre_frame0: int, charge_key: tuple[int, int] | None = None,
        farm_fail: bool = False,
    ) -> tuple[int, int, bool]:
        """Re-perceive Samus's real live room/node without rewinding and record edge failure."""
        nonlocal total_frames, previous_room, previous_door_ptr, tracked_node, samus_died
        actual_frames = max(frames, max(0, session.frame - pre_frame0))
        total_frames += actual_frames
        if farm_fail:
            # Farm misses go to their own ledger so they never ban the same-node door edge.
            world.observe_farm_failure(perc_obj.room_id, to_n)
        else:
            u, v = charge_key if charge_key is not None else (from_n, to_n)
            world.observe_execution_failure(perc_obj.room_id, u, v)
        post_st = session.sync_state()
        if (
            int(post_st.health) <= 0
            or bool(post_st.dead)
            or post_st.phase is ram.GameplayPhase.DEATH_OR_GAME_OVER
        ):
            samus_died = True
            return actual_frames, 1, False
        if int(post_st.door_transition) != 0:
            _ok_dt, dt_f = _wait_door_transition(session, perc_obj.room_id, max_frames=180, deadline=hard_deadline)
            actual_frames += dt_f
            total_frames += dt_f
        rec_perc = perceive_room(env, logic, previous_room=perc_obj.room_id, previous_door_ptr=previous_door_ptr)
        rec_node = rec_perc.node_id
        if rec_perc.room_id == perc_obj.room_id:
            # Stay anchored to a logically reachable node in the same room rather than
            # snapping across solid walls to an unrelated door by straight-line distance.
            rm_rec = logic.by_snes_room_id(rec_perc.room_id)
            cur_inv_rec = InventorySnapshot.from_state(session.state, flags=rec_perc.defeated_boss_flags)
            try:
                reach_nodes = set(
                    logic.reachable_in_room(
                        rec_perc.room_id, from_n, cur_inv_rec, door_locks=rec_perc.door_locks
                    ).reachable_nodes.keys()
                )
            except Exception:
                reach_nodes = set()
            reach_nodes.add(from_n)
            if rec_node not in reach_nodes:
                rec_node = from_n
            else:
                # Prefer from_n if Samus is still closer to from_n than to rec_node.
                sx_r, sy_r = rec_perc.samus_px
                pos_from = (
                    perc_obj.item_positions_px.get(from_n)
                    or rec_perc.door_positions_px.get(from_n)
                    or _fallback_target_px(rm_rec, from_n)
                )
                pos_rec = (
                    rec_perc.door_positions_px.get(rec_node)
                    or _fallback_target_px(rm_rec, rec_node)
                )
                if pos_from is not None and pos_rec is not None:
                    if math.hypot(sx_r - pos_from[0], sy_r - pos_from[1]) <= math.hypot(sx_r - pos_rec[0], sy_r - pos_rec[1]):
                        rec_node = from_n
        if rec_node is not None:
            world.observe_room(
                rec_perc.room_id, rec_node,
                door_locks=rec_perc.door_locks, visible_items=rec_perc.visible_items,
            )
        else:
            world.visited_rooms.add(rec_perc.room_id)
        previous_room = rec_perc.room_id
        previous_door_ptr = int(session.state.door_def_ptr)
        tracked_node = rec_node
        rec_ok = rec_node is not None and int(session.state.health) > 0 and not session.state.dead
        return actual_frames, 1, rec_ok

    def _record_item_collected_world(
        rid: int,
        rname: str,
        nid: int,
        it_name: str | None,
        frames_used: int,
        post_st: ram.SuperMetroidState,
        *,
        pre_inv: InventorySnapshot,
        defeated_flags: frozenset[str],
    ) -> None:
        world.observe_item_collected(rid, nid, it_name)
        if it_name:
            norm_it = str(it_name).strip().lower().replace("-", "_").replace(" ", "_")
            is_repeat_ammo = (
                (norm_it in ("missile", "missiles") and pre_inv.max_missiles > 0)
                or (norm_it in ("super", "supers", "super_missile", "super_missiles") and pre_inv.max_supers > 0)
                or (norm_it in ("power_bomb", "power_bombs", "powerbomb") and pre_inv.max_power_bombs > 0)
            )
            is_key_move = norm_it in (
                "space_jump", "spacejump", "hi_jump", "hijump",
                "morph", "morph_ball", "morphball", "bombs", "bomb",
                "speed_booster", "speedbooster", "gravity", "gravity_suit",
                "gravitysuit", "grapple", "grapple_beam", "grapplebeam",
            )
            if is_key_move:
                # A genuine movement upgrade can unblock earlier backtrack-banned hubs
                # (always preserve explicit CLI --ban-edge entries). Do NOT clear
                # persistent_dead_edges: it is keyed by exact item set so genuinely
                # new inventories start fresh while re-collecting the same item after
                # a backtrack remembers its proven dead ends (Seed 6 0xB6EE -> Morph).
                world.banned_edges.intersection_update(initial_banned_edges)
            world.reset_failures_on_inventory_gain(
                [it_name],
                forgive_farms=not is_repeat_ammo,
            )
        else:
            world.reset_failures_on_inventory_gain()
        post_inv_items = frozenset(
            InventorySnapshot.from_state(post_st, flags=defeated_flags).items
        )
        for r_d, u_d, v_d in persistent_dead_edges.get(post_inv_items, ()):
            world.failed_attempts[(r_d, u_d, v_d)] = max(
                world.failed_attempts.get((r_d, u_d, v_d), 0), max_retries
            )
        for r_f, n_f in persistent_dead_farms.get(post_inv_items, ()):
            world.failed_farms[(r_f, n_f)] = max(
                world.failed_farms.get((r_f, n_f), 0), max_retries
            )
        items_collected_log.append({
            "room_id": rid, "room_hex": f"0x{rid:04X}",
            "room_name": rname, "node_id": nid,
            "item": it_name, "frames": frames_used,
        })

    def _run_boss_step(
        step_idx: int, perc_obj: RoomPerception, cur_node: int, cur_inv: InventorySnapshot,
        step_t0: float, energy_before: int,
    ) -> bool:
        nonlocal total_frames, previous_room, previous_door_ptr, tracked_node
        rid = perc_obj.room_id
        meta = combat_adapter.BOSS_ROOM_MAP[rid]
        b_pre = None if live_mode else env.em.get_state()
        b_frame0 = session.frame
        prev_ptr = int(session.state.door_def_ptr)
        retry_n = world.failed_attempts.get((rid, cur_node, cur_node), 0)
        boss_item_baselines: list[tuple[int, str | None, dict[str, Any]]] = []
        if perc_obj.visible_items:
            st_b0 = session.sync_state()
            for p_nid, p_name in sorted(perc_obj.visible_items.items()):
                if (rid, p_nid) in world.collected_items:
                    continue
                boss_item_baselines.append(
                    (
                        p_nid,
                        p_name,
                        _capture_step_item_baseline(
                            env,
                            st_b0,
                            room_id=rid,
                            slot=perc_obj.item_plm_slots.get(p_nid),
                            item_arg=perc_obj.item_plm_args.get(p_nid),
                            item_name=p_name,
                        ),
                    )
                )
        boss_meta: dict[str, Any] = {"attempted_controller": "live_boss" if live_mode else "boss_adaptive"}
        _emit_progress(
            perc_obj, cur_node, cur_inv, in_progress=True,
            active_goal={"step_index": step_idx, "action_kind": "boss", "room_id": rid,
                         "room_name": perc_obj.room_name, "from_node": cur_node, "to_node": cur_node},
        )
        last_in_room_px: list[int] | None = None
        orig_step = session.step

        def _tracked_step(action: np.ndarray, reason: str = "") -> ram.SuperMetroidState:
            nonlocal last_in_room_px
            st = orig_step(action, reason)
            if int(st.room_id) == rid and int(st.game_state) == ram.GS_ORDINARY:
                last_in_room_px = [int(st.samus_x), int(st.samus_y)]
            return st

        try:
            session.step = _tracked_step
            try:
                if live_mode:
                    play_live = getattr(combat_adapter, "play_boss_live", None)
                    if callable(play_live):
                        try:
                            play_live(session, rid, rom_path=resolved_rom, preset=active_preset)
                        except TypeError:
                            play_live(session, rid, rom_path=resolved_rom)
                    elif rid == combat_adapter.ROOM_MOTHER_BRAIN:
                        combat_adapter.play_mother_brain_maprando(session, max_frames=24_000)
                    else:
                        rd = _call_boss_readiness(rid, session.state, preset=active_preset, entry_node=current_node)
                        if rd.strategy in (
                            "bomb_torizo_clean",
                            "spore_spawn_clean",
                            "draygon_grapple",
                            "crocomire_push",
                        ):
                            try:
                                combat_adapter.play_boss_adaptive(session, rid, rom_path=resolved_rom, preset=active_preset)
                            except TypeError:
                                combat_adapter.play_boss_adaptive(session, rid, rom_path=resolved_rom)
                        else:
                            combat_adapter.play_generic_boss_fight(session, rid, rom_path=resolved_rom)
                else:
                    try:
                        combat_adapter.play_boss_adaptive(session, rid, rom_path=resolved_rom, preset=active_preset)
                    except TypeError:
                        combat_adapter.play_boss_adaptive(session, rid, rom_path=resolved_rom)
            finally:
                session.step = orig_step
            used = max(0, session.frame - b_frame0)
            if combat_adapter.is_boss_defeated(env, rid):
                total_frames += used
                bosses_defeated_log.append(meta.boss_id)
                if rid in (combat_adapter.ROOM_PHANTOON, combat_adapter.ROOM_MOTHER_BRAIN):
                    world.reset_failures_on_inventory_gain()
                else:
                    world.retry_failed_edges(room_id=rid)
                post_state = session.sync_state()
                boss_item_picked: str | None = None
                if boss_item_baselines:
                    post_boss_flags = frozenset(perc_obj.defeated_boss_flags) | {meta.flag_name}
                    for p_nid, p_name, p_base in boss_item_baselines:
                        if (rid, p_nid) in world.collected_items:
                            continue
                        if _verify_passive_item_collected(env, post_state, p_base):
                            _record_item_collected_world(
                                rid, perc_obj.room_name, p_nid, p_name, used, post_state,
                                pre_inv=cur_inv, defeated_flags=post_boss_flags,
                            )
                            if boss_item_picked is None:
                                boss_item_picked = p_name
                if int(post_state.room_id) != rid:
                    # Boss controllers (Mother Brain, Botwoon, Draygon, Ridley) may exit through a door.
                    fallback_exit = 1 if rid == combat_adapter.ROOM_MOTHER_BRAIN else cur_node
                    observed_exit, _ = _resolve_observed_exit_node(perc_obj, fallback_exit, last_in_room_px)
                    arrival = perceive_room(env, logic, previous_room=rid, previous_door_ptr=prev_ptr)
                    dst_room, dst_node = arrival.room_id, arrival.node_id
                    if dst_node is not None:
                        world.observe_room(
                            dst_room, dst_node,
                            door_locks=arrival.door_locks, visible_items=arrival.visible_items,
                        )
                        if observed_exit is not None:
                            bidir = (
                                False
                                if rid == combat_adapter.ROOM_MOTHER_BRAIN
                                else _is_transition_bidirectional(
                                    logic.by_snes_room_id(rid), observed_exit,
                                    logic.by_snes_room_id(dst_room), dst_node, arrival.door_locks,
                                )
                            )
                            world.observe_transition(rid, observed_exit, dst_room, dst_node, bidirectional=bidir)
                    else:
                        world.visited_rooms.add(dst_room)
                    _append_step(
                        step_idx, "boss", perc_obj, cur_node, cur_node, True, used, f"defeated_{meta.boss_id}",
                        step_t0=step_t0, energy_before=energy_before, retry_attempt=retry_n,
                        nav_meta=boss_meta, dst_room_id=dst_room, dst_room_name=arrival.room_name,
                        dst_node=dst_node, item_collected=boss_item_picked,
                        observed_exit_node=observed_exit, inv_snapshot=cur_inv,
                    )
                    previous_room, previous_door_ptr, tracked_node = rid, int(post_state.door_def_ptr), dst_node
                else:
                    # Fighting Golden Torizo (0xB283) from top-left door n1 drops Samus
                    # down a one-way crumble pit onto the bottom arena floor (n2 side; #153).
                    post_boss_node = (
                        2
                        if (rid == combat_adapter.ROOM_GOLDEN_TORIZO and cur_node == 1)
                        else cur_node
                    )
                    _append_step(step_idx, "boss", perc_obj, cur_node, post_boss_node, True, used, f"defeated_{meta.boss_id}",
                                 step_t0=step_t0, energy_before=energy_before, retry_attempt=retry_n,
                                 nav_meta=boss_meta, item_collected=boss_item_picked, inv_snapshot=cur_inv)
                    previous_room, tracked_node = rid, post_boss_node
                return True
            if live_mode:
                used_l, rec_att, rec_ok = _live_recover_after_failure(
                    perc_obj, cur_node, cur_node, frames=used, pre_frame0=b_frame0,
                )
                _append_step(step_idx, "boss", perc_obj, cur_node, cur_node, False, used_l,
                             f"boss_not_defeated_{meta.boss_id}", step_t0=step_t0, energy_before=energy_before,
                             retry_attempt=retry_n, nav_meta=boss_meta, recovery_attempts=rec_att,
                             recovery_succeeded=rec_ok, inv_snapshot=cur_inv)
                return False
            if b_pre is not None:
                _restore_snapshot(session, b_pre, b_frame0, nav_meta=boss_meta)
            world.observe_execution_failure(rid, cur_node, cur_node)
            _append_step(step_idx, "boss", perc_obj, cur_node, cur_node, False, used, f"boss_not_defeated_{meta.boss_id}",
                         step_t0=step_t0, energy_before=energy_before, retry_attempt=retry_n,
                         nav_meta=boss_meta, inv_snapshot=cur_inv)
        except LiveRestoreViolation as exc:
            session.sync_state()
            used_err = max(0, session.frame - b_frame0)
            boss_meta["live_restore_blocked"] = True
            used_l, rec_att, rec_ok = _live_recover_after_failure(
                perc_obj, cur_node, cur_node, frames=used_err, pre_frame0=b_frame0,
            )
            _append_step(step_idx, "boss", perc_obj, cur_node, cur_node, False, used_l,
                         f"boss_live_restore_blocked:{meta.boss_id}:{type(exc).__name__}",
                         step_t0=step_t0, energy_before=energy_before, retry_attempt=retry_n,
                         nav_meta=boss_meta, recovery_attempts=rec_att, recovery_succeeded=rec_ok,
                         inv_snapshot=cur_inv)
            return False
        except Exception as exc:
            used_err = max(0, session.frame - b_frame0)
            if live_mode:
                used_l, rec_att, rec_ok = _live_recover_after_failure(
                    perc_obj, cur_node, cur_node, frames=used_err, pre_frame0=b_frame0,
                )
                _append_step(step_idx, "boss", perc_obj, cur_node, cur_node, False, used_l,
                             f"boss_error:{type(exc).__name__}", step_t0=step_t0, energy_before=energy_before,
                             retry_attempt=retry_n, nav_meta=boss_meta, recovery_attempts=rec_att,
                             recovery_succeeded=rec_ok, inv_snapshot=cur_inv)
                return False
            if b_pre is not None:
                _restore_snapshot(session, b_pre, b_frame0, nav_meta=boss_meta)
            world.observe_execution_failure(rid, cur_node, cur_node)
            _append_step(step_idx, "boss", perc_obj, cur_node, cur_node, False, 0, f"boss_error:{type(exc).__name__}",
                         step_t0=step_t0, energy_before=energy_before, retry_attempt=retry_n,
                         nav_meta=boss_meta, inv_snapshot=cur_inv)
        previous_room, tracked_node = rid, cur_node
        return False

    def _choose_plan(
        w: BlindWorldGraph,
        r_id: int,
        n_id: int,
        inv_obj: InventorySnapshot,
        *,
        boss_ready_set: frozenset[int] | set[int],
        need_ammo_flag: bool,
        escape_flag: bool,
        entry_runway_tiles: float = 0.0,
    ) -> ExplorationPlan | None:
        ammo_below = (
            (inv_obj.max_missiles > 0 and inv_obj.missiles < inv_obj.max_missiles)
            or (inv_obj.max_supers > 0 and inv_obj.supers < inv_obj.max_supers)
            or (inv_obj.max_power_bombs > 0 and inv_obj.power_bombs < inv_obj.max_power_bombs)
        )

        def _query(*, req_safe: bool, req_ammo: bool) -> ExplorationPlan | None:
            if guide is not None:
                return guide.choose_next_goal(
                    w, r_id, n_id, inv_obj,
                    boss_ready_rooms=boss_ready_set, require_safe_return=req_safe, max_retries=max_retries,
                    low_energy_threshold=low_energy_threshold, need_ammo_refill=req_ammo,
                    escape_active=escape_flag, execution_stats=execution_stats,
                    entry_runway_tiles=entry_runway_tiles,
                )
            return w.choose_next_goal(
                r_id, n_id, inv_obj,
                boss_ready_rooms=boss_ready_set, require_safe_return=req_safe, max_retries=max_retries,
                low_energy_threshold=low_energy_threshold, need_ammo_refill=req_ammo,
                escape_active=escape_flag, execution_stats=execution_stats,
            )

        # Prefer safe-return goals (including safe ammo refills/farms) BEFORE ever
        # falling back to an unsafe (can_return=False) goal.
        p = _query(req_safe=True, req_ammo=need_ammo_flag)
        if p is None and not escape_flag and not need_ammo_flag and ammo_below:
            p = _query(req_safe=True, req_ammo=True)
        if p is None:
            p = _query(req_safe=False, req_ammo=need_ammo_flag)
        if p is None and not escape_flag and not need_ammo_flag and ammo_below:
            p = _query(req_safe=False, req_ammo=True)
        return p

    def _has_other_open_branch() -> bool:
        """Return True when an earlier rewind checkpoint or another frontier goal is open."""
        if not effective_auto_backtrack:
            return False
        for ck in rewind_checkpoints:
            key = (ck.step_count, ck.frame, ck.room_id, ck.node_id)
            if key not in exhausted_checkpoints and ck.env_state_z is not None:
                return True
        if len(world.visited_rooms) >= 2:
            return True
        return False

    def _record_rewind_checkpoint(
        perc_obj: RoomPerception,
        cur_node: int,
        inv_obj: InventorySnapshot,
        *,
        escape_flag: bool,
        boss_ready_set: frozenset[int] | set[int],
        need_ammo_flag: bool,
        chosen_edge: tuple[int, int, int] | None,
        chosen_kind: str,
        prev_step_failed: bool,
        chosen_cross_door: tuple[int, int] | None = None,
        chosen_goal: tuple[str, int, int] | None = None,
    ) -> None:
        if not effective_auto_backtrack:
            return
        b_idx = (len(tape.boundaries) - 1) if (tape is not None and tape.boundaries) else None
        if (
            rewind_checkpoints
            and prev_step_failed
            and rewind_checkpoints[-1].frame == session.frame
            and rewind_checkpoints[-1].room_id == perc_obj.room_id
            and rewind_checkpoints[-1].node_id == cur_node
        ):
            # Previous attempt rolled back to the exact same boundary; keep the clean pre-failure
            # checkpoint and remember the newly tried edge if needed.
            if chosen_edge is not None and rewind_checkpoints[-1].chosen_edge is None:
                rewind_checkpoints[-1].chosen_edge = chosen_edge
            if chosen_cross_door is not None and rewind_checkpoints[-1].chosen_cross_door is None:
                rewind_checkpoints[-1].chosen_cross_door = chosen_cross_door
            if chosen_goal is not None and rewind_checkpoints[-1].chosen_goal is None:
                rewind_checkpoints[-1].chosen_goal = chosen_goal
            return
        rewind_checkpoints.append(
            _RewindCheckpoint(
                step_count=len(steps_log),
                frame=int(session.frame),
                total_frames=int(total_frames),
                boundary_index=b_idx,
                room_id=int(perc_obj.room_id),
                room_name=str(perc_obj.room_name),
                node_id=int(cur_node),
                energy=int(session.state.health),
                max_energy=int(session.state.max_health),
                inv=inv_obj,
                escape_active=bool(escape_flag),
                boss_ready=frozenset(boss_ready_set),
                need_ammo=bool(need_ammo_flag),
                location=(previous_room, previous_door_ptr, tracked_node),
                world_dict=world.to_dict(),
                items_log=deepcopy(items_collected_log),
                bosses_log=list(bosses_defeated_log),
                chosen_edge=chosen_edge,
                chosen_kind=str(chosen_kind),
                env_state_z=zlib.compress(env.em.get_state(), 1),
                chosen_cross_door=chosen_cross_door,
                chosen_goal=chosen_goal,
                escape_timer_s=_read_escape_timer_seconds(env, session.state) if escape_flag else 0.0,
                entry_runway_tiles=(
                    entered_runway_state[2]
                    if (
                        entered_runway_state is not None
                        and entered_runway_state[0] == int(perc_obj.room_id)
                        and entered_runway_state[1] == int(cur_node)
                    )
                    else 0.0
                ),
                effort_level=effort.level,
            )
        )

    def _try_auto_backtrack(
        reason: str,
        *,
        cur_room_id: int,
        cur_energy: int,
        cur_node: int | None = None,
        extra_bans: Sequence[tuple[int, int, int]] = (),
        extra_farm_bans: Sequence[tuple[int, int]] = (),
        cur_inv: InventorySnapshot | None = None,
    ) -> bool:
        """Rewind to the most recent prior checkpoint that has an untried alternative branch."""
        nonlocal world, previous_room, previous_door_ptr, tracked_node, total_frames
        nonlocal steps_log, items_collected_log, bosses_defeated_log, saved_steps
        nonlocal samus_died, no_progress_room, no_progress_streak, consecutive_failures
        nonlocal last_executed_plan, last_progress_sig, backtrack_count, entered_runway_state
        if (
            not effective_auto_backtrack
            or backtrack_count >= max_backtracks * (effort.level + 1)
            or skills._deadline_exceeded(hard_deadline)
            or not rewind_checkpoints
        ):
            return False

        extra_ban_set = {(int(r), int(u), int(v)) for (r, u, v) in extra_bans}
        extra_farm_set = {(int(r), int(n)) for (r, n) in extra_farm_bans}
        cur_items_key = frozenset(cur_inv.items) if cur_inv is not None else None
        cur_max_e = int(cur_inv.max_energy) if cur_inv is not None else int(session.state.max_health)
        eff_crit_bt = min(int(critical_energy_floor), max(1, cur_max_e // 3))
        depleted_pb = (
            cur_inv is not None
            and cur_inv.max_power_bombs > 0
            and cur_inv.power_bombs == 0
            and "Bombs" not in cur_inv.items
        )
        cur_rm_bt = logic.by_snes_room_id(int(cur_room_id))
        cur_room_heated_no_varia = bool(
            cur_rm_bt is not None
            and getattr(cur_rm_bt, "heated", False)
            and cur_inv is not None
            and "Varia" not in cur_inv.items
        )
        prior_hits_in_room = room_backtrack_hits.get(int(cur_room_id), 0)
        prefer_leave_room = prior_hits_in_room >= 2 or (
            cur_room_heated_no_varia and reason in ("critical_energy", "no_reachable_goals")
        )
        low_hp_escape = (
            reason in ("critical_energy", "resource_trap")
            or ((cur_energy <= eff_crit_bt or depleted_pb) and reason in ("repeated_failures", "no_reachable_goals"))
        )
        # Pass tuples: (require_leave_room, require_healthier, require_non_critical, require_safe_alt).
        # First prefer escaping repeated/heated trap rooms and landing on healthier/safe checkpoints.
        if reason in ("critical_energy", "resource_trap"):
            base_passes: list[tuple[bool, bool, bool]] = [(True, True, True), (True, False, False)]
        elif low_hp_escape:
            base_passes = [(True, True, True), (False, True, True), (False, False, True), (False, False, False)]
        else:
            base_passes = [(False, True, True), (False, False, True), (False, False, False)]
        passes: list[tuple[bool, bool, bool, bool]] = []
        if prefer_leave_room:
            passes.extend((True, rh, rnc, rsa) for (rh, rnc, rsa) in base_passes)
        passes.extend((False, rh, rnc, rsa) for (rh, rnc, rsa) in base_passes)

        cur_escape_now = _is_escape_active(
            env,
            session.state,
            getattr(cur_inv, "flags", frozenset()) if cur_inv is not None else frozenset(),
        )
        cur_escape_timer = _read_escape_timer_seconds(env, session.state) if cur_escape_now else 0.0
        hp_step_margin = 40 if (cur_room_heated_no_varia and reason == "critical_energy") else 15
        for require_leave_room, require_healthier, require_non_critical, require_safe_alt in passes:
            for idx in range(len(rewind_checkpoints) - 1, -1, -1):
                ckpt = rewind_checkpoints[idx]
                # Never rewind across Mother Brain victory back into pre-escape!
                if cur_escape_now and not ckpt.escape_active:
                    continue
                if cur_escape_now and ckpt.escape_timer_s > 0.0 and cur_escape_timer > 0.0 and ckpt.escape_timer_s < cur_escape_timer:
                    continue
                ckpt_key = (ckpt.step_count, ckpt.frame, ckpt.room_id, ckpt.node_id)
                if ckpt_key in exhausted_checkpoints or ckpt.env_state_z is None:
                    continue
                if tape is not None and (ckpt.boundary_index is None or ckpt.boundary_index >= len(tape.boundaries)):
                    continue
                if require_leave_room and ckpt.room_id == int(cur_room_id):
                    continue
                # Never rewind to a refill-station decision checkpoint (e.g. Landing Site n4->n5 Ship)
                # and ban the Ship/refill edge because of a downstream dead-end in another room!
                ckpt_is_refill = ckpt.chosen_kind in ("intra_refill", "utility") or (
                    ckpt.chosen_edge is not None
                    and _is_refill_edge_target(logic, ckpt.chosen_edge[0], ckpt.chosen_edge[2])
                )
                if ckpt_is_refill and (ckpt.room_id != int(cur_room_id) or reason != "repeated_failures"):
                    continue
                if require_non_critical and ckpt.energy <= eff_crit_bt:
                    continue
                if require_healthier:
                    hp_healthier = ckpt.energy > max(eff_crit_bt, cur_energy + hp_step_margin)
                    pb_healthier = depleted_pb and (
                        ckpt.inv.power_bombs > 0 or "Bombs" in ckpt.inv.items
                    )
                    if reason == "resource_trap" or (depleted_pb and cur_energy > eff_crit_bt):
                        if not (pb_healthier or hp_healthier):
                            continue
                    elif not hp_healthier:
                        continue
                eff_cur_node = tracked_node if cur_node is None else cur_node
                same_state = (
                    ckpt.frame == session.frame
                    and ckpt.room_id == cur_room_id
                    and ckpt.node_id == eff_cur_node
                )
                if same_state and reason == "no_reachable_goals":
                    # Already standing at this exact state; rewinding here cannot undo any branch.
                    continue

                ckpt_items_key = frozenset(ckpt.inv.items)
                escaping_low_hp_to_healthier = (
                    (cur_energy <= eff_crit_bt and ckpt.energy > max(eff_crit_bt, cur_energy + 15))
                    or (depleted_pb and (ckpt.inv.power_bombs > 0 or "Bombs" in ckpt.inv.items))
                )
                cand_bans: set[tuple[int, int, int]] = set(branch_bans.get(ckpt_key, ()))
                if ckpt.chosen_edge is not None and not ckpt_is_refill:
                    cand_bans.add(ckpt.chosen_edge)
                # When a downstream room stranded Samus (no_reachable_goals), ban the
                # actual dead-end goal/entry door crossing too so hubs never pinball via
                # Save Rooms back into the exact same trap (Seed 1 Spore Spawn, Seed 3 0xA4B1).
                branch_downstream_bans: set[tuple[int, int, int]] = set()
                if not escaping_low_hp_to_healthier:
                    cand_bans.update(
                        e for e in extra_ban_set
                        if not _is_refill_edge_target(logic, e[0], e[2])
                    )
                    if reason == "no_reachable_goals":
                        branch_steps = steps_log[ckpt.step_count:]
                        if ckpt.room_id != cur_room_id and ckpt.chosen_cross_door is not None:
                            cd_r, cd_d = ckpt.chosen_cross_door
                            branch_downstream_bans.add((int(cd_r), int(cd_d), int(cd_d)))
                        if last_executed_plan is not None and last_executed_plan.target_room == cur_room_id:
                            branch_downstream_bans.add(
                                (int(cur_room_id), int(last_executed_plan.target_node), int(last_executed_plan.target_node))
                            )
                        if ckpt.chosen_goal is not None and ckpt.chosen_goal[1] == cur_room_id:
                            branch_downstream_bans.add(
                                (int(cur_room_id), int(ckpt.chosen_goal[2]), int(ckpt.chosen_goal[2]))
                            )
                        for bs in reversed(branch_steps):
                            if not bs.success:
                                continue
                            if (
                                bs.room_id == cur_room_id
                                and bs.action_kind in ("intra_item", "boss", "break_tube")
                                and bs.to_node is not None
                            ):
                                branch_downstream_bans.add((int(bs.room_id), int(bs.to_node), int(bs.to_node)))
                                if bs.from_node is not None:
                                    branch_downstream_bans.add((int(bs.room_id), int(bs.from_node), int(bs.to_node)))
                                break
                        for bs in reversed(branch_steps):
                            if (
                                bs.success
                                and bs.dst_room_id == cur_room_id
                                and bs.room_id != cur_room_id
                                and bs.to_node is not None
                            ):
                                exit_d = int(bs.observed_exit_node if bs.observed_exit_node is not None else bs.to_node)
                                branch_downstream_bans.add((int(bs.room_id), exit_d, exit_d))
                                if bs.dst_node is not None:
                                    branch_downstream_bans.add((int(cur_room_id), int(bs.dst_node), int(bs.dst_node)))
                                break
                        # Never let downstream dead-end bans poison Ship/refill station edges,
                        # nor Landing Site transit doors when stranding immediately followed a refill.
                        prev_was_ship_refill = (
                            bool(steps_log)
                            and steps_log[-1].room_id == ROOM_LANDING_SITE
                            and steps_log[-1].action_kind in ("intra_refill", "utility")
                        )
                        branch_downstream_bans = {
                            e for e in branch_downstream_bans
                            if not _is_refill_edge_target(logic, e[0], e[2])
                            and not (prev_was_ship_refill and e[0] == ROOM_LANDING_SITE)
                        }
                        cand_bans.update(branch_downstream_bans)
                persisted_here = persistent_dead_edges.get(ckpt_items_key, ())
                cand_farm_bans: set[tuple[int, int]] = set(persistent_dead_farms.get(ckpt_items_key, ()))
                if ckpt.chosen_kind == "farm" and ckpt.chosen_edge is not None:
                    cand_farm_bans.add((int(ckpt.chosen_edge[0]), int(ckpt.chosen_edge[2])))
                if not escaping_low_hp_to_healthier:
                    cand_farm_bans.update(extra_farm_set)
                if not cand_bans and not cand_farm_bans:
                    exhausted_checkpoints.add(ckpt_key)
                    continue

                cand_world = BlindWorldGraph.from_dict(ckpt.world_dict, logic)
                if ckpt.effort_level < effort.level:
                    # Its closed edges were closed at a smaller search budget.
                    cand_world.failed_attempts.clear()
                    cand_world.failed_farms.clear()
                    cand_world.banned_edges.clear()
                cand_world.execution_stats = execution_stats
                if guide is not None:
                    guide.seed_world(cand_world)
                if same_state:
                    for fkey, fcnt in world.failed_attempts.items():
                        if fkey[0] == ckpt.room_id:
                            cand_world.failed_attempts[fkey] = max(cand_world.failed_attempts.get(fkey, 0), fcnt)
                ban_floor = max(int(max_retries), 99)
                for r_b, u_b, v_b in initial_banned_edges:
                    cand_world.ban_edge(r_b, u_b, v_b, max_retries=ban_floor)
                # Downstream dead-end edges use failed_attempts (not permanent banned_edges)
                # so they route around known dead ends with the current inventory, yet clear
                # cleanly once Samus collects a new movement/boss upgrade.
                for r_b, u_b, v_b in persisted_here:
                    ek = (r_b, u_b, v_b)
                    cand_world.failed_attempts[ek] = max(cand_world.failed_attempts.get(ek, 0), ban_floor)
                for r_b, u_b, v_b in cand_bans:
                    # Never permanently ban a boss room or an incoming door into a boss room
                    # (e.g. Pre-Map Flyway -> Mother Brain 0xDD58, Seed 17 #119): soft
                    # failed_attempts routes around it with current stock and clears cleanly
                    # on combat upgrades or --resume!
                    if (
                        r_b == ckpt.room_id
                        and (r_b, u_b, v_b) not in branch_downstream_bans
                        and not _is_boss_room_or_entry_edge(cand_world, r_b, v_b)
                    ):
                        cand_world.ban_edge(r_b, u_b, v_b, max_retries=ban_floor)
                    else:
                        ek = (r_b, u_b, v_b)
                        cand_world.failed_attempts[ek] = max(cand_world.failed_attempts.get(ek, 0), ban_floor)
                for r_f, n_f in cand_farm_bans:
                    cand_world.failed_farms[(r_f, n_f)] = max(
                        cand_world.failed_farms.get((r_f, n_f), 0), ban_floor
                    )

                alt_plan = _choose_plan(
                    cand_world,
                    ckpt.room_id,
                    ckpt.node_id,
                    ckpt.inv,
                    boss_ready_set=ckpt.boss_ready,
                    need_ammo_flag=ckpt.need_ammo,
                    escape_flag=ckpt.escape_active,
                    entry_runway_tiles=ckpt.entry_runway_tiles,
                )
                alt_edge = _plan_primary_edge(alt_plan, ckpt.room_id) if alt_plan is not None else None
                alt_goal = (
                    (alt_plan.goal_kind, int(alt_plan.target_room), int(alt_plan.target_node))
                    if alt_plan is not None
                    else None
                )
                dead_end_goal = (
                    (last_executed_plan.goal_kind, int(last_executed_plan.target_room), int(last_executed_plan.target_node))
                    if (
                        reason == "no_reachable_goals"
                        and last_executed_plan is not None
                        and last_executed_plan.target_room == cur_room_id
                    )
                    else None
                )
                if (
                    alt_plan is None
                    or alt_edge is None
                    or alt_edge in cand_bans
                    or (
                        dead_end_goal is not None
                        and alt_goal == dead_end_goal
                    )
                    or (
                        reason in ("no_reachable_goals", "repeated_failures")
                        and ckpt.chosen_goal is not None
                        and alt_goal == ckpt.chosen_goal
                        and (reason == "no_reachable_goals" or ckpt.room_id == cur_room_id)
                    )
                ):
                    if not require_leave_room and not require_healthier and not require_safe_alt:
                        exhausted_checkpoints.add(ckpt_key)
                    continue
                if (
                    require_safe_alt
                    and not alt_plan.can_return
                    and alt_plan.goal_kind not in ("escape", "boss")
                    and not _is_recovery_plan(alt_plan)
                ):
                    continue
                if reason == "critical_energy" and ckpt.energy <= cur_energy + 10 and not _is_recovery_plan(alt_plan):
                    continue
                prev_step_recovery = bool(steps_log) and steps_log[-1].action_kind in ("intra_refill", "farm", "utility")
                cur_full_resources = (
                    cur_inv is not None
                    and cur_inv.energy >= cur_inv.max_energy - 10
                    and cur_inv.missiles >= cur_inv.max_missiles
                    and cur_inv.supers >= cur_inv.max_supers
                    and cur_inv.power_bombs >= cur_inv.max_power_bombs
                )
                if (
                    reason == "no_reachable_goals"
                    and _is_recovery_plan(alt_plan)
                    and (prev_step_recovery or cur_full_resources)
                    and not cur_room_heated_no_varia
                ):
                    exhausted_checkpoints.add(ckpt_key)
                    continue

                # Commit rewind: restore emulator, tape, session, world, and planner ledgers atomically.
                from_step_n = len(steps_log)
                env.em.set_state(zlib.decompress(ckpt.env_state_z))
                if tape is not None:
                    assert ckpt.boundary_index is not None
                    with _io_suspend():
                        tape.truncate_to_boundary(ckpt.boundary_index)
                    expected_hash = tape.boundaries[-1]["ram_sha256"]
                    if ram_digest(env) != expected_hash:
                        raise RuntimeError(
                            f"Backtrack RAM mismatch at boundary {ckpt.boundary_index} (frame {ckpt.frame})"
                        )
                    session.frame = len(tape.frames)
                    saved_steps = ckpt.step_count
                else:
                    session.frame = ckpt.frame
                    if isinstance(session.frames, list) and len(session.frames) > ckpt.frame:
                        del session.frames[ckpt.frame:]
                session.sync_state()

                world = cand_world
                previous_room, previous_door_ptr, tracked_node = ckpt.location
                entered_runway_state = (
                    (int(ckpt.room_id), int(ckpt.node_id), float(ckpt.entry_runway_tiles))
                    if ckpt.entry_runway_tiles > 0.0
                    else None
                )
                total_frames = ckpt.total_frames
                steps_log = steps_log[: ckpt.step_count]
                items_collected_log = deepcopy(ckpt.items_log)
                bosses_defeated_log = list(ckpt.bosses_log)
                samus_died = False
                no_progress_room = None
                no_progress_streak = 0
                consecutive_failures = 0
                last_executed_plan = None
                farm_attempts.clear()
                farm_hop_attempts.clear()
                failed_farm_sigs.clear()
                visit_counts_since_progress.clear()
                last_progress_sig = (
                    len(world.collected_items),
                    len(bosses_defeated_log),
                    len(world.door_links),
                    len(world.opened_doors),
                    len(world.visited_rooms),
                )
                if bg_planner is not None and hasattr(bg_planner, "_ready_plans"):
                    bg_planner._ready_plans.clear()

                branch_bans[ckpt_key] = set(cand_bans)
                # Persist downstream dead-ends for ckpt_items_key even when an item was
                # collected inside a one-way trap right before stranding (Seed 3 0xA4B1).
                if not escaping_low_hp_to_healthier:
                    all_downstream = extra_ban_set | branch_downstream_bans
                    if all_downstream:
                        downstream_dead = {
                            e for e in all_downstream
                            if not (
                                e[0] == ckpt.room_id
                                and e[1] == e[2]
                                and e not in branch_downstream_bans
                            )
                        }
                        if downstream_dead:
                            persistent_dead_edges.setdefault(ckpt_items_key, set()).update(downstream_dead)
                            if cur_items_key is not None and cur_items_key != ckpt_items_key:
                                persistent_dead_edges.setdefault(cur_items_key, set()).update(downstream_dead)
                    if cand_farm_bans and (cur_items_key is None or cur_items_key == ckpt_items_key):
                        persistent_dead_farms.setdefault(ckpt_items_key, set()).update(cand_farm_bans)
                del rewind_checkpoints[idx:]
                room_backtrack_hits[int(cur_room_id)] = room_backtrack_hits.get(int(cur_room_id), 0) + 1
                backtrack_count += 1
                ev = {
                    "backtrack_index": backtrack_count,
                    "reason": reason,
                    "from_step": from_step_n,
                    "to_step": ckpt.step_count,
                    "from_room": f"0x{cur_room_id:04X}",
                    "to_room": f"0x{ckpt.room_id:04X}",
                    "to_room_name": ckpt.room_name,
                    "to_node": ckpt.node_id,
                    "banned_edges": [[r, u, v] for (r, u, v) in sorted(cand_bans)],
                    "next_edge": list(alt_edge),
                    "next_goal": alt_plan.reason,
                    "energy_before": int(cur_energy),
                    "energy_restored": int(ckpt.energy),
                }
                backtrack_events.append(ev)
                ledger.backtrack(ev)
                if log:
                    log(
                        f"[backtrack #{backtrack_count}/{max_backtracks * (effort.level + 1)}] reason={reason} "
                        f"step {from_step_n} -> {ckpt.step_count} "
                        f"(0x{ckpt.room_id:04X} {ckpt.room_name} n{ckpt.node_id}, E:{cur_energy}->{ckpt.energy}) "
                        f"ban={sorted(cand_bans)} -> next={alt_plan.reason}"
                    )
                return True
        return False

    def _deepen(choose: Callable[[], ExplorationPlan | None], *, inv_key: frozenset[str]) -> bool:
        """Reopen the edges whose search was cut short, before giving up this branch."""
        if live_mode or not effort.unsettled or skills._deadline_exceeded(hard_deadline):
            return False
        removed = effort.reopen(
            world.failed_attempts, keep=set(initial_banned_edges) | persistent_dead_edges.get(inv_key, set()),
        )
        lifted = {k for k in removed if k in world.banned_edges}
        world.banned_edges -= lifted
        reopened = choose() if removed else None
        if reopened is None:
            world.failed_attempts.update(removed)
            world.banned_edges |= lifted
            return False
        effort.unsettled.clear()  # a search that times out again puts its edge back
        if bg_planner is not None:
            bg_planner._ready_plans.clear()
        if log:
            log(f"[deepen] {len(removed)} edges reopened -> {reopened.reason}")
        return True

    def _escalate(reason: str, choose: Callable[[], ExplorationPlan | None], *, inv_key: frozenset[str]) -> bool:
        """With every branch closed and time left, reopen the failures at twice the search budget.

        Closed edges are mostly searches that ran out of time, not proofs that a jump is
        impossible, so stopping here would throw away the rest of the run's budget. Known
        dead ends stay closed unless nothing else is left.
        """
        nonlocal no_progress_room, no_progress_streak, consecutive_failures
        if (
            live_mode
            or hard_deadline is None
            or effort.level >= MAX_EFFORT_LEVEL
            or hard_deadline - time.monotonic() < 2.0 * KNOWN_FAILURE_SECONDS
        ):
            return False
        effort.level += 1
        ledger.escalate(effort.level, reason)
        for memo in (exhausted_checkpoints, branch_bans, forgiven_states, forgiven_dead_end_invs,
                     room_backtrack_hits, farm_attempts, farm_hop_attempts, failed_farm_sigs,
                     heavy_failed_edges, visit_counts_since_progress):
            memo.clear()
        no_progress_room, no_progress_streak, consecutive_failures = None, 0, 0
        fixed = set(initial_banned_edges)
        reopened = _plan_without_soft_failures(world, choose, keep=fixed | persistent_dead_edges.get(inv_key, set()))
        if reopened is None:
            persistent_dead_edges.clear()
            persistent_dead_farms.clear()
            reopened = _plan_without_soft_failures(world, choose, keep=fixed)
        if bg_planner is not None:
            bg_planner._ready_plans.clear()
        if log:
            log(
                f"[escalate] {reason}: effort level {effort.level}, "
                f"{hard_deadline - time.monotonic():.0f}s left -> {reopened.reason if reopened is not None else 'rewind'}"
            )
        return reopened is not None

    def _nav(
        target_px: tuple[int, int],
        *,
        goal_kind: str,
        strat_names: Sequence[str],
        retry_n: int,
        nav_meta: dict[str, Any],
        plan_ref: ExplorationPlan | None = None,
        step_kind_ref: str = "",
        escape_now: bool = False,
        inv_ref: InventorySnapshot | None = None,
        from_node_ref: int | None = None,
        to_node_ref: int | None = None,
        **extra: Any,
    ) -> tuple[bool, int, str]:
        cur_rm_id = int(session.state.room_id)
        rm = logic.by_snes_room_id(cur_rm_id)
        in_water_room = rm is not None and any(getattr(nd, "physics", "") == "water" for nd in rm.nodes.values())
        deadline = hard_deadline
        step_cap_end: float | None = None
        if not live_mode:
            rem_run_s = max(0.0, hard_deadline - time.monotonic()) if hard_deadline is not None else None
            eff_from = (
                from_node_ref
                if from_node_ref is not None
                else (plan_ref.steps[0].from_node if (plan_ref is not None and plan_ref.steps) else tracked_node)
            )
            sole_room_exit = _is_sole_room_exit(
                logic,
                world,
                cur_rm_id,
                eff_from,
                step_kind_ref,
                inv_ref,
                guide=guide,
                max_retries=max_retries,
                escape_active=escape_now,
            )
            eff_step_s = _effective_step_seconds(
                float(step_seconds),
                plan=plan_ref,
                step_kind=step_kind_ref,
                retry_n=max(1, retry_n),  # the full budget; EffortMemory starts below it
                escape_active=escape_now,
                has_other_branch=_has_other_open_branch(),
                remaining_run_seconds=rem_run_s,
                auto_backtrack=effective_auto_backtrack,
                sole_room_exit=sole_room_exit,
            )
            effort_key = EffortMemory.key(session.state, goal_kind, target_px)
            full_step_s = eff_step_s
            effort_edge = None if escape_now or eff_from is None or to_node_ref is None else (cur_rm_id, int(eff_from), int(to_node_ref))
            eff_step_s = effort.budget(effort_key, full_step_s, deepen=effort_edge is not None)
            if eff_step_s > 0.0 and full_step_s > 0.0:
                # Cap escalated single-step budgets at 2x base (240s on 120s runs) and <=35%
                # of remaining non-escape run time so one wall can never burn 480-1920s.
                max_esc_s = max(full_step_s * 2.0, 240.0)
                if rem_run_s is not None and not escape_now and rem_run_s > 40.0:
                    max_esc_s = min(max_esc_s, max(24.0, rem_run_s * 0.35))
                eff_step_s = min(eff_step_s, max_esc_s)
            entry_state = env.em.get_state() if tape is not None and goal_kind in ("door", "item") else None
            if eff_step_s > 0.0:
                step_cap_end = time.monotonic() + eff_step_s
                deadline = step_cap_end if hard_deadline is None else min(hard_deadline, step_cap_end)
        nav_from = (
            from_node_ref
            if from_node_ref is not None
            else (plan_ref.steps[0].from_node if (plan_ref is not None and plan_ref.steps) else tracked_node)
        )
        ok, used, detail = navigate_in_room(
            session, target_px, goal_kind=goal_kind, rom_path=resolved_rom, width=search_width, jobs=jobs,
            use_reactive=use_reactive, strat_names=strat_names, retry_attempt=retry_n,
            low_energy_threshold=low_energy_threshold, water_room=in_water_room, live_mode=live_mode,
            deadline=deadline, nav_meta=nav_meta, log=log, bg_planner=bg_planner, bank=bank,
            from_node=nav_from, to_node=to_node_ref, **extra,
        )
        if (
            detail == "deadline_exceeded"
            and step_cap_end is not None
            and deadline == step_cap_end
            and (step_seconds > 0.0 or time.monotonic() >= step_cap_end)
            and not skills._deadline_exceeded(hard_deadline)
        ):
            detail = "step_time_cap"  # this step ran out, not the run: let the planner route around it
        if not ok and not live_mode and detail != "deadline_exceeded":
            is_timeout = detail == "step_time_cap"
            # An exhaustive non-timeout miss (e.g. leg_1_no_hit) will repeat identically at
            # higher effort levels; mark it settled across levels while keeping 12s retries.
            noted_budget = (
                eff_step_s
                if is_timeout or full_step_s <= 0.0
                else max(eff_step_s, full_step_s * (2.0 ** MAX_EFFORT_LEVEL))
            )
            effort.note_failure(
                effort_key, noted_budget, base_seconds=full_step_s, edge=effort_edge, timed_out=is_timeout,
            )
            if entry_state is not None and to_node_ref is not None:
                ledger.save_case(effort_key, entry_state, {
                    "rom": resolved_rom, "room_id": cur_rm_id, "room": rm.name if rm is not None else "",
                    "from_node": eff_from, "to_node": int(to_node_ref), "kind": goal_kind,
                    "strat_names": list(strat_names), "detail": detail, "budget_s": round(eff_step_s, 1),
                    "energy": int(session.state.health), "holdout": bool(holdout),
                })
        return ok, used, detail

    def _store_solution(goal_kind: str, target_px: tuple[int, int], pre_blob: bytes | None, pre_f0: int, nav_meta: dict[str, Any]) -> None:
        """Bank the committed inputs of a step that is already verified as cleared."""
        tier = str(nav_meta.get("tier") or "")
        if bank is None or pre_blob is None or session.frames is None or tier == "bank:replay":
            return
        actions = session.frames[pre_f0:session.frame]
        if actions:
            edge = EdgeKey.of(int(perc.room_id), goal_kind, target_px)
            bank.add(capture_solution(env, pre_blob, actions, edge, tier=tier or "unknown", origin=Path(resolved_rom).stem))

    def _fail_in_room(
        step_idx: int, action_kind: str, perc_obj: RoomPerception, from_n: int, to_n: int, frames: int, detail: str, *,
        step_t0: float, energy_before: int, retry_n: int = 0, nav_meta: dict[str, Any] | None = None,
        rollback: tuple[bytes | None, int] | None = None, cur_node: int | None = None,
        charge_key: tuple[int, int] | None = None, inv_snapshot: InventorySnapshot | None = None,
        farm_fail: bool = False,
    ) -> None:
        nonlocal previous_room, tracked_node, entered_runway_state
        entered_runway_state = None
        meta_ref = nav_meta if nav_meta is not None else {}
        if live_mode:
            pre_f0 = rollback[1] if rollback is not None else session.frame
            actual_f, rec_att, rec_ok = _live_recover_after_failure(
                perc_obj, from_n, to_n, frames=frames, pre_frame0=pre_f0, charge_key=charge_key,
                farm_fail=farm_fail,
            )
            _append_step(
                step_idx, action_kind, perc_obj, from_n, to_n, False, actual_f, detail,
                step_t0=step_t0, energy_before=energy_before, retry_attempt=retry_n, nav_meta=meta_ref or None,
                recovery_attempts=rec_att, recovery_succeeded=rec_ok, inv_snapshot=inv_snapshot,
            )
            return
        if rollback is not None and rollback[0] is not None:
            _restore_snapshot(session, rollback[0], rollback[1], nav_meta=meta_ref)
        if farm_fail:
            world.observe_farm_failure(perc_obj.room_id, to_n)
        else:
            u, v = charge_key if charge_key is not None else (from_n, to_n)
            world.observe_execution_failure(perc_obj.room_id, u, v)
            step_wall_s = time.monotonic() - step_t0
            fail_key = (int(perc_obj.room_id), int(u), int(v))
            if (
                inv_snapshot is not None
                and (
                    step_wall_s >= 45.0
                    or world.failed_attempts.get(fail_key, 0) >= max(2, int(max_retries))
                )
            ):
                heavy_failed_edges.setdefault(frozenset(inv_snapshot.items), set()).add(fail_key)
        _append_step(step_idx, action_kind, perc_obj, from_n, to_n, False, frames, detail,
                     step_t0=step_t0, energy_before=energy_before, retry_attempt=retry_n,
                     nav_meta=meta_ref or None, inv_snapshot=inv_snapshot)
        previous_room, tracked_node = perc_obj.room_id, (cur_node if cur_node is not None else from_n)

    loop_iters = 0
    max_loop_iters = max(max_steps, 1) * (max(0, max_backtracks) + 2) + 50
    while len(steps_log) < max_steps:
        loop_iters += 1
        if loop_iters > max_loop_iters:
            stopped_reason = "backtrack_limit_reached"
            break
        step_idx = len(steps_log) + 1
        _bank()
        if samus_died:
            stopped_reason = "samus_died"
            break
        if skills._deadline_exceeded(hard_deadline):
            stopped_reason = "time_budget_reached"
            break
        session.begin_step_metrics()
        cur_state = session.sync_state()
        if _is_credits_reached(env, cur_state):
            stopped_reason = "credits_reached"
            break
        if int(cur_state.game_state) in (38, 39):
            step_t0 = time.monotonic()
            perc = perceive_room(env, logic, previous_room=previous_room, previous_door_ptr=previous_door_ptr)
            ok, used, detail = _board_escape_ship_and_credits(session, deadline=hard_deadline)
            total_frames += used
            _append_step(
                step_idx, "credits", perc, tracked_node, tracked_node, ok, used, detail,
                step_t0=step_t0, energy_before=int(cur_state.health),
            )
            stopped_reason = "credits_reached" if ok else ("time_budget_reached" if detail == "deadline_exceeded" else detail)
            break
        step_t0 = time.monotonic()
        perc = perceive_room(env, logic, previous_room=previous_room, previous_door_ptr=previous_door_ptr)
        room_id = perc.room_id
        current_node = tracked_node if (tracked_node is not None and previous_room == room_id) else perc.node_id
        if (
            current_node is not None
            and perc.node_id is not None
            and perc.node_id != current_node
            and room_id in getattr(combat_adapter, "MANDATORY_CLEAR_ROOMS", ())
            and combat_adapter.is_room_cleared(env, room_id)
        ):
            rm_here = logic.by_snes_room_id(room_id)
            cur_nd = rm_here.nodes.get(current_node) if rm_here is not None else None
            if cur_nd is not None and cur_nd.node_type == "item":
                current_node = perc.node_id
                tracked_node = perc.node_id
        if current_node is None:
            stopped_reason = f"unknown_node_in_0x{room_id:04X}"
            break

        observed_locks = dict(perc.door_locks)
        for nid in perc.open_doors:
            prev_lock = world.door_locks.get((room_id, nid))
            if prev_lock is not None and prev_lock != "blue":
                observed_locks[nid] = "blue"
        world.observe_room(room_id, current_node, door_locks=observed_locks, visible_items=perc.visible_items)
        state = session.sync_state()
        energy_before = int(state.health)
        inv = InventorySnapshot.from_state(state, flags=perc.defeated_boss_flags)

        # Auto-fight ready undefeated boss on first attempt; after a failed rollout, back off to planner.
        # Bomb Torizo stays dormant until the room item is collected, then locks the exit until defeated.
        bt_ready_to_wake = (
            room_id == combat_adapter.ROOM_BOMB_TORIZO
            and (
                not perc.visible_items
                or any(getattr(e, "enemy_id", None) == 0xEEFF for e in list_enemies(session))
            )
        )
        gt_safe_top_ledge = (
            room_id == combat_adapter.ROOM_GOLDEN_TORIZO
            and current_node in (1, 3)
            and int(state.samus_y) < 280
        )
        spore_spawn_sealed_top = (
            room_id == combat_adapter.ROOM_SPORE_SPAWN
            and (current_node == 1 or int(state.samus_y) < 480)
        )
        if (
            room_id in combat_adapter.BOSS_ROOM_MAP
            and not combat_adapter.is_boss_defeated(env, room_id)
            and not gt_safe_top_ledge
            and not spore_spawn_sealed_top
            and (bt_ready_to_wake or (room_id != combat_adapter.ROOM_BOMB_TORIZO and _call_boss_readiness(room_id, state, preset=active_preset, entry_node=current_node).ready))
            and world.failed_attempts.get((room_id, current_node, current_node), 0) == 0
        ):
            defeated = _run_boss_step(step_idx, perc, current_node, inv, step_t0, energy_before)
            if defeated and room_id == combat_adapter.ROOM_MOTHER_BRAIN and log:
                log(f"[step {step_idx}/{max_steps}] Mother Brain defeated — entering Zebes escape toward Landing Site Ship")
            _emit_progress(perc, tracked_node, InventorySnapshot.from_state(session.state, flags=perc.defeated_boss_flags), in_progress=True)
            continue

        escape_active = _is_escape_active(env, state, perc.defeated_boss_flags)

        # Auto-clear mandatory kill rooms (Pit, Baby Kraid, Metal Pirates, Plasma, Metroid 1-4)
        # when gray doors are locked, OR in Metroid Rooms 1-4 even with Map Rando blue doors
        # when live Metroids remain and Samus has Ice + Missile/Super (#163).
        mandatory_rooms = getattr(combat_adapter, "MANDATORY_CLEAR_ROOMS", ())
        metroid_rooms = getattr(combat_adapter, "METROID_ROOMS", frozenset())
        metroid_enemy_id = int(getattr(combat_adapter, "_ENEMY_ID_METROID", 0xDD7F))
        live_clear_blocked = live_mode and (
            room_id == combat_adapter.ROOM_PLASMA
            or (room_id == combat_adapter.ROOM_METAL_PIRATES and session.frames is None)
        )
        has_live_metroids = (
            room_id in metroid_rooms
            and not escape_active
            and "Ice" in inv.items
            and (inv.missiles >= 10 or inv.supers >= 5)
            and any(
                int(getattr(e, "enemy_id", 0)) == metroid_enemy_id and int(getattr(e, "hp", 0)) > 0
                for e in list_enemies(session)
            )
        )
        needs_room_clear = (
            any(color == "gray" for color in perc.door_locks.values())
            or has_live_metroids
        )
        if (
            room_id in mandatory_rooms
            and not live_clear_blocked
            and callable(getattr(combat_adapter, "is_room_cleared", None))
            and callable(getattr(combat_adapter, "play_room_clear_combat", None))
            and needs_room_clear
            and not combat_adapter.is_room_cleared(env, room_id)
            and world.failed_attempts.get((room_id, current_node, current_node), 0) == 0
        ):
            c_pre = None if live_mode else env.em.get_state()
            c_frame0 = session.frame
            c_meta: dict[str, Any] = {"attempted_controller": "room_clear_combat"}
            _emit_progress(
                perc, current_node, inv, in_progress=True,
                active_goal={"step_index": step_idx, "action_kind": "room_clear", "room_id": room_id,
                             "room_name": perc.room_name, "from_node": current_node, "to_node": current_node},
            )
            try:
                combat_adapter.play_room_clear_combat(session, room_id, rom_path=resolved_rom)
                used = max(0, session.frame - c_frame0)
                cleared_ok = combat_adapter.is_room_cleared(env, room_id) or (
                    has_live_metroids
                    and int(session.sync_state().room_id) == room_id
                    and not any(
                        int(getattr(e, "enemy_id", 0)) == metroid_enemy_id and int(getattr(e, "hp", 0)) > 0
                        for e in list_enemies(session)
                    )
                )
                if cleared_ok:
                    total_frames += used
                    world.retry_failed_edges(room_id=room_id)
                    post_perc = perceive_room(
                        env, logic, previous_room=previous_room, previous_door_ptr=previous_door_ptr
                    )
                    post_node = post_perc.node_id if post_perc.node_id is not None else current_node
                    _append_step(step_idx, "room_clear", perc, current_node, post_node, True, used,
                                 f"cleared_0x{room_id:04X}", step_t0=step_t0, energy_before=energy_before,
                                 nav_meta=c_meta, inv_snapshot=inv)
                    previous_room, tracked_node = room_id, post_node
                elif live_mode:
                    used_l, rec_att, rec_ok = _live_recover_after_failure(
                        perc, current_node, current_node, frames=used, pre_frame0=c_frame0,
                    )
                    _append_step(step_idx, "room_clear", perc, current_node, current_node, False, used_l,
                                 f"room_not_cleared_0x{room_id:04X}", step_t0=step_t0, energy_before=energy_before,
                                 nav_meta=c_meta, recovery_attempts=rec_att, recovery_succeeded=rec_ok, inv_snapshot=inv)
                else:
                    if c_pre is not None:
                        _restore_snapshot(session, c_pre, c_frame0, nav_meta=c_meta)
                    world.observe_execution_failure(room_id, current_node, current_node)
                    _append_step(step_idx, "room_clear", perc, current_node, current_node, False, used,
                                 f"room_not_cleared_0x{room_id:04X}", step_t0=step_t0, energy_before=energy_before,
                                 nav_meta=c_meta, inv_snapshot=inv)
                    previous_room, tracked_node = room_id, current_node
            except Exception as exc:
                used_err = max(0, session.frame - c_frame0)
                if live_mode:
                    used_l, rec_att, rec_ok = _live_recover_after_failure(
                        perc, current_node, current_node, frames=used_err, pre_frame0=c_frame0,
                    )
                    _append_step(step_idx, "room_clear", perc, current_node, current_node, False, used_l,
                                 f"room_clear_error:{type(exc).__name__}", step_t0=step_t0, energy_before=energy_before,
                                 nav_meta=c_meta, recovery_attempts=rec_att, recovery_succeeded=rec_ok, inv_snapshot=inv)
                else:
                    if c_pre is not None:
                        _restore_snapshot(session, c_pre, c_frame0, nav_meta=c_meta)
                    world.observe_execution_failure(room_id, current_node, current_node)
                    _append_step(step_idx, "room_clear", perc, current_node, current_node, False, 0,
                                 f"room_clear_error:{type(exc).__name__}", step_t0=step_t0, energy_before=energy_before,
                                 nav_meta=c_meta, inv_snapshot=inv)
                    previous_room, tracked_node = room_id, current_node
            _emit_progress(perc, tracked_node, InventorySnapshot.from_state(session.state, flags=perc.defeated_boss_flags), in_progress=True)
            continue

        boss_ready = _call_ready_boss_rooms(state, perc.defeated_boss_flags, preset=active_preset)
        need_ammo = _need_ammo_refill(inv)
        if (
            entered_runway_state is not None
            and (
                entered_runway_state[0] != room_id
                or entered_runway_state[1] != current_node
                or abs(int(state.velocity_x)) == 0
            )
        ):
            entered_runway_state = None
        cur_entry_runway = float(entered_runway_state[2]) if entered_runway_state is not None else 0.0
        plan: ExplorationPlan | None = None
        if bg_planner is not None and cur_entry_runway <= 0.0:
            hit, plan = bg_planner.lookup(
                room_id,
                current_node,
                inv,
                escape_active=escape_active,
                low_energy_threshold=low_energy_threshold,
                need_ammo_refill=need_ammo,
            )
            if not hit:
                plan = bg_planner.fallback_next_step(
                    last_executed_plan,
                    room_id,
                    current_node,
                    world,
                    max_retries=max_retries,
                )
                if plan is not None:
                    bg_planner.fallback_continuations += 1
                else:
                    ver = bg_planner.submit(
                        current_room=room_id,
                        current_node=current_node,
                        inv=inv,
                        world_dict=world.to_dict(),
                        stats_dict=execution_stats.to_dict(),
                        boss_ready_rooms=boss_ready,
                        max_retries=max_retries,
                        low_energy_threshold=low_energy_threshold,
                        need_ammo_refill=need_ammo,
                        escape_active=escape_active,
                        speculative=False,
                    )
                    if live_mode:
                        # Safe-hold frame-by-frame while worker computes, preserving 60 Hz cadence.
                        # Gate by wall clock (not frame count) so unpaced runs survive a cold plan.
                        hold_until = time.monotonic() + 10.0
                        while True:
                            bg_planner.poll()
                            if bg_planner.last_table_version >= ver:
                                break
                            if skills._deadline_exceeded(hard_deadline) or time.monotonic() >= hold_until:
                                break
                            session.step(idle_action(), "bg_planner_safe_hold")
                            total_frames += 1
                            bg_planner.idle_wait_frames += 1
                            if int(session.state.health) <= 0 or bool(session.state.dead):
                                samus_died = True
                                break
                    else:
                        bg_planner.wait_for_version(ver, timeout_s=15.0)
                    _, plan = bg_planner.lookup(
                        room_id,
                        current_node,
                        inv,
                        escape_active=escape_active,
                        low_energy_threshold=low_energy_threshold,
                        need_ammo_refill=need_ammo,
                        record_metric=False,
                    )
            if plan is not None:
                last_executed_plan = plan
                bg_planner.submit(
                    current_room=room_id,
                    current_node=current_node,
                    inv=inv,
                    world_dict=world.to_dict(),
                    active_plan=plan,
                    stats_dict=execution_stats.to_dict(),
                    boss_ready_rooms=boss_ready,
                    max_retries=max_retries,
                    low_energy_threshold=low_energy_threshold,
                    need_ammo_refill=need_ammo,
                    escape_active=escape_active,
                    speculative=True,
                )
        else:
            plan = _choose_plan(
                world, room_id, current_node, inv,
                boss_ready_set=boss_ready, need_ammo_flag=need_ammo, escape_flag=escape_active,
                entry_runway_tiles=cur_entry_runway,
            )
        # Stranded by ledgers after a step that worked: retry transient soft failures first
        # while PRESERVING confirmed dead-end trap bans in persistent_dead_edges. Only fall
        # back to clearing persistent dead-end bans at most once per inventory set (never
        # looping across rooms and reopening traps like 0xAA41->Waterway or 0xB40A heat runs).
        if plan is None and not live_mode and (not steps_log or steps_log[-1].success):
            inv_key_fg = frozenset(inv.items)
            forgive_key = (room_id, current_node, inv_key_fg)
            if forgive_key not in forgiven_states:
                forgiven_states.add(forgive_key)
                kept_dead = set(initial_banned_edges) | set(persistent_dead_edges.get(inv_key_fg, ()))
                sticky_heavy = set(heavy_failed_edges.get(inv_key_fg, ()))
                plan = _plan_without_soft_failures(
                    world,
                    lambda: _choose_plan(
                        world, room_id, current_node, inv,
                        boss_ready_set=boss_ready, need_ammo_flag=need_ammo, escape_flag=escape_active,
                        entry_runway_tiles=cur_entry_runway,
                    ),
                    keep=kept_dead,
                    sticky=sticky_heavy,
                    preserve_farms=True,
                )
                if plan is not None:
                    if log:
                        log(f"[dead-end] 0x{room_id:04X} n{current_node}: forgave soft failures -> {plan.reason}")
                elif kept_dead != set(initial_banned_edges) and inv_key_fg not in forgiven_dead_end_invs:
                    forgiven_dead_end_invs.add(inv_key_fg)
                    plan = _plan_without_soft_failures(
                        world,
                        lambda: _choose_plan(
                            world, room_id, current_node, inv,
                            boss_ready_set=boss_ready, need_ammo_flag=need_ammo, escape_flag=escape_active,
                            entry_runway_tiles=cur_entry_runway,
                        ),
                        keep=initial_banned_edges,
                    )
                    if plan is not None:
                        persistent_dead_edges.pop(inv_key_fg, None)
                        persistent_dead_farms.pop(inv_key_fg, None)
                        if log:
                            log(f"[dead-end] 0x{room_id:04X} n{current_node}: forgave dead-end bans (once for inv) -> {plan.reason}")
        if plan is None:
            loc_key = (room_id, current_node)
            needs_hp = inv.energy <= low_energy_threshold and inv.energy < inv.max_energy

            def _attempt_farm_in_room(
                base_state: ram.SuperMetroidState,
                room_enemies: Sequence[Any],
            ) -> tuple[bool, int, str, list[str], bool]:
                nav_f = 0
                cur_s = session.sync_state()
                coord_enemies = [
                    e for e in room_enemies
                    if getattr(e, "x", None) is not None and getattr(e, "y", None) is not None
                ]
                if coord_enemies and use_reactive:
                    nearest_e = min(
                        coord_enemies,
                        key=lambda e: math.hypot(int(e.x) - int(cur_s.samus_x), int(e.y) - int(cur_s.samus_y)),
                    )
                    if math.hypot(int(nearest_e.x) - int(cur_s.samus_x), int(nearest_e.y) - int(cur_s.samus_y)) > 200.0:
                        r_farm = reactive_nav.run_reactive_nav(
                            session, (int(nearest_e.x), int(nearest_e.y)),
                            goal_kind="region", goal_radius_px=96.0,
                            max_frames=900, restore_on_fail=False,
                            capture_best_snapshot=False, deadline=hard_deadline,
                        )
                        nav_f = int(r_farm.frames)
                        if r_farm.reason == "deadline_exceeded":
                            return True, nav_f, "deadline_exceeded", [], False
                farm_ok, farm_f, farm_d = skills.farm_health_or_ammo(
                    session, exit_x=int(session.sync_state().samus_x), rom_path=resolved_rom,
                    jobs=jobs, deadline=hard_deadline,
                )
                if farm_d == "deadline_exceeded":
                    return True, nav_f + farm_f, "deadline_exceeded", [], False
                gained_ammo: list[str] = []
                gained_hp = False
                if farm_ok:
                    post_f = session.sync_state()
                    if int(post_f.missiles) > int(base_state.missiles):
                        gained_ammo.append("Missile")
                    if int(post_f.super_missiles) > int(base_state.super_missiles):
                        gained_ammo.append("Super")
                    if int(post_f.power_bombs) > int(base_state.power_bombs):
                        gained_ammo.append("PowerBomb")
                    gained_hp = int(post_f.health) > int(base_state.health)
                return False, nav_f + farm_f, farm_d, gained_ammo, gained_hp

            if (
                not live_mode
                and not escape_active
                and (need_ammo or needs_hp)
                and not skills._deadline_exceeded(hard_deadline)
            ):
                enemies = list_enemies(session)
                if farm_attempts.get(loc_key, 0) < 2 and enemies:
                    farm_attempts[loc_key] = farm_attempts.get(loc_key, 0) + 1
                    f_pre, f_frame0 = env.em.get_state(), session.frame
                    hit_dl, used_f, farm_d, gained_ammo, gained_hp = _attempt_farm_in_room(state, enemies)
                    if hit_dl:
                        _restore_snapshot(session, f_pre, f_frame0)
                        stopped_reason = "time_budget_reached"
                        break
                    if gained_ammo or gained_hp:
                        total_frames += used_f
                        if gained_ammo:
                            world.reset_failures_on_inventory_gain(gained_ammo, forgive_farms=False)
                        detail_s = "farmed:" + ",".join(gained_ammo + (["Energy"] if gained_hp else []))
                        if log:
                            log(f"[step {step_idx}/{max_steps}] 0x{room_id:04X} ({perc.room_name}) n{current_node} -> {detail_s} ({used_f}f)")
                        _append_step(
                            step_idx, "farm", perc, current_node, current_node, True, used_f,
                            detail_s, step_t0=step_t0, energy_before=energy_before,
                        )
                        previous_room, tracked_node = room_id, current_node
                        continue
                    if log:
                        log(f"[step {step_idx}/{max_steps}] 0x{room_id:04X} ({perc.room_name}) n{current_node} -> farm_miss ({farm_d}, used={used_f}f)")
                    _restore_snapshot(session, f_pre, f_frame0)

                # 1-hop open-door farm fallback: step into an adjacent already-opened linked room
                # when this room has no reachable enemies or yielded no drops (e.g. Big Pink n9 -> 0x948C:n2).
                room_model_here = logic.by_snes_room_id(room_id)
                try:
                    reachable_ids = set(
                        logic.reachable_in_room(
                            room_id, current_node, inv, door_locks=perc.door_locks
                        ).reachable_nodes.keys()
                    )
                except Exception:
                    reachable_ids = set(perc.door_positions_px.keys())
                reachable_ids.add(current_node)
                hop_candidates: list[tuple[int, float, int, int, tuple[int, int], str | None]] = []
                for (src_r, src_d), (dst_r, dst_n) in world.door_links.items():
                    if src_r != room_id or dst_r == room_id or dst_r in combat_adapter.BOSS_ROOM_MAP:
                        continue
                    if src_d not in reachable_ids or farm_hop_attempts.get((room_id, current_node, src_d), 0) >= 1:
                        continue
                    if not _is_traversable_door(room_model_here, src_d, perc):
                        continue
                    d_node = room_model_here.nodes.get(src_d) if room_model_here is not None else None
                    if d_node is not None and str(getattr(d_node, "node_sub_type", "") or "").strip().lower() == "elevator":
                        continue
                    eff_lock = (
                        "blue"
                        if src_d in perc.open_doors
                        else (perc.door_locks.get(src_d) or world.door_locks.get((room_id, src_d)) or "blue")
                    )
                    if str(eff_lock).strip().lower() != "blue":
                        continue
                    d_px = perc.door_positions_px.get(src_d) or _fallback_target_px(room_model_here, src_d)
                    if d_px is None:
                        continue
                    d_dir = str(getattr(d_node, "door_orientation", "") or "").strip().lower() or None
                    is_bidir = 0 if (dst_r, dst_n) in world.door_links else 1
                    dist_px = math.hypot(d_px[0] - int(state.samus_x), d_px[1] - int(state.samus_y))
                    hop_candidates.append((is_bidir, dist_px, src_d, dst_r, d_px, d_dir))
                hop_candidates.sort()

                hop_succeeded = False
                hit_hop_deadline = False
                for _is_bidir, _dist_px, src_d, dst_r, d_px, d_dir in hop_candidates[:2]:
                    if skills._deadline_exceeded(hard_deadline):
                        hit_hop_deadline = True
                        break
                    farm_hop_attempts[(room_id, current_node, src_d)] = 1
                    h_pre, h_frame0 = env.em.get_state(), session.frame
                    h_prev_ptr = int(session.state.door_def_ptr)
                    hop_meta: dict[str, Any] = {}
                    cross_ok, cross_f, cross_d = _nav(
                        d_px, goal_kind="door", strat_names=(), retry_n=0, nav_meta=hop_meta,
                        plan_ref=None, step_kind_ref="farm", escape_now=escape_active,
                        lock_color="blue", is_elevator=False, elevator_direction=None, door_direction=d_dir,
                    )
                    if cross_d == "deadline_exceeded":
                        _restore_snapshot(session, h_pre, h_frame0)
                        hit_hop_deadline = True
                        break
                    if not cross_ok:
                        _restore_snapshot(session, h_pre, h_frame0)
                        if log:
                            log(f"[step {step_idx}/{max_steps}] 0x{room_id:04X} n{current_node} -> farm_hop_miss (n{src_d}->0x{dst_r:04X} cross:{cross_d})")
                        continue
                    arrival = perceive_room(env, logic, previous_room=room_id, previous_door_ptr=h_prev_ptr)
                    if arrival.room_id == room_id or arrival.node_id is None:
                        _restore_snapshot(session, h_pre, h_frame0)
                        if log:
                            log(f"[step {step_idx}/{max_steps}] 0x{room_id:04X} n{current_node} -> farm_hop_miss (n{src_d}->0x{arrival.room_id:04X} bad_arrival)")
                        continue
                    hop_enemies = list_enemies(session)
                    if not hop_enemies:
                        _restore_snapshot(session, h_pre, h_frame0)
                        if log:
                            log(f"[step {step_idx}/{max_steps}] 0x{room_id:04X} n{current_node} -> farm_hop_miss (0x{arrival.room_id:04X} no_enemies)")
                        continue
                    hit_dl, farm_used_f, farm_d, gained_ammo, gained_hp = _attempt_farm_in_room(state, hop_enemies)
                    if hit_dl:
                        _restore_snapshot(session, h_pre, h_frame0)
                        hit_hop_deadline = True
                        break
                    if gained_ammo or gained_hp:
                        used_f = cross_f + farm_used_f
                        total_frames += used_f
                        world.observe_room(
                            arrival.room_id, arrival.node_id,
                            door_locks=arrival.door_locks, visible_items=arrival.visible_items,
                        )
                        if gained_ammo:
                            world.reset_failures_on_inventory_gain(gained_ammo, forgive_farms=False)
                        detail_s = f"farm_hop:0x{room_id:04X}->0x{arrival.room_id:04X}:" + ",".join(
                            gained_ammo + (["Energy"] if gained_hp else [])
                        )
                        if log:
                            log(f"[step {step_idx}/{max_steps}] 0x{room_id:04X} ({perc.room_name}) n{current_node} -> {detail_s} ({used_f}f)")
                        _append_step(
                            step_idx, "farm", perc, current_node, src_d, True, used_f,
                            detail_s, step_t0=step_t0, energy_before=energy_before, nav_meta=hop_meta,
                            dst_room_id=arrival.room_id, dst_room_name=arrival.room_name, dst_node=arrival.node_id,
                        )
                        previous_room, previous_door_ptr, tracked_node = room_id, int(session.state.door_def_ptr), arrival.node_id
                        hop_succeeded = True
                        break
                    _restore_snapshot(session, h_pre, h_frame0)
                    if log:
                        log(f"[step {step_idx}/{max_steps}] 0x{room_id:04X} n{current_node} -> farm_hop_miss (0x{arrival.room_id:04X} {farm_d}, used={cross_f + farm_used_f}f)")
                if hit_hop_deadline:
                    stopped_reason = "time_budget_reached"
                    break
                if hop_succeeded:
                    continue
            dead_here = [
                k for k, cnt in world.failed_attempts.items()
                if k[0] == room_id and cnt >= max_retries
            ]
            dead_farms_here = [
                fk for fk, cnt in world.failed_farms.items()
                if cnt >= max_retries
            ]
            def _replan() -> ExplorationPlan | None:
                return _choose_plan(
                    world, room_id, current_node, inv,
                    boss_ready_set=boss_ready, need_ammo_flag=need_ammo, escape_flag=escape_active,
                    entry_runway_tiles=cur_entry_runway,
                )

            if _deepen(_replan, inv_key=frozenset(inv.items)):
                continue
            if _try_auto_backtrack(
                "no_reachable_goals", cur_room_id=room_id, cur_energy=energy_before,
                cur_node=current_node, extra_bans=dead_here, extra_farm_bans=dead_farms_here, cur_inv=inv,
            ):
                continue
            # The current room first; if it is a true dead end, a rewind now has reopened branches.
            level_before = effort.level
            if _escalate("no_reachable_goals", _replan, inv_key=frozenset(inv.items)):
                continue
            if effort.level > level_before and _try_auto_backtrack(
                "no_reachable_goals", cur_room_id=room_id, cur_energy=energy_before,
                cur_node=current_node, cur_inv=inv,
            ):
                continue
            stopped_reason = "time_budget_reached" if skills._deadline_exceeded(hard_deadline) else "no_reachable_goals"
            break

        eff_crit_floor = min(int(critical_energy_floor), max(1, int(inv.max_energy) // 3))
        eff_trap_hp_floor = max(eff_crit_floor, min(45, max(1, int(inv.max_energy) // 3)))
        depleted_hp_strand = energy_before <= eff_trap_hp_floor and energy_before < int(inv.max_energy)
        depleted_pb_strand = (
            inv.max_power_bombs > 0
            and inv.power_bombs == 0
            and "Bombs" not in inv.items
        )
        if (
            effective_auto_backtrack
            and not escape_active
            and not _is_recovery_plan(plan)
            and not plan.can_return
            and plan.goal_kind != "boss"
            and (depleted_hp_strand or depleted_pb_strand)
        ):
            bt_reason = "critical_energy" if depleted_hp_strand else "resource_trap"
            if _try_auto_backtrack(
                bt_reason, cur_room_id=room_id, cur_energy=energy_before,
                cur_node=current_node, cur_inv=inv,
            ):
                continue

        step = plan.steps[0]
        next_step = plan.steps[1] if len(plan.steps) >= 2 else None
        room_model = logic.by_snes_room_id(room_id)
        cur_zero_prog_sig = (
            room_id, int(current_node), str(step.kind), int(step.to_node),
            str(plan.goal_kind), int(plan.target_room), int(plan.target_node),
        )
        cur_zero_prog_state = (
            len(world.collected_items), len(bosses_defeated_log), len(inv.items),
            int(inv.energy), int(inv.missiles), int(inv.supers), int(inv.power_bombs),
        )
        prev_ok_step = bool(steps_log and steps_log[-1].success)
        if prev_ok_step and cur_zero_prog_sig == last_zero_prog_sig and cur_zero_prog_state == last_zero_prog_state:
            zero_prog_repeat_count += 1
        elif cur_zero_prog_sig != last_zero_prog_sig or cur_zero_prog_state != last_zero_prog_state:
            last_zero_prog_sig = cur_zero_prog_sig
            last_zero_prog_state = cur_zero_prog_state
            zero_prog_repeat_count = 1
        else:
            # Failed step retry: let EffortMemory + failed_attempts bound retries normally.
            zero_prog_repeat_count = 1
        if zero_prog_repeat_count >= 3:
            if plan.goal_kind == "farm":
                for _ in range(max_retries):
                    world.observe_farm_failure(int(plan.target_room), int(plan.target_node))
            else:
                for _ in range(max_retries):
                    world.observe_execution_failure(room_id, int(step.from_node), int(step.to_node))
            last_zero_prog_sig = None
            last_zero_prog_state = None
            zero_prog_repeat_count = 0
            if log:
                log(
                    f"[cycle-break] 0x{room_id:04X} n{current_node} repeated {step.kind} n{step.to_node} "
                    f"3x with zero state change (goal={plan.goal_kind} 0x{plan.target_room:04X}:n{plan.target_node}); banning"
                )
            continue
        collapse_cross = (
            step.kind == "intra_door"
            and next_step is not None
            and next_step.kind == "cross_door"
            and next_step.room_id == step.room_id
            and next_step.from_node == step.to_node
            and _is_traversable_door(room_model, step.to_node, perc)
        )
        ckpt_cross_door = (
            (room_id, int(step.to_node if collapse_cross else step.from_node))
            if (collapse_cross or step.kind == "cross_door")
            else None
        )
        _record_rewind_checkpoint(
            perc,
            current_node,
            inv,
            escape_flag=escape_active,
            boss_ready_set=boss_ready,
            need_ammo_flag=need_ammo,
            chosen_edge=_plan_primary_edge(plan, room_id),
            chosen_kind=step.kind,
            prev_step_failed=bool(steps_log and not steps_log[-1].success),
            chosen_cross_door=ckpt_cross_door,
            chosen_goal=(plan.goal_kind, int(plan.target_room), int(plan.target_node)),
        )
        if log:
            log(f"[step {step_idx}/{max_steps}] 0x{room_id:04X} ({perc.room_name}) n{current_node} -> {step.kind} n{step.to_node} | plan: {plan.reason}")

        _emit_progress(
            perc, current_node, inv, in_progress=True,
            active_goal={
                "step_index": step_idx, "action_kind": step.kind, "room_id": room_id,
                "room_hex": f"0x{room_id:04X}", "room_name": perc.room_name,
                "from_node": step.from_node, "to_node": step.to_node, "plan_reason": plan.reason,
            },
        )

        pre_state = None if live_mode else env.em.get_state()
        pre_frame = session.frame
        effort.last_unsettled = False

        def _record_step_item_collected(
            rid: int,
            rname: str,
            nid: int,
            it_name: str | None,
            frames_used: int,
            post_st: ram.SuperMetroidState,
        ) -> None:
            _record_item_collected_world(
                rid, rname, nid, it_name, frames_used, post_st,
                pre_inv=inv, defeated_flags=perc.defeated_boss_flags,
            )

        passive_item_baselines: list[tuple[int, str | None, dict[str, Any]]] = []
        if step.kind != "intra_item" and perc.visible_items:
            for p_nid, p_name in sorted(perc.visible_items.items()):
                if (room_id, p_nid) in world.collected_items:
                    continue
                passive_item_baselines.append(
                    (
                        p_nid,
                        p_name,
                        _capture_step_item_baseline(
                            env,
                            state,
                            room_id=room_id,
                            slot=perc.item_plm_slots.get(p_nid),
                            item_arg=perc.item_plm_args.get(p_nid),
                            item_name=p_name,
                        ),
                    )
                )

        def _check_passive_item_pickups(frames_used: int, post_st: ram.SuperMetroidState) -> None:
            if not passive_item_baselines:
                return
            for p_nid, p_name, p_base in passive_item_baselines:
                if (room_id, p_nid) in world.collected_items:
                    continue
                if _verify_passive_item_collected(env, post_st, p_base):
                    _record_step_item_collected(
                        room_id, perc.room_name, p_nid, p_name, frames_used, post_st
                    )

        if step.kind == "boss" and room_id in combat_adapter.BOSS_ROOM_MAP:
            _run_boss_step(step_idx, perc, current_node, inv, step_t0, energy_before)

        elif step.kind == "intra_item":
            target_node = step.to_node
            target_px = perc.item_positions_px.get(target_node) or _fallback_target_px(room_model, target_node)
            slot, item_name = perc.item_plm_slots.get(target_node), perc.visible_items.get(target_node)
            retry_n = world.failed_attempts.get((room_id, step.from_node, target_node), 0)
            if target_px is None or slot is None:
                boss_unbeaten_here = (
                    room_id in combat_adapter.BOSS_ROOM_MAP
                    and not combat_adapter.is_boss_defeated(env, room_id)
                )
                if slot is None and not boss_unbeaten_here:
                    # Item PLM is absent in a non-boss (or cleared-boss) room: Samus already
                    # picked it up passively on an earlier pass (or Map Rando placed Nothing).
                    world.observe_item_collected(room_id, target_node)
                    if next_step is not None and target_px is not None:
                        # Follow-up steps (e.g. farm at an already-collected item node) need Samus
                        # to physically advance to target_node instead of spinning at current_node.
                        nav_meta_t: dict[str, Any] = {}
                        ok_t, used_t, det_t = _nav(
                            target_px, goal_kind="region", strat_names=step.strat_names, retry_n=retry_n,
                            nav_meta=nav_meta_t, plan_ref=plan, step_kind_ref=step.kind, escape_now=escape_active,
                            to_node_ref=target_node,
                        )
                        if det_t == "deadline_exceeded" or (not ok_t and skills._deadline_exceeded(hard_deadline)):
                            _abort_on_deadline(pre_state, pre_frame, used_t)
                            break
                        if ok_t:
                            total_frames += used_t
                            _append_step(
                                step_idx, "intra_item", perc, step.from_node, target_node, True, used_t,
                                "already_collected_transit", step_t0=step_t0, energy_before=energy_before,
                                retry_attempt=retry_n, nav_meta=nav_meta_t, inv_snapshot=inv,
                            )
                            previous_room, tracked_node = room_id, target_node
                        else:
                            _fail_in_room(
                                step_idx, "intra_item", perc, step.from_node, target_node, used_t, det_t,
                                step_t0=step_t0, energy_before=energy_before, retry_n=retry_n,
                                cur_node=current_node, nav_meta=nav_meta_t, inv_snapshot=inv,
                            )
                    else:
                        _append_step(
                            step_idx, "intra_item", perc, step.from_node, target_node, True, 0,
                            "already_collected", step_t0=step_t0, energy_before=energy_before,
                            retry_attempt=retry_n, inv_snapshot=inv,
                        )
                        previous_room, tracked_node = room_id, current_node
                else:
                    _fail_in_room(step_idx, "intra_item", perc, step.from_node, target_node, 0, "item_plm_missing",
                                  step_t0=step_t0, energy_before=energy_before, retry_n=retry_n, cur_node=current_node, inv_snapshot=inv)
            else:
                item_base = _capture_step_item_baseline(
                    env, state, room_id=room_id, slot=slot,
                    item_arg=perc.item_plm_args.get(target_node), item_name=item_name,
                )
                nav_meta: dict[str, Any] = {}
                ok, used, detail = _nav(
                    target_px, goal_kind="item", strat_names=step.strat_names, retry_n=retry_n,
                    nav_meta=nav_meta, plan_ref=plan, step_kind_ref=step.kind, escape_now=escape_active,
                    item_plm_slot=slot, item_name=item_name, to_node_ref=target_node,
                )
                if detail == "deadline_exceeded" or (not ok and skills._deadline_exceeded(hard_deadline)):
                    _abort_on_deadline(pre_state, pre_frame, used)
                    break
                post_item_state = session.sync_state()
                if ok and _verify_step_item_collected(env, post_item_state, item_base):
                    total_frames += used
                    _store_solution("item", target_px, pre_state, pre_frame, nav_meta)
                    _record_step_item_collected(
                        room_id, perc.room_name, target_node, item_name, used, post_item_state
                    )
                    _append_step(
                        step_idx, "intra_item", perc, step.from_node, target_node, True, used, detail,
                        step_t0=step_t0, energy_before=energy_before, retry_attempt=retry_n,
                        nav_meta=nav_meta, item_collected=item_name, inv_snapshot=inv,
                    )
                    previous_room, tracked_node = room_id, target_node
                else:
                    fail_detail = "item_not_collected" if ok else detail
                    _fail_in_room(
                        step_idx, "intra_item", perc, step.from_node, target_node, used,
                        fail_detail, step_t0=step_t0, energy_before=energy_before,
                        retry_n=retry_n, nav_meta=nav_meta, rollback=(pre_state, pre_frame), cur_node=current_node,
                        inv_snapshot=inv,
                    )
                    if not live_mode and fail_detail == "step_time_cap":
                        # Soft item-node failure prevents burning 2x120s per node across
                        # multiple approach nodes in the same room (e.g. 0xAA41 n2/n3->n4).
                        world.observe_execution_failure(room_id, target_node, target_node)
                        if "(local-detour)" in str(plan.reason or ""):
                            while world.failed_attempts.get((room_id, step.from_node, target_node), 0) < max_retries:
                                world.observe_execution_failure(room_id, step.from_node, target_node)
                            while world.failed_attempts.get((room_id, target_node, target_node), 0) < max_retries:
                                world.observe_execution_failure(room_id, target_node, target_node)

        elif collapse_cross or step.kind == "cross_door":
            src_door_node = step.to_node if collapse_cross else step.from_node
            retry_n = world.failed_attempts.get((room_id, step.from_node, src_door_node), 0)
            target_px = perc.door_positions_px.get(src_door_node) or _fallback_target_px(room_model, src_door_node)
            if step.kind == "cross_door" and not _is_traversable_door(room_model, src_door_node, perc):
                _fail_in_room(step_idx, step.kind, perc, step.from_node, src_door_node, 0, "non_door_crossing",
                              step_t0=step_t0, energy_before=energy_before, retry_n=retry_n,
                              cur_node=current_node, charge_key=(src_door_node, src_door_node), inv_snapshot=inv)
            elif target_px is None:
                _fail_in_room(step_idx, step.kind, perc, step.from_node, src_door_node, 0, "door_position_missing",
                              step_t0=step_t0, energy_before=energy_before, retry_n=retry_n, cur_node=current_node, inv_snapshot=inv)
            else:
                lock_color = perc.door_locks.get(src_door_node)
                is_elevator = step.node_sub_type == "elevator" or skills.is_elevator_node(room_model, src_door_node)
                el_dir = skills.elevator_direction_for_node(room_model, src_door_node) if is_elevator else None
                prev_ptr, clear_frames, clear_deadline_hit = int(state.door_def_ptr), 0, False
                nav_meta = {}
                if lock_color == "gray" and not is_elevator and list_enemies(session):
                    mandatory_rooms = getattr(combat_adapter, "MANDATORY_CLEAR_ROOMS", ())
                    clr_handled = False
                    live_clr_blocked = live_mode and (
                        room_id == combat_adapter.ROOM_PLASMA
                        or (room_id == combat_adapter.ROOM_METAL_PIRATES and session.frames is None)
                    )
                    if (
                        room_id in mandatory_rooms
                        and not live_clr_blocked
                        and callable(getattr(combat_adapter, "play_room_clear_combat", None))
                        and callable(getattr(combat_adapter, "is_room_cleared", None))
                        and not combat_adapter.is_room_cleared(env, room_id)
                    ):
                        c_snap = None if live_mode else env.em.get_state()
                        c_frame = session.frame
                        try:
                            combat_adapter.play_room_clear_combat(session, room_id, rom_path=resolved_rom)
                            if combat_adapter.is_room_cleared(env, room_id):
                                clear_frames = max(0, session.frame - c_frame)
                                post_perc = perceive_room(env, logic, previous_room=previous_room, previous_door_ptr=previous_door_ptr)
                                lock_color = post_perc.door_locks.get(src_door_node)
                                clr_handled = True
                            elif not live_mode and c_snap is not None:
                                _restore_snapshot(session, c_snap, c_frame, nav_meta=nav_meta)
                        except Exception:
                            if not live_mode and c_snap is not None:
                                _restore_snapshot(session, c_snap, c_frame, nav_meta=nav_meta)
                    if not clr_handled and not live_mode:
                        clr_t0 = time.monotonic()
                        clr_ok, clr_f, clr_d = skills.clear_gray_door_room(
                            session, exit_x=target_px[0], rom_path=resolved_rom, jobs=jobs, deadline=hard_deadline, log=log,
                        )
                        _add_meta_cost(
                            nav_meta,
                            search_wall_s=time.monotonic() - clr_t0,
                            state_restores=0 if clr_ok else 1,
                        )
                        if clr_d == "deadline_exceeded":
                            clear_deadline_hit = True
                        elif clr_ok:
                            clear_frames = clr_f
                            post_perc = perceive_room(env, logic, previous_room=previous_room, previous_door_ptr=previous_door_ptr)
                            lock_color = post_perc.door_locks.get(src_door_node)
                if clear_deadline_hit:
                    _abort_on_deadline(pre_state, pre_frame, clear_frames)
                    break
                door_node_model = room_model.nodes.get(src_door_node) if room_model is not None else None
                door_dir = str(getattr(door_node_model, "door_orientation", "") or "").strip().lower() or None
                need_runway = _plan_needs_leave_with_runway(logic, plan, collapse_cross=collapse_cross)
                ok, used, detail = _nav(
                    target_px, goal_kind="door", strat_names=step.strat_names, retry_n=retry_n, nav_meta=nav_meta,
                    plan_ref=plan, step_kind_ref=step.kind, escape_now=escape_active,
                    inv_ref=inv, from_node_ref=step.from_node, to_node_ref=src_door_node,
                    lock_color=lock_color, is_elevator=is_elevator, elevator_direction=el_dir, door_direction=door_dir,
                    leave_with_runway=need_runway,
                )
                used += clear_frames
                if detail == "deadline_exceeded" or (not ok and skills._deadline_exceeded(hard_deadline)):
                    _abort_on_deadline(pre_state, pre_frame, used)
                    break
                if ok:
                    arrival = perceive_room(env, logic, previous_room=room_id, previous_door_ptr=prev_ptr)
                    dst_room = arrival.room_id
                    post_door_ptr = int(getattr(session.state, "door_def_ptr", 0))
                    same_room_door = (
                        dst_room == room_id
                        and arrival.node_id is not None
                        and arrival.node_id != src_door_node
                        and (
                            arrival.node_id != step.from_node
                            or (post_door_ptr != 0 and post_door_ptr != prev_ptr)
                        )
                    )
                    if dst_room == room_id and not same_room_door:
                        if step.from_node != src_door_node:
                            world.observe_execution_failure(room_id, src_door_node, src_door_node)
                        _fail_in_room(
                            step_idx, step.kind, perc, step.from_node, src_door_node, used, "door_no_room_change",
                            step_t0=step_t0, energy_before=energy_before, retry_n=retry_n,
                            nav_meta=nav_meta, rollback=(pre_state, pre_frame), cur_node=current_node, inv_snapshot=inv,
                        )
                    else:
                        total_frames += used
                        observed_exit, is_wrong_exit = _resolve_observed_exit_node(
                            perc, src_door_node, nav_meta.get("last_in_room_px")
                        )
                        dst_node = arrival.node_id  # Never fabricate node 1 on unknown arrival!
                        dst_model = logic.by_snes_room_id(dst_room)
                        if dst_node is not None:
                            world.observe_room(
                                dst_room, dst_node,
                                door_locks=arrival.door_locks, visible_items=arrival.visible_items,
                            )
                        else:
                            world.visited_rooms.add(dst_room)
                        if observed_exit is not None and dst_node is not None:
                            existing_link = world.door_links.get((room_id, observed_exit))
                            if existing_link is not None and existing_link != (dst_room, dst_node):
                                is_wrong_exit = True
                            else:
                                bidir = _is_transition_bidirectional(
                                    room_model, observed_exit, dst_model, dst_node, arrival.door_locks
                                )
                                world.observe_transition(room_id, observed_exit, dst_room, dst_node, bidirectional=bidir)
                        if not is_wrong_exit and clear_frames == 0 and not need_runway:
                            _store_solution("door", target_px, pre_state, pre_frame, nav_meta)
                        if (
                            need_runway
                            and nav_meta.get("tier") == "leave_with_runway"
                            and not is_wrong_exit
                            and dst_room != room_id
                            and dst_node is not None
                        ):
                            exit_for_rlen = observed_exit if observed_exit is not None else src_door_node
                            rlen = float(
                                (getattr(room_model, "leave_runway_tiles", None) or {}).get(exit_for_rlen, 0.0)
                            )
                            rlen = rlen if rlen > 0.0 else 4.0
                            if int(getattr(session.state, "speed_counter", 0)) < 4:
                                rlen = min(rlen, float(EXECUTABLE_LEAVE_RUNWAY_MAX_TILES))
                            entered_runway_state = (int(dst_room), int(dst_node), rlen)
                        else:
                            entered_runway_state = None
                        if is_wrong_exit:
                            world.observe_execution_failure(room_id, step.from_node, src_door_node)
                            if step.from_node != src_door_node:
                                world.observe_execution_failure(room_id, src_door_node, src_door_node)
                        _check_passive_item_pickups(used, session.sync_state())
                        _append_step(
                            step_idx, step.kind, perc, step.from_node, src_door_node,
                            not is_wrong_exit, used,
                            "wrong_exit" if is_wrong_exit else (detail if dst_node is not None else "unknown_arrival_node"),
                            step_t0=step_t0, energy_before=energy_before, retry_attempt=retry_n, nav_meta=nav_meta,
                            dst_room_id=dst_room, dst_room_name=arrival.room_name, dst_node=dst_node,
                            observed_exit_node=observed_exit,
                            recovery_attempts=1 if (live_mode and is_wrong_exit) else 0,
                            recovery_succeeded=bool(live_mode and is_wrong_exit and dst_node is not None),
                            inv_snapshot=inv,
                        )
                        previous_room, previous_door_ptr, tracked_node = room_id, int(session.state.door_def_ptr), dst_node
                else:
                    crossing_failed = (
                        detail in ("door_transition_timeout", "wrong_door", "wrong_exit", "step_time_cap")
                        or detail.startswith("elevator_")
                    )
                    if collapse_cross and crossing_failed and step.from_node != src_door_node:
                        world.observe_execution_failure(room_id, src_door_node, src_door_node)
                    _fail_in_room(
                        step_idx, step.kind, perc, step.from_node, src_door_node, used, detail,
                        step_t0=step_t0, energy_before=energy_before, retry_n=retry_n,
                        nav_meta=nav_meta, rollback=(pre_state, pre_frame), cur_node=current_node, inv_snapshot=inv,
                    )

        elif step.kind in ("intra_door", "intra_waypoint"):
            target_node = step.to_node
            retry_n = world.failed_attempts.get((room_id, step.from_node, target_node), 0)
            target_px = perc.door_positions_px.get(target_node) or _fallback_target_px(room_model, target_node)
            if target_px is None:
                _fail_in_room(step_idx, step.kind, perc, step.from_node, target_node, 0, "waypoint_position_missing",
                              step_t0=step_t0, energy_before=energy_before, retry_n=retry_n, cur_node=current_node, inv_snapshot=inv)
            else:
                nav_meta = {}
                ok, used, detail = _nav(
                    target_px, goal_kind="region", strat_names=step.strat_names, retry_n=retry_n, nav_meta=nav_meta,
                    plan_ref=plan, step_kind_ref=step.kind, escape_now=escape_active,
                    inv_ref=inv, from_node_ref=step.from_node, to_node_ref=target_node,
                )
                if detail == "deadline_exceeded" or (not ok and skills._deadline_exceeded(hard_deadline)):
                    _abort_on_deadline(pre_state, pre_frame, used)
                    break
                post_state = session.sync_state()
                if ok and int(post_state.room_id) == room_id:
                    total_frames += used
                    _check_passive_item_pickups(used, post_state)
                    _append_step(
                        step_idx, step.kind, perc, step.from_node, target_node, True, used, detail,
                        step_t0=step_t0, energy_before=energy_before, retry_attempt=retry_n, nav_meta=nav_meta, inv_snapshot=inv,
                    )
                    previous_room, tracked_node = room_id, target_node
                else:
                    fail_d = "accidental_room_change" if (ok and int(post_state.room_id) != room_id) else detail
                    if not live_mode and step.kind == "intra_door" and fail_d == "step_time_cap" and step.from_node != target_node:
                        world.observe_execution_failure(room_id, target_node, target_node)
                    _fail_in_room(
                        step_idx, step.kind, perc, step.from_node, target_node, used,
                        fail_d,
                        step_t0=step_t0, energy_before=energy_before, retry_n=retry_n,
                        nav_meta=nav_meta, rollback=(pre_state, pre_frame), cur_node=current_node, inv_snapshot=inv,
                    )

        elif step.kind == "break_tube":
            target_node = step.to_node
            retry_n = world.failed_attempts.get((room_id, step.from_node, target_node), 0)
            # Above the intact glass ceiling (n4 -> row 20) aim at (128, 304);
            # from bottom-right door (n2) aim below the glass at (128, 432); inside tube aim at (128, 384).
            if target_node == 2 and int(state.samus_y) > 416:
                target_px = (128, 432)
            else:
                target_px = (128, 304) if int(state.samus_y) < 336 else (128, 384)
            nav_meta = {}
            nav_ok, nav_f, nav_detail = _nav(
                target_px, goal_kind="region", strat_names=step.strat_names, retry_n=retry_n, nav_meta=nav_meta,
                plan_ref=plan, step_kind_ref=step.kind, escape_now=escape_active,
            )
            if nav_detail == "deadline_exceeded" or (not nav_ok and skills._deadline_exceeded(hard_deadline)):
                _abort_on_deadline(pre_state, pre_frame, nav_f)
                break
            if not nav_ok or int(session.sync_state().room_id) != room_id:
                _fail_in_room(
                    step_idx, "break_tube", perc, step.from_node, target_node, nav_f,
                    "accidental_room_change" if nav_ok else nav_detail,
                    step_t0=step_t0, energy_before=energy_before, retry_n=retry_n,
                    nav_meta=nav_meta, rollback=(pre_state, pre_frame), cur_node=current_node, inv_snapshot=inv,
                )
            else:
                hook = getattr(skills, "break_maridia_tube", None)
                if callable(hook) and not live_mode:
                    brk_ok, brk_f, brk_detail = hook(session, deadline=hard_deadline)
                else:
                    brk_ok, brk_f, brk_detail = _break_maridia_tube(session, deadline=hard_deadline)
                used = nav_f + brk_f
                if brk_detail == "deadline_exceeded":
                    _abort_on_deadline(pre_state, pre_frame, used)
                    break
                if brk_ok:
                    total_frames += used
                    world.retry_failed_edges(room_id=room_id)
                    _check_passive_item_pickups(used, session.sync_state())
                    _append_step(
                        step_idx, "break_tube", perc, step.from_node, target_node, True, used, brk_detail,
                        step_t0=step_t0, energy_before=energy_before, retry_attempt=retry_n, nav_meta=nav_meta, inv_snapshot=inv,
                    )
                    previous_room, tracked_node = room_id, target_node
                else:
                    _fail_in_room(
                        step_idx, "break_tube", perc, step.from_node, target_node, used, brk_detail,
                        step_t0=step_t0, energy_before=energy_before, retry_n=retry_n,
                        nav_meta=nav_meta, rollback=(pre_state, pre_frame), cur_node=current_node,
                        charge_key=(target_node, target_node), inv_snapshot=inv,
                    )

        elif step.kind == "escape_ship":
            target_node = step.to_node
            retry_n = world.failed_attempts.get((room_id, step.from_node, target_node), 0)
            target_px = _SHIP_POS_PX if (room_id == ROOM_LANDING_SITE and target_node == _SHIP_NODE_ID) else _fallback_target_px(room_model, target_node)
            if target_px is None:
                _fail_in_room(step_idx, "escape_ship", perc, step.from_node, target_node, 0, "ship_position_missing",
                              step_t0=step_t0, energy_before=energy_before, retry_n=retry_n, cur_node=current_node, inv_snapshot=inv)
            else:
                nav_meta = {}
                nav_ok, nav_f, nav_detail = _nav(
                target_px, goal_kind="region", strat_names=step.strat_names, retry_n=retry_n, nav_meta=nav_meta,
                plan_ref=plan, step_kind_ref=step.kind, escape_now=escape_active,
            )
                if nav_detail == "deadline_exceeded" or (not nav_ok and skills._deadline_exceeded(hard_deadline)):
                    _abort_on_deadline(pre_state, pre_frame, nav_f)
                    break
                if not nav_ok:
                    _fail_in_room(step_idx, "escape_ship", perc, step.from_node, target_node, nav_f, nav_detail,
                                  step_t0=step_t0, energy_before=energy_before, retry_n=retry_n,
                                  nav_meta=nav_meta, rollback=(pre_state, pre_frame), cur_node=current_node, inv_snapshot=inv)
                else:
                    ok_end, end_f, end_detail = _board_escape_ship_and_credits(session, deadline=hard_deadline)
                    used = nav_f + end_f
                    if end_detail == "deadline_exceeded":
                        _abort_on_deadline(pre_state, pre_frame, used)
                        break
                    if ok_end:
                        total_frames += used
                        _append_step(
                            step_idx, "escape_ship", perc, step.from_node, target_node, True, used, end_detail,
                            step_t0=step_t0, energy_before=energy_before, retry_attempt=retry_n, nav_meta=nav_meta, inv_snapshot=inv,
                        )
                        previous_room, tracked_node = room_id, target_node
                        stopped_reason = "credits_reached"
                        break
                    _fail_in_room(step_idx, "escape_ship", perc, step.from_node, target_node, used, end_detail,
                                  step_t0=step_t0, energy_before=energy_before, retry_n=retry_n,
                                  nav_meta=nav_meta, rollback=(pre_state, pre_frame), cur_node=current_node, inv_snapshot=inv)

        elif step.kind in ("intra_refill", "utility"):
            target_node = step.to_node
            retry_n = world.failed_attempts.get((room_id, step.from_node, target_node), 0)
            target_px, station_kind = _resolve_refill_station_px(
                env, room_id, room_model, target_node, step.node_sub_type,
            )
            if target_px is None:
                _fail_in_room(step_idx, step.kind, perc, step.from_node, target_node, 0, "refill_position_missing",
                              step_t0=step_t0, energy_before=energy_before, retry_n=retry_n, cur_node=current_node, inv_snapshot=inv)
            else:
                nav_meta = {}
                nav_ok, nav_f, nav_detail = _nav(
                target_px, goal_kind="region", strat_names=step.strat_names, retry_n=retry_n, nav_meta=nav_meta,
                plan_ref=plan, step_kind_ref=step.kind, escape_now=escape_active,
            )
                if nav_detail == "deadline_exceeded" or (not nav_ok and skills._deadline_exceeded(hard_deadline)):
                    _abort_on_deadline(pre_state, pre_frame, nav_f)
                    break
                refill_ok, refill_f, refill_detail = True, 0, nav_detail
                if nav_ok and int(session.sync_state().room_id) != room_id:
                    nav_ok, refill_detail = False, "accidental_room_change"
                if nav_ok and step.kind == "intra_refill":
                    refill_ok, refill_f, refill_detail = skills.use_refill_station(
                        session, target_px, station_kind=station_kind, deadline=hard_deadline,
                    )
                    if refill_detail == "deadline_exceeded":
                        _abort_on_deadline(pre_state, pre_frame, nav_f + refill_f)
                        break
                used = nav_f + refill_f
                if nav_ok and refill_ok:
                    total_frames += used
                    if step.kind == "intra_refill":
                        world.observe_refill_used(room_id, target_node)
                    _check_passive_item_pickups(used, session.sync_state())
                    _append_step(
                        step_idx, step.kind, perc, step.from_node, target_node, True, used, refill_detail,
                        step_t0=step_t0, energy_before=energy_before, retry_attempt=retry_n, nav_meta=nav_meta, inv_snapshot=inv,
                    )
                    previous_room, tracked_node = room_id, target_node
                else:
                    _fail_in_room(
                        step_idx, step.kind, perc, step.from_node, target_node, used, refill_detail,
                        step_t0=step_t0, energy_before=energy_before, retry_n=retry_n,
                        nav_meta=nav_meta, rollback=(pre_state, pre_frame), cur_node=current_node,
                        charge_key=(target_node, target_node) if (nav_ok and step.kind == "intra_refill") else None,
                        inv_snapshot=inv,
                    )

        elif step.kind == "farm":
            target_node = step.to_node
            farm_resource = step.node_sub_type or "any"
            retry_n = world.farm_failures(room_id, target_node)
            farm_target_px = perc.door_positions_px.get(target_node) or _fallback_target_px(room_model, target_node)
            farm_sig = (
                int(room_id), int(target_node), int(pre_frame), int(energy_before),
                int(inv.missiles), int(inv.supers), int(inv.power_bombs),
            )
            if not live_mode and farm_sig in failed_farm_sigs:
                farm_ok, farm_f, farm_detail = False, 0, "no_resource_gained"
            else:
                farm_cap = time.monotonic() + 18.0
                farm_dl = min(hard_deadline, farm_cap) if hard_deadline is not None else farm_cap
                farm_ok, farm_f, farm_detail = skills.farm_kill(
                    session,
                    resource=farm_resource,
                    # Supers come one per drop: keep killing while the room still has foes.
                    target_gain=max(1, inv.max_supers - inv.supers) if farm_resource == "Super" else 1,
                    max_cycles=8 if farm_resource == "Super" else 4,
                    target_px=farm_target_px,
                    rom_path=resolved_rom,
                    jobs=jobs,
                    live_mode=live_mode,
                    deadline=farm_dl,
                )
                if farm_detail == "deadline_exceeded" and not skills._deadline_exceeded(hard_deadline):
                    farm_ok, farm_f, farm_detail = False, 0, "no_resource_gained"
            if farm_detail == "deadline_exceeded":
                _abort_on_deadline(pre_state, pre_frame, farm_f)
                break
            if farm_ok:
                total_frames += farm_f
                if farm_resource in ("Missile", "Super", "PowerBomb"):
                    world.reset_failures_on_inventory_gain([farm_resource], forgive_farms=False)
                _check_passive_item_pickups(farm_f, session.sync_state())
                _append_step(
                    step_idx, "farm", perc, step.from_node, target_node, True, farm_f, farm_detail,
                    step_t0=step_t0, energy_before=energy_before, retry_attempt=retry_n, inv_snapshot=inv,
                )
                previous_room, tracked_node = room_id, current_node
            else:
                if not live_mode and farm_detail == "no_resource_gained":
                    failed_farm_sigs.add(farm_sig)
                _fail_in_room(
                    step_idx, "farm", perc, step.from_node, target_node, farm_f, farm_detail,
                    step_t0=step_t0, energy_before=energy_before, retry_n=retry_n,
                    rollback=(pre_state, pre_frame), cur_node=current_node,
                    inv_snapshot=inv, farm_fail=True,
                )

        else:
            _fail_in_room(step_idx, step.kind, perc, step.from_node, step.to_node, 0,
                          f"unsupported_step_kind:{step.kind}", step_t0=step_t0,
                          energy_before=energy_before, cur_node=current_node, inv_snapshot=inv)

        if samus_died:
            if _try_auto_backtrack(
                "samus_died", cur_room_id=room_id, cur_energy=0,
            ):
                continue
            stopped_reason = "samus_died"
            break

        # No-progress & automatic backtrack detector (G6 / Stream Plan Step 4):
        # repeated failures, critical energy traps, or room-visit cycles with no world
        # progress rewind to an earlier checkpoint with an untried branch before stalling.
        if steps_log:
            last_step = steps_log[-1]
            cur_prog_sig = (
                len(world.collected_items),
                len(bosses_defeated_log),
                len(world.door_links),
                len(world.opened_doors),
                len(world.visited_rooms),
            )
            moved_room = last_step.dst_room_id is not None and last_step.dst_room_id != last_step.room_id
            gained_recovery = last_step.success and last_step.action_kind in ("intra_refill", "farm")
            if last_step.success and cur_prog_sig != last_progress_sig:
                if cur_prog_sig[:2] != last_progress_sig[:2]:
                    room_backtrack_hits.clear()
                no_progress_streak = 0
                no_progress_room = None
                consecutive_failures = 0
                last_progress_sig = cur_prog_sig
                visit_counts_since_progress.clear()
            elif last_step.success and (gained_recovery or moved_room):
                # Refills/farms reset failure streaks, but MUST NOT clear visit_counts_since_progress
                # or Ship-refill ping-pong loops (e.g. Seed 13 #75 12x Ship->0xCAF6->0xAC83) never trigger!
                no_progress_streak = 0
                no_progress_room = None
                consecutive_failures = 0
            elif not last_step.success and not effort.last_unsettled:
                consecutive_failures += 1
                if no_progress_room == last_step.room_id:
                    no_progress_streak += 1
                else:
                    no_progress_room = last_step.room_id
                    no_progress_streak = 1

                # Critical energy failure with no recovery plan (or repeated failed recovery/farm
                # at critical HP): backtrack to a healthier checkpoint to escape low-HP death spirals.
                cur_hp_after = int(session.state.health)
                if (
                    effective_auto_backtrack
                    and not escape_active
                    and cur_hp_after <= eff_crit_floor
                    and (not _is_recovery_plan(plan) or consecutive_failures >= 2)
                ):
                    crit_bans = (
                        [(last_step.room_id, last_step.from_node, last_step.to_node)]
                        if (last_step.from_node is not None and last_step.to_node is not None)
                        else []
                    )
                    if _try_auto_backtrack(
                        "critical_energy",
                        cur_room_id=last_step.room_id,
                        cur_energy=cur_hp_after,
                        extra_bans=crit_bans,
                        cur_inv=inv,
                    ):
                        continue

                # Repeated consecutive failures: fork from an earlier checkpoint with an untried branch.
                bt_thresh = max(1, int(backtrack_failure_streak))
                if effective_auto_backtrack and consecutive_failures >= bt_thresh:
                    recent_failed_edges = [
                        (s.room_id, s.from_node, s.to_node)
                        for s in steps_log[-consecutive_failures:]
                        if not s.success and s.action_kind != "farm" and s.from_node is not None and s.to_node is not None
                    ]
                    recent_failed_farms = [
                        (s.room_id, s.to_node)
                        for s in steps_log[-consecutive_failures:]
                        if not s.success and s.action_kind == "farm" and s.to_node is not None
                    ]
                    if _try_auto_backtrack(
                        "repeated_failures",
                        cur_room_id=last_step.room_id,
                        cur_energy=cur_hp_after,
                        extra_bans=recent_failed_edges,
                        extra_farm_bans=recent_failed_farms,
                        cur_inv=inv,
                    ):
                        continue

                if max_no_progress_failures > 0 and no_progress_streak >= max_no_progress_failures:
                    if last_step.from_node is not None and last_step.to_node is not None:
                        world.ban_edge(
                            last_step.room_id,
                            last_step.from_node,
                            last_step.to_node,
                            max_retries=max_retries,
                        )
                        if bg_planner is not None:
                            bg_planner._ready_plans.clear()
                        if log:
                            log(
                                f"[no-progress] banning 0x{last_step.room_id:04X}:n{last_step.from_node}->n{last_step.to_node} "
                                f"after {no_progress_streak} consecutive failures in {last_step.room_name}"
                            )
                    if no_progress_streak >= max_no_progress_failures * 2:
                        if _try_auto_backtrack(
                            "repeated_failures",
                            cur_room_id=last_step.room_id,
                            cur_energy=cur_hp_after,
                        ):
                            continue
                        if _escalate(
                            "no_progress_stalled",
                            lambda: _choose_plan(
                                world, room_id, current_node, inv,
                                boss_ready_set=boss_ready, need_ammo_flag=need_ammo, escape_flag=escape_active,
                            ),
                            inv_key=frozenset(inv.items),
                        ):
                            continue
                        stopped_reason = "no_progress_stalled"
                        break

            # Cycle detection: visiting the exact same (room, node, ammo-bucket) 3+ times
            # without any world progress triggers a backtrack out of the loop (including
            # Ship-refill ping-pong cycles where intra_refill succeeded without progress).
            if effective_auto_backtrack and not escape_active and last_step.success and moved_room:
                post_st_c = session.state
                visit_key = (
                    int(post_st_c.room_id),
                    int(tracked_node) if tracked_node is not None else -1,
                    int(post_st_c.power_bombs),
                    int(post_st_c.super_missiles),
                )
                visit_counts_since_progress[visit_key] = visit_counts_since_progress.get(visit_key, 0) + 1
                if visit_counts_since_progress[visit_key] >= 3:
                    cyc_bans = (
                        [(last_step.room_id, last_step.from_node, last_step.to_node)]
                        if (last_step.from_node is not None and last_step.to_node is not None)
                        else []
                    )
                    if _try_auto_backtrack(
                        "no_progress_cycle",
                        cur_room_id=int(post_st_c.room_id),
                        cur_energy=int(post_st_c.health),
                        extra_bans=cyc_bans,
                        cur_inv=inv,
                    ):
                        continue
                    if visit_counts_since_progress[visit_key] >= 4 and cyc_bans:
                        # No backtrack alternative left; ban the oscillating edge so planner
                        # either picks a remaining edge or terminates cleanly instead of spinning.
                        for rb_c, ub_c, vb_c in cyc_bans:
                            if not _is_refill_edge_target(logic, rb_c, vb_c):
                                world.ban_edge(rb_c, ub_c, vb_c, max_retries=max_retries)
                        if bg_planner is not None:
                            bg_planner._ready_plans.clear()

        if prog_path is not None:
            post_perc_p = perceive_room(env, logic, previous_room=previous_room, previous_door_ptr=previous_door_ptr)
            post_node_p = tracked_node if (tracked_node is not None and previous_room == post_perc_p.room_id) else post_perc_p.node_id
            _emit_progress(
                post_perc_p, post_node_p,
                InventorySnapshot.from_state(session.sync_state(), flags=post_perc_p.defeated_boss_flags),
                in_progress=True,
            )

    _bank()
    ledger.end(stopped_reason)
    if tape is not None:
        tape.close()
    # Final perception & frontier summary (avoid reading repurposed WRAM on credits screen).
    final_state = session.sync_state()
    if int(final_state.game_state) in (38, 39) or stopped_reason == "credits_reached":
        final_room_id = int(previous_room) if previous_room is not None else int(final_state.room_id)
        final_room_model = logic.by_snes_room_id(final_room_id)
        final_defeated = frozenset(
            meta.flag_name
            for rid, meta in combat_adapter.BOSS_ROOM_MAP.items()
            if combat_adapter.is_boss_defeated(env, rid)
        )
        final_perc = RoomPerception(
            room_id=final_room_id,
            room_name=final_room_model.name if final_room_model is not None else f"0x{final_room_id:04X}",
            node_id=tracked_node,
            samus_px=(int(final_state.samus_x), int(final_state.samus_y)),
            width_blocks=0,
            height_blocks=0,
            door_locks={},
            visible_items={},
            item_positions_px={},
            item_plm_slots={},
            door_positions_px={},
            defeated_boss_flags=final_defeated,
        )
        final_node = tracked_node
    else:
        final_perc = perceive_room(env, logic, previous_room=previous_room, previous_door_ptr=previous_door_ptr)
        final_node = tracked_node if (tracked_node is not None and previous_room == final_perc.room_id) else final_perc.node_id
        if final_node is not None:
            world.observe_room(final_perc.room_id, final_node, door_locks=final_perc.door_locks, visible_items=final_perc.visible_items)
    final_inv = InventorySnapshot.from_state(final_state, flags=final_perc.defeated_boss_flags)

    if save_graph_path is not None:
        out_path = Path(save_graph_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(world.to_dict(), indent=2) + "\n", encoding="utf-8")

    report = _build_report(final_perc, final_node, final_inv, stopped_reason)
    if bg_planner is not None:
        bg_planner.close()
    if bank is not None:
        bank.close()
    if prog_path is not None:
        payload = report.to_dict()
        payload["in_progress"], payload["active_goal"] = False, None
        _write_progress_file(prog_path, payload)
    return report


__all__ = [
    "MapRandoRunReport", "MapRandoSession", "ROOM_LANDING_SITE", "RoomPerception",
    "StepRecord", "boot_maprando_to_landing_site", "navigate_in_room", "perceive_room", "run_blind_maprando",
]
