"""Super Norfair v1.1 HELL Mode RBO Act 2 skills (Brinstar Core & Early Power Bombs).

Covers Green Brinstar Main Shaft (0x9AD9) through Red Tower (0xA253):
- R27: Main Shaft -> Early Supers Room (0x9AD9 -> 0x9BC8, straight drop with M>=5)
- R28: Early Supers mockball + Super pickup (5S) -> Main Shaft (0x9BC8 -> 0x9AD9)
- R29: Main Shaft SFS clip through y=1696 PB floor -> Beetom Room (0x9AD9 -> 0x9FE5)
- R30: Beetom Room -> Etecoon Energy Tank Room (0x9FE5 -> 0xA011)
- R31: Etecoon Energy Tank (299/299 HP full heal!) -> Etecoon Super Room (0xA011 -> 0xA051)
- R32: Etecoon Super Missile (10S) -> Etecoon Energy Tank Room (0xA051 -> 0xA011)
- R33: Etecoon Energy Tank Room -> Main Shaft (0xA011 -> 0x9AD9)
- R34: Main Shaft self-door -> Main Shaft Power Bomb (5PB) (0x9AD9 -> 0x9AD9)
- R35: Main Shaft -> Dachora Room (0x9AD9 -> 0x9CB3, PB floor + climb + Super door)
- R36: Dachora Room -> Big Pink (0x9CB3 -> 0x9D19)
- R37: Big Pink Charge Beam -> Green Hill Zone (0x9D19 -> 0x9E52)
- R38: Green Hill Zone -> Noob Bridge (0x9E52 -> 0x9FBA)
- R39: Noob Bridge -> Red Tower (0x9FBA -> 0xA253)
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any, Callable

import numpy as np

from retro_harness.fastcore.pool import SearchContext, get_pool
from super_metroid.dev.common import (
    SearchEnvFactory,
    env_rom_path,
    rollout_jobs,
    state_backend,
)
from super_metroid.ram import (
    ADDR_COLLECTED_BEAMS,
    ADDR_MAX_HEALTH,
    ADDR_MAX_POWER_BOMBS,
    ADDR_MAX_SUPER_MISSILES,
    SuperMetroidState,
    parse_env_state,
)
from super_metroid.routes.controller_common import hold, require_room
from super_metroid.routes.rooms.room_ids import (
    ROOM_BIG_PINK,
    ROOM_DACHORA,
    ROOM_GHZ,
    ROOM_GREEN_MAIN_SHAFT,
    ROOM_NOOB,
    ROOM_RED_TOWER,
)
from super_metroid.routes.runtime import ControllerSession
from super_metroid.routes.skills.beam import BeamSpec, chord, play_beam, play_door_leg
from super_metroid.routes.skills.tas_follow import (
    Follow,
    Replay,
    Seed,
    TasRoom,
    _follow,
    _live,
    _replay,
    _seeds_from,
    _u16,
    _wram,
    cost,
    pad_action,
    play_tas_room,
)
from super_metroid.routes.sniq_any.slices import (
    FAST_CHORDS,
    FAST_SHIFTS,
    _approach_tas_room,
    _clean_ref,
    _try_direct_replay,
    detect_message_box,
    follow_sniq_leg,
    load_row_slice,
    load_slice_rows,
)
from super_metroid.routes.super_norfair_rbo.opening import wait_sn_message

ROOM_EARLY_SUPERS = 0x9BC8
ROOM_BRINSTAR_RESERVE = 0x9C07
ROOM_BEETOM = 0x9FE5
ROOM_ETECOON_ETANK = 0xA011
ROOM_ETECOON_SUPER = 0xA051

_CHORDS = FAST_CHORDS + ("D+L", "D+R")


def _door_accept(room: int, door: int, *, min_energy: int = 1, check=None):
    def _pred(env) -> bool:
        st = parse_env_state(env, mode="nav")
        if st.room_id != room or st.door_def_ptr != door or st.health < min_energy:
            return False
        return True if check is None else bool(check(st))
    return _pred


def follow_sn_pickup_leg(
    session: ControllerSession,
    row: int,
    room: int,
    dest: int,
    label: str,
    *,
    pickup_addr: int,
    pickup_rise: int,
    approach_width: int = 80,
    approach_per_cell: int = 8,
    approach_near: float = 48.0,
    exit_width: int = 80,
    exit_per_cell: int = 8,
    exit_near: float = 24.0,
    chords: tuple[str, ...] = _CHORDS,
    shifts: tuple[int, ...] = FAST_SHIFTS,
    strip_select: bool = False,
    gap_weight: float = 2.0,
    door_limit: int = 32,
    accept: Callable[[Any], bool] | None = None,
) -> SuperMetroidState:
    """Super Norfair 3-phase Clean pickup skill: approach -> wait_sn_message -> exit."""
    require_room(session, room, label)
    env = getattr(session, "env", None)
    if env is None:
        raise RuntimeError(f"{label}: requires an emulator session (.env)")

    rows = load_slice_rows(row, room)
    box_start, box_end = detect_message_box(rows)
    pre_ref = _approach_tas_room(room, rows[: box_start + 1], sanitize=True, strip_select=strip_select)
    goal_tau = len(pre_ref.states) - 1

    start = env.em.get_state()
    backend = state_backend(start)
    env.data.update_ram()
    need = _u16(_wram(env), pickup_addr) + pickup_rise

    approach_actions: np.ndarray | None = None
    if cost(_live(env)[0], pre_ref.states[0]) <= 16.0:
        for shift in (0, 1, -1, 2):
            env.em.set_state(start)
            pad_seq = (
                [pre_ref.raw_pads[0]] * (-shift) + list(pre_ref.raw_pads)
                if shift < 0 else list(pre_ref.raw_pads[shift:])
            )
            used = []
            for p in pad_seq:
                act = pad_action(p)
                env.em.set_button_mask(act, 0)
                env.em.step()
                used.append(act)
                env.data.update_ram()
                if _u16(_wram(env), pickup_addr) >= need:
                    approach_actions = np.stack(used)
                    break
            if approach_actions is not None:
                break
        env.em.set_state(start)
        env.data.update_ram()

    if approach_actions is None:
        step = Follow(
            goal=goal_tau,
            near=approach_near,
            chunk=2,
            width=approach_width,
            per_cell=approach_per_cell,
            shifts=shifts,
            chords=chords,
            max_frames=len(pre_ref.raw_pads) + 120,
            stall=120,
            pickups=((goal_tau, pickup_addr, need),),
        )
        n_jobs = rollout_jobs(backend, 0)
        skip_dsp = backend == "snes9x"
        rom_path = env_rom_path(env)
        pool_key = (backend, skip_dsp) if rom_path is None else (backend, skip_dsp, rom_path)
        pool, owned = get_pool(
            pool_key,
            n_jobs,
            SearchEnvFactory(backend, skip_dsp=skip_dsp, rom_path=rom_path),
        )
        hits: list[tuple] = []
        furthest = 0
        try:
            with SearchContext(pre_ref) as (ctx_id, ctx_path):
                seeds = [Seed(start, 0, np.zeros((0, 12), dtype=np.int8))]
                hits, furthest = _follow(pool, ctx_id, ctx_path, seeds, pre_ref, step, backend)
                if not hits:
                    looser = replace(
                        step,
                        near=approach_near + 24.0,
                        width=approach_width + 60,
                        per_cell=approach_per_cell + 6,
                    )
                    hits, furthest = _follow(pool, ctx_id, ctx_path, seeds, pre_ref, looser, backend)
        finally:
            if owned:
                pool.close()
                pool.join()
            env.em.set_state(start)
            env.data.update_ram()

        if not hits:
            raise TimeoutError(f"{label}: approach to pickup stalled at {furthest}/{len(pre_ref.states)}")
        approach_actions = hits[0][2]

    # Phase 1: commit pickup approach.
    for action in approach_actions:
        session.step(action, f"{label}_approach")
    env.data.update_ram()
    if _u16(_wram(env), pickup_addr) < need:
        raise RuntimeError(f"{label}: approach finished without collecting item (0x{pickup_addr:04X})")

    # Phase 2: Super Norfair fast message box dismissal (requires B press).
    wait_sn_message(session, label=f"{label}_msg")

    # Phase 3: follow the post-message-box slice cleanly to the exit door.
    post_rows = rows[box_end + 1 :]
    post_ref = _clean_ref(
        TasRoom.from_rows(room, post_rows),
        sanitize=True,
        strip_select=strip_select,
    )
    if _try_direct_replay(session, post_ref, dest, f"{label}_exit", accept=accept):
        return session.state
    play_tas_room(
        session,
        post_ref,
        (
            Follow(
                goal=None,
                near=exit_near,
                chunk=2,
                width=exit_width,
                per_cell=exit_per_cell,
                shifts=shifts,
                chords=chords,
                max_frames=len(post_ref.raw_pads) + 140,
                stall=120,
                retries=((exit_near + 12.0, exit_width + 60, exit_per_cell + 6),),
            ),
        ),
        dest=dest,
        label=f"{label}_exit",
        gap_weight=gap_weight,
        join=8,
        door_limit=door_limit,
        accept=accept,
    )
    return session.state


def play_sn_main_shaft_to_early_supers(session: ControllerSession) -> SuperMetroidState:
    """R27: Green Brinstar Main Shaft (0x9AD9 -> 0x9BC8) straight drop with M >= 5."""
    from super_metroid.routes.rooms.brinstar.early_supers import play_main_shaft_to_early_supers

    require_room(session, ROOM_GREEN_MAIN_SHAFT, "sn_rbo_main_shaft_to_early_supers")
    play_main_shaft_to_early_supers(session)
    return session.state


def play_sn_early_supers_pickup(session: ControllerSession) -> SuperMetroidState:
    """R28: Early Supers Room (0x9BC8 -> 0x9AD9) mockball + Super pickup (5S) + exit."""
    from super_metroid.routes.rooms.brinstar.big_pink import _Lab
    from super_metroid.routes.rooms.brinstar.early_supers import (
        _collect_supers,
        _mockball,
    )

    label = "sn_rbo_early_supers"
    require_room(session, ROOM_EARLY_SUPERS, label)
    env = session.env
    lab = _Lab(env)
    entry = lab.blob()
    try:
        _mockball(lab)
        _collect_supers(lab)
        collect_acts = list(lab.actions)
    finally:
        lab.restore(entry)
    for act in collect_acts:
        session.step(act, f"{label}_collect")

    wait_sn_message(session, label=f"{label}_msg")

    west_cap = 0x10002 + 2 * (22 * 48 + 1)
    st2 = session.state
    play_door_leg(session, (BeamSpec(
        room=ROOM_EARLY_SUPERS,
        guide=((st2.samus_x, st2.samus_y), (70, 140), (71, 235), (66, 327), (49, 383), (20, 395)),
        chords=(
            "D", "D+X", "L", "R", "L+B", "L+B+X", "L+B+A+X",
            "L+A+X", "L+X", "L+A", "L+B+A", "U", "A", "X", "-",
        ),
        goal="door",
        goal_x=(0, 42),
        goal_y=(370, 415),
        chunk=2,
        width=200,
        per_cell=20,
        tube=76.0,
        speed_weight=10.0,
        max_frames=180,
        extra_frames=6,
        max_damage=24,
        watch=((west_cap, 0x1000), (0x0CCE, 1), (0x0A1C, 1)),
        reward=((west_cap, 0x1000, 8, 80.0), (west_cap, 0x1000, 0, 140.0), (0x0CCE, 1, 1, 15.0)),
    ),), ROOM_GREEN_MAIN_SHAFT, label=f"{label}_exit", keep=4, settle_frames=260)
    return session.state


def play_sn_main_shaft_to_dachora_direct(session: ControllerSession) -> SuperMetroidState:
    """R29: Green Brinstar Main Shaft (0x9AD9 -> 0x9CB3) col-4 straight drop + 1 Super."""
    label = "sn_rbo_main_shaft_to_dachora_direct"
    require_room(session, ROOM_GREEN_MAIN_SHAFT, label)
    if session.state.super_missiles < 1:
        raise RuntimeError(f"{label}: need >=1 Super to open Dachora red door")
    before_s = session.state.super_missiles
    fired = False
    for f in range(560):
        st = session.state
        if st.room_id == ROOM_DACHORA and st.game_state == 8 and not st.door_transition:
            return st
        if st.room_id != ROOM_GREEN_MAIN_SHAFT or st.game_state != 8 or st.door_transition:
            hold(session, 1, "RIGHT", "B", reason=f"{label}_door_ride")
            continue
        x, y = st.samus_x, st.samus_y
        if y >= 1570:
            if (
                not fired
                and st.super_missiles == before_s
                and st.selected_item == 2
                and y >= 1650
                and x >= 80
                and st.facing_right
                and f % 2 == 0
            ):
                hold(session, 1, "RIGHT", "B", "X", reason=f"{label}_fire_super")
                if session.state.super_missiles < before_s:
                    fired = True
            else:
                btns = ["RIGHT", "B"]
                if not fired and st.selected_item != 2 and f % 2 == 0:
                    btns.append("SELECT")
                elif fired and st.selected_item != 0:
                    btns.append("Y")
                hold(session, 1, *btns, reason=f"{label}_dash_in")
        else:
            tx = 96 if y < 1205 else 72
            btns = []
            if x > tx + 3:
                btns.extend(["LEFT", "B"])
            elif x < tx - 3:
                btns.extend(["RIGHT", "B"])
            if st.selected_item != 2 and f % 2 == 0:
                btns.append("SELECT")
            hold(session, 1, *btns, reason=f"{label}_drop")
    raise TimeoutError(f"{label}: never settled in Dachora Room 0x9CB3: {session.state}")


def play_sn_dachora_to_big_pink_fast(session: ControllerSession) -> SuperMetroidState:
    """R30: Dachora Room (0x9CB3 -> 0x9D19) heat-safe beam sprint, rhythmic bomb wall, door exit."""
    from super_metroid.routes.controller_common import (
        check_alive_and_room,
        is_morph,
        morph_pose_confirmed,
        read_room_tile_type,
    )
    from super_metroid.routes.rooms.wave.searched import block_addr, cap_open

    label = "sn_rbo_dachora_fast"
    require_room(session, ROOM_DACHORA, label)
    env = session.env
    if session.state.selected_item:
        hold(session, 1, "RIGHT", "B", "Y", reason=f"{label}_beam")

    st = session.state
    play_beam(session, BeamSpec(
        room=ROOM_DACHORA,
        guide=((st.samus_x, st.samus_y), (120, 171), (360, 171), (560, 171), (600, 139), (740, 139), (780, 171), (936, 171)),
        chords=("R+B", "R+B+A", "R+B+X", "R+A", "R", "R+D", "D", "-"),
        goal_x=(926, 944),
        goal_y=(166, 190),
        goal_grounded=True,
        chunk=2,
        width=180,
        per_cell=18,
        tube=96.0,
        speed_weight=8.0,
        max_frames=260,
        max_damage=18,
    ), label=f"{label}_s1")

    for keys in (("DOWN",), (), ("DOWN",)):
        if is_morph(session.state.pose):
            break
        hold(session, 1, *keys, reason=f"{label}_morph_step")
    if not is_morph(session.state.pose):
        morph_pose_confirmed(session, label=f"{label}_morph")

    for _ in range(8):
        if read_room_tile_type(env, 11, 63) != 0xF:
            break
        for _ in range(80):
            st = check_alive_and_room(session, (ROOM_DACHORA,), label=label)
            if read_room_tile_type(env, 11, min(111, (st.samus_x + 9) // 16)) == 0xF:
                break
            hold(session, 1, "RIGHT", reason=f"{label}_push")
        bx = session.state.samus_x
        target_col = min(111, (bx + 9) // 16)
        hold(session, 1, "RIGHT", "X", reason=f"{label}_bomb")
        for t in range(1, 75):
            if read_room_tile_type(env, 11, target_col) != 0xF:
                break
            if t < 44:
                hold(session, 1, *(("LEFT",) if session.state.samus_x > bx - 18 else ()), reason=f"{label}_fuse")
            else:
                hold(session, 1, "RIGHT", reason=f"{label}_approach")
    for _ in range(40):
        if session.state.samus_x >= 1020:
            break
        hold(session, 1, "RIGHT", reason=f"{label}_clear")
    for _ in range(15):
        if not is_morph(session.state.pose):
            break
        hold(session, 1, "UP", "RIGHT", "B", reason=f"{label}_unmorph")

    s3_spec = BeamSpec(
        room=ROOM_DACHORA,
        guide=((session.state.samus_x, session.state.samus_y), (1250, 171), (1500, 171), (1650, 171), (1695, 139), (1775, 139)),
        chords=("R+B", "R+B+A", "R+B+X", "R+B+X+r", "R+A", "R", "U+R+B", "-"),
        goal="door",
        goal_x=(1745, 1790),
        goal_y=(120, 155),
        chunk=2,
        width=180,
        per_cell=18,
        tube=96.0,
        speed_weight=8.0,
        max_frames=240,
        max_damage=18,
        **cap_open(block_addr(1760, 128, 112)),
    )
    return play_door_leg(session, (s3_spec,), ROOM_BIG_PINK, label=f"{label}_s3", keep=4, settle_frames=320)


def play_sn_main_shaft_to_beetom(session: ControllerSession) -> SuperMetroidState:
    """R29: Green Brinstar Main Shaft SFS clip through y=1696 PB floor -> Beetom (0x9AD9 -> 0x9FE5)."""
    label = "sn_rbo_main_shaft_to_beetom"
    require_room(session, ROOM_GREEN_MAIN_SHAFT, label)
    env = session.env
    ref = load_row_slice(38, ROOM_GREEN_MAIN_SHAFT, sanitize=True)
    start = env.em.get_state()
    backend = state_backend(start)
    n_jobs = rollout_jobs(backend, 0)
    skip_dsp = backend == "snes9x"
    rom_path = env_rom_path(env)
    pool_key = (backend, skip_dsp) if rom_path is None else (backend, skip_dsp, rom_path)
    pool, owned = get_pool(
        pool_key,
        n_jobs,
        SearchEnvFactory(backend, skip_dsp=skip_dsp, rom_path=rom_path),
    )
    clipped_actions: np.ndarray | None = None
    try:
        with SearchContext(ref) as (ctx_id, ctx_path):
            seeds = [Seed(start, 0, np.zeros((0, 12), dtype=np.int8))]
            s1 = _replay(pool, ctx_id, ctx_path, env, seeds, Replay(goal=100, near=16.0, offsets=(-2, -1, 0, 1, 2)))
            if s1:
                hits, _ = _follow(
                    pool, ctx_id, ctx_path, s1, ref,
                    Follow(goal=125, near=18.0, chunk=2, width=80, per_cell=8, shifts=FAST_SHIFTS, chords=_CHORDS, max_frames=50, stall=40),
                    backend,
                )
            else:
                hits, _ = _follow(
                    pool, ctx_id, ctx_path, seeds, ref,
                    Follow(goal=125, near=24.0, chunk=2, width=90, per_cell=10, shifts=FAST_SHIFTS, chords=_CHORDS, max_frames=180, stall=80),
                    backend,
                )
            if not hits:
                raise TimeoutError(f"{label}: climb to tau=125 failed")
            seeds = _seeds_from(env, start, hits)
            seeds = _replay(pool, ctx_id, ctx_path, env, seeds, Replay(goal=175, near=10.0, offsets=(-3, -2, -1, 0, 1, 2, 3)))
            if not seeds:
                raise TimeoutError(f"{label}: replay to tau=175 failed")
            seeds = _replay(pool, ctx_id, ctx_path, env, seeds, Replay(goal=435, near=6.0, offsets=(-3, -2, -1, 0, 1, 2, 3)))
            if not seeds:
                raise TimeoutError(f"{label}: SFS pump replay to tau=435 failed")
            hits, _ = _follow(
                pool, ctx_id, ctx_path, seeds, ref,
                Follow(goal=475, near=24.0, chunk=2, width=80, per_cell=8, shifts=FAST_SHIFTS, chords=_CHORDS, max_frames=65, stall=50),
                backend,
            )
            if not hits:
                raise TimeoutError(f"{label}: Zeela-dodge follow to tau=475 failed")
            seeds = _seeds_from(env, start, hits)
            hits, fur = _follow(
                pool, ctx_id, ctx_path, seeds, ref,
                Follow(goal=578, near=220.0, chunk=2, width=80, per_cell=8, shifts=FAST_SHIFTS, chords=_CHORDS, max_frames=130, stall=60),
                backend,
            )
            if not hits:
                raise TimeoutError(f"{label}: PB-floor clip stalled at {fur}/676")
            clipped_actions = hits[0][2]
    finally:
        if owned:
            pool.close()
            pool.join()
        env.em.set_state(start)
        env.data.update_ram()

    for act in clipped_actions:
        session.step(act, f"{label}_sfs_clip")

    if session.state.selected_item != 0:
        session.step(chord("Y"), f"{label}_beam")
    broke = False
    for k in range(950):
        st = session.state
        if st.room_id == ROOM_BEETOM and st.game_state == 8 and not st.door_transition:
            return st
        if st.room_id != ROOM_GREEN_MAIN_SHAFT or st.game_state != 8:
            session.step(chord("L+B"), f"{label}_door_settle")
            continue
        if st.samus_y < 1815:
            if not broke:
                if st.samus_x > 134:
                    act = chord("L")
                elif st.samus_x < 126:
                    act = chord("R")
                elif st.facing != 4:
                    act = chord("L")
                elif k % 6 == 0:
                    act = chord("L+l+X")
                    broke = True
                else:
                    act = chord("L+l")
            else:
                if st.samus_x > 123:
                    act = chord("L")
                elif st.samus_x < 117:
                    act = chord("R")
                elif k % 14 == 0:
                    act = chord("D+X")
                elif k % 14 == 4:
                    act = chord("D")
                else:
                    act = chord("-")
            session.step(act, f"{label}_break_1776")
        elif st.samus_y < 2680:
            if st.samus_x > 54:
                act = chord("L+B")
            elif st.samus_x < 42:
                act = chord("R")
            elif st.pose in (29, 30, 31, 49, 50, 65):
                act = chord("U")
            else:
                act = chord("-")
            session.step(act, f"{label}_shaft_drop")
        else:
            if st.pose in (29, 30, 31, 49, 50, 65) or st.samus_y > 2704:
                act = chord("U")
            else:
                act = chord("L+B+X") if k % 8 == 0 else chord("L+B")
            session.step(act, f"{label}_enter_beetom")
    raise TimeoutError(f"{label}: never settled in Beetom Room 0x9FE5: {session.state}")


def play_sn_beetom_to_etecoon(session: ControllerSession) -> SuperMetroidState:
    """R30: Beetom Room -> Etecoon Energy Tank Room (0x9FE5 -> 0xA011)."""
    return follow_sniq_leg(
        session, 39, ROOM_BEETOM, ROOM_ETECOON_ETANK, "sn_rbo_beetom_to_etecoon",
        width=72, per_cell=8, chords=_CHORDS,
        accept=_door_accept(ROOM_ETECOON_ETANK, 0x8F22),
    )


def play_sn_etecoon_etank_to_super(session: ControllerSession) -> SuperMetroidState:
    """R31: Etecoon Energy Tank (299/299 HP!) -> Etecoon Super Room (0xA011 -> 0xA051)."""
    want_max_e = session.state.max_health + 100
    return follow_sn_pickup_leg(
        session, 40, ROOM_ETECOON_ETANK, ROOM_ETECOON_SUPER, "sn_rbo_etecoon_etank",
        pickup_addr=ADDR_MAX_HEALTH, pickup_rise=100,
        approach_width=72, exit_width=72, chords=_CHORDS,
        accept=_door_accept(ROOM_ETECOON_SUPER, 0x8F3A, check=lambda st: st.max_health == want_max_e),
    )


def play_sn_etecoon_super_pickup(session: ControllerSession) -> SuperMetroidState:
    """R32: Etecoon Super Missile (10S) -> Etecoon Energy Tank Room (0xA051 -> 0xA011)."""
    want_supers = session.state.max_super_missiles + 5
    return follow_sn_pickup_leg(
        session, 41, ROOM_ETECOON_SUPER, ROOM_ETECOON_ETANK, "sn_rbo_etecoon_super",
        pickup_addr=ADDR_MAX_SUPER_MISSILES, pickup_rise=5,
        approach_width=64, exit_width=72, chords=_CHORDS,
        accept=_door_accept(ROOM_ETECOON_ETANK, 0x8F5E, check=lambda st: st.max_super_missiles == want_supers),
    )


def play_sn_etecoon_to_main_shaft(session: ControllerSession) -> SuperMetroidState:
    """R33: Etecoon Energy Tank Room -> Main Shaft (0xA011 -> 0x9AD9)."""
    return follow_sniq_leg(
        session, 42, ROOM_ETECOON_ETANK, ROOM_GREEN_MAIN_SHAFT, "sn_rbo_etecoon_to_main_shaft",
        width=90, per_cell=8, chords=_CHORDS, extra_max_frames=140,
        accept=_door_accept(ROOM_GREEN_MAIN_SHAFT, 0x8F46),
    )


def play_sn_main_shaft_pb(session: ControllerSession) -> SuperMetroidState:
    """R34: Main Shaft self-door (0x9AD9 -> 0x9AD9) collecting Power Bomb (5PB)."""
    want_pb = session.state.max_power_bombs + 5
    return follow_sn_pickup_leg(
        session, 43, ROOM_GREEN_MAIN_SHAFT, ROOM_GREEN_MAIN_SHAFT, "sn_rbo_main_shaft_pb",
        pickup_addr=ADDR_MAX_POWER_BOMBS, pickup_rise=5,
        approach_width=100, approach_per_cell=10, exit_width=90, exit_per_cell=8,
        chords=_CHORDS,
        accept=_door_accept(ROOM_GREEN_MAIN_SHAFT, 0x8D06, check=lambda st: st.max_power_bombs == want_pb),
    )


def play_sn_main_shaft_to_dachora(session: ControllerSession) -> SuperMetroidState:
    """R35: Main Shaft -> Dachora Room (0x9AD9 -> 0x9CB3), heat-safe PB floor climb."""
    label = "sn_rbo_main_shaft_to_dachora"
    require_room(session, ROOM_GREEN_MAIN_SHAFT, label)
    if session.state.selected_item != 3:
        for _ in range(8):
            if session.state.selected_item == 3:
                break
            session.step(chord("SELECT"), f"{label}_sel_pb")
    before_pb = session.state.power_bombs
    for _ in range(6):
        if session.state.power_bombs < before_pb:
            break
        session.step(chord("L+X"), f"{label}_lay_pb")
    if session.state.selected_item != 0:
        session.step(chord("L+Y"), f"{label}_beam_cancel")

    climb = BeamSpec(
        room=ROOM_GREEN_MAIN_SHAFT,
        guide=(
            (session.state.samus_x, session.state.samus_y),
            (132, 1900),
            (123, 1810),
            (126, 1755),
            (168, 1700),
            (192, 1675),
        ),
        chords=("L+B", "R+B", "L+A", "R+A", "L+B+A", "R+B+A", "A", "U", "U+A", "L", "R", "-"),
        chunk=2,
        width=80,
        per_cell=10,
        goal_x=(172, 214),
        goal_y=(1673, 1677),
        goal_grounded=True,
        max_frames=240,
        extra_frames=0,
        max_damage=24,
    )
    play_beam(session, climb, label=f"{label}_climb")

    before_s = session.state.super_missiles
    for k in range(280):
        st = session.state
        if st.room_id == ROOM_DACHORA and st.game_state == 8 and not st.door_transition:
            return st
        if st.room_id != ROOM_GREEN_MAIN_SHAFT or st.game_state != 8:
            session.step(chord("R+B"), f"{label}_settle")
            continue
        if st.super_missiles == before_s:
            if st.selected_item != 2:
                act = chord("SELECT")
            else:
                act = chord("R+X") if k % 6 == 0 else chord("R")
        else:
            act = chord("R+B+Y") if st.selected_item != 0 else chord("R+B")
        session.step(act, f"{label}_dachora_door")
    raise TimeoutError(f"{label}: never settled in Dachora 0x9CB3")


def play_sn_dachora_to_big_pink(session: ControllerSession) -> SuperMetroidState:
    """R36: Dachora Room -> Big Pink (0x9CB3 -> 0x9D19)."""
    return follow_sniq_leg(
        session, 45, ROOM_DACHORA, ROOM_BIG_PINK, "sn_rbo_dachora_to_big_pink",
        width=80, per_cell=8, chords=_CHORDS, extra_max_frames=140,
        accept=_door_accept(ROOM_BIG_PINK, 0x8DAE),
    )


def play_sn_big_pink_charge(session: ControllerSession) -> SuperMetroidState:
    """R37: Big Pink Charge Beam -> Green Hill Zone (0x9D19 -> 0x9E52)."""
    return follow_sn_pickup_leg(
        session, 46, ROOM_BIG_PINK, ROOM_GHZ, "sn_rbo_big_pink_charge",
        pickup_addr=ADDR_COLLECTED_BEAMS, pickup_rise=0x1000,
        approach_width=96, approach_per_cell=10, exit_width=96, exit_per_cell=10,
        chords=_CHORDS,
        accept=_door_accept(
            ROOM_GHZ, 0x8DEA,
            check=lambda st: bool(st.collected_beams & 0x1000),
        ),
    )


def play_sn_big_pink_charge_fast(session: ControllerSession) -> SuperMetroidState:
    """R31: Big Pink (0x9D19 -> 0x9E52) heat-safe Charge Beam pickup + GHZ Super door exit."""
    from super_metroid.routes.controller_common import (
        fast_select_weapon,
        is_morph,
        morph_pose_confirmed,
        read_room_tile_type,
        wait_ordinary_room,
    )
    from super_metroid.routes.rooms.brinstar.charge_return import CHARGE_BEAM_MASK

    label = "sn_rbo_big_pink_charge"
    require_room(session, ROOM_BIG_PINK, label)
    env = session.env
    if session.state.selected_item:
        hold(session, 1, "RIGHT", "B", "Y", reason=f"{label}_beam")

    # 1. Drop down east wall to y=1451.
    play_beam(session, BeamSpec(
        room=ROOM_BIG_PINK,
        guide=(
            (session.state.samus_x, session.state.samus_y), (720, 651), (863, 637),
            (950, 727), (945, 855), (938, 939), (952, 1140), (969, 1342), (966, 1451),
        ),
        chords=("R+B", "R+B+l", "R+B+A", "A", "D+A", "D", "L", "R", "-", "L+B", "L+B+A"),
        goal_x=(930, 985),
        goal_y=(1435, 1460),
        goal_grounded=True,
        chunk=3,
        width=160,
        per_cell=16,
        tube=80.0,
        max_frames=360,
        max_damage=24,
        energy_weight=25.0,
    ), label=f"{label}_l1")

    # 2. Sprint west to Charge bomb block (672, 1689).
    play_beam(session, BeamSpec(
        room=ROOM_BIG_PINK,
        guide=(
            (session.state.samus_x, session.state.samus_y), (780, 1451),
            (645, 1448), (610, 1520), (628, 1640), (672, 1689),
        ),
        chords=("L+B", "L+B+l", "L+B+r", "L+B+A", "L", "R", "R+B", "D", "D+A", "R+D", "-"),
        goal_x=(655, 686),
        goal_y=(1670, 1695),
        goal_grounded=True,
        chunk=3,
        width=160,
        per_cell=16,
        tube=72.0,
        max_frames=220,
        max_damage=20,
    ), label=f"{label}_l2")

    # 3. Bomb r105 col 43 and roll into col 46 chute.
    if not is_morph(session.state.pose):
        morph_pose_confirmed(session, label=f"{label}_morph")
    for _ in range(40):
        if read_room_tile_type(env, 105, 43) != 0xF or session.state.samus_x >= 676:
            break
        hold(session, 1, "RIGHT", reason=f"{label}_push_bomb")
    if read_room_tile_type(env, 105, 43) == 0xF:
        bx = session.state.samus_x
        hold(session, 1, "LEFT", "X", reason=f"{label}_lay_bomb")
        for t in range(1, 75):
            if read_room_tile_type(env, 105, 43) != 0xF:
                break
            if t < 44:
                hold(session, 1, *(("LEFT",) if session.state.samus_x > bx - 18 else ()), reason=f"{label}_fuse")
            else:
                hold(session, 1, "RIGHT", reason=f"{label}_approach")
    for _ in range(80):
        if session.state.samus_y >= 1702:
            break
        hold(session, 1, "RIGHT", reason=f"{label}_chute")

    # 4. Grab Charge Beam and dismiss Super Norfair message box.
    play_beam(session, BeamSpec(
        room=ROOM_BIG_PINK,
        guide=(
            (session.state.samus_x, session.state.samus_y), (720, 1780),
            (685, 1900), (676, 1947), (645, 1915), (616, 1917),
        ),
        chords=("L", "L+B", "L+B+A", "L+A", "L+B+X", "L+X", "U", "U+L", "U+L+B", "A", "-", "R"),
        goal="beam",
        goal_items=CHARGE_BEAM_MASK,
        goal_x=(585, 665),
        goal_y=(1880, 1960),
        chunk=2,
        width=180,
        per_cell=18,
        tube=96.0,
        max_frames=180,
        max_damage=18,
    ), label=f"{label}_l3")
    wait_sn_message(session, label=f"{label}_msg")

    # 5. Climb out of Charge pit to (710, 1689), roll under col 43, hop to GHZ ledge (845, 1675).
    play_beam(session, BeamSpec(
        room=ROOM_BIG_PINK,
        guide=((session.state.samus_x, session.state.samus_y), (665, 1876), (725, 1800), (741, 1712), (710, 1689)),
        chords=("R+B", "R+B+A", "R+A", "A", "L+A", "L+B+A", "L", "R", "D+A", "D", "-"),
        goal_x=(675, 735),
        goal_y=(1670, 1695),
        goal_grounded=True,
        chunk=3,
        width=180,
        per_cell=18,
        tube=80.0,
        max_frames=180,
        max_drop=90,
        miss_cost=18.0,
        footing_quota=0.8,
        max_damage=18,
    ), label=f"{label}_l4a")

    if session.state.samus_x > 680:
        if not is_morph(session.state.pose):
            morph_pose_confirmed(session, label=f"{label}_under_morph")
        for _ in range(60):
            if session.state.samus_x <= 678:
                break
            hold(session, 1, "LEFT", reason=f"{label}_under")

    play_beam(session, BeamSpec(
        room=ROOM_BIG_PINK,
        guide=((session.state.samus_x, session.state.samus_y), (682, 1640), (688, 1611), (725, 1607), (785, 1618), (842, 1675)),
        chords=("L", "A", "R+A", "R+B+A", "R+B", "R", "R+D", "D", "D+A", "U", "U+R", "U+R+B", "-"),
        goal_x=(835, 895),
        goal_y=(1665, 1685),
        goal_grounded=True,
        chunk=2,
        width=200,
        per_cell=20,
        tube=80.0,
        max_frames=220,
        max_drop=80,
        miss_cost=15.0,
        footing_quota=0.25,
        max_damage=18,
    ), label=f"{label}_l4b")

    # 6. Stand, select Super Missile, fire 1 Super at GHZ green door, sprint into 0x9E52.
    for _ in range(25):
        if not is_morph(session.state.pose) and session.state.samus_y <= 1676:
            break
        hold(session, 1, "UP", "RIGHT", "B", reason=f"{label}_stand")
    supers_before = int(session.state.super_missiles)
    fast_select_weapon(session, 2, label=f"{label}_select")
    fired = False
    for fr in range(180):
        st = session.state
        if st.room_id == ROOM_GHZ or st.game_state != 8 or st.door_transition:
            state = wait_ordinary_room(session, ROOM_GHZ, settle_frames=240, label=label)
            if not (state.collected_beams & CHARGE_BEAM_MASK):
                raise RuntimeError(f"{label}: reached Green Hill Zone without Charge Beam")
            return state
        if not fired and st.super_missiles == supers_before:
            hold(session, 1, "RIGHT", "B", "X", reason=f"{label}_super")
            if session.state.super_missiles < supers_before:
                fired = True
            continue
        hold(session, 1, "RIGHT", "B", reason=f"{label}_ghz_sprint")
    raise TimeoutError(f"{label}: green GHZ door did not open: {session.state}")


def play_sn_ghz_to_noob_bridge(session: ControllerSession) -> SuperMetroidState:
    """R32: Green Hill Zone -> Noob Bridge (0x9E52 -> 0x9FBA).

    Cancels Supers to Beam, harvests a guaranteed +20 Big Energy drop from
    Zebbo pipe #1 (368, 288) while E < 30 (setting $0E1A = 1), sprints down the
    upper ridge with one clean jump at x=540 over Sidehopper #0, beam-crosses
    past Sidehopper #1 onto the gate pillar (1456, 863), shoots the blue gate
    switch, and sprints through the east door into Noob Bridge with $0E1A = 1.
    """
    from super_metroid.routes.controller_common import wait_ordinary_room
    from super_metroid.routes.rooms.brinstar.early_brinstar import (
        _GHZ_EAST_CAP,
        _GHZ_GATE_BODY,
        _GHZ_GATE_SWITCH,
    )

    label = "sn_rbo_ghz_to_noob_bridge"
    require_room(session, ROOM_GHZ, label)

    # 1. Cancel Supers to Beam while sprinting to x=285 in front of Zebbo pipe #1.
    if int(session.state.selected_item) != 0:
        hold(session, 1, "RIGHT", "B", "Y", reason=f"{label}_cancel_beam")
    for _ in range(120):
        if session.state.samus_x >= 285:
            break
        hold(session, 1, "RIGHT", "B", reason=f"{label}_to_zebbo")

    # 2. Shoot Zebbo #1 and hop to collect its +20 Big Energy drop (sets $0E1A=1).
    e_before = int(session.state.health)
    hold(session, 3, "RIGHT", "R", reason=f"{label}_aim_zebbo")
    hold(session, 2, "RIGHT", "R", "X", reason=f"{label}_shoot_zebbo")
    hold(session, 14, reason=f"{label}_brake_zebbo")
    hold(session, 10, "RIGHT", "A", reason=f"{label}_hop_zebbo")
    for _ in range(40):
        hold(session, 1, "RIGHT", reason=f"{label}_catch_zebbo")
        if int(session.state.health) >= e_before + 10:
            break

    # 3. Sprint down the upper ridge with a single jump at x=540 to clear Sidehopper #0.
    j, did1 = 0, False
    for _ in range(300):
        st = session.state
        if st.samus_x >= 1020 and st.samus_y >= 675:
            break
        if j > 0:
            j -= 1
            hold(session, 1, "RIGHT", "B", "A", reason=f"{label}_j1")
        elif not did1 and st.samus_x >= 540 and st.vertical_direction == 0:
            did1 = True
            j = 13
            hold(session, 1, "RIGHT", "B", "A", reason=f"{label}_j1_start")
        else:
            hold(session, 1, "RIGHT", "B", reason=f"{label}_sprint1")

    # 4. Beam past Sidehopper #1 onto/over the blue gate pillar (x >= 1456).
    play_beam(session, BeamSpec(
        room=ROOM_GHZ,
        guide=((session.state.samus_x, session.state.samus_y), (1180, 720), (1320, 770), (1468, 845)),
        chords=("R+B", "R+B+A", "R+B+X", "R+A", "R", "A", "-"),
        goal="region",
        goal_x=(1456, 1560),
        goal_y=(780, 945),
        chunk=3,
        width=180,
        per_cell=18,
        tube=160.0,
        speed_weight=8.0,
        energy_weight=35.0,
        max_frames=200,
        max_damage=12,
    ), label=f"{label}_pillar")

    # 5. Shoot the blue gate switch from the east side of the pillar.
    play_beam(session, BeamSpec(
        room=ROOM_GHZ,
        guide=((session.state.samus_x, session.state.samus_y), (1468, 868), (1545, 939), (1605, 939)),
        chords=("R+B", "R+B+A", "R+B+X", "R+B+r+X", "R+r+X", "r+X", "R+X", "X", "R+A", "A", "R", "L", "-"),
        goal="region",
        goal_x=(1440, 1660),
        goal_y=(850, 950),
        goal_words=((_GHZ_GATE_BODY, 0x1000, 0),),
        chunk=2,
        width=180,
        per_cell=18,
        tube=120.0,
        speed_weight=4.0,
        energy_weight=25.0,
        max_frames=140,
        max_damage=10,
        watch=((_GHZ_GATE_SWITCH, 0x1000), (_GHZ_GATE_BODY, 0x1000), (0x0B64, 8), (0x0B66, 8)),
        reward=((_GHZ_GATE_SWITCH, 0x1000, 0, 120.0), (_GHZ_GATE_BODY, 0x1000, 0, 350.0)),
    ), label=f"{label}_gate")

    # 6. Sprint through the east door into Noob Bridge (0x9FBA).
    play_beam(session, BeamSpec(
        room=ROOM_GHZ,
        guide=((session.state.samus_x, session.state.samus_y), (1680, 939), (1815, 939), (1955, 896), (2032, 912)),
        chords=("R+B", "R+B+A", "R+B+X", "R+B+A+X", "U+R+B", "U", "R+X", "R+A", "A", "R", "-"),
        goal="door",
        goal_x=(2010, 2048),
        goal_y=(880, 940),
        chunk=2,
        width=200,
        per_cell=20,
        tube=128.0,
        speed_weight=10.0,
        energy_weight=35.0,
        max_frames=210,
        extra_frames=8,
        max_damage=10,
        watch=((_GHZ_EAST_CAP, 0x1000), (0x0B64, 8), (0x18A8, 8)),
        reward=((_GHZ_EAST_CAP, 0x1000, 8, 60.0), (_GHZ_EAST_CAP, 0x1000, 0, 140.0)),
    ), label=f"{label}_door")

    return wait_ordinary_room(session, ROOM_NOOB, settle_frames=240, label=label)


def play_sn_noob_bridge_to_red_tower(session: ControllerSession) -> SuperMetroidState:
    """R33: Noob Bridge -> Red Tower (0x9FBA -> 0xA253).

    Hitless live-RAM Cacatac farm + crossing:
    1. Kills entry Cacatac hitlessly and bounces across the GHZ door until
       $0E1A clears (E > 50) so Cacatacs switch from +20 Energy drops to
       guaranteed Super Missile drops.
    2. Harvests +1 Super from entry Cacatac (S: 3 -> 4), dashes Noob Bridge,
       harvests +1 Super from exit Cacatac (S: 4 -> 5/5), spends 1 Super on the
       Red Tower green door, and settles in Red Tower with S=4/5 and E~46/199.
    """
    from super_metroid.combat.enemies.scan import list_enemies
    from super_metroid.ram import read_wram_u16
    from super_metroid.routes.controller_common import unmorph, wait_ordinary_room
    from super_metroid.routes.rooms.brinstar.early_brinstar import fast_select_weapon
    from super_metroid.routes.rooms.brinstar.ghz_to_red import _CACATAC, _LOW_DROP_FLAG

    label = "sn_rbo_noob_bridge_to_red_tower"
    require_room(session, ROOM_NOOB, label)
    unmorph(session)
    if int(session.state.selected_item) != 0:
        fast_select_weapon(session, 0, label=f"{label}_beam")

    def _kill_entry_cacatac(tag: str) -> None:
        cac = sorted((e for e in list_enemies(session) if e.enemy_id == _CACATAC), key=lambda e: e.x)
        first = next((e.slot for e in cac if e.x < 256), None)
        if first is None:
            raise RuntimeError(f"{label}_{tag}: entry Cacatac missing: {cac}")
        for _ in range(50):
            if session.state.samus_x >= 60 and session.state.vertical_direction == 0:
                break
            hold(session, 1, "RIGHT", "B", reason=f"{label}_{tag}_to_c0")
        for t in range(70):
            if read_wram_u16(session.env, 0x0F8C + 0x40 * first) == 0:
                break
            hold(session, 1, "DOWN", *(("X",) if t % 8 == 0 else ()), reason=f"{label}_{tag}_shoot")
        e0 = int(session.state.health)
        s0 = int(session.state.super_missiles)
        for _ in range(95):
            hold(session, 1, "RIGHT", "B", reason=f"{label}_{tag}_grab")
            if int(session.state.health) >= e0 + 12 or int(session.state.super_missiles) > s0:
                break

    def _bounce_ghz(tag: str) -> None:
        for f in range(180):
            st = session.state
            if st.room_id == ROOM_GHZ or st.game_state != 8 or st.door_transition:
                wait_ordinary_room(session, ROOM_GHZ, settle_frames=240, label=f"{label}_{tag}_ghz")
                break
            btns = ["LEFT", "B"]
            if st.samus_x <= 125 and st.samus_y > 142 and f % 18 < 10:
                btns.append("A")
            if f % 8 == 0:
                btns.append("X")
            hold(session, 1, *btns, reason=f"{label}_{tag}_to_ghz")
        else:
            raise TimeoutError(f"{label}_{tag}: GHZ bounce door missed")
        for f in range(180):
            st = session.state
            if st.room_id == ROOM_NOOB or st.game_state != 8 or st.door_transition:
                wait_ordinary_room(session, ROOM_NOOB, settle_frames=240, label=f"{label}_{tag}_noob")
                break
            btns = ["RIGHT", "B", "X"] if f % 8 == 0 else ["RIGHT", "B"]
            hold(session, 1, *btns, reason=f"{label}_{tag}_to_noob")
        else:
            raise TimeoutError(f"{label}_{tag}: Noob return door missed")

    # 1. Bounce until $0E1A clears (E > 50) AND we get +1 Super from entry Cacatac (S >= 4).
    for b in range(6):
        _kill_entry_cacatac(f"b{b}")
        if (
            read_wram_u16(session.env, _LOW_DROP_FLAG) == 0
            and int(session.state.super_missiles) >= 4
        ):
            break
        _bounce_ghz(f"b{b}")

    # 2. Mount bridge and dash to the exit floor (x >= 1200).
    for _ in range(25):
        if session.state.samus_x >= 195:
            break
        hold(session, 1, "RIGHT", "B", reason=f"{label}_to_ledge")
    hold(session, 26, "RIGHT", "B", "A", reason=f"{label}_mount_bridge")
    for _ in range(260):
        if (
            session.state.samus_x >= 1200
            and session.state.samus_y >= 165
            and session.state.vertical_direction == 0
        ):
            break
        hold(session, 1, "RIGHT", "B", reason=f"{label}_dash_bridge")

    # 3. Kill exit Cacatac hitless and collect its Super Missile drop (S -> 5/5).
    cac = sorted((e for e in list_enemies(session) if e.enemy_id == _CACATAC), key=lambda e: e.x)
    last = next((e.slot for e in cac if e.x > 1160), None)
    if last is None:
        raise RuntimeError(f"{label}: exit Cacatac missing: {cac}")
    for t in range(70):
        if read_wram_u16(session.env, 0x0F8C + 0x40 * last) == 0:
            break
        hold(session, 1, "DOWN", *(("X",) if t % 8 == 0 else ()), reason=f"{label}_shoot_c1")
    e1 = int(session.state.health)
    s1 = int(session.state.super_missiles)
    for _ in range(110):
        hold(session, 1, "RIGHT", "B", reason=f"{label}_get_c1")
        if int(session.state.super_missiles) > s1 or int(session.state.health) >= e1 + 12:
            break

    # 4. Hop onto door sill (y=139), fire 1 Super, and enter Red Tower (0xA253) with S=4/5.
    hold(session, 10, "RIGHT", "B", "A", reason=f"{label}_hop_sill")
    for _ in range(30):
        if (
            session.state.samus_x >= 1455
            and session.state.samus_y <= 145
            and session.state.vertical_direction == 0
        ):
            break
        hold(session, 1, "RIGHT", "B", reason=f"{label}_to_sill")
    supers_before = int(session.state.super_missiles)
    fast_select_weapon(session, 2, label=f"{label}_select_super")
    fired = False
    for _ in range(180):
        st = session.state
        if st.room_id == ROOM_RED_TOWER or st.game_state != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_RED_TOWER, settle_frames=240, label=label)
        if not fired and int(st.super_missiles) == supers_before:
            hold(session, 1, "RIGHT", "B", "X", reason=f"{label}_fire_super")
            if int(session.state.super_missiles) < supers_before:
                fired = True
            continue
        hold(session, 1, "RIGHT", "B", reason=f"{label}_enter_red")
    raise TimeoutError(f"{label}: Red Tower green door did not open: {session.state}")


ROOM_SLOATERS_REFILL = 0xA618
ROOM_BAT = 0xA3DD


def play_sn_red_tower_to_sloaters(session: ControllerSession) -> SuperMetroidState:
    """R34: Red Tower (Noob entry) -> Sloaters Energy Recharge (0xA253 -> 0xA618).

    Drops fast down Red Tower, shoots down through the r102/r104 shot blocks,
    drops to the bottom floor dodging the Ripper at y~2070, spends 1 Super on
    the bottom-left green door, and settles in Sloaters Energy Recharge.
    """
    from super_metroid.routes.controller_common import wait_ordinary_room
    from super_metroid.routes.rooms.brinstar.early_brinstar import fast_select_weapon

    label = "sn_rbo_red_tower_to_sloaters"
    require_room(session, ROOM_RED_TOWER, label)
    if int(session.state.selected_item) != 0:
        hold(session, 1, "RIGHT", "B", "Y", reason=f"{label}_beam")

    # 1. Drop through upper openings to the r102 shot-block platform (y=1611).
    for _ in range(280):
        st = session.state
        if st.samus_y >= 1605 and st.vertical_direction == 0:
            break
        if st.samus_y < 1200:
            d = "RIGHT"
        elif st.samus_y < 1410:
            d = "LEFT" if st.samus_x > 96 else None
        elif st.samus_y < 1510:
            d = "RIGHT" if st.samus_x < 126 else ("LEFT" if st.samus_x > 132 else None)
        else:
            d = "RIGHT" if st.samus_x < 155 else ("LEFT" if st.samus_x > 162 else None)
        hold(session, 1, *((d, "B") if d else ()), reason=f"{label}_drop1")

    # 2. Break r102 and r104 shot blocks at cols 9..10 (x=152..162) with down-shots.
    for f in range(100):
        st = session.state
        if st.samus_y >= 1690:
            break
        if st.samus_x < 150:
            hold(session, 1, "RIGHT", "B", reason=f"{label}_al_r")
        elif st.samus_x > 164:
            hold(session, 1, "LEFT", "B", reason=f"{label}_al_l")
        elif st.vertical_direction == 0:
            hold(session, 1, "A", reason=f"{label}_hop_downshot")
        else:
            hold(session, 1, "DOWN", *(("X",) if f % 5 == 0 else ()), reason=f"{label}_downshot")

    # 3. Drop through r111 (c5..6) and r119 (c8..10) to bottom floor (y=2443), avoiding lower Rippers.
    for _ in range(280):
        st = session.state
        if st.samus_y >= 2435 and st.vertical_direction == 0:
            break
        if st.samus_y < 1775:
            d = "LEFT" if st.samus_x > 98 else ("RIGHT" if st.samus_x < 90 else None)
        elif st.samus_y < 1905:
            d = "RIGHT" if st.samus_x < 148 else ("LEFT" if st.samus_x > 160 else None)
        elif st.samus_y < 2140:
            d = "RIGHT" if st.samus_x < 165 else None
        else:
            d = "LEFT" if st.samus_x > 55 else None
        hold(session, 1, *((d, "B") if d else ()), reason=f"{label}_drop2")

    # 4. Fire 1 Super at the bottom-left green door and enter Sloaters Energy Recharge (0xA618).
    fast_select_weapon(session, 2, label=f"{label}_select_super")
    s0 = int(session.state.super_missiles)
    fired = False
    for _ in range(180):
        st = session.state
        if st.room_id == ROOM_SLOATERS_REFILL or st.game_state != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_SLOATERS_REFILL, settle_frames=240, label=label)
        if not fired and int(st.super_missiles) == s0:
            hold(session, 1, "LEFT", "B", "X", reason=f"{label}_fire_super")
            if int(session.state.super_missiles) < s0:
                fired = True
            continue
        hold(session, 1, "LEFT", "B", reason=f"{label}_enter_sloaters")
    raise TimeoutError(f"{label}: Sloaters green door did not open: {session.state}")


def play_sn_sloaters_refill(session: ControllerSession) -> SuperMetroidState:
    """R35: Sloaters Energy Recharge refill (199/199 HP) -> Red Tower (0xA618 -> 0xA253)."""
    from super_metroid.ram import read_wram_u16
    from super_metroid.routes.controller_common import wait_ordinary_room

    label = "sn_rbo_sloaters_refill"
    require_room(session, ROOM_SLOATERS_REFILL, label)
    if int(session.state.selected_item) != 0:
        hold(session, 1, "LEFT", "B", "Y", reason=f"{label}_beam")

    # 1. Sprint left onto the Energy Recharge pod (x <= 101).
    for _ in range(120):
        if session.state.samus_x <= 100 and session.state.vertical_direction == 0:
            break
        hold(session, 1, "LEFT", "B", reason=f"{label}_to_pod")

    # 2. Activate pod, wait for full energy refill, and dismiss any message with B.
    refilled = False
    for t in range(300):
        st = session.state
        a42 = read_wram_u16(session.env, 0x0A42)
        if int(st.health) == int(st.max_health):
            refilled = True
        if refilled and a42 == 0xE695:
            break
        if refilled:
            hold(session, 1, *(("B",) if t % 2 == 0 else ()), reason=f"{label}_dismiss")
        else:
            hold(session, 1, "LEFT" if st.samus_x > 96 else "X", reason=f"{label}_charge")
    else:
        raise TimeoutError(f"{label}: Sloaters recharge did not complete: {session.state}")

    # 3. Sprint right, hop onto the east door ledge, shoot blue hatch early, return to Red Tower.
    for _ in range(90):
        if session.state.samus_x >= 148:
            break
        hold(session, 1, "RIGHT", "B", reason=f"{label}_to_ledge")
    hold(session, 13, "RIGHT", "B", "A", reason=f"{label}_hop_ledge")
    for f in range(180):
        st = session.state
        if st.room_id == ROOM_RED_TOWER or st.game_state != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_RED_TOWER, settle_frames=240, label=label)
        keys = ("RIGHT", "B", "X") if f % 6 == 0 else ("RIGHT", "B")
        hold(session, 1, *keys, reason=f"{label}_exit")
    raise TimeoutError(f"{label}: Red Tower return door did not open: {session.state}")


def play_sn_red_bottom_to_bat(session: ControllerSession) -> SuperMetroidState:
    """R36: Red Tower bottom (from Sloaters) -> Bat Room (0xA253 -> 0xA3DD)."""
    from super_metroid.routes.controller_common import wait_ordinary_room

    label = "sn_rbo_red_bottom_to_bat"
    require_room(session, ROOM_RED_TOWER, label)
    if int(session.state.selected_item) != 0:
        hold(session, 1, "RIGHT", "B", "Y", reason=f"{label}_beam")
    for f in range(220):
        st = session.state
        if st.room_id == ROOM_BAT or st.game_state != 8 or st.door_transition:
            break
        keys = ("RIGHT", "B", "X") if f % 8 == 0 else ("RIGHT", "B")
        hold(session, 1, *keys, reason=f"{label}_sprint")
    else:
        raise TimeoutError(f"{label}: Bat Room door did not open: {session.state}")
    for frame in range(240):
        st = hold(session, 1, "LEFT", reason=f"{label}_brake")
        if (
            st.room_id == ROOM_BAT
            and st.game_state == 8
            and st.door_transition == 0
            and frame > 8
            and st.samus_y <= 125
        ):
            return st
        if (
            st.room_id == ROOM_BAT
            and st.game_state == 8
            and st.door_transition == 0
            and frame > 40
            and st.velocity_y == 0
        ):
            return st
    return wait_ordinary_room(session, ROOM_BAT, settle_frames=60, label=label)


ROOM_BELOW_SPAZER = 0xA408
ROOM_WEST_TUNNEL = 0xCF54


def play_sn_below_spazer_to_west(session: ControllerSession) -> SuperMetroidState:
    """R38: Below Spazer -> West Tunnel (0xA408 -> 0xCF54, fast heat-safe beam to door)."""
    from super_metroid.routes.controller_common import unmorph, wait_ordinary_room
    from super_metroid.routes.rooms.red_tower.below_spazer_west import (
        _BELOW_SPAZER_EAST_CHORDS,
        _BELOW_SPAZER_EAST_GUIDE,
    )

    label = "sn_rbo_below_spazer_to_west"
    require_room(session, ROOM_BELOW_SPAZER, label)
    unmorph(session)
    if int(session.state.selected_item) != 0:
        hold(session, 1, "RIGHT", "B", "Y", reason=f"{label}_beam")
    door_cap = 0x10002 + 2 * (23 * 32 + 30)
    play_beam(session, BeamSpec(
        room=ROOM_BELOW_SPAZER,
        guide=((session.state.samus_x, session.state.samus_y), *_BELOW_SPAZER_EAST_GUIDE[1:], (496, 395)),
        chords=(*_BELOW_SPAZER_EAST_CHORDS, "R+B+A+X"),
        goal="door",
        goal_x=(465, 512),
        goal_y=(360, 420),
        chunk=3,
        width=180,
        per_cell=20,
        tube=96.0,
        speed_weight=10.0,
        energy_weight=20.0,
        max_frames=300,
        extra_frames=6,
        max_damage=24,
        watch=((door_cap, 0x1000),),
        reward=((door_cap, 0x1000, 0, 140.0),),
    ), label=label)
    return wait_ordinary_room(session, ROOM_WEST_TUNNEL, settle_frames=280, label=label)


def play_sn_glass_to_east(session: ControllerSession) -> SuperMetroidState:
    """R40: Glass Tunnel -> East Tunnel (0xCEFB -> 0xCF80, fast arm-pump sprint)."""
    from super_metroid.routes.rooms.red_tower.red_stack import _fast_arm_pump_corridor
    from super_metroid.routes.rooms.room_ids import ROOM_EAST_TUNNEL, ROOM_GLASS

    return _fast_arm_pump_corridor(
        session, ROOM_GLASS, ROOM_EAST_TUNNEL, "RIGHT", (22, 14),
        label="sn_rbo_glass_to_east", settle_frames=260,
    )


ROOM_ZEELA = 0xA471
ROOM_WAREHOUSE_ETANK = 0xA4B1


def play_sn_zeela_to_warehouse_etank(session: ControllerSession) -> SuperMetroidState:
    """R43: Zeela Room top-left -> morph chute c6 -> drop to bottom floor -> Warehouse E-Tank (0xA4B1)."""
    from super_metroid.routes.controller_common import (
        ensure_beam_ready,
        moonwalk_steer,
        morph_pose_confirmed,
        read_room_tile_type,
        stand_fully,
        unmorph,
        wait_ordinary_room,
    )

    label = "sn_rbo_zeela_to_warehouse_etank"
    env = session.env
    require_room(session, ROOM_ZEELA, label)
    ensure_beam_ready(session, label=label)
    unmorph(session)

    # 1. Break r10 c2 shot block and drop to y >= 176.
    for _ in range(140):
        st = session.state
        if st.samus_y >= 176:
            break
        if read_room_tile_type(env, 10, 2) == 0:
            hold(session, 1, *moonwalk_steer(st, 40, tol=3, dash=False), reason=f"{label}_d1")
            continue
        if not (34 <= st.samus_x <= 46):
            hold(session, 1, *moonwalk_steer(st, 40, tol=3, dash=False), reason=f"{label}_a1")
        elif st.vertical_direction == 0:
            hold(session, 8, "A", reason=f"{label}_h1")
        else:
            hold(session, 2, "DOWN", "X", reason=f"{label}_s1")
            hold(session, 4, "DOWN", reason=f"{label}_f1")

    # 2. Morph into col 6 (x=104) chute and land on r21 c6 (y~331).
    morph_pose_confirmed(session, label=f"{label}_m1")
    for _ in range(220):
        st = session.state
        if st.samus_y >= 325 and st.vertical_direction == 0:
            break
        btn = ("RIGHT",) if st.samus_x < 103 else (("LEFT",) if st.samus_x > 107 else ())
        hold(session, 1, *btn, reason=f"{label}_c1")

    # 3. Stand at (104, 331), break r22 c5..6 with down-shot, and drop to bottom floor (y >= 390).
    stand_fully(session, label=f"{label}_u1")
    for _ in range(140):
        st = session.state
        if st.samus_y >= 390:
            break
        if st.vertical_direction == 0:
            if st.samus_x > 104:
                hold(session, 1, "LEFT", reason=f"{label}_l2")
            else:
                hold(session, 8, "A", reason=f"{label}_h2")
        else:
            hold(session, 2, "DOWN", "X", reason=f"{label}_s2")
            hold(session, 4, "LEFT", "DOWN", reason=f"{label}_f2")

    # 4. Step clear of door cap (x >= 72), open locked door (1 Super if locked, else Beam), and enter 0xA4B1!
    from super_metroid.routes.super_norfair_rbo.maridia import _required_door_weapon, _select_item

    for _ in range(35):
        if session.state.samus_x >= 72:
            break
        hold(session, 1, "RIGHT", "B", reason=f"{label}_clear_cap")
    hold(session, 2, "LEFT", reason=f"{label}_face_door")
    if read_room_tile_type(env, 22, 1) == 0xC and _required_door_weapon(env, 22, 1) in (1, 2) and session.state.super_missiles >= 1:
        _select_item(session, 2, label=f"{label}_sel_s")
        s0 = int(session.state.super_missiles)
        for f in range(40):
            if int(session.state.super_missiles) < s0:
                break
            hold(session, 1, "LEFT", *(("X",) if f % 6 == 0 else ()), reason=f"{label}_open_s")
        ensure_beam_ready(session, label=f"{label}_beam_back")
    hold(session, 2, "LEFT", "X", reason=f"{label}_open_door")
    for f in range(200):
        st = session.state
        if st.room_id == ROOM_WAREHOUSE_ETANK or st.game_state != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_WAREHOUSE_ETANK, settle_frames=240, label=label)
        if st.samus_x <= 50 and f > 30 and read_room_tile_type(env, 22, 1) == 0xC:
            hold(session, 10, "RIGHT", reason=f"{label}_reback")
            hold(session, 2, "LEFT", "X", reason=f"{label}_reshoot")
            continue
        hold(session, 1, "LEFT", "B", *(("X",) if f % 7 == 0 and st.samus_x > 52 else ()), reason=f"{label}_door")
    raise TimeoutError(f"{label}: Warehouse E-Tank door missed: {session.state}")


def play_sn_warehouse_etank(session: ControllerSession) -> SuperMetroidState:
    """R44: Warehouse Energy Tank Room (0xA4B1 -> 0xA471): bomb 4 Beetoms, collect E-Tank (299/299 HP)."""
    from super_metroid.routes.controller_common import ensure_morph, select_weapon, unmorph, wait_ordinary_room
    from super_metroid.routes.super_norfair_rbo.opening import wait_sn_message

    label = "sn_rbo_warehouse_etank"
    require_room(session, ROOM_WAREHOUSE_ETANK, label)
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_beam")
    select_weapon(session, 0)

    # 1. Morph on the right floor and bomb-kill all 4 Beetoms hitlessly.
    ensure_morph(session)
    for frame in range(440):
        st = session.state
        if st.enemies_killed >= st.num_enemies:
            break
        direction = (
            "LEFT"
            if (frame // 50) % 2 == 0 and st.samus_x > 140
            else ("RIGHT" if st.samus_x < 195 else "LEFT")
        )
        keys = (direction, "X") if frame % 18 < 2 else (direction,)
        hold(session, 1, *keys, reason=f"{label}_bomb_beetoms")
    if session.state.enemies_killed < session.state.num_enemies:
        raise TimeoutError(f"{label}: Beetoms not cleared: {session.state}")

    # 2. Unmorph, hop onto col 7 step (y=139), break col 5 ceiling, grab E-Tank (299/299 HP!).
    unmorph(session)
    hold(session, 3, "LEFT", reason=f"{label}_face_l")
    max_hp0 = int(session.state.max_health)
    for frame in range(140):
        st = session.state
        if st.samus_x <= 94 and st.samus_y <= 142 and st.velocity_y == 0:
            break
        if st.samus_y > 142 and frame % 24 < 12:
            hold(session, 1, "LEFT", "B", "A", reason=f"{label}_hop_step")
        else:
            hold(session, 1, "LEFT", "B", reason=f"{label}_to_c5")
    for _ in range(30):
        x = session.state.samus_x
        if 86 <= x <= 93:
            break
        hold(session, 1, "LEFT" if x > 93 else "RIGHT", reason=f"{label}_align_c5")
    hold(session, 6, "UP", reason=f"{label}_aim_up")
    hold(session, 3, "UP", "X", reason=f"{label}_break_ceil")
    hold(session, 4, "UP", reason=f"{label}_aim_gap")
    hold(session, 3, "UP", "X", reason=f"{label}_break_ceil2")
    for frame in range(140):
        st = session.state
        if int(st.max_health) > max_hp0:
            break
        if frame % 34 < 24:
            keys = ("UP", "A", "X") if frame % 6 == 0 else ("UP", "A")
        else:
            keys = ("LEFT",) if st.samus_x > 92 else (("RIGHT",) if st.samus_x < 86 else ())
        hold(session, 1, *keys, reason=f"{label}_grab_etank")
    if int(session.state.max_health) <= max_hp0:
        raise RuntimeError(f"{label}: Warehouse E-Tank not collected: {session.state}")

    # 3. Dismiss Super Norfair message box and exit right to Zeela Room.
    wait_sn_message(session, label=f"{label}_msg")
    hold(session, 3, "RIGHT", reason=f"{label}_face_r")
    for frame in range(260):
        st = session.state
        if st.room_id == ROOM_ZEELA or st.game_state != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_ZEELA, settle_frames=240, label=label)
        keys = ["RIGHT", "B"]
        if st.samus_x >= 185 and st.samus_y > 142 and frame % 16 < 8:
            keys.append("A")
        if frame % 6 == 0:
            keys.append("X")
        hold(session, 1, *keys, reason=f"{label}_exit")
    raise TimeoutError(f"{label}: Zeela exit did not settle: {session.state}")


# ---------------------------------------------------------------------------
# v2 Speed-Shave Skills (additive only — zero changes to v1 functions above)
# ---------------------------------------------------------------------------


def play_sn_early_supers_pickup_v2(session: ControllerSession) -> SuperMetroidState:
    """v2 R32: align entry phase cleanly into verified Early Supers mockball + pickup."""
    from super_metroid.routes.rooms.brinstar.big_pink import _Lab
    from super_metroid.routes.rooms.brinstar.early_supers import (
        _collect_supers,
        _hold,
        _mockball,
    )

    label = "sn_rbo_early_supers_v2"
    require_room(session, ROOM_EARLY_SUPERS, label)
    env = session.env
    lab = _Lab(env)
    entry = lab.blob()
    collect_acts = None
    try:
        for pre in (
            (),
            (("RIGHT", "B"),) * 2,
            (("RIGHT", "B"),) * 4,
            (("RIGHT", "B"),) * 6,
            ((),) * 2,
            ((),) * 4,
            ((),) * 8,
            (("RIGHT", "B"),) * 10,
            (("RIGHT", "B"),) * 14,
            (("RIGHT", "B"),) * 18,
            (("RIGHT", "B"),) * 24,
        ):
            lab.restore(entry)
            lab.actions.clear()
            try:
                for btns in pre:
                    _hold(lab, 1, *btns)
                _mockball(lab)
                _collect_supers(lab)
                if lab.state().max_super_missiles < 5:
                    raise RuntimeError("no supers collected")
                collect_acts = list(lab.actions)
                break
            except RuntimeError:
                continue
    finally:
        lab.restore(entry)
    if collect_acts is None:
        raise RuntimeError(f"{label}: could not align mockball from {session.state}")
    for act in collect_acts:
        session.step(act, f"{label}_collect")

    wait_sn_message(session, label=f"{label}_msg")
    west_cap = 0x10002 + 2 * (22 * 48 + 1)
    st2 = session.state
    play_door_leg(session, (BeamSpec(
        room=ROOM_EARLY_SUPERS,
        guide=((st2.samus_x, st2.samus_y), (70, 140), (71, 235), (66, 327), (49, 383), (20, 395)),
        chords=(
            "D", "D+X", "L", "R", "L+B", "L+B+X", "L+B+A+X",
            "L+A+X", "L+X", "L+A", "L+B+A", "U", "A", "X", "-",
        ),
        goal="door",
        goal_x=(0, 42),
        goal_y=(370, 415),
        chunk=2,
        width=200,
        per_cell=20,
        tube=76.0,
        speed_weight=10.0,
        max_frames=180,
        extra_frames=6,
        max_damage=24,
        watch=((west_cap, 0x1000), (0x0CCE, 1), (0x0A1C, 1)),
        reward=((west_cap, 0x1000, 8, 80.0), (west_cap, 0x1000, 0, 140.0), (0x0CCE, 1, 1, 15.0)),
    ),), ROOM_GREEN_MAIN_SHAFT, label=f"{label}_exit", keep=4, settle_frames=260)
    return session.state


def play_sn_ghz_to_noob_bridge_v2(session: ControllerSession) -> SuperMetroidState:
    """v2 R36: Green Hill Zone -> Noob Bridge (0x9E52 -> 0x9FBA) with Zebbo +20E + robust gate switch chords."""
    from super_metroid.routes.controller_common import wait_ordinary_room
    from super_metroid.routes.rooms.brinstar.early_brinstar import (
        _GHZ_EAST_CAP,
        _GHZ_GATE_BODY,
        _GHZ_GATE_SWITCH,
    )

    label = "sn_rbo_ghz_to_noob_v2"
    require_room(session, ROOM_GHZ, label)

    # 1. Cancel Supers to Beam while sprinting to x=285 in front of Zebbo pipe #1.
    if int(session.state.selected_item) != 0:
        hold(session, 1, "RIGHT", "B", "Y", reason=f"{label}_cancel_beam")
    for _ in range(120):
        if session.state.samus_x >= 285:
            break
        hold(session, 1, "RIGHT", "B", reason=f"{label}_to_zebbo")

    # 2. Shoot Zebbo #1 and hop to collect its +20 Big Energy drop.
    e_before = int(session.state.health)
    hold(session, 3, "RIGHT", "R", reason=f"{label}_aim_zebbo")
    hold(session, 2, "RIGHT", "R", "X", reason=f"{label}_shoot_zebbo")
    hold(session, 14, reason=f"{label}_brake_zebbo")
    hold(session, 10, "RIGHT", "A", reason=f"{label}_hop_zebbo")
    for _ in range(40):
        hold(session, 1, "RIGHT", reason=f"{label}_catch_zebbo")
        if int(session.state.health) >= e_before + 10:
            break

    # 3. Sprint down the upper ridge with a single jump at x=540 to clear Sidehopper #0.
    j, did1 = 0, False
    for _ in range(300):
        st = session.state
        if st.samus_x >= 1020 and st.samus_y >= 675:
            break
        if j > 0:
            j -= 1
            hold(session, 1, "RIGHT", "B", "A", reason=f"{label}_j1")
        elif not did1 and st.samus_x >= 540 and st.vertical_direction == 0:
            did1 = True
            j = 13
            hold(session, 1, "RIGHT", "B", "A", reason=f"{label}_j1_start")
        else:
            hold(session, 1, "RIGHT", "B", reason=f"{label}_sprint1")

    # 3. Beam past Sidehopper #1 onto the blue gate pillar / floor (x >= 1456).
    play_beam(session, BeamSpec(
        room=ROOM_GHZ,
        guide=((session.state.samus_x, session.state.samus_y), (1180, 720), (1320, 770), (1468, 845)),
        chords=("R+B", "R+B+A", "R+B+X", "R+A", "R", "A", "-"),
        goal="region",
        goal_x=(1456, 1560),
        goal_y=(780, 945),
        chunk=3,
        width=180,
        per_cell=18,
        tube=160.0,
        speed_weight=8.0,
        energy_weight=35.0,
        max_frames=200,
        max_damage=12,
        jobs=4,
    ), label=f"{label}_pillar")

    # 4. Drop to floor against the blue gate (x~1588, y=939) and shoot UP/UP-RIGHT to open switch (55, 99) -> body (57, 100)!
    from super_metroid.routes.controller_common import read_room_tile_type

    for _ in range(90):
        st = session.state
        if int(st.samus_x) >= 1584 and int(st.samus_y) >= 930 and st.vertical_direction == 0:
            break
        hold(session, 1, "RIGHT", "B", reason=f"{label}_to_gate")
    for t in range(110):
        if read_room_tile_type(session.env, 57, 100) == 0:
            break
        if read_room_tile_type(session.env, 55, 99) != 0:
            # Stand at x~1538..1548 aiming up-right (R) OR under c99 aiming UP!
            if int(session.state.samus_x) > 1552:
                hold(session, 1, "LEFT", "B", reason=f"{label}_align_sw")
            elif t % 6 < 2:
                hold(session, 1, "RIGHT", "R", "X", reason=f"{label}_shoot_sw")
            else:
                hold(session, 1, "RIGHT", "R", reason=f"{label}_aim_sw")
        else:
            hold(session, 1, "RIGHT", "B", reason=f"{label}_wait_gate")
    if read_room_tile_type(session.env, 57, 100) != 0:
        raise RuntimeError(f"{label}: GHZ blue gate did not open at {session.state}")

    # 5. Sprint through the east door into Noob Bridge (0x9FBA).
    play_beam(session, BeamSpec(
        room=ROOM_GHZ,
        guide=((session.state.samus_x, session.state.samus_y), (1680, 939), (1815, 939), (1955, 896), (2032, 912)),
        chords=("R+B", "R+B+A", "R+B+X", "R+B+A+X", "U+R+B", "U", "R+X", "R+A", "A", "R", "-"),
        goal="door",
        goal_x=(2010, 2048),
        goal_y=(880, 940),
        chunk=2,
        width=200,
        per_cell=20,
        tube=128.0,
        speed_weight=10.0,
        energy_weight=35.0,
        max_frames=210,
        extra_frames=8,
        max_damage=12,
        jobs=4,
        watch=((_GHZ_EAST_CAP, 0x1000), (0x0B64, 8), (0x18A8, 8)),
        reward=((_GHZ_EAST_CAP, 0x1000, 8, 60.0), (_GHZ_EAST_CAP, 0x1000, 0, 140.0)),
    ), label=f"{label}_door")
    return wait_ordinary_room(session, ROOM_NOOB, settle_frames=240, label=label)


# ---------------------------------------------------------------------------
# Pre-Lower-Norfair stockup detour (from R192 0xB026): Warehouse E-Tank (+100 E),
# Beta PB (+5 PB), Climb Supers (+5 S), Gunship refill -> back to 0xAF14.
# ---------------------------------------------------------------------------


def play_sn_un_farm_bottom_to_frog(session: ControllerSession) -> SuperMetroidState:
    """0xAF72 (bottom-left from 0xB139) -> open blue gate (6,21) -> break r18 -> top-left -> 0xB106 Frog Speedway."""
    from super_metroid.ram import read_wram_u16
    from super_metroid.routes.controller_common import ensure_beam_ready
    from super_metroid.routes.rooms.room_ids import ROOM_FROG_SPEEDWAY, ROOM_UPPER_NORFAIR_FARM
    from super_metroid.routes.skills.beam import play_door_leg, with_pumps

    label = "sn_stock_un_farm_to_frog"
    require_room(session, ROOM_UPPER_NORFAIR_FARM, label)
    ensure_beam_ready(session, label=label)
    env = session.env
    gate_body = 0x10002 + 2 * (22 * 32 + 6)
    for f in range(180):
        if (read_wram_u16(env, gate_body) >> 12) == 0:
            break
        st = session.state
        x = int(st.samus_x)
        if x < 50:
            hold(session, 1, "RIGHT", reason=f"{label}_g_r")
        elif x > 80:
            hold(session, 1, "LEFT", reason=f"{label}_g_l")
        elif not st.facing_right:
            hold(session, 1, "RIGHT", reason=f"{label}_g_f")
        else:
            hold(session, 1, "R", *(("X",) if f % 6 == 0 else ()), reason=f"{label}_g_shoot")
    r18_c15 = 0x10002 + 2 * (18 * 32 + 15)
    r18_c16 = 0x10002 + 2 * (18 * 32 + 16)
    for f in range(160):
        st = session.state
        if (read_wram_u16(env, r18_c15) >> 12) == 0 or (read_wram_u16(env, r18_c16) >> 12) == 0:
            break
        x = int(st.samus_x)
        if x < 236:
            hold(session, 1, "RIGHT", "B", reason=f"{label}_to_mid")
        elif x > 268:
            hold(session, 1, "LEFT", "B", reason=f"{label}_to_mid_l")
        else:
            hold(session, 1, "UP", *(("X",) if f % 5 == 0 else ()), reason=f"{label}_shoot_r18")

    st1 = session.state
    cap_w = 0x10002 + 2 * (6 * 32 + 1)
    spec = BeamSpec(
        room=ROOM_UPPER_NORFAIR_FARM,
        guide=((st1.samus_x, st1.samus_y), (248, 395), (256, 310), (248, 220), (235, 145), (140, 139), (16, 139)),
        chords=with_pumps(("-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "L+B+A", "R+B+A", "U+X", "L+X", "L+B+X")),
        goal="door",
        goal_x=(0, 42),
        goal_y=(96, 168),
        chunk=3,
        width=220,
        per_cell=26,
        tube=125.0,
        speed_weight=12.0,
        energy_weight=6.0,
        max_damage=95,
        max_frames=360,
        max_drop=96,
        miss_cost=14.0,
        footing_quota=0.25,
        segment_climbing=True,
        extra_frames=6,
        watch=((cap_w, 0x1000), (0x0CCE, 1)),
        reward=((cap_w, 0x1000, 8, 160.0), (cap_w, 0x1000, 0, 240.0)),
    )
    return play_door_leg(session, (spec,), ROOM_FROG_SPEEDWAY, label=label, keep=4, settle_frames=260)


def play_sn_warehouse_to_zeela_hj(session: ControllerSession) -> SuperMetroidState:
    """Warehouse Entrance (0xA6A1 -> 0xA471) with Hi-Jump (no Space Jump): 1-Super r09 c15, wall-jump east to Zeela."""
    from super_metroid.routes.controller_common import fast_select_weapon, is_morph, unmorph
    from super_metroid.routes.rooms.room_ids import ROOM_WAREHOUSE, ROOM_ZEELA
    from super_metroid.routes.skills.beam import play_door_leg, with_pumps

    label = "sn_stock_wh_to_zeela"
    require_room(session, ROOM_WAREHOUSE, label)
    if is_morph(session.state.pose):
        unmorph(session)
    s0 = session.state.super_missiles
    for f in range(90):
        st = session.state
        if st.super_missiles < s0:
            break
        if st.selected_item != 2:
            keys = ["RIGHT", "B"]
            if f % 2 == 0:
                keys.append("SELECT" if st.selected_item < 2 else "Y")
            hold(session, 1, *keys, reason=f"{label}_run_sel")
            continue
        if st.samus_x < 168:
            hold(session, 1, "RIGHT", "B", reason=f"{label}_run")
        elif st.pose not in (39, 40, 113, 114):
            hold(session, 1, "DOWN", reason=f"{label}_crouch")
        else:
            hold(session, 1, "DOWN", "X", reason=f"{label}_fire_s")
    if session.state.super_missiles >= s0:
        fast_select_weapon(session, 2, label=f"{label}_sel_fb")
        for _ in range(12):
            if session.state.super_missiles < s0:
                break
            hold(session, 1, "DOWN", "X", reason=f"{label}_fire_fb")
    if session.state.selected_item != 0:
        hold(session, 1, "DOWN", "Y", reason=f"{label}_beam")

    blk = 0x10002 + 2 * (9 * 48 + 15)
    cap = 0x10002 + 2 * (6 * 48 + 46)
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=ROOM_WAREHOUSE,
            guide=((st.samus_x, st.samus_y), (256, 153), (312, 165), (370, 225)),
            chords=("-", "R", "D", "U", "A", "R+B", "R+D", "R+U", "R+A", "R+B+A", "D+A", "R+D+A", "R+B+D+A"),
            goal="region",
            goal_x=(345, 420),
            goal_y=(195, 315),
            chunk=3,
            width=180,
            per_cell=22,
            tube=140.0,
            watch=((blk, 0x1000),),
            reward=((blk, 0x1000, 0, 180.0),),
            max_damage=45,
            energy_weight=2.0,
            max_frames=180,
        ),
        label=f"{label}_under",
    )
    st = session.state
    spec = BeamSpec(
        room=ROOM_WAREHOUSE,
        guide=((st.samus_x, st.samus_y), (435, 250), (465, 160), (540, 145), (650, 145), (748, 139)),
        chords=with_pumps(("-", "L", "R", "A", "U", "L+A", "R+A", "R+B", "R+B+A", "L+B+A", "R+X", "R+B+X", "R+A+X", "R+B+A+X")),
        goal="door",
        goal_x=(720, 768),
        goal_y=(90, 175),
        chunk=3,
        width=220,
        per_cell=26,
        tube=130.0,
        watch=((cap, 0x1000), (0x0CCE, 1)),
        reward=((cap, 0x1000, 8, 100.0), (cap, 0x1000, 0, 200.0)),
        max_damage=60,
        energy_weight=2.0,
        max_frames=300,
        max_drop=130,
        miss_cost=16.0,
        footing_quota=0.25,
    )
    return play_door_leg(session, (spec,), ROOM_ZEELA, label=f"{label}_door", keep=4, settle_frames=260)


def play_sn_zeela_etank_to_warehouse_hj(session: ControllerSession) -> SuperMetroidState:
    """Zeela Room (0xA471 from Warehouse E-Tank at bottom-left -> 0xA6A1) with Hi-Jump."""
    from super_metroid.routes.controller_common import ensure_beam_ready
    from super_metroid.routes.rooms.room_ids import ROOM_WAREHOUSE, ROOM_ZEELA
    from super_metroid.routes.skills.beam import play_door_leg

    label = "sn_stock_zeela_to_wh"
    require_room(session, ROOM_ZEELA, label)
    ensure_beam_ready(session, label=label)
    st = session.state
    shot_blk = 0x10002 + 2 * (10 * 32 + 2)
    door_cap = 0x10002 + 2 * (6 * 32 + 1)
    spec = BeamSpec(
        room=ROOM_ZEELA,
        guide=((st.samus_x, st.samus_y), (90, 383), (98, 320), (103, 268), (80, 232), (60, 215), (41, 178), (17, 138)),
        chords=(
            "-", "L", "R", "A", "U", "X", "U+L", "U+R",
            "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A",
            "U+X", "U+A", "U+A+X", "L+X", "L+B+X", "L+A+X", "L+B+A+X",
            "L+U+X", "R+U+X", "L+r+X", "L+r+A+X",
        ),
        goal="door",
        goal_x=(0, 48),
        goal_y=(90, 170),
        chunk=2,
        width=260,
        per_cell=26,
        tube=110.0,
        speed_weight=10.0,
        energy_weight=2.0,
        max_damage=70,
        max_frames=260,
        watch=((shot_blk, 0x1000), (door_cap, 0x1000)),
        reward=((shot_blk, 0x1000, 0, 260.0), (door_cap, 0x1000, 8, 180.0), (door_cap, 0x1000, 0, 340.0)),
        max_drop=80,
        miss_cost=18.0,
        footing_quota=0.22,
    )
    return play_door_leg(session, (spec,), ROOM_WAREHOUSE, label=label, keep=4, settle_frames=260)


def play_sn_warehouse_east_to_east_tunnel_hj(session: ControllerSession) -> SuperMetroidState:
    """Warehouse Entrance (0xA6A1 east door from Zeela -> 0xCF80 East Tunnel) with Hi-Jump."""
    from super_metroid.routes.controller_common import fast_select_weapon
    from super_metroid.routes.rooms.room_ids import ROOM_EAST_TUNNEL, ROOM_WAREHOUSE
    from super_metroid.routes.skills.beam import play_door_leg

    label = "sn_stock_wh_east_to_et"
    require_room(session, ROOM_WAREHOUSE, label)
    if session.state.selected_item:
        hold(session, 1, "LEFT", "B", "Y", reason=f"{label}_beam")
    s0 = session.state.super_missiles
    for f in range(110):
        st = session.state
        if st.super_missiles < s0:
            break
        if st.selected_item != 2:
            keys = ["LEFT", "B"]
            if f % 2 == 0:
                keys.append("SELECT" if st.selected_item < 2 else "Y")
            hold(session, 1, *keys, reason=f"{label}_run_sel")
        elif st.samus_x > 540:
            hold(session, 1, "LEFT", "B", reason=f"{label}_run_west")
        elif st.vertical_direction != 0 or st.samus_y < 148:
            hold(session, 1, "LEFT", "B", reason=f"{label}_land_west")
        else:
            hold(session, 1, "LEFT", "B", "X", reason=f"{label}_fire_s")
    if session.state.super_missiles >= s0:
        fast_select_weapon(session, 2, label=f"{label}_sel_fb")
        for _ in range(10):
            if session.state.super_missiles < s0:
                break
            hold(session, 1, "LEFT", "X", reason=f"{label}_fire_fb")
    if session.state.selected_item != 0:
        hold(session, 1, "LEFT", "B", "Y", reason=f"{label}_beam_back")
    st = session.state
    blk = 0x10002 + 2 * (9 * 48 + 15)
    cap = 0x10002 + 2 * (7 * 48 + 1)
    spec = BeamSpec(
        room=ROOM_WAREHOUSE,
        guide=((st.samus_x, st.samus_y), (400, 155), (315, 155), (250, 155), (180, 139), (80, 139), (8, 139)),
        chords=(
            "-", "L", "R", "A", "D", "U", "X",
            "L+B", "L+A", "L+B+A", "D+A", "L+D", "L+D+A", "L+B+D+A",
            "L+X", "L+B+X", "L+A+X", "L+B+A+X",
        ),
        goal="door",
        goal_x=(0, 48),
        goal_y=(90, 170),
        chunk=3,
        width=240,
        per_cell=26,
        tube=140.0,
        max_damage=70,
        energy_weight=2.0,
        max_frames=360,
        watch=((blk, 0x1000), (cap, 0x1000)),
        reward=((blk, 0x1000, 0, 180.0), (cap, 0x1000, 8, 120.0), (cap, 0x1000, 0, 240.0)),
    )
    return play_door_leg(session, (spec,), ROOM_EAST_TUNNEL, label=label, keep=4, settle_frames=260)


def play_sn_caterpillar_to_beta_pb_direct(session: ControllerSession) -> SuperMetroidState:
    """Caterpillar (0xA322 -> 0xA37C Beta PB): direct climb to r54 west door (no Gunship loop)."""
    from super_metroid.routes.controller_common import (
        ensure_beam_ready,
        morph_pose_confirmed,
        read_room_tile_type,
        unmorph,
        wait_ordinary_room,
    )
    from super_metroid.routes.super_norfair_rbo.maridia import (
        ROOM_BETA_PB,
        ROOM_CATERPILLAR,
        _required_door_weapon,
        _select_item,
    )

    label = "sn_stock_cat_to_beta"
    require_room(session, ROOM_CATERPILLAR, label)
    ensure_beam_ready(session, label=label)
    unmorph(session)
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=ROOM_CATERPILLAR,
            guide=((st.samus_x, st.samus_y), (112, 1340), (112, 1240), (144, 1140), (112, 1040), (128, 950), (62, 907)),
            chords=("-", "L", "R", "A", "L+A", "R+A", "L+B+A", "R+B+A"),
            goal="region",
            goal_x=(36, 92),
            goal_y=(888, 916),
            goal_grounded=True,
            chunk=4,
            width=180,
            per_cell=20,
            tube=110.0,
            speed_weight=8.0,
            energy_weight=4.0,
            max_frames=520,
            max_damage=90,
            max_drop=64,
            miss_cost=30.0,
            footing_quota=0.25,
        ),
        label=f"{label}_climb",
    )
    env = session.env
    if read_room_tile_type(env, 54, 1) != 0:
        weapon = _required_door_weapon(env, 54, 1)
        if weapon == 3:
            _select_item(session, 3, label=label)
            morph_pose_confirmed(session, label=f"{label}_m")
            pb0 = int(session.state.power_bombs)
            for _ in range(16):
                hold(session, 1, "X", reason=f"{label}_pb")
                if int(session.state.power_bombs) < pb0:
                    break
            for _ in range(210):
                if read_room_tile_type(env, 54, 1) == 0:
                    break
                hold(session, 1, reason=f"{label}_pbw")
            unmorph(session)
            ensure_beam_ready(session, label=label)
        else:
            if weapon == 2:
                _select_item(session, 2, label=label)
            for f in range(90):
                if read_room_tile_type(env, 54, 1) == 0:
                    break
                s = session.state
                if s.samus_x < 48:
                    hold(session, 1, "RIGHT", reason=f"{label}_sp")
                elif int(s.facing) != 4:
                    hold(session, 1, "LEFT", reason=f"{label}_fc")
                else:
                    hold(session, 1, *(("X",) if f % (30 if weapon == 2 else 6) == 0 else ()), reason=f"{label}_op")
            ensure_beam_ready(session, label=label)
    for f in range(120):
        s = session.state
        if int(s.room_id) == ROOM_BETA_PB or int(s.game_state) != 8 or s.door_transition:
            return wait_ordinary_room(session, ROOM_BETA_PB, settle_frames=260, label=label)
        hold(session, 1, "LEFT", "B", *(("X",) if read_room_tile_type(env, 54, 1) != 0 and f % 6 == 0 else ()), reason=f"{label}_in")
    raise TimeoutError(f"{label}: missed Beta PB door: {session.state}")


def play_sn_beta_pb_collect_and_exit(session: ControllerSession) -> SuperMetroidState:
    """Beta Power Bomb Room (0xA37C -> 0xA322): clear upper pirates, collect Beta PB (+5 max PB -> 25), exit east."""
    from super_metroid.routes.controller_common import ensure_beam_ready, fast_select_weapon, morph_pose_confirmed
    from super_metroid.routes.skills.beam import play_door_leg
    from super_metroid.routes.super_norfair_rbo.maridia import ROOM_BETA_PB, ROOM_CATERPILLAR, list_enemies
    from super_metroid.routes.super_norfair_rbo.opening import wait_sn_message

    label = "sn_stock_beta_pb_collect"
    require_room(session, ROOM_BETA_PB, label)
    ensure_beam_ready(session, label=label)
    pb_max0 = int(session.state.max_power_bombs)

    # 1. Clear the 3 upper Red Pirates (320 HP each) fast with Supers before laying PB (refilled at Gunship).
    fast_select_weapon(session, 2, label=f"{label}_sel_s")
    last_shot = -20
    for f in range(360):
        st = session.state
        pirates = [e for e in list_enemies(session) if e.hp > 0 and e.y <= 165]
        if not pirates:
            break
        if int(st.super_missiles) == 0 and int(st.selected_item) != 0:
            ensure_beam_ready(session, label=f"{label}_beam_fb")
        target = min(pirates, key=lambda e: abs(e.x - st.samus_x))
        dx = target.x - st.samus_x
        dy_up = st.samus_y - target.y
        cd = 14 if int(st.selected_item) == 2 else 6
        if dy_up >= 22:
            if abs(dx) > 12:
                hold(session, 1, "LEFT" if dx < 0 else "RIGHT", "B", reason=f"{label}_up_al")
            elif f - last_shot >= cd:
                hold(session, 1, "UP", "X", reason=f"{label}_up_sh")
                last_shot = f
            else:
                hold(session, 1, "UP", reason=f"{label}_up_w")
        else:
            want_left = dx < 0
            if (int(st.facing) == 4) != want_left:
                hold(session, 1, "LEFT" if want_left else "RIGHT", reason=f"{label}_turn")
            elif abs(dx) > 140:
                hold(session, 1, "LEFT" if want_left else "RIGHT", "B", reason=f"{label}_close")
            elif f - last_shot >= cd:
                hold(session, 1, "X", reason=f"{label}_sh")
                last_shot = f
            else:
                hold(session, 1, reason=f"{label}_w")
    ensure_beam_ready(session, label=f"{label}_beam_post")

    # 2. Move to c7..8 (x~128), lay 1 PB to open r10, drop cleanly down c7..8 to grab Beta PB at (72, 304)!
    for f in range(240):
        st = session.state
        if 124 <= st.samus_x <= 134 and st.vertical_direction == 0:
            break
        hold(session, 1, "LEFT" if st.samus_x > 134 else "RIGHT", "B", reason=f"{label}_pos_c7")
    fast_select_weapon(session, 3, label=f"{label}_sel_pb")
    morph_pose_confirmed(session, label=f"{label}_m")
    pb0 = int(session.state.power_bombs)
    for _ in range(16):
        hold(session, 1, "X", reason=f"{label}_lay_pb")
        if int(session.state.power_bombs) < pb0:
            break
    ensure_beam_ready(session, label=f"{label}_beam")
    for f in range(320):
        st = session.state
        if int(st.max_power_bombs) > pb_max0:
            break
        if st.samus_y < 275:
            d = ("LEFT",) if st.samus_x > 130 else (("RIGHT",) if st.samus_x < 126 else ())
            hold(session, 1, *d, reason=f"{label}_drop")
        else:
            if st.pose in (0x1D, 0x1E, 0x1F, 0x31, 0x32, 0x41):
                hold(session, 1, *(("UP",) if f % 2 == 0 else ()), reason=f"{label}_unm")
            else:
                hold(session, 1, "LEFT", "B", *(("X",) if f % 8 == 0 else ()), reason=f"{label}_grab")
    wait_sn_message(session, label=f"{label}_box")
    if int(session.state.max_power_bombs) <= pb_max0:
        raise RuntimeError(f"{label}: Beta PB not collected: {session.state}")

    # 3. Climb straight up c7..8 shaft and hop right across the PB hole to the east door (0xA322)!
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=ROOM_BETA_PB,
            guide=((st.samus_x, st.samus_y), (128, 280), (128, 210), (128, 128)),
            chords=("-", "L", "R", "A", "U", "L+A", "R+A", "L+B+A", "R+B+A"),
            goal="region",
            goal_x=(110, 165),
            goal_y=(90, 145),
            goal_grounded=False,
            chunk=3,
            width=240,
            per_cell=26,
            tube=130.0,
            speed_weight=8.0,
            energy_weight=2.0,
            max_damage=160,
            max_frames=320,
            max_drop=130,
            miss_cost=14.0,
            footing_quota=0.28,
            watch=((0x18A8, 4),),
        ),
        label=f"{label}_climb",
    )
    st2 = session.state
    cap = 0x10002 + 2 * (6 * 32 + 30)
    spec = BeamSpec(
        room=ROOM_BETA_PB,
        guide=((st2.samus_x, st2.samus_y), (220, 130), (310, 125), (400, 135), (492, 139)),
        chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A", "R+X", "R+B+X", "R+B+A+X"),
        goal="door",
        goal_x=(472, 512),
        goal_y=(96, 168),
        chunk=3,
        width=260,
        per_cell=28,
        tube=160.0,
        speed_weight=10.0,
        energy_weight=2.0,
        max_damage=220,
        max_frames=420,
        watch=((cap, 0x1000), (0x18A8, 4)),
        reward=((cap, 0x1000, 8, 100.0), (cap, 0x1000, 0, 200.0)),
    )
    return play_door_leg(session, (spec,), ROOM_CATERPILLAR, label=f"{label}_exit", keep=4, settle_frames=260)


def play_sn_caterpillar_to_red_elevator_hj(session: ControllerSession) -> SuperMetroidState:
    """Caterpillar (0xA322 -> 0x962A Red Brinstar Elevator) with Hi-Jump (no Space Jump)."""
    from super_metroid.ram import read_wram_u16
    from super_metroid.routes.controller_common import ensure_beam_ready, unmorph, wait_ordinary_room
    from super_metroid.routes.super_norfair_rbo.maridia import ROOM_CATERPILLAR

    ROOM_RED_ELEV = 0x962A
    label = "sn_stock_cat_to_redelev"
    require_room(session, ROOM_CATERPILLAR, label)
    ensure_beam_ready(session, label=label)
    unmorph(session)
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=ROOM_CATERPILLAR,
            guide=((st.samus_x, st.samus_y), (128, 860), (80, 740), (128, 683)),
            chords=("-", "L", "R", "A", "L+A", "R+A", "L+B+A", "R+B+A"),
            goal="region",
            goal_x=(112, 144),
            goal_y=(670, 695),
            goal_grounded=True,
            chunk=4,
            width=180,
            per_cell=20,
            tube=110.0,
            speed_weight=8.0,
            energy_weight=8.0,
            max_frames=520,
            max_damage=80,
            max_drop=64,
            miss_cost=30.0,
            footing_quota=0.25,
        ),
        label=f"{label}_climb",
    )
    for _ in range(45):
        s = session.state
        if 124 <= s.samus_x <= 132 and s.vertical_direction == 0:
            break
        hold(session, 1, *(("RIGHT",) if s.samus_x < 126 else (("LEFT",) if s.samus_x > 130 else ())), reason=f"{label}_ce")
    for f in range(600):
        s = hold(session, 1, *(("UP",) if f % 4 < 2 else ()), reason=f"{label}_elev")
        if int(s.room_id) == ROOM_RED_ELEV:
            wait_ordinary_room(session, ROOM_RED_ELEV, settle_frames=360, label=f"{label}_el")
            break
    else:
        raise TimeoutError(f"{label}: Red Elevator did not reach 0x962A: {session.state}")
    for _ in range(300):
        if read_wram_u16(session.env, 0x0E18) == 0 and session.state.vertical_direction == 0:
            break
        hold(session, 1, reason=f"{label}_arr")
    return session.state


def play_sn_red_elevator_to_crateria_hj(session: ControllerSession) -> SuperMetroidState:
    """Red Brinstar Elevator (0x962A -> 0x948C Crateria Kihunter) with Hi-Jump (no Space Jump)."""
    from super_metroid.routes.controller_common import (
        ensure_beam_ready,
        ensure_morph,
        fast_select_weapon,
        read_room_tile_type,
        unmorph,
        wait_ordinary_room,
    )

    ROOM_RED_ELEV = 0x962A
    ROOM_KIHUNTER = 0x948C
    label = "sn_stock_redelev_to_kih"
    require_room(session, ROOM_RED_ELEV, label)
    ensure_beam_ready(session, label=label)
    env = session.env
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=ROOM_RED_ELEV,
            guide=((st.samus_x, st.samus_y), (188, 130), (188, 90), (128, 91)),
            chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A"),
            goal="region",
            goal_x=(114, 142),
            goal_y=(80, 98),
            goal_grounded=True,
            chunk=3,
            width=120,
            per_cell=16,
            tube=96.0,
            max_frames=200,
            max_damage=20,
        ),
        label=f"{label}_top",
    )
    if read_room_tile_type(env, 2, 6) != 0:
        for f in range(18):
            if read_room_tile_type(env, 2, 6) == 0:
                break
            hold(session, 1, "UP", *(("X",) if f % 4 == 0 else ()), reason=f"{label}_bcap")
    if read_room_tile_type(env, 2, 6) != 0:
        ensure_morph(session)
        fast_select_weapon(session, 3, label=f"{label}_sel_pb")
        pb0 = int(session.state.power_bombs)
        for _ in range(12):
            if int(session.state.power_bombs) < pb0:
                break
            hold(session, 2, "X", reason=f"{label}_pb")
            hold(session, 2, reason=f"{label}_pbw")
        ensure_beam_ready(session, label=f"{label}_rebeam")
        for _ in range(190):
            if read_room_tile_type(env, 2, 6) == 0:
                break
            hold(session, 1, reason=f"{label}_wait_pb")
        unmorph(session)
        ensure_beam_ready(session, label=f"{label}_st")
    hold(session, 2, reason=f"{label}_rel_a")
    for f in range(100):
        s = session.state
        if int(s.room_id) == ROOM_KIHUNTER or int(s.game_state) != 8 or s.door_transition:
            return wait_ordinary_room(session, ROOM_KIHUNTER, settle_frames=260, label=label)
        dx = 128 - s.samus_x
        st_h = ("RIGHT",) if dx > 6 else (("LEFT",) if dx < -6 else ())
        hold(session, 1, *st_h, *(("A",) if f % 48 < 44 else ()), reason=f"{label}_up")
    raise TimeoutError(f"{label}: missed 0x948C ceiling hatch: {session.state}")


def play_sn_crateria_kihunter_to_moat_hj(session: ControllerSession) -> SuperMetroidState:
    """Crateria Kihunter (0x948C -> 0x95FF Moat) with Hi-Jump (no Space Jump)."""
    from super_metroid.ram import read_wram_u16
    from super_metroid.routes.controller_common import ensure_beam_ready

    ROOM_KIHUNTER = 0x948C
    ROOM_MOAT = 0x95FF
    label = "sn_stock_kih_to_moat"
    require_room(session, ROOM_KIHUNTER, label)
    ensure_beam_ready(session, label=label)
    env = session.env
    w_kh = read_wram_u16(env, 0x07A5)
    b13 = 0x10002 + 2 * (13 * w_kh + 23)
    dcap_e = 0x10002 + 2 * (6 * w_kh + 46)
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=ROOM_KIHUNTER,
            guide=(
                (st.samus_x, st.samus_y),
                (415, 610), (368, 530), (415, 460), (355, 395),
                (395, 300), (376, 248), (376, 170), (540, 150), (716, 139),
            ),
            chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A", "U+X", "U+A+X", "R+B+X", "R+X"),
            goal="region",
            goal_x=(698, 734),
            goal_y=(120, 146),
            goal_grounded=True,
            watch=((b13, 0x1000),),
            reward=((b13, 0x1000, 0, 200.0),),
            chunk=4,
            width=180,
            per_cell=20,
            tube=115.0,
            speed_weight=10.0,
            energy_weight=12.0,
            max_frames=650,
            max_damage=18,
            max_drop=64,
            miss_cost=30.0,
            footing_quota=0.25,
        ),
        label=f"{label}_up",
    )
    from super_metroid.routes.controller_common import (
        ensure_morph,
        fast_select_weapon,
        read_room_tile_type,
        unmorph,
        wait_ordinary_room,
    )
    from super_metroid.routes.super_norfair_rbo.maridia import _required_door_weapon

    # Open yellow PB door (6, 46) if locked (hop up r10 step & shoot Kihunter!), then dash east into Moat (0x95FF)!
    for f in range(90):
        st = session.state
        if st.samus_x >= 706 and st.samus_y <= 144 and st.vertical_direction == 0:
            break
        if st.samus_y > 144 and st.vertical_direction == 0:
            hold(session, 10, "RIGHT", "B", "A", reason=f"{label}_step_up")
        else:
            hold(session, 1, "RIGHT", "B", *(("X",) if f % 5 == 0 else ()), reason=f"{label}_to_door")
    if read_room_tile_type(env, 6, 46) != 0 and _required_door_weapon(env, 6, 46) == 3:
        ensure_morph(session)
        fast_select_weapon(session, 3, label=f"{label}_sel_pb")
        pb0 = int(session.state.power_bombs)
        for _ in range(14):
            if int(session.state.power_bombs) < pb0:
                break
            hold(session, 1, "X", reason=f"{label}_pb")
        if int(session.state.selected_item) != 0:
            hold(session, 1, "Y", reason=f"{label}_can_pb")
        for _ in range(190):
            if read_room_tile_type(env, 6, 46) == 0:
                break
            hold(session, 1, reason=f"{label}_pbw")
        unmorph(session)
        ensure_beam_ready(session, label=label)
    for f in range(140):
        s = session.state
        if int(s.room_id) == ROOM_MOAT or int(s.game_state) != 8 or s.door_transition:
            return wait_ordinary_room(session, ROOM_MOAT, settle_frames=260, label=label)
        if s.samus_y > 144 and s.vertical_direction == 0:
            hold(session, 10, "RIGHT", "B", "A", reason=f"{label}_step_enter")
        else:
            hold(session, 1, "RIGHT", "B", *(("X",) if f % 6 == 0 else ()), reason=f"{label}_enter")
    raise TimeoutError(f"{label}: missed Moat door: {session.state}")


def play_sn_moat_missile_to_kihunter(session: ControllerSession) -> SuperMetroidState:
    """Moat (0x95FF west entry -> collect Missile (14,9) [+5 M] -> exit west to 0x948C)."""
    from super_metroid.ram import read_wram_u16
    from super_metroid.routes.controller_common import ensure_beam_ready, unmorph
    from super_metroid.routes.super_norfair_rbo.opening import wait_sn_message

    ROOM_KIHUNTER = 0x948C
    ROOM_MOAT = 0x95FF
    label = "sn_stock_moat_missile"
    require_room(session, ROOM_MOAT, label)
    ensure_beam_ready(session, label=label)
    unmorph(session)
    m_max0 = int(session.state.max_missiles)
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=ROOM_MOAT,
            guide=((st.samus_x, st.samus_y), (140, 120), (232, 139)),
            chords=("-", "L", "R", "A", "R+A", "R+B", "R+B+A", "L+A", "L+B+A"),
            goal="pickup",
            goal_x=(214, 250),
            goal_y=(118, 168),
            goal_words=((0x09C8, 1, m_max0 + 5),),
            chunk=2,
            width=180,
            per_cell=20,
            tube=140.0,
            speed_weight=10.0,
            energy_weight=4.0,
            max_damage=60,
            max_frames=240,
            watch=((0x09C8, 1),),
            reward=((0x09C8, 1, m_max0 + 5, 1000.0),),
        ),
        label=f"{label}_grab",
    )
    wait_sn_message(session, label=f"{label}_box")
    if int(session.state.max_missiles) <= m_max0:
        raise RuntimeError(f"{label}: Moat missile not collected: {session.state}")
    w_m = read_wram_u16(session.env, 0x07A5)
    cap_w = 0x10002 + 2 * (6 * w_m + 1)
    st2 = session.state
    spec = BeamSpec(
        room=ROOM_MOAT,
        guide=((st2.samus_x, st2.samus_y), (130, 118), (44, 139), (16, 139)),
        chords=("-", "L", "R", "A", "L+A", "L+B", "L+B+A", "L+X", "L+B+X", "L+A+X", "L+B+A+X"),
        goal="door",
        goal_x=(0, 40),
        goal_y=(96, 172),
        watch=((cap_w, 0x1000),),
        reward=((cap_w, 0x1000, 8, 80.0), (cap_w, 0x1000, 0, 160.0)),
        chunk=2,
        width=180,
        per_cell=20,
        tube=140.0,
        speed_weight=10.0,
        energy_weight=4.0,
        max_damage=60,
        max_frames=240,
    )
    return play_door_leg(session, (spec,), ROOM_KIHUNTER, label=f"{label}_west", keep=4, settle_frames=260)


def play_sn_crateria_kihunter_east_to_tube_hj(session: ControllerSession) -> SuperMetroidState:
    """Crateria Kihunter (0x948C east entry from Moat -> 0x95D4 Crateria Tube) with Hi-Jump."""
    from super_metroid.ram import read_wram_u16
    from super_metroid.routes.controller_common import ensure_beam_ready

    ROOM_KIHUNTER = 0x948C
    ROOM_CRAT_TUBE = 0x95D4
    label = "sn_stock_kih_e_to_tube"
    require_room(session, ROOM_KIHUNTER, label)
    ensure_beam_ready(session, label=label)
    w_kh = read_wram_u16(session.env, 0x07A5)
    dcap_kh = 0x10002 + 2 * (6 * w_kh + 1)
    st = session.state
    spec = BeamSpec(
        room=ROOM_KIHUNTER,
        guide=((st.samus_x, st.samus_y), (550, 155), (376, 160), (200, 145), (48, 139), (16, 139)),
        chords=("-", "L", "R", "A", "L+A", "L+B", "L+B+A", "L+X", "L+B+X", "L+A+X", "L+B+A+X"),
        goal="door",
        goal_x=(0, 40),
        goal_y=(96, 172),
        watch=((dcap_kh, 0x1000),),
        reward=((dcap_kh, 0x1000, 8, 80.0), (dcap_kh, 0x1000, 0, 160.0)),
        chunk=3,
        width=180,
        per_cell=20,
        tube=140.0,
        speed_weight=12.0,
        energy_weight=6.0,
        max_frames=360,
        max_damage=60,
    )
    return play_door_leg(session, (spec,), ROOM_CRAT_TUBE, label=label, keep=4, settle_frames=260)


def play_sn_crateria_kihunter_to_tube_hj(session: ControllerSession) -> SuperMetroidState:
    """Crateria Kihunter (0x948C -> 0x95D4 Crateria Tube) with Hi-Jump (no Space Jump)."""
    from super_metroid.ram import read_wram_u16
    from super_metroid.routes.controller_common import ensure_beam_ready

    ROOM_KIHUNTER = 0x948C
    ROOM_CRAT_TUBE = 0x95D4
    label = "sn_stock_kih_to_tube"
    require_room(session, ROOM_KIHUNTER, label)
    ensure_beam_ready(session, label=label)
    env = session.env
    w_kh = read_wram_u16(env, 0x07A5)
    b13 = 0x10002 + 2 * (13 * w_kh + 23)
    dcap_kh = 0x10002 + 2 * (6 * w_kh + 1)
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=ROOM_KIHUNTER,
            guide=(
                (st.samus_x, st.samus_y),
                (415, 610), (368, 530), (415, 460), (355, 395),
                (395, 300), (376, 248), (376, 170), (240, 170), (110, 139),
            ),
            chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A", "U+X", "U+A+X"),
            goal="region",
            goal_x=(60, 220),
            goal_y=(100, 190),
            watch=((b13, 0x1000),),
            reward=((b13, 0x1000, 0, 200.0),),
            chunk=4,
            width=180,
            per_cell=20,
            tube=110.0,
            speed_weight=10.0,
            energy_weight=8.0,
            max_frames=650,
            max_damage=80,
            max_drop=64,
            miss_cost=30.0,
            footing_quota=0.25,
        ),
        label=f"{label}_up",
    )
    st2 = session.state
    spec = BeamSpec(
        room=ROOM_KIHUNTER,
        guide=((st2.samus_x, st2.samus_y), (48, 139), (18, 139)),
        chords=("-", "L", "L+B", "L+A", "L+B+A", "L+B+X", "L+X"),
        goal="door",
        goal_x=(0, 38),
        goal_y=(96, 172),
        watch=((dcap_kh, 0x1000),),
        reward=((dcap_kh, 0x1000, 8, 80.0), (dcap_kh, 0x1000, 0, 160.0)),
        chunk=3,
        width=96,
        per_cell=16,
        tube=96.0,
        max_frames=220,
        max_damage=40,
    )
    return play_door_leg(session, (spec,), ROOM_CRAT_TUBE, label=f"{label}_west", keep=4, settle_frames=260)


def play_sn_landing_gunship_to_parlor_hj(session: ControllerSession) -> SuperMetroidState:
    """Landing Site (0x91F8 east entry -> Gunship 100% refill -> 0x92FD Parlor) with Hi-Jump (no Space Jump)."""
    from super_metroid.ram import read_wram_u16
    from super_metroid.routes.controller_common import (
        CROUCH_POSES,
        POSE_ELEVATOR,
        ensure_beam_ready,
        is_morph,
        moonwalk_steer,
        run_corridor_to_door,
    )
    from super_metroid.routes.rooms.room_ids import ROOM_LANDING_SITE, ROOM_PARLOR

    label = "sn_stock_landing_to_parlor"
    require_room(session, ROOM_LANDING_SITE, label)
    ensure_beam_ready(session, label=label)
    env = session.env

    # 1. Sprint west to east of Gunship, Hi-Jump onto roof (1152, 1088).
    for _ in range(360):
        if session.state.samus_x <= 1300:
            break
        hold(session, 1, "LEFT", "B", reason=f"{label}_app")
    hold(session, 22, "LEFT", "B", "A", reason=f"{label}_j_roof")
    for _ in range(45):
        if session.state.vertical_direction == 0 and session.state.samus_y <= 1110:
            break
        d = "LEFT" if session.state.samus_x > 1165 else ("RIGHT" if session.state.samus_x < 1140 else "")
        hold(session, 1, *((d,) if d else ()), reason=f"{label}_land_roof")

    # 2. Dock at Gunship and refill 100% E/R/M/S/PB.
    docked = False
    down_cd = 0
    for _ in range(260):
        st = session.state
        if st.pose == POSE_ELEVATOR or read_wram_u16(env, 0x0A42) != 0xE695:
            docked = True
            break
        if down_cd > 0:
            down_cd -= 1
            hold(session, 1, reason=f"{label}_dw")
            continue
        if is_morph(st.pose) or st.pose in CROUCH_POSES:
            hold(session, 2, "UP", reason=f"{label}_up_st")
            down_cd = 3
            continue
        dx = 1152 - st.samus_x
        if abs(dx) > 3:
            hold(session, 1, *moonwalk_steer(st, 1152, tol=3, dash=abs(dx) > 16), reason=f"{label}_al")
        elif st.vertical_direction == 0:
            hold(session, 2, "DOWN", reason=f"{label}_dock")
            down_cd = 8
        else:
            hold(session, 1, reason=f"{label}_ld")
    if not docked:
        raise TimeoutError(f"{label}: Gunship dock failed: {session.state}")
    for _ in range(240):
        if session.state.samus_y >= 1136:
            break
        hold(session, 1, reason=f"{label}_lower")
    hold(session, 22, reason=f"{label}_pw")
    hold(session, 2, "RIGHT", reason=f"{label}_no")
    hold(session, 8, reason=f"{label}_ns")
    hold(session, 2, "A", reason=f"{label}_ac")
    refilled = False
    for tick in range(1800):
        st = session.state
        if (
            st.health >= st.max_health
            and st.reserve_health >= st.max_reserve_health
            and st.missiles >= st.max_missiles
            and st.super_missiles >= st.max_super_missiles
            and st.power_bombs >= st.max_power_bombs
        ):
            refilled = True
        unlocked = read_wram_u16(env, 0x0A42) == 0xE695 and st.pose != POSE_ELEVATOR
        if refilled and unlocked:
            break
        if refilled:
            ph = tick % 24
            if ph in (0, 1):
                hold(session, 1, "RIGHT", reason=f"{label}_n2")
            elif ph in (8, 9):
                hold(session, 1, "A", reason=f"{label}_a2")
            elif ph in (16, 17):
                hold(session, 1, "B", reason=f"{label}_b2")
            else:
                hold(session, 1, reason=f"{label}_s2")
        else:
            hold(session, 1, reason=f"{label}_rw")
    else:
        raise TimeoutError(f"{label}: Gunship refill timed out: {session.state}")

    # 3. Sprint west into Parlor (0x92FD).
    return run_corridor_to_door(
        session, ROOM_LANDING_SITE, ROOM_PARLOR, "LEFT",
        label=f"{label}_west", door_x=24, shoot_range=220, timeout=380,
    )


def play_sn_parlor_to_climb_hj(session: ControllerSession) -> SuperMetroidState:
    """Parlor (0x92FD east entry -> 0x96BA Climb): fast descent without moonfall, shoot r77 floor hatch."""
    from super_metroid.routes.controller_common import (
        ensure_beam_ready,
        read_room_tile_type,
        unmorph,
        wait_ordinary_room,
    )
    from super_metroid.routes.rooms.room_ids import ROOM_CLIMB, ROOM_PARLOR

    label = "sn_stock_parlor_to_climb"
    require_room(session, ROOM_PARLOR, label)
    ensure_beam_ready(session, label=label)
    unmorph(session)
    env = session.env

    # 1. Beam west along Parlor top hall into main shaft (x~384, y~240) then drop to Climb hatch (384, 1211).
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=ROOM_PARLOR,
            guide=(
                (st.samus_x, st.samus_y),
                (1065, 126), (900, 90), (684, 171), (522, 138), (384, 240),
            ),
            chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A"),
            goal="region",
            goal_x=(340, 420),
            goal_y=(210, 320),
            chunk=3,
            width=180,
            per_cell=18,
            tube=128.0,
            max_frames=320,
            max_damage=40,
        ),
        label=f"{label}_top",
    )
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=ROOM_PARLOR,
            guide=((st.samus_x, st.samus_y), (384, 480), (420, 720), (384, 960), (384, 1180), (384, 1211)),
            chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A"),
            goal="region",
            goal_x=(352, 412),
            goal_y=(1180, 1220),
            goal_grounded=True,
            chunk=4,
            width=140,
            per_cell=16,
            tube=140.0,
            max_frames=680,
            max_damage=60,
        ),
        label=f"{label}_drop",
    )

    # 3. Morph over r77 c22..25 floor hatch, lay 1 bomb to open blue cap, fall into Climb (0x96BA).
    from super_metroid.routes.controller_common import ensure_morph

    for _ in range(30):
        if 374 <= session.state.samus_x <= 394:
            break
        hold(session, 1, "RIGHT" if session.state.samus_x < 374 else "LEFT", reason=f"{label}_al")
    ensure_morph(session)
    for f in range(220):
        st = session.state
        if int(st.room_id) == ROOM_CLIMB or int(st.game_state) != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_CLIMB, settle_frames=260, label=label)
        if read_room_tile_type(env, 77, 22) == 0:
            d = ("RIGHT",) if st.samus_x < 372 else (("LEFT",) if st.samus_x > 392 else ())
            hold(session, 1, *d, reason=f"{label}_fall")
        elif f % 45 == 0:
            hold(session, 1, "X", reason=f"{label}_bomb")
        else:
            hold(session, 1, reason=f"{label}_wait")
    raise TimeoutError(f"{label}: missed Climb hatch: {session.state}")


def play_sn_climb_to_supers(session: ControllerSession) -> SuperMetroidState:
    """Climb (0x96BA top entry -> 0x99F9 Crateria Super Room): drop to r118, PB/bomb r118 c30 tunnel, exit east."""
    from super_metroid.routes.controller_common import (
        ensure_beam_ready,
        ensure_morph,
        fast_select_weapon,
        read_room_tile_type,
        unmorph,
        wait_ordinary_room,
    )
    from super_metroid.routes.rooms.room_ids import ROOM_CLIMB
    from super_metroid.routes.super_norfair_rbo.maridia import _required_door_weapon

    ROOM_CRATERIA_SUPERS = 0x99F9
    label = "sn_stock_climb_to_supers"
    require_room(session, ROOM_CLIMB, label)
    ensure_beam_ready(session, label=label)
    unmorph(session)
    env = session.env

    # 1. Drop down Climb shaft to the r120 c25..26 ledge (x~408, y~1915) right below r118 c30 tunnel.
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=ROOM_CLIMB,
            guide=(
                (st.samus_x, st.samus_y),
                (384, 320), (384, 700), (384, 1100), (384, 1500),
                (400, 1800), (412, 1907),
            ),
            chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A"),
            goal="region",
            goal_x=(396, 434),
            goal_y=(1884, 1924),
            goal_grounded=True,
            chunk=4,
            width=180,
            per_cell=20,
            tube=140.0,
            max_frames=680,
            max_damage=60,
        ),
        label=f"{label}_drop",
    )

    # 2. Morph on solid r120 ledge, lay 1 PB to blast r118 c30 tunnel block, wait for it to clear.
    if read_room_tile_type(env, 118, 30) != 0:
        ensure_morph(session)
        fast_select_weapon(session, 3, label=f"{label}_sel_pb")
        pb0 = int(session.state.power_bombs)
        for _ in range(14):
            if int(session.state.power_bombs) < pb0:
                break
            hold(session, 1, "X", reason=f"{label}_pb")
        ensure_beam_ready(session, label=f"{label}_beam")
        for _ in range(190):
            if read_room_tile_type(env, 118, 30) == 0:
                break
            hold(session, 1, reason=f"{label}_pb_wait")
        unmorph(session)

    # 3. Hop+morph through open r118 c30..32 tunnel to the east corridor (x >= 560, y <= 1940).
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=ROOM_CLIMB,
            guide=((st.samus_x, st.samus_y), (468, 1898), (512, 1898), (576, 1898)),
            chords=("-", "L", "R", "D", "U", "A", "R+A", "R+B", "R+B+A", "R+D", "D+A", "R+D+A"),
            goal="region",
            goal_x=(555, 680),
            goal_y=(1880, 1950),
            chunk=2,
            width=180,
            per_cell=20,
            tube=96.0,
            max_frames=220,
            max_damage=40,
        ),
        label=f"{label}_tunnel",
    )
    unmorph(session)

    # 4. Walk to c45, open yellow east door r118 c46 (1 PB), and enter 0x99F9!
    for _ in range(90):
        if session.state.samus_x >= 696:
            break
        hold(session, 1, "RIGHT", "B", reason=f"{label}_to_door")
    if read_room_tile_type(env, 118, 46) != 0:
        wep = _required_door_weapon(env, 118, 46)
        if wep == 3:
            ensure_morph(session)
            fast_select_weapon(session, 3, label=f"{label}_dsel_pb")
            pb0 = int(session.state.power_bombs)
            for _ in range(14):
                if int(session.state.power_bombs) < pb0:
                    break
                hold(session, 1, "X", reason=f"{label}_dpb")
            ensure_beam_ready(session, label=f"{label}_dbeam")
            for _ in range(190):
                if read_room_tile_type(env, 118, 46) == 0:
                    break
                hold(session, 1, reason=f"{label}_dpbw")
            unmorph(session)
        else:
            if wep == 2:
                fast_select_weapon(session, 2, label=f"{label}_dsel_s")
            for f in range(90):
                if read_room_tile_type(env, 118, 46) == 0:
                    break
                hold(session, 1, "RIGHT", *(("X",) if f % (24 if wep == 2 else 6) == 0 else ()), reason=f"{label}_dop")
            ensure_beam_ready(session, label=f"{label}_dbeam2")
    for f in range(140):
        st = session.state
        if int(st.room_id) == ROOM_CRATERIA_SUPERS or int(st.game_state) != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_CRATERIA_SUPERS, settle_frames=260, label=label)
        hold(session, 1, "RIGHT", "B", *(("X",) if f % 6 == 0 else ()), reason=f"{label}_enter")
    raise TimeoutError(f"{label}: missed 0x99F9 door: {session.state}")


def play_sn_crateria_supers_collect(session: ControllerSession) -> SuperMetroidState:
    """Crateria Super Room (0x99F9 -> 0x96BA top): vertical shinespark up c55..56, collect Super (+5 max S -> 20), exit top-west."""
    from super_metroid.ram import read_wram_u16
    from super_metroid.routes.controller_common import (
        ensure_beam_ready,
        ensure_morph,
        read_room_tile_type,
        unmorph,
        wait_ordinary_room,
    )
    from super_metroid.routes.rooms.room_ids import ROOM_CLIMB
    from super_metroid.routes.super_norfair_rbo.opening import wait_sn_message

    ROOM_CRATERIA_SUPERS = 0x99F9
    label = "sn_stock_crateria_supers"
    require_room(session, ROOM_CRATERIA_SUPERS, label)
    ensure_beam_ready(session, label=label)
    unmorph(session)
    env = session.env
    s_max0 = int(session.state.max_super_missiles)

    # 1. Sprint RIGHT along c2..35 until Speed Booster is charged and x>=555, press DOWN to store spark (180f!),
    #    then hop cleanly across the 4 c37..43 pits (only jumping from running pose so spark stays stored!) to c55..56!
    stored = False
    for _ in range(180):
        st = session.state
        if int(st.speed_counter) >= 4 and st.samus_x >= 555:
            break
        hold(session, 1, "RIGHT", "B", reason=f"{label}_run")
    for _ in range(14):
        hold(session, 1, "DOWN", reason=f"{label}_store")
        if int(session.state.shinespark_timer) > 0:
            stored = True
            break
    if not stored:
        raise RuntimeError(f"{label}: failed to store spark in 0x99F9 at {session.state}")
    hold(session, 1, reason=f"{label}_rel_d")
    hold(session, 4, "RIGHT", "B", reason=f"{label}_stand1")

    for _ in range(180):
        st = session.state
        if st.samus_x >= 868 and st.vertical_direction == 0:
            break
        if 568 <= st.samus_x <= 700 and st.vertical_direction == 0 and st.pose in (9, 11, 13, 15, 17, 19):
            hold(session, 2, "RIGHT", "B", "A", reason=f"{label}_hop_pit")
            continue
        hold(session, 1, "RIGHT", "B", reason=f"{label}_to_c56")

    # 2. Brake cleanly into c55..56 (x~884..908) and press neutral A to ignite vertical shinespark!
    for _ in range(14):
        if session.state.momentum_x == 0 and session.state.pose in (1, 2):
            break
        hold(session, 1, *(("LEFT",) if session.state.samus_x > 896 else ()), reason=f"{label}_brake_sp")
    if int(session.state.shinespark_timer) == 0:
        raise RuntimeError(f"{label}: spark expired before launch at {session.state}")
    hold(session, 3, "A", reason=f"{label}_spark_trig")
    for _ in range(280):
        st = session.state
        if st.samus_y <= 165 and st.vertical_direction == 0 and read_wram_u16(env, 0x0A68) == 0:
            break
        hold(session, 1, reason=f"{label}_spark_ride")
    if session.state.samus_y > 300:
        raise RuntimeError(f"{label}: vertical shinespark did not ascend: {session.state}")

    # 3. Walk RIGHT to grab Super Missile at c59 r9 (x=952, y=152) and dismiss message box.
    for _ in range(140):
        if int(session.state.max_super_missiles) > s_max0:
            break
        hold(session, 1, "RIGHT", "B", reason=f"{label}_grab_s")
    wait_sn_message(session, label=f"{label}_box")
    if int(session.state.max_super_missiles) <= s_max0:
        raise RuntimeError(f"{label}: Crateria Super Missile not collected: {session.state}")

    # 4. Morph into r9 c42..53 tunnel (y~155) and roll LEFT to x <= 650 (out of tunnel).
    ensure_morph(session)
    for _ in range(240):
        if session.state.samus_x <= 648:
            break
        hold(session, 1, "LEFT", reason=f"{label}_tunnel_l")
    unmorph(session)

    # 5. Cross upper spike room (r13 spikes, r2 grapple/high jump) to west door r6..9 c0 -> Climb top (0x96BA)!
    st = session.state
    cap = 0x10002 + 2 * (6 * 64 + 1)
    spec = BeamSpec(
        room=ROOM_CRATERIA_SUPERS,
        guide=((st.samus_x, st.samus_y), (520, 145), (360, 145), (200, 145), (90, 145), (16, 139)),
        chords=("-", "L", "R", "A", "L+A", "L+B", "L+B+A", "L+X", "L+B+X", "L+B+A+X"),
        goal="door",
        goal_x=(0, 44),
        goal_y=(96, 168),
        chunk=3,
        width=200,
        per_cell=22,
        tube=160.0,
        speed_weight=10.0,
        energy_weight=2.0,
        max_frames=360,
        max_damage=240,
        watch=((cap, 0x1000), (0x18A8, 4)),
        reward=((cap, 0x1000, 8, 120.0), (cap, 0x1000, 0, 240.0)),
    )
    return play_door_leg(session, (spec,), ROOM_CLIMB, label=f"{label}_exit", keep=4, settle_frames=260)


def play_sn_climb_top_to_parlor_hj(session: ControllerSession) -> SuperMetroidState:
    """Climb top-east entry (0x96BA r6 c47 -> 0x92FD Parlor): bomb r5 c30, roll west, Hi-Jump through r2 ceiling hatch."""
    from super_metroid.routes.controller_common import (
        ensure_beam_ready,
        ensure_morph,
        read_room_tile_type,
        unmorph,
        wait_ordinary_room,
    )
    from super_metroid.routes.rooms.room_ids import ROOM_CLIMB, ROOM_PARLOR

    label = "sn_stock_climb_top_to_parlor"
    require_room(session, ROOM_CLIMB, label)
    ensure_beam_ready(session, label=label)
    unmorph(session)
    env = session.env

    # 1. Hop up from r6..9 east alcove (728, 127) onto r7 c35..36 step (x=562..588, y~91) right outside r5 tunnel.
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=ROOM_CLIMB,
            guide=((st.samus_x, st.samus_y), (660, 125), (600, 95), (568, 91)),
            chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A"),
            goal="region",
            goal_x=(560, 595),
            goal_y=(78, 102),
            goal_grounded=True,
            chunk=3,
            width=140,
            per_cell=16,
            tube=96.0,
            max_frames=220,
            max_damage=30,
        ),
        label=f"{label}_ledge",
    )

    # 2. Morph on r7 c35..36, lay 1 PB to blast r5 c30..31 (F5 PB block), stay morphed, 1-bomb-jump into r5 c34!
    from super_metroid.routes.controller_common import fast_select_weapon

    ensure_morph(session)
    if read_room_tile_type(env, 5, 30) != 0:
        fast_select_weapon(session, 3, label=f"{label}_sel_pb")
        pb0 = int(session.state.power_bombs)
        for _ in range(14):
            if int(session.state.power_bombs) < pb0:
                break
            hold(session, 1, "X", reason=f"{label}_pb")
        if int(session.state.selected_item) != 0:
            hold(session, 1, "Y", reason=f"{label}_cancel_pb")
        for _ in range(190):
            if read_room_tile_type(env, 5, 30) == 0:
                break
            hold(session, 1, reason=f"{label}_pb_wait")
    ensure_morph(session)
    for _ in range(35):
        if session.state.samus_x <= 567:
            break
        hold(session, 1, "LEFT", reason=f"{label}_hug_c34")
    for _ in range(3):
        if session.state.samus_x <= 460:
            break
        hold(session, 1, "X", reason=f"{label}_bj_lay")
        for _ in range(95):
            if session.state.samus_x <= 460:
                break
            hold(session, 1, "LEFT", reason=f"{label}_bj_in")
    unmorph(session)
    ensure_beam_ready(session, label=f"{label}_beam")

    # 3. Land on center platform r7 c22..25 (x~384, y~107), shoot UP to open r2 c22 blue hatch, Hi-Jump into Parlor!
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=ROOM_CLIMB,
            guide=((st.samus_x, st.samus_y), (400, 120), (384, 107)),
            chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A"),
            goal="region",
            goal_x=(358, 408),
            goal_y=(90, 118),
            goal_grounded=True,
            chunk=3,
            width=120,
            per_cell=16,
            tube=120.0,
            max_frames=180,
            max_damage=30,
        ),
        label=f"{label}_plat",
    )
    for f in range(40):
        if read_room_tile_type(env, 2, 22) == 0:
            break
        hold(session, 1, "UP", *(("X",) if f % 5 == 0 else ()), reason=f"{label}_shoot_cap")
    for f in range(120):
        s = session.state
        if int(s.room_id) == ROOM_PARLOR or int(s.game_state) != 8 or s.door_transition:
            return wait_ordinary_room(session, ROOM_PARLOR, settle_frames=260, label=label)
        dx = 384 - s.samus_x
        st_h = ("RIGHT",) if dx > 8 else (("LEFT",) if dx < -8 else ())
        hold(session, 1, *st_h, *(("A",) if f % 48 < 44 else ()), reason=f"{label}_up_parlor")
    raise TimeoutError(f"{label}: missed Parlor ceiling door: {session.state}")


def play_sn_parlor_bottom_to_final_missile_hj(session: ControllerSession) -> SuperMetroidState:
    """Parlor (0x92FD from Climb bottom -> 0x9A44 Final Missile Bombway at r54 west door)."""
    from super_metroid.ram import read_wram_u16
    from super_metroid.routes.controller_common import ensure_beam_ready, unmorph
    from super_metroid.routes.rooms.room_ids import ROOM_PARLOR

    ROOM_FINAL_BOMBWAY = 0x9A44
    label = "sn_stock_parlor_to_fmb"
    require_room(session, ROOM_PARLOR, label)
    ensure_beam_ready(session, label=label)
    unmorph(session)
    w_p = read_wram_u16(session.env, 0x07A5)
    cap_w = 0x10002 + 2 * (54 * w_p + 17)
    st = session.state
    spec = BeamSpec(
        room=ROOM_PARLOR,
        guide=((st.samus_x, st.samus_y), (390, 1120), (355, 1020), (355, 920), (290, 907), (264, 907)),
        chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A", "L+X", "L+B+X", "L+A+X"),
        goal="door",
        goal_x=(248, 296),
        goal_y=(864, 932),
        watch=((cap_w, 0x1000),),
        reward=((cap_w, 0x1000, 8, 80.0), (cap_w, 0x1000, 0, 180.0)),
        chunk=3,
        width=180,
        per_cell=20,
        tube=120.0,
        max_frames=360,
        max_damage=40,
        max_drop=80,
        miss_cost=14.0,
        footing_quota=0.35,
    )
    return play_door_leg(session, (spec,), ROOM_FINAL_BOMBWAY, label=label, keep=4, settle_frames=260)


def play_sn_final_missile_bombway_in(session: ControllerSession) -> SuperMetroidState:
    """Final Missile Bombway (0x9A44 east entry -> 1 PB blasts r9 F-blocks -> 0x9A90 Crateria Missile)."""
    from super_metroid.routes.controller_common import (
        ensure_beam_ready,
        ensure_morph,
        fast_select_weapon,
        read_room_tile_type,
        unmorph,
        wait_ordinary_room,
    )

    ROOM_FINAL_BOMBWAY = 0x9A44
    ROOM_CRAT_MISSILE = 0x9A90
    label = "sn_stock_fmb_in"
    require_room(session, ROOM_FINAL_BOMBWAY, label)
    ensure_beam_ready(session, label=label)
    env = session.env
    for _ in range(90):
        if session.state.samus_x <= 252:
            break
        hold(session, 1, "LEFT", "B", reason=f"{label}_app")
    ensure_morph(session)
    if read_room_tile_type(env, 9, 14) != 0:
        fast_select_weapon(session, 3, label=f"{label}_sel_pb")
        pb0 = int(session.state.power_bombs)
        for _ in range(14):
            if int(session.state.power_bombs) < pb0:
                break
            hold(session, 1, "X", reason=f"{label}_pb")
        if int(session.state.selected_item) != 0:
            hold(session, 1, "Y", reason=f"{label}_can_pb")
        for _ in range(190):
            if read_room_tile_type(env, 9, 14) == 0:
                break
            hold(session, 1, reason=f"{label}_pbw")
    bomb_cd = 0
    last_x, stall = -1, 0
    for _ in range(480):
        sx = int(session.state.samus_x)
        if sx <= 68:
            break
        stall = stall + 1 if sx == last_x else 0
        last_x = sx
        if bomb_cd > 0:
            bomb_cd -= 1
            hold(session, 1, "LEFT", reason=f"{label}_roll")
        elif stall >= 6:
            hold(session, 1, "X", reason=f"{label}_bstuck")
            bomb_cd = 70
            stall = 0
        else:
            hold(session, 1, "LEFT", reason=f"{label}_roll")
    unmorph(session)
    ensure_beam_ready(session, label=label)
    for f in range(160):
        st = session.state
        if int(st.room_id) == ROOM_CRAT_MISSILE or int(st.game_state) != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_CRAT_MISSILE, settle_frames=260, label=label)
        hold(session, 1, "LEFT", "B", *(("X",) if f % 6 == 0 else ()), reason=f"{label}_enter")
    raise TimeoutError(f"{label}: missed 0x9A90 door: {session.state}")


def play_sn_crateria_missile_collect(session: ControllerSession) -> SuperMetroidState:
    """Crateria Missile Room (0x9A90 -> collect Missile (4,7) [+5 M] -> exit east to 0x9A44)."""
    from super_metroid.routes.controller_common import ensure_beam_ready, unmorph, wait_ordinary_room
    from super_metroid.routes.super_norfair_rbo.opening import wait_sn_message

    ROOM_FINAL_BOMBWAY = 0x9A44
    ROOM_CRAT_MISSILE = 0x9A90
    label = "sn_stock_crat_missile"
    require_room(session, ROOM_CRAT_MISSILE, label)
    ensure_beam_ready(session, label=label)
    unmorph(session)
    m_max0 = int(session.state.max_missiles)
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=ROOM_CRAT_MISSILE,
            guide=((st.samus_x, st.samus_y), (140, 139), (72, 120)),
            chords=("-", "L", "R", "A", "L+A", "L+B", "L+B+A"),
            goal="pickup",
            goal_x=(56, 92),
            goal_y=(96, 144),
            goal_words=((0x09C8, 1, m_max0 + 5),),
            chunk=2,
            width=120,
            per_cell=16,
            tube=110.0,
            max_damage=40,
            max_frames=180,
            watch=((0x09C8, 1),),
            reward=((0x09C8, 1, m_max0 + 5, 1000.0),),
        ),
        label=f"{label}_grab",
    )
    wait_sn_message(session, label=f"{label}_box")
    if int(session.state.max_missiles) <= m_max0:
        raise RuntimeError(f"{label}: Crateria Missile not collected: {session.state}")
    for f in range(180):
        st = session.state
        if int(st.room_id) == ROOM_FINAL_BOMBWAY or int(st.game_state) != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_FINAL_BOMBWAY, settle_frames=260, label=label)
        hold(session, 1, "RIGHT", "B", *(("X",) if f % 6 == 0 else ()), reason=f"{label}_exit")
    raise TimeoutError(f"{label}: missed 0x9A44 return door: {session.state}")


def play_sn_final_missile_bombway_out(session: ControllerSession) -> SuperMetroidState:
    """Final Missile Bombway (0x9A44 west entry -> 1 PB blasts r9 F-blocks -> 0x92FD Parlor)."""
    from super_metroid.routes.controller_common import (
        ensure_beam_ready,
        ensure_morph,
        fast_select_weapon,
        read_room_tile_type,
        unmorph,
        wait_ordinary_room,
    )
    from super_metroid.routes.rooms.room_ids import ROOM_PARLOR

    ROOM_FINAL_BOMBWAY = 0x9A44
    label = "sn_stock_fmb_out"
    require_room(session, ROOM_FINAL_BOMBWAY, label)
    ensure_beam_ready(session, label=label)
    env = session.env
    ensure_morph(session)
    for _ in range(40):
        if session.state.samus_x >= 72:
            break
        hold(session, 1, "RIGHT", reason=f"{label}_app")
    if read_room_tile_type(env, 9, 5) != 0:
        fast_select_weapon(session, 3, label=f"{label}_sel_pb")
        pb0 = int(session.state.power_bombs)
        for _ in range(14):
            if int(session.state.power_bombs) < pb0:
                break
            hold(session, 1, "X", reason=f"{label}_pb")
        if int(session.state.selected_item) != 0:
            hold(session, 1, "Y", reason=f"{label}_can_pb")
        for _ in range(190):
            if read_room_tile_type(env, 9, 5) == 0:
                break
            hold(session, 1, reason=f"{label}_pbw")
    bomb_cd = 0
    last_x, stall = -1, 0
    for _ in range(480):
        sx = int(session.state.samus_x)
        if sx >= 436:
            break
        stall = stall + 1 if sx == last_x else 0
        last_x = sx
        if bomb_cd > 0:
            bomb_cd -= 1
            hold(session, 1, "RIGHT", reason=f"{label}_roll")
        elif stall >= 6:
            hold(session, 1, "X", reason=f"{label}_bstuck")
            bomb_cd = 70
            stall = 0
        else:
            hold(session, 1, "RIGHT", reason=f"{label}_roll")
    unmorph(session)
    ensure_beam_ready(session, label=label)
    for f in range(160):
        st = session.state
        if int(st.room_id) == ROOM_PARLOR or int(st.game_state) != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_PARLOR, settle_frames=260, label=label)
        hold(session, 1, "RIGHT", "B", *(("X",) if f % 6 == 0 else ()), reason=f"{label}_exit")
    raise TimeoutError(f"{label}: missed Parlor return door: {session.state}")


def play_sn_parlor_bottom_to_terminator_hj(session: ControllerSession) -> SuperMetroidState:
    """Parlor (0x92FD from Climb bottom OR r54 0x9A44 -> 0x990D Terminator) with Hi-Jump."""
    from super_metroid.routes.controller_common import (
        ensure_beam_ready,
        ensure_morph,
        read_room_tile_type,
        unmorph,
        wait_ordinary_room,
    )
    from super_metroid.routes.rooms.crateria.parlor_descent import _RETURN_UP
    from super_metroid.routes.rooms.room_ids import ROOM_PARLOR, ROOM_TERMINATOR

    label = "sn_stock_parlor_to_term"
    require_room(session, ROOM_PARLOR, label)
    ensure_beam_ready(session, label=label)
    unmorph(session)
    env = session.env

    # 1. Climb Parlor shaft using proven _RETURN_UP waypoints (sliced to current y) to top corridor!
    st = session.state
    tail_up = tuple(pt for pt in _RETURN_UP if pt[1] < st.samus_y - 24)
    play_beam(
        session,
        BeamSpec(
            room=ROOM_PARLOR,
            guide=((st.samus_x, st.samus_y),) + (tail_up or _RETURN_UP[1:]),
            chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B", "U", "X", "L+X", "R+X"),
            goal_x=(470, 600),
            goal_y=(80, 200),
            chunk=3,
            width=160,
            per_cell=18,
            tube=96.0,
            max_frames=700,
            extra_frames=4,
            max_damage=40,
            max_drop=80,
            miss_cost=14.0,
            footing_quota=0.45,
        ),
        label=f"{label}_up",
    )

    # 2. Hop west to east face of c14..16 bomb wall (x~252..295, y~139).
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=ROOM_PARLOR,
            guide=((st.samus_x, st.samus_y), (400, 145), (290, 145)),
            chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A"),
            goal="region",
            goal_x=(248, 304),
            goal_y=(120, 156),
            goal_grounded=True,
            chunk=3,
            width=140,
            per_cell=16,
            tube=96.0,
            max_frames=220,
            max_damage=30,
        ),
        label=f"{label}_to_wall",
    )

    # 3. Morph and lay 1 PB (blasts ALL of r7..9 c14..16 instantly), unmorph, sprint west into Terminator (0x990D)!
    if read_room_tile_type(env, 9, 14) != 0 or read_room_tile_type(env, 8, 14) != 0:
        from super_metroid.routes.controller_common import fast_select_weapon

        ensure_morph(session)
        fast_select_weapon(session, 3, label=f"{label}_sel_pb")
        pb0 = int(session.state.power_bombs)
        for _ in range(14):
            if int(session.state.power_bombs) < pb0:
                break
            hold(session, 1, "X", reason=f"{label}_pb")
        ensure_beam_ready(session, label=f"{label}_beam")
        for _ in range(190):
            if read_room_tile_type(env, 9, 14) == 0:
                break
            hold(session, 1, reason=f"{label}_pbw")
        unmorph(session)
    for f in range(240):
        st = session.state
        if int(st.room_id) == ROOM_TERMINATOR or int(st.game_state) != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_TERMINATOR, settle_frames=260, label=label)
        want_a = st.vertical_direction == 0 and 120 <= st.samus_x <= 240 and st.samus_y > 144
        hold(session, 1, "LEFT", "B", *(("A",) if want_a else ()), *(("X",) if f % 6 == 0 else ()), reason=f"{label}_exit")
    raise TimeoutError(f"{label}: missed Terminator door: {session.state}")


def play_sn_early_supers_missile_collect(session: ControllerSession) -> SuperMetroidState:
    """Early Supers (0x9BC8 west entry -> bomb r27 c12 -> collect Missile (19,27) [+5 M] -> exit west to 0x9AD9)."""
    from super_metroid.routes.controller_common import (
        ensure_beam_ready,
        ensure_morph,
        read_room_tile_type,
        unmorph,
        wait_ordinary_room,
    )
    from super_metroid.routes.super_norfair_rbo.opening import wait_sn_message

    label = "sn_stock_early_supers_m"
    require_room(session, ROOM_EARLY_SUPERS, label)
    ensure_beam_ready(session, label=label)
    env = session.env
    m_max0 = int(session.state.max_missiles)
    # 1. Drop to r27 floor, morph, roll to c11, bomb r27 c12 (F), roll right to (312, 440) -> +5 M!
    for _ in range(90):
        st = session.state
        if st.samus_y >= 420 and st.vertical_direction == 0 and st.samus_x >= 165:
            break
        hold(session, 1, "RIGHT", "B", reason=f"{label}_floor")
    ensure_morph(session)
    bomb_cd = 0
    last_x, stall = -1, 0
    for _ in range(360):
        if int(session.state.max_missiles) > m_max0:
            break
        sx = int(session.state.samus_x)
        stall = stall + 1 if sx == last_x else 0
        last_x = sx
        if bomb_cd > 0:
            bomb_cd -= 1
            hold(session, 1, "RIGHT", reason=f"{label}_grab")
        elif stall >= 6:
            hold(session, 1, "X", reason=f"{label}_b1")
            bomb_cd = 70
            stall = 0
        else:
            hold(session, 1, "RIGHT", reason=f"{label}_grab")
    wait_sn_message(session, label=f"{label}_box")
    if int(session.state.max_missiles) <= m_max0:
        raise RuntimeError(f"{label}: Early Supers missile not collected: {session.state}")
    # 2. Roll back left through r27 c12 (bomb if respawned), unmorph, hop onto west sill -> 0x9AD9!
    bomb_cd = 0
    last_x, stall = -1, 0
    for _ in range(360):
        sx = int(session.state.samus_x)
        if sx <= 104:
            break
        stall = stall + 1 if sx == last_x else 0
        last_x = sx
        if bomb_cd > 0:
            bomb_cd -= 1
            hold(session, 1, "LEFT", reason=f"{label}_roll_w")
        elif stall >= 6:
            hold(session, 1, "X", reason=f"{label}_b2")
            bomb_cd = 70
            stall = 0
        else:
            hold(session, 1, "LEFT", reason=f"{label}_roll_w")
    unmorph(session)
    ensure_beam_ready(session, label=label)
    st = session.state
    cap_w = 0x10002 + 2 * (22 * 48 + 1)
    spec = BeamSpec(
        room=ROOM_EARLY_SUPERS,
        guide=((st.samus_x, st.samus_y), (72, 395), (16, 395)),
        chords=("-", "L", "R", "A", "L+A", "L+B", "L+B+A", "L+X", "L+B+X", "L+A+X"),
        goal="door",
        goal_x=(0, 40),
        goal_y=(352, 424),
        watch=((cap_w, 0x1000),),
        reward=((cap_w, 0x1000, 8, 80.0), (cap_w, 0x1000, 0, 160.0)),
        chunk=2,
        width=120,
        per_cell=16,
        tube=96.0,
        max_frames=180,
        max_damage=40,
    )
    return play_door_leg(session, (spec,), ROOM_GREEN_MAIN_SHAFT, label=f"{label}_exit", keep=4, settle_frames=260)


def play_sn_main_shaft_top_to_dachora_beam(session: ControllerSession) -> SuperMetroidState:
    """Green Brinstar Main Shaft (0x9AD9 top elevator OR r70 Early Supers -> 0x9CB3 Dachora) using 0-ammo Beam."""
    from super_metroid.ram import read_wram_u16
    from super_metroid.routes.controller_common import ensure_beam_ready, wait_ordinary_room

    label = "sn_stock_shaft_to_dachora"
    require_room(session, ROOM_GREEN_MAIN_SHAFT, label)
    ensure_beam_ready(session, label=label)
    for _ in range(300):
        st = session.state
        if read_wram_u16(session.env, 0x0E18) == 0 and st.samus_y < 40000 and st.vertical_direction == 0:
            break
        hold(session, 1, reason=f"{label}_elev")
    st = session.state
    base_pts = ((128, 300), (140, 600), (150, 900), (96, 1200), (72, 1500), (160, 1675))
    guide = ((st.samus_x, st.samus_y),) + tuple(p for p in base_pts if p[1] > st.samus_y + 20)
    play_beam(
        session,
        BeamSpec(
            room=ROOM_GREEN_MAIN_SHAFT,
            guide=guide,
            chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A"),
            goal="region",
            goal_x=(155, 225),
            goal_y=(1645, 1690),
            goal_grounded=True,
            chunk=4,
            width=160,
            per_cell=18,
            tube=140.0,
            max_frames=620,
            max_damage=40,
        ),
        label=f"{label}_drop",
    )
    for f in range(180):
        st = session.state
        if st.room_id == ROOM_DACHORA or st.game_state != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_DACHORA, settle_frames=360, label=label)
        hold(session, 1, "RIGHT", "B", *(("X",) if f % 6 == 0 else ()), reason=f"{label}_door")
    raise TimeoutError(f"{label}: never reached Dachora 0x9CB3: {session.state}")


def play_sn_big_pink_to_waterway(session: ControllerSession) -> SuperMetroidState:
    """Big Pink (0x9D19 -> 0xA0D2 Waterway E-Tank): drop to Charge chute, run west on r122, drop to r150 yellow PB door."""
    from super_metroid.routes.controller_common import (
        ensure_beam_ready,
        ensure_morph,
        fast_select_weapon,
        is_morph,
        morph_pose_confirmed,
        read_room_tile_type,
        unmorph,
        wait_ordinary_room,
    )

    ROOM_WATERWAY = 0xA0D2
    label = "sn_stock_bp_to_waterway"
    require_room(session, ROOM_BIG_PINK, label)
    ensure_beam_ready(session, label=label)
    unmorph(session)
    env = session.env

    # 1. If entering from 0x9E11 bottom door (y >= 1100, m1 already collected), drop straight via r74 c34..35 to m2!
    from super_metroid.routes.super_norfair_rbo.opening import wait_sn_message

    if int(session.state.samus_y) >= 1100 and int(session.state.samus_x) <= 620:
        # Step right onto r74 c34..35 crumble (x=552) -> drop straight to r90 -> beam to m2 (552, 1650)!
        for _ in range(90):
            if int(session.state.samus_y) >= 1220:
                break
            hold(session, 1, "RIGHT" if session.state.samus_x < 556 else ("LEFT" if session.state.samus_x > 562 else ""), reason=f"{label}_drop74")
        m_max1 = int(session.state.max_missiles)
        play_beam(session, BeamSpec(
            room=ROOM_BIG_PINK,
            guide=(
                (session.state.samus_x, session.state.samus_y),
                (580, 1450), (610, 1520), (595, 1630), (552, 1650),
            ),
            chords=("L+B", "L+B+l", "L+B+r", "L+B+A", "L", "R", "R+B", "R+B+A", "A", "L+A", "R+A", "-"),
            goal="pickup",
            goal_x=(534, 574),
            goal_y=(1628, 1672),
            goal_words=((0x09C8, 1, m_max1 + 5),),
            chunk=3,
            width=220,
            per_cell=22,
            tube=160.0,
            max_frames=360,
            max_damage=60,
            watch=((0x09C8, 1),),
            reward=((0x09C8, 1, m_max1 + 5, 1000.0),),
        ), label=f"{label}_m2_9e11")
        wait_sn_message(session, label=f"{label}_m2_box")
        if int(session.state.max_missiles) <= m_max1:
            raise RuntimeError(f"{label}: Big Pink Missile #2 not collected: {session.state}")
    else:
        for _ in range(120):
            if session.state.samus_y >= 725 and session.state.samus_x >= 910:
                break
            hold(session, 1, "RIGHT", "B", reason=f"{label}_off_r42")
        m_max0 = int(session.state.max_missiles)
        m1_spec = BeamSpec(
            room=ROOM_BIG_PINK,
            guide=((session.state.samus_x, session.state.samus_y), (896, 779), (760, 860), (660, 860), (612, 820), (584, 795)),
            chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A", "L+X", "L+A+X"),
            goal="pickup",
            goal_x=(564, 604),
            goal_y=(780, 825),
            goal_words=((0x09C8, 1, m_max0 + 5),),
            chunk=3,
            width=260,
            per_cell=26,
            tube=260.0,
            max_frames=440,
            max_damage=100,
            energy_weight=5.0,
            watch=((0x09C8, 1),),
            reward=((0x09C8, 1, m_max0 + 5, 1000.0),),
        )
        play_beam(session, m1_spec, label=f"{label}_m1")
        wait_sn_message(session, label=f"{label}_m1_box")
        if int(session.state.max_missiles) <= m_max0:
            raise RuntimeError(f"{label}: Big Pink Missile #1 not collected: {session.state}")

        play_beam(session, BeamSpec(
            room=ROOM_BIG_PINK,
            guide=((session.state.samus_x, session.state.samus_y), (660, 780), (780, 780), (896, 780), (944, 880)),
            chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A"),
            goal_x=(916, 976),
            goal_y=(820, 940),
            chunk=3,
            width=220,
            per_cell=22,
            tube=200.0,
            max_frames=320,
            max_damage=60,
            energy_weight=5.0,
        ), label=f"{label}_l1a")

        play_beam(session, BeamSpec(
            room=ROOM_BIG_PINK,
            guide=((session.state.samus_x, session.state.samus_y), (945, 960), (952, 1140), (969, 1342), (966, 1451)),
            chords=("R+B", "R+B+l", "R+B+A", "A", "D+A", "D", "L", "R", "-", "L+B", "L+B+A"),
            goal_x=(930, 985),
            goal_y=(1435, 1460),
            goal_grounded=True,
            chunk=3,
            width=180,
            per_cell=18,
            tube=140.0,
            max_frames=320,
            max_damage=50,
            energy_weight=10.0,
        ), label=f"{label}_l1")

        # Grab Big Pink Missile #2 (34,103) [+5 M] right beside Charge chute before (672, 1689)!
        m_max1 = int(session.state.max_missiles)
        play_beam(session, BeamSpec(
            room=ROOM_BIG_PINK,
            guide=(
                (session.state.samus_x, session.state.samus_y), (780, 1451),
                (645, 1448), (610, 1520), (595, 1630), (552, 1650),
            ),
            chords=("L+B", "L+B+l", "L+B+r", "L+B+A", "L", "R", "R+B", "A", "L+A", "R+A", "-"),
            goal="pickup",
            goal_x=(534, 574),
            goal_y=(1628, 1672),
            goal_words=((0x09C8, 1, m_max1 + 5),),
            chunk=3,
            width=180,
            per_cell=20,
            tube=100.0,
            max_frames=260,
            max_damage=40,
            watch=((0x09C8, 1),),
            reward=((0x09C8, 1, m_max1 + 5, 1000.0),),
        ), label=f"{label}_m2")
        wait_sn_message(session, label=f"{label}_m2_box")
        if int(session.state.max_missiles) <= m_max1:
            raise RuntimeError(f"{label}: Big Pink Missile #2 not collected: {session.state}")

    play_beam(session, BeamSpec(
        room=ROOM_BIG_PINK,
        guide=((session.state.samus_x, session.state.samus_y), (615, 1665), (672, 1689)),
        chords=("L+B", "L+B+A", "L", "R", "R+B", "R+B+A", "A", "D", "R+D", "-"),
        goal_x=(655, 686),
        goal_y=(1670, 1695),
        goal_grounded=True,
        chunk=3,
        width=160,
        per_cell=16,
        tube=96.0,
        max_frames=180,
        max_damage=35,
    ), label=f"{label}_l2")

    # 2. Bomb r105 c43 with 0-ammo normal bomb and drop down c46 chute into Charge pit (y >= 1900).
    if not is_morph(session.state.pose):
        morph_pose_confirmed(session, label=f"{label}_m")
    for _ in range(40):
        if read_room_tile_type(env, 105, 43) != 0xF or session.state.samus_x >= 676:
            break
        hold(session, 1, "RIGHT", reason=f"{label}_push")
    if read_room_tile_type(env, 105, 43) == 0xF:
        bx = session.state.samus_x
        hold(session, 1, "LEFT", "X", reason=f"{label}_bomb")
        for t in range(1, 75):
            if read_room_tile_type(env, 105, 43) != 0xF:
                break
            if t < 44:
                hold(session, 1, *(("LEFT",) if session.state.samus_x > bx - 18 else ()), reason=f"{label}_fuse")
            else:
                hold(session, 1, "RIGHT", reason=f"{label}_app")
    for _ in range(95):
        if session.state.samus_y >= 1706:
            break
        hold(session, 1, "RIGHT", reason=f"{label}_chute")

    # 3. Drop morphed down c45..46 then steer onto bottom pit floor r123 c41..43 (x~672..700, y=1960),
    #    blast r122 c40 (0xC/0x09 PB block) with 1 PB, roll straight west through r122 c40..14, drop to r150!
    for _ in range(180):
        st = session.state
        if st.samus_y >= 1952 and st.vertical_direction == 0:
            break
        if st.samus_y < 1890:
            d = ("LEFT",) if st.samus_x > 736 else ()
        else:
            d = ("LEFT",) if st.samus_x > 696 else (("RIGHT",) if st.samus_x < 668 else ())
        hold(session, 1, *d, reason=f"{label}_fall_pit")
    ensure_morph(session)
    for _ in range(60):
        if session.state.samus_x <= 666 or read_room_tile_type(env, 122, 40) == 0:
            break
        hold(session, 1, "LEFT", reason=f"{label}_to_pb_blk")
    if read_room_tile_type(env, 122, 40) != 0:
        fast_select_weapon(session, 3, label=f"{label}_sel_pb1")
        pb0 = int(session.state.power_bombs)
        for _ in range(14):
            if int(session.state.power_bombs) < pb0:
                break
            hold(session, 1, "X", reason=f"{label}_pb1")
        if int(session.state.selected_item) != 0:
            hold(session, 1, "Y", reason=f"{label}_cancel_pb1")
        for _ in range(190):
            if read_room_tile_type(env, 122, 40) == 0:
                break
            hold(session, 1, reason=f"{label}_pb1_w")
    ensure_morph(session)
    for _ in range(420):
        st = session.state
        if st.samus_y >= 2440 and st.vertical_direction == 0:
            break
        if st.samus_x > 210:
            hold(session, 1, "LEFT", reason=f"{label}_roll_ww")
        else:
            d = ("LEFT",) if st.samus_x > 96 else (("RIGHT",) if st.samus_x < 48 else ())
            hold(session, 1, *d, reason=f"{label}_drop_ww")
    for _ in range(80):
        if session.state.samus_x <= 56:
            break
        hold(session, 1, "LEFT", reason=f"{label}_to_ww_door")

    # 4. Unmorph, step to x~68 clear of cap, open r150 c1 door (via _required_door_weapon), enter Waterway (0xA0D2)!
    from super_metroid.routes.super_norfair_rbo.maridia import _required_door_weapon

    unmorph(session)
    ensure_beam_ready(session, label=f"{label}_beam_d0")
    for _ in range(40):
        st = session.state
        if 64 <= st.samus_x <= 92:
            break
        hold(session, 1, "RIGHT" if st.samus_x < 64 else "LEFT", reason=f"{label}_clr_cap")
    if read_room_tile_type(env, 150, 1) != 0:
        wep = _required_door_weapon(env, 150, 1)
        if wep == 3:
            ensure_morph(session)
            fast_select_weapon(session, 3, label=f"{label}_sel_pb")
            pb0 = int(session.state.power_bombs)
            for _ in range(14):
                if int(session.state.power_bombs) < pb0:
                    break
                hold(session, 1, "X", reason=f"{label}_pb_d")
            ensure_beam_ready(session, label=f"{label}_beam_d")
            for _ in range(190):
                if read_room_tile_type(env, 150, 1) == 0:
                    break
                hold(session, 1, reason=f"{label}_pb_w")
            unmorph(session)
        else:
            if wep == 2:
                fast_select_weapon(session, 2, label=f"{label}_sel_s")
                s0 = int(session.state.super_missiles)
                for f in range(90):
                    if read_room_tile_type(env, 150, 1) == 0:
                        break
                    if int(session.state.facing) != 4:
                        hold(session, 1, "LEFT", reason=f"{label}_turn_l")
                    elif int(session.state.super_missiles) < s0:
                        hold(session, 1, reason=f"{label}_sw_d")
                    else:
                        hold(session, 1, *(("X",) if f % 6 == 0 else ()), reason=f"{label}_sh_d")
            else:
                if wep == 1:
                    fast_select_weapon(session, 1, label=f"{label}_sel_m")
                for f in range(120):
                    if read_room_tile_type(env, 150, 1) == 0:
                        break
                    hold(session, 1, *(("LEFT",) if int(session.state.facing) != 4 else ()), *(("X",) if f % 6 == 0 else ()), reason=f"{label}_sh_d")
            ensure_beam_ready(session, label=f"{label}_beam_d2")
    for f in range(160):
        st = session.state
        if int(st.room_id) == ROOM_WATERWAY or int(st.game_state) != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_WATERWAY, settle_frames=360, label=label)
        hold(session, 1, "LEFT", "B", *(("X",) if f % 6 == 0 and st.samus_x > 52 else ()), reason=f"{label}_enter")
    raise TimeoutError(f"{label}: missed Waterway door: {session.state}")


def play_sn_waterway_etank(session: ControllerSession) -> SuperMetroidState:
    """Waterway Energy Tank Room (0xA0D2 -> 0x9D19): suitless dry-r8 shinespark LEFT, collect E-Tank (899/899 HP!), exit east."""
    from super_metroid.ram import read_wram_u16
    from super_metroid.routes.controller_common import (
        ensure_beam_ready,
        read_room_tile_type,
        unmorph,
        wait_ordinary_room,
    )
    from super_metroid.routes.super_norfair_rbo.opening import wait_sn_message

    ROOM_WATERWAY = 0xA0D2
    label = "sn_stock_waterway_etank"
    require_room(session, ROOM_WATERWAY, label)
    ensure_beam_ready(session, label=label)
    unmorph(session)
    env = session.env
    max_e0 = int(session.state.max_health)

    # 1. Walk west through shallow water to c52 (x<=840), beam/wall-jump onto DRY r8 platform (c18..49, y=107),
    #    and sprint west to the left edge c18 (x<=304)!
    for f in range(950):
        st = session.state
        if st.samus_x <= 840:
            break
        hold(session, 1, "LEFT", "B", *(("X",) if f % 10 == 0 else ()), reason=f"{label}_walk_w")
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=ROOM_WATERWAY,
            guide=((st.samus_x, st.samus_y), (812, 132), (824, 108), (776, 107)),
            chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A"),
            goal="region",
            goal_x=(720, 794),
            goal_y=(95, 114),
            goal_grounded=True,
            chunk=2,
            width=180,
            per_cell=20,
            tube=110.0,
            max_frames=180,
            max_damage=40,
        ),
        label=f"{label}_hop_r8",
    )
    for f in range(240):
        st = session.state
        if st.samus_x <= 304 and st.vertical_direction == 0:
            break
        hold(session, 1, "LEFT", "B", *(("X",) if f % 10 == 0 else ()), reason=f"{label}_to_c18")

    # 2. Sprint RIGHT along the 32-tile DRY r8 runway (c18..49) until Speed Booster charges (sc==4) and x>=745,
    #    press DOWN on r8 c48..49 to store spark ($0A68==180), then drop off east edge into c50 water (y=171)!
    stored = False
    for _ in range(180):
        st = session.state
        if int(st.speed_counter) >= 4 and st.samus_x >= 748:
            break
        hold(session, 1, "RIGHT", "B", reason=f"{label}_charge")
    for _ in range(14):
        hold(session, 1, "DOWN", reason=f"{label}_store")
        if int(session.state.shinespark_timer) > 0:
            stored = True
            break
    if not stored:
        raise RuntimeError(f"{label}: failed to store spark on r8 in Waterway: {session.state}")
    hold(session, 1, reason=f"{label}_rel_d")
    for _ in range(100):
        st = session.state
        if st.samus_x >= 824 and st.samus_y >= 166 and st.vertical_direction == 0:
            break
        hold(session, 1, "RIGHT", reason=f"{label}_drop_c50")

    # 3. Turn LEFT, brake to standstill (pose==2, momentum_x==0), press A + LEFT for HORIZONTAL shinespark LEFT!
    for _ in range(20):
        st = session.state
        if int(st.facing) != 4:
            hold(session, 1, "LEFT", reason=f"{label}_face_l")
        elif st.momentum_x == 0 and st.pose in (1, 2):
            break
        else:
            hold(session, 1, reason=f"{label}_brake_l")
    if int(session.state.shinespark_timer) == 0:
        raise RuntimeError(f"{label}: spark expired before Waterway launch: {session.state}")
    hold(session, 2, "A", reason=f"{label}_spark_trig")
    hold(session, 18, reason=f"{label}_spark_wind")
    hold(session, 30, "LEFT", "A", reason=f"{label}_spark_dir")
    for _ in range(160):
        st = session.state
        if st.samus_x <= 210 and read_wram_u16(env, 0x0A68) == 0 and st.pose not in (0xC7, 0xC8, 0xC9, 0xCA, 0xCB, 0xCC, 0xCD, 0xCE):
            break
        hold(session, 1, "LEFT", reason=f"{label}_spark_ride")
    if session.state.samus_x > 260:
        raise RuntimeError(f"{label}: horizontal shinespark did not clear Waterway speed blocks: {session.state}")

    # 4. Hop onto c2..8 step & c4 pedestal, grab Waterway E-Tank at (72, 152) -> 899/899 FULL HEAL!, dismiss message box!
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=ROOM_WATERWAY,
            guide=((st.samus_x, st.samus_y), (140, 150), (96, 150), (72, 144)),
            chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "L+B+A"),
            goal="region",
            goal_x=(58, 86),
            goal_y=(118, 162),
            chunk=2,
            width=120,
            per_cell=16,
            tube=110.0,
            max_frames=180,
            max_damage=40,
        ),
        label=f"{label}_grab_etank",
    )
    wait_sn_message(session, label=f"{label}_box")
    if int(session.state.max_health) <= max_e0:
        raise RuntimeError(f"{label}: Waterway E-Tank not collected: {session.state}")

    # 5. Walk/run EAST back through cleared corridor (B/0F blocks are permanently gone!) to east door -> Big Pink (0x9D19)!
    for f in range(1500):
        st = session.state
        if int(st.room_id) == ROOM_BIG_PINK or int(st.game_state) != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_BIG_PINK, settle_frames=360, label=label)
        if st.samus_x >= 1715 and st.samus_y > 144:
            hold(session, 10, "LEFT", reason=f"{label}_back_exit")
            hold(session, 24, "A", reason=f"{label}_jump_exit")
            hold(session, 24, "RIGHT", "B", reason=f"{label}_land_exit")
        else:
            hold(session, 1, "RIGHT", "B", *(("X",) if f % 8 == 0 else ()), reason=f"{label}_exit")
    raise TimeoutError(f"{label}: missed Big Pink return door: {session.state}")


def play_sn_big_pink_waterway_to_ghz(session: ControllerSession) -> SuperMetroidState:
    """Big Pink (0x9D19 bottom-left Waterway entry -> 0x9E52 GHZ): climb c6..15, roll east through r122, exit GHZ (0 Supers)."""
    from super_metroid.routes.controller_common import (
        ensure_beam_ready,
        ensure_morph,
        fast_select_weapon,
        is_morph,
        morph_pose_confirmed,
        read_room_tile_type,
        unmorph,
        wait_ordinary_room,
    )

    label = "sn_stock_bp_ww_to_ghz"
    require_room(session, ROOM_BIG_PINK, label)
    ensure_beam_ready(session, label=label)
    unmorph(session)
    env = session.env

    # 1. Climb c6..15 vertical shaft from (39, 2443) up to r122 entrance (x~160..220, y~1947).
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=ROOM_BIG_PINK,
            guide=(
                (st.samus_x, st.samus_y),
                (112, 2360), (112, 2240), (120, 2120), (140, 2000), (190, 1947),
            ),
            chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A"),
            goal="region",
            goal_x=(155, 250),
            goal_y=(1930, 1962),
            goal_grounded=True,
            chunk=3,
            width=180,
            per_cell=20,
            tube=128.0,
            max_frames=460,
            max_damage=60,
            max_drop=80,
            miss_cost=18.0,
            footing_quota=0.28,
        ),
        label=f"{label}_climb_ww",
    )

    # 2. Morph on r122 floor (y=1960), roll RIGHT through r122 c16..39, lay 1 PB if r122 c40 respawned, enter Charge pit!
    ensure_morph(session)
    for _ in range(280):
        st = session.state
        if st.samus_x >= 672:
            break
        if st.samus_x >= 618 and read_room_tile_type(env, 122, 40) != 0:
            fast_select_weapon(session, 3, label=f"{label}_sel_pb")
            pb0 = int(session.state.power_bombs)
            for _ in range(14):
                if int(session.state.power_bombs) < pb0:
                    break
                hold(session, 1, "X", reason=f"{label}_pb_c40")
            if int(session.state.selected_item) != 0:
                hold(session, 1, "Y", reason=f"{label}_can_pb")
            for _ in range(190):
                if read_room_tile_type(env, 122, 40) == 0:
                    break
                hold(session, 1, reason=f"{label}_pb_c40w")
        hold(session, 1, "RIGHT", reason=f"{label}_roll_e")
    unmorph(session)
    ensure_beam_ready(session, label=f"{label}_beam1")

    # 3. Climb out of Charge pit to (710, 1689) right of r105 c43 bomb block.
    play_beam(session, BeamSpec(
        room=ROOM_BIG_PINK,
        guide=((session.state.samus_x, session.state.samus_y), (680, 1876), (725, 1800), (741, 1712), (710, 1689)),
        chords=("R+B", "R+B+A", "R+A", "A", "L+A", "L+B+A", "L", "R", "D+A", "D", "-"),
        goal_x=(696, 738),
        goal_y=(1670, 1695),
        goal_grounded=True,
        chunk=3,
        width=180,
        per_cell=18,
        tube=96.0,
        max_frames=220,
        max_drop=90,
        miss_cost=18.0,
        footing_quota=0.8,
        max_damage=40,
    ), label=f"{label}_l4a")

    # 4. Morph, bomb r105 c43 with 0-ammo normal bomb if closed (staying clear of c46 chute!), roll west to x <= 678.
    if not is_morph(session.state.pose):
        morph_pose_confirmed(session, label=f"{label}_m4")
    for _ in range(40):
        if session.state.samus_x <= 720 or read_room_tile_type(env, 105, 43) == 0:
            break
        hold(session, 1, "LEFT", reason=f"{label}_push_l")
    if read_room_tile_type(env, 105, 43) != 0:
        hold(session, 1, "X", reason=f"{label}_b43")
        for _ in range(80):
            if read_room_tile_type(env, 105, 43) == 0:
                break
            hold(session, 1, "LEFT", reason=f"{label}_f43")
    for _ in range(70):
        if session.state.samus_x <= 678:
            break
        hold(session, 1, "LEFT", reason=f"{label}_under")

    # 5. Hop up to GHZ ledge (842, 1675), stand, open GHZ blue door with 0-ammo Beam, enter 0x9E52!
    play_beam(session, BeamSpec(
        room=ROOM_BIG_PINK,
        guide=((session.state.samus_x, session.state.samus_y), (682, 1640), (688, 1611), (725, 1607), (785, 1618), (842, 1675)),
        chords=("L", "A", "R+A", "R+B+A", "R+B", "R", "R+D", "D", "D+A", "U", "U+R", "U+R+B", "-"),
        goal_x=(835, 920),
        goal_y=(1660, 1690),
        goal_grounded=True,
        chunk=2,
        width=200,
        per_cell=20,
        tube=80.0,
        max_frames=220,
        max_drop=80,
        miss_cost=15.0,
        footing_quota=0.25,
        max_damage=40,
    ), label=f"{label}_l4b")
    unmorph(session)
    ensure_beam_ready(session, label=f"{label}_beam2")
    for f in range(180):
        st = session.state
        if st.room_id == ROOM_GHZ or st.game_state != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_GHZ, settle_frames=260, label=label)
        hold(session, 1, "RIGHT", "B", *(("X",) if f % 6 == 0 else ()), reason=f"{label}_ghz")
    raise TimeoutError(f"{label}: GHZ door did not open: {session.state}")


def play_sn_ghz_missile_to_noob_bridge(session: ControllerSession) -> SuperMetroidState:
    """GHZ (0x9E52 -> collect Missile (61,24) [+5 M] in flat upper corridor -> blue gate -> 0x9FBA Noob Bridge)."""
    from super_metroid.routes.controller_common import ensure_beam_ready, read_room_tile_type, unmorph, wait_ordinary_room
    from super_metroid.routes.rooms.brinstar.early_brinstar import _GHZ_EAST_CAP
    from super_metroid.routes.super_norfair_rbo.opening import wait_sn_message

    label = "sn_stock_ghz_missile"
    require_room(session, ROOM_GHZ, label)
    ensure_beam_ready(session, label=label)
    unmorph(session)
    m_max0 = int(session.state.max_missiles)

    # 1. Drop down shaft, midair-morph into 2-tile-tall r23..24 tunnel at c47 (x=752, y=388), roll right to (984, 392)!
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=ROOM_GHZ,
            guide=((st.samus_x, st.samus_y), (180, 145), (340, 260), (540, 420), (748, 388), (984, 388)),
            chords=(
                "-", "L", "R", "A", "D", "R+B", "L+B", "R+A", "R+B+A", "L+A",
                "D/-/D", "R+D/R/R+D", "R+D+A/R+A/R+D+A",
            ),
            goal="pickup",
            goal_x=(964, 1004),
            goal_y=(364, 404),
            goal_words=((0x09C8, 1, m_max0 + 5),),
            chunk=3,
            width=240,
            per_cell=26,
            tube=180.0,
            speed_weight=12.0,
            energy_weight=5.0,
            max_frames=420,
            max_damage=60,
            watch=((0x09C8, 1),),
            reward=((0x09C8, 1, m_max0 + 5, 1000.0),),
        ),
        label=f"{label}_grab",
    )
    wait_sn_message(session, label=f"{label}_box")
    if int(session.state.max_missiles) <= m_max0:
        raise RuntimeError(f"{label}: GHZ Missile not collected: {session.state}")
    for _ in range(180):
        if session.state.samus_x <= 728:
            break
        hold(session, 1, "LEFT", reason=f"{label}_roll_out")
    unmorph(session)

    # 2. Run left to c46..50 shaft, drop into main GHZ corridor, and beam onto blue gate floor (x>=1456).
    st2 = session.state
    play_beam(
        session,
        BeamSpec(
            room=ROOM_GHZ,
            guide=((st2.samus_x, st2.samus_y), (750, 380), (750, 560), (960, 680), (1240, 740), (1468, 845)),
            chords=("-", "L", "R", "A", "L+B", "R+B", "L+A", "R+A", "L+B+A", "R+B+A", "R+B+X"),
            goal="region",
            goal_x=(1456, 1560),
            goal_y=(780, 945),
            chunk=3,
            width=200,
            per_cell=20,
            tube=160.0,
            speed_weight=10.0,
            energy_weight=15.0,
            max_frames=420,
            max_damage=60,
        ),
        label=f"{label}_pillar",
    )

    # 3. Open blue gate (55, 99) -> (57, 100) and sprint east into Noob Bridge (0x9FBA).
    for _ in range(90):
        st = session.state
        if int(st.samus_x) >= 1540 and int(st.samus_y) >= 930 and st.vertical_direction == 0:
            break
        hold(session, 1, "RIGHT", "B", reason=f"{label}_to_gate")
    for _ in range(40):
        if int(session.state.samus_x) <= 1546:
            break
        hold(session, 1, "LEFT", reason=f"{label}_back_sw")
    hold(session, 2, "RIGHT", reason=f"{label}_face_sw")
    for t in range(120):
        if read_room_tile_type(session.env, 57, 100) == 0:
            break
        if read_room_tile_type(session.env, 55, 99) != 0:
            if int(session.state.samus_x) > 1550:
                hold(session, 1, "LEFT", reason=f"{label}_align_sw")
            elif not session.state.facing_right:
                hold(session, 1, "RIGHT", reason=f"{label}_reface_sw")
            elif t % 6 < 2:
                hold(session, 1, "R", "X", reason=f"{label}_shoot_sw")
            else:
                hold(session, 1, "R", reason=f"{label}_aim_sw")
        else:
            hold(session, 1, "RIGHT", "B", reason=f"{label}_wait_gate")
    if read_room_tile_type(session.env, 57, 100) != 0:
        raise RuntimeError(f"{label}: GHZ blue gate did not open at {session.state}")
    play_beam(session, BeamSpec(
        room=ROOM_GHZ,
        guide=((session.state.samus_x, session.state.samus_y), (1680, 939), (1815, 939), (1955, 896), (2032, 912)),
        chords=("R+B", "R+B+A", "R+B+X", "R+B+A+X", "U+R+B", "U", "R+X", "R+A", "A", "R", "-"),
        goal="door",
        goal_x=(2010, 2048),
        goal_y=(880, 940),
        chunk=2,
        width=200,
        per_cell=20,
        tube=128.0,
        speed_weight=10.0,
        energy_weight=20.0,
        max_frames=210,
        extra_frames=8,
        max_damage=40,
        watch=((_GHZ_EAST_CAP, 0x1000), (0x0B64, 8), (0x18A8, 8)),
        reward=((_GHZ_EAST_CAP, 0x1000, 8, 60.0), (_GHZ_EAST_CAP, 0x1000, 0, 140.0)),
    ), label=f"{label}_door")
    return wait_ordinary_room(session, ROOM_NOOB, settle_frames=240, label=label)


def play_sn_noob_bridge_sprint_beam(session: ControllerSession) -> SuperMetroidState:
    """Noob Bridge (0x9FBA -> 0xA253 Red Tower): fast 0-ammo sprint (door already unlocked)."""
    from super_metroid.routes.controller_common import ensure_beam_ready, unmorph, wait_ordinary_room

    label = "sn_stock_noob_sprint"
    require_room(session, ROOM_NOOB, label)
    unmorph(session)
    ensure_beam_ready(session, label=label)
    for f in range(520):
        st = session.state
        if st.room_id == ROOM_RED_TOWER or st.game_state != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_RED_TOWER, settle_frames=260, label=label)
        if st.samus_x < 195:
            hold(session, 1, "RIGHT", "B", *(("X",) if f % 8 == 0 else ()), reason=f"{label}_app")
        elif st.samus_x < 240 and st.vertical_direction == 0 and st.samus_y > 150:
            hold(session, 24, "RIGHT", "B", "A", reason=f"{label}_mount")
        elif st.samus_x >= 1360 and st.vertical_direction == 0 and st.samus_y > 148:
            hold(session, 12, "RIGHT", "B", "A", reason=f"{label}_sill")
        else:
            hold(session, 1, "RIGHT", "B", *(("X",) if f % 8 == 0 else ()), reason=f"{label}_dash")
    raise TimeoutError(f"{label}: Red Tower door missed: {session.state}")


def play_sn_red_tower_noob_to_bat(session: ControllerSession) -> SuperMetroidState:
    """Red Tower (0xA253 Noob entry -> 0xA3DD Bat Room): drop straight to bottom, shoot east door with Beam."""
    from super_metroid.routes.controller_common import ensure_beam_ready, wait_ordinary_room

    label = "sn_stock_red_to_bat"
    require_room(session, ROOM_RED_TOWER, label)
    ensure_beam_ready(session, label=label)

    # 1. Drop through upper openings to r102 shot-block platform (y=1611).
    for _ in range(280):
        st = session.state
        if st.samus_y >= 1605 and st.vertical_direction == 0:
            break
        if st.samus_y < 1200:
            d = "RIGHT"
        elif st.samus_y < 1410:
            d = "LEFT" if st.samus_x > 96 else None
        elif st.samus_y < 1510:
            d = "RIGHT" if st.samus_x < 126 else ("LEFT" if st.samus_x > 132 else None)
        else:
            d = "RIGHT" if st.samus_x < 155 else ("LEFT" if st.samus_x > 162 else None)
        hold(session, 1, *((d, "B") if d else ()), reason=f"{label}_drop1")

    # 2. Break r102 and r104 shot blocks at cols 9..10 (x=152..162) with down-shots.
    for f in range(100):
        st = session.state
        if st.samus_y >= 1690:
            break
        if st.samus_x < 150:
            hold(session, 1, "RIGHT", "B", reason=f"{label}_al_r")
        elif st.samus_x > 164:
            hold(session, 1, "LEFT", "B", reason=f"{label}_al_l")
        elif st.vertical_direction == 0:
            hold(session, 1, "A", reason=f"{label}_hop_d")
        else:
            hold(session, 1, "DOWN", *(("X",) if f % 5 == 0 else ()), reason=f"{label}_ds")

    # 3. Drop through r111 and r119 to bottom floor (y=2443).
    for _ in range(280):
        st = session.state
        if st.samus_y >= 2435 and st.vertical_direction == 0:
            break
        if st.samus_y < 1775:
            d = "LEFT" if st.samus_x > 98 else ("RIGHT" if st.samus_x < 90 else None)
        elif st.samus_y < 1905:
            d = "RIGHT" if st.samus_x < 148 else ("LEFT" if st.samus_x > 160 else None)
        else:
            d = "RIGHT" if st.samus_x < 175 else None
        hold(session, 1, *((d, "B") if d else ()), reason=f"{label}_drop2")

    # 4. Sprint east through bottom-right blue door into Bat Room (0xA3DD).
    for f in range(220):
        st = session.state
        if st.room_id == ROOM_BAT or st.game_state != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_BAT, settle_frames=260, label=label)
        hold(session, 1, "RIGHT", "B", *(("X",) if f % 6 == 0 else ()), reason=f"{label}_exit")
    raise TimeoutError(f"{label}: Bat Room door missed: {session.state}")


def play_sn_business_top_to_ice_gate(session: ControllerSession) -> SuperMetroidState:
    """Business Center (0xA7DE top elevator -> r54 west door [already blue!] -> 0xA815 Ice Beam Gate)."""
    from super_metroid.routes.controller_common import ensure_beam_ready, wait_ordinary_room
    from super_metroid.routes.rooms.room_ids import ROOM_BUSINESS

    ROOM_ICE_GATE = 0xA815
    label = "sn_stock_biz_top_to_ice"
    require_room(session, ROOM_BUSINESS, label)
    ensure_beam_ready(session, label=label)
    if session.state.samus_y > 1800 or session.state.samus_y < 670:
        for _ in range(600):
            if session.state.samus_y == 680:
                break
            hold(session, 1, reason=f"{label}_elev_in")
        hold(session, 1, "LEFT", "B", reason=f"{label}_elev_heat")
    for _ in range(180):
        st = session.state
        if st.samus_y >= 895 and st.samus_x <= 72 and st.vertical_direction == 0:
            break
        x, y = st.samus_x, st.samus_y
        target = 86 if y < 695 else (136 if y < 815 else 56)
        d = "LEFT" if x > target + 4 else ("RIGHT" if x < target - 4 else None)
        hold(session, 1, *((d, "B") if d else ()), reason=f"{label}_drop")
    for f in range(140):
        st = session.state
        if int(st.room_id) == ROOM_ICE_GATE or int(st.game_state) != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_ICE_GATE, settle_frames=260, label=label)
        hold(session, 1, "LEFT", "B", *(("X",) if f % 5 == 0 else ()), reason=f"{label}_enter")
    raise TimeoutError(f"{label}: missed Ice Gate door: {session.state}")


def play_sn_ice_gate_to_crumble(session: ControllerSession) -> SuperMetroidState:
    """Ice Beam Gate (0xA815 east entry -> sprint west to c55 -> PB drop -> r54 west door -> 0xA8F8 Crumble Shaft)."""
    from super_metroid.routes.controller_common import (
        ensure_beam_ready,
        ensure_morph,
        fast_select_weapon,
        read_room_tile_type,
        unmorph,
        wait_ordinary_room,
    )

    ROOM_ICE_GATE = 0xA815
    ROOM_CRUMBLE_SHAFT = 0xA8F8
    label = "sn_stock_ice_to_crumble"
    require_room(session, ROOM_ICE_GATE, label)
    ensure_beam_ready(session, label=label)
    env = session.env
    # 1. Sprint straight west along flat r38..41 hall to c55 (x~888).
    for f in range(360):
        st = session.state
        if st.samus_x <= 896 and st.vertical_direction == 0:
            break
        hold(session, 1, "LEFT", "B", *(("X",) if f % 8 == 0 else ()), reason=f"{label}_run_w")
    # 2. Morph at c55, lay 1 PB to blast r43..44 c55..56 (b09 PB blocks!) permanently, fall straight to r57!
    if read_room_tile_type(env, 43, 55) != 0 or read_room_tile_type(env, 42, 55) != 0:
        ensure_morph(session)
        fast_select_weapon(session, 3, label=f"{label}_sel_pb")
        pb0 = int(session.state.power_bombs)
        for _ in range(12):
            if int(session.state.power_bombs) < pb0:
                break
            hold(session, 1, "X", reason=f"{label}_pb")
            hold(session, 1, reason=f"{label}_pbg")
        if int(session.state.selected_item) != 0:
            hold(session, 1, "Y", reason=f"{label}_can_pb")
        for _ in range(190):
            if read_room_tile_type(env, 43, 55) == 0 and read_room_tile_type(env, 44, 55) == 0:
                break
            hold(session, 1, reason=f"{label}_pbw")
    for _ in range(180):
        st = session.state
        if st.samus_y >= 900 and st.vertical_direction == 0:
            break
        d = ("LEFT",) if st.samus_x > 900 else (("RIGHT",) if st.samus_x < 884 else ())
        hold(session, 1, *d, reason=f"{label}_fall")
    unmorph(session)
    ensure_beam_ready(session, label=label)
    # 3. Sprint west along bottom corridor (r54..60) into Crumble Shaft (0xA8F8)!
    st2 = session.state
    cap_w = 0x10002 + 2 * (54 * 112 + 1)
    spec = BeamSpec(
        room=ROOM_ICE_GATE,
        guide=((st2.samus_x, st2.samus_y), (680, 920), (420, 920), (160, 910), (16, 907)),
        chords=("-", "L", "R", "A", "L+A", "L+B", "L+B+A", "L+X", "L+B+X", "L+A+X", "L+B+A+X"),
        goal="door",
        goal_x=(0, 44),
        goal_y=(864, 932),
        watch=((cap_w, 0x1000),),
        reward=((cap_w, 0x1000, 8, 80.0), (cap_w, 0x1000, 0, 160.0)),
        chunk=3,
        width=200,
        per_cell=22,
        tube=160.0,
        speed_weight=14.0,
        energy_weight=5.0,
        max_frames=360,
        max_damage=160,
    )
    return play_door_leg(session, (spec,), ROOM_CRUMBLE_SHAFT, label=f"{label}_exit", keep=4, settle_frames=260)


def play_sn_ice_gate_bot_to_business(session: ControllerSession) -> SuperMetroidState:
    """Ice Beam Gate (0xA815 bottom-west from 0xA8F8 -> climb c55 -> r35 top crawlspace -> 0xA7DE Business Center)."""
    from super_metroid.routes.controller_common import (
        ensure_beam_ready,
        ensure_morph,
        fast_select_weapon,
        read_room_tile_type,
        unmorph,
        wait_ordinary_room,
    )
    from super_metroid.routes.rooms.room_ids import ROOM_BUSINESS

    ROOM_ICE_GATE = 0xA815
    label = "sn_stock_ice_bot_to_biz"
    require_room(session, ROOM_ICE_GATE, label)
    ensure_beam_ready(session, label=label)
    env = session.env
    # 1. Run east to c55..56 shaft base (x~896, y~939) and climb up to r38..41 hall (y~651)!
    st0 = session.state
    blk44 = 0x10002 + 2 * (44 * 112 + 55)
    blk43 = 0x10002 + 2 * (43 * 112 + 55)
    blk42 = 0x10002 + 2 * (42 * 112 + 55)
    play_beam(
        session,
        BeamSpec(
            room=ROOM_ICE_GATE,
            guide=((st0.samus_x, st0.samus_y), (320, 920), (680, 920), (892, 920), (892, 780), (892, 690)),
            chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A", "U+X", "U+A+X"),
            goal="region",
            goal_x=(872, 920),
            goal_y=(670, 740),
            chunk=3,
            width=220,
            per_cell=24,
            tube=160.0,
            speed_weight=12.0,
            energy_weight=5.0,
            max_frames=460,
            max_damage=180,
            max_drop=96,
            miss_cost=14.0,
            footing_quota=0.25,
            segment_climbing=True,
            watch=((blk44, 0x1000), (blk43, 0x1000), (blk42, 0x1000)),
            reward=((blk44, 0x1000, 0, 140.0), (blk43, 0x1000, 0, 180.0)),
        ),
        label=f"{label}_up_c55",
    )
    # 2. Break r42 c55 (1 PB if closed) and jump up to r38..41 hall (y<=658), then up into r35 crawlspace (c52 -> c107)!
    from super_metroid.routes.controller_common import place_power_bomb

    if read_room_tile_type(env, 42, 55) != 0:
        place_power_bomb(session, label=f"{label}_pb")
        for _ in range(190):
            if read_room_tile_type(env, 42, 55) == 0:
                break
            hold(session, 1, reason=f"{label}_pbw")
        unmorph(session)
        ensure_beam_ready(session, label=label)
    # 2. Hop out of c55 onto r41 hall (x~840, y~651), lay 1 PB at c52 to blast r36 c52..53 AND r35 c56 open!
    st1 = session.state
    play_beam(
        session,
        BeamSpec(
            room=ROOM_ICE_GATE,
            guide=((st1.samus_x, st1.samus_y), (892, 651), (840, 651)),
            chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A"),
            goal="region",
            goal_x=(824, 858),
            goal_y=(620, 660),
            goal_grounded=True,
            chunk=3,
            width=180,
            per_cell=20,
            tube=140.0,
            speed_weight=12.0,
            energy_weight=5.0,
            max_frames=220,
            max_damage=120,
        ),
        label=f"{label}_out_c55",
    )
    ensure_morph(session)
    if read_room_tile_type(env, 36, 52) != 0 or read_room_tile_type(env, 35, 56) != 0:
        fast_select_weapon(session, 3, label=f"{label}_sel_pb2")
        pb0 = int(session.state.power_bombs)
        for _ in range(12):
            if int(session.state.power_bombs) < pb0:
                break
            hold(session, 1, "X", reason=f"{label}_pb2")
            hold(session, 1, reason=f"{label}_pb2g")
        if int(session.state.selected_item) != 0:
            hold(session, 1, "Y", reason=f"{label}_can_pb2")
        for _ in range(190):
            if read_room_tile_type(env, 36, 52) == 0 and read_room_tile_type(env, 35, 56) == 0:
                break
            hold(session, 1, reason=f"{label}_pb2w")
    unmorph(session)
    ensure_beam_ready(session, label=label)

    # 3. Jump up through open r36 c52..53 into r33..35 upper alcove, morph, roll east along r35 to c107 -> 0xA7DE!
    st2 = session.state
    play_beam(
        session,
        BeamSpec(
            room=ROOM_ICE_GATE,
            guide=((st2.samus_x, st2.samus_y), (840, 560), (880, 555)),
            chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A"),
            goal="region",
            goal_x=(870, 892),
            goal_y=(545, 560),
            goal_grounded=True,
            chunk=2,
            width=160,
            per_cell=18,
            tube=140.0,
            max_frames=180,
            max_damage=80,
        ),
        label=f"{label}_up_r35",
    )
    ensure_morph(session)
    bomb_cd = 0
    last_x, stall = -1, 0
    for _ in range(520):
        st = session.state
        if st.samus_y >= 625 and st.samus_x >= 1690:
            break
        sx = int(st.samus_x)
        stall = stall + 1 if sx == last_x else 0
        last_x = sx
        if bomb_cd > 0:
            bomb_cd -= 1
            hold(session, 1, "RIGHT", reason=f"{label}_roll_r35")
        elif stall >= 8:
            hold(session, 1, "X", reason=f"{label}_b35")
            bomb_cd = 70
            stall = 0
        else:
            hold(session, 1, "RIGHT", reason=f"{label}_roll_r35")
    unmorph(session)
    ensure_beam_ready(session, label=label)
    for f in range(180):
        st = session.state
        if int(st.room_id) == ROOM_BUSINESS or int(st.game_state) != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_BUSINESS, settle_frames=260, label=label)
        hold(session, 1, "RIGHT", "B", *(("X",) if f % 5 == 0 else ()), reason=f"{label}_exit_e")
    raise TimeoutError(f"{label}: missed Business Center east door: {session.state}")


def play_sn_crumble_missile_collect(session: ControllerSession) -> SuperMetroidState:
    """Crumble Shaft (0xA8F8 east entry -> shoot hidden (1,8) -> grab Missile [+5 M] -> exit east to 0xA815)."""
    from super_metroid.routes.controller_common import ensure_beam_ready, read_room_tile_type, unmorph
    from super_metroid.routes.super_norfair_rbo.opening import wait_sn_message

    ROOM_ICE_GATE = 0xA815
    ROOM_CRUMBLE_SHAFT = 0xA8F8
    label = "sn_stock_crumble_missile"
    require_room(session, ROOM_CRUMBLE_SHAFT, label)
    ensure_beam_ready(session, label=label)
    unmorph(session)
    env = session.env
    m_max0 = int(session.state.max_missiles)
    # 1. Fire left from sill to reveal hidden block (8, 1) with Wave Beam, then hop across to grab (24, 136)!
    for f in range(36):
        if read_room_tile_type(env, 8, 1) == 0:
            break
        hold(session, 1, "LEFT", *(("X",) if f % 5 == 0 else ()), reason=f"{label}_reveal")
    st = session.state
    blk_c1 = 0x10002 + 2 * (8 * 16 + 1)
    play_beam(
        session,
        BeamSpec(
            room=ROOM_CRUMBLE_SHAFT,
            guide=((st.samus_x, st.samus_y), (128, 118), (44, 130), (24, 136)),
            chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A", "L+X", "L+A+X", "L+B+X", "L+B+A+X"),
            goal="pickup",
            goal_x=(12, 44),
            goal_y=(108, 156),
            goal_words=((0x09C8, 1, m_max0 + 5),),
            chunk=2,
            width=200,
            per_cell=22,
            tube=140.0,
            speed_weight=10.0,
            energy_weight=4.0,
            max_frames=220,
            max_damage=60,
            watch=((blk_c1, 0x1000), (0x09C8, 1)),
            reward=((blk_c1, 0x1000, 0, 200.0), (0x09C8, 1, m_max0 + 5, 1000.0)),
        ),
        label=f"{label}_grab",
    )
    wait_sn_message(session, label=f"{label}_box")
    if int(session.state.max_missiles) <= m_max0:
        raise RuntimeError(f"{label}: Crumble Shaft missile not collected: {session.state}")
    # 2. Hop back east across shaft into Ice Beam Gate (0xA815)!
    cap_e = 0x10002 + 2 * (6 * 16 + 14)
    st2 = session.state
    spec = BeamSpec(
        room=ROOM_CRUMBLE_SHAFT,
        guide=((st2.samus_x, st2.samus_y), (112, 118), (200, 139), (232, 139)),
        chords=("-", "L", "R", "A", "R+A", "R+B", "R+B+A", "R+X", "R+B+X", "R+A+X", "R+B+A+X"),
        goal="door",
        goal_x=(212, 256),
        goal_y=(96, 172),
        watch=((cap_e, 0x1000),),
        reward=((cap_e, 0x1000, 8, 80.0), (cap_e, 0x1000, 0, 160.0)),
        chunk=2,
        width=200,
        per_cell=22,
        tube=140.0,
        speed_weight=10.0,
        energy_weight=4.0,
        max_frames=220,
        max_damage=60,
    )
    return play_door_leg(session, (spec,), ROOM_ICE_GATE, label=f"{label}_exit", keep=4, settle_frames=260)


def play_sn_frog_conn_missile_collect(session: ControllerSession) -> SuperMetroidState:
    """Frog Connector (0xAA0E west entry -> Wave opens blue gate (7,5) -> grab Missile (13,9) [+5 M] -> 0xA7DE)."""
    from super_metroid.ram import read_wram_u16
    from super_metroid.routes.controller_common import ensure_beam_ready, unmorph, wait_ordinary_room
    from super_metroid.routes.rooms.room_ids import ROOM_BUSINESS
    from super_metroid.routes.super_norfair_rbo.opening import wait_sn_message

    ROOM_FROG_CONN = 0xAA0E
    label = "sn_stock_frog_conn_m"
    require_room(session, ROOM_FROG_CONN, label)
    ensure_beam_ready(session, label=label)
    unmorph(session)
    env = session.env
    gate_body = 0x10002 + 2 * (6 * 64 + 6)
    for f in range(180):
        if (read_wram_u16(env, gate_body) >> 12) == 0:
            break
        st = session.state
        x = int(st.samus_x)
        if x < 72:
            hold(session, 1, "RIGHT", reason=f"{label}_g_r")
        elif x > 84:
            hold(session, 1, "LEFT", reason=f"{label}_g_l")
        elif not st.facing_right:
            hold(session, 1, "RIGHT", reason=f"{label}_g_f")
        else:
            hold(session, 1, "R", *(("X",) if f % 6 == 0 else ()), reason=f"{label}_g_shoot")
    m_max0 = int(session.state.max_missiles)
    for f in range(180):
        if int(session.state.max_missiles) > m_max0:
            break
        hold(session, 1, "RIGHT", "B", *(("X",) if f % 5 == 0 else ()), reason=f"{label}_grab")
    wait_sn_message(session, label=f"{label}_box")
    if int(session.state.max_missiles) <= m_max0:
        raise RuntimeError(f"{label}: Frog Connector missile not collected: {session.state}")
    for f in range(180):
        st = session.state
        if int(st.room_id) == ROOM_BUSINESS or int(st.game_state) != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_BUSINESS, settle_frames=260, label=label)
        hold(session, 1, "LEFT", "B", *(("X",) if f % 5 == 0 else ()), reason=f"{label}_exit")
    raise TimeoutError(f"{label}: missed Business Center door: {session.state}")


def play_sn_business_bot_to_cathedral(session: ControllerSession) -> SuperMetroidState:
    """Business Center (0xA7DE bottom-right from 0xAA0E -> climb to r54 lip -> 0xA7B3 Cathedral Entrance)."""
    from super_metroid.ram import read_wram_u16
    from super_metroid.routes.controller_common import ensure_beam_ready
    from super_metroid.routes.rooms.room_ids import ROOM_BUSINESS
    from super_metroid.routes.skills.beam import with_pumps
    from super_metroid.routes.super_norfair_rbo.lower_norfair import play_manual_reserve_refill
    from super_metroid.routes.super_norfair_rbo.norfair_upper import play_sn_business_ice_lip_to_cathedral

    label = "sn_stock_biz_bot_to_cath"
    require_room(session, ROOM_BUSINESS, label)
    ensure_beam_ready(session, label=label)
    if int(session.state.health) < 180 and int(session.state.reserve_health) > 0:
        play_manual_reserve_refill(session, label=f"{label}_res")
    env = session.env
    r90_c7 = 0x10002 + 2 * (90 * 16 + 7)
    r90_c8 = 0x10002 + 2 * (90 * 16 + 8)
    st0 = session.state
    play_beam(
        session,
        BeamSpec(
            room=ROOM_BUSINESS,
            guide=((st0.samus_x, st0.samus_y), (160, 1650), (128, 1580), (128, 1498)),
            chords=with_pumps(("-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "L+B+A", "R+B+A", "U+X", "A+U+X")),
            goal="region",
            goal_x=(96, 160),
            goal_y=(1456, 1524),
            goal_grounded=True,
            chunk=3,
            width=180,
            per_cell=22,
            tube=110.0,
            speed_weight=12.0,
            energy_weight=6.0,
            max_damage=75,
            max_frames=240,
            smooth=False,
        ),
        label=f"{label}_to_r95",
    )
    for f in range(90):
        if (read_wram_u16(env, r90_c7) >> 12) == 0 or (read_wram_u16(env, r90_c8) >> 12) == 0:
            break
        hold(session, 1, "UP", *(("X",) if f % 5 == 0 else ()), reason=f"{label}_shoot_r90")
    st1 = session.state
    play_beam(
        session,
        BeamSpec(
            room=ROOM_BUSINESS,
            guide=(
                (st1.samus_x, st1.samus_y),
                (128, 1410), (80, 1340), (132, 1290), (108, 1225),
                (64, 1160), (108, 1065), (116, 985), (56, 907),
            ),
            chords=with_pumps(("-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "L+B+A", "R+B+A")),
            goal="region",
            goal_x=(38, 76),
            goal_y=(888, 916),
            goal_grounded=True,
            chunk=3,
            width=220,
            per_cell=26,
            tube=130.0,
            speed_weight=10.0,
            energy_weight=6.0,
            max_damage=120,
            max_frames=460,
            max_drop=96,
            miss_cost=14.0,
            footing_quota=0.25,
            segment_climbing=True,
            smooth=False,
        ),
        label=f"{label}_climb_lip",
    )
    return play_sn_business_ice_lip_to_cathedral(session)


def play_sn_business_top_to_cathedral(session: ControllerSession) -> SuperMetroidState:
    """Business Center (0xA7DE top elevator -> 0xA7B3 Cathedral Entrance): settle elevator, drop to Ice lip, exit east."""
    from super_metroid.routes.controller_common import ensure_beam_ready
    from super_metroid.routes.rooms.room_ids import ROOM_BUSINESS
    from super_metroid.routes.super_norfair_rbo.norfair_upper import play_sn_business_ice_lip_to_cathedral

    label = "sn_stock_biz_top_to_cath"
    require_room(session, ROOM_BUSINESS, label)
    ensure_beam_ready(session, label=label)
    if session.state.samus_y > 1800 or session.state.samus_y < 670:
        for _ in range(600):
            if session.state.samus_y == 680:
                break
            hold(session, 1, reason=f"{label}_elev_in")
        hold(session, 1, "LEFT", "B", reason=f"{label}_elev_heat")
    for _ in range(180):
        st = session.state
        if st.samus_y >= 895 and st.samus_x <= 72 and st.vertical_direction == 0:
            break
        x, y = st.samus_x, st.samus_y
        target = 86 if y < 695 else (136 if y < 815 else 56)
        d = "LEFT" if x > target + 4 else ("RIGHT" if x < target - 4 else None)
        hold(session, 1, *((d, "B") if d else ()), reason=f"{label}_drop")
    return play_sn_business_ice_lip_to_cathedral(session)


def play_sn_cathedral_to_rising_tide_beam(session: ControllerSession) -> SuperMetroidState:
    """Cathedral (0xA788 -> grab hidden Missile (34,28) [+5 M] -> hop OVER r9 c37 pillar -> 0xAFA3 Rising Tide)."""
    from super_metroid.routes.controller_common import ensure_beam_ready, unmorph, wait_ordinary_room
    from super_metroid.routes.super_norfair_rbo.opening import wait_sn_message

    ROOM_CATHEDRAL = 0xA788
    ROOM_RISING_TIDE = 0xAFA3
    label = "sn_stock_cath_to_rtide"
    require_room(session, ROOM_CATHEDRAL, label)
    ensure_beam_ready(session, label=label)
    unmorph(session)
    # If low HP from Ice Gate + Frog Connector detour, cast 1 quick CF on safe west entry sill (UN Farm refills 100%!).
    st_cf = session.state
    if (
        int(st_cf.health) < 320
        and int(st_cf.missiles) >= 10
        and int(st_cf.super_missiles) >= 10
        and int(st_cf.power_bombs) >= 11
    ):
        from super_metroid.routes.super_norfair_rbo.lower_norfair import (
            play_crystal_flash,
            play_manual_reserve_refill,
        )

        if int(session.state.reserve_health) > 0:
            play_manual_reserve_refill(session, label=f"{label}_cf_res")
        play_crystal_flash(session, heat_rate=10.0, wait_drain=True, max_wait_frames=2600, label=f"{label}_cf")
        ensure_beam_ready(session, label=label)
    m_max0 = int(session.state.max_missiles)
    blk_m = 0x10002 + 2 * (28 * 48 + 34)
    st0 = session.state
    # 1. Drop into c31..33 pit floor (x~516, y~443), reveal hidden (28,34), morph-roll in to grab Missile (+5 M)!
    from super_metroid.routes.controller_common import ensure_morph, read_room_tile_type

    st0 = session.state
    play_beam(
        session,
        BeamSpec(
            room=ROOM_CATHEDRAL,
            guide=((st0.samus_x, st0.samus_y), (240, 140), (390, 150), (492, 240), (496, 360), (516, 443)),
            chords=("-", "R", "L", "R+B", "L+B", "A", "R+A", "L+A", "R+B+A", "L+B+A", "R+X", "R+B+X"),
            goal="region",
            goal_x=(492, 536),
            goal_y=(425, 456),
            goal_grounded=True,
            chunk=3,
            width=240,
            per_cell=26,
            tube=140.0,
            speed_weight=12.0,
            energy_weight=5.0,
            max_damage=200,
            max_frames=460,
            smooth=False,
        ),
        label=f"{label}_to_pit",
    )
    # Walk to flat floor c32..33 (x>=522) facing right, crouch-shoot hidden block (28,34), morph & roll right to grab (552,456)!
    for _ in range(30):
        if session.state.samus_x >= 522 and session.state.facing_right and session.state.vertical_direction == 0:
            break
        hold(session, 1, "RIGHT", reason=f"{label}_fr")
    hold(session, 4, "DOWN", reason=f"{label}_cr")
    for f in range(45):
        if read_room_tile_type(session.env, 28, 34) == 0:
            break
        hold(session, 1, "DOWN", *(("X",) if f % 5 == 0 else ()), reason=f"{label}_rev_m")
    ensure_morph(session)
    for f in range(120):
        if int(session.state.max_missiles) > m_max0:
            break
        hold(session, 1, "RIGHT", *(("X",) if (read_room_tile_type(session.env, 28, 34) != 0 and f % 40 == 0) else ()), reason=f"{label}_roll_m")
    wait_sn_message(session, label=f"{label}_m_box")
    if int(session.state.max_missiles) <= m_max0:
        raise RuntimeError(f"{label}: Cathedral hidden missile not collected: {session.state}")
    for _ in range(60):
        if session.state.samus_x <= 516:
            break
        hold(session, 1, "LEFT", reason=f"{label}_roll_out")
    unmorph(session)
    ensure_beam_ready(session, label=label)

    # 2. Climb out of c30..32 pit and hop over r9 c37 pillar to the east shaft (x>=630), then drop to r22 door!
    st1 = session.state
    play_beam(
        session,
        BeamSpec(
            room=ROOM_CATHEDRAL,
            guide=(
                (st1.samus_x, st1.samus_y),
                (500, 390), (496, 300), (496, 175),
                (592, 108), (665, 140),
            ),
            chords=("-", "R", "L", "R+B", "L+B", "A", "R+A", "L+A", "R+B+A", "L+B+A", "R+B+X", "R+X"),
            goal="region",
            goal_x=(636, 715),
            goal_y=(95, 195),
            goal_grounded=False,
            chunk=3,
            width=260,
            per_cell=26,
            tube=145.0,
            speed_weight=10.0,
            energy_weight=5.0,
            max_damage=240,
            max_frames=460,
            max_drop=96,
            miss_cost=14.0,
            footing_quota=0.25,
            segment_climbing=True,
            smooth=False,
        ),
        label=f"{label}_cross",
    )
    for f in range(240):
        st = session.state
        if int(st.room_id) == ROOM_RISING_TIDE or int(st.game_state) != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_RISING_TIDE, settle_frames=260, label=label)
        if st.samus_y < 365:
            tx = 706 if st.samus_y < 275 else 684
            d = ("RIGHT",) if st.samus_x < tx - 6 else (("LEFT",) if st.samus_x > tx + 6 else ())
            hold(session, 1, *d, reason=f"{label}_fall")
        else:
            hold(session, 1, "RIGHT", "B", *(("X",) if f % 6 == 0 else ()), reason=f"{label}_door")
    raise TimeoutError(f"{label}: Rising Tide door missed: {session.state}")


def play_sn_rising_tide_to_bubble_stock(session: ControllerSession) -> SuperMetroidState:
    """Rising Tide (0xAFA3 -> 0xACB3 Bubble Mountain) with higher HP budget (we refill at UN Recharge in 3 rooms)."""
    from super_metroid.routes.controller_common import ensure_beam_ready, is_morph, unmorph
    from super_metroid.routes.rooms.wave.searched import cap_open
    from super_metroid.routes.skills.beam import with_pumps

    ROOM_RISING_TIDE = 0xAFA3
    ROOM_BUBBLE = 0xACB3
    label = "sn_stock_rtide_to_bubble"
    require_room(session, ROOM_RISING_TIDE, label)
    if is_morph(session.state.pose):
        unmorph(session)
    ensure_beam_ready(session, label=label)
    st = session.state
    cap_east = 0x10002 + 2 * (6 * 80 + 78)
    spec = BeamSpec(
        room=ROOM_RISING_TIDE,
        guide=(
            (st.samus_x, st.samus_y),
            (210, 128), (380, 118), (550, 126), (720, 124),
            (920, 116), (1120, 126), (1248, 139),
        ),
        chords=with_pumps(("-", "R", "L", "R+B", "A", "R+A", "R+B+A", "R+X", "R+B+X", "R+A+X", "R+B+A+X")),
        goal="door",
        goal_x=(1215, 1280),
        goal_y=(96, 168),
        chunk=4,
        width=200,
        per_cell=22,
        tube=140.0,
        speed_weight=18.0,
        energy_weight=6.0,
        max_damage=320,
        max_frames=820,
        extra_frames=8,
        smooth=False,
        **cap_open(cap_east),
    )
    return play_door_leg(session, (spec,), ROOM_BUBBLE, label=label, keep=4, settle_frames=260)


def play_sn_un_farm_topoff_stock(session: ControllerSession) -> SuperMetroidState:
    """0xAF72 -> 0xB139: drop r18 -> safe-scoop M=45, S=20, PB=25, R=200 -> exit west."""
    from super_metroid.routes.controller_common import ensure_beam_ready, is_morph, unmorph
    from super_metroid.routes.rooms.room_ids import ROOM_UPPER_NORFAIR_FARM
    from super_metroid.routes.skills.beam import with_pumps
    from super_metroid.routes.super_norfair_rbo.norfair_upper import (
        _drain_reserve_if_low,
        _exit_0xaf72_west_to_b139,
        _farm_0xaf72_safe_scoop,
    )

    label = "sn_stock_unfarm_topoff"
    require_room(session, ROOM_UPPER_NORFAIR_FARM, label)
    ensure_beam_ready(session, label=label)
    _drain_reserve_if_low(session, min_hp=55, label=label)
    st0 = session.state
    blk1 = 0x10002 + 2 * (18 * 32 + 14)
    blk2 = 0x10002 + 2 * (18 * 32 + 16)
    play_beam(
        session,
        BeamSpec(
            room=ROOM_UPPER_NORFAIR_FARM,
            guide=((st0.samus_x, st0.samus_y), (350, 139), (255, 139), (255, 250), (255, 395), (336, 395)),
            chords=with_pumps((
                "-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "R+B+A", "D", "D+X", "D+L+X", "L+X", "X",
            )),
            goal="region",
            goal_x=(322, 360),
            goal_y=(376, 405),
            goal_grounded=True,
            watch=((blk1, 0x1000), (blk2, 0x1000)),
            reward=((blk1, 0x1000, 0, 220.0), (blk2, 0x1000, 0, 220.0)),
            chunk=3,
            width=180,
            per_cell=22,
            tube=125.0,
            speed_weight=12.0,
            energy_weight=8.0,
            max_damage=75,
            max_frames=260,
            smooth=False,
        ),
        label=f"{label}_drop",
    )
    if is_morph(session.state.pose):
        unmorph(session)
    st_mid = session.state
    _farm_0xaf72_safe_scoop(
        session,
        want_m=int(st_mid.max_missiles),
        want_s=int(st_mid.max_super_missiles),
        want_pb=int(st_mid.max_power_bombs),
        want_r=int(st_mid.max_reserve_health),
        want_e=350,
        max_frames=18000,
        label=f"{label}_farm",
    )
    return _exit_0xaf72_west_to_b139(session, label=label)


def play_sn_bubble_west_to_un_farm_direct(session: ControllerSession) -> SuperMetroidState:
    """Bubble Mountain (0xACB3 west entry -> grab Missile (20,60) [+5 M] -> drop (42,4) -> SW door 0xAF72 UN Farm)."""
    from super_metroid.ram import read_wram_u16
    from super_metroid.routes.controller_common import (
        ensure_beam_ready,
        ensure_morph,
        fast_select_weapon,
        is_morph,
        read_room_tile_type,
        unmorph,
        wait_ordinary_room,
    )
    from super_metroid.routes.rooms.room_ids import ROOM_UPPER_NORFAIR_FARM
    from super_metroid.routes.super_norfair_rbo.opening import wait_sn_message

    ROOM_BUBBLE = 0xACB3
    label = "sn_stock_bubble_to_unfarm"
    require_room(session, ROOM_BUBBLE, label)
    ensure_beam_ready(session, label=label)
    env = session.env
    blk_c4 = 0x10002 + 2 * (42 * 32 + 4)
    cap_sw = 0x10002 + 2 * (54 * 32 + 1)

    # 1. Hop up to r35..36 upper path, run right to c28..29 crumble shaft, fall to (328, 968) [+5 M]!
    m_max0 = int(session.state.max_missiles)
    blk_r38 = 0x10002 + 2 * (38 * 32 + 14)
    st0 = session.state
    play_beam(
        session,
        BeamSpec(
            room=ROOM_BUBBLE,
            guide=(
                (st0.samus_x, st0.samus_y),
                (110, 580), (240, 560), (456, 610),
                (456, 740), (456, 920), (328, 955),
            ),
            chords=("-", "L", "R", "A", "L+B", "R+B", "L+A", "R+A", "L+B+A", "R+B+A", "R+X", "R+B+X", "D+X"),
            goal="pickup",
            goal_x=(312, 356),
            goal_y=(930, 976),
            goal_words=((0x09C8, 1, m_max0 + 5),),
            chunk=3,
            width=240,
            per_cell=24,
            tube=140.0,
            speed_weight=12.0,
            energy_weight=5.0,
            max_damage=200,
            max_frames=520,
            watch=((blk_r38, 0x1000), (0x09C8, 1)),
            reward=((blk_r38, 0x1000, 0, 120.0), (0x09C8, 1, m_max0 + 5, 1000.0)),
        ),
        label=f"{label}_grab_m",
    )
    wait_sn_message(session, label=f"{label}_m_box")
    if int(session.state.max_missiles) <= m_max0:
        raise RuntimeError(f"{label}: Bubble Mtn Missile not collected: {session.state}")

    # 2. Pre-clear r52 c29, r48 c28, r44 c29 with Wave Beam from ground (pierces walls!), then climb c28..29 -> (112, 650)!
    for _ in range(90):
        st = session.state
        if st.samus_x >= 456 and st.vertical_direction == 0:
            break
        hold(session, 1, "RIGHT", "B", *(("A",) if st.samus_x < 400 and st.vertical_direction == 0 else ()), reason=f"{label}_to_c29")
    for tx, rc in ((470, (52, 29)), (456, (48, 28)), (470, (44, 29))):
        for f in range(45):
            if read_room_tile_type(env, rc[0], rc[1]) == 0:
                break
            sx = int(session.state.samus_x)
            if sx < tx - 4:
                hold(session, 1, "RIGHT", reason=f"{label}_al_{rc[0]}")
            elif sx > tx + 4:
                hold(session, 1, "LEFT", reason=f"{label}_al_{rc[0]}")
            else:
                hold(session, 1, "UP", *(("X",) if f % 5 == 0 else ()), reason=f"{label}_sh_{rc[0]}")
    if int(session.state.health) < 380 and int(session.state.reserve_health) > 0:
        from super_metroid.routes.super_norfair_rbo.lower_norfair import play_manual_reserve_refill
        play_manual_reserve_refill(session, label=f"{label}_res")
    st = session.state
    blk_r52 = 0x10002 + 2 * (52 * 32 + 29)
    blk_r48 = 0x10002 + 2 * (48 * 32 + 28)
    blk_r44 = 0x10002 + 2 * (44 * 32 + 29)
    play_beam(
        session,
        BeamSpec(
            room=ROOM_BUBBLE,
            guide=(
                (st.samus_x, st.samus_y),
                (456, 910), (456, 800), (456, 700), (456, 560),
                (350, 505), (240, 505), (150, 505), (104, 565), (104, 650),
            ),
            chords=("-", "L", "R", "A", "L+B", "R+B", "L+A", "R+A", "L+B+A", "R+B+A", "U+X", "U+A+X", "R+U+X", "L+X", "L+B+X", "L+A+X"),
            goal="region",
            goal_x=(64, 124),
            goal_y=(620, 668),
            goal_grounded=True,
            chunk=3,
            width=240,
            per_cell=26,
            tube=88.0,
            speed_weight=10.0,
            energy_weight=5.0,
            max_damage=360,
            max_frames=960,
            max_drop=96,
            miss_cost=14.0,
            footing_quota=0.25,
            segment_climbing=True,
            watch=((blk_r52, 0x1000), (blk_r48, 0x1000), (blk_r44, 0x1000)),
            reward=((blk_r52, 0x1000, 0, 140.0), (blk_r48, 0x1000, 0, 180.0), (blk_r44, 0x1000, 0, 220.0)),
        ),
        label=f"{label}_drop",
    )
    ensure_morph(session)
    if (read_wram_u16(env, blk_c4) >> 12) != 0:
        fast_select_weapon(session, 3, label=f"{label}_sel_pb")
        pb0 = int(session.state.power_bombs)
        for _ in range(14):
            if int(session.state.power_bombs) < pb0:
                break
            hold(session, 1, "X", reason=f"{label}_pb")
        if int(session.state.selected_item) != 0:
            hold(session, 1, "Y", reason=f"{label}_can_pb")
        for _ in range(190):
            if (read_wram_u16(env, blk_c4) >> 12) == 0:
                break
            hold(session, 1, reason=f"{label}_pbw")
    for _ in range(200):
        st = session.state
        if st.samus_y >= 790:
            break
        d = "LEFT" if st.samus_x > 75 else ("RIGHT" if st.samus_x < 69 else None)
        hold(session, 1, *((d,) if d else ()), reason=f"{label}_fall_c4")
    unmorph(session)
    ensure_beam_ready(session, label=label)
    a_prev = False
    for f in range(240):
        st = session.state
        if int(st.room_id) == ROOM_UPPER_NORFAIR_FARM or int(st.game_state) != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_UPPER_NORFAIR_FARM, settle_frames=260, label=label)
        if is_morph(st.pose):
            unmorph(session)
            continue
        if st.samus_y < 855:
            tx = 112 if st.samus_y >= 790 else 72
            d = "LEFT" if st.samus_x > tx + 6 else ("RIGHT" if st.samus_x < tx - 6 else None)
            hold(session, 1, *((d, "B") if d else ()), reason=f"{label}_drop_bot")
            a_prev = False
            continue
        cap_open_now = (read_wram_u16(env, cap_sw) >> 12) == 0
        need_hop = st.samus_y > 912
        if need_hop:
            if st.vertical_direction == 0:
                if a_prev:
                    hold(session, 1, "LEFT", "B", reason=f"{label}_rel_sw")
                    a_prev = False
                else:
                    hold(session, 1, "LEFT", "B", "A", *(("X",) if (not cap_open_now and f % 5 == 0) else ()), reason=f"{label}_hop_sw")
                    a_prev = True
            elif st.vertical_direction == 1:
                hold(session, 1, "LEFT", "B", "A", *(("X",) if (not cap_open_now and f % 5 == 0) else ()), reason=f"{label}_rise_sw")
                a_prev = True
            else:
                hold(session, 1, "LEFT", "B", *(("X",) if (not cap_open_now and f % 5 == 0) else ()), reason=f"{label}_fall_sw")
                a_prev = False
        elif not cap_open_now and f % 5 == 0:
            hold(session, 1, "LEFT", "B", "X", reason=f"{label}_shoot_sw")
            a_prev = False
        else:
            hold(session, 1, "LEFT", "B", *(("L",) if f % 2 == 0 else ()), reason=f"{label}_enter_sw")
            a_prev = False
    raise TimeoutError(f"{label}: failed to exit Bubble bottom-left to 0xAF72: {session.state}")


# =========================================================================
# Stockup Upgrade Skills (+5 PB Crateria PB, +5 M Pit Room, +10 M GP Top)
# =========================================================================


def _dock_and_refill_gunship(session: ControllerSession, *, label: str) -> None:
    """From on or near Gunship roof (x~1152, y<=1110), dock and refill 100% E/R/M/S/PB."""
    from super_metroid.ram import read_wram_u16
    from super_metroid.routes.controller_common import CROUCH_POSES, POSE_ELEVATOR, is_morph, moonwalk_steer

    env = session.env
    docked = False
    down_cd = 0
    for _ in range(260):
        st = session.state
        if st.pose == POSE_ELEVATOR or read_wram_u16(env, 0x0A42) != 0xE695:
            docked = True
            break
        if down_cd > 0:
            down_cd -= 1
            hold(session, 1, reason=f"{label}_dw")
            continue
        if is_morph(st.pose) or st.pose in CROUCH_POSES:
            hold(session, 2, "UP", reason=f"{label}_up_st")
            down_cd = 3
            continue
        dx = 1152 - st.samus_x
        if abs(dx) > 3:
            hold(session, 1, *moonwalk_steer(st, 1152, tol=3, dash=abs(dx) > 16), reason=f"{label}_al")
        elif st.vertical_direction == 0:
            hold(session, 2, "DOWN", reason=f"{label}_dock")
            down_cd = 8
        else:
            hold(session, 1, reason=f"{label}_ld")
    if not docked:
        raise TimeoutError(f"{label}: Gunship dock failed: {session.state}")
    for _ in range(240):
        if session.state.samus_y >= 1136:
            break
        hold(session, 1, reason=f"{label}_lower")
    hold(session, 22, reason=f"{label}_pw")
    hold(session, 2, "RIGHT", reason=f"{label}_no")
    hold(session, 8, reason=f"{label}_ns")
    hold(session, 2, "A", reason=f"{label}_ac")
    refilled = False
    for tick in range(1800):
        st = session.state
        if (
            st.health >= st.max_health
            and st.reserve_health >= st.max_reserve_health
            and st.missiles >= st.max_missiles
            and st.super_missiles >= st.max_super_missiles
            and st.power_bombs >= st.max_power_bombs
        ):
            refilled = True
        unlocked = read_wram_u16(env, 0x0A42) == 0xE695 and st.pose != POSE_ELEVATOR
        if refilled and unlocked:
            return
        if refilled:
            ph = tick % 24
            if ph in (0, 1):
                hold(session, 1, "RIGHT", reason=f"{label}_n2")
            elif ph in (8, 9):
                hold(session, 1, "A", reason=f"{label}_a2")
            elif ph in (16, 17):
                hold(session, 1, "B", reason=f"{label}_b2")
            else:
                hold(session, 1, reason=f"{label}_s2")
        else:
            hold(session, 1, reason=f"{label}_rw")
    raise TimeoutError(f"{label}: Gunship refill timed out: {session.state}")


def play_sn_landing_refill_to_crat_pb(session: ControllerSession) -> SuperMetroidState:
    """Landing Site (0x91F8 east entry -> Gunship refill -> diagonal spark -> 0x93AA Crateria PB)."""
    from super_metroid.routes.controller_common import (
        ensure_beam_ready,
        ensure_morph,
        fast_select_weapon,
        read_room_tile_type,
        unmorph,
        wait_ordinary_room,
    )
    from super_metroid.routes.rooms.room_ids import ROOM_LANDING_SITE
    from super_metroid.routes.skills.shinespark import activate_shinespark

    ROOM_CRAT_PB = 0x93AA
    label = "sn_stock_landing_to_crat_pb"
    require_room(session, ROOM_LANDING_SITE, label)
    ensure_beam_ready(session, label=label)
    env = session.env

    # 1. Sprint west to east of Gunship, Hi-Jump onto roof (1152, 1088), refill 100%.
    for _ in range(360):
        if session.state.samus_x <= 1300:
            break
        hold(session, 1, "LEFT", "B", reason=f"{label}_app")
    hold(session, 22, "LEFT", "B", "A", reason=f"{label}_j_roof")
    for _ in range(45):
        if session.state.vertical_direction == 0 and session.state.samus_y <= 1110:
            break
        d = "LEFT" if session.state.samus_x > 1165 else ("RIGHT" if session.state.samus_x < 1140 else "")
        hold(session, 1, *((d,) if d else ()), reason=f"{label}_land_roof")
    _dock_and_refill_gunship(session, label=label)

    # 2. Sprint west to x<=720, charge Speed Booster east to x>=1340, crouch-store spark,
    #    spin-jump back onto Gunship roof (1154, 1091), face RIGHT, diagonal up-right spark onto r22 roof!
    for _ in range(260):
        if session.state.samus_x <= 720 and session.state.vertical_direction == 0:
            break
        hold(session, 1, "LEFT", "B", reason=f"{label}_west")
    for _ in range(260):
        st = session.state
        if int(st.speed_counter) >= 4 and st.samus_x >= 1340:
            break
        hold(session, 1, "RIGHT", "B", reason=f"{label}_charge")
    for _ in range(14):
        hold(session, 1, "DOWN", reason=f"{label}_store")
        if int(session.state.shinespark_timer) > 0:
            break
    if int(session.state.shinespark_timer) == 0:
        raise RuntimeError(f"{label}: failed to store spark: {session.state}")
    hold(session, 4, "UP", reason=f"{label}_up")
    for _ in range(40):
        if session.state.samus_x <= 1300 and session.state.pose in (9, 10, 11, 12, 13, 14):
            break
        hold(session, 1, "LEFT", "B", reason=f"{label}_run_ship")
    hold(session, 22, "LEFT", "B", "A", reason=f"{label}_spin_ship")
    for _ in range(45):
        if session.state.vertical_direction == 0 and session.state.samus_y <= 1110:
            break
        d = "LEFT" if session.state.samus_x > 1165 else ("RIGHT" if session.state.samus_x < 1140 else "")
        hold(session, 1, *((d,) if d else ()), reason=f"{label}_land_ship2")
    hold(session, 1, "RIGHT", reason=f"{label}_face_r")
    for _ in range(14):
        if session.state.pose == 1 and session.state.momentum_x == 0:
            break
        hold(session, 1, reason=f"{label}_brk")
    activate_shinespark(
        session, "RIGHT", "R", hold_frames=40, travel_budget=200,
        pre_stand_frames=2, pre_stand_buttons=("UP",), label=f"{label}_diag",
    )

    # 3. Walk down r22..r24 roof to yellow PB door (22, 142), blast with 1 PB, enter 0x93AA!
    for _ in range(220):
        if session.state.samus_x >= 2240 and session.state.vertical_direction == 0:
            break
        hold(session, 1, "RIGHT", "B", reason=f"{label}_to_door")
    if session.state.samus_y > 430:
        raise RuntimeError(f"{label}: diagonal spark missed upper Crateria PB roof: {session.state}")
    if read_room_tile_type(env, 22, 142) != 0:
        ensure_morph(session)
        fast_select_weapon(session, 3, label=f"{label}_sel_pb")
        pb0 = int(session.state.power_bombs)
        for _ in range(14):
            if int(session.state.power_bombs) < pb0:
                break
            hold(session, 1, "X", reason=f"{label}_pb")
        ensure_beam_ready(session, label=f"{label}_beam")
        for _ in range(190):
            if read_room_tile_type(env, 22, 142) == 0:
                break
            hold(session, 1, reason=f"{label}_pbw")
        unmorph(session)
    for f in range(140):
        st = session.state
        if int(st.room_id) == ROOM_CRAT_PB or int(st.game_state) != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_CRAT_PB, settle_frames=260, label=label)
        hold(session, 1, "RIGHT", "B", *(("X",) if f % 6 == 0 else ()), reason=f"{label}_enter")
    raise TimeoutError(f"{label}: missed 0x93AA Crateria PB door: {session.state}")


def play_sn_crat_pb_collect(session: ControllerSession) -> SuperMetroidState:
    """Crateria Power Bomb Room (0x93AA -> collect PB (29,7) [+5 max PB -> 30] -> exit west to 0x91F8)."""
    from super_metroid.routes.controller_common import ensure_beam_ready, unmorph
    from super_metroid.routes.rooms.room_ids import ROOM_LANDING_SITE
    from super_metroid.routes.super_norfair_rbo.opening import wait_sn_message

    ROOM_CRAT_PB = 0x93AA
    label = "sn_stock_crat_pb"
    require_room(session, ROOM_CRAT_PB, label)
    ensure_beam_ready(session, label=label)
    unmorph(session)
    pb_max0 = int(session.state.max_power_bombs)
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=ROOM_CRAT_PB,
            guide=((st.samus_x, st.samus_y), (140, 145), (260, 145), (370, 145), (472, 120)),
            chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A", "R+X", "R+B+X", "R+A+X", "R+B+A+X"),
            goal="pickup",
            goal_x=(452, 492),
            goal_y=(96, 152),
            goal_words=((0x09D0, 1, pb_max0 + 5),),
            chunk=3,
            width=220,
            per_cell=24,
            tube=160.0,
            max_damage=180,
            max_frames=360,
            watch=((0x09D0, 1),),
            reward=((0x09D0, 1, pb_max0 + 5, 1000.0),),
        ),
        label=f"{label}_grab",
    )
    wait_sn_message(session, label=f"{label}_box")
    if int(session.state.max_power_bombs) <= pb_max0:
        raise RuntimeError(f"{label}: Crateria PB not collected: {session.state}")
    st = session.state
    spec = BeamSpec(
        room=ROOM_CRAT_PB,
        guide=((st.samus_x, st.samus_y), (370, 145), (260, 145), (140, 145), (18, 139)),
        chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A", "L+X", "L+B+X", "L+A+X", "L+B+A+X"),
        goal="door",
        goal_x=(0, 44),
        goal_y=(96, 168),
        chunk=3,
        width=220,
        per_cell=24,
        tube=160.0,
        max_damage=180,
        max_frames=360,
    )
    return play_door_leg(session, (spec,), ROOM_LANDING_SITE, label=f"{label}_exit", keep=4, settle_frames=260)


def play_sn_landing_top_refill_to_parlor(session: ControllerSession) -> SuperMetroidState:
    """Landing Site (0x91F8 from 0x93AA top-east -> drop west to 0x92FD Parlor; PB already 30/30!)."""
    from super_metroid.routes.controller_common import ensure_beam_ready
    from super_metroid.routes.rooms.room_ids import ROOM_LANDING_SITE, ROOM_PARLOR

    label = "sn_stock_landing_top_to_parlor"
    require_room(session, ROOM_LANDING_SITE, label)
    ensure_beam_ready(session, label=label)
    # Run west off upper roof (x~2264 -> x~1680) then beam-drop cleanly down past ledges into Parlor (18, 1163)!
    for _ in range(180):
        if session.state.samus_x <= 1700:
            break
        hold(session, 1, "LEFT", "B", reason=f"{label}_off_roof")
    for _ in range(140):
        if session.state.samus_y >= 1150 and session.state.vertical_direction == 0:
            break
        hold(session, 1, "LEFT", reason=f"{label}_fall_ground")
    st = session.state
    spec = BeamSpec(
        room=ROOM_LANDING_SITE,
        guide=((st.samus_x, st.samus_y), (1152, 1180), (700, 1180), (350, 1163), (18, 1163)),
        chords=("-", "L", "R", "A", "L+A", "L+B", "L+B+A", "L+X", "L+B+X"),
        goal="door",
        goal_x=(0, 44),
        goal_y=(1120, 1200),
        chunk=4,
        width=180,
        per_cell=20,
        tube=200.0,
        max_frames=460,
        max_damage=40,
    )
    return play_door_leg(session, (spec,), ROOM_PARLOR, label=f"{label}_west", keep=4, settle_frames=260)


def play_sn_climb_to_pit_room(session: ControllerSession) -> SuperMetroidState:
    """Climb (0x96BA top entry -> drop straight to r134 c30 blue door -> 0x975C Pit Room)."""
    from super_metroid.routes.controller_common import ensure_beam_ready, unmorph
    from super_metroid.routes.rooms.room_ids import ROOM_CLIMB

    ROOM_PIT = 0x975C
    label = "sn_stock_climb_to_pit"
    require_room(session, ROOM_CLIMB, label)
    ensure_beam_ready(session, label=label)
    unmorph(session)
    st = session.state
    spec = BeamSpec(
        room=ROOM_CLIMB,
        guide=(
            (st.samus_x, st.samus_y),
            (384, 320), (384, 700), (384, 1100), (384, 1500),
            (384, 1900), (384, 2170), (484, 2170),
        ),
        chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A", "R+X", "R+B+X"),
        goal="door",
        goal_x=(460, 505),
        goal_y=(2140, 2205),
        chunk=4,
        width=180,
        per_cell=20,
        tube=140.0,
        max_frames=780,
        max_damage=60,
    )
    return play_door_leg(session, (spec,), ROOM_PIT, label=label, keep=3, settle_frames=260)


def play_sn_pit_room_missile_collect(session: ControllerSession) -> SuperMetroidState:
    """Pit Room (0x975C -> 1 PB blasts c5 shaft -> collect Missile (5,26) [+5 M] -> climb out -> 0x96BA Climb)."""
    from super_metroid.routes.controller_common import (
        ensure_beam_ready,
        ensure_morph,
        fast_select_weapon,
        read_room_tile_type,
        unmorph,
        wait_ordinary_room,
    )
    from super_metroid.routes.rooms.room_ids import ROOM_CLIMB
    from super_metroid.routes.super_norfair_rbo.opening import wait_sn_message

    ROOM_PIT = 0x975C
    label = "sn_stock_pit_missile"
    require_room(session, ROOM_PIT, label)
    ensure_beam_ready(session, label=label)
    unmorph(session)
    env = session.env
    m_max0 = int(session.state.max_missiles)

    # 1. Walk to c5 (x~88), morph, lay 1 PB to clear r10..15 c5 shaft, drop straight onto (88, 424) [+5 M]!
    for _ in range(90):
        st = session.state
        if 82 <= st.samus_x <= 94 and st.vertical_direction == 0:
            break
        hold(session, 1, "RIGHT" if st.samus_x < 85 else "LEFT", reason=f"{label}_to_c5")
    ensure_morph(session)
    if read_room_tile_type(env, 13, 5) != 0:
        fast_select_weapon(session, 3, label=f"{label}_sel_pb")
        pb0 = int(session.state.power_bombs)
        for _ in range(14):
            if int(session.state.power_bombs) < pb0:
                break
            hold(session, 1, "X", reason=f"{label}_pb")
        if int(session.state.selected_item) != 0:
            hold(session, 1, "Y", reason=f"{label}_can_pb")
        for _ in range(190):
            if read_room_tile_type(env, 13, 5) == 0:
                break
            hold(session, 1, reason=f"{label}_pbw")
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=ROOM_PIT,
            guide=((st.samus_x, st.samus_y), (72, 232), (88, 315), (36, 360), (36, 424), (88, 424)),
            chords=("-", "L", "R", "D", "U", "A", "L+A", "R+A", "L+B", "R+B", "L+D", "R+D"),
            goal="pickup",
            goal_x=(68, 108),
            goal_y=(400, 448),
            goal_words=((0x09C8, 1, m_max0 + 5),),
            chunk=3,
            width=200,
            per_cell=24,
            tube=140.0,
            max_frames=320,
            max_damage=40,
            watch=((0x09C8, 1),),
            reward=((0x09C8, 1, m_max0 + 5, 1000.0),),
        ),
        label=f"{label}_drop_m",
    )
    wait_sn_message(session, label=f"{label}_box")
    if int(session.state.max_missiles) <= m_max0:
        raise RuntimeError(f"{label}: Pit Room Missile not collected: {session.state}")

    # 2. Climb back up around r23 -> r19 c5 morph hole -> r14..15 c4 -> r09 -> exit west into 0x96BA Climb!
    unmorph(session)
    ensure_beam_ready(session, label=label)
    st = session.state
    spec = BeamSpec(
        room=ROOM_PIT,
        guide=((st.samus_x, st.samus_y), (36, 415), (36, 345), (88, 340), (88, 285), (72, 235), (88, 150), (16, 139)),
        chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A", "L+X", "L+B+X", "D", "U", "D+L", "D+R", "D+A", "U+A"),
        goal="door",
        goal_x=(0, 44),
        goal_y=(96, 168),
        chunk=3,
        width=260,
        per_cell=26,
        tube=140.0,
        max_frames=520,
        max_damage=60,
        max_drop=96,
        miss_cost=14.0,
        footing_quota=0.25,
        segment_climbing=True,
    )
    return play_door_leg(session, (spec,), ROOM_CLIMB, label=f"{label}_exit", keep=4, settle_frames=260)


def play_sn_climb_pit_to_supers(session: ControllerSession) -> SuperMetroidState:
    """Climb (0x96BA from 0x975C at r134 c30 -> climb 16 rows to r120 -> tunnel -> 0x99F9 Crateria Supers)."""
    from super_metroid.routes.controller_common import ensure_beam_ready, unmorph
    from super_metroid.routes.rooms.room_ids import ROOM_CLIMB

    label = "sn_stock_climb_pit_to_sup"
    require_room(session, ROOM_CLIMB, label)
    ensure_beam_ready(session, label=label)
    unmorph(session)
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=ROOM_CLIMB,
            guide=((st.samus_x, st.samus_y), (384, 2120), (384, 2020), (412, 1907)),
            chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A"),
            goal="region",
            goal_x=(396, 434),
            goal_y=(1884, 1924),
            goal_grounded=True,
            chunk=3,
            width=200,
            per_cell=22,
            tube=140.0,
            max_frames=320,
            max_damage=40,
            max_drop=96,
            miss_cost=14.0,
            footing_quota=0.25,
            segment_climbing=True,
        ),
        label=f"{label}_up",
    )
    # Reuse play_sn_climb_to_supers (its drop beam trivially hits our already-reached r120 goal in 4f!).
    return play_sn_climb_to_supers(session)


def play_sn_parlor_bottom_to_landing_hj(session: ControllerSession) -> SuperMetroidState:
    """Parlor (0x92FD from 0x9A44 at (295, 907) -> climb shaft -> top-east door -> 0x91F8 Landing Site)."""
    from super_metroid.routes.controller_common import ensure_beam_ready, unmorph
    from super_metroid.routes.rooms.room_ids import ROOM_LANDING_SITE, ROOM_PARLOR

    label = "sn_stock_parlor_to_landing"
    require_room(session, ROOM_PARLOR, label)
    ensure_beam_ready(session, label=label)
    unmorph(session)
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=ROOM_PARLOR,
            guide=(
                (st.samus_x, st.samus_y),
                (384, 860), (400, 720), (384, 560), (384, 380), (400, 220), (522, 138),
            ),
            chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A"),
            goal="region",
            goal_x=(490, 560),
            goal_y=(105, 165),
            goal_grounded=True,
            chunk=3,
            width=220,
            per_cell=24,
            tube=145.0,
            max_frames=560,
            max_damage=60,
            max_drop=96,
            miss_cost=14.0,
            footing_quota=0.25,
            segment_climbing=True,
        ),
        label=f"{label}_climb",
    )
    st = session.state
    spec = BeamSpec(
        room=ROOM_PARLOR,
        guide=((st.samus_x, st.samus_y), (684, 171), (900, 90), (1065, 126), (1256, 139)),
        chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A", "R+X", "R+B+X"),
        goal="door",
        goal_x=(1232, 1280),
        goal_y=(96, 168),
        chunk=3,
        width=200,
        per_cell=22,
        tube=145.0,
        max_frames=380,
        max_damage=40,
    )
    return play_door_leg(session, (spec,), ROOM_LANDING_SITE, label=f"{label}_east", keep=4, settle_frames=260)


def play_sn_landing_west_to_gauntlet_stock(session: ControllerSession) -> SuperMetroidState:
    """Landing Site (0x91F8 west entry -> Gunship refill -> Hi-Jump cliff -> 1 PB -> 0x92B3 Gauntlet Entrance)."""
    from super_metroid.routes.controller_common import ensure_beam_ready, place_power_bomb, read_room_tile_type, unmorph
    from super_metroid.routes.rooms.room_ids import ROOM_LANDING_SITE
    from super_metroid.routes.skills.beam import with_pumps
    from super_metroid.routes.super_norfair_rbo.norfair import ROOM_GAUNTLET_ENTRANCE, _stand_if_low, _tile_addr

    label = "sn_stock_landing_to_gauntlet"
    require_room(session, ROOM_LANDING_SITE, label)
    ensure_beam_ready(session, label=label)
    env = session.env

    # 1. Sprint east to Gunship roof (1152, 1088) and refill 100% E/R/M/S/PB.
    here = (int(session.state.samus_x), int(session.state.samus_y))
    play_beam(
        session,
        BeamSpec(
            room=ROOM_LANDING_SITE,
            guide=(here, (300, 1163), (650, 1190), (960, 1190), (1050, 1120), (1152, 1088)),
            chords=("-", "L", "R", "R+B", "R+A", "R+B+A", "A", "L+A"),
            goal_x=(1140, 1164),
            goal_y=(1080, 1094),
            goal_grounded=True,
            chunk=4,
            width=160,
            per_cell=18,
            tube=140.0,
            speed_weight=10.0,
            max_frames=420,
            max_damage=30,
            energy_weight=8.0,
            jobs=6,
        ),
        label=f"{label}_to_ship",
    )
    _dock_and_refill_gunship(session, label=label)

    # 2. Run left to cliff (x~670), Hi-Jump wall-jump up to Obstacle A ledge (620, 635), 1 PB, enter 0x92B3!
    for _ in range(180):
        st = session.state
        if int(st.samus_x) <= 710 and int(st.samus_y) >= 1170 and st.vertical_direction == 0:
            break
        hold(session, 1, "LEFT", "B", reason=f"{label}_to_cliff")
    here = (int(session.state.samus_x), int(session.state.samus_y))
    play_beam(
        session,
        BeamSpec(
            room=ROOM_LANDING_SITE,
            guide=(here, (680, 1080), (680, 960), (665, 840), (640, 740), (630, 645), (620, 635)),
            chords=("-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "L+B+A", "R+B+A"),
            goal="region",
            goal_x=(612, 648),
            goal_y=(600, 650),
            goal_grounded=False,
            chunk=3,
            width=220,
            per_cell=24,
            tube=120.0,
            max_drop=96,
            miss_cost=25.0,
            footing_quota=0.25,
            speed_weight=10.0,
            energy_weight=10.0,
            max_damage=30,
            max_frames=360,
            jobs=6,
        ),
        label=f"{label}_cliff",
    )
    place_power_bomb(session, label=f"{label}_pb_a", cancel_beam=True)
    for _ in range(210):
        if read_room_tile_type(env, 40, 30) == 0 and read_room_tile_type(env, 39, 38) == 0:
            break
        hold(session, 1, reason=f"{label}_wait_a")
    _stand_if_low(session, label=label)
    ensure_beam_ready(session, label=label)
    if int(session.state.samus_y) > 900:
        for _ in range(180):
            st = session.state
            if int(st.samus_x) <= 710 and int(st.samus_y) >= 1170 and st.vertical_direction == 0:
                break
            hold(session, 1, "LEFT", "B", reason=f"{label}_to_cliff2")
        here = (int(session.state.samus_x), int(session.state.samus_y))
        play_beam(
            session,
            BeamSpec(
                room=ROOM_LANDING_SITE,
                guide=(here, (680, 1080), (680, 960), (665, 840), (640, 740), (620, 635)),
                chords=("-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "L+B+A", "R+B+A"),
                goal="region",
                goal_x=(580, 648),
                goal_y=(595, 650),
                goal_grounded=False,
                chunk=3,
                width=220,
                per_cell=24,
                tube=120.0,
                max_drop=96,
                miss_cost=25.0,
                footing_quota=0.25,
                speed_weight=10.0,
                energy_weight=10.0,
                max_damage=30,
                max_frames=360,
                jobs=6,
            ),
            label=f"{label}_cliff2",
        )
    gaunt_cap = _tile_addr(38, 1, 144)
    here = (int(session.state.samus_x), int(session.state.samus_y))
    return play_door_leg(
        session,
        (
            BeamSpec(
                room=ROOM_LANDING_SITE,
                guide=(here, (645, 720), (590, 635), (420, 635), (220, 635), (18, 635)),
                chords=with_pumps(("-", "L", "R", "L+B", "R+B", "L+A", "R+A", "L+B+A", "R+B+A", "A", "L+X", "L+B+X", "L+A+X", "X")),
                goal="door",
                goal_x=(0, 42),
                goal_y=(590, 675),
                chunk=3,
                width=220,
                per_cell=24,
                tube=140.0,
                max_drop=96,
                miss_cost=20.0,
                footing_quota=0.25,
                speed_weight=12.0,
                energy_weight=10.0,
                max_damage=30,
                max_frames=340,
                jobs=6,
                watch=((gaunt_cap, 0x1000),),
                reward=((gaunt_cap, 0x1000, 8, 60.0), (gaunt_cap, 0x1000, 0, 140.0)),
            ),
        ),
        ROOM_GAUNTLET_ENTRANCE,
        label=f"{label}_enter",
        keep=4,
        settle_frames=260,
    )


def play_sn_gauntlet_etank_passthrough_stock(session: ControllerSession) -> SuperMetroidState:
    """Gauntlet E-Tank Room revisit (0x965B -> 0x99BD TOP, E-Tank already collected in R66)."""
    from super_metroid.routes.super_norfair_rbo.norfair import play_sn_gauntlet_etank

    return play_sn_gauntlet_etank(session, require_etank=False)


def play_sn_green_pirates_top_2m_stock(session: ControllerSession) -> SuperMetroidState:
    """Green Pirates Shaft TOP (0x99BD -> collect BOTH (2,27) & (13,27) [+10 max M] -> 0x9969 Lower Mushrooms)."""
    from super_metroid.routes.controller_common import (
        ensure_beam_ready,
        is_morph,
        morph_pose_confirmed,
        read_room_tile_type,
        unmorph,
    )
    from super_metroid.routes.rooms.room_ids import ROOM_GREEN_PIRATES
    from super_metroid.routes.super_norfair_rbo.opening import play_sn_green_pirates, wait_sn_message

    label = "sn_stock_gp_top_2m"
    require_room(session, ROOM_GREEN_PIRATES, label)
    ensure_beam_ready(session, label=label)
    env = session.env
    m_max0 = int(session.state.max_missiles)

    # 1. Shoot r09 shot blocks, morph and roll onto r10 c6..9 crumble shaft.
    hold(session, 2, "LEFT", reason=f"{label}_face_l")
    for _ in range(4):
        hold(session, 3, "DOWN", reason=f"{label}_crouch")
        hold(session, 2, "DOWN", "X", reason=f"{label}_cshot")
        hold(session, 7, "DOWN", reason=f"{label}_cwait")
    morph_pose_confirmed(session, label=f"{label}_morph_in")
    for _ in range(90):
        if int(session.state.samus_y) >= 170:
            break
        x = int(session.state.samus_x)
        hold(session, 1, *(("LEFT",) if x > 128 else (("RIGHT",) if x < 126 else ())), reason=f"{label}_roll_shaft")

    # 2. Fall down c6..9 crumble chute centered at x=127 (crumbles BOTH c6..7 AND c8..9 simultaneously!) to y >= 340,
    #    lay 1 PB (blasts BOTH c4..5 and c10..11 wide open in 73f!), then grab BOTH Missiles (13,27) & (2,27) (+10 M)!
    from super_metroid.routes.controller_common import place_power_bomb

    for _ in range(240):
        st = session.state
        if int(st.samus_y) >= 340:
            break
        x = int(st.samus_x)
        hold(session, 1, *(("LEFT",) if x > 128 else (("RIGHT",) if x < 126 else ())), reason=f"{label}_drop22")
    place_power_bomb(session, label=f"{label}_pb", cancel_beam=True)
    unmorph(session)
    ensure_beam_ready(session, label=label)
    for f in range(180):
        if read_room_tile_type(env, 26, 4) == 0 and read_room_tile_type(env, 26, 10) == 0:
            break
        x = int(session.state.samus_x)
        st_x = ("LEFT",) if x > 128 else (("RIGHT",) if x < 126 else ())
        hold(session, 1, *st_x, *(("A",) if f % 20 < 12 else ()), reason=f"{label}_hop_pb")
    # 2b. Grab RIGHT Missile (13,27) FIRST (we are in c8..9 directly adjacent to cleared c10..11!),
    #     then jump UP to r22..23 (y~360) and LEFT across c6..7 into cleared c4..5 to grab LEFT Missile (2,27)!
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=ROOM_GREEN_PIRATES,
            guide=((st.samus_x, st.samus_y), (176, 415), (216, 428)),
            chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A", "D", "U"),
            goal="pickup",
            goal_x=(196, 236),
            goal_y=(400, 456),
            goal_words=((0x09C8, 1, m_max0 + 5),),
            chunk=2,
            width=220,
            per_cell=26,
            tube=140.0,
            max_damage=40,
            max_frames=180,
            watch=((0x09C8, 1),),
            reward=((0x09C8, 1, m_max0 + 5, 1000.0),),
        ),
        label=f"{label}_grab_r",
    )
    wait_sn_message(session, label=f"{label}_box_r")
    m_mid = int(session.state.max_missiles)
    if m_mid <= m_max0:
        raise RuntimeError(f"{label}: Green Pirates right Missile not collected: {session.state}")
    unmorph(session)
    ensure_beam_ready(session, label=label)
    if read_room_tile_type(env, 26, 4) != 0 or read_room_tile_type(env, 24, 10) != 0:
        place_power_bomb(session, label=f"{label}_pb2", cancel_beam=True)
        for _ in range(190):
            if read_room_tile_type(env, 26, 4) == 0 and read_room_tile_type(env, 24, 10) == 0:
                break
            hold(session, 1, reason=f"{label}_pb2w")
        unmorph(session)
        ensure_beam_ready(session, label=label)

    st = session.state
    try:
        play_beam(
            session,
            BeamSpec(
                room=ROOM_GREEN_PIRATES,
                guide=((st.samus_x, st.samus_y), (144, 380), (140, 315), (112, 325), (112, 415), (40, 428)),
                chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A"),
                goal="pickup",
                goal_x=(20, 60),
                goal_y=(400, 456),
                goal_words=((0x09C8, 1, m_mid + 5),),
                chunk=3,
                width=240,
                per_cell=26,
                tube=120.0,
                max_drop=96,
                miss_cost=14.0,
                footing_quota=0.25,
                segment_climbing=True,
                max_damage=40,
                max_frames=320,
                watch=((0x09C8, 1),),
                reward=((0x09C8, 1, m_mid + 5, 1000.0),),
            ),
            label=f"{label}_grab_l",
        )
        wait_sn_message(session, label=f"{label}_box_l")
    except TimeoutError:
        print(f"[{label}] skipped left GP missile (already have M={session.state.max_missiles}, continuing)", flush=True)

    # 3. Step back into c6..9 crumble shaft (x=136 if from right alcove, x=112 if from left) and descend!
    for f in range(950):
        st = session.state
        if int(st.samus_y) >= 1135:
            break
        x, y = int(st.samus_x), int(st.samus_y)
        if y < 540:
            tx = 136 if (y < 460 and x >= 128) else (112 if (y < 460 and x < 128) else 128)
            btns = ["LEFT"] if x > tx + 4 else (["RIGHT"] if x < tx - 4 else [])
            if y < 455 and x > 148 and f % 5 == 0:
                btns.append("X")
            if y >= 480 and is_morph(st.pose):
                btns.append("UP")
            hold(session, 1, *btns, reason=f"{label}_fall1")
        elif y < 608:
            tx = 104 if x <= 128 else 152
            btns = ["LEFT"] if x > tx + 3 else (["RIGHT"] if x < tx - 3 else [])
            hold(session, 1, *btns, reason=f"{label}_r37")
        elif y < 995:
            if y < 672:
                tx = 124
            elif y < 736:
                tx = 136
            elif y < 800:
                tx = 124
            elif y < 864:
                tx = 136
            else:
                tx = 128
            btns = ["LEFT"] if x > tx + 4 else (["RIGHT"] if x < tx - 4 else [])
            if st.vertical_direction == 0 and y >= 960 and abs(x - 128) <= 8 and read_room_tile_type(env, 62, 7) != 0:
                hold(session, 1, "A", reason=f"{label}_r62_hop")
                continue
            if y >= 940 and read_room_tile_type(env, 62, 7) != 0 and st.vertical_direction != 0 and f % 5 == 0:
                hold(session, 1, "DOWN", "X", reason=f"{label}_r62_shot")
                continue
            hold(session, 1, *btns, reason=f"{label}_mid")
        else:
            tx = 152 if y < 1070 else 64
            if abs(x - 64) <= 10 and y >= 1075:
                hold(session, 1, reason=f"{label}_r69_crumble")
            elif x > tx + 4:
                hold(session, 1, "LEFT", "B", reason=f"{label}_r69_l")
            elif x < tx - 4:
                hold(session, 1, "RIGHT", "B", reason=f"{label}_r69_r")
            else:
                hold(session, 1, reason=f"{label}_r69_drop")
    if int(session.state.samus_y) < 1135:
        raise TimeoutError(f"{label}: failed to reach lower shaft: {session.state}")
    return play_sn_green_pirates(session)


def play_sn_big_pink_to_pink_pb(session: ControllerSession) -> SuperMetroidState:
    """Big Pink (0x9D19 -> collect Missile #1 (36,50) [+5 M] -> open r56 c36 PB wall -> 0x9E11 Pink PB top door)."""
    from super_metroid.routes.controller_common import (
        ensure_beam_ready,
        place_power_bomb,
        read_room_tile_type,
        unmorph,
    )
    from super_metroid.routes.super_norfair_rbo.opening import wait_sn_message

    ROOM_PINK_PB = 0x9E11
    label = "sn_stock_bp_to_pink_pb"
    require_room(session, ROOM_BIG_PINK, label)
    ensure_beam_ready(session, label=label)
    unmorph(session)
    env = session.env

    for _ in range(120):
        if session.state.samus_y >= 725 and session.state.samus_x >= 910:
            break
        hold(session, 1, "RIGHT", "B", reason=f"{label}_off_r42")
    m_max0 = int(session.state.max_missiles)
    play_beam(
        session,
        BeamSpec(
            room=ROOM_BIG_PINK,
            guide=((session.state.samus_x, session.state.samus_y), (896, 779), (760, 860), (660, 860), (612, 820), (584, 795)),
            chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+B+A", "R+B+A", "L+X", "L+A+X"),
            goal="pickup",
            goal_x=(564, 604),
            goal_y=(780, 825),
            goal_words=((0x09C8, 1, m_max0 + 5),),
            chunk=3,
            width=260,
            per_cell=26,
            tube=260.0,
            max_frames=440,
            max_damage=100,
            energy_weight=5.0,
            watch=((0x09C8, 1),),
            reward=((0x09C8, 1, m_max0 + 5, 1000.0),),
        ),
        label=f"{label}_m1",
    )
    wait_sn_message(session, label=f"{label}_m1_box")
    if int(session.state.max_missiles) <= m_max0:
        raise RuntimeError(f"{label}: Big Pink Missile #1 not collected: {session.state}")

    for _ in range(80):
        if session.state.samus_y >= 888 and session.state.vertical_direction == 0:
            break
        d_x = "RIGHT" if session.state.samus_x < 598 else ("LEFT" if session.state.samus_x > 604 else "")
        hold(session, 1, *((d_x,) if d_x else ()), reason=f"{label}_c37")
    if read_room_tile_type(env, 56, 36) != 0:
        place_power_bomb(session, label=f"{label}_pb", cancel_beam=True)
        unmorph(session)
        ensure_beam_ready(session, label=label)
        for _ in range(180):
            if read_room_tile_type(env, 56, 36) == 0:
                break
            hold(session, 1, reason=f"{label}_pbw")
    return play_door_leg(
        session,
        (
            BeamSpec(
                room=ROOM_BIG_PINK,
                guide=((session.state.samus_x, session.state.samus_y), (552, 895), (524, 907)),
                chords=("-", "L", "R", "A", "L+A", "L+B", "L+B+A", "L+X", "L+B+X", "D", "L+D"),
                goal="door",
                goal_x=(512, 540),
                goal_y=(864, 924),
                chunk=2,
                width=120,
                per_cell=16,
                tube=96.0,
                max_frames=160,
                max_damage=40,
            ),
        ),
        ROOM_PINK_PB,
        label=f"{label}_door",
        keep=2,
        settle_frames=300,
    )


def play_sn_pink_pb_collect_to_big_pink(session: ControllerSession) -> SuperMetroidState:
    """Pink Brinstar Power Bomb (0x9E11 -> +5 PB [max_PB -> 35] -> bottom door 0x9D19)."""
    from super_metroid.combat.enemies.scan import list_enemies
    from super_metroid.routes.controller_common import (
        ensure_beam_ready,
        ensure_morph,
        fast_select_weapon,
        is_morph,
        read_room_tile_type,
        unmorph,
        wait_ordinary_room,
    )
    from super_metroid.routes.super_norfair_rbo.opening import wait_sn_message

    ROOM_PINK_PB = 0x9E11
    label = "sn_stock_pink_pb"
    require_room(session, ROOM_PINK_PB, label)
    ensure_beam_ready(session, label=label)
    env = session.env
    pb_max0 = int(session.state.max_power_bombs)

    # 1. Clear the 2 upper Sidehoppers cleanly with Wave+Ice+Spazer.
    for f in range(360):
        ens = [e for e in list_enemies(session) if e.hp > 0 and e.y < 220]
        if not ens:
            break
        st = session.state
        tgt = max(ens, key=lambda e: e.x)
        dx = tgt.x - st.samus_x
        if abs(dx) > 130:
            hold(session, 1, "LEFT" if dx < 0 else "RIGHT", "B", *(("X",) if f % 5 == 0 else ()), reason=f"{label}_cl")
        elif (dx < 0 and not st.facing_left) or (dx > 0 and st.facing_left):
            hold(session, 1, "LEFT" if dx < 0 else "RIGHT", reason=f"{label}_tr")
        else:
            aim = ("R",) if tgt.y < st.samus_y - 22 else ()
            hold(session, 1, *aim, *(("X",) if f % 4 == 0 else ()), reason=f"{label}_sh")

    # 2. Align strictly at c8 (134..138) with zero x-velocity, break (12,8) with 1 Super DOWN, morph-drop c8!
    for _ in range(240):
        st = session.state
        if 134 <= st.samus_x <= 138 and st.velocity_x == 0 and st.momentum_x == 0 and st.vertical_direction == 0:
            break
        if st.samus_x > 138:
            hold(session, 1, "LEFT", reason=f"{label}_wl")
        elif st.samus_x < 134:
            hold(session, 1, "RIGHT", reason=f"{label}_wr")
        else:
            hold(session, 1, reason=f"{label}_wb")
    if read_room_tile_type(env, 12, 8) != 0:
        fast_select_weapon(session, 2, label=f"{label}_sel_s")
        hold(session, 10, "A", reason=f"{label}_j")
        hold(session, 3, "DOWN", reason=f"{label}_ad")
        hold(session, 2, "DOWN", "X", reason=f"{label}_dx")
        hold(session, 18, reason=f"{label}_dw")
    ensure_beam_ready(session, label=label)
    ensure_morph(session)
    for _ in range(220):
        if session.state.samus_y >= 320:
            break
        st = session.state
        d_x = ("LEFT",) if st.samus_x > 137 else (("RIGHT",) if st.samus_x < 135 else ())
        hold(session, 1, *d_x, reason=f"{label}_drop_c8")

    # 3. Grab Pink Power Bomb at (6, 23) = (104, 376) (+5 max_PB)!
    unmorph(session)
    ensure_beam_ready(session, label=label)
    for f in range(180):
        if int(session.state.max_power_bombs) > pb_max0:
            break
        st = session.state
        d_x = "LEFT" if st.samus_x > 104 else "RIGHT"
        jmp = ("A",) if (st.vertical_direction == 0 and f % 22 < 10) else ()
        hold(session, 1, d_x, *jmp, reason=f"{label}_grab")
    wait_sn_message(session, label=f"{label}_box")
    if int(session.state.max_power_bombs) <= pb_max0:
        raise RuntimeError(f"{label}: Pink PB not collected: {session.state}")

    # 4. Hop left over c6 pedestal into c3..4 (x=52..68), morph + bomb r26 c2 (0xF), crumble r27 c2, roll r28 -> c25!
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=ROOM_PINK_PB,
            guide=((st.samus_x, st.samus_y), (104, 345), (58, 392)),
            chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "L+B+A", "L+X", "L+A+X", "D", "L+D"),
            goal_x=(48, 72),
            goal_y=(376, 422),
            goal_grounded=False,
            chunk=2,
            width=140,
            per_cell=18,
            tube=120.0,
            max_frames=160,
            max_damage=40,
        ),
        label=f"{label}_to_c2",
    )
    ensure_morph(session)
    for f in range(280):
        st = session.state
        if st.samus_y >= 448:
            break
        d_x = ("LEFT",) if st.samus_x > 42 else (("RIGHT",) if st.samus_x < 38 else ())
        hold(session, 1, *d_x, *(("X",) if f % 38 == 0 and st.samus_y < 430 else ()), reason=f"{label}_b_c2")
    for _ in range(320):
        if session.state.samus_x >= 404:
            break
        hold(session, 1, "RIGHT", reason=f"{label}_r28")

    # 5. Bomb-jump up c25 (r28 -> r24) into r24 c27..29 (x>=448), unmorph, shoot & exit bottom door to 0x9D19!
    for f in range(420):
        st = session.state
        if st.samus_x >= 448:
            break
        if st.samus_y <= 398 or st.samus_x >= 418:
            hold(session, 1, "RIGHT", reason=f"{label}_r24")
        else:
            d_x = ("LEFT",) if st.samus_x > 409 else (("RIGHT",) if st.samus_x < 407 else ())
            hold(session, 1, *d_x, *(("X",) if f % 20 == 0 else ()), reason=f"{label}_bj_c25")
    unmorph(session)
    ensure_beam_ready(session, label=label)
    for f in range(180):
        if session.state.room_id == ROOM_BIG_PINK or session.state.door_transition:
            return wait_ordinary_room(session, ROOM_BIG_PINK, settle_frames=300, label=f"{label}_out")
        hold(session, 1, "RIGHT", "B", *(("X",) if f % 5 == 0 else ()), reason=f"{label}_out_run")
    raise TimeoutError(f"{label}: failed to exit 0x9E11 bottom door: {session.state}")


