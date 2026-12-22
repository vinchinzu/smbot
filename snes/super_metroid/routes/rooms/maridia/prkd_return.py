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
from super_metroid.routes.economy import (
    R165_COLOSSEUM_SPARK_HP,
    R172_EVEREST_CRAB_SPARK_HP,
    R172_EVEREST_SPARK_TIMER,
    R178_SHIP_SKIP_HP,
    R178_SHIP_SKIP_S,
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

    if not _has_blue_suit(session) or session.state.health < R165_COLOSSEUM_SPARK_HP:
        return None
    f0 = session.frame
    if session.state.movement_type == 3:
        hold(session, 1, "UP", reason=f"{label}_bs_unspin0")
    for _ in range(20):
        if session.state.vertical_direction == 0:
            break
        hold(session, 1, "LEFT", reason=f"{label}_bs_land")
    hold(session, 1, "DOWN", reason=f"{label}_bs_store")
    if session.state.shinespark_timer < 40:
        hold(session, 1, "DOWN", reason=f"{label}_bs_store2")
    if session.state.shinespark_timer < 40:
        return None
    st = session.state
    climb_ch = ("-", "U", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B")
    try:
        play_beam(
            session,
            BeamSpec(
                room=ROOM_COLOSSEUM,
                guide=((st.samus_x, st.samus_y), (1710, 310), (1660, 220), (1610, 145), (1560, 106)),
                chords=climb_ch, goal_x=(1480, 1740), goal_y=(102, 110), goal_grounded=False,
                chunk=2, width=300, per_cell=35, tube=200.0, max_frames=105, extra_frames=0,
                watch=((0x0A1C, 198),), reward=((0x0A1C, 198, 1, -3000.0),),
                need=tuple((0x0A68, 20, k) for k in range(1, 10)),
                max_drop=160, miss_cost=18.0, footing_quota=0.25, no_damage=True, smooth=False,
            ),
            label=f"{label}_bs_rise",
        )
    except (RuntimeError, TimeoutError):
        return None
    a_held = True
    for k in range(16):
        st = session.state
        if st.pose in SPARK_POSES:
            break
        if st.movement_type in (3, 20) or st.pose in (25, 26, 129, 130, 131, 132):
            hold(session, 1, "UP", reason=f"{label}_bs_unspin")
            a_held = False
        elif not a_held:
            hold(session, 1, "A", reason=f"{label}_bs_trig")
            a_held = True
        else:
            hold(session, 1, reason=f"{label}_bs_rel")
            a_held = False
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
        shot_sent = False
        for k in range(85):
            st = session.state
            if st.room_id == ROOM_HALFIE_CLIMB or st.door_transition:
                return wait_ordinary_room(session, ROOM_HALFIE_CLIMB, settle_frames=320, label=f"{label}_bs")
            sh = (st.pose != 104 and not shot_sent) or (st.pose != 104 and k % 6 == 0)
            if sh:
                shot_sent = True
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
    if session.state.health >= 118 and _has_blue_suit(session):
        from super_metroid.routes.skills.race import RecordingRolloutSession

        env_bs = session.env
        snap_bs = env_bs.em.get_state()
        rec = RecordingRolloutSession(env_bs)
        bs_acts = None
        try:
            if _colosseum_bluesuit_spark(rec, label) is not None and rec.state.room_id == ROOM_HALFIE_CLIMB:
                bs_acts = list(rec.actions)
        except (RuntimeError, TimeoutError):
            bs_acts = None
        env_bs.em.set_state(snap_bs)
        env_bs.data.update_ram()
        if bs_acts is not None:
            for act in bs_acts:
                session.step(act, reason=f"{label}_bs")
            return session.state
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
    """PRKD Row 166 (0xD913 -> 0xD7E4): drop down Halfie Climb (scooping entry +20E if E<88, or E<115 when S<3)."""
    label = "prkd_halfie_to_etank"
    require_room(session, ROOM_HALFIE_CLIMB, label)
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_beam")
    # Conditional zero-detour +20E scoop on entry Mochtroid: E<88 (unlocks R172 fast spark), or
    # E<115 when S<3 (avoids +108f R173 refill penalty after R172 crab spark!).
    scoop_e = 115 if session.state.super_missiles < 3 else 88
    if session.state.health < scoop_e:
        from super_metroid.routes.skills.race import RolloutSession, rollout_env

        e0 = session.state.health
        target_e = min(scoop_e, e0 + 20)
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

        with rollout_env(session) as (trial_env, snap):
            for wait_f in (0, 6, 12, 18, 24):
                for hx in (196, 192):
                    for fs in range(0, 14):
                        cap = min(85, best_sc[0] - 1) if best_sc is not None else 85
                        if cap <= wait_f + 20:
                            continue
                        trial_env.em.set_state(snap)
                        trial_env.data.update_ram()
                        p = RolloutSession(trial_env)
                        if _try_scoop(p, wait_f, hx, fs, cap):
                            best_sc = (p.frame, -p.state.health, wait_f, hx, fs)
                if best_sc is not None and best_sc[0] <= 58:
                    break
        if best_sc is not None:
            nf_s, _, wf_w, hx_w, fs_w = best_sc
            _try_scoop(session, wf_w, hx_w, fs_w, nf_s + 2)
            print(f"[{label}] entry Mochtroid scoop +{session.frame}f (w={wf_w}, hx={hx_w}, fs={fs_w}) E {e0}->{session.state.health}", flush=True)
    st = session.state
    spec = BeamSpec(
        room=ROOM_HALFIE_CLIMB,
        guide=((st.samus_x, st.samus_y), (150, 170), (115, 290), (115, 440), (115, 580), (80, 651), (12, 651)),
        chords=_WEST_CLIMB, goal="door", goal_x=(0, 38), goal_y=(600, 690), goal_grounded=True,
        chunk=2, width=260, per_cell=35, tube=130.0, max_frames=400, extra_frames=16, no_damage=True, smooth=True,
    )
    return play_door_leg(
        session, (spec,), ROOM_BOTWOON_ETANK, label=label, settle_frames=320, keep=24,
        exit_bonus=lambda s: (
            220.0 if (s.pose == 10 and s.momentum_x >= 2)
            else (120.0 if (s.vertical_direction == 0 and s.facing_left and s.momentum_x >= 2 and s.pose not in (164, 165, 231))
            else (40.0 if (s.vertical_direction == 0 and s.facing_left and s.momentum_x >= 1) else 0.0))
        ),
    )


def play_prkd_botwoon_etank_return(session: ControllerSession) -> SuperMetroidState:
    """PRKD Row 167 (0xD7E4 -> 0xD95E): continuous leftward blue sprint (short-charge fallback) to Botwoon."""
    from super_metroid.routes.skills.race import RolloutSession, rollout_env
    from super_metroid.routes.skills.shinespark_plans import short_charge_plan

    label = "prkd_botwoon_etank_return"
    require_room(session, ROOM_BOTWOON_ETANK, label)
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_beam")

    # Fast path: probe whether continuous LEFT+B (with optional early arm-pump or idle/walk align) clears speed blocks.
    best_direct: tuple[int, int, int, int, bool, int] | None = None
    best_tap: tuple[int, int, int, int] | None = None
    with rollout_env(session) as (trial_env, snap0):
        for pmp_s in (0, 35, 48, 52, 56, 62, 999):
            trial_env.em.set_state(snap0)
            trial_env.data.update_ram()
            p = RolloutSession(trial_env)
            cap_p = best_direct[1] if best_direct is not None else 205
            for f_p in range(cap_p):
                st_p = p.state
                if st_p.samus_x <= 485 and st_p.speed_counter >= 4:
                    cand = (0, p.frame, 0, 0, False, pmp_s)
                    if best_direct is None or cand < best_direct:
                        best_direct = cand
                    break
                if st_p.samus_x <= 1395 and st_p.velocity_x == 0:
                    break
                if st_p.vertical_direction == 0 and not st_p.facing_left:
                    hold(p, 1, "LEFT", reason="p")
                else:
                    pmp = (f_p >= pmp_s or st_p.speed_counter >= 4) and st_p.vertical_direction == 0 and f_p % 2 == 0
                    hold(p, 1, "LEFT", "B", *(("L",) if pmp else ()), reason="p")
        if best_direct is None:
            for idle0 in (0, 1, 2):
                for use_x in (False, True):
                    for pre_l in range(0, 12):
                        trial_env.em.set_state(snap0)
                        trial_env.data.update_ram()
                        p = RolloutSession(trial_env)
                        if idle0:
                            hold(p, idle0, reason="p")
                        for f_p in range(135):
                            st_p = p.state
                            if st_p.samus_x <= 1250:
                                cand = (1 if use_x else 0, p.frame, idle0, pre_l, use_x, 999)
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
        if best_direct is None:
            # Fast 1-tap short-charge probe + post-sc4 arm-pumping: handles zero-momentum entries (pose 165/231).
            for t1 in (14, 12, 10, 16, 8, 18):
                for b1 in (1, 2, 3):
                    for g1 in (11, 10, 12, 13, 14, 8, 6):
                        trial_env.em.set_state(snap0)
                        trial_env.data.update_ram()
                        p = RolloutSession(trial_env)
                        hold(p, t1, "LEFT", reason="p")
                        hold(p, b1, "LEFT", "B", reason="p")
                        hold(p, g1, "LEFT", reason="p")
                        cap = min(205, best_tap[0] - 1) if best_tap is not None else 205
                        for f_s in range(max(0, cap - p.frame)):
                            st_p = p.state
                            if st_p.room_id != ROOM_BOTWOON_ETANK:
                                break
                            if st_p.samus_x <= 485 and st_p.speed_counter >= 4:
                                best_tap = (p.frame, t1, b1, g1)
                                break
                            if st_p.samus_x <= 1395 and st_p.velocity_x == 0:
                                break
                            pmp = st_p.speed_counter >= 4 and st_p.vertical_direction == 0 and f_s % 2 == 0
                            hold(p, 1, "LEFT", "B", *(("L",) if pmp else ()), reason="p")
                if best_tap is not None and best_tap[0] <= 183:
                    break

    def _finish_blue_to_door(sess: ControllerSession, use_x_init: bool) -> SuperMetroidState:
        """From x<=420 at blue speed, probe fastest (shot_x, hop_x, jh) directly into open west door."""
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

        with rollout_env(sess) as (te_d, snap_d):
            for shot_x in (475, 440, 400, 360, 300):
                for hop_x in (96, 102, 108, 115, 125):
                    for jh in (3, 4, 5):
                        te_d.em.set_state(snap_d)
                        te_d.data.update_ram()
                        rp = RolloutSession(te_d)
                        if _run_end(rp, shot_x, hop_x, jh, 95):
                            # Prefer blue spin-jump (sc>=4, pose 25..28) into R168 -> 255f (-55f in R168!).
                            st_r = rp.state
                            bonus = 80 if (st_r.speed_counter >= 4 and st_r.pose in (25, 26, 27, 28)) else (20 if st_r.speed_counter >= 4 else 0)
                            cand = (rp.frame - bonus, rp.frame, shot_x, hop_x, jh)
                            if cand < best_d:
                                best_d = cand
        _, _, sx_w, hx_w, jh_w = best_d
        if _run_end(sess, sx_w, hx_w, jh_w, 220):
            return wait_ordinary_room(sess, ROOM_BOTWOON, settle_frames=320, label=label)
        raise TimeoutError(f"{label}: blue sprint failed to reach Botwoon: {sess.state}")

    if best_direct is None:
        if best_tap is not None:
            _, t1_w, b1_w, g1_w = best_tap
            hold(session, t1_w, "LEFT", reason=f"{label}_tap_w1")
            hold(session, b1_w, "LEFT", "B", reason=f"{label}_tap_b1")
            hold(session, g1_w, "LEFT", reason=f"{label}_tap_w2")
            for f in range(280):
                st = session.state
                if st.room_id == ROOM_BOTWOON or st.door_transition:
                    return wait_ordinary_room(session, ROOM_BOTWOON, settle_frames=320, label=label)
                if st.samus_x <= 485:
                    return _finish_blue_to_door(session, False)
                pmp = st.speed_counter >= 4 and st.vertical_direction == 0 and f % 2 == 0
                hold(session, 1, "LEFT", "B", *(("L",) if pmp else ()), reason=f"{label}_tap_sprint")

    if best_direct is not None:
        _, _, idle0, pre_l, use_x, pmp_s = best_direct
        if idle0:
            hold(session, idle0, reason=f"{label}_idle0")
        use_pmp = pmp_s < 999
        pmp_checked = use_pmp
        pmp_f = 0
        for f in range(280):
            st = session.state
            if st.room_id == ROOM_BOTWOON or st.door_transition:
                return wait_ordinary_room(session, ROOM_BOTWOON, settle_frames=320, label=label)
            if st.samus_x <= 485:
                return _finish_blue_to_door(session, use_x)
            if not pmp_checked and (not use_x) and st.speed_boosting:
                pmp_checked = True
                with rollout_env(session) as (te_p, _snap_p):
                    rp = RolloutSession(te_p)
                    for fp in range(150):
                        stp = rp.state
                        if stp.samus_x <= 485 and stp.speed_counter >= 4:
                            use_pmp = True
                            break
                        if not stp.speed_boosting:
                            break
                        hold(rp, 1, "LEFT", "B", *(("L",) if stp.vertical_direction == 0 and fp % 2 == 0 else ()), reason="p")
            if st.vertical_direction == 0 and not st.facing_left:
                hold(session, 1, "LEFT", reason=f"{label}_turn")
            elif f < pre_l:
                hold(session, 1, "LEFT", *(("X",) if use_x else ()), reason=f"{label}_align")
            else:
                if pmp_s < 999:
                    pmp = (not use_x) and (f >= pmp_s or st.speed_counter >= 4) and st.vertical_direction == 0 and f % 2 == 0
                else:
                    pmp = use_pmp and st.speed_boosting and st.vertical_direction == 0 and pmp_f % 2 == 0
                    if pmp_checked:
                        pmp_f += 1
                if pmp_checked:
                    pmp_f += 1
                hold(session, 1, "LEFT", "B", *(("X",) if use_x else ("L",) if pmp else ()), reason=f"{label}_sprint")
        raise TimeoutError(f"{label}: direct blue sprint failed to reach x<=425: {session.state}")

    # Fallback: short-charge search from live standing/braked entry (handles idle-offset entries).
    for _ in range(30):
        if session.state.vertical_direction == 0:
            break
        hold(session, 1, reason=f"{label}_land")
    best: tuple[int, int, int, bool] | None = None
    turn_opts = (0,) if session.state.facing_left else (4, 6)
    with rollout_env(session) as (te_fb, snap):
        for stutter in (False, True):
            plan = short_charge_plan(direction="LEFT", stutter=stutter)
            for turn in turn_opts:
                for brake in range(0, 20):
                    te_fb.em.set_state(snap)
                    te_fb.data.update_ram()
                    p = RolloutSession(te_fb)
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
            room=ROOM_BOTWOON_HALLWAY, guide=((st.samus_x, st.samus_y), (890, 136), (800, 139), (736, 139), (742, 203)),
            chords=ch_w, goal_x=(734, 760), goal_y=(185, 212), goal_grounded=True,
            chunk=2, width=220, per_cell=30, tube=100.0, max_frames=190, no_damage=True, smooth=True,
        ),
        label=f"{label}_drop_c44",
    )
    # 2. Sprint west from c44 (x~736) through c36/c25 shot blocks and c15 speed blocks (retry from x>=720 if bonked)!
    for attempt in range(2):
        for f in range(200):
            st = session.state
            if st.samus_x <= 220:
                break
            if attempt == 0 and f > 120 and st.samus_x <= 275 and st.speed_counter == 0:
                break
            hold(session, 1, "LEFT", "B", *(("X",) if f % 2 == 0 else ()), reason=f"{label}_boost_west")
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

    # 1. Reach r7 c3 (x<=58, y<=110) morphed as fast as possible via mid-air morph beam (~45-48f vs 80f) and lay bomb.
    st0 = session.state
    morph_ch = with_pumps(("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B", "D", "D+A", "L+D", "L+D+A", "L+B+D", "L+B+A+D", "B+A+D"))
    try:
        play_beam(
            session,
            BeamSpec(
                room=ROOM_AQUEDUCT,
                guide=((st0.samus_x, st0.samus_y), (112, 107), (90, 96), (52, 105)),
                chords=morph_ch, goal="region", goal_x=(42, 58), goal_y=(96, 110),
                goal_words=((0x0A1E, 256, 4),), watch=((0x0A1E, 256),),
                chunk=2, width=240, per_cell=35, tube=120.0, max_frames=85, extra_frames=0, smooth=False,
            ),
            label=f"{label}_morph_r7",
        )
    except TimeoutError:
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
            elif is_morph(st.pose) or st.pose in (55, 56):
                hold(session, 1, "LEFT", "B", reason=f"{label}_roll_c3")
            elif st.samus_x <= 98 and st.samus_y <= 110:
                if st.pose in (25, 26):
                    hold(session, 1, "LEFT", "DOWN", reason=f"{label}_unspin")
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
                elif st.samus_y < 126:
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
    # Skip the short-charge when S>=3 and 68<=E<130: keeping E>=68 via R172 zero-HP jump skips the
    # entire R173 Red Fish pipe farm (~586f vs ~830f) AND saves ~38f in Crab Shaft (-197f net!).
    want_spark = session.state.health >= 88 and not (session.state.super_missiles >= 3 and session.state.health < 130)
    if want_spark:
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

    # Standard fallback: arm-pumped west run along bottom corridor to x<=190, then beam climb up c7..8.
    for f in range(180):
        st = session.state
        if st.samus_x <= 190 and st.vertical_direction == 0:
            break
        sh = f % 7 == 2
        pmp = (not sh) and st.vertical_direction == 0 and f % 2 == 0
        hold(session, 1, "LEFT", "B", *(("X",) if sh else ("L",) if pmp else ()), reason=f"{label}_west")
    st = session.state
    spec = BeamSpec(
        room=ROOM_CRAB_SHAFT, guide=((st.samus_x, st.samus_y), (120, 860), (136, 760), (128, 651), (12, 651)),
        chords=with_pumps(_WEST_CLIMB + ("U", "U+X", "U+A+X", "D", "D+A", "L+D", "R+D")),
        goal="door", goal_x=(0, 38), goal_y=(600, 690), chunk=2, width=280, per_cell=40, tube=115.0,
        max_frames=360, extra_frames=10,
        watch=((0x10002 + 2 * (42 * 32 + 7), 0x1000),), reward=((0x10002 + 2 * (42 * 32 + 7), 0x1000, 0, 140.0),),
        max_drop=64, miss_cost=30.0, footing_quota=0.25, no_damage=True, smooth=True,
    )
    return play_door_leg(
        session, (spec,), ROOM_EVEREST, label=label, settle_frames=320, keep=24,
        exit_bonus=lambda s: (
            120.0 if (s.pose == 10 and s.momentum_x >= 2)
            else (60.0 if (s.vertical_direction == 0 and s.facing_left and s.momentum_x >= 1) else 0.0)
        ),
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


def _everest_r27_zero_hp(session: ControllerSession, label: str, f0: int) -> SuperMetroidState | None:
    """Zero-HP Mt. Everest line (~330f dwell, 0 damage at ANY HP): r29 -> r27 sc=2 jump -> R+X cap -> r12 -> Red Fish."""
    from retro_harness.actions import buttons as _btns
    from super_metroid.ram import parse_env_state
    from super_metroid.routes.controller_common import is_morph

    env, snap0 = session.env, session.env.em.get_state()
    b_l, b_lb, b_lbx, b_rb, b_lx = _btns("LEFT"), _btns("LEFT", "B"), _btns("LEFT", "B", "X"), _btns("RIGHT", "B"), _btns("LEFT", "X")
    b_lba, b_la, b_u, b_ux = _btns("LEFT", "B", "A"), _btns("LEFT", "A"), _btns("UP"), _btns("UP", "X")
    b_rax, b_ra = _btns("R", "A", "X"), _btns("R", "A")

    def _run_trial(unspin: bool, sw_y: int, jx: int, shx: int, live: ControllerSession | None = None) -> tuple[int, int] | None:
        st_fn = (lambda: live.state) if live is not None else (lambda: parse_env_state(env, mode="nav"))
        step = (lambda a, r: live.step(a, reason=r)) if live is not None else (lambda a, _r: env.step(a))
        nf = 0
        for _ in range(8):
            st = st_fn()
            if not is_morph(st.pose) and st.pose not in (39, 40):
                break
            step(b_u, f"{label}_stand0"); nf += 1
        if unspin and st_fn().vertical_direction != 0:
            step(b_lx, f"{label}_unspin0"); nf += 1
        for _ in range(130):
            st = st_fn()
            if st.samus_y >= 400 and st.vertical_direction == 0:
                break
            step(b_lbx if st.samus_y < sw_y else b_rb, f"{label}_drop29"); nf += 1
        st = st_fn()
        if not (st.samus_y >= 400 and st.vertical_direction == 0):
            return None
        if not st.facing_left:
            step(b_l, f"{label}_turn29"); nf += 1
        for _ in range(95):
            st = st_fn()
            if st.samus_x <= jx or st.vertical_direction != 0:
                break
            step(b_lbx, f"{label}_run27"); nf += 1
        st = st_fn()
        if st.vertical_direction != 0 or st.samus_y > 430:
            return None
        shot = landed = False
        for k in range(175):
            st = st_fn()
            if st.room_id == ROOM_RED_FISH or st.door_transition:
                return (nf, st.health)
            if st.samus_y > 460:
                return None
            cap = read_room_tile_type(env, 2, 38)
            if not landed:
                if st.vertical_direction == 0 and 616 <= st.samus_x <= 666 and 160 <= st.samus_y <= 180:
                    landed = True
                    continue
                if not shot and st.samus_x <= shx:
                    step(b_rax if cap == 12 else b_ra, f"{label}_sh_air"); shot = True
                elif shot:
                    a = ["A"]
                    if st.samus_x > 654:
                        a.append("LEFT")
                    elif st.samus_x < 630:
                        a.append("RIGHT")
                    if cap == 12 and k % 6 == 0:
                        a.extend(["R", "X"])
                    elif st.samus_y < 145:
                        a.append("DOWN")
                    step(_btns(*a), f"{label}_to_r12")
                else:
                    step(b_lba if k < 8 else b_la, f"{label}_j27")
            elif st.vertical_direction == 0:
                if cap == 12:
                    step(b_ux if k % 4 == 0 else b_u, f"{label}_sh_r12")
                else:
                    a = ["UP", "A"] + (["LEFT"] if st.samus_x > 646 else ["RIGHT"] if st.samus_x < 634 else [])
                    step(_btns(*a), f"{label}_j_rf")
            else:
                a = ["UP", "A"] + (["LEFT"] if st.samus_x > 646 else ["RIGHT"] if st.samus_x < 634 else [])
                if cap == 12 and k % 4 == 0:
                    a.append("X")
                step(_btns(*a), f"{label}_air_rf")
            nf += 1
        return None

    e0 = session.state.health
    best: tuple[int, int, bool, int, int, int] | None = None
    try:
        for unspin, sw_y in ((False, 155), (True, 155), (False, 165), (True, 165), (False, 145), (True, 195)):
            for jx in (1214, 1222, 1206, 1198, 1190):
                for shx in (820, 860, 780):
                    env.em.set_state(snap0)
                    env.data.update_ram()
                    res = _run_trial(unspin, sw_y, jx, shx)
                    if res is not None and res[1] >= e0:
                        cand = (res[0], -res[1], unspin, sw_y, jx, shx)
                        if best is None or cand < best:
                            best = cand
                if best is not None and best[0] <= 340:
                    break
            if best is not None and best[0] <= 340:
                break
    finally:
        env.em.set_state(snap0)
        env.data.update_ram()
    if best is None:
        return None
    _, _, unspin_w, sw_w, jx_w, shx_w = best
    res = _run_trial(unspin_w, sw_w, jx_w, shx_w, live=session)
    if res is not None:
        print(
            f"[{label}] r27 0-HP jump door@{session.frame - f0}f "
            f"(E={session.state.health}, unspin={unspin_w}, sw={sw_w}, jx={jx_w}, shx={shx_w})",
            flush=True,
        )
        return wait_ordinary_room(session, ROOM_RED_FISH, settle_frames=320, label=label)
    return None


def _everest_crab_hspark(session: ControllerSession, label: str, f0: int) -> SuperMetroidState | None:
    """Fastest Mt. Everest line (~425f): carry Crab Shaft spark -> horizontal LEFT spark into r12 c40."""
    from retro_harness.actions import buttons as _btns
    from super_metroid.ram import parse_env_state

    st0 = session.state
    if st0.shinespark_timer < R172_EVEREST_SPARK_TIMER or st0.health < R172_EVEREST_CRAB_SPARK_HP:
        return None
    env, snap0 = session.env, session.env.em.get_state()
    spark_poses = frozenset(range(199, 209))
    b_lb, b_lba, b_u, b_la, b_l, b_ux, b_ua = (
        _btns("LEFT", "B"), _btns("LEFT", "B", "A"), _btns("UP"), _btns("LEFT", "A"),
        _btns("LEFT"), _btns("UP", "X"), _btns("UP", "A"),
    )
    air_steer = lambda x: ("UP", "A") + (("RIGHT",) if x < 634 else ("LEFT",) if x > 646 else ())  # noqa: E731
    best: tuple[int, int, int, int, int, int] | None = None
    h_xs = (1475, 1468, 1465, 1462, 1458)
    h_fs = (4, 2, 8, 6) if st0.health <= 96 else (2, 4, 6, 8)
    try:
        for hop_x in h_xs:
            for hop_f in h_fs:
                for fire_y in (167, 168, 169, 170, 171):
                    env.em.set_state(snap0)
                    env.data.update_ram()
                    nf, hopped = 0, False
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
                        if k > 25 and parse_env_state(env, mode="nav").pose not in spark_poses:
                            break
                    ste = parse_env_state(env, mode="nav")
                    if not (618 <= ste.samus_x <= 666 and ste.samus_y <= 173 and ste.health >= 29):
                        continue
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
                        for b in (b_u, b_u, b_ux):
                            env.step(b)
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
                                env.step(_btns(*air_steer(st.samus_x)))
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
    e_sp, hopped = session.state.health, False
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
        if k > 25 and st.pose not in spark_poses:
            break
    for _ in range(22):
        if session.state.samus_x <= 648 and session.state.vertical_direction == 0:
            break
        hold(session, 1, "LEFT", reason=f"{label}_step_l")
    hold(session, 2, "UP", reason=f"{label}_aim_u")
    hold(session, 1, "UP", "X", reason=f"{label}_sh_cap")
    for k in range(120):
        st = session.state
        if st.room_id == ROOM_RED_FISH or st.door_transition:
            print(f"[{label}] crab hspark door@{session.frame - f0}f (cost {e_sp - st.health}E -> E={st.health}, "
                  f"hx={hop_x}, hf={hop_f}, fy={fire_y}, wc={wcap})", flush=True)
            return wait_ordinary_room(session, ROOM_RED_FISH, settle_frames=320, label=label)
        cap = read_room_tile_type(env, 2, 38)
        if cap not in (0, 8) and k < wcap and st.vertical_direction == 0:
            hold(session, 1, "UP", *(("X",) if k % 6 == 5 else ()), reason=f"{label}_wcap")
        elif st.vertical_direction == 0:
            hold(session, 1, "UP", *(("A",) if k % 2 == 0 else ()), reason=f"{label}_j_rf")
        else:
            hold(session, 1, *air_steer(st.samus_x), reason=f"{label}_air_rf")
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
    # When S>=3 and 68<=E<130, prefer zero-HP jump so R173 Red Fish skips pipe farming completely (-197f net!).
    if not (session.state.super_missiles >= 3 and 68 <= session.state.health < 130):
        hsp_out = _everest_crab_hspark(session, label, f0)
        if hsp_out is not None:
            return hsp_out

    # 0b. Zeni 0-HP r29 -> r27 sc=2 jump straight onto r12 -> Red Fish (~330f dwell, 0 dmg at ANY HP!).
    zero_out = _everest_r27_zero_hp(session, label, f0)
    if zero_out is not None:
        return zero_out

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
    env, snap = session.env, session.env.em.get_state()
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
    snap2, best_cfg, spark_poses = env.em.get_state(), None, frozenset(range(199, 209))
    for coast in (15, 25, 35, 45, 55, 65):
        for aim_names in (("R", "A"), ("UP", "A")):
            env.em.set_state(snap2)
            for b_act, n_act in ((_btns("RIGHT", "B"), 10), (_btns("RIGHT", "B", "A"), 16), (_btns("RIGHT", "B"), coast), (_btns("X"), 1)):
                for _ in range(n_act):
                    env.step(b_act)
            aim = _btns(*aim_names)
            for k in range(103):
                env.step(aim)
                if k > 24 and parse_env_state(env).pose not in spark_poses:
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
        if k > 24 and hold(session, 1, *aim_names, reason=f"{label}_diag_spark").pose not in spark_poses:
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


_RED_FISH_PIPE_MIN_SUPERS = R178_SHIP_SKIP_S + 1  # R174 uses 1S -> R178 arrives S>=2 (Gunship skip, no M gate!)
_RED_FISH_PIPE_MIN_ENERGY = R178_SHIP_SKIP_HP + 3  # R174..177 take 0E; R178 Gunship skip needs E>=65; R185 refills!


def _red_fish_west_steady(
    s: ControllerSession,
    wait_f: int,
    shoot_x: int,
    period: int,
    need_s: int,
    need_e: int,
    limit: int,
    label: str,
) -> bool:
    if wait_f > 0:
        hold(s, wait_f, reason=f"{label}_pipe_wait")
    for f in range(1, max(1, limit - wait_f) + 1):
        st = s.state
        if st.room_id != ROOM_RED_FISH or st.door_transition:
            return False
        if st.super_missiles >= need_s and st.health >= need_e:
            return True
        if st.health <= 10:
            return False
        if st.samus_y > 145:
            hold(s, 8, "LEFT", "A", reason=f"{label}_pipe_out")
            continue
        drops = _drop_xy(s)
        if drops:
            tx = min(125, drops[0][0])
            if st.samus_x < tx - 2:
                hold(s, 1, "RIGHT", reason=f"{label}_scoop_r")
            elif st.samus_x > tx + 2:
                hold(s, 1, "LEFT", reason=f"{label}_scoop_l")
            else:
                hold(s, 1, "L", *(("X",) if f % period == 0 else ()), reason=f"{label}_scoop_s")
        elif st.samus_x > shoot_x + 3:
            hold(s, 1, "LEFT", reason=f"{label}_pos_l")
        elif st.samus_x < shoot_x - 3:
            hold(s, 1, "RIGHT", reason=f"{label}_pos_r")
        elif not st.facing_right:
            hold(s, 1, "RIGHT", reason=f"{label}_face_r")
        else:
            hold(s, 1, "L", *(("X",) if f % period == 0 else ()), reason=f"{label}_shoot_bug")
    return s.state.super_missiles >= need_s and s.state.health >= need_e


def _eval_red_fish_west_worker(env: object, cfg: tuple[int, int, int, int, int, int]) -> int | None:
    """Module-level worker for ``race_map``: returns frames to reach ``(need_s, need_e)`` or None."""
    from super_metroid.routes.skills.race import RolloutSession

    wait_f, shoot_x, period, need_s, need_e, cap = cfg
    p = RolloutSession(env)
    if _red_fish_west_steady(p, wait_f, shoot_x, period, need_s, need_e, cap, "rf_p"):
        return p.frame
    return None


def _topup_red_fish_pipe(
    session: ControllerSession, label: str, *, need_s: int = _RED_FISH_PIPE_MIN_SUPERS, need_e: int = _RED_FISH_PIPE_MIN_ENERGY,
) -> None:
    """Conditional c=8 respawning 0xF1D3 pipe top-up so R178 Landing Site can skip the 1,100f Gunship."""
    from super_metroid.routes.skills.race import RolloutSession, best_line, race_map

    st0 = session.state
    if st0.super_missiles >= need_s and st0.health >= need_e:
        return

    def _run_east_lip(sess: ControllerSession, period: int, limit: int = 360) -> bool:
        """Fast 1-2 wave east-lip Zebbo farm (no jump-over delay; works with both Wave-only 0x1001 and 0x1007)."""
        e_start = sess.state.health
        for f in range(1, limit + 1):
            st = sess.state
            if st.room_id != ROOM_RED_FISH or st.door_transition:
                return False
            if st.super_missiles >= need_s and st.health >= need_e:
                return True
            if st.health < min(12, e_start - 15) or st.samus_y > 152:
                return False
            drops = _drop_xy(sess)
            if drops:
                tx = max(149, min(168, drops[0][0]))
                if st.samus_x < tx - 2:
                    hold(sess, 1, "RIGHT", reason=f"{label}_el_sr")
                elif st.samus_x > tx + 2:
                    hold(sess, 1, "LEFT", reason=f"{label}_el_sl")
                else:
                    hold(sess, 1, "L", *(("X",) if f % period == 0 else ()), reason=f"{label}_el_sc")
            elif st.vertical_direction != 0:
                hold(sess, 1, *(("RIGHT",) if st.samus_x < 156 else ()), reason=f"{label}_el_land")
            elif st.samus_x < 155:
                hold(sess, 1, "RIGHT", reason=f"{label}_el_r")
            elif st.samus_x > 163:
                hold(sess, 1, "LEFT", reason=f"{label}_el_l")
            elif not st.facing_left:
                hold(sess, 1, "LEFT", reason=f"{label}_el_fl")
            else:
                hold(sess, 1, "L", *(("X",) if f % period == 0 else ()), reason=f"{label}_el_sh")
        return sess.state.super_missiles >= need_s and sess.state.health >= need_e

    def _run_west_pipe(sess: ControllerSession) -> None:
        """Hop over c8 pipe onto solid west floor (x<=118) and race parallel RNG-shifted pipe farm."""
        jumped = False
        for f_tp in range(80):
            st = sess.state
            if st.samus_x <= 118 and st.samus_y >= 135 and st.vertical_direction == 0:
                break
            if (not jumped and st.samus_x <= 202 and st.vertical_direction == 0) or (
                148 <= st.samus_x <= 178 and st.vertical_direction == 0 and st.samus_y >= 132
            ):
                hold(sess, 7, "LEFT", "B", "A", reason=f"{label}_jump_pipe")
                jumped = True
            else:
                hold(sess, 1, "LEFT", "B", *(("X",) if f_tp % 5 == 0 else ()), reason=f"{label}_to_pipe")

        # Stage 1: parallel fastcore RNG phase sweep (wait_f x shoot_x x period).
        jobs = [
            (w, sx, p, need_s, need_e, 460)
            for w in range(0, 28, 2)
            for sx in (106, 112, 118)
            for p in (4, 5, 6, 7, 8, 9, 10, 11)
        ]
        outs = race_map(sess, _eval_red_fish_west_worker, jobs)
        hits = sorted((nf, w, sx, p) for (w, sx, p, *_), nf in zip(jobs, outs) if nf is not None)
        if hits:
            best_f = hits[0][0]
            # Stage 2: odd wait_f refinement around top 4 RNG phases.
            fine_set = {
                (w + dw, sx, p, need_s, need_e, best_f)
                for _nf, w, sx, p in hits[:4]
                for dw in (-1, 1)
                if 0 <= w + dw <= 30
            }
            if fine_set:
                fine_jobs = sorted(fine_set)
                fine_outs = race_map(sess, _eval_red_fish_west_worker, fine_jobs)
                hits.extend((nf, w, sx, p) for (w, sx, p, *_), nf in zip(fine_jobs, fine_outs) if nf is not None)
                hits.sort()
            nf_w, wf_w, sx_w, p_w = hits[0]
            _red_fish_west_steady(sess, wf_w, sx_w, p_w, need_s, need_e, nf_w + 10, label)
            return

        env = sess.env
        snap = env.em.get_state()
        best: tuple[int, int, int] | None = None
        try:
            for shoot_x in (112, 106, 117):
                for period in (4, 5, 6, 7, 8, 9, 10, 11):
                    cap = min(760, best[0] - 1) if best is not None else 760
                    if cap <= 20:
                        continue
                    env.em.set_state(snap)
                    env.data.update_ram()
                    p = RolloutSession(env)
                    if _red_fish_west_steady(p, 0, shoot_x, period, need_s, need_e, cap, label):
                        best = (p.frame, shoot_x, period)
        finally:
            env.em.set_state(snap)
            env.data.update_ram()
        if best is None:
            raise TimeoutError(f"{label}: west pipe top-up failed")
        _red_fish_west_steady(sess, 0, best[1], best[2], need_s, need_e, best[0] + 10, label)

    def _try_east(period: int):
        def _play(sess: ControllerSession) -> None:
            if not _run_east_lip(sess, period):
                raise TimeoutError(f"east_lip p={period} missed")
        return _play

    f_start = session.frame
    cands = [
        ("east_p4", _try_east(4)),
        ("east_p5", _try_east(5)),
        ("east_p6", _try_east(6)),
        ("west_pipe", _run_west_pipe),
    ]
    # East lip still needs ~28f to hop across the pipe west, so price that honestly!
    try:
        best_line(
            session,
            cands,
            cost=lambda nf, _st, name: float(nf + (28 if name.startswith("east_") else 0)),
            label=f"{label}_pipe",
        )
        print(
            f"[{label}] pipe top-up +{session.frame - f_start}f -> "
            f"E={session.state.health} M={session.state.missiles} S={session.state.super_missiles}",
            flush=True,
        )
    except TimeoutError:
        print(
            f"[{label}] pipe top-up did not reach E>={need_e},S>={need_s}; "
            f"leaving E={session.state.health},S={session.state.super_missiles}",
            flush=True,
        )


def play_prkd_red_fish_to_caterpillar(session: ControllerSession) -> SuperMetroidState:
    """Row 173: Red Fish Room (0xD104 -> 0xA322) chimney climb + r6 morph tunnel + conditional pipe top-up."""
    from super_metroid.routes.controller_common import check_alive_and_room, is_morph, stand_fully

    label = "prkd_red_fish_to_caterpillar"
    require_room(session, ROOM_RED_FISH, label)
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_beam")

    # 1. Climb the east chimney (c=40..45, east of the r12..13 c34..39 overhang) onto grounded r8/r9 ledge.
    st0 = session.state
    to_ledge_fast = BeamSpec(
        room=ROOM_RED_FISH,
        guide=((st0.samus_x, st0.samus_y), (675, 380), (708, 300), (708, 220), (670, 165), (645, 130), (610, 123), (575, 123)),
        chords=with_pumps(_WEST_CLIMB + ("R+X", "U+X")), goal="region", goal_x=(565, 615), goal_y=(115, 130),
        goal_grounded=True, chunk=2, width=280, per_cell=35, tube=85.0, max_frames=360,
        max_drop=96, miss_cost=20.0, footing_quota=0.25, no_damage=True, smooth=False,
    )
    to_ledge = BeamSpec(
        room=ROOM_RED_FISH,
        guide=((st0.samus_x, st0.samus_y), (675, 380), (708, 300), (708, 220), (670, 165), (645, 130), (610, 123), (575, 123)),
        chords=with_pumps(_WEST_CLIMB + ("R+X", "U+X")), goal="region", goal_x=(555, 610), goal_y=(100, 130),
        goal_grounded=False, chunk=2, width=280, per_cell=35, tube=85.0, max_frames=360,
        max_drop=96, miss_cost=20.0, footing_quota=0.25, no_damage=True, smooth=True,
    )
    try:
        play_beam(session, to_ledge_fast, label=f"{label}_climb")
    except TimeoutError:
        try:
            play_beam(session, to_ledge, label=f"{label}_climb_air")
        except TimeoutError:
            from dataclasses import replace

            try:
                play_beam(session, replace(to_ledge, no_damage=False, max_damage=20, energy_weight=16.0), label=f"{label}_climb_dmg")
            except TimeoutError:
                dmg_cap = min(35, max(20, session.state.health - 10))
                play_beam(session, replace(
                    to_ledge, guide=((session.state.samus_x, session.state.samus_y), (680, 360), (710, 270), (705, 190), (675, 160)),
                    goal_x=(648, 725), goal_y=(120, 185), goal_grounded=False, width=320, tube=90.0,
                    no_damage=False, max_damage=dmg_cap), label=f"{label}_climb_east")
                st_mid = session.state
                play_beam(session, replace(
                    to_ledge, guide=((st_mid.samus_x, st_mid.samus_y), (645, 128), (605, 123), (575, 123)),
                    goal_x=(545, 608), goal_y=(100, 130), goal_grounded=True, width=280, tube=100.0,
                    max_frames=240, no_damage=False, max_damage=dmg_cap), label=f"{label}_climb_ledge")

    # 2. Beam-discovered mockball through the ENTIRE 1-tile r6 tunnel (c14..33, y~104) to x <= 220 (~145f vs ~182f!).
    mb_chords = with_pumps(("-", "L", "R", "A", "L+A", "L+B", "L+A+B", "D", "L+D", "D+A", "L+D+A", "B+A+D", "B+A", "L+B+D", "L+B+A+D"))
    into_tunnel = BeamSpec(
        room=ROOM_RED_FISH,
        guide=((session.state.samus_x, session.state.samus_y), (552, 107), (530, 104), (420, 104), (310, 104), (212, 104)),
        chords=mb_chords, goal="region", goal_x=(195, 220), goal_y=(96, 114),
        chunk=2, width=300, per_cell=50, tube=140.0, max_frames=220,
        watch=((0x0B42, 1),), max_damage=20, energy_weight=12.0, smooth=False,
    )
    try:
        play_beam(session, into_tunnel, label=f"{label}_tunnel")
    except TimeoutError:
        play_beam(session, BeamSpec(
            room=ROOM_RED_FISH, guide=((session.state.samus_x, session.state.samus_y), (552, 107), (530, 104), (490, 104)),
            chords=("-", "L", "R", "A", "L+A", "L+B", "D", "L+D", "D+A", "L+D+A", "R+D", "L+B+A", "R+A"),
            goal="region", goal_x=(470, 515), goal_y=(96, 114), chunk=2, width=320, per_cell=50,
            tube=140.0, max_frames=260, max_damage=20, energy_weight=12.0, smooth=True,
        ), label=f"{label}_tunnel_fb")
    for _ in range(180):
        st = check_alive_and_room(session, (ROOM_RED_FISH,), label=label)
        if st.samus_x <= 215:
            break
        hold(session, 1, "LEFT", "B", "A", reason=f"{label}_roll")
    else:
        raise TimeoutError(f"{label}: stalled in r6 morph tunnel at {session.state}")

    # 3. Fast alternating-UP unmorph (2 rising UP edges keep mx=3 mockball speed!), conditional pipe top-up, probed door sprint!
    for u_i in range(12):
        if not is_morph(session.state.pose) and session.state.pose not in (39, 40):
            break
        hold(session, 1, "LEFT", "B", *(("UP",) if u_i % 2 == 0 else ()), reason=f"{label}_unmorph")
    if is_morph(session.state.pose):
        stand_fully(session, label=f"{label}_stand")
    _topup_red_fish_pipe(session, label)
    if session.state.room_id == ROOM_CATERPILLAR or session.state.door_transition:
        return wait_ordinary_room(session, ROOM_CATERPILLAR, settle_frames=340, label=f"{label}_door")
    if session.state.samus_x <= 215 and session.state.samus_y >= 100:
        from super_metroid.routes.skills.race import RolloutSession

        def _sprint_door(sess: ControllerSession, e_min: int, hx: int = 202, jh: int = 7, sh_f: int = 0) -> bool:
            jumped_p = sess.state.samus_x <= 130 or hx <= 0
            for f in range(92):
                st = sess.state
                if st.room_id == ROOM_CATERPILLAR or st.door_transition:
                    return True
                if st.health < e_min:
                    return False
                if st.samus_y > 145:
                    hold(sess, 6, "LEFT", "A", reason=f"{label}_pipe_exit")
                elif not jumped_p and st.samus_x <= hx and st.vertical_direction == 0:
                    hold(sess, jh, "LEFT", "B", "A", reason=f"{label}_hop_pipe")
                    jumped_p = True
                elif st.vertical_direction == 0 and not st.facing_left:
                    hold(sess, 1, "LEFT", reason=f"{label}_turn_door")
                else:
                    sh = (f == sh_f or f == sh_f + 6 or (st.samus_x <= 125 and f % 5 == 0)) if sh_f > 0 else (f in (0, 1) or f % 5 == 0)
                    pmp = (not sh) and (f % 2 == 1) and st.vertical_direction == 0
                    hold(sess, 1, "LEFT", "B", *(("X",) if sh else ("L",) if pmp else ()), reason=f"{label}_sprint_door")
            return False

        env_d = session.env
        snap_d = env_d.em.get_state()
        e_door = session.state.health
        best_sd: tuple[int, int, int, int, int] | None = None
        try:
            for hx_c in (202, 195, 185, 175, 0):
                for jh_c in ((4, 6, 7) if hx_c else (0,)):
                    for sh_c in (28, 36, 0):
                        env_d.em.set_state(snap_d)
                        env_d.data.update_ram()
                        rp = RolloutSession(env_d)
                        if _sprint_door(rp, e_door, hx_c, jh_c, sh_c):
                            bonus = 10 if (rp.state.pose == 10 and rp.state.momentum_x >= 2) else 0
                            cand = (rp.frame - bonus, rp.frame, hx_c, jh_c, sh_c)
                            if best_sd is None or cand < best_sd:
                                best_sd = cand
        finally:
            env_d.em.set_state(snap_d)
            env_d.data.update_ram()
        if best_sd is not None and _sprint_door(session, e_door, best_sd[2], best_sd[3], best_sd[4]):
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
    for u_i in range(12):
        if not is_morph(session.state.pose) and session.state.pose not in (39, 40):
            break
        hold(session, 1, "LEFT", "B", *(("UP",) if u_i % 2 == 0 else ()), reason=f"{label}_unmorph")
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


