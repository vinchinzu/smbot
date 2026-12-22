"""Alcatraz escape after Bomb Torizo: wall-jump the Parlor chute.

This is the short left-chimney route from the natural post-Torizo Parlor
seat. It uses ordinary controller inputs and live pose/geometry gates; it
does not load state or write RAM. :func:`play_alcatraz_escape` is Morph-only;
:func:`play_parlor_walljump_to_terminator` continues to Terminator with Bombs.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np

from super_metroid.ram import GameplayPhase, SuperMetroidState
from super_metroid.routes.controller_common import (
    MORPH_POSES,
    POSE_WALL_LATCH,
    morph_pose_confirmed,
)
from super_metroid.routes.rooms.room_ids import ROOM_PARLOR, ROOM_TERMINATOR
from super_metroid.routes.runtime import ControllerSession, hold
from super_metroid.routes.skills.basic_moves import (
    ledge_grab_action,
    ledge_grab_buttons,
)
from super_metroid.routes.skills.beam import BeamSpec, beam_search, play_beam, smooth_actions
from super_metroid.routes.skills.door_exit import (
    HorizontalDoorExitConfig,
    dash_exit_horizontal,
)

_GROUNDED_POSES = frozenset({1, 2, 5, 6, 7, 8, 9, 10})
_PROBE_MORPH_POSES = MORPH_POSES | frozenset({165, 166, 167})
_ROLLOUT_MORPH_POSES = _PROBE_MORPH_POSES

# World pins from live parlor_chimney_double recon + Alcatraz-escape refs.
SHAFT_LIP_Y = 210
ROLLOUT_MAX_X = 760
ROLLOUT_MAX_Y = 230
_LEFT_WALL_BASE = ((795, 820), (535, 550))
_MID_LEDGE = ((820, 838), (450, 470))
# Directly above the lip (wiki). Too far right (x≈870) unsins into the gap.
_MID_GRAB_X = (_MID_LEDGE[0][0] - 2, _MID_LEDGE[0][1] + 10)
_MID_GRAB_Y_MAX = _MID_LEDGE[1][1] + 8
_LOWER_WJ_BAND = ((795, 815), (350, 375))


def at_left_wall_base(state) -> bool:
    x_range, y_range = _LEFT_WALL_BASE
    return (
        int(state.room_id) == ROOM_PARLOR
        and x_range[0] <= int(state.samus_x) <= x_range[1]
        and y_range[0] <= int(state.samus_y) <= y_range[1]
        and int(state.pose) in _GROUNDED_POSES
    )


def at_mid_ledge(state) -> bool:
    x_range, y_range = _MID_LEDGE
    return (
        int(state.room_id) == ROOM_PARLOR
        and x_range[0] <= int(state.samus_x) <= x_range[1]
        and y_range[0] <= int(state.samus_y) <= y_range[1]
        and int(state.pose) in _GROUNDED_POSES
    )


def over_mid_ledge(state) -> bool:
    """Air, past the lip — the L/R unspin window, not a grounded seat."""
    return (
        int(state.room_id) == ROOM_PARLOR
        and _MID_GRAB_X[0] <= int(state.samus_x) <= _MID_GRAB_X[1]
        and int(state.samus_y) <= _MID_GRAB_Y_MAX
        and int(state.pose) not in _GROUNDED_POSES
    )


# Aim-down / gun-jump / land poses seen on the mid-ledge snap (not spin).
_LIP_LAND_POSES = _GROUNDED_POSES | frozenset(
    {81, 82, 108, 163, 164, 165, 166, 167, 229}
)


def _mid_ledge_landed(state) -> bool:
    if at_mid_ledge(state):
        return True
    x, y = int(state.samus_x), int(state.samus_y)
    on_lip = (
        _MID_LEDGE[0][0] - 4 <= x <= _MID_LEDGE[0][1] + 12
        and _MID_LEDGE[1][0] - 4 <= y <= _MID_LEDGE[1][1] + 4
        and int(state.pose) in _LIP_LAND_POSES
    )
    return on_lip or (
        y <= 470 and int(state.pose) in _GROUNDED_POSES
    )


def at_shaft_lip(state) -> bool:
    """Air/latch in the morph-hole band. y<=210 is the lip class."""
    return (
        int(state.room_id) == ROOM_PARLOR
        and int(state.samus_y) <= SHAFT_LIP_Y
        and 790 <= int(state.samus_x) <= 870
    )


def at_alcatraz_rollout(state) -> bool:
    """Morph ball left of the chimney opening, still in Parlor."""
    return (
        int(state.room_id) == ROOM_PARLOR
        and int(state.samus_x) <= ROLLOUT_MAX_X
        and int(state.samus_y) <= ROLLOUT_MAX_Y
        and int(state.pose) in _ROLLOUT_MORPH_POSES
    )


@dataclass(frozen=True)
class WallJumpPulse:
    """Turn away from a wall without jump, then jump while holding away."""

    away: str
    turn_frames: int
    jump_frames: int


@dataclass(frozen=True)
class AlcatrazEscapeEvidence:
    """Geometry proof returned by :func:`play_alcatraz_escape`."""

    entry_frame: int
    base_frame: int
    ledge_frame: int
    walljump_frame: int
    morph_frame: int
    exit_frame: int
    exit_x: int
    exit_y: int

    def to_dict(self) -> dict[str, int]:
        return asdict(self)


# Release-before-jump is the essential walljump mechanic. These timings were
# verified twice from the natural post-Torizo continuous pin.
_LOWER_WALLJUMPS = (
    WallJumpPulse("RIGHT", turn_frames=2, jump_frames=40),
    WallJumpPulse("LEFT", turn_frames=2, jump_frames=30),
)
_UPPER_WALLJUMP = WallJumpPulse("RIGHT", turn_frames=2, jump_frames=34)
_FINAL_TURN_FRAMES = 5


def _play_walljump_pulse(
    session: ControllerSession,
    pulse: WallJumpPulse,
    *,
    reason: str,
) -> None:
    """Emit one real walljump: away/release-A, then away+A."""
    hold(
        session,
        pulse.turn_frames,
        pulse.away,
        reason=f"{reason}_turn",
    )
    hold(
        session,
        pulse.jump_frames,
        pulse.away,
        "A",
        reason=f"{reason}_jump",
    )


def _require_geometry(
    session: ControllerSession,
    label: str,
    *,
    x_range: tuple[int, int],
    y_range: tuple[int, int],
) -> None:
    state = session.state
    if not (
        state.room_id == ROOM_PARLOR
        and x_range[0] <= state.samus_x <= x_range[1]
        and y_range[0] <= state.samus_y <= y_range[1]
    ):
        raise RuntimeError(
            f"Alcatraz {label} missed: room=0x{state.room_id:04X} "
            f"xy=({state.samus_x},{state.samus_y}) pose={state.pose} "
            f"frame={session.frame}"
        )


def _unmorph_probe_pose(session: ControllerSession) -> None:
    if session.state.pose not in _PROBE_MORPH_POSES:
        return
    hold(session, 8, "UP", reason="alcatraz_base_unmorph")
    hold(session, 6, reason="alcatraz_base_unmorph_settle")


def _land_left_wall_base(session: ControllerSession) -> int:
    """One dash-jump up the door slope onto the left-wall platform."""
    hold(session, 2, "LEFT", reason="alcatraz_base_face")
    hold(session, 30, "LEFT", "B", reason="alcatraz_base_run")
    hold(session, 18, "LEFT", "A", reason="alcatraz_base_hop")
    hold(session, 16, reason="alcatraz_base_land")
    _unmorph_probe_pose(session)
    _require_geometry(
        session,
        "left-wall base",
        x_range=_LEFT_WALL_BASE[0],
        y_range=_LEFT_WALL_BASE[1],
    )
    return session.frame


def _pulse_toward_mid_ledge(
    session: ControllerSession,
    direction: str,
    frames: int,
    *,
    air_reason: str,
    grabbed: bool = False,
) -> bool:
    """Spin toward the lip; one L tap once over it (wiki: press angle once)."""
    for _ in range(frames):
        if _mid_ledge_landed(session.state):
            return grabbed
        over = over_mid_ledge(session.state)
        if over and not grabbed:
            hold(
                session,
                1,
                *ledge_grab_buttons(direction),
                reason="alcatraz_ledge_grab",
            )
            grabbed = True
        elif over:
            hold(session, 1, direction, reason="alcatraz_ledge_coast")
        else:
            hold(
                session,
                1,
                *ledge_grab_action(direction, over_ledge=False),
                reason=air_reason,
            )
    return grabbed


def _reach_mid_ledge(session: ControllerSession) -> int:
    hold(session, 2, "RIGHT", reason="alcatraz_ledge_face")
    for _ in range(3):
        hold(session, 40, "RIGHT", "A", reason="alcatraz_ledge_cross")
        hold(session, 2, "LEFT", reason="alcatraz_ledge_turn")
        hold(session, 28, "LEFT", "A", reason="alcatraz_ledge_latch")
        if at_mid_ledge(session.state) or (
            session.state.samus_y <= 470
            and session.state.pose in _GROUNDED_POSES
        ):
            break
    hold(session, 16, reason="alcatraz_ledge_settle")
    _unmorph_probe_pose(session)
    hold(session, 8, reason="alcatraz_ledge_stand")
    _require_geometry(
        session,
        "mid ledge",
        x_range=_MID_LEDGE[0],
        y_range=_MID_LEDGE[1],
    )
    return session.frame


def play_parlor_mid_ledge_grab(session: ControllerSession) -> int:
    """Spin + one L tap onto the Alcatraz mid ledge (skill proof).

    Product chimney WJ stays on :func:`_reach_mid_ledge` (gun-jump seat).
    """
    hold(session, 2, "RIGHT", reason="alcatraz_ledge_face")
    grabbed = False
    for _ in range(3):
        grabbed = _pulse_toward_mid_ledge(
            session, "RIGHT", 40, air_reason="alcatraz_ledge_cross", grabbed=grabbed
        )
        if _mid_ledge_landed(session.state):
            break
        hold(session, 2, "LEFT", reason="alcatraz_ledge_turn")
        grabbed = _pulse_toward_mid_ledge(
            session, "LEFT", 28, air_reason="alcatraz_ledge_latch", grabbed=grabbed
        )
        if _mid_ledge_landed(session.state):
            break
    for _ in range(16):
        if _mid_ledge_landed(session.state):
            break
        over = over_mid_ledge(session.state)
        if over and not grabbed:
            hold(
                session,
                1,
                *ledge_grab_buttons("LEFT"),
                reason="alcatraz_ledge_grab",
            )
            grabbed = True
        else:
            hold(session, 1, reason="alcatraz_ledge_settle")
    if not grabbed:
        raise RuntimeError(
            f"parlor mid-ledge grab never unsinned: {session.state}"
        )
    return session.frame


def _climb_chimney(session: ControllerSession) -> tuple[int, int]:
    hold(session, 3, "LEFT", reason="alcatraz_chimney_face")
    hold(
        session,
        22,
        "LEFT",
        "B",
        "A",
        reason="alcatraz_chimney_left_wall",
    )
    hold(session, 4, "LEFT", reason="alcatraz_chimney_contact")

    for index, pulse in enumerate(_LOWER_WALLJUMPS, start=1):
        _play_walljump_pulse(
            session,
            pulse,
            reason=f"alcatraz_walljump_{index}",
        )
    _require_geometry(
        session,
        "lower walljumps",
        x_range=_LOWER_WJ_BAND[0],
        y_range=_LOWER_WJ_BAND[1],
    )

    _play_walljump_pulse(
        session,
        _UPPER_WALLJUMP,
        reason="alcatraz_walljump_3",
    )
    hold(
        session,
        _FINAL_TURN_FRAMES,
        "LEFT",
        reason="alcatraz_walljump_4_turn",
    )
    for _ in range(90):
        hold(
            session,
            1,
            "LEFT",
            "A",
            reason="alcatraz_walljump_4_jump",
        )
        if session.state.samus_y <= 225 and session.state.pose == POSE_WALL_LATCH:
            walljump_frame = session.frame
            break
    else:
        raise RuntimeError(f"Alcatraz final walljump missed: {session.state}")

    morph_frame = _instant_morph_rollout(session)
    return walljump_frame, morph_frame


def _instant_morph_rollout(session: ControllerSession) -> int:
    """WJ mockball: keep A, tap DOWN once, then roll LEFT through the hole."""
    hold(session, 1, "DOWN", "A", reason="alcatraz_instant_morph")
    morph_frame = session.frame
    for _ in range(80):
        hold(session, 1, "LEFT", reason="alcatraz_escape")
        if at_alcatraz_rollout(session.state):
            return morph_frame
    raise RuntimeError(f"Alcatraz Morph opening missed: {session.state}")


def play_alcatraz_escape(session: ControllerSession) -> AlcatrazEscapeEvidence:
    """Escape Alcatraz from the natural post-Torizo Parlor entry seat."""
    state = session.state
    if not (
        state.room_id == ROOM_PARLOR
        and state.phase is GameplayPhase.ORDINARY_GAMEPLAY
        and state.game_state == 8
        and state.door_transition == 0
        and state.morph_ball
        and state.samus_x == 968
        and state.samus_y == 651
        and state.pose == 2
    ):
        raise RuntimeError(f"Alcatraz natural entry mismatch: {state}")

    entry_frame = session.frame
    base_frame = _land_left_wall_base(session)
    ledge_frame = _reach_mid_ledge(session)
    walljump_frame, morph_frame = _climb_chimney(session)
    state = session.state
    return AlcatrazEscapeEvidence(
        entry_frame=entry_frame,
        base_frame=base_frame,
        ledge_frame=ledge_frame,
        walljump_frame=walljump_frame,
        morph_frame=morph_frame,
        exit_frame=session.frame,
        exit_x=state.samus_x,
        exit_y=state.samus_y,
    )


# Post-Bombs Flyway return: walk to the verified seat, wall-jump the chute,
# then cross the upper corridor into Terminator. Windows below were restore-
# searched from the V10 row 33 leave (unmorph 495..640 and takeoff 408..450
# both pass for jump holds 3..24), so these sit inside a wide passing band.
_SEAT_XY = (968, 651)
_CORRIDOR_UNMORPH_X = 630
_CORRIDOR_TAKEOFF_X = 432
_CORRIDOR_JUMP_FRAMES = 14
_TUNNEL_MOUTH_X = 279
_TUNNEL_MOUTH_Y = (128, 150)
_TUNNEL_EXIT_X = 178


def _walk_to_seat(session: ControllerSession) -> None:
    """Tap onto the Alcatraz seat, facing left, from the Flyway-door arrival."""
    for _ in range(240):
        state = session.state
        if (state.samus_x, state.samus_y, state.pose) == (*_SEAT_XY, 2):
            return
        if state.pose not in (1, 2):
            hold(session, 1, reason="alcatraz_seat_land")
        elif state.samus_x < _SEAT_XY[0]:
            # Overshot: walk back right of the seat, then approach facing left.
            hold(session, 10, "RIGHT", reason="alcatraz_seat_back")
            hold(session, 12, reason="alcatraz_seat_back_settle")
        elif state.samus_x > _SEAT_XY[0]:
            hold(session, 1, "LEFT", reason="alcatraz_seat_step")
            hold(session, 3, reason="alcatraz_seat_step_settle")
        else:
            hold(session, 1, "LEFT", reason="alcatraz_seat_face")
            hold(session, 6, reason="alcatraz_seat_face_settle")
    raise TimeoutError(f"Alcatraz seat unreachable: {session.state}")


def _unmorph_in_place(session: ControllerSession) -> None:
    for _ in range(40):
        state = session.state
        morphed = state.pose in _ROLLOUT_MORPH_POSES
        if not morphed and state.vertical_direction == 0 and state.pose not in (61, 62):
            return
        hold(session, 1, *(("UP",) if morphed else ()), reason="parlor_corridor_unmorph")
    raise TimeoutError(f"Parlor corridor unmorph missed: {session.state}")


def _corridor_to_tunnel_mouth(session: ControllerSession) -> None:
    """Roll down the upper slope, stand, and jump the pit to the bomb wall."""
    for _ in range(160):
        if session.state.samus_x <= _CORRIDOR_UNMORPH_X:
            break
        hold(session, 1, "LEFT", reason="parlor_corridor_roll")
    _unmorph_in_place(session)
    for _ in range(160):
        if session.state.samus_x <= _CORRIDOR_TAKEOFF_X:
            break
        hold(session, 1, "LEFT", "B", reason="parlor_corridor_run")
    hold(session, _CORRIDOR_JUMP_FRAMES, "LEFT", "B", "A", reason="parlor_corridor_jump")
    shot = False
    for _ in range(140):
        state = session.state
        if (
            state.samus_x <= _TUNNEL_MOUTH_X
            and state.vertical_direction == 0
            and _TUNNEL_MOUTH_Y[0] <= state.samus_y <= _TUNNEL_MOUTH_Y[1]
        ):
            return
        if state.samus_y > 215:
            break
        fire = not shot and 305 <= state.samus_x <= 325
        shot = shot or fire
        hold(session, 1, "LEFT", *(("X",) if fire else ()), reason="parlor_corridor_land")
    raise TimeoutError(f"Parlor bomb-tunnel mouth missed: {session.state}")


def _bomb_through_tunnel(session: ControllerSession) -> int:
    """Lay Bombs at the wall until the live position rolls through."""
    morph_pose_confirmed(session, label="parlor_tunnel")
    hold(session, 4, reason="parlor_tunnel_settle")
    bombs = 0
    since_bomb = 0
    for _ in range(420):
        state = session.state
        if state.samus_x <= _TUNNEL_EXIT_X:
            return bombs
        if bombs == 0 or (since_bomb > 90 and state.samus_x >= _TUNNEL_MOUTH_X - 9):
            hold(session, 2, "X", reason="parlor_tunnel_bomb")
            bombs += 1
            since_bomb = 0
            continue
        hold(session, 1, "LEFT", reason="parlor_tunnel_roll")
        since_bomb += 1
    raise TimeoutError(f"Parlor bomb tunnel never opened: {session.state}")


def play_parlor_walljump_to_terminator(session: ControllerSession) -> SuperMetroidState:
    """Post-Bombs Parlor (0x92FD -> 0x990D) by wall-jumping up the left chute."""
    state = session.state
    if not (
        state.room_id == ROOM_PARLOR
        and state.game_state == 8
        and state.door_transition == 0
        and state.morph_ball
        and state.bombs
    ):
        raise RuntimeError(f"Parlor wall-jump entry needs Parlor with Morph+Bombs: {state}")
    _walk_to_seat(session)
    play_alcatraz_escape(session)
    _corridor_to_tunnel_mouth(session)
    _bomb_through_tunnel(session)
    _unmorph_in_place(session)
    return _dash_to_terminator(session, "parlor_walljump_to_terminator")


def _dash_to_terminator(session: ControllerSession, label: str) -> SuperMetroidState:
    return dash_exit_horizontal(
        session,
        ROOM_TERMINATOR,
        HorizontalDoorExitConfig(
            direction="LEFT",
            shoot_x_range=(20, 200),
            shoot_y_range=(90, 180),
            shoot_every=8,
            carry_momentum=True,
            timeout=500,
            allowed_rooms=(ROOM_PARLOR, ROOM_TERMINATOR),
        ),
        label=label,
    )


# Beam legs for the same crossing. Guides trace the chute, the hole at its
# top, and the upper corridor; the ROM decides every jump, kick and bomb.
_CHIMNEY_GUIDE = (
    (984, 657), (920, 645), (860, 600), (815, 550), (815, 520), (850, 480),
    (845, 455), (805, 420), (795, 390), (830, 340), (850, 275), (845, 240),
)
_CHIMNEY_CHORDS = ("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B", "U")
_HOLE_GUIDE = ((850, 300), (850, 270), (840, 225), (836, 190), (800, 185), (740, 185))
_HOLE_CHORDS = ("-", "L", "R", "A", "L+A", "R+A", "D", "D+A", "D+L")
_CORRIDOR_GUIDE = (
    (760, 185), (700, 190), (660, 200), (630, 175), (580, 170), (520, 140),
    (450, 150), (400, 130), (340, 125), (300, 140), (277, 150), (230, 150),
    (180, 140), (100, 140), (20, 139),
)
_CORRIDOR_CHORDS = ("-", "L", "L+B", "L+A", "L+A+B", "U", "D", "X", "L+X", "L+B+X")
# Bomb count and the first two bomb timers: a bomb laid early is a new node.
_BOMB_WATCH = ((0x0CD2, 1), (0x0C86, 6), (0x0C88, 6))
_HOLE_LEAVES = 6
_HOLE_SPEC = BeamSpec(
    room=ROOM_PARLOR, guide=_HOLE_GUIDE, chords=_HOLE_CHORDS,
    goal_x=(600, ROLLOUT_MAX_X), goal_y=(100, ROLLOUT_MAX_Y), chunk=2,
    width=120, per_cell=20, tube=60.0, max_frames=120, extra_frames=6,
)


def _beam_chute(session: ControllerSession) -> None:
    """Wall-jump to the top of the chute and morph into the hole.

    Several chimney leaves reach the top; only some of them can still make the
    morph, so the second search runs from each distinct leaf and the fastest
    combined path is played.
    """
    env = session.env
    start = env.em.get_state()
    leaves = beam_search(start, BeamSpec(
        room=ROOM_PARLOR, guide=_CHIMNEY_GUIDE, chords=_CHIMNEY_CHORDS,
        goal_x=(780, 880), goal_y=(100, 300), width=200, per_cell=20,
        tube=72.0, max_frames=480, extra_frames=30,
    ), keep=40)
    best = None
    seen: set[tuple[int, ...]] = set()
    try:
        for leaf in leaves:
            feat = leaf.features
            key = (leaf.frames // 3, int(feat["x"]) // 6, int(feat["y"]) // 6, feat["pose"])
            if key in seen:
                continue
            if len(seen) >= _HOLE_LEAVES:
                break
            seen.add(key)
            env.em.set_state(start)
            for action in leaf.actions:
                env.step(action)
            rolls = beam_search(env.em.get_state(), _HOLE_SPEC, keep=1)
            if rolls and (best is None or leaf.frames + rolls[0].frames < len(best)):
                best = np.concatenate((leaf.actions, rolls[0].actions))
    finally:
        env.em.set_state(start)
    if best is None:
        raise TimeoutError(f"Alcatraz chute search found no way into the hole: {session.state}")
    for action in smooth_actions(env, start, _HOLE_SPEC, best):
        session.step(action, "alcatraz_beam_chute")


def play_parlor_alcatraz_beam(session: ControllerSession) -> SuperMetroidState:
    """Post-Bombs Parlor to Terminator on beam legs, from any seat below the chute."""
    state = session.state
    if not (
        state.room_id == ROOM_PARLOR
        and state.game_state == 8
        and state.door_transition == 0
        and state.bombs
        and state.samus_y > 400
        and getattr(session, "env", None) is not None
    ):
        raise RuntimeError(f"Alcatraz beam entry needs the lower Parlor with Bombs: {state}")
    _beam_chute(session)
    play_beam(session, BeamSpec(
        room=ROOM_PARLOR, guide=_CORRIDOR_GUIDE, chords=_CORRIDOR_CHORDS,
        goal_x=(0, 150), goal_y=(80, 200), width=360, per_cell=160, tube=64.0,
        max_frames=480, extra_frames=6, watch=_BOMB_WATCH, smooth=True,
    ), label="alcatraz_beam_bomb_wall")
    _unmorph_in_place(session)
    return _dash_to_terminator(session, "parlor_alcatraz_beam")


def play_parlor_alcatraz_tas(session: ControllerSession) -> SuperMetroidState:
    """Post-Bombs Parlor (0x92FD -> 0x990D) via 4010M TAS-follow chute climb + fast bomb-wall Finish.

    Falls back to :func:`play_parlor_alcatraz_beam` if the TAS-follow search loses the slice.
    """
    from super_metroid.paths import TAS_SLICE_DIR
    from super_metroid.routes.rooms.wave.searched import block_addr, cap_open
    from super_metroid.routes.skills.tas_follow import (
        LEGAL_TRACK_CHORDS,
        Finish,
        Follow,
        Replay,
        TasRoom,
        play_tas_room,
    )

    state = session.state
    if not (
        state.room_id == ROOM_PARLOR
        and state.game_state == 8
        and state.door_transition == 0
        and state.bombs
        and state.samus_y > 400
        and getattr(session, "env", None) is not None
    ):
        raise RuntimeError(f"Alcatraz TAS entry needs the lower Parlor with Bombs: {state}")
    slice_dir = TAS_SLICE_DIR / "post_torizo_4010M"
    wall_block = block_addr(240, 144, 80)
    finish_legs = (
        BeamSpec(
            room=ROOM_PARLOR,
            guide=((325, 170), (295, 158), (284, 148), (260, 148), (225, 148), (195, 140)),
            chords=("-", "L", "R", "X", "L+X", "L+B", "U", "L+B+U"),
            goal_x=(180, 225), goal_y=(115, 165),
            chunk=3, width=140, per_cell=40, tube=72.0, max_frames=140, extra_frames=6,
            watch=_BOMB_WATCH + ((wall_block, 0x1000),),
            reward=((wall_block, 0x1000, 0, 160.0),),
        ),
        BeamSpec(
            room=ROOM_PARLOR,
            guide=((210, 140), (165, 124), (110, 156), (60, 140), (20, 139)),
            chords=("L+B", "L+B/L+B+l", "L+B+X", "L+B+U", "U", "L+A+B", "L"),
            goal="door", goal_x=(0, 35), goal_y=(115, 155),
            chunk=2, width=120, per_cell=16, tube=64.0, max_frames=90, extra_frames=6,
            **cap_open(block_addr(16, 128, 80)),
        ),
    )
    try:
        ref = TasRoom.load(ROOM_PARLOR, slice_dir).sanitized()
        fast_plan = (
            Follow(
                goal=25, max_frames=65, width=140, per_cell=18, near=28.0,
                chords=LEGAL_TRACK_CHORDS, retries=((40.0, 200, 22),),
            ),
            Replay(goal=268, near=32.0),
            Follow(
                goal=276, max_frames=36, chunk=1, width=120, per_cell=16, near=28.0,
                chords=LEGAL_TRACK_CHORDS, retries=((38.0, 180, 20),),
            ),
            Replay(goal=380, near=32.0),
            Follow(
                goal=None, max_frames=55, width=120, per_cell=16, near=32.0,
                chords=LEGAL_TRACK_CHORDS, retries=((44.0, 180, 20),),
            ),
        )
        fallback_plan = (
            Follow(goal=268, max_frames=320, width=140, per_cell=16),
            Finish(finish_legs, seeds=2, kept=2),
        )
        for idx, steps in enumerate((fast_plan, fallback_plan), start=1):
            try:
                play_tas_room(
                    session,
                    ref,
                    steps,
                    dest=ROOM_TERMINATOR,
                    label="parlor_alcatraz_tas",
                    gap_weight=2.0,
                    door_limit=48,
                )
                return session.state
            except TimeoutError as exc:
                print(f"[parlor_alcatraz_tas] plan {idx} failed: {exc}", flush=True)
    except FileNotFoundError as exc:
        print(f"[parlor_alcatraz_tas] {exc}; falling back to play_parlor_alcatraz_beam", flush=True)
    return play_parlor_alcatraz_beam(session)


__all__ = [
    "AlcatrazEscapeEvidence",
    "ROLLOUT_MAX_X",
    "ROLLOUT_MAX_Y",
    "SHAFT_LIP_Y",
    "WallJumpPulse",
    "at_alcatraz_rollout",
    "at_left_wall_base",
    "at_mid_ledge",
    "at_shaft_lip",
    "over_mid_ledge",
    "play_alcatraz_escape",
    "play_parlor_alcatraz_beam",
    "play_parlor_alcatraz_tas",
    "play_parlor_mid_ledge_grab",
    "play_parlor_walljump_to_terminator",
]
