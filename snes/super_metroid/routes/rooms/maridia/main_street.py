"""Main Street (row 200) as a searched climb: from the tube elevator floor to Mt. Everest.

Replaces the human tape slice. Gravity Suit and Hi-Jump are on, so the water
costs nothing; each leg is a beam climb between two seats
(:mod:`~super_metroid.routes.skills.beam`) with falls dropped and wasted jumps
charged. Only room geometry is fixed here. Nothing writes RAM.
"""

from __future__ import annotations

from super_metroid.ram import SuperMetroidState
from super_metroid.routes.controller_common import hold, require_room, wait_ordinary_room
from super_metroid.routes.runtime import ControllerSession
from super_metroid.routes.skills.beam import BeamSpec, play_climb

ROOM_MAIN_STREET = 0xCFC9
ROOM_EVEREST = 0xD0B9
_CHORDS = ("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B", "U+X", "U+A+X", "X")
_CLIMB = dict(
    room=ROOM_MAIN_STREET, chords=_CHORDS, goal_grounded=True, chunk=3, width=300, per_cell=40, tube=90.0,
    max_frames=900, extra_frames=15, smooth=True, max_drop=48, miss_cost=60.0, footing_quota=0.25,
    energy_weight=8.0,
)
# Seats (where each leg lands) come from the grounded frames of the human climb.
MAIN_STREET_CLIMB = (
    BeamSpec(
        guide=((395, 1979), (320, 1915), (230, 1890), (190, 1825), (185, 1735), (240, 1640), (270, 1560),
               (255, 1499)),
        goal_x=(140, 300), goal_y=(1480, 1560), **_CLIMB,
    ),
    BeamSpec(
        guide=((255, 1499), (200, 1440), (150, 1380), (105, 1295), (150, 1240), (200, 1190), (250, 1130),
               (254, 1115)),
        goal_x=(170, 300), goal_y=(1095, 1130), **_CLIMB,
    ),
    BeamSpec(
        guide=((254, 1115), (250, 1040), (215, 955), (140, 920), (80, 854), (130, 790), (195, 740),
               (210, 700), (219, 651)),
        goal_x=(160, 260), goal_y=(620, 665), **_CLIMB,
    ),
    BeamSpec(
        guide=((219, 651), (185, 580), (130, 560), (150, 480), (210, 430), (265, 427)),
        goal_x=(190, 310), goal_y=(400, 450), **_CLIMB,
    ),
    BeamSpec(
        guide=((265, 427), (245, 340), (240, 250), (260, 160), (330, 139), (420, 139), (495, 139)),
        goal="door", goal_x=(465, 520), goal_y=(90, 180),
        **{**_CLIMB, "goal_grounded": False, "chords": _CHORDS + ("R+X", "R+B+X")},
    ),
)


def play_main_street_searched(session: ControllerSession) -> SuperMetroidState:
    """Row 200: climb Main Street and leave by the top east hatch."""
    label = "main_street"
    require_room(session, ROOM_MAIN_STREET, label)
    state = session.state
    if state.game_state != 8 or state.door_transition:
        raise RuntimeError(f"{label}: entry must have settled: {state}")
    if state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_item_cancel")
    play_climb(session, MAIN_STREET_CLIMB, label=label)
    return wait_ordinary_room(session, ROOM_EVEREST, settle_frames=340, label=label)


ROOM_FISH_TANK = 0xD017


def play_prkd_main_street_to_fish_tank(session: ControllerSession) -> SuperMetroidState:
    """PRKD Row 152 (0xCFC9 -> 0xD017): fast climb + sc=4 Speed Booster spin-jump into Fish Tank."""
    from super_metroid.routes.controller_common import read_room_tile_type
    from super_metroid.routes.skills.beam import play_beam, play_door_leg, with_pumps
    from super_metroid.routes.skills.race import RolloutSession

    label = "prkd_main_street_to_fish_tank"
    require_room(session, ROOM_MAIN_STREET, label)
    state = session.state
    if state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_item_cancel")
    cap152 = 0x10002 + 2 * (102 * 48 + 46)
    ch152 = with_pumps(_CHORDS)
    # 1. Fast climb onto the lower-east corridor floor (x=340..415, y=1675).
    # When entering spinning (pose 25/26, vd=1) from R151, chunk=2 climbs directly past c23 in ~120f (vs 160f);
    # if chunk=2 misses on a shifted entry x, fall back to the wider chunk=3 climb before giving up sc=4!
    try:
        wide_climb = BeamSpec(
            room=ROOM_MAIN_STREET,
            guide=((state.samus_x, state.samus_y), (330, 1890), (285, 1790), (330, 1690), (430, 1671), (560, 1671)),
            chords=_CHORDS, goal="region", goal_x=(340, 415), goal_y=(1656, 1688), goal_grounded=True,
            chunk=3, width=260, per_cell=35, tube=130.0, speed_weight=6.0, max_frames=195,
            max_drop=64, miss_cost=25.0, footing_quota=0.25, energy_weight=8.0, smooth=True,
        )
        if state.pose in (25, 26) and state.vertical_direction == 1:
            # Unspin-land cleanly onto the lower slope (~22f vs 38f floating spin) before wall-kicking up c23.
            from super_metroid.routes.skills.race import RecordingRolloutSession, rollout_env

            fast_acts = None
            with rollout_env(session) as (te_f, snap_f):
                te_f.em.set_state(snap_f)
                te_f.data.update_ram()
                pf = RecordingRolloutSession(te_f)
                for k in range(42):
                    if pf.state.vertical_direction == 0 and pf.state.samus_y >= 1950:
                        break
                    hold(pf, 1, "LEFT", "B", *(("L",) if k == 0 else ()), reason="r152_land")
                st_l = pf.state
                if st_l.vertical_direction == 0 and st_l.samus_y >= 1950:
                    fast_climb = BeamSpec(
                        room=ROOM_MAIN_STREET,
                        guide=((st_l.samus_x, st_l.samus_y), (336, 1960), (355, 1875), (360, 1815), (334, 1722), (365, 1675)),
                        chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B", "R+B+l", "R+X"),
                        goal="region", goal_x=(340, 420), goal_y=(1656, 1688), goal_grounded=True,
                        chunk=2, width=280, per_cell=35, tube=140.0, speed_weight=10.0,
                        max_frames=120, extra_frames=0, no_damage=True, smooth=False,
                    )
                    try:
                        play_beam(pf, fast_climb, label=f"{label}_climb")
                        fast_acts = list(pf.actions)
                    except TimeoutError:
                        fast_acts = None
            if fast_acts is not None:
                for act in fast_acts:
                    session.step(act, reason=f"{label}_climb")
            else:
                play_beam(session, wide_climb, label=f"{label}_climb_w")
        else:
            play_beam(session, wide_climb, label=f"{label}_climb")
        # 2. Probe fastest arm-pumped sprint to east door on fastcore (racing grounded y=651 pink
        # exit vs sc=4 blue-speed spin exit; avoids 80s stable-retro loop!).
        from super_metroid.routes.skills.race import rollout_env as _rollout_env

        best_cor: tuple[int, int, int, int, bool] | None = None
        with _rollout_env(session) as (te_c, snap_cor):
            for pump in (True, False):
                for wf in range(0, 18):
                    for jx in (726, 730, 734, 738, 742, 746):
                        te_c.em.set_state(snap_cor)
                        te_c.data.update_ram()
                        p = RolloutSession(te_c)
                        hit_sc4 = False
                        for f in range(115):
                            st = p.state
                            if st.room_id == ROOM_FISH_TANK or st.door_transition:
                                break
                            if int(te_c.get_ram()[0x0B3F]) >= 4:
                                hit_sc4 = True
                            btns = ["RIGHT"]
                            if f >= wf:
                                btns.append("B")
                            sh = st.samus_x >= 470 and read_room_tile_type(te_c, 102, 46) == 0xC and f % 5 == 0
                            if sh:
                                btns.append("X")
                            elif pump and f >= wf and f % 2 == 0 and st.vertical_direction == 0:
                                btns.append("L")
                            if hit_sc4 and st.samus_x >= jx:
                                btns.append("A")
                            hold(p, 1, *btns, reason="p")
                        if p.state.door_transition and hit_sc4:
                            df = p.frame
                            wait_ordinary_room(p, ROOM_FISH_TANK, settle_frames=300, label="p")
                            st153 = p.state
                            if st153.pose == 25 and st153.velocity_y >= 6:
                                p2 = RolloutSession(te_c)
                                for _ in range(18):
                                    hold(p2, 1, "RIGHT", "B", "A", reason="t")
                                if p2.state.samus_y <= 545:
                                    cand = (p.frame, df, wf, jx, pump)
                                    if best_cor is None or cand < best_cor:
                                        best_cor = cand
                    if best_cor is not None and best_cor[1] <= 86:
                        break
                if best_cor is not None and best_cor[1] <= 86:
                    break
        if best_cor is not None:
            env = session.env
            _, _, wf_w, jx_w, pump_w = best_cor
            hit_sc4 = False
            for f in range(125):
                st = session.state
                if st.room_id == ROOM_FISH_TANK or st.door_transition:
                    return wait_ordinary_room(session, ROOM_FISH_TANK, settle_frames=300, label=label)
                if int(env.get_ram()[0x0B3F]) >= 4:
                    hit_sc4 = True
                btns = ["RIGHT"]
                if f >= wf_w:
                    btns.append("B")
                sh = st.samus_x >= 470 and read_room_tile_type(env, 102, 46) == 0xC and f % 5 == 0
                if sh:
                    btns.append("X")
                elif pump_w and f >= wf_w and f % 2 == 0 and st.vertical_direction == 0:
                    btns.append("L")
                if hit_sc4 and st.samus_x >= jx_w:
                    btns.append("A")
                hold(session, 1, *btns, reason=f"{label}_boost_door")
    except (RuntimeError, TimeoutError):
        pass

    # Fast corridor door leg (grounded y=651 pink handoff preferred for R153 r23).
    state = session.state
    guide152 = (
        ((state.samus_x, state.samus_y), (480, 1664), (640, 1664), (750, 1664))
        if state.samus_y <= 1700
        else ((state.samus_x, state.samus_y), (330, 1890), (285, 1790), (330, 1690), (480, 1664), (640, 1664), (750, 1664))
    )
    chords152 = with_pumps(_CHORDS + ("R+X", "R+B+X", "R+A+X", "R+A+B+X"))
    spec_fb = BeamSpec(
        room=ROOM_MAIN_STREET,
        guide=guide152,
        chords=chords152,
        goal="door",
        goal_x=(720, 768),
        goal_y=(1610, 1705),
        chunk=3,
        width=260,
        per_cell=35,
        tube=130.0,
        speed_weight=10.0,
        max_frames=140 if state.samus_y <= 1700 else 360,
        extra_frames=12,
        max_drop=64,
        miss_cost=25.0,
        footing_quota=0.25,
        energy_weight=8.0,
        watch=((cap152, 0x1000), (0x0CCE, 1)),
        reward=((cap152, 0x1000, 8, 120.0), (cap152, 0x1000, 0, 240.0)),
        smooth=True,
    )
    pink_bonus = lambda st_end: 25.0 if (st_end.samus_y >= 645 and st_end.vertical_direction == 0) else 0.0
    return play_door_leg(session, (spec_fb,), ROOM_FISH_TANK, label=f"{label}_fb", settle_frames=300, keep=10, exit_bonus=pink_bonus)


def play_prkd_fish_tank_to_everest(session: ControllerSession) -> SuperMetroidState:
    """PRKD Row 153 (0xD017 -> 0xD0B9): Zeni r23-step UP+X shot + direct c12 climb into Mt. Everest (0x1001/0x1007)."""
    from super_metroid.routes.controller_common import read_room_tile_type
    from super_metroid.routes.skills.beam import play_beam, play_door_leg, with_pumps
    from super_metroid.routes.skills.race import RolloutSession, rollout_env

    label = "prkd_fish_tank_to_everest"
    require_room(session, ROOM_FISH_TANK, label)
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_item_cancel")

    # 00. Fast WR path (works from BOTH pink and blue R152 entries AND BOTH 0x1001 and 0x1007 beams!):
    # climb onto r23 slope step (x=148..174, y=338..376), fire UP+X so Wave rides the camera scroll up to
    # open the ceiling cap r02 c6..9 BEFORE Samus arrives, then wall-jump straight up c12 into Mt. Everest (~333-349f!).
    try:
        from super_metroid.routes.skills.race import RecordingRolloutSession

        st_z = session.state
        e0_z = st_z.health
        ram_z = session.env.get_ram()
        w153 = int(ram_z[0x07A5]) | (int(ram_z[0x07A6]) << 8)
        cap153 = 0x10002 + 2 * (2 * w153 + 6)
        zeni_actions = None
        with rollout_env(session) as (te_z, snap_z):
            te_z.em.set_state(snap_z)
            te_z.data.update_ram()
            pz = RecordingRolloutSession(te_z)
            play_beam(
                pz,
                BeamSpec(
                    room=ROOM_FISH_TANK,
                    guide=((st_z.samus_x, st_z.samus_y), (140, 520), (154, 410), (160, 360)),
                    chords=with_pumps(("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B")),
                    goal="region", goal_x=(146, 174), goal_y=(338, 376), goal_grounded=True,
                    chunk=2, width=280, per_cell=40, tube=180.0, max_frames=140, extra_frames=0,
                    no_damage=True, smooth=False,
                ),
                label=f"{label}_r23",
            )
            if pz.state.samus_x > 162:
                for _ in range(8):
                    if pz.state.samus_x <= 160:
                        break
                    hold(pz, 1, "LEFT", reason=f"{label}_r23_l")
            hold(pz, 1, "UP", reason=f"{label}_r23_u")
            hold(pz, 1, "UP", "X", reason=f"{label}_r23_ux")
            st_u = pz.state
            spec_up = BeamSpec(
                room=ROOM_FISH_TANK,
                guide=((st_u.samus_x, st_u.samus_y), (185, 290), (185, 210), (185, 145), (140, 80), (128, 32)),
                chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B"),
                goal="door", goal_x=(96, 160), goal_y=(0, 64),
                chunk=2, width=280, per_cell=40, tube=160.0, speed_weight=6.0, max_frames=140, extra_frames=10,
                max_drop=120, miss_cost=15.0, footing_quota=0.2, no_damage=True,
                watch=((cap153, 0x1000),), reward=((cap153, 0x1000, 0, 250.0), (cap153, 0x1000, 8, 120.0)),
                smooth=False,
            )
            play_door_leg(pz, (spec_up,), ROOM_EVEREST, label=f"{label}_up", settle_frames=300, keep=12)
            if pz.state.room_id == ROOM_EVEREST and pz.state.health >= e0_z:
                zeni_actions = list(pz.actions)
        if zeni_actions is not None:
            for act in zeni_actions:
                session.step(act, reason=f"{label}_zeni")
            return session.state
    except (RuntimeError, TimeoutError):
        pass

    def _run_sc4_full(sess: ControllerSession, fr: int, fs: int, step_l: int, kick_y: int) -> bool:
        prev_x = -1
        touch = 0
        for _ in range(155):
            st = sess.state
            if st.samus_y <= 120 and st.samus_x >= 194:
                break
            if st.vertical_direction == 0 and st.samus_y > 500:
                return False
            touch = touch + 1 if (st.samus_x == prev_x and st.samus_x >= 145) else 0
            prev_x = st.samus_x
            if (st.pose == 83 or touch >= 2) and st.samus_x >= 145:
                ky = st.samus_y
                if st.pose != 83:
                    hold(sess, 2, "LEFT", reason=f"{label}_lr")
                hold(sess, 2, "LEFT", "B", "A", reason=f"{label}_kr")
                if ky <= 165 and st.samus_x >= 180:
                    hold(sess, 5, "RIGHT", "B", "A", reason=f"{label}_crest_a")
                    hold(sess, 5, "RIGHT", "B", reason=f"{label}_crest_l")
                elif ky <= 215 and st.samus_x >= 180:
                    hold(sess, 4, "LEFT", "B", "A", reason=f"{label}_crest_la")
                    hold(sess, 11, "RIGHT", "B", "A", reason=f"{label}_crest_ra")
                    hold(sess, 4, "RIGHT", "B", reason=f"{label}_crest_rl")
                elif 360 <= ky <= 440:
                    hold(sess, fs, "RIGHT", "B", "A", reason=f"{label}_fs")
                else:
                    hold(sess, fr, "RIGHT", "B", "A", reason=f"{label}_fr")
                touch = 0
                prev_x = -1
            else:
                hold(sess, 1, "RIGHT", "B", "A", reason=f"{label}_s")
        else:
            return False
        for _ in range(30):
            st = sess.state
            if st.vertical_direction == 0 and st.samus_y <= 112 and 194 <= st.samus_x <= 204 and st.facing == 4 and st.pose not in (37, 38):
                break
            if st.vertical_direction != 0:
                hold(sess, 1, "RIGHT" if st.samus_x < 196 else "LEFT", reason=f"{label}_land_c12")
            elif st.samus_x > 204:
                hold(sess, 1, "LEFT", "B", reason=f"{label}_c12_l")
            elif st.samus_x < 194:
                hold(sess, 1, "RIGHT", reason=f"{label}_c12_r")
            else:
                hold(sess, 1, "LEFT", reason=f"{label}_c12_face_l")
        if not (sess.state.vertical_direction == 0 and sess.state.samus_y <= 112 and 194 <= sess.state.samus_x <= 204):
            return False
        hold(sess, 1, "R", reason=f"{label}_aim_r")
        hold(sess, 1, "R", "X", reason=f"{label}_shoot_west_hatch")
        for _ in range(step_l):
            if sess.state.vertical_direction != 0:
                break
            hold(sess, 1, "LEFT", "B", reason=f"{label}_edge_step")
        if sess.state.vertical_direction == 0:
            hold(sess, 1, "LEFT", "A", reason=f"{label}_edge_hop")
        kicked = False
        wk_prev_x = -1
        wk_touch = 0
        for _ in range(90):
            st = sess.state
            if st.room_id == ROOM_EVEREST or st.door_transition:
                return True
            if not kicked:
                wk_touch = wk_touch + 1 if (st.samus_x == wk_prev_x and st.samus_x >= 184) else 0
                wk_prev_x = st.samus_x
                if st.samus_y >= kick_y and st.samus_x >= 184 and (st.pose == 83 or wk_touch >= 2) and st.pose in (25, 26, 83):
                    if st.pose != 83:
                        hold(sess, 2, "LEFT", reason=f"{label}_wk_lr")
                    hold(sess, 2, "LEFT", "B", "A", reason=f"{label}_wk_kr")
                    if sess.state.vertical_direction == 1:
                        kicked = True
                    wk_touch = 0
                    wk_prev_x = -1
                elif st.samus_y < 110 and st.samus_x > 183:
                    hold(sess, 1, "LEFT", reason=f"{label}_wk_clear")
                else:
                    hold(sess, 1, "RIGHT", reason=f"{label}_wk_fall")
            else:
                hold(sess, 1, "LEFT", "B", "A", reason=f"{label}_wk_up")
                if st.samus_y > 220 and st.vertical_direction == 2:
                    return False
        return False

    # 0. Fast path when entering in a blue-speed spin-jump (pose=25, vy>=6) from R152:
    # probe fastest complete climb -> R+X -> c12 wall-kick straight into Mt. Everest (~390f, 0 damage!).
    st0 = session.state
    if st0.pose == 25 and st0.vertical_direction == 1 and st0.velocity_y >= 5 and st0.samus_y <= 665:
        env = session.env
        snap0 = env.em.get_state()
        e0 = st0.health
        best_sc4: tuple[int, int, int, int, int] | None = None
        try:
            for fr in (5, 6, 8, 9, 10, 12):
                for fs in (2, 3, 5, 7, 8):
                    for step_l in (0, 1, 2):
                        for kick_y in (148, 154, 158, 160, 163):
                            env.em.set_state(snap0)
                            env.data.update_ram()
                            p = RolloutSession(env)
                            if _run_sc4_full(p, fr, fs, step_l, kick_y) and p.state.health >= e0:
                                cand = (p.frame, fr, fs, step_l, kick_y)
                                if best_sc4 is None or cand < best_sc4:
                                    best_sc4 = cand
        finally:
            env.em.set_state(snap0)
            env.data.update_ram()
        if best_sc4 is not None:
            _, fr_w, fs_w, sl_w, ky_w = best_sc4
            if _run_sc4_full(session, fr_w, fs_w, sl_w, ky_w):
                return wait_ordinary_room(session, ROOM_EVEREST, settle_frames=300, label=label)

    if True:
        # 1. If entering mid-spin near the r37 door slope, unspin first so Samus does not wedge into pose 39.
        if session.state.pose in (25, 26) and session.state.samus_y < 655:
            hold(session, 1, "R", "RIGHT", "B", reason=f"{label}_unspin_entry")
        for _ in range(12):
            st = session.state
            if st.pose not in (39, 40) and st.pose not in (0x1D, 0x1E, 0x1F, 0x79, 0x7A):
                break
            if st.pose in (39, 40) and st.samus_y < 660:
                hold(session, 1, "DOWN", "RIGHT", reason=f"{label}_unwedge")
            else:
                hold(session, 1, "UP", reason=f"{label}_uncrouch")
        for _ in range(40):
            st = session.state
            if st.vertical_direction == 0 and st.velocity_y == 0 and st.samus_y >= 680:
                break
            if st.pose in (39, 40) and st.samus_y < 660:
                hold(session, 1, "DOWN", "RIGHT", reason=f"{label}_unwedge_f")
            elif st.pose in (39, 40, 0x1D, 0x1E, 0x1F, 0x79, 0x7A):
                hold(session, 1, "UP", reason=f"{label}_uncrouch_f")
            elif st.samus_x < 108:
                hold(session, 1, "RIGHT", "B", reason=f"{label}_fall_r")
            elif st.samus_x > 118:
                hold(session, 1, "LEFT", "B", reason=f"{label}_brake_l")
            else:
                hold(session, 1, reason=f"{label}_fall")
        for _ in range(8):
            if session.state.pose not in (39, 40, 0x1D, 0x1E, 0x1F, 0x79, 0x7A):
                break
            hold(session, 1, "UP", reason=f"{label}_stand")
            hold(session, 1, reason=f"{label}_stand_rel")
        if session.state.samus_x > 122:
            for _ in range(55):
                if session.state.samus_x <= 112 and session.state.vertical_direction == 0:
                    break
                hold(session, 1, "LEFT", "B", reason=f"{label}_align_chimney")
        elif session.state.samus_x < 88:
            for _ in range(25):
                if session.state.samus_x >= 88 and session.state.vertical_direction == 0:
                    break
                hold(session, 1, "RIGHT", "B", reason=f"{label}_align_chimney_r")
        hold(session, 2, "RIGHT", "B", reason=f"{label}_run_right")
        hold(session, 18, "RIGHT", "B", "A", reason=f"{label}_j0")

        # 2. Single-wall jump up c10 -> c12 with tight step transition (fr=8) and crest onto c12 (y=107).
        prev_x = -1
        touch = 0
        for _ in range(210):
            st = session.state
            if st.samus_y <= 120 and st.samus_x >= 194:
                break
            if st.vertical_direction == 0 and st.velocity_y == 0:
                if st.samus_x > 122 and st.samus_y > 560:
                    for _ in range(60):
                        if session.state.samus_x <= 110:
                            break
                        hold(session, 1, "LEFT", "B", reason=f"{label}_realign")
                hold(session, 2, "RIGHT", "B", reason=f"{label}_r")
                hold(session, 18, "RIGHT", "B", "A", reason=f"{label}_rejump")
                touch = 0
                prev_x = -1
                continue
            in_shaft = st.samus_x <= 195 or st.samus_y <= 500
            touch = touch + 1 if (st.samus_x == prev_x and st.samus_x >= 145 and in_shaft) else 0
            prev_x = st.samus_x
            if (st.pose == 83 or touch >= 2) and st.samus_x >= 140 and in_shaft:
                ky = st.samus_y
                if st.pose != 83:
                    hold(session, 2, "LEFT", reason=f"{label}_lr")
                hold(session, 2, "LEFT", "A", reason=f"{label}_kr")
                if ky <= 165:
                    hold(session, 6, "RIGHT", "B", "A", reason=f"{label}_crest_a")
                    hold(session, 6, "RIGHT", "B", reason=f"{label}_crest_l")
                elif ky <= 210:
                    hold(session, 6, "LEFT", "B", "A", reason=f"{label}_crest_la")
                    hold(session, 14, "RIGHT", "B", "A", reason=f"{label}_crest_ra")
                    hold(session, 6, "RIGHT", "B", reason=f"{label}_crest_rl")
                elif 370 <= ky <= 440:
                    hold(session, 8, "RIGHT", "B", "A", reason=f"{label}_fs")
                else:
                    hold(session, 12, "RIGHT", "B", "A", reason=f"{label}_fr")
                touch = 0
                prev_x = -1
            else:
                hold(session, 1, "RIGHT", "B", "A", reason=f"{label}_s")

    # 3. Settle on c12 facing left (194<=x<=198 so R+X hits r02 c6..9 cleanly and Samus stays on ledge).
    for _ in range(30):
        st = session.state
        if st.vertical_direction == 0 and st.samus_y <= 112 and 194 <= st.samus_x <= 198 and st.facing == 4 and st.pose not in (37, 38):
            break
        if st.vertical_direction != 0:
            if st.samus_x < 196:
                hold(session, 1, "RIGHT", reason=f"{label}_land_c12")
            elif st.samus_x >= 198 or st.velocity_x > 0:
                hold(session, 1, "LEFT", reason=f"{label}_land_c12")
            else:
                hold(session, 1, reason=f"{label}_land_c12")
        elif st.samus_x > 196:
            hold(session, 1, "LEFT", "B", reason=f"{label}_c12_l")
        elif st.samus_x < 194:
            hold(session, 1, "RIGHT", reason=f"{label}_c12_r")
        else:
            hold(session, 1, "LEFT", reason=f"{label}_c12_face_l")
    hold(session, 1, "R", reason=f"{label}_aim_r")
    hold(session, 1, "R", "X", reason=f"{label}_shoot_west_hatch")

    # 4. Probe fastest 0-damage c12 wall-kick straight into r00 (works BOTH with 0x1007 AND without Ice Beam 0x1001,
    # even when Skultera is east of x=114, via short ledge-wait lookahead!). Fall back to Ice freeze only if Ice is equipped.
    def _run_c12_kick(sess: ControllerSession, wait_f: int, step_l: int, kick_y: int) -> bool:
        if wait_f > 0:
            for _ in range(wait_f):
                hold(sess, 1, reason=f"{label}_fish_wait")
            if read_room_tile_type(sess.env, 2, 6) != 0:
                hold(sess, 1, "R", reason=f"{label}_reaim_r")
                hold(sess, 1, "R", "X", reason=f"{label}_reshoot_hatch")
        if step_l > 0:
            for _ in range(step_l):
                if sess.state.vertical_direction != 0:
                    break
                hold(sess, 1, "LEFT", "B", reason=f"{label}_edge_step")
        if sess.state.vertical_direction == 0:
            hold(sess, 1, "LEFT", "A", reason=f"{label}_edge_hop")
        kicked = False
        wk_prev_x = -1
        wk_touch = 0
        for _ in range(95):
            st = sess.state
            if st.room_id == ROOM_EVEREST or st.door_transition:
                return True
            if not kicked:
                wk_touch = wk_touch + 1 if (st.samus_x == wk_prev_x and st.samus_x >= 184) else 0
                wk_prev_x = st.samus_x
                if st.samus_y >= kick_y and st.samus_x >= 184 and (st.pose == 83 or wk_touch >= 2) and st.pose in (25, 26, 83):
                    if st.pose != 83:
                        hold(sess, 2, "LEFT", reason=f"{label}_wk_lr")
                    hold(sess, 2, "LEFT", "B", "A", reason=f"{label}_wk_kr")
                    if sess.state.vertical_direction == 1:
                        kicked = True
                    wk_touch = 0
                    wk_prev_x = -1
                elif st.samus_y < 110 and st.samus_x > 183:
                    hold(sess, 1, "LEFT", reason=f"{label}_wk_clear")
                else:
                    hold(sess, 1, "RIGHT", reason=f"{label}_wk_fall")
            else:
                hold(sess, 1, "LEFT", "B", "A", reason=f"{label}_wk_up")
                if st.samus_y > 220 and st.vertical_direction == 2:
                    return False
        return False

    env = session.env
    ram_eq = env.get_ram()
    has_ice = bool((int(ram_eq[0x09A6]) | (int(ram_eq[0x09A7]) << 8)) & 0x0002)
    e_c12 = session.state.health
    snap_k = env.em.get_state()
    best_k: tuple[int, int, int, int] | None = None
    wait_opts = (0,) if session.state.enemy0_x <= 114 else (0, 10, 20, 32, 48, 68, 90)
    try:
        for wait_f in wait_opts:
            for step_l in (0, 1, 2, 3):
                for kick_y in (148, 154, 158, 160, 162, 165):
                    env.em.set_state(snap_k)
                    env.data.update_ram()
                    p = RolloutSession(env)
                    if _run_c12_kick(p, wait_f, step_l, kick_y) and p.state.health >= e_c12:
                        cand = (p.frame, wait_f, step_l, kick_y)
                        if best_k is None or cand < best_k:
                            best_k = cand
            if best_k is not None and best_k[0] <= wait_f + 78:
                break
    finally:
        env.em.set_state(snap_k)
        env.data.update_ram()
    if best_k is not None:
        _, wf_w, sl_w, ky_w = best_k
        if _run_c12_kick(session, wf_w, sl_w, ky_w):
            return wait_ordinary_room(session, ROOM_EVEREST, settle_frames=300, label=label)
    if not has_ice and session.state.enemy0_hp > 0 and session.state.samus_y <= 115:
        # Without Ice Beam (0x1001), step to x~203..206 facing left (exact L+X ray onto Skultera),
        # kill it cleanly with Wave shots, re-align to x=194..198, re-open the ceiling cap, and c12 wall-kick.
        for _ in range(20):
            if session.state.samus_x >= 203:
                break
            hold(session, 1, "RIGHT", reason=f"{label}_clr_r")
        for _ in range(16):
            st = session.state
            if st.samus_x <= 206 and st.facing == 4 and st.pose not in (37, 38):
                break
            hold(session, 1, "LEFT", reason=f"{label}_clr_l")
        for k in range(72):
            if session.state.enemy0_hp == 0:
                break
            hold(session, 1, "L", *(("X",) if k % 4 == 1 else ()), reason=f"{label}_clear_fish")
        for _ in range(18):
            st = session.state
            if 194 <= st.samus_x <= 198 and st.facing == 4 and st.pose not in (37, 38):
                break
            hold(session, 1, "LEFT" if st.samus_x > 196 else "RIGHT", reason=f"{label}_clr_align")
        if read_room_tile_type(session.env, 2, 6) != 0:
            hold(session, 1, "R", reason=f"{label}_reaim_r2")
            hold(session, 1, "R", "X", reason=f"{label}_reshoot_hatch2")
        snap_c = env.em.get_state()
        best_c: tuple[int, int, int] | None = None
        try:
            for step_l in (1, 2, 0, 3):
                for kick_y in (154, 158, 160, 162, 165):
                    env.em.set_state(snap_c)
                    env.data.update_ram()
                    p = RolloutSession(env)
                    if _run_c12_kick(p, 0, step_l, kick_y):
                        cand = (p.frame, step_l, kick_y)
                        if best_c is None or cand < best_c:
                            best_c = cand
        finally:
            env.em.set_state(snap_c)
            env.data.update_ram()
        if best_c is not None and _run_c12_kick(session, 0, best_c[1], best_c[2]):
            return wait_ordinary_room(session, ROOM_EVEREST, settle_frames=300, label=label)
    if session.state.enemy0_x <= 114:
        if _run_c12_kick(session, 0, 2, 161):
            return wait_ordinary_room(session, ROOM_EVEREST, settle_frames=300, label=label)
    elif has_ice:
        # Fish is east of x=114 and Ice Beam is equipped: freeze enemy0 as a 0-damage launchpad.
        for _ in range(20):
            if session.state.samus_x >= 203:
                break
            hold(session, 1, "RIGHT", reason=f"{label}_frz_r")
        for _ in range(16):
            st = session.state
            if st.samus_x <= 206 and st.facing == 4 and st.pose not in (37, 38):
                break
            hold(session, 1, "LEFT", reason=f"{label}_frz_l")
        frozen = False
        for k in range(90):
            ram = session.env.get_ram()
            ft = int(ram[0x0F78 + 0x26]) | (int(ram[0x0F78 + 0x27]) << 8)
            if ft > 30:
                frozen = True
                break
            hold(session, 1, "L", *(("X",) if k % 4 == 2 else ()), reason=f"{label}_freeze_fish")
        if frozen:
            fx = session.state.enemy0_x
            for _ in range(45):
                st = session.state
                if st.vertical_direction == 0 and st.velocity_y == 0 and st.samus_y > 115:
                    break
                btns = ["LEFT", "B"] if st.samus_x > fx + 2 else (["RIGHT"] if st.samus_x < fx - 2 else [])
                hold(session, 1, *btns, reason=f"{label}_land_fish")
            # Re-open the ceiling blue door cap if it closed while freezing the fish (stay on fish!).
            if read_room_tile_type(session.env, 2, 6) != 0:
                if session.state.facing != 4:
                    hold(session, 1, "LEFT", reason=f"{label}_reopen_face_l")
                for k in range(28):
                    if read_room_tile_type(session.env, 2, 6) == 0:
                        break
                    hold(session, 1, "R", *(("X",) if k % 4 == 1 else ()), reason=f"{label}_reopen_cap")
            st = session.state
            spec = BeamSpec(
                room=ROOM_FISH_TANK,
                guide=((st.samus_x, st.samus_y), (144, 72), (136, 32)),
                chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B", "U+X", "U+A+X", "L+r+X"),
                goal="door",
                goal_x=(96, 160),
                goal_y=(0, 64),
                chunk=2,
                width=180,
                per_cell=30,
                tube=160.0,
                speed_weight=6.0,
                energy_weight=25.0,
                max_damage=0,
                max_frames=100,
                smooth=False,
            )
            try:
                play_beam(session, spec, label=f"{label}_fish_enter")
                return wait_ordinary_room(session, ROOM_EVEREST, settle_frames=300, label=label)
            except TimeoutError:
                pass

    # Fallback if the direct wall-kick missed (e.g., unusual entry offset): confirm cap open and beam in.
    for k in range(36):
        if read_room_tile_type(session.env, 2, 6) == 0:
            break
        hold(session, 1, "UP", *(("X",) if k % 6 == 2 else ()), reason=f"{label}_wait_cap")
    st = session.state
    fb_guide = (
        ((st.samus_x, st.samus_y), (140, 90), (128, 32))
        if st.samus_y < 150
        else ((st.samus_x, st.samus_y), (186, 172), (140, 90), (128, 32))
    )
    west_enter = BeamSpec(
        room=ROOM_FISH_TANK,
        guide=fb_guide,
        chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B", "R+X", "L+r+X", "R+r+X", "U+X", "U+A+X"),
        goal="door",
        goal_x=(96, 160),
        goal_y=(0, 64),
        chunk=3,
        width=200,
        per_cell=35,
        tube=180.0,
        energy_weight=25.0,
        max_frames=210,
        max_drop=160,
        miss_cost=10.0,
        footing_quota=0.2,
        smooth=True,
    )
    play_beam(session, west_enter, label=f"{label}_west_enter_fb")
    return wait_ordinary_room(session, ROOM_EVEREST, settle_frames=300, label=label)


__all__ = [
    "MAIN_STREET_CLIMB",
    "play_main_street_searched",
    "play_prkd_main_street_to_fish_tank",
    "play_prkd_fish_tank_to_everest",
]
