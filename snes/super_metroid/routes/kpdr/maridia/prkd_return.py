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
from super_metroid.routes.skills.beam import BeamSpec, play_beam, play_door_leg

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


def play_prkd_precious_return(session: ControllerSession) -> SuperMetroidState:
    """PRKD Row 164 (0xD78F -> 0xD72A): wall-jump climb up Precious Room to Colosseum."""
    label = "prkd_precious_return"
    require_room(session, ROOM_PRECIOUS, label)
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_beam")
    # Leg 1: climb onto middle platform (r=23, c=6..9, x=96..159, y=347).
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=ROOM_PRECIOUS,
            guide=((st.samus_x, st.samus_y), (110, 620), (140, 500), (110, 400), (128, 347)),
            chords=_WEST_CLIMB,
            goal_x=(92, 164),
            goal_y=(332, 360),
            goal_grounded=True,
            chunk=3,
            width=260,
            per_cell=35,
            tube=130.0,
            max_frames=450,
            max_drop=64,
            miss_cost=30.0,
            footing_quota=0.25,
            no_damage=True,
            smooth=True,
        ),
        label=f"{label}_mid",
    )
    # Leg 2: climb through r=14 gap up to top-left Colosseum blue door (x=8, y=139).
    st = session.state
    spec = BeamSpec(
        room=ROOM_PRECIOUS,
        guide=((st.samus_x, st.samus_y), (80, 290), (80, 210), (75, 139), (12, 139)),
        chords=_WEST_CLIMB,
        goal="door",
        goal_x=(0, 38),
        goal_y=(90, 175),
        chunk=3,
        width=280,
        per_cell=35,
        tube=120.0,
        max_frames=500,
        max_drop=64,
        miss_cost=30.0,
        footing_quota=0.25,
        no_damage=True,
        smooth=True,
    )
    return play_door_leg(session, (spec,), ROOM_COLOSSEUM, label=label, settle_frames=320)


def play_prkd_colosseum_return(session: ControllerSession) -> SuperMetroidState:
    """PRKD Row 165 (0xD72A -> 0xD913): fast high crossing + under-P4 chimney climb without Space Jump."""
    label = "prkd_colosseum_return"
    require_room(session, ROOM_COLOSSEUM, label)
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_beam")
    wj_chords = ("-", "L", "R", "A", "L+A", "R+A", "L+B", "L+A+B", "R+A+B")
    shoot_chords = _WEST_CLIMB
    iframe = (0x18A8, 16)

    def _col_beam(
        tag: str,
        pts: tuple[tuple[int, int], ...],
        gx: tuple[int, int],
        gy: tuple[int, int],
        mf: int,
        md: int,
        tb: float,
        *,
        width: int = 240,
        per_cell: int = 35,
        chords: tuple[str, ...] = shoot_chords,
        grounded: bool = True,
        chunk: int = 2,
        watch: tuple[tuple[int, int], ...] = (),
        no_damage: bool = False,
        max_damage: int = 15,
        energy_weight: float = 8.0,
        miss_cost: float = 18.0,
    ) -> None:
        st = session.state
        play_beam(
            session,
            BeamSpec(
                room=ROOM_COLOSSEUM,
                guide=((st.samus_x, st.samus_y),) + pts,
                chords=chords,
                goal_x=gx,
                goal_y=gy,
                goal_grounded=grounded,
                chunk=chunk,
                width=width,
                per_cell=per_cell,
                tube=tb,
                max_frames=mf,
                max_drop=md,
                miss_cost=miss_cost,
                footing_quota=0.25,
                no_damage=no_damage,
                max_damage=0 if no_damage else max_damage,
                energy_weight=energy_weight,
                watch=watch,
                smooth=True,
            ),
            label=f"{label}_{tag}",
        )

    # 1. Fast zero-damage P1 climb (chunk=2, ~114f) -> P2 crossing (allows right-facing c81 spike-boost, ~180f).
    try:
        _col_beam(
            "p1",
            ((1680, 310), (1565, 220), (1552, 139), (1512, 107)),
            (1484, 1544), (88, 122), 200, 160, 190.0,
            width=240, watch=((0x109E, 64),), no_damage=True, chunk=2,
        )
    except (RuntimeError, TimeoutError):
        _col_beam("p1_fb", ((1640, 320), (1580, 210), (1512, 107)), (1484, 1544), (92, 122), 340, 180, 200.0, width=260, chunk=3)

    p2_ok = False
    if session.state.health >= 70:
        try:
            _col_beam(
                "p2_boost", ((1350, 115), (1210, 145), (1120, 130), (1032, 107)),
                (1004, 1064), (88, 122), 240, 190, 220.0, width=280,
                watch=((0x101E, 64), (0x105E, 64), iframe), max_damage=15, energy_weight=0.5, miss_cost=14.0, chunk=2,
            )
            p2_ok = True
        except (RuntimeError, TimeoutError):
            p2_ok = False
    if not p2_ok:
        _col_beam(
            "p2", ((1350, 120), (1180, 150), (1032, 107)), (1004, 1064), (88, 122), 280, 190, 220.0,
            width=260, watch=((0x101E, 64), (0x105E, 64), iframe), max_damage=15, energy_weight=4.0, chunk=3,
        )

    # 2. Fast P2 -> c34 via c54 spike-boost UNDER P3 into c35..42 shaft (~215f vs 273f over P3!).
    # Only taken when E >= 90 so even a second boost at c26 still leaves E >= 75 into Mt. Everest.
    at_c34 = False
    if session.state.health >= 90:
        try:
            _col_beam(
                "p2_under_p3",
                ((940, 150), (870, 290), (740, 310), (600, 330)),
                (565, 625), (250, 395), 180, 0, 220.0,
                width=280, chords=wj_chords, grounded=False, chunk=2,
                watch=(iframe,), max_damage=15, energy_weight=0.2,
            )
            _col_beam(
                "shaft_to_c34",
                ((600, 250), (600, 150), (548, 139)),
                (536, 562), (105, 154), 160, 120, 170.0,
                width=260, chords=shoot_chords, grounded=True, chunk=2,
                watch=((0x0FDE, 64),), no_damage=True,
            )
            at_c34 = True
        except (RuntimeError, TimeoutError):
            at_c34 = False

    if not at_c34:
        # Fallback: high zero-damage P2 -> P3 via c54 west wall-kick (or floor climb), then P3 -> c34.
        try:
            _col_beam(
                "p3_wj",
                ((940, 120), (855, 250), (775, 160), (704, 107)),
                (684, 738), (88, 122), 240, 210, 210.0,
                width=240, chords=wj_chords, chunk=2, no_damage=True,
            )
        except (RuntimeError, TimeoutError):
            _col_beam("p3_land", ((900, 140), (780, 260), (736, 395)), (716, 764), (380, 410), 260, 0, 240.0, width=260, chunk=3)
            _col_beam("p3_top", ((760, 310), (760, 200), (712, 107)), (684, 744), (92, 122), 340, 180, 200.0, width=260, chunk=3)

    # 3. Fast c34 -> c26 spike-boost into c3..c12 chimney -> Halfie Climb door (~238f vs ~340f!).
    try:
        if not at_c34:
            _col_beam(
                "c34",
                ((620, 110), (548, 139)),
                (536, 562), (105, 154), 120, 120, 160.0,
                width=200, watch=((0x0FDE, 64),), no_damage=True, chunk=2,
            )
        boosted_chim = False
        if session.state.health >= 65:
            try:
                _col_beam(
                    "c34_boost_chim",
                    ((460, 175), (424, 235), (280, 210), (200, 310), (140, 290)),
                    (72, 145), (200, 365), 190, 260, 240.0,
                    width=340, per_cell=50, chords=wj_chords, grounded=False, chunk=2,
                    watch=(iframe,), max_damage=15, energy_weight=0.2, miss_cost=10.0,
                )
                boosted_chim = True
            except (RuntimeError, TimeoutError):
                boosted_chim = False
        if not boosted_chim:
            _col_beam(
                "under_p4",
                ((440, 175), (320, 340), (240, 355), (140, 320)),
                (72, 184), (200, 385), 220, 0, 230.0,
                width=240, chords=wj_chords, grounded=False, no_damage=True, chunk=3,
            )
        st = session.state
        chim_door = BeamSpec(
            room=ROOM_COLOSSEUM,
            guide=((st.samus_x, st.samus_y), (125, 220), (125, 160), (80, 139), (12, 139)),
            chords=shoot_chords,
            goal="door",
            goal_x=(0, 38),
            goal_y=(90, 175),
            chunk=2,
            width=260,
            per_cell=35,
            tube=160.0,
            max_frames=180,
            max_drop=130,
            miss_cost=16.0,
            footing_quota=0.25,
            no_damage=True,
            watch=((0x0F9E, 64),),
            smooth=True,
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
            room=ROOM_COLOSSEUM,
            guide=((st.samus_x, st.samus_y), (110, 139), (12, 139)),
            chords=shoot_chords,
            goal="door",
            goal_x=(0, 38),
            goal_y=(90, 175),
            chunk=3,
            width=220,
            per_cell=35,
            tube=120.0,
            max_frames=260,
            max_damage=15,
            energy_weight=8.0,
            smooth=True,
        )
        return play_door_leg(session, (fallback_door,), ROOM_HALFIE_CLIMB, label=label, settle_frames=320)


def play_prkd_halfie_to_botwoon_etank(session: ControllerSession) -> SuperMetroidState:
    """PRKD Row 166 (0xD913 -> 0xD7E4): drop down Halfie Climb to bottom-left Botwoon E-Tank door."""
    label = "prkd_halfie_to_etank"
    require_room(session, ROOM_HALFIE_CLIMB, label)
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_beam")
    st = session.state
    spec = BeamSpec(
        room=ROOM_HALFIE_CLIMB,
        guide=(
            (st.samus_x, st.samus_y),
            (150, 170),
            (115, 290),
            (115, 440),
            (115, 580),
            (80, 651),
            (12, 651),
        ),
        chords=_WEST_CLIMB,
        goal="door",
        goal_x=(0, 38),
        goal_y=(600, 690),
        chunk=3,
        width=240,
        per_cell=35,
        tube=130.0,
        max_frames=400,
        no_damage=True,
        smooth=True,
    )
    return play_door_leg(
        session,
        (spec,),
        ROOM_BOTWOON_ETANK,
        label=label,
        settle_frames=320,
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

    # Fast path: probe whether continuous LEFT+B (with optional 0..9f LEFT walk phase align) clears x~1349 speed blocks.
    env = session.env
    snap0 = env.em.get_state()
    best_direct: tuple[int, int, bool] | None = None
    try:
        for use_x in (True, False):
            for pre_l in range(0, 10):
                env.em.set_state(snap0)
                env.data.update_ram()
                p = RolloutSession(env)
                for f_p in range(130):
                    st_p = p.state
                    if st_p.samus_x <= 1250:
                        cand = (p.frame, pre_l, use_x)
                        if best_direct is None or cand < best_direct:
                            best_direct = cand
                        break
                    if st_p.vertical_direction == 0 and not st_p.facing_left:
                        hold(p, 1, "LEFT", reason="p")
                    elif f_p < pre_l:
                        hold(p, 1, "LEFT", *(("X",) if use_x else ()), reason="p")
                    else:
                        hold(p, 1, "LEFT", "B", *(("X",) if use_x else ()), reason="p")
            if best_direct is not None and best_direct[1] <= 2:
                break
    finally:
        env.em.set_state(snap0)
        env.data.update_ram()

    if best_direct is not None:
        _, pre_l, use_x = best_direct
        hopped = False
        released = not use_x
        for f in range(360):
            st = session.state
            if st.room_id == ROOM_BOTWOON or st.door_transition:
                return wait_ordinary_room(session, ROOM_BOTWOON, settle_frames=320, label=label)
            if st.vertical_direction == 0 and not st.facing_left:
                hold(session, 1, "LEFT", reason=f"{label}_turn")
                continue
            if f < pre_l:
                hold(session, 1, "LEFT", *(("X",) if use_x else ()), reason=f"{label}_align")
                continue
            if st.samus_x <= 115 and st.samus_y > 145 and st.vertical_direction == 0:
                hold(session, 4 if not hopped else 12, "LEFT", "B", "A", reason=f"{label}_hop_door")
                hopped = True
                continue
            if not released and st.samus_x <= 420:
                hold(session, 1, "LEFT", "B", reason=f"{label}_release_charge")
                released = True
                continue
            shoot = (not released) or (160 <= st.samus_x <= 320 and f % 6 == 0) or (st.samus_x <= 150 and f % 7 == 0)
            hold(session, 1, "LEFT", "B", *(("X",) if shoot else ()), reason=f"{label}_sprint")
        raise TimeoutError(f"{label}: direct blue sprint failed to reach Botwoon: {session.state}")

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
    hopped = False
    released = False
    for f in range(420):
        st = session.state
        if st.room_id == ROOM_BOTWOON or st.door_transition:
            return wait_ordinary_room(session, ROOM_BOTWOON, settle_frames=320, label=label)
        if st.samus_x <= 115 and st.samus_y > 145 and st.vertical_direction == 0:
            hold(session, 4 if not hopped else 12, "LEFT", "B", "A", reason=f"{label}_hop_door")
            hopped = True
        elif not released and st.samus_x <= 420:
            hold(session, 1, "LEFT", "B", reason=f"{label}_release_charge")
            released = True
        else:
            shoot = (not released) or (160 <= st.samus_x <= 320 and f % 6 == 0) or (st.samus_x <= 150 and f % 7 == 0)
            hold(session, 1, "LEFT", "B", *(("X",) if shoot else ()), reason=f"{label}_sprint")
    raise TimeoutError(f"{label}: failed to reach Botwoon room: {session.state}")


def play_prkd_botwoon_room_return(session: ControllerSession) -> SuperMetroidState:
    """PRKD Row 168 (0xD95E -> 0xD617): fast probed west sprint across Botwoon's room to Botwoon Hallway."""
    from super_metroid.routes.skills.race import RolloutSession

    label = "prkd_botwoon_room_return"
    require_room(session, ROOM_BOTWOON, label)
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_beam")

    def _run(sess: ControllerSession, pump: bool, hop_x: int, jh: int, limit: int) -> bool:
        hopped = False
        fired = False
        for f in range(limit):
            st = sess.state
            if st.room_id == ROOM_BOTWOON_HALLWAY or st.door_transition:
                return True
            if st.vertical_direction == 0 and not st.facing_left:
                hold(sess, 1, "LEFT", reason=f"{label}_turn")
            elif st.samus_x <= hop_x and st.samus_y > 145 and st.vertical_direction == 0:
                hold(sess, jh if not hopped else 12, "LEFT", "B", "A", reason=f"{label}_hop_west")
                hopped = True
            elif not fired and st.samus_x <= 340:
                hold(sess, 1, "LEFT", "B", "X", reason=f"{label}_shoot_early")
                fired = True
            elif st.samus_x <= 150 and f % 7 == 0:
                hold(sess, 1, "LEFT", "B", "X", reason=f"{label}_shoot_door")
            else:
                hold(sess, 1, "LEFT", "B", *(("L",) if (pump and f % 2 == 0) else ()), reason=f"{label}_sprint")
        return False

    env = session.env
    snap = env.em.get_state()
    best: tuple[int, bool, int, int] = (999, False, 100, 8)
    try:
        for pump in (True, False):
            for hop_x in (85, 95, 105):
                for jh in (6, 8, 10):
                    env.em.set_state(snap)
                    env.data.update_ram()
                    p = RolloutSession(env)
                    if _run(p, pump, hop_x, jh, min(220, best[0])):
                        best = (p.frame, pump, hop_x, jh)
    finally:
        env.em.set_state(snap)
        env.data.update_ram()

    _, pump, hop_x, jh = best
    if _run(session, pump, hop_x, jh, 360):
        return wait_ordinary_room(session, ROOM_BOTWOON_HALLWAY, settle_frames=320, label=label)
    raise TimeoutError(f"{label}: failed to reach Botwoon Hallway: {session.state}")


def play_prkd_botwoon_hallway_return(session: ControllerSession) -> SuperMetroidState:
    """PRKD Row 169 (0xD617 -> 0xD5A7): break c48, drop c44..47 crumble, Speed Boost through c15, exit floor hatch."""
    label = "prkd_botwoon_hallway_return"
    require_room(session, ROOM_BOTWOON_HALLWAY, label)
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_beam")
    # 1. Beam-hop over c54..57 pit, shoot c48 shot blocks, and drop through r10 c44..47 crumble blocks to (728, 203).
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=ROOM_BOTWOON_HALLWAY,
            guide=((st.samus_x, st.samus_y), (890, 136), (800, 139), (728, 139), (728, 203)),
            chords=_WEST_CLIMB,
            goal_x=(696, 760),
            goal_y=(185, 212),
            goal_grounded=True,
            chunk=3,
            width=220,
            per_cell=30,
            tube=100.0,
            max_frames=240,
            no_damage=True,
            smooth=True,
        ),
        label=f"{label}_drop_c44",
    )
    # 2. Sprint west from c44 (x~728) through c36/c25 shot blocks and c15 speed blocks!
    for f in range(280):
        st = session.state
        if st.samus_x <= 225:
            break
        hold(session, 1, "LEFT", "B", *(("X",) if f % 6 == 2 else ()), reason=f"{label}_boost_west")
    else:
        raise TimeoutError(f"{label}: failed to break c15 speed blocks: {session.state}")
    # 3. Leg A: shoot r10 c11..14 + r7..9 c10 and cross west over c10 into the c6..9 shaft (x<=152, y<=170).
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=ROOM_BOTWOON_HALLWAY,
            guide=((st.samus_x, st.samus_y), (200, 140), (132, 135)),
            chords=_WEST_CLIMB + ("U", "U+X", "U+A+X"),
            goal_x=(105, 152),
            goal_y=(90, 185),
            chunk=3,
            width=260,
            per_cell=35,
            tube=120.0,
            max_frames=240,
            watch=((0x10002 + 2 * (10 * 64 + 11), 0x1000), (0x10002 + 2 * (8 * 64 + 10), 0x1000)),
            reward=(
                (0x10002 + 2 * (10 * 64 + 11), 0x1000, 0, 100.0),
                (0x10002 + 2 * (8 * 64 + 10), 0x1000, 0, 120.0),
            ),
            no_damage=True,
            smooth=True,
        ),
        label=f"{label}_over_c10",
    )
    # 4. Shoot floor hatch r13 c6..9 (BHHH) and drop straight into Aqueduct (0xD5A7).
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
    """PRKD Row 170 (0xD5A7 -> 0xD1A3): tight hop onto r7, 1-bomb dodge, standing-unmorph drop to Crab Shaft."""
    from super_metroid.routes.controller_common import is_morph

    label = "prkd_aqueduct_return"
    require_room(session, ROOM_AQUEDUCT, label)
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_beam")
    # 1. Tight hop LEFT on r=8 landing straight onto r7 c2..5 (x<=68, y<=98).
    hopped = False
    for _ in range(70):
        st = session.state
        if st.samus_x <= 68 and st.vertical_direction == 0 and st.samus_y <= 98:
            break
        if st.vertical_direction == 0 and not hopped and st.samus_x <= 120:
            hold(session, 5 if st.samus_y <= 115 else 14, "LEFT", "B", "A", reason=f"{label}_hop_r7")
            hopped = True
        elif st.vertical_direction == 0 and st.samus_y >= 115:
            hold(session, 14, "LEFT", "B", "A", reason=f"{label}_hop_r7_fb")
        else:
            hold(session, 1, "LEFT", "B", reason=f"{label}_to_r7")
    # 2. Fast morph, lay ONE bomb at x<=62, dodge east to x=72..76 (avoids bomb bounce), drop through r7 c2..3.
    for _ in range(12):
        if is_morph(session.state.pose):
            break
        hold(session, 1, "DOWN", reason=f"{label}_morph")
        if is_morph(session.state.pose):
            break
        hold(session, 1, "LEFT", reason=f"{label}_morph_w")
    for _ in range(25):
        if session.state.samus_x <= 62:
            break
        hold(session, 1, "LEFT", reason=f"{label}_to_g5")
    hold(session, 1, "X", reason=f"{label}_bomb")
    f_bomb = session.frame
    for _ in range(140):
        st = session.state
        if st.samus_y >= 168:
            break
        age = session.frame - f_bomb
        if read_room_tile_type(session.env, 7, 2) == 0 or read_room_tile_type(session.env, 7, 3) == 0 or age >= 50:
            if st.samus_x > 52:
                hold(session, 1, "LEFT", reason=f"{label}_hole_l")
            elif st.samus_x < 44:
                hold(session, 1, "RIGHT", reason=f"{label}_hole_r")
            else:
                hold(session, 1, reason=f"{label}_drop_hole")
        elif age > 72:
            if st.samus_x > 52:
                hold(session, 1, "LEFT", reason=f"{label}_rb_l")
            else:
                hold(session, 1, "X", reason=f"{label}_rb")
                f_bomb = session.frame
        else:
            if st.samus_x < 72:
                hold(session, 1, "RIGHT", reason=f"{label}_dodge_r")
            elif st.samus_x > 76:
                hold(session, 1, "LEFT", reason=f"{label}_dodge_l")
            else:
                hold(session, 1, reason=f"{label}_wait_b")
    # 3. Unmorph to standing in c2..4 shaft (no morph-ball bounce on r13/r17!), sprint to c7..8 crumble, exit west!
    for _ in range(8):
        if not is_morph(session.state.pose) and session.state.pose not in (39, 40):
            break
        hold(session, 1, "UP", reason=f"{label}_unmorph_shaft")
    for f in range(280):
        st = session.state
        if st.room_id == ROOM_CRAB_SHAFT or st.door_transition:
            return wait_ordinary_room(session, ROOM_CRAB_SHAFT, settle_frames=320, label=label)
        if is_morph(st.pose):
            hold(session, 1, "UP", reason=f"{label}_unmorph_fb")
        elif st.samus_y >= 262:
            hold(
                session, 1, "LEFT", "B",
                *(("X",) if st.samus_y >= 295 and f % 5 == 0 else ()),
                reason=f"{label}_west_door",
            )
        elif st.samus_x < 123:
            hold(session, 1, "RIGHT", "B", reason=f"{label}_align_r")
        elif st.samus_x > 133:
            hold(session, 1, "LEFT", "B", reason=f"{label}_align_l")
        else:
            hold(session, 1, reason=f"{label}_drop")
    raise TimeoutError(f"{label}: failed to reach Crab Shaft: {session.state}")


def play_prkd_crab_shaft_return(session: ControllerSession) -> SuperMetroidState:
    """PRKD Row 171 (0xD1A3 -> 0xD0B9): sprint west, climb c7..8 shaft (shoot r42 BH), exit west to Mt. Everest."""
    label = "prkd_crab_shaft_return"
    require_room(session, ROOM_CRAB_SHAFT, label)
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_beam")
    # 1. Run west along bottom corridor (shooting crabs) to x<=185 before handing off to chunk=2 beam climb.
    for f in range(180):
        st = session.state
        if st.samus_x <= 185 and st.vertical_direction == 0:
            break
        hold(session, 1, "LEFT", "B", *(("X",) if f % 7 == 2 else ()), reason=f"{label}_west")
    # 2. Beam-search up the staggered c7..8 shaft (shooting r42 BH with Wave Beam) and out the west door to Mt. Everest.
    st = session.state
    spec = BeamSpec(
        room=ROOM_CRAB_SHAFT,
        guide=(
            (st.samus_x, st.samus_y),
            (120, 860),
            (136, 760),
            (128, 651),
            (12, 651),
        ),
        chords=_WEST_CLIMB + ("U", "U+X", "U+A+X", "D", "D+A", "L+D", "R+D"),
        goal="door",
        goal_x=(0, 38),
        goal_y=(600, 690),
        chunk=2,
        width=280,
        per_cell=40,
        tube=115.0,
        max_frames=360,
        watch=((0x10002 + 2 * (42 * 32 + 7), 0x1000),),
        reward=((0x10002 + 2 * (42 * 32 + 7), 0x1000, 0, 140.0),),
        max_drop=64,
        miss_cost=30.0,
        footing_quota=0.25,
        no_damage=True,
        smooth=True,
    )
    return play_door_leg(
        session,
        (spec,),
        ROOM_EVEREST,
        label=label,
        settle_frames=320,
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


def _grab_floor_drop(session: ControllerSession, label: str, max_f: int = 120) -> bool:
    e0 = session.state.health
    for _ in range(max_f):
        if session.state.health > e0:
            return True
        drops = _drop_xy(session)
        if drops:
            px, py = drops[0]
            sx, sy = session.state.samus_x, session.state.samus_y
            if abs(px - sx) > 6:
                hold(session, 1, "RIGHT" if px > sx else "LEFT", reason=f"{label}_gr")
            elif py < sy - 16 and session.state.vertical_direction == 0:
                hold(session, 16, "A", reason=f"{label}_gj")
            elif py > sy + 8:
                hold(session, 1, "DOWN", reason=f"{label}_gd")
            else:
                hold(session, 1, reason=f"{label}_gw")
        else:
            hold(session, 1, reason=f"{label}_gw0")
    return session.state.health > e0


def _farm_floor_scisers(session: ControllerSession, label: str) -> None:
    """Low-HP farm on the bottom floor: bump below 30 HP so $86:F106 locks Big Energy drops, kill s9 then s6."""
    sciser = lambda slot, off: _u16(session, 0x0F78 + slot * 0x40 + off)
    for _ in range(60):
        if session.state.health < 30:
            break
        hold(session, 1, "RIGHT" if sciser(9, 2) > session.state.samus_x else "LEFT", reason=f"{label}_bump9")
    for _ in range(90):
        if abs(sciser(9, 2) - session.state.samus_x) <= 45:
            break
        hold(session, 1, "RIGHT" if sciser(9, 2) > session.state.samus_x else "LEFT", reason=f"{label}_walk9")
    for f in range(90):
        if sciser(9, 0x14) == 0:
            break
        hold(
            session, 1, "RIGHT" if sciser(9, 2) > session.state.samus_x else "LEFT", "DOWN",
            *(("X",) if f % 8 == 2 else ()), reason=f"{label}_k9",
        )
    _grab_floor_drop(session, label)
    for _ in range(120):
        if session.state.samus_x <= 820:
            break
        hold(session, 1, "LEFT", "B", reason=f"{label}_to6")
    for f in range(120):
        if sciser(6, 0x14) == 0:
            break
        ex, ey = sciser(6, 2), sciser(6, 6)
        sx, sy = session.state.samus_x, session.state.samus_y
        if abs(ex - sx) > 90:
            hold(session, 1, "LEFT" if ex < sx else "RIGHT", reason=f"{label}_a6")
        elif ey < sy - 25 and abs(ex - sx) <= 20:
            hold(session, 1, "UP", *(("X",) if f % 8 == 2 else ()), reason=f"{label}_k6u")
        else:
            hold(
                session, 1, "LEFT" if ex < sx else "RIGHT",
                *(("R",) if ey < sy - 18 else ()),
                *(("X",) if f % 8 == 2 else ()),
                reason=f"{label}_k6",
            )
    _grab_floor_drop(session, label)


def _farm_hill_scisers(session: ControllerSession, label: str, need: int) -> None:
    """On the left hill lay 1 PB to kill s8+s10 and take their Big Energy drops until E >= ``need``."""
    from super_metroid.routes.controller_common import morph_pose_confirmed, select_weapon, unmorph

    select_weapon(session, 3)
    morph_pose_confirmed(session, label=f"{label}_m")
    hold(session, 1, "X", reason=f"{label}_pb")
    hold(session, 1, "Y", reason=f"{label}_b")
    unmorph(session)
    hold(session, 105, reason=f"{label}_pb_wait")
    for _ in range(240):
        drops = _drop_xy(session)
        if session.state.health >= need or not drops:
            break
        sx, sy = session.state.samus_x, session.state.samus_y
        px, py = min(drops, key=lambda p: abs(p[0] - sx))
        d = "RIGHT" if px > sx else "LEFT"
        # Hop over the west chimney gap (x in 360..425) when crossing between hills.
        if ((d == "LEFT" and 410 <= sx <= 450) or (d == "RIGHT" and 330 <= sx <= 375)) and session.state.vertical_direction == 0:
            hold(session, 16, d, "B", "A", reason=f"{label}_grab_hop")
        elif abs(px - sx) > 6:
            hold(session, 1, d, "B", reason=f"{label}_grab8")
        elif py < sy - 16 and session.state.vertical_direction == 0:
            hold(session, 14, "A", reason=f"{label}_grab8_j")
        else:
            hold(session, 1, reason=f"{label}_grab8_w")


def _climb_west_chimney(session: ControllerSession, label: str) -> None:
    """Wall-kick up the west chimney (c22..25) from the floor to y <= 540, then land on the left hill."""
    for f in range(220):
        if session.state.samus_x <= 400 and session.state.samus_y >= 880:
            break
        hold(session, 1, "LEFT", "B", *(("A",) if f % 32 < 10 and session.state.vertical_direction == 0 else ()), reason=f"{label}_to_wch")
    d = "RIGHT"
    hold(session, 24, "RIGHT", "B", "A", reason=f"{label}_j0")
    prev_x = -1
    touch = 0
    for _ in range(260):
        st = session.state
        if st.samus_y <= 540:
            break
        if st.vertical_direction == 0 and st.velocity_y == 0:
            d = "RIGHT" if st.samus_x < 385 else "LEFT"
            hold(session, 22, d, "B", "A", reason=f"{label}_rj")
            touch = 0
            prev_x = -1
            continue
        touch = touch + 1 if st.samus_x == prev_x else 0
        prev_x = st.samus_x
        if st.pose == 83 or (touch >= 2 and d == "RIGHT"):
            if st.pose != 83:
                hold(session, 2, "LEFT", reason=f"{label}_lr")
            hold(session, 2, "LEFT", "A", reason=f"{label}_kr")
            d = "LEFT"
            hold(session, 12, d, "B", "A", reason=f"{label}_fr")
            touch = 0
            prev_x = -1
        elif st.pose == 84 or (touch >= 2 and d == "LEFT"):
            if st.pose != 84:
                hold(session, 2, "RIGHT", reason=f"{label}_ll")
            hold(session, 2, "RIGHT", "A", reason=f"{label}_kl")
            d = "RIGHT"
            hold(session, 12, d, "B", "A", reason=f"{label}_fl")
            touch = 0
            prev_x = -1
        else:
            hold(session, 1, d, "B", "A", reason=f"{label}_s")
    for _ in range(70):
        if session.state.vertical_direction == 0 and session.state.samus_x >= 440 and session.state.samus_y <= 620:
            break
        hold(session, 1, "RIGHT", "B", reason=f"{label}_land_lh")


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


def play_prkd_everest_to_red_fish(session: ControllerSession) -> SuperMetroidState:
    """PRKD Row 172 (0xD0B9 -> 0xD104): fast r29 leftward short-charge + UP-LEFT spark to Red Fish.

    Falls back to the upper-pyramid / floor + Sciser farm + r24 rightward spark route when E < 45
    or if the r29 spark search finds no landing.
    """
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

    # 0. Fast r29 leftward short-charge + midair UP-LEFT diagonal spark (~665f vs 1,081f).
    if session.state.health >= _DIAG_SPARK_ENERGY:
        fast_out = _everest_r29_fast_spark(session, label, f0)
        if fast_out is not None:
            return fast_out

    # 1. When Samus already has enough energy for the r24->r12 spark, hop straight across
    # the upper pyramids (r27 -> P2 -> P3 -> r24) without dropping to the Sciser floor.
    reached_r24 = False
    if session.state.health >= _DIAG_SPARK_ENERGY:
        st = session.state
        try:
            play_beam(
                session,
                BeamSpec(
                    room=ROOM_EVEREST,
                    guide=((st.samus_x, st.samus_y), (1380, 260), (1184, 411), (1008, 700), (760, 683)),
                    chords=_WEST_CLIMB,
                    goal_x=(720, 810),
                    goal_y=(650, 710),
                    goal_grounded=True,
                    chunk=3,
                    width=280,
                    per_cell=35,
                    tube=220.0,
                    max_frames=360,
                    no_damage=True,
                    smooth=True,
                ),
                label=f"{label}_p2",
            )
            st = session.state
            play_beam(
                session,
                BeamSpec(
                    room=ROOM_EVEREST,
                    guide=((st.samus_x, st.samus_y), (620, 620), (504, 555), (380, 460), (360, 390), (200, 363)),
                    chords=_WEST_CLIMB,
                    goal_x=(120, 210),
                    goal_y=(348, 378),
                    goal_grounded=True,
                    chunk=3,
                    width=320,
                    per_cell=35,
                    tube=200.0,
                    max_frames=360,
                    max_drop=120,
                    miss_cost=20.0,
                    footing_quota=0.25,
                    no_damage=True,
                    smooth=True,
                ),
                label=f"{label}_to_r24",
            )
            reached_r24 = True
        except (RuntimeError, TimeoutError) as exc:
            print(f"[{label}] upper-pyramid climb failed ({exc}); falling back to floor route", flush=True)

    if not reached_r24:
        dropped = False
        if session.state.health >= _DIAG_SPARK_ENERGY:
            st = session.state
            try:
                play_beam(
                    session,
                    BeamSpec(
                        room=ROOM_EVEREST,
                        guide=((st.samus_x, st.samus_y), (1400, 400), (1150, 760), (950, 935), (800, 940)),
                        chords=_WEST_CLIMB,
                        goal_x=(600, 950),
                        goal_y=(920, 960),
                        goal_grounded=True,
                        chunk=3,
                        width=260,
                        per_cell=30,
                        tube=200.0,
                        max_frames=450,
                        no_damage=True,
                        smooth=True,
                    ),
                    label=f"{label}_drop",
                )
                dropped = True
            except (RuntimeError, TimeoutError) as exc:
                print(f"[{label}] clean drop search failed ({exc}); running off the ledge", flush=True)
        for _ in range(0 if dropped else 280):
            if session.state.samus_x <= 950 and session.state.samus_y >= 920 and session.state.vertical_direction == 0:
                break
            hold(session, 1, "LEFT", "B", reason=f"{label}_drop")
        stage("floor")
        if session.state.health < _DIAG_SPARK_ENERGY:
            # Low-HP line (v2): farm Big Energy drops, wall-kick the chimney and climb on from the left hill.
            print(f"[{label}] E={session.state.health} < {_DIAG_SPARK_ENERGY}: Sciser farm for the diagonal spark", flush=True)
            _farm_floor_scisers(session, label)
            stage("floor farm")
            _climb_west_chimney(session, label)
            stage("chimney")
            if session.state.health < _DIAG_SPARK_ENERGY:
                _farm_hill_scisers(session, label, _DIAG_SPARK_ENERGY)
                stage("hill farm")
            st = session.state
            guide = ((st.samus_x, st.samus_y), (385, 760), (385, 580), (385, 440), (300, 370), (200, 363))
            max_frames, width = 460, 260
        else:
            st = session.state
            floor = tuple(pt for pt in ((600, 940), (450, 940)) if st.samus_x > pt[0] + 20)
            guide = ((st.samus_x, st.samus_y),) + floor + ((385, 900), (385, 760), (385, 580), (385, 440), (300, 370), (200, 363))
            max_frames, width = 900, 300
        # 3. Beam-climb up c22..25 + slope onto r24 flat runway (x=120..260, y=363).
        play_beam(
            session,
            BeamSpec(
                room=ROOM_EVEREST,
                guide=guide,
                chords=_WEST_CLIMB,
                goal_x=(120, 260),
                goal_y=(348, 378),
                goal_grounded=True,
                chunk=3,
                width=width,
                per_cell=35,
                tube=160.0,
                max_frames=max_frames,
                max_drop=96,
                miss_cost=25.0,
                footing_quota=0.25,
                no_damage=True,
                smooth=True,
            ),
            label=f"{label}_to_r24",
        )
    stage("to_r24")
    # 4. Walk west to c10 wall (x<=178) on r24, search short-charge RIGHT down the r24..28 slope, store spark!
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
    # Stand up from crouch cleanly (pose 39 -> standing pose 1/2), then search
    # grounded / jumped diagonal UP-RIGHT shinespark onto r12 c39..40 (x=624..655, y=171).
    for _ in range(12):
        if session.state.pose in (1, 2, 5, 6, 9, 10):
            break
        hold(session, 1, "UP", reason=f"{label}_stand_sp")
    hold(session, 2, reason=f"{label}_stand_settle")
    stage("stored")
    snap2 = env.em.get_state()
    best_cfg: tuple[int, tuple[str, ...]] | None = None
    _SPARK_POSES = frozenset(range(199, 209))
    diag_log: list[str] = []
    # Run RIGHT+B to edge, spin-jump out (RIGHT+B+A) and coast right in spin (RIGHT+B)
    # to x~480..610 (keeping shinespark armed!), unspin with X, and fire R+A or UP+A spark
    # straight through the c=36..43 open bay onto r12 c39..40 (x=624..655, y=171)!
    for coast in (15, 25, 35, 45, 55, 65):
        for aim_names in (("R", "A"), ("UP", "A")):
            env.em.set_state(snap2)
            for _ in range(10):
                env.step(_btns("RIGHT", "B"))
            for _ in range(16):
                env.step(_btns("RIGHT", "B", "A"))
            for _ in range(coast):
                env.step(_btns("RIGHT", "B"))
            env.step(_btns("X"))
            aim = _btns(*aim_names)
            for _ in range(18):
                env.step(aim)
            st_mid = parse_env_state(env)
            for k in range(85):
                env.step(aim)
                if k > 6 and parse_env_state(env).pose not in _SPARK_POSES:
                    break
            st_end_sp = parse_env_state(env)
            hit_top = False
            for _ in range(140):
                st_p = parse_env_state(env)
                if st_p.vertical_direction == 0 and 612 <= st_p.samus_x <= 666 and st_p.samus_y <= 188:
                    hit_top = True
                    break
                act = _btns("RIGHT") if st_p.samus_x < 636 else (_btns("LEFT") if st_p.samus_x > 644 else np.zeros(12, dtype=np.int8))
                env.step(act)
            if len(diag_log) < 12:
                diag_log.append(
                    f"c={coast} {'+'.join(aim_names)}: mid=({st_mid.samus_x},{st_mid.samus_y},p={st_mid.pose}) "
                    f"end=({st_end_sp.samus_x},{st_end_sp.samus_y},E={st_end_sp.health}) "
                    f"land=({st_p.samus_x},{st_p.samus_y})"
                )
            if hit_top:
                best_cfg = (coast, aim_names)
                break
        if best_cfg is not None:
            break
    env.em.set_state(snap2)
    if best_cfg is None:
        raise RuntimeError(f"{label}: no diagonal spark landed on r12 GG; sample: {'; '.join(diag_log)}")
    coast, aim_names = best_cfg
    e_spark = session.state.health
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
        hold(
            session, 1,
            *(("RIGHT",) if st.samus_x < 636 else ("LEFT",) if st.samus_x > 644 else ()),
            reason=f"{label}_land12",
        )
    if not (612 <= session.state.samus_x <= 666 and session.state.samus_y <= 188):
        raise RuntimeError(f"{label}: missed r12 GG platform: {session.state}")
    stage(f"landed r12 (spark cost {e_spark - session.state.health} of E={e_spark}, ends at {_SPARK_END_ENERGY})")
    # 5. Stand on r12 c39..40 directly under Red Fish ceiling hatch (r0..2 c38..41): shoot UP and Hi-Jump in!
    hold(session, 2, "UP", reason=f"{label}_aim_up")
    for f in range(45):
        if read_room_tile_type(session.env, 2, 38) == 0:
            break
        hold(session, 1, "UP", *(("X",) if f % 6 == 0 else ()), reason=f"{label}_shoot_rf")
    stage("hatch open" if read_room_tile_type(session.env, 2, 38) == 0 else "hatch shut")
    for k in range(120):
        st = session.state
        if st.room_id == ROOM_RED_FISH or st.door_transition:
            stage("door")
            return wait_ordinary_room(session, ROOM_RED_FISH, settle_frames=320, label=label)
        if st.vertical_direction == 0:
            hold(session, 1, "UP", *(("A",) if k % 2 == 0 else ()), reason=f"{label}_jump_rf")
        else:
            hold(
                session, 1, "UP", "A",
                *(("RIGHT",) if st.samus_x < 632 else ("LEFT",) if st.samus_x > 648 else ()),
                reason=f"{label}_enter_rf",
            )
    raise TimeoutError(f"{label}: failed to enter Red Fish Room: {session.state}")


_RED_FISH_PIPE_MIN_SUPERS = 5  # R174 uses 1S, optional banked R175 up to 1S, R181 uses 1S -> R185 gets >= 2-3S
_RED_FISH_PIPE_FALLBACK_SUPERS = 4  # Live R175 uses 0S (1 PB), so S>=4 still skips R178 Gunship
_RED_FISH_PIPE_MIN_ENERGY = 90  # Keeps E>=60 into Metroid 1 and E>=340 past Big Boy so R192 skips Recharge (+887f)


def _topup_red_fish_pipe(
    session: ControllerSession,
    label: str,
    *,
    need_s: int = _RED_FISH_PIPE_MIN_SUPERS,
    need_e: int = _RED_FISH_PIPE_MIN_ENERGY,
) -> None:
    """Conditional c=8 respawning 0xF1D3 pipe top-up so R178 Landing Site can skip the 1,100f Gunship.

    Only runs when S < need_s or E < need_e; does zero work when upstream arrives stocked.
    Uses read-only save/restore lookahead over (shoot_x, fire_period) to pick the fastest
    0-damage sequence that hits the target resources (falling back from S=5 to S=4 if needed).
    """
    from super_metroid.routes.skills.race import RolloutSession

    st0 = session.state
    if st0.super_missiles >= need_s and st0.health >= need_e:
        return
    # Run left from (210,107) down onto the solid west floor just left of the c=8 pipe (x<=122, y=139).
    for _ in range(70):
        st = session.state
        if st.samus_x <= 122 and st.samus_y >= 135 and st.vertical_direction == 0:
            break
        hold(session, 1, "LEFT", "B", reason=f"{label}_to_pipe")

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

    def _run_scout_pipe(sess: ControllerSession, target_s: int, max_steps: int = 12) -> bool:
        from retro_harness.actions import snes_action
        from super_metroid.ram import parse_state as _parse_state

        act_aim = snes_action("L")
        act_fire = snes_action("L", "X")
        act_r = snes_action("RIGHT")
        act_l = snes_action("LEFT")

        for _ in range(max_steps):
            st = sess.state
            if st.super_missiles >= target_s and st.health >= need_e:
                return True
            if st.health <= 10:
                return False
            # Back off to x in [112, 118] facing right so the c=8 pipe keeps spawning waves.
            for _ in range(30):
                st = sess.state
                if st.samus_y > 145:
                    hold(sess, 8, "LEFT", "A", reason=f"{label}_sc_out")
                elif st.samus_x > 118:
                    hold(sess, 1, "LEFT", reason=f"{label}_sc_pl")
                elif st.samus_x < 110:
                    hold(sess, 1, "RIGHT", reason=f"{label}_sc_pr")
                elif not st.facing_right:
                    hold(sess, 1, "RIGHT", reason=f"{label}_sc_fr")
                else:
                    break
            # Wait until a 0xF1D3 bug rises into firing band y <= 160 (or already frozen).
            for _ in range(130):
                bugs = [b for b in _pipe_bugs(env.get_ram()) if b[1] <= 150 and (b[2] <= 162 or b[3] > 0)]
                if bugs:
                    break
                st = sess.state
                if st.samus_x > 118:
                    hold(sess, 1, "LEFT", reason=f"{label}_sc_wl")
                elif not st.facing_right:
                    hold(sess, 1, "RIGHT", reason=f"{label}_sc_wr")
                else:
                    hold(sess, 1, "L", reason=f"{label}_sc_w")
            else:
                return False

            # If unfrozen, check if shot #1 freezes it; if so fire freeze shot first and wait 9f cooldown.
            if not any(b[3] > 0 and b[1] <= 150 for b in _pipe_bugs(env.get_ram())):
                sp = env.em.get_state()
                env.step(act_fire)
                for _ in range(4):
                    env.step(act_aim)
                froze = any(b[3] > 0 and b[1] <= 150 for b in _pipe_bugs(env.get_ram()))
                env.em.set_state(sp)
                env.data.update_ram()
                if froze:
                    hold(sess, 1, "L", "X", reason=f"{label}_sc_frz")
                    hold(sess, 9, "L", reason=f"{label}_sc_cd")

            # Scout shatter delay d in 0..24 before firing L+X and stepping to x=124 to scoop drops.
            sp = env.em.get_state()
            st0 = sess.state
            s0, e0 = st0.super_missiles, st0.health
            ns, ne = max(0, target_s - s0), max(0, need_e - e0)
            best_shot = (-10_000, 0, 26, (0, 0))
            try:
                for d in range(24):
                    env.em.set_state(sp)
                    for _ in range(d):
                        env.step(act_aim)
                    env.step(act_fire)
                    for k in range(34):
                        st1 = _parse_state(env.get_ram())
                        if k >= 10 and st1.samus_x < 124:
                            env.step(act_r)
                        else:
                            env.step(act_aim)
                        st1 = _parse_state(env.get_ram())
                        if st1.health < e0 - 15:
                            break
                        ds = st1.super_missiles - s0
                        de = st1.health - e0
                        if ds > 0 or de > 0:
                            sc = min(ds, ns) * 500 + min(max(0, de), ne) * 24 + ds * 60 + de * 2 - (d + k) * 3
                            if sc > best_shot[0]:
                                best_shot = (sc, d, k + 1, (ds, de))
                            break
                    if (ns > 0 and best_shot[3][0] >= 1) or (ns == 0 and ne > 0 and best_shot[3][1] >= ne):
                        break
            finally:
                env.em.set_state(sp)
                env.data.update_ram()
            if best_shot[0] <= -9000:
                hold(sess, 1, "L", "X", reason=f"{label}_sc_clr")
                hold(sess, 10, "L", reason=f"{label}_sc_clrw")
                continue
            _, d, k_grab, _ = best_shot
            if d:
                hold(sess, d, "L", reason=f"{label}_sc_d")
            hold(sess, 1, "L", "X", reason=f"{label}_sc_shat")
            for k in range(k_grab):
                st1 = sess.state
                if k >= 10 and st1.samus_x < 124:
                    hold(sess, 1, "RIGHT", reason=f"{label}_sc_gr")
                else:
                    hold(sess, 1, "L", reason=f"{label}_sc_gw")
        return sess.state.super_missiles >= target_s and sess.state.health >= need_e

    def _run_wave_pipe(sess: ControllerSession, target_s: int, max_waves: int = 4) -> bool:
        """Wave-level lookahead: kills all 3 bugs in a wave with zero damage, then scoops all drops."""
        from retro_harness.actions import snes_action
        from super_metroid.ram import parse_state as _parse_state

        b_aim, b_fire, b_r, b_l = snes_action("L"), snes_action("L", "X"), snes_action("RIGHT"), snes_action("LEFT")

        def _drops(ram) -> list[tuple[int, int]]:
            return [(_u16(ram, 0x1A4B + 2 * j), _u16(ram, 0x1A93 + 2 * j)) for j in range(18) if _u16(ram, 0x1997 + 2 * j) == _DROP_HEADER]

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
            for f in range(delay + flen):
                st = _parse_state(env.get_ram())
                if st.health < e0:
                    return (-99_999, nf, False)
                if st.super_missiles >= target_s and st.health >= need_e:
                    return (100_000 - nf * 10, nf, True)
                env.step(b_fire if (f >= delay and (f - delay) % period == 0) else b_aim)
                nf += 1
            no_drop = 0
            for f in range(40):
                ram = env.get_ram()
                st = _parse_state(ram)
                if st.health < e0:
                    return (-99_999, nf, False)
                if st.super_missiles >= target_s and st.health >= need_e:
                    return (100_000 - nf * 10, nf, True)
                dr = _drops(ram)
                if not dr:
                    no_drop += 1
                    if no_drop >= 8:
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
            for _ in range(110):
                st = sess.state
                if st.super_missiles >= target_s and st.health >= need_e:
                    return True
                if st.samus_y > 145:
                    hold(sess, 8, "LEFT", "A", reason=f"{label}_wv_out")
                elif any(b[1] <= 146 and b[2] <= 176 for b in _pipe_bugs(env.get_ram())):
                    break
                elif st.samus_x > 116:
                    hold(sess, 1, "LEFT", reason=f"{label}_wv_wl")
                elif not st.facing_right:
                    hold(sess, 1, "RIGHT", reason=f"{label}_wv_wf")
                else:
                    hold(sess, 1, "L", reason=f"{label}_wv_ww")
            else:
                return False
            st0 = sess.state
            s0, e0 = st0.super_missiles, st0.health
            ns, ne = max(0, target_s - s0), max(0, need_e - e0)
            need_drops = ns + (ne + 19) // 20
            flens = (24, 42, 62) if (w >= 1 and need_drops <= 2) else (62,)
            sp = env.em.get_state()
            best_w: tuple[int, int, int, int, int] | None = None
            try:
                for fl in flens:
                    for period in (9, 10, 11, 12):
                        for delay in range(0, 14):
                            env.em.set_state(sp)
                            sc, nf, done = _sim_wave(delay, period, 115, fl, s0, e0, ns, ne)
                            if best_w is None or sc > best_w[0]:
                                best_w = (sc, delay, period, 115, fl)
                            if done and nf <= 52:
                                break
                        if best_w is not None and best_w[0] >= 99_480:
                            break
                    if best_w is not None and best_w[0] >= 99_480:
                        break
            finally:
                env.em.set_state(sp)
                env.data.update_ram()
            if best_w is None or best_w[0] <= -90_000:
                return False
            _, delay, period, shoot_x, fl = best_w
            for _ in range(16):
                st = sess.state
                if st.samus_x > shoot_x + 1:
                    hold(sess, 1, "LEFT", reason=f"{label}_wv_al")
                elif st.samus_x < shoot_x - 1 or not st.facing_right:
                    hold(sess, 1, "RIGHT", reason=f"{label}_wv_ar")
                else:
                    break
            for f in range(delay + fl):
                if sess.state.super_missiles >= target_s and sess.state.health >= need_e:
                    return True
                hold(sess, 1, "L", *(("X",) if (f >= delay and (f - delay) % period == 0) else ()), reason=f"{label}_wv_f")
            no_drop = 0
            for f in range(40):
                st = sess.state
                if st.super_missiles >= target_s and st.health >= need_e:
                    return True
                dr = _drops(env.get_ram())
                if not dr:
                    no_drop += 1
                    if no_drop >= 8:
                        break
                    hold(sess, 1, "L", reason=f"{label}_wv_sw")
                else:
                    no_drop = 0
                    tx = min(124, dr[0][0])
                    act = ("RIGHT",) if st.samus_x < tx - 1 else (("LEFT",) if st.samus_x > tx + 1 else ("L", *(("X",) if f % period == 0 else ())))
                    hold(sess, 1, *act, reason=f"{label}_wv_s")
        return sess.state.super_missiles >= target_s and sess.state.health >= need_e

    # Probe fast wave-level farm first (records wave params so live replay skips re-searching!).
    f_start = session.frame
    scout_target = _RED_FISH_PIPE_FALLBACK_SUPERS if need_s >= _RED_FISH_PIPE_FALLBACK_SUPERS else need_s
    for tag, fn, cap in (("wave", _run_wave_pipe, 310), ("scout", _run_scout_pipe, 320)):
        p_try = RolloutSession(env)
        ok_try = fn(p_try, scout_target)
        nf_try = p_try.frame
        env.em.set_state(snap_scout)
        env.data.update_ram()
        if ok_try and nf_try <= cap:
            fn(session, scout_target)
            print(
                f"[{label}] {tag} pipe top-up +{session.frame - f_start}f (tgt_s={scout_target}) -> "
                f"E={session.state.health} M={session.state.missiles} S={session.state.super_missiles}",
                flush=True,
            )
            return

    snap = env.em.get_state()
    best: tuple[int, int, int, int] | None = None
    tiers = (need_s, _RED_FISH_PIPE_FALLBACK_SUPERS) if need_s > _RED_FISH_PIPE_FALLBACK_SUPERS else (need_s,)
    try:
        for target_s in tiers:
            for shoot_x in (112, 106, 117):
                for period in (5, 6, 7, 8, 9, 10):
                    env.em.set_state(snap)
                    env.data.update_ram()
                    p = RolloutSession(env)
                    cap = min(480, best[0] - 1) if best is not None else 480
                    if cap <= 20:
                        continue
                    if _run_pipe(p, shoot_x, period, cap, target_s):
                        best = (p.frame, shoot_x, period, target_s)
            if best is not None:
                break
    finally:
        env.em.set_state(snap)
        env.data.update_ram()

    if best is None:
        print(
            f"[{label}] pipe top-up did not reach E>={need_e},S>={tiers[-1]} within 480f; "
            f"leaving E={session.state.health},S={session.state.super_missiles} (R178 Gunship fallback will handle)",
            flush=True,
        )
        return
    nf, shoot_x, period, target_s = best
    f_start = session.frame
    _run_pipe(session, shoot_x, period, nf + 10, target_s)
    print(
        f"[{label}] pipe top-up +{session.frame - f_start}f (sx={shoot_x}, p={period}, tgt_s={target_s}) -> "
        f"E={session.state.health} M={session.state.missiles} S={session.state.super_missiles}",
        flush=True,
    )


def play_prkd_red_fish_to_caterpillar(session: ControllerSession) -> SuperMetroidState:
    """Row 173: Red Fish Room (0xD104 -> 0xA322) chimney climb + r6 morph tunnel + conditional pipe top-up."""
    from super_metroid.routes.controller_common import check_alive_and_room, is_morph, stand_fully

    label = "prkd_red_fish_to_caterpillar"
    require_room(session, ROOM_RED_FISH, label)
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_beam")

    # 1. Climb the east chimney (c=40..45, east of the r12..13 c34..39 overhang) to the r8/r9 ledge (560,123).
    st0 = session.state
    to_ledge = BeamSpec(
        room=ROOM_RED_FISH,
        guide=(
            (st0.samus_x, st0.samus_y), (675, 380), (708, 300), (708, 220), (670, 165),
            (645, 130), (610, 123), (575, 123),
        ),
        chords=_WEST_CLIMB + ("R+X", "U+X"),
        goal="region",
        goal_x=(545, 578),
        goal_y=(100, 130),
        goal_grounded=False,
        chunk=2,
        width=280,
        per_cell=35,
        tube=85.0,
        max_frames=360,
        max_drop=96,
        miss_cost=20.0,
        footing_quota=0.25,
        max_damage=20,
        energy_weight=16.0,
        smooth=True,
    )
    try:
        play_beam(session, to_ledge, label=f"{label}_climb")
    except TimeoutError:
        from dataclasses import replace

        # Two-stage fallback: first clear the r12..13 overhang inside the east shaft, then land on the ledge.
        play_beam(
            session,
            replace(
                to_ledge,
                guide=((session.state.samus_x, session.state.samus_y), (680, 360), (710, 270), (705, 190), (675, 160)),
                goal_x=(648, 725),
                goal_y=(120, 185),
                goal_grounded=False,
                width=320,
                tube=90.0,
                max_damage=min(35, max(20, session.state.health - 10)),
            ),
            label=f"{label}_climb_east",
        )
        st_mid = session.state
        play_beam(
            session,
            replace(
                to_ledge,
                guide=((st_mid.samus_x, st_mid.samus_y), (645, 128), (605, 123), (575, 123)),
                goal_x=(545, 608),
                goal_y=(100, 130),
                goal_grounded=True,
                width=280,
                tube=100.0,
                max_frames=240,
                max_damage=min(35, max(20, session.state.health - 10)),
            ),
            label=f"{label}_climb_ledge",
        )

    # 2. Hop & morph into the 1-tile r6 tunnel (c14..33, y~104), then roll west to x <= 215.
    into_tunnel = BeamSpec(
        room=ROOM_RED_FISH,
        guide=((session.state.samus_x, session.state.samus_y), (552, 107), (530, 104), (490, 104)),
        # Include D+A / L+D+A (morph while holding jump) for 1-tile gap entry (~42f with chunk=2!).
        chords=("-", "L", "R", "A", "L+A", "L+B", "D", "L+D", "D+A", "L+D+A", "R+D", "L+B+A", "R+A"),
        goal="region",
        goal_x=(470, 515),
        goal_y=(96, 114),
        chunk=2,
        width=320,
        per_cell=50,
        tube=140.0,
        max_frames=260,
        max_damage=20,
        energy_weight=12.0,
        smooth=True,
    )
    play_beam(session, into_tunnel, label=f"{label}_tunnel")
    for _ in range(180):
        st = check_alive_and_room(session, (ROOM_RED_FISH,), label=label)
        if st.samus_x <= 215:
            break
        hold(session, 1, "LEFT", reason=f"{label}_roll")
    else:
        raise TimeoutError(f"{label}: stalled in r6 morph tunnel at {session.state}")

    # 3. Fast unmorph (1-2f LEFT+UP vs stand_fully), conditional pipe top-up, then zero-dmg door sprint!
    for _ in range(12):
        if not is_morph(session.state.pose):
            break
        hold(session, 1, "LEFT", "UP", reason=f"{label}_unmorph")
    if is_morph(session.state.pose):
        stand_fully(session, label=f"{label}_stand")
    _topup_red_fish_pipe(session, label)
    if session.state.samus_x <= 130 and session.state.samus_y >= 132:
        from super_metroid.routes.skills.race import RolloutSession

        def _sprint_door(sess: ControllerSession, e_min: int) -> bool:
            for f in range(62):
                st = sess.state
                if st.room_id == ROOM_CATERPILLAR or st.door_transition:
                    return True
                if st.health < e_min:
                    return False
                if st.samus_y > 145:
                    hold(sess, 8, "LEFT", "A", reason=f"{label}_pipe_exit")
                elif st.vertical_direction == 0 and not st.facing_left:
                    hold(sess, 1, "LEFT", reason=f"{label}_turn_door")
                else:
                    hold(sess, 1, "LEFT", "B", *(("X",) if f % 5 == 0 else ()), reason=f"{label}_sprint_door")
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
    """Row 174: Caterpillar Room (0xA322 -> 0x962A) from Red Fish east door -> morph tunnel -> elevator UP."""
    from super_metroid.routes.controller_common import board_elevator, check_alive_and_room, is_morph, stand_fully

    label = "prkd_caterpillar_from_red_fish"
    require_room(session, ROOM_CATERPILLAR, label)
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_beam")

    # 1. Open the Green Gate (PLM 0xC836 at bx=38, by=53) on the move: select Super while sprinting,
    # short-hop LEFT+A, fire LEFT+X, cancel to beam, and push left against the opening gate (~51f vs 77f).
    from super_metroid.routes.controller_common import fast_select_weapon

    sel_held = False
    for _ in range(25):
        st = session.state
        if st.vertical_direction == 0 and st.samus_x <= 720 and st.selected_item == 2:
            break
        want_sel = (st.selected_item != 2) and not sel_held
        hold(session, 1, "LEFT", "B", *(("SELECT",) if want_sel else ()), reason=f"{label}_app_gate")
        sel_held = want_sel
    if session.state.selected_item != 2:
        fast_select_weapon(session, 2, label=f"{label}_sel_super")
    hold(session, 8, "LEFT", "B", "A", reason=f"{label}_hop_gate")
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

    # 2. Cross under the open gate, hop onto the r56 ledge and morph through the r55 tunnel (c=14..28) to x<=200.
    into_r55 = BeamSpec(
        room=ROOM_CATERPILLAR,
        guide=((session.state.samus_x, session.state.samus_y), (540, 907), (470, 907), (440, 888), (380, 888)),
        chords=("-", "L", "R", "A", "L+A", "L+B", "L+A+B", "D", "L+D", "D+A", "L+D+A"),
        goal="region",
        goal_x=(340, 405),
        goal_y=(876, 896),
        chunk=2,
        width=220,
        per_cell=35,
        tube=90.0,
        max_frames=200,
        max_damage=20,
        energy_weight=12.0,
        smooth=True,
    )
    play_beam(session, into_r55, label=f"{label}_r55")
    for _ in range(140):
        st = check_alive_and_room(session, (ROOM_CATERPILLAR,), label=label)
        if st.samus_x <= 200:
            break
        hold(session, 1, "LEFT", reason=f"{label}_roll")
    else:
        raise TimeoutError(f"{label}: stalled in r55 morph tunnel at {session.state}")
    for _ in range(12):
        if not is_morph(session.state.pose) and session.state.pose not in (39, 40):
            break
        hold(session, 1, "UP", reason=f"{label}_unmorph")
    if is_morph(session.state.pose):
        stand_fully(session, label=f"{label}_stand")

    # 3. Climb the east side of the shaft (c=11..13) directly onto the elevator pad center (128, 683).
    to_pad = BeamSpec(
        room=ROOM_CATERPILLAR,
        guide=((session.state.samus_x, session.state.samus_y), (195, 800), (195, 720), (170, 690), (128, 683)),
        chords=_WEST_CLIMB,
        goal="region",
        goal_x=(122, 134),
        goal_y=(672, 692),
        goal_grounded=True,
        chunk=2,
        width=220,
        per_cell=35,
        tube=110.0,
        max_frames=240,
        max_damage=20,
        energy_weight=12.0,
        smooth=True,
    )
    play_beam(session, to_pad, label=f"{label}_to_pad")

    # 4. Ride the elevator UP to Red Brinstar Elevator Room (0x962A).
    return board_elevator(
        session,
        ROOM_RED_ELEVATOR,
        pad_x=128,
        direction="UP",
        label=label,
        timeout=520,
        settle_frames=360,
    )


