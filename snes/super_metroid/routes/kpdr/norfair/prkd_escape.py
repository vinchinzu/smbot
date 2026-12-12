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
from super_metroid.routes.skills.beam import BeamSpec, play_beam, play_door_leg
from super_metroid.routes.skills.race import RolloutSession

_WATCH_IFRAMES = ((0x18A8, 4), (0x18AA, 3))
_EAST_CHORDS = ("-", "L", "R", "A", "X", "R+B", "R+A", "R+B+A", "R+X", "R+B+X", "R+A+X", "R+B+A+X")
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

    # 1. Climb the staggered spike shaft (r41 -> r21) to the ledge below r17 c25 shot block.
    st = session.state
    _play_clean_first(
        session,
        BeamSpec(
            room=rr.ROOM_WASTELAND,
            guide=(
                (st.samus_x, st.samus_y),
                (384, 625), (410, 568), (384, 520), (350, 504),
                (384, 460), (410, 440), (384, 395), (350, 376),
                (384, 330), (412, 312),
            ),
            chords=_BASE_MOTION + ("R+A+X", "L+A+X"),
            goal_x=(396, 428),
            goal_y=(296, 326),
            goal_grounded=True,
            chunk=3,
            width=180,
            jobs=24,
            tube=85,
            watch=_WATCH_IFRAMES,
            energy_weight=8.0,
            max_damage=35,
            max_frames=380,
            max_drop=90,
            miss_cost=18,
            footing_quota=0.28,
        ),
        label=f"{label}_shaft",
    )

    # 2. Break r17 c25 shot block, hop into r14..16 chamber, and lay 1 PB for r9..11 ceiling.
    if read_room_tile_type(env, 17, 25) != 0:
        rr._shoot_up_until_clear(session, 17, 25, target_x=408, label=f"{label}_r17", hop=True)

    st = session.state
    _play_clean_first(
        session,
        BeamSpec(
            room=rr.ROOM_WASTELAND,
            guide=((st.samus_x, st.samus_y), (408, 250), (384, 235)),
            chords=_BASE_MOTION,
            goal_x=(368, 408),
            goal_y=(240, 260),
            goal_grounded=True,
            chunk=3,
            width=120,
            jobs=24,
            tube=80,
            watch=_WATCH_IFRAMES,
            energy_weight=8.0,
            max_damage=20,
            max_frames=160,
            max_drop=80,
            miss_cost=16,
            footing_quota=0.25,
        ),
        label=f"{label}_r16",
    )

    if read_room_tile_type(env, 11, 23) != 0:
        for _ in range(40):
            if 372 <= session.state.samus_x <= 398 and session.state.vertical_direction == 0:
                break
            hold(session, 1, *moonwalk_steer(session.state, 384, tol=6, dash=False), reason=f"{label}_pb_pos")
        place_power_bomb(session, label=f"{label}_pb")
        for _ in range(180):
            if read_room_tile_type(env, 11, 23) == 0:
                break
            hold(session, 1, reason=f"{label}_pb_wait")
        else:
            raise TimeoutError(f"{label}: r11 c23 PB ceiling did not break")
        stand_fully(session, label=f"{label}_pb_stand")
        ensure_beam_ready(session, label=label)

    # 3. Climb out of the bombed shaft and sprint/jump east over the Red Kihunters to the r09
    # morph tunnel entrance (x~944). Plan as one damage-free leg first: split at r08 c27..28,
    # the west Kihunter can sit directly over the shaft exit and trap the second leg.
    ram = env.get_ram()
    hunters = tuple(
        (0x0F78 + i * 0x40 + off, 16)
        for i in range(16)
        if (int(ram[0x0F78 + i * 0x40]) | int(ram[0x0F79 + i * 0x40]) << 8) == 0xDA3F
        for off in (2, 6)
    )
    st = session.state
    combined_spec = BeamSpec(
        room=rr.ROOM_WASTELAND,
        guide=(
            (st.samus_x, st.samus_y), (384, 175), (384, 115), (470, 120),
            (520, 75), (600, 171), (750, 171), (900, 171), (944, 150),
        ),
        chords=_EAST_CHORDS + ("R+B+A+X", "L+A", "L+B+A", "L+X", "U+X"),
        goal_x=(930, 964),
        goal_y=(125, 168),
        goal_grounded=True,
        chunk=4,
        width=400,
        per_cell=12,
        jobs=24,
        tube=160,
        watch=_WATCH_IFRAMES + hunters,
        no_damage=True,
        max_frames=760,
    )
    try:
        play_beam(session, combined_spec, label=f"{label}_climb_sprint_clean")
    except TimeoutError:
        # Fallback: split climb_out + sprint_east.
        st = session.state
        _play_clean_first(
            session,
            BeamSpec(
                room=rr.ROOM_WASTELAND,
                guide=((st.samus_x, st.samus_y), (384, 175), (384, 115), (448, 108)),
                chords=_BASE_MOTION,
                goal_x=(428, 480),
                goal_y=(92, 128),
                goal_grounded=True,
                chunk=3,
                width=140,
                jobs=24,
                tube=90,
                watch=_WATCH_IFRAMES,
                energy_weight=8.0,
                max_damage=25,
                max_frames=180,
                max_drop=110,
                miss_cost=16,
                footing_quota=0.25,
            ),
            label=f"{label}_climb_out",
        )
        st = session.state
        sprint_spec = BeamSpec(
            room=rr.ROOM_WASTELAND,
            guide=((st.samus_x, st.samus_y), (530, 118), (645, 140), (760, 118), (880, 145), (944, 150)),
            chords=_EAST_CHORDS + ("R+B+A+X", "L+A", "L+B+A", "L+X"),
            goal_x=(930, 964),
            goal_y=(125, 168),
            goal_grounded=True,
            chunk=4,
            width=220,
            jobs=24,
            tube=120,
            watch=_WATCH_IFRAMES,
            energy_weight=12.0,
            max_damage=60,
            max_frames=300,
        )
        try:
            _play_clean_first(
                session, sprint_spec, label=f"{label}_sprint_east",
                max_frames=420, width=280, tube=150, watch=_WATCH_IFRAMES + hunters,
            )
        except TimeoutError:
            play_beam(
                session,
                replace(sprint_spec, max_damage=120, energy_weight=4.0, width=280, tube=150),
                label=f"{label}_sprint_east_wide",
            )

    # 4. Morph roll east through r09 tunnel bombing c61 and c80 (past the r11 c82 spike at x=1312..1328).
    rr._morph_bomb_through(
        session, tile_row=9, tile_col=61, approach_x=966, direction="RIGHT",
        pass_x=1010, label=f"{label}_b61",
    )
    rr._morph_bomb_through(
        session, tile_row=9, tile_col=80, approach_x=1270, direction="RIGHT",
        pass_x=1340, label=f"{label}_b80",
    )
    stand_fully(session, label=f"{label}_tunnel_stand")
    ensure_beam_ready(session, label=label)

    # 5. Climb onto the r07 center pillar, shoot open the ceiling blue door cap, and jump into 0xB585.
    st = session.state
    _play_clean_first(
        session,
        BeamSpec(
            room=rr.ROOM_WASTELAND,
            guide=((st.samus_x, st.samus_y), (1360, 130), (1416, 92)),
            chords=_BASE_MOTION,
            goal_x=(1396, 1436),
            goal_y=(78, 102),
            goal_grounded=True,
            chunk=3,
            width=120,
            jobs=24,
            tube=85,
            watch=_WATCH_IFRAMES,
            energy_weight=8.0,
            max_damage=20,
            max_frames=180,
            max_drop=90,
            miss_cost=16,
            footing_quota=0.25,
        ),
        label=f"{label}_pillar",
    )
    if read_room_tile_type(env, 2, 86) != 0:
        rr._shoot_up_until_clear(session, 2, 86, target_x=1408, label=f"{label}_cap", hop=True)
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
        max_frames=140,
    )
    return play_door_leg(session, (door_spec,), rr.ROOM_RED_KIHUNTER, label=f"{label}_door", keep=3)


def play_prkd_red_kihunter_return(session: ControllerSession) -> SuperMetroidState:
    """Row 127 (0xB585 -> 0xB6EE): Red Kihunter Shaft return without Space Jump/Screw Attack."""
    label = "prkd_red_kihunter_return"
    require_room(session, rr.ROOM_RED_KIHUNTER, label)
    env = session.env
    ensure_beam_ready(session, label=label)

    # 1. Hop from bottom hatch (639, 1195) onto r72 ledge (x~592, y~1145), bomb tunnel west to shaft.
    if session.state.samus_x > 220 and session.state.samus_y > 1130:
        st = session.state
        play_beam(
            session,
            BeamSpec(
                room=rr.ROOM_RED_KIHUNTER,
                guide=((st.samus_x, st.samus_y), (610, 1150), (584, 1147)),
                chords=_BASE_MOTION,
                goal_x=(568, 608),
                goal_y=(1132, 1166),
                goal_grounded=True,
                chunk=3,
                width=90,
                jobs=24,
                tube=80,
                no_damage=True,
                max_frames=120,
            ),
            label=f"{label}_r72_hop",
        )
        if read_room_tile_type(env, 71, 35) != 0:
            rr._morph_bomb_through(
                session, tile_row=71, tile_col=35, approach_x=580, direction="LEFT",
                pass_x=540, label=f"{label}_b35",
            )
        morph_pose_confirmed(session, label=f"{label}_morph_r72")
        # Lay the PB early while rolling west (around x<=340, within PB blast radius of r72 c12/c10
        # and r71 c9 at x=144..192) so the fuse ticks during the 110px roll instead of waiting at the wall.
        pb_laid_early = False
        for _ in range(300):
            st = check_alive_and_room(session, (rr.ROOM_RED_KIHUNTER,), label=label)
            if st.samus_x <= 232:
                break
            if (
                not pb_laid_early
                and st.samus_x <= 315
                and st.power_bombs >= 2
                and read_room_tile_type(env, 72, 12) != 0
            ):
                place_power_bomb(session, label=f"{label}_pb_r72_early")
                pb_laid_early = True
            hold(session, 1, "LEFT", reason=f"{label}_roll_west")
        else:
            raise TimeoutError(f"{label}: stalled rolling west on r72 at ({session.state.samus_x},{session.state.samus_y})")
        if pb_laid_early:
            for _ in range(120):
                check_alive_and_room(session, (rr.ROOM_RED_KIHUNTER,), label=label)
                if read_room_tile_type(env, 71, 9) == 0 and read_room_tile_type(env, 72, 10) == 0:
                    break
                hold(session, 1, "LEFT", reason=f"{label}_pb_wait")
        elif session.state.power_bombs >= 2 and read_room_tile_type(env, 72, 12) != 0:
            place_power_bomb(session, label=f"{label}_pb_r72")
            for _ in range(140):
                check_alive_and_room(session, (rr.ROOM_RED_KIHUNTER,), label=label)
                if read_room_tile_type(env, 71, 9) == 0 and read_room_tile_type(env, 72, 10) == 0:
                    break
                hold(session, 1, "LEFT", reason=f"{label}_pb_wait")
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
        for _ in range(180):
            st = check_alive_and_room(session, (rr.ROOM_RED_KIHUNTER,), label=label)
            if st.samus_x <= 148:
                break
            if st.samus_x > 168:
                hold(session, 1, "LEFT", reason=f"{label}_to_step")
                continue
            hold(session, 2, "X", reason=f"{label}_b9_bj")
            for _ in range(48):
                st2 = check_alive_and_room(session, (rr.ROOM_RED_KIHUNTER,), label=label)
                if st2.samus_x <= 148:
                    break
                hold(session, 1, "LEFT", reason=f"{label}_b9_bjl")
        if session.state.samus_x > 148:
            raise TimeoutError(f"{label}: failed r72->r71 step at ({session.state.samus_x},{session.state.samus_y})")
        stand_fully(session, label=f"{label}_shaft_stand")
        ensure_beam_ready(session, label=label)

    climb_chords = _BASE_MOTION + ("R+A+X", "L+A+X", "R+B+X", "L+B+X", "A+X", "U+A+X")

    # 2a. Climb bottom shaft over the c6 spire and land grounded on r64 west (c1..5).
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=rr.ROOM_RED_KIHUNTER,
            guide=((st.samus_x, st.samus_y), (156, 1055), (140, 968), (56, 972), (48, 1008)),
            chords=_BASE_MOTION, goal_x=(24, 80), goal_y=(985, 1025), goal_grounded=True,
            chunk=3, width=140, jobs=24, tube=95, no_damage=True,
            max_frames=220, max_drop=110, miss_cost=16, footing_quota=0.28,
        ),
        label=f"{label}_leg1a",
    )

    # 2b+2c. Wall-kick up c1..3 past r58, cross r57 east and climb the r49 east gap (c10..14)
    # past the lower Red Kihunter, as one leg: split at y 904, a Kihunter can leave the second
    # half no damage-free line (PRKD v4 R127 from the faster R123-R126 leave).
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=rr.ROOM_RED_KIHUNTER,
            guide=((st.samus_x, st.samus_y), (38, 950), (38, 885), (145, 891), (204, 830), (200, 755)),
            chords=climb_chords, goal_x=(164, 232), goal_y=(720, 772),
            chunk=3, width=400, jobs=24, tube=100, no_damage=True, watch=_WATCH_IFRAMES,
            max_frames=420, max_drop=120, miss_cost=18, footing_quota=0.28,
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

    # 2f. Climb past upper Red Kihunter (r35 -> r31 east -> r26 west).
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=rr.ROOM_RED_KIHUNTER,
            guide=((st.samus_x, st.samus_y), (200, 480), (140, 440), (58, 395)),
            chords=climb_chords, goal_x=(24, 96), goal_y=(360, 412),
            chunk=3, width=180, jobs=24, tube=100, no_damage=True,
            max_frames=260, max_drop=120, miss_cost=18, footing_quota=0.28,
        ),
        label=f"{label}_leg3a",
    )

    # 2g. Climb r26 west -> r22 east -> r21 ledge under r16 c7 shot block.
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=rr.ROOM_RED_KIHUNTER,
            guide=((st.samus_x, st.samus_y), (120, 368), (180, 330), (124, 315)),
            chords=climb_chords, goal_x=(96, 168), goal_y=(280, 345), goal_grounded=True,
            chunk=3, width=160, jobs=24, tube=100, no_damage=True,
            max_frames=240, max_drop=120, miss_cost=18, footing_quota=0.28,
        ),
        label=f"{label}_leg3b",
    )

    # 3. Clear r16 c7 shot block, climb to r14/r15, clear r10/r09 c6 shot blocks, exit east to Fireflea.
    if read_room_tile_type(env, 16, 7) != 0:
        rr._shoot_up_until_clear(session, 16, 7, target_x=122, label=f"{label}_r16", hop=True)

    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=rr.ROOM_RED_KIHUNTER,
            guide=((st.samus_x, st.samus_y), (122, 240), (112, 203)),
            chords=_BASE_MOTION, goal_x=(96, 156), goal_y=(188, 245), goal_grounded=True,
            chunk=3, width=120, jobs=24, tube=80, no_damage=True,
            max_frames=160, max_drop=90, miss_cost=16, footing_quota=0.25,
        ),
        label=f"{label}_r14",
    )

    if read_room_tile_type(env, 10, 6) != 0 or read_room_tile_type(env, 9, 6) != 0:
        rr._shoot_up_until_clear(session, 10, 6, target_x=108, label=f"{label}_r10", hop=True)
        if read_room_tile_type(env, 9, 6) != 0:
            rr._shoot_up_until_clear(session, 9, 6, target_x=108, label=f"{label}_r09", hop=True)

    st = session.state
    door_spec = BeamSpec(
        room=rr.ROOM_RED_KIHUNTER,
        guide=((st.samus_x, st.samus_y), (108, 130), (192, 128), (235, 132)),
        chords=_BASE_MOTION + ("R+X", "R+B+X", "R+A+X"),
        goal="door", goal_x=(215, 255), goal_y=(90, 160),
        chunk=3, width=120, jobs=24, tube=85, no_damage=True,
        max_frames=220, max_drop=90, miss_cost=16, footing_quota=0.25,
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
        guide=((st.samus_x, st.samus_y), (385, 420), (464, 352), (410, 290), (324, 240), (376, 195)),
        chords=_BASE_MOTION, goal_x=(300, 430), goal_y=(170, 232),
        chunk=3, width=180, jobs=24, tube=105, no_damage=True,
        max_frames=300, max_drop=130, miss_cost=16, footing_quota=0.28,
    )
    try:
        play_beam(
            session,
            replace(leg3, guide=leg3.guide + ((390, 200), (384, 135)),
                    goal_x=(344, 424), goal_y=(95, 148), width=200, max_frames=460),
            label=f"{label}_leg34",
        )
    except TimeoutError:
        play_beam(session, leg3, label=f"{label}_leg3")
        st = session.state
        r10 = BeamSpec(
            room=rr.ROOM_FIREFLEA,
            guide=((st.samus_x, st.samus_y), (390, 200), (384, 135)),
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
        chords=_BASE_MOTION + ("L+B+X", "L+A+X"),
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

    # 1. Cross under c56, hop OVER c51, drop under the c46 ceiling and hop OVER c41,
    # staying above the r44 acid. One leg, so the search can time the whole crossing
    # against the vertically moving enemies (their y is in the key); split in two, the
    # second half had no line from some entries (PRKD v3 r130).
    st = session.state
    ram = env.get_ram()
    movers = [
        i for i in range(16)
        if (int(ram[0x0F78 + i * 0x40]) | int(ram[0x0F79 + i * 0x40]) << 8) in (0xD53F, 0xE07F)
        and 600 <= (int(ram[0x0F7A + i * 0x40]) | int(ram[0x0F7B + i * 0x40]) << 8) <= 850
    ]
    cross = BeamSpec(
        room=rr.ROOM_THREE_MUSKETEERS,
        guide=((st.samus_x, st.samus_y), (890, 675), (856, 685), (848, 596), (792, 596),
               (744, 686), (696, 686), (684, 592), (628, 592)),
        chords=_BASE_MOTION + ("L+B+X", "L+A+X", "R+A+X"),
        goal_x=(600, 648), goal_y=(555, 640),
        chunk=3, width=260, jobs=24, tube=140, no_damage=True, max_frames=600,
        watch=tuple((0x0F78 + i * 0x40 + 6, 4) for i in movers),
    )
    try:
        play_beam(session, cross, label=f"{label}_east")
    except TimeoutError:
        play_beam(
            session,
            replace(cross, no_damage=False, max_damage=60, energy_weight=6.0, width=300),
            label=f"{label}_east_wide",
        )

    # 2. Drop to r44 floor, morph, and roll west through the acid tunnel to c23..24 (x<=380).
    for _ in range(90):
        st = check_alive_and_room(session, (rr.ROOM_THREE_MUSKETEERS,), label=label)
        if st.samus_y >= 695 and st.vertical_direction == 0:
            break
        hold(session, 1, *moonwalk_steer(st, 584, tol=8, dash=False), reason=f"{label}_drop_r44")
    morph_pose_confirmed(session, label=f"{label}_morph")
    for _ in range(180):
        st = check_alive_and_room(session, (rr.ROOM_THREE_MUSKETEERS,), label=label)
        if st.samus_x <= 380:
            break
        hold(session, 1, "LEFT", reason=f"{label}_roll_r44")
    else:
        raise TimeoutError(f"{label}: stalled in r44 morph tunnel at ({session.state.samus_x},{session.state.samus_y})")
    stand_fully(session, label=f"{label}_stand")
    ensure_beam_ready(session, label=label)
    # Jump straight out of the r44 acid up c23..24 onto r40 (y <= 645) before damageless chimney climb.
    for _ in range(35):
        st = check_alive_and_room(session, (rr.ROOM_THREE_MUSKETEERS,), label=label)
        if st.samus_y <= 645:
            break
        steer = ("RIGHT",) if st.samus_x < 380 else (("LEFT",) if st.samus_x > 388 else ())
        hold(session, 1, *steer, "A", reason=f"{label}_acid_exit")

    climb_chords = _BASE_MOTION + ("R+A+X", "L+A+X", "R+B+X", "L+B+X", "A+X", "U+A+X")

    # 3a. Wall-kick up Chimney 1 (r34..36 c18) to r33.
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=rr.ROOM_THREE_MUSKETEERS,
            guide=((st.samus_x, st.samus_y), (350, 635), (296, 615), (296, 540), (316, 520)),
            chords=climb_chords, goal_x=(284, 340), goal_y=(495, 535),
            chunk=3, width=180, jobs=24, tube=95, energy_weight=10.0, max_damage=12,
            max_frames=260, max_drop=120, miss_cost=18, footing_quota=0.28,
        ),
        label=f"{label}_chimney1",
    )

    # 3b. Cross r33 east past Red Kihunter 1 and wall-kick up Chimney 2 (r26..28 c24) to r25.
    st = session.state
    c2_spec = BeamSpec(
        room=rr.ROOM_THREE_MUSKETEERS,
        guide=((st.samus_x, st.samus_y), (345, 515), (392, 490), (392, 412), (376, 392)),
        chords=climb_chords, goal_x=(355, 408), goal_y=(365, 408),
        chunk=3, width=200, jobs=24, tube=100, no_damage=True,
        max_frames=260, max_drop=120, miss_cost=18, footing_quota=0.28,
    )
    try:
        play_beam(session, c2_spec, label=f"{label}_chimney2")
    except TimeoutError:
        from dataclasses import replace as _dc_replace

        play_beam(
            session,
            _dc_replace(
                c2_spec,
                no_damage=False,
                max_damage=45,
                energy_weight=6.0,
                width=260,
                tube=130,
                watch=_WATCH_IFRAMES,
                max_frames=300,
            ),
            label=f"{label}_chimney2_wide",
        )

    # 3c-d. Cross r25 west -> Chimney 3 -> r17 east -> r10..12 shot blocks -> r09.
    # Plan both legs on a scratch RolloutSession so if r10 hits a Kihunter boundary trap
    # from chimney3's earliest arrival, we cleanly fall back to a single combined beam
    # without ever stepping stale frames into the live session.
    from super_metroid.routes.skills.race import RolloutSession

    snap_c3 = session.env.em.get_state()
    st_c3 = session.state
    r10_watch = (
        (0x10002 + 2 * (12 * 64 + 23), 1),
        (0x10002 + 2 * (11 * 64 + 23), 1),
        (0x10002 + 2 * (10 * 64 + 23), 1),
    )
    planned: list[object] = []

    class _PlanSession(RolloutSession):
        def step(self, action, reason: str = ""):
            planned.append(action.copy() if hasattr(action, "copy") else action)
            return super().step(action, reason)

    try:
        ps = _PlanSession(session.env)
        play_beam(
            ps,
            BeamSpec(
                room=rr.ROOM_THREE_MUSKETEERS,
                guide=((st_c3.samus_x, st_c3.samus_y), (340, 385), (296, 360), (296, 284), (320, 264)),
                chords=climb_chords, goal_x=(284, 345), goal_y=(235, 278),
                chunk=3, width=200, jobs=24, tube=100, no_damage=True,
                max_frames=260, max_drop=120, miss_cost=18, footing_quota=0.28,
            ),
            label=f"{label}_chimney3",
        )
        st = ps.state
        r10_spec = BeamSpec(
            room=rr.ROOM_THREE_MUSKETEERS,
            guide=((st.samus_x, st.samus_y), (360, 255), (384, 240), (384, 175), (384, 130)),
            chords=climb_chords, goal_x=(345, 420), goal_y=(95, 148),
            chunk=3, width=220, jobs=24, tube=100,
            watch=r10_watch,
            no_damage=True, max_frames=280, max_drop=120, miss_cost=18, footing_quota=0.28,
        )
        try:
            play_beam(ps, r10_spec, label=f"{label}_r10")
        except TimeoutError:
            if st.health > 30:
                from dataclasses import replace as _dc_replace

                play_beam(
                    ps,
                    _dc_replace(
                        r10_spec,
                        no_damage=False,
                        max_damage=st.health - 15,
                        energy_weight=6.0,
                        watch=r10_watch + _WATCH_IFRAMES,
                        width=280,
                        tube=130,
                        max_frames=320,
                    ),
                    label=f"{label}_r10_wide",
                )
            else:
                raise
    except TimeoutError:
        planned.clear()
        session.env.em.set_state(snap_c3)
        session.env.data.update_ram()
        ps = _PlanSession(session.env)
        c3_r10_spec = BeamSpec(
            room=rr.ROOM_THREE_MUSKETEERS,
            guide=(
                (st_c3.samus_x, st_c3.samus_y), (340, 385), (296, 360), (296, 284),
                (320, 264), (360, 255), (384, 240), (384, 175), (384, 130),
            ),
            chords=climb_chords, goal_x=(345, 420), goal_y=(95, 148),
            chunk=3, width=280, jobs=24, tube=115,
            watch=r10_watch,
            no_damage=True, max_frames=480, max_drop=130, miss_cost=18, footing_quota=0.28,
        )
        try:
            play_beam(ps, c3_r10_spec, label=f"{label}_c3_r10")
        except TimeoutError:
            # Some arrivals leave a Kihunter across every damage-free line: take a capped hit.
            if st_c3.health <= 30:
                raise
            from dataclasses import replace as _dc_replace

            planned.clear()
            session.env.em.set_state(snap_c3)
            session.env.data.update_ram()
            ps = _PlanSession(session.env)
            play_beam(
                ps,
                _dc_replace(
                    c3_r10_spec, no_damage=False, max_damage=st_c3.health - 15, energy_weight=6.0,
                    watch=r10_watch + _WATCH_IFRAMES, tube=130,
                ),
                label=f"{label}_c3_r10_wide",
            )
    session.env.em.set_state(snap_c3)
    session.env.data.update_ram()
    for act in planned:
        session.step(act, f"{label}_c3_r10_play")

    # 4. Exit top-west blue door into Single Chamber (0xAD5E).
    st = session.state
    door_spec = BeamSpec(
        room=rr.ROOM_THREE_MUSKETEERS,
        guide=((st.samus_x, st.samus_y), (320, 132), (272, 132)),
        chords=_BASE_MOTION + ("L+B+X", "L+A+X"),
        goal="door", goal_x=(260, 295), goal_y=(90, 160),
        chunk=3, width=90, jobs=24, tube=85, no_damage=True, max_frames=140,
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
