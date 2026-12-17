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
from dataclasses import replace
from typing import Any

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
from super_metroid.routes.kpdr.room_ids import (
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
from super_metroid.routes.runtime import ControllerSession
from super_metroid.routes.skills.race import RolloutSession
from super_metroid.routes.skills.beam import (
    BeamSpec,
    ClearSpec,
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
# The two-block bomb wall in the one-block tunnel, and the hatch cap.
_TUNNEL_WATCH, _TUNNEL_OPEN = _blocks(_BASEMENT_WIDTH, ((66, 12),), 80.0)
_HATCH_WATCH, _HATCH_OPEN = _blocks(_BASEMENT_WIDTH, ((38, 2),), 60.0)

BASEMENT_TUNNEL = BeamSpec(
    room=ROOM_WS_BASEMENT,
    guide=((1240, 139), (1180, 150), (1150, 190), (1120, 200), (1080, 200),
           (1030, 200), (990, 200), (930, 196)),
    chords=("-", "L", "L+B", "L+A", "L+A+B", "D", "X", "L+X", "A", "U"),
    goal_x=(880, 985), goal_y=(150, 215),
    chunk=3, width=200, per_cell=100, tube=56.0, max_frames=600,
    watch=_BOMB_WATCH + _TUNNEL_WATCH,
    # Worth waiting for only beside the wall: lay it on arrival, not later.
    reward=_TUNNEL_OPEN + ((_BOMB_X, 8, 136, 40.0),), smooth=True,
    max_drop=96,  # the footing rule also lets a grounded Samus wait for the fuse
)
BASEMENT_HATCH = BeamSpec(
    room=ROOM_WS_BASEMENT,
    guide=((985, 190), (900, 150), (820, 130), (730, 100), (670, 80), (640, 60), (640, 20)),
    chords=("-", "L", "L+B", "L+A", "L+A+B", "A", "R", "R+A", "U", "U+X", "U+A", "U+A+X",
            "L+X", "L+A+X", "r+L+A+X", "X"),
    goal="door", goal_x=(590, 690), goal_y=(0, 80),
    chunk=3, width=250, per_cell=40, tube=80.0, max_frames=700,
    watch=_HATCH_WATCH, reward=_HATCH_OPEN, smooth=True,
)


BASEMENT_TUNNEL_FAST = replace(
    BASEMENT_TUNNEL,
    guide=((1240, 139), (1185, 175), (1140, 201), (1088, 201), (1035, 201), (955, 187)),
    chords=with_pumps(("-", "L", "L+B", "L+A", "L+A+B", "D", "D+L", "D+L+B", "D+A", "D+L+A", "X", "L+X", "A", "U", "U+L", "U+L+B", "R")),
    goal_x=(935, 975), goal_y=(160, 215),
    chunk=2, width=260, per_cell=56, tube=72.0, speed_weight=10.0, lookahead_segs=2, max_frames=200, extra_frames=6,
    reward=_TUNNEL_OPEN + ((_BOMB_X, 16, 67, 70.0), (_BOMB_X, 16, 68, 70.0)),
    smooth=False,
)
_HATCH_CAP_WORD = _LEVEL_DATA + 2 * (2 * _BASEMENT_WIDTH + 38)
_HATCH_FAST_CHORDS = with_pumps(("-", "L", "L+B", "L+A", "L+A+B", "A", "R", "R+A", "U", "U+X",
                                 "U+A", "U+A+X", "U+L+A+X", "U+L+A+B+X", "U+R+A+X", "L+X", "L+B+X",
                                 "L+A+X", "L+A+B+X", "r+L+B+X", "r+L+A+X", "r+L+A+B+X", "X"))
BASEMENT_HATCH_FAST = (
    replace(
        BASEMENT_HATCH,
        guide=((955, 187), (880, 128), (795, 168), (725, 122), (660, 111), (645, 55), (640, 20)),
        chords=_HATCH_FAST_CHORDS,
        chunk=3, width=320, per_cell=48, tube=112.0, speed_weight=12.0, lookahead_segs=2,
        max_frames=240, extra_frames=6,
        watch=_HATCH_WATCH,
        reward=((_HATCH_CAP_WORD, 0x1000, 8, 180.0), (_HATCH_CAP_WORD, 0x1000, 0, 260.0)),
        smooth=False,
    ),
)


def play_basement_to_main(session: ControllerSession) -> SuperMetroidState:
    """Phantoon door to the Main Shaft: bomb the tunnel, jump up through the hatch."""
    label = "gravity_basement"
    _enter(session, ROOM_WS_BASEMENT, label)
    try:
        play_beam(session, BASEMENT_TUNNEL_FAST, label=f"{label}_tunnel_fast")
    except TimeoutError:
        play_beam(session, BASEMENT_TUNNEL, label=f"{label}_tunnel")
    here = (session.state.samus_x, session.state.samus_y)
    try:
        specs = tuple(replace(s, guide=(here, *s.guide[1:])) for s in BASEMENT_HATCH_FAST)
        return play_door_leg(session, specs, ROOM_WS_MAIN, label=f"{label}_hatch_fast", settle_frames=_DOOR_SETTLE)
    except TimeoutError:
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

_SHAFT_LOWER_MID_FAST = BeamSpec(
    room=ROOM_WS_MAIN,
    guide=(
        (1063, 1653), (1096, 1600), (1195, 1520), (1232, 1450),
        (1140, 1380), (1060, 1300), (1062, 1265), (1140, 1205), (1175, 1140), (1062, 1040),
        (1160, 945), (1222, 840), (1120, 745), (1070, 655), (1110, 635),
    ),
    chords=_SHAFT_PUMP_CHORDS,
    goal_x=(1055, 1235),
    goal_y=(600, 668),
    goal_grounded=False,
    chunk=2,
    width=400,
    per_cell=40,
    tube=108.0,
    speed_weight=5.0,
    lookahead_segs=2,
    max_frames=500,
    extra_frames=8,
    smooth=False,
    no_damage=True,
    max_drop=56,
    miss_cost=40.0,
    footing_quota=0.25,
)
_SHAFT_BIN_FAST = BeamSpec(
    room=ROOM_WS_MAIN,
    guide=((1086, 651), (1180, 595), (1224, 575), (1224, 502)),
    chords=_SHAFT_PUMP_CHORDS + ("U+X", "U+A+X", "U+R+A+X", "r+R+B+X", "r+R+A+X"),
    goal_x=(1180, 1236),
    goal_y=(480, 514),
    goal_grounded=False,
    chunk=2,
    width=300,
    per_cell=44,
    tube=96.0,
    speed_weight=6.0,
    lookahead_segs=2,
    max_frames=140,
    extra_frames=6,
    smooth=False,
    no_damage=True,
    watch=_SHAFT_BIN_W + _SHAFT_PROJ_WATCH,
    reward=_SHAFT_BIN_R,
    max_drop=72,
    miss_cost=30.0,
    footing_quota=0.25,
)
_SHAFT_BOUT_FAST = BeamSpec(
    room=ROOM_WS_MAIN,
    guide=((1226, 505), (1150, 492), (1080, 492), (1080, 442)),
    chords=with_pumps(("-", "L", "R", "A", "L+A", "R+A", "L+B", "L+A+B", "L+X", "L+B+X", "L+A+X",
                       "L+A+B+X", "r+L+B+X", "U+X", "U+A+X", "U+L+A+X", "U+L+A+B+X")),
    goal_x=(1055, 1145),
    goal_y=(405, 455),
    goal_grounded=False,
    chunk=2,
    width=320,
    per_cell=48,
    tube=80.0,
    speed_weight=9.0,
    lookahead_segs=2,
    max_frames=140,
    extra_frames=6,
    smooth=False,
    no_damage=True,
    watch=_SHAFT_BOUT_W1 + _SHAFT_BOUT_W2 + _SHAFT_PROJ_WATCH,
    reward=_SHAFT_BOUT_R1 + _SHAFT_BOUT_R2,
    max_drop=56,
    miss_cost=30.0,
    footing_quota=0.25,
)
_SHAFT_E1_FAST = BeamSpec(
    room=ROOM_WS_MAIN,
    guide=((1077, 455), (1075, 375), (1075, 285), (1160, 230), (1220, 175), (1216, 102)),
    chords=_SHAFT_PUMP_CHORDS,
    goal_x=(1188, 1240),
    goal_y=(70, 114),
    goal_grounded=False,
    chunk=2,
    width=320,
    per_cell=44,
    tube=112.0,
    speed_weight=6.0,
    max_frames=180,
    extra_frames=6,
    smooth=False,
    no_damage=True,
    lookahead_segs=2,
    max_drop=96,
    miss_cost=30.0,
    footing_quota=0.25,
)
_SHAFT_E2_FAST = BeamSpec(
    room=ROOM_WS_MAIN,
    guide=((1216, 110), (1180, 72), (1152, 48), (1152, 20)),
    chords=_SHAFT_PUMP_CHORDS + ("U+X", "U+A+X", "U+L+A+X", "U+R+A+X", "r+L+A+X", "r+A+X"),
    goal="door",
    goal_x=(1100, 1215),
    goal_y=(0, 70),
    goal_grounded=False,
    chunk=2,
    width=280,
    per_cell=40,
    tube=115.0,
    speed_weight=6.0,
    max_frames=120,
    extra_frames=6,
    smooth=False,
    no_damage=True,
    watch=_SHAFT_HATCH_W + _SHAFT_PROJ_WATCH,
    reward=_SHAFT_HATCH_R,
    max_drop=80,
    miss_cost=30.0,
    footing_quota=0.25,
)
_SHAFT_CLIMB_PRKD_FAST = (
    _SHAFT_LOWER_MID_FAST,
    _SHAFT_BIN_FAST,
    _SHAFT_BOUT_FAST,
    _SHAFT_E1_FAST,
    _SHAFT_E2_FAST,
)


def play_prkd_west_super_to_attic(session: ControllerSession) -> SuperMetroidState:
    """West Super Room door to the Attic hatch: continuous 5-leg chunk=2 climb + early barrier/hatch shots."""
    label = "prkd_shaft_up"
    _enter(session, ROOM_WS_MAIN, label)
    try:
        for idx, spec in enumerate(_SHAFT_CLIMB_PRKD_FAST):
            here = (session.state.samus_x, session.state.samus_y)
            play_beam(session, replace(spec, guide=(here, *spec.guide[1:])), label=f"{label}_{idx}")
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


def _lay_trial(
    session,
    lead: int,
    rise: int,
    drift: tuple[str, ...],
    *,
    dir0: tuple[str, ...] = ("LEFT",),
    select_pb: bool = False,
    max_after: int = 36,
    limit: int = 999,
):
    """Run ``lead`` frames, jump ``rise`` frames, tap Down twice, tap X until a lay.

    Optionally taps SELECT on alternate frames during the jump so selecting PB costs 0f.
    Returns ``(frame, x, y)`` of the lay, or None if Samus never laid one.
    """
    stock = session.state.power_bombs
    plan: list[tuple[str, ...]] = [dir0] * lead + [(*dir0, "A")] * rise
    plan += [("DOWN", "A", *drift), ("A", *drift), ("A", *drift), ("DOWN", "A", *drift)]
    for idx, buttons in enumerate(plan):
        if session.frame >= limit:
            return None
        if select_pb and session.state.selected_item != _PB_SELECTED and (idx & 1) == 0:
            buttons = (*buttons, "SELECT")
        hold(session, 1, *buttons, reason="prkd_shaft_pb_lay")
    for frame in range(max_after):
        if session.frame >= limit:
            return None
        state = session.state
        extra: tuple[str, ...] = ()
        if select_pb and state.selected_item != _PB_SELECTED and (frame & 1) == 0:
            extra = ("SELECT",)
        if state.pose in _POSE_AIR_BALL and state.selected_item == _PB_SELECTED and (frame & 1) == 0:
            buttons = ("A", "X", *drift, *extra)
        else:
            buttons = ("A", *drift, *extra)
        hold(session, 1, *buttons, reason="prkd_shaft_pb_lay")
        state = session.state
        if state.power_bombs < stock:
            return session.frame, state.samus_x, state.samus_y
    return None


def _lay_probe_fast(
    env: Any,
    lead: int,
    rise: int,
    drift: tuple[str, ...],
    dir0: tuple[str, ...],
    limit: int,
) -> tuple[int, int, int] | None:
    """Direct-RAM fast probe of ``_lay_trial`` (~100x faster than RolloutSession)."""
    r0 = env.get_ram()
    stock = int(r0[_PB_COUNT]) | (int(r0[_PB_COUNT + 1]) << 8)
    plan_len = lead + rise + 4
    total = min(limit, plan_len + 36)
    for f in range(total):
        r = env.get_ram()
        sel = int(r[0x09D2])
        if f < lead:
            btns = dir0
        elif f < lead + rise:
            btns = (*dir0, "A")
        elif f == lead + rise or f == lead + rise + 3:
            btns = ("DOWN", "A", *drift)
        elif f < plan_len:
            btns = ("A", *drift)
        else:
            pose = int(r[0x0A1C]) | (int(r[0x0A1D]) << 8)
            if pose in _POSE_AIR_BALL and sel == _PB_SELECTED and ((f - plan_len) & 1) == 0:
                btns = ("A", "X", *drift)
            else:
                btns = ("A", *drift)
        if sel != _PB_SELECTED and (f & 1) == 0:
            btns = (*btns, "SELECT")
        env.em.set_button_mask(_attic_act(*btns), 0)
        env.em.step()
        r2 = env.get_ram()
        pb = int(r2[_PB_COUNT]) | (int(r2[_PB_COUNT + 1]) << 8)
        if pb < stock:
            x = int(r2[0x0AF6]) | (int(r2[0x0AF7]) << 8)
            y = int(r2[0x0AFA]) | (int(r2[0x0AFB]) << 8)
            return f + 1, x, y
    return None


def _lay_shaft_power_bomb(session: ControllerSession, label: str) -> None:
    """Direct-RAM search for the fastest mid-air Power Bomb at y <= 1885."""
    from super_metroid.dev import common

    # If entering airborne (e.g. rising out of the floor hatch), land on the floor while
    # tapping SELECT so PB is already selected on the first grounded frame.
    for k in range(36):
        st = session.state
        if st.vertical_direction == 0 and st.velocity_y == 0:
            break
        btns = ("LEFT", "SELECT") if (st.selected_item != _PB_SELECTED and (k & 1) == 0) else ("LEFT",)
        hold(session, 1, *btns, reason=f"{label}_land")
    env = session.env
    start = env.em.get_state()
    search_env = None
    try:
        search_env = common.make_search_env(skip_dsp=True)
        probe_env = search_env
    except Exception:
        probe_env = env
    best = None
    try:
        # Coarse scan (~96 trials, <2s), then ±1 fine refine around the winner.
        def try_one(dir0, lead, rise, drift, lim):
            nonlocal best
            probe_env.em.set_state(start)
            hit = _lay_probe_fast(probe_env, lead, rise, drift, dir0, limit=lim)
            if hit and hit[2] <= _PB_MAX_Y:
                # Earliest lay, leaning right toward the climb column (x~1170..1210).
                score = hit[0] - max(0, min(hit[1], 1210) - 1140) // 14
                key = (score, hit[0])
                if best is None or key < best[0]:
                    best = (key, hit[0], dir0, lead, rise, drift, hit[1], hit[2])

        for dir0 in (("LEFT",), ("RIGHT",)):
            for lead in (0, 1, 2, 4):
                for rise in range(20, 34, 2):
                    if best is not None and lead + rise + 4 >= best[1] + 2:
                        continue
                    for drift in ((), ("RIGHT",)):
                        try_one(dir0, lead, rise, drift, best[1] + 2 if best else 58)
        if best is not None:
            _, _, bdir, blead, brise, bdrift, _, _ = best
            for lead in range(max(0, blead - 1), blead + 2):
                for rise in range(max(12, brise - 2), min(35, brise + 3)):
                    for drift in ((), ("RIGHT",), ("LEFT",)):
                        try_one(bdir, lead, rise, drift, best[1] + 2)
        if best is None:
            for lead in range(0, 10, 2):
                for rise in range(10, 34, 2):
                    for drift in ((), ("RIGHT",), ("LEFT",)):
                        try_one(("LEFT",), lead, rise, drift, 66)
    finally:
        if search_env is not None:
            search_env.close()
    env.em.set_state(start)
    env.data.update_ram()
    if best is None:
        raise RuntimeError(f"{label}: no mid-air Power Bomb at y <= {_PB_MAX_Y}: {session.state}")
    _sc, frames, dir0, lead, rise, drift, x, y = best
    hit = _lay_trial(session, lead, rise, drift, dir0=dir0, select_pb=True)
    if hit is None or hit[2] > _PB_MAX_Y:
        raise RuntimeError(f"{label}: the searched lay did not replay: {hit}")
    print(f"[{label}] Power Bomb laid at ({x},{y}) after {frames}f "
          f"(dir {dir0 or 'none'}, lead {lead}, rise {rise}, drift {drift or 'none'})", flush=True)


_WEST_SUPER_DOOR_WORD = _LEVEL_DATA + 2 * (102 * _SHAFT_WIDTH + 65)
_WEST_SUPER_DOOR_W = ((_WEST_SUPER_DOOR_WORD, 0x1000),)
_WEST_SUPER_DOOR_R = ((_WEST_SUPER_DOOR_WORD, 0x1000, 8, 150.0), (_WEST_SUPER_DOOR_WORD, 0x1000, 0, 220.0))
SHAFT_PB_PIT = BeamSpec(
    room=ROOM_WS_MAIN,
    guide=((1210, 1860), (1225, 1830), (1222, 1795), (1200, 1765), (1185, 1752), (1140, 1752)),
    chords=_PIT_CHORDS, goal_x=(1110, 1172), goal_y=(1744, 1763),
    chunk=2, width=260, per_cell=60, tube=64.0, max_frames=400,
    watch=_PIT_WATCH, reward=_PIT_OPEN, goal_words=_PIT_EXIT_OPEN, smooth=True,
)
_PIT_TUNNEL_ENTRY_OPEN = _open_words(_SHAFT_WIDTH, ((74, 109),))
SHAFT_PB_PIT_FAST = replace(
    SHAFT_PB_PIT,
    goal_x=(1110, 1172), goal_y=(1744, 1763),
    goal_words=_PIT_TUNNEL_ENTRY_OPEN,
    chunk=2, width=320, per_cell=64, tube=88.0, speed_weight=6.0,
    max_frames=280, extra_frames=6, smooth=False,
)
# Out of the tunnel's left end, up the opened column, left to the West Super door.
SHAFT_WEST_DOOR = BeamSpec(
    room=ROOM_WS_MAIN,
    guide=((1140, 1752), (1100, 1752), (1092, 1725), (1090, 1690), (1060, 1675), (1030, 1675)),
    chords=_PIT_CHORDS + ("L+A+X", "r+L+A+X"), goal="door", goal_x=(1000, 1052),
    goal_y=(1620, 1700), chunk=2, width=240, per_cell=50, tube=56.0, max_frames=300,
    smooth=True,
)
SHAFT_WEST_DOOR_FAST = replace(
    SHAFT_WEST_DOOR,
    guide=((1140, 1752), (1096, 1752), (1090, 1710), (1085, 1665), (1055, 1650), (1035, 1648)),
    chords=with_pumps(_PIT_CHORDS + ("L+B", "L+A+B", "L+B+X", "L+A+X", "L+A+B+X", "r+L+A+X")),
    chunk=2, width=280, per_cell=48, tube=72.0, speed_weight=6.0, max_frames=180, extra_frames=6,
    watch=_WEST_SUPER_DOOR_W + _PIT_WATCH,
    reward=_WEST_SUPER_DOOR_R + _PIT_OPEN,
    smooth=False,
)


def play_prkd_main_to_west_super(session: ControllerSession) -> SuperMetroidState:
    """Floor hatch to the West Super Room door on one mid-air Power Bomb (PRKD, no Wave)."""
    label = "prkd_shaft_west"
    _enter(session, ROOM_WS_MAIN, label)
    stock = session.state.power_bombs
    if stock < 1:
        raise RuntimeError(f"{label}: the pit needs a Power Bomb: {session.state}")
    _lay_shaft_power_bomb(session, label)
    hold(session, 1, "Y", reason=f"{label}_item_cancel")  # X in the tunnel must not lay the last one
    here = (session.state.samus_x, session.state.samus_y)
    try:
        play_beam(session, replace(SHAFT_PB_PIT_FAST, guide=(here, *SHAFT_PB_PIT_FAST.guide)), label=f"{label}_pit_fast")
    except TimeoutError:
        play_beam(session, replace(SHAFT_PB_PIT, guide=(here, *SHAFT_PB_PIT.guide)), label=f"{label}_pit")
    here = (session.state.samus_x, session.state.samus_y)
    try:
        return _through_door(
            session,
            replace(SHAFT_WEST_DOOR_FAST, guide=(here, *SHAFT_WEST_DOOR_FAST.guide[1:])),
            ROOM_WS_WEST_SUPER,
            f"{label}_door_fast",
        )
    except TimeoutError:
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
        "vd": int(r[0x0B36]), "mv": int(r[0x0A1F]),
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
        btns: tuple[str, ...] = ()

        if mid in (0, 1):  # Arm-pump sprint LEFT/RIGHT + jump/door shot near west door
            d = "LEFT" if mid == 0 else "RIGHT"
            if sel != 0:
                btns = (d, "B", "Y") + pump
            elif mid == 0 and sx <= 200:
                ja = ("A",) if (sx <= 110 and sy > 142 and vd != 2) else ()
                fx = ("X",) if (cd == 0 and not prev_x) else ()
                btns = (d, "B") + ja + fx + (() if (ja or fx) else pump)
            else:
                btns = (d, "B") + pump
        elif mid in (2, 3):  # Arm-pump sprint LEFT/RIGHT + hold Charge
            d = "LEFT" if mid == 2 else "RIGHT"
            ok_f = ((d == "LEFT") == face_l) and mv != 16
            if sel != 0:
                btns = (d, "B", "Y") + pump
            elif not ok_f:
                btns = (d, "B") + pump
            else:
                btns = (d, "B", "X") + pump
        elif mid in (4, 5):  # Full-speed spin-jump LEFT/RIGHT (Pseudo-Screw)
            d = "LEFT" if mid == 4 else "RIGHT"
            ok_f = ((d == "LEFT") == face_l) and mv != 16
            if sel != 0:
                btns = (d, "B", "Y")
            elif vd == 0:
                btns = (d, "B") if not ok_f else ((d, "B", "A", "X") if mv == 1 else (d, "B", "X"))
            elif vd == 1:
                btns = (d, "B", "A", "X")
            else:
                btns = (d, "B", "X")
        elif mid in (6, 7):  # Tight spin-jump LEFT/RIGHT (high arc for hovering Atomics)
            d = "LEFT" if mid == 6 else "RIGHT"
            ok_f = ((d == "LEFT") == face_l) and mv != 16
            if sel != 0:
                btns = (d, "Y")
            elif vd == 0:
                btns = (d,) if not ok_f else ((d, "A", "X") if mv == 1 else (d, "X"))
            elif vd == 1:
                btns = (d, "A", "X")
            else:
                btns = (d, "X")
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
                    if vd == 0:
                        btns = (tdir, "B", "A", "X") if adx > 48 else (tdir, "A", "X")
                    elif vd == 1:
                        btns = (tdir, "B", "A", "X") if adx > 40 else (tdir, "A", "X")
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
                elif chg >= 60:
                    btns = {"UP": ("UP",), "DIAG": ("R",), "DOWN_DIAG": ("L",), "H": ()}[aim]
                elif cd == 0 and not prev_x:
                    btns = {"UP": ("UP", "X"), "DIAG": ("R", "X"), "DOWN_DIAG": ("L", "X"), "H": ("X",)}[aim]
                else:
                    btns = {"UP": ("UP",), "DIAG": ("R",), "DOWN_DIAG": ("L",), "H": ()}[aim]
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
                else:
                    am = ("UP",) if aim == "UP" else (("R",) if aim == "DIAG" else (("L",) if aim == "DOWN_DIAG" else ()))
                    if aim != "UP" and ((tdir == "LEFT") != face_l):
                        btns = (tdir,) + ja
                    elif chg >= 60 and fhp <= 60:
                        btns = am + (("A",) if vd == 1 else ())
                    elif cd == 0 and not prev_x:
                        btns = am + ja + ("X",)
                    else:
                        btns = am + ja
        elif mid in (11, 12):  # Auto-align + fire Super (11) or Missile (12)
            want_w = 2 if mid == 11 else 1
            has_ammo = (s_cnt > keep_s) if mid == 11 else (m_cnt > keep_m)
            if not has_ammo or nf is None:
                btns = ("LEFT", "B", "Y") + pump if sel != 0 else ("LEFT", "B") + pump
            else:
                aim, tdir = _attic_aim(sx, sy, nf[1], nf[2])
                if sel != want_w:
                    sb: tuple[str, ...] = (("Y",) if sel > want_w else ("SELECT",)) if (k & 1) == 0 else ()
                else:
                    sb = ()
                if aim is None:
                    btns = (tdir, "B") + sb
                elif aim != "UP" and ((tdir == "LEFT") != face_l):
                    btns = (tdir,) + sb
                elif sel != want_w:
                    btns = sb
                elif cd == 0 and not prev_x:
                    btns = {"UP": ("UP", "X"), "DIAG": ("R", "X"), "DOWN_DIAG": ("L", "X"), "H": ("X",)}[aim]
                else:
                    btns = {"UP": ("UP",), "DIAG": ("R",), "DOWN_DIAG": ("L",), "H": ()}[aim]
        elif mid == 13:  # Grab nearest needed drop (E/M/S/PB) while arm-pumping + charging
            drops = live_drops(r, include_enemy_drops=True)
            need_k = set()
            if hp < exit_e:
                need_k.add(0)
            if m_cnt < keep_m:
                need_k.add(1)
            if s_cnt < keep_s:
                need_k.add(2)
            if pb_cnt < keep_pb:
                need_k.add(3)
            want_d = [d for d in drops if d[0] in (need_k or {0, 1, 2, 3})]
            if want_d:
                _, dx, dy = min(want_d, key=lambda d: abs(d[1] - sx) + abs(d[2] - sy))
                ddir = ("LEFT",) if dx < sx - 6 else (("RIGHT",) if dx > sx + 6 else ())
                ok_f = (not ddir) or ((ddir[0] == "LEFT") == face_l and mv != 16)
                hx = ("X",) if (sel == 0 and ok_f) else ()
                ja = ("A",) if (dy < sy - 16 and vd != 2) else ()
                btns = ddir + (("B",) if (ddir and vd == 0) else ()) + ja + hx
            else:
                btns = ("LEFT", "B", "X") + pump if (sel == 0 and face_l and mv != 16) else (("LEFT", "B", "Y") + pump if sel != 0 else ("LEFT", "B") + pump)
        elif mid == 14:  # Jump + Super toward target
            if s_cnt > keep_s and nf is not None:
                aim, tdir = _attic_aim(sx, sy, nf[1], nf[2])
                sb = (("Y",) if sel > 2 else ("SELECT",)) if (sel != 2 and (k & 1) == 0) else ()
                am = ("UP",) if aim == "UP" else (("R",) if aim == "DIAG" else ())
                ja = ("A",) if vd != 2 else ()
                if aim is None or (aim != "UP" and ((tdir == "LEFT") != face_l)):
                    btns = (tdir, "B") + ja + sb
                elif sel != 2:
                    btns = am + ja + sb
                elif cd == 0 and not prev_x:
                    btns = am + ja + ("X",)
                else:
                    btns = am + ja
            else:
                btns = ("LEFT", "B", "Y") + pump if sel != 0 else ("LEFT", "B") + pump
        else:  # mid in (15, 16): run-and-shoot Super (15) or Missile (16) while sprinting toward target
            want_w = 2 if mid == 15 else 1
            has_ammo = (s_cnt > keep_s) if mid == 15 else (m_cnt > keep_m)
            if not has_ammo or nf is None:
                btns = ("LEFT", "B", "A", "Y") if sel != 0 else (("LEFT", "B", "A", "X") if (cd == 0 and not prev_x) else ("LEFT", "B", "A"))
            else:
                aim, tdir = _attic_aim(sx, sy, nf[1], nf[2])
                sb = (("Y",) if sel > want_w else ("SELECT",)) if (sel != want_w and (k & 1) == 0) else ()
                if aim is None:
                    btns = (tdir, "B") + sb
                elif aim == "UP":
                    btns = ("UP", "X") if (cd == 0 and not prev_x and sel == want_w) else ("UP",) + sb
                elif (tdir == "LEFT") != face_l or sel != want_w:
                    btns = (tdir, "B") + sb
                else:
                    am = ("R",) if aim == "DIAG" else (("L",) if aim == "DOWN_DIAG" else ())
                    btns = (tdir, "B") + am + (("X",) if (cd == 0 and not prev_x) else ())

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
                                rk = ((step_idx - 1) * chunk + hit, -obs["PB"], -obs["E"], -obs["S"])
                                if best_win is None or rk < best_win[0]:
                                    best_win = (rk, new_path, obs)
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
            if exit_door and best_win is not None:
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


def _plan_prkd_attic_fast(env: Any, label: str) -> list[tuple[str, ...]]:
    """Fast arm-pump + run-and-shoot Attic clear preserving S>=5, PB>=pb0, E>=177 (or 135)."""
    start = env.em.get_state()
    obs0 = _attic_obs(env)
    e0, m0, s0, pb0 = obs0["E"], obs0["M"], obs0["S"], obs0["PB"]
    res_m = min(5, m0)
    res_pb = min(4, pb0)
    # Preserve S>=8 when arriving stocked (spend at most 2 Supers); otherwise keep S>=max(1, s0-2).
    res_s = min(8, s0) if s0 >= 8 else max(1, s0 - 2) if s0 > 1 else s0
    save_s = min(s0, res_s + 1) if s0 >= res_s + 2 else res_s
    exit_e = max(e0, 135)
    e_step1 = min(exit_e, e0 + 20)
    e_step2 = min(exit_e, e0 + 40)

    def run_legs(
        leg_defs: list[tuple[Any, ...]],
        leg_exit_e: int,
        *,
        chunk: int = 5,
        keep_m: int = res_m,
        keep_pb: int = res_pb,
        want_pb: int = 0,
    ) -> list[tuple[str, ...]]:
        env.em.set_state(start)
        full: list[tuple[str, ...]] = []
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
                keep_m=km_leg, keep_s=fs, exit_s=es, keep_pb=keep_pb if is_door else res_pb,
                min_e=me, exit_e=leg_exit_e, want_pb=want_pb,
                chunk=chunk, width=w, max_frames=mf, prefer_west=pw, label=label,
            )
            full.extend(seq)
            for b in seq:
                env.em.set_button_mask(_attic_act(*b), 0)
                env.em.step()
        env.em.set_state(start)
        return full

    t0 = time.monotonic()
    exit_e_lo = max(e0, 130)
    east_plans: list[tuple[int, int, int, int, int, list[tuple[Any, ...]]]] = []
    if s0 >= 7 and e0 >= 70:
        mid_e = min(135, max(50, e0))
        want_e = max(e0, 177)
        alt_exit_e = max(mid_e, 140)
        wpb = 3 if pb0 < 3 else 0
        # Preserve S>=7 (or S>=6 fallback) when entering with S>=10 so R072..R099 stay stocked.
        if s0 >= 10:
            # Plan A: 2S on east (10,6,4) -> 1S on (0,7) -> 0S on (8,)/(2,)/(9,) => exits S>=7!
            # Plan B: 3S on east (10,6,4) -> 1S on (0,7) -> 0S on (8,)/(2,)/(9,) => exits S>=6!
            # Plan C: 3S on east (10,6,4) -> 1S on (0,7) -> 1S on (2,) => exits S>=5!
            tiers = (
                (8, 7, 7, 7),
                (7, 6, 6, 6),
                (7, 6, 5, 5),
            )
        else:
            s_hi = max(4, s0 - 2)
            s_mid = max(4, s0 - 3)
            s_lo = max(4, s0 - 4)
            tiers = (
                ((max(3, s0 - 3), max(3, s0 - 4), max(2, s0 - 5), max(2, s0 - 6)), (s_hi, s_mid, s_lo, max(4, s_lo - 1)))
                if m0 < 6
                else ((s_hi, s_mid, s_lo, max(4, s_lo - 1)), (max(3, s0 - 3), max(3, s0 - 4), max(2, s0 - 5), max(2, s0 - 6)))
            )
        for s_hi, s_mid, s_lo, s_keep in tiers:
            sweep_e177: list[tuple[Any, ...]] = [
                ((10, 6, 4), False, s_hi,   s_hi,   0, mid_e, False, 104, 280),
                ((0, 7),     False, s_mid,  s_mid,  0, mid_e, True,  104, 260),
                ((8,),       False, s_lo,   s_lo,   0, mid_e, True,  104, 220),
                ((2,),       False, s_keep, s_keep, 0, mid_e, True,  104, 260),
                ((9,),       True,  s_keep, s_keep, 0, want_e, True, 104, 260),
            ]
            sweep_e140: list[tuple[Any, ...]] = [
                ((10, 6, 4), False, s_hi,   s_hi,   0, mid_e, False, 104, 280),
                ((0, 7),     False, s_mid,  s_mid,  0, mid_e, True,  104, 260),
                ((8,),       False, s_lo,   s_lo,   0, mid_e, True,  104, 220),
                ((2,),       False, s_keep, s_keep, 0, mid_e, True,  104, 260),
                ((9,),       True,  s_keep, s_keep, 0, alt_exit_e, True, 104, 260),
            ]
            if e0 >= alt_exit_e and m0 < 6:
                east_plans.append((alt_exit_e, 4, 0, res_pb, wpb, sweep_e140))
            else:
                east_plans.append((want_e, 4, 0, res_pb, wpb, sweep_e177))
                east_plans.append((alt_exit_e, 4, 0, res_pb, 0, sweep_e140))
    last_err: Exception | None = None
    for leg_exit_e, ch, km, kpb, wpb, leg_defs in east_plans:
        try:
            seq = run_legs(leg_defs, leg_exit_e, chunk=ch, keep_m=km, keep_pb=kpb, want_pb=wpb)
            print(f"[{label}] fast east-first Attic planned in {len(seq)}f (exit_e={leg_exit_e}, keep_pb={kpb}, {time.monotonic()-t0:.1f}s)", flush=True)
            return seq
        except TimeoutError as exc:
            print(f"[{label}] east plan failed (exit_e={leg_exit_e}): {exc}", flush=True)
            last_err = exc
            env.em.set_state(start)
    plans = [
        (exit_e, [
            ((0, 10), False, save_s, e0,      False, 64, 165),
            ((6, 4),  False, save_s, e_step1, True,  84, 285),
            ((7, 8),  False, save_s, e_step2, True,  84, 305),
            ((2, 9),  True,  res_s,  exit_e,  True,  96, 360),
        ]),
        (exit_e_lo, [
            ((0, 10), False, save_s, e0,                 False, 64, 180),
            ((6, 4),  False, save_s, e_step1,            True,  84, 300),
            ((7, 8),  False, save_s, e_step2,            True,  84, 320),
            ((2,),    False, res_s,  min(exit_e_lo, e_step2), True, 76, 240),
            ((9,),    True,  res_s,  exit_e_lo,          True,  88, 300),
        ]),
        (exit_e_lo, [
            ((0, 10), False, res_s,  e0,      False, 68, 190),
            ((6,),    False, res_s,  e0,      False, 72, 220),
            ((4,),    False, res_s,  e_step1, True,  76, 260),
            ((7,),    False, res_s,  e_step1, True,  76, 260),
            ((8,),    False, res_s,  e_step2, True,  76, 260),
            ((2,),    False, res_s,  e_step2, True,  76, 260),
            ((9,),    True,  res_s,  exit_e_lo, True, 88, 320),
        ]),
    ]
    last_err: Exception | None = None
    for leg_exit_e, leg_defs in plans:
        try:
            seq = run_legs(leg_defs, leg_exit_e)
            print(f"[{label}] fast Attic planned in {len(seq)}f ({time.monotonic()-t0:.1f}s)", flush=True)
            return seq
        except TimeoutError as exc:
            print(f"[{label}] east plan failed (exit_e={leg_exit_e}): {exc}", flush=True)
            last_err = exc
            env.em.set_state(start)
    raise last_err or TimeoutError(f"{label}: fast Attic planner failed")


def play_prkd_attic_to_ocean(session: ControllerSession) -> SuperMetroidState:
    """Fast zero-damage PRKD Attic clear preserving S>=8, M>=5, PB>=4, E>=135 to West Ocean."""
    label = "prkd_attic"
    _enter(session, ROOM_WS_ATTIC, label)
    env = getattr(session, "env", None)
    if env is not None:
        try:
            seq = _plan_prkd_attic_fast(env, label)
            for btns in seq:
                hold(session, 1, *btns, reason=label)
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
    goal="region", goal_x=(448, 462), goal_y=(658, 670), goal_grounded=True,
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
    return _bowling(session, BOWLING_GRAB_PRKD_FAST, "prkd_bowling", fallback=BOWLING_GRAB_PRKD)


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
) -> SuperMetroidState:
    _enter(session, ROOM_BOWLING, label)
    try:
        play_beam(session, grab, label=f"{label}_grab")
    except TimeoutError:
        fb = fallback or grab
        try:
            play_beam(session, fb, label=f"{label}_grab_fb")
        except TimeoutError:
            play_beam(
                session,
                replace(fb, guide=_BOWLING_TWO_HIT_GUIDE, width=max(fb.width, 400), per_cell=60, energy_weight=1.0),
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
    chunk=2,
    width=280,
    per_cell=36,
    speed_weight=10.0,
    watch=((_GRAVITY_ORB_WORD, 0x1000), (0x0CCE, 1)),
    reward=((_GRAVITY_ORB_WORD, 0x1000, 0, 180.0),),
    smooth=False,
    extra_frames=6,
)


def play_gravity_collect(session: ControllerSession) -> SuperMetroidState:
    """Take the Gravity Suit and return once Samus is hers to move again."""
    label = "gravity_suit"
    _enter(session, ROOM_GRAVITY, label)
    # Direct shoot-orb-on-entry + dash into Gravity Suit (~38-42f); falls back to beam.
    env = getattr(session, "env", None)
    got_fast = False
    if env is not None:
        snap = env.em.get_state()
        best_f: int | None = None
        best_shot: int | None = None
        try:
            for shot_f in (0, 2, 4, 6, 8, 10, 12):
                env.em.set_state(snap)
                env.data.update_ram()
                r = RolloutSession(env)
                for f in range(60):
                    if best_f is not None and f >= best_f:
                        break
                    if r.state.collected_items & GRAVITY_MASK:
                        best_f = f
                        best_shot = shot_f
                        break
                    btns = ["LEFT", "B"]
                    if f in (shot_f, shot_f + 1, shot_f + 14):
                        btns.append("X")
                    elif f % 2 == 1 and r.state.vertical_direction == 0:
                        btns.append("L")
                    hold(r, 1, *btns, reason=f"{label}_probe")
        finally:
            env.em.set_state(snap)
            env.data.update_ram()
        if best_shot is not None:
            for f in range(64):
                if session.state.collected_items & GRAVITY_MASK:
                    got_fast = True
                    break
                btns = ["LEFT", "B"]
                if f in (best_shot, best_shot + 1, best_shot + 14):
                    btns.append("X")
                elif f % 2 == 1 and session.state.vertical_direction == 0:
                    btns.append("L")
                hold(session, 1, *btns, reason=f"{label}_direct")
    if not got_fast:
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
    chunk=2,
    width=260,
    per_cell=36,
    speed_weight=10.0,
    watch=((_GRAVITY_DOOR_WORD, 0x1000), (0x0CCE, 1)),
    reward=((_GRAVITY_DOOR_WORD, 0x1000, 8, 80.0), (_GRAVITY_DOOR_WORD, 0x1000, 0, 160.0)),
    smooth=False,
    extra_frames=6,
)


def play_gravity_to_ocean(session: ControllerSession) -> SuperMetroidState:
    """Leave the suit room west into West Ocean."""
    label = "gravity_exit"
    _enter(session, ROOM_GRAVITY, label)
    # Shoot the west blue door on frame 1..4 while sprinting left (~32f vs 52f beam).
    env = getattr(session, "env", None)
    if env is not None:
        snap = env.em.get_state()
        best_f: int | None = None
        best_sf: int | None = None
        try:
            for sf in (0, 1, 2, 3, 4, 5):
                env.em.set_state(snap)
                env.data.update_ram()
                r = RolloutSession(env)
                for f in range(52):
                    if best_f is not None and f >= best_f:
                        break
                    if r.state.room_id != ROOM_GRAVITY or r.state.game_state != 8:
                        best_f = f
                        best_sf = sf
                        break
                    btns = ["LEFT", "B"]
                    if f in (sf, sf + 1, sf + 16):
                        btns.append("X")
                    elif f % 2 == 1 and r.state.vertical_direction == 0:
                        btns.append("L")
                    hold(r, 1, *btns, reason=f"{label}_probe")
        finally:
            env.em.set_state(snap)
            env.data.update_ram()
        if best_sf is not None:
            for f in range(56):
                if session.state.room_id != ROOM_GRAVITY or session.state.game_state != 8:
                    return wait_ordinary_room(session, ROOM_WEST_OCEAN, settle_frames=_DOOR_SETTLE, label=label)
                btns = ["LEFT", "B"]
                if f in (best_sf, best_sf + 1, best_sf + 16):
                    btns.append("X")
                elif f % 2 == 1 and session.state.vertical_direction == 0:
                    btns.append("L")
                hold(session, 1, *btns, reason=f"{label}_direct")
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
    "play_attic_to_ocean",
    "play_basement_to_main",
    "play_bowling_to_gravity",
    "play_geemer_to_bowling",
    "play_gravity_collect",
    "play_gravity_to_ocean",
    "play_main_to_attic",
    "play_ocean_to_pancakes",
    "play_pancakes_to_geemer",
    "play_prkd_main_to_west_super",
    "play_prkd_west_super",
    "play_prkd_attic_to_ocean",
    "play_prkd_bowling_to_gravity",
    "play_prkd_gravity_to_ocean",
    "play_prkd_west_super_to_attic",
]
