"""Hi-Jump room → shaft → Business → Warehouse after collect."""

from __future__ import annotations

from super_metroid.ram import SuperMetroidState
from super_metroid.routes.controller_common import (
    ensure_morph,
    hold,
    require_room,
    select_weapon,
    unmorph,
    wait_ordinary_room,
)
from super_metroid.routes.kpdr.rooms import (
    ITEM_HI_JUMP,
    ROOM_BUSINESS,
    ROOM_HJ,
    ROOM_HJ_SHAFT,
    ROOM_WAREHOUSE,
)
from super_metroid.routes.runtime import ControllerSession

from super_metroid.routes.kpdr.norfair.business_climb import play_business_to_warehouse

def play_hj_room_to_shaft(session: ControllerSession) -> SuperMetroidState:
    """Collected Hi-Jump alcove → natural E-Tank-room left-door spawn."""
    require_room(session, ROOM_HJ, "hj_room_to_shaft")
    unmorph(session)
    hold(session, 20, reason="hj_room_return_settle")
    for _ in range(80):
        state = session.state
        if state.samus_x <= 80:
            break
        hold(session, 1, "LEFT", "B", reason="hj_room_return_backoff")
    hold(session, 8, "RIGHT", reason="hj_room_return_brake")
    hold(session, 10, reason="hj_room_return_release")
    hold(session, 12, "RIGHT", "B", reason="hj_room_return_runup")
    for _ in range(120):
        state = hold(session, 1, "RIGHT", "B", "A", reason="hj_room_return_cross")
        if state.samus_x >= 181:
            break
    hold(session, 80, reason="hj_room_return_land")

    unmorph(session)
    select_weapon(session, 0)
    for _ in range(80):
        state = session.state
        if state.samus_x <= 185:
            break
        hold(session, 1, "LEFT", reason="hj_room_return_door_backoff")
    hold(session, 8, "RIGHT", reason="hj_room_return_door_brake")
    hold(session, 8, reason="hj_room_return_door_settle")
    hold(session, 3, "RIGHT", reason="hj_room_return_face_door")
    hold(session, 3, reason="hj_room_return_face_release")
    hold(session, 1, "X", reason="hj_room_return_door_shot")
    hold(session, 40, reason="hj_room_return_door_open")
    for _ in range(420):
        state = hold(session, 1, "RIGHT", "B", "A", reason="hj_room_return_enter")
        if state.room_id == ROOM_HJ_SHAFT:
            break
    else:
        raise TimeoutError(f"hj_room_to_shaft: {state}")
    return wait_ordinary_room(
        session, ROOM_HJ_SHAFT, settle_frames=280, label="hj_room_to_shaft"
    )

def play_hj_shaft_to_business(session: ControllerSession) -> SuperMetroidState:
    """Use Hi-Jump's intended left climb and bomb tunnel back to Business."""
    require_room(session, ROOM_HJ_SHAFT, "hj_shaft_to_business")
    unmorph(session)
    hold(session, 50, reason="hj_return_bottom_land")

    # Bottom floor → right shelf.
    hold(session, 10, reason="hj_return_jump_release")
    for frame in range(125):
        buttons = ("A",) if frame < 18 else ("RIGHT", "A")
        hold(session, 1, *buttons, reason="hj_return_first_jump")
    hold(session, 80, reason="hj_return_first_land")

    # Right shelf → upper-left slope.
    unmorph(session)
    hold(session, 50, reason="hj_return_shelf_stand")
    for _ in range(80):
        state = session.state
        if state.samus_x <= 82:
            break
        hold(session, 1, "LEFT", reason="hj_return_shelf_position")
    hold(session, 6, "RIGHT", reason="hj_return_shelf_brake")
    hold(session, 8, reason="hj_return_shelf_release")
    for frame in range(130):
        buttons = ("A",) if frame < 65 else ("LEFT", "A")
        hold(session, 1, *buttons, reason="hj_return_second_jump")
    hold(session, 50, reason="hj_return_second_land")

    # Upper-left slope → one-tile morph tunnel.
    unmorph(session)
    hold(session, 40, reason="hj_return_slope_stand")
    for frame in range(110):
        buttons = ("A",) if frame < 18 else ("RIGHT", "B", "A")
        state = hold(session, 1, *buttons, reason="hj_return_top_jump")
        if frame > 55 and state.samus_y <= 95 and state.pose in (1, 2, 9, 10, 137, 138):
            break
    hold(session, 40, reason="hj_return_top_land")

    # Bomb through the missile tunnel.  The explosions also naturally kill
    # the Sova, satisfying the gray-door lock.
    ensure_morph(session)
    for frame in range(1100):
        buttons = ("RIGHT", "X") if frame % 30 < 3 else ("RIGHT",)
        state = hold(session, 1, *buttons, reason="hj_return_bomb_tunnel")
        if state.samus_x >= 350:
            break
    else:
        raise TimeoutError(f"hj_shaft_to_business: tunnel stalled: {state}")
    if state.enemies_killed < 1:
        for frame in range(500):
            buttons = ("RIGHT", "X") if frame % 40 < 2 else ("RIGHT",)
            state = hold(session, 1, *buttons, reason="hj_return_sova_cleanup")
            if state.enemies_killed >= 1:
                break

    hold(session, 80, "RIGHT", reason="hj_return_gray_approach")
    unmorph(session)
    select_weapon(session, 0)
    for frame in range(600):
        buttons = ("RIGHT", "B", "X") if frame < 4 else ("RIGHT", "B")
        state = hold(session, 1, *buttons, reason="hj_return_gray_exit")
        if state.room_id == ROOM_BUSINESS:
            break
    else:
        raise TimeoutError(f"hj_shaft_to_business: gray door failed: {state}")
    state = wait_ordinary_room(
        session, ROOM_BUSINESS, settle_frames=180, label="hj_shaft_to_business"
    )
    for _ in range(60):
        state = hold(session, 1, reason="hj_return_business_floor")
        if state.samus_y >= 1419 and state.pose in (1, 2, 9, 10, 137, 138):
            break
    for _ in range(60):
        state = session.state
        if state.samus_x >= 88:
            break
        hold(session, 1, "RIGHT", reason="hj_return_business_climb_anchor")
    hold(session, 4, "LEFT", reason="hj_return_business_anchor_brake")
    hold(session, 20, reason="hj_return_business_anchor_settle")
    return session.state

def play_hijump_to_warehouse(session: ControllerSession) -> SuperMetroidState:
    """Natural collected Hi-Jump state → Warehouse upper-left anchor."""
    play_hj_room_to_shaft(session)
    play_hj_shaft_to_business(session)
    return play_business_to_warehouse(session)


def _tile_addr(row: int, col: int, width: int) -> int:
    return 0x10002 + 2 * (row * width + col)


def play_hj_room_to_shaft_fast(session: ControllerSession) -> SuperMetroidState:
    """Exit Hi-Jump Boots room over the pillar with Hi-Jump + mid-air door shot."""
    from super_metroid.routes.skills.beam import BeamSpec, play_beam
    from super_metroid.tas.breakdown import guide_from_slice

    label = "hj_room_to_shaft_fast"
    require_room(session, ROOM_HJ, label)
    select_weapon(session, 0)
    door_tile = _tile_addr(6, 14, 16)
    pillar_top = _tile_addr(2, 8, 16)
    pillar_bot = _tile_addr(4, 8, 16)
    guide = ((70, 187), (95, 130), (112, 85), (140, 62), (175, 95), (205, 136), (230, 118))
    play_beam(
        session,
        BeamSpec(
            room=ROOM_HJ,
            guide=guide,
            chords=(
                "-", "R", "R+B", "A", "R+A", "R+B+A", "X", "R+X", "R+A+X", "R+B+X",
                "D+X", "D+A+X", "L", "L+B",
            ),
            goal="door",
            goal_x=(180, 255),
            goal_y=(80, 175),
            watch=((door_tile, 0x1000), (pillar_top, 0x1000), (pillar_bot, 0x1000)),
            reward=(
                (door_tile, 0x1000, 0, 160.0),
                (pillar_top, 0x1000, 0, 80.0),
                (pillar_bot, 0x1000, 0, 80.0),
            ),
            chunk=3,
            width=220,
            per_cell=26,
            tube=72.0,
            max_frames=220,
            smooth=True,
        ),
        label=label,
    )
    return wait_ordinary_room(session, ROOM_HJ_SHAFT, settle_frames=260, label=label)


def play_hj_shaft_to_business_fast(session: ControllerSession) -> SuperMetroidState:
    """Hi-Jump shaft return: fast climb -> Missile -> 1-bomb tunnel -> E-Tank -> blue right door.

    Assumes the Sova was killed on pass 1 (permanent door bit ``0x50``), so the
    right door is already unlocked. Replaces ~1,835f open-loop climb/spam with
    searched climb, prompt box dismissals, and single-bomb tunnel clear.
    """
    from super_metroid.routes.skills.basic_moves import dismiss_item_box
    from super_metroid.routes.skills.beam import BeamSpec, play_beam
    from super_metroid.routes.skills.morph_bomb import bomb_block_and_roll
    from super_metroid.tas.breakdown import guide_from_slice

    label = "hj_shaft_return_fast"
    require_room(session, ROOM_HJ_SHAFT, label)
    select_weapon(session, 0)

    # Leg 4a: Climb left shaft with Hi-Jump into r06 and collect the Missile pack.
    want_missiles = session.state.max_missiles + 5
    climb_guide = guide_from_slice("hijump_back_4010M/AA41", start=0, end=123, step_px=32.0)
    play_beam(
        session,
        BeamSpec(
            room=ROOM_HJ_SHAFT,
            guide=climb_guide,
            chords=(
                "-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "L+B+A", "R+B+A",
                "D", "D+R", "D+A", "D+R+A", "U", "U+R",
            ),
            goal="missiles",
            goal_items=want_missiles,
            goal_x=(0, 200),
            goal_y=(0, 160),
            chunk=3,
            width=200,
            per_cell=28,
            tube=72.0,
            max_drop=64,
            miss_cost=12.0,
            max_frames=260,
            smooth=True,
        ),
        label=f"{label}_climb_missile",
    )
    dismiss_item_box(session, buttons=("RIGHT", "B"), label=f"{label}_missile")

    # Leg 4b: Hop/morph into the r05 one-tile tunnel flush against bomb block c13
    # (x >= 198 so the first morph bomb breaks r5,c13 immediately instead of missing and waiting 68f).
    here = (session.state.samus_x, session.state.samus_y)
    play_beam(
        session,
        BeamSpec(
            room=ROOM_HJ_SHAFT,
            guide=(here, (172, 88), (202, 89)),
            chords=("-", "R", "R+B", "A", "R+A", "R+B+A", "D", "D+R", "D+A", "D+R+A", "L"),
            goal="region",
            goal_x=(196, 206),
            goal_y=(84, 96),
            chunk=3,
            width=160,
            per_cell=24,
            tube=48.0,
            max_frames=120,
            smooth=True,
        ),
        label=f"{label}_tunnel_entry",
    )
    bomb_block_and_roll(
        session,
        direction="RIGHT",
        tile_addr=_tile_addr(5, 13, 32),
        exit_x=295,
        label=f"{label}_bomb",
    )

    # Leg 4c: Roll/drop out of r05 onto the Energy Tank (if not yet collected).
    if session.state.max_health < 399:
        want_energy = session.state.max_health + 100
        for _ in range(95):
            st = session.state
            if st.max_health >= want_energy:
                break
            if st.samus_x >= 380:
                break
            hold(session, 1, "RIGHT", reason=f"{label}_etank_roll")
        if session.state.max_health < want_energy:
            here = (session.state.samus_x, session.state.samus_y)
            play_beam(
                session,
                BeamSpec(
                    room=ROOM_HJ_SHAFT,
                    guide=(here, (335, 105), (366, 137)),
                    chords=("-", "R", "R+B", "L", "U", "U+R", "A", "R+A"),
                    goal="energy",
                    goal_items=want_energy,
                    goal_x=(320, 420),
                    goal_y=(80, 175),
                    chunk=3,
                    width=140,
                    per_cell=20,
                    tube=64.0,
                    max_frames=120,
                    smooth=True,
                ),
                label=f"{label}_etank",
            )
        dismiss_item_box(session, buttons=("RIGHT", "B", "UP"), label=f"{label}_etank")

    # Leg 4d: Unmorph, shoot the already-unlocked right door, enter Business Center.
    door_tile = _tile_addr(6, 30, 32)
    here = (session.state.samus_x, session.state.samus_y)
    play_beam(
        session,
        BeamSpec(
            room=ROOM_HJ_SHAFT,
            guide=(here, (415, 139), (465, 130), (488, 120)),
            chords=("-", "R", "R+B", "U", "U+R", "A", "R+A", "R+B+A", "X", "R+X", "R+B+X", "R+A+X", "R+B+A+X"),
            goal="door",
            goal_x=(440, 512),
            goal_y=(80, 175),
            watch=((door_tile, 0x1000),),
            reward=((door_tile, 0x1000, 0, 140.0),),
            chunk=3,
            width=180,
            per_cell=24,
            tube=64.0,
            max_frames=160,
            smooth=True,
        ),
        label=f"{label}_exit",
    )
    return wait_ordinary_room(session, ROOM_BUSINESS, settle_frames=240, label=label)


def play_business_hj_climb_to_cathedral_fast(session: ControllerSession) -> SuperMetroidState:
    """Fast searched Hi-Jump climb up Business Center (y=1391 -> y=907) into Cathedral Entrance."""
    from super_metroid.routes.kpdr.rooms import ROOM_CATHEDRAL_ENTRANCE
    from super_metroid.routes.skills.beam import BeamSpec, play_beam
    from super_metroid.tas.breakdown import guide_from_slice

    label = "business_hj_climb_fast"
    require_room(session, ROOM_BUSINESS, label)
    select_weapon(session, 0)
    door_tile = _tile_addr(54, 14, 16)
    guide = guide_from_slice("hijump_back_4010M/A7DE", step_px=36.0)
    play_beam(
        session,
        BeamSpec(
            room=ROOM_BUSINESS,
            guide=guide,
            chords=(
                "-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "L+B+A", "R+B+A",
                "X", "R+X", "R+B+X", "R+A+X", "D", "R+r+X",
            ),
            goal="door",
            goal_x=(195, 255),
            goal_y=(860, 945),
            watch=((door_tile, 0x1000),),
            reward=((door_tile, 0x1000, 0, 140.0),),
            chunk=3,
            width=240,
            per_cell=28,
            tube=72.0,
            max_drop=56,
            miss_cost=12.0,
            max_frames=360,
            smooth=True,
        ),
        label=label,
    )
    return wait_ordinary_room(session, ROOM_CATHEDRAL_ENTRANCE, settle_frames=240, label=label)


def play_business_hijump_to_cathedral_fast(session: ControllerSession) -> SuperMetroidState:
    """Fast reactive/searched post-Kraid Hi-Jump route (0xA7DE -> 0xA7B3).

    Drop Business Center -> 5-Missile red door (conserves Supers) -> skip E-Tank
    and kill Sova on pass 1 (permanent gray-door unlock) -> 1-pass Hi-Jump Boots
    collect + prompt box close -> fast shaft climb + Missile + 1-bomb tunnel +
    E-Tank + unlocked right door -> fast Hi-Jump Business Center climb.
    """
    from super_metroid.routes.kpdr.kraid.collect_hijump import (
        play_business_to_hj_shaft_fast,
        play_hj_room_collect_fast,
        play_hj_shaft_to_hj_room_fast,
    )

    play_business_to_hj_shaft_fast(session)
    play_hj_shaft_to_hj_room_fast(session)
    play_hj_room_collect_fast(session)
    play_hj_room_to_shaft_fast(session)
    play_hj_shaft_to_business_fast(session)
    return play_business_hj_climb_to_cathedral_fast(session)



def play_prkd_hj_room_to_shaft(session: ControllerSession) -> SuperMetroidState:
    """PRKD row 81, one leg: collect Hi-Jump Boots, then leave over the pillar."""
    from super_metroid.routes.kpdr.kraid.collect_hijump import play_hj_room_collect_fast

    play_hj_room_collect_fast(session)
    return play_hj_room_to_shaft_fast(session)
