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
from super_metroid.routes.rooms.rooms import (
    ITEM_HI_JUMP,
    ROOM_BUSINESS,
    ROOM_HJ,
    ROOM_HJ_SHAFT,
    ROOM_WAREHOUSE,
)
from super_metroid.routes.runtime import ControllerSession

from super_metroid.routes.rooms.norfair.business_climb import play_business_to_warehouse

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

    label = "hj_room_to_shaft_fast"
    require_room(session, ROOM_HJ, label)
    if session.state.selected_item != 0:
        select_weapon(session, 0)
    door_tile = _tile_addr(6, 14, 16)
    pillar_top = _tile_addr(2, 8, 16)
    pillar_bot = _tile_addr(4, 8, 16)
    guide = ((70, 187), (95, 130), (112, 85), (140, 62), (175, 95), (205, 136), (230, 118))
    exit_spec = BeamSpec(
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
    )
    try:
        play_beam(session, exit_spec, label=label)
    except TimeoutError:
        from dataclasses import replace as _replace
        play_beam(
            session,
            _replace(
                exit_spec,
                chords=(*exit_spec.chords, "R+r+X", "U+X", "D+R+X", "L+A"),
                reward=(
                    (door_tile, 0x1000, 0, 180.0),
                    (pillar_top, 0x1000, 0, 160.0),
                    (pillar_bot, 0x1000, 0, 160.0),
                ),
                width=260,
                per_cell=30,
                max_frames=260,
            ),
            label=f"{label}_fb",
        )
    return wait_ordinary_room(session, ROOM_HJ_SHAFT, settle_frames=260, label=label)


def play_hj_shaft_to_business_fast(session: ControllerSession) -> SuperMetroidState:
    """Hi-Jump shaft return: fast wall-kick climb (skip Missile) -> 1-bomb tunnel -> E-Tank -> blue right door.

    Assumes the Sova was killed on pass 1 (permanent door bit ``0x50``), so the
    right door is already unlocked. Skips the optional Hi-Jump Missile pack at
    ``r06,c09`` (saving ~400f fanfare + detour), clears ``r05,c13`` with a
    single morph bomb, grabs the E-Tank standing, and shoots the unlocked right
    door on the run.
    """
    from super_metroid.routes.skills.basic_moves import dismiss_item_box
    from super_metroid.routes.skills.beam import BeamSpec, play_beam, play_door_leg, with_pumps
    from super_metroid.routes.skills.morph_bomb import bomb_block_and_roll

    label = "hj_shaft_return_fast"
    require_room(session, ROOM_HJ_SHAFT, label)
    entry_max_m = session.state.max_missiles
    c13_addr = _tile_addr(5, 13, 32)
    door_tile = _tile_addr(6, 30, 32)
    env = getattr(session, "env", None)
    gray_unlocked = bool(env is None or (env.data.memory.blocks[0x7E0000][0xD8BA] & 1))
    use_early_pb = (not gray_unlocked) and session.state.power_bombs >= 1

    if use_early_pb:
        # Early-PB WR line: pre-select PB during the entry rise (0f cost), climb and
        # lay 1 PB inside r06 (~f68-86) while Sova is still along y=200. The blast
        # opens c13 AND kills the Sova simultaneously before Samus reaches c13, and
        # the 90f gray-door unlock flash finishes while Samus crosses to the right door.
        pb0 = session.state.power_bombs
        for f in range(10):
            if session.state.selected_item == 3:
                break
            extra = ("SELECT",) if (f % 2 == 0) else ()
            hold(session, 1, "RIGHT", "B", "A", *extra, reason=f"{label}_sel_pb_air")
        if session.state.selected_item != 3:
            select_weapon(session, 3)

        here = (session.state.samus_x, session.state.samus_y)
        play_beam(
            session,
            BeamSpec(
                room=ROOM_HJ_SHAFT,
                guide=(here, (70, 275), (65, 200), (55, 130), (64, 105), (84, 105)),
                chords=(
                    "-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "L+B+A", "R+B+A",
                    "D", "D+R", "D+B+R", "D+A", "D+R+A", "D+B+R+A",
                    "X", "R+X", "D+X", "D+R+X", "R+A+X", "D+R+A+X",
                ),
                goal="region",
                goal_x=(65, 118),
                goal_y=(100, 106),
                goal_words=((0x09CE, 1, pb0 - 1),),
                need=((0x09C8, 1, entry_max_m),),
                watch=((0x0A1C, 1),),
                reward=((0x0A1C, 1, 30, 50.0), (0x0A1C, 1, 49, 40.0), (0x0A1C, 1, 55, 50.0)),
                chunk=2,
                width=320,
                per_cell=34,
                tube=64.0,
                max_drop=56,
                miss_cost=12.0,
                footing_quota=0.2,
                speed_weight=16.0,
                max_frames=120,
                extra_frames=2,
                smooth=False,
            ),
            label=f"{label}_climb_pb",
        )
        if session.state.selected_item != 0:
            hold(session, 1, "RIGHT", "Y", reason=f"{label}_pb_cancel")

        # Roll through r06 -> hop over Missile -> roll through r05 past open c13.
        here = (session.state.samus_x, session.state.samus_y)
        play_beam(
            session,
            BeamSpec(
                room=ROOM_HJ_SHAFT,
                guide=(here, (128, 105), (144, 82), (168, 72), (196, 89), (245, 89), (292, 89)),
                chords=(
                    "-", "R", "R+B", "R+B/R+B+l", "A", "R+A", "R+B+A",
                    "U", "U/R", "U+R", "U+R+A", "D", "D+R", "D+A", "D+R+A", "L",
                ),
                goal="region",
                goal_x=(284, 320),
                goal_y=(84, 110),
                need=((0x09C8, 1, entry_max_m),),
                watch=((c13_addr, 0x1000),),
                reward=((c13_addr, 0x1000, 0, 120.0),),
                chunk=2,
                width=260,
                per_cell=30,
                tube=60.0,
                speed_weight=16.0,
                max_frames=185,
                extra_frames=4,
                smooth=False,
            ),
            label=f"{label}_tunnel_pb",
        )
    else:
        if session.state.selected_item != 0:
            hold(session, 1, "Y", reason=f"{label}_beam")
        # Leg 4a: Fast Hi-Jump wall-kick climb up the left shaft and morph-roll through
        # r06,c5..c7 to c8 (x=118..134, y=105), leaving room to unmorph and jump over Missile at (152,104).
        here = (session.state.samus_x, session.state.samus_y)
        climb_guide = (
            here, (69, 282), (68, 227), (59, 145), (59, 105), (96, 105), (128, 105),
        )
        play_beam(
            session,
            BeamSpec(
                room=ROOM_HJ_SHAFT,
                guide=climb_guide,
                chords=(
                    "-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "L+B+A", "R+B+A",
                    "D", "D+R", "D+B+R", "D+A", "D+R+A", "U", "U+R",
                ),
                goal="region",
                goal_x=(118, 134),
                goal_y=(96, 114),
                need=((0x09C8, 1, entry_max_m),),
                chunk=2,
                width=280,
                per_cell=34,
                tube=72.0,
                max_drop=64,
                miss_cost=10.0,
                footing_quota=0.25,
                segment_climbing=True,
                speed_weight=12.0,
                max_frames=240,
                extra_frames=4,
                smooth=True,
            ),
            label=f"{label}_climb",
        )

        # Leg 4b: Unmorph and hop cleanly over the Missile pack at (152,104) straight
        # into the r05 one-tile morph tunnel flush against bomb block c13 (x>=194, y~89).
        here = (session.state.samus_x, session.state.samus_y)
        play_beam(
            session,
            BeamSpec(
                room=ROOM_HJ_SHAFT,
                guide=(here, (138, 86), (160, 74), (184, 86), (200, 89)),
                chords=(
                    "-", "R", "R+B", "R+B/R+B+l", "A", "R+A", "R+B+A",
                    "U", "U/R", "U+R", "U+R+A", "D", "D+R", "D+A", "D+R+A", "L",
                ),
                goal="region",
                goal_x=(194, 206),
                goal_y=(84, 96),
                need=((0x09C8, 1, entry_max_m),),
                chunk=2,
                width=260,
                per_cell=32,
                tube=56.0,
                speed_weight=14.0,
                max_frames=110,
                extra_frames=4,
                smooth=True,
            ),
            label=f"{label}_skip_missile",
        )
        if env is not None:
            if session.state.pose not in (29, 30, 31, 49, 50, 55, 56, 65, 121, 122):
                ensure_morph(session)
            for _ in range(12):
                if session.state.samus_x >= 201:
                    break
                hold(session, 1, "RIGHT", reason=f"{label}_bomb_flush")
            hold(session, 1, "RIGHT", "X", reason=f"{label}_bomb_lay")
            for _ in range(7):
                if session.state.samus_x <= 185:
                    break
                hold(session, 1, "LEFT", reason=f"{label}_bomb_back")
            for _ in range(44):
                ram = env.data.memory.blocks[0x7E0000]
                if ((int(ram[c13_addr]) | (int(ram[c13_addr + 1]) << 8)) >> 12) == 0:
                    break
                hold(session, 1, reason=f"{label}_bomb_fuse")
            for _ in range(55):
                ram = env.data.memory.blocks[0x7E0000]
                if ((int(ram[c13_addr]) | (int(ram[c13_addr + 1]) << 8)) >> 12) == 0 and session.state.samus_x >= 285:
                    break
                hold(session, 1, "RIGHT", reason=f"{label}_bomb_roll")
            ram = env.data.memory.blocks[0x7E0000]
            if ((int(ram[c13_addr]) | (int(ram[c13_addr + 1]) << 8)) >> 12) != 0 or session.state.samus_x < 282:
                bomb_block_and_roll(
                    session,
                    direction="RIGHT",
                    tile_addr=c13_addr,
                    exit_x=282,
                    label=f"{label}_bomb_fb",
                )
        else:
            bomb_block_and_roll(
                session,
                direction="RIGHT",
                tile_addr=c13_addr,
                exit_x=282,
                label=f"{label}_bomb",
            )

    # Leg 4c: Drop out of r05 onto the Energy Tank (if present).
    etank_addr = _tile_addr(8, 23, 32)
    etank_present = (
        bool((int(env.data.memory.blocks[0x7E0000][etank_addr]) | (int(env.data.memory.blocks[0x7E0000][etank_addr + 1]) << 8)) >> 12)
        if env is not None
        else session.state.max_health < 399
    )
    if etank_present:
        want_energy = session.state.max_health + 100
        here = (session.state.samus_x, session.state.samus_y)
        play_beam(
            session,
            BeamSpec(
                room=ROOM_HJ_SHAFT,
                guide=(here, (315, 100), (345, 135), (372, 137)),
                chords=("-", "R", "R+B", "R+B/R+B+l", "U", "U+R", "A", "R+A", "R+B+A", "L"),
                goal="energy",
                goal_items=want_energy,
                goal_x=(320, 420),
                goal_y=(80, 175),
                chunk=2,
                width=180,
                per_cell=26,
                speed_weight=16.0,
                tube=64.0,
                max_frames=100,
                extra_frames=4,
                smooth=True,
            ),
            label=f"{label}_etank",
        )
        dismiss_item_box(session, buttons=("RIGHT", "B", "UP"), label=f"{label}_etank")

    # Leg 4d: Unmorph, dash over plinth, shoot the unlocked right door on the run.
    here = (session.state.samus_x, session.state.samus_y)
    return play_door_leg(
        session,
        (
            BeamSpec(
                room=ROOM_HJ_SHAFT,
                guide=(here, (318, 105), (345, 139), (376, 105), (425, 139), (488, 125)),
                chords=with_pumps((
                    "-", "R", "R+B", "U", "U/R", "U+R", "U+R+B", "A", "R+A", "R+B+A",
                    "X", "R+X", "R+B+X", "R+A+X", "R+B+A+X",
                )),
                goal="door",
                goal_x=(440, 512),
                goal_y=(80, 175),
                watch=((door_tile, 0x1000), (0x0911, 16), (0x0E50, 1)) if use_early_pb else ((door_tile, 0x1000),),
                reward=(
                    ((0x0911, 16, 16, 180.0), (door_tile, 0x1000, 8, 140.0), (door_tile, 0x1000, 0, 260.0))
                    if use_early_pb
                    else ((door_tile, 0x1000, 0, 180.0),)
                ),
                chunk=2,
                width=300 if use_early_pb else 260,
                per_cell=32 if use_early_pb else 30,
                tube=72.0,
                speed_weight=18.0 if use_early_pb else 16.0,
                max_frames=180 if use_early_pb else 140,
                extra_frames=4,
                smooth=False,
            ),
        ),
        ROOM_BUSINESS,
        label=f"{label}_exit",
        keep=10 if use_early_pb else 8,
    )


def play_business_hj_climb_to_cathedral_fast(session: ControllerSession) -> SuperMetroidState:
    """Fast searched Hi-Jump climb up Business Center (y=1391 -> y=907) into Cathedral Entrance."""
    from super_metroid.routes.rooms.rooms import ROOM_CATHEDRAL_ENTRANCE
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
    from super_metroid.routes.rooms.kraid.collect_hijump import (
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



def _prkd_hj_room_sweep(session: ControllerSession, *, label: str) -> SuperMetroidState | None:
    """Fast 1-jump pillar-break Hi-Jump collect + open-pillar rising door exit.

    Uses read-only fastcore save/restore lookahead (0 RAM writes):
    1. Arm-pump run left + single spin jump + 1-frame Spazer DOWN+A+X breaking both
       pillar shot blocks, preserving full horizontal momentum over the pillar and
       cracking the Chozo orb to collect Hi-Jump in ~89f (before blocks respawn).
    2. Dismiss the 400f item box holding RIGHT+B while the pillar stays open.
    3. Hi-Jump cleanly back over the open pillar, unspin + shoot the right door
       mid-air, and jump rising (pose=25, y<=126) into the door carrying A so R082
       enters already rising toward the first shaft wall-kick.
    """
    from super_metroid.dev.common import make_search_env
    from super_metroid.routes.controller_common import unmorph
    from super_metroid.routes.skills.basic_moves import dismiss_item_box
    from super_metroid.routes.skills.beam import chord

    env = getattr(session, "env", None)
    if env is None:
        return None
    if session.state.pose in (0x1D, 0x1E, 0x1F, 0x31, 0x32, 0x3E, 0x3F, 0x41, 0x42, 0x43, 0x79, 0x7A):
        unmorph(session)
    if session.state.selected_item != 0:
        select_weapon(session, 0)

    pt = _tile_addr(2, 8, 16)
    pb = _tile_addr(4, 8, 16)
    orb = _tile_addr(10, 3, 16)
    door = _tile_addr(6, 14, 16)
    C = {
        k: chord(k)
        for k in (
            "-", "L", "L+B", "L+B+l", "L+B+A", "A", "L+A", "A+l",
            "D+A+X", "D+A", "D+X", "D", "L+X", "L+l+X",
            "R", "R+B", "R+B+l", "R+B+A", "R+X", "B+A", "R+B+X", "l",
        )
    }

    senv = make_search_env()
    try:
        senv.reset()

        def _u16(addr: int) -> int:
            ram = senv.data.memory.blocks[0x7E0000]
            return int(ram[addr]) | (int(ram[addr + 1]) << 8)

        def _step(act) -> None:
            senv.em.set_button_mask(act, 0)
            senv.em.step()

        # Phase 1: 1-jump pillar break + momentum-preserving collect (~89f).
        start = env.em.get_state()
        best_col: tuple[int, list] | None = None
        for run_f in range(7, 15):
            senv.em.set_state(start)
            senv.data.update_ram()
            acts = []
            # Wait out landing and the crouch/unmorph-to-stand transition (movement
            # type 0x0A1F not 0/1, e.g. pose 0x3E after a morph door entry) so the
            # timed run below starts from a pose that can actually run.
            for _ in range(24):
                if (
                    _u16(0x0AFA) >= 139
                    and _u16(0x0B36) == 0
                    and (_u16(0x0A1F) & 0xFF) in (0, 1)
                ):
                    break
                _step(C["L+B"])
                acts.append(C["L+B"])
            for i in range(run_f):
                a = C["L+B+l"] if (i & 1) else C["L+B"]
                _step(a)
                acts.append(a)
            snap_j = senv.em.get_state()
            base_len = len(acts)
            for shot_f in range(17, 23):
                senv.em.set_state(snap_j)
                sub = [C["L+B+A"], C["L+B+A"]]
                for f in range(2, shot_f):
                    sub.append(
                        C["A+l"] if f == shot_f - 2 else (C["L+A"] if f == shot_f - 1 else C["A"])
                    )
                sub.append(C["D+A+X"])
                for a in sub:
                    _step(a)
                if (_u16(pt) >> 12) != 0 or (_u16(pb) >> 12) != 0:
                    _step(C["D+X"])
                    sub.append(C["D+X"])
                    if (_u16(pt) >> 12) != 0 or (_u16(pb) >> 12) != 0:
                        continue
                snap_p = senv.em.get_state()
                for rel_a in (2, 3, 4, 5):
                    senv.em.set_state(snap_p)
                    tail = [C["D+A"]] * rel_a
                    for a in tail:
                        _step(a)
                    for f in range(60):
                        if best_col and base_len + len(sub) + len(tail) >= best_col[0]:
                            break
                        x = _u16(0x0AF6)
                        y = _u16(0x0AFA)
                        orb_open = (_u16(orb) >> 12) == 0
                        if not orb_open and y >= 135 and x <= 84 and (f % 3 == 0):
                            a = C["L+l+X"] if y < 175 else C["L+X"]
                        elif x > 74:
                            a = C["D"] if y < 120 else C["-"]
                        elif x < 67:
                            a = C["R"]
                        elif y >= 180 and not orb_open:
                            a = C["L+X"] if (f % 2 == 0) else C["-"]
                        else:
                            a = C["-"]
                        _step(a)
                        tail.append(a)
                        if _u16(0x09A4) & ITEM_HI_JUMP:
                            tot = base_len + len(sub) + len(tail)
                            if best_col is None or tot < best_col[0]:
                                best_col = (tot, acts + sub + tail)
                            break
        if best_col is None:
            return None

        for a in best_col[1]:
            session.step(a, f"{label}_collect")
        if not (session.state.collected_items & ITEM_HI_JUMP):
            raise RuntimeError(f"{label}: live replay missed Hi-Jump: {session.state}")
        dismiss_item_box(session, buttons=("RIGHT", "B"), label=label)

        # Phase 2: open-pillar return + rising spin-jump door entry for R082 climb.
        post_box = env.em.get_state()
        best_ex: tuple[int, list] | None = None
        best_any: tuple[int, list] | None = None
        for er in range(5, 15):
            senv.em.set_state(post_box)
            eacts = [C["R+B+l"] if (i & 1) else C["R+B"] for i in range(er)]
            for a in eacts:
                _step(a)
            snap_ej = senv.em.get_state()
            for ej in range(25, 32):
                senv.em.set_state(snap_ej)
                esub = [C["R+B+A"], C["R+B+A"]] + [C["B+A"]] * (ej - 2)
                for a in esub:
                    _step(a)
                if _u16(0x0AF6) < 115 or _u16(0x0AFA) > 80:
                    continue
                snap_air = senv.em.get_state()
                for fall_f in (10, 11, 12, 14, 16, 18, 20):
                    senv.em.set_state(snap_air)
                    tail = [C["-"]] * fall_f + [C["l"], C["R+X"], C["R"]]
                    for a in tail:
                        _step(a)
                    snap_land = senv.em.get_state()
                    for jx in (216, 220, 222, 224, 226, 999):
                        senv.em.set_state(snap_land)
                        tail2 = []
                        for k in range(50):
                            cap = best_ex[0] if best_ex is not None else 999
                            if er + ej + len(tail) + len(tail2) >= cap + 4:
                                break
                            x = _u16(0x0AF6)
                            y = _u16(0x0AFA)
                            if _u16(0x0998) in (9, 10, 11):
                                tot = er + ej + len(tail) + len(tail2)
                                seq = eacts + esub + tail + tail2
                                if _u16(0x0A1C) == 25 and y <= 126:
                                    if best_ex is None or tot < best_ex[0]:
                                        best_ex = (tot, seq)
                                if best_any is None or tot < best_any[0]:
                                    best_any = (tot, seq)
                                break
                            if (_u16(door) >> 12) != 0 and y >= 135 and k % 5 == 0:
                                a = C["R+B+X"]
                            elif y >= 139 and x >= jx:
                                a = C["R+B+A"]
                            elif y < 139 and x >= jx:
                                a = C["B+A"]
                            elif y >= 139:
                                a = C["R+B+l"] if (k & 1) else C["R+B"]
                            else:
                                a = C["R+B"]
                            _step(a)
                            tail2.append(a)
        chosen = best_ex or best_any
        if chosen is None:
            return play_hj_room_to_shaft_fast(session)
        for a in chosen[1]:
            session.step(a, f"{label}_exit")
        carry = ("A",) if best_ex is not None else ("RIGHT", "B")
        for _ in range(260):
            st = session.state
            if st.room_id == ROOM_HJ_SHAFT and st.game_state == 8:
                return st
            hold(session, 1, *carry, reason=f"{label}_door_carry")
        return wait_ordinary_room(session, ROOM_HJ_SHAFT, settle_frames=120, label=label)
    finally:
        senv.close()


def play_prkd_hj_room_to_shaft(session: ControllerSession) -> SuperMetroidState:
    """PRKD row 81, one leg: collect Hi-Jump Boots, then leave over the pillar."""
    from super_metroid.routes.rooms.kraid.collect_hijump import play_hj_room_collect_fast

    label = "prkd_hj_room_to_shaft"
    require_room(session, ROOM_HJ, label)
    res = _prkd_hj_room_sweep(session, label=label)
    if res is not None:
        return res
    play_hj_room_collect_fast(session)
    return play_hj_room_to_shaft_fast(session)
