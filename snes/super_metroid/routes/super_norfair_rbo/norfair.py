"""Super Norfair v1.1 HELL Mode RBO Act 3 skills (Upper Norfair).

Covers Business Center (0xA7DE) through Upper Norfair pickups:
- R43: Business Center -> Hi-Jump Energy Tank Room (0xA7DE -> 0xAA41, 1 Super)
- R44: Hi-Jump Shaft -> Hi-Jump Boots Room (0xAA41 -> 0xA9E5, kill Sova + unlock gray door)
- R45: Hi-Jump Boots collect (0x0100) -> Hi-Jump Shaft (0xA9E5 -> 0xAA41)
- R46: Hi-Jump Shaft return + Missile Pack (+5M) + Hi-Jump E-Tank (299/299 HP) -> Business Center (0xAA41 -> 0xA7DE)
"""

from __future__ import annotations

from super_metroid.ram import SuperMetroidState
from super_metroid.routes.controller_common import (
    ensure_morph,
    fast_select_weapon,
    hold,
    require_room,
    select_weapon,
    unmorph,
    wait_ordinary_room,
)
from super_metroid.routes.rooms.room_ids import (
    ROOM_BUSINESS,
    ROOM_HJ,
    ROOM_HJ_SHAFT,
    ROOM_WAREHOUSE,
)
from super_metroid.routes.rooms.rooms import ITEM_HI_JUMP
from super_metroid.routes.runtime import ControllerSession
from super_metroid.routes.skills.beam import BeamSpec, play_beam
from super_metroid.routes.skills.morph_bomb import bomb_block_and_roll
from super_metroid.routes.super_norfair_rbo.opening import wait_sn_message
from super_metroid.tas.breakdown import guide_from_slice


def _tile_addr(row: int, col: int, width: int) -> int:
    return 0x10002 + 2 * (row * width + col)


def play_sn_warehouse_to_business(session: ControllerSession) -> SuperMetroidState:
    """R42: Warehouse Entrance -> Business Center (0xA6A1 -> 0xA7DE) fast elevator board (291f, +6 HP)."""
    label = "sn_rbo_warehouse_to_business"
    require_room(session, ROOM_WAREHOUSE, label)
    if int(session.state.selected_item) != 0:
        hold(session, 1, "RIGHT", "B", "Y", reason=f"{label}_beam")
    for _ in range(80):
        if session.state.samus_x >= 114:
            break
        hold(session, 1, "RIGHT", "B", reason=f"{label}_to_elev")
    hold(session, 4, "LEFT", reason=f"{label}_brake")
    hold(session, 4, reason=f"{label}_settle")
    for _ in range(360):
        if session.state.room_id == ROOM_BUSINESS:
            return wait_ordinary_room(session, ROOM_BUSINESS, settle_frames=260, label=label)
        hold(session, 1, "DOWN", reason=f"{label}_board")
    raise TimeoutError(f"{label}: Warehouse elevator did not transition to Business Center: {session.state}")


def play_sn_business_to_hj_shaft(session: ControllerSession) -> SuperMetroidState:
    """R43: Business Center -> Hi-Jump Energy Tank Room (0xA7DE -> 0xAA41).

    Drops onto the r54 ledge (y=843), uses a read-only save/restore lookahead
    over 0..7f shot delay to harvest a +20 Big Energy drop from Sova #1 with
    1 Super (boosting E from ~20 -> 35 at y=907), then beam-drops straight down
    c11 to y=1419, spends 1 Super on the Hi-Jump Shaft red door, and enters
    0xAA41 with E~12..15/199 (keeping S=1/5 for Ice Beam Gate).
    """
    from super_metroid.routes.skills.race import RolloutSession

    label = "sn_rbo_business_to_hj_shaft"
    require_room(session, ROOM_BUSINESS, label)

    for _ in range(600):
        if session.state.samus_y == 680:
            break
        hold(session, 1, reason=f"{label}_elev_in")
    else:
        raise TimeoutError(f"{label}: incoming elevator did not settle: {session.state}")
    # First frame after elevator stop applies accumulated elevator heat all at once.
    hold(session, 1, "LEFT", "B", reason=f"{label}_elev_heat_tick")

    # 1. Drop onto r54 ledge (y=843) while selecting Super Missile mid-air.
    for t in range(130):
        st = session.state
        if st.samus_y >= 840 and st.vertical_direction == 0:
            break
        y, x = st.samus_y, st.samus_x
        if y < 695:
            target = 86
        elif y < 785:
            target = 134
        else:
            target = 132
        d = "RIGHT" if x < target - 3 else ("LEFT" if x > target + 3 else None)
        extra = ("SELECT",) if (y >= 720 and st.selected_item != 2 and t % 2 == 0) else ()
        hold(session, 1, *((d, "B") if d else ()), *extra, reason=f"{label}_to_sova1")

    if session.state.selected_item != 2:
        fast_select_weapon(session, 2, label=f"{label}_sel_sova")
    for _ in range(15):
        if session.state.samus_x >= 142:
            break
        hold(session, 1, "RIGHT", reason=f"{label}_step_sova1")

    # 2. Read-only lookahead over 0..7f delay to pick the fastest +20 Big Energy drop from Sova #1.
    env = session.env
    snap = env.em.get_state()
    best_delay = 2
    try:
        for delay in range(8):
            env.em.set_state(snap)
            env.data.update_ram()
            probe = RolloutSession(env)
            if delay:
                hold(probe, delay, reason=f"{label}_probe_d")
            hold(probe, 2, "RIGHT", "L", reason=f"{label}_probe_aim")
            hold(probe, 2, "RIGHT", "L", "X", reason=f"{label}_probe_s")
            e0 = int(probe.state.health)
            got_big = False
            for t in range(48):
                x = probe.state.samus_x
                if t < 18:
                    d = "RIGHT" if x < 165 else None
                else:
                    d = "LEFT" if x > 164 else ("RIGHT" if x < 160 else None)
                hold(probe, 1, *((d,) if d else ()), reason=f"{label}_probe_c")
                if int(probe.state.health) >= e0 + 10:
                    got_big = True
                    break
            if got_big:
                best_delay = delay
                break
    finally:
        env.em.set_state(snap)
        env.data.update_ram()

    if best_delay:
        hold(session, best_delay, reason=f"{label}_sova_delay")
    hold(session, 2, "RIGHT", "L", reason=f"{label}_sova_aim")
    hold(session, 2, "RIGHT", "L", "X", reason=f"{label}_sova_super")
    e0 = int(session.state.health)
    for t in range(52):
        x = session.state.samus_x
        if t < 18:
            d = "RIGHT" if x < 165 else None
        else:
            d = "LEFT" if x > 164 else ("RIGHT" if x < 160 else None)
        hold(session, 1, *((d,) if d else ()), reason=f"{label}_sova_catch")
        if int(session.state.health) >= e0 + 10:
            break

    # 3. Fast drop from (165, 866) past r58 (x~140) down open c11 shaft (x~180) straight to bottom floor y=1419.
    here = (session.state.samus_x, session.state.samus_y)
    play_beam(
        session,
        BeamSpec(
            room=ROOM_BUSINESS,
            guide=(here, (142, 930), (178, 980), (180, 1180), (176, 1360), (140, 1419)),
            chords=("-", "L", "R", "L+B", "R+B", "L+A", "R+A", "L+B+A", "R+B+A", "D", "L+D", "R+D", "U"),
            goal="region",
            goal_x=(70, 185),
            goal_y=(1400, 1426),
            chunk=2,
            width=260,
            per_cell=28,
            tube=100.0,
            speed_weight=24.0,
            energy_weight=24.0,
            max_frames=160,
            max_damage=28,
            moonfall=True,
            smooth=True,
        ),
        label=f"{label}_drop2",
    )

    # 4. Stand if needed, fire 1 Super LEFT at Hi-Jump red door, and arm-pump sprint straight into 0xAA41.
    low_poses = (29, 30, 31, 39, 40, 41, 42, 49, 50, 61, 62, 65, 121, 122)
    s0 = int(session.state.super_missiles)
    fired = False
    for f in range(140):
        st = session.state
        if st.room_id == ROOM_HJ_SHAFT or st.game_state != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_HJ_SHAFT, settle_frames=240, label=label)
        if st.pose in low_poses:
            hold(session, 1, *(("UP",) if f % 2 == 0 else ("LEFT", "B")), reason=f"{label}_stand")
            continue
        if not fired and st.selected_item != 2:
            hold(session, 1, "LEFT", "B", *(("SELECT",) if f % 2 == 0 else ()), reason=f"{label}_sel")
            continue
        if not fired and int(st.super_missiles) == s0:
            if st.facing != 4:
                hold(session, 1, "LEFT", "B", reason=f"{label}_face_l")
                continue
            st2 = hold(session, 1, "LEFT", "B", *(("X",) if f % 2 == 0 else ()), reason=f"{label}_fire_super")
            if int(st2.super_missiles) < s0:
                fired = True
            continue
        if st.selected_item != 0:
            hold(session, 1, "LEFT", "B", "Y", reason=f"{label}_beam_cancel")
            continue
        hold(session, 1, "LEFT", "B", *(("L",) if f % 2 == 0 else ()), reason=f"{label}_sprint_in")
    raise TimeoutError(f"{label}: Hi-Jump Shaft red door did not open: {session.state}")


def play_sn_hj_shaft_to_hj_room(session: ControllerSession) -> SuperMetroidState:
    """R44: Hi-Jump Shaft -> Hi-Jump Boots Room (0xAA41 -> 0xA9E5).

    Immediately grabs the Hi-Jump E-Tank on pass 1 (full heal to 299/299 HP!),
    dismisses the Super Norfair box, kills the Sova to permanently unlock the
    right gray door, and takes the morph chute into Hi-Jump Boots Room.
    """
    label = "sn_rbo_hj_shaft_to_hj_room"
    require_room(session, ROOM_HJ_SHAFT, label)
    if session.state.selected_item != 0:
        hold(session, 1, "LEFT", "B", "Y", reason=f"{label}_beam")
    entry_max_e = int(session.state.max_health)

    # 1. Arm-pump sprint straight into the Hi-Jump E-Tank (x~385) for immediate full heal to 299/299 HP!
    for f in range(120):
        st = session.state
        if int(st.max_health) > entry_max_e:
            break
        hold(session, 1, "LEFT", "B", *(("L",) if f % 2 == 0 else ()), reason=f"{label}_grab_etank")
    if int(session.state.max_health) <= entry_max_e:
        raise RuntimeError(f"{label}: Hi-Jump E-Tank not collected on pass 1: {session.state}")
    wait_sn_message(session, label=f"{label}_etank_msg")

    # 2. Jump over the plinth and kill the Sova to permanently unlock the right gray door.
    here = (session.state.samus_x, session.state.samus_y)
    sova_spec = BeamSpec(
        room=ROOM_HJ_SHAFT,
        guide=(here, (430, 139), (380, 84), (330, 115), (312, 145)),
        chords=(
            "-", "L", "R", "A", "L+B", "R+B", "L+A", "R+A", "L+B+A", "R+B+A",
            "X", "R+X", "L+X", "D+X", "D+L+X", "D+R+X", "L+l+X", "R+l+X", "D",
        ),
        goal="region",
        goal_x=(220, 385),
        goal_y=(90, 154),
        goal_words=((0x0E50, 1, 1),),
        watch=((0x0E50, 1), (0x0F8C, 20), (0x0CCE, 1)),
        reward=((0x0E50, 1, 1, 500.0), (0x0F8C, 20, 1, 120.0), (0x0F8C, 20, 0, 250.0)),
        chunk=3,
        width=260,
        per_cell=30,
        tube=120.0,
        energy_weight=12.0,
        max_frames=220,
        max_damage=45,
        smooth=True,
    )
    try:
        play_beam(session, sova_spec, label=f"{label}_sova")
    except TimeoutError:
        from dataclasses import replace
        play_beam(
            session,
            replace(
                sova_spec,
                guide=(here, (430, 139), (380, 80), (312, 145), (305, 198), (240, 200)),
                goal_x=(180, 385),
                goal_y=(90, 215),
                tube=128.0,
                max_frames=240,
                max_damage=55,
            ),
            label=f"{label}_sova_fb",
        )

    env = session.env
    right_door = _tile_addr(6, 30, 32)
    c19_addr = _tile_addr(10, 19, 32)
    c21_addr = _tile_addr(10, 21, 32)
    kill_frame = session.frame

    def _word(addr: int) -> int:
        ram = env.data.memory.blocks[0x7E0000]
        return int(ram[addr]) | (int(ram[addr + 1]) << 8)

    def _unlocked() -> bool:
        return bool(env.data.memory.blocks[0x7E0000][0xD8BA] & 1)

    if session.state.samus_y > 155 and not _unlocked():
        open_cols = [
            col for col, addr in ((19, c19_addr), (21, c21_addr))
            if (_word(addr) >> 12) == 0
        ]
        c25_addr = _tile_addr(10, 25, 32)
        if open_cols:
            target_col = min(open_cols, key=lambda c: abs(session.state.samus_x - (c * 16 + 8)))
            target_x = target_col * 16 + 8
            drift = "RIGHT" if target_col == 19 else "LEFT"
        else:
            target_x = 408
            drift = "RIGHT"
        for _ in range(2):
            if session.state.samus_y <= 145:
                break
            ensure_morph(session)
            for _ in range(90):
                sx = session.state.samus_x
                if abs(sx - target_x) <= 3:
                    break
                hold(session, 1, "RIGHT" if sx < target_x else "LEFT", reason=f"{label}_col_roll")
            if not open_cols and (_word(c25_addr) >> 12) != 0:
                hold(session, 2, "X", reason=f"{label}_c25_bomb")
                for _ in range(75):
                    if (_word(c25_addr) >> 12) == 0:
                        break
                    hold(session, 1, reason=f"{label}_c25_wait")
            unmorph(session)
            for f in range(44):
                st = session.state
                if st.samus_y <= 144 and st.vertical_direction == 0:
                    break
                if st.samus_y > 144 and f < 24:
                    hold(session, 1, "A", reason=f"{label}_rise")
                elif st.samus_y <= 148:
                    hold(session, 1, drift, reason=f"{label}_land_r09")
                else:
                    hold(session, 1, "A", reason=f"{label}_rise")

    for _ in range(130):
        if _unlocked():
            break
        dcap = _word(right_door)
        elapsed = session.frame - kill_frame
        if elapsed >= 90 and dcap == 0xC00C:
            break
        sx = session.state.samus_x
        if 346 < sx < 388:
            hold(session, 1, "LEFT" if sx < 368 else "RIGHT", reason=f"{label}_safe_x")
        elif session.state.samus_y <= 155 and not session.state.facing_right:
            hold(session, 1, "RIGHT", reason=f"{label}_face_door")
        elif session.state.samus_y <= 155 and elapsed >= 76 and elapsed % 6 == 0:
            hold(session, 1, "X", reason=f"{label}_door_preshot")
        else:
            hold(session, 1, reason=f"{label}_unlock_wait")

    if not _unlocked() and session.state.samus_y <= 155:
        # Step right of the E-Tank plinth (x >= 400) if needed so the beam has a clean line to c30.
        if session.state.samus_x < 400:
            hold(session, 16, "RIGHT", "B", "A", reason=f"{label}_over_plinth")
            for _ in range(30):
                if session.state.samus_x >= 400 and session.state.vertical_direction == 0:
                    break
                hold(session, 1, "RIGHT", "B", reason=f"{label}_to_r_plinth")
        hold(session, 2, "RIGHT", reason=f"{label}_face_door")
        for f in range(56):
            if _unlocked():
                break
            hold(session, 1, *(("X",) if f % 6 == 0 else ()), reason=f"{label}_door_shot")
    elif not _unlocked():
        for _ in range(3):
            if _unlocked():
                break
            hold(session, 3, "RIGHT", reason=f"{label}_face_door")
            for f in range(42):
                if _unlocked():
                    break
                if f < 22:
                    hold(session, 1, "A", reason=f"{label}_door_jump")
                elif f in (22, 26, 30):
                    hold(session, 1, "RIGHT", "X", reason=f"{label}_door_shot")
                else:
                    hold(session, 1, reason=f"{label}_door_fall")
    if not _unlocked():
        raise TimeoutError(f"{label}: failed to permanently unlock right gray door (xy=({session.state.samus_x},{session.state.samus_y}))")

    if session.state.samus_y <= 155:
        drop_x = 312 if session.state.samus_x < 368 else 408
        for _ in range(90):
            if session.state.samus_y >= 175:
                break
            sx = session.state.samus_x
            if sx > drop_x + 3:
                hold(session, 1, "LEFT", "B", reason=f"{label}_to_drop")
            elif sx < drop_x - 3:
                hold(session, 1, "RIGHT", "B", reason=f"{label}_to_drop")
            else:
                hold(session, 1, reason=f"{label}_drop")

    door_tile = _tile_addr(22, 1, 32)
    chute_guide = guide_from_slice("hijump_4010M/AA41", start=54, step_px=36.0)
    play_beam(
        session,
        BeamSpec(
            room=ROOM_HJ_SHAFT,
            guide=chute_guide,
            chords=(
                "-", "L", "R", "L+B", "L+A", "L+B+A", "D", "D+L", "D+L+B", "D+A",
                "U", "U+L", "X", "L+X", "L+B+X", "L+A+X", "A",
            ),
            goal="door",
            goal_x=(0, 60),
            goal_y=(340, 405),
            watch=((door_tile, 0x1000),),
            reward=((door_tile, 0x1000, 0, 160.0),),
            chunk=3,
            width=240,
            per_cell=26,
            tube=72.0,
            energy_weight=10.0,
            max_frames=320,
            max_damage=45,
            smooth=True,
        ),
        label=f"{label}_chute",
    )
    return wait_ordinary_room(session, ROOM_HJ, settle_frames=260, label=label)


def play_sn_hj_room_collect_and_exit(session: ControllerSession) -> SuperMetroidState:
    """R45: Hi-Jump Boots Room (0xA9E5 -> 0xAA41): collect Hi-Jump Boots and exit."""
    label = "sn_rbo_hj_room_collect"
    require_room(session, ROOM_HJ, label)
    if session.state.selected_item != 0:
        select_weapon(session, 0)

    pillar_top = _tile_addr(2, 8, 16)
    pillar_bot = _tile_addr(4, 8, 16)
    orb_tile = _tile_addr(10, 3, 16)
    guide = guide_from_slice("hijump_4010M/A9E5", start=0, end=78, step_px=28.0)
    play_beam(
        session,
        BeamSpec(
            room=ROOM_HJ,
            guide=guide,
            chords=(
                "-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "L+B+A", "R+B+A",
                "X", "L+X", "L+A+X", "L+B+X", "D+X", "D+A+X", "L+l+X", "L+r+X",
            ),
            goal="item",
            goal_items=ITEM_HI_JUMP,
            goal_x=(0, 255),
            goal_y=(0, 255),
            watch=((pillar_top, 0x1000), (pillar_bot, 0x1000), (orb_tile, 0x1000)),
            reward=(
                (pillar_top, 0x1000, 0, 120.0),
                (pillar_bot, 0x1000, 0, 120.0),
                (orb_tile, 0x1000, 0, 180.0),
            ),
            chunk=3,
            width=260,
            per_cell=30,
            tube=80.0,
            max_frames=300,
            max_damage=40,
            smooth=True,
        ),
        label=f"{label}_grab",
    )
    wait_sn_message(session, label=f"{label}_msg")

    door_tile = _tile_addr(6, 14, 16)
    exit_guide = ((70, 187), (95, 130), (112, 85), (140, 62), (175, 95), (205, 136), (230, 118))
    play_beam(
        session,
        BeamSpec(
            room=ROOM_HJ,
            guide=exit_guide,
            chords=(
                "-", "R", "R+B", "A", "R+A", "R+B+A", "X", "R+X", "R+A+X", "R+B+X",
                "D+X", "D+A+X", "L", "L+B", "R+r+X",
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
            width=240,
            per_cell=28,
            tube=72.0,
            max_frames=240,
            max_damage=35,
            smooth=True,
        ),
        label=f"{label}_exit",
    )
    return wait_ordinary_room(session, ROOM_HJ_SHAFT, settle_frames=260, label=label)


def play_sn_hj_shaft_to_business(session: ControllerSession) -> SuperMetroidState:
    """R46: Hi-Jump Shaft return + Missile Pack (+5M) + E-Tank (299/299 HP) -> Business Center."""
    label = "sn_rbo_hj_shaft_to_business"
    require_room(session, ROOM_HJ_SHAFT, label)
    if session.state.selected_item != 0:
        hold(session, 1, "Y", reason=f"{label}_beam")

    # 1. Climb left shaft with Hi-Jump and roll straight into Hi-Jump Missile Pack at (152, 104).
    here = (session.state.samus_x, session.state.samus_y)
    climb_guide = (
        here, (69, 282), (68, 227), (59, 145), (59, 105), (96, 105), (152, 105),
    )
    m_max0 = int(session.state.max_missiles)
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
            goal_x=(130, 180),
            goal_y=(88, 120),
            goal_words=((0x09C8, 1, m_max0 + 5),),
            chunk=2,
            width=260,
            per_cell=30,
            tube=72.0,
            max_drop=64,
            miss_cost=10.0,
            footing_quota=0.25,
            segment_climbing=True,
            speed_weight=12.0,
            max_frames=260,
            max_damage=45,
            smooth=True,
        ),
        label=f"{label}_missile",
    )
    if int(session.state.max_missiles) <= m_max0:
        raise RuntimeError(f"{label}: Hi-Jump Missile Pack not collected")
    wait_sn_message(session, label=f"{label}_missile_msg")

    # 2. Hop into r05 morph tunnel flush against bomb block c13 (x >= 194, y ~ 89).
    here = (session.state.samus_x, session.state.samus_y)
    play_beam(
        session,
        BeamSpec(
            room=ROOM_HJ_SHAFT,
            guide=(here, (168, 86), (188, 88), (200, 89)),
            chords=("-", "R", "R+B", "A", "R+A", "R+B+A", "U", "U+R", "D", "D+R", "D+A", "D+R+A", "L"),
            goal="region",
            goal_x=(194, 206),
            goal_y=(84, 96),
            chunk=2,
            width=200,
            per_cell=24,
            tube=64.0,
            speed_weight=12.0,
            max_frames=120,
            max_damage=20,
            smooth=True,
        ),
        label=f"{label}_to_c13",
    )

    # 3. Bomb c13 and roll east to drop onto the E-Tank floor.
    c13_addr = _tile_addr(5, 13, 32)
    env = session.env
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
    for _ in range(60):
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

    # 4. Unmorph, hop over the plinth, shoot the unlocked right door on the run, enter Business Center.
    door_tile = _tile_addr(6, 30, 32)
    here = (session.state.samus_x, session.state.samus_y)
    play_beam(
        session,
        BeamSpec(
            room=ROOM_HJ_SHAFT,
            guide=(here, (345, 135), (380, 100), (425, 139), (470, 130), (496, 120)),
            chords=(
                "-", "R", "R+B", "U", "U+R", "A", "R+A", "R+B+A",
                "X", "R+X", "R+B+X", "R+A+X", "R+B+A+X", "L",
            ),
            goal="door",
            goal_x=(475, 512),
            goal_y=(80, 175),
            watch=((door_tile, 0x1000),),
            reward=((door_tile, 0x1000, 0, 180.0),),
            chunk=2,
            width=220,
            per_cell=26,
            tube=80.0,
            speed_weight=14.0,
            max_frames=160,
            max_damage=30,
            smooth=True,
        ),
        label=f"{label}_exit",
    )
    return wait_ordinary_room(session, ROOM_BUSINESS, settle_frames=240, label=label)
