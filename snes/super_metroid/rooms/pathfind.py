"""Grid pathfinding and capability-aware room-graph search."""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass
import heapq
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

_REQ_SHOOT = 1 << 0
_REQ_BOMB = 1 << 1
_REQ_PB = 1 << 2
_REQ_SUPER = 1 << 3
_REQ_MORPH = 1 << 4

_REVERSAL_PX = 48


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


def inventory_caps_from_state(state: Any) -> InventoryCaps:
    """Read :class:`InventoryCaps` directly from state bitmasks and ammo counts."""
    items = int(getattr(state, "collected_items", 0)) | int(getattr(state, "equipped_items", 0))
    beams = int(getattr(state, "collected_beams", 0)) | int(getattr(state, "equipped_beams", 0))
    return InventoryCaps(
        morph=bool(items & _ITEM_MORPH),
        bombs=bool(items & _ITEM_BOMBS),
        power_bombs=int(getattr(state, "power_bombs", 0)) > 0,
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
        return True, 0.5, 0
    if clip_val == 0xC:
        if bts_val is None or 0x00 <= bts_val <= 0x07 or 0x40 <= bts_val <= 0x43:
            return True, 1.5, _REQ_SHOOT
        if bts_val in (0x08, 0x09):
            return caps.power_bombs, 3.5, _REQ_PB
        if bts_val in (0x0A, 0x0B):
            return caps.supers, 2.5, _REQ_SUPER
        if bts_val in (0x0C, 0x0D):
            return caps.speed_booster, 2.5, 0
        if bts_val in (0x0E, 0x0F):
            return caps.screw_attack or caps.speed_booster, 2.5, 0
        return False, 0.0, 0
    if clip_val == 0xE:
        if bts_val in (0x00, 0x01, 0x02):
            return caps.grapple, 3.0, 0
        return False, 0.0, 0
    if clip_val == 0xF:
        if bts_val is None or 0x00 <= bts_val <= 0x07:
            if caps.bombs:
                return True, 3.0, _REQ_BOMB
            if caps.power_bombs:
                return True, 3.5, _REQ_PB
        return False, 0.0, 0
    if clip_val == 0xA:
        return (True, 20.0, 0) if allow_spikes else (False, 0.0, 0)
    return False, 0.0, 0


def _build_traversal_grid(
    clip: Sequence[Sequence[int]] | np.ndarray,
    bts: Sequence[Sequence[int]] | np.ndarray | None,
    caps: InventoryCaps,
    allow_spikes: bool,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Return ``(traversable, step_cost, req_mask)`` arrays shaped ``(height, width)``."""
    clip_arr = np.asarray(clip, dtype=np.uint8)
    if clip_arr.ndim != 2 or clip_arr.size == 0:
        empty_b = np.zeros((0, 0), dtype=bool)
        return empty_b, np.zeros((0, 0), dtype=np.float32), np.zeros((0, 0), dtype=np.uint8)
    bts_arr = None if bts is None else np.asarray(bts, dtype=np.uint8)
    if bts_arr is not None and bts_arr.shape != clip_arr.shape:
        raise ValueError(f"bts shape {bts_arr.shape} does not match clip shape {clip_arr.shape}")

    height, width = clip_arr.shape
    base_open = np.zeros((height, width), dtype=bool)
    extra = np.zeros((height, width), dtype=np.float32)
    req = np.zeros((height, width), dtype=np.uint8)

    for y in range(height):
        for x in range(width):
            c, b = _resolve_tile(clip_arr, bts_arr, x, y)
            ok, add_cost, mask = _classify_resolved_tile(c, b, caps, allow_spikes)
            if ok:
                base_open[y, x] = True
                extra[y, x] = add_cost
                req[y, x] = mask

    final_open = np.zeros((height, width), dtype=bool)
    step_cost = np.zeros((height, width), dtype=np.float32)
    for y in range(height):
        for x in range(width):
            if not base_open[y, x]:
                continue
            above_blocked = (y == 0) or (not base_open[y - 1, x])
            below_blocked = (y == height - 1) or (not base_open[y + 1, x])
            if above_blocked and below_blocked:
                if not caps.morph:
                    continue
                final_open[y, x] = True
                step_cost[y, x] = 1.0 + extra[y, x] + 2.0
                req[y, x] |= _REQ_MORPH
            else:
                final_open[y, x] = True
                base_move = 1.0 if below_blocked else 1.1
                step_cost[y, x] = base_move + extra[y, x]

    return final_open, step_cost, req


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
) -> list[tuple[int, int]] | None:
    source = _nearest_traversable(traversable, start)
    goal = _nearest_traversable(traversable, target)
    if source is None or goal is None:
        return None
    if source == goal:
        return [source]

    height, width = traversable.shape
    dist: dict[tuple[int, int], float] = {source: 0.0}
    parent: dict[tuple[int, int], tuple[int, int] | None] = {source: None}
    heap: list[tuple[float, int, int]] = [(0.0, source[0], source[1])]

    while heap:
        cost, x, y = heapq.heappop(heap)
        if (x, y) == goal:
            break
        if cost > dist.get((x, y), float("inf")):
            continue
        for nx, ny in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
            if not (0 <= nx < width and 0 <= ny < height):
                continue
            if not traversable[ny, nx]:
                continue
            ncost = cost + float(step_cost[ny, nx])
            if ncost < dist.get((nx, ny), float("inf")):
                dist[(nx, ny)] = ncost
                parent[(nx, ny)] = (x, y)
                heapq.heappush(heap, (ncost, nx, ny))

    if goal not in parent:
        return None
    path: list[tuple[int, int]] = []
    cursor: tuple[int, int] | None = goal
    while cursor is not None:
        path.append(cursor)
        cursor = parent[cursor]
    path.reverse()
    return path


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
    traversable, step_cost, _req = _build_traversal_grid(clip, bts, use_caps, allow_spikes)
    return _dijkstra_grid(traversable, step_cost, start, target)


def _split_vertical_legs(
    tile_path: Sequence[tuple[int, int]],
    reversal_px: int = _REVERSAL_PX,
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
            if y <= ext_y:
                ext_y = y
                ext_idx = i
            elif y - ext_y >= reversal_px:
                legs.append((seg_start, ext_idx, True))
                seg_start = ext_idx
                trend = 1
                ext_y = y
                ext_idx = i
        else:
            if y >= ext_y:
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
    traversable, step_cost, req = _build_traversal_grid(clip, bts, use_caps, allow_spikes)
    start_blk = (int(start_px[0]) // 16, int(start_px[1]) // 16)
    target_blk = (int(target_px[0]) // 16, int(target_px[1]) // 16)
    tile_path = _dijkstra_grid(traversable, step_cost, start_blk, target_blk)
    if not tile_path:
        return []

    out: list[GuideLeg] = []
    for seg_start, seg_end, ascending in _split_vertical_legs(tile_path):
        sub = tile_path[seg_start : seg_end + 1]
        mask = 0
        for bx, by in sub:
            mask |= int(req[by, bx])
        compressed = _compress_path(sub)
        guide_pts = tuple((int(bx) * 16 + 8, int(by) * 16 + 8) for bx, by in compressed)
        if len(guide_pts) == 1:
            guide_pts = (guide_pts[0], guide_pts[0])
        gx, gy = guide_pts[-1]
        out.append(
            GuideLeg(
                guide=guide_pts,
                ascending=ascending,
                needs_morph=bool(mask & _REQ_MORPH),
                needs_bomb=bool(mask & _REQ_BOMB),
                needs_shoot=bool(mask & _REQ_SHOOT),
                needs_power_bomb=bool(mask & _REQ_PB),
                needs_super=bool(mask & _REQ_SUPER),
                goal_x=(gx - goal_radius_px, gx + goal_radius_px),
                goal_y=(gy - goal_radius_px, gy + goal_radius_px),
            )
        )
    return out
