"""Reusable, restore-free, moonwalk-safe early Brinstar route controllers.

Replaces brittle early-game tape blocks on the Clean V8 chain with state-relative
RAM-driven skills (zero save-state loads, zero RAM writes, zero human/TAS tape copy):

1. ``play_green_pirates_to_main_shaft`` (rows 36..38, ``0x99BD -> 0x9AD9``):
   Green Pirates Shaft west descent -> Lower Mushrooms -> Green Brinstar Elevator.
2. ``play_dachora_to_big_pink`` (row 40, ``0x9CB3 -> 0x9D19``):
   Dachora Room corridor + bomb tunnel -> Big Pink.
3. ``play_post_charge_to_warehouse`` (rows 48..60, ``0x9E52 -> 0xA6A1``):
   GHZ -> Noob Bridge -> Red Tower (bounded Sloaters refill fallback only if low HP)
   -> Skree Boost -> Below Spazer (optional Spazer pickup, on by default) ->
   West Tunnel -> Maridia Tube -> Boyon Gate Hall -> Warehouse Entrance.
"""

from __future__ import annotations

from super_metroid.door_kinematics import DoorExitTrace
from super_metroid.ram import (
    GameplayPhase,
    SuperMetroidState,
    read_wram_u16,
)
from super_metroid.routes.controller_common import (
    CROUCH_POSES,
    beam_door_exit,
    board_elevator,
    check_alive_and_room,
    ensure_beam_ready,
    fast_select_weapon,
    hold,
    is_morph,
    moonwalk_steer,
    morph_pose_confirmed,
    read_room_tile_type,
    require_room,
    stand_fully,
    unmorph,
    wait_ordinary_room,
)
from super_metroid.routes.skills.door_exit import (
    HorizontalDoorExitConfig,
    ShortHopRule,
    dash_exit_horizontal,
)
from super_metroid.routes.rooms.room_ids import (
    ROOM_GREEN_ELEVATOR,
    ROOM_GREEN_PIRATES,
    ROOM_LOWER_MUSHROOMS,
)
from super_metroid.routes.rooms.rooms import (
    ROOM_BAT,
    ROOM_BELOW_SPAZER,
    ROOM_BIG_PINK,
    ROOM_EAST_TUNNEL,
    ROOM_GHZ,
    ROOM_GLASS,
    ROOM_NOOB,
    ROOM_RED_TOWER,
    ROOM_SPAZER,
    ROOM_WAREHOUSE,
    ROOM_WEST_TUNNEL,
)
from super_metroid.routes.rooms.tourian.entry import (
    green_pirates_fast_target_x,
    green_pirates_run_buttons,
)
from super_metroid.routes.runtime import ControllerSession

ROOM_MAIN_SHAFT = 0x9AD9
ROOM_DACHORA = 0x9CB3

_ELEV_STATUS_ADDR = 0x0E16
_MORPH_MASK = 0x0004
_BOMBS_MASK = 0x1000
_CHARGE_MASK = 0x1000
_SPAZER_MASK = 0x0004
_WALL_LATCH_POSES = frozenset({131, 132})
_PLM_GREEN_DOOR_LEFT = 0xC848  # left-facing green door cap (approached heading RIGHT)


def _require_early_gear(
    state: SuperMetroidState,
    *,
    label: str,
    need_morph_bombs: bool = True,
    need_charge: bool = False,
    min_supers: int = 0,
) -> None:
    """Fail-closed state-aware entry guard for early Brinstar controllers."""
    errs: list[str] = []
    if state.health <= 0 or state.phase is GameplayPhase.DEATH_OR_GAME_OVER:
        errs.append(f"samus not alive (E={state.health}, phase={state.phase.value})")
    if state.game_state != 8:
        errs.append(f"expected ordinary game_state=8, got {state.game_state}")
    if need_morph_bombs and (state.collected_items & (_MORPH_MASK | _BOMBS_MASK)) != (_MORPH_MASK | _BOMBS_MASK):
        errs.append(f"need Morph+Bombs (0x1004), got items=0x{state.collected_items:04X}")
    if need_charge and not (state.collected_beams & _CHARGE_MASK):
        errs.append(f"need Charge Beam (0x1000), got beams=0x{state.collected_beams:04X}")
    if min_supers and state.super_missiles < min_supers:
        errs.append(f"need Supers >= {min_supers}, got S={state.super_missiles}")
    if errs:
        raise RuntimeError(f"{label}: entry guard failed: {'; '.join(errs)}")


def open_right_green_door(
    session: ControllerSession,
    from_room: int,
    target_room: int,
    *,
    label: str,
    shoot_y: tuple[int, int] | None = None,
    timeout: int = 240,
) -> SuperMetroidState:
    """Open an east green Super door with 1 verified Super, cancel to beam, and settle."""
    if session.state.super_missiles < 1:
        raise RuntimeError(f"{label}: need >=1 Super for green door to 0x{target_room:04X}")
    if session.state.vertical_direction == 0 and (not session.state.facing_right or session.state.pose not in (1, 9, 10, 11, 12)):
        hold(session, 2, "RIGHT", reason=f"{label}_face_r")
    fast_select_weapon(session, 2, label=f"{label}_sel_s")
    s_before = session.state.super_missiles
    for _ in range(4):
        hold(session, 2, "RIGHT", "X", reason=f"{label}_fire_s")
        hold(session, 4, reason=f"{label}_wait_s")
        if session.state.super_missiles < s_before:
            break
    else:
        raise RuntimeError(f"{label}: Super did not fire at ({session.state.samus_x},{session.state.samus_y})")
    fast_select_weapon(session, 0, label=f"{label}_cancel_s")
    # Allow Super blast to pop the green cap, then run/shoot through blue shell.
    hold(session, 16, "RIGHT", "B", reason=f"{label}_push_s")
    return beam_door_exit(
        session,
        target_room,
        "RIGHT",
        label=label,
        shoot_y=shoot_y,
        timeout=timeout,
        allowed_rooms=(from_room, target_room),
    )


def _hop_east_pits(
    session: ControllerSession,
    *,
    from_room: int,
    to_room: int,
    label: str,
    takeoff_ranges: tuple[tuple[int, int], ...],
    floor_y: int,
    shoot_x: int,
    shoot_y: tuple[int, int],
    timeout: int = 420,
    trace_out: list[DoorExitTrace] | None = None,
) -> SuperMetroidState:
    """Sprint east across a room with pits via shared :func:`dash_exit_horizontal`."""
    require_room(session, from_room, label)
    cfg = HorizontalDoorExitConfig(
        direction="RIGHT",
        hop_rules=tuple(
            ShortHopRule(rng, max_hold_frames=34, label=f"pit_{i + 1}")
            for i, rng in enumerate(takeoff_ranges)
        ),
        floor_recover_y=floor_y + 12,
        recover_max_hold=34,
        shoot_x_range=(shoot_x, 4096),
        shoot_y_range=shoot_y,
        shoot_every=7,
        carry_momentum=True,
        stall_hop_frames=6,
        stall_hop_max_hold=34,
        stall_unpin_frames=42,
        timeout=timeout,
        allowed_rooms=(from_room, to_room),
    )
    return dash_exit_horizontal(session, to_room, cfg, label=label, trace_out=trace_out)


# ---------------------------------------------------------------------------
# Block 1: Green Pirates Shaft -> Lower Mushrooms -> Green Elevator -> Main Shaft
# ---------------------------------------------------------------------------


def play_green_pirates_to_mushrooms(session: ControllerSession) -> SuperMetroidState:
    """Green Pirates Shaft (0x99BD -> 0x9969): state-relative zigzag descent to west door."""
    label = "green_pirates_to_mushrooms"
    require_room(session, ROOM_GREEN_PIRATES, label)
    _require_early_gear(session.state, label=label, need_morph_bombs=False)
    ensure_beam_ready(session, label=label)

    prev_xy = (session.state.samus_x, session.state.samus_y)
    stall = 0
    for frame in range(600):
        st = check_alive_and_room(session, (ROOM_GREEN_PIRATES, ROOM_LOWER_MUSHROOMS), label=label)
        if st.room_id == ROOM_LOWER_MUSHROOMS or st.game_state != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_LOWER_MUSHROOMS, settle_frames=320, label=label)
        if st.samus_y >= 1668 and st.vertical_direction == 0 and st.samus_x <= 72:
            break
        if abs(st.samus_x - prev_xy[0]) <= 1 and abs(st.samus_y - prev_xy[1]) <= 1:
            stall += 1
        else:
            stall = 0
            prev_xy = (st.samus_x, st.samus_y)
        if stall >= 120:
            raise TimeoutError(f"{label}: stalled {stall}f at ({st.samus_x},{st.samus_y}) pose={st.pose}")

        tx = 20 if st.samus_y >= 1600 else green_pirates_fast_target_x(st.samus_y)
        btns = green_pirates_run_buttons(st, tx)
        if stall >= 18 and (stall % 20) < 8:
            btns = (*btns, "A")
        if st.samus_y >= 1650 and st.samus_x <= 150 and st.facing_left and frame % 8 == 0:
            btns = (*btns, "X")
        hold(session, 1, *btns, reason=f"{label}_desc")
    else:
        st = session.state
        raise TimeoutError(f"{label}: descent timed out at ({st.samus_x},{st.samus_y}) pose={st.pose}")

    return beam_door_exit(
        session,
        ROOM_LOWER_MUSHROOMS,
        "LEFT",
        label=label,
        shoot_y=(1632, 1690),
        allowed_rooms=(ROOM_GREEN_PIRATES, ROOM_LOWER_MUSHROOMS),
    )


def _mushroom_ahead_left(env: object, sx: int) -> bool:
    """True when an indestructible Lower Mushrooms blocker (0xE7FF) sits 30..76px left of Samus."""
    ram = env.get_ram()  # type: ignore[attr-defined]
    for slot in range(16):
        base = 0x0F78 + slot * 0x40
        eid = int(ram[base]) | (int(ram[base + 1]) << 8)
        if eid == 0xE7FF:
            ex = int(ram[base + 2]) | (int(ram[base + 3]) << 8)
            dx = sx - ex
            if 30 <= dx <= 76:
                return True
    return False


def _enemy_ahead_right(env: object, sx: int, sy: int, *, dx_range: tuple[int, int] = (14, 62), dy_max: int = 38) -> bool:
    """True when a live enemy sits just ahead to the right at roughly Samus's height."""
    ram = env.get_ram()  # type: ignore[attr-defined]
    lo, hi = dx_range
    for slot in range(16):
        base = 0x0F78 + slot * 0x40
        eid = int(ram[base]) | (int(ram[base + 1]) << 8)
        if not eid:
            continue
        hp = int(ram[base + 0x14]) | (int(ram[base + 0x15]) << 8)
        if hp == 0:
            continue
        ex = int(ram[base + 2]) | (int(ram[base + 3]) << 8)
        ey = int(ram[base + 6]) | (int(ram[base + 7]) << 8)
        if lo <= (ex - sx) <= hi and abs(ey - sy) <= dy_max:
            return True
    return False


def play_lower_mushrooms_to_elevator(
    session: ControllerSession,
    *,
    trace_out: list[DoorExitTrace] | None = None,
) -> SuperMetroidState:
    """Lower Mushrooms (0x9969 -> 0x9938): short-hop 0xE7FF blockers + carried west exit."""
    label = "lower_mushrooms_to_elevator"
    require_room(session, ROOM_LOWER_MUSHROOMS, label)
    _require_early_gear(session.state, label=label, need_morph_bombs=False)
    cfg = HorizontalDoorExitConfig(
        direction="LEFT",
        dynamic_hop_pred=lambda s, st: (
            ShortHopRule((0, 2000), release_y=124, max_hold_frames=14, label="mushroom")
            if _mushroom_ahead_left(s.env, st.samus_x)
            else None
        ),
        hop_rules=(
            ShortHopRule(
                (64, 155),
                min_y=148,
                release_y=128,
                max_hold_frames=10,
                label="door_sill",
            ),
        ),
        shoot_x_range=(20, 210),
        shoot_y_range=(96, 160),
        shoot_every=0,
        arm_pump=True,
        carry_momentum=True,
        timeout=420,
        allowed_rooms=(ROOM_LOWER_MUSHROOMS, ROOM_GREEN_ELEVATOR),
    )
    return dash_exit_horizontal(
        session, ROOM_GREEN_ELEVATOR, cfg, label=label, trace_out=trace_out
    )


def play_green_elevator_to_main_shaft(session: ControllerSession) -> SuperMetroidState:
    """Green Brinstar Elevator Room (0x9938 -> 0x9AD9): center on pad and ride down."""
    label = "green_elevator_to_main_shaft"
    require_room(session, ROOM_GREEN_ELEVATOR, label)
    _require_early_gear(session.state, label=label, need_morph_bombs=False)
    ensure_beam_ready(session, label=label)

    # Sprint quickly to pad x=128, then delegate pad trigger/ride to board_elevator.
    for _ in range(90):
        st = check_alive_and_room(session, (ROOM_GREEN_ELEVATOR, ROOM_MAIN_SHAFT), label=label)
        if st.samus_x <= 136:
            break
        hold(session, 1, *moonwalk_steer(st, 128, tol=4, dash=True), reason=f"{label}_sprint")
    return board_elevator(
        session,
        ROOM_MAIN_SHAFT,
        pad_x=128,
        direction="DOWN",
        label=label,
        timeout=520,
        settle_frames=360,
    )


def play_green_pirates_to_main_shaft(session: ControllerSession) -> SuperMetroidState:
    """Grouped skill (rows 36..38): Green Pirates Shaft -> Lower Mushrooms -> Green Elevator -> Main Shaft."""
    play_green_pirates_to_mushrooms(session)
    play_lower_mushrooms_to_elevator(session)
    return play_green_elevator_to_main_shaft(session)


# ---------------------------------------------------------------------------
# Block 1b: Dachora Room -> Big Pink (row 40, replaces static override)
# ---------------------------------------------------------------------------


def play_dachora_to_big_pink(session: ControllerSession) -> SuperMetroidState:
    """Dachora Room (0x9CB3 -> 0x9D19): east sprint, bomb c59..63 wall, cross bridge -> Big Pink."""
    label = "dachora_to_big_pink"
    require_room(session, ROOM_DACHORA, label)
    _require_early_gear(session.state, label=label, need_morph_bombs=True)
    ensure_beam_ready(session, label=label)
    env = session.env

    # 1. Sprint east on the floor to bomb wall c59..63 (x=944); slopes need no jump (avoids r7 low ceiling).
    prev_x = session.state.samus_x
    stall = 0
    for frame in range(380):
        st = check_alive_and_room(session, (ROOM_DACHORA,), label=label)
        if st.samus_x >= 926:
            break
        if st.vertical_direction == 0 and not st.facing_right:
            hold(session, 1, "RIGHT", reason=f"{label}_turn1")
            continue
        if st.vertical_direction == 0 and st.samus_x <= prev_x + 1:
            stall += 1
        else:
            stall = 0
        prev_x = st.samus_x
        jump = st.samus_x < 720 and st.vertical_direction == 0 and (st.movement_type == 21 or stall >= 8)
        shoot = frame % 6 == 0
        hold(
            session, 1, "RIGHT", "B",
            *(("A",) if jump else ()),
            *(("X",) if shoot else ()),
            reason=f"{label}_to_wall",
        )
    else:
        raise TimeoutError(f"{label}: did not reach bomb wall at ({session.state.samus_x},{session.state.samus_y})")

    # 2. Morph and bomb through c59..63 (r10..11 bomb blocks 0xF) and roll past c64..67 (x >= 1086).
    morph_pose_confirmed(session, label=f"{label}_morph")
    bomb_cd = 0
    for _ in range(650):
        st = check_alive_and_room(session, (ROOM_DACHORA,), label=label)
        if st.samus_x >= 1086:
            break
        if not is_morph(st.pose):
            morph_pose_confirmed(session, label=f"{label}_remorph")
            continue
        col_ahead = min(111, (st.samus_x + 10) // 16)
        row_cur = min(111, st.samus_y // 16)
        tile_ahead = read_room_tile_type(env, row_cur, col_ahead)
        # Only bomb genuine bomb/shot/solid blocks; c64 r11 is passable type 3.
        blocked = tile_ahead in (0x8, 0xC, 0xF)
        if blocked and bomb_cd <= 0:
            hold(session, 2, "RIGHT", "X", reason=f"{label}_bomb")
            bomb_cd = 62
        else:
            if bomb_cd > 0:
                bomb_cd -= 1
            hold(session, 1, "RIGHT", reason=f"{label}_roll")
    else:
        raise TimeoutError(f"{label}: bomb tunnel stalled at ({session.state.samus_x},{session.state.samus_y})")

    # 3. Unmorph and sprint east across the crumble bridge to Big Pink.
    stand_fully(session, label=f"{label}_unmorph")
    ensure_beam_ready(session, label=label)
    hop_left = 0
    jump_held = False
    for frame in range(360):
        st = check_alive_and_room(session, (ROOM_DACHORA, ROOM_BIG_PINK), label=label)
        if st.room_id == ROOM_BIG_PINK or st.game_state != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_BIG_PINK, settle_frames=320, label=label)
        if st.vertical_direction == 0 and not st.facing_right:
            hold(session, 1, "RIGHT", reason=f"{label}_turn2")
            jump_held = False
            continue
        if hop_left > 0:
            hop_left -= 1
            jump = True
        elif st.vertical_direction == 0 and not jump_held and (
            st.movement_type == 21
            or (st.samus_x >= 1610 and st.samus_y > 142)
        ):
            hop_left = 10
            jump = True
        else:
            jump = False
        shoot = st.samus_x >= 1520 and (frame % 7 == 0)
        hold(
            session, 1, "RIGHT", "B",
            *(("A",) if jump else ()),
            *(("X",) if shoot else ()),
            reason=f"{label}_exit",
        )
        jump_held = jump
    st = session.state
    raise TimeoutError(f"{label}: Big Pink door missed at ({st.samus_x},{st.samus_y})")


def play_dachora_to_big_pink_fast(session: ControllerSession) -> SuperMetroidState:
    """Dachora Room (``0x9CB3 -> 0x9D19``): beam sprint, rhythmic bomb wall, beam door leg.

    Replaces the slow scripted bomb-bounce clear (1,270f) with:
    1. No-damage beam sprint past the floor Zeelas to the bomb wall (~215f).
    2. Rhythmic 5-bomb wall clear (back off ~26px per fuse so blasts never lift Samus, ~335f).
    3. No-damage beam door leg across the crumble bridge into Big Pink (~385f settled).
    """
    from super_metroid.routes.rooms.wave.searched import block_addr, cap_open
    from super_metroid.routes.skills.beam import BeamSpec, play_beam, play_door_leg

    label = "dachora_fast"
    require_room(session, ROOM_DACHORA, label)
    _require_early_gear(session.state, label=label, need_morph_bombs=True)
    env = session.env
    if session.state.selected_item:
        hold(session, 1, "RIGHT", "B", "Y", reason=f"{label}_beam")

    s1_spec = BeamSpec(
        room=ROOM_DACHORA,
        guide=((39, 139), (120, 171), (360, 171), (560, 171), (600, 139), (740, 139), (780, 171), (936, 171)),
        chords=("R+B", "R+B/R+B+l", "R+B+l/R+B", "R+B+A", "R+B+X", "R+A", "R", "R+D", "D"),
        goal_x=(926, 944), goal_y=(166, 190), goal_grounded=True,
        chunk=2, width=220, per_cell=20, tube=96.0, speed_weight=8.0, max_frames=240, no_damage=True,
    )
    play_beam(session, s1_spec, label=f"{label}_s1")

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
        chords=("R+B", "R+B/R+B+l", "R+B+l/R+B", "R+B+A", "R+B+X", "R+B+X+r", "R+A", "R", "U+R+B"),
        goal="door", goal_x=(1745, 1790), goal_y=(120, 155),
        chunk=2, width=220, per_cell=20, tube=96.0, speed_weight=8.0, max_frames=220, no_damage=True,
        **cap_open(block_addr(1760, 128, 112)),
    )
    return play_door_leg(session, (s3_spec,), ROOM_BIG_PINK, label=f"{label}_s3", keep=6, settle_frames=320)


# ---------------------------------------------------------------------------
# Block 2: Post-Charge Brinstar -> Warehouse Entrance (rows 48..60, 0x9E52 -> 0xA6A1)
# ---------------------------------------------------------------------------


def _ghz_spin_exit(session: ControllerSession, label: str) -> SuperMetroidState:
    """Race jump edges from the runway, keeping the TAS's spin and door speed."""
    from super_metroid.routes.skills.beam import chord
    from super_metroid.routes.skills.tas_follow import _live, _step

    env = session.env
    start = env.em.get_state()
    energy = session.state.health
    run = tuple(chord(keys) for keys in ("R+B+X", "R+B+l", "R+B+X"))
    jumps = tuple(chord(keys) for keys in ("R+A+B", "R+A+B+X"))
    coast = chord("-")
    tas_y = 914 + 57343 / 65536
    best = None
    try:
        for elapsed in range(100):
            motion, game_state, _, hp, *_ = _live(env)
            if game_state != 8 or hp < energy or motion.x > 1942:
                break
            if (motion.x >= 1894 and motion.vdir == 0
                    and (motion.vx, motion.momentum) == (2, 2.75)):
                launch = env.em.get_state()
                for frames in range(3, 26):
                    for jump in jumps:
                        for index in range(frames + 48):
                            _step(env, jump if index < frames else coast)
                            exit_motion, phase, _, hp, *_ = _live(env)
                            if hp < energy or phase != 8:
                                break
                        if (phase == 9 and hp == energy and exit_motion.pose == 25
                                and exit_motion.vdir == 2
                                and (exit_motion.vx, exit_motion.momentum) == (2, 1.375)):
                            length = index + 1
                            rank = (abs(exit_motion.y - tas_y), elapsed + length)
                            if best is None or rank < best[0]:
                                best = (rank, elapsed, frames, length, jump)
                        env.em.set_state(launch)
            _step(env, run[elapsed % len(run)])
    finally:
        env.em.set_state(start)
        env.data.update_ram()
    if best is None:
        raise TimeoutError(f"{label}: no damage-free spin exit at 3.375 px/frame")

    _, elapsed, jump_frames, length, jump = best
    for index in range(elapsed):
        session.step(run[index % len(run)], f"{label}_run")
    for index in range(length):
        session.step(jump if index < jump_frames else coast, f"{label}_spin_exit")
    state = wait_ordinary_room(session, ROOM_NOOB, settle_frames=320, label=label)
    if (state.pose, state.velocity_x, state.velocity_x_sub, state.momentum_x, state.momentum_x_sub) != (
        25, 2, 0, 1, 0x6000,
    ):
        raise RuntimeError(f"{label}: lost the TAS spin or horizontal speed through the door")
    return state


_GHZ_GATE_SWITCH = 0x137C8
_GHZ_GATE_BODY = 0x139CA
_GHZ_EAST_CAP = 0x136FE


def play_ghz_to_noob_v5(session: ControllerSession) -> SuperMetroidState:
    """Green Hill Zone (0x9E52 -> 0x9FBA): 3-hop TAS slope + 2-leg gate/door Finish.

    Cancels selected item to Beam in 1 running frame so zero Supers are spent,
    tracks the sanitized Sniq any% slope to the pillar, opens the blue gate, and
    sprints into Noob Bridge. Falls back to :func:`play_ghz_to_noob_clean`.
    """
    from super_metroid.paths import TAS_SLICE_DIR
    from super_metroid.routes.skills.beam import BeamSpec
    from super_metroid.routes.skills.tas_follow import (
        LEGAL_TRACK_CHORDS,
        Finish,
        Follow,
        TasRoom,
        play_tas_room,
    )

    label = "ghz_to_noob_v5"
    require_room(session, ROOM_GHZ, label)
    _require_early_gear(session.state, label=label, need_morph_bombs=True)
    if int(session.state.selected_item) != 0:
        hold(session, 1, "RIGHT", "B", "Y", reason=f"{label}_cancel_beam")

    slice_path = TAS_SLICE_DIR / "prkd_auto" / "r039_9E52_9FBA.json"
    if slice_path.exists():
        ref = TasRoom.load_file(slice_path).sanitized()
        leg_gate = BeamSpec(
            room=ROOM_GHZ,
            guide=((1405, 810), (1468, 868), (1545, 939), (1605, 939)),
            chords=(
                "R+B", "R+B+A", "R+B+X", "R+B+r+X", "R+r+X", "r+X", "R+B+l+X",
                "R+X", "X", "R+A", "A", "R", "L", "-",
            ),
            goal="region",
            goal_x=(1440, 1660),
            goal_y=(850, 950),
            goal_words=((_GHZ_GATE_BODY, 0x1000, 0),),
            chunk=2,
            width=280,
            per_cell=24,
            tube=120.0,
            speed_weight=4.0,
            energy_weight=2.0,
            max_frames=160,
            max_damage=20,
            watch=((_GHZ_GATE_SWITCH, 0x1000), (_GHZ_GATE_BODY, 0x1000), (0x0B64, 8), (0x0B66, 8), (0x05B6, 6)),
            reward=(
                (_GHZ_GATE_SWITCH, 0x1000, 0, 120.0),
                (_GHZ_GATE_BODY, 0x1000, 0, 350.0),
            ),
        )
        leg_door = BeamSpec(
            room=ROOM_GHZ,
            guide=((1500, 939), (1650, 939), (1815, 939), (1955, 896), (2032, 912)),
            chords=(
                "R+B", "R+B/R+B+l", "R+B+l/R+B", "R+B+A", "R+B+X", "R+B+A+X",
                "U+R+B", "U", "R+X", "R+A", "A", "R", "-",
            ),
            goal="door",
            goal_x=(2010, 2048),
            goal_y=(880, 940),
            chunk=2,
            width=260,
            per_cell=26,
            tube=128.0,
            speed_weight=10.0,
            energy_weight=35.0,
            max_frames=170,
            extra_frames=8,
            max_damage=20,
            watch=((_GHZ_EAST_CAP, 0x1000), (0x0B64, 8), (0x18A8, 8)),
            reward=(
                (_GHZ_EAST_CAP, 0x1000, 8, 60.0),
                (_GHZ_EAST_CAP, 0x1000, 0, 140.0),
            ),
        )
        try:
            play_tas_room(
                session,
                ref,
                (
                    Follow(goal=105, max_frames=165, width=140, per_cell=18, near=40.0, chords=LEGAL_TRACK_CHORDS, retries=((56.0, 220, 24),)),
                    Follow(goal=220, max_frames=165, width=140, per_cell=18, near=44.0, chords=LEGAL_TRACK_CHORDS, retries=((64.0, 220, 24),)),
                    Follow(goal=340, max_frames=165, width=140, per_cell=18, near=44.0, chords=LEGAL_TRACK_CHORDS, retries=((64.0, 220, 24),)),
                    Follow(goal=415, max_frames=120, width=140, per_cell=18, near=48.0, chords=LEGAL_TRACK_CHORDS, retries=((68.0, 220, 24),)),
                    Finish((leg_door,), seeds=3, kept=4),
                ),
                dest=ROOM_NOOB,
                label=label,
                gap_weight=2.0,
                door_limit=16,
            )
            return session.state
        except TimeoutError as exc:
            print(f"[{label}] TAS gate-skip failed: {exc}; trying 2-leg Finish", flush=True)
        try:
            play_tas_room(
                session,
                ref,
                (
                    Follow(goal=105, max_frames=165, width=140, per_cell=18, near=40.0, chords=LEGAL_TRACK_CHORDS, retries=((56.0, 220, 24),)),
                    Follow(goal=220, max_frames=165, width=140, per_cell=18, near=44.0, chords=LEGAL_TRACK_CHORDS, retries=((64.0, 220, 24),)),
                    Follow(goal=340, max_frames=165, width=140, per_cell=18, near=44.0, chords=LEGAL_TRACK_CHORDS, retries=((64.0, 220, 24),)),
                    Finish((leg_gate, leg_door), seeds=3, kept=4),
                ),
                dest=ROOM_NOOB,
                label=label,
                gap_weight=2.0,
                door_limit=16,
            )
            return session.state
        except TimeoutError as exc:
            print(f"[{label}] TAS+Finish failed: {exc}; falling back to play_ghz_to_noob_clean", flush=True)
    return play_ghz_to_noob_clean(session, tas_exit=True)


def play_ghz_to_noob_zeni_clean(session: ControllerSession) -> SuperMetroidState:
    """Green Hill Zone (0x9E52 -> 0x9FBA): Zeni-style low-damage Geega-drop crossing (~785f, +E/+M).

    Opt-in economy alternative to :func:`play_ghz_to_noob_v5` (680f, -40 HP): runs down the
    diagonal shooting Geegas with diagonal/horizontal beam shots (rewarding +E/+M drops and
    capping slope damage at <=10 HP), then opens the blue gate and sprints into Noob Bridge.
    """
    from super_metroid.routes.skills.beam import BeamSpec, play_beam, play_door_leg

    label = "ghz_to_noob_zeni_clean"
    require_room(session, ROOM_GHZ, label)
    _require_early_gear(session.state, label=label, need_morph_bombs=True)
    if int(session.state.selected_item) != 0:
        hold(session, 1, "RIGHT", "B", "Y", reason=f"{label}_cancel_beam")

    st0 = session.state
    e0, m0 = int(st0.health), int(st0.missiles)
    slope1 = BeamSpec(
        room=ROOM_GHZ,
        guide=((st0.samus_x, st0.samus_y), (220, 290), (420, 400), (620, 480), (760, 560)),
        chords=("R+B", "R+B+X", "R+B+l+X", "R+B+A", "R+B+A+X", "R+B/R+B+l", "R+X", "R", "A", "-"),
        goal="region",
        goal_x=(720, 820),
        goal_y=(480, 620),
        chunk=2,
        width=220,
        per_cell=24,
        tube=120.0,
        speed_weight=10.0,
        energy_weight=12.0,
        max_frames=260,
        max_damage=10,
        watch=((0x09C6, 1), (0x09C2, 10), (0x18A8, 8)),
        reward=(
            (0x09C6, 1, m0 + 2, 80.0),
            (0x09C2, 10, (e0 + 10) // 10, 40.0),
        ),
    )
    try:
        st1 = play_beam(session, slope1, label=f"{label}_slope1")
        m1 = int(st1.missiles)
        slope2 = BeamSpec(
            room=ROOM_GHZ,
            guide=((st1.samus_x, st1.samus_y), (920, 650), (1120, 740), (1320, 810), (1440, 868)),
            chords=("R+B", "R+B+X", "R+B+l+X", "R+B+A", "R+B+A+X", "R+B/R+B+l", "R+X", "R", "A", "-"),
            goal="region",
            goal_x=(1380, 1480),
            goal_y=(780, 945),
            chunk=2,
            width=220,
            per_cell=24,
            tube=130.0,
            speed_weight=10.0,
            energy_weight=12.0,
            max_frames=280,
            max_damage=10,
            watch=((0x09C6, 1), (0x09C2, 10), (0x18A8, 8)),
            reward=((0x09C6, 1, m1 + 2, 80.0),),
        )
        st2 = play_beam(session, slope2, label=f"{label}_slope2")
        leg_gate = BeamSpec(
            room=ROOM_GHZ,
            guide=((st2.samus_x, st2.samus_y), (1468, 868), (1545, 939), (1605, 939)),
            chords=(
                "R+B", "R+B+A", "R+B+X", "R+B+r+X", "R+r+X", "r+X", "R+B+l+X",
                "R+X", "X", "R+A", "A", "R", "L", "-",
            ),
            goal="region",
            goal_x=(1440, 1660),
            goal_y=(850, 950),
            goal_words=((_GHZ_GATE_BODY, 0x1000, 0),),
            chunk=2,
            width=240,
            per_cell=24,
            tube=120.0,
            speed_weight=4.0,
            energy_weight=10.0,
            max_frames=160,
            max_damage=10,
            watch=((_GHZ_GATE_SWITCH, 0x1000), (_GHZ_GATE_BODY, 0x1000), (0x0B64, 8), (0x0B66, 8), (0x05B6, 6)),
            reward=(
                (_GHZ_GATE_SWITCH, 0x1000, 0, 120.0),
                (_GHZ_GATE_BODY, 0x1000, 0, 350.0),
            ),
        )
        st3 = play_beam(session, leg_gate, label=f"{label}_gate")
        leg_door = BeamSpec(
            room=ROOM_GHZ,
            guide=((st3.samus_x, st3.samus_y), (1650, 939), (1815, 939), (1955, 896), (2032, 912)),
            chords=(
                "R+B", "R+B/R+B+l", "R+B+l/R+B", "R+B+A", "R+B+X", "R+B+A+X",
                "U+R+B", "U", "R+X", "R+A", "A", "R", "-",
            ),
            goal="door",
            goal_x=(2010, 2048),
            goal_y=(880, 940),
            chunk=2,
            width=220,
            per_cell=24,
            tube=128.0,
            speed_weight=10.0,
            energy_weight=35.0,
            max_frames=170,
            extra_frames=8,
            max_damage=10,
            watch=((_GHZ_EAST_CAP, 0x1000), (0x0B64, 8), (0x18A8, 8)),
            reward=(
                (_GHZ_EAST_CAP, 0x1000, 8, 60.0),
                (_GHZ_EAST_CAP, 0x1000, 0, 140.0),
            ),
        )
        return play_door_leg(session, (leg_door,), ROOM_NOOB, label=f"{label}_door", keep=4, settle_frames=320)
    except TimeoutError as exc:
        print(f"[{label}] beam fallback: {exc}", flush=True)
        return play_ghz_to_noob_clean(session, tas_exit=True)


def play_ghz_to_noob_clean(
    session: ControllerSession, *, tas_exit: bool = False,
) -> SuperMetroidState:
    """Green Hill Zone (0x9E52 -> 0x9FBA): moonwalk-safe descent, live gate check, east exit."""
    label = "ghz_to_noob_clean"
    require_room(session, ROOM_GHZ, label)
    _require_early_gear(session.state, label=label, need_morph_bombs=True)
    ensure_beam_ready(session, label=label)
    env = session.env

    # 1. Descend diagonal room to bottom pillar face (c91..92, x~1448, y=939).
    prev_xy = (session.state.samus_x, session.state.samus_y)
    stall = 0
    hop_left = 0
    jump_held = False
    for frame in range(900):
        st = check_alive_and_room(session, (ROOM_GHZ, ROOM_NOOB), label=label)
        if st.room_id == ROOM_NOOB or st.game_state != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_NOOB, settle_frames=320, label=label)
        if st.samus_x >= 1420 and st.samus_y >= 920 and st.vertical_direction == 0:
            break
        if st.vertical_direction == 0 and not st.facing_right:
            hold(session, 1, "RIGHT", reason=f"{label}_turn")
            jump_held = False
            continue
        if abs(st.samus_x - prev_xy[0]) <= 1 and abs(st.samus_y - prev_xy[1]) <= 1:
            stall += 1
        else:
            stall = 0
            prev_xy = (st.samus_x, st.samus_y)
        if hop_left > 0:
            hop_left -= 1
            jump = True
        elif st.vertical_direction == 0 and not jump_held and (
            st.movement_type == 21 or stall >= 8
        ):
            hop_left = 18
            jump = True
            stall = 0
        else:
            jump = False
        shoot = frame % 7 == 0
        hold(
            session, 1, "RIGHT", "B",
            *(("A",) if jump else ()),
            *(("X",) if shoot else ()),
            reason=f"{label}_desc",
        )
        jump_held = jump
    else:
        raise TimeoutError(f"{label}: did not reach bottom pillar at ({session.state.samus_x},{session.state.samus_y})")

    # 2. Vault over the 5-tile pillar (c91..92, top r55 y=880) onto the gate floor (x~1545..1565, y=939).
    for _ in range(6):
        st = check_alive_and_room(session, (ROOM_GHZ,), label=label)
        if st.samus_x >= 1500:
            break
        if tas_exit and st.samus_x >= 1456 and st.samus_y <= 875:
            # The first vault already reached the pillar top. Keep moving
            # off its east edge instead of backing up for a second vault.
            for _ in range(32):
                st = hold(session, 1, "RIGHT", "B", reason=f"{label}_pillar_runoff")
                if st.samus_x >= 1505:
                    break
            if st.samus_x >= 1505:
                break
        for _ in range(18):
            st = session.state
            if st.samus_x <= 1432:
                break
            hold(session, 1, *moonwalk_steer(st, 1428, tol=2, dash=False), reason=f"{label}_pillar_back")
        if not session.state.facing_right and session.state.vertical_direction == 0:
            hold(session, 1, "RIGHT", reason=f"{label}_pillar_face")
        for f in range(44):
            st = check_alive_and_room(session, (ROOM_GHZ,), label=label)
            if st.samus_x >= 1505:
                break
            if f < 20 and st.samus_y > 856:
                hold(session, 1, "A", reason=f"{label}_pillar_up")
            else:
                hold(session, 1, "RIGHT", "B", "A", reason=f"{label}_pillar_over")
        for _ in range(24):
            if session.state.samus_x >= 1505 and session.state.vertical_direction == 0:
                break
            hold(session, 1, "RIGHT", reason=f"{label}_pillar_land")
    if session.state.samus_x < 1500:
        raise TimeoutError(f"{label}: failed to clear pillar at ({session.state.samus_x},{session.state.samus_y})")

    # 3. Stand at x=1545..1562, shoot UP-RIGHT (R+X) at gate switch (r55 c99), and sprint through once (57,100) opens!
    if read_room_tile_type(env, 57, 100) != 0:
        for _ in range(60):
            st = check_alive_and_room(session, (ROOM_GHZ,), label=label)
            if 1542 <= st.samus_x <= 1564 and st.vertical_direction == 0:
                break
            hold(session, 1, *moonwalk_steer(st, 1555, tol=5, dash=False), reason=f"{label}_gate_pos")
        if not session.state.facing_right and session.state.vertical_direction == 0:
            hold(session, 1, "RIGHT", reason=f"{label}_gate_face")
        for f in range(120):
            st = check_alive_and_room(session, (ROOM_GHZ,), label=label)
            if read_room_tile_type(env, 57, 100) == 0:
                break
            # If a Sidehopper closes right in front of Samus at the gate, blast horizontally first.
            if _enemy_ahead_right(env, st.samus_x, st.samus_y, dx_range=(0, 56), dy_max=40):
                hold(session, 1, *(("X",) if f % 6 == 0 else ()), reason=f"{label}_gate_defend")
            elif f % 10 in (2, 3):
                hold(session, 1, "R", "X", reason=f"{label}_gate_shot")
            else:
                hold(session, 1, "R", reason=f"{label}_gate_aim")
        if read_room_tile_type(env, 57, 100) != 0:
            raise RuntimeError(f"{label}: blue gate (57,100) still closed after R-angle shots at ({session.state.samus_x},{session.state.samus_y})")

    # Sprint through the open gate (c100, x=1600), hop the 2-tile door step at c123 (x=1968), and enter Noob Bridge.
    hop_left = 0
    jump_held = False
    for frame in range(340):
        st = check_alive_and_room(session, (ROOM_GHZ, ROOM_NOOB), label=label)
        if st.room_id == ROOM_NOOB or st.game_state != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_NOOB, settle_frames=320, label=label)
        if tas_exit and st.samus_x >= 1700 and st.samus_y >= 936 and st.vertical_direction == 0:
            return _ghz_spin_exit(session, label)
        if st.vertical_direction == 0 and not st.facing_right:
            hold(session, 1, "RIGHT", reason=f"{label}_exit_turn")
            jump_held = False
            continue
        if hop_left > 0:
            hop_left -= 1
            jump = True
        elif st.vertical_direction == 0 and not jump_held and (
            (st.samus_x >= 1910 and st.samus_y > 912) or st.movement_type == 21
        ):
            hop_left = 16
            jump = True
        else:
            jump = False
        shoot = st.samus_x >= 1590 and (frame % 4 == 0)
        hold(
            session, 1, "RIGHT", "B",
            *(("A",) if jump else ()),
            *(("X",) if shoot else ()),
            reason=f"{label}_exit",
        )
        jump_held = jump
    raise TimeoutError(f"{label}: missed door to 0x9FBA at ({session.state.samus_x},{session.state.samus_y})")


def play_noob_to_red_tower_clean(session: ControllerSession) -> SuperMetroidState:
    """Noob Bridge (0x9FBA -> 0xA253): jump onto upper crumble bridge, dash east, 1-Super door."""
    label = "noob_to_red_tower_clean"
    require_room(session, ROOM_NOOB, label)
    _require_early_gear(session.state, label=label, need_morph_bombs=False, min_supers=1)
    ensure_beam_ready(session, label=label)

    # 1. Climb onto upper bridge (r6 c16..28, y=75) before x=256 and dash across crumble bridge (c29..63 -> x>=1160).
    for attempt in range(5):
        st = check_alive_and_room(session, (ROOM_NOOB,), label=label)
        if st.samus_x >= 1150:
            break
        # Position at x=215..238 below c16 ledge (x=256), hopping cleanly over any floor enemy at x~189.
        env = session.env
        hop_pos = 0
        jh_pos = False
        for _ in range(110):
            st = check_alive_and_room(session, (ROOM_NOOB,), label=label)
            if 212 <= st.samus_x <= 240 and st.vertical_direction == 0:
                break
            btns = moonwalk_steer(st, 228, tol=6, dash=abs(228 - st.samus_x) > 36)
            if hop_pos > 0:
                hop_pos -= 1
                jp = True
            elif (
                st.vertical_direction == 0
                and not jh_pos
                and "RIGHT" in btns
                and _enemy_ahead_right(env, st.samus_x, st.samus_y, dx_range=(20, 56), dy_max=30)
            ):
                hop_pos = 16
                jp = True
            else:
                jp = False
            hold(session, 1, *btns, *(("A",) if jp else ()), reason=f"{label}_pos")
            jh_pos = jp
        # Pure vertical jump reaches y<=71 (above r6 y=96); drift RIGHT onto c16 ledge once high enough.
        for f in range(52):
            st = check_alive_and_room(session, (ROOM_NOOB,), label=label)
            if st.samus_x >= 264 and st.samus_y <= 80:
                break
            if st.samus_y <= 82 or f >= 20:
                hold(session, 1, "RIGHT", "B", "A", reason=f"{label}_bridge_mount")
            else:
                hold(session, 1, "A", reason=f"{label}_bridge_up")
        # Dash continuously right across solid + crumble bridge (never stop on B tiles!).
        for _ in range(220):
            st = check_alive_and_room(session, (ROOM_NOOB,), label=label)
            if st.samus_x >= 1155:
                break
            if st.samus_y >= 150 and st.samus_x < 1100:
                # Fell below bridge — retry from x=228.
                break
            hold(session, 1, "RIGHT", "B", reason=f"{label}_bridge_dash")
    if session.state.samus_x < 1150:
        raise TimeoutError(f"{label}: failed upper bridge at ({session.state.samus_x},{session.state.samus_y})")

    # 2. Sprint right across lower exit room, hop onto c92..93 sill (y=139), open green door with 1 Super.
    hop_left = 0
    jump_held = False
    for frame in range(260):
        st = check_alive_and_room(session, (ROOM_NOOB, ROOM_RED_TOWER), label=label)
        if st.room_id == ROOM_RED_TOWER:
            return wait_ordinary_room(session, ROOM_RED_TOWER, settle_frames=320, label=label)
        if st.samus_x >= 1455 and st.samus_y <= 145 and st.vertical_direction == 0:
            break
        if st.vertical_direction == 0 and not st.facing_right:
            hold(session, 1, "RIGHT", reason=f"{label}_turn_door")
            jump_held = False
            continue
        if hop_left > 0:
            hop_left -= 1
            jump = True
        elif st.vertical_direction == 0 and not jump_held and (
            (st.samus_x >= 1410 and st.samus_y > 144)
            or (1260 <= st.samus_x <= 1390 and st.samus_y > 155)
            or _enemy_ahead_right(session.env, st.samus_x, st.samus_y, dx_range=(22, 60), dy_max=34)
            or st.movement_type == 21
        ):
            hop_left = 18
            jump = True
        else:
            jump = False
        shoot = st.samus_x >= 1180 and (frame % 7 == 0)
        hold(
            session, 1, "RIGHT", "B",
            *(("A",) if jump else ()),
            *(("X",) if shoot else ()),
            reason=f"{label}_to_door",
        )
        jump_held = jump
    else:
        raise TimeoutError(f"{label}: missed green door sill at ({session.state.samus_x},{session.state.samus_y})")

    return open_right_green_door(
        session, ROOM_NOOB, ROOM_RED_TOWER, label=label, shoot_y=(100, 154)
    )


def play_red_tower_to_skree_clean(
    session: ControllerSession,
    *,
    allow_sloaters_refill: bool = True,
    refill_below_hp: int = 90,
) -> SuperMetroidState:
    """Red Tower (0xA253 -> 0xA3DD): fast zigzag descent + bomb mid-floor + optional low-HP refill."""
    label = "red_tower_to_skree_clean"
    require_room(session, ROOM_RED_TOWER, label)
    _require_early_gear(session.state, label=label, need_morph_bombs=True)
    ensure_beam_ready(session, label=label)
    env = session.env

    # 1. Zigzag down upper shaft (r74 gap c12..14, r88 gap c2..6, r95 chimney c7..8 -> y=1611).
    for _ in range(420):
        st = check_alive_and_room(session, (ROOM_RED_TOWER,), label=label)
        if st.samus_y >= 1605 and st.vertical_direction == 0:
            break
        if st.samus_y < 1210:
            tx = 212
        elif st.samus_y < 1440:
            tx = 72
        elif st.samus_y < 1570:
            tx = 128
        else:
            tx = 152
        hold(session, 1, *moonwalk_steer(st, tx, tol=4, dash=True), reason=f"{label}_upper")
    else:
        raise TimeoutError(f"{label}: upper descent stalled at ({session.state.samus_x},{session.state.samus_y})")

    # 2. Align over r102..105 c9..10 shot blocks (x=152), morph and bomb straight through to y>=1710.
    for _ in range(90):
        st = check_alive_and_room(session, (ROOM_RED_TOWER,), label=label)
        if 148 <= st.samus_x <= 156 and st.vertical_direction == 0:
            break
        hold(session, 1, *moonwalk_steer(st, 152, tol=3, dash=False), reason=f"{label}_floor_align")
    morph_pose_confirmed(session, label=f"{label}_morph")
    bomb_cd = 0
    for _ in range(420):
        st = check_alive_and_room(session, (ROOM_RED_TOWER,), label=label)
        if st.samus_y >= 1705:
            break
        if not is_morph(st.pose):
            morph_pose_confirmed(session, label=f"{label}_remorph")
            continue
        if st.samus_x < 148:
            hold(session, 1, "RIGHT", reason=f"{label}_b_r")
        elif st.samus_x > 158:
            hold(session, 1, "LEFT", reason=f"{label}_b_l")
        elif bomb_cd <= 0 and st.vertical_direction == 0:
            hold(session, 2, "X", reason=f"{label}_bomb")
            bomb_cd = 62
        else:
            if bomb_cd > 0:
                bomb_cd -= 1
            hold(session, 1, reason=f"{label}_b_wait")
    else:
        raise TimeoutError(f"{label}: mid-floor bomb drop stalled at ({session.state.samus_x},{session.state.samus_y})")

    # 3. Drop through r111 c5..6 (x=96) and r119 c8..10 (x=144) to bottom floor (r154, y=2443),
    # actively steering away from Rippers (0xD47F) during the lower free-fall.
    for _ in range(360):
        st = check_alive_and_room(session, (ROOM_RED_TOWER,), label=label)
        if st.samus_y >= 2425 and st.vertical_direction == 0:
            break
        if st.samus_y < 1800:
            btn = ("LEFT",) if st.samus_x > 99 else (("RIGHT",) if st.samus_x < 93 else ())
            hold(session, 1, *btn, reason=f"{label}_r111")
        elif st.samus_y < 1930:
            btn = ("RIGHT",) if st.samus_x < 141 else (("LEFT",) if st.samus_x > 147 else ())
            hold(session, 1, *btn, reason=f"{label}_r119")
        else:
            # Check for any Ripper within 96px below Samus and dodge horizontally.
            ram = env.get_ram()
            dodge: tuple[str, ...] = ()
            for slot in range(16):
                base = 0x0F78 + slot * 0x40
                eid = int(ram[base]) | (int(ram[base + 1]) << 8)
                if eid == 0xD47F:
                    ex = int(ram[base + 2]) | (int(ram[base + 3]) << 8)
                    ey = int(ram[base + 6]) | (int(ram[base + 7]) << 8)
                    if -16 <= (ey - st.samus_y) <= 96 and abs(ex - st.samus_x) <= 44:
                        dodge = ("RIGHT",) if (ex <= st.samus_x and st.samus_x < 200) or st.samus_x <= 52 else ("LEFT",)
                        break
            hold(session, 1, *dodge, reason=f"{label}_fall")
    else:
        raise TimeoutError(f"{label}: bottom drop stalled at ({session.state.samus_x},{session.state.samus_y})")

    unmorph(session)
    ensure_beam_ready(session, label=label)

    # 4. Bounded fallback: only visit Sloaters Energy Recharge (0xA618) if HP is dangerously low.
    if allow_sloaters_refill and session.state.health < refill_below_hp and session.state.super_missiles >= 3:
        from super_metroid.routes.rooms.red_tower.red_stack import _play_sloaters_refill

        if session.state.facing_right:
            hold(session, 1, "LEFT", reason=f"{label}_refill_face_l")
        _play_sloaters_refill(session)
        ensure_beam_ready(session, label=f"{label}_post_refill")

    # 5. Exit east blue door into Skree Boost Room (0xA3DD).
    return beam_door_exit(
        session,
        ROOM_BAT,
        "RIGHT",
        label=label,
        shoot_y=(2400, 2460),
        allowed_rooms=(ROOM_RED_TOWER, ROOM_BAT),
    )


def play_skree_to_below_spazer_clean(session: ControllerSession) -> SuperMetroidState:
    """Skree Boost Room (0xA3DD -> 0xA408): clean multi-platform east crossing into Below Spazer."""
    return _hop_east_pits(
        session,
        from_room=ROOM_BAT,
        to_room=ROOM_BELOW_SPAZER,
        label="skree_to_below_spazer_clean",
        takeoff_ranges=((94, 112), (266, 288), (350, 368)),
        floor_y=156,
        shoot_x=380,
        shoot_y=(96, 160),
    )


def play_below_spazer_to_west_clean(
    session: ControllerSession,
    *,
    collect_spazer: bool = True,
    search_pits: bool = False,
) -> SuperMetroidState:
    """Below Spazer (0xA408 -> 0xCF54): optional Spazer Beam pickup (reuses mainline detour) or floor skip."""
    label = "below_spazer_to_west_clean" if collect_spazer else "below_spazer_skip_spazer"
    require_room(session, ROOM_BELOW_SPAZER, label)
    _require_early_gear(
        session.state,
        label=label,
        need_morph_bombs=collect_spazer,
        min_supers=1 if (collect_spazer and not (session.state.collected_beams & _SPAZER_MASK)) else 0,
    )
    ensure_beam_ready(session, label=label)
    # Settle cleanly onto the left sill (x<=46, grounded) so downstream climb/floor helpers start uniformly.
    for _ in range(36):
        st = check_alive_and_room(session, (ROOM_BELOW_SPAZER,), label=f"{label}_settle")
        if st.vertical_direction == 0 and st.samus_y >= 390 and st.samus_x <= 48:
            break
        hold(session, 1, *(("LEFT",) if st.samus_x > 42 else ()), reason=f"{label}_settle")

    if collect_spazer and not (session.state.collected_beams & _SPAZER_MASK):
        from super_metroid.routes.rooms.spazer.detour import play_spazer_detour

        return play_spazer_detour(session)

    from super_metroid.routes.rooms.red_tower.below_spazer_west import (
        play_below_spazer_east_search,
        play_below_spazer_floor_to_west,
        play_below_spazer_pits_to_west,
    )

    if not collect_spazer:
        if search_pits:
            return play_below_spazer_east_search(session)
        return play_below_spazer_pits_to_west(session)
    return play_below_spazer_floor_to_west(session)


def play_west_tunnels_to_warehouse(session: ControllerSession) -> SuperMetroidState:
    """West Tunnel -> Maridia Tube -> Boyon Gate Hall -> Warehouse Entrance (0xCF54 -> 0xA6A1)."""
    from super_metroid.routes.rooms.red_tower.red_stack import play_east_to_warehouse

    beam_door_exit(
        session,
        ROOM_GLASS,
        "RIGHT",
        label="west_to_glass_clean",
        shoot_y=(96, 160),
        allowed_rooms=(ROOM_WEST_TUNNEL, ROOM_GLASS),
    )
    beam_door_exit(
        session,
        ROOM_EAST_TUNNEL,
        "RIGHT",
        label="glass_to_east_clean",
        shoot_y=(96, 160),
        allowed_rooms=(ROOM_GLASS, ROOM_EAST_TUNNEL),
    )
    return play_east_to_warehouse(session)


def play_post_charge_to_warehouse(
    session: ControllerSession,
    *,
    collect_spazer: bool = True,
    allow_sloaters_refill: bool = True,
    refill_below_hp: int = 90,
    search_pits: bool = False,
) -> SuperMetroidState:
    """Grouped skill (rows 48..60): GHZ -> Noob -> Red Tower -> Skree -> Below Spazer -> Warehouse.

    Default keeps Spazer Beam (``collect_spazer=True``) and skips the Sloaters Energy
    Refill detour when healthy (``E >= refill_below_hp``), with automatic bounded refill
    fallback if HP enters Red Tower bottom below ``refill_below_hp``.
    """
    play_ghz_to_noob_clean(session)
    play_noob_to_red_tower_clean(session)
    play_red_tower_to_skree_clean(
        session,
        allow_sloaters_refill=allow_sloaters_refill,
        refill_below_hp=refill_below_hp,
    )
    play_skree_to_below_spazer_clean(session)
    play_below_spazer_to_west_clean(session, collect_spazer=collect_spazer, search_pits=search_pits)
    return play_west_tunnels_to_warehouse(session)


def play_post_charge_to_warehouse_no_spazer(session: ControllerSession) -> SuperMetroidState:
    """Opt-in WIP variant of ``play_post_charge_to_warehouse`` skipping Spazer Beam."""
    return play_post_charge_to_warehouse(session, collect_spazer=False)


def play_post_charge_to_warehouse_searched_pits(session: ControllerSession) -> SuperMetroidState:
    """No-Spazer crossing with the flooded floor searched from the live leave.

    The fixed pit hops depend on where the enemies are on that frame, so any
    upstream gain can knock Samus off; the beam leg replans around them.
    """
    return play_post_charge_to_warehouse(session, collect_spazer=False, search_pits=True)


__all__ = [
    "ROOM_DACHORA",
    "ROOM_MAIN_SHAFT",
    "open_right_green_door",
    "play_below_spazer_to_west_clean",
    "play_dachora_to_big_pink",
    "play_dachora_to_big_pink_fast",
    "play_ghz_to_noob_clean",
    "play_ghz_to_noob_zeni_clean",
    "play_green_elevator_to_main_shaft",
    "play_green_pirates_to_main_shaft",
    "play_green_pirates_to_mushrooms",
    "play_lower_mushrooms_to_elevator",
    "play_noob_to_red_tower_clean",
    "play_post_charge_to_warehouse",
    "play_post_charge_to_warehouse_no_spazer",
    "play_post_charge_to_warehouse_searched_pits",
    "play_red_tower_to_skree_clean",
    "play_skree_to_below_spazer_clean",
    "play_west_tunnels_to_warehouse",
]
