"""Tourian after the Metroid rooms (rows 320-327) as searched legs.

Replaces the human tape slices between Metroid Room 4 and Rinka Shaft. Each
traversal searches from its live snapshot
(:func:`~super_metroid.routes.skills.beam.play_door_leg`); only room geometry is
fixed here. Nothing writes RAM.
"""

from __future__ import annotations

from collections.abc import Callable

import numpy as np

from super_metroid.plm import snapshot_plms
from super_metroid.ram import SuperMetroidState, read_wram_u8, read_wram_u16
from super_metroid.routes.controller_common import MORPH_POSES, hold, require_room, wait_ordinary_room
from super_metroid.routes.kpdr.tourian.metroid_rooms import drain_by_big_boy
from super_metroid.routes.runtime import ControllerSession
from super_metroid.routes.skills.beam import (
    BeamSpec,
    beam_search,
    chord,
    play_beam,
    play_door_leg,
    smooth_actions,
    with_pumps,
)
from super_metroid.routes.skills.race import RolloutSession, race

ROOM_HOPPER = 0xDC19
ROOM_DUST_TORIZO = 0xDC65
ROOM_BIG_BOY = 0xDCB1
ROOM_SEAWEED = 0xDCFF
ROOM_RECHARGE = 0xDD2E
ROOM_EYE_DOOR = 0xDDC4
ROOM_RINKA = 0xDDF3
_ITEM_SUPER = 2

_DOOR_SETTLE = 340
# Space Jump and Screw Attack are on: a jump chord held in a spin flies, and the
# shots open the blue hatches.
_EAST = ("-", "R", "R+B", "R+A", "R+A+B", "A", "L", "L+A", "D", "R+X", "R+A+X", "R+B+X", "R+A+B+X", "X")
_WEST = ("-", "L", "L+B", "L+A", "L+A+B", "A", "R", "R+A", "D", "L+X", "L+A+X", "L+B+X", "L+A+B+X", "X")


def _door(
    room: int, guide: tuple[tuple[int, int], ...], chords: tuple[str, ...], goal_x: tuple[int, int],
    goal_y: tuple[int, int] = (100, 180), *, tube: float = 70.0, max_frames: int = 600, max_damage: int = 0,
) -> BeamSpec:
    return BeamSpec(
        room=room, guide=guide, chords=chords, goal="door", goal_x=goal_x, goal_y=goal_y,
        chunk=3, width=250, per_cell=40, tube=tube, max_frames=max_frames, max_damage=max_damage,
        energy_weight=12.0, smooth=True,
    )


# Hopper Room: fall in from the ceiling hatch and go west, low past the
# Sidehoppers or high over them. One hit is allowed.
HOPPER_WEST = (
    _door(ROOM_HOPPER, ((361, 95), (350, 139), (300, 150), (200, 150), (100, 139), (20, 139)),
          _WEST, (-10, 30), max_damage=30),
    _door(ROOM_HOPPER, ((361, 95), (320, 80), (220, 70), (120, 80), (60, 120), (20, 139)),
          _WEST, (-10, 30), max_damage=30),
    BeamSpec(
        room=ROOM_HOPPER,
        guide=((361, 95), (300, 145), (190, 110), (90, 139), (20, 139)),
        chords=_WEST,
        goal="door",
        goal_x=(-10, 30),
        goal_y=(100, 180),
        chunk=2,
        width=220,
        per_cell=36,
        tube=85.0,
        max_frames=280,
        max_damage=45,
        energy_weight=6.0,
        smooth=True,
    ),
)
# Dust Torizo Room: a straight corridor with a dip around the statue.
DUST_WEST = (
    _door(ROOM_DUST_TORIZO, ((471, 142), (400, 150), (300, 150), (200, 150), (120, 130), (60, 132), (20, 139)),
          with_pumps(_WEST), (-10, 30)),
)
# Big Boy Room after the drain: west over the mid-room pillar and up the shot
# block stairs to the hatch, high or along the floor.
_STAIRS = _WEST + ("L+r+X", "r+X", "U+X", "L+A+U+X")
BIG_BOY_EXIT = (
    _door(ROOM_BIG_BOY, ((435, 179), (365, 150), (300, 110), (230, 140), (150, 180), (101, 180), (80, 160),
                         (57, 139), (20, 110)),
          _STAIRS, (-10, 30), (60, 180), max_frames=800),
    _door(ROOM_BIG_BOY, ((435, 179), (365, 130), (300, 100), (200, 100), (120, 110), (70, 125), (20, 110)),
          _STAIRS, (-10, 30), (60, 180), max_frames=800),
)
# Seaweed Room, east hatch down the shaft to the Recharge hatch at the bottom left.
SEAWEED_DOWN = (
    _door(ROOM_SEAWEED, ((216, 125), (170, 145), (157, 220), (157, 390), (137, 440), (95, 443), (71, 390),
                         (20, 395)),
          _WEST + ("L+D", "R+D"), (-10, 30), (360, 430), max_frames=700),
)


# Tourian Recharge: the Missile station faces the door, the Energy station is
# beyond it and is used from its far side. Both legs hop the stations.
STATION_ENERGY_SEAT = BeamSpec(
    room=ROOM_RECHARGE, guide=((165, 171), (150, 105), (100, 110), (55, 140), (72, 171)),
    chords=_WEST + ("R+A+B",), goal_x=(56, 79), goal_y=(165, 176), goal_grounded=True,
    chunk=3, width=250, per_cell=40, tube=70.0, max_frames=400, smooth=True,
)
RECHARGE_EXIT = (
    _door(ROOM_RECHARGE, ((75, 171), (95, 125), (150, 110), (200, 140), (236, 139)), _EAST, (225, 260)),
)


# Seaweed Room, bottom west hatch east through the seaweed to just short of the
# red hatch, beam selected so shots clear the way. A beam cannot wait out an
# opening hatch, so the Super and the hops after it are raced.
SEAWEED_APPROACH = BeamSpec(
    room=ROOM_SEAWEED, guide=((39, 395), (100, 398), (125, 420), (140, 443), (140, 400), (150, 388), (170, 403)),
    chords=_EAST + ("D+X", "U+R+X", "R+D+X"), goal_x=(158, 190), goal_y=(380, 420),
    chunk=3, width=300, per_cell=40, tube=60.0, max_frames=500, smooth=True,
)
_HATCH_RUNS = tuple(
    (fire, hop_at, hop) for fire in range(160, 224, 3)
    for hop_at, hop in ((0, 0), *((x, n) for x in (175, 190, 205, 215, 222) for n in (2, 8, 14, 20, 28)))
)
# Eye Door Room, west hatch to just short of the Gadora. No shots: a Super is
# already selected for the eye.
_FLY_EAST = ("-", "R", "R+B", "R+A", "R+A+B", "A", "L", "L+A", "D")
EYE_APPROACH = tuple(
    BeamSpec(room=ROOM_EYE_DOOR, guide=guide, chords=with_pumps(_FLY_EAST), goal_x=(864, 892), goal_y=(110, 165),
             chunk=3, width=250, per_cell=40, tube=75.0, max_frames=420, energy_weight=12.0, smooth=True)
    for guide in (
        ((39, 141), (140, 90), (238, 70), (343, 70), (470, 120), (560, 105), (677, 70), (760, 95), (878, 139)),
        ((39, 141), (140, 100), (300, 100), (450, 110), (600, 105), (750, 100), (878, 139)),
    )
)
# After the kill: onto the ledge before the hatch while the body falls away,
# then through the blue shell it leaves.
EYE_LEDGE = BeamSpec(
    room=ROOM_EYE_DOOR, guide=((930, 150), (945, 110), (975, 139)), chords=_FLY_EAST + ("L+B",),
    goal_x=(955, 992), goal_y=(130, 148), goal_grounded=True, chunk=3, width=200, per_cell=40, tube=80.0,
    max_frames=240, smooth=True,
)
EYE_EXIT = _door(ROOM_EYE_DOOR, ((975, 139), (1000, 139), (1020, 139)), _EAST, (985, 1040), (100, 180),
                 max_frames=240)
# The Gadora wakes as Samus nears it. Race where to stand, how long to jump and
# how many frames into the open eye to fire.
_GADORA_BODY = 0xDB56
_GADORA_OPEN = 0xD846
_GADORA_DYING = frozenset({0xD8D7, 0xD8DB, 0xC4B8})
_EYE_SHOTS = tuple(
    (stand, jump, lag) for stand in (880, 892, 905, 920, 940) for jump in (0, 6, 12, 20) for lag in range(0, 40, 2)
)


def _plm(session: ControllerSession, plm_id: int) -> int | None:
    """Instruction pointer of the first live PLM ``plm_id``, or None."""
    for plm in snapshot_plms(session.env.get_ram()):
        if plm["id"] == plm_id:
            return plm["inst"]
    return None


def _eye_dead(session: ControllerSession) -> bool:
    inst = _plm(session, _GADORA_BODY)
    return inst is None or inst in _GADORA_DYING


def _shoot_eye(session: ControllerSession, shot: tuple[int, int, int]) -> None:
    """One race trial: walk to ``stand``, then jump and fire on the open eye."""
    stand, jump, lag = shot
    opened = None
    for frame in range(300):
        if _eye_dead(session):
            return
        if opened is None and _plm(session, _GADORA_BODY) == _GADORA_OPEN:
            opened = frame
        keys = ("RIGHT", "B") if session.state.samus_x < stand else ()
        if opened is not None:
            age = frame - opened
            keys += ("A",) if age < jump else ()
            keys += ("X",) if age == lag else ()
            if age > lag + 40:
                break
        hold(session, 1, *keys, reason="tourian_eye")
    raise TimeoutError("tourian_eye: missed")


def _select_running(session: ControllerSession, item: int, direction: str, label: str) -> None:
    """Tap Select on alternate frames, without giving up the run, until ``item`` is chosen."""
    for frame in range(24):
        if session.state.selected_item == item:
            return
        hold(session, 1, direction, "B", *(("SELECT",) if frame % 2 == 0 else ()), reason=label)
    raise RuntimeError(f"{label}: could not select item {item}: {session.state}")


def _runs_east(session: ControllerSession) -> bool:
    start = session.state.samus_x
    for _ in range(24):
        state = hold(session, 1, "RIGHT", "B", reason="door_leg_ready")
    return state.samus_x >= start + 16


def _use_station(
    session: ControllerSession, toward: str, full: Callable[[SuperMetroidState], bool], label: str,
) -> None:
    """Hold into the station until its stock is full; the access animation is forced."""
    for _ in range(480):
        if full(session.state):
            return
        hold(session, 1, toward, reason=label)
    raise TimeoutError(f"{label}: the station never filled: {session.state}")


def _runs_west(session: ControllerSession) -> bool:
    """Whether Samus makes ground west from the settle: a hatch can close on her."""
    start = session.state.samus_x
    state = hold(session, 1, "LEFT", reason="door_leg_ready")
    for _ in range(30):
        state = hold(session, 1, "LEFT", "B", reason="door_leg_ready")
    return state.samus_x <= start - 16


def _enter(session: ControllerSession, room: int, label: str, *, keep_selected: int | None = None) -> None:
    require_room(session, room, label)
    state = session.state
    if state.game_state != 8 or state.door_transition:
        raise RuntimeError(f"{label}: entry must have settled: {state}")
    if state.selected_item and state.selected_item != keep_selected:
        hold(session, 1, "Y", reason=f"{label}_item_cancel")


def play_hopper_room_searched(session: ControllerSession) -> SuperMetroidState:
    """Row 320: west through the Hopper Room."""
    _enter(session, ROOM_HOPPER, "hopper")
    return play_door_leg(session, HOPPER_WEST, ROOM_DUST_TORIZO, label="hopper", settle_frames=_DOOR_SETTLE,
                         ready=_runs_west)


def play_dust_torizo_searched(session: ControllerSession) -> SuperMetroidState:
    """Row 321: west through the Dust Torizo Room into Big Boy's room."""
    _enter(session, ROOM_DUST_TORIZO, "dust_torizo")
    return play_door_leg(session, DUST_WEST, ROOM_BIG_BOY, label="dust_torizo", settle_frames=_DOOR_SETTLE,
                         keep=24, ready=_runs_west)


def play_big_boy_searched(session: ControllerSession) -> SuperMetroidState:
    """Rows 322-323: the Baby's drain, then a searched way out west."""
    _enter(session, ROOM_BIG_BOY, "big_boy")
    if not drain_by_big_boy(session, "big_boy"):
        raise RuntimeError(f"big_boy: left the room before the drain ended: {session.state}")
    return play_door_leg(session, BIG_BOY_EXIT, ROOM_SEAWEED, label="big_boy_exit",
                         settle_frames=_DOOR_SETTLE, keep=12, ready=_runs_west)


# sm_rev enemy_shitroid.c, Shitroid_Func_4/10/12/13. The trigger is the
# camera's left edge reaching 512 (usually Samus x672). Both exits must
# wait for the Sidehopper meal. Crossing x512 afterwards starts pursuit.
_LOCK_SCROLL = 0xCD21
_POCKET_X = 761
_FAST_RUN_LEAD = 60
_BABY_AI = 0x0FA8
_BABY_ASLEEP = 0xEFE6
_BABY_FEEDING = 0xF0E6
_BABY_RISING = 0xF138
_BABY_TIMER = 0x0FB2
_BABY_FRAME = 0x0FA4
_GAMEPLAY_TICK = 0x05B6
_SPEED_DIVISOR = 0x0A66

# From the entry to the first frame west of x 672, the fastest way a search finds.
BABY_WAKE = BeamSpec(
    room=ROOM_BIG_BOY, guide=((984, 108), (941, 187), (880, 187), (790, 187), (700, 187), (655, 187)),
    chords=("-", "L", "L+B", "L+A", "L+A+B", "A", "R", "D"), goal_x=(500, 671), goal_y=(60, 210),
    chunk=2, width=300, per_cell=40, tube=60.0, max_frames=240, energy_weight=12.0, smooth=True,
)
# Fast no-damage wake for the Baby skip: keeps distinct _BABY_FRAME phases so
# the fastest x727 release phase can be chosen without idle entry padding.
_BABY_SKIP_WAKE = BeamSpec(
    room=ROOM_BIG_BOY,
    guide=((984, 132), (941, 187), (880, 187), (790, 187), (710, 187), (665, 187)),
    chords=with_pumps(BABY_WAKE.chords + ("L+X", "L+B+X", "L+A+B+X")),
    goal_x=(500, 671), goal_y=(60, 210),
    chunk=2, width=300, per_cell=40, tube=80.0, max_frames=140, extra_frames=8,
    no_damage=True, watch=((_BABY_FRAME, 1),), smooth=False,
)
# Energy Mother Brain's rainbow can drain (300 on the record run) and still leave Samus alive.
SKIP_RECHARGE_ENERGY = 340


class _Recorder(RolloutSession):
    """A trial session that keeps every button press, to replay on the live one."""

    def __init__(self, env: object) -> None:
        super().__init__(env)
        self.pressed: list[np.ndarray] = []

    def step(self, action: np.ndarray, reason: str) -> SuperMetroidState:
        self.pressed.append(np.array(action))
        return super().step(action, reason)


def _frames_to_unlock(env: object, limit: int = 1500) -> int | None:
    """Frames until the camera lock opens if Samus stands still; looks ahead and restores."""
    snap = env.em.get_state()
    idle = np.zeros(12, dtype=np.int8)
    try:
        for frame in range(limit):
            env.data.update_ram()
            if frame > 30 and read_wram_u8(env, _LOCK_SCROLL) == 1:
                return frame
            env.step(idle)
        return None
    finally:
        env.em.set_state(snap)
        env.data.update_ram()


def _play_hits(session: ControllerSession, spec: BeamSpec, label: str, keep: int = 1) -> list[np.ndarray]:
    """Fastest hits from the live frame, fewest frames first; nothing is played."""
    env = session.env
    start = env.em.get_state()
    hits = beam_search(start, spec, keep=keep, log=lambda line: print(f"[{label}]{line}", flush=True))
    env.em.set_state(start)
    env.data.update_ram()
    return [hit.actions for hit in hits]


def _see_baby_wake(session: ControllerSession, label: str) -> None:
    """Keep west until the Baby sees the camera reach x512.

    A wake leg that ends on its first frame west of x 672 leaves ``$0FA8``
    asleep for one more frame (PRKD v4 R191 entry after the R146 Missile chain).
    """
    for _ in range(4):
        if read_wram_u16(session.env, _BABY_AI) != _BABY_ASLEEP:
            return
        hold(session, 1, "LEFT", reason=f"{label}_wake_tick")
    raise RuntimeError(f"{label}: the Baby slept through the run: {session.state}")


def _baby_approach(trial: _Recorder, fire: int, jump: int, height: int) -> bool:
    """Race a dust shot and the jumps before the camera lock, moving on frame one."""
    run, hop = chord("L+B"), chord("L+B+A")
    previous = stuck = held = 0
    for _ in range(220):
        if read_wram_u16(trial.env, _BABY_AI) != _BABY_ASLEEP:
            # Func_10 shakes the Baby using (frame_counter & 6) >> 1.
            # These wake phases leave it at x727 on release. At x726/728
            # it cuts inside the final jump even with identical Samus motion.
            return read_wram_u16(trial.env, _BABY_FRAME) % 4 in (0, 3)
        x = trial.state.samus_x
        stuck = stuck + 1 if x == previous else 0
        previous = x
        if not held and (stuck >= 3 or (x <= jump and trial.state.movement_type == 1)):
            held = height
            jump = 760 if x > 800 else 0
        action = hop if held else run
        if fire and x <= fire:
            action = action | chord("X")
            fire = 0
        trial.step(action, "baby_approach")
        held = max(0, held - 1)
    return False


def _baby_lineup(trial: _Recorder) -> tuple[int, int]:
    """Cross the corpse during the lock and plant against the step at x571."""
    env = trial.env

    def wait_for(ai: int, timer: int, limit: int) -> int:
        for elapsed in range(limit):
            if read_wram_u16(env, _BABY_AI) == ai and read_wram_u16(env, _BABY_TIMER) == timer:
                return elapsed
            hold(trial, 1, reason="baby_camera_lock")
        raise TimeoutError(f"baby_skip: missed AI {ai:04x} timer {timer}")

    hold(trial, 90, "RIGHT", "B", reason="baby_east_pocket")
    meal = wait_for(_BABY_FEEDING, 115, 800)
    # The dust at x664 may still be standing after a searched wake; clear it
    # first, then overshoot the step and turn off its west face for the same
    # subpixel start.
    hold(trial, 2, "LEFT", "B", "X", reason="baby_clear_dust")
    for jump, run in ((30, 48), (22, 66)):
        hold(trial, jump, "LEFT", "B", "A", reason="baby_cross_hopper")
        hold(trial, run, "LEFT", "B", reason="baby_cross_hopper")
    hold(trial, 40, "RIGHT", "B", reason="baby_plant")
    hold(trial, 8, "LEFT", "B", reason="baby_turn")
    rise = wait_for(_BABY_RISING, 19, 140)
    state = trial.state
    if (state.samus_x, state.samus_y, state.enemy0_x) != (568, 187, 727):
        raise RuntimeError(f"baby_skip: missed the run-up: {state}")
    return meal, rise


def _baby_dodge(trial: _Recorder) -> None:
    """Jump over the returning Baby, cut the vines, then morph into the hatch.

    Lag varies even on identical jumps. Hold edges through repeated $05B6
    ticks, in particular during the destruction of the bottom row of vines.
    """
    def press(keys: str, count: int = 1) -> None:
        action = chord(keys)
        tick = read_wram_u16(trial.env, _GAMEPLAY_TICK)
        for _ in range(count * 6):
            trial.step(action, "baby_dodge")
            now = read_wram_u16(trial.env, _GAMEPLAY_TICK)
            if now != tick:
                tick = now
                count -= 1
                if not count:
                    return
        raise TimeoutError("baby_skip: gameplay stopped during the dodge")

    def west_to(x: int, keys: str = "L+B") -> None:
        for _ in range(50):
            if trial.state.samus_x <= x:
                return
            press(keys)
        raise TimeoutError(f"baby_skip: stuck east of x{x}")

    # Jump at the last safe step. Shoot across the lower vines on the
    # descent, then brake as the Baby passes overhead.
    west_to(444)
    press("L+B+A", 14)
    west_to(291)
    press("L+B+X")
    west_to(245)
    press("R+B", 2)
    press("L+B", 14)

    # Two wide loops. Clear the upper vines, then turn back until the
    # Baby is below us before crossing it again.
    press("L+B+A", 23)
    west_to(182)
    press("L+B+X")
    west_to(143)
    press("R+B", 20)
    press("L+B")
    press("L+B+A", 22)
    west_to(101)
    press("L+B+X")

    # Short hop over the crumbling bottom row. Break spin at x80 and
    # shoot down. Feather left twice to land just ahead of the claws.
    press("L+B")
    press("L+B+A", 8)
    west_to(80, "-")
    west_to(70, "D")
    press("D+X")
    press("-")
    for _ in range(2):
        press("L+B+A", 2)
        press("A")
    west_to(54, "L+B+A")
    press("L+B+X")

    # Hop onto the lip. A second, tiny jump draws the Baby up. The last
    # Down edge tucks Samus into the hatch while it is still rising.
    west_to(42, "L+A")
    west_to(31, "D")
    west_to(28, "L+B+X")
    press("L+B+A", 2)
    press("A")
    press("D", 4)
    press("A")
    press("D")


def _skip_trial(trial: _Recorder) -> tuple[int, int]:
    energy = trial.state.health
    waits = _baby_lineup(trial)
    _baby_dodge(trial)
    # Shitroid_Touch can still attach during fadeout. That leaves a
    # persistent horizontal speed penalty even if most energy survives.
    state = wait_ordinary_room(trial, ROOM_SEAWEED, settle_frames=_DOOR_SETTLE, label="baby_skip")
    if state.health != energy or read_wram_u16(trial.env, _SPEED_DIVISOR):
        raise RuntimeError(f"baby_skip: grabbed during the crossing: {state}")
    if not _walks_on(RolloutSession(trial.env)):
        raise RuntimeError(f"baby_skip: bad Seaweed leave: {state}")
    return waits


def _walks_on(session: ControllerSession) -> bool:
    """Whether Samus gets clear of the hatch: she lands from the escape in a spin, so give her a second."""
    start = session.state.samus_x
    for _ in range(60):
        state = hold(session, 1, "LEFT", "B", reason="door_leg_ready")
    return state.samus_x <= start - 24


def _caught_and_free(session: ControllerSession, label: str) -> None:
    """Run west into the Baby's dive, take the drain, and return the frame Samus can move again.

    The drain animation (pose 232) and the Baby's hover afterwards are scripted;
    Samus is free long before the Baby leaves the room, and the way west is clear.
    """
    prev, stuck, hop, held = -1, 0, 0, False
    for _ in range(2600):
        state = session.state
        if state.room_id != ROOM_BIG_BOY:
            raise RuntimeError(f"{label}: left the room during the drain: {state}")
        if state.pose in (232, 233):
            held = True
        if held and state.pose not in (232, 233) and state.game_state == 8:
            return
        stuck = stuck + 1 if state.samus_x == prev else 0
        prev = state.samus_x
        if held or state.health <= 1:
            hold(session, 1, reason=f"{label}_drain")
            continue
        if stuck >= 3 and not hop:
            hop = 22
        keys: tuple[str, ...] = ("LEFT", "B")
        if hop:
            keys += ("A",) if hop > 4 else ()
            hop -= 1
        hold(session, 1, *keys, reason=f"{label}_run")
    raise TimeoutError(f"{label}: the drain never let go: {session.state}")


def play_big_boy_fast_drain(session: ControllerSession) -> SuperMetroidState:
    """Row 191 with the drain but none of the waiting around it.

    The Baby's clock starts when the camera reaches x 512 (see the notes
    above), so a searched run there wakes it ~100f sooner than a scripted one;
    Samus waits in the east pocket, runs so the Baby's dive catches her as the
    lock opens, and starts the exit the frame the drain animation ends instead of
    waiting for the Baby to fly off (about 580f later on PRKD v2's tape). Leaves
    at E=1 like the drain does, so the Recharge room still follows.
    """
    label = "big_boy_fast"
    _enter(session, ROOM_BIG_BOY, label)
    env = session.env
    start = env.em.get_state()
    wake = _play_hits(session, BABY_WAKE, f"{label}_wake")
    if not wake:
        raise RuntimeError(f"{label}: no way west of x 672 from {session.state}")
    for action in smooth_actions(env, start, BABY_WAKE, wake[0]):
        session.step(action, f"{label}_wake")
    _see_baby_wake(session, label)
    for _ in range(90):
        if session.state.samus_x >= _POCKET_X:
            break
        hold(session, 1, "RIGHT", "B", reason=f"{label}_pocket")
    opens = _frames_to_unlock(env)
    if opens is None:
        raise RuntimeError(f"{label}: the camera lock never opened: {session.state}")
    wait = max(0, opens - _FAST_RUN_LEAD)
    print(f"[{label}] woke the Baby at {session.frame}f; the lock opens {opens}f from the pocket: waiting {wait}f "
          f"(the cutscene is on a fixed clock)", flush=True)
    if wait:
        hold(session, wait, reason=f"{label}_meal")
    _caught_and_free(session, label)
    print(f"[{label}] free at {session.frame}f, energy {session.state.health}", flush=True)
    return play_door_leg(session, BIG_BOY_EXIT, ROOM_SEAWEED, label=f"{label}_exit",
                         settle_frames=_DOOR_SETTLE, keep=12, ready=_runs_west)


def play_big_boy_skip(session: ControllerSession) -> SuperMetroidState:
    """PRKD R191. Only replay a skip verified through the Seaweed fade."""
    label = "baby_skip"
    _enter(session, ROOM_BIG_BOY, label)
    env = session.env
    start = env.em.get_state()
    entry_hp = session.state.health

    # Try the searched no-damage wake first (~22f faster than scripted runs);
    # group hits by length so we test every wake phase in fewest-frames order.
    wake_hits = beam_search(start, _BABY_SKIP_WAKE, keep=500)
    env.em.set_state(start)
    env.data.update_ram()
    by_frames: dict[int, list[np.ndarray]] = {}
    for hit in wake_hits:
        by_frames.setdefault(hit.frames, []).append(hit.actions)
    # Rank the first three wake lengths by the frame the skip settles, not by wake alone:
    # from v11's entry a 116f wake settles at 1733f, a 117-118f wake at 1730f.
    winner: tuple[int, int, int, _Recorder] | None = None
    lengths_won = 0
    for f_len in sorted(by_frames):
        if lengths_won >= 3:
            break
        for actions in by_frames[f_len][:8]:
            try:
                trial = _Recorder(env)
                for action in actions:
                    trial.step(action, f"{label}_wake")
                for _ in range(8):
                    if read_wram_u16(env, _BABY_AI) != _BABY_ASLEEP:
                        break
                    hold(trial, 1, "LEFT", reason=f"{label}_wake_tick")
                if (
                    read_wram_u16(env, _BABY_AI) == _BABY_ASLEEP
                    or trial.state.health != entry_hp
                    or read_wram_u16(env, _BABY_FRAME) % 4 not in (0, 3)
                ):
                    continue
                woke = trial.frame
                meal, rise = _skip_trial(trial)
                if winner is None or trial.frame < winner[3].frame:
                    winner = (woke, meal, rise, trial)
                lengths_won += 1
                break
            except (RuntimeError, TimeoutError):
                pass
            finally:
                env.em.set_state(start)
                env.data.update_ram()
    if winner is not None:
        woke, meal, rise, trial = winner
        print(
            f"[{label}] beam wake {woke}f, camera lock waits {meal}f feeding + {rise}f rising, "
            f"settled {trial.frame}f E{trial.state.health}",
            flush=True,
        )
        for action in trial.pressed:
            session.step(action, label)
        return session.state

    # Shot x (0 skips the shot), takeoff x, jump hold. Fallback if the searched
    # wake did not find an x727 phase.
    approaches = (
        (865, 830, 16), (865, 826, 23), (915, 830, 23), (840, 826, 16), (830, 830, 16),
        (830, 834, 16), (0, 860, 23), (840, 834, 12), (822, 834, 9),
        (0, 790, 23), (865, 826, 10), (865, 826, 11), (865, 826, 13), (865, 840, 10),
        (0, 725, 10), (0, 750, 13),
    )
    # Scout all valid wake approaches first and try the fastest wakes first.
    ranked: list[tuple[int, tuple[int, int, int]]] = []
    for approach in approaches:
        trial = _Recorder(env)
        ok = _baby_approach(trial, *approach) and trial.state.health == session.state.health
        woke_f = trial.frame
        env.em.set_state(start)
        env.data.update_ram()
        if ok:
            ranked.append((woke_f, approach))
    ranked.sort(key=lambda item: item[0])

    error = None
    for _, approach in ranked:
        try:
            trial = _Recorder(env)
            if not _baby_approach(trial, *approach) or trial.state.health != session.state.health:
                continue
            woke = trial.frame
            meal, rise = _skip_trial(trial)
            break
        except (RuntimeError, TimeoutError) as exc:
            error = exc
        finally:
            env.em.set_state(start)
            env.data.update_ram()
    else:
        raise RuntimeError(f"{label}: no clean crossing from {session.state}") from error

    print(f"[{label}] approach {approach}, wake {woke}f, camera lock waits {meal}f feeding + {rise}f rising, "
          f"settled {trial.frame}f E{trial.state.health}", flush=True)
    for action in trial.pressed:
        session.step(action, label)
    return session.state


def play_seaweed_to_eye_after_skip(session: ControllerSession) -> SuperMetroidState:
    """Rows 324-326 after the skip: straight to the red hatch, or recharge if the Baby cost too much."""
    if session.state.health >= SKIP_RECHARGE_ENERGY:
        return play_seaweed_to_eye_direct(session)
    print(f"[seaweed] {session.state.health} energy is short of {SKIP_RECHARGE_ENERGY}: recharging", flush=True)
    play_seaweed_to_recharge_searched(session)
    play_tourian_recharge_searched(session)
    return play_seaweed_to_eye_searched(session)


def play_seaweed_to_recharge_searched(session: ControllerSession) -> SuperMetroidState:
    """Row 324: down the Seaweed Room to the Recharge hatch."""
    _enter(session, ROOM_SEAWEED, "seaweed_down")
    return play_door_leg(session, SEAWEED_DOWN, ROOM_RECHARGE, label="seaweed_down", settle_frames=_DOOR_SETTLE)


def play_tourian_recharge_searched(session: ControllerSession) -> SuperMetroidState:
    """Row 325: Missiles if short, energy, and back to the Seaweed Room."""
    label = "tourian_recharge"
    _enter(session, ROOM_RECHARGE, label)
    if session.state.pose in MORPH_POSES:
        hold(session, 2, "UP", reason=f"{label}_unmorph")
        hold(session, 8, reason=f"{label}_unmorph")
    if session.state.missiles < session.state.max_missiles:
        print(f"[{label}] {session.state.missiles}/{session.state.max_missiles} Missiles: using the station",
              flush=True)
        _use_station(session, "LEFT", lambda st: st.missiles >= st.max_missiles, f"{label}_missiles")
    play_beam(session, STATION_ENERGY_SEAT, label=f"{label}_to_energy")
    _use_station(session, "RIGHT", lambda st: st.health >= st.max_health, f"{label}_energy")
    return play_door_leg(session, RECHARGE_EXIT, ROOM_SEAWEED, label=f"{label}_exit",
                         settle_frames=_DOOR_SETTLE)


def _red_hatch(session: ControllerSession, run: tuple[int, int, int]) -> None:
    """Run east selecting a Super, fire it at ``fire``, hop ``hop`` frames at ``hop_at``, and go through."""
    fire, hop_at, hop = run
    fired = False
    for frame in range(240):
        state = session.state
        if state.room_id != ROOM_SEAWEED or state.game_state != 8 or state.door_transition:
            wait_ordinary_room(session, ROOM_EYE_DOOR, settle_frames=_DOOR_SETTLE, label="seaweed_hatch")
            return
        keys: tuple[str, ...] = ("RIGHT", "B")
        if hop and state.samus_x >= hop_at:
            keys += ("A",)
            hop -= 1
        if state.selected_item != _ITEM_SUPER:
            keys += ("SELECT",) if frame % 2 == 0 else ()
        elif not fired and state.samus_x >= fire:
            keys += ("X",)
            fired = True
        hold(session, 1, *keys, reason="seaweed_hatch")
    raise TimeoutError(f"seaweed_hatch: the hatch stayed shut: {session.state}")


def _red_hatch_trial(session: ControllerSession, run: tuple[int, int, int]) -> None:
    _red_hatch(session, run)
    if not _runs_east(session):
        raise RuntimeError("seaweed_hatch: stuck in the next room's hatch")


def play_seaweed_to_eye_searched(session: ControllerSession) -> SuperMetroidState:
    """Row 326: east along the bottom of the Seaweed Room through the red hatch."""
    label = "seaweed_east"
    _enter(session, ROOM_SEAWEED, label)
    play_beam(session, SEAWEED_APPROACH, label=label)
    run, frames, cleared = race(session, _red_hatch_trial, list(_HATCH_RUNS), label=label)
    print(f"[{label}] {cleared}/{len(_HATCH_RUNS)} hatch runs pass; fire at x {run[0]}, "
          f"hop {run[2]}f at x {run[1]} -> {frames - 24}f", flush=True)
    _red_hatch(session, run)
    return session.state


# Straight from Big Boy's hatch down to the red hatch, when Samus needs no
# recharge (the Baby skip leaves her energy and ammo).
SEAWEED_PAST_RECHARGE = BeamSpec(
    room=ROOM_SEAWEED, guide=((216, 139), (170, 145), (157, 220), (157, 330), (150, 385), (172, 400)),
    chords=_EAST + _WEST[1:5] + ("L+D", "R+D", "D+X"), goal_x=(150, 190), goal_y=(380, 420),
    goal_grounded=True, chunk=3, width=300, per_cell=40, tube=70.0, max_frames=500, smooth=True,
)


def play_seaweed_to_eye_direct(session: ControllerSession) -> SuperMetroidState:
    """Rows 324-326 without the Recharge room: down the Seaweed Room and out the red hatch."""
    label = "seaweed_direct"
    _enter(session, ROOM_SEAWEED, label)
    play_beam(session, SEAWEED_PAST_RECHARGE, label=label)
    run, frames, cleared = race(session, _red_hatch_trial, list(_HATCH_RUNS), label=label)
    print(f"[{label}] {cleared}/{len(_HATCH_RUNS)} hatch runs pass; fire at x {run[0]}, "
          f"hop {run[2]}f at x {run[1]} -> {frames - 24}f", flush=True)
    _red_hatch(session, run)
    return session.state


def play_eye_door_searched(session: ControllerSession) -> SuperMetroidState:
    """Row 327: cross to the Gadora, one Super in the eye, through its hatch."""
    label = "eye_door"
    _enter(session, ROOM_EYE_DOOR, label, keep_selected=_ITEM_SUPER)
    if session.state.selected_item != _ITEM_SUPER:
        _select_running(session, _ITEM_SUPER, "RIGHT", label)
    start = session.env.em.get_state()
    found = []
    for number, spec in enumerate(EYE_APPROACH, start=1):
        for hit in beam_search(start, spec, keep=1, log=lambda line, n=number: print(f"[{label}_{n}]{line}", flush=True)):
            found.append((hit.frames, number, spec, hit.actions))
        if found and found[0][0] <= 325:
            break
    if not found:
        raise TimeoutError(f"{label}: no way to the eye from {session.state}")
    _frames, _number, spec, actions = min(found, key=lambda f: f[:2])
    for action in smooth_actions(session.env, start, spec, actions):
        session.step(action, f"{label}_approach")
    shot, frames, cleared = race(session, _shoot_eye, list(_EYE_SHOTS), label=f"{label}_shot")
    print(f"[{label}] {cleared}/{len(_EYE_SHOTS)} shots kill the eye; stand {shot[0]}, jump {shot[1]}, "
          f"fire {shot[2]}f into the open eye -> {frames}f", flush=True)
    _shoot_eye(session, shot)
    hold(session, 1, "Y", reason=f"{label}_beam")
    play_beam(session, EYE_LEDGE, label=f"{label}_ledge")
    waited = 0
    while _plm(session, _GADORA_BODY) is not None:
        if waited >= 240:
            raise TimeoutError(f"{label}: the Gadora's body never fell away: {session.state}")
        hold(session, 1, reason=f"{label}_shell")
        waited += 1
    print(f"[{label}] waited {waited}f on the ledge for the Gadora's body to fall away", flush=True)
    return play_door_leg(session, (EYE_EXIT,), ROOM_RINKA, label=f"{label}_exit", settle_frames=_DOOR_SETTLE,
                         ready=_runs_east)
