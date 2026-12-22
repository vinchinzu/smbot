"""Tourian Metroid rooms (rows 316-319) as a live search: freeze, one Super, keep moving.

The gray hatch of each room opens once every Metroid is dead, so the goal is the
door transition with the kill count met. A Metroid is 500 HP: the Ice shot only
freezes it, and one Super ends a frozen one. The search plays short button macros
from the live snapshot and ranks them by kills, frozen targets, energy and ammo
(drops included) and progress along a line through the room, so the kill order,
the shots and the drop pickups come from the ROM. A Metroid that latches drains
energy every frame, which is what keeps the paths away from it. Nothing writes
RAM.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, replace
from typing import Any

import numpy as np

from super_metroid.ram import SuperMetroidState
from super_metroid.routes.controller_common import require_room, wait_ordinary_room
from super_metroid.routes.runtime import ControllerSession
from super_metroid.routes.skills.beam import chord, chord_cycle

METROID_ID = 0xDD7F
ROOM_METROID_1 = 0xDAE1
ROOM_METROID_2 = 0xDB31
ROOM_METROID_3 = 0xDB7D
ROOM_METROID_4 = 0xDBCD
ROOM_HOPPER = 0xDC19


@dataclass(frozen=True)
class MetroidRoom:
    room: int
    dest: int
    guide: tuple[tuple[int, int], ...]  # entry to the exit hatch
    door_x: tuple[int, int]  # where the exit transition may start
    door_y: tuple[int, int]
    cap: tuple[int, int, int]  # (column, row, room width in blocks) of the hatch's shot cap
    min_supers: int = 0  # Supers a clear must leave with
    min_energy: int = 0  # minimum Energy on exit (capped to max_E - 25)
    full_missiles: bool = False  # require M == max_M on exit
    full_supers: bool = False  # require S == max_S on exit
    chunk: int = 6
    width: int = 170
    max_frames: int = 540
    settle: int = 6  # layers kept open after a new kill before slower paths are dropped (6*6=36f)
    jobs: int = 0
    zero_missiles: bool = False  # enable running single-SELECT combos when entering with M=0


ROOMS = (
    MetroidRoom(
        ROOM_METROID_1, ROOM_METROID_2,
        ((1496, 139), (1300, 170), (1100, 185), (900, 190), (700, 190), (450, 170), (250, 160),
         (80, 139), (16, 139)),
        (-16, 40), (90, 190), (1, 6, 96), min_supers=5, chunk=8, width=180, settle=4, max_frames=460,
    ),
    MetroidRoom(
        ROOM_METROID_2, ROOM_METROID_3,
        ((216, 139), (176, 175), (202, 240), (195, 290), (195, 355), (202, 395), (242, 395)),
        (222, 280), (330, 430), (14, 22, 16), min_supers=4, chunk=6, width=220, settle=10, max_frames=340,
    ),
    MetroidRoom(
        ROOM_METROID_3, ROOM_METROID_4,
        ((40, 139), (250, 150), (500, 150), (700, 170), (850, 180), (1100, 160), (1300, 150),
         (1480, 139), (1520, 139)),
        (1495, 1560), (90, 190), (94, 6, 96), min_supers=8, chunk=6, width=170, settle=6, max_frames=460,
    ),
    MetroidRoom(
        ROOM_METROID_4, ROOM_HOPPER,
        ((40, 139), (180, 150), (200, 220), (130, 240), (60, 260), (60, 330), (150, 340), (200, 400),
         (140, 430), (125, 460), (125, 500)),
        (90, 170), (420, 540), (6, 30, 16), min_supers=9, min_energy=350,
        full_missiles=True, full_supers=True, chunk=6, width=170, settle=6, max_frames=440,
    ),
)

# Held for a whole chunk (plain dash + TAS arm-pump run cycles).
_HOLDS = (
    "-", "L", "R", "L+B", "R+B", "L+B/L+B+l", "R+B/R+B+l",
    "A", "L+A", "R+A", "L+B+A", "R+B+A", "D",
)
# Frame 0 sets the aim pose, frame 1 fires X (essential for diagonal/up/down shots).
_AIMS = (
    "-", "L", "R", "L+r", "R+r", "L+l", "R+l", "U", "D",
    "L+B", "R+B", "L+B+A", "R+B+A", "A+D",
)
# Combo lines: f0 aim, f1 X, f2+f4 SE (freeze + switch to Super in 1 chunk) or f3 Y (Super + cancel).
_COMBO_HELD = ("-", "L+B", "R+B", "L+l", "R+l", "L+r", "R+r")


def _combo_row(held: str, press: str) -> np.ndarray:
    return chord(press if held == "-" else f"{held}+{press}")


def macros(length: int, *, zero_missiles: bool = False) -> list[np.ndarray]:
    out: list[np.ndarray] = []
    for held in _HOLDS:
        cyc = chord_cycle(held)
        out.append(np.vstack([cyc[i % len(cyc)] for i in range(length)]))
    for held in _AIMS:
        body = np.repeat(chord(held)[None], length, axis=0)
        body[1] = _combo_row(held, "X")
        out.append(body)
    for held in _COMBO_HELD:
        # Aim (f0) + Ice shot (f1) + switch Beam -> Super (SE at f2 and f4) in 1 chunk.
        body = np.repeat(chord(held)[None], length, axis=0)
        body[1] = _combo_row(held, "X")
        if length >= 5:
            body[2] = _combo_row(held, "SE")
            body[4] = _combo_row(held, "SE")
        out.append(body)
        if zero_missiles and length >= 3:
            # With M=0, a single SELECT switches Beam -> Super without overshooting to PB.
            body1 = np.repeat(chord(held)[None], length, axis=0)
            body1[1] = _combo_row(held, "X")
            body1[2] = _combo_row(held, "SE")
            out.append(body1)
        # Aim (f0) + Super shot (f1) + cancel back to Beam (Y at f3) in 1 chunk.
        body2 = np.repeat(chord(held)[None], length, axis=0)
        body2[1] = _combo_row(held, "X")
        if length >= 4:
            body2[3] = _combo_row(held, "Y")
        out.append(body2)
    for held in ("-", "L+B", "R+B"):
        # Fast Beam -> Super switch (double-SE in 1 chunk).
        b_se2 = np.repeat(chord(held)[None], length, axis=0)
        b_se2[1] = _combo_row(held, "SE")
        if length >= 4:
            b_se2[3] = _combo_row(held, "SE")
        out.append(b_se2)
        if zero_missiles and held != "-":
            b_se1_run = np.repeat(chord(held)[None], length, axis=0)
            b_se1_run[1] = _combo_row(held, "SE")
            out.append(b_se1_run)
        # Fast cancel back to Beam.
        b_y = np.repeat(chord(held)[None], length, axis=0)
        b_y[1] = _combo_row(held, "Y")
        out.append(b_y)
    # Single-SELECT fallback (e.g. if Missiles == 0 so 1 SELECT goes Beam -> Super).
    b_se1 = np.repeat(chord("-")[None], length, axis=0)
    b_se1[1] = chord("SE")
    out.append(b_se1)
    return out


from super_metroid.ram import ram_u16 as _u16


def _cap_open(ram: Any, spec: MetroidRoom) -> bool:
    """The hatch's cap block has turned to air: the gray door was shot open."""
    col, row, width = spec.cap
    return _u16(ram, 0x10002 + 2 * (row * width + col)) >> 12 == 0


def features(ram: Any, spec: MetroidRoom) -> dict[str, Any]:
    foes = []
    for slot in range(16):
        base = 0x0F78 + 0x40 * slot
        if _u16(ram, base) == METROID_ID and _u16(ram, base + 0x14):
            foes.append((slot, _u16(ram, base + 0x14), _u16(ram, base + 2), _u16(ram, base + 6),
                         _u16(ram, base + 0x26)))
    return {
        "x": _u16(ram, 0x0AF6), "y": _u16(ram, 0x0AFA), "pose": _u16(ram, 0x0A1C),
        "vx": _u16(ram, 0x0B42),
        "vdir": _u16(ram, 0x0B36) & 0xFF, "gs": _u16(ram, 0x0998), "room": _u16(ram, 0x079B),
        "E": _u16(ram, 0x09C2), "max_E": _u16(ram, 0x09C4),
        "M": _u16(ram, 0x09C6), "max_M": _u16(ram, 0x09C8),
        "S": _u16(ram, 0x09CA), "max_S": _u16(ram, 0x09CC),
        "PB": _u16(ram, 0x09CE),
        "selected": _u16(ram, 0x09D2), "killed": _u16(ram, 0x0E50), "need": _u16(ram, 0x0E52),
        "foes": tuple(foes), "cap": _cap_open(ram, spec), "shots": _u16(ram, 0x0CCE),
    }


def _along(guide: tuple[tuple[int, int], ...], x: float, y: float) -> tuple[float, float]:
    """Arc length of the nearest guide point to ``(x, y)`` and its distance."""
    best, total = (math.inf, 0.0), 0.0
    for (ax, ay), (bx, by) in zip(guide, guide[1:]):
        dx, dy = bx - ax, by - ay
        ln = math.hypot(dx, dy) or 1.0
        t = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / (ln * ln)))
        dist = math.hypot(x - ax - t * dx, y - ay - t * dy)
        if dist < best[0]:
            best = (dist, total + t * ln)
        total += ln
    return best[1], best[0]


def _aim_error(dx: int, dy: int) -> int:
    """Pixels between a target and the nearest straight, diagonal or vertical shot line."""
    error = min(abs(dy), abs(abs(dx) - abs(dy)))
    return min(error, abs(dx))


def score(spec: MetroidRoom, f: dict[str, Any], start: dict[str, Any]) -> float:
    value = 5000.0 * f["killed"] + 22.0 * f.get("vx", 0.0)
    if spec.full_missiles or spec.full_supers:
        value += 10.0 * (f["E"] - start["E"])
        value += 300.0 * (f["S"] - start["S"]) + 55.0 * (f["M"] - start["M"])
    elif spec.room == ROOM_METROID_2:
        # Grab free drops along the shaft without detouring far left once stocked for R187-R188.
        e_cap = max(start["E"], 160)
        s_cap = max(start["S"], spec.min_supers + 1)
        value += 6.0 * (min(f["E"], e_cap) - start["E"])
        value += 200.0 * (min(f["S"], s_cap) - start["S"]) + 16.0 * (min(f["M"], start["M"] + 4) - start["M"])
    else:
        value += 8.0 * (f["E"] - start["E"])
        value += 240.0 * (f["S"] - start["S"]) + 28.0 * (f["M"] - start["M"])
    value -= 600.0 * max(0, spec.min_supers - f["S"])
    if spec.full_missiles:
        value -= 220.0 * max(0, f.get("max_M", f["M"]) - f["M"])
    if spec.full_supers:
        value -= 700.0 * max(0, f.get("max_S", f["S"]) - f["S"])
    if spec.min_energy:
        e_floor = min(spec.min_energy, f.get("max_E", f["E"]) - 25)
        value -= 45.0 * max(0, e_floor - f["E"])
    for _slot, hp, _x, _y, frozen in f["foes"]:
        value += 3.0 * (500 - hp)
        if frozen:
            value += 700.0 + min(frozen, 300)
    here, off = _along(spec.guide, f["x"], f["y"])
    if not f["foes"] or f["killed"] >= f["need"]:
        end = spec.guide[-1]
        # Guide progress cannot see a hatch open, so the shot cap earns its own points.
        value += 2500.0 * f["cap"]
        return value + 6000.0 + 6.0 * here - 1.0 * off - 0.5 * math.hypot(end[0] - f["x"], end[1] - f["y"])
    # The Metroid met first on the way to the hatch is the one to deal with next.
    ahead = min(f["foes"], key=lambda m: _along(spec.guide, m[2], m[3])[0])
    _slot, _hp, mx, my, frozen = ahead
    there = _along(spec.guide, mx, my)[0]
    value += 5.0 * min(here, there)
    dx, dy = mx - f["x"], my - (f["y"] - 6)
    value -= 3.0 * max(0.0, math.hypot(dx, dy) - 90.0)
    if frozen and spec.room == ROOM_METROID_2:
        value -= 1.5 * abs(dy)
    weapon = 2 if frozen else 0
    if f["selected"] == weapon:
        value += 120.0 + 3.0 * max(0, 40 - _aim_error(dx, dy))
    return value


# ---------------------------------------------------------------- worker side
def _row_mask(row: np.ndarray) -> int:
    bits = 0
    for i, v in enumerate(row[:12]):
        if v:
            bits |= 1 << i
    return bits


def _build_ctx(spec: MetroidRoom) -> dict[str, Any]:
    table = macros(spec.chunk, zero_missiles=spec.zero_missiles)
    masks = [np.array([_row_mask(r) for r in m], dtype=np.uint16) for m in table]
    return {"spec": spec, "macros": table, "masks": masks}


def _is_exit(spec: MetroidRoom, f: dict[str, Any]) -> bool:
    if not (
        f["room"] == spec.room and f["gs"] in (9, 11) and f["killed"] >= f["need"]
        and spec.door_x[0] <= f["x"] <= spec.door_x[1] and spec.door_y[0] <= f["y"] <= spec.door_y[1]
        and f["S"] >= spec.min_supers
    ):
        return False
    if spec.min_energy and f["E"] < min(spec.min_energy, f["max_E"] - 25):
        return False
    if spec.full_missiles and f["M"] < f["max_M"]:
        return False
    if spec.full_supers and f["S"] < f["max_S"]:
        return False
    return True


def _restore_bytes(em: Any, blob: bytes) -> None:
    if em.set_state(blob) is False:
        raise RuntimeError("metroid_search: restore failed")


def _expand(job: tuple) -> tuple[int, bytes | None, list]:
    from retro_harness.fastcore import STEP_STOP_DEAD, STEP_STOP_GS, StateSlots
    from retro_harness.fastcore.pool import worker_ctx, worker_env

    key, src, last, dst, where, ctx_id, ctx_path = job
    env = worker_env()
    ctx = worker_ctx(ctx_id, ctx_path, _build_ctx)
    spec, table, masks = ctx["spec"], ctx["macros"], ctx["masks"]
    em = env.em
    slots = None if where is None else StateSlots.attach(where)
    restore = (lambda b: _restore_bytes(em, b)) if slots is None else (lambda s: slots.load(env, s))
    step_mask = getattr(em, "step_mask", None)
    run_cycle = getattr(em, "run_cycle", None)
    step_until = getattr(em, "step_until_u16", None)
    restore(src)
    if last is not None:
        if run_cycle is not None:
            lm = masks[last]
            run_cycle(lm.ctypes.data, len(lm), len(lm))
        elif step_mask is not None:
            for m in masks[last]:
                step_mask(int(m))
        else:
            for action in table[last]:
                em.set_button_mask(action, 0)
                em.step()
    if slots is None:
        blob = node = src if last is None else em.get_state()
    else:
        blob, node = None, dst
        if last is None and src != StateSlots.SEED:
            slots.copy(src, dst)
        else:
            slots.save(env, dst)
    wram = getattr(env, "wram", None)
    children = []
    for idx, (macro, mm) in enumerate(zip(table, masks)):
        if idx > 0:
            restore(node)
        hit = None
        if step_until is not None:
            status, ran, _hurt = step_until(
                mm.ctypes.data, len(mm), len(mm), STEP_STOP_GS | STEP_STOP_DEAD,
            )
            if status == 1:
                hit = ran
            elif status != 0:
                hit = -1
        else:
            for n, (action, m) in enumerate(zip(macro, mm), start=1):
                if step_mask is not None:
                    step_mask(int(m))
                else:
                    em.set_button_mask(action, 0)
                    em.step()
                ram = env.data.memory.blocks[0x7E0000] if wram is None else wram
                gs = _u16(ram, 0x0998)
                if gs != 8 or not _u16(ram, 0x09C2):
                    hit = n if gs in (9, 11) else -1
                    break
        full = features(env.data.memory.blocks[0x7E0000] if wram is None else wram, spec)
        if hit is not None and hit > 0 and not _is_exit(spec, full):
            hit = -1
        children.append((idx, hit, full))
    return key, blob, children


# ---------------------------------------------------------------- parent side
def search_room(
    start: bytes,
    spec: MetroidRoom,
    first: dict[str, Any],
    *,
    label: str,
    rom_path: str | None = None,
) -> tuple[np.ndarray, dict[str, Any]]:
    """Fastest macro path from ``start`` through the room's exit hatch."""
    from pathlib import Path
    from retro_harness.fastcore.pool import SearchContext, get_pool, make_state_slots
    from super_metroid.dev.common import SearchEnvFactory, rollout_jobs, state_backend

    backend = state_backend(start)
    resolved_rom = str(Path(rom_path).resolve()) if rom_path else None
    table = macros(spec.chunk, zero_missiles=spec.zero_missiles)
    best: tuple | None = None
    clock = time.monotonic()
    floor, newest, since = first["killed"], first["killed"], 0
    jobs = rollout_jobs(backend, spec.jobs)
    skip_dsp = backend == "snes9x"
    pool, owned = get_pool(
        (backend, skip_dsp, resolved_rom),
        jobs,
        SearchEnvFactory(backend, skip_dsp=skip_dsp, rom_path=resolved_rom),
    )
    slots = None
    try:
        if backend == "snes9x":
            slots, root = make_state_slots(start, max(1, spec.width), pool=pool)
        else:
            root = start
        frontier: list[tuple[Any, int | None, tuple[int, ...]]] = [(root, None, ())]
        with SearchContext(spec) as (ctx_id, ctx_path):
            for depth in range(spec.max_frames // spec.chunk):
                bank = (depth + 1) & 1
                where = None if slots is None else slots.path
                tasks = [
                    (i, n[0], n[1], None if slots is None else slots.slot(bank, i), where, ctx_id, ctx_path)
                    for i, n in enumerate(frontier)
                ]
                results = pool.map(_expand, tasks)
                cands = []
                for i, blob, children in results:
                    path = frontier[i][2]
                    parent = slots.slot(bank, i) if slots is not None else blob
                    for idx, hit, f in children:
                        if hit is not None:
                            if hit > 0:
                                frames = depth * spec.chunk + hit
                                rank = (frames, -score(spec, f, first))
                                if best is None or rank < best[0]:
                                    best = (rank, path + (idx,), f)
                            continue
                        if f["room"] != spec.room:
                            continue
                        # With the room clear a shot at the hatch pays off later: keep it distinct.
                        after = (f["shots"], f["cap"]) if f["killed"] >= f["need"] else ()
                        e_bucket = (
                            min(f["E"], min(spec.min_energy, f["max_E"] - 25)) // 25
                            if spec.min_energy
                            else 0
                        )
                        key = (f["x"] // 10, f["y"] // 14, f["pose"], f["vdir"], f["selected"], f["killed"], after,
                               f["S"], f["M"] // 2 if spec.full_missiles else 0, e_bucket,
                               tuple((m[0], m[1] // 100, min(m[4], 1), m[2] // 24, m[3] // 24)
                                     for m in f["foes"]))
                        cands.append((score(spec, f, first), key, f["killed"], (parent, idx, path + (idx,)), f))
                if best is not None:
                    break
                top_kills = max((c[2] for c in cands), default=newest)
                if top_kills > newest:
                    newest, since = top_kills, depth
                if newest > floor and depth - since >= spec.settle:
                    floor = newest
                cands = [c for c in cands if c[2] >= floor] or cands
                reserve_old = (spec.width // 4) if (newest > floor and depth - since < spec.settle) else 0
                hi_cands = sorted((c for c in cands if c[2] >= newest), key=lambda c: -c[0])
                lo_cands = sorted((c for c in cands if c[2] < newest), key=lambda c: -c[0]) if reserve_old else []
                frontier, seen, share = [], set(), {}
                for bucket, limit in ((lo_cands, reserve_old), (hi_cands, spec.width), (lo_cands, spec.width)):
                    if not limit:
                        continue
                    for _score, key, killed, node, f in bucket:
                        cell = (f["x"] // 40, f["y"] // 40, killed, f["cap"], f["shots"] > 0)
                        if key in seen or share.get(cell, 0) >= spec.width // 8:
                            continue
                        seen.add(key)
                        share[cell] = share.get(cell, 0) + 1
                        frontier.append(node)
                        if len(frontier) >= limit:
                            break
                    if len(frontier) >= spec.width:
                        break
                if not frontier:
                    break
                if depth % 10 == 0:
                    top = cands[0][4]
                    left = " ".join(f"{hp}@{mx},{my}{'*' if frz else ''}" for _s, hp, mx, my, frz in top["foes"])
                    print(f"[{label}] f={(depth + 1) * spec.chunk} t={time.monotonic() - clock:.0f}s "
                          f"killed={top['killed']}/{top['need']} xy={top['x']},{top['y']} "
                          f"E,M,S={top['E']},{top['M']},{top['S']} left: {left}", flush=True)
    finally:
        if owned:
            pool.close()
            pool.join()
        if slots is not None:
            slots.close()
    if best is None:
        raise TimeoutError(f"{label}: no clear within {spec.max_frames}f")
    actions = np.concatenate([table[i] for i in best[1]])[: best[0][0]]
    return actions, best[2]


def play_metroid_room_searched(session: ControllerSession, spec: MetroidRoom) -> SuperMetroidState:
    """Search one Metroid room from the live frame, play it and settle in the next."""
    label = f"metroid_{spec.room:04X}"
    require_room(session, spec.room, label)
    env = getattr(session, "env", None)
    if env is None:
        raise RuntimeError(f"{label}: room search needs a session with an emulator (.env)")
    from super_metroid.routes.controller_common import hold as _hold
    from super_metroid.routes.skills.race import rollout_env

    env.data.update_ram()
    wram0 = getattr(env, "wram", None)
    first = features(env.data.memory.blocks[0x7E0000] if wram0 is None else wram0, spec)
    # Keep ROOM_METROID_3 (>=8, or S+2 when entering low) and ROOM_METROID_4 (full) stocked for R188/MB.
    if spec.room == ROOM_METROID_3:
        eff_min_s = min(spec.min_supers, first["max_S"], max(6, first["S"] + 2))
    elif spec.room == ROOM_METROID_4:
        eff_min_s = min(spec.min_supers, first["max_S"])
    elif spec.room == ROOM_METROID_1:
        eff_min_s = min(spec.min_supers, first["max_S"])
    else:
        eff_min_s = min(spec.min_supers, first["S"])
    spec = replace(spec, min_supers=eff_min_s, zero_missiles=(first["M"] == 0))
    actions = last = None
    win_delay = 0
    resolved_rom = getattr(env, "rom_path", None)
    with rollout_env(session) as (trial_env, start):
        trial_wram = getattr(trial_env, "wram", None)
        for delay in (0, 2, 4, 8):
            if delay == 0:
                snap_d = start
                first_d = first
            else:
                _restore_bytes(trial_env.em, start)
                for _ in range(delay):
                    trial_env.step(np.zeros(12, dtype=np.int8))
                snap_d = trial_env.em.get_state()
                trial_env.data.update_ram()
                first_d = features(
                    trial_env.data.memory.blocks[0x7E0000] if trial_wram is None else trial_wram,
                    spec,
                )
            try:
                actions, last = search_room(
                    snap_d, spec, first_d, label=label,
                    rom_path=str(resolved_rom) if resolved_rom else None,
                )
                win_delay = delay
                break
            except TimeoutError:
                continue
    if actions is None or last is None:
        from super_metroid.routes.rooms.tourian.metroid_rooms import (
            play_metroid_room_1, play_metroid_room_2, play_metroid_room_3, play_metroid_room_4,
        )
        fb = {
            ROOM_METROID_1: play_metroid_room_1, ROOM_METROID_2: play_metroid_room_2,
            ROOM_METROID_3: play_metroid_room_3, ROOM_METROID_4: play_metroid_room_4,
        }[spec.room]
        print(f"[{label}] search timed out; falling back to reactive {fb.__name__}", flush=True)
        return fb(session)
    if win_delay:
        _hold(session, win_delay, reason=f"{label}_delay")
    for action in actions:
        session.step(action, label)
    print(f"[{label}] {len(actions)}f to the hatch; E,M,S,PB={last['E']},{last['M']},{last['S']},{last['PB']}",
          flush=True)
    return wait_ordinary_room(session, spec.dest, settle_frames=340, label=label)


def play_metroid_room_1_searched(session: ControllerSession) -> SuperMetroidState:
    return play_metroid_room_searched(session, ROOMS[0])


def play_metroid_room_2_searched(session: ControllerSession) -> SuperMetroidState:
    return play_metroid_room_searched(session, ROOMS[1])


def play_metroid_room_3_searched(session: ControllerSession) -> SuperMetroidState:
    return play_metroid_room_searched(session, ROOMS[2])


def play_metroid_room_4_searched(session: ControllerSession) -> SuperMetroidState:
    return play_metroid_room_searched(session, ROOMS[3])


def play_metroid_rooms_searched(session: ControllerSession) -> SuperMetroidState:
    """Rows 316-319: all four rooms, each searched from the previous leave."""
    for spec in ROOMS:
        state = play_metroid_room_searched(session, spec)
    return state


__all__ = [
    "METROID_ID", "ROOMS", "MetroidRoom", "features", "macros", "play_metroid_room_searched",
    "play_metroid_room_1_searched", "play_metroid_room_2_searched",
    "play_metroid_room_3_searched", "play_metroid_room_4_searched",
    "play_metroid_rooms_searched", "score", "search_room",
]
