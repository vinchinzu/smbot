"""Shared Samus controller primitives for Super Metroid route modules.

Used by KPDR controllers (including Super collect / Big Pink). Keep
composable movement / exit helpers here; route-specific choreography stays in
segment modules.

Hybrid policy surface (raise abstraction without dropping raw timing):
- :func:`wait_until` / :func:`wait_requirement` — RAM gates
- :func:`require_state` — fail with StateRequirement failure strings
- :func:`hold_until` — hold buttons while polling a predicate
- :func:`play_run_shoot_exit` / :func:`traverse_door` — horizontal door exits
- :func:`collect_item_mask` — wait for PLM item bit
- :func:`wait_ordinary_room` — multi-truth settle (room + phase + door)
- :func:`walljump_once` / :func:`consecutive_walljumps` — room-agnostic WJ
  pulses (Bubble Phase D, Spazer, …)
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from super_metroid.policy import StateRequirement
from super_metroid.ram import (
    GameplayPhase,
    SuperMetroidState,
    read_bank7e_wram,
    read_wram_u16,
)
from super_metroid.routes.runtime import ControllerSession, hold

# Private aliases kept for segment modules that historically imported them.
_hold = hold

# Morph-ball poses observed on Super routes (and facing/air/fall/Spring Ball variants).
# 29=0x1D, 30=0x1E falling; 31=0x1F, 32=0x20; 49=0x31, 50=0x32;
# 65=0x41, 66=0x42 ground/move; 121..128=0x79..0x80 Spring Ball ground/move/fall/jump.
MORPH_POSES = frozenset({
    29, 30, 31, 32, 49, 50, 65, 66,
    121, 122, 123, 124, 125, 126, 127, 128,
})

# Wall-latch pose (ready to wall-jump). Shared across Bubble, Alcatraz, Spazer.
POSE_WALL_LATCH = 132
POSE_ELEVATOR = 155
CROUCH_POSES = frozenset({39, 40})
ITEM_SCREW_ATTACK = 0x0008
ITEM_SPACE_JUMP = 0x0200
ITEM_SPEED_BOOSTER = 0x2000
_RUNNING = 1
_SPIN_JUMP = 3
_FACING_RIGHT = 8
_RISING = 1
_FALLING = 2


def signed_vertical_velocity(state: SuperMetroidState) -> int:
    """Return signed vertical pixel speed (<0 rising, >0 falling, 0 grounded)."""
    vy = state.velocity_y if state.velocity_y < 0x8000 else state.velocity_y - 0x10000
    if state.vertical_direction == 1:
        return -abs(vy)
    if state.vertical_direction == 2:
        return abs(vy)
    return 0


def fast_select_weapon(
    session: ControllerSession,
    target: int,
    *,
    label: str = "sel",
    max_cycles: int = 12,
) -> None:
    """Select ``target`` weapon using fast Y item-cancel before SELECT cycling."""
    if session.state.selected_item == target:
        return
    if target == 0:
        hold(session, 1, "Y", reason=f"{label}_y")
        hold(session, 1, reason=f"{label}_ys")
        if session.state.selected_item == 0:
            return
    elif session.state.selected_item > target:
        hold(session, 1, "Y", reason=f"{label}_rst")
        hold(session, 1, reason=f"{label}_rsts")
    for _ in range(max_cycles):
        if session.state.selected_item == target:
            return
        hold(session, 1, "SELECT", reason=f"{label}_sel")
        hold(session, 1, reason=f"{label}_sels")
    if session.state.selected_item != target:
        raise RuntimeError(
            f"{label}: could not select weapon {target}, still {session.state.selected_item}"
        )


def morph_pose_confirmed(
    session: ControllerSession,
    *,
    label: str = "morph",
    attempts: int = 8,
) -> SuperMetroidState:
    """Double-tap DOWN with short polling until pose confirms morph ball."""
    for _ in range(attempts):
        if is_morph(session.state.pose):
            return session.state
        hold(session, 2, "DOWN", reason=f"{label}_m1")
        hold(session, 2, reason=f"{label}_mr")
        hold(session, 3, "DOWN", reason=f"{label}_m2")
        for _ in range(10):
            if is_morph(session.state.pose):
                return session.state
            hold(session, 1, reason=f"{label}_mw")
    st = session.state
    raise TimeoutError(
        f"{label}: failed to morph (pose={st.pose}, xy=({st.samus_x},{st.samus_y}))"
    )


def stand_fully(
    session: ControllerSession,
    *,
    label: str = "stand",
    attempts: int = 16,
) -> SuperMetroidState:
    """Press UP until Samus leaves both morph poses and crouch poses (39/40)."""
    for _ in range(attempts):
        st = session.state
        if not is_morph(st.pose) and st.pose not in CROUCH_POSES:
            return st
        hold(session, 2, "UP", reason=f"{label}_up")
        hold(session, 2, reason=f"{label}_gap")
    st = session.state
    raise TimeoutError(
        f"{label}: failed to unmorph/stand (pose={st.pose}, xy=({st.samus_x},{st.samus_y}))"
    )


@dataclass(frozen=True)
class MorphPolicy:
    """Attempt-scaled frame budget for pose-confirmed double-tap morph."""

    max_attempts: int = 5
    base_up: int = 4
    up_step: int = 2
    max_up_extra_steps: int = 3
    base_idle: int = 3
    base_tap1: int = 5
    tap1_step: int = 2
    base_tap2: int = 6
    tap2_step: int = 3
    release: int = 3
    base_poll: int = 28
    poll_step: int = 4

    def up_frames(self, attempt: int) -> int:
        return self.base_up + min(attempt, self.max_up_extra_steps) * self.up_step

    def idle_frames(self, attempt: int) -> int:
        return self.base_idle + attempt

    def tap1_frames(self, attempt: int) -> int:
        return self.base_tap1 + attempt * self.tap1_step

    def tap2_frames(self, attempt: int) -> int:
        return self.base_tap2 + attempt * self.tap2_step

    def poll_timeout(self, attempt: int) -> int:
        return self.base_poll + attempt * self.poll_step


DEFAULT_MORPH_POLICY = MorphPolicy()


def require_room(session: ControllerSession, room_id: int, label: str) -> None:
    """Raise if the session is not in ``room_id``."""
    state = session.state
    if state.room_id != room_id:
        raise RuntimeError(
            f"{label}: expected room 0x{room_id:04X}, got 0x{state.room_id:04X} "
            f"at frame {session.frame}"
        )


_require_room = require_room


def select_weapon(
    session: ControllerSession, target: int, *, max_cycles: int = 8
) -> None:
    """Cycle SELECT until ``selected_item`` matches ``target`` (0–3)."""
    for _ in range(max_cycles):
        if session.state.selected_item == target:
            return
        hold(session, 1, "SELECT", reason="select_weapon")
        hold(session, 25, reason="select_weapon_settle")
    if session.state.selected_item != target:
        raise RuntimeError(
            f"could not select weapon {target}, still {session.state.selected_item}"
        )


_select_weapon = select_weapon


def is_morph(pose: int) -> bool:
    """True when Samus is in morph/spring-ball pose (any facing)."""
    return pose in MORPH_POSES


def unmorph(session: ControllerSession) -> None:
    """Leave morph / crouch poses that block ordinary standing inputs."""
    pose = session.state.pose
    if pose in (39, 40, 137, 138, 9, 10) or is_morph(pose):
        hold(session, 8, "UP", reason="unmorph")
        if not is_morph(session.state.pose):
            hold(session, 8, "A", reason="unmorph")
        hold(session, 10, reason="unmorph_settle")


_unmorph = unmorph


def wait_until(
    session: ControllerSession,
    pred: Callable[[SuperMetroidState], bool],
    *,
    timeout: int = 120,
    reason: str = "wait",
) -> SuperMetroidState:
    """Idle one frame at a time until ``pred(state)`` or raise ``TimeoutError``."""
    for _ in range(timeout):
        if pred(session.state):
            return session.state
        hold(session, 1, reason=reason)
    raise TimeoutError(f"{reason} timed out: {session.state}")


def settle_hold(
    session: ControllerSession, frames: int = 12, *, reason: str = "settle"
) -> SuperMetroidState:
    """Hold idle for a fixed settle window and preserve its reason label."""
    return hold(session, frames, reason=reason)


def short_hop(
    session: ControllerSession,
    direction: str,
    frames: int,
    *,
    buttons_extra: Sequence[str] = (),
    reason: str = "short_hop",
) -> SuperMetroidState:
    """Hold a directional jump with optional additional buttons."""
    return hold(session, frames, direction, *buttons_extra, reason=reason)


def vertical_hop(
    session: ControllerSession,
    frames: int,
    *,
    reason: str = "vertical_hop",
) -> SuperMetroidState:
    """Hold jump in place for a fixed vertical hop window."""
    return hold(session, frames, "A", reason=reason)


# ---------------------------------------------------------------------------
# Wall-jump skills (room-agnostic; Bubble / Parlor / Spazer consumers)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class WallJumpTiming:
    """One wall-jump pulse: optional delay into, into+A, amid A, flip+A.

    ``delay_into_frames``: face into the wall **without** A before the A press
    (delayed WJ window experiment). Product Bubble R15 uses 0.
    """

    into: str = "LEFT"
    flip: str = "RIGHT"
    into_frames: int = 20
    amid_frames: int = 4
    flip_frames: int = 8
    delay_into_frames: int = 0


def is_wall_latch(state: SuperMetroidState) -> bool:
    """True when Samus is in wall-latch pose (ready to wall-jump)."""
    return int(state.pose) == POSE_WALL_LATCH


def walljump_once(
    session: ControllerSession,
    timing: WallJumpTiming,
    *,
    reason: str = "wj",
    stop_when: Callable[[SuperMetroidState], bool] | None = None,
) -> SuperMetroidState:
    """Execute **one** wall-jump pulse (delay into → into+A → amid A → flip+A).

    Room-agnostic skill. Callers may pass ``stop_when`` for early exit (top
    band, room leave, track update). Timings are parameters — Bubble R15 and
    Parlor Alcatraz each pass their own.
    """
    tag = reason
    phases: list[tuple[int, tuple[str, ...], str]] = [
        (timing.delay_into_frames, (timing.into,), f"{tag}_delay"),
        (timing.into_frames, (timing.into, "A"), f"{tag}_into"),
        (timing.amid_frames, ("A",), f"{tag}_amid"),
        (timing.flip_frames, (timing.flip, "A"), f"{tag}_flip"),
    ]
    state = session.state
    for n, buttons, phase_reason in phases:
        for _ in range(n):
            state = hold(session, 1, *buttons, reason=phase_reason)
            if stop_when is not None and stop_when(state):
                return state
    return state


def consecutive_walljumps(
    session: ControllerSession,
    jumps: Sequence[WallJumpTiming],
    *,
    reason: str = "wj_chain",
    gap_frames: int = 0,
    stop_when: Callable[[SuperMetroidState], bool] | None = None,
) -> SuperMetroidState:
    """Chain N consecutive wall-jump pulses with optional idle gap between.

    Visible multi-room skill: Bubble Phase D (gap=0, R15 pair), post-Torizo
    Parlor Alcatraz left climb (gap settles between open-loop pulses).
    """
    state = session.state
    for i, timing in enumerate(jumps):
        if stop_when is not None and stop_when(state):
            return state
        state = walljump_once(
            session,
            timing,
            reason=f"{reason}_wj{i + 1}",
            stop_when=stop_when,
        )
        if stop_when is not None and stop_when(state):
            return state
        if gap_frames > 0 and i + 1 < len(jumps):
            for _ in range(gap_frames):
                state = hold(session, 1, reason=f"{reason}_gap")
                if stop_when is not None and stop_when(state):
                    return state
    return state


def wait_requirement(
    session: ControllerSession,
    requirement: StateRequirement,
    *,
    timeout: int = 120,
    reason: str = "wait_requirement",
) -> SuperMetroidState:
    """Idle until :class:`StateRequirement` matches live RAM (or timeout)."""
    try:
        return wait_until(
            session,
            requirement.matches,
            timeout=timeout,
            reason=reason,
        )
    except TimeoutError as exc:
        failures = requirement.failures(session.state)
        detail = "; ".join(failures) if failures else "predicate never true"
        raise TimeoutError(
            f"{reason} timed out ({detail}): frame={session.frame} "
            f"room=0x{session.state.room_id:04X} "
            f"xy=({session.state.samus_x},{session.state.samus_y})"
        ) from exc


def require_state(
    session: ControllerSession,
    requirement: StateRequirement,
    label: str,
) -> SuperMetroidState:
    """Raise immediately if live RAM fails ``requirement`` (no waiting)."""
    failures = requirement.failures(session.state)
    if failures:
        raise RuntimeError(
            f"{label}: {'; '.join(failures)}; "
            f"frame={session.frame} room=0x{session.state.room_id:04X} "
            f"xy=({session.state.samus_x},{session.state.samus_y}) "
            f"items=0x{session.state.collected_items:04X}"
        )
    return session.state


def hold_until(
    session: ControllerSession,
    pred: Callable[[SuperMetroidState], bool],
    *buttons: str,
    timeout: int = 120,
    reason: str = "hold_until",
) -> SuperMetroidState:
    """Hold ``buttons`` each frame until ``pred`` matches or timeout."""
    for _ in range(timeout):
        if pred(session.state):
            return session.state
        hold(session, 1, *buttons, reason=reason)
    raise TimeoutError(
        f"{reason} timed out: frame={session.frame} "
        f"room=0x{session.state.room_id:04X} xy=({session.state.samus_x},{session.state.samus_y})"
    )


def wait_ordinary_room(
    session: ControllerSession,
    room_id: int,
    *,
    settle_frames: int = 200,
    label: str,
    x_range: tuple[int, int] | None = None,
    y_range: tuple[int, int] | None = None,
    min_settle_frame: int = 15,
) -> SuperMetroidState:
    """Hold until multi-truth settle: room + ordinary phase + optional window."""
    for frame in range(settle_frames):
        state = hold(session, 1, reason=f"{label}_settle")
        if (
            state.room_id == room_id
            and state.game_state == 8
            and state.door_transition == 0
            and frame > min_settle_frame
        ):
            if x_range is not None and not (x_range[0] <= state.samus_x <= x_range[1]):
                continue
            if y_range is not None and not (y_range[0] <= state.samus_y <= y_range[1]):
                continue
            return state
    state = session.state
    if state.room_id != room_id:
        raise RuntimeError(
            f"{label}: expected 0x{room_id:04X}, got 0x{state.room_id:04X} @ {state}"
        )
    if x_range is not None or y_range is not None:
        raise TimeoutError(
            f"{label}: settled in room but position window missed "
            f"xy=({state.samus_x},{state.samus_y}) x_range={x_range} y_range={y_range}"
        )
    return state


_wait_ordinary_room = wait_ordinary_room


# Samus's movement handler in normal play; a suit sequence replaces it.
_STATE_HANDLER, _HANDLER_NORMAL = 0x0A42, 0xE695


def wait_item_box(
    session: ControllerSession,
    *,
    label: str,
    buttons: Sequence[str] = ("A",),
    suit_buttons: Sequence[str] = (),
) -> int:
    """Close a suit's message box as soon as the game allows and wait out the suit.

    Both waits are forced: the box runs an unconditional 360f loop ($85:8490)
    then checks raw JOY1 ($4218/$4219), so holding any button closes on the
    exact first accepted frame without missing odd frames. Passing
    ``suit_buttons`` (e.g. ``("LEFT", "B")``) starts Samus facing the exit
    direction on the first frame after the 165f suit animation ends.
    Call on the frame the item is collected; returns the frame the box closed.
    """
    def normal() -> bool:
        return read_wram_u16(session.env, _STATE_HANDLER) == _HANDLER_NORMAL

    box_btns = tuple(buttons) or ("A",)
    for _ in range(720):
        if not normal():
            break
        hold(session, 1, *box_btns, reason=f"{label}_box")
    else:
        raise TimeoutError(f"{label}: message box never closed: {session.state}")
    closed = session.frame
    suit_btns = tuple(suit_buttons)
    for _ in range(360):
        if normal():
            return closed
        hold(session, 1, *suit_btns, reason=f"{label}_suit")
    raise TimeoutError(f"{label}: suit sequence never ended: {session.state}")


def collect_item_mask(
    session: ControllerSession,
    item_mask: int,
    *,
    timeout: int = 600,
    reason: str = "collect_item",
    buttons: Sequence[str] = (),
) -> SuperMetroidState:
    """Hold optional buttons until ``collected_items`` gains ``item_mask``."""
    if session.state.collected_items & item_mask == item_mask:
        return session.state
    target = session.state.collected_items | item_mask

    def _has_items(state: SuperMetroidState) -> bool:
        return state.collected_items & item_mask == item_mask

    if buttons:
        return hold_until(
            session, _has_items, *buttons, timeout=timeout, reason=reason
        )
    try:
        return wait_until(session, _has_items, timeout=timeout, reason=reason)
    except TimeoutError as exc:
        raise TimeoutError(
            f"{reason}: items still 0x{session.state.collected_items:04X}, "
            f"want mask 0x{item_mask:04X} (target 0x{target:04X})"
        ) from exc


def ensure_morph(
    session: ControllerSession,
    *,
    max_attempts: int | None = None,
    policy: MorphPolicy | None = None,
) -> SuperMetroidState:
    """Pose-confirmed morph via double-tap DOWN (held DOWN only crouches).

    Each attempt: brief UP to leave crouch, idle, tap–release–tap DOWN, then
    poll for a morph pose. Later attempts hold DOWN longer and re-UP before
    retry. Timing scales via :class:`MorphPolicy`.
    """
    pol = policy or DEFAULT_MORPH_POLICY
    attempts = max_attempts if max_attempts is not None else pol.max_attempts
    for attempt in range(attempts):
        if is_morph(session.state.pose):
            return session.state
        hold(session, pol.up_frames(attempt), "UP", reason="morph_pre")
        hold(session, pol.idle_frames(attempt), reason="morph_idle")
        hold(session, pol.tap1_frames(attempt), "DOWN", reason="morph_tap1")
        hold(session, pol.release, reason="morph_release")
        hold(session, pol.tap2_frames(attempt), "DOWN", reason="morph_tap2")
        try:
            state = wait_until(
                session,
                lambda s: is_morph(s.pose),
                timeout=pol.poll_timeout(attempt),
                reason="morph_poll",
            )
        except TimeoutError:
            continue
        if is_morph(state.pose):
            return state
    raise TimeoutError(f"ensure_morph failed, pose={session.state.pose}")


def play_run_shoot_exit(
    session: ControllerSession,
    *,
    from_room: int,
    to_room: int,
    direction: str,
    label: str,
    run_frames: int = 40,
    shoot_frames: int = 6,
    spin_frames: int = 40,
    hold_frames: int = 160,
    settle_frames: int = 200,
    super_door: bool = False,
) -> SuperMetroidState:
    """Generic horizontal door exit: run + shoot (+ optional Super) + spin through.

    ``direction`` is ``LEFT`` or ``RIGHT``.
    """
    require_room(session, from_room, label)
    if super_door:
        try:
            select_weapon(session, 2)  # supers
        except RuntimeError:
            pass
    else:
        try:
            select_weapon(session, 0)
        except RuntimeError:
            pass
    hold(session, run_frames, direction, "B", reason=f"{label}_run")
    shoot_btns = (direction, "B", "X") if not super_door else (direction, "X")
    hold(session, shoot_frames, *shoot_btns, reason=f"{label}_shoot")
    if super_door:
        hold(session, 20, reason=f"{label}_super_fuse")
        hold(session, 8, direction, "X", reason=f"{label}_super2")
        hold(session, 20, reason=f"{label}_super_fuse2")
    hold(session, spin_frames, direction, "B", "A", reason=f"{label}_spin")
    entered = False
    for _ in range(hold_frames):
        state = hold(session, 1, direction, reason=f"{label}_hold")
        if state.room_id == to_room:
            entered = True
            break
    if not entered:
        raise TimeoutError(f"{label}: did not reach 0x{to_room:04X}: {session.state}")
    return wait_ordinary_room(
        session, to_room, settle_frames=settle_frames, label=label
    )


def traverse_door(
    session: ControllerSession,
    *,
    from_room: int,
    to_room: int,
    direction: str,
    label: str,
    run_frames: int = 40,
    shoot_frames: int = 6,
    spin_frames: int = 40,
    hold_frames: int = 160,
    settle_frames: int = 200,
    super_door: bool = False,
    entry_x_range: tuple[int, int] | None = None,
    entry_y_range: tuple[int, int] | None = None,
) -> SuperMetroidState:
    """Door exit primitive; optional local position window after settle.

    Same core as :func:`play_run_shoot_exit`, with multi-truth entry window for
    continuous variance (door-spawn x/y bands).
    """
    play_run_shoot_exit(
        session,
        from_room=from_room,
        to_room=to_room,
        direction=direction,
        label=label,
        run_frames=run_frames,
        shoot_frames=shoot_frames,
        spin_frames=spin_frames,
        hold_frames=hold_frames,
        settle_frames=settle_frames,
        super_door=super_door,
    )
    if entry_x_range is None and entry_y_range is None:
        return session.state
    # Re-check window; if already good, return; else short poll without moving.
    req = StateRequirement(
        room_id=to_room,
        game_states=frozenset({8}),
        x_range=entry_x_range,
        y_range=entry_y_range,
    )
    if req.matches(session.state):
        return session.state
    return wait_requirement(
        session,
        req,
        timeout=min(90, settle_frames),
        reason=f"{label}_entry_window",
    )


def read_room_tile_type(env: object, row: int, col: int) -> int:
    """Read Bank $7F tile type nibble (0=air, 0x8=solid, 0xC=special, 0xF=bomb)."""
    wram = read_bank7e_wram(env)
    ram = env.get_ram()  # type: ignore[attr-defined]
    width = int(ram[0x07A5]) | (int(ram[0x07A6]) << 8)
    if width <= 0 or row < 0 or col < 0 or col >= width:
        return -1
    b7f = wram[0x10000:]
    off = 2 + 2 * (row * width + col)
    if off + 1 >= len(b7f):
        return -1
    return ((int(b7f[off]) | (int(b7f[off + 1]) << 8)) >> 12) & 0xF


def ensure_beam_ready(session: ControllerSession, *, label: str) -> SuperMetroidState:
    """Cancel any selected sub-weapon to beam and stand up from morph/crouch."""
    if session.state.selected_item != 0:
        fast_select_weapon(session, 0, label=f"{label}_beam")
    if is_morph(session.state.pose) or session.state.pose in CROUCH_POSES:
        stand_fully(session, label=f"{label}_stand")
    return session.state


def check_alive_and_room(
    session: ControllerSession, allowed_rooms: Sequence[int] | frozenset[int], *, label: str
) -> SuperMetroidState:
    """Guard against death or unexpected room transitions mid-controller."""
    st = session.state
    if st.health <= 0 or st.phase is GameplayPhase.DEATH_OR_GAME_OVER:
        raise RuntimeError(f"{label}: Samus died at ({st.samus_x},{st.samus_y})")
    if st.room_id not in allowed_rooms:
        allowed_hex = ",".join(f"0x{r:04X}" for r in allowed_rooms)
        raise RuntimeError(f"{label}: unexpected room 0x{st.room_id:04X} (allowed {allowed_hex}) at ({st.samus_x},{st.samus_y})")
    return st


def moonwalk_steer(
    state: SuperMetroidState, target_x: int, *, tol: int = 4, dash: bool = True
) -> tuple[str, ...]:
    """Return moonwalk-safe horizontal movement buttons toward ``target_x``."""
    dx = target_x - state.samus_x
    if abs(dx) <= tol:
        return ()
    want_right = dx > 0
    direction = "RIGHT" if want_right else "LEFT"
    if state.vertical_direction == 0 and (
        (want_right and not state.facing_right) or ((not want_right) and not state.facing_left)
    ):
        return (direction,)
    return (direction, "B") if dash else (direction,)


def space_jump_want_a(
    state: SuperMetroidState, jump_held: bool, *, fall_speed: int = 2, cut_vy: int = 2,
) -> bool:
    """Compute Space Jump A-button cadence from live movement type and vy."""
    if state.movement_type == _SPIN_JUMP:
        if state.vertical_direction == _RISING:
            return state.velocity_y >= cut_vy
        return state.vertical_direction == _FALLING and state.velocity_y >= fall_speed and not jump_held
    return state.vertical_direction == 0 and not jump_held


def fly_gates(
    session: ControllerSession,
    gates: Sequence[tuple[int, int | None]],
    *,
    label: str,
    fall_speed: int = 2,
    cut_vy: int = 2,
    timeout: int = 600,
    x_tol: int = 8,
    allowed_rooms: Sequence[int] | None = None,
    stop_when: Callable[[SuperMetroidState], bool] | None = None,
) -> SuperMetroidState:
    """Pass ``(x, y)`` gates in order using moonwalk-safe runs and Space Jumps."""
    if not (session.state.equipped_items & ITEM_SPACE_JUMP):
        raise RuntimeError(f"{label}: Space Jump is required")
    jump_held = False
    for gate_x, gate_y in gates:
        prev_x, wall_stall = -1, 0
        for _ in range(timeout):
            state = check_alive_and_room(session, allowed_rooms, label=label) if allowed_rooms is not None else session.state
            if state.health <= 0 or state.phase is GameplayPhase.DEATH_OR_GAME_OVER:
                raise RuntimeError(f"{label}: Samus died at ({state.samus_x},{state.samus_y})")
            if stop_when is not None and stop_when(state):
                return state
            dx = gate_x - state.samus_x
            climbing = gate_y is not None and state.samus_y > gate_y
            if not climbing and abs(dx) <= x_tol:
                break
            wall_stall = wall_stall + 1 if (state.vertical_direction == 0 and state.samus_x == prev_x) else 0
            prev_x = state.samus_x
            steer: tuple[str, ...] = ("RIGHT",) if dx > x_tol else ("LEFT",) if dx < -x_tol else ()
            if gate_y is None:
                if state.movement_type == 21 or wall_stall >= 8:
                    hold(session, 1, *steer, "A", reason=f"{label}_step")
                    wall_stall = 0
                else:
                    hold(session, 1, *moonwalk_steer(state, gate_x, tol=x_tol, dash=True), reason=label)
                jump_held = False
                continue
            if state.samus_y > gate_y:
                jump = space_jump_want_a(state, jump_held, fall_speed=fall_speed, cut_vy=cut_vy)
            elif state.samus_y > gate_y - 12:
                jump = (
                    state.movement_type == _SPIN_JUMP
                    and state.vertical_direction == _FALLING
                    and state.velocity_y >= fall_speed
                    and not jump_held
                ) or (state.vertical_direction == 0 and not jump_held)
            else:
                jump = False
            if state.vertical_direction == 0 and (state.movement_type == 21 or wall_stall >= 10):
                away = "LEFT" if state.facing == _FACING_RIGHT else "RIGHT"
                hold(session, 2, away, reason=f"{label}_unpin_turn")
                hold(session, 4, away, "B", reason=f"{label}_unpin_back")
                hold(session, 4, away, "B", "A", reason=f"{label}_unpin_spin")
                wall_stall, jump_held = 0, True
                continue
            if jump and state.vertical_direction == 0 and not steer:
                steer = ("RIGHT",) if state.facing == _FACING_RIGHT else ("LEFT",)
            if jump and state.vertical_direction == 0 and (steer == ("RIGHT",)) != (state.facing == _FACING_RIGHT):
                hold(session, 1, *steer, reason=f"{label}_turn")
                jump_held = False
                continue
            if jump and state.vertical_direction == 0 and state.movement_type != _RUNNING:
                hold(session, 1, *steer, "B", reason=f"{label}_runup")
                jump_held = False
                continue
            keys = (*steer, "B") if steer else ()
            hold(session, 1, *keys, *(("A",) if jump else ()), reason=label)
            jump_held = jump
        else:
            raise TimeoutError(f"{label}: missed gate ({gate_x},{gate_y}): {session.state}")
    return session.state


def beam_door_exit(
    session: ControllerSession,
    target_room: int,
    direction: str,
    *,
    label: str,
    shoot_y: tuple[int, int] | None = None,
    keep_y: int | None = None,
    hop: bool = False,
    timeout: int = 220,
    settle_frames: int = 320,
    shoot_every: int = 6,
    allowed_rooms: Sequence[int] | None = None,
) -> SuperMetroidState:
    """Moonwalk-safe beam-shot horizontal exit into settled ``target_room``."""
    want_right = direction == "RIGHT"
    away = "LEFT" if want_right else "RIGHT"
    jump_held, shot_fired = False, False
    for frame in range(timeout):
        st = session.state
        if st.health <= 0 or st.phase is GameplayPhase.DEATH_OR_GAME_OVER:
            raise RuntimeError(f"{label}: Samus died before 0x{target_room:04X}")
        if st.room_id == target_room or st.game_state != 8 or st.door_transition:
            return wait_ordinary_room(session, target_room, settle_frames=settle_frames, label=label)
        if allowed_rooms is not None and st.room_id not in allowed_rooms:
            raise RuntimeError(f"{label}: unexpected room 0x{st.room_id:04X} before 0x{target_room:04X}")
        if is_morph(st.pose) or st.pose in CROUCH_POSES:
            stand_fully(session, label=f"{label}_stand")
            jump_held = False
            continue
        if st.vertical_direction == 0 and ((want_right and not st.facing_right) or ((not want_right) and not st.facing_left)):
            hold(session, 1, direction, reason=f"{label}_turn")
            jump_held = False
            continue
        in_y = shoot_y is None or (shoot_y[0] <= st.samus_y <= shoot_y[1])
        if keep_y is not None:
            if st.vertical_direction == 0 and st.movement_type == 21 and st.samus_y > keep_y + 12:
                hold(session, 2, away, reason=f"{label}_unpin_t")
                hold(session, 4, away, "B", reason=f"{label}_unpin_b")
                hold(session, 4, away, "B", "A", reason=f"{label}_unpin_j")
                jump_held = True
                continue
            if in_y and (not shot_fired or (st.vertical_direction == 0 and frame % 16 == 0)):
                hold(session, 1, direction, "X", reason=f"{label}_cap")
                shot_fired, jump_held = True, False
                continue
            jump = space_jump_want_a(st, jump_held, fall_speed=1) if st.samus_y > keep_y else False
            if jump and st.vertical_direction == 0 and st.movement_type != _RUNNING:
                hold(session, 1, direction, "B", reason=f"{label}_runup")
                jump_held = False
                continue
            hold(session, 1, direction, "B", *(("A",) if jump else ()), reason=label)
            jump_held = jump
            continue
        shoot = in_y and (frame % shoot_every == 0)
        jump = hop and frame >= 2 and (st.vertical_direction == _RISING or (st.vertical_direction == 0 and not jump_held))
        hold(session, 1, direction, "B", *(("X",) if shoot else ()), *(("A",) if jump else ()), reason=label)
        jump_held = jump
    raise TimeoutError(f"{label}: missed door to 0x{target_room:04X} at ({session.state.samus_x},{session.state.samus_y})")


def run_corridor_to_door(
    session: ControllerSession,
    from_room: int,
    target_room: int,
    direction: str,
    *,
    label: str,
    door_x: int | None = None,
    shoot_range: int = 180,
    hop: bool = False,
    timeout: int = 360,
    settle_frames: int = 320,
    shoot_every: int = 7,
) -> SuperMetroidState:
    """Sprint moonwalk-safely across a flat corridor, open blue cap, and settle."""
    require_room(session, from_room, label)
    ensure_beam_ready(session, label=label)
    want_right, jump_held = direction == "RIGHT", False
    for frame in range(timeout):
        st = check_alive_and_room(session, (from_room, target_room), label=label)
        if st.room_id == target_room or st.game_state != 8 or st.door_transition:
            return wait_ordinary_room(session, target_room, settle_frames=settle_frames, label=label)
        if st.vertical_direction == 0 and ((want_right and not st.facing_right) or ((not want_right) and not st.facing_left)):
            hold(session, 1, direction, reason=f"{label}_turn")
            jump_held = False
            continue
        near_door = door_x is None or abs(st.samus_x - door_x) <= shoot_range
        shoot = near_door and (frame % shoot_every == 0)
        jump = hop and near_door and (st.vertical_direction == _RISING or (st.vertical_direction == 0 and not jump_held))
        hold(session, 1, direction, "B", *(("X",) if shoot else ()), *(("A",) if jump else ()), reason=label)
        jump_held = jump
    raise TimeoutError(f"{label}: timed out before 0x{target_room:04X} at ({session.state.samus_x},{session.state.samus_y})")


def wait_elevator_arrival(session: ControllerSession, room_id: int, *, label: str, timeout: int = 420) -> SuperMetroidState:
    """Wait until an arriving elevator stops moving and returns control."""
    require_room(session, room_id, label)
    stable, last_y = 0, -1
    for _ in range(timeout):
        st = session.state
        if st.health <= 0 or st.phase is GameplayPhase.DEATH_OR_GAME_OVER:
            raise RuntimeError(f"{label}: Samus died on elevator")
        if st.game_state == 8 and st.pose != POSE_ELEVATOR:
            return st
        if st.game_state == 8 and st.samus_y < 60000 and st.samus_y == last_y and st.velocity_y == 0:
            stable += 1
            if stable >= 6:
                return st
        else:
            stable, last_y = 0, st.samus_y
        hold(session, 1, reason=f"{label}_elev_wait")
    raise TimeoutError(f"{label}: elevator did not settle in 0x{room_id:04X}: {session.state}")


def board_elevator(
    session: ControllerSession,
    target_room: int,
    *,
    pad_x: int = 128,
    direction: str = "UP",
    label: str,
    timeout: int = 520,
    settle_frames: int = 360,
) -> SuperMetroidState:
    """Center moonwalk-safely on an elevator pad, pulse ``direction`` (UP/DOWN), and settle."""
    from_room = session.state.room_id
    for frame in range(timeout):
        st = check_alive_and_room(session, (from_room, target_room), label=label)
        if st.room_id == target_room or st.game_state != 8 or st.door_transition:
            return wait_ordinary_room(session, target_room, settle_frames=settle_frames, label=label)
        if st.pose == POSE_ELEVATOR:
            hold(session, 1, reason=f"{label}_ride")
            continue
        if is_morph(st.pose) or st.pose in CROUCH_POSES:
            stand_fully(session, label=f"{label}_stand")
            continue
        dx = pad_x - st.samus_x
        if abs(dx) > 2:
            hold(session, 1, *moonwalk_steer(st, pad_x, tol=2, dash=abs(dx) > 16), reason=f"{label}_center")
        elif st.vertical_direction == 0:
            hold(session, 1, *((direction,) if frame % 4 < 2 else ()), reason=f"{label}_trigger")
        else:
            hold(session, 1, reason=f"{label}_land")
    raise TimeoutError(f"{label}: elevator failed to reach 0x{target_room:04X}: {session.state}")


def place_power_bomb(session: ControllerSession, *, label: str, cancel_beam: bool = True) -> SuperMetroidState:
    """Morph, select PB, lay 1 verified Power Bomb, and optionally cancel to beam."""
    morph_pose_confirmed(session, label=f"{label}_morph")
    if session.state.power_bombs < 1:
        raise RuntimeError(f"{label}: PB=0 before placement")
    fast_select_weapon(session, 3, label=f"{label}_sel_pb")
    pb_before = session.state.power_bombs
    for _ in range(4):
        hold(session, 2, "X", reason=f"{label}_lay_pb")
        hold(session, 2, reason=f"{label}_lay_pb_s")
        if session.state.power_bombs < pb_before:
            break
    else:
        raise RuntimeError(f"{label}: PB did not decrement ({pb_before}) at ({session.state.samus_x},{session.state.samus_y})")
    if cancel_beam:
        fast_select_weapon(session, 0, label=f"{label}_pb_cancel")
    return session.state


# Pause Equipment screen beam column (category $0755 == 1): fixed row index -> beam bit.
BEAM_MENU_ROWS: tuple[tuple[int, int], ...] = (
    (0, 0x1000),  # Charge
    (1, 0x0002),  # Ice
    (2, 0x0001),  # Wave
    (3, 0x0004),  # Spazer
    (4, 0x0008),  # Plasma
)


def set_pause_beams(
    env: Any,
    step_fn: Callable[..., Any],
    desired: int,
    *,
    exact: bool = False,
    extra_wait: int = 0,
) -> None:
    """Open Pause -> Equipment screen, set beam bits per ``desired``, and unpause to gs=8.

    When ``exact=False`` (default), only enables missing bits from ``desired``.
    When ``exact=True``, toggles every collected beam to match ``desired`` exactly.
    Optional ``extra_wait`` idles on the pause screen before unpausing (for RNG/fade alignment).
    """
    collected = read_wram_u16(env, 0x09A8)
    step_fn("START")
    for _ in range(90):
        if read_wram_u16(env, 0x0998) == 15:
            break
        step_fn("R")
    for _ in range(80):
        if read_wram_u16(env, 0x0727) == 1:
            break
        step_fn("R")
    for _ in range(40):
        col = read_wram_u16(env, 0x0755) & 0xFF
        if col == 1:
            break
        step_fn("RIGHT" if col < 1 else "LEFT")
        step_fn()
    prev_btn: str | None = None
    for row_idx, bit in BEAM_MENU_ROWS:
        want_on = bool(desired & bit)
        is_on = bool(read_wram_u16(env, 0x09A6) & bit)
        skip = (not want_on or is_on) if not exact else (not (collected & bit) or is_on == want_on)
        if skip:
            continue
        for _ in range(40):
            row = read_wram_u16(env, 0x0756) & 0xFF
            if row == row_idx:
                break
            btn = "DOWN" if row < row_idx else "UP"
            if prev_btn == btn:
                step_fn()
            step_fn(btn)
            prev_btn = btn
        for _ in range(20):
            if bool(read_wram_u16(env, 0x09A6) & bit) == want_on:
                break
            if prev_btn == "A":
                step_fn()
            step_fn("A")
            prev_btn = "A"
    for _ in range(max(0, extra_wait)):
        step_fn()
    for _ in range(30):
        if read_wram_u16(env, 0x0998) != 15:
            break
        step_fn("START")
    for _ in range(120):
        if read_wram_u16(env, 0x0998) == 8:
            break
        step_fn()


def equip_beams_via_pause(
    session: ControllerSession,
    desired: int,
    *,
    exact: bool = False,
    extra_wait: int = 0,
    label: str = "pause_beams",
) -> int:
    """Cleanly configure equipped beams via Pause Equipment screen; returns elapsed frames (0 if no-op)."""
    env = session.env
    collected = read_wram_u16(env, 0x09A8)
    equipped = read_wram_u16(env, 0x09A6)
    target = collected & desired
    if exact:
        if equipped == target:
            return 0
    elif (equipped & target) == target:
        return 0
    f0 = session.frame
    set_pause_beams(
        env,
        lambda *b: hold(session, 1, *b, reason=label),
        target,
        exact=exact,
        extra_wait=extra_wait,
    )
    return session.frame - f0


__all__ = [
    "BEAM_MENU_ROWS",
    "CROUCH_POSES",
    "DEFAULT_MORPH_POLICY",
    "ITEM_SCREW_ATTACK",
    "ITEM_SPACE_JUMP",
    "ITEM_SPEED_BOOSTER",
    "MORPH_POSES",
    "MorphPolicy",
    "POSE_ELEVATOR",
    "POSE_WALL_LATCH",
    "WallJumpTiming",
    "_hold",
    "_require_room",
    "_select_weapon",
    "_unmorph",
    "_wait_ordinary_room",
    "beam_door_exit",
    "board_elevator",
    "check_alive_and_room",
    "collect_item_mask",
    "consecutive_walljumps",
    "ensure_beam_ready",
    "ensure_morph",
    "equip_beams_via_pause",
    "fast_select_weapon",
    "fly_gates",
    "hold",
    "hold_until",
    "is_morph",
    "is_wall_latch",
    "moonwalk_steer",
    "morph_pose_confirmed",
    "place_power_bomb",
    "play_run_shoot_exit",
    "read_room_tile_type",
    "require_room",
    "require_state",
    "run_corridor_to_door",
    "set_pause_beams",
    "settle_hold",
    "select_weapon",
    "short_hop",
    "signed_vertical_velocity",
    "space_jump_want_a",
    "stand_fully",
    "traverse_door",
    "unmorph",
    "vertical_hop",
    "wait_elevator_arrival",
    "wait_ordinary_room",
    "wait_requirement",
    "wait_until",
    "walljump_once",
]
