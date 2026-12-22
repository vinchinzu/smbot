"""Wrecked Ship Entrance → Main Shaft (rr-ahjo).

Unpowered 4-screen hallway. Walk/run right. Coverns only. Blue door into
Main Shaft. Do not invent a fight. Energy assist is on — tank Coverns if
they touch. Shoot the blue door (beam, not Super).
"""

from __future__ import annotations

from super_metroid.ram import SuperMetroidState
from super_metroid.routes.controller_common import (
    hold_until,
    play_run_shoot_exit,
    require_room,
    select_weapon,
    wait_ordinary_room,
)
from super_metroid.routes.rooms.room_ids import ROOM_WS_ENTRANCE, ROOM_WS_MAIN
from super_metroid.routes.runtime import ControllerSession

# Beam, not Super — pin after the green Super still has selected_item=2.
WEAPON_BEAM = 0
# Dump from post_ws_poweron: first x>=960 at ~(968,139) p9 speed=4; closed
# blue-door crash wall is x=987 p137. Start beam pressure before that wall.
WS_ENTRANCE_DOOR_X_MIN = 900
WS_ENTRANCE_DOOR_X_MAX = 1024
_WS_ENTRANCE_RUN_TIMEOUT = 400
_WS_ENTRANCE_SETTLE = 200


def at_ws_entrance_door_seat(state: SuperMetroidState) -> bool:
    """True on the right-door approach band of unpowered Entrance ``0xCA08``."""
    x = int(state.samus_x)
    return (
        int(state.room_id) == ROOM_WS_ENTRANCE
        and WS_ENTRANCE_DOOR_X_MIN <= x <= WS_ENTRANCE_DOOR_X_MAX
    )


def ws_entrance_to_main_action(state: SuperMetroidState) -> tuple[str, ...]:
    """One-frame buttons. Cycle to beam before any X; never Super the blue door."""
    room = int(state.room_id)
    if room == ROOM_WS_MAIN:
        return ()
    if int(state.selected_item) != WEAPON_BEAM:
        return ("SELECT",)
    if room != ROOM_WS_ENTRANCE:
        return ()
    if int(state.samus_x) < WS_ENTRANCE_DOOR_X_MIN:
        return ("RIGHT", "B")
    return ("RIGHT", "B", "X")


def ws_entrance_main_settled(state: SuperMetroidState) -> bool:
    """Ordinary Main Shaft handoff: room ``0xCAF6`` gs=8 door_transition=0."""
    return (
        int(state.room_id) == ROOM_WS_MAIN
        and int(state.game_state) == 8
        and int(state.door_transition) == 0
    )


def play_ws_entrance_to_main(session: ControllerSession) -> SuperMetroidState:
    """Unpowered 4-screen hallway: arm-pumped dash + early door beam shot into Main Shaft.

    Cancels any selected special weapon on the first running frame without
    losing momentum, alternates L arm-pumps while holding RIGHT+B, fires a
    long-carry horizontal beam around x>=660 (plus safety taps near the door)
    so Samus runs straight through the already-open blue door into ``0xCAF6``.
    """
    from super_metroid.routes.controller_common import hold

    label = "ws_entrance_to_main"
    require_room(session, ROOM_WS_ENTRANCE, label)

    fired_early = False
    pump = 0
    for frame in range(_WS_ENTRANCE_RUN_TIMEOUT):
        st = session.state
        if int(st.room_id) == ROOM_WS_MAIN or int(st.game_state) != 8 or int(st.door_transition) != 0:
            break
        x = int(st.samus_x)
        btns = ["RIGHT", "B"]
        if int(st.selected_item) != WEAPON_BEAM:
            btns.append("Y")
            if pump % 2 == 0:
                btns.append("L")
            pump += 1
        elif not fired_early and x >= 655 and pump % 2 == 0:
            btns.append("X")
            fired_early = True
            pump += 1
        elif x >= 880 and frame % 8 == 0:
            btns.append("X")
            pump += 1
        else:
            if pump % 2 == 0:
                btns.append("L")
            pump += 1
        hold(session, 1, *btns, reason=f"{label}_pump")
    else:
        raise TimeoutError(f"{label}: did not reach Main Shaft door: {session.state}")

    return wait_ordinary_room(
        session, ROOM_WS_MAIN, settle_frames=_WS_ENTRANCE_SETTLE, label=label
    )


__all__ = [
    "ROOM_WS_ENTRANCE",
    "ROOM_WS_MAIN",
    "WEAPON_BEAM",
    "WS_ENTRANCE_DOOR_X_MIN",
    "WS_ENTRANCE_DOOR_X_MAX",
    "at_ws_entrance_door_seat",
    "play_ws_entrance_to_main",
    "ws_entrance_main_settled",
    "ws_entrance_to_main_action",
]
