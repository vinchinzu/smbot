"""Blue/gray door stage, beam-open, and period exit-push helpers.

Kraid return (and similar reverse hops) share a frozen open-loop pattern:

1. Lip backoff + face + release (do not fire while walking into the shell)
2. Standing beam shot/fuse cycles
3. Period jump/spin/reshot/run until target room (optional transition drain)

Callers own frame budgets and reason labels. This module does not door-warp
or write progression RAM. Super-door pressure stays in :mod:`door`.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from super_metroid.door_kinematics import DoorExitTrace, DoorKinematics, JumpArcTrace
from super_metroid.ram import GameplayPhase, SuperMetroidState
from super_metroid.routes.controller_common import (
    CROUCH_POSES,
    ITEM_SPACE_JUMP,
    ensure_beam_ready,
    hold,
    is_morph,
    space_jump_want_a,
)

if TYPE_CHECKING:
    from super_metroid.routes.runtime import ControllerSession

GuardFn = Callable[[SuperMetroidState], None]
WrongRoomFn = Callable[[SuperMetroidState], None]
DynamicHopPred = Callable[["ControllerSession", SuperMetroidState], "ShortHopRule | None"]

_RISING = 1
_FALLING = 2
_RUNNING = 1
_WALL_BLOCK_MOVEMENT = 21
_WALL_BONK_POSES = frozenset({137, 138})

# Default jump-enter cadence used by Eye→Baby / Baby→Kihunter / Kraid→Eye.
# Windows on frame % 30: jump / jump-spin / reshot / run.
JUMP_ENTER_PERIOD = 30
JUMP_ENTER_JUMP_END = 4
JUMP_ENTER_SPIN_END = 10
JUMP_ENTER_RESHOT_END = 14


def lip_stage(
    session: ControllerSession,
    *,
    label: str,
    backoff: str = "RIGHT",
    face: str = "LEFT",
    backoff_frames: int = 8,
    face_frames: int = 8,
    release_frames: int = 6,
    settle_frames: int = 0,
) -> None:
    """Backoff off the door lip, face it, then release before beams."""
    if settle_frames > 0:
        hold(session, settle_frames, reason=f"{label}_approach_settle")
    hold(session, backoff_frames, backoff, reason=f"{label}_lip_backoff")
    hold(session, face_frames, face, reason=f"{label}_face")
    hold(session, release_frames, reason=f"{label}_face_release")


def beam_open_door(
    session: ControllerSession,
    *,
    label: str,
    shots: int = 6,
    shot_frames: int = 4,
    fuse_frames: int = 14,
    shot_buttons: Sequence[str] = ("X",),
) -> None:
    """Standing beam/Super shot + fuse cycles (no walk into the shell)."""
    for _ in range(shots):
        hold(session, shot_frames, *shot_buttons, reason=f"{label}_door_shot")
        hold(session, fuse_frames, reason=f"{label}_door_fuse")


def drain_door_transition(
    session: ControllerSession,
    target_room: int,
    *,
    max_frames: int = 80,
    reason: str = "transition",
) -> SuperMetroidState:
    """Idle through a door transition until ordinary in ``target_room``."""
    state = session.state
    for _ in range(max_frames):
        state = hold(session, 1, reason=reason)
        if state.room_id == target_room and state.door_transition == 0:
            break
    return state


def period_exit_push(
    session: ControllerSession,
    target_room: int,
    *,
    label: str,
    max_frames: int,
    period: int,
    windows: Sequence[tuple[int, Sequence[str], str]],
    transition_drain: int = 0,
    transition_reason: str | None = None,
    guard: GuardFn | None = None,
    on_wrong_room: WrongRoomFn | None = None,
    on_state: Callable[[SuperMetroidState], None] | None = None,
) -> SuperMetroidState:
    """Hold period-cadence inputs until ``target_room`` or timeout.

    ``windows`` is ordered ``(end_exclusive, buttons, reason_suffix)`` on
    ``frame % period``. The last window's end should be ``<= period``; any
    remainder uses the last window (callers usually cover the full period).

    Optional ``transition_drain`` idles after ``door_transition`` fires so the
    hop can settle in the target room without walking mid-transition.
    """
    if not windows:
        raise ValueError(f"{label}: period_exit_push requires at least one window")
    drain_reason = transition_reason or f"{label}_transition"
    for index in range(max_frames):
        phase = index % period
        buttons: Sequence[str] = windows[-1][1]
        reason_suffix = windows[-1][2]
        for end, btns, suffix in windows:
            if phase < end:
                buttons = btns
                reason_suffix = suffix
                break
        state = hold(session, 1, *buttons, reason=f"{label}_{reason_suffix}")
        if guard is not None:
            guard(state)
        if on_state is not None:
            on_state(state)
        if state.room_id == target_room:
            return state
        if on_wrong_room is not None and state.room_id != target_room:
            # Caller decides whether the current room is fatal (may raise).
            on_wrong_room(state)
        if transition_drain > 0 and state.door_transition:
            state = drain_door_transition(
                session,
                target_room,
                max_frames=transition_drain,
                reason=drain_reason,
            )
            if state.room_id == target_room:
                return state
    raise TimeoutError(f"{label}: exit timed out: {session.state}")


def jump_enter_exit(
    session: ControllerSession,
    target_room: int,
    *,
    label: str,
    direction: str = "LEFT",
    max_frames: int = 700,
    period: int = JUMP_ENTER_PERIOD,
    jump_end: int = JUMP_ENTER_JUMP_END,
    spin_end: int = JUMP_ENTER_SPIN_END,
    reshot_end: int = JUMP_ENTER_RESHOT_END,
    transition_drain: int = 80,
    guard: GuardFn | None = None,
    on_wrong_room: WrongRoomFn | None = None,
) -> SuperMetroidState:
    """Jump-enter a horizontal blue/gray door (elevated trigger band).

    Default cadence matches Eye→Baby / Baby→Kihunter / Kraid→Eye reverse:
    jump → jump-spin → reshot → run on a 30-frame period.
    """
    return period_exit_push(
        session,
        target_room,
        label=label,
        max_frames=max_frames,
        period=period,
        windows=(
            (jump_end, (direction, "A"), "jump"),
            (spin_end, (direction, "A", "B"), "jump_spin"),
            (reshot_end, ("X",), "reshot"),
            (period, (direction, "B"), "exit"),
        ),
        transition_drain=transition_drain,
        transition_reason=f"{label}_transition",
        guard=guard,
        on_wrong_room=on_wrong_room,
    )


@dataclass(frozen=True)
class ShortHopRule:
    """State-driven jump launch and early-release threshold for a horizontal pass.

    ``y`` increases downward in Super Metroid room coordinates, so ``min_y``
    triggers when Samus is at or below that floor height, and ``release_y``
    releases ``A`` the first frame Samus rises to ``samus_y <= release_y``.
    """

    x_range: tuple[int, int]
    min_y: int | None = None
    max_y: int | None = None
    release_y: int | None = None
    release_vy: int | None = None
    max_hold_frames: int = 16
    min_hold_frames: int = 1
    require_running: bool = False
    label: str = "hop"

    def matches(self, state: SuperMetroidState) -> bool:
        lo, hi = self.x_range
        if not (lo <= state.samus_x <= hi):
            return False
        if self.min_y is not None and state.samus_y < self.min_y:
            return False
        if self.max_y is not None and state.samus_y > self.max_y:
            return False
        return True


@dataclass(frozen=True)
class HorizontalDoorExitConfig:
    """Bounded state-driven horizontal dash, short-hop, and carried door exit."""

    direction: str
    hop_rules: tuple[ShortHopRule, ...] = ()
    dynamic_hop_pred: DynamicHopPred | None = None
    floor_recover_y: int | None = None
    recover_release_y: int | None = None
    recover_max_hold: int = 24
    shoot_x_range: tuple[int, int] | None = None
    shoot_y_range: tuple[int, int] | None = None
    shoot_every: int = 0
    shoot_aim: str | None = None
    arm_pump: bool = False
    carry_momentum: bool = True
    wait_cutscene_pose0: bool = False
    preload_cutscene_input: bool = True
    allow_space_jump: bool = True
    ensure_beam: bool = True
    stall_hop_frames: int = 10
    stall_hop_max_hold: int = 18
    stall_unpin_frames: int = 38
    max_stall_recoveries: int = 3
    timeout: int = 420
    transition_timeout: int = 260
    allowed_rooms: tuple[int, ...] | None = None


def _check_exit_guards(
    state: SuperMetroidState,
    allowed_rooms: tuple[int, ...] | None,
    *,
    label: str,
    phase: str,
) -> None:
    if state.health <= 0 or state.phase is GameplayPhase.DEATH_OR_GAME_OVER:
        raise RuntimeError(
            f"{label}: Samus died during {phase} at frame={state.frame} "
            f"room=0x{state.room_id:04X} xy=({state.samus_x},{state.samus_y}) "
            f"pose={state.pose} E={state.health}"
        )
    if allowed_rooms is not None and state.room_id not in allowed_rooms:
        allowed_hex = ", ".join(f"0x{r:04X}" for r in allowed_rooms)
        raise RuntimeError(
            f"{label}: unexpected room 0x{state.room_id:04X} during {phase} "
            f"(allowed: {allowed_hex}) at frame={state.frame} "
            f"xy=({state.samus_x},{state.samus_y}) pose={state.pose}"
        )


def _append_arc(
    trace: DoorExitTrace | None,
    open_arc: dict[str, object] | None,
    end_state: SuperMetroidState,
    *,
    default_reason: str,
) -> None:
    if trace is None or open_arc is None:
        return
    if open_arc["release_frame"] is None:
        open_arc["release_frame"] = end_state.frame
        open_arc["release_x"] = end_state.samus_x
        open_arc["release_y"] = end_state.samus_y
        open_arc["release_vy"] = end_state.velocity_y
        open_arc["release_reason"] = default_reason
    trace.jumps.append(
        JumpArcTrace(
            label=str(open_arc["label"]),
            launch_frame=int(open_arc["launch_frame"]),
            launch_x=int(open_arc["launch_x"]),
            launch_y=int(open_arc["launch_y"]),
            launch_vx=int(open_arc["launch_vx"]),
            launch_mx=int(open_arc["launch_mx"]),
            launch_pose=int(open_arc["launch_pose"]),
            release_frame=open_arc["release_frame"],
            release_x=open_arc["release_x"],
            release_y=open_arc["release_y"],
            release_vy=open_arc["release_vy"],
            release_reason=str(open_arc["release_reason"]),
            peak_y=int(open_arc["peak_y"]),
            land_frame=end_state.frame,
            land_x=end_state.samus_x,
            land_y=end_state.samus_y,
            repress_count=int(open_arc["repress_count"]),
        )
    )


def _finalize_trace(
    trace: DoorExitTrace | None,
    entry_state: SuperMetroidState,
    settled_state: SuperMetroidState,
    *,
    open_arc: dict[str, object] | None,
) -> None:
    if trace is None:
        return
    _append_arc(trace, open_arc, settled_state, default_reason="door_trigger")
    trace.settled_frame = settled_state.frame
    trace.settled_kinematics = DoorKinematics.from_state(settled_state)
    trace.resource_deltas = {
        "health": settled_state.health - entry_state.health,
        "missiles": settled_state.missiles - entry_state.missiles,
        "super_missiles": settled_state.super_missiles - entry_state.super_missiles,
        "power_bombs": settled_state.power_bombs - entry_state.power_bombs,
    }


def _target_label(target_room: int | None, from_room: int) -> str:
    return f"0x{target_room:04X}" if target_room is not None else f"any room != 0x{from_room:04X}"


def _reached_dest(
    room_id: int,
    *,
    from_room: int,
    target_room: int | None,
    allowed_rooms: tuple[int, ...] | None,
) -> bool:
    if allowed_rooms is None or target_room is None:
        return room_id != from_room
    return room_id == target_room


def _drain_carried_transition(
    session: ControllerSession,
    target_room: int | None,
    config: HorizontalDoorExitConfig,
    *,
    label: str,
    from_room: int,
    allowed_rooms: tuple[int, ...] | None,
    entry_state: SuperMetroidState,
    trigger_state: SuperMetroidState,
    trace: DoorExitTrace | None,
    open_arc: dict[str, object] | None,
) -> SuperMetroidState:
    """Carry run buttons across ``gs!=8``/``door_transition`` to first settled frame."""
    state = session.state
    if trace is not None:
        if trace.door_trigger_frame is None:
            trace.door_trigger_frame = state.frame
        if trace.trigger_kinematics is None:
            trace.trigger_kinematics = DoorKinematics.from_state(trigger_state)
    carry_btns: tuple[str, ...] = (config.direction, "B") if config.carry_momentum else ()
    for _ in range(config.transition_timeout):
        state = session.state
        _check_exit_guards(state, allowed_rooms, label=label, phase="transition")
        reached = _reached_dest(
            state.room_id,
            from_room=from_room,
            target_room=target_room,
            allowed_rooms=allowed_rooms,
        )
        if reached and trace is not None and trace.room_flip_frame is None:
            trace.room_flip_frame = state.frame
        if reached and state.game_state == 8 and state.door_transition == 0:
            if trace is not None and target_room is None:
                trace.target_room = state.room_id
            _finalize_trace(trace, entry_state, state, open_arc=open_arc)
            return state
        hold(session, 1, *carry_btns, reason=f"{label}_door")
    state = session.state
    raise TimeoutError(
        f"{label}: transition timed out before settled {_target_label(target_room, from_room)}: "
        f"frame={state.frame} room=0x{state.room_id:04X} gs={state.game_state} "
        f"dt={state.door_transition} xy=({state.samus_x},{state.samus_y}) pose={state.pose}"
    )


def dash_exit_horizontal(
    session: ControllerSession,
    target_room: int | None,
    config: HorizontalDoorExitConfig,
    *,
    label: str,
    trace_out: list[DoorExitTrace] | None = None,
) -> SuperMetroidState:
    """State-driven short-hop, arm-pump, pre-open shot, and momentum-carried door exit.

    Separately instruments cutscene wait, active input clock, jump launch/release
    thresholds, door trigger, room flip, and first settled frame in ``target_room``
    (or any room different from the entry room when ``config.allowed_rooms is None``).
    Returns on the exact first frame with the destination reached, ``game_state == 8``,
    and ``door_transition == 0`` (no artificial post-settle idle padding).
    """
    direction = config.direction.upper()
    if direction not in ("LEFT", "RIGHT"):
        raise ValueError(f"{label}: direction must be 'LEFT' or 'RIGHT', got {config.direction!r}")
    want_right = direction == "RIGHT"
    away = "LEFT" if want_right else "RIGHT"

    entry_state = session.state
    from_room = entry_state.room_id
    allowed_rooms = config.allowed_rooms
    _check_exit_guards(entry_state, allowed_rooms, label=label, phase="entry")

    trace: DoorExitTrace | None = None
    if trace_out is not None:
        trace = DoorExitTrace(
            label=label,
            from_room=from_room,
            target_room=target_room if target_room is not None else 0,
            direction=direction,
            start_frame=entry_state.frame,
            entry_kinematics=DoorKinematics.from_state(entry_state),
        )
        trace_out.append(trace)

    if (
        target_room is not None
        and entry_state.room_id == target_room
        and entry_state.game_state == 8
        and entry_state.door_transition == 0
    ):
        _finalize_trace(trace, entry_state, entry_state, open_arc=None)
        return entry_state

    prev_state = entry_state
    best_progress_x = entry_state.samus_x
    stall = 0
    stall_recoveries = 0
    jump_held = False
    hop_held = 0
    active_rule: ShortHopRule | None = None
    open_arc: dict[str, object] | None = None
    cap_shot_fired = False
    aim_primed = False
    last_cap_reshot_x: int | None = None
    arm_phase = 0
    control_seen = not (config.wait_cutscene_pose0 and entry_state.pose == 0)
    if control_seen and trace is not None:
        trace.first_control_frame = entry_state.frame

    def _close_arc(st: SuperMetroidState) -> None:
        nonlocal open_arc, active_rule
        _append_arc(trace, open_arc, st, default_reason="land")
        open_arc = None
        active_rule = None

    for tick in range(config.timeout):
        st = session.state
        _check_exit_guards(st, allowed_rooms, label=label, phase="approach")

        if (
            _reached_dest(
                st.room_id,
                from_room=from_room,
                target_room=target_room,
                allowed_rooms=allowed_rooms,
            )
            or st.game_state != 8
            or st.door_transition != 0
        ):
            return _drain_carried_transition(
                session,
                target_room,
                config,
                label=label,
                from_room=from_room,
                allowed_rooms=allowed_rooms,
                entry_state=entry_state,
                trigger_state=prev_state,
                trace=trace,
                open_arc=open_arc,
            )

        # Wait through Landing Site ship cutscene (pose==0) without counting stall.
        if not control_seen:
            if st.pose != 0 or st.samus_x != entry_state.samus_x:
                control_seen = True
                best_progress_x = st.samus_x
                if trace is not None:
                    trace.first_control_frame = st.frame
            else:
                if trace is not None:
                    trace.wait_cutscene_frames += 1
                btns = (direction, "B") if config.preload_cutscene_input else ()
                prev_state = st
                hold(session, 1, *btns, reason=f"{label}_cutscene")
                continue

        if trace is not None:
            trace.input_frames += 1

        # Ensure beam is selected once control is active (if door/corridor shooting is enabled).
        want_shooting = config.shoot_x_range is not None or config.shoot_y_range is not None
        if config.ensure_beam and want_shooting and st.selected_item != 0:
            prev_state = st
            hold(session, 1, "Y", reason=f"{label}_beam")
            jump_held = False
            continue

        # Recover from morph or crouch poses without dropping into a blocking sub-loop.
        if is_morph(st.pose) or st.pose in CROUCH_POSES:
            prev_state = st
            btns = ("UP",) if (tick % 2 == 0) else ()
            hold(session, 1, *btns, reason=f"{label}_stand")
            jump_held = False
            continue

        grounded = st.vertical_direction == 0
        if grounded and open_arc is not None:
            _close_arc(st)

        # Moonwalk-safe 1-frame turn when grounded facing away from travel direction.
        facing_ok = st.facing_right if want_right else st.facing_left
        if grounded and not facing_ok:
            prev_state = st
            hold(session, 1, direction, reason=f"{label}_turn")
            jump_held = False
            hop_held = 0
            continue

        # Forward progress & stall tracking.
        progressed = (st.samus_x > best_progress_x + 1) if want_right else (st.samus_x < best_progress_x - 1)
        if progressed:
            best_progress_x = st.samus_x
            stall = 0
        else:
            stall += 1

        in_shoot_x = config.shoot_x_range is None or (
            config.shoot_x_range[0] <= st.samus_x <= config.shoot_x_range[1]
        )
        in_shoot_y = config.shoot_y_range is None or (
            config.shoot_y_range[0] <= st.samus_y <= config.shoot_y_range[1]
        )
        can_cap_reshot = last_cap_reshot_x is None or abs(st.samus_x - last_cap_reshot_x) > 4
        near_door_blocked = (
            can_cap_reshot
            and in_shoot_x
            and in_shoot_y
            and (st.pose in _WALL_BONK_POSES or (stall >= 10 and config.shoot_x_range is not None))
        )

        # If bonked directly on a closed blue cap lip, step back 2f and re-shoot once per x.
        if grounded and near_door_blocked and stall >= 12 and stall_recoveries < config.max_stall_recoveries:
            stall_recoveries += 1
            last_cap_reshot_x = st.samus_x
            if trace is not None:
                trace.stall_recoveries += 1
                trace.shots_fired += 1
            hold(session, 2, away, reason=f"{label}_cap_back")
            hold(session, 1, direction, reason=f"{label}_cap_face")
            hold(session, 1, direction, "X", reason=f"{label}_cap_reshot")
            cap_shot_fired = True
            stall = 0
            jump_held = False
            prev_state = session.state
            continue

        # Conservative unpin recovery if pinned against a pit wall or tall step mid-room.
        if (
            grounded
            and not near_door_blocked
            and stall >= config.stall_unpin_frames
            and stall_recoveries < config.max_stall_recoveries
        ):
            stall_recoveries += 1
            if trace is not None:
                trace.stall_recoveries += 1
            hold(session, 1, away, reason=f"{label}_unpin_turn")
            hold(session, 10, away, reason=f"{label}_unpin_back")
            hold(session, 1, direction, reason=f"{label}_unpin_face")
            hold(session, 18, "A", reason=f"{label}_unpin_up")
            hold(session, 14, direction, "B", "A", reason=f"{label}_unpin_over")
            stall = 0
            jump_held = True
            hop_held = 0
            prev_state = session.state
            continue

        # Decide short-hop launch, early release, or Space Jump repress.
        jump = False
        if grounded:
            matched_rule: ShortHopRule | None = None
            if config.dynamic_hop_pred is not None:
                matched_rule = config.dynamic_hop_pred(session, st)
            if matched_rule is None:
                for rule in config.hop_rules:
                    if rule.matches(st):
                        matched_rule = rule
                        break
            if matched_rule is None and config.floor_recover_y is not None and st.samus_y > config.floor_recover_y:
                matched_rule = ShortHopRule(
                    x_range=(st.samus_x, st.samus_x),
                    release_y=config.recover_release_y,
                    max_hold_frames=config.recover_max_hold,
                    label="floor_recover",
                )
            if (
                matched_rule is None
                and not near_door_blocked
                and (stall >= config.stall_hop_frames or st.movement_type == _WALL_BLOCK_MOVEMENT)
            ):
                matched_rule = ShortHopRule(
                    x_range=(st.samus_x, st.samus_x),
                    release_y=config.recover_release_y,
                    max_hold_frames=config.stall_hop_max_hold,
                    label="stall_hop",
                )

            if matched_rule is not None and not jump_held:
                if matched_rule.require_running and st.movement_type != _RUNNING:
                    prev_state = st
                    hold(session, 1, direction, "B", reason=f"{label}_runup")
                    jump_held = False
                    continue
                jump = True
                active_rule = matched_rule
                hop_held = 1
                open_arc = {
                    "label": matched_rule.label,
                    "launch_frame": st.frame,
                    "launch_x": st.samus_x,
                    "launch_y": st.samus_y,
                    "launch_vx": st.velocity_x,
                    "launch_mx": st.momentum_x,
                    "launch_pose": st.pose,
                    "release_frame": None,
                    "release_x": None,
                    "release_y": None,
                    "release_vy": None,
                    "release_reason": "",
                    "peak_y": st.samus_y,
                    "repress_count": 0,
                }
            else:
                hop_held = 0
        else:
            if open_arc is None:
                open_arc = {
                    "label": "entry_air",
                    "launch_frame": st.frame,
                    "launch_x": st.samus_x,
                    "launch_y": st.samus_y,
                    "launch_vx": st.velocity_x,
                    "launch_mx": st.momentum_x,
                    "launch_pose": st.pose,
                    "release_frame": None,
                    "release_x": None,
                    "release_y": None,
                    "release_vy": None,
                    "release_reason": "",
                    "peak_y": st.samus_y,
                    "repress_count": 0,
                }
            else:
                open_arc["peak_y"] = min(int(open_arc["peak_y"]), st.samus_y)

            rule = active_rule or ShortHopRule(
                x_range=(st.samus_x, st.samus_x),
                release_y=config.recover_release_y,
                max_hold_frames=config.recover_max_hold,
                label="air",
            )
            if st.vertical_direction == _RISING and jump_held:
                release_reason = ""
                if hop_held >= rule.min_hold_frames:
                    if rule.release_y is not None and st.samus_y <= rule.release_y:
                        release_reason = "y_threshold"
                    elif rule.release_vy is not None and st.velocity_y <= rule.release_vy:
                        release_reason = "vy_threshold"
                    elif hop_held >= rule.max_hold_frames:
                        release_reason = "max_hold"
                if release_reason:
                    jump = False
                    if open_arc["release_frame"] is None:
                        open_arc["release_frame"] = st.frame
                        open_arc["release_x"] = st.samus_x
                        open_arc["release_y"] = st.samus_y
                        open_arc["release_vy"] = st.velocity_y
                        open_arc["release_reason"] = release_reason
                else:
                    jump = True
                    hop_held += 1
            elif st.vertical_direction == _FALLING:
                if jump_held and open_arc["release_frame"] is None:
                    open_arc["release_frame"] = st.frame
                    open_arc["release_x"] = st.samus_x
                    open_arc["release_y"] = st.samus_y
                    open_arc["release_vy"] = st.velocity_y
                    open_arc["release_reason"] = "apex"
                need_repress = (
                    config.allow_space_jump
                    and bool(st.equipped_items & ITEM_SPACE_JUMP)
                    and config.floor_recover_y is not None
                    and st.samus_y > config.floor_recover_y
                )
                if need_repress and space_jump_want_a(st, jump_held, fall_speed=1):
                    jump = True
                    hop_held = 1
                    open_arc["repress_count"] = int(open_arc["repress_count"]) + 1
                else:
                    jump = False

        # Close-range blue cap shot (single pre-open shot or periodic fire).
        # With shoot_aim (e.g. "R" angle-up), prime the aim button 1 frame before X.
        shoot = False
        aim_btn: tuple[str, ...] = ()
        if want_shooting and in_shoot_x and in_shoot_y and facing_ok and not jump:
            want_fire_now = (
                (tick % config.shoot_every == 0)
                if config.shoot_every > 0
                else (not cap_shot_fired or (stall >= 6 and stall % 10 == 6))
            )
            if want_fire_now:
                if config.shoot_aim and not aim_primed and not cap_shot_fired:
                    aim_btn = (config.shoot_aim,)
                    aim_primed = True
                else:
                    if config.shoot_aim and not cap_shot_fired:
                        aim_btn = (config.shoot_aim,)
                    shoot = True
                    cap_shot_fired = True
                    aim_primed = False
        if shoot and trace is not None:
            trace.shots_fired += 1

        # Arm-pumping (alternate L while grounded running without breaking shots/jumps).
        arm_pump_btn: tuple[str, ...] = ()
        if config.arm_pump and grounded and not jump and not shoot and not aim_btn and st.movement_type == _RUNNING:
            if arm_phase & 1:
                arm_pump_btn = ("L",)
            arm_phase += 1

        prev_state = st
        hold(
            session,
            1,
            direction,
            "B",
            *aim_btn,
            *arm_pump_btn,
            *(("A",) if jump else ()),
            *(("X",) if shoot else ()),
            reason=label,
        )
        jump_held = jump

    st = session.state
    raise TimeoutError(
        f"{label}: timed out after {config.timeout}f before {_target_label(target_room, from_room)}: "
        f"frame={st.frame} room=0x{st.room_id:04X} xy=({st.samus_x},{st.samus_y}) "
        f"vx={st.velocity_x} mx={st.momentum_x} vy={st.velocity_y} pose={st.pose} "
        f"items=0x{st.equipped_items:04X} stall={stall} recoveries={stall_recoveries}"
    )


__all__ = [
    "JUMP_ENTER_PERIOD",
    "JUMP_ENTER_JUMP_END",
    "JUMP_ENTER_SPIN_END",
    "JUMP_ENTER_RESHOT_END",
    "HorizontalDoorExitConfig",
    "ShortHopRule",
    "lip_stage",
    "beam_open_door",
    "dash_exit_horizontal",
    "drain_door_transition",
    "period_exit_push",
    "jump_enter_exit",
]
