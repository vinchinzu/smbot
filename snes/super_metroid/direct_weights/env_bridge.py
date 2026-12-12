"""Live emulator sensor bridge and multi-room route harness for DirectWeightReactiveNet.

Notice the strict separation of responsibility:
  - This bridge ONLY reads live emulator state (RAM + static room collision grid)
    and computes a generic local BFS corridor compass ``(dir_x, dir_y)`` toward
    the next door/item/elevator in the room.
  - ALL real-time control decisions (running, dashing, jumping over walls/pits,
    climbing ledges, wall-kicking, firing rapid-fire door/enemy shots, morphing
    through 1-tile tunnels, stopping on elevators, fighting bosses, and unstuck
    recovery) happen strictly inside ``DirectWeightReactiveNet.forward()`` via
    pure tensor math!
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

import numpy as np
import torch

from super_metroid.combat.enemies.scan import Enemy, list_enemies
from super_metroid.direct_weights.circuit_compiler import (
    GRID_CENTER,
    GRID_CHANNELS,
    GRID_SIZE,
    SC,
    SCALAR_DIM,
    DirectWeightReactiveNet,
)
from super_metroid.generalist.solid import CLIP_AIR, CLIP_DOOR, RoomSolid, load_room_solid
from super_metroid.ram import (
    BOMBS_MASK,
    FACING_LEFT,
    FACING_RIGHT,
    GS_ORDINARY,
    MORPH_BALL_MASK,
    parse_env_state,
)
from super_metroid.review.vod_model import _CROUCH_POSES, _MORPH_POSES, _WALL_JUMP_POSES

TILE_PX = 16


@dataclass(frozen=True)
class RoomObjective:
    """High-level room objective (next door, item, elevator, or boss)."""

    room_id: int
    name: str
    target_x: int
    target_y: int
    next_room_id: int | None = None
    is_elevator: bool = False
    is_item: bool = False
    is_boss: bool = False
    door_needs_missile: bool = False
    # Optional intermediate item check before switching to exit door
    item_mask: int = 0
    item_x: int = 0
    item_y: int = 0
    require_missiles: int = 0


# Early-game routes for live multi-room evaluation
CERES_OUTBOUND_ROUTE: tuple[RoomObjective, ...] = (
    RoomObjective(0xDF45, "Ceres Elevator Room", 248, 632, next_room_id=0xDF8D),
    RoomObjective(0xDF8D, "Falling Tile Room", 504, 136, next_room_id=0xDFD7),
    RoomObjective(0xDFD7, "Magnet Stairs Room", 248, 392, next_room_id=0xE021),
    RoomObjective(0xE021, "Dead Scientist Room", 504, 136, next_room_id=0xE06B),
    RoomObjective(0xE06B, "58 Escape", 504, 136, next_room_id=0xE0B5),
)

CERES_ESCAPE_ROUTE: tuple[RoomObjective, ...] = (
    RoomObjective(0xE06B, "58 Escape (Escape)", 8, 136, next_room_id=0xE021),
    RoomObjective(0xE021, "Dead Scientist (Escape)", 8, 136, next_room_id=0xDFD7),
    RoomObjective(0xDFD7, "Magnet Stairs (Escape)", 8, 136, next_room_id=0xDF8D),
    RoomObjective(0xDF8D, "Falling Tile (Escape)", 8, 136, next_room_id=0xDF45),
    RoomObjective(0xDF45, "Ceres Elevator (Escape)", 128, 632, next_room_id=0x91F8, is_elevator=True),
)

CRATERIA_OPENING_ROUTE: tuple[RoomObjective, ...] = (
    RoomObjective(0x91F8, "Landing Site", 8, 1144, next_room_id=0x92FD),
    RoomObjective(0x92FD, "Parlor and Alcatraz", 376, 1272, next_room_id=0x96BA),
    RoomObjective(0x96BA, "Climb", 504, 2168, next_room_id=0x975C),
    RoomObjective(0x975C, "Pit Room", 760, 136, next_room_id=0x97B5),
    RoomObjective(0x97B5, "Blue Brinstar Elevator", 128, 131, next_room_id=0x9E9F, is_elevator=True),
    RoomObjective(
        0x9E9F,
        "Morph Ball Room",
        2040,
        648,
        next_room_id=0x9F11,
        item_mask=MORPH_BALL_MASK,
        item_x=1123,
        item_y=651,
    ),
    RoomObjective(0x9F11, "Construction Zone", 8, 376, next_room_id=0xA107),
    RoomObjective(
        0xA107,
        "First Missile Room",
        248,
        120,
        next_room_id=0x9F11,
        require_missiles=5,
        item_x=78,
        item_y=108,
    ),
)

BOMB_TORIZO_OBJECTIVE = RoomObjective(
    0x9804,
    "Bomb Torizo Room",
    8,
    136,
    next_room_id=0x9879,
    is_boss=True,
    item_mask=BOMBS_MASK,
    item_x=196,
    item_y=176,
)


# Super Metroid clipdata types:
# 0=air, 1=slope, 5=h-ext, 8=solid, 9=door, 11=crumble, 12=shot-block/door-cap, 13=v-ext
_BFS_WALKABLE_CLIPS = frozenset({0, 1, 5, 9, 11, 12, 13})
_SHOOTABLE_CLIPS = frozenset({9, 12, 13})
_SOLID_CLIPS = frozenset({8, 10, 14, 15})


@lru_cache(maxsize=128)
def _room_masks(room_id: int) -> tuple[np.ndarray, np.ndarray, int, int] | None:
    """Cached padded (solid_mask, door_mask, w, h) for O(1) 13×13 local slicing."""
    solid = load_room_solid(room_id)
    if solid is None:
        return None
    arr = np.asarray(solid.collision, dtype=np.int16)
    h, w = arr.shape
    pad = GRID_CENTER
    solid_m = np.isin(arr, list(_SOLID_CLIPS)).astype(np.float32)
    door_m = np.isin(arr, list(_SHOOTABLE_CLIPS)).astype(np.float32)
    solid_pad = np.pad(solid_m, pad, mode="constant", constant_values=1.0)
    door_pad = np.pad(door_m, pad, mode="constant", constant_values=0.0)
    return solid_pad, door_pad, w, h


def _tile_walkable(solid: RoomSolid, bx: int, by: int) -> bool:
    if not (0 <= bx < solid.width and 0 <= by < solid.height):
        return False
    return int(solid.collision[by][bx]) in _BFS_WALKABLE_CLIPS


def _has_los(solid: RoomSolid, x0: int, y0: int, x1: int, y1: int) -> bool:
    """Check if every tile along the line from (x0, y0) to (x1, y1) is walkable."""
    steps = max(abs(x1 - x0), abs(y1 - y0))
    if steps <= 1:
        return True
    for i in range(1, steps + 1):
        t = i / steps
        tx = int(round(x0 + (x1 - x0) * t))
        ty = int(round(y0 + (y1 - y0) * t))
        if not _tile_walkable(solid, tx, ty):
            return False
    return True


@lru_cache(maxsize=128)
def _bfs_distance_field(
    room_id: int, target_bx: int, target_by: int
) -> tuple[np.ndarray, int, int] | None:
    """Compute 4-connected BFS distance grid (H, W) in tiles from target tile."""
    solid = load_room_solid(room_id)
    if solid is None:
        return None
    h, w = solid.height, solid.width
    tx = max(0, min(w - 1, int(target_bx)))
    ty = max(0, min(h - 1, int(target_by)))

    dist = np.full((h, w), -1, dtype=np.int32)
    q: deque[tuple[int, int]] = deque()
    # Seed target tile and immediate walkable neighbors (handles door caps)
    for dy in range(-2, 3):
        for dx in range(-2, 3):
            nx, ny = tx + dx, ty + dy
            if _tile_walkable(solid, nx, ny) and dist[ny, nx] < 0:
                dist[ny, nx] = abs(dx) + abs(dy)
                q.append((nx, ny))
    if not q:
        dist[ty, tx] = 0
        q.append((tx, ty))

    while q:
        x, y = q.popleft()
        d = dist[y, x] + 1
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            nx, ny = x + dx, y + dy
            if 0 <= nx < w and 0 <= ny < h and dist[ny, nx] < 0 and _tile_walkable(solid, nx, ny):
                dist[ny, nx] = d
                q.append((nx, ny))
    return dist, w, h


def bfs_compass(
    room_id: int,
    samus_x: int,
    samus_y: int,
    target_x: int,
    target_y: int,
    lookahead_tiles: int = 5,
) -> tuple[float, float, float]:
    """Return ``(dir_x, dir_y, morph_hint)`` following the walkable corridor BFS."""
    solid = load_room_solid(room_id)
    if solid is None:
        dx = float(target_x - samus_x)
        dy = float(target_y - samus_y)
        norm = max(1.0, float(np.hypot(dx, dy)))
        return dx / norm, dy / norm, 0.0

    field = _bfs_distance_field(room_id, target_x // TILE_PX, target_y // TILE_PX)
    if field is None:
        dx = float(target_x - samus_x)
        dy = float(target_y - samus_y)
        norm = max(1.0, float(np.hypot(dx, dy)))
        return dx / norm, dy / norm, 0.0

    dist, w, h = field
    # Samus's feet are around (samus_x, samus_y + 12)
    sx = max(0, min(w - 1, int(samus_x) // TILE_PX))
    sy = max(0, min(h - 1, (int(samus_y) + 12) // TILE_PX))

    # Find nearest reachable tile around Samus if standing slightly inside a slope/edge
    cur_x, cur_y = sx, sy
    if dist[cur_y, cur_x] < 0:
        best_d = 10**9
        for r in range(1, 4):
            for dy in range(-r, r + 1):
                for dx in range(-r, r + 1):
                    nx, ny = sx + dx, sy + dy
                    if 0 <= nx < w and 0 <= ny < h and dist[ny, nx] >= 0:
                        if dist[ny, nx] < best_d:
                            best_d = dist[ny, nx]
                            cur_x, cur_y = nx, ny
            if best_d < 10**9:
                break

    if dist[cur_y, cur_x] < 0:
        dx = float(target_x - samus_x)
        dy = float(target_y - samus_y)
        norm = max(1.0, float(np.hypot(dx, dy)))
        return dx / norm, dy / norm, 0.0

    # Walk greedily down the BFS gradient, stopping if line-of-sight hits a wall corner
    px, py = cur_x, cur_y
    morph_hint = 0.0
    los_x, los_y = cur_x, cur_y
    los_open = True
    for step in range(lookahead_tiles):
        best_val = dist[py, px]
        best_next = (px, py)
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            nx, ny = px + dx, py + dy
            if 0 <= nx < w and 0 <= ny < h and 0 <= dist[ny, nx] < best_val:
                best_val = dist[ny, nx]
                best_next = (nx, ny)
        if best_next == (px, py):
            break
        px, py = best_next
        if los_open and _has_los(solid, cur_x, cur_y, px, py):
            los_x, los_y = px, py
        else:
            los_open = False
        # Check if this corridor tile has solid directly above AND below (1-tile morph gap!)
        if step < 4:
            above_solid = not _tile_walkable(solid, px, py - 1)
            below_solid = not _tile_walkable(solid, px, py + 1)
            if above_solid and below_solid:
                morph_hint = 1.0

    # Compute pixel vector toward the visible BFS waypoint (or exact target when close)
    if dist[cur_y, cur_x] <= 5:
        vx = float(target_x - samus_x)
        vy = float(target_y - samus_y)
    else:
        vx = float(los_x * TILE_PX + 8 - samus_x)
        vy = float(los_y * TILE_PX + 8 - (samus_y + 12))
    norm = max(1.0, float(np.hypot(vx, vy)))
    return float(vx / norm), float(vy / norm), morph_hint


def active_target_for_state(
    state: Any, objective: RoomObjective
) -> tuple[int, int, bool, bool, bool]:
    """Resolve current (target_x, target_y, is_elevator, is_item, is_boss)."""
    # Sub-objective: collect item first (e.g. Morph Ball, First Missiles, Bombs)
    if objective.item_mask and not (int(state.collected_items) & objective.item_mask):
        return objective.item_x, objective.item_y, False, True, False
    if objective.require_missiles and int(state.max_missiles) < objective.require_missiles:
        return objective.item_x, objective.item_y, False, True, False
    return (
        objective.target_x,
        objective.target_y,
        objective.is_elevator,
        objective.is_item,
        objective.is_boss,
    )


def build_reactive_observation(
    env: Any,
    objective: RoomObjective,
    *,
    frame: int = 0,
) -> tuple[torch.Tensor, torch.Tensor, Any]:
    """Read live emulator state -> ``(grid [1,3,13,13], scalars [1,32], parsed_state)``."""
    state = parse_env_state(env, frame=frame, mode="nav")
    ram = env.get_ram()
    enemies: list[Enemy] = [e for e in list_enemies(ram) if int(e.hp) > 0]
    room_id = int(state.room_id)
    sx = int(state.samus_x)
    sy = int(state.samus_y)
    # Clamp unsigned wrap-around (e.g. elevator spawn y=65531)
    if sy > 32768:
        sy = 0

    target_x, target_y, is_elevator, is_item, is_boss = active_target_for_state(state, objective)
    # Sleeping Bomb Torizo statue (0xEEFF while AI5 == 0xC95E) is not yet a combat threat
    # once Bombs have been collected and Samus needs to step left to wake it up.
    if is_boss and int(state.room_id) == 0x9804 and enemies:
        bt_ai5 = int(ram[0x0FB2]) | (int(ram[0x0FB3]) << 8)
        if bt_ai5 == 0xC95E:
            enemies = [e for e in enemies if int(e.enemy_id) != 0xEEFF]

    # 1. Build 3-channel 13×13 local occupancy grid centered on Samus (vectorized O(1) slice)
    grid = np.zeros((1, GRID_CHANNELS, GRID_SIZE, GRID_SIZE), dtype=np.float32)
    masks = _room_masks(room_id)
    if masks is not None:
        solid_pad, door_pad, rw, rh = masks
        bx = max(0, min(rw - 1, sx // TILE_PX))
        by = max(0, min(rh - 1, sy // TILE_PX))
        grid[0, 0] = solid_pad[by : by + GRID_SIZE, bx : bx + GRID_SIZE]
        grid[0, 1] = door_pad[by : by + GRID_SIZE, bx : bx + GRID_SIZE]

    for enemy in enemies:
        ec = int(round((int(enemy.x) - sx) / TILE_PX)) + GRID_CENTER
        er = int(round((int(enemy.y) - sy) / TILE_PX)) + GRID_CENTER
        if 0 <= er < GRID_SIZE and 0 <= ec < GRID_SIZE:
            grid[0, 2, er, ec] = 1.0

    # 2. Compute BFS local corridor compass
    dir_x, dir_y, morph_hint = bfs_compass(room_id, sx, sy, target_x, target_y)

    # 3. Populate 32-float scalar sensor vector
    sc = np.zeros((1, SCALAR_DIM), dtype=np.float32)
    dx_goal = float(np.clip((target_x - sx) / 128.0, -2.0, 2.0))
    dy_goal = float(np.clip((target_y - sy) / 128.0, -2.0, 2.0))
    dist_goal = float(min(4.0, np.hypot(target_x - sx, target_y - sy) / 256.0))

    pose = int(state.pose)
    mtype = int(state.movement_type)
    vdir = int(state.vertical_direction)
    facing = int(state.facing)
    morphed = 1.0 if (mtype in (0x04, 0x07, 0x08, 0x11, 0x12, 0x13) or pose in _MORPH_POSES) else 0.0
    crouched = 1.0 if (mtype == 0x05 or pose in _CROUCH_POSES) else 0.0
    wall_latched = 1.0 if (mtype == 0x14 or pose in _WALL_JUMP_POSES) else 0.0
    ordinary = 1.0 if (int(state.game_state) == GS_ORDINARY and int(state.door_transition) == 0) else 0.0

    sc[0, SC["dir_x"]] = dir_x
    sc[0, SC["dir_y"]] = dir_y
    sc[0, SC["dist_goal"]] = dist_goal
    sc[0, SC["dx_goal"]] = dx_goal
    sc[0, SC["dy_goal"]] = dy_goal
    sc[0, SC["facing_right"]] = 1.0 if facing == FACING_RIGHT else 0.0
    sc[0, SC["facing_left"]] = 1.0 if facing == FACING_LEFT else 0.0
    sc[0, SC["grounded"]] = 1.0 if vdir == 0 else 0.0
    sc[0, SC["rising"]] = 1.0 if vdir == 1 else 0.0
    sc[0, SC["falling"]] = 1.0 if vdir == 2 else 0.0
    sc[0, SC["morphed"]] = morphed
    sc[0, SC["crouched"]] = crouched
    sc[0, SC["wall_latched"]] = wall_latched
    sc[0, SC["vx_abs"]] = min(1.0, (abs(float(state.velocity_x)) + abs(float(state.momentum_x))) / 4.0)
    sc[0, SC["vy_abs"]] = min(1.0, abs(float(state.velocity_y)) / 4.0)
    sc[0, SC["ordinary"]] = ordinary
    sc[0, SC["door_trans"]] = 1.0 if int(state.door_transition) != 0 else 0.0
    sc[0, SC["has_morph"]] = 1.0 if (int(state.collected_items) & MORPH_BALL_MASK) else 0.0
    sc[0, SC["has_bombs"]] = 1.0 if (int(state.collected_items) & BOMBS_MASK) else 0.0
    sc[0, SC["has_missiles"]] = 1.0 if int(state.missiles) > 0 else 0.0
    sc[0, SC["missile_selected"]] = 1.0 if int(state.selected_item) == 1 else 0.0
    sc[0, SC["goal_is_elevator"]] = 1.0 if is_elevator else 0.0
    sc[0, SC["goal_is_item"]] = 1.0 if is_item else 0.0
    sc[0, SC["goal_is_boss"]] = 1.0 if is_boss else 0.0

    # Nearest living enemy within 180px
    if enemies:
        nearest = min(enemies, key=lambda e: (int(e.x) - sx) ** 2 + (int(e.y) - sy) ** 2)
        edist = float(np.hypot(int(nearest.x) - sx, int(nearest.y) - sy))
        if edist <= 180.0:
            sc[0, SC["enemy_present"]] = 1.0
            sc[0, SC["enemy_dx"]] = float(np.clip((int(nearest.x) - sx) / 128.0, -2.0, 2.0))
            sc[0, SC["enemy_dy"]] = float(np.clip((int(nearest.y) - sy) / 128.0, -2.0, 2.0))
            sc[0, SC["enemy_close"]] = 1.0 if edist <= 64.0 else 0.0

    sc[0, SC["invuln"]] = 1.0 if int(state.invincibility_timer) > 0 else 0.0
    sc[0, SC["health_low"]] = 1.0 if int(state.health) < 35 else 0.0
    sc[0, SC["want_morph_hint"]] = morph_hint
    sc[0, SC["door_needs_missile"]] = 1.0 if objective.door_needs_missile else 0.0

    return torch.from_numpy(grid), torch.from_numpy(sc), state


@dataclass
class RoomRunResult:
    room_id: int
    name: str
    cleared: bool
    frames: int
    end_room_id: int
    end_pos: tuple[int, int]
    health: int
    items: int
    missiles: int


def run_reactive_route(
    env: Any,
    net: DirectWeightReactiveNet,
    route: tuple[RoomObjective, ...],
    *,
    max_frames_per_room: int = 2400,
    record_frames: list[tuple[np.ndarray, dict[str, Any]]] | None = None,
    record_stride: int = 1,
) -> list[RoomRunResult]:
    """Run ``DirectWeightReactiveNet`` continuously across a multi-room route."""
    net.eval()
    h = net.init_hidden(1)
    results: list[RoomRunResult] = []
    global_frame = 0

    for obj in route:
        room_frames = 0
        cleared = False
        st = parse_env_state(env, frame=global_frame, mode="nav")
        if int(st.room_id) != obj.room_id:
            # Wait briefly if still finishing previous door transition
            idle = np.zeros(12, dtype=np.int8)
            for _ in range(180):
                env.step(idle)
                global_frame += 1
                st = parse_env_state(env, frame=global_frame, mode="nav")
                if int(st.room_id) == obj.room_id:
                    break

        with torch.no_grad():
            for _ in range(max_frames_per_room):
                grid, scalars, st = build_reactive_observation(env, obj, frame=global_frame)
                probs, h, l1, l2 = net(grid, scalars, h)
                action = (probs[0].numpy() > 0.5).astype(np.int8)

                rgb, _, _, _, _ = env.step(action)
                room_frames += 1
                global_frame += 1

                if record_frames is not None and (global_frame % record_stride == 0):
                    record_frames.append(
                        (
                            rgb.copy(),
                            {
                                "frame": global_frame,
                                "room_id": int(st.room_id),
                                "room_name": obj.name,
                                "pos": (int(st.samus_x), int(st.samus_y)),
                                "health": int(st.health),
                                "buttons": action.copy(),
                                "probs": probs[0].numpy().copy(),
                                "h": h[0].numpy().copy(),
                                "l2_top": l2[0].numpy().copy(),
                            },
                        )
                    )

                st_after = parse_env_state(env, frame=global_frame, mode="nav")
                if obj.next_room_id is not None and int(st_after.room_id) == obj.next_room_id:
                    # Wait for door transition settle to ordinary state
                    for _ in range(220):
                        if int(st_after.game_state) == GS_ORDINARY and int(st_after.door_transition) == 0:
                            break
                        rgb, _, _, _, _ = env.step(action)
                        room_frames += 1
                        global_frame += 1
                        if record_frames is not None and (global_frame % record_stride == 0):
                            record_frames.append(
                                (
                                    rgb.copy(),
                                    {
                                        "frame": global_frame,
                                        "room_id": int(st_after.room_id),
                                        "room_name": obj.name,
                                        "pos": (int(st_after.samus_x), int(st_after.samus_y)),
                                        "health": int(st_after.health),
                                        "buttons": action.copy(),
                                        "probs": probs[0].numpy().copy(),
                                        "h": h[0].numpy().copy(),
                                        "l2_top": l2[0].numpy().copy(),
                                    },
                                )
                            )
                        st_after = parse_env_state(env, frame=global_frame, mode="nav")
                    cleared = True
                    break
                if int(st_after.health) <= 0:
                    break

        st_end = parse_env_state(env, frame=global_frame, mode="nav")
        results.append(
            RoomRunResult(
                room_id=obj.room_id,
                name=obj.name,
                cleared=cleared,
                frames=room_frames,
                end_room_id=int(st_end.room_id),
                end_pos=(int(st_end.samus_x), int(st_end.samus_y)),
                health=int(st_end.health),
                items=int(st_end.collected_items),
                missiles=int(st_end.missiles),
            )
        )
        if not cleared:
            break

    return results
