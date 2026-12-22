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
    wait_ordinary_room,
)
from super_metroid.routes.rooms.norfair import lower_norfair_gauntlet as g
from super_metroid.routes.rooms.norfair import ridley_return as rr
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


def _try_plowerhouse_return_bottom(session: ControllerSession, *, label: str) -> SuperMetroidState | None:
    """Fastcore bottom-acid Speed-Booster sprint eastbound across Plowerhouse (~358-362f vs 448f top)."""
    from retro_harness.actions import snes_action
    from super_metroid.routes.skills.race import rollout_env

    st0 = session.state
    if st0.health < 115:
        return None
    a_rb = snes_action("RIGHT", "B")
    a_rbl = snes_action("RIGHT", "B", "L")
    a_rba = snes_action("RIGHT", "B", "A")
    a_rbx = snes_action("RIGHT", "B", "X")
    a_rbax = snes_action("RIGHT", "B", "A", "X")

    def _run_sim(env, snap: bytes, hop_s: int, hop_l: int, jump_x: int, j_len: int, max_f: int) -> tuple[int, int] | None:
        env.em.set_state(snap)
        jumped = False
        j_rem = 0
        for f in range(max_f):
            ram = env.get_ram()
            room = int(ram[0x079B]) | (int(ram[0x079C]) << 8)
            gs = int(ram[0x0998]) | (int(ram[0x0999]) << 8)
            if room == rr.ROOM_METAL_PIRATES or gs != 8:
                hp = int(ram[0x09C2]) | (int(ram[0x09C3]) << 8)
                return (f, hp)
            hp = int(ram[0x09C2]) | (int(ram[0x09C3]) << 8)
            if hp < 70:
                return None
            x = int(ram[0x0AF6]) | (int(ram[0x0AF7]) << 8)
            y = int(ram[0x0AFA]) | (int(ram[0x0AFB]) << 8)
            vd = int(ram[0x0B36]) | (int(ram[0x0B37]) << 8)
            if hop_l > 0 and hop_s <= f < hop_s + hop_l:
                a = a_rba
            else:
                if not jumped and y >= 218 and x >= jump_x:
                    jumped = True
                    j_rem = j_len
                shoot = x >= 550 and y <= 185 and (f % 2 == 0)
                if j_rem > 0:
                    j_rem -= 1
                    a = a_rbax if shoot else a_rba
                elif shoot:
                    a = a_rbx
                elif vd == 0 and (f & 1) == 0:
                    a = a_rbl
                else:
                    a = a_rb
            env.step(a)
        return None

    best_key: tuple[float, int] | None = None
    best_cfg: tuple[int, int, int, int] | None = None
    best_f = 220
    hop_cfgs = ((0, 0),) + tuple((hs, hl) for hs in (8, 10, 12, 14) for hl in (2, 4, 5))
    with rollout_env(session) as (te, snap):
        for hop_s, hop_l in hop_cfgs:
            for jump_x in (596, 604, 610, 616, 624):
                for j_len in (12, 14, 16):
                    res = _run_sim(te, snap, hop_s, hop_l, jump_x, j_len, best_f + 4)
                    if res is not None:
                        f_arr, hp_arr = res
                        key = (f_arr - max(0, hp_arr - 95) * 0.15, -hp_arr)
                        if best_key is None or key < best_key:
                            best_key = key
                            best_cfg = (hop_s, hop_l, jump_x, j_len)
                            best_f = min(best_f, f_arr)
    if best_cfg is None:
        return None
    hop_s, hop_l, jump_x, j_len = best_cfg
    jumped = False
    j_rem = 0
    for f in range(best_f + 24):
        st = check_alive_and_room(session, (rr.ROOM_PLOWERHOUSE, rr.ROOM_METAL_PIRATES), label=label)
        if st.room_id == rr.ROOM_METAL_PIRATES or st.game_state != 8 or st.door_transition:
            print(f"[{label}] bottom acid sprint cfg={best_cfg} door@{f}f E={st.health}", flush=True)
            return wait_ordinary_room(session, rr.ROOM_METAL_PIRATES, settle_frames=320, label=label)
        if hop_l > 0 and hop_s <= f < hop_s + hop_l:
            a = a_rba
        else:
            if not jumped and st.samus_y >= 218 and st.samus_x >= jump_x:
                jumped = True
                j_rem = j_len
            shoot = st.samus_x >= 550 and st.samus_y <= 185 and (f % 2 == 0)
            if j_rem > 0:
                j_rem -= 1
                a = a_rbax if shoot else a_rba
            elif shoot:
                a = a_rbx
            elif st.vertical_direction == 0 and (f & 1) == 0:
                a = a_rbl
            else:
                a = a_rb
        session.step(a, f"{label}_bottom")
    return None


def play_prkd_plowerhouse_return(session: ControllerSession) -> SuperMetroidState:
    """Row 124 (0xB482 -> 0xB62B): Plowerhouse Room eastbound (bottom acid sprint when E>=115, else islands)."""
    label = "prkd_plowerhouse_return"
    require_room(session, rr.ROOM_PLOWERHOUSE, label)
    ensure_beam_ready(session, label=label)
    fast = _try_plowerhouse_return_bottom(session, label=label)
    if fast is not None:
        return fast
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
        energy_weight=2.5 if st.health < 165 else 0.25,
        max_damage=10 if st.health < 165 else 35,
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


def _try_wasteland_blue_tunnel(
    session: ControllerSession, *, min_hp: int, label: str,
) -> bool:
    """Fastcore lookahead from shaft exit or r11 floor: charge sc=4, blue-ball mockball shattering c61 & c80."""
    import numpy as np
    from retro_harness.actions import snes_action
    from super_metroid.dev.common import make_search_env
    from super_metroid.ram import parse_env_state
    from super_metroid.routes.skills.shinespark_plans import short_charge_plan

    if not hasattr(session, "env"):
        return False
    env = session.env
    st0 = session.state
    if st0.health < min_hp or st0.samus_x > 730:
        return False
    saved = env.em.get_state()

    a_idle = snes_action()
    a_r = snes_action("RIGHT")
    a_rb = snes_action("RIGHT", "B")
    a_rba = snes_action("RIGHT", "B", "A")
    a_d = snes_action("DOWN")
    a_a = snes_action("A")
    a_rd = snes_action("RIGHT", "DOWN")
    plan_stut = [snes_action(*names) for names in short_charge_plan("NTSC", stutter=True, direction="RIGHT")]
    plan_simp = [snes_action(*names) for names in short_charge_plan("NTSC", stutter=False, direction="RIGHT")]

    search_env = None
    best_acts: list[np.ndarray] | None = None
    best_key: tuple[int, int] | None = None  # (total_frames, -health)
    n_land = n_sc = 0
    try:
        if not hasattr(env.em, "step_mask"):
            search_env = make_search_env()
            search_env.reset()
        look = search_env if search_env is not None else env

        # Stage 0: reach r11 floor (y>=170, x>=490) if still on the r08 shaft edge.
        a_rbl = snes_action("RIGHT", "B", "L")
        landings: list[tuple[int, int, int, list[np.ndarray], bytes]] = []
        if st0.samus_y >= 168 and st0.vertical_direction == 0 and st0.samus_x >= 490:
            landings.append((0, st0.samus_x, st0.health, [], saved))
        else:
            seen_land: set[tuple[int, int, int]] = set()
            for pre_w in (0, 4, 8):
                for jump_x in (404, 412, 418, 425, 442):
                    for jlen in (0, 4, 6, 8, 12, 16):
                        look.em.set_state(saved)
                        acts: list[np.ndarray] = []
                        for _ in range(pre_w):
                            look.step(a_idle)
                            acts.append(a_idle)
                        jumped = -1
                        for f in range(130):
                            st = parse_env_state(look, mode="nav")
                            if st.room_id != rr.ROOM_WASTELAND or st.health < min_hp:
                                break
                            if st.samus_y >= 170 and st.vertical_direction == 0 and st.samus_x >= 490:
                                lkey = (st.samus_x // 4, len(acts) // 2, st.health // 10)
                                if lkey not in seen_land:
                                    seen_land.add(lkey)
                                    landings.append((len(acts), st.samus_x, st.health, acts, look.em.get_state()))
                                break
                            if jumped < 0 and jlen > 0 and st.samus_x >= jump_x and st.vertical_direction == 0:
                                jumped = f
                            if jumped >= 0 and f - jumped < jlen:
                                a = a_rba
                            elif st.vertical_direction == 0 and f % 2 == 0:
                                a = a_rbl
                            else:
                                a = a_rb
                            look.step(a)
                            acts.append(a)
        n_land = len(landings)
        if not landings:
            print(f"[{label}] blue_tunnel: 0 r11 landings from xy=({st0.samus_x},{st0.samus_y}) E={st0.health}", flush=True)
            return False
        landings.sort(key=lambda t: (t[0] + max(0, t[1] - 530) // 3, -t[2]))

        # Stage 1: charge Speed Booster (sc=4) on r11 via hybrid walk+dash, simple, or stutter short-charge.
        sc_cands: list[tuple[int, int, int, list[np.ndarray], bytes]] = []
        seen_sc: set[tuple[int, int, int]] = set()

        def _try_charge(l_f: int, l_acts: list[np.ndarray], l_snap: bytes, seq_gen) -> None:
            look.em.set_state(l_snap)
            c_acts: list[np.ndarray] = []
            for a in seq_gen:
                look.step(a)
                c_acts.append(a)
                st = parse_env_state(look, mode="nav")
                if st.room_id != rr.ROOM_WASTELAND or st.health < min_hp or st.samus_x >= 942:
                    return
                if st.speed_boosting and st.samus_x <= 920:
                    skey = (st.samus_x // 6, st.velocity_x, (l_f + len(c_acts)) // 3)
                    if skey not in seen_sc:
                        seen_sc.add(skey)
                        sc_cands.append((l_f + len(c_acts), st.samus_x, st.health, l_acts + c_acts, look.em.get_state()))
                    return

        for l_f, _lx, _lh, l_acts, l_snap in landings[:6]:
            # 1a. Hybrid walk-window + full RIGHT+B (high vx=4..6 at sc=4 -> fastest ~55f tunnel!).
            for w0 in (0, 2, 4, 8):
                for wlen in (0, 4, 6, 8, 10, 12, 16, 20, 24):
                    _try_charge(l_f, l_acts, l_snap, (a_r if (w0 <= f < w0 + wlen) else a_rb for f in range(125)))
            # 1b. Simple and stutter short-charge plans (works even from late r11 landings x~600..700).
            for plan in (plan_simp, plan_stut):
                for brk in (0, 2, 4, 6):
                    for pln in (0, 2):
                        _try_charge(l_f, l_acts, l_snap, [a_idle] * brk + [a_r] * pln + plan)

        n_sc = len(sc_cands)
        if not sc_cands:
            print(f"[{label}] blue_tunnel: {n_land} landings but 0 sc=4 cands (min_hp={min_hp})", flush=True)
            return False
        sc_cands.sort(key=lambda t: (t[0], t[1]))

        # Stage 2: textbook blue-speed mockball into r09 shattering BOTH c61 (F/01) and c80 (F/00)!
        for sc_f, _sx, _sh, pre_acts, sc_snap in sc_cands[:6]:
            if best_key is not None and sc_f + 45 >= best_key[0]:
                continue
            for run_f in range(0, 16, 2):
                if best_key is not None and sc_f + run_f + 45 >= best_key[0]:
                    break
                for jmp_f in (1, 2, 3):
                    for air_f in (0, 2, 4, 6):
                        for rd_f in (1, 4):
                            look.em.set_state(sc_snap)
                            tail: list[np.ndarray] = []
                            for _ in range(run_f):
                                look.step(a_rb)
                                tail.append(a_rb)
                            for _ in range(jmp_f):
                                look.step(a_rba)
                                tail.append(a_rba)
                            for _ in range(air_f):
                                look.step(a_rb)
                                tail.append(a_rb)
                            look.step(a_d)
                            tail.append(a_d)
                            look.step(a_a)
                            tail.append(a_a)
                            for _ in range(rd_f):
                                look.step(a_rd)
                                tail.append(a_rd)
                            c61_ok = False
                            c80_ok = False
                            limit = 96
                            if best_key is not None:
                                limit = min(limit, max(1, best_key[0] - sc_f - len(tail)))
                            for step_i in range(limit):
                                look.step(a_r)
                                tail.append(a_r)
                                st = parse_env_state(look, mode="nav")
                                if not c61_ok and read_room_tile_type(look, 9, 61) == 0:
                                    c61_ok = True
                                if c61_ok and not c80_ok and read_room_tile_type(look, 9, 80) == 0:
                                    c80_ok = True
                                if c80_ok and st.samus_x >= 1326 and st.health >= min_hp:
                                    tot = sc_f + len(tail)
                                    key = (tot, -st.health)
                                    if best_key is None or key < best_key:
                                        best_key = key
                                        best_acts = pre_acts + tail
                                    break
                                if step_i >= 32 and not c61_ok:
                                    break
                                if st.health < min_hp:
                                    break
    finally:
        if search_env is not None:
            search_env.close()
        else:
            env.em.set_state(saved)
            env.data.update_ram()

    if best_acts is None:
        print(f"[{label}] blue_tunnel: {n_land} landings, {n_sc} sc=4 cands, 0 shatter wins", flush=True)
        return False
    print(f"[{label}] blue-speed mockball shattered c61+c80 in {len(best_acts)}f (E={-best_key[1]})", flush=True)
    for act in best_acts:
        session.step(act, f"{label}_blue_tunnel")
    return True


def play_prkd_wasteland_return(session: ControllerSession) -> SuperMetroidState:
    """Row 126 (0xB5D5 -> 0xB585): Wasteland eastbound without Space Jump (1 PB)."""
    label = "prkd_wasteland_return"
    require_room(session, rr.ROOM_WASTELAND, label)
    env = session.env
    if read_room_tile_type(env, 11, 23) != 0 and session.state.power_bombs < 1:
        raise RuntimeError(f"{label}: need PB>=1 for r9..11 ceiling")
    ensure_beam_ready(session, label=label)

    # Locate the two falling stone plugs (0xDFFF) blocking r37 (y~604) and r21 (y~348).
    # Each plug counts down its 0x32 timer (e9 from 97 at entry; e11 from 112 once cam_y <= 347).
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
    e9_t_addr = e9_y_addr - 6 + 0x32
    e11_t_addr = e11_y_addr - 6 + 0x32

    # 1a. Position right at the r42 lip (x=350..356) and break out the moment e9 starts dropping
    # (e9y>=608) so Samus sprints off at full speed and jumps over e9 as it clears r37..r41.
    if read_wram_u16(env, e9_y_addr) < 608:
        print(f"[{label}] staging at r42 lip until lower plug drops (e9y>=608)", flush=True)
        for _ in range(150):
            st = check_alive_and_room(session, (rr.ROOM_WASTELAND,), label=label)
            if read_wram_u16(env, e9_y_addr) >= 608:
                break
            if st.samus_x < 344:
                hold(session, 1, "RIGHT", "B", reason=f"{label}_to_e9")
            elif st.samus_x < 351:
                hold(session, 1, "RIGHT", reason=f"{label}_align_e9")
            elif st.samus_x > 356:
                hold(session, 1, "LEFT", reason=f"{label}_brake_e9")
            else:
                hold(session, 1, reason=f"{label}_wait_e9")

    # 1b-1. Race past dropping e9 to y<=490 as fast as possible: crossing y=493 (cam_y<=347)
    # starts e11's 112-frame countdown, so every frame saved here saves 1f on the entire room!
    st = session.state
    _play_clean_first(
        session,
        BeamSpec(
            room=rr.ROOM_WASTELAND,
            guide=(
                (st.samus_x, st.samus_y),
                (384, 608), (384, 540), (384, 480),
            ),
            chords=_DASH_CLIMB,
            goal_x=(364, 412),
            goal_y=(440, 492),
            chunk=2,
            width=220,
            jobs=24,
            tube=88,
            speed_weight=16.0,
            watch=_WATCH_IFRAMES + ((e9_y_addr, 4),),
            energy_weight=8.0,
            max_damage=35,
            max_frames=70,
            max_drop=90,
            miss_cost=16,
            footing_quota=0.28,
        ),
        label=f"{label}_trigger_e11",
    )

    # 1b-2. Finish climbing onto r25 lip (x=344..358) during e11's free countdown window.
    st = session.state
    _play_clean_first(
        session,
        BeamSpec(
            room=rr.ROOM_WASTELAND,
            guide=((st.samus_x, st.samus_y), (384, 440), (384, 396), (350, 379)),
            chords=_DASH_CLIMB,
            goal_x=(336, 358),
            goal_y=(365, 386),
            goal_grounded=True,
            chunk=2,
            width=160,
            jobs=24,
            tube=95,
            speed_weight=12.0,
            watch=_WATCH_IFRAMES,
            energy_weight=8.0,
            max_damage=35,
            max_frames=80,
            max_drop=90,
            miss_cost=16,
            footing_quota=0.28,
        ),
        label=f"{label}_climb1_top",
    )

    # 1c. Pre-select PB during e11 countdown for free, stage at x=342..348 on r25,
    # and launch once e11 drops past r21 (y>=370), accelerating rightward from y>=354.
    if read_room_tile_type(env, 9, 23) != 0 and session.state.selected_item != 3:
        fast_select_weapon(session, 3, label=f"{label}_presel_pb")
    if read_wram_u16(env, e11_y_addr) < 370:
        print(f"[{label}] staging on r25 ledge until upper plug clears (e11y>=370)", flush=True)
        for _ in range(150):
            st = check_alive_and_room(session, (rr.ROOM_WASTELAND,), label=label)
            y11 = read_wram_u16(env, e11_y_addr)
            if y11 >= 370:
                break
            if y11 >= 354 and st.samus_x < 358:
                hold(session, 1, "RIGHT", "B", reason=f"{label}_prep_e11")
            elif st.samus_x > 348 and y11 < 354:
                hold(session, 1, "LEFT", reason=f"{label}_safe_e11")
            elif st.samus_x < 342:
                hold(session, 1, "RIGHT", reason=f"{label}_safe_e11")
            else:
                hold(session, 1, reason=f"{label}_wait_e11")

    # 2. Race past dropping e11 onto r20 (x=396..424) and lay 1 PB immediately.
    st = session.state
    _play_clean_first(
        session,
        BeamSpec(
            room=rr.ROOM_WASTELAND,
            guide=((st.samus_x, st.samus_y), (384, 340), (408, 315)),
            chords=_BASE_MOTION + ("D", "R+D"),
            goal_x=(396, 424),
            goal_y=(300, 326),
            goal_grounded=True,
            chunk=3,
            width=180,
            jobs=24,
            tube=95,
            watch=_WATCH_IFRAMES + ((e11_y_addr, 8),),
            energy_weight=8.0,
            max_damage=20,
            max_frames=100,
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
        # Immediately Y-cancel, stand, and shoot r17 c25 (shot block!) during the PB fuse.
        hold(session, 1, "Y", reason=f"{label}_r20_cancel")
        stand_fully(session, label=f"{label}_r20_stand")
        ensure_beam_ready(session, label=label)
        if read_room_tile_type(env, 17, 25) != 0:
            for sf in range(36):
                if read_room_tile_type(env, 17, 25) == 0:
                    break
                st = session.state
                steer = ("RIGHT",) if st.samus_x < 408 else (("LEFT",) if st.samus_x > 416 else ())
                fire = ("X",) if sf % 3 == 0 else ()
                hold(session, 1, *steer, "UP", *fire, reason=f"{label}_shoot_r17")
    if read_room_tile_type(env, 17, 25) != 0:
        rr._shoot_up_until_clear(session, 17, 25, target_x=408, label=f"{label}_r17_fb", hop=True)

    # Hop up through r17 into r16 while the PB fuse finishes breaking r09..11 c23.
    st = session.state
    _play_clean_first(
        session,
        BeamSpec(
            room=rr.ROOM_WASTELAND,
            guide=((st.samus_x, st.samus_y), (408, 252), (384, 251)),
            chords=_DASH_CLIMB_10,
            goal_x=(370, 404),
            goal_y=(236, 260),
            chunk=2,
            width=140,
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
        # Measure exact remaining fuse frames on a single rollout so we launch 24f BEFORE r09 breaks
        # instead of standing idle until t9==0!
        snap_fuse = env.em.get_state()
        rem_fuse = 0
        try:
            p = RolloutSession(env)
            for k in range(160):
                if read_room_tile_type(env, 9, 23) == 0:
                    rem_fuse = k
                    break
                hold(p, 1, reason="fuse_probe")
            else:
                raise TimeoutError(f"{label}: r09 c23 PB ceiling did not break")
        finally:
            env.em.set_state(snap_fuse)
            env.data.update_ram()
        wait_f = max(0, rem_fuse - 24)
        print(f"[{label}] r16 fuse rem={rem_fuse}f -> waiting {wait_f}f then jumping during fuse", flush=True)
        for _ in range(wait_f):
            if read_room_tile_type(env, 9, 23) == 0:
                break
            st = session.state
            if st.samus_x < 378:
                hold(session, 1, "RIGHT", reason=f"{label}_r16_center")
            elif st.samus_x > 390:
                hold(session, 1, "LEFT", reason=f"{label}_r16_center")
            else:
                hold(session, 1, reason=f"{label}_r16_wait_r09")

    # 3a. Climb cleanly out of the bombed sand shaft DURING the fuse shatter onto r08 shaft edge.
    from super_metroid.ram import ADDR_SPEED_COUNTER

    r09_addr = 0x10002 + 2 * (9 * 96 + 23)
    r11_addr = 0x10002 + 2 * (11 * 96 + 23)
    ram = env.get_ram()
    hunters = tuple(
        (0x0F78 + i * 0x40 + off, 16)
        for i in range(16)
        if (int(ram[0x0F78 + i * 0x40]) | int(ram[0x0F79 + i * 0x40]) << 8) == 0xDA3F
        for off in (2, 6)
    )
    hp_shaft = session.state.health
    st = session.state
    _play_clean_first(
        session,
        BeamSpec(
            room=rr.ROOM_WASTELAND,
            guide=((st.samus_x, st.samus_y), (384, 195), (384, 140), (412, 123)),
            chords=_DASH_CLIMB_10,
            goal_x=(408, 426),
            goal_y=(98, 126),
            chunk=3,
            width=200,
            jobs=24,
            tube=100,
            speed_weight=14.0,
            watch=_WATCH_IFRAMES + ((r09_addr, 1), (r11_addr, 1)) + hunters,
            energy_weight=8.0,
            max_damage=45,
            max_frames=140,
        ),
        label=f"{label}_climb_out",
    )

    # 3b+4. Clean c27 + 0xDA3F dodge onto r12 floor (saves 40 HP to unlock R130 boost_floor=100),
    # then blue-speed mockball through r09 tunnel shattering BOTH c61 and c80 with zero bombs!
    # Run on a rollout first so a failed attempt leaves 0 dead frames on the tape.
    min_tunnel_hp = max(45, hp_shaft - 45)
    clean_blue_acts = None
    if hp_shaft >= 100:
        from super_metroid.routes.skills.beam import beam_search
        from super_metroid.routes.skills.race import RecordingRolloutSession

        snap_s0 = env.em.get_state()
        dodge_chords = with_pumps(("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A", "D", "R+D", "L+D"))
        try:
            for c27_mode in ("fast", "hop8", "hop0"):
                env.em.set_state(snap_s0)
                env.data.update_ram()
                rec = RecordingRolloutSession(env)
                if c27_mode == "fast":
                    for f_c27 in range(52):
                        st_c = rec.state
                        if f_c27 >= 36 and st_c.vertical_direction == 0 and st_c.samus_y <= 112 and st_c.samus_x >= 432:
                            break
                        hold(rec, 1, "RIGHT", "B", *(("A",) if f_c27 < 16 else ()), reason="c27")
                else:
                    pre_w = 8 if c27_mode == "hop8" else 0
                    if pre_w:
                        hold(rec, pre_w, reason="c27_w")
                    jumped_c27 = False
                    for kf in range(90):
                        st_c = rec.state
                        if st_c.health < hp_shaft:
                            break
                        if jumped_c27 and st_c.vertical_direction == 0 and st_c.samus_y <= 112 and st_c.samus_x >= 448 and st_c.pose == 9:
                            break
                        if not jumped_c27 and st_c.vertical_direction == 0 and st_c.samus_x >= 412:
                            jumped_c27 = True
                            hold(rec, 6, "RIGHT", "B", "A", reason="c27_j")
                        elif st_c.vertical_direction == 0 and (kf & 1) == 0:
                            hold(rec, 1, "RIGHT", "B", "L", reason="c27_rl")
                        else:
                            hold(rec, 1, "RIGHT", "B", reason="c27_r")
                st_c = rec.state
                if not (st_c.health == hp_shaft and st_c.vertical_direction == 0 and st_c.samus_y <= 112 and st_c.samus_x >= 432):
                    continue
                dodge_spec = BeamSpec(
                    room=rr.ROOM_WASTELAND,
                    guide=((st_c.samus_x, st_c.samus_y), (470, 107), (505, 140), (545, 171), (600, 171)),
                    chords=dodge_chords,
                    goal_x=(512, 680),
                    goal_y=(166, 176),
                    goal_grounded=True,
                    chunk=2,
                    width=260,
                    jobs=16,
                    tube=140,
                    speed_weight=12.0,
                    watch=_WATCH_IFRAMES + hunters,
                    no_damage=True,
                    max_frames=95,
                )
                hits = beam_search(env.em.get_state(), dodge_spec, keep=5, log=lambda _s: None)
                if not hits:
                    continue
                snap_c27 = env.em.get_state()
                c27_acts = list(rec.actions)
                for hit in hits:
                    env.em.set_state(snap_c27)
                    env.data.update_ram()
                    r2 = RecordingRolloutSession(env)
                    for act in hit.actions:
                        r2.step(act, "dodge")
                    for k_u in range(16):
                        st_u = r2.state
                        if st_u.pose not in _MORPH_POSES and st_u.pose not in (61, 62):
                            break
                        hold(r2, 1, "RIGHT", "B", *(("UP",) if k_u % 2 == 0 else ()), reason="unm")
                    if r2.state.health == hp_shaft and _try_wasteland_blue_tunnel(r2, min_hp=hp_shaft, label=f"{label}_clean"):
                        clean_blue_acts = c27_acts + list(r2.actions)
                        break
                if clean_blue_acts is not None:
                    break
        finally:
            env.em.set_state(snap_s0)
            env.data.update_ram()

    if clean_blue_acts is not None:
        print(f"[{label}] clean c27+dodge+blue_tunnel in {len(clean_blue_acts)}f (E={hp_shaft})", flush=True)
        for act in clean_blue_acts:
            session.step(act, f"{label}_clean_blue")
    elif not _try_wasteland_blue_tunnel(session, min_hp=min_tunnel_hp, label=label):
        # Fallback: sprint east + 2-bomb tunnel.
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

        for _ in range(24):
            if session.state.samus_x >= 1326:
                break
            hold(session, 1, "RIGHT", reason=f"{label}_exit_r80")
    # Unmorph immediately once clear of c81 ceiling (x>=1326), braking before the acid pit at x~1350.
    for _ in range(12):
        st = session.state
        if st.pose not in _MORPH_POSES and st.pose not in (61, 62):
            break
        hold(session, 1, *(("UP",) if st.samus_x >= 1336 else ("RIGHT", "UP")), reason=f"{label}_exit_unmorph")
    if session.state.selected_item != 0:
        hold(session, 1, "RIGHT", "B", "Y", reason=f"{label}_exit_beam")
    cap_addr = 0x10002 + 2 * (2 * 96 + 86)
    st = session.state
    door_hp_budget = (
        max(0, st.health - 100)
        if st.health >= 100
        else (max(0, st.health - 83) if st.health >= 83 else 7)
    )
    direct_door = BeamSpec(
        room=rr.ROOM_WASTELAND,
        guide=((st.samus_x, st.samus_y), (1358, 130), (1380, 96), (1404, 56), (1404, 24)),
        chords=_DASH_CLIMB + (
            "U+B+X", "U+B+A+X", "R+B+A+X", "U+A+X", "U+X", "U", "R+U",
            "r+R+X", "r+R+B+X", "r+R+A+X", "r+R+B+A+X", "U+R+B+X", "U+R+A+X",
        ),
        goal="door",
        goal_x=(1376, 1440),
        goal_y=(0, 48),
        chunk=2,
        width=260,
        jobs=24,
        tube=115,
        speed_weight=14.0,
        extra_frames=12,
        watch=_WATCH_IFRAMES + ((cap_addr, 1), (0x0915, 4)),
        reward=((cap_addr, 1, 0, 220.0),),
        energy_weight=4.0,
        no_damage=(door_hp_budget == 0),
        max_damage=door_hp_budget,
        max_frames=120,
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


def _kihunter_watch(env: Any, num_enemies: int, y_min: int, y_max: int) -> tuple[tuple[int, int], ...]:
    """Return beam watch entries for Red Kihunters (0xEBBF) inside ``[y_min, y_max]``."""
    bases = [
        b for b in range(0x0F78, 0x0F78 + 64 * num_enemies, 64)
        if read_wram_u16(env, b) == 0xEBBF and y_min <= read_wram_u16(env, b + 6) <= y_max
    ]
    return tuple((b + off, bkt) for b in bases for off, bkt in ((2, 8), (6, 8), (0x14, 100), (0x30, 1)))


def _try_r127_fast_tunnel(session: ControllerSession, *, label: str) -> bool:
    """Fastcore lookahead for R127 bottom tunnel: fast-fall air-morph c35 + rolling c12/c10/c9."""
    import numpy as np
    from retro_harness.actions import snes_action
    from super_metroid.dev.common import make_search_env, state_backend
    from super_metroid.ram import parse_env_state

    if not hasattr(session, "env"):
        return False
    saved = session.env.em.get_state()
    hp0 = session.state.health
    backend = state_backend(saved)
    look = make_search_env(backend=backend, skip_dsp=(backend == "snes9x"))
    a_lb, a_lba, a_d = snes_action("LEFT", "B"), snes_action("LEFT", "B", "A"), snes_action("DOWN")
    a_l, a_r, a_lx, a_n = snes_action("LEFT"), snes_action("RIGHT"), snes_action("LEFT", "X"), snes_action()
    best_a: tuple[int, list[np.ndarray], bytes] | None = None
    best_b: list[np.ndarray] | None = None

    def _bomb_act(df: int, b0: int, dodge_r: int, wait_f: int) -> np.ndarray:
        if b0 < 0:
            return a_l
        dt = df - b0
        return a_lx if dt < 2 else (a_r if dt < 2 + dodge_r else (a_n if dt < 2 + dodge_r + wait_f else a_l))

    try:
        look.reset()
        for n_hold in (0, 20, 28):
            for jstart in (22, 24, 26, 32, 34, 36, 38, 42, 46):
                if jstart < n_hold:
                    continue
                for jlen in (14, 16, 18, 20):
                    for m_at in (jstart + jlen - 2, jstart + jlen, jstart + jlen + 2):
                        look.em.set_state(saved)
                        acts: list[np.ndarray] = []
                        bf, lim = -1, (155 if best_a is None else min(155, best_a[0]))
                        for f in range(lim):
                            s = parse_env_state(look, mode="nav")
                            if s.room_id != rr.ROOM_RED_KIHUNTER or s.health < hp0:
                                break
                            if read_room_tile_type(look, 71, 35) == 0 and s.samus_x <= 540:
                                best_a = (f, acts, look.em.get_state())
                                break
                            if f < n_hold:
                                a = a_n
                            elif f < jstart:
                                a = a_lb
                            elif f < jstart + jlen:
                                a = a_lba
                            elif s.pose not in _MORPH_POSES:
                                k = f - m_at
                                a = a_lb if k < 0 else (a_d if k in (0, 2) else (a_n if k == 1 else (a_d if k % 2 == 0 else a_l)))
                            elif bf < 0 and s.samus_x <= 586 and 1130 <= s.samus_y <= 1164:
                                a, bf = a_lx, f
                            else:
                                a = a_r if (bf >= 0 and f - bf < 6) else (a_n if (bf >= 0 and f - bf < 52) else a_l)
                            look.step(a)
                            acts.append(a)
        if best_a is None:
            return False
        _, acts_a, snap_a = best_a
        look.em.set_state(snap_a)
        acts_roll: list[np.ndarray] = []
        for _ in range(130):
            if parse_env_state(look, mode="nav").samus_x <= 235:
                break
            look.step(a_l)
            acts_roll.append(a_l)
        snap235 = look.em.get_state()
        for dodge_r, wait_f in ((6, 42), (8, 40), (0, 0)):
            for c9_gap in (14, 16):
                look.em.set_state(snap235)
                tail: list[np.ndarray] = []
                b12 = b10 = b9 = -1
                for df in range(250 if best_b is None else min(250, len(best_b))):
                    s = parse_env_state(look, mode="nav")
                    if s.room_id != rr.ROOM_RED_KIHUNTER or s.health < hp0:
                        break
                    if s.samus_x <= 148:
                        best_b = tail
                        break
                    if read_room_tile_type(look, 72, 12) != 0:
                        if b12 < 0 and s.samus_x <= 229:
                            b12 = df
                        a = _bomb_act(df, b12, dodge_r, wait_f)
                    elif read_room_tile_type(look, 72, 10) != 0:
                        if b10 < 0 and s.samus_x <= 197:
                            b10 = df
                        a = _bomb_act(df, b10, dodge_r, wait_f)
                    else:
                        if b9 < 0 and s.samus_x <= 168:
                            b9 = df
                        a = a_lx if (b9 >= 0 and (df - b9 < 2 or c9_gap <= df - b9 < c9_gap + 2)) else a_l
                    look.step(a)
                    tail.append(a)
    finally:
        look.close()
    if best_b is None:
        return False
    full = acts_a + acts_roll + best_b
    print(f"[{label}] fastcore r72 tunnel: {len(full)}f (c35={len(acts_a)}f)", flush=True)
    for act in full:
        session.step(act, f"{label}_fast_tunnel")
    return True


def play_prkd_red_kihunter_return(session: ControllerSession) -> SuperMetroidState:
    """Row 127 (0xB585 -> 0xB6EE): Red Kihunter Shaft return without Space Jump/Screw Attack."""
    label = "prkd_red_kihunter_return"
    require_room(session, rr.ROOM_RED_KIHUNTER, label)
    env = session.env
    ensure_beam_ready(session, label=label)

    # 1. Fast air-morph onto r72 + rolling c35/c12/c10/c9 tunnel (with reactive fallback).
    if session.state.samus_x > 220 and session.state.samus_y > 1130:
        if not _try_r127_fast_tunnel(session, label=label):
            st = session.state
            play_beam(
                session,
                BeamSpec(
                    room=rr.ROOM_RED_KIHUNTER,
                    guide=((st.samus_x, st.samus_y), (610, 1152), (576, 1161)),
                    chords=("-", "L", "L+A", "L+B", "L+B+A", "D", "D+L", "D+A", "L+D+A"),
                    goal_x=(568, 586), goal_y=(1132, 1166),
                    chunk=2, width=140, jobs=24, tube=80, speed_weight=12.0, no_damage=True, max_frames=85,
                ),
                label=f"{label}_r72_hop",
            )
            _fast_morph(session, move="LEFT", label=f"{label}_morph_r72")
            if session.state.selected_item != 0:
                fast_select_weapon(session, 0, label=f"{label}_beam_r72")
            for row_t, col_t, ax, px in ((71, 35, 580, 540), (72, 12, 228, 200), (72, 10, 196, 166)):
                if read_room_tile_type(env, row_t, col_t) != 0:
                    rr._morph_bomb_through(
                        session, tile_row=row_t, tile_col=col_t, approach_x=ax, direction="LEFT",
                        pass_x=px, label=f"{label}_b{col_t}_fb",
                    )
            for _ in range(180):
                st = check_alive_and_room(session, (rr.ROOM_RED_KIHUNTER,), label=label)
                if st.samus_x <= 148:
                    break
                if st.samus_x > 168:
                    hold(session, 1, "LEFT", reason=f"{label}_to_step")
                    continue
                has_bomb = any((read_wram_u16(env, 0x0C18 + 2 * i) & 0x0F00) == 0x0500 for i in range(5, 10))
                hold(session, 2 if not has_bomb else 1, "LEFT", *(() if has_bomb else ("X",)), reason=f"{label}_b9_bj")
            if session.state.samus_x > 148:
                raise TimeoutError(f"{label}: failed r72->r71 step at ({session.state.samus_x},{session.state.samus_y})")
        hold(session, 2, "UP", "LEFT", reason=f"{label}_unm_crouch")
        for _ in range(8):
            if session.state.pose not in _MORPH_POSES:
                break
            hold(session, 1, "UP", "LEFT", reason=f"{label}_unm_w")
        ensure_beam_ready(session, label=label)

    # 2. Race 3 Kihunter phase shifts (0/16/32f at r71 c9) through leg1+leg2+leg3_fused; fallback split.
    from super_metroid.routes.skills.race import best_line

    b16 = 0x10002 + 2 * (16 * 48 + 7)
    b10 = 0x10002 + 2 * (10 * 48 + 9)
    b09 = 0x10002 + 2 * (9 * 48 + 9)
    cap_r127 = 0x10002 + 2 * (6 * 48 + 14)
    top_watch = ((b16, 1), (b10, 1), (b09, 1), (cap_r127, 0x1000), (0x0915, 4))
    top_reward = (
        (b16, 1, 0, 50.0), (b10, 1, 0, 70.0), (b09, 1, 0, 90.0),
        (cap_r127, 0x1000, 8, 120.0), (cap_r127, 0x1000, 0, 180.0),
    )
    door_chords = _DASH_CLIMB_PUMP + ("U+B+X", "U+B+A+X", "R+B+X", "R+B+A+X", "U+X", "U+A")

    def _run_climb(rs: Any, *, delay_f: int, fused_only: bool) -> None:
        if delay_f:
            hold(rs, delay_f, reason=f"{label}_p{delay_f}")
        s = rs.state
        play_beam(
            rs,
            BeamSpec(
                room=rr.ROOM_RED_KIHUNTER,
                guide=((s.samus_x, s.samus_y), (144, 1055), (140, 968), (44, 960), (38, 918)),
                chords=_DASH_CLIMB_10, goal_x=(20, 56), goal_y=(880, 945),
                chunk=3, width=220, jobs=24, tube=100, speed_weight=14.0, no_damage=True,
                max_frames=180, max_drop=110, miss_cost=14, footing_quota=0.28,
            ),
            label=f"{label}_p{delay_f}_leg1a",
        )
        s = rs.state
        bot_watch = _kihunter_watch(rs.env, s.num_enemies, 680, 1020)
        leg1b2a_spec = BeamSpec(
            room=rr.ROOM_RED_KIHUNTER,
            guide=((s.samus_x, s.samus_y), (40, 888), (145, 891), (204, 830), (200, 755)),
            chords=_DASH_CLIMB_PUMP, goal_x=(164, 232), goal_y=(720, 772),
            chunk=3, width=280, jobs=24, tube=115, speed_weight=14.0, lookahead_segs=2,
            no_damage=True, watch=_WATCH_IFRAMES + bot_watch,
            max_frames=200 if fused_only else 220, max_drop=120, miss_cost=16, footing_quota=0.28,
        )
        try:
            play_beam(rs, leg1b2a_spec, label=f"{label}_p{delay_f}_leg1b2a")
        except TimeoutError:
            if fused_only:
                raise
            play_beam(
                rs,
                replace(
                    leg1b2a_spec, width=320, tube=125,
                    no_damage=(s.health < 125), max_damage=max(0, s.health - 80), energy_weight=6.0, max_frames=300,
                ),
                label=f"{label}_leg1b2a_fb",
            )
        s = rs.state
        hunter_watch = _kihunter_watch(rs.env, s.num_enemies, 420, 960)
        leg2_fused = BeamSpec(
            room=rr.ROOM_RED_KIHUNTER,
            guide=(
                (s.samus_x, s.samus_y),
                (145, 748), (92, 742), (42, 732), (42, 668), (95, 650), (155, 636), (195, 595), (155, 558), (192, 535),
            ),
            chords=_DASH_CLIMB_PUMP, goal_x=(164, 232), goal_y=(505, 554), goal_grounded=False,
            chunk=3, width=300, jobs=24, tube=78, speed_weight=16.0, lookahead_segs=2,
            no_damage=True, watch=_WATCH_IFRAMES + hunter_watch,
            max_frames=230 if fused_only else 260, max_drop=130, miss_cost=18, footing_quota=0.28,
        )
        try:
            play_beam(rs, leg2_fused, label=f"{label}_p{delay_f}_leg2")
        except TimeoutError:
            if fused_only:
                raise
            play_beam(
                rs,
                BeamSpec(
                    room=rr.ROOM_RED_KIHUNTER,
                    guide=((s.samus_x, s.samus_y), (120, 745), (42, 735), (40, 665)),
                    chords=_DASH_CLIMB_PUMP, goal_x=(20, 76), goal_y=(635, 694),
                    chunk=3, width=260, jobs=24, tube=120, speed_weight=12.0, no_damage=True,
                    watch=_WATCH_IFRAMES + hunter_watch, max_frames=260, max_drop=130, miss_cost=18, footing_quota=0.28,
                ),
                label=f"{label}_leg2b",
            )
            s = rs.state
            play_beam(
                rs,
                BeamSpec(
                    room=rr.ROOM_RED_KIHUNTER,
                    guide=((s.samus_x, s.samus_y), (145, 645), (195, 595), (145, 558), (186, 539)),
                    chords=_DASH_CLIMB_PUMP, goal_x=(164, 232), goal_y=(505, 554), goal_grounded=False,
                    chunk=3, width=240, jobs=24, tube=110, speed_weight=14.0, no_damage=True,
                    watch=_WATCH_IFRAMES + hunter_watch, max_frames=200, max_drop=120, miss_cost=16, footing_quota=0.28,
                ),
                label=f"{label}_leg2c",
            )
        s = rs.state
        upper_watch = _kihunter_watch(rs.env, s.num_enemies, 0, 560)
        fused_top = BeamSpec(
            room=rr.ROOM_RED_KIHUNTER,
            guide=(
                (s.samus_x, s.samus_y),
                (204, 496), (200, 460), (150, 452), (102, 452), (56, 436), (56, 392),
                (108, 376), (168, 368), (180, 326), (138, 280), (148, 195), (148, 130), (200, 128), (235, 132),
            ),
            chords=door_chords, goal="door", goal_x=(215, 255), goal_y=(90, 160),
            chunk=3, width=320, jobs=24, tube=80, speed_weight=14.0, lookahead_segs=2, extra_frames=14,
            watch=_WATCH_IFRAMES + upper_watch + top_watch, reward=top_reward,
            no_damage=True, max_frames=310 if fused_only else 360, max_drop=125, miss_cost=18,
            footing_quota=0.26, stall_depths=24 if fused_only else 36,
        )
        try:
            play_door_leg(rs, (fused_top,), rr.ROOM_FIREFLEA, label=f"{label}_p{delay_f}_leg3", keep=10)
            return
        except TimeoutError:
            if fused_only:
                raise
        leg3a_base = BeamSpec(
            room=rr.ROOM_RED_KIHUNTER,
            guide=((s.samus_x, s.samus_y), (204, 496), (200, 460), (140, 448), (58, 434), (58, 392)),
            chords=_DASH_CLIMB_PUMP, goal_x=(24, 96), goal_y=(360, 412), goal_grounded=False,
            chunk=3, width=300, jobs=24, tube=95, speed_weight=12.0, lookahead_segs=2,
            watch=_WATCH_IFRAMES + upper_watch, no_damage=True,
            max_frames=260, max_drop=125, miss_cost=16, footing_quota=0.28,
        )
        try:
            play_beam(rs, leg3a_base, label=f"{label}_leg3a")
        except TimeoutError:
            play_beam(
                rs,
                replace(
                    leg3a_base, no_damage=(s.health < 130), max_damage=max(0, s.health - 80),
                    energy_weight=4.0, width=320, max_frames=340,
                ),
                label=f"{label}_leg3a_wide",
            )
        s = rs.state
        direct_door = BeamSpec(
            room=rr.ROOM_RED_KIHUNTER,
            guide=((s.samus_x, s.samus_y), (112, 376), (168, 368), (180, 326), (138, 250), (148, 195), (148, 130), (200, 128), (235, 132)),
            chords=door_chords, goal="door", goal_x=(215, 255), goal_y=(90, 160),
            chunk=3, width=280, jobs=24, tube=90, speed_weight=14.0, lookahead_segs=2, extra_frames=14,
            watch=_WATCH_IFRAMES + top_watch, reward=top_reward,
            no_damage=True, max_frames=260, max_drop=115, miss_cost=16, footing_quota=0.25,
        )
        try:
            play_door_leg(rs, (direct_door,), rr.ROOM_FIREFLEA, label=f"{label}_door", keep=12)
            return
        except TimeoutError:
            try:
                wide_door = replace(direct_door, no_damage=False, max_damage=max(0, s.health - 80), energy_weight=2.0, width=320, max_frames=340)
                play_door_leg(rs, (wide_door,), rr.ROOM_FIREFLEA, label=f"{label}_door_wide", keep=12)
                return
            except TimeoutError:
                pass
            for row_t, col_t, tx in ((10, 9, 148), (9, 9, 148), (16, 7, 122)):
                if read_room_tile_type(rs.env, row_t, col_t) != 0:
                    rr._shoot_up_until_clear(rs, row_t, col_t, target_x=tx, label=f"{label}_r{row_t:02d}", hop=True)
            s = rs.state
            fb_door = BeamSpec(
                room=rr.ROOM_RED_KIHUNTER,
                guide=((s.samus_x, s.samus_y), (132, 240), (148, 195), (152, 130), (200, 128), (235, 132)),
                chords=_EAST_PUMP_CHORDS + ("U+X", "L+A", "L+B+A"),
                goal="door", goal_x=(215, 255), goal_y=(90, 160),
                chunk=3, width=180, jobs=24, tube=95, no_damage=True,
                max_frames=200, max_drop=110, miss_cost=16, footing_quota=0.25,
            )
            play_door_leg(rs, (fb_door,), rr.ROOM_FIREFLEA, label=f"{label}_door_fb", keep=3)

    hp_climb = session.state.health
    _r127_cost = lambda f, st_end, _n: float(f) + (2500.0 if st_end.health < min(80, hp_climb) else 0.0)
    try:
        best_line(
            session,
            [(f"p{d}", (lambda rs, d_=d: _run_climb(rs, delay_f=d_, fused_only=True))) for d in (0, 16, 32)],
            cost=_r127_cost,
            label=f"{label}_phase_race",
        )
        return session.state
    except TimeoutError:
        _run_climb(session, delay_f=0, fused_only=False)
        return session.state


def play_prkd_fireflea_return(session: ControllerSession) -> SuperMetroidState:
    """Row 128 (0xB6EE -> 0xB510): Lower Norfair Fireflea Room climb without Space Jump."""
    label = "prkd_fireflea_return"
    require_room(session, rr.ROOM_FIREFLEA, label)
    ensure_beam_ready(session, label=label)

    # 1. Fused climb r51 west -> r42 east -> r32 west (continuous airborne walljumps).
    st = session.state
    leg12 = BeamSpec(
        room=rr.ROOM_FIREFLEA,
        guide=((st.samus_x, st.samus_y), (304, 815), (340, 745), (464, 672), (464, 635), (380, 580), (296, 512), (296, 468)),
        chords=_DASH_CLIMB_10_PUMP, goal_x=(270, 340), goal_y=(436, 492),
        chunk=3, width=260, jobs=24, tube=95, speed_weight=14.0, lookahead_segs=2, no_damage=True,
        max_frames=220, max_drop=120, miss_cost=14, footing_quota=0.28, stall_depths=20,
    )
    try:
        play_beam(session, leg12, label=f"{label}_leg12")
    except TimeoutError:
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

    # 2. Fused climb r32 west -> r22 east -> r15 west -> r10 hole (no ceiling projection).
    st = session.state
    leg3_top = BeamSpec(
        room=rr.ROOM_FIREFLEA,
        guide=(
            (st.samus_x, st.samus_y),
            (385, 420), (464, 348), (464, 315), (390, 278), (324, 240), (324, 204),
            (356, 184), (384, 174), (384, 132), (340, 132),
        ),
        chords=_DASH_CLIMB_PUMP + ("L+B+l",), goal_x=(310, 382), goal_y=(95, 144), goal_grounded=False,
        chunk=3, width=280, jobs=24, tube=95, speed_weight=14.0, lookahead_segs=2, no_damage=True,
        max_frames=260, max_drop=120, miss_cost=14, footing_quota=0.28, stall_depths=24,
    )
    try:
        play_beam(session, leg3_top, label=f"{label}_leg3_top")
    except TimeoutError:
        play_beam(
            session,
            BeamSpec(
                room=rr.ROOM_FIREFLEA,
                guide=((st.samus_x, st.samus_y), (385, 420), (464, 348), (464, 315)),
                chords=_DASH_CLIMB_10_PUMP, goal_x=(420, 496), goal_y=(290, 355),
                chunk=3, width=200, jobs=24, tube=105, speed_weight=14.0, no_damage=True,
                max_frames=160, max_drop=120, miss_cost=14, footing_quota=0.28,
            ),
            label=f"{label}_leg3a",
        )
        st = session.state
        play_beam(
            session,
            BeamSpec(
                room=rr.ROOM_FIREFLEA,
                guide=((st.samus_x, st.samus_y), (390, 290), (324, 240), (336, 196)),
                chords=_DASH_CLIMB_PUMP, goal_x=(304, 380), goal_y=(170, 212),
                chunk=3, width=200, jobs=24, tube=100, speed_weight=12.0, no_damage=True,
                max_frames=160, max_drop=120, miss_cost=14, footing_quota=0.28,
            ),
            label=f"{label}_leg3b",
        )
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

    # 3. Sprint west along the top corridor to west door (0xB510) with cap==8/0 + sc>=2 reward.
    # chunk=3 avoids the 2f spin-landing loop-prune while keeping grounded sc>=2 handoff into R129.
    from super_metroid.ram import ADDR_SPEED_COUNTER

    cap_r128 = 0x10002 + 2 * (6 * 48 + 1)
    st = session.state
    door_spec = BeamSpec(
        room=rr.ROOM_FIREFLEA,
        guide=((st.samus_x, st.samus_y), (260, 132), (120, 132), (24, 132)),
        chords=_WEST_PUMP_CHORDS + ("L+B+l",),
        goal="door", goal_x=(12, 48), goal_y=(90, 160),
        chunk=3, width=260, jobs=24, tube=105, speed_weight=16.0, no_damage=True, max_frames=165,
        extra_frames=18,
        watch=((cap_r128, 0x1000), (0x0CCE, 1), (0x0915, 4), (ADDR_SPEED_COUNTER, 256)),
        reward=(
            (cap_r128, 0x1000, 8, 160.0),
            (cap_r128, 0x1000, 0, 240.0),
            (ADDR_SPEED_COUNTER, 256, 2, 40.0),
        ),
    )
    r129_bonus = lambda st_end: (
        (60.0 if (st_end.vertical_direction == 0 and st_end.samus_y == 395) else 0.0)
        + (45.0 if st_end.speed_counter >= 2 else (15.0 if st_end.speed_counter == 1 else 0.0))
    )
    try:
        return play_door_leg(session, (door_spec,), rr.ROOM_SPRING_BALL_MAZE, label=f"{label}_door", keep=24, exit_bonus=r129_bonus)
    except TimeoutError:
        door_wide = replace(door_spec, width=280, max_frames=240, no_damage=False, max_damage=20, energy_weight=4.0)
        return play_door_leg(session, (door_wide,), rr.ROOM_SPRING_BALL_MAZE, label=f"{label}_door_w", keep=24, exit_bonus=r129_bonus)


def play_prkd_spring_ball_maze_return(session: ControllerSession) -> SuperMetroidState:
    """Row 129 (0xB510 -> 0xB656): Spring Ball Maze west shaft climb without Space Jump."""
    label = "prkd_spring_ball_maze_return"
    require_room(session, rr.ROOM_SPRING_BALL_MAZE, label)
    ensure_beam_ready(session, label=label)

    # If entering airborne/spinning from R128 (e.g. y=380, vd=2, sc=2), unspin-land onto y=395
    # facing left so the spike crossing keeps momentum cleanly.
    if session.state.vertical_direction != 0:
        for k in range(16):
            st_e = session.state
            if st_e.vertical_direction == 0 and st_e.samus_y >= 390:
                break
            hold(session, 1, "LEFT", "B", *(("L",) if k == 0 else ()), reason=f"{label}_entry_land")

    # 1. Cross west over spikes with arm pumps to the west shaft base (c7..11, y~380..440).
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=rr.ROOM_SPRING_BALL_MAZE,
            guide=((st.samus_x, st.samus_y), (350, 415), (240, 420), (144, 410)),
            chords=_WEST_PUMP_CHORDS, goal_x=(105, 185), goal_y=(340, 445),
            chunk=3, width=220, jobs=24, tube=115, speed_weight=10.0, no_damage=True, max_frames=160,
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


def _try_r130_fast_corridor(session: ControllerSession, *, label: str) -> bool:
    """Fastcore 3-stage corridor + r44 air-morph drop (u56->o51->u46->o41->r44 x<=388)."""
    import numpy as np
    from retro_harness.actions import snes_action
    from super_metroid.dev.common import make_search_env, state_backend

    if not hasattr(session, "env"):
        return False
    saved = session.env.em.get_state()
    hp0 = session.state.health
    backend = state_backend(saved)
    look = make_search_env(backend=backend, skip_dsp=(backend == "snes9x"))

    a_lb = snes_action("LEFT", "B")
    a_lbl = snes_action("LEFT", "B", "L")
    a_lba = snes_action("LEFT", "B", "A")
    a_l = snes_action("LEFT")
    a_d = snes_action("DOWN")
    a_a = snes_action("A")
    a_ld = snes_action("LEFT", "DOWN")
    a_n = snes_action()

    def u16(addr: int) -> int:
        r = look.get_ram()
        return int(r[addr]) | (int(r[addr + 1]) << 8)

    best_acts: list[np.ndarray] | None = None
    best_key: tuple[int, int] | None = None
    best_hp = 0
    try:
        look.reset()
        # Stage 1: f=0 -> clear c51 (x<=808, y<=624) with short hops.
        s1_cands: list[tuple[int, int, int, list[np.ndarray], bytes]] = []
        seen1: set[tuple[int, int, int]] = set()
        for drop_j in (0, 1):
            for j1_x in (888, 876, 864, 852, 842):
                for j1_len in (12, 16, 20, 24):
                    look.em.set_state(saved)
                    acts: list[np.ndarray] = []
                    did_dj = jumped = False
                    for _ in range(118):
                        hp = u16(0x09C2)
                        if hp < hp0 - 10 or u16(0x079B) != rr.ROOM_THREE_MUSKETEERS:
                            break
                        sx, sy, vd = u16(0x0AF6), u16(0x0AFA), u16(0x0B36)
                        if sx <= 808 and sy <= 624:
                            k = (len(acts) // 2, sx // 8, hp)
                            if k not in seen1:
                                seen1.add(k)
                                s1_cands.append((len(acts), hp0 - hp, sy, acts, look.em.get_state()))
                            break
                        if drop_j and not did_dj and sx <= 964 and vd == 0:
                            did_dj = True
                            for _ in range(drop_j * 2):
                                look.step(a_lba)
                                acts.append(a_lba)
                            continue
                        if not jumped and sx <= j1_x and vd == 0 and sy >= 680:
                            jumped = True
                            for _ in range(j1_len):
                                look.step(a_lba)
                                acts.append(a_lba)
                                if u16(0x0AF6) <= 808 and u16(0x0AFA) <= 624:
                                    break
                            continue
                        a = a_lbl if (vd == 0 and (len(acts) & 1)) else a_lb
                        look.step(a)
                        acts.append(a)
        if not s1_cands:
            return False
        s1_cands.sort(key=lambda t: (t[0] + 2 * t[1], -t[2]))

        # Stage 2: dry r45 sprint under c46 -> short hop cleanly over c41 (x<=646, y<=624).
        s2_cands: list[tuple[int, int, list[np.ndarray], bytes]] = []
        seen2: set[tuple[int, int, int]] = set()
        for _f1, _d1, _y1, acts1, snap1 in s1_cands[:10]:
            for j2_x in (732, 720, 708, 696, 686):
                for j2_len in (12, 16, 20, 24):
                    look.em.set_state(snap1)
                    acts = list(acts1)
                    jumped = False
                    for _ in range(108):
                        hp = u16(0x09C2)
                        if hp < hp0 - 12 or u16(0x079B) != rr.ROOM_THREE_MUSKETEERS:
                            break
                        sx, sy, vd = u16(0x0AF6), u16(0x0AFA), u16(0x0B36)
                        if sx <= 646 and sy <= 624:
                            k = (len(acts) // 2, sx // 6, hp)
                            if k not in seen2:
                                seen2.add(k)
                                s2_cands.append((len(acts), hp0 - hp, acts, look.em.get_state()))
                            break
                        if not jumped and sx <= j2_x and vd == 0 and sy >= 680:
                            jumped = True
                            for _ in range(j2_len):
                                look.step(a_lba)
                                acts.append(a_lba)
                                if u16(0x0AF6) <= 646 and u16(0x0AFA) <= 624:
                                    break
                            continue
                        a = a_lbl if (vd == 0 and (len(acts) & 1)) else a_lb
                        look.step(a)
                        acts.append(a)
        if not s2_cands:
            return False
        s2_cands.sort(key=lambda t: (t[0] + 2 * t[1], t[0]))

        # Stage 3: air-morph drop through c36..c40 shaft into r44 tunnel to x<=388.
        for f2, _d2, acts2, snap2 in s2_cands[:12]:
            for air_f in range(10, 22, 2):
                for seq in ((a_d, a_a, a_ld, a_ld), (a_d, a_a, a_ld, a_ld, a_ld, a_ld), (a_d, a_n, a_d, a_ld, a_ld)):
                    look.em.set_state(snap2)
                    tail: list[np.ndarray] = []
                    for _ in range(air_f):
                        look.step(a_lb)
                        tail.append(a_lb)
                    for a in seq:
                        look.step(a)
                        tail.append(a)
                    lim = 88 if best_key is None else min(88, best_key[1] - f2 - len(tail) + 12)
                    ok = False
                    for step_i in range(max(1, lim)):
                        look.step(a_l)
                        tail.append(a_l)
                        sx, sy = u16(0x0AF6), u16(0x0AFA)
                        if sx <= 388 and sy >= 695:
                            ok = True
                            break
                        if step_i == 28 and sx > 572:
                            break
                    if ok:
                        hp = u16(0x09C2)
                        tot = f2 + len(tail)
                        dmg = hp0 - hp
                        key = (tot + (6 if hp < 88 else 3) * dmg, tot)
                        if best_key is None or key < best_key:
                            best_key = key
                            best_acts = acts2 + tail
                            best_hp = hp
    finally:
        look.close()

    if best_acts is None:
        return False
    print(f"[{label}] fastcore corridor + r44 drop: {len(best_acts)}f (E={best_hp}, dmg={hp0 - best_hp})", flush=True)
    for act in best_acts:
        session.step(act, f"{label}_fast_corridor")
    return True


def play_prkd_three_musketeers_return(session: ControllerSession) -> SuperMetroidState:
    """Row 130 (0xB656 -> 0xAD5E): Three Musketeers' Room without Space Jump/Screw Attack."""
    from super_metroid.routes.skills.race import best_line

    label = "prkd_three_musketeers_return"
    require_room(session, rr.ROOM_THREE_MUSKETEERS, label)
    ensure_beam_ready(session, label=label)

    # 1-2. Fastcore 3-stage corridor + r44 air-morph drop (falls back to 4-hop beams if needed).
    if not _try_r130_fast_corridor(session, label=label):
        east_chords = with_pumps(("B", "L+B", "R+B", "B+A", "L+B+A", "R+B+A", "L+B+X", "L+B+A+X", "-", "L", "R", "A"))
        hops = (
            ("u56", ((945, 655), (896, 668), (856, 668)), (836, 886), (635, 708), 100),
            ("o51", ((848, 592), (792, 592)), (756, 802), (555, 628), 120),
            ("u46", ((784, 668), (744, 672), (696, 672)), (680, 728), (645, 708), 120),
        )
        for hop_name, pts, gx, gy, mf in hops:
            st = session.state
            hop_spec = BeamSpec(
                room=rr.ROOM_THREE_MUSKETEERS, guide=((st.samus_x, st.samus_y),) + pts,
                chords=east_chords, goal_x=gx, goal_y=gy, chunk=3, width=160, jobs=24,
                tube=115, speed_weight=12.0, no_damage=False, max_damage=8, energy_weight=3.0, max_frames=mf,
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
        st = session.state
        o41_morph = BeamSpec(
            room=rr.ROOM_THREE_MUSKETEERS,
            guide=((st.samus_x, st.samus_y), (684, 592), (618, 592), (586, 680), (540, 713)),
            chords=east_chords + ("D", "L+D", "L+D+A", "L+B+D"),
            goal_x=(510, 578), goal_y=(700, 720), chunk=3, width=200, jobs=24,
            tube=125, speed_weight=12.0, no_damage=False, max_damage=28, energy_weight=2.0, max_frames=165,
        )
        try:
            play_beam(session, o41_morph, label=f"{label}_o41_morph")
        except TimeoutError:
            st = session.state
            play_beam(
                session,
                BeamSpec(
                    room=rr.ROOM_THREE_MUSKETEERS, guide=((st.samus_x, st.samus_y), (684, 592), (624, 592)),
                    chords=east_chords, goal_x=(596, 646), goal_y=(555, 635), chunk=3, width=180, jobs=24,
                    tube=125, no_damage=False, max_damage=35, energy_weight=3.0, max_frames=160,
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

    cap_r130 = 0x10002 + 2 * (6 * 64 + 17)
    r10_chords = _DASH_CLIMB + ("U+B+X", "U+B+A+X", "U+X", "U+A+X", "L+B+X", "L+B+A+X", "L+X")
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
    cap_watch = ((cap_r130, 0x1000), (0x0CCE, 1), (0x0915, 4))
    cap_reward = ((cap_r130, 0x1000, 8, 180.0), (cap_r130, 0x1000, 0, 260.0))

    exit_floor, boost_floor = 50, 135  # Keep E>=95 into R142 Kraid so Kraid exits E>=160 & R158 Botwoon enters E>=100.

    def _play_r10(ps: RolloutSession, *, allow_damage: bool, emergency: bool = False) -> None:
        st_r = ps.state
        top_kh = _kihunter_watch(ps.env, st_r.num_enemies, 180, 340)
        can_boost = allow_damage and st_r.health >= boost_floor
        r10_spec = BeamSpec(
            room=rr.ROOM_THREE_MUSKETEERS,
            guide=((st_r.samus_x, st_r.samus_y), (360, 255), (384, 232), (384, 175), (352, 136)),
            chords=r10_chords, goal_x=(315, 362), goal_y=(95, 142),
            chunk=3, width=280, jobs=24, tube=110, speed_weight=14.0,
            watch=r10_watch + top_kh + _WATCH_IFRAMES, reward=r10_reward,
            no_damage=(not can_boost), max_damage=(min(55, st_r.health - exit_floor) if can_boost else 0),
            energy_weight=0.5, max_frames=260, max_drop=120, miss_cost=14, footing_quota=0.28,
        )
        try:
            play_beam(ps, r10_spec, label=f"{label}_r10")
        except TimeoutError:
            if st_r.health >= exit_floor + 12:
                try:
                    play_beam(
                        ps,
                        replace(r10_spec, no_damage=False, max_damage=min(12, st_r.health - exit_floor), energy_weight=8.0, max_frames=280),
                        label=f"{label}_r10_chip",
                    )
                    return
                except TimeoutError:
                    pass
            min_hp = 16 if emergency else boost_floor
            if not allow_damage or st_r.health < min_hp:
                raise
            md_r10 = min(60, max(1, st_r.health - (15 if emergency else exit_floor)))
            play_beam(
                ps,
                replace(r10_spec, no_damage=False, max_damage=md_r10, energy_weight=2.0, max_frames=280),
                label=f"{label}_r10_wide",
            )

    # 3. Try fused Chimneys 1-2 -> Chimney 3 + r10(+door) on a rollout first; keep E>=33 for R140 Super drops.
    _climb_cost = lambda f, st_end, _n: float(f) + (2500.0 if st_end.health < exit_floor else 0.0)

    def _run_c12_fused_to_r10(rs_top: RolloutSession) -> None:
        st0 = rs_top.state
        kh12 = _kihunter_watch(rs_top.env, st0.num_enemies, 320, 580)
        play_beam(
            rs_top,
            BeamSpec(
                room=rr.ROOM_THREE_MUSKETEERS,
                guide=(
                    (st0.samus_x, st0.samus_y),
                    (350, 625), (296, 610), (296, 540),
                    (324, 515), (364, 515), (392, 496), (392, 412), (370, 384),
                ),
                chords=_DASH_CLIMB, goal_x=(342, 380), goal_y=(356, 396),
                chunk=3, width=280, jobs=24, tube=115, speed_weight=14.0, lookahead_segs=2,
                watch=_WATCH_IFRAMES + kh12, no_damage=True, max_frames=260,
                max_drop=120, miss_cost=14, footing_quota=0.28,
            ),
            label=f"{label}_c12_fused",
        )

        def _cand_r25_c3_r10(rs: RolloutSession) -> None:
            s0 = rs.state
            kh3 = _kihunter_watch(rs.env, s0.num_enemies, 220, 420)
            play_beam(
                rs,
                BeamSpec(
                    room=rr.ROOM_THREE_MUSKETEERS,
                    guide=((s0.samus_x, s0.samus_y), (336, 390), (304, 390)),
                    chords=_DASH_CLIMB, goal_x=(284, 330), goal_y=(356, 398),
                    chunk=2, width=180, jobs=24, tube=90, speed_weight=14.0,
                    watch=_WATCH_IFRAMES + kh3, no_damage=True, max_frames=130,
                ),
                label=f"{label}_r25_cross",
            )
            s1 = rs.state
            play_beam(
                rs,
                BeamSpec(
                    room=rr.ROOM_THREE_MUSKETEERS,
                    guide=((s1.samus_x, s1.samus_y), (296, 340), (296, 284), (324, 256)),
                    chords=_DASH_CLIMB, goal_x=(308, 356), goal_y=(235, 266),
                    chunk=2, width=220, jobs=24, tube=105, speed_weight=14.0,
                    watch=_WATCH_IFRAMES + kh3, no_damage=True, max_frames=140,
                    max_drop=120, miss_cost=14, footing_quota=0.28,
                ),
                label=f"{label}_c3_clean",
            )
            _play_r10(rs, allow_damage=(rs.state.health >= boost_floor))

        def _cand_c3_r10_direct(rs: RolloutSession) -> None:
            s0 = rs.state
            kh3 = _kihunter_watch(rs.env, s0.num_enemies, 220, 420)
            allow_boost = s0.health >= boost_floor
            play_beam(
                rs,
                BeamSpec(
                    room=rr.ROOM_THREE_MUSKETEERS,
                    guide=((s0.samus_x, s0.samus_y), (336, 385), (296, 368), (296, 284), (324, 256)),
                    chords=_DASH_CLIMB, goal_x=(310, 356), goal_y=(235, 266),
                    chunk=2, width=240, jobs=24, tube=110, speed_weight=14.0,
                    watch=_WATCH_IFRAMES + kh3, no_damage=(not allow_boost),
                    max_damage=(min(55, s0.health - exit_floor) if allow_boost else 0), energy_weight=0.5,
                    max_frames=185, max_drop=120, miss_cost=14, footing_quota=0.28,
                ),
                label=f"{label}_c3_direct",
            )
            _play_r10(rs, allow_damage=(rs.state.health >= boost_floor))

        def _cand_c3_r10_fused(rs: RolloutSession) -> None:
            s0 = rs.state
            kh3 = _kihunter_watch(rs.env, s0.num_enemies, 180, 420)
            allow_boost = s0.health >= boost_floor
            play_beam(
                rs,
                BeamSpec(
                    room=rr.ROOM_THREE_MUSKETEERS,
                    guide=(
                        (s0.samus_x, s0.samus_y), (340, 385), (296, 360), (296, 284),
                        (320, 264), (360, 255), (384, 240), (384, 175), (356, 136),
                    ),
                    chords=r10_chords, goal_x=(315, 376), goal_y=(95, 142),
                    chunk=3, width=280, jobs=24, tube=95, speed_weight=14.0, lookahead_segs=2,
                    watch=r10_watch + kh3 + _WATCH_IFRAMES, reward=r10_reward,
                    no_damage=(not allow_boost), max_damage=(min(55, s0.health - exit_floor) if allow_boost else 0),
                    energy_weight=0.5, max_frames=280, max_drop=130, miss_cost=16, footing_quota=0.28, stall_depths=24,
                ),
                label=f"{label}_c3_r10_fused",
            )

        best_line(
            rs_top,
            (
                ("r25_c3_r10", _cand_r25_c3_r10),
                ("c3_r10_direct", _cand_c3_r10_direct),
                ("c3_r10_fused", _cand_c3_r10_fused),
            ),
            cost=_climb_cost,
            label=f"{label}_c3_race",
        )

    c3_done = False
    try:
        best_line(session, (("c12_fused_to_r10", _run_c12_fused_to_r10),), cost=_climb_cost, label=f"{label}_c12_try")
        c3_done = True
    except TimeoutError:
        c3_done = False

    if not c3_done:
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
        st_c2 = session.state
        c2_cands = []
        for c2_tag, delay_f, gx, gy, nodmg_c2, md_c2, w_c2 in (
            ("chimney2_hi", 0, (346, 380), (356, 384), True, 0, 220),
            ("chimney2", 0, (346, 380), (365, 396), True, 0, 220),
            ("chimney2_p8", 8, (346, 380), (365, 396), True, 0, 220),
            ("chimney2_p16", 16, (346, 380), (365, 396), True, 0, 220),
            ("chimney2_p24", 24, (346, 380), (365, 396), True, 0, 220),
            ("chimney2_p32", 32, (346, 380), (365, 396), True, 0, 220),
            ("chimney2_p40", 40, (346, 380), (365, 396), True, 0, 220),
            ("chimney2_wide", 0, (346, 380), (365, 396), False, min(60, max(0, st_c2.health - exit_floor)), 260),
        ):
            def _make_fb(tag=c2_tag, df=delay_f, gx_=gx, gy_=gy, nd=nodmg_c2, md=md_c2, w_=w_c2):
                def _run(rs: RolloutSession) -> None:
                    for _ in range(df):
                        if nd and rs.state.health < st_c2.health:
                            raise TimeoutError(f"{tag}: phase-shift dmg")
                        hold(rs, 1, *(("LEFT",) if rs.state.samus_x > 304 else ()), reason=f"{tag}_shift")
                    sc = rs.state
                    kh23 = _kihunter_watch(rs.env, sc.num_enemies, 220, 560)
                    play_beam(
                        rs,
                        BeamSpec(
                            room=rr.ROOM_THREE_MUSKETEERS,
                            guide=((sc.samus_x, sc.samus_y), (345, 515), (392, 492), (392, 412), (374, 392)),
                            chords=_DASH_CLIMB, goal_x=gx_, goal_y=gy_,
                            chunk=2, width=w_, jobs=24, tube=110, speed_weight=12.0, watch=_WATCH_IFRAMES + kh23,
                            no_damage=nd, max_damage=md, energy_weight=6.0,
                            max_frames=185 if nd else 240, max_drop=120, miss_cost=14, footing_quota=0.28,
                        ),
                        label=f"{label}_{tag}",
                    )
                    s3 = rs.state
                    boost3 = s3.health >= boost_floor
                    play_beam(
                        rs,
                        BeamSpec(
                            room=rr.ROOM_THREE_MUSKETEERS,
                            guide=((s3.samus_x, s3.samus_y), (336, 385), (296, 368), (296, 284), (324, 256)),
                            chords=_DASH_CLIMB, goal_x=(310, 356), goal_y=(235, 266),
                            chunk=2, width=220, jobs=24, tube=110, speed_weight=12.0,
                            watch=_WATCH_IFRAMES + kh23, no_damage=(not boost3 and nd),
                            max_damage=(min(55, s3.health - exit_floor) if boost3 else (md if not nd else 0)),
                            energy_weight=0.5, max_frames=185, max_drop=120, miss_cost=14, footing_quota=0.28,
                        ),
                        label=f"{label}_{tag}_c3",
                    )
                    _play_r10(rs, allow_damage=(not nd or rs.state.health >= boost_floor), emergency=(not nd))
                return _run
            c2_cands.append((c2_tag, _make_fb()))
        best_line(session, c2_cands, cost=_climb_cost, label=f"{label}_c23_fb")

    if session.state.room_id == rr.ROOM_SINGLE_CHAMBER:
        return session.state
    # 4. Top-west blue door exit: allow 1 controlled -50 Ki-Hunter boost straight left when E>=83.
    st = session.state
    can_dboost = st.health >= boost_floor
    door_spec = BeamSpec(
        room=rr.ROOM_THREE_MUSKETEERS,
        guide=((st.samus_x, st.samus_y), (312, 139), (272, 139)),
        chords=with_pumps(("B", "L+B", "L+B+A", "L+B+X", "L+B+A+X", "L+A+X", "R+B", "L", "A")),
        goal="door", goal_x=(260, 295), goal_y=(90, 160),
        chunk=2, width=160, jobs=24, tube=85, speed_weight=14.0,
        no_damage=(not can_dboost), max_damage=(min(55, st.health - exit_floor) if can_dboost else 0),
        energy_weight=0.4, max_frames=120, extra_frames=14,
        watch=cap_watch + _WATCH_IFRAMES, reward=cap_reward,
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
