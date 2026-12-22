"""Tourian after the Metroid rooms (rows 320-327) as searched legs.

Replaces the human tape slices between Metroid Room 4 and Rinka Shaft. Each
traversal searches from its live snapshot
(:func:`~super_metroid.routes.skills.beam.play_door_leg`); only room geometry is
fixed here. Nothing writes RAM.
"""

from __future__ import annotations

from collections.abc import Callable

import numpy as np

from super_metroid.dev.common import env_rom_path, make_search_env, state_backend
from super_metroid.plm import snapshot_plms
from super_metroid.ram import SuperMetroidState, read_wram_u8, read_wram_u16
from super_metroid.routes.controller_common import MORPH_POSES, hold, require_room, wait_ordinary_room
from super_metroid.routes.rooms.tourian.metroid_rooms import drain_by_big_boy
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
from super_metroid.routes.skills.race import RecordingRolloutSession, RolloutSession, best_line, race, race_map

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
# Sidehoppers or high over them. One hit is free since R191 Big Boy refills HP.
HOPPER_WEST = (
    _door(ROOM_HOPPER, ((361, 95), (350, 155), (300, 155), (189, 171), (135, 171), (45, 150), (20, 139)),
          with_pumps(_WEST), (-10, 30), max_frames=260, max_damage=30),
    _door(ROOM_HOPPER, ((361, 95), (320, 80), (220, 70), (120, 80), (60, 120), (20, 139)),
          with_pumps(_WEST), (-10, 30), max_frames=240, max_damage=30),
    BeamSpec(
        room=ROOM_HOPPER,
        guide=((361, 95), (300, 145), (190, 110), (90, 139), (20, 139)),
        chords=with_pumps(_WEST),
        goal="door",
        goal_x=(-10, 30),
        goal_y=(100, 180),
        chunk=2,
        width=220,
        per_cell=36,
        tube=85.0,
        max_frames=220,
        max_damage=60,
        energy_weight=0.0,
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
EYE_APPROACH = (
    BeamSpec(room=ROOM_EYE_DOOR,
             guide=((39, 141), (140, 90), (238, 70), (343, 70), (470, 120), (560, 105), (677, 70), (760, 95), (878, 139)),
             chords=with_pumps(_FLY_EAST), goal_x=(864, 892), goal_y=(110, 165),
             chunk=3, width=250, per_cell=40, tube=75.0, max_frames=420, energy_weight=12.0, smooth=True),
    BeamSpec(room=ROOM_EYE_DOOR,
             guide=((39, 141), (140, 100), (300, 100), (450, 110), (600, 105), (750, 100), (878, 139)),
             chords=with_pumps(_FLY_EAST), goal_x=(864, 892), goal_y=(110, 165),
             chunk=3, width=250, per_cell=40, tube=75.0, max_frames=420, energy_weight=12.0, smooth=True),
    BeamSpec(room=ROOM_EYE_DOOR,
             guide=((39, 141), (140, 90), (238, 70), (343, 70), (470, 120), (560, 105), (677, 70), (760, 95), (878, 139)),
             chords=with_pumps(_FLY_EAST), goal_x=(864, 900), goal_y=(105, 165),
             chunk=3, width=400, per_cell=60, tube=85.0, max_frames=360, energy_weight=12.0, smooth=True),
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
# The Gadora wakes as Samus nears it (0xD83C, 8f before 0xD846 open). Race both
# pre-jump shots keyed to wake and standard shots keyed to open.
_GADORA_BODY = 0xDB56
_GADORA_WAKE = 0xD83C
_GADORA_OPEN = 0xD846
_GADORA_FINAL = 0xC4B8
_GADORA_DYING = frozenset({0xD8D7, 0xD8DB, _GADORA_FINAL})
_EYE_SHOTS: tuple[tuple[int, ...], ...] = (
    tuple(
        (stand, j_start, jump, fire_age)
        for stand in (896, 905, 916, 930, 942)
        for j_start in (0, 2, 4, 6, 8)
        for jump in (4, 6, 10, 14)
        for fire_age in (0, 2, 4, 6, 8, 12)
    )
    + tuple(
        (stand, jump, lag) for stand in (880, 892, 905, 920, 940) for jump in (0, 6, 12, 20) for lag in range(0, 40, 4)
    )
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


def _shoot_eye(session: ControllerSession, shot: tuple[int, ...]) -> None:
    """One race trial: walk to ``stand``, then jump and fire on the waking/opening eye."""
    if len(shot) == 4:
        stand, j_start, jump, fire_age = shot
        woke = None
        for frame in range(260):
            if _eye_dead(session):
                return
            inst = _plm(session, _GADORA_BODY)
            if woke is None and inst in (_GADORA_WAKE, _GADORA_OPEN):
                woke = frame
            keys: tuple[str, ...] = ("RIGHT", "B") if session.state.samus_x < stand else ()
            if woke is not None:
                age = frame - woke
                if j_start <= age < j_start + jump:
                    keys += ("A",)
                if age == j_start + fire_age:
                    keys += ("X",)
                if age > j_start + fire_age + 36:
                    break
            hold(session, 1, *keys, reason="tourian_eye")
        raise TimeoutError("tourian_eye: missed")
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
    """Row 321: west through the Dust Torizo Room into Big Boy's room (carrying vx>=3 left for fast R191 wake)."""
    _enter(session, ROOM_DUST_TORIZO, "dust_torizo")
    env = session.env
    snap = env.em.get_state()
    best: tuple[int, int, int, int, int] | None = None

    def _run_dust_sprint(sess: ControllerSession, hop_x: int, jh: int, sh_x: int) -> bool:
        hopped = fired = False
        for f in range(135):
            st = sess.state
            if st.room_id == ROOM_BIG_BOY or st.door_transition:
                return True
            grd = st.vertical_direction == 0
            if not hopped and grd and st.samus_x <= hop_x:
                hold(sess, jh, "LEFT", "B", "A", reason="dust_hop")
                hopped = True
            elif not fired and st.samus_x <= sh_x and (grd or st.samus_y >= 130):
                hold(sess, 1, "LEFT", "B", "X", reason="dust_shoot")
                fired = True
            else:
                sh = st.samus_x <= 120 and f % 6 == 0
                pmp = (not sh) and grd and f % 2 == 0
                hold(sess, 1, "LEFT", "B", *(("X",) if sh else ("L",) if pmp else ()), reason="dust_sprint")
        return False

    try:
        for hop_x in (68, 76, 84, 92):
            for jh in (6, 8, 10, 12):
                for sh_x in (260, 220, 180):
                    env.em.set_state(snap)
                    env.data.update_ram()
                    rp = RolloutSession(env)
                    if _run_dust_sprint(rp, hop_x, jh, sh_x):
                        st_e = wait_ordinary_room(rp, ROOM_BIG_BOY, settle_frames=_DOOR_SETTLE, label="dust_p")
                        if st_e.facing_left and st_e.velocity_x >= 3 and _runs_west(RolloutSession(env)):
                            cand = (rp.frame - 10 * st_e.velocity_x, rp.frame, hop_x, jh, sh_x)
                            if best is None or cand < best:
                                best = cand
    finally:
        env.em.set_state(snap)
        env.data.update_ram()
    if best is not None:
        _, _, hx_w, jh_w, sx_w = best
        if _run_dust_sprint(session, hx_w, jh_w, sx_w):
            return wait_ordinary_room(session, ROOM_BIG_BOY, settle_frames=_DOOR_SETTLE, label="dust_torizo")
    return play_door_leg(
        session, DUST_WEST, ROOM_BIG_BOY, label="dust_torizo", settle_frames=_DOOR_SETTLE,
        keep=24, ready=_runs_west,
        exit_bonus=lambda s: 250.0 if (s.facing_left and s.velocity_x >= 3) else (60.0 if s.facing_left else 0.0),
    )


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


def _baby_approach(trial: RecordingRolloutSession, fire: int, jump: int, height: int) -> bool:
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


def _baby_lineup(trial: RecordingRolloutSession) -> tuple[int, int]:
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


# Post-Hop-2 morph-tuck beam: cuts the backtrack loop and slow stairs crawl from
# _baby_dodge (~158f faster) by leaping over the Baby and tucking morphed into
# the west hatch while the Baby sails overhead.
_BABY_DODGE_TUCK_POSES = MORPH_POSES | frozenset({55, 56})
_BABY_DODGE_TUCK = BeamSpec(
    room=ROOM_BIG_BOY,
    guide=((180, 96), (143, 187), (101, 180), (65, 155), (38, 139), (19, 138)),
    chords=(
        "-", "L", "L+B", "L+B/L+B+l", "L+A", "L+A+B", "A",
        "D", "D/-", "L+D", "R", "R+B", "R+A+B",
        "L+B+X", "L+A+B+X", "D+X",
    ),
    goal="door",
    goal_x=(-10, 32),
    goal_y=(100, 180),
    chunk=2,
    width=500,
    per_cell=50,
    tube=120.0,
    max_frames=140,
    extra_frames=18,
    no_damage=True,
    watch=((0x0F7A, 24), (0x0F7E, 24), (0x0A1C, 8)),
    smooth=False,
)


def _dodge_press(trial: RolloutSession, keys: str, count: int = 1) -> None:
    """Hold ``keys`` through ``count`` distinct gameplay ticks ($05B6)."""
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


def _dodge_west_to(trial: RolloutSession, x: int, keys: str = "L+B") -> None:
    for _ in range(50):
        if trial.state.samus_x <= x:
            return
        _dodge_press(trial, keys)
    raise TimeoutError(f"baby_skip: stuck east of x{x}")


def _baby_dodge_prefix(trial: RolloutSession) -> None:
    """First two hops of the dodge up to clearing the upper vines at x182."""
    # Jump at the last safe step. Shoot across the lower vines on the
    # descent, then brake as the Baby passes overhead.
    _dodge_west_to(trial, 444)
    _dodge_press(trial, "L+B+A", 14)
    _dodge_west_to(trial, 291)
    _dodge_press(trial, "L+B+X")
    _dodge_west_to(trial, 245)
    _dodge_press(trial, "R+B", 2)
    _dodge_press(trial, "L+B", 14)

    # Second loop clears the upper vines with the Baby trailing ~74 px east.
    _dodge_press(trial, "L+B+A", 23)
    _dodge_west_to(trial, 182)
    _dodge_press(trial, "L+B+X")


def _baby_dodge(trial: RolloutSession) -> None:
    """Jump over the returning Baby, cut the vines, then morph into the hatch.

    Lag varies even on identical jumps. Hold edges through repeated $05B6
    ticks, in particular during the destruction of the bottom row of vines.
    """
    _baby_dodge_prefix(trial)

    # Turn back until the Baby is below us before crossing it again.
    _dodge_west_to(trial, 143)
    _dodge_press(trial, "R+B", 20)
    _dodge_press(trial, "L+B")
    _dodge_press(trial, "L+B+A", 22)
    _dodge_west_to(trial, 101)
    _dodge_press(trial, "L+B+X")

    # Short hop over the crumbling bottom row. Break spin at x80 and
    # shoot down. Feather left twice to land just ahead of the claws.
    _dodge_press(trial, "L+B")
    _dodge_press(trial, "L+B+A", 8)
    _dodge_west_to(trial, 80, "-")
    _dodge_west_to(trial, 70, "D")
    _dodge_press(trial, "D+X")
    _dodge_press(trial, "-")
    for _ in range(2):
        _dodge_press(trial, "L+B+A", 2)
        _dodge_press(trial, "A")
    _dodge_west_to(trial, 54, "L+B+A")
    _dodge_press(trial, "L+B+X")

    # Hop onto the lip. A second, tiny jump draws the Baby up. The last
    # Down edge tucks Samus into the hatch while it is still rising.
    _dodge_west_to(trial, 42, "L+A")
    _dodge_west_to(trial, 31, "D")
    _dodge_west_to(trial, 28, "L+B+X")
    _dodge_press(trial, "L+B+A", 2)
    _dodge_press(trial, "A")
    _dodge_press(trial, "D", 4)
    _dodge_press(trial, "A")
    _dodge_press(trial, "D")


def _verify_baby_tuck_hit(env: object, job: tuple[np.ndarray, int]) -> int | None:
    """Worker check: play a candidate door hit and confirm a clean, zero-graze Seaweed settle."""
    actions, entry_hp = job
    for action in actions:
        env.step(action)
    env.data.update_ram()
    idle = chord("-")
    frames = len(actions)
    for _ in range(_DOOR_SETTLE):
        env.step(idle)
        env.data.update_ram()
        frames += 1
        if read_wram_u16(env, 0x079B) == ROOM_SEAWEED and read_wram_u16(env, 0x0998) == 8:
            if read_wram_u16(env, 0x09C2) != entry_hp or read_wram_u16(env, _SPEED_DIVISOR):
                return None
            if not _walks_on(RolloutSession(env)):
                return None
            return frames
    return None


def _finish_baby_crossing(trial: RolloutSession, entry_hp: int, label: str) -> None:
    # Shitroid_Touch can still attach during fadeout. That leaves a
    # persistent horizontal speed penalty even if most energy survives.
    state = wait_ordinary_room(trial, ROOM_SEAWEED, settle_frames=_DOOR_SETTLE, label=label)
    if state.health != entry_hp or read_wram_u16(trial.env, _SPEED_DIVISOR):
        raise RuntimeError(f"{label}: grabbed during the crossing: {state}")
    if not _walks_on(RolloutSession(trial.env)):
        raise RuntimeError(f"{label}: bad Seaweed leave: {state}")


def _play_baby_dodge_scripted(trial: RolloutSession) -> None:
    entry_hp = trial.state.health
    _baby_dodge(trial)
    _finish_baby_crossing(trial, entry_hp, "baby_skip_scripted")


# Tick-synced post-Hop-2 morph-tuck: falls from Hop 2, arm-pump sprints through
# the bottom vines at x101, leaps over the Baby, breaks the upper vines, and
# midair-morphs into the west hatch at (20, 153, p=49) while the Baby sails
# overhead at (11, 90). Every hold is synced to $05B6 ticks so lag/RNG shifts
# across upstream entries stay bit-aligned.
_BABY_DODGE_TUCK_TICKS: tuple[tuple[str, int], ...] = (
    ("L", 12), ("L+A", 2), ("L", 11), ("D", 2), ("L", 1), ("-", 1),
    ("L+B", 1), ("L+B+l", 1), ("L+B", 1), ("L+B+l", 1), ("L+B", 1), ("L+B+l", 1),
    ("L+B", 1), ("L+B+l", 1), ("L+B", 3), ("L+B+l", 1), ("L+B+X", 1), ("L+B", 1),
    ("L+B+l", 1), ("L+B+A", 2), ("L+A", 13), ("-", 10), ("L+B+X", 2),
    ("D", 2), ("L", 2), ("D", 2), ("-", 2), ("D", 2), ("-", 4), ("R", 2),
)


def _play_baby_dodge_tuck_ticks(trial: RolloutSession, entry_hp: int) -> None:
    for keys, count in _BABY_DODGE_TUCK_TICKS:
        action = chord(keys)
        tick = read_wram_u16(trial.env, _GAMEPLAY_TICK)
        rem = count
        for _ in range(count * 6):
            trial.step(action, "baby_dodge_tuck")
            if trial.state.room_id != ROOM_BIG_BOY or trial.state.game_state != 8:
                _finish_baby_crossing(trial, entry_hp, "baby_skip_tuck")
                return
            if trial.state.health != entry_hp or read_wram_u16(trial.env, _SPEED_DIVISOR):
                raise RuntimeError(f"baby_skip_tuck: grabbed before hatch: {trial.state}")
            now = read_wram_u16(trial.env, _GAMEPLAY_TICK)
            if now != tick:
                tick = now
                rem -= 1
                if not rem:
                    break
        else:
            raise TimeoutError("baby_skip_tuck: gameplay stopped during morph tuck")
    for _ in range(10):
        trial.step(chord("L"), "baby_dodge_tuck")
        if trial.state.room_id != ROOM_BIG_BOY or trial.state.game_state != 8:
            break
    _finish_baby_crossing(trial, entry_hp, "baby_skip_tuck")


def _play_baby_dodge_tuck_beam(trial: RolloutSession, entry_hp: int) -> None:
    snap = trial.env.em.get_state()
    hits = beam_search(snap, _BABY_DODGE_TUCK, keep=1200)
    if not hits:
        raise TimeoutError("baby_skip_tuck: no west-door hits from hop2")
    # Evaluate morphed door entries first (smallest hitbox during fadeout),
    # shortest first, then any remaining hits if needed.
    morphed = [h for h in hits if h.features.get("pose") in _BABY_DODGE_TUCK_POSES]
    other = [h for h in hits if h.features.get("pose") not in _BABY_DODGE_TUCK_POSES]
    best_frames: int | None = None
    best_actions: np.ndarray | None = None
    for group in (morphed, other):
        if not group:
            continue
        for start_i in range(0, len(group), 60):
            batch = group[start_i : start_i + 60]
            if best_frames is not None and batch[0].frames + 160 >= best_frames:
                break
            scores = race_map(trial, _verify_baby_tuck_hit, [(h.actions, entry_hp) for h in batch])
            for h, settled in zip(batch, scores):
                if settled is not None and (best_frames is None or settled < best_frames):
                    best_frames = settled
                    best_actions = h.actions
        if best_actions is not None:
            break
    if best_actions is None:
        raise RuntimeError("baby_skip_tuck: no zero-graze Seaweed settle")
    for action in best_actions:
        trial.step(action, "baby_dodge_tuck")
    _finish_baby_crossing(trial, entry_hp, "baby_skip_tuck")


def _play_baby_dodge_tuck(trial: RolloutSession) -> None:
    entry_hp = trial.state.health
    _baby_dodge_prefix(trial)
    _play_baby_dodge_tuck_ticks(trial, entry_hp)


def _play_baby_dodge_beam(trial: RolloutSession) -> None:
    entry_hp = trial.state.health
    _baby_dodge_prefix(trial)
    _play_baby_dodge_tuck_beam(trial, entry_hp)


def _walks_on(session: ControllerSession) -> bool:
    """Whether Samus gets clear of the hatch: she lands from the escape in a spin, so give her a second."""
    start = session.state.samus_x
    for _ in range(60):
        state = hold(session, 1, "LEFT", "B", reason="door_leg_ready")
    return state.samus_x <= start - 24


def play_big_boy_skip(session: ControllerSession) -> SuperMetroidState:
    """PRKD R191. Only replay a skip verified through the Seaweed fade.

    All wake and dodge rollouts run on isolated search emulators (never
    restoring the recording ``session``); the fast morph-tuck dodge and
    scripted fallback race via :func:`best_line` from the lineup frame.
    """
    label = "baby_skip"
    _enter(session, ROOM_BIG_BOY, label)
    start = session.env.em.get_state()
    entry_hp = session.state.health
    backend = state_backend(start)
    rom_path = env_rom_path(session.env)

    # Scout the fastest valid wake + lineup on an isolated search emulator so
    # the recording session is never restored.
    wake_hits = beam_search(start, _BABY_SKIP_WAKE, keep=500)
    by_frames: dict[int, list[np.ndarray]] = {}
    for hit in wake_hits:
        by_frames.setdefault(hit.frames, []).append(hit.actions)

    trial_env = make_search_env(backend=backend, skip_dsp=(backend == "snes9x"), rom_path=rom_path)
    lineup_winner: tuple[int, int, int, int, list[np.ndarray], str] | None = None
    try:
        # Rank the first three wake lengths by the frame the scripted skip settles
        # (from v11's entry a 116f wake settles at 1733f, a 117-118f wake at 1730f).
        lengths_won = 0
        for f_len in sorted(by_frames):
            if lengths_won >= 3:
                break
            for actions in by_frames[f_len][:8]:
                trial_env.em.set_state(start)
                trial_env.data.update_ram()
                try:
                    trial = RecordingRolloutSession(trial_env)
                    for action in actions:
                        trial.step(action, f"{label}_wake")
                    for _ in range(8):
                        if read_wram_u16(trial_env, _BABY_AI) != _BABY_ASLEEP:
                            break
                        hold(trial, 1, "LEFT", reason=f"{label}_wake_tick")
                    if (
                        read_wram_u16(trial_env, _BABY_AI) == _BABY_ASLEEP
                        or trial.state.health != entry_hp
                        or read_wram_u16(trial_env, _BABY_FRAME) % 4 not in (0, 3)
                    ):
                        continue
                    woke = trial.frame
                    meal, rise = _baby_lineup(trial)
                    lineup_actions = list(trial.actions)
                    _baby_dodge(trial)
                    _finish_baby_crossing(trial, entry_hp, label)
                    if lineup_winner is None or trial.frame < lineup_winner[0]:
                        lineup_winner = (trial.frame, woke, meal, rise, lineup_actions, f"beam wake {woke}f")
                    lengths_won += 1
                    break
                except (RuntimeError, TimeoutError):
                    pass

        if lineup_winner is None:
            # Shot x (0 skips the shot), takeoff x, jump hold. Fallback if the
            # searched wake did not find an x727 phase.
            approaches = (
                (865, 830, 16), (865, 826, 23), (915, 830, 23), (840, 826, 16), (830, 830, 16),
                (830, 834, 16), (0, 860, 23), (840, 834, 12), (822, 834, 9),
                (0, 790, 23), (865, 826, 10), (865, 826, 11), (865, 826, 13), (865, 840, 10),
                (0, 725, 10), (0, 750, 13),
            )
            ranked: list[tuple[int, tuple[int, int, int]]] = []
            for approach in approaches:
                trial_env.em.set_state(start)
                trial_env.data.update_ram()
                trial = RecordingRolloutSession(trial_env)
                if _baby_approach(trial, *approach) and trial.state.health == entry_hp:
                    ranked.append((trial.frame, approach))
            ranked.sort(key=lambda item: item[0])

            error = None
            for _, approach in ranked:
                trial_env.em.set_state(start)
                trial_env.data.update_ram()
                try:
                    trial = RecordingRolloutSession(trial_env)
                    if not _baby_approach(trial, *approach) or trial.state.health != entry_hp:
                        continue
                    woke = trial.frame
                    meal, rise = _baby_lineup(trial)
                    lineup_actions = list(trial.actions)
                    _baby_dodge(trial)
                    _finish_baby_crossing(trial, entry_hp, label)
                    lineup_winner = (
                        trial.frame, woke, meal, rise, lineup_actions, f"approach {approach}, wake {woke}f"
                    )
                    break
                except (RuntimeError, TimeoutError) as exc:
                    error = exc
            if lineup_winner is None:
                raise RuntimeError(f"{label}: no clean crossing from {session.state}") from error
    finally:
        close = getattr(trial_env, "close", None)
        if callable(close):
            close()

    _scripted_total, woke, meal, rise, lineup_actions, desc = lineup_winner
    for action in lineup_actions:
        session.step(action, label)
    dodge = best_line(
        session,
        {"morph_tuck": _play_baby_dodge_tuck, "scripted": _play_baby_dodge_scripted},
        label=f"{label}_dodge",
        rom_path=rom_path,
        replay=False,
    )
    if dodge.name == "scripted":
        dodge = best_line(
            session,
            {"beam_tuck": _play_baby_dodge_beam, "scripted": _play_baby_dodge_scripted},
            label=f"{label}_dodge_beam",
            rom_path=rom_path,
            replay=False,
        )
    for action in dodge.actions:
        session.step(action, f"{label}:{dodge.name}")
    print(
        f"[{label}] {desc}, camera lock waits {meal}f feeding + {rise}f rising, "
        f"dodge={dodge.name} ({dodge.frames}f), settled {session.frame}f E{session.state.health}",
        flush=True,
    )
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


_SEAWEED_UNMORPH_POSES = _BABY_DODGE_TUCK_POSES | frozenset({39, 40, 62, 63})


def play_seaweed_to_eye_direct(session: ControllerSession) -> SuperMetroidState:
    """Rows 324-326 without the Recharge room: down the Seaweed Room and out the red hatch."""
    label = "seaweed_direct"
    _enter(session, ROOM_SEAWEED, label)
    play_beam(session, SEAWEED_PAST_RECHARGE, label=label)
    # A morphed Big Boy exit can drop the shaft still morphed; pop up before
    # selecting and firing the Super at the red hatch.
    for frame in range(16):
        if session.state.pose not in _SEAWEED_UNMORPH_POSES:
            break
        hold(session, 1, *(("UP",) if frame % 2 == 0 else ()), reason=f"{label}_unmorph")
    run, frames, cleared = race(session, _red_hatch_trial, list(_HATCH_RUNS), label=label)
    print(f"[{label}] {cleared}/{len(_HATCH_RUNS)} hatch runs pass; fire at x {run[0]}, "
          f"hop {run[2]}f at x {run[1]} -> {frames - 24}f", flush=True)
    _red_hatch(session, run)
    return session.state


def _eye_mockball_approach(session: ControllerSession, label: str) -> bool:
    """Fast 2-bounce mid-air mockball approach across 0xDDC4 to x>=875 (~317f in <2s vs ~341f beam)."""
    env = session.env
    snap0 = env.em.get_state()

    def _run_bounce(sess: ControllerSession, j_x: int, j_h: int, d1: int, a1: int, u_x: int, end_x: int, *, pump: bool) -> bool:
        ph = jt = mb = 0
        for f in range(175):
            st = sess.state
            if st.samus_x >= end_x and st.samus_y >= 165 and st.vertical_direction == 0 and st.pose not in MORPH_POSES:
                return True
            if ph == 0:
                if st.vertical_direction == 0 and st.samus_x >= j_x:
                    ph, jt = 1, j_h
                else:
                    hold(sess, 1, "RIGHT", "B", *(("L",) if pump and st.vertical_direction == 0 and f % 2 == 0 else ()), reason=f"{label}_mb_r")
                    continue
            if ph == 1:
                if jt > 0:
                    jt -= 1
                    hold(sess, 1, "RIGHT", "B", "A", reason=f"{label}_mb_j")
                    continue
                ph, mb = 2, 0
            if ph == 2:
                if st.pose in MORPH_POSES:
                    ph = 3
                elif mb < d1:
                    hold(sess, 1, "DOWN", reason=f"{label}_mb_d1")
                    mb += 1
                    continue
                elif mb < d1 + a1:
                    hold(sess, 1, "A", reason=f"{label}_mb_a1")
                    mb += 1
                    continue
                else:
                    hold(sess, 1, "DOWN", reason=f"{label}_mb_d2")
                    mb += 1
                    continue
            if ph == 3:
                if st.samus_x >= u_x and (st.pose in MORPH_POSES or st.pose in (39, 40, 55, 56, 61, 62)):
                    hold(sess, 1, "RIGHT", "B", *(("UP",) if f % 2 == 0 else ()), reason=f"{label}_mb_u")
                elif st.pose in MORPH_POSES or st.pose in (55, 56):
                    hold(sess, 1, "RIGHT", reason=f"{label}_mb_roll")
                else:
                    hold(sess, 1, "RIGHT", "B", *(("L",) if st.vertical_direction == 0 and f % 2 == 0 else ()), reason=f"{label}_mb_re")
        return False

    best1: tuple[int, int, int, int, int, int] | None = None
    try:
        for j1_x in (120, 124, 128, 132):
            for j1_h in (13, 14, 16):
                for d1, a1 in ((1, 1), (2, 1), (3, 3)):
                    for u_x in (395, 405):
                        env.em.set_state(snap0)
                        env.data.update_ram()
                        rp = RolloutSession(env)
                        if _run_bounce(rp, j1_x, j1_h, d1, a1, u_x, 425, pump=False):
                            cand = (rp.frame - 4 * rp.state.momentum_x, j1_x, j1_h, d1, a1, u_x)
                            if best1 is None or cand < best1:
                                best1 = cand
        if best1 is None:
            return False
        _, j1_x, j1_h, d1, a1, u_x = best1
        env.em.set_state(snap0)
        env.data.update_ram()
        rp1 = RolloutSession(env)
        _run_bounce(rp1, j1_x, j1_h, d1, a1, u_x, 425, pump=False)
        snap1 = env.em.get_state()
        f1 = rp1.frame
        best2: tuple[int, int, int, int, int, int] | None = None
        for j2_x in (495, 505, 515, 522):
            for j2_h in (16, 18, 20):
                for d2, a2 in ((1, 1), (2, 1), (3, 3)):
                    for u2_x in (770, 785):
                        env.em.set_state(snap1)
                        env.data.update_ram()
                        rp = RolloutSession(env)
                        if _run_bounce(rp, j2_x, j2_h, d2, a2, u2_x, 795, pump=True):
                            cand = (f1 + rp.frame - 4 * rp.state.momentum_x, j2_x, j2_h, d2, a2, u2_x)
                            if best2 is None or cand < best2:
                                best2 = cand
        if best2 is None:
            return False
        _, j2_x, j2_h, d2, a2, u2_x = best2
        env.em.set_state(snap1)
        env.data.update_ram()
        rp2 = RolloutSession(env)
        _run_bounce(rp2, j2_x, j2_h, d2, a2, u2_x, 795, pump=True)
        snap2 = env.em.get_state()
        f2 = f1 + rp2.frame
        best3: tuple[int, int, int] | None = None
        for j3_x in (805, 815, 825, 835):
            for j3_h in (10, 14, 18):
                env.em.set_state(snap2)
                env.data.update_ram()
                rp = RolloutSession(env)
                jt, jumped = 0, False
                for f in range(55):
                    st = rp.state
                    if st.samus_x >= 875:
                        cand3 = (f2 + f, j3_x, j3_h)
                        if best3 is None or cand3 < best3:
                            best3 = cand3
                        break
                    if not jumped and st.vertical_direction == 0 and st.samus_x >= j3_x:
                        jumped, jt = True, j3_h
                    if jt > 0:
                        jt -= 1
                        hold(rp, 1, "RIGHT", "B", "A", reason="j3")
                    else:
                        hold(rp, 1, "RIGHT", "B", *(("L",) if st.vertical_direction == 0 and f % 2 == 0 else ()), reason="r3")
        if best3 is None or best3[0] > 330:
            return False
        tot3, j3_x, j3_h = best3
    finally:
        env.em.set_state(snap0)
        env.data.update_ram()
    _run_bounce(session, j1_x, j1_h, d1, a1, u_x, 425, pump=False)
    _run_bounce(session, j2_x, j2_h, d2, a2, u2_x, 795, pump=True)
    jt, jumped = 0, False
    for f in range(60):
        st = session.state
        if st.samus_x >= 875:
            print(f"[{label}] 2-bounce mockball approach -> {tot3}f", flush=True)
            return True
        if not jumped and st.vertical_direction == 0 and st.samus_x >= j3_x:
            jumped, jt = True, j3_h
        if jt > 0:
            jt -= 1
            hold(session, 1, "RIGHT", "B", "A", reason=f"{label}_mb_j3")
        else:
            hold(session, 1, "RIGHT", "B", *(("L",) if st.vertical_direction == 0 and f % 2 == 0 else ()), reason=f"{label}_mb_r3")
    return True


def play_eye_door_searched(session: ControllerSession) -> SuperMetroidState:
    """Row 327: cross to the Gadora, one Super in the eye, through its hatch."""
    label = "eye_door"
    _enter(session, ROOM_EYE_DOOR, label, keep_selected=_ITEM_SUPER)
    if session.state.selected_item != _ITEM_SUPER:
        _select_running(session, _ITEM_SUPER, "RIGHT", label)
    if not _eye_mockball_approach(session, label):
        start = session.env.em.get_state()
        found = []
        for number, spec in enumerate(EYE_APPROACH, start=1):
            for hit in beam_search(start, spec, keep=1, log=lambda line, n=number: print(f"[{label}_{n}]{line}", flush=True)):
                found.append((hit.frames, number, spec, hit.actions))
            if found and min(f[0] for f in found) <= 315:
                break
        if not found:
            raise TimeoutError(f"{label}: no way to the eye from {session.state}")
        _frames, _number, spec, actions = min(found, key=lambda f: f[:2])
        for action in smooth_actions(session.env, start, spec, actions):
            session.step(action, f"{label}_approach")
    shot, frames, cleared = race(session, _shoot_eye, list(_EYE_SHOTS), label=f"{label}_shot")
    print(f"[{label}] {cleared}/{len(_EYE_SHOTS)} shots kill the eye; cfg={shot} -> {frames}f", flush=True)
    _shoot_eye(session, shot)
    hold(session, 1, "Y", reason=f"{label}_beam")
    play_beam(session, EYE_LEDGE, label=f"{label}_ledge")
    # Pre-shoot the blue shell as Gadora's body clears (0xC4B8 -> None) to save ~12-16f over waiting + EYE_EXIT.
    env_ex = session.env
    snap_ex = env_ex.em.get_state()
    best_ex: tuple[int, int, int] | None = None

    def _run_fast_eye_exit(sess: ControllerSession, stage_x: int, sh_phase: int) -> bool:
        started = False
        for k in range(130):
            st = sess.state
            if st.room_id == ROOM_RINKA or st.door_transition:
                wait_ordinary_room(sess, ROOM_RINKA, settle_frames=_DOOR_SETTLE, label=f"{label}_exit")
                return _runs_east(RolloutSession(sess.env))
            inst = _plm(sess, _GADORA_BODY)
            if not started and inst in (None, _GADORA_FINAL):
                started = True
            if not started:
                btns: tuple[str, ...] = ("RIGHT", "B") if st.samus_x < stage_x else (("LEFT",) if st.samus_x > stage_x + 3 else ())
                hold(sess, 1, *btns, reason=f"{label}_shell")
            else:
                sh = (k % 3 == sh_phase)
                pmp = (not sh) and st.vertical_direction == 0 and (k % 2 == 1)
                hold(sess, 1, "RIGHT", "B", *(("X",) if sh else ("L",) if pmp else ()), reason=f"{label}_fast_exit")
        return False

    try:
        for sx_c in (968, 976, 982):
            for ph_c in (0, 1, 2):
                env_ex.em.set_state(snap_ex)
                env_ex.data.update_ram()
                rp = RolloutSession(env_ex)
                if _run_fast_eye_exit(rp, sx_c, ph_c):
                    cand = (rp.frame, sx_c, ph_c)
                    if best_ex is None or cand < best_ex:
                        best_ex = cand
    finally:
        env_ex.em.set_state(snap_ex)
        env_ex.data.update_ram()
    if best_ex is not None:
        _, sx_w, ph_w = best_ex
        started = False
        for k in range(130):
            st = session.state
            if st.room_id == ROOM_RINKA or st.door_transition:
                return wait_ordinary_room(session, ROOM_RINKA, settle_frames=_DOOR_SETTLE, label=f"{label}_exit")
            inst = _plm(session, _GADORA_BODY)
            if not started and inst in (None, _GADORA_FINAL):
                started = True
            if not started:
                btns = ("RIGHT", "B") if st.samus_x < sx_w else (("LEFT",) if st.samus_x > sx_w + 3 else ())
                hold(session, 1, *btns, reason=f"{label}_shell")
            else:
                sh = (k % 3 == ph_w)
                pmp = (not sh) and st.vertical_direction == 0 and (k % 2 == 1)
                hold(session, 1, "RIGHT", "B", *(("X",) if sh else ("L",) if pmp else ()), reason=f"{label}_fast_exit")
    waited = 0
    while _plm(session, _GADORA_BODY) is not None:
        if waited >= 240:
            raise TimeoutError(f"{label}: the Gadora's body never fell away: {session.state}")
        hold(session, 1, reason=f"{label}_shell")
        waited += 1
    print(f"[{label}] waited {waited}f on the ledge for the Gadora's body to fall away", flush=True)
    return play_door_leg(session, (EYE_EXIT,), ROOM_RINKA, label=f"{label}_exit", settle_frames=_DOOR_SETTLE,
                         ready=_runs_east)
