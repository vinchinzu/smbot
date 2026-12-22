"""Powered Wrecked Ship to the Gravity Suit and out (rows 141-149) as searched legs.

The ``play_prkd_*`` skills run PRKD's build rows 55-63 on the same legs where its
kit allows (no Wave, Speed Booster, Hi-Jump or suit): one mid-air Power Bomb opens
the Main Shaft pit, the West Super Room side trip, an Attic clear that keeps its
energy, and a suitless Bowling Alley that takes two spike hits.

Every room searches from its live snapshot: a guide line through the room, a
goal box and the blocks to open (:mod:`~super_metroid.routes.skills.beam`). The
only fixed things are room geometry. Nothing replays a tape or counts frames, so
a change upstream re-plans a leg instead of desyncing it. The forced waits (doors,
the Chozo statue ride, the suit message and sequence) are read from RAM.
"""

from __future__ import annotations

import functools
import time
from collections.abc import Iterator
from dataclasses import replace
from typing import Any

import numpy as np

from retro_harness.actions import snes_action
from retro_harness.fastcore import StateSlots
from retro_harness.fastcore.pool import get_pool, worker_env
from super_metroid.ram import SuperMetroidState, read_wram_u16
from super_metroid.routes.controller_common import (
    hold,
    require_room,
    wait_item_box,
    wait_ordinary_room,
)
from super_metroid.routes.rooms.room_ids import (
    ROOM_BOWLING,
    ROOM_GRAVITY,
    ROOM_HOMING_GEEMER,
    ROOM_PANCAKES,
    ROOM_WEST_OCEAN,
    ROOM_WS_ATTIC,
    ROOM_WS_BASEMENT,
    ROOM_WS_MAIN,
    ROOM_WS_WEST_SUPER,
)
from super_metroid.routes.economy import (
    R58_ATTIC_KEEP_S,
    R58_ATTIC_LOCKED_SAFE_HP,
    R58_ATTIC_RELAXED_EXIT_HP,
)
from super_metroid.routes.runtime import ControllerSession
from super_metroid.routes.skills.race import RolloutSession, race_map
from super_metroid.routes.skills.beam import (
    BeamSpec,
    ClearSpec,
    beam_search,
    chord,
    clear_room,
    live_drops,
    play_beam,
    play_climb,
    play_door_leg,
    with_pumps,
)

GRAVITY_MASK = 0x0020
_LEVEL_DATA = 0x10002
# Bomb count and the first two bomb timers: a bomb laid early is a new node.
_BOMB_COUNT = 0x0CD2
_BOMB_WATCH = ((_BOMB_COUNT, 1), (0x0C86, 6), (0x0C88, 6))
_BOMB_X = 0x0B6E  # x of the first bomb (projectile slot 5)
_DOOR_SETTLE = 320


def _blocks(width: int, cells: tuple[tuple[int, int], ...], points: float):
    """``(watch, reward)`` words for blocks that earn ``points`` once opened."""
    words = tuple(_LEVEL_DATA + 2 * (row * width + col) for col, row in cells)
    return (
        tuple((word, 0x1000) for word in words),
        tuple((word, 0x1000, 0, points) for word in words),
    )


def _open_words(width: int, cells: tuple[tuple[int, int], ...]):
    """Goal words: every one of these blocks has become air."""
    watch, _reward = _blocks(width, cells, 0.0)
    return tuple((word, div, 0) for word, div in watch)


def _enter(session: ControllerSession, room: int, label: str) -> None:
    require_room(session, room, label)
    state = session.state
    if state.game_state != 8 or state.door_transition:
        raise RuntimeError(f"{label}: entry must have settled: {state}")
    if state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_item_cancel")


def _through_door(
    session: ControllerSession, spec: BeamSpec, dest: int, label: str
) -> SuperMetroidState:
    play_beam(session, spec, label=label)
    return wait_ordinary_room(session, dest, settle_frames=_DOOR_SETTLE, label=label)


# ------------------------------------------------------- Basement (powered)
_BASEMENT_WIDTH = 80
_TUNNEL_WATCH, _TUNNEL_OPEN = _blocks(_BASEMENT_WIDTH, ((66, 12),), 80.0)
_HATCH_WATCH, _HATCH_OPEN = _blocks(_BASEMENT_WIDTH, ((38, 2),), 60.0)
BASEMENT_TUNNEL = BeamSpec(
    room=ROOM_WS_BASEMENT,
    guide=((1240, 139), (1180, 150), (1150, 190), (1120, 200), (1080, 200), (1030, 200), (990, 200), (930, 196)),
    chords=("-", "L", "L+B", "L+A", "L+A+B", "D", "X", "L+X", "A", "U"),
    goal_x=(880, 985), goal_y=(150, 215), chunk=3, width=200, per_cell=100, tube=56.0, max_frames=600,
    watch=_BOMB_WATCH + _TUNNEL_WATCH, reward=_TUNNEL_OPEN + ((_BOMB_X, 8, 136, 40.0),), smooth=True, max_drop=96,
)
BASEMENT_HATCH = BeamSpec(
    room=ROOM_WS_BASEMENT,
    guide=((985, 190), (900, 150), (820, 130), (730, 100), (670, 80), (640, 60), (640, 20)),
    chords=("-", "L", "L+B", "L+A", "L+A+B", "A", "R", "R+A", "U", "U+X", "U+A", "U+A+X", "L+X", "L+A+X", "r+L+A+X", "X"),
    goal="door", goal_x=(590, 690), goal_y=(0, 80), chunk=3, width=250, per_cell=40, tube=80.0, max_frames=700,
    watch=_HATCH_WATCH, reward=_HATCH_OPEN, smooth=True,
)


def _play_basement_fast(session: ControllerSession, label: str) -> SuperMetroidState | None:
    """Mockball tunnel + aimed-descent 3-jump hatch raced on a read-only search rollout (~520-526f)."""
    from super_metroid.dev.common import make_search_env

    env = getattr(session, "env", None)
    if env is None: return None
    snap, e0, morph = env.em.get_state(), int(session.state.health), (29, 30, 31, 49, 50, 65)
    c = {k: chord(k) for k in ("-", "L", "L+B", "L+B+A", "L+B+l", "D", "A", "L+D", "L+X", "L+A", "U+L", "r+L+B", "r+L+B+X", "R+A")}
    same_core = type(env).__name__ == "FastEnv"
    se = env if same_core else make_search_env(skip_dsp=True)
    if not same_core: se.reset()
    try:
        def step(a: np.ndarray, buf: list[np.ndarray]) -> Any:
            se.em.set_button_mask(a, 0); se.em.step(); buf.append(a); return se.get_ram()

        best_t = None
        for wf in range(0, 6):
            for rf in range(0, 12):
                for jf in (0, 1, 2, 3, 4, 5):
                    se.em.set_state(snap); buf: list[np.ndarray] = []
                    for _ in range(wf): step(c["-"], buf)
                    for _ in range(rf): step(c["L+B"], buf)
                    for _ in range(jf): step(c["L+B+A"], buf)
                    ok = False
                    for _ in range(50):
                        r = se.get_ram(); vdir, sy = int(r[0x0B36]), _attic_u16(r, 0x0AFA)
                        if vdir == 2 and sy >= 172: ok = True; break
                        if vdir == 0 and sy >= 180: break
                        step(c["L+B"], buf)
                    if not ok: continue
                    for k in ("D", "A", "L+D"): step(c[k], buf)
                    laid = False
                    for _ in range(150):
                        if best_t is not None and len(buf) + 8 >= best_t[0]: break
                        r = se.get_ram(); sx, sy, pose = _attic_u16(r, 0x0AF6), _attic_u16(r, 0x0AFA), _attic_u16(r, 0x0A1C)
                        if not laid and pose in morph and sx <= 1103 and sy >= 198:
                            laid = _attic_u16(step(c["L+X"], buf), _BOMB_COUNT) > 0; continue
                        if laid and sx <= 973:
                            for k in ("L+A", "-", "-", "-", "-", "-", "U+L"): step(c[k], buf)
                            if _attic_u16(r := step(c["U+L"], buf), 0x0AFA) <= 188 and _attic_u16(r, 0x09C2) >= e0:
                                best_t = (len(buf), buf, se.em.get_state())
                            break
                        step(c["L"], buf)
            if best_t is not None and wf >= 2: break
        if best_t is None: return None
        t_len, t_acts, snap1 = best_t; best_h = None
        hp_floors = (e0, max(145, e0 - 20)) if e0 >= 155 else (e0,)
        for min_hp in hp_floors:
            for r1, j1 in ((9, 19), (10, 19), (11, 18), (12, 18), (8, 19)):
                se.em.set_state(snap1); b1: list[np.ndarray] = []
                for k in range(r1): step(c["L+B+l"] if (k >= 4 and k % 6 == 0) else c["L+B"], b1)
                for _ in range(j1): step(c["L+B+A"], b1)
                ok = False
                for _ in range(55):
                    r = step(c["L+B"], b1)
                    if _attic_u16(r, 0x09C2) < min_hp: break
                    if int(r[0x0B36]) == 0: ok = (_attic_u16(r, 0x0AFA) >= 180 and _attic_u16(r, 0x0AF6) <= 845); break
                if not ok: continue
                snap_m = se.em.get_state()
                for r2 in (16, 17, 18, 19, 20):
                    for j2 in (24, 26, 28):
                        se.em.set_state(snap_m); b2: list[np.ndarray] = []
                        for k in range(r2): step(c["L+B+l"] if (k >= 6 and k % 6 == 0) else c["L+B"], b2)
                        for _ in range(j2): step(c["L+B+A"], b2)
                        on_p = False
                        for fk in range(28):
                            r = se.get_ram()
                            if _attic_u16(r, 0x09C2) < min_hp: break
                            if int(r[0x0B36]) == 0 and _attic_u16(r, 0x0AFA) <= 118 and _attic_u16(r, 0x0AF6) <= 720:
                                on_p = True; break
                            step(c["r+L+B"] if fk < 2 else (c["r+L+B+X"] if fk < 4 else c["L+B"]), b2)
                        if not on_p: continue
                        snap_p = se.em.get_state()
                        for wj in range(0, 11):
                            se.em.set_state(snap_p); b3: list[np.ndarray] = []
                            for _ in range(wj): step(c["L+B"] if _attic_u16(se.get_ram(), 0x0AF6) > 646 else c["-"], b3)
                            entered = False
                            for _ in range(24):
                                r = se.get_ram()
                                if _attic_u16(r, 0x09C2) < min_hp: break
                                if _attic_u16(r, 0x0998) != 8 or _attic_u16(r, 0x079B) != ROOM_WS_BASEMENT:
                                    entered = True; break
                                sx = _attic_u16(r, 0x0AF6)
                                step(c["L+A"] if sx > 646 else (c["R+A"] if sx < 636 else c["A"]), b3)
                            if not entered: continue
                            play = t_len + len(b1) + len(b2) + len(b3)
                            for _ in range(_DOOR_SETTLE):
                                r = step(c["-"], b3)
                                if _attic_u16(r, 0x079B) == ROOM_WS_MAIN and _attic_u16(r, 0x0998) == 8 and int(r[0x0797]) == 0:
                                    tot = t_len + len(b1) + len(b2) + len(b3)
                                    if best_h is None or tot < best_h[0]: best_h = (tot, play, t_acts + b1 + b2 + b3)
                                    break
            if best_h is not None: break
    finally:
        if same_core: env.em.set_state(snap); env.data.update_ram()
        else: se.close()
    if best_h is None: return None
    tot, play, acts = best_h
    for a in acts: session.step(a, f"{label}_fast")
    if session.state.room_id != ROOM_WS_MAIN:
        raise RuntimeError(f"{label}: fast basement replay left plan: {session.state}")
    print(f"[{label}] mockball+early-shot: {tot}f (play {play}f)", flush=True)
    return session.state


def play_basement_to_main(session: ControllerSession) -> SuperMetroidState:
    """Phantoon door to the Main Shaft: mockball tunnel, jump up through the hatch."""
    label = "gravity_basement"
    _enter(session, ROOM_WS_BASEMENT, label)
    fast = _play_basement_fast(session, label)
    if fast is not None: return fast
    play_beam(session, BASEMENT_TUNNEL, label=f"{label}_tunnel")
    return _through_door(session, BASEMENT_HATCH, ROOM_WS_MAIN, f"{label}_hatch")


# ------------------------------------------------------- Main Shaft (powered)
_SHAFT_WIDTH = 96
# Up the right column, left along a one-block tunnel, up through the left column.
# Wave shots open both columns through the walls before Samus morphs; the tunnel
# has no room to stand and shoot.
_PIT_WATCH, _PIT_OPEN = _blocks(
    _SHAFT_WIDTH,
    ((76, 111), (76, 109), (74, 110), (74, 109), (68, 109), (67, 107), (67, 106)), 60.0,
)
_PIT_EXIT_OPEN = _open_words(_SHAFT_WIDTH, ((68, 109), (67, 107), (67, 106)))
# "D+A" morphs without cutting the jump: the only way into the one-block tunnel.
_PIT_CHORDS = ("-", "L", "R", "A", "L+A", "R+A", "D", "D+A", "D+L+A", "U", "X", "U+X",
               "U+A", "U+A+X", "r+X", "r+R+X", "r+L+X", "L+X", "R+X", "A+X")
# Shoot the pit open, climb into the alcove and morph-jump into the tunnel.
SHAFT_PIT = BeamSpec(
    room=ROOM_WS_MAIN,
    guide=((1148, 1976), (1180, 1900), (1215, 1862), (1225, 1830), (1222, 1795), (1200, 1772),
           (1189, 1753), (1140, 1752)),
    chords=_PIT_CHORDS, goal_x=(1110, 1172), goal_y=(1744, 1763),
    chunk=2, width=260, per_cell=60, tube=64.0, max_frames=600,
    watch=_PIT_WATCH, reward=_PIT_OPEN, goal_words=_PIT_EXIT_OPEN, smooth=True,
)
SHAFT_PIT_OUT = BeamSpec(
    room=ROOM_WS_MAIN,
    guide=((1150, 1752), (1100, 1752), (1096, 1725), (1096, 1690), (1096, 1665)),
    chords=_PIT_CHORDS, goal_x=(1050, 1240), goal_y=(1600, 1690), goal_grounded=True,
    chunk=3, width=200, per_cell=60, tube=56.0, max_frames=400,
    watch=_PIT_WATCH, reward=_PIT_OPEN, smooth=True,
)
_CLIMB_CHORDS = ("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B", "U+X",
                 "U+A+X", "X")
_CLIMB = dict(
    room=ROOM_WS_MAIN, chords=_CLIMB_CHORDS, goal_grounded=True, chunk=3, width=320,
    per_cell=40, tube=80.0, max_frames=900, extra_frames=15, smooth=True,
    max_drop=40, miss_cost=60.0, footing_quota=0.25,
)
SHAFT_LOWER = BeamSpec(
    guide=((1096, 1668), (1096, 1590), (1135, 1590), (1200, 1540), (1232, 1480), (1180, 1436),
           (1100, 1390), (1060, 1310), (1090, 1262), (1130, 1258)),
    goal_x=(1064, 1190), goal_y=(1225, 1268), **_CLIMB,
)
SHAFT_MIDDLE = BeamSpec(
    guide=((1130, 1258), (1190, 1200), (1170, 1135), (1100, 1070), (1052, 1030), (1120, 990),
           (1190, 900), (1221, 830), (1150, 780), (1070, 700), (1070, 640), (1110, 650)),
    goal_x=(1055, 1230), goal_y=(615, 665), **_CLIMB,
)
# A shot-block band across the shaft: in through the one-block hole at its right
# end (col 76), along it, out through the one at its left end (col 67).
_BAND = ((76, 34), (67, 29)) + tuple(
    (col, row) for row in (30, 32) for col in (67, 69, 71, 73, 75)
)
_BARRIER_WATCH, _BARRIER_OPEN = _blocks(_SHAFT_WIDTH, _BAND, 30.0)
_BAND_KW = {
    **_CLIMB, "watch": _BARRIER_WATCH, "reward": _BARRIER_OPEN,
    "chords": _CLIMB_CHORDS + ("L+X", "r+X", "r+L+X"),
}
SHAFT_BARRIER_IN = BeamSpec(
    guide=((1110, 650), (1170, 610), (1224, 590), (1224, 540), (1215, 505)),
    goal_x=(1130, 1232), goal_y=(490, 532), **_BAND_KW,
)
SHAFT_BARRIER_OUT = BeamSpec(
    guide=((1215, 505), (1150, 505), (1082, 500), (1080, 450), (1090, 425), (1140, 410),
           (1190, 385), (1235, 365), (1190, 300), (1140, 283)),
    goal_x=(1064, 1235), goal_y=(250, 292), **_BAND_KW,
)
_ATTIC_HATCH_WATCH, _ATTIC_HATCH_OPEN = _blocks(_SHAFT_WIDTH, ((70, 2),), 60.0)
SHAFT_TOP = BeamSpec(
    guide=((1140, 283), (1160, 220), (1150, 160), (1100, 175), (1080, 150), (1086, 105),
           (1130, 80), (1152, 60), (1152, 20)),
    goal="door", goal_x=(1100, 1215), goal_y=(0, 70),
    **{**_CLIMB, "goal_grounded": False, "watch": _ATTIC_HATCH_WATCH,
       "reward": _ATTIC_HATCH_OPEN},
)

_SHAFT_CLIMB = (SHAFT_LOWER, SHAFT_MIDDLE, SHAFT_BARRIER_IN, SHAFT_BARRIER_OUT, SHAFT_TOP)


def play_main_to_attic(session: ControllerSession) -> SuperMetroidState:
    """Floor hatch to the Attic hatch: shoot through the pit, then wall-kick up."""
    label = "gravity_shaft"
    _enter(session, ROOM_WS_MAIN, label)
    play_beam(session, SHAFT_PIT, label=f"{label}_pit")
    play_beam(session, SHAFT_PIT_OUT, label=f"{label}_pit_out")
    play_climb(session, _SHAFT_CLIMB, label=label)
    return wait_ordinary_room(session, ROOM_WS_ATTIC, settle_frames=_DOOR_SETTLE, label=label)


_SHAFT_MOVE_CHORDS = ("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B")
_SHAFT_PROJ_WATCH = ((0x0CCE, 1),)
_SHAFT_BIN_W, _SHAFT_BIN_R = _blocks(_SHAFT_WIDTH, ((76, 34), (75, 32), (75, 30)), 140.0)
# Barrier out along the upper row-30 layer: shoot only its blocks, then the (67, 29) hole.
_SHAFT_BOUT_W1, _SHAFT_BOUT_R1 = _blocks(_SHAFT_WIDTH, ((73, 30), (71, 30), (69, 30), (67, 30)), 65.0)
_SHAFT_BOUT_W2, _SHAFT_BOUT_R2 = _blocks(_SHAFT_WIDTH, ((67, 29),), 260.0)
_SHAFT_PUMP_CHORDS = with_pumps(_SHAFT_MOVE_CHORDS)
_SHAFT_HATCH_WORD = _LEVEL_DATA + 2 * (2 * _SHAFT_WIDTH + 70)
_SHAFT_HATCH_W = ((_SHAFT_HATCH_WORD, 0x1000),)
_SHAFT_HATCH_R = ((_SHAFT_HATCH_WORD, 0x1000, 8, 180.0), (_SHAFT_HATCH_WORD, 0x1000, 0, 260.0))

_SHAFT_FAST_KW: dict[str, Any] = dict(
    room=ROOM_WS_MAIN, goal_grounded=False, chunk=2, extra_frames=6,
    smooth=False, no_damage=True, miss_cost=30.0, footing_quota=0.25,
)
_SHAFT_LOWER_MID_FAST = BeamSpec(
    guide=((1063, 1653), (1096, 1600), (1195, 1520), (1232, 1450),
           (1140, 1380), (1060, 1300), (1062, 1265), (1140, 1205), (1175, 1140), (1062, 1040),
           (1160, 945), (1222, 840), (1120, 745), (1070, 655), (1110, 635)),
    chords=_SHAFT_PUMP_CHORDS, goal_x=(1055, 1235), goal_y=(600, 668), width=400, per_cell=40,
    tube=108.0, speed_weight=5.0, lookahead_segs=2, max_frames=500, max_drop=56,
    **{**_SHAFT_FAST_KW, "extra_frames": 8, "miss_cost": 40.0},
)
_SHAFT_BIN_FAST = BeamSpec(
    guide=((1086, 651), (1180, 595), (1224, 575), (1224, 502)),
    chords=_SHAFT_PUMP_CHORDS + ("U+X", "U+A+X", "U+R+A+X", "r+R+B+X", "r+R+A+X"),
    goal_x=(1180, 1236), goal_y=(480, 514), width=300, per_cell=44, tube=96.0, speed_weight=6.0,
    lookahead_segs=2, max_frames=140, watch=_SHAFT_BIN_W + _SHAFT_PROJ_WATCH, reward=_SHAFT_BIN_R,
    max_drop=72, **_SHAFT_FAST_KW,
)
_SHAFT_BOUT_FAST = BeamSpec(
    guide=((1226, 505), (1150, 492), (1080, 492), (1080, 442)),
    chords=with_pumps(("-", "L", "R", "A", "L+A", "R+A", "L+B", "L+A+B", "L+X", "L+B+X", "L+A+X",
                       "L+A+B+X", "r+L+B+X", "U+X", "U+A+X", "U+L+A+X", "U+L+A+B+X")),
    goal_x=(1055, 1145), goal_y=(405, 455), width=320, per_cell=48, tube=80.0, speed_weight=9.0,
    lookahead_segs=2, max_frames=140, watch=_SHAFT_BOUT_W1 + _SHAFT_BOUT_W2 + _SHAFT_PROJ_WATCH,
    reward=_SHAFT_BOUT_R1 + _SHAFT_BOUT_R2, max_drop=56, **_SHAFT_FAST_KW,
)
_SHAFT_E1_FAST = BeamSpec(
    guide=((1077, 455), (1075, 375), (1075, 285), (1160, 230), (1220, 175), (1205, 102)),
    chords=_SHAFT_PUMP_CHORDS + ("U+X", "U+A+X", "U+R+A+X", "U+L+A+X", "r+L+A+X"),
    goal_x=(1170, 1240), goal_y=(70, 118), width=400, per_cell=44,
    tube=118.0, speed_weight=7.0, max_frames=170, lookahead_segs=2, max_drop=96,
    watch=_SHAFT_HATCH_W + _SHAFT_PROJ_WATCH, reward=_SHAFT_HATCH_R,
    **{**_SHAFT_FAST_KW, "extra_frames": 8},
)
_SHAFT_E2_FAST = BeamSpec(
    guide=((1205, 105), (1176, 70), (1152, 46), (1152, 20)),
    chords=_SHAFT_PUMP_CHORDS + ("U+X", "U+A+X", "U+L+A+X", "U+R+A+X", "U+R+A", "r+L+A+X", "r+R+A+X", "r+A+X"),
    goal="door", goal_x=(1100, 1215), goal_y=(0, 70), width=320, per_cell=44, tube=120.0,
    speed_weight=7.0, max_frames=110, watch=_SHAFT_HATCH_W + _SHAFT_PROJ_WATCH,
    reward=_SHAFT_HATCH_R, max_drop=80, **_SHAFT_FAST_KW,
)
_SHAFT_CLIMB_PRKD_FAST = (_SHAFT_LOWER_MID_FAST, _SHAFT_BIN_FAST, _SHAFT_BOUT_FAST, _SHAFT_E1_FAST, _SHAFT_E2_FAST)


def _attic_facing_right(session: Any) -> bool:
    """R058 Attic predecessor contract: enter facing RIGHT (facing=8) so s6 wakes immediately."""
    env = getattr(session, "env", None)
    return env is not None and (int(env.get_ram()[0x0A1E]) & 0xFF) == 8


def _enter_attic_facing_right(
    session: ControllerSession, top_spec: BeamSpec, label: str,
) -> SuperMetroidState | None:
    """Flip the last 1..8 frames before the Attic ceiling hatch to RIGHT+A for a 0f-cost facing=8 entry."""
    from super_metroid.dev.common import make_search_env

    env = getattr(session, "env", None)
    if env is None:
        return None
    snap = env.em.get_state()
    hits = beam_search(snap, top_spec, keep=6, log=lambda line: print(f"[{label}_f8]{line}", flush=True))
    if not hits:
        return None
    c_ra, c_r, c_idle = chord("R+A"), chord("R"), chord("-")
    same_core = type(env).__name__ == "FastEnv"
    se = env if same_core else make_search_env(skip_dsp=True)
    if not same_core:
        se.reset()
    best: tuple[tuple[int, int, int], list[np.ndarray]] | None = None
    try:
        for hit in hits:
            base = hit.actions
            n_base = len(base)
            for back in (1, 2, 3, 4, 6, 8, 0):
                if back > n_base:
                    continue
                for turn_act in ((c_ra,) if back > 0 else (c_idle,)):
                    se.em.set_state(snap)
                    buf: list[np.ndarray] = []
                    for a in base[: n_base - back]:
                        se.em.set_button_mask(a, 0)
                        se.em.step()
                        buf.append(a)
                    entered = False
                    for _ in range(back + 12):
                        r = se.get_ram()
                        if _attic_u16(r, 0x0998) != 8 or _attic_u16(r, 0x079B) != ROOM_WS_MAIN:
                            entered = True
                            break
                        a = turn_act if back > 0 else c_r
                        se.em.set_button_mask(a, 0)
                        se.em.step()
                        buf.append(a)
                    if not entered:
                        continue
                    for _ in range(_DOOR_SETTLE):
                        r = se.get_ram()
                        if _attic_u16(r, 0x079B) == ROOM_WS_ATTIC and _attic_u16(r, 0x0998) == 8 and int(r[0x0797]) == 0:
                            f8 = 0 if (int(r[0x0A1E]) & 0xFF) == 8 else 1
                            rk = (len(buf) + (12 if f8 else 0), f8, back)
                            if best is None or rk < best[0]:
                                best = (rk, buf)
                            break
                        se.em.set_button_mask(c_idle, 0)
                        se.em.step()
                        buf.append(c_idle)
    finally:
        if same_core:
            env.em.set_state(snap)
            env.data.update_ram()
        else:
            se.close()
    if best is None:
        return None
    (_score, f8, back), acts = best
    tot = len(acts)
    for a in acts:
        session.step(a, f"{label}_4_f8")
    if session.state.room_id != ROOM_WS_ATTIC:
        return None
    print(f"[{label}] Attic ceiling hatch: +{tot}f (facing={'R' if f8 == 0 else 'L'}, turn_back={back}f)", flush=True)
    return session.state


def play_prkd_west_super_to_attic(session: ControllerSession) -> SuperMetroidState:
    """West Super Room door to the Attic hatch: continuous 5-leg chunk=2 climb + facing-RIGHT Attic entry."""
    label = "prkd_shaft_up"
    _enter(session, ROOM_WS_MAIN, label)
    try:
        for idx, spec in enumerate(_SHAFT_CLIMB_PRKD_FAST[:-1]):
            here = (session.state.samus_x, session.state.samus_y)
            play_beam(session, replace(spec, guide=(here, *spec.guide[1:])), label=f"{label}_{idx}")
        here = (session.state.samus_x, session.state.samus_y)
        top_spec = replace(_SHAFT_E2_FAST, guide=(here, *_SHAFT_E2_FAST.guide[1:]))
        turned = _enter_attic_facing_right(session, top_spec, label)
        if turned is not None:
            return turned
        return play_door_leg(
            session, (top_spec,), ROOM_WS_ATTIC, label=f"{label}_4",
            keep=6, settle_frames=_DOOR_SETTLE,
        )
    except TimeoutError as exc:
        print(f"[{label}] fast shaft failed ({exc}); falling back to 5-leg climb", flush=True)
        # Resume from current height using the remaining legs of _SHAFT_CLIMB.
        y = int(session.state.samus_y)
        start_idx = 0 if y > 1270 else (1 if y > 670 else (2 if y > 535 else (3 if y > 295 else 4)))
        play_climb(session, _SHAFT_CLIMB[start_idx:], label=f"{label}_fb")
    return wait_ordinary_room(session, ROOM_WS_ATTIC, settle_frames=_DOOR_SETTLE, label=label)


# ------------------------------------------------------- Main Shaft (PRKD, no Wave)
# PRKD reaches the ship without Wave, so its shots cannot open the pit columns through
# the walls. One Power Bomb opens all of it, as in the reference run: its blast opens
# every pit block when it goes off at y <= 1888 anywhere from x 1080 to 1240 (probed
# 2026-12-03), and from the floor (y 1993) only the two lowest. Samus jumps, morphs and
# lays it in the air, then climbs the right column while the fuse burns.
_PB_COUNT = 0x09CE
_PB_SELECTED = 3
_PB_MAX_Y = 1885  # 3px under the probed limit
_POSE_AIR_BALL = frozenset({0x31, 0x32})


def _lay_trial(session, lead: int, rise: int, drift: tuple[str, ...], *, dir0: tuple[str, ...] = ("LEFT",), select_pb: bool = False, max_after: int = 36, limit: int = 999):
    """Run ``lead`` frames, jump ``rise`` frames, tap Down twice, tap X until a lay."""
    stock = session.state.power_bombs
    plan: list[tuple[str, ...]] = [dir0] * lead + [(*dir0, "A")] * rise + [("DOWN", "A", *drift), ("A", *drift), ("A", *drift), ("DOWN", "A", *drift)]
    for idx, buttons in enumerate(plan):
        if session.frame >= limit: return None
        if select_pb and session.state.selected_item != _PB_SELECTED and (idx & 1) == 0: buttons = (*buttons, "SELECT")
        hold(session, 1, *buttons, reason="prkd_shaft_pb_lay")
    for frame in range(max_after):
        if session.frame >= limit: return None
        st = session.state
        extra = ("SELECT",) if (select_pb and st.selected_item != _PB_SELECTED and (frame & 1) == 0) else ()
        btns = ("A", "X", *drift, *extra) if (st.pose in _POSE_AIR_BALL and st.selected_item == _PB_SELECTED and (frame & 1) == 0) else ("A", *drift, *extra)
        hold(session, 1, *btns, reason="prkd_shaft_pb_lay")
        if session.state.power_bombs < stock: return session.frame, session.state.samus_x, session.state.samus_y
    return None


def _lay_probe_fast(env: Any, lead: int, rise: int, drift: tuple[str, ...], dir0: tuple[str, ...], limit: int) -> tuple[int, int, int] | None:
    """Direct-RAM fast probe of ``_lay_trial`` (~100x faster than RolloutSession)."""
    stock, plan_len = _attic_u16(env.get_ram(), _PB_COUNT), lead + rise + 4
    for f in range(min(limit, plan_len + 36)):
        r = env.get_ram(); sel = int(r[0x09D2])
        if f < lead: btns = dir0
        elif f < lead + rise: btns = (*dir0, "A")
        elif f == lead + rise or f == lead + rise + 3: btns = ("DOWN", "A", *drift)
        elif f < plan_len: btns = ("A", *drift)
        else: btns = ("A", "X", *drift) if (_attic_u16(r, 0x0A1C) in _POSE_AIR_BALL and sel == _PB_SELECTED and ((f - plan_len) & 1) == 0) else ("A", *drift)
        if sel != _PB_SELECTED and (f & 1) == 0: btns = (*btns, "SELECT")
        env.em.set_button_mask(_attic_act(*btns), 0); env.em.step(); r2 = env.get_ram()
        if _attic_u16(r2, _PB_COUNT) < stock: return f + 1, _attic_u16(r2, 0x0AF6), _attic_u16(r2, 0x0AFA)
    return None


def _lay_shaft_power_bomb(session: ControllerSession, label: str) -> None:
    """Direct-RAM search for the fastest mid-air Power Bomb at y <= 1885."""
    from super_metroid.dev import common

    for k in range(36):
        st = session.state
        if st.vertical_direction == 0 and st.velocity_y == 0: break
        hold(session, 1, *(("LEFT", "SELECT") if (st.selected_item != _PB_SELECTED and (k & 1) == 0) else ("LEFT",)), reason=f"{label}_land")
    env, start, same_core, search_env, best = session.env, session.env.em.get_state(), type(session.env).__name__ == "FastEnv", None, None
    try:
        if same_core: probe_env = env
        else: search_env = common.make_search_env(skip_dsp=True); probe_env = search_env
    except Exception:
        probe_env = env
    try:
        def try_one(dir0, lead, rise, drift, lim):
            nonlocal best
            probe_env.em.set_state(start)
            hit = _lay_probe_fast(probe_env, lead, rise, drift, dir0, limit=lim)
            if hit and hit[2] <= _PB_MAX_Y:
                key = (hit[0] - max(0, min(hit[1], 1210) - 1140) // 14, hit[0])
                if best is None or key < best[0]: best = (key, hit[0], dir0, lead, rise, drift, hit[1], hit[2])

        for dir0 in (("LEFT",), ("RIGHT",)):
            for lead in (0, 1, 2, 4):
                for rise in range(20, 34, 2):
                    if best is not None and lead + rise + 4 >= best[1] + 2: continue
                    for drift in ((), ("RIGHT",)): try_one(dir0, lead, rise, drift, best[1] + 2 if best else 58)
        if best is not None:
            _, _, bdir, blead, brise, _, _, _ = best
            for lead in range(max(0, blead - 1), blead + 2):
                for rise in range(max(12, brise - 2), min(35, brise + 3)):
                    for drift in ((), ("RIGHT",), ("LEFT",)): try_one(bdir, lead, rise, drift, best[1] + 2)
        if best is None:
            for lead in range(0, 10, 2):
                for rise in range(10, 34, 2):
                    for drift in ((), ("RIGHT",), ("LEFT",)): try_one(("LEFT",), lead, rise, drift, 66)
    finally:
        if search_env is not None: search_env.close()
        if probe_env is env: env.em.set_state(start); env.data.update_ram()
    if best is None: raise RuntimeError(f"{label}: no mid-air Power Bomb at y <= {_PB_MAX_Y}: {session.state}")
    _sc, frames, dir0, lead, rise, drift, x, y = best
    hit = _lay_trial(session, lead, rise, drift, dir0=dir0, select_pb=True)
    if hit is None or hit[2] > _PB_MAX_Y: raise RuntimeError(f"{label}: the searched lay did not replay: {hit}")
    print(f"[{label}] Power Bomb laid at ({x},{y}) after {frames}f (dir {dir0 or 'none'}, lead {lead}, rise {rise}, drift {drift or 'none'})", flush=True)


_PIT_COL67_TOP = _LEVEL_DATA + 2 * (106 * _SHAFT_WIDTH + 67)
_SHAFT_PIT_CLIMB = (
    (4, "R"), (2, "L+A"), (6, "-"), (2, "R+X"), (2, "D+L+A"), (8, "R"), (2, "R+X"), (2, "B+R+A"),
    (2, "R+A"), (4, "A"), (2, "D+A"), (14, "A"), (2, "U"), (6, "-"), (2, "L+X"), (4, "L+A"), (6, "A"),
    (2, "D+A"), (2, "L+A"), (2, "U+A+X"), (2, "D+A"), (2, "D+L+A"), (2, "-"), (2, "B+L+X"),
    (6, "B+L"), (2, "B+L+A"), (2, "U+A+X"), (2, "D+A"), (4, "A"), (2, "D+A"),
)
_SHAFT_WEST_EXIT = ((2, "B+L"), (2, "L+A"), (4, "B+L"), (2, "U"), (10, "L+A"), (2, "L+A+X"), (12, "L+A"), (19, "B+L"))
SHAFT_PB_PIT = BeamSpec(
    room=ROOM_WS_MAIN, guide=((1210, 1860), (1225, 1830), (1222, 1795), (1200, 1765), (1185, 1752), (1140, 1752)),
    chords=_PIT_CHORDS, goal_x=(1110, 1172), goal_y=(1744, 1763), chunk=2, width=260, per_cell=60, tube=64.0,
    max_frames=400, watch=_PIT_WATCH, reward=_PIT_OPEN, goal_words=_PIT_EXIT_OPEN, smooth=True,
)
SHAFT_WEST_DOOR = BeamSpec(
    room=ROOM_WS_MAIN, guide=((1140, 1752), (1100, 1752), (1092, 1725), (1090, 1690), (1060, 1675), (1030, 1675)),
    chords=_PIT_CHORDS + ("L+A+X", "r+L+A+X"), goal="door", goal_x=(1000, 1052), goal_y=(1620, 1700),
    chunk=2, width=240, per_cell=50, tube=56.0, max_frames=300, smooth=True,
)


def _play_shaft_west_fast(session: ControllerSession, label: str) -> SuperMetroidState | None:
    """Shoot right shaft during PB fuse, hold L+B through blast, exit West Super door (~430-441f)."""
    from super_metroid.dev.common import make_search_env

    env = getattr(session, "env", None)
    if env is None: return None
    snap, t1, t2 = env.em.get_state(), _runs_tape(_SHAFT_PIT_CLIMB), _runs_tape(_SHAFT_WEST_EXIT)
    c_r, c_lb, c_idle = chord("R"), chord("L+B"), chord("-")
    same_core = type(env).__name__ == "FastEnv"
    se = env if same_core else make_search_env(skip_dsp=True)
    if not same_core: se.reset()
    best = None
    try:
        for lag in (0, 1, -1, 2):
            tl = (np.vstack([t1[:70], np.repeat(t1[70:71], lag, axis=0), t1[70:]]) if lag > 0
                  else (np.vstack([t1[:70 + lag], t1[70:]]) if lag < 0 else t1))
            sp = 86 + lag
            for off1 in range(-3, 4):
                for pad in range(-2, 7):
                    se.em.set_state(snap); buf: list[np.ndarray] = []
                    head = np.vstack([np.repeat(c_r[None], -off1, axis=0), tl[:sp]]) if off1 < 0 else tl[off1:sp]
                    mid = np.repeat(c_lb[None], pad, axis=0) if pad > 0 else np.zeros((0, 12), dtype=np.int8)
                    for a in np.vstack([head[: len(head) + min(0, pad)], mid, tl[sp:]]):
                        se.em.set_button_mask(a, 0); se.em.step(); buf.append(a)
                    ok = False
                    for _ in range(110):
                        r = se.get_ram()
                        if _attic_u16(r, 0x0AFA) > 1765: break
                        if (read_wram_u16(se, _PIT_COL67_TOP) >> 12) == 0 and _attic_u16(r, 0x0AF6) <= 1102: ok = True; break
                        se.em.set_button_mask(c_lb, 0); se.em.step(); buf.append(c_lb)
                    if not ok: continue
                    entered = False
                    for a in t2:
                        se.em.set_button_mask(a, 0); se.em.step(); buf.append(a); r = se.get_ram()
                        if _attic_u16(r, 0x0998) != 8 or _attic_u16(r, 0x079B) != ROOM_WS_MAIN: entered = True; break
                    if not entered: continue
                    for _ in range(_DOOR_SETTLE):
                        se.em.set_button_mask(c_idle, 0); se.em.step(); buf.append(c_idle); r = se.get_ram()
                        if _attic_u16(r, 0x079B) == ROOM_WS_WEST_SUPER and _attic_u16(r, 0x0998) == 8 and int(r[0x0797]) == 0:
                            if best is None or len(buf) < best[0]: best = (len(buf), off1, pad, buf)
                            break
            if best is not None:
                break
    finally:
        if same_core: env.em.set_state(snap); env.data.update_ram()
        else: se.close()
    if best is None: return None
    n_f, off1, pad, acts = best
    for a in acts: session.step(a, f"{label}_fast")
    if session.state.room_id != ROOM_WS_WEST_SUPER: raise RuntimeError(f"{label}: fast shaft replay left plan: {session.state}")
    print(f"[{label}] fuse-climb exit: +{n_f}f (off={off1:+d}, pad={pad:+d})", flush=True)
    return session.state


def play_prkd_main_to_west_super(session: ControllerSession) -> SuperMetroidState:
    """Floor hatch to the West Super Room door on one mid-air Power Bomb (PRKD, no Wave)."""
    label = "prkd_shaft_west"
    _enter(session, ROOM_WS_MAIN, label)
    if session.state.power_bombs < 1:
        raise RuntimeError(f"{label}: the pit needs a Power Bomb: {session.state}")
    _lay_shaft_power_bomb(session, label)
    hold(session, 1, "Y", reason=f"{label}_item_cancel")  # X in the tunnel must not lay the last one
    fast = _play_shaft_west_fast(session, label)
    if fast is not None: return fast
    here = (session.state.samus_x, session.state.samus_y)
    play_beam(session, replace(SHAFT_PB_PIT, guide=(here, *SHAFT_PB_PIT.guide)), label=f"{label}_pit")
    return _through_door(session, SHAFT_WEST_DOOR, ROOM_WS_WEST_SUPER, label)


# ------------------------------------------------------- West Super Room (PRKD)
# One screen: the pack sits on a ledge at the left wall (block 2,7), the door is on
# the right (column 15). The pack raises Super capacity by five on contact.
_MAX_SUPERS = 0x09CC
_GAME_CLOCK = 0x09DA  # stands still while the message box is up
WEST_SUPER_PACK = BeamSpec(
    room=ROOM_WS_WEST_SUPER,
    guide=((216, 108), (170, 125), (110, 120), (60, 118), (40, 118)),
    chords=("-", "L", "L+B", "L+A", "L+B+A", "A", "R", "R+A", "D"),
    goal_x=(0, 255), goal_y=(0, 255),
    chunk=2, width=160, per_cell=30, tube=72.0, max_frames=300, smooth=True,
)
WEST_SUPER_EXIT = BeamSpec(
    room=ROOM_WS_WEST_SUPER,
    guide=((40, 118), (100, 125), (170, 130), (250, 135)),
    chords=("-", "R", "R+B", "R+A", "R+B+A", "A", "L", "R+X"),
    goal="door", goal_x=(225, 262), goal_y=(90, 165),
    chunk=2, width=160, per_cell=30, tube=72.0, max_frames=300, smooth=True,
)


WEST_SUPER_PACK_FAST = replace(
    WEST_SUPER_PACK,
    guide=((216, 108), (195, 138), (145, 130), (95, 118), (56, 118), (40, 118)),
    chords=with_pumps(("-", "L", "L+B", "L+A", "L+B+A", "A", "R", "R+B", "R+A", "D", "D+L", "D+A")),
    chunk=2, width=280, per_cell=44, tube=96.0, speed_weight=10.0, max_frames=130, extra_frames=6,
    smooth=False,
)
WEST_SUPER_EXIT_FAST = replace(
    WEST_SUPER_EXIT,
    guide=((58, 118), (84, 132), (145, 125), (205, 122), (242, 120)),
    chords=with_pumps(("-", "R", "R+B", "R+A", "R+B+A", "A", "L", "R+X", "R+B+X", "R+A+X", "R+B+A+X", "r+R+B+X", "X")),
    chunk=2, width=280, per_cell=44, tube=96.0, speed_weight=10.0, max_frames=130, extra_frames=6,
    smooth=False,
)


def _close_message_box(session: ControllerSession, label: str, *, hold_btns: tuple[str, ...] = ()) -> int:
    """Tap item cancel until the clock runs again; returns the frames it took.

    Y, not A: a held or tapped A would jump the moment the box lets Samus go.
    """
    start = session.frame
    clock = read_wram_u16(session.env, _GAME_CLOCK)
    frozen = 0
    for frame in range(600):
        btns = (*hold_btns, "Y") if frame % 2 == 0 else hold_btns
        hold(session, 1, *btns, reason=f"{label}_message")
        now = read_wram_u16(session.env, _GAME_CLOCK)
        if now == clock:
            frozen += 1
        elif frozen:
            return session.frame - start
        clock = now
    raise TimeoutError(f"{label}: the message box did not close: {session.state}")


def play_prkd_west_super(session: ControllerSession) -> SuperMetroidState:
    """Take the five Supers on the left ledge and go back out to the Main Shaft."""
    label = "prkd_west_super"
    _enter(session, ROOM_WS_WEST_SUPER, label)
    capacity = read_wram_u16(session.env, _MAX_SUPERS)
    pack_fast = replace(WEST_SUPER_PACK_FAST, goal_words=((_MAX_SUPERS, 1, capacity + 5),))
    try:
        play_beam(session, pack_fast, label=f"{label}_pack_fast")
    except TimeoutError:
        pack = replace(WEST_SUPER_PACK, goal_words=((_MAX_SUPERS, 1, capacity + 5),))
        play_beam(session, pack, label=f"{label}_pack")
    print(f"[{label}] forced wait: message box {_close_message_box(session, label, hold_btns=('RIGHT', 'B'))}f", flush=True)
    here = (session.state.samus_x, session.state.samus_y)
    try:
        exit_fast = replace(WEST_SUPER_EXIT_FAST, guide=(here, *WEST_SUPER_EXIT_FAST.guide[1:]))
        return play_door_leg(session, (exit_fast,), ROOM_WS_MAIN, label=f"{label}_exit_fast", settle_frames=_DOOR_SETTLE)
    except TimeoutError:
        exit_spec = replace(WEST_SUPER_EXIT, guide=(here, *WEST_SUPER_EXIT.guide[1:]))
        return _through_door(session, exit_spec, ROOM_WS_MAIN, label)


# ------------------------------------------------------- Attic
# The left door is gray until every Kihunter and Atomic is dead; Coverns do not count.
# Reserve: the Red Tower descent downstream asks for five Missiles, and the way back
# there spends two Power Bombs. One Super stays too: the replayed rows back press
# Select a fixed number of times, so an empty weapon slot lands them on the wrong
# item (no Power Bomb in the Kihunter Room).
ATTIC_CLEAR = ClearSpec(
    room=ROOM_WS_ATTIC, targets=(0xEB3F, 0xE9FF), exit_x=0, reserve=(5, 1, 2), keep=(0, 1, 0),
)


# PRKD reaches the Bowling Alley spikes without a suit, where each hit costs 60 and the
# grab takes two: lose no energy here. Its downstream rooms need 5 Missiles (Business
# Center red door at R79), >= 8 Supers (auto-skips R100 Bat Cave farm + feeds R122 Ridley),
# and >= 4 Power Bombs.
ATTIC_CLEAR_PRKD = replace(ATTIC_CLEAR, reserve=(5, 1, 1), keep=(5, 1, 1))

_ATTIC_TARGETS = (0xEB3F, 0xE9FF)
_ATTIC_SLOTS = (0, 2, 4, 6, 7, 8, 9, 10)
_ATTIC_N_MACROS = 17
_ATTIC_ACT_CACHE: dict[tuple[str, ...], Any] = {}


def _attic_act(*btns: str) -> Any:
    a = _ATTIC_ACT_CACHE.get(btns)
    if a is None:
        a = snes_action(*btns)
        _ATTIC_ACT_CACHE[btns] = a
    return a


def _attic_u16(r: Any, addr: int) -> int:
    return int(r[addr]) | (int(r[addr + 1]) << 8)


def _attic_obs(env: Any) -> dict[str, Any]:
    r = env.get_ram()
    foes = {}
    for slot in _ATTIC_SLOTS:
        b = 0x0F78 + 0x40 * slot
        hp = _attic_u16(r, b + 0x14) if _attic_u16(r, b) in _ATTIC_TARGETS else 0
        foes[slot] = (hp, _attic_u16(r, b + 2), _attic_u16(r, b + 6))
    return {
        "x": _attic_u16(r, 0x0AF6), "y": _attic_u16(r, 0x0AFA),
        "vd": int(r[0x0B36]), "mv": int(r[0x0A1F]), "mx": _attic_u16(r, 0x0B46),
        "gs": _attic_u16(r, 0x0998), "room": _attic_u16(r, 0x079B),
        "E": _attic_u16(r, 0x09C2), "M": _attic_u16(r, 0x09C6),
        "S": _attic_u16(r, 0x09CA), "PB": _attic_u16(r, 0x09CE),
        "sel": int(r[0x09D2]), "chg": _attic_u16(r, 0x0CD0),
        "killed": _attic_u16(r, 0x0E50), "need": _attic_u16(r, 0x0E52),
        "foes": foes, "drops": tuple(live_drops(r, include_enemy_drops=True)),
    }


def _attic_pick_target(r: Any, sx: int, sy: int, slots: tuple[int, ...]) -> tuple[int, int, int, int] | None:
    best = None
    for slot in slots:
        b = 0x0F78 + 0x40 * slot
        if _attic_u16(r, b) not in _ATTIC_TARGETS:
            continue
        hp = _attic_u16(r, b + 0x14)
        if hp <= 0:
            continue
        ex, ey = _attic_u16(r, b + 2), _attic_u16(r, b + 6)
        d = abs(ex - sx) + abs(ey - sy)
        if best is None or d < best[0]:
            best = (d, ex, ey, hp)
    return best


def _attic_aim(sx: int, sy: int, ex: int, ey: int) -> tuple[str | None, str]:
    dx, dy = ex - sx, (sy - 14) - ey
    tdir = "LEFT" if dx < 0 else "RIGHT"
    if abs(dy) <= 18:
        return "H", tdir
    if dy > 10 and abs(dx) <= 16:
        return "UP", tdir
    if dy > 14 and abs(abs(dx) - dy) <= 16:
        return "DIAG", tdir
    if dy < -18 and abs(abs(dx) - abs(dy)) <= 18:
        return "DOWN_DIAG", tdir
    cands = [ex] + ([ex - dy, ex + dy] if dy > 14 else [])
    tx = max(48, min(1520, min(cands, key=lambda cx: abs(cx - sx))))
    return None, ("LEFT" if tx < sx else "RIGHT")


_AIM_BTN: dict[str, tuple[str, ...]] = {
    "UP": ("UP",), "DIAG": ("R",), "DOWN_DIAG": ("L",), "H": (),
}


def _sel_pulse(sel: int, want: int, k: int) -> tuple[str, ...]:
    if sel == want or (k & 1):
        return ()
    return ("Y",) if sel > want else ("SELECT",)


def _attic_run_macro(
    env: Any,
    mid: int,
    n_frames: int,
    *,
    aim_slots: tuple[int, ...],
    keep_m: int,
    keep_s: int,
    keep_pb: int,
    exit_e: int,
) -> tuple[list[tuple[str, ...]], int | None, dict[str, Any]]:
    seq: list[tuple[str, ...]] = []
    prev_x = False
    hit: int | None = None
    prev_hp = _attic_u16(env.get_ram(), 0x09C2)
    for k in range(n_frames):
        r = env.get_ram()
        gs, hp = _attic_u16(r, 0x0998), _attic_u16(r, 0x09C2)
        if gs != 8 or hp < prev_hp or hp <= 0:
            hit = k if (gs in (9, 11) and hp >= prev_hp and hp > 0) else -1
            break
        prev_hp = hp
        sx, sy = _attic_u16(r, 0x0AF6), _attic_u16(r, 0x0AFA)
        face_l = (_attic_u16(r, 0x0A1E) & 0xFF) == 4
        vd, mv = int(r[0x0B36]), int(r[0x0A1F])
        sel, chg, cd = int(r[0x09D2]), _attic_u16(r, 0x0CD0), _attic_u16(r, 0x0CCC)
        m_cnt, s_cnt, pb_cnt = _attic_u16(r, 0x09C6), _attic_u16(r, 0x09CA), _attic_u16(r, 0x09CE)
        nf = _attic_pick_target(r, sx, sy, aim_slots)
        pump = ("L",) if (vd == 0 and (k & 1)) else ()
        can_fire = cd == 0 and not prev_x
        run_l = ("LEFT", "B", "Y") + pump if sel != 0 else ("LEFT", "B") + pump
        btns: tuple[str, ...] = ()

        if mid in (0, 1):  # Arm-pump sprint LEFT/RIGHT + jump/door shot near west door
            d = "LEFT" if mid == 0 else "RIGHT"
            if sel != 0:
                btns = (d, "B", "Y") + pump
            elif mid == 0 and sx <= 200:
                ja = ("A",) if (sx <= 110 and sy > 142 and vd != 2) else ()
                fx = ("X",) if can_fire else ()
                btns = (d, "B") + ja + fx + (() if (ja or fx) else pump)
            else:
                btns = (d, "B") + pump
        elif mid in (2, 3):  # Arm-pump sprint LEFT/RIGHT + hold Charge
            d = "LEFT" if mid == 2 else "RIGHT"
            ok_f = ((d == "LEFT") == face_l) and mv != 16
            btns = (d, "B", "Y") + pump if sel != 0 else ((d, "B", "X") + pump if ok_f else (d, "B") + pump)
        elif mid in (4, 5, 6, 7):  # Spin-jump LEFT/RIGHT (4/5 full-speed, 6/7 tight high arc)
            d = "LEFT" if (mid & 1) == 0 else "RIGHT"
            b_hold = ("B",) if mid < 6 else ()
            ok_f = ((d == "LEFT") == face_l) and mv != 16
            if sel != 0:
                btns = (d,) + b_hold + ("Y",)
            elif vd == 0:
                btns = (d,) + b_hold if not ok_f else ((d,) + b_hold + (("A", "X") if mv == 1 else ("X",)))
            else:
                btns = (d,) + b_hold + (("A", "X") if vd == 1 else ("X",))
        elif mid == 8:  # Smart Pseudo-Screw intercept toward nearest target
            if sel != 0:
                btns = ("Y",)
            elif nf is None:
                btns = ("LEFT", "B", "X") + pump if (face_l and mv != 16) else ("LEFT", "B") + pump
            else:
                _, ex, _, _ = nf
                tdir = "LEFT" if ex < sx else "RIGHT"
                ok_f = ((tdir == "LEFT") == face_l) and mv != 16
                adx = abs(ex - sx)
                if chg >= 60 and (vd != 0 or (adx <= 108 and ok_f and mv == 1)):
                    if vd in (0, 1):
                        btns = (tdir, "B", "A", "X") if adx > (48 if vd == 0 else 40) else (tdir, "A", "X")
                    else:
                        btns = (tdir, "X")
                else:
                    btns = (tdir, "B", "X") + pump if ok_f else (tdir, "B") + pump
        elif mid == 9:  # Auto-align + rapid Power Beam (preserves >42f charge vs >60 HP foes)
            if sel != 0:
                btns = ("Y",)
            elif nf is None:
                btns = ("LEFT", "B") + pump
            else:
                _, ex, ey, fhp = nf
                aim, tdir = _attic_aim(sx, sy, ex, ey)
                if chg >= 42 and fhp > 60:
                    ok_f = ((tdir == "LEFT") == face_l) and mv != 16
                    btns = (tdir, "B", "X") + pump if ok_f else (tdir, "B") + pump
                elif aim is None:
                    btns = (tdir, "B") + pump
                elif aim != "UP" and ((tdir == "LEFT") != face_l):
                    btns = (tdir,)
                else:
                    btns = _AIM_BTN[aim] + (("X",) if (chg < 60 and can_fire) else ())
        elif mid == 10:  # Jump + auto-align rapid Power Beam
            if sel != 0:
                btns = ("Y",)
            elif nf is None:
                btns = ("LEFT", "B", "A")
            else:
                _, ex, ey, fhp = nf
                aim, tdir = _attic_aim(sx, sy, ex, ey)
                ja = ("A",) if vd != 2 else ()
                if aim is None:
                    btns = (tdir, "B") + ja
                elif aim != "UP" and ((tdir == "LEFT") != face_l):
                    btns = (tdir,) + ja
                elif chg >= 60 and fhp <= 60:
                    btns = _AIM_BTN[aim] + (("A",) if vd == 1 else ())
                else:
                    btns = _AIM_BTN[aim] + ja + (("X",) if can_fire else ())
        elif mid in (11, 12):  # Auto-align + fire Super (11) or Missile (12)
            want_w = 2 if mid == 11 else 1
            has_ammo = (s_cnt > keep_s) if mid == 11 else (m_cnt > keep_m)
            if not has_ammo or nf is None:
                btns = run_l
            else:
                aim, tdir = _attic_aim(sx, sy, nf[1], nf[2])
                sb = _sel_pulse(sel, want_w, k)
                if aim is None:
                    btns = (tdir, "B") + sb
                elif aim != "UP" and ((tdir == "LEFT") != face_l):
                    btns = (tdir,) + sb
                elif sel != want_w:
                    btns = sb
                else:
                    btns = _AIM_BTN[aim] + (("X",) if can_fire else ())
        elif mid == 13:  # Grab nearest needed drop (E/M/S/PB) while arm-pumping + charging
            drops = live_drops(r, include_enemy_drops=True)
            need_k = {i for i, need in enumerate((hp < exit_e, m_cnt < keep_m, s_cnt < keep_s, pb_cnt < keep_pb)) if need}
            want_d = [d for d in drops if d[0] in (need_k or {0, 1, 2, 3})]
            if want_d:
                _, dx, dy = min(want_d, key=lambda d: abs(d[1] - sx) + abs(d[2] - sy))
                ddir = ("LEFT",) if dx < sx - 6 else (("RIGHT",) if dx > sx + 6 else ())
                ok_f = (not ddir) or ((ddir[0] == "LEFT") == face_l and mv != 16)
                btns = ddir + (("B",) if (ddir and vd == 0) else ()) + (("A",) if (dy < sy - 16 and vd != 2) else ()) + (("X",) if (sel == 0 and ok_f) else ())
            else:
                btns = ("LEFT", "B", "X") + pump if (sel == 0 and face_l and mv != 16) else run_l
        elif mid == 14:  # Jump + Super toward target
            if s_cnt > keep_s and nf is not None:
                aim, tdir = _attic_aim(sx, sy, nf[1], nf[2])
                sb = _sel_pulse(sel, 2, k)
                am = _AIM_BTN[aim] if aim in ("UP", "DIAG") else ()
                ja = ("A",) if vd != 2 else ()
                if aim is None or (aim != "UP" and ((tdir == "LEFT") != face_l)):
                    btns = (tdir, "B") + ja + sb
                elif sel != 2:
                    btns = am + ja + sb
                else:
                    btns = am + ja + (("X",) if can_fire else ())
            else:
                btns = run_l
        else:  # mid in (15, 16): run-and-shoot Super (15) or Missile (16) while sprinting toward target
            want_w = 2 if mid == 15 else 1
            has_ammo = (s_cnt > keep_s) if mid == 15 else (m_cnt > keep_m)
            if not has_ammo or nf is None:
                btns = ("LEFT", "B", "A", "Y") if sel != 0 else (("LEFT", "B", "A", "X") if can_fire else ("LEFT", "B", "A"))
            else:
                aim, tdir = _attic_aim(sx, sy, nf[1], nf[2])
                sb = _sel_pulse(sel, want_w, k)
                if aim is None:
                    btns = (tdir, "B") + sb
                elif aim == "UP":
                    btns = ("UP", "X") if (can_fire and sel == want_w) else ("UP",) + sb
                elif (tdir == "LEFT") != face_l or sel != want_w:
                    btns = (tdir, "B") + sb
                else:
                    btns = (tdir, "B") + _AIM_BTN[aim] + (("X",) if can_fire else ())

        prev_x = "X" in btns
        env.em.set_button_mask(_attic_act(*btns), 0)
        env.em.step()
        seq.append(btns)
        r2 = env.get_ram()
        gs2, hp2 = _attic_u16(r2, 0x0998), _attic_u16(r2, 0x09C2)
        if gs2 != 8 or hp2 < prev_hp or hp2 <= 0:
            hit = (k + 1) if (gs2 in (9, 11) and hp2 >= prev_hp and hp2 > 0) else -1
            break
        prev_hp = hp2
    return seq, hit, _attic_obs(env)


def _attic_expand_slot(
    task: tuple[int, int, int | None, int, tuple[int, ...], int, int, int, int, str, int],
) -> tuple[int, list[tuple[int, int | None, dict[str, Any]]]]:
    i, src_slot, last_mid, chunk, kill_slots, keep_m, keep_s, keep_pb, exit_e, slots_path, dst_slot = task
    env = worker_env()
    slots = StateSlots.attach(slots_path)
    if last_mid is None:
        slots.copy(src_slot, dst_slot)
    else:
        slots.load(env, src_slot)
        _attic_run_macro(env, last_mid, chunk, aim_slots=kill_slots, keep_m=keep_m, keep_s=keep_s, keep_pb=keep_pb, exit_e=exit_e)
        slots.save(env, dst_slot)
    children = []
    for mid in range(_ATTIC_N_MACROS):
        slots.load(env, dst_slot)
        _, hit, obs = _attic_run_macro(env, mid, chunk, aim_slots=kill_slots, keep_m=keep_m, keep_s=keep_s, keep_pb=keep_pb, exit_e=exit_e)
        if hit != -1:
            children.append((mid, hit, obs))
    return i, children


def _attic_make_env(rom_path: str | None) -> Any:
    from super_metroid.dev import common
    return common.make_search_env(skip_dsp=True, **({"rom_path": rom_path} if rom_path else {}))


def _attic_search_leg(
    env: Any,
    *,
    kill_slots: tuple[int, ...],
    exit_door: bool,
    keep_m: int,
    keep_s: int,
    keep_pb: int,
    min_e: int,
    exit_e: int,
    exit_s: int | None = None,
    want_pb: int = 0,
    chunk: int = 5,
    width: int = 84,
    max_frames: int = 320,
    prefer_west: bool = True,
    label: str = "prkd_attic",
) -> list[tuple[str, ...]]:
    from super_metroid.dev.common import rollout_jobs, state_backend

    req_s = keep_s if exit_s is None else exit_s
    pb_goal = max(keep_pb, want_pb)
    start = env.em.get_state()
    start_obs = _attic_obs(env)
    if (
        not exit_door
        and all(start_obs["foes"][s][0] == 0 for s in kill_slots)
        and start_obs["E"] >= min_e
        and start_obs["S"] >= req_s
    ):
        return []
    backend = state_backend(start)
    rom_path = str(getattr(env, "rom_path", "") or "") or None
    n_jobs = max(1, min(6, rollout_jobs(backend, 6)))
    slots = StateSlots.create(len(start), max(2, width))
    pool, owned = get_pool((backend, True, rom_path), n_jobs, functools.partial(_attic_make_env, rom_path))
    best_win: tuple[tuple[int, int, int, int], tuple[int, ...], dict[str, Any]] | None = None
    first_win: int | None = None
    try:
        root = slots.put(0, start)
        frontier: list[tuple[int, int | None, tuple[int, ...]]] = [(root, None, ())]
        for step_idx in range(1, max_frames // chunk + 1):
            bank = step_idx % 2
            batch = [
                (i, n[0], n[1], chunk, kill_slots, keep_m, keep_s, keep_pb, exit_e, slots.path, slots.slot(bank, i))
                for i, n in enumerate(frontier)
            ]
            results = pool.map(_attic_expand_slot, batch, chunksize=1)
            cands = []
            for i, children in results:
                path = frontier[i][2]
                state_slot = slots.slot(bank, i)
                for mid, hit, obs in children:
                    new_path = path + (mid,)
                    alive_k = {s: obs["foes"][s] for s in kill_slots if obs["foes"][s][0] > 0}
                    if exit_door:
                        if hit is not None and hit > 0:
                            if (
                                obs["room"] == ROOM_WS_ATTIC and obs["x"] <= 64
                                and obs["killed"] >= obs["need"] and obs["E"] >= exit_e
                                and obs["M"] >= keep_m and obs["S"] >= req_s and obs["PB"] >= keep_pb
                            ):
                                rk = ((step_idx - 1) * chunk + hit - min(obs["mx"], 2) * 4, -obs["PB"], -obs["E"], -obs["S"])
                                if best_win is None or rk < best_win[0]:
                                    best_win = (rk, new_path, obs)
                                if first_win is None:
                                    first_win = step_idx
                            continue
                    else:
                        if hit is not None or obs["room"] != ROOM_WS_ATTIC:
                            continue
                        if not alive_k and obs["E"] >= min_e and obs["S"] >= req_s:
                            x_term = (obs["x"] // 4) if prefer_west else 0
                            e_pen = int(max(0, exit_e - obs["E"]) * 1.2)
                            pb_bonus = -30 if (want_pb and obs["PB"] >= want_pb) else 0
                            rk = (step_idx * chunk + x_term + e_pen + pb_bonus - min(obs["chg"], 60) // 6, -obs["PB"], -obs["S"], -obs["E"])
                            if best_win is None or rk < best_win[0]:
                                best_win = (rk, new_path, obs)
                            if first_win is None:
                                first_win = step_idx
                    if obs["room"] != ROOM_WS_ATTIC:
                        continue
                    dealt = sum(start_obs["foes"][s][0] - obs["foes"][s][0] for s in kill_slots)
                    other = sum(start_obs["foes"][s][0] - obs["foes"][s][0] for s in _ATTIC_SLOTS if s not in kill_slots)
                    sx, sy = obs["x"], obs["y"]
                    val = 3.2 * dealt + 1.6 * other + 1200.0 * obs["killed"]
                    val += 18.0 * (min(obs["E"], exit_e) - min(start_obs["E"], exit_e))
                    if obs["E"] >= exit_e:
                        val += 120.0
                    val += 550.0 * (min(obs["PB"], pb_goal) - min(start_obs["PB"], pb_goal))
                    val += 480.0 * (min(obs["S"], req_s) - min(start_obs["S"], req_s))
                    val += 18.0 * max(0, obs["S"] - req_s) + 4.0 * max(0, obs["M"] - keep_m)
                    if obs["sel"] == 0:
                        need_ps = obs["S"] <= keep_s
                        chg_w = (9.5 if need_ps else 3.0) if any(hp > 60 for hp, _, _ in alive_k.values()) else 2.0
                        val += chg_w * min(obs["chg"], 60)
                        if obs["chg"] >= 60 and obs["mv"] == 3 and alive_k:
                            if any(abs(ex - sx) <= 125 and abs(ey - sy) <= 115 for _, ex, ey in alive_k.values()):
                                val += 260.0
                    stocked = obs["E"] >= exit_e and obs["PB"] >= keep_pb and obs["M"] >= keep_m and obs["S"] >= req_s
                    if exit_door and obs["killed"] >= obs["need"] and stocked:
                        sc = val + 25000.0 - 20.0 * sx
                    else:
                        if obs["E"] < exit_e:
                            wd = [abs(dx - sx) + abs(dy - sy) for k, dx, dy in obs["drops"] if k == 0]
                            if wd:
                                val += max(0.0, 180.0 - min(wd)) * 2.5
                        if obs["PB"] < pb_goal:
                            pbd = [abs(dx - sx) + abs(dy - sy) for k, dx, dy in obs["drops"] if k == 3]
                            if pbd:
                                val += max(0.0, 260.0 - min(pbd)) * 4.5
                        if obs["S"] < req_s:
                            sd = [abs(dx - sx) + abs(dy - sy) for k, dx, dy in obs["drops"] if k == 2]
                            if sd:
                                val += max(0.0, 240.0 - min(sd)) * 4.0
                        if alive_k:
                            val -= 1.8 * min(abs(ex - sx) for _, ex, _ in alive_k.values())
                        else:
                            val += (4500.0 if obs["E"] >= min_e else 1500.0) - (2.8 * sx if prefer_west else 0.0)
                        sc = val
                    cands.append((sc, state_slot, mid, new_path, obs))
            if exit_door and first_win is not None and step_idx >= first_win + 2:
                break
            if not exit_door and first_win is not None and step_idx >= first_win + 6:
                break
            if not cands:
                break
            cands.sort(key=lambda c: -c[0])
            dps = sorted(cands, key=lambda c: (sum(c[4]["foes"][s][0] for s in kill_slots), -c[0]))
            chg_q = sorted(cands, key=lambda c: (c[4]["sel"] == 0, min(c[4]["chg"], 60), -sum(c[4]["foes"][s][0] for s in kill_slots), c[0]), reverse=True)
            e_q = sorted(cands, key=lambda c: (min(c[4]["PB"], pb_goal), c[4]["killed"], min(c[4]["E"], exit_e), -sum(c[4]["foes"][s][0] for s in kill_slots), c[0]), reverse=True)
            next_f, seen, buckets = [], set(), {}
            for plist, limit in ((dps, width // 4), (chg_q, width // 2), (e_q, (3 * width) // 4), (cands, width)):
                for sc, state_slot, mid, new_path, obs in plist:
                    if len(next_f) >= limit:
                        break
                    hps = tuple(obs["foes"][s][0] // 50 for s in kill_slots)
                    e_ok = obs["E"] >= exit_e
                    key = (obs["x"] // 12, obs["y"] // 20, e_ok, obs["E"] // 20, obs["S"], obs["M"], obs["PB"], obs["chg"] // 15, hps)
                    if key in seen:
                        continue
                    bkt = (obs["killed"], e_ok, min(obs["PB"], pb_goal), min(obs["E"], exit_e) // 20, obs["chg"] >= 50, obs["x"] // 160)
                    if buckets.get(bkt, 0) >= max(5, width // 5):
                        continue
                    seen.add(key)
                    buckets[bkt] = buckets.get(bkt, 0) + 1
                    next_f.append((state_slot, mid, new_path))
            frontier = next_f
    finally:
        if owned and hasattr(pool, "close"):
            pool.close()
            pool.join()
        slots.close()
    env.em.set_state(start)
    if best_win is None:
        raise TimeoutError(f"{label}: attic leg {kill_slots} no win within {max_frames}f")
    flat: list[tuple[str, ...]] = []
    for mid in best_win[1]:
        seq, _, _ = _attic_run_macro(env, mid, chunk, aim_slots=kill_slots, keep_m=keep_m, keep_s=keep_s, keep_pb=keep_pb, exit_e=exit_e)
        flat.extend(seq)
    env.em.set_state(start)
    return flat


def _attic_pb_volley(env: Any, *, run_in: int, shots: int) -> list[tuple[str, ...]]:
    """Advance a rollout through the right turn, lay and one or two missile pairs."""
    entry = _attic_obs(env)
    if not entry["PB"] or entry["M"] < shots:
        raise TimeoutError("Attic opening lacks ammo")
    seq = []
    for k in range(160):
        r = env.get_ram()
        if _attic_u16(r, 0x09C2) < entry["E"] or _attic_u16(r, 0x0998) != 8:
            raise TimeoutError("unsafe Attic opening")
        sel, mv = int(r[0x09D2]), int(r[0x0A1F])
        pulse = k % 2 == 0
        if _attic_u16(r, 0x09CE) == entry["PB"]:
            if sel != 3:
                btns = ("RIGHT", "B") + (("SELECT",) if pulse else ())
            elif k < run_in:
                btns = ("RIGHT", "B")
            elif mv in (4, 8):
                btns = ("X",)
            else:
                btns = ("DOWN",) if pulse else ()
        else:
            # Stand through both morph and crouch transitions during the PB cooldown.
            spent = entry["M"] - _attic_u16(r, 0x09C6)
            if spent >= shots:
                return seq
            btns = ("UP",) if pulse and mv in (4, 5, 8) else ()
            if spent == 2 and int(r[0x0A1E]) != 4:
                btns = ("LEFT",)
            elif sel != 1:
                btns += ("Y",) if sel else ("SELECT",)
            elif not _attic_u16(r, 0x0CCC):
                btns += ("X",)
        seq.append(btns)
        env.em.set_button_mask(_attic_act(*btns), 0)
        env.em.step()
    raise TimeoutError("Attic PB volley did not finish")


def attic_alternatives(
    env: Any, *, exit_e: int = 1, keep_pb: int = 0, keep_s: int = 1,
) -> Iterator[tuple[str, list[tuple[str, ...]], dict[str, Any]]]:
    """Yield independent R58 trials for downstream replay, restoring before each yield.

    Only the door tests the energy target. The two-shot line lets the beam
    finish the west robot on return. Four shots target both during the blast.
    """
    start = env.em.get_state()
    entry = _attic_obs(env)
    # Missile count, earliest morph, east Super budget, beam width, joint west fight.
    for shots, run_in, budget, width, joint in (
        (2, 0, 2, 48, False), (4, 0, 2, 32, True), (2, 10, 2, 32, False),
        (2, 14, 3, 32, False), (4, 0, 3, 48, False), (0, 0, 3, 104, False),
    ):
        if entry["PB"] - bool(shots) < keep_pb or entry["M"] < shots or entry["S"] < keep_s:
            continue
        label = f"attic shots={shots} run_in={run_in} east_s={budget}"
        try:
            env.em.set_state(start)
            seq = _attic_pb_volley(env, run_in=run_in, shots=shots) if shots else []
            west = [(2, 9)] if joint else [(2,), (9,)]
            legs = [(10, 6, 4), (0, 7), (8,), *west]
            for i, targets in enumerate(legs):
                leg = _attic_search_leg(
                    env, kill_slots=targets, exit_door=i == len(legs) - 1,
                    keep_m=0, keep_s=max(keep_s, entry["S"] - budget - i),
                    keep_pb=keep_pb, min_e=1, exit_e=exit_e, chunk=4,
                    width=width, max_frames=360, prefer_west=i > 0, label=label,
                )
                for btns in leg:
                    env.em.set_button_mask(_attic_act(*btns), 0)
                    env.em.step()
                seq.extend(leg)
            # Door lag varies with the kill and jump. Include it in the tape.
            env.data.update_ram()
            trial = RolloutSession(env)
            settled = wait_ordinary_room(trial, ROOM_WEST_OCEAN, settle_frames=480, label=label)
            if settled.game_state != 8 or settled.door_transition:
                raise TimeoutError("West Ocean did not settle")
            seq.extend([()] * trial.frame)
            out = _attic_obs(env)
        except TimeoutError as exc:
            print(f"[{label}] {exc}", flush=True)
            continue
        finally:
            env.em.set_state(start)
            env.data.update_ram()
        print(f"[{label}] settled {len(seq)}f E{out['E']} M{out['M']} S{out['S']} PB{out['PB']}", flush=True)
        yield label, seq, out


def play_prkd_attic_relaxed(
    session: ControllerSession, *, exit_e: int = R58_ATTIC_RELAXED_EXIT_HP, keep_pb: int = 3,
) -> SuperMetroidState:
    """Opt-in profile for a local race. Use attic_alternatives to chain every exit."""
    _enter(session, ROOM_WS_ATTIC, "attic_relaxed")
    env = _attic_make_env(getattr(session.env, "rom_path", None))
    try:
        if env.em.set_state(session.env.em.get_state()) is False:
            raise RuntimeError("could not restore Attic entry")
        env.data.update_ram()
        trials = attic_alternatives(env, exit_e=exit_e, keep_pb=keep_pb, keep_s=R58_ATTIC_KEEP_S)
        best = min(trials, key=lambda t: (len(t[1]), -t[2]["S"], -t[2]["E"]), default=None)
    finally:
        env.close()
    if best is None:
        raise TimeoutError("no relaxed Attic clear within requested reserves")
    label, seq, _ = best
    for btns in seq:
        hold(session, 1, *btns, reason=label)
    require_room(session, ROOM_WEST_OCEAN, label)
    return session.state


def _east_sweep(s_hi: int, s_mid: int, s_lo: int, s_keep: int, mid_e: int, fin_e: int) -> list[tuple[Any, ...]]:
    leg4_e = min(fin_e, max(mid_e, fin_e - 15))
    return [
        ((10, 6, 4), False, s_hi, s_hi, 0, mid_e, False, 104, 280),
        ((0, 7), False, s_mid, s_mid, 0, mid_e, True, 104, 260),
        ((8,), False, s_lo, s_lo, 0, mid_e, True, 104, 220),
        ((2,), False, s_keep, s_keep, 0, leg4_e, True, 104, 260),
        ((9,), True, s_keep, s_keep, 0, fin_e, True, 104, 280),
    ]


def _eval_attic_settled(
    env: Any, start: bytes, seq: list[tuple[str, ...]], label: str,
) -> tuple[list[tuple[str, ...]], dict[str, Any], bytes] | None:
    """Replay ``seq`` from ``start`` through West Ocean settle, returning settled tape, obs and state."""
    env.em.set_state(start)
    for b in seq:
        env.em.set_button_mask(_attic_act(*b), 0)
        env.em.step()
    env.data.update_ram()
    trial = RolloutSession(env)
    try:
        settled = wait_ordinary_room(trial, ROOM_WEST_OCEAN, settle_frames=480, label=label)
    except (RuntimeError, TimeoutError):
        env.em.set_state(start)
        env.data.update_ram()
        return None
    if settled.game_state != 8 or settled.door_transition:
        env.em.set_state(start)
        env.data.update_ram()
        return None
    full = list(seq) + [()] * trial.frame
    out = _attic_obs(env)
    leave = env.em.get_state()
    env.em.set_state(start)
    env.data.update_ram()
    return full, out, leave


def _collect_prkd_attic_plans(
    env: Any, label: str, *, include_pb_volley: bool = True,
) -> list[tuple[float, str, list[tuple[str, ...]], dict[str, Any], bytes]]:
    """Collect and score competitive Attic clears (no-PB east-first vs PB-volley) on settled frames."""
    from super_metroid.routes.economy import gate_cost

    start = env.em.get_state()
    obs0 = _attic_obs(env)
    e0, m0, s0, pb0 = obs0["E"], obs0["M"], obs0["S"], obs0["PB"]
    hatch_unlocked = bool(env.data.memory.blocks[0x7E0000][0xD8B1] & 0x40)
    res_m = min(5, m0)
    res_pb = min(2 if hatch_unlocked else 4, pb0)
    res_s = min(8, s0) if s0 >= 8 else max(R58_ATTIC_KEEP_S, s0 - 2) if s0 > 1 else s0
    save_s = min(s0, res_s + 1) if s0 >= res_s + 2 else res_s
    exit_e = max(e0, R58_ATTIC_RELAXED_EXIT_HP)
    e_step1, e_step2 = min(exit_e, e0 + 20), min(exit_e, e0 + 40)

    def run_legs(
        leg_defs: list[tuple[Any, ...]], leg_exit_e: int, *,
        chunk: int = 5, keep_m: int = res_m, keep_pb: int = res_pb, want_pb: int = 0,
        pre_seq: list[tuple[str, ...]] = (),
    ) -> list[tuple[str, ...]]:
        env.em.set_state(start)
        full: list[tuple[str, ...]] = list(pre_seq)
        for b in full:
            env.em.set_button_mask(_attic_act(*b), 0)
            env.em.step()
        for entry in leg_defs:
            if len(entry) == 9:
                kslots, is_door, fs, es, km_leg, me, pw, w, mf = entry
            elif len(entry) == 8:
                kslots, is_door, fs, es, me, pw, w, mf = entry
                km_leg = keep_m
            else:
                kslots, is_door, fs, me, pw, w, mf = entry
                es, km_leg = fs, keep_m
            seq = _attic_search_leg(
                env, kill_slots=kslots, exit_door=is_door,
                keep_m=km_leg, keep_s=fs, exit_s=es, keep_pb=keep_pb if is_door else min(keep_pb, res_pb),
                min_e=me, exit_e=leg_exit_e, want_pb=want_pb,
                chunk=chunk, width=w, max_frames=mf, prefer_west=pw, label=label,
            )
            full.extend(seq)
            for b in seq:
                env.em.set_button_mask(_attic_act(*b), 0)
                env.em.step()
        env.em.set_state(start)
        return full

    def score_settled(full_seq: list[tuple[str, ...]], out: dict[str, Any]) -> float:
        gcost = gate_cost(58, (out["E"], out["M"], out["S"], out["PB"]))
        pb_pen = max(0, (2 if hatch_unlocked else 3) - out["PB"]) * 120.0
        s_bonus = 18.0 * min(out["S"], 6) + (14.0 if out["PB"] >= 5 else 0.0)
        return float(len(full_seq)) + gcost + pb_pen - s_bonus

    t0 = time.monotonic()
    safe_e = 165 if hatch_unlocked else R58_ATTIC_LOCKED_SAFE_HP
    mid_e = min(R58_ATTIC_RELAXED_EXIT_HP, max(50, e0))
    want_e = max(e0, safe_e)
    alt_exit_e = max(mid_e, 140)
    wpb = 5 if (pb0 == 4 and not hatch_unlocked) else (3 if pb0 < 3 else 0)

    candidates: list[tuple[float, str, list[tuple[str, ...]], dict[str, Any], bytes]] = []
    seen_sigs: set[tuple[int, int, int, int, int]] = set()

    def record(tag: str, seq: list[tuple[str, ...]]) -> tuple[float, list[tuple[str, ...]], dict[str, Any]] | None:
        res = _eval_attic_settled(env, start, seq, f"{label}_{tag}")
        if res is None:
            return None
        full, out, leave = res
        sc = score_settled(full, out)
        sig = (len(full), out["E"], out["M"], out["S"], out["PB"])
        if sig not in seen_sigs:
            seen_sigs.add(sig)
            candidates.append((sc, tag, full, out, leave))
        return sc, full, out

    # 1. No-PB east-first sweep plans (fast tiers, safe_e then relaxed alt_exit_e).
    east_plans: list[tuple[str, int, int, int, int, int, list[tuple[Any, ...]]]] = []
    if s0 >= 7 and e0 >= 70:
        if s0 >= 10:
            tiers = ((8, 7, 7, 7), (7, 6, 6, 6), (7, 6, 5, 5))
        else:
            t_hi = (max(4, s0 - 2), max(4, s0 - 3), max(4, s0 - 4), max(4, s0 - 5))
            t_mid = (max(3, s0 - 3), max(3, s0 - 4), max(3, s0 - 5), max(3, s0 - 6))
            t_lo = (max(3, s0 - 3), max(2, s0 - 5), max(2, s0 - 6), 2)
            tiers = (t_hi, t_mid, t_lo)
        for idx, (s_hi, s_mid, s_lo, s_keep) in enumerate(tiers):
            east_plans.append((f"east_safe_{idx}", want_e, 4, 0, res_pb, wpb, _east_sweep(s_hi, s_mid, s_lo, s_keep, mid_e, want_e)))
        for idx, (s_hi, s_mid, s_lo, s_keep) in enumerate(tiers):
            east_plans.append((f"east_rel_{idx}", alt_exit_e, 4, 0, res_pb, 0, _east_sweep(s_hi, s_mid, s_lo, s_keep, mid_e, alt_exit_e)))

    have_safe = False
    for tag, leg_exit_e, ch, km, kpb, leg_wpb, leg_defs in east_plans:
        if have_safe and leg_exit_e < safe_e:
            break
        try:
            seq = run_legs(leg_defs, leg_exit_e, chunk=ch, keep_m=km, keep_pb=kpb, want_pb=leg_wpb)
            rec = record(tag, seq)
            if rec is not None and rec[2]["E"] >= safe_e:
                have_safe = True
                if len(rec[1]) <= 915 and rec[2]["S"] >= 4:
                    break
        except TimeoutError as exc:
            print(f"[{label}] {tag} failed (exit_e={leg_exit_e}): {exc}", flush=True)
            env.em.set_state(start)

    # 2. PB-volley variants (_attic_pb_volley + 5-leg _east_sweep) raced on settled frames + gate_cost.
    pb_keep = max(2, pb0 - 1) if hatch_unlocked else max(3, pb0 - 1)
    if include_pb_volley and pb0 >= 3 and pb0 - 1 >= (2 if hatch_unlocked else 3) and s0 >= 5:
        pb_trials = [
            (f"pb_s{shots}_r{run_in}", shots, run_in, min(want_e, 180))
            for shots, run_in in ((2, 0), (4, 0), (2, 10))
            if m0 >= shots
        ]
        for tag, shots, run_in, target_e in pb_trials:
            try:
                env.em.set_state(start)
                pre = _attic_pb_volley(env, run_in=run_in, shots=shots)
                s_hi = max(R58_ATTIC_KEEP_S + 2, s0 - 2)
                s_mid = max(R58_ATTIC_KEEP_S + 1, s0 - 3)
                s_lo = max(R58_ATTIC_KEEP_S, s0 - 4)
                s_keep = max(R58_ATTIC_KEEP_S, s0 - 5)
                leg_defs = [
                    ((10, 6, 4), False, s_hi, s_hi, 0, mid_e, False, 72, 280),
                    ((0, 7), False, s_mid, s_mid, 0, mid_e, True, 72, 260),
                    ((8,), False, s_lo, s_lo, 0, mid_e, True, 72, 220),
                    ((2,), False, s_keep, s_keep, 0, min(target_e, max(mid_e, target_e - 15)), True, 72, 260),
                    ((9,), True, s_keep, s_keep, 0, target_e, True, 80, 280),
                ]
                seq = run_legs(leg_defs, target_e, chunk=4, keep_m=0, keep_pb=pb_keep, want_pb=0, pre_seq=pre)
                rec = record(tag, seq)
                if rec is not None:
                    print(
                        f"[{label}] {tag}: settled {len(rec[1])}f "
                        f"E={rec[2]['E']} M={rec[2]['M']} S={rec[2]['S']} PB={rec[2]['PB']} score={rec[0]:.1f}",
                        flush=True,
                    )
            except TimeoutError as exc:
                print(f"[{label}] {tag} failed: {exc}", flush=True)
                env.em.set_state(start)

    if candidates:
        candidates.sort(key=lambda c: (c[0], len(c[2])))
        best = candidates[0]
        print(
            f"[{label}] Attic race chose {best[1]}: settled {len(best[2])}f "
            f"E={best[3]['E']} M={best[3]['M']} S={best[3]['S']} PB={best[3]['PB']} "
            f"({len(candidates)} lines, {time.monotonic()-t0:.1f}s)",
            flush=True,
        )
        return candidates

    # 3. Fallback chunk=5 sequential plans when east-first & PB-volley both miss.
    exit_e_lo = max(e0, 130)
    plans = [
        ("fb_4leg", exit_e, [((0, 10), False, save_s, e0, False, 64, 165), ((6, 4), False, save_s, e_step1, True, 84, 285),
                             ((7, 8), False, save_s, e_step2, True, 84, 305), ((2, 9), True, res_s, exit_e, True, 96, 360)]),
        ("fb_5leg", exit_e_lo, [((0, 10), False, save_s, e0, False, 64, 180), ((6, 4), False, save_s, e_step1, True, 84, 300),
                                ((7, 8), False, save_s, e_step2, True, 84, 320), ((2,), False, res_s, min(exit_e_lo, e_step2), True, 76, 240),
                                ((9,), True, res_s, exit_e_lo, True, 88, 300)]),
        ("fb_7leg", exit_e_lo, [((0, 10), False, res_s, e0, False, 68, 190), ((6,), False, res_s, e0, False, 72, 220),
                                ((4,), False, res_s, e_step1, True, 76, 260), ((7,), False, res_s, e_step1, True, 76, 260),
                                ((8,), False, res_s, e_step2, True, 76, 260), ((2,), False, res_s, e_step2, True, 76, 260),
                                ((9,), True, res_s, exit_e_lo, True, 88, 320)]),
    ]
    last_err: Exception | None = None
    for tag, leg_exit_e, leg_defs in plans:
        try:
            seq = run_legs(leg_defs, leg_exit_e)
            rec = record(tag, seq)
            if rec is not None:
                print(f"[{label}] fallback {tag} settled in {len(rec[1])}f ({time.monotonic()-t0:.1f}s)", flush=True)
                return candidates
        except TimeoutError as exc:
            print(f"[{label}] {tag} failed (exit_e={leg_exit_e}): {exc}", flush=True)
            last_err = exc
            env.em.set_state(start)
    raise last_err or TimeoutError(f"{label}: fast Attic planner failed")


def _plan_prkd_attic_fast(env: Any, label: str) -> list[tuple[str, ...]]:
    """Fast arm-pump + run-and-shoot Attic clear racing no-PB east-first vs PB-volley."""
    cands = _collect_prkd_attic_plans(env, label, include_pb_volley=True)
    return cands[0][2]


def play_attic_candidates(
    env: Any, *, max_candidates: int = 4,
) -> list[tuple[str, Any, bytes]]:
    """Multi-exit provider for R058 Attic: races no-PB, PB-volley, and relaxed/stocked exits."""
    from super_metroid.routes.skills.race import RecordingRolloutSession

    snap = env.em.get_state()
    env.data.update_ram()
    out: list[tuple[str, Any, bytes]] = []
    seen_ram: set[bytes] = set()
    try:
        cands = _collect_prkd_attic_plans(env, "attic_cands", include_pb_volley=True)
        # Retain fastest overall plus distinct (E>=180, PB, S) resource tiers.
        ordered = sorted(cands, key=lambda c: (len(c[2]), c[0]))
        picked: list[tuple[float, str, list[tuple[str, ...]], dict[str, Any], bytes]] = []
        seen_tiers: set[tuple[bool, int, int]] = set()
        for item in ordered:
            tier = (item[3]["E"] >= R58_ATTIC_LOCKED_SAFE_HP, item[3]["PB"], min(item[3]["S"], 6))
            if not picked or tier not in seen_tiers:
                seen_tiers.add(tier)
                picked.append(item)
            if len(picked) >= max_candidates:
                break
        if len(picked) < max_candidates:
            for item in ordered:
                if item not in picked:
                    picked.append(item)
                if len(picked) >= max_candidates:
                    break
        for _sc, tag, full_seq, obs, leave in picked:
            env.em.set_state(leave)
            env.data.update_ram()
            ram_b = np.asarray(env.get_ram()).tobytes()
            if ram_b in seen_ram:
                continue
            seen_ram.add(ram_b)
            acts = np.asarray([_attic_act(*b) for b in full_seq], dtype=np.int8)
            label = f"attic:{tag}({len(acts)}f,E{obs['E']}/M{obs['M']}/S{obs['S']}/PB{obs['PB']})"
            out.append((label, acts, leave))
    except (RuntimeError, TimeoutError):
        pass
    if not out:
        env.em.set_state(snap)
        env.data.update_ram()
        rec_fb = RecordingRolloutSession(env)
        play_prkd_attic_to_ocean(rec_fb)
        acts_fb = rec_fb.actions_array()
        out.append((f"attic:default({len(acts_fb)}f)", acts_fb, env.em.get_state()))
    env.em.set_state(snap)
    env.data.update_ram()
    return out


def play_prkd_attic_to_ocean(session: ControllerSession) -> SuperMetroidState:
    """Fast zero-damage PRKD Attic clear racing no-PB east-first vs PB-volley to West Ocean."""
    label = "prkd_attic"
    _enter(session, ROOM_WS_ATTIC, label)
    env = getattr(session, "env", None)
    if env is not None:
        try:
            seq = _plan_prkd_attic_fast(env, label)
            for btns in seq:
                hold(session, 1, *btns, reason=label)
            if (
                int(session.state.room_id) == ROOM_WEST_OCEAN
                and int(session.state.game_state) == 8
                and not session.state.door_transition
            ):
                return session.state
            return wait_ordinary_room(session, ROOM_WEST_OCEAN, settle_frames=_DOOR_SETTLE, label=label)
        except TimeoutError as exc:
            print(f"[{label}] fast planner fallback to clear_room: {exc}", flush=True)
    # Fallback: suitless Bowling Alley takes two 60-HP spike hits (120 HP); ensure at least 125 HP
    # and preserve S>=7 when entering with S>=9 so R072..R099 never starve before R100 farm.
    keep_s = 7 if session.state.super_missiles >= 9 else max(1, session.state.super_missiles - 2)
    keep_pb = min(3, session.state.power_bombs)
    spec = replace(
        ATTIC_CLEAR_PRKD,
        reserve=(0, keep_s, keep_pb),
        keep=(0, keep_s, keep_pb),
        min_energy=session.state.health,
        exit_min_energy=135 if session.state.health < 135 else 0,
    )
    clear_room(session, spec, label=label)
    return wait_ordinary_room(session, ROOM_WEST_OCEAN, settle_frames=_DOOR_SETTLE, label=label)


def play_attic_to_ocean(session: ControllerSession) -> SuperMetroidState:
    """Clear the Attic in whatever order the search finds best and leave west."""
    label = "gravity_attic"
    _enter(session, ROOM_WS_ATTIC, label)
    clear_room(session, ATTIC_CLEAR, label=label)
    return wait_ordinary_room(session, ROOM_WEST_OCEAN, settle_frames=_DOOR_SETTLE, label=label)


# ------------------------------------------------------- West Ocean
_OCEAN_WIDTH = 128
_OCEAN_WATCH, _OCEAN_OPEN = _blocks(_OCEAN_WIDTH, ((21, 38),), 60.0)
# Down the hillside to the shot block over the one-block shaft at column 21.
OCEAN_HILL = BeamSpec(
    room=ROOM_WEST_OCEAN,
    guide=((2008, 139), (1923, 155), (1863, 50), (1789, 72), (1589, 359), (1568, 443),
           (1454, 380), (1340, 433), (1235, 411), (955, 465), (823, 427), (734, 475),
           (605, 477), (498, 552), (400, 556), (344, 590)),
    chords=("-", "L", "L+B", "L+B+A", "L+A", "A", "R", "R+B", "R+A", "D", "L+X"),
    goal_x=(322, 366), goal_y=(560, 608), goal_grounded=True,
    chunk=4, width=160, per_cell=24, tube=80.0, max_frames=700, smooth=True,
)
# Open the block, drop as a ball, bomb-jump out of the dip and take the door.
OCEAN_TUNNEL = BeamSpec(
    room=ROOM_WEST_OCEAN,
    guide=((344, 590), (344, 645), (368, 660), (440, 662), (456, 648), (540, 646), (650, 662),
           (720, 650), (768, 648)),
    chords=("-", "L", "R", "R+B", "A", "R+A", "R+B+A", "D", "D+A", "U", "X", "L+X", "R+X",
            "l+X", "D+X"),
    goal="door", goal_x=(720, 800), goal_y=(590, 690),
    chunk=3, width=240, per_cell=60, tube=48.0, max_frames=800,
    watch=_BOMB_WATCH + _OCEAN_WATCH, reward=_OCEAN_OPEN, max_drop=400, smooth=True,
)


_OCEAN_BLOCK_OPEN = _open_words(_OCEAN_WIDTH, ((21, 38),))
_OCEAN_BLOCK_W, _OCEAN_BLOCK_R = _blocks(_OCEAN_WIDTH, ((21, 38),), 180.0)
_OCEAN_DOOR_WORD = _LEVEL_DATA + 2 * (39 * _OCEAN_WIDTH + 46)
_OCEAN_DOOR_W = ((_OCEAN_DOOR_WORD, 0x1000),)
_OCEAN_DOOR_R = ((_OCEAN_DOOR_WORD, 0x1000, 8, 180.0), (_OCEAN_DOOR_WORD, 0x1000, 0, 260.0))

_OCEAN_HILL_FAST = BeamSpec(
    room=ROOM_WEST_OCEAN,
    guide=(
        (2008, 139), (1920, 155), (1820, 210), (1700, 310), (1560, 420),
        (1440, 440), (1320, 440), (1200, 435), (1080, 445), (960, 462),
        (840, 450), (720, 455), (600, 490), (490, 550), (390, 565), (344, 590),
        (344, 625), (360, 662),
    ),
    chords=with_pumps((
        "-", "L", "L+B", "L+B+A", "L+A", "A", "R",
        "D", "D+L", "D+L+A", "l+L+X", "l+L+B+X",
    )),
    goal="region", goal_x=(336, 390), goal_y=(620, 672),
    goal_words=_OCEAN_BLOCK_OPEN,
    chunk=2, width=300, per_cell=40, tube=140.0, speed_weight=8.0,
    lookahead_segs=3, max_frames=520, extra_frames=6, no_damage=True,
    watch=_OCEAN_BLOCK_W, reward=_OCEAN_BLOCK_R,
)
_OCEAN_ROLL_FAST = BeamSpec(
    room=ROOM_WEST_OCEAN,
    guide=((344, 625), (365, 666), (454, 666)),
    chords=("R", "R+B", "D", "D/-", "D+R", "D+A", "D+R+A", "-", "L"),
    goal="region", goal_x=(448, 462), goal_y=(658, 672), goal_grounded=True,
    chunk=2, width=180, per_cell=40, tube=48.0, speed_weight=10.0,
    max_frames=120, extra_frames=4, no_damage=True,
)
_OCEAN_BJ_FAST = BeamSpec(
    room=ROOM_WEST_OCEAN,
    guide=((452, 665), (454, 662), (454, 645), (478, 648)),
    chords=("-", "R", "L"),
    goal="region", goal_x=(468, 492), goal_y=(636, 654),
    chunk=2, width=120, per_cell=40, tube=48.0, speed_weight=8.0,
    max_frames=100, extra_frames=4, no_damage=True,
    watch=_BOMB_WATCH, max_drop=64,
)
_OCEAN_EXIT_FAST = BeamSpec(
    room=ROOM_WEST_OCEAN,
    guide=((470, 648), (505, 644), (565, 636), (645, 638), (710, 640), (768, 640)),
    chords=with_pumps((
        "-", "R", "R+B", "R+A", "R+B+A", "A", "U", "U/-", "U+R/R", "U+R+B/R+B",
        "R+X", "R+B+X", "R+A+X", "R+B+A+X", "L",
    )),
    goal="door", goal_x=(720, 800), goal_y=(590, 690),
    chunk=2, width=320, per_cell=48, tube=84.0, speed_weight=10.0,
    lookahead_segs=3, max_frames=200, extra_frames=6, no_damage=True,
    watch=_OCEAN_DOOR_W + ((0x0CCE, 1),), reward=_OCEAN_DOOR_R,
)


def play_ocean_to_pancakes(session: ControllerSession) -> SuperMetroidState:
    """West Ocean from the Attic door, under the hill, to Pancakes and Wavers."""
    label = "gravity_ocean"
    _enter(session, ROOM_WEST_OCEAN, label)
    try:
        here = (session.state.samus_x, session.state.samus_y)
        play_beam(session, replace(_OCEAN_HILL_FAST, guide=(here, *_OCEAN_HILL_FAST.guide[1:])), label=f"{label}_hill")
        here = (session.state.samus_x, session.state.samus_y)
        play_beam(session, replace(_OCEAN_ROLL_FAST, guide=(here, *_OCEAN_ROLL_FAST.guide[1:])), label=f"{label}_roll")
        hold(session, 1, "X", reason=f"{label}_dip_bomb")
        here = (session.state.samus_x, session.state.samus_y)
        play_beam(session, replace(_OCEAN_BJ_FAST, guide=(here, *_OCEAN_BJ_FAST.guide[1:])), label=f"{label}_bj")
        here = (session.state.samus_x, session.state.samus_y)
        exit_spec = replace(_OCEAN_EXIT_FAST, guide=(here, *_OCEAN_EXIT_FAST.guide[1:]))
        return play_door_leg(session, (exit_spec,), dest=ROOM_PANCAKES, label=f"{label}_exit")
    except TimeoutError:
        if session.state.samus_y < 608:
            play_beam(session, OCEAN_HILL, label=f"{label}_hill_fb")
        try:
            return _through_door(session, OCEAN_TUNNEL, ROOM_PANCAKES, f"{label}_tunnel")
        except TimeoutError:
            return _through_door(
                session,
                replace(OCEAN_TUNNEL, width=320, max_frames=1000),
                ROOM_PANCAKES,
                f"{label}_tunnel_wide",
            )


# ------------------------------------------------------- Bowling approach
# "U" because West Ocean may hand over a morphed Samus.
_RIGHT_CHORDS = ("-", "R", "R+B", "R+B+A", "R+A", "A", "L", "U", "R+X", "R+B+X", "r+X", "l+X",
                 "X", "r+R+X", "r+R+B+X")
PANCAKES_DOOR = BeamSpec(
    room=ROOM_PANCAKES,
    guide=((40, 139), (96, 120), (140, 150), (190, 150), (235, 175), (290, 150), (350, 150),
           (420, 139), (500, 139)),
    chords=_RIGHT_CHORDS, goal="door", goal_x=(470, 540), goal_y=(60, 200),
    chunk=4, width=140, per_cell=20, tube=72.0, max_frames=700, smooth=True,
)
GEEMER_DOOR = BeamSpec(
    room=ROOM_HOMING_GEEMER, guide=((40, 139), (120, 139), (248, 139)),
    chords=_RIGHT_CHORDS, goal="door", goal_x=(200, 290), goal_y=(60, 200),
    chunk=4, width=100, per_cell=20, tube=64.0, max_frames=500, smooth=True,
)


_PANCAKES_DOOR_WORD = _LEVEL_DATA + 2 * (6 * 32 + 30)
PANCAKES_DOOR_FAST = replace(
    PANCAKES_DOOR,
    guide=((40, 130), (110, 115), (190, 118), (275, 118), (360, 118), (435, 128), (500, 135)),
    chords=with_pumps(_RIGHT_CHORDS + ("R+A+X", "R+B+A+X", "r+R+A+X")),
    chunk=2,
    width=360,
    per_cell=40,
    tube=50.0,
    speed_weight=12.0,
    energy_weight=1.0,
    max_damage=12,
    max_frames=190,
    watch=((_PANCAKES_DOOR_WORD, 0x1000), (0x0B46, 1), (0x18A8, 8)),
    reward=((_PANCAKES_DOOR_WORD, 0x1000, 8, 80.0), (_PANCAKES_DOOR_WORD, 0x1000, 0, 160.0)),
    smooth=False,
    extra_frames=8,
)


def play_pancakes_to_geemer(session: ControllerSession) -> SuperMetroidState:
    label = "gravity_pancakes"
    _enter(session, ROOM_PANCAKES, label)
    st0 = session.state
    spec = replace(
        PANCAKES_DOOR_FAST,
        guide=((st0.samus_x, st0.samus_y),) + PANCAKES_DOOR_FAST.guide[1:],
        max_damage=12 if st0.health >= 160 else 0,
        no_damage=(st0.health < 160),
    )
    try:
        return play_door_leg(session, (spec,), ROOM_HOMING_GEEMER,
                             label=f"{label}_fast", keep=6, settle_frames=_DOOR_SETTLE)
    except TimeoutError:
        return _through_door(session, PANCAKES_DOOR, ROOM_HOMING_GEEMER, label)


def play_geemer_to_bowling(session: ControllerSession) -> SuperMetroidState:
    label = "gravity_geemer"
    _enter(session, ROOM_HOMING_GEEMER, label)
    env = getattr(session, "env", None)
    if env is not None and not (session.state.equipped_items & 0x2000):
        # Suitless PRKD needs full dash carry (mx>=2.4) into Bowling Alley's 2-hit spike crossing.
        # Search shot timing + arm-pump from the live snapshot so the door opens before arrival and
        # Samus crosses at full vx=2.0, mx=2.49 (~274f, 2f ahead of WR) across any entry pose/offset.
        snap = env.em.get_state()
        best_key: tuple[int, int, int] | None = None
        best_plan: tuple[int, bool] | None = None
        for shot_f in (0, 1, 2, 3, 4, 5, 6, 8, 10):
            for pump in (True, False):
                env.em.set_state(snap)
                for f in range(110):
                    room = read_wram_u16(env, 0x079B)
                    gs = read_wram_u16(env, 0x0998)
                    if room != ROOM_HOMING_GEEMER or gs != 8:
                        vx = read_wram_u16(env, 0x0B42)
                        mx = read_wram_u16(env, 0x0B46)
                        mx_sub = read_wram_u16(env, 0x0B48)
                        full_carry = 0 if (mx > 2 or (mx == 2 and mx_sub >= 40000)) else 1
                        key = (full_carry, f, -(vx * 65536 + mx * 65536 + mx_sub))
                        if best_key is None or key < best_key:
                            best_key = key
                            best_plan = (shot_f, pump)
                        break
                    btns = ["RIGHT", "B"]
                    if f in (shot_f, shot_f + 18, shot_f + 36):
                        btns.append("X")
                    elif pump and (f & 1) and all(abs(f - sf) > 1 for sf in (shot_f, shot_f + 18, shot_f + 36)):
                        btns.append("L")
                    env.em.set_button_mask(snes_action(*btns), 0)
                    env.em.step()
                    if hasattr(env, "data"):
                        env.data.update_ram()
        env.em.set_state(snap)
        if hasattr(env, "data"):
            env.data.update_ram()
        shot_f, pump = best_plan if best_plan is not None else (1, True)
        for f in range(120):
            st = session.state
            if st.room_id != ROOM_HOMING_GEEMER or st.game_state != 8:
                break
            btns = ["RIGHT", "B"]
            if f in (shot_f, shot_f + 18, shot_f + 36):
                btns.append("X")
            elif pump and (f & 1) and all(abs(f - sf) > 1 for sf in (shot_f, shot_f + 18, shot_f + 36)):
                btns.append("L")
            hold(session, 1, *btns, reason=label)
        return wait_ordinary_room(session, ROOM_BOWLING, settle_frames=_DOOR_SETTLE, label=label)
    return _through_door(session, GEEMER_DOOR, ROOM_BOWLING, label)


# ------------------------------------------------------- Bowling Alley
# Samus's movement handler while the Chozo statue carries her.
_STATE_HANDLER, _HANDLER_NORMAL, _HANDLER_CARRIED = 0x0A42, 0xE695, 0xE713
# The floor is all spikes: three hits, each followed by a run along them while
# Samus is still invulnerable, then a jump into the next. The timer has to tell
# paths apart, and a hit has to rank cheaply, or the search dies at the first
# spikes. The budget stops a fourth hit; the rows after the suit need that energy.
_INVULNERABLE = 0x18A8
BOWLING_GRAB = BeamSpec(
    room=ROOM_BOWLING,
    guide=((40, 395), (83, 373), (160, 430), (297, 443), (394, 330), (518, 373), (594, 443),
           (689, 443), (782, 320), (955, 440), (1047, 443), (1116, 330), (1190, 362)),
    chords=("-", "R", "R+B", "R+B+A", "R+A", "A", "L", "L+A", "D", "D+A", "D+R", "D+R+A",
            "D+L", "U"),
    goal_x=(1140, 1245), goal_y=(300, 400),
    goal_words=((_STATE_HANDLER, 1, _HANDLER_CARRIED),),
    chunk=3, width=240, per_cell=40, tube=96.0, max_frames=900, smooth=True,
    watch=((_INVULNERABLE, 16),), energy_weight=4.0, max_damage=90,
)
BOWLING_EXIT = BeamSpec(
    room=ROOM_BOWLING, guide=((308, 640), (302, 690), (302, 650), (280, 642), (250, 642)),
    chords=("-", "L", "L+B", "L+A", "L+B+A", "A", "R", "R+A", "U", "U+A", "X", "L+X"),
    goal="door", goal_x=(220, 300), goal_y=(600, 700),
    chunk=3, width=200, per_cell=50, tube=72.0, max_frames=500, smooth=True,
)


# PRKD comes without a suit, Speed Booster or Hi-Jump: a spike hit costs 60 and the dash
# jumps are short and low. The line dashes along the spikes while Samus is invulnerable
# after each hit and takes the reference run's two hits; the budget stops a third.
BOWLING_GRAB_PRKD = replace(
    BOWLING_GRAB,
    guide=((39, 395), (120, 420), (220, 443), (330, 400), (450, 410), (590, 443), (700, 400),
           (820, 420), (950, 443), (1060, 410), (1130, 420), (1160, 380), (1190, 362)),
    # A 96 tube lost every two-hit line from the 2026-12-09 chain's entry (E158); 128 keeps them.
    max_damage=125, width=500, per_cell=50, tube=128.0, max_frames=900,
)


BOWLING_GRAB_PRKD_FAST = replace(
    BOWLING_GRAB_PRKD,
    chords=with_pumps(BOWLING_GRAB_PRKD.chords),
    width=360,
    per_cell=48,
    speed_weight=10.0,
    lookahead_segs=2,
    energy_weight=2.0,
    smooth=False,
    extra_frames=6,
    max_frames=430,
)


def play_bowling_to_gravity(session: ControllerSession) -> SuperMetroidState:
    """Jump into the statue's hand, ride it down (forced), then take the door."""
    return _bowling(session, BOWLING_GRAB, "gravity_bowling")


def play_prkd_bowling_to_gravity(session: ControllerSession) -> SuperMetroidState:
    """The suitless Bowling Alley: two spike hits into the statue's hand, ride, exit."""
    return _bowling(session, BOWLING_GRAB_PRKD_FAST, "prkd_bowling", fallback=BOWLING_GRAB_PRKD, wr=True)


# ShinyZeni's 40:22 WR (VOD NmMx9s-77Qo, 737.9-777.4 s), read off the stream's controller history
# and retimed on our R062 entry. Just before each spike landing Zeni lets go of Right and taps Left,
# then Up: Samus takes the hit without the knockback flight, dashes the spikes (shoulder pumps) while
# invulnerable, and the last jump morphs in mid-air (Down, jump only, Down, jump still held), so the
# ball keeps rising and floats into the palm. Grab 340f from entry; the beam line lands standing on
# the hand and crouch-morphs, 386f. Every bank entry since v6 grabs at 340f with offset 0.
_BOWLING_WR_APPROACH = (
    (1, "B+R"), (69, "B+R+A"), (2, "B+A"), (4, "B+L+A"), (3, "B+U+A"), (11, "B+R+A"), (5, "B+R+A+l"),
    (3, "B+R+l"), (5, "B+R"), (4, "B+R+r"), (4, "B+R"), (3, "B+R+r"), (11, "B+R"), (86, "B+R+A"),
    (5, "B+A"), (4, "B+L+A"), (1, "B+U+L+A"), (15, "B+R+A"), (2, "B+R+A+l"), (6, "B+R+l"), (4, "B+R"),
    (3, "B+R+r"), (3, "B+R"), (5, "B+R+r"), (14, "B+R"), (4, "B+R+A"), (1, "B+D+R+A"), (5, "B+D+A"),
    (3, "B+A"), (1, "B+D+A"), (3, "B+D+R+A"), (9, "B+R+A"), (41, "B+R"), (12, "B+R"),
)
# Zeni's exit from where the statue lets go (Samus is always set down at x308 y637): dash left,
# jump with a shot that opens the door, second hop through it. Door at +52f; the old exit took 57f.
_BOWLING_WR_EXIT = (
    (4, "B+L"), (5, "B+L+A"), (4, "B+L+A+X"), (21, "B+L"), (1, "B+L+A"), (2, "B+D+L+A"), (1, "B+D+A"),
    (1, "B+D"), (3, "B+D+L"), (10, "B+L"), (6, "B+L"),
)
_BOWLING_HAND_X, _BOWLING_HAND_Y = (1140, 1245), (300, 400)
_BOWLING_MAX_DAMAGE = 125  # the two spike hits; a third would end the run


def _runs_tape(runs: tuple[tuple[int, str], ...], offset: int = 0) -> np.ndarray:
    """Run-length chords as buttons; ``offset`` > 0 drops the first frames, < 0 waits first."""
    tape = np.stack([chord(c) for n, c in runs for _ in range(n)])
    if offset >= 0:
        return tape[offset:]
    return np.concatenate([np.zeros((-offset, tape.shape[1]), dtype=tape.dtype), tape])


def _bowling_grabbed(env: Any, st: SuperMetroidState) -> bool:
    return (read_wram_u16(env, _STATE_HANDLER) == _HANDLER_CARRIED
            and _BOWLING_HAND_X[0] <= st.samus_x <= _BOWLING_HAND_X[1]
            and _BOWLING_HAND_Y[0] <= st.samus_y <= _BOWLING_HAND_Y[1])


def _bowling_wr_trial(env: Any, offset: int) -> tuple[int, int] | None:
    """Rollout: Zeni's approach shifted by ``offset``; (frames to the grab, energy) or None."""
    trial = RolloutSession(env)
    e0 = trial.state.health
    for n, action in enumerate(_runs_tape(_BOWLING_WR_APPROACH, offset), start=1):
        st = trial.step(action, "bowling_wr_trial")
        if st.health <= 0 or e0 - st.health > _BOWLING_MAX_DAMAGE or st.game_state != 8:
            return None
        if _bowling_grabbed(env, st):
            return n, st.health
    return None


def _bowling_wr_exit_trial(env: Any, wait: int) -> int | None:
    """Rollout: Zeni's exit after ``wait`` idle frames; frames until the door transition starts."""
    trial = RolloutSession(env)
    for n, action in enumerate(_runs_tape(_BOWLING_WR_EXIT, -wait), start=1):
        st = trial.step(action, "bowling_wr_exit_trial")
        if st.room_id != ROOM_BOWLING or st.game_state != 8:
            return n
    return None


def _play_bowling_wr_grab(session: ControllerSession, label: str) -> bool:
    """Race Zeni's approach over entry offsets on rollouts; play the earliest grab. False if none."""
    if getattr(session, "env", None) is None:
        return False
    offsets = list(range(-6, 7))
    results = race_map(session, _bowling_wr_trial, offsets)
    done = [(r[0], -r[1], off) for off, r in zip(offsets, results) if r is not None]
    if not done:
        print(f"[{label}] WR approach missed from every offset; beam line instead", flush=True)
        return False
    frames, _, offset = min(done)
    for action in _runs_tape(_BOWLING_WR_APPROACH, offset)[:frames]:
        session.step(action, f"{label}_approach")
    if not _bowling_grabbed(session.env, session.state):
        raise RuntimeError(f"{label}: WR approach left its rollout: {session.state}")
    print(f"[{label}] WR approach: grab at {frames}f (offset {offset:+d}, {len(done)}/{len(offsets)} offsets clear)",
          flush=True)
    return True


def _play_bowling_wr_exit(session: ControllerSession, label: str) -> SuperMetroidState | None:
    """Zeni's exit if a rollout reaches the door with it; None leaves the old exit to run."""
    if getattr(session, "env", None) is None:
        return None
    waits = [0, 1, 2]
    results = race_map(session, _bowling_wr_exit_trial, waits)
    done = [(wait + r, wait) for wait, r in zip(waits, results) if r is not None]
    if not done:
        return None
    frames, wait = min(done)
    for action in _runs_tape(_BOWLING_WR_EXIT, -wait):
        st = session.state
        if st.room_id != ROOM_BOWLING or st.game_state != 8:
            break
        session.step(action, f"{label}_exit_wr")
    print(f"[{label}] WR exit: door at +{frames}f", flush=True)
    return wait_ordinary_room(session, ROOM_GRAVITY, settle_frames=_DOOR_SETTLE, label=f"{label}_exit")


_BOWLING_TWO_HIT_GUIDE = (
    (43, 395), (151, 346), (258, 443), (394, 412), (501, 443), (580, 350),
    (713, 443), (795, 443), (923, 416), (1024, 368), (1125, 443), (1169, 350), (1190, 362),
)


def _bowling(
    session: ControllerSession,
    grab: BeamSpec,
    label: str,
    *,
    fallback: BeamSpec | None = None,
    wr: bool = False,
) -> SuperMetroidState:
    _enter(session, ROOM_BOWLING, label)
    if not (wr and _play_bowling_wr_grab(session, label)):
        try:
            play_beam(session, grab, label=f"{label}_grab")
        except TimeoutError:
            fb = fallback or grab
            try:
                play_beam(session, fb, label=f"{label}_grab_fb")
            except TimeoutError:
                play_beam(
                    session,
                    replace(fb, guide=_BOWLING_TWO_HIT_GUIDE, width=max(fb.width, 400), per_cell=60,
                            energy_weight=1.0),
                    label=f"{label}_grab_2hit",
                )
    grabbed = session.frame
    for _ in range(2_600):
        if read_wram_u16(session.env, _STATE_HANDLER) != _HANDLER_CARRIED:
            break
        hold(session, 1, reason=f"{label}_ride")
    else:
        raise TimeoutError(f"{label}: the statue never let go: {session.state}")
    print(f"[{label}] forced wait: statue ride {session.frame - grabbed}f", flush=True)
    if wr and (done := _play_bowling_wr_exit(session, label)) is not None:
        return done
    # Direct unmorph + shoot blue door + jump in (~57f, 0 search overhead); falls back to BOWLING_EXIT.
    jump_left = 0
    for k in range(72):
        st = session.state
        if st.room_id != ROOM_BOWLING or st.game_state != 8:
            return wait_ordinary_room(session, ROOM_GRAVITY, settle_frames=_DOOR_SETTLE, label=f"{label}_exit")
        if k < 8:
            btns: tuple[str, ...] = ("UP", "LEFT") if (k & 1) == 0 else ("LEFT",)
        elif k < 16:
            btns = ("LEFT", "X") if (k & 1) == 0 else ("LEFT", "B")
        elif jump_left > 0:
            jump_left -= 1
            btns = ("A",) if jump_left == 9 else ("LEFT", "A")
        elif st.samus_y > 650 and st.vertical_direction == 0:
            jump_left = 10
            btns = ("A",)
        else:
            btns = ("LEFT", "B", "X") if (k & 3) == 0 else ("LEFT", "B")
        hold(session, 1, *btns, reason=f"{label}_exit_fast")
    return _through_door(session, BOWLING_EXIT, ROOM_GRAVITY, f"{label}_exit")


# ------------------------------------------------------- Gravity Suit
_GRAVITY_ORB_WORD = _LEVEL_DATA + 2 * (9 * 16 + 7)
_GRAVITY_DOOR_WORD = _LEVEL_DATA + 2 * (6 * 16 + 1)
GRAVITY_PICKUP = BeamSpec(
    room=ROOM_GRAVITY, guide=((216, 132), (170, 139), (140, 120), (127, 135)), goal="item",
    goal_items=GRAVITY_MASK, goal_x=(0, 255), goal_y=(0, 255),
    chords=("-", "L", "L+B", "L+A", "L+B+A", "A", "R", "R+A", "X", "L+X", "D", "D+L"),
    chunk=3, width=200, per_cell=30, tube=80.0, max_frames=500, smooth=True,
)
GRAVITY_PICKUP_FAST = replace(
    GRAVITY_PICKUP,
    chords=with_pumps(GRAVITY_PICKUP.chords + ("L+B+X", "L+A+X", "L+B+A+X", "l+L+X", "l+L+B+X")),
    chunk=2, width=280, per_cell=36, speed_weight=10.0,
    watch=((_GRAVITY_ORB_WORD, 0x1000), (0x0CCE, 1)),
    reward=((_GRAVITY_ORB_WORD, 0x1000, 0, 180.0),), smooth=False, extra_frames=6,
)


def _dash_left_shot_probe(
    session: ControllerSession, shot_frames: tuple[int, ...], second_off: int, limit: int, done_fn: Any, label: str,
) -> bool:
    """Probe dash-left + arm-pump + shot timing on a rollout; replay the fastest hit."""
    env = getattr(session, "env", None)
    if env is None:
        return False
    snap, best_f, best_sf = env.em.get_state(), None, None
    try:
        for sf in shot_frames:
            env.em.set_state(snap)
            env.data.update_ram()
            r = RolloutSession(env)
            for f in range(limit):
                if best_f is not None and f >= best_f:
                    break
                if done_fn(r.state):
                    best_f, best_sf = f, sf
                    break
                extra = ("X",) if f in (sf, sf + 1, sf + second_off) else (("L",) if (f & 1) and r.state.vertical_direction == 0 else ())
                hold(r, 1, "LEFT", "B", *extra, reason=f"{label}_probe")
    finally:
        env.em.set_state(snap)
        env.data.update_ram()
    if best_sf is None:
        return False
    for f in range(limit + 4):
        if done_fn(session.state):
            return True
        extra = ("X",) if f in (best_sf, best_sf + 1, best_sf + second_off) else (("L",) if (f & 1) and session.state.vertical_direction == 0 else ())
        hold(session, 1, "LEFT", "B", *extra, reason=f"{label}_direct")
    return False


def play_gravity_collect(session: ControllerSession) -> SuperMetroidState:
    """Take the Gravity Suit and return once Samus is hers to move again."""
    label = "gravity_suit"
    _enter(session, ROOM_GRAVITY, label)
    if not _dash_left_shot_probe(session, (0, 2, 4, 6, 8, 10, 12), 14, 60,
                                 lambda st: bool(st.collected_items & GRAVITY_MASK), label):
        st0 = session.state
        spec = replace(GRAVITY_PICKUP_FAST, guide=((st0.samus_x, st0.samus_y),) + GRAVITY_PICKUP_FAST.guide[1:])
        try:
            play_beam(session, spec, label=f"{label}_fast")
        except TimeoutError:
            play_beam(session, GRAVITY_PICKUP, label=label)
    picked = session.frame
    closed = wait_item_box(session, label=label)
    print(f"[{label}] forced waits: message box {closed - picked}f, "
          f"suit sequence {session.frame - closed}f", flush=True)
    return session.state


GRAVITY_DOOR = BeamSpec(
    room=ROOM_GRAVITY, guide=((120, 136), (80, 139), (0, 139)), goal="door",
    goal_x=(0, 80), goal_y=(60, 200),
    chords=("-", "L", "L+B", "L+A", "L+B+A", "A", "R", "X", "L+X", "U"),
    chunk=3, width=100, per_cell=20, tube=64.0, max_frames=400, smooth=True,
)
GRAVITY_DOOR_FAST = replace(
    GRAVITY_DOOR,
    chords=with_pumps(GRAVITY_DOOR.chords + ("L+B+X", "L+A+X", "L+B+A+X")),
    chunk=2, width=260, per_cell=36, speed_weight=10.0,
    watch=((_GRAVITY_DOOR_WORD, 0x1000), (0x0CCE, 1)),
    reward=((_GRAVITY_DOOR_WORD, 0x1000, 8, 80.0), (_GRAVITY_DOOR_WORD, 0x1000, 0, 160.0)),
    smooth=False, extra_frames=6,
)


def play_gravity_to_ocean(session: ControllerSession) -> SuperMetroidState:
    """Leave the suit room west into West Ocean."""
    label = "gravity_exit"
    _enter(session, ROOM_GRAVITY, label)
    if _dash_left_shot_probe(session, (0, 1, 2, 3, 4, 5), 16, 52,
                             lambda st: st.room_id != ROOM_GRAVITY or st.game_state != 8, label):
        return wait_ordinary_room(session, ROOM_WEST_OCEAN, settle_frames=_DOOR_SETTLE, label=label)
    st0 = session.state
    spec = replace(GRAVITY_DOOR_FAST, guide=((st0.samus_x, st0.samus_y),) + GRAVITY_DOOR_FAST.guide[1:])
    try:
        return play_door_leg(session, (spec,), ROOM_WEST_OCEAN, label=f"{label}_fast", keep=4, settle_frames=_DOOR_SETTLE)
    except TimeoutError:
        return _through_door(session, GRAVITY_DOOR, ROOM_WEST_OCEAN, label)


def play_prkd_gravity_to_ocean(session: ControllerSession) -> SuperMetroidState:
    """PRKD's one row for the suit room: take the suit, then leave west."""
    play_gravity_collect(session)
    return play_gravity_to_ocean(session)


__all__ = [
    "attic_alternatives", "play_attic_candidates", "play_attic_to_ocean", "play_basement_to_main", "play_bowling_to_gravity",
    "play_geemer_to_bowling", "play_gravity_collect", "play_gravity_to_ocean", "play_main_to_attic",
    "play_ocean_to_pancakes", "play_pancakes_to_geemer", "play_prkd_attic_relaxed", "play_prkd_attic_to_ocean",
    "play_prkd_bowling_to_gravity", "play_prkd_gravity_to_ocean", "play_prkd_main_to_west_super",
    "play_prkd_west_super", "play_prkd_west_super_to_attic",
]
