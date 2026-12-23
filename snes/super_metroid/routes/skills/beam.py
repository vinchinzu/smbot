"""Parallel beam search over held-button chords from a live snapshot.

One search kit for movement legs. Promoted from the V8 First Missiles
experiments (``recordings/speed_benchmarks/v8_first_missiles_sonnet/beam.py``,
three rooms cut) with the spawn pool and fast ``em.step`` loop of
``combat.phantoon.search_phantoon_fight``.

:func:`sweep_drops` is the same kind of search with pickups as the goal.

A node is a snapshot plus the chord path that reached it. Workers restore,
play each chord for ``chunk`` frames and report RAM features; the parent ranks
children by progress along a guide polyline (a human or TAS line through the
room) and keeps a beam that stays diverse by position cell. The guide only
steers the ranking: the ROM decides what each chord does, so the same spec
re-plans from any entry pose, RNG or energy.

A climb that must look clean sets ``max_drop`` / ``miss_cost``: the search then
follows Samus's footing (ground or a wall kick), drops paths that fall below it
and charges jumps that gain no height. :func:`play_climb` carries the footing
across chained legs so a miss cannot hide in a seam.

Nothing writes RAM. :func:`play_beam` replays the winning buttons through the
caller's session, so the master tape records them and the power-on proof
covers them like any other Skill.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, replace
from typing import Any, Callable, NamedTuple, Sequence

import numpy as np

from retro_harness.fastcore import (
    STEP_GOAL_DOOR,
    STEP_GOAL_GROUNDED,
    STEP_GOAL_REGION,
    STEP_NO_DAMAGE,
    STEP_STOP_DEAD,
    STEP_STOP_GS,
    STEP_TRACK_HURT,
    StateSlots,
)
from retro_harness.fastcore.pool import SearchContext, get_pool, make_state_slots, worker_ctx, worker_env
from super_metroid.ram import SuperMetroidState
from super_metroid.rooms.pathfind import InventoryCaps
from super_metroid.routes.runtime import ControllerSession
from super_metroid.routes.skills.race import RolloutSession

# SNES-12 order used by every tape in this package.
_NAMES = ("B", "Y", "SELECT", "START", "UP", "DOWN", "LEFT", "RIGHT", "A", "X", "L", "R")
_SHORT = {"U": "UP", "D": "DOWN", "L": "LEFT", "R": "RIGHT", "SE": "SELECT", "ST": "START", "l": "L", "r": "R"}


def chord(text: str) -> np.ndarray:
    """``"L+B+A"`` -> one SNES-12 action row; ``"-"`` is idle. ``l``/``r`` are shoulders."""
    row = np.zeros(12, dtype=np.int8)
    if text in ("", "-"):
        return row
    for part in text.split("+"):
        row[_NAMES.index(_SHORT.get(part, part))] = 1
    return row


def chord_cycle(text: str) -> np.ndarray:
    """``"R+B/R+B+l"`` -> rows played in turn, one a frame (a run alternating a shoulder is faster)."""
    return np.stack([chord(part) for part in text.split("/")])


def with_pumps(chords: Sequence[str]) -> tuple[str, ...]:
    """Append TAS shoulder-alternation run cycles when plain runs are present."""
    out = list(chords)
    for base, cyc in (("R+B", "R+B/R+B+l"), ("L+B", "L+B/L+B+l")):
        if base in out and cyc not in out:
            out.append(cyc)
    return tuple(out)


def inventory_chords(
    caps: InventoryCaps,
    *,
    ascending: bool = False,
    needs_morph: bool = False,
    needs_bomb: bool = False,
    needs_shoot: bool = True,
    needs_select: bool = False,
) -> tuple[str, ...]:
    """Build a beam-search chord palette tailored to ``caps`` and leg needs."""
    out: list[str] = ["-", "L", "R", "L+B", "R+B", "L+A", "R+A", "L+B+A", "R+B+A"]
    if needs_shoot:
        out.extend(("L+X", "R+X", "A+X", "L+B+X", "R+B+X", "L+B+A+X", "R+B+A+X"))
    if ascending:
        out.append("A")
    if caps.space_jump:
        out.extend(("L+A/L/L", "R+A/R/R", "A/-/-"))
    if needs_morph and caps.morph:
        out.extend(("D/-/-", "D+A", "U/-/-", "D+L", "D+R"))
    if needs_bomb and caps.bombs:
        out.extend(("X/-/-", "L+X/L/L", "R+X/R/R"))
    if needs_select:
        out.extend(("SE/-/-", "Y/-/-"))
    return tuple(dict.fromkeys(out))


def inventory_watch(
    *,
    needs_select: bool = False,
    needs_speed: bool = False,
    needs_spikes: bool = False,
) -> tuple[tuple[int, int], ...]:
    """Return ``(addr, div)`` watch tuples for item selection, speed/spark, or i-frames."""
    out: list[tuple[int, int]] = []
    if needs_select:
        out.append((0x09D2, 1))
    if needs_speed:
        out.extend(((0x0B3E, 1), (0x0A68, 4)))
    if needs_spikes:
        out.append((0x18A8, 4))
    return tuple(out)


def _env_rom_path(env: Any) -> str | None:
    from super_metroid.dev import common

    fn = getattr(common, "env_rom_path", None)
    if fn is not None:
        return fn(env)
    return getattr(env, "rom_path", None)


def _make_search_factory(backend: str, *, skip_dsp: bool, rom_path: str | None) -> Any:
    from super_metroid.dev.common import SearchEnvFactory

    if rom_path is None:
        return SearchEnvFactory(backend, skip_dsp=skip_dsp)
    return SearchEnvFactory(backend, skip_dsp=skip_dsp, rom_path=rom_path)


def _guide_ascending(guide: Sequence[tuple[int, int]]) -> tuple[bool, ...]:
    """Per-segment mask: True when segment ``i`` climbs upward by more than 8 px."""
    return tuple(guide[i + 1][1] < guide[i][1] - 8 for i in range(len(guide) - 1))


def _guide_cum(guide: Sequence[tuple[int, int]]) -> list[float]:
    cum = [0.0]
    for (ax, ay), (bx, by) in zip(guide, guide[1:]):
        cum.append(cum[-1] + math.hypot(bx - ax, by - ay))
    return cum


def _row_mask(row: np.ndarray) -> int:
    bits = 0
    for i in range(len(row)):
        if row[i]:
            bits |= 1 << i
    return bits


@dataclass(frozen=True)
class BeamSpec:
    """What one leg search is after. Coordinates are room pixels."""

    room: int
    guide: tuple[tuple[int, int], ...]
    chords: tuple[str, ...]
    goal_x: tuple[int, int]
    goal_y: tuple[int, int]
    # "region": ordinary gameplay in the box; "door": transition starts in the box;
    # "item": the ``goal_items`` bits are collected; "power_bombs": pack collected;
    # "beam": the ``goal_items`` beam bits; "missiles" / "supers" / "energy" /
    # "reserve": capacity reaches ``goal_items``; "pickup": ``goal_words`` holds.
    goal: str = "region"
    goal_items: int = 0
    goal_grounded: bool = False  # region/door goal also needs no vertical motion
    # (address, divisor, wanted) words that must all read ``wanted`` at the goal,
    # such as blocks the next leg needs open.
    goal_words: tuple[tuple[int, int, int], ...] = ()
    chunk: int = 3
    width: int = 200
    per_cell: int = 25
    tube: float = 48.0
    speed_weight: float = 6.0
    energy_weight: float = 25.0
    no_damage: bool = False  # reject any frame with energy loss, even before a refill
    max_damage: int = 0  # drop a path that has lost more than this since the leg began; 0 = no limit
    max_frames: int = 900
    extra_frames: int = 9  # keep expanding this long after the first hit
    jobs: int = 0  # 0 = cpu_count - 4
    # (address, divisor) words that make two nodes at one position distinct,
    # such as bomb timers or an enemy's freeze timer.
    watch: tuple[tuple[int, int], ...] = ()
    # (address, divisor, wanted, points): guide progress cannot see a shot
    # block break, so a node earns ``points`` while the word reads ``wanted``.
    reward: tuple[tuple[int, int, int, float], ...] = ()
    # (address, divisor, wanted) words: a node lives only while one of them reads
    # ``wanted``, such as a shot still in flight or the block it has opened.
    need: tuple[tuple[int, int, int], ...] = ()
    smooth: bool = False  # fold needless input taps away before playing (see smooth_actions)
    # Climbing without misses (see :func:`follow`). All off by default.
    max_drop: int = 0  # drop a node this far below its last footing
    miss_cost: float = 0.0  # score lost for each jump or kick that gains no height
    footing_quota: float = 0.0  # beam share kept for the highest footings
    segment_climbing: bool = False  # enforce climbing rules only on ascending guide segments
    lookahead_segs: int = 3  # forward guide segments checked by _progress
    # A moonfall falls with vertical direction 0 (``$0B36``), so the fall-speed
    # bonus would see it as standing; set this for legs that moonfall.
    moonfall: bool = False
    rom_path: str | None = None  # optional ROM override for search worker pools
    stall_depths: int = 0  # abort search early after this many depths without +16 score gain (0 = off)

    def __post_init__(self) -> None:
        # The frontier lives in ``width`` shared state slots; a share above 1
        # would keep more nodes than there are slots.
        if not 0.0 <= self.footing_quota <= 1.0:
            raise ValueError(f"footing_quota is a share of the beam in [0, 1], got {self.footing_quota}")

    @property
    def climbing(self) -> bool:
        return bool(self.max_drop or self.miss_cost or self.footing_quota)


@dataclass(frozen=True)
class BeamHit:
    frames: int
    actions: np.ndarray
    energy: int
    features: dict[str, Any]


class Footing(NamedTuple):
    """Where Samus last had something to push off, and the jumps wasted so far."""

    x: int
    y: int  # NO_FOOTING until she first stands or kicks
    airborne: bool
    takeoff: int
    misses: int
    wall: bool  # the footing is a wall kick
    kicking: bool
    apex: int  # highest point since the footing


# A jump this tall that comes down no higher was a climb that failed, wherever
# it landed; a shorter one that moved along is only a hop.
_FAILED_RISE = 96


NO_FOOTING = 1 << 20
_WALL_KICK_POSES = frozenset({0x83, 0x84})


def start_footing(f: dict[str, Any]) -> Footing:
    standing = f["vdir"] == 0 and f["yspd"] == 0
    y = int(f["y"]) if standing else NO_FOOTING
    return Footing(int(f["x"]), y, not standing, y, 0, False, f["pose"] in _WALL_KICK_POSES, int(f["y"]))


def follow(
    spec: BeamSpec, footing: Footing, f: dict[str, Any], *, ascending: bool = True,
) -> tuple[Footing, bool]:
    """Advance the footing by one frame; the flag is False once Samus fell too far."""
    fx, fy, air, takeoff, misses, wall, kicking, apex = footing
    x, y = int(f["x"]), int(f["y"])
    kick = f["pose"] in _WALL_KICK_POSES
    if spec.segment_climbing and not ascending:
        standing = f["vdir"] == 0 and f["yspd"] == 0
        return Footing(x, y, not standing, y, misses, False, kick, y), True
    apex = min(apex, y)
    if kick:
        if not kicking:
            if wall and y > fy - 12:
                misses += 1  # kicked the wall again without gaining on it
            fx, fy, air, takeoff, wall, apex = x, y, True, y, True, y
    elif f["vdir"] == 0 and f["yspd"] == 0:
        if air and y > takeoff - 8 and (abs(x - fx) < 40 or takeoff - apex > _FAILED_RISE):
            misses += 1  # came down no higher
        fx, fy, air, takeoff, wall, apex = x, y, False, y, False, y
    elif not air:
        air, takeoff = True, fy
    held = not spec.max_drop or y <= fy + spec.max_drop
    return Footing(fx, fy, air, takeoff, misses, wall, kick, apex), held


# ---------------------------------------------------------------- worker side
_FEAT_ADDRS = np.array(
    [0x0AF6, 0x0AF8, 0x0AFA, 0x0AFC, 0x0998, 0x079B, 0x09C2, 0x0A1C, 0x0B36, 0x0B3C,
     0x09A4, 0x09A8, 0x09C8, 0x09C4, 0x09D0, 0x0B42, 0x0B44, 0x0B46, 0x0B48, 0x0B2E, 0x0B2C,
     0x09CC, 0x09D4],
    dtype=np.uint32,
)
_FEAT_BUF = np.zeros(len(_FEAT_ADDRS), dtype=np.uint16)
_FEAT_MV = memoryview(_FEAT_BUF)


def _follow_words(
    spec: BeamSpec, footing: Footing, w: Any, *, ascending: bool = True,
) -> tuple[Footing, bool]:
    """Same as :func:`follow`, reading directly from a ``_FEAT_ADDRS`` uint16 buffer."""
    fx, fy, air, takeoff, misses, wall, kicking, apex = footing
    x, y = int(w[0]), int(w[2])
    pose = int(w[7])
    kick = pose == 0x83 or pose == 0x84
    if spec.segment_climbing and not ascending:
        standing = (int(w[8]) & 0xFF) == 0 and int(w[19]) == 0 and int(w[20]) == 0
        return Footing(x, y, not standing, y, misses, False, kick, y), True
    apex = min(apex, y)
    if kick:
        if not kicking:
            if wall and y > fy - 12:
                misses += 1  # kicked the wall again without gaining on it
            fx, fy, air, takeoff, wall, apex = x, y, True, y, True, y
    elif (int(w[8]) & 0xFF) == 0 and int(w[19]) == 0 and int(w[20]) == 0:
        if air and y > takeoff - 8 and (abs(x - fx) < 40 or takeoff - apex > _FAILED_RISE):
            misses += 1  # came down no higher
        fx, fy, air, takeoff, wall, apex = x, y, False, y, False, y
    elif not air:
        air, takeoff = True, fy
    held = not spec.max_drop or y <= fy + spec.max_drop
    return Footing(fx, fy, air, takeoff, misses, wall, kick, apex), held


def _is_goal_words(spec: BeamSpec, w: Any) -> bool:
    """Same as :func:`is_goal`, reading directly from a ``_FEAT_ADDRS`` uint16 buffer."""
    goal = spec.goal
    if goal == "region":
        if int(w[5]) != spec.room or int(w[4]) != 8:
            return False
    elif goal == "door":
        if int(w[5]) != spec.room or int(w[4]) not in (9, 11):
            return False
    elif goal == "item":
        if int(w[5]) != spec.room:
            return False
        items = int(w[10])
        if spec.goal_items == 0:
            return items > 0 or bool(spec.goal_words)
        return (items & spec.goal_items) == spec.goal_items
    elif goal == "power_bombs":
        return int(w[5]) == spec.room and int(w[14]) >= max(1, spec.goal_items)
    elif goal == "beam":
        return int(w[5]) == spec.room and (int(w[11]) & spec.goal_items) == spec.goal_items
    elif goal == "missiles":
        return int(w[5]) == spec.room and int(w[12]) >= spec.goal_items
    elif goal == "supers":
        return int(w[5]) == spec.room and int(w[21]) >= max(1, spec.goal_items)
    elif goal == "energy":
        return int(w[5]) == spec.room and int(w[13]) >= spec.goal_items
    elif goal == "reserve":
        return int(w[5]) == spec.room and int(w[22]) >= max(1, spec.goal_items)
    elif goal == "pickup":
        return int(w[5]) == spec.room and bool(spec.goal_words)
    else:
        raise ValueError(f"unknown beam goal {goal!r}")

    gx0, gx1 = spec.goal_x
    gy0, gy1 = spec.goal_y
    xi, yi = int(w[0]), int(w[2])
    if xi > gx1 or yi > gy1 or xi + 1 < gx0 or yi + 1 < gy0:
        return False
    x = xi + int(w[1]) / 65536
    y = yi + int(w[3]) / 65536
    if not (gx0 <= x <= gx1 and gy0 <= y <= gy1):
        return False
    return not spec.goal_grounded or ((int(w[8]) & 0xFF) == 0 and int(w[19]) == 0 and int(w[20]) == 0)


def _u16(ram: Any, addr: int) -> int:
    return int(ram[addr]) | int(ram[addr + 1]) << 8


def _i16(ram: Any, addr: int) -> int:
    v = _u16(ram, addr)
    return v - 0x10000 if v >= 0x8000 else v


def _wram(env: Any) -> Any:
    """Bank $7E/$7F: the fast core's live view, else a copy (it also covers $7F, unlike get_ram)."""
    ram = getattr(env, "wram", None)
    return env.data.memory.blocks[0x7E0000] if ram is None else ram


def _features_from_words(w: np.ndarray) -> dict[str, Any]:
    vy = int(w[19])
    if vy >= 0x8000:
        vy -= 0x10000
    return {
        "x": int(w[0]) + int(w[1]) / 65536, "y": int(w[2]) + int(w[3]) / 65536,
        "gs": int(w[4]), "room": int(w[5]), "E": int(w[6]), "pose": int(w[7]),
        "vdir": int(w[8]) & 0xFF, "mx": int(w[9]) & 0xFF, "items": int(w[10]),
        "beams": int(w[11]), "max_missiles": int(w[12]), "max_energy": int(w[13]),
        "max_power_bombs": int(w[14]),
        "max_supers": int(w[21]),
        "max_reserve": int(w[22]),
        "spd": int(w[15]) + int(w[16]) / 65536 + int(w[17]) + int(w[18]) / 65536,
        "yspd": abs(vy) + int(w[20]) / 65536,
    }


def _features(env: Any) -> dict[str, Any]:
    ram = _wram(env)
    return {
        "x": _u16(ram, 0x0AF6) + _u16(ram, 0x0AF8) / 65536,
        "y": _u16(ram, 0x0AFA) + _u16(ram, 0x0AFC) / 65536,
        "gs": _u16(ram, 0x0998), "room": _u16(ram, 0x079B), "E": _u16(ram, 0x09C2),
        "pose": _u16(ram, 0x0A1C), "vdir": _u16(ram, 0x0B36) & 0xFF, "mx": _u16(ram, 0x0B3C) & 0xFF,
        "items": _u16(ram, 0x09A4), "beams": _u16(ram, 0x09A8), "max_missiles": _u16(ram, 0x09C8),
        "max_energy": _u16(ram, 0x09C4),
        "max_power_bombs": _u16(ram, 0x09D0),
        "max_supers": _u16(ram, 0x09CC),
        "max_reserve": _u16(ram, 0x09D4),
        "spd": _u16(ram, 0x0B42) + _u16(ram, 0x0B44) / 65536 + _u16(ram, 0x0B46) + _u16(ram, 0x0B48) / 65536,
        "yspd": abs(_i16(ram, 0x0B2E)) + _u16(ram, 0x0B2C) / 65536,
    }


def is_goal(spec: BeamSpec, f: dict[str, Any]) -> bool:
    in_box = spec.goal_x[0] <= f["x"] <= spec.goal_x[1] and spec.goal_y[0] <= f["y"] <= spec.goal_y[1]
    on_ground = not spec.goal_grounded or (f["vdir"] == 0 and f["yspd"] == 0)
    if spec.goal == "door":
        return f["room"] == spec.room and f["gs"] in (9, 11) and in_box and on_ground
    if spec.goal == "item":
        if spec.goal_items == 0:
            return f["room"] == spec.room and (f["items"] > 0 or bool(spec.goal_words))
        return f["room"] == spec.room and f["items"] & spec.goal_items == spec.goal_items
    if spec.goal == "power_bombs":
        return f["room"] == spec.room and f["max_power_bombs"] >= max(1, spec.goal_items)
    if spec.goal == "beam":
        return f["room"] == spec.room and f["beams"] & spec.goal_items == spec.goal_items
    if spec.goal == "missiles":
        return f["room"] == spec.room and f["max_missiles"] >= spec.goal_items
    if spec.goal == "supers":
        return f["room"] == spec.room and f["max_supers"] >= max(1, spec.goal_items)
    if spec.goal == "energy":
        return f["room"] == spec.room and f["max_energy"] >= spec.goal_items
    if spec.goal == "reserve":
        return f["room"] == spec.room and f["max_reserve"] >= max(1, spec.goal_items)
    if spec.goal == "pickup":
        return f["room"] == spec.room and bool(spec.goal_words)
    if spec.goal == "region":
        return f["room"] == spec.room and f["gs"] == 8 and in_box and on_ground
    raise ValueError(f"unknown beam goal {spec.goal!r}")


def _words_hold(env: Any, spec: BeamSpec) -> bool:
    if not spec.goal_words:
        return True
    ram = _wram(env)
    return all(_u16(ram, addr) // div == want for addr, div, want in spec.goal_words)


_WORKER: dict[str, Any] = {}


def _step(env: Any, action: np.ndarray) -> dict[str, Any]:
    env.em.set_button_mask(action, 0)
    env.em.step()
    return _features(env)


_ORIG_STEP = _step


def _step_fast(env: Any, action: np.ndarray, mask: int) -> dict[str, Any]:
    if _step is not _ORIG_STEP:
        return _step(env, action)
    em = env.em
    if hasattr(em, "step_read_u16"):
        em.step_read_u16(mask, _FEAT_ADDRS.ctypes.data, len(_FEAT_ADDRS), _FEAT_BUF.ctypes.data)
        return _features_from_words(_FEAT_BUF)
    em.set_button_mask(action, 0)
    em.step()
    return _features(env)


def _step_only(env: Any, action: np.ndarray, mask: int) -> None:
    if _step is not _ORIG_STEP:
        _step(env, action)
        return
    em = env.em
    if hasattr(em, "step_mask"):
        em.step_mask(mask)
    else:
        em.set_button_mask(action, 0)
        em.step()


def _restore_bytes(em: Any, blob: bytes) -> None:
    if em.set_state(blob) is False:
        raise RuntimeError("beam: restore failed")


def _build_beam_ctx(spec: BeamSpec) -> dict[str, Any]:
    cum = _guide_cum(spec.guide)
    chords = [chord_cycle(c) for c in spec.chords]
    masks = [tuple(_row_mask(r) for r in cyc) for cyc in chords]
    masks_arr = [np.array(m, dtype=np.uint16) for m in masks]
    ascending = _guide_ascending(spec.guide)
    return {"spec": spec, "chords": chords, "masks": masks, "masks_arr": masks_arr, "cum": cum, "ascending": ascending}


def _look(blob: bytes) -> dict[str, Any]:
    env = _WORKER["env"] if "env" in _WORKER else worker_env()
    _restore_bytes(env.em, blob)
    return _features(env)


def _expand(job: tuple) -> tuple[int, bytes | None, int, list, list]:
    """Replay the node's last chord from its parent, try every chord once and rank the children."""
    key, src, last, footing, seg, layer, dst = job
    if len(layer) == 3:
        energy0, floor, where = layer
        env, spec, chords = _WORKER["env"], _WORKER["spec"], _WORKER["chords"]
        chords = [c if c.ndim == 2 else c[None] for c in chords]
        masks = _WORKER.get("masks") or [tuple(_row_mask(r) for r in cyc) for cyc in chords]
        masks_arr = _WORKER.get("masks_arr") or [np.array(m, dtype=np.uint16) for m in masks]
        cum = _WORKER.get("cum") or _guide_cum(spec.guide)
        asc_mask = _WORKER.get("ascending") or _guide_ascending(spec.guide)
    else:
        energy0, floor, where, ctx_id, ctx_path = layer
        env = worker_env()
        ctx = worker_ctx(ctx_id, ctx_path, _build_beam_ctx)
        spec, chords, masks, masks_arr, cum, asc_mask = (
            ctx["spec"], ctx["chords"], ctx["masks"], ctx["masks_arr"], ctx["cum"], ctx["ascending"],
        )
    em = env.em
    slots = None if where is None else StateSlots.attach(where)
    restore = (lambda b: _restore_bytes(em, b)) if slots is None else (lambda state: slots.load(env, state))
    restore(src)
    if last is not None:
        if _step is _ORIG_STEP and hasattr(em, "run_cycle"):
            ma = masks_arr[last]
            em.run_cycle(ma.ctypes.data, len(ma), spec.chunk)
        else:
            cyc, cm = chords[last], masks[last]
            clen = len(cyc)
            for n in range(spec.chunk):
                _step_only(env, cyc[n % clen], cm[n % clen])
    if slots is None:
        blob = node = src if last is None else em.get_state()
    else:
        blob, node = None, dst
        if last is None and src != StateSlots.SEED:
            slots.copy(src, dst)
        else:
            slots.save(env, dst)
    entry_energy = _u16(env.get_ram() if not hasattr(env, "wram") and hasattr(env, "get_ram") else _wram(env), 0x09C2) if spec.no_damage else 0
    seg_asc = True if not spec.segment_climbing else (asc_mask[seg] if seg < len(asc_mask) else False)
    use_batched = (
        _step is _ORIG_STEP
        and hasattr(em, "step_until_u16")
        and not spec.climbing
        and not spec.goal_words
        and spec.goal in ("region", "door")
        and isinstance(spec.goal_x[0], int) and isinstance(spec.goal_x[1], int)
        and isinstance(spec.goal_y[0], int) and isinstance(spec.goal_y[1], int)
    )
    use_raw_step = not use_batched and _step is _ORIG_STEP and hasattr(em, "step_read_u16")
    if use_batched:
        b_flags = STEP_STOP_GS | STEP_STOP_DEAD
        if spec.no_damage:
            b_flags |= STEP_NO_DAMAGE
        b_flags |= STEP_GOAL_REGION if spec.goal == "region" else STEP_GOAL_DOOR
        if spec.goal_grounded:
            b_flags |= STEP_GOAL_GROUNDED
        gx0, gx1 = spec.goal_x
        gy0, gy1 = spec.goal_y
    elif use_raw_step:
        step_read_u16 = em.step_read_u16
        addrs_ptr = _FEAT_ADDRS.ctypes.data
        n_addrs = len(_FEAT_ADDRS)
        buf_ptr = _FEAT_BUF.ctypes.data
        feat_mv = _FEAT_MV if _FEAT_BUF is _FEAT_MV.obj else memoryview(_FEAT_BUF)
    children = []
    for idx, (act, cm, ma) in enumerate(zip(chords, masks, masks_arr)):
        if idx > 0:
            restore(node)
        hit = None
        feat: dict[str, Any] = {}
        mine = footing
        if use_batched:
            status, ran, _hurt = em.step_until_u16(
                ma.ctypes.data, len(ma), spec.chunk, b_flags,
                spec.room, gx0, gx1, gy0, gy1,
                _FEAT_ADDRS.ctypes.data, len(_FEAT_ADDRS), _FEAT_BUF.ctypes.data,
            )
            feat = _features_from_words(_FEAT_BUF)
            if status == 4:
                feat["gs"] = -1
            elif status == 5:
                hit = ran
        elif use_raw_step:
            energy = entry_energy
            clen = len(act)
            rejected = False
            for n in range(spec.chunk):
                step_read_u16(cm[n % clen], addrs_ptr, n_addrs, buf_ptr)
                cur_e = feat_mv[6]
                if spec.no_damage:
                    if cur_e < energy:
                        rejected = True
                        break
                    energy = cur_e
                if spec.climbing:
                    mine, held = _follow_words(spec, mine, feat_mv, ascending=seg_asc)
                    if not held:
                        rejected = True  # fell below the footing: never a node or a hit
                        break
                if _is_goal_words(spec, feat_mv) and _words_hold(env, spec):
                    hit = n + 1
                    break
                if feat_mv[4] != 8 or cur_e <= 0:
                    break
            if rejected:
                feat = {"E": feat_mv[6], "gs": -1}
            elif hit is not None or (feat_mv[4] == 8 and feat_mv[6] > 0 and feat_mv[5] == spec.room):
                feat = _features_from_words(feat_mv)
            else:
                feat = {"E": feat_mv[6], "gs": feat_mv[4], "room": feat_mv[5]}
        else:
            energy = entry_energy
            clen = len(act)
            for n in range(spec.chunk):
                feat = _step_fast(env, act[n % clen], cm[n % clen])
                if spec.no_damage:
                    if feat["E"] < energy:
                        feat["gs"] = -1
                        break
                    energy = int(feat["E"])
                if spec.climbing:
                    mine, held = follow(spec, mine, feat, ascending=seg_asc)
                    if not held:
                        feat["gs"] = -1  # fell below the footing: never a node or a hit
                        break
                if is_goal(spec, feat) and _words_hold(env, spec):
                    hit = n + 1
                    break
                if feat["gs"] != 8 or feat["E"] <= 0:
                    break
        if spec.watch or spec.reward or spec.need:
            ram = _wram(env)
            feat["watch"] = tuple(_u16(ram, addr) // div for addr, div in spec.watch)
            feat["reward"] = sum(p for addr, div, want, p in spec.reward if _u16(ram, addr) // div == want)
            if spec.need and not any(_u16(ram, addr) // div == want for addr, div, want in spec.need):
                feat["gs"] = -1  # lost what the leg depends on: never a node
        children.append((idx, hit, feat, mine))
    if energy0 is None:
        energy0 = int(children[0][2]["E"])
    hits, cands = [], []
    for idx, hit, f, stance in children:
        if int(f["E"]) < floor:
            continue  # over the damage budget
        if hit is not None:
            f["footing"] = stance
            hits.append((idx, hit, int(f["E"]), f))
        elif f["gs"] == 8 and f["E"] > 0 and f["room"] == spec.room:
            cands.append((*_rank(spec, cum, seg, energy0, f, stance, asc_mask=asc_mask), idx))
    return key, blob, energy0, hits, cands


def _rank(
    spec: BeamSpec,
    cum: list[float],
    seg: int,
    energy0: int,
    f: dict[str, Any],
    stance: Footing,
    *,
    asc_mask: tuple[bool, ...] | None = None,
):
    """``(score, key, guide segment, footing)`` of a live child."""
    along, j, dist = _progress(spec, cum, seg, f["x"], f["y"])
    run = spec.guide[j + 1][0] - spec.guide[j][0]
    fall = spec.guide[j + 1][1] - spec.guide[j][1]
    if abs(fall) > abs(run):
        down = f["vdir"] == 2 or (spec.moonfall and f["vdir"] == 0)
        bonus = spec.speed_weight * f["yspd"] * (1 if (fall > 0) == down else 0)
    else:
        bonus = spec.speed_weight * f["spd"] * (1 if abs(run) > 4 else 0)
    score = along - 0.35 * dist + bonus - spec.energy_weight * max(0, energy0 - int(f["E"]))
    if spec.segment_climbing:
        mask = asc_mask if asc_mask is not None else _guide_ascending(spec.guide)
        j_asc = mask[j] if j < len(mask) else False
        if not j_asc:
            x, y = int(f["x"]), int(f["y"])
            stance = Footing(x, y, stance.airborne, y, stance.misses, False, stance.kicking, y)
        score += f.get("reward", 0.0) - (spec.miss_cost * stance.misses if j_asc else 0.0)
    else:
        score += f.get("reward", 0.0) - spec.miss_cost * stance.misses
    key = (int(f["x"] // 3), int(f["y"] // 3), f["pose"], f["vdir"],
           int(f["spd"] * 2), int(f["yspd"] * 2), f["mx"], f["E"], f.get("watch"),
           f.get("reward"))
    if spec.climbing:
        key += (stance.y // 16, stance.wall)
    return score, key, j, stance


# ---------------------------------------------------------------- parent side
def _progress(spec: BeamSpec, cum: list[float], seg: int, x: float, y: float) -> tuple[float, int, float]:
    """Arc length of the nearest guide point within a few segments of ``seg``."""
    best = None
    for j in range(max(0, seg - 1), min(len(spec.guide) - 1, seg + spec.lookahead_segs)):
        (ax, ay), (bx, by) = spec.guide[j], spec.guide[j + 1]
        dx, dy = bx - ax, by - ay
        ln = math.hypot(dx, dy) or 1.0
        t = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / (ln * ln)))
        dist = math.hypot(x - ax - t * dx, y - ay - t * dy)
        along = cum[j] + t * ln
        if dist <= spec.tube and (best is None or along - dist > best[0] - best[2]):
            best = (along, j, dist)
    if best is None:
        ax, ay = spec.guide[seg]
        return cum[seg] - 200.0, seg, math.hypot(x - ax, y - ay)
    return best


def beam_search(
    start: bytes, spec: BeamSpec, *, keep: int = 8, log: Callable[[str], None] | None = None,
    footing: Footing | None = None, rom_path: str | None = None,
    deadline: float | None = None,
) -> list[BeamHit]:
    """Goal hits from ``start``, fewest frames first (then most energy, most speed).

    ``footing`` continues a climb from an earlier leg; each hit reports its own
    in ``features["footing"]``.
    """
    if deadline is not None and time.monotonic() >= deadline:
        if log:
            log("  beam: deadline reached before pool launch")
        return []

    from super_metroid.dev.common import (
        rollout_jobs,
        state_backend,
        supports_skip_dsp,
        supports_state_slots,
    )

    backend = state_backend(start)
    use_rom = rom_path if rom_path is not None else spec.rom_path
    k = spec.chunk
    jobs = rollout_jobs(backend, spec.jobs)
    frontier: list[tuple[Any, int | None, tuple[int, ...], int, Footing]] = []
    seen: dict[tuple, int] = {}
    hits: list[tuple[int, tuple[int, ...], int, dict[str, Any]]] = []
    first_hit: int | None = None
    energy0: int | None = None
    best_score = -1e18
    best_footing_y = NO_FOOTING
    stall_count = 0
    depth = 0
    skip_dsp = supports_skip_dsp(backend)
    asc_mask = _guide_ascending(spec.guide) if spec.segment_climbing else ()
    pool, owned = get_pool(
        (backend, skip_dsp, use_rom),
        jobs,
        _make_search_factory(backend, skip_dsp=skip_dsp, rom_path=use_rom),
    )
    slots = None
    try:
        with SearchContext(spec) as (ctx_id, ctx_path):
            first = pool.apply(_look, (start,))
            floor = int(first["E"]) - spec.max_damage if spec.max_damage else 0
            if supports_state_slots(backend):
                slots, root = make_state_slots(start, max(1, spec.width), pool=pool)
            else:
                root = start
            frontier.append((root, None, (), 0, footing or start_footing(first)))
            while frontier and depth * k < spec.max_frames:
                if deadline is not None and time.monotonic() >= deadline:
                    if log:
                        log(f"  beam: deadline reached at depth {depth} f={depth * k}")
                    break
                layer = (energy0, floor, None if slots is None else slots.path, ctx_id, ctx_path)
                bank = (depth + 1) % 2
                batch = [(i, node[0], node[1], node[4], node[3], layer,
                          None if slots is None else slots.slot(bank, i)) for i, node in enumerate(frontier)]
                cands = []
                chunk_sz = max(1, len(batch) // max(1, jobs * 2))
                for i, blob, energy0, node_hits, node_cands in pool.map(_expand, batch, chunksize=chunk_sz):
                    path = frontier[i][2]
                    state = blob if slots is None else slots.slot(bank, i)
                    for idx, hit, energy, f in node_hits:
                        frames = len(path) * k + hit
                        hits.append((frames, path + (idx,), energy, f))
                        first_hit = frames if first_hit is None else min(first_hit, frames)
                    for score, key, j, stance, idx in node_cands:
                        cands.append((score, key, state, idx, path, j, stance))
                depth += 1
                if first_hit is not None and depth * k >= first_hit + spec.extra_frames:
                    break
                if deadline is not None and time.monotonic() >= deadline:
                    if log:
                        log(f"  beam: deadline reached after depth {depth} f={depth * k} hits={len(hits)}")
                    break
                cands.sort(key=lambda c: -c[0])
                frontier, cells, used = [], {}, set()
                share = int(spec.width * spec.footing_quota)
                if share:
                    if spec.segment_climbing:
                        footed = sorted(
                            (c for c in cands if c[5] < len(asc_mask) and asc_mask[c[5]]),
                            key=lambda c: (c[6].y, c[6].misses, -c[0]),
                        )
                    else:
                        footed = sorted(cands, key=lambda c: (c[6].y, c[6].misses, -c[0]))
                else:
                    footed = []
                for ranked, limit in ((footed, share), (cands, spec.width)):
                    for score, key, state, idx, path, j, stance in ranked:
                        if len(frontier) >= limit:
                            break
                        climbing_here = spec.climbing and (
                            not spec.segment_climbing or (j < len(asc_mask) and asc_mask[j])
                        )
                        waiting = climbing_here and not stance.airborne
                        if key in used or (
                            depth * k > 45 and not waiting and seen.get(key, 1 << 30) < depth - 2
                        ):
                            continue
                        cell = (key[0] // 8, key[1] // 8, ranked is footed)
                        if cells.get(cell, 0) >= spec.per_cell:
                            continue
                        used.add(key)
                        seen.setdefault(key, depth)
                        cells[cell] = cells.get(cell, 0) + 1
                        frontier.append((state, idx, path + (idx,), j, stance))
                if log and depth % 20 == 0 and cands:
                    top = cands[0]
                    log(f"  beam depth {depth} f={depth * k} width={len(frontier)} best={top[0]:.1f} "
                        f"xy=({top[1][0] * 3},{top[1][1] * 3}) pose={top[1][2]} seg={top[5]}")
                if spec.stall_depths > 0 and not hits and cands:
                    score_improved = cands[0][0] > best_score + 16.0
                    if spec.climbing:
                        if footed:
                            cur_footing_y = footed[0][6].y
                        elif not share:
                            if spec.segment_climbing:
                                cur_footing_y = min(
                                    (c[6].y for c in cands if c[5] < len(asc_mask) and asc_mask[c[5]]),
                                    default=NO_FOOTING,
                                )
                            else:
                                cur_footing_y = min(c[6].y for c in cands)
                        else:
                            cur_footing_y = NO_FOOTING
                        footing_improved = cur_footing_y <= best_footing_y - 16
                    else:
                        cur_footing_y = NO_FOOTING
                        footing_improved = False
                    if score_improved or footing_improved:
                        best_score = max(best_score, cands[0][0])
                        if cur_footing_y < best_footing_y:
                            best_footing_y = cur_footing_y
                        stall_count = 0
                    else:
                        stall_count += 1
                        if stall_count >= spec.stall_depths:
                            if log:
                                log(f"  beam: stalled after {stall_count} depths at depth {depth} (best={best_score:.1f})")
                            break
    finally:
        if owned:
            if hasattr(pool, "close"):
                pool.close()
                pool.join()
        if slots is not None:
            slots.close()
    hits.sort(key=lambda h: (h[0], -h[2], -h[3]["spd"]))
    table = [chord_cycle(c) for c in spec.chords]
    out = []
    for frames, path, energy, f in hits[:keep]:
        actions = np.concatenate([np.resize(table[i], (k, 12)) for i in path])[:frames]
        out.append(BeamHit(frames, actions, energy, f))
    if log:
        log(f"  beam: {len(hits)} goal hits, first at {out[0].frames if out else None}f, depth {depth}")
    return out


def smooth_actions(
    env: Any, start: bytes, spec: BeamSpec, actions: np.ndarray, *, max_run: int = 12,
    footing: Footing | None = None,
) -> np.ndarray:
    """Fold short input taps into their neighbours without losing a frame.

    A search keeps whichever of two equal paths it met first, so its winner
    twitches: a tap of Down while waiting on a bomb, a one-chunk reversal in
    mid-air. Each short run of one chord is offered its neighbours' chords and
    idle on the ROM; a change stays only when the goal still arrives no later
    with no less energy and, on a climb, no new miss. Leaves the emulator back at
    ``start``.
    """
    em = env.em
    cum = _guide_cum(spec.guide) if spec.segment_climbing else []
    asc_mask = _guide_ascending(spec.guide) if spec.segment_climbing else ()

    def _step_footing(stance: Footing, seg: int, feat: dict[str, Any]) -> tuple[Footing, int, bool]:
        if not spec.segment_climbing:
            nxt, held = follow(spec, stance, feat)
            return nxt, seg, held
        _, new_seg, _ = _progress(spec, cum, seg, feat["x"], feat["y"])
        seg_asc = asc_mask[new_seg] if new_seg < len(asc_mask) else False
        nxt, held = follow(spec, stance, feat, ascending=seg_asc)
        return nxt, new_seg, held

    def finish(blob: bytes, stance: Footing, seg: int, tail: np.ndarray) -> tuple[int, int, int] | None:
        em.set_state(blob)
        energy = _u16(env.get_ram(), 0x09C2) if spec.no_damage else 0
        for n, action in enumerate(tail, start=1):
            feat = _step(env, action)
            if spec.no_damage:
                if feat["E"] < energy:
                    return None
                energy = int(feat["E"])
            if spec.climbing:
                stance, seg, held = _step_footing(stance, seg, feat)
                if not held:
                    return None
            if is_goal(spec, feat) and _words_hold(env, spec):
                return n, int(feat["E"]), stance.misses
            if feat["gs"] != 8 or feat["E"] <= 0:
                return None
        return None

    em.set_state(start)
    stance = footing or start_footing(_features(env))
    seg = 0
    seq = np.asarray(actions, dtype=np.int8).copy()
    base = finish(start, stance, seg, seq)
    if base is None:
        em.set_state(start)
        return seq
    seq, energy, misses = seq[: base[0]], base[1], base[2]
    blob, i = start, 0
    while i < len(seq):
        j = i + 1
        while j < len(seq) and np.array_equal(seq[j], seq[i]):
            j += 1
        if j - i <= max_run:
            offers = [seq[i - 1]] if i else []
            offers += [seq[j]] if j < len(seq) else []
            offers.append(np.zeros(12, dtype=np.int8))
            for offer in offers:
                if np.array_equal(offer, seq[i]):
                    continue
                trial = seq.copy()
                trial[i:j] = offer
                got = finish(blob, stance, seg, trial[i:])
                if got is not None and got[1] >= energy and got[2] <= misses:
                    seq = trial[: i + got[0]]
                    break
        em.set_state(blob)
        j = min(j, len(seq))
        for action in seq[i:j]:
            feat = _step(env, action)
            if spec.climbing:
                stance, seg, _held = _step_footing(stance, seg, feat)
        blob, i = em.get_state(), j
    em.set_state(start)
    return seq


def _play_leg(session: ControllerSession, spec: BeamSpec, label: str, footing: Footing | None) -> Footing:
    """Search from the live snapshot, play the fastest hit, return the footing it ends on."""
    env = getattr(session, "env", None)
    if env is None:
        raise RuntimeError(f"{label}: beam search needs a session with an emulator (.env)")
    start = env.em.get_state()
    footing = footing or start_footing(_features(env))
    use_rom = spec.rom_path or _env_rom_path(env)
    hits = beam_search(
        start, spec, keep=1, footing=footing, rom_path=use_rom,
        log=lambda line: print(f"[{label}]{line}", flush=True),
    )
    if not hits:
        raise TimeoutError(f"{label}: beam found no goal within {spec.max_frames}f from {session.state}")
    return _play_hit(session, spec, start, hits[0].actions, footing, label)


def _play_hit(
    session: ControllerSession, spec: BeamSpec, start: bytes, actions: Sequence[np.ndarray],
    footing: Footing, label: str,
) -> Footing:
    """Play a hit found from ``start`` (the live snapshot) and check it reached the goal."""
    env = session.env
    if spec.smooth:
        actions = smooth_actions(env, start, spec, actions, footing=footing)
    cum = _guide_cum(spec.guide) if spec.segment_climbing else []
    asc_mask = _guide_ascending(spec.guide) if spec.segment_climbing else ()
    seg = 0
    for action in actions:
        session.step(action, label)
        feat = _features(env)
        if spec.segment_climbing:
            _, seg, _ = _progress(spec, cum, seg, feat["x"], feat["y"])
            seg_asc = asc_mask[seg] if seg < len(asc_mask) else False
            footing, _held = follow(spec, footing, feat, ascending=seg_asc)
        else:
            footing, _held = follow(spec, footing, feat)
    st = session.state
    if spec.goal in ("power_bombs", "beam", "missiles", "supers", "energy", "reserve", "pickup"):
        reached = is_goal(spec, _features(env)) and _words_hold(env, spec)
    else:
        in_box = spec.goal_x[0] <= st.samus_x <= spec.goal_x[1] and spec.goal_y[0] <= st.samus_y <= spec.goal_y[1]
        reached = in_box or (spec.goal == "door" and st.room_id != spec.room) or (
            spec.goal == "item" and st.collected_items & spec.goal_items == spec.goal_items
        )
    if not reached:
        raise RuntimeError(f"{label}: live replay left the beam plan: {st}")
    if spec.climbing:
        print(f"[{label}] {len(actions)}f, wasted jumps so far {footing.misses}", flush=True)
    return footing


def play_beam(session: ControllerSession, spec: BeamSpec, *, label: str) -> SuperMetroidState:
    """Search from the session's live snapshot and play the fastest hit through it."""
    _play_leg(session, spec, label, None)
    return session.state


def play_beam_best(session: ControllerSession, specs: Sequence[BeamSpec], *, label: str) -> SuperMetroidState:
    """Search every spec from the same live snapshot and play the fewest-frame hit.

    One beam can be fragile to small entry changes (R136 Business Center: 255-400f to
    the same pad from entries a few frames apart). A few widths or guides, best hit
    kept, evens that out for the cost of the extra searches.
    """
    env = getattr(session, "env", None)
    if env is None:
        raise RuntimeError(f"{label}: beam search needs a session with an emulator (.env)")
    start = env.em.get_state()
    footing = start_footing(_features(env))
    env_rom = _env_rom_path(env)
    best: tuple[int, BeamSpec, BeamHit] | None = None
    for number, spec in enumerate(specs, start=1):
        log = lambda line, n=number: print(f"[{label}#{n}]{line}", flush=True)
        hits = beam_search(start, spec, keep=1, footing=footing, rom_path=spec.rom_path or env_rom, log=log)
        if hits and (best is None or hits[0].frames < best[2].frames):
            best = (number, spec, hits[0])
    if best is None:
        raise TimeoutError(f"{label}: no spec reached the goal from {session.state}")
    number, spec, hit = best
    print(f"[{label}] best of {len(specs)}: spec #{number}, {hit.frames}f", flush=True)
    _play_hit(session, spec, start, hit.actions, footing, label)
    return session.state


def play_climb(session: ControllerSession, legs: Sequence[BeamSpec], *, label: str) -> SuperMetroidState:
    """Chain beam legs, carrying the footing so a fall cannot hide between two legs."""
    footing = None
    for number, spec in enumerate(legs, start=1):
        footing = _play_leg(session, spec, f"{label}_{number}", footing)
    return session.state


def play_door_leg(
    session: ControllerSession, specs: Sequence[BeamSpec], dest: int, *, label: str,
    keep: int = 6, settle_frames: int = 320, ready: Callable[[ControllerSession], bool] | None = None,
    exit_bonus: Callable[[SuperMetroidState], float] | None = None,
) -> SuperMetroidState:
    """Door legs ranked by settled frame (minus optional ``exit_bonus(state)``) in ``dest``."""
    from super_metroid.routes.controller_common import wait_ordinary_room

    env = getattr(session, "env", None)
    if env is None:
        raise RuntimeError(f"{label}: beam search needs a session with an emulator (.env)")
    start = env.em.get_state()
    footing = start_footing(_features(env))
    env_rom = _env_rom_path(env)
    best: tuple[float, int, int, int, np.ndarray] | None = None
    tried = 0
    for number, spec in enumerate(specs, start=1):
        hits = beam_search(start, spec, keep=keep, footing=footing, rom_path=spec.rom_path or env_rom,
                           log=lambda line, n=number: print(f"[{label}_{n}]{line}", flush=True))
        for hit in hits:
            actions = smooth_actions(env, start, spec, hit.actions, footing=footing) if spec.smooth else hit.actions
            env.em.set_state(start)
            env.data.update_ram()
            trial = RolloutSession(env)
            for action in actions:
                trial.step(action, label)
            try:
                wait_ordinary_room(trial, dest, settle_frames=settle_frames, label=label)
            except (RuntimeError, TimeoutError):
                continue
            settled = trial.frame
            if ready is not None and not ready(trial):
                continue
            tried += 1
            rank = float(settled) - (float(exit_bonus(trial.state)) if exit_bonus is not None else 0.0)
            if best is None or rank < best[0]:
                best = (rank, settled, len(actions), number, actions)
    env.em.set_state(start)
    env.data.update_ram()
    if best is None:
        raise TimeoutError(f"{label}: no hit settled in 0x{dest:04X} from {session.state}")
    _rank_val, total, door, number, actions = best
    for action in actions:
        session.step(action, label)
    state = wait_ordinary_room(session, dest, settle_frames=settle_frames, label=label)
    print(f"[{label}] guide {number}: door at {door}f, settled at {total}f (best of {tried} hits by arrival)", flush=True)
    return state


# ---------------------------------------------------------------- drop sweep
# Pickups are enemy projectile $F337; the instruction pointer at $1B47 walks the
# kind's animation, so a kind is an address range: (lo, hi, resource index).
_DROP_KINDS = ((0xED8D, 0xEDB9, 0), (0xEDB9, 0xEDC7, 1), (0xEDDD, 0xEDEB, 2), (0xEDEB, 0xEDFF, 3))
_DROP_UNIT = (5.0, 2.0, 1.0, 1.0)  # energy, missiles, supers, power bombs per small pickup
_SWEEP_CHORDS = ("-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "L+B+A", "R+B+A")
_W_UNIT, _W_COVER = 40.0, 1.5  # beam score per pickup unit and per pixel still to cover


def live_drops(ram: Any, *, include_enemy_drops: bool = False) -> list[tuple[int, int, int]]:
    """Uncollected pickups as ``(resource index, x, y)``."""
    out = []
    projectile_ids = (0xF337, 0xF345) if include_enemy_drops else (0xF337,)
    for slot in range(18):
        if _u16(ram, 0x1997 + 2 * slot) not in projectile_ids:
            continue
        ilist = _u16(ram, 0x1B47 + 2 * slot)
        for lo, hi, resource in _DROP_KINDS:
            if lo <= ilist < hi:
                out.append((resource, _u16(ram, 0x1A4B + 2 * slot), _u16(ram, 0x1A93 + 2 * slot)))
    return out


def _sweep_features(ram: Any, *, include_enemy_drops: bool = False) -> dict[str, Any]:
    return {
        "x": _u16(ram, 0x0AF6), "y": _u16(ram, 0x0AFA), "pose": _u16(ram, 0x0A1C),
        "vdir": _u16(ram, 0x0B36) & 0xFF, "gs": _u16(ram, 0x0998),
        "have": tuple(_u16(ram, a) for a in (0x09C2, 0x09C6, 0x09CA, 0x09CE)),
        "max": tuple(_u16(ram, a) for a in (0x09C4, 0x09C8, 0x09CC, 0x09D0)),
        "drops": live_drops(ram, include_enemy_drops=include_enemy_drops),
    }


def has_pending_enemy_drop(ram: Any) -> bool:
    """Return True if a regular enemy drop projectile ($F345/$F337) is active or still spawning."""
    for slot in range(18):
        if _u16(ram, 0x1997 + 2 * slot) in (0xF337, 0xF345):
            return True
    return False


_SWEEP_ROWS = tuple(chord(c) for c in _SWEEP_CHORDS)
_SWEEP_MASKS = tuple(_row_mask(r) for r in _SWEEP_ROWS)
_SWEEP_MASKS_ARR = tuple(np.array([m], dtype=np.uint16) for m in _SWEEP_MASKS)


def _sweep_expand(job: tuple) -> tuple[int, bytes | None, list[tuple[int, int, dict[str, Any]]]]:
    """Like :func:`_expand`, reporting energy lost inside each chunk as well."""
    include_enemy_drops = bool(job[6]) if len(job) > 6 else False
    key, src, last, chunk, where, dst = job[:6]
    env = worker_env()
    em = env.em
    slots = None if where is None else StateSlots.attach(where)
    restore = (lambda b: _restore_bytes(em, b)) if slots is None else (lambda state: slots.load(env, state))
    restore(src)
    if last is not None:
        if _step is _ORIG_STEP and hasattr(em, "run_cycle"):
            ma = _SWEEP_MASKS_ARR[last]
            em.run_cycle(ma.ctypes.data, 1, chunk)
        else:
            act, mask = _SWEEP_ROWS[last], _SWEEP_MASKS[last]
            for _ in range(chunk):
                _step_only(env, act, mask)
    if slots is None:
        blob = node = src if last is None else em.get_state()
    else:
        blob, node = None, dst
        if last is None and src != StateSlots.SEED:
            slots.copy(src, dst)
        else:
            slots.save(env, dst)
    use_batched = _step is _ORIG_STEP and hasattr(em, "step_until_u16")
    children = []
    for idx, (act, mask, ma) in enumerate(zip(_SWEEP_ROWS, _SWEEP_MASKS, _SWEEP_MASKS_ARR)):
        if idx > 0:
            restore(node)
        if use_batched:
            _status, _ran, hurt = em.step_until_u16(ma.ctypes.data, 1, chunk, STEP_TRACK_HURT)
        else:
            ram = _wram(env)
            energy, hurt = _u16(ram, 0x09C2), 0
            for _ in range(chunk):
                _step_only(env, act, mask)
                now = _u16(_wram(env), 0x09C2)
                hurt, energy = hurt + max(0, energy - now), now
        children.append((idx, hurt, _sweep_features(_wram(env), include_enemy_drops=include_enemy_drops)))
    return key, blob, children


def sweep_drops(
    session: ControllerSession, *, label: str, exit_x: int, width: int = 96, chunk: int = 6,
    spawn_wait: int = 260, max_frames: int = 700, jobs: int = 0, rom_path: str | None = None,
    include_enemy_drops: bool = False,
    deadline: float | None = None,
) -> int:
    """Collect every useful pickup in the room (boss or enemy death drops); frames played."""
    from super_metroid.dev.common import rollout_jobs, state_backend

    env = getattr(session, "env", None)
    if env is None:
        raise RuntimeError(f"{label}: drop sweep needs a session with an emulator (.env)")
    if deadline is not None and time.monotonic() >= deadline:
        raise TimeoutError(f"{label}: drop sweep deadline reached before start")
    use_rom = rom_path if rom_path is not None else _env_rom_path(env)
    start = env.em.get_state()
    env.data.update_ram()
    first_feature = _sweep_features(_wram(env), include_enemy_drops=include_enemy_drops)
    idle = chord("-")
    spawn, scout = 0, []
    if first_feature["drops"]:
        spawn, scout = 1, list(first_feature["drops"])
    else:
        for frame in range(1, spawn_wait + 1):
            _step(env, idle)
            scout = live_drops(_wram(env), include_enemy_drops=include_enemy_drops)
            if scout:
                spawn = frame
                break
        _restore_bytes(env.em, start)
    if not spawn:
        return 0
    if deadline is not None and time.monotonic() >= deadline:
        raise TimeoutError(f"{label}: drop sweep deadline reached before pool launch")
    best: tuple | None = None
    first_done = 0
    from super_metroid.dev.common import (
        rollout_jobs,
        state_backend,
        supports_skip_dsp,
        supports_state_slots,
    )

    backend = state_backend(start)
    n_jobs = rollout_jobs(backend, jobs)
    skip_dsp = supports_skip_dsp(backend)
    pool, owned = get_pool(
        (backend, skip_dsp, use_rom),
        n_jobs,
        _make_search_factory(backend, skip_dsp=skip_dsp, rom_path=use_rom),
    )
    slots = None
    try:
        if supports_state_slots(backend):
            slots, root = make_state_slots(start, max(1, width), pool=pool)
        else:
            root = start
        frontier: list[tuple] = [(root, None, (), 0.0, 0, first_feature["have"])]
        for depth in range(1, max_frames // chunk + 1):
            if deadline is not None and time.monotonic() >= deadline:
                break
            bank = depth % 2
            where = None if slots is None else slots.path
            batch = [(i, n[0], n[1], chunk, where, None if slots is None else slots.slot(bank, i), include_enemy_drops)
                     for i, n in enumerate(frontier)]
            chunk_sz = max(1, len(batch) // max(1, n_jobs * 2))
            results = pool.map(_sweep_expand, batch, chunksize=chunk_sz)
            frames = depth * chunk
            cands = []
            for i, blob, children in results:
                path, gained, lost, have = frontier[i][2:]
                state = blob if slots is None else slots.slot(bank, i)
                for idx, hurt, f in children:
                    if f["gs"] != 8 or f["have"][0] <= 0:
                        continue
                    got = (f["have"][0] + hurt - have[0], *(f["have"][k] - have[k] for k in (1, 2, 3)))
                    units = gained + sum(max(0, g) / u for g, u in zip(got, _DROP_UNIT))
                    total_lost, newpath = lost + hurt, path + (idx,)
                    shown = f["drops"] if frames >= spawn else scout
                    useful = [(x, y) for r, x, y in shown if f["have"][r] < f["max"][r]]
                    if frames >= spawn + 2 and not useful:
                        rank = (total_lost / 5 - units, frames + abs(exit_x - f["x"]) / 3)
                        if best is None or rank < best[0]:
                            best = (rank, newpath)
                        first_done = first_done or depth
                        continue
                    near = min((math.hypot(x - f["x"], y - f["y"]) for x, y in useful), default=0.0)
                    far = min([f["x"], *(x for x, _y in useful)])
                    cover = (f["x"] - far) + abs(exit_x - far)
                    score = _W_UNIT * units - _W_COVER * cover - near - 12 * total_lost
                    key = (f["x"] // 8, f["y"] // 8, f["pose"], f["vdir"], f["have"])
                    cands.append((score, key, (state, idx, newpath, units, total_lost, f["have"])))
            if first_done and depth >= first_done + 6:
                break
            if deadline is not None and time.monotonic() >= deadline:
                break
            cands.sort(key=lambda c: -c[0])
            frontier, seen, cells = [], set(), {}
            for _score, key, node in cands:
                cell = (key[0] // 4, key[1] // 4)
                if key in seen or cells.get(cell, 0) >= max(1, width // 6):
                    continue
                seen.add(key)
                cells[cell] = cells.get(cell, 0) + 1
                frontier.append(node)
                if len(frontier) >= width:
                    break
            if not frontier:
                break
    finally:
        if owned:
            if hasattr(pool, "close"):
                pool.close()
                pool.join()
        if slots is not None:
            slots.close()
    env.em.set_state(start)
    if best is None:
        raise TimeoutError(f"{label}: drop sweep found no finish within {max_frames}f from {session.state}")
    actions = [_SWEEP_ROWS[i] for i in best[1] for _ in range(chunk)]
    for action in actions:
        session.step(action, f"{label}_drops")
    return len(actions)


# ---------------------------------------------------------------- room clear
# Holds, plus (held, pressed on the second frame) edge presses: weapon select,
# item cancel, morph and shots that a held X would only keep charging.
_CLEAR_HOLDS = (
    "-", "X", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "L+X", "R+X", "A+X", "L+A+X",
    "R+A+X", "U+X", "U+A+X", "r+X", "r+A+X", "r+L+X", "r+R+X",
)
_CLEAR_TAPS = (("-", "X"), ("A", "X"), ("r", "X"), ("-", "SE"), ("-", "Y"))
_AMMO_COST = (25.0, 90.0, 120.0)  # beam score per Missile, Super, Power Bomb
_AIM_BAND = 40  # pixels off a firing line that still earn some aim score


def _aim_error(dx: int, dy: int) -> int:
    """Pixels between a target and the nearest straight, diagonal or vertical shot line."""
    error = min(abs(dy), abs(abs(dx) - abs(dy)))
    return min(error, abs(dx)) if dy < 0 else error


@dataclass(frozen=True)
class ClearSpec:
    """Kill the enemies a gray door counts, then leave through it."""

    room: int
    targets: tuple[int, ...]  # enemy ids whose deaths count
    exit_x: int  # a door transition starting within ``exit_reach`` of this x is the goal
    exit_reach: int = 64
    # Once the kills are met, tell paths apart by shots in flight, for a gray door
    # whose cap must still be shot: otherwise a path that fired merges with one that did not.
    key_shots: bool = False
    reach: int = 96  # horizontal distance a shot is worth taking from
    chunk: int = 10
    width: int = 112
    max_frames: int = 2400
    walk: float = 1.2  # score per pixel of the remaining there-and-back
    # Missiles, Supers and Power Bombs to leave with, for the rooms downstream.
    # Never more than Samus walked in with.
    reserve: tuple[int, int, int] = (0, 0, 0)
    # Ammo no path may dip below on the way. For a weapon whose pickups are rare, a
    # reserve alone lets paths spend it, win seats for the kill and never leave.
    keep: tuple[int, int, int] = (0, 0, 0)
    # Energy no path may dip below, for a room whose successors need it (spikes).
    min_energy: int = 0
    exit_min_energy: int = 0
    aim: float = 1.5  # score per pixel inside the aim band of the best-lined-up target
    settle: int = 3  # layers kept open after a new kill before slower paths are dropped
    jobs: int = 0
    holds: tuple[str, ...] = ()  # extra held chords, such as aim-down shots
    # Pixels still to travel from a node's features, for a room where distance in
    # x says nothing (maridia.plasma_return.Tour). Replaces both walk terms.
    owed: Callable[[dict[str, Any]], float] | None = None
    # More holds whose buttons ``pilot(ram, held)`` sets live each frame, for a
    # cadence fixed macros cannot hit, such as Space Jump.
    flights: tuple[str, ...] = ()
    pilot: Callable[[Any, np.ndarray], np.ndarray] | None = None
    rom_path: str | None = None


def _clear_macros(length: int, holds: tuple[str, ...] = ()) -> list[np.ndarray]:
    macros = [np.repeat(chord(held)[None], length, axis=0) for held in (*_CLEAR_HOLDS, *holds)]
    for held, pressed in _CLEAR_TAPS:
        body = np.repeat(chord(held)[None], length, axis=0)
        body[1] = chord(pressed if held == "-" else f"{held}+{pressed}")
        macros.append(body)
    return macros


def _clear_features(ram: Any, spec: ClearSpec) -> dict[str, Any]:
    foes = []
    for slot in range(32):
        base = 0x0F78 + 0x40 * slot
        if _u16(ram, base) in spec.targets:
            foes.append((slot, _u16(ram, base + 0x14), _u16(ram, base + 2), _u16(ram, base + 6)))
    return {
        "x": _u16(ram, 0x0AF6), "y": _u16(ram, 0x0AFA), "pose": _u16(ram, 0x0A1C),
        "gs": _u16(ram, 0x0998), "room": _u16(ram, 0x079B),
        "have": tuple(_u16(ram, a) for a in (0x09C2, 0x09C6, 0x09CA, 0x09CE)),
        "selected": _u16(ram, 0x09D2), "charge": _u16(ram, 0x0CD0),
        "killed": _u16(ram, 0x0E50), "need": _u16(ram, 0x0E52), "foes": tuple(foes),
        "shots": _u16(ram, 0x0CCE), "vdir": _u16(ram, 0x0B36) & 0xFF,
    }


def _build_clear_ctx(spec: ClearSpec) -> dict[str, Any]:
    macros = _clear_table(spec)
    masks = [None if flown else tuple(_row_mask(r) for r in rows) for rows, flown in macros]
    masks_arr = [None if m is None else np.array(m, dtype=np.uint16) for m in masks]
    return {"spec": spec, "macros": macros, "masks": masks, "masks_arr": masks_arr}


def _clear_table(spec: ClearSpec) -> list[tuple[np.ndarray, bool]]:
    """Every macro with whether the pilot flies it."""
    flown = [(np.repeat(chord(held)[None], spec.chunk, axis=0), True) for held in spec.flights]
    return [(macro, False) for macro in _clear_macros(spec.chunk, spec.holds)] + flown


def _clear_buttons(env: Any, spec: ClearSpec, macro: tuple[np.ndarray, bool]):
    """One macro's buttons; a flown frame is decided from the RAM it starts on."""
    rows, flown = macro
    for row in rows:
        yield spec.pilot(_wram(env), row) if flown else row


def _clear_expand(job: tuple) -> tuple[int, bytes | None, list]:
    key, src, last, ctx_id, ctx_path, where, dst = job
    env = worker_env()
    ctx = worker_ctx(ctx_id, ctx_path, _build_clear_ctx)
    spec, macros, masks, masks_arr = ctx["spec"], ctx["macros"], ctx["masks"], ctx["masks_arr"]
    em = env.em
    slots = None if where is None else StateSlots.attach(where)
    restore = (lambda b: _restore_bytes(em, b)) if slots is None else (lambda state: slots.load(env, state))
    restore(src)
    if last is not None:
        lm = masks[last]
        if lm is not None:
            if _step is _ORIG_STEP and hasattr(em, "run_cycle"):
                lma = masks_arr[last]
                em.run_cycle(lma.ctypes.data, len(lma), len(lma))
            else:
                for row, mask in zip(macros[last][0], lm):
                    _step_only(env, row, mask)
        else:
            for action in _clear_buttons(env, spec, macros[last]):
                _step_only(env, action, _row_mask(action))
    if slots is None:
        blob = node = src if last is None else em.get_state()
    else:
        blob, node = None, dst
        if last is None and src != StateSlots.SEED:
            slots.copy(src, dst)
        else:
            slots.save(env, dst)
    use_batched = _step is _ORIG_STEP and hasattr(em, "step_until_u16")
    children = []
    for idx, (macro, mm, ma) in enumerate(zip(macros, masks, masks_arr)):
        if idx > 0:
            restore(node)
        hit = None
        if mm is not None:
            if use_batched:
                status, ran, _hurt = em.step_until_u16(ma.ctypes.data, len(ma), len(ma), STEP_STOP_GS | STEP_STOP_DEAD)
                if status == 1:
                    hit = ran
                elif status != 0:
                    hit = -1
            else:
                for n, (row, mask) in enumerate(zip(macro[0], mm), start=1):
                    _step_only(env, row, mask)
                    ram = _wram(env)
                    gs, energy = _u16(ram, 0x0998), _u16(ram, 0x09C2)
                    if gs != 8 or energy <= 0:
                        hit = n if gs in (9, 11) else -1
                        break
        else:
            for n, action in enumerate(_clear_buttons(env, spec, macro), start=1):
                _step_only(env, action, _row_mask(action))
                ram = _wram(env)
                gs, energy = _u16(ram, 0x0998), _u16(ram, 0x09C2)
                if gs != 8 or energy <= 0:
                    hit = n if gs in (9, 11) else -1
                    break
        full = _clear_features(_wram(env), spec)
        if hit is not None and hit > 0:
            near = abs(full["x"] - spec.exit_x) <= spec.exit_reach and full["room"] == spec.room
            stocked = all(have >= keep for have, keep in zip(full["have"][1:], spec.reserve)) and full["have"][0] >= spec.exit_min_energy
            hit = hit if near and stocked and full["killed"] >= full["need"] else -1
        children.append((idx, hit, full))
    return key, blob, children


def _clear_score(spec: ClearSpec, f: dict[str, Any], start: dict[str, Any]) -> float:
    """Damage dealt, stock kept, and the walk still owed to reach what is left."""
    alive = {slot: (hp, x) for slot, hp, x, _y in f["foes"] if hp > 0}
    dealt = sum(hp - alive.get(slot, (0, 0))[0] for slot, hp, _x, _y in start["foes"])
    value = float(dealt) + 250.0 * f["killed"]
    value += 3.0 * (f["have"][0] - start["have"][0])
    value += sum(c * (f["have"][k] - start["have"][k]) for k, c in enumerate(_AMMO_COST, start=1))
    x, door = f["x"], spec.exit_x
    # Dipping into the reserve must cost more than the kill it buys: the door
    # does not count until the reserve is back.
    value -= sum(c * 10.0 * max(0, keep - have)
                 for c, keep, have in zip(_AMMO_COST, spec.reserve, f["have"][1:]))
    if spec.exit_min_energy:
        value -= 15.0 * max(0, spec.exit_min_energy - f["have"][0])
    stocked_now = (
        all(have >= keep for have, keep in zip(f["have"][1:], spec.reserve))
        and f["have"][0] >= spec.exit_min_energy
    )
    if f["killed"] >= f["need"] and stocked_now:
        return value + 4000.0 - 4.0 * (abs(x - door) if spec.owed is None else spec.owed(f))
    if f["selected"] == 0:
        value += 1.2 * min(f["charge"], 60)
    xs = [ex for _hp, ex in alive.values()]
    if spec.owed is not None:
        value -= spec.walk * spec.owed(f)
    elif xs:
        # Out to the farthest target away from the door, then back to the door.
        far = max(xs, key=lambda ex: abs(ex - door))
        turn = far + (spec.reach if door > far else -spec.reach)
        turn = max(x, turn) if far > door else min(x, turn)
        value -= spec.walk * (abs(turn - x) + abs(turn - door))
        value -= 0.3 * max(0, min(abs(ex - x) for ex in xs) - spec.reach)
    if xs:
        gun = f["y"] - 5
        lined = [_AIM_BAND - _aim_error(ex - x, ey - gun)
                 for _slot, hp, ex, ey in f["foes"] if hp > 0 and abs(ex - x) <= 200]
        value += spec.aim * max([0, *lined])
    return value


def clear_room(
    session: ControllerSession, spec: ClearSpec, *, label: str, rom_path: str | None = None,
    deadline: float | None = None,
) -> SuperMetroidState:
    """Search kill order, weapons and the exit from the live snapshot, then play it."""
    from super_metroid.dev.common import rollout_jobs, state_backend

    env = getattr(session, "env", None)
    if env is None:
        raise RuntimeError(f"{label}: room clear needs a session with an emulator (.env)")
    if deadline is not None and time.monotonic() >= deadline:
        raise TimeoutError(f"{label}: room clear deadline reached before pool launch")
    use_rom = rom_path if rom_path is not None else (spec.rom_path or _env_rom_path(env))
    start = env.em.get_state()
    env.data.update_ram()
    first = _clear_features(_wram(env), spec)
    spec = replace(
        spec, reserve=tuple(map(min, spec.reserve, first["have"][1:])),
        keep=tuple(map(min, spec.keep, first["have"][1:])),
    )
    macros = _clear_table(spec)
    best: tuple | None = None
    clock = time.monotonic()
    floor, newest, since = first["killed"], first["killed"], 0
    from super_metroid.dev.common import (
        rollout_jobs,
        state_backend,
        supports_skip_dsp,
        supports_state_slots,
    )

    backend = state_backend(start)
    n_jobs = rollout_jobs(backend, spec.jobs)
    skip_dsp = supports_skip_dsp(backend)
    pool, owned = get_pool(
        (backend, skip_dsp, use_rom),
        n_jobs,
        _make_search_factory(backend, skip_dsp=skip_dsp, rom_path=use_rom),
    )
    slots = None
    try:
        if supports_state_slots(backend):
            slots, root = make_state_slots(start, max(1, spec.width), pool=pool)
        else:
            root = start
        frontier: list[tuple[Any, int | None, tuple[int, ...]]] = [(root, None, ())]
        with SearchContext(spec) as (ctx_id, ctx_path):
            for depth in range(spec.max_frames // spec.chunk):
                if deadline is not None and time.monotonic() >= deadline:
                    break
                bank = (depth + 1) % 2
                where = None if slots is None else slots.path
                batch = [(i, n[0], n[1], ctx_id, ctx_path, where, None if slots is None else slots.slot(bank, i))
                         for i, n in enumerate(frontier)]
                chunk_sz = max(1, len(batch) // max(1, n_jobs * 2))
                results = pool.map(_clear_expand, batch, chunksize=chunk_sz)
                cands = []
                for i, blob, children in results:
                    path = frontier[i][2]
                    state = blob if slots is None else slots.slot(bank, i)
                    for idx, hit, f in children:
                        if any(have < keep for have, keep in zip(f["have"][1:], spec.keep)):
                            continue
                        if f["have"][0] < spec.min_energy:
                            continue
                        if hit is not None:
                            if hit > 0:
                                frames = depth * spec.chunk + hit
                                rank = (frames, -_clear_score(spec, f, first))
                                if best is None or rank < best[0]:
                                    best = (rank, path + (idx,), f)
                            continue
                        if f["room"] != spec.room:
                            continue
                        stocked_now = (
                            all(have >= keep for have, keep in zip(f["have"][1:], spec.reserve))
                            and f["have"][0] >= spec.exit_min_energy
                        )
                        eff_kills = f["killed"] if (f["killed"] < f["need"] or stocked_now) else max(0, f["need"] - 1)
                        hps = tuple(hp // 60 for _slot, hp, _x, _y in f["foes"])
                        key = (f["x"] // 12, f["y"] // 16, f["pose"], f["selected"], f["charge"] // 20,
                               f["killed"], hps)
                        if spec.owed is not None:
                            key = (*key, f["vdir"], f["shots"] if f["killed"] >= f["need"] else 0)
                        elif spec.key_shots and f["killed"] >= f["need"]:
                            key = (*key, f["shots"])
                        if spec.exit_min_energy:
                            key = (*key, int(f["have"][0] >= spec.exit_min_energy))
                        cands.append((_clear_score(spec, f, first), key, eff_kills, (state, idx, path + (idx,)), f))
                if best is not None:
                    break
                if deadline is not None and time.monotonic() >= deadline:
                    break
                top_kills = max((c[2] for c in cands), default=newest)
                if top_kills > newest:
                    newest, since = top_kills, depth
                if newest > floor and depth - since >= spec.settle:
                    floor = newest
                cands = [c for c in cands if c[2] >= floor] or cands
                cands.sort(key=lambda c: (c[2] < newest, -c[0]))
                frontier, seen, share = [], set(), {}
                for score, key, killed, node, f in cands:
                    if spec.owed is None:
                        damage = (killed, key[6], key[-1]) if spec.exit_min_energy else (killed, key[-1])
                        cap = spec.width // 3
                    else:
                        damage, cap = (killed, key[6], f["x"] // 64, f["y"] // 64), spec.width // 8
                    if key in seen or share.get(damage, 0) >= cap:
                        continue
                    seen.add(key)
                    share[damage] = share.get(damage, 0) + 1
                    frontier.append(node)
                    if len(frontier) >= spec.width:
                        break
                if not frontier:
                    print(f"[{label}]  clear: every path died at f={(depth + 1) * spec.chunk}", flush=True)
                    break
                if depth % 10 == 0:
                    top = cands[0][4]
                    left = " ".join(f"{hp}@{ex},{ey}" for _slot, hp, ex, ey in top["foes"] if hp)
                    print(f"[{label}]  clear f={(depth + 1) * spec.chunk} t={time.monotonic() - clock:.0f}s "
                          f"killed={top['killed']}/{top['need']} "
                          f"xy={top['x']},{top['y']} E,M,S,PB={top['have']} score={cands[0][0]:.0f} left: {left}",
                          flush=True)
    finally:
        if owned:
            if hasattr(pool, "close"):
                pool.close()
                pool.join()
        if slots is not None:
            slots.close()
    env.em.set_state(start)
    if best is None:
        raise TimeoutError(f"{label}: no clear within {spec.max_frames}f from {session.state}")
    flown = []  # replay the winning path to recover the buttons the pilot chose
    for index in best[1]:
        for action in _clear_buttons(env, spec, macros[index]):
            flown.append(action)
            _step(env, action)
    env.em.set_state(start)
    env.data.update_ram()
    actions = np.stack(flown)[: best[0][0]]
    for action in actions:
        session.step(action, label)
    f = best[2]
    print(f"[{label}] cleared {f['killed']}/{f['need']} and left in {len(actions)}f; "
          f"E,M,S,PB={f['have']}", flush=True)
    return session.state


__all__ = [
    "NO_FOOTING", "BeamHit", "BeamSpec", "ClearSpec", "Footing", "beam_search", "chord", "chord_cycle",
    "clear_room", "follow", "inventory_chords", "inventory_watch", "is_goal", "live_drops",
    "play_beam", "play_climb", "play_door_leg", "smooth_actions", "start_footing", "sweep_drops",
    "with_pumps",
]
