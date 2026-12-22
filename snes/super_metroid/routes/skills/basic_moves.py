"""Basic / Medium Map Rando movement builders (room-agnostic).

Thin, reusable primitives for room optimization. Tech names match
Map Rando / sm-json-data (see :mod:`super_metroid.rooms.tech_catalog`):

* ``canCrouchJump`` — crouch then jump for a higher short hop
* ``canDownGrab`` — hold DOWN near a ledge to grab
* ``ledge_grab`` — spin, then shoulder L/R (no A) to snap onto a lip
* ``canSpeedyJump`` — dash + jump for longer horizontal jump
* ``canStopOnADime`` — angle-hold to kill horizontal momentum
* ``canDash`` — hold dash + direction (delegates to runway when possible)
* ``canMidAirMorph`` / ``canTrivialMidAirMorph`` — morph mid-air

These are **builders**, not full room clears: callers supply budgets and
success predicates. Prefer composing them inside hop controllers or hill-climb
mutation operators rather than hardcoding room IDs here.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Literal

from super_metroid.ram import SuperMetroidState, read_wram_u16
from super_metroid.routes.controller_common import ensure_morph, hold
from super_metroid.takeoff import spin_jump

if TYPE_CHECKING:
    from super_metroid.routes.runtime import ControllerSession

Direction = Literal["LEFT", "RIGHT"]
Aim = Literal["UP", "DOWN"]
GuardFn = Callable[[SuperMetroidState], None]

# Wiki Hitbox_Manipulation: unspin with angle once above a platform.
WIKI_LEDGE_GRAB = "https://wiki.supermetroid.run/Hitbox_Manipulation"


def stop_on_a_dime(
    session: ControllerSession,
    *,
    frames: int = 4,
    aim: Literal["UP", "DOWN"] = "UP",
    reason: str = "stop_on_a_dime",
) -> SuperMetroidState:
    """Kill horizontal momentum with angle hold and no direction (Implicit).

    Map Rando: ``canStopOnADime`` — angle up/down with no D-pad LEFT/RIGHT
    stops Samus. Harness maps shoulder **R** = aim-up, **L** = aim-down
    (same as product angle shots). Useful for elevator pads and precise
    door seating.
    """
    angle = "R" if aim == "UP" else "L"
    hold(session, frames, angle, reason=reason)
    return session.state


def crouch_jump(
    session: ControllerSession,
    *,
    crouch_frames: int = 3,
    jump_frames: int = 8,
    direction: Direction | None = None,
    reason: str = "crouch_jump",
) -> SuperMetroidState:
    """Crouch then jump (Medium ``canCrouchJump``).

    Brief DOWN, then A (+ optional horizontal). Higher short hop than standing
    jump in many geometries; common ledge-into-door builder.
    """
    hold(session, crouch_frames, "DOWN", reason=f"{reason}_crouch")
    buttons = ["A"]
    if direction:
        buttons.append(direction)
    hold(session, jump_frames, *buttons, reason=f"{reason}_jump")
    return session.state


def down_grab(
    session: ControllerSession,
    *,
    frames: int = 20,
    direction: Direction | None = None,
    reason: str = "down_grab",
) -> SuperMetroidState:
    """Hold DOWN near a ledge to grab (Medium ``canDownGrab``).

    Optional horizontal to stay against the wall/lip while grabbing.
    D-pad DOWN, not shoulder L — that is :func:`ledge_grab`.
    """
    buttons = ["DOWN"]
    if direction:
        buttons.append(direction)
    hold(session, frames, *buttons, reason=reason)
    return session.state


def ledge_grab_buttons(
    direction: Direction | None = None,
    *,
    aim: Aim = "DOWN",
) -> tuple[str, ...]:
    """Angle tap that unsins onto a ledge. No A.

    Wiki: press angle up/down once above a platform to break spin and land
    earlier. Prefer aim-down (harness **L**); aim-up (**R**) can fire a
    stored shinespark. Not D-pad DOWN (that is ``canDownGrab`` / morph).
    Jump must be released or the spin will not break.
    """
    angle = "R" if aim == "UP" else "L"
    if direction is None:
        return (angle,)
    return (direction, angle)


def ledge_grab_action(
    direction: Direction,
    *,
    over_ledge: bool,
    aim: Aim = "DOWN",
) -> tuple[str, ...]:
    """Spin toward the lip; unspin with angle once over it.

    Takeoff is dir+B+A. Grab is dir+angle with A released.
    ``over_ledge`` is the caller's xy window (cleared the lip, still air).
    """
    if over_ledge:
        return ledge_grab_buttons(direction, aim=aim)
    return spin_jump(direction)


def ledge_grab(
    session: ControllerSession,
    *,
    frames: int = 4,
    direction: Direction | None = None,
    aim: Aim = "DOWN",
    reason: str = "ledge_grab",
) -> SuperMetroidState:
    """Hold angle (no A) to snap onto a ledge. Caller times the window.

    Reproducible Skill for parlor / Climb platform hops. See
    :data:`WIKI_LEDGE_GRAB`.
    """
    hold(session, frames, *ledge_grab_buttons(direction, aim=aim), reason=reason)
    return session.state


def speedy_jump(
    session: ControllerSession,
    *,
    direction: Direction,
    dash_frames: int = 12,
    jump_frames: int = 10,
    keep_dash: bool = True,
    reason: str = "speedy_jump",
) -> SuperMetroidState:
    """Dash then jump (Medium ``canSpeedyJump``).

    Builds horizontal speed with B+direction, then A. When ``keep_dash`` is
    true, dash stays held through the jump for carry.
    """
    hold(session, dash_frames, direction, "B", reason=f"{reason}_dash")
    jump_btns = [direction, "A"]
    if keep_dash:
        jump_btns.append("B")
    hold(session, jump_frames, *jump_btns, reason=f"{reason}_jump")
    return session.state


def mid_air_morph(
    session: ControllerSession,
    *,
    reason: str = "mid_air_morph",
) -> SuperMetroidState:
    """Morph in air (Basic ``canMidAirMorph`` / Implicit trivial)."""
    ensure_morph(session)
    # ensure_morph may not accept reason; touch state for API parity
    _ = reason
    return session.state


def dash(
    session: ControllerSession,
    *,
    direction: Direction,
    frames: int,
    reason: str = "dash",
) -> SuperMetroidState:
    """Hold dash + direction (Implicit ``canDash``)."""
    hold(session, frames, direction, "B", reason=reason)
    return session.state


def shoot_up_action() -> tuple[str, ...]:
    """Vertical beam: D-pad UP + fire. Not shoulder R (diagonal)."""
    return ("UP", "X")


def shoot_up(
    session: ControllerSession,
    *,
    frames: int = 2,
    reason: str = "shoot_up",
) -> SuperMetroidState:
    """Fire a vertical shot to break overhead shot / Wave blocks.

    Hops were inlining ``UP+X``. Shoulder ``R`` is aim-up diagonal; ``L``
    is aim-down. Neither is a vertical shot.
    """
    hold(session, frames, *shoot_up_action(), reason=reason)
    return session.state


_GAME_FRAME_COUNTER = 0x05B6
_STATE_HANDLER = 0x0A42
_HANDLER_NORMAL = 0xE695


def dismiss_item_box(
    session: ControllerSession,
    *,
    buttons: tuple[str, ...] = ("A",),
    suit_buttons: tuple[str, ...] = (),
    label: str = "item_box",
    timeout: int = 720,
) -> int:
    """Close any item message box on the exact first accepted frame.

    Works for every pickup (Energy Tanks, Missiles, Supers, Power Bombs, Boots,
    Beams, and Suits). During the message box inner loop ($85:8490, 360f),
    ``$05B6`` (gameplay frame counter) is frozen; after the loop, ``$85:84AA``
    checks raw JOY1 (``$4218/$4219``), so holding ``buttons`` (often the next
    movement direction such as ``("RIGHT", "B")``) dismisses the box on the
    exact first accepted frame (~399f) and begins moving immediately. If a suit
    animation follows (``$0A42 != 0xE695``), waits until normal control returns,
    optionally holding ``suit_buttons`` so Samus exits already facing the door.
    """
    env = getattr(session, "env", None)
    if env is None:
        raise RuntimeError(f"{label}: dismiss_item_box needs a session with an emulator (.env)")
    start_frame = session.frame
    f0 = read_wram_u16(env, _GAME_FRAME_COUNTER)
    for _ in range(timeout):
        hold(session, 1, *buttons, reason=f"{label}_box")
        if read_wram_u16(env, _GAME_FRAME_COUNTER) != f0:
            break
    else:
        raise TimeoutError(f"{label}: item message box did not close within {timeout}f")
    box_frames = session.frame - start_frame
    suit_start = session.frame
    if read_wram_u16(env, _STATE_HANDLER) != _HANDLER_NORMAL:
        for _ in range(360):
            hold(session, 1, *suit_buttons, reason=f"{label}_suit")
            if read_wram_u16(env, _STATE_HANDLER) == _HANDLER_NORMAL:
                break
        else:
            raise TimeoutError(f"{label}: suit sequence did not finish: {session.state}")
        print(
            f"[{label}] forced item box {box_frames}f + suit {session.frame - suit_start}f",
            flush=True,
        )
    else:
        print(f"[{label}] forced item box {box_frames}f", flush=True)
    return session.frame - start_frame


__all__ = [
    "WIKI_LEDGE_GRAB",
    "crouch_jump",
    "dash",
    "dismiss_item_box",
    "down_grab",
    "ledge_grab",
    "ledge_grab_action",
    "ledge_grab_buttons",
    "mid_air_morph",
    "shoot_up",
    "shoot_up_action",
    "speedy_jump",
    "stop_on_a_dime",
]
