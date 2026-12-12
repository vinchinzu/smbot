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
from pathlib import Path
from typing import Any, Callable, Sequence

import numpy as np

from retro_harness.actions import buttons, idle_action
from retro_harness.env import read_state_bytes
from super_metroid import plm, ram
from super_metroid.dev import common
from super_metroid.maprando import combat_adapter
from super_metroid.maprando.logic import InventorySnapshot, RoomLogicIndex
from super_metroid.maprando.world import BlindWorldGraph, ExplorationPlan
from super_metroid.rooms import pathfind
from super_metroid.routes.skills import beam

ROOM_LANDING_SITE = 0x91F8
_SHIP_POS_PX = (1152, 1088)
_SHIP_RADIUS_PX = 128.0
_SHIP_NODE_ID = 5

_ADDR_PROJECTILE_COUNT = 0x0CCE
_ADDR_GAME_CLOCK_FRAMES = 0x09DA
_ADDR_BEAM_DOOR_BITS = 0x1F76
_ADDR_SAMUS_INPUT_HANDLER = 0x0A42
_SAMUS_INPUT_LOCKED = 0xE8CD
_SAMUS_INPUT_NORMAL = 0xE695

_ITEM_BIT_BY_NAME: dict[str, int] = {
    "varia_suit": ram.VARIA_MASK,
    "varia": ram.VARIA_MASK,
    "spring_ball": ram.SPRING_BALL_MASK,
    "morph_ball": ram.MORPH_BALL_MASK,
    "morph": ram.MORPH_BALL_MASK,
    "screw_attack": ram.SCREW_ATTACK_MASK,
    "gravity_suit": ram.GRAVITY_MASK,
    "gravity": ram.GRAVITY_MASK,
    "hi_jump": ram.HI_JUMP_MASK,
    "space_jump": ram.SPACE_JUMP_MASK,
    "bombs": ram.BOMBS_MASK,
    "speed_booster": ram.SPEED_BOOSTER_MASK,
    "grapple_beam": ram.GRAPPLE_MASK,
    "grapple": ram.GRAPPLE_MASK,
    "xray_scope": ram.XRAY_MASK,
    "xray": ram.XRAY_MASK,
}

_BEAM_BIT_BY_NAME: dict[str, int] = {
    "wave_beam": ram.WAVE_BEAM_MASK,
    "wave": ram.WAVE_BEAM_MASK,
    "ice_beam": ram.ICE_BEAM_MASK,
    "ice": ram.ICE_BEAM_MASK,
    "spazer_beam": ram.SPAZER_BEAM_MASK,
    "spazer": ram.SPAZER_BEAM_MASK,
    "plasma_beam": ram.PLASMA_BEAM_MASK,
    "plasma": ram.PLASMA_BEAM_MASK,
    "charge_beam": ram.CHARGE_BEAM_MASK,
    "charge": ram.CHARGE_BEAM_MASK,
}

_RECORDED_LOCK_COLORS: frozenset[str] = frozenset(
    {
        "red",
        "green",
        "yellow",
        "gray",
        "charge",
        "ice",
        "wave",
        "spazer",
        "plasma",
        "gadora",
        "wall",
        "beam",
    }
)


class MapRandoSession:
    """Minimal :class:`ControllerSession` over a live Map Rando fastcore env."""

    def __init__(self, env: Any) -> None:
        self.env = env
        self.frame = 0
        self.state = ram.parse_env_state(env, frame=0)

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
        if (bx, by) in seen:
            return
        seen.add((bx, by))
        c, _b = pathfind._resolve_tile(clip, bts, bx, by)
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
            if 0 <= byte_off < 31:
                wram = ram.read_bank7e_wram(env)
                word_addr = ram.ADDR_ITEM_BITS + byte_off
                cur_word = int(wram[word_addr]) | (int(wram[word_addr + 1]) << 8)
                if not (cur_word & bit):
                    return "pickup", 0, ((word_addr, 1, cur_word | bit),)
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


def _wait_samus_controllable(session: Any, *, max_frames: int = 420) -> int:
    """Wait out locked-control cutscenes (e.g. Landing Site ship exit where $0A42 == $E8CD)."""
    env = session.env
    if ram.read_wram_u16(env, _ADDR_SAMUS_INPUT_HANDLER) != _SAMUS_INPUT_LOCKED:
        return 0
    idle = idle_action()
    frames = 0
    for _ in range(max_frames):
        if ram.read_wram_u16(env, _ADDR_SAMUS_INPUT_HANDLER) == _SAMUS_INPUT_NORMAL:
            break
        session.step(idle, "maprando_wait_control")
        frames += 1
    return frames


def _wait_item_fanfare(session: Any, *, max_frames: int = 480) -> int:
    """Wait until an item fanfare / message box closes and Samus regains control."""
    env = session.env
    frames = 0
    # Step 2 idle frames so the message box activates if pickup happened on the final frame.
    for _ in range(2):
        session.step(idle_action(), "maprando_item_fanfare_pre")
        frames += 1

    igt_start = ram.read_wram_u16(env, _ADDR_GAME_CLOCK_FRAMES)
    y_action = buttons("Y")
    idle = idle_action()
    resumed = False
    for i in range(max_frames):
        if ram.read_wram_u16(env, _ADDR_GAME_CLOCK_FRAMES) != igt_start and session.state.game_state == 8:
            resumed = True
            break
        # Tap Y (item cancel) to dismiss the fanfare message box without jumping.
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
) -> tuple[bool, int]:
    """Wait out a room transition until ordinary gameplay in a new room."""
    idle = idle_action()
    frames = 0
    for _ in range(max_frames):
        st = session.state
        if (
            st.room_id != start_room_id
            and st.game_state == ram.GS_ORDINARY
            and st.door_transition == 0
        ):
            # Step 2 idle frames to let room PLMs/camera settle cleanly.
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
    needs_morph = bool(leg.needs_morph or is_yellow_lock or leg.needs_power_bomb)
    needs_bomb = bool(leg.needs_bomb or is_yellow_lock or leg.needs_power_bomb)

    chords = list(
        beam.inventory_chords(
            caps,
            ascending=leg.ascending,
            needs_morph=needs_morph,
            needs_bomb=needs_bomb,
            needs_shoot=True,
            needs_select=needs_select,
        )
    )
    if needs_down:
        chords.extend(("D+X", "R+l+X", "L+l+X"))
    if needs_up:
        chords.append("U+X")
    if is_yellow_lock or leg.needs_power_bomb:
        chords.extend(("X/-/-", "D/-/-"))
    if is_final and goal_kind == "item" and _is_chozo_or_hidden_item(env, item_plm_slot):
        chords.extend(("X", "R+B+X", "L+B+X"))
    if is_final and goal_kind == "door":
        chords.extend(("R+B+X", "L+B+X"))
    chords = list(dict.fromkeys(chords))

    watch_list = list(
        beam.inventory_watch(
            needs_select=needs_select,
            needs_speed=caps.speed_booster,
            needs_spikes=True,
        )
    )
    if breakables or (is_final and goal_kind in ("door", "item")):
        watch_list.append((_ADDR_PROJECTILE_COUNT, 1))
    if is_final and goal_kind == "door":
        if lock_color == "red" and cur_state.missiles > 0:
            watch_list.append((ram.ADDR_MISSILES, 1))
        elif lock_color == "green" and cur_state.super_missiles > 0:
            watch_list.append((ram.ADDR_SUPER_MISSILES, 1))
        elif lock_color == "yellow" and cur_state.power_bombs > 0:
            watch_list.append((ram.ADDR_POWER_BOMBS, 1))
    watch = tuple(dict.fromkeys(watch_list))

    reward_list: list[tuple[int, int, int, float]] = []
    for bx, by in breakables[:8]:
        reward_list.append((_block_wram_addr(bx, by, clipdata.width), 4096, 0, 120.0))
    if is_final and goal_kind == "door":
        cap_blk = _find_nearby_door_cap_block(env, target_px)
        if cap_blk is not None:
            reward_list.append((_block_wram_addr(cap_blk[0], cap_blk[1], clipdata.width), 4096, 0, 150.0))
    reward = tuple(reward_list)

    if is_final:
        if goal_kind == "door":
            goal = "door"
            goal_items = 0
            goal_words: tuple[tuple[int, int, int], ...] = ()
            goal_x = (target_px[0] - 56, target_px[0] + 56)
            goal_y = (target_px[1] - 56, target_px[1] + 56)
        elif goal_kind == "item":
            goal, goal_items, goal_words = _item_goal_config(
                env,
                cur_state,
                item_plm_slot=item_plm_slot,
                item_name=item_name,
            )
            goal_x = (target_px[0] - 48, target_px[0] + 48)
            goal_y = (target_px[1] - 48, target_px[1] + 48)
        else:
            goal = "region"
            goal_items = 0
            goal_words = ()
            goal_x = (target_px[0] - 28, target_px[0] + 28)
            goal_y = (target_px[1] - 28, target_px[1] + 28)
    else:
        gx, gy = leg.guide[-1]
        goal = "region"
        goal_items = 0
        goal_words = ()
        goal_x = (gx - 28, gx + 28)
        goal_y = (gy - 28, gy + 28)

    use_climbing = leg.ascending if segment_climbing_override is None else segment_climbing_override
    if use_climbing:
        max_drop = 64 if max_drop_override is None else max_drop_override
        miss_cost = 30.0
        footing_quota = 0.25
        segment_climbing = True
    else:
        max_drop = 0
        miss_cost = 0.0
        footing_quota = 0.0
        segment_climbing = False

    max_damage = max(1, cur_state.health - 20) if cur_state.health > 20 else max(1, cur_state.health - 1)

    return beam.BeamSpec(
        room=start_room_id,
        guide=leg.guide,
        chords=tuple(chords),
        goal_x=goal_x,
        goal_y=goal_y,
        goal=goal,
        goal_items=goal_items,
        goal_words=goal_words,
        width=width,
        tube=tube,
        max_damage=max_damage,
        max_frames=max_frames,
        jobs=jobs,
        watch=watch,
        reward=reward,
        max_drop=max_drop,
        miss_cost=miss_cost,
        footing_quota=footing_quota,
        segment_climbing=segment_climbing,
        lookahead_segs=6,
        rom_path=rom_path,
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


def _replay_actions(session: Any, actions: np.ndarray, label: str) -> int:
    for row in actions:
        session.step(row, label)
    return int(len(actions))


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
    log: Callable[[str], None] | None = None,
) -> tuple[bool, int, str]:
    """Navigate Samus inside the current room to ``target_px`` using live clipdata + beam search."""
    env = session.env
    use_rom = rom_path if rom_path is not None else common.env_rom_path(env)
    pre_wait = _wait_samus_controllable(session)
    start_state = ram.parse_env_state(env)
    start_room_id = int(start_state.room_id)
    clipdata = ram.read_room_clipdata(env)
    caps = pathfind.inventory_caps_from_state(start_state)

    legs = pathfind.build_guide_legs(
        clipdata.clip,
        (start_state.samus_x, start_state.samus_y),
        target_px,
        bts=clipdata.bts,
        caps=caps,
        goal_radius_px=24,
    )
    if not legs:
        legs = pathfind.build_guide_legs(
            clipdata.clip,
            (start_state.samus_x, start_state.samus_y),
            target_px,
            bts=clipdata.bts,
            caps=caps,
            goal_radius_px=24,
            allow_spikes=True,
        )
    if not legs:
        return False, 0, "no_grid_path"
    legs = _split_long_legs(legs)

    initial_snapshot = env.em.get_state()
    total_frames = pre_wait
    all_legs_ok = True
    fail_reason = ""

    for idx, leg in enumerate(legs):
        is_final = idx == len(legs) - 1
        leg_snap = env.em.get_state()
        spec = _build_leg_spec(
            env,
            clipdata,
            caps,
            leg,
            start_room_id=start_room_id,
            target_px=target_px,
            is_final=is_final,
            goal_kind=goal_kind,
            item_plm_slot=item_plm_slot,
            item_name=item_name,
            lock_color=lock_color,
            width=width,
            max_frames=max_frames_per_leg,
            tube=64.0,
            rom_path=use_rom,
            jobs=jobs,
        )
        hits = beam.beam_search(leg_snap, spec, keep=1, rom_path=use_rom, log=log)
        if not hits:
            # First fallback: wider beam + looser tube + relaxed climbing drop budget.
            wide_spec = _build_leg_spec(
                env,
                clipdata,
                caps,
                leg,
                start_room_id=start_room_id,
                target_px=target_px,
                is_final=is_final,
                goal_kind=goal_kind,
                item_plm_slot=item_plm_slot,
                item_name=item_name,
                lock_color=lock_color,
                width=max(width * 2, 260),
                max_frames=int(max_frames_per_leg * 1.4),
                tube=96.0,
                rom_path=use_rom,
                jobs=jobs,
                max_drop_override=96 if leg.ascending else 0,
                include_down_shoot=not leg.ascending,
            )
            hits = beam.beam_search(leg_snap, wide_spec, keep=1, rom_path=use_rom, log=log)
        if not hits:
            all_legs_ok = False
            fail_reason = f"leg_{idx}_no_hit"
            break
        total_frames += _replay_actions(session, hits[0].actions, f"maprando_leg_{idx}")

    if not all_legs_ok and len(legs) > 1:
        # Second fallback for multi-leg routes: restore start and try one combined guide
        # with segment_climbing=True so intermediate waypoints don't trap the search.
        env.em.set_state(initial_snapshot)
        if hasattr(session, "sync_state"):
            session.sync_state()
        else:
            session.state = ram.parse_env_state(env, frame=session.frame)
        total_frames = 0
        merged = _merge_guide_legs(legs)
        merged_spec = _build_leg_spec(
            env,
            clipdata,
            caps,
            merged,
            start_room_id=start_room_id,
            target_px=target_px,
            is_final=True,
            goal_kind=goal_kind,
            item_plm_slot=item_plm_slot,
            item_name=item_name,
            lock_color=lock_color,
            width=max(width * 2, 280),
            max_frames=min(2400, max_frames_per_leg * len(legs)),
            tube=96.0,
            rom_path=use_rom,
            jobs=jobs,
            max_drop_override=96,
            segment_climbing_override=merged.ascending,
            include_down_shoot=merged.needs_shoot,
        )
        hits = beam.beam_search(initial_snapshot, merged_spec, keep=1, rom_path=use_rom, log=log)
        if hits:
            total_frames += _replay_actions(session, hits[0].actions, "maprando_merged")
            all_legs_ok = True

    if not all_legs_ok:
        return False, total_frames, fail_reason or "beam_no_hit"

    if goal_kind == "item":
        total_frames += _wait_item_fanfare(session)
        return True, total_frames, "ok"

    if goal_kind == "door":
        ok, wait_frames = _wait_door_transition(session, start_room_id)
        total_frames += wait_frames
        if not ok:
            return False, total_frames, "door_transition_timeout"
        return True, total_frames, "ok"

    return True, total_frames, "ok"


# ---------------------------------------------------------------------------
# Power-on boot + blind exploration loop
# ---------------------------------------------------------------------------


def boot_maprando_to_landing_site(env: Any, *, max_frames: int = 1800) -> int:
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


def _restore_snapshot(session: MapRandoSession, blob: bytes) -> None:
    session.env.em.set_state(blob)
    session.sync_state()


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


def run_blind_maprando(
    rom_path: str | Path,
    *,
    start_state_path: str | Path | None = None,
    max_steps: int = 10,
    search_width: int = 160,
    jobs: int = 0,
    save_graph_path: str | Path | None = None,
    log: Callable[[str], None] | None = None,
) -> MapRandoRunReport:
    """Run the blind Map Rando exploration loop on a live ROM with zero spoiler knowledge."""
    resolved_rom = str(Path(rom_path).resolve())
    env = common.make_maprando_env(resolved_rom, skip_dsp=True)
    if start_state_path is not None:
        env.reset()
        env.em.set_state(read_state_bytes(Path(start_state_path)))
    else:
        boot_maprando_to_landing_site(env)

    session = MapRandoSession(env)
    total_frames = _wait_samus_controllable(session)
    logic = RoomLogicIndex.load_default()
    world = BlindWorldGraph(logic)

    previous_room: int | None = None
    previous_door_ptr: int | None = None
    tracked_node: int | None = None
    steps_log: list[StepRecord] = []
    items_collected_log: list[dict[str, Any]] = []
    bosses_defeated_log: list[str] = []
    stopped_reason = "max_steps_reached"

    for step_idx in range(1, max_steps + 1):
        perc = perceive_room(
            env,
            logic,
            previous_room=previous_room,
            previous_door_ptr=previous_door_ptr,
        )
        room_id = perc.room_id
        current_node = tracked_node if (tracked_node is not None and previous_room == room_id) else perc.node_id
        if current_node is None:
            stopped_reason = f"unknown_node_in_0x{room_id:04X}"
            break

        world.observe_room(
            room_id,
            current_node,
            door_locks=perc.door_locks,
            visible_items=perc.visible_items,
        )
        state = session.sync_state()
        inv = InventorySnapshot.from_state(state, flags=perc.defeated_boss_flags)

        # If currently in an undefeated boss room and ready, fight the boss immediately.
        if (
            room_id in combat_adapter.BOSS_ROOM_MAP
            and not combat_adapter.is_boss_defeated(env, room_id)
            and combat_adapter.boss_readiness(room_id, state).ready
        ):
            meta = combat_adapter.BOSS_ROOM_MAP[room_id]
            pre_state = env.em.get_state()
            frame_before = session.frame
            try:
                combat_adapter.play_boss_adaptive(session, room_id, rom_path=resolved_rom)
                defeated = combat_adapter.is_boss_defeated(env, room_id)
                used = session.frame - frame_before
                total_frames += used
                if defeated:
                    bosses_defeated_log.append(meta.boss_id)
                    world.reset_failures_on_inventory_gain()
                    steps_log.append(
                        StepRecord(
                            step_index=step_idx,
                            action_kind="boss",
                            room_id=room_id,
                            room_name=perc.room_name,
                            from_node=current_node,
                            to_node=current_node,
                            success=True,
                            frames=used,
                            detail=f"defeated_{meta.boss_id}",
                        )
                    )
                    previous_room = room_id
                    tracked_node = current_node
                    continue
                _restore_snapshot(session, pre_state)
                steps_log.append(
                    StepRecord(
                        step_index=step_idx,
                        action_kind="boss",
                        room_id=room_id,
                        room_name=perc.room_name,
                        from_node=current_node,
                        to_node=current_node,
                        success=False,
                        frames=used,
                        detail=f"boss_not_defeated_{meta.boss_id}",
                    )
                )
            except Exception as exc:
                _restore_snapshot(session, pre_state)
                steps_log.append(
                    StepRecord(
                        step_index=step_idx,
                        action_kind="boss",
                        room_id=room_id,
                        room_name=perc.room_name,
                        from_node=current_node,
                        to_node=current_node,
                        success=False,
                        frames=0,
                        detail=f"boss_error:{type(exc).__name__}",
                    )
                )

        boss_ready = combat_adapter.ready_boss_rooms(state, perc.defeated_boss_flags)
        plan: ExplorationPlan | None = world.choose_next_goal(
            room_id,
            current_node,
            inv,
            boss_ready_rooms=boss_ready,
        )
        if plan is None:
            # Last resort: allow non-returnable goals only if safe frontier is completely empty.
            plan = world.choose_next_goal(
                room_id,
                current_node,
                inv,
                boss_ready_rooms=boss_ready,
                require_safe_return=False,
            )
        if plan is None:
            stopped_reason = "no_reachable_goals"
            break

        step = plan.steps[0]
        if log:
            log(
                f"[step {step_idx}/{max_steps}] 0x{room_id:04X} ({perc.room_name}) n{current_node} "
                f"-> {step.kind} n{step.to_node} | plan: {plan.reason}"
            )

        pre_state = env.em.get_state()
        room_model = logic.by_snes_room_id(room_id)

        if step.kind == "intra_item":
            target_node = step.to_node
            target_px = perc.item_positions_px.get(target_node) or _fallback_target_px(room_model, target_node)
            slot = perc.item_plm_slots.get(target_node)
            item_name = perc.visible_items.get(target_node)
            if target_px is None or slot is None:
                # Item PLM already gone (previously collected or missing): mark collected if bit set.
                world.observe_execution_failure(room_id, step.from_node, target_node)
                steps_log.append(
                    StepRecord(
                        step_index=step_idx,
                        action_kind="intra_item",
                        room_id=room_id,
                        room_name=perc.room_name,
                        from_node=step.from_node,
                        to_node=target_node,
                        success=False,
                        frames=0,
                        detail="item_plm_missing",
                    )
                )
                previous_room = room_id
                tracked_node = current_node
                continue

            ok, used, detail = navigate_in_room(
                session,
                target_px,
                goal_kind="item",
                rom_path=resolved_rom,
                item_plm_slot=slot,
                item_name=item_name,
                width=search_width,
                jobs=jobs,
                log=log,
            )
            if ok:
                total_frames += used
                world.observe_item_collected(room_id, target_node, item_name)
                world.reset_failures_on_inventory_gain()
                items_collected_log.append(
                    {
                        "room_id": room_id,
                        "room_hex": f"0x{room_id:04X}",
                        "room_name": perc.room_name,
                        "node_id": target_node,
                        "item": item_name,
                        "frames": used,
                    }
                )
                steps_log.append(
                    StepRecord(
                        step_index=step_idx,
                        action_kind="intra_item",
                        room_id=room_id,
                        room_name=perc.room_name,
                        from_node=step.from_node,
                        to_node=target_node,
                        success=True,
                        frames=used,
                        detail=detail,
                        item_collected=item_name,
                    )
                )
                previous_room = room_id
                tracked_node = target_node
            else:
                _restore_snapshot(session, pre_state)
                world.observe_execution_failure(room_id, step.from_node, target_node)
                steps_log.append(
                    StepRecord(
                        step_index=step_idx,
                        action_kind="intra_item",
                        room_id=room_id,
                        room_name=perc.room_name,
                        from_node=step.from_node,
                        to_node=target_node,
                        success=False,
                        frames=used,
                        detail=detail,
                    )
                )
                previous_room = room_id
                tracked_node = current_node

        elif step.kind in ("intra_door", "cross_door"):
            src_door_node = step.to_node if step.kind == "intra_door" else step.from_node
            target_px = perc.door_positions_px.get(src_door_node) or _fallback_target_px(room_model, src_door_node)
            if target_px is None:
                world.observe_execution_failure(room_id, step.from_node, src_door_node)
                steps_log.append(
                    StepRecord(
                        step_index=step_idx,
                        action_kind=step.kind,
                        room_id=room_id,
                        room_name=perc.room_name,
                        from_node=step.from_node,
                        to_node=src_door_node,
                        success=False,
                        frames=0,
                        detail="door_position_missing",
                    )
                )
                previous_room = room_id
                tracked_node = current_node
                continue

            lock_color = perc.door_locks.get(src_door_node)
            prev_ptr = int(state.door_def_ptr)
            ok, used, detail = navigate_in_room(
                session,
                target_px,
                goal_kind="door",
                rom_path=resolved_rom,
                lock_color=lock_color,
                width=search_width,
                jobs=jobs,
                log=log,
            )
            if ok:
                total_frames += used
                arrival = perceive_room(
                    env,
                    logic,
                    previous_room=room_id,
                    previous_door_ptr=prev_ptr,
                )
                dst_room = arrival.room_id
                dst_node = arrival.node_id if arrival.node_id is not None else 1
                world.observe_transition(room_id, src_door_node, dst_room, dst_node)
                steps_log.append(
                    StepRecord(
                        step_index=step_idx,
                        action_kind=step.kind,
                        room_id=room_id,
                        room_name=perc.room_name,
                        from_node=step.from_node,
                        to_node=src_door_node,
                        success=True,
                        frames=used,
                        detail=detail,
                        dst_room_id=dst_room,
                        dst_room_name=arrival.room_name,
                        dst_node=dst_node,
                    )
                )
                previous_room = room_id
                previous_door_ptr = int(session.state.door_def_ptr)
                tracked_node = dst_node
            else:
                _restore_snapshot(session, pre_state)
                world.observe_execution_failure(room_id, step.from_node, src_door_node)
                if step.kind == "intra_door":
                    world.observe_execution_failure(room_id, src_door_node, src_door_node)
                steps_log.append(
                    StepRecord(
                        step_index=step_idx,
                        action_kind=step.kind,
                        room_id=room_id,
                        room_name=perc.room_name,
                        from_node=step.from_node,
                        to_node=src_door_node,
                        success=False,
                        frames=used,
                        detail=detail,
                    )
                )
                previous_room = room_id
                tracked_node = current_node

        else:
            world.observe_execution_failure(room_id, step.from_node, step.to_node)
            steps_log.append(
                StepRecord(
                    step_index=step_idx,
                    action_kind=step.kind,
                    room_id=room_id,
                    room_name=perc.room_name,
                    from_node=step.from_node,
                    to_node=step.to_node,
                    success=False,
                    frames=0,
                    detail=f"unsupported_step_kind:{step.kind}",
                )
            )
            previous_room = room_id
            tracked_node = current_node

    # Final perception & frontier summary.
    final_perc = perceive_room(
        env,
        logic,
        previous_room=previous_room,
        previous_door_ptr=previous_door_ptr,
    )
    final_node = tracked_node if (tracked_node is not None and previous_room == final_perc.room_id) else final_perc.node_id
    if final_node is not None:
        world.observe_room(
            final_perc.room_id,
            final_node,
            door_locks=final_perc.door_locks,
            visible_items=final_perc.visible_items,
        )
    final_state = session.sync_state()
    final_inv = InventorySnapshot.from_state(final_state, flags=final_perc.defeated_boss_flags)

    if save_graph_path is not None:
        out_path = Path(save_graph_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(world.to_dict(), indent=2) + "\n", encoding="utf-8")

    return MapRandoRunReport(
        rom_path=resolved_rom,
        start_state_path=str(Path(start_state_path).resolve()) if start_state_path is not None else None,
        steps_requested=max_steps,
        steps_executed=len(steps_log),
        total_frames=total_frames,
        rooms_visited=sorted(world.visited_rooms),
        doors_discovered=len(world.door_links),
        items_collected=items_collected_log,
        bosses_defeated=bosses_defeated_log,
        final_room_id=final_perc.room_id,
        final_room_name=final_perc.room_name,
        final_node_id=final_node,
        final_inventory=_inventory_summary(final_inv),
        stopped_reason=stopped_reason,
        steps=steps_log,
        frontier=world.frontier_summary(final_inv),
    )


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
