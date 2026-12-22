"""Live Map Rando room perception, intra-room navigation, and blind exploration runner.

Bridges the offline sm-json-data logic engine (:mod:`super_metroid.maprando.logic`),
online world-graph explorer (:mod:`super_metroid.maprando.world`), and variable-loadout
boss adapter (:mod:`super_metroid.maprando.combat_adapter`) onto live fastcore ROM
execution with zero spoiler peeking.
"""

from __future__ import annotations

from contextlib import nullcontext
from dataclasses import asdict, dataclass, field
import inspect
import json
import math
import os
from pathlib import Path
import time
from typing import Any, Callable, Sequence

import numpy as np

from retro_harness.actions import buttons, idle_action
from retro_harness.env import read_state_bytes
from super_metroid import plm, ram
from super_metroid.combat.enemies.scan import list_enemies
from super_metroid.dev import common
from super_metroid.maprando import combat_adapter, reactive_nav, skills
from super_metroid.maprando.live import (
    LiveGuardEnv,
    LiveRestoreViolation,
    build_failure_diagnostic,
    estimate_beam_simulated_frames,
    is_live_guarded_env,
    run_live_recovery_maneuver,
    summarize_execution_costs,
)
from super_metroid.maprando.logic import InventorySnapshot, RoomLogicIndex
from super_metroid.maprando.spoiler_guide import SpoilerGuide
from super_metroid.maprando.tape import RouteTape
from super_metroid.maprando.world import BlindWorldGraph, ExecutionStats, ExplorationPlan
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

    # Only consider door_def_ptr if it actually belongs to THIS room (in Map Rando,
    # $7E:078D holds the *previous* room's outgoing door pointer!).
    ptr_node_id: int | None = None
    if room_model is not None and door_def_ptr and door_def_ptr != previous_door_ptr:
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
            if ptr_dist <= nearest_dist + 48.0:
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

    defeated_flags = frozenset(
        meta.flag_name
        for rid, meta in combat_adapter.BOSS_ROOM_MAP.items()
        if combat_adapter.is_boss_defeated(env, rid)
    )
    if (
        (ram.read_wram_u8(env, ram.ADDR_EVENT_FLAGS + 1) & 0x08)
        or (
            room_id == 0xCEFB
            and clipdata.height > 26
            and clipdata.width > 8
            and int(clipdata.clip[26, 8]) == 0
        )
    ):
        defeated_flags = defeated_flags | {"f_MaridiaTubeBroken"}

    mandatory_clear = getattr(combat_adapter, "MANDATORY_CLEAR_ROOMS", None)
    room_cleared_here = bool(
        isinstance(mandatory_clear, dict)
        and room_id in mandatory_clear
        and callable(getattr(combat_adapter, "is_room_cleared", None))
        and combat_adapter.is_room_cleared(env, room_id)
    )
    if room_cleared_here:
        defeated_flags = defeated_flags | {mandatory_clear[room_id]}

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
    """Wait out locked-control cutscenes (e.g. Landing Site ship exit where $0A42 == $E8CD)."""
    env = session.env
    if ram.read_wram_u16(env, _ADDR_SAMUS_INPUT_HANDLER) != _SAMUS_INPUT_LOCKED:
        return 0
    idle = idle_action()
    frames = 0
    for _ in range(max_frames):
        if skills._deadline_exceeded(deadline):
            break
        if ram.read_wram_u16(env, _ADDR_SAMUS_INPUT_HANDLER) == _SAMUS_INPUT_NORMAL:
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
) -> tuple[bool, int]:
    """Wait out a room transition until ordinary gameplay in a new room."""
    idle = idle_action()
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
            for _ in range(2):
                session.step(idle, "maprando_door_settle")
                frames += 1
            return True, frames
        if st.health <= 0 or st.dead:
            return False, frames
        session.step(idle, "maprando_door_wait")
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
    if is_final and goal_kind == "door":
        chords.extend(("R+B+X", "L+B+X"))
    chords = list(dict.fromkeys(chords))

    watch_list = list(beam.inventory_watch(needs_select=needs_select, needs_speed=caps.speed_booster, needs_spikes=True))
    if breakables or (is_final and goal_kind in ("door", "item")):
        watch_list.append((skills.ADDR_PROJECTILE_COUNT, 1))
    if (is_final and goal_kind == "door" and lock_color == "red" and cur_state.missiles > 0):
        watch_list.append((ram.ADDR_MISSILES, 1))
    if ((is_final and goal_kind == "door" and lock_color == "green") or leg.needs_super) and cur_state.super_missiles > 0:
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
    descending_leg = len(leg.guide) >= 2 and (leg.guide[-1][1] - leg.guide[0][1]) > 64
    need_footing = use_climbing or (needs_bomb and not descending_leg)
    max_drop = (64 if max_drop_override is None else max_drop_override) if need_footing else 0
    miss_cost, footing_quota = (30.0, 0.25) if use_climbing else ((20.0, 0.20) if needs_bomb else (0.0, 0.0))
    max_damage = max(1, cur_state.health - 20) if cur_state.health > 20 else max(1, cur_state.health - 1)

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
        width=width, tube=tube, max_damage=max_damage, max_frames=max_frames,
        jobs=jobs, watch=watch, reward=tuple(reward_list), need=need_list,
        max_drop=max_drop, miss_cost=miss_cost, footing_quota=footing_quota,
        segment_climbing=use_climbing, lookahead_segs=6, rom_path=rom_path,
        stall_depths=75 if (leg.needs_power_bomb or is_yellow_lock) else 45,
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


def _plan_guide_legs(
    clip: np.ndarray,
    bts: np.ndarray | None,
    start_px: tuple[int, int],
    target_px: tuple[int, int],
    caps: pathfind.InventoryCaps,
    *,
    max_arc_px: float = 900.0,
) -> list[pathfind.GuideLeg]:
    legs = pathfind.build_guide_legs(
        clip, start_px, target_px, bts=bts, caps=caps, goal_radius_px=24
    ) or pathfind.build_guide_legs(
        clip, start_px, target_px, bts=bts, caps=caps, goal_radius_px=24, allow_spikes=True
    )
    if not legs:
        return []
    return pathfind.split_long_guide_legs(
        clip, bts, legs, max_arc_px=max_arc_px, goal_radius_px=24, caps=caps
    )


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
            wj_goal, wj_goal_items, wj_goal_words, wj_shoot = None, 0, (), False
            if is_final and leg_goal_kind == "item":
                wj_goal, wj_goal_items, wj_goal_words = _item_goal_config(
                    env, ram.parse_env_state(env), item_plm_slot=item_plm_slot, item_name=item_name,
                )
                wj_shoot = _is_chozo_or_hidden_item(env, item_plm_slot) or leg.needs_shoot
            wj_mf = int(wj_budget * 1.25) if escalated else wj_budget
            _note_depth(wj_mf)
            wj_t0 = time.monotonic()
            wj_ok, wj_frames, _wj_detail = skills.climb_wall_jump_leg(
                session, leg.guide, leg_target_px,
                goal_kind=leg_goal_kind, goal=wj_goal, goal_items=wj_goal_items,
                goal_words=wj_goal_words, include_shoot=wj_shoot, overhead_blocks=overhead_blocks,
                rom_path=use_rom,
                width=min(max(int(width * 1.4), 220), 260) if escalated else max(width, 160),
                max_frames=wj_mf, jobs=jobs,
                stall_depths=75 if escalated else 55, simplify_eps=20.0 if escalated else 52.0,
                tube=128.0 if escalated else 96.0, max_drop=128 if escalated else 80,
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
                if is_final and leg_goal_kind == "door":
                    if nav_meta is not None:
                        nav_meta["tier"] = "walljump"
                    return True, total_frames, "ok", True
                continue
            all_legs_ok = False
            if _wj_detail == "deadline_exceeded" or skills._deadline_exceeded(deadline):
                fail_reason = "deadline_exceeded"
            else:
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
        spec = _mk_spec(leg, leg_target_px, is_final=is_final, gkind=leg_goal_kind, w=width, mf=leg_budget)
        hits = _run_beam_search(leg_snap, spec, keep=1, rom_path=use_rom, log=log, deadline=deadline, nav_meta=nav_meta)
        if not hits and skills._deadline_exceeded(deadline):
            all_legs_ok, fail_reason = False, "deadline_exceeded"
            break
        is_locked_door = (
            is_final
            and leg_goal_kind == "door"
            and lock_color in {"red", "green", "yellow", "gadora", "charge", "ice", "wave", "spazer", "plasma"}
        )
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
            hits = _run_beam_search(leg_snap, wide_spec, keep=1, rom_path=use_rom, log=log, deadline=deadline, nav_meta=nav_meta)
            if not hits and skills._deadline_exceeded(deadline):
                all_legs_ok, fail_reason = False, "deadline_exceeded"
                break
        if (
            not hits
            and is_locked_door
            and not skills._deadline_exceeded(deadline)
        ):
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
            ap_spec = _mk_spec(
                leg, approach_px, is_final=True, gkind="region", w=max(width, 160),
                mf=max_frames_per_leg, tube=96.0, slot=None, iname=None, lcolor=None,
                pad_override=32 if is_side_cap else 48, goal_y_override=ap_goal_y,
            )
            ap_hits = _run_beam_search(leg_snap, ap_spec, keep=1, rom_path=use_rom, log=log, deadline=deadline, nav_meta=nav_meta)
            if ap_hits and not skills._deadline_exceeded(deadline):
                total_frames += _replay_actions(
                    session, ap_hits[0].actions, f"maprando_lock_approach_{idx}",
                    start_room_id=start_room_id, nav_meta=nav_meta,
                )
                opened, open_f = skills.open_locked_door_at_cap(
                    session, cap_px, lock_color, door_direction=door_direction, deadline=deadline,
                )
                total_frames += open_f
                if opened and not skills._deadline_exceeded(deadline):
                    if use_reactive:
                        r_end = reactive_nav.run_reactive_nav(
                            session, target_px, goal_kind="door", lock_color="blue",
                            max_frames=240, restore_on_fail=True, capture_best_snapshot=False, deadline=deadline,
                        )
                        if r_end.reached:
                            total_frames += r_end.frames
                            if nav_meta is not None:
                                nav_meta["tier"] = "beam+unlock+reactive"
                                if r_end.last_in_room_px is not None:
                                    nav_meta["last_in_room_px"] = list(r_end.last_in_room_px)
                            return True, total_frames, "ok", True
                        _add_meta_cost(nav_meta, simulated_frames=r_end.frames, state_restores=1)
                    if not skills._deadline_exceeded(deadline):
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
                        hits = _run_beam_search(post_snap, post_spec, keep=1, rom_path=use_rom, log=log, deadline=deadline, nav_meta=nav_meta)
                if not hits:
                    _restore_snapshot(session, leg_snap, leg_frame, nav_meta=nav_meta)
        if not hits:
            all_legs_ok = False
            fail_reason = "deadline_exceeded" if skills._deadline_exceeded(deadline) else f"leg_{idx}_no_hit"
            break
        total_frames += _replay_actions(
            session, hits[0].actions, f"maprando_leg_{idx}", start_room_id=start_room_id, nav_meta=nav_meta,
        )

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
        merged_spec = _mk_spec(
            merged, target_px, is_final=True, gkind=("region" if is_elevator else goal_kind),
            w=max(width * 2, 280), mf=merged_budget, tube=96.0,
            max_drop_override=96, segment_climbing_override=merged.ascending, include_down_shoot=merged.needs_shoot,
        )
        hits = _run_beam_search(start_snap, merged_spec, keep=1, rom_path=use_rom, log=log, deadline=deadline, nav_meta=nav_meta)
        if hits:
            total_frames += _replay_actions(
                session, hits[0].actions, "maprando_merged", start_room_id=start_room_id, nav_meta=nav_meta,
            )
            all_legs_ok = True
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
            and caps.bombs
            and callable(getattr(skills, "_cross_spring_ball_maze", None))
        ):
            ok_sbm, used_sbm, _ = skills._cross_spring_ball_maze(session, deadline=deadline)
            return ("spring_ball_maze" if ok_sbm else ""), max(used_sbm, max(0, int(getattr(session, "frame", f0)) - f0))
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
                    if sw_bts_p == 0x47 or (caps.supers and int(st.super_missiles) >= 1):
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
                and int(st.samus_x) < 300
                and 600 <= int(st.samus_y) <= 675
                and target_px[0] >= 1150
                and target_px[1] <= 175
                and callable(getattr(skills, "spark_up_runway", None))
            ):
                used_sp = skills.spark_up_runway(
                    session, store_x=(1105, 1145), top_y=112, deadline=deadline, live_mode=True,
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
    if is_elevator:
        target_px = skills.elevator_boarding_position(env, target_px)

    if is_live:
        if nav_meta is not None:
            nav_meta["attempted_controller"] = "live_reactive"
        if not use_reactive:
            return _ret(False, pre_wait, "live_no_controller")
        if lock_color == "gray":
            return _ret(False, pre_wait, "live_gray_door_locked")

        committed = pre_wait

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
            3000
            if (clipdata.width >= 96 or clipdata.height >= 96)
            else (2400 if (clipdata.width >= 64 or clipdata.height >= 64) else 1400),
            max_frames_per_leg,
        )
        rres = reactive_nav.run_reactive_nav(
            session, target_px, goal_kind=goal_kind, lock_color=lock_color,
            item_plm_slot=item_plm_slot, item_name=item_name,
            is_elevator=is_elevator, elevator_dir=elevator_direction,
            max_frames=rx_max_frames, stall_frames=rx_stall,
            restore_on_fail=False, capture_best_snapshot=False, deadline=deadline,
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
                return _ret(False, committed, f"live_reactive:{rres2.reason}")

        return _ret(False, committed, f"live_reactive:{rres.reason}")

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
        max_arc_px=leg_max_arc,
    )
    approach, used = skills.prepare_room_approach(
        session, target_px, goal_kind=goal_kind, caps=caps,
        needs_bomb=any(leg.needs_bomb for leg in legs), deadline=deadline,
    )
    if used:
        pre_wait += used
        if nav_meta is not None:
            nav_meta["approach"] = approach
        if session.state.room_id != start_room_id:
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
            max_arc_px=leg_max_arc,
        )
    if not legs:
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
            retry_attempt=retry_attempt, deadline=t1_deadline, log=log, nav_meta=nav_meta,
        )

    if use_reactive and lock_color != "gray":
        rx_start_hp = int(ram.parse_env_state(env).health)
        rx_stall = 450 if (clipdata.width >= 48 or clipdata.height >= 48) else 135
        rx_max_frames = max(
            3000
            if (clipdata.width >= 96 or clipdata.height >= 96)
            else (2400 if (clipdata.width >= 64 or clipdata.height >= 64) else 1400),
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
                race_cap = time.monotonic() + 25.0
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

    all_legs_ok, completed_directly, fail_reason, total_frames = False, False, "", pre_wait

    if best_prefix is not None and not skills._deadline_exceeded(deadline):
        prefix_frames = _replay_actions(session, best_prefix, "maprando_reactive_prefix")
        if nav_meta is not None:
            nav_meta["handoff"] = True
            nav_meta["handoff_prefix_frames"] = prefix_frames
        h_state, h_clip = ram.parse_env_state(env), ram.read_room_clipdata(env)
        h_caps = pathfind.inventory_caps_from_state(h_state)
        h_legs = _plan_guide_legs(h_clip.clip, h_clip.bts, (h_state.samus_x, h_state.samus_y), target_px, h_caps)
        if h_legs:
            ok_h, f_h, err_h, done_h = _run_t1(h_legs, h_clip, h_caps)
            if ok_h:
                all_legs_ok, completed_directly, total_frames = True, done_h, pre_wait + prefix_frames + f_h
                if nav_meta is not None:
                    nav_meta["tier"] = f"handoff+{nav_meta.get('tier', 'tier1')}"
            else:
                fail_reason = err_h
                _restore_snapshot(session, initial_snapshot, initial_frame, nav_meta=nav_meta)
                if err_h == "deadline_exceeded" or "walljump_" in err_h:
                    return _ret(False, pre_wait + prefix_frames + f_h, err_h)

    if not all_legs_ok:
        if skills._deadline_exceeded(deadline):
            _restore_snapshot(session, initial_snapshot, initial_frame, nav_meta=nav_meta)
            return _ret(False, total_frames, "deadline_exceeded")
        ok_t1, f_t1, err_t1, done_t1 = _run_t1(legs, clipdata, caps)
        all_legs_ok, completed_directly, total_frames = ok_t1, done_t1, pre_wait + f_t1
        if not ok_t1:
            fail_reason = err_t1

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
            return False, used, f"escape_ship_error:{type(exc).__name__}"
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
    tmp_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp_path, path)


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
    low_energy_threshold: int = 40,
    max_retries: int = 2,
    spoiler_path: str | Path | None = None,
    live_mode: bool = False,
    log: Callable[[str], None] | None = None,
) -> MapRandoRunReport:
    """Run the blind Map Rando exploration loop on a live ROM with zero spoiler knowledge."""
    run_t0 = time.monotonic()
    hard_deadline: float | None = (run_t0 + max_seconds) if max_seconds > 0.0 else None
    resolved_rom = str(Path(rom_path).resolve())
    resolved_start = str(Path(start_state_path).resolve()) if start_state_path is not None else None
    prog_path = Path(progress_file) if progress_file is not None else None
    if (resume and tape_path is None) or (tape_path is not None and start_state_path is not None):
        raise ValueError("Tape recording requires power-on and resume requires a tape path")
    tape = RouteTape(Path(tape_path), Path(resolved_rom)) if tape_path is not None else None
    if tape is not None:
        if resume:
            tape.load()
        elif tape.path.exists():
            raise FileExistsError(tape.path)
    env = common.make_maprando_env(resolved_rom, skip_dsp=True)
    if tape is not None and resume:
        tape.replay(env)
    elif start_state_path is not None:
        env.reset()
        env.em.set_state(read_state_bytes(Path(start_state_path)))
    else:
        boot_maprando_to_landing_site(env, tape=tape)

    if live_mode:
        env = LiveGuardEnv(env)

    session = MapRandoSession(env, tape)
    saved = tape.checkpoint if tape is not None else {}
    total_frames = saved["total_frames"] if saved else _wait_samus_controllable(session, deadline=hard_deadline)
    logic = RoomLogicIndex.load_default()
    world = BlindWorldGraph.from_dict(saved["world"], logic) if saved else BlindWorldGraph(logic)
    guide = SpoilerGuide.from_file(spoiler_path, logic) if spoiler_path is not None else None
    if guide is not None:
        guide.seed_world(world)

    previous_room, previous_door_ptr, tracked_node = saved.get("location", (None, None, None))
    steps_log = [StepRecord(**step) for step in saved.get("steps", ())]
    execution_stats = ExecutionStats.from_steps([asdict(s) for s in steps_log]) if steps_log else ExecutionStats()
    world.execution_stats = execution_stats
    if guide is not None:
        guide.execution_stats = execution_stats
    items_collected_log = saved.get("items", [])
    bosses_defeated_log = saved.get("bosses", [])
    stopped_reason = "max_steps_reached"
    samus_died = False
    saved_steps = len(steps_log) if saved else -1
    farm_attempts: dict[tuple[int, int], int] = {}
    farm_hop_attempts: dict[tuple[int, int, int], int] = {}

    def _io_suspend() -> Any:
        return env.suspend_timing() if isinstance(env, LiveGuardEnv) else nullcontext()

    def _bank() -> None:
        nonlocal saved_steps
        if tape is not None and saved_steps != len(steps_log):
            if len(tape.frames) != session.frame:
                raise RuntimeError("Committed inputs do not match the session frame count")
            with _io_suspend():
                tape.save(env, {
                    "world": world.to_dict(), "location": [previous_room, previous_door_ptr, tracked_node],
                    "steps": [asdict(step) for step in steps_log], "total_frames": total_frames,
                    "items": items_collected_log, "bosses": bosses_defeated_log,
                }, save_fork_checkpoint=True)
            saved_steps = len(steps_log)

    def _build_report(cur_perc: RoomPerception, cur_node: int | None, cur_inv: InventorySnapshot, stop_reason: str) -> MapRandoRunReport:
        return MapRandoRunReport(
            rom_path=resolved_rom, start_state_path=resolved_start, steps_requested=max_steps,
            steps_executed=len(steps_log), total_frames=total_frames, rooms_visited=sorted(world.visited_rooms),
            doors_discovered=len(world.door_links), items_collected=items_collected_log,
            bosses_defeated=bosses_defeated_log, final_room_id=cur_perc.room_id, final_room_name=cur_perc.room_name,
            final_node_id=cur_node, final_inventory=_inventory_summary(cur_inv), stopped_reason=stop_reason,
            steps=steps_log, frontier=world.frontier_summary(cur_inv),
            live_mode=live_mode, execution_summary=summarize_execution_costs(steps_log, live_mode=live_mode),
            execution_stats=execution_stats.to_dict(),
        )

    def _emit_progress(
        cur_perc: RoomPerception, cur_node: int | None, cur_inv: InventorySnapshot, *,
        in_progress: bool, active_goal: dict[str, Any] | None = None, stop_reason: str | None = None,
    ) -> None:
        if prog_path is None:
            return
        with _io_suspend():
            rep = _build_report(cur_perc, cur_node, cur_inv, stop_reason or ("in_progress" if in_progress else stopped_reason))
            payload = rep.to_dict()
            payload["in_progress"], payload["active_goal"] = in_progress, active_goal
            _write_progress_file(prog_path, payload)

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
            ).to_dict()
        execution_stats.record_step(
            perc_obj.room_id,
            from_node,
            to_node,
            success=success,
            search_wall_s=search_wall_s,
            controller_wall_s=controller_wall_s,
            unrecoverable=(not success) and (not total_rec_ok),
        )
        steps_log.append(StepRecord(
            step_index=step_index, action_kind=action_kind, room_id=perc_obj.room_id, room_name=perc_obj.room_name,
            from_node=from_node, to_node=to_node, success=success, frames=frames, detail=detail,
            dst_room_id=dst_room_id, dst_room_name=dst_room_name, dst_node=dst_node, item_collected=item_collected,
            nav_tier=nav_tier,
            reactive_stop=str(meta_copy["reactive_stop"]) if meta_copy and "reactive_stop" in meta_copy else None,
            observed_exit_node=observed_exit_node, wall_s=wall_s,
            energy_before=energy_before, energy_after=int(session.state.health),
            retry_attempt=retry_attempt, nav_meta=meta_copy,
            controller_wall_s=controller_wall_s, search_wall_s=search_wall_s,
            simulated_frames=simulated_frames, state_restores=state_restores,
            recovery_attempts=total_rec_att, recovery_succeeded=total_rec_ok,
            max_frame_stall_ms=max_stall_ms, failure_diagnostic=diag_dict,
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
    ) -> tuple[int, int, bool]:
        """Re-perceive Samus's real live room/node without rewinding and record edge failure."""
        nonlocal total_frames, previous_room, previous_door_ptr, tracked_node, samus_died
        actual_frames = max(frames, max(0, session.frame - pre_frame0))
        total_frames += actual_frames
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
                        play_live(session, rid, rom_path=resolved_rom)
                    elif rid == combat_adapter.ROOM_MOTHER_BRAIN:
                        combat_adapter.play_mother_brain_maprando(session, max_frames=24_000)
                    else:
                        rd = combat_adapter.boss_readiness(rid, session.state)
                        if rd.strategy in (
                            "bomb_torizo_clean",
                            "spore_spawn_clean",
                            "draygon_grapple",
                            "crocomire_push",
                        ):
                            combat_adapter.play_boss_adaptive(session, rid, rom_path=resolved_rom)
                        else:
                            combat_adapter.play_generic_boss_fight(session, rid, rom_path=resolved_rom)
                else:
                    combat_adapter.play_boss_adaptive(session, rid, rom_path=resolved_rom)
            finally:
                session.step = orig_step
            used = max(0, session.frame - b_frame0)
            if combat_adapter.is_boss_defeated(env, rid):
                total_frames += used
                bosses_defeated_log.append(meta.boss_id)
                world.reset_failures_on_inventory_gain()
                post_state = session.sync_state()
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
                        dst_node=dst_node, observed_exit_node=observed_exit, inv_snapshot=cur_inv,
                    )
                    previous_room, previous_door_ptr, tracked_node = rid, int(post_state.door_def_ptr), dst_node
                else:
                    _append_step(step_idx, "boss", perc_obj, cur_node, cur_node, True, used, f"defeated_{meta.boss_id}",
                                 step_t0=step_t0, energy_before=energy_before, retry_attempt=retry_n,
                                 nav_meta=boss_meta, inv_snapshot=cur_inv)
                    previous_room, tracked_node = rid, cur_node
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

    def _nav(target_px: tuple[int, int], *, goal_kind: str, strat_names: Sequence[str], retry_n: int, nav_meta: dict[str, Any], **extra: Any) -> tuple[bool, int, str]:
        rm = logic.by_snes_room_id(int(session.state.room_id))
        in_water_room = rm is not None and any(getattr(nd, "physics", "") == "water" for nd in rm.nodes.values())
        return navigate_in_room(
            session, target_px, goal_kind=goal_kind, rom_path=resolved_rom, width=search_width, jobs=jobs,
            use_reactive=use_reactive, strat_names=strat_names, retry_attempt=retry_n,
            low_energy_threshold=low_energy_threshold, water_room=in_water_room, live_mode=live_mode,
            deadline=hard_deadline, nav_meta=nav_meta, log=log, **extra,
        )

    def _fail_in_room(
        step_idx: int, action_kind: str, perc_obj: RoomPerception, from_n: int, to_n: int, frames: int, detail: str, *,
        step_t0: float, energy_before: int, retry_n: int = 0, nav_meta: dict[str, Any] | None = None,
        rollback: tuple[bytes | None, int] | None = None, cur_node: int | None = None,
        charge_key: tuple[int, int] | None = None, inv_snapshot: InventorySnapshot | None = None,
    ) -> None:
        nonlocal previous_room, tracked_node
        meta_ref = nav_meta if nav_meta is not None else {}
        if live_mode:
            pre_f0 = rollback[1] if rollback is not None else session.frame
            actual_f, rec_att, rec_ok = _live_recover_after_failure(
                perc_obj, from_n, to_n, frames=frames, pre_frame0=pre_f0, charge_key=charge_key,
            )
            _append_step(
                step_idx, action_kind, perc_obj, from_n, to_n, False, actual_f, detail,
                step_t0=step_t0, energy_before=energy_before, retry_attempt=retry_n, nav_meta=meta_ref or None,
                recovery_attempts=rec_att, recovery_succeeded=rec_ok, inv_snapshot=inv_snapshot,
            )
            return
        if rollback is not None and rollback[0] is not None:
            _restore_snapshot(session, rollback[0], rollback[1], nav_meta=meta_ref)
        u, v = charge_key if charge_key is not None else (from_n, to_n)
        world.observe_execution_failure(perc_obj.room_id, u, v)
        _append_step(step_idx, action_kind, perc_obj, from_n, to_n, False, frames, detail,
                     step_t0=step_t0, energy_before=energy_before, retry_attempt=retry_n,
                     nav_meta=meta_ref or None, inv_snapshot=inv_snapshot)
        previous_room, tracked_node = perc_obj.room_id, (cur_node if cur_node is not None else from_n)

    for step_idx in range(len(steps_log) + 1, max_steps + 1):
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
        if (
            room_id in combat_adapter.BOSS_ROOM_MAP
            and not combat_adapter.is_boss_defeated(env, room_id)
            and (bt_ready_to_wake or (room_id != combat_adapter.ROOM_BOMB_TORIZO and combat_adapter.boss_readiness(room_id, state).ready))
            and world.failed_attempts.get((room_id, current_node, current_node), 0) == 0
        ):
            defeated = _run_boss_step(step_idx, perc, current_node, inv, step_t0, energy_before)
            if defeated and room_id == combat_adapter.ROOM_MOTHER_BRAIN and log:
                log(f"[step {step_idx}/{max_steps}] Mother Brain defeated — entering Zebes escape toward Landing Site Ship")
            _emit_progress(perc, tracked_node, InventorySnapshot.from_state(session.state, flags=perc.defeated_boss_flags), in_progress=True)
            continue

        # Auto-clear mandatory kill rooms (Pit, Baby Kraid, Metal Pirates, Plasma, Metroid 1-4)
        # when gray doors are locked so world.py sees unlocked blue doors instead of deadlocking.
        mandatory_rooms = getattr(combat_adapter, "MANDATORY_CLEAR_ROOMS", ())
        live_clear_blocked = live_mode and (
            room_id == combat_adapter.ROOM_PLASMA
            or (room_id == combat_adapter.ROOM_METAL_PIRATES and session.frames is None)
        )
        if (
            room_id in mandatory_rooms
            and not live_clear_blocked
            and callable(getattr(combat_adapter, "is_room_cleared", None))
            and callable(getattr(combat_adapter, "play_room_clear_combat", None))
            and any(color == "gray" for color in perc.door_locks.values())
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
                if combat_adapter.is_room_cleared(env, room_id):
                    total_frames += used
                    world.reset_failures_on_inventory_gain()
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

        escape_active = _is_escape_active(env, state, perc.defeated_boss_flags)
        boss_ready = combat_adapter.ready_boss_rooms(state, perc.defeated_boss_flags)
        need_ammo = _need_ammo_refill(inv)
        if guide is not None:
            plan: ExplorationPlan | None = guide.choose_next_goal(
                world, room_id, current_node, inv,
                boss_ready_rooms=boss_ready, max_retries=max_retries,
                low_energy_threshold=low_energy_threshold, need_ammo_refill=need_ammo,
                escape_active=escape_active, execution_stats=execution_stats,
            ) or guide.choose_next_goal(
                world, room_id, current_node, inv,
                boss_ready_rooms=boss_ready, require_safe_return=False, max_retries=max_retries,
                low_energy_threshold=low_energy_threshold, need_ammo_refill=need_ammo,
                escape_active=escape_active, execution_stats=execution_stats,
            )
        else:
            plan = world.choose_next_goal(
                room_id, current_node, inv,
                boss_ready_rooms=boss_ready, max_retries=max_retries,
                low_energy_threshold=low_energy_threshold, need_ammo_refill=need_ammo,
                escape_active=escape_active, execution_stats=execution_stats,
            ) or world.choose_next_goal(
                room_id, current_node, inv,
                boss_ready_rooms=boss_ready, require_safe_return=False, max_retries=max_retries,
                low_energy_threshold=low_energy_threshold, need_ammo_refill=need_ammo,
                escape_active=escape_active, execution_stats=execution_stats,
            )
        if plan is None and not escape_active and not need_ammo and (
            (inv.max_missiles > 0 and inv.missiles < inv.max_missiles)
            or (inv.max_supers > 0 and inv.supers < inv.max_supers)
            or (inv.max_power_bombs > 0 and inv.power_bombs < inv.max_power_bombs)
        ):
            if guide is not None:
                plan = guide.choose_next_goal(
                    world, room_id, current_node, inv,
                    boss_ready_rooms=boss_ready, max_retries=max_retries,
                    low_energy_threshold=low_energy_threshold, need_ammo_refill=True,
                    escape_active=False, execution_stats=execution_stats,
                )
            else:
                plan = world.choose_next_goal(
                    room_id, current_node, inv,
                    boss_ready_rooms=boss_ready, max_retries=max_retries,
                    low_energy_threshold=low_energy_threshold, need_ammo_refill=True,
                    escape_active=False, execution_stats=execution_stats,
                )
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
                            world.reset_failures_on_inventory_gain(gained_ammo)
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
                            world.reset_failures_on_inventory_gain(gained_ammo)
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
            stopped_reason = "no_reachable_goals"
            break

        step = plan.steps[0]
        next_step = plan.steps[1] if len(plan.steps) >= 2 else None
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
        room_model = logic.by_snes_room_id(room_id)
        collapse_cross = (
            step.kind == "intra_door"
            and next_step is not None
            and next_step.kind == "cross_door"
            and next_step.room_id == step.room_id
            and next_step.from_node == step.to_node
            and _is_traversable_door(room_model, step.to_node, perc)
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
                    nav_meta=nav_meta, item_plm_slot=slot, item_name=item_name,
                )
                if detail == "deadline_exceeded" or (not ok and skills._deadline_exceeded(hard_deadline)):
                    _abort_on_deadline(pre_state, pre_frame, used)
                    break
                if ok and _verify_step_item_collected(env, session.sync_state(), item_base):
                    total_frames += used
                    world.observe_item_collected(room_id, target_node, item_name)
                    world.reset_failures_on_inventory_gain()
                    items_collected_log.append({
                        "room_id": room_id, "room_hex": f"0x{room_id:04X}",
                        "room_name": perc.room_name, "node_id": target_node,
                        "item": item_name, "frames": used,
                    })
                    _append_step(
                        step_idx, "intra_item", perc, step.from_node, target_node, True, used, detail,
                        step_t0=step_t0, energy_before=energy_before, retry_attempt=retry_n,
                        nav_meta=nav_meta, item_collected=item_name, inv_snapshot=inv,
                    )
                    previous_room, tracked_node = room_id, target_node
                else:
                    _fail_in_room(
                        step_idx, "intra_item", perc, step.from_node, target_node, used,
                        "item_not_collected" if ok else detail, step_t0=step_t0, energy_before=energy_before,
                        retry_n=retry_n, nav_meta=nav_meta, rollback=(pre_state, pre_frame), cur_node=current_node,
                        inv_snapshot=inv,
                    )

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
                ok, used, detail = _nav(
                    target_px, goal_kind="door", strat_names=step.strat_names, retry_n=retry_n, nav_meta=nav_meta,
                    lock_color=lock_color, is_elevator=is_elevator, elevator_direction=el_dir, door_direction=door_dir,
                )
                used += clear_frames
                if detail == "deadline_exceeded" or (not ok and skills._deadline_exceeded(hard_deadline)):
                    _abort_on_deadline(pre_state, pre_frame, used)
                    break
                if ok:
                    arrival = perceive_room(env, logic, previous_room=room_id, previous_door_ptr=prev_ptr)
                    dst_room = arrival.room_id
                    if dst_room == room_id:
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
                        if is_wrong_exit:
                            world.observe_execution_failure(room_id, step.from_node, src_door_node)
                            if step.from_node != src_door_node:
                                world.observe_execution_failure(room_id, src_door_node, src_door_node)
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
                        detail in ("door_transition_timeout", "wrong_door", "wrong_exit")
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
                ok, used, detail = _nav(target_px, goal_kind="region", strat_names=step.strat_names, retry_n=retry_n, nav_meta=nav_meta)
                if detail == "deadline_exceeded" or (not ok and skills._deadline_exceeded(hard_deadline)):
                    _abort_on_deadline(pre_state, pre_frame, used)
                    break
                post_state = session.sync_state()
                if ok and int(post_state.room_id) == room_id:
                    total_frames += used
                    _append_step(
                        step_idx, step.kind, perc, step.from_node, target_node, True, used, detail,
                        step_t0=step_t0, energy_before=energy_before, retry_attempt=retry_n, nav_meta=nav_meta, inv_snapshot=inv,
                    )
                    previous_room, tracked_node = room_id, target_node
                else:
                    _fail_in_room(
                        step_idx, step.kind, perc, step.from_node, target_node, used,
                        "accidental_room_change" if (ok and int(post_state.room_id) != room_id) else detail,
                        step_t0=step_t0, energy_before=energy_before, retry_n=retry_n,
                        nav_meta=nav_meta, rollback=(pre_state, pre_frame), cur_node=current_node, inv_snapshot=inv,
                    )

        elif step.kind == "break_tube":
            target_node = step.to_node
            retry_n = world.failed_attempts.get((room_id, step.from_node, target_node), 0)
            # Above the intact glass ceiling (n4 -> row 20) aim at (128, 304); inside tube aim at (128, 384).
            target_px = (128, 304) if int(state.samus_y) < 336 else (128, 384)
            nav_meta = {}
            nav_ok, nav_f, nav_detail = _nav(target_px, goal_kind="region", strat_names=step.strat_names, retry_n=retry_n, nav_meta=nav_meta)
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
                    world.reset_failures_on_inventory_gain()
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
                nav_ok, nav_f, nav_detail = _nav(target_px, goal_kind="region", strat_names=step.strat_names, retry_n=retry_n, nav_meta=nav_meta)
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
                nav_ok, nav_f, nav_detail = _nav(target_px, goal_kind="region", strat_names=step.strat_names, retry_n=retry_n, nav_meta=nav_meta)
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

        else:
            _fail_in_room(step_idx, step.kind, perc, step.from_node, step.to_node, 0,
                          f"unsupported_step_kind:{step.kind}", step_t0=step_t0,
                          energy_before=energy_before, cur_node=current_node, inv_snapshot=inv)

        if samus_died:
            stopped_reason = "samus_died"
            break

        if prog_path is not None:
            post_perc_p = perceive_room(env, logic, previous_room=previous_room, previous_door_ptr=previous_door_ptr)
            post_node_p = tracked_node if (tracked_node is not None and previous_room == post_perc_p.room_id) else post_perc_p.node_id
            _emit_progress(
                post_perc_p, post_node_p,
                InventorySnapshot.from_state(session.sync_state(), flags=post_perc_p.defeated_boss_flags),
                in_progress=True,
            )

    _bank()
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
    if prog_path is not None:
        payload = report.to_dict()
        payload["in_progress"], payload["active_goal"] = False, None
        _write_progress_file(prog_path, payload)
    return report


__all__ = [
    "MapRandoRunReport", "MapRandoSession", "ROOM_LANDING_SITE", "RoomPerception",
    "StepRecord", "boot_maprando_to_landing_site", "navigate_in_room", "perceive_room", "run_blind_maprando",
]
