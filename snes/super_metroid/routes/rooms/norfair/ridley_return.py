"""Restore-free reactive post-Ridley return controllers (Lower & Upper Norfair).

Covers scoped V8 return from Ridley Tank Room (0xB698, r272) through Business
Center elevator (0xA7DE -> 0xA6A1, r290), replacing static overrides and human
tape slices with state-triggered Space Jump, Screw Attack, Speed Booster, and
Bank $7F tile-checked navigation.
"""

from __future__ import annotations

from super_metroid.ram import (
    BOMBS_MASK,
    MORPH_BALL_MASK,
    GameplayPhase,
    SuperMetroidState,
)
from super_metroid.routes.controller_common import (
    CROUCH_POSES,
    ITEM_SPACE_JUMP,
    ITEM_SPEED_BOOSTER,
    beam_door_exit,
    board_elevator,
    check_alive_and_room,
    ensure_beam_ready,
    fast_select_weapon,
    fly_gates,
    hold,
    is_morph,
    moonwalk_steer,
    morph_pose_confirmed,
    place_power_bomb,
    read_room_tile_type,
    require_room,
    run_corridor_to_door,
    stand_fully,
    wait_ordinary_room,
)
from super_metroid.routes.rooms.room_ids import (
    ROOM_BUBBLE,
    ROOM_BUSINESS,
    ROOM_FROG_SAVE,
    ROOM_FROG_SPEEDWAY,
    ROOM_SINGLE_CHAMBER,
    ROOM_UPPER_NORFAIR_FARM,
    ROOM_WAREHOUSE,
)
from super_metroid.routes.runtime import ControllerSession

ROOM_RIDLEY_TANK = 0xB698
ROOM_RIDLEY = 0xB32E
ROOM_LN_FARMING = 0xB37A
ROOM_PLOWERHOUSE = 0xB482
ROOM_METAL_PIRATES = 0xB62B
ROOM_WASTELAND = 0xB5D5
ROOM_RED_KIHUNTER = 0xB585
ROOM_FIREFLEA = 0xB6EE
ROOM_SPRING_BALL_MAZE = 0xB510
ROOM_THREE_MUSKETEERS = 0xB656


def _require_post_ridley_gear(
    state: SuperMetroidState,
    *,
    label: str,
    need_morph_bombs: bool = False,
    need_pb: int = 0,
) -> None:
    if state.health <= 0 or state.phase is GameplayPhase.DEATH_OR_GAME_OVER:
        raise RuntimeError(f"{label}: Samus not alive (E={state.health})")
    if state.game_state != 8:
        raise RuntimeError(f"{label}: expected game_state=8, got {state.game_state}")
    if not (state.equipped_items & ITEM_SPACE_JUMP):
        raise RuntimeError(f"{label}: Space Jump required (items=0x{state.equipped_items:04X})")
    if need_morph_bombs and (state.equipped_items & (MORPH_BALL_MASK | BOMBS_MASK)) != (
        MORPH_BALL_MASK | BOMBS_MASK
    ):
        raise RuntimeError(f"{label}: Morph+Bombs required (items=0x{state.equipped_items:04X})")
    if need_pb > 0 and state.power_bombs < need_pb:
        raise RuntimeError(f"{label}: need PB >= {need_pb}, have {state.power_bombs}")


def _wait_fanfare_move(
    session: ControllerSession,
    direction: str,
    *,
    label: str,
    min_wait: int = 330,
    max_wait: int = 460,
) -> SuperMetroidState:
    """Wait through an item-pickup fanfare until directional input moves Samus."""
    x0 = session.state.samus_x
    for k in range(max_wait):
        if k >= min_wait:
            st = hold(session, 1, direction, reason=f"{label}_fanfare_poll")
            if abs(st.samus_x - x0) >= 2:
                return st
        else:
            hold(session, 1, reason=f"{label}_fanfare")
    raise TimeoutError(f"{label}: fanfare did not return control: {session.state}")


def _shoot_up_until_clear(
    session: ControllerSession,
    tile_row: int,
    tile_col: int,
    *,
    target_x: int,
    label: str,
    hop: bool = False,
    timeout: int = 160,
) -> None:
    """Position under ``(tile_row, tile_col)`` and shoot UP until Bank $7F tile clears."""
    env = session.env
    for f in range(timeout):
        if read_room_tile_type(env, tile_row, tile_col) == 0:
            return
        st = session.state
        if st.health <= 0 or st.phase is GameplayPhase.DEATH_OR_GAME_OVER:
            raise RuntimeError(f"{label}: Samus died while shooting ({tile_row},{tile_col})")
        if is_morph(st.pose) or st.pose in CROUCH_POSES:
            stand_fully(session, label=f"{label}_stand")
            continue
        dx = target_x - st.samus_x
        if abs(dx) > 6:
            keys = moonwalk_steer(st, target_x, tol=6, dash=False)
            hold(session, 1, *keys, reason=f"{label}_align")
        else:
            jump = hop and st.vertical_direction == 0 and (f % 18 < 6)
            fire = f % 4 == 1
            hold(
                session, 1, "UP",
                *(("A",) if jump else ()),
                *(("X",) if fire else ()),
                reason=f"{label}_shoot_up",
            )
    raise TimeoutError(
        f"{label}: tile ({tile_row},{tile_col}) still 0x{read_room_tile_type(env, tile_row, tile_col):X} "
        f"at ({session.state.samus_x},{session.state.samus_y})"
    )


def _morph_bomb_through(
    session: ControllerSession,
    *,
    tile_row: int,
    tile_col: int,
    approach_x: int,
    direction: str,
    pass_x: int,
    label: str,
    timeout: int = 240,
) -> SuperMetroidState:
    """Roll morphed to ``approach_x``, drop regular bombs until ``(tile_row, tile_col)`` opens, and cross ``pass_x``."""
    env = session.env
    morph_pose_confirmed(session, label=f"{label}_morph")
    if session.state.selected_item != 0:
        fast_select_weapon(session, 0, label=f"{label}_beam")
    bomb_cd = 0
    prev_x, stall = -1, 0
    for _ in range(timeout):
        st = session.state
        if st.health <= 0 or st.phase is GameplayPhase.DEATH_OR_GAME_OVER:
            raise RuntimeError(f"{label}: Samus died in morph tunnel")
        if (direction == "RIGHT" and st.samus_x >= pass_x) or (
            direction == "LEFT" and st.samus_x <= pass_x
        ):
            return st
        tile = read_room_tile_type(env, tile_row, tile_col)
        if tile == 0:
            hold(session, 1, direction, reason=f"{label}_roll")
            bomb_cd = max(0, bomb_cd - 1)
            stall = 0
            prev_x = st.samus_x
            continue
        stall = stall + 1 if st.samus_x == prev_x else 0
        prev_x = st.samus_x
        dx = approach_x - st.samus_x
        if abs(dx) > 6 and stall < 4:
            d = "RIGHT" if dx > 0 else "LEFT"
            hold(session, 1, d, reason=f"{label}_approach")
            bomb_cd = max(0, bomb_cd - 1)
        elif bomb_cd <= 0:
            hold(session, 2, "X", reason=f"{label}_bomb")
            bomb_cd = 46
            stall = 0
        else:
            hold(session, 1, reason=f"{label}_wait")
            bomb_cd -= 1
    raise TimeoutError(
        f"{label}: failed to bomb through ({tile_row},{tile_col}) tile=0x{read_room_tile_type(env, tile_row, tile_col):X} "
        f"at ({session.state.samus_x},{session.state.samus_y})"
    )


def _fast_dash_hop_east(
    session: ControllerSession,
    *,
    room_id: int,
    target_room: int,
    label: str,
    floor_jump_y: int = 136,
    door_x: int = 710,
    run_floor: bool = False,
    hop_x_ranges: tuple[tuple[int, int], ...] = (),
    jump_peak_y: int = 122,
) -> SuperMetroidState:
    """Fast Screw-Attack platform-sprint / dash-hop across 48-tile Lower Norfair rooms."""
    ensure_beam_ready(session, label=label)
    jump_held = False
    shot_door = False
    for frame in range(700):
        st = check_alive_and_room(session, (room_id, target_room), label=label)
        if st.room_id == target_room or st.game_state != 8 or st.door_transition:
            return wait_ordinary_room(session, target_room, settle_frames=320, label=label)
        if st.vertical_direction == 0 and not st.facing_right:
            hold(session, 1, "RIGHT", reason=f"{label}_turn")
            jump_held = False
            continue
        if st.vertical_direction == 0 and st.movement_type == 21:
            # If pinned against a closed door cap at door height, step back slightly and fire beam!
            if st.samus_x >= door_x and 96 <= st.samus_y <= 156:
                hold(session, 3, "LEFT", reason=f"{label}_door_back")
                hold(session, 2, "RIGHT", "X", reason=f"{label}_door_shot")
                shot_door = True
                jump_held = False
                continue
            hold(session, 2, "LEFT", reason=f"{label}_unpin_t")
            hold(session, 4, "LEFT", "B", reason=f"{label}_unpin_b")
            hold(session, 4, "LEFT", "B", "A", reason=f"{label}_unpin_j")
            jump_held = True
            continue
        # Fire Wave+Plasma once when safely close to the east door sill (avoid breaking mid-room spin!).
        if st.samus_x >= door_x - 105 and 96 <= st.samus_y <= 156 and (
            (not shot_door and (st.vertical_direction == 0 or st.samus_x >= door_x - 42))
            or (st.vertical_direction == 0 and st.samus_x >= door_x - 75 and frame % 10 == 0)
        ):
            hold(session, 1, "RIGHT", "B", "X", reason=f"{label}_cap")
            shot_door = True
            jump_held = False
            continue
        if run_floor and st.samus_x < door_x - 65:
            # Sprint flat floor; hop over any specified x ranges (e.g. Metal Pirates) and up to east sill.
            in_hop = any(lo <= st.samus_x <= hi for lo, hi in hop_x_ranges)
            end_hop = st.samus_x >= door_x - 135 and st.samus_y > 132
            if st.vertical_direction == 0:
                jump = (not jump_held) and (in_hop or end_hop)
            elif st.vertical_direction == 1:
                jump = (in_hop and st.samus_y > jump_peak_y) or end_hop
            else:
                jump = False
            hold(session, 1, "RIGHT", "B", *(("A",) if jump else ()), reason=label)
            jump_held = jump
            continue
        if hop_x_ranges:
            # Sprint on solid platforms (never Space Jump midair above floor_jump_y!) so vx builds to 4-7 px/f.
            in_gap = any(lo <= st.samus_x <= hi for lo, hi in hop_x_ranges)
            need_up = st.samus_y > floor_jump_y
            if st.vertical_direction == 0:
                if st.movement_type != 1:
                    hold(session, 1, "RIGHT", "B", reason=f"{label}_run")
                    jump_held = False
                    continue
                jump = (not jump_held) and (in_gap or need_up)
            elif st.movement_type == 3:
                jump = (st.vertical_direction == 1 and st.samus_y > jump_peak_y) or (
                    need_up and st.vertical_direction == 2 and st.velocity_y >= 1 and not jump_held
                )
            else:
                jump = False
            hold(session, 1, "RIGHT", "B", *(("A",) if jump else ()), reason=label)
            jump_held = jump
            continue
        need_up = st.samus_y > floor_jump_y
        if st.vertical_direction == 0:
            if st.movement_type != 1:
                hold(session, 1, "RIGHT", "B", reason=f"{label}_run")
                jump_held = False
                continue
            jump = (not jump_held) and (need_up or st.velocity_x >= 3)
        elif st.movement_type == 3:
            jump = (st.vertical_direction == 1 and st.samus_y > jump_peak_y) or (
                need_up and st.vertical_direction == 2 and st.velocity_y >= 1 and not jump_held
            )
        else:
            jump = False
        hold(session, 1, "RIGHT", "B", *(("A",) if jump else ()), reason=label)
        jump_held = jump
    raise TimeoutError(f"{label}: timed out at ({session.state.samus_x},{session.state.samus_y})")


def play_ridley_tank_roundtrip(session: ControllerSession) -> SuperMetroidState:
    """Ridley Tank Room (0xB698 -> 0xB32E): collect Ridley E-Tank and return to Ridley's Room."""
    label = "ridley_tank_roundtrip"
    require_room(session, ROOM_RIDLEY_TANK, label)
    _require_post_ridley_gear(session.state, label=label, need_morph_bombs=True)
    ensure_beam_ready(session, label=label)

    # Collect E-Tank at c14 r11 (x=232, y=184) behind shot block r11 c14.
    if session.state.max_health < 499:
        start_max = session.state.max_health
        # Drop left off entrance ledge onto r11 floor (y=171).
        for _ in range(90):
            st = check_alive_and_room(session, (ROOM_RIDLEY_TANK,), label=label)
            if st.samus_y >= 165 and st.vertical_direction == 0:
                break
            hold(session, 1, "LEFT", "B", reason=f"{label}_drop")
        # Break the r11 c14 shot block with beam right while crouching/standing.
        if read_room_tile_type(session.env, 11, 14) != 0:
            hold(session, 1, "RIGHT", reason=f"{label}_face_r")
            for f in range(40):
                if read_room_tile_type(session.env, 11, 14) == 0:
                    break
                if f % 4 == 0:
                    hold(session, 1, "DOWN", "RIGHT", "X", reason=f"{label}_shoot_blk")
                else:
                    hold(session, 1, "DOWN", "RIGHT", reason=f"{label}_aim_blk")
        morph_pose_confirmed(session, label=label)
        for _ in range(90):
            st = check_alive_and_room(session, (ROOM_RIDLEY_TANK,), label=label)
            if st.max_health > start_max:
                break
            hold(session, 1, "RIGHT", reason=f"{label}_roll_tank")
        if session.state.max_health <= start_max:
            raise TimeoutError(f"{label}: did not collect Ridley E-Tank: {session.state}")
        _wait_fanfare_move(session, "LEFT", label=label)
        for _ in range(60):
            st = check_alive_and_room(session, (ROOM_RIDLEY_TANK,), label=label)
            if st.samus_x <= 198:
                break
            hold(session, 1, "LEFT", reason=f"{label}_clear_ledge")
        stand_fully(session, label=label)

    if session.state.max_health < 499:
        raise RuntimeError(f"{label}: expected max_health >= 499, got {session.state.max_health}")
    fly_gates(session, [(196, 122), (220, 122)], label=f"{label}_jump", fall_speed=1, x_tol=10, allowed_rooms=(ROOM_RIDLEY_TANK,))
    return beam_door_exit(
        session,
        ROOM_RIDLEY,
        "RIGHT",
        label=label,
        shoot_y=(96, 152),
        keep_y=130,
        allowed_rooms=(ROOM_RIDLEY_TANK, ROOM_RIDLEY),
    )


def play_ridley_room_return(session: ControllerSession) -> SuperMetroidState:
    """Ridley's Room (0xB32E -> 0xB37A): diagonal fast Space Jump climb onto top-east sill."""
    label = "ridley_room_return"
    require_room(session, ROOM_RIDLEY, label)
    _require_post_ridley_gear(session.state, label=label)
    ensure_beam_ready(session, label=label)
    # Climb straight up-right to the east door sill without horizontal detours.
    fly_gates(session, [(220, 128)], label=f"{label}_climb", fall_speed=1, x_tol=14, allowed_rooms=(ROOM_RIDLEY,))
    return beam_door_exit(
        session,
        ROOM_LN_FARMING,
        "RIGHT",
        label=label,
        shoot_y=(96, 152),
        keep_y=134,
        allowed_rooms=(ROOM_RIDLEY, ROOM_LN_FARMING),
    )


def play_ln_farming_return(session: ControllerSession) -> SuperMetroidState:
    """Lower Norfair Farming Room (0xB37A -> 0xB482): fast Screw Attack sprint-hops across floor/pillars."""
    label = "ln_farming_return"
    require_room(session, ROOM_LN_FARMING, label)
    _require_post_ridley_gear(session.state, label=label)
    return _fast_dash_hop_east(
        session, room_id=ROOM_LN_FARMING, target_room=ROOM_PLOWERHOUSE,
        label=label, floor_jump_y=158, door_x=730, jump_peak_y=118,
        hop_x_ranges=((55, 95), (320, 365), (505, 560), (620, 695)),
    )


def play_plowerhouse_return(session: ControllerSession) -> SuperMetroidState:
    """Plowerhouse Room (0xB482 -> 0xB62B): sprint across the 3 lava platforms (y=155), short-hop gaps."""
    label = "plowerhouse_return"
    require_room(session, ROOM_PLOWERHOUSE, label)
    _require_post_ridley_gear(session.state, label=label)
    # Trigger jump only at each platform's right lip so Samus lands & sprints across every platform!
    return _fast_dash_hop_east(
        session, room_id=ROOM_PLOWERHOUSE, target_room=ROOM_METAL_PIRATES,
        label=label, floor_jump_y=166, door_x=730, jump_peak_y=124,
        hop_x_ranges=((68, 86), (238, 260), (430, 452), (622, 650)),
    )


def play_metal_pirates_return(session: ControllerSession) -> SuperMetroidState:
    """Metal Pirates Room (0xB62B -> 0xB5D5): Speed Booster floor sprint, hopping over both pirates."""
    label = "metal_pirates_return"
    require_room(session, ROOM_METAL_PIRATES, label)
    _require_post_ridley_gear(session.state, label=label)
    return _fast_dash_hop_east(
        session, room_id=ROOM_METAL_PIRATES, target_room=ROOM_WASTELAND,
        label=label, floor_jump_y=132, door_x=730, run_floor=True,
        jump_peak_y=122, hop_x_ranges=((165, 220), (475, 530)),
    )


def play_wasteland_return(session: ControllerSession) -> SuperMetroidState:
    """Wasteland (0xB5D5 -> 0xB585): reactive Space Jump shaft + 1 PB + morph bomb tunnel + ceiling door."""
    label = "wasteland_return"
    require_room(session, ROOM_WASTELAND, label)
    env = session.env
    pb_needed = 1 if read_room_tile_type(env, 11, 23) != 0 else 0
    _require_post_ridley_gear(session.state, label=label, need_morph_bombs=True, need_pb=pb_needed)
    ensure_beam_ready(session, label=label)

    # 1. Climb spike shaft c23..24 (x=384) to r18 (y~305).
    fly_gates(
        session,
        [(384, 540), (384, 420)],
        label=f"{label}_shaft",
        fall_speed=1,
        x_tol=6,
        allowed_rooms=(ROOM_WASTELAND,),
    )
    fly_gates(
        session,
        [(392, 310)],
        label=f"{label}_shaft_top",
        fall_speed=1,
        x_tol=18,
        allowed_rooms=(ROOM_WASTELAND,),
    )
    # 2. Shoot UP to open r17 c25 (x=408) shot block if intact.
    if read_room_tile_type(env, 17, 25) != 0:
        _shoot_up_until_clear(session, 17, 25, target_x=408, label=f"{label}_r17", hop=True)

    # 3. Climb into r14..16 chamber above r17 and lay 1 PB for r09..11 c22..25 PB ceiling.
    fly_gates(
        session,
        [(412, 248), (384, 248)],
        label=f"{label}_r15",
        fall_speed=1,
        x_tol=8,
        allowed_rooms=(ROOM_WASTELAND,),
    )
    if read_room_tile_type(env, 11, 23) != 0:
        for _ in range(60):
            if session.state.vertical_direction == 0 and session.state.samus_y >= 240:
                break
            hold(session, 1, reason=f"{label}_land_r16")
        place_power_bomb(session, label=f"{label}_pb")
        for _ in range(180):
            check_alive_and_room(session, (ROOM_WASTELAND,), label=label)
            if read_room_tile_type(env, 11, 23) == 0:
                break
            hold(session, 1, reason=f"{label}_pb_wait")
        else:
            raise TimeoutError(f"{label}: r11 c23 PB ceiling did not break")
        stand_fully(session, label=f"{label}_pb_stand")

    # 4. Fly up out of shaft, clear c26..29 ledge (y<=124), then sprint east along flat r09 floor!
    fly_gates(
        session,
        [(384, 124), (472, 124), (944, None)],
        label=f"{label}_upper",
        fall_speed=1,
        x_tol=12,
        allowed_rooms=(ROOM_WASTELAND,),
    )
    for _ in range(60):
        st = check_alive_and_room(session, (ROOM_WASTELAND,), label=label)
        if st.vertical_direction == 0 and st.samus_y >= 150:
            break
        keys = moonwalk_steer(st, 944, tol=6, dash=False)
        hold(session, 1, *keys, reason=f"{label}_tunnel_land")

    # 5. Morph roll east through r09 tunnel, bombing c61 and c80.
    _morph_bomb_through(
        session, tile_row=9, tile_col=61, approach_x=966, direction="RIGHT",
        pass_x=1010, label=f"{label}_b61",
    )
    _morph_bomb_through(
        session, tile_row=9, tile_col=80, approach_x=1270, direction="RIGHT",
        pass_x=1326, label=f"{label}_b80",
    )
    stand_fully(session, label=f"{label}_tunnel_stand")

    # 6. Open ceiling blue door cap r02 c86..89 (x=1408) and Space Jump into 0xB585.
    fly_gates(
        session,
        [(1408, 115)],
        label=f"{label}_door_approach",
        fall_speed=1,
        allowed_rooms=(ROOM_WASTELAND,),
    )
    if read_room_tile_type(env, 2, 86) != 0:
        _shoot_up_until_clear(session, 2, 86, target_x=1408, label=f"{label}_cap", hop=True)
    fly_gates(
        session,
        [(1408, 16)],
        label=f"{label}_door_enter",
        fall_speed=1,
        x_tol=10,
        allowed_rooms=(ROOM_WASTELAND, ROOM_RED_KIHUNTER),
        stop_when=lambda s: s.room_id == ROOM_RED_KIHUNTER or s.game_state != 8 or bool(s.door_transition),
    )
    return wait_ordinary_room(session, ROOM_RED_KIHUNTER, settle_frames=340, label=label)


def play_red_kihunter_return(session: ControllerSession) -> SuperMetroidState:
    """Red Kihunter Shaft (0xB585 -> 0xB6EE): 0-PB morph bomb tunnel + Screw/Space Jump climb."""
    label = "red_kihunter_return"
    require_room(session, ROOM_RED_KIHUNTER, label)
    env = session.env
    _require_post_ridley_gear(session.state, label=label, need_morph_bombs=True)
    ensure_beam_ready(session, label=label)

    # 1. Jump onto r72 ledge (y~1161) and morph roll west through r72 bomb blocks (c12, c10, r71 c9).
    if session.state.samus_x > 220 and session.state.samus_y > 1130:
        fly_gates(
            session,
            [(592, 1152)],
            label=f"{label}_r72_hop",
            fall_speed=1,
            x_tol=10,
            allowed_rooms=(ROOM_RED_KIHUNTER,),
        )
        for _ in range(50):
            if session.state.vertical_direction == 0 and session.state.samus_y <= 1166:
                break
            hold(session, 1, "LEFT", reason=f"{label}_r72_land")
        if read_room_tile_type(env, 71, 35) != 0:
            _morph_bomb_through(
                session, tile_row=71, tile_col=35, approach_x=580, direction="LEFT",
                pass_x=540, label=f"{label}_b35",
            )
        # Ensure morphed even if Screw Attack broke r71 c35 before rolling into the r72 tunnel.
        morph_pose_confirmed(session, label=f"{label}_morph_r72")
        # Roll west to c14 (x<=232); if PB>=2 (keeping PB>=1 for Bubble), 1 PB clears c12, c10, and r71 c9 at once!
        for _ in range(300):
            st = check_alive_and_room(session, (ROOM_RED_KIHUNTER,), label=label)
            if st.samus_x <= 232:
                break
            hold(session, 1, "LEFT", reason=f"{label}_roll_west")
        else:
            raise TimeoutError(f"{label}: stalled rolling west on r72 at ({session.state.samus_x},{session.state.samus_y})")
        if session.state.power_bombs >= 2 and read_room_tile_type(env, 72, 12) != 0:
            place_power_bomb(session, label=f"{label}_pb_r72")
            for _ in range(140):
                st = check_alive_and_room(session, (ROOM_RED_KIHUNTER,), label=label)
                if read_room_tile_type(env, 71, 9) == 0 and read_room_tile_type(env, 72, 10) == 0:
                    break
                hold(session, 1, "LEFT", reason=f"{label}_pb_wait")
        if read_room_tile_type(env, 72, 12) != 0:
            _morph_bomb_through(
                session, tile_row=72, tile_col=12, approach_x=228, direction="LEFT",
                pass_x=200, label=f"{label}_b12",
            )
        if read_room_tile_type(env, 72, 10) != 0:
            _morph_bomb_through(
                session, tile_row=72, tile_col=10, approach_x=196, direction="LEFT",
                pass_x=166, label=f"{label}_b10",
            )
        # Step up 1 tile from r72 c10 (y=1161) to r71 c8 (x<=148) via morph bomb-jump LEFT.
        for _ in range(180):
            st = check_alive_and_room(session, (ROOM_RED_KIHUNTER,), label=label)
            if st.samus_x <= 148:
                break
            if st.samus_x > 168:
                hold(session, 1, "LEFT", reason=f"{label}_to_step")
                continue
            hold(session, 2, "X", reason=f"{label}_b9_bj")
            for _ in range(48):
                st2 = check_alive_and_room(session, (ROOM_RED_KIHUNTER,), label=label)
                if st2.samus_x <= 148:
                    break
                hold(session, 1, "LEFT", reason=f"{label}_b9_bjl")
        if session.state.samus_x > 148:
            raise TimeoutError(f"{label}: failed r72->r71 step at ({session.state.samus_x},{session.state.samus_y})")
        stand_fully(session, label=f"{label}_shaft_stand")

    # 2. Space Jump + Screw Attack up the Red Kihunter shaft to r17 (below r16 c7 shot block).
    fly_gates(
        session,
        [
            (136, 1065),
            (110, 965),
            (46, 885),
            (184, 760),
            (40, 680),
            (176, 595),
            (112, 535),
            (196, 480),
            (62, 400),
            (172, 320),
            (126, 286),
        ],
        label=f"{label}_climb",
        fall_speed=1,
        x_tol=10,
        timeout=500,
        allowed_rooms=(ROOM_RED_KIHUNTER,),
    )
    # 3. Clear r16 c7 shot block, climb into r12..15, clear r10/r09 c6 shot blocks.
    if read_room_tile_type(env, 16, 7) != 0:
        _shoot_up_until_clear(session, 16, 7, target_x=122, label=f"{label}_r16", hop=True)
    fly_gates(
        session,
        [(122, 200)],
        label=f"{label}_r13",
        fall_speed=1,
        x_tol=8,
        allowed_rooms=(ROOM_RED_KIHUNTER,),
    )
    if read_room_tile_type(env, 10, 6) != 0 or read_room_tile_type(env, 9, 6) != 0:
        _shoot_up_until_clear(session, 10, 6, target_x=108, label=f"{label}_r10", hop=True)
        if read_room_tile_type(env, 9, 6) != 0:
            _shoot_up_until_clear(session, 9, 6, target_x=108, label=f"{label}_r09", hop=True)
    fly_gates(
        session,
        [(108, 120), (192, 120)],
        label=f"{label}_top",
        fall_speed=1,
        allowed_rooms=(ROOM_RED_KIHUNTER,),
    )
    return beam_door_exit(
        session,
        ROOM_FIREFLEA,
        "RIGHT",
        label=label,
        shoot_y=(96, 152),
        allowed_rooms=(ROOM_RED_KIHUNTER, ROOM_FIREFLEA),
    )


def play_fireflea_return(session: ControllerSession) -> SuperMetroidState:
    """Lower Norfair Fireflea Room (0xB6EE -> 0xB510): Space Jump shaft climb to top-west door."""
    label = "fireflea_return"
    require_room(session, ROOM_FIREFLEA, label)
    _require_post_ridley_gear(session.state, label=label)
    ensure_beam_ready(session, label=label)
    fly_gates(
        session,
        [
            (304, 800),
            (464, 725),
            (464, 645),
            (308, 495),
            (456, 335),
            (336, 220),
        ],
        label=f"{label}_climb",
        fall_speed=1,
        x_tol=12,
        allowed_rooms=(ROOM_FIREFLEA,),
    )
    fly_gates(
        session,
        [(384, 175), (384, 118), (64, 120)],
        label=f"{label}_top",
        fall_speed=1,
        x_tol=8,
        allowed_rooms=(ROOM_FIREFLEA,),
    )
    return beam_door_exit(
        session,
        ROOM_SPRING_BALL_MAZE,
        "LEFT",
        label=label,
        shoot_y=(96, 152),
        allowed_rooms=(ROOM_FIREFLEA, ROOM_SPRING_BALL_MAZE),
    )


def play_spring_ball_maze_return(
    session: ControllerSession,
    *,
    collect_missile: bool = True,
) -> SuperMetroidState:
    """Spring Ball Maze (0xB510 -> 0xB656): Space Jump up west shaft, optional +5M pickup, west exit."""
    label = "spring_ball_maze_return"
    require_room(session, ROOM_SPRING_BALL_MAZE, label)
    _require_post_ridley_gear(session.state, label=label)
    ensure_beam_ready(session, label=label)

    fly_gates(
        session,
        [(140, 380), (140, 290), (92, 225), (140, 120)],
        label=f"{label}_climb",
        fall_speed=1,
        x_tol=12,
        allowed_rooms=(ROOM_SPRING_BALL_MAZE,),
    )
    if collect_missile and session.state.max_missiles < 25:
        start_m = session.state.max_missiles
        # Run fast along flat upper hall (c12..36), hop up the c38 step, grab +5M at x=696!
        fly_gates(
            session,
            [(220, 128), (560, None), (628, 124), (688, None)],
            label=f"{label}_to_m",
            fall_speed=2,
            x_tol=12,
            allowed_rooms=(ROOM_SPRING_BALL_MAZE,),
            stop_when=lambda s: s.max_missiles > start_m,
        )
        for _ in range(80):
            st = check_alive_and_room(session, (ROOM_SPRING_BALL_MAZE,), label=label)
            if st.max_missiles > start_m:
                break
            keys = moonwalk_steer(st, 696, tol=4, dash=False)
            hold(session, 1, *keys, reason=f"{label}_touch_m")
        if session.state.max_missiles <= start_m:
            raise TimeoutError(f"{label}: failed to collect +5M pack: {session.state}")
        _wait_fanfare_move(session, "LEFT", label=label)
        fly_gates(
            session,
            [(180, None), (60, 128)],
            label=f"{label}_return_w",
            fall_speed=2,
            allowed_rooms=(ROOM_SPRING_BALL_MAZE,),
        )
    else:
        fly_gates(
            session,
            [(60, 128)],
            label=f"{label}_sill_w",
            fall_speed=1,
            allowed_rooms=(ROOM_SPRING_BALL_MAZE,),
        )
    return beam_door_exit(
        session,
        ROOM_THREE_MUSKETEERS,
        "LEFT",
        label=label,
        shoot_y=(96, 152),
        keep_y=136,
        allowed_rooms=(ROOM_SPRING_BALL_MAZE, ROOM_THREE_MUSKETEERS),
    )


def play_spring_ball_maze_direct(session: ControllerSession) -> SuperMetroidState:
    """Spring Ball Maze (0xB510 -> 0xB656) without +5M pickup."""
    return play_spring_ball_maze_return(session, collect_missile=False)


def play_three_musketeers_return(session: ControllerSession) -> SuperMetroidState:
    """Three Musketeers' Room (0xB656 -> 0xAD5E): west floor + morph tunnel + 3 chimneys + west exit."""
    label = "three_musketeers_return"
    require_room(session, ROOM_THREE_MUSKETEERS, label)
    env = session.env
    _require_post_ridley_gear(session.state, label=label, need_morph_bombs=True)
    ensure_beam_ready(session, label=label)

    # 1. Cross eastern slalom walls (under c56, over c51, under c46, over c41) to morph tunnel.
    fly_gates(
        session,
        [
            (856, None),   # run under c56 (open r38..44)
            (800, 600),    # over c51 (open r35..38)
            (744, 676),    # drop under c46 (open r40..44)
            (704, 676),
            (640, 600),    # over c41 (open r35..38)
            (590, 610),
        ],
        label=f"{label}_east",
        fall_speed=1,
        x_tol=12,
        allowed_rooms=(ROOM_THREE_MUSKETEERS,),
    )
    # Drop to r44 floor (y~713), morph, and roll west under r43 ceiling to c23..24 (x~380).
    for _ in range(90):
        st = check_alive_and_room(session, (ROOM_THREE_MUSKETEERS,), label=label)
        if st.samus_y >= 695 and st.vertical_direction == 0:
            break
        keys = moonwalk_steer(st, 584, tol=8, dash=False)
        hold(session, 1, *keys, reason=f"{label}_drop_r44")
    morph_pose_confirmed(session, label=f"{label}_morph")
    for _ in range(180):
        st = check_alive_and_room(session, (ROOM_THREE_MUSKETEERS,), label=label)
        if st.samus_x <= 380:
            break
        hold(session, 1, "LEFT", reason=f"{label}_roll_r44")
    else:
        raise TimeoutError(f"{label}: stalled in r44 morph tunnel at ({session.state.samus_x},{session.state.samus_y})")
    stand_fully(session, label=f"{label}_stand")

    # 2. Climb the 3 staggered 1-tile chimneys: c18 (x=296), c24 (x=392), c18 (x=296).
    fly_gates(
        session,
        [
            (296, 520),  # chimney 1: r34..36 c18
            (392, 495),
            (392, 395),  # chimney 2: r26..28 c24
            (296, 365),
            (296, 265),  # chimney 3: r18..20 c18
            (376, 225),
        ],
        label=f"{label}_chimneys",
        fall_speed=1,
        x_tol=4,
        timeout=420,
        allowed_rooms=(ROOM_THREE_MUSKETEERS,),
    )
    # 3. Shoot UP to clear r10..12 c23..24 shot blocks (x=376), climb to top-west door.
    if read_room_tile_type(env, 12, 23) != 0 or read_room_tile_type(env, 10, 23) != 0:
        _shoot_up_until_clear(session, 12, 23, target_x=376, label=f"{label}_r12", hop=True)
        if read_room_tile_type(env, 10, 23) != 0:
            _shoot_up_until_clear(session, 10, 23, target_x=376, label=f"{label}_r10", hop=True)
    fly_gates(
        session,
        [(376, 120), (312, 120)],
        label=f"{label}_top",
        fall_speed=1,
        allowed_rooms=(ROOM_THREE_MUSKETEERS,),
    )
    return beam_door_exit(
        session,
        ROOM_SINGLE_CHAMBER,
        "LEFT",
        label=label,
        shoot_y=(96, 152),
        allowed_rooms=(ROOM_THREE_MUSKETEERS, ROOM_SINGLE_CHAMBER),
    )


def play_single_chamber_return(session: ControllerSession) -> SuperMetroidState:
    """Single Chamber (0xAD5E -> 0xACB3): crumble drop + bomb gates c61/c48 + morph tunnel -> Bubble."""
    label = "single_chamber_return"
    require_room(session, ROOM_SINGLE_CHAMBER, label)
    env = session.env
    _require_post_ridley_gear(session.state, label=label, need_morph_bombs=True)
    ensure_beam_ready(session, label=label)

    # 1. Reach c79..80 crumble stack (x~1278) and drop through into r10..12 (y>=175).
    fly_gates(
        session,
        [(1315, 118)],
        label=f"{label}_to_crumble",
        fall_speed=1,
        x_tol=12,
        allowed_rooms=(ROOM_SINGLE_CHAMBER,),
    )
    for _ in range(160):
        st = check_alive_and_room(session, (ROOM_SINGLE_CHAMBER,), label=label)
        if st.samus_y >= 175:
            break
        keys = moonwalk_steer(st, 1276, tol=4, dash=False)
        hold(session, 1, *keys, reason=f"{label}_crumble")
    else:
        raise TimeoutError(f"{label}: did not drop through c79 crumble: {session.state}")

    # 2. Cross under c76..78 wall, sail OVER c71/c67 pillars to c62 floor, bomb c61 and c48.
    fly_gates(
        session,
        [(1210, None), (1012, 98)],
        label=f"{label}_to_c61",
        fall_speed=1,
        x_tol=14,
        allowed_rooms=(ROOM_SINGLE_CHAMBER,),
    )
    for _ in range(60):
        if session.state.vertical_direction == 0 and session.state.samus_y >= 180:
            break
        keys = moonwalk_steer(session.state, 1004, tol=4, dash=False)
        hold(session, 1, *keys, reason=f"{label}_land_c61")
    _morph_bomb_through(
        session, tile_row=11, tile_col=61, approach_x=1004, direction="LEFT",
        pass_x=970, label=f"{label}_b61",
    )
    stand_fully(session, label=f"{label}_s61")
    fly_gates(
        session,
        [(804, 98)],
        label=f"{label}_to_c48",
        fall_speed=1,
        x_tol=14,
        allowed_rooms=(ROOM_SINGLE_CHAMBER,),
    )
    for _ in range(60):
        if session.state.vertical_direction == 0 and session.state.samus_y >= 180:
            break
        keys = moonwalk_steer(session.state, 796, tol=4, dash=False)
        hold(session, 1, *keys, reason=f"{label}_land_c48")
    _morph_bomb_through(
        session, tile_row=11, tile_col=48, approach_x=796, direction="LEFT",
        pass_x=762, label=f"{label}_b48",
    )
    stand_fully(session, label=f"{label}_s48")

    # 3. Land on r09 floor (c37, x~596), run to actual tunnel mouth (c34, x~552), morph roll to c13, fly west!
    fly_gates(
        session,
        [(596, 124), (556, None)],
        label=f"{label}_to_tunnel",
        fall_speed=1,
        x_tol=10,
        allowed_rooms=(ROOM_SINGLE_CHAMBER,),
    )
    for _ in range(45):
        st = check_alive_and_room(session, (ROOM_SINGLE_CHAMBER,), label=label)
        if st.vertical_direction == 0 and 130 <= st.samus_y <= 144:
            break
        keys = moonwalk_steer(st, 556, tol=4, dash=False)
        hold(session, 1, *keys, reason=f"{label}_land_tunnel")
    morph_pose_confirmed(session, label=f"{label}_morph_w")
    for _ in range(240):
        st = check_alive_and_room(session, (ROOM_SINGLE_CHAMBER,), label=label)
        if st.samus_x <= 214:
            break
        hold(session, 1, "LEFT", reason=f"{label}_roll_w")
    else:
        raise TimeoutError(f"{label}: stalled in r08 west tunnel at ({session.state.samus_x},{session.state.samus_y})")
    # Unmorph at c13 exit, climb above r10 c0..8 overhang inside the c9..13 shaft, then fly to west sill.
    stand_fully(session, label=f"{label}_stand_w")
    fly_gates(
        session,
        [(176, 118), (52, 124)],
        label=f"{label}_sill_w",
        fall_speed=1,
        x_tol=14,
        allowed_rooms=(ROOM_SINGLE_CHAMBER,),
    )
    return beam_door_exit(
        session,
        ROOM_BUBBLE,
        "LEFT",
        label=label,
        shoot_y=(96, 152),
        keep_y=130,
        allowed_rooms=(ROOM_SINGLE_CHAMBER, ROOM_BUBBLE),
    )


__all__ = [
    "ROOM_FIREFLEA",
    "ROOM_LN_FARMING",
    "ROOM_METAL_PIRATES",
    "ROOM_PLOWERHOUSE",
    "ROOM_RED_KIHUNTER",
    "ROOM_RIDLEY",
    "ROOM_RIDLEY_TANK",
    "ROOM_SPRING_BALL_MAZE",
    "ROOM_THREE_MUSKETEERS",
    "ROOM_WASTELAND",
    "play_fireflea_return",
    "play_ln_farming_return",
    "play_metal_pirates_return",
    "play_plowerhouse_return",
    "play_red_kihunter_return",
    "play_ridley_room_return",
    "play_ridley_tank_roundtrip",
    "play_single_chamber_return",
    "play_spring_ball_maze_direct",
    "play_spring_ball_maze_return",
    "play_three_musketeers_return",
    "play_wasteland_return",
]
