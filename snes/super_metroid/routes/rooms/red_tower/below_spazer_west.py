"""Below Spazer floor/water → West Tunnel.

:func:`play_below_spazer_floor_to_west` is the RIGHT runner shared by red-stack
spine hops and the Spazer detour exit, so neither package imports the other for
this hop. :func:`play_below_spazer_pits_to_west` crosses from the natural left
sill over the flooded pits when Spazer is skipped.
:func:`play_prkd_skree_to_below_spazer` is the Skree Boost Room before it, by
beam search, for PRKD's top-of-Red-Tower entry (KPDR's fixed controller misses
the middle platform from there).
"""

from __future__ import annotations

from dataclasses import dataclass

from super_metroid.ram import SuperMetroidState
from super_metroid.routes.controller_common import (
    hold,
    require_room,
    select_weapon,
    unmorph,
    wait_ordinary_room,
)
from super_metroid.routes.rooms.rooms import ROOM_BAT, ROOM_BELOW_SPAZER, ROOM_WEST_TUNNEL
from super_metroid.routes.runtime import ControllerSession
from super_metroid.routes.skills.beam import BeamSpec, play_beam
from super_metroid.routes.skills.door_exit import (
    HorizontalDoorExitConfig,
    dash_exit_horizontal,
)


def play_below_spazer_floor_to_west(
    session: ControllerSession,
) -> SuperMetroidState:
    """Floor/water band Below Spazer → West Tunnel (RIGHT runner only).

    Used after Spazer is held and Samus is on mid/floor (not from natural
    floor entry without Spazer — that path is the mainline detour).
    """
    require_room(session, ROOM_BELOW_SPAZER, "below_spazer_floor_to_west")
    # Let the door-exit running pose settle before `unmorph`; pose 9/10 is
    # intentionally handled by that shared helper and would otherwise turn
    # this ordinary entry glide into an unwanted jump.
    hold(session, 6, reason="below_spazer_entry_glide")
    unmorph(session)
    select_weapon(session, 0)
    for frame in range(2000):
        buttons = ("RIGHT", "B", "X") if frame % 35 < 10 else ("RIGHT", "B", "A")
        state = hold(session, 1, *buttons, reason="below_spazer_right")
        if state.room_id == ROOM_WEST_TUNNEL:
            break
    else:
        raise TimeoutError(
            f"below_spazer_floor_to_west: West Tunnel not reached: {state}"
        )
    return wait_ordinary_room(
        session,
        ROOM_WEST_TUNNEL,
        settle_frames=260,
        label="below_spazer_floor_to_west",
    )


@dataclass(frozen=True)
class PitHop:
    """One jump across the flooded floor, steered on live ``samus_x``."""

    target_x: int
    hold_a: int
    land_x: tuple[int, int]
    land_y: int
    rise_y: int | None = None
    walk: int = 0
    run_to_x: int | None = None


# Left sill -> two pillars -> middle platform -> far pillar -> far ledge
# (y is Samus center). Each hop was restore-searched so one knob set lands from
# all 16 entry delays between 0 and 120 frames.
SKIP_SPAZER_HOPS = (
    PitHop(96, 11, (90, 120), 427),
    PitHop(176, 40, (168, 200), 427, walk=4),
    PitHop(240, 40, (224, 330), 395, walk=12),
    PitHop(376, 28, (362, 394), 427, run_to_x=270),
    PitHop(448, 40, (420, 500), 395),
)


def _pit_hop(session: ControllerSession, hop: PitHop, *, label: str) -> None:
    if hop.walk:
        hold(session, hop.walk, "RIGHT", reason=f"{label}_walk")
    if hop.run_to_x is not None:
        for _ in range(180):
            if session.state.samus_x >= hop.run_to_x:
                break
            hold(session, 1, "RIGHT", "B", reason=f"{label}_run")
    hold(session, 1, reason=f"{label}_release")
    for frame in range(240):
        state = session.state
        if state.room_id != ROOM_BELOW_SPAZER or state.health <= 0:
            break
        if frame > 3 and state.vertical_direction == 0:
            break
        steer: tuple[str, ...] = ()
        rising_below_lip = (
            hop.rise_y is not None
            and state.samus_y > hop.rise_y
            and state.vertical_direction == 1
        )
        if not rising_below_lip:
            if state.samus_x < hop.target_x - 4:
                steer = ("RIGHT", "B")
            elif state.samus_x > hop.target_x + 4:
                steer = ("LEFT",)
        jump = ("A",) if frame < hop.hold_a else ()
        hold(session, 1, *steer, *jump, reason=f"{label}_air")
    state = session.state
    if not (
        state.room_id == ROOM_BELOW_SPAZER
        and state.vertical_direction == 0
        and hop.land_x[0] <= state.samus_x <= hop.land_x[1]
        and abs(state.samus_y - hop.land_y) <= 2
    ):
        raise TimeoutError(f"{label}: missed landing {hop}: {state}")


def play_below_spazer_pits_to_west(session: ControllerSession) -> SuperMetroidState:
    """Cross the flooded floor from the left sill without collecting Spazer."""
    label = "below_spazer_pits_to_west"
    require_room(session, ROOM_BELOW_SPAZER, label)
    select_weapon(session, 0)
    for _ in range(90):
        if session.state.vertical_direction == 0:
            break
        hold(session, 1, reason=f"{label}_land")
    for index, hop in enumerate(SKIP_SPAZER_HOPS, start=1):
        _pit_hop(session, hop, label=f"{label}_hop{index}")
    return dash_exit_horizontal(
        session,
        ROOM_WEST_TUNNEL,
        HorizontalDoorExitConfig(
            direction="RIGHT",
            shoot_x_range=(420, 500),
            shoot_y_range=(340, 410),
            shoot_every=8,
            timeout=420,
            allowed_rooms=(ROOM_BELOW_SPAZER, ROOM_WEST_TUNNEL),
        ),
        label=label,
    )


_BELOW_SPAZER_EAST_GUIDE = (
    (39, 395),
    (150, 395),
    (270, 395),
    (376, 415),
    (465, 395),
)
_BELOW_SPAZER_EAST_CHORDS = (
    "R+B", "R+B+A", "R+A", "R", "L+B", "A", "R+X", "R+B+X", "-",
)


def play_below_spazer_east_search(session: ControllerSession) -> SuperMetroidState:
    """Cross Below Spazer east to West Maridia Tube Tunnel via beam search (r162)."""
    label = "below_spazer_east_search"
    require_room(session, ROOM_BELOW_SPAZER, label)
    unmorph(session)
    if int(session.state.selected_item) != 0:
        select_weapon(session, 0)
    play_beam(
        session,
        BeamSpec(
            room=ROOM_BELOW_SPAZER,
            guide=_BELOW_SPAZER_EAST_GUIDE,
            chords=_BELOW_SPAZER_EAST_CHORDS,
            goal="region",
            goal_x=(435, 480),
            goal_y=(370, 410),
            goal_grounded=True,
            chunk=4,
            width=100,
            per_cell=16,
            tube=64.0,
            max_frames=350,
        ),
        label=label,
    )
    for frame in range(180):
        if int(session.state.room_id) == ROOM_WEST_TUNNEL:
            break
        phase = frame % 16
        if phase < 4:
            hold(session, 1, "RIGHT", "X", reason=f"{label}_door_shot")
        elif phase < 12:
            hold(session, 1, "RIGHT", "B", reason=f"{label}_door_push")
        else:
            hold(session, 1, "RIGHT", "B", "A", reason=f"{label}_door_spin")
    else:
        raise TimeoutError(f"{label}: West Tunnel door missed: {session.state}")
    return wait_ordinary_room(session, ROOM_WEST_TUNNEL, settle_frames=280, label=label)


# The exit door hides behind a one-block-wide shot wall (column 30, rows 6-9).
_SKREE_WALL = 0x10002 + 2 * (6 * 32 + 30)
SKREE_TO_BELOW_SPAZER = BeamSpec(
    room=ROOM_BAT,
    guide=((39, 139), (96, 155), (165, 118), (255, 139), (350, 155), (445, 145), (490, 130)),
    chords=(
        "R", "R+B", "R+B/R+B+l", "R+A", "R+B+A", "R+B+A/R+B",
        "R+X", "R+B+X", "R+A+X", "R+B+A+X", "-", "A", "L", "L+A",
    ),
    goal="door", goal_x=(480, 520), goal_y=(80, 170), chunk=3, width=260, per_cell=34,
    tube=88.0, speed_weight=16.0, max_frames=320, extra_frames=4, no_damage=True, smooth=True,
    watch=((_SKREE_WALL, 0x1000),), reward=((_SKREE_WALL, 0x1000, 0, 220.0),),
)


def play_prkd_skree_to_below_spazer(session: ControllerSession) -> SuperMetroidState:
    """Skree Boost Room east to Below Spazer: shoot the door's shot wall, take the door."""
    from dataclasses import replace
    from super_metroid.routes.controller_common import ensure_beam_ready, is_morph
    from super_metroid.routes.skills.beam import play_door_leg

    label = "prkd_skree_to_below_spazer"
    require_room(session, ROOM_BAT, label)
    if is_morph(session.state.pose):
        unmorph(session)
    ensure_beam_ready(session, label=label)
    st = session.state
    spec = replace(SKREE_TO_BELOW_SPAZER, guide=((st.samus_x, st.samus_y), *SKREE_TO_BELOW_SPAZER.guide[1:]))
    return play_door_leg(session, (spec,), ROOM_BELOW_SPAZER, label=label, keep=2, settle_frames=280)


__all__ = [
    "SKIP_SPAZER_HOPS",
    "SKREE_TO_BELOW_SPAZER",
    "PitHop",
    "play_below_spazer_east_search",
    "play_below_spazer_floor_to_west",
    "play_below_spazer_pits_to_west",
    "play_prkd_skree_to_below_spazer",
]
