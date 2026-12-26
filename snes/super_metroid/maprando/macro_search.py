"""Offline best-first search over short controller macros, scored by the room distance field.

Fallback for climbs the reactive controller and guide-leg beam cannot fly: tall shafts
that need repeated spin / Space Jumps past ledges, shot blocks and patrolling enemies.
Real emulator snapshots are expanded in order of remaining tile distance, so a knocked
down or missed jump just means another branch gets expanded. Each time the search gets
meaningfully closer, ``finisher`` (the reactive navigator) is tried from that snapshot.

Only controller inputs reach the tape: the search runs on ``env`` and is rewound, then
the winning inputs are replayed through ``session.step``. Never use it in live mode.
"""

from __future__ import annotations

import heapq
import time
import zlib
from typing import Any, Callable, Sequence

import numpy as np

from retro_harness.actions import buttons
from super_metroid import ram
from super_metroid.combat.enemies.scan import list_enemies
from super_metroid.maprando import reactive_nav
from super_metroid.rooms import pathfind

_DIRS: tuple[tuple[str, ...], ...] = (("LEFT",), ("RIGHT",), ())
# (kind, direction buttons). Every jump kind releases A first so the press registers.
MACROS: tuple[tuple[str, tuple[str, ...]], ...] = tuple(
    [(kind, d) for kind in ("hold", "jump", "cont", "sj") for d in _DIRS]
    + [(kind, d) for kind in ("runjump", "spin", "shootspin") for d in _DIRS[:2]]
    + [("shoot", ()), ("shootA", ()), ("super", ())]
)


def _macro_frames(env: Any, kind: str, d: tuple[str, ...]) -> list[np.ndarray]:
    """Step one macro on ``env`` and return the button frames it used."""
    out: list[np.ndarray] = []

    def press(keys: tuple[str, ...], n: int) -> None:
        for i in range(n):
            act = buttons(*[k for k in keys if not (k == "X" and i % 4 >= 2)])
            env.step(act)
            out.append(act)

    def select(item: int) -> None:
        for _ in range(4):
            if ram.parse_env_state(env).selected_item == item:
                return
            press(("SELECT",), 1)
            press((), 2)

    if kind == "super":
        # Clear a patrolling enemy (e.g. a beam-proof Ripper) out of a shaft.
        if ram.parse_env_state(env).super_missiles > 0:
            select(2)
            press(("UP", "X"), 2)
            press((), 10)
            select(0)
    elif kind == "hold":
        press(d, 8)
    elif kind == "jump":
        press(d, 1)
        press(d + ("A",), 14)
    elif kind == "cont":
        press(d + ("A",), 10)
    elif kind == "runjump":
        press(d, 4)
        press(d + ("A",), 14)
    elif kind == "spin":
        press(d, 11)
        press(d + ("A",), 14)
    elif kind == "shoot":
        press(("UP", "X"), 8)
    elif kind == "shootA":
        press(("UP", "X", "A"), 10)
    elif kind == "shootspin":
        press(("UP", "X"), 4)
        press(d, 6)
        press(d + ("A",), 14)
    elif kind == "sj":
        # Fall until the Space Jump re-trigger window opens, then press.
        for i in range(70):
            st = ram.parse_env_state(env)
            if st.vertical_direction == 2 and st.velocity_y >= 3:
                break
            if st.vertical_direction == 0 and i > 4:
                break
            press(d, 1)
        press(d + ("A",), 12)
    return out


def _tile_score(dist: np.ndarray, x: int, y: int) -> float:
    """Bilinear distance-field sample at Samus's centre, ignoring solid corners."""
    h, w = dist.shape
    fx, fy = x / 16 - 0.5, y / 16 - 0.5
    bx, by = int(fx), int(fy)
    total = weight = 0.0
    for dx in (0, 1):
        for dy in (0, 1):
            v = dist[min(max(by + dy, 0), h - 1), min(max(bx + dx, 0), w - 1)]
            wt = (1 - abs(fx - (bx + dx))) * (1 - abs(fy - (by + dy)))
            if np.isfinite(v) and wt > 0:
                total += float(v) * wt
                weight += wt
    return total / weight if weight > 0 else float("inf")


def climb_distance_field(env: Any, target_px: tuple[int, int], goal_kind: str) -> np.ndarray:
    """Room distance field to ``target_px`` that routes around unbroken bomb blocks."""
    clip = ram.read_room_clipdata(env)
    caps = pathfind.inventory_caps_from_state(ram.parse_env_state(env))
    field = reactive_nav.build_live_nav_field(clip.clip, clip.bts, caps, target_px, goal_kind=goal_kind)
    open_ = field.traversable & (field.res_clip != 0xF)
    dist = reactive_nav._reverse_distance_field(open_, np.ones(open_.shape, np.float32), field.target_blk)
    st = ram.parse_env_state(env)
    if not np.isfinite(_tile_score(dist, st.samus_x, st.samus_y)):
        return field.dist_grid
    return dist


def shot_block_cells(env: Any) -> np.ndarray:
    """WRAM offsets of the collision bytes of this room's (respawning) shot blocks."""
    clip = ram.read_room_clipdata(env)
    ys, xs = np.nonzero((clip.clip == 0xC) & (clip.bts < 0x40))
    return ram.ADDR_LEVEL_DATA + 2 * (ys * clip.width + xs) + 1


def _broken(wram: np.ndarray, cells: np.ndarray) -> int:
    return int(np.count_nonzero((wram[cells] >> 4) != 0xC))


def _enemies_alive(wram: np.ndarray) -> int:
    return sum(1 for e in list_enemies(wram) if e.hp > 0)


def _enemy_phase(wram: np.ndarray, x: int, y: int) -> tuple[tuple[int, int], ...]:
    """Coarse positions of enemies near Samus, so waiting out a patrol is a new state."""
    return tuple(
        (e.x // 24, e.y // 24)
        for e in list_enemies(wram)
        if e.hp > 0 and abs(e.x - x) < 128 and -220 < e.y - y < 64
    )


def search_macro_path(
    session: Any,
    target_px: tuple[int, int],
    finisher: Callable[[], bool],
    *,
    goal_kind: str = "door",
    deadline: float | None = None,
    max_seconds: float = 240.0,
    max_nodes: int = 6000,
    min_gain_tiles: float = 3.0,
    log: Callable[[str], None] | None = None,
    macros: Sequence[tuple[str, tuple[str, ...]]] = MACROS,
) -> bool:
    """Search toward ``target_px`` and let ``finisher`` close the goal.

    ``finisher`` runs on the live ``session`` from a promising snapshot and returns True
    once the goal is reached; on False the session is rewound. Returns True with the
    search prefix and the finisher's frames recorded, else False with the session
    exactly as it was on entry.
    """
    env = session.env
    t_end = time.monotonic() + max_seconds
    if deadline is not None:
        t_end = min(t_end, deadline)
    root = env.em.get_state()
    root_frame = int(session.frame)
    start = ram.parse_env_state(env)
    room_id = int(start.room_id)
    start_hp = int(start.health)
    dist = climb_distance_field(env, target_px, goal_kind)
    start_score = _tile_score(dist, start.samus_x, start.samus_y)
    if not np.isfinite(start_score):
        return False

    cells = shot_block_cells(env)
    start_enemies = _enemies_alive(ram._as_wram_u8(env))
    # node: (snapshot, parent index, frames from parent)
    nodes: list[tuple[bytes, int, list[np.ndarray]]] = [(zlib.compress(root, 1), -1, [])]
    heap: list[tuple[float, int, int]] = [(start_score, 0, 0)]
    seen: set[tuple[Any, ...]] = set()
    best = start_score
    tried_at = start_score
    best_broken = 0

    def path_to(index: int) -> list[np.ndarray]:
        chain: list[list[np.ndarray]] = []
        while index > 0:
            _, parent, frames = nodes[index]
            chain.append(frames)
            index = parent
        return [f for frames in reversed(chain) for f in frames]

    def _rewind_root() -> None:
        env.em.set_state(root)
        session.frame = root_frame
        record = session.frames if isinstance(getattr(session, "frames", None), list) else None
        if record is not None and len(record) > root_frame:
            del record[root_frame:]
        session.sync_state()

    def try_finish(index: int) -> bool:
        _rewind_root()
        try:
            for act in path_to(index):
                session.step(act, "maprando_macro_search")
            if finisher():
                return True
        except Exception:
            _rewind_root()
            return False
        _rewind_root()
        return False

    while heap and time.monotonic() < t_end and len(nodes) < max_nodes * 4:
        _, index, depth = heapq.heappop(heap)
        blob = zlib.decompress(nodes[index][0])
        for kind, d in macros:
            env.em.set_state(blob)
            frames = _macro_frames(env, kind, d)
            st = ram.parse_env_state(env)
            if int(st.room_id) != room_id or st.door_transition or st.health <= 0:
                continue
            wram = ram._as_wram_u8(env)
            broken = _broken(wram, cells)
            killed = max(0, start_enemies - _enemies_alive(wram))
            key = (
                killed,
                _enemy_phase(wram, st.samus_x, st.samus_y),
                broken,
                st.samus_x // 5, st.samus_y // 5, st.pose, st.vertical_direction, st.velocity_y,
                kind not in ("hold", "shoot"), depth // 8, st.health,
            )
            if key in seen:
                continue
            seen.add(key)
            score = _tile_score(dist, st.samus_x, st.samus_y)
            if not np.isfinite(score):
                continue
            nodes.append((zlib.compress(env.em.get_state(), 1), index, frames))
            child = len(nodes) - 1
            # A small depth and damage cost keeps equal-distance branches short and safe.
            cost = score + 0.35 * (depth + 1) + 0.05 * (start_hp - st.health) - killed * 8.0
            heapq.heappush(heap, (cost, child, depth + 1))
            if score < best:
                best = score
            if broken > best_broken:
                # A gate just opened and will respawn: search again from here only.
                best_broken, tried_at = broken, start_score
                heap, seen = [(cost, child, depth + 1)], set()
                if log:
                    log(f"  macro search: shot block open at ({st.samus_x},{st.samus_y}) after {len(nodes)} nodes")
                break
            if score <= tried_at - min_gain_tiles or (score <= 3.0 and score < tried_at - 0.5):
                tried_at = score
                snapshot = env.em.get_state()
                if log:
                    log(f"  macro search: {score:.1f} tiles at ({st.samus_x},{st.samus_y}) after {len(nodes)} nodes")
                if try_finish(child):
                    return True
                env.em.set_state(snapshot)
        if len(heap) > max_nodes:
            heap = heapq.nsmallest(max_nodes // 2, heap)

    _rewind_root()
    if log:
        log(f"  macro search: gave up at {best:.1f} tiles (start {start_score:.1f}), {len(nodes)} nodes")
    return False
