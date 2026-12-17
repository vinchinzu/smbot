"""PRKD Lower Norfair gauntlet controllers (rows 115-121): Worst Room -> Ridley's Room.

No Space Jump, no Screw Attack, no Plasma Beam. Uses live beam searches and
single-core save/restore rollouts from each predecessor's natural leave, with
zero RAM writes and zero restores on replay.
"""

from __future__ import annotations

from super_metroid.combat.enemies.scan import list_enemies
from super_metroid.ram import ADDR_SPEED_COUNTER, SuperMetroidState
from super_metroid.routes.controller_common import (
    beam_door_exit,
    check_alive_and_room,
    ensure_beam_ready,
    fast_select_weapon,
    hold,
    hold_until,
    is_morph,
    moonwalk_steer,
    morph_pose_confirmed,
    place_power_bomb,
    read_room_tile_type,
    require_room,
    stand_fully,
    wait_ordinary_room,
)
from super_metroid.routes.kpdr.norfair import lower_norfair_gauntlet as g
from super_metroid.routes.kpdr.norfair.ridley_return import _morph_bomb_through
from super_metroid.routes.runtime import ControllerSession
from super_metroid.routes.skills.beam import BeamSpec, play_beam, play_door_leg, with_pumps
from super_metroid.routes.skills.race import RolloutSession

_BASE_MOTION = ("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B", "U+X", "R+X", "L+X")
_WATCH_IFRAMES = ((0x18A8, 4), (0x18AA, 3))
_HUNTER_WATCH = tuple(
    (address + slot * 0x40, divisor)
    for slot in range(6)
    for address, divisor in ((0x0F7A, 8), (0x0F7E, 8), (0x0F8C, 1), (0x0FA8, 4))
)
_HUNTER_SHOTS = ("R+r+X", "L+r+X", "R+A+r+X", "L+A+r+X", "r+X", "R+D+X", "L+D+X")


def play_prkd_worst_room(session: ControllerSession) -> SuperMetroidState:
    """Row 115 (0xB4AD -> 0xB4E5): midair ceiling Power Bomb + wall-jump climb past Ninja Pirates."""
    label = "prkd_worst_room"
    require_room(session, g.ROOM_WORST_ROOM, label)
    if session.state.power_bombs < 1:
        raise RuntimeError(f"{label}: need PB>=1 for ceiling r58..59")

    # 1. Climb to midair launch point below the bombable ceiling. The left line meets the left-wall
    # Ninja Pirate's leap near (67,1130) at ~115f (-50 HP); the right line reaches the launch box in
    # ~100f with no hit from both the v9 and p3b entries, so try it first.
    from dataclasses import replace

    st = session.state
    env = session.env
    launch = BeamSpec(
        room=g.ROOM_WORST_ROOM,
        guide=((st.samus_x, st.samus_y), (61, 1340), (133, 1300), (187, 1240), (192, 1160), (155, 1100), (125, 1050)),
        chords=_BASE_MOTION,
        goal_x=(62, 187),
        goal_y=(997, 1114),
        goal_words=((0x0B36, 1, 1),),
        chunk=3,
        width=180,
        jobs=8,
        tube=95,
        watch=_WATCH_IFRAMES,
        energy_weight=1.5,
        max_damage=55,
        max_frames=330,
        max_drop=145,
        miss_cost=18,
        footing_quota=0.28,
    )
    clean = replace(
        launch,
        guide=((st.samus_x, st.samus_y), (100, 1345), (160, 1300), (180, 1220), (170, 1140), (140, 1080)),
        jobs=12, width=320, tube=80, max_frames=420, no_damage=True, max_damage=None,
    )
    snap_launch = env.em.get_state()
    try:
        play_beam(session, clean, label=f"{label}_pb_launch_right")
    except TimeoutError:
        env.em.set_state(snap_launch)
        env.data.update_ram()
        play_beam(session, launch, label=f"{label}_pb_launch")

    # 2. Morph + ammo-agnostic PB select, lay PB, search damageless retreat during fuse
    hold(session, 1, "DOWN", *(("SELECT",) if session.state.selected_item != 3 else ()), reason=f"{label}_m1")
    hold(session, 1, reason=f"{label}_mrel")
    hold(session, 1, "DOWN", *(("SELECT",) if session.state.selected_item != 3 else ()), reason=f"{label}_m2")
    for _ in range(10):
        if is_morph(session.state.pose) and session.state.selected_item == 3:
            break
        hold(session, 1, reason=f"{label}_mwait")
        if is_morph(session.state.pose) and session.state.selected_item == 3:
            break
        if not is_morph(session.state.pose):
            hold(session, 1, "DOWN", *(("SELECT",) if session.state.selected_item != 3 else ()), reason=f"{label}_m3")
        elif session.state.selected_item != 3:
            hold(session, 1, "SELECT", reason=f"{label}_sel_pb")
    if not is_morph(session.state.pose) or session.state.selected_item != 3:
        raise RuntimeError(f"{label}: ceiling bomb not prepared (pose={session.state.pose}, sel={session.state.selected_item})")
    stock = session.state.power_bombs
    hold(session, 1, "X", reason=f"{label}_drop_pb")
    if session.state.power_bombs != stock - 1:
        raise RuntimeError(f"{label}: ceiling Power Bomb did not deploy")
    hold(session, 1, "Y", reason=f"{label}_beam")

    # Drop to floor steering east toward the climb wall (~35-42f) instead of waiting 155f on the floor:
    # the climb up the east wall overlaps the PB fuse so the ceiling opens right as Samus arrives below it.
    # From the right-side launch the east wall is already beside Samus: steering right runs into the
    # right-wall Ninja Pirate at (207,1155) (-50 HP). Falling left is clean (990f, E115->115 from the
    # p3b entry); falling straight or not falling both take the hit.
    fall = "LEFT" if session.state.samus_x >= 150 else "RIGHT"
    for _ in range(44):
        st = session.state
        if st.samus_y >= 1305 and st.vertical_direction == 0:
            break
        hold(session, 1, fall, reason=f"{label}_fall_{fall.lower()}")
    stand_fully(session, label=f"{label}_unmorph")

    # 3. Climb through opening ceiling -> middle weave -> wide r39 left gap -> top east door
    st = session.state
    via = ((197, 1270), (212, 1180)) if st.samus_y >= 1200 else ()
    open_spec = BeamSpec(
        room=g.ROOM_WORST_ROOM,
        guide=((st.samus_x, st.samus_y), *via, (205, 1080), (142, 1008), (129, 929)),
        chords=_BASE_MOTION,
        goal_x=(85, 171),
        goal_y=(885, 928),
        chunk=4,
        width=220,
        jobs=16,
        tube=95,
        watch=_WATCH_IFRAMES + ((0x10770, 0x1000),),
        reward=((0x10770, 0x1000, 0, 200.0),),
        energy_weight=2.0,
        max_damage=55,
        max_frames=320,
        max_drop=150,
        miss_cost=22,
        footing_quota=0.28,
    )
    snap_open = env.em.get_state()
    try:
        play_beam(session, open_spec, label=f"{label}_open_right")
    except TimeoutError:
        env.em.set_state(snap_open)
        env.data.update_ram()
        for _ in range(130):
            if read_room_tile_type(env, 58, 7) == 0 and read_room_tile_type(env, 59, 7) == 0:
                break
            hold(session, 1, reason=f"{label}_fuse_fb")
        st = session.state
        play_beam(
            session,
            BeamSpec(
                room=g.ROOM_WORST_ROOM,
                guide=((st.samus_x, st.samus_y), (197, 1270), (212, 1180), (205, 1080), (142, 1008), (129, 929)),
                chords=_BASE_MOTION,
                goal_x=(85, 171),
                goal_y=(885, 928),
                chunk=4,
                width=280,
                jobs=16,
                tube=95,
                watch=_WATCH_IFRAMES,
                energy_weight=2.0,
                max_damage=55,
                max_frames=460,
                max_drop=150,
                miss_cost=22,
                footing_quota=0.28,
            ),
            label=f"{label}_open_right_fb",
        )

    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=g.ROOM_WORST_ROOM,
            guide=((st.samus_x, st.samus_y), (206, 869), (211, 839), (176, 799), (156, 792),
                   (103, 782), (45, 758), (53, 717), (102, 688)),
            chords=_BASE_MOTION,
            goal_x=(64, 145),
            goal_y=(665, 706),
            chunk=3,
            width=140,
            jobs=7,
            tube=65,
            watch=_WATCH_IFRAMES,
            energy_weight=0.5,
            max_frames=345,
            max_drop=144,
            miss_cost=16,
            footing_quota=0.26,
        ),
        label=f"{label}_middle_weave",
    )

    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=g.ROOM_WORST_ROOM,
            guide=((st.samus_x, st.samus_y), (60, 665), (54, 608), (115, 565), (178, 520), (145, 468), (72, 438)),
            chords=_BASE_MOTION + ("R+A+X", "L+A+X"),
            goal_x=(38, 128),
            goal_y=(412, 456),
            chunk=3,
            width=160,
            jobs=8,
            tube=80,
            watch=_WATCH_IFRAMES,
            energy_weight=2.0,
            max_frames=260,
            max_drop=135,
            miss_cost=18,
            footing_quota=0.30,
        ),
        label=f"{label}_upper_a",
    )

    st = session.state
    door_spec = BeamSpec(
        room=g.ROOM_WORST_ROOM,
        guide=((st.samus_x, st.samus_y), (54, 395), (66, 356), (132, 354), (196, 372), (228, 384)),
        chords=_BASE_MOTION + ("R+X", "R+A+X", "R+B+X", "L+A+X", "A+X", "X"),
        goal="door",
        goal_x=(212, 250),
        goal_y=(352, 419),
        chunk=3,
        width=180,
        jobs=8,
        tube=80,
        watch=_WATCH_IFRAMES,
        energy_weight=4.0,
        max_damage=45 if st.health > 50 else 0,
        max_frames=280,
        max_drop=145,
        miss_cost=18,
        footing_quota=0.28,
    )
    door_fb = BeamSpec(
        room=g.ROOM_WORST_ROOM,
        guide=door_spec.guide,
        chords=door_spec.chords,
        goal="door",
        goal_x=door_spec.goal_x,
        goal_y=door_spec.goal_y,
        chunk=3,
        width=180,
        jobs=8,
        tube=80,
        watch=_WATCH_IFRAMES,
        energy_weight=1.5,
        max_frames=280,
        max_drop=145,
        miss_cost=18,
        footing_quota=0.28,
    )
    # Clean first along the top (y~330): from v11's entry (E115, RNG 0x8D5A) door_spec found no line
    # and the fallback took 50 HP (965f, E65), which cost R118 its Kzan boost. This guide reaches the
    # door clean in 350f (room 983f, E115).
    clean_high = replace(
        door_spec,
        guide=((st.samus_x, st.samus_y), (60, 380), (110, 330), (170, 330), (228, 384)),
        no_damage=True, max_damage=None, width=360, max_frames=360,
    )
    try:
        return play_door_leg(session, (clean_high,), g.ROOM_AMPHITHEATRE, label=f"{label}_upper_clean", keep=4)
    except TimeoutError:
        pass
    try:
        return play_door_leg(session, (door_spec,), g.ROOM_AMPHITHEATRE, label=f"{label}_upper_b", keep=4)
    except TimeoutError:
        return play_door_leg(session, (door_fb,), g.ROOM_AMPHITHEATRE, label=f"{label}_upper_b_fb", keep=4)


def play_prkd_amphitheatre(session: ControllerSession) -> SuperMetroidState:
    """Row 116 (0xB4E5 -> 0xB585): drop under hanging wall, non-stop r60->r14 wall-jump climb, aligned east door."""
    label = "prkd_amphitheatre"
    require_room(session, g.ROOM_AMPHITHEATRE, label)
    fast_select_weapon(session, 0, label=f"{label}_beam")
    hold_until(
        session,
        lambda st: st.samus_y >= 1050 and st.vertical_direction == 0,
        "RIGHT",
        "B",
        timeout=210,
        reason=f"{label}_drop",
    )

    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=g.ROOM_AMPHITHEATRE,
            guide=((st.samus_x, st.samus_y), (390, 1080), (490, 1055), (600, 1020), (690, 995), (760, 945), (800, 915)),
            chords=with_pumps(_BASE_MOTION + ("R+A+X", "R+B+X")),
            goal_x=(774, 860),
            goal_y=(895, 935),
            goal_grounded=True,
            chunk=3,
            width=160,
            jobs=8,
            tube=120,
            speed_weight=16.0,
            watch=_WATCH_IFRAMES + ((ADDR_SPEED_COUNTER, 256),),
            no_damage=True,
            max_frames=320,
        ),
        label=f"{label}_leg1",
    )

    env = session.env
    snap_r60 = env.em.get_state()
    st = session.state
    # Non-stop climb from r60 straight past r28 up to r14 (eliminating the r28 grounded stop & 8f idle penalty).
    nonstop_l2 = BeamSpec(
        room=g.ROOM_AMPHITHEATRE,
        guide=((st.samus_x, st.samus_y), (850, 860), (920, 795), (850, 720),
               (768, 645), (710, 580), (640, 490), (576, 420),
               (485, 360), (413, 350), (393, 295), (412, 235), (475, 200), (580, 203)),
        chords=with_pumps(_BASE_MOTION + ("R+A+X", "R+B+X", "L+A+X", "A+X")),
        goal_x=(535, 650),
        goal_y=(172, 214),
        goal_grounded=True,
        chunk=3,
        width=200,
        jobs=8,
        tube=110,
        speed_weight=16.0,
        watch=_WATCH_IFRAMES,
        no_damage=True,
        max_frames=460,
        max_drop=145,
        miss_cost=14,
        footing_quota=0.25,
    )
    try:
        play_beam(session, nonstop_l2, label=f"{label}_climb")
        st = session.state
        top_door = BeamSpec(
            room=g.ROOM_AMPHITHEATRE,
            guide=((st.samus_x, st.samus_y), (685, 183), (760, 177), (861, 163), (1000, 139)),
            chords=with_pumps((
                "-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A",
                "R+X", "R+A+X", "R+B+X", "R+A+B+X", "L+A+X",
            )),
            goal="door",
            goal_x=(974, 1023),
            goal_y=(124, 156),
            chunk=3,
            width=160,
            jobs=8,
            tube=115,
            speed_weight=18.0,
            no_damage=True,
            max_frames=210,
            extra_frames=24,
            watch=_WATCH_IFRAMES + ((ADDR_SPEED_COUNTER, 256),),
            reward=((ADDR_SPEED_COUNTER, 256, 3, 10.0), (ADDR_SPEED_COUNTER, 256, 4, 18.0)),
        )
        return play_door_leg(session, (top_door,), g.ROOM_RED_KIHUNTER, label=f"{label}_upper", keep=24)
    except TimeoutError:
        env.em.set_state(snap_r60)
        env.data.update_ram()

    # Fallback: 2-stage r28 handoff -> upper corridor
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=g.ROOM_AMPHITHEATRE,
            guide=((st.samus_x, st.samus_y), (850, 860), (920, 795), (850, 720),
                   (768, 645), (710, 580), (640, 490), (576, 420)),
            chords=with_pumps(_BASE_MOTION + ("R+A+X", "R+B+X", "L+A+X", "A+X")),
            goal_x=(530, 610),
            goal_y=(400, 432),
            goal_grounded=True,
            chunk=3,
            width=180,
            jobs=8,
            tube=100,
            speed_weight=14.0,
            watch=_WATCH_IFRAMES,
            no_damage=True,
            max_frames=400,
            max_drop=130,
            miss_cost=16,
            footing_quota=0.27,
        ),
        label=f"{label}_leg2_fb",
    )
    st = session.state
    upper_fb = BeamSpec(
        room=g.ROOM_AMPHITHEATRE,
        guide=((st.samus_x, st.samus_y), (485, 360), (413, 357), (393, 302), (410, 240),
               (463, 205), (535, 190), (590, 203), (685, 183), (760, 177), (861, 163), (1000, 139)),
        chords=with_pumps((
            "-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A",
            "R+X", "R+A+X", "R+B+X", "R+A+B+X", "L+A+X",
        )),
        goal="door",
        goal_x=(974, 1023),
        goal_y=(110, 160),
        chunk=3,
        width=180,
        jobs=8,
        tube=110,
        speed_weight=14.0,
        no_damage=True,
        max_frames=360,
        extra_frames=18,
        max_drop=150,
        miss_cost=16,
        footing_quota=0.25,
        watch=_WATCH_IFRAMES + ((ADDR_SPEED_COUNTER, 256),),
        reward=((ADDR_SPEED_COUNTER, 256, 3, 10.0), (ADDR_SPEED_COUNTER, 256, 4, 18.0)),
    )
    return play_door_leg(session, (upper_fb,), g.ROOM_RED_KIHUNTER, label=f"{label}_upper_fb", keep=12)


def play_prkd_red_kihunter(session: ControllerSession) -> SuperMetroidState:
    """Row 117 (0xB585 -> 0xB5D5): fast descent past Red Kihunters + 2-PB strat when PB>=3 (1-PB fallback when PB==2)."""
    from super_metroid.ram import read_wram_u16

    label = "prkd_red_kihunter"
    require_room(session, g.ROOM_RED_KIHUNTER, label)
    if session.state.power_bombs < 1:
        raise RuntimeError(f"{label}: need PB>=1 for yellow floor hatch")
    if session.state.selected_item != 0:
        ensure_beam_ready(session, label=label)
    env = session.env

    # 1. Fast Wave top drop: shoot (10,6) and (16,7) on the move without stopping
    last_y, stall = -1, 0
    for f in range(260):
        st = check_alive_and_room(session, (g.ROOM_RED_KIHUNTER,), label=label)
        y = st.samus_y
        if y >= 335:
            break
        if y < 175:
            if read_room_tile_type(env, 10, 6) == 0:
                hold(session, 1, *moonwalk_steer(st, 104, tol=3, dash=True), reason=f"{label}_drop_c6")
            elif st.samus_x < 98:
                hold(session, 1, "RIGHT", "B", "L", *(("X",) if f % 2 == 0 else ()), reason=f"{label}_top_run")
            elif st.samus_x > 110:
                hold(session, 1, "LEFT", "B", "L", *(("X",) if f % 2 == 0 else ()), reason=f"{label}_top_pos")
            else:
                hold(session, 1, "DOWN", *(("X",) if f % 2 == 0 else ()), reason=f"{label}_top_d")
            continue
        if y < 270 and read_room_tile_type(env, 16, 7) != 0:
            if st.samus_x < 118:
                hold(session, 1, "RIGHT", "B", "L", *(("X",) if f % 2 == 0 else ()), reason=f"{label}_r16_r")
            elif st.samus_x > 130:
                hold(session, 1, "LEFT", "B", "L", *(("X",) if f % 2 == 0 else ()), reason=f"{label}_r16_l")
            elif st.vertical_direction == 0 and f % 12 == 0:
                hold(session, 1, "A", reason=f"{label}_r16_j")
            else:
                hold(session, 1, "DOWN", *(("X",) if f % 2 == 0 else ()), reason=f"{label}_r16_s")
            continue
        stall = stall + 1 if (st.vertical_direction == 0 and y == last_y) else 0
        last_y = y
        keys = moonwalk_steer(st, 156, tol=5, dash=True)
        if stall >= 7:
            hold(session, 6, *(keys or ("LEFT",)), "A", reason=f"{label}_dhop")
            stall = 0
            continue
        hold(session, 1, *keys, reason=f"{label}_drop_top")

    red_chords = _BASE_MOTION + ("D+X", "R+B+X", "L+B+X", "R+A+X", "L+A+X", "R+l+X", "L+l+X")
    # Standing/running chords with arm-pumps and zero Down presses so Samus stays fast
    # instead of getting trapped in morph ball across the Kihunter shelves.
    stand_chords = with_pumps((
        "-", "L", "R", "L+B", "R+B", "L+A", "R+A", "L+B+A", "R+B+A",
        "L+B+X", "R+B+X", "R+r+X", "L+r+X", "L+A+X", "R+A+X",
    ))

    # Search straight down into the r26 left chute from x~156 (skipping the detour to x=192).
    # tube=54 + lookahead_segs=2 keeps standing on r26 from projecting onto seg 5 below the floor.
    st = session.state
    upper = BeamSpec(
        room=g.ROOM_RED_KIHUNTER,
        guide=((st.samus_x, st.samus_y), (112, 390), (68, 414),
               (70, 464), (144, 472), (190, 492), (192, 524)),
        chords=stand_chords,
        goal_x=(165, 234),
        goal_y=(496, 548),
        chunk=3,
        width=155,
        jobs=8,
        tube=54,
        lookahead_segs=2,
        speed_weight=14.0,
        watch=_WATCH_IFRAMES + _HUNTER_WATCH[:8],  # first hunter and its wings
        no_damage=True,
        max_frames=220,
    )
    try:
        play_beam(session, upper, label=f"{label}_upper_hunter")
        first_turn = 2
    except TimeoutError:
        first_turn = 1

    from dataclasses import replace

    zigs = (
        (((105, 390), (57, 418), (120, 455), (195, 475), (200, 520)), (165, 240), (505, 555), 240),
        (((124, 548), (112, 608), (94, 656), (48, 716)), (20, 105), (705, 760), 175),
        (((125, 745), (195, 770), (195, 825)), (150, 240), (805, 865), 160),
    )

    def _zig_spec(idx: int, st: SuperMetroidState) -> BeamSpec:
        guide, gx, gy, mf = zigs[idx - 1]
        return BeamSpec(
            room=g.ROOM_RED_KIHUNTER,
            guide=((st.samus_x, st.samus_y), *guide),
            chords=stand_chords if idx >= 2 else red_chords,
            goal_x=gx,
            goal_y=gy,
            chunk=3 if idx >= 2 else 4,
            width=150 if idx >= 2 else 110,
            jobs=8,
            tube=82 if idx >= 2 else 85,
            speed_weight=14.0 if idx >= 2 else 6.0,
            watch=_WATCH_IFRAMES + (_HUNTER_WATCH if idx >= 2 else ()),
            no_damage=True,
            max_frames=mf,
        )

    def _zig_clean(sess: ControllerSession, idx: int) -> None:
        spec = _zig_spec(idx, sess.state)
        snap_z = env.em.get_state()
        try:
            play_beam(sess, spec, label=f"{label}_zig{idx}_look")
        except TimeoutError:
            env.em.set_state(snap_z)
            env.data.update_ram()
            fb = replace(spec, chords=red_chords, chunk=4, width=120, tube=85, speed_weight=6.0,
                         watch=_WATCH_IFRAMES, max_frames=spec.max_frames + 40)
            play_beam(sess, fb, label=f"{label}_zig{idx}_look_fb")

    done_turn = 0
    for idx, (guide, gx, gy, mf) in enumerate(zigs, 1):
        if idx < first_turn or idx <= done_turn:
            continue
        st = session.state
        spec = _zig_spec(idx, st)
        snap = env.em.get_state()
        if idx == 2:
            # v11 (E65, RNG 0x4DD4 at R117): zig2's fastest landing at (49,706) leaves no clean zig3 (every
            # line is hit within 12f), so zig3 took 50 HP and Wasteland lost its Kzan boost. Look ahead on a
            # rollout; when zig3 has no clean line, play zig2+zig3 as one clean leg (221f vs 194f at -50 HP).
            look = RolloutSession(env)
            try:
                _zig_clean(look, 2)
                _zig_clean(look, 3)
                zig3_clean = True
            except TimeoutError:
                zig3_clean = False
            env.em.set_state(snap)
            env.data.update_ram()
            if not zig3_clean:
                both = replace(
                    spec, guide=spec.guide + zigs[2][0], goal_x=zigs[2][1], goal_y=zigs[2][2],
                    width=500, per_cell=40, tube=95, max_frames=400,
                )
                try:
                    play_beam(session, both, label=f"{label}_zig23")
                    done_turn = 3
                    continue
                except TimeoutError:
                    env.em.set_state(snap)
                    env.data.update_ram()
        try:
            play_beam(session, spec, label=f"{label}_zig{idx}")
        except TimeoutError:
            env.em.set_state(snap)
            env.data.update_ram()
            fb_spec = replace(spec, chords=red_chords, chunk=4, width=120, tube=85, speed_weight=6.0, watch=_WATCH_IFRAMES, max_frames=mf + 40)
            try:
                play_beam(session, fb_spec, label=f"{label}_zig{idx}_fb")
            except TimeoutError:
                if st.health <= 20:
                    raise
                env.em.set_state(snap)
                env.data.update_ram()
                play_beam(
                    session,
                    replace(fb_spec, no_damage=False, max_damage=max(1, st.health - 12), energy_weight=25.0),
                    label=f"{label}_zig{idx}_dmg",
                )

    # Cross the spire with the momentum from the west drop. Aim right at (132, 1140) with high speed_weight.
    st = session.state
    spire = BeamSpec(
        room=g.ROOM_RED_KIHUNTER,
        guide=((st.samus_x, st.samus_y), (154, 891), (88, 904), (58, 929), (63, 964), (87, 961),
               (119, 972), (145, 1009), (150, 1040), (136, 1087), (124, 1119), (119, 1140)),
        chords=with_pumps(_BASE_MOTION + ("L+D", "R+D", "A+D", "R+B+A+D", "D", "R+A+X", "L+A+X")),
        goal_x=(105, 138),
        goal_y=(1126, 1148),
        chunk=3,
        width=145,
        jobs=8,
        tube=55,
        watch=_WATCH_IFRAMES,
        no_damage=True,
        max_frames=225,
        speed_weight=3,
    )
    try:
        play_beam(session, spire, label=f"{label}_spire")
    except TimeoutError:
        print(f"[{label}] spire search found no safe line; using the ledge hops", flush=True)

    last_y, stall = -1, 0
    for _ in range(600):
        st = check_alive_and_room(session, (g.ROOM_RED_KIHUNTER,), label=label)
        y = st.samus_y
        if y >= 1125 and st.samus_x <= 140 and st.vertical_direction == 0:
            break
        if 960 <= y <= 1045 and st.samus_x < 104 and st.vertical_direction == 0:
            if st.samus_x > 72:
                hold(session, 8, "LEFT", "B", reason=f"{label}_spire_back")
            hold(session, 22, "RIGHT", "B", "A", reason=f"{label}_spire_hop")
            stall = 0
            continue
        stall = stall + 1 if (st.vertical_direction == 0 and y == last_y) else 0
        last_y = y
        gx = 40 if y < 932 else (152 if y < 1055 else 132)
        keys = moonwalk_steer(st, gx, tol=5, dash=True)
        if stall >= 8:
            hold(session, 6, *(keys or ("LEFT",)), "A", reason=f"{label}_dhop")
            stall = 0
            continue
        hold(session, 1, *keys, reason=f"{label}_drop_bot")
    if session.state.samus_y < 1120 or session.state.samus_x > 142:
        raise TimeoutError(f"{label}: descent did not reach r71 c6..7: ({session.state.samus_x},{session.state.samus_y})")

    # 2-PB strat (WR #2): when PB>=3 (reserving >=1 PB for Wasteland R118), lay PB #1 at (71,9) to blast
    # all three bomb blocks (71,9), (72,10), (72,12) at once (~110f faster than 3 normal bombs!) + Kihunter drop.
    if session.state.power_bombs >= 3 and (
        read_room_tile_type(env, 71, 9) != 0 or read_room_tile_type(env, 72, 12) != 0
    ):
        if not is_morph(session.state.pose):
            morph_pose_confirmed(session, label=f"{label}_pb1_m")
        if session.state.selected_item != 3:
            fast_select_weapon(session, 3, label=f"{label}_pb1_sel")
        for _ in range(45):
            st = session.state
            if st.samus_y < 1136:
                hold(session, 1, "LEFT" if st.samus_x > 114 else "RIGHT", reason=f"{label}_pb1_drop")
            elif st.samus_x >= 134 and st.vertical_direction == 0:
                break
            else:
                hold(session, 1, "RIGHT", reason=f"{label}_pb1_pos")
        pb0 = session.state.power_bombs
        if is_morph(session.state.pose) and session.state.selected_item == 3:
            hold(session, 1, "RIGHT", "X", reason=f"{label}_pb1_drop")
        if session.state.power_bombs == pb0:
            place_power_bomb(session, label=f"{label}_pb1_fb")
        for _ in range(150):
            st = session.state
            if read_room_tile_type(env, 72, 12) == 0 and st.samus_x >= 198 and st.samus_y >= 1148:
                break
            if st.samus_y < 1136:
                hold(session, 1, "LEFT" if st.samus_x > 114 else "RIGHT", reason=f"{label}_pb1_redrop")
            else:
                hold(session, 1, "RIGHT", reason=f"{label}_pb1_push")
    else:
        if not is_morph(session.state.pose):
            morph_pose_confirmed(session, label=f"{label}_bm")
        if session.state.selected_item != 0:
            fast_select_weapon(session, 0, label=f"{label}_bbeam")
        for _ in range(30):
            if session.state.samus_y >= 1138 and session.state.vertical_direction == 0:
                break
            hold(session, 1, "RIGHT" if session.state.samus_x < 134 else "LEFT", reason=f"{label}_bland")

        # Tight 3-bomb chain (PB==2 budget: reserve 1 PB for R118 Wasteland).
        for _ in range(2):
            if read_room_tile_type(env, 71, 9) == 0:
                break
            for _ in range(45):
                st = session.state
                if st.samus_y < 1136:
                    hold(session, 1, "LEFT" if st.samus_x > 114 else "RIGHT", reason=f"{label}_b71_drop")
                elif st.samus_x >= 134:
                    break
                else:
                    hold(session, 1, "RIGHT", reason=f"{label}_b71_pos")
            hold(session, 1, "X", reason=f"{label}_b71_bomb")
            for k in range(65):
                if read_room_tile_type(env, 71, 9) == 0:
                    break
                if k < 6 and session.state.samus_x > 121:
                    hold(session, 1, "LEFT", reason=f"{label}_b71_dodge")
                elif k >= 48:
                    hold(session, 1, "RIGHT", reason=f"{label}_b71_push")
                else:
                    hold(session, 1, reason=f"{label}_b71_w")

        for _ in range(2):
            if session.state.samus_y >= 1156 or read_room_tile_type(env, 72, 10) == 0:
                break
            for _ in range(50):
                st = session.state
                if st.samus_y >= 1156 or read_room_tile_type(env, 72, 10) == 0:
                    break
                if st.samus_y < 1138:
                    hold(session, 1, "LEFT" if st.samus_x > 114 else "RIGHT", reason=f"{label}_b72a_rec")
                elif st.samus_x >= 166 and st.vertical_direction == 0:
                    break
                else:
                    hold(session, 1, "RIGHT", reason=f"{label}_b72a_p")
            if session.state.samus_y >= 1156 or read_room_tile_type(env, 72, 10) == 0:
                break
            hold(session, 1, "X", reason=f"{label}_b72a_b")
            for _ in range(65):
                if read_room_tile_type(env, 72, 10) == 0 or session.state.samus_y >= 1156:
                    break
                hold(session, 1, "RIGHT", reason=f"{label}_b72a_p2")

        for _ in range(2):
            if read_room_tile_type(env, 72, 12) == 0:
                break
            for _ in range(50):
                if session.state.samus_y >= 1156 and session.state.samus_x >= 183:
                    break
                hold(session, 1, "RIGHT", reason=f"{label}_b72b_p")
            hold(session, 1, "X", reason=f"{label}_b72b_b")
            for k in range(68):
                if read_room_tile_type(env, 72, 12) == 0:
                    break
                sel = ("SELECT",) if k >= 6 and session.state.selected_item != 3 and k % 2 == 0 else ()
                hold(session, 1, "RIGHT", *sel, reason=f"{label}_b72b_w")

    # Roll east, pre-select PB on the move, and lay PB at x>=360 (once any prior PB finishes) so the blast
    # opens both (71,35) and the yellow floor hatch (77,38) while Samus rolls into the shaft.
    pb_laid = read_room_tile_type(env, 77, 38) == 0
    for f in range(480):
        st = check_alive_and_room(session, (g.ROOM_RED_KIHUNTER, g.ROOM_WASTELAND), label=label)
        if st.room_id == g.ROOM_WASTELAND or st.game_state != 8 or st.door_transition:
            return wait_ordinary_room(session, g.ROOM_WASTELAND, settle_frames=320, label=label)
        if not pb_laid:
            if st.selected_item != 3:
                hold(session, 1, "RIGHT", *(("SELECT",) if f % 2 == 0 else ()), reason=f"{label}_tun_sel")
            elif st.samus_x >= 460 and read_wram_u16(env, 0x0CEE) == 0:
                pb0 = st.power_bombs
                hold(session, 1, "RIGHT", *(("X",) if f % 2 == 0 else ()), reason=f"{label}_tunnel_pb")
                if session.state.power_bombs == pb0 - 1:
                    pb_laid = True
            else:
                hold(session, 1, "RIGHT", reason=f"{label}_roll_r72")
        else:
            keys = ("LEFT",) if st.samus_x > 644 else ("RIGHT",) if st.samus_x < 628 else ()
            hold(session, 1, *keys, reason=f"{label}_fall_hatch")
    raise TimeoutError(f"{label}: missed bottom hatch at ({session.state.samus_x},{session.state.samus_y})")


def _fast_bomb_through_left(
    session: ControllerSession,
    *,
    tile_row: int,
    tile_col: int,
    bomb_x: int,
    pass_x: int,
    label: str,
    timeout: int = 240,
) -> None:
    """Roll left morphed without stopping, drop bomb at ``bomb_x``, and push through until ``x <= pass_x``."""
    env = session.env
    if not is_morph(session.state.pose):
        morph_pose_confirmed(session, label=f"{label}_m")
    if session.state.selected_item != 0:
        fast_select_weapon(session, 0, label=f"{label}_b")
    bomb_cd = 0
    for _ in range(timeout):
        st = check_alive_and_room(session, (g.ROOM_WASTELAND,), label=label)
        if st.samus_x <= pass_x:
            return
        if read_room_tile_type(env, tile_row, tile_col) == 0:
            hold(session, 1, "LEFT", reason=f"{label}_roll")
            bomb_cd = max(0, bomb_cd - 1)
            continue
        if st.samus_x > bomb_x + 4:
            hold(session, 1, "LEFT", reason=f"{label}_app")
            bomb_cd = max(0, bomb_cd - 1)
        elif bomb_cd <= 0:
            hold(session, 1, "LEFT", "X", reason=f"{label}_bomb")
            bomb_cd = 48
        else:
            hold(session, 1, "LEFT", reason=f"{label}_push")
            bomb_cd -= 1
    raise TimeoutError(f"{label}: failed bomb through ({tile_row},{tile_col}) at ({session.state.samus_x},{session.state.samus_y})")


def play_prkd_wasteland(session: ControllerSession) -> SuperMetroidState:
    """Row 118 (0xB5D5 -> 0xB62B): midair-morph entry, fast bomb tunnel, arm-pumped west, 1-PB shaft, pre-selected Super exit."""
    label = "prkd_wasteland"
    require_room(session, g.ROOM_WASTELAND, label)
    if session.state.power_bombs < 1:
        raise RuntimeError(f"{label}: need PB>=1 for floor r9..11 c22..25")
    if session.state.super_missiles < 1:
        raise RuntimeError(f"{label}: need S>=1 for green door r38 c17")
    env = session.env
    if session.state.selected_item != 0:
        hold(session, 1, "Y", "LEFT", reason=f"{label}_cancel_beam")

    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=g.ROOM_WASTELAND,
            guide=((st.samus_x, st.samus_y), (1368, 114), (1334, 134), (1304, 152)),
            chords=(
                "-", "L", "R", "A", "U", "L+B", "L+A", "L+B+A",
                "L+X", "L+B+X", "L+A+X",
                "D/-/D", "L+D/L/L+D", "L+D+A/L+A/L+D+A",
            ),
            goal_x=(1294, 1312),
            goal_y=(146, 158),
            goal_grounded=True,
            chunk=3,
            width=140,
            jobs=8,
            tube=95,
            watch=_WATCH_IFRAMES,
            no_damage=True,
            max_frames=160,
        ),
        label=f"{label}_entry",
    )

    _fast_bomb_through_left(session, tile_row=9, tile_col=80, bomb_x=1308, pass_x=1020, label=f"{label}_t80")
    _fast_bomb_through_left(session, tile_row=9, tile_col=61, bomb_x=1016, pass_x=954, label=f"{label}_t61")
    for _ in range(18):
        if not is_morph(session.state.pose):
            break
        hold(session, 1, "LEFT", "B", "UP", reason=f"{label}_tstand")
    if session.state.selected_item != 0:
        hold(session, 1, "LEFT", "B", "Y", reason=f"{label}_tbeam")

    # Run all the way over the shaft at full Speed Booster speed first: Samus runs faster (~4.5 px/f)
    # than a Power Bomb blast wave expands (~2.5 px/f), so dropping PB directly over (9,23..24) opens earliest.
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=g.ROOM_WASTELAND,
            guide=((st.samus_x, st.samus_y), (820, 128), (680, 132), (540, 120), (410, 122)),
            chords=with_pumps(("-", "L", "R", "A", "L+B", "L+A", "L+B+A", "L+B+X", "L+B+A+X")),
            goal_x=(382, 434),
            goal_y=(90, 144),
            goal_grounded=True,
            chunk=3,
            width=135,
            jobs=8,
            tube=85,
            speed_weight=12.0,
            watch=_WATCH_IFRAMES + ((ADDR_SPEED_COUNTER, 256),),
            reward=((ADDR_SPEED_COUNTER, 256, 3, 10.0), (ADDR_SPEED_COUNTER, 256, 4, 20.0)),
            no_damage=True,
            max_frames=200,
        ),
        label=f"{label}_west",
    )

    if read_room_tile_type(env, 9, 23) != 0 or read_room_tile_type(env, 9, 24) != 0:
        for k in range(20):
            st = session.state
            if is_morph(st.pose) and st.selected_item == 3:
                break
            btns: list[str] = []
            if not is_morph(st.pose) and k % 2 == 0:
                btns.append("DOWN")
            if st.selected_item != 3 and k % 2 == 1:
                btns.append("SELECT")
            hold(session, 1, *btns, reason=f"{label}_pb_prep")
        pb0 = session.state.power_bombs
        hold(session, 1, "X", reason=f"{label}_pb")
        if session.state.power_bombs != pb0 - 1:
            place_power_bomb(session, label=f"{label}_pb_fb")
        else:
            hold(session, 1, "Y", reason=f"{label}_pb_cancel")

        # Live damageless rollout: pick the closest zero-damage x to the shaft while the PB fuse ticks.
        snap = env.em.get_state()
        hp0 = session.state.health
        best_wait_x = None
        best_score: tuple[int, int] | None = None
        try:
            for tx in (384, 392, 400, 408, 416, 426, 438, 452):
                env.em.set_state(snap)
                env.data.update_ram()
                p = RolloutSession(env)
                for k in range(150):
                    st = p.state
                    if st.health <= 0:
                        break
                    if read_room_tile_type(env, 9, 23) == 0 and read_room_tile_type(env, 9, 24) == 0:
                        ok = True
                        for _ in range(16):
                            st2 = p.state
                            if st2.health <= 0:
                                ok = False
                                break
                            if st2.samus_y >= 152:
                                break
                            k2 = ("LEFT",) if st2.samus_x > 388 else ("RIGHT",) if st2.samus_x < 380 else ()
                            hold(p, 1, *k2, reason="pb_verify")
                        if ok and p.state.health > 0:
                            dmg = max(0, hp0 - p.state.health)
                            score = (dmg, k + abs(st.samus_x - 384) // 2)
                            if best_score is None or score < best_score:
                                best_score = score
                                best_wait_x = tx
                        break
                    keys = ("LEFT",) if st.samus_x > tx + 2 else ("RIGHT",) if st.samus_x < tx - 2 else ()
                    hold(p, 1, *keys, reason="pb_probe")
        finally:
            env.em.set_state(snap)
            env.data.update_ram()
        wait_x = best_wait_x if best_wait_x is not None else 416
        for _ in range(160):
            st = check_alive_and_room(session, (g.ROOM_WASTELAND,), label=label)
            if read_room_tile_type(env, 9, 23) == 0 and read_room_tile_type(env, 9, 24) == 0:
                break
            keys = ("LEFT",) if st.samus_x > wait_x + 2 else ("RIGHT",) if st.samus_x < wait_x - 2 else ()
            hold(session, 1, *keys, reason=f"{label}_pb_wait")

    def _run_shaft(sess: ControllerSession, switch_y: int, clear_y: int, e11_back_y: int) -> int | None:
        ducked = False
        for f in range(620):
            st = check_alive_and_room(sess, (g.ROOM_WASTELAND,), label=label)
            y = st.samus_y
            if y >= 616 and st.samus_x <= 368:
                return f
            if 150 <= y < 608 and not is_morph(st.pose):
                hold(sess, 1, *(("DOWN",) if f % 2 == 0 else ()), reason=f"{label}_shaft_m")
                continue
            if 240 <= y <= 275 and read_room_tile_type(env, 17, 25) != 0:
                if not is_morph(st.pose):
                    morph_pose_confirmed(sess, label=f"{label}_r17_m")
                if abs(st.samus_x - 408) > 6:
                    hold(sess, 1, "RIGHT" if st.samus_x < 408 else "LEFT", reason=f"{label}_r17_p")
                else:
                    hold(sess, 1, *(("X",) if f % 38 == 0 else ()), reason=f"{label}_r17_b")
                continue
            if y < switch_y:
                gx = 384
            elif y < clear_y:
                gx = 408  # pre-align over open r17 c25 while falling with zero bounce
            elif y < 448 and not ducked:
                gx = 384
            elif y < 480:
                s11 = next((e for e in list_enemies(sess) if e.slot == 11), None)
                if not ducked and s11 is not None and s11.y >= y - 12:
                    ducked = True
                if ducked and s11 is not None and s11.y > e11_back_y:
                    gx = 414
                else:
                    gx = 384
            elif y < 608:
                gx = 384
                keys = ("LEFT",) if st.samus_x > gx + 2 else ("RIGHT",) if st.samus_x < gx - 2 else ()
                if y >= 570 and st.selected_item != 2 and (f % 2 == 0):
                    hold(sess, 1, *keys, "SELECT", reason=f"{label}_s9_sel")
                    continue
                hold(sess, 1, *keys, reason=f"{label}_shaft")
                continue
            else:
                gx = 336
                if is_morph(st.pose):
                    hold(sess, 1, "LEFT", "B", "UP", reason=f"{label}_dstand_early")
                else:
                    hold(sess, 1, "LEFT", "B", reason=f"{label}_dleft_early")
                continue
            keys = ("LEFT",) if st.samus_x > gx + 2 else ("RIGHT",) if st.samus_x < gx - 2 else ()
            hold(sess, 1, *keys, reason=f"{label}_shaft")
        return None

    hp_shaft0 = session.state.health
    fast_shaft_done = False
    if hp_shaft0 >= 45:
        from super_metroid.ram import read_wram_u16 as _ru16_wl

        st_s = session.state
        rm_w = _ru16_wl(env, 0x07A5)
        t17_25 = 0x10002 + 2 * (17 * rm_w + 25)
        shaft_chords = ("-", "L", "R", "U", "D", "L+B", "L+U", "L+B+U", "L+A", "A", "SE", "L+SE")
        # The record drops onto the upper Kzan's spikes and takes the hit (-50); the knockback carries
        # Samus past both crushers to the bottom (~150f vs a ~510f ride). Only from a healthy entry.
        healthy = hp_shaft0 >= 100
        # Never roll back after a leg has played: the recorder keeps every frame stepped,
        # so a rollback would leave dead frames in the tape. A failed boost rides from where it is.
        committed = False
        if healthy:
            try:
                play_beam(
                    session,
                    BeamSpec(
                        room=g.ROOM_WASTELAND,
                        guide=((st_s.samus_x, st_s.samus_y), (384, 210), (408, 272), (384, 328)),
                        chords=shaft_chords, goal_x=(366, 404), goal_y=(318, 340),
                        chunk=3, width=160, jobs=8, tube=60, speed_weight=18.0, no_damage=True,
                        watch=_WATCH_IFRAMES + ((t17_25, 0x1000),),
                        reward=((t17_25, 0x1000, 0, 80.0),), max_frames=200,
                    ),
                    label=f"{label}_kzan_top",
                )
                committed = True
                st_k = session.state
                play_beam(
                    session,
                    BeamSpec(
                        room=g.ROOM_WASTELAND,
                        guide=((st_k.samus_x, st_k.samus_y), (384, 460), (384, 598), (350, 620)),
                        # Clear of the lower Kzan's column (its spikes drain a stalled Samus).
                        chords=shaft_chords, goal_x=(312, 370), goal_y=(612, 658),
                        chunk=3, width=360, jobs=10, tube=95, speed_weight=18.0, energy_weight=0.4,
                        no_damage=False, max_damage=55, watch=_WATCH_IFRAMES, max_frames=300,
                    ),
                    label=f"{label}_kzan_boost",
                )
                fast_shaft_done = session.state.samus_y >= 604 and session.state.health >= 20
            except TimeoutError:
                fast_shaft_done = False
        if not fast_shaft_done and not committed:
            try:
                play_beam(
                    session,
                    BeamSpec(
                        room=g.ROOM_WASTELAND,
                        guide=(
                            (st_s.samus_x, st_s.samus_y), (384, 210), (408, 272),
                            (384, 340), (384, 460), (384, 598), (350, 620),
                        ),
                        chords=shaft_chords,
                        goal_x=(312, 392),
                        goal_y=(606, 658),
                        chunk=3,
                        width=360 if healthy else 160,
                        jobs=10 if healthy else 8,
                        tube=95 if healthy else 75,
                        speed_weight=18.0,
                        energy_weight=0.4,
                        no_damage=False,
                        max_damage=55 if healthy else min(35, hp_shaft0 - 20),
                        watch=_WATCH_IFRAMES + ((t17_25, 0x1000),),
                        reward=((t17_25, 0x1000, 0, 80.0),),
                        max_frames=360 if healthy else 220,
                    ),
                    label=f"{label}_fast_shaft",
                )
                committed = True
                fast_shaft_done = session.state.samus_y >= 604 and session.state.health >= 20
            except TimeoutError:
                fast_shaft_done = False

    if not fast_shaft_done:
        snap_ride = env.em.get_state()  # the shaft start unless a boost leg already played
        hp_ride0 = session.state.health
        best_shaft: tuple[int, tuple[int, int, int]] | None = None
        try:
            for cfg in ((200, 268, 452), (198, 268, 452), (200, 275, 452), (175, 275, 452), (204, 268, 452)):
                env.em.set_state(snap_ride)
                env.data.update_ram()
                p = RolloutSession(env)
                try:
                    rf = _run_shaft(p, *cfg)
                except Exception:
                    rf = None
                if rf is not None and p.state.health >= hp_ride0:
                    if best_shaft is None or rf < best_shaft[0]:
                        best_shaft = (rf, cfg)
        finally:
            env.em.set_state(snap_ride)
            env.data.update_ram()
        chosen_shaft = best_shaft[1] if best_shaft is not None else (200, 268, 452)
        _run_shaft(session, *chosen_shaft)
    if session.state.samus_y < 600:
        raise TimeoutError(f"{label}: shaft descent did not reach r38..41: ({session.state.samus_x},{session.state.samus_y})")

    for _ in range(18):
        if not is_morph(session.state.pose):
            break
        hold(session, 1, "LEFT", "B", "UP", reason=f"{label}_dstand")
    if read_room_tile_type(env, 38, 17) != 0:
        if session.state.selected_item != 2:
            fast_select_weapon(session, 2, label=f"{label}_sel_s")
        s0 = session.state.super_missiles
        for f in range(35):
            st = session.state
            if st.super_missiles < s0:
                break
            if st.facing_left and st.samus_y >= 612:
                # Tap, not hold: a press made in the landing pose fires nothing (fast-shaft arrival).
                hold(session, 1, "LEFT", "B", *(("X",) if f % 2 == 0 else ()), reason=f"{label}_dsuper")
            else:
                hold(session, 1, "LEFT", "B", reason=f"{label}_dland")
        hold(session, 1, "LEFT", "B", "Y", reason=f"{label}_dbeam")
    for f in range(80):
        st = check_alive_and_room(session, (g.ROOM_WASTELAND, g.ROOM_METAL_PIRATES), label=label)
        if st.room_id == g.ROOM_METAL_PIRATES or st.game_state != 8 or st.door_transition:
            break
        hold(session, 1, "LEFT", "B", *(("L",) if f % 2 == 0 and st.vertical_direction == 0 else ()), reason=f"{label}_drun")
    return beam_door_exit(
        session, g.ROOM_METAL_PIRATES, "LEFT", label=label,
        shoot_y=(608, 668), keep_y=646, allowed_rooms=(g.ROOM_WASTELAND, g.ROOM_METAL_PIRATES),
    )


def _plowerhouse_bottom_sprint(
    session: ControllerSession,
    *,
    stop_x: int = 0,
    dash_drop: bool = True,
    hop_s: int = 0,
    hop_l: int = 0,
    target_x: int = 185,
    max_f: int = 175,
) -> tuple[int, int] | None:
    """Drop cleanly into Gap 1 (optionally with an early mini-hop) and arm-pump sprint along the bottom floor."""
    for f in range(max_f):
        st = session.state
        if st.health <= 0:
            return None
        if st.samus_y >= 218 and st.samus_x <= target_x:
            return (f, st.health)
        if hop_l > 0 and hop_s <= f < hop_s + hop_l:
            hold(session, 1, "LEFT", "B", "A", reason="prkd_plowerhouse_drop_hop")
        elif st.samus_y < 178 and stop_x > 0 and st.samus_x <= stop_x:
            hold(session, 1, reason="prkd_plowerhouse_drop_gap1")
        elif st.vertical_direction == 0 and f % 2 == 0 and (dash_drop or st.samus_y >= 218):
            hold(session, 1, "LEFT", "B", "L", reason="prkd_plowerhouse_sprint_pump")
        elif dash_drop or st.samus_y >= 178:
            hold(session, 1, "LEFT", "B", reason="prkd_plowerhouse_sprint")
        else:
            hold(session, 1, "LEFT", reason="prkd_plowerhouse_walk_drop")
    return None


def _plowerhouse_direct_run(
    session: ControllerSession,
    *,
    hop_s: int,
    hop_l: int,
    jump_x: int,
    j_len: int,
    brake_f: int = 0,
    max_f: int = 215,
) -> tuple[int, int] | None:
    """Drop into Gap 1, arm-pump sprint along the bottom floor, jump out Gap 4 and shoot straight into the door."""
    jumped = False
    j_rem = 0
    for f in range(max_f):
        st = session.state
        if st.health <= 0:
            return None
        if st.room_id == g.ROOM_LN_FARMING or st.game_state != 8 or st.door_transition:
            return (f, st.health)
        if brake_f > 0 and f < brake_f:
            hold(session, 1, "RIGHT", *(("X",) if f == 0 else ()), reason="prkd_plowerhouse_brake")
            continue
        btns = ["LEFT", "B"]
        if hop_l > 0 and hop_s <= f < hop_s + hop_l:
            btns.append("A")
        elif not jumped and st.samus_y >= 218 and st.samus_x <= jump_x:
            jumped = True
            j_rem = j_len
        if j_rem > 0:
            btns.append("A")
            j_rem -= 1
        elif st.vertical_direction == 0 and f % 2 == 0:
            btns.append("L")
        if st.samus_x < 142 and st.samus_y < 168 and f % 4 == 0:
            btns.append("X")
        hold(session, 1, *btns, reason="prkd_plowerhouse_direct")
    return None


def play_prkd_plowerhouse(session: ControllerSession) -> SuperMetroidState:
    """Row 120 (0xB482 -> 0xB37A): bottom acid Speed-Booster sprint + gap c5..7 Hi-Jump exit (low-HP top fallback)."""
    label = "prkd_plowerhouse"
    require_room(session, g.ROOM_PLOWERHOUSE, label)
    st0 = session.state
    env = session.env

    # Fast bottom Speed-Booster route when Samus has comfortable HP (~64 HP cost; ~355-365f vs 543f top).
    if st0.health >= 90:
        snap = env.em.get_state()
        best_direct: tuple[tuple[float, int], tuple[int, int, int, int, int]] | None = None
        brake_opts = (0, 3, 6, 10) if st0.vertical_direction != 0 else (0,)
        try:
            for brake_f in brake_opts:
                for hop_s, hop_l in ((14, 1), (10, 2), (12, 1), (8, 3), (8, 4), (0, 0)):
                    for jump_x in (148, 140, 156, 132):
                        for j_len in (12, 14, 16):
                            env.em.set_state(snap)
                            env.data.update_ram()
                            p = RolloutSession(env)
                            res = _plowerhouse_direct_run(
                                p, hop_s=hop_s, hop_l=hop_l, jump_x=jump_x, j_len=j_len, brake_f=brake_f,
                            )
                            if res is not None:
                                f_arr, hp_arr = res
                                key = (f_arr - max(0, hp_arr - 45) * 0.1, -hp_arr)
                                if best_direct is None or key < best_direct[0]:
                                    best_direct = (key, (hop_s, hop_l, jump_x, j_len, brake_f))
        finally:
            env.em.set_state(snap)
            env.data.update_ram()
        if best_direct is not None:
            hop_s, hop_l, jump_x, j_len, brake_f = best_direct[1]
            res = _plowerhouse_direct_run(
                session, hop_s=hop_s, hop_l=hop_l, jump_x=jump_x, j_len=j_len, brake_f=brake_f, max_f=225,
            )
            if res is not None:
                return wait_ordinary_room(session, g.ROOM_LN_FARMING, settle_frames=320, label=label)
            env.em.set_state(snap)
            env.data.update_ram()

        best_key: tuple[float, int] | None = None
        best_cfg: tuple[int, bool, int, int] | None = None
        candidates = (
            (0, True, 12, 1),
            (0, True, 10, 2),
            (0, True, 14, 1),
            (0, True, 0, 0),
            (674, True, 0, 0),
            (664, True, 0, 0),
        )
        try:
            for stop_x, dash_drop, hop_s, hop_l in candidates:
                env.em.set_state(snap)
                env.data.update_ram()
                p = RolloutSession(env)
                res = _plowerhouse_bottom_sprint(p, stop_x=stop_x, dash_drop=dash_drop, hop_s=hop_s, hop_l=hop_l)
                if res is not None:
                    f_arr, hp_arr = res
                    key = (f_arr - max(0, hp_arr - 45) * 0.15, -hp_arr)
                    if best_key is None or key < best_key:
                        best_key = key
                        best_cfg = (stop_x, dash_drop, hop_s, hop_l)
        finally:
            env.em.set_state(snap)
            env.data.update_ram()
        if best_cfg is not None:
            _plowerhouse_bottom_sprint(
                session, stop_x=best_cfg[0], dash_drop=best_cfg[1], hop_s=best_cfg[2], hop_l=best_cfg[3],
            )
            st1 = session.state
            door_spec = BeamSpec(
                room=g.ROOM_PLOWERHOUSE,
                guide=((st1.samus_x, st1.samus_y), (124, 224), (102, 160), (68, 134), (23, 134)),
                chords=("L+B", "L+B+A", "L+B+X", "L+B+A+X", "L+A", "L+X", "L", "A", "A+X", "L+B/L+B+l"),
                goal="door",
                goal_x=(12, 40),
                goal_y=(84, 160),
                chunk=2,
                width=120,
                jobs=8,
                tube=95,
                speed_weight=16.0,
                energy_weight=0.5,
                max_damage=max(15, min(35, st1.health - 10)),
                max_frames=85,
                watch=_WATCH_IFRAMES + ((ADDR_SPEED_COUNTER, 256),),
                extra_frames=8,
            )
            try:
                return play_door_leg(session, (door_spec,), g.ROOM_LN_FARMING, label=f"{label}_fast", keep=3)
            except TimeoutError:
                from dataclasses import replace as _dc_replace

                door_fb = _dc_replace(door_spec, chunk=3, width=160, max_frames=140, max_damage=max(20, st1.health - 5))
                return play_door_leg(session, (door_fb,), g.ROOM_LN_FARMING, label=f"{label}_fast_fb", keep=3)

    # Fallback: low-damage crossing over the upper platforms.
    st = session.state
    spec = BeamSpec(
        room=g.ROOM_PLOWERHOUSE,
        guide=((st.samus_x, st.samus_y), (666, 107), (575, 144), (485, 111),
               (390, 141), (295, 112), (210, 140), (108, 114), (44, 136), (23, 139)),
        chords=with_pumps(("-", "L", "R", "A", "X", "L+B", "L+A", "L+B+A", "L+X", "L+B+X", "L+A+X")),
        goal="door",
        goal_x=(12, 40),
        goal_y=(84, 156),
        width=180,
        chunk=4,
        jobs=16,
        tube=68,
        energy_weight=8.0,
        max_frames=440,
        max_damage=60,
        watch=_WATCH_IFRAMES,
    )
    return play_door_leg(session, (spec,), g.ROOM_LN_FARMING, label=label, keep=3)


def play_prkd_farming_to_ridley(session: ControllerSession) -> SuperMetroidState:
    """Row 121 (0xB37A -> 0xB32E): damageless pillar crossing + 1-Super Gadora eye kill + mini-hop Ridley door exit."""
    label = "prkd_farming_to_ridley"
    require_room(session, g.ROOM_LN_FARMING, label)
    if session.state.super_missiles < 1:
        raise RuntimeError(f"{label}: need S>=1 for Ridley green eye door")
    if session.state.selected_item != 0:
        ensure_beam_ready(session, label=label)
    st = session.state
    env = session.env
    west_spec = BeamSpec(
        room=g.ROOM_LN_FARMING,
        guide=((st.samus_x, st.samus_y), (640, 118), (554, 118), (455, 118),
               (360, 118), (260, 122), (160, 126), (104, 128), (44, 134)),
        chords=with_pumps(("-", "L", "R", "A", "L+B", "L+A", "L+B+A", "L+X", "L+B+X", "L+A+X", "L+B+A+X")),
        goal_x=(34, 60),
        goal_y=(96, 162),
        chunk=3,
        width=160,
        jobs=8,
        tube=82,
        speed_weight=16.0,
        watch=_WATCH_IFRAMES + ((ADDR_SPEED_COUNTER, 256),),
        reward=((ADDR_SPEED_COUNTER, 256, 3, 10.0), (ADDR_SPEED_COUNTER, 256, 4, 20.0)),
        no_damage=True,
        max_frames=380,
    )
    snap = env.em.get_state()
    try:
        play_beam(session, west_spec, label=f"{label}_west")
    except TimeoutError:
        env.em.set_state(snap)
        env.data.update_ram()
        from dataclasses import replace

        try:
            play_beam(session, replace(west_spec, chunk=4, tube=95, max_frames=460), label=f"{label}_west_fb")
        except TimeoutError:
            env.em.set_state(snap)
            env.data.update_ram()
            play_beam(
                session,
                replace(west_spec, chunk=4, tube=95, max_frames=460, no_damage=False, max_damage=max(0, st.health - 60), energy_weight=15.0),
                label=f"{label}_west_dmg",
            )
    for f in range(55):
        st = session.state
        if 36 <= st.samus_x <= 50 and st.vertical_direction == 0 and st.samus_y <= 156:
            break
        steer = moonwalk_steer(st, 42, tol=5, dash=False)
        sel = ("SELECT",) if st.selected_item != 2 and f % 2 == 0 else ()
        hold(session, 1, *steer, *sel, reason=f"{label}_epos")
    if not session.state.facing_left:
        hold(session, 1, "LEFT", reason=f"{label}_eface")
    if g._plm_instr(env, g._PLM_GADORA_EYE) is not None:
        if session.state.selected_item != 2:
            fast_select_weapon(session, 2, label=f"{label}_sel_s")
        for _ in range(420):
            if g._plm_instr(env, g._PLM_GADORA_EYE) is None:
                break
            check_alive_and_room(session, (g.ROOM_LN_FARMING, g.ROOM_RIDLEY), label=label)
            body_ip = g._plm_instr(env, g._PLM_GADORA_BODY)
            if body_ip in g._GADORA_OPEN_INSTRS and read_room_tile_type(env, 7, 1) == 0xC:
                snap = env.em.get_state()
                best_jf = None
                try:
                    for jf in (0, 2, 3, 4, 5, 6):
                        env.em.set_state(snap)
                        p = RolloutSession(env)
                        s0 = p.state.super_missiles
                        for k in range(14):
                            if p.state.super_missiles < s0:
                                break
                            hold(p, 1, *(("A",) if k < jf else ()), *(("X",) if k >= max(0, jf - 1) else ()), reason="probe_eye")
                        for _ in range(25):
                            if g._plm_instr(env, g._PLM_GADORA_EYE) is None:
                                best_jf = jf
                                break
                            hold(p, 1, reason="probe_hit")
                        if best_jf is not None:
                            break
                finally:
                    env.em.set_state(snap)
                if best_jf is not None:
                    s0 = session.state.super_missiles
                    for k in range(14):
                        if session.state.super_missiles < s0 or g._plm_instr(env, g._PLM_GADORA_EYE) is None:
                            break
                        hold(session, 1, *(("A",) if k < best_jf else ()), *(("X",) if k >= max(0, best_jf - 1) else ()), reason=f"{label}_eye")
                    for _ in range(30):
                        if g._plm_instr(env, g._PLM_GADORA_EYE) is None:
                            break
                        hold(session, 1, reason=f"{label}_eye_confirm")
                    break
            hold(session, 1, reason=f"{label}_ewait")
        if session.state.selected_item != 0:
            hold(session, 1, "Y", reason=f"{label}_beam")
    # Wait for Gadora death animation while facing left at x~37, then live-race a tight mini-hop into the blue door.
    for _ in range(160):
        body_ip = g._plm_instr(env, g._PLM_GADORA_BODY)
        if body_ip is None or body_ip == 0xC4E9:
            break
        hold(session, 1, "LEFT", reason=f"{label}_eye_die")
    snap_door = env.em.get_state()
    best_door: tuple[int, int, int] | None = None
    try:
        for delay in (0, 1, 2):
            for j_len in (5, 6, 7, 8):
                env.em.set_state(snap_door)
                env.data.update_ram()
                p = RolloutSession(env)
                for f in range(45):
                    st = p.state
                    if st.room_id == g.ROOM_RIDLEY or st.game_state != 8 or st.door_transition:
                        if best_door is None or f < best_door[0]:
                            best_door = (f, delay, j_len)
                        break
                    btns = ["LEFT", "B"]
                    if delay <= f < delay + j_len:
                        btns.append("A")
                    if f >= delay and (f - delay) % 3 == 0:
                        btns.append("X")
                    hold(p, 1, *btns, reason="probe_door")
    finally:
        env.em.set_state(snap_door)
        env.data.update_ram()
    if best_door is not None:
        _, delay, j_len = best_door
        for f in range(55):
            st = check_alive_and_room(session, (g.ROOM_LN_FARMING, g.ROOM_RIDLEY), label=label)
            if st.room_id == g.ROOM_RIDLEY or st.game_state != 8 or st.door_transition:
                return wait_ordinary_room(session, g.ROOM_RIDLEY, settle_frames=320, label=label)
            btns = ["LEFT", "B"]
            if delay <= f < delay + j_len:
                btns.append("A")
            if f >= delay and (f - delay) % 3 == 0:
                btns.append("X")
            hold(session, 1, *btns, reason=f"{label}_fast_door")
    return beam_door_exit(
        session, g.ROOM_RIDLEY, "LEFT", label=label,
        shoot_y=(96, 152), hop=True, allowed_rooms=(g.ROOM_LN_FARMING, g.ROOM_RIDLEY),
    )


__all__ = [
    "play_prkd_amphitheatre",
    "play_prkd_farming_to_ridley",
    "play_prkd_plowerhouse",
    "play_prkd_red_kihunter",
    "play_prkd_wasteland",
    "play_prkd_worst_room",
]
