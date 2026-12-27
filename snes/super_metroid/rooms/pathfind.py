"""Grid pathfinding and capability-aware room-graph search."""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass
import heapq
import math
from typing import Any, Iterable, Mapping, Sequence

import numpy as np

from super_metroid.rooms.capabilities import normalize_ability


def _nearest_open(
    collision: Sequence[Sequence[int]],
    point: tuple[int, int],
) -> tuple[int, int] | None:
    if not collision or not collision[0]:
        return None
    width = len(collision[0])
    height = len(collision)
    start = (
        min(max(point[0], 0), width - 1),
        min(max(point[1], 0), height - 1),
    )
    queue = deque([start])
    seen = {start}
    while queue:
        x, y = queue.popleft()
        if int(collision[y][x]) == 0:
            return x, y
        for nxt in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
            nx, ny = nxt
            if 0 <= nx < width and 0 <= ny < height and nxt not in seen:
                seen.add(nxt)
                queue.append(nxt)
    return None


def _grid_path(
    collision: Sequence[Sequence[int]],
    start: tuple[int, int],
    target: tuple[int, int],
) -> list[tuple[int, int]] | None:
    source = _nearest_open(collision, start)
    goal = _nearest_open(collision, target)
    if source is None or goal is None:
        return None
    queue = deque([source])
    parent: dict[tuple[int, int], tuple[int, int] | None] = {source: None}
    width = len(collision[0])
    height = len(collision)
    while queue and goal not in parent:
        x, y = queue.popleft()
        for nxt in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
            nx, ny = nxt
            if not (0 <= nx < width and 0 <= ny < height):
                continue
            if nxt in parent or int(collision[ny][nx]) != 0:
                continue
            parent[nxt] = (x, y)
            queue.append(nxt)
    if goal not in parent:
        return None
    path = []
    cursor: tuple[int, int] | None = goal
    while cursor is not None:
        path.append(cursor)
        cursor = parent[cursor]
    return list(reversed(path))


def _compress_path(path: Sequence[tuple[int, int]]) -> list[list[int]]:
    if len(path) <= 2:
        return [list(point) for point in path]
    result = [path[0]]
    previous_direction = (
        path[1][0] - path[0][0],
        path[1][1] - path[0][1],
    )
    for index in range(1, len(path) - 1):
        direction = (
            path[index + 1][0] - path[index][0],
            path[index + 1][1] - path[index][1],
        )
        if direction != previous_direction:
            result.append(path[index])
        previous_direction = direction
    result.append(path[-1])
    return [list(point) for point in result]


def _capability_path(
    edges: Sequence[Mapping[str, object]],
    source: int,
    target: int,
    capabilities: set[str],
) -> list[Mapping[str, object]] | None:
    if source == target:
        return []
    outgoing: dict[int, list[Mapping[str, object]]] = defaultdict(list)
    for edge in edges:
        outgoing[int(edge["source"]["roomId"])].append(edge)
    queue = deque([source])
    parent: dict[int, tuple[int, Mapping[str, object]]] = {}
    seen = {source}
    while queue:
        room_id = queue.popleft()
        for edge in outgoing.get(room_id, []):
            if edge.get("impossible"):
                continue
            if not set(edge.get("requires", [])).issubset(capabilities):
                continue
            next_room = int(edge["target"]["roomId"])
            if next_room in seen:
                continue
            seen.add(next_room)
            parent[next_room] = (room_id, edge)
            if next_room == target:
                path: list[Mapping[str, object]] = []
                cursor = target
                while cursor != source:
                    previous, used = parent[cursor]
                    path.append(used)
                    cursor = previous
                return list(reversed(path))
            queue.append(next_room)
    return None


def shortest_room_path(
    graph: Mapping[str, object],
    source_room_id: int,
    target_room_id: int,
    capabilities: Iterable[str] = (),
) -> list[Mapping[str, object]] | None:
    normalized = {normalize_ability(value) for value in capabilities}
    return _capability_path(
        graph["edges"],
        source_room_id,
        target_room_id,
        normalized,
    )


# ------------------------------------------------ live $7F inventory pathfinding
_ITEM_VARIA = 0x0001
_ITEM_MORPH = 0x0004
_ITEM_SCREW_ATTACK = 0x0008
_ITEM_GRAVITY = 0x0020
_ITEM_HI_JUMP = 0x0100
_ITEM_SPACE_JUMP = 0x0200
_ITEM_BOMBS = 0x1000
_ITEM_SPEED_BOOSTER = 0x2000
_ITEM_GRAPPLE = 0x4000

_BEAM_WAVE = 0x0001
_BEAM_ICE = 0x0002
_BEAM_CHARGE = 0x1000

_WRAM_ROOM_WIDTH = 0x07A5
_WRAM_ROOM_HEIGHT = 0x07A7
_WRAM_LEVEL_DATA = 0x10002  # $7F:0002 u16 words (top nibble is clipdata)
_WRAM_BTS_DATA = 0x16402    # $7F:6402 u8 BTS bytes

_OPEN_CLIPS = frozenset({0x0, 0x1, 0x2, 0x3, 0x4, 0x6, 0x7, 0x9})
_OPEN_CLIP_LUT = np.array([c in _OPEN_CLIPS for c in range(16)], dtype=bool)
# Tiles that act as solid floor underfoot even when classified as breakable/traversable.
_FLOOR_SUPPORT_CLIPS = frozenset({0x8, 0xA, 0xB, 0xC, 0xE, 0xF})
_FLOOR_SUPPORT_LUT = np.array([c in _FLOOR_SUPPORT_CLIPS for c in range(16)], dtype=bool)

_REQ_SHOOT = 1 << 0
_REQ_BOMB = 1 << 1
_REQ_PB = 1 << 2
_REQ_SUPER = 1 << 3
_REQ_MORPH = 1 << 4
_REQ_SPEED = 1 << 5
_REQ_GRAPPLE = 1 << 6

_REVERSAL_PX = 48
_BASE_JUMP_TILES = 5
_HI_JUMP_TILES = 7


@dataclass(frozen=True)
class InventoryCaps:
    """Samus movement and block-breaking capabilities for room pathfinding."""

    morph: bool = False
    bombs: bool = False
    power_bombs: bool = False
    missiles: bool = False
    supers: bool = False
    speed_booster: bool = False
    grapple: bool = False
    space_jump: bool = False
    hi_jump: bool = False
    wall_jump: bool = True
    varia: bool = False
    gravity: bool = False
    charge: bool = False
    wave: bool = False
    ice: bool = False
    screw_attack: bool = False
    hyper_beam: bool = False


@dataclass(frozen=True)
class GuideLeg:
    """One monotonic vertical leg extracted from an inventory-aware room path."""

    guide: tuple[tuple[int, int], ...]
    ascending: bool
    needs_morph: bool
    needs_bomb: bool
    needs_shoot: bool
    needs_power_bomb: bool
    needs_super: bool
    goal_x: tuple[int, int]
    goal_y: tuple[int, int]
    needs_wall_jump: bool = False
    needs_speed_booster: bool = False
    needs_grapple: bool = False


@dataclass(frozen=True)
class _PhysicsGrid:
    """Internal gravity- and jump-reach-aware traversal grid."""

    traversable: np.ndarray
    step_cost: np.ndarray
    fall_cost: np.ndarray
    req: np.ndarray
    air_height: np.ndarray
    near_wall: np.ndarray
    max_jump_tiles: int
    downward_only: np.ndarray
    crumble_hext: np.ndarray | None = None


def inventory_caps_from_state(state: Any) -> InventoryCaps:
    """Read :class:`InventoryCaps` directly from state bitmasks and ammo counts."""
    items = int(getattr(state, "collected_items", 0)) | int(getattr(state, "equipped_items", 0))
    beams = int(getattr(state, "collected_beams", 0)) | int(getattr(state, "equipped_beams", 0))
    hyper_beam = int(getattr(state, "timer_type", 0)) in (4, 6)
    has_morph = bool(items & _ITEM_MORPH)
    return InventoryCaps(
        morph=has_morph,
        bombs=has_morph and bool(items & _ITEM_BOMBS),
        power_bombs=has_morph and int(getattr(state, "power_bombs", 0)) > 0,
        missiles=int(getattr(state, "missiles", 0)) > 0,
        supers=int(getattr(state, "super_missiles", 0)) > 0,
        speed_booster=bool(items & _ITEM_SPEED_BOOSTER),
        grapple=bool(items & _ITEM_GRAPPLE),
        space_jump=bool(items & _ITEM_SPACE_JUMP),
        hi_jump=bool(items & _ITEM_HI_JUMP),
        wall_jump=True,
        varia=bool(items & _ITEM_VARIA),
        gravity=bool(items & _ITEM_GRAVITY),
        charge=bool(beams & _BEAM_CHARGE),
        wave=bool(beams & _BEAM_WAVE),
        ice=bool(beams & _BEAM_ICE),
        screw_attack=bool(items & _ITEM_SCREW_ATTACK),
        hyper_beam=hyper_beam,
    )


def clip_and_bts_from_wram(wram: Any) -> tuple[int, int, np.ndarray, np.ndarray]:
    """Read live room width, height, clipdata nibbles ($7F:0002), and BTS ($7F:6402) from 128 KiB WRAM."""
    buf = (
        wram
        if isinstance(wram, np.ndarray) and wram.dtype == np.uint8 and wram.ndim == 1
        else np.frombuffer(wram, dtype=np.uint8)
    )
    if buf.size < _WRAM_ROOM_HEIGHT + 2:
        raise ValueError(f"WRAM buffer too small ({buf.size} bytes) to read room dimensions")
    width = int(buf[_WRAM_ROOM_WIDTH]) | (int(buf[_WRAM_ROOM_WIDTH + 1]) << 8)
    height = int(buf[_WRAM_ROOM_HEIGHT]) | (int(buf[_WRAM_ROOM_HEIGHT + 1]) << 8)
    if width == 0 or height == 0:
        empty = np.zeros((height, width), dtype=np.uint8)
        return width, height, empty, empty.copy()
    count = width * height
    need = max(_WRAM_LEVEL_DATA + 2 * count, _WRAM_BTS_DATA + count)
    if buf.size < need:
        raise ValueError(
            f"WRAM buffer too small ({buf.size} bytes) for {width}x{height} room clip/BTS (need {need})"
        )
    lo = buf[_WRAM_LEVEL_DATA : _WRAM_LEVEL_DATA + 2 * count : 2].astype(np.uint16)
    hi = buf[_WRAM_LEVEL_DATA + 1 : _WRAM_LEVEL_DATA + 2 * count : 2].astype(np.uint16)
    words = lo | (hi << 8)
    clip = ((words >> 12) & 0xF).astype(np.uint8).reshape((height, width))
    bts = buf[_WRAM_BTS_DATA : _WRAM_BTS_DATA + count].astype(np.uint8).reshape((height, width)).copy()
    return width, height, clip, bts


def _resolve_tile(
    clip_arr: np.ndarray,
    bts_arr: np.ndarray | None,
    x: int,
    y: int,
) -> tuple[int, int | None]:
    """Resolve 0x5 (horizontal) and 0xD (vertical) extension tiles to their anchor."""
    height, width = clip_arr.shape
    cx, cy = x, y
    visited: set[tuple[int, int]] = set()
    for _ in range(8):
        c = int(clip_arr[cy, cx])
        b = int(bts_arr[cy, cx]) if bts_arr is not None else None
        if c not in (0x5, 0xD):
            return c, b
        if b is None or b == 0:
            return 0x8, None
        delta = b - 256 if b >= 128 else b
        nx = cx + delta if c == 0x5 else cx
        ny = cy + delta if c == 0xD else cy
        if not (0 <= nx < width and 0 <= ny < height) or (nx, ny) in visited:
            return 0x8, None
        visited.add((cx, cy))
        cx, cy = nx, ny
    return 0x8, None


def _classify_resolved_tile(
    clip_val: int,
    bts_val: int | None,
    caps: InventoryCaps,
    allow_spikes: bool,
) -> tuple[bool, float, int]:
    """Classify one resolved (clip, bts) tile -> (traversable, extra_cost, req_mask)."""
    if clip_val in _OPEN_CLIPS:
        return True, 0.0, 0
    if clip_val == 0xB:
        if bts_val is None or 0x00 <= bts_val <= 0x07:
            return True, 0.5, 0
        # 0x84/0x85: Brinstar's area-specific speed blocks (Dachora Room floor).
        if bts_val in (0x0E, 0x0F, 0x84, 0x85):
            return caps.speed_booster, 60.0, _REQ_SPEED
        return False, 0.0, 0
    if clip_val == 0xC:
        if bts_val is None or 0x00 <= bts_val <= 0x07 or bts_val >= 0x40:
            return True, 1.5, _REQ_SHOOT
        if bts_val in (0x08, 0x09):
            if caps.hyper_beam:
                return True, 1.5, _REQ_SHOOT
            return caps.power_bombs, 3.5, _REQ_PB
        if bts_val in (0x0A, 0x0B, 0x10):
            if caps.hyper_beam:
                return True, 1.5, _REQ_SHOOT
            return caps.supers, 2.5, _REQ_SUPER
        if bts_val in (0x0C, 0x0D):
            return caps.speed_booster, 2.5, _REQ_SPEED
        if bts_val in (0x0E, 0x0F):
            req_mask = _REQ_SPEED if (caps.speed_booster and not caps.screw_attack) else 0
            return caps.screw_attack or caps.speed_booster, 2.5, req_mask
        return False, 0.0, 0
    if clip_val == 0xE:
        if bts_val in (0x00, 0x01, 0x02):
            return caps.grapple, 3.0, _REQ_GRAPPLE
        return False, 0.0, 0
    if clip_val == 0xF:
        if bts_val in (0x01, 0x03, 0x07) and caps.screw_attack:
            return True, 2.5, 0
        if bts_val is None or 0x00 <= bts_val <= 0x07:
            if caps.hyper_beam:
                return True, 1.5, _REQ_SHOOT
            if caps.bombs:
                return True, 18.0, _REQ_BOMB
            if caps.power_bombs:
                return True, 22.0, _REQ_PB
        return False, 0.0, 0
    if clip_val == 0xA:
        return (True, 20.0, 0) if allow_spikes else (False, 0.0, 0)
    return False, 0.0, 0


def _max_jump_tiles_for_caps(caps: InventoryCaps) -> int:
    return _HI_JUMP_TILES if caps.hi_jump else _BASE_JUMP_TILES


def _build_physics_grid(
    clip: Sequence[Sequence[int]] | np.ndarray,
    bts: Sequence[Sequence[int]] | np.ndarray | None,
    caps: InventoryCaps,
    allow_spikes: bool,
) -> _PhysicsGrid:
    """Build gravity- and jump-reach-aware traversal arrays shaped ``(height, width)``."""
    clip_arr = np.asarray(clip, dtype=np.uint8)
    max_jump_tiles = _max_jump_tiles_for_caps(caps)
    if clip_arr.ndim != 2 or clip_arr.size == 0:
        empty_b = np.zeros((0, 0), dtype=bool)
        empty_f = np.zeros((0, 0), dtype=np.float32)
        empty_u = np.zeros((0, 0), dtype=np.uint8)
        empty_h = np.zeros((0, 0), dtype=np.int16)
        return _PhysicsGrid(empty_b, empty_f, empty_f.copy(), empty_u, empty_h, empty_b.copy(), max_jump_tiles, empty_b.copy())
    bts_arr = None if bts is None else np.asarray(bts, dtype=np.uint8)
    if bts_arr is not None and bts_arr.shape != clip_arr.shape:
        raise ValueError(f"bts shape {bts_arr.shape} does not match clip shape {clip_arr.shape}")

    height, width = clip_arr.shape
    res_clip = clip_arr.copy()
    res_bts = None if bts_arr is None else bts_arr.copy()

    # Resolve 0x5 (horizontal) and 0xD (vertical) extension tiles to their anchors.
    ext_mask = (clip_arr == 0x5) | (clip_arr == 0xD)
    if np.any(ext_mask):
        for ey, ex in np.argwhere(ext_mask):
            c, b = _resolve_tile(clip_arr, bts_arr, int(ex), int(ey))
            res_clip[ey, ex] = c
            if res_bts is not None:
                res_bts[ey, ex] = 0 if b is None else b

    base_open = _OPEN_CLIP_LUT[res_clip & 0xF].copy()
    extra = np.zeros((height, width), dtype=np.float32)
    req = np.zeros((height, width), dtype=np.uint8)

    if res_bts is not None:
        m_sand = (res_clip == 0x3) & (res_bts >= 0x80) & (res_bts <= 0x85)
        if np.any(m_sand):
            # Quicksand / falling sand (3/80..85) slows movement and traps morph ball; prefer dry routes.
            extra[m_sand] = 8.0
            if height > 1:
                extra[:-1, :][m_sand[1:, :]] += 4.0
        m_ceil_slope = (res_clip == 0x1) & ((res_bts & 0x80) != 0)
        if np.any(m_ceil_slope):
            # Ceiling slopes (0x1 with Y-flip bit 7) obstruct standing Samus overhead;
            # prefer adjacent open air columns rather than slicing upward through half-ceilings.
            extra[m_ceil_slope] += 6.0
            # A ceiling slope sitting directly atop a solid/breakable tile leaves < 12px
            # of clearance (impassable even morphed); exclude it from traversable space.
            if height > 1:
                below_blocking = np.isin(res_clip[1:, :], (0x8, 0xA, 0xC, 0xE, 0xF))
                pinched_ceil = np.zeros((height, width), dtype=bool)
                pinched_ceil[:-1, :] = m_ceil_slope[:-1, :] & below_blocking
                if np.any(pinched_ceil):
                    base_open &= ~pinched_ceil

    m_b = res_clip == 0xB
    if res_bts is None:
        m_crumble = m_b
    else:
        m_crumble = m_b & (res_bts <= 0x07)
        if caps.speed_booster:
            m_b_speed = m_b & np.isin(res_bts, (0x0E, 0x0F, 0x84, 0x85))
            if np.any(m_b_speed):
                base_open |= m_b_speed
                extra[m_b_speed] = 60.0
                req[m_b_speed] = _REQ_SPEED
    if np.any(m_crumble):
        base_open |= m_crumble
        extra[m_crumble] = 0.5

    if allow_spikes:
        m_spike = res_clip == 0xA
        if np.any(m_spike):
            base_open |= m_spike
            extra[m_spike] = 20.0

    m_c = res_clip == 0xC
    if np.any(m_c):
        if res_bts is None:
            base_open |= m_c
            extra[m_c] = 1.5
            req[m_c] = _REQ_SHOOT
        else:
            m_shot = m_c & ((res_bts <= 0x07) | (res_bts >= 0x40))
            if np.any(m_shot):
                base_open |= m_shot
                extra[m_shot] = 1.5
                req[m_shot] = _REQ_SHOOT
            # Closed gate body (0xC:0x10) with an adjacent Blue Gate beam switch (0xC:0x46..0x47)
            # opens with regular Beam even when supers == 0 (e.g. Upper Norfair Farming Room 0xAF72).
            m_gate_body = m_c & (res_bts == 0x10)
            m_blue_sw = m_c & ((res_bts == 0x46) | (res_bts == 0x47))
            if np.any(m_gate_body) and np.any(m_blue_sw):
                sw_ys, sw_xs = np.nonzero(m_blue_sw)
                gb_ys, gb_xs = np.nonzero(m_gate_body)
                for gy, gx in zip(gb_ys, gb_xs):
                    if np.any((np.abs(sw_ys - gy) <= 5) & (np.abs(sw_xs - gx) <= 2)):
                        base_open[gy, gx] = True
                        extra[gy, gx] = 1.5
                        req[gy, gx] = _REQ_SHOOT
            if caps.hyper_beam or caps.power_bombs:
                m_pb = m_c & ((res_bts == 0x08) | (res_bts == 0x09))
                if np.any(m_pb):
                    base_open |= m_pb
                    if caps.hyper_beam:
                        extra[m_pb] = 1.5
                        req[m_pb] = _REQ_SHOOT
                    else:
                        extra[m_pb] = 3.5
                        req[m_pb] = _REQ_PB
            if caps.hyper_beam or caps.supers:
                m_sup = m_c & ((res_bts == 0x0A) | (res_bts == 0x0B) | (res_bts == 0x10))
                if np.any(m_sup):
                    base_open |= m_sup
                    if caps.hyper_beam:
                        extra[m_sup] = 1.5
                        req[m_sup] = _REQ_SHOOT
                    else:
                        extra[m_sup] = 2.5
                        req[m_sup] = _REQ_SUPER
            if caps.speed_booster:
                m_spd = m_c & ((res_bts == 0x0C) | (res_bts == 0x0D))
                if np.any(m_spd):
                    base_open |= m_spd
                    extra[m_spd] = 2.5
                    req[m_spd] = _REQ_SPEED
            if caps.screw_attack or caps.speed_booster:
                m_scr = m_c & ((res_bts == 0x0E) | (res_bts == 0x0F))
                if np.any(m_scr):
                    base_open |= m_scr
                    extra[m_scr] = 2.5
                    if caps.speed_booster and not caps.screw_attack:
                        req[m_scr] = _REQ_SPEED

    if caps.grapple and res_bts is not None:
        m_grap = (res_clip == 0xE) & (res_bts <= 0x02)
        if np.any(m_grap):
            base_open |= m_grap
            extra[m_grap] = 3.0
            req[m_grap] = _REQ_GRAPPLE

    if caps.hyper_beam or caps.bombs or caps.power_bombs:
        m_f = res_clip == 0xF
        if np.any(m_f):
            m_bomb = m_f if res_bts is None else (m_f & (res_bts <= 0x07))
            if np.any(m_bomb):
                base_open |= m_bomb
                if caps.hyper_beam:
                    extra[m_bomb] = 1.5
                    req[m_bomb] = _REQ_SHOOT
                elif caps.bombs:
                    extra[m_bomb] = 18.0
                    req[m_bomb] = _REQ_BOMB
                else:
                    extra[m_bomb] = 22.0
                    req[m_bomb] = _REQ_PB

    if caps.screw_attack and res_bts is not None:
        # Never-respawning 0xF bomb blocks (bts 0x01/0x03/0x07, e.g. Parlor F:01/F:03,
        # Pillar Room F:07) and their extensions break on Screw Attack spin contact —
        # unless pinched inside a 1-tile-tall morph tunnel (solid 0x8 directly above &
        # below) where Samus cannot spin-jump and must still use Bombs/PB.
        m_screw = (res_clip == 0xF) & (
            (res_bts == 0x01) | (res_bts == 0x03) | (res_bts == 0x07)
        )
        if np.any(m_screw):
            pinched_1tile = np.zeros((height, width), dtype=bool)
            if height > 2:
                pinched_1tile[1:-1, :] = (
                    (res_clip[:-2, :] == 0x8) & (res_clip[2:, :] == 0x8)
                )
            m_screw_open = m_screw & (~pinched_1tile)
            if np.any(m_screw_open):
                base_open |= m_screw_open
                extra[m_screw_open] = 2.5
                req[m_screw_open] = 0

    above_blocked = np.ones((height, width), dtype=bool)
    if height > 1:
        # Crumble blocks (0xB) are solid from below, so tiles directly underneath lack standing headroom.
        above_blocked[1:, :] = (~base_open[:-1, :]) | m_crumble[:-1, :]
    below_blocked = np.ones((height, width), dtype=bool)
    if height > 1:
        below_blocked[:-1, :] = ~base_open[1:, :]

    morph_only = base_open & above_blocked & below_blocked
    if caps.morph:
        final_open = base_open.copy()
        req[morph_only] |= _REQ_MORPH
        # 2-tile-tall horizontal corridors (32px < 42px standing height) need Morph Ball
        # (do not block final_open when Morph is absent since spin-jump can squeeze through).
        if height > 2:
            above2_blocked = np.ones((height, width), dtype=bool)
            above2_blocked[2:, :] = (~base_open[:-2, :]) | m_crumble[:-2, :]
            low_2tile_floor = base_open & below_blocked & ~above_blocked & above2_blocked
            req[low_2tile_floor] |= _REQ_MORPH
        if res_bts is not None and height > 1:
            # 1-tile gaps between overhead crumble pillars and slow quicksand (3/81) benefit from Morph Ball.
            below_sand = np.zeros((height, width), dtype=bool)
            below_sand[:-1, :] = (res_clip[1:, :] == 0x3) & (res_bts[1:, :] == 0x81)
            req[base_open & above_blocked & below_sand] |= _REQ_MORPH
    else:
        final_open = base_open & ~morph_only

    # Floor slopes (clip 0x1 without Y-flip bit 7) and solid/breakable tiles below provide footing.
    if res_bts is None:
        is_floor_slope = res_clip == 0x1
    else:
        is_floor_slope = (res_clip == 0x1) & ((res_bts & 0x80) == 0)

    support_tile = (~base_open) | _FLOOR_SUPPORT_LUT[res_clip & 0xF]
    if not allow_spikes:
        # Floor spikes (0xA) deal 60 contact damage on landing; never treat them as safe footing.
        support_tile = support_tile & (res_clip != 0xA)
    below_support = np.ones((height, width), dtype=bool)
    if height > 1:
        below_support[:-1, :] = support_tile[1:, :]

    grounded = final_open & (below_support | is_floor_slope)

    # Vertical distance in tiles above the nearest floor/slope support below.
    air_height = np.zeros((height, width), dtype=np.int16)
    for y in range(height - 2, -1, -1):
        in_air = final_open[y] & (~grounded[y])
        air_height[y] = np.where(in_air, air_height[y + 1] + 1, 0)

    # Solid/climbable wall within 1-2 tiles horizontally (plus 1-tile diagonal ledge/overhang corners).
    # Exclude spikes (0xA) when allow_spikes=False so climbing paths do not hug spike walls.
    solid_wall = ~base_open
    climb_wall = solid_wall & (res_clip != 0xA) if not allow_spikes else solid_wall
    near_wall = np.zeros((height, width), dtype=bool)
    if width > 1:
        near_wall[:, 1:] |= climb_wall[:, :-1]
        near_wall[:, :-1] |= climb_wall[:, 1:]
    if width > 2:
        near_wall[:, 2:] |= climb_wall[:, :-2]
        near_wall[:, :-2] |= climb_wall[:, 2:]
    if height > 1 and width > 1:
        # Only count upper-diagonal corners as wall-jump walls when the tile directly
        # above is open air; flat horizontal ceilings (e.g. The Moat, Swiss Cheese Room
        # overhangs) are not climbable walls.
        open_above = np.ones((height, width), dtype=bool)
        open_above[1:, :] = ~solid_wall[:-1, :]
        near_wall[1:, 1:] |= climb_wall[:-1, :-1] & open_above[1:, 1:]
        near_wall[1:, :-1] |= climb_wall[:-1, 1:] & open_above[1:, :-1]
        near_wall[:-1, 1:] |= climb_wall[1:, :-1]
        near_wall[:-1, :-1] |= climb_wall[1:, 1:]

    if res_bts is not None:
        solid_or_ceil = solid_wall | ((res_clip == 0x1) & ((res_bts & 0x80) != 0))
    else:
        solid_or_ceil = solid_wall
    under_overhang = np.zeros((height, width), dtype=bool)
    if height > 1:
        under_overhang[1:, :] |= solid_or_ceil[:-1, :]
    if height > 2:
        under_overhang[2:, :] |= solid_or_ceil[:-2, :]

    # Overhang lips: solid or ceiling-slope tiles with open space directly below.
    # Vertical climbs flush alongside an overhang lip clip Samus's 16px hitbox on
    # the corner; penalize airborne tiles hugging the lip when an adjacent open
    # column exists so climbs keep >=1-tile lateral clearance. Without Space Jump,
    # exclude 1-tile-thick flat stepping platforms so normal jumps still step onto them.
    overhang_lip = np.zeros((height, width), dtype=bool)
    if height > 1:
        raw_lip = solid_or_ceil[:-1, :] & (~solid_or_ceil[1:, :])
        if caps.space_jump:
            overhang_lip[:-1, :] = raw_lip
        else:
            is_ceil_slope = (
                (res_clip == 0x1) & ((res_bts & 0x80) != 0)
                if res_bts is not None
                else np.zeros((height, width), dtype=bool)
            )
            thick_above = np.zeros((height, width), dtype=bool)
            thick_above[1:, :] = solid_or_ceil[:-1, :]
            overhang_lip[:-1, :] = raw_lip & (is_ceil_slope[:-1, :] | thick_above[:-1, :])
    hug_overhang = np.zeros((height, width), dtype=bool)
    if width > 2:
        left_lip = overhang_lip[:, :-2].copy()
        if height > 1:
            left_lip[1:, :] |= overhang_lip[:-1, :-2]
        hug_overhang[:, 1:-1] |= left_lip & final_open[:, 2:]
        right_lip = overhang_lip[:, 2:].copy()
        if height > 1:
            right_lip[1:, :] |= overhang_lip[:-1, 2:]
        hug_overhang[:, 1:-1] |= right_lip & final_open[:, :-2]

    # Horizontal+vertical normal jump-arc height from any grounded platform tile,
    # masked by final_open so jump arcs never pass through walls. Strictly capped
    # at max_jump_tiles - 1 (4 tiles without Hi-Jump, 6 with Hi-Jump) so shafts
    # hop between reachable stepping platforms without inventing impossible mid-air leaps.
    max_gap_v = max(3, max_jump_tiles - 1)
    jump_h = np.full((height, width), 99, dtype=np.int16)
    jump_h[grounded] = 0
    reach = grounded.copy()
    for step in range(1, max_gap_v + 1):
        up = np.zeros_like(reach)
        if height > 1:
            up[:-1, :] = reach[1:, :]
        up_h = up.copy()
        if width > 1:
            up_h[:, 1:] |= up[:, :-1]
            up_h[:, :-1] |= up[:, 1:]
        reach = up_h & final_open
        jump_h = np.where(reach & (jump_h > step), step, jump_h)

    eff_air = np.minimum(air_height, jump_h)
    ah_f = air_height.astype(np.float32)
    jh_f = jump_h.astype(np.float32)
    ah_clamped = np.minimum(ah_f, 20.0)

    if caps.space_jump:
        base_move = np.where(air_height == 0, 1.0, 1.2).astype(np.float32)
    else:
        low_air = (air_height >= 1) & (air_height <= max_jump_tiles)
        gap_jump_air = (air_height > max_jump_tiles) & (jump_h <= max_gap_v)
        high_air = eff_air > max_jump_tiles
        base_move = np.ones((height, width), dtype=np.float32)
        base_move = np.where(low_air, 1.0 + 0.18 * ah_f, base_move)
        base_move = np.where(gap_jump_air, 1.2 + 0.35 * jh_f, base_move)
        if caps.wall_jump:
            wall_climb = high_air & near_wall
            open_high = high_air & (~near_wall)
            base_move = np.where(wall_climb, 2.5 + 0.15 * ah_clamped, base_move)
            base_move = np.where(wall_climb & under_overhang, base_move + 3.0, base_move)
            base_move = np.where(open_high, 12.0 + 2.0 * ah_clamped, base_move)
        else:
            base_move = np.where(high_air, 12.0 + 2.0 * ah_clamped, base_move)

    step_cost = base_move + extra
    step_cost = np.where((air_height > 0) & (~morph_only) & hug_overhang, step_cost + 3.0, step_cost)
    fall_cost = np.ones((height, width), dtype=np.float32) + extra
    if caps.morph:
        morph_cost = 1.0 + extra + 2.0
        step_cost = np.where(morph_only, morph_cost, step_cost)
        fall_cost = np.where(morph_only, morph_cost, fall_cost)
    step_cost = np.where(final_open, step_cost, 0.0).astype(np.float32)
    fall_cost = np.where(final_open, fall_cost, 0.0).astype(np.float32)

    return _PhysicsGrid(
        traversable=final_open,
        step_cost=step_cost,
        fall_cost=fall_cost,
        req=req,
        air_height=air_height,
        near_wall=near_wall,
        max_jump_tiles=max_jump_tiles,
        downward_only=m_crumble,
        crumble_hext=(m_crumble & (clip_arr == 0x5)),
    )


def _build_traversal_grid(
    clip: Sequence[Sequence[int]] | np.ndarray,
    bts: Sequence[Sequence[int]] | np.ndarray | None,
    caps: InventoryCaps,
    allow_spikes: bool,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Return ``(traversable, step_cost, req_mask)`` arrays shaped ``(height, width)``."""
    grid = _build_physics_grid(clip, bts, caps, allow_spikes)
    return grid.traversable, grid.step_cost, grid.req


def is_grounded_tile(
    clip: Sequence[Sequence[int]] | np.ndarray,
    bts: Sequence[Sequence[int]] | np.ndarray | None,
    bx: int,
    by: int,
    *,
    caps: InventoryCaps | None = None,
    allow_spikes: bool = False,
) -> bool:
    """Return True if tile ``(bx, by)`` is traversable and directly supported by floor/slope."""
    clip_arr = np.asarray(clip, dtype=np.uint8)
    if clip_arr.ndim != 2 or clip_arr.size == 0:
        return False
    height, width = clip_arr.shape
    ix, iy = int(bx), int(by)
    if not (0 <= ix < width and 0 <= iy < height):
        return False
    bts_arr = None if bts is None else np.asarray(bts, dtype=np.uint8)
    use_caps = caps if caps is not None else InventoryCaps()

    c, b = _resolve_tile(clip_arr, bts_arr, ix, iy)
    ok, _cost, _mask = _classify_resolved_tile(c, b, use_caps, allow_spikes)
    if not ok:
        return False

    above_blocked = True
    if iy > 0:
        ac, ab = _resolve_tile(clip_arr, bts_arr, ix, iy - 1)
        above_blocked = not _classify_resolved_tile(ac, ab, use_caps, allow_spikes)[0]

    below_blocked = True
    below_support = True
    if iy + 1 < height:
        bc, bb = _resolve_tile(clip_arr, bts_arr, ix, iy + 1)
        below_open = _classify_resolved_tile(bc, bb, use_caps, allow_spikes)[0]
        below_blocked = not below_open
        below_support = below_blocked or (bc in _FLOOR_SUPPORT_CLIPS)

    if above_blocked and below_blocked and not use_caps.morph:
        return False
    is_floor_slope = (c == 0x1) and (b is None or (b & 0x80) == 0)
    return below_support or is_floor_slope


def _tile_air_height_single(
    clip_arr: np.ndarray,
    bts_arr: np.ndarray | None,
    bx: int,
    by: int,
    use_caps: InventoryCaps,
    allow_spikes: bool,
) -> int:
    """Return vertical distance in tiles from ``(bx, by)`` down to the nearest floor support."""
    height, width = clip_arr.shape
    ix, iy = int(bx), int(by)
    if not (0 <= ix < width and 0 <= iy < height):
        return height
    for dy in range(height - iy):
        ty = iy + dy
        c, b = _resolve_tile(clip_arr, bts_arr, ix, ty)
        ok, _cost, _mask = _classify_resolved_tile(c, b, use_caps, allow_spikes)
        if not ok:
            return max(0, dy - 1)
        if ty == height - 1:
            return dy
        if c == 0x1 and (b is None or (b & 0x80) == 0):
            return dy
        bc, bb = _resolve_tile(clip_arr, bts_arr, ix, ty + 1)
        if bc in _FLOOR_SUPPORT_CLIPS or not _classify_resolved_tile(bc, bb, use_caps, allow_spikes)[0]:
            return dy
    return height


def _min_dist_to_points(pt: tuple[int, int], points: Sequence[tuple[int, int]]) -> float:
    if not points:
        return float("inf")
    px, py = int(pt[0]), int(pt[1])
    return min(math.hypot(px - int(ex), py - int(ey)) for ex, ey in points)


def snap_split_point_to_ground(
    clip: Sequence[Sequence[int]] | np.ndarray,
    bts: Sequence[Sequence[int]] | np.ndarray | None,
    pts: Sequence[tuple[int, int]],
    idx: int,
    *,
    caps: InventoryCaps | None = None,
    allow_spikes: bool = False,
    avoid_px: Sequence[tuple[int, int]] = (),
    avoid_radius_px: float = 48.0,
) -> int:
    """Snap a proposed waypoint split index ``idx`` to the nearest safe grounded interior waypoint."""
    n = len(pts)
    if n < 3:
        return max(0, min(int(idx), max(0, n - 1)))
    target_idx = max(1, min(int(idx), n - 2))
    clip_arr = np.asarray(clip, dtype=np.uint8)
    bts_arr = None if bts is None else np.asarray(bts, dtype=np.uint8)
    use_caps = caps if caps is not None else InventoryCaps()

    px, py = pts[target_idx]
    if (
        is_grounded_tile(clip_arr, bts_arr, int(px) // 16, int(py) // 16, caps=use_caps, allow_spikes=allow_spikes)
        and _min_dist_to_points(pts[target_idx], avoid_px) >= avoid_radius_px
    ):
        return target_idx

    cum = [0.0]
    for (ax, ay), (bx, by) in zip(pts, pts[1:]):
        cum.append(cum[-1] + math.hypot(bx - ax, by - ay))
    target_arc = cum[target_idx]

    grounded_candidates = [
        j
        for j in range(1, n - 1)
        if is_grounded_tile(
            clip_arr,
            bts_arr,
            int(pts[j][0]) // 16,
            int(pts[j][1]) // 16,
            caps=use_caps,
            allow_spikes=allow_spikes,
        )
    ]
    if grounded_candidates:
        if avoid_px:
            safe_grounded = [
                j for j in grounded_candidates if _min_dist_to_points(pts[j], avoid_px) >= avoid_radius_px
            ]
            if safe_grounded:
                return min(safe_grounded, key=lambda j: (abs(cum[j] - target_arc), abs(j - target_idx)))
            return min(
                grounded_candidates,
                key=lambda j: (-_min_dist_to_points(pts[j], avoid_px), abs(cum[j] - target_arc), abs(j - target_idx)),
            )
        return min(grounded_candidates, key=lambda j: (abs(cum[j] - target_arc), abs(j - target_idx)))

    # Fallback when no interior vertex is strictly grounded: prefer lowest air height and enemy clearance.
    return min(
        range(1, n - 1),
        key=lambda j: (
            0 if (not avoid_px or _min_dist_to_points(pts[j], avoid_px) >= avoid_radius_px) else 1,
            _tile_air_height_single(
                clip_arr,
                bts_arr,
                int(pts[j][0]) // 16,
                int(pts[j][1]) // 16,
                use_caps,
                allow_spikes,
            ),
            abs(cum[j] - target_arc),
            abs(j - target_idx),
        ),
    )


def split_long_guide_legs(
    clip: Sequence[Sequence[int]] | np.ndarray,
    bts: Sequence[Sequence[int]] | np.ndarray | None,
    legs: Sequence[GuideLeg],
    *,
    max_arc_px: float = 1300.0,
    goal_radius_px: int = 24,
    caps: InventoryCaps | None = None,
    allow_spikes: bool = False,
    avoid_px: Sequence[tuple[int, int]] = (),
    avoid_radius_px: float = 48.0,
) -> list[GuideLeg]:
    """Split long guide legs at safe grounded/ledge waypoints instead of mid-air or on enemies."""
    clip_arr = np.asarray(clip, dtype=np.uint8)
    bts_arr = None if bts is None else np.asarray(bts, dtype=np.uint8)
    use_caps = caps if caps is not None else InventoryCaps()
    out: list[GuideLeg] = []

    def _split_one(leg: GuideLeg) -> None:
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
            # Prefer a safe grounded waypoint right at the base of a vertical climb after a flat run.
            for i in range(1, len(pts) - 1):
                if cum[i] >= 400.0 and pts[i + 1][1] < pts[i][1] - 32:
                    if (
                        is_grounded_tile(
                            clip_arr,
                            bts_arr,
                            int(pts[i][0]) // 16,
                            int(pts[i][1]) // 16,
                            caps=use_caps,
                            allow_spikes=allow_spikes,
                        )
                        and _min_dist_to_points(pts[i], avoid_px) >= avoid_radius_px
                    ):
                        split_idx = i
                        break
        if split_idx is None:
            half = total * 0.5
            mid_idx = min(range(1, len(pts) - 1), key=lambda i: abs(cum[i] - half))
            split_idx = snap_split_point_to_ground(
                clip_arr,
                bts_arr,
                pts,
                mid_idx,
                caps=use_caps,
                allow_spikes=allow_spikes,
                avoid_px=avoid_px,
                avoid_radius_px=avoid_radius_px,
            )

        first_pts = pts[: split_idx + 1]
        second_pts = pts[split_idx:]
        for sub_i, sub_pts in enumerate((first_pts, second_pts)):
            gx, gy = sub_pts[-1]
            sub_asc = sub_pts[-1][1] < sub_pts[0][1] - 32
            is_last = sub_i == 1
            sub_leg = GuideLeg(
                guide=sub_pts,
                ascending=sub_asc,
                needs_morph=leg.needs_morph,
                needs_bomb=leg.needs_bomb,
                needs_shoot=leg.needs_shoot,
                needs_power_bomb=leg.needs_power_bomb,
                needs_super=leg.needs_super,
                goal_x=leg.goal_x if is_last else (gx - goal_radius_px, gx + goal_radius_px),
                goal_y=leg.goal_y if is_last else (gy - goal_radius_px, gy + goal_radius_px),
                needs_wall_jump=leg.needs_wall_jump and sub_asc,
                needs_speed_booster=leg.needs_speed_booster,
                needs_grapple=leg.needs_grapple,
            )
            _split_one(sub_leg)

    for leg in legs:
        _split_one(leg)
    return out


def _nearest_traversable(
    traversable: np.ndarray,
    point: tuple[int, int],
) -> tuple[int, int] | None:
    if traversable.size == 0:
        return None
    height, width = traversable.shape
    start = (
        min(max(int(point[0]), 0), width - 1),
        min(max(int(point[1]), 0), height - 1),
    )
    if traversable[start[1], start[0]]:
        return start
    queue = deque([start])
    seen = {start}
    while queue:
        x, y = queue.popleft()
        if traversable[y, x]:
            return x, y
        for nxt in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
            nx, ny = nxt
            if 0 <= nx < width and 0 <= ny < height and nxt not in seen:
                seen.add(nxt)
                queue.append(nxt)
    return None


def _dijkstra_grid(
    traversable: np.ndarray,
    step_cost: np.ndarray,
    start: tuple[int, int],
    target: tuple[int, int],
    *,
    fall_cost: np.ndarray | None = None,
    downward_only: np.ndarray | None = None,
    crumble_hext: np.ndarray | None = None,
) -> list[tuple[int, int]] | None:
    source = _nearest_traversable(traversable, start)
    goal = _nearest_traversable(traversable, target)
    if source is None or goal is None:
        return None
    if source == goal:
        return [source]

    height, width = traversable.shape
    n = height * width
    tr = traversable.ravel().tolist()
    sc = step_cost.ravel().tolist()
    fc = sc if fall_cost is None else fall_cost.ravel().tolist()
    dw = None if downward_only is None else downward_only.ravel().tolist()
    hext = None if crumble_hext is None else crumble_hext.ravel().tolist()

    src_idx = source[1] * width + source[0]
    dst_idx = goal[1] * width + goal[0]
    inf = float("inf")
    dist = [inf] * n
    parent = [-1] * n
    dist[src_idx] = 0.0
    heap: list[tuple[float, int]] = [(0.0, src_idx)]
    heappop = heapq.heappop
    heappush = heapq.heappush
    wm1 = width - 1
    nw = n - width

    while heap:
        cost, u = heappop(heap)
        if u == dst_idx:
            break
        if cost > dist[u]:
            continue
        x = u % width
        dw_u = dw is not None and dw[u]
        if x:
            v = u - 1
            if tr[v] and (dw is None or not dw[v] or (dw_u and hext is not None and (hext[v] or hext[u]))):
                nc = cost + sc[v]
                if nc < dist[v]:
                    dist[v] = nc
                    parent[v] = u
                    heappush(heap, (nc, v))
        if x < wm1:
            v = u + 1
            if tr[v] and (dw is None or not dw[v] or (dw_u and hext is not None and (hext[v] or hext[u]))):
                nc = cost + sc[v]
                if nc < dist[v]:
                    dist[v] = nc
                    parent[v] = u
                    heappush(heap, (nc, v))
        if u >= width:
            v = u - width  # upward move
            if tr[v] and (dw is None or not dw[v]):
                nc = cost + sc[v]
                if nc < dist[v]:
                    dist[v] = nc
                    parent[v] = u
                    heappush(heap, (nc, v))
        if u < nw:
            v = u + width  # downward move (cheap fall under gravity)
            if tr[v]:
                nc = cost + fc[v]
                if nc < dist[v]:
                    dist[v] = nc
                    parent[v] = u
                    heappush(heap, (nc, v))

    if parent[dst_idx] == -1:
        return None
    path: list[tuple[int, int]] = []
    cur = dst_idx
    while cur != -1:
        path.append((cur % width, cur // width))
        cur = parent[cur]
    path.reverse()
    return path


def compute_distance_field(
    clip: Sequence[Sequence[int]] | np.ndarray,
    target_px: tuple[int, int],
    *,
    bts: Sequence[Sequence[int]] | np.ndarray | None = None,
    caps: InventoryCaps | None = None,
    allow_spikes: bool = False,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Compute a physics-aware reverse-Dijkstra cost-to-go field from every tile to ``target_px``.

    Returns ``(dist_grid, traversable, req)`` where ``dist_grid[y, x]`` is the
    minimum directional travel cost from tile ``(x, y)`` to ``target_px`` (or
    ``np.inf`` if unreachable).
    """
    use_caps = caps if caps is not None else InventoryCaps()
    grid = _build_physics_grid(clip, bts, use_caps, allow_spikes)
    height, width = grid.traversable.shape
    if height == 0 or width == 0:
        return np.zeros((0, 0), dtype=np.float32), grid.traversable, grid.req

    target_blk = (int(target_px[0]) // 16, int(target_px[1]) // 16)
    goal = _nearest_traversable(grid.traversable, target_blk)
    if goal is None:
        return np.full((height, width), np.inf, dtype=np.float32), grid.traversable, grid.req

    n = height * width
    tr = grid.traversable.ravel().tolist()
    sc = grid.step_cost.ravel().tolist()
    fc = grid.fall_cost.ravel().tolist()
    dw = grid.downward_only.ravel().tolist()
    hext = None if grid.crumble_hext is None else grid.crumble_hext.ravel().tolist()

    dst_idx = goal[1] * width + goal[0]
    inf = float("inf")
    dist = [inf] * n
    dist[dst_idx] = 0.0
    heap: list[tuple[float, int]] = [(0.0, dst_idx)]
    heappop = heapq.heappop
    heappush = heapq.heappush
    wm1 = width - 1
    nw = n - width

    # Reverse edges v -> u:
    # - horizontal (v = u - 1 or u + 1) and upward (v = u + width) use sc[u] (blocked into crumble blocks,
    #   except stepping horizontally across a multi-tile crumble block's 0x5 extension once on it)
    # - downward fall (v = u - width -> u) uses fc[u]
    while heap:
        cost, u = heappop(heap)
        if cost > dist[u]:
            continue
        x = u % width
        if not dw[u]:
            cs = cost + sc[u]
            if x:
                v = u - 1
                if tr[v] and cs < dist[v]:
                    dist[v] = cs
                    heappush(heap, (cs, v))
            if x < wm1:
                v = u + 1
                if tr[v] and cs < dist[v]:
                    dist[v] = cs
                    heappush(heap, (cs, v))
            if u < nw:
                v = u + width
                if tr[v] and cs < dist[v]:
                    dist[v] = cs
                    heappush(heap, (cs, v))
        elif hext is not None:
            cs = cost + sc[u]
            if x:
                v = u - 1
                if tr[v] and dw[v] and (hext[u] or hext[v]) and cs < dist[v]:
                    dist[v] = cs
                    heappush(heap, (cs, v))
            if x < wm1:
                v = u + 1
                if tr[v] and dw[v] and (hext[u] or hext[v]) and cs < dist[v]:
                    dist[v] = cs
                    heappush(heap, (cs, v))
        if u >= width:
            v = u - width
            cf = cost + fc[u]
            if tr[v] and cf < dist[v]:
                dist[v] = cf
                heappush(heap, (cf, v))

    dist_grid = np.asarray(dist, dtype=np.float32).reshape((height, width))
    return dist_grid, grid.traversable, grid.req


def grid_path_inventory(
    clip: Sequence[Sequence[int]] | np.ndarray,
    start: tuple[int, int],
    target: tuple[int, int],
    *,
    bts: Sequence[Sequence[int]] | np.ndarray | None = None,
    caps: InventoryCaps | None = None,
    allow_spikes: bool = False,
) -> list[tuple[int, int]] | None:
    """Weighted 4-connected Dijkstra over SM clipdata+BTS gated by ``caps``."""
    use_caps = caps if caps is not None else InventoryCaps()
    grid = _build_physics_grid(clip, bts, use_caps, allow_spikes)
    return _dijkstra_grid(
        grid.traversable,
        grid.step_cost,
        start,
        target,
        fall_cost=grid.fall_cost,
        downward_only=grid.downward_only,
        crumble_hext=grid.crumble_hext,
    )


def _split_vertical_legs(
    tile_path: Sequence[tuple[int, int]],
    reversal_px: int = _REVERSAL_PX,
    *,
    air_height: np.ndarray | None = None,
) -> list[tuple[int, int, bool]]:
    """Split a tile path into ``(start_idx, end_idx_inclusive, ascending)`` slices on vertical reversals."""
    if not tile_path:
        return []
    ys = [by * 16 + 8 for _bx, by in tile_path]
    legs: list[tuple[int, int, bool]] = []
    seg_start = 0
    trend = 0  # -1 = ascending (y decreasing), +1 = descending (y increasing)
    min_y = max_y = ys[0]
    ext_y = ys[0]
    ext_idx = 0

    def _better_plateau(i: int, cur_idx: int) -> bool:
        if air_height is None:
            return True
        bx, by = tile_path[i]
        cx, cy = tile_path[cur_idx]
        return int(air_height[by, bx]) <= int(air_height[cy, cx])

    for i, y in enumerate(ys):
        if trend == 0:
            if y < min_y:
                min_y = y
            if y > max_y:
                max_y = y
            if max_y - y >= reversal_px:
                trend = -1
                ext_y = y
                ext_idx = i
            elif y - min_y >= reversal_px:
                trend = 1
                ext_y = y
                ext_idx = i
        elif trend == -1:
            if y < ext_y or (y == ext_y and _better_plateau(i, ext_idx)):
                ext_y = y
                ext_idx = i
            elif y - ext_y >= reversal_px:
                legs.append((seg_start, ext_idx, True))
                seg_start = ext_idx
                trend = 1
                ext_y = y
                ext_idx = i
        else:
            if y > ext_y or (y == ext_y and _better_plateau(i, ext_idx)):
                ext_y = y
                ext_idx = i
            elif ext_y - y >= reversal_px:
                legs.append((seg_start, ext_idx, False))
                seg_start = ext_idx
                trend = -1
                ext_y = y
                ext_idx = i

    if trend == -1:
        final_asc = True
    elif trend == 1:
        final_asc = False
    else:
        final_asc = ys[-1] < ys[seg_start] - 16
    legs.append((seg_start, len(tile_path) - 1, final_asc))
    return legs


def build_guide_legs(
    clip: Sequence[Sequence[int]] | np.ndarray,
    start_px: tuple[int, int],
    target_px: tuple[int, int],
    *,
    bts: Sequence[Sequence[int]] | np.ndarray | None = None,
    caps: InventoryCaps | None = None,
    goal_radius_px: int = 16,
    allow_spikes: bool = False,
) -> list[GuideLeg]:
    """Build pixel-waypoint :class:`GuideLeg` slices from ``start_px`` to ``target_px``.

    Up-then-down (or down-then-up) routes that reverse vertical direction by at
    least 48 px are split into separate ascending vs horizontal/descending legs.
    """
    use_caps = caps if caps is not None else InventoryCaps()
    grid = _build_physics_grid(clip, bts, use_caps, allow_spikes)
    start_blk = (int(start_px[0]) // 16, int(start_px[1]) // 16)
    target_blk = (int(target_px[0]) // 16, int(target_px[1]) // 16)
    tile_path = _dijkstra_grid(
        grid.traversable,
        grid.step_cost,
        start_blk,
        target_blk,
        fall_cost=grid.fall_cost,
        downward_only=grid.downward_only,
        crumble_hext=grid.crumble_hext,
    )
    if not tile_path:
        return []

    out: list[GuideLeg] = []
    max_jump_px = grid.max_jump_tiles * 16
    for seg_start, seg_end, ascending in _split_vertical_legs(tile_path, air_height=grid.air_height):
        sub = tile_path[seg_start : seg_end + 1]
        mask = 0
        for bx, by in sub:
            mask |= int(grid.req[by, bx])
        traverses_high_wall_climb = any(
            by < py and int(grid.air_height[by, bx]) > grid.max_jump_tiles and bool(grid.near_wall[by, bx])
            for (_px, py), (bx, by) in zip(sub, sub[1:])
        )
        climb_px = (sub[0][1] - sub[-1][1]) * 16
        needs_wall_jump = (not use_caps.space_jump) and (
            traverses_high_wall_climb or (ascending and climb_px > max_jump_px)
        )
        grid_h, grid_w = grid.traversable.shape
        needs_morph_flag = bool(mask & _REQ_MORPH)
        morph_chimney_up = needs_morph_flag and any(
            by < py
            and (bx <= 0 or not bool(grid.traversable[by, bx - 1]))
            and (bx + 1 >= grid_w or not bool(grid.traversable[by, bx + 1]))
            for (_px, py), (bx, by) in zip(sub, sub[1:])
        )
        needs_bomb_flag = bool(mask & _REQ_BOMB) or (morph_chimney_up and use_caps.bombs)
        needs_pb_flag = bool(mask & _REQ_PB) or (
            morph_chimney_up and (not use_caps.bombs) and use_caps.power_bombs
        )
        compressed = _compress_path(sub)
        guide_pts = tuple((int(bx) * 16 + 8, int(by) * 16 + 8) for bx, by in compressed)
        if len(guide_pts) == 1:
            guide_pts = (guide_pts[0], guide_pts[0])
        gx, gy = guide_pts[-1]
        out.append(
            GuideLeg(
                guide=guide_pts,
                ascending=ascending,
                needs_morph=needs_morph_flag,
                needs_bomb=needs_bomb_flag,
                needs_shoot=bool(mask & _REQ_SHOOT),
                needs_power_bomb=needs_pb_flag,
                needs_super=bool(mask & _REQ_SUPER),
                goal_x=(gx - goal_radius_px, gx + goal_radius_px),
                goal_y=(gy - goal_radius_px, gy + goal_radius_px),
                needs_wall_jump=needs_wall_jump,
                needs_speed_booster=bool(mask & _REQ_SPEED),
                needs_grapple=bool(mask & _REQ_GRAPPLE),
            )
        )
    return out
