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

    # 1. Climb to midair launch point below the bombable ceiling
    st = session.state
    play_beam(
        session,
        BeamSpec(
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
        ),
        label=f"{label}_pb_launch",
    )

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

    env = session.env
    snap = env.em.get_state()
    best_ret, best_e = ("LEFT", 45), -1
    try:
        for d_key in ("LEFT", "RIGHT", ""):
            for dur in (0, 15, 30, 45, 60):
                if not d_key and dur:
                    continue
                env.em.set_state(snap)
                p = RolloutSession(env)
                if d_key and dur:
                    hold(p, dur, d_key, reason="retreat_probe")
                hold(p, 155 - dur, reason="fuse_probe")
                if read_room_tile_type(env, 58, 7) == 0 and read_room_tile_type(env, 59, 7) == 0:
                    if p.state.health > best_e:
                        best_e, best_ret = p.state.health, (d_key, dur)
                        if best_e >= session.state.health:
                            break
            if best_e >= session.state.health:
                break
    finally:
        env.em.set_state(snap)
    d_key, dur = best_ret
    if d_key and dur:
        hold(session, dur, d_key, reason=f"{label}_retreat")
    hold(session, 155 - dur, reason=f"{label}_fuse")
    if read_room_tile_type(env, 58, 7) or read_room_tile_type(env, 59, 7):
        raise RuntimeError(f"{label}: ceiling did not open")

    # 3. Climb through opened ceiling -> middle weave -> wide r39 left gap -> top east door
    stand_fully(session, label=f"{label}_unmorph")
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
        label=f"{label}_open_right",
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
        energy_weight=1.5,
        max_frames=280,
        max_drop=145,
        miss_cost=18,
        footing_quota=0.28,
    )
    return play_door_leg(session, (door_spec,), g.ROOM_AMPHITHEATRE, label=f"{label}_upper_b", keep=4)


def play_prkd_amphitheatre(session: ControllerSession) -> SuperMetroidState:
    """Row 116 (0xB4E5 -> 0xB585): drop under hanging wall, grounded-seat wall-jump climb to east door."""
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
            chords=_BASE_MOTION + ("R+A+X", "R+B+X"),
            goal_x=(774, 828),
            goal_y=(900, 926),
            goal_grounded=True,
            chunk=4,
            width=140,
            jobs=8,
            tube=110,
            watch=_WATCH_IFRAMES,
            energy_weight=6.0,
            max_frames=360,
            max_drop=120,
            miss_cost=20,
            footing_quota=0.25,
        ),
        label=f"{label}_leg1",
    )

    st = session.state
    leg2_spec = BeamSpec(
        room=g.ROOM_AMPHITHEATRE,
        guide=((st.samus_x, st.samus_y), (850, 860), (920, 795), (850, 720),
               (768, 645), (710, 580), (640, 490), (576, 420)),
        chords=_BASE_MOTION + ("R+A+X", "R+B+X", "L+A+X", "A+X"),
        goal_x=(530, 610),
        goal_y=(400, 430),
        goal_grounded=True,
        chunk=4,
        width=160,
        jobs=8,
        tube=95,
        watch=_WATCH_IFRAMES,
        energy_weight=6.0,
        max_frames=460,
        max_drop=125,
        miss_cost=16,
        footing_quota=0.27,
    )
    from super_metroid.routes.skills.beam import beam_search
    from dataclasses import replace as _dc_replace
    import numpy as _np

    env = session.env
    start_l2 = env.em.get_state()
    idle_act = _np.zeros(12, dtype=_np.int8)

    def _pick_safe_l2(hits):
        for cand in hits:
            env.em.set_state(start_l2)
            for act in cand.actions:
                env.step(act)
            env.data.update_ram()
            hp0 = int(env.data.memory.blocks[0x7E0000][0x09C2]) | (int(env.data.memory.blocks[0x7E0000][0x09C3]) << 8)
            safe = True
            for _ in range(8):
                env.step(idle_act)
                env.data.update_ram()
                hp1 = int(env.data.memory.blocks[0x7E0000][0x09C2]) | (int(env.data.memory.blocks[0x7E0000][0x09C3]) << 8)
                gs1 = int(env.data.memory.blocks[0x7E0000][0x0998]) | (int(env.data.memory.blocks[0x7E0000][0x0999]) << 8)
                if hp1 < hp0 or gs1 != 8:
                    safe = False
                    break
            if safe:
                return cand
        return None

    hits_l2 = beam_search(
        start_l2,
        leg2_spec,
        keep=48,
        log=lambda line: print(f"[{label}_leg2]{line}", flush=True),
    )
    if not hits_l2:
        raise TimeoutError(f"{label}_leg2: beam found no goal within {leg2_spec.max_frames}f from {session.state}")
    picked_l2 = _pick_safe_l2(hits_l2)
    if picked_l2 is None:
        for alt_gx in ((596, 622), (528, 548)):
            alt_hits = beam_search(
                start_l2,
                _dc_replace(leg2_spec, goal_x=alt_gx, extra_frames=24, width=220),
                keep=64,
                log=lambda line: print(f"[{label}_leg2_alt]{line}", flush=True),
            )
            picked_l2 = _pick_safe_l2(alt_hits)
            if picked_l2 is not None:
                break
    if picked_l2 is None:
        picked_l2 = hits_l2[0]
    env.em.set_state(start_l2)
    env.data.update_ram()
    for act in picked_l2.actions:
        session.step(act, f"{label}_leg2")

    st = session.state
    # Carry the jump out of the west turn into the eastbound platform run.
    # Searching through to the door keeps the run-up for the next platform.
    upper = BeamSpec(
        room=g.ROOM_AMPHITHEATRE,
        guide=((st.samus_x, st.samus_y), (485, 360), (413, 357), (393, 302), (410, 240),
               (463, 205), (535, 190), (590, 203), (685, 183), (760, 177), (861, 163), (1000, 139)),
        chords=with_pumps(_BASE_MOTION + (
            "R+A+X", "R+B+X", "L+A+X", "L+B+X", "A+X", "R+A+B+X", "L+A+B+X", "X",
        )),
        goal="door",
        goal_x=(974, 1023),
        goal_y=(110, 160),
        chunk=4,
        width=165,
        jobs=8,
        tube=105,
        no_damage=True,
        max_frames=410,
        max_drop=150,
        miss_cost=16,
        footing_quota=0.25,
        watch=_WATCH_IFRAMES + ((ADDR_SPEED_COUNTER, 256),),
        reward=((ADDR_SPEED_COUNTER, 256, 3, 10.0), (ADDR_SPEED_COUNTER, 256, 4, 18.0)),
    )
    try:
        return play_door_leg(session, (upper,), g.ROOM_RED_KIHUNTER, label=f"{label}_upper", keep=5)
    except TimeoutError:
        print(f"[{label}] upper run found no safe door line; using the platform handoff", flush=True)

    play_beam(
        session,
        BeamSpec(
            room=g.ROOM_AMPHITHEATRE,
            guide=((st.samus_x, st.samus_y), (485, 360), (410, 310), (355, 294), (332, 254), (425, 215), (565, 198)),
            chords=_BASE_MOTION + ("R+A+X", "R+B+X", "L+A+X", "L+B+X", "A+X"),
            goal_x=(405, 635),
            goal_y=(170, 224),
            chunk=4,
            width=160,
            jobs=8,
            tube=90,
            watch=_WATCH_IFRAMES,
            energy_weight=4.0,
            max_frames=360,
            max_drop=145,
            miss_cost=18,
            footing_quota=0.28,
        ),
        label=f"{label}_leg3",
    )

    st = session.state
    door_spec = BeamSpec(
        room=g.ROOM_AMPHITHEATRE,
        guide=((st.samus_x, st.samus_y), (610, 195), (725, 180), (840, 152), (945, 130), (998, 128)),
        chords=_BASE_MOTION + ("R+X", "R+A+X", "R+B+X", "L+A+X", "A+X", "X"),
        goal="door",
        goal_x=(976, 1020),
        goal_y=(96, 158),
        chunk=4,
        width=160,
        jobs=8,
        tube=85,
        watch=_WATCH_IFRAMES,
        energy_weight=3.0,
        max_frames=320,
        max_drop=140,
        miss_cost=18,
        footing_quota=0.25,
    )
    return play_door_leg(session, (door_spec,), g.ROOM_RED_KIHUNTER, label=f"{label}_leg4", keep=4)


def play_prkd_red_kihunter(session: ControllerSession) -> SuperMetroidState:
    """Row 117 (0xB585 -> 0xB5D5): damageless 3-zig descent past Red Kihunters + 1-PB yellow floor hatch."""
    label = "prkd_red_kihunter"
    require_room(session, g.ROOM_RED_KIHUNTER, label)
    if session.state.power_bombs < 1:
        raise RuntimeError(f"{label}: need PB>=1 for yellow floor hatch")
    ensure_beam_ready(session, label=label)
    env = session.env

    if read_room_tile_type(env, 10, 9) != 0 and read_room_tile_type(env, 10, 6) != 0:
        for f in range(180):
            st = session.state
            if st.samus_y >= 175:
                break
            if read_room_tile_type(env, 10, 6) == 0:
                hold(session, 1, *moonwalk_steer(st, 104, tol=3, dash=True), reason=f"{label}_drop_c6")
            elif st.samus_x < 94:
                hold(session, 1, "RIGHT", "B", "L", *(("X",) if f % 4 == 0 else ()), reason=f"{label}_top_run")
            elif abs(st.samus_x - 104) > 8:
                hold(session, 1, *moonwalk_steer(st, 104, tol=6, dash=False), reason=f"{label}_top_pos")
            elif st.vertical_direction == 0 and f % 12 == 0:
                hold(session, 1, "A", reason=f"{label}_top_j")
            elif st.vertical_direction == 0:
                hold(session, 1, *moonwalk_steer(st, 104, tol=3, dash=False), "L", *(("X",) if f % 4 == 0 else ()), reason=f"{label}_top_c6")
            else:
                hold(session, 1, "DOWN", *(("X",) if f % 4 == 0 else ()), reason=f"{label}_top_d")

    red_chords = _BASE_MOTION + ("D+X", "R+B+X", "L+B+X", "R+A+X", "L+A+X", "R+l+X", "L+l+X")
    last_y, stall = -1, 0
    for f in range(360):
        st = check_alive_and_room(session, (g.ROOM_RED_KIHUNTER,), label=label)
        y = st.samus_y
        if y >= 335:
            break
        if 220 <= y <= 265 and read_room_tile_type(env, 16, 7) != 0:
            if abs(st.samus_x - 124) > 10:
                hold(session, 1, *moonwalk_steer(st, 124, tol=8, dash=False), reason=f"{label}_r16_pos")
            elif st.vertical_direction == 0 and f % 14 == 0:
                hold(session, 1, "A", reason=f"{label}_r16_j")
            else:
                hold(session, 1, "DOWN", *(("X",) if f % 4 == 0 else ()), reason=f"{label}_r16_s")
            continue
        stall = stall + 1 if (st.vertical_direction == 0 and y == last_y) else 0
        last_y = y
        keys = moonwalk_steer(st, 192, tol=5, dash=True)
        if stall >= 8:
            hold(session, 6, *(keys or ("LEFT",)), "A", reason=f"{label}_dhop")
            stall = 0
            continue
        hold(session, 1, *keys, reason=f"{label}_drop_top")

    # Search from above the last shelf, before committing to the left chute.
    # The first hunter can sweep the chute before Samus reaches its bottom.
    st = session.state
    upper = BeamSpec(
        room=g.ROOM_RED_KIHUNTER,
        guide=((st.samus_x, st.samus_y), (177, 395), (119, 395), (73, 413),
               (71, 462), (143, 471), (189, 490), (192, 525)),
        chords=red_chords + _HUNTER_SHOTS + ("D", "D+A", "R+D", "L+D", "X"),
        goal_x=(165, 234),
        goal_y=(505, 548),
        chunk=3,
        width=175,
        jobs=8,
        tube=72,
        watch=_WATCH_IFRAMES + _HUNTER_WATCH[:8],  # first hunter and its wings
        no_damage=True,
        max_frames=260,
    )
    try:
        play_beam(session, upper, label=f"{label}_upper_hunter")
        first_turn = 2
    except TimeoutError:
        first_turn = 1

    for idx, (guide, gx, gy, mf) in enumerate((
        (((105, 390), (57, 418), (120, 455), (195, 475), (200, 520)), (165, 240), (505, 555), 260),
        (((110, 540), (64, 575), (120, 625), (60, 665), (50, 720)), (20, 105), (705, 760), 180),
        (((125, 745), (195, 770), (195, 825)), (150, 240), (805, 865), 160),
    ), 1):
        if idx < first_turn:
            continue
        st = session.state
        if idx == 2:
            # The west chute and the run back east share a Kihunter encounter.
            # Judge the whole crossing so an early drop cannot strand Samus
            # in the winged hunter's swoop before the next search starts.
            linked = BeamSpec(
                room=g.ROOM_RED_KIHUNTER,
                guide=((st.samus_x, st.samus_y), (150, 555), (147, 618), (120, 660), (52, 697), (55, 737),
                       (66, 762), (160, 763), (178, 785), (174, 841), (158, 882)),
                chords=red_chords + _HUNTER_SHOTS + ("D", "D+A", "R+D", "L+D"),
                goal_x=(148, 195),
                goal_y=(864, 899),
                chunk=3,
                width=200,
                jobs=8,
                tube=85,
                watch=_WATCH_IFRAMES + _HUNTER_WATCH,
                no_damage=True,
                max_frames=350,
            )
            try:
                play_beam(session, linked, label=f"{label}_lower_hunters")
            except TimeoutError:
                print(f"[{label}] linked descent found no safe line; searching each turn", flush=True)
            else:
                break
        spec = BeamSpec(
            room=g.ROOM_RED_KIHUNTER,
            guide=((st.samus_x, st.samus_y), *guide),
            chords=red_chords,
            goal_x=gx,
            goal_y=gy,
            chunk=4,
            width=110,
            jobs=8,
            tube=85,
            watch=_WATCH_IFRAMES,
            no_damage=True,
            max_frames=mf,
        )
        snap = env.em.get_state()
        try:
            play_beam(session, spec, label=f"{label}_zig{idx}")
        except TimeoutError:
            if st.health <= 20:
                raise
            env.em.set_state(snap)
            env.data.update_ram()
            from dataclasses import replace

            play_beam(
                session,
                replace(spec, no_damage=False, max_damage=max(1, st.health - 12), energy_weight=25.0),
                label=f"{label}_zig{idx}_dmg",
            )

    # Cross the spire with the momentum from the west drop. The bottom
    # approach can also start in morph if the search finds a low landing.
    st = session.state
    spire = BeamSpec(
        room=g.ROOM_RED_KIHUNTER,
        guide=((st.samus_x, st.samus_y), (154, 891), (88, 904), (58, 929), (63, 964), (87, 961),
               (119, 972), (145, 1009), (150, 1040), (136, 1087), (124, 1119), (119, 1140)),
        chords=with_pumps(_BASE_MOTION + ("L+D", "R+D", "A+D", "R+B+A+D", "D", "R+A+X", "L+A+X")),
        goal_x=(105, 131),
        goal_y=(1123, 1145),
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
        if y >= 1125 and st.samus_x <= 132 and st.vertical_direction == 0:
            break
        if 960 <= y <= 1045 and st.samus_x < 104 and st.vertical_direction == 0:
            if st.samus_x > 72:
                hold(session, 8, "LEFT", "B", reason=f"{label}_spire_back")
            hold(session, 22, "RIGHT", "B", "A", reason=f"{label}_spire_hop")
            stall = 0
            continue
        stall = stall + 1 if (st.vertical_direction == 0 and y == last_y) else 0
        last_y = y
        gx = 40 if y < 932 else (152 if y < 1055 else 112)
        keys = moonwalk_steer(st, gx, tol=5, dash=True)
        if stall >= 8:
            hold(session, 6, *(keys or ("LEFT",)), "A", reason=f"{label}_dhop")
            stall = 0
            continue
        hold(session, 1, *keys, reason=f"{label}_drop_bot")
    if session.state.samus_y < 1120 or session.state.samus_x > 140:
        raise TimeoutError(f"{label}: descent did not reach r71 c6..7: ({session.state.samus_x},{session.state.samus_y})")

    morph_pose_confirmed(session, label=f"{label}_bm")
    if session.state.selected_item != 0:
        fast_select_weapon(session, 0, label=f"{label}_bbeam")
    if read_room_tile_type(env, 71, 9) != 0 or session.state.samus_y < 1156:
        for _ in range(260):
            st = session.state
            if read_room_tile_type(env, 71, 9) == 0 and st.samus_x >= 164 and st.samus_y >= 1138:
                break
            if st.samus_y < 1136:
                hold(session, 1, "LEFT" if st.samus_x > 114 else "RIGHT", reason=f"{label}_b71_drop")
            elif read_room_tile_type(env, 71, 9) == 0:
                hold(session, 1, "RIGHT", reason=f"{label}_b71_roll")
            elif abs(st.samus_x - 134) > 5:
                hold(session, 1, "RIGHT" if st.samus_x < 134 else "LEFT", reason=f"{label}_b71_pos")
            else:
                hold(session, 2, "X", reason=f"{label}_b71_bomb")
                for _ in range(44):
                    if read_room_tile_type(env, 71, 9) == 0:
                        break
                    hold(session, 1, *(("LEFT",) if session.state.samus_x > 114 else ()), reason=f"{label}_b71_dodge")
        for _ in range(260):
            st = session.state
            if st.samus_y >= 1156:
                break
            if st.samus_y < 1136:
                hold(session, 1, "LEFT" if st.samus_x > 114 else "RIGHT", reason=f"{label}_b72a_rec")
            elif abs(st.samus_x - 168) > 5:
                hold(session, 1, "RIGHT" if st.samus_x < 168 else "LEFT", reason=f"{label}_b72a_p")
            else:
                hold(session, 2, "X", reason=f"{label}_b72a_b")
                for _ in range(44):
                    if session.state.samus_y >= 1156:
                        break
                    hold(session, 1, *(("LEFT",) if session.state.samus_x > 144 else ()), reason=f"{label}_b72a_d")
    if read_room_tile_type(env, 72, 12) != 0:
        _morph_bomb_through(session, tile_row=72, tile_col=12, approach_x=184, direction="RIGHT", pass_x=548, label=f"{label}_b72b", timeout=420)
    else:
        for _ in range(260):
            if session.state.samus_x >= 548:
                break
            hold(session, 1, "RIGHT", reason=f"{label}_roll_r72")
    # From the end of the tunnel, one blast reaches the bomb block and the
    # yellow hatch. Roll into the shaft while the fuse runs.
    if session.state.samus_x < 548:
        raise TimeoutError(f"{label}: did not reach the east end of the morph tunnel")
    if read_room_tile_type(env, 77, 38) != 0:
        place_power_bomb(session, label=f"{label}_tunnel_pb", cancel_beam=False)
    elif read_room_tile_type(env, 71, 35) != 0:
        _morph_bomb_through(
            session, tile_row=71, tile_col=35, approach_x=548, direction="RIGHT",
            pass_x=586, label=f"{label}_b35", timeout=220,
        )
    for _ in range(320):
        st = check_alive_and_room(session, (g.ROOM_RED_KIHUNTER, g.ROOM_WASTELAND), label=label)
        if st.room_id == g.ROOM_WASTELAND or st.game_state != 8 or st.door_transition:
            return wait_ordinary_room(session, g.ROOM_WASTELAND, settle_frames=320, label=label)
        keys = ("LEFT",) if st.samus_x > 644 else ("RIGHT",) if st.samus_x < 628 else ()
        hold(session, 1, *keys, reason=f"{label}_fall_hatch")
    raise TimeoutError(f"{label}: missed bottom hatch at ({session.state.samus_x},{session.state.samus_y})")


def play_prkd_wasteland(session: ControllerSession) -> SuperMetroidState:
    """Row 118 (0xB5D5 -> 0xB62B): damageless tunnel entry, west corridor beam, 1-PB spike shaft, 1-Super green door."""
    label = "prkd_wasteland"
    require_room(session, g.ROOM_WASTELAND, label)
    if session.state.power_bombs < 1:
        raise RuntimeError(f"{label}: need PB>=1 for floor r9..11 c22..25")
    if session.state.super_missiles < 1:
        raise RuntimeError(f"{label}: need S>=1 for green door r38 c17")
    env = session.env
    ensure_beam_ready(session, label=label)

    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=g.ROOM_WASTELAND,
            guide=((st.samus_x, st.samus_y), (1368, 118), (1336, 138), (1304, 152)),
            chords=("-", "L", "R", "A", "D", "L+B", "L+A", "L+B+A", "R+A", "L+X", "L+B+X", "L+A+X", "D+A", "L+D"),
            goal_x=(1294, 1309),
            goal_y=(146, 158),
            goal_grounded=True,
            chunk=3,
            width=120,
            jobs=8,
            tube=90,
            watch=_WATCH_IFRAMES,
            no_damage=True,
            max_frames=160,
        ),
        label=f"{label}_entry",
    )

    _morph_bomb_through(session, tile_row=9, tile_col=80, approach_x=1304, direction="LEFT", pass_x=1020, label=f"{label}_t80", timeout=360)
    _morph_bomb_through(session, tile_row=9, tile_col=61, approach_x=1008, direction="LEFT", pass_x=940, label=f"{label}_t61", timeout=260)
    stand_fully(session, label=f"{label}_tstand")
    ensure_beam_ready(session, label=label)

    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=g.ROOM_WASTELAND,
            guide=((st.samus_x, st.samus_y), (820, 128), (680, 132), (540, 118), (420, 118), (392, 122)),
            chords=("-", "L", "R", "A", "L+B", "L+A", "L+B+A", "R+A", "L+X", "L+B+X", "L+A+X", "L+B+A+X"),
            goal_x=(372, 412),
            goal_y=(90, 148),
            goal_grounded=True,
            chunk=4,
            width=120,
            jobs=8,
            tube=85,
            watch=_WATCH_IFRAMES,
            no_damage=True,
            max_frames=240,
        ),
        label=f"{label}_west",
    )

    for _ in range(60):
        st = session.state
        if 370 <= st.samus_x <= 410 and st.vertical_direction == 0:
            break
        hold(session, 1, *moonwalk_steer(st, 392, tol=8, dash=False), reason=f"{label}_pb_pos")
    if read_room_tile_type(env, 9, 22) != 0:
        place_power_bomb(session, label=f"{label}_pb")
    for _ in range(180):
        if read_room_tile_type(env, 9, 22) == 0:
            break
        hold(session, 1, *(("RIGHT",) if session.state.samus_x < 410 else ()), reason=f"{label}_pb_wait")

    ducked_s11 = False
    for f in range(720):
        st = check_alive_and_room(session, (g.ROOM_WASTELAND,), label=label)
        y = st.samus_y
        if y >= 625 and st.samus_x <= 360:
            break
        if 240 <= y <= 275 and read_room_tile_type(env, 17, 25) != 0:
            if not is_morph(st.pose):
                morph_pose_confirmed(session, label=f"{label}_r17_m")
            if abs(st.samus_x - 408) > 6:
                hold(session, 1, "RIGHT" if st.samus_x < 408 else "LEFT", reason=f"{label}_r17_p")
            else:
                hold(session, 1, *(("X",) if f % 38 == 0 else ()), reason=f"{label}_r17_b")
            continue
        if y < 225:
            gx = 384
        elif y < 290:
            gx = 408
        elif y < 448 and not ducked_s11:
            gx = 384
        elif y < 480:
            s11 = next((e for e in list_enemies(session) if e.slot == 11), None)
            if s11 is not None and s11.y >= st.samus_y - 12:
                ducked_s11 = True
                gx = 414
            else:
                gx = 384
        elif y < 625:
            gx = 384
        else:
            gx = 340
        keys = ("LEFT",) if st.samus_x > gx + 3 else ("RIGHT",) if st.samus_x < gx - 3 else ()
        hold(session, 1, *keys, reason=f"{label}_shaft")
    if session.state.samus_y < 600:
        raise TimeoutError(f"{label}: shaft descent did not reach r38..41: ({session.state.samus_x},{session.state.samus_y})")

    stand_fully(session, label=f"{label}_dstand")
    if read_room_tile_type(env, 38, 17) != 0:
        for _ in range(90):
            st = session.state
            if st.samus_x <= 328 and st.vertical_direction == 0:
                break
            hold(session, 1, *moonwalk_steer(st, 316, tol=8, dash=False), reason=f"{label}_dpos")
        if not session.state.facing_left:
            hold(session, 1, "LEFT", reason=f"{label}_dface")
        fast_select_weapon(session, 2, label=f"{label}_sel_s")
        s0 = session.state.super_missiles
        for _ in range(12):
            if session.state.super_missiles < s0:
                break
            hold(session, 1, "X", reason=f"{label}_dsuper")
        fast_select_weapon(session, 0, label=f"{label}_dbeam")
        for _ in range(45):
            if read_room_tile_type(env, 38, 17) == 0:
                break
            hold(session, 1, reason=f"{label}_dwait")
    return beam_door_exit(
        session, g.ROOM_METAL_PIRATES, "LEFT", label=label,
        shoot_y=(608, 668), allowed_rooms=(g.ROOM_WASTELAND, g.ROOM_METAL_PIRATES),
    )


def play_prkd_plowerhouse(session: ControllerSession) -> SuperMetroidState:
    """Row 120 (0xB482 -> 0xB37A): beam-searched no-Space-Jump crossing above lava."""
    label = "prkd_plowerhouse"
    require_room(session, g.ROOM_PLOWERHOUSE, label)
    st = session.state
    spec = BeamSpec(
        room=g.ROOM_PLOWERHOUSE,
        guide=((st.samus_x, st.samus_y), (666, 107), (575, 144), (485, 111),
               (390, 141), (295, 112), (210, 140), (108, 114), (44, 136), (23, 139)),
        chords=("-", "L", "R", "A", "X", "L+B", "L+A", "L+B+A", "L+X", "L+B+X", "L+A+X"),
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
    """Row 121 (0xB37A -> 0xB32E): damageless pillar crossing + 1-Super Gadora eye kill into Ridley's Room."""
    label = "prkd_farming_to_ridley"
    require_room(session, g.ROOM_LN_FARMING, label)
    if session.state.super_missiles < 1:
        raise RuntimeError(f"{label}: need S>=1 for Ridley green eye door")
    ensure_beam_ready(session, label=label)
    st = session.state
    env = session.env
    west_spec = BeamSpec(
        room=g.ROOM_LN_FARMING,
        guide=((st.samus_x, st.samus_y), (640, 118), (554, 118), (455, 118),
               (360, 118), (260, 122), (160, 128), (44, 134)),
        chords=("-", "L", "R", "A", "X", "L+B", "L+A", "L+B+A", "L+X", "L+B+X", "L+A+X"),
        goal_x=(34, 52),
        goal_y=(108, 162),
        goal_grounded=True,
        chunk=4,
        width=160,
        jobs=16,
        tube=90,
        watch=_WATCH_IFRAMES,
        no_damage=True,
        max_frames=540,
    )
    snap = env.em.get_state()
    try:
        play_beam(session, west_spec, label=f"{label}_west")
    except TimeoutError:
        env.em.set_state(snap)
        env.data.update_ram()
        from dataclasses import replace

        play_beam(
            session,
            replace(west_spec, no_damage=False, max_damage=max(0, st.health - 60), energy_weight=15.0),
            label=f"{label}_west_dmg",
        )
    for _ in range(50):
        st = session.state
        if 36 <= st.samus_x <= 50 and st.vertical_direction == 0 and st.samus_y <= 156:
            break
        hold(session, 1, *moonwalk_steer(st, 42, tol=5, dash=False), reason=f"{label}_epos")
    if not session.state.facing_left:
        hold(session, 1, "LEFT", reason=f"{label}_eface")
    if g._plm_instr(env, g._PLM_GADORA_EYE) is not None:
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
        fast_select_weapon(session, 0, label=f"{label}_beam")
    for _ in range(160):
        if g._plm_instr(env, g._PLM_GADORA_BODY) is None:
            break
        hold(session, 1, reason=f"{label}_eye_die")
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
