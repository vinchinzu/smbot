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
_ADDR_FX1_HAZARD_Y = 0x1962
_ADDR_FX1_TYPE = 0x1964
_ADDR_FX1_KIND = 0x196E  # 0x0002=Lava, 0x0004=Acid, 0x0006=Water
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
_WEAPON_GRAPPLE = 4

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
    hazard_y_px: int | None = None
    step_cost: np.ndarray | None = None
    fall_cost: np.ndarray | None = None
    high_air_mask: np.ndarray | None = None
    res_bts: np.ndarray | None = None
    crumble_mask: np.ndarray | None = None
    non_target_door: np.ndarray | None = None


def _read_live_liquid_y(env: Any, room_height_tiles: int) -> int | None:
    """Return live FX1 water surface Y in pixels when water is active in the current room."""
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


def _read_live_hazard_liquid_y(
    env: Any, room_height_tiles: int, caps: pathfind.InventoryCaps
) -> int | None:
    """Return live FX1 damaging Acid (0x04) or suitless Lava (0x02) surface Y in pixels."""
    if env is None or room_height_tiles <= 0:
        return None
    try:
        kind = int(ram.read_wram_u16(env, _ADDR_FX1_KIND))
        if kind != 0x0004 and not (kind == 0x0002 and not caps.gravity):
            return None
        hy = int(ram.read_wram_u16(env, _ADDR_FX1_HAZARD_Y))
        if not (0 < hy < room_height_tiles * TILE_PX):
            hy = int(ram.read_wram_u16(env, _ADDR_FX1_LIQUID_Y))
    except Exception:
        return None
    if 0 < hy < room_height_tiles * TILE_PX:
        return hy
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
    horiz_cost: np.ndarray | None = None,
    ceil_slope: np.ndarray | None = None,
    floor_slope: np.ndarray | None = None,
    crumble_mask: np.ndarray | None = None,
    crumble_hext: np.ndarray | None = None,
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
    hc = horiz_cost.ravel().tolist() if horiz_cost is not None else fc
    has_slopes = ceil_slope is not None and floor_slope is not None
    cs = ceil_slope.ravel().tolist() if has_slopes else None
    fs = floor_slope.ravel().tolist() if has_slopes else None
    cm = crumble_mask.ravel().tolist() if crumble_mask is not None else None
    chext = crumble_hext.ravel().tolist() if crumble_hext is not None else None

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
            # Horizontal neighbors: forward step (x +/- 1, y) -> (x, y).
            # A 1-tile vertical diagonal pinch (only 1 tile open across the seam between
            # col x and col x+/-1, e.g. Ice Beam Snake Room) cannot be traversed standing;
            # penalize so paths prefer real 2-tile corridors without ever disconnecting rooms.
            u_up_blk = (u < w) or (not tr[u - w])
            u_dn_blk = (u >= nw) or (not tr[u + w])
            u_single = u_up_blk and u_dn_blk
            if use_fc:
                base_h = d + hc[u]
                if x < wm1:
                    v = u + 1
                    if tr[v]:
                        v_up_blk = (v < w) or (not tr[v - w])
                        v_dn_blk = (v >= nw) or (not tr[v + w])
                        diag_p = (not u_single) and (not (v_up_blk and v_dn_blk)) and (
                            (u_up_blk and v_dn_blk) or (u_dn_blk and v_up_blk)
                        )
                        nd_h = base_h + (120.0 if diag_p else 0.0)
                        if nd_h < dist[v] - 1e-9:
                            dist[v] = nd_h
                            heappush(heap, (nd_h, v))
                if x:
                    v = u - 1
                    if tr[v]:
                        v_up_blk = (v < w) or (not tr[v - w])
                        v_dn_blk = (v >= nw) or (not tr[v + w])
                        diag_p = (not u_single) and (not (v_up_blk and v_dn_blk)) and (
                            (u_up_blk and v_dn_blk) or (u_dn_blk and v_up_blk)
                        )
                        nd_h = base_h + (120.0 if diag_p else 0.0)
                        if nd_h < dist[v] - 1e-9:
                            dist[v] = nd_h
                            heappush(heap, (nd_h, v))
            else:
                if x < wm1:
                    v = u + 1
                    if tr[v]:
                        v_up_blk = (v < w) or (not tr[v - w])
                        v_dn_blk = (v >= nw) or (not tr[v + w])
                        diag_p = (not u_single) and (not (v_up_blk and v_dn_blk)) and (
                            (u_up_blk and v_dn_blk) or (u_dn_blk and v_up_blk)
                        )
                        nd_h = d + sc[v] + (120.0 if diag_p else 0.0)
                        if nd_h < dist[v] - 1e-9:
                            dist[v] = nd_h
                            heappush(heap, (nd_h, v))
                if x:
                    v = u - 1
                    if tr[v]:
                        v_up_blk = (v < w) or (not tr[v - w])
                        v_dn_blk = (v >= nw) or (not tr[v + w])
                        diag_p = (not u_single) and (not (v_up_blk and v_dn_blk)) and (
                            (u_up_blk and v_dn_blk) or (u_dn_blk and v_up_blk)
                        )
                        nd_h = d + sc[v] + (120.0 if diag_p else 0.0)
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
        elif chext is not None:
            # Multi-tile horizontal crumble blocks (e.g. B:05 + 5:FF in Big Pink n4) crumble
            # together when stepped on from above; allow horizontal transitions between crumble
            # tiles sharing an 0x5 extension while still blocking horizontal entry from air.
            base_hc = d + (hc[u] if use_fc else sc[u])
            if x < wm1:
                v = u + 1
                if tr[v] and cm[v] and (chext[u] or chext[v]) and base_hc < dist[v] - 1e-9:
                    dist[v] = base_hc
                    heappush(heap, (base_hc, v))
            if x:
                v = u - 1
                if tr[v] and cm[v] and (chext[u] or chext[v]) and base_hc < dist[v] - 1e-9:
                    dist[v] = base_hc
                    heappush(heap, (base_hc, v))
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
    hazard_y_px: int | None = None,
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

    # DirectWeightReactiveNet cannot grapple-swing on unbreakable 0xE:0x00 blocks;
    # exclude those while keeping breakable 0xE:0x01/0x02 blocks traversable when
    # Grapple Beam is equipped so the grapple-break overlay clears them (e.g. Pants Room).
    if res_bts is not None:
        grapple_unbreakable = (res_clip == 0xE) & (
            (res_bts == 0x00) | (res_bts > 0x02) | (not caps.grapple)
        )
    else:
        grapple_unbreakable = res_clip == 0xE
    if np.any(grapple_unbreakable):
        traversable = traversable & (~grapple_unbreakable)

    # DirectWeightReactiveNet cannot shinespark or break vertical/runway-less _REQ_SPEED
    # blocks (e.g. Aqueduct B0E vertical shinespark floor); exclude those so the distance
    # field routes around them (or fails fast with no_path for Tier 1). Keep horizontal
    # speed-block walls that sit on a >=20-tile flat runway (e.g. Botwoon Hallway B0F)
    # traversable so the horizontal Speed-Booster charge overlay can smash through them.
    speed_only_mask = (req_mask & pathfind._REQ_SPEED) != 0
    if np.any(speed_only_mask):
        runway_speed_ok = np.zeros((h, w), dtype=bool)
        if caps.speed_booster and h >= 3 and w >= 22:
            floor_ok_sp = (
                (res_clip == 0x8)
                | (res_clip == 0x1)
                | (res_clip == 0xC)
                | (res_clip == 0xF)
                | (res_clip == 0xB)
            )
            pass_sp = (traversable & (~speed_only_mask)) | (
                (res_clip == 0xC) & ((req_mask & pathfind._REQ_SHOOT) != 0)
            )
            sp_ys, sp_xs = np.nonzero(speed_only_mask)
            for ry_i, rx_i in zip(sp_ys.tolist(), sp_xs.tolist()):
                if ry_i < 1 or ry_i + 1 >= h:
                    continue
                if not bool(floor_ok_sp[ry_i + 1, rx_i]):
                    continue
                if bool(speed_only_mask[ry_i + 1, rx_i]):
                    continue
                has_run = False
                # Only allow a horizontal Speed-Booster wall when the 20-tile runway lies on
                # the actual approach side (opposite target_px), never when approaching from
                # a short dead-end pocket (e.g. Botwoon Hallway col 15 B:0F from the left).
                app_rdir = -1 if int(target_px[0]) > (rx_i * TILE_PX + 8) else 1
                for rdir in (app_rdir,):
                    rlen = 0
                    cx_r = rx_i + rdir
                    while 0 <= cx_r < w and rlen < 22:
                        if not (
                            bool(pass_sp[ry_i, cx_r])
                            and bool(pass_sp[ry_i - 1, cx_r])
                            and bool(floor_ok_sp[ry_i + 1, cx_r])
                        ):
                            break
                        rlen += 1
                        cx_r += rdir
                    if rlen >= 20:
                        has_run = True
                        break
                if has_run:
                    cy_u = ry_i
                    while cy_u >= 0 and bool(speed_only_mask[cy_u, rx_i]):
                        runway_speed_ok[cy_u, rx_i] = True
                        cy_u -= 1
        speed_only_mask = speed_only_mask & (~runway_speed_ok)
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
    is_door9 = res_clip == 0x9
    if np.any(is_door9):
        on_perimeter = (yy_idx == 0) | (yy_idx == h - 1) | (xx_idx == 0) | (xx_idx == w - 1)
        vert_door = np.zeros((h, w), dtype=bool)
        if h > 1:
            vert_door[:-1, :] |= is_door9[:-1, :] & is_door9[1:, :]
            vert_door[1:, :] |= is_door9[1:, :] & is_door9[:-1, :]
        horiz_door = np.zeros((h, w), dtype=bool)
        if w > 1:
            horiz_door[:, :-1] |= is_door9[:, :-1] & is_door9[:, 1:]
            horiz_door[:, 1:] |= is_door9[:, 1:] & is_door9[:, :-1]
        backed_h = np.zeros((h, w), dtype=bool)
        if w > 1:
            backed_h[:, 1:] |= res_clip[:, :-1] == 0x8
            backed_h[:, :-1] |= res_clip[:, 1:] == 0x8
        backed_v = np.zeros((h, w), dtype=bool)
        if h > 1:
            backed_v[1:, :] |= res_clip[:-1, :] == 0x8
            backed_v[:-1, :] |= res_clip[1:, :] == 0x8
        is_ext_door9 = is_door9 & (
            on_perimeter
            | (vert_door & (~horiz_door) & backed_h)
            | (horiz_door & (~vert_door) & backed_v)
        )
        non_target_door = is_ext_door9 & (~near_target_door)
    else:
        non_target_door = np.zeros((h, w), dtype=bool)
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
        m_screw_f = (res_clip == 0xF) & (
            (res_bts == 0x01) | (res_bts == 0x03) | (res_bts == 0x07)
        )
        if np.any(m_screw_f) and h > 2:
            # 1-tile-tall morph tunnels (solid 0x8 directly above & below) cannot be
            # spin-jumped through even with Screw Attack; keep them bomb/PB-broken.
            pinched_1tile = np.zeros((h, w), dtype=bool)
            pinched_1tile[1:-1, :] = (res_clip[:-2, :] == 0x8) & (res_clip[2:, :] == 0x8)
            m_screw_f = m_screw_f & (~pinched_1tile)
        screw_mask = (
            m_screw_f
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
    if np.any(ceil_slope):
        nav_cost = np.where(ceil_slope, nav_cost + 6.0, nav_cost)
    if res_bts is not None:
        crumble_mask = (res_clip == 0xB) & (res_bts <= 0x07) & (~plm_item_tiles)
    else:
        crumble_mask = (res_clip == 0xB) & (~plm_item_tiles)
    nav_cost = np.where(crumble_mask, nav_cost + 0.5, nav_cost)
    if res_bts is not None:
        slow_sand = (res_clip == 0x3) & (res_bts >= 0x80) & (res_bts <= 0x85)
        if np.any(slow_sand):
            nav_cost = np.where(slow_sand, nav_cost + 8.0, nav_cost)
            if h > 1:
                nav_cost[:-1, :] = np.where(slow_sand[1:, :], nav_cost[:-1, :] + 4.0, nav_cost[:-1, :])
    bomb_wall_slow = (res_clip == 0xF) & breakable_mask & (~screw_mask) & (not caps.hyper_beam)
    nav_cost = np.where(
        bomb_wall_slow,
        nav_cost + 4.5,
        np.where(breakable_mask, nav_cost + 1.5, nav_cost),
    )
    nav_cost = np.where(
        (req_mask & pathfind._REQ_MORPH) != 0, nav_cost + 1.5, nav_cost
    )
    if np.any(adj_ntd):
        nav_cost = np.where(adj_ntd, nav_cost + 4.0, nav_cost)
    if allow_spikes:
        nav_cost = np.where(res_clip == 0xA, nav_cost + 20.0, nav_cost)
    elif h > 1:
        # Standing directly atop floor spikes (0xA) deals 60 contact damage: penalize
        # landing tiles immediately above spikes so routes hop between safe pillars
        # (e.g. Bubble Mountain n8) instead of routing Samus onto spikes.
        on_floor_spike = np.zeros((h, w), dtype=bool)
        on_floor_spike[:-1, :] = (res_clip[1:, :] == 0xA) & (res_clip[:-1, :] != 0xA)
        if np.any(on_floor_spike):
            nav_cost = np.where(on_floor_spike, nav_cost + 35.0, nav_cost)
    eff_water_row = water_row if water_row is not None else (water_y_px // TILE_PX if water_y_px is not None else None)
    if not caps.gravity and eff_water_row is not None and 0 <= eff_water_row < h:
        nav_cost[eff_water_row:, :] += 12.0
    if hazard_y_px is not None:
        hz_row = max(0, (int(hazard_y_px) - 8) // TILE_PX)
        if hz_row < h:
            nav_cost[hz_row:, :] += 24.0

    fall_cost = nav_cost.copy()
    if not caps.space_jump:
        high_air = phys.air_height > phys.max_jump_tiles
        solid_ceil = (res_clip == 0x8) | (res_clip == 0xA) | (res_clip == 0xE) | ceil_slope
        ceil_above = np.zeros((h, w), dtype=bool)
        for ck in (1, 2, 3):
            if h > ck:
                ceil_above[ck:, :] |= solid_ceil[:-ck, :]
        up_air_pen = np.zeros((h, w), dtype=np.float32)
        if caps.wall_jump:
            up_air_pen = np.where(high_air & phys.near_wall, 2.5, up_air_pen)
            up_air_pen = np.where(high_air & (~phys.near_wall), 40.0, up_air_pen)
        else:
            up_air_pen = np.where(high_air, 40.0, up_air_pen)
        # Penalize climbing up into a solid/sloped ceiling overhang in unreachable high air
        # or hovering horizontally in high air directly underneath a ceiling overhang
        # (e.g. Maridia Swiss Cheese Room left shaft overhang), without penalizing 1-2 tile
        # hops under low roofs into elevated morph mouths.
        up_air_pen = np.where(high_air & ceil_above, up_air_pen + 8.0, up_air_pen)
        up_cost = (nav_cost + up_air_pen).astype(np.float32, copy=False)
        horiz_cost = (
            nav_cost
            + np.where(high_air & (~phys.near_wall), 3.0, 0.0)
            + np.where(high_air & ceil_above, 6.0, 0.0)
        ).astype(np.float32, copy=False)
        high_air_mask: np.ndarray | None = up_air_pen >= 5.0
    else:
        up_cost = nav_cost.copy()
        horiz_cost = nav_cost
        high_air_mask = None

    # Suitless underwater physics: neither Space Jump nor Wall Jump works submerged without
    # Gravity Suit (standing underwater jump clears ~3.4 tiles above solid/slope footholds,
    # ~4.5 with Hi-Jump). Measure underwater height above any solid or slope foothold (0x1)
    # without horizontal dilation so Dijkstra climbs real mounds/steps (e.g. West Ocean
    # mound (45,90) -> horizontal jump arc -> ledge (41,87)) instead of trying to levitate
    # vertically over deep flat ocean floor.
    if not caps.gravity and eff_water_row is not None and 0 <= eff_water_row < h:
        water_jump_cap = 5 if caps.hi_jump else 4
        uw_floor = solid_mask | (res_clip == 0x1)
        uw_air = np.full((h, w), 99, dtype=np.int16)
        uw_air[uw_floor] = 0
        for r_uw in range(h - 2, max(0, eff_water_row) - 1, -1):
            open_r = ~uw_floor[r_uw]
            uw_air[r_uw, open_r] = np.minimum(uw_air[r_uw + 1, open_r] + 1, 99)
        deep_water = uw_air[eff_water_row:, :] > water_jump_cap
        if np.any(deep_water):
            up_cost[eff_water_row:, :] = np.where(
                deep_water, up_cost[eff_water_row:, :] + 200.0, up_cost[eff_water_row:, :]
            )

    # Breaching a bomb block from underneath means bomb-jumping into a ceiling: prefer
    # any open way around it (Red Tower: a 2-wide bomb block beside the real gap).
    # Also penalize fall_cost & horiz_cost on bomb ceilings over open air (open_below)
    # so reverse Dijkstra does not assign low dist values to the 0xF shelf tiles from
    # above and lure live_bfs_compass into hovering underneath them instead of the gap!
    if not caps.hyper_beam:
        overhead_bomb = (res_clip == 0xF) & breakable_mask & (~screw_mask)
        if np.any(overhead_bomb):
            up_cost = np.where(overhead_bomb, up_cost + 12.0, up_cost).astype(np.float32, copy=False)
            if h > 1:
                bomb_shelf = np.zeros((h, w), dtype=bool)
                bomb_shelf[:-1, :] = overhead_bomb[:-1, :] & (~solid_mask[1:, :]) & (res_clip[1:, :] != 0xF)
                if np.any(bomb_shelf):
                    fall_cost = np.where(bomb_shelf, fall_cost + 12.0, fall_cost).astype(np.float32, copy=False)
                    horiz_cost = np.where(bomb_shelf, horiz_cost + 12.0, horiz_cost).astype(np.float32, copy=False)
                    # Add gentle clearance cost below a bomb shelf so upward routes shift cleanly
                    # into the adjacent open gap instead of scraping the shelf corner (Red Tower).
                    under_shelf = np.zeros((h, w), dtype=bool)
                    for uk in (1, 2):
                        if h > uk:
                            under_shelf[uk:, :] |= bomb_shelf[:-uk, :]
                    up_cost = np.where(under_shelf, up_cost + 2.0, up_cost).astype(np.float32, copy=False)
                    horiz_cost = np.where(under_shelf, horiz_cost + 1.5, horiz_cost).astype(np.float32, copy=False)

    # Lateral clearance beside solid/0xF overhang lips: when climbing past a horizontal
    # ledge or bomb shelf over open air (Red Tower rows 74/65/56/38, WS Main Shaft row 80),
    # add a mild cost to the single air column immediately scraping the corner whenever the
    # next column over is open air, so upward routes stay centered past the overhang.
    # Exclude spikes (0xA, e.g. Noob Bridge) and suitless underwater rows (West Ocean).
    if h > 1 and w > 2:
        ceil_lip = np.zeros((h, w), dtype=bool)
        lip_block = (res_clip == 0x8) | (
            (res_clip == 0xF) & breakable_mask & (~screw_mask) & (not caps.hyper_beam)
        )
        ceil_lip[:-1, :] = lip_block[:-1, :] & (~lip_block[1:, :]) & traversable[1:, :]
        # Only need upward overhang-lip clearance on rows strictly below the goal (climbing up).
        ceil_lip[: min(h, ty + 1), :] = False
        if not caps.gravity and eff_water_row is not None and 0 <= eff_water_row < h:
            ceil_lip[eff_water_row:, :] = False
        if np.any(ceil_lip):
            lip_open = traversable & (~solid_mask) & (~lip_block) & (~crumble_mask)
            lip_adj = np.zeros((h, w), dtype=bool)
            lip_adj[:, 1:-1] |= ceil_lip[:, :-2] & lip_open[:, 1:-1] & lip_open[:, 2:]
            lip_adj[:, 1:-1] |= ceil_lip[:, 2:] & lip_open[:, 1:-1] & lip_open[:, :-2]
            # Only apply overhang-lip lateral clearance to mid-air shaft tiles (open air below),
            # never to grounded horizontal walkways or crumble bridges (e.g. Noob Bridge).
            lip_adj[:-1, :] &= (~solid_mask[1:, :]) & (res_clip[1:, :] != 0xB) & (res_clip[1:, :] != 0x1)
            lip_adj[-1, :] = False
            if np.any(lip_adj):
                up_cost = np.where(lip_adj, up_cost + 2.5, up_cost).astype(np.float32, copy=False)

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
        horiz_cost=horiz_cost,
        ceil_slope=ceil_slope,
        floor_slope=floor_slope,
        crumble_mask=crumble_mask,
        crumble_hext=(crumble_mask & (clip_arr == 0x5)),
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
        hazard_y_px=hazard_y_px,
        step_cost=up_cost,
        fall_cost=fall_cost,
        high_air_mask=high_air_mask,
        res_bts=res_bts,
        crumble_mask=crumble_mask,
        non_target_door=non_target_door_block,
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

    # If Samus stands on an open traversable tile whose dist_grid is inf, only check
    # immediate 4-neighbors so a disconnected pocket never jumps across a solid wall
    # to sample a reachable tile on the far side (e.g. Halfie Climb 0xD913).
    if bool(field.traversable[sy, sx]):
        best_d = float("inf")
        best_xy = (sx, sy)
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            nx, ny = sx + dx, sy + dy
            if 0 <= nx < field.width and 0 <= ny < field.height and bool(field.traversable[ny, nx]):
                cand = float(field.dist_grid[ny, nx])
                if cand < best_d:
                    best_d = cand
                    best_xy = (nx, ny)
        return best_d, best_xy[0], best_xy[1]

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

    # Lookahead must not cut a corner through an unbroken bomb block (step 0 keeps
    # the raw grid so a block that really is next on the route still steers into it).
    los_grid = field.traversable & (field.res_clip != 0xF)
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
            field.traversable if step == 0 else los_grid,
            cur_x,
            cur_y,
            px,
            py,
            ceil_slope=field.ceil_slope,
            floor_slope=field.floor_slope,
            high_air_mask=None if step == 0 else field.high_air_mask,
            crumble_mask=field.crumble_mask,
        ) and not (
            # A bomb block beside Samus clips her body on an upward diagonal.
            py < cur_y
            and px != cur_x
            and 0xF in field.res_clip[max(0, cur_y - 1) : cur_y + 1, cur_x + (1 if px > cur_x else -1)]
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
        # While falling (vdir == 2), prioritize threats still below Samus (dy >= 4)
        # over far-above enemies. During upward climbs (dir_y <= -0.35, e.g. Red Tower
        # Space Jump apex frames), prioritize imminent overhead/torso threats over below
        # enemies; during horizontal/downward flight (Colosseum, Wasteland), union both
        # pools so nearest-distance selection never shadows a closer threat below.
        cand_enemies = enemies
        if dir_y <= -0.35:
            imminent_overhead = [
                e for e in enemies
                if abs(int(e.x) - sx) <= 68 and -52 <= (int(e.y) - sy) <= 24
            ]
        else:
            imminent_overhead = [
                e for e in enemies
                if abs(int(e.x) - sx) <= 48 and -52 <= (int(e.y) - sy) <= 20
            ]
        if vdir == 2:
            below_enemies = [
                e for e in enemies
                if 4 <= (int(e.y) - sy) <= 160 and abs(int(e.x) - sx) <= 128
            ]
            if dir_y <= -0.35:
                if imminent_overhead:
                    cand_enemies = imminent_overhead
                elif below_enemies:
                    cand_enemies = below_enemies
            elif below_enemies:
                cand_enemies = below_enemies + imminent_overhead
        elif vdir == 1:
            above_enemies = [
                e for e in enemies
                if -120 <= (int(e.y) - sy) <= -4 and abs(int(e.x) - sx) <= 128
            ]
            if above_enemies:
                cand_enemies = above_enemies + imminent_overhead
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
            settle_act = idle
            if (
                int(st.room_id) == 0x9DC7
                and 90 <= int(st.samus_x) <= 166
                and int(st.samus_y) >= 660
                and int(st.vertical_direction) == 1
            ):
                # Spore Spawn bottom open-hatch arrival: keep holding RIGHT+B+A so Samus
                # rides the upward door arc cleanly onto solid right floor.
                settle_act = np.zeros(N_BUTTONS, dtype=np.int8)
                settle_act[BTN["Right"]] = 1
                settle_act[BTN["B"]] = 1
                settle_act[BTN["A"]] = 1
            for _ in range(2):
                _step_recorded(session, settle_act, recorded, "reactive_door_settle")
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
    prev_samus_y: int = -1
    ibj_phase: int = 0
    elev_morph_phase: int = 0
    pit_jump_active: bool = False
    latched_frames: int = 0
    morphed_bomb_frames: int = 0
    latch_start_hp: int = 0
    leech_cooldown: int = 0
    frozen_shoot_frames: int = 0
    frozen_shoot_cooldown: int = 0
    overhead_shoot_frames: int = 0
    overhead_shoot_cooldown: int = 0
    sj_enemy_hold_frames: int = 0
    sj_enemy_hold_cooldown: int = 0
    sj_enemy_hold_by: int = 9999
    last_supers: int = -1
    super_door_cooldown: int = 0
    shutter_bomb_cooldown: int = 0
    wj_kick_dir: int = 0
    wj_rel_ticks: int = 0
    wj_kick_cooldown: int = 0
    wj_wall_side: int = 0
    wj_away_ticks: int = 0
    wj_bonk_count: int = 0
    wj_bonk_best_y: int = 0
    wj_escape_dir: int = 0
    wj_escape_ticks: int = 0
    morph_unstuck_ticks: int = 0
    morph_unstuck_x: int = -1
    head_bonk_x: int = -1
    head_bonk_dir: int = 0
    head_bonk_ticks: int = 0
    wave_gate_cooldown: int = 0
    wave_gate_fired_ticks: int = 0
    piston_wait: bool = False
    oum_bait_phase: int = 0
    oum_bait_slot: int = -1
    oum_bait_dir: int = 0
    oum_corridor_y: int = 0
    oum_pit_x: int = 0
    oum_still_frames: int = 0
    oum_touch_frames: int = 0
    speed_runup_x: int = 0
    speed_charge_dir: int = 0
    speed_runup_y: int = -1
    grapple_break_ticks: int = 0
    grapple_latched: bool = False
    grapple_blk_xy: tuple[int, int] | None = None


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


_LEECH_ENEMY_IDS = frozenset({0xDD7F, 0xD93F, 0xD1BF})  # Metroid, Mochtroid, Beetom
_OUM_ENEMY_ID = 0xD37F  # Maridia Oum (invulnerable rolling shell; bait & retreat to clear corridor)
_CORRIDOR_BLOCKER_ENEMY_IDS = frozenset({0xE6FF, 0xE73F})  # Fune, Namihe (never shoot scenery platforms like 0xE7FF)
_SOLID_MASK_SKIP_ENEMIES = frozenset({0xF0FF, 0xD53F, _OUM_ENEMY_ID})  # Bowling Chozo statue, Rising Shutter, Oum
_BEAM_IMMUNE_FROZEN_IDS = frozenset({0xDD7F, 0xEB3F, 0xD3FF, 0xD43F, 0xD47F})  # Metroid, WS Work Robot, Rippers
_SCREW_IMMUNE_ENEMY_IDS = frozenset({0xD3FF, 0xD43F, 0xD47F, _OUM_ENEMY_ID})  # Solid Screw-Attack-immune flyers/shells (Rippers, Oums)


def _mask_solid_obstacle_enemies(
    env: Any,
    clip: np.ndarray,
    bts: np.ndarray | None,
    *,
    near_px: tuple[int, int] | None = None,
    max_dist_px: float = 112.0,
) -> np.ndarray:
    """Return a clip copy marking invulnerable solid corridor enemies (props & 0x8800 == 0x8800) solid.

    When ``near_px`` is given, only mask enemies within ``max_dist_px`` of Samus (used as a
    fallback when masking all solid enemies/one-way shutters would disconnect the room, e.g.
    X-Ray Scope Room 0xA2CE where the lower shutter blocks return while the upper shutter opens).
    """
    rbuf = np.asarray(env.get_ram(), dtype=np.uint8)
    h, w = clip.shape
    out: np.ndarray | None = None
    for slot in range(16):
        eb = 0x0F78 + slot * 0x40
        if eb + 0x16 > rbuf.size:
            break
        eid = int(rbuf[eb]) | (int(rbuf[eb + 1]) << 8)
        if eid == 0 or eid in _SOLID_MASK_SKIP_ENEMIES:
            continue
        props = int(rbuf[eb + 0x0E]) | (int(rbuf[eb + 0x0F]) << 8)
        if (props & 0x8800) != 0x8800:
            continue
        ehp = int(rbuf[eb + 0x14]) | (int(rbuf[eb + 0x15]) << 8)
        if ehp <= 0:
            continue
        ex = int(rbuf[eb + 2]) | (int(rbuf[eb + 3]) << 8)
        ey = int(rbuf[eb + 6]) | (int(rbuf[eb + 7]) << 8)
        xr = int(rbuf[eb + 0x0A]) | (int(rbuf[eb + 0x0B]) << 8)
        yr = int(rbuf[eb + 0x0C]) | (int(rbuf[eb + 0x0D]) << 8)
        if xr < 8 or yr < 8 or ex >= w * TILE_PX or ey >= h * TILE_PX:
            continue
        if near_px is not None and math.hypot(ex - near_px[0], ey - near_px[1]) > max_dist_px:
            continue
        if out is None:
            out = clip.copy()
        tx0 = max(0, (ex - xr) // TILE_PX)
        tx1 = min(w - 1, (ex + xr - 1) // TILE_PX)
        ty0 = max(0, (ey - yr) // TILE_PX)
        ty1 = min(h - 1, (ey + yr - 1) // TILE_PX)
        out[ty0 : ty1 + 1, tx0 : tx1 + 1] = 0x8
        # If a closed shutter / solid enemy fills a 2-3 tile corridor leaving <=1 open tile
        # above or below against solid terrain, mark that pinched gap solid too.
        if ty0 >= 2 and np.all(clip[ty0 - 2, tx0 : tx1 + 1] == 0x8):
            out[ty0 - 1, tx0 : tx1 + 1] = 0x8
        if ty1 + 2 < h and np.all(clip[ty1 + 2, tx0 : tx1 + 1] == 0x8):
            out[ty1 + 1, tx0 : tx1 + 1] = 0x8
    return clip if out is None else out


def _mask_unreachable_closed_gates(
    clip: np.ndarray,
    bts: np.ndarray | None,
    caps: pathfind.InventoryCaps,
    samus_px: tuple[int, int],
) -> np.ndarray:
    """Mask closed gate bodies (0xC:0x10) solid when their switch is on the far side
    and cannot be shot through the gate (e.g. Double Chamber 0xADAD n3->n1 without Wave)."""
    if bts is None or clip.size == 0 or bts.shape != clip.shape:
        return clip
    gate_ys, gate_xs = np.where((clip == 0xC) & (bts == 0x10))
    if gate_ys.size == 0:
        return clip
    h, w = clip.shape
    sx_t = max(0, min(w - 1, int(samus_px[0]) // TILE_PX))
    out: np.ndarray | None = None
    for gx in sorted({int(x) for x in gate_xs}):
        if sx_t == gx:
            continue
        col_ys = gate_ys[gate_xs == gx]
        y_lo = max(0, int(np.min(col_ys)) - 3)
        y_hi = min(h - 1, int(np.max(col_ys)) + 3)
        x_lo = max(0, gx - 2)
        x_hi = min(w - 1, gx + 2)
        sw_mask = (clip[y_lo : y_hi + 1, x_lo : x_hi + 1] == 0xC) & np.isin(
            bts[y_lo : y_hi + 1, x_lo : x_hi + 1], (0x46, 0x47, 0x4A, 0x4B)
        )
        sw_ys_l, sw_xs_l = np.where(sw_mask)
        if sw_ys_l.size == 0:
            continue
        reachable_sw = False
        for sy_o, sx_o in zip(sw_ys_l, sw_xs_l):
            sw_x = x_lo + int(sx_o)
            sw_bts = int(bts[y_lo + int(sy_o), sw_x])
            same_side = (sw_x - gx) * (sx_t - gx) > 0
            wave_through = caps.wave and sw_bts in (0x46, 0x47)
            if same_side or wave_through:
                reachable_sw = True
                break
        if not reachable_sw:
            if out is None:
                out = clip.copy()
            out[col_ys, gx] = 0x8
    return clip if out is None else out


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
    enemy_vx: float = 0.0,
    enemy_screw_immune: bool = False,
    frozen_enemy_rel_px: tuple[float, float] | None = None,
    leech_enemy_rel_px: tuple[float, float] | None = None,
    leech_filter_active: bool = False,
    solid_killable_rel_px: tuple[float, float] | None = None,
    shutter_blocker_rel_px: tuple[float, float] | None = None,
    shutter_moving: bool = False,
    shaft_piston_px: tuple[int, int] | None = None,
    oum_enemies: tuple[tuple[int, int, int, int], ...] = (),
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
    # Samus can only crouch (mtype=5) or wall-pin (mtype=15, e.g. pose 0x3D) on solid ground;
    # landing crouched/pinned can leave stale vertical_direction == 2.
    grounded = (
        int(state.vertical_direction) == 0
        or crouched
        or int(state.movement_type) in (_RUNNING_MTYPE, _WALL_PINNED_MTYPE)
    )
    vx_zero = abs(int(state.velocity_x)) == 0 and abs(int(state.momentum_x)) == 0
    vy_zero = abs(int(state.velocity_y)) == 0

    prev_sx = ov.prev_samus_x
    prev_sy = ov.prev_samus_y
    same_x_prev = sx == prev_sx
    same_y_prev = sy == prev_sy
    if grounded and same_x_prev:
        ov.gnd_still_frames += 1
    else:
        ov.gnd_still_frames = 0
    if grounded:
        ov.wj_kick_dir = 0
        ov.wj_rel_ticks = 0
        ov.wj_kick_cooldown = 0
        ov.wj_wall_side = 0
        ov.wj_away_ticks = 0
        ov.wj_bonk_count = 0
        ov.wj_bonk_best_y = 0
        ov.wj_escape_dir = 0
        ov.wj_escape_ticks = 0
    else:
        if ov.wj_kick_cooldown > 0:
            ov.wj_kick_cooldown -= 1
        if ov.wj_away_ticks > 0:
            ov.wj_away_ticks -= 1
        if ov.wj_escape_ticks > 0:
            ov.wj_escape_ticks -= 1
    if ov.head_bonk_ticks > 0:
        if abs(sx - ov.head_bonk_x) >= 24:
            ov.head_bonk_ticks = 0
        else:
            ov.head_bonk_ticks -= 1
    if ov.morph_unstuck_ticks > 0:
        if not morphed or abs(sx - ov.morph_unstuck_x) >= 8:
            ov.morph_unstuck_ticks = 0
        else:
            ov.morph_unstuck_ticks -= 1
    ov.prev_samus_x = sx
    ov.prev_samus_y = sy

    # Local terrain queries for Space Jump gating and mid-room 0xC shot blocks.
    has_field = field is not None and field.width > 0 and field.height > 0
    water_y = field.water_y_px if has_field and field is not None else None
    hazard_y = field.hazard_y_px if has_field and field is not None else None
    in_suitless_water = (not caps.gravity) and (water_y is not None) and (sy >= water_y)
    near_suitless_water = (
        (not caps.gravity)
        and (water_y is not None)
        and (sy < water_y)
        and (target_px[1] < water_y or (abs(dx_t) > 160 and dir_y < 0.35))
        and (sy >= water_y - 112)
    )
    in_hazard_liquid = (hazard_y is not None) and ((sy + (12 if morphed else 20)) >= hazard_y)
    near_hazard_liquid = (
        (hazard_y is not None)
        and (sy < hazard_y)
        and (target_px[1] < hazard_y)
        and (sy >= hazard_y - 96)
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
    spike_ahead_above = False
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
    shin_shot_ahead = False
    in_narrow_pit = False
    in_quicksand = False
    low_tunnel_ahead = False
    elev_tunnel_ty: int | None = None
    elev_tunnel_step_x = 0
    elev_tunnel_needs_shot = False
    super_block_blk: tuple[int, int] | None = None
    bomb_target_blk: tuple[int, int] | None = None
    bomb_target_needs_pb = False
    step_x = 1 if dir_x > 0.12 else (-1 if dir_x < -0.12 else 0)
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
            (
                (_tile_solid(bx - 1, by) or _tile_solid(bx - 1, by + 1))
                and (_tile_solid(bx + 1, by) or _tile_solid(bx + 1, by + 1))
            )
            or (
                by >= 1
                and _tile_solid(bx - 1, by - 1)
                and _tile_solid(bx + 1, by - 1)
                and not _tile_solid(bx, by - 1)
            )
        )
        want_sink_quicksand = (
            goal_kind == "door"
            and dir_y >= 0.40
            and target_px[1] > sy + 16
            and (
                abs(dx_t) <= 80
                or (
                    by + 1 < fh
                    and float(field.dist_grid[by + 1, bx]) < float(field.dist_grid[by, bx])
                )
            )
        )
        in_quicksand = (
            (not want_sink_quicksand)
            and field.res_bts is not None
            and any(
                0 <= by + qk < fh
                and int(field.res_clip[by + qk, bx]) == 0x3
                and 0x80 <= int(field.res_bts[by + qk, bx]) <= 0x85
                for qk in ((0,) if morphed else (-1, 0, 1, 2))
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
                    for yy in range(by, min(fh, by + 5)):
                        if yy > by and _tile_floor(bx, yy):
                            break
                        if not _tile_solid(ax, yy) and bool(field.traversable[yy, ax]):
                            d_b = float(field.dist_grid[yy, ax])
                            if d_b < best_below:
                                best_below = d_b
                    straight_up_open = (
                        dir_y <= -0.80
                        and abs(dir_x) <= 0.25
                        and by >= 2
                        and not _tile_solid(bx, by - 1)
                        and not _tile_solid(bx, by - 2)
                        and not bool(field.ceil_slope[by - 1, bx])
                        and not bool(field.ceil_slope[by - 2, bx])
                        and float(field.dist_grid[by - 1, bx]) < float(field.dist_grid[by, bx])
                    )
                    if math.isfinite(best_below) and not straight_up_open and (
                        not math.isfinite(best_above)
                        or (best_below <= best_above - 0.5 and dir_y >= -0.25)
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
                        (dir_y > -0.25 and abs(dir_y) < (0.85 if in_suitless_water else 0.65))
                        or (can_space_jump and not grounded and abs(dir_x) >= 0.15)
                        or bool(upcoming_req & pathfind._REQ_MORPH)
                        or ov.elev_morph_phase > 0
                    )
                ):
                    cur_d = float(field.dist_grid[by, bx])
                    # Elevated 1-tile-tall morph tunnel mouth (floor at ax is 1 tile higher than floor at bx,
                    # e.g. West Ocean y=91 C01 tunnel above y=93 floor) OR a Space-Jump ceiling-pinched
                    # 1-tile lip gap (solid directly above bx at cand_ty-1 and solid below ax at cand_ty+1,
                    # e.g. Crab Hole n2->n4). Check by+1 too while rising above mouth!
                    ax2 = ax + step_x
                    for cand_ty in (by, by + 1, by - 1):
                        if not (1 <= cand_ty < fh - 2):
                            continue
                        staggered_mouth = (
                            0 <= ax2 < fw
                            and not _tile_solid(ax2, cand_ty)
                            and bool(field.traversable[cand_ty, ax2])
                            and _tile_solid(ax2, cand_ty - 1)
                            and _tile_solid(ax2, cand_ty + 1)
                        )
                        ceiling_pinched_slot = (
                            can_space_jump
                            and not grounded
                            and _tile_solid(bx, cand_ty - 1)
                            and _tile_solid(ax, cand_ty + 1)
                            and not _tile_solid(bx, cand_ty + 1)
                            and float(field.dist_grid[cand_ty, ax]) < cur_d - 2.0
                        )
                        if (
                            not _tile_solid(ax, cand_ty)
                            and bool(field.traversable[cand_ty, ax])
                            and (
                                (
                                    _tile_solid(ax, cand_ty - 1)
                                    and (_tile_solid(ax, cand_ty + 1) or staggered_mouth)
                                    and (
                                        (dir_y > -0.25 and abs(dir_y) < (0.85 if in_suitless_water else 0.65))
                                        or bool(upcoming_req & pathfind._REQ_MORPH)
                                        or ov.elev_morph_phase > 0
                                    )
                                )
                                or ceiling_pinched_slot
                            )
                            and not _tile_solid(bx, cand_ty + 1)
                            and (
                                _tile_floor(bx, cand_ty + 2)
                                or (
                                    cand_ty + 3 < fh
                                    and not _tile_solid(bx, cand_ty + 2)
                                    and (
                                        _tile_floor(bx, cand_ty + 3)
                                        or (staggered_mouth and _tile_floor(ax, cand_ty + 3))
                                    )
                                )
                                or (
                                    not grounded
                                    and (
                                        ov.elev_morph_phase > 0
                                        or (
                                            int(state.movement_type) in (2, _SPIN_JUMP_MTYPE, _WALL_JUMP_MTYPE, 23)
                                            and (
                                                int(state.vertical_direction) == 1
                                                or (
                                                    int(state.vertical_direction) == 2
                                                    and int(state.velocity_y) <= (2 if can_space_jump else 1)
                                                )
                                            )
                                            and sy <= cand_ty * TILE_PX + (
                                                36
                                                if (
                                                    can_space_jump
                                                    and cand_ty >= 1
                                                    and _tile_solid(bx, cand_ty - 1)
                                                    and not _tile_solid(ax, cand_ty - 1)
                                                    and _tile_solid(ax, cand_ty + 1)
                                                )
                                                else (
                                                    28
                                                    if (
                                                        cand_ty >= 1
                                                        and (
                                                            _tile_solid(bx, cand_ty - 1)
                                                            or bool(field.ceil_slope[cand_ty - 1, bx])
                                                        )
                                                    )
                                                    else 16
                                                )
                                            )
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
                                (
                                    _tile_solid(ax, by - 1)
                                    and (
                                        grounded
                                        or _tile_floor(ax, by + 1)
                                        or (by + 2 < fh and _tile_floor(ax, by + 2))
                                    )
                                )
                                or (_tile_solid(ax, by - 2) and _tile_floor(ax, by + 1))
                                # Intact Super block over a 2-tile gap: morph under it
                                # rather than spend another Super (Warehouse Entrance).
                                or (
                                    field.res_bts is not None
                                    and by >= 1
                                    and int(field.res_clip[by - 1, ax]) == 0xC
                                    and int(field.res_bts[by - 1, ax]) in (0x0A, 0x0B)
                                    and by + 2 < fh
                                    and not _tile_solid(ax, by + 1)
                                    and _tile_floor(ax, by + 2)
                                )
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
            and not _tile_solid(bx, by - 1)
            and bool(field.traversable[by - 1, bx])
            and float(field.dist_grid[by - 1, bx]) < float(field.dist_grid[by, bx]) + 0.5
            and (
                (
                    (grounded or not can_space_jump)
                    and _tile_solid(bx - 1, by)
                    and _tile_solid(bx + 1, by)
                    and _tile_solid(bx, by - 2)
                )
                or (
                    grounded
                    and _tile_solid(bx - 1, by - 1)
                    and _tile_solid(bx + 1, by - 1)
                    and (by - 2 >= 0 and _tile_solid(bx - 1, by - 2) and _tile_solid(bx + 1, by - 2))
                )
            )
        ):
            # Standing/airborne at the foot of a 1-tile-wide upward chimney:
            # morph so IBJ chimney_climb carries Samus cleanly up the 1-tile shaft.
            low_tunnel_ahead = True
        if (
            not low_tunnel_ahead
            and grounded
            and not morphed
            and caps.morph
            and dir_y > 0.3
            and by + 2 < fh
        ):
            cur_d_j = float(field.dist_grid[by, bx])
            if _tile_floor(bx, by + 2):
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
            if not low_tunnel_ahead:
                # 1-tile-wide downward pit flanked by solid tiles (standing Samus straddles the lip;
                # morphing drops cleanly into the 1-tile shaft, e.g. X-Ray Scope / Parlor / Pit Room).
                # Use foot row (sy + 21) // 16 so crouching (+5px sy shift) keeps seeing the same pit row!
                pit_y = min(fh - 1, (sy + 21) // TILE_PX)
                for pit_d in (0, step_x) if step_x != 0 else (0, -1, 1):
                    px_p = bx + pit_d
                    if (
                        1 <= px_p < fw - 1
                        and not _tile_solid(px_p, pit_y)
                        and bool(field.traversable[pit_y, px_p])
                        and _tile_solid(px_p - 1, pit_y)
                        and _tile_solid(px_p + 1, pit_y)
                        and float(field.dist_grid[pit_y, px_p]) < cur_d_j
                    ):
                        low_tunnel_ahead = True
                        break
        def _is_crumble_tile(tx_c: int, ty_c: int) -> bool:
            if not (0 <= tx_c < fw and 0 <= ty_c < fh):
                return False
            if field.crumble_mask is not None:
                return bool(field.crumble_mask[ty_c, tx_c])
            return int(field.res_clip[ty_c, tx_c]) == 0xB

        foot_y_c = min(fh - 1, (sy + (12 if morphed else 21)) // TILE_PX)
        crumble_ahead = (
            step_x != 0
            and dir_y < 0.35
            and any(
                0 <= cy_c < fh
                and (
                    _is_crumble_tile(bx, cy_c)
                    or (0 <= bx + step_x < fw and _is_crumble_tile(bx + step_x, cy_c))
                )
                for cy_c in (foot_y_c, by + 1)
            )
        )

        # Top of a vertical chimney capped by a 1-tile horizontal morph tunnel
        # (compass points straight up so step_x may be 0; check both left and right exits).
        if (
            elev_tunnel_ty is None
            and caps.morph
            and not morphed
            and not near_elevator_pad
            and not grounded
            and bool(upcoming_req & pathfind._REQ_MORPH)
            and by >= 2
            and (
                ov.elev_morph_phase > 0
                or (
                    int(state.movement_type) in (2, _SPIN_JUMP_MTYPE, _WALL_JUMP_MTYPE, 23)
                    and int(state.vertical_direction) == 1
                )
            )
        ):
            cur_d_top = float(field.dist_grid[by, bx])
            for cand_ty in (by - 1, by, by - 2):
                if not (1 <= cand_ty < fh - 1) or _tile_solid(bx, cand_ty):
                    continue
                max_elev_sy = cand_ty * TILE_PX + (28 if _tile_solid(bx, cand_ty - 1) else 16)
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
                        # If the floor-row Super block is already broken and Samus has Morph,
                        # roll through that 1-tile floor opening instead of spending a 2nd Super
                        # on the intact block directly above it (Warehouse Entrance).
                        floor_sb_y = max(0, foot_by_sb - 1)
                        if (
                            caps.morph
                            and yy < floor_sb_y
                            and _tile_floor(xx, foot_by_sb)
                            and not _tile_solid(xx, floor_sb_y)
                            and int(field.res_clip[floor_sb_y, xx]) != 0xC
                        ):
                            continue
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

        shot_above_weapon = _WEAPON_BEAM
        shot_above_yy = -1
        if dir_y < -0.3:
            norm_lock_sa = (lock_color or "").strip().lower() or None
            deep_air_below_sa = not any(
                _tile_floor(bx, by + fk) for fk in range(1, 10)
            )
            for ddy in (1, 2, 3, 4, 5):
                yy = by - ddy
                if yy < 0 or _tile_solid(bx, yy):
                    break
                if (
                    field.res_clip[yy, bx] == 0xC
                    and bool(field.traversable[yy, bx])
                    and (int(field.req_mask[yy, bx]) & pathfind._REQ_SHOOT)
                ):
                    # Over open air while Space-Jumping, wait until very close below (<=2 tiles,
                    # or 3-4 tiles on a fresh vy>=4 upswing) before breaking spin jump to shoot
                    # overhead blocks (e.g. Red Tower row 10 CC), and over a deep shaft with no
                    # floor below require vy>=4 so upward momentum carries Samus through the
                    # opening onto the upper floor instead of plummeting down the shaft!
                    if (
                        caps.space_jump
                        and int(state.movement_type) == _SPIN_JUMP_MTYPE
                        and not floor_close_below
                        and (
                            int(state.vertical_direction) != 1
                            or ddy > 4
                            or (ddy >= 3 and int(state.velocity_y) < 4)
                            or (deep_air_below_sa and int(state.velocity_y) < 4)
                        )
                    ):
                        break
                    shot_above = True
                    shot_above_yy = yy
                    # Ceiling locked door cap (e.g. Forgotten Highway Elevator red ceiling hatch):
                    # use the door lock's required weapon (Missile/Super) instead of Beam!
                    is_ceil_ammo_cap = (
                        goal_kind == "door"
                        and norm_lock_sa in _AMMO_LOCK_COLORS
                        and dist_px <= 112.0
                        and abs(dx_t) <= 44
                        and dy_t < -16
                        and (field.res_bts is None or int(field.res_bts[yy, bx]) >= 0x40)
                    )
                    if is_ceil_ammo_cap:
                        want_sa_w = _desired_door_weapon(norm_lock_sa, state)
                        if want_sa_w in (_WEAPON_MISSILE, _WEAPON_SUPER):
                            shot_above_weapon = want_sa_w
                    break

        want_shot_below_item = (
            goal_kind == "item"
            and dist_px <= 28.0
            and dy_t >= 4
            and int(state.movement_type) != _SPIN_JUMP_MTYPE
        )
        if dir_y > 0.3 or want_shot_below_item:
            foot_by_s = min(fh - 1, (sy + (12 if morphed else 24)) // TILE_PX)
            for yy in range(foot_by_s, min(fh, foot_by_s + 2)):
                if _tile_solid(bx, yy):
                    break
                if (
                    field.res_clip[yy, bx] == 0xC
                    or (want_shot_below_item and field.res_clip[yy, bx] == 0xB)
                ) and bool(field.traversable[yy, bx]):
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

        # Floor/shin-level 0xC shot block (e.g. Botwoon Hallway (15, 5)): when grounded and
        # facing a 1-tile shot block directly below standing gun height while head/torso space
        # above it is clear, crouch and shoot horizontally so standing shots don't sail over it.
        if grounded and not morphed and step_x != 0:
            shin_y = by if crouched else min(fh - 1, (sy + 14) // TILE_PX)
            shin_x = bx + step_x
            if (
                0 <= shin_x < fw
                and (crouched or shin_y > gun_by)
                and field.res_clip[shin_y, shin_x] == 0xC
                and bool(field.traversable[shin_y, shin_x])
                and (int(field.req_mask[shin_y, shin_x]) & pathfind._REQ_SHOOT)
                and (
                    shin_y == 0
                    or (
                        not _tile_solid(shin_x, shin_y - 1)
                        and field.res_clip[shin_y - 1, shin_x] != 0xC
                    )
                )
            ):
                shin_shot_ahead = True

        norm_lock_bp = (lock_color or "").strip().lower() or None
        pb_reserve = 1 if (goal_kind == "door" and norm_lock_bp == "yellow" and caps.bombs) else 0
        has_pb_ammo = caps.power_bombs and int(state.power_bombs) > 0
        can_spend_pb_on_bomb = caps.power_bombs and int(state.power_bombs) > pb_reserve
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
        if grounded and int(state.pose) not in (0x37, 0x38, 0x3D, 0x3E):
            safe_floor_by = min(fh - 1, (sy + (12 if morphed else 24)) // TILE_PX)
        else:
            for fk in range(1, 14):
                fy = by + fk
                if fy >= fh:
                    break
                if _tile_floor(bx, fy):
                    if int(field.res_clip[fy, bx]) != 0xA and not (
                        hazard_y is not None and fy * TILE_PX >= hazard_y
                    ):
                        safe_floor_by = fy
                    break
        cur_d_bp = float(field.dist_grid[by, bx])
        if (
            caps.morph
            and (caps.bombs or has_pb_ammo)
            and (
                (upcoming_req & (pathfind._REQ_BOMB | pathfind._REQ_PB))
                or direct_horiz_bp
                or (has_pb_ammo and safe_floor_by is not None and dir_y < -0.5)
                or (has_pb_ammo and (ov.bomb_morph_phase > 0 or int(state.pose) in (0x37, 0x38)))
            )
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
            midair_pb_committing = (
                ov.bomb_morph_phase > 0
                or crouched
                or int(state.pose) in (0x35, 0x36, 0x37, 0x38, 0x3D, 0x3E)
            )
            pb_scan_dirs = (
                (-1, 1)
                if (midair_pb_committing and has_pb_ammo)
                else ((step_x,) if step_x != 0 else ((-1, 1) if (has_pb_ammo and dir_y < -0.5) else ()))
            )
            if pb_scan_dirs and (
                at_floor
                or aerial_bomb_wall
                or (
                    has_pb_ammo
                    and (
                        safe_floor_by is not None
                        or ((step_x != 0 or morphed) and (hazard_y is not None or can_space_jump))
                    )
                )
            ):
                ddx_range = (1, 2) if aerial_bomb_wall else ((1, 2, 3, 4, 5) if has_pb_ammo else (1, 2, 3))
                ddy_range = (
                    (0, -1, -2, -3, -4, -5, 1)
                    if has_pb_ammo
                    else ((0, 1) if aerial_bomb_wall else (0, -1, 1))
                )
                for pdir in pb_scan_dirs:
                    for ddx in ddx_range:
                        for ddy in ddy_range:
                            cand_offsets.append((pdir * ddx, ddy))
            if (dir_y > 0.2 or (grounded and by + 1 < fh and int(field.res_clip[by + 1, bx]) == 0xF)) and (morphed or grounded):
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
                is_pb_only_blk = bool(rm_b & pathfind._REQ_PB) and not bool(rm_b & pathfind._REQ_BOMB)
                pb_ok_blk = has_pb_ammo if is_pb_only_blk else can_spend_pb_on_bomb
                wall_at_floor_bombable = (
                    caps.bombs
                    and safe_floor_by is not None
                    and 0 <= safe_floor_by - 1 < fh
                    and int(field.res_clip[safe_floor_by - 1, xx]) == 0xF
                    and bool(int(field.req_mask[safe_floor_by - 1, xx]) & pathfind._REQ_BOMB)
                    and not (hazard_y is not None and safe_floor_by * TILE_PX >= hazard_y - 16)
                )
                elevated_pb_wall = (
                    ddx != 0
                    and pb_ok_blk
                    and not wall_at_floor_bombable
                    and (
                        (
                            safe_floor_by is not None
                            and (safe_floor_by - yy) >= 2
                            and (safe_floor_by - yy) <= 8
                            and abs(ddx) <= 5
                            and (
                                grounded
                                or abs(ddx) <= 2
                                or abs(dir_x) >= 0.40
                                or (
                                    can_space_jump
                                    and not (
                                        abs(ddx) >= 4
                                        and yy < by
                                        and yy + 1 < fh
                                        and _tile_solid(xx, yy + 1)
                                    )
                                )
                            )
                        )
                        or (
                            (
                                safe_floor_by is None
                                or (safe_floor_by - yy) > 8
                                or in_hazard_liquid
                                or near_hazard_liquid
                            )
                            and ((not grounded) or int(state.pose) in (0x37, 0x38, 0x3D, 0x3E))
                            and (
                                (
                                    (in_hazard_liquid or near_hazard_liquid)
                                    and abs(dir_x) >= 0.45
                                    and abs(dir_y) < 0.50
                                )
                                or (
                                    can_space_jump
                                    and (
                                        morphed
                                        or midair_pb_committing
                                        or (abs(dir_x) >= 0.65 and abs(dir_y) <= 0.50)
                                    )
                                    and ddy <= 0
                                    and not any(
                                        0 <= by + fk_sp < fh
                                        and int(field.res_clip[by + fk_sp, bx]) == 0xA
                                        for fk_sp in (1, 2, 3, 4)
                                    )
                                )
                            )
                            and abs(ddx) <= 2
                            and abs(ddy) <= (5 if (morphed or midair_pb_committing) else 2)
                        )
                    )
                    and float(field.dist_grid[yy, xx]) < cur_d_bp
                )
                if ddx != 0 and not elevated_pb_wall and abs((yy * TILE_PX + 8) - sy) > (40 if morphed else 28):
                    continue
                foot_by = min(fh - 1, (sy + (12 if morphed else 24)) // TILE_PX)
                on_floor_or_breakable = grounded and (
                    _tile_floor(bx, foot_by)
                    or int(field.res_clip[foot_by, bx]) in (0xC, 0xF)
                    or (by + 1 < fh and int(field.res_clip[by + 1, bx]) in (0xC, 0xF))
                )
                if ddx != 0 and not morphed and not elevated_pb_wall and not on_floor_or_breakable:
                    if not (aerial_bomb_wall and (pb_ok_blk or (safe_floor_by is not None and (safe_floor_by - yy) <= 4))):
                        continue
                # Require horizontal proximity when standing so we walk up to the tunnel mouth first.
                if ddx != 0 and abs(ddx) > 2 and not morphed and not elevated_pb_wall:
                    continue
                # If a 0xF bomb barrier lies inside/touching Acid (e.g. Gauntlet E-Tank Room),
                # clear all blocks in one Power Bomb from the dry ledge instead of bombing in Acid.
                bomb_in_hazard = (
                    pb_ok_blk
                    and hazard_y is not None
                    and ((yy + 1) * TILE_PX >= hazard_y - 16)
                    and sy <= hazard_y + 4
                )
                d_b = math.hypot((xx * TILE_PX + 8) - sx, (yy * TILE_PX + 8) - sy)
                if d_b < best_bdist:
                    best_bdist = d_b
                    bomb_target_blk = (xx, yy)
                    bomb_target_needs_pb = elevated_pb_wall or bomb_in_hazard or is_pb_only_blk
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
                    and (by - yy) <= (
                        8
                        if (
                            morphed
                            or ov.bomb_morph_phase > 0
                            or crouched
                            or int(state.pose) in (0x35, 0x36, 0x37, 0x38, 0x3D, 0x3E)
                        )
                        else 2
                    )
                    and abs(dir_x) <= 0.55
                )
                if not (floor_in_pb_range or midair_in_pb_range):
                    continue
                for ddx in (0, -1, 1, -2, 2):
                    xx = bx + ddx
                    if not (0 <= xx < fw):
                        continue
                    rm_o = int(field.req_mask[yy, xx])
                    is_pb_only_o = bool(rm_o & pathfind._REQ_PB) and not bool(rm_o & pathfind._REQ_BOMB)
                    if (
                        (rm_o & (pathfind._REQ_PB | pathfind._REQ_BOMB))
                        and int(field.res_clip[yy, xx]) in (0xC, 0xF)
                        and (is_pb_only_o or can_spend_pb_on_bomb)
                        and (
                            is_pb_only_o
                            or (
                                float(field.dist_grid[yy, xx])
                                + (
                                    float(field.step_cost[yy, xx])
                                    if field.step_cost is not None
                                    else 1.0
                                )
                                <= cur_d_bp + 0.5
                            )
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
    leech_cand = leech_enemy_rel_px if leech_filter_active else enemy_rel_px
    if (
        ov.leech_cooldown == 0
        and leech_cand is not None
        and abs(leech_cand[0]) <= 16.0
        and abs(leech_cand[1]) <= 20.0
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

    # 1c. Toggleable solid shutter directly blocking path (0xD53F, e.g. X-Ray Scope Room):
    # lay a Morph Bomb (or PB without Bombs) or shoot it to cycle the shutter open, then proceed.
    if ov.shutter_bomb_cooldown > 0:
        ov.shutter_bomb_cooldown -= 1
    if (
        shutter_blocker_rel_px is not None
        and not near_elevator_pad
        and step_x != 0
        and (shutter_blocker_rel_px[0] * step_x > 0.0)
        and abs(shutter_blocker_rel_px[0]) <= 28.0
    ):
        ov.bomb_active = True
        if morphed:
            action[BTN["Up"]] = 0
            action[BTN["Down"]] = 0
            action[BTN["A"]] = 0
            action[BTN["B"]] = 0
            if shutter_moving:
                action[BTN["X"]] = 0
                action[BTN["Right"]] = 1 if step_x > 0 else 0
                action[BTN["Left"]] = 1 if step_x < 0 else 0
            elif caps.bombs:
                if int(state.selected_item) != _WEAPON_BEAM:
                    _apply_weapon_select_step(action, int(state.selected_item), _WEAPON_BEAM, ov)
                elif ov.shutter_bomb_cooldown == 0:
                    action[BTN["X"]] = 1
                    ov.shutter_bomb_cooldown = 90
            elif caps.power_bombs and int(state.power_bombs) > 0 and ov.pb_wait_frames == 0:
                switching_sh = _apply_weapon_select_step(
                    action, int(state.selected_item), _WEAPON_POWER_BOMB, ov
                )
                if not switching_sh:
                    action[BTN["X"]] = 1
                    ov.pb_wait_frames = 140
            return action
        elif shutter_moving:
            action[BTN["X"]] = 0
            action[BTN["Right"]] = 1 if step_x > 0 else 0
            action[BTN["Left"]] = 1 if step_x < 0 else 0
        else:
            want_r_sh = shutter_blocker_rel_px[0] >= 0.0
            facing_sh = (want_r_sh and int(state.facing) == ram.FACING_RIGHT) or (
                (not want_r_sh) and int(state.facing) == ram.FACING_LEFT
            )
            action[BTN["Up"]] = 0
            action[BTN["Down"]] = 0
            action[BTN["A"]] = 0
            action[BTN["B"]] = 0
            if not facing_sh:
                action[BTN["Right"]] = 1 if want_r_sh else 0
                action[BTN["Left"]] = 0 if want_r_sh else 1
                action[BTN["X"]] = 0
            elif int(state.selected_item) != _WEAPON_BEAM:
                action[BTN["Left"]] = 0
                action[BTN["Right"]] = 0
                _apply_weapon_select_step(action, int(state.selected_item), _WEAPON_BEAM, ov)
            else:
                action[BTN["Left"]] = 0
                action[BTN["Right"]] = 0
                action[BTN["X"]] = 1 if (step_idx % 8 < 2) else 0
            return action

    # 1d. Invulnerable rolling corridor enemy (Oum 0xD37F, e.g. Halfie Climb Room):
    # approach gently to wake a stationary Oum in a low-ceiling corridor, then retreat
    # into the nearest drop pit behind Samus until the Oum bounces and rolls away (0 dmg).
    if oum_enemies and has_field and not near_elevator_pad:
        oum_by_slot = {slot_o: (ex_o, ey_o, vx_o) for slot_o, ex_o, ey_o, vx_o in oum_enemies}

        def _apply_oum_retreat() -> np.ndarray:
            action[:] = 0
            if sy >= ov.oum_corridor_y + 36:
                if (
                    enemy_rel_px is not None
                    and abs(enemy_rel_px[0]) <= 56.0
                    and abs(enemy_rel_px[1]) <= 40.0
                ):
                    # Dodge/hop over any enemy (e.g. previously-dropped Oum or floor enemy)
                    # approaching Samus on the pit floor instead of standing frozen taking hits.
                    # If backing away is blocked by any solid/intact wall (including 0xC shot
                    # walls), hop high OVER the enemy instead!
                    dodge_d = -1 if enemy_rel_px[0] >= 0.0 else 1
                    wall_block_d = (
                        not (0 <= bx + dodge_d < fw)
                        or _tile_solid(bx + dodge_d, by)
                        or int(field.res_clip[by, bx + dodge_d]) in (0x8, 0xA, 0xC, 0xE, 0xF)
                        or (
                            by > 0
                            and (
                                _tile_solid(bx + dodge_d, by - 1)
                                or int(field.res_clip[by - 1, bx + dodge_d]) in (0x8, 0xA, 0xC, 0xE, 0xF)
                            )
                        )
                    )
                    if wall_block_d or abs(enemy_rel_px[1]) <= 24.0:
                        if wall_block_d:
                            dodge_d = -dodge_d
                        action[BTN["Right"]] = 1 if dodge_d > 0 else 0
                        action[BTN["Left"]] = 1 if dodge_d < 0 else 0
                        action[BTN["B"]] = 1
                        if can_space_jump and int(state.movement_type) in (_SPIN_JUMP_MTYPE, _WALL_JUMP_MTYPE):
                            action[BTN["A"]] = (
                                1
                                if space_jump_want_a(
                                    state,
                                    ov.prev_a_held,
                                    fall_speed=1 if wall_block_d else 2,
                                    cut_vy=2 if wall_block_d else 5,
                                )
                                else 0
                            )
                        else:
                            action[BTN["A"]] = 1 if (not grounded or not ov.prev_a_held) else 0
                return action
            dx_pit = ov.oum_pit_x - sx
            if morphed:
                if abs(dx_pit) > 2:
                    action[BTN["Right"]] = 1 if dx_pit > 0 else 0
                    action[BTN["Left"]] = 1 if dx_pit < 0 else 0
                return action
            if crouched:
                action[BTN["Up"]] = 0 if ov.prev_up_held else 1
                return action
            if abs(dx_pit) <= 12:
                # Align cleanly inside a 1-tile pit lip (x=503..504 for tile 31) so Samus drops straight down.
                if grounded and ov.gnd_still_frames >= 6 and caps.morph and abs(dx_pit) <= 10:
                    action[BTN["Down"]] = 1 if (step_idx % 4 < 2) else 0
                elif sx > ov.oum_pit_x:
                    action[BTN["Left"]] = 1
                elif sx < ov.oum_pit_x - 1:
                    action[BTN["Right"]] = 1
                return action
            action[BTN["Right"]] = 1 if dx_pit > 0 else 0
            action[BTN["Left"]] = 1 if dx_pit < 0 else 0
            action[BTN["B"]] = 1
            return action

        if ov.oum_bait_phase > 0:
            tracked = oum_by_slot.get(ov.oum_bait_slot)
            if tracked is None:
                ov.oum_bait_phase = 0
                ov.oum_bait_slot = -1
            else:
                tex, tey, tvx = tracked
                if tvx == 0:
                    ov.oum_still_frames += 1
                else:
                    ov.oum_still_frames = 0
                cleared = (
                    abs(tey - ov.oum_corridor_y) > 24
                    or (
                        tvx * ov.oum_bait_dir > 0
                        and (tex - ov.oum_pit_x) * ov.oum_bait_dir >= 28
                    )
                    or ov.oum_still_frames >= 160
                )
                if cleared:
                    ov.oum_bait_phase = 0
                    ov.oum_bait_slot = -1
                    ov.oum_still_frames = 0
                    ov.oum_touch_frames = 0
                else:
                    return _apply_oum_retreat()

        if ov.oum_bait_phase == 0 and step_x != 0 and abs(dir_y) < 0.45:
            best_oum: tuple[int, int, int, int] | None = None
            best_oum_dx = 60
            for slot_o, ex_o, ey_o, vx_o in oum_enemies:
                rel_o = (ex_o - sx) * step_x
                if not (0 < rel_o <= best_oum_dx) or abs(ey_o - sy) > 32:
                    continue
                ox_t = max(0, min(fw - 1, ex_o // TILE_PX))
                top_y = max(0, (ey_o - 16) // TILE_PX)
                if top_y >= 2 and _tile_solid(ox_t, top_y - 2):
                    best_oum_dx = rel_o
                    best_oum = (slot_o, ex_o, ey_o, vx_o)
            if best_oum is not None:
                slot_o, ex_o, ey_o, vx_o = best_oum
                floor_y_o = min(fh - 1, (ey_o + 16) // TILE_PX)
                pit_tx_o: int | None = None
                for k_pit in range(1, 42):
                    cand_tx = bx - step_x * k_pit
                    if not (0 <= cand_tx < fw):
                        break
                    if _tile_solid(cand_tx, max(0, floor_y_o - 1)):
                        break
                    if not _tile_floor(cand_tx, floor_y_o):
                        pit_tx_o = cand_tx
                        break
                if vx_o == 0 and best_oum_dx <= 25 and pit_tx_o is not None:
                    ov.oum_touch_frames += 1
                else:
                    ov.oum_touch_frames = 0
                if (
                    (vx_o * step_x < 0 or (vx_o == 0 and best_oum_dx <= 25 and ov.oum_touch_frames >= 4))
                    and pit_tx_o is not None
                ):
                    ov.oum_bait_phase = 1
                    ov.oum_bait_slot = slot_o
                    ov.oum_bait_dir = step_x
                    ov.oum_corridor_y = ey_o
                    # If the drop pit behind Samus is wide (>=2 open columns, e.g. right cliff),
                    # drop 2 tiles past the lip so falling Oums never wedge Samus under the wall.
                    wide_pit = (
                        0 <= pit_tx_o - step_x < fw
                        and not _tile_solid(pit_tx_o - step_x, max(0, floor_y_o - 1))
                        and not _tile_floor(pit_tx_o - step_x, floor_y_o)
                    )
                    ov.oum_pit_x = (pit_tx_o - step_x if wide_pit else pit_tx_o) * TILE_PX + 8
                    ov.oum_still_frames = 0
                    ov.oum_touch_frames = 0
                    return _apply_oum_retreat()
                if vx_o == 0 and best_oum_dx <= 52 and pit_tx_o is not None:
                    # Walk gently straight into the stationary Oum to trigger it without jumping/damage.
                    action[:] = 0
                    if morphed:
                        if not ceil_2tile_blocked:
                            action[BTN["Up"]] = 0 if ov.prev_up_held else 1
                        else:
                            action[BTN["Right"]] = 1 if step_x > 0 else 0
                            action[BTN["Left"]] = 1 if step_x < 0 else 0
                    elif crouched:
                        action[BTN["Up"]] = 0 if ov.prev_up_held else 1
                    else:
                        action[BTN["Right"]] = 1 if step_x > 0 else 0
                        action[BTN["Left"]] = 1 if step_x < 0 else 0
                    return action
                if vx_o * step_x > 0 and best_oum_dx <= 44:
                    # Trailing a rolling Oum (1 px/f): hold still so Samus never rear-ends
                    # it and reverses its roll before it clears the corridor!
                    action[:] = 0
                    return action
            else:
                ov.oum_touch_frames = 0
        elif ov.oum_bait_phase == 0:
            ov.oum_touch_frames = 0

    # 1e. Horizontal Speed-Booster runway charge: smash through flat-runway _REQ_SPEED
    # walls (e.g. Botwoon Hallway 0xB:0F) by backing up if needed and holding Run+Dir
    # (pulsing Beam through any intervening 0xC shot walls without breaking speed charge).
    if has_field and caps.speed_booster and not morphed and not near_elevator_pad:
        foot_by_sp = min(fh - 1, (sy + 24) // TILE_PX)
        if ov.speed_charge_dir != 0:
            sdir = ov.speed_charge_dir
            still_has_sp = False
            sp_ahead_dx = 999
            shot_on_runway = False
            if abs(by - ov.speed_runup_y) <= 2:
                for dk_s in range(1, 44):
                    tx_s = bx + sdir * dk_s
                    if not (0 <= tx_s < fw):
                        break
                    row_has_sp = any(
                        0 <= by + dy_s < fh
                        and bool(int(field.req_mask[by + dy_s, tx_s]) & pathfind._REQ_SPEED)
                        for dy_s in (-1, 0, 1)
                    )
                    if row_has_sp:
                        still_has_sp = True
                        sp_ahead_dx = dk_s
                        break
                    if any(
                        0 <= by + dy_s < fh
                        and int(field.res_clip[by + dy_s, tx_s]) == 0xC
                        and bool(int(field.req_mask[by + dy_s, tx_s]) & pathfind._REQ_SHOOT)
                        for dy_s in (-1, 0)
                    ):
                        shot_on_runway = True
                    elif _tile_solid(tx_s, by):
                        break
            if not still_has_sp or crouched or (sp_ahead_dx > 2 and ov.gnd_still_frames >= 4 and ov.speed_runup_x == 0):
                ov.speed_charge_dir = 0
                ov.speed_runup_x = 0
                ov.speed_runup_y = -1
            else:
                if ov.speed_runup_x > 0:
                    back_dir = -sdir
                    back_tx = bx + back_dir
                    back_blocked = (
                        not (0 <= back_tx < fw)
                        or _tile_solid(back_tx, by)
                        or bool(int(field.req_mask[by, back_tx]) & pathfind._REQ_SPEED)
                    )
                    reached_back = (
                        (sdir < 0 and sx >= ov.speed_runup_x - 10)
                        or (sdir > 0 and sx <= ov.speed_runup_x + 10)
                        or back_blocked
                        or ov.gnd_still_frames >= 4
                    )
                    if reached_back:
                        ov.speed_runup_x = 0
                    else:
                        action[:] = 0
                        action[BTN["Right"]] = 1 if back_dir > 0 else 0
                        action[BTN["Left"]] = 1 if back_dir < 0 else 0
                        action[BTN["B"]] = 1
                        back_shot = any(
                            0 <= bx + back_dir * bk < fw
                            and int(field.res_clip[by, bx + back_dir * bk]) == 0xC
                            for bk in (1, 2, 3, 4)
                        )
                        if back_shot:
                            if int(state.selected_item) != _WEAPON_BEAM:
                                _apply_weapon_select_step(action, int(state.selected_item), _WEAPON_BEAM, ov)
                            elif step_idx % 4 < 2:
                                action[BTN["X"]] = 1
                        return action
                # Phase 2: Full-speed charge in sdir (re-arm backup if pinned unboosted at wall).
                if sp_ahead_dx <= 2 and int(state.speed_counter) < 4 and same_x_prev and grounded:
                    far_tx = bx
                    for bk_s in range(1, 36):
                        tx_b = bx - sdir * bk_s
                        if not (0 <= tx_b < fw):
                            break
                        if bool(int(field.req_mask[by, tx_b]) & pathfind._REQ_SPEED):
                            break
                        if not (
                            (not _tile_solid(tx_b, by) or int(field.res_clip[by, tx_b]) == 0xC)
                            and (by < 1 or not _tile_solid(tx_b, by - 1) or int(field.res_clip[by - 1, tx_b]) == 0xC)
                            and _tile_floor(tx_b, foot_by_sp)
                        ):
                            break
                        far_tx = tx_b
                    if abs(far_tx - bx) >= 18:
                        ov.speed_runup_x = far_tx * TILE_PX + 8
                action[:] = 0
                action[BTN["Right"]] = 1 if sdir > 0 else 0
                action[BTN["Left"]] = 1 if sdir < 0 else 0
                action[BTN["B"]] = 1
                if shot_on_runway:
                    if int(state.selected_item) != _WEAPON_BEAM:
                        _apply_weapon_select_step(action, int(state.selected_item), _WEAPON_BEAM, ov)
                    elif step_idx % 4 < 2:
                        action[BTN["X"]] = 1
                return action
        elif grounded and not crouched and step_x != 0 and int(state.speed_counter) < 4:
            cur_d_sp = float(field.dist_grid[by, bx])
            found_sp_tx: int | None = None
            for dk_s in range(1, 36):
                tx_s = bx + step_x * dk_s
                if not (0 <= tx_s < fw):
                    break
                if any(
                    0 <= by + dy_s < fh
                    and bool(int(field.req_mask[by + dy_s, tx_s]) & pathfind._REQ_SPEED)
                    and float(field.dist_grid[by + dy_s, tx_s]) < cur_d_sp
                    for dy_s in (-1, 0, 1)
                ):
                    found_sp_tx = tx_s
                    break
                if not (
                    (not _tile_solid(tx_s, by) or int(field.res_clip[by, tx_s]) == 0xC)
                    and (by < 1 or not _tile_solid(tx_s, by - 1) or int(field.res_clip[by - 1, tx_s]) == 0xC)
                    and _tile_floor(tx_s, foot_by_sp)
                ):
                    break
            if found_sp_tx is not None:
                dist_ahead = abs(found_sp_tx - bx)
                if dist_ahead >= 22:
                    ov.speed_charge_dir = step_x
                    ov.speed_runup_x = 0
                    ov.speed_runup_y = by
                else:
                    far_tx = bx
                    for bk_s in range(1, 36):
                        tx_b = bx - step_x * bk_s
                        if not (0 <= tx_b < fw):
                            break
                        if bool(int(field.req_mask[by, tx_b]) & pathfind._REQ_SPEED):
                            break
                        if not (
                            (not _tile_solid(tx_b, by) or int(field.res_clip[by, tx_b]) == 0xC)
                            and (by < 1 or not _tile_solid(tx_b, by - 1) or int(field.res_clip[by - 1, tx_b]) == 0xC)
                            and _tile_floor(tx_b, foot_by_sp)
                        ):
                            break
                        far_tx = tx_b
                    if abs(found_sp_tx - far_tx) >= 20:
                        ov.speed_charge_dir = step_x
                        ov.speed_runup_x = far_tx * TILE_PX + 8
                        ov.speed_runup_y = by
    else:
        ov.speed_charge_dir = 0
        ov.speed_runup_x = 0
        ov.speed_runup_y = -1

    # 1f. Breakable grapple block clearing overlay (0xE:0x01/0x02, e.g. Pants Room ceiling):
    # select Grapple Beam, align underneath/beside the block, and hold Up+X while latched
    # until the crumble block breaks open into air (0x0).
    grapple_target_active = False
    if has_field and caps.grapple and not morphed and not near_elevator_pad:
        if ov.grapple_break_ticks > 0 or int(state.movement_type) == 22:
            if int(state.movement_type) == 22:
                ov.grapple_latched = True
                ov.grapple_break_ticks += 1
                ov.bomb_active = True
                if ov.grapple_break_ticks >= 150:
                    ov.grapple_break_ticks = 0
                    ov.grapple_latched = False
                    ov.grapple_blk_xy = None
                    action[:] = 0
                    return action
                action[:] = 0
                action[BTN["Up"]] = 1
                action[BTN["X"]] = 1
                return action
            elif ov.grapple_latched:
                # Grapple just detached after the crumble block broke open!
                ov.grapple_break_ticks = 0
                ov.grapple_latched = False
                ov.grapple_blk_xy = None
            else:
                ov.grapple_break_ticks += 1
                if ov.grapple_break_ticks <= 8 and int(state.selected_item) == _WEAPON_GRAPPLE:
                    action[:] = 0
                    action[BTN["Up"]] = 1
                    action[BTN["X"]] = 1
                    return action
                ov.grapple_break_ticks = 0
                ov.grapple_blk_xy = None
        elif field.res_bts is not None and (upcoming_req & pathfind._REQ_GRAPPLE):
            cur_d_gr = float(field.dist_grid[by, bx])
            best_gr: tuple[int, int] | None = None
            best_gr_dist = float("inf")
            for dyg in range(-7, 2):
                gy = by + dyg
                if not (0 <= gy < fh):
                    continue
                for dxg in range(-3, 4):
                    gx = bx + dxg
                    if not (0 <= gx < fw):
                        continue
                    if (
                        int(field.res_clip[gy, gx]) == 0xE
                        and int(field.res_bts[gy, gx]) in (1, 2)
                        and float(field.dist_grid[gy, gx]) < cur_d_gr
                    ):
                        dg = math.hypot((gx * TILE_PX + 8) - sx, (gy * TILE_PX + 8) - sy)
                        if dg < best_gr_dist:
                            best_gr_dist = dg
                            best_gr = (gx, gy)
            if best_gr is not None:
                grapple_target_active = True
                gx, gy = best_gr
                gcx = gx * TILE_PX + 8
                gcy = gy * TILE_PX + 8
                if int(state.selected_item) != _WEAPON_GRAPPLE:
                    _apply_weapon_select_step(action, int(state.selected_item), _WEAPON_GRAPPLE, ov)
                elif abs(sx - gcx) <= 14 and 12 <= (sy - gcy) <= 68:
                    ov.grapple_break_ticks = 1
                    ov.grapple_latched = False
                    ov.grapple_blk_xy = (gx, gy)
                    ov.bomb_active = True
                    action[:] = 0
                    action[BTN["Up"]] = 1
                    action[BTN["X"]] = 1
                    return action

    # 2. Space Jump overlay when climbing upward or flying horizontally across pits/moats
    if ov.wave_gate_cooldown > 0:
        ov.wave_gate_cooldown -= 1
    wave_gate_shoot_dir = 0
    wave_gate_climb = False
    if (
        has_field
        and caps.wave
        and not morphed
        and not near_elevator_pad
        and ov.wave_gate_cooldown == 0
        and step_x != 0
        and field.res_bts is not None
        and field.res_bts.shape == (fh, fw)
    ):
        cur_d_wg = float(field.dist_grid[by, bx])
        for ddx_wg in (1, 2):
            gx_wg = bx + step_x * ddx_wg
            sw_x_wg = gx_wg + step_x
            if not (0 <= gx_wg < fw and 0 <= sw_x_wg < fw):
                continue
            gate_ys_wg = [
                gy_wg
                for gy_wg in range(max(1, by - 5), min(fh, by + 4))
                if int(field.clip[gy_wg, gx_wg]) == 0xC
                and int(field.bts[gy_wg, gx_wg]) == 0x10
            ]
            if not gate_ys_wg:
                continue
            gy_top_wg = min(gate_ys_wg)
            gy_bot_wg = max(gate_ys_wg)
            while (
                gy_top_wg > 1
                and int(field.clip[gy_top_wg - 1, gx_wg]) == 0xC
                and int(field.bts[gy_top_wg - 1, gx_wg]) == 0x10
            ):
                gy_top_wg -= 1
            while (
                gy_bot_wg + 1 < fh
                and int(field.clip[gy_bot_wg + 1, gx_wg]) == 0xC
                and int(field.bts[gy_bot_wg + 1, gx_wg]) == 0x10
            ):
                gy_bot_wg += 1
            sw_y_wg = gy_top_wg - 1
            if not (
                0 <= sw_y_wg < fh
                and int(field.clip[sw_y_wg, sw_x_wg]) == 0xC
                and int(field.bts[sw_y_wg, sw_x_wg]) in (0x46, 0x47)
            ):
                continue
            if float(field.dist_grid[gy_bot_wg, gx_wg]) > cur_d_wg + 2.5:
                continue
            # Only fire while Samus is aligned with the diagonal-up (R) Wave Beam ray
            # (gun exit ~14px forward, -26px up, slope dy/dx = -0.75). If below the
            # firing line in mid-air (e.g. aerial gate 0xA130), climb up into alignment.
            dx_sw_px = abs((sw_x_wg * TILE_PX + 8) - sx)
            sw_y_px = sw_y_wg * TILE_PX + 8
            beam_y_at_sw = (sy - 26.0) - 0.75 * max(0.0, float(dx_sw_px) - 14.0)
            if abs(beam_y_at_sw - sw_y_px) <= 7.0 or (
                grounded and abs(beam_y_at_sw - sw_y_px) <= 20.0
            ):
                wave_gate_shoot_dir = step_x
            elif beam_y_at_sw > sw_y_px + 7.0 and not ceil_blocked:
                wave_gate_climb = True
            break
    if wave_gate_shoot_dir == 0:
        ov.wave_gate_fired_ticks = 0
    if ov.frozen_shoot_cooldown > 0:
        ov.frozen_shoot_cooldown -= 1
    if ov.overhead_shoot_cooldown > 0:
        ov.overhead_shoot_cooldown -= 1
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
    drop_into_door = (
        goal_kind == "door"
        and not grounded
        and dist_px <= 64.0
        and sy < target_px[1] - 12
        and dir_y >= 0.45
        and (caps.gravity or water_y is None)
        and not near_suitless_water
        and not near_hazard_liquid
    )
    screw_enemy_near = (
        can_space_jump
        and caps.screw_attack
        and not morphed
        and not near_elevator_pad
        and not frozen_blocking_ahead
        and not drop_into_door
        and enemy_rel_px is not None
        and not (
            grounded
            and (
                (floor_close_below and shaft_piston_px is not None)
                or enemy_rel_px[1] > 72.0
                or (dir_y >= 0.75 and abs(enemy_rel_px[0]) > 56.0)
            )
        )
        and abs(enemy_rel_px[0]) <= 112.0
        and -64.0 <= enemy_rel_px[1] <= 120.0
    )
    want_sj_climb = (
        (dir_y < -0.12)
        or (ov.pit_jump_active and not grounded and int(state.vertical_direction) == 1)
        or wave_gate_climb
        or in_quicksand
        or in_hazard_liquid
        or near_hazard_liquid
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
                and not drop_into_door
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
    _has_sk_ammo = int(state.super_missiles) > 0 or int(state.missiles) > 0
    _sk_clear_los = True
    _sk_clear_vert_los = False
    if has_field and solid_killable_rel_px is not None:
        _sk_tx = max(0, min(fw - 1, int(sx + solid_killable_rel_px[0]) // TILE_PX))
        _sk_ty = max(0, min(fh - 1, int(sy + solid_killable_rel_px[1]) // TILE_PX))
        _sk_x0, _sk_x1 = min(bx, _sk_tx), max(bx, _sk_tx)
        if _sk_x1 - _sk_x0 > 1:
            _sk_clear_los = not any(_tile_solid(xx_sk, _sk_ty) for xx_sk in range(_sk_x0 + 1, _sk_x1))
        if _sk_ty < by:
            _sk_clear_vert_los = not any(
                _tile_solid(_sk_tx, yy_sk) for yy_sk in range(_sk_ty + 1, by)
            )
    solid_blocker_above = (
        solid_killable_rel_px is not None
        and _sk_clear_vert_los
        and grounded
        and not morphed
        and not near_elevator_pad
        and bomb_target_blk is None
        and super_block_blk is None
        and not shot_above
        and _has_sk_ammo
        and dir_y < -0.35
        and abs(solid_killable_rel_px[0]) <= 28.0
        and -128.0 <= solid_killable_rel_px[1] <= -24.0
    )
    solid_blocker_ahead = (
        solid_killable_rel_px is not None
        and _sk_clear_los
        and not morphed
        and not near_elevator_pad
        and bomb_target_blk is None
        and super_block_blk is None
        and not shot_above
        and abs(solid_killable_rel_px[0]) <= (128.0 if _has_sk_ammo else 64.0)
        and abs(solid_killable_rel_px[1]) <= 28.0
        and (
            (abs(dir_y) < 0.55 and (solid_killable_rel_px[0] * dir_x > 0.0))
            or (
                _has_sk_ammo
                and abs(solid_killable_rel_px[1]) <= 24.0
                and (solid_killable_rel_px[0] * dir_x > 0.0 or abs(solid_killable_rel_px[0]) <= 48.0)
            )
        )
        and (_has_sk_ammo or (caps.morph and caps.power_bombs and int(state.power_bombs) > 0))
    )
    enemy_ahead_hop = (
        has_field
        and not (by - 1 < 0 or _tile_solid(bx, by - 1) or bool(field.ceil_slope[by - 1, bx]))
        and dir_y < 0.30
        and dist_px > 48.0
        and (
            (
                enemy_rel_px is not None
                and abs(enemy_rel_px[0]) <= 68.0
                and -28.0 <= enemy_rel_px[1] <= 104.0
                and (enemy_rel_px[0] * dir_x > -24.0)
            )
            or (
                frozen_enemy_rel_px is not None
                and not frozen_blocking_ahead
                and abs(frozen_enemy_rel_px[0]) <= 68.0
                and -28.0 <= frozen_enemy_rel_px[1] <= 64.0
                and (frozen_enemy_rel_px[0] * dir_x > -24.0)
            )
        )
    )
    # Under ceiling spikes above a walkable floor (e.g. Noob Bridge 0x9FBA), suppress
    # Space Jump so Samus lands cleanly and sprints across instead of flying into spikes.
    spike_ceiling_bridge = (
        has_field and spike_ahead_above and floor_close_below and not pit_ahead and dir_y >= -0.15
    )
    # Inside or entering a 1-tile-wide vertical drop chute (e.g. Three Musketeers' Room
    # 0xB656 chutes at (18,18..20), (24,26..28), (18,34..36)): suppress Space Jump and
    # wall-jump kicks so Samus centers cleanly on the chute and falls straight through.
    in_drop_chute = (
        has_field
        and not morphed
        and not grounded
        and not near_elevator_pad
        and dir_y >= 0.70
        and any(
            0 <= cy_dc < fh
            and not _tile_solid(bx, cy_dc)
            and _tile_solid(bx - 1, cy_dc)
            and _tile_solid(bx + 1, cy_dc)
            for cy_dc in (by, by + 1)
        )
    )
    if spike_ceiling_bridge or in_drop_chute or drop_into_door:
        want_sj_climb = False
        want_sj_glide = False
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
        and not solid_blocker_ahead
        and not solid_blocker_above
        and wave_gate_shoot_dir == 0
        and not spike_ceiling_bridge
        and not in_drop_chute
        and not drop_into_door
        and (want_sj_climb or want_sj_glide or enemy_ahead_hop or ov.unpin_ticks > 0)
    ):
        aerial_door_close = (
            goal_kind == "door"
            and has_field
            and not floor_close_below
            and dist_px <= 64.0
            and sy >= target_px[1] - 28
        )
        ceil_overhang_escape = (
            has_field
            and ceil_blocked
            and dir_y < -0.12
            and abs(dir_x) > 0.15
            and not pit_ahead
            and not in_quicksand
            and not spike_ahead_above
        )
        spike_air_above = has_field and spike_ahead_above and not floor_close_below
        climbing_up = (
            (dir_y < -0.12 and not overhang_ahead and not ceil_overhang_escape)
            or wave_gate_climb
            or in_quicksand
            or in_hazard_liquid
            or (
                near_hazard_liquid
                and hazard_y is not None
                and sy > hazard_y - 54
                and not ceil_blocked
                and not overhang_ahead
                and not spike_air_above
            )
            or aerial_door_close
            or (
                enemy_ahead_hop
                and not overhang_ahead
                and not enemy_above
                and not ceil_overhang_escape
                and not spike_air_above
            )
            or (
                near_suitless_water
                and not ceil_blocked
                and not overhang_ahead
                and not enemy_above
                and not spike_air_above
            )
            or (has_field and wall_ahead and not overhang_ahead and dir_y < 0.10 and not ceil_blocked)
            or (
                sy > target_px[1] + 24
                and dir_y < 0.25
                and not ceil_blocked
                and not overhang_ahead
                and not enemy_above
                and not spike_air_above
                and (not has_field or not floor_close_below)
            )
        )
        if ov.sj_enemy_hold_cooldown > 0:
            ov.sj_enemy_hold_cooldown -= 1
        sj_overhead_enemy_raw = (
            has_field
            and not caps.screw_attack
            and not in_quicksand
            and not in_hazard_liquid
            and enemy_rel_px is not None
            and dir_y <= -0.35
            and (
                (abs(enemy_rel_px[0]) <= 30.0 and -44.0 <= enemy_rel_px[1] <= -8.0)
                or (
                    abs(enemy_vx) >= 0.5
                    and (enemy_vx * enemy_rel_px[0] < 0.0)
                    and abs(enemy_rel_px[0]) <= 34.0
                    and -36.0 <= enemy_rel_px[1] <= -8.0
                )
            )
        )
        if sj_overhead_enemy_raw and ov.sj_enemy_hold_cooldown == 0:
            ov.sj_enemy_hold_frames += 1
            if by < ov.sj_enemy_hold_by:
                ov.sj_enemy_hold_by = by
            if ov.sj_enemy_hold_frames > 22:
                ov.sj_enemy_hold_frames = 0
                ov.sj_enemy_hold_cooldown = 55
                ov.sj_enemy_hold_by = 9999
                sj_overhead_enemy_hold = False
            else:
                sj_overhead_enemy_hold = True
        else:
            if not sj_overhead_enemy_raw and (
                enemy_rel_px is None
                or abs(enemy_rel_px[0]) > 48.0
                or by <= ov.sj_enemy_hold_by - 2
            ):
                ov.sj_enemy_hold_frames = 0
                ov.sj_enemy_hold_by = 9999
            sj_overhead_enemy_hold = False
        if climbing_up and not sj_overhead_enemy_hold:
            want_a = space_jump_want_a(state, ov.prev_a_held, fall_speed=1, cut_vy=1)
            # In quicksand / falling sand (3/80..85), Super Metroid sinks Samus while keeping
            # vertical_direction == 1 and velocity_y <= 1, so holding A continuously never fires
            # a fresh Space Jump. Release A for 1 frame whenever upward velocity stalls.
            if in_quicksand and int(state.movement_type) in (_SPIN_JUMP_MTYPE, _WALL_JUMP_MTYPE):
                if int(state.vertical_direction) == 2 or int(state.velocity_y) <= 1:
                    want_a = not ov.prev_a_held
        elif sj_overhead_enemy_hold:
            # An enemy (e.g. Red Tower Ripper) is crossing directly overhead: hover slightly
            # below it while dodging onto the open side of the shaft.
            want_a = space_jump_want_a(state, ov.prev_a_held, fall_speed=2, cut_vy=5)
        elif (
            ceil_overhang_escape
            or (spike_air_above and dir_y >= -0.15 and not overhang_ahead)
            or (
                enemy_above
                and enemy_rel_px is not None
                and not in_quicksand
                and not in_hazard_liquid
                and not near_hazard_liquid
                and dir_y > -0.35
                and abs(enemy_rel_px[0]) <= 20.0
                and -56.0 <= enemy_rel_px[1] <= -8.0
            )
        ):
            # Under a ceiling slope, 3-tile roof, ceiling spikes, or overhead enemy while
            # gliding horizontally: cut Space Jump rise immediately so Samus cruises below.
            want_a = space_jump_want_a(state, ov.prev_a_held, fall_speed=2, cut_vy=5)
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
            sj_falling = int(state.vertical_direction) == 2
            sj_max_edy = 24.0 if sj_falling else 12.0
            if (
                has_field
                and (not caps.screw_attack or enemy_screw_immune)
                and enemy_rel_px is not None
                and abs(enemy_rel_px[0]) <= 52.0
                and -68.0 <= enemy_rel_px[1] <= sj_max_edy
                and not (enemy_rel_px[1] > 4.0 and abs(enemy_rel_px[0]) > (34.0 if sj_falling else 24.0))
                and (
                    dir_y <= -0.50
                    or (
                        dir_y <= -0.15
                        and abs(enemy_rel_px[0]) <= 36.0
                        and -36.0 <= enemy_rel_px[1] <= sj_max_edy
                    )
                )
            ):
                eb_y = max(0, min(fh - 1, int(sy + enemy_rel_px[1]) // TILE_PX))
                y_lo, y_hi = min(eb_y, by), max(eb_y, by)
                if not any(_tile_solid(bx, yy) for yy in range(y_lo, y_hi)):
                    # Never steer head-on into an approaching horizontal flyer (e.g. Red Tower
                    # Rippers): dodge AWAY while it approaches, and only slip behind its tail
                    # once it is directly overhead or moving past Samus.
                    if abs(enemy_vx) >= 0.5 and (
                        enemy_vx * enemy_rel_px[0] >= 0.0 or abs(enemy_rel_px[0]) <= 12.0
                    ):
                        d_sj = -1 if enemy_vx > 0.0 else 1
                    else:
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
            # Climbing straight up into a 1-tile vertical chimney (flanked by solid walls or
            # ceiling slopes, e.g. Parlor n5 or Ice Beam Snake Room): scan bx and its immediate
            # neighbors so Samus aligns cleanly on chim_tx*16+8 without dashing back and forth.
            chim_tx: int | None = None
            if has_field and not ceil_overhang_escape and dir_y <= -0.50 and abs(dir_x) <= 0.55:
                best_chim_d = float("inf")
                for cand_cx in (bx, bx - 1, bx + 1):
                    if not (1 <= cand_cx < fw - 1):
                        continue
                    for k in (1, 2):
                        cy_c = by - k
                        if not (0 <= cy_c < fh):
                            continue
                        if (
                            not _tile_solid(cand_cx, cy_c)
                            and not bool(field.ceil_slope[cy_c, cand_cx])
                            and bool(field.traversable[cy_c, cand_cx])
                            and (_tile_solid(cand_cx - 1, cy_c) or bool(field.ceil_slope[cy_c, cand_cx - 1]))
                            and (_tile_solid(cand_cx + 1, cy_c) or bool(field.ceil_slope[cy_c, cand_cx + 1]))
                        ):
                            cd_c = float(field.dist_grid[cy_c, cand_cx])
                            if cd_c < best_chim_d:
                                best_chim_d = cd_c
                                chim_tx = cand_cx
            sj_shoulder_nudge = 0
            if chim_tx is None and has_field and not ceil_overhang_escape and dir_y <= -0.35:
                l_sh = max(0, (sx - 11) // TILE_PX)
                r_sh = min(fw - 1, (sx + 11) // TILE_PX)
                if l_sh != r_sh:
                    def _sh_ceil_block(tx_sh: int, ty_sh: int) -> bool:
                        if (
                            _tile_solid(tx_sh, ty_sh)
                            or bool(field.ceil_slope[ty_sh, tx_sh])
                            or (
                                ty_sh == by - 1
                                and abs(dir_x) <= 0.30
                                and bool(field.floor_slope[ty_sh, tx_sh])
                                and not _tile_solid(tx_sh, by)
                            )
                        ):
                            return True
                        if int(field.res_clip[ty_sh, tx_sh]) == 0xF:
                            # Intact non-screw 0xF bomb ceilings (e.g. Red Tower F05 shelves)
                            # head-bonk Space Jump just like solid walls.
                            is_screw_f = (
                                caps.screw_attack
                                and field.res_bts is not None
                                and int(field.res_bts[ty_sh, tx_sh]) in (0x01, 0x03, 0x07)
                            )
                            if not is_screw_f:
                                return True
                        return False

                    l_hit = (
                        int(field.res_clip[by, l_sh]) == 0xA
                        or any(by - k >= 0 and _sh_ceil_block(l_sh, by - k) for k in (1, 2, 3))
                    )
                    r_hit = (
                        int(field.res_clip[by, r_sh]) == 0xA
                        or any(by - k >= 0 and _sh_ceil_block(r_sh, by - k) for k in (1, 2, 3))
                    )
                    if r_hit and not l_hit:
                        sj_shoulder_nudge = -1
                    elif l_hit and not r_hit:
                        sj_shoulder_nudge = 1
            if hold_climb_screw:
                action[BTN["Left"]] = 0
                action[BTN["Right"]] = 0
                action[BTN["B"]] = 0
            elif sj_shoulder_nudge != 0:
                action[BTN["B"]] = 0
                action[BTN["Right"]] = 1 if sj_shoulder_nudge > 0 else 0
                action[BTN["Left"]] = 1 if sj_shoulder_nudge < 0 else 0
            elif chim_tx is not None and abs(sx - (chim_tx * TILE_PX + 8)) <= 12:
                chim_cx = chim_tx * TILE_PX + 8
                action[BTN["B"]] = 0
                if sx < chim_cx - 1:
                    action[BTN["Right"]] = 1
                    action[BTN["Left"]] = 0
                elif sx > chim_cx + 1:
                    action[BTN["Left"]] = 1
                    action[BTN["Right"]] = 0
                else:
                    action[BTN["Left"]] = 0
                    action[BTN["Right"]] = 0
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
        elif (grounded or in_quicksand or in_hazard_liquid) and (want_sj_climb or enemy_ahead_hop):
            if crouched or int(state.pose) in (0x35, 0x36):
                action[:] = 0
                if (
                    has_field
                    and (
                        (center_ceil_2tile_blocked if dir_y <= -0.25 else ceil_2tile_blocked)
                        or low_tunnel_ahead
                        or (
                            bool(upcoming_req & pathfind._REQ_MORPH)
                            and abs(dir_x) >= 0.65
                            and dir_y > -0.35
                        )
                    )
                    and caps.morph
                ):
                    action[BTN["Down"]] = 1 if (step_idx % 4 < 2) else 0
                else:
                    # Pulse UP on rising edge so Samus stands even if UP was held on landing.
                    action[BTN["Up"]] = 0 if ov.prev_up_held else 1
            elif in_narrow_pit or in_quicksand:
                # 1-tile pit or quicksand (3/80..85) cannot enter _RUNNING; tap A to launch and
                # pulse A whenever upward velocity stalls in sand so Samus hops free.
                ov.unpin_ticks = 0
                ov.pit_jump_active = True
                action[BTN["Up"]] = 0
                action[BTN["Down"]] = 0
                if in_quicksand and int(state.vertical_direction) == 1 and int(state.velocity_y) <= 1:
                    action[BTN["A"]] = 0 if ov.prev_a_held else 1
                else:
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
                    elif can_space_jump and int(state.movement_type) not in (_SPIN_JUMP_MTYPE, _WALL_JUMP_MTYPE):
                        # When dir_x is near 0 in quicksand (e.g. straight above a floor door),
                        # hold horizontal + B on launch so Samus enters Spin Jump (mt=3) and
                        # Space-Jumps free instead of bouncing in plain jumps until sinking!
                        qs_r = (target_px[0] >= sx) if abs(target_px[0] - sx) > 8 else (int(state.facing) == ram.FACING_RIGHT)
                        action[BTN["Right"]] = 1 if qs_r else 0
                        action[BTN["Left"]] = 0 if qs_r else 1
                        action[BTN["B"]] = 1
                elif in_narrow_pit:
                    pit_cx = bx * TILE_PX + 8
                    action[BTN["B"]] = 0
                    if sx < pit_cx - 2:
                        action[BTN["Right"]] = 1
                        action[BTN["Left"]] = 0
                    elif sx > pit_cx + 2:
                        action[BTN["Left"]] = 1
                        action[BTN["Right"]] = 0
                    else:
                        action[BTN["Left"]] = 0
                        action[BTN["Right"]] = 0
            elif int(state.movement_type) in (_WALL_PINNED_MTYPE, 21) or ov.gnd_still_frames >= 6:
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
                if int(state.movement_type) == _RUNNING_MTYPE and abs(dir_x) <= 0.35:
                    # Already running on an upward climb: keep current facing so the launch
                    # fires immediately instead of aborting into a 1px dir_x=-0.20 turnaround loop!
                    steer_r = int(state.facing) == ram.FACING_RIGHT
                elif int(state.movement_type) == 14 and (
                    abs(dir_x) < 0.50 or near_hazard_liquid or in_hazard_liquid
                ):
                    # Finish an in-progress turnaround instead of ping-ponging across a 1px seam
                    # (pose 0x25 turns toward LEFT, pose 0x26 turns toward RIGHT).
                    pose_tr = int(state.pose)
                    if pose_tr == 0x25:
                        steer_r = False
                    elif pose_tr == 0x26:
                        steer_r = True
                    else:
                        steer_r = int(state.facing) == ram.FACING_RIGHT
                elif abs(dir_x) <= 0.20 and has_field:
                    rx_w = min(fw - 1, bx + 1)
                    lx_w = max(0, bx - 1)
                    by_up = max(0, by - 1)
                    # Only turn away from an adjacent wall when actually pressed toward its half
                    # of the tile; in the center of a 2-tile alcove (e.g. Blue Brinstar Boulder)
                    # keep facing forward to enter _RUNNING and launch Space Jump cleanly.
                    wall_r = (sx % TILE_PX >= 8) and (
                        _tile_solid(rx_w, by)
                        or _tile_solid(rx_w, by_up)
                        or bool(field.crumble_mask[by, rx_w])
                        or bool(field.crumble_mask[by_up, rx_w])
                    )
                    wall_l = (sx % TILE_PX <= 7) and (
                        _tile_solid(lx_w, by)
                        or _tile_solid(lx_w, by_up)
                        or bool(field.crumble_mask[by, lx_w])
                        or bool(field.crumble_mask[by_up, lx_w])
                    )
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
                # Prefer running away from an immediate drop-off when solid floor exists
                # behind Samus (vertical climbs, overhanging a 1-tile pillar lip, or
                # escaping Acid/Lava so a run-up frame never walks off into the pit).
                if has_field:
                    s_dir = 1 if steer_r else -1
                    foot_by_s = min(fh - 1, (sy + 21) // TILE_PX)
                    cliff_ahead_s = not _tile_floor(bx + s_dir, foot_by_s)
                    floor_behind_s = _tile_floor(bx - s_dir, foot_by_s)
                    lead_bx_s = max(0, min(fw - 1, (sx + s_dir * 8) // TILE_PX))
                    already_turned_away = (int(state.facing) == ram.FACING_RIGHT) != steer_r
                    overhang_edge = (
                        (in_hazard_liquid or near_hazard_liquid)
                        and cliff_ahead_s
                        and floor_behind_s
                        and (
                            (
                                int(state.movement_type) == 0
                                and (not _tile_floor(lead_bx_s, foot_by_s) or in_hazard_liquid)
                            )
                            or (
                                already_turned_away
                                and int(state.movement_type) in (0, _RUNNING_MTYPE)
                            )
                        )
                    )
                    at_cliff_half = (
                        (sx % TILE_PX >= 10) if s_dir > 0 else (sx % TILE_PX <= 5)
                    )
                    if (
                        abs(dir_x) <= 0.20
                        and int(state.movement_type) != 14
                        and cliff_ahead_s
                        and floor_behind_s
                        and not _tile_solid(bx - s_dir, by)
                        and int(state.movement_type) != _RUNNING_MTYPE
                        and at_cliff_half
                    ) or overhang_edge:
                        steer_r = not steer_r
                action[BTN["Right"]] = 1 if steer_r else 0
                action[BTN["Left"]] = 0 if steer_r else 1
                facing_ok = (int(state.facing) == ram.FACING_RIGHT) == steer_r
                if not facing_ok:
                    # Clean 1-frame turn: never press A/B on a turn frame (produces plain jump).
                    action[BTN["B"]] = 0
                    action[BTN["A"]] = 0
                elif int(state.movement_type) != _RUNNING_MTYPE and not (
                    in_hazard_liquid and int(state.movement_type) == 14
                ):
                    # Run-up frame until Samus enters movement_type == 1 (_RUNNING).
                    action[BTN["B"]] = 1
                    action[BTN["A"]] = 0
                else:
                    action[BTN["B"]] = 1
                    action[BTN["A"]] = 1 if (want_a or not ov.prev_a_held) else 0
        elif not grounded and want_sj_climb:
            ov.unpin_ticks = 0
            # Cut accidental plain jump short so Samus lands immediately and relaunches Spin Jump,
            # unless escaping a narrow pit where a full plain jump is required to clear the lip.
            # In quicksand/falling sand (3/80..85), never stay pinned holding A at vy<=1!
            if int(state.vertical_direction) == 1:
                if in_quicksand and int(state.velocity_y) <= 1:
                    action[BTN["A"]] = 0
                    ov.pit_jump_active = False
                elif in_narrow_pit or ov.pit_jump_active or (has_field and not floor_close_below and not in_quicksand and dir_y <= -0.35):
                    # Over open air (e.g. rising through an overhead shot block after breaking
                    # spin jump), hold A through the full jump arc to reach the upper floor!
                    action[BTN["A"]] = 1
                elif dist_px > 48.0:
                    action[BTN["A"]] = 0
            else:
                ov.pit_jump_active = False
            x_dead = 0.015 if dir_y < -0.7 else 0.05
            # When knocked out of Space Jump in a vertical shaft, steer onto the
            # nearest safe ledge below instead of plummeting straight down the entire shaft.
            ledge_recover_dir = 0
            if (
                has_field
                and abs(dir_x) <= 0.40
                and not in_narrow_pit
                and not ov.pit_jump_active
                and int(state.vertical_direction) == 2
            ):
                for ddy_l in range(1, 10):
                    ty_l = by + ddy_l
                    if ty_l >= fh - 1:
                        break
                    for ddx_l in (0, -1, 1, -2, 2, -3, 3, -4, 4, -5, 5):
                        tx_l = bx + ddx_l
                        if (
                            0 <= tx_l < fw
                            and not _tile_solid(tx_l, ty_l)
                            and int(field.res_clip[ty_l, tx_l]) != 0xA
                            and (
                                _tile_floor(tx_l, ty_l + 1)
                                or int(field.res_clip[ty_l + 1, tx_l]) == 0xF
                            )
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
        if in_drop_chute:
            action[BTN["A"]] = 0
            action[BTN["B"]] = 0
            ov.prev_a_held = False
            chute_cx = bx * TILE_PX + 8
            if sx < chute_cx - 1:
                action[BTN["Right"]] = 1
                action[BTN["Left"]] = 0
            elif sx > chute_cx + 1:
                action[BTN["Left"]] = 1
                action[BTN["Right"]] = 0
            else:
                action[BTN["Left"]] = 0
                action[BTN["Right"]] = 0
        elif (
            can_space_jump
            and not morphed
            and not near_elevator_pad
            and not grounded
            and (
                drop_into_door
                or (
                    dir_y >= 0.75
                    and abs(dir_x) <= 0.25
                    and (caps.gravity or water_y is None)
                    and not near_suitless_water
                    and not overhang_ahead
                    and not want_sj_climb
                )
            )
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
            action, int(state.selected_item), shot_above_weapon, ov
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
                    if shot_above_weapon == _WEAPON_SUPER:
                        action[BTN["X"]] = 1 if (ov.super_door_cooldown == 0 and step_idx % 6 < 2) else 0
                    elif shot_above_weapon == _WEAPON_MISSILE:
                        action[BTN["X"]] = 1 if (step_idx % 8 < 2) else 0
                    else:
                        instant_spin_break = (
                            int(state.movement_type) == _SPIN_JUMP_MTYPE
                            and int(state.velocity_y) >= 4
                            and not floor_close_below
                        )
                        action[BTN["X"]] = 1 if (instant_spin_break or step_idx % 4 < 2) else 0
                    if grounded:
                        action[BTN["Left"]] = 0
                        action[BTN["Right"]] = 0
                        action[BTN["A"]] = 0
                    else:
                        # If Samus is riding up along an adjacent solid ceiling lip next to the
                        # breakable tile (e.g. col 9 next to Red Tower row 10 CC), nudge 2-3px
                        # clear of the solid edge first so neither the beam nor her head clips it.
                        sa_edge_nudge = 0
                        if (
                            has_field
                            and caps.space_jump
                            and shot_above_yy >= 0
                            and int(state.movement_type) != _SPIN_JUMP_MTYPE
                        ):
                            if _tile_solid(bx + 1, shot_above_yy) and (sx % TILE_PX) >= 14:
                                sa_edge_nudge = -1
                            elif _tile_solid(bx - 1, shot_above_yy) and (sx % TILE_PX) <= 1:
                                sa_edge_nudge = 1
                        if sa_edge_nudge != 0:
                            action[BTN["Left"]] = 1 if sa_edge_nudge < 0 else 0
                            action[BTN["Right"]] = 1 if sa_edge_nudge > 0 else 0
                            action[BTN["X"]] = 0
                        elif (
                            caps.space_jump
                            and int(state.movement_type) != _SPIN_JUMP_MTYPE
                            and action[BTN["X"]] == 1
                        ):
                            # Once out of spin and actively firing at ceiling blocks (e.g. Red Tower
                            # row 10 CC), release Left/Right on firing frames so Up aims STRAIGHT UP
                            # instead of 45-degree diagonal into adjacent solid ceiling tiles!
                            action[BTN["Left"]] = 0
                            action[BTN["Right"]] = 0
                        elif dir_x > 0.02:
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

    # 2a1. Far-side blue Wave gate switch (0xC:0x46/0x47 across 0xC:0x10 gate):
    # break spin briefly when aligned on the 45°-up diagonal line, face the gate,
    # and fire Wave Beam through the wall/gate; then immediately resume navigation
    # while the gate lifts bottom-to-top.
    if wave_gate_shoot_dir != 0:
        switching_wg = _apply_weapon_select_step(
            action, int(state.selected_item), _WEAPON_BEAM, ov
        )
        if not switching_wg:
            want_r_wg = wave_gate_shoot_dir > 0
            facing_wg = (want_r_wg and int(state.facing) == ram.FACING_RIGHT) or (
                (not want_r_wg) and int(state.facing) == ram.FACING_LEFT
            )
            action[BTN["A"]] = 0
            action[BTN["Up"]] = 0
            action[BTN["Down"]] = 0
            action[BTN["L"]] = 0
            action[BTN["Right"]] = 1 if want_r_wg else 0
            action[BTN["Left"]] = 0 if want_r_wg else 1
            if not facing_wg:
                action[BTN["R"]] = 0
                action[BTN["X"]] = 0
            elif int(state.movement_type) in (_SPIN_JUMP_MTYPE, _WALL_JUMP_MTYPE):
                # Break spin jump directly into diagonal-up aim with R alone (no X) so
                # we never fire a stray horizontal shot that triggers Plasma's 17f cooldown.
                action[BTN["R"]] = 1
                action[BTN["X"]] = 0
            else:
                action[BTN["R"]] = 1
                action[BTN["X"]] = 1 if (step_idx % 3 < 2) else 0
                ov.wave_gate_fired_ticks += 1
                if ov.wave_gate_fired_ticks >= 10:
                    ov.wave_gate_fired_ticks = 0
                    ov.wave_gate_cooldown = 40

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

    # 2a3. Killable solid corridor-blocker enemy (props & 0x8800 == 0x8000, e.g. Fune / Namihe):
    # break spin jump, face it, and kill it with a Super Missile (1-shots Fune/Namihe) or PB.
    if solid_blocker_above and solid_killable_rel_px is not None:
        sbx_rel, _sby_rel = solid_killable_rel_px
        sk_weapon = (
            _WEAPON_SUPER
            if int(state.super_missiles) > 0
            else (_WEAPON_MISSILE if int(state.missiles) > 0 else None)
        )
        if sk_weapon is not None:
            switching_sk = _apply_weapon_select_step(
                action, int(state.selected_item), sk_weapon, ov
            )
            if switching_sk:
                action[BTN["Left"]] = 0
                action[BTN["Right"]] = 0
                action[BTN["B"]] = 0
                action[BTN["A"]] = 0
            elif crouched:
                action[BTN["Left"]] = 0
                action[BTN["Right"]] = 0
                action[BTN["A"]] = 0
                action[BTN["X"]] = 0
                action[BTN["Up"]] = 0 if ov.prev_up_held else 1
            elif abs(sbx_rel) > 10.0:
                action[BTN["Right"]] = 1 if sbx_rel > 0 else 0
                action[BTN["Left"]] = 1 if sbx_rel < 0 else 0
                action[BTN["Up"]] = 0
                action[BTN["Down"]] = 0
                action[BTN["A"]] = 0
                action[BTN["B"]] = 0
                action[BTN["X"]] = 0
            else:
                # Face toward the side of the overhead blocker so Samus's straight-up
                # arm cannon shifts 4px toward the wall (e.g. LN Fireflea wall Funes).
                want_r_up = sbx_rel > 0.0
                facing_up_ok = (abs(sbx_rel) <= 4.0) or (
                    (want_r_up and int(state.facing) == ram.FACING_RIGHT)
                    or ((not want_r_up) and int(state.facing) == ram.FACING_LEFT)
                )
                if not facing_up_ok:
                    action[BTN["Right"]] = 1 if want_r_up else 0
                    action[BTN["Left"]] = 0 if want_r_up else 1
                    action[BTN["Up"]] = 0
                    action[BTN["Down"]] = 0
                    action[BTN["A"]] = 0
                    action[BTN["B"]] = 0
                    action[BTN["X"]] = 0
                else:
                    action[BTN["Left"]] = 0
                    action[BTN["Right"]] = 0
                    action[BTN["Down"]] = 0
                    action[BTN["L"]] = 0
                    action[BTN["R"]] = 0
                    action[BTN["A"]] = 0
                    action[BTN["B"]] = 0
                    action[BTN["Up"]] = 1
                    if sk_weapon == _WEAPON_SUPER:
                        action[BTN["X"]] = 1 if (ov.super_door_cooldown == 0 and step_idx % 8 < 2) else 0
                    else:
                        action[BTN["X"]] = 1 if (step_idx % 6 < 2) else 0
    elif solid_blocker_ahead and solid_killable_rel_px is not None:
        sbx_rel, _sby_rel = solid_killable_rel_px
        sk_weapon = (
            _WEAPON_SUPER
            if int(state.super_missiles) > 0
            else (_WEAPON_MISSILE if int(state.missiles) > 0 else None)
        )
        if sk_weapon is not None:
            switching_sk = _apply_weapon_select_step(
                action, int(state.selected_item), sk_weapon, ov
            )
            if switching_sk:
                action[BTN["Left"]] = 0
                action[BTN["Right"]] = 0
                action[BTN["B"]] = 0
            else:
                action[BTN["Up"]] = 0
                action[BTN["Down"]] = 0
                action[BTN["L"]] = 0
                action[BTN["R"]] = 0
                action[BTN["B"]] = 0
                want_r_sk = sbx_rel >= 0.0
                facing_sk = (want_r_sk and int(state.facing) == ram.FACING_RIGHT) or (
                    (not want_r_sk) and int(state.facing) == ram.FACING_LEFT
                )
                if int(state.movement_type) in (_SPIN_JUMP_MTYPE, _WALL_JUMP_MTYPE):
                    action[BTN["A"]] = 0
                    action[BTN["X"]] = 1
                elif crouched:
                    action[BTN["Up"]] = 0 if ov.prev_up_held else 1
                    action[BTN["X"]] = 0
                else:
                    action[BTN["A"]] = 0
                    if not facing_sk:
                        action[BTN["Right"]] = 1 if want_r_sk else 0
                        action[BTN["Left"]] = 0 if want_r_sk else 1
                        action[BTN["X"]] = 0
                    else:
                        action[BTN["Left"]] = 0
                        action[BTN["Right"]] = 0
                        action[BTN["X"]] = 1 if (ov.super_door_cooldown == 0 and step_idx % 6 < 2) else 0
        elif caps.morph and caps.power_bombs and int(state.power_bombs) > 0 and grounded:
            action[:] = 0
            ov.bomb_active = True
            switching_sk_pb = _apply_weapon_select_step(
                action, int(state.selected_item), _WEAPON_POWER_BOMB, ov
            )
            if not switching_sk_pb:
                action[BTN["Down"]] = 1 if (step_idx % 4 < 2) else 0

    # 2b. Descending enemy-dodge: steer laterally away from enemies directly below
    # while falling (covers both spin jump mtype=3 and normal fall mtype=6; skip when
    # Screw Attack spin-jumping since Screw Attack shreds enemies hitlessly).
    descending_enemy_close = False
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
        and (
            (-16.0 if (dir_y >= 0.25 and abs(enemy_rel_px[0]) <= 34.0) else 0.0)
            <= enemy_rel_px[1]
            <= (160.0 if dir_y >= 0.35 else 80.0)
        )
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
            # Only cross toward the enemy (-dodge) when the enemy is directly below
            # against the same wall; if it is >= 20px away, stay tucked against the
            # away-side wall instead of ping-ponging back into the enemy's path.
            chosen_dodge = (
                dodge
                if (dodge_clear or abs(enemy_rel_px[0]) >= 20.0)
                else (-dodge if alt_clear else 0)
            )
            if chosen_dodge != 0:
                if dir_y >= 0.25 and abs(enemy_rel_px[0]) <= 36.0 and enemy_rel_px[1] <= 32.0:
                    descending_enemy_close = True
                action[BTN["Right"]] = 1 if chosen_dodge > 0 else 0
                action[BTN["Left"]] = 1 if chosen_dodge < 0 else 0
                action[BTN["B"]] = 1

    # 2b2. Spike-lined 2-tile vertical shaft centering (upward & downward, e.g. Wasteland 0xB5D5):
    # when moving steeply vertically through a 2-tile pinch (solid, open, open, solid) flanked
    # by 0xA wall spikes, hold B=0 and center gently on the seam between the 2 open columns
    # (16px clear of both walls/spikes) so Samus neither scrapes wall spikes nor head-bonks lips.
    shaft_pinch_active = False
    if (
        has_field
        and not morphed
        and not near_elevator_pad
        and bomb_target_blk is None
        and super_block_blk is None
        and not shot_above
        and not shot_below
        and abs(dir_y) >= 0.55
        and not (goal_kind == "door" and dist_px <= 48.0)
    ):
        pinch_cx: int | None = None
        scan_dys = (-1, -2, -3, 0, 1) if dir_y < 0 else (1, 2, 3, 0, -1)
        for pdy in scan_dys:
            py_p = by + pdy
            if not (0 <= py_p < fh):
                continue
            for lx_p in (bx - 2, bx - 1, bx, bx + 1):
                rx_p = lx_p + 1
                if not (1 <= lx_p and rx_p < fw - 1):
                    continue
                if abs(sx - rx_p * TILE_PX) > 44:
                    continue
                if (
                    _tile_solid(lx_p - 1, py_p)
                    and not _tile_solid(lx_p, py_p)
                    and not _tile_solid(rx_p, py_p)
                    and _tile_solid(rx_p + 1, py_p)
                    and bool(field.traversable[py_p, lx_p])
                    and bool(field.traversable[py_p, rx_p])
                ):
                    # Require a genuine vertical spike-lined wall (>=2 stacked 0xA tiles on a
                    # shaft side) so horizontal floor/ceiling spikes never trigger shaft centering.
                    l_spike_cnt = sum(
                        1
                        for sdy in (-2, -1, 0, 1, 2)
                        if 0 <= py_p + sdy < fh
                        and int(field.res_clip[py_p + sdy, lx_p - 1]) == 0xA
                    )
                    r_spike_cnt = sum(
                        1
                        for sdy in (-2, -1, 0, 1, 2)
                        if 0 <= py_p + sdy < fh
                        and int(field.res_clip[py_p + sdy, rx_p + 1]) == 0xA
                    )
                    has_side_spike = l_spike_cnt >= 2 or r_spike_cnt >= 2
                    if has_side_spike:
                        pinch_cx = rx_p * TILE_PX
                        break
            if pinch_cx is not None:
                break
        if pinch_cx is not None:
            shaft_pinch_active = True
            piston_here = (
                shaft_piston_px is not None
                and abs(shaft_piston_px[0] - pinch_cx) <= 20
            )
            p_ey = shaft_piston_px[1] if piston_here and shaft_piston_px is not None else -9999
            pinch_rx = pinch_cx // TILE_PX
            pinch_lx = pinch_rx - 1
            left_alc_open = (
                pinch_lx - 1 >= 0
                and not _tile_solid(pinch_lx - 1, by)
                and int(field.res_clip[by, pinch_lx - 1]) != 0xA
            )
            right_alc_open = (
                pinch_rx + 1 < fw
                and not _tile_solid(pinch_rx + 1, by)
                and int(field.res_clip[by, pinch_rx + 1]) != 0xA
            )
            if dir_y > 0.0:
                piston_below = piston_here and (sy - 44 <= p_ey <= sy + 64)
                if not piston_below:
                    ov.piston_wait = False
                if piston_below:
                    left_alc_floor = left_alc_open and (
                        _tile_floor(pinch_lx - 1, min(fh - 1, by + 1))
                        or _tile_floor(pinch_lx - 1, min(fh - 1, by + 2))
                    )
                    right_alc_floor = right_alc_open and (
                        _tile_floor(pinch_rx + 1, min(fh - 1, by + 1))
                        or _tile_floor(pinch_rx + 1, min(fh - 1, by + 2))
                    )
                    action[BTN["A"]] = 0
                    action[BTN["B"]] = 0
                    if ov.piston_wait and grounded and abs(sx - pinch_cx) >= 24:
                        # Waiting safely on the side alcove ledge until the piston's spiked
                        # bottom (p_ey+12) rises >30px above Samus's head (sy-21).
                        action[BTN["Left"]] = 0
                        action[BTN["Right"]] = 0
                    elif 0 <= (p_ey - sy) <= 38 and (left_alc_floor or right_alc_floor) and (
                        ov.piston_wait or abs(sx - pinch_cx) <= 22
                    ):
                        # Riding the piston down alongside an open alcove with floor: step all the
                        # way onto the alcove ledge (ignoring any 1-frame seam drop at +/-16px).
                        ov.piston_wait = True
                        step_alc = -1 if left_alc_floor else 1
                        action[BTN["Right"]] = 1 if step_alc > 0 else 0
                        action[BTN["Left"]] = 1 if step_alc < 0 else 0
                    else:
                        if sx < pinch_cx - 3:
                            action[BTN["Right"]] = 1
                            action[BTN["Left"]] = 0
                        elif sx > pinch_cx + 3:
                            action[BTN["Left"]] = 1
                            action[BTN["Right"]] = 0
                        else:
                            action[BTN["Left"]] = 0
                            action[BTN["Right"]] = 0
                else:
                    # Descending clear of pistons: suppress Space Jump and center on pinch_cx.
                    action[BTN["A"]] = 0
                    action[BTN["B"]] = 0
                    if sx < pinch_cx - 3:
                        action[BTN["Right"]] = 1
                        action[BTN["Left"]] = 0
                    elif sx > pinch_cx + 3:
                        action[BTN["Left"]] = 1
                        action[BTN["Right"]] = 0
                    else:
                        action[BTN["Left"]] = 0
                        action[BTN["Right"]] = 0
            else:
                # Climbing UP inside a 2-tile spike-lined vertical shaft (e.g. Wasteland 0xB5D5):
                # 1. If a solid shaft piston blocks overhead (p_ey in [sy-72, sy+20]), duck into
                #    the nearest open non-spike side alcove (even from mid-air!) and wait calmly
                #    until the piston rises clear or drops past Samus.
                # 2. Otherwise, while airborne, gently center on pinch_cx with B=0 so Samus
                #    never drifts into the alternating left/right 0xA spike walls.
                p_hi_up = (sy + 12) if abs(sx - pinch_cx) >= 20 else (sy - 4)
                piston_above = piston_here and (sy - 72 <= p_ey <= p_hi_up)
                if piston_above:
                    ov.piston_wait = True
                    alc_dir_up = 0
                    for a_dy in (0, 1):
                        ay = by + a_dy
                        if not (0 <= ay < fh):
                            continue
                        l_o = (
                            pinch_lx - 1 >= 0
                            and not _tile_solid(pinch_lx - 1, ay)
                            and int(field.res_clip[ay, pinch_lx - 1]) != 0xA
                            and (
                                _tile_floor(pinch_lx - 1, min(fh - 1, ay + 1))
                                or _tile_floor(pinch_lx - 1, min(fh - 1, ay + 2))
                            )
                        )
                        r_o = (
                            pinch_rx + 1 < fw
                            and not _tile_solid(pinch_rx + 1, ay)
                            and int(field.res_clip[ay, pinch_rx + 1]) != 0xA
                            and (
                                _tile_floor(pinch_rx + 1, min(fh - 1, ay + 1))
                                or _tile_floor(pinch_rx + 1, min(fh - 1, ay + 2))
                            )
                        )
                        if l_o or r_o:
                            alc_dir_up = -1 if l_o else 1
                            break
                    action[BTN["A"]] = 0
                    action[BTN["B"]] = 0
                    if alc_dir_up != 0:
                        alc_x = pinch_cx + alc_dir_up * 30
                        if abs(sx - alc_x) <= 10:
                            action[BTN["Left"]] = 0
                            action[BTN["Right"]] = 0
                        else:
                            action[BTN["Right"]] = 1 if sx < alc_x else 0
                            action[BTN["Left"]] = 1 if sx > alc_x else 0
                    else:
                        if sx < pinch_cx - 2:
                            action[BTN["Right"]] = 1
                            action[BTN["Left"]] = 0
                        elif sx > pinch_cx + 2:
                            action[BTN["Left"]] = 1
                            action[BTN["Right"]] = 0
                        else:
                            action[BTN["Left"]] = 0
                            action[BTN["Right"]] = 0
                else:
                    ov.piston_wait = False
                    if not grounded and abs(sx - pinch_cx) <= 22:
                        # Predictive PD centering (3 frames lookahead) prevents momentum
                        # overshoot into alternating left/right 0xA spike walls.
                        vx_p = (sx - prev_sx) if prev_sx >= 0 else 0
                        sx_pred = sx + 3 * vx_p
                        action[BTN["B"]] = 0
                        if sx_pred < pinch_cx - 3:
                            action[BTN["Right"]] = 1
                            action[BTN["Left"]] = 0
                        elif sx_pred > pinch_cx + 3:
                            action[BTN["Left"]] = 1
                            action[BTN["Right"]] = 0
                        else:
                            action[BTN["Left"]] = 0
                            action[BTN["Right"]] = 0

    # 2b3. Horizontal corridor crushing piston (e.g. Wrecked Ship Main Shaft -> n8
    # treadmill crushers 0xDFFF/0xE03F): never jump up into an overhead piston, and
    # wait outside the crush zone while a piston directly ahead is low/descending.
    horiz_piston_active = False
    if (
        has_field
        and not shaft_pinch_active
        and shaft_piston_px is not None
        and not morphed
        and not near_elevator_pad
        and step_x != 0
        and abs(dir_y) < 0.45
    ):
        hp_ex, hp_ey = shaft_piston_px
        hp_ahead = (hp_ex - sx) * step_x
        hp_spike_next = (
            grounded
            and 0 <= bx + step_x < fw
            and int(field.res_clip[min(fh - 1, (sy + 21) // TILE_PX), bx + step_x]) == 0xA
        )
        if -28 <= hp_ahead <= 28 and (sy - 120 <= hp_ey <= sy + 24):
            horiz_piston_active = True
            ov.piston_wait = False
            if not hp_spike_next:
                action[BTN["A"]] = 0
            action[BTN["Up"]] = 0
            action[BTN["Down"]] = 0
            action[BTN["Right"]] = 1 if step_x > 0 else 0
            action[BTN["Left"]] = 1 if step_x < 0 else 0
            action[BTN["B"]] = 1
        elif 28 < hp_ahead <= 60 and (sy - 84 <= hp_ey <= sy + 24) and grounded:
            horiz_piston_active = True
            ov.piston_wait = True
            action[BTN["A"]] = 0
            action[BTN["Up"]] = 0
            action[BTN["Down"]] = 0
            action[BTN["B"]] = 0
            hp_foot = min(fh - 1, (sy + 21) // TILE_PX)
            hp_back_safe = (
                0 <= bx - step_x < fw
                and int(field.res_clip[hp_foot, bx - step_x]) != 0xA
                and int(field.res_clip[hp_foot, bx]) != 0xA
            )
            if hp_ahead < 40 and hp_back_safe:
                action[BTN["Right"]] = 1 if step_x < 0 else 0
                action[BTN["Left"]] = 1 if step_x > 0 else 0
            else:
                action[BTN["Right"]] = 0
                action[BTN["Left"]] = 0
        else:
            ov.piston_wait = False
    elif not shaft_pinch_active:
        ov.piston_wait = False

    # 2c. Grounded downward drop-ledge alignment: when compass points sharply down
    # (dir_y >= 0.75) and Samus is grounded near an open drop column, suppress spurious
    # raw-policy jumps and steer cleanly off the ledge lip into the open drop column.
    if (
        has_field
        and grounded
        and not morphed
        and not near_elevator_pad
        and not shaft_pinch_active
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
            _tile_floor(left_ft, foot_by_d) or _tile_floor(right_ft, foot_by_d)
        ):
            drop_cx = best_drop_tx * TILE_PX + 8
            if sx < drop_cx - 2:
                action[BTN["Right"]] = 1
                action[BTN["Left"]] = 0
            elif sx > drop_cx + 2:
                action[BTN["Left"]] = 1
                action[BTN["Right"]] = 0

    # 2d. Non-Space-Jump vertical climb: hold A through full jump ascent (so 4-5 tile ledges
    # never cut short after 7 frames) and kick off wall-jump contacts in shafts.
    if (
        not can_space_jump
        and has_field
        and not morphed
        and not near_elevator_pad
        and not horiz_piston_active
        and not low_tunnel_ahead
        and elev_tunnel_ty is None
        and bomb_target_blk is None
        and super_block_blk is None
        and not shot_above
        and not shot_below
        and not floor_door_below
        and not solid_blocker_ahead
        and not solid_blocker_above
        and not frozen_blocking_ahead
    ):
        pose_wj = int(state.pose)
        mtype_wj = int(state.movement_type)
        foot_by_wj = min(fh - 1, (sy + 21) // TILE_PX)
        # Preserve carry-over run speed (e.g. leaveWithRunway -> comeInRunning across
        # The Moat) even during a brief door-entry drop onto a slope so sprint momentum
        # is never lost before the cliff lip jump.
        carrying_run = (
            step_x != 0
            and not wall_ahead
            and (
                int(state.velocity_x) >= 2
                or int(getattr(state, "momentum_x", 0)) >= 1
                or pose_wj in (0x09, 0x0A, 0x0B, 0x0C)
            )
            and (
                (step_x > 0 and int(state.facing) == ram.FACING_RIGHT)
                or (step_x < 0 and int(state.facing) == ram.FACING_LEFT)
            )
        )
        if carrying_run and dir_y < 0.35:
            action[BTN["Right"]] = 1 if step_x > 0 else 0
            action[BTN["Left"]] = 1 if step_x < 0 else 0
            action[BTN["B"]] = 1
        air_floor_spike = (
            not grounded
            and dir_y < 0.45
            and any(
                0 <= bx + sk < fw
                and 0 <= foot_by_wj + fk < fh
                and int(field.res_clip[foot_by_wj + fk, bx + sk]) == 0xA
                for sk in (0, step_x)
                for fk in (0, 1, 2)
            )
        )
        ceil_spike_close = any(
            0 <= bx_cs < fw
            and 0 <= by - ck < fh
            and int(field.res_clip[by - ck, bx_cs]) == 0xA
            for bx_cs in ((bx, bx + step_x, bx + 2 * step_x) if step_x != 0 else (bx,))
            for ck in (1, 2, 3)
        )
        pit_or_hazard_air = (
            (
                (not floor_close_below and dir_y < 0.72)
                or ((pit_ahead or air_floor_spike or in_hazard_liquid or near_hazard_liquid) and dir_y < 0.35)
            )
        )
        if (
            in_hazard_liquid
            and not morphed
            and not crouched
            and hazard_y is not None
            and (
                grounded
                or mtype_wj in (0, 1, 24)
                or (int(state.vertical_direction) == 2 and sy >= hazard_y - 4)
            )
        ):
            # Immediately jump out of Acid or suitless Lava (including mt=24 sinking) before
            # falling into airborne wall-jump/pit branches.
            esc_dir_hz = step_x if step_x != 0 else (1 if dir_x >= 0.0 else -1)
            action[BTN["Right"]] = 1 if esc_dir_hz > 0 else 0
            action[BTN["Left"]] = 1 if esc_dir_hz < 0 else 0
            action[BTN["B"]] = 1
            action[BTN["Up"]] = 0
            action[BTN["Down"]] = 0
            action[BTN["X"]] = 0
            action[BTN["A"]] = 0 if ov.prev_a_held else 1
        elif not grounded and (
            dir_y < -0.20
            or pit_or_hazard_air
            or (
                int(state.vertical_direction) == 1
                and dir_y <= 0.0
                and not floor_close_below
                and not ceil_blocked
                and not ceil_spike_close
            )
        ):
            # Detect an actual mid-air head-bonk against an overhang lip (solid/ceil-slope
            # 1-2 tiles above head at apex vd==2, vy==0, e.g. Big Pink (35,99) or Climb (25,134)):
            # record the clear side so on landing Samus walks 2 tiles out from under the lip!
            if (
                dir_y <= -0.25
                and int(state.vertical_direction) == 2
                and int(state.velocity_y) <= 1
                and any(
                    by >= ck
                    and (
                        int(field.res_clip[by - ck, bx]) in (0x1, 0x8, 0xA, 0xE)
                        or bool(field.ceil_slope[by - ck, bx])
                    )
                    for ck in (1, 2)
                )
            ):
                for bx_o in ((step_x, -step_x) if step_x != 0 else (1, -1)):
                    if any(
                        0 <= bx + bx_o * sd < fw
                        and not _tile_solid(bx + bx_o * sd, by)
                        and not any(
                            by >= ck
                            and (
                                int(field.res_clip[by - ck, bx + bx_o * sd]) in (0x1, 0x8, 0xA, 0xE)
                                or bool(field.ceil_slope[by - ck, bx + bx_o * sd])
                            )
                            for ck in (1, 2)
                        )
                        for sd in (1, 2)
                    ):
                        ov.head_bonk_x = sx
                        ov.head_bonk_dir = bx_o
                        ov.head_bonk_ticks = 45
                        break
            if int(state.vertical_direction) == 1 and not ceil_blocked and not ceil_spike_close and (not spike_ahead_above or air_floor_spike):
                if in_quicksand and int(state.velocity_y) <= 1:
                    # In quicksand / falling sand (3/80..85), Super Metroid sinks Samus while
                    # keeping vd==1 and vy<=1; pulse A on rising edges so she jumps out instead
                    # of sinking continuously into floor doors (e.g. Botwoon Energy Tank Room).
                    action[BTN["A"]] = 0 if ov.prev_a_held else 1
                else:
                    action[BTN["A"]] = 1
                action[BTN["Up"]] = 0
                action[BTN["Down"]] = 0
            elif int(state.vertical_direction) == 1 and ceil_spike_close and hazard_y is not None:
                # Rising directly into overhead 0xA ceiling spikes over Lava/Acid without Space Jump
                # (e.g. Spiky Platforms Tunnel): cut jump height immediately!
                action[BTN["A"]] = 0
            if (
                mtype_wj in (_SPIN_JUMP_MTYPE, _WALL_JUMP_MTYPE)
                and dist_px > 48.0
                and not shot_aligned_ahead
                and (pit_or_hazard_air or dir_y <= -0.25)
            ):
                # Never let the raw policy tap X/Up/Down mid-air and break Spin Jump
                # during a pit crossing or non-Space-Jump wall-jump climb!
                action[BTN["Up"]] = 0
                action[BTN["Down"]] = 0
                action[BTN["X"]] = 0
            if pit_or_hazard_air and step_x != 0 and not descending_enemy_close:
                action[BTN["Right"]] = 1 if step_x > 0 else 0
                action[BTN["Left"]] = 1 if step_x < 0 else 0
                action[BTN["B"]] = 1
            if (
                in_suitless_water
                and mtype_wj == _SPIN_JUMP_MTYPE
                and int(state.vertical_direction) == 1
                and pose_wj in (0x19, 0x1A)
            ):
                # Underwater without Gravity, reversing horizontal direction mid-ascent kills
                # all momentum under heavy water drag; commit to the jump arc until apex
                # unless directly blocked by a wall ahead or compass strongly opposes spin_dir
                # (prevents infinite right-wall loops like Aqueduct n5->n4).
                uw_spin_dir = 1 if pose_wj == 0x19 else -1
                uw_wall_ahead = (
                    0 <= bx + uw_spin_dir < fw
                    and (
                        _tile_solid(bx + uw_spin_dir, by)
                        or (by > 0 and _tile_solid(bx + uw_spin_dir, by - 1))
                    )
                )
                if not uw_wall_ahead and (uw_spin_dir * dir_x >= -0.85):
                    action[BTN["Right"]] = 1 if uw_spin_dir > 0 else 0
                    action[BTN["Left"]] = 1 if uw_spin_dir < 0 else 0
                    action[BTN["B"]] = 1
                    action[BTN["A"]] = 1 if not ceil_blocked else 0
            # If Samus has cleared a solid ledge top beside her (feet actually above the ledge
            # top, sy <= (by+1)*16 - 14!) that is strictly closer to the goal, steer straight
            # onto that ledge and exit single-wall cycling!
            cleared_ledge_dir = 0
            feet_cleared_ledge = sy <= (by + 1) * TILE_PX - 14
            if feet_cleared_ledge and dir_y < (0.35 if sy <= target_px[1] + 48 else -0.15):
                cur_d_wj = float(field.dist_grid[by, bx])
                cand_lds = (step_x, -step_x) if step_x != 0 else (-1, 1)
                for ld_x in cand_lds:
                    if ov.wj_away_ticks > 0 and ld_x == ov.wj_wall_side:
                        continue
                    nx_l = bx + ld_x
                    if (
                        0 <= nx_l < fw
                        and not _tile_solid(nx_l, by)
                        and (by - 1 < 0 or not _tile_solid(nx_l, by - 1))
                        and (by + 1 < fh and _tile_floor(nx_l, by + 1) and int(field.res_clip[by + 1, nx_l]) != 0xA)
                        and float(field.dist_grid[by, nx_l]) < cur_d_wj
                    ):
                        cleared_ledge_dir = ld_x
                        break
            if cleared_ledge_dir != 0 and (abs(dir_x) <= 0.45 or cleared_ledge_dir == step_x):
                ov.wj_wall_side = 0
                ov.wj_away_ticks = 0
                action[BTN["Right"]] = 1 if cleared_ledge_dir > 0 else 0
                action[BTN["Left"]] = 1 if cleared_ledge_dir < 0 else 0
                action[BTN["B"]] = 1
            # Real climbable wall helper: exclude non-target 0x9 exterior doors, their door caps,
            # and 0xA spikes so wall-jump never launches Samus through an open wrong door
            # (e.g. Wrecked Ship Main Shaft n6->n1/n4) or into wall spikes.
            def _tile_climb_wall(tx_cw: int, ty_cw: int) -> bool:
                if not (0 <= tx_cw < fw and 0 <= ty_cw < fh):
                    return True
                if not _tile_solid(tx_cw, ty_cw):
                    return False
                rc_cw = int(field.res_clip[ty_cw, tx_cw])
                if rc_cw in (0x9, 0xA):
                    return False
                if rc_cw == 0xC and field.res_bts is not None and 0x40 <= int(field.res_bts[ty_cw, tx_cw]) <= 0x43:
                    return False
                return True

            # Elevated 2-tile-tall horizontal corridor mouth (e.g. Green Hill Zone item alcove
            # rows 23..24 above drop pit): if airborne with Morph beside an elevated 2-tile opening
            # that advances dist_grid, steer cleanly or mid-air morph in instead of wall-jumping away.
            elev_2tile_mouth_dir = 0
            by_c = max(0, min(fh - 1, sy // TILE_PX))
            if (
                caps.morph
                and step_x != 0
                and abs(dir_y) < 0.70
                and abs(dir_x) >= 0.45
                and 0 <= bx + step_x < fw
                and 2 <= by_c < fh - 1
            ):
                ax_2t = bx + step_x
                cur_d_2t = float(field.dist_grid[by, bx])
                for cand_2y in (by_c, by_c - 1, by_c + 1, by):
                    if (
                        2 <= cand_2y < fh - 1
                        and not _tile_solid(ax_2t, cand_2y)
                        and not _tile_solid(ax_2t, cand_2y - 1)
                        and _tile_solid(ax_2t, cand_2y - 2)
                        and _tile_solid(ax_2t, cand_2y + 1)
                        and not _tile_solid(bx, cand_2y + 1)
                        and bool(field.traversable[cand_2y, ax_2t])
                        and float(field.dist_grid[cand_2y, ax_2t]) < cur_d_2t
                    ):
                        elev_2tile_mouth_dir = step_x
                        if (cand_2y - 1) * TILE_PX <= sy <= cand_2y * TILE_PX + 10:
                            elev_tunnel_ty = cand_2y
                            elev_tunnel_step_x = step_x
                            elev_tunnel_needs_shot = False
                        break

            # Exit single-wall cycling cleanly when hitting a shaft roof or horizontal corridor exit
            # with walkable floor (never abort mid-fall over an open pit before catching the wall!).
            wj_exit_floor = (
                step_x != 0
                and 0 <= bx + step_x < fw
                and (
                    (by + 1 < fh and _tile_floor(bx + step_x, by + 1))
                    or (by + 2 < fh and _tile_floor(bx + step_x, by + 2))
                )
            )
            wj_exit_horiz = (
                ov.wj_wall_side != 0
                and (
                    (ceil_blocked and abs(dir_x) > 0.50 and dir_y > -0.35)
                    or (
                        wj_exit_floor
                        and dir_y > -0.15
                        and abs(dir_x) >= 0.75
                        and step_x == -ov.wj_wall_side
                    )
                )
            )
            if wj_exit_horiz or elev_2tile_mouth_dir != 0:
                ov.wj_wall_side = 0
                ov.wj_away_ticks = 0

            want_wj_climb = (
                caps.wall_jump
                and not in_suitless_water
                and not in_drop_chute
                and not drop_into_door
                and cleared_ledge_dir == 0
                and not wj_exit_horiz
                and elev_2tile_mouth_dir == 0
                and mtype_wj in (_SPIN_JUMP_MTYPE, _WALL_JUMP_MTYPE)
                and (
                    dir_y <= -0.35
                    or (
                        (
                            ov.wj_wall_side != 0
                            or ov.wj_kick_cooldown > 0
                            or ov.wj_rel_ticks > 0
                            or ov.wj_kick_dir != 0
                            or mtype_wj == _WALL_JUMP_MTYPE
                        )
                        and (sy > target_px[1] + 24 or dir_y <= -0.15)
                        and dir_y < 0.45
                    )
                    or (
                        dir_y <= -0.18
                        and (
                            wall_ahead
                            or (field.high_air_mask is not None and bool(field.high_air_mask[by, bx]))
                            or (sy > target_px[1] + 48 and not floor_close_below)
                        )
                    )
                )
            )
            if want_wj_climb:
                def _has_wall_within(wdir: int, max_tiles: int = 5) -> bool:
                    return any(
                        0 <= bx + wdir * wd < fw
                        and (
                            _tile_climb_wall(bx + wdir * wd, by)
                            or (by > 0 and _tile_climb_wall(bx + wdir * wd, by - 1))
                        )
                        for wd in range(1, max_tiles + 1)
                    )

                def _has_vertical_wall_within(wdir: int, max_tiles: int = 2) -> bool:
                    return any(
                        0 <= bx + wdir * wd < fw
                        and by >= 2
                        and (
                            (_tile_climb_wall(bx + wdir * wd, by) and _tile_climb_wall(bx + wdir * wd, by - 1))
                            or (_tile_climb_wall(bx + wdir * wd, by - 1) and _tile_climb_wall(bx + wdir * wd, by - 2))
                        )
                        for wd in range(1, max_tiles + 1)
                    )

                def _overhead_blocked_at(tx_o: int, max_ck: int = 4) -> bool:
                    return any(
                        by >= ck
                        and (
                            int(field.res_clip[by - ck, tx_o]) in (0x8, 0xA, 0xE)
                            or bool(field.ceil_slope[by - ck, tx_o])
                        )
                        for ck in range(1, max_ck + 1)
                    )

                def _wall_overhang_above(
                    away_d: int,
                    *,
                    require_wall_touch: bool = True,
                    include_trail: bool = True,
                    max_ck: int = 4,
                ) -> bool:
                    # True when a non-breakable solid or ceiling-slope overhang lip sits directly
                    # above Samus's center OR (while rising) trailing shoulder (sx - away_d*9)
                    # within a wall-jump height while open sky lies 1-3 tiles further in away_d.
                    if require_wall_touch and not (
                        0 <= bx - away_d < fw and _tile_climb_wall(bx - away_d, by)
                    ):
                        return False
                    trail_tx = max(0, min(fw - 1, (sx - away_d * 9) // TILE_PX))
                    blocked_here = _overhead_blocked_at(bx, max_ck) or (
                        include_trail
                        and trail_tx != bx
                        and not _tile_solid(trail_tx, by)
                        and _overhead_blocked_at(trail_tx, max_ck)
                    )
                    if not blocked_here:
                        return False
                    has_ceil_slope_oh = any(
                        by >= ck
                        and (
                            bool(field.ceil_slope[by - ck, bx])
                            or (
                                include_trail
                                and trail_tx != bx
                                and bool(field.ceil_slope[by - ck, trail_tx])
                            )
                        )
                        for ck in range(1, max_ck + 1)
                    )
                    max_sd = 5 if has_ceil_slope_oh else 3
                    return any(
                        0 <= bx + away_d * sd < fw
                        and not _tile_solid(bx + away_d * sd, by)
                        and not _overhead_blocked_at(bx + away_d * sd, 3)
                        for sd in range(1, max_sd + 1)
                    )

                def _commit_wj_kick(kdir: int) -> None:
                    # Exact NTSC wall-jump kick (matches skills._try_closed_loop_walljump_climb):
                    # NO B button in air on clean single-wall climbs so arcs stay tight (~12px)
                    # and snap back onto the same wall +56px higher; hold B when kicking past a
                    # ceiling/slope overhang, breaking a head-bonk loop, or flying onto an opposite ledge.
                    if (
                        ov.wj_bonk_best_y == 0
                        or sy <= ov.wj_bonk_best_y - 16
                        or sy >= ov.wj_bonk_best_y + 48
                    ):
                        ov.wj_bonk_best_y = sy
                        ov.wj_bonk_count = 0
                    else:
                        ov.wj_bonk_count += 1
                    overhang_k = _wall_overhang_above(kdir, require_wall_touch=True, max_ck=4)
                    bonk_escape_k = ov.wj_bonk_count >= 3
                    def _has_landing_ledge(ldir: int) -> bool:
                        return any(
                            0 <= bx + ldir * ld < fw
                            and 1 <= by + ly < fh
                            and _tile_floor(bx + ldir * ld, by + ly)
                            and int(field.res_clip[by + ly, bx + ldir * ld]) != 0xA
                            and not _tile_solid(bx + ldir * ld, by + ly - 1)
                            for ld in (1, 2, 3, 4)
                            for ly in (-2, -1, 0, 1)
                        )
                    want_fly_across = (
                        (dir_x * kdir >= 0.85 and abs(dir_y) <= 0.25)
                        or (
                            (dir_x * kdir >= 0.45)
                            and (dir_y > -0.92)
                            and _has_landing_ledge(kdir)
                        )
                    )
                    full_arc_k = overhang_k or bonk_escape_k or want_fly_across
                    action[BTN["Right"]] = 1 if kdir > 0 else 0
                    action[BTN["Left"]] = 1 if kdir < 0 else 0
                    action[BTN["B"]] = 1 if full_arc_k else 0
                    action[BTN["A"]] = 1
                    action[BTN["Up"]] = 0
                    action[BTN["Down"]] = 0
                    action[BTN["X"]] = 0
                    ov.wj_kick_dir = 0
                    ov.wj_rel_ticks = 0
                    ov.wj_kick_cooldown = 9
                    overhang_has_ceil_slope = any(
                        by >= ck and bool(field.ceil_slope[by - ck, bx])
                        for ck in (1, 2, 3, 4)
                    )
                    if bonk_escape_k or (
                        overhang_k
                        and (overhang_has_ceil_slope or _has_wall_within(kdir, 5) or want_fly_across)
                    ):
                        ov.wj_escape_dir = kdir
                        ov.wj_escape_ticks = 14
                        ov.wj_bonk_count = 0
                        ov.wj_wall_side = 0
                        ov.wj_away_ticks = 0
                    elif overhang_k:
                        ov.wj_wall_side = -kdir
                        ov.wj_away_ticks = 7
                    elif want_fly_across:
                        ov.wj_wall_side = 0
                        ov.wj_away_ticks = 0
                    elif not _has_vertical_wall_within(kdir, 2):
                        ov.wj_wall_side = -kdir
                        ov.wj_away_ticks = 6
                    else:
                        ov.wj_wall_side = 0
                        ov.wj_away_ticks = 0

                if pose_wj == 0x83 and ov.wj_kick_cooldown == 0 and (
                    mtype_wj != _WALL_JUMP_MTYPE
                    or (bx > 0 and _tile_climb_wall(bx - 1, by) and (sx % TILE_PX) <= 10)
                ):
                    rising_fast_wj = int(state.vertical_direction) == 1 and int(state.velocity_y) >= 4
                    if ov.prev_a_held and not rising_fast_wj:
                        action[BTN["Right"]] = 1
                        action[BTN["Left"]] = 0
                        action[BTN["B"]] = 0
                        action[BTN["A"]] = 0
                        ov.wj_kick_dir = 1
                        ov.wj_rel_ticks = 0
                    else:
                        _commit_wj_kick(1)
                elif pose_wj == 0x84 and ov.wj_kick_cooldown == 0 and (
                    mtype_wj != _WALL_JUMP_MTYPE
                    or (bx + 1 < fw and _tile_climb_wall(bx + 1, by) and (sx % TILE_PX) >= 6)
                ):
                    rising_fast_wj = int(state.vertical_direction) == 1 and int(state.velocity_y) >= 4
                    if ov.prev_a_held and not rising_fast_wj:
                        action[BTN["Left"]] = 1
                        action[BTN["Right"]] = 0
                        action[BTN["B"]] = 0
                        action[BTN["A"]] = 0
                        ov.wj_kick_dir = -1
                        ov.wj_rel_ticks = 0
                    else:
                        _commit_wj_kick(-1)
                elif ov.wj_rel_ticks > 0 and ov.wj_kick_dir != 0:
                    # Frame 2 of 2-frame wall-latch release (away, A=0, B=0).
                    ov.wj_rel_ticks -= 1
                    action[BTN["Right"]] = 1 if ov.wj_kick_dir > 0 else 0
                    action[BTN["Left"]] = 1 if ov.wj_kick_dir < 0 else 0
                    action[BTN["B"]] = 0
                    action[BTN["A"]] = 0
                    action[BTN["Up"]] = 0
                    action[BTN["Down"]] = 0
                    action[BTN["X"]] = 0
                elif ov.wj_kick_dir != 0:
                    _commit_wj_kick(ov.wj_kick_dir)
                elif (
                    mtype_wj == _SPIN_JUMP_MTYPE
                    and int(state.vertical_direction) == 2
                    and int(state.velocity_y) == 0
                    and by + 1 < fh
                    and bool(field.floor_slope[by + 1, bx])
                ):
                    # Spin-jumping downward at vy==0 directly over a floor slope causes Samus
                    # to slide slowly in spin-jump for ~80f without landing or wall-jumping
                    # (Hi Jump E-Tank, Fish Tank): release A/dir so she lands cleanly.
                    action[BTN["A"]] = 0
                    action[BTN["B"]] = 0
                    action[BTN["Left"]] = 0
                    action[BTN["Right"]] = 0
                else:
                    lx_t = max(0, (sx - 10) // TILE_PX)
                    rx_t = min(fw - 1, (sx + 10) // TILE_PX)
                    # Require at least one wall tile at torso/head height (wy in (-1, 0)) and
                    # skip 1-tile-tall floating stepping platforms when compass wants to land ON them!
                    def _is_touch_wall(tx_w: int, wall_side: int) -> bool:
                        has_torso_wall = any(
                            0 <= by + wy < fh and _tile_climb_wall(tx_w, by + wy)
                            for wy in (-1, 0)
                        )
                        has_slope_wall = (
                            0 <= by < fh
                            and int(field.res_clip[by, tx_w]) == 0x1
                            and by + 1 < fh
                            and _tile_climb_wall(tx_w, by + 1)
                        )
                        if not (has_torso_wall or has_slope_wall):
                            return False
                        # 1-tile stepping ledge at by only (open above & below): don't kick away
                        # when the compass points toward that ledge (e.g. Big Pink (58,62)).
                        if (
                            0 <= by < fh
                            and _tile_climb_wall(tx_w, by)
                            and (by - 1 < 0 or not _tile_climb_wall(tx_w, by - 1))
                            and (by + 1 >= fh or not _tile_climb_wall(tx_w, by + 1))
                            and dir_x * wall_side > 0.25
                        ):
                            return False
                        return True

                    touch_l = (
                        (_is_touch_wall(bx - 1, -1) and (sx % TILE_PX) <= 10)
                        or (lx_t != bx and _is_touch_wall(lx_t, -1))
                    )
                    touch_r = (
                        (_is_touch_wall(bx + 1, 1) and (sx % TILE_PX) >= 6)
                        or (rx_t != bx and _is_touch_wall(rx_t, 1))
                    )
                    just_launched_wj = (
                        same_y_prev
                        and int(state.vertical_direction) == 1
                        and int(state.velocity_y) >= 4
                    )
                    if (
                        ov.wj_kick_cooldown == 0
                        and same_x_prev
                        and not just_launched_wj
                        and touch_l
                        and not touch_r
                    ):
                        ov.wj_escape_ticks = 0
                        ov.wj_escape_dir = 0
                        action[BTN["Right"]] = 1
                        action[BTN["Left"]] = 0
                        action[BTN["B"]] = 0
                        action[BTN["A"]] = 0
                        action[BTN["X"]] = 0
                        ov.wj_kick_dir = 1
                        ov.wj_rel_ticks = 1
                    elif (
                        ov.wj_kick_cooldown == 0
                        and same_x_prev
                        and not just_launched_wj
                        and touch_r
                        and not touch_l
                    ):
                        ov.wj_escape_ticks = 0
                        ov.wj_escape_dir = 0
                        action[BTN["Left"]] = 1
                        action[BTN["Right"]] = 0
                        action[BTN["B"]] = 0
                        action[BTN["A"]] = 0
                        action[BTN["X"]] = 0
                        ov.wj_kick_dir = -1
                        ov.wj_rel_ticks = 1
                    elif ov.wj_escape_ticks > 0 and ov.wj_escape_dir != 0:
                        # Escaping a ceiling/slope overhang head-bonk loop (Parlor n5, Main Street):
                        # fly away from the wall until clear overhead, keeping flight across to an
                        # opposite chute wall (within 4 tiles) instead of stopping in mid-air!
                        has_opp_wall_esc = _has_vertical_wall_within(ov.wj_escape_dir, 4)
                        if (
                            ov.wj_escape_ticks <= 8
                            and not _overhead_blocked_at(bx, 3)
                            and dir_x * ov.wj_escape_dir < 0.40
                            and (not has_opp_wall_esc or int(state.vertical_direction) == 2)
                        ):
                            ov.wj_escape_ticks = 0
                            ov.wj_escape_dir = 0
                        else:
                            # Keep flying clear while still directly under a wide ceiling-slope
                            # overhang (e.g. Fish Tank 4-tile slope) instead of expiring mid-roof.
                            if (
                                ov.wj_escape_ticks <= 2
                                and _overhead_blocked_at(bx, 3)
                                and 0 <= bx + ov.wj_escape_dir < fw
                                and not _tile_solid(bx + ov.wj_escape_dir, by)
                            ):
                                ov.wj_escape_ticks = 3
                            action[BTN["Right"]] = 1 if ov.wj_escape_dir > 0 else 0
                            action[BTN["Left"]] = 1 if ov.wj_escape_dir < 0 else 0
                            action[BTN["B"]] = 1
                            action[BTN["A"]] = 1 if int(state.vertical_direction) == 1 else 0
                            action[BTN["Up"]] = 0
                            action[BTN["Down"]] = 0
                            action[BTN["X"]] = 0
                    elif ov.wj_wall_side != 0:
                        # Single-wall climbing: hold away+A (no B) for wj_away_ticks, then
                        # immediately reverse back onto the same wall holding A (no B)!
                        # If rising AND the BFS compass wants to cross to an opposite ledge
                        # (e.g. Big Pink (61,65)->(58,61)), fly the full B+away+A arc onto it!
                        rising_wj = int(state.vertical_direction) == 1
                        fly_to_opp_ledge = (
                            rising_wj
                            and (
                                (dir_x * (-ov.wj_wall_side) >= 0.85 and abs(dir_y) <= 0.25)
                                or (
                                    (dir_x * (-ov.wj_wall_side) >= 0.40)
                                    and (dir_y > -0.92)
                                    and any(
                                        0 <= bx - ov.wj_wall_side * ld < fw
                                        and 1 <= by + ly < fh
                                        and _tile_floor(bx - ov.wj_wall_side * ld, by + ly)
                                        and int(field.res_clip[by + ly, bx - ov.wj_wall_side * ld]) != 0xA
                                        and not _tile_solid(bx - ov.wj_wall_side * ld, by + ly - 1)
                                        for ld in (1, 2, 3, 4)
                                        for ly in (-2, -1, 0, 1)
                                    )
                                )
                            )
                        )
                        overhang_now = rising_wj and _wall_overhang_above(
                            -ov.wj_wall_side,
                            require_wall_touch=False,
                            include_trail=True,
                            max_ck=4,
                        )
                        old_col_tx = bx + ov.wj_wall_side
                        opp_chute_wall = any(
                            0 <= bx - ov.wj_wall_side * wd < fw
                            and by >= 2
                            and _tile_climb_wall(bx - ov.wj_wall_side * wd, by - 1)
                            and _tile_climb_wall(bx - ov.wj_wall_side * wd, by - 2)
                            for wd in range(1, 5)
                        )
                        old_col_ceil_slope = any(
                            by >= ck_s and bool(field.ceil_slope[by - ck_s, old_col_tx])
                            for ck_s in (1, 2, 3)
                        ) if (0 <= old_col_tx < fw) else False
                        old_wall_capped = (
                            rising_wj
                            and not overhang_now
                            and 0 <= old_col_tx < fw
                            and not _tile_solid(old_col_tx, by)
                            and _overhead_blocked_at(old_col_tx, 3)
                            and not _overhead_blocked_at(bx, 3)
                            and (
                                opp_chute_wall
                                or (
                                    old_col_ceil_slope
                                    and dir_x * (-ov.wj_wall_side) >= -0.25
                                    and by >= 2
                                    and float(field.dist_grid[by - 2, bx]) < float(field.dist_grid[by, bx])
                                )
                            )
                        )
                        if old_wall_capped or fly_to_opp_ledge:
                            steer_sw = -ov.wj_wall_side
                            ov.wj_wall_side = 0
                            ov.wj_away_ticks = 0
                            action[BTN["Right"]] = 1 if steer_sw > 0 else 0
                            action[BTN["Left"]] = 1 if steer_sw < 0 else 0
                            action[BTN["B"]] = 1
                            action[BTN["A"]] = 1
                        else:
                            if (ov.wj_away_ticks > 0 and rising_wj) or overhang_now:
                                steer_sw = -ov.wj_wall_side
                            else:
                                steer_sw = ov.wj_wall_side
                            action[BTN["Right"]] = 1 if steer_sw > 0 else 0
                            action[BTN["Left"]] = 1 if steer_sw < 0 else 0
                            action[BTN["B"]] = 1 if overhang_now else 0
                            action[BTN["A"]] = 1
                    elif (
                        (abs(dir_x) <= 0.45 or (dir_y <= -0.60 and abs(dir_x) <= 0.70))
                        and not (
                            abs(dir_x) > 0.04
                            and any(
                                by - ovk >= 0
                                and (
                                    _tile_solid(bx, by - ovk)
                                    or bool(field.ceil_slope[by - ovk, bx])
                                )
                                for ovk in (1, 2, 3)
                            )
                        )
                    ):
                        spin_dir = (
                            1
                            if pose_wj in (0x19, 0x1B, 0x81, 0x83)
                            else (
                                -1
                                if pose_wj in (0x1A, 0x1C, 0x82, 0x84)
                                else (1 if int(state.facing) == ram.FACING_RIGHT else -1)
                            )
                        )
                        wall_spin = _has_wall_within(spin_dir, 5)
                        wall_back = _has_wall_within(-spin_dir, 5)
                        def _has_wj_ledge(ldir: int) -> bool:
                            return any(
                                0 <= bx + ldir * ld < fw
                                and 1 <= by + ly < fh
                                and _tile_floor(bx + ldir * ld, by + ly)
                                and int(field.res_clip[by + ly, bx + ldir * ld]) != 0xA
                                and not _tile_solid(bx + ldir * ld, by + ly - 1)
                                for ld in (1, 2, 3, 4)
                                for ly in (
                                    (0, 1, 2)
                                    if int(state.vertical_direction) == 2
                                    else (-2, -1, 0, 1)
                                )
                            )

                        if wall_spin and not (
                            int(state.vertical_direction) == 1
                            and dir_x * (-spin_dir) >= 0.60
                            and not _has_wall_within(spin_dir, 2)
                            and _has_wj_ledge(-spin_dir)
                        ):
                            action[BTN["Right"]] = 1 if spin_dir > 0 else 0
                            action[BTN["Left"]] = 1 if spin_dir < 0 else 0
                            action[BTN["B"]] = 0 if _has_wall_within(spin_dir, 2) else 1
                            action[BTN["A"]] = 1
                        elif wall_back and not (
                            dir_x * spin_dir >= 0.45
                            and (
                                (int(state.vertical_direction) == 1 and int(state.velocity_y) >= 4)
                                or _has_wj_ledge(spin_dir)
                            )
                        ):
                            action[BTN["Right"]] = 1 if -spin_dir > 0 else 0
                            action[BTN["Left"]] = 1 if -spin_dir < 0 else 0
                            action[BTN["B"]] = 0 if _has_wall_within(-spin_dir, 2) else 1
                            action[BTN["A"]] = 1
            elif (
                int(state.vertical_direction) == 2
                and not in_suitless_water
                and any(
                    0 <= by + sk_y < fh and int(field.res_clip[by + sk_y, bx]) == 0xA
                    for sk_y in (1, 2, 3)
                )
            ):
                # Falling directly onto 0xA floor spikes (e.g. Bubble Mountain n8):
                # steer immediately onto the nearest non-spike safe floor tile!
                safe_sp_dir = 0
                for d_sp in (1, 2, 3):
                    for s_sp in ((step_x, -step_x) if step_x != 0 else (-1, 1)):
                        tx_sp = bx + s_sp * d_sp
                        if not (0 <= tx_sp < fw) or _tile_solid(tx_sp, by):
                            continue
                        if any(
                            0 <= by + fy_sp < fh
                            and _tile_floor(tx_sp, by + fy_sp)
                            and int(field.res_clip[by + fy_sp, tx_sp]) != 0xA
                            for fy_sp in (1, 2, 3)
                        ):
                            safe_sp_dir = s_sp
                            break
                    if safe_sp_dir != 0:
                        break
                if safe_sp_dir != 0:
                    action[BTN["Right"]] = 1 if safe_sp_dir > 0 else 0
                    action[BTN["Left"]] = 1 if safe_sp_dir < 0 else 0
                    action[BTN["B"]] = 1
        elif (
            grounded
            and dir_y <= -0.25
            and not ceil_2tile_blocked
            and (
                crouched
                or pose_wj in (0x35, 0x36, 0x37, 0x38)
                or (in_narrow_pit and pose_wj in (0x3D, 0x3E))
            )
        ):
            # Finish standing up from crouch / unmorph-transition poses (0x35..0x38, 0x3D..0x3E)
            # inside vertical openings/chimneys instead of stalling half-morphed (Botwoon E-Tank).
            action[BTN["Left"]] = 0
            action[BTN["Right"]] = 0
            action[BTN["Down"]] = 0
            action[BTN["A"]] = 0
            action[BTN["B"]] = 0
            action[BTN["X"]] = 0
            action[BTN["Up"]] = 0 if ov.prev_up_held else 1
        elif not crouched and (
            (grounded and (in_hazard_liquid or in_quicksand))
            or (
                in_hazard_liquid
                and not morphed
                and hazard_y is not None
                and (
                    mtype_wj in (0, 1, 24)
                    or (int(state.vertical_direction) == 2 and sy >= hazard_y - 4)
                )
            )
        ):
            # Immediately jump out of Acid, suitless Lava (including mt=24 sinking), or quicksand.
            esc_dir = step_x if step_x != 0 else (1 if dir_x >= 0.0 else -1)
            action[BTN["Right"]] = 1 if esc_dir > 0 else 0
            action[BTN["Left"]] = 1 if esc_dir < 0 else 0
            action[BTN["B"]] = 1
            action[BTN["Up"]] = 0
            action[BTN["Down"]] = 0
            action[BTN["X"]] = 0
            action[BTN["A"]] = 0 if ov.prev_a_held else 1
        elif (
            grounded
            and not crouched
            and step_x != 0
            and dir_y < 0.35
            and not ceil_blocked
            and not wall_ahead
            and (
                (
                    not _tile_floor(bx + step_x, foot_by_wj)
                    and not (foot_by_wj + 1 < fh and _tile_floor(bx + step_x, foot_by_wj + 1))
                )
                or (
                    0 <= bx + step_x < fw
                    and int(field.res_clip[foot_by_wj, bx + step_x]) == 0xA
                    and not ceil_spike_close
                )
            )
        ):
            # Standing at a ledge/pillar lip facing a pit, acid gap, or floor spike patch:
            # launch a full running jump cleanly across instead of walking into the hazard.
            spike_step_now = (
                0 <= bx + step_x < fw and int(field.res_clip[foot_by_wj, bx + step_x]) == 0xA
            )
            at_lip = (not _tile_floor(bx, foot_by_wj)) or spike_step_now or (
                (sx % TILE_PX >= 8) if step_x > 0 else (sx % TILE_PX <= 7)
            )
            action[BTN["Right"]] = 1 if step_x > 0 else 0
            action[BTN["Left"]] = 1 if step_x < 0 else 0
            action[BTN["B"]] = 1
            action[BTN["Up"]] = 0
            action[BTN["Down"]] = 0
            action[BTN["X"]] = 0
            action[BTN["A"]] = 1 if ((mtype_wj == _RUNNING_MTYPE or at_lip) and not ov.prev_a_held) else 0
        elif (
            grounded
            and not crouched
            and step_x != 0
            and dir_y >= -0.25
            and dir_y < 0.35
            and not ceil_blocked
            and not wall_ahead
            and not enemy_ahead_hop
            and _tile_floor(bx, foot_by_wj)
            and _tile_floor(bx + step_x, foot_by_wj)
            and (
                not _tile_floor(bx + step_x * 2, foot_by_wj)
                or (
                    0 <= bx + step_x * 2 < fw
                    and int(field.res_clip[foot_by_wj, bx + step_x * 2]) == 0xA
                )
                or (
                    hazard_y is not None
                    and _tile_floor(bx + step_x * 2, foot_by_wj)
                    and not _tile_floor(bx + step_x * 3, foot_by_wj)
                )
            )
        ):
            # Approaching a pit or floor spike patch 2 tiles ahead: sprint cleanly to the actual
            # lip before jumping instead of jumping 25px early and landing on the hazard.
            action[BTN["Right"]] = 1 if step_x > 0 else 0
            action[BTN["Left"]] = 1 if step_x < 0 else 0
            action[BTN["B"]] = 1
            action[BTN["A"]] = 0
            action[BTN["Up"]] = 0
            action[BTN["Down"]] = 0
        elif (
            grounded
            and not crouched
            and step_x != 0
            and dir_y < 0.35
            and not ceil_blocked
            and not ceil_2tile_blocked
            and (by < 2 or not _tile_solid(bx + step_x, by - 2))
            and ov.oum_bait_phase == 0
            and not _tile_solid(bx + step_x, by)
            and not ceil_spike_close
            and not (shaft_piston_px is not None and abs(shaft_piston_px[0] - sx) <= 44)
            and enemy_rel_px is not None
            and 0.0 < enemy_rel_px[0] * step_x <= 56.0
            and -20.0 <= enemy_rel_px[1] <= 32.0
        ):
            # Grounded enemy directly ahead without Space Jump (e.g. Wrecked Ship Work Robot,
            # Sidehoppers, Kihunters): launch a running jump cleanly over it instead of taking contact damage!
            action[BTN["Right"]] = 1 if step_x > 0 else 0
            action[BTN["Left"]] = 1 if step_x < 0 else 0
            action[BTN["B"]] = 1
            action[BTN["Up"]] = 0
            action[BTN["Down"]] = 0
            action[BTN["X"]] = 0
            action[BTN["A"]] = 1 if ((mtype_wj == _RUNNING_MTYPE or abs(enemy_rel_px[0]) <= 36.0) and not ov.prev_a_held) else 0
        elif (
            grounded
            and not crouched
            and ov.head_bonk_ticks > 0
            and ov.head_bonk_dir != 0
            and dir_y <= -0.20
            and 0 <= bx + ov.head_bonk_dir < fw
            and not _tile_solid(bx + ov.head_bonk_dir, by)
            and _tile_floor(bx + ov.head_bonk_dir, foot_by_wj)
            and int(field.res_clip[foot_by_wj, bx + ov.head_bonk_dir]) != 0xA
        ):
            # Just bonked an overhead lip on the previous jump: walk 2 tiles out into open
            # sky before launching the next jump (Big Pink (35,103), Climb (26,136)).
            action[BTN["Right"]] = 1 if ov.head_bonk_dir > 0 else 0
            action[BTN["Left"]] = 1 if ov.head_bonk_dir < 0 else 0
            action[BTN["B"]] = 1
            action[BTN["A"]] = 0
            action[BTN["Up"]] = 0
            action[BTN["Down"]] = 0
        elif (
            grounded
            and not crouched
            and ceil_blocked
            and not pit_ahead
            and not (mtype_wj == _WALL_PINNED_MTYPE and ov.gnd_still_frames >= 10)
            and dir_y < -0.25
            and step_x != 0
            and not wall_ahead
        ):
            # Standing under a ceiling overhang while wanting to climb: walk out into clear air
            # before jumping instead of head-bonking the ceiling repeatedly (Warehouse Entrance).
            action[BTN["Right"]] = 1 if step_x > 0 else 0
            action[BTN["Left"]] = 1 if step_x < 0 else 0
            action[BTN["B"]] = 1
            action[BTN["A"]] = 0
            action[BTN["Up"]] = 0
            action[BTN["Down"]] = 0
        elif (
            grounded
            and not crouched
            and step_x != 0
            and ov.gnd_still_frames >= 10
            and by >= 1
            and not _tile_solid(bx, by - 1)
            and 0 <= bx + step_x < fw
            and (
                not ceil_blocked
                or (by >= 2 and not _tile_solid(bx + step_x, by - 2))
            )
            and (
                _tile_solid(bx + step_x, by)
                or (
                    mtype_wj == _WALL_PINNED_MTYPE
                    and (
                        (
                            by + 1 < fh
                            and (
                                _tile_solid(bx + step_x, by + 1)
                                or bool(field.crumble_mask[by + 1, bx + step_x])
                            )
                        )
                        or (
                            foot_by_wj < fh
                            and _tile_solid(bx + step_x, foot_by_wj)
                        )
                    )
                )
            )
            and not _tile_solid(bx + step_x, by - 1)
        ):
            # Pinned horizontally against a 1-tile step/pedestal (e.g. Early Supers B:45
            # item pedestal above crumble chute, even when dir_y points down the chute!):
            # hop cleanly onto/over it!
            action[BTN["Right"]] = 1 if step_x > 0 else 0
            action[BTN["Left"]] = 1 if step_x < 0 else 0
            action[BTN["B"]] = 1
            action[BTN["Up"]] = 0
            action[BTN["Down"]] = 0
            action[BTN["X"]] = 0
            action[BTN["A"]] = 1 if not ov.prev_a_held else 0
        elif (
            grounded
            and not crouched
            and dir_y <= -0.25
            and not ceil_blocked
            and not caps.screw_attack
            and ov.overhead_shoot_cooldown == 0
            and enemy_rel_px is not None
            and abs(enemy_rel_px[0]) <= 12.0
            and -52.0 <= enemy_rel_px[1] <= -8.0
        ):
            # Enemy hovering directly overhead without Space Jump / Screw Attack (e.g. Main Street):
            # aim straight up and shoot it instead of jumping straight into 40 contact damage,
            # with a bounded burst so offset or beam-invincible enemies never stall Samus.
            ov.overhead_shoot_frames += 1
            if ov.overhead_shoot_frames > 24:
                ov.overhead_shoot_frames = 0
                ov.overhead_shoot_cooldown = 60
            action[BTN["Left"]] = 0
            action[BTN["Right"]] = 0
            action[BTN["B"]] = 0
            action[BTN["A"]] = 0
            action[BTN["Down"]] = 0
            action[BTN["Up"]] = 1
            action[BTN["X"]] = 1 if (step_idx % 4 < 2) else 0
        elif (
            grounded
            and not crouched
            and dir_y <= -0.25
            and not ceil_blocked
            and (
                not (
                    dir_y > -0.45
                    and (
                        bool(field.floor_slope[by, bx])
                        or (step_x != 0 and 0 <= bx + step_x < fw and bool(field.floor_slope[by, bx + step_x]))
                    )
                    and not wall_ahead
                )
            )
            and (
                (
                    field.high_air_mask is not None
                    and any(by - hk >= 0 and bool(field.high_air_mask[by - hk, bx]) for hk in (2, 3, 4, 5))
                )
                or (
                    caps.wall_jump
                    and by >= 2
                    and not _tile_solid(bx, by - 2)
                    and (
                        (by >= 3 and not _tile_solid(bx, by - 3))
                        or (
                            in_narrow_pit
                            and not _tile_solid(bx, by - 1)
                            and float(field.dist_grid[by - 2, bx]) < float(field.dist_grid[by, bx])
                        )
                    )
                    and any(
                        0 <= bx + wx < fw
                        and 0 <= by - wy < fh
                        and _tile_solid(bx + wx, by - wy)
                        for wx in (-4, -3, -2, -1, 1, 2, 3, 4)
                        for wy in (1, 2, 3)
                    )
                )
                or (dir_y <= -0.55 and abs(dir_x) <= 0.35)
                or ov.gnd_still_frames >= 5
            )
        ):
            # Check for a narrow (1-2 tile wide) vertical ceiling chimney directly overhead
            # (e.g. Parlor n3->n1 top chimney cols 23..24 flanked by ceiling slopes at 22 & 25):
            # center on the opening and vertical-jump straight up instead of slamming a
            # running spin jump into the ceiling lips!
            chim_gap_cx: int | None = None
            if dir_y <= -0.55 and by >= 3 and not in_narrow_pit:
                for gy_c in (by - 2, by - 3):
                    if not (0 <= gy_c < fh):
                        continue
                    def _c_blk(tx_g: int, ty_g: int) -> bool:
                        return _tile_solid(tx_g, ty_g) or bool(field.ceil_slope[ty_g, tx_g])
                    if not _c_blk(bx, gy_c):
                        lx_g = bx
                        while lx_g > 0 and not _c_blk(lx_g - 1, gy_c) and (bx - (lx_g - 1)) <= 2:
                            lx_g -= 1
                        rx_g = bx
                        while rx_g + 1 < fw and not _c_blk(rx_g + 1, gy_c) and ((rx_g + 1) - bx) <= 2:
                            rx_g += 1
                        gap_w = rx_g - lx_g + 1
                        if (
                            gap_w <= 2
                            and not (gap_w == 1 and gy_c == by - 3 and not caps.hi_jump)
                            and lx_g > 0
                            and rx_g + 1 < fw
                            and _c_blk(lx_g - 1, gy_c)
                            and _c_blk(rx_g + 1, gy_c)
                        ):
                            chim_gap_cx = ((lx_g + rx_g + 1) * TILE_PX) // 2
                            break
            if chim_gap_cx is not None:
                action[BTN["B"]] = 0
                action[BTN["Up"]] = 0
                action[BTN["Down"]] = 0
                action[BTN["X"]] = 0
                if sx < chim_gap_cx - 4:
                    action[BTN["Right"]] = 1
                    action[BTN["Left"]] = 0
                    action[BTN["A"]] = 0
                elif sx > chim_gap_cx + 4:
                    action[BTN["Left"]] = 1
                    action[BTN["Right"]] = 0
                    action[BTN["A"]] = 0
                else:
                    action[BTN["Left"]] = 0
                    action[BTN["Right"]] = 0
                    action[BTN["A"]] = 1 if not ov.prev_a_held else 0
            else:
                # Launch a full spin-jump into shaft walls / high ledges instead of standing or vertical-jumping.
                # When compass points nearly straight up in open air (not pressed against a wall in
                # step_x), keep current facing so 1px tile-seam sign flips never deadlock turning (0x25/0x26).
                step_x_into_wall = (
                    step_x != 0
                    and 0 <= bx + step_x < fw
                    and _tile_solid(bx + step_x, by)
                )
                cur_face_wj = 1 if int(state.facing) == ram.FACING_RIGHT else -1
                cur_face_into_wall = (
                    0 <= bx + cur_face_wj < fw
                    and _tile_solid(bx + cur_face_wj, by)
                )
                launch_dir = (
                    cur_face_wj
                    if (
                        step_x == 0
                        or (
                            not step_x_into_wall
                            and not cur_face_into_wall
                            and dir_y <= -0.75
                            and abs(dir_x) <= 0.25
                        )
                    )
                    else step_x
                )
                # Under a ceiling-slope overhang (by-2 or by-3, e.g. Screw Attack Room r35..36),
                # launch toward the open-sky side instead of jumping straight into the slope!
                if any(
                    by - sk >= 0 and bool(field.ceil_slope[by - sk, bx])
                    for sk in (2, 3)
                ):
                    def _sky_blocked(tx_sk: int) -> bool:
                        return not (0 <= tx_sk < fw) or any(
                            by - sk >= 0
                            and (_tile_solid(tx_sk, by - sk) or bool(field.ceil_slope[by - sk, tx_sk]))
                            for sk in (1, 2, 3)
                        )
                    if _sky_blocked(bx + launch_dir) and not _sky_blocked(bx - launch_dir):
                        launch_dir = -launch_dir
                step_up_ahead = (
                    0 <= bx + launch_dir < fw
                    and not _tile_solid(bx + launch_dir, by)
                    and (by + 1 < fh and _tile_solid(bx + launch_dir, by + 1))
                )
                blocked_launch = (
                    0 <= bx + launch_dir < fw
                    and _tile_solid(bx + launch_dir, by)
                )
                if blocked_launch and (0 <= bx - launch_dir < fw and not _tile_solid(bx - launch_dir, by)):
                    # Pressed against a wall while climbing: turn away from the wall first (1 frame)
                    # then jump away into Spin Jump (avoids both 1px tile-seam turnaround loops like
                    # Wrecked Ship n3->n1 AND backing off narrow ledges in Parlor/Big Pink!).
                    away_dir_bl = -launch_dir
                    facing_away_bl = (int(state.facing) == ram.FACING_RIGHT) == (away_dir_bl > 0)
                    action[BTN["Right"]] = 1 if away_dir_bl > 0 else 0
                    action[BTN["Left"]] = 1 if away_dir_bl < 0 else 0
                    action[BTN["Up"]] = 0
                    action[BTN["Down"]] = 0
                    action[BTN["X"]] = 0
                    if not facing_away_bl:
                        action[BTN["B"]] = 0
                        action[BTN["A"]] = 0
                    else:
                        action[BTN["B"]] = 1
                        action[BTN["A"]] = 1 if not ov.prev_a_held else 0
                else:
                    if in_narrow_pit and ov.gnd_still_frames >= 3:
                        # Both walls pinch Samus inside a 1-tile chimney so _RUNNING_MTYPE cannot
                        # build: center gently and launch a full-height vertical jump.
                        pit_cx_wj = bx * TILE_PX + 8
                        action[BTN["Right"]] = 1 if sx < pit_cx_wj - 2 else 0
                        action[BTN["Left"]] = 1 if sx > pit_cx_wj + 2 else 0
                        action[BTN["B"]] = 0
                    else:
                        action[BTN["Right"]] = 1 if launch_dir > 0 else 0
                        action[BTN["Left"]] = 1 if launch_dir < 0 else 0
                        action[BTN["B"]] = 1
                    action[BTN["Up"]] = 0
                    action[BTN["Down"]] = 0
                    action[BTN["X"]] = 0
                    facing_ok_wj = (int(state.facing) == ram.FACING_RIGHT) == (launch_dir > 0)
                    can_launch_a = (
                        mtype_wj == _RUNNING_MTYPE
                        or (in_narrow_pit and ov.gnd_still_frames >= 3)
                        or (step_up_ahead and (ov.gnd_still_frames >= 2 or in_suitless_water))
                        or ov.gnd_still_frames >= 4
                    )
                    if not facing_ok_wj and not in_narrow_pit:
                        action[BTN["B"]] = 0
                        action[BTN["A"]] = 0
                    else:
                        action[BTN["A"]] = 1 if (can_launch_a and not ov.prev_a_held) else 0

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
            if (
                door_cap_present
                and norm_lock == "red"
                and int(state.super_missiles) > 0
                and (int(state.missiles) < 5 or (has_field and not floor_close_below))
            ):
                # Prefer a single Super Missile over 5 regular Missiles when hovering over
                # open air/water at an aerial Red Door (e.g. Blue Brinstar Boulder, Red Tower)
                # or when Missiles alone cannot open the door (<5).
                want_w = _WEAPON_SUPER
            if not door_cap_present:
                if int(state.selected_item) != _WEAPON_BEAM and bomb_target_blk is None and not grapple_target_active:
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
                    aerial_ammo_break_spin = (
                        in_spin
                        and has_field
                        and not floor_close_below
                        and facing_door
                        and abs(dy_t) <= 20
                        and abs(dx_t) <= 72
                        and int(state.vertical_direction) == 1
                        and int(state.velocity_y) >= 3
                    )
                    if want_w == _WEAPON_SUPER:
                        # One Super opens any red or green door cap; wait out flight + opening
                        # animation via super_door_cooldown so we never spend 2 Supers on 1 door.
                        # Over open air in Space Jump (e.g. Blue Brinstar Boulder Room), break spin
                        # on a fresh upswing so the Super opens the aerial door at doorway height.
                        if (
                            ov.super_door_cooldown == 0
                            and (not in_spin or aerial_ammo_break_spin)
                            and facing_door
                            and abs(dy_t) <= 20
                            and abs(dx_t) <= 72
                            and (grounded or not tight_ammo or aerial_ammo_break_spin)
                            and (aerial_ammo_break_spin or step_idx % 4 == 0)
                        ):
                            action[BTN["X"]] = 1
                            if aerial_ammo_break_spin:
                                action[BTN["A"]] = 1
                    elif tight_ammo:
                        if grounded and not in_spin and facing_door and abs(dy_t) <= 20 and abs(dx_t) <= 64 and step_idx % 12 == 0:
                            action[BTN["X"]] = 1
                    elif (not in_spin or aerial_ammo_break_spin) and facing_door and abs(dy_t) <= 28 and (aerial_ammo_break_spin or step_idx % 6 == 0):
                        action[BTN["X"]] = 1
                        if aerial_ammo_break_spin:
                            action[BTN["A"]] = 1
        elif norm_lock in _AMMO_LOCK_COLORS and int(state.selected_item) != _WEAPON_BEAM and bomb_target_blk is None and super_block_blk is None and not grapple_target_active and not shot_above and not solid_blocker_ahead and not solid_blocker_above:
            # While still far from a locked door, cancel special weapons back to Beam so the
            # base policy never wastes scarce Missiles/Supers on mid-room enemies or blocks.
            _apply_weapon_select_step(
                action, int(state.selected_item), _WEAPON_BEAM, ov
            )
        elif (not shot_above) and (not solid_blocker_ahead) and (not solid_blocker_above) and (norm_lock is None or norm_lock in _BEAM_LOCK_COLORS or (shot_below and shot_below_weapon == _WEAPON_BEAM)):
            if int(state.selected_item) != _WEAPON_BEAM and bomb_target_blk is None and super_block_blk is None and not grapple_target_active:
                _apply_weapon_select_step(
                    action, int(state.selected_item), _WEAPON_BEAM, ov
                )
            elif (
                dist_px <= 96.0
                and not morphed
                and int(state.movement_type) not in (_SPIN_JUMP_MTYPE, _WALL_JUMP_MTYPE)
                and (
                    dist_px <= 64.0
                    or (
                        not low_tunnel_ahead
                        and abs(dy_t) <= 20
                        and ((dx_t > 0 and int(state.facing) == ram.FACING_RIGHT) or (dx_t < 0 and int(state.facing) == ram.FACING_LEFT))
                        and (
                            not has_field
                            or not any(
                                int(field.res_clip[by, xx_bd]) != 0
                                for xx_bd in range(
                                    min(bx, max(0, min(fw - 1, int(target_px[0]) // TILE_PX))) + 1,
                                    max(bx, max(0, min(fw - 1, int(target_px[0]) // TILE_PX))),
                                )
                            )
                        )
                    )
                )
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
                if dist_px <= 64.0:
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
    elif bomb_target_blk is None and super_block_blk is None and not grapple_target_active and not solid_blocker_ahead and not solid_blocker_above and not (shot_below and shot_below_weapon != _WEAPON_BEAM) and int(state.selected_item) != _WEAPON_BEAM:
        _apply_weapon_select_step(
            action, int(state.selected_item), _WEAPON_BEAM, ov
        )

    # 3a. Crumble-bridge sprint: when grounded on/approaching crumble blocks (0xB) under a
    # ceiling/spike overhang (e.g. Noob Bridge 0x9FBA) or without Space Jump, hold B (Dash)
    # continuously toward step_x so Samus clears the bridge instead of falling through.
    if (
        has_field
        and grounded
        and not morphed
        and not crouched
        and not near_elevator_pad
        and crumble_ahead
        and step_x != 0
        and not wall_ahead
        and int(state.movement_type) != _WALL_PINNED_MTYPE
        and bomb_target_blk is None
        and super_block_blk is None
        and not solid_blocker_ahead
        and not solid_blocker_above
        and not shot_above
        and not shot_below
        and (ceil_blocked or not can_space_jump)
    ):
        action[BTN["Right"]] = 1 if step_x > 0 else 0
        action[BTN["Left"]] = 1 if step_x < 0 else 0
        action[BTN["B"]] = 1
        action[BTN["A"]] = 0
        action[BTN["Up"]] = 0
        action[BTN["Down"]] = 0

    # 3a2. Shaktool diggable sand wall (clip 0xA, bts 0x0F): hold 1 tile back so Samus lures
    # Shaktool forward without taking spike contact damage while it digs through the wall.
    if (
        has_field
        and field.bts is not None
        and field.bts.shape == (fh, fw)
        and not morphed
        and not near_elevator_pad
        and step_x != 0
        and 0 <= bx + step_x < fw
        and int(field.clip[by, bx + step_x]) == 0xA
        and int(field.bts[by, bx + step_x]) == 0x0F
    ):
        action[BTN["Right"]] = 0
        action[BTN["Left"]] = 0
        action[BTN["B"]] = 0
        action[BTN["A"]] = 0
        action[BTN["X"]] = 0

    # 3b. Direct item pickup commit: when within 3 tiles of a visible item (not blocked by a wall,
    # crumble barrier, or Chozo orb) and not morphed, steer straight onto the pickup instead of
    # shying away from nearby enemies beneath/beside the pedestal.
    if (
        goal_kind == "item"
        and has_field
        and not morphed
        and not near_elevator_pad
        and not descending_enemy_close
        and bomb_target_blk is None
        and super_block_blk is None
        and dist_px <= 48.0
        and abs(dy_t) <= 32
        and abs(dx_t) >= 4
    ):
        item_step = 1 if dx_t > 0 else -1
        tx_i = max(0, min(fw - 1, int(target_px[0]) // TILE_PX))
        clear_to_item = True
        for kx_i in range(1, max(2, abs(tx_i - bx) + 1)):
            ix_chk = bx + item_step * kx_i
            if not (0 <= ix_chk < fw):
                break
            if _tile_solid(ix_chk, by) or (
                field.crumble_mask is not None and bool(field.crumble_mask[by, ix_chk])
            ):
                clear_to_item = False
                break
        if clear_to_item:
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
        pb_waiting_over_hazard = (
            want_pb
            and ov.pb_wait_frames > 0
            and hazard_y is not None
            and sy >= hazard_y - 96
        )
        if pb_waiting_over_hazard:
            # PB already detonating over rising Acid/Lava (e.g. Gauntlet Entrance): unmorph
            # immediately if morphed and let Space Jump hover safely above the hazard liquid.
            if morphed:
                action[BTN["Down"]] = 0
                action[BTN["X"]] = 0
                action[BTN["Up"]] = 0 if ov.prev_up_held else 1
        elif not morphed:
            action[BTN["Up"]] = 0
            action[BTN["L"]] = 0
            action[BTN["R"]] = 0
            action[BTN["X"]] = 0
            action[BTN["A"]] = 0
            action[BTN["B"]] = 0
            midair_pb_in_prog = (
                ov.bomb_morph_phase > 0
                or crouched
                or int(state.pose) in (0x35, 0x36, 0x37, 0x38, 0x3D, 0x3E)
            )
            midair_pb_now = (
                want_pb
                and ((not grounded) or int(state.pose) in (0x37, 0x38, 0x3D, 0x3E))
                and (
                    safe_floor_by is None
                    or (safe_floor_by - bby) > 8
                    or in_hazard_liquid
                    or near_hazard_liquid
                )
                and abs(by - bby) <= (5 if midair_pb_in_prog else 2)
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
                if want_pb and abs(dx_b) <= 48:
                    # Drop straight onto the safe floor below to lay a Power Bomb instead
                    # of pushing sideways into the bomb wall and triggering a wall-jump latch.
                    action[BTN["Right"]] = 0
                    action[BTN["Left"]] = 0
                else:
                    action[BTN["Right"]] = 1 if dx_b > 8 else 0
                    action[BTN["Left"]] = 1 if dx_b < -8 else 0
            elif abs(dx_b) > (80 if want_pb else 36):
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
            bomb_reach_px = 88 if want_pb else 28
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
        if ov.pb_wait_frames > 0 and dir_y >= 0.55:
            action[BTN["Up"]] = 0
        # Keep morphed inside 1-tile-wide vertical morph shafts or 2-tile-tall tunnels,
        # climb upward 1-tile chimneys via exact NTSC p=26 IBJ, and bomb traversable
        # 0xC shot / hidden-item blocks ahead or directly below.
        if (
            ov.morph_unstuck_ticks == 0
            and grounded
            and ov.gnd_still_frames >= 10
            and step_x != 0
            and 0 <= bx + step_x < fw
            and not _tile_solid(bx + step_x, by)
            and not (
                int(field.res_clip[by, bx + step_x]) == 0xB
                and field.res_bts is not None
                and int(field.res_bts[by, bx + step_x]) in (0x0E, 0x0F)
            )
            and (caps.bombs or bool(int(state.equipped_items) & ram.SPRING_BALL_MASK))
        ):
            ov.morph_unstuck_ticks = 68
            ov.morph_unstuck_x = sx
        if ov.morph_unstuck_ticks > 0 and step_x != 0:
            # Stay morphed through the full 55f bomb fuse (or Spring Ball jump) while pushing
            # toward step_x so Samus pops cleanly over slope lips (e.g. Crab Maze 1:52 at (51,24))
            # without unmorph-toggling mid-fuse!
            action[BTN["Right"]] = 1 if step_x > 0 else 0
            action[BTN["Left"]] = 1 if step_x < 0 else 0
            action[BTN["Up"]] = 0
            action[BTN["Down"]] = 0
            action[BTN["B"]] = 0
            if bool(int(state.equipped_items) & ram.SPRING_BALL_MASK):
                action[BTN["A"]] = 1 if (ov.morph_unstuck_ticks % 8 == 0) else 0
            elif caps.bombs:
                ov.bomb_active = True
                action[BTN["A"]] = 0
                if int(state.selected_item) != _WEAPON_BEAM:
                    _apply_weapon_select_step(action, int(state.selected_item), _WEAPON_BEAM, ov)
                elif ov.morph_unstuck_ticks >= 64:
                    action[BTN["X"]] = 1
                else:
                    action[BTN["X"]] = 0
            ov.prev_a_held = bool(action[BTN["A"]])
            ov.prev_up_held = bool(action[BTN["Up"]])
            return action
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
            dead_l = 4 if (not _tile_solid(bx - 1, by) and _tile_solid(bx + 1, by)) else 2
            dead_r = 4 if (not _tile_solid(bx + 1, by) and _tile_solid(bx - 1, by)) else 2
            if sx > cx + dead_l:
                action[BTN["Left"]] = 1
                action[BTN["Right"]] = 0
            elif sx < cx - dead_r:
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
        if (in_morph_shaft or ceil_2tile_blocked) and not chimney_climb:
            if in_morph_shaft:
                action[BTN["Up"]] = 0
            can_pb_shaft = (not caps.bombs) and caps.power_bombs and int(state.power_bombs) > 0
            if (caps.bombs or can_pb_shaft) and dir_y > 0.2:
                has_c_below = any(
                    by + d < fh
                    and field.res_clip[by + d, bx] in (0xC, 0xB)
                    and bool(field.traversable[by + d, bx])
                    and (int(field.req_mask[by + d, bx]) & pathfind._REQ_SHOOT)
                    for d in (1, 2)
                )
                if has_c_below:
                    ov.bomb_active = True
                    action[BTN["Up"]] = 0
                    if caps.bombs:
                        if int(state.selected_item) != _WEAPON_BEAM:
                            _apply_weapon_select_step(
                                action, int(state.selected_item), _WEAPON_BEAM, ov
                            )
                        elif step_idx % 12 < 2:
                            action[BTN["X"]] = 1
                    elif ov.pb_wait_frames <= 0:
                        switching_pb_s = _apply_weapon_select_step(
                            action, int(state.selected_item), _WEAPON_POWER_BOMB, ov
                        )
                        if not switching_pb_s:
                            action[BTN["X"]] = 1
                            ov.pb_wait_frames = 140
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
        # Also detect a 1-tile morph step-up under a 2-tile ceiling OR entering an adjacent
        # 1-tile-tall morph tunnel one tile above the floor (e.g. Climb n4 y=118 from y=119).
        morph_step1_dir = 0
        if (
            morph_chimney_dir == 0
            and not chimney_climb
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
                    and (center_ceil_2tile_blocked or (by >= 2 and _tile_solid(nx_c, by - 2)))
                    and bool(field.traversable[by - 1, nx_c])
                    and float(field.dist_grid[by - 1, nx_c]) < cur_d_here
                ):
                    morph_step1_dir = cd_m
                    break
        # Also detect an adjacent 1-tile morph tunnel at our CURRENT row (e.g. mid-bomb-bounce
        # at Climb n4 (37, 118) aligned with tunnel (36, 118)) so we hold straight into it
        # without ever letting centering logic yank Samus back out of the 1px window!
        morph_in_tunnel_align_dir = 0
        if (
            morph_chimney_dir == 0
            and morph_step1_dir == 0
            and int(state.vertical_direction) != 0
            and by >= 1
            and by + 1 < fh
        ):
            for cd_m in ((step_x,) if step_x != 0 else (-1, 1)):
                nx_c = bx + cd_m
                if (
                    0 <= nx_c < fw
                    and not _tile_solid(nx_c, by)
                    and _tile_solid(nx_c, by - 1)
                    and _tile_solid(nx_c, by + 1)
                    and bool(field.traversable[by, nx_c])
                    and float(field.dist_grid[by, nx_c]) < cur_d_here
                ):
                    morph_in_tunnel_align_dir = cd_m
                    break
        if morph_in_tunnel_align_dir != 0:
            action[BTN["Up"]] = 0
            action[BTN["Down"]] = 0
            action[BTN["Left"]] = 1 if morph_in_tunnel_align_dir < 0 else 0
            action[BTN["Right"]] = 1 if morph_in_tunnel_align_dir > 0 else 0
        elif morph_chimney_dir != 0 or morph_step1_dir != 0:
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
        entering_low_tunnel = (
            step_x != 0
            and 0 <= bx + step_x < fw
            and not _tile_solid(bx + step_x, by)
            and float(field.dist_grid[by, bx + step_x]) < cur_d_here
            and (_tile_blocks_stand(bx + step_x, by - 1) or _tile_blocks_stand(bx + step_x, by - 2))
        )
        chimney_unmorph_needed = (
            dir_y <= -0.50
            and not center_ceil_2tile_blocked
            and not has_spring_ball
            and not caps.bombs
            and by >= 1
            and not _tile_solid(bx, by - 1)
            and bool(field.traversable[by - 1, bx])
            and float(field.dist_grid[by - 1, bx]) < cur_d_here
        )
        if (
            morph_chimney_dir == 0
            and morph_step1_dir == 0
            and not chimney_climb
            and not entering_low_tunnel
            and (not in_morph_shaft or not ceil_2tile_blocked)
            and (
                chimney_unmorph_needed
                or (
                    dir_y < -0.15
                    and not (
                        upcoming_req & (pathfind._REQ_MORPH | pathfind._REQ_BOMB | pathfind._REQ_PB)
                    )
                )
            )
        ):
            if not center_ceil_2tile_blocked and ceil_2tile_blocked:
                # Shoulder clips the wall beside a vertical opening: roll into the clear gap before unmorphing.
                # Pulse gently only inside a 1-tile chimney (chimney_unmorph_needed) so fast morph
                # momentum never overshoots the 2px center window while keeping wide openings snappy.
                action[BTN["Up"]] = 0
                ch_cx = bx * TILE_PX + 8
                if right_edge_ceil_blocked and not left_edge_ceil_blocked:
                    nudge_ok = (not chimney_unmorph_needed) or (sx - ch_cx > 6) or (step_idx % 3 == 0)
                    action[BTN["Left"]] = 1 if nudge_ok else 0
                    action[BTN["Right"]] = 0
                elif left_edge_ceil_blocked and not right_edge_ceil_blocked:
                    nudge_ok = (not chimney_unmorph_needed) or (ch_cx - sx > 6) or (step_idx % 3 == 0)
                    action[BTN["Right"]] = 1 if nudge_ok else 0
                    action[BTN["Left"]] = 0
                else:
                    nudge_ok = (abs(sx - ch_cx) > 6) or (step_idx % 3 == 0)
                    action[BTN["Left"]] = 1 if (nudge_ok and sx > ch_cx) else 0
                    action[BTN["Right"]] = 1 if (nudge_ok and sx < ch_cx) else 0
            elif not ceil_2tile_blocked and (step_x == 0 or dir_y <= -0.65):
                # Inside a 1-tile ceiling notch between 2-tile overhangs over an open floor
                # (e.g. Etecoon pillars), or dropping straight down into a PB-opened shaft
                # (e.g. Gauntlet E-Tank Room), keep morphed instead of unmorphing mid-air!
                in_pillar_notch = (
                    by >= 2
                    and not _tile_solid(max(0, bx - 1), by)
                    and not _tile_solid(min(fw - 1, bx + 1), by)
                    and _tile_blocks_stand(max(0, bx - 1), by - 2)
                    and _tile_blocks_stand(min(fw - 1, bx + 1), by - 2)
                )
                if ov.pb_wait_frames > 0 and dir_y >= 0.55:
                    action[BTN["Up"]] = 0
                elif in_pillar_notch:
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
            narrow_pit_below = (
                dir_y > 0.3
                and by + 1 < fh
                and any(
                    1 <= bx + pit_d < fw - 1
                    and not _tile_solid(bx + pit_d, by + 1)
                    and bool(field.traversable[by + 1, bx + pit_d])
                    and _tile_solid(bx + pit_d - 1, by + 1)
                    and _tile_solid(bx + pit_d + 1, by + 1)
                    and float(field.dist_grid[by + 1, bx + pit_d]) < cur_d_m
                    for pit_d in (0, step_x)
                )
            )
            # Exiting the top of a 1-tile morph shaft onto an adjacent side ledge (e.g. Halfie Climb):
            # stay morphed & IBJ until Morph Ball clears the lip and rolls onto solid floor!
            morph_shaft_lip = (
                by + 1 < fh
                and not _tile_floor(bx, by + 1)
                and _tile_solid(nx_t, by + 1)
                and not _tile_solid(nx_t, by)
                and float(field.dist_grid[by, nx_t]) < cur_d_m
            )
            keep_morph_pb = ov.pb_wait_frames > 0 and dir_y >= 0.55
            if low_here or low_ahead or narrow_pit_below or morph_shaft_lip or keep_morph_pb:
                action[BTN["Up"]] = 0
                if (
                    not morph_shaft_lip
                    and not narrow_pit_below
                    and (going_horiz or center_ceil_2tile_blocked or low_ahead)
                ):
                    # Always steer Morph Ball along step_x under low roofs/slopes or entering
                    # a 1-tile morph tunnel (e.g. Hi Jump ETank (4,6)->(5,6), Crab Maze (51,23)).
                    action[BTN["Right"]] = 1 if step_x > 0 else 0
                    action[BTN["Left"]] = 1 if step_x < 0 else 0
                elif morph_shaft_lip and not low_here and not low_ahead:
                    if sy > by * TILE_PX + 6 and caps.bombs:
                        ov.bomb_active = True
                        if int(state.selected_item) != _WEAPON_BEAM:
                            _apply_weapon_select_step(action, int(state.selected_item), _WEAPON_BEAM, ov)
                        elif ov.ibj_phase % 26 == 0:
                            action[BTN["X"]] = 1
                        ov.ibj_phase += 1
                    action[BTN["Right"]] = 1 if step_x > 0 else 0
                    action[BTN["Left"]] = 1 if step_x < 0 else 0
                elif narrow_pit_below and not low_here and not low_ahead:
                    pit_tx = next(
                        bx + pit_d
                        for pit_d in (0, step_x)
                        if 1 <= bx + pit_d < fw - 1
                        and not _tile_solid(bx + pit_d, by + 1)
                        and bool(field.traversable[by + 1, bx + pit_d])
                        and _tile_solid(bx + pit_d - 1, by + 1)
                        and _tile_solid(bx + pit_d + 1, by + 1)
                        and float(field.dist_grid[by + 1, bx + pit_d]) < cur_d_m
                    )
                    pit_cx = pit_tx * TILE_PX + 8
                    action[BTN["Right"]] = 1 if sx < pit_cx - 1 else 0
                    action[BTN["Left"]] = 1 if sx > pit_cx + 1 else 0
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
                        or (
                            not floor_close_below
                            and caps.space_jump
                            and ov.pb_wait_frames <= 30
                            and dir_y < 0.65
                        )
                    )
                )
            ):
                # Clear of low ceiling: unmorph cleanly to open doors, hop ledges, shoot elevated
                # tunnel shot blocks, escape quicksand, or Space Jump.
                action[BTN["Up"]] = 0 if ov.prev_up_held else 1
            can_pb_morph = (not caps.bombs) and caps.power_bombs and int(state.power_bombs) > 0
            breakable_morph_ahead = (
                (caps.bombs or (can_pb_morph and (low_here or in_morph_shaft or field.res_clip[by, nx_t] == 0xF)))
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
                (caps.bombs or (can_pb_morph and (low_here or in_morph_shaft or (by - 1 >= 0 and field.res_clip[by - 1, bx] == 0xF))))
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
                if caps.bombs:
                    if int(state.selected_item) != _WEAPON_BEAM:
                        _apply_weapon_select_step(
                            action, int(state.selected_item), _WEAPON_BEAM, ov
                        )
                    elif step_idx % 12 < 2:
                        action[BTN["X"]] = 1
                elif ov.pb_wait_frames <= 0:
                    switching_pb_m = _apply_weapon_select_step(
                        action, int(state.selected_item), _WEAPON_POWER_BOMB, ov
                    )
                    if not switching_pb_m:
                        action[BTN["X"]] = 1
                        ov.pb_wait_frames = 140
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

    # 4a2. Morphed at the base of a 1-tile-elevated morph tunnel (even when compass points
    # mostly up so step_x == 0, e.g. West Ocean underwater (38, 92) -> (37, 91)): bomb-boost
    # up 1 tile while holding into the mouth (works suitless underwater too!), or unmorph to retry.
    if morphed and has_field and not near_elevator_pad and bomb_target_blk is None and by >= 2:
        cur_d_m = float(field.dist_grid[by, bx])
        handled_elev_m = False
        if not grounded:
            # Airborne morph ball floating past an adjacent 1-tile morph tunnel mouth
            # (e.g. West Ocean underwater (38, 90..91) -> (37, 91)): push cleanly into the mouth!
            for d_mx in ((-1, 1) if dir_x <= 0.0 else (1, -1)):
                mx_t = bx + d_mx
                if not (0 <= mx_t < fw):
                    continue
                if any(
                    1 <= cand_my < fh - 1
                    and not _tile_solid(mx_t, cand_my)
                    and bool(field.traversable[cand_my, mx_t])
                    and _tile_solid(mx_t, cand_my - 1)
                    and _tile_solid(mx_t, cand_my + 1)
                    and float(field.dist_grid[cand_my, mx_t]) < cur_d_m
                    for cand_my in (by, by + 1)
                ):
                    action[BTN["Up"]] = 0
                    action[BTN["Down"]] = 0
                    action[BTN["Right"]] = 1 if d_mx > 0 else 0
                    action[BTN["Left"]] = 1 if d_mx < 0 else 0
                    handled_elev_m = True
                    break
        for d_mx in (() if handled_elev_m else ((-1, 1) if dir_x <= 0.0 else (1, -1))):
            mx_t = bx + d_mx
            if (
                0 <= mx_t < fw
                and _tile_solid(mx_t, by)
                and not _tile_solid(mx_t, by - 1)
                and bool(field.traversable[by - 1, mx_t])
                and _tile_solid(mx_t, by - 2)
                and not _tile_solid(bx, by - 1)
                and float(field.dist_grid[by - 1, mx_t]) < cur_d_m
            ):
                if caps.bombs and not in_suitless_water:
                    ov.bomb_active = True
                    action[BTN["Up"]] = 0
                    action[BTN["Down"]] = 0
                    action[BTN["Right"]] = 1 if d_mx > 0 else 0
                    action[BTN["Left"]] = 1 if d_mx < 0 else 0
                    if int(state.selected_item) != _WEAPON_BEAM:
                        _apply_weapon_select_step(
                            action, int(state.selected_item), _WEAPON_BEAM, ov
                        )
                    elif grounded and (step_idx % 55 < 2):
                        action[BTN["X"]] = 1
                elif grounded and not _tile_solid(bx, by - 2):
                    if ceil_2tile_blocked:
                        # Step a few pixels toward the clear side so Samus's shoulder clears the overhang to unmorph.
                        if left_edge_ceil_blocked and not right_edge_ceil_blocked:
                            action[BTN["Right"]] = 1
                            action[BTN["Left"]] = 0
                        elif right_edge_ceil_blocked and not left_edge_ceil_blocked:
                            action[BTN["Left"]] = 1
                            action[BTN["Right"]] = 0
                        else:
                            action[BTN["Right"]] = 1 if d_mx < 0 else 0
                            action[BTN["Left"]] = 1 if d_mx > 0 else 0
                        action[BTN["Up"]] = 0
                    else:
                        action[BTN["Left"]] = 0
                        action[BTN["Right"]] = 0
                        action[BTN["Up"]] = 1 if (step_idx % 6 < 3) else 0
                break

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
                    (center_ceil_2tile_blocked if dir_y <= -0.25 else ceil_2tile_blocked)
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
            # Break spin jump only over safe floor (never over open pit/water like Blue Brinstar Boulder).
            if floor_close_below and not pit_ahead and not near_suitless_water:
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
        mouth_cx = (
            (bx * TILE_PX + (9 if elev_tunnel_step_x > 0 else 7))
            if in_suitless_water
            else (bx * TILE_PX + 8)
        )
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
                    # Mid-air 1-tile alcove shot block (e.g. Mama Turtle Room n3 over open water):
                    # shoot straight into the mouth while aligned at tunnel height!
                    alcove_y = elev_tunnel_ty * TILE_PX + 8
                    facing_tunnel_air = (
                        (elev_tunnel_step_x > 0 and int(state.facing) == ram.FACING_RIGHT)
                        or (elev_tunnel_step_x < 0 and int(state.facing) == ram.FACING_LEFT)
                    )
                    if abs(sy - alcove_y) <= 20:
                        if not facing_tunnel_air:
                            action[BTN["Right"]] = 1 if elev_tunnel_step_x > 0 else 0
                            action[BTN["Left"]] = 1 if elev_tunnel_step_x < 0 else 0
                            action[BTN["X"]] = 0
                        else:
                            action[BTN["Right"]] = 1 if mouth_cx - sx > 4 else 0
                            action[BTN["Left"]] = 1 if sx - mouth_cx > 4 else 0
                            action[BTN["X"]] = 1 if (step_idx % 4 < 2) else 0
                    else:
                        action[BTN["X"]] = 0
                        action[BTN["Right"]] = 1 if mouth_cx - sx > 4 else 0
                        action[BTN["Left"]] = 1 if sx - mouth_cx > 4 else 0
                    if can_space_jump and sy > alcove_y - 4:
                        action[BTN["A"]] = 1 if (int(state.vertical_direction) == 1 or not ov.prev_a_held) else 0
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
                elif abs(sx - mouth_cx) > (1 if in_suitless_water else 10):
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
                is_sj_ceil_slot = (
                    can_space_jump
                    and elev_tunnel_ty >= 1
                    and _tile_solid(bx, elev_tunnel_ty - 1)
                    and not _tile_solid(bx + elev_tunnel_step_x, elev_tunnel_ty - 1)
                    and _tile_solid(bx + elev_tunnel_step_x, elev_tunnel_ty + 1)
                )
                target_morph_y = elev_tunnel_ty * TILE_PX + (
                    -11
                    if in_suitless_water
                    else (
                        36
                        if is_sj_ceil_slot
                        else (
                            28
                            if (
                                elev_tunnel_ty >= 1
                                and (
                                    _tile_solid(bx, elev_tunnel_ty - 1)
                                    or bool(field.ceil_slope[elev_tunnel_ty - 1, bx])
                                )
                            )
                            else 12
                        )
                    )
                )
                sj_slot_ready = (
                    (not is_sj_ceil_slot)
                    or ov.elev_morph_phase > 0
                    or (
                        int(state.vertical_direction) == 1
                        and int(state.velocity_y) >= 3
                        and sy <= elev_tunnel_ty * TILE_PX + 36
                        and (
                            (elev_tunnel_step_x > 0 and (sx % TILE_PX) >= 7)
                            or (elev_tunnel_step_x < 0 and (sx % TILE_PX) <= 9)
                        )
                    )
                )
                if (sy <= target_morph_y and sj_slot_ready) or ov.elev_morph_phase > 0:
                    ov.elev_morph_phase += 1
                    # Cut upward jump once Samus reaches tunnel centerline when under a low roof
                    # or entering a staggered mouth so she does not overshoot/bonk (Maridia Swiss Cheese).
                    cut_y = (
                        elev_tunnel_ty * TILE_PX + 8
                        if (
                            (elev_tunnel_ty >= 1 and _tile_solid(bx, elev_tunnel_ty - 1))
                            or not _tile_solid(bx + elev_tunnel_step_x, elev_tunnel_ty + 1)
                        )
                        else (elev_tunnel_ty * TILE_PX - (24 if in_suitless_water else 12))
                    )
                    morphing_now = int(state.pose) in (0x37, 0x38)
                    action[BTN["A"]] = (
                        1
                        if (
                            int(state.vertical_direction) == 1
                            and (sy > cut_y or (is_sj_ceil_slot and not morphing_now))
                        )
                        else 0
                    )
                    if (
                        ov.elev_morph_phase in ((1, 3) if in_suitless_water else (1, 3, 5))
                        or (is_sj_ceil_slot and not morphing_now and ov.elev_morph_phase % 2 == 1)
                    ):
                        action[BTN["Down"]] = 1
                        action[BTN["Left"]] = 0
                        action[BTN["Right"]] = 0
                    elif (
                        ov.elev_morph_phase in ((2,) if in_suitless_water else (2, 4))
                        or (is_sj_ceil_slot and not morphing_now)
                    ):
                        action[BTN["Down"]] = 0
                        action[BTN["Left"]] = 0
                        action[BTN["Right"]] = 0
                    else:
                        action[BTN["Down"]] = 0
                        action[BTN["Right"]] = 1 if tunnel_btn == "Right" else 0
                        action[BTN["Left"]] = 1 if tunnel_btn == "Left" else 0
                else:
                    action[BTN["Down"]] = 0
                    if is_sj_ceil_slot:
                        # Align flush against the slot lip, dip ~34px below the ceiling if pinned
                        # near vy==0, then Space-Jump upward so mid-air morph completes with upward vy!
                        flush_lip = (
                            (elev_tunnel_step_x > 0 and (sx % TILE_PX) >= 7)
                            or (elev_tunnel_step_x < 0 and (sx % TILE_PX) <= 9)
                        )
                        need_dip = flush_lip and sy < elev_tunnel_ty * TILE_PX + 30 and int(state.vertical_direction) == 2
                        action[BTN["Right"]] = 1 if elev_tunnel_step_x > 0 else 0
                        action[BTN["Left"]] = 1 if elev_tunnel_step_x < 0 else 0
                        action[BTN["A"]] = (
                            0
                            if need_dip
                            else (
                                1
                                if (
                                    int(state.vertical_direction) == 1
                                    or (int(state.vertical_direction) == 2 and not ov.prev_a_held)
                                )
                                else 0
                            )
                        )
                    else:
                        # Underwater without Gravity, morph ball drifts very slowly horizontally;
                        # hug the tunnel wall during the vertical jump ascent (mtype==2, before morph)
                        # so Samus morphs flush at the lip (x=613) and glides straight in.
                        action[BTN["Left"]] = 1 if (in_suitless_water and elev_tunnel_step_x < 0) else 0
                        action[BTN["Right"]] = 1 if (in_suitless_water and elev_tunnel_step_x > 0) else 0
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

    # 4d1b. Grounded shin/floor-level 0xC shot block clearing: crouch and shoot horizontally
    # when a 1-tile shot block sits at foot height below standing gun level.
    if (
        shin_shot_ahead
        and not morphed
        and grounded
        and not near_elevator_pad
        and not shot_above
        and not shot_below
        and bomb_target_blk is None
        and super_block_blk is None
    ):
        action[BTN["A"]] = 0
        action[BTN["B"]] = 0
        action[BTN["Up"]] = 0
        action[BTN["L"]] = 0
        action[BTN["R"]] = 0
        switching_sh = _apply_weapon_select_step(
            action, int(state.selected_item), _WEAPON_BEAM, ov
        )
        if not switching_sh:
            facing_sh = (step_x > 0 and int(state.facing) == ram.FACING_RIGHT) or (
                step_x < 0 and int(state.facing) == ram.FACING_LEFT
            )
            if not facing_sh:
                action[BTN["Right"]] = 1 if step_x > 0 else 0
                action[BTN["Left"]] = 1 if step_x < 0 else 0
                action[BTN["Down"]] = 0
                action[BTN["X"]] = 0
            elif not crouched:
                action[BTN["Left"]] = 0
                action[BTN["Right"]] = 0
                action[BTN["Down"]] = 1
                action[BTN["X"]] = 0
            else:
                action[BTN["Left"]] = 0
                action[BTN["Right"]] = 0
                action[BTN["Down"]] = 0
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
                # Crouch for a floor-row block under the gun line: once the block above it
                # is gone, standing shots sail over it and burn every Super (Warehouse Entrance).
                need_crouch_sb = (sb_ty >= foot_by_sb2 - 1) and (
                    _tile_solid(sb_tx, max(0, sb_ty - 1)) or sb_ty > (sy - 4) // TILE_PX
                )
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
        # Airborne (space-jumping at a switch over a drop), the gate is seen farther out.
        for gd in (1, 2, 3) if grounded else range(1, 9):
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
                # Far-side switches cannot be stood beneath through the closed gate:
                # far-side blue Wave switches are handled by #2a1 (diagonal Wave shot)
                # + wave_gate_climb, and non-Wave far-side switches must not kill Space Jump.
                if (sw_tx - gate_col) * (bx - gate_col) < 0:
                    sw_pos = None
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
                if (
                    not grounded
                    and gate_w == _WEAPON_BEAM
                    and int(state.selected_item) == _WEAPON_BEAM
                    and int(state.facing) == (ram.FACING_RIGHT if step_x > 0 else ram.FACING_LEFT)
                    and abs(sy - (sw_ty * TILE_PX + 8)) <= 32
                ):
                    # Fire across from the jump: by the time Samus is under the
                    # switch she has already dropped out of range (Double Chamber).
                    action[BTN["X"]] = 1 if (step_idx % 10 < 2) else 0
                    return action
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

    # 8. Universal non-target exterior door guardrail: never walk or jump into an open
    #    non-target 0x9 room-exit door while climbing or traversing nearby (e.g. Wrecked Ship
    #    Main Shaft n6->n1/n4 passing open door n3 at col 65).
    if (
        has_field
        and field is not None
        and field.non_target_door is not None
        and not near_elevator_pad
        and sy < (fh - 1) * TILE_PX
    ):
        ntd = field.non_target_door
        y_lo_d = max(0, by - 1)
        y_hi_d = min(max(0, fh - 1), by + 2)
        ntd_left_1 = bx >= 1 and y_hi_d > y_lo_d and bool(np.any(ntd[y_lo_d:y_hi_d, bx - 1]))
        ntd_right_1 = bx + 1 < fw and y_hi_d > y_lo_d and bool(np.any(ntd[y_lo_d:y_hi_d, bx + 1]))
        ntd_left_2 = (
            bx >= 2
            and y_hi_d > y_lo_d
            and bool(np.any(ntd[y_lo_d:y_hi_d, bx - 2]))
            and not _tile_solid(bx - 1, by)
        )
        ntd_right_2 = (
            bx + 2 < fw
            and y_hi_d > y_lo_d
            and bool(np.any(ntd[y_lo_d:y_hi_d, bx + 2]))
            and not _tile_solid(bx + 1, by)
        )
        if ntd_left_1:
            action[BTN["Left"]] = 0
            if (sx % TILE_PX) <= 10:
                action[BTN["Right"]] = 1
        elif ntd_left_2 and action[BTN["Left"]] == 1 and ((not grounded) or action[BTN["A"]] == 1) and (sx % TILE_PX) <= 10:
            action[BTN["Left"]] = 0
            action[BTN["B"]] = 0
        if ntd_right_1:
            action[BTN["Right"]] = 0
            if (sx % TILE_PX) >= 5:
                action[BTN["Left"]] = 1
        elif ntd_right_2 and action[BTN["Right"]] == 1 and ((not grounded) or action[BTN["A"]] == 1) and (sx % TILE_PX) >= 6:
            action[BTN["Right"]] = 0
            action[BTN["B"]] = 0

    # 9. Never tap Down mid-air over Lava/Acid unless actively bombing: stray NN Down
    #    inputs (or ceiling-spike low_tunnel_ahead) mid-jump morph Samus straight into liquid.
    if (
        hazard_y is not None
        and not grounded
        and not morphed
        and bomb_target_blk is None
        and ov.elev_morph_phase == 0
        and ov.bomb_morph_phase == 0
        and ov.yellow_morph_phase == 0
        and sy >= hazard_y - 96
    ):
        action[BTN["Down"]] = 0

    return action


# ---------------------------------------------------------------------------
# Main Tier 0 reactive navigation loop
# ---------------------------------------------------------------------------


def _gate_tile_count(field: Any) -> int:
    """Closed gate tiles (clip ``0xC``, BTS ``0x10``) in a nav field."""
    if field is None or field.bts is None:
        return 0
    return int(np.count_nonzero((field.clip == 0xC) & (field.bts == 0x10)))


def _shaktool_wall_count(field: Any) -> int:
    """Diggable sand-wall tiles (clip ``0xA``, BTS ``0x0F``, Shaktool Room) in a nav field."""
    if field is None or field.bts is None:
        return 0
    return int(np.count_nonzero((field.clip == 0xA) & (field.bts == 0x0F)))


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
    hazard_y_px = _read_live_hazard_liquid_y(env, clipdata.height, caps)
    use_bg_fields = bg_planner is not None and not restore_on_fail and hazard_y_px is None

    def _obtain_nav_field(allow_spikes_flag: bool) -> LiveNavField:
        nonlocal start_state, last_in_room_pos
        base_gate_clip = _mask_unreachable_closed_gates(
            clipdata.clip,
            clipdata.bts,
            caps,
            (int(start_state.samus_x), int(start_state.samus_y)),
        )
        base_masked_clip = _mask_solid_obstacle_enemies(env, base_gate_clip, clipdata.bts)
        has_dynamic_mask = base_masked_clip is not clipdata.clip
        nf: LiveNavField | None = None
        if use_bg_fields and not has_dynamic_mask:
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
            for src_clip in (
                (base_gate_clip, clipdata.clip)
                if base_gate_clip is not clipdata.clip
                else (clipdata.clip,)
            ):
                for near_arg in (None, (int(start_state.samus_x), int(start_state.samus_y))):
                    masked_clip = _mask_solid_obstacle_enemies(
                        env, src_clip, clipdata.bts, near_px=near_arg
                    )
                    if masked_clip is not clipdata.clip:
                        cand_nf = build_live_nav_field(
                            masked_clip,
                            clipdata.bts,
                            caps,
                            target_px,
                            goal_kind=goal_kind,
                            allow_spikes=allow_spikes_flag,
                            water_y_px=water_y_px,
                            hazard_y_px=hazard_y_px,
                        )
                        cd_m, _, _ = _sample_tile_dist(
                            cand_nf,
                            int(start_state.samus_x),
                            int(start_state.samus_y),
                            morphed=_is_morphed_state(start_state),
                        )
                        if math.isfinite(cd_m):
                            nf = cand_nf
                            break
                if nf is not None:
                    break
            if nf is None:
                nf = build_live_nav_field(
                    clipdata.clip,
                    clipdata.bts,
                    caps,
                    target_px,
                    goal_kind=goal_kind,
                    allow_spikes=allow_spikes_flag,
                    water_y_px=water_y_px,
                    hazard_y_px=hazard_y_px,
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
    best_water_dist = float("inf")
    best_snapshot: bytes | None = None
    best_snapshot_dist = float(start_dist)
    best_actions_prefix_len = 0
    frames_since_improve = 0
    damage_taken = 0
    ov = _OverlayState(initial_pbs=int(start_state.power_bombs))
    saw_door_trans = False
    door_entry_pos: tuple[int, int] = last_in_room_pos
    prev_shutter_ys: tuple[int, ...] = ()
    shutter_moving_hold = 0
    topology_detour_resets = 0

    reached = False
    reason = "max_frames"
    st = start_state

    prev_torch_threads = torch.get_num_threads()
    if prev_torch_threads != 1:
        torch.set_num_threads(1)
    has_shaktool_walls = _shaktool_wall_count(field) > 0
    _entry_rb = np.asarray(env.get_ram(), dtype=np.uint8)
    has_rising_shutter = any(
        (int(_entry_rb[0x0F78 + s * 0x40]) | (int(_entry_rb[0x0F78 + s * 0x40 + 1]) << 8)) == 0xD53F
        for s in range(16)
        if 0x0F78 + s * 0x40 + 2 <= _entry_rb.size
    )
    has_oum_enemies = any(
        (int(_entry_rb[0x0F78 + s * 0x40]) | (int(_entry_rb[0x0F78 + s * 0x40 + 1]) << 8)) == _OUM_ENEMY_ID
        for s in range(16)
        if 0x0F78 + s * 0x40 + 2 <= _entry_rb.size
    )
    prev_oum_x: dict[int, int] = {}
    prev_enemy_x: dict[int, int] = {}
    prev_oum_bait_phase = 0
    has_suitless_water_goal = (
        (not caps.gravity)
        and field.water_y_px is not None
        and (
            int(target_px[1]) >= int(field.water_y_px)
            or int(start_state.samus_y) >= int(field.water_y_px)
        )
    )
    eff_max_frames = (
        max(max_frames, 4800)
        if has_oum_enemies
        else (
            max(max_frames, 3600)
            if has_shaktool_walls
            else (
                max(max_frames, 3200)
                if (has_suitless_water_goal and max_frames >= 600)
                else (max(max_frames, 2400) if has_rising_shutter else max_frames)
            )
        )
    )
    if max_frames >= 600 and math.isfinite(start_dist) and start_dist > 90.0:
        # Scale frame cap for long multi-screen rooms (e.g. Speed Booster Hall 192 tiles wide)
        # while stall_frames still aborts immediately if Samus stops making progress.
        eff_max_frames = max(eff_max_frames, min(3200, int(start_dist * 12.0)))
    try:
        with torch.no_grad():
            for step_idx in range(eff_max_frames):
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
                        cur_gate_clip = _mask_unreachable_closed_gates(
                            cur_cd.clip,
                            cur_cd.bts,
                            caps,
                            (int(st.samus_x), int(st.samus_y)),
                        )
                        eff_clip = _mask_solid_obstacle_enemies(env, cur_gate_clip, cur_cd.bts)
                        has_cur_mask = eff_clip is not cur_cd.clip
                        if has_cur_mask:
                            # If masking all solid enemies disconnects the room (e.g. X-Ray Scope
                            # Room having both an open upper one-way shutter and a closed lower
                            # shutter), mask only solid obstacles close to Samus.
                            near_clip = _mask_solid_obstacle_enemies(
                                env, cur_gate_clip, cur_cd.bts, near_px=(int(st.samus_x), int(st.samus_y))
                            )
                        else:
                            near_clip = cur_cd.clip
                        if not (
                            np.array_equal(eff_clip, field.clip)
                            and np.array_equal(cur_cd.bts, field.bts)
                        ) or not np.array_equal(near_clip, field.clip):
                            caps = pathfind.inventory_caps_from_state(st)
                            cur_water = _read_live_liquid_y(env, cur_cd.height)
                            cur_hazard = _read_live_hazard_liquid_y(env, cur_cd.height, caps)
                            if use_bg_fields and cur_hazard is None and not has_cur_mask:
                                # Zero-stall refresh: keep steering on the old field until the
                                # worker has the rebuilt one (next refresh tick picks it up).
                                new_field = _bg_fetch_nav_field(
                                    bg_planner, start_room_id, target_px, cur_cd, caps,
                                    goal_kind=goal_kind, allow_spikes=field.allow_spikes,
                                    water_y_px=cur_water, submit=True,
                                )
                            else:
                                new_field = None
                                for cand_clip in (eff_clip, near_clip, cur_cd.clip):
                                    cand_f = build_live_nav_field(
                                        cand_clip,
                                        cur_cd.bts,
                                        caps,
                                        target_px,
                                        goal_kind=goal_kind,
                                        allow_spikes=field.allow_spikes,
                                        water_y_px=cur_water,
                                        hazard_y_px=cur_hazard,
                                    )
                                    cd_chk, _, _ = _sample_tile_dist(
                                        cand_f,
                                        int(st.samus_x),
                                        int(st.samus_y),
                                        morphed=_is_morphed_state(st),
                                    )
                                    if math.isfinite(cd_chk):
                                        new_field = cand_f
                                        break
                                if new_field is None:
                                    new_field = field
                            if new_field is None:
                                new_field = field
                            # Ignore transient door-opening animation frames where caps briefly turn 0x8 solid.
                            prev_d, _, _ = _sample_tile_dist(
                                field,
                                int(st.samus_x),
                                int(st.samus_y),
                                morphed=_is_morphed_state(st),
                            )
                            cand_d, _, _ = _sample_tile_dist(
                                new_field,
                                int(st.samus_x),
                                int(st.samus_y),
                                morphed=_is_morphed_state(st),
                            )
                            if math.isfinite(cand_d):
                                if (
                                    _gate_tile_count(new_field) < _gate_tile_count(field)
                                    or _shaktool_wall_count(new_field) < _shaktool_wall_count(field)
                                ):
                                    # A gate is retracting or Shaktool dug a sand wall: distances
                                    # changed, so measure progress again instead of stalling.
                                    best_dist = float(cand_d)
                                    frames_since_improve = 0
                                elif (
                                    topology_detour_resets < 4
                                    and math.isfinite(prev_d)
                                    and cand_d > prev_d + 4.0
                                ):
                                    # A newly spawned solid obstacle (e.g. rising shutter 0xD4FF)
                                    # forced a longer detour on new_field; shift best_dist by the
                                    # metric jump so active progress along the detour never stalls.
                                    best_dist = max(best_dist + float(cand_d - prev_d), float(cand_d))
                                    frames_since_improve = 0
                                    topology_detour_resets += 1
                                elif int(np.count_nonzero((field.res_clip != 0) & (new_field.res_clip == 0))) > 0:
                                    # A breakable block cleared (shot/bomb/PB tunnel opened).
                                    frames_since_improve = 0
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
                leech_enemy_rel_px: tuple[float, float] | None = None
                solid_killable_rel_px: tuple[float, float] | None = None
                shaft_piston_px: tuple[int, int] | None = None
                shutter_blocker_rel_px: tuple[float, float] | None = None
                shutter_ys: list[int] = []
                oum_list: list[tuple[int, int, int, int]] = []
                enemy_vx = 0.0
                enemy_screw_immune = False
                if enemy_rel_px is not None or has_oum_enemies:
                    rbuf_fz = np.asarray(env.get_ram(), dtype=np.uint8)
                    best_fz_d2 = 96.0 * 96.0
                    best_lc_d2 = 28.0 * 28.0
                    best_sk_d2 = 136.0 * 136.0
                    best_sp_d2 = 144.0 * 144.0
                    best_sh_d2 = 36.0 * 36.0
                    best_ev_match = 18.0 * 18.0
                    sx_i = int(st.samus_x)
                    sy_i = int(st.samus_y)
                    for e_slot in range(16):
                        eb = 0x0F78 + e_slot * 0x40
                        if eb + 0x28 > rbuf_fz.size:
                            break
                        eid_fz = int(rbuf_fz[eb]) | (int(rbuf_fz[eb + 1]) << 8)
                        if eid_fz == 0:
                            prev_enemy_x.pop(e_slot, None)
                            continue
                        ehp = int(rbuf_fz[eb + 0x14]) | (int(rbuf_fz[eb + 0x15]) << 8)
                        if ehp <= 0:
                            prev_enemy_x.pop(e_slot, None)
                            continue
                        ex = int(rbuf_fz[eb + 0x02]) | (int(rbuf_fz[eb + 0x03]) << 8)
                        ey = int(rbuf_fz[eb + 0x06]) | (int(rbuf_fz[eb + 0x07]) << 8)
                        evx_slot = float(ex - prev_enemy_x[e_slot]) if e_slot in prev_enemy_x else 0.0
                        prev_enemy_x[e_slot] = ex
                        if eid_fz == _OUM_ENEMY_ID:
                            vx_o = ex - prev_oum_x[e_slot] if e_slot in prev_oum_x else 0
                            prev_oum_x[e_slot] = ex
                            oum_list.append((e_slot, ex, ey, vx_o))
                        if enemy_rel_px is None:
                            continue
                        fdx = float(ex - sx_i)
                        fdy = float(ey - sy_i)
                        d2 = fdx * fdx + fdy * fdy
                        match_d2 = (fdx - enemy_rel_px[0]) ** 2 + (fdy - enemy_rel_px[1]) ** 2
                        if match_d2 < best_ev_match:
                            best_ev_match = match_d2
                            enemy_vx = evx_slot
                            enemy_screw_immune = eid_fz in _SCREW_IMMUNE_ENEMY_IDS
                        if eid_fz == 0xD53F:
                            shutter_ys.append(ey)
                            eyr = int(rbuf_fz[eb + 0x0C]) | (int(rbuf_fz[eb + 0x0D]) << 8)
                            if abs(fdx) <= 28.0 and abs(fdy) <= float(max(20, eyr)) + 4.0 and fdx * fdx < best_sh_d2:
                                best_sh_d2 = fdx * fdx
                                shutter_blocker_rel_px = (fdx, fdy)
                        if eid_fz in _LEECH_ENEMY_IDS and d2 < best_lc_d2:
                            best_lc_d2 = d2
                            leech_enemy_rel_px = (fdx, fdy)
                        eprops_s = int(rbuf_fz[eb + 0x0E]) | (int(rbuf_fz[eb + 0x0F]) << 8)
                        if (
                            eid_fz in _CORRIDOR_BLOCKER_ENEMY_IDS
                            and (eprops_s & 0x8800) == 0x8000
                            and d2 < best_sk_d2
                        ):
                            best_sk_d2 = d2
                            solid_killable_rel_px = (fdx, fdy)
                        if (
                            (eprops_s & 0x8000) != 0
                            and eid_fz not in _SOLID_MASK_SKIP_ENEMIES
                            and eid_fz not in _CORRIDOR_BLOCKER_ENEMY_IDS
                            and abs(fdx) <= 64.0
                            and abs(fdy) <= 128.0
                            and d2 < best_sp_d2
                        ):
                            exr_sp = int(rbuf_fz[eb + 0x0A]) | (int(rbuf_fz[eb + 0x0B]) << 8)
                            if exr_sp >= 12:
                                best_sp_d2 = d2
                                shaft_piston_px = (ex, ey)
                        efz = int(rbuf_fz[eb + 0x26]) | (int(rbuf_fz[eb + 0x27]) << 8)
                        if efz > 0 and d2 < best_fz_d2:
                            best_fz_d2 = d2
                            if eid_fz in _BEAM_IMMUNE_FROZEN_IDS:
                                # Beam-immune frozen obstacles (Metroid, WS Robot, Rippers):
                                # never break Space Jump to shoot Beam; let enemy_ahead_hop
                                # fly cleanly over them instead.
                                if enemy_rel_px is None or (
                                    abs(fdx) <= 68.0 and abs(fdy) <= 48.0 and d2 < enemy_rel_px[0] ** 2 + enemy_rel_px[1] ** 2
                                ):
                                    enemy_rel_px = (fdx, fdy)
                            else:
                                frozen_enemy_rel_px = (fdx, fdy)
                cur_shutter_ys = tuple(shutter_ys)
                if cur_shutter_ys and prev_shutter_ys and cur_shutter_ys != prev_shutter_ys:
                    shutter_moving_hold = 10
                    frames_since_improve = 0
                elif shutter_moving_hold > 0:
                    shutter_moving_hold -= 1
                if cur_shutter_ys:
                    prev_shutter_ys = cur_shutter_ys
                shutter_moving = shutter_moving_hold > 0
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
                    enemy_vx=enemy_vx,
                    enemy_screw_immune=enemy_screw_immune,
                    frozen_enemy_rel_px=frozen_enemy_rel_px,
                    leech_enemy_rel_px=leech_enemy_rel_px,
                    leech_filter_active=True,
                    solid_killable_rel_px=solid_killable_rel_px,
                    shutter_blocker_rel_px=shutter_blocker_rel_px,
                    shutter_moving=shutter_moving,
                    shaft_piston_px=shaft_piston_px,
                    oum_enemies=tuple(oum_list),
                )
                oum_just_cleared = prev_oum_bait_phase > 0 and ov.oum_bait_phase == 0
                if oum_just_cleared or ov.grapple_break_ticks > 0:
                    frames_since_improve = 0
                prev_oum_bait_phase = ov.oum_bait_phase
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
                        # Same-room (intra-room) door transition completed: elevators NEVER stay in
                        # start_room_id, and paired horizontal scroll doors (e.g. Green Brinstar
                        # Main Shaft n7/n9) share coordinates 16px apart so require crossing in the
                        # target door's screen-edge direction (tx%16==15 -> right, tx%16==0 -> left).
                        d_target = math.hypot(
                            door_entry_pos[0] - target_px[0],
                            door_entry_pos[1] - target_px[1],
                        )
                        wrong_margin = max(128.0, goal_radius_px * 4.0)
                        tgt_tx = int(target_px[0]) // TILE_PX
                        dir_ok = True
                        if tgt_tx % 16 == 15:
                            dir_ok = int(st.samus_x) > door_entry_pos[0]
                        elif tgt_tx % 16 == 0:
                            dir_ok = int(st.samus_x) < door_entry_pos[0]
                        if (not is_elevator) and d_target <= wrong_margin and dir_ok:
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
                    if oum_just_cleared:
                        best_dist = float(post_dist)
                        frames_since_improve = 0
                    submerged_suitless = (
                        (not caps.gravity)
                        and field.water_y_px is not None
                        and int(st.samus_y) >= int(field.water_y_px)
                    )
                    if post_dist <= best_dist - 1.0:
                        best_dist = post_dist
                        frames_since_improve = 0
                    elif (
                        submerged_suitless
                        and int(st.vertical_direction) == 0
                        and post_dist <= best_water_dist - 1.0
                    ):
                        best_water_dist = post_dist
                        frames_since_improve = 0
                    elif (
                        ov.unpin_ticks <= 0
                        and ov.pb_wait_frames <= 0
                        and ov.latched_frames < 6
                        and ov.oum_bait_phase == 0
                        and not ov.piston_wait
                    ):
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
                if (
                    (not caps.gravity)
                    and field.water_y_px is not None
                    and int(st.samus_y) >= int(field.water_y_px)
                ):
                    eff_stall_frames = max(eff_stall_frames, 540)
                if ov.bomb_active:
                    eff_stall_frames = max(eff_stall_frames, 280)
                if has_shaktool_walls and _shaktool_wall_count(field) > 0:
                    eff_stall_frames = max(eff_stall_frames, 720)
                if frames_since_improve >= eff_stall_frames:
                    reason = "stalled"
                    break
            # Never abort with max_frames while actively riding an elevator or mid-door-transition!
            if (
                not reached
                and reason == "max_frames"
                and goal_kind == "door"
                and (int(st.pose) == POSE_ELEVATOR or int(st.door_transition) != 0)
            ):
                ok_el, _wf_el = _wait_door_transition_recorded(
                    session, start_room_id, recorded, max_frames=700, deadline=deadline,
                )
                if ok_el:
                    st_el = session.sync_state()
                    exit_door_def_ptr = int(getattr(st_el, "door_def_ptr", 0)) or last_door_def_ptr
                    reached = True
                    reason = "door_entered"
                    best_dist = 0.0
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
