"""Tier 0 real-time reactive neural navigator for Super Metroid Map Rando.

Wraps the analytical PyTorch network :class:`DirectWeightReactiveNet`
(:mod:`super_metroid.direct_weights.circuit_compiler`) with live ``$7F`` WRAM
clipdata+BTS perception, capability-gated distance-field compassing, and
deterministic Map Rando overlays (Space Jump cadence, ammo-door weapon
selection / beam cancel / Power Bomb doors, Chozo orb / breakable handling,
and elevator boarding).

When a room traversal exceeds reactive capabilities (e.g. tall single-wall
wall-jump spires, shinesparks, or intricate bomb puzzles), :func:`run_reactive_nav`
fails fast on stall or damage and returns the closest **grounded, non-hurt,
ordinary** progress snapshot so Tier 1 search/skills can solve only the tail.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import heapq
import math
from pathlib import Path
import time
from typing import Any

import numpy as np
import torch

from retro_harness.actions import buttons
from retro_harness.controls import sanitize_action
from super_metroid import plm, ram
from super_metroid.combat.enemies.scan import Enemy, list_enemies
from super_metroid.direct_weights.circuit_compiler import (
    BTN,
    GRID_CENTER,
    GRID_CHANNELS,
    GRID_SIZE,
    N_BUTTONS,
    SC,
    SCALAR_DIM,
    SNES12_NAMES,
    DirectWeightReactiveNet,
    compile_reactive_weights,
    load_reactive_weights,
)
from super_metroid.paths import MODELS_DIR
from super_metroid.review.vod_model import _CROUCH_POSES, _MORPH_POSES, _WALL_JUMP_POSES
from super_metroid.rooms import pathfind
from super_metroid.routes.controller_common import POSE_ELEVATOR, space_jump_want_a

TILE_PX = 16
DEFAULT_WEIGHTS_PATH = MODELS_DIR / "direct_weights" / "reactive_circuit_net.pt"

_ADDR_GAME_CLOCK_FRAMES = 0x09DA
_ADDR_SAMUS_INPUT_HANDLER = 0x0A42
_SAMUS_INPUT_LOCKED = 0xE8CD
_SAMUS_INPUT_NORMAL = 0xE695

_RUNNING_MTYPE = 1
_SPIN_JUMP_MTYPE = 3
_WALL_JUMP_MTYPE = 20
_WALL_PINNED_MTYPE = 21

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

_WEAPON_BEAM = 0
_WEAPON_MISSILE = 1
_WEAPON_SUPER = 2
_WEAPON_POWER_BOMB = 3

_AMMO_LOCK_COLORS = frozenset({"red", "green", "yellow"})
_BEAM_LOCK_COLORS = frozenset(
    {"blue", "beam", "charge", "ice", "wave", "spazer", "plasma"}
)


@dataclass
class ReactiveNavResult:
    """Outcome of a Tier 0 reactive neural navigation attempt."""

    reached: bool
    frames: int
    reason: str
    actions: np.ndarray
    best_dist_tiles: float
    start_dist_tiles: float
    best_snapshot: bytes | None
    best_actions_prefix_len: int
    damage_taken: int
    last_in_room_px: tuple[int, int] | None = None
    exit_door_def_ptr: int = 0


@dataclass
class LiveNavField:
    """Live ``$7F`` clipdata+BTS spatial masks and reverse-Dijkstra distance field."""

    width: int
    height: int
    clip: np.ndarray
    bts: np.ndarray
    res_clip: np.ndarray
    ceil_slope: np.ndarray
    floor_slope: np.ndarray
    solid_pad: np.ndarray
    door_pad: np.ndarray
    traversable: np.ndarray
    req_mask: np.ndarray
    dist_grid: np.ndarray
    target_blk: tuple[int, int]
    allow_spikes: bool
    has_breakables_on_grid: bool


@lru_cache(maxsize=4)
def _load_reactive_net_cached(resolved_path: str | None) -> DirectWeightReactiveNet:
    path = Path(resolved_path) if resolved_path is not None else DEFAULT_WEIGHTS_PATH
    if path.is_file():
        try:
            net, _meta = load_reactive_weights(path)
            net.eval()
            return net
        except Exception:
            pass
    net, _meta = compile_reactive_weights()
    net.eval()
    return net


def load_reactive_net(weights_path: Path | str | None = None) -> DirectWeightReactiveNet:
    """Return a cached :class:`DirectWeightReactiveNet` in eval mode.

    Loads ``models/direct_weights/reactive_circuit_net.pt`` (or ``weights_path``)
    when present and compatible, otherwise falls back to the zero-training
    analytical compiler :func:`compile_reactive_weights`.
    """
    key = str(Path(weights_path).resolve()) if weights_path is not None else None
    return _load_reactive_net_cached(key)


# ---------------------------------------------------------------------------
# Live $7F clipdata+BTS grid & capability-aware distance field
# ---------------------------------------------------------------------------


def _resolve_clip_bts_arrays(
    clip: np.ndarray,
    bts: np.ndarray | None,
) -> tuple[np.ndarray, np.ndarray | None]:
    """Resolve 0x5 (H-ext) and 0xD (V-ext) tiles to their anchor (clip, bts)."""
    res_clip = clip.copy()
    res_bts = bts.copy() if bts is not None else None
    ext_ys, ext_xs = np.where((clip == 0x5) | (clip == 0xD))
    for y_raw, x_raw in zip(ext_ys.tolist(), ext_xs.tolist()):
        c, b = pathfind._resolve_tile(clip, bts, x_raw, y_raw)
        res_clip[y_raw, x_raw] = c
        if res_bts is not None:
            res_bts[y_raw, x_raw] = 0 if b is None else b
    return res_clip, res_bts


def _reverse_distance_field(
    traversable: np.ndarray,
    step_cost: np.ndarray,
    target_blk: tuple[int, int],
    *,
    ceil_slope: np.ndarray | None = None,
    floor_slope: np.ndarray | None = None,
) -> np.ndarray:
    """Compute weighted 4-connected distance (in tile units) from every tile to ``target_blk``."""
    h, w = traversable.shape
    dist = np.full((h, w), np.inf, dtype=np.float32)
    if h == 0 or w == 0:
        return dist

    tx = max(0, min(w - 1, int(target_blk[0])))
    ty = max(0, min(h - 1, int(target_blk[1])))

    heap: list[tuple[float, int, int]] = []
    # Seed target tile and immediate walkable neighbors (handles door caps & item pedestals).
    for dy in range(-2, 3):
        for dx in range(-2, 3):
            nx, ny = tx + dx, ty + dy
            if 0 <= nx < w and 0 <= ny < h and traversable[ny, nx]:
                d0 = float(abs(dx) + abs(dy))
                if d0 < dist[ny, nx]:
                    dist[ny, nx] = d0
                    heapq.heappush(heap, (d0, nx, ny))

    if not heap:
        nearest = pathfind._nearest_traversable(traversable, (tx, ty))
        if nearest is None:
            return dist
        nx, ny = nearest
        dist[ny, nx] = 0.0
        heapq.heappush(heap, (0.0, nx, ny))

    while heap:
        d, x, y = heapq.heappop(heap)
        if d > float(dist[y, x]) + 1e-5:
            continue
        for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if not (0 <= nx < w and 0 <= ny < h):
                continue
            if not traversable[ny, nx]:
                continue
            if ceil_slope is not None and floor_slope is not None:
                # Reverse expansion (x, y) -> (nx, ny) corresponds to forward step (nx, ny) -> (x, y).
                if ny > y and (ceil_slope[ny, nx] or floor_slope[y, x]):
                    continue
                if ny < y and (floor_slope[ny, nx] or ceil_slope[y, x]):
                    continue
            nd = d + float(step_cost[ny, nx])
            if nd < float(dist[ny, nx]) - 1e-5:
                dist[ny, nx] = nd
                heapq.heappush(heap, (nd, nx, ny))

    return dist


def build_live_nav_field(
    clip: np.ndarray,
    bts: np.ndarray | None,
    caps: pathfind.InventoryCaps,
    target_px: tuple[int, int],
    *,
    goal_kind: str = "door",
    allow_spikes: bool = False,
) -> LiveNavField:
    """Build padded ``(solid_pad, door_pad)`` masks and distance field from live ``$7F`` clipdata+BTS."""
    clip_arr = np.asarray(clip, dtype=np.uint8)
    bts_arr = None if bts is None else np.asarray(bts, dtype=np.uint8)
    h, w = clip_arr.shape if clip_arr.ndim == 2 else (0, 0)
    if h == 0 or w == 0:
        empty_f = np.zeros((2 * GRID_CENTER, 2 * GRID_CENTER), dtype=np.float32)
        empty_b = np.zeros((0, 0), dtype=bool)
        empty_u8 = np.zeros((0, 0), dtype=np.uint8)
        return LiveNavField(
            width=0,
            height=0,
            clip=clip_arr,
            bts=empty_u8 if bts_arr is None else bts_arr,
            res_clip=empty_u8,
            ceil_slope=empty_b,
            floor_slope=empty_b.copy(),
            solid_pad=empty_f,
            door_pad=empty_f.copy(),
            traversable=empty_b,
            req_mask=empty_u8,
            dist_grid=np.zeros((0, 0), dtype=np.float32),
            target_blk=(0, 0),
            allow_spikes=allow_spikes,
            has_breakables_on_grid=False,
        )

    traversable, _pf_cost, req_mask = pathfind._build_traversal_grid(
        clip_arr, bts_arr, caps, allow_spikes
    )
    res_clip, res_bts = _resolve_clip_bts_arrays(clip_arr, bts_arr)
    if res_bts is not None:
        is_slope = res_clip == 0x1
        ceil_slope = is_slope & ((res_bts & 0x80) != 0)
        floor_slope = is_slope & ((res_bts & 0x80) == 0)
    else:
        ceil_slope = np.zeros((h, w), dtype=bool)
        floor_slope = np.zeros((h, w), dtype=bool)

    # Super Metroid PLM shot-trigger blocks (e.g. Chozo orbs BTS 0x44/0x45,
    # door caps 0x40..0x43, gate triggers >=0x40) are all breakable by beam shot.
    if res_bts is not None:
        plm_shot_blocks = (res_clip == 0xC) & (res_bts >= 0x40)
        if np.any(plm_shot_blocks):
            traversable = traversable | plm_shot_blocks
            req_mask = np.where(
                plm_shot_blocks, req_mask | pathfind._REQ_SHOOT, req_mask
            ).astype(np.uint8, copy=False)

    # Channel 1 (door / shootable / breakable):
    # - 0xC (shot/super/PB/speed blocks, door caps, Chozo orbs) and 0xF (bomb blocks)
    #   when traversable with caps
    # - 0x9 (door transition tiles) when navigating to a door
    breakable_mask = ((res_clip == 0xC) | (res_clip == 0xF)) & traversable
    if goal_kind == "door":
        door_mask = (res_clip == 0x9) | breakable_mask
    else:
        door_mask = breakable_mask

    # Channel 0 (solid terrain):
    # Everything that is NOT open air/slope/door/crumble and NOT a breakable tile we can shoot through.
    solid_mask = (
        (res_clip == 0x8)
        | (res_clip == 0xA)
        | (res_clip == 0xE)
        | (((res_clip == 0xC) | (res_clip == 0xF)) & (~traversable))
    )

    # Build clean tile-unit costs for the reactive BFS corridor compass
    # (decoupled from pathfind's A* air-gap penalties so pit-jumps stay direct).
    nav_cost = np.ones((h, w), dtype=np.float32)
    nav_cost = np.where(res_clip == 0xB, nav_cost + 0.5, nav_cost)
    nav_cost = np.where(breakable_mask, nav_cost + 1.5, nav_cost)
    nav_cost = np.where(
        (req_mask & pathfind._REQ_MORPH) != 0, nav_cost + 1.5, nav_cost
    )
    if allow_spikes:
        nav_cost = np.where(res_clip == 0xA, nav_cost + 20.0, nav_cost)

    pad = GRID_CENTER
    solid_pad = np.pad(
        solid_mask.astype(np.float32), pad, mode="constant", constant_values=1.0
    )
    door_pad = np.pad(
        door_mask.astype(np.float32), pad, mode="constant", constant_values=0.0
    )

    tx = max(0, min(w - 1, int(target_px[0]) // TILE_PX))
    ty = max(0, min(h - 1, int(target_px[1]) // TILE_PX))
    dist_grid = _reverse_distance_field(
        traversable,
        nav_cost,
        (tx, ty),
        ceil_slope=ceil_slope,
        floor_slope=floor_slope,
    )

    return LiveNavField(
        width=w,
        height=h,
        clip=clip_arr.copy(),
        bts=np.zeros_like(clip_arr) if bts_arr is None else bts_arr.copy(),
        res_clip=res_clip,
        ceil_slope=ceil_slope,
        floor_slope=floor_slope,
        solid_pad=solid_pad,
        door_pad=door_pad,
        traversable=traversable,
        req_mask=req_mask,
        dist_grid=dist_grid,
        target_blk=(tx, ty),
        allow_spikes=allow_spikes,
        has_breakables_on_grid=bool(np.any(breakable_mask)),
    )


def _has_los(
    traversable: np.ndarray,
    x0: int,
    y0: int,
    x1: int,
    y1: int,
    *,
    ceil_slope: np.ndarray | None = None,
    floor_slope: np.ndarray | None = None,
) -> bool:
    h, w = traversable.shape
    steps = max(abs(x1 - x0), abs(y1 - y0))
    if steps <= 1:
        if ceil_slope is not None and floor_slope is not None:
            if y1 < y0 and (ceil_slope[y0, x0] or floor_slope[y1, x1]):
                return False
            if y1 > y0 and (floor_slope[y0, x0] or ceil_slope[y1, x1]):
                return False
        return True
    px, py = x0, y0
    for i in range(1, steps + 1):
        t = i / steps
        tx = int(round(x0 + (x1 - x0) * t))
        ty = int(round(y0 + (y1 - y0) * t))
        if not (0 <= tx < w and 0 <= ty < h and traversable[ty, tx]):
            return False
        if ceil_slope is not None and floor_slope is not None:
            if ty < py and (ceil_slope[py, px] or floor_slope[ty, tx]):
                return False
            if ty > py and (floor_slope[py, px] or ceil_slope[ty, tx]):
                return False
        px, py = tx, ty
    return True


def _sample_tile_dist(
    field: LiveNavField,
    samus_x: int,
    samus_y: int,
    *,
    morphed: bool = False,
) -> tuple[float, int, int]:
    """Return ``(dist_tiles, cur_bx, cur_by)`` at Samus's feet (searching nearby if on a slope/lip)."""
    if field.width == 0 or field.height == 0:
        return float("inf"), 0, 0
    sx = max(0, min(field.width - 1, int(samus_x) // TILE_PX))
    y_off = 4 if morphed else 12
    sy = max(0, min(field.height - 1, (int(samus_y) + y_off) // TILE_PX))
    d = float(field.dist_grid[sy, sx])
    if math.isfinite(d):
        return d, sx, sy

    best_d = float("inf")
    best_xy = (sx, sy)
    for r in range(1, 4):
        for dy in range(-r, r + 1):
            for dx in range(-r, r + 1):
                nx, ny = sx + dx, sy + dy
                if 0 <= nx < field.width and 0 <= ny < field.height:
                    cand = float(field.dist_grid[ny, nx])
                    if cand < best_d:
                        best_d = cand
                        best_xy = (nx, ny)
        if math.isfinite(best_d):
            break
    return best_d, best_xy[0], best_xy[1]


def live_bfs_compass(
    field: LiveNavField,
    samus_x: int,
    samus_y: int,
    target_px: tuple[int, int],
    *,
    morphed: bool = False,
    lookahead_tiles: int = 5,
) -> tuple[float, float, float, float, int]:
    """Return ``(dir_x, dir_y, morph_hint, dist_tiles, upcoming_req_mask)``."""
    dist_tiles, cur_x, cur_y = _sample_tile_dist(
        field, samus_x, samus_y, morphed=morphed
    )
    if not math.isfinite(dist_tiles):
        dx = float(target_px[0] - samus_x)
        dy = float(target_px[1] - samus_y)
        norm = max(1.0, math.hypot(dx, dy))
        return dx / norm, dy / norm, 0.0, float("inf"), 0

    w, h = field.width, field.height
    px, py = cur_x, cur_y
    los_x, los_y = cur_x, cur_y
    los_open = True
    morph_hint = 0.0
    upcoming_req = int(field.req_mask[cur_y, cur_x])

    for step in range(lookahead_tiles):
        best_val = float(field.dist_grid[py, px])
        best_next = (px, py)
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            nx, ny = px + dx, py + dy
            if 0 <= nx < w and 0 <= ny < h:
                if dy < 0 and (field.ceil_slope[py, px] or field.floor_slope[ny, nx]):
                    continue
                if dy > 0 and (field.floor_slope[py, px] or field.ceil_slope[ny, nx]):
                    continue
                cand = float(field.dist_grid[ny, nx])
                if cand < best_val - 1e-5:
                    best_val = cand
                    best_next = (nx, ny)
        if best_next == (px, py):
            break
        px, py = best_next
        if los_open and _has_los(
            field.traversable,
            cur_x,
            cur_y,
            px,
            py,
            ceil_slope=field.ceil_slope,
            floor_slope=field.floor_slope,
        ):
            los_x, los_y = px, py
        else:
            los_open = False
        if step < 4:
            rm = int(field.req_mask[py, px])
            upcoming_req |= rm
            if rm & pathfind._REQ_MORPH:
                morph_hint = 1.0

    tx, ty = field.target_blk
    direct_to_target = dist_tiles <= 2.5 or (
        dist_tiles <= 5.5
        and _has_los(
            field.traversable,
            cur_x,
            cur_y,
            tx,
            ty,
            ceil_slope=field.ceil_slope,
            floor_slope=field.floor_slope,
        )
    )
    if direct_to_target:
        vx = float(target_px[0] - samus_x)
        vy = float(target_px[1] - samus_y)
    else:
        y_off = 4 if morphed else 12
        vx = float(los_x * TILE_PX + 8 - samus_x)
        vy = float(los_y * TILE_PX + 8 - (samus_y + y_off))

    norm = max(1.0, math.hypot(vx, vy))
    return float(vx / norm), float(vy / norm), morph_hint, dist_tiles, upcoming_req


# ---------------------------------------------------------------------------
# Observation builder
# ---------------------------------------------------------------------------


def _is_morphed_state(state: ram.SuperMetroidState) -> bool:
    return (
        int(state.movement_type) in (0x04, 0x07, 0x08, 0x11, 0x12, 0x13)
        or int(state.pose) in _MORPH_POSES
    )


def _is_crouched_state(state: ram.SuperMetroidState) -> bool:
    return int(state.movement_type) == 0x05 or int(state.pose) in _CROUCH_POSES


def _is_wall_latched_state(state: ram.SuperMetroidState) -> bool:
    return int(state.movement_type) == 0x14 or int(state.pose) in _WALL_JUMP_POSES


def build_live_observation(
    env: Any,
    state: ram.SuperMetroidState,
    field: LiveNavField,
    target_px: tuple[int, int],
    *,
    goal_kind: str = "door",
    is_elevator: bool = False,
    grid_buf: np.ndarray | None = None,
    scalar_buf: np.ndarray | None = None,
) -> tuple[torch.Tensor, torch.Tensor, float, float, float, int]:
    """Build ``(grid [1,3,13,13], scalars [1,32], dir_x, dir_y, dist_tiles, upcoming_req)``."""
    sx = int(state.samus_x)
    sy = int(state.samus_y)
    if sy > 32768:
        sy = 0

    morphed = _is_morphed_state(state)
    crouched = _is_crouched_state(state)
    wall_latched = _is_wall_latched_state(state)
    ordinary = (
        int(state.game_state) == ram.GS_ORDINARY and int(state.door_transition) == 0
    )

    if grid_buf is None:
        grid = np.zeros((1, GRID_CHANNELS, GRID_SIZE, GRID_SIZE), dtype=np.float32)
    else:
        grid = grid_buf
        grid.fill(0.0)

    if field.width > 0 and field.height > 0:
        bx = max(0, min(field.width - 1, sx // TILE_PX))
        by = max(0, min(field.height - 1, sy // TILE_PX))
        grid[0, 0] = field.solid_pad[by : by + GRID_SIZE, bx : bx + GRID_SIZE]
        grid[0, 1] = field.door_pad[by : by + GRID_SIZE, bx : bx + GRID_SIZE]

    ram_buf = np.asarray(env.get_ram(), dtype=np.uint8)
    enemies: list[Enemy] = [e for e in list_enemies(ram_buf) if int(e.hp) > 0]
    for enemy in enemies:
        ec = int(round((int(enemy.x) - sx) / TILE_PX)) + GRID_CENTER
        er = int(round((int(enemy.y) - sy) / TILE_PX)) + GRID_CENTER
        if 0 <= er < GRID_SIZE and 0 <= ec < GRID_SIZE:
            grid[0, 2, er, ec] = 1.0

    dir_x, dir_y, morph_hint, dist_tiles, upcoming_req = live_bfs_compass(
        field, sx, sy, target_px, morphed=morphed
    )

    if scalar_buf is None:
        sc = np.zeros((1, SCALAR_DIM), dtype=np.float32)
    else:
        sc = scalar_buf
        sc.fill(0.0)

    dx_goal = float(np.clip((target_px[0] - sx) / 128.0, -2.0, 2.0))
    dy_goal = float(np.clip((target_px[1] - sy) / 128.0, -2.0, 2.0))
    dist_goal = float(min(4.0, math.hypot(target_px[0] - sx, target_px[1] - sy) / 256.0))

    vdir = int(state.vertical_direction)
    facing = int(state.facing)
    items_mask = int(state.collected_items) | int(state.equipped_items)

    # Note: In DirectWeightReactiveNet, goal_is_item inhibits shoot_door_r/l/below.
    # For Map Rando items inside Chozo orbs or behind shot blocks, we already exclude
    # unrelated 0x9 doors from door_pad, so we set goal_is_item=0 while breakables
    # exist on the grid so Samus shoots open Chozo orbs and shot blocks naturally!
    goal_is_item_flag = 1.0 if (goal_kind == "item" and not field.has_breakables_on_grid) else 0.0

    sc[0, SC["dir_x"]] = dir_x
    sc[0, SC["dir_y"]] = dir_y
    sc[0, SC["dist_goal"]] = dist_goal
    sc[0, SC["dx_goal"]] = dx_goal
    sc[0, SC["dy_goal"]] = dy_goal
    sc[0, SC["facing_right"]] = 1.0 if facing == ram.FACING_RIGHT else 0.0
    sc[0, SC["facing_left"]] = 1.0 if facing == ram.FACING_LEFT else 0.0
    sc[0, SC["grounded"]] = 1.0 if vdir == 0 else 0.0
    sc[0, SC["rising"]] = 1.0 if vdir == 1 else 0.0
    sc[0, SC["falling"]] = 1.0 if vdir == 2 else 0.0
    sc[0, SC["morphed"]] = 1.0 if morphed else 0.0
    sc[0, SC["crouched"]] = 1.0 if crouched else 0.0
    sc[0, SC["wall_latched"]] = 1.0 if wall_latched else 0.0
    sc[0, SC["vx_abs"]] = min(
        1.0, (abs(float(state.velocity_x)) + abs(float(state.momentum_x))) / 4.0
    )
    sc[0, SC["vy_abs"]] = min(1.0, abs(float(state.velocity_y)) / 4.0)
    sc[0, SC["ordinary"]] = 1.0 if ordinary else 0.0
    sc[0, SC["door_trans"]] = 1.0 if int(state.door_transition) != 0 else 0.0
    sc[0, SC["has_morph"]] = 1.0 if (items_mask & ram.MORPH_BALL_MASK) else 0.0
    sc[0, SC["has_bombs"]] = 1.0 if (items_mask & ram.BOMBS_MASK) else 0.0
    sc[0, SC["has_missiles"]] = 1.0 if int(state.missiles) > 0 else 0.0
    sc[0, SC["missile_selected"]] = 1.0 if int(state.selected_item) == _WEAPON_MISSILE else 0.0
    sc[0, SC["goal_is_elevator"]] = 1.0 if is_elevator else 0.0
    sc[0, SC["goal_is_item"]] = goal_is_item_flag
    sc[0, SC["goal_is_boss"]] = 0.0

    if enemies:
        nearest = min(
            enemies, key=lambda e: (int(e.x) - sx) ** 2 + (int(e.y) - sy) ** 2
        )
        edist = math.hypot(int(nearest.x) - sx, int(nearest.y) - sy)
        if edist <= 180.0:
            sc[0, SC["enemy_present"]] = 1.0
            sc[0, SC["enemy_dx"]] = float(np.clip((int(nearest.x) - sx) / 128.0, -2.0, 2.0))
            sc[0, SC["enemy_dy"]] = float(np.clip((int(nearest.y) - sy) / 128.0, -2.0, 2.0))
            sc[0, SC["enemy_close"]] = 1.0 if edist <= 64.0 else 0.0

    sc[0, SC["invuln"]] = 1.0 if int(state.invincibility_timer) > 0 else 0.0
    sc[0, SC["health_low"]] = 1.0 if int(state.health) < 35 else 0.0
    sc[0, SC["want_morph_hint"]] = morph_hint
    # Weapon selection for Map Rando red/green/yellow/blue doors is handled cleanly
    # by the deterministic weapon overlay so the NN's missile-only Select oscillator
    # never fights Super Missile / Power Bomb selection.
    sc[0, SC["door_needs_missile"]] = 0.0

    return torch.from_numpy(grid), torch.from_numpy(sc), dir_x, dir_y, dist_tiles, upcoming_req


# ---------------------------------------------------------------------------
# Item & door completion / settle helpers
# ---------------------------------------------------------------------------


_CAP_ATTR_BY_NAME: dict[str, tuple[str, str]] = {
    "missile": ("max_missiles", "max_missiles"),
    "missiles": ("max_missiles", "max_missiles"),
    "super_missile": ("max_super_missiles", "max_supers"),
    "super": ("max_super_missiles", "max_supers"),
    "supers": ("max_super_missiles", "max_supers"),
    "power_bomb": ("max_power_bombs", "max_pbs"),
    "power_bombs": ("max_power_bombs", "max_pbs"),
    "pb": ("max_power_bombs", "max_pbs"),
    "energy_tank": ("max_health", "max_health"),
    "etank": ("max_health", "max_health"),
    "e_tank": ("max_health", "max_health"),
    "reserve_tank": ("max_reserve_health", "max_reserve"),
    "reserve": ("max_reserve_health", "max_reserve"),
}


@dataclass(frozen=True)
class _ItemPickupBaseline:
    start_room_id: int
    item_bit_addr: int | None
    item_bit_mask: int
    plm_slot: int | None
    plm_initial_id: int
    expected_item_mask: int
    expected_beam_mask: int
    expected_cap_key: tuple[str, str] | None
    collected_items: int
    collected_beams: int
    max_missiles: int
    max_supers: int
    max_pbs: int
    max_health: int
    max_reserve: int


def _capture_item_baseline(
    env: Any,
    state: ram.SuperMetroidState,
    *,
    item_plm_slot: int | None,
    item_name: str | None,
) -> _ItemPickupBaseline:
    norm = (item_name or "").strip().lower().replace(" ", "_").replace("-", "_")
    expected_item_mask = _ITEM_BIT_BY_NAME.get(norm, 0)
    if expected_item_mask and (int(state.collected_items) & expected_item_mask):
        expected_item_mask = 0
    expected_beam_mask = _BEAM_BIT_BY_NAME.get(norm, 0)
    if expected_beam_mask and (int(state.collected_beams) & expected_beam_mask):
        expected_beam_mask = 0
    expected_cap_key = _CAP_ATTR_BY_NAME.get(norm)

    item_bit_addr: int | None = None
    item_bit_mask = 0
    plm_initial_id = 0
    if item_plm_slot is not None:
        ram_buf = np.asarray(env.get_ram(), dtype=np.uint8)
        id_addr = plm.ADDR_PLM_ID + 2 * item_plm_slot
        if id_addr + 1 < len(ram_buf):
            plm_initial_id = int(ram_buf[id_addr]) | (int(ram_buf[id_addr + 1]) << 8)
        arg_addr = plm.ADDR_PLM_ROOM_ARG + 2 * item_plm_slot
        if arg_addr + 1 < len(ram_buf):
            item_idx = int(ram_buf[arg_addr]) | (int(ram_buf[arg_addr + 1]) << 8)
            byte_off = item_idx >> 3
            bit = 1 << (item_idx & 7)
            if 0 <= byte_off < 32:
                addr = ram.ADDR_ITEM_BITS + byte_off
                cur_byte = ram.read_wram_u8(env, addr)
                if not (cur_byte & bit):
                    item_bit_addr = addr
                    item_bit_mask = bit

    return _ItemPickupBaseline(
        start_room_id=int(state.room_id),
        item_bit_addr=item_bit_addr,
        item_bit_mask=item_bit_mask,
        plm_slot=item_plm_slot,
        plm_initial_id=plm_initial_id,
        expected_item_mask=expected_item_mask,
        expected_beam_mask=expected_beam_mask,
        expected_cap_key=expected_cap_key,
        collected_items=int(state.collected_items),
        collected_beams=int(state.collected_beams),
        max_missiles=int(state.max_missiles),
        max_supers=int(state.max_super_missiles),
        max_pbs=int(state.max_power_bombs),
        max_health=int(state.max_health),
        max_reserve=int(state.max_reserve_health),
    )


def _is_item_collected(
    env: Any,
    state: ram.SuperMetroidState,
    base: _ItemPickupBaseline,
) -> bool:
    # Never credit a pickup after leaving the room (e.g. PLM table cleared on room load).
    if int(state.room_id) != base.start_room_id:
        return False

    has_specific_target = (
        base.item_bit_addr is not None
        or (base.plm_slot is not None and base.plm_initial_id != 0)
    )
    if has_specific_target:
        if base.item_bit_addr is not None:
            if ram.read_wram_u8(env, base.item_bit_addr) & base.item_bit_mask:
                return True
        if base.plm_slot is not None and base.plm_initial_id != 0:
            cur_id = ram.read_wram_u16(env, plm.ADDR_PLM_ID + 2 * base.plm_slot)
            if cur_id == 0:
                return True
        return False

    # Fallback when no specific PLM slot or item bit is available.
    if base.expected_item_mask:
        return bool(int(state.collected_items) & base.expected_item_mask)
    if base.expected_beam_mask:
        return bool(int(state.collected_beams) & base.expected_beam_mask)
    if base.expected_cap_key is not None:
        st_attr, base_attr = base.expected_cap_key
        return int(getattr(state, st_attr)) > int(getattr(base, base_attr))

    if int(state.collected_items) != base.collected_items:
        return True
    if int(state.collected_beams) != base.collected_beams:
        return True
    if (
        int(state.max_missiles) > base.max_missiles
        or int(state.max_super_missiles) > base.max_supers
        or int(state.max_power_bombs) > base.max_pbs
        or int(state.max_health) > base.max_health
        or int(state.max_reserve_health) > base.max_reserve
    ):
        return True
    return False


def _step_recorded(
    session: Any,
    action: np.ndarray,
    recorded: list[np.ndarray],
    reason: str,
) -> ram.SuperMetroidState:
    pressed = action.tolist()
    sanitize_action(pressed)
    act = np.asarray(pressed, dtype=np.int8)
    recorded.append(act.copy())
    return session.step(act, reason)


def _wait_controllable_recorded(
    session: Any,
    recorded: list[np.ndarray],
    *,
    max_frames: int = 420,
    deadline: float | None = None,
) -> int:
    env = session.env
    if ram.read_wram_u16(env, _ADDR_SAMUS_INPUT_HANDLER) != _SAMUS_INPUT_LOCKED:
        return 0
    idle = np.zeros(N_BUTTONS, dtype=np.int8)
    frames = 0
    for _ in range(max_frames):
        if deadline is not None and time.monotonic() >= deadline:
            break
        if ram.read_wram_u16(env, _ADDR_SAMUS_INPUT_HANDLER) == _SAMUS_INPUT_NORMAL:
            break
        _step_recorded(session, idle, recorded, "reactive_wait_control")
        frames += 1
    return frames


def _wait_item_fanfare_recorded(
    session: Any,
    recorded: list[np.ndarray],
    *,
    max_frames: int = 480,
    deadline: float | None = None,
) -> int:
    env = session.env
    idle = np.zeros(N_BUTTONS, dtype=np.int8)
    y_action = np.asarray(buttons("Y"), dtype=np.int8)
    frames = 0
    for _ in range(2):
        _step_recorded(session, idle, recorded, "reactive_item_fanfare_pre")
        frames += 1

    igt_start = ram.read_wram_u16(env, _ADDR_GAME_CLOCK_FRAMES)
    resumed = False
    for i in range(max_frames):
        if deadline is not None and time.monotonic() >= deadline:
            break
        if (
            ram.read_wram_u16(env, _ADDR_GAME_CLOCK_FRAMES) != igt_start
            and int(session.state.game_state) == ram.GS_ORDINARY
        ):
            resumed = True
            break
        _step_recorded(
            session,
            y_action if (i % 2 == 0) else idle,
            recorded,
            "reactive_item_fanfare",
        )
        frames += 1

    if resumed:
        for _ in range(4):
            _step_recorded(session, idle, recorded, "reactive_item_settle")
            frames += 1
    return frames


def _wait_door_transition_recorded(
    session: Any,
    start_room_id: int,
    recorded: list[np.ndarray],
    *,
    max_frames: int = 320,
    deadline: float | None = None,
) -> tuple[bool, int]:
    idle = np.zeros(N_BUTTONS, dtype=np.int8)
    frames = 0
    for _ in range(max_frames):
        if deadline is not None and time.monotonic() >= deadline:
            return False, frames
        st = session.state
        if (
            int(st.room_id) != start_room_id
            and int(st.game_state) == ram.GS_ORDINARY
            and int(st.door_transition) == 0
        ):
            for _ in range(2):
                _step_recorded(session, idle, recorded, "reactive_door_settle")
                frames += 1
            return True, frames
        if int(st.health) <= 0 or st.dead:
            return False, frames
        _step_recorded(session, idle, recorded, "reactive_door_wait")
        frames += 1
    st = session.state
    ok = (
        int(st.room_id) != start_room_id
        and int(st.game_state) == ram.GS_ORDINARY
        and int(st.door_transition) == 0
    )
    return ok, frames


# ---------------------------------------------------------------------------
# Deterministic Map Rando overlays
# ---------------------------------------------------------------------------


@dataclass
class _OverlayState:
    prev_a_held: bool = False
    select_cooldown: int = 0
    pb_laid: bool = False
    pb_wait_frames: int = 0
    initial_pbs: int = 0
    yellow_morph_phase: int = 0
    bomb_morph_phase: int = 0
    bomb_active: bool = False
    unpin_ticks: int = 0
    unpin_dir: str = "Left"
    gnd_still_frames: int = 0
    prev_samus_x: int = -1


def _desired_door_weapon(
    lock_color: str | None,
    state: ram.SuperMetroidState,
) -> int | None:
    if lock_color is None:
        return _WEAPON_BEAM
    norm = lock_color.strip().lower()
    if norm in _BEAM_LOCK_COLORS:
        return _WEAPON_BEAM
    if norm == "red":
        if int(state.missiles) > 0:
            return _WEAPON_MISSILE
        if int(state.super_missiles) > 0:
            return _WEAPON_SUPER
        return None
    if norm == "green":
        return _WEAPON_SUPER if int(state.super_missiles) > 0 else None
    if norm == "yellow":
        return _WEAPON_POWER_BOMB if int(state.power_bombs) > 0 else None
    return None


def _apply_weapon_select_step(
    action: np.ndarray,
    current_weapon: int,
    want_weapon: int,
    ov: _OverlayState,
) -> bool:
    """Modify ``action`` in place to select ``want_weapon``. Returns True while switching."""
    if current_weapon == want_weapon:
        return False
    action[BTN["Select"]] = 0
    action[BTN["Y"]] = 0
    action[BTN["X"]] = 0  # Avoid firing the wrong weapon while toggling
    if ov.select_cooldown > 0:
        ov.select_cooldown -= 1
        return True
    if want_weapon == _WEAPON_BEAM or current_weapon > want_weapon:
        action[BTN["Y"]] = 1
    else:
        action[BTN["Select"]] = 1
    ov.select_cooldown = 2
    return True


def _apply_overlays(
    action: np.ndarray,
    state: ram.SuperMetroidState,
    caps: pathfind.InventoryCaps,
    *,
    dir_x: float,
    dir_y: float,
    target_px: tuple[int, int],
    goal_kind: str,
    lock_color: str | None,
    is_elevator: bool,
    elevator_dir: str | None,
    upcoming_req: int,
    step_idx: int,
    ov: _OverlayState,
    field: LiveNavField | None = None,
) -> np.ndarray:
    """Apply clean Map Rando overlays on top of DirectWeightReactiveNet's button vector."""
    ordinary = (
        int(state.game_state) == ram.GS_ORDINARY and int(state.door_transition) == 0
    )
    if not ordinary:
        return action

    sx = int(state.samus_x)
    sy = int(state.samus_y)
    dx_t = target_px[0] - sx
    dy_t = target_px[1] - sy
    dist_px = math.hypot(dx_t, dy_t)
    morphed = _is_morphed_state(state)
    crouched = _is_crouched_state(state)
    grounded = int(state.vertical_direction) == 0
    vx_zero = abs(int(state.velocity_x)) == 0 and abs(int(state.momentum_x)) == 0
    vy_zero = abs(int(state.velocity_y)) == 0

    if grounded and sx == ov.prev_samus_x:
        ov.gnd_still_frames += 1
    else:
        ov.gnd_still_frames = 0
    ov.prev_samus_x = sx

    # Local terrain queries for Space Jump gating and mid-room 0xC shot blocks.
    has_field = field is not None and field.width > 0 and field.height > 0
    ceil_blocked = False
    floor_close_below = False
    pit_ahead = False
    wall_ahead = False
    shot_above = False
    shot_below = False
    shot_aligned_ahead = False
    in_narrow_pit = False
    bomb_target_blk: tuple[int, int] | None = None
    bomb_target_needs_pb = False
    if has_field:
        assert field is not None
        fw, fh = field.width, field.height
        bx = max(0, min(fw - 1, sx // TILE_PX))
        by = max(0, min(fh - 1, sy // TILE_PX))
        gun_by = max(0, min(fh - 1, (sy - 8) // TILE_PX))

        def _tile_solid(tx: int, ty: int) -> bool:
            if not (0 <= tx < fw and 0 <= ty < fh):
                return True
            return bool(field.solid_pad[ty + GRID_CENTER, tx + GRID_CENTER] > 0.5)

        in_narrow_pit = (
            (_tile_solid(bx - 1, by) or _tile_solid(bx - 1, by + 1))
            and (_tile_solid(bx + 1, by) or _tile_solid(bx + 1, by + 1))
        )

        def _tile_floor(tx: int, ty: int) -> bool:
            if not (0 <= tx < fw and 0 <= ty < fh):
                return True
            return _tile_solid(tx, ty) or bool(field.floor_slope[ty, tx])

        for ddy in (1, 2):
            yy = by - ddy
            if yy < 0 or _tile_solid(bx, yy) or bool(field.ceil_slope[yy, bx]):
                ceil_blocked = True
                break

        for ddy in (1, 2, 3):
            yy = by + ddy
            if 0 <= yy < fh and _tile_floor(bx, yy):
                floor_close_below = True
                break

        step_x = 1 if dir_x > 0.05 else (-1 if dir_x < -0.05 else 0)
        if step_x != 0:
            ax = bx + step_x
            if 0 <= ax < fw:
                wall_ahead = _tile_solid(ax, by)
                pit_ahead = not _tile_floor(ax, by + 2)

        if dir_y < -0.3:
            for ddy in (1, 2, 3):
                yy = by - ddy
                if (
                    0 <= yy < fh
                    and field.res_clip[yy, bx] == 0xC
                    and bool(field.traversable[yy, bx])
                ):
                    shot_above = True
                    break

        if dir_y > 0.3:
            foot_by_s = min(fh - 1, (sy + (12 if morphed else 24)) // TILE_PX)
            for yy in range(foot_by_s, min(fh, foot_by_s + 2)):
                if (
                    field.res_clip[yy, bx] == 0xC
                    and bool(field.traversable[yy, bx])
                    and (int(field.req_mask[yy, bx]) & pathfind._REQ_SHOOT)
                ):
                    shot_below = True
                    break

        f_step = 1 if int(state.facing) == ram.FACING_RIGHT else -1
        if (upcoming_req & pathfind._REQ_SHOOT) or (f_step * dir_x > 0.15):
            shot_rows = (gun_by,) if (has_field and not floor_close_below and goal_kind == "door") else (by, gun_by)
            for ddx in (1, 2):
                xx = bx + f_step * ddx
                if 0 <= xx < fw:
                    for yy in shot_rows:
                        if (
                            field.res_clip[yy, xx] == 0xC
                            and bool(field.traversable[yy, xx])
                        ):
                            shot_aligned_ahead = True
                            break
                if shot_aligned_ahead:
                    break

        if (
            caps.morph
            and (caps.bombs or caps.power_bombs)
            and (upcoming_req & (pathfind._REQ_BOMB | pathfind._REQ_PB))
        ):
            best_bdist = float("inf")
            cand_offsets: list[tuple[int, int]] = []
            # Only trigger horizontal bomb clearing when Samus is at the block's floor level
            # (or already morphed), so she can jump/Space-Jump onto elevated ledges first.
            at_floor = morphed or grounded or _tile_floor(bx, by + 1) or _tile_floor(bx, by + 2)
            if step_x != 0 and at_floor:
                for ddx in (1, 2, 3):
                    for ddy in (0, -1, 1):
                        cand_offsets.append((step_x * ddx, ddy))
            if dir_y > 0.2 and (morphed or grounded):
                cand_offsets.extend(((0, 1), (0, 2), (-1, 1), (1, 1)))
            elif dir_y < -0.2 and morphed:
                cand_offsets.extend(((0, -1), (0, -2)))
            if morphed or grounded:
                cand_offsets.extend(((0, 0), (-1, 0), (1, 0)))
            for ddx, ddy in cand_offsets:
                xx, yy = bx + ddx, by + ddy
                if not (0 <= xx < fw and 0 <= yy < fh):
                    continue
                rm_b = int(field.req_mask[yy, xx])
                if not (rm_b & (pathfind._REQ_BOMB | pathfind._REQ_PB)):
                    continue
                rc_b = int(field.res_clip[yy, xx])
                if rc_b not in (0xF, 0xC):
                    continue
                if ddx != 0 and abs((yy * TILE_PX + 8) - sy) > (40 if morphed else 28):
                    continue
                foot_by = min(fh - 1, (sy + (12 if morphed else 24)) // TILE_PX)
                if ddx != 0 and not morphed and not (grounded and _tile_floor(bx, foot_by)):
                    continue
                # Require horizontal proximity when standing so we walk up to the tunnel mouth first.
                if ddx != 0 and abs(ddx) > 2 and not morphed:
                    continue
                d_b = math.hypot((xx * TILE_PX + 8) - sx, (yy * TILE_PX + 8) - sy)
                if d_b < best_bdist:
                    best_bdist = d_b
                    bomb_target_blk = (xx, yy)
                    bomb_target_needs_pb = bool(rm_b & pathfind._REQ_PB) and not bool(
                        rm_b & pathfind._REQ_BOMB
                    )

    ov.bomb_active = bomb_target_blk is not None
    if ov.pb_wait_frames > 0:
        ov.pb_wait_frames -= 1

    # 1. Elevator pad overlay
    if is_elevator:
        if int(state.pose) == POSE_ELEVATOR:
            action[:] = 0
            return action
        if abs(dx_t) <= 12 and abs(dy_t) <= 20:
            if morphed or crouched:
                action[:] = 0
                action[BTN["Up"]] = 1 if (step_idx % 4 < 2) else 0
                return action
            if grounded and vx_zero and vy_zero:
                action[:] = 0
                if elevator_dir is None:
                    elev_btn = "Down" if ((step_idx // 12) % 2 == 0) else "Up"
                else:
                    elev_btn = "Up" if str(elevator_dir).strip().upper() == "UP" else "Down"
                action[BTN[elev_btn]] = 1
                return action
            if grounded:
                # Brake cleanly to full rest on pad before pressing UP/DOWN (prevents crouching).
                action[:] = 0
                return action

    # 2. Space Jump overlay when climbing upward or flying horizontally across pits/moats
    want_sj_climb = (dir_y < -0.12) or (
        sy > target_px[1] + 20
        and dist_px > 64.0
        and dir_y < 0.10
        and (not has_field or ((wall_ahead or pit_ahead) and not ceil_blocked))
    )
    want_sj_glide = (
        int(state.movement_type) in (_SPIN_JUMP_MTYPE, _WALL_JUMP_MTYPE)
        and (dist_px > 48.0 or (has_field and not floor_close_below and dist_px > 20.0))
        and (
            (
                dir_y < 0.15
                and (
                    (sy >= target_px[1] - 32 and (not has_field or not floor_close_below or pit_ahead or wall_ahead))
                    or (has_field and (wall_ahead or pit_ahead or not floor_close_below) and not ceil_blocked)
                )
            )
            # Never lose the NTSC Space Jump window (vy >= 4) over open air/pits — even
            # while descending from above target height (controlled descent catches at vy=2..3).
            or (
                has_field
                and not floor_close_below
            )
        )
    )
    if (
        caps.space_jump
        and not morphed
        and not is_elevator
        and bomb_target_blk is None
        and not shot_below
        and (want_sj_climb or want_sj_glide or ov.unpin_ticks > 0)
    ):
        climbing_up = (
            (dir_y < -0.12)
            or (has_field and wall_ahead and dir_y < 0.10 and not ceil_blocked)
            or (
                sy > target_px[1] + 24
                and dir_y < 0.25
                and not ceil_blocked
                and (not has_field or not floor_close_below)
            )
        )
        if climbing_up:
            want_a = space_jump_want_a(state, ov.prev_a_held, fall_speed=1, cut_vy=1)
        elif dir_y >= 0.35 or (ceil_blocked and dir_y >= -0.05):
            # Controlled Space-Jump descent: 1-frame A tap (cut_vy=6 cuts ascent immediately)
            # at vy>=3 (fast drop) or vy>=2 (gentle drop) so Samus ducks under overhangs/pillars
            # without ever hitting unrecoverable NTSC vy>=4 free-fall.
            desc_fall = 3 if dir_y >= 0.50 else 2
            want_a = space_jump_want_a(state, ov.prev_a_held, fall_speed=desc_fall, cut_vy=6)
        else:
            want_a = space_jump_want_a(state, ov.prev_a_held, fall_speed=2, cut_vy=3)

        if shot_above:
            ov.unpin_ticks = 0
            action[BTN["Up"]] = 1
            action[BTN["Down"]] = 0
            action[BTN["L"]] = 0
            action[BTN["R"]] = 0
            action[BTN["X"]] = 1 if (step_idx % 4 < 2) else 0
            if dir_x > 0.02:
                action[BTN["Right"]] = 1
                action[BTN["Left"]] = 0
            elif dir_x < -0.02:
                action[BTN["Left"]] = 1
                action[BTN["Right"]] = 0
            else:
                action[BTN["Left"]] = 0
                action[BTN["Right"]] = 0
            if grounded:
                action[BTN["A"]] = 1 if not ov.prev_a_held else 0
            elif int(state.vertical_direction) == 1:
                action[BTN["A"]] = 1
            else:
                action[BTN["A"]] = 1 if want_a else 0
        elif (
            ov.unpin_ticks > 0
            and grounded
            and int(state.movement_type) not in (_SPIN_JUMP_MTYPE, _WALL_JUMP_MTYPE)
        ):
            ov.unpin_ticks -= 1
            action[:] = 0
            action[BTN[ov.unpin_dir]] = 1
            if ov.unpin_ticks >= 10:
                pass
            elif ov.unpin_ticks >= 4:
                action[BTN["B"]] = 1
            else:
                action[BTN["B"]] = 1
                if (int(state.movement_type) == _RUNNING_MTYPE or ov.unpin_ticks == 0) and not ov.prev_a_held:
                    action[BTN["A"]] = 1
                    ov.unpin_ticks = 0
        elif int(state.movement_type) in (_SPIN_JUMP_MTYPE, _WALL_JUMP_MTYPE):
            ov.unpin_ticks = 0
            action[BTN["A"]] = 1 if (int(state.movement_type) == _WALL_JUMP_MTYPE or want_a) else 0
            # Never hold Up/Down/L/R in spin jump (aiming/morphing can break spin!)
            action[BTN["Up"]] = 0
            action[BTN["Down"]] = 0
            action[BTN["L"]] = 0
            action[BTN["R"]] = 0
            # Keep spin jump intact (firing X breaks spin jump!) unless aligned on a
            # mid-room shot block or right at a shootable door at matching height.
            # Over open air (flush-wall door), shoot on the upswing/apex so Samus enters
            # the opened doorway instead of plummeting past the threshold.
            air_safe_shot = (
                not has_field
                or floor_close_below
                or int(state.vertical_direction) == 1
                or int(state.velocity_y) <= 1
            )
            if shot_aligned_ahead and air_safe_shot:
                action[BTN["X"]] = 1 if (step_idx % 4 < 2) else 0
            elif not (dist_px <= 56.0 and abs(dy_t) <= 24 and air_safe_shot):
                action[BTN["X"]] = 0
            x_dead = 0.015 if dir_y < -0.7 else 0.05
            if dir_x > x_dead:
                action[BTN["Right"]] = 1
                action[BTN["Left"]] = 0
                action[BTN["B"]] = 1 if abs(dir_x) > 0.15 else 0
            elif dir_x < -x_dead:
                action[BTN["Left"]] = 1
                action[BTN["Right"]] = 0
                action[BTN["B"]] = 1 if abs(dir_x) > 0.15 else 0
            else:
                action[BTN["Left"]] = 0
                action[BTN["Right"]] = 0
                action[BTN["B"]] = 0
        elif grounded and want_sj_climb:
            if crouched:
                action[:] = 0
                action[BTN["Up"]] = 1
            elif in_narrow_pit:
                # 1-tile pit between walls cannot enter _RUNNING; plain-jump straight out.
                ov.unpin_ticks = 0
                action[BTN["Up"]] = 0
                action[BTN["Down"]] = 0
                action[BTN["A"]] = 1 if not ov.prev_a_held else 0
            elif int(state.movement_type) == _WALL_PINNED_MTYPE or ov.gnd_still_frames >= 6:
                ov.unpin_dir = "Left" if int(state.facing) == ram.FACING_RIGHT else "Right"
                ov.unpin_ticks = 14
                ov.gnd_still_frames = 0
                action[:] = 0
                action[BTN[ov.unpin_dir]] = 1
            else:
                action[BTN["Up"]] = 0
                action[BTN["Down"]] = 0
                action[BTN["L"]] = 0
                action[BTN["R"]] = 0
                if not shot_aligned_ahead:
                    action[BTN["X"]] = 0
                steer_r = (dir_x > 0.20) or (
                    abs(dir_x) <= 0.20 and int(state.facing) == ram.FACING_RIGHT
                )
                action[BTN["Right"]] = 1 if steer_r else 0
                action[BTN["Left"]] = 0 if steer_r else 1
                facing_ok = (int(state.facing) == ram.FACING_RIGHT) == steer_r
                if not facing_ok:
                    # Clean 1-frame turn: never press A/B on a turn frame (produces plain jump).
                    action[BTN["B"]] = 0
                    action[BTN["A"]] = 0
                elif int(state.movement_type) != _RUNNING_MTYPE:
                    # Run-up frame until Samus enters movement_type == 1 (_RUNNING).
                    action[BTN["B"]] = 1
                    action[BTN["A"]] = 0
                else:
                    action[BTN["B"]] = 1
                    action[BTN["A"]] = 1 if want_a else 0
        elif not grounded and want_sj_climb:
            ov.unpin_ticks = 0
            # Cut accidental plain jump short so Samus lands immediately and relaunches Spin Jump,
            # unless escaping a narrow pit where a plain jump is required to clear the lip.
            if int(state.vertical_direction) == 1:
                if in_narrow_pit:
                    action[BTN["A"]] = 1
                elif dist_px > 48.0:
                    action[BTN["A"]] = 0
            x_dead = 0.015 if dir_y < -0.7 else 0.05
            if dir_x > x_dead:
                action[BTN["Right"]] = 1
                action[BTN["Left"]] = 0
            elif dir_x < -x_dead:
                action[BTN["Left"]] = 1
                action[BTN["Right"]] = 0
            else:
                action[BTN["Left"]] = 0
                action[BTN["Right"]] = 0
        else:
            ov.unpin_ticks = 0
    else:
        ov.unpin_ticks = 0

    # 3. Ammo door weapon selection / Blue door beam cancel / Yellow Power Bomb door
    if goal_kind == "door":
        norm_lock = (lock_color or "").strip().lower() or None
        if norm_lock in _AMMO_LOCK_COLORS and dist_px <= 96.0:
            want_w = _desired_door_weapon(norm_lock, state)
            if norm_lock == "yellow" and want_w == _WEAPON_POWER_BOMB:
                if int(state.power_bombs) < ov.initial_pbs:
                    ov.pb_laid = True
                if not ov.pb_laid and dist_px <= 72.0:
                    # Stop moving, select PB, morph, lay PB!
                    action[BTN["Left"]] = 0
                    action[BTN["Right"]] = 0
                    action[BTN["B"]] = 0
                    action[BTN["A"]] = 0
                    switching = _apply_weapon_select_step(
                        action, int(state.selected_item), _WEAPON_POWER_BOMB, ov
                    )
                    if not switching:
                        if not morphed and caps.morph:
                            ov.yellow_morph_phase += 1
                            action[BTN["Down"]] = 1 if (ov.yellow_morph_phase % 6 < 3) else 0
                            action[BTN["X"]] = 0
                        elif morphed:
                            action[BTN["Down"]] = 0
                            action[BTN["X"]] = 1 if (step_idx % 4 < 2) else 0
                elif ov.pb_laid:
                    # Cancel PB back to beam and let explosion open door
                    if int(state.selected_item) != _WEAPON_BEAM:
                        _apply_weapon_select_step(
                            action, int(state.selected_item), _WEAPON_BEAM, ov
                        )
            elif want_w is not None:
                switching = _apply_weapon_select_step(
                    action, int(state.selected_item), want_w, ov
                )
                if not switching and not morphed and dist_px <= 80.0:
                    # Ensure clean missile/super shots toward the door
                    facing_door = (dx_t > 0 and int(state.facing) == ram.FACING_RIGHT) or (
                        dx_t < 0 and int(state.facing) == ram.FACING_LEFT
                    )
                    if facing_door and step_idx % 6 == 0:
                        action[BTN["X"]] = 1
        elif (norm_lock is None or norm_lock in _BEAM_LOCK_COLORS) and dist_px <= 128.0:
            if int(state.selected_item) != _WEAPON_BEAM:
                _apply_weapon_select_step(
                    action, int(state.selected_item), _WEAPON_BEAM, ov
                )
            elif (
                not morphed
                and int(state.movement_type) not in (_SPIN_JUMP_MTYPE, _WALL_JUMP_MTYPE)
                and dist_px <= 64.0
                and abs(dy_t) <= 28
                and abs(dx_t) >= abs(dy_t)
            ):
                # Never aim straight down/up when shooting a horizontal blue door in mid-air,
                # and press cleanly toward the open doorway so Samus doesn't fall past the lip.
                action[BTN["Down"]] = 0
                action[BTN["Up"]] = 0
                action[BTN["L"]] = 0
                action[BTN["R"]] = 0
                if dx_t > 4:
                    action[BTN["Right"]] = 1
                    action[BTN["Left"]] = 0
                elif dx_t < -4:
                    action[BTN["Left"]] = 1
                    action[BTN["Right"]] = 0
                if step_idx % 4 < 2:
                    action[BTN["X"]] = 1

    # 4. Morph + Bomb / PB block clearing overlay for 0xF bomb walls, floors, and PB tunnels
    if bomb_target_blk is not None and caps.morph and (caps.bombs or caps.power_bombs):
        bbx, bby = bomb_target_blk
        bpx = bbx * TILE_PX + 8
        dx_b = bpx - sx
        want_pb = bomb_target_needs_pb or not caps.bombs
        want_w = _WEAPON_POWER_BOMB if want_pb else _WEAPON_BEAM
        if not morphed:
            action[BTN["Up"]] = 0
            action[BTN["L"]] = 0
            action[BTN["R"]] = 0
            action[BTN["X"]] = 0
            action[BTN["A"]] = 0
            action[BTN["B"]] = 0
            if not grounded:
                action[BTN["Down"]] = 0
                action[BTN["Right"]] = 1 if dx_b > 8 else 0
                action[BTN["Left"]] = 1 if dx_b < -8 else 0
            elif abs(dx_b) > 36:
                ov.bomb_morph_phase = 0
                action[BTN["Down"]] = 0
                action[BTN["Right"]] = 1 if dx_b > 0 else 0
                action[BTN["Left"]] = 1 if dx_b < 0 else 0
            else:
                action[BTN["Left"]] = 0
                action[BTN["Right"]] = 0
                ov.bomb_morph_phase += 1
                action[BTN["Down"]] = 1 if (ov.bomb_morph_phase % 6 < 3) else 0
        else:
            ov.bomb_morph_phase = 0
            action[BTN["Up"]] = 0
            action[BTN["Down"]] = 0
            action[BTN["A"]] = 0
            action[BTN["B"]] = 0
            switching = _apply_weapon_select_step(
                action, int(state.selected_item), want_w, ov
            )
            if abs(dx_b) > 8:
                action[BTN["Right"]] = 1 if dx_b > 0 else 0
                action[BTN["Left"]] = 1 if dx_b < 0 else 0
            else:
                action[BTN["Left"]] = 0
                action[BTN["Right"]] = 0
            if not switching and abs(dx_b) <= 28:
                if want_pb:
                    if int(state.power_bombs) < ov.initial_pbs:
                        ov.initial_pbs = int(state.power_bombs)
                        ov.pb_wait_frames = 140
                    if ov.pb_wait_frames == 0 and int(state.power_bombs) > 0:
                        action[BTN["X"]] = 1 if (step_idx % 4 < 2) else 0
                    else:
                        action[BTN["X"]] = 0
                else:
                    action[BTN["X"]] = 1 if (step_idx % 12 < 2) else 0
    elif morphed and (upcoming_req & pathfind._REQ_BOMB) and caps.bombs:
        action[BTN["Up"]] = 0
        if int(state.selected_item) != _WEAPON_BEAM:
            _apply_weapon_select_step(
                action, int(state.selected_item), _WEAPON_BEAM, ov
            )
        elif step_idx % 8 < 2:
            action[BTN["X"]] = 1
    elif morphed and has_field and step_x != 0:
        # Keep morphed when rolling into a 2-tile-tall tunnel (32 px < 42 px standing Samus),
        # and bomb any traversable 0xC shot / hidden-item block immediately ahead.
        nx_t = max(0, min(fw - 1, bx + step_x))
        if _tile_solid(nx_t, by - 2) and not _tile_solid(nx_t, by):
            action[BTN["Up"]] = 0
        if (
            caps.bombs
            and field.res_clip[by, nx_t] == 0xC
            and bool(field.traversable[by, nx_t])
            and (int(field.req_mask[by, nx_t]) & pathfind._REQ_SHOOT)
        ):
            ov.bomb_active = True
            action[BTN["Up"]] = 0
            if int(state.selected_item) != _WEAPON_BEAM:
                _apply_weapon_select_step(
                    action, int(state.selected_item), _WEAPON_BEAM, ov
                )
            elif step_idx % 12 < 2:
                action[BTN["X"]] = 1

    # 4b. Downward 0xC floor shot-block clearing (hop vertically and shoot straight down)
    if shot_below and not morphed and not is_elevator and bomb_target_blk is None:
        action[BTN["Left"]] = 0
        action[BTN["Right"]] = 0
        action[BTN["Up"]] = 0
        action[BTN["L"]] = 0
        action[BTN["R"]] = 0
        action[BTN["B"]] = 0
        switching_sb = _apply_weapon_select_step(
            action, int(state.selected_item), _WEAPON_BEAM, ov
        )
        if not switching_sb:
            if grounded:
                action[BTN["Down"]] = 0
                action[BTN["X"]] = 0
                action[BTN["A"]] = 1 if not ov.prev_a_held else 0
            else:
                action[BTN["A"]] = 0
                action[BTN["Down"]] = 1
                action[BTN["X"]] = 1 if (step_idx % 4 < 2) else 0

    return action


# ---------------------------------------------------------------------------
# Main Tier 0 reactive navigation loop
# ---------------------------------------------------------------------------


def _restore_session_state(
    session: Any, snapshot: bytes, frame: int | None = None
) -> None:
    session.env.em.set_state(snapshot)
    if frame is not None:
        session.frame = frame
        rec = getattr(session, "frames", None)
        if isinstance(rec, list) and len(rec) > frame:
            del rec[frame:]
    if hasattr(session, "sync_state"):
        session.sync_state()
    else:
        session.state = ram.parse_env_state(session.env, frame=session.frame)


def run_reactive_nav(
    session: Any,
    target_px: tuple[int, int],
    *,
    goal_kind: str = "door",
    lock_color: str | None = None,
    item_plm_slot: int | None = None,
    item_name: str | None = None,
    is_elevator: bool = False,
    elevator_dir: str | None = "DOWN",
    goal_radius_px: float = 28.0,
    max_frames: int = 900,
    stall_frames: int = 135,
    max_damage: int | None = None,
    net: DirectWeightReactiveNet | None = None,
    capture_best_snapshot: bool = True,
    min_snapshot_progress_tiles: float = 4.0,
    restore_on_fail: bool = True,
    clip_refresh_interval: int = 15,
    deadline: float | None = None,
) -> ReactiveNavResult:
    """Run Tier 0 reactive neural navigation inside the current room toward ``target_px``.

    Parameters
    ----------
    session:
        Live emulator session (e.g. :class:`MapRandoSession` or ``ControllerSession``).
    target_px:
        Goal pixel coordinates ``(x, y)`` in the current room.
    goal_kind:
        One of ``"door"``, ``"item"``, or ``"region"``.
    lock_color:
        Door lock color (``None``, ``"blue"``, ``"red"``, ``"green"``, ``"yellow"``, etc.).
    item_plm_slot, item_name:
        Item metadata used to confirm pickup when ``goal_kind == "item"``.
    is_elevator:
        True when the target door is an elevator pad.
    max_frames:
        Maximum active navigation frames before stopping with ``"max_frames"``.
    stall_frames:
        Stop early with ``"stalled"`` if BFS distance does not improve for this many frames.
    max_damage:
        Optional damage budget; stop with ``"damage_abort"`` if exceeded.
    net:
        Optional pre-loaded :class:`DirectWeightReactiveNet` (loaded & cached if omitted).
    capture_best_snapshot:
        Save the best grounded, non-hurt, ordinary emulator snapshot when progress
        improves by at least ``min_snapshot_progress_tiles`` tiles.
    restore_on_fail:
        When True (default), restores the initial emulator snapshot on failure while
        still returning ``best_snapshot`` in :class:`ReactiveNavResult`.
    """
    env = session.env
    model = net if net is not None else load_reactive_net()
    model.eval()

    start_snapshot: bytes = env.em.get_state()
    start_frame: int = int(getattr(session, "frame", 0))
    recorded: list[np.ndarray] = []

    if deadline is not None and time.monotonic() >= deadline:
        return ReactiveNavResult(
            reached=False,
            frames=0,
            reason="deadline_exceeded",
            actions=np.zeros((0, N_BUTTONS), dtype=np.int8),
            best_dist_tiles=float("inf"),
            start_dist_tiles=float("inf"),
            best_snapshot=None,
            best_actions_prefix_len=0,
            damage_taken=0,
        )

    # Wait out locked cutscenes (e.g. Landing Site ship exit $0A42 == $E8CD)
    _wait_controllable_recorded(session, recorded, deadline=deadline)

    start_state = ram.parse_env_state(env, frame=session.frame)
    start_room_id = int(start_state.room_id)
    start_health = int(start_state.health)
    last_in_room_pos: tuple[int, int] = (int(start_state.samus_x), int(start_state.samus_y))
    last_door_def_ptr: int = int(getattr(start_state, "door_def_ptr", 0))
    exit_door_def_ptr: int = 0
    caps = pathfind.inventory_caps_from_state(start_state)

    clipdata = ram.read_room_clipdata(env)
    field = build_live_nav_field(
        clipdata.clip,
        clipdata.bts,
        caps,
        target_px,
        goal_kind=goal_kind,
        allow_spikes=False,
    )
    start_dist, _sx, _sy = _sample_tile_dist(
        field,
        int(start_state.samus_x),
        int(start_state.samus_y),
        morphed=_is_morphed_state(start_state),
    )
    if not math.isfinite(start_dist):
        field = build_live_nav_field(
            clipdata.clip,
            clipdata.bts,
            caps,
            target_px,
            goal_kind=goal_kind,
            allow_spikes=True,
        )
        start_dist, _sx, _sy = _sample_tile_dist(
            field,
            int(start_state.samus_x),
            int(start_state.samus_y),
            morphed=_is_morphed_state(start_state),
        )

    if not math.isfinite(start_dist):
        if restore_on_fail:
            _restore_session_state(session, start_snapshot, start_frame)
        return ReactiveNavResult(
            reached=False,
            frames=len(recorded),
            reason="no_path",
            actions=np.zeros((0, N_BUTTONS), dtype=np.int8),
            best_dist_tiles=float("inf"),
            start_dist_tiles=float("inf"),
            best_snapshot=None,
            best_actions_prefix_len=0,
            damage_taken=0,
            last_in_room_px=last_in_room_pos,
            exit_door_def_ptr=0,
        )

    item_baseline = (
        _capture_item_baseline(
            env, start_state, item_plm_slot=item_plm_slot, item_name=item_name
        )
        if goal_kind == "item"
        else None
    )

    h = model.init_hidden(1)
    grid_buf = np.zeros((1, GRID_CHANNELS, GRID_SIZE, GRID_SIZE), dtype=np.float32)
    scalar_buf = np.zeros((1, SCALAR_DIM), dtype=np.float32)

    best_dist = float(start_dist)
    best_snapshot: bytes | None = None
    best_snapshot_dist = float(start_dist)
    best_actions_prefix_len = 0
    frames_since_improve = 0
    damage_taken = 0
    ov = _OverlayState(initial_pbs=int(start_state.power_bombs))

    reached = False
    reason = "max_frames"
    st = start_state

    prev_torch_threads = torch.get_num_threads()
    if prev_torch_threads != 1:
        torch.set_num_threads(1)
    try:
        with torch.no_grad():
            for step_idx in range(max_frames):
                if deadline is not None and time.monotonic() >= deadline:
                    reason = "deadline_exceeded"
                    break

                # Periodically refresh live $7F clipdata if any breakable block or door cap changed
                eff_clip_refresh = (
                    min(clip_refresh_interval, 6)
                    if (ov.bomb_active and clip_refresh_interval > 0)
                    else clip_refresh_interval
                )
                if step_idx > 0 and eff_clip_refresh > 0 and (
                    step_idx % eff_clip_refresh == 0
                ):
                    if int(st.room_id) == start_room_id and int(st.door_transition) == 0:
                        cur_cd = ram.read_room_clipdata(env)
                        if not (
                            np.array_equal(cur_cd.clip, field.clip)
                            and np.array_equal(cur_cd.bts, field.bts)
                        ):
                            caps = pathfind.inventory_caps_from_state(st)
                            new_field = build_live_nav_field(
                                cur_cd.clip,
                                cur_cd.bts,
                                caps,
                                target_px,
                                goal_kind=goal_kind,
                                allow_spikes=field.allow_spikes,
                            )
                            # Ignore transient door-opening animation frames where caps briefly turn 0x8 solid.
                            cand_d, _, _ = _sample_tile_dist(
                                new_field,
                                int(st.samus_x),
                                int(st.samus_y),
                                morphed=_is_morphed_state(st),
                            )
                            if math.isfinite(cand_d):
                                field = new_field

                grid_t, sc_t, dir_x, dir_y, cur_dist, upcoming_req = build_live_observation(
                    env,
                    st,
                    field,
                    target_px,
                    goal_kind=goal_kind,
                    is_elevator=is_elevator,
                    grid_buf=grid_buf,
                    scalar_buf=scalar_buf,
                )

                probs, h, _l1, _l2 = model(grid_t, sc_t, h)
                action = (probs[0].numpy() > 0.5).astype(np.int8)
                action = _apply_overlays(
                    action,
                    st,
                    caps,
                    dir_x=dir_x,
                    dir_y=dir_y,
                    target_px=target_px,
                    goal_kind=goal_kind,
                    lock_color=lock_color,
                    is_elevator=is_elevator,
                    elevator_dir=elevator_dir,
                    upcoming_req=upcoming_req,
                    step_idx=step_idx,
                    ov=ov,
                    field=field,
                )
                ov.prev_a_held = bool(action[BTN["A"]])

                st = _step_recorded(session, action, recorded, "reactive_nav")

                if int(st.room_id) == start_room_id and int(st.game_state) == ram.GS_ORDINARY:
                    if int(st.pose) != POSE_ELEVATOR:
                        last_in_room_pos = (int(st.samus_x), int(st.samus_y))
                    last_door_def_ptr = int(getattr(st, "door_def_ptr", 0))

                cur_health = int(st.health)
                damage_taken = max(damage_taken, max(0, start_health - cur_health))

                # 1. Check death / damage abort
                if cur_health <= 0 or st.dead:
                    reason = "damage_abort"
                    break
                if max_damage is not None and damage_taken > max_damage:
                    reason = "damage_abort"
                    break
                low_hp_floor = min(15, max(1, start_health // 3))
                if cur_health <= low_hp_floor and (damage_taken > 0 or start_health > low_hp_floor):
                    reason = "damage_abort"
                    break

                # 2. Check goal completion
                if goal_kind == "door":
                    if int(st.room_id) != start_room_id:
                        exit_door_def_ptr = int(getattr(st, "door_def_ptr", 0)) or last_door_def_ptr
                        wait_budget = 600 if is_elevator else 320
                        ok, _wait_f = _wait_door_transition_recorded(
                            session,
                            start_room_id,
                            recorded,
                            max_frames=wait_budget,
                            deadline=deadline,
                        )
                        if ok:
                            d_target = math.hypot(
                                last_in_room_pos[0] - target_px[0],
                                last_in_room_pos[1] - target_px[1],
                            )
                            wrong_margin = max(128.0, goal_radius_px * 4.0)
                            if not is_elevator and d_target > wrong_margin:
                                reached = False
                                reason = "wrong_door"
                            else:
                                reached = True
                                reason = "door_entered"
                                best_dist = 0.0
                        else:
                            reason = (
                                "deadline_exceeded"
                                if (deadline is not None and time.monotonic() >= deadline)
                                else "door_transition_timeout"
                            )
                        break
                elif goal_kind == "item":
                    if int(st.room_id) != start_room_id:
                        exit_door_def_ptr = int(getattr(st, "door_def_ptr", 0)) or last_door_def_ptr
                        reason = "accidental_room_change"
                        break
                    assert item_baseline is not None
                    if _is_item_collected(env, st, item_baseline):
                        _wait_item_fanfare_recorded(session, recorded, deadline=deadline)
                        reached = True
                        reason = "item_collected"
                        best_dist = 0.0
                        break
                elif goal_kind == "region":
                    if int(st.room_id) != start_room_id:
                        exit_door_def_ptr = int(getattr(st, "door_def_ptr", 0)) or last_door_def_ptr
                        reason = "accidental_room_change"
                        break
                    if (
                        int(st.game_state) == ram.GS_ORDINARY
                        and int(st.door_transition) == 0
                        and math.hypot(
                            int(st.samus_x) - target_px[0],
                            int(st.samus_y) - target_px[1],
                        )
                        <= goal_radius_px
                    ):
                        reached = True
                        reason = "region_reached"
                        best_dist = 0.0
                        break

                # 3. Track progress, safe grounded checkpoint, and stall guard
                in_transition = (
                    int(st.door_transition) != 0
                    or int(st.room_id) != start_room_id
                    or int(st.pose) == POSE_ELEVATOR
                )
                if in_transition:
                    if goal_kind in ("item", "region") and int(st.room_id) != start_room_id:
                        reason = "accidental_room_change"
                        break
                    frames_since_improve = 0
                    continue

                post_dist, _px, _py = _sample_tile_dist(
                    field,
                    int(st.samus_x),
                    int(st.samus_y),
                    morphed=_is_morphed_state(st),
                )
                if math.isfinite(post_dist):
                    if post_dist <= best_dist - 1.0:
                        best_dist = post_dist
                        frames_since_improve = 0
                    elif ov.unpin_ticks <= 0:
                        frames_since_improve += 1

                    if capture_best_snapshot:
                        safe_grounded = (
                            int(st.vertical_direction) == 0
                            and int(st.invincibility_timer) == 0
                            and int(st.knockback_timer) == 0
                            and int(st.game_state) == ram.GS_ORDINARY
                            and int(st.door_transition) == 0
                            and int(st.room_id) == start_room_id
                            and not _is_wall_latched_state(st)
                        )
                        meaningful_gain = (
                            post_dist <= start_dist - min_snapshot_progress_tiles
                        )
                        strictly_closer = (
                            best_snapshot is None or post_dist <= best_snapshot_dist - 1.0
                        )
                        if safe_grounded and meaningful_gain and strictly_closer:
                            best_snapshot = env.em.get_state()
                            best_snapshot_dist = post_dist
                            best_actions_prefix_len = len(recorded)
                elif ov.unpin_ticks <= 0:
                    frames_since_improve += 1

                eff_stall_frames = (
                    max(stall_frames, 210) if caps.space_jump else stall_frames
                )
                if ov.bomb_active:
                    eff_stall_frames = max(eff_stall_frames, 280)
                if frames_since_improve >= eff_stall_frames:
                    reason = "stalled"
                    break
    finally:
        if prev_torch_threads != 1:
            torch.set_num_threads(prev_torch_threads)

    if not reached and restore_on_fail:
        _restore_session_state(session, start_snapshot, start_frame)

    actions_arr = (
        np.stack(recorded, axis=0).astype(np.int8, copy=False)
        if recorded
        else np.zeros((0, N_BUTTONS), dtype=np.int8)
    )
    return ReactiveNavResult(
        reached=reached,
        frames=len(recorded),
        reason=reason,
        actions=actions_arr,
        best_dist_tiles=float(best_dist),
        start_dist_tiles=float(start_dist),
        best_snapshot=best_snapshot,
        best_actions_prefix_len=best_actions_prefix_len,
        damage_taken=damage_taken,
        last_in_room_px=last_in_room_pos,
        exit_door_def_ptr=exit_door_def_ptr,
    )


__all__ = [
    "DEFAULT_WEIGHTS_PATH",
    "LiveNavField",
    "ReactiveNavResult",
    "SNES12_NAMES",
    "build_live_nav_field",
    "build_live_observation",
    "live_bfs_compass",
    "load_reactive_net",
    "run_reactive_nav",
]
