"""Below Spazer solid top → Super green door → Spazer Room."""

from __future__ import annotations

from super_metroid.ram import SuperMetroidState
from super_metroid.routes.controller_common import (
    hold,
    require_room,
    select_weapon,
    unmorph,
    wait_ordinary_room,
)
from super_metroid.routes.kpdr.rooms import ROOM_BELOW_SPAZER, ROOM_SPAZER
from super_metroid.routes.kpdr.spazer.climb import play_below_spazer_climb
from super_metroid.routes.kpdr.spazer.geometry import (
    DOOR_X_MIN,
    SOLID_TOP_X_MIN,
    SOLID_TOP_Y,
    TOP_Y_MAX,
    in_below_spazer,
    is_lag_pose,
    on_solid_top,
    on_super_door_approach,
    solid_ish_top,
)
from super_metroid.routes.kpdr.spazer.helpers import play_script
from super_metroid.routes.kpdr.spazer.scripts import TOP_DOOR_APPROACH_RLE
from super_metroid.routes.rle import break_rle_lag
from super_metroid.routes.runtime import ControllerSession


def approach_super_door_from_top(session: ControllerSession) -> SuperMetroidState:
    """From solid top / node4, morph-tunnel crawl to Super-door approach band.

    Mainline door approach: guide-shaped morph tunnel + RIGHT hops to green
    Super lip. Open-loop must not break lag mid-script (pose 137 @ x≈411 is
    part of hop timing).
    """
    if on_super_door_approach(session.state):
        return session.state
    # Clear pre-RLE lag only; mid-script lag is intentional.
    if is_lag_pose(session.state):
        break_rle_lag(session)

    if int(session.state.samus_x) < DOOR_X_MIN:
        play_script(
            session,
            TOP_DOOR_APPROACH_RLE,
            reason="spazer_top_door_tunnel",
            room_id=ROOM_BELOW_SPAZER,
            stop_when=on_super_door_approach,
            on_lag="ignore",
        )

    if not on_super_door_approach(session.state):
        unmorph(session)
        for _ in range(80):
            if not in_below_spazer(session.state):
                return session.state
            if on_super_door_approach(session.state):
                return session.state
            hold(session, 1, "RIGHT", "B", reason="spazer_door_approach")
    return session.state


def play_below_spazer_to_spazer(
    session: ControllerSession,
) -> SuperMetroidState:
    """Below Spazer → Spazer Room via Super green door (climbs if needed).

    Floor entry: climb to solid top, morph-tunnel right to the green Super door
    (bombs=X on shelf — mainline approach), Super, enter Spazer. Pre-door pure
    pin (~460,139) skips climb/tunnel.

    Expected exit: Spazer Room ordinary, just inside left door.
    """
    require_room(session, ROOM_BELOW_SPAZER, "below_spazer_to_spazer")
    unmorph(session)
    break_rle_lag(session)

    if not (on_solid_top(session.state) or on_super_door_approach(session.state)):
        play_below_spazer_climb(session)
        break_rle_lag(session)
        if not solid_ish_top(session.state):
            raise TimeoutError(
                "below_spazer_to_spazer: climb failed solid top "
                f"(need x≥{SOLID_TOP_X_MIN}, y∈{SOLID_TOP_Y} or y≤{TOP_Y_MAX} "
                f"grounded): {session.state}"
            )

    approach_super_door_from_top(session)
    if not on_super_door_approach(session.state):
        raise TimeoutError(
            f"below_spazer_to_spazer: missed green-door lip: {session.state}"
        )

    hold(session, 10, reason="spazer_door_settle")
    select_weapon(session, 2)
    hold(session, 6, reason="spazer_super_ready")
    hold(session, 3, "RIGHT", reason="spazer_face_door")
    hold(session, 3, reason="spazer_face_door_release")
    hold(session, 8, "X", reason="spazer_green_door_super")
    hold(session, 50, reason="spazer_green_door_fuse")
    for _ in range(250):
        state = hold(session, 1, "RIGHT", "B", reason="spazer_enter")
        if state.room_id == ROOM_SPAZER:
            break
    else:
        raise TimeoutError(
            f"below_spazer_to_spazer: green door did not open: {session.state}"
        )
    # The green door's transition outlasts 120f from the door edge (about 145f).
    return wait_ordinary_room(
        session, ROOM_SPAZER, settle_frames=280, label="below_spazer_to_spazer"
    )


def play_prkd_below_spazer_to_spazer(
    session: ControllerSession,
) -> SuperMetroidState:
    """Fast reactive Below Spazer → Spazer Room (replaces RLE script).

    1. Shoot ``r19 c2`` and wall-jump up the west chimney to the ``r06`` morph shelf.
    2. Morph-bomb ``r06 c6`` and ``r06 c9`` and roll east out of the tunnel.
    3. Hop onto the ``c26`` door sill and open the green door with 1 Super.
    """
    from super_metroid.routes.controller_common import is_morph, wait_ordinary_room
    from super_metroid.routes.kpdr.brinstar.early_brinstar import (
        fast_select_weapon,
        open_right_green_door,
    )
    from super_metroid.routes.skills.beam import BeamSpec, play_beam, with_pumps
    from super_metroid.routes.skills.morph_bomb import bomb_block_and_roll

    label = "prkd_below_spazer_to_spazer"
    require_room(session, ROOM_BELOW_SPAZER, label)
    if is_morph(session.state.pose):
        unmorph(session)
    if int(session.state.selected_item) != 0:
        hold(session, 1, "RIGHT", "B", "Y", reason=f"{label}_cancel_beam")
        if int(session.state.selected_item) != 0:
            select_weapon(session, 0)

    def _tile(row: int, col: int) -> int:
        return 0x10002 + 2 * (row * 32 + col)

    shot_block = _tile(19, 2)
    play_beam(
        session,
        BeamSpec(
            room=ROOM_BELOW_SPAZER,
            guide=(
                (39, 380), (48, 335), (48, 280), (48, 220), (48, 160), (48, 100), (76, 91),
            ),
            chords=(
                "-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A",
                "U", "U+X", "U+L+X", "U+R+X", "X", "R+X", "L+X", "D", "D+R", "D+A",
            ),
            goal="region",
            goal_x=(62, 92),
            goal_y=(84, 108),
            goal_grounded=True,
            watch=((shot_block, 0x1000),),
            reward=((shot_block, 0x1000, 0, 160.0),),
            chunk=2,
            width=300,
            per_cell=26,
            tube=80.0,
            speed_weight=2.0,
            max_drop=80,
            miss_cost=15.0,
            footing_quota=0.25,
            max_frames=320,
            energy_weight=15.0,
        ),
        label=f"{label}_climb",
    )
    bomb_block_and_roll(
        session, direction="RIGHT", tile_addr=_tile(6, 6), exit_x=136, label=f"{label}_b1",
    )
    bomb_block_and_roll(
        session, direction="RIGHT", tile_addr=_tile(6, 9), exit_x=232, label=f"{label}_b2",
    )
    play_beam(
        session,
        BeamSpec(
            room=ROOM_BELOW_SPAZER,
            guide=((232, 130), (320, 155), (405, 155), (452, 139)),
            chords=with_pumps(("-", "R", "R+B", "R+B+A", "R+A", "A", "U", "U+R", "L")),
            goal="region",
            goal_x=(432, 464),
            goal_y=(130, 146),
            goal_grounded=True,
            chunk=2,
            width=200,
            per_cell=20,
            tube=72.0,
            speed_weight=8.0,
            max_frames=160,
            energy_weight=15.0,
        ),
        label=f"{label}_sill",
    )
    if session.state.samus_x >= 425 and 125 <= session.state.samus_y <= 148 and session.state.super_missiles >= 1:
        if not session.state.facing_right:
            hold(session, 2, "RIGHT", reason=f"{label}_face_r")
        fast_select_weapon(session, 2, label=f"{label}_sel_s")
        s_before = int(session.state.super_missiles)
        for _ in range(6):
            hold(session, 2, "RIGHT", "X", reason=f"{label}_fire_s")
            if int(session.state.super_missiles) < s_before:
                break
            hold(session, 1, "RIGHT", reason=f"{label}_fire_wait")
        if int(session.state.super_missiles) < s_before:
            hold(session, 1, "RIGHT", "B", "Y", reason=f"{label}_cancel_s")
            for _ in range(50):
                st = hold(session, 1, "RIGHT", "B", reason=f"{label}_push_green")
                if st.room_id == ROOM_SPAZER or st.game_state != 8 or st.door_transition:
                    return wait_ordinary_room(session, ROOM_SPAZER, settle_frames=260, label=label)
    return open_right_green_door(
        session, ROOM_BELOW_SPAZER, ROOM_SPAZER, label=label, shoot_y=(100, 154),
    )


__all__ = [
    "approach_super_door_from_top",
    "play_below_spazer_to_spazer",
    "play_prkd_below_spazer_to_spazer",
]
