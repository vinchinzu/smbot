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

    # 4. Step clear of door cap (x >= 48), shoot blue door open, and enter Warehouse E-Tank Room (0xA4B1).
    for _ in range(25):
        if session.state.samus_x >= 50:
            break
        hold(session, 1, "RIGHT", "B", reason=f"{label}_clear_cap")
    hold(session, 2, "LEFT", reason=f"{label}_face_door")
    hold(session, 2, "LEFT", "X", reason=f"{label}_open_door")
    for f in range(180):
        st = session.state
        if st.room_id == ROOM_WAREHOUSE_ETANK or st.game_state != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_WAREHOUSE_ETANK, settle_frames=240, label=label)
        if st.samus_x <= 40 and f > 30 and read_room_tile_type(env, 22, 1) == 0xC:
            hold(session, 8, "RIGHT", reason=f"{label}_reback")
            hold(session, 2, "LEFT", "X", reason=f"{label}_reshoot")
            continue
        hold(session, 1, "LEFT", "B", *(("X",) if f % 7 == 0 and st.samus_x > 46 else ()), reason=f"{label}_door")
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
