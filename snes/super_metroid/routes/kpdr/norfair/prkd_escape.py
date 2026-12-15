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
_WEST_PUMP_CHORDS = with_pumps(("-", "L", "R", "A", "L+A", "R+A", "L+B", "L+A+B", "L+X", "L+B+X", "L+A+X", "L+B+A+X"))
_BASE_MOTION = ("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B", "U+X", "R+X", "L+X")
_LEAN_CLIMB = ("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B")
_DASH_CLIMB_10 = ("B", "L+B", "R+B", "B+A", "L+B+A", "R+B+A", "L+A", "R+A", "L", "R")
_DASH_CLIMB_10_PUMP = with_pumps(_DASH_CLIMB_10)
_DASH_CLIMB = ("-", "A", "B", "L+B", "R+B", "B+A", "L+B+A", "R+B+A", "L+A", "R+A", "L", "R")
_DASH_CLIMB_PUMP = with_pumps(_DASH_CLIMB)
_MORPH_POSES = (0x1D, 0x1E, 0x1F, 0x31, 0x32, 0x41, 0x79, 0x7A, 0x7B, 0x7C)


def _fast_morph(session: ControllerSession, move: str | None = None, *, label: str) -> None:
    """Morph in ~10-12f while keeping horizontal motion, falling back to morph_pose_confirmed."""
    if session.state.pose in _MORPH_POSES:
        return
    btns_d = ("DOWN", move) if move else ("DOWN",)
    btns_m = (move,) if move else ()
    for _ in range(4):
        if session.state.pose in _MORPH_POSES:
            return
        hold(session, 2, *btns_d, reason=f"{label}_d")
        hold(session, 2, *btns_m, reason=f"{label}_g")
    if session.state.pose not in _MORPH_POSES:
        morph_pose_confirmed(session, label=label)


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
                   (460, 118), (556, 123), (660, 124), (745, 139)),
            chords=_EAST_PUMP_CHORDS, goal="door", goal_x=(720, 768), goal_y=(90, 162),
            chunk=3, width=220, per_cell=20, jobs=24, tube=115, watch=_WATCH_IFRAMES,
            speed_weight=6.0, no_damage=False, max_damage=10, energy_weight=3.0, max_frames=440,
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

    Arm-pumped island crossing allowing a single 10-HP magma creature damage boost (max_damage=20,
    preserving E>=143 so Red Kihunter's fast 62f leg3a stays funded).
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
        chords=_EAST_PUMP_CHORDS,
        goal="door",
        goal_x=(720, 768),
        goal_y=(84, 162),
        chunk=3,
        width=280,
        jobs=24,
        tube=125,
        speed_weight=12.0,
        watch=_WATCH_IFRAMES,
        energy_weight=0.25,
        max_damage=35,
        max_frames=320,
        extra_frames=12,
    )
    try:
        return play_door_leg(session, (spec,), rr.ROOM_METAL_PIRATES, label=label, keep=10)
    except TimeoutError:
        wide = replace(spec, chunk=4, width=360, max_damage=40, energy_weight=4.0, max_frames=480)
        return play_door_leg(session, (wide,), rr.ROOM_METAL_PIRATES, label=f"{label}_wide", keep=3)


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

    # 1a. Position safely on r42 ledge (x=350..356) and break out once e9 drops past y=612.
    if read_wram_u16(env, e9_y_addr) < 612:
        print(f"[{label}] waiting on r42 ledge for lower shaft plug (0xDFFF) to drop", flush=True)
        for _ in range(150):
            st = check_alive_and_room(session, (rr.ROOM_WASTELAND,), label=label)
            if read_wram_u16(env, e9_y_addr) >= 612:
                break
            if st.samus_x < 342:
                hold(session, 1, "RIGHT", "B", reason=f"{label}_to_e9")
            elif st.samus_x < 349:
                hold(session, 1, "RIGHT", reason=f"{label}_align_e9")
            elif st.samus_x > 356:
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
            width=180,
            jobs=24,
            tube=95,
            watch=_WATCH_IFRAMES + ((e9_y_addr, 8),),
            energy_weight=8.0,
            max_damage=35,
            max_frames=140,
            max_drop=90,
            miss_cost=16,
            footing_quota=0.28,
        ),
        label=f"{label}_climb1",
    )

    # 1c. Pre-select PB during the e11 wait for free, then launch once e11 drops past r21 (y>=372).
    if read_room_tile_type(env, 9, 23) != 0 and session.state.selected_item != 3:
        fast_select_weapon(session, 3, label=f"{label}_presel_pb")
    if read_wram_u16(env, e11_y_addr) < 372:
        print(f"[{label}] waiting on r25 ledge for upper shaft plug (0xDFFF) to drop", flush=True)
        for _ in range(150):
            st = check_alive_and_room(session, (rr.ROOM_WASTELAND,), label=label)
            y11 = read_wram_u16(env, e11_y_addr)
            if y11 >= 372:
                break
            if y11 >= 356 and st.samus_x < 358:
                hold(session, 1, "RIGHT", "B", reason=f"{label}_prep_e11")
            elif st.samus_x > 348 and y11 < 356:
                hold(session, 1, "LEFT", reason=f"{label}_safe_e11")
            elif st.samus_x < 342:
                hold(session, 1, "RIGHT", reason=f"{label}_safe_e11")
            else:
                hold(session, 1, reason=f"{label}_wait_e11")

    # 2. Land grounded on r20 (x=402..424) and drop 1 PB RIGHT ON r20: breaks BOTH r17 c25 (+92f)
    # and all of r09..11 c22..25 (+125f), skipping _shoot_up_until_clear and overlapping r16 with the fuse!
    st = session.state
    _play_clean_first(
        session,
        BeamSpec(
            room=rr.ROOM_WASTELAND,
            guide=((st.samus_x, st.samus_y), (384, 340), (408, 315)),
            chords=_BASE_MOTION + ("D", "R+D"),
            goal_x=(402, 424),
            goal_y=(300, 326),
            goal_grounded=True,
            chunk=3,
            width=160,
            jobs=24,
            tube=95,
            watch=_WATCH_IFRAMES + ((e11_y_addr, 8),),
            energy_weight=8.0,
            max_damage=20,
            max_frames=80,
            max_drop=90,
            miss_cost=16,
            footing_quota=0.25,
        ),
        label=f"{label}_to_r20",
    )

    if read_room_tile_type(env, 9, 23) != 0:
        _fast_morph(session, label=f"{label}_r20_morph")
        if session.state.selected_item != 3:
            fast_select_weapon(session, 3, label=f"{label}_r20_pb_sel")
        pb_before = session.state.power_bombs
        for _ in range(12):
            hold(session, 1, "X", reason=f"{label}_r20_pb")
            if session.state.power_bombs < pb_before:
                break
        if session.state.power_bombs >= pb_before:
            place_power_bomb(session, label=f"{label}_r20_pb_fb")
        # Overlap Y-cancel, unmorph, and centering under r17 c25 (x=408) with the first ~90f of PB fuse.
        hold(session, 1, "Y", reason=f"{label}_r20_cancel")
        stand_fully(session, label=f"{label}_r20_stand")
        ensure_beam_ready(session, label=label)
        for _ in range(120):
            if read_room_tile_type(env, 17, 25) == 0:
                break
            st = session.state
            if st.samus_x < 406:
                hold(session, 1, "RIGHT", reason=f"{label}_r20_align")
            elif st.samus_x > 414:
                hold(session, 1, "LEFT", reason=f"{label}_r20_align")
            else:
                hold(session, 1, reason=f"{label}_r20_wait_r17")
    if read_room_tile_type(env, 17, 25) != 0:
        rr._shoot_up_until_clear(session, 17, 25, target_x=408, label=f"{label}_r17_fb", hop=True)

    # Hop up through r17 into r16 (~22f) while r11..r09 finish breaking (~18f left on fuse).
    st = session.state
    _play_clean_first(
        session,
        BeamSpec(
            room=rr.ROOM_WASTELAND,
            guide=((st.samus_x, st.samus_y), (408, 252), (384, 251)),
            chords=_DASH_CLIMB_10,
            goal_x=(370, 404),
            goal_y=(236, 260),
            chunk=3,
            width=120,
            jobs=24,
            tube=80,
            speed_weight=14.0,
            watch=_WATCH_IFRAMES,
            energy_weight=8.0,
            max_damage=20,
            max_frames=65,
            max_drop=80,
            miss_cost=16,
            footing_quota=0.25,
        ),
        label=f"{label}_r16",
    )
    if read_room_tile_type(env, 9, 23) != 0:
        for _ in range(60):
            if read_room_tile_type(env, 9, 23) == 0:
                break
            st = session.state
            if st.samus_x < 378:
                hold(session, 1, "RIGHT", reason=f"{label}_r16_center")
            elif st.samus_x > 390:
                hold(session, 1, "LEFT", reason=f"{label}_r16_center")
            else:
                hold(session, 1, reason=f"{label}_r16_wait_r09")
        else:
            raise TimeoutError(f"{label}: r09 c23 PB ceiling did not break")

    # 3a. Climb cleanly out of the bombed sand shaft onto the r08 shaft edge (x=376..424).
    from super_metroid.ram import ADDR_SPEED_COUNTER

    ram = env.get_ram()
    hunters = tuple(
        (0x0F78 + i * 0x40 + off, 16)
        for i in range(16)
        if (int(ram[0x0F78 + i * 0x40]) | int(ram[0x0F79 + i * 0x40]) << 8) == 0xDA3F
        for off in (2, 6)
    )
    st = session.state
    _play_clean_first(
        session,
        BeamSpec(
            room=rr.ROOM_WASTELAND,
            guide=((st.samus_x, st.samus_y), (384, 180), (392, 108)),
            chords=_DASH_CLIMB_10,
            goal_x=(376, 424),
            goal_y=(74, 118),
            chunk=3,
            width=200,
            jobs=24,
            tube=100,
            speed_weight=14.0,
            watch=_WATCH_IFRAMES + hunters,
            energy_weight=8.0,
            max_damage=45,
            max_frames=120,
        ),
        label=f"{label}_climb_out",
    )

    # 3b. Sprint east along the r11 floor with Speed-Booster watch into the r09 morph tunnel entrance.
    st = session.state
    sprint_spec = BeamSpec(
        room=rr.ROOM_WASTELAND,
        guide=((st.samus_x, st.samus_y), (456, 105), (540, 165), (660, 171), (820, 171), (952, 150)),
        chords=_EAST_PUMP_CHORDS + ("L", "L+A", "L+B+A", "L+B", "L+X"),
        goal_x=(936, 968),
        goal_y=(125, 168),
        chunk=3,
        width=260,
        jobs=24,
        tube=160,
        speed_weight=12.0,
        watch=_WATCH_IFRAMES + ((ADDR_SPEED_COUNTER, 256),) + hunters,
        energy_weight=0.5,
        max_damage=65,
        max_frames=165,
    )
    try:
        play_beam(session, sprint_spec, label=f"{label}_sprint_east")
    except TimeoutError:
        play_beam(
            session,
            replace(sprint_spec, max_damage=95, energy_weight=3.0, width=280, max_frames=300),
            label=f"{label}_sprint_east_wide",
        )

    # 4. Fast 12f morph + roll east through r09 tunnel bombing c61 and c80 early.
    _fast_morph(session, move="RIGHT", label=f"{label}_tunnel_morph")
    if session.state.selected_item != 0:
        fast_select_weapon(session, 0, label=f"{label}_tunnel_beam")
    for tile_col, drop_x, lim in ((61, 962, 160), (80, 1266, 220)):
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

    # Roll cleanly past c81 exit (x>=1314) and tap UP to crouch-unmorph before direct_door climb.
    for _ in range(24):
        if session.state.samus_x >= 1314:
            break
        hold(session, 1, "RIGHT", reason=f"{label}_exit_r80")
    hold(session, 2, "UP", reason=f"{label}_exit_crouch")
    cap_addr = 0x10002 + 2 * (2 * 96 + 86)
    st = session.state
    direct_door = BeamSpec(
        room=rr.ROOM_WASTELAND,
        guide=((st.samus_x, st.samus_y), (1348, 148), (1380, 112), (1404, 60), (1404, 24)),
        chords=_DASH_CLIMB + ("U+B+X", "U+B+A+X", "R+B+A+X", "U+A+X", "U+X", "U"),
        goal="door",
        goal_x=(1376, 1440),
        goal_y=(0, 48),
        chunk=3,
        width=240,
        jobs=24,
        tube=115,
        speed_weight=12.0,
        extra_frames=12,
        watch=_WATCH_IFRAMES + ((cap_addr, 1), (0x0915, 4)),
        reward=((cap_addr, 1, 0, 140.0),),
        energy_weight=6.0,
        max_damage=12,
        max_frames=140,
        max_drop=90,
        miss_cost=14,
        footing_quota=0.25,
    )
    try:
        return play_door_leg(session, (direct_door,), rr.ROOM_RED_KIHUNTER, label=f"{label}_door", keep=10)
    except TimeoutError:
        for _ in range(55):
            if session.state.samus_x >= 1338:
                break
            hold(session, 1, "RIGHT", reason=f"{label}_tunnel_out_fb")
        stand_fully(session, label=f"{label}_tunnel_stand_fb")
        ensure_beam_ready(session, label=label)
        if read_room_tile_type(env, 2, 86) != 0:
            rr._shoot_up_until_clear(session, 2, 86, target_x=1408, label=f"{label}_cap_fb", hop=True)
        st = session.state
        fb_door = BeamSpec(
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
        return play_door_leg(session, (fb_door,), rr.ROOM_RED_KIHUNTER, label=f"{label}_door_fb", keep=3)


def play_prkd_red_kihunter_return(session: ControllerSession) -> SuperMetroidState:
    """Row 127 (0xB585 -> 0xB6EE): Red Kihunter Shaft return without Space Jump/Screw Attack."""
    label = "prkd_red_kihunter_return"
    require_room(session, rr.ROOM_RED_KIHUNTER, label)
    env = session.env
    ensure_beam_ready(session, label=label)

    # 1. Fast hop onto r72 ledge (568..588), 0-PB regular bombs through c35/c12/c10, then
    # 14f-gap double-bomb at c9 (faster than PB lockout AND preserves +1 Power Bomb!).
    if session.state.samus_x > 220 and session.state.samus_y > 1130:
        st = session.state
        play_beam(
            session,
            BeamSpec(
                room=rr.ROOM_RED_KIHUNTER,
                guide=((st.samus_x, st.samus_y), (610, 1152), (576, 1156)),
                chords=("-", "L", "L+A", "L+B", "L+B+A", "D", "D+L", "D+A", "L+D+A"),
                goal_x=(568, 582),
                goal_y=(1132, 1166),
                chunk=2,
                width=120,
                jobs=24,
                tube=80,
                no_damage=True,
                max_frames=85,
            ),
            label=f"{label}_r72_hop",
        )
        _fast_morph(session, label=f"{label}_morph_r72")
        if session.state.selected_item != 0:
            fast_select_weapon(session, 0, label=f"{label}_beam_r72")
        if read_room_tile_type(env, 71, 35) != 0:
            for _ in range(35):
                if session.state.samus_x <= 582:
                    break
                hold(session, 1, "LEFT", reason=f"{label}_to35")
            hold(session, 2, "X", reason=f"{label}_b35")
            for _ in range(110):
                check_alive_and_room(session, (rr.ROOM_RED_KIHUNTER,), label=label)
                if read_room_tile_type(env, 71, 35) == 0:
                    break
                if session.state.samus_x < 586:
                    hold(session, 1, "RIGHT", reason=f"{label}_dodge35")
                else:
                    hold(session, 1, reason=f"{label}_wait35")
        if read_room_tile_type(env, 71, 35) != 0:
            rr._morph_bomb_through(
                session, tile_row=71, tile_col=35, approach_x=580, direction="LEFT",
                pass_x=540, label=f"{label}_b35_fb",
            )

        for tile_col, drop_x, lim in ((12, 229, 250), (10, 197, 180)):
            bomb_cd = 0
            for _ in range(lim):
                st = check_alive_and_room(session, (rr.ROOM_RED_KIHUNTER,), label=label)
                if read_room_tile_type(env, 72, tile_col) == 0:
                    break
                if st.samus_x <= drop_x and bomb_cd <= 0:
                    hold(session, 2, "LEFT", "X", reason=f"{label}_b{tile_col}")
                    bomb_cd = 52
                else:
                    hold(session, 1, "LEFT", reason=f"{label}_r{tile_col}")
                    bomb_cd = max(0, bomb_cd - 1)
        if read_room_tile_type(env, 72, 12) != 0:
            rr._morph_bomb_through(
                session, tile_row=72, tile_col=12, approach_x=228, direction="LEFT",
                pass_x=200, label=f"{label}_b12_fb",
            )
        if read_room_tile_type(env, 72, 10) != 0:
            rr._morph_bomb_through(
                session, tile_row=72, tile_col=10, approach_x=196, direction="LEFT",
                pass_x=166, label=f"{label}_b10_fb",
            )

        for _ in range(45):
            if session.state.samus_x <= 167:
                break
            hold(session, 1, "LEFT", reason=f"{label}_to_c9")
        if read_room_tile_type(env, 71, 9) != 0:
            hold(session, 2, "LEFT", "X", reason=f"{label}_c9_b1")
            hold(session, 14, "LEFT", reason=f"{label}_c9_gap")
            hold(session, 2, "LEFT", "X", reason=f"{label}_c9_b2")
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
        hold(session, 2, "UP", "LEFT", reason=f"{label}_unm_crouch")
        for _ in range(12):
            if session.state.pose not in _MORPH_POSES:
                break
            hold(session, 1, "LEFT", reason=f"{label}_unm_w")
        ensure_beam_ready(session, label=label)

    # 2a. Climb bottom shaft over the c6 spire directly into the r58 c1..3 opening (x=16..56, y<=945)!
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=rr.ROOM_RED_KIHUNTER,
            guide=((st.samus_x, st.samus_y), (144, 1055), (140, 968), (44, 960), (38, 918)),
            chords=_DASH_CLIMB_10, goal_x=(20, 56), goal_y=(880, 945),
            chunk=3, width=220, jobs=24, tube=100, speed_weight=14.0, no_damage=True,
            max_frames=180, max_drop=110, miss_cost=14, footing_quota=0.28,
        ),
        label=f"{label}_leg1a",
    )

    # 2b+2c. Wall-kick up c1..3 past r58, cross r57 east and climb the r49 east gap (c10..14).
    st = session.state
    leg1b2a_spec = BeamSpec(
        room=rr.ROOM_RED_KIHUNTER,
        guide=((st.samus_x, st.samus_y), (40, 888), (145, 891), (204, 830), (200, 755)),
        chords=_DASH_CLIMB_10_PUMP, goal_x=(164, 232), goal_y=(720, 772),
        chunk=3, width=260, jobs=24, tube=105, speed_weight=14.0, no_damage=True, watch=_WATCH_IFRAMES,
        max_frames=240, max_drop=120, miss_cost=16, footing_quota=0.28,
    )
    try:
        play_beam(session, leg1b2a_spec, label=f"{label}_leg1b2a")
    except TimeoutError:
        play_beam(
            session,
            replace(
                leg1b2a_spec,
                chords=_DASH_CLIMB_PUMP,
                width=320,
                tube=125,
                no_damage=False,
                max_damage=40,
                energy_weight=6.0,
                max_frames=320,
            ),
            label=f"{label}_leg1b2a_fb",
        )

    # 2d. Cross r48 west past lower Red Kihunter and climb up r44 west gap (c1..3).
    st = session.state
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
            chords=_DASH_CLIMB,
            goal_x=(20, 76), goal_y=(635, 694),
            chunk=3, width=260, jobs=24, tube=120, speed_weight=12.0, no_damage=True,
            watch=_WATCH_IFRAMES + hunter_watch,
            max_frames=300, max_drop=130, miss_cost=18, footing_quota=0.28,
        ),
        label=f"{label}_leg2b",
    )

    # 2e. Climb past middle Red Kihunter (r44 -> r39 east -> r35 east ledge, airborne OK for continuous WJ).
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=rr.ROOM_RED_KIHUNTER,
            guide=((st.samus_x, st.samus_y), (145, 645), (195, 595), (145, 558), (186, 539)),
            chords=_DASH_CLIMB_10_PUMP, goal_x=(164, 232), goal_y=(505, 554), goal_grounded=False,
            chunk=3, width=220, jobs=24, tube=110, speed_weight=14.0, no_damage=True,
            max_frames=200, max_drop=120, miss_cost=16, footing_quota=0.28,
        ),
        label=f"{label}_leg2c",
    )

    # 2f. Climb past upper Red Kihunter through r31 east (c11..14) to r26 west (c2..5).
    st = session.state
    upper_kihunters = [
        base for base in range(0x0F78, 0x0F78 + 64 * st.num_enemies, 64)
        if read_wram_u16(env, base) == 0xEBBF and read_wram_u16(env, base + 6) < 540
    ]
    upper_watch = tuple(
        (base + offset, bucket)
        for base in upper_kihunters
        for offset, bucket in ((2, 8), (6, 8), (0x14, 100), (0x30, 1))
    )
    leg3a_base = BeamSpec(
        room=rr.ROOM_RED_KIHUNTER,
        guide=((st.samus_x, st.samus_y), (204, 496), (200, 460), (140, 432), (58, 430), (58, 395)),
        chords=_DASH_CLIMB_10_PUMP,
        goal_x=(24, 96), goal_y=(360, 412),
        chunk=3, width=240, jobs=24, tube=115, speed_weight=14.0, lookahead_segs=2,
        watch=_WATCH_IFRAMES + upper_watch, no_damage=True,
        max_frames=240, max_drop=120, miss_cost=18, footing_quota=0.28,
    )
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

    # 2g. Climb r26 west -> east into c10..14 chimney -> r21 centered under r16 c7..8 / r10 c9.
    b16 = 0x10002 + 2 * (16 * 48 + 7)
    b10 = 0x10002 + 2 * (10 * 48 + 9)
    b09 = 0x10002 + 2 * (9 * 48 + 9)
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=rr.ROOM_RED_KIHUNTER,
            guide=((st.samus_x, st.samus_y), (168, 368), (180, 330), (146, 315)),
            chords=_DASH_CLIMB, goal_x=(130, 166), goal_y=(295, 345), goal_grounded=False,
            chunk=3, width=200, jobs=24, tube=105, speed_weight=12.0, no_damage=True,
            max_frames=160, max_drop=120, miss_cost=16, footing_quota=0.28,
        ),
        label=f"{label}_leg3b",
    )

    st = session.state
    direct_door = BeamSpec(
        room=rr.ROOM_RED_KIHUNTER,
        guide=((st.samus_x, st.samus_y), (126, 250), (148, 195), (148, 130), (200, 128), (235, 132)),
        chords=_DASH_CLIMB + ("R+B/R+B+l", "U+B+X", "U+B+A+X", "R+B+X", "R+B+A+X", "U+X", "U+A"),
        goal="door", goal_x=(215, 255), goal_y=(90, 160),
        chunk=3, width=240, jobs=24, tube=105, speed_weight=12.0, extra_frames=14,
        watch=_WATCH_IFRAMES + ((b16, 1), (b10, 1), (b09, 1), (0x0915, 4)),
        reward=((b16, 1, 0, 50.0), (b10, 1, 0, 70.0), (b09, 1, 0, 90.0)),
        no_damage=True, max_frames=200, max_drop=110, miss_cost=16, footing_quota=0.25,
    )
    try:
        return play_door_leg(session, (direct_door,), rr.ROOM_FIREFLEA, label=f"{label}_door", keep=14)
    except TimeoutError:
        if read_room_tile_type(env, 10, 9) != 0:
            rr._shoot_up_until_clear(session, 10, 9, target_x=148, label=f"{label}_r10", hop=True)
        if read_room_tile_type(env, 9, 9) != 0:
            rr._shoot_up_until_clear(session, 9, 9, target_x=148, label=f"{label}_r09", hop=True)
        if read_room_tile_type(env, 16, 7) != 0:
            rr._shoot_up_until_clear(session, 16, 7, target_x=122, label=f"{label}_r16", hop=True)
        st = session.state
        fb_door = BeamSpec(
            room=rr.ROOM_RED_KIHUNTER,
            guide=((st.samus_x, st.samus_y), (132, 240), (148, 195), (152, 130), (200, 128), (235, 132)),
            chords=_EAST_PUMP_CHORDS + ("U+X", "L+A", "L+B+A"),
            goal="door", goal_x=(215, 255), goal_y=(90, 160),
            chunk=3, width=180, jobs=24, tube=95, no_damage=True,
            max_frames=200, max_drop=110, miss_cost=16, footing_quota=0.25,
        )
        return play_door_leg(session, (fb_door,), rr.ROOM_FIREFLEA, label=f"{label}_door_fb", keep=3)


def play_prkd_fireflea_return(session: ControllerSession) -> SuperMetroidState:
    """Row 128 (0xB6EE -> 0xB510): Lower Norfair Fireflea Room climb without Space Jump."""
    label = "prkd_fireflea_return"
    require_room(session, rr.ROOM_FIREFLEA, label)
    ensure_beam_ready(session, label=label)

    # 1. Climb r51 west -> r42 east gap (Dash-first continuous walljumps).
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=rr.ROOM_FIREFLEA,
            guide=((st.samus_x, st.samus_y), (304, 815), (340, 745), (464, 672), (464, 635)),
            chords=_DASH_CLIMB_10_PUMP, goal_x=(420, 496), goal_y=(600, 672),
            chunk=3, width=200, jobs=24, tube=105, speed_weight=14.0, no_damage=True,
            max_frames=180, max_drop=120, miss_cost=14, footing_quota=0.28,
        ),
        label=f"{label}_leg1",
    )

    # 2. Climb r42 east -> r32 west gap (end above r32 lip so leg3 never falls back to y=491).
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=rr.ROOM_FIREFLEA,
            guide=((st.samus_x, st.samus_y), (380, 580), (296, 512), (296, 468)),
            chords=_DASH_CLIMB, goal_x=(270, 340), goal_y=(436, 492),
            chunk=3, width=200, jobs=24, tube=105, speed_weight=12.0, no_damage=True,
            max_frames=180, max_drop=120, miss_cost=14, footing_quota=0.28,
        ),
        label=f"{label}_leg2",
    )

    # 3a. Climb r32 west -> r22 east gap (one clean zigzag per leg avoids ceiling projection stalls).
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=rr.ROOM_FIREFLEA,
            guide=((st.samus_x, st.samus_y), (385, 420), (464, 348), (464, 315)),
            chords=_DASH_CLIMB_10_PUMP,
            goal_x=(420, 496), goal_y=(290, 355),
            chunk=3, width=200, jobs=24, tube=105,
            speed_weight=14.0, no_damage=True,
            max_frames=160, max_drop=120, miss_cost=14, footing_quota=0.28,
        ),
        label=f"{label}_leg3a",
    )

    # 3b. Climb r22 east -> above r15 west gap (c19..21, x=304..352) so top_door climbs straight through r10.
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=rr.ROOM_FIREFLEA,
            guide=((st.samus_x, st.samus_y), (390, 290), (324, 240), (336, 196)),
            chords=_LEAN_CLIMB,
            goal_x=(304, 380), goal_y=(170, 212),
            chunk=3, width=180, jobs=24, tube=100,
            speed_weight=10.0, no_damage=True,
            max_frames=180, max_drop=120, miss_cost=14, footing_quota=0.28,
        ),
        label=f"{label}_leg3b",
    )

    # 4. Climb through the r10 c23..24 gap (x=384) onto the r09 upper corridor.
    st = session.state
    r10 = BeamSpec(
        room=rr.ROOM_FIREFLEA,
        guide=((st.samus_x, st.samus_y), (384, 185), (384, 135)),
        chords=_DASH_CLIMB, goal_x=(344, 424), goal_y=(95, 148),
        chunk=3, width=180, jobs=24, tube=90, speed_weight=12.0, no_damage=True,
        max_frames=160, max_drop=110, miss_cost=14, footing_quota=0.25,
    )
    try:
        play_beam(session, r10, label=f"{label}_r10")
    except TimeoutError:
        play_beam(
            session,
            replace(r10, chords=_BASE_MOTION, width=200, max_frames=260, no_damage=False, max_damage=20, energy_weight=4.0),
            label=f"{label}_r10_wide",
        )

    # 5. Sprint west along the top corridor to the west door (0xB510) with Dash-first arm pumps.
    st = session.state
    door_spec = BeamSpec(
        room=rr.ROOM_FIREFLEA,
        guide=((st.samus_x, st.samus_y), (260, 132), (120, 132), (24, 132)),
        chords=_WEST_PUMP_CHORDS,
        goal="door", goal_x=(12, 48), goal_y=(90, 160),
        chunk=3, width=180, jobs=24, tube=95, speed_weight=12.0, no_damage=True, max_frames=160,
        extra_frames=10, watch=((0x0915, 4),),
    )
    return play_door_leg(session, (door_spec,), rr.ROOM_SPRING_BALL_MAZE, label=f"{label}_door", keep=8)


def play_prkd_spring_ball_maze_return(session: ControllerSession) -> SuperMetroidState:
    """Row 129 (0xB510 -> 0xB656): Spring Ball Maze west shaft climb without Space Jump."""
    label = "prkd_spring_ball_maze_return"
    require_room(session, rr.ROOM_SPRING_BALL_MAZE, label)
    ensure_beam_ready(session, label=label)

    # 1. Cross west over spikes with arm pumps to the west shaft base (c7..11, y~380..440).
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=rr.ROOM_SPRING_BALL_MAZE,
            guide=((st.samus_x, st.samus_y), (350, 415), (240, 420), (144, 410)),
            chords=_WEST_PUMP_CHORDS, goal_x=(105, 185), goal_y=(340, 445),
            chunk=3, width=160, jobs=24, tube=110, no_damage=True, max_frames=160,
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
            max_frames=240, max_drop=120, miss_cost=16, footing_quota=0.28,
        ),
        label=f"{label}_climb",
    )

    # 3. Exit west blue door to Three Musketeers' Room (0xB656).
    st = session.state
    door_spec = BeamSpec(
        room=rr.ROOM_SPRING_BALL_MAZE,
        guide=((st.samus_x, st.samus_y), (80, 132), (24, 132)),
        chords=_WEST_PUMP_CHORDS,
        goal="door", goal_x=(12, 48), goal_y=(90, 160),
        chunk=3, width=100, jobs=24, tube=85, no_damage=True, max_frames=120,
    )
    return play_door_leg(session, (door_spec,), rr.ROOM_THREE_MUSKETEERS, label=f"{label}_door", keep=3)


def play_prkd_three_musketeers_return(session: ControllerSession) -> SuperMetroidState:
    """Row 130 (0xB656 -> 0xAD5E): Three Musketeers' Room without Space Jump/Screw Attack."""
    label = "prkd_three_musketeers_return"
    require_room(session, rr.ROOM_THREE_MUSKETEERS, label)
    env = session.env
    ensure_beam_ready(session, label=label)

    # 1. Cross under c56, over c51, under c46, then combine over-c41 + mid-air morph drop straight
    # into the r44 acid tunnel (Dash-first chords preserve ground-to-air momentum).
    east_chords = with_pumps(("B", "L+B", "R+B", "B+A", "L+B+A", "R+B+A", "L+B+X", "L+B+A+X", "-", "L", "R", "A"))
    hops = (
        ("u56", ((945, 655), (896, 668), (856, 668)), (836, 886), (635, 708), 100),
        ("o51", ((848, 592), (792, 592)), (756, 802), (555, 628), 120),
        ("u46", ((784, 668), (744, 672), (696, 672)), (680, 728), (645, 708), 120),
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
            width=160,
            jobs=24,
            tube=115,
            speed_weight=12.0,
            no_damage=False,
            max_damage=8,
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

    # 2. Over c41 + mid-air morph drop directly into r44 acid tunnel (~77-98f + ~49f roll).
    st = session.state
    o41_morph = BeamSpec(
        room=rr.ROOM_THREE_MUSKETEERS,
        guide=((st.samus_x, st.samus_y), (684, 592), (618, 592), (586, 680), (540, 713)),
        chords=east_chords + ("D", "L+D", "L+D+A", "L+B+D"),
        goal_x=(510, 578),
        goal_y=(700, 720),
        chunk=3,
        width=200,
        jobs=24,
        tube=125,
        speed_weight=12.0,
        no_damage=False,
        max_damage=28,
        energy_weight=2.0,
        max_frames=165,
    )
    try:
        play_beam(session, o41_morph, label=f"{label}_o41_morph")
    except TimeoutError:
        st = session.state
        play_beam(
            session,
            BeamSpec(
                room=rr.ROOM_THREE_MUSKETEERS,
                guide=((st.samus_x, st.samus_y), (684, 592), (624, 592)),
                chords=east_chords,
                goal_x=(596, 646),
                goal_y=(555, 635),
                chunk=3,
                width=180,
                jobs=24,
                tube=125,
                no_damage=False,
                max_damage=35,
                energy_weight=3.0,
                max_frames=160,
            ),
            label=f"{label}_o41_fb",
        )
        for _ in range(90):
            st = check_alive_and_room(session, (rr.ROOM_THREE_MUSKETEERS,), label=label)
            if st.samus_y >= 695 and st.vertical_direction == 0:
                break
            hold(session, 1, *moonwalk_steer(st, 584, tol=8, dash=False), reason=f"{label}_drop_r44")
    if session.state.pose not in _MORPH_POSES:
        morph_pose_confirmed(session, label=f"{label}_morph")
    for _ in range(180):
        st = check_alive_and_room(session, (rr.ROOM_THREE_MUSKETEERS,), label=label)
        if st.samus_x <= 388:
            break
        hold(session, 1, "LEFT", "B", reason=f"{label}_roll_r44")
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
        hold(session, 1, *steer, "B", "A", reason=f"{label}_acid_exit")
    ensure_beam_ready(session, label=label)

    r10_chords = _DASH_CLIMB_10 + ("U+B+X", "U+B+A+X", "U+X", "U+A+X")

    # 3a. Wall-kick up Chimney 1 (r34..36 c18) to r33.
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=rr.ROOM_THREE_MUSKETEERS,
            guide=((st.samus_x, st.samus_y), (350, 625), (296, 610), (296, 540), (316, 520)),
            chords=_DASH_CLIMB_10, goal_x=(284, 340), goal_y=(495, 530),
            chunk=3, width=180, jobs=24, tube=95, speed_weight=12.0, energy_weight=10.0, max_damage=12,
            max_frames=180, max_drop=120, miss_cost=16, footing_quota=0.28,
        ),
        label=f"{label}_chimney1",
    )

    # 3b-d. Climb Chimney 2 -> Chimney 3 -> r10..12 shot blocks -> r09 top corridor.
    # Use _LEAN_CLIMB (10 chords, zero useless shooting chords vs 1800-HP Kihunters) + chunk=2
    # so the beam aligns cleanly with the 1-tile-wide chimneys instead of bouncing on the floors.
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
            guide=((st.samus_x, st.samus_y), (360, 255), (384, 232), (384, 175), (352, 136)),
            chords=r10_chords, goal_x=(315, 362), goal_y=(95, 142),
            chunk=3, width=260, jobs=24, tube=105, speed_weight=12.0,
            watch=r10_watch + _WATCH_IFRAMES,
            reward=r10_reward,
            no_damage=True, max_frames=200, max_drop=120, miss_cost=14, footing_quota=0.28,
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
                    max_frames=260,
                ),
                label=f"{label}_r10_wide",
            )

    def _play_c3_and_r10(ps: RolloutSession, *, allow_damage: bool) -> None:
        snap_c3 = session.env.em.get_state()
        idx_c3 = len(planned)
        st_c3 = ps.state
        # When funded (E>=88), take 1 intentional Kihunter d-boost in Chimney 3 (~82f vs 154f stall!)
        # and ride the i-frames cleanly through r10 with zero second hit (exiting E>=38, matching WR E=44).
        c3_modes: list[tuple[str, tuple[int, int], bool, int, int]] = []
        if st_c3.health >= 88:
            c3_modes.append(("chimney3_fast", (235, 266), False, 60, 120))
        c3_modes.extend((
            ("chimney3", (235, 266), True, 0, 185),
            ("chimney3_hi", (235, 254), True, 0, 185),
        ))
        for c3_tag, c3_gy, c3_nodmg, c3_md, c3_mf in c3_modes:
            del planned[idx_c3:]
            session.env.em.set_state(snap_c3)
            session.env.data.update_ram()
            try:
                play_beam(
                    ps,
                    BeamSpec(
                        room=rr.ROOM_THREE_MUSKETEERS,
                        guide=((st_c3.samus_x, st_c3.samus_y), (336, 385), (296, 368), (296, 284), (324, 256)),
                        chords=_DASH_CLIMB_10, goal_x=(310, 356), goal_y=c3_gy,
                        chunk=2, width=220, jobs=24, tube=110, speed_weight=12.0,
                        watch=_WATCH_IFRAMES, no_damage=c3_nodmg, max_damage=c3_md, energy_weight=1.0,
                        max_frames=c3_mf, max_drop=120, miss_cost=14, footing_quota=0.28,
                    ),
                    label=f"{label}_{c3_tag}",
                )
            except TimeoutError:
                continue
            try:
                _play_r10(ps, allow_damage=allow_damage or ps.state.health >= 95)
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
            chords=r10_chords, goal_x=(320, 384), goal_y=(95, 134),
            chunk=3, width=280, jobs=24, tube=115,
            watch=r10_watch + _WATCH_IFRAMES,
            reward=r10_reward,
            no_damage=True, max_frames=360, max_drop=130, miss_cost=16, footing_quota=0.28,
        )
        if st_c3.health >= 108:
            try:
                play_beam(
                    ps,
                    replace(
                        c3_r10_spec, no_damage=False, max_damage=60, energy_weight=1.0,
                        max_frames=280, tube=125,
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
                    max_frames=420,
                    tube=130,
                ),
                label=f"{label}_c3_r10_wide",
            )

    # Exhaust damage-free chimney2 exit shapes/phases BEFORE ever allowing a 50-HP Kihunter hit
    # when E<108, preserving E>=54 entering Single Chamber (R131). End clearly left of the c24
    # hole (x<=380) so chimney3 never falls back down into chimney 2.
    c2_attempts = (
        ("chimney2_hi", 0, (346, 380), (356, 384), _WATCH_IFRAMES, True, 0, 220, False),
        ("chimney2", 0, (346, 380), (365, 396), _WATCH_IFRAMES, True, 0, 220, False),
        ("chimney2_p8", 8, (346, 380), (365, 396), _WATCH_IFRAMES, True, 0, 220, False),
        ("chimney2_p16", 16, (346, 380), (365, 396), _WATCH_IFRAMES, True, 0, 220, False),
        ("chimney2_p24", 24, (346, 380), (365, 396), _WATCH_IFRAMES, True, 0, 220, False),
        ("chimney2_p32", 32, (346, 380), (365, 396), _WATCH_IFRAMES, True, 0, 220, False),
        ("chimney2_wide", 0, (346, 380), (365, 396), _WATCH_IFRAMES, False, min(60, max(0, st_c2.health - 15)), 260, True),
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
                for _ in range(delay_f):
                    st_w = ps.state
                    if nodmg_c2 and st_w.health < st_c2.health:
                        raise TimeoutError(f"{label}_{c2_tag}: took damage during phase shift")
                    btns = ("LEFT",) if st_w.samus_x > 304 else ()
                    hold(ps, 1, *btns, reason=f"{label}_{c2_tag}_shift")
                if nodmg_c2 and ps.state.health < st_c2.health:
                    raise TimeoutError(f"{label}_{c2_tag}: took damage during phase shift")
            st_cur = ps.state
            play_beam(
                ps,
                BeamSpec(
                    room=rr.ROOM_THREE_MUSKETEERS,
                    guide=((st_cur.samus_x, st_cur.samus_y), (345, 515), (392, 492), (392, 412), (374, 392)),
                    chords=_DASH_CLIMB_10, goal_x=gx, goal_y=gy,
                    chunk=2, width=w_c2, jobs=24, tube=110, speed_weight=12.0, watch=watch_c2,
                    no_damage=nodmg_c2, max_damage=md_c2, energy_weight=6.0,
                    max_frames=185 if nodmg_c2 else 240, max_drop=120, miss_cost=14, footing_quota=0.28,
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

    # 4. Exit top-west blue door into Single Chamber (0xAD5E) with Dash-first chords + cap/camera watch.
    cap_r130 = 0x10002 + 2 * (6 * 64 + 17)
    st = session.state
    door_spec = BeamSpec(
        room=rr.ROOM_THREE_MUSKETEERS,
        guide=((st.samus_x, st.samus_y), (312, 139), (272, 139)),
        chords=with_pumps(("B", "L+B", "L+B+A", "L+B+X", "L+B+A+X", "L+A+X", "R+B", "L", "A")),
        goal="door", goal_x=(260, 295), goal_y=(90, 160),
        chunk=2, width=150, jobs=24, tube=85, speed_weight=14.0, no_damage=True, max_frames=120,
        extra_frames=14,
        watch=((cap_r130, 0x1000), (0x0CCE, 1), (0x0915, 4)),
        reward=((cap_r130, 0x1000, 0, 260.0),),
    )
    return play_door_leg(session, (door_spec,), rr.ROOM_SINGLE_CHAMBER, label=f"{label}_door", keep=12)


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
