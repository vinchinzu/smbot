"""K4.8 Bubble Mountain → Single Chamber pure controller."""

from __future__ import annotations

from dataclasses import replace

from super_metroid.ram import SuperMetroidState
from super_metroid.routes.controller_common import (
    hold,
    require_room,
    select_weapon,
    unmorph,
    wait_ordinary_room,
)
from super_metroid.routes.skills.geometry import STANDING_POSES
from super_metroid.routes.rooms.rooms import ROOM_BUBBLE, ROOM_SINGLE_CHAMBER
from super_metroid.routes.rooms.wave.geometry import (
    BSC_DOOR_PUSH_FRAMES,
    BSC_DOOR_X,
    BSC_DOOR_Y,
    BSC_DROP_FRAMES,
    BSC_DROP_TARGET_X,
    BSC_DROP_X,
    BSC_FLOOR_Y,
    BSC_NAV_TO_DOOR_FRAMES,
    BSC_SINGLE_SETTLE,
    BSC_TOP_WALK_FRAMES,
    BSC_TOP_Y_MAX,
)
from super_metroid.routes.skills.knockback import escape_kb, is_knockback
from super_metroid.routes.rooms.wave.searched import MOVE, SHOOT_RIGHT, block_addr, cap_open
from super_metroid.routes.skills.beam import BeamSpec, chord, play_beam, play_door_leg, with_pumps
from super_metroid.routes.runtime import ControllerSession


def _top_walk_to_drop(session: ControllerSession, label: str) -> None:
    """Top-right settle → walk LEFT to drop shaft band x∈[370,400]."""
    unmorph(session)
    select_weapon(session, 0)
    for _ in range(30):
        state = hold(session, 1, reason=f"{label}_top_stand")
        if state.velocity_y == 0 and state.pose in STANDING_POSES:
            break

    for frame in range(BSC_TOP_WALK_FRAMES):
        state = session.state
        if state.room_id != ROOM_BUBBLE:
            return
        if state.samus_y > BSC_TOP_Y_MAX:
            return  # already dropping / below top
        if (
            BSC_DROP_X[0] <= state.samus_x <= BSC_DROP_X[1]
            and state.velocity_y == 0
        ):
            return
        if is_knockback(state):
            escape_kb(session, label, "LEFT", stop_room_id=ROOM_SINGLE_CHAMBER)
            continue
        # Near drop band: short walk to center then stop.
        if state.samus_x < BSC_DROP_X[0]:
            hold(session, 1, "RIGHT", reason=f"{label}_top_r")
        elif state.samus_x > BSC_DROP_X[1]:
            phase = frame % 14
            if phase < 10:
                hold(session, 1, "LEFT", "B", reason=f"{label}_top_run")
            else:
                hold(session, 1, "LEFT", reason=f"{label}_top_walk")
        else:
            hold(session, 1, reason=f"{label}_top_seat")


def _drop_shaft(session: ControllerSession, label: str) -> None:
    """Drop from top band through right shaft to floor/mid y≥360."""
    for frame in range(BSC_DROP_FRAMES):
        state = session.state
        if state.room_id != ROOM_BUBBLE:
            return
        if state.samus_y >= BSC_FLOOR_Y and state.velocity_y == 0:
            return
        if is_knockback(state):
            escape_kb(session, label, "LEFT", stop_room_id=ROOM_SINGLE_CHAMBER)
            continue

        # Keep roughly over the shaft while falling / hopping off lip.
        if state.velocity_y == 0 and state.samus_y <= BSC_TOP_Y_MAX:
            # Step off lip: brief LEFT then free fall.
            if state.samus_x > BSC_DROP_TARGET_X + 8:
                hold(session, 1, "LEFT", reason=f"{label}_lip_left")
            elif state.samus_x < BSC_DROP_X[0]:
                hold(session, 1, "RIGHT", reason=f"{label}_lip_right")
            else:
                # Nudge off edge / open air.
                phase = frame % 12
                if phase < 4:
                    hold(session, 1, "LEFT", reason=f"{label}_step_off")
                elif phase < 7:
                    hold(session, 1, "A", reason=f"{label}_lip_hop")
                else:
                    hold(session, 1, reason=f"{label}_lip_wait")
            continue

        # Air: slight left bias to land mid-right platforms (human ~x381).
        if state.samus_x > 400:
            hold(session, 1, "LEFT", reason=f"{label}_fall_l")
        elif state.samus_x < 350:
            hold(session, 1, "RIGHT", reason=f"{label}_fall_r")
        else:
            hold(session, 1, reason=f"{label}_fall")


def _nav_floor_to_door(session: ControllerSession, label: str) -> None:
    """Mid/floor platforms → right blue door sill ~(492,395)."""
    unmorph(session)
    select_weapon(session, 0)

    for frame in range(BSC_NAV_TO_DOOR_FRAMES):
        state = session.state
        if state.room_id == ROOM_SINGLE_CHAMBER:
            return
        if state.room_id != ROOM_BUBBLE:
            return
        if is_knockback(state):
            escape_kb(session, label, "RIGHT", stop_room_id=ROOM_SINGLE_CHAMBER)
            continue

        on_door_sill = (
            state.samus_x >= BSC_DOOR_X
            and BSC_DOOR_Y[0] <= state.samus_y <= BSC_DOOR_Y[1]
            and state.velocity_y == 0
        )
        if on_door_sill:
            return

        # Too high mid: drop further or hop toward right.
        if state.samus_y < BSC_FLOOR_Y:
            if state.velocity_y == 0 and state.pose in STANDING_POSES:
                # Mid platforms: human hops left once then runs right down.
                # Prefer right progress once below top.
                if state.samus_x < 360 and state.samus_y < 300:
                    # Short left hop onto solid mid ledge (human ~341,228).
                    hold(session, 1, "LEFT", "A", reason=f"{label}_mid_hop")
                elif state.samus_x < 420:
                    phase = frame % 18
                    if phase < 6:
                        hold(session, 1, "RIGHT", "B", "A", reason=f"{label}_mid_spin")
                    elif phase < 12:
                        hold(session, 1, "RIGHT", "B", reason=f"{label}_mid_run")
                    else:
                        hold(session, 1, "RIGHT", reason=f"{label}_mid_walk")
                else:
                    # Over right, drop down.
                    hold(session, 1, "RIGHT", reason=f"{label}_mid_drop")
            else:
                # Air: drift right toward door column.
                if state.samus_x < 450:
                    hold(session, 1, "RIGHT", reason=f"{label}_air_r")
                else:
                    hold(session, 1, reason=f"{label}_air")
            continue

        # Floor band y≥360: run right toward door; hop small gaps.
        if state.samus_x < BSC_DOOR_X:
            phase = frame % 22
            if phase < 6:
                hold(session, 1, "RIGHT", "B", "A", reason=f"{label}_floor_hop")
            elif phase < 14:
                hold(session, 1, "RIGHT", "B", reason=f"{label}_floor_run")
            else:
                hold(session, 1, "RIGHT", reason=f"{label}_floor_walk")
        else:
            hold(session, 1, "RIGHT", reason=f"{label}_sill_nudge")


def _push_right_blue_door(session: ControllerSession, label: str) -> None:
    """Sill pressure: RIGHT+X + dash through middle-right blue door."""
    select_weapon(session, 0)
    for frame in range(BSC_DOOR_PUSH_FRAMES):
        state = session.state
        if state.room_id == ROOM_SINGLE_CHAMBER:
            return
        if state.room_id != ROOM_BUBBLE:
            return
        if is_knockback(state):
            escape_kb(session, label, "RIGHT", stop_room_id=ROOM_SINGLE_CHAMBER)
            continue

        # Fell off sill: climb back.
        if state.samus_y > 430:
            hold(session, 1, "LEFT", "B", "A", reason=f"{label}_under_recover")
            continue
        if state.samus_x < BSC_DOOR_X - 20:
            hold(session, 1, "RIGHT", "B", reason=f"{label}_reapproach")
            continue

        phase = frame % 16
        if phase < 5:
            hold(session, 1, "RIGHT", "X", reason=f"{label}_door_shot")
        elif phase < 11:
            hold(session, 1, "RIGHT", "B", reason=f"{label}_door_push")
        else:
            hold(session, 1, "RIGHT", "B", "A", reason=f"{label}_door_spin")


def play_bubble_to_single_chamber(session: ControllerSession) -> SuperMetroidState:
    """Bubble Mountain (post-Speed return) → ordinary Single Chamber.

    Path: top-right → drop shaft ~x385 → floor sill → middle-right blue door
    into ``0xAD5E``. Caps: Morph, Bombs, Missiles, Supers, Hi-Jump, Varia, Speed.
    """
    label = "bubble_to_single_chamber"
    require_room(session, ROOM_BUBBLE, label)
    start = session.frame

    if session.state.samus_y <= BSC_TOP_Y_MAX:
        _top_walk_to_drop(session, label)
        if session.state.room_id == ROOM_BUBBLE and session.state.samus_y < BSC_FLOOR_Y:
            _drop_shaft(session, label)

    if session.state.room_id == ROOM_BUBBLE:
        _nav_floor_to_door(session, label)

    if session.state.room_id == ROOM_BUBBLE:
        _push_right_blue_door(session, label)

    if session.state.room_id != ROOM_SINGLE_CHAMBER:
        state = session.state
        raise TimeoutError(
            f"{label}: Single Chamber door missed; room=0x{state.room_id:04X} "
            f"pose={state.pose} xy=({state.samus_x},{state.samus_y}) "
            f"door_transition={state.door_transition} "
            f"frames={session.frame - start}"
        )

    return wait_ordinary_room(
        session, ROOM_SINGLE_CHAMBER, settle_frames=BSC_SINGLE_SETTLE, label=label
    )


# V11 searched drop: down the right shaft and straight into the blue door.
_CAP = block_addr(480, 352, 32)
_DOOR_FAST = BeamSpec(
    room=ROOM_BUBBLE,
    guide=((472, 139), (440, 140), (402, 152), (390, 220), (390, 300), (402, 355), (440, 385), (496, 395)),
    chords=with_pumps(MOVE + SHOOT_RIGHT), goal="door", goal_x=(476, 530), goal_y=(355, 420),
    chunk=2, width=260, per_cell=26, tube=96.0, speed_weight=14.0, max_frames=200, extra_frames=16, smooth=True,
    reward=cap_open(_CAP, 180.0)["reward"],
    watch=cap_open(_CAP)["watch"] + ((_CAP, 4096), (0x0915, 4)),
)
_DOOR = BeamSpec(
    room=ROOM_BUBBLE,
    guide=((472, 139), (440, 140), (408, 150), (392, 190), (390, 240), (390, 300), (395, 340), (420, 365), (450, 385),
           (500, 392)),
    chords=with_pumps(MOVE + SHOOT_RIGHT), goal="door", goal_x=(478, 530), goal_y=(355, 420),
    chunk=3, width=300, per_cell=30, tube=72.0, speed_weight=8.0, max_frames=450, extra_frames=15, smooth=True,
    **cap_open(_CAP),
)


def _bubble_drop_action(
    f: int,
    sx: int,
    sy: int,
    vd: int,
    shot_done: bool,
    unspin: int,
    t_left: int,
    t_neu: int,
    pump_r: int,
    shot_y: int,
    acts: tuple,
) -> tuple[object, bool]:
    a_lb, a_lbl, a_lbx, a_rb, a_rbl, a_rbx, a_n = acts
    if unspin == 1 and f == 0:
        return a_lbx, shot_done
    if f < t_left:
        return (a_lbl if (f % 2 == 1 and vd == 0) else a_lb), shot_done
    if f < t_left + t_neu:
        return a_n, shot_done
    if not shot_done and sy >= shot_y and sx >= 415:
        return a_rbx, True
    if sy >= 385 and sx >= 460 and f % 8 == 0:
        return a_rbx, shot_done
    return (a_rbl if (pump_r and f % 2 == 1 and vd == 0) else a_rb), shot_done


def _bubble_drop_trial(env, cfg: tuple[int, int, int, int, int]) -> tuple[int, int, int] | None:
    """Worker rollout for one direct Bubble Mountain -> Single Chamber drop config."""
    unspin, t_left, t_neu, pump_r, shot_y = cfg
    acts = (
        chord("L+B"), chord("L+B+l"), chord("L+B+X"),
        chord("R+B"), chord("R+B+l"), chord("R+B+X"), chord("-"),
    )
    a_rb = acts[3]
    r0 = env.get_ram()
    e0 = int(r0[0x09C2]) | (int(r0[0x09C3]) << 8)
    door_f: int | None = None
    shot_done = False
    for f in range(145):
        r = env.get_ram()
        sy = int(r[0x0AFA]) | (int(r[0x0AFB]) << 8)
        sx = int(r[0x0AF6]) | (int(r[0x0AF7]) << 8)
        vd = int(r[0x0B36])
        act, shot_done = _bubble_drop_action(
            f, sx, sy, vd, shot_done,
            unspin, t_left, t_neu, pump_r, shot_y, acts,
        )
        env.step(act)
        r = env.get_ram()
        gs = int(r[0x0998]) | (int(r[0x0999]) << 8)
        if gs != 8:
            if (int(r[0x0AFA]) | (int(r[0x0AFB]) << 8)) > 300:
                hp = int(r[0x09C2]) | (int(r[0x09C3]) << 8)
                if hp >= e0 - 15:
                    door_f = f + 1
            break
    if door_f is None:
        return None
    tot = door_f
    while tot < 360:
        env.step(a_rb)
        tot += 1
        r = env.get_ram()
        rm = int(r[0x079B]) | (int(r[0x079C]) << 8)
        gs = int(r[0x0998]) | (int(r[0x0999]) << 8)
        if rm == ROOM_SINGLE_CHAMBER and gs == 8:
            hp = int(r[0x09C2]) | (int(r[0x09C3]) << 8)
            return tot, door_f, hp
    return None


def _play_bubble_drop_raced(session: ControllerSession, label: str) -> SuperMetroidState | None:
    """Race Zeni's direct shaft drop in isolated worker emulators via ``race_map``.

    Scores full end-to-end frames including Single Chamber door settle so camera
    scroll is minimized automatically. Returns settled state or None for beam fallback.
    """
    env = getattr(session, "env", None)
    if env is None or not hasattr(env, "em"):
        return None
    from super_metroid.routes.skills.race import race_map

    st0 = session.state
    unspins = (0, 1) if (st0.vertical_direction != 0 or st0.samus_y < 138) else (0,)
    # Cover grounded (~22-36) and airborne (~30-46) top-lip run lengths cleanly.
    t_range = range(22, 47, 2) if 0 in unspins and 1 not in unspins else range(28, 47, 2)
    jobs = [
        (u, tl, tn, pr, 350)
        for u in unspins
        for tl in t_range
        for tn in (0, 4, 6)
        for pr in (0, 1)
    ]
    results = race_map(session, _bubble_drop_trial, jobs)
    clears = [
        (res[0], res[1], -res[2], cfg)
        for cfg, res in zip(jobs, results)
        if res is not None
    ]
    if not clears:
        return None
    # Refine +-1 frame around the best t_left and t_neu for exact frame optimality.
    _, _, _, (bu, btl, btn, bpr, _) = min(clears)
    refine_jobs = [
        (bu, tl, tn, pr, sy)
        for tl in range(max(16, btl - 2), btl + 3)
        for tn in (max(0, btn - 2), btn, btn + 2)
        for pr in (0, 1)
        for sy in (348, 362)
    ]
    ref_results = race_map(session, _bubble_drop_trial, refine_jobs)
    for cfg, res in zip(refine_jobs, ref_results):
        if res is not None:
            clears.append((res[0], res[1], -res[2], cfg))
    tot_f, door_f, neg_hp, (unspin, t_left, t_neu, pump_r, shot_y) = min(clears)
    print(
        f"[{label}] raced drop: {tot_f}f total (door@{door_f}f, hp={-neg_hp}, "
        f"unspin={unspin}, left={t_left}, neu={t_neu}, pump={pump_r}, shot_y={shot_y})",
        flush=True,
    )
    acts = (
        chord("L+B"), chord("L+B+l"), chord("L+B+X"),
        chord("R+B"), chord("R+B+l"), chord("R+B+X"), chord("-"),
    )
    shot_done = False
    for f in range(door_f + 8):
        st = session.state
        if st.room_id == ROOM_SINGLE_CHAMBER or st.game_state != 8 or st.door_transition:
            break
        act, shot_done = _bubble_drop_action(
            f, st.samus_x, st.samus_y, st.vertical_direction, shot_done,
            unspin, t_left, t_neu, pump_r, shot_y, acts,
        )
        session.step(act, reason=f"{label}_drop")
    return wait_ordinary_room(
        session, ROOM_SINGLE_CHAMBER, settle_frames=BSC_SINGLE_SETTLE, label=label
    )


def play_bubble_to_single_chamber_searched(session: ControllerSession) -> SuperMetroidState:
    """Bubble Mountain top-right → Single Chamber: raced direct drop with searched fallback."""
    label = "bubble_to_single_chamber_searched"
    require_room(session, ROOM_BUBBLE, label)
    if session.state.selected_item:
        hold(session, 1, "LEFT", "B", "Y", reason=f"{label}_beam")
    if session.state.samus_y <= BSC_TOP_Y_MAX:
        raced = _play_bubble_drop_raced(session, label)
        if raced is not None:
            return raced
    st = session.state
    fast = replace(_DOOR_FAST, guide=((st.samus_x, st.samus_y),) + _DOOR_FAST.guide[1:])
    try:
        return play_door_leg(session, (fast,), ROOM_SINGLE_CHAMBER, label=label, keep=14, settle_frames=BSC_SINGLE_SETTLE)
    except (RuntimeError, TimeoutError):
        fb = replace(_DOOR, guide=((st.samus_x, st.samus_y),) + _DOOR.guide[1:])
        return play_door_leg(session, (fb,), ROOM_SINGLE_CHAMBER, label=f"{label}_fb", keep=6, settle_frames=BSC_SINGLE_SETTLE)


__all__ = ["play_bubble_to_single_chamber", "play_bubble_to_single_chamber_searched"]
