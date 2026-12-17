"""Live Map Rando room perception, intra-room navigation, and blind exploration runner.

Bridges the offline sm-json-data logic engine (:mod:`super_metroid.maprando.logic`),
online world-graph explorer (:mod:`super_metroid.maprando.world`), and variable-loadout
boss adapter (:mod:`super_metroid.maprando.combat_adapter`) onto live fastcore ROM
execution with zero spoiler peeking.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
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
from super_metroid.maprando.logic import InventorySnapshot, RoomLogicIndex
from super_metroid.maprando.tape import RouteTape
from super_metroid.maprando.world import BlindWorldGraph, ExplorationPlan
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

    def sync_state(self) -> ram.SuperMetroidState:
        """Re-read WRAM into ``self.state`` (e.g. after restoring a snapshot)."""
        data = getattr(self.env, "data", None)
        if data is not None and hasattr(data, "update_ram"):
            data.update_ram()
        self.state = ram.parse_env_state(self.env, frame=self.frame)
        return self.state

    def step(self, action: np.ndarray, reason: str = "") -> ram.SuperMetroidState:
        _ = reason
        self.env.step(action)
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

    def to_dict(self) -> dict[str, Any]:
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

    door_targets_blk = logic.door_targets_from_clip(room_id, clipdata.clip, clipdata.bts)
    door_positions_px: dict[int, tuple[int, int]] = {
        nid: (bx * 16 + 8, by * 16 + 8) for nid, (bx, by) in door_targets_blk.items()
    }
    for nid, door_px in door_positions_px.items():
        if skills.is_elevator_node(room_model, nid):
            door_positions_px[nid] = skills.elevator_boarding_position(env, door_px)

    door_locks: dict[int, str] = {}
    door_cap_blocks: dict[int, tuple[int, int]] = {}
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
            continue
        color = _resolve_beam_door_color(d, ram_buf) if d.color == "beam" else d.color
        if color == "gray":
            boss_done = room_id in combat_adapter.BOSS_ROOM_MAP and combat_adapter.is_boss_defeated(env, room_id)
            bt_open = (
                d.plm_id == 0xBAF4
                and 0 <= d.by < clipdata.height
                and 0 <= d.bx < clipdata.width
                and int(clipdata.clip[d.by, d.bx]) == 0x0
            )
            if boss_done or bt_open:
                door_locks[nid] = "blue"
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
) -> beam.BeamSpec:
    cur_state = ram.parse_env_state(env)
    breakables, needs_down, needs_up = _trace_leg_breakables(clipdata.clip, clipdata.bts, leg.guide)
    if include_down_shoot:
        needs_down = True

    is_yellow_lock = is_final and goal_kind == "door" and lock_color == "yellow"
    is_ammo_lock = is_final and goal_kind == "door" and lock_color in {"red", "green", "yellow"}
    needs_select = bool(is_ammo_lock or leg.needs_super or leg.needs_power_bomb)
    needs_morph = bool(leg.needs_morph or leg.needs_bomb or is_yellow_lock or leg.needs_power_bomb)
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
    if is_final and goal_kind == "door":
        if lock_color == "red" and cur_state.missiles > 0:
            watch_list.append((ram.ADDR_MISSILES, 1))
        elif lock_color == "green" and cur_state.super_missiles > 0:
            watch_list.append((ram.ADDR_SUPER_MISSILES, 1))
        elif lock_color == "yellow" and cur_state.power_bombs > 0:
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

    use_climbing = leg.ascending if segment_climbing_override is None else segment_climbing_override
    need_footing = use_climbing or needs_bomb
    max_drop = (64 if max_drop_override is None else max_drop_override) if need_footing else 0
    miss_cost, footing_quota = (30.0, 0.25) if use_climbing else ((20.0, 0.20) if needs_bomb else (0.0, 0.0))
    max_damage = max(1, cur_state.health - 20) if cur_state.health > 20 else max(1, cur_state.health - 1)

    return beam.BeamSpec(
        room=start_room_id, guide=leg.guide, chords=tuple(chords),
        goal_x=(gx - pad, gx + pad), goal_y=(gy - pad, gy + pad),
        goal=goal, goal_items=goal_items, goal_words=goal_words,
        width=width, tube=tube, max_damage=max_damage, max_frames=max_frames,
        jobs=jobs, watch=watch, reward=tuple(reward_list),
        max_drop=max_drop, miss_cost=miss_cost, footing_quota=footing_quota,
        segment_climbing=use_climbing, lookahead_segs=6, rom_path=rom_path, stall_depths=45,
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


def _restore_snapshot(session: Any, blob: bytes, frame: int | None = None) -> None:
    session.env.em.set_state(blob)
    if frame is not None:
        session.frame = frame
        rec = getattr(session, "frames", None)
        if isinstance(rec, list) and len(rec) > frame:
            del rec[frame:]
    if hasattr(session, "sync_state"):
        session.sync_state()
    else:
        session.state = ram.parse_env_state(session.env, frame=int(getattr(session, "frame", 0)))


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
) -> list[pathfind.GuideLeg]:
    legs = pathfind.build_guide_legs(
        clip, start_px, target_px, bts=bts, caps=caps, goal_radius_px=24
    ) or pathfind.build_guide_legs(
        clip, start_px, target_px, bts=bts, caps=caps, goal_radius_px=24, allow_spikes=True
    )
    if not legs:
        return []
    return pathfind.split_long_guide_legs(
        clip, bts, legs, max_arc_px=1300.0, goal_radius_px=24, caps=caps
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
    dl_kw = skills._deadline_kwargs(beam.beam_search, deadline)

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
            if nav_meta is not None:
                nav_meta["wj_detail"] = _wj_detail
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

        leg_budget = min(max_frames_per_leg, max(240, int(leg_arc * 0.85)))
        leg_snap, leg_frame = env.em.get_state(), int(getattr(session, "frame", 0))
        _note_depth(leg_budget)
        spec = _mk_spec(leg, leg_target_px, is_final=is_final, gkind=leg_goal_kind, w=width, mf=leg_budget)
        hits = beam.beam_search(leg_snap, spec, keep=1, rom_path=use_rom, log=log, **dl_kw)
        if not hits and skills._deadline_exceeded(deadline):
            all_legs_ok, fail_reason = False, "deadline_exceeded"
            break
        if not hits:
            wide_budget = min(int(leg_budget * 1.3), max_frames_per_leg)
            _note_depth(wide_budget)
            wide_spec = _mk_spec(
                leg, leg_target_px, is_final=is_final, gkind=leg_goal_kind,
                w=min(max(int(width * 1.5), 180), 240), mf=wide_budget, tube=96.0,
                max_drop_override=96 if leg.ascending else 0, include_down_shoot=not leg.ascending,
            )
            hits = beam.beam_search(leg_snap, wide_spec, keep=1, rom_path=use_rom, log=log, **dl_kw)
            if not hits and skills._deadline_exceeded(deadline):
                all_legs_ok, fail_reason = False, "deadline_exceeded"
                break
        if (
            not hits
            and is_final
            and leg_goal_kind == "door"
            and lock_color in {"red", "green", "yellow", "gadora", "charge", "ice", "wave", "spazer", "plasma"}
            and not skills._deadline_exceeded(deadline)
        ):
            cap_blk = _find_nearby_door_cap_block(env, target_px)
            cap_px = (cap_blk[0] * 16 + 8, cap_blk[1] * 16 + 8) if cap_blk is not None else target_px
            ap_spec = _mk_spec(
                leg, cap_px, is_final=True, gkind="region", w=max(width, 160),
                mf=max_frames_per_leg, tube=96.0, slot=None, iname=None, lcolor=None,
            )
            ap_hits = beam.beam_search(leg_snap, ap_spec, keep=1, rom_path=use_rom, log=log, **dl_kw)
            if ap_hits and not skills._deadline_exceeded(deadline):
                total_frames += _replay_actions(
                    session, ap_hits[0].actions, f"maprando_lock_approach_{idx}",
                    start_room_id=start_room_id, nav_meta=nav_meta,
                )
                opened, open_f = skills.open_locked_door_at_cap(session, cap_px, lock_color, deadline=deadline)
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
                        hits = beam.beam_search(post_snap, post_spec, keep=1, rom_path=use_rom, log=log, **dl_kw)
                if not hits:
                    _restore_snapshot(session, leg_snap, leg_frame)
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
        _restore_snapshot(session, start_snap, start_frame)
        total_frames = 0
        merged = _merge_guide_legs(legs)
        merged_budget = min(2400, max_frames_per_leg * len(legs))
        _note_depth(merged_budget)
        merged_spec = _mk_spec(
            merged, target_px, is_final=True, gkind=("region" if is_elevator else goal_kind),
            w=max(width * 2, 280), mf=merged_budget, tube=96.0,
            max_drop_override=96, segment_climbing_override=merged.ascending, include_down_shoot=merged.needs_shoot,
        )
        hits = beam.beam_search(start_snap, merged_spec, keep=1, rom_path=use_rom, log=log, **dl_kw)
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
    strat_names: Sequence[str] = (),
    retry_attempt: int = 0,
    deadline: float | None = None,
    nav_meta: dict[str, Any] | None = None,
    log: Callable[[str], None] | None = None,
) -> tuple[bool, int, str]:
    """Navigate Samus inside the current room to ``target_px`` using hybrid NN + physics skills + beam search."""
    nav_t0 = time.monotonic()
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
    if (
        start_room_id == 0xD5A7 and goal_kind == "door" and target_px[1] <= 16
        and start_state.samus_y >= 500 and caps.gravity and caps.space_jump
    ):
        snapshot, frame = env.em.get_state(), session.frame
        ok, approach_frames, _ = navigate_in_room(
            session, (target_px[0], target_px[1] + 60), goal_kind="region", rom_path=use_rom,
            width=width, jobs=jobs, use_reactive=use_reactive, deadline=deadline, log=log,
        )
        if ok:
            hatch_frames = skills.search_ceiling_hatch(
                session, target_px, rom_path=use_rom, jobs=jobs, deadline=deadline, log=log,
            )
            if hatch_frames:
                if nav_meta is not None:
                    nav_meta["tier"] = "ceiling_hatch"
                return _ret(True, pre_wait + approach_frames + hatch_frames, "ok")
        _restore_snapshot(session, snapshot, frame)
        if skills._deadline_exceeded(deadline):
            return _ret(False, pre_wait, "deadline_exceeded")
    clipdata = ram.read_room_clipdata(env)
    legs = _plan_guide_legs(
        clipdata.clip, clipdata.bts, (start_state.samus_x, start_state.samus_y), target_px, caps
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
            if nav_meta is not None:
                nav_meta["tier"] = approach
            return _ret(True, pre_wait, "ok")
        clipdata = ram.read_room_clipdata(env)
        legs = _plan_guide_legs(
            clipdata.clip, clipdata.bts, (session.state.samus_x, session.state.samus_y), target_px, caps,
        )
    if not legs:
        if goal_kind == "door" and not is_elevator and lock_color in (None, "blue"):
            used = skills.shoot_floor_hatch(session, target_px, deadline=deadline)
            if used:
                if nav_meta is not None:
                    nav_meta["tier"] = "floor_hatch"
                return _ret(True, pre_wait + used, "ok")
        return _ret(False, pre_wait, "no_grid_path")

    initial_snapshot, initial_frame = env.em.get_state(), int(getattr(session, "frame", 0))
    best_prefix: np.ndarray | None = None

    if use_reactive and lock_color != "gray":
        rres = reactive_nav.run_reactive_nav(
            session, target_px, goal_kind=goal_kind, lock_color=lock_color,
            item_plm_slot=item_plm_slot, item_name=item_name,
            is_elevator=is_elevator, elevator_dir=elevator_direction,
            max_frames=max(1400, max_frames_per_leg), restore_on_fail=True,
            capture_best_snapshot=True, deadline=deadline,
        )
        if nav_meta is not None:
            nav_meta["reactive_stop"] = rres.reason
            if rres.reached and rres.last_in_room_px is not None:
                nav_meta["last_in_room_px"] = list(rres.last_in_room_px)
        if rres.reason == "deadline_exceeded":
            return _ret(False, pre_wait, "deadline_exceeded")
        if rres.reached:
            if nav_meta is not None:
                nav_meta["tier"] = f"reactive:{rres.reason}"
            return _ret(True, pre_wait + rres.frames, "ok")
        if rres.best_snapshot is not None and (rres.start_dist_tiles - rres.best_dist_tiles) >= 6.0:
            best_prefix = rres.actions[:rres.best_actions_prefix_len]

    def _run_t1(use_legs: Sequence[pathfind.GuideLeg], use_clip: ram.RoomClipdata, use_caps: pathfind.InventoryCaps) -> tuple[bool, int, str, bool]:
        if nav_meta is not None:
            nav_meta.pop("last_in_room_px", None)
        return _execute_legs_tier1(
            session, use_legs, clipdata=use_clip, caps=use_caps, start_room_id=start_room_id,
            target_px=target_px, goal_kind=goal_kind, use_rom=use_rom,
            item_plm_slot=item_plm_slot, item_name=item_name, lock_color=lock_color,
            is_elevator=is_elevator, use_reactive=use_reactive, width=width,
            max_frames_per_leg=max_frames_per_leg, jobs=jobs, elevator_direction=elevator_direction,
            retry_attempt=retry_attempt, deadline=deadline, log=log, nav_meta=nav_meta,
        )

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
                _restore_snapshot(session, initial_snapshot, initial_frame)
                if err_h == "deadline_exceeded" or "walljump_" in err_h:
                    return _ret(False, pre_wait + prefix_frames + f_h, err_h)

    if not all_legs_ok:
        if skills._deadline_exceeded(deadline):
            _restore_snapshot(session, initial_snapshot, initial_frame)
            return _ret(False, total_frames, "deadline_exceeded")
        ok_t1, f_t1, err_t1, done_t1 = _run_t1(legs, clipdata, caps)
        all_legs_ok, completed_directly, total_frames = ok_t1, done_t1, pre_wait + f_t1
        if not ok_t1:
            fail_reason = err_t1

    if not all_legs_ok:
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

    session = MapRandoSession(env, tape)
    saved = tape.checkpoint if tape is not None else {}
    total_frames = saved["total_frames"] if saved else _wait_samus_controllable(session, deadline=hard_deadline)
    logic = RoomLogicIndex.load_default()
    world = BlindWorldGraph.from_dict(saved["world"], logic) if saved else BlindWorldGraph(logic)

    previous_room, previous_door_ptr, tracked_node = saved.get("location", (None, None, None))
    steps_log = [StepRecord(**step) for step in saved.get("steps", ())]
    items_collected_log = saved.get("items", [])
    bosses_defeated_log = saved.get("bosses", [])
    stopped_reason = "max_steps_reached"
    saved_steps = len(steps_log) if saved else -1

    def _bank() -> None:
        nonlocal saved_steps
        if tape is not None and saved_steps != len(steps_log):
            if len(tape.frames) != session.frame:
                raise RuntimeError("Committed inputs do not match the session frame count")
            tape.save(env, {
                "world": world.to_dict(), "location": [previous_room, previous_door_ptr, tracked_node],
                "steps": [asdict(step) for step in steps_log], "total_frames": total_frames,
                "items": items_collected_log, "bosses": bosses_defeated_log,
            })
            saved_steps = len(steps_log)

    def _build_report(cur_perc: RoomPerception, cur_node: int | None, cur_inv: InventorySnapshot, stop_reason: str) -> MapRandoRunReport:
        return MapRandoRunReport(
            rom_path=resolved_rom,
            start_state_path=resolved_start,
            steps_requested=max_steps,
            steps_executed=len(steps_log),
            total_frames=total_frames,
            rooms_visited=sorted(world.visited_rooms),
            doors_discovered=len(world.door_links),
            items_collected=items_collected_log,
            bosses_defeated=bosses_defeated_log,
            final_room_id=cur_perc.room_id,
            final_room_name=cur_perc.room_name,
            final_node_id=cur_node,
            final_inventory=_inventory_summary(cur_inv),
            stopped_reason=stop_reason,
            steps=steps_log,
            frontier=world.frontier_summary(cur_inv),
        )

    def _emit_progress(
        cur_perc: RoomPerception,
        cur_node: int | None,
        cur_inv: InventorySnapshot,
        *,
        in_progress: bool,
        active_goal: dict[str, Any] | None = None,
        stop_reason: str | None = None,
    ) -> None:
        if prog_path is None:
            return
        rep = _build_report(cur_perc, cur_node, cur_inv, stop_reason or ("in_progress" if in_progress else stopped_reason))
        payload = rep.to_dict()
        payload["in_progress"] = in_progress
        payload["active_goal"] = active_goal
        _write_progress_file(prog_path, payload)

    def _append_step(
        step_index: int,
        action_kind: str,
        perc_obj: RoomPerception,
        from_node: int | None,
        to_node: int | None,
        success: bool,
        frames: int,
        detail: str,
        *,
        step_t0: float,
        energy_before: int,
        retry_attempt: int = 0,
        nav_meta: dict[str, Any] | None = None,
        dst_room_id: int | None = None,
        dst_room_name: str | None = None,
        dst_node: int | None = None,
        item_collected: str | None = None,
        observed_exit_node: int | None = None,
    ) -> None:
        meta_copy = dict(nav_meta) if nav_meta else None
        steps_log.append(
            StepRecord(
                step_index=step_index,
                action_kind=action_kind,
                room_id=perc_obj.room_id,
                room_name=perc_obj.room_name,
                from_node=from_node,
                to_node=to_node,
                success=success,
                frames=frames,
                detail=detail,
                dst_room_id=dst_room_id,
                dst_room_name=dst_room_name,
                dst_node=dst_node,
                item_collected=item_collected,
                nav_tier=str(meta_copy["tier"]) if meta_copy and "tier" in meta_copy else None,
                reactive_stop=str(meta_copy["reactive_stop"]) if meta_copy and "reactive_stop" in meta_copy else None,
                observed_exit_node=observed_exit_node,
                wall_s=round(time.monotonic() - step_t0, 4),
                energy_before=energy_before,
                energy_after=int(session.state.health),
                retry_attempt=retry_attempt,
                nav_meta=meta_copy,
            )
        )

    def _run_boss_step(
        step_idx: int,
        perc_obj: RoomPerception,
        cur_node: int,
        cur_inv: InventorySnapshot,
        step_t0: float,
        energy_before: int,
    ) -> bool:
        nonlocal total_frames, previous_room, tracked_node
        rid = perc_obj.room_id
        meta = combat_adapter.BOSS_ROOM_MAP[rid]
        b_pre = env.em.get_state()
        b_frame0 = session.frame
        retry_n = world.failed_attempts.get((rid, cur_node, cur_node), 0)
        _emit_progress(
            perc_obj, cur_node, cur_inv, in_progress=True,
            active_goal={"step_index": step_idx, "action_kind": "boss", "room_id": rid, "room_name": perc_obj.room_name, "from_node": cur_node, "to_node": cur_node},
        )
        try:
            combat_adapter.play_boss_adaptive(session, rid, rom_path=resolved_rom)
            defeated = combat_adapter.is_boss_defeated(env, rid)
            used = max(0, session.frame - b_frame0)
            if defeated:
                total_frames += used
                bosses_defeated_log.append(meta.boss_id)
                world.reset_failures_on_inventory_gain()
                _append_step(
                    step_idx, "boss", perc_obj, cur_node, cur_node, True, used, f"defeated_{meta.boss_id}",
                    step_t0=step_t0, energy_before=energy_before, retry_attempt=retry_n,
                )
                previous_room, tracked_node = rid, cur_node
                return True
            _restore_snapshot(session, b_pre, b_frame0)
            world.observe_execution_failure(rid, cur_node, cur_node)
            _append_step(
                step_idx, "boss", perc_obj, cur_node, cur_node, False, used, f"boss_not_defeated_{meta.boss_id}",
                step_t0=step_t0, energy_before=energy_before, retry_attempt=retry_n,
            )
        except Exception as exc:
            _restore_snapshot(session, b_pre, b_frame0)
            world.observe_execution_failure(rid, cur_node, cur_node)
            _append_step(
                step_idx, "boss", perc_obj, cur_node, cur_node, False, 0, f"boss_error:{type(exc).__name__}",
                step_t0=step_t0, energy_before=energy_before, retry_attempt=retry_n,
            )
        previous_room, tracked_node = rid, cur_node
        return False

    def _nav(target_px: tuple[int, int], *, goal_kind: str, strat_names: Sequence[str], retry_n: int, nav_meta: dict[str, Any], **extra: Any) -> tuple[bool, int, str]:
        return navigate_in_room(
            session, target_px, goal_kind=goal_kind, rom_path=resolved_rom,
            width=search_width, jobs=jobs, use_reactive=use_reactive,
            strat_names=strat_names, retry_attempt=retry_n,
            deadline=hard_deadline, nav_meta=nav_meta, log=log, **extra,
        )

    def _fail_in_room(
        step_idx: int, action_kind: str, perc_obj: RoomPerception, from_n: int, to_n: int,
        frames: int, detail: str, *, step_t0: float, energy_before: int, retry_n: int = 0,
        nav_meta: dict[str, Any] | None = None, rollback: tuple[bytes, int] | None = None,
        cur_node: int | None = None, charge_key: tuple[int, int] | None = None,
    ) -> None:
        nonlocal previous_room, tracked_node
        if rollback is not None:
            _restore_snapshot(session, rollback[0], rollback[1])
        u, v = charge_key if charge_key is not None else (from_n, to_n)
        world.observe_execution_failure(perc_obj.room_id, u, v)
        _append_step(
            step_idx, action_kind, perc_obj, from_n, to_n, False, frames, detail,
            step_t0=step_t0, energy_before=energy_before, retry_attempt=retry_n, nav_meta=nav_meta,
        )
        previous_room = perc_obj.room_id
        tracked_node = cur_node if cur_node is not None else from_n

    for step_idx in range(len(steps_log) + 1, max_steps + 1):
        _bank()
        if skills._deadline_exceeded(hard_deadline):
            stopped_reason = "time_budget_reached"
            break
        step_t0 = time.monotonic()
        perc = perceive_room(env, logic, previous_room=previous_room, previous_door_ptr=previous_door_ptr)
        room_id = perc.room_id
        current_node = tracked_node if (tracked_node is not None and previous_room == room_id) else perc.node_id
        if current_node is None:
            stopped_reason = f"unknown_node_in_0x{room_id:04X}"
            break

        world.observe_room(room_id, current_node, door_locks=perc.door_locks, visible_items=perc.visible_items)
        state = session.sync_state()
        energy_before = int(state.health)
        inv = InventorySnapshot.from_state(state, flags=perc.defeated_boss_flags)

        # Auto-fight ready undefeated boss on first attempt; after a failed rollout, back off to planner.
        # Bomb Torizo stays dormant until the room item is collected, then locks the exit until defeated.
        bt_ready_to_wake = (
            room_id == combat_adapter.ROOM_BOMB_TORIZO and not perc.visible_items
        )
        if (
            room_id in combat_adapter.BOSS_ROOM_MAP
            and not combat_adapter.is_boss_defeated(env, room_id)
            and (bt_ready_to_wake or (room_id != combat_adapter.ROOM_BOMB_TORIZO and combat_adapter.boss_readiness(room_id, state).ready))
            and world.failed_attempts.get((room_id, current_node, current_node), 0) == 0
        ):
            _run_boss_step(step_idx, perc, current_node, inv, step_t0, energy_before)
            _emit_progress(perc, tracked_node, InventorySnapshot.from_state(session.state, flags=perc.defeated_boss_flags), in_progress=True)
            continue

        boss_ready = combat_adapter.ready_boss_rooms(state, perc.defeated_boss_flags)
        need_ammo = inv.max_missiles > 0 and inv.missiles == 0
        plan: ExplorationPlan | None = world.choose_next_goal(
            room_id, current_node, inv,
            boss_ready_rooms=boss_ready, max_retries=2, low_energy_threshold=40, need_ammo_refill=need_ammo,
        ) or world.choose_next_goal(
            room_id, current_node, inv,
            boss_ready_rooms=boss_ready, require_safe_return=False, max_retries=2, low_energy_threshold=40, need_ammo_refill=need_ammo,
        )
        if plan is None:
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

        pre_state, pre_frame = env.em.get_state(), session.frame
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
                _fail_in_room(step_idx, "intra_item", perc, step.from_node, target_node, 0, "item_plm_missing",
                              step_t0=step_t0, energy_before=energy_before, retry_n=retry_n, cur_node=current_node)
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
                    _restore_snapshot(session, pre_state, pre_frame)
                    stopped_reason = "time_budget_reached"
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
                        nav_meta=nav_meta, item_collected=item_name,
                    )
                    previous_room, tracked_node = room_id, target_node
                else:
                    _fail_in_room(
                        step_idx, "intra_item", perc, step.from_node, target_node, used,
                        "item_not_collected" if ok else detail, step_t0=step_t0, energy_before=energy_before,
                        retry_n=retry_n, nav_meta=nav_meta, rollback=(pre_state, pre_frame), cur_node=current_node,
                    )

        elif collapse_cross or step.kind == "cross_door":
            src_door_node = step.to_node if collapse_cross else step.from_node
            retry_n = world.failed_attempts.get((room_id, step.from_node, src_door_node), 0)
            target_px = perc.door_positions_px.get(src_door_node) or _fallback_target_px(room_model, src_door_node)
            if step.kind == "cross_door" and not _is_traversable_door(room_model, src_door_node, perc):
                _fail_in_room(step_idx, step.kind, perc, step.from_node, src_door_node, 0, "non_door_crossing",
                              step_t0=step_t0, energy_before=energy_before, retry_n=retry_n,
                              cur_node=current_node, charge_key=(src_door_node, src_door_node))
            elif target_px is None:
                _fail_in_room(step_idx, step.kind, perc, step.from_node, src_door_node, 0, "door_position_missing",
                              step_t0=step_t0, energy_before=energy_before, retry_n=retry_n, cur_node=current_node)
            else:
                lock_color = perc.door_locks.get(src_door_node)
                is_elevator = step.node_sub_type == "elevator" or skills.is_elevator_node(room_model, src_door_node)
                el_dir = skills.elevator_direction_for_node(room_model, src_door_node) if is_elevator else None
                prev_ptr, clear_frames, clear_deadline_hit = int(state.door_def_ptr), 0, False
                if lock_color == "gray" and not is_elevator and list_enemies(session):
                    clr_ok, clr_f, clr_d = skills.clear_gray_door_room(
                        session, exit_x=target_px[0], rom_path=resolved_rom, jobs=jobs, deadline=hard_deadline, log=log,
                    )
                    if clr_d == "deadline_exceeded":
                        clear_deadline_hit = True
                    elif clr_ok:
                        clear_frames = clr_f
                        post_perc = perceive_room(env, logic, previous_room=previous_room, previous_door_ptr=previous_door_ptr)
                        lock_color = post_perc.door_locks.get(src_door_node)
                if clear_deadline_hit:
                    _restore_snapshot(session, pre_state, pre_frame)
                    stopped_reason = "time_budget_reached"
                    break
                nav_meta = {}
                ok, used, detail = _nav(
                    target_px, goal_kind="door", strat_names=step.strat_names, retry_n=retry_n, nav_meta=nav_meta,
                    lock_color=lock_color, is_elevator=is_elevator, elevator_direction=el_dir,
                )
                used += clear_frames
                if detail == "deadline_exceeded" or (not ok and skills._deadline_exceeded(hard_deadline)):
                    _restore_snapshot(session, pre_state, pre_frame)
                    stopped_reason = "time_budget_reached"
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
                            nav_meta=nav_meta, rollback=(pre_state, pre_frame), cur_node=current_node,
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
                        nav_meta=nav_meta, rollback=(pre_state, pre_frame), cur_node=current_node,
                    )

        elif step.kind in ("intra_door", "intra_waypoint"):
            target_node = step.to_node
            retry_n = world.failed_attempts.get((room_id, step.from_node, target_node), 0)
            target_px = perc.door_positions_px.get(target_node) or _fallback_target_px(room_model, target_node)
            if target_px is None:
                _fail_in_room(step_idx, step.kind, perc, step.from_node, target_node, 0, "waypoint_position_missing",
                              step_t0=step_t0, energy_before=energy_before, retry_n=retry_n, cur_node=current_node)
            else:
                nav_meta = {}
                ok, used, detail = _nav(target_px, goal_kind="region", strat_names=step.strat_names, retry_n=retry_n, nav_meta=nav_meta)
                if detail == "deadline_exceeded" or (not ok and skills._deadline_exceeded(hard_deadline)):
                    _restore_snapshot(session, pre_state, pre_frame)
                    stopped_reason = "time_budget_reached"
                    break
                post_state = session.sync_state()
                if ok and int(post_state.room_id) == room_id:
                    total_frames += used
                    _append_step(
                        step_idx, step.kind, perc, step.from_node, target_node, True, used, detail,
                        step_t0=step_t0, energy_before=energy_before, retry_attempt=retry_n, nav_meta=nav_meta,
                    )
                    previous_room, tracked_node = room_id, target_node
                else:
                    _fail_in_room(
                        step_idx, step.kind, perc, step.from_node, target_node, used,
                        "accidental_room_change" if (ok and int(post_state.room_id) != room_id) else detail,
                        step_t0=step_t0, energy_before=energy_before, retry_n=retry_n,
                        nav_meta=nav_meta, rollback=(pre_state, pre_frame), cur_node=current_node,
                    )

        elif step.kind in ("intra_refill", "utility"):
            target_node = step.to_node
            retry_n = world.failed_attempts.get((room_id, step.from_node, target_node), 0)
            if room_id == ROOM_LANDING_SITE and target_node == _SHIP_NODE_ID:
                target_px, station_kind = _SHIP_POS_PX, "ship"
            elif room_id == 0xA641 and target_node == 2:
                # The energy station takes Samus from the left side of its pod.
                target_px, station_kind = (95, 171), "energy"
            else:
                target_px, station_kind = _fallback_target_px(room_model, target_node), (step.node_sub_type or "auto")
            if target_px is None:
                _fail_in_room(step_idx, step.kind, perc, step.from_node, target_node, 0, "refill_position_missing",
                              step_t0=step_t0, energy_before=energy_before, retry_n=retry_n, cur_node=current_node)
            else:
                nav_meta = {}
                nav_ok, nav_f, nav_detail = _nav(target_px, goal_kind="region", strat_names=step.strat_names, retry_n=retry_n, nav_meta=nav_meta)
                if nav_detail == "deadline_exceeded" or (not nav_ok and skills._deadline_exceeded(hard_deadline)):
                    _restore_snapshot(session, pre_state, pre_frame)
                    stopped_reason = "time_budget_reached"
                    break
                refill_ok, refill_f, refill_detail = True, 0, nav_detail
                if nav_ok and int(session.sync_state().room_id) != room_id:
                    nav_ok, refill_detail = False, "accidental_room_change"
                if nav_ok and step.kind == "intra_refill":
                    refill_ok, refill_f, refill_detail = skills.use_refill_station(
                        session, target_px, station_kind=station_kind, deadline=hard_deadline,
                    )
                    if refill_detail == "deadline_exceeded":
                        _restore_snapshot(session, pre_state, pre_frame)
                        stopped_reason = "time_budget_reached"
                        break
                used = nav_f + refill_f
                if nav_ok and refill_ok:
                    total_frames += used
                    if step.kind == "intra_refill":
                        world.observe_refill_used(room_id, target_node)
                    _append_step(
                        step_idx, step.kind, perc, step.from_node, target_node, True, used, refill_detail,
                        step_t0=step_t0, energy_before=energy_before, retry_attempt=retry_n, nav_meta=nav_meta,
                    )
                    previous_room, tracked_node = room_id, target_node
                else:
                    _fail_in_room(
                        step_idx, step.kind, perc, step.from_node, target_node, used, refill_detail,
                        step_t0=step_t0, energy_before=energy_before, retry_n=retry_n,
                        nav_meta=nav_meta, rollback=(pre_state, pre_frame), cur_node=current_node,
                    )

        else:
            _fail_in_room(step_idx, step.kind, perc, step.from_node, step.to_node, 0,
                          f"unsupported_step_kind:{step.kind}", step_t0=step_t0,
                          energy_before=energy_before, cur_node=current_node)

        if prog_path is not None:
            post_perc_p = perceive_room(env, logic, previous_room=previous_room, previous_door_ptr=previous_door_ptr)
            post_node_p = tracked_node if (tracked_node is not None and previous_room == post_perc_p.room_id) else post_perc_p.node_id
            _emit_progress(
                post_perc_p, post_node_p,
                InventorySnapshot.from_state(session.sync_state(), flags=post_perc_p.defeated_boss_flags),
                in_progress=True,
            )

    _bank()
    # Final perception & frontier summary.
    final_perc = perceive_room(env, logic, previous_room=previous_room, previous_door_ptr=previous_door_ptr)
    final_node = tracked_node if (tracked_node is not None and previous_room == final_perc.room_id) else final_perc.node_id
    if final_node is not None:
        world.observe_room(final_perc.room_id, final_node, door_locks=final_perc.door_locks, visible_items=final_perc.visible_items)
    final_state = session.sync_state()
    final_inv = InventorySnapshot.from_state(final_state, flags=final_perc.defeated_boss_flags)

    if save_graph_path is not None:
        out_path = Path(save_graph_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(world.to_dict(), indent=2) + "\n", encoding="utf-8")

    report = _build_report(final_perc, final_node, final_inv, stopped_reason)
    if prog_path is not None:
        payload = report.to_dict()
        payload["in_progress"] = False
        payload["active_goal"] = None
        _write_progress_file(prog_path, payload)
    return report


__all__ = [
    "MapRandoRunReport",
    "MapRandoSession",
    "ROOM_LANDING_SITE",
    "RoomPerception",
    "StepRecord",
    "boot_maprando_to_landing_site",
    "navigate_in_room",
    "perceive_room",
    "run_blind_maprando",
]
