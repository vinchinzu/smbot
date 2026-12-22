"""Restore-free reactive Lower Norfair gauntlet controllers (r258-r270): Fast Ripper -> settled Ridley entrance 0xB32E.

Collapses Red Kihunter Shaft (r263-r265, skipping the Fireflea roundtrip) and Metal Pirates
(r267-r268, delegating cleanly to ``play_metal_pirates_clean_room``), and stops at the settled
Ridley's Room entrance (``0xB32E``) without touching the Ridley fight (r271).
"""

from __future__ import annotations

from super_metroid.combat.enemies.scan import list_enemies
from super_metroid.combat.metal_pirates import play_metal_pirates_clean_room
from super_metroid.ram import SuperMetroidState, read_wram_u16
from super_metroid.routes.controller_common import (
    beam_door_exit,
    check_alive_and_room,
    ensure_beam_ready,
    ensure_morph,
    fast_select_weapon,
    fly_gates,
    hold,
    hold_until,
    is_morph,
    moonwalk_steer,
    morph_pose_confirmed,
    place_power_bomb,
    read_room_tile_type,
    require_room,
    run_corridor_to_door,
    stand_fully,
    unmorph,
    wait_ordinary_room,
)
from super_metroid.routes.rooms.maridia.post_draygon import _glide
from super_metroid.routes.rooms.norfair.ridley_return import _morph_bomb_through
from super_metroid.routes.runtime import ControllerSession

ROOM_FAST_RIPPER = 0xB2DA
ROOM_FAST_PILLARS = 0xB3A5
ROOM_PILLAR_ROOM = 0xB457
ROOM_WORST_ROOM = 0xB4AD
ROOM_AMPHITHEATRE = 0xB4E5
ROOM_RED_KIHUNTER = 0xB585
ROOM_WASTELAND = 0xB5D5
ROOM_METAL_PIRATES = 0xB62B
ROOM_PLOWERHOUSE = 0xB482
ROOM_LN_FARMING = 0xB37A
ROOM_RIDLEY = 0xB32E

_ADDR_PLM_ID = 0x1C37
_ADDR_PLM_INSTR = 0x1D27
_PLM_GADORA_BODY = 0xDB48
_PLM_GADORA_EYE = 0xDB4C
# Gadora PLM 0xDB48 instruction pointers while eye is open & vulnerable (0xD985 kills on 1 Super!).
_GADORA_OPEN_INSTRS = (0xD985, 0xD98D, 0xD995)


def _plm_instr(env, plm_id: int) -> int | None:
    for i in range(40):
        if read_wram_u16(env, _ADDR_PLM_ID + 2 * i) == plm_id:
            return read_wram_u16(env, _ADDR_PLM_INSTR + 2 * i)
    return None


def play_fast_ripper_direct(session: ControllerSession) -> SuperMetroidState:
    """r258 (0xB2DA -> 0xB3A5): Screw Attack glide east, open gate r6..9 c52 (Wave or 1 Super), exit east."""
    label = "fast_ripper_direct"
    require_room(session, ROOM_FAST_RIPPER, label)
    ensure_beam_ready(session, label=label)
    env = session.env
    _glide(session, 792, 114, lambda s: s.samus_x >= 776, label=f"{label}_glide", hop=9, timeout=780)
    for attempt, target_x in enumerate((820, 817, 823)):
        if read_room_tile_type(env, 7, 52) == 0:
            break
        for _ in range(55):
            st = session.state
            if st.vertical_direction == 0 and abs(st.samus_x - target_x) <= 2 and st.velocity_x == 0:
                break
            hold(session, 1, *moonwalk_steer(st, target_x, tol=2, dash=False), reason=f"{label}_gpos")
        if attempt == 0:
            for f in range(28):
                if read_room_tile_type(env, 7, 52) == 0:
                    break
                hold(session, 1, "UP", *(("X",) if f % 5 == 1 else ()), reason=f"{label}_gwave")
        if read_room_tile_type(env, 7, 52) != 0:
            if session.state.super_missiles < 1:
                raise RuntimeError(f"{label}: gate c52 closed and S=0")
            fast_select_weapon(session, 2, label=f"{label}_sel_s")
            s0 = session.state.super_missiles
            hold(session, 1, "UP", reason=f"{label}_gaim")
            for _ in range(12):
                if session.state.super_missiles < s0:
                    break
                hold(session, 1, "UP", "X", reason=f"{label}_gsuper")
            fast_select_weapon(session, 0, label=f"{label}_beam")
            for _ in range(60):
                if read_room_tile_type(env, 7, 52) == 0:
                    break
                hold(session, 1, reason=f"{label}_gwait")
    if read_room_tile_type(env, 7, 52) != 0:
        raise RuntimeError(f"{label}: gate c52 still closed at ({session.state.samus_x},{session.state.samus_y})")
    return beam_door_exit(
        session, ROOM_FAST_PILLARS, "RIGHT", label=label,
        shoot_y=(96, 152), allowed_rooms=(ROOM_FAST_RIPPER, ROOM_FAST_PILLARS),
    )


def play_fast_pillars_direct(session: ControllerSession) -> SuperMetroidState:
    """r259 (0xB3A5 -> 0xB457): flat bottom hallway sprint east."""
    return run_corridor_to_door(
        session, ROOM_FAST_PILLARS, ROOM_PILLAR_ROOM, "RIGHT",
        label="fast_pillars_direct", door_x=232, shoot_range=180, timeout=220,
    )


def play_prkd_fast_pillars_setup(session: ControllerSession) -> SuperMetroidState:
    """Drop through the Power Bomb shaft (fast arm-pump + standing quicksand sink), then short-charge into Pillar Room."""
    from super_metroid.routes.skills.race import RolloutSession
    from super_metroid.routes.skills.shinespark import short_charge_plan

    label = "prkd_fast_pillars_setup"
    require_room(session, ROOM_FAST_PILLARS, label)
    ensure_beam_ready(session, label=label)
    env = session.env

    def _prep_and_sink(sess: ControllerSession, dash_x: int, fuse_x: int, y_cut: int, unm_after: int) -> bool:
        for f in range(90):
            st = check_alive_and_room(sess, (ROOM_FAST_PILLARS,), label=label)
            if is_morph(st.pose) and st.selected_item == 3 and 118 <= st.samus_x <= 125:
                break
            btns = ["RIGHT"]
            if not is_morph(st.pose):
                if st.samus_x < dash_x:
                    btns.append("B")
                    if f == 0 or (f % 2 == 1 and st.vertical_direction == 0):
                        btns.append("L")
                elif f % 2 == 0 and st.samus_x >= min(68, dash_x + 12):
                    btns.append("DOWN")
            if st.selected_item != 3 and f % 2 == 1:
                btns.append("SELECT")
            hold(sess, 1, *btns, reason=f"{label}_prep")
        if is_morph(sess.state.pose) and sess.state.selected_item == 3:
            hold(sess, 1, "X", reason=f"{label}_pb")
            hold(sess, 1, "Y", reason=f"{label}_beam")
        else:
            place_power_bomb(sess, label=label)
        for f in range(360):
            st = check_alive_and_room(sess, (ROOM_FAST_PILLARS,), label=label)
            y = st.samus_y
            if y >= 648 and st.vertical_direction == 0 and not is_morph(st.pose):
                return True
            if y >= y_cut:
                hold(sess, 1, "LEFT", "B", *(("UP",) if is_morph(st.pose) else ()), reason=f"{label}_fall_unm")
                continue
            if fuse_x and f < 62 and y < 414:
                target_x = fuse_x
            else:
                target_x = 122 if y < 414 else (120 if y < 488 else 135)
            keys: list[str] = []
            if st.samus_x < target_x - 2:
                keys.append("RIGHT")
            elif st.samus_x > target_x + 2:
                keys.append("LEFT")
            if unm_after > 0 and f >= unm_after and is_morph(st.pose):
                keys.append("UP")
            hold(sess, 1, *keys, reason=f"{label}_sink")
        return False

    snap_s = env.em.get_state()
    e_s, pb_s = session.state.health, session.state.power_bombs
    best_plan, best_skey = (68, 0, 575, 0), (-1, -1, -99999)
    try:
        for dash_x, fuse_x in ((68, 0), (68, 96), (68, 146), (52, 0), (36, 0), (0, 0)):
            for y_cut, unm_after in ((545, 76), (545, 80), (575, 76), (575, 80), (575, 0)):
                env.em.set_state(snap_s)
                p = RolloutSession(env)
                if _prep_and_sink(p, dash_x, fuse_x, y_cut, unm_after):
                    # Note: pb_s is pre-PB count, so spending 1 and collecting 2 Viola drops -> pb_s + 1.
                    skey = (int(p.state.health >= e_s), int(p.state.power_bombs >= pb_s + 1), -p.frame)
                    if skey > best_skey:
                        best_skey, best_plan = skey, (dash_x, fuse_x, y_cut, unm_after)
            if best_skey[0] == 1 and best_skey[1] == 1:
                break
    finally:
        env.em.set_state(snap_s)
    if not _prep_and_sink(session, *best_plan):
        raise TimeoutError(f"{label}: did not reach the bottom corridor")
    if is_morph(session.state.pose):
        unmorph(session)
    ensure_beam_ready(session, label=label)
    if session.state.health >= 95 and (session.state.equipped_items & 0x2000):
        snap, best, best_key = env.em.get_state(), None, (-1, -999999)
        e_bot = session.state.health
        try:
            for run_l in (0, 6, 12, 18, 26, 34):
                for bk in (0, 2, 4, 5, 8, 12):
                    for turn_f in (1, 2, 4):
                        for plant_f in (0, 2, 4, 6):
                            env.em.set_state(snap)
                            p = RolloutSession(env)
                            if run_l:
                                hold(p, run_l, "LEFT", "B", reason="rl")
                            if bk:
                                hold(p, bk, reason="bk")
                            hold(p, turn_f, "RIGHT", reason="tr")
                            if plant_f:
                                hold(p, plant_f, reason="pl")
                            charged = False
                            for idx, names in enumerate(short_charge_plan(stutter=True, direction="RIGHT")):
                                hold(p, 1, *names, *(("X",) if idx in (14, 48) else ()), reason="sc")
                                if p.state.room_id != ROOM_FAST_PILLARS or p.state.door_transition:
                                    break
                                if p.state.speed_boosting:
                                    hold(p, 1, "DOWN", reason="st")
                                    if p.state.shinesparking:
                                        charged = True
                                    break
                            if not charged:
                                continue
                            hold(p, 1, "RIGHT", "X", reason="ox")
                            for _ in range(42):
                                hold(p, 1, "RIGHT", "B", reason="in")
                                if p.state.room_id == ROOM_PILLAR_ROOM or p.state.door_transition:
                                    key = (int(p.state.health >= e_bot), -p.frame)
                                    if key > best_key:
                                        best_key, best = key, (run_l, bk, turn_f, plant_f)
                                    break
                        if best is not None and best_key[0] == 1 and -best_key[1] <= 135:
                            break
                    if best is not None and best_key[0] == 1 and -best_key[1] <= 135:
                        break
                if best is not None and best_key[0] == 1 and -best_key[1] <= 135:
                    break
        finally:
            env.em.set_state(snap)
        if best is not None:
            run_l, bk, turn_f, plant_f = best
            if run_l:
                hold(session, run_l, "LEFT", "B", reason=f"{label}_rl")
            if bk:
                hold(session, bk, reason=f"{label}_bk")
            hold(session, turn_f, "RIGHT", reason=f"{label}_tr")
            if plant_f:
                hold(session, plant_f, reason=f"{label}_pl")
            for idx, names in enumerate(short_charge_plan(stutter=True, direction="RIGHT")):
                hold(session, 1, *names, *(("X",) if idx in (14, 48) else ()), reason=f"{label}_sc")
                if session.state.speed_boosting:
                    break
            hold(session, 1, "DOWN", reason=f"{label}_store_spark")
            hold(session, 1, "RIGHT", "X", reason=f"{label}_open_door")
            for _ in range(55):
                if session.state.room_id == ROOM_PILLAR_ROOM or session.state.door_transition:
                    break
                hold(session, 1, "RIGHT", "B", reason=f"{label}_enter_pillars")
            return wait_ordinary_room(session, ROOM_PILLAR_ROOM, settle_frames=320, label=label)
    return beam_door_exit(
        session, ROOM_PILLAR_ROOM, "RIGHT", label=label,
        shoot_y=(600, 668), keep_y=651, allowed_rooms=(ROOM_FAST_PILLARS, ROOM_PILLAR_ROOM),
    )


def play_pillar_room_direct(session: ControllerSession) -> SuperMetroidState:
    """r260 (0xB457 -> 0xB4AD): Screw Attack Space Jump east at y~102 smashing bomb/screw pillars above r9 bases."""
    label = "pillar_room_direct"
    require_room(session, ROOM_PILLAR_ROOM, label)
    ensure_beam_ready(session, label=label)
    _glide(
        session,
        target_x=976,
        cruise_y=102,
        done=lambda s: s.samus_x >= 952 or s.room_id == ROOM_WORST_ROOM or s.door_transition != 0,
        label=f"{label}_glide",
        hop=9,
        timeout=880,
    )
    return beam_door_exit(
        session, ROOM_WORST_ROOM, "RIGHT", label=label,
        shoot_y=(96, 154), keep_y=128, allowed_rooms=(ROOM_PILLAR_ROOM, ROOM_WORST_ROOM),
    )


def play_worst_room_direct(session: ControllerSession) -> SuperMetroidState:
    """r261 (0xB4AD -> 0xB4E5): Screw Attack Space Jump climb up Worst Room to r22..25 c14 east door."""
    label = "worst_room_direct"
    require_room(session, ROOM_WORST_ROOM, label)
    ensure_beam_ready(session, label=label)
    fly_gates(
        session,
        [
            (64, 1340),
            (128, 1180),
            (128, 960),
            (176, 840),
            (108, 690),
            (72, 580),
            (136, 480),
            (108, 384),
            (192, 384),
        ],
        label=f"{label}_climb",
        fall_speed=1,
        cut_vy=1,
        x_tol=16,
        timeout=950,
        allowed_rooms=(ROOM_WORST_ROOM,),
    )
    return beam_door_exit(
        session, ROOM_AMPHITHEATRE, "RIGHT", label=label,
        shoot_y=(352, 412), keep_y=388, allowed_rooms=(ROOM_WORST_ROOM, ROOM_AMPHITHEATRE),
    )


def play_amphitheatre_direct(session: ControllerSession) -> SuperMetroidState:
    """r262 (0xB4E5 -> 0xB585): drop under hanging wall r22..45, Screw Attack Space Jump up c31..33 chimney to east door."""
    label = "amphitheatre_direct"
    require_room(session, ROOM_AMPHITHEATRE, label)
    ensure_beam_ready(session, label=label)
    for _ in range(220):
        st = check_alive_and_room(session, (ROOM_AMPHITHEATRE,), label=label)
        if st.samus_y >= 735:
            break
        gx = 112 if st.samus_y < 520 else 200
        hold(session, 1, *moonwalk_steer(st, gx, tol=10, dash=True), reason=f"{label}_drop")
    fly_gates(
        session,
        [(516, 720), (516, 124), (960, 124)],
        label=f"{label}_climb",
        fall_speed=2,
        x_tol=12,
        timeout=700,
        allowed_rooms=(ROOM_AMPHITHEATRE,),
    )
    return beam_door_exit(
        session, ROOM_RED_KIHUNTER, "RIGHT", label=label,
        shoot_y=(96, 154), keep_y=128, allowed_rooms=(ROOM_AMPHITHEATRE, ROOM_RED_KIHUNTER),
    )


def play_red_kihunter_direct(session: ControllerSession) -> SuperMetroidState:
    """r263-265 collapsed (0xB585 -> 0xB5D5): skip Fireflea roundtrip, descend shaft, bomb r71..72, 1 PB yellow floor hatch."""
    label = "red_kihunter_direct"
    require_room(session, ROOM_RED_KIHUNTER, label)
    if session.state.power_bombs < 1:
        raise RuntimeError(f"{label}: need PB>=1 for yellow floor hatch r77 c38")
    ensure_beam_ready(session, label=label)
    env = session.env
    if read_room_tile_type(env, 10, 9) != 0 and read_room_tile_type(env, 10, 6) != 0:
        for f in range(95):
            st = session.state
            if st.samus_y >= 175:
                break
            if read_room_tile_type(env, 10, 6) == 0:
                hold(session, 1, *moonwalk_steer(st, 104, tol=3, dash=True), reason=f"{label}_drop_c6")
            elif st.samus_x < 94:
                hold(session, 1, "RIGHT", "B", "L", *(("X",) if f % 4 == 0 else ()), reason=f"{label}_top_run")
            elif st.vertical_direction == 0:
                hold(session, 1, *moonwalk_steer(st, 104, tol=3, dash=False), "L", *(("X",) if f % 4 == 0 else ()), reason=f"{label}_top_c6")
            else:
                hold(session, 1, "DOWN", *(("X",) if f % 4 == 0 else ()), reason=f"{label}_top_d")

    last_y, stall = -1, 0
    for f in range(980):
        st = check_alive_and_room(session, (ROOM_RED_KIHUNTER,), label=label)
        y = st.samus_y
        if y >= 1125 and st.samus_x <= 132 and st.vertical_direction == 0:
            break
        if 220 <= y <= 265 and read_room_tile_type(env, 16, 7) != 0:
            if abs(st.samus_x - 124) > 10:
                hold(session, 1, *moonwalk_steer(st, 124, tol=8, dash=False), reason=f"{label}_r16_pos")
            elif st.vertical_direction == 0 and f % 14 == 0:
                hold(session, 1, "A", reason=f"{label}_r16_j")
            else:
                hold(session, 1, "DOWN", *(("X",) if f % 4 == 0 else ()), reason=f"{label}_r16_s")
            continue
        if 955 <= y <= 1035 and st.samus_x < 104 and st.vertical_direction == 0:
            hold(session, 16, "RIGHT", "B", "A", reason=f"{label}_spire_hop")
            stall = 0
            continue
        stall = stall + 1 if (st.vertical_direction == 0 and y == last_y) else 0
        last_y = y
        if y < 345:
            gx = 192
        elif y < 435:
            gx = 56
        elif y < 520:
            gx = 192
        elif y < 618:
            gx = 122
        elif y < 720:
            gx = 42
        elif y < 825:
            gx = 188
        elif y < 932:
            gx = 40
        elif y < 1055:
            gx = 152
        else:
            gx = 112
        keys = moonwalk_steer(st, gx, tol=5, dash=True)
        if stall >= 8:
            hold(session, 6, *(keys or ("LEFT",)), "A", reason=f"{label}_dhop")
            stall = 0
            continue
        hold(session, 1, *keys, reason=f"{label}_drop")
    if session.state.samus_y < 1120 or session.state.samus_x > 140:
        raise TimeoutError(f"{label}: descent did not reach r71 c6..7: ({session.state.samus_x},{session.state.samus_y})")

    morph_pose_confirmed(session, label=f"{label}_bm")
    if session.state.power_bombs >= 3 and read_room_tile_type(env, 71, 9) != 0:
        for _ in range(40):
            if session.state.samus_y >= 1136 and abs(session.state.samus_x - 134) <= 6:
                break
            hold(session, 1, "RIGHT" if session.state.samus_x < 134 else "LEFT", reason=f"{label}_pb71_pos")
        place_power_bomb(session, label=f"{label}_pb71")
        for _ in range(140):
            if read_room_tile_type(env, 72, 12) == 0 and session.state.samus_y >= 1156:
                break
            hold(session, 1, "RIGHT" if session.state.samus_x < 190 else (), reason=f"{label}_pb71_wait")
    if session.state.selected_item != 0:
        fast_select_weapon(session, 0, label=f"{label}_bbeam")
    if read_room_tile_type(env, 71, 9) != 0 or session.state.samus_y < 1156:
        for _ in range(260):
            st = session.state
            if read_room_tile_type(env, 71, 9) == 0 and st.samus_x >= 164 and st.samus_y >= 1138:
                break
            if st.samus_y < 1136:
                hold(session, 1, "LEFT" if st.samus_x > 114 else "RIGHT", reason=f"{label}_b71_drop")
                continue
            if read_room_tile_type(env, 71, 9) == 0:
                hold(session, 1, "RIGHT", reason=f"{label}_b71_roll")
                continue
            if abs(st.samus_x - 134) > 5:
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
                continue
            if abs(st.samus_x - 168) > 5:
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
    _morph_bomb_through(session, tile_row=71, tile_col=35, approach_x=548, direction="RIGHT", pass_x=586, label=f"{label}_b35", timeout=220)

    for _ in range(90):
        st = session.state
        if st.samus_y >= 1210 and 608 <= st.samus_x <= 665:
            break
        hold(session, 1, "RIGHT" if st.samus_x < 632 else "LEFT", reason=f"{label}_to_hatch")
    if read_room_tile_type(env, 77, 38) != 0:
        place_power_bomb(session, label=f"{label}_pb")
    for _ in range(220):
        st = check_alive_and_room(session, (ROOM_RED_KIHUNTER, ROOM_WASTELAND), label=label)
        if st.room_id == ROOM_WASTELAND or st.game_state != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_WASTELAND, settle_frames=320, label=label)
        keys = ("LEFT",) if st.samus_x > 644 else ("RIGHT",) if st.samus_x < 628 else ()
        hold(session, 1, *keys, reason=f"{label}_fall_hatch")
    raise TimeoutError(f"{label}: missed bottom hatch at ({session.state.samus_x},{session.state.samus_y})")


def play_wasteland_direct(session: ControllerSession) -> SuperMetroidState:
    """r266 (0xB5D5 -> 0xB62B): morph tunnel r9 c80..61, glide west, 1 PB floor, spike shaft + s11 alcove, 1 Super green door."""
    label = "wasteland_direct"
    require_room(session, ROOM_WASTELAND, label)
    if session.state.power_bombs < 1:
        raise RuntimeError(f"{label}: need PB>=1 for r9..11 c22..25")
    if session.state.super_missiles < 1:
        raise RuntimeError(f"{label}: need S>=1 for green door r38 c17")
    env = session.env
    for _ in range(50):
        if session.state.samus_y >= 120:
            break
        hold(session, 1, reason=f"{label}_enter")
    stand_fully(session, label=f"{label}_stand")
    ensure_beam_ready(session, label=label)
    for _ in range(90):
        st = session.state
        if st.samus_y >= 135 and st.vertical_direction == 0:
            break
        hold(session, 1, *moonwalk_steer(st, 1344, tol=10, dash=True), reason=f"{label}_to_t")
    _morph_bomb_through(session, tile_row=9, tile_col=80, approach_x=1304, direction="LEFT", pass_x=1020, label=f"{label}_t80", timeout=520)
    _morph_bomb_through(session, tile_row=9, tile_col=61, approach_x=1008, direction="LEFT", pass_x=940, label=f"{label}_t61", timeout=260)
    stand_fully(session, label=f"{label}_tstand")
    ensure_beam_ready(session, label=label)
    for _ in range(90):
        st = session.state
        if st.samus_x <= 860 or st.samus_y > 165:
            break
        hold(session, 1, *moonwalk_steer(st, 384, tol=4, dash=True), reason=f"{label}_west_runup")
    _glide(session, 384, 118, lambda s: s.samus_x <= 400, label=f"{label}_west", hop=10, timeout=680)
    for _ in range(60):
        st = session.state
        if 360 <= st.samus_x <= 408 and st.vertical_direction == 0:
            break
        hold(session, 1, *moonwalk_steer(st, 384, tol=8, dash=False), reason=f"{label}_pb_pos")
    if read_room_tile_type(env, 9, 22) != 0:
        place_power_bomb(session, label=f"{label}_pb")
    for _ in range(180):
        if read_room_tile_type(env, 9, 22) == 0:
            break
        hold(session, 1, reason=f"{label}_pb_wait")

    ducked_s11 = False
    for f in range(720):
        st = check_alive_and_room(session, (ROOM_WASTELAND,), label=label)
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
        session, ROOM_METAL_PIRATES, "LEFT", label=label,
        shoot_y=(608, 668), allowed_rooms=(ROOM_WASTELAND, ROOM_METAL_PIRATES),
    )


def play_metal_pirates_from_door(session: ControllerSession) -> SuperMetroidState:
    """r267+268 collapsed (0xB62B -> 0xB482): step off entry ledge onto arena floor, then run metal_pirates_clean."""
    label = "metal_pirates_from_door"
    require_room(session, ROOM_METAL_PIRATES, label)
    if session.state.samus_y < 168:
        for _ in range(90):
            st = session.state
            if st.samus_y >= 171 and st.vertical_direction == 0:
                break
            hold(session, 1, "LEFT", "B", reason=f"{label}_drop")
    return play_metal_pirates_clean_room(session)


def play_plowerhouse_west(session: ControllerSession) -> SuperMetroidState:
    """r269 (0xB482 -> 0xB37A): dash-sprint and spin-hop west across platforms above lava to LN Farming Room."""
    label = "plowerhouse_west"
    require_room(session, ROOM_PLOWERHOUSE, label)
    ensure_beam_ready(session, label=label)
    hop_gaps = ((630, 696), (438, 524), (246, 332), (66, 144))
    jump_held = False
    shot_door = False
    for f in range(420):
        st = check_alive_and_room(session, (ROOM_PLOWERHOUSE, ROOM_LN_FARMING), label=label)
        if st.room_id == ROOM_LN_FARMING or st.game_state != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_LN_FARMING, settle_frames=320, label=label)
        if st.vertical_direction == 0 and not st.facing_left:
            hold(session, 1, "LEFT", reason=f"{label}_turn")
            jump_held = False
            continue
        if st.samus_y > 165:
            fly_gates(session, [(max(48, st.samus_x - 32), 124)], label=f"{label}_rec", fall_speed=2, x_tol=12, timeout=160, allowed_rooms=(ROOM_PLOWERHOUSE,))
            jump_held = False
            continue
        if st.samus_x <= 120 and 96 <= st.samus_y <= 156 and (
            (not shot_door and (st.vertical_direction == 0 or st.samus_x <= 72))
            or (st.vertical_direction == 0 and st.samus_x <= 86 and f % 8 == 0)
        ):
            hold(session, 1, "LEFT", "B", "X", reason=f"{label}_cap")
            shot_door = True
            jump_held = False
            continue
        in_gap = any(lo <= st.samus_x <= hi for lo, hi in hop_gaps)
        need_up = st.samus_y > 152 or (st.samus_x <= 145 and st.samus_y > 136)
        if st.vertical_direction == 0:
            if st.movement_type != 1:
                hold(session, 1, "LEFT", "B", reason=f"{label}_run")
                jump_held = False
                continue
            jump = (not jump_held) and (in_gap or need_up)
        elif st.movement_type == 3:
            jump = (st.vertical_direction == 1 and st.samus_y > 106) or (
                need_up and st.vertical_direction == 2 and st.velocity_y >= 1 and not jump_held
            )
        else:
            jump = False
        hold(session, 1, "LEFT", "B", *(("A",) if jump else ()), reason=label)
        jump_held = jump
    return beam_door_exit(
        session, ROOM_LN_FARMING, "LEFT", label=label,
        shoot_y=(96, 154), keep_y=128, allowed_rooms=(ROOM_PLOWERHOUSE, ROOM_LN_FARMING),
    )


def play_ln_farming_to_ridley(session: ControllerSession) -> SuperMetroidState:
    """r270 (0xB37A -> 0xB32E): Screw Attack glide west, 1-Super green eye door kill when open, settle in 0xB32E."""
    label = "ln_farming_to_ridley"
    require_room(session, ROOM_LN_FARMING, label)
    if session.state.super_missiles < 1:
        raise RuntimeError(f"{label}: need S>=1 for Ridley green eye door")
    ensure_beam_ready(session, label=label)
    env = session.env
    _glide(session, 44, 118, lambda s: s.samus_x <= 56, label=f"{label}_glide", hop=9, timeout=540)
    if session.state.samus_y > 156 or session.state.samus_x > 54:
        fly_gates(session, [(44, 134)], label=f"{label}_ledge", fall_speed=1, x_tol=8, timeout=140, allowed_rooms=(ROOM_LN_FARMING,))
    for _ in range(50):
        st = session.state
        if 36 <= st.samus_x <= 50 and st.vertical_direction == 0 and st.samus_y <= 156:
            break
        hold(session, 1, *moonwalk_steer(st, 42, tol=5, dash=False), reason=f"{label}_epos")
    if not session.state.facing_left:
        hold(session, 1, "LEFT", reason=f"{label}_eface")

    if _plm_instr(env, _PLM_GADORA_EYE) is not None:
        fast_select_weapon(session, 2, label=f"{label}_sel_s")
        shot_cd = 0
        for _ in range(420):
            if _plm_instr(env, _PLM_GADORA_EYE) is None:
                break
            st = check_alive_and_room(session, (ROOM_LN_FARMING, ROOM_RIDLEY), label=label)
            if st.super_missiles < 1:
                raise RuntimeError(f"{label}: ran out of Supers before green eye died")
            if shot_cd > 0:
                shot_cd -= 1
                hold(session, 1, reason=f"{label}_ecd")
                continue
            body_ip = _plm_instr(env, _PLM_GADORA_BODY)
            if body_ip in _GADORA_OPEN_INSTRS and read_room_tile_type(env, 7, 1) == 0xC:
                s0 = st.super_missiles
                for k in range(14):
                    if session.state.super_missiles < s0 or _plm_instr(env, _PLM_GADORA_EYE) is None:
                        break
                    hold(session, 1, *(("A",) if k < 5 else ()), *(("X",) if k >= 4 else ()), reason=f"{label}_eye")
                shot_cd = 65
            else:
                hold(session, 1, reason=f"{label}_ewait")
        fast_select_weapon(session, 0, label=f"{label}_beam")

    for _ in range(160):
        if _plm_instr(env, _PLM_GADORA_BODY) is None:
            break
        hold(session, 1, reason=f"{label}_eye_die")

    for f in range(220):
        st = check_alive_and_room(session, (ROOM_LN_FARMING, ROOM_RIDLEY), label=label)
        if st.room_id == ROOM_RIDLEY or st.game_state != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_RIDLEY, settle_frames=340, label=label)
        if read_room_tile_type(env, 7, 1) == 0:
            jump = st.samus_y > 134 and (st.vertical_direction == 0 or st.vertical_direction == 1)
            hold(session, 1, "LEFT", "B", *(("A",) if jump else ()), reason=f"{label}_enter")
            continue
        if st.samus_y > 158:
            fly_gates(session, [(50, 132)], label=f"{label}_reledge", fall_speed=2, x_tol=6, timeout=100, allowed_rooms=(ROOM_LN_FARMING,))
            continue
        if st.samus_x < 46 and st.vertical_direction == 0:
            hold(session, 1, *moonwalk_steer(st, 52, tol=3, dash=False), reason=f"{label}_back")
            continue
        if st.vertical_direction == 0 and not st.facing_left:
            hold(session, 1, "LEFT", reason=f"{label}_facel")
            continue
        want_a = (f % 24 < 8) and (st.vertical_direction == 0 or st.vertical_direction == 1)
        want_x = (96 <= st.samus_y <= 146) and (f % 4 == 2)
        hold(session, 1, *(("A",) if want_a else ()), *(("X",) if want_x else ()), reason=f"{label}_bopen")
    raise TimeoutError(
        f"{label}: missed door to 0xB32E at ({session.state.samus_x},{session.state.samus_y}) t7={read_room_tile_type(env,7,1):X}"
    )


def _ridley_sj_step(ram: object, direction: str, hold_x: bool, fall_count: int) -> tuple[tuple[str, ...], int]:
    vd = int(ram[0x0B36])
    fall_count = fall_count + 1 if vd == 2 else 0
    btns = [direction]
    if vd != 2 or 4 <= fall_count <= 16:
        btns.append("A")
    if hold_x:
        btns.append("X")
    return tuple(btns), fall_count


def _ridley_rollout(
    env: object, kind: str, face: str, horizon: int, *, super_floor: int = 0,
) -> tuple[list[tuple[str, ...]], int, int, int]:
    r0 = env.get_ram()
    e0 = int(r0[0x09C2]) | (int(r0[0x09C3]) << 8)
    hp0 = int(r0[0x0F8C]) | (int(r0[0x0F8D]) << 8)
    min_e, max_dmg, last_dmg_i, seq, fall_count = e0, 0, 0, [], 0
    from retro_harness.actions import snes_action
    sel_released = True
    for i in range(horizon):
        r = env.get_ram()
        selected = int(r[0x09D2])
        if kind.startswith("super_"):
            aim = {"super_h": (face,), "super_up": ("UP",), "super_diag_up": (face, "R")}[kind]
            if (int(r[0x09CA]) | (int(r[0x09CB]) << 8)) <= super_floor:
                btns: tuple[str, ...] = ("Y",) if (selected != 0 and i % 2 == 0) else ((face, "X") if selected == 0 else ())
            elif selected != 2:  # Select cycles beam -> Missiles -> Supers; each press needs a release
                btns = ("SELECT",) if sel_released else ()
                sel_released = not sel_released
            elif i % 2 == 0:
                btns = (*aim, "X")
            else:
                btns = aim
        elif selected != 0:  # back to the beam before a held X fires a Super
            btns = ("Y",) if i % 2 == 0 else ()
        elif kind.startswith("tap_"):
            aim = {"tap_h": (face,), "tap_up": ("UP",), "tap_diag_up": (face, "R")}[kind]
            btns = (*aim, "X") if (i % 8 < 2) else aim
        elif kind == "fire_h": btns = (face,) if i < 2 else (face, "X")
        elif kind == "fire_up": btns = ("UP",) if i < 2 else ("UP", "X")
        elif kind == "fire_diag_up": btns = (face, "R") if i < 2 else (face, "R", "X")
        elif kind == "fire_diag_down": btns = (face, "L") if i < 2 else (face, "L", "X")
        elif kind == "jump_fire_up": btns = ("UP", "A") if i < 2 else ("UP", "X")
        elif kind == "sj_left": btns, fall_count = _ridley_sj_step(r, "LEFT", True, fall_count)
        elif kind == "sj_right": btns, fall_count = _ridley_sj_step(r, "RIGHT", True, fall_count)
        elif kind == "jump_left": btns = ("LEFT", "A", "X") if i < 14 else ("LEFT", "X")
        elif kind == "jump_right": btns = ("RIGHT", "A", "X") if i < 14 else ("RIGHT", "X")
        elif kind == "run_left": btns = ("LEFT", "B", "X")
        elif kind == "run_right": btns = ("RIGHT", "B", "X")
        elif kind == "aim_up_hold": btns = ("UP", "X")
        else: btns = (face, "X")
        env.step(snes_action(*btns))
        seq.append(btns)
        r = env.get_ram()
        ei = int(r[0x09C2]) | (int(r[0x09C3]) << 8)
        if ei < min_e: min_e = ei
        dmg = hp0 - (int(r[0x0F8C]) | (int(r[0x0F8D]) << 8))
        if dmg > max_dmg:
            max_dmg, last_dmg_i = dmg, i + 1
    return seq, min_e, max_dmg, last_dmg_i


def play_ridley_lookahead_supers(session: ControllerSession) -> SuperMetroidState:
    """Ridley with Supers + Plasma lookahead (spends Supers down to 5; drops + Gunship refill)."""
    return play_ridley_lookahead(session, super_floor=5)


def play_ridley_lookahead(session: ControllerSession, *, super_floor: int | None = None) -> SuperMetroidState:
    """Defeat Ridley (0xB32E -> 0xB698) via 36f lookahead Supers/Plasma + drop sweep + exit (r271)."""
    from super_metroid.combat.ridley import PLANS, ResourceTargets, RidleyAutopilot
    label, env = "ridley_lookahead", session.env
    require_room(session, ROOM_RIDLEY, label)
    if int(session.state.selected_item) != 0:
        hold(session, 1, "Y", reason=f"{label}_beam")
    for _ in range(220):
        sx = int(session.state.samus_x)
        if sx < 165: hold(session, 1, "RIGHT", "B", "X", reason=f"{label}_intro")
        elif sx > 180: hold(session, 1, "LEFT", "B", "X", reason=f"{label}_intro")
        else: hold(session, 1, "LEFT", "X", reason=f"{label}_intro")
    _u16 = lambda r, a: int(r[a]) | (int(r[a + 1]) << 8)
    horizon, sf_roll = 36, (super_floor if super_floor is not None else 99)
    start_f = session.frame
    while session.frame - start_f < 11000:
        r = env.get_ram()
        e0, hp0, sx0, rx0, chg = _u16(r, 0x09C2), _u16(r, 0x0F8C), _u16(r, 0x0AF6), _u16(r, 0x0F7A), _u16(r, 0x0CD0)
        if hp0 == 0:
            break
        if e0 == 0:
            raise RuntimeError(f"{label}: Samus died (Ridley HP={hp0})")
        face = "RIGHT" if rx0 >= sx0 else "LEFT"
        cands = ["sj_left", "sj_right", "jump_left", "jump_right", "run_left", "run_right", "fall_face", "aim_up_hold"]
        if chg >= 60:
            cands = ["fire_h", "fire_up", "fire_diag_up", "fire_diag_down", "jump_fire_up"] + cands
        else:
            cands = ["tap_h", "tap_up", "tap_diag_up"] + cands
        if super_floor is not None and _u16(r, 0x09CA) > super_floor:
            cands = ["super_h", "super_up", "super_diag_up"] + cands
        ew = 1000.0
        saved = env.em.get_state()
        best_score, best_seq, best_commit = -1e18, [], 12
        for kind in cands:
            env.em.set_state(saved)
            seq, min_e, max_dmg, last_dmg_i = _ridley_rollout(env, kind, face, horizon, super_floor=sf_roll)
            r1 = env.get_ram()
            sx1, sy1, rx1, ry1, chg1, pose1 = _u16(r1, 0x0AF6), _u16(r1, 0x0AFA), _u16(r1, 0x0F7A), _u16(r1, 0x0F7E), _u16(r1, 0x0CD0), _u16(r1, 0x0A1C)
            e_loss = e0 - min_e
            score = (-1_000_000.0 if min_e < 60 else 0.0) - e_loss * ew + max_dmg * 18.0
            if pose1 == 0xA4: score -= 25_000.0
            if sy1 > 412: score -= (sy1 - 412) * 35.0
            if sx1 < 74 or sx1 > 190: score -= 70.0
            dist = abs(rx1 - sx1) + abs(ry1 - sy1)
            score += -(90 - dist) * 5.0 if dist < 90 else (40.0 if dist <= 240 else 0.0)
            if max_dmg == 0: score += min(chg1, 60) * 1.5
            if score > best_score:
                commit = max(12, min(horizon, last_dmg_i + 4)) if max_dmg and not e_loss else (max(12, min(24, last_dmg_i + 2)) if max_dmg else 12)
                best_score, best_seq, best_commit = score, seq, commit
        env.em.set_state(saved)
        for btns in best_seq[:best_commit]:
            hold(session, 1, *btns, reason=f"{label}_fight")
            if _u16(env.get_ram(), 0x0F8C) == 0:
                break
    if _u16(env.get_ram(), 0x0F8C) != 0:
        raise TimeoutError(f"{label}: Ridley HP still {_u16(env.get_ram(), 0x0F8C)}")
    from super_metroid.ram import parse_state as _ps
    kill_snap, best_d, fallback_d = env.em.get_state(), None, 0
    class _P:
        def __init__(self): self.env, self.frame, self.state = env, 0, _ps(env.get_ram())
        def step(self, act, r=""): env.step(act); self.frame += 1; self.state = _ps(env.get_ram()); return self.state
    try:
        for d in (0, 6, 12, 18, 24, 30, 40, 50, 65):
            env.em.set_state(kill_snap); p = _P()
            try:
                for _ in range(d):
                    hold(p, 1, "LEFT" if p.state.samus_x > 130 else "RIGHT", reason=f"{label}_kd")
                ap0 = RidleyAutopilot(p, allow_fast_path=False, targets=ResourceTargets(power_bombs=3, power_bombs_bonus=4, supers=0))
                ap0.set_plan(PLANS["safe"], "post_kill")
                ap0.death_and_drops()
                st_out = ap0.exit_left()
                if st_out.health > 0 and st_out.power_bombs >= 2:
                    if fallback_d == 0 and d > 0: fallback_d = d
                    if st_out.power_bombs >= 3:
                        best_d = d; break
            except (RuntimeError, TimeoutError): pass
    finally:
        env.em.set_state(kill_snap)
    for _ in range(best_d if best_d is not None else fallback_d):
        hold(session, 1, "LEFT" if session.state.samus_x > 130 else "RIGHT", reason=f"{label}_kd")
    ap = RidleyAutopilot(session, allow_fast_path=False, targets=ResourceTargets(power_bombs=3, power_bombs_bonus=4, supers=0))
    ap.set_plan(PLANS["safe"], "post_kill")
    ap.death_and_drops()
    return ap.exit_left()


__all__ = [
    "ROOM_AMPHITHEATRE",
    "ROOM_FAST_PILLARS",
    "ROOM_FAST_RIPPER",
    "ROOM_LN_FARMING",
    "ROOM_METAL_PIRATES",
    "ROOM_PILLAR_ROOM",
    "ROOM_PLOWERHOUSE",
    "ROOM_RED_KIHUNTER",
    "ROOM_RIDLEY",
    "ROOM_WASTELAND",
    "ROOM_WORST_ROOM",
    "play_amphitheatre_direct",
    "play_fast_pillars_direct",
    "play_fast_ripper_direct",
    "play_ln_farming_to_ridley",
    "play_metal_pirates_from_door",
    "play_pillar_room_direct",
    "play_plowerhouse_west",
    "play_red_kihunter_direct",
    "play_ridley_lookahead",
    "play_ridley_lookahead_supers",
    "play_wasteland_direct",
    "play_worst_room_direct",
]
