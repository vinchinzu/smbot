"""Super Norfair v1.1 HELL Mode RBO Act 3 skills (Upper Norfair + Brinstar Stock Sweep).

Covers Business Center (0xA7DE) through Act 3A Brinstar Stock Sweep:
- R43: Business Center -> Hi-Jump Energy Tank Room (0xA7DE -> 0xAA41, 1 Super)
- R44: Hi-Jump Shaft -> Hi-Jump Boots Room (0xAA41 -> 0xA9E5, kill Sova + unlock gray door)
- R45: Hi-Jump Boots collect (0x0100) -> Hi-Jump Shaft (0xA9E5 -> 0xAA41)
- R46: Hi-Jump Shaft return + Missile Pack (+5M) + Hi-Jump E-Tank (299/299 HP) -> Business Center (0xAA41 -> 0xA7DE)
- R47-R55 (Stretch 3A.1): Business Center -> Warehouse -> East/Glass/West -> Below -> Bat -> Red Tower -> Sloaters (299/299 HP)
"""

from __future__ import annotations

from dataclasses import replace

from super_metroid.ram import SuperMetroidState, read_wram_u16
from super_metroid.routes.controller_common import (
    ensure_beam_ready,
    ensure_morph,
    fast_select_weapon,
    hold,
    is_morph,
    morph_pose_confirmed,
    read_room_tile_type,
    require_room,
    select_weapon,
    unmorph,
    wait_ordinary_room,
)
from super_metroid.routes.rooms.room_ids import (
    ROOM_ALPHA_PB,
    ROOM_BAT,
    ROOM_BELOW_SPAZER,
    ROOM_BIG_PINK,
    ROOM_BLUE_BRINSTAR_ELEVATOR,
    ROOM_BLUE_BRINSTAR_ETANK,
    ROOM_BUSINESS,
    ROOM_CATERPILLAR,
    ROOM_CLIMB,
    ROOM_CONSTRUCTION,
    ROOM_DACHORA,
    ROOM_EAST_TUNNEL,
    ROOM_FARMING,
    ROOM_GHZ,
    ROOM_GLASS,
    ROOM_GREEN_MAIN_SHAFT,
    ROOM_HELLWAY,
    ROOM_HJ,
    ROOM_HJ_SHAFT,
    ROOM_LANDING_SITE,
    ROOM_MORPH,
    ROOM_NOOB,
    ROOM_PARLOR,
    ROOM_PIT,
    ROOM_RED_TOWER,
    ROOM_SPAZER,
    ROOM_SPORE_KIHUNTER,
    ROOM_SPORE_SPAWN,
    ROOM_SUPER,
    ROOM_WAREHOUSE,
    ROOM_WEST_TUNNEL,
)
from super_metroid.routes.rooms.rooms import ITEM_HI_JUMP
from super_metroid.routes.rooms.wave.searched import block_addr, cap_open
from super_metroid.routes.runtime import ControllerSession
from super_metroid.routes.skills.beam import (
    BeamSpec,
    beam_search,
    chord,
    play_beam,
    play_climb,
    play_door_leg,
    sweep_drops,
    with_pumps,
)
from super_metroid.routes.skills.morph_bomb import bomb_block_and_roll
from super_metroid.routes.skills.race import rollout_env
from super_metroid.routes.super_norfair_rbo.opening import wait_sn_message
from super_metroid.tas.breakdown import guide_from_slice

ROOM_SLOATERS_REFILL = 0xA618
_C_IDLE = chord("-")
_SN_MOVE_CHORDS = ("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A")
_SN_KILL_CHORDS = (
    "-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A",
    "D", "D+L", "D+R", "D+X", "D+L+X", "D+R+X",
    "X", "L+X", "R+X", "U+X", "L+A+X", "R+A+X", "L+B+X", "R+B+X",
    "r+X", "R+r+X", "L+r+X", "l+X", "L+l+X",
)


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


def _count_big_e(ram) -> list[tuple[int, int, int]]:
    """Return active +20 Big Energy drop slots ``(slot, x, y)`` in WRAM."""
    out: list[tuple[int, int, int]] = []
    for sl in range(18):
        pid = int(ram[0x1997 + 2 * sl]) | (int(ram[0x1998 + 2 * sl]) << 8)
        if pid not in (0xF337, 0xF345):
            continue
        il = int(ram[0x1B47 + 2 * sl]) | (int(ram[0x1B48 + 2 * sl]) << 8)
        if 0xEDA3 <= il < 0xEDB9:
            dx = int(ram[0x1A4B + 2 * sl]) | (int(ram[0x1A4C + 2 * sl]) << 8)
            dy = int(ram[0x1A93 + 2 * sl]) | (int(ram[0x1A94 + 2 * sl]) << 8)
            out.append((sl, dx, dy))
    return out


def _harvest_single_big_e(
    session: ControllerSession,
    slot: int,
    *,
    exit_x: int,
    max_f: int = 52,
    label: str = "sn_bug",
) -> bool:
    """Kill one enemy slot on a +20 Big Energy drop roll and sweep the pickup."""
    env = session.env
    hp_addr = 0x0F8C + slot * 0x40
    if read_wram_u16(env, hp_addr) == 0:
        return False
    room_w = read_wram_u16(env, 0x07A5) * 16
    room_h = read_wram_u16(env, 0x07A7) * 16
    st0 = session.state
    chosen = None
    with rollout_env(session) as (renv, snap0):
        for delay in (0, 2, 4, 6, 1, 3):
            renv.em.set_state(snap0)
            pad = [_C_IDLE] * delay
            for a in pad:
                renv.em.set_button_mask(a, 0)
                renv.em.step()
            renv.data.update_ram()
            snap_d = renv.em.get_state()
            ram_d = renv.data.memory.blocks[0x7E0000]
            sx_d = int(ram_d[0x0AF6]) | (int(ram_d[0x0AF7]) << 8)
            sy_d = int(ram_d[0x0AFA]) | (int(ram_d[0x0AFB]) << 8)
            ex_d = int(ram_d[0x0F78 + slot * 0x40 + 2]) | (int(ram_d[0x0F78 + slot * 0x40 + 3]) << 8)
            ey_d = int(ram_d[0x0F78 + slot * 0x40 + 6]) | (int(ram_d[0x0F78 + slot * 0x40 + 7]) << 8)
            spec = BeamSpec(
                room=st0.room_id,
                guide=((sx_d, sy_d), (ex_d, max(32, ey_d - 10))),
                chords=_SN_KILL_CHORDS,
                goal="region",
                goal_x=(max(16, ex_d - 115), min(room_w - 16, ex_d + 115)),
                goal_y=(max(32, ey_d - 85), min(room_h - 16, ey_d + 45)),
                goal_words=((hp_addr, 1, 0),),
                watch=((hp_addr, 20), (0x0CCE, 1)),
                reward=((hp_addr, 20, 1, 100.0), (hp_addr, 20, 0, 260.0)),
                chunk=2,
                width=120 if delay <= 2 else 96,
                per_cell=16 if delay <= 2 else 12,
                tube=150.0,
                speed_weight=10.0,
                energy_weight=14.0,
                max_damage=13,
                max_frames=max_f,
                extra_frames=14 if delay <= 2 else 6,
                jobs=6,
                rom_path=getattr(env, "rom_path", None),
            )
            hits = beam_search(snap_d, spec, keep=400)
            if not hits:
                continue
            by_f: dict[int, list] = {}
            for h in hits:
                by_f.setdefault(h.frames, []).append(h)
            for kf in sorted(by_f):
                for h in by_f[kf][:8]:
                    renv.em.set_state(snap_d)
                    for a in h.actions:
                        renv.em.set_button_mask(a, 0)
                        renv.em.step()
                    for _ in range(32):
                        renv.em.set_button_mask(_C_IDLE, 0)
                        renv.em.step()
                    renv.data.update_ram()
                    if _count_big_e(renv.data.memory.blocks[0x7E0000]):
                        chosen = pad + list(h.actions)
                        break
                if chosen is not None:
                    break
            if chosen is not None:
                break
    if chosen is None:
        return False
    for a in chosen:
        session.step(a, f"{label}_k")
    sweep_drops(
        session,
        label=f"{label}_sw",
        exit_x=exit_x,
        width=120,
        chunk=3,
        spawn_wait=38,
        max_frames=104,
        jobs=6,
        include_enemy_drops=True,
    )
    return True


def _harvest_dual_e5_e4_beam(
    session: ControllerSession,
    *,
    exit_x: int = 135,
    label: str = "sn_e54b",
) -> int:
    """Proven +19..+21 HP in 116..127f dual E5+E4 harvest via fastcore beam_search.

    Checks both E5 and E4 +20E drop rolls before committing E5 (preferring E5
    kills with ``x >= 72`` so E4 is always reachable), and falls back cleanly
    to :func:`_harvest_e5_e4_fast` if no dual combo hits.
    """
    env = session.env
    st0 = session.state
    e0 = int(st0.health)
    hp5, hp4 = 0x0F8C + 5 * 0x40, 0x0F8C + 4 * 0x40
    ex5 = read_wram_u16(env, 0x0F78 + 5 * 0x40 + 2)
    ey5 = read_wram_u16(env, 0x0F78 + 5 * 0x40 + 6)

    best_ab: list | None = None
    with rollout_env(session) as (renv, snap0):
        spec_a = BeamSpec(
            room=ROOM_BUSINESS,
            guide=((int(st0.samus_x), int(st0.samus_y)), (ex5, ey5 - 10)),
            chords=_SN_KILL_CHORDS,
            goal="region",
            goal_x=(52, 175),
            goal_y=(ey5 - 75, 1425),
            goal_words=((hp5, 1, 0),),
            watch=((hp5, 20), (0x0CCE, 1)),
            reward=((hp5, 20, 1, 100.0), (hp5, 20, 0, 260.0)),
            chunk=2,
            width=125,
            per_cell=16,
            tube=145.0,
            speed_weight=8.0,
            energy_weight=12.0,
            max_damage=12,
            max_frames=54,
            extra_frames=10,
            jobs=6,
            rom_path=getattr(env, "rom_path", None),
        )
        hits_a = beam_search(snap0, spec_a, keep=380)
        by_fa: dict[int, list] = {}
        for h in hits_a:
            by_fa.setdefault(h.frames, []).append(h)

        ka_cands: list[list] = []
        for kf in sorted(by_fa):
            cands_kf = sorted(by_fa[kf], key=lambda h: (0 if h.features["x"] >= 75 else 1, abs(h.features["x"] - 95)))
            for h in cands_kf[:6]:
                renv.em.set_state(snap0)
                for a in h.actions:
                    renv.em.set_button_mask(a, 0)
                    renv.em.step()
                for _ in range(32):
                    renv.em.set_button_mask(_C_IDLE, 0)
                    renv.em.step()
                renv.data.update_ram()
                if _count_big_e(renv.data.memory.blocks[0x7E0000]):
                    ka_cands.append(list(h.actions))
                    break
            if len(ka_cands) >= 3:
                break

        for acts_a in ka_cands:
            renv.em.set_state(snap0)
            for a in acts_a:
                renv.em.set_button_mask(a, 0)
                renv.em.step()
            renv.data.update_ram()
            snap1 = renv.em.get_state()
            for delay in (3, 0, 6, 9, 12):
                renv.em.set_state(snap1)
                pad = [_C_IDLE] * delay
                for a in pad:
                    renv.em.set_button_mask(a, 0)
                    renv.em.step()
                renv.data.update_ram()
                snap_d = renv.em.get_state()
                ram_d = renv.data.memory.blocks[0x7E0000]
                sx_d = int(ram_d[0x0AF6]) | (int(ram_d[0x0AF7]) << 8)
                sy_d = int(ram_d[0x0AFA]) | (int(ram_d[0x0AFB]) << 8)
                ex4 = int(ram_d[0x0F78 + 4 * 0x40 + 2]) | (int(ram_d[0x0F78 + 4 * 0x40 + 3]) << 8)
                ey4 = int(ram_d[0x0F78 + 4 * 0x40 + 6]) | (int(ram_d[0x0F78 + 4 * 0x40 + 7]) << 8)
                fast_d = delay in (3, 0)
                spec_b = BeamSpec(
                    room=ROOM_BUSINESS,
                    guide=((sx_d, sy_d), (ex4, ey4 - 10)),
                    chords=_SN_KILL_CHORDS,
                    goal="region",
                    goal_x=(50, 240),
                    goal_y=(ey4 - 75, 1425),
                    goal_words=((hp4, 1, 0),),
                    watch=((hp4, 20), (0x0CCE, 1)),
                    reward=((hp4, 20, 1, 100.0), (hp4, 20, 0, 260.0)),
                    chunk=2,
                    width=130 if fast_d else 96,
                    per_cell=16 if fast_d else 12,
                    tube=150.0,
                    speed_weight=6.0,
                    energy_weight=12.0,
                    max_damage=13,
                    max_frames=60,
                    extra_frames=16 if fast_d else 6,
                    jobs=6,
                    rom_path=getattr(env, "rom_path", None),
                )
                hits = beam_search(snap_d, spec_b, keep=800)
                by_f: dict[int, list] = {}
                for h in hits:
                    by_f.setdefault(h.frames, []).append(h)
                for kf in sorted(by_f):
                    for h in by_f[kf][:12]:
                        renv.em.set_state(snap_d)
                        e_pre = read_wram_u16(renv, 0x09C2)
                        got_first = 0
                        for a in h.actions:
                            renv.em.set_button_mask(a, 0)
                            renv.em.step()
                            renv.data.update_ram()
                            ec = read_wram_u16(renv, 0x09C2)
                            if ec >= e_pre + 12:
                                got_first += 1
                            e_pre = ec
                        for _ in range(32):
                            renv.em.set_button_mask(_C_IDLE, 0)
                            renv.em.step()
                        renv.data.update_ram()
                        if got_first + len(_count_big_e(renv.data.memory.blocks[0x7E0000])) >= 2:
                            best_ab = acts_a + pad + list(h.actions)
                            break
                    if best_ab is not None:
                        break
                if best_ab is not None:
                    break
            if best_ab is not None:
                break

    if best_ab is None:
        return _harvest_e5_e4_fast(session, label=f"{label}_fb")

    for a in best_ab:
        session.step(a, f"{label}_ab")
    sweep_drops(
        session,
        label=f"{label}_sw",
        exit_x=exit_x,
        width=128,
        chunk=3,
        spawn_wait=38,
        max_frames=110,
        jobs=6,
        include_enemy_drops=True,
    )
    return int(session.state.health) - e0


def _harvest_e5_e4_fast(
    session: ControllerSession,
    *,
    label: str = "sn_e54",
) -> int:
    """Zero-search +18..+21 HP dual E5+E4 Sova harvest in Business Center (0 ammo, ~1.5s wall).

    1. Vertical jump onto r85 (x~85, y=1339), shooting E5 once mid-air (40->20 HP)
       and crouching cleanly into pose 39 on landing.
    2. Joint read-only rollout over ``(d5, d4)`` frame waits (no RAM writes, no
       committed state loads) picks the shortest pair where both E5 (crouched)
       and E4 (standing from r85) roll +20 Big Energy drops.
    3. Replays the clean button sequence and catches both +20E drops.
    """
    from super_metroid.routes.skills.race import RolloutSession

    env = session.env
    e0 = int(session.state.health)
    hp5, hp4 = 0x0F8C + 5 * 0x40, 0x0F8C + 4 * 0x40

    # 1. Jump onto r85, shooting E5 once at f=11..12, then crouch into pose 39.
    for attempt in range(2):
        if attempt > 0:
            # Recovery reposition to x~58 grounded facing right if first jump missed r85.
            for _ in range(40):
                st = session.state
                if st.vertical_direction == 0 and st.samus_y >= 1415 and 54 <= st.samus_x <= 64:
                    break
                if st.samus_x > 62:
                    hold(session, 1, "LEFT", "B", reason=f"{label}_rec_l")
                elif st.samus_x < 56:
                    hold(session, 1, "RIGHT", "B", reason=f"{label}_rec_r")
                else:
                    hold(session, 1, reason=f"{label}_rec_w")
            if not session.state.facing_right:
                hold(session, 1, "RIGHT", reason=f"{label}_rec_face")
        else:
            for _ in range(32):
                st = session.state
                if st.vertical_direction == 0 and st.samus_x >= (48 if st.momentum_x >= 2 else 60):
                    break
                hold(session, 1, "RIGHT", "B", reason=f"{label}_run_e5")

        for f in range(44):
            st = session.state
            if f >= 18 and st.vertical_direction == 0 and abs(st.samus_y - 1339) <= 2 and 80 <= st.samus_x <= 112:
                break
            btns: list[str] = []
            if f < 17:
                btns.append("A")
            if f < 10 and st.samus_x > 66:
                btns.append("LEFT")
            elif f == 10 and st.facing != 8:
                btns.append("RIGHT")
            elif f >= 13 and st.samus_x < 86:
                btns.extend(["RIGHT", "B"])
            elif f >= 13 and st.samus_x > 94:
                btns.append("LEFT")
            if f in (11, 12) and st.facing == 8 and read_wram_u16(env, hp5) >= 40:
                btns.append("X")
            hold(session, 1, *btns, reason=f"{label}_jump_r85")

        hold(session, 1, "DOWN", reason=f"{label}_crouch0")
        for _ in range(8):
            if session.state.pose == 39:
                break
            hold(session, 1, "DOWN", reason=f"{label}_crouch")
        if session.state.pose == 39 and abs(session.state.samus_y - 1344) <= 2:
            break
    else:
        raise RuntimeError(
            f"{label}: failed to crouch on r85: xy=({session.state.samus_x},{session.state.samus_y}) "
            f"p={session.state.pose}"
        )

    # Ensure E5 is at 20 HP (in case shot 1 missed on a recovery jump).
    if read_wram_u16(env, hp5) >= 40:
        hold(session, 1, "X", reason=f"{label}_e5_chip")
        for _ in range(15):
            hold(session, 1, reason=f"{label}_e5_chip_cd")

    ex5 = read_wram_u16(env, 0x0F78 + 5 * 0x40 + 2)
    snap5 = env.em.get_state()
    best_pair: tuple[int, int, int] | None = None
    try:
        cands5: list[int] = []
        for d5 in range(28):
            env.em.set_state(snap5)
            env.data.update_ram()
            p = RolloutSession(env)
            if d5:
                hold(p, d5, reason=f"{label}_p5w")
            hold(p, 1, "X", reason=f"{label}_p5x")
            killed = False
            for _ in range(10):
                if read_wram_u16(env, hp5) == 0:
                    killed = True
                    break
                hold(p, 1, reason=f"{label}_p5k")
            if not killed:
                continue
            for _ in range(32):
                hold(p, 1, reason=f"{label}_p5d")
            if any(abs(dx - ex5) <= 44 for _, dx, _ in _count_big_e(env.data.memory.blocks[0x7E0000])):
                cands5.append(d5)
                if len(cands5) >= 8:
                    break

        for d5 in cands5:
            env.em.set_state(snap5)
            env.data.update_ram()
            p = RolloutSession(env)
            if d5:
                hold(p, d5, reason=f"{label}_j5w")
            hold(p, 1, "X", reason=f"{label}_j5x")
            hold(p, 2, "UP", reason=f"{label}_j5u")
            for _ in range(18):
                st = p.state
                if st.pose not in (39, 53) and read_wram_u16(env, 0x0CCC) == 0 and st.samus_x >= 94:
                    break
                btns = []
                if st.pose in (39, 53):
                    btns.append("UP")
                elif st.samus_x < 94:
                    btns.append("RIGHT")
                elif st.samus_x > 102:
                    btns.append("LEFT")
                hold(p, 1, *btns, reason=f"{label}_j5m")
            if not p.state.facing_right:
                hold(p, 1, "RIGHT", reason=f"{label}_j5f")
            hold(p, 1, "X", reason=f"{label}_j4s1")
            for _ in range(15):
                hold(p, 1, reason=f"{label}_j4cd")
            snap4 = env.em.get_state()
            for d4 in range(24):
                if best_pair is not None and d5 + d4 >= best_pair[0]:
                    break
                env.em.set_state(snap4)
                env.data.update_ram()
                q = RolloutSession(env)
                if d4:
                    hold(q, d4, reason=f"{label}_p4w")
                hold(q, 1, "X", reason=f"{label}_p4x")
                killed = False
                for _ in range(11):
                    if read_wram_u16(env, hp4) == 0:
                        killed = True
                        break
                    hold(q, 1, reason=f"{label}_p4k")
                if not killed:
                    continue
                for _ in range(32):
                    hold(q, 1, reason=f"{label}_p4d")
                if any(dx >= 122 for _, dx, _ in _count_big_e(env.data.memory.blocks[0x7E0000])):
                    best_pair = (d5 + d4, d5, d4)
                    break
            if best_pair is not None and best_pair[0] <= 3:
                break
    finally:
        env.em.set_state(snap5)
        env.data.update_ram()

    if best_pair is None:
        raise RuntimeError(f"{label}: failed to find joint (d5, d4) +20E roll")
    _, best_d5, best_d4 = best_pair

    if best_d5:
        hold(session, best_d5, reason=f"{label}_d5")
    hold(session, 1, "X", reason=f"{label}_kill_e5")

    caught = 0
    e_prev = int(session.state.health)

    def _tick_catch() -> None:
        nonlocal caught, e_prev
        ec = int(session.state.health)
        if ec >= e_prev + 12:
            caught += 1
        e_prev = ec

    hold(session, 2, "UP", reason=f"{label}_stand")
    _tick_catch()
    for _ in range(18):
        st = session.state
        if st.pose not in (39, 53) and read_wram_u16(env, 0x0CCC) == 0 and st.samus_x >= 94:
            break
        btns = []
        if st.pose in (39, 53):
            btns.append("UP")
        elif st.samus_x < 94:
            btns.append("RIGHT")
        elif st.samus_x > 102:
            btns.append("LEFT")
        hold(session, 1, *btns, reason=f"{label}_align_e4")
        _tick_catch()
    if not session.state.facing_right:
        hold(session, 1, "RIGHT", reason=f"{label}_face_e4")
        _tick_catch()
    hold(session, 1, "X", reason=f"{label}_e4_s1")
    _tick_catch()
    for _ in range(15 + best_d4):
        hold(session, 1, reason=f"{label}_e4_wait")
        _tick_catch()
    hold(session, 1, "X", reason=f"{label}_kill_e4")
    _tick_catch()

    hop = 0
    for _ in range(58):
        _tick_catch()
        if caught >= 2:
            break
        st = session.state
        drops = _count_big_e(env.data.memory.blocks[0x7E0000])
        if drops:
            _, tx, ty = min(drops, key=lambda d: abs(d[1] - st.samus_x))
            if st.vertical_direction == 0 and tx > 114 and hop == 0:
                hop = 2
            elif st.vertical_direction == 0 and st.samus_y > ty + 14 and hop == 0:
                hop = 12
            btns = []
            if hop > 0:
                btns.append("A")
                hop -= 1
            if st.samus_x < tx - 2:
                btns.extend(["RIGHT", "B"])
            elif st.samus_x > tx + 2:
                btns.extend(["LEFT", "B"])
            hold(session, 1, *btns, reason=f"{label}_catch")
        else:
            tx = 104 if caught == 0 else 108
            hold(
                session,
                1,
                "RIGHT" if st.samus_x < tx else ("LEFT" if st.samus_x > tx + 2 else ""),
                reason=f"{label}_wait_drops",
            )
    return int(session.state.health) - e0


_C_RB = chord("R+B")
_C_RBX = chord("R+B+X")


def _record_acts(session: ControllerSession, fn) -> list:
    """Capture clean SNES-12 action arrays emitted by ``fn()`` through ``session.step``."""
    rec: list = []
    orig_step = session.step

    def _wrapped(action, reason=""):
        rec.append(action)
        return orig_step(action, reason)

    session.step = _wrapped  # type: ignore[method-assign]
    try:
        fn()
    finally:
        session.step = orig_step  # type: ignore[method-assign]
    return rec


def _play_in_aa41(session: ControllerSession, *, label: str) -> SuperMetroidState:
    """Fast 0xA7DE -> 0xAA41 entry to respawn Business Center E5+E4 Sovas."""
    hj_cap = block_addr(16, 1392, 16)
    here = (int(session.state.samus_x), int(session.state.samus_y))
    return play_door_leg(
        session,
        (
            BeamSpec(
                room=ROOM_BUSINESS,
                guide=(here, (18, 1419)),
                chords=with_pumps(("-", "L", "L+B", "L+X", "L+B+X", "L+A", "L+B+A", "L+B+A+X")),
                goal="door",
                goal_x=(0, 38),
                goal_y=(1376, 1432),
                chunk=2,
                width=180,
                per_cell=20,
                tube=105.0,
                speed_weight=16.0,
                energy_weight=10.0,
                max_damage=16,
                max_frames=72,
                jobs=6,
                **cap_open(hj_cap),
            ),
        ),
        ROOM_HJ_SHAFT,
        label=f"{label}_in",
        keep=6,
    )


def _flush_right_door_aa41(session: ControllerSession, *, label: str) -> None:
    """Clamp Samus flush against 0xAA41's right door cap (exact hardware fixed point)."""
    prev_x = -1
    for _ in range(45):
        st = session.state
        if st.vertical_direction == 0 and st.samus_x >= 474 and st.samus_x == prev_x:
            break
        prev_x = int(st.samus_x)
        hold(session, 1, "RIGHT", "B", reason=f"{label}_flush")
    for _ in range(6):
        st = session.state
        if st.vertical_direction == 0 and st.velocity_x == 0 and st.momentum_x == 0:
            break
        hold(session, 1, reason=f"{label}_zero")


def _exit_from_flush_aa41(session: ControllerSession, *, label: str) -> SuperMetroidState:
    """From flush against 0xAA41 right door cap, shoot point-blank and enter 0xA7DE."""
    hold(session, 2, "RIGHT", "B", "X", reason=f"{label}_open")
    for f in range(45):
        st = session.state
        if int(st.room_id) == ROOM_BUSINESS or int(st.game_state) != 8:
            break
        hold(session, 1, "RIGHT", "B", *(("X",) if f in (16, 32) else ()), reason=f"{label}_enter")
    return wait_ordinary_room(session, ROOM_BUSINESS, settle_frames=240, label=f"{label}_arr")


def _exit_from_flush_fast(env) -> bool:
    """Rollout-only fast replay of :func:`_exit_from_flush_aa41`."""
    for a in (_C_RBX, _C_RBX):
        env.em.set_button_mask(a, 0)
        env.em.step()
    for f in range(45):
        env.data.update_ram()
        ram = env.data.memory.blocks[0x7E0000]
        rm = int(ram[0x079B]) | (int(ram[0x079C]) << 8)
        gs = int(ram[0x0998]) | (int(ram[0x0999]) << 8)
        if rm == ROOM_BUSINESS or gs != 8:
            break
        env.em.set_button_mask(_C_RBX if f in (16, 32) else _C_RB, 0)
        env.em.step()
    for _ in range(240):
        env.data.update_ram()
        ram = env.data.memory.blocks[0x7E0000]
        rm = int(ram[0x079B]) | (int(ram[0x079C]) << 8)
        gs = int(ram[0x0998]) | (int(ram[0x0999]) << 8)
        dt = int(ram[0x0797]) | (int(ram[0x0798]) << 8)
        if rm == ROOM_BUSINESS and gs == 8 and dt == 0:
            return True
        env.em.set_button_mask(_C_IDLE, 0)
        env.em.step()
    return False


def _trim_at_door_start(acts: list, env, snap_before: bytes) -> list:
    """Trim recorded room-exit buttons at the first door-transition frame."""
    env.em.set_state(snap_before)
    out = []
    for a in acts:
        env.em.set_button_mask(a, 0)
        env.em.step()
        out.append(a)
        env.data.update_ram()
        ram = env.data.memory.blocks[0x7E0000]
        gs = int(ram[0x0998]) | (int(ram[0x0999]) << 8)
        if gs != 8:
            break
    return out


def _bounce_hj_uturn(session: ControllerSession, *, label: str = "sn_hj") -> SuperMetroidState:
    """Fastest 0xA7DE -> 0xAA41 -> 0xA7DE U-turn to respawn E5+E4."""
    _play_in_aa41(session, label=label)
    _flush_right_door_aa41(session, label=label)
    return _exit_from_flush_aa41(session, label=label)


def play_sn_business_to_warehouse(session: ControllerSession) -> SuperMetroidState:
    """R47: Business Center -> Warehouse Entrance (0xA7DE -> 0xA6A1).

    Builds HP monotonically via 0-ammo dual E5+E4 (+20E) <-> 0xAA41 flush-door
    golden-tape cycles (read-only ``w``-frame RNG lookahead against a growing
    bank of up to 4 clean recorded tapes) until E >= 184, straight-climbs
    Business Center with Hi-Jump (-49 HP), rides the Warehouse elevator UP, and
    steps past the -82 HP elevator heat tick at wh+106 with E >= 50/299.
    """
    label = "sn_rbo_business_to_warehouse"
    require_room(session, ROOM_BUSINESS, label)
    if session.state.selected_item != 0:
        hold(session, 1, "Y", reason=f"{label}_beam")

    env = session.env
    target_pre_climb = 184

    # c0: initial harvest + flush-door U-turn to establish canonical 0xA7DE landing pose.
    e0 = int(session.state.health)
    _harvest_dual_e5_e4_beam(session, exit_x=135, label=f"{label}_c0")
    _play_in_aa41(session, label=f"{label}_c0")
    _flush_right_door_aa41(session, label=f"{label}_c0")
    _exit_from_flush_aa41(session, label=f"{label}_c0")
    print(f"[{label}] c0: E {e0} -> {session.state.health} xy=({session.state.samus_x},{session.state.samus_y})", flush=True)

    # c1: record the first canonical (gold_h, gold_i_pre) tape from the post-flush pose.
    gold_bank: list[tuple[list, list]] = []

    def _record_fresh_cycle(tag: str) -> bool:
        """Run one guaranteed dual harvest + optional climb break, or return to flush & bank tape."""
        e_start = int(session.state.health)
        gh = _record_acts(session, lambda: _harvest_dual_e5_e4_beam(session, exit_x=135, label=f"{label}_{tag}"))
        e_mid = int(session.state.health)
        if e_mid >= target_pre_climb:
            print(f"[{label}] {tag} reached pre-climb E={e_mid}/{session.state.max_health}", flush=True)
            return True
        snap_pre_i = env.em.get_state()
        gi_full = _record_acts(session, lambda: _play_in_aa41(session, label=f"{label}_{tag}"))
        with rollout_env(session) as (renv, _):
            gi_pre = _trim_at_door_start(gi_full, renv, snap_pre_i)
        _flush_right_door_aa41(session, label=f"{label}_{tag}")
        if e_mid - e_start >= 18 and len(gold_bank) < 4:
            gold_bank.append((gh, gi_pre))
        print(
            f"[{label}] {tag} banked (n={len(gold_bank)}): E {e_start}->{e_mid}->{session.state.health} "
            f"(gh={len(gh)}f gi={len(gi_pre)}f)",
            flush=True,
        )
        return False

    reached = _record_fresh_cycle("c1")
    for cyc in range(2, 55):
        if reached:
            break
        e_in = int(session.state.health)
        chosen: tuple[int, int, int] | None = None  # (w, bank_idx, eh)
        with rollout_env(session) as (renv, snap_flush):
            for w in range(16):
                want_eh = e_in + (15 if w <= 7 else 14)
                for idx, (gh, _) in enumerate(gold_bank):
                    renv.em.set_state(snap_flush)
                    for _ in range(w):
                        renv.em.set_button_mask(_C_IDLE, 0)
                        renv.em.step()
                    if not _exit_from_flush_fast(renv):
                        continue
                    for a in gh:
                        renv.em.set_button_mask(a, 0)
                        renv.em.step()
                    renv.data.update_ram()
                    ram = renv.data.memory.blocks[0x7E0000]
                    eh = int(ram[0x09C2]) | (int(ram[0x09C3]) << 8)
                    hp5 = int(ram[0x0F8C + 5 * 0x40]) | (int(ram[0x0F8D + 5 * 0x40]) << 8)
                    hp4 = int(ram[0x0F8C + 4 * 0x40]) | (int(ram[0x0F8D + 4 * 0x40]) << 8)
                    if hp5 == 0 and hp4 == 0 and eh >= want_eh:
                        chosen = (w, idx, eh)
                        break
                if chosen is not None:
                    break

        if chosen is None:
            _exit_from_flush_aa41(session, label=f"{label}_c{cyc}_fb")
            reached = _record_fresh_cycle(f"c{cyc}_fb")
            continue

        best_w, best_idx, _ = chosen
        gh, gi_pre = gold_bank[best_idx]
        if best_w:
            hold(session, best_w, reason=f"{label}_c{cyc}_w")
        _exit_from_flush_aa41(session, label=f"{label}_c{cyc}")
        e_start_h = int(session.state.health)
        for a in gh:
            session.step(a, f"{label}_c{cyc}_h")
        e_end_h = int(session.state.health)
        if e_end_h >= target_pre_climb:
            print(
                f"[{label}] c{cyc} TARGET HIT! w={best_w} t{best_idx} "
                f"E {e_in}->{e_start_h}->{e_end_h}/{session.state.max_health}",
                flush=True,
            )
            reached = True
            break
        for a in gi_pre:
            session.step(a, f"{label}_c{cyc}_i")
        wait_ordinary_room(session, ROOM_HJ_SHAFT, settle_frames=240, label=f"{label}_c{cyc}_ia")
        _flush_right_door_aa41(session, label=f"{label}_c{cyc}")
        print(
            f"[{label}] c{cyc:2d}: w={best_w:2d} t{best_idx} "
            f"E {e_in:3d}->{e_start_h:3d}->{e_end_h:3d}->{session.state.health:3d} "
            f"(net={int(session.state.health) - e_in:+d})",
            flush=True,
        )

    if int(session.state.health) < 165:
        raise RuntimeError(
            f"{label}: insufficient pre-climb energy E={session.state.health} < 165"
        )

    # Straight 2-leg Hi-Jump climb from bottom platforms to elevator pad (128, 683).
    here = (int(session.state.samus_x), int(session.state.samus_y))
    play_beam(
        session,
        BeamSpec(
            room=ROOM_BUSINESS,
            guide=(here, (152, 1291), (115, 1227), (205, 1147), (120, 1067), (124, 987), (185, 907)),
            chords=_SN_MOVE_CHORDS,
            goal="region",
            goal_x=(155, 224),
            goal_y=(896, 916),
            goal_grounded=True,
            chunk=3,
            width=260,
            per_cell=26,
            tube=120.0,
            max_drop=96,
            miss_cost=25.0,
            footing_quota=0.25,
            speed_weight=14.0,
            energy_weight=12.0,
            max_damage=42,
            max_frames=210,
            jobs=6,
        ),
        label=f"{label}_climb_mid",
    )
    here = (int(session.state.samus_x), int(session.state.samus_y))
    play_beam(
        session,
        BeamSpec(
            room=ROOM_BUSINESS,
            guide=(here, (132, 843), (92, 779), (128, 683)),
            chords=_SN_MOVE_CHORDS,
            goal="region",
            goal_x=(122, 134),
            goal_y=(678, 688),
            goal_grounded=True,
            chunk=2,
            width=260,
            per_cell=26,
            tube=115.0,
            max_drop=96,
            miss_cost=30.0,
            footing_quota=0.25,
            speed_weight=14.0,
            energy_weight=12.0,
            max_damage=35,
            max_frames=160,
            jobs=6,
        ),
        label=f"{label}_climb_top",
    )

    hold(session, 2, reason=f"{label}_pad_settle")
    for f in range(600):
        st = hold(session, 1, *(("UP",) if f % 4 < 2 else ()), reason=f"{label}_elev_up")
        if int(st.room_id) == ROOM_WAREHOUSE:
            break
    else:
        raise TimeoutError(f"{label}: Business Center elevator UP did not enter Warehouse")

    wait_ordinary_room(session, ROOM_WAREHOUSE, settle_frames=360, label=f"{label}_wh_arr")
    # Step left off the elevator pad past the -82 HP elevator heat tick (~wh+106).
    for _ in range(140):
        st = hold(session, 1, "LEFT", "B", reason=f"{label}_wh_rise")
        if int(st.samus_x) < 126 or int(st.health) <= 0:
            break
    if int(session.state.health) < 15:
        raise RuntimeError(f"{label}: arrived at Warehouse top too low: {session.state}")
    return session.state


def play_sn_warehouse_to_east(session: ControllerSession) -> SuperMetroidState:
    """R48: Warehouse Entrance -> East Tunnel (0xA6A1 -> 0xCF80) fast left exit."""
    label = "sn_rbo_warehouse_to_east"
    require_room(session, ROOM_WAREHOUSE, label)
    if session.state.selected_item != 0:
        hold(session, 1, "LEFT", "B", "Y", reason=f"{label}_beam")
    wh_cap = block_addr(16, 112, read_wram_u16(session.env, 0x07A5))
    here = (int(session.state.samus_x), int(session.state.samus_y))
    return play_door_leg(
        session,
        (
            BeamSpec(
                room=ROOM_WAREHOUSE,
                guide=(here, (70, 139), (18, 139)),
                chords=with_pumps(("-", "L", "L+B", "L+X", "L+B+X", "L+A", "L+B+A", "L+B+A+X")),
                goal="door",
                goal_x=(0, 38),
                goal_y=(96, 168),
                chunk=2,
                width=140,
                per_cell=18,
                tube=72.0,
                speed_weight=14.0,
                energy_weight=6.0,
                max_damage=16,
                max_frames=120,
                jobs=6,
                **cap_open(wh_cap),
            ),
        ),
        ROOM_EAST_TUNNEL,
        label=label,
        keep=4,
    )


def play_sn_east_to_glass(session: ControllerSession) -> SuperMetroidState:
    """R49: East Tunnel -> Glass Tunnel (0xCF80 -> 0xCEFB) fast arm-pump left."""
    return _fast_left_corridor(
        session,
        ROOM_EAST_TUNNEL,
        ROOM_GLASS,
        label="sn_rbo_east_to_glass",
    )


def _fast_left_corridor(
    session: ControllerSession,
    from_room: int,
    to_room: int,
    *,
    label: str,
) -> SuperMetroidState:
    """Fast arm-pump left sprint + early beam door exit across a flat 1-screen corridor."""
    require_room(session, from_room, label)
    if session.state.selected_item != 0:
        hold(session, 1, "LEFT", "B", "Y", reason=f"{label}_beam")
    for f in range(180):
        st = session.state
        if int(st.room_id) == to_room or int(st.game_state) != 8:
            return wait_ordinary_room(session, to_room, settle_frames=240, label=label)
        if int(st.pose) in (11, 12, 29, 30, 31, 39, 40, 41, 42, 49, 50, 65):
            hold(session, 1, "UP", "LEFT", reason=f"{label}_stand")
            continue
        shoot = (f in (0, 1, 8, 9, 16, 17)) or (int(st.samus_x) <= 148 and (f % 6 == 0))
        pump = (not shoot) and (f % 2 == 0)
        hold(
            session,
            1,
            "LEFT",
            "B",
            *(("X",) if shoot else ()),
            *(("L",) if pump else ()),
            reason=f"{label}_run",
        )
    raise TimeoutError(f"{label}: left corridor did not reach 0x{to_room:04X}: {session.state}")


def play_sn_glass_to_west(session: ControllerSession) -> SuperMetroidState:
    """R50: Glass Tunnel -> West Tunnel (0xCEFB -> 0xCF54) fast arm-pump left."""
    return _fast_left_corridor(
        session,
        ROOM_GLASS,
        ROOM_WEST_TUNNEL,
        label="sn_rbo_glass_to_west",
    )


def play_sn_west_to_below(session: ControllerSession) -> SuperMetroidState:
    """R51: West Tunnel -> Below Spazer (0xCF54 -> 0xA408) fast arm-pump left."""
    return _fast_left_corridor(
        session,
        ROOM_WEST_TUNNEL,
        ROOM_BELOW_SPAZER,
        label="sn_rbo_west_to_below",
    )


def play_sn_below_to_bat(session: ControllerSession) -> SuperMetroidState:
    """R52: Below Spazer -> Bat Room (0xA408 -> 0xA3DD) heat-safe Hi-Jump beam."""
    label = "sn_rbo_below_to_bat"
    require_room(session, ROOM_BELOW_SPAZER, label)
    if session.state.selected_item != 0:
        hold(session, 1, "LEFT", "B", "Y", reason=f"{label}_beam")
    env = session.env
    left_cap = block_addr(16, 384, read_wram_u16(env, 0x07A5))
    here = (int(session.state.samus_x), int(session.state.samus_y))
    return play_door_leg(
        session,
        (
            BeamSpec(
                room=ROOM_BELOW_SPAZER,
                guide=(here, (376, 427), (275, 395), (176, 427), (104, 427), (39, 395), (18, 395)),
                chords=with_pumps(("-", "L", "R", "L+B", "L+A", "L+B+A", "A", "L+X", "L+B+X", "L+A+X", "L+B+A+X")),
                goal="door",
                goal_x=(0, 38),
                goal_y=(352, 424),
                chunk=3,
                width=260,
                per_cell=26,
                tube=128.0,
                speed_weight=24.0,
                energy_weight=60.0,
                max_damage=12,
                max_frames=280,
                jobs=6,
                **cap_open(left_cap),
            ),
        ),
        ROOM_BAT,
        label=label,
        keep=6,
    )


def play_sn_bat_to_red(session: ControllerSession) -> SuperMetroidState:
    """R53: Bat Room -> Red Tower bottom (0xA3DD -> 0xA253) with Skree snipe + Hi-Jump beam."""
    label = "sn_rbo_bat_to_red"
    require_room(session, ROOM_BAT, label)
    if session.state.selected_item != 0:
        hold(session, 1, "LEFT", "B", "Y", reason=f"{label}_beam")
    env = session.env
    # If E < 15, snipe Skree #0 at (328, 60) with aim-up-left (R) for a +20E drop on the jump arc.
    if int(session.state.health) < 15 and read_wram_u16(env, 0x0F8C) > 0:
        for _ in range(30):
            if session.state.vertical_direction == 0 and session.state.samus_y >= 152 and session.state.samus_x <= 450:
                break
            hold(session, 1, "LEFT", reason=f"{label}_land_snipe")
        hold(session, 2, "LEFT", "R", reason=f"{label}_aim_skree")
        hold(session, 2, "LEFT", "R", "X", reason=f"{label}_snipe_skree")
        # Catch the +20E drop from Skree #0 (x=328, y=60) so E jumps 7 -> 25+!
        here = (int(session.state.samus_x), int(session.state.samus_y))
        play_beam(
            session,
            BeamSpec(
                room=ROOM_BAT,
                guide=(here, (368, 120), (328, 80)),
                chords=("-", "L", "R", "L+B", "L+A", "L+B+A", "A", "L+r+X", "U+X", "L+X"),
                goal="region",
                goal_x=(220, 380),
                goal_y=(40, 180),
                goal_grounded=False,
                goal_words=((0x09C2, 16, 1),),
                chunk=2,
                width=200,
                per_cell=22,
                tube=160.0,
                speed_weight=8.0,
                energy_weight=25.0,
                max_damage=max(4, int(session.state.health) - 2),
                max_frames=140,
                jobs=6,
                watch=((0x09C2, 16), (0x0F8C + 0x40, 15)),
                reward=((0x09C2, 16, 1, 500.0),),
            ),
            label=f"{label}_catch",
        )
    left_cap = block_addr(16, 112, read_wram_u16(env, 0x07A5))
    here = (int(session.state.samus_x), int(session.state.samus_y))
    return play_door_leg(
        session,
        (
            BeamSpec(
                room=ROOM_BAT,
                guide=(here, (min(int(here[0]), 255), 139), (165, 115), (80, 155), (18, 139)),
                chords=with_pumps(("-", "L", "R", "L+B", "L+A", "L+B+A", "A", "L+X", "L+B+X", "L+A+X", "L+B+A+X")),
                goal="door",
                goal_x=(0, 38),
                goal_y=(80, 168),
                chunk=3,
                width=220,
                per_cell=22,
                tube=140.0,
                speed_weight=20.0,
                energy_weight=25.0,
                max_damage=max(12, int(session.state.health) - 4),
                max_frames=240,
                jobs=6,
                **cap_open(left_cap),
            ),
        ),
        ROOM_RED_TOWER,
        label=label,
        keep=6,
    )


def play_sn_red_bottom_to_sloaters(session: ControllerSession) -> SuperMetroidState:
    """R54: Red Tower bottom -> Sloaters Energy Recharge (0xA253 -> 0xA618)."""
    label = "sn_rbo_red_bottom_to_sloaters"
    require_room(session, ROOM_RED_TOWER, label)
    if session.state.selected_item != 0:
        hold(session, 1, "LEFT", "B", "Y", reason=f"{label}_beam")
    for f in range(180):
        st = session.state
        if int(st.room_id) == ROOM_SLOATERS_REFILL or int(st.game_state) != 8:
            return wait_ordinary_room(session, ROOM_SLOATERS_REFILL, settle_frames=240, label=label)
        shoot = int(st.samus_x) <= 148 and (f % 6 == 0)
        pump = int(st.samus_x) > 148 and (f % 2 == 0)
        hold(
            session,
            1,
            "LEFT",
            "B",
            *(("X",) if shoot else ()),
            *(("L",) if pump else ()),
            reason=f"{label}_sprint",
        )
    raise TimeoutError(f"{label}: failed to enter Sloaters Energy Recharge: {session.state}")


# =============================================================================
# Act 3A Batch 1 (R56-R63): Red Tower -> Alpha PB (+5PB +5M) -> GHZ
# =============================================================================


def _stand_if_low(session: ControllerSession, *, label: str) -> None:
    """Unmorph / stand from crouch or morph poses cleanly."""
    low = (11, 12, 29, 30, 31, 39, 40, 41, 42, 49, 50, 55, 56, 61, 62, 65, 121, 122)
    for f in range(30):
        if int(session.state.pose) not in low:
            return
        hold(session, 1, *(("UP",) if f % 2 == 0 else ()), reason=f"{label}_stand")


def _open_left_pb_door_and_enter(
    session: ControllerSession,
    *,
    from_room: int,
    to_room: int,
    cap_row: int,
    cap_col: int = 1,
    label: str,
) -> SuperMetroidState:
    """Open a left-side yellow PB (or already-open blue) door and sprint through."""
    env = session.env
    if read_room_tile_type(env, cap_row, cap_col) != 0:
        # Step close to left door (x <= 56) before laying PB.
        for _ in range(40):
            if int(session.state.samus_x) <= 56:
                break
            hold(session, 1, "LEFT", "B", reason=f"{label}_to_pb_door")
        fast_select_weapon(session, 3, label=f"{label}_sel_pb")
        morph_pose_confirmed(session, label=f"{label}_pb_morph")
        pb0 = int(session.state.power_bombs)
        for f in range(20):
            if int(session.state.power_bombs) < pb0:
                break
            hold(session, 1, *(("X",) if f % 2 == 0 else ()), reason=f"{label}_lay_pb")
        if int(session.state.power_bombs) >= pb0:
            raise RuntimeError(f"{label}: failed to lay Power Bomb: {session.state}")
        for _ in range(200):
            if read_room_tile_type(env, cap_row, cap_col) == 0:
                break
            hold(session, 1, reason=f"{label}_pb_wait")
        _stand_if_low(session, label=label)
        ensure_beam_ready(session, label=label)
    for f in range(140):
        st = session.state
        if int(st.room_id) == to_room or int(st.game_state) != 8 or st.door_transition:
            return wait_ordinary_room(session, to_room, settle_frames=260, label=label)
        shoot = read_room_tile_type(env, cap_row, cap_col) != 0 and (f % 6 == 0)
        hold(session, 1, "LEFT", "B", *(("X",) if shoot else ()), reason=f"{label}_enter")
    raise TimeoutError(f"{label}: left door to 0x{to_room:04X} missed: {session.state}")


def play_sn_red_bottom_to_hellway(session: ControllerSession) -> SuperMetroidState:
    """R56: Red Tower bottom (from Sloaters) -> Hellway (0xA253 -> 0xA2F7) iceless Hi-Jump wall-jump climb."""
    from super_metroid.routes.rooms.red_tower.beam_climb import (
        PRKD_DOOR_LEG,
        PRKD_LEDGE_LEGS,
        PRKD_SHAFT_LEG,
        _BLOCK_WORDS,
        _CHORDS,
        _HATCH,
        _PAST_LEDGE_RIPPER,
        _fire_up,
        _flying,
        _look_ahead,
        _word,
    )

    label = "sn_rbo_red_bottom_to_hellway"
    require_room(session, ROOM_RED_TOWER, label)
    ensure_beam_ready(session, label=label)

    # Leg 1A: Wall-jump straight up the RIGHT wall (x~214..228, closest to r119 c8..10 at x=128..176).
    here = (int(session.state.samus_x), int(session.state.samus_y))
    play_beam(
        session,
        BeamSpec(
            room=ROOM_RED_TOWER,
            guide=(here, (145, 2443), (214, 2340), (214, 2190), (228, 2060), (214, 1960), (152, 1900), (148, 1840)),
            chords=_CHORDS,
            goal="region",
            goal_x=(90, 200),
            goal_y=(1790, 1880),
            chunk=3,
            width=180,
            per_cell=20,
            tube=128.0,
            max_drop=112,
            miss_cost=25.0,
            footing_quota=0.25,
            speed_weight=10.0,
            energy_weight=10.0,
            max_damage=45,
            max_frames=360,
            jobs=6,
        ),
        label=f"{label}_1a",
    )

    # Leg 1B: Break r104/r102 c9..10 2x2 shot blocks and climb c7..8 chimney to r90 (y<=1470).
    blk_102, blk_104, blk_99 = _BLOCK_WORDS[0], _BLOCK_WORDS[1], _BLOCK_WORDS[2]
    here = (int(session.state.samus_x), int(session.state.samus_y))
    play_beam(
        session,
        BeamSpec(
            room=ROOM_RED_TOWER,
            guide=(here, (96, 1770), (120, 1715), (156, 1680), (156, 1615), (128, 1550), (128, 1460)),
            chords=_CHORDS,
            goal="region",
            goal_x=(60, 160),
            goal_y=(1400, 1500),
            chunk=3,
            width=200,
            per_cell=22,
            tube=110.0,
            max_drop=80,
            miss_cost=30.0,
            footing_quota=0.25,
            speed_weight=8.0,
            energy_weight=10.0,
            max_damage=45,
            max_frames=420,
            jobs=6,
            watch=((blk_102, 0x1000), (blk_104, 0x1000), (blk_99, 0x1000)),
            reward=(
                (blk_104, 0x1000, 0, 140.0),
                (blk_102, 0x1000, 0, 180.0),
                (blk_99, 0x1000, 0, 40.0),
            ),
        ),
        label=f"{label}_1b",
    )

    # Leg 1C: Climb r90 -> r74 east gap (x~210) -> Noob Bridge level (y<=1170) -> ledge (113, 587).
    here = (int(session.state.samus_x), int(session.state.samus_y))
    play_beam(
        session,
        BeamSpec(
            room=ROOM_RED_TOWER,
            guide=(here, (64, 1410), (120, 1320), (210, 1230), (210, 1150), (150, 1080), (160, 950), (130, 830)),
            chords=_CHORDS,
            goal="region",
            goal_x=(60, 220),
            goal_y=(760, 880),
            chunk=3,
            width=200,
            per_cell=22,
            tube=120.0,
            max_drop=96,
            miss_cost=30.0,
            footing_quota=0.25,
            speed_weight=10.0,
            energy_weight=10.0,
            max_damage=45,
            max_frames=420,
            jobs=6,
        ),
        label=f"{label}_1c",
    )
    here = (int(session.state.samus_x), int(session.state.samus_y))
    play_beam(
        session,
        replace(
            PRKD_LEDGE_LEGS[1],
            guide=(here,) + PRKD_LEDGE_LEGS[1].guide[1:],
            width=200,
            per_cell=22,
            max_drop=80,
            max_damage=40,
            energy_weight=10.0,
            jobs=6,
        ),
        label=f"{label}_ledge",
    )

    # Leg 2: Ledge shot up to break the top hatch (10, 7) + wall-jump straight into the top room.
    env = session.env
    ledge = env.em.get_state()
    shaft_spec = replace(
        PRKD_SHAFT_LEG,
        width=260,
        per_cell=26,
        max_drop=64,
        max_damage=40,
        energy_weight=10.0,
        jobs=6,
        rom_path=getattr(env, "rom_path", None),
    )
    plan = None
    for wait in range(0, 61, 2):
        env.em.set_state(ledge)
        shot = _fire_up(env, wait)
        if shot is None:
            continue
        fired = env.em.get_state()
        for _ in range(_PAST_LEDGE_RIPPER):
            _look_ahead(env, _C_IDLE)
        if not _flying(env):
            continue
        hits = beam_search(fired, shaft_spec, keep=1)
        if hits:
            plan = (wait, [*shot, *hits[0].actions])
            break
    env.em.set_state(ledge)
    env.data.update_ram()
    if plan is None:
        raise TimeoutError(f"{label}: no ledge shot reached top hatch from {session.state}")
    for act in plan[1]:
        session.step(act, f"{label}_shaft")
    if _word(env, _HATCH) // 0x1000 or session.state.samus_y > shaft_spec.goal_y[1]:
        raise RuntimeError(f"{label}: top hatch climb desync: {session.state}")

    here = (int(session.state.samus_x), int(session.state.samus_y))
    play_beam(
        session,
        replace(
            PRKD_DOOR_LEG,
            guide=(here,) + PRKD_DOOR_LEG.guide[1:],
            max_damage=30,
            energy_weight=10.0,
            jobs=6,
        ),
        label=f"{label}_door",
    )
    return wait_ordinary_room(session, ROOM_HELLWAY, settle_frames=280, label=label)


def play_sn_hellway_east(session: ControllerSession) -> SuperMetroidState:
    """R57: Hellway -> Caterpillar (0xA2F7 -> 0xA322) heat-safe crossing."""
    from super_metroid.routes.rooms.hellway import _HELLWAY_EAST_SAFE

    label = "sn_rbo_hellway_east"
    require_room(session, ROOM_HELLWAY, label)
    ensure_beam_ready(session, label=label)
    here = (int(session.state.samus_x), int(session.state.samus_y))
    spec = replace(
        _HELLWAY_EAST_SAFE,
        guide=(here,) + _HELLWAY_EAST_SAFE.guide[1:],
        chunk=3,
        width=200,
        per_cell=22,
        tube=120.0,
        speed_weight=12.0,
        no_damage=False,
        max_damage=45,
        energy_weight=8.0,
        max_frames=420,
        jobs=6,
    )
    return play_door_leg(session, (spec,), ROOM_CATERPILLAR, label=label, keep=4, settle_frames=260)


def play_sn_caterpillar_to_alpha_pb(session: ControllerSession) -> SuperMetroidState:
    """R58: Caterpillar -> Alpha Power Bomb Room (0xA322 -> 0xA3AE, 1 Super)."""
    from super_metroid.routes.rooms.red_tower.caterpillar_to_alpha_pb import (
        _CATERPILLAR_DESCENT,
        _SHAFT_BLOCKS,
    )

    label = "sn_rbo_caterpillar_to_alpha_pb"
    require_room(session, ROOM_CATERPILLAR, label)
    ensure_beam_ready(session, label=label)
    st0 = session.state
    spec = replace(
        _CATERPILLAR_DESCENT,
        guide=((st0.samus_x, st0.samus_y),) + _CATERPILLAR_DESCENT.guide[1:],
        chords=_CATERPILLAR_DESCENT.chords + ("R+B/R+B+l", "L+B/L+B+l", "R+l+X", "L+l+X"),
        chunk=4,
        width=140,
        per_cell=16,
        tube=88.0,
        speed_weight=6.0,
        max_frames=340,
        extra_frames=4,
        no_damage=False,
        max_damage=30,
        energy_weight=12.0,
        moonfall=True,
        jobs=6,
        watch=tuple((a, 0x1000) for a in _SHAFT_BLOCKS),
        reward=(
            (_SHAFT_BLOCKS[0], 0x1000, 0, 40.0),
            (_SHAFT_BLOCKS[1], 0x1000, 0, 80.0),
            (_SHAFT_BLOCKS[2], 0x1000, 0, 120.0),
        ),
    )
    play_beam(session, spec, label=f"{label}_drop")

    # Spend 1 Super on the bottom-left green door (1, 118) and enter 0xA3AE.
    fast_select_weapon(session, 2, label=f"{label}_super")
    s0 = int(session.state.super_missiles)
    for f in range(36):
        if int(session.state.super_missiles) < s0:
            break
        hold(session, 1, "LEFT", "B", *(("X",) if f % 2 == 0 else ()), reason=f"{label}_shot")
    if int(session.state.super_missiles) >= s0 and read_room_tile_type(session.env, 118, 1) != 0:
        raise RuntimeError(f"{label}: failed to fire Super at Alpha PB green door: {session.state}")
    for _ in range(120):
        st = session.state
        if int(st.room_id) == ROOM_ALPHA_PB or int(st.game_state) != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_ALPHA_PB, settle_frames=260, label=label)
        hold(session, 1, "LEFT", "B", reason=f"{label}_enter")
    raise TimeoutError(f"{label}: never settled in Alpha PB 0xA3AE: {session.state}")


def play_sn_alpha_pb_and_missile(session: ControllerSession) -> SuperMetroidState:
    """R59: Alpha PB Room (0xA3AE -> 0xA322): collect Alpha PB (+5PB) + hidden Missile (+5M)."""
    from super_metroid.routes.rooms.red_tower.alpha_pb import _ALPHA_PB_PICKUP
    from super_metroid.routes.rooms.wrecked_ship.alpha_pb_escape import (
        _ALPHA_PB_RETURN_0DMG_GUIDE,
        _ALPHA_PB_RETURN_CHORDS,
        _ALPHA_PB_RETURN_DOOR_WORD,
    )

    label = "sn_rbo_alpha_pb_and_missile"
    require_room(session, ROOM_ALPHA_PB, label)
    ensure_beam_ready(session, label=label)
    pb_max0 = int(session.state.max_power_bombs)
    m_max0 = int(session.state.max_missiles)

    # 1. Collect Alpha PB (+5 PB) at Chozo (20, 9).
    here = (int(session.state.samus_x), int(session.state.samus_y))
    play_beam(
        session,
        replace(
            _ALPHA_PB_PICKUP,
            guide=(here,) + _ALPHA_PB_PICKUP.guide[1:],
            no_damage=False,
            max_damage=24,
            energy_weight=15.0,
            width=180,
            per_cell=24,
            jobs=6,
        ),
        label=f"{label}_pb",
    )
    if int(session.state.max_power_bombs) <= pb_max0:
        raise RuntimeError(f"{label}: Alpha PB not collected: {session.state}")
    wait_sn_message(session, label=f"{label}_pb_msg")

    # 2. Lay 1 Power Bomb right next to Chozo to blast open c15..c17 (PB+shot wall),
    #    then walk straight left to the hidden Missile Pack at (2, 8) (x~40, y~128)!
    fast_select_weapon(session, 3, label=f"{label}_sel_pb")
    morph_pose_confirmed(session, label=f"{label}_pb_morph")
    pb_cur = int(session.state.power_bombs)
    for f in range(20):
        if int(session.state.power_bombs) < pb_cur:
            break
        hold(session, 1, *(("X",) if f % 2 == 0 else ()), reason=f"{label}_lay_pb")
    env = session.env
    for _ in range(180):
        if read_room_tile_type(env, 11, 15) == 0:
            break
        hold(session, 1, reason=f"{label}_wait_wall")
    _stand_if_low(session, label=label)
    ensure_beam_ready(session, label=label)
    # Walk/jump left over Chozo and through open c15..17 straight into Missile (2, 8) at (40, 139)!
    here = (int(session.state.samus_x), int(session.state.samus_y))
    play_beam(
        session,
        BeamSpec(
            room=ROOM_ALPHA_PB,
            guide=(here, (300, 123), (240, 140), (140, 171), (40, 139)),
            chords=("-", "L", "R", "L+B", "R+B", "A", "L+A", "L+B+A", "L+X", "X"),
            goal="missiles",
            goal_items=m_max0 + 5,
            goal_x=(20, 75),
            goal_y=(105, 185),
            chunk=4,
            width=140,
            per_cell=16,
            tube=120.0,
            speed_weight=12.0,
            energy_weight=12.0,
            max_damage=24,
            max_frames=240,
            jobs=6,
        ),
        label=f"{label}_msl",
    )
    if int(session.state.max_missiles) <= m_max0:
        raise RuntimeError(f"{label}: Alpha PB hidden Missile not collected: {session.state}")
    wait_sn_message(session, label=f"{label}_msl_msg")

    # 3. Return east out of the hidden alcove to Chozo area (x~340), then cross east to Caterpillar (0xA322).
    _stand_if_low(session, label=label)
    ensure_beam_ready(session, label=label)
    here = (int(session.state.samus_x), int(session.state.samus_y))
    play_beam(
        session,
        BeamSpec(
            room=ROOM_ALPHA_PB,
            guide=(here, (140, 171), (250, 160), (310, 123), (355, 171)),
            chords=("-", "L", "R", "R+B", "A", "R+A", "R+B+A", "R+X", "X"),
            goal="region",
            goal_x=(325, 395),
            goal_y=(130, 185),
            goal_grounded=True,
            chunk=4,
            width=140,
            per_cell=16,
            tube=120.0,
            speed_weight=12.0,
            energy_weight=12.0,
            max_damage=24,
            max_frames=200,
            jobs=6,
        ),
        label=f"{label}_out_alcove",
    )
    here = (int(session.state.samus_x), int(session.state.samus_y))
    return play_door_leg(
        session,
        (
            BeamSpec(
                room=ROOM_ALPHA_PB,
                guide=(here,) + _ALPHA_PB_RETURN_0DMG_GUIDE[1:],
                chords=_ALPHA_PB_RETURN_CHORDS,
                goal="door",
                goal_x=(720, 768),
                goal_y=(100, 168),
                chunk=4,
                width=160,
                per_cell=18,
                tube=120.0,
                speed_weight=12.0,
                energy_weight=15.0,
                max_damage=55,
                max_frames=400,
                jobs=6,
                watch=((_ALPHA_PB_RETURN_DOOR_WORD, 0x1000),),
                reward=(
                    (_ALPHA_PB_RETURN_DOOR_WORD, 0x1000, 8, 60.0),
                    (_ALPHA_PB_RETURN_DOOR_WORD, 0x1000, 0, 140.0),
                ),
            ),
        ),
        ROOM_CATERPILLAR,
        label=f"{label}_exit",
        keep=4,
        settle_frames=260,
    )


# =============================================================================
# Act 3A Batch 2 (R60+): Caterpillar elevator -> Crateria loop (Gunship refill,
# Gauntlet E-Tank) -> Green Brinstar. The GHZ blue gate cannot be opened from
# the east (switch faces west, no gate glitch with Missiles/Beam found), so
# Big Pink is reached from the west via Green Brinstar instead.
# =============================================================================

ROOM_RED_BRINSTAR_ELEVATOR = 0x962A
ROOM_CRATERIA_KIHUNTER = 0x948C
ROOM_CRATERIA_TUBE = 0x95D4
ROOM_LANDING_SITE = 0x91F8
ROOM_GAUNTLET_ENTRANCE = 0x92B3
ROOM_GAUNTLET_ETANK = 0x965B
ROOM_GREEN_PIRATES = 0x99BD


def _heat_ok(spec: BeamSpec, max_damage: int) -> BeamSpec:
    """HELL heat drains every frame: PRKD no_damage specs must allow heat damage."""
    return replace(spec, no_damage=False, max_damage=max_damage, energy_weight=10.0, jobs=6)


def play_sn_caterpillar_to_red_elevator(session: ControllerSession) -> SuperMetroidState:
    """R60: Caterpillar bottom -> Red Brinstar Elevator (0xA322 -> 0x962A) + ledge Cacatac Super."""
    from super_metroid.combat.enemies.scan import list_enemies
    from super_metroid.routes.rooms.wrecked_ship.alpha_pb_escape import (
        _CACATAC,
        _CATERPILLAR_CHORDS_UPPER,
        _CATERPILLAR_GUIDE_UPPER,
        _CATERPILLAR_SHOOT_CHORDS,
        _CHARGE,
        _ELEVATOR_PROPERTIES,
        _ELEVATOR_STATUS,
        _FRAME,
        _SHOTS,
        _SUPERS,
        _caterpillar_climb_legs,
    )

    label = "sn_rbo_caterpillar_to_red_elevator"
    require_room(session, ROOM_CATERPILLAR, label)
    ensure_beam_ready(session, label=label)
    lower, upper = _caterpillar_climb_legs()
    here = (int(session.state.samus_x), int(session.state.samus_y))
    play_climb(
        session,
        (_heat_ok(replace(lower, guide=(here,) + lower.guide[1:], width=220, per_cell=24, smooth=False), 40),),
        label=f"{label}_lower",
    )
    # +1 Super from the row-80 ledge Cacatac (E >= 50 -> Super drop 254/255).
    st = session.state
    supers0 = int(st.super_missiles)
    ledge = [e for e in list_enemies(session) if e.enemy_id == _CACATAC and 1200 <= e.y <= 1320]
    if ledge and supers0 < int(st.max_super_missiles) and st.health >= 55:
        hp = 0x0F8C + 0x40 * ledge[0].slot
        take = BeamSpec(
            room=ROOM_CATERPILLAR,
            guide=((st.samus_x, st.samus_y), (108, 1380), (112, 1300), (168, 1270), (168, 1220), (186, 1152)),
            chords=_CATERPILLAR_SHOOT_CHORDS,
            goal="region",
            goal_x=(30, 225),
            goal_y=(1000, 1340),
            goal_words=((_SUPERS, 1, supers0 + 1),),
            chunk=3,
            width=220,
            per_cell=24,
            tube=92.0,
            speed_weight=6.0,
            max_frames=420,
            extra_frames=8,
            max_damage=40,
            energy_weight=10.0,
            jobs=6,
            watch=((_CHARGE, 8), (hp, 10), *_SHOTS, (_FRAME, 6)),
            reward=((hp, 20, 2, 20.0), (hp, 20, 1, 40.0), (hp, 1, 0, 60.0), (_SUPERS, 1, supers0 + 1, 150.0)),
        )
        try:
            play_climb(session, (take,), label=f"{label}_super")
        except TimeoutError as exc:
            print(f"[{label}] ledge Super skipped ({str(exc)[:80]})", flush=True)
    ensure_beam_ready(session, label=label)
    here = (int(session.state.samus_x), int(session.state.samus_y))
    rest = tuple(p for p in _CATERPILLAR_GUIDE_UPPER if p[1] < here[1]) or _CATERPILLAR_GUIDE_UPPER[-1:]
    play_climb(
        session,
        (
            _heat_ok(
                replace(
                    upper,
                    guide=(here,) + rest,
                    chords=with_pumps(_CATERPILLAR_CHORDS_UPPER),
                    width=240,
                    per_cell=26,
                    tube=110.0,
                    smooth=False,
                    max_drop=48,
                ),
                45,
            ),
        ),
        label=f"{label}_upper",
    )
    for _ in range(750):
        st = session.state
        if int(st.room_id) == ROOM_RED_BRINSTAR_ELEVATOR:
            if st.game_state == 8 and not st.door_transition:
                return st
            hold(session, 1, reason=f"{label}_elev_settle")
            continue
        elev_prop = read_wram_u16(session.env, _ELEVATOR_PROPERTIES)
        elev_stat = read_wram_u16(session.env, _ELEVATOR_STATUS)
        if st.game_state in (9, 11) or st.pose == 155 or elev_stat != 0:
            hold(session, 1, reason=f"{label}_elev_ride")
        elif elev_prop == 1 and 121 <= st.samus_x <= 135 and st.velocity_x == 0 and st.momentum_x == 0:
            hold(session, 1, "UP", reason=f"{label}_elev_board")
        elif st.samus_x < 123:
            hold(session, 1, "RIGHT", reason=f"{label}_elev_r")
        elif st.samus_x > 133:
            hold(session, 1, "LEFT", reason=f"{label}_elev_l")
        else:
            hold(session, 1, "L", reason=f"{label}_elev_brake")
    raise TimeoutError(f"{label}: Caterpillar elevator ride timed out: {session.state}")


def play_sn_red_elevator_to_kihunter(session: ControllerSession) -> SuperMetroidState:
    """R61: Red Brinstar Elevator -> Crateria Kihunter (0x962A -> 0x948C), mid-air PB on yellow ceiling door."""
    from super_metroid.routes.rooms.wrecked_ship.alpha_pb_escape import (
        _ELEVATOR_CONTROL_Y,
        _ELEVATOR_DOOR_CAP,
        _ELEVATOR_EXIT_CHORDS,
        _ELEVATOR_EXIT_GUIDE,
        _POWER_BOMB_FUSE,
        _POWER_BOMB_RADIUS,
    )

    label = "sn_rbo_red_elevator_to_kihunter"
    require_room(session, ROOM_RED_BRINSTAR_ELEVATOR, label)
    for _ in range(240):
        if session.state.samus_y <= _ELEVATOR_CONTROL_Y:
            break
        hold(session, 1, reason=f"{label}_ride")
    bombs = int(session.state.power_bombs)
    if bombs < 1:
        raise RuntimeError(f"{label}: yellow ceiling door needs one Power Bomb")
    hold(session, 8, "RIGHT", "A", reason=f"{label}_jump")
    for btn in (("DOWN",), ("DOWN",), (), ("DOWN",), ("DOWN",), ()):
        hold(session, 1, *btn, reason=f"{label}_morph")
    for _ in range(8):
        if session.state.selected_item == 3:
            break
        hold(session, 1, "SELECT", reason=f"{label}_sel")
        hold(session, 1, reason=f"{label}_sel")
    for _ in range(4):
        hold(session, 2, "X", reason=f"{label}_lay")
        if int(session.state.power_bombs) < bombs:
            break
        hold(session, 2, reason=f"{label}_lay")
    if int(session.state.power_bombs) >= bombs:
        raise RuntimeError(f"{label}: Power Bomb was not laid: {session.state}")
    play_beam(
        session,
        BeamSpec(
            room=ROOM_RED_BRINSTAR_ELEVATOR,
            guide=_ELEVATOR_EXIT_GUIDE,
            chords=_ELEVATOR_EXIT_CHORDS,
            goal="door",
            goal_x=(90, 166),
            goal_y=(0, 60),
            chunk=2,
            width=360,
            per_cell=40,
            tube=120.0,
            speed_weight=4.0,
            max_damage=24,
            energy_weight=10.0,
            max_frames=280,
            extra_frames=9,
            jobs=6,
            watch=((_POWER_BOMB_RADIUS, 0x800), (_ELEVATOR_DOOR_CAP, 0x1000), (_POWER_BOMB_FUSE, 8)),
            reward=((_ELEVATOR_DOOR_CAP, 0x1000, 0, 60.0), (_ELEVATOR_DOOR_CAP, 0x1000, 8, 30.0)),
        ),
        label=label,
    )
    hold(session, 4, "UP", reason=f"{label}_door")
    st = wait_ordinary_room(session, ROOM_CRATERIA_KIHUNTER, settle_frames=300, label=label)
    if session.state.selected_item != 0:
        hold(session, 1, "Y", reason=f"{label}_beam")
    return st


def play_sn_kihunter_to_tube(session: ControllerSession) -> SuperMetroidState:
    """R62: Crateria Kihunter (0x948C -> 0x95D4): shaft climb through floor shot blocks, dash west."""
    from super_metroid.routes.rooms.wrecked_ship.moat import (
        _CLIMB_CHORDS,
        _CLIMB_GUIDE,
        _KIHUNTER_FLOOR_SHOTS,
    )

    label = "sn_rbo_kihunter_to_tube"
    require_room(session, ROOM_CRATERIA_KIHUNTER, label)
    ensure_beam_ready(session, label=label)
    here = (int(session.state.samus_x), int(session.state.samus_y))
    play_beam(
        session,
        BeamSpec(
            room=ROOM_CRATERIA_KIHUNTER,
            guide=(here,) + _CLIMB_GUIDE[1:-2] + ((386, 215), (370, 180)),
            chords=_CLIMB_CHORDS,
            goal="region",
            goal_x=(300, 460),
            goal_y=(120, 196),
            goal_grounded=True,
            chunk=3,
            width=220,
            per_cell=24,
            tube=90.0,
            speed_weight=8.0,
            max_frames=600,
            extra_frames=6,
            max_damage=30,
            energy_weight=10.0,
            max_drop=48,
            miss_cost=40.0,
            footing_quota=0.25,
            jobs=6,
            watch=tuple((word, 0x1000) for word in _KIHUNTER_FLOOR_SHOTS),
            reward=tuple((word, 0x1000, 0, 60.0) for word in _KIHUNTER_FLOOR_SHOTS),
        ),
        label=f"{label}_climb",
    )
    west_cap = _tile_addr(6, 1, 48)
    here = (int(session.state.samus_x), int(session.state.samus_y))
    return play_door_leg(
        session,
        (
            BeamSpec(
                room=ROOM_CRATERIA_KIHUNTER,
                guide=(here, (300, 175), (220, 171), (150, 160), (80, 145), (18, 139)),
                chords=with_pumps(("-", "L", "R", "L+B", "L+A", "L+B+A", "A", "L+X", "L+B+X", "L+A+X", "X", "U+X")),
                goal="door",
                goal_x=(0, 38),
                goal_y=(96, 160),
                chunk=3,
                width=200,
                per_cell=22,
                tube=110.0,
                speed_weight=12.0,
                max_frames=300,
                max_damage=40,
                energy_weight=12.0,
                jobs=6,
                watch=((west_cap, 0x1000),),
                reward=((west_cap, 0x1000, 8, 60.0), (west_cap, 0x1000, 0, 140.0)),
            ),
        ),
        ROOM_CRATERIA_TUBE,
        label=f"{label}_west",
        keep=4,
        settle_frames=260,
    )


def play_sn_tube_to_landing(session: ControllerSession) -> SuperMetroidState:
    """R63: Crateria Tube -> Landing Site (0x95D4 -> 0x91F8) fast arm-pump left."""
    return _fast_left_corridor(
        session,
        ROOM_CRATERIA_TUBE,
        ROOM_LANDING_SITE,
        label="sn_rbo_tube_to_landing",
    )


def _gunship_refill(session: ControllerSession, *, label: str) -> None:
    """Dock on the Gunship hatch (Samus on (1140..1164, 1080..1094)), decline save, wait full refill."""
    _stand_if_low(session, label=label)
    docked = False
    for f in range(60):
        st = session.state
        if read_wram_u16(session.env, 0x0A42) != 0xE695:
            docked = True
            break
        if int(st.pose) in (29, 30, 31, 39, 40, 49, 50, 55, 56, 65):
            hold(session, 1, "UP", reason=f"{label}_stand")
        elif st.samus_x > 1154:
            hold(session, 1, "LEFT", reason=f"{label}_center_l")
        elif st.samus_x < 1150:
            hold(session, 1, "RIGHT", reason=f"{label}_center_r")
        else:
            hold(session, 1, *(("DOWN",) if f % 3 == 0 else ()), reason=f"{label}_dock")
    if not docked:
        raise RuntimeError(f"{label}: Gunship refill did not dock at {session.state}")
    for _ in range(240):
        if session.state.samus_y >= 1136:
            break
        hold(session, 1, reason=f"{label}_lower")
    hold(session, 20, reason=f"{label}_prompt_wait")
    hold(session, 2, "RIGHT", reason=f"{label}_save_no")
    hold(session, 8, reason=f"{label}_save_no_settle")
    hold(session, 2, "A", reason=f"{label}_save_confirm_no")
    refilled = False
    for tick in range(700):
        st = session.state
        if (
            st.health >= st.max_health
            and st.missiles >= st.max_missiles
            and st.super_missiles >= st.max_super_missiles
            and st.power_bombs >= st.max_power_bombs
        ):
            refilled = True
        if refilled and read_wram_u16(session.env, 0x0A42) == 0xE695:
            break
        if refilled and tick % 8 in (0, 1):
            hold(session, 1, "B", reason=f"{label}_dismiss")
        else:
            hold(session, 1, reason=f"{label}_refilling")
    else:
        raise RuntimeError(f"{label}: Gunship refill did not finish: {session.state}")


def play_sn_landing_refill_to_gauntlet(session: ControllerSession) -> SuperMetroidState:
    """R64: Landing Site (from Crateria Tube) -> PB tunnel -> Gunship full refill -> Hi-Jump cliff -> 1 PB -> Gauntlet."""
    from super_metroid.routes.controller_common import place_power_bomb

    label = "sn_rbo_landing_refill"
    require_room(session, ROOM_LANDING_SITE, label)
    env = session.env
    tunnel = (74, 110)
    # 1. Run left to the bomb-block tunnel (r74..76 c106..117) and blow it open with 1 PB.
    if read_room_tile_type(env, *tunnel) != 0:
        for _ in range(160):
            if int(session.state.samus_x) <= 1960:
                break
            hold(session, 1, "LEFT", "B", reason=f"{label}_to_tunnel")
        place_power_bomb(session, label=f"{label}_pb", cancel_beam=True)
        for _ in range(220):
            if read_room_tile_type(env, *tunnel) == 0 and read_room_tile_type(env, 74, 107) == 0:
                break
            hold(session, 1, reason=f"{label}_pb_wait")
        _stand_if_low(session, label=label)
    ensure_beam_ready(session, label=label)
    # 2. Dash west through the tunnel onto the Gunship hatch and take a full refill (E/M/S/PB).
    here = (int(session.state.samus_x), int(session.state.samus_y))
    play_beam(
        session,
        BeamSpec(
            room=ROOM_LANDING_SITE,
            guide=(here, (1800, 1215), (1600, 1215), (1400, 1215), (1260, 1150), (1200, 1095), (1152, 1088)),
            chords=("-", "L", "R", "L+B", "L+A", "L+B+A", "A", "R+A", "D", "U"),
            goal_x=(1140, 1164),
            goal_y=(1080, 1094),
            goal_grounded=True,
            chunk=4,
            width=160,
            per_cell=18,
            tube=110.0,
            speed_weight=10.0,
            max_frames=420,
            max_damage=24,
            energy_weight=8.0,
            jobs=6,
        ),
        label=f"{label}_to_ship",
    )
    _gunship_refill(session, label=label)
    # 3. Run left off the ship to the cliff face (x~670), Hi-Jump wall-jump straight up to Obstacle A ledge (r41, y=635)!
    for _ in range(180):
        st = session.state
        if int(st.samus_x) <= 710 and int(st.samus_y) >= 1170 and st.vertical_direction == 0:
            break
        hold(session, 1, "LEFT", "B", reason=f"{label}_to_cliff")
    here = (int(session.state.samus_x), int(session.state.samus_y))
    play_beam(
        session,
        BeamSpec(
            room=ROOM_LANDING_SITE,
            guide=(
                here, (680, 1080), (680, 960), (665, 840),
                (640, 740), (630, 645), (620, 635),
            ),
            chords=("-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "L+B+A", "R+B+A"),
            goal="region",
            goal_x=(612, 648),
            goal_y=(600, 650),
            goal_grounded=False,
            chunk=3,
            width=220,
            per_cell=24,
            tube=120.0,
            max_drop=96,
            miss_cost=25.0,
            footing_quota=0.25,
            speed_weight=10.0,
            energy_weight=10.0,
            max_damage=30,
            max_frames=360,
            jobs=6,
        ),
        label=f"{label}_cliff",
    )
    # Immediately morph mid-air at (625, 635) and lay 1 PB so the blast centers on Obstacle A (c30..38)!
    place_power_bomb(session, label=f"{label}_pb_a", cancel_beam=True)
    for _ in range(210):
        if read_room_tile_type(env, 40, 30) == 0 and read_room_tile_type(env, 39, 38) == 0:
            break
        hold(session, 1, reason=f"{label}_wait_a")
    _stand_if_low(session, label=label)
    ensure_beam_ready(session, label=label)
    # 4. Hop back up the cliff lip (if dropped to y~803) into the open cave (580, 635) and sprint into 0x92B3!
    gaunt_cap = _tile_addr(38, 1, 144)
    here = (int(session.state.samus_x), int(session.state.samus_y))
    return play_door_leg(
        session,
        (
            BeamSpec(
                room=ROOM_LANDING_SITE,
                guide=(here, (645, 720), (590, 635), (420, 635), (220, 635), (18, 635)),
                chords=with_pumps(("-", "L", "R", "L+B", "R+B", "L+A", "R+A", "L+B+A", "R+B+A", "A", "L+X", "L+B+X", "L+A+X", "X")),
                goal="door",
                goal_x=(0, 42),
                goal_y=(590, 675),
                chunk=3,
                width=220,
                per_cell=24,
                tube=140.0,
                max_drop=96,
                miss_cost=20.0,
                footing_quota=0.25,
                speed_weight=12.0,
                energy_weight=10.0,
                max_damage=30,
                max_frames=340,
                jobs=6,
                watch=((gaunt_cap, 0x1000),),
                reward=((gaunt_cap, 0x1000, 8, 60.0), (gaunt_cap, 0x1000, 0, 140.0)),
            ),
        ),
        ROOM_GAUNTLET_ENTRANCE,
        label=f"{label}_enter",
        keep=4,
        settle_frames=260,
    )


def _bomb_wall_left(session: ControllerSession, row: int, end_col: int, *, label: str) -> None:
    """Morph against a bomb block wall on the left and clear tiles leftwards through ``end_col``."""
    env = session.env
    morph_pose_confirmed(session, label=f"{label}_morph")
    for _ in range(8):
        if read_room_tile_type(env, row, end_col) == 0:
            break
        # Roll left against the bomb wall.
        for _ in range(70):
            st = session.state
            c_left = max(0, (int(st.samus_x) - 9) // 16)
            if read_room_tile_type(env, row, c_left) in (0xF, 0x5, 0xD):
                break
            if int(st.samus_x) <= end_col * 16 + 8:
                break
            hold(session, 1, "LEFT", reason=f"{label}_push")
        if read_room_tile_type(env, row, end_col) == 0:
            break
        bx = int(session.state.samus_x)
        target_col = max(0, (bx - 9) // 16)
        hold(session, 1, "LEFT", "X", reason=f"{label}_bomb")
        for t in range(1, 78):
            if read_room_tile_type(env, row, target_col) == 0:
                break
            if t < 44:
                hold(session, 1, *(("RIGHT",) if int(session.state.samus_x) < bx + 18 else ()), reason=f"{label}_fuse")
            else:
                hold(session, 1, "LEFT", reason=f"{label}_ret")


def play_sn_gauntlet_entrance(session: ControllerSession) -> SuperMetroidState:
    """R65: Gauntlet Entrance (0x92B3 -> 0x965B) using 2 PBs + 2 regular bombs on floor wall c39..42."""
    from super_metroid.routes.controller_common import place_power_bomb

    label = "sn_rbo_gauntlet_entrance"
    require_room(session, ROOM_GAUNTLET_ENTRANCE, label)
    env = session.env
    ensure_beam_ready(session, label=label)

    # 1. Drop under wall 1 (c66..69 is open at r10..12) to c62 (x~1000, y=187) and lay PB #1
    #    to clear both wall 2 (c60..61) and wall 3 (c50..51) + nearby Atomics.
    here = (int(session.state.samus_x), int(session.state.samus_y))
    play_beam(
        session,
        BeamSpec(
            room=ROOM_GAUNTLET_ENTRANCE,
            guide=(here, (1140, 175), (1070, 187), (1002, 187)),
            chords=("-", "L", "R", "L+B", "L+A", "L+B+A", "A"),
            goal_x=(990, 1020),
            goal_y=(170, 195),
            goal_grounded=True,
            chunk=3,
            width=120,
            per_cell=16,
            tube=80.0,
            speed_weight=10.0,
            energy_weight=12.0,
            max_damage=24,
            max_frames=180,
            jobs=6,
        ),
        label=f"{label}_s1",
    )
    place_power_bomb(session, label=f"{label}_pb1", cancel_beam=True)
    for _ in range(210):
        if read_room_tile_type(env, 7, 60) == 0 and read_room_tile_type(env, 7, 50) == 0:
            break
        hold(session, 1, reason=f"{label}_wait_pb1")
    _stand_if_low(session, label=label)
    ensure_beam_ready(session, label=label)

    # 2. Cross over c60..61 and c50..51 to c43 (x~700, y=187) in front of 4-tile bomb wall c39..42.
    here = (int(session.state.samus_x), int(session.state.samus_y))
    play_beam(
        session,
        BeamSpec(
            room=ROOM_GAUNTLET_ENTRANCE,
            guide=(here, (968, 123), (880, 175), (812, 139), (740, 187), (702, 187)),
            chords=("-", "L", "R", "L+B", "L+A", "L+B+A", "A", "L+X", "L+B+X"),
            goal_x=(692, 725),
            goal_y=(170, 195),
            goal_grounded=True,
            chunk=3,
            width=140,
            per_cell=16,
            tube=96.0,
            speed_weight=10.0,
            energy_weight=15.0,
            max_damage=28,
            max_frames=240,
            jobs=6,
        ),
        label=f"{label}_s2",
    )

    # 3. Clear floor bomb wall c39..42 (r10..11) with 2 regular Bombs (saves a PB!).
    _bomb_wall_left(session, 11, 39, label=f"{label}_w4")
    for _ in range(110):
        if int(session.state.samus_x) <= 584:
            break
        hold(session, 1, "LEFT", reason=f"{label}_roll_w4")
    _stand_if_low(session, label=label)
    ensure_beam_ready(session, label=label)

    # 4. Run west to c28 (hug c27 wall, x~444, y=187) and lay PB #2 to clear c26..27, c19..20 (and maybe c12..13).
    here = (int(session.state.samus_x), int(session.state.samus_y))
    s3_spec = BeamSpec(
        room=ROOM_GAUNTLET_ENTRANCE,
        guide=(here, (520, 187), (446, 187)),
        chords=("-", "L", "R", "L+B", "L+A", "L+B+A", "A", "L+X"),
        goal_x=(438, 456),
        goal_y=(170, 195),
        goal_grounded=True,
        chunk=3,
        width=120,
        per_cell=16,
        tube=80.0,
        speed_weight=10.0,
        energy_weight=15.0,
        max_damage=24,
        max_frames=160,
        jobs=6,
    )
    try:
        play_beam(session, s3_spec, label=f"{label}_s3")
    except TimeoutError:
        play_beam(
            session,
            replace(s3_spec, width=180, tube=120.0, max_damage=80, max_frames=240),
            label=f"{label}_s3_fb",
        )
    for _ in range(20):
        if int(session.state.samus_x) <= 443:
            break
        hold(session, 1, "LEFT", reason=f"{label}_hug_c27")
    place_power_bomb(session, label=f"{label}_pb2", cancel_beam=True)
    for _ in range(210):
        if read_room_tile_type(env, 8, 26) == 0 and read_room_tile_type(env, 8, 19) == 0 and read_room_tile_type(env, 8, 12) == 0:
            break
        hold(session, 1, reason=f"{label}_wait_pb2")
    _stand_if_low(session, label=label)
    ensure_beam_ready(session, label=label)
    if read_room_tile_type(env, 8, 12) != 0:
        print(f"[{label}] c12 wall survived PB2, clearing with 1-bomb jump at c14", flush=True)
        here = (int(session.state.samus_x), int(session.state.samus_y))
        play_beam(
            session,
            BeamSpec(
                room=ROOM_GAUNTLET_ENTRANCE,
                guide=(here, (424, 139), (360, 170), (312, 139), (260, 175), (234, 171)),
                chords=("-", "L", "R", "L+B", "L+A", "L+B+A", "A", "L+X"),
                goal_x=(224, 246),
                goal_y=(150, 190),
                goal_grounded=True,
                chunk=3,
                width=140,
                per_cell=16,
                tube=96.0,
                speed_weight=10.0,
                energy_weight=15.0,
                max_damage=35,
                max_frames=200,
                jobs=6,
            ),
            label=f"{label}_to_c14",
        )
        morph_pose_confirmed(session, label=f"{label}_c14_morph")
        for _ in range(25):
            if int(session.state.samus_x) <= 232:
                break
            hold(session, 1, "LEFT", reason=f"{label}_c14_hug")
        for _attempt in range(3):
            if read_room_tile_type(env, 8, 12) == 0:
                break
            hold(session, 1, "LEFT", "X", reason=f"{label}_c14_b1")
            b2_laid = False
            for t in range(110):
                if read_room_tile_type(env, 8, 12) == 0:
                    break
                st = session.state
                if not b2_laid and t >= 45 and int(st.samus_y) <= 165:
                    hold(session, 1, "LEFT", "X", reason=f"{label}_c14_b2")
                    b2_laid = True
                else:
                    hold(session, 1, "LEFT", reason=f"{label}_c14_wait")
        _stand_if_low(session, label=label)
        ensure_beam_ready(session, label=label)

    # 5. Sprint west over cleared walls to the west blue door (c01, r06..09) -> 0x965B!
    west_cap = _tile_addr(6, 1, 80)
    here = (int(session.state.samus_x), int(session.state.samus_y))
    exit_guide = tuple(p for p in ((424, 139), (360, 160), (312, 139), (256, 160), (200, 139), (120, 155), (24, 139)) if p[0] < here[0] - 8)
    return play_door_leg(
        session,
        (
            BeamSpec(
                room=ROOM_GAUNTLET_ENTRANCE,
                guide=(here,) + exit_guide,
                chords=with_pumps(("-", "L", "R", "L+B", "L+A", "L+B+A", "A", "L+X", "L+B+X", "L+A+X", "X")),
                goal="door",
                goal_x=(0, 44),
                goal_y=(96, 165),
                chunk=3,
                width=160,
                per_cell=18,
                tube=110.0,
                speed_weight=12.0,
                energy_weight=15.0,
                max_damage=30,
                max_frames=260,
                jobs=6,
                watch=((west_cap, 0x1000),),
                reward=((west_cap, 0x1000, 8, 60.0), (west_cap, 0x1000, 0, 140.0)),
            ),
        ),
        ROOM_GAUNTLET_ETANK,
        label=f"{label}_exit",
        keep=4,
        settle_frames=260,
    )


def _bomb_jump_wall_left(session: ControllerSession, check_row: int, check_col: int, hug_x: int, *, label: str) -> None:
    """Morph against a raised 2-tile bomb wall on the left (1 tile above floor) and clear it with a 1-bomb jump."""
    env = session.env
    morph_pose_confirmed(session, label=f"{label}_morph")
    for _ in range(30):
        if int(session.state.samus_x) <= hug_x:
            break
        hold(session, 1, "LEFT", reason=f"{label}_hug")
    for _attempt in range(5):
        if read_room_tile_type(env, check_row, check_col) == 0:
            break
        y0 = int(session.state.samus_y)
        hold(session, 1, "LEFT", "X", reason=f"{label}_b1")
        b2_laid = False
        for t in range(115):
            if read_room_tile_type(env, check_row, check_col) == 0:
                break
            st = session.state
            if not b2_laid and t >= 42 and int(st.samus_y) <= y0 - 6:
                hold(session, 1, "LEFT", "X", reason=f"{label}_b2")
                b2_laid = True
            else:
                hold(session, 1, "LEFT", reason=f"{label}_wait")
    if read_room_tile_type(env, check_row, check_col) != 0:
        raise RuntimeError(f"{label}: bomb wall ({check_row},{check_col}) did not clear at {session.state}")


def play_sn_gauntlet_etank(session: ControllerSession, *, require_etank: bool = True) -> SuperMetroidState:
    """R66: Gauntlet Energy Tank Room (0x965B -> 0x99BD): E-Tank #3 (+100 max_E -> 399/399 HP) + west exit."""
    from super_metroid.routes.controller_common import place_power_bomb

    label = "sn_rbo_gauntlet_etank"
    require_room(session, ROOM_GAUNTLET_ETANK, label)
    env = session.env
    ensure_beam_ready(session, label=label)
    max_e0 = int(session.state.max_health)

    # 1. Walk straight left to Gauntlet E-Tank at (83, 8) (x=1336, y=139) -> 399/399 HP full heal!
    if require_etank:
        for _ in range(90):
            if int(session.state.max_health) > max_e0:
                break
            hold(session, 1, "LEFT", "B", reason=f"{label}_to_etank")
        if int(session.state.max_health) <= max_e0:
            raise RuntimeError(f"{label}: Gauntlet E-Tank not collected: {session.state}")
        wait_sn_message(session, label=f"{label}_msg")
    else:
        for _ in range(90):
            if int(session.state.samus_x) <= 1342:
                break
            hold(session, 1, "LEFT", "B", reason=f"{label}_skip_etank")

    # 2. Drop onto r11 c86..87 (x=1384), bomb floor (F5), bomb c84 (F), roll west through r12 tunnel to c75 (x~1208).
    for _ in range(60):
        st = session.state
        if 1378 <= int(st.samus_x) <= 1400 and int(st.samus_y) >= 150 and st.vertical_direction == 0:
            break
        if int(st.samus_x) < 1384:
            hold(session, 1, "RIGHT", "B", reason=f"{label}_to_f5_r")
        else:
            hold(session, 1, "LEFT", reason=f"{label}_to_f5_l")
    morph_pose_confirmed(session, label=f"{label}_f5_morph")
    for _ in range(3):
        if int(session.state.samus_y) >= 186:
            break
        hold(session, 1, "X", reason=f"{label}_bomb_f5")
        for _ in range(70):
            if int(session.state.samus_y) >= 186:
                break
            hold(session, 1, reason=f"{label}_wait_f5")
    if int(session.state.samus_y) < 186:
        raise RuntimeError(f"{label}: failed to bomb through r11 c86..87 floor: {session.state}")
    # Break c84 r12 bomb block and roll west through the conveyor/tunnel to c75 (x <= 1218).
    _bomb_wall_left(session, 12, 84, label=f"{label}_c84")
    for _ in range(160):
        if int(session.state.samus_x) <= 1214:
            break
        hold(session, 1, "LEFT", reason=f"{label}_roll_tun")
    _stand_if_low(session, label=label)
    ensure_beam_ready(session, label=label)

    # 3. Climb shaft c74..77, shoot c73 r06..08 shot blocks, reach c59 (x~952) in front of wall c57..58.
    c73_word = _tile_addr(7, 73, 96)
    here = (int(session.state.samus_x), int(session.state.samus_y))
    play_beam(
        session,
        BeamSpec(
            room=ROOM_GAUNTLET_ETANK,
            guide=(here, (1220, 140), (1188, 123), (1120, 139), (1020, 123), (952, 155)),
            chords=("-", "L", "R", "L+B", "R+B", "L+A", "R+A", "L+B+A", "A", "L+X", "L+B+X", "L+A+X", "X"),
            goal_x=(944, 968),
            goal_y=(115, 168),
            goal_grounded=True,
            chunk=3,
            width=160,
            per_cell=18,
            tube=100.0,
            speed_weight=10.0,
            energy_weight=10.0,
            max_damage=35,
            max_frames=260,
            jobs=6,
            watch=((c73_word, 0x1000),),
            reward=((c73_word, 0x1000, 0, 140.0),),
        ),
        label=f"{label}_c73",
    )

    # 4. Clear the 3 two-tile bomb walls (c57..58, c48..49, c40..41) with fast 1-bomb jumps (saves PBs!).
    #    When revisiting (require_etank=False) with plenty of PBs, fall back to 1 PB if a bomb jump misses.
    def _clear_wall(row: int, col: int, stand_x: int, tag: str) -> None:
        try:
            _bomb_jump_wall_left(session, row, col, stand_x, label=f"{label}_{tag}")
        except RuntimeError:
            if require_etank:
                raise
            place_power_bomb(session, label=f"{label}_{tag}_pb", cancel_beam=True)
            for _ in range(210):
                if read_room_tile_type(env, row, col) == 0:
                    break
                hold(session, 1, reason=f"{label}_{tag}_pbw")
            _stand_if_low(session, label=label)
            ensure_beam_ready(session, label=label)

    gap_chords = ("-", "L", "R", "L+B", "L+A", "L+B+A", "A", "D", "D+L", "D+R", "D+A", "U", "U+L", "U+L+B")
    _clear_wall(8, 57, 948, "w1")
    here = (int(session.state.samus_x), int(session.state.samus_y))
    play_beam(
        session,
        BeamSpec(
            room=ROOM_GAUNTLET_ETANK,
            guide=(here, (920, 134), (860, 165), (806, 171)),
            chords=gap_chords,
            goal_x=(796, 822),
            goal_y=(155, 195),
            goal_grounded=True,
            chunk=3,
            width=160,
            per_cell=18,
            tube=96.0,
            speed_weight=10.0,
            energy_weight=10.0,
            max_damage=28,
            max_frames=180,
            jobs=6,
        ),
        label=f"{label}_to_w2",
    )
    _clear_wall(8, 48, 804, "w2")
    here = (int(session.state.samus_x), int(session.state.samus_y))
    play_beam(
        session,
        BeamSpec(
            room=ROOM_GAUNTLET_ETANK,
            guide=(here, (776, 150), (725, 165), (678, 171)),
            chords=gap_chords,
            goal_x=(668, 694),
            goal_y=(155, 195),
            goal_grounded=True,
            chunk=3,
            width=160,
            per_cell=18,
            tube=96.0,
            speed_weight=10.0,
            energy_weight=10.0,
            max_damage=28,
            max_frames=180,
            jobs=6,
        ),
        label=f"{label}_to_w3",
    )
    _clear_wall(8, 40, 676, "w3")

    # 5. Cross the spike-ceiling pits (c20..39) to c20 (x~328) and lay 1 PB to blow ALL 4 cols c16..19 + enemies!
    here = (int(session.state.samus_x), int(session.state.samus_y))
    play_beam(
        session,
        BeamSpec(
            room=ROOM_GAUNTLET_ETANK,
            guide=(here, (648, 150), (590, 155), (500, 155), (410, 155), (336, 187)),
            chords=gap_chords,
            goal_x=(322, 360),
            goal_y=(140, 205),
            goal_grounded=True,
            chunk=3,
            width=160,
            per_cell=18,
            tube=100.0,
            speed_weight=10.0,
            energy_weight=15.0,
            max_damage=60,
            max_frames=240,
            jobs=6,
        ),
        label=f"{label}_to_w4",
    )
    place_power_bomb(session, label=f"{label}_pb_w4", cancel_beam=True)
    for _ in range(210):
        if read_room_tile_type(env, 8, 16) == 0 and read_room_tile_type(env, 8, 18) == 0:
            break
        hold(session, 1, reason=f"{label}_wait_pb_w4")
    _stand_if_low(session, label=label)
    ensure_beam_ready(session, label=label)

    # 6. Hop out of pit over cleared c16..19 and sprint through west blue door (c01, r06..09) -> 0x99BD!
    west_cap = _tile_addr(6, 1, 96)
    here = (int(session.state.samus_x), int(session.state.samus_y))
    return play_door_leg(
        session,
        (
            BeamSpec(
                room=ROOM_GAUNTLET_ETANK,
                guide=(here, (300, 139), (240, 139), (140, 139), (22, 139)),
                chords=with_pumps(("-", "L", "R", "L+B", "L+A", "L+B+A", "A", "L+X", "L+B+X", "L+A+X", "X")),
                goal="door",
                goal_x=(0, 44),
                goal_y=(96, 165),
                chunk=3,
                width=160,
                per_cell=18,
                tube=110.0,
                speed_weight=12.0,
                energy_weight=15.0,
                max_damage=45,
                max_frames=240,
                jobs=6,
                watch=((west_cap, 0x1000),),
                reward=((west_cap, 0x1000, 8, 60.0), (west_cap, 0x1000, 0, 140.0)),
            ),
        ),
        ROOM_GREEN_PIRATES,
        label=f"{label}_exit",
        keep=4,
        settle_frames=260,
    )


ROOM_LOWER_MUSHROOMS = 0x9969
ROOM_GREEN_ELEVATOR = 0x9938
ROOM_GREEN_MAIN_SHAFT = 0x9AD9
ROOM_EARLY_SUPERS = 0x9BC8
ROOM_BRINSTAR_RESERVE = 0x9C07
ROOM_BEETOM = 0x9FE5


def play_sn_green_pirates_from_gauntlet(session: ControllerSession) -> SuperMetroidState:
    """R67: Green Pirates Shaft top (Gauntlet entry) -> Lower Mushrooms (0x99BD -> 0x9969)."""
    from super_metroid.routes.super_norfair_rbo.opening import play_sn_green_pirates

    label = "sn_rbo_green_pirates_gauntlet"
    require_room(session, ROOM_GREEN_PIRATES, label)
    ensure_beam_ready(session, label=label)
    env = session.env

    # 1. At entry (216, 139): face left, crouch-shoot r09 shot blocks (c9..10, c7..8, c5..6),
    #    morph and roll straight onto the r10 c6..9 crumble shaft (x~128), then unmorph in the shaft!
    hold(session, 2, "LEFT", reason=f"{label}_face_l")
    for _ in range(4):
        hold(session, 3, "DOWN", reason=f"{label}_crouch")
        hold(session, 2, "DOWN", "X", reason=f"{label}_cshot")
        hold(session, 7, "DOWN", reason=f"{label}_cwait")
    morph_pose_confirmed(session, label=f"{label}_morph_in")
    for _ in range(90):
        if int(session.state.samus_y) >= 170:
            break
        x = int(session.state.samus_x)
        hold(session, 1, *(("LEFT",) if x > 130 else (("RIGHT",) if x < 122 else ())), reason=f"{label}_roll_shaft")

    # 2. Descend upper Gauntlet chute (r10..r70) down to the Terminator door floor (y >= 1140).
    for f in range(950):
        st = session.state
        if int(st.samus_y) >= 1135:
            break
        x, y = int(st.samus_x), int(st.samus_y)
        if y < 540:
            # Fall through r10..29 crumble blocks and r33 gap (c07..08 = x 112..143).
            tx = 128
            btns = ["LEFT"] if x > tx + 4 else (["RIGHT"] if x < tx - 4 else [])
            if y >= 480 and is_morph(st.pose):
                btns.append("UP")
            hold(session, 1, *btns, reason=f"{label}_fall1")
        elif y < 608:
            # r37 has c07..08 solid -> steer to c06 (x=104) or c09 (x=152).
            tx = 104 if x <= 128 else 152
            btns = ["LEFT"] if x > tx + 3 else (["RIGHT"] if x < tx - 3 else [])
            hold(session, 1, *btns, reason=f"{label}_r37")
        elif y < 995:
            # Zigzag past single-tile ledges r41(c09), r45(c06), r49(c09), r53(c06), r57(c09) down to r62.
            if y < 672:
                tx = 124
            elif y < 736:
                tx = 136
            elif y < 800:
                tx = 124
            elif y < 864:
                tx = 136
            else:
                tx = 128
            btns = ["LEFT"] if x > tx + 4 else (["RIGHT"] if x < tx - 4 else [])
            if st.vertical_direction == 0 and y >= 960:
                if abs(x - 128) <= 8:
                    # Shoot down through r62 c07..08 shot block!
                    if read_room_tile_type(env, 62, 7) != 0:
                        hold(session, 1, "A", reason=f"{label}_r62_hop")
                        continue
            if y >= 940 and read_room_tile_type(env, 62, 7) != 0 and st.vertical_direction != 0 and f % 5 == 0:
                hold(session, 1, "DOWN", "X", reason=f"{label}_r62_shot")
                continue
            hold(session, 1, *btns, reason=f"{label}_mid")
        else:
            # r63..69: shoot down through r69 c09..10 shot blocks (or drop r69 c03..04 crumble at x=64).
            if y < 1070:
                tx = 152
            else:
                tx = 64
            if abs(x - 64) <= 10 and y >= 1075:
                hold(session, 1, reason=f"{label}_r69_crumble")
            elif x > tx + 4:
                hold(session, 1, "LEFT", "B", reason=f"{label}_r69_l")
            elif x < tx - 4:
                hold(session, 1, "RIGHT", "B", reason=f"{label}_r69_r")
            else:
                hold(session, 1, reason=f"{label}_r69_drop")
    if int(session.state.samus_y) < 1135:
        raise TimeoutError(f"{label}: failed to reach lower shaft: {session.state}")
    return play_sn_green_pirates(session)


def play_sn_main_shaft_to_early_supers_revisit(session: ControllerSession) -> SuperMetroidState:
    """R70: Green Brinstar Main Shaft elevator -> Early Supers (0x9AD9 -> 0x9BC8, door already blue!)."""
    label = "sn_rbo_main_shaft_to_early_supers_revisit"
    require_room(session, ROOM_GREEN_MAIN_SHAFT, label)
    ensure_beam_ready(session, label=label)

    # 1. Ride elevator down and step off right.
    for _ in range(520):
        st = session.state
        if int(st.samus_x) != 128:
            break
        hold(session, 1, *(("RIGHT", "B") if 650 <= int(st.samus_y) < 60000 else ()), reason=f"{label}_elev")

    # 2. Drop straight down to the Early Supers sill (y=1163, x>=180).
    for _ in range(260):
        st = session.state
        if int(st.samus_y) >= 1150 and st.vertical_direction == 0 and int(st.samus_x) >= 180:
            break
        x, y = int(st.samus_x), int(st.samus_y)
        if y < 690:
            hold(session, 1, "RIGHT", "B", reason=f"{label}_drop0")
        elif y < 915:
            hold(session, 1, *(("LEFT",) if x > 148 else (("RIGHT",) if x < 140 else ())), reason=f"{label}_drop1")
        elif y < 1090:
            hold(session, 1, *(("RIGHT", "B") if x < 168 else (("LEFT",) if x > 192 else ())), reason=f"{label}_drop2")
        else:
            hold(session, 1, "RIGHT", "B", reason=f"{label}_drop3")

    # 3. Shoot the already-unlocked blue door and dash into Early Supers (0x9BC8).
    for f in range(240):
        st = session.state
        if int(st.room_id) == ROOM_EARLY_SUPERS or int(st.game_state) != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_EARLY_SUPERS, settle_frames=260, label=label)
        hold(session, 1, "RIGHT", "B", *(("X",) if f % 6 == 0 else ()), reason=f"{label}_enter")
    raise TimeoutError(f"{label}: never settled in Early Supers 0x9BC8: {session.state}")


def play_sn_early_supers_to_reserve(session: ControllerSession) -> SuperMetroidState:
    """R71: Early Supers (0x9BC8 -> 0x9C07): Hi-Jump runway + mockball under 3 shutters + 5 Missiles red door."""
    from super_metroid.routes.skills.beam import chord

    label = "sn_rbo_early_supers_to_reserve"
    require_room(session, ROOM_EARLY_SUPERS, label)
    ensure_beam_ready(session, label=label)
    if int(session.state.missiles) < 5:
        raise RuntimeError(f"{label}: need >=5 Missiles for Reserve red door: {session.state}")

    # 1. Hop onto the r23 runway (x~84..96, y=347) cleanly with Hi-Jump.
    while session.state.vertical_direction != 0 or int(session.state.samus_y) < 420:
        hold(session, 1, "RIGHT", reason=f"{label}_floor")
    while int(session.state.samus_x) > 64:
        hold(session, 1, "LEFT", reason=f"{label}_align")
    hold(session, 16, "A", reason=f"{label}_hop")
    hold(session, 12, "RIGHT", "A", reason=f"{label}_hop_r")
    while session.state.vertical_direction != 0:
        hold(session, 1, "RIGHT", reason=f"{label}_land")
    while int(session.state.samus_x) > 84:
        hold(session, 1, "LEFT", reason=f"{label}_runway")
    hold(session, 2, "RIGHT", reason=f"{label}_face_r")

    # 2. Search clean Hi-Jump mockball parameters (run_f, jump_f, air_f) to roll under all 3 shutters!
    env = session.env
    snap = env.em.get_state()
    a_r, a_rp, a_ja, a_dn, a_ba, a_roll = (
        chord("R+B"), chord("R+B+l"), chord("R+B+A"),
        chord("B+A+D"), chord("B+A"), chord("R+B+A"),
    )
    best_seq: list | None = None
    for jump_f in (1, 2, 3, 4, 5):
        for run_f in range(32, 52, 2):
            for air_f in range(4, 18):
                env.em.set_state(snap)
                seq = []
                for t in range(run_f):
                    act = a_rp if t % 2 == 0 else a_r
                    env.em.set_button_mask(act, 0); env.em.step(); seq.append(act)
                for _ in range(jump_f):
                    env.em.set_button_mask(a_ja, 0); env.em.step(); seq.append(a_ja)
                for _ in range(air_f):
                    env.em.set_button_mask(a_r, 0); env.em.step(); seq.append(a_r)
                for act in (a_dn, a_ba, a_ba, a_dn):
                    env.em.set_button_mask(act, 0); env.em.step(); seq.append(act)
                ok = False
                for _ in range(110):
                    env.em.set_button_mask(a_roll, 0); env.em.step(); seq.append(a_roll)
                    env.data.update_ram()
                    sx = read_wram_u16(env, 0x0AF6)
                    sy = read_wram_u16(env, 0x0AFA)
                    if sy > 385:
                        break
                    if sx >= 675 and sy <= 375:
                        ok = True
                        break
                if ok:
                    best_seq = seq
                    break
            if best_seq is not None:
                break
        if best_seq is not None:
            break
    env.em.set_state(snap)
    env.data.update_ram()
    if best_seq is None:
        raise TimeoutError(f"{label}: Hi-Jump mockball failed to clear all 3 shutters from {session.state}")
    for act in best_seq:
        session.step(act, f"{label}_mockball")

    # 3. Roll/drop off c43 onto east door floor (x~714, y=395), stand up, fire 5 Missiles at red door -> 0x9C07!
    for _ in range(60):
        st = session.state
        if int(st.samus_x) >= 705 and int(st.samus_y) >= 380 and st.vertical_direction == 0:
            break
        hold(session, 1, "RIGHT", reason=f"{label}_drop_east")
    _stand_if_low(session, label=label)
    fast_select_weapon(session, 1, label=f"{label}_msl")
    m0 = int(session.state.missiles)
    for f in range(180):
        st = session.state
        if int(st.room_id) == ROOM_BRINSTAR_RESERVE or int(st.game_state) != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_BRINSTAR_RESERVE, settle_frames=260, label=label)
        spent = m0 - int(st.missiles)
        if spent < 5:
            hold(session, 1, "RIGHT", *(("X",) if f % 10 == 0 else ()), reason=f"{label}_shoot_red")
        else:
            hold(session, 1, "RIGHT", "B", *(("Y",) if st.selected_item != 0 else ()), reason=f"{label}_enter")
    raise TimeoutError(f"{label}: never settled in Brinstar Reserve 0x9C07: {session.state}")


def _bomb_wall_right(session: ControllerSession, row: int, end_col: int, *, label: str) -> None:
    """Morph against a bomb/shot block wall on the right and clear tiles rightwards through ``end_col``."""
    env = session.env
    morph_pose_confirmed(session, label=f"{label}_morph")
    for _ in range(10):
        if read_room_tile_type(env, row, end_col) == 0:
            break
        for _ in range(70):
            st = session.state
            c_right = min(127, (int(st.samus_x) + 9) // 16)
            if read_room_tile_type(env, row, c_right) in (0xF, 0x5, 0xD, 0xC):
                break
            if int(st.samus_x) >= end_col * 16 + 8:
                break
            hold(session, 1, "RIGHT", reason=f"{label}_push")
        if read_room_tile_type(env, row, end_col) == 0:
            break
        bx = int(session.state.samus_x)
        target_col = min(127, (bx + 9) // 16)
        hold(session, 1, "RIGHT", "X", reason=f"{label}_bomb")
        for t in range(1, 78):
            if read_room_tile_type(env, row, target_col) == 0:
                break
            if t < 44:
                hold(session, 1, *(("LEFT",) if int(session.state.samus_x) > bx - 18 else ()), reason=f"{label}_fuse")
            else:
                hold(session, 1, "RIGHT", reason=f"{label}_ret")


def play_sn_brinstar_reserve_and_missiles(session: ControllerSession) -> SuperMetroidState:
    """R72: Brinstar Reserve Tank Room (0x9C07 -> 0x9BC8): Reserve (+100R) + BOTH Missiles (+10M -> 30M)."""
    from super_metroid.ram import ADDR_MAX_RESERVE_HEALTH

    label = "sn_rbo_brinstar_reserve"
    require_room(session, ROOM_BRINSTAR_RESERVE, label)
    env = session.env
    ensure_beam_ready(session, label=label)
    res0 = int(session.state.max_reserve_health)
    m0 = int(session.state.max_missiles)

    # 1. Jump over pit c4..8, shoot (11,7) chozo/block, grab Brinstar Reserve (+100R -> 100/100R).
    here = (int(session.state.samus_x), int(session.state.samus_y))
    play_beam(
        session,
        BeamSpec(
            room=ROOM_BRINSTAR_RESERVE,
            guide=(here, (100, 115), (156, 139), (176, 123)),
            chords=("-", "R", "R+B", "R+A", "R+B+A", "A", "R+X", "R+B+X", "R+A+X", "X", "L"),
            goal="region",
            goal_x=(140, 200),
            goal_y=(95, 155),
            goal_words=((ADDR_MAX_RESERVE_HEALTH, 100, res0 // 100 + 1),),
            chunk=3,
            width=120,
            per_cell=16,
            tube=80.0,
            speed_weight=10.0,
            energy_weight=10.0,
            max_damage=24,
            max_frames=160,
            jobs=6,
            watch=((_tile_addr(7, 11, 32), 0x1000),),
            reward=((_tile_addr(7, 11, 32), 0x1000, 0, 120.0),),
        ),
        label=f"{label}_res",
    )
    if int(session.state.max_reserve_health) <= res0:
        raise RuntimeError(f"{label}: Reserve Tank not collected: {session.state}")
    wait_sn_message(session, label=f"{label}_res_msg")

    # 2. Drop into pit c4..8 (r11, y=171), morph and roll east through false wall c14 to c20 (x>=320).
    for _ in range(90):
        st = session.state
        if int(st.samus_y) >= 165 and st.vertical_direction == 0:
            break
        hold(session, 1, "LEFT", "B", reason=f"{label}_pit")
    morph_pose_confirmed(session, label=f"{label}_tun_morph")
    for _ in range(180):
        if int(session.state.samus_x) >= 316:
            break
        hold(session, 1, "RIGHT", reason=f"{label}_roll_east")
    _stand_if_low(session, label=label)
    ensure_beam_ready(session, label=label)

    # 3. Hi-Jump up to (25,7) for visible Missile #1 (+5M -> 25 max_M).
    here = (int(session.state.samus_x), int(session.state.samus_y))
    play_beam(
        session,
        BeamSpec(
            room=ROOM_BRINSTAR_RESERVE,
            guide=(here, (365, 130), (398, 107)),
            chords=("-", "R", "R+B", "R+A", "R+B+A", "A", "L", "L+A"),
            goal="missiles",
            goal_items=m0 + 5,
            goal_x=(375, 420),
            goal_y=(90, 145),
            chunk=3,
            width=120,
            per_cell=16,
            tube=80.0,
            speed_weight=10.0,
            energy_weight=10.0,
            max_damage=24,
            max_frames=140,
            jobs=6,
        ),
        label=f"{label}_m1",
    )
    if int(session.state.max_missiles) < m0 + 5:
        raise RuntimeError(f"{label}: Reserve Missile #1 not collected: {session.state}")
    wait_sn_message(session, label=f"{label}_m1_msg")

    # 4. Hop onto the c25 r08 shelf (x~404, y<=130), morph, and bomb right through c26..29 + c30 shot block for Missile #2 (+5M -> 30M)!
    if int(session.state.samus_y) > 135 or int(session.state.samus_x) < 400:
        here = (int(session.state.samus_x), int(session.state.samus_y))
        play_beam(
            session,
            BeamSpec(
                room=ROOM_BRINSTAR_RESERVE,
                guide=(here, (365, 130), (404, 107)),
                chords=("-", "R", "R+B", "R+A", "R+B+A", "A", "L", "L+A"),
                goal_x=(400, 420),
                goal_y=(95, 128),
                goal_grounded=True,
                chunk=3,
                width=120,
                per_cell=16,
                tube=80.0,
                speed_weight=10.0,
                energy_weight=10.0,
                max_damage=24,
                max_frames=120,
                jobs=6,
            ),
            label=f"{label}_shelf",
        )
    morph_pose_confirmed(session, label=f"{label}_m2_morph")
    # Stay pushed RIGHT against c26..30 (never back off the 1-tile c25 shelf!); stop bombing once c30 breaks!
    for _ in range(5):
        if int(session.state.max_missiles) >= m0 + 10 or read_room_tile_type(env, 7, 30) == 0:
            break
        hold(session, 1, "RIGHT", "X", reason=f"{label}_m2_bomb")
        for _ in range(62):
            if int(session.state.max_missiles) >= m0 + 10 or read_room_tile_type(env, 7, 30) == 0:
                break
            hold(session, 1, "RIGHT", reason=f"{label}_m2_push")
    for _ in range(60):
        if int(session.state.max_missiles) >= m0 + 10:
            break
        hold(session, 1, "RIGHT", reason=f"{label}_m2_roll_in")
    if int(session.state.max_missiles) < m0 + 10:
        raise RuntimeError(f"{label}: Reserve hidden Missile #2 not collected: {session.state}")
    wait_sn_message(session, label=f"{label}_m2_msg")

    # 5. Roll back left out of c26..30, drop to r11, roll west through false wall c14 to c6 (x<=112).
    for _ in range(120):
        if int(session.state.samus_x) <= 360:
            break
        hold(session, 1, "LEFT", reason=f"{label}_back_out")
    for _ in range(60):
        if int(session.state.samus_y) >= 170 and session.state.vertical_direction == 0:
            break
        hold(session, 1, "LEFT", reason=f"{label}_back_drop")
    morph_pose_confirmed(session, label=f"{label}_back_morph")
    for _ in range(190):
        if int(session.state.samus_x) <= 112:
            break
        hold(session, 1, "LEFT", reason=f"{label}_roll_west")
    _stand_if_low(session, label=label)
    ensure_beam_ready(session, label=label)

    # 6. Hi-Jump out of pit c4..8 onto west door sill (1,6) -> 0x9BC8!
    west_cap = _tile_addr(6, 1, 32)
    here = (int(session.state.samus_x), int(session.state.samus_y))
    return play_door_leg(
        session,
        (
            BeamSpec(
                room=ROOM_BRINSTAR_RESERVE,
                guide=(here, (75, 130), (36, 139), (18, 139)),
                chords=("-", "L", "R", "L+B", "L+A", "L+B+A", "A", "L+X", "L+B+X", "L+A+X", "X"),
                goal="door",
                goal_x=(0, 36),
                goal_y=(96, 160),
                chunk=3,
                width=120,
                per_cell=16,
                tube=80.0,
                speed_weight=10.0,
                energy_weight=10.0,
                max_damage=24,
                max_frames=180,
                jobs=6,
                watch=((west_cap, 0x1000),),
                reward=((west_cap, 0x1000, 8, 60.0), (west_cap, 0x1000, 0, 140.0)),
            ),
        ),
        ROOM_EARLY_SUPERS,
        label=f"{label}_exit",
        keep=4,
        settle_frames=260,
    )


def play_sn_early_supers_to_main_shaft_revisit(session: ControllerSession) -> SuperMetroidState:
    """R73: Early Supers east entry -> climb east shaft -> top corridor -> left chute -> Main Shaft (0x9BC8 -> 0x9AD9)."""
    label = "sn_rbo_early_supers_return_3a"
    require_room(session, ROOM_EARLY_SUPERS, label)
    ensure_beam_ready(session, label=label)

    # 1. Climb east shaft (break r17..18 c42..43 shot block) onto top corridor (y=123).
    chute_blk = _tile_addr(18, 42, 48)
    here = (int(session.state.samus_x), int(session.state.samus_y))
    play_beam(
        session,
        BeamSpec(
            room=ROOM_EARLY_SUPERS,
            guide=(here, (690, 330), (688, 285), (682, 220), (664, 165), (620, 123)),
            chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A", "U", "U+X", "U+L+X", "U+R+X", "L+X", "X"),
            goal="region",
            goal_x=(560, 648),
            goal_y=(105, 130),
            goal_grounded=True,
            chunk=3,
            width=220,
            per_cell=24,
            tube=90.0,
            speed_weight=8.0,
            max_drop=64,
            miss_cost=18.0,
            footing_quota=0.25,
            energy_weight=12.0,
            max_damage=35,
            max_frames=280,
            jobs=6,
            watch=((chute_blk, 0x1000),),
            reward=((chute_blk, 0x1000, 0, 140.0),),
        ),
        label=f"{label}_climb",
    )

    # 2. Sprint west across top corridor, drop down left chute c04 (x~72), exit west door -> 0x9AD9!
    west_cap = _tile_addr(22, 1, 48)
    here = (int(session.state.samus_x), int(session.state.samus_y))
    return play_door_leg(
        session,
        (
            BeamSpec(
                room=ROOM_EARLY_SUPERS,
                guide=(here, (450, 123), (260, 123), (88, 123), (72, 180), (72, 300), (50, 385), (18, 395)),
                chords=with_pumps(("-", "L", "R", "L+B", "L+A", "L+B+A", "A", "L+X", "L+B+X", "L+A+X", "X", "D", "D+L", "U")),
                goal="door",
                goal_x=(0, 42),
                goal_y=(365, 415),
                chunk=3,
                width=200,
                per_cell=22,
                tube=100.0,
                speed_weight=12.0,
                energy_weight=12.0,
                max_damage=40,
                max_frames=360,
                jobs=6,
                watch=((west_cap, 0x1000),),
                reward=((west_cap, 0x1000, 8, 60.0), (west_cap, 0x1000, 0, 140.0)),
            ),
        ),
        ROOM_GREEN_MAIN_SHAFT,
        label=f"{label}_exit",
        keep=4,
        settle_frames=260,
    )



def play_sn_main_shaft_pb_floor_to_beetom(session: ControllerSession) -> SuperMetroidState:
    """R74: Green Brinstar Main Shaft (from Early Supers) -> 1 PB on floor r106 -> drop -> Beetom (0x9AD9 -> 0x9FE5)."""
    from super_metroid.routes.controller_common import place_power_bomb

    label = "sn_rbo_main_shaft_to_beetom_3a"
    require_room(session, ROOM_GREEN_MAIN_SHAFT, label)
    env = session.env
    ensure_beam_ready(session, label=label)
    if int(session.state.power_bombs) < 1:
        raise RuntimeError(f"{label}: need >=1 PB for Main Shaft floor: {session.state}")

    # 1. Drop cleanly from Early Supers door (216, 1169) onto the r106 PB floor (124, 1675).
    here = (int(session.state.samus_x), int(session.state.samus_y))
    play_beam(
        session,
        BeamSpec(
            room=ROOM_GREEN_MAIN_SHAFT,
            guide=(here, (118, 1210), (158, 1340), (176, 1480), (122, 1600), (124, 1675)),
            chords=("-", "L", "R", "L+B", "R+B", "L+A", "R+A", "L+B+A", "R+B+A", "A"),
            goal_x=(106, 144),
            goal_y=(1665, 1682),
            goal_grounded=True,
            chunk=3,
            width=140,
            per_cell=16,
            tube=90.0,
            speed_weight=10.0,
            energy_weight=10.0,
            max_damage=24,
            max_frames=220,
            jobs=6,
        ),
        label=f"{label}_drop",
    )
    place_power_bomb(session, label=f"{label}_pb", cancel_beam=True)
    for _ in range(220):
        if int(session.state.samus_y) >= 1760:
            break
        x = int(session.state.samus_x)
        hold(session, 1, *(("RIGHT",) if x < 118 else (("LEFT",) if x > 136 else ())), reason=f"{label}_wait_pb")

    # 2. Break r111 shot block (if intact), drop down shaft to y=2699, enter bottom-left door -> 0x9FE5 Beetom!
    _stand_if_low(session, label=label)
    ensure_beam_ready(session, label=label)
    for f in range(600):
        st = session.state
        if int(st.room_id) == ROOM_BEETOM or int(st.game_state) != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_BEETOM, settle_frames=260, label=label)
        x, y = int(st.samus_x), int(st.samus_y)
        if y < 1815:
            if x > 124:
                hold(session, 1, "LEFT", reason=f"{label}_b111_l")
            elif x < 116:
                hold(session, 1, "RIGHT", reason=f"{label}_b111_r")
            elif st.vertical_direction == 0:
                hold(session, 1, "A", reason=f"{label}_b111_hop")
            else:
                hold(session, 1, "DOWN", *(("X",) if f % 5 == 0 else ()), reason=f"{label}_b111_shot")
        elif y < 2675:
            tx = 48
            hold(session, 1, *(("LEFT", "B") if x > tx + 5 else (("RIGHT",) if x < tx - 5 else ())), reason=f"{label}_shaft")
        else:
            hold(session, 1, "LEFT", "B", *(("X",) if f % 6 == 0 else ()), reason=f"{label}_enter_beetom")
    raise TimeoutError(f"{label}: never settled in Beetom 0x9FE5: {session.state}")


def play_sn_main_shaft_to_dachora_3a(session: ControllerSession) -> SuperMetroidState:
    """R80: Main Shaft (below PB floor after Main Shaft PB) -> climb under r106 -> 1 PB -> Dachora (0x9AD9 -> 0x9CB3, blue door!)."""
    from super_metroid.routes.controller_common import place_power_bomb

    label = "sn_rbo_main_shaft_to_dachora_3a"
    require_room(session, ROOM_GREEN_MAIN_SHAFT, label)
    ensure_beam_ready(session, label=label)
    # 1. Hop onto stepping block r117 c7 (120, 1851) so 1 PB shatters BOTH r111 c7 and r106 c5..10!
    here = (int(session.state.samus_x), int(session.state.samus_y))
    play_beam(
        session,
        BeamSpec(
            room=ROOM_GREEN_MAIN_SHAFT,
            guide=(here, (165, 1890), (120, 1851)),
            chords=("-", "L", "R", "L+B", "R+B", "L+A", "R+A", "L+B+A", "R+B+A", "A"),
            goal_x=(110, 132),
            goal_y=(1842, 1858),
            goal_grounded=True,
            chunk=3,
            width=120,
            per_cell=16,
            tube=90.0,
            speed_weight=10.0,
            energy_weight=10.0,
            max_damage=24,
            max_frames=160,
            jobs=6,
        ),
        label=f"{label}_under_pb",
    )
    place_power_bomb(session, label=f"{label}_pb", cancel_beam=True)
    for _ in range(210):
        if read_room_tile_type(session.env, 106, 8) == 0 and read_room_tile_type(session.env, 111, 7) == 0:
            break
        hold(session, 1, reason=f"{label}_wait_pb")
    if read_room_tile_type(session.env, 106, 8) != 0:
        raise RuntimeError(f"{label}: r106 PB floor did not break at {session.state}")
    _stand_if_low(session, label=label)
    ensure_beam_ready(session, label=label)
    here = (int(session.state.samus_x), int(session.state.samus_y))
    play_beam(
        session,
        BeamSpec(
            room=ROOM_GREEN_MAIN_SHAFT,
            guide=(here, (120, 1795), (120, 1740), (168, 1700), (192, 1675)),
            chords=("-", "L", "R", "L+B", "R+B", "L+A", "R+A", "L+B+A", "R+B+A", "A", "U"),
            goal_x=(172, 214),
            goal_y=(1670, 1682),
            goal_grounded=True,
            chunk=3,
            width=160,
            per_cell=20,
            tube=90.0,
            max_drop=64,
            speed_weight=10.0,
            energy_weight=10.0,
            max_damage=28,
            max_frames=220,
            jobs=6,
        ),
        label=f"{label}_climb",
    )
    for f in range(220):
        st = session.state
        if int(st.room_id) == ROOM_DACHORA or int(st.game_state) != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_DACHORA, settle_frames=260, label=label)
        hold(session, 1, "RIGHT", "B", *(("X",) if f % 6 == 0 else ()), reason=f"{label}_enter_dachora")
    raise TimeoutError(f"{label}: never settled in Dachora 0x9CB3: {session.state}")


ROOM_DACHORA = 0x9CB3
ROOM_ETECOON_ETANK = 0xA011
ROOM_ETECOON_SUPER = 0xA051


def play_sn_beetom_to_etecoon_3a(session: ControllerSession) -> SuperMetroidState:
    """R75: Beetom Room -> Etecoon Energy Tank Room (0x9FE5 -> 0xA011), Hi-Jump beam."""
    label = "sn_rbo_beetom_to_etecoon_3a"
    require_room(session, ROOM_BEETOM, label)
    ensure_beam_ready(session, label=label)
    west_cap = _tile_addr(6, 1, 16)
    here = (int(session.state.samus_x), int(session.state.samus_y))
    return play_door_leg(
        session,
        (
            BeamSpec(
                room=ROOM_BEETOM,
                guide=(here, (140, 105), (70, 139), (18, 139)),
                chords=with_pumps(("-", "L", "R", "L+B", "L+A", "L+B+A", "A", "L+X", "L+B+X", "L+A+X", "X")),
                goal="door",
                goal_x=(0, 36),
                goal_y=(96, 160),
                chunk=3,
                width=120,
                per_cell=16,
                tube=90.0,
                speed_weight=12.0,
                energy_weight=15.0,
                max_damage=35,
                max_frames=160,
                jobs=6,
                watch=((west_cap, 0x1000),),
                reward=((west_cap, 0x1000, 8, 60.0), (west_cap, 0x1000, 0, 140.0)),
            ),
        ),
        ROOM_ETECOON_ETANK,
        label=label,
        keep=4,
        settle_frames=260,
    )


def play_sn_etecoon_etank_to_super_3a(session: ControllerSession) -> SuperMetroidState:
    """R76: Etecoon E-Tank (#4, 499/499 HP full heal!) -> Etecoon Super Room (0xA011 -> 0xA051, 1 Super)."""
    label = "sn_rbo_etecoon_etank_3a"
    require_room(session, ROOM_ETECOON_ETANK, label)
    ensure_beam_ready(session, label=label)
    max_e0 = int(session.state.max_health)

    # 1. Sprint west along top floor, jump over the Etecoon pit gap (x~151), grab E-Tank at (100, 139) -> 499/499 HP!
    here = (int(session.state.samus_x), int(session.state.samus_y))
    play_beam(
        session,
        BeamSpec(
            room=ROOM_ETECOON_ETANK,
            guide=(here, (320, 139), (200, 139), (145, 105), (100, 139)),
            chords=("-", "L", "R", "L+B", "L+A", "L+B+A", "A"),
            goal="energy",
            goal_items=max_e0 + 100,
            goal_x=(75, 125),
            goal_y=(105, 165),
            chunk=3,
            width=120,
            per_cell=16,
            tube=80.0,
            speed_weight=12.0,
            energy_weight=10.0,
            max_damage=24,
            max_frames=180,
            jobs=6,
        ),
        label=f"{label}_etank",
    )
    if int(session.state.max_health) <= max_e0:
        raise RuntimeError(f"{label}: Etecoon E-Tank not collected: {session.state}")
    wait_sn_message(session, label=f"{label}_msg")

    # 2. Land grounded facing LEFT near west green door (1, 6), fire 1 Super, and dash into Etecoon Super Room (0xA051)!
    for _ in range(40):
        st = session.state
        if st.vertical_direction == 0 and int(st.samus_x) <= 75 and st.facing_left:
            break
        hold(session, 1, "LEFT", reason=f"{label}_align_s")
    fast_select_weapon(session, 2, label=f"{label}_sel_s")
    s0 = int(session.state.super_missiles)
    fired = False
    for f in range(180):
        st = session.state
        if int(st.room_id) == ROOM_ETECOON_SUPER or int(st.game_state) != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_ETECOON_SUPER, settle_frames=260, label=label)
        if not fired and int(st.super_missiles) == s0:
            hold(session, 1, "LEFT", *(("X",) if f % 4 == 0 else ()), reason=f"{label}_fire_s")
            if int(session.state.super_missiles) < s0:
                fired = True
        else:
            hold(session, 1, "LEFT", "B", *(("Y",) if st.selected_item != 0 else ()), reason=f"{label}_enter")
    raise TimeoutError(f"{label}: never settled in Etecoon Super 0xA051: {session.state}")


def play_sn_etecoon_super_pickup_3a(session: ControllerSession) -> SuperMetroidState:
    """R77: Etecoon Super Missile (10 max_S!) -> Etecoon Energy Tank Room (0xA051 -> 0xA011)."""
    label = "sn_rbo_etecoon_super_3a"
    require_room(session, ROOM_ETECOON_SUPER, label)
    ensure_beam_ready(session, label=label)
    max_s0 = int(session.state.max_super_missiles)

    for _ in range(120):
        if int(session.state.max_super_missiles) > max_s0:
            break
        hold(session, 1, "LEFT", "B", reason=f"{label}_grab_s")
    if int(session.state.max_super_missiles) <= max_s0:
        raise RuntimeError(f"{label}: Etecoon Super not collected: {session.state}")
    wait_sn_message(session, label=f"{label}_msg")

    east_cap = _tile_addr(6, 14, 16)
    here = (int(session.state.samus_x), int(session.state.samus_y))
    return play_door_leg(
        session,
        (
            BeamSpec(
                room=ROOM_ETECOON_SUPER,
                guide=(here, (185, 139), (234, 139)),
                chords=("-", "R", "R+B", "R+A", "R+B+A", "A", "R+X", "R+B+X", "R+A+X", "X"),
                goal="door",
                goal_x=(210, 256),
                goal_y=(96, 165),
                chunk=3,
                width=120,
                per_cell=16,
                tube=90.0,
                speed_weight=12.0,
                energy_weight=10.0,
                max_damage=24,
                max_frames=160,
                jobs=6,
                watch=((east_cap, 0x1000),),
                reward=((east_cap, 0x1000, 8, 60.0), (east_cap, 0x1000, 0, 140.0)),
            ),
        ),
        ROOM_ETECOON_ETANK,
        label=f"{label}_exit",
        keep=4,
        settle_frames=260,
    )


def play_sn_etecoon_to_main_shaft_3a(session: ControllerSession) -> SuperMetroidState:
    """R78: Etecoon E-Tank Room (west entry) -> drop shaft -> morph r28 tunnel -> east door -> Main Shaft (0xA011 -> 0x9AD9)."""
    label = "sn_rbo_etecoon_to_main_shaft_3a"
    require_room(session, ROOM_ETECOON_ETANK, label)
    ensure_beam_ready(session, label=label)

    # 1. Run east into the drop shaft (c7..9, x~140) and fall to bottom r28 (y>=435).
    for _ in range(180):
        st = session.state
        if int(st.samus_y) >= 435 and st.vertical_direction == 0:
            break
        if int(st.samus_x) < 138:
            hold(session, 1, "RIGHT", "B", reason=f"{label}_to_shaft")
        else:
            hold(session, 1, reason=f"{label}_fall")
    if int(session.state.samus_y) < 435:
        raise TimeoutError(f"{label}: failed to reach r28 floor: {session.state}")

    # 2. Morph and roll east through the 1-tile r28 morph tunnel (c10..23) to x >= 394.
    morph_pose_confirmed(session, label=f"{label}_morph")
    for _ in range(160):
        if int(session.state.samus_x) >= 394:
            break
        hold(session, 1, "RIGHT", reason=f"{label}_roll")
    _stand_if_low(session, label=label)
    ensure_beam_ready(session, label=label)

    # 3. Sprint east across the open room and exit east blue door (78, 22) -> Main Shaft (0x9AD9)!
    east_cap = _tile_addr(22, 78, 80)
    here = (int(session.state.samus_x), int(session.state.samus_y))
    return play_door_leg(
        session,
        (
            BeamSpec(
                room=ROOM_ETECOON_ETANK,
                guide=(here, (450, 380), (545, 345), (680, 405), (750, 355), (860, 345), (990, 410), (1070, 355), (1248, 395)),
                chords=with_pumps(("-", "R", "L", "R+B", "R+A", "R+B+A", "A", "R+X", "R+B+X", "R+A+X", "X")),
                goal="door",
                goal_x=(1225, 1280),
                goal_y=(340, 420),
                chunk=4,
                width=160,
                per_cell=18,
                tube=130.0,
                speed_weight=14.0,
                energy_weight=25.0,
                max_damage=140,
                max_frames=520,
                jobs=6,
                watch=((east_cap, 0x1000),),
                reward=((east_cap, 0x1000, 8, 60.0), (east_cap, 0x1000, 0, 140.0)),
            ),
        ),
        ROOM_GREEN_MAIN_SHAFT,
        label=f"{label}_exit",
        keep=4,
        settle_frames=260,
    )



def play_sn_main_shaft_pb_3a(session: ControllerSession) -> SuperMetroidState:
    """R79: Main Shaft (Etecoon wing) -> climb chimney -> morph r120 -> Main Shaft PB (10 max_PB) -> self-door (0x9AD9 -> 0x9AD9)."""
    label = "sn_rbo_main_shaft_pb_3a"
    require_room(session, ROOM_GREEN_MAIN_SHAFT, label)
    ensure_beam_ready(session, label=label)
    pb_max0 = int(session.state.max_power_bombs)

    # 1. Hi-Jump wall-jump up the Etecoon chimney (551, 2955) onto the solid top floor left of chimney (600, 1979).
    here = (int(session.state.samus_x), int(session.state.samus_y))
    play_beam(
        session,
        BeamSpec(
            room=ROOM_GREEN_MAIN_SHAFT,
            guide=(
                here, (615, 2880), (625, 2700), (618, 2520), (645, 2340),
                (667, 2150), (660, 1935), (600, 1979),
            ),
            chords=("-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "L+B+A", "R+B+A"),
            goal="region",
            goal_x=(560, 628),
            goal_y=(1965, 1986),
            goal_grounded=True,
            chunk=3,
            width=180,
            per_cell=20,
            tube=110.0,
            max_drop=80,
            miss_cost=20.0,
            footing_quota=0.25,
            speed_weight=10.0,
            energy_weight=10.0,
            max_damage=40,
            max_frames=400,
            jobs=6,
        ),
        label=f"{label}_climb",
    )

    # 2. Align on solid floor at x~594 facing RIGHT, then 1-frame-accurate beam search into r120 (y=1927..1929)!
    for _ in range(45):
        st = session.state
        if 590 <= int(st.samus_x) <= 602 and st.vertical_direction == 0:
            break
        if int(st.samus_x) > 602:
            hold(session, 1, "LEFT", reason=f"{label}_al_l")
        else:
            hold(session, 1, "RIGHT", reason=f"{label}_al_r")
    hold(session, 8, reason=f"{label}_stop_skid")
    here = (int(session.state.samus_x), int(session.state.samus_y))
    play_beam(
        session,
        BeamSpec(
            room=ROOM_GREEN_MAIN_SHAFT,
            guide=(here, (640, 1935), (672, 1928), (710, 1929)),
            chords=("-", "R", "L", "R+B", "A", "R+A", "R+B+A", "D", "D+A", "R+D+A"),
            goal="region",
            goal_x=(680, 740),
            goal_y=(1920, 1936),
            chunk=1,
            width=260,
            per_cell=30,
            tube=120.0,
            speed_weight=4.0,
            energy_weight=10.0,
            max_damage=16,
            max_frames=90,
            jobs=6,
            watch=((0x0A1C, 1),),
            reward=(
                (0x0A1C, 1, 23, 30.0),
                (0x0A1C, 1, 55, 60.0),
                (0x0A1C, 1, 49, 110.0),
                (0x0A1C, 1, 29, 200.0),
                (0x0A1C, 1, 30, 240.0),
            ),
        ),
        label=f"{label}_in_r120",
    )

    for _ in range(130):
        if int(session.state.samus_x) >= 878:
            break
        hold(session, 1, "RIGHT", reason=f"{label}_roll_e")
    _stand_if_low(session, label=label)
    ensure_beam_ready(session, label=label)
    for f in range(140):
        if int(session.state.max_power_bombs) > pb_max0:
            break
        hold(session, 1, "RIGHT", "B", *(("X",) if f % 6 == 0 else ()), reason=f"{label}_grab_pb")
    if int(session.state.max_power_bombs) <= pb_max0:
        raise RuntimeError(f"{label}: Main Shaft PB not collected: {session.state}")
    wait_sn_message(session, label=f"{label}_msg")

    # 3. Hop onto the solid c52 ledge (x=835..848, y=1915), morph in place (y=1929), roll straight west out of r120!
    here = (int(session.state.samus_x), int(session.state.samus_y))
    play_beam(
        session,
        BeamSpec(
            room=ROOM_GREEN_MAIN_SHAFT,
            guide=(here, (885, 1955), (842, 1915)),
            chords=("-", "L", "R", "L+B", "A", "L+A", "L+B+A"),
            goal="region",
            goal_x=(833, 852),
            goal_y=(1905, 1922),
            goal_grounded=True,
            chunk=3,
            width=120,
            per_cell=16,
            tube=80.0,
            speed_weight=10.0,
            energy_weight=10.0,
            max_damage=24,
            max_frames=140,
            jobs=6,
        ),
        label=f"{label}_c52",
    )
    morph_pose_confirmed(session, label=f"{label}_c52_morph")
    # Roll west to the lip of r120 (x~675), lay 1 bomb, and search the exact fuse wait so
    # the bomb detonates right as Samus clears the r119 ceiling (x<=665), launching her onto (595, 1979)!
    from super_metroid.routes.skills.beam import chord

    for _ in range(120):
        if int(session.state.samus_x) <= 676:
            break
        hold(session, 1, "LEFT", reason=f"{label}_roll_lip")
    hold(session, 1, "X", reason=f"{label}_lip_bomb")
    env = session.env
    snap = env.em.get_state()
    a_n, a_l = chord("-"), chord("L")
    best_wait: int | None = None
    for wait_f in range(34, 56):
        env.em.set_state(snap)
        for _ in range(wait_f):
            env.em.set_button_mask(a_n, 0); env.em.step()
        ok = False
        for _ in range(55):
            env.em.set_button_mask(a_l, 0); env.em.step()
            env.data.update_ram()
            sx = read_wram_u16(env, 0x0AF6)
            sy = read_wram_u16(env, 0x0AFA)
            if sy > 2015:
                break
            if sx <= 598 and sy <= 1995:
                ok = True
                break
        if ok:
            best_wait = wait_f
            break
    env.em.set_state(snap)
    env.data.update_ram()
    if best_wait is None:
        raise TimeoutError(f"{label}: lip bomb launch did not clear chimney from {session.state}")
    hold(session, best_wait, reason=f"{label}_lip_fuse")
    for _ in range(65):
        st = session.state
        if int(st.samus_x) <= 595 and st.vertical_direction == 0:
            break
        hold(session, 1, "LEFT", reason=f"{label}_bomb_cross")
    _stand_if_low(session, label=label)
    ensure_beam_ready(session, label=label)
    self_cap = _tile_addr(118, 17, 64)
    here = (int(session.state.samus_x), int(session.state.samus_y))
    return play_door_leg(
        session,
        (
            BeamSpec(
                room=ROOM_GREEN_MAIN_SHAFT,
                guide=(here, (510, 1979), (410, 1979), (288, 1915)),
                chords=with_pumps(("-", "L", "R", "L+B", "L+A", "L+B+A", "A", "L+X", "L+B+X", "L+A+X", "X")),
                goal="door",
                goal_x=(255, 315),
                goal_y=(1870, 1965),
                chunk=3,
                width=140,
                per_cell=16,
                tube=120.0,
                speed_weight=12.0,
                energy_weight=12.0,
                max_damage=40,
                max_frames=220,
                jobs=6,
                watch=((self_cap, 0x1000),),
                reward=((self_cap, 0x1000, 8, 60.0), (self_cap, 0x1000, 0, 140.0)),
            ),
        ),
        ROOM_GREEN_MAIN_SHAFT,
        label=f"{label}_exit",
        keep=4,
        settle_frames=260,
    )



ROOM_BIG_PINK = 0x9D19
ROOM_SPORE_KIHUNTER = 0x9D9C
ROOM_SPORE_SPAWN = 0x9DC7
ROOM_SPORE_SUPER = 0x9B5B
ROOM_FARMING = 0xA0A4
ROOM_PINK_HOPPER = 0xA130
ROOM_PINK_HOPPER_ETANK = 0xA15B


def play_sn_big_pink_to_spore_kihunter(session: ControllerSession) -> SuperMetroidState:
    """R82: Big Pink (from Dachora) -> 2-leg upper climb -> 5 Missiles on red door (62,6) -> Spore Kihunter (0x9D19 -> 0x9D9C)."""
    label = "sn_rbo_big_pink_to_spore_kihunter"
    require_room(session, ROOM_BIG_PINK, label)
    ensure_beam_ready(session, label=label)
    if int(session.state.missiles) < 5:
        raise RuntimeError(f"{label}: need >=5 Missiles for Spore Kihunter red door: {session.state}")

    # 1. Leg 1: climb through the right chute (r20..21 c59..61, x~968) to the middle ledge (y<=305).
    here = (int(session.state.samus_x), int(session.state.samus_y))
    play_beam(
        session,
        BeamSpec(
            room=ROOM_BIG_PINK,
            guide=(here, (575, 550), (650, 520), (780, 480), (920, 390), (968, 340), (955, 290)),
            chords=("-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "L+B+A", "R+B+A", "L+X", "R+X", "X"),
            goal="region",
            goal_x=(900, 995),
            goal_y=(240, 310),
            goal_grounded=True,
            chunk=3,
            width=180,
            per_cell=20,
            tube=110.0,
            max_drop=80,
            miss_cost=18.0,
            footing_quota=0.25,
            speed_weight=10.0,
            energy_weight=15.0,
            max_damage=45,
            max_frames=320,
            jobs=6,
        ),
        label=f"{label}_leg1",
    )

    # 2. Leg 2: run left to c38..39 chute (x~624), climb to top hall (y=139), dash east to red door (62, 6).
    here = (int(session.state.samus_x), int(session.state.samus_y))
    play_beam(
        session,
        BeamSpec(
            room=ROOM_BIG_PINK,
            guide=(here, (780, 299), (624, 299), (624, 200), (624, 139), (780, 139), (968, 139)),
            chords=("-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "L+B+A", "R+B+A", "L+X", "R+X", "X"),
            goal="region",
            goal_x=(940, 995),
            goal_y=(105, 155),
            goal_grounded=True,
            chunk=3,
            width=180,
            per_cell=20,
            tube=110.0,
            max_drop=80,
            miss_cost=18.0,
            footing_quota=0.25,
            speed_weight=10.0,
            energy_weight=15.0,
            max_damage=45,
            max_frames=340,
            jobs=6,
        ),
        label=f"{label}_leg2",
    )

    # 3. Fire 5 Missiles at red door (62, 6) and enter Spore Spawn Kihunter Room (0x9D9C).
    fast_select_weapon(session, 1, label=f"{label}_msl")
    m0 = int(session.state.missiles)
    for f in range(200):
        st = session.state
        if int(st.room_id) == ROOM_SPORE_KIHUNTER or int(st.game_state) != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_SPORE_KIHUNTER, settle_frames=260, label=label)
        spent = m0 - int(st.missiles)
        if spent < 5:
            hold(session, 1, "RIGHT", *(("X",) if f % 10 == 0 else ()), reason=f"{label}_shoot_red")
        else:
            hold(session, 1, "RIGHT", "B", *(("Y",) if st.selected_item != 0 else ()), reason=f"{label}_enter")
    raise TimeoutError(f"{label}: never settled in Spore Kihunter 0x9D9C: {session.state}")


def play_sn_spore_kihunter_to_spore_spawn(session: ControllerSession) -> SuperMetroidState:
    """R83: Spore Spawn Kihunter Room (0x9D9C -> 0x9DC7): kill 3 Kihunters with Missiles -> ceiling door (54,3)."""
    label = "sn_rbo_spore_kihunter"
    require_room(session, ROOM_SPORE_KIHUNTER, label)
    env = session.env
    fast_select_weapon(session, 1, label=f"{label}_sel_m")

    # 1. Hunt and kill all 3 Kihunters (slots 0, 2, 4; 60 HP each -> 1 Missile each) to unlock gray ceiling door (54,3).
    for f in range(900):
        alive = []
        for slot in (0, 2, 4):
            hp = read_wram_u16(env, 0x0F8C + 0x40 * slot)
            if hp > 0:
                ex = read_wram_u16(env, 0x0F7A + 0x40 * slot)
                ey = read_wram_u16(env, 0x0F7E + 0x40 * slot)
                alive.append((slot, ex, ey, hp))
        if not alive:
            break
        st = session.state
        if st.missiles == 0 and st.selected_item != 0:
            hold(session, 1, "Y", reason=f"{label}_fallback_beam")
            continue
        sx, sy = int(st.samus_x), int(st.samus_y)
        _, ex, ey, _ = min(alive, key=lambda t: abs(t[1] - sx))
        dx = ex - sx
        dy = ey - sy
        fire = f % 10 == 0
        if abs(dx) <= 22 and dy < -8:
            hold(session, 1, "UP", *(("X",) if fire else ()), reason=f"{label}_shoot_up")
        elif abs(dx) <= 130 and abs(dy) <= 26:
            d = "RIGHT" if dx >= 0 else "LEFT"
            hold(session, 1, d, *(("X",) if fire else ()), reason=f"{label}_shoot_horiz")
        elif abs(dx) <= 110 and dy < -16:
            d = "RIGHT" if dx >= 0 else "LEFT"
            hold(session, 1, d, "R", *(("X",) if fire else ()), reason=f"{label}_shoot_diag")
        else:
            d = "RIGHT" if dx > 0 else "LEFT"
            hold(session, 1, d, "B", *(("A",) if (st.vertical_direction == 0 and f % 40 == 0 and abs(dx) > 160) else ()), reason=f"{label}_chase")
    else:
        raise TimeoutError(f"{label}: failed to kill all 3 Kihunters: {session.state}")

    # 2. Switch to beam, hop up east stairs (c45..52 -> y=123), align under (54..57, 3) (x~896), shoot UP, Hi-Jump into 0x9DC7!
    ensure_beam_ready(session, label=label)
    for f in range(220):
        st = session.state
        if 876 <= int(st.samus_x) <= 916 and int(st.samus_y) <= 130 and st.vertical_direction == 0:
            break
        if int(st.samus_x) < 888:
            if st.vertical_direction == 0 and int(st.samus_y) > 128:
                hold(session, 10, "RIGHT", "B", "A", reason=f"{label}_stair_hop")
            else:
                hold(session, 1, "RIGHT", "B", reason=f"{label}_to_door_r")
        elif int(st.samus_x) > 904:
            hold(session, 1, "LEFT", "B", reason=f"{label}_to_door_l")
        else:
            hold(session, 1, reason=f"{label}_wait_land")
    # Wait for gray door unlock flash if still locked, then shoot UP and jump straight through ceiling door (54,3)!
    for f in range(240):
        st = session.state
        if int(st.room_id) == ROOM_SPORE_SPAWN or int(st.game_state) != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_SPORE_SPAWN, settle_frames=280, label=label)
        if read_room_tile_type(env, 3, 54) != 0:
            hold(session, 1, "UP", *(("X",) if f % 8 == 0 else ()), reason=f"{label}_open_ceil")
        else:
            if int(st.samus_x) < 880:
                hold(session, 1, "RIGHT", "A", reason=f"{label}_enter_r")
            elif int(st.samus_x) > 912:
                hold(session, 1, "LEFT", "A", reason=f"{label}_enter_l")
            else:
                hold(session, 1, *(("A",) if f % 42 < 35 else ()), reason=f"{label}_enter_up")
    raise TimeoutError(f"{label}: never settled in Spore Spawn 0x9DC7: {session.state}")


def play_sn_spore_spawn(session: ControllerSession) -> SuperMetroidState:
    """R84: Spore Spawn (0x9DC7 -> 0x9B5B): 4-Super fast kill (checking 0xD829 & 0x02!) + Hi-Jump climb out."""
    from super_metroid.combat.spore_spawn import FULLY_OPEN_SPRITEMAPS, VULNERABLE_SPRITEMAPS
    from super_metroid.ram import read_wram_u8

    label = "sn_rbo_spore_spawn"
    require_room(session, ROOM_SPORE_SPAWN, label)
    env = session.env

    def _spore_dead() -> bool:
        return bool(read_wram_u8(env, 0xD829) & 0x02)

    # 1. Sit morphed in the 0-dmg left-ledge corner (x<=26, y=697) between windows,
    #    dash out on VULNERABLE_SPRITEMAPS, and kill with 3 Supers + 1 Missile (or 4 Supers)!
    last_shot = -99
    prev_hp = 9999
    for f in range(4800):
        st = session.state
        if _spore_dead():
            break
        if st.health <= 0:
            break
        hp = read_wram_u16(env, 0x0F8C)
        if hp != prev_hp and hp > 0:
            print(f"[{label}] f={f} spore_hp={hp} E={st.health} S={st.super_missiles} M={st.missiles} xy=({st.samus_x},{st.samus_y}) exy=({st.enemy0_x},{st.enemy0_y})", flush=True)
            prev_hp = hp
        if hp == 0 and f > 300:
            hold(session, 1, reason=f"{label}_dying")
            continue
        # Fire 1 Missile first on 960 -> 860 (mouth stays open!) then immediately switch to Super (860 -> 560 -> 260 -> 0)!
        want_w = 1 if (hp in (960, 660, 360) and int(st.missiles) > 0) else (2 if int(st.super_missiles) > 0 else (1 if int(st.missiles) > 0 else 0))
        if st.selected_item != want_w and f > 10 and f % 2 == 0:
            hold(session, 1, "SELECT", reason=f"{label}_sel_w")
            continue
        ex, ey = int(st.enemy0_x), int(st.enemy0_y)
        sx, sy = int(st.samus_x), int(st.samus_y)
        smap = int(st.enemy0_spritemap)
        if smap in VULNERABLE_SPRITEMAPS and ex > 0 and hp > 0:
            if is_morph(st.pose) or int(st.pose) in (39, 40, 55, 56):
                hold(session, 1, *(("UP",) if f % 2 == 0 else ()), reason=f"{label}_unmorph")
                continue
            tx = max(48, min(208, ex + 4))
            dx = tx - sx
            in_x = -8 <= (sx - ex) <= 14
            in_y = (ey - 2) <= sy <= (ey + 30)
            cd = 16 if st.selected_item == 2 else 10
            if in_x and in_y and (smap in FULLY_OPEN_SPRITEMAPS or hp <= 100) and (f - last_shot) >= cd:
                hold(session, 1, "UP", "X", *(("A",) if (st.vertical_direction == 1 and sy > ey + 6) else ()), reason=f"{label}_fire")
                last_shot = f
            else:
                btns: list[str] = ["UP"]
                if dx > 4:
                    btns.extend(["RIGHT", "B"])
                elif dx < -4:
                    btns.extend(["LEFT", "B"])
                if sy > ey + 32 and st.vertical_direction == 0:
                    btns.append("A")
                elif st.vertical_direction == 1 and sy > ey + 6:
                    btns.append("A")
                hold(session, 1, *tuple(dict.fromkeys(btns)), reason=f"{label}_track")
        else:
            # Right-corner morph seat (x>=202, y>=710): right next to Window 1 (185,586) & dodges spores!
            if sx < 203:
                if is_morph(st.pose):
                    hold(session, 1, "RIGHT", reason=f"{label}_roll_rseat")
                else:
                    hold(session, 1, "RIGHT", "B", reason=f"{label}_run_rseat")
            elif not is_morph(st.pose) and st.vertical_direction == 0:
                hold(session, 1, "DOWN", reason=f"{label}_morph_rseat1")
                hold(session, 1, reason=f"{label}_morph_rseat_gap")
                hold(session, 1, "DOWN", reason=f"{label}_morph_rseat2")
            else:
                hold(session, 1, reason=f"{label}_wait_open")
    if not _spore_dead():
        raise TimeoutError(f"{label}: Spore Spawn did not die (boss_bit=0x{read_wram_u8(env, 0xD829):02X}): {session.state}")

    # 2. Wait until the r30 c6..9 ceiling opens (death explosion & stalk hardening done), then climb to (14, 6)!
    _stand_if_low(session, label=label)
    ensure_beam_ready(session, label=label)
    for _ in range(720):
        if read_room_tile_type(env, 30, 7) == 0:
            break
        hold(session, 1, reason=f"{label}_wait_ceil")
    if read_room_tile_type(env, 30, 7) != 0:
        raise TimeoutError(f"{label}: r30 ceiling never opened after Spore Spawn death: {session.state}")
    east_cap = _tile_addr(6, 14, 16)
    here = (int(session.state.samus_x), int(session.state.samus_y))
    return play_door_leg(
        session,
        (
            BeamSpec(
                room=ROOM_SPORE_SPAWN,
                guide=(
                    here, (52, 690), (52, 620), (128, 580), (128, 490),
                    (128, 390), (96, 280), (96, 170), (185, 139), (234, 139),
                ),
                chords=("-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "L+B+A", "R+B+A", "R+X", "R+B+X", "X"),
                goal="door",
                goal_x=(208, 256),
                goal_y=(96, 168),
                chunk=3,
                width=200,
                per_cell=22,
                tube=120.0,
                max_drop=96,
                miss_cost=18.0,
                footing_quota=0.25,
                speed_weight=10.0,
                energy_weight=10.0,
                max_damage=45,
                max_frames=460,
                jobs=6,
                watch=((east_cap, 0x1000),),
                reward=((east_cap, 0x1000, 8, 60.0), (east_cap, 0x1000, 0, 140.0)),
            ),
        ),
        ROOM_SPORE_SUPER,
        label=f"{label}_exit",
        keep=4,
        settle_frames=260,
    )


def play_sn_spore_super_to_farming(session: ControllerSession) -> SuperMetroidState:
    """R85: Spore Spawn Super Room (0x9B5B -> 0xA0A4): fall c23..24 crumble shaft, grab Super (+5S -> 15 max_S), exit west."""
    label = "sn_rbo_spore_super"
    require_room(session, ROOM_SPORE_SUPER, label)
    ensure_beam_ready(session, label=label)
    max_s0 = int(session.state.max_super_missiles)

    # 1. Run right, hopping over r011 c11..12 step (x=176) & c20..22 onto r010 c23..24 (x=368..399) crumble -> free-fall!
    for f in range(720):
        st = session.state
        if int(st.samus_y) >= 2130:
            break
        if int(st.samus_y) < 220:
            sx = int(st.samus_x)
            if sx < 376:
                if (148 <= sx <= 184 or 280 <= sx <= 332) and st.vertical_direction == 0:
                    hold(session, 10, "RIGHT", "B", "A", reason=f"{label}_hop")
                else:
                    btns = ["RIGHT", "B"]
                    if f % 8 == 0:
                        btns.append("X")
                    hold(session, 1, *tuple(btns), reason=f"{label}_to_crumble")
            elif sx > 392:
                hold(session, 1, "LEFT", reason=f"{label}_align_crumble")
            else:
                hold(session, 1, reason=f"{label}_wait_crumble")
        else:
            hold(session, 1, reason=f"{label}_fall")
    if int(session.state.samus_y) < 2130:
        raise TimeoutError(f"{label}: failed to fall down Super shaft: {session.state}")
    for _ in range(90):
        if session.state.vertical_direction == 0 and int(session.state.samus_y) >= 2145:
            break
        hold(session, 1, reason=f"{label}_land")

    # 2. Shoot Chozo (26, 135) at x~416 & collect Spore Super (+5S -> 15 max_S!), dismiss SN message box.
    for f in range(180):
        st = session.state
        if int(st.max_super_missiles) > max_s0:
            break
        sx = int(st.samus_x)
        if sx < 400:
            if 345 <= sx <= 385 and st.vertical_direction == 0:
                hold(session, 8, "RIGHT", "B", "A", reason=f"{label}_chozo_hop")
            else:
                hold(session, 1, "RIGHT", "B", *(("X",) if f % 6 == 0 else ()), reason=f"{label}_to_chozo")
        elif sx > 426:
            hold(session, 1, "LEFT", *(("X",) if f % 6 == 0 else ()), reason=f"{label}_al_chozo")
        else:
            hold(session, 1, "RIGHT", *(("X",) if f % 6 == 0 else ()), reason=f"{label}_shoot_chozo")
    if int(session.state.max_super_missiles) <= max_s0:
        raise RuntimeError(f"{label}: Spore Super not collected: {session.state}")
    wait_sn_message(session, label=f"{label}_msg")

    # 3. Open floor r133..137 c01..25: dash straight west (hop over r138 c18..22 dip) & shoot west blue door (1, 134)!
    ensure_beam_ready(session, label=label)
    for f in range(260):
        st = session.state
        if int(st.room_id) == ROOM_FARMING or int(st.game_state) != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_FARMING, settle_frames=260, label=label)
        if 285 <= int(st.samus_x) <= 325 and st.vertical_direction == 0:
            hold(session, 8, "LEFT", "B", "A", reason=f"{label}_dip_hop")
        else:
            hold(session, 1, "LEFT", "B", *(("X",) if f % 6 == 0 else ()), reason=f"{label}_exit")
    raise TimeoutError(f"{label}: never settled in Farming 0xA0A4: {session.state}")


def play_sn_farming_to_big_pink(session: ControllerSession) -> SuperMetroidState:
    """R86: Spore Spawn Farming Room -> Big Pink (0xA0A4 -> 0x9D19, 1 Super on west green door)."""
    label = "sn_rbo_farming_to_big_pink"
    require_room(session, ROOM_FARMING, label)
    ensure_beam_ready(session, label=label)

    # 1. Cross west to the green Super door (x~36).
    here = (int(session.state.samus_x), int(session.state.samus_y))
    play_beam(
        session,
        BeamSpec(
            room=ROOM_FARMING,
            guide=(here, (360, 140), (200, 140), (42, 139)),
            chords=("-", "L", "R", "L+B", "L+A", "L+B+A", "A", "L+X", "X"),
            goal="region",
            goal_x=(20, 68),
            goal_y=(105, 165),
            goal_grounded=True,
            chunk=3,
            width=140,
            per_cell=16,
            tube=110.0,
            speed_weight=12.0,
            energy_weight=10.0,
            max_damage=30,
            max_frames=220,
            jobs=6,
        ),
        label=f"{label}_cross",
    )
    # 2. Fire 1 Super at west green door and dash into Big Pink (0x9D19)!
    fast_select_weapon(session, 2, label=f"{label}_sel_s")
    s0 = int(session.state.super_missiles)
    fired = False
    for f in range(180):
        st = session.state
        if int(st.room_id) == ROOM_BIG_PINK or int(st.game_state) != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_BIG_PINK, settle_frames=260, label=label)
        if not fired and int(st.super_missiles) == s0:
            hold(session, 1, "LEFT", *(("X",) if f % 4 == 0 else ()), reason=f"{label}_fire_s")
            if int(session.state.super_missiles) < s0:
                fired = True
        else:
            hold(session, 1, "LEFT", "B", *(("Y",) if st.selected_item != 0 else ()), reason=f"{label}_enter")
    raise TimeoutError(f"{label}: never settled in Big Pink 0x9D19: {session.state}")


def play_sn_big_pink_to_pink_hopper(session: ControllerSession) -> SuperMetroidState:
    """R87: Big Pink (0x9D19 -> 0xA130): Farming entry (1240,1419) -> r87 tunnel -> climb -> 1 PB yellow door -> Pink Hopper."""
    label = "sn_rbo_big_pink_to_hopper"
    require_room(session, ROOM_BIG_PINK, label)
    env = session.env
    ensure_beam_ready(session, label=label)

    # 1. Hop onto r88 c71 ledge (x~1136, y=1387), crouch-shoot r87 c69 (C/0B Super block!), morph & roll to c62..63!
    for f in range(45):
        st = session.state
        if int(st.samus_y) <= 1392 and st.vertical_direction == 0 and int(st.samus_x) <= 1152:
            break
        if int(st.samus_x) <= 1190 and st.vertical_direction == 0 and int(st.samus_y) > 1395:
            hold(session, 8, "LEFT", "B", "A", reason=f"{label}_hop_r88")
        else:
            hold(session, 1, "LEFT", "B", reason=f"{label}_to_r88")
    # Crouch facing left (gun y~1398 = dead center of r87!) and fire 1 Super into r87 c69!
    hold(session, 2, "LEFT", reason=f"{label}_face_l")
    hold(session, 2, "DOWN", reason=f"{label}_crouch_c69")
    fast_select_weapon(session, 2, label=f"{label}_sel_s")
    s0 = int(session.state.super_missiles)
    for f in range(45):
        if read_room_tile_type(env, 87, 69) == 0:
            break
        if int(session.state.super_missiles) == s0:
            hold(session, 1, *(("X",) if f % 4 == 0 else ()), reason=f"{label}_fire_c69")
        else:
            hold(session, 1, *(("Y",) if session.state.selected_item != 0 else ()), reason=f"{label}_wait_c69")
    if read_room_tile_type(env, 87, 69) != 0:
        raise RuntimeError(f"{label}: Super did not break r87 c69: {session.state}")
    ensure_beam_ready(session, label=label)
    morph_pose_confirmed(session, label=f"{label}_m1")
    for _ in range(90):
        if int(session.state.samus_x) <= 1055:
            break
        hold(session, 1, "LEFT", reason=f"{label}_roll_c64")
    if not is_morph(session.state.pose):
        morph_pose_confirmed(session, label=f"{label}_m1")
    for _ in range(4):
        if int(session.state.samus_x) <= 958:
            break
        for _ in range(30):
            if int(session.state.samus_x) <= 958:
                break
            hold(session, 1, "LEFT", reason=f"{label}_push_ff")
        if int(session.state.samus_x) <= 958:
            break
        hold(session, 1, "LEFT", "X", reason=f"{label}_bomb_ff")
        for _ in range(62):
            if int(session.state.samus_x) <= 958:
                break
            hold(session, 1, "LEFT", reason=f"{label}_roll_ff")
    if int(session.state.samus_x) > 970:
        raise TimeoutError(f"{label}: failed to clear r87 bomb tunnel: {session.state}")

    # 2. Unmorph and climb c57..61 east shaft up to r73 c57..58 platform (x~928, y~1147) outside yellow PB door (62, 70).
    _stand_if_low(session, label=label)
    ensure_beam_ready(session, label=label)
    here = (int(session.state.samus_x), int(session.state.samus_y))
    play_beam(
        session,
        BeamSpec(
            room=ROOM_BIG_PINK,
            guide=(here, (945, 1340), (945, 1245), (968, 1185), (928, 1147)),
            chords=("-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "L+B+A", "R+B+A", "U"),
            goal="region",
            goal_x=(916, 936),
            goal_y=(1132, 1154),
            goal_grounded=True,
            chunk=3,
            width=180,
            per_cell=20,
            tube=110.0,
            max_drop=96,
            miss_cost=18.0,
            footing_quota=0.25,
            speed_weight=10.0,
            energy_weight=24.0,
            max_damage=8,
            max_frames=260,
            jobs=6,
        ),
        label=f"{label}_climb",
    )

    # 3. Drop 1 Power Bomb on r73 c57..58 platform to open yellow door (62, 70), then beam-hop east into 0xA130!
    morph_pose_confirmed(session, label=f"{label}_pb_morph")
    fast_select_weapon(session, 3, label=f"{label}_sel_pb")
    pb0 = int(session.state.power_bombs)
    for f in range(40):
        if int(session.state.power_bombs) < pb0:
            break
        hold(session, 1, *(("X",) if f % 3 == 0 else ()), reason=f"{label}_lay_pb")
    if int(session.state.power_bombs) >= pb0:
        raise RuntimeError(f"{label}: failed to lay Power Bomb: {session.state}")
    # Stand right away and let beam dodge/wait for the PB blast to pop the yellow cap, then hop into 0xA130!
    _stand_if_low(session, label=label)
    ensure_beam_ready(session, label=label)
    door_cap = _tile_addr(70, 62, 80)
    here = (int(session.state.samus_x), int(session.state.samus_y))
    return play_door_leg(
        session,
        (
            BeamSpec(
                room=ROOM_BIG_PINK,
                guide=(here, (928, 1147), (968, 1140), (1002, 1150)),
                chords=("-", "R", "R+B", "A", "R+A", "R+B+A", "L", "L+A", "L+B"),
                goal="door",
                goal_x=(980, 1024),
                goal_y=(1115, 1190),
                chunk=3,
                width=180,
                per_cell=20,
                tube=120.0,
                speed_weight=8.0,
                energy_weight=24.0,
                max_damage=10,
                max_frames=220,
                jobs=6,
                watch=((door_cap, 0x1000),),
                reward=((door_cap, 0x1000, 0, 140.0),),
            ),
        ),
        ROOM_PINK_HOPPER,
        label=f"{label}_enter",
        keep=4,
        settle_frames=260,
    )


def play_sn_pink_hopper_to_etank(session: ControllerSession) -> SuperMetroidState:
    """R88: Pink Hopper Room (0xA130 -> 0xA15B): dodge entry hopper onto r12 c09, clear 3 Hoppers, 1-Super Gate Glitch -> E-Tank."""
    label = "sn_rbo_pink_hopper_to_etank"
    require_room(session, ROOM_PINK_HOPPER, label)
    env = session.env

    # 1. Immediately climb from entry (39, 392) onto safe grapple block r12 c09 (152, 171) so e2 never clips us!
    here = (int(session.state.samus_x), int(session.state.samus_y))
    play_beam(
        session,
        BeamSpec(
            room=ROOM_PINK_HOPPER,
            guide=(here, (55, 310), (45, 220), (110, 170), (152, 171)),
            chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A"),
            goal="region",
            goal_x=(140, 165),
            goal_y=(160, 176),
            goal_grounded=True,
            chunk=3,
            width=200,
            per_cell=22,
            tube=160.0,
            max_drop=120,
            miss_cost=15.0,
            footing_quota=0.2,
            energy_weight=25.0,
            max_damage=10,
            max_frames=220,
            jobs=6,
        ),
        label=f"{label}_climb_safe",
    )

    # 2. Drop cleanly to floor x~214, step left as e1 & e0 scroll on-screen, kill all 3 Hoppers ($0E50 == 3)
    #    with Supers (~85f, 0 enemy damage + +20E drop from e0 -> E~40!), unlocking both gray doors (22, 30) & (22, 1)!
    fast_select_weapon(session, 2, label=f"{label}_sel_s")
    for _ in range(90):
        st = session.state
        if int(st.samus_y) >= 442 and st.vertical_direction == 0 and st.pose not in (41, 42, 135, 136):
            break
        hold(session, 1, *(("RIGHT",) if int(st.samus_x) < 212 else ("LEFT",) if int(st.samus_x) > 218 else ()), reason=f"{label}_drop")
    hold(session, 2, "LEFT", reason=f"{label}_face_l")
    for f in range(260):
        if read_wram_u16(env, 0x0E50) >= 3:
            break
        e0_hp = read_wram_u16(env, 0x0F8C)
        e1_hp = read_wram_u16(env, 0x0F8C + 0x40)
        e2_hp = read_wram_u16(env, 0x0F8C + 0x80)
        st = session.state
        sx = int(st.samus_x)
        if e1_hp > 0:
            hold(session, 1, *(("X",) if f % 4 == 0 else ()), reason=f"{label}_kill_e1")
        elif sx > 175 and e0_hp > 0:
            hold(session, 1, "LEFT", *(("X",) if f % 4 == 0 else ()), reason=f"{label}_step_e0")
        elif e0_hp > 0:
            hold(session, 1, *(("X",) if f % 4 == 0 else ()), reason=f"{label}_kill_e0")
        elif e2_hp > 0:
            e2x = read_wram_u16(env, 0x0F7A + 0x80)
            want_r = e2x >= sx
            if is_morph(st.pose):
                hold(session, 1, "UP", reason=f"{label}_unmorph_e2")
            elif (st.facing == 8) != want_r:
                hold(session, 2, "RIGHT" if want_r else "LEFT", reason=f"{label}_turn_e2")
            elif abs(e2x - sx) < 32:
                hold(session, 1, "LEFT" if want_r else "RIGHT", "B", reason=f"{label}_back_e2")
            elif st.pose not in (39, 40):
                hold(session, 1, "DOWN", reason=f"{label}_crouch_e2")
                hold(session, 1, reason=f"{label}_crouch_e2_g")
            else:
                hold(session, 1, *(("X",) if f % 4 == 0 else ()), reason=f"{label}_kill_e2")
        else:
            hold(session, 1, reason=f"{label}_wait_kill")
    if read_wram_u16(env, 0x0E50) < 3:
        raise RuntimeError(f"{label}: failed to clear 3 Hoppers ($0E50={read_wram_u16(env, 0x0E50)}): {session.state}")
    _stand_if_low(session, label=label)

    # 3. 1-Super Reverse Blue Gate Glitch on (4, 17) from left wall floor (x=37, y=443)!
    #    Search exact (walk_r, jf) cleanly on a scratch env clone, then replay once into session!
    gate_slot = next(
        (i for i in range(40) if read_wram_u16(env, 0x1C37 + 2 * i) in (0xC836, 0xC82A)),
        None,
    )
    if read_room_tile_type(env, 5, 17) == 0xC:
        if gate_slot is None:
            plms = [(i, hex(read_wram_u16(env, 0x1C37 + 2 * i))) for i in range(40) if read_wram_u16(env, 0x1C37 + 2 * i)]
            raise RuntimeError(f"{label}: gate still closed but no 0xC836/0xC82A PLM: {plms}")
        init_instr = read_wram_u16(env, 0x1D27 + 2 * gate_slot)
        _stand_if_low(session, label=label)
        for _ in range(120):
            st = session.state
            if st.vertical_direction == 0 and int(st.samus_x) <= 38 and int(st.samus_y) >= 435:
                break
            hold(session, 1, "LEFT", "B", reason=f"{label}_to_lwall")
        hold(session, 8, "LEFT", reason=f"{label}_flush_lwall")
        fast_select_weapon(session, 2, label=f"{label}_sel_s_gate")

        a_idle = chord("-")
        a_r = chord("R")
        a_ar = chord("A+r")
        a_arx = chord("A+r+X")
        a_a = chord("A")

        snap_wall = env.em.get_state()
        win_seq: list | None = None
        for walk_r in (4, 6, 8, 10, 12, 14, 16, 18, 2, 0, 20, 22, 24):
            env.em.set_state(snap_wall)
            prefix = []
            for _ in range(walk_r):
                env.em.set_button_mask(a_r, 0); env.em.step(); prefix.append(a_r)
            for _ in range(5):
                env.em.set_button_mask(a_idle, 0); env.em.step(); prefix.append(a_idle)
            snap_pos = env.em.get_state()
            for jf in (10, 11, 9, 12, 8, 13, 14, 7, 15, 16, 6, 17, 18):
                env.em.set_state(snap_pos)
                tail = []
                for _ in range(jf):
                    env.em.set_button_mask(a_ar, 0); env.em.step(); tail.append(a_ar)
                env.em.set_button_mask(a_arx, 0); env.em.step(); tail.append(a_arx)
                for _ in range(48):
                    env.em.set_button_mask(a_a, 0); env.em.step(); tail.append(a_a)
                    env.data.update_ram()
                    if (
                        read_wram_u16(env, 0x1D27 + 2 * gate_slot) != init_instr
                        or read_room_tile_type(env, 5, 17) != 0xC
                    ):
                        win_seq = prefix + tail
                        print(f"[{label}] Reverse Gate Glitch hit: walk_r={walk_r} jf={jf}", flush=True)
                        break
                if win_seq is not None:
                    break
            if win_seq is not None:
                break
        env.em.set_state(snap_wall)
        env.data.update_ram()
        if win_seq is None:
            raise RuntimeError(f"{label}: Reverse Blue Gate Glitch search failed at {session.state}")
        for act in win_seq:
            session.step(act, f"{label}_gg")
        if (
            read_wram_u16(env, 0x1D27 + 2 * gate_slot) == init_instr
            and read_room_tile_type(env, 5, 17) == 0xC
        ):
            raise RuntimeError(f"{label}: Reverse Gate Glitch replay missed: {session.state}")

    # 4a. Wait until gate (5, 17) finishes retracting, climb r12 c09 (152, 171) & pass through open gate to x>=300!
    ensure_beam_ready(session, label=label)
    for _ in range(70):
        if read_room_tile_type(env, 5, 17) == 0:
            break
        hold(session, 1, "LEFT", reason=f"{label}_wait_gate_open")
    here = (int(session.state.samus_x), int(session.state.samus_y))
    play_beam(
        session,
        BeamSpec(
            room=ROOM_PINK_HOPPER,
            guide=(here, (55, 320), (45, 220), (152, 171), (245, 115), (320, 115)),
            chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A"),
            goal="region",
            goal_x=(296, 360),
            goal_y=(64, 150),
            chunk=3,
            width=200,
            per_cell=22,
            tube=140.0,
            max_drop=120,
            miss_cost=16.0,
            footing_quota=0.2,
            speed_weight=10.0,
            energy_weight=18.0,
            max_damage=12,
            max_frames=260,
            jobs=6,
        ),
        label=f"{label}_thru_gate",
    )

    # 4b. Drop straight down right shaft & shoot/enter unlocked east door (22, 30) -> 0xA15B Hopper E-Tank!
    east_cap = _tile_addr(22, 30, 32)
    here = (int(session.state.samus_x), int(session.state.samus_y))
    return play_door_leg(
        session,
        (
            BeamSpec(
                room=ROOM_PINK_HOPPER,
                guide=(here, (360, 260), (430, 390), (492, 390)),
                chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A", "R+X", "R+B+X", "X"),
                goal="door",
                goal_x=(465, 512),
                goal_y=(345, 420),
                chunk=3,
                width=160,
                per_cell=20,
                tube=120.0,
                speed_weight=10.0,
                energy_weight=18.0,
                max_damage=12,
                max_frames=220,
                jobs=6,
                watch=((east_cap, 0x1000),),
                reward=((east_cap, 0x1000, 8, 60.0), (east_cap, 0x1000, 0, 140.0)),
            ),
        ),
        ROOM_PINK_HOPPER_ETANK,
        label=f"{label}_exit",
        keep=4,
        settle_frames=260,
    )


def play_sn_pink_hopper_etank(session: ControllerSession) -> SuperMetroidState:
    """R89: Hopper Energy Tank Room (0xA15B -> 0xA130): grab E-Tank #5 (599/599 HP FULL HEAL!) & exit west."""
    label = "sn_rbo_pink_hopper_etank"
    require_room(session, ROOM_PINK_HOPPER_ETANK, label)
    ensure_beam_ready(session, label=label)
    max_e0 = int(session.state.max_health)

    # 1. Jump right to E-Tank pedestal (11, 9) -> (184, 152), collect (+100 max_E -> 599/599 HP!).
    here = (int(session.state.samus_x), int(session.state.samus_y))
    play_beam(
        session,
        BeamSpec(
            room=ROOM_PINK_HOPPER_ETANK,
            guide=(here, (112, 132), (184, 148)),
            chords=("-", "R", "R+B", "R+A", "R+B+A", "A", "L", "L+A"),
            goal="region",
            goal_words=((0x09C4, 1, max_e0 + 100),),
            goal_x=(155, 215),
            goal_y=(105, 175),
            chunk=2,
            width=120,
            per_cell=16,
            tube=96.0,
            speed_weight=12.0,
            energy_weight=10.0,
            max_damage=12,
            max_frames=160,
            jobs=6,
        ),
        label=f"{label}_grab",
    )
    wait_sn_message(session, label=f"{label}_msg")

    # 2. Jump left back onto west door sill & shoot west blue door (1, 6) -> 0xA130!
    west_cap = _tile_addr(6, 1, 16)
    here = (int(session.state.samus_x), int(session.state.samus_y))
    return play_door_leg(
        session,
        (
            BeamSpec(
                room=ROOM_PINK_HOPPER_ETANK,
                guide=(here, (112, 132), (48, 139), (16, 139)),
                chords=("-", "L", "L+B", "L+A", "L+B+A", "A", "L+X", "L+B+X", "X", "R"),
                goal="door",
                goal_x=(0, 44),
                goal_y=(96, 168),
                chunk=2,
                width=120,
                per_cell=16,
                tube=96.0,
                speed_weight=12.0,
                energy_weight=10.0,
                max_damage=12,
                max_frames=180,
                jobs=6,
                watch=((west_cap, 0x1000),),
                reward=((west_cap, 0x1000, 8, 60.0), (west_cap, 0x1000, 0, 140.0)),
            ),
        ),
        ROOM_PINK_HOPPER,
        label=f"{label}_exit",
        keep=4,
        settle_frames=260,
    )


def play_sn_pink_hopper_return(session: ControllerSession) -> SuperMetroidState:
    """R90: Pink Hopper Room return (0xA130 -> 0x9D19): climb right shaft onto r09 ledge, shoot UP into switch (4,18), exit west."""
    label = "sn_rbo_pink_hopper_return"
    require_room(session, ROOM_PINK_HOPPER, label)
    env = session.env
    ensure_beam_ready(session, label=label)

    # 1. Climb right shaft (c21..29) onto the r09 c18..20 ledge (x=292..324, y=123) directly below switch (4, 18)!
    here = (int(session.state.samus_x), int(session.state.samus_y))
    play_beam(
        session,
        BeamSpec(
            room=ROOM_PINK_HOPPER,
            guide=(here, (455, 310), (455, 220), (370, 120), (304, 123)),
            chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A"),
            goal="region",
            goal_x=(290, 326),
            goal_y=(116, 128),
            goal_grounded=True,
            chunk=3,
            width=200,
            per_cell=22,
            tube=140.0,
            max_drop=120,
            miss_cost=16.0,
            footing_quota=0.2,
            speed_weight=10.0,
            energy_weight=14.0,
            max_damage=35,
            max_frames=240,
            jobs=6,
        ),
        label=f"{label}_climb_ledge",
    )

    # 2. Stand under switch (4, 18) at x~296, shoot straight UP (UP+X, 0 ammo!) until gate (5, 17) opens, walk left past gate!
    for f in range(140):
        if read_room_tile_type(env, 5, 17) == 0:
            break
        sx = int(session.state.samus_x)
        if sx > 300:
            hold(session, 1, "LEFT", reason=f"{label}_al_sw_l")
        elif sx < 292:
            hold(session, 1, "RIGHT", reason=f"{label}_al_sw_r")
        else:
            hold(session, 1, "UP", *(("X",) if f % 6 == 0 else ()), reason=f"{label}_shoot_sw")
    if read_room_tile_type(env, 5, 17) != 0:
        raise TimeoutError(f"{label}: blue gate (5, 17) never opened from right side: {session.state}")
    for _ in range(45):
        if int(session.state.samus_x) <= 252:
            break
        hold(session, 1, "LEFT", "B", reason=f"{label}_pass_gate")

    # 3. Clear the 3 respawned Hoppers ($0E50 == 3) with Missiles (keeps all 4 Supers!) to unlock gray door (22, 1)!
    fast_select_weapon(session, 1, label=f"{label}_sel_m")
    for _ in range(90):
        st = session.state
        if int(st.samus_y) >= 442 and st.vertical_direction == 0 and st.pose not in (41, 42, 135, 136):
            break
        hold(session, 1, *(("RIGHT",) if int(st.samus_x) < 212 else ("LEFT",) if int(st.samus_x) > 218 else ()), reason=f"{label}_drop")
    for f in range(360):
        if read_wram_u16(env, 0x0E50) >= 3:
            break
        alive = [
            (e, read_wram_u16(env, 0x0F7A + e * 0x40), read_wram_u16(env, 0x0F7E + e * 0x40), read_wram_u16(env, 0x0F8C + e * 0x40))
            for e in range(3)
            if read_wram_u16(env, 0x0F8C + e * 0x40) > 0
        ]
        if not alive:
            break
        st = session.state
        sx = int(st.samus_x)
        # Ensure Missiles (or Super/Beam fallback if out of Missiles) are selected!
        if st.missiles > 0 and st.selected_item != 1:
            fast_select_weapon(session, 1, label=f"{label}_resel_m")
            continue
        elif st.missiles == 0 and st.super_missiles > 0 and st.selected_item != 2:
            fast_select_weapon(session, 2, label=f"{label}_resel_s")
            continue
        e, ex, ey, hp = min(alive, key=lambda a: abs(a[1] - sx))
        want_r = ex >= sx
        if is_morph(st.pose):
            hold(session, 1, "UP", reason=f"{label}_unm")
        elif abs(ex - sx) > 105:
            hold(session, 1, "RIGHT" if want_r else "LEFT", "B", *(("X",) if f % 6 == 0 else ()), reason=f"{label}_app")
        elif (st.facing == 8) != want_r:
            hold(session, 2, "RIGHT" if want_r else "LEFT", reason=f"{label}_turn")
        elif e != 0 and ey >= 442 and st.pose not in (39, 40):
            hold(session, 1, "DOWN", reason=f"{label}_cr")
            hold(session, 1, reason=f"{label}_crg")
        elif e == 0 and st.pose in (39, 40) and ey < 438:
            hold(session, 1, "UP", reason=f"{label}_st")
        elif f % 6 == 0:
            hold(session, 1, "X", reason=f"{label}_fire")
        else:
            hold(session, 1, reason=f"{label}_w")
    if read_wram_u16(env, 0x0E50) < 3:
        raise RuntimeError(f"{label}: failed to clear 3 Hoppers on return ($0E50={read_wram_u16(env, 0x0E50)}): {session.state}")
    _stand_if_low(session, label=label)
    ensure_beam_ready(session, label=label)

    # 4. Shoot/enter unlocked west door (22, 1) -> Big Pink (0x9D19)!
    west_cap = _tile_addr(22, 1, 32)
    here = (int(session.state.samus_x), int(session.state.samus_y))
    return play_door_leg(
        session,
        (
            BeamSpec(
                room=ROOM_PINK_HOPPER,
                guide=(here, (110, 420), (50, 390), (18, 390)),
                chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+B+A", "L+X", "L+B+X", "X"),
                goal="door",
                goal_x=(0, 48),
                goal_y=(345, 425),
                chunk=3,
                width=180,
                per_cell=20,
                tube=140.0,
                speed_weight=10.0,
                energy_weight=14.0,
                max_damage=45,
                max_frames=240,
                jobs=6,
                watch=((west_cap, 0x1000),),
                reward=((west_cap, 0x1000, 8, 60.0), (west_cap, 0x1000, 0, 140.0)),
            ),
        ),
        ROOM_BIG_PINK,
        label=f"{label}_exit",
        keep=4,
        settle_frames=260,
    )


def play_sn_big_pink_to_ghz_3a(session: ControllerSession) -> SuperMetroidState:
    """R91: Big Pink (0x9D19 -> 0x9E52): drop from Pink Hopper door (972,1163) to bottom-right GHZ door (62,102, already open!)."""
    label = "sn_rbo_big_pink_to_ghz_3a"
    require_room(session, ROOM_BIG_PINK, label)
    ensure_beam_ready(session, label=label)

    # Drop straight down east shaft c57..61 -> r88 -> west to r92..98 c34..37 chute -> r102..105 -> east to GHZ door (62, 102)!
    # Check tile map r90..105: r92..97 has open chute on c34..37 (x=544..607), r100 is open all across c34..62,
    # r102..105 has solid pillar c43..49 (x=688..799) with open tunnel OVER it on r100 (c43..49 = 0000000)!
    # Wait: look closely at r98..105 we dumped:
    #   r92..97: c34..37 OPEN (x=544..607) -> lands on r100..102!
    #   r100: c34..61 COMPLETELY OPEN (x=544..991)!
    #   r101: c45..47 = 888 (3 tiles), r102: c43..49 = 8888888 -> hop right OVER c43..49 along r100 (y=1600) -> drop onto r105 c50..61 -> door (62, 102)!
    ghz_cap = _tile_addr(102, 62, 80)
    here = (int(session.state.samus_x), int(session.state.samus_y))
    play_beam(
        session,
        BeamSpec(
            room=ROOM_BIG_PINK,
            guide=(here, (945, 1300), (945, 1451), (750, 1451), (576, 1451), (576, 1600)),
            chords=("-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "L+B+A", "R+B+A", "D", "L+X", "X"),
            goal="region",
            goal_x=(544, 620),
            goal_y=(1570, 1650),
            chunk=3,
            width=180,
            per_cell=20,
            tube=140.0,
            speed_weight=10.0,
            energy_weight=14.0,
            max_damage=40,
            max_frames=320,
            jobs=6,
        ),
        label=f"{label}_drop",
    )
    here = (int(session.state.samus_x), int(session.state.samus_y))
    return play_door_leg(
        session,
        (
            BeamSpec(
                room=ROOM_BIG_PINK,
                guide=(here, (670, 1610), (745, 1595), (850, 1675), (960, 1675), (1004, 1675)),
                chords=("-", "L", "R", "R+B", "A", "R+A", "R+B+A", "R+X", "R+B+X", "X", "D", "D+R", "U"),
                goal="door",
                goal_x=(980, 1024),
                goal_y=(1635, 1700),
                chunk=3,
                width=200,
                per_cell=22,
                tube=120.0,
                max_drop=96,
                miss_cost=16.0,
                footing_quota=0.25,
                speed_weight=10.0,
                energy_weight=14.0,
                max_damage=40,
                max_frames=280,
                jobs=6,
                watch=((ghz_cap, 0x1000),),
                reward=((ghz_cap, 0x1000, 8, 60.0), (ghz_cap, 0x1000, 0, 140.0)),
            ),
        ),
        ROOM_GHZ,
        label=f"{label}_ghz",
        keep=4,
        settle_frames=260,
    )


def play_sn_ghz_to_morph_3a(session: ControllerSession) -> SuperMetroidState:
    """R92: Green Hill Zone (0x9E52 -> 0x9E9F): jump east across top gap to yellow PB door (6,30), 1 PB -> Morph Ball Room."""
    label = "sn_rbo_ghz_to_morph_3a"
    require_room(session, ROOM_GHZ, label)
    env = session.env
    ensure_beam_ready(session, label=label)

    # 1. Drop to r21 floor, wall-jump up c23 east wall onto r10 c20..29 ledge (x~456, y=139) outside yellow door (6, 30).
    here = (int(session.state.samus_x), int(session.state.samus_y))
    play_beam(
        session,
        BeamSpec(
            room=ROOM_GHZ,
            guide=(here, (180, 290), (260, 315), (345, 260), (305, 175), (345, 139), (456, 139)),
            chords=("-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "L+B+A", "R+B+A"),
            goal="region",
            goal_x=(430, 474),
            goal_y=(130, 146),
            goal_grounded=True,
            chunk=3,
            width=200,
            per_cell=22,
            tube=140.0,
            max_drop=120,
            miss_cost=16.0,
            footing_quota=0.2,
            speed_weight=10.0,
            energy_weight=14.0,
            max_damage=24,
            max_frames=320,
            jobs=6,
        ),
        label=f"{label}_jump",
    )

    # 2. Morph & lay 1 PB (PB: 3 -> 2) to open yellow door (6, 30), stand & walk east into Morph Ball Room (0x9E9F)!
    morph_pose_confirmed(session, label=f"{label}_morph")
    fast_select_weapon(session, 3, label=f"{label}_sel_pb")
    pb0 = int(session.state.power_bombs)
    for f in range(40):
        if int(session.state.power_bombs) < pb0:
            break
        hold(session, 1, *(("X",) if f % 3 == 0 else ()), reason=f"{label}_lay_pb")
    if int(session.state.power_bombs) >= pb0:
        raise RuntimeError(f"{label}: failed to lay Power Bomb: {session.state}")
    _stand_if_low(session, label=label)
    ensure_beam_ready(session, label=label)
    for _ in range(180):
        st = session.state
        if int(st.room_id) == ROOM_MORPH or int(st.game_state) != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_MORPH, settle_frames=260, label=label)
        if read_room_tile_type(env, 6, 30) == 0:
            hold(session, 1, "RIGHT", "B", reason=f"{label}_enter")
        else:
            hold(session, 1, reason=f"{label}_wait_pb")
    raise TimeoutError(f"{label}: never settled in Morph Ball Room 0x9E9F: {session.state}")


def play_sn_morph_pb_to_cz_3a(session: ControllerSession) -> SuperMetroidState:
    """R93: Morph Ball Room (0x9E9F -> 0x9F11): c08 is pass-through! Jump past hoppers, bomb c30..33, shoot c51..63 -> CZ."""
    label = "sn_rbo_morph_pb_to_cz_3a"
    require_room(session, ROOM_MORPH, label)
    ensure_beam_ready(session, label=label)

    # 1. c08 is fake-wall pass-through (0 PB!). Beam-jump over the 3 Big Sidehoppers straight to c29 (x=468, y=683)!
    here = (int(session.state.samus_x), int(session.state.samus_y))
    play_beam(
        session,
        BeamSpec(
            room=ROOM_MORPH,
            guide=(here, (140, 620), (260, 610), (380, 610), (468, 683)),
            chords=("-", "R", "R+B", "A", "R+A", "R+B+A", "L", "L+A"),
            goal="region",
            goal_x=(448, 476),
            goal_y=(670, 692),
            goal_grounded=True,
            chunk=3,
            width=180,
            per_cell=20,
            tube=140.0,
            speed_weight=12.0,
            energy_weight=18.0,
            max_damage=40,
            max_frames=220,
            jobs=6,
        ),
        label=f"{label}_to_c30",
    )

    # 2. Morph & bomb through r43 c30..33 (F30F, x=480..543) to x>=555!
    morph_pose_confirmed(session, label=f"{label}_m_c30")
    for _ in range(6):
        if int(session.state.samus_x) >= 555:
            break
        for _ in range(25):
            if int(session.state.samus_x) >= 555:
                break
            hold(session, 1, "RIGHT", reason=f"{label}_push_c30")
        if int(session.state.samus_x) >= 555:
            break
        hold(session, 1, "RIGHT", "X", reason=f"{label}_bomb_c30")
        for _ in range(62):
            if int(session.state.samus_x) >= 555:
                break
            hold(session, 1, "RIGHT", reason=f"{label}_roll_c30")
    if int(session.state.samus_x) < 550:
        raise TimeoutError(f"{label}: failed to clear c30..33 bomb tunnel: {session.state}")

    # 3. Unmorph, grab Blue Brinstar Power Bomb at (42, 40) (+5 PB -> 15 max_PB! Zero detour!),
    #    then lay 1 PB against c51..63 (C/09 PB wall!) to blast it open!
    _stand_if_low(session, label=label)
    ensure_beam_ready(session, label=label)
    env = session.env
    pb_max0 = int(session.state.max_power_bombs)
    for f in range(180):
        st = session.state
        if int(st.max_power_bombs) > pb_max0:
            wait_sn_message(session, label=f"{label}_pb_msg")
            break
        sx = int(st.samus_x)
        if sx < 636:
            hold(session, 1, "RIGHT", "B", reason=f"{label}_to_pb_item")
        elif sx > 654:
            hold(session, 1, "LEFT", reason=f"{label}_al_pb_item")
        else:
            hold(session, 1, "RIGHT", "A", reason=f"{label}_grab_pb_item")
    if int(session.state.max_power_bombs) <= pb_max0:
        raise RuntimeError(f"{label}: Blue Brinstar PB (42, 40) not collected: {session.state}")

    # Hop over the c40 pedestal (r43 c40 is solid 8!) and clear c51..63 (208px C/09 PB wall -> 2 PBs cleanly)!
    for _ in range(3):
        for f in range(90):
            st = session.state
            sx = int(st.samus_x)
            if sx >= 1045:
                break
            if 620 <= sx <= 650 and st.vertical_direction == 0:
                hold(session, 10, "RIGHT", "B", "A", reason=f"{label}_hop_c40")
            else:
                hold(session, 1, "RIGHT", "B", reason=f"{label}_to_pbwall")
        if int(session.state.samus_x) >= 1045:
            break
        wall_col = min(63, int(session.state.samus_x) // 16 + 1)
        morph_pose_confirmed(session, label=f"{label}_m_wall")
        fast_select_weapon(session, 3, label=f"{label}_sel_pb")
        pb0 = int(session.state.power_bombs)
        for f in range(40):
            if int(session.state.power_bombs) < pb0:
                break
            hold(session, 1, *(("X",) if f % 3 == 0 else ()), reason=f"{label}_lay_pb")
        if int(session.state.power_bombs) >= pb0:
            raise RuntimeError(f"{label}: failed to lay Power Bomb on c{wall_col}: {session.state}")
        _stand_if_low(session, label=label)
        ensure_beam_ready(session, label=label)
        for _ in range(130):
            if read_room_tile_type(env, 42, wall_col) == 0:
                break
            hold(session, 1, reason=f"{label}_wait_wall")
    if int(session.state.samus_x) < 1040:
        raise TimeoutError(f"{label}: failed to clear c51..63 PB wall: {session.state}")

    # 4. Roll through the Morph Ball tunnel (_MORPH_TUNNEL_BLOCK at x~1209..1360) and dash east to CZ (0x9F11)!
    from super_metroid.routes.rooms.brinstar.morph_loop import (
        _MORPH_EAST_CAP,
        _MORPH_TUNNEL_BLOCK,
        _ROLL_OUT_GUIDE,
        _TO_EAST_DOOR_GUIDE,
    )

    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=ROOM_MORPH,
            guide=((st.samus_x, st.samus_y),) + _ROLL_OUT_GUIDE[1:],
            chords=("D", "R", "R+B", "D+R", "R+X", "R+B+A", "R+A", "U", "A", "-"),
            goal_x=(1340, 1385),
            goal_y=(670, 695),
            goal_grounded=True,
            chunk=2,
            width=140,
            per_cell=16,
            tube=96.0,
            max_frames=380,
            extra_frames=4,
            max_damage=28,
            jobs=6,
            watch=((_MORPH_TUNNEL_BLOCK, 0x1000), (0x0CCE, 1)),
            reward=((_MORPH_TUNNEL_BLOCK, 0x1000, 0, 100.0),),
        ),
        label=f"{label}_roll",
    )
    st = session.state
    return play_door_leg(
        session,
        (
            BeamSpec(
                room=ROOM_MORPH,
                guide=((st.samus_x, st.samus_y),) + tuple(p for p in _TO_EAST_DOOR_GUIDE if p[0] > st.samus_x + 12),
                chords=("R+B", "R+B+A", "R+A", "A", "R", "R+B+X", "R+X", "-"),
                goal="door",
                goal_x=(1990, 2048),
                goal_y=(600, 670),
                chunk=3,
                width=140,
                per_cell=16,
                tube=88.0,
                speed_weight=10.0,
                energy_weight=14.0,
                max_damage=20,
                max_frames=280,
                jobs=6,
                watch=((_MORPH_EAST_CAP, 0x1000),),
                reward=((_MORPH_EAST_CAP, 0x1000, 8, 60.0), (_MORPH_EAST_CAP, 0x1000, 0, 140.0)),
            ),
        ),
        ROOM_CONSTRUCTION,
        label=f"{label}_to_cz",
        keep=4,
        settle_frames=260,
    )


def play_sn_cz_top_to_blue_etank_3a(session: ControllerSession) -> SuperMetroidState:
    """R94: Construction Zone top crossing (0x9F11 -> 0x9F64): sprint straight east through already-open door (6, 14)!"""
    label = "sn_rbo_cz_top_to_blue_etank"
    require_room(session, ROOM_CONSTRUCTION, label)
    ensure_beam_ready(session, label=label)
    east_cap = _tile_addr(6, 14, 16)
    here = (int(session.state.samus_x), int(session.state.samus_y))
    return play_door_leg(
        session,
        (
            BeamSpec(
                room=ROOM_CONSTRUCTION,
                guide=(here, (112, 139), (180, 139), (236, 139)),
                chords=("-", "R", "R+B", "R+A", "R+B+A", "A", "R+X", "R+B+X", "X"),
                goal="door",
                goal_x=(208, 256),
                goal_y=(96, 165),
                chunk=3,
                width=120,
                per_cell=16,
                tube=80.0,
                speed_weight=12.0,
                energy_weight=14.0,
                max_damage=16,
                max_frames=160,
                jobs=6,
                watch=((east_cap, 0x1000),),
                reward=((east_cap, 0x1000, 8, 60.0), (east_cap, 0x1000, 0, 140.0)),
            ),
        ),
        ROOM_BLUE_BRINSTAR_ETANK,
        label=f"{label}_exit",
        keep=4,
        settle_frames=260,
    )


def play_sn_blue_brinstar_ceiling_etank(session: ControllerSession) -> SuperMetroidState:
    """R95: Blue Brinstar Ceiling E-Tank #6 (0x9F64 -> 0x9F11): shoot (34, 28), Hi-Jump grab (699/699 HP!), exit west."""
    label = "sn_rbo_blue_ceiling_etank"
    require_room(session, ROOM_BLUE_BRINSTAR_ETANK, label)
    env = session.env
    ensure_beam_ready(session, label=label)
    max_e0 = int(session.state.max_health)

    # 1. Run east from (39, 645) across main room to x=456 directly underneath hidden E-Tank (34, 28)!
    here = (int(session.state.samus_x), int(session.state.samus_y))
    play_beam(
        session,
        BeamSpec(
            room=ROOM_BLUE_BRINSTAR_ETANK,
            guide=(here, (160, 699), (320, 699), (456, 699)),
            chords=("-", "R", "R+B", "R+A", "R+B+A", "A", "L", "R+X", "R+B+X"),
            goal="region",
            goal_x=(448, 464),
            goal_y=(690, 706),
            goal_grounded=True,
            chunk=3,
            width=120,
            per_cell=16,
            tube=96.0,
            speed_weight=12.0,
            energy_weight=14.0,
            max_damage=20,
            max_frames=200,
            jobs=6,
        ),
        label=f"{label}_to_ceil",
    )

    # 2. Break hidden E-Tank block (34, 28) with UP+X, then Hi-Jump + wall-jump off c35 (x=552) straight into (456, 556)!
    ceil_tile = _tile_addr(34, 28, 48)
    for f in range(45):
        if read_room_tile_type(env, 34, 28) != 0xC:
            break
        sx = int(session.state.samus_x)
        if sx < 454:
            hold(session, 1, "RIGHT", reason=f"{label}_al_r")
        elif sx > 458:
            hold(session, 1, "LEFT", reason=f"{label}_al_l")
        else:
            hold(session, 1, "UP", *(("X",) if f % 5 == 0 else ()), reason=f"{label}_shoot_ceil")
    here = (int(session.state.samus_x), int(session.state.samus_y))
    play_beam(
        session,
        BeamSpec(
            room=ROOM_BLUE_BRINSTAR_ETANK,
            guide=(here, (544, 610), (456, 560)),
            chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A", "U+X", "U+A+X"),
            goal="region",
            goal_words=((0x09C4, 1, max_e0 + 100),),
            goal_x=(430, 485),
            goal_y=(525, 595),
            chunk=2,
            width=220,
            per_cell=26,
            tube=150.0,
            max_drop=120,
            miss_cost=16.0,
            footing_quota=0.2,
            speed_weight=10.0,
            energy_weight=14.0,
            max_damage=40,
            max_frames=220,
            jobs=6,
            watch=((ceil_tile, 0x1000),),
            reward=((ceil_tile, 0x1000, 0, 140.0),),
        ),
        label=f"{label}_grab",
    )
    if int(session.state.max_health) <= max_e0:
        raise RuntimeError(f"{label}: Blue Brinstar Ceiling E-Tank not collected: {session.state}")
    wait_sn_message(session, label=f"{label}_msg")

    # 3. Dash west & exit (38, 1) -> Construction Zone (0x9F11)!
    west_cap = _tile_addr(38, 1, 48)
    here = (int(session.state.samus_x), int(session.state.samus_y))
    return play_door_leg(
        session,
        (
            BeamSpec(
                room=ROOM_BLUE_BRINSTAR_ETANK,
                guide=(here, (300, 699), (140, 699), (56, 651), (20, 651)),
                chords=("-", "L", "L+B", "L+A", "L+B+A", "A", "L+X", "L+B+X", "X"),
                goal="door",
                goal_x=(0, 48),
                goal_y=(605, 668),
                chunk=3,
                width=140,
                per_cell=16,
                tube=96.0,
                speed_weight=12.0,
                energy_weight=14.0,
                max_damage=24,
                max_frames=260,
                jobs=6,
                watch=((west_cap, 0x1000),),
                reward=((west_cap, 0x1000, 8, 60.0), (west_cap, 0x1000, 0, 140.0)),
            ),
        ),
        ROOM_CONSTRUCTION,
        label=f"{label}_exit",
        keep=4,
        settle_frames=260,
    )


def play_sn_pit_return_3a(session: ControllerSession) -> SuperMetroidState:
    """R99: Pit Room revisit (0x975C -> 0x96BA): west door already unlocked from R14 — fast Hi-Jump dash west!"""
    label = "sn_rbo_pit_return_3a"
    require_room(session, ROOM_PIT, label)
    ensure_beam_ready(session, label=label)
    west_cap = _tile_addr(6, 1, 48)
    here = (int(session.state.samus_x), int(session.state.samus_y))
    return play_door_leg(
        session,
        (
            BeamSpec(
                room=ROOM_PIT,
                guide=(here, (600, 150), (380, 150), (160, 150), (20, 139)),
                chords=("-", "L", "L+B", "L+A", "L+B+A", "A", "L+X", "L+B+X", "X", "R"),
                goal="door",
                goal_x=(0, 48),
                goal_y=(96, 168),
                chunk=3,
                width=160,
                per_cell=18,
                tube=120.0,
                speed_weight=12.0,
                energy_weight=16.0,
                max_damage=45,
                max_frames=400,
                jobs=6,
                watch=((west_cap, 0x1000),),
                reward=((west_cap, 0x1000, 8, 60.0), (west_cap, 0x1000, 0, 140.0)),
            ),
        ),
        ROOM_CLIMB,
        label=f"{label}_exit",
        keep=4,
        settle_frames=260,
    )


def play_sn_climb_return_3a(session: ControllerSession) -> SuperMetroidState:
    """R100: Climb Hi-Jump ascent (0x96BA -> 0x92FD): fast 2-leg beam climb up Climb shaft -> top ceiling door to Parlor."""
    label = "sn_rbo_climb_return_3a"
    require_room(session, ROOM_CLIMB, label)
    ensure_beam_ready(session, label=label)
    # 1. Climb bottom half (y=2187 -> y<=1150) using Hi-Jump beam along _ASCENT_LEDGES.
    here = (int(session.state.samus_x), int(session.state.samus_y))
    play_beam(
        session,
        BeamSpec(
            room=ROOM_CLIMB,
            guide=(
                here, (420, 2131), (378, 2011), (330, 1843), (343, 1659),
                (357, 1499), (319, 1347), (360, 1243), (323, 1091),
            ),
            chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A", "L+X", "R+X", "X"),
            goal="region",
            goal_x=(280, 410),
            goal_y=(1020, 1140),
            chunk=3,
            width=180,
            per_cell=20,
            tube=140.0,
            max_drop=120,
            miss_cost=16.0,
            footing_quota=0.25,
            speed_weight=10.0,
            energy_weight=16.0,
            max_damage=45,
            max_frames=420,
            jobs=6,
        ),
        label=f"{label}_bot",
    )
    # 2. Climb top half onto the r07..08 platform (x=352..405, y=84..110) directly under the Parlor ceiling hatch!
    here = (int(session.state.samus_x), int(session.state.samus_y))
    play_beam(
        session,
        BeamSpec(
            room=ROOM_CLIMB,
            guide=(
                here, (353, 987), (316, 835), (361, 731), (322, 579),
                (361, 475), (353, 379), (375, 267), (322, 139), (376, 107),
            ),
            chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A", "L+X", "R+X", "X"),
            goal="region",
            goal_x=(354, 404),
            goal_y=(78, 114),
            goal_grounded=True,
            chunk=3,
            width=200,
            per_cell=22,
            tube=140.0,
            max_drop=120,
            miss_cost=16.0,
            footing_quota=0.25,
            speed_weight=10.0,
            energy_weight=16.0,
            max_damage=45,
            max_frames=540,
            jobs=6,
        ),
        label=f"{label}_top",
    )
    # 3. Shoot straight UP into ceiling door cap (2, 22), wait for cap to open, Hi-Jump straight UP into Parlor (0x92FD)!
    env = session.env
    for f in range(180):
        st = session.state
        if int(st.room_id) == ROOM_PARLOR or int(st.game_state) != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_PARLOR, settle_frames=260, label=label)
        sx = int(st.samus_x)
        if sx < 368:
            hold(session, 1, "RIGHT", reason=f"{label}_cen_r")
        elif sx > 392:
            hold(session, 1, "LEFT", reason=f"{label}_cen_l")
        elif read_room_tile_type(env, 2, 22) != 0:
            hold(session, 1, "UP", *(("X",) if f % 6 == 0 else ()), reason=f"{label}_shoot_top")
        else:
            hold(session, 1, "A", reason=f"{label}_jump_top")
    raise TimeoutError(f"{label}: never settled in Parlor 0x92FD: {session.state}")


def play_sn_landing_refill_to_tube(session: ControllerSession) -> SuperMetroidState:
    """R102: Landing Site (0x91F8 -> 0x95D4): Gunship FULL REFILL (699E, 100R, 30M, 15S, 15PB!) -> east tunnel -> Tube."""
    from super_metroid.routes.controller_common import place_power_bomb

    label = "sn_rbo_landing_to_tube"
    require_room(session, ROOM_LANDING_SITE, label)
    env = session.env
    ensure_beam_ready(session, label=label)

    # 1. Dash east onto Gunship hatch (1152, 1088) and take FULL refill (E=699, R=100, M=30, S=15, PB=15!).
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=ROOM_LANDING_SITE,
            guide=((st.samus_x, st.samus_y), (180, 1210), (450, 1220), (720, 1220), (920, 1185), (1040, 1135), (1152, 1088)),
            chords=("R+B", "R+B+A", "R+A", "A", "R", "L", "-"),
            goal_x=(1140, 1164),
            goal_y=(1080, 1094),
            goal_grounded=True,
            chunk=3,
            width=120,
            per_cell=14,
            tube=96.0,
            max_frames=360,
            extra_frames=4,
            max_damage=24,
            jobs=6,
        ),
        label=f"{label}_to_ship",
    )
    _gunship_refill(session, label=label)
    ensure_beam_ready(session, label=label)

    # 2. Run east off ship to the bomb tunnel (r74..76 c106..117, x~1696..1887), blow open with 1 PB (PB: 15 -> 14)!
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=ROOM_LANDING_SITE,
            guide=((st.samus_x, st.samus_y), (1260, 1150), (1440, 1215), (1685, 1215)),
            chords=("-", "R", "R+B", "R+A", "R+B+A", "A", "L"),
            goal="region",
            goal_x=(1660, 1715),
            goal_y=(1180, 1230),
            chunk=3,
            width=140,
            per_cell=16,
            tube=110.0,
            speed_weight=12.0,
            energy_weight=12.0,
            max_damage=24,
            max_frames=260,
            jobs=6,
        ),
        label=f"{label}_to_tun",
    )
    if read_room_tile_type(env, 74, 107) != 0 or read_room_tile_type(env, 74, 110) != 0:
        place_power_bomb(session, label=f"{label}_pb", cancel_beam=True)
        for _ in range(160):
            if read_room_tile_type(env, 74, 107) == 0 and read_room_tile_type(env, 74, 110) == 0:
                break
            hold(session, 1, reason=f"{label}_wait_pb")
        # If the far east blocks (c115..117) survived outside 1 PB radius, roll right & finish with 1 regular bomb!
        for _ in range(4):
            for _ in range(45):
                if int(session.state.samus_x) >= 1910:
                    break
                hold(session, 1, "RIGHT", reason=f"{label}_roll_tun")
            if int(session.state.samus_x) >= 1910:
                break
            hold(session, 1, "RIGHT", "X", reason=f"{label}_bomb_tun")
            for _ in range(60):
                if int(session.state.samus_x) >= 1910:
                    break
                hold(session, 1, "RIGHT", reason=f"{label}_roll_tun2")
        _stand_if_low(session, label=label)
    ensure_beam_ready(session, label=label)

    # 3. Sprint east to green Super door (70, 142), fire 1 Super (S: 15 -> 14), enter Crateria Tube (0x95D4)!
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=ROOM_LANDING_SITE,
            guide=((st.samus_x, st.samus_y), (2050, 1215), (2180, 1180), (2248, 1163)),
            chords=("-", "R", "R+B", "R+A", "R+B+A", "A", "L"),
            goal="region",
            goal_x=(2225, 2266),
            goal_y=(1135, 1172),
            goal_grounded=True,
            chunk=3,
            width=140,
            per_cell=16,
            tube=120.0,
            speed_weight=12.0,
            energy_weight=12.0,
            max_damage=24,
            max_frames=220,
            jobs=6,
        ),
        label=f"{label}_to_door",
    )
    fast_select_weapon(session, 2, label=f"{label}_sel_s")
    s0 = int(session.state.super_missiles)
    fired = False
    for f in range(180):
        st = session.state
        if int(st.room_id) == ROOM_CRATERIA_TUBE or int(st.game_state) != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_CRATERIA_TUBE, settle_frames=260, label=label)
        if not fired and int(st.super_missiles) == s0:
            hold(session, 1, "RIGHT", *(("X",) if f % 4 == 0 else ()), reason=f"{label}_fire_s")
            if int(session.state.super_missiles) < s0:
                fired = True
        else:
            hold(session, 1, "RIGHT", "B", *(("Y",) if st.selected_item != 0 else ()), reason=f"{label}_enter")
    raise TimeoutError(f"{label}: never settled in Crateria Tube 0x95D4: {session.state}")


def play_sn_tube_to_kihunter_3a(session: ControllerSession) -> SuperMetroidState:
    """R103: Crateria Tube (0x95D4 -> 0x948C): fast dash east into Crateria Kihunter Room."""
    label = "sn_rbo_tube_to_kihunter_3a"
    require_room(session, ROOM_CRATERIA_TUBE, label)
    ensure_beam_ready(session, label=label)
    for f in range(180):
        st = session.state
        if int(st.room_id) == ROOM_CRATERIA_KIHUNTER or int(st.game_state) != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_CRATERIA_KIHUNTER, settle_frames=260, label=label)
        hold(session, 1, "RIGHT", "B", *(("X",) if f % 6 == 0 else ()), reason=f"{label}_dash")
    raise TimeoutError(f"{label}: never settled in Kihunter 0x948C: {session.state}")


def play_sn_kihunter_to_red_elevator_3a(session: ControllerSession) -> SuperMetroidState:
    """R104: Crateria Kihunter (0x948C -> 0x962A): cross east, bomb r13 c23..24 floor, drop down shaft -> Red Elevator."""
    label = "sn_rbo_kihunter_to_red_elev"
    require_room(session, ROOM_CRATERIA_KIHUNTER, label)
    env = session.env
    ensure_beam_ready(session, label=label)

    # 1. Cross east across top floor to stand directly on r13 c23..24 (x=368..399, y~187).
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=ROOM_CRATERIA_KIHUNTER,
            guide=((st.samus_x, st.samus_y), (160, 165), (290, 175), (384, 187)),
            chords=("-", "R", "R+B", "R+A", "R+B+A", "A", "L", "R+X", "R+B+X"),
            goal="region",
            goal_x=(368, 400),
            goal_y=(160, 200),
            goal_grounded=True,
            chunk=3,
            width=160,
            per_cell=18,
            tube=110.0,
            speed_weight=12.0,
            energy_weight=14.0,
            max_damage=35,
            max_frames=240,
            jobs=6,
        ),
        label=f"{label}_to_shaft",
    )

    # 2. Morph & bomb r13 c23..24 (C5), then beam-drop down Kihunter shaft (reverse of _CLIMB_GUIDE) into r47 floor door -> 0x962A!
    from super_metroid.routes.rooms.wrecked_ship.moat import _CLIMB_GUIDE

    morph_pose_confirmed(session, label=f"{label}_morph")
    for attempt in range(4):
        if int(session.state.samus_y) >= 240:
            break
        hold(session, 1, "X", reason=f"{label}_bomb_{attempt}")
        for _ in range(70):
            if int(session.state.samus_y) >= 240:
                break
            sx = int(session.state.samus_x)
            if sx < 376:
                hold(session, 1, "RIGHT", reason=f"{label}_cen_r")
            elif sx > 392:
                hold(session, 1, "LEFT", reason=f"{label}_cen_l")
            else:
                hold(session, 1, reason=f"{label}_wait_b")
    _stand_if_low(session, label=label)
    ensure_beam_ready(session, label=label)
    st = session.state
    rev_k = tuple(p for p in reversed(_CLIMB_GUIDE) if p[1] > st.samus_y + 12) + ((384, 700),)
    play_beam(
        session,
        BeamSpec(
            room=ROOM_CRATERIA_KIHUNTER,
            guide=((st.samus_x, st.samus_y),) + rev_k,
            chords=("-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "L+B+A", "R+B+A", "D", "U"),
            goal="region",
            goal_x=(354, 412),
            goal_y=(680, 718),
            goal_grounded=True,
            chunk=3,
            width=160,
            per_cell=18,
            tube=140.0,
            speed_weight=12.0,
            energy_weight=14.0,
            max_damage=40,
            max_frames=320,
            jobs=6,
        ),
        label=f"{label}_drop",
    )
    # 3. Lay 1 Power Bomb on yellow floor door (45, 22) (PLM 0xC866) & drop straight into Red Brinstar Elevator (0x962A)!
    from super_metroid.routes.controller_common import place_power_bomb

    place_power_bomb(session, label=f"{label}_door_pb", cancel_beam=True)
    for _ in range(200):
        st = session.state
        if int(st.room_id) == ROOM_RED_BRINSTAR_ELEVATOR or int(st.game_state) != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_RED_BRINSTAR_ELEVATOR, settle_frames=260, label=label)
        sx = int(st.samus_x)
        if sx < 372:
            hold(session, 1, "RIGHT", reason=f"{label}_al_dr")
        elif sx > 396:
            hold(session, 1, "LEFT", reason=f"{label}_al_dl")
        else:
            hold(session, 1, reason=f"{label}_door_wait")
    raise TimeoutError(f"{label}: never settled in Red Brinstar Elevator 0x962A: {session.state}")


def play_sn_red_elevator_to_caterpillar_3a(session: ControllerSession) -> SuperMetroidState:
    """R105: Red Brinstar Elevator (0x962A -> 0xA322): drop past r07 divider onto elevator pad & ride DOWN to Caterpillar."""
    label = "sn_rbo_red_elev_to_cat"
    require_room(session, ROOM_RED_BRINSTAR_ELEVATOR, label)
    _stand_if_low(session, label=label)
    ensure_beam_ready(session, label=label)

    # 1. Step around r07 c06..09 platform (x=96..159) and stand on elevator pad (x=122..134, y~165..185).
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=ROOM_RED_BRINSTAR_ELEVATOR,
            guide=((st.samus_x, st.samus_y), (175, 115), (175, 165), (128, 175)),
            chords=("-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "U"),
            goal="region",
            goal_x=(118, 138),
            goal_y=(155, 195),
            goal_grounded=True,
            chunk=2,
            width=120,
            per_cell=16,
            tube=96.0,
            speed_weight=10.0,
            energy_weight=10.0,
            max_damage=16,
            max_frames=180,
            jobs=6,
        ),
        label=f"{label}_to_pad",
    )

    # 2. Center on elevator pad ($0E16 == 1) and press DOWN to ride to Caterpillar Room (0xA322)!
    for _ in range(700):
        st = session.state
        if int(st.room_id) == ROOM_CATERPILLAR:
            if st.game_state == 8 and not st.door_transition:
                return st
            hold(session, 1, reason=f"{label}_settle")
        elif int(st.room_id) != ROOM_RED_BRINSTAR_ELEVATOR:
            break
        elif st.pose == 0 or st.game_state in (9, 11) or int(st.samus_y) > 205:
            hold(session, 1, reason=f"{label}_ride")
        elif read_wram_u16(session.env, 0x0E16) == 1 and not (st.velocity_x or st.momentum_x):
            hold(session, 1, "DOWN", reason=f"{label}_board")
        elif int(st.samus_x) > 131:
            hold(session, 1, "LEFT", reason=f"{label}_cen_l")
        elif int(st.samus_x) < 125:
            hold(session, 1, "RIGHT", reason=f"{label}_cen_r")
        else:
            hold(session, 1, "L", reason=f"{label}_brake")
    raise TimeoutError(f"{label}: Red Brinstar elevator descent timed out: {session.state}")


def play_sn_caterpillar_to_hellway_3a(session: ControllerSession) -> SuperMetroidState:
    """R106: Caterpillar Room (0xA322 -> 0xA2F7): ride elevator down, drop shaft to r86 west door -> Hellway."""
    from super_metroid.routes.controller_common import place_power_bomb
    from super_metroid.routes.rooms.wrecked_ship.alpha_pb_escape import (
        _CATERPILLAR_GUIDE_UPPER,
        _caterpillar_climb_legs,
    )

    label = "sn_rbo_cat_to_hellway_3a"
    require_room(session, ROOM_CATERPILLAR, label)
    env = session.env
    # 1. Wait for elevator to reach Caterpillar platform (pose != 0).
    for _ in range(420):
        st = session.state
        if st.game_state == 8 and not st.door_transition and st.pose != 0 and int(st.samus_y) >= 120:
            break
        hold(session, 1, reason=f"{label}_elev")
    ensure_beam_ready(session, label=label)

    # 2. Drop down Caterpillar shaft (reverse of R60 climb!) to r86..89 floor (x=36..80, y=1419) outside Hellway door!
    lower, _ = _caterpillar_climb_legs()
    rev_guide = tuple(reversed(_CATERPILLAR_GUIDE_UPPER)) + tuple(reversed(lower.guide))
    st = session.state
    drop_guide = ((st.samus_x, st.samus_y),) + tuple(p for p in rev_guide if p[1] > st.samus_y + 20) + ((48, 1419),)
    # Split mid-shaft at y~850 so beam stays fast & focused.
    mid_guide = ((st.samus_x, st.samus_y),) + tuple(p for p in rev_guide if st.samus_y + 20 < p[1] <= 900) + ((110, 860),)
    play_beam(
        session,
        BeamSpec(
            room=ROOM_CATERPILLAR,
            guide=mid_guide,
            chords=("-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "L+B+A", "R+B+A", "D", "X"),
            goal="region",
            goal_x=(32, 240),
            goal_y=(820, 940),
            chunk=3,
            width=180,
            per_cell=20,
            tube=140.0,
            speed_weight=10.0,
            energy_weight=14.0,
            max_damage=45,
            max_frames=360,
            jobs=6,
        ),
        label=f"{label}_drop_top",
    )
    st = session.state
    bot_guide = ((st.samus_x, st.samus_y),) + tuple(p for p in rev_guide if p[1] > st.samus_y + 20) + ((48, 1419),)
    play_beam(
        session,
        BeamSpec(
            room=ROOM_CATERPILLAR,
            guide=bot_guide,
            chords=("-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "L+B+A", "R+B+A", "D", "X"),
            goal="region",
            goal_x=(32, 85),
            goal_y=(1390, 1428),
            goal_grounded=True,
            chunk=3,
            width=180,
            per_cell=20,
            tube=140.0,
            speed_weight=10.0,
            energy_weight=14.0,
            max_damage=45,
            max_frames=360,
            jobs=6,
        ),
        label=f"{label}_drop_bot",
    )

    # 3. Open west door (86, 1): try beam first (already opened from Hellway in R57?); if yellow PB cap, lay 1 PB!
    if read_room_tile_type(env, 86, 1) == 0xC:
        hold(session, 2, "LEFT", reason=f"{label}_face_l")
        hold(session, 2, "LEFT", "X", reason=f"{label}_test_beam")
        hold(session, 15, reason=f"{label}_test_wait")
        if read_room_tile_type(env, 86, 1) == 0xC:
            place_power_bomb(session, label=f"{label}_pb_door", cancel_beam=True)
            _stand_if_low(session, label=label)
            ensure_beam_ready(session, label=label)
            for _ in range(140):
                if read_room_tile_type(env, 86, 1) == 0:
                    break
                hold(session, 1, reason=f"{label}_wait_pb_door")
    for f in range(140):
        st = session.state
        if int(st.room_id) == ROOM_HELLWAY or int(st.game_state) != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_HELLWAY, settle_frames=260, label=label)
        hold(session, 1, "LEFT", "B", *(("X",) if f % 6 == 0 else ()), reason=f"{label}_exit")
    raise TimeoutError(f"{label}: never settled in Hellway 0xA2F7: {session.state}")


def play_sn_hellway_to_red_tower_3a(session: ControllerSession) -> SuperMetroidState:
    """R107: Hellway (0xA2F7 -> 0xA253): fast dash west into Red Tower top-right."""
    label = "sn_rbo_hellway_to_red_3a"
    require_room(session, ROOM_HELLWAY, label)
    ensure_beam_ready(session, label=label)
    west_cap = _tile_addr(6, 1, 48)
    st = session.state
    return play_door_leg(
        session,
        (
            BeamSpec(
                room=ROOM_HELLWAY,
                guide=((st.samus_x, st.samus_y), (520, 140), (260, 140), (20, 139)),
                chords=("-", "L", "L+B", "L+A", "L+B+A", "A", "L+X", "L+B+X", "X"),
                goal="door",
                goal_x=(0, 48),
                goal_y=(96, 168),
                chunk=3,
                width=140,
                per_cell=16,
                tube=110.0,
                speed_weight=12.0,
                energy_weight=14.0,
                max_damage=45,
                max_frames=360,
                jobs=6,
                watch=((west_cap, 0x1000),),
                reward=((west_cap, 0x1000, 8, 60.0), (west_cap, 0x1000, 0, 140.0)),
            ),
        ),
        ROOM_RED_TOWER,
        label=f"{label}_exit",
        keep=4,
        settle_frames=260,
    )


def play_sn_red_tower_top_to_sloaters_3a(session: ControllerSession) -> SuperMetroidState:
    """R108: Red Tower top-right -> bomb r10 c07..08 floor -> bottom-left Sloaters Energy Recharge (0xA253 -> 0xA618)."""
    label = "sn_rbo_red_top_to_sloaters"
    require_room(session, ROOM_RED_TOWER, label)
    ensure_beam_ready(session, label=label)
    # 1. Run left to r10 c07..08 (x=112..143, C5 shot/bomb blocks!), morph & bomb through -> drop into main shaft!
    for _ in range(90):
        st = session.state
        if int(st.samus_x) <= 132 and st.vertical_direction == 0:
            break
        hold(session, 1, "LEFT", "B", reason=f"{label}_to_c07")
    morph_pose_confirmed(session, label=f"{label}_morph_c07")
    for attempt in range(4):
        if int(session.state.samus_y) >= 200:
            break
        hold(session, 1, "X", reason=f"{label}_bomb_c07_{attempt}")
        for _ in range(65):
            if int(session.state.samus_y) >= 200:
                break
            sx = int(session.state.samus_x)
            if sx < 122:
                hold(session, 1, "RIGHT", reason=f"{label}_al_r")
            elif sx > 134:
                hold(session, 1, "LEFT", reason=f"{label}_al_l")
            else:
                hold(session, 1, reason=f"{label}_wait_b")
    _stand_if_low(session, label=label)
    ensure_beam_ready(session, label=label)
    # 2. Drop down top half (y~200 -> y~1080) then bottom half into already-open Sloaters door (118, 1)!
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=ROOM_RED_TOWER,
            guide=((st.samus_x, st.samus_y), (128, 450), (128, 760), (128, 1080)),
            chords=("-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "D"),
            goal="region",
            goal_x=(32, 224),
            goal_y=(1020, 1180),
            chunk=3,
            width=160,
            per_cell=18,
            tube=140.0,
            speed_weight=12.0,
            energy_weight=14.0,
            max_damage=45,
            max_frames=360,
            jobs=6,
        ),
        label=f"{label}_top",
    )
    # 3. Drop through mid/lower Red Tower to r102 shot blocks (y=1611), break r102/r104, drop to bottom (y=2443) -> Sloaters!
    _stand_if_low(session, label=label)
    ensure_beam_ready(session, label=label)
    for _ in range(320):
        st = session.state
        if int(st.samus_y) >= 1605 and st.vertical_direction == 0:
            break
        if int(st.samus_y) < 1200:
            d = "RIGHT"
        elif int(st.samus_y) < 1410:
            d = "LEFT" if int(st.samus_x) > 96 else None
        elif int(st.samus_y) < 1510:
            d = "RIGHT" if int(st.samus_x) < 126 else ("LEFT" if int(st.samus_x) > 132 else None)
        else:
            d = "RIGHT" if int(st.samus_x) < 155 else ("LEFT" if int(st.samus_x) > 162 else None)
        hold(session, 1, *((d, "B") if d else ()), reason=f"{label}_drop1")
    for _ in range(90):
        st = session.state
        if 150 <= int(st.samus_x) <= 164 and st.vertical_direction == 0:
            break
        if int(st.samus_x) < 150:
            hold(session, 1, "RIGHT", "B", *(("A",) if 110 <= int(st.samus_x) <= 125 and st.vertical_direction == 0 else ()), reason=f"{label}_al_r2")
        else:
            hold(session, 1, "LEFT", "B", reason=f"{label}_al_l2")
    morph_pose_confirmed(session, label=f"{label}_m_r102")
    for attempt in range(5):
        if int(session.state.samus_y) >= 1690:
            break
        hold(session, 1, "X", reason=f"{label}_bomb_r102_{attempt}")
        for _ in range(65):
            if int(session.state.samus_y) >= 1690:
                break
            sx = int(session.state.samus_x)
            if sx < 152:
                hold(session, 1, "RIGHT", reason=f"{label}_b_r")
            elif sx > 162:
                hold(session, 1, "LEFT", reason=f"{label}_b_l")
            else:
                hold(session, 1, reason=f"{label}_b_w")
    _stand_if_low(session, label=label)
    for _ in range(280):
        st = session.state
        if int(st.samus_y) >= 2435 and st.vertical_direction == 0:
            break
        if int(st.samus_y) < 1775:
            d = "LEFT" if int(st.samus_x) > 98 else ("RIGHT" if int(st.samus_x) < 90 else None)
        elif int(st.samus_y) < 1905:
            d = "RIGHT" if int(st.samus_x) < 148 else ("LEFT" if int(st.samus_x) > 160 else None)
        elif int(st.samus_y) < 2140:
            d = "RIGHT" if int(st.samus_x) < 165 else None
        else:
            d = "LEFT" if int(st.samus_x) > 55 else None
        hold(session, 1, *((d, "B") if d else ()), reason=f"{label}_drop2")
    # Bottom-right Bat Room door (east at y=2443) is ALREADY OPEN -> dash east straight into 0xA3DD!
    ensure_beam_ready(session, label=label)
    for f in range(180):
        st = session.state
        if int(st.room_id) == ROOM_BAT or int(st.game_state) != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_BAT, settle_frames=260, label=label)
        hold(session, 1, "RIGHT", "B", *(("X",) if f % 6 == 0 else ()), reason=f"{label}_enter_bat")
    raise TimeoutError(f"{label}: never settled in Bat Room 0xA3DD: {session.state}")


def play_sn_below_spazer_top_to_bat_3a(session: ControllerSession) -> SuperMetroidState:
    """R112: Below Spazer top (0xA408 -> 0xA3DD): climb to r06 c08, bomb shaft drop, exit west -> Bat Room (for Sloaters top-off!)."""
    label = "sn_rbo_below_spazer_to_bat_3a"
    require_room(session, ROOM_BELOW_SPAZER, label)
    _stand_if_low(session, label=label)
    ensure_beam_ready(session, label=label)
    env = session.env

    b_c9 = _tile_addr(6, 9, 32)
    b_west_door = _tile_addr(22, 1, 32)
    st = session.state
    top_guide = (
        ((st.samus_x, st.samus_y), (420, 139), (340, 100), (268, 91), (200, 105), (136, 105))
        if int(st.samus_x) >= 420
        else ((st.samus_x, st.samus_y), (290, 155), (275, 91), (200, 105), (136, 105))
    )
    play_beam(
        session,
        BeamSpec(
            room=ROOM_BELOW_SPAZER,
            guide=top_guide,
            chords=("-", "L", "R", "A", "X", "L+B", "R+B", "L+A", "R+A", "L+B+A", "R+B+A", "L+X", "L+B+X", "L+A+X", "D", "L+D"),
            goal_x=(128, 144),
            goal_y=(96, 114),
            chunk=2,
            width=220,
            per_cell=26,
            tube=120.0,
            speed_weight=12.0,
            energy_weight=14.0,
            max_damage=24,
            max_frames=200,
            jobs=6,
            watch=((b_c9, 0x1000),),
            reward=((b_c9, 0x1000, 0, 180.0),),
        ),
        label=f"{label}_top",
    )

    morph_pose_confirmed(session, label=f"{label}_morph")
    bombed_at: int | None = None
    for f in range(230):
        st = session.state
        if int(st.samus_y) >= 390 and st.vertical_direction == 0:
            break
        if int(st.samus_y) < 140:
            if int(st.samus_x) > 136:
                hold(session, 1, "LEFT", reason=f"{label}_al_l")
            elif int(st.samus_x) < 132:
                hold(session, 1, "RIGHT", reason=f"{label}_al_r")
            elif bombed_at is None or (f - bombed_at >= 65 and read_room_tile_type(env, 7, 8) != 0):
                hold(session, 1, "X", reason=f"{label}_bomb")
                bombed_at = f
            else:
                hold(session, 1, reason=f"{label}_wait_b")
        else:
            if int(st.samus_y) >= 312 and int(st.samus_x) > 65:
                hold(session, 1, "LEFT", "B", reason=f"{label}_steer_l")
            else:
                hold(session, 1, reason=f"{label}_fall")
    _stand_if_low(session, label=label)
    ensure_beam_ready(session, label=label)
    st = session.state
    return play_door_leg(
        session,
        (
            BeamSpec(
                room=ROOM_BELOW_SPAZER,
                guide=((st.samus_x, st.samus_y), (110, 395), (50, 395), (16, 395)),
                chords=("-", "L", "L+B", "L+A", "L+B+A", "A", "L+X", "L+B+X", "X", "R"),
                goal="door",
                goal_x=(0, 48),
                goal_y=(340, 425),
                chunk=3,
                width=180,
                per_cell=20,
                tube=120.0,
                speed_weight=12.0,
                energy_weight=14.0,
                max_damage=40,
                max_frames=260,
                jobs=6,
                watch=((b_west_door, 0x1000),),
                reward=((b_west_door, 0x1000, 8, 60.0), (b_west_door, 0x1000, 0, 160.0)),
            ),
        ),
        ROOM_BAT,
        label=f"{label}_exit",
        keep=4,
        settle_frames=260,
    )


def play_sn_bat_to_red_3a(session: ControllerSession) -> SuperMetroidState:
    """R113: Bat Room -> Red Tower bottom (0xA3DD -> 0xA253) fast dash west (Act 3A Sloaters top-off)."""
    label = "sn_rbo_bat_to_red_3a"
    require_room(session, ROOM_BAT, label)
    ensure_beam_ready(session, label=label)
    west_cap = _tile_addr(6, 1, 32)
    st = session.state
    return play_door_leg(
        session,
        (
            BeamSpec(
                room=ROOM_BAT,
                guide=((st.samus_x, st.samus_y), (340, 140), (180, 140), (18, 139)),
                chords=("-", "L", "L+B", "L+A", "L+B+A", "A", "L+X", "L+B+X", "X", "R"),
                goal="door",
                goal_x=(0, 48),
                goal_y=(96, 168),
                chunk=3,
                width=160,
                per_cell=18,
                tube=120.0,
                speed_weight=12.0,
                energy_weight=14.0,
                max_damage=35,
                max_frames=360,
                jobs=6,
                watch=((west_cap, 0x1000),),
                reward=((west_cap, 0x1000, 8, 60.0), (west_cap, 0x1000, 0, 140.0)),
            ),
        ),
        ROOM_RED_TOWER,
        label=f"{label}_exit",
        keep=4,
        settle_frames=260,
    )


def play_sn_bat_to_below_spazer_3a(session: ControllerSession) -> SuperMetroidState:
    """R111: Bat Room (0xA3DD -> 0xA408): fast heat-safe sprint east across Bat Room into Below Spazer."""
    label = "sn_rbo_bat_to_below_spazer_3a"
    require_room(session, ROOM_BAT, label)
    ensure_beam_ready(session, label=label)
    east_cap = _tile_addr(6, 30, 32)
    st = session.state
    return play_door_leg(
        session,
        (
            BeamSpec(
                room=ROOM_BAT,
                guide=((st.samus_x, st.samus_y), (180, 140), (350, 140), (492, 139)),
                chords=with_pumps(("-", "R", "R+B", "R+A", "R+B+A", "A", "R+X", "R+B+X", "X")),
                goal="door",
                goal_x=(465, 512),
                goal_y=(96, 168),
                chunk=2,
                width=180,
                per_cell=20,
                tube=100.0,
                speed_weight=14.0,
                energy_weight=25.0,
                max_damage=16,
                max_frames=210,
                jobs=6,
                watch=((east_cap, 0x1000),),
                reward=((east_cap, 0x1000, 8, 60.0), (east_cap, 0x1000, 0, 140.0)),
            ),
        ),
        ROOM_BELOW_SPAZER,
        label=f"{label}_exit",
        keep=4,
        settle_frames=260,
    )


def play_sn_spazer_collect_3a(session: ControllerSession) -> SuperMetroidState:
    """R113: Spazer Room (0xA447 -> 0xA408): heat-safe Spazer collect (beams |= 0x0004) + fast beam exit west."""
    from super_metroid.routes.rooms.spazer.geometry import has_spazer

    label = "sn_rbo_spazer_collect_3a"
    require_room(session, ROOM_SPAZER, label)
    _stand_if_low(session, label=label)
    ensure_beam_ready(session, label=label)
    if not has_spazer(session.state):
        for f in range(180):
            st = session.state
            if has_spazer(st):
                break
            hold(session, 1, "RIGHT", "B", *(("X",) if f % 5 == 0 else ()), reason=f"{label}_grab")
    if not has_spazer(session.state):
        raise RuntimeError(f"{label}: Spazer not collected: {session.state}")
    wait_sn_message(session, label=f"{label}_msg")
    door_cap = _tile_addr(6, 1, 16)
    st = session.state
    play_door_leg(
        session,
        (
            BeamSpec(
                room=ROOM_SPAZER,
                guide=((st.samus_x, st.samus_y), (110, 145), (56, 139), (16, 139)),
                chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B", "L+X", "L+B+X", "L+A+X", "X"),
                goal="door",
                goal_x=(0, 42),
                goal_y=(96, 168),
                chunk=2,
                width=180,
                per_cell=22,
                tube=100.0,
                speed_weight=10.0,
                energy_weight=12.0,
                max_damage=24,
                max_frames=180,
                jobs=6,
                watch=((door_cap, 0x1000),),
                reward=((door_cap, 0x1000, 8, 60.0), (door_cap, 0x1000, 0, 140.0)),
            ),
        ),
        ROOM_BELOW_SPAZER,
        label=f"{label}_exit",
        keep=4,
        settle_frames=260,
    )
    for _ in range(8):
        st = session.state
        if int(st.room_id) != ROOM_BELOW_SPAZER or (st.vertical_direction == 0 and int(st.samus_x) <= 474):
            break
        hold(session, 1, "LEFT", "B", reason=f"{label}_clear_door")
    return session.state


def play_sn_below_spazer_top_to_west_3a(session: ControllerSession) -> SuperMetroidState:
    """R114: Below Spazer top (0xA408 -> 0xCF54): heat-safe climb to r06 c08, bomb shaft drop, exit east -> West Tunnel."""
    label = "sn_rbo_below_spazer_to_west_3a"
    require_room(session, ROOM_BELOW_SPAZER, label)
    _stand_if_low(session, label=label)
    ensure_beam_ready(session, label=label)
    env = session.env

    b_c9 = _tile_addr(6, 9, 32)
    b_east_door = _tile_addr(22, 30, 32)
    st = session.state
    top_guide = (
        ((st.samus_x, st.samus_y), (420, 139), (340, 100), (268, 91), (200, 105), (136, 105))
        if int(st.samus_x) >= 420
        else ((st.samus_x, st.samus_y), (290, 155), (275, 91), (200, 105), (136, 105))
    )
    play_beam(
        session,
        BeamSpec(
            room=ROOM_BELOW_SPAZER,
            guide=top_guide,
            chords=with_pumps(("-", "L", "R", "A", "X", "L+B", "R+B", "L+A", "R+A", "L+B+A", "R+B+A", "L+X", "L+B+X", "L+A+X", "D", "L+D")),
            goal_x=(128, 144),
            goal_y=(96, 114),
            chunk=2,
            width=240,
            per_cell=28,
            tube=120.0,
            speed_weight=14.0,
            energy_weight=25.0,
            max_damage=10,
            max_frames=180,
            jobs=6,
            watch=((b_c9, 0x1000),),
            reward=((b_c9, 0x1000, 0, 180.0),),
        ),
        label=f"{label}_top",
    )

    morph_pose_confirmed(session, label=f"{label}_morph")
    bombed_at: int | None = None
    for f in range(230):
        st = session.state
        if int(st.samus_y) >= 390 and st.vertical_direction == 0:
            break
        if int(st.samus_y) < 140:
            if int(st.samus_x) > 136:
                hold(session, 1, "LEFT", reason=f"{label}_al_l")
            elif int(st.samus_x) < 132:
                hold(session, 1, "RIGHT", reason=f"{label}_al_r")
            elif bombed_at is None or (f - bombed_at >= 65 and read_room_tile_type(env, 7, 8) != 0):
                hold(session, 1, "X", reason=f"{label}_bomb")
                bombed_at = f
            else:
                hold(session, 1, reason=f"{label}_wait_b")
        else:
            if int(st.samus_y) >= 312 and int(st.samus_x) < 182:
                hold(session, 1, "RIGHT", "B", reason=f"{label}_steer_r")
            else:
                hold(session, 1, reason=f"{label}_fall")
    _stand_if_low(session, label=label)
    ensure_beam_ready(session, label=label)
    st = session.state
    return play_door_leg(
        session,
        (
            BeamSpec(
                room=ROOM_BELOW_SPAZER,
                guide=((st.samus_x, st.samus_y), (220, 395), (320, 395), (430, 395), (500, 395)),
                chords=with_pumps(("-", "R", "R+B", "R+A", "R+B+A", "X", "R+X", "R+B+X", "R+A+X", "R+B+A+X", "L", "R+l+X")),
                goal="door",
                goal_x=(470, 512),
                goal_y=(340, 420),
                chunk=2,
                width=240,
                per_cell=28,
                tube=120.0,
                speed_weight=10.0,
                energy_weight=50.0,
                max_damage=12,
                max_frames=220,
                jobs=6,
                watch=((b_east_door, 0x1000), (0x0F8C, 1), (0x100C, 1)),
                reward=(
                    (b_east_door, 0x1000, 8, 60.0),
                    (b_east_door, 0x1000, 0, 160.0),
                    (0x100C, 1, 0, 60.0),
                    (0x0F8C, 1, 0, 40.0),
                ),
            ),
        ),
        ROOM_WEST_TUNNEL,
        label=f"{label}_exit",
        keep=4,
        settle_frames=260,
    )


# ---------------------------------------------------------------------------
# v2 Speed-Shave Skills (additive only — zero changes to v1 functions above)
# ---------------------------------------------------------------------------


def play_sn_business_to_hj_shaft_v2(session: ControllerSession) -> SuperMetroidState:
    """v2 Business Center -> Hi-Jump Shaft (0xA7DE -> 0xAA41): straight drop with E>=150 (NO Sova #1 stop!)."""
    label = "sn_rbo_biz_to_hj_v2"
    require_room(session, ROOM_BUSINESS, label)
    for _ in range(600):
        if session.state.samus_y == 680:
            break
        hold(session, 1, reason=f"{label}_elev_in")
    else:
        raise TimeoutError(f"{label}: incoming elevator did not settle: {session.state}")
    hold(session, 1, "LEFT", "B", reason=f"{label}_elev_tick")

    # Left-side unobstructed free-fall shaft straight to bottom floor y=1419 (keeps S untouched!).
    for t in range(300):
        st = session.state
        if st.samus_y >= 1412 and st.vertical_direction == 0:
            break
        x, y = int(st.samus_x), int(st.samus_y)
        if y < 715:
            tx = 82
        elif y < 795:
            tx = 50
        elif y < 915:
            tx = 128
        elif y < 1185:
            tx = 179
        elif y < 1385:
            tx = 186
        else:
            tx = 80
        d = "RIGHT" if x < tx - 2 else ("LEFT" if x > tx + 2 else None)
        extra = ("SELECT",) if (y >= 900 and st.selected_item != 2 and t % 2 == 0) else ()
        hold(session, 1, *((d, "B") if d else ()), *extra, reason=f"{label}_drop")

    low_poses = (29, 30, 31, 39, 40, 41, 42, 49, 50, 61, 62, 65, 121, 122)
    s0 = int(session.state.super_missiles)
    fired = False
    for f in range(160):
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
            st2 = hold(session, 1, "LEFT", "B", *(("X",) if f % 2 == 0 else ()), reason=f"{label}_fire_s")
            if int(st2.super_missiles) < s0:
                fired = True
            continue
        if st.selected_item != 0:
            hold(session, 1, "LEFT", "B", "Y", reason=f"{label}_beam")
            continue
        hold(session, 1, "LEFT", "B", *(("L",) if f % 2 == 0 else ()), reason=f"{label}_in")
    raise TimeoutError(f"{label}: Hi-Jump Shaft door did not open: {session.state}")


def play_sn_business_to_warehouse_v2(session: ControllerSession) -> SuperMetroidState:
    """v2 Business Center -> Warehouse Entrance (0xA7DE -> 0xA6A1): ZERO SOVA FARMING! (~580f vs 33,577f!!)."""
    label = "sn_rbo_biz_to_wh_v2"
    require_room(session, ROOM_BUSINESS, label)
    if session.state.selected_item != 0:
        hold(session, 1, "Y", reason=f"{label}_beam")
    if int(session.state.health) < 155:
        raise RuntimeError(f"{label}: need E >= 155 for zero-farm climb, got {session.state.health}/{session.state.max_health}")

    # Straight 2-leg Hi-Jump climb from bottom floor to Warehouse elevator pad (128, 683).
    here = (int(session.state.samus_x), int(session.state.samus_y))
    play_beam(
        session,
        BeamSpec(
            room=ROOM_BUSINESS,
            guide=(here, (152, 1291), (115, 1227), (205, 1147), (120, 1067), (124, 987), (140, 900)),
            chords=_SN_MOVE_CHORDS,
            goal="region",
            goal_x=(108, 224),
            goal_y=(870, 916),
            goal_grounded=False,
            chunk=3,
            width=280,
            per_cell=28,
            tube=130.0,
            max_drop=96,
            miss_cost=25.0,
            footing_quota=0.25,
            speed_weight=28.0,
            energy_weight=28.0,
            max_damage=40,
            max_frames=195,
            jobs=4,
        ),
        label=f"{label}_climb_mid",
    )
    here = (int(session.state.samus_x), int(session.state.samus_y))
    play_beam(
        session,
        BeamSpec(
            room=ROOM_BUSINESS,
            guide=(here, (155, 840), (140, 760), (128, 683)),
            chords=_SN_MOVE_CHORDS,
            goal="region",
            goal_x=(122, 134),
            goal_y=(678, 688),
            goal_grounded=True,
            chunk=2,
            width=280,
            per_cell=28,
            tube=140.0,
            max_drop=96,
            miss_cost=30.0,
            footing_quota=0.25,
            speed_weight=18.0,
            energy_weight=18.0,
            max_damage=36,
            max_frames=170,
            jobs=4,
        ),
        label=f"{label}_climb_top",
    )
    hold(session, 2, reason=f"{label}_pad_settle")
    for f in range(600):
        st = hold(session, 1, *(("UP",) if f % 4 < 2 else ()), reason=f"{label}_elev_up")
        if int(st.room_id) == ROOM_WAREHOUSE:
            break
    else:
        raise TimeoutError(f"{label}: Business Center elevator UP did not enter Warehouse")
    wait_ordinary_room(session, ROOM_WAREHOUSE, settle_frames=360, label=f"{label}_wh_arr")
    for _ in range(140):
        st = hold(session, 1, "LEFT", "B", reason=f"{label}_wh_rise")
        if int(st.samus_x) < 126 or int(st.health) <= 0:
            break
    if int(session.state.health) < 15:
        raise RuntimeError(f"{label}: arrived at Warehouse top too low: {session.state}")
    return session.state


def play_sn_spore_spawn_v2(session: ControllerSession) -> SuperMetroidState:
    """v2 Spore Spawn (0x9DC7 -> 0x9B5B): 3-window 4-Super double-tap kill (~3,540f vs 4,473f in v1, +50 HP!)."""
    from super_metroid.combat.spore_spawn import VULNERABLE_SPRITEMAPS
    from super_metroid.ram import read_wram_u8

    label = "sn_rbo_spore_spawn_v2"
    require_room(session, ROOM_SPORE_SPAWN, label)
    env = session.env

    def _spore_dead() -> bool:
        return bool(read_wram_u8(env, 0xD829) & 0x02)

    # Sit morphed in right-corner safe seat (x>=203) between windows; jump into in_y=(ey-2..ey+34)
    # and fire pure Supers (cd=10, no FULLY_OPEN gate) so Window 3 lands a 20f double-Super kill!
    last_shot = -99
    prev_hp = 9999
    for f in range(4200):
        st = session.state
        if _spore_dead() or st.health <= 0:
            break
        hp = read_wram_u16(env, 0x0F8C)
        if hp != prev_hp and (hp > 0 or f > 300):
            print(
                f"[{label}] f={f} spore_hp={hp} E={st.health} S={st.super_missiles} M={st.missiles}"
                f" xy=({st.samus_x},{st.samus_y}) exy=({st.enemy0_x},{st.enemy0_y})",
                flush=True,
            )
            prev_hp = hp
        if hp == 0 and f > 300:
            hold(session, 1, reason=f"{label}_dying")
            continue
        want_w = 2 if int(st.super_missiles) > 0 else (1 if int(st.missiles) > 0 else 0)
        ex, ey = int(st.enemy0_x), int(st.enemy0_y)
        sx, sy = int(st.samus_x), int(st.samus_y)
        smap = int(st.enemy0_spritemap)
        if smap in VULNERABLE_SPRITEMAPS and ex > 0 and hp > 0:
            if is_morph(st.pose) or int(st.pose) in (39, 40, 55, 56):
                hold(session, 1, *(("UP",) if f % 2 == 0 else ()), reason=f"{label}_unmorph")
                continue
            tx = max(48, min(208, ex + 4))
            dx = tx - sx
            in_x = -8 <= (sx - ex) <= 14
            in_y = (ey - 2) <= sy <= (ey + 34)
            if st.selected_item != want_w and f % 2 == 0:
                hold(session, 1, "UP", "SELECT", reason=f"{label}_sel_air")
                continue
            if in_x and in_y and (f - last_shot) >= 10:
                btns = ["UP", "X"]
                if st.vertical_direction == 1 and sy > ey + 2:
                    btns.append("A")
                hold(session, 1, *tuple(btns), reason=f"{label}_fire")
                last_shot = f
            else:
                btns = ["UP"]
                if dx > 4:
                    btns.extend(["RIGHT", "B"])
                elif dx < -4:
                    btns.extend(["LEFT", "B"])
                if sy > ey + 32 and st.vertical_direction == 0:
                    btns.append("A")
                elif st.vertical_direction == 1 and sy > ey + 2:
                    btns.append("A")
                hold(session, 1, *tuple(dict.fromkeys(btns)), reason=f"{label}_track")
        else:
            if st.selected_item != want_w and f > 10 and f % 2 == 0:
                hold(session, 1, "SELECT", reason=f"{label}_sel_w")
                continue
            if sx < 203:
                if is_morph(st.pose):
                    hold(session, 1, "RIGHT", reason=f"{label}_roll_rseat")
                else:
                    hold(session, 1, "RIGHT", "B", reason=f"{label}_run_rseat")
            elif not is_morph(st.pose) and st.vertical_direction == 0:
                hold(session, 1, "DOWN", reason=f"{label}_morph_rseat1")
                hold(session, 1, reason=f"{label}_morph_rseat_gap")
                hold(session, 1, "DOWN", reason=f"{label}_morph_rseat2")
            else:
                hold(session, 1, reason=f"{label}_wait_open")

    if not _spore_dead():
        raise TimeoutError(f"{label}: Spore Spawn did not die: {session.state}")

    _stand_if_low(session, label=label)
    ensure_beam_ready(session, label=label)
    for _ in range(720):
        if read_room_tile_type(env, 30, 7) == 0:
            break
        hold(session, 1, reason=f"{label}_wait_ceil")
    east_cap = _tile_addr(6, 14, 16)
    here = (int(session.state.samus_x), int(session.state.samus_y))
    return play_door_leg(
        session,
        (
            BeamSpec(
                room=ROOM_SPORE_SPAWN,
                guide=(
                    here, (52, 690), (52, 620), (128, 580), (128, 490),
                    (128, 390), (96, 280), (96, 170), (185, 139), (234, 139),
                ),
                chords=("-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "L+B+A", "R+B+A", "R+X", "R+B+X", "X"),
                goal="door",
                goal_x=(208, 256),
                goal_y=(96, 168),
                chunk=3,
                width=200,
                per_cell=22,
                tube=120.0,
                max_drop=96,
                miss_cost=18.0,
                footing_quota=0.25,
                speed_weight=12.0,
                energy_weight=10.0,
                max_damage=45,
                max_frames=460,
                jobs=4,
                watch=((east_cap, 0x1000),),
                reward=((east_cap, 0x1000, 8, 60.0), (east_cap, 0x1000, 0, 140.0)),
            ),
        ),
        ROOM_SPORE_SUPER,
        label=f"{label}_exit",
        keep=4,
        settle_frames=260,
    )


def play_sn_below_to_bat_v2(session: ControllerSession) -> SuperMetroidState:
    """v2 R56: Below Spazer -> Bat Room (0xA408 -> 0xA3DD): crouch 1-Super insta-kills Ripper (f=14!) -> hitless beam -> E>=8."""
    label = "sn_rbo_below_to_bat_v2"
    require_room(session, ROOM_BELOW_SPAZER, label)
    if session.state.selected_item != 0:
        hold(session, 1, "LEFT", "B", "Y", reason=f"{label}_beam")
    # 1. Crouch-fire 1 spare Super (S: 2->1; Sloaters door is already open, Alpha PB needs 1S!) to insta-kill Ripper (260, 403)!
    if int(session.state.super_missiles) >= 2:
        hold(session, 2, "LEFT", "DOWN", "SELECT", reason=f"{label}_crouch_s1")
        hold(session, 1, "LEFT", reason=f"{label}_crouch_s2")
        hold(session, 2, "LEFT", "SELECT", reason=f"{label}_crouch_s3")
        hold(session, 2, "LEFT", "X", reason=f"{label}_kill_ripper")
        hold(session, 1, "LEFT", "Y", reason=f"{label}_cancel_s")
    env = session.env
    left_cap = block_addr(16, 384, read_wram_u16(env, 0x07A5))
    here = (int(session.state.samus_x), int(session.state.samus_y))
    return play_door_leg(
        session,
        (
            BeamSpec(
                room=ROOM_BELOW_SPAZER,
                guide=(here, (380, 360), (305, 427), (240, 395), (175, 345), (104, 420), (39, 395), (18, 395)),
                chords=with_pumps(("-", "L", "R", "L+B", "L+A", "L+B+A", "A", "L+X", "L+B+X", "L+A+X", "L+B+A+X")),
                goal="door",
                goal_x=(0, 38),
                goal_y=(352, 424),
                chunk=3,
                width=260,
                per_cell=26,
                tube=140.0,
                speed_weight=24.0,
                energy_weight=40.0,
                max_damage=12,
                max_frames=280,
                jobs=4,
                **cap_open(left_cap),
            ),
        ),
        ROOM_BAT,
        label=label,
        keep=6,
    )


def play_sn_below_spazer_top_to_bat_v2(session: ControllerSession) -> SuperMetroidState:
    """v2 R116: Below Spazer top (0xA408 -> 0xA3DD): centered x=135..140 bomb drop (1st bomb!) -> Bat Room."""
    label = "sn_rbo_below_spazer_to_bat_v2"
    require_room(session, ROOM_BELOW_SPAZER, label)
    _stand_if_low(session, label=label)
    ensure_beam_ready(session, label=label)
    env = session.env

    b_c9 = _tile_addr(6, 9, 32)
    b_west_door = _tile_addr(22, 1, 32)
    st = session.state
    top_guide = (
        ((st.samus_x, st.samus_y), (420, 139), (340, 100), (268, 91), (200, 105), (138, 105))
        if int(st.samus_x) >= 420
        else ((st.samus_x, st.samus_y), (290, 155), (275, 91), (200, 105), (138, 105))
    )
    play_beam(
        session,
        BeamSpec(
            room=ROOM_BELOW_SPAZER,
            guide=top_guide,
            chords=("-", "L", "R", "A", "X", "L+B", "R+B", "L+A", "R+A", "L+B+A", "R+B+A", "L+X", "L+B+X", "L+A+X", "D", "L+D"),
            goal_x=(134, 144),
            goal_y=(96, 114),
            chunk=2,
            width=220,
            per_cell=26,
            tube=120.0,
            speed_weight=12.0,
            energy_weight=14.0,
            max_damage=24,
            max_frames=200,
            jobs=4,
            watch=((b_c9, 0x1000),),
            reward=((b_c9, 0x1000, 0, 180.0),),
        ),
        label=f"{label}_top",
    )

    morph_pose_confirmed(session, label=f"{label}_morph")
    hold(session, 2, reason=f"{label}_release_x")
    bombed_at: int | None = None
    for f in range(240):
        st = session.state
        if int(st.samus_y) >= 390 and st.vertical_direction == 0:
            break
        if int(st.samus_y) < 140:
            if int(st.samus_x) > 140:
                hold(session, 1, "LEFT", reason=f"{label}_al_l")
            elif int(st.samus_x) < 135:
                hold(session, 1, "RIGHT", reason=f"{label}_al_r")
            elif bombed_at is None or (f - bombed_at >= 70 and read_room_tile_type(env, 7, 8) != 0):
                hold(session, 2, "X", reason=f"{label}_bomb")
                bombed_at = f
            else:
                hold(session, 1, reason=f"{label}_wait_b")
        else:
            if int(st.samus_y) >= 312 and int(st.samus_x) > 65:
                hold(session, 1, "LEFT", "B", reason=f"{label}_steer_l")
            else:
                hold(session, 1, reason=f"{label}_fall")
    _stand_if_low(session, label=label)
    ensure_beam_ready(session, label=label)
    st = session.state
    return play_door_leg(
        session,
        (
            BeamSpec(
                room=ROOM_BELOW_SPAZER,
                guide=((st.samus_x, st.samus_y), (110, 395), (50, 395), (16, 395)),
                chords=("-", "L", "L+B", "L+A", "L+B+A", "A", "L+X", "L+B+X", "X", "R"),
                goal="door",
                goal_x=(0, 48),
                goal_y=(340, 425),
                chunk=3,
                width=180,
                per_cell=20,
                tube=120.0,
                speed_weight=12.0,
                energy_weight=14.0,
                max_damage=40,
                max_frames=260,
                jobs=4,
                watch=((b_west_door, 0x1000),),
                reward=((b_west_door, 0x1000, 8, 60.0), (b_west_door, 0x1000, 0, 160.0)),
            ),
        ),
        ROOM_BAT,
        label=f"{label}_exit",
        keep=4,
        settle_frames=260,
    )
