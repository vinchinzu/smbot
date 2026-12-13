"""PRKD Lower Norfair escape controllers (rows 123-130): LN Farming -> Single Chamber.

No Space Jump, no Screw Attack, no Plasma Beam. Uses live beam searches and
reactive legs from each predecessor's natural leave, with zero RAM writes and
zero restores on replay.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from super_metroid.ram import SuperMetroidState, read_wram_u16
from super_metroid.routes.controller_common import (
    beam_door_exit,
    check_alive_and_room,
    ensure_beam_ready,
    fast_select_weapon,
    hold,
    moonwalk_steer,
    morph_pose_confirmed,
    place_power_bomb,
    read_room_tile_type,
    require_room,
    stand_fully,
)
from super_metroid.routes.kpdr.norfair import lower_norfair_gauntlet as g
from super_metroid.routes.kpdr.norfair import ridley_return as rr
from super_metroid.routes.runtime import ControllerSession
from super_metroid.routes.skills.beam import BeamSpec, play_beam, play_door_leg, with_pumps
from super_metroid.routes.skills.race import RolloutSession

_WATCH_IFRAMES = ((0x18A8, 4), (0x18AA, 3))
_EAST_CHORDS = ("-", "L", "R", "A", "X", "R+B", "R+A", "R+B+A", "R+X", "R+B+X", "R+A+X", "R+B+A+X")
_EAST_PUMP_CHORDS = with_pumps(_EAST_CHORDS)
_BASE_MOTION = ("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B", "U+X", "R+X", "L+X")


def play_prkd_ln_farming_return(session: ControllerSession) -> SuperMetroidState:
    """Row 123 (0xB37A -> 0xB482): LN Farming Room — PB on c34..35 pillar to stock E>=125, S>=1, PB>=4."""
    label = "prkd_ln_farming_return"
    require_room(session, rr.ROOM_LN_FARMING, label)
    ensure_beam_ready(session, label=label)

    # 1. Cross damageless onto the wide dry c34..35 pillar (x=544..576, y=123).
    st = session.state
    if st.health >= 130 and st.super_missiles >= 1 and st.power_bombs >= 4:
        # Ridley's drops can cover the Lower Norfair return without stopping on the pillar.
        crossing = BeamSpec(
            room=rr.ROOM_LN_FARMING,
            guide=((st.samus_x, st.samus_y), (130, 128), (240, 122), (350, 118),
                   (460, 118), (556, 118), (660, 124), (745, 139)),
            chords=_EAST_CHORDS, goal="door", goal_x=(720, 768), goal_y=(90, 162),
            chunk=4, width=160, jobs=24, tube=85, watch=_WATCH_IFRAMES,
            no_damage=True, max_frames=500,
        )
        try:
            return play_door_leg(session, (crossing,), rr.ROOM_PLOWERHOUSE, label=f"{label}_stocked", keep=3)
        except TimeoutError:
            pass
    pillar_spec = BeamSpec(
        room=rr.ROOM_LN_FARMING,
        guide=(
            (st.samus_x, st.samus_y),
            (130, 128), (240, 122), (350, 118), (460, 118), (556, 123),
        ),
        chords=_EAST_CHORDS,
        goal_x=(542, 574),
        goal_y=(112, 132),
        goal_grounded=True,
        chunk=4,
        width=180,
        jobs=24,
        tube=85,
        watch=_WATCH_IFRAMES,
        no_damage=True,
        max_frames=360,
    )
    snap_p = session.env.em.get_state()
    try:
        play_beam(session, pillar_spec, label=f"{label}_pillar")
    except TimeoutError:
        session.env.em.set_state(snap_p)
        session.env.data.update_ram()
        play_beam(
            session,
            replace(pillar_spec, no_damage=False, max_damage=35, energy_weight=12.0, width=200),
            label=f"{label}_pillar_dmg",
        )

    # 1b. If Ridley left <3 Power Bombs, kill nearby Violas/Multiviolas with Wave+Ice+Spazer
    # to stock PB>=3 (fallback PB>=2) for Wasteland + Red Kihunter + Bubble return.
    if session.state.power_bombs < 3:
        st = session.state
        pb_target = 3
        pb_spec = BeamSpec(
            room=rr.ROOM_LN_FARMING,
            guide=((st.samus_x, st.samus_y), (556, 123), (520, 219), (600, 219), (556, 123)),
            chords=(
                "-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "D", "D+X", "U+X",
                "X", "L+X", "R+X", "R+l+X", "L+l+X", "R+r+X", "L+r+X", "R+A+X", "L+A+X",
            ),
            goal="region",
            goal_x=(480, 640),
            goal_y=(105, 232),
            goal_words=((0x09CE, 1, pb_target),),
            watch=((0x09CE, 1), (0x09CA, 1), (0x05B6, 8), (0x0F8C, 15), (0x0FCC, 15)),
            reward=(
                (0x09CE, 1, 1, 300.0),
                (0x09CE, 1, 2, 600.0),
                (0x09CE, 1, 3, 950.0),
                (0x09CA, 1, 1, 250.0),
                (0x0F8C, 1, 0, 120.0),
                (0x0FCC, 1, 0, 120.0),
            ),
            chunk=4,
            width=220,
            per_cell=24,
            jobs=20,
            tube=160,
            energy_weight=2.0,
            max_damage=45,
            max_frames=400,
        )
        snap_pb = session.env.em.get_state()
        try:
            play_beam(session, pb_spec, label=f"{label}_beam_pb")
        except TimeoutError:
            if session.state.power_bombs < 2:
                session.env.em.set_state(snap_pb)
                session.env.data.update_ram()
                play_beam(
                    session,
                    replace(pb_spec, goal_words=((0x09CE, 1, 2),)),
                    label=f"{label}_beam_pb2",
                )
        st = session.state
        if st.samus_y > 140 or not (542 <= st.samus_x <= 574):
            play_beam(
                session,
                BeamSpec(
                    room=rr.ROOM_LN_FARMING,
                    guide=((st.samus_x, st.samus_y), (556, 123)),
                    chords=_BASE_MOTION + ("R+B+A", "L+B+A"),
                    goal_x=(542, 574),
                    goal_y=(112, 132),
                    goal_grounded=True,
                    chunk=4,
                    width=160,
                    jobs=20,
                    tube=140,
                    energy_weight=2.0,
                    max_damage=35,
                    max_frames=180,
                ),
                label=f"{label}_back_pillar",
            )

    # 2. If low on HP or Supers (and PB>=2), search PB drop delay (0..18f) on c34..35 for >=2 BIG_E + >=1 Super.
    if (session.state.health < 130 or session.state.super_missiles < 1) and session.state.power_bombs >= 2:
        for _ in range(24):
            st = session.state
            if 546 <= st.samus_x <= 568 and st.vertical_direction == 0:
                break
            hold(session, 1, *moonwalk_steer(st, 556, tol=6, dash=False), reason=f"{label}_pb_pos")

        env = session.env

        def _scan_drops() -> list[tuple[str, int, int]]:
            out: list[tuple[str, int, int]] = []
            for slot in range(18):
                if read_wram_u16(env, 0x1997 + 2 * slot) != 0xF345:
                    continue
                px = read_wram_u16(env, 0x1A4B + 2 * slot)
                py = read_wram_u16(env, 0x1A93 + 2 * slot)
                il = read_wram_u16(env, 0x1B47 + 2 * slot)
                if 0xEDA3 <= il <= 0xEDB8:
                    kind = "BIG_E"
                elif 0xEDDD <= il <= 0xEDEA:
                    kind = "S"
                elif 0xEDEB <= il <= 0xEE00:
                    kind = "PB"
                elif 0xED8D <= il <= 0xEDA2:
                    kind = "SM_E"
                else:
                    continue
                out.append((kind, px, py))
            return out

        snap = env.em.get_state()
        best_delay, best_score, best_drops = 0, -1, []
        try:
            for delay in range(0, 20, 2):
                env.em.set_state(snap)
                p = RolloutSession(env)
                if delay:
                    hold(p, delay, reason="pb_delay_probe")
                place_power_bomb(p, label="pb_probe")
                for _ in range(175):
                    hold(p, 1, reason="pb_probe_fuse")
                drops = [d for d in _scan_drops() if 330 <= d[1] <= 680]
                n_big = sum(1 for k, _, _ in drops if k == "BIG_E")
                n_sup = sum(1 for k, _, _ in drops if k == "S")
                n_sm = sum(1 for k, _, _ in drops if k == "SM_E")
                n_pb = sum(1 for k, _, _ in drops if k == "PB")
                score = (1000 if (n_sup >= 1 and n_big >= 3) else 0) + 140 * min(n_sup, 2) + 90 * n_big + 30 * n_pb + 15 * n_sm
                if score > best_score:
                    best_score, best_delay, best_drops = score, delay, drops
        finally:
            env.em.set_state(snap)

        print(f"[{label}] best PB delay={best_delay}f score={best_score} drops={best_drops}", flush=True)
        if best_delay:
            hold(session, best_delay, reason=f"{label}_pb_delay")
        place_power_bomb(session, label=f"{label}_pb")
        if session.state.power_bombs < 4 and session.state.health >= 120:
            want_kinds = ("S", "PB")
            min_x = 330
        elif session.state.power_bombs < 4:
            want_kinds = ("BIG_E", "S", "PB")
            min_x = 330
        else:
            want_kinds = ("BIG_E", "S")
            min_x = 420
        # The blast kills by ~120f and the drops finish spawning at ~175f. When the sweep's first
        # (west-most) drop is far, leave at 120f: it is solid on arrival and a leftover drop has
        # not yet despawned (-55f, E+20). Moving before the kills changes what the blast catches.
        first = min((px for k, px, _ in best_drops if k in want_kinds and min_x <= px <= 680), default=None)
        fuse = 120 if first is not None and abs(first - session.state.samus_x) >= 150 else 175
        print(f"[{label}] PB fuse wait {fuse}f (first drop x={first})", flush=True)
        hold(session, fuse, reason=f"{label}_pb_fuse")
        live, predicted = _scan_drops(), best_drops
        for source in ((predicted, live) if fuse < 175 else (live, predicted)):
            drops_live = [d for d in source if d[0] in want_kinds and min_x <= d[1] <= 680]
            if drops_live:
                break
        stand_fully(session, label=f"{label}_pb_stand")
        ensure_beam_ready(session, label=label)

        # 3. Sweep every valuable drop in one west-to-east pass: out to the west-most drop,
        # then back east toward the door. Nearest-first zigzagged (~790 px plus ~400 px back
        # to the door) and the west Power Bomb drops despawned before Samus got there
        # (PRKD v3 r123: PB=1 left, row 132's PB block then had none).
        print(f"[{label}] live drops: {drops_live}", flush=True)
        drop_pts = sorted({(px, min(py, 219)) for k, px, py in drops_live}, key=lambda p: p[0])
        drop_watch = ((0x09C2, 4), (0x09CA, 1), (0x09CE, 1)) + _WATCH_IFRAMES
        drop_reward = (
            (0x09C2, 20, 5, 160.0), (0x09C2, 20, 6, 360.0), (0x09C2, 20, 7, 560.0),
            (0x09C2, 20, 8, 740.0), (0x09C2, 20, 9, 880.0),
            (0x09CA, 1, 1, 350.0), (0x09CA, 1, 2, 620.0), (0x09CA, 1, 3, 800.0),
            (0x09CE, 1, 2, 240.0), (0x09CE, 1, 3, 480.0), (0x09CE, 1, 4, 600.0),
        )
        for idx, (dx, dy) in enumerate(drop_pts):
            if idx > 0 and not any(abs(px - dx) <= 36 for _, px, _ in _scan_drops()):
                continue
            st = session.state
            if (st.samus_x < 544 and dx > 576) or (st.samus_x > 576 and dx < 544):
                # Reach the side with the drop before diving below the pillar top.
                far_edge = (577, 602) if dx > 576 else (518, 543)
                play_beam(
                    session,
                    BeamSpec(
                        room=rr.ROOM_LN_FARMING,
                        guide=((st.samus_x, st.samus_y), (556, 123)),
                        chords=_BASE_MOTION + ("R+B+A", "L+B+A"),
                        goal_x=far_edge,
                        goal_y=(95, 136),
                        chunk=4,
                        width=140,
                        jobs=24,
                        tube=140,
                        energy_weight=2.0,
                        max_damage=45,
                        max_frames=140,
                    ),
                    label=f"{label}_over_c34",
                )
                st = session.state
            if (st.samus_x < 354 and dx > 356) or (st.samus_x > 362 and dx < 354):
                play_beam(
                    session,
                    BeamSpec(
                        room=rr.ROOM_LN_FARMING,
                        guide=((st.samus_x, st.samus_y), (360, 123)),
                        chords=_BASE_MOTION + ("R+B+A", "L+B+A"),
                        goal_x=(336, 392),
                        goal_y=(95, 145),
                        chunk=4,
                        width=140,
                        jobs=24,
                        tube=140,
                        energy_weight=2.0,
                        max_damage=45,
                        max_frames=140,
                    ),
                    label=f"{label}_over_c22",
                )
                st = session.state
            try:
                play_beam(
                    session,
                    BeamSpec(
                        room=rr.ROOM_LN_FARMING,
                        guide=((st.samus_x, st.samus_y), (dx, dy)),
                        chords=_BASE_MOTION + ("R+B+A", "L+B+A"),
                        goal_x=(dx - 16, dx + 16),
                        goal_y=(dy - 14, dy + 14),
                        chunk=4,
                        width=160,
                        jobs=24,
                        tube=140,
                        watch=drop_watch,
                        reward=drop_reward,
                        energy_weight=2.0,
                        max_damage=45,
                        max_frames=200,
                    ),
                    label=f"{label}_drop{idx}",
                )
            except TimeoutError:
                if dx >= 420:
                    raise
        # If west of c34 after sweeping PB drops, hop back over c34 before heading to the east door.
        st = session.state
        if st.samus_x < 540:
            if st.samus_x < 354:
                play_beam(
                    session,
                    BeamSpec(
                        room=rr.ROOM_LN_FARMING,
                        guide=((st.samus_x, st.samus_y), (360, 123), (410, 140)),
                        chords=_BASE_MOTION + ("R+B+A", "L+B+A"),
                        goal_x=(380, 440),
                        goal_y=(95, 190),
                        chunk=4,
                        width=140,
                        jobs=24,
                        tube=140,
                        energy_weight=2.0,
                        max_damage=45,
                        max_frames=160,
                    ),
                    label=f"{label}_ret_c22",
                )
                st = session.state
            play_beam(
                session,
                BeamSpec(
                    room=rr.ROOM_LN_FARMING,
                    guide=((st.samus_x, st.samus_y), (556, 123)),
                    chords=_BASE_MOTION + ("R+B+A", "L+B+A"),
                    goal_x=(544, 590),
                    goal_y=(95, 140),
                    chunk=4,
                    width=160,
                    jobs=24,
                    tube=150,
                    energy_weight=2.0,
                    max_damage=45,
                    max_frames=200,
                ),
                label=f"{label}_ret_c34",
            )
        st = session.state
        door_spec = BeamSpec(
            room=rr.ROOM_LN_FARMING,
            guide=((st.samus_x, st.samus_y), (656, 130), (705, 139), (745, 139)),
            chords=_BASE_MOTION + ("R+B+X", "R+A+X"),
            goal="door",
            goal_x=(720, 768),
            goal_y=(90, 162),
            chunk=4,
            width=140,
            jobs=24,
            tube=115,
            energy_weight=6.0,
            max_damage=35,
            max_frames=200,
        )
        return play_door_leg(session, (door_spec,), rr.ROOM_PLOWERHOUSE, label=f"{label}_door", keep=3)

    st = session.state
    door_spec = BeamSpec(
        room=rr.ROOM_LN_FARMING,
        guide=((st.samus_x, st.samus_y), (660, 124), (745, 139)),
        chords=_EAST_CHORDS,
        goal="door",
        goal_x=(720, 768),
        goal_y=(90, 162),
        chunk=4,
        width=120,
        jobs=24,
        tube=85,
        watch=_WATCH_IFRAMES,
        no_damage=True,
        max_frames=220,
    )
    return play_door_leg(session, (door_spec,), rr.ROOM_PLOWERHOUSE, label=f"{label}_door", keep=3)


def play_prkd_plowerhouse_return(session: ControllerSession) -> SuperMetroidState:
    """Row 124 (0xB482 -> 0xB62B): Plowerhouse Room eastbound above lava.

    The three lava creatures rise from mid-island as Samus nears, so the leg is a timing race:
    a 400-wide beam finds it (natural entry 617f -> 543-570f). A damage-free race runs beside
    the normal one and each energy point lost costs 5f, since rows 126-140 spend ~75 E.
    """
    label = "prkd_plowerhouse_return"
    require_room(session, rr.ROOM_PLOWERHOUSE, label)
    ensure_beam_ready(session, label=label)
    st = session.state
    spec = BeamSpec(
        room=rr.ROOM_PLOWERHOUSE,
        guide=(
            (st.samus_x, st.samus_y),
            (108, 128), (210, 140), (295, 118), (390, 141),
            (485, 118), (575, 144), (666, 118), (745, 139),
        ),
        chords=_EAST_CHORDS,
        goal="door",
        goal_x=(720, 768),
        goal_y=(84, 162),
        chunk=4,
        width=400,
        jobs=24,
        tube=120,
        watch=_WATCH_IFRAMES,
        energy_weight=12.0,
        max_damage=30,
        max_frames=560,
    )
    clean = replace(spec, no_damage=True, max_damage=0, energy_weight=25.0)
    return play_door_leg(session, (clean, spec), rr.ROOM_METAL_PIRATES, label=label, keep=3,
                         exit_bonus=lambda st: 5.0 * st.health)


def play_prkd_metal_pirates_return(session: ControllerSession) -> SuperMetroidState:
    """Row 125 (0xB62B -> 0xB5D5): Metal Pirates Room eastbound past pirates.

    The Sniq TAS line: drop to the floor (y 188) and speed-boost along it, then hop to the door
    (door at ~165f vs 322f on the old high zigzag guide, no energy lost).
    """
    label = "prkd_metal_pirates_return"
    require_room(session, rr.ROOM_METAL_PIRATES, label)
    ensure_beam_ready(session, label=label)
    st = session.state
    spec = BeamSpec(
        room=rr.ROOM_METAL_PIRATES,
        guide=(
            (st.samus_x, st.samus_y),
            (104, 182), (136, 188), (300, 188), (500, 188), (696, 188), (712, 172), (745, 148),
        ),
        chords=_EAST_CHORDS,
        goal="door",
        goal_x=(720, 768),
        goal_y=(90, 162),
        chunk=4,
        width=160,
        jobs=24,
        tube=48,
        watch=_WATCH_IFRAMES,
        energy_weight=10.0,
        max_damage=40,
        max_frames=320,
    )
    return play_door_leg(session, (spec,), rr.ROOM_WASTELAND, label=label, keep=3)


def _play_clean_first(session: ControllerSession, spec: BeamSpec, label: str, **clean: Any) -> object:
    """Play ``spec`` damage-free if any line exists, else as given.

    Energy is short on the Lower Norfair return: Three Musketeers' acid costs ~47 and
    its Kihunters hit for 50, so a leg that trades 15-55 HP for a few frames (PRKD v3
    r126) leaves the room after it unwinnable.
    """
    try:
        return play_beam(
            session, replace(spec, no_damage=True, max_damage=0, **clean), label=f"{label}_clean")
    except TimeoutError:
        return play_beam(session, spec, label=label)


def play_prkd_wasteland_return(session: ControllerSession) -> SuperMetroidState:
    """Row 126 (0xB5D5 -> 0xB585): Wasteland eastbound without Space Jump (1 PB)."""
    label = "prkd_wasteland_return"
    require_room(session, rr.ROOM_WASTELAND, label)
    env = session.env
    if read_room_tile_type(env, 11, 23) != 0 and session.state.power_bombs < 1:
        raise RuntimeError(f"{label}: need PB>=1 for r9..11 ceiling")
    ensure_beam_ready(session, label=label)

    # Locate the two falling stone plugs (0xDFFF) blocking r37 (y~604) and r21 (y~348).
    plugs = sorted(
        (
            (read_wram_u16(env, 0x0F78 + i * 0x40 + 6), 0x0F78 + i * 0x40 + 6)
            for i in range(min(session.state.num_enemies, 16))
            if read_wram_u16(env, 0x0F78 + i * 0x40) == 0xDFFF
        ),
        reverse=True,
    )
    e9_y_addr = plugs[0][1] if len(plugs) >= 1 else 0x0F78 + 9 * 0x40 + 6
    e11_y_addr = plugs[1][1] if len(plugs) >= 2 else 0x0F78 + 11 * 0x40 + 6

    # 1a. Position safely on the r42 ledge (x=344..352, well left of the x=368 pit) and wait for e9 to drop.
    if read_wram_u16(env, e9_y_addr) < 648:
        print(f"[{label}] waiting on r42 ledge for lower shaft plug (0xDFFF) to drop", flush=True)
        for _ in range(150):
            st = check_alive_and_room(session, (rr.ROOM_WASTELAND,), label=label)
            if read_wram_u16(env, e9_y_addr) >= 648:
                break
            if st.samus_x < 305:
                hold(session, 1, "RIGHT", "B", reason=f"{label}_to_e9")
            elif st.samus_x < 344:
                hold(session, 1, "RIGHT", reason=f"{label}_align_e9")
            elif st.samus_x > 352:
                hold(session, 1, "LEFT", reason=f"{label}_brake_e9")
            else:
                hold(session, 1, reason=f"{label}_wait_e9")

    # 1b. Climb cleanly up c23..24 to the r25 west ledge (x=334..356, safely left of falling e11).
    st = session.state
    _play_clean_first(
        session,
        BeamSpec(
            room=rr.ROOM_WASTELAND,
            guide=(
                (st.samus_x, st.samus_y),
                (384, 585), (384, 520), (384, 456), (384, 396), (346, 379),
            ),
            chords=_BASE_MOTION,
            goal_x=(334, 356),
            goal_y=(365, 386),
            goal_grounded=True,
            chunk=3,
            width=140,
            jobs=24,
            tube=90,
            watch=_WATCH_IFRAMES,
            energy_weight=8.0,
            max_damage=35,
            max_frames=140,
            max_drop=90,
            miss_cost=16,
            footing_quota=0.28,
        ),
        label=f"{label}_climb1",
    )

    # 1c. Wait safely left of the upper plug (e11) until it clears r21 (y >= 424).
    # Triggering at y >= 424 aligns the r08 exit so sprint_east clears the upper corridor damageless (E=163).
    if read_wram_u16(env, e11_y_addr) < 424:
        print(f"[{label}] waiting on r25 ledge for upper shaft plug (0xDFFF) to drop", flush=True)
        for _ in range(150):
            st = check_alive_and_room(session, (rr.ROOM_WASTELAND,), label=label)
            y11 = read_wram_u16(env, e11_y_addr)
            if y11 >= 424:
                break
            if y11 >= 408 and st.samus_x < 358:
                hold(session, 1, "RIGHT", reason=f"{label}_prep_e11")
            elif st.samus_x > 348 and y11 < 408:
                hold(session, 1, "LEFT", reason=f"{label}_safe_e11")
            elif st.samus_x < 340:
                hold(session, 1, "RIGHT", reason=f"{label}_safe_e11")
            else:
                hold(session, 1, reason=f"{label}_wait_e11")

    st = session.state
    _play_clean_first(
        session,
        BeamSpec(
            room=rr.ROOM_WASTELAND,
            guide=((st.samus_x, st.samus_y), (384, 340), (408, 315)),
            chords=_BASE_MOTION,
            goal_x=(396, 424),
            goal_y=(296, 326),
            chunk=3,
            width=140,
            jobs=24,
            tube=95,
            watch=_WATCH_IFRAMES + ((e11_y_addr, 8),),
            energy_weight=8.0,
            max_damage=20,
            max_frames=70,
            max_drop=90,
            miss_cost=16,
            footing_quota=0.25,
        ),
        label=f"{label}_to_r20",
    )

    # 2. Break r17 c25 shot block, hop into r16, lay 1 PB, and unmorph+center WHILE fuse ticks.
    if read_room_tile_type(env, 17, 25) != 0:
        rr._shoot_up_until_clear(session, 17, 25, target_x=408, label=f"{label}_r17", hop=True)

    st = session.state
    _play_clean_first(
        session,
        BeamSpec(
            room=rr.ROOM_WASTELAND,
            guide=((st.samus_x, st.samus_y), (408, 252), (384, 251)),
            chords=_BASE_MOTION,
            goal_x=(368, 408),
            goal_y=(238, 260),
            goal_grounded=True,
            chunk=3,
            width=100,
            jobs=24,
            tube=80,
            watch=_WATCH_IFRAMES,
            energy_weight=8.0,
            max_damage=20,
            max_frames=80,
            max_drop=80,
            miss_cost=16,
            footing_quota=0.25,
        ),
        label=f"{label}_r16",
    )

    if read_room_tile_type(env, 9, 23) != 0:
        for _ in range(24):
            if 374 <= session.state.samus_x <= 398 and session.state.vertical_direction == 0:
                break
            hold(session, 1, *moonwalk_steer(session.state, 384, tol=6, dash=False), reason=f"{label}_pb_pos")
        place_power_bomb(session, label=f"{label}_pb")
        # Overlap unmorph, beam re-select, and centering at x=384 with the PB fuse.
        stand_fully(session, label=f"{label}_pb_stand")
        ensure_beam_ready(session, label=label)
        for _ in range(150):
            if read_room_tile_type(env, 9, 23) == 0:
                break
            st = session.state
            if st.samus_x < 378:
                hold(session, 1, "RIGHT", reason=f"{label}_pb_center")
            elif st.samus_x > 390:
                hold(session, 1, "LEFT", reason=f"{label}_pb_center")
            else:
                hold(session, 1, reason=f"{label}_pb_wait")
        else:
            raise TimeoutError(f"{label}: r09 c23 PB ceiling did not break")

    # 3a. Climb cleanly out of the bombed sand shaft onto the r08 lip (x=444..490, grounded y=80..120).
    st = session.state
    _play_clean_first(
        session,
        BeamSpec(
            room=rr.ROOM_WASTELAND,
            guide=((st.samus_x, st.samus_y), (384, 180), (384, 108), (456, 107)),
            chords=_BASE_MOTION,
            goal_x=(444, 492),
            goal_y=(80, 120),
            goal_grounded=True,
            chunk=3,
            width=160,
            jobs=24,
            tube=95,
            watch=_WATCH_IFRAMES,
            energy_weight=8.0,
            max_damage=45,
            max_frames=140,
        ),
        label=f"{label}_climb_out",
    )

    # 3b. Sprint east along the r11 floor past the upper pirates into the r09 morph tunnel entrance.
    ram = env.get_ram()
    hunters = tuple(
        (0x0F78 + i * 0x40 + off, 16)
        for i in range(16)
        if (int(ram[0x0F78 + i * 0x40]) | int(ram[0x0F79 + i * 0x40]) << 8) == 0xDA3F
        for off in (2, 6)
    )
    st = session.state
    sprint_spec = BeamSpec(
        room=rr.ROOM_WASTELAND,
        guide=((st.samus_x, st.samus_y), (510, 171), (660, 171), (820, 171), (952, 150)),
        chords=_EAST_PUMP_CHORDS + ("L+A", "L+B+A", "L+B", "L+X"),
        goal_x=(934, 968),
        goal_y=(125, 168),
        chunk=3,
        width=260,
        jobs=24,
        tube=160,
        watch=_WATCH_IFRAMES + hunters,
        energy_weight=4.0,
        max_damage=65,
        max_frames=240,
    )
    try:
        play_beam(
            session,
            replace(sprint_spec, no_damage=True, max_damage=0, max_frames=240),
            label=f"{label}_sprint_east_clean",
        )
    except TimeoutError:
        try:
            play_beam(session, sprint_spec, label=f"{label}_sprint_east")
        except TimeoutError:
            play_beam(
                session,
                replace(sprint_spec, max_damage=95, energy_weight=3.0, width=280, max_frames=320),
                label=f"{label}_sprint_east_wide",
            )

    # 4. Morph roll east through r09 tunnel bombing c61 and c80 early, then clear the c82 spike cleanly.
    morph_pose_confirmed(session, label=f"{label}_tunnel_morph")
    if session.state.selected_item != 0:
        fast_select_weapon(session, 0, label=f"{label}_tunnel_beam")
    for tile_col, drop_x, lim in ((61, 964, 160), (80, 1268, 220)):
        bomb_cd = 0
        for _ in range(lim):
            st = check_alive_and_room(session, (rr.ROOM_WASTELAND,), label=label)
            if read_room_tile_type(env, 9, tile_col) == 0:
                break
            if st.samus_x >= drop_x and bomb_cd <= 0:
                hold(session, 2, "RIGHT", "X", reason=f"{label}_b{tile_col}")
                bomb_cd = 52
            else:
                hold(session, 1, "RIGHT", reason=f"{label}_r{tile_col}")
                bomb_cd = max(0, bomb_cd - 1)
        else:
            raise TimeoutError(f"{label}: failed to bomb r09 c{tile_col}")

    # Roll past the c81 ceiling and c82 spike (x=1312..1328; left edge clears at x>=1338) before unmorphing.
    for _ in range(55):
        if session.state.samus_x >= 1338:
            break
        hold(session, 1, "RIGHT", reason=f"{label}_tunnel_out")
    for _ in range(24):
        if session.state.pose in (1, 2, 9, 10, 11, 12, 25, 26, 41, 42):
            break
        hold(session, 1, "UP", "RIGHT", reason=f"{label}_unm1")
        hold(session, 1, "RIGHT", reason=f"{label}_unm2")
    stand_fully(session, label=f"{label}_tunnel_stand")
    ensure_beam_ready(session, label=label)

    # 5. Hop onto r08 c86 step or r07 c87..88 pillar, shoot r02 c86 ceiling cap, and jump straight into 0xB585.
    st = session.state
    _play_clean_first(
        session,
        BeamSpec(
            room=rr.ROOM_WASTELAND,
            guide=((st.samus_x, st.samus_y), (1388, 108), (1408, 92)),
            chords=_BASE_MOTION,
            goal_x=(1376, 1432),
            goal_y=(78, 114),
            goal_grounded=True,
            chunk=3,
            width=120,
            jobs=24,
            tube=85,
            watch=_WATCH_IFRAMES,
            energy_weight=8.0,
            max_damage=20,
            max_frames=120,
            max_drop=90,
            miss_cost=16,
            footing_quota=0.25,
        ),
        label=f"{label}_pillar",
    )
    if read_room_tile_type(env, 2, 86) != 0:
        cap_x = 1384 if session.state.samus_y > 100 else 1408
        rr._shoot_up_until_clear(session, 2, 86, target_x=cap_x, label=f"{label}_cap", hop=True)
    st = session.state
    door_spec = BeamSpec(
        room=rr.ROOM_WASTELAND,
        guide=((st.samus_x, st.samus_y), (1408, 48), (1408, 16)),
        chords=("-", "L", "R", "A", "L+A", "R+A", "U+X", "U+A"),
        goal="door",
        goal_x=(1376, 1440),
        goal_y=(0, 48),
        chunk=3,
        width=90,
        jobs=24,
        tube=80,
        watch=_WATCH_IFRAMES,
        energy_weight=6.0,
        max_damage=20,
        max_frames=120,
    )
    return play_door_leg(session, (door_spec,), rr.ROOM_RED_KIHUNTER, label=f"{label}_door", keep=3)


def play_prkd_red_kihunter_return(session: ControllerSession) -> SuperMetroidState:
    """Row 127 (0xB585 -> 0xB6EE): Red Kihunter Shaft return without Space Jump/Screw Attack."""
    label = "prkd_red_kihunter_return"
    require_room(session, rr.ROOM_RED_KIHUNTER, label)
    env = session.env
    ensure_beam_ready(session, label=label)

    # 1. Fast hop onto r72 ledge (568..592), bomb r71 c35 while pre-selecting PB for free,
    # roll west with 1-frame PB drop at x<=370 and Y-cancel back to bombs, then bomb-jump c9.
    if session.state.samus_x > 220 and session.state.samus_y > 1130:
        st = session.state
        play_beam(
            session,
            BeamSpec(
                room=rr.ROOM_RED_KIHUNTER,
                guide=((st.samus_x, st.samus_y), (610, 1152), (576, 1156)),
                chords=("-", "L", "L+A", "L+B", "L+B+A", "D", "D+L", "D+A", "L+D+A"),
                goal_x=(568, 592),
                goal_y=(1132, 1166),
                chunk=2,
                width=120,
                jobs=24,
                tube=80,
                no_damage=True,
                max_frames=90,
            ),
            label=f"{label}_r72_hop",
        )
        morph_pose_confirmed(session, label=f"{label}_morph_r72")
        if session.state.selected_item != 0:
            fast_select_weapon(session, 0, label=f"{label}_beam_r72")
        if read_room_tile_type(env, 71, 35) != 0:
            for _ in range(40):
                if session.state.samus_x <= 582:
                    break
                hold(session, 1, "LEFT", reason=f"{label}_to35")
            hold(session, 2, "X", reason=f"{label}_b35")
            # Pre-select Power Bomb during the 55f c35 fuse so the roll west has zero stop.
            if session.state.power_bombs >= 2 and read_room_tile_type(env, 72, 12) != 0:
                fast_select_weapon(session, 3, label=f"{label}_presel_pb")
            for _ in range(110):
                check_alive_and_room(session, (rr.ROOM_RED_KIHUNTER,), label=label)
                if read_room_tile_type(env, 71, 35) == 0:
                    break
                # Step slightly right onto x=586 (still on c36) to avoid upward bomb bounce.
                if session.state.samus_x < 586:
                    hold(session, 1, "RIGHT", reason=f"{label}_dodge35")
                else:
                    hold(session, 1, reason=f"{label}_wait35")
        if read_room_tile_type(env, 71, 35) != 0:
            rr._morph_bomb_through(
                session, tile_row=71, tile_col=35, approach_x=580, direction="LEFT",
                pass_x=540, label=f"{label}_b35_fb",
            )

        # Roll west full-speed; 1-frame PB drop at x<=370 (breaks c12, c10, c9 AND finishes PB early
        # so the c9 bomb-jump can drop immediately on arrival), then Y-cancel back to regular bombs.
        pb_laid_early = False
        for _ in range(300):
            st = check_alive_and_room(session, (rr.ROOM_RED_KIHUNTER,), label=label)
            if (
                st.samus_x <= 167
                and read_room_tile_type(env, 71, 9) == 0
                and read_room_tile_type(env, 72, 10) == 0
            ):
                break
            if (
                not pb_laid_early
                and st.samus_x <= 370
                and st.power_bombs >= 2
                and st.selected_item == 3
                and read_room_tile_type(env, 72, 12) != 0
            ):
                hold(session, 1, "LEFT", "X", reason=f"{label}_pb_r72_early")
                pb_laid_early = True
            elif pb_laid_early and st.selected_item != 0 and st.samus_x <= 220:
                hold(session, 1, "LEFT", "Y", reason=f"{label}_cancel_pb_roll")
            else:
                hold(session, 1, "LEFT", reason=f"{label}_roll_west")
        if not pb_laid_early and session.state.power_bombs >= 2 and read_room_tile_type(env, 72, 12) != 0:
            place_power_bomb(session, label=f"{label}_pb_r72")
            for _ in range(140):
                check_alive_and_room(session, (rr.ROOM_RED_KIHUNTER,), label=label)
                if read_room_tile_type(env, 71, 9) == 0 and read_room_tile_type(env, 72, 10) == 0:
                    break
                hold(session, 1, "LEFT", reason=f"{label}_pb_wait")
        if session.state.selected_item != 0:
            fast_select_weapon(session, 0, label=f"{label}_beam_c12")
        if read_room_tile_type(env, 72, 12) != 0:
            rr._morph_bomb_through(
                session, tile_row=72, tile_col=12, approach_x=228, direction="LEFT",
                pass_x=200, label=f"{label}_b12",
            )
        if read_room_tile_type(env, 72, 10) != 0:
            rr._morph_bomb_through(
                session, tile_row=72, tile_col=10, approach_x=196, direction="LEFT",
                pass_x=166, label=f"{label}_b10",
            )
        # Single bomb-jump at x<=167 onto r71 c9 (polls bomb projectile slots so it drops the exact
        # frame the PB finishes, then unmorphs immediately while moving left into the open shaft).
        for _ in range(180):
            st = check_alive_and_room(session, (rr.ROOM_RED_KIHUNTER,), label=label)
            if st.samus_x <= 148:
                break
            if st.samus_x > 168:
                hold(session, 1, "LEFT", reason=f"{label}_to_step")
                continue
            has_bomb = any((read_wram_u16(env, 0x0C18 + 2 * i) & 0x0F00) == 0x0500 for i in range(5, 10))
            if not has_bomb:
                hold(session, 2, "LEFT", "X", reason=f"{label}_b9_bj")
                hold(session, 2, "LEFT", reason=f"{label}_b9_bjg")
            else:
                hold(session, 1, "LEFT", reason=f"{label}_b9_bjl")
        if session.state.samus_x > 148:
            raise TimeoutError(f"{label}: failed r72->r71 step at ({session.state.samus_x},{session.state.samus_y})")
        for _ in range(25):
            if session.state.pose in (1, 2, 9, 10, 11, 12, 25, 26, 41, 42):
                break
            hold(session, 1, "UP", "LEFT", reason=f"{label}_unm1")
            hold(session, 1, "LEFT", reason=f"{label}_unm2")
        stand_fully(session, label=f"{label}_shaft_stand")
        ensure_beam_ready(session, label=label)

    climb_chords = _BASE_MOTION + ("R+A+X", "L+A+X", "R+B+X", "L+B+X", "A+X", "U+A+X")

    # 2a. Climb bottom shaft over the c6 spire directly into the r58 c1..3 opening (x=16..56, y<=945)!
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=rr.ROOM_RED_KIHUNTER,
            guide=((st.samus_x, st.samus_y), (144, 1055), (140, 968), (44, 960), (38, 918)),
            chords=_BASE_MOTION, goal_x=(20, 56), goal_y=(880, 945),
            chunk=3, width=160, jobs=24, tube=95, no_damage=True,
            max_frames=200, max_drop=110, miss_cost=14, footing_quota=0.28,
        ),
        label=f"{label}_leg1a",
    )

    # 2b+2c. Wall-kick up c1..3 past r58, cross r57 east and climb the r49 east gap (c10..14)
    # past the lower Red Kihunter.
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=rr.ROOM_RED_KIHUNTER,
            guide=((st.samus_x, st.samus_y), (40, 888), (145, 891), (204, 830), (200, 755)),
            chords=climb_chords, goal_x=(164, 232), goal_y=(720, 772),
            chunk=3, width=280, jobs=24, tube=100, no_damage=True, watch=_WATCH_IFRAMES,
            max_frames=320, max_drop=120, miss_cost=16, footing_quota=0.28,
        ),
        label=f"{label}_leg1b2a",
    )

    # 2d. Cross r48 west past lower Red Kihunter and climb up r44 west gap (c1..3).
    st = session.state
    # KiHunter_Func_1 starts a swoop when Samus is within 96px horizontally and at least 32px below.
    # Keep its position and AI in the search key so a safe later crossing survives pruning.
    lower_kihunters = [
        base for base in range(0x0F78, 0x0F78 + 64 * st.num_enemies, 64)
        if read_wram_u16(env, base) == 0xEBBF and read_wram_u16(env, base + 6) > 680
    ]
    hunter_watch = tuple(
        (base + offset, bucket)
        for base in lower_kihunters
        for offset, bucket in ((2, 8), (6, 8), (0x14, 100), (0x30, 1))
    )
    play_beam(
        session,
        BeamSpec(
            room=rr.ROOM_RED_KIHUNTER,
            guide=((st.samus_x, st.samus_y), (120, 745), (42, 735), (40, 665)),
            chords=climb_chords + ("L+r+X", "L+r+A+X", "R+r+A+X"),
            goal_x=(20, 76), goal_y=(635, 694),
            chunk=3, width=320, jobs=24, tube=120, no_damage=True,
            watch=_WATCH_IFRAMES + hunter_watch,
            max_frames=420, max_drop=130, miss_cost=18, footing_quota=0.28,
        ),
        label=f"{label}_leg2b",
    )

    # 2e. Climb past middle Red Kihunter (r44 -> r39 east -> r35 east ledge, y~539).
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=rr.ROOM_RED_KIHUNTER,
            guide=((st.samus_x, st.samus_y), (150, 645), (188, 595), (110, 558), (192, 539)),
            chords=climb_chords, goal_x=(164, 232), goal_y=(520, 554), goal_grounded=True,
            chunk=3, width=180, jobs=24, tube=105, no_damage=True,
            max_frames=280, max_drop=120, miss_cost=18, footing_quota=0.28,
        ),
        label=f"{label}_leg2c",
    )

    # 2f. Climb past upper Red Kihunter through the r31 east opening (c11..14) to r26 west (c2..5).
    # Keep as one leg with lookahead_segs=2 so the beam cannot look through the solid r31 c0..10
    # floor. When HP>=145 (leaving E>=95 after 1 hit, plenty for R130 acid + E>=54 into R131),
    # allow 1 Kihunter hit so we cut through a walking Kihunter on r29 in ~111f instead of waiting 279f.
    st = session.state
    leg3a_base = BeamSpec(
        room=rr.ROOM_RED_KIHUNTER,
        guide=((st.samus_x, st.samus_y), (204, 496), (200, 460), (140, 456), (58, 435), (58, 395)),
        chords=climb_chords,
        goal_x=(24, 96), goal_y=(360, 412),
        chunk=3, width=240, jobs=24, tube=115, lookahead_segs=2,
        watch=_WATCH_IFRAMES, no_damage=True,
        max_frames=320, max_drop=120, miss_cost=18, footing_quota=0.28,
    )
    if st.health >= 145:
        try:
            play_beam(
                session,
                replace(leg3a_base, no_damage=False, max_damage=60, energy_weight=1.0, max_frames=200),
                label=f"{label}_leg3a",
            )
        except TimeoutError:
            play_beam(
                session,
                replace(leg3a_base, no_damage=False, max_damage=60, energy_weight=1.0, width=280, max_frames=320),
                label=f"{label}_leg3a_wide",
            )
    else:
        try:
            play_beam(session, leg3a_base, label=f"{label}_leg3a")
        except TimeoutError:
            play_beam(
                session,
                replace(
                    leg3a_base,
                    no_damage=False,
                    max_damage=60,
                    energy_weight=2.0,
                    width=280,
                    max_frames=320,
                ),
                label=f"{label}_leg3a_wide",
            )

    # 2g. Climb r26 west -> east into c10..14 chimney -> r21 ledge under r16 c7..8 / r10 c9.
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=rr.ROOM_RED_KIHUNTER,
            guide=((st.samus_x, st.samus_y), (168, 368), (180, 330), (140, 315)),
            chords=climb_chords, goal_x=(118, 160), goal_y=(290, 345), goal_grounded=True,
            chunk=3, width=160, jobs=24, tube=100, no_damage=True,
            max_frames=240, max_drop=120, miss_cost=18, footing_quota=0.28,
        ),
        label=f"{label}_leg3b",
    )

    # 3. One Wave+Spazer upward hop-shot from r21 at x=148 clears r16 c7..8, r10 c9, and r09 c9
    # together; then one direct door leg climbs straight through the shaft into Fireflea (0xB6EE).
    if (
        read_room_tile_type(env, 10, 9) != 0
        or read_room_tile_type(env, 9, 9) != 0
        or read_room_tile_type(env, 16, 7) != 0
    ):
        if read_room_tile_type(env, 10, 9) != 0:
            rr._shoot_up_until_clear(session, 10, 9, target_x=148, label=f"{label}_r10", hop=True)
        if read_room_tile_type(env, 9, 9) != 0:
            rr._shoot_up_until_clear(session, 9, 9, target_x=148, label=f"{label}_r09", hop=True)
        if read_room_tile_type(env, 16, 7) != 0:
            rr._shoot_up_until_clear(session, 16, 7, target_x=122, label=f"{label}_r16", hop=True)

    st = session.state
    door_spec = BeamSpec(
        room=rr.ROOM_RED_KIHUNTER,
        guide=((st.samus_x, st.samus_y), (132, 240), (148, 195), (152, 130), (200, 128), (235, 132)),
        chords=_EAST_PUMP_CHORDS + ("U+X", "L+A", "L+B+A"),
        goal="door", goal_x=(215, 255), goal_y=(90, 160),
        chunk=3, width=180, jobs=24, tube=95, no_damage=True,
        max_frames=200, max_drop=110, miss_cost=16, footing_quota=0.25,
    )
    return play_door_leg(session, (door_spec,), rr.ROOM_FIREFLEA, label=f"{label}_door", keep=3)


def play_prkd_fireflea_return(session: ControllerSession) -> SuperMetroidState:
    """Row 128 (0xB6EE -> 0xB510): Lower Norfair Fireflea Room climb without Space Jump."""
    label = "prkd_fireflea_return"
    require_room(session, rr.ROOM_FIREFLEA, label)
    ensure_beam_ready(session, label=label)

    # 1. Climb r51 west -> r42 east gap.
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=rr.ROOM_FIREFLEA,
            guide=((st.samus_x, st.samus_y), (304, 815), (340, 745), (464, 672), (464, 635)),
            chords=_BASE_MOTION, goal_x=(420, 496), goal_y=(600, 672),
            chunk=3, width=160, jobs=24, tube=100, no_damage=True,
            max_frames=260, max_drop=120, miss_cost=16, footing_quota=0.28,
        ),
        label=f"{label}_leg1",
    )

    # 2. Climb r42 east -> r32 west gap.
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=rr.ROOM_FIREFLEA,
            guide=((st.samus_x, st.samus_y), (380, 580), (296, 512), (296, 475)),
            chords=_BASE_MOTION, goal_x=(270, 340), goal_y=(440, 512),
            chunk=3, width=160, jobs=24, tube=100, no_damage=True,
            max_frames=240, max_drop=120, miss_cost=16, footing_quota=0.28,
        ),
        label=f"{label}_leg2",
    )

    # 3-4. Climb r32 west -> r22 east gap -> r15 west -> through the r10 c23..24 gap
    # (x=384) onto the r09 upper corridor. Planned as one leg first: split at r12..14,
    # some entries hand over with a Fireflea hit already unavoidable (PRKD v3 r128),
    # and the energy is needed in Three Musketeers' acid two rooms later.
    st = session.state
    leg3 = BeamSpec(
        room=rr.ROOM_FIREFLEA,
        guide=((st.samus_x, st.samus_y), (385, 420), (464, 352), (410, 290), (324, 240), (384, 192)),
        chords=_BASE_MOTION, goal_x=(300, 430), goal_y=(170, 232),
        chunk=3, width=180, jobs=24, tube=105, no_damage=True,
        max_frames=300, max_drop=130, miss_cost=16, footing_quota=0.28,
    )
    try:
        play_beam(
            session,
            replace(leg3, guide=leg3.guide + ((384, 135),),
                    goal_x=(344, 424), goal_y=(95, 148), width=200, max_frames=460),
            label=f"{label}_leg34",
        )
    except TimeoutError:
        play_beam(session, leg3, label=f"{label}_leg3")
        st = session.state
        r10 = BeamSpec(
            room=rr.ROOM_FIREFLEA,
            guide=((st.samus_x, st.samus_y), (390, 195), (384, 135)),
            chords=_BASE_MOTION, goal_x=(344, 424), goal_y=(95, 148),
            chunk=3, width=120, jobs=24, tube=85, no_damage=True,
            max_frames=160, max_drop=110, miss_cost=16, footing_quota=0.25,
        )
        try:
            play_beam(session, r10, label=f"{label}_r10")
        except TimeoutError:
            print(f"[{label}] r10 gap: no damage-free line, widening (max_damage 20)", flush=True)
            play_beam(
                session,
                replace(r10, width=200, max_frames=260, no_damage=False, max_damage=20,
                        energy_weight=4.0),
                label=f"{label}_r10_wide",
            )

    # 5. Sprint west along the top corridor to the west door (0xB510).
    st = session.state
    door_spec = BeamSpec(
        room=rr.ROOM_FIREFLEA,
        guide=((st.samus_x, st.samus_y), (260, 132), (120, 132), (24, 132)),
        chords=with_pumps(_BASE_MOTION + ("L+B+X", "L+A+X")),
        goal="door", goal_x=(12, 48), goal_y=(90, 160),
        chunk=3, width=120, jobs=24, tube=95, no_damage=True, max_frames=200,
    )
    return play_door_leg(session, (door_spec,), rr.ROOM_SPRING_BALL_MAZE, label=f"{label}_door", keep=3)


def play_prkd_spring_ball_maze_return(session: ControllerSession) -> SuperMetroidState:
    """Row 129 (0xB510 -> 0xB656): Spring Ball Maze west shaft climb without Space Jump."""
    label = "prkd_spring_ball_maze_return"
    require_room(session, rr.ROOM_SPRING_BALL_MAZE, label)
    ensure_beam_ready(session, label=label)

    # 1. Cross west over spikes to the west shaft base (c7..11, y~380..440).
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=rr.ROOM_SPRING_BALL_MAZE,
            guide=((st.samus_x, st.samus_y), (350, 390), (240, 390), (144, 415)),
            chords=_BASE_MOTION, goal_x=(105, 195), goal_y=(340, 445),
            chunk=3, width=120, jobs=24, tube=100, no_damage=True, max_frames=180,
        ),
        label=f"{label}_west",
    )

    # 2. Wall-kick up the west shaft (r20 c7..11 -> r15 c4..6 -> r10 c7..10) to r09 top corridor.
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=rr.ROOM_SPRING_BALL_MAZE,
            guide=((st.samus_x, st.samus_y), (144, 320), (144, 260), (88, 225), (144, 155), (144, 128)),
            chords=_BASE_MOTION, goal_x=(104, 185), goal_y=(96, 148),
            chunk=3, width=160, jobs=24, tube=90, no_damage=True,
            max_frames=260, max_drop=120, miss_cost=16, footing_quota=0.28,
        ),
        label=f"{label}_climb",
    )

    # 3. Exit west blue door to Three Musketeers' Room (0xB656).
    st = session.state
    door_spec = BeamSpec(
        room=rr.ROOM_SPRING_BALL_MAZE,
        guide=((st.samus_x, st.samus_y), (80, 132), (24, 132)),
        chords=_BASE_MOTION + ("L+B+X", "L+A+X"),
        goal="door", goal_x=(12, 48), goal_y=(90, 160),
        chunk=3, width=90, jobs=24, tube=85, no_damage=True, max_frames=140,
    )
    return play_door_leg(session, (door_spec,), rr.ROOM_THREE_MUSKETEERS, label=f"{label}_door", keep=3)


def play_prkd_three_musketeers_return(session: ControllerSession) -> SuperMetroidState:
    """Row 130 (0xB656 -> 0xAD5E): Three Musketeers' Room without Space Jump/Screw Attack."""
    label = "prkd_three_musketeers_return"
    require_room(session, rr.ROOM_THREE_MUSKETEERS, label)
    env = session.env
    ensure_beam_ready(session, label=label)

    # 1. Cross under c56, over c51, under c46, over c41 in 4 short wall-separated hops so lookahead
    # never stalls behind a wall; allow a 1-4 HP acid graze (reclaimed 4x over by the fast acid exit).
    east_chords = with_pumps(("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B", "L+B+X", "L+A+X"))
    hops = (
        ("u56", ((945, 655), (896, 668), (856, 668)), (836, 886), (635, 708), 100),
        ("o51", ((848, 592), (792, 592)), (756, 802), (555, 628), 120),
        ("u46", ((784, 668), (744, 672), (696, 672)), (680, 728), (645, 708), 120),
        ("o41", ((684, 592), (624, 592)), (596, 646), (555, 635), 120),
    )
    for hop_name, pts, gx, gy, mf in hops:
        st = session.state
        hop_spec = BeamSpec(
            room=rr.ROOM_THREE_MUSKETEERS,
            guide=((st.samus_x, st.samus_y),) + pts,
            chords=east_chords,
            goal_x=gx,
            goal_y=gy,
            chunk=3,
            width=140,
            jobs=24,
            tube=115,
            no_damage=False,
            max_damage=6,
            energy_weight=3.0,
            max_frames=mf,
        )
        try:
            play_beam(session, hop_spec, label=f"{label}_{hop_name}")
        except TimeoutError:
            wide_chords = east_chords + ("D", "L+D") if hop_name in ("u56", "u46") else east_chords
            play_beam(
                session,
                replace(hop_spec, chords=wide_chords, max_damage=35, width=220, tube=135, max_frames=mf + 80),
                label=f"{label}_{hop_name}_wide",
            )

    # 2. Drop to r44 floor, morph, roll west to c23..24 (x<=388), and crouch-jump straight out of acid!
    for _ in range(90):
        st = check_alive_and_room(session, (rr.ROOM_THREE_MUSKETEERS,), label=label)
        if st.samus_y >= 695 and st.vertical_direction == 0:
            break
        hold(session, 1, *moonwalk_steer(st, 584, tol=8, dash=False), reason=f"{label}_drop_r44")
    morph_pose_confirmed(session, label=f"{label}_morph")
    for _ in range(180):
        st = check_alive_and_room(session, (rr.ROOM_THREE_MUSKETEERS,), label=label)
        if st.samus_x <= 388:
            break
        hold(session, 1, "LEFT", reason=f"{label}_roll_r44")
    else:
        raise TimeoutError(f"{label}: stalled in r44 morph tunnel at ({session.state.samus_x},{session.state.samus_y})")
    # Instant crouch-jump out of the acid (18f vs 54f stand_fully, saving ~36f and ~15 HP!).
    hold(session, 2, "UP", reason=f"{label}_acid_crouch")
    for _ in range(18):
        st = check_alive_and_room(session, (rr.ROOM_THREE_MUSKETEERS,), label=label)
        if st.pose == 0x28:
            break
        steer = ("RIGHT",) if st.samus_x < 378 else (("LEFT",) if st.samus_x > 390 else ())
        hold(session, 1, *steer, reason=f"{label}_wait_crouch")
    for _ in range(35):
        st = check_alive_and_room(session, (rr.ROOM_THREE_MUSKETEERS,), label=label)
        if st.samus_y <= 645:
            break
        steer = ("RIGHT",) if st.samus_x < 378 else (("LEFT",) if st.samus_x > 388 else ())
        hold(session, 1, *steer, "A", reason=f"{label}_acid_exit")
    ensure_beam_ready(session, label=label)

    climb_chords = _BASE_MOTION + ("R+A+X", "L+A+X", "R+B+X", "L+B+X", "A+X", "U+A+X")

    # 3a. Wall-kick up Chimney 1 (r34..36 c18) to r33.
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=rr.ROOM_THREE_MUSKETEERS,
            guide=((st.samus_x, st.samus_y), (350, 625), (296, 610), (296, 540), (316, 520)),
            chords=climb_chords, goal_x=(284, 340), goal_y=(495, 530),
            chunk=3, width=180, jobs=24, tube=95, energy_weight=10.0, max_damage=12,
            max_frames=240, max_drop=120, miss_cost=16, footing_quota=0.28,
        ),
        label=f"{label}_chimney1",
    )

    # 3b-d. Climb Chimney 2 -> Chimney 3 -> r10..12 shot blocks -> r09 top corridor.
    # Plan on a scratch RolloutSession snapshotted BEFORE Chimney 2 so if Chimney 2 hands over
    # into an unavoidable Kihunter hit on r25, we can shift Chimney 2's exit height cleanly
    # (never combining east-going Chimney 2 with west-going Chimney 3, which creates a ceiling-
    # projection trap on r33).
    snap_c2 = session.env.em.get_state()
    st_c2 = session.state
    r10_watch = (
        (0x10002 + 2 * (12 * 64 + 23), 1),
        (0x10002 + 2 * (11 * 64 + 23), 1),
        (0x10002 + 2 * (10 * 64 + 23), 1),
    )
    r10_reward = (
        (0x10002 + 2 * (12 * 64 + 23), 1, 0, 50.0),
        (0x10002 + 2 * (11 * 64 + 23), 1, 0, 70.0),
        (0x10002 + 2 * (10 * 64 + 23), 1, 0, 100.0),
    )
    planned: list[object] = []

    class _PlanSession(RolloutSession):
        def step(self, action, reason: str = ""):
            planned.append(action.copy() if hasattr(action, "copy") else action)
            return super().step(action, reason)

    def _play_r10(ps: RolloutSession, *, allow_damage: bool) -> None:
        st = ps.state
        r10_spec = BeamSpec(
            room=rr.ROOM_THREE_MUSKETEERS,
            guide=((st.samus_x, st.samus_y), (360, 255), (384, 240), (384, 175), (356, 132)),
            chords=climb_chords, goal_x=(315, 366), goal_y=(95, 142),
            chunk=3, width=240, jobs=24, tube=105,
            watch=r10_watch + _WATCH_IFRAMES,
            reward=r10_reward,
            no_damage=True, max_frames=260, max_drop=120, miss_cost=18, footing_quota=0.28,
        )
        try:
            play_beam(ps, r10_spec, label=f"{label}_r10")
        except TimeoutError:
            if not allow_damage or st.health <= 30:
                raise
            play_beam(
                ps,
                replace(
                    r10_spec,
                    no_damage=False,
                    max_damage=min(60, st.health - 15),
                    energy_weight=6.0,
                    width=260,
                    max_frames=280,
                ),
                label=f"{label}_r10_wide",
            )

    def _play_c3_and_r10(ps: RolloutSession, *, allow_damage: bool) -> None:
        snap_c3 = session.env.em.get_state()
        idx_c3 = len(planned)
        st_c3 = ps.state
        for c3_tag, c3_gy in (("chimney3", (235, 274)), ("chimney3_hi", (235, 258))):
            del planned[idx_c3:]
            session.env.em.set_state(snap_c3)
            session.env.data.update_ram()
            try:
                play_beam(
                    ps,
                    BeamSpec(
                        room=rr.ROOM_THREE_MUSKETEERS,
                        guide=((st_c3.samus_x, st_c3.samus_y), (340, 385), (296, 360), (296, 284), (320, 256)),
                        chords=climb_chords, goal_x=(284, 345), goal_y=c3_gy,
                        chunk=3, width=260, jobs=24, tube=115, watch=_WATCH_IFRAMES, no_damage=True,
                        max_frames=300, max_drop=120, miss_cost=18, footing_quota=0.28,
                    ),
                    label=f"{label}_{c3_tag}",
                )
            except TimeoutError:
                break
            try:
                _play_r10(ps, allow_damage=allow_damage or st_c3.health >= 108)
                return
            except TimeoutError:
                pass
        del planned[idx_c3:]
        session.env.em.set_state(snap_c3)
        session.env.data.update_ram()
        c3_r10_spec = BeamSpec(
            room=rr.ROOM_THREE_MUSKETEERS,
            guide=(
                (st_c3.samus_x, st_c3.samus_y), (340, 385), (296, 360), (296, 284),
                (320, 264), (360, 255), (384, 240), (384, 175), (366, 128),
            ),
            chords=climb_chords, goal_x=(320, 384), goal_y=(95, 134),
            chunk=3, width=280, jobs=24, tube=115,
            watch=r10_watch + _WATCH_IFRAMES,
            reward=r10_reward,
            no_damage=True, max_frames=420, max_drop=130, miss_cost=18, footing_quota=0.28,
        )
        if st_c3.health >= 108:
            try:
                play_beam(
                    ps,
                    replace(
                        c3_r10_spec, no_damage=False, max_damage=60, energy_weight=1.0,
                        max_frames=300, tube=125,
                    ),
                    label=f"{label}_c3_r10_fast",
                )
                return
            except TimeoutError:
                del planned[idx_c3:]
                session.env.em.set_state(snap_c3)
                session.env.data.update_ram()
        try:
            play_beam(ps, c3_r10_spec, label=f"{label}_c3_r10")
        except TimeoutError:
            if not allow_damage or st_c3.health <= 30:
                raise
            del planned[idx_c3:]
            session.env.em.set_state(snap_c3)
            session.env.data.update_ram()
            play_beam(
                ps,
                replace(
                    c3_r10_spec,
                    no_damage=False,
                    max_damage=min(60, st_c3.health - 15),
                    energy_weight=6.0,
                    max_frames=460,
                    tube=130,
                ),
                label=f"{label}_c3_r10_wide",
            )

    # Exhaust damage-free chimney2 exit phases BEFORE ever allowing a 50-HP Kihunter hit when E<108,
    # preserving E>=54 entering Single Chamber (R131). If the earliest arrival traps Samus on r25
    # against kh2, a search-triggered phase shift (+32f/+20f) clears r25 cleanly damageless.
    c2_attempts = (
        ("chimney2", 0, (355, 398), (365, 396), _WATCH_IFRAMES, True, 0, 260, False),
        ("chimney2_p32", 32, (355, 398), (365, 396), _WATCH_IFRAMES, True, 0, 260, False),
        ("chimney2_p20", 20, (355, 398), (365, 396), _WATCH_IFRAMES, True, 0, 260, False),
        ("chimney2_wide", 0, (355, 398), (365, 396), _WATCH_IFRAMES, False, min(60, max(0, st_c2.health - 15)), 260, True),
    )
    last_err: Exception | None = None
    for c2_tag, delay_f, gx, gy, watch_c2, nodmg_c2, md_c2, w_c2, allow_dmg in c2_attempts:
        planned.clear()
        session.env.em.set_state(snap_c2)
        session.env.data.update_ram()
        ps = _PlanSession(session.env)
        try:
            if delay_f:
                print(f"[{label}] shifting chimney2 entry +{delay_f}f after earlier r25 Kihunter trap", flush=True)
                hold(ps, delay_f, reason=f"{label}_{c2_tag}_shift")
                if nodmg_c2 and ps.state.health < st_c2.health:
                    raise TimeoutError(f"{label}_{c2_tag}: took damage during phase shift")
            st_cur = ps.state
            play_beam(
                ps,
                BeamSpec(
                    room=rr.ROOM_THREE_MUSKETEERS,
                    guide=((st_cur.samus_x, st_cur.samus_y), (345, 515), (392, 488), (392, 412), (374, 392)),
                    chords=climb_chords, goal_x=gx, goal_y=gy,
                    chunk=3, width=w_c2, jobs=24, tube=115, watch=watch_c2,
                    no_damage=nodmg_c2, max_damage=md_c2, energy_weight=6.0,
                    max_frames=260, max_drop=120, miss_cost=16, footing_quota=0.28,
                ),
                label=f"{label}_{c2_tag}",
            )
            _play_c3_and_r10(ps, allow_damage=allow_dmg)
            last_err = None
            break
        except TimeoutError as exc:
            last_err = exc
    if last_err is not None:
        raise last_err
    session.env.em.set_state(snap_c2)
    session.env.data.update_ram()
    for act in planned:
        session.step(act, f"{label}_c23_r10_play")

    # 4. Exit top-west blue door into Single Chamber (0xAD5E).
    st = session.state
    door_spec = BeamSpec(
        room=rr.ROOM_THREE_MUSKETEERS,
        guide=((st.samus_x, st.samus_y), (312, 132), (272, 132)),
        chords=with_pumps(_BASE_MOTION + ("L+B+X", "L+A+X", "L+B+A+X")),
        goal="door", goal_x=(260, 295), goal_y=(90, 160),
        chunk=3, width=110, jobs=24, tube=85, no_damage=True, max_frames=140,
    )
    return play_door_leg(session, (door_spec,), rr.ROOM_SINGLE_CHAMBER, label=f"{label}_door", keep=3)


__all__ = [
    "play_prkd_fireflea_return",
    "play_prkd_ln_farming_return",
    "play_prkd_metal_pirates_return",
    "play_prkd_plowerhouse_return",
    "play_prkd_red_kihunter_return",
    "play_prkd_spring_ball_maze_return",
    "play_prkd_three_musketeers_return",
    "play_prkd_wasteland_return",
]
