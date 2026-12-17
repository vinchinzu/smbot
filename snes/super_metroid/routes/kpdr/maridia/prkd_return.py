"""PRKD no-Space-Jump Maridia return skills (rows 164-173: Precious Room -> Caterpillar Room).

Unlike KPDR (which collects Space Jump + Plasma Beam and exits via Oasis/Crab Hole),
PRKD skips Space Jump and Plasma Beam and backtracks through Colosseum, Halfie Climb,
Botwoon, Aqueduct, Crab Shaft, Mt. Everest, and Red Fish Room directly into Caterpillar Room.
"""

from __future__ import annotations

import numpy as np

from super_metroid.ram import SuperMetroidState
from super_metroid.routes.controller_common import (
    hold,
    read_room_tile_type,
    require_room,
    wait_ordinary_room,
)
from super_metroid.routes.runtime import ControllerSession
from super_metroid.routes.skills.beam import BeamSpec, play_beam, play_door_leg, with_pumps

ROOM_PRECIOUS = 0xD78F
ROOM_COLOSSEUM = 0xD72A
ROOM_HALFIE_CLIMB = 0xD913
ROOM_BOTWOON_ETANK = 0xD7E4
ROOM_BOTWOON = 0xD95E
ROOM_BOTWOON_HALLWAY = 0xD617
ROOM_AQUEDUCT = 0xD5A7
ROOM_CRAB_SHAFT = 0xD1A3
ROOM_EVEREST = 0xD0B9
ROOM_RED_FISH = 0xD104
ROOM_CATERPILLAR = 0xA322

_WEST_CLIMB = (
    "-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B",
    "L+X", "L+B+X", "L+A+X", "L+A+B+X", "X",
)


_BS_NEED = ((0x0B3E, 256, 4),)


def _has_blue_suit(session: ControllerSession) -> bool:
    return int(session.env.get_ram()[0x0B3F]) == 4


def play_prkd_precious_return(session: ControllerSession) -> SuperMetroidState:
    """PRKD Row 164 (0xD78F -> 0xD72A): wall-jump climb up Precious Room (preserving Blue Suit when active)."""
    label = "prkd_precious_return"
    require_room(session, ROOM_PRECIOUS, label)
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_beam")
    bs = _has_blue_suit(session)
    need = _BS_NEED if bs else ()
    ch = _WEST_CLIMB
    ck = 2 if bs else 3
    # Leg 1: climb onto middle platform (r=23, c=6..9, x=96..159, y=347).
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=ROOM_PRECIOUS, guide=((st.samus_x, st.samus_y), (110, 620), (140, 500), (110, 400), (128, 347)),
            chords=ch, goal_x=(92, 164), goal_y=(332, 360), goal_grounded=True,
            chunk=ck, width=260, per_cell=35, tube=130.0, max_frames=450, need=need,
            max_drop=64, miss_cost=30.0, footing_quota=0.25, no_damage=True, smooth=True,
        ),
        label=f"{label}_mid",
    )
    # Leg 2: climb through r=14 gap up to top-left Colosseum blue door (x=8, y=139).
    st = session.state
    spec = BeamSpec(
        room=ROOM_PRECIOUS, guide=((st.samus_x, st.samus_y), (80, 290), (80, 210), (75, 139), (12, 139)),
        chords=ch, goal="door", goal_x=(0, 38), goal_y=(90, 175),
        chunk=ck, width=280, per_cell=35, tube=120.0, max_frames=500, need=need,
        max_drop=64, miss_cost=30.0, footing_quota=0.25, no_damage=True, smooth=True,
    )
    return play_door_leg(session, (spec,), ROOM_COLOSSEUM, label=label, settle_frames=320)


def _colosseum_bluesuit_spark(session: ControllerSession, label: str) -> SuperMetroidState | None:
    """Instant-store Blue Suit on east ledge -> climb to y=102..110 -> horizontal LEFT shinespark across Colosseum!"""
    from super_metroid.routes.skills.shinespark import SPARK_POSES

    if not _has_blue_suit(session) or session.state.health < 75:
        return None
    f0 = session.frame
    for _ in range(20):
        if session.state.vertical_direction == 0:
            break
        hold(session, 1, "LEFT", reason=f"{label}_bs_land")
    hold(session, 1, "DOWN", reason=f"{label}_bs_store")
    if session.state.shinespark_timer < 40:
        hold(session, 1, "DOWN", reason=f"{label}_bs_store2")
    hold(session, 1, "UP", reason=f"{label}_bs_stand")
    if session.state.shinespark_timer < 40:
        return None
    st = session.state
    climb_ch = ("-", "L", "R", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B")
    try:
        play_beam(
            session,
            BeamSpec(
                room=ROOM_COLOSSEUM,
                guide=((st.samus_x, st.samus_y), (1680, 310), (1610, 220), (1560, 145), (1530, 106)),
                chords=climb_ch, goal_x=(1480, 1590), goal_y=(102, 110), goal_grounded=False,
                chunk=2, width=260, per_cell=35, tube=180.0, max_frames=120,
                watch=((0x0A1C, 198),), reward=((0x0A1C, 198, 1, -3000.0),),
                need=tuple((0x0A68, 20, k) for k in range(1, 10)),
                max_drop=160, miss_cost=18.0, footing_quota=0.25, no_damage=True, smooth=True,
            ),
            label=f"{label}_bs_rise",
        )
    except (RuntimeError, TimeoutError):
        return None
    for k in range(22):
        st = session.state
        if st.pose in SPARK_POSES:
            break
        if st.movement_type == 3:
            hold(session, 1, "UP" if k % 2 == 0 else "X", reason=f"{label}_bs_unspin")
        else:
            hold(session, 1, *(("A",) if k % 2 == 1 else ()), reason=f"{label}_bs_trig")
    if session.state.pose not in SPARK_POSES:
        return None
    for _ in range(15):
        if session.state.pose in (201, 202):
            break
        hold(session, 1, "LEFT", "A", reason=f"{label}_bs_dir")
    for k in range(210):
        st = session.state
        if st.room_id == ROOM_HALFIE_CLIMB or st.door_transition:
            return wait_ordinary_room(session, ROOM_HALFIE_CLIMB, settle_frames=320, label=f"{label}_bs")
        if k > 15 and st.pose not in SPARK_POSES:
            break
        hold(session, 1, reason=f"{label}_bs_cruise")
    print(f"[{label}] bs_spark ended +{session.frame - f0}f xy=({session.state.samus_x},{session.state.samus_y}) E={session.state.health}", flush=True)
    if session.state.samus_x <= 75:
        for k in range(85):
            st = session.state
            if st.room_id == ROOM_HALFIE_CLIMB or st.door_transition:
                return wait_ordinary_room(session, ROOM_HALFIE_CLIMB, settle_frames=320, label=f"{label}_bs")
            sh = k in (0, 1, 5, 6) or k % 5 == 0
            pmp = (not sh) and (k % 2 == 1) and st.vertical_direction == 0
            hold(session, 1, "LEFT", "B", *(("X",) if sh else ("L",) if pmp else ()), reason=f"{label}_bs_door")
    st = session.state
    far = st.samus_x > 160
    bs_guide = (
        ((st.samus_x, st.samus_y), (320, 330), (220, 340), (125, 305), (125, 160), (80, 139), (12, 139))
        if far
        else ((st.samus_x, st.samus_y), (min(st.samus_x, 120), 120), (12, 139))
    )
    door_spec = BeamSpec(
        room=ROOM_COLOSSEUM, guide=bs_guide,
        chords=_WEST_CLIMB, goal="door", goal_x=(0, 38), goal_y=(90, 175),
        chunk=3 if far else 2, width=260 if far else 240, per_cell=35,
        tube=260.0 if far else 140.0, max_frames=420 if far else 180,
        max_drop=320 if far else None, no_damage=True, smooth=True,
    )
    return play_door_leg(session, (door_spec,), ROOM_HALFIE_CLIMB, label=f"{label}_bs_door", settle_frames=320)


def play_prkd_colosseum_return(session: ControllerSession) -> SuperMetroidState:
    """PRKD Row 165 (0xD72A -> 0xD913): Blue Suit full-room horizontal spark (~490f) or high crossing."""
    label = "prkd_colosseum_return"
    require_room(session, ROOM_COLOSSEUM, label)
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_beam")
    bs_out = _colosseum_bluesuit_spark(session, label) if session.state.health >= 118 else None
    if bs_out is not None:
        return bs_out
    wj_chords = ("-", "L", "R", "A", "L+A", "R+A", "L+B", "L+A+B", "R+A+B")
    shoot_chords = _WEST_CLIMB
    iframe = (0x18A8, 16)

    def _col_beam(
        tag: str, pts: tuple[tuple[int, int], ...], gx: tuple[int, int], gy: tuple[int, int],
        mf: int, md: int, tb: float, *, width: int = 240, per_cell: int = 35,
        chords: tuple[str, ...] = shoot_chords, grounded: bool = True, chunk: int = 2,
        watch: tuple[tuple[int, int], ...] = (), no_damage: bool = False, max_damage: int = 15,
        energy_weight: float = 8.0, miss_cost: float = 18.0,
    ) -> None:
        st = session.state
        play_beam(
            session,
            BeamSpec(
                room=ROOM_COLOSSEUM, guide=((st.samus_x, st.samus_y),) + pts, chords=chords,
                goal_x=gx, goal_y=gy, goal_grounded=grounded, chunk=chunk, width=width, per_cell=per_cell,
                tube=tb, max_frames=mf, max_drop=md, miss_cost=miss_cost, footing_quota=0.25,
                no_damage=no_damage, max_damage=0 if no_damage else max_damage,
                energy_weight=energy_weight, watch=watch, smooth=True,
            ),
            label=f"{label}_{tag}",
        )

    # 1. Fast zero-damage P1 climb (chunk=2, ~114f) -> P2 crossing (allows right-facing c81 spike-boost, ~180f).
    try:
        _col_beam("p1", ((1680, 310), (1565, 220), (1552, 139), (1512, 107)), (1484, 1544), (88, 122), 200, 160, 190.0, width=240, watch=((0x109E, 64),), no_damage=True, chunk=2)
    except (RuntimeError, TimeoutError):
        _col_beam("p1_fb", ((1640, 320), (1580, 210), (1512, 107)), (1484, 1544), (92, 122), 340, 180, 200.0, width=260, chunk=3)

    p2_ok = False
    if session.state.health >= 70:
        try:
            _col_beam("p2_boost", ((1350, 115), (1210, 145), (1120, 130), (1032, 107)), (1004, 1064), (88, 122), 240, 190, 220.0, width=280, watch=((0x101E, 64), (0x105E, 64), iframe), max_damage=15, energy_weight=0.5, miss_cost=14.0, chunk=2)
            p2_ok = True
        except (RuntimeError, TimeoutError):
            p2_ok = False
    if not p2_ok:
        _col_beam("p2", ((1350, 120), (1180, 150), (1032, 107)), (1004, 1064), (88, 122), 280, 190, 220.0, width=260, watch=((0x101E, 64), (0x105E, 64), iframe), max_damage=15, energy_weight=4.0, chunk=3)

    # 2. Fast P2 -> c34 via c54 spike-boost UNDER P3 into c35..42 shaft (~215f vs 273f over P3!).
    at_c34 = False
    if session.state.health >= 90:
        try:
            _col_beam("p2_under_p3", ((940, 150), (870, 290), (740, 310), (600, 330)), (565, 625), (250, 395), 180, 0, 220.0, width=280, chords=wj_chords, grounded=False, chunk=2, watch=(iframe,), max_damage=15, energy_weight=0.2)
            _col_beam("shaft_to_c34", ((600, 250), (600, 150), (540, 132)), (520, 562), (95, 150), 160, 120, 170.0, width=260, chords=shoot_chords, grounded=False, chunk=2, watch=((0x0FDE, 64),), no_damage=True)
            at_c34 = True
        except (RuntimeError, TimeoutError):
            at_c34 = False

    if not at_c34:
        try:
            _col_beam("p3_wj", ((940, 120), (855, 250), (775, 160), (704, 107)), (684, 738), (88, 122), 240, 210, 210.0, width=240, chords=wj_chords, chunk=2, no_damage=True)
        except (RuntimeError, TimeoutError):
            _col_beam("p3_land", ((900, 140), (780, 260), (736, 395)), (716, 764), (380, 410), 260, 0, 240.0, width=260, chunk=3)
            _col_beam("p3_top", ((760, 310), (760, 200), (712, 107)), (684, 744), (92, 122), 340, 180, 200.0, width=260, chunk=3)

    # 3. Fast c34 -> c26 spike-boost into c3..c12 chimney -> Halfie Climb door (~238f vs ~340f!).
    try:
        if not at_c34:
            _col_beam("c34", ((620, 110), (548, 139)), (536, 562), (105, 154), 120, 120, 160.0, width=200, watch=((0x0FDE, 64),), no_damage=True, chunk=2)
        boosted_chim = False
        if session.state.health >= 108:
            try:
                _col_beam("c34_boost_chim", ((460, 175), (424, 235), (280, 210), (200, 310), (140, 290)), (72, 145), (200, 365), 190, 260, 240.0, width=340, per_cell=50, chords=wj_chords, grounded=False, chunk=2, watch=(iframe,), max_damage=15, energy_weight=0.2, miss_cost=10.0)
                boosted_chim = True
            except (RuntimeError, TimeoutError):
                boosted_chim = False
        if not boosted_chim:
            _col_beam("under_p4", ((440, 175), (320, 330), (220, 340), (125, 305)), (72, 148), (200, 365), 260, 0, 230.0, width=280, chords=shoot_chords, grounded=False, no_damage=True, chunk=2, watch=((0x111E, 64),))
        st = session.state
        chim_door = BeamSpec(
            room=ROOM_COLOSSEUM, guide=((st.samus_x, st.samus_y), (125, 220), (125, 160), (80, 139), (12, 139)),
            chords=shoot_chords, goal="door", goal_x=(0, 38), goal_y=(90, 175),
            chunk=2, width=260, per_cell=35, tube=160.0, max_frames=180, max_drop=130,
            miss_cost=16.0, footing_quota=0.25, no_damage=True, watch=((0x0F9E, 64),), smooth=True,
        )
        return play_door_leg(session, (chim_door,), ROOM_HALFIE_CLIMB, label=label, settle_frames=320)
    except (RuntimeError, TimeoutError):
        for tag, pts, gx, gy, mf, md, tb in (
            ("p4_land", ((640, 85), (544, 105), (420, 220), (304, 395)), (268, 340), (380, 410), 460, 0, 260.0),
            ("p4_top", ((240, 300), (220, 210), (216, 139)), (188, 248), (124, 154), 340, 180, 200.0),
        ):
            _col_beam(tag, pts, gx, gy, mf, md, tb, width=260)
        st = session.state
        fallback_door = BeamSpec(
            room=ROOM_COLOSSEUM, guide=((st.samus_x, st.samus_y), (110, 139), (12, 139)),
            chords=shoot_chords, goal="door", goal_x=(0, 38), goal_y=(90, 175),
            chunk=3, width=220, per_cell=35, tube=120.0, max_frames=260, max_damage=15, energy_weight=8.0, smooth=True,
        )
        return play_door_leg(session, (fallback_door,), ROOM_HALFIE_CLIMB, label=label, settle_frames=320)


def play_prkd_halfie_to_botwoon_etank(session: ControllerSession) -> SuperMetroidState:
    """PRKD Row 166 (0xD913 -> 0xD7E4): drop down Halfie Climb (scooping entry +20E if E<88 for R172 hspark!)."""
    label = "prkd_halfie_to_etank"
    require_room(session, ROOM_HALFIE_CLIMB, label)
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_beam")
    # Conditional zero-detour +20E scoop on entry Mochtroid when E<88 (unlocks R172 fast spark!).
    if session.state.health < 88:
        from super_metroid.routes.skills.race import RolloutSession

        env = session.env
        snap = env.em.get_state()
        e0 = session.state.health
        target_e = min(88, e0 + 20)
        best_sc: tuple[int, int, int, int, int] | None = None

        def _try_scoop(sess: ControllerSession, wait_f: int, hx: int, fs: int, lim: int) -> bool:
            j_rem, jumped = 0, False
            for f in range(lim):
                st_p = sess.state
                if st_p.health < e0:
                    return False
                if st_p.health >= target_e:
                    return True
                fire = f >= fs and (f - fs) % 5 == 0
                if f < wait_f:
                    d = ("RIGHT",) if st_p.samus_x < 204 else (("LEFT",) if not st_p.facing_left else ())
                    hold(sess, 1, *d, *(("X",) if fire else ()), reason=f"{label}_scoop_w")
                    continue
                if not jumped and st_p.vertical_direction == 0 and st_p.samus_x <= hx:
                    j_rem, jumped = 6, True
                use_a = j_rem > 0
                if use_a:
                    j_rem -= 1
                hold(sess, 1, "LEFT", "B", *(("A",) if use_a else ()), *(("X",) if fire else ()), reason=f"{label}_scoop_e")
            return sess.state.health >= target_e

        try:
            for wait_f in (0, 6, 12, 18, 24):
                for hx in (196, 192):
                    for fs in range(0, 14):
                        cap = min(85, best_sc[0] - 1) if best_sc is not None else 85
                        if cap <= wait_f + 20:
                            continue
                        env.em.set_state(snap)
                        env.data.update_ram()
                        p = RolloutSession(env)
                        if _try_scoop(p, wait_f, hx, fs, cap):
                            best_sc = (p.frame, -p.state.health, wait_f, hx, fs)
                if best_sc is not None and best_sc[0] <= 58:
                    break
        finally:
            env.em.set_state(snap)
            env.data.update_ram()
        if best_sc is not None:
            nf_s, _, wf_w, hx_w, fs_w = best_sc
            _try_scoop(session, wf_w, hx_w, fs_w, nf_s + 2)
            print(f"[{label}] entry Mochtroid scoop +{session.frame}f (w={wf_w}, hx={hx_w}, fs={fs_w}) E {e0}->{session.state.health}", flush=True)
    st = session.state
    spec = BeamSpec(
        room=ROOM_HALFIE_CLIMB,
        guide=((st.samus_x, st.samus_y), (150, 170), (115, 290), (115, 440), (115, 580), (80, 651), (12, 651)),
        chords=_WEST_CLIMB, goal="door", goal_x=(0, 38), goal_y=(600, 690), goal_grounded=True,
        chunk=3, width=240, per_cell=35, tube=130.0, max_frames=400, no_damage=True, smooth=True,
    )
    return play_door_leg(
        session, (spec,), ROOM_BOTWOON_ETANK, label=label, settle_frames=320,
        exit_bonus=lambda s: 60.0 if (s.vertical_direction == 0 and s.facing_left and s.momentum_x >= 1) else 0.0,
    )


def play_prkd_botwoon_etank_return(session: ControllerSession) -> SuperMetroidState:
    """PRKD Row 167 (0xD7E4 -> 0xD95E): continuous leftward blue sprint (short-charge fallback) to Botwoon."""
    from super_metroid.routes.skills.race import RolloutSession
    from super_metroid.routes.skills.shinespark_plans import short_charge_plan

    label = "prkd_botwoon_etank_return"
    require_room(session, ROOM_BOTWOON_ETANK, label)
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_beam")

    # Fast path: probe whether continuous LEFT+B (with optional idle/walk phase align) clears x~1349 speed blocks.
    env = session.env
    snap0 = env.em.get_state()
    best_direct: tuple[int, int, int, int, bool] | None = None
    try:
        for idle0 in (0, 1, 2):
            for use_x in (False, True):
                for pre_l in range(0, 12):
                    env.em.set_state(snap0)
                    env.data.update_ram()
                    p = RolloutSession(env)
                    if idle0:
                        hold(p, idle0, reason="p")
                    for f_p in range(135):
                        st_p = p.state
                        if st_p.samus_x <= 1250:
                            cand = (1 if use_x else 0, p.frame, idle0, pre_l, use_x)
                            if best_direct is None or cand < best_direct:
                                best_direct = cand
                            break
                        if st_p.vertical_direction == 0 and not st_p.facing_left:
                            hold(p, 1, "LEFT", reason="p")
                        elif f_p < pre_l:
                            hold(p, 1, "LEFT", *(("X",) if use_x else ()), reason="p")
                        else:
                            hold(p, 1, "LEFT", "B", *(("X",) if use_x else ()), reason="p")
                if best_direct is not None and not best_direct[4] and best_direct[1] <= 112:
                    break
            if best_direct is not None and not best_direct[4] and best_direct[1] <= 112:
                break
    finally:
        env.em.set_state(snap0)
        env.data.update_ram()

    def _finish_blue_to_door(sess: ControllerSession, use_x_init: bool) -> SuperMetroidState:
        """From x<=420 at blue speed, probe fastest (shot_x, hop_x, jh) directly into open west door."""
        snap_d = env.em.get_state()
        best_d: tuple[int, int, int, int, int] = (999, 999, 380, 115, 4)

        def _run_end(rs: ControllerSession, shot_x: int, hop_x: int, jh: int, limit: int) -> bool:
            hopped = False
            fired = False
            released = not use_x_init
            for f_e in range(limit):
                st_e = rs.state
                if st_e.room_id == ROOM_BOTWOON or st_e.door_transition:
                    return True
                if not hopped and st_e.samus_x <= hop_x and st_e.samus_y > 145 and st_e.vertical_direction == 0:
                    hold(rs, jh, "LEFT", "B", "A", reason=f"{label}_hop_door")
                    hopped = True
                elif not released and st_e.samus_x <= shot_x:
                    hold(rs, 1, "LEFT", "B", reason=f"{label}_release_charge")
                    released = True
                    fired = True
                elif not fired and st_e.samus_x <= shot_x:
                    hold(rs, 1, "LEFT", "B", "X", reason=f"{label}_shoot_door")
                    fired = True
                elif not hopped and st_e.samus_x <= 155 and f_e % 6 == 0:
                    hold(rs, 1, "LEFT", "B", "X", reason=f"{label}_shoot_door2")
                elif hopped and st_e.samus_x <= 115 and st_e.samus_y > 145 and st_e.vertical_direction == 0:
                    hold(rs, 10, "LEFT", "B", "A", reason=f"{label}_hop_fb")
                else:
                    pmp = (not use_x_init or released) and st_e.speed_boosting and st_e.vertical_direction == 0 and st_e.samus_x > 160 and f_e % 2 == 0
                    hold(rs, 1, "LEFT", "B", *(("X",) if not released else ("L",) if pmp else ()), reason=f"{label}_sprint")
            return False

        try:
            for shot_x in (460, 420, 360, 300):
                for hop_x in (100, 105, 115, 125):
                    for jh in (3, 4, 5):
                        env.em.set_state(snap_d)
                        env.data.update_ram()
                        rp = RolloutSession(env)
                        if _run_end(rp, shot_x, hop_x, jh, 95):
                            # Prefer blue spin-jump (sc>=4, pose 25..28) into R168 -> 255f (-55f in R168!).
                            st_r = rp.state
                            bonus = 80 if (st_r.speed_counter >= 4 and st_r.pose in (25, 26, 27, 28)) else (20 if st_r.speed_counter >= 4 else 0)
                            cand = (rp.frame - bonus, rp.frame, shot_x, hop_x, jh)
                            if cand < best_d:
                                best_d = cand
        finally:
            env.em.set_state(snap_d)
            env.data.update_ram()
        _, _, sx_w, hx_w, jh_w = best_d
        if _run_end(sess, sx_w, hx_w, jh_w, 220):
            return wait_ordinary_room(sess, ROOM_BOTWOON, settle_frames=320, label=label)
        raise TimeoutError(f"{label}: blue sprint failed to reach Botwoon: {sess.state}")

    if best_direct is not None:
        _, _, idle0, pre_l, use_x = best_direct
        if idle0:
            hold(session, idle0, reason=f"{label}_idle0")
        use_pmp = False
        pmp_checked = False
        pmp_f = 0
        for f in range(280):
            st = session.state
            if st.room_id == ROOM_BOTWOON or st.door_transition:
                return wait_ordinary_room(session, ROOM_BOTWOON, settle_frames=320, label=label)
            if st.samus_x <= 485:
                return _finish_blue_to_door(session, use_x)
            if not pmp_checked and (not use_x) and st.speed_boosting:
                pmp_checked = True
                snap_p = env.em.get_state()
                rp = RolloutSession(env)
                for fp in range(150):
                    stp = rp.state
                    if stp.samus_x <= 485 and stp.speed_counter >= 4:
                        use_pmp = True
                        break
                    if not stp.speed_boosting:
                        break
                    hold(rp, 1, "LEFT", "B", *(("L",) if stp.vertical_direction == 0 and fp % 2 == 0 else ()), reason="p")
                env.em.set_state(snap_p)
                env.data.update_ram()
            if st.vertical_direction == 0 and not st.facing_left:
                hold(session, 1, "LEFT", reason=f"{label}_turn")
            elif f < pre_l:
                hold(session, 1, "LEFT", *(("X",) if use_x else ()), reason=f"{label}_align")
            else:
                pmp = use_pmp and st.speed_boosting and st.vertical_direction == 0 and pmp_f % 2 == 0
                if pmp_checked:
                    pmp_f += 1
                hold(session, 1, "LEFT", "B", *(("X",) if use_x else ("L",) if pmp else ()), reason=f"{label}_sprint")
        raise TimeoutError(f"{label}: direct blue sprint failed to reach x<=425: {session.state}")

    # Fallback: short-charge search from live standing/braked entry (handles idle-offset entries).
    for _ in range(30):
        if session.state.vertical_direction == 0:
            break
        hold(session, 1, reason=f"{label}_land")
    snap = env.em.get_state()
    best: tuple[int, int, int, bool] | None = None
    turn_opts = (0,) if session.state.facing_left else (4, 6)
    try:
        for stutter in (False, True):
            plan = short_charge_plan(direction="LEFT", stutter=stutter)
            for turn in turn_opts:
                for brake in range(0, 20):
                    env.em.set_state(snap)
                    env.data.update_ram()
                    p = RolloutSession(env)
                    if turn:
                        hold(p, turn, "LEFT", reason="p")
                    if brake:
                        hold(p, brake, reason="p")
                    for names in plan:
                        hold(p, 1, *names, reason="p")
                    for extra in range(1, 91):
                        hold(p, 1, "LEFT", "B", reason="p")
                        if p.state.samus_x <= 1250:
                            cand = (turn + brake + len(plan) + extra, turn, brake, stutter)
                            if best is None or cand < best:
                                best = cand
                            break
    finally:
        env.em.set_state(snap)
        env.data.update_ram()
    if best is None:
        raise TimeoutError(f"{label}: no short-charge phase cleared speed blocks: {session.state}")
    _, turn, brake, stutter = best
    if turn:
        hold(session, turn, "LEFT", reason=f"{label}_face_l")
    if brake:
        hold(session, brake, reason=f"{label}_brake")
    for names in short_charge_plan(direction="LEFT", stutter=stutter):
        hold(session, 1, *names, reason=f"{label}_sc")
    for f in range(420):
        st = session.state
        if st.room_id == ROOM_BOTWOON or st.door_transition:
            return wait_ordinary_room(session, ROOM_BOTWOON, settle_frames=320, label=label)
        if st.samus_x <= 425 and st.speed_counter >= 4:
            return _finish_blue_to_door(session, True)
        if st.samus_x <= 115 and st.samus_y > 145 and st.vertical_direction == 0:
            hold(session, 4, "LEFT", "B", "A", reason=f"{label}_hop_door")
        else:
            shoot = (st.samus_x > 420) or (160 <= st.samus_x <= 320 and f % 6 == 0)
            hold(session, 1, "LEFT", "B", *(("X",) if shoot else ()), reason=f"{label}_sprint")
    raise TimeoutError(f"{label}: failed to reach Botwoon room: {session.state}")


def play_prkd_botwoon_room_return(session: ControllerSession) -> SuperMetroidState:
    """PRKD Row 168 (0xD95E -> 0xD617): fast probed west sprint across Botwoon's room to Botwoon Hallway."""
    from super_metroid.routes.skills.race import RolloutSession

    label = "prkd_botwoon_room_return"
    require_room(session, ROOM_BOTWOON, label)
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_beam")

    def _run(sess: ControllerSession, pump: bool, hop_x: int, jh: int, j1_x: int, j1_h: int, limit: int) -> bool:
        j1_done = j1_x <= 0
        hopped = False
        fired = False
        for f in range(limit):
            st = sess.state
            if st.room_id == ROOM_BOTWOON_HALLWAY or st.door_transition:
                return True
            if st.vertical_direction == 0 and not st.facing_left:
                hold(sess, 1, "LEFT", reason=f"{label}_turn")
            elif not j1_done and st.samus_x <= j1_x and st.vertical_direction == 0:
                hold(sess, j1_h, "LEFT", "B", "A", reason=f"{label}_jump_stairs")
                j1_done = True
            elif st.samus_x <= hop_x and st.samus_y > 145 and st.vertical_direction == 0:
                hold(sess, jh if not hopped else 12, "LEFT", "B", "A", reason=f"{label}_hop_west")
                hopped = True
            elif not fired and st.samus_x <= 340 and st.samus_y <= 160:
                hold(sess, 1, "LEFT", "B", "X", reason=f"{label}_shoot_early")
                fired = True
            elif st.samus_x <= 180 and f % 6 == 0:
                hold(sess, 1, "LEFT", "B", "X", reason=f"{label}_shoot_door")
            else:
                hold(sess, 1, "LEFT", "B", *(("L",) if (pump and f % 2 == 0) else ()), reason=f"{label}_sprint")
        return False

    env = session.env
    snap = env.em.get_state()
    best: tuple[int, int, bool, int, int, int, int] = (999, 999, False, 100, 8, 0, 0)
    # Probe both straight blue-sprint (j1_x=0, ~85f if sc>=4) and 2-jump stair-clear (~134f grounded exit!).
    cands = [
        (pump, hx, jh, 0, 0) for pump in (True, False) for hx in (80, 90, 95, 105) for jh in (4, 6, 8, 10)
    ] + [
        (True, hx, jh, j1x, j1h) for j1x in (460, 452) for j1h in (16, 18) for hx in (165, 150) for jh in (14, 16)
    ]
    try:
        for pump, hop_x, jh, j1_x, j1_h in cands:
            env.em.set_state(snap)
            env.data.update_ram()
            p = RolloutSession(env)
            if _run(p, pump, hop_x, jh, j1_x, j1_h, min(200, best[1] + 15)):
                # Prefer grounded exit (vd==0 saves ~30f in R169 drop_c44!).
                sc = p.frame - (18 if p.state.vertical_direction == 0 else 0)
                cand = (sc, p.frame, pump, hop_x, jh, j1_x, j1_h)
                if cand < best:
                    best = cand
    finally:
        env.em.set_state(snap)
        env.data.update_ram()

    _, _, pump, hop_x, jh, j1_x, j1_h = best
    if _run(session, pump, hop_x, jh, j1_x, j1_h, 360):
        return wait_ordinary_room(session, ROOM_BOTWOON_HALLWAY, settle_frames=320, label=label)
    raise TimeoutError(f"{label}: failed to reach Botwoon Hallway: {session.state}")


def play_prkd_botwoon_hallway_return(session: ControllerSession) -> SuperMetroidState:
    """PRKD Row 169 (0xD617 -> 0xD5A7): break c48, drop c44..47 crumble, Speed Boost through c15, exit floor hatch."""
    label = "prkd_botwoon_hallway_return"
    require_room(session, ROOM_BOTWOON_HALLWAY, label)
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_beam")
    # 1. Beam-hop over c54..57 pit, shoot c48 shot blocks, and drop through r10 c44..47 crumble blocks to (728, 203).
    ch_w = with_pumps(_WEST_CLIMB)
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=ROOM_BOTWOON_HALLWAY, guide=((st.samus_x, st.samus_y), (890, 136), (800, 139), (736, 139), (736, 203)),
            chords=ch_w, goal_x=(720, 760), goal_y=(185, 212), goal_grounded=True,
            chunk=2, width=220, per_cell=30, tube=100.0, max_frames=190, no_damage=True, smooth=True,
        ),
        label=f"{label}_drop_c44",
    )
    # 2. Sprint west from c44 (x~736) through c36/c25 shot blocks and c15 speed blocks (retry from x>=720 if bonked)!
    for attempt in range(2):
        for f in range(200):
            st = session.state
            if st.samus_x <= 225:
                break
            if attempt == 0 and f > 120 and st.samus_x <= 275 and st.speed_counter == 0:
                break
            hold(session, 1, "LEFT", "B", *(("X",) if f % 6 == 2 else ()), reason=f"{label}_boost_west")
        if session.state.samus_x <= 225:
            break
        for _ in range(140):
            if session.state.samus_x >= 728 and session.state.vertical_direction == 0:
                break
            hold(session, 1, "RIGHT", "B", reason=f"{label}_boost_reset")
    else:
        raise TimeoutError(f"{label}: failed to break c15 speed blocks: {session.state}")
    # 3. Cross over c10, shoot floor hatch r13 c6..9 (BHHH), and drop straight into Aqueduct (0xD5A7)!
    st = session.state
    hatch_spec = BeamSpec(
        room=ROOM_BOTWOON_HALLWAY, guide=((st.samus_x, st.samus_y), (200, 140), (120, 135), (108, 203)),
        chords=ch_w + ("U", "U+X", "U+A+X", "D", "D+X", "L+D", "L+D+X"),
        goal="door", goal_x=(96, 159), goal_y=(185, 230),
        chunk=2, width=260, per_cell=35, tube=130.0, max_frames=170,
        watch=((0x10002 + 2 * (10 * 64 + 11), 0x1000), (0x10002 + 2 * (8 * 64 + 10), 0x1000), (0x10002 + 2 * (13 * 64 + 6), 0x1000)),
        reward=((0x10002 + 2 * (10 * 64 + 11), 0x1000, 0, 100.0), (0x10002 + 2 * (8 * 64 + 10), 0x1000, 0, 120.0), (0x10002 + 2 * (13 * 64 + 6), 0x1000, 0, 150.0)),
        no_damage=True, smooth=True,
    )
    try:
        return play_door_leg(
            session, (hatch_spec,), ROOM_AQUEDUCT, label=label, settle_frames=320,
            exit_bonus=lambda s: (80.0 if s.samus_x <= 105 else (30.0 if s.samus_x <= 112 else 0.0))
            + (15.0 if s.facing_left else 0.0),
        )
    except TimeoutError:
        st = session.state
        play_beam(
            session,
            BeamSpec(
                room=ROOM_BOTWOON_HALLWAY, guide=((st.samus_x, st.samus_y), (200, 140), (132, 135)),
                chords=_WEST_CLIMB + ("U", "U+X", "U+A+X"), goal_x=(105, 152), goal_y=(90, 185),
                chunk=3, width=260, per_cell=35, tube=120.0, max_frames=240,
                watch=((0x10002 + 2 * (10 * 64 + 11), 0x1000), (0x10002 + 2 * (8 * 64 + 10), 0x1000)),
                reward=((0x10002 + 2 * (10 * 64 + 11), 0x1000, 0, 100.0), (0x10002 + 2 * (8 * 64 + 10), 0x1000, 0, 120.0)),
                no_damage=True, smooth=True,
            ),
            label=f"{label}_over_c10",
        )
        for f in range(180):
            st = session.state
            if st.room_id == ROOM_AQUEDUCT or st.door_transition:
                return wait_ordinary_room(session, ROOM_AQUEDUCT, settle_frames=320, label=label)
            if st.samus_x > 142:
                hold(session, 1, "LEFT", reason=f"{label}_hl")
            elif st.samus_x < 114:
                hold(session, 1, "RIGHT", reason=f"{label}_hr")
            elif read_room_tile_type(session.env, 13, 6) == 0:
                hold(session, 1, "DOWN", reason=f"{label}_drop")
            elif st.vertical_direction == 0:
                hold(session, 10, "A", reason=f"{label}_hop_h")
            else:
                hold(session, 1, "DOWN", *(("X",) if f % 4 == 0 else ()), reason=f"{label}_shoot_h")
        raise TimeoutError(f"{label}: failed to drop into Aqueduct: {session.state}")


def play_prkd_aqueduct_return(session: ControllerSession) -> SuperMetroidState:
    """PRKD Row 170 (0xD5A7 -> 0xD1A3): spin-out of c6, early bomb, high-jump fast-fall, early L+X door open."""
    from super_metroid.routes.controller_common import is_morph
    from super_metroid.routes.skills.race import RolloutSession

    label = "prkd_aqueduct_return"
    require_room(session, ROOM_AQUEDUCT, label)
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_beam")

    # 1. Reach r7 c3 (x<=63, y<=112) morphed as fast as possible and lay a bomb.
    if session.state.samus_y > 110 or session.state.vertical_direction != 0:
        for _ in range(36):
            if session.state.vertical_direction == 0:
                break
            hold(session, 1, "RIGHT", reason=f"{label}_land_c6")
    if session.state.samus_x >= 98:
        hold(session, 1, "LEFT", "B", reason=f"{label}_run_c6")
        hold(session, 14 if session.state.samus_y > 115 else 8, "LEFT", "B", "A", reason=f"{label}_spin_c6")
    d_step = 0
    for _ in range(75):
        st = session.state
        if is_morph(st.pose) and st.samus_x <= 63 and st.samus_y <= 112:
            break
        if st.vertical_direction == 0 and st.samus_y > 115:
            hold(session, 1, "LEFT", "B", reason=f"{label}_re_c6")
            hold(session, 14, "LEFT", "B", "A", reason=f"{label}_re_spin")
            continue
        if is_morph(st.pose):
            hold(session, 1, "LEFT", "B", reason=f"{label}_roll_c3")
        elif st.samus_x <= 98 and st.samus_y <= 110:
            if st.pose in (25, 26):
                hold(session, 1, "LEFT", "DOWN", reason=f"{label}_unspin")
            elif st.pose in (55, 56):
                hold(session, 1, "LEFT", "B", reason=f"{label}_morphing")
            elif st.vertical_direction == 0:
                hold(session, 1, *(("DOWN",) if d_step % 2 == 0 else ()), reason=f"{label}_gmorph")
                d_step += 1
            else:
                hold(session, 1, "LEFT", *(("DOWN",) if d_step % 2 == 0 else ("B",)), reason=f"{label}_amorph")
                d_step += 1
        else:
            hold(session, 1, "LEFT", "B", reason=f"{label}_to_r7")
    hold(session, 1, "X", reason=f"{label}_bomb")

    def _run_post_bomb(sess: ControllerSession, jf: int, jh2: int, sx_wait: int, lim: int = 240) -> bool:
        fb = 0
        for f in range(lim):
            st = sess.state
            if st.room_id == ROOM_CRAB_SHAFT or st.door_transition:
                return True
            broke = read_room_tile_type(sess.env, 7, 3) == 0 or read_room_tile_type(sess.env, 7, 2) == 0
            if not broke:
                if f - fb > 75 and st.samus_y <= 112:
                    if not is_morph(st.pose):
                        hold(sess, 1, *(("DOWN",) if f % 2 == 0 else ()), reason=f"{label}_remorph")
                    else:
                        hold(sess, 1, "X", reason=f"{label}_rebomb")
                        fb = f
                elif is_morph(st.pose) or st.pose in (39, 40, 55, 56, 61, 62):
                    hold(sess, 1, *(("UP",) if f % 2 == 0 else ()), reason=f"{label}_unmorph")
                elif jf <= f < jf + jh2:
                    hold(sess, 1, "A", *(("LEFT",) if st.samus_x > 54 else ("RIGHT",) if st.samus_x < 46 else ()), reason=f"{label}_prejump")
                elif f >= jf + jh2:
                    hold(sess, 1, *(("LEFT",) if st.samus_x > 54 else ("RIGHT",) if st.samus_x < 46 else ()), reason=f"{label}_fall_r7")
                elif st.samus_x > sx_wait + 1:
                    hold(sess, 1, "LEFT", "B", reason=f"{label}_wl")
                elif st.samus_x < sx_wait - 1:
                    hold(sess, 1, "RIGHT", "B", reason=f"{label}_wr")
                else:
                    hold(sess, 1, reason=f"{label}_w")
            else:
                if is_morph(st.pose) or st.pose in (39, 40, 55, 56, 61, 62):
                    hold(sess, 1, "RIGHT", "B", *(("UP",) if f % 2 == 0 else ()), reason=f"{label}_unmorph2")
                elif st.samus_y < 140:
                    hold(sess, 1, *(("LEFT",) if st.samus_x > 55 else ("RIGHT",) if st.samus_x < 46 else ()), reason=f"{label}_hole")
                elif st.samus_y < 214:
                    if st.samus_x < 121:
                        hold(sess, 1, "RIGHT", "B", *(("L",) if f % 2 == 0 and st.vertical_direction == 0 else ()), reason=f"{label}_r14")
                    elif st.samus_x > 132:
                        hold(sess, 1, "LEFT", "B", reason=f"{label}_l14")
                    else:
                        hold(sess, 1, reason=f"{label}_w14")
                elif st.samus_y < 262:
                    if st.samus_x < 120:
                        hold(sess, 1, "RIGHT", "B", reason=f"{label}_r17")
                    elif st.samus_x > 126:
                        hold(sess, 1, "LEFT", "B", reason=f"{label}_l17")
                    else:
                        hold(sess, 1, reason=f"{label}_w17")
                else:
                    cap = read_room_tile_type(sess.env, 22, 1) == 0xC
                    if cap and 268 <= st.samus_y < 322:
                        hold(sess, 1, "LEFT", "B", "L", *(("X",) if f % 4 == 1 else ()), reason=f"{label}_sh_diag")
                    elif cap and st.samus_y >= 345:
                        hold(sess, 1, "LEFT", "B", *(("X",) if f % 4 == 1 else ()), reason=f"{label}_sh_door")
                    else:
                        hold(sess, 1, "LEFT", "B", *(("L",) if f % 2 == 0 and st.vertical_direction == 0 else ()), reason=f"{label}_west_door")
        return False

    env = session.env
    snap_b = env.em.get_state()
    best: tuple[int, int, int, int, int] | None = None
    try:
        for jf, jh2, sx_w in ((34, 6, 42), (32, 8, 42), (36, 6, 42), (34, 8, 44), (30, 10, 42), (38, 6, 40), (99, 0, 52)):
            cap_f = (best[1] + 12) if best is not None else 245
            env.em.set_state(snap_b)
            env.data.update_ram()
            p = RolloutSession(env)
            if _run_post_bomb(p, jf, jh2, sx_w, lim=cap_f):
                st_p = p.state
                bonus = 20 if (st_p.vertical_direction == 0 and st_p.facing_left and st_p.velocity_x >= 1) else (10 if st_p.vertical_direction == 0 else 0)
                cand = (p.frame - bonus, p.frame, jf, jh2, sx_w)
                if best is None or cand < best:
                    best = cand
    finally:
        env.em.set_state(snap_b)
        env.data.update_ram()
    if best is not None:
        _, _, jf_w, jh2_w, sx_w = best
        if _run_post_bomb(session, jf_w, jh2_w, sx_w, lim=280):
            return wait_ordinary_room(session, ROOM_CRAB_SHAFT, settle_frames=320, label=label)
    if _run_post_bomb(session, 99, 0, 52, lim=360):
        return wait_ordinary_room(session, ROOM_CRAB_SHAFT, settle_frames=320, label=f"{label}_fb")
    raise TimeoutError(f"{label}: failed to reach Crab Shaft: {session.state}")


def play_prkd_crab_shaft_return(session: ControllerSession) -> SuperMetroidState:
    """PRKD Row 171 (0xD1A3 -> 0xD0B9): short-charge on r60 floor, climb c7..8 keeping shinespark for Mt. Everest!"""
    from super_metroid.routes.skills.race import RolloutSession
    from super_metroid.routes.skills.shinespark_plans import short_charge_plan

    label = "prkd_crab_shaft_return"
    require_room(session, ROOM_CRAB_SHAFT, label)
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_beam")

    # Fast path (when E >= 88 so Mt. Everest can use the 430f horizontal shinespark into r12 c40!):
    # Drop onto r60 flat floor (x<=380, y>=935), short-charge LEFT to store sp=179 under c7, climb grounded to r47
    # (y=731) without firing spark, shoot r42 BH grounded, and exit west door grounded with sp>=40!
    if session.state.health >= 88:
        env = session.env
        snap_entry = env.em.get_state()
        for f in range(70):
            st = session.state
            if st.samus_x <= 405 and st.samus_y >= 935 and st.vertical_direction == 0:
                break
            hold(session, 1, "LEFT", "B", *(("X",) if f % 9 == 2 else ()), reason=f"{label}_to_r60")
        # Probe fastest short-charge (stutter=False lands right under c7!)
        snap_fl = env.em.get_state()
        best_sc: tuple[int, int, bool] | None = None
        try:
            for stutter in (False, True):
                for w in range(0, 14):
                    env.em.set_state(snap_fl)
                    env.data.update_ram()
                    p = RolloutSession(env)
                    if not p.state.facing_left:
                        hold(p, 1, "LEFT", reason="p")
                    if w:
                        hold(p, w, reason="p")
                    for names in short_charge_plan(direction="LEFT", stutter=stutter, store_on_last=True):
                        hold(p, 1, *names, reason="p")
                    if p.state.shinespark_timer > 0 and 88 <= p.state.samus_x <= 215:
                        cand = (p.frame, w, stutter)
                        if best_sc is None or cand < best_sc:
                            best_sc = cand
                        break
                if best_sc is not None:
                    break
        finally:
            env.em.set_state(snap_fl)
            env.data.update_ram()
        if best_sc is not None:
            _, w_sc, st_sc = best_sc
            try:
                if not session.state.facing_left:
                    hold(session, 1, "LEFT", reason=f"{label}_face_l")
                if w_sc:
                    hold(session, w_sc, reason=f"{label}_sc_w")
                for names in short_charge_plan(direction="LEFT", stutter=st_sc, store_on_last=True):
                    hold(session, 1, *names, reason=f"{label}_sc60")
                hold(session, 1, "UP", reason=f"{label}_stand")
                sp_need = tuple((0x0A68, 20, k) for k in range(2, 9))
                ch_climb = with_pumps(("-", "L", "R", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B"))
                st = session.state
                play_beam(
                    session,
                    BeamSpec(
                        room=ROOM_CRAB_SHAFT, guide=((st.samus_x, st.samus_y), (120, 860), (136, 760), (120, 731)),
                        chords=ch_climb, goal="region", goal_x=(112, 134), goal_y=(722, 740), goal_grounded=True,
                        chunk=2, width=200, per_cell=35, tube=90.0, max_frames=95,
                        watch=((0x0A1C, 198),), reward=((0x0A1C, 198, 1, -3000.0),),
                        max_drop=64, miss_cost=25.0, footing_quota=0.25, no_damage=True, smooth=True,
                    ),
                    label=f"{label}_r47",
                )
                hold(session, 1, "UP", reason=f"{label}_aim_u")
                hold(session, 1, "UP", "X", reason=f"{label}_shoot_r42")
                st = session.state
                spec_sp = BeamSpec(
                    room=ROOM_CRAB_SHAFT, guide=((st.samus_x, st.samus_y), (128, 651), (12, 651)),
                    chords=with_pumps(("-", "L", "R", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B", "L+X", "L+B+X", "L+A+B+X")),
                    goal="door", goal_x=(0, 38), goal_y=(600, 690), goal_grounded=True,
                    chunk=2, width=240, per_cell=35, tube=110.0, max_frames=95,
                    watch=((0x0A1C, 198),), reward=((0x0A1C, 198, 1, -3000.0),), need=sp_need,
                    max_drop=64, miss_cost=25.0, footing_quota=0.25, no_damage=True, smooth=True,
                )
                return play_door_leg(
                    session, (spec_sp,), ROOM_EVEREST, label=f"{label}_sp", settle_frames=320,
                    exit_bonus=lambda s: (300.0 if s.shinespark_timer >= 40 else -500.0)
                    + (100.0 if (s.vertical_direction == 0 and s.facing_left) else 0.0),
                )
            except (RuntimeError, TimeoutError) as exc:
                print(f"[{label}] spark-carry failed ({exc}); falling back to standard climb", flush=True)

    # Low-HP top-up (when E < 55, e.g. after Blue Suit Colosseum spark): R172 Mt. Everest's
    # diagonal spark needs E >= 45 (safely >= 55). Shoot the r54 Sciser while running west
    # (probing shot phase via read-only save/restore for a +20E drop) and hop to scoop it (~35f).
    if session.state.health < 70:
        from super_metroid.routes.skills.beam import live_drops

        env = session.env
        snap_sc = env.em.get_state()
        best_sh: int | None = None
        try:
            for sh0 in range(0, 20):
                env.em.set_state(snap_sc)
                env.data.update_ram()
                p = RolloutSession(env)
                for f_p in range(95):
                    sh = f_p >= sh0 and ((f_p - sh0) % 5 == 0)
                    hold(p, 1, "LEFT", "B", "R", *(("X",) if sh else ()), reason="p")
                    if any(k == 0 for k, _, _ in live_drops(env.get_ram(), include_enemy_drops=True)):
                        best_sh = sh0
                        break
                if best_sh is not None:
                    break
        finally:
            env.em.set_state(snap_sc)
            env.data.update_ram()
        if best_sh is not None:
            e_start = session.state.health
            for f in range(95):
                sh = f >= best_sh and ((f - best_sh) % 5 == 0)
                hold(session, 1, "LEFT", "B", "R", *(("X",) if sh else ()), reason=f"{label}_sciser_kill")
                if any(k == 0 for k, _, _ in live_drops(env.get_ram(), include_enemy_drops=True)):
                    break
            for _ in range(90):
                st = session.state
                if st.health >= max(65, e_start + 15):
                    break
                edrops = [(dx, dy) for k, dx, dy in live_drops(env.get_ram(), include_enemy_drops=True) if k == 0]
                if not edrops:
                    break
                dx, dy = edrops[0]
                btns: list[str] = []
                if st.samus_x < dx - 4:
                    btns.extend(("RIGHT", "B"))
                elif st.samus_x > dx + 4:
                    btns.extend(("LEFT", "B"))
                if abs(st.samus_x - dx) < 42 and st.samus_y > dy:
                    btns.append("A")
                hold(session, 1, *btns, reason=f"{label}_sciser_grab")

    # Standard fallback: run west along bottom corridor to x<=200, then beam climb up c7..8.
    for f in range(180):
        st = session.state
        if st.samus_x <= 200 and st.vertical_direction == 0:
            break
        hold(session, 1, "LEFT", "B", *(("X",) if f % 7 == 2 else ()), reason=f"{label}_west")
    st = session.state
    spec = BeamSpec(
        room=ROOM_CRAB_SHAFT, guide=((st.samus_x, st.samus_y), (120, 860), (136, 760), (128, 651), (12, 651)),
        chords=with_pumps(_WEST_CLIMB + ("U", "U+X", "U+A+X", "D", "D+A", "L+D", "R+D")),
        goal="door", goal_x=(0, 38), goal_y=(600, 690), chunk=2, width=280, per_cell=40, tube=115.0, max_frames=360,
        watch=((0x10002 + 2 * (42 * 32 + 7), 0x1000),), reward=((0x10002 + 2 * (42 * 32 + 7), 0x1000, 0, 140.0),),
        max_drop=64, miss_cost=30.0, footing_quota=0.25, no_damage=True, smooth=True,
    )
    return play_door_leg(
        session, (spec,), ROOM_EVEREST, label=label, settle_frames=320,
        exit_bonus=lambda s: 30.0 if (s.vertical_direction == 0 and s.facing_left and s.momentum_x >= 1) else 0.0,
    )


# A shinespark drains 1 energy a frame and ends at 29. The r24 -> r12 diagonal spark
# spent 23 (E 72 -> 49 from a 102 entry), so it needs about 52; the Sciser farm only
# runs below 55 (the v2 farm aimed at 65).
_SPARK_END_ENERGY = 29
_DIAG_SPARK_ENERGY = 45
_DROP_HEADER = 0xF345  # enemy-drop projectile; its slot list says what it is


def _u16(session: ControllerSession, addr: int) -> int:
    ram = session.env.get_ram()
    return int(ram[addr]) | (int(ram[addr + 1]) << 8)


def _drop_xy(session: ControllerSession) -> list[tuple[int, int]]:
    return [
        (_u16(session, 0x1A4B + 2 * j), _u16(session, 0x1A93 + 2 * j))
        for j in range(18)
        if _u16(session, 0x1997 + 2 * j) == _DROP_HEADER
    ]


def _everest_r29_fast_spark(session: ControllerSession, label: str, f0: int) -> SuperMetroidState | None:
    """Fast Mt. Everest line (~665f vs 1,081f): drop to r29, leftward short-charge + UP-LEFT spark to Red Fish.

    Returns settled Red Fish state on success, or None after restoring nothing (caller only invokes
    when E >= _DIAG_SPARK_ENERGY; uses save/restore lookahead before committing the spark).
    """
    from super_metroid.routes.skills.race import RolloutSession
    from super_metroid.routes.skills.shinespark_plans import short_charge_plan

    env = session.env
    snap_entry = env.em.get_state()
    _SPARK_POSES = frozenset(range(199, 209))

    # 1. Probe drop (handles crouched/morphed or airborne entry; tests unspin0/sw_y) + leftward short-charge on r29..27.
    from super_metroid.routes.controller_common import is_morph

    def _run_drop(sess: ControllerSession, unspin0: bool, sw_y: int) -> bool:
        for _ in range(8):
            if not is_morph(sess.state.pose) and sess.state.pose not in (39, 40):
                break
            hold(sess, 1, "UP", reason=f"{label}_stand0")
        if unspin0 and sess.state.vertical_direction != 0:
            hold(sess, 1, "LEFT", "X", reason=f"{label}_unspin0")
        for _ in range(130):
            st = sess.state
            if st.samus_y >= 400 and st.vertical_direction == 0:
                return True
            if st.samus_y < 165 and st.vertical_direction == 0 and not st.facing_left:
                hold(sess, 1, "LEFT", reason=f"{label}_turn")
            elif st.samus_y >= 390:
                hold(sess, 1, "LEFT", reason=f"{label}_preturn")
            else:
                hold(sess, 1, *(["LEFT", "B"] if st.samus_y < sw_y else ["RIGHT", "B"]), reason=f"{label}_drop29")
        return False

    from retro_harness.actions import buttons as _btns
    from super_metroid.ram import parse_env_state

    b_lba, b_lb, b_x, b_ra = _btns("LEFT", "B", "A"), _btns("LEFT", "B"), _btns("X"), _btns("R", "A")
    b_ua, b_u, b_ux = _btns("UP", "A"), _btns("UP"), _btns("UP", "X")
    fast_cands = (
        (8, 54), (10, 58), (10, 56), (12, 58), (8, 58), (12, 56), (10, 60),
        (14, 58), (8, 56), (14, 56), (16, 56), (16, 54), (18, 56),
        (20, 56), (22, 62), (22, 64), (24, 64), (24, 66), (20, 60), (20, 62),
        (22, 60), (20, 58), (22, 66), (24, 62), (20, 64), (18, 58),
        (18, 60), (24, 68), (18, 62), (26, 68), (26, 70),
    )
    # When E < 80 (e.g. E=78 after Colosseum triple-boost), prefer 26-28E sparks so R173 arrives >=50E (2 waves!).
    cands = ((20, 56), (16, 56), (18, 56), (14, 56), (16, 54)) + fast_cands if session.state.health < 80 else fast_cands
    # Grounded entry (vd==0, e.g. fast Crab Shaft exit) drops 23f faster and needs earlier sw_y=150/160 for runway.
    drop_opts = (
        ((False, 150), (False, 160), (True, 195), (False, 210))
        if session.state.vertical_direction == 0
        else ((True, 195), (False, 210), (False, 160), (False, 150))
    )

    try:
        drop_cfg: tuple[bool, int] | None = None
        best_sc: tuple[int, int, int, bool] | None = None
        best_sp: tuple[int, int, int, int] | None = None
        for unspin0, sw_y in drop_opts:
            env.em.set_state(snap_entry)
            env.data.update_ram()
            probe = RolloutSession(env)
            if not _run_drop(probe, unspin0, sw_y):
                continue
            cand_snap = env.em.get_state()
            cand_sc: tuple[int, int, int, bool] | None = None
            for stutter in (True, False):
                for wait in range(0, 9):
                    env.em.set_state(cand_snap)
                    env.data.update_ram()
                    p = RolloutSession(env)
                    if not p.state.facing_left:
                        hold(p, 1, "LEFT", reason="p")
                    if wait:
                        hold(p, wait, reason="p")
                    for names in short_charge_plan(direction="LEFT", stutter=stutter, store_on_last=True):
                        hold(p, 1, *names, reason="p")
                    if p.state.shinespark_timer > 0 and p.state.samus_x >= 1225:
                        cand = (p.frame, -p.state.samus_x, wait, stutter)
                        if cand_sc is None or cand < cand_sc:
                            cand_sc = cand
                if cand_sc is not None:
                    break
            if cand_sc is None:
                continue
            _, _, wait_sc, stutter_sc = cand_sc
            env.em.set_state(cand_snap)
            env.data.update_ram()
            p_edge = RolloutSession(env)
            if not p_edge.state.facing_left:
                hold(p_edge, 1, "LEFT", reason="p")
            if wait_sc:
                hold(p_edge, wait_sc, reason="p")
            for names in short_charge_plan(direction="LEFT", stutter=stutter_sc, store_on_last=True):
                hold(p_edge, 1, *names, reason="p")
            for _ in range(45):
                if p_edge.state.samus_x <= 1190:
                    break
                hold(p_edge, 1, "LEFT", "B", reason="p")
            snap_edge = env.em.get_state()
            for jh, coast in cands:
                env.em.set_state(snap_edge)
                env.data.update_ram()
                for _ in range(jh):
                    env.step(b_lba)
                for _ in range(coast):
                    env.step(b_lb)
                env.step(b_x)
                nf = jh + coast + 1
                for k in range(65):
                    env.step(b_ra)
                    nf += 1
                    if k > 18 and parse_env_state(env, mode="nav").pose not in _SPARK_POSES:
                        break
                st_end = parse_env_state(env, mode="nav")
                if st_end.samus_y > 220 or not (540 <= st_end.samus_x <= 740):
                    continue
                for k in range(120):
                    st = parse_env_state(env, mode="nav")
                    if st.room_id == ROOM_RED_FISH or st.door_transition:
                        best_sp = (nf, -st.health, jh, coast)
                        break
                    if st.samus_y > 195:
                        break
                    cap = read_room_tile_type(env, 2, 38)
                    if st.vertical_direction == 0 and st.pose not in _SPARK_POSES and st.samus_y <= 185:
                        act = b_ua if cap in (0, 8) else (b_ux if k % 4 == 0 else b_u)
                    else:
                        a = ["UP"]
                        if st.samus_x < 634:
                            a.append("RIGHT")
                        elif st.samus_x > 646:
                            a.append("LEFT")
                        if cap not in (0, 8) and st.pose not in _SPARK_POSES and k % 4 == 0:
                            a.append("X")
                        elif cap in (0, 8) and st.vertical_direction == 1:
                            a.append("A")
                        act = _btns(*a)
                    env.step(act)
                    nf += 1
                if best_sp is not None:
                    break
            if best_sp is not None:
                drop_cfg = (unspin0, sw_y)
                best_sc = cand_sc
                break
        if drop_cfg is None or best_sc is None or best_sp is None:
            return None
        _, _, wait_sc, stutter_sc = best_sc
    finally:
        env.em.set_state(snap_entry)
        env.data.update_ram()

    # 2. Verified winner found — play it live on `session` with zero loads!
    _, _, jh_w, coast_w = best_sp
    _run_drop(session, *drop_cfg)
    if not session.state.facing_left:
        hold(session, 1, "LEFT", reason=f"{label}_face29")
    if wait_sc:
        hold(session, wait_sc, reason=f"{label}_sc_wait")
    for names in short_charge_plan(direction="LEFT", stutter=stutter_sc, store_on_last=True):
        hold(session, 1, *names, reason=f"{label}_sc29")
    for _ in range(45):
        if session.state.samus_x <= 1190:
            break
        hold(session, 1, "LEFT", "B", reason=f"{label}_to_edge")
    e_sp = session.state.health
    hold(session, jh_w, "LEFT", "B", "A", reason=f"{label}_spin_out")
    hold(session, coast_w, "LEFT", "B", reason=f"{label}_spin_coast")
    hold(session, 1, "X", reason=f"{label}_unspin")
    for k in range(65):
        st = hold(session, 1, "R", "A", reason=f"{label}_diag_ul")
        if k > 18 and st.pose not in _SPARK_POSES:
            break
    for k in range(135):
        st = session.state
        if st.room_id == ROOM_RED_FISH or st.door_transition:
            print(
                f"[{label}] r29 fast spark door@{session.frame - f0}f "
                f"(cost {e_sp - st.health}E -> E={st.health}, jh={jh_w}, coast={coast_w})",
                flush=True,
            )
            return wait_ordinary_room(session, ROOM_RED_FISH, settle_frames=320, label=label)
        cap = read_room_tile_type(env, 2, 38)
        if st.vertical_direction == 0 and st.pose not in _SPARK_POSES and st.samus_y <= 185:
            if cap in (0, 8):
                hold(session, 1, "UP", "A", reason=f"{label}_jump_rf")
            else:
                hold(session, 1, "UP", *(("X",) if k % 4 == 0 else ()), reason=f"{label}_shoot_rf")
        else:
            act = ["UP"]
            if st.samus_x < 634:
                act.append("RIGHT")
            elif st.samus_x > 646:
                act.append("LEFT")
            if cap not in (0, 8) and st.pose not in _SPARK_POSES and k % 4 == 0:
                act.append("X")
            elif cap in (0, 8) and st.vertical_direction == 1:
                act.append("A")
            hold(session, 1, *act, reason=f"{label}_air_rf")
    raise TimeoutError(f"{label}: r29 fast spark missed Red Fish door: {session.state}")


def _everest_crab_hspark(session: ControllerSession, label: str, f0: int) -> SuperMetroidState | None:
    """Fastest Mt. Everest line (~425f, beats WR #2 472f!): carry Crab Shaft spark -> horizontal LEFT spark into r12 c40!

    Requires sp >= 35 and E >= 88 (spends ~58-61E, stopping cleanly at (661, 174) on r12 c40 with E >= 29).
    Uses read-only save/restore lookahead over (hop_x, hop_f, fire_y) before committing any inputs.
    """
    from retro_harness.actions import buttons as _btns
    from super_metroid.ram import parse_env_state

    st0 = session.state
    if st0.shinespark_timer < 35 or st0.health < 88:
        return None
    env = session.env
    snap0 = env.em.get_state()
    _SPARK_POSES = frozenset(range(199, 209))
    b_lb = _btns("LEFT", "B")
    b_lba = _btns("LEFT", "B", "A")
    b_u = _btns("UP")
    b_la = _btns("LEFT", "A")
    b_l = _btns("LEFT")
    b_ux = _btns("UP", "X")
    b_ua = _btns("UP", "A")
    best: tuple[int, int, int, int, int, int] | None = None
    # hx=1475 hf=4 (433f at E=93) and hx=1475 hf=2 (430f at E=108) hit in ~5-10s; hf=8/6 cover lower-E/shifted entries!
    h_xs = (1475, 1468, 1465, 1462, 1458)
    h_fs = (4, 2, 8, 6) if st0.health <= 96 else (2, 4, 6, 8)
    try:
        for hop_x in h_xs:
            for hop_f in h_fs:
                for fire_y in (167, 168, 169, 170, 171):
                    env.em.set_state(snap0)
                    env.data.update_ram()
                    nf = 0
                    hopped = False
                    for _ in range(65):
                        st = parse_env_state(env, mode="nav")
                        if hopped and st.samus_y >= fire_y:
                            break
                        if not hopped and st.samus_x <= hop_x and st.vertical_direction == 0:
                            for _ in range(hop_f):
                                env.step(b_lba)
                                nf += 1
                            hopped = True
                        else:
                            env.step(b_lb)
                            nf += 1
                    st_f = parse_env_state(env, mode="nav")
                    if not hopped or st_f.shinespark_timer < 3 or st_f.pose not in (25, 26, 27, 28, 129, 130, 131, 132):
                        continue
                    env.step(b_u)
                    nf += 1
                    for k in range(180):
                        env.step(b_la)
                        nf += 1
                        st = parse_env_state(env, mode="nav")
                        if k > 25 and st.pose not in _SPARK_POSES:
                            break
                    ste = parse_env_state(env, mode="nav")
                    if not (618 <= ste.samus_x <= 666 and ste.samus_y <= 173 and ste.health >= 29):
                        continue
                    # Verify full door entry from r12!
                    snap_r12 = env.em.get_state()
                    for wcap in (16, 20, 24):
                        env.em.set_state(snap_r12)
                        env.data.update_ram()
                        ff = nf
                        for _ in range(22):
                            st_l = parse_env_state(env, mode="nav")
                            if st_l.samus_x <= 648 and st_l.vertical_direction == 0:
                                break
                            env.step(b_l)
                            ff += 1
                        env.step(b_u)
                        env.step(b_u)
                        env.step(b_ux)
                        ff += 3
                        for k in range(95):
                            st = parse_env_state(env, mode="nav")
                            if st.room_id == ROOM_RED_FISH or st.door_transition:
                                cand = (ff, -st.health, hop_x, hop_f, fire_y, wcap)
                                if best is None or cand < best:
                                    best = cand
                                break
                            if st.samus_y > 195:
                                break
                            cap = read_room_tile_type(env, 2, 38)
                            if cap not in (0, 8) and k < wcap and st.vertical_direction == 0:
                                env.step(b_ux if k % 6 == 5 else b_u)
                            elif st.vertical_direction == 0:
                                env.step(b_ua if k % 2 == 0 else b_u)
                            else:
                                a = ["UP", "A"]
                                if st.samus_x < 634:
                                    a.append("RIGHT")
                                elif st.samus_x > 646:
                                    a.append("LEFT")
                                env.step(_btns(*a))
                            ff += 1
                        if best is not None:
                            break
            if best is not None:
                break
    finally:
        env.em.set_state(snap0)
        env.data.update_ram()
    if best is None:
        return None
    _, _, hop_x, hop_f, fire_y, wcap = best
    e_sp = session.state.health
    hopped = False
    for _ in range(65):
        st = session.state
        if hopped and st.samus_y >= fire_y:
            break
        if not hopped and st.samus_x <= hop_x and st.vertical_direction == 0:
            hold(session, hop_f, "LEFT", "B", "A", reason=f"{label}_hop10")
            hopped = True
        else:
            hold(session, 1, "LEFT", "B", reason=f"{label}_to10")
    hold(session, 1, "UP", reason=f"{label}_arm_hsp")
    for k in range(180):
        st = hold(session, 1, "LEFT", "A", reason=f"{label}_hsp")
        if k > 25 and st.pose not in _SPARK_POSES:
            break
    # Step left onto c39..40 (x<=648), shoot UP+X to open r2 cap, then jump straight into Red Fish!
    for _ in range(22):
        if session.state.samus_x <= 648 and session.state.vertical_direction == 0:
            break
        hold(session, 1, "LEFT", reason=f"{label}_step_l")
    hold(session, 2, "UP", reason=f"{label}_aim_u")
    hold(session, 1, "UP", "X", reason=f"{label}_sh_cap")
    for k in range(120):
        st = session.state
        if st.room_id == ROOM_RED_FISH or st.door_transition:
            print(
                f"[{label}] crab hspark door@{session.frame - f0}f "
                f"(cost {e_sp - st.health}E -> E={st.health}, hx={hop_x}, hf={hop_f}, fy={fire_y}, wc={wcap})",
                flush=True,
            )
            return wait_ordinary_room(session, ROOM_RED_FISH, settle_frames=320, label=label)
        cap = read_room_tile_type(env, 2, 38)
        if cap not in (0, 8) and k < wcap and st.vertical_direction == 0:
            hold(session, 1, "UP", *(("X",) if k % 6 == 5 else ()), reason=f"{label}_wcap")
        elif st.vertical_direction == 0:
            hold(session, 1, "UP", *(("A",) if k % 2 == 0 else ()), reason=f"{label}_j_rf")
        else:
            a = ["UP", "A"]
            if st.samus_x < 634:
                a.append("RIGHT")
            elif st.samus_x > 646:
                a.append("LEFT")
            hold(session, 1, *a, reason=f"{label}_air_rf")
    raise TimeoutError(f"{label}: crab hspark missed Red Fish door: {session.state}")


def play_prkd_everest_to_red_fish(session: ControllerSession) -> SuperMetroidState:
    """PRKD Row 172 (0xD0B9 -> 0xD104): Crab-Shaft horizontal spark (~425f) or r29 UP-LEFT spark (~660f) to Red Fish."""
    from super_metroid.ram import parse_env_state
    from retro_harness.actions import buttons as _btns
    from super_metroid.routes.skills.shinespark_plans import short_charge_plan

    label = "prkd_everest_to_red_fish"
    require_room(session, ROOM_EVEREST, label)
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_beam")
    f0 = session.frame

    def stage(name: str) -> None:
        print(f"[{label}] {name}: +{session.frame - f0}f E={session.state.health}", flush=True)

    # 0a. Ultra-fast Crab Shaft carried horizontal shinespark directly onto r12 c40 (~425f, beats WR #2 472f!).
    hsp_out = _everest_crab_hspark(session, label, f0)
    if hsp_out is not None:
        return hsp_out

    # 0b. Fast r29 leftward short-charge + midair UP-LEFT diagonal spark (~665f vs 1,081f).
    if session.state.health >= _DIAG_SPARK_ENERGY:
        fast_out = _everest_r29_fast_spark(session, label, f0)
        if fast_out is not None:
            return fast_out

    # 1. Fallback (when E < 45): climb west chimney to r24, short-charge right, diagonal spark to r12.
    for _ in range(280):
        if session.state.samus_x <= 950 and session.state.samus_y >= 920 and session.state.vertical_direction == 0:
            break
        hold(session, 1, "LEFT", "B", reason=f"{label}_drop")
    st = session.state
    floor = tuple(pt for pt in ((600, 940), (450, 940)) if st.samus_x > pt[0] + 20)
    play_beam(
        session,
        BeamSpec(
            room=ROOM_EVEREST,
            guide=((st.samus_x, st.samus_y),) + floor + ((385, 900), (385, 760), (385, 580), (385, 440), (300, 370), (200, 363)),
            chords=_WEST_CLIMB, goal_x=(120, 260), goal_y=(348, 378), goal_grounded=True,
            chunk=3, width=300, per_cell=35, tube=160.0, max_frames=900,
            max_drop=96, miss_cost=25.0, footing_quota=0.25, no_damage=True, smooth=True,
        ),
        label=f"{label}_to_r24",
    )
    for _ in range(60):
        if session.state.samus_x <= 178:
            break
        hold(session, 1, "LEFT", *(("B",) if session.state.samus_x > 195 else ()), reason=f"{label}_to_l24")
    hold(session, 2, "RIGHT", reason=f"{label}_face_r24")
    hold(session, 10, reason=f"{label}_br24")
    env = session.env
    snap = env.em.get_state()
    best_sc: tuple[int, bool] | None = None
    for stutter in (True, False):
        for w in range(8):
            env.em.set_state(snap)
            for _ in range(w):
                env.step(np.zeros(12, dtype=np.int8))
            for names in short_charge_plan(direction="RIGHT", stutter=stutter):
                env.step(_btns(*names) if names else np.zeros(12, dtype=np.int8))
            if parse_env_state(env).speed_boosting:
                best_sc = (w, stutter)
                break
        if best_sc is not None:
            break
    env.em.set_state(snap)
    if best_sc is None:
        raise RuntimeError(f"{label}: r24 short charge failed from {session.state}")
    w_sc, st_sc = best_sc
    if w_sc:
        hold(session, w_sc, reason=f"{label}_sc_wait")
    for names in short_charge_plan(direction="RIGHT", stutter=st_sc):
        hold(session, 1, *names, reason=f"{label}_sc24")
    hold(session, 1, "DOWN", reason=f"{label}_store")
    hold(session, 4, reason=f"{label}_store_settle")
    for _ in range(12):
        if session.state.pose in (1, 2, 5, 6, 9, 10):
            break
        hold(session, 1, "UP", reason=f"{label}_stand_sp")
    hold(session, 2, reason=f"{label}_stand_settle")
    snap2 = env.em.get_state()
    best_cfg: tuple[int, tuple[str, ...]] | None = None
    _SPARK_POSES = frozenset(range(199, 209))
    for coast in (15, 25, 35, 45, 55, 65):
        for aim_names in (("R", "A"), ("UP", "A")):
            env.em.set_state(snap2)
            for b_act, n_act in ((_btns("RIGHT", "B"), 10), (_btns("RIGHT", "B", "A"), 16), (_btns("RIGHT", "B"), coast), (_btns("X"), 1)):
                for _ in range(n_act):
                    env.step(b_act)
            aim = _btns(*aim_names)
            for k in range(103):
                env.step(aim)
                if k > 24 and parse_env_state(env).pose not in _SPARK_POSES:
                    break
            for _ in range(140):
                st_p = parse_env_state(env)
                if st_p.vertical_direction == 0 and 612 <= st_p.samus_x <= 666 and st_p.samus_y <= 188:
                    best_cfg = (coast, aim_names)
                    break
                env.step(_btns("RIGHT") if st_p.samus_x < 636 else (_btns("LEFT") if st_p.samus_x > 644 else np.zeros(12, dtype=np.int8)))
            if best_cfg is not None:
                break
        if best_cfg is not None:
            break
    env.em.set_state(snap2)
    if best_cfg is None:
        raise RuntimeError(f"{label}: no diagonal spark landed on r12 GG: {session.state}")
    coast, aim_names = best_cfg
    hold(session, 10, "RIGHT", "B", reason=f"{label}_run_off")
    hold(session, 16, "RIGHT", "B", "A", reason=f"{label}_spin_out")
    hold(session, coast, "RIGHT", "B", reason=f"{label}_spin_coast")
    hold(session, 1, "X", reason=f"{label}_unspin")
    for k in range(103):
        st = hold(session, 1, *aim_names, reason=f"{label}_diag_spark")
        if k > 24 and st.pose not in _SPARK_POSES:
            break
    for _ in range(140):
        st = session.state
        if st.vertical_direction == 0 and 612 <= st.samus_x <= 666 and st.samus_y <= 188:
            break
        hold(session, 1, *(("RIGHT",) if st.samus_x < 636 else ("LEFT",) if st.samus_x > 644 else ()), reason=f"{label}_land12")
    hold(session, 2, "UP", reason=f"{label}_aim_up")
    for f in range(45):
        if read_room_tile_type(session.env, 2, 38) == 0:
            break
        hold(session, 1, "UP", *(("X",) if f % 6 == 0 else ()), reason=f"{label}_shoot_rf")
    for k in range(120):
        st = session.state
        if st.room_id == ROOM_RED_FISH or st.door_transition:
            return wait_ordinary_room(session, ROOM_RED_FISH, settle_frames=320, label=label)
        if st.vertical_direction == 0:
            hold(session, 1, "UP", *(("A",) if k % 2 == 0 else ()), reason=f"{label}_jump_rf")
        else:
            hold(session, 1, "UP", "A", *(("RIGHT",) if st.samus_x < 632 else ("LEFT",) if st.samus_x > 648 else ()), reason=f"{label}_enter_rf")
    raise TimeoutError(f"{label}: failed to enter Red Fish Room: {session.state}")


_RED_FISH_PIPE_MIN_SUPERS = 5  # R174 uses 1S, optional banked R175 up to 1S, R181 uses 1S -> R185 gets >= 2-3S
_RED_FISH_PIPE_FALLBACK_SUPERS = 4  # Live R175 uses 0S (1 PB), so S>=4 still skips R178 Gunship
_RED_FISH_PIPE_MIN_ENERGY = 68  # R174..177 take 0E; R178 Gunship skip needs E>=65; R185 Metroid 1 refills Samus!


def _topup_red_fish_pipe(
    session: ControllerSession, label: str, *, need_s: int = _RED_FISH_PIPE_MIN_SUPERS, need_e: int = _RED_FISH_PIPE_MIN_ENERGY,
) -> None:
    """Conditional c=8 respawning 0xF1D3 pipe top-up so R178 Landing Site can skip the 1,100f Gunship."""
    from super_metroid.routes.skills.race import RolloutSession

    st0 = session.state
    skip_min_s = 3 if st0.missiles >= 5 else _RED_FISH_PIPE_FALLBACK_SUPERS
    if st0.super_missiles >= min(need_s, skip_min_s) and st0.health >= need_e:
        return
    # Hop cleanly over the c8 pipe from r6 ledge (x<=202) onto solid west floor (x<=118, y=139) with 0 damage (~49f vs 178f!).
    jumped = False
    for f_tp in range(80):
        st = session.state
        if st.samus_x <= 118 and st.samus_y >= 135 and st.vertical_direction == 0:
            break
        if not jumped and st.samus_x <= 202 and st.vertical_direction == 0:
            hold(session, 7, "LEFT", "B", "A", reason=f"{label}_jump_pipe")
            jumped = True
        elif 148 <= st.samus_x <= 178 and st.vertical_direction == 0 and st.samus_y >= 132:
            hold(session, 7, "LEFT", "B", "A", reason=f"{label}_jump_pipe")
        else:
            hold(session, 1, "LEFT", "B", *(("X",) if f_tp % 5 == 0 else ()), reason=f"{label}_to_pipe")

    def _run_pipe(sess: ControllerSession, shoot_x: int, period: int, limit: int, target_s: int) -> bool:
        for f in range(1, limit + 1):
            st = sess.state
            if st.super_missiles >= target_s and st.health >= need_e:
                return True
            if st.health <= 10:
                return False
            if st.samus_y > 145:
                hold(sess, 8, "LEFT", "A", reason=f"{label}_pipe_out")
                continue
            drops = _drop_xy(sess)
            if drops:
                # Clamp scoop target to x<=125 so Samus collects drops at (136,155) without falling in the pipe.
                tx = min(125, drops[0][0])
                if st.samus_x < tx - 2:
                    hold(sess, 1, "RIGHT", reason=f"{label}_scoop_r")
                elif st.samus_x > tx + 2:
                    hold(sess, 1, "LEFT", reason=f"{label}_scoop_l")
                else:
                    hold(sess, 1, "L", *(("X",) if f % period == 0 else ()), reason=f"{label}_scoop_s")
            elif st.samus_x > shoot_x + 3:
                hold(sess, 1, "LEFT", reason=f"{label}_pos_l")
            elif st.samus_x < shoot_x - 3:
                hold(sess, 1, "RIGHT", reason=f"{label}_pos_r")
            else:
                if not st.facing_right:
                    hold(sess, 1, "RIGHT", reason=f"{label}_face_r")
                else:
                    hold(sess, 1, "L", *(("X",) if f % period == 0 else ()), reason=f"{label}_shoot_bug")
        return sess.state.super_missiles >= target_s and sess.state.health >= need_e

    env = session.env
    snap_scout = env.em.get_state()

    def _u16(ram, addr: int) -> int:
        return int(ram[addr]) | (int(ram[addr + 1]) << 8)

    def _pipe_bugs(ram) -> list[tuple[int, int, int, int]]:
        out = []
        for sl in range(1, 6):
            b = 0x0F78 + sl * 0x40
            if _u16(ram, b) == 0xF1D3 and _u16(ram, b + 12) > 0:
                out.append((sl, _u16(ram, b + 2), _u16(ram, b + 6), _u16(ram, b + 0x26)))
        return out

    def _run_wave_pipe(
        sess: ControllerSession,
        target_s: int,
        max_waves: int = 5,
        plan: list[tuple[int, int, int, int]] | None = None,
        record: list[tuple[int, int, int, int]] | None = None,
    ) -> bool:
        """Wave-level lookahead: kills bugs with zero damage, stops shooting once wave clears, scoops drops."""
        from retro_harness.actions import snes_action
        from super_metroid.ram import parse_state as _parse_state

        b_aim, b_fire, b_r, b_l = snes_action("L"), snes_action("L", "X"), snes_action("RIGHT"), snes_action("LEFT")

        def _drops(ram) -> list[tuple[int, int]]:
            return [(_u16(ram, 0x1A4B + 2 * j), _u16(ram, 0x1A93 + 2 * j)) for j in range(18) if _u16(ram, 0x1997 + 2 * j) == _DROP_HEADER]

        def _bugs_up(ram) -> bool:
            return any(b[1] <= 152 and b[2] <= 178 for b in _pipe_bugs(ram))

        def _sim_wave(delay: int, period: int, shoot_x: int, flen: int, s0: int, e0: int, ns: int, ne: int) -> tuple[int, int, bool]:
            nf = 0
            for _ in range(16):
                st = _parse_state(env.get_ram())
                if st.health < e0:
                    return (-99_999, nf, False)
                if st.samus_x > shoot_x + 1:
                    env.step(b_l)
                elif st.samus_x < shoot_x - 1 or not st.facing_right:
                    env.step(b_r)
                else:
                    break
                nf += 1
            no_bug = 0
            for f in range(delay + flen):
                ram = env.get_ram()
                st = _parse_state(ram)
                if st.health < e0:
                    return (-99_999, nf, False)
                if st.super_missiles >= target_s and st.health >= need_e:
                    return (100_000 - nf * 10, nf, True)
                if f >= delay + 12 and not _bugs_up(ram):
                    no_bug += 1
                    if no_bug >= 2:
                        break
                else:
                    no_bug = 0
                env.step(b_fire if (f >= delay and (f - delay) % period == 0) else b_aim)
                nf += 1
            no_drop = 0
            for f in range(32):
                ram = env.get_ram()
                st = _parse_state(ram)
                if st.health < e0:
                    return (-99_999, nf, False)
                if st.super_missiles >= target_s and st.health >= need_e:
                    return (100_000 - nf * 10, nf, True)
                dr = _drops(ram)
                if not dr:
                    no_drop += 1
                    if no_drop >= 3:
                        break
                    env.step(b_aim)
                else:
                    no_drop = 0
                    tx = min(124, dr[0][0])
                    env.step(b_r if st.samus_x < tx - 1 else (b_l if st.samus_x > tx + 1 else (b_fire if f % period == 0 else b_aim)))
                nf += 1
            st_e = _parse_state(env.get_ram())
            ds, de = st_e.super_missiles - s0, st_e.health - e0
            if st_e.super_missiles >= target_s and st_e.health >= need_e:
                return (100_000 - nf * 10, nf, True)
            return (min(ds, ns) * 800 + min(max(0, de), ne) * 35 + ds * 25 + de - nf * 2, nf, False)

        for w in range(max_waves):
            st0 = sess.state
            if st0.super_missiles >= target_s and st0.health >= need_e:
                return True
            if st0.health <= 10:
                return False
            for f_w in range(130):
                st = sess.state
                if st.super_missiles >= target_s and st.health >= need_e:
                    return True
                if st.samus_y > 145:
                    hold(sess, 8, "LEFT", "A", reason=f"{label}_wv_out")
                    continue
                if st.samus_x > 118:
                    hold(sess, 1, "LEFT", reason=f"{label}_wv_wl")
                    continue
                if not st.facing_right:
                    hold(sess, 1, "RIGHT", reason=f"{label}_wv_wf")
                    continue
                bugs = _pipe_bugs(env.get_ram())
                if any(b[1] <= 146 and b[2] <= 146 for b in bugs):
                    hold(sess, 1, *(("X",) if f_w % 5 == 0 else ()), reason=f"{label}_wv_clr")
                elif any(b[1] <= 146 and 146 < b[2] <= 176 for b in bugs):
                    break
                else:
                    hold(sess, 1, "L", reason=f"{label}_wv_ww")
            else:
                return False
            if plan is not None and w < len(plan):
                delay, period, shoot_x, fl = plan[w]
            else:
                st0 = sess.state
                s0, e0 = st0.super_missiles, st0.health
                ns, ne = max(0, target_s - s0), max(0, need_e - e0)
                need_drops = ns + (ne + 19) // 20
                flens = (28, 58) if (w >= 1 and need_drops <= 2) else (58,)
                periods = (5, 6, 7, 8, 9, 10, 11, 12) if w <= 1 else (8, 9, 10, 11, 12)
                max_delay = 16 if w <= 1 else 12
                s3 = min(ns, 3)
                w_cut = s3 * 800 + min((3 - s3) * 20, ne) * 35 - 180
                sp = env.em.get_state()
                best_w: tuple[int, int, int, int, int] | None = None
                try:
                    for fl in flens:
                        for period in periods:
                            for delay in range(0, max_delay):
                                env.em.set_state(sp)
                                sc, nf, done = _sim_wave(delay, period, 117, fl, s0, e0, ns, ne)
                                if best_w is None or sc > best_w[0]:
                                    best_w = (sc, delay, period, 117, fl)
                                if done and nf <= 46:
                                    break
                            if best_w is not None and (best_w[0] >= 99_540 or best_w[0] >= w_cut):
                                break
                        if best_w is not None and (best_w[0] >= 99_540 or best_w[0] >= w_cut):
                            break
                finally:
                    env.em.set_state(sp)
                    env.data.update_ram()
                if best_w is None or best_w[0] <= -90_000:
                    return False
                _, delay, period, shoot_x, fl = best_w
                if record is not None:
                    record.append((delay, period, shoot_x, fl))
            for _ in range(16):
                st = sess.state
                if st.samus_x > shoot_x + 1:
                    hold(sess, 1, "LEFT", reason=f"{label}_wv_al")
                elif st.samus_x < shoot_x - 1 or not st.facing_right:
                    hold(sess, 1, "RIGHT", reason=f"{label}_wv_ar")
                else:
                    break
            no_bug = 0
            for f in range(delay + fl):
                if sess.state.super_missiles >= target_s and sess.state.health >= need_e:
                    return True
                if f >= delay + 12 and not _bugs_up(env.get_ram()):
                    no_bug += 1
                    if no_bug >= 2:
                        break
                else:
                    no_bug = 0
                hold(sess, 1, "L", *(("X",) if (f >= delay and (f - delay) % period == 0) else ()), reason=f"{label}_wv_f")
            no_drop = 0
            for f in range(32):
                st = sess.state
                if st.super_missiles >= target_s and st.health >= need_e:
                    return True
                dr = _drops(env.get_ram())
                if not dr:
                    no_drop += 1
                    if no_drop >= 3:
                        break
                    hold(sess, 1, "L", reason=f"{label}_wv_sw")
                else:
                    no_drop = 0
                    tx = min(124, dr[0][0])
                    act = ("RIGHT",) if st.samus_x < tx - 1 else (("LEFT",) if st.samus_x > tx + 1 else ("L", *(("X",) if f % period == 0 else ())))
                    hold(sess, 1, *act, reason=f"{label}_wv_s")
        return sess.state.super_missiles >= target_s and sess.state.health >= need_e

    # Race fast wave-level farm AND steady _run_pipe (picks whichever reaches target in fewer frames!).
    # R178 Gunship skip needs E>=65 and (S>=3 or (S>=2 and M>=5)) AFTER R174 spends 1 Super.
    # Never fall back below skip_min_s (4 when M<5, 3 when M>=5) or R178 incurs +1,001f Gunship refill.
    f_start = session.frame
    skip_min_s = 3 if st0.missiles >= 5 else _RED_FISH_PIPE_FALLBACK_SUPERS
    if st0.super_missiles >= skip_min_s and st0.health >= need_e:
        return
    scout_target = skip_min_s if need_s >= skip_min_s else need_s
    wave_plan: list[tuple[int, int, int, int]] = []
    p_try = RolloutSession(env)
    ok_try = _run_wave_pipe(p_try, scout_target, max_waves=8 if st0.super_missiles <= 1 else 6, record=wave_plan)
    nf_try = p_try.frame if ok_try else 999
    env.em.set_state(snap_scout)
    env.data.update_ram()

    snap = env.em.get_state()
    best: tuple[int, int, int, int] | None = None
    tiers = (scout_target, skip_min_s) if scout_target > skip_min_s else (scout_target,)
    max_cap = min(780, nf_try - 1) if ok_try else 780
    try:
        for target_s in tiers:
            for shoot_x in (112, 106, 117):
                for period in (4, 5, 6, 7, 8, 9, 10, 11):
                    cap = min(max_cap, best[0] - 1) if best is not None else max_cap
                    if cap <= 20:
                        continue
                    env.em.set_state(snap)
                    env.data.update_ram()
                    p = RolloutSession(env)
                    if _run_pipe(p, shoot_x, period, cap, target_s):
                        best = (p.frame, shoot_x, period, target_s)
            if best is not None:
                break
    finally:
        env.em.set_state(snap)
        env.data.update_ram()

    if best is None and ok_try and nf_try <= 800:
        _run_wave_pipe(session, scout_target, max_waves=8 if st0.super_missiles <= 1 else 6, plan=wave_plan)
        print(f"[{label}] wave pipe top-up +{session.frame - f_start}f (tgt_s={scout_target}) -> E={session.state.health} M={session.state.missiles} S={session.state.super_missiles}", flush=True)
        return
    if best is None:
        print(f"[{label}] pipe top-up did not reach E>={need_e},S>={tiers[-1]}; leaving E={session.state.health},S={session.state.super_missiles}", flush=True)
        return
    nf, shoot_x, period, target_s = best
    _run_pipe(session, shoot_x, period, nf + 10, target_s)
    print(f"[{label}] pipe top-up +{session.frame - f_start}f (sx={shoot_x}, p={period}, tgt_s={target_s}) -> E={session.state.health} M={session.state.missiles} S={session.state.super_missiles}", flush=True)


def play_prkd_red_fish_to_caterpillar(session: ControllerSession) -> SuperMetroidState:
    """Row 173: Red Fish Room (0xD104 -> 0xA322) chimney climb + r6 morph tunnel + conditional pipe top-up."""
    from super_metroid.routes.controller_common import check_alive_and_room, is_morph, stand_fully

    label = "prkd_red_fish_to_caterpillar"
    require_room(session, ROOM_RED_FISH, label)
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_beam")

    # 1. Climb the east chimney (c=40..45, east of the r12..13 c34..39 overhang) to the r8/r9 ledge (575,123).
    st0 = session.state
    to_ledge = BeamSpec(
        room=ROOM_RED_FISH,
        guide=((st0.samus_x, st0.samus_y), (675, 380), (708, 300), (708, 220), (670, 165), (645, 130), (610, 123), (575, 123)),
        chords=with_pumps(_WEST_CLIMB + ("R+X", "U+X")), goal="region", goal_x=(555, 610), goal_y=(100, 130),
        goal_grounded=False, chunk=2, width=280, per_cell=35, tube=85.0, max_frames=360,
        max_drop=96, miss_cost=20.0, footing_quota=0.25, no_damage=True, smooth=True,
    )
    try:
        play_beam(session, to_ledge, label=f"{label}_climb")
    except TimeoutError:
        from dataclasses import replace

        try:
            play_beam(session, replace(to_ledge, no_damage=False, max_damage=20, energy_weight=16.0), label=f"{label}_climb_dmg")
        except TimeoutError:
            # Two-stage fallback: first clear the r12..13 overhang inside the east shaft, then land on the ledge.
            dmg_cap = min(35, max(20, session.state.health - 10))
            play_beam(
                session,
                replace(
                    to_ledge, guide=((session.state.samus_x, session.state.samus_y), (680, 360), (710, 270), (705, 190), (675, 160)),
                    goal_x=(648, 725), goal_y=(120, 185), goal_grounded=False, width=320, tube=90.0,
                    no_damage=False, max_damage=dmg_cap,
                ),
                label=f"{label}_climb_east",
            )
            st_mid = session.state
            play_beam(
                session,
                replace(
                    to_ledge, guide=((st_mid.samus_x, st_mid.samus_y), (645, 128), (605, 123), (575, 123)),
                    goal_x=(545, 608), goal_y=(100, 130), goal_grounded=True, width=280, tube=100.0,
                    max_frames=240, no_damage=False, max_damage=dmg_cap,
                ),
                label=f"{label}_climb_ledge",
            )

    # 2. Beam-discovered mockball through the ENTIRE 1-tile r6 tunnel (c14..33, y~104) to x <= 220 (~145f vs ~182f!).
    mb_chords = with_pumps(("-", "L", "R", "A", "L+A", "L+B", "L+A+B", "D", "L+D", "D+A", "L+D+A", "B+A+D", "B+A", "L+B+D", "L+B+A+D"))
    into_tunnel = BeamSpec(
        room=ROOM_RED_FISH,
        guide=((session.state.samus_x, session.state.samus_y), (552, 107), (530, 104), (420, 104), (310, 104), (212, 104)),
        chords=mb_chords, goal="region", goal_x=(195, 220), goal_y=(96, 114),
        chunk=2, width=300, per_cell=50, tube=140.0, max_frames=220,
        watch=((0x0B42, 1),), max_damage=20, energy_weight=12.0, smooth=True,
    )
    try:
        play_beam(session, into_tunnel, label=f"{label}_tunnel")
    except TimeoutError:
        play_beam(
            session,
            BeamSpec(
                room=ROOM_RED_FISH,
                guide=((session.state.samus_x, session.state.samus_y), (552, 107), (530, 104), (490, 104)),
                chords=("-", "L", "R", "A", "L+A", "L+B", "D", "L+D", "D+A", "L+D+A", "R+D", "L+B+A", "R+A"),
                goal="region", goal_x=(470, 515), goal_y=(96, 114), chunk=2, width=320, per_cell=50,
                tube=140.0, max_frames=260, max_damage=20, energy_weight=12.0, smooth=True,
            ),
            label=f"{label}_tunnel_fb",
        )
    for _ in range(180):
        st = check_alive_and_room(session, (ROOM_RED_FISH,), label=label)
        if st.samus_x <= 215:
            break
        hold(session, 1, "LEFT", "B", "A", reason=f"{label}_roll")
    else:
        raise TimeoutError(f"{label}: stalled in r6 morph tunnel at {session.state}")

    # 3. Fast unmorph (keep B held so mockball momentum carries off r6!), conditional pipe top-up, zero-dmg door sprint!
    for _ in range(12):
        if not is_morph(session.state.pose):
            break
        hold(session, 1, "LEFT", "B", "UP", reason=f"{label}_unmorph")
    if is_morph(session.state.pose):
        stand_fully(session, label=f"{label}_stand")
    _topup_red_fish_pipe(session, label)
    if session.state.samus_x <= 215 and session.state.samus_y >= 100:
        from super_metroid.routes.skills.race import RolloutSession

        def _sprint_door(sess: ControllerSession, e_min: int) -> bool:
            jumped_p = sess.state.samus_x <= 130
            for f in range(88):
                st = sess.state
                if st.room_id == ROOM_CATERPILLAR or st.door_transition:
                    return True
                if st.health < e_min:
                    return False
                if st.samus_y > 145:
                    hold(sess, 8, "LEFT", "A", reason=f"{label}_pipe_exit")
                elif not jumped_p and st.samus_x <= 202 and st.vertical_direction == 0:
                    hold(sess, 7, "LEFT", "B", "A", reason=f"{label}_hop_pipe")
                    jumped_p = True
                elif st.vertical_direction == 0 and not st.facing_left:
                    hold(sess, 1, "LEFT", reason=f"{label}_turn_door")
                else:
                    sh = f in (0, 1) or f % 5 == 0
                    pmp = (not sh) and (f % 2 == 1) and st.vertical_direction == 0
                    hold(sess, 1, "LEFT", "B", *(("X",) if sh else ("L",) if pmp else ()), reason=f"{label}_sprint_door")
            return False

        env_d = session.env
        snap_d = env_d.em.get_state()
        e_door = session.state.health
        sprint_ok = _sprint_door(RolloutSession(env_d), e_door)
        env_d.em.set_state(snap_d)
        env_d.data.update_ram()
        if sprint_ok and _sprint_door(session, e_door):
            return wait_ordinary_room(session, ROOM_CATERPILLAR, settle_frames=340, label=f"{label}_door")
    exit_spec = BeamSpec(
        room=ROOM_RED_FISH, guide=((session.state.samus_x, session.state.samus_y), (160, 139), (120, 125), (60, 139), (16, 139)),
        chords=_WEST_CLIMB, goal="door", goal_x=(-16, 36), goal_y=(90, 165),
        chunk=2, width=220, per_cell=35, tube=90.0, max_frames=160, no_damage=True, smooth=True,
    )
    try:
        return play_door_leg(session, (exit_spec,), ROOM_CATERPILLAR, label=f"{label}_door", settle_frames=340)
    except (RuntimeError, TimeoutError):
        from dataclasses import replace

        return play_door_leg(
            session, (replace(exit_spec, chunk=3, max_frames=200, no_damage=False, max_damage=20, energy_weight=12.0),),
            ROOM_CATERPILLAR, label=f"{label}_door_fb", settle_frames=340,
        )


ROOM_RED_ELEVATOR = 0x962A


def play_prkd_caterpillar_from_red_fish(session: ControllerSession) -> SuperMetroidState:
    """Row 174: Caterpillar Room (0xA322 -> 0x962A) fast 1-Super gate, r55 mockball, c14 wall-kick to elevator."""
    from super_metroid.routes.controller_common import (
        board_elevator,
        check_alive_and_room,
        fast_select_weapon,
        is_morph,
        stand_fully,
    )
    from super_metroid.routes.skills.race import RolloutSession

    label = "prkd_caterpillar_from_red_fish"
    require_room(session, ROOM_CATERPILLAR, label)
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_beam")

    # 1. Select Super immediately on entry while sprinting left, then probe fastest 1-Super Green Gate open.
    sel_held = False
    for _ in range(18):
        st = session.state
        if st.vertical_direction == 0 and st.selected_item == 2:
            break
        want_sel = (st.selected_item != 2) and not sel_held
        hold(session, 1, "LEFT", "B", *(("SELECT",) if want_sel else ()), reason=f"{label}_app_gate")
        sel_held = want_sel
    if session.state.selected_item != 2:
        fast_select_weapon(session, 2, label=f"{label}_sel_super")
    env_g = session.env
    snap_g = env_g.em.get_state()
    best_g: tuple[int, bool, int] = (999, True, 8)
    try:
        for spin in (True, False):
            for jh in (6, 8, 10, 12):
                env_g.em.set_state(snap_g)
                env_g.data.update_ram()
                pg = RolloutSession(env_g)
                hold(pg, jh, *(("LEFT", "B", "A") if spin else ("A",)), reason="p")
                hold(pg, 2, "LEFT", "B", "X", reason="p")
                hold(pg, 1, "LEFT", "B", "Y", reason="p")
                for _ in range(55):
                    if read_room_tile_type(env_g, 56, 38) == 0:
                        cand = (pg.frame, spin, jh)
                        if cand < best_g:
                            best_g = cand
                        break
                    hold(pg, 1, "LEFT", "B", reason="p")
            if best_g[0] <= 48:
                break
    finally:
        env_g.em.set_state(snap_g)
        env_g.data.update_ram()
    _, spin_g, jh_g = best_g
    hold(session, jh_g, *(("LEFT", "B", "A") if spin_g else ("A",)), reason=f"{label}_hop_gate")
    hold(session, 2, "LEFT", "B", "X", reason=f"{label}_fire_gate")
    hold(session, 1, "LEFT", "B", "Y", reason=f"{label}_cancel_beam")
    if session.state.selected_item != 0:
        fast_select_weapon(session, 0, label=f"{label}_cancel_beam2")
    for _ in range(65):
        check_alive_and_room(session, (ROOM_CATERPILLAR,), label=label)
        if read_room_tile_type(session.env, 56, 38) == 0:
            break
        hold(session, 1, "LEFT", "B", reason=f"{label}_wait_gate")
    if read_room_tile_type(session.env, 56, 38) != 0:
        raise TimeoutError(f"{label}: Green Gate at c38 did not open: {session.state}")

    # 2. Beam-discovered mockball through the r55 tunnel (c=14..28) to x<=206.
    mb_r55 = with_pumps(("-", "L", "A", "L+A", "L+B", "L+A+B", "D", "L+D", "D+A", "L+D+A", "B+A+D", "B+A", "L+B+D", "L+B+A+D"))
    into_r55 = BeamSpec(
        room=ROOM_CATERPILLAR,
        guide=((session.state.samus_x, session.state.samus_y), (540, 907), (470, 907), (440, 888), (320, 888), (200, 888)),
        chords=mb_r55, goal="region", goal_x=(180, 206), goal_y=(876, 896),
        chunk=2, width=300, per_cell=45, tube=110.0, speed_weight=8.0, max_frames=195,
        extra_frames=0, watch=((0x0B42, 1),), max_damage=20, energy_weight=12.0, smooth=False,
    )
    try:
        play_beam(session, into_r55, label=f"{label}_r55")
    except TimeoutError:
        play_beam(
            session,
            BeamSpec(
                room=ROOM_CATERPILLAR,
                guide=((session.state.samus_x, session.state.samus_y), (540, 907), (470, 907), (440, 888), (380, 888)),
                chords=("-", "L", "R", "A", "L+A", "L+B", "L+A+B", "D", "L+D", "D+A", "L+D+A"),
                goal="region", goal_x=(340, 405), goal_y=(876, 896), chunk=2, width=220, per_cell=35,
                tube=90.0, max_frames=200, max_damage=20, energy_weight=12.0, smooth=True,
            ),
            label=f"{label}_r55_fb",
        )
    for _ in range(140):
        st = check_alive_and_room(session, (ROOM_CATERPILLAR,), label=label)
        if st.samus_x <= 200:
            break
        hold(session, 1, "LEFT", "B", "A", reason=f"{label}_roll")
    else:
        raise TimeoutError(f"{label}: stalled in r55 morph tunnel at {session.state}")
    for _ in range(12):
        if not is_morph(session.state.pose) and session.state.pose not in (39, 40):
            break
        hold(session, 1, "LEFT", "B", "UP", reason=f"{label}_unmorph")
    if is_morph(session.state.pose):
        stand_fully(session, label=f"{label}_stand")

    # 3. Clean footing-rule climb up c14 straight onto elevator pad center (128, 683) (~76f vs 145f!).
    pad_ch = with_pumps(("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B"))
    to_pad = BeamSpec(
        room=ROOM_CATERPILLAR, guide=((session.state.samus_x, session.state.samus_y), (210, 810), (210, 740), (165, 683), (128, 683)),
        chords=pad_ch, goal="region", goal_x=(124, 132), goal_y=(672, 692), goal_grounded=True,
        chunk=2, width=320, per_cell=40, tube=130.0, max_frames=140, extra_frames=0,
        max_drop=64, miss_cost=30.0, footing_quota=0.25, no_damage=True, smooth=False,
    )
    try:
        play_beam(session, to_pad, label=f"{label}_to_pad")
    except TimeoutError:
        play_beam(
            session,
            BeamSpec(
                room=ROOM_CATERPILLAR, guide=((session.state.samus_x, session.state.samus_y), (195, 800), (195, 720), (170, 690), (128, 683)),
                chords=with_pumps(_WEST_CLIMB), goal="region", goal_x=(125, 131), goal_y=(672, 692), goal_grounded=True,
                chunk=2, width=280, per_cell=35, tube=100.0, max_frames=240, max_damage=20, energy_weight=12.0, smooth=True,
            ),
            label=f"{label}_to_pad_fb",
        )
    return board_elevator(session, ROOM_RED_ELEVATOR, pad_x=128, direction="UP", label=label, timeout=520, settle_frames=360)


