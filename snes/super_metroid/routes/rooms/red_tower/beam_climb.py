"""Red Tower first ascent (0xA253 -> 0xA2F7) as searched climbing legs.

Replaces the scripted ice-Ripper climb (:func:`~super_metroid.routes.rooms.red_tower.red_stack.play_first_red_ascent`,
still used by V10), refill included. The refill runs with no fixed waits:
Supers are selected on the way to the green hatch and Samus runs straight into
the station. Two beam legs then read the live Rippers and shot blocks, so
nothing waits on a fixed frame. The footing rule
(:func:`~super_metroid.routes.skills.beam.follow`) is what keeps it clean: no
leg may fall below its last ground or wall kick, and a jump that gains no height
costs score.
"""

from __future__ import annotations

from typing import Any

import numpy as np

from super_metroid.ram import SuperMetroidState
from super_metroid.routes.controller_common import (
    hold,
    hold_until,
    require_room,
    wait_ordinary_room,
)
from super_metroid.routes.rooms.rooms import ROOM_HELLWAY, ROOM_RED_TOWER
from super_metroid.routes.runtime import ControllerSession
from super_metroid.routes.skills.beam import BeamSpec, beam_search, chord, play_beam, play_climb

_CHORDS = ("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B", "U+X", "U+A+X", "X")
_WIDTH_BLOCKS = 16
_LEVEL_DATA = 0x10002
# Blocks the climb has to open: the two 2x2 shot blocks under y=1600, the shot
# row at y=1584, the hatch under the top room and the Hellway door cap.
_SHOT_BLOCKS = ((102, 9), (104, 9), (99, 4), (10, 7), (6, 14))
_BLOCK_WORDS = tuple(_LEVEL_DATA + 2 * (row * _WIDTH_BLOCKS + col) for row, col in _SHOT_BLOCKS)
# Frozen-Ripper timers (enemy slots) and those blocks make two seats distinct.
_WATCH = tuple((0x0F78 + slot * 0x40 + 0x26, 90) for slot in (0, 1, 2, 3, 5, 6, 7, 8)) + tuple(
    (word, 0x1000) for word in _BLOCK_WORDS
)
_OPENED = tuple((word, 0x1000, 0, 60.0) for word in _BLOCK_WORDS)
# Room pixels, bottom-left door to the top-right door.
_PATH = (
    (39, 2443), (150, 2420), (205, 2330), (180, 2200), (120, 2100), (130, 2000),
    (152, 1925), (150, 1880), (110, 1830), (96, 1770), (110, 1720), (160, 1700),
    (160, 1620), (150, 1590), (128, 1560), (128, 1500), (90, 1460), (60, 1420),
    (80, 1350), (130, 1300), (200, 1230), (215, 1180), (190, 1110), (150, 1040),
    (160, 960), (160, 890), (130, 830), (96, 770), (96, 720), (130, 650),
    (160, 600), (110, 540), (95, 480), (120, 400), (130, 300), (130, 200),
    (128, 150), (150, 120), (200, 130), (250, 139),
)


def _leg(first: int, last: int, goal_y: tuple[int, int], **kw) -> BeamSpec:
    spec = dict(
        room=ROOM_RED_TOWER, guide=_PATH[first:last], chords=_CHORDS, goal_x=(20, 240), goal_y=goal_y,
        chunk=3, width=400, per_cell=40, tube=72.0, max_frames=900, extra_frames=15,
        watch=_WATCH, reward=_OPENED, smooth=True,
        max_drop=32, miss_cost=60.0, footing_quota=0.25,
    )
    return BeamSpec(**(spec | kw))


# Two legs. A leg ends the moment it touches its goal box, often mid-air, so each
# extra split bought a jump to nowhere: four legs 854f, these two (or one) 772f.
RED_CLIMB_LEGS = (
    _leg(0, 16, (1350, 1550)),
    _leg(14, 40, (80, 200), goal="door", goal_x=(220, 300), max_frames=1800),
)


_ROOM_REFILL = 0xA618
_SUPERS = 2


def _refill_on_the_run(session: ControllerSession) -> None:
    """Sloaters energy station and back, never standing still for a menu or a dock."""
    label = "red_refill"
    shot_at = None
    for frame in range(420):
        state = session.state
        if state.room_id == _ROOM_REFILL:
            break
        keys = ["LEFT", "B"]
        if state.selected_item != _SUPERS:
            keys += ["SELECT"] if frame % 2 == 0 else []
        elif state.samus_x <= 120 and (shot_at is None or frame - shot_at > 60):
            keys.append("X")
            shot_at = frame
        hold(session, 1, *keys, reason=f"{label}_hatch")
    else:
        raise TimeoutError(f"{label}: green hatch never let her through: {session.state}")
    wait_ordinary_room(session, _ROOM_REFILL, label=label)
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_beam")
    # The station grabs her only while she keeps pushing into it, then fills at once.
    hold_until(
        session, lambda s: s.health >= s.max_health, "LEFT", "B", timeout=480, reason=f"{label}_station"
    )
    hold_until(session, lambda s: s.samus_x >= 150, "RIGHT", reason=f"{label}_exit")
    hold_until(session, lambda s: s.samus_y <= 112, "A", reason=f"{label}_ledge_jump")
    hold_until(session, lambda s: s.samus_x >= 177, "RIGHT", reason=f"{label}_cross_ledge")
    hold(session, 1, "X", reason=f"{label}_blue_hatch")
    hold_until(session, lambda s: s.room_id == ROOM_RED_TOWER, "RIGHT", "B", "X", reason=f"{label}_return")
    wait_ordinary_room(session, ROOM_RED_TOWER, label=label)


def play_red_ascent_searched(session: ControllerSession) -> SuperMetroidState:
    """Refill at the Sloaters station, then climb to Hellway on searched legs."""
    label = "red_ascent_searched"
    require_room(session, ROOM_RED_TOWER, label)
    _refill_on_the_run(session)
    started = session.frame
    play_climb(session, RED_CLIMB_LEGS, label=label)
    print(f"[{label}] refill done at frame {started}; climb {session.frame - started}f to the door", flush=True)
    return wait_ordinary_room(session, ROOM_HELLWAY, settle_frames=320, label=label)


# ---------------------------------------------------------------- PRKD
# The same shaft from the Noob Bridge door (middle left) with neither Ice nor
# Hi-Jump: wall kicks between live Rippers. The hatch under the top room has to
# be open on arrival (a mid-air shot ends the spin, and with it the wall kicks),
# so it is shot from the last ledge and the climb chases the beam: the game
# deletes a shot that gets 64px above the screen. The ledge shot and the left-
# wall line above it come from the PRKD reference run (ShinyZeni, NmMx9s-77Qo).
_NO_SHOT = tuple(c for c in _CHORDS if "X" not in c)
_HATCH = _BLOCK_WORDS[3]
_SHOT_TYPE, _SHOT_DIR = 0x0C18, 0x0C04  # first projectile slot
_BEAM_FLYING = (_SHOT_TYPE, 0x100, 0x90)
_FACING, _FACING_RIGHT = 0x0A1E, 8
_PRKD_ENTRY = ((39, 1163), (80, 1140), (120, 1085), (130, 1040), (140, 990), (160, 940),
               (160, 885), (130, 830))
_PRKD_TO_LEDGE = ((160, 885), (130, 830), (96, 770), (105, 725), (140, 660), (145, 590),
                  (135, 560), (113, 587))
_PRKD_SHAFT = ((113, 587), (105, 558), (92, 522), (87, 480), (88, 445), (87, 410), (86, 372),
               (87, 345), (90, 305), (94, 262), (107, 222), (120, 196), (133, 178), (136, 155),
               (140, 138), (172, 139))
_PRKD_OUT = ((135, 139), (168, 139), (210, 139), (250, 139))

PRKD_LEDGE_LEGS = (
    _leg(0, 0, (760, 880), guide=_PRKD_ENTRY),
    _leg(0, 0, (586, 589), guide=_PRKD_TO_LEDGE, chords=_NO_SHOT, goal_x=(110, 117),
         goal_grounded=True, watch=(), reward=(), extra_frames=9),
)
PRKD_SHAFT_LEG = _leg(
    0, 0, (90, 150), guide=_PRKD_SHAFT, chords=_NO_SHOT, goal_x=(40, 230), max_frames=420,
    watch=((_HATCH, 0x1000), (0x0B78, 32), (_SHOT_TYPE, 0x100)),
    reward=((_HATCH, 0x1000, 0, 200.0), (*_BEAM_FLYING, 150.0)),
    need=(_BEAM_FLYING, (_HATCH, 0x1000, 0)),
)
PRKD_DOOR_LEG = _leg(0, 0, (80, 200), guide=_PRKD_OUT, goal="door", goal_x=(220, 300),
                     max_frames=600, width=200)

_LEDGE_WAITS = range(0, 61, 2)
_FIRE_FRAMES = 24
# By then the beam is past the Ripper that patrols beside the ledge.
_PAST_LEDGE_RIPPER = 14


def _word(env: Any, addr: int) -> int:
    ram = env.data.memory.blocks[0x7E0000]
    return int(ram[addr]) | int(ram[addr + 1]) << 8


def _flying(env: Any) -> bool:
    addr, div, want = _BEAM_FLYING
    return _word(env, addr) // div == want


def _look_ahead(env: Any, action: np.ndarray) -> None:
    env.em.set_button_mask(action, 0)
    env.em.step()


def _fire_up(env: Any, wait: int) -> list[np.ndarray] | None:
    """Step to a straight-up shot in the hatch column; the buttons, or None if no shot."""
    # The beam leaves two pixels to the side she faces; the column starts at x=112.
    turn = _word(env, _FACING) & 0xFF == _FACING_RIGHT and _word(env, 0x0AF6) > 112
    actions = [chord("L")] if turn else []
    actions += [chord("-")] * wait
    for action in actions:
        _look_ahead(env, action)
    for frame in range(_FIRE_FRAMES):
        # Up first, then a fresh Shot press: both at once fire sideways.
        actions.append(chord("U" if frame % 2 == 0 else "U+X"))
        _look_ahead(env, actions[-1])
        if _flying(env) and _word(env, _SHOT_DIR) & 0xF in (0, 9):
            return actions
    return None


def _shoot_hatch_and_climb(session: ControllerSession, *, label: str) -> None:
    """From the ledge, take the first shot a searched climb can follow into the top room."""
    env = getattr(session, "env", None)
    if env is None:
        raise RuntimeError(f"{label}: the hatch shot search needs a session with an emulator (.env)")
    ledge = env.em.get_state()
    plan = None
    for wait in _LEDGE_WAITS:
        env.em.set_state(ledge)
        shot = _fire_up(env, wait)
        if shot is None:
            continue
        fired = env.em.get_state()
        for _ in range(_PAST_LEDGE_RIPPER):
            _look_ahead(env, chord("-"))
        if not _flying(env):
            continue
        hits = beam_search(fired, PRKD_SHAFT_LEG, keep=1, log=lambda line: print(f"[{label}]{line}", flush=True))
        if hits:
            plan = (wait, [*shot, *hits[0].actions])
            break
        print(f"[{label}] shot after {wait}f on the ledge lost to a Ripper or left the screen", flush=True)
    env.em.set_state(ledge)
    if plan is None:
        raise TimeoutError(f"{label}: no ledge shot reached the hatch from {session.state}")
    wait, actions = plan
    print(f"[{label}] waited {wait}f on the ledge for a shot the Rippers let through", flush=True)
    for action in actions:
        session.step(action, label)
    if _word(env, _HATCH) // 0x1000 or session.state.samus_y > PRKD_SHAFT_LEG.goal_y[1]:
        raise RuntimeError(f"{label}: live replay left the beam plan: {session.state}")


def play_prkd_red_ascent(session: ControllerSession) -> SuperMetroidState:
    """PRKD: climb from the Noob Bridge door to Hellway on wall kicks and one ledge shot."""
    label = "prkd_red_ascent"
    require_room(session, ROOM_RED_TOWER, label)
    started = session.frame
    for number, spec in enumerate(PRKD_LEDGE_LEGS, start=1):
        play_beam(session, spec, label=f"{label}_{number}")
    _shoot_hatch_and_climb(session, label=f"{label}_hatch")
    play_beam(session, PRKD_DOOR_LEG, label=f"{label}_door")
    print(f"[{label}] {session.frame - started}f to the door, E={session.state.health}", flush=True)
    return wait_ordinary_room(session, ROOM_HELLWAY, settle_frames=320, label=label)


__all__ = ["RED_CLIMB_LEGS", "play_prkd_red_ascent", "play_red_ascent_searched"]
