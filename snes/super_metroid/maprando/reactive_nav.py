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

import dataclasses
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
_ADDR_FX1_LIQUID_Y = 0x195E
_ADDR_FX1_TYPE = 0x1964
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
    screw_mask: np.ndarray | None = None
    water_y_px: int | None = None
    step_cost: np.ndarray | None = None
    fall_cost: np.ndarray | None = None
    high_air_mask: np.ndarray | None = None
    res_bts: np.ndarray | None = None
    crumble_mask: np.ndarray | None = None


def _read_live_liquid_y(env: Any, room_height_tiles: int) -> int | None:
    """Return live FX1 liquid surface Y in pixels when liquid is active in the current room."""
    if env is None or room_height_tiles <= 0:
        return None
    try:
        fx_type = int(ram.read_wram_u16(env, _ADDR_FX1_TYPE))
        if fx_type == 0:
            return None
        liq_y = int(ram.read_wram_u16(env, _ADDR_FX1_LIQUID_Y))
    except Exception:
        return None
    if 0 < liq_y < room_height_tiles * TILE_PX:
        return liq_y
    return None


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
    fall_cost: np.ndarray | None = None,
    ceil_slope: np.ndarray | None = None,
    floor_slope: np.ndarray | None = None,
    crumble_mask: np.ndarray | None = None,
) -> np.ndarray:
    """Compute weighted 4-connected directional distance from every tile to ``target_blk``."""
    h, w = traversable.shape
    if h == 0 or w == 0:
        return np.zeros((h, w), dtype=np.float32)

    tx = max(0, min(w - 1, int(target_blk[0])))
    ty = max(0, min(h - 1, int(target_blk[1])))

    n = h * w
    inf = float("inf")
    tr = traversable.ravel().tolist()
    sc = step_cost.ravel().tolist()
    use_fc = fall_cost is not None
    fc = fall_cost.ravel().tolist() if use_fc else sc
    has_slopes = ceil_slope is not None and floor_slope is not None
    cs = ceil_slope.ravel().tolist() if has_slopes else None
    fs = floor_slope.ravel().tolist() if has_slopes else None
    cm = crumble_mask.ravel().tolist() if crumble_mask is not None else None

    dist = [inf] * n
    heap: list[tuple[float, int]] = []
    heappop = heapq.heappop
    heappush = heapq.heappush

    # Seed target tile if traversable; otherwise seed immediate 4-neighbors (or nearest
    # traversable tile). Never seed across a 1-tile solid wall into an unrelated chamber!
    t_idx = ty * w + tx
    if tr[t_idx]:
        dist[t_idx] = 0.0
        heappush(heap, (0.0, t_idx))
    else:
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            nx, ny = tx + dx, ty + dy
            if 0 <= nx < w and 0 <= ny < h:
                idx = ny * w + nx
                if tr[idx]:
                    dist[idx] = 1.0
                    heappush(heap, (1.0, idx))

    if not heap:
        nearest = pathfind._nearest_traversable(traversable, (tx, ty))
        if nearest is None:
            return np.full((h, w), np.inf, dtype=np.float32)
        idx = nearest[1] * w + nearest[0]
        dist[idx] = 0.0
        heappush(heap, (0.0, idx))

    wm1 = w - 1
    nw = n - w
    while heap:
        d, u = heappop(heap)
        if d > dist[u] + 1e-9:
            continue
        x = u % w
        crumble_u = cm is not None and cm[u]
        if not crumble_u:
            # Horizontal neighbors: forward step (x +/- 1, y) -> (x, y)
            if use_fc:
                nd_h = d + fc[u]
                if x < wm1:
                    v = u + 1
                    if tr[v] and nd_h < dist[v] - 1e-9:
                        dist[v] = nd_h
                        heappush(heap, (nd_h, v))
                if x:
                    v = u - 1
                    if tr[v] and nd_h < dist[v] - 1e-9:
                        dist[v] = nd_h
                        heappush(heap, (nd_h, v))
            else:
                if x < wm1:
                    v = u + 1
                    if tr[v]:
                        nd_h = d + sc[v]
                        if nd_h < dist[v] - 1e-9:
                            dist[v] = nd_h
                            heappush(heap, (nd_h, v))
                if x:
                    v = u - 1
                    if tr[v]:
                        nd_h = d + sc[v]
                        if nd_h < dist[v] - 1e-9:
                            dist[v] = nd_h
                            heappush(heap, (nd_h, v))
            # Lower neighbor v = u + w: forward upward climb (x, y+1) -> (x, y)
            if u < nw:
                v = u + w
                if tr[v] and (not has_slopes or (not cs[v] and not fs[u])):
                    nd_up = d + (sc[u] if use_fc else sc[v])
                    if nd_up < dist[v] - 1e-9:
                        dist[v] = nd_up
                        heappush(heap, (nd_up, v))
        # Upper neighbor v = u - w: forward downward drop (x, y-1) -> (x, y)
        if u >= w:
            v = u - w
            if tr[v] and (not has_slopes or (not fs[v] and not cs[u])):
                nd_dn = d + (fc[u] if use_fc else sc[v])
                if nd_dn < dist[v] - 1e-9:
                    dist[v] = nd_dn
                    heappush(heap, (nd_dn, v))

    return np.asarray(dist, dtype=np.float32).reshape((h, w))


def _bg_fetch_nav_field(
    bg_planner: Any,
    room_id: int,
    target_px: tuple[int, int],
    clipdata: Any,
    caps: pathfind.InventoryCaps,
    *,
    goal_kind: str,
    allow_spikes: bool,
    water_y_px: int | None,
    submit: bool,
) -> "LiveNavField | None":
    """Look up a worker-built nav field for live clipdata; optionally queue it on a miss.

    Never raises: any worker error returns ``None`` so callers fall back to a local build.
    """
    caps_kwargs = dataclasses.asdict(caps)
    tgt = (int(target_px[0]), int(target_px[1]))
    try:
        nf = bg_planner.lookup_nav_field(
            int(room_id), tgt, clipdata.clip, bts=clipdata.bts, goal_kind=goal_kind,
            allow_spikes=allow_spikes, water_y_px=water_y_px, caps_kwargs=caps_kwargs,
            record_metric=True,
        )
        if nf is None and submit:
            bg_planner.submit_nav_field(
                room_id=int(room_id), target_px=tgt, clip=clipdata.clip, bts=clipdata.bts,
                caps_kwargs=caps_kwargs, goal_kind=goal_kind, allow_spikes=allow_spikes,
                water_y_px=water_y_px,
            )
    except Exception:
        return None
    return nf if isinstance(nf, LiveNavField) else None


def build_live_nav_field(
    clip: np.ndarray,
    bts: np.ndarray | None,
    caps: pathfind.InventoryCaps,
    target_px: tuple[int, int],
    *,
    goal_kind: str = "door",
    allow_spikes: bool = False,
    water_row: int | None = None,
    water_y_px: int | None = None,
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

    phys = pathfind._build_physics_grid(clip_arr, bts_arr, caps, allow_spikes)
    traversable = phys.traversable.copy()
    req_mask = phys.req.copy()
    res_clip, res_bts = _resolve_clip_bts_arrays(clip_arr, bts_arr)
    if res_bts is not None:
        is_slope = res_clip == 0x1
        ceil_slope = is_slope & ((res_bts & 0x80) != 0)
        floor_slope = is_slope & ((res_bts & 0x80) == 0)
    else:
        ceil_slope = np.zeros((h, w), dtype=bool)
        floor_slope = np.zeros((h, w), dtype=bool)

    # A ceiling slope (bts & 0x80) sitting directly atop a solid or breakable tile
    # leaves < 12px of clearance (impassable even morphed); exclude it so BFS routes
    # through the breakable blocks below (e.g. Parlor 0x92FD top-left bomb wall).
    if h > 1 and np.any(ceil_slope):
        below_blocking = np.isin(res_clip[1:, :], (0x8, 0xA, 0xC, 0xE, 0xF))
        pinched_ceil = np.zeros((h, w), dtype=bool)
        pinched_ceil[:-1, :] = ceil_slope[:-1, :] & below_blocking
        if np.any(pinched_ceil):
            traversable = traversable & (~pinched_ceil)

    # Super Metroid PLM shot-trigger / hidden-item blocks (e.g. Chozo orbs 0xC/0x44..0x45,
    # door caps 0xC/0x40..0x43, gate triggers >=0x40, and 0xB/>=0x40 item tiles) are traversable.
    plm_item_tiles = np.zeros((h, w), dtype=bool)
    if res_bts is not None:
        plm_shot_blocks = (res_clip == 0xC) & (res_bts >= 0x40)
        if np.any(plm_shot_blocks):
            traversable = traversable | plm_shot_blocks
            req_mask = np.where(
                plm_shot_blocks, req_mask | pathfind._REQ_SHOOT, req_mask
            ).astype(np.uint8, copy=False)
        plm_item_tiles = (res_clip == 0xB) & (res_bts >= 0x40)
        if np.any(plm_item_tiles):
            traversable = traversable | plm_item_tiles
            req_mask = np.where(
                plm_item_tiles, req_mask | pathfind._REQ_SHOOT, req_mask
            ).astype(np.uint8, copy=False)

    # DirectWeightReactiveNet cannot shinespark or speed-boost break _REQ_SPEED
    # blocks (e.g. Aqueduct B0E vertical shinespark floor); exclude them so the
    # distance field routes around them (or fails fast with no_path for Tier 1).
    speed_only_mask = (req_mask & pathfind._REQ_SPEED) != 0
    if np.any(speed_only_mask):
        traversable = traversable & (~speed_only_mask)

    tx = max(0, min(w - 1, int(target_px[0]) // TILE_PX))
    ty = max(0, min(h - 1, int(target_px[1]) // TILE_PX))

    # Exclude non-target EXTERIOR door transitions (0x9 on the room perimeter) and their
    # immediately adjacent door caps (0xC with bts 0x40..0x43) from traversable space and
    # door_pad so Samus never shoots open or walks into an unrelated room exit while passing
    # by it in a shaft. Interior intra-room doors (e.g. Green Brinstar Main Shaft scroll doors)
    # stay traversable so multi-section rooms never disconnect.
    yy_idx, xx_idx = np.indices((h, w))
    near_target_door = (
        (goal_kind == "door")
        & (np.abs(xx_idx - tx) <= 4)
        & (np.abs(yy_idx - ty) <= 4)
    )
    on_perimeter = (xx_idx == 0) | (xx_idx == w - 1) | (yy_idx == 0) | (yy_idx == h - 1)
    non_target_door = (res_clip == 0x9) & on_perimeter & (~near_target_door)
    adj_ntd = np.zeros((h, w), dtype=bool)
    if np.any(non_target_door):
        if w > 1:
            adj_ntd[:, 1:] |= non_target_door[:, :-1]
            adj_ntd[:, :-1] |= non_target_door[:, 1:]
        if h > 1:
            adj_ntd[1:, :] |= non_target_door[:-1, :]
            adj_ntd[:-1, :] |= non_target_door[1:, :]
    if res_bts is not None:
        non_target_cap = (
            (res_clip == 0xC)
            & (res_bts >= 0x40)
            & (res_bts <= 0x43)
            & adj_ntd
        )
    else:
        non_target_cap = np.zeros((h, w), dtype=bool)
    non_target_door_block = non_target_door | non_target_cap
    if np.any(non_target_door_block):
        traversable = traversable & (~non_target_door_block)

    # Channel 1 (door / shootable / breakable):
    # - 0xC (shot/super/PB/speed blocks, target/interior door caps, Chozo orbs) and 0xF (bomb blocks)
    #   when traversable with caps
    # - target/interior 0x9 (door transition tiles) when navigating to a door
    breakable_mask = ((res_clip == 0xC) | (res_clip == 0xF) | plm_item_tiles) & traversable
    if goal_kind == "door":
        door_mask = ((res_clip == 0x9) & (~non_target_door)) | breakable_mask
    else:
        door_mask = breakable_mask

    # Channel 0 (solid terrain):
    # Everything that is NOT open air/slope/door/crumble and NOT a breakable tile we can shoot through.
    solid_mask = (
        (res_clip == 0x8)
        | (res_clip == 0xA)
        | (res_clip == 0xE)
        | speed_only_mask
        | non_target_door_block
        | (((res_clip == 0xB) | (res_clip == 0xC) | (res_clip == 0xF)) & (~traversable))
    )

    if caps.screw_attack and res_bts is not None:
        screw_mask = (
            ((res_clip == 0xF) & (res_bts == 0x07))
            | ((res_clip == 0xC) & ((res_bts == 0x0E) | (res_bts == 0x0F)))
        ) & traversable
    else:
        screw_mask = np.zeros((h, w), dtype=bool)

    # Build tile-unit costs for the reactive corridor compass.
    # Without Space Jump, add calibrated gravity/jump-reach penalties to upward/horizontal
    # steps while keeping downward falls cheap so shafts route across stepping platforms
    # instead of pointing straight up unreachable mid-air (while keeping penalties strictly
    # below suitless water +12 and spikes +20 so jumpable gaps stay above hazards).
    nav_cost = np.ones((h, w), dtype=np.float32)
    crumble_mask = (res_clip == 0xB) & (~plm_item_tiles)
    nav_cost = np.where(crumble_mask, nav_cost + 0.5, nav_cost)
    if res_bts is not None:
        slow_sand = (res_clip == 0x3) & (res_bts == 0x81)
        if np.any(slow_sand):
            nav_cost = np.where(slow_sand, nav_cost + 8.0, nav_cost)
            if h > 1:
                nav_cost[:-1, :] = np.where(slow_sand[1:, :], nav_cost[:-1, :] + 4.0, nav_cost[:-1, :])
    nav_cost = np.where(breakable_mask, nav_cost + 1.5, nav_cost)
    nav_cost = np.where(
        (req_mask & pathfind._REQ_MORPH) != 0, nav_cost + 1.5, nav_cost
    )
    if np.any(adj_ntd):
        nav_cost = np.where(adj_ntd, nav_cost + 4.0, nav_cost)
    if allow_spikes:
        nav_cost = np.where(res_clip == 0xA, nav_cost + 20.0, nav_cost)
    eff_water_row = water_row if water_row is not None else (water_y_px // TILE_PX if water_y_px is not None else None)
    if not caps.gravity and eff_water_row is not None and 0 <= eff_water_row < h:
        nav_cost[eff_water_row:, :] += 12.0

    fall_cost = nav_cost.copy()
    if not caps.space_jump:
        high_air = phys.air_height > phys.max_jump_tiles
        up_air_pen = np.zeros((h, w), dtype=np.float32)
        if caps.wall_jump:
            up_air_pen = np.where(high_air & phys.near_wall, 2.5, up_air_pen)
            up_air_pen = np.where(high_air & (~phys.near_wall), 12.0, up_air_pen)
        else:
            up_air_pen = np.where(high_air, 12.0, up_air_pen)
        up_cost = (nav_cost + up_air_pen).astype(np.float32, copy=False)
        high_air_mask: np.ndarray | None = up_air_pen >= 5.0
    else:
        up_cost = nav_cost
        high_air_mask = None

    pad = GRID_CENTER
    solid_pad = np.pad(
        solid_mask.astype(np.float32), pad, mode="constant", constant_values=1.0
    )
    door_pad = np.pad(
        door_mask.astype(np.float32), pad, mode="constant", constant_values=0.0
    )

    dist_grid = _reverse_distance_field(
        traversable,
        up_cost,
        (tx, ty),
        fall_cost=fall_cost,
        ceil_slope=ceil_slope,
        floor_slope=floor_slope,
        crumble_mask=crumble_mask,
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
        screw_mask=screw_mask,
        water_y_px=water_y_px if water_y_px is not None else (water_row * TILE_PX if water_row is not None else None),
        step_cost=up_cost,
        fall_cost=fall_cost,
        high_air_mask=high_air_mask,
        res_bts=res_bts,
        crumble_mask=crumble_mask,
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
    high_air_mask: np.ndarray | None = None,
    crumble_mask: np.ndarray | None = None,
) -> bool:
    h, w = traversable.shape
    steps = max(abs(x1 - x0), abs(y1 - y0))
    if steps <= 1:
        if not (0 <= x1 < w and 0 <= y1 < h and traversable[y1, x1]):
            return False
        if crumble_mask is not None and bool(crumble_mask[y1, x1]) and (y1 <= y0 or x1 != x0):
            return False
        if x1 != x0 and y1 > y0 and not bool(traversable[y0, x1]):
            return False
        if x1 != x0 and y1 < y0 and not bool(traversable[y1, x0]):
            return False
        if ceil_slope is not None and floor_slope is not None:
            if y1 < y0 and (ceil_slope[y0, x0] or floor_slope[y1, x1]):
                return False
            if y1 > y0 and (floor_slope[y0, x0] or ceil_slope[y1, x1]):
                return False
        if high_air_mask is not None and y1 < y0 and bool(high_air_mask[y1, x1]):
            return False
        return True
    px, py = x0, y0
    for i in range(1, steps + 1):
        t = i / steps
        tx = int(round(x0 + (x1 - x0) * t))
        ty = int(round(y0 + (y1 - y0) * t))
        if not (0 <= tx < w and 0 <= ty < h and traversable[ty, tx]):
            return False
        if crumble_mask is not None and bool(crumble_mask[ty, tx]) and (ty <= py or tx != px):
            return False
        if tx != px and ty > py and not bool(traversable[py, tx]):
            return False
        if tx != px and ty < py and not bool(traversable[ty, px]):
            return False
        if ceil_slope is not None and floor_slope is not None:
            if ty < py and (ceil_slope[py, px] or floor_slope[ty, tx]):
                return False
            if ty > py and (floor_slope[py, px] or ceil_slope[ty, tx]):
                return False
        if high_air_mask is not None and ty < py and bool(high_air_mask[ty, tx]):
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
        cur_val = float(field.dist_grid[py, px])
        best_score = (float("inf"), float("inf"))
        best_next = (px, py)
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            nx, ny = px + dx, py + dy
            if 0 <= nx < w and 0 <= ny < h:
                if dy < 0 and (field.ceil_slope[py, px] or field.floor_slope[ny, nx]):
                    continue
                if dy <= 0 and (
                    bool(field.crumble_mask[ny, nx])
                    if field.crumble_mask is not None
                    else (field.res_clip[ny, nx] == 0xB)
                ):
                    continue
                if dy > 0 and (field.floor_slope[py, px] or field.ceil_slope[ny, nx]):
                    continue
                cand = float(field.dist_grid[ny, nx])
                if cand < cur_val - 1e-5:
                    if dy < 0 and field.step_cost is not None:
                        edge_c = float(field.step_cost[ny, nx])
                    elif field.fall_cost is not None:
                        edge_c = float(field.fall_cost[ny, nx])
                    elif field.step_cost is not None:
                        edge_c = float(field.step_cost[ny, nx])
                    else:
                        edge_c = 1.0
                    score = (edge_c + cand, cand)
                    if score < best_score:
                        best_score = score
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
            high_air_mask=field.high_air_mask,
            crumble_mask=field.crumble_mask,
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
            high_air_mask=field.high_air_mask,
            crumble_mask=field.crumble_mask,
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
    near_elev_obs = (
        is_elevator
        and abs(target_px[0] - sx) <= 48
        and abs(target_px[1] - sy) <= 48
    )
    sc[0, SC["goal_is_elevator"]] = 1.0 if near_elev_obs else 0.0
    sc[0, SC["goal_is_item"]] = goal_is_item_flag
    sc[0, SC["goal_is_boss"]] = 0.0

    if enemies:
        # While falling (vdir == 2), prioritize threats still below Samus (dy >= -8)
        # over enemies already safely passed overhead so stacked vertical shaft enemies
        # (e.g. Fast Pillars Yellow Pirates) do not mask the next threat below.
        cand_enemies = enemies
        if vdir == 2:
            below_enemies = [
                e for e in enemies
                if 4 <= (int(e.y) - sy) <= 160 and abs(int(e.x) - sx) <= 128
            ]
            if below_enemies:
                cand_enemies = below_enemies
        elif vdir == 1:
            above_enemies = [
                e for e in enemies
                if -120 <= (int(e.y) - sy) <= -4 and abs(int(e.x) - sx) <= 128
            ]
            if above_enemies:
                cand_enemies = above_enemies
        nearest = min(
            cand_enemies, key=lambda e: (int(e.x) - sx) ** 2 + (int(e.y) - sy) ** 2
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
    max_frames: int = 480,
    deadline: float | None = None,
) -> tuple[bool, int]:
    idle = np.zeros(N_BUTTONS, dtype=np.int8)
    frames = 0
    env = getattr(session, "env", None)
    has_wram = env is not None and (
        getattr(env, "wram", None) is not None or callable(getattr(env, "get_ram", None))
    )
    for _ in range(max_frames):
        if deadline is not None and time.monotonic() >= deadline:
            return False, frames
        st = session.state
        elev_busy = has_wram and ram.read_wram_u16(env, 0x0E18) != 0
        if (
            int(st.room_id) != start_room_id
            and int(st.game_state) == ram.GS_ORDINARY
            and int(st.door_transition) == 0
            and not elev_busy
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
    prev_up_held: bool = False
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
    ibj_phase: int = 0
    elev_morph_phase: int = 0
    pit_jump_active: bool = False
    latched_frames: int = 0
    morphed_bomb_frames: int = 0
    latch_start_hp: int = 0
    leech_cooldown: int = 0
    frozen_shoot_frames: int = 0
    frozen_shoot_cooldown: int = 0
    last_supers: int = -1
    super_door_cooldown: int = 0


def _desired_door_weapon(
    lock_color: str | None,
    state: ram.SuperMetroidState,
) -> int | None:
    if lock_color is None or int(getattr(state, "timer_type", 0)) in (4, 6):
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
    enemy_rel_px: tuple[float, float] | None = None,
    frozen_enemy_rel_px: tuple[float, float] | None = None,
) -> np.ndarray:
    """Apply clean Map Rando overlays on top of DirectWeightReactiveNet's button vector."""
    ordinary = (
        int(state.game_state) == ram.GS_ORDINARY and int(state.door_transition) == 0
    )
    if not ordinary:
        return action

    cur_supers = int(state.super_missiles)
    if ov.last_supers >= 0 and cur_supers < ov.last_supers:
        ov.super_door_cooldown = max(ov.super_door_cooldown, 75)
    elif ov.super_door_cooldown > 0:
        ov.super_door_cooldown -= 1
    ov.last_supers = cur_supers

    sx = int(state.samus_x)
    sy = int(state.samus_y)
    dx_t = target_px[0] - sx
    dy_t = target_px[1] - sy
    dist_px = math.hypot(dx_t, dy_t)
    morphed = _is_morphed_state(state)
    crouched = _is_crouched_state(state)
    # Samus can only crouch (mtype=5 / crouch pose) on solid ground; landing crouched can leave stale vd==2.
    grounded = int(state.vertical_direction) == 0 or crouched
    vx_zero = abs(int(state.velocity_x)) == 0 and abs(int(state.momentum_x)) == 0
    vy_zero = abs(int(state.velocity_y)) == 0

    if grounded and sx == ov.prev_samus_x:
        ov.gnd_still_frames += 1
    else:
        ov.gnd_still_frames = 0
    ov.prev_samus_x = sx

    # Local terrain queries for Space Jump gating and mid-room 0xC shot blocks.
    has_field = field is not None and field.width > 0 and field.height > 0
    water_y = field.water_y_px if has_field and field is not None else None
    in_suitless_water = (not caps.gravity) and (water_y is not None) and (sy >= water_y)
    near_suitless_water = (
        (not caps.gravity)
        and (water_y is not None)
        and (sy < water_y)
        and (target_px[1] < water_y)
        and (sy >= water_y - 112)
    )
    enemy_above = (
        not caps.screw_attack
        and enemy_rel_px is not None
        and abs(enemy_rel_px[0]) <= 80.0
        and -76.0 <= enemy_rel_px[1] <= -8.0
    )
    can_space_jump = caps.space_jump and not in_suitless_water
    near_elevator_pad = is_elevator and abs(dx_t) <= 32 and abs(dy_t) <= 32
    floor_door_below = False
    floor_door_weapon: int | None = None
    if goal_kind == "door" and not morphed and not near_elevator_pad and 24 < dy_t <= 112 and abs(dx_t) <= 44:
        norm_lock_fd = (lock_color or "").strip().lower() or None
        if norm_lock_fd == "red":
            floor_door_weapon = (
                _WEAPON_SUPER if int(state.super_missiles) > 0
                else (_WEAPON_MISSILE if int(state.missiles) >= 5 else None)
            )
        elif norm_lock_fd == "green":
            floor_door_weapon = _WEAPON_SUPER if int(state.super_missiles) > 0 else None
        elif norm_lock_fd is None or norm_lock_fd in _BEAM_LOCK_COLORS:
            floor_door_weapon = _WEAPON_BEAM
        if floor_door_weapon is not None and has_field:
            assert field is not None
            fbx = max(0, min(field.width - 1, sx // TILE_PX))
            foot_by_fd = min(field.height - 1, (sy + 24) // TILE_PX)

            def _is_floor_hatch_cap(tx_fd: int, ty_fd: int) -> bool:
                if int(field.res_clip[ty_fd, tx_fd]) != 0xC:
                    return False
                # Floor hatches have 0x9 door transition tiles 1-2 rows below the 0xC cap,
                # never horizontally adjacent (unlike vertical flush-wall side doors such as West Ocean n4).
                if any(
                    0 <= tx_fd + ddx < field.width and int(field.res_clip[ty_fd, tx_fd + ddx]) == 0x9
                    for ddx in (-1, 1)
                ):
                    return False
                return any(
                    ty_fd + ddy < field.height and int(field.res_clip[ty_fd + ddy, tx_fd]) == 0x9
                    for ddy in (1, 2)
                )

            for fyy in range(foot_by_fd, min(field.height, foot_by_fd + 3)):
                if _is_floor_hatch_cap(fbx, fyy):
                    floor_door_below = True
                    break
            if not floor_door_below and abs(dx_t) <= 24:
                tbx_fd = max(0, min(field.width - 1, target_px[0] // TILE_PX))
                for fyy in range(max(0, (target_px[1] // TILE_PX) - 3), min(field.height, (target_px[1] // TILE_PX) + 1)):
                    if _is_floor_hatch_cap(tbx_fd, fyy):
                        floor_door_below = True
                        break
    ceil_blocked = False
    ceil_2tile_blocked = False
    center_ceil_2tile_blocked = False
    left_edge_ceil_blocked = False
    right_edge_ceil_blocked = False
    floor_close_below = False
    pit_ahead = False
    wall_ahead = False
    overhang_ahead = False
    screw_block_ahead = False
    screw_block_above_ahead = False
    crumble_ahead = False
    shot_above = False
    shot_below = False
    shot_below_weapon = _WEAPON_BEAM
    shot_aligned_ahead = False
    in_narrow_pit = False
    in_quicksand = False
    low_tunnel_ahead = False
    elev_tunnel_ty: int | None = None
    elev_tunnel_step_x = 0
    elev_tunnel_needs_shot = False
    super_block_blk: tuple[int, int] | None = None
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
        in_quicksand = (
            field.res_bts is not None
            and any(
                0 <= by + qk < fh
                and int(field.res_clip[by + qk, bx]) == 0x3
                and int(field.res_bts[by + qk, bx]) == 0x81
                for qk in ((0,) if morphed else (0, 1, 2))
            )
        )

        def _tile_floor(tx: int, ty: int) -> bool:
            if not (0 <= tx < fw and 0 <= ty < fh):
                return True
            return (
                _tile_solid(tx, ty)
                or bool(field.floor_slope[ty, tx])
                or (int(field.res_clip[ty, tx]) == 0x3 and int(field.bts[ty, tx]) >= 0x80)
            )

        def _tile_blocks_stand(tx: int, ty: int) -> bool:
            if not (0 <= tx < fw and 0 <= ty < fh):
                return True
            rc = int(field.res_clip[ty, tx])
            return rc in (0x8, 0xA, 0xB, 0xC, 0xE, 0xF) or bool(field.ceil_slope[ty, tx])

        left_col = max(0, min(fw - 1, (sx - 7) // TILE_PX))
        right_col = max(0, min(fw - 1, (sx + 7) // TILE_PX))
        center_ceil_2tile_blocked = _tile_blocks_stand(bx, by - 1) or _tile_blocks_stand(bx, by - 2)
        left_edge_ceil_blocked = (left_col != bx) and (
            _tile_blocks_stand(left_col, by - 1) or _tile_blocks_stand(left_col, by - 2)
        )
        right_edge_ceil_blocked = (right_col != bx) and (
            _tile_blocks_stand(right_col, by - 1) or _tile_blocks_stand(right_col, by - 2)
        )
        ceil_2tile_blocked = (
            center_ceil_2tile_blocked or left_edge_ceil_blocked or right_edge_ceil_blocked
        )

        for ddy in (1, 2):
            yy = by - ddy
            if yy < 0 or _tile_solid(bx, yy) or bool(field.ceil_slope[yy, bx]):
                ceil_blocked = True
                break

        step_x = 1 if dir_x > 0.05 else (-1 if dir_x < -0.05 else 0)
        spike_ahead_above = any(
            0 <= by - ddy < fh
            and 0 <= bx + ddx < fw
            and int(field.res_clip[by - ddy, bx + ddx]) == 0xA
            for ddx in ((0, step_x, step_x * 2) if step_x != 0 else (0,))
            for ddy in (1, 2, 3)
        )
        if spike_ahead_above:
            ceil_blocked = True

        for ddy in (1, 2, 3):
            yy = by + ddy
            if 0 <= yy < fh and _tile_floor(bx, yy):
                floor_close_below = True
                break

        if step_x != 0:
            ax = bx + step_x
            if 0 <= ax < fw:
                wall_ahead = _tile_solid(ax, by)
                wall_ahead_body = (
                    wall_ahead
                    or (by > 0 and _tile_solid(ax, by - 1))
                    or int(field.res_clip[by, ax]) == 0xF
                    or (by > 0 and int(field.res_clip[by - 1, ax]) == 0xF)
                )
                if wall_ahead_body:
                    # Distinguish an overhang/stalactite (passage opens below) from a step/ledge (climb above).
                    best_above = float("inf")
                    for yy in range(by - 1, max(-1, by - 5), -1):
                        if _tile_solid(bx, yy):
                            break
                        if not _tile_solid(ax, yy) and bool(field.traversable[yy, ax]):
                            d_a = float(field.dist_grid[yy, ax])
                            if d_a < best_above:
                                best_above = d_a
                    best_below = float("inf")
                    for yy in range(by + 1, min(fh, by + 5)):
                        if _tile_floor(bx, yy):
                            break
                        if not _tile_solid(ax, yy) and bool(field.traversable[yy, ax]):
                            d_b = float(field.dist_grid[yy, ax])
                            if d_b < best_below:
                                best_below = d_b
                    if math.isfinite(best_below) and (
                        not math.isfinite(best_above)
                        or (best_below <= best_above + 0.5 and dir_y >= -0.05)
                    ):
                        overhang_ahead = True
                pit_ahead = not _tile_floor(ax, by + 2)
                if (
                    caps.screw_attack
                    and not morphed
                    and field.screw_mask is not None
                    and field.screw_mask.shape == (fh, fw)
                ):
                    for ddx in (0, 1, 2, 3):
                        sx_b = bx + step_x * ddx
                        if not (0 <= sx_b < fw):
                            break
                        for ddy in (-3, -2, -1, 0, 1):
                            sy_b = by + ddy
                            if 0 <= sy_b < fh and bool(field.screw_mask[sy_b, sx_b]):
                                if ddy >= -2:
                                    screw_block_ahead = True
                                if ddy <= -2:
                                    screw_block_above_ahead = True
                        if screw_block_ahead and screw_block_above_ahead:
                            break
                if (
                    caps.morph
                    and not morphed
                    and not near_elevator_pad
                    and (
                        (dir_y > -0.25 and abs(dir_y) < 0.65)
                        or (dir_y > -0.85 and bool(upcoming_req & pathfind._REQ_MORPH))
                    )
                ):
                    cur_d = float(field.dist_grid[by, bx])
                    # Elevated 1-tile-tall morph tunnel mouth (floor at ax is 1 tile higher than floor at bx,
                    # e.g. West Ocean y=91 C01 tunnel above y=93 floor). Check by+1 too while rising above mouth!
                    for cand_ty in (by, by + 1, by - 1):
                        if (
                            1 <= cand_ty < fh - 2
                            and not _tile_solid(ax, cand_ty)
                            and bool(field.traversable[cand_ty, ax])
                            and _tile_solid(ax, cand_ty - 1)
                            and _tile_solid(ax, cand_ty + 1)
                            and not _tile_solid(bx, cand_ty + 1)
                            and (
                                _tile_floor(bx, cand_ty + 2)
                                or (
                                    not grounded
                                    and (
                                        ov.elev_morph_phase > 0
                                        or (
                                            int(state.movement_type) in (2, _SPIN_JUMP_MTYPE, _WALL_JUMP_MTYPE, 23)
                                            and (
                                                int(state.vertical_direction) == 1
                                                or (int(state.vertical_direction) == 2 and int(state.velocity_y) <= 1)
                                            )
                                            and sy <= cand_ty * TILE_PX + 14
                                        )
                                    )
                                )
                            )
                            and float(field.dist_grid[cand_ty, ax]) < cur_d + 1.5
                        ):
                            elev_tunnel_ty = cand_ty
                            elev_tunnel_step_x = step_x
                            elev_tunnel_needs_shot = (
                                int(field.res_clip[cand_ty, ax]) == 0xC
                                and bool(int(field.req_mask[cand_ty, ax]) & pathfind._REQ_SHOOT)
                            )
                            break
                    if elev_tunnel_ty is None and (grounded or floor_close_below):
                        if (
                            not _tile_solid(ax, by)
                            and bool(field.traversable[by, ax])
                            and float(field.dist_grid[by, ax]) < cur_d
                            and (
                                _tile_solid(ax, by - 1)
                                or (_tile_solid(ax, by - 2) and _tile_floor(ax, by + 1))
                            )
                        ):
                            low_tunnel_ahead = True
                        elif (
                            (_tile_solid(ax, by) or not bool(field.traversable[by, ax]))
                            and by + 1 < fh
                            and not _tile_solid(ax, by + 1)
                            and bool(field.traversable[by + 1, ax])
                            and (
                                _tile_floor(ax, by + 2)
                                or bool(int(field.req_mask[by + 1, ax]) & pathfind._REQ_MORPH)
                            )
                            and float(field.dist_grid[by + 1, ax]) < cur_d
                        ):
                            low_tunnel_ahead = True
        if (
            not low_tunnel_ahead
            and not morphed
            and caps.morph
            and caps.bombs
            and dir_y < -0.25
            and by >= 2
            and _tile_solid(bx - 1, by)
            and _tile_solid(bx + 1, by)
            and not _tile_solid(bx, by - 1)
            and _tile_solid(bx, by - 2)
            and bool(field.traversable[by - 1, bx])
            and float(field.dist_grid[by - 1, bx]) < float(field.dist_grid[by, bx])
        ):
            # Standing/airborne inside a 1-tile-wide upward chimney capped by a 1-tile morph ceiling:
            # morph so IBJ chimney_climb carries Samus cleanly into the upper 1-tile passage.
            low_tunnel_ahead = True
        if (
            not low_tunnel_ahead
            and grounded
            and not morphed
            and caps.morph
            and dir_y > 0.3
            and by + 2 < fh
            and _tile_floor(bx, by + 2)
        ):
            cur_d_j = float(field.dist_grid[by, bx])
            for jog_d in (-1, 1):
                jx = bx + jog_d
                if (
                    0 <= jx < fw
                    and (_tile_solid(jx, by) or not bool(field.traversable[by, jx]))
                    and not _tile_solid(jx, by + 1)
                    and bool(field.traversable[by + 1, jx])
                    and float(field.dist_grid[by + 1, jx]) < cur_d_j
                ):
                    low_tunnel_ahead = True
                    break
        def _is_crumble_tile(tx_c: int, ty_c: int) -> bool:
            if not (0 <= tx_c < fw and 0 <= ty_c < fh):
                return False
            if field.crumble_mask is not None:
                return bool(field.crumble_mask[ty_c, tx_c])
            return int(field.res_clip[ty_c, tx_c]) == 0xB

        crumble_ahead = (
            step_x != 0
            and dir_y < 0.35
            and by + 1 < fh
            and (
                _is_crumble_tile(bx, by + 1)
                or (0 <= bx + step_x < fw and _is_crumble_tile(bx + step_x, by + 1))
            )
        )

        # Top of a vertical chimney capped by a 1-tile horizontal morph tunnel
        # (compass points straight up so step_x may be 0; check both left and right exits).
        if (
            elev_tunnel_ty is None
            and caps.morph
            and not morphed
            and not near_elevator_pad
            and can_space_jump
            and not grounded
            and bool(upcoming_req & pathfind._REQ_MORPH)
            and by >= 2
            and (
                ov.elev_morph_phase > 0
                or (
                    int(state.movement_type) in (_SPIN_JUMP_MTYPE, _WALL_JUMP_MTYPE)
                    and int(state.vertical_direction) == 1
                )
            )
        ):
            cur_d_top = float(field.dist_grid[by, bx])
            for cand_ty in (by - 1, by, by - 2):
                if not (1 <= cand_ty < fh - 1) or _tile_solid(bx, cand_ty):
                    continue
                max_elev_sy = cand_ty * TILE_PX + (22 if _tile_solid(bx, cand_ty - 1) else 14)
                if sy > max_elev_sy:
                    continue
                for cd_x in (-1, 1):
                    nx_e = bx + cd_x
                    if (
                        0 <= nx_e < fw
                        and not _tile_solid(nx_e, cand_ty)
                        and bool(field.traversable[cand_ty, nx_e])
                        and _tile_solid(nx_e, cand_ty - 1)
                        and _tile_solid(nx_e, cand_ty + 1)
                        and float(field.dist_grid[cand_ty, nx_e]) < cur_d_top + 1.5
                    ):
                        elev_tunnel_ty = cand_ty
                        elev_tunnel_step_x = cd_x
                        elev_tunnel_needs_shot = (
                            int(field.res_clip[cand_ty, nx_e]) == 0xC
                            and bool(int(field.req_mask[cand_ty, nx_e]) & pathfind._REQ_SHOOT)
                        )
                        break
                if elev_tunnel_ty is not None:
                    break

        if (
            step_x != 0
            and not near_elevator_pad
            and int(state.super_missiles) > 0
            and field.res_bts is not None
            and field.res_bts.shape == (fh, fw)
        ):
            foot_by_sb = min(fh - 1, (sy + (12 if morphed else 24)) // TILE_PX)
            sb_rows = tuple(dict.fromkeys((max(0, foot_by_sb - 1), by, max(0, by - 1))))
            for ddx in (1, 2, 3, 4):
                xx = bx + step_x * ddx
                if not (0 <= xx < fw):
                    break
                found_row_solid = True
                for yy in sb_rows:
                    if (
                        int(field.res_clip[yy, xx]) == 0xC
                        and bool(field.traversable[yy, xx])
                        and (int(field.req_mask[yy, xx]) & pathfind._REQ_SUPER)
                        and int(field.res_bts[yy, xx]) in (0x0A, 0x0B)
                        and not any(_tile_solid(bx + step_x * k, yy) for k in range(1, ddx))
                    ):
                        # Require vertical alignment at the block's floor level (never fire
                        # from a lower ledge into a solid step face).
                        sb_cy = yy * TILE_PX + 8
                        at_sb_level = (
                            morphed
                            or (grounded and foot_by_sb == yy + 1)
                            or abs(sb_cy - (sy - 8)) <= 8
                        )
                        if at_sb_level:
                            super_block_blk = (xx, yy)
                            break
                    if not _tile_solid(xx, yy):
                        found_row_solid = False
                if super_block_blk is not None or found_row_solid:
                    break
            if super_block_blk is not None:
                low_tunnel_ahead = False
                elev_tunnel_ty = None

        if dir_y < -0.3:
            for ddy in (1, 2, 3, 4, 5):
                yy = by - ddy
                if yy < 0 or _tile_solid(bx, yy):
                    break
                if (
                    field.res_clip[yy, bx] == 0xC
                    and bool(field.traversable[yy, bx])
                    and (int(field.req_mask[yy, bx]) & pathfind._REQ_SHOOT)
                ):
                    # Over open air while Space-Jumping, wait until rising (vdir==1) before
                    # breaking spin jump to shoot overhead blocks so upward momentum carries
                    # Samus through the opening instead of plummeting down the shaft.
                    if (
                        caps.space_jump
                        and int(state.movement_type) == _SPIN_JUMP_MTYPE
                        and not floor_close_below
                        and int(state.vertical_direction) != 1
                    ):
                        break
                    shot_above = True
                    break

        if dir_y > 0.3:
            foot_by_s = min(fh - 1, (sy + (12 if morphed else 24)) // TILE_PX)
            for yy in range(foot_by_s, min(fh, foot_by_s + 2)):
                if _tile_solid(bx, yy):
                    break
                if field.res_clip[yy, bx] == 0xC and bool(field.traversable[yy, bx]):
                    req_b = int(field.req_mask[yy, bx])
                    if req_b & pathfind._REQ_SHOOT:
                        shot_below = True
                        shot_below_weapon = _WEAPON_BEAM
                        break
                    if (req_b & pathfind._REQ_SUPER) and int(state.super_missiles) > 0:
                        shot_below = True
                        shot_below_weapon = _WEAPON_SUPER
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
                            and (int(field.req_mask[yy, xx]) & pathfind._REQ_SHOOT)
                        ):
                            shot_aligned_ahead = True
                            break
                if shot_aligned_ahead:
                    break

        has_pb_ammo = caps.power_bombs and int(state.power_bombs) > 0
        direct_horiz_bp = (
            step_x != 0
            and any(
                0 <= bx + step_x * ddx < fw
                and 0 <= by + ddy < fh
                and int(field.res_clip[by + ddy, bx + step_x * ddx]) in (0xF, 0xC)
                and bool(int(field.req_mask[by + ddy, bx + step_x * ddx]) & (pathfind._REQ_BOMB | pathfind._REQ_PB))
                for ddx in (1, 2)
                for ddy in (0, -1)
            )
        )
        safe_floor_by: int | None = None
        if grounded:
            safe_floor_by = min(fh - 1, (sy + (12 if morphed else 24)) // TILE_PX)
        else:
            for fk in range(1, 14):
                fy = by + fk
                if fy >= fh:
                    break
                if _tile_floor(bx, fy):
                    if int(field.res_clip[fy, bx]) != 0xA:
                        safe_floor_by = fy
                    break
        cur_d_bp = float(field.dist_grid[by, bx])
        if (
            caps.morph
            and (caps.bombs or has_pb_ammo)
            and ((upcoming_req & (pathfind._REQ_BOMB | pathfind._REQ_PB)) or direct_horiz_bp)
        ):
            best_bdist = float("inf")
            cand_offsets: list[tuple[int, int]] = []
            # Trigger horizontal bomb clearing when Samus is at the block's floor level
            # (or already morphed), OR when flying toward a bomb/PB wall with a safe
            # non-spike floor below so she drops down to land and bomb/PB through it.
            at_floor = morphed or grounded or _tile_floor(bx, by + 1) or _tile_floor(bx, by + 2)
            aerial_bomb_wall = (
                not at_floor
                and step_x != 0
                and dir_y < 0.4
                and safe_floor_by is not None
            )
            if step_x != 0 and (at_floor or aerial_bomb_wall or (has_pb_ammo and safe_floor_by is not None)):
                for ddx in ((1, 2) if aerial_bomb_wall else (1, 2, 3)):
                    for ddy in ((0, -1, -2, -3, 1) if has_pb_ammo else ((0, 1) if aerial_bomb_wall else (0, -1, 1))):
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
                elevated_pb_wall = (
                    ddx != 0
                    and has_pb_ammo
                    and safe_floor_by is not None
                    and (safe_floor_by - yy) >= 2
                    and (safe_floor_by - yy) <= 8
                    and float(field.dist_grid[yy, xx]) < cur_d_bp
                )
                if ddx != 0 and not elevated_pb_wall and abs((yy * TILE_PX + 8) - sy) > (40 if morphed else 28):
                    continue
                foot_by = min(fh - 1, (sy + (12 if morphed else 24)) // TILE_PX)
                if ddx != 0 and not morphed and not aerial_bomb_wall and not elevated_pb_wall and not (grounded and _tile_floor(bx, foot_by)):
                    continue
                # Require horizontal proximity when standing so we walk up to the tunnel mouth first.
                if ddx != 0 and abs(ddx) > 2 and not morphed and not elevated_pb_wall:
                    continue
                d_b = math.hypot((xx * TILE_PX + 8) - sx, (yy * TILE_PX + 8) - sy)
                if d_b < best_bdist:
                    best_bdist = d_b
                    bomb_target_blk = (xx, yy)
                    bomb_target_needs_pb = elevated_pb_wall or (
                        bool(rm_b & pathfind._REQ_PB) and not bool(rm_b & pathfind._REQ_BOMB)
                    )
        # Power Bombs clear both 0xC/0x08..0x09 PB blocks and 0xF bomb ceilings up to ~8 tiles
        # overhead from a safe floor below, or via mid-air morph + PB when Space-Jumping right
        # beneath a high shaft ceiling with no nearby floor.
        if (
            bomb_target_blk is None
            and not shot_above
            and caps.morph
            and has_pb_ammo
            and dir_y < -0.2
            and not any(
                0 <= by - k < fh
                and int(field.res_clip[by - k, bx]) == 0xC
                and not (int(field.req_mask[by - k, bx]) & pathfind._REQ_PB)
                for k in range(1, 6)
            )
        ):
            for ddy in range(-1, -10, -1):
                yy = by + ddy
                if yy < 0:
                    continue
                floor_in_pb_range = safe_floor_by is not None and (safe_floor_by - yy) <= 8
                midair_in_pb_range = (
                    not floor_in_pb_range
                    and not grounded
                    and (by - yy) <= (8 if morphed else 4)
                    and abs(dir_x) <= 0.55
                )
                if not (floor_in_pb_range or midair_in_pb_range):
                    continue
                for ddx in (0, -1, 1, -2, 2):
                    xx = bx + ddx
                    if not (0 <= xx < fw):
                        continue
                    rm_o = int(field.req_mask[yy, xx])
                    if (
                        (rm_o & (pathfind._REQ_PB | pathfind._REQ_BOMB))
                        and int(field.res_clip[yy, xx]) in (0xC, 0xF)
                        and (
                            bool(rm_o & pathfind._REQ_PB)
                            or float(field.dist_grid[yy, xx]) < cur_d_bp
                        )
                    ):
                        bomb_target_blk = (xx, yy)
                        bomb_target_needs_pb = True
                        break
                if bomb_target_blk is not None:
                    break

    ov.bomb_active = bomb_target_blk is not None
    if ov.pb_wait_frames > 0:
        ov.pb_wait_frames -= 1

    if ov.leech_cooldown > 0:
        ov.leech_cooldown -= 1
    if (
        ov.leech_cooldown == 0
        and enemy_rel_px is not None
        and abs(enemy_rel_px[0]) <= 16.0
        and abs(enemy_rel_px[1]) <= 20.0
    ):
        cur_hp_l = int(state.health) + int(getattr(state, "reserve_health", 0))
        if ov.latched_frames == 0:
            ov.latch_start_hp = cur_hp_l
            ov.morphed_bomb_frames = 0
        ov.latched_frames += 1
        if morphed:
            ov.morphed_bomb_frames += 1
        # Only back off shake-off when 1+ full morphed bomb detonation cycle (>85f)
        # did not clear the enemy AND Samus is not losing HP (intangible ghost like 0xE9FF;
        # HP-draining Metroids/Beetoms must keep bombing until detached!).
        if ov.morphed_bomb_frames > 85 and cur_hp_l >= ov.latch_start_hp:
            ov.latched_frames = 0
            ov.morphed_bomb_frames = 0
            ov.leech_cooldown = 360
    else:
        ov.latched_frames = 0
        ov.morphed_bomb_frames = 0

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
                # Pulse Up/Down with neutral standing gaps so Super Metroid's rising-edge
                # elevator check fires cleanly instead of holding Samus stuck in Aim-Up (0x03).
                if step_idx % 12 < 3:
                    action[BTN[elev_btn]] = 1
                return action
            if grounded:
                # Brake cleanly to full rest on pad before pressing UP/DOWN (prevents crouching).
                action[:] = 0
                return action

    # 1b. Latched leech-enemy shake-off (Beetoms, Metroids): morph & lay a Bomb/PB to detach.
    if (
        ov.latched_frames >= 6
        and not near_elevator_pad
        and caps.morph
        and (caps.bombs or (caps.power_bombs and int(state.power_bombs) > 0))
    ):
        action[:] = 0
        ov.bomb_active = True
        if not morphed:
            if grounded:
                action[BTN["Down"]] = 1 if (step_idx % 4 < 2) else 0
            else:
                # Drop to floor cleanly (or mid-air morph) instead of Space-Jumping with a leech.
                action[BTN["Down"]] = 1 if (step_idx % 4 < 2) else 0
        else:
            # Once the first bomb approaches detonation (~40f), steer horizontally toward
            # the goal (or away from the leech) so Samus rolls clear the instant the blast
            # pops the Metroid/Beetom off instead of sitting motionless and re-latching.
            if ov.morphed_bomb_frames >= 40:
                leech_steer = (
                    (1 if dir_x > 0.0 else -1)
                    if abs(dir_x) > 0.15
                    else (
                        (1 if dx_t > 0 else -1)
                        if abs(dx_t) > 8
                        else (-1 if (enemy_rel_px is not None and enemy_rel_px[0] >= 0.0) else 1)
                    )
                )
                action[BTN["Right"]] = 1 if leech_steer > 0 else 0
                action[BTN["Left"]] = 1 if leech_steer < 0 else 0
            if caps.bombs:
                if int(state.selected_item) != _WEAPON_BEAM:
                    _apply_weapon_select_step(action, int(state.selected_item), _WEAPON_BEAM, ov)
                elif step_idx % 8 < 2:
                    action[BTN["X"]] = 1
            elif ov.pb_wait_frames <= 0:
                switching_lb = _apply_weapon_select_step(
                    action, int(state.selected_item), _WEAPON_POWER_BOMB, ov
                )
                if not switching_lb:
                    action[BTN["X"]] = 1
                    ov.pb_wait_frames = 95
        return action

    # 2. Space Jump overlay when climbing upward or flying horizontally across pits/moats
    if ov.frozen_shoot_cooldown > 0:
        ov.frozen_shoot_cooldown -= 1
    frozen_blocking_ahead = (
        ov.frozen_shoot_cooldown == 0
        and frozen_enemy_rel_px is not None
        and not morphed
        and not near_elevator_pad
        and abs(dir_y) < 0.45
        and abs(frozen_enemy_rel_px[0]) <= 40.0
        and abs(frozen_enemy_rel_px[1]) <= 28.0
        and (frozen_enemy_rel_px[0] * dir_x > 0.0)
    )
    if frozen_blocking_ahead:
        ov.frozen_shoot_frames += 1
        if ov.frozen_shoot_frames > 36:
            # Beam-invincible frozen enemy (e.g. Ripper): stop shooting and fly around it.
            ov.frozen_shoot_frames = 0
            ov.frozen_shoot_cooldown = 180
            frozen_blocking_ahead = False
    else:
        ov.frozen_shoot_frames = 0
    screw_enemy_near = (
        can_space_jump
        and caps.screw_attack
        and not morphed
        and not near_elevator_pad
        and not frozen_blocking_ahead
        and enemy_rel_px is not None
        and abs(enemy_rel_px[0]) <= 112.0
        and -64.0 <= enemy_rel_px[1] <= 120.0
    )
    want_sj_climb = (
        (dir_y < -0.12)
        or in_quicksand
        or screw_block_ahead
        or screw_enemy_near
        or (near_suitless_water and not ceil_blocked and not overhang_ahead)
        or (has_field and not morphed and grounded and crumble_ahead and not ceil_blocked)
        or (
            sy > target_px[1] + 20
            and dist_px > 64.0
            and dir_y < 0.10
            and not overhang_ahead
            and (not has_field or ((wall_ahead or pit_ahead) and not ceil_blocked))
        )
    )
    want_sj_glide = (
        int(state.movement_type) in (_SPIN_JUMP_MTYPE, _WALL_JUMP_MTYPE)
        and (dist_px > 48.0 or (has_field and not floor_close_below))
        and (
            (
                dir_y < 0.15
                and (
                    (sy >= target_px[1] - 32 and (not has_field or not floor_close_below or pit_ahead or wall_ahead))
                    or (has_field and (wall_ahead or pit_ahead or not floor_close_below) and not ceil_blocked)
                )
            )
            # Never lose the NTSC Space Jump window (vy >= 4) over open air/pits — even
            # while descending from above target height (controlled descent catches at vy=2..3),
            # EXCEPT when dropping nearly straight down with Gravity/dry room (never over suitless water).
            or (
                has_field
                and not floor_close_below
                and not (
                    dir_y >= 0.75
                    and abs(dir_x) <= 0.25
                    and (caps.gravity or water_y is None)
                    and not near_suitless_water
                    and not overhang_ahead
                )
            )
            or overhang_ahead
            or screw_block_ahead
            or screw_enemy_near
            or near_suitless_water
        )
    )
    enemy_ahead_hop = (
        enemy_rel_px is not None
        and has_field
        and not ceil_blocked
        and dir_y < 0.30
        and abs(enemy_rel_px[0]) <= 68.0
        and -28.0 <= enemy_rel_px[1] <= 104.0
        and (enemy_rel_px[0] * dir_x > -24.0)
        and dist_px > 48.0
    )
    if (
        can_space_jump
        and not morphed
        and not near_elevator_pad
        and not low_tunnel_ahead
        and elev_tunnel_ty is None
        and bomb_target_blk is None
        and super_block_blk is None
        and not shot_above
        and not shot_below
        and not floor_door_below
        and not frozen_blocking_ahead
        and (want_sj_climb or want_sj_glide or enemy_ahead_hop or ov.unpin_ticks > 0)
    ):
        aerial_door_close = (
            goal_kind == "door"
            and has_field
            and not floor_close_below
            and dist_px <= 64.0
            and sy >= target_px[1] - 28
        )
        climbing_up = (
            (dir_y < -0.12 and not overhang_ahead)
            or aerial_door_close
            or (enemy_ahead_hop and not overhang_ahead and not enemy_above)
            or (near_suitless_water and not ceil_blocked and not overhang_ahead and not enemy_above)
            or (has_field and wall_ahead and not overhang_ahead and dir_y < 0.10 and not ceil_blocked)
            or (
                sy > target_px[1] + 24
                and dir_y < 0.25
                and not ceil_blocked
                and not overhang_ahead
                and (not has_field or not floor_close_below)
            )
        )
        if climbing_up:
            want_a = space_jump_want_a(state, ov.prev_a_held, fall_speed=1, cut_vy=1)
        elif screw_block_ahead and not ceil_blocked:
            # Stay buoyed at mid/upper wall height so Screw Attack clears the full height
            # of stacked 2x2 F07/C0E walls without landing crouched under intact upper blocks.
            want_a = space_jump_want_a(
                state,
                ov.prev_a_held,
                fall_speed=1,
                cut_vy=1 if screw_block_above_ahead else 2,
            )
        elif overhang_ahead or dir_y >= 0.25 or (ceil_blocked and dir_y >= -0.05):
            # Controlled Space-Jump descent: 1-frame A tap (cut_vy=6 cuts ascent immediately)
            # at vy>=3 (fast drop) or vy>=2 (gentle drop) so Samus ducks under overhangs/pillars
            # without ever hitting unrecoverable NTSC vy>=4 free-fall.
            desc_fall = 3 if (overhang_ahead or dir_y >= 0.45) else 2
            want_a = space_jump_want_a(state, ov.prev_a_held, fall_speed=desc_fall, cut_vy=6)
        else:
            want_a = space_jump_want_a(state, ov.prev_a_held, fall_speed=2, cut_vy=3)

        if (
            ov.unpin_ticks > 0
            and grounded
            and int(state.movement_type) not in (_SPIN_JUMP_MTYPE, _WALL_JUMP_MTYPE)
        ):
            if crouched or int(state.pose) in (0x35, 0x36):
                action[:] = 0
                action[BTN["Up"]] = 1 if (step_idx % 4 < 2) else 0
            else:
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
            ov.pit_jump_active = False
            action[BTN["A"]] = 1 if (int(state.movement_type) == _WALL_JUMP_MTYPE or want_a) else 0
            # Never hold Up/Down/L/R in spin jump (aiming/morphing can break spin!)
            action[BTN["Up"]] = 0
            action[BTN["Down"]] = 0
            action[BTN["L"]] = 0
            action[BTN["R"]] = 0
            # Keep spin jump intact (firing X breaks spin jump!) unless aligned on a
            # mid-room shot block or right at a shootable door at matching height.
            # Over open air (flush-wall door), shoot ONLY on a fresh Space Jump upswing
            # (vd==1, vy>=2) so the upward arc keeps Samus aligned with the doorway
            # throughout the 18-frame door-opening animation instead of plummeting past the sill.
            in_aerial_goal_zone = (
                goal_kind in ("door", "item")
                and has_field
                and not floor_close_below
                and dist_px <= 64.0
            )
            air_safe_shot = (
                not has_field
                or floor_close_below
                or (int(state.vertical_direction) == 1 and int(state.velocity_y) >= 3)
                or (not in_aerial_goal_zone and (int(state.vertical_direction) == 1 or int(state.velocity_y) <= 1))
            )
            if screw_block_ahead:
                action[BTN["X"]] = 0
            elif shot_aligned_ahead and air_safe_shot:
                action[BTN["X"]] = 1 if (step_idx % 4 < 2) else 0
                if action[BTN["X"]] and has_field and not floor_close_below and int(state.vertical_direction) == 1:
                    action[BTN["A"]] = 1
            elif not (dist_px <= 64.0 and -16 <= (sy - target_px[1]) <= 28 and air_safe_shot):
                action[BTN["X"]] = 0
            elif has_field and not floor_close_below and int(state.vertical_direction) == 1:
                action[BTN["A"]] = 1
            x_dead = 0.015 if dir_y < -0.7 else 0.05
            hold_climb_screw = (
                screw_block_above_ahead
                and not ceil_blocked
                and not caps.bombs
                and not caps.power_bombs
                and has_field
                and not floor_close_below
            )
            sj_enemy_dodge = 0
            if (
                has_field
                and not caps.screw_attack
                and enemy_rel_px is not None
                and abs(enemy_rel_px[0]) <= 36.0
                and -64.0 <= enemy_rel_px[1] <= 16.0
                and dir_y <= -0.50
            ):
                eb_y = max(0, min(fh - 1, int(sy + enemy_rel_px[1]) // TILE_PX))
                y_lo, y_hi = min(eb_y, by), max(eb_y, by)
                if not any(_tile_solid(bx, yy) for yy in range(y_lo, y_hi)):
                    d_sj = -1 if enemy_rel_px[0] >= 0 else 1

                    def _side_clearance(dd: int) -> int:
                        clr = 0
                        for k in (1, 2):
                            tx_c = bx + dd * k
                            if (
                                0 <= tx_c < fw
                                and not _tile_solid(tx_c, by)
                                and not _tile_solid(tx_c, max(0, by - 1))
                            ):
                                clr += 1
                            else:
                                break
                        return clr

                    c_pref = _side_clearance(d_sj)
                    c_alt = _side_clearance(-d_sj)
                    if c_pref > 0 and (c_pref >= c_alt or abs(enemy_rel_px[0]) <= 16.0):
                        sj_enemy_dodge = d_sj
                    elif c_alt > 0:
                        sj_enemy_dodge = -d_sj
            if hold_climb_screw:
                action[BTN["Left"]] = 0
                action[BTN["Right"]] = 0
                action[BTN["B"]] = 0
            elif sj_enemy_dodge != 0:
                action[BTN["Right"]] = 1 if sj_enemy_dodge > 0 else 0
                action[BTN["Left"]] = 1 if sj_enemy_dodge < 0 else 0
                action[BTN["B"]] = 1
            elif dir_x > x_dead:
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
        elif (grounded or in_quicksand) and (want_sj_climb or enemy_ahead_hop):
            if crouched or int(state.pose) in (0x35, 0x36):
                # If trapped crouched under a 2-tile ceiling (where UP/A cannot stand),
                # pulse DOWN to morph out instead of stalling forever!
                action[:] = 0
                if has_field and ceil_2tile_blocked and caps.morph:
                    action[BTN["Down"]] = 1 if (step_idx % 4 < 2) else 0
                else:
                    # Pulse UP on rising edge so Samus stands even if UP was held on landing.
                    action[BTN["Up"]] = 0 if ov.prev_up_held else 1
            elif in_narrow_pit or in_quicksand:
                # 1-tile pit or quicksand (3/81) cannot enter _RUNNING; tap A to launch and
                # hold A while rising (vd==1) so the jump reaches full height instead of cutting short.
                ov.unpin_ticks = 0
                ov.pit_jump_active = True
                action[BTN["Up"]] = 0
                action[BTN["Down"]] = 0
                action[BTN["A"]] = (
                    1 if (int(state.vertical_direction) == 1 or not ov.prev_a_held) else 0
                )
                if in_quicksand:
                    if dir_x > 0.1:
                        action[BTN["Right"]] = 1
                        action[BTN["Left"]] = 0
                        action[BTN["B"]] = 1
                    elif dir_x < -0.1:
                        action[BTN["Left"]] = 1
                        action[BTN["Right"]] = 0
                        action[BTN["B"]] = 1
            elif int(state.movement_type) == _WALL_PINNED_MTYPE or ov.gnd_still_frames >= 6:
                ov.pit_jump_active = False
                ov.unpin_dir = "Left" if int(state.facing) == ram.FACING_RIGHT else "Right"
                away_s = -1 if ov.unpin_dir == "Left" else 1
                cliff_behind = has_field and (
                    not _tile_floor(bx + away_s, by + 1) and not _tile_floor(bx + away_s, by + 2)
                )
                ov.unpin_ticks = 4 if cliff_behind else 14
                ov.gnd_still_frames = 0
                action[:] = 0
                action[BTN[ov.unpin_dir]] = 1
                if cliff_behind:
                    action[BTN["B"]] = 1
            else:
                ov.pit_jump_active = False
                action[BTN["Up"]] = 0
                action[BTN["Down"]] = 0
                action[BTN["L"]] = 0
                action[BTN["R"]] = 0
                if screw_block_ahead or not shot_aligned_ahead:
                    action[BTN["X"]] = 0
                if abs(dir_x) <= 0.20 and has_field:
                    wall_r = _tile_solid(min(fw - 1, bx + 1), by) or _tile_solid(min(fw - 1, bx + 1), max(0, by - 1))
                    wall_l = _tile_solid(max(0, bx - 1), by) or _tile_solid(max(0, bx - 1), max(0, by - 1))
                    if wall_r and not wall_l:
                        steer_r = False
                    elif wall_l and not wall_r:
                        steer_r = True
                    else:
                        steer_r = int(state.facing) == ram.FACING_RIGHT
                else:
                    steer_r = (dir_x > 0.20) or (
                        abs(dir_x) <= 0.20 and int(state.facing) == ram.FACING_RIGHT
                    )
                # During vertical climbs (|dir_x| <= 0.20), prefer running away from an
                # immediate drop-off when solid floor exists behind Samus.
                if has_field and abs(dir_x) <= 0.20:
                    s_dir = 1 if steer_r else -1
                    cliff_ahead_s = not _tile_floor(bx + s_dir, by + 2)
                    cliff_behind_s = not _tile_floor(bx - s_dir, by + 2)
                    if cliff_ahead_s and not cliff_behind_s:
                        steer_r = not steer_r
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
            # unless escaping a narrow pit where a full plain jump is required to clear the lip.
            if int(state.vertical_direction) == 1:
                if in_narrow_pit or ov.pit_jump_active:
                    action[BTN["A"]] = 1
                elif dist_px > 48.0:
                    action[BTN["A"]] = 0
            else:
                ov.pit_jump_active = False
            x_dead = 0.015 if dir_y < -0.7 else 0.05
            # When knocked out of Space Jump in a vertical shaft (dir_x ~ 0), steer onto the
            # nearest safe ledge below instead of plummeting straight down the entire shaft.
            ledge_recover_dir = 0
            if (
                has_field
                and abs(dir_x) <= 0.15
                and not in_narrow_pit
                and not ov.pit_jump_active
                and int(state.vertical_direction) == 2
            ):
                for ddy_l in range(1, 7):
                    ty_l = by + ddy_l
                    if ty_l >= fh - 1:
                        break
                    for ddx_l in (0, -1, 1, -2, 2, -3, 3, -4, 4):
                        tx_l = bx + ddx_l
                        if (
                            0 <= tx_l < fw
                            and not _tile_solid(tx_l, ty_l)
                            and int(field.res_clip[ty_l, tx_l]) != 0xA
                            and _tile_floor(tx_l, ty_l + 1)
                            and int(field.res_clip[ty_l + 1, tx_l]) != 0xA
                        ):
                            ledge_recover_dir = 0 if ddx_l == 0 else (1 if ddx_l > 0 else -1)
                            break
                    if ledge_recover_dir != 0 or (
                        0 <= ty_l < fh - 1
                        and not _tile_solid(bx, ty_l)
                        and _tile_floor(bx, ty_l + 1)
                    ):
                        break
            if ledge_recover_dir != 0:
                action[BTN["Right"]] = 1 if ledge_recover_dir > 0 else 0
                action[BTN["Left"]] = 1 if ledge_recover_dir < 0 else 0
                action[BTN["B"]] = 1
            elif dir_x > x_dead:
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
            ov.pit_jump_active = False
    else:
        ov.unpin_ticks = 0
        ov.pit_jump_active = False
        if (
            can_space_jump
            and not morphed
            and not near_elevator_pad
            and not grounded
            and dir_y >= 0.75
            and abs(dir_x) <= 0.25
            and (caps.gravity or water_y is None)
            and not near_suitless_water
            and not overhang_ahead
            and not want_sj_climb
        ):
            # Explicitly drop straight down instead of letting raw policy spam Space Jump mid-air.
            action[BTN["A"]] = 0
            ov.prev_a_held = False

    # 2a. Overhead 0xC ceiling shot-block clearing (works both with and without Space Jump).
    # Release Left/Right while firing so Up aims STRAIGHT UP instead of 45-degree diagonal!
    if (
        shot_above
        and not morphed
        and not near_elevator_pad
        and bomb_target_blk is None
        and super_block_blk is None
    ):
        action[BTN["Down"]] = 0
        action[BTN["L"]] = 0
        action[BTN["R"]] = 0
        action[BTN["B"]] = 0
        switching_sa = _apply_weapon_select_step(
            action, int(state.selected_item), _WEAPON_BEAM, ov
        )
        if not switching_sa:
            if crouched:
                action[BTN["Left"]] = 0
                action[BTN["Right"]] = 0
                action[BTN["A"]] = 0
                action[BTN["X"]] = 0
                action[BTN["Up"]] = 0 if ov.prev_up_held else 1
            else:
                col_cx = bx * TILE_PX + 8
                dx_col = col_cx - sx
                if grounded and abs(dx_col) > 5:
                    action[BTN["Right"]] = 1 if dx_col > 0 else 0
                    action[BTN["Left"]] = 1 if dx_col < 0 else 0
                    action[BTN["Up"]] = 0
                    action[BTN["A"]] = 0
                    action[BTN["X"]] = 0
                else:
                    action[BTN["Up"]] = 1
                    action[BTN["X"]] = 1 if (step_idx % 4 < 2) else 0
                    if grounded:
                        action[BTN["Left"]] = 0
                        action[BTN["Right"]] = 0
                        action[BTN["A"]] = 0
                    else:
                        if dir_x > 0.02:
                            action[BTN["Right"]] = 1
                            action[BTN["Left"]] = 0
                        elif dir_x < -0.02:
                            action[BTN["Left"]] = 1
                            action[BTN["Right"]] = 0
                        else:
                            action[BTN["Left"]] = 0
                            action[BTN["Right"]] = 0
                        if int(state.vertical_direction) == 1:
                            action[BTN["A"]] = 1
                        else:
                            action[BTN["A"]] = 0

    # 2a2. Frozen enemy blocking path: frozen enemies (enemy+$26 > 0) act as solid walls
    # immune to Screw Attack, so shatter/kill them with Beam shots instead of bouncing off.
    if (
        frozen_blocking_ahead
        and frozen_enemy_rel_px is not None
        and not morphed
        and not near_elevator_pad
        and bomb_target_blk is None
        and super_block_blk is None
        and not shot_above
    ):
        fx_rel, fy_rel = frozen_enemy_rel_px
        switching_fz = _apply_weapon_select_step(
            action, int(state.selected_item), _WEAPON_BEAM, ov
        )
        if not switching_fz:
            action[BTN["Up"]] = 0
            action[BTN["Down"]] = 0
            action[BTN["L"]] = 0
            action[BTN["R"]] = 0
            want_r_fz = fx_rel >= 0.0
            facing_fz = (want_r_fz and int(state.facing) == ram.FACING_RIGHT) or (
                (not want_r_fz) and int(state.facing) == ram.FACING_LEFT
            )
            if int(state.movement_type) in (_SPIN_JUMP_MTYPE, _WALL_JUMP_MTYPE):
                # Break spin jump to fire at the frozen blocker.
                action[BTN["A"]] = 0
                action[BTN["X"]] = 1
            elif crouched:
                action[BTN["Up"]] = 0 if ov.prev_up_held else 1
                action[BTN["X"]] = 0
            else:
                action[BTN["A"]] = 0
                if not facing_fz:
                    action[BTN["Right"]] = 1 if want_r_fz else 0
                    action[BTN["Left"]] = 0 if want_r_fz else 1
                    action[BTN["X"]] = 0
                else:
                    action[BTN["Left"]] = 0
                    action[BTN["Right"]] = 0
                    action[BTN["X"]] = 1 if (step_idx % 4 < 2) else 0

    # 2b. Descending enemy-dodge: steer laterally away from enemies directly below
    # while falling (covers both spin jump mtype=3 and normal fall mtype=6; skip when
    # Screw Attack spin-jumping since Screw Attack shreds enemies hitlessly).
    if (
        has_field
        and not morphed
        and not grounded
        and int(state.vertical_direction) == 2
        and not near_elevator_pad
        and bomb_target_blk is None
        and not shot_above
        and not frozen_blocking_ahead
        and not (caps.screw_attack and int(state.movement_type) == _SPIN_JUMP_MTYPE)
        and (
            dir_y >= 0.35
            or int(state.movement_type) != _SPIN_JUMP_MTYPE
        )
        and enemy_rel_px is not None
        and abs(enemy_rel_px[0]) <= (48.0 if dir_y >= 0.35 else 28.0)
        and 0.0 <= enemy_rel_px[1] <= 160.0
    ):
        eb_dn = max(0, min(fh - 1, int(sy + enemy_rel_px[1]) // TILE_PX))
        if not any(_tile_floor(bx, yy) for yy in range(by + 1, min(fh, eb_dn + 1))):
            dodge = -1 if enemy_rel_px[0] >= 0 else 1
            dodge_clear = (
                not _tile_solid(bx + dodge, by)
                and not _tile_solid(bx + dodge, min(fh - 1, by + 1))
            )
            alt_clear = (
                not _tile_solid(bx - dodge, by)
                and not _tile_solid(bx - dodge, min(fh - 1, by + 1))
            )
            chosen_dodge = dodge if dodge_clear else (-dodge if alt_clear else 0)
            if chosen_dodge != 0:
                action[BTN["Right"]] = 1 if chosen_dodge > 0 else 0
                action[BTN["Left"]] = 1 if chosen_dodge < 0 else 0
                action[BTN["B"]] = 1

    # 2c. Grounded downward drop-ledge alignment: when compass points sharply down
    # (dir_y >= 0.75) and Samus is grounded near an open drop column, suppress spurious
    # raw-policy jumps and steer cleanly off the ledge lip into the open drop column.
    if (
        has_field
        and grounded
        and not morphed
        and not near_elevator_pad
        and not wall_ahead
        and not shot_above
        and not shot_below
        and not floor_door_below
        and bomb_target_blk is None
        and super_block_blk is None
        and dir_y >= 0.75
        and not want_sj_climb
    ):
        action[BTN["A"]] = 0
        foot_by_d = min(fh - 1, (sy + 24) // TILE_PX)
        left_ft = max(0, min(fw - 1, (sx - 8) // TILE_PX))
        right_ft = max(0, min(fw - 1, (sx + 8) // TILE_PX))
        cur_d_drop = float(field.dist_grid[by, bx])
        best_drop_tx: int | None = None
        best_drop_d = cur_d_drop
        for dtx in (bx, bx - 1, bx + 1):
            if (
                0 <= dtx < fw
                and not _tile_solid(dtx, by)
                and not _tile_solid(dtx, foot_by_d)
                and bool(field.traversable[foot_by_d, dtx])
                and float(field.dist_grid[foot_by_d, dtx]) < best_drop_d
            ):
                best_drop_d = float(field.dist_grid[foot_by_d, dtx])
                best_drop_tx = dtx
        if best_drop_tx is not None and (
            _tile_solid(left_ft, foot_by_d) or _tile_solid(right_ft, foot_by_d)
        ):
            drop_cx = best_drop_tx * TILE_PX + 8
            if sx < drop_cx - 2:
                action[BTN["Right"]] = 1
                action[BTN["Left"]] = 0
            elif sx > drop_cx + 2:
                action[BTN["Left"]] = 1
                action[BTN["Right"]] = 0

    # 3. Ammo door weapon selection / Blue door beam cancel / Yellow Power Bomb door / Floor hatch
    if goal_kind == "door":
        norm_lock = (lock_color or "").strip().lower() or None
        if floor_door_below and floor_door_weapon is not None and not morphed and bomb_target_blk is None:
            action[BTN["Up"]] = 0
            action[BTN["L"]] = 0
            action[BTN["R"]] = 0
            action[BTN["B"]] = 0
            switching_fd = _apply_weapon_select_step(
                action, int(state.selected_item), floor_door_weapon, ov
            )
            if not switching_fd:
                if abs(dx_t) > 14:
                    action[BTN["A"]] = 0
                    action[BTN["Down"]] = 0
                    action[BTN["X"]] = 0
                    action[BTN["Right"]] = 1 if dx_t > 0 else 0
                    action[BTN["Left"]] = 1 if dx_t < 0 else 0
                elif crouched:
                    action[BTN["Left"]] = 0
                    action[BTN["Right"]] = 0
                    action[BTN["Down"]] = 0
                    action[BTN["A"]] = 0
                    action[BTN["X"]] = 0
                    action[BTN["Up"]] = 0 if ov.prev_up_held else 1
                elif grounded:
                    action[BTN["Left"]] = 0
                    action[BTN["Right"]] = 0
                    action[BTN["Down"]] = 0
                    action[BTN["X"]] = 0
                    action[BTN["A"]] = 1 if not ov.prev_a_held else 0
                else:
                    action[BTN["Left"]] = 0
                    action[BTN["Right"]] = 0
                    action[BTN["A"]] = 0
                    in_spin_fd = int(state.movement_type) in (_SPIN_JUMP_MTYPE, _WALL_JUMP_MTYPE)
                    aiming_down_ready = int(state.pose) in (0x00, 0x17, 0x18)
                    if in_spin_fd:
                        # Drop onto the floor hatch before firing scarce vertical door ammo.
                        action[BTN["Down"]] = 0
                        action[BTN["X"]] = 0
                    else:
                        action[BTN["Down"]] = 1
                        if floor_door_weapon == _WEAPON_SUPER:
                            action[BTN["X"]] = (
                                1
                                if (aiming_down_ready and ov.super_door_cooldown == 0 and step_idx % 6 < 2)
                                else 0
                            )
                        elif floor_door_weapon == _WEAPON_MISSILE:
                            action[BTN["X"]] = 1 if (aiming_down_ready and step_idx % 8 == 0) else 0
                        else:
                            action[BTN["X"]] = 1 if (aiming_down_ready and step_idx % 6 < 2) else 0
        elif norm_lock in _AMMO_LOCK_COLORS and dist_px <= 96.0 and not shot_above and not shot_below:
            door_cap_present = True
            if has_field:
                assert field is not None
                tbx_c = max(0, min(field.width - 1, target_px[0] // TILE_PX))
                tby_c = max(0, min(field.height - 1, target_px[1] // TILE_PX))
                door_cap_present = any(
                    0 <= tbx_c + ddx < field.width
                    and 0 <= tby_c + ddy < field.height
                    and int(field.res_clip[tby_c + ddy, tbx_c + ddx]) == 0xC
                    for ddy in (-2, -1, 0, 1, 2)
                    for ddx in (-2, -1, 0, 1, 2)
                )
            want_w = _desired_door_weapon(norm_lock, state) if door_cap_present else _WEAPON_BEAM
            if not door_cap_present:
                if int(state.selected_item) != _WEAPON_BEAM and bomb_target_blk is None:
                    _apply_weapon_select_step(
                        action, int(state.selected_item), _WEAPON_BEAM, ov
                    )
            elif norm_lock == "yellow" and want_w == _WEAPON_POWER_BOMB:
                if int(state.power_bombs) < ov.initial_pbs:
                    ov.pb_laid = True
                if not ov.pb_laid and dist_px <= 72.0:
                    # Wait to land before stopping and morphing so we don't fall off a ledge.
                    if not morphed and not grounded:
                        action[BTN["Down"]] = 0
                        action[BTN["X"]] = 0
                    else:
                        # Stop moving, select PB, morph, lay PB!
                        action[BTN["Left"]] = 0
                        action[BTN["Right"]] = 0
                        action[BTN["Up"]] = 0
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
                # Never let the base policy fire scarce door ammo (Missiles/Supers) while
                # approaching, airborne, misaligned, or clearing a non-door shot block.
                action[BTN["X"]] = 0
                switching = _apply_weapon_select_step(
                    action, int(state.selected_item), want_w, ov
                )
                if not switching and not morphed and dist_px <= 80.0:
                    facing_door = (dx_t > 0 and int(state.facing) == ram.FACING_RIGHT) or (
                        dx_t < 0 and int(state.facing) == ram.FACING_LEFT
                    )
                    tight_ammo = (
                        norm_lock == "red"
                        and (
                            (int(state.super_missiles) == 0 and int(state.missiles) <= 6)
                            or (0 < int(state.super_missiles) <= 2)
                        )
                    ) or (norm_lock == "green" and 0 < int(state.super_missiles) <= 2)
                    in_spin = int(state.movement_type) in (_SPIN_JUMP_MTYPE, _WALL_JUMP_MTYPE)
                    if want_w == _WEAPON_SUPER:
                        # One Super opens any red or green door cap; wait out flight + opening
                        # animation via super_door_cooldown so we never spend 2 Supers on 1 door.
                        if (
                            ov.super_door_cooldown == 0
                            and not in_spin
                            and facing_door
                            and abs(dy_t) <= 20
                            and abs(dx_t) <= 72
                            and (grounded or not tight_ammo)
                            and step_idx % 4 == 0
                        ):
                            action[BTN["X"]] = 1
                    elif tight_ammo:
                        if grounded and not in_spin and facing_door and abs(dy_t) <= 20 and abs(dx_t) <= 64 and step_idx % 12 == 0:
                            action[BTN["X"]] = 1
                    elif not in_spin and facing_door and abs(dy_t) <= 28 and step_idx % 6 == 0:
                        action[BTN["X"]] = 1
        elif norm_lock in _AMMO_LOCK_COLORS and int(state.selected_item) != _WEAPON_BEAM and bomb_target_blk is None and super_block_blk is None and not shot_above:
            # While still far from a locked door, cancel special weapons back to Beam so the
            # base policy never wastes scarce Missiles/Supers on mid-room enemies or blocks.
            _apply_weapon_select_step(
                action, int(state.selected_item), _WEAPON_BEAM, ov
            )
        elif (not shot_above) and (norm_lock is None or norm_lock in _BEAM_LOCK_COLORS or (shot_below and shot_below_weapon == _WEAPON_BEAM)):
            if int(state.selected_item) != _WEAPON_BEAM and bomb_target_blk is None and super_block_blk is None:
                _apply_weapon_select_step(
                    action, int(state.selected_item), _WEAPON_BEAM, ov
                )
            elif (
                dist_px <= 128.0
                and not morphed
                and int(state.movement_type) not in (_SPIN_JUMP_MTYPE, _WALL_JUMP_MTYPE)
                and dist_px <= 64.0
                and abs(dy_t) <= 28
                and abs(dx_t) >= abs(dy_t)
                and not (
                    has_field
                    and not floor_close_below
                    and not grounded
                    and int(state.vertical_direction) == 2
                    and sy > target_px[1] + 4
                )
            ):
                # Never aim straight down/up when shooting a horizontal blue door in mid-air,
                # and press cleanly toward the open doorway so Samus doesn't fall past the lip.
                # If crouched on the ground, pulse UP first to stand before walking through.
                action[BTN["Down"]] = 0
                action[BTN["L"]] = 0
                action[BTN["R"]] = 0
                if crouched:
                    action[BTN["Up"]] = 1 if (step_idx % 4 < 2) else 0
                    action[BTN["Left"]] = 0
                    action[BTN["Right"]] = 0
                else:
                    action[BTN["Up"]] = 0
                    if has_field and not floor_close_below and not grounded and int(state.vertical_direction) == 1:
                        action[BTN["A"]] = 1
                    if dx_t > 4:
                        action[BTN["Right"]] = 1
                        action[BTN["Left"]] = 0
                    elif dx_t < -4:
                        action[BTN["Left"]] = 1
                        action[BTN["Right"]] = 0
                if step_idx % 4 < 2:
                    action[BTN["X"]] = 1
    elif bomb_target_blk is None and super_block_blk is None and not (shot_below and shot_below_weapon != _WEAPON_BEAM) and int(state.selected_item) != _WEAPON_BEAM:
        _apply_weapon_select_step(
            action, int(state.selected_item), _WEAPON_BEAM, ov
        )

    # 3b. Direct item pickup commit: when within 3 tiles of a visible item (not blocked by a wall
    # or Chozo orb) and not morphed, steer straight onto the pickup instead of shying away from
    # nearby enemies beneath/beside the pedestal.
    if (
        goal_kind == "item"
        and has_field
        and not morphed
        and not near_elevator_pad
        and bomb_target_blk is None
        and super_block_blk is None
        and dist_px <= 48.0
        and abs(dy_t) <= 32
        and abs(dx_t) >= 4
    ):
        item_step = 1 if dx_t > 0 else -1
        if not _tile_solid(bx + item_step, by):
            action[BTN["Right"]] = 1 if item_step > 0 else 0
            action[BTN["Left"]] = 1 if item_step < 0 else 0
            action[BTN["Up"]] = 0
            action[BTN["Down"]] = 0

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
            midair_pb_now = (
                want_pb
                and not grounded
                and (safe_floor_by is None or (safe_floor_by - bby) > 8)
                and abs(by - bby) <= 4
                and abs(dx_b) <= 48
            )
            if midair_pb_now:
                _apply_weapon_select_step(
                    action, int(state.selected_item), _WEAPON_POWER_BOMB, ov
                )
                action[BTN["Left"]] = 0
                action[BTN["Right"]] = 0
                ov.bomb_morph_phase += 1
                action[BTN["Down"]] = 1 if (ov.bomb_morph_phase % 4 < 2) else 0
            elif not grounded:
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
            b_step = 1 if dx_b > 0 else (-1 if dx_b < 0 else 0)
            shot_in_way = (
                has_field
                and caps.bombs
                and b_step != 0
                and 0 <= bx + b_step < fw
                and int(field.res_clip[by, bx + b_step]) in (0xC, 0xB)
                and bool(field.traversable[by, bx + b_step])
                and bool(int(field.req_mask[by, bx + b_step]) & pathfind._REQ_SHOOT)
            )
            bomb_reach_px = 48 if want_pb else 28
            if not switching and (abs(dx_b) <= bomb_reach_px or shot_in_way):
                if want_pb and not shot_in_way:
                    if int(state.power_bombs) < ov.initial_pbs:
                        ov.initial_pbs = int(state.power_bombs)
                        ov.pb_wait_frames = 140
                    if ov.pb_wait_frames == 0 and int(state.power_bombs) > 0:
                        action[BTN["X"]] = 1 if (step_idx % 4 < 2) else 0
                    else:
                        action[BTN["X"]] = 0
                elif shot_in_way and int(state.selected_item) != _WEAPON_BEAM:
                    _apply_weapon_select_step(
                        action, int(state.selected_item), _WEAPON_BEAM, ov
                    )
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
    elif morphed and has_field:
        # Keep morphed inside 1-tile-wide vertical morph shafts or 2-tile-tall tunnels,
        # climb upward 1-tile chimneys via exact NTSC p=26 IBJ, and bomb traversable
        # 0xC shot / hidden-item blocks ahead or directly below.
        in_morph_shaft = _tile_solid(bx - 1, by) and _tile_solid(bx + 1, by)
        chimney_above = False
        for ck in (1, 2, 3, 4):
            cy_c = by - ck
            if cy_c < 0 or _tile_solid(bx, cy_c):
                break
            if _tile_solid(bx - 1, cy_c) and _tile_solid(bx + 1, cy_c):
                chimney_above = True
                break
        chimney_climb = (
            caps.bombs
            and dir_y < -0.25
            and (in_morph_shaft or chimney_above)
            and by - 1 >= 0
            and not _tile_solid(bx, by - 1)
            and bool(field.traversable[by - 1, bx])
            and float(field.dist_grid[by - 1, bx]) < float(field.dist_grid[by, bx]) + 0.5
        )
        if chimney_climb:
            ov.bomb_active = True
            action[BTN["Up"]] = 0
            action[BTN["Down"]] = 0
            action[BTN["A"]] = 0
            action[BTN["B"]] = 0
            cx = bx * TILE_PX + 8
            if sx > cx + 1:
                action[BTN["Left"]] = 1
                action[BTN["Right"]] = 0
            elif sx < cx - 1:
                action[BTN["Right"]] = 1
                action[BTN["Left"]] = 0
            else:
                action[BTN["Left"]] = 0
                action[BTN["Right"]] = 0
            switching_ibj = _apply_weapon_select_step(
                action, int(state.selected_item), _WEAPON_BEAM, ov
            )
            if not switching_ibj:
                action[BTN["X"]] = 1 if (ov.ibj_phase % 26 == 0) else 0
                ov.ibj_phase += 1
        else:
            ov.ibj_phase = 0
        if in_morph_shaft and not chimney_climb:
            action[BTN["Up"]] = 0
            if caps.bombs and dir_y > 0.2:
                has_c_below = any(
                    by + d < fh
                    and field.res_clip[by + d, bx] in (0xC, 0xB)
                    and bool(field.traversable[by + d, bx])
                    and (int(field.req_mask[by + d, bx]) & pathfind._REQ_SHOOT)
                    for d in (1, 2)
                )
                if has_c_below:
                    ov.bomb_active = True
                    if int(state.selected_item) != _WEAPON_BEAM:
                        _apply_weapon_select_step(
                            action, int(state.selected_item), _WEAPON_BEAM, ov
                        )
                    elif step_idx % 12 < 2:
                        action[BTN["X"]] = 1
        has_spring_ball = bool(int(state.equipped_items) & ram.SPRING_BALL_MASK)
        can_morph_bounce = (
            has_spring_ball
            or caps.bombs
            or (caps.power_bombs and int(state.power_bombs) > 0)
        )
        cur_d_here = float(field.dist_grid[by, bx])
        # Check 2-tile morph chimney step-up (e.g. 3-tile-tall ceiling above a 1-tile shaft
        # leading into a 1-tile horizontal morph tunnel at by-2). Check both directions even
        # when live_bfs_compass points straight up (step_x == 0).
        morph_chimney_dir = 0
        if (
            not chimney_climb
            and can_morph_bounce
            and by - 2 >= 0
            and (by - 3 < 0 or _tile_solid(bx, by - 3))
            and not _tile_solid(bx, by - 1)
            and not _tile_solid(bx, by - 2)
        ):
            cand_dirs = (step_x,) if step_x != 0 else (-1, 1)
            for cd_m in cand_dirs:
                nx_c = bx + cd_m
                if (
                    0 <= nx_c < fw
                    and _tile_solid(nx_c, by - 1)
                    and not _tile_solid(nx_c, by - 2)
                    and bool(field.traversable[by - 2, nx_c])
                    and float(field.dist_grid[by - 1, bx]) < cur_d_here
                    and float(field.dist_grid[by - 2, nx_c]) < cur_d_here
                ):
                    morph_chimney_dir = cd_m
                    break
        # Also detect a 1-tile morph step-up under a 2-tile ceiling even when step_x == 0
        # (e.g. mid-bounce at by=4 rising toward (nx_c, 3)).
        morph_step1_dir = 0
        if (
            morph_chimney_dir == 0
            and not chimney_climb
            and ceil_2tile_blocked
            and can_morph_bounce
            and by - 1 >= 0
            and not _tile_solid(bx, by - 1)
        ):
            cand_dirs = (step_x,) if step_x != 0 else (-1, 1)
            for cd_m in cand_dirs:
                nx_c = bx + cd_m
                if (
                    0 <= nx_c < fw
                    and _tile_solid(nx_c, by)
                    and not _tile_solid(nx_c, by - 1)
                    and bool(field.traversable[by - 1, nx_c])
                    and float(field.dist_grid[by - 1, nx_c]) < cur_d_here
                ):
                    morph_step1_dir = cd_m
                    break
        if morph_chimney_dir != 0 or morph_step1_dir != 0:
            ms_dir = morph_chimney_dir if morph_chimney_dir != 0 else morph_step1_dir
            is_two_tile = morph_chimney_dir != 0
            action[BTN["Up"]] = 0
            vdir_m = int(state.vertical_direction)
            if has_spring_ball:
                action[BTN["A"]] = 1 if (vdir_m == 0 or (vdir_m == 1 and step_idx % 6 < 3)) else 0
                action[BTN["Left"]] = 1 if ms_dir < 0 else 0
                action[BTN["Right"]] = 1 if ms_dir > 0 else 0
            elif caps.bombs:
                ov.bomb_active = True
                if vdir_m == 0:
                    step_cx = bx * TILE_PX + (6 if ms_dir < 0 else 10)
                    action[BTN["Left"]] = 1 if sx > step_cx + 2 else 0
                    action[BTN["Right"]] = 1 if sx < step_cx - 2 else 0
                    if int(state.selected_item) != _WEAPON_BEAM:
                        _apply_weapon_select_step(
                            action, int(state.selected_item), _WEAPON_BEAM, ov
                        )
                    elif step_idx % (24 if is_two_tile else 28) < 2:
                        action[BTN["X"]] = 1
                else:
                    if is_two_tile and vdir_m == 1 and step_idx % 24 < 2:
                        action[BTN["X"]] = 1
                    action[BTN["Left"]] = 1 if ms_dir < 0 else 0
                    action[BTN["Right"]] = 1 if ms_dir > 0 else 0
            else:
                ov.bomb_active = True
                if ov.pb_wait_frames > 0:
                    action[BTN["X"]] = 0
                    if vdir_m == 0:
                        step_cx = bx * TILE_PX + (6 if ms_dir < 0 else 10)
                        action[BTN["Left"]] = 1 if sx > step_cx + 2 else 0
                        action[BTN["Right"]] = 1 if sx < step_cx - 2 else 0
                    else:
                        action[BTN["Left"]] = 1 if ms_dir < 0 else 0
                        action[BTN["Right"]] = 1 if ms_dir > 0 else 0
                elif vdir_m == 0:
                    step_cx = bx * TILE_PX + (6 if ms_dir < 0 else 10)
                    action[BTN["Left"]] = 1 if sx > step_cx + 2 else 0
                    action[BTN["Right"]] = 1 if sx < step_cx - 2 else 0
                    switching_ms = _apply_weapon_select_step(
                        action, int(state.selected_item), _WEAPON_POWER_BOMB, ov
                    )
                    if not switching_ms and abs(sx - step_cx) <= 4:
                        action[BTN["X"]] = 1
                        ov.pb_wait_frames = 95
                else:
                    action[BTN["Left"]] = 1 if ms_dir < 0 else 0
                    action[BTN["Right"]] = 1 if ms_dir > 0 else 0
        if (
            morph_chimney_dir == 0
            and morph_step1_dir == 0
            and not chimney_climb
            and (not in_morph_shaft or not ceil_2tile_blocked)
            and dir_y < -0.15
            and not (
                upcoming_req & (pathfind._REQ_MORPH | pathfind._REQ_BOMB | pathfind._REQ_PB)
            )
        ):
            if not center_ceil_2tile_blocked and ceil_2tile_blocked:
                # Shoulder clips the wall beside a vertical opening: roll into the clear gap before unmorphing.
                action[BTN["Up"]] = 0
                if right_edge_ceil_blocked and not left_edge_ceil_blocked:
                    action[BTN["Left"]] = 1
                    action[BTN["Right"]] = 0
                elif left_edge_ceil_blocked and not right_edge_ceil_blocked:
                    action[BTN["Right"]] = 1
                    action[BTN["Left"]] = 0
            elif not ceil_2tile_blocked and (step_x == 0 or dir_y <= -0.65):
                # Inside a 1-tile ceiling notch between 2-tile overhangs over an open floor
                # (e.g. Etecoon pillars), keep rolling toward the goal instead of unmorph looping.
                in_pillar_notch = (
                    by >= 2
                    and not _tile_solid(max(0, bx - 1), by)
                    and not _tile_solid(min(fw - 1, bx + 1), by)
                    and _tile_blocks_stand(max(0, bx - 1), by - 2)
                    and _tile_blocks_stand(min(fw - 1, bx + 1), by - 2)
                )
                if in_pillar_notch:
                    roll_r = (dir_x > 0.0) if abs(dir_x) > 0.02 else (dx_t > 0)
                    action[BTN["Up"]] = 0
                    action[BTN["Right"]] = 1 if roll_r else 0
                    action[BTN["Left"]] = 0 if roll_r else 1
                else:
                    action[BTN["Left"]] = 0
                    action[BTN["Right"]] = 0
                    action[BTN["Up"]] = 1 if (step_idx % 4 < 2) else 0
        if step_x != 0 and not chimney_climb and morph_chimney_dir == 0 and morph_step1_dir == 0:
            nx_t = max(0, min(fw - 1, bx + step_x))
            nx_t2 = max(0, min(fw - 1, bx + 2 * step_x))
            cur_d_m = float(field.dist_grid[by, bx])
            going_horiz = dir_y > -0.65 and (
                float(field.dist_grid[by, nx_t]) < cur_d_m
                or (
                    by - 1 >= 0
                    and not _tile_solid(nx_t, by - 1)
                    and float(field.dist_grid[by - 1, nx_t]) < cur_d_m
                )
            )
            low_here = ceil_2tile_blocked
            screw_wall_ahead_nobombs = (
                not caps.bombs
                and not caps.power_bombs
                and field.screw_mask is not None
                and field.screw_mask.shape == (fh, fw)
                and any(
                    0 <= bx + step_x * d < fw
                    and 0 <= by + ddy < fh
                    and bool(field.screw_mask[by + ddy, bx + step_x * d])
                    for d in (1, 2, 3, 4)
                    for ddy in (-2, -1, 0)
                )
            )
            low_ahead = (not screw_wall_ahead_nobombs) and going_horiz and (
                (
                    (_tile_blocks_stand(nx_t, by - 1) or _tile_blocks_stand(nx_t, by - 2))
                    and not _tile_solid(nx_t, by)
                )
                or (
                    (_tile_blocks_stand(nx_t2, by - 1) or _tile_blocks_stand(nx_t2, by - 2))
                    and not _tile_solid(nx_t, by)
                    and not _tile_solid(nx_t2, by)
                    and float(field.dist_grid[by, nx_t2]) < cur_d_m
                )
            )
            if low_here or low_ahead:
                action[BTN["Up"]] = 0
            elif screw_wall_ahead_nobombs:
                # Clear of overhang ahead of an F07/C0E wall without bombs: unmorph to Screw-Attack.
                action[BTN["Left"]] = 0
                action[BTN["Right"]] = 0
                action[BTN["Up"]] = 0 if ov.prev_up_held else 1
            elif (
                (caps.space_jump and crumble_ahead)
                or (goal_kind == "door" and dist_px <= 80.0 and not (upcoming_req & pathfind._REQ_MORPH))
                or (
                    _tile_solid(nx_t, by)
                    and by - 1 >= 0
                    and not _tile_solid(nx_t, by - 1)
                    and bool(field.traversable[by - 1, nx_t])
                    and float(field.dist_grid[by - 1, nx_t]) < cur_d_m
                    and (
                        (
                            int(field.res_clip[by - 1, nx_t]) == 0xC
                            and bool(int(field.req_mask[by - 1, nx_t]) & pathfind._REQ_SHOOT)
                        )
                        or in_suitless_water
                        or not can_morph_bounce
                    )
                )
                or (
                    not (upcoming_req & (pathfind._REQ_MORPH | pathfind._REQ_BOMB | pathfind._REQ_PB))
                    and (
                        _tile_solid(nx_t, by)
                        or (bool(field.floor_slope[by, nx_t]) and not _tile_solid(nx_t, by - 1))
                        or dir_y < -0.15
                        or (not floor_close_below and caps.space_jump)
                    )
                )
            ):
                # Clear of low ceiling: unmorph cleanly to open doors, hop ledges, shoot elevated
                # tunnel shot blocks, escape quicksand, or Space Jump.
                action[BTN["Up"]] = 0 if ov.prev_up_held else 1
            breakable_morph_ahead = (
                caps.bombs
                and bool(field.traversable[by, nx_t])
                and (
                    (
                        field.res_clip[by, nx_t] in (0xC, 0xB)
                        and (int(field.req_mask[by, nx_t]) & pathfind._REQ_SHOOT)
                    )
                    or field.res_clip[by, nx_t] == 0xF
                )
            )
            breakable_morph_above = (
                caps.bombs
                and by - 1 >= 0
                and dir_y < -0.2
                and bool(field.traversable[by - 1, bx])
                and (
                    (
                        field.res_clip[by - 1, bx] in (0xC, 0xB)
                        and (int(field.req_mask[by - 1, bx]) & pathfind._REQ_SHOOT)
                    )
                    or field.res_clip[by - 1, bx] == 0xF
                )
            )
            if breakable_morph_ahead or breakable_morph_above:
                ov.bomb_active = True
                action[BTN["Up"]] = 0
                if int(state.selected_item) != _WEAPON_BEAM:
                    _apply_weapon_select_step(
                        action, int(state.selected_item), _WEAPON_BEAM, ov
                    )
                elif step_idx % 12 < 2:
                    action[BTN["X"]] = 1
            elif (
                not caps.bombs
                and not caps.power_bombs
                and field.screw_mask is not None
                and field.screw_mask.shape == (fh, fw)
                and (
                    bool(field.screw_mask[by, nx_t])
                    or (
                        ceil_2tile_blocked
                        and any(
                            0 <= bx + step_x * d < fw
                            and bool(field.screw_mask[by, bx + step_x * d])
                            for d in (1, 2, 3)
                        )
                    )
                )
            ):
                # Morphed under an overhang facing an F07/C0E wall without bombs:
                # back all the way out of the overhang so Samus can unmorph & Screw-Attack it.
                action[BTN["Up"]] = 0
                action[BTN["Right"]] = 1 if step_x < 0 else 0
                action[BTN["Left"]] = 1 if step_x > 0 else 0

    # 4b. Crouched under a low (<=2-tile) ceiling, or standing grounded at a 1-2 tile
    # horizontal morph tunnel mouth ahead on the distance field: morph to pass!
    # Samus can only be in crouch state (mtype=5 / pose 39,40) on the ground, and landing crouched
    # can leave stale vertical_direction/velocity_y == 2.
    if (
        caps.morph
        and not morphed
        and has_field
        and (step_x != 0 or low_tunnel_ahead)
        and bomb_target_blk is None
        and super_block_blk is None
        and not near_elevator_pad
        and (
            (
                crouched
                and (
                    ceil_2tile_blocked
                    or (
                        step_x != 0
                        and dir_y > -0.65
                        and (
                            _tile_solid(max(0, min(fw - 1, bx + step_x)), by - 1)
                            or _tile_solid(max(0, min(fw - 1, bx + step_x)), by - 2)
                        )
                    )
                )
            )
            or (
                low_tunnel_ahead
                and (
                    ov.gnd_still_frames >= 2
                    or int(state.movement_type) == _WALL_PINNED_MTYPE
                    or step_x == 0
                    or abs(((bx + step_x) * TILE_PX + 8) - sx) <= 22
                )
            )
        )
    ):
        action[BTN["Left"]] = 0
        action[BTN["Right"]] = 0
        action[BTN["Up"]] = 0
        action[BTN["A"]] = 0
        action[BTN["B"]] = 0
        if not grounded and int(state.movement_type) in (_SPIN_JUMP_MTYPE, _WALL_JUMP_MTYPE):
            # Break spin jump so Samus drops cleanly into morph pose instead of spinning forever.
            action[BTN["X"]] = 1
            action[BTN["Down"]] = 0
        else:
            action[BTN["Down"]] = 1 if (step_idx % 6 < 3) else 0

    # 4c. Elevated 1-tile morph tunnel mouth (floor inside tunnel is 1 tile above current floor):
    # Break any 0xC shot block at the mouth while standing, then plain-hop + mid-air morph in!
    if (
        elev_tunnel_ty is not None
        and caps.morph
        and not morphed
        and not near_elevator_pad
        and bomb_target_blk is None
        and super_block_blk is None
        and has_field
        and elev_tunnel_step_x != 0
    ):
        tunnel_btn = "Right" if elev_tunnel_step_x > 0 else "Left"
        mouth_cx = bx * TILE_PX + 8
        if elev_tunnel_needs_shot:
            ov.elev_morph_phase = 0
            action[BTN["Up"]] = 0
            action[BTN["Down"]] = 0
            action[BTN["L"]] = 0
            action[BTN["R"]] = 0
            action[BTN["A"]] = 0
            action[BTN["B"]] = 0
            switching_et = _apply_weapon_select_step(
                action, int(state.selected_item), _WEAPON_BEAM, ov
            )
            if not switching_et:
                if crouched:
                    action[BTN["Left"]] = 0
                    action[BTN["Right"]] = 0
                    action[BTN["Up"]] = 0 if ov.prev_up_held else 1
                    action[BTN["X"]] = 0
                elif not grounded:
                    action[BTN["X"]] = 0
                    action[BTN["Right"]] = 1 if mouth_cx - sx > 4 else 0
                    action[BTN["Left"]] = 1 if sx - mouth_cx > 4 else 0
                else:
                    facing_tunnel = (elev_tunnel_step_x > 0 and int(state.facing) == ram.FACING_RIGHT) or (
                        elev_tunnel_step_x < 0 and int(state.facing) == ram.FACING_LEFT
                    )
                    action[BTN["Right"]] = 1 if (elev_tunnel_step_x > 0 and not facing_tunnel) else 0
                    action[BTN["Left"]] = 1 if (elev_tunnel_step_x < 0 and not facing_tunnel) else 0
                    action[BTN["X"]] = 1 if (facing_tunnel and step_idx % 4 < 2) else 0
        else:
            # Tunnel mouth is open and 1 tile above our floor: hop straight up and mid-air morph in.
            action[BTN["Up"]] = 0
            action[BTN["L"]] = 0
            action[BTN["R"]] = 0
            action[BTN["B"]] = 0
            action[BTN["X"]] = 0
            if grounded:
                ov.elev_morph_phase = 0
                if crouched:
                    action[BTN["Left"]] = 0
                    action[BTN["Right"]] = 0
                    action[BTN["Down"]] = 0
                    action[BTN["A"]] = 0
                    action[BTN["Up"]] = 0 if ov.prev_up_held else 1
                elif abs(sx - mouth_cx) > 10:
                    action[BTN["Down"]] = 0
                    action[BTN["A"]] = 0
                    action[BTN["Right"]] = 1 if mouth_cx > sx else 0
                    action[BTN["Left"]] = 1 if mouth_cx < sx else 0
                else:
                    action[BTN["Left"]] = 0
                    action[BTN["Right"]] = 0
                    action[BTN["Down"]] = 0
                    action[BTN["A"]] = 1 if not ov.prev_a_held else 0
            else:
                # Airborne: wait until near tunnel height, then DOWN+A / A / DOWN+A (pure vertical
                # during the morph sequence so Left/Right never cancels mid-air crouch!), then push in.
                target_morph_y = elev_tunnel_ty * TILE_PX + (
                    22 if _tile_solid(bx, elev_tunnel_ty - 1) else 10
                )
                if sy <= target_morph_y or ov.elev_morph_phase > 0:
                    ov.elev_morph_phase += 1
                    action[BTN["A"]] = 1 if int(state.vertical_direction) == 1 else 0
                    if ov.elev_morph_phase in (1, 3, 5):
                        action[BTN["Down"]] = 1
                        action[BTN["Left"]] = 0
                        action[BTN["Right"]] = 0
                    elif ov.elev_morph_phase in (2, 4):
                        action[BTN["Down"]] = 0
                        action[BTN["Left"]] = 0
                        action[BTN["Right"]] = 0
                    else:
                        action[BTN["Down"]] = 0
                        action[BTN["Right"]] = 1 if tunnel_btn == "Right" else 0
                        action[BTN["Left"]] = 1 if tunnel_btn == "Left" else 0
                else:
                    action[BTN["Down"]] = 0
                    action[BTN["Left"]] = 0
                    action[BTN["Right"]] = 0
                    action[BTN["A"]] = 1 if int(state.vertical_direction) == 1 else 0
    else:
        ov.elev_morph_phase = 0

    # 4d. Downward 0xC floor shot/super-block clearing (hop vertically and shoot straight down)
    if shot_below and not floor_door_below and not morphed and not near_elevator_pad and bomb_target_blk is None:
        action[BTN["Left"]] = 0
        action[BTN["Right"]] = 0
        action[BTN["Up"]] = 0
        action[BTN["L"]] = 0
        action[BTN["R"]] = 0
        action[BTN["B"]] = 0
        switching_sb = _apply_weapon_select_step(
            action, int(state.selected_item), shot_below_weapon, ov
        )
        if not switching_sb:
            if crouched:
                action[BTN["Down"]] = 0
                action[BTN["X"]] = 0
                action[BTN["A"]] = 0
                action[BTN["Up"]] = 0 if ov.prev_up_held else 1
            elif grounded:
                action[BTN["Down"]] = 0
                action[BTN["X"]] = 0
                action[BTN["A"]] = 1 if not ov.prev_a_held else 0
            else:
                action[BTN["A"]] = 0
                action[BTN["Down"]] = 1
                if shot_below_weapon == _WEAPON_SUPER:
                    action[BTN["X"]] = 1 if (ov.super_door_cooldown == 0 and step_idx % 4 < 2) else 0
                else:
                    action[BTN["X"]] = 1 if (step_idx % 4 < 2) else 0

    # 4d2. Horizontal Super Missile block clearing (0xC with bts 0x0A/0x0B), including
    # crouched firing into 1-tile floor-level morph tunnels (e.g. Big Pink n7 C:0B tunnel).
    if (
        super_block_blk is not None
        and has_field
        and not near_elevator_pad
        and bomb_target_blk is None
        and int(state.super_missiles) > 0
    ):
        sb_tx, sb_ty = super_block_blk
        if morphed:
            if not ceil_2tile_blocked:
                action[:] = 0
                action[BTN["Up"]] = 1 if (step_idx % 4 < 2) else 0
        elif grounded:
            action[BTN["A"]] = 0
            action[BTN["B"]] = 0
            action[BTN["L"]] = 0
            action[BTN["R"]] = 0
            action[BTN["Up"]] = 0
            action[BTN["Down"]] = 0
            action[BTN["Left"]] = 0
            action[BTN["Right"]] = 0
            action[BTN["X"]] = 0
            switching_sup = _apply_weapon_select_step(
                action, int(state.selected_item), _WEAPON_SUPER, ov
            )
            if not switching_sup:
                want_r_sb = sb_tx > bx
                facing_sb = (want_r_sb and int(state.facing) == ram.FACING_RIGHT) or (
                    (not want_r_sb) and int(state.facing) == ram.FACING_LEFT
                )
                foot_by_sb2 = min(fh - 1, (sy + 24) // TILE_PX)
                need_crouch_sb = (sb_ty >= foot_by_sb2 - 1) and _tile_solid(sb_tx, max(0, sb_ty - 1))
                if not facing_sb:
                    action[BTN["Right"]] = 1 if want_r_sb else 0
                    action[BTN["Left"]] = 0 if want_r_sb else 1
                elif need_crouch_sb and not crouched:
                    # Single Down press enters crouch cleanly without double-tapping into Morph.
                    action[BTN["Down"]] = 1 if (step_idx % 6 < 2) else 0
                elif (not need_crouch_sb) and crouched:
                    action[BTN["Up"]] = 0 if ov.prev_up_held else 1
                elif ov.super_door_cooldown == 0 and (step_idx % 6 < 2):
                    action[BTN["X"]] = 1

    # 4e. Closed gate (0xC:0x10) with nearby gate switch (0xC:0x40..0x4F):
    # Align under/beside the switch and shoot it with Super Missile (opens Green & Blue
    # gates) or Beam so the gate retracts cleanly (e.g. Boyon Gate Hall 0xCF80).
    if (
        has_field
        and not near_elevator_pad
        and bomb_target_blk is None
        and super_block_blk is None
        and not morphed
        and step_x != 0
        and field.bts is not None
        and field.bts.shape == (fh, fw)
    ):
        gate_col: int | None = None
        for gd in (1, 2, 3):
            gx = bx + step_x * gd
            if 0 <= gx < fw and any(
                0 <= by + gdy < fh
                and int(field.res_clip[by + gdy, gx]) == 0xC
                and int(field.bts[by + gdy, gx]) == 0x10
                for gdy in (0, 1)
            ):
                gate_col = gx
                break
        if gate_col is not None:
            sw_pos: tuple[int, int] | None = None
            best_sw_d = 999
            for sy_t in range(max(0, by - 5), min(fh, by + 3)):
                for sx_t in range(max(0, gate_col - 2), min(fw, gate_col + 3)):
                    if int(field.res_clip[sy_t, sx_t]) == 0xC and 0x40 <= int(field.bts[sy_t, sx_t]) <= 0x4F:
                        d_sw = abs(sx_t - bx) + abs(sy_t - by)
                        if d_sw < best_sw_d:
                            best_sw_d = d_sw
                            sw_pos = (sx_t, sy_t)
            if sw_pos is not None:
                sw_tx, sw_ty = sw_pos
                sw_cx = sw_tx * TILE_PX + 8
                sw_bts = int(field.bts[sw_ty, sw_tx])
                if sw_bts in (0x46, 0x47):
                    gate_w = _WEAPON_BEAM
                elif sw_bts in (0x4A, 0x4B):
                    gate_w = _WEAPON_SUPER if int(state.super_missiles) > 0 else _WEAPON_BEAM
                elif sw_bts in (0x48, 0x49):
                    gate_w = (
                        _WEAPON_SUPER
                        if int(state.super_missiles) > 0
                        else (_WEAPON_MISSILE if int(state.missiles) > 0 else _WEAPON_BEAM)
                    )
                elif sw_bts in (0x4C, 0x4D):
                    gate_w = _WEAPON_POWER_BOMB if int(state.power_bombs) > 0 else _WEAPON_BEAM
                else:
                    gate_w = _WEAPON_SUPER if int(state.super_missiles) > 0 else _WEAPON_BEAM
                action[BTN["A"]] = 0
                action[BTN["B"]] = 0
                action[BTN["L"]] = 0
                action[BTN["R"]] = 0
                action[BTN["Y"]] = 0
                action[BTN["Select"]] = 0
                action[BTN["Down"]] = 0
                switching_g = _apply_weapon_select_step(
                    action, int(state.selected_item), gate_w, ov
                )
                if not switching_g:
                    if crouched:
                        action[BTN["Left"]] = 0
                        action[BTN["Right"]] = 0
                        action[BTN["Up"]] = 0 if ov.prev_up_held else 1
                        action[BTN["X"]] = 0
                    elif sw_ty < by - 1:
                        # Switch is above corridor (ceiling-mounted gate switch): center under
                        # sw_cx (deadband 5px > half the 10px facing-flip cannon offset so
                        # Samus never oscillates Left/Right) and shoot straight UP.
                        cannon_x = sx + (4 if int(state.facing) == ram.FACING_RIGHT else -6)
                        dx_sw = sw_cx - cannon_x
                        if abs(dx_sw) > 5:
                            action[BTN["Right"]] = 1 if dx_sw > 0 else 0
                            action[BTN["Left"]] = 1 if dx_sw < 0 else 0
                            action[BTN["Up"]] = 0
                            action[BTN["X"]] = 0
                        else:
                            action[BTN["Left"]] = 0
                            action[BTN["Right"]] = 0
                            action[BTN["Up"]] = 1
                            action[BTN["X"]] = 1 if (step_idx % 28 < 2) else 0
                    else:
                        # Switch is at Samus height: face it and fire horizontally.
                        want_r = sw_cx > sx
                        facing_sw = (want_r and int(state.facing) == ram.FACING_RIGHT) or (
                            (not want_r) and int(state.facing) == ram.FACING_LEFT
                        )
                        action[BTN["Up"]] = 0
                        action[BTN["Right"]] = 1 if (want_r and not facing_sw) else 0
                        action[BTN["Left"]] = 1 if ((not want_r) and not facing_sw) else 0
                        action[BTN["X"]] = 1 if (facing_sw and step_idx % 12 < 2) else 0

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
    bg_planner: Any | None = None,
    bg_field_wait_frames: int = 30,
) -> ReactiveNavResult:
    """Run Tier 0 reactive neural navigation inside the current room toward ``target_px``.

    When ``bg_planner`` (a :class:`BackgroundPlanner`) is given on a restore-free run, nav
    fields are fetched from / queued to its worker so the frame loop never blocks on
    ``build_live_nav_field``: on an entry miss Samus holds idle frames until the worker
    answers (at most ``bg_field_wait_frames``), and clip refreshes keep the old field until
    the rebuilt one is ready.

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

    start_snapshot: bytes = (
        env.em.get_state() if (restore_on_fail or capture_best_snapshot) else b""
    )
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
    start_health = int(start_state.health) + int(getattr(start_state, "reserve_health", 0))
    last_in_room_pos: tuple[int, int] = (int(start_state.samus_x), int(start_state.samus_y))
    last_door_def_ptr: int = int(getattr(start_state, "door_def_ptr", 0))
    exit_door_def_ptr: int = 0
    caps = pathfind.inventory_caps_from_state(start_state)

    clipdata = ram.read_room_clipdata(env)
    water_y_px = _read_live_liquid_y(env, clipdata.height)
    use_bg_fields = bg_planner is not None and not restore_on_fail

    def _obtain_nav_field(allow_spikes_flag: bool) -> LiveNavField:
        nonlocal start_state, last_in_room_pos
        nf: LiveNavField | None = None
        if use_bg_fields:
            nf = _bg_fetch_nav_field(
                bg_planner, start_room_id, target_px, clipdata, caps,
                goal_kind=goal_kind, allow_spikes=allow_spikes_flag, water_y_px=water_y_px,
                submit=True,
            )
            # Gate wait by wall clock (as well as a high frame cap) so unpaced live runs
            # never exhaust a small frame count in 5 ms and fall back to a blocking main-loop
            # build_live_nav_field (~18 ms on large rooms like Landing Site).
            if nf is None and int(bg_field_wait_frames) > 0:
                idle_act = np.zeros(N_BUTTONS, dtype=np.int8)
                wait_until = time.monotonic() + 2.0
                if deadline is not None:
                    wait_until = min(wait_until, deadline)
                max_wait_f = max(int(bg_field_wait_frames), 300)
                for _ in range(max_wait_f):
                    if nf is not None or time.monotonic() >= wait_until:
                        break
                    st_w = _step_recorded(session, idle_act, recorded, "reactive_bg_field_wait")
                    if hasattr(bg_planner, "nav_field_wait_frames"):
                        bg_planner.nav_field_wait_frames = int(bg_planner.nav_field_wait_frames) + 1
                    if int(st_w.room_id) != start_room_id or int(st_w.health) <= 0:
                        break
                    nf = _bg_fetch_nav_field(
                        bg_planner, start_room_id, target_px, clipdata, caps,
                        goal_kind=goal_kind, allow_spikes=allow_spikes_flag, water_y_px=water_y_px,
                        submit=False,
                    )
                if recorded:
                    start_state = ram.parse_env_state(env, frame=session.frame)
                    last_in_room_pos = (int(start_state.samus_x), int(start_state.samus_y))
        if nf is None:
            nf = build_live_nav_field(
                clipdata.clip,
                clipdata.bts,
                caps,
                target_px,
                goal_kind=goal_kind,
                allow_spikes=allow_spikes_flag,
                water_y_px=water_y_px,
            )
        return nf

    field = _obtain_nav_field(False)
    start_dist, _sx, _sy = _sample_tile_dist(
        field,
        int(start_state.samus_x),
        int(start_state.samus_y),
        morphed=_is_morphed_state(start_state),
    )
    if not math.isfinite(start_dist):
        field = _obtain_nav_field(True)
        start_dist, _sx, _sy = _sample_tile_dist(
            field,
            int(start_state.samus_x),
            int(start_state.samus_y),
            morphed=_is_morphed_state(start_state),
        )

    if not math.isfinite(start_dist):
        if restore_on_fail:
            _restore_session_state(session, start_snapshot, start_frame)
        elif not recorded:
            # In restore-free live mode, advance 1 frame even on a cached no_path so
            # consecutive no_path retries do not pile up multiple step setups into a
            # single >16.67 ms inter-frame stall.
            _step_recorded(
                session,
                np.zeros(N_BUTTONS, dtype=np.int8),
                recorded,
                "reactive_no_path_tick",
            )
        return ReactiveNavResult(
            reached=False,
            frames=len(recorded),
            reason="no_path",
            actions=(
                np.stack(recorded, axis=0).astype(np.int8, copy=False)
                if recorded
                else np.zeros((0, N_BUTTONS), dtype=np.int8)
            ),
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
    saw_door_trans = False
    door_entry_pos: tuple[int, int] = last_in_room_pos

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
                            cur_water = _read_live_liquid_y(env, cur_cd.height)
                            if use_bg_fields:
                                # Zero-stall refresh: keep steering on the old field until the
                                # worker has the rebuilt one (next refresh tick picks it up).
                                new_field = _bg_fetch_nav_field(
                                    bg_planner, start_room_id, target_px, cur_cd, caps,
                                    goal_kind=goal_kind, allow_spikes=field.allow_spikes,
                                    water_y_px=cur_water, submit=True,
                                )
                            else:
                                new_field = build_live_nav_field(
                                    cur_cd.clip,
                                    cur_cd.bts,
                                    caps,
                                    target_px,
                                    goal_kind=goal_kind,
                                    allow_spikes=field.allow_spikes,
                                    water_y_px=cur_water,
                                )
                            if new_field is None:
                                new_field = field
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

                sc_np = sc_t[0].numpy()
                enemy_rel_px = (
                    (float(sc_np[SC["enemy_dx"]]) * 128.0, float(sc_np[SC["enemy_dy"]]) * 128.0)
                    if sc_np[SC["enemy_present"]] > 0.5
                    else None
                )
                frozen_enemy_rel_px: tuple[float, float] | None = None
                if enemy_rel_px is not None:
                    rbuf_fz = np.asarray(env.get_ram(), dtype=np.uint8)
                    best_fz_d2 = 96.0 * 96.0
                    sx_i = int(st.samus_x)
                    sy_i = int(st.samus_y)
                    for e_slot in range(16):
                        eb = 0x0F78 + e_slot * 0x40
                        if eb + 0x28 > rbuf_fz.size:
                            break
                        eid_fz = int(rbuf_fz[eb]) | (int(rbuf_fz[eb + 1]) << 8)
                        if eid_fz == 0 or eid_fz == 0xDD7F:
                            # Skip empty slots and Metroids (0xDD7F): Metroids are immune to
                            # Beam when frozen, so breaking Screw/Space Jump to shoot Beam at
                            # them leaves Samus stranded until they thaw and latch on.
                            continue
                        ehp = int(rbuf_fz[eb + 0x14]) | (int(rbuf_fz[eb + 0x15]) << 8)
                        efz = int(rbuf_fz[eb + 0x26]) | (int(rbuf_fz[eb + 0x27]) << 8)
                        if ehp > 0 and efz > 0:
                            ex = int(rbuf_fz[eb + 0x02]) | (int(rbuf_fz[eb + 0x03]) << 8)
                            ey = int(rbuf_fz[eb + 0x06]) | (int(rbuf_fz[eb + 0x07]) << 8)
                            fdx = float(ex - sx_i)
                            fdy = float(ey - sy_i)
                            d2 = fdx * fdx + fdy * fdy
                            if d2 < best_fz_d2:
                                best_fz_d2 = d2
                                frozen_enemy_rel_px = (fdx, fdy)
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
                    enemy_rel_px=enemy_rel_px,
                    frozen_enemy_rel_px=frozen_enemy_rel_px,
                )
                ov.prev_a_held = bool(action[BTN["A"]])
                ov.prev_up_held = bool(action[BTN["Up"]])

                st = _step_recorded(session, action, recorded, "reactive_nav")

                if int(st.room_id) == start_room_id and int(st.game_state) == ram.GS_ORDINARY:
                    if int(st.pose) != POSE_ELEVATOR:
                        last_in_room_pos = (int(st.samus_x), int(st.samus_y))
                    last_door_def_ptr = int(getattr(st, "door_def_ptr", 0))

                cur_health = int(st.health) + int(getattr(st, "reserve_health", 0))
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
                    if int(st.door_transition) != 0 and not saw_door_trans:
                        saw_door_trans = True
                        door_entry_pos = last_in_room_pos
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
                    if (
                        saw_door_trans
                        and int(st.door_transition) == 0
                        and int(st.game_state) == ram.GS_ORDINARY
                    ):
                        # Same-room (intra-room) door transition completed: only declare
                        # reached if it was the target door; otherwise it was an intermediate
                        # scroll door on the way to the target, so keep navigating!
                        d_target = math.hypot(
                            door_entry_pos[0] - target_px[0],
                            door_entry_pos[1] - target_px[1],
                        )
                        wrong_margin = max(128.0, goal_radius_px * 4.0)
                        if is_elevator or d_target <= wrong_margin:
                            exit_door_def_ptr = int(getattr(st, "door_def_ptr", 0)) or last_door_def_ptr
                            reached = True
                            reason = "door_entered"
                            best_dist = 0.0
                            break
                        saw_door_trans = False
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
                    elif ov.unpin_ticks <= 0 and ov.pb_wait_frames <= 0 and ov.latched_frames < 6:
                        frames_since_improve += 1

                    if capture_best_snapshot:
                        safe_common = (
                            int(st.invincibility_timer) == 0
                            and int(st.knockback_timer) == 0
                            and int(st.game_state) == ram.GS_ORDINARY
                            and int(st.door_transition) == 0
                            and int(st.room_id) == start_room_id
                            and not _is_wall_latched_state(st)
                        )
                        safe_grounded = safe_common and int(st.vertical_direction) == 0
                        # With Space Jump, an in-spin mid-air snapshot near apex/rising is fully
                        # controllable; capture it when it advances well past any grounded perch
                        # (e.g. tall vertical shafts like Red Tower with no upper ledges).
                        safe_space_jump = (
                            safe_common
                            and caps.space_jump
                            and int(st.movement_type) == _SPIN_JUMP_MTYPE
                            and int(st.vertical_direction) in (1, 2)
                            and int(st.velocity_y) <= 2
                        )
                        meaningful_gain = (
                            post_dist <= start_dist - min_snapshot_progress_tiles
                        )
                        if safe_grounded and meaningful_gain and (
                            best_snapshot is None or post_dist <= best_snapshot_dist - 1.0
                        ):
                            best_snapshot = env.em.get_state()
                            best_snapshot_dist = post_dist
                            best_actions_prefix_len = len(recorded)
                        elif safe_space_jump and meaningful_gain and (
                            best_snapshot is None or post_dist <= best_snapshot_dist - 6.0
                        ):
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
