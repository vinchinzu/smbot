"""Red Tower descent → Bat → Below Spazer → Warehouse tunnels."""

from __future__ import annotations

from super_metroid.ram import SuperMetroidState
from super_metroid.routes.controller_common import (
    CROUCH_POSES,
    ITEM_SPACE_JUMP,
    beam_door_exit,
    board_elevator,
    check_alive_and_room,
    ensure_beam_ready,
    ensure_morph,
    fly_gates,
    hold,
    hold_until,
    is_morph,
    is_wall_latch,
    moonwalk_steer,
    play_run_shoot_exit,
    read_room_tile_type,
    require_room,
    run_corridor_to_door,
    select_weapon,
    settle_hold,
    stand_fully,
    unmorph,
    wait_elevator_arrival,
    wait_ordinary_room,
)
from super_metroid.routes.kpdr.red_tower.below_spazer_west import (
    play_below_spazer_floor_to_west,
)
from super_metroid.routes.kpdr.rooms import (
    ITEM_HI_JUMP,
    ROOM_BABY_KRAID,
    ROOM_BAT,
    ROOM_BELOW_SPAZER,
    ROOM_BIG_PINK,
    ROOM_BUSINESS,
    ROOM_CATERPILLAR,
    ROOM_CRATERIA_KIHUNTER,
    ROOM_EAST_TUNNEL,
    ROOM_GHZ,
    ROOM_GLASS,
    ROOM_HELLWAY,
    ROOM_HJ,
    ROOM_HJ_SHAFT,
    ROOM_KRAID,
    ROOM_KRAID_EYE,
    ROOM_NOOB,
    ROOM_RED_BRINSTAR_ELEVATOR,
    ROOM_RED_TOWER,
    ROOM_WAREHOUSE,
    ROOM_WAREHOUSE_KIHUNTER,
    ROOM_WEST_TUNNEL,
    ROOM_ZEELA,
)
from super_metroid.routes.runtime import ControllerSession

_ITEM_SPACE_JUMP = 0x0200
_SPACE_JUMP_POSES = frozenset({0x81, 0x82})
_ROOM_SLOATERS_REFILL = 0xA618


def _play_sloaters_refill(session: ControllerSession) -> None:
    """Open the lower green hatch and return from the energy station."""
    hold_until(session, lambda s: s.samus_x <= 120, "LEFT", "B", reason="red_refill_approach")
    hold(session, 1, "UP", reason="red_refill_brake")
    select_weapon(session, 2)
    hold(session, 1, "LEFT", "X", reason="red_refill_green_hatch")
    hold_until(
        session,
        lambda s: s.room_id == _ROOM_SLOATERS_REFILL,
        "LEFT", "B",
        timeout=230,
        reason="red_refill_enter",
    )
    wait_ordinary_room(session, _ROOM_SLOATERS_REFILL, label="red_refill")
    if session.state.selected_item:
        hold(session, 1, "Y", reason="red_refill_beam")
    hold_until(session, lambda s: s.samus_x <= 101, "LEFT", reason="red_refill_station")
    # The station takes a moment to accept the shoot input after docking.
    hold(session, 36, "LEFT", reason="red_refill_dock")
    hold_until(
        session,
        lambda s: s.health == s.max_health,
        "X",
        timeout=230,
        reason="red_refill_charge",
    )
    hold_until(session, lambda s: s.samus_x >= 150, "RIGHT", reason="red_refill_exit_approach")
    hold_until(session, lambda s: s.samus_y <= 112, "A", reason="red_refill_ledge_jump")
    hold_until(session, lambda s: s.samus_x >= 177, "RIGHT", reason="red_refill_cross_ledge")
    hold(session, 1, "X", reason="red_refill_blue_hatch")
    hold_until(
        session,
        lambda s: s.room_id == ROOM_RED_TOWER,
        "RIGHT", "B", "X",
        reason="red_refill_return",
    )
    wait_ordinary_room(session, ROOM_RED_TOWER, label="red_refill_return")


def play_red_bottom_wall_jump(session: ControllerSession) -> SuperMetroidState:
    """Freeze the first Ripper and use one right-wall kick to land on it."""
    from super_metroid.routes.kpdr.red_tower.red_ice_climb import (
        BOTTOM_RIPPER_Y,
        LOWER_RIPPER_1,
        can_attach_bottom_edge,
        checkpoint_supported,
        ripper_at_height,
    )

    require_room(session, ROOM_RED_TOWER, "red_wj")
    hold_until(session, lambda s: s.samus_x >= 110, "RIGHT", reason="red_wj_ice_column")
    hold(session, 1, "UP", reason="red_wj_aim")
    if not can_attach_bottom_edge(session.state):
        raise RuntimeError("Red Tower wall jump needs grounded Samus with Ice and Hi-Jump")
    for _ in range(310):
        ripper = ripper_at_height(session.env, BOTTOM_RIPPER_Y)
        if ripper is not None and ripper.freeze_timer > 40:
            break
        aligned = ripper is not None and abs(session.state.samus_x - ripper.x) <= 4
        keys = ("UP", "X") if aligned else ("UP",)
        hold(session, 1, *keys, reason="red_wj_freeze")
    else:
        raise TimeoutError("Red Tower wall jump could not freeze the first Ripper")

    hold_until(
        session,
        lambda s: s.samus_x >= max(167, ripper.x + 28),
        "RIGHT", "B",
        reason="red_wj_runup",
    )
    hold_until(
        session,
        lambda s: s.samus_x == 219 and s.samus_y <= 2330 and s.movement_type == 3,
        "RIGHT", "B", "A",
        timeout=65,
        reason="red_wj_wall_contact",
    )
    hold(session, 2, "LEFT", reason="red_wj_release")
    if not is_wall_latch(hold(session, 1, "LEFT", "A", reason="red_wj_kick")):
        raise RuntimeError("Red Tower missed the right-wall kick")

    for _ in range(135):
        state = session.state
        if checkpoint_supported(session.env, state, LOWER_RIPPER_1):
            return settle_hold(session, 8, reason="red_wj_ledge_settle")
        if state.samus_y > 2360 or state.room_id != ROOM_RED_TOWER:
            break
        dx = state.samus_x - ripper.x
        steer = ("LEFT",) if dx > 8 else ("RIGHT",) if dx < -8 else ()
        if state.vertical_direction == 2 and state.samus_y >= 2270:
            # Cancel spin so Samus lands with the standing hitbox.
            keys = (*steer, "UP")
        else:
            keys = (*steer, "B", "A") if steer else ("A",)
        hold(session, 1, *keys, reason="red_wj_land")
    raise TimeoutError(f"Red Tower missed the first frozen ledge: {session.state}")


def play_first_red_ascent(session: ControllerSession) -> SuperMetroidState:
    """Refill on the early Ice return, then kick off the wall and climb to Hellway."""
    from super_metroid.routes.kpdr.red_tower.red_ice_climb import play_ripper1_to_hellway

    require_room(session, ROOM_RED_TOWER, "red_first_ascent")
    _play_sloaters_refill(session)
    play_red_bottom_wall_jump(session)
    play_ripper1_to_hellway(session)
    # Match the low Hellway entry used by the next row's damage-boost line.
    ensure_morph(session)
    return session.state


def play_red_upper_space_jump(session: ControllerSession) -> SuperMetroidState:
    """Climb from around the Noob Bridge floor to the settled Hellway door."""
    label = "red_upper_space_jump"
    require_room(session, ROOM_RED_TOWER, label)
    state = session.state
    if not state.equipped_items & _ITEM_SPACE_JUMP or not 1000 <= state.samus_y <= 1330:
        raise ValueError(f"{label}: need Space Jump and the upper shaft entry")

    if state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_beam")
    unmorph(session)
    jump_held = False
    shooting_ceiling = False
    cleared_ceiling = False
    shots = 0
    for frame in range(900):
        state = session.state
        if state.door_transition or state.room_id == ROOM_HELLWAY:
            return wait_ordinary_room(session, ROOM_HELLWAY, settle_frames=320, label=label)
        cleared_ceiling |= state.samus_y <= 125
        if cleared_ceiling:
            buttons = ("RIGHT", "B", "X") if frame % 8 == 0 else ("RIGHT", "B")
        elif shooting_ceiling and state.samus_y <= 165:
            buttons = ("RIGHT", "A")
        elif shooting_ceiling:
            buttons = ("UP", "A", "X") if shots % 3 == 0 else ("UP", "A")
            shots += 1
        else:
            # Keep the spin aligned beneath the center ceiling blocks.
            direction = "RIGHT" if state.samus_x < 124 else "LEFT" if state.samus_x > 126 else ""
            buttons = (direction,) if direction else ()
            spin = state.pose in _SPACE_JUMP_POSES
            climbing = state.vertical_direction == 1
            if spin:
                # Release jump at the apex, then tap on the falling window.
                jump = climbing or (not jump_held and state.velocity_y >= 2)
            else:
                jump = not jump_held and (climbing or 120 <= state.samus_x <= 136)
            if jump:
                if not spin and not direction:
                    buttons = ("RIGHT",)
                buttons += ("A",)
            if 190 <= state.samus_y <= 222 and spin and climbing and state.velocity_y >= 5:
                buttons = ("UP", "A")
                shooting_ceiling = True
            jump_held = jump
        hold(session, 1, *buttons, reason=label)
    raise TimeoutError(f"{label}: failed to reach Hellway: {session.state}")


# Re-export for callers that import west runner from red_stack.
__all__ = [
    "play_prkd_red_tower_to_skree",
    "play_below_spazer_floor_to_west",
    "play_below_spazer_to_west",
    "play_bat_to_below_spazer",
    "play_east_to_warehouse",
    "play_glass_to_east",
    "play_red_tower_to_bat",
    "play_red_tower_to_warehouse",
    "play_west_to_glass",
]


def play_red_tower_to_bat(session: ControllerSession) -> SuperMetroidState:
    """Natural Noob-door spawn → Red Tower bottom → Bat Room ``0xA3DD``."""
    require_room(session, ROOM_RED_TOWER, "red_to_bat")
    unmorph(session)

    # Zigzag down the tall upper shaft.  x<=45 is intentional: switching at
    # x<=35 leaves Samus perched at x≈37/y≈1499.
    direction = "RIGHT"
    for _ in range(1600):
        state = session.state
        if state.samus_y >= 1600:
            break
        if state.samus_x >= 225:
            direction = "LEFT"
        elif state.samus_x <= 45:
            direction = "RIGHT"
        hold(session, 1, direction, "B", reason="red_upper_zigzag")
    else:
        raise TimeoutError(f"red_to_bat: upper descent stalled: {state}")
    settle_hold(session, 40, reason="red_floor_settle")

    # Open the temporary floor and cross it during the bomb timer.
    ensure_morph(session)
    for _ in range(100):
        state = session.state
        if 148 <= state.samus_x <= 152:
            break
        direction = "LEFT" if state.samus_x > 152 else "RIGHT"
        hold(session, 1, direction, reason="red_floor_bomb_position")
    hold(session, 2, "X", reason="red_floor_bomb")
    hold(session, 8, "LEFT", reason="red_floor_bomb_retreat")
    hold(session, 40, reason="red_floor_bomb_wait")
    for _ in range(180):
        state = hold(session, 1, "RIGHT", reason="red_floor_cross")
        if state.samus_y >= 1650:
            break
    else:
        raise TimeoutError(f"red_to_bat: timed floor crossing failed: {state}")

    for frame in range(500):
        buttons = ("LEFT", "X") if frame % 45 < 2 else ("LEFT",)
        state = hold(session, 1, *buttons, reason="red_tunnel_bomb_roll")
        if state.samus_y >= 1880:
            break
    else:
        raise TimeoutError(f"red_to_bat: upper tunnel descent stalled: {state}")

    for _ in range(300):
        state = hold(session, 1, "RIGHT", reason="red_tunnel_right")
        if state.samus_y >= 2090:
            break
    else:
        raise TimeoutError(f"red_to_bat: lower tunnel entry stalled: {state}")

    direction = "LEFT"
    for _ in range(600):
        state = session.state
        if state.samus_y >= 2440:
            break
        if state.samus_x >= 220:
            direction = "LEFT"
        elif state.samus_x <= 40:
            direction = "RIGHT"
        hold(session, 1, direction, reason="red_lower_zigzag")
    else:
        raise TimeoutError(f"red_to_bat: lower descent stalled: {state}")

    settle_hold(session, 40, reason="red_bottom_settle")
    unmorph(session)
    select_weapon(session, 0)
    for frame in range(420):
        phase = frame % 30
        if phase < 5:
            buttons = ("RIGHT", "B", "X")
        elif phase >= 21:
            buttons = ("RIGHT", "B", "A")
        else:
            buttons = ("RIGHT", "B")
        state = hold(session, 1, *buttons, reason="red_bottom_exit")
        if state.room_id == ROOM_BAT:
            break
    else:
        raise TimeoutError(f"red_to_bat: Bat Room door not reached: {state}")
    # Prefer a high left-sill settle (y<=125) so Bat→Below can use the short
    # natural run-up. Continuous door transitions sometimes linger and drop
    # Samus lower; LEFT brake helps, and bat_to_below_spazer also has a low
    # entry path if we still land around y~155.
    for frame in range(240):
        state = hold(session, 1, "LEFT", reason="red_to_bat_brake")
        if (
            state.room_id == ROOM_BAT
            and state.game_state == 8
            and state.door_transition == 0
            and frame > 8
            and state.samus_y <= 125
        ):
            return state
        if (
            state.room_id == ROOM_BAT
            and state.game_state == 8
            and state.door_transition == 0
            and frame > 40
            and state.velocity_y == 0
        ):
            # Grounded (possibly low left ledge) — hand off to bat_to_below.
            return state
    return wait_ordinary_room(session, ROOM_BAT, settle_frames=60, label="red_to_bat")

def play_bat_to_below_spazer(session: ControllerSession) -> SuperMetroidState:
    """Cross Bat Room's three dry platforms and enter Below Spazer.

    Two entry heights are supported:
    - High left sill (y<=125): natural door-exit glide + short run-up (pure
      anchors and continuous red→bat when the sill is secured).
    - Low left ledge (~y155) or mid-fall continuous tip: wait to ground, then
      a longer spin-jump reaches the first dry platform.
    """
    require_room(session, ROOM_BAT, "bat_to_below_spazer")
    unmorph(session)
    select_weapon(session, 0)

    state = session.state
    if state.samus_y > 125 or abs(state.velocity_y) > 0:
        for _ in range(60):
            state = hold(session, 1, reason="bat_land_wait")
            if state.velocity_y == 0 and state.pose in (
                1,
                2,
                25,
                26,
                27,
                28,
                137,
                138,
            ):
                break
        unmorph(session)

    if session.state.samus_y <= 125:
        # High sill — preserve a short door-exit glide then original timings.
        hold(session, 5, reason="bat_entry_glide")
        hold(session, 35, "RIGHT", "B", reason="bat_first_runup")
        hold(session, 60, "RIGHT", "B", "A", reason="bat_first_jump")
        settle_hold(session, 30, reason="bat_first_land")
    else:
        # Low left ledge / post-fall continuous entry.
        hold(session, 8, reason="bat_low_ready")
        hold(session, 15, "RIGHT", "B", reason="bat_low_runup")
        hold(session, 80, "RIGHT", "B", "A", reason="bat_low_jump")
        settle_hold(session, 40, reason="bat_low_land")

    state = session.state
    if not (state.samus_x >= 210 and state.samus_y <= 165):
        raise TimeoutError(
            f"bat_to_below_spazer: missed first platform: {state}"
        )

    hold(session, 8, "RIGHT", "B", reason="bat_second_runup")
    hold(session, 20, "RIGHT", "B", "A", reason="bat_second_jump")
    settle_hold(session, 80, reason="bat_second_land")
    state = session.state
    if not (330 <= state.samus_x <= 400 and state.samus_y <= 185):
        raise TimeoutError(f"bat_to_below_spazer: missed middle platform: {state}")

    hold(session, 48, "RIGHT", "B", "A", reason="bat_third_jump")
    settle_hold(session, 60, reason="bat_third_land")
    if session.state.samus_x < 400:
        raise TimeoutError(
            f"bat_to_below_spazer: missed right platform: {session.state}"
        )
    return play_run_shoot_exit(
        session,
        from_room=ROOM_BAT,
        to_room=ROOM_BELOW_SPAZER,
        direction="RIGHT",
        label="bat_to_below_spazer",
        run_frames=20,
        shoot_frames=4,
        spin_frames=30,
        hold_frames=240,
        settle_frames=260,
    )

def play_below_spazer_to_west(session: ControllerSession) -> SuperMetroidState:
    """Below Spazer → West Tunnel — **mainline K2.2 always collects Spazer**.

    Continuous spine hop. No floor skip, no Charge-only West bypass.

    * Spazer missing: :func:`~super_metroid.routes.kpdr.spazer.play_spazer_detour`
      (climb → Super door → collect → return → mid/floor → West).
    * Spazer held: :func:`~super_metroid.routes.kpdr.spazer.play_spazer_top_to_west`
      (top handoff → mid/floor → West).

    Spazer detour pure-green from floor (climb + morph-tunnel Super door +
    collect + return + West). Continuous dual with Spazer bit still pending
    STATUS promote (see ``docs/plan.md``).

    Fuse: West Tunnel ordinary → Glass → East → Warehouse.
    """
    require_room(session, ROOM_BELOW_SPAZER, "below_spazer_to_west")
    from super_metroid.routes.kpdr.spazer import play_spazer_detour

    return play_spazer_detour(session)

def _fast_arm_pump_corridor(
    session: ControllerSession,
    from_room: int,
    to_room: int,
    direction: str,
    cap_rc: tuple[int, int],
    *,
    label: str,
    settle_frames: int = 360,
) -> SuperMetroidState:
    """Unspin-shoot early, arm-pump sprint across a flat corridor, and enter the open door."""
    require_room(session, from_room, label)
    want_r = direction == "RIGHT"
    fired_at = -99
    for f in range(360):
        st = check_alive_and_room(session, (from_room, to_room), label=label)
        if st.room_id == to_room or st.game_state != 8 or st.door_transition:
            return wait_ordinary_room(session, to_room, settle_frames=settle_frames, label=label)
        if is_morph(st.pose) or st.pose in (39, 40, 55, 56):
            hold(session, 1, direction, "B", *(("UP",) if f % 2 == 0 else ()), reason=f"{label}_unmorph")
            continue
        if st.selected_item != 0:
            hold(session, 1, direction, "B", "Y", reason=f"{label}_beam")
            continue
        facing_ok = st.facing_right if want_r else st.facing_left
        if st.vertical_direction == 0 and not facing_ok:
            hold(session, 1, direction, reason=f"{label}_turn")
            continue
        cap_closed = read_room_tile_type(session.env, cap_rc[0], cap_rc[1]) == 12
        if st.movement_type == 3:
            if facing_ok and cap_closed:
                hold(session, 1, direction, "B", "X" if want_r else "R", reason=f"{label}_unspin")
            else:
                hold(session, 1, direction, "B", reason=f"{label}_spin")
            continue
        btns = [direction, "B"]
        if cap_closed and facing_ok and st.pose not in (19, 20, 105, 106, 107, 108, 157, 158) and f - fired_at >= 10:
            btns.append("X")
            fired_at = f
        elif st.vertical_direction == 0 and f % 2 == 0:
            if not (cap_closed and facing_ok and f - fired_at >= 9):
                btns.append("L")
        hold(session, 1, *btns, reason=label)
    raise TimeoutError(f"{label}: did not reach 0x{to_room:04X}: {session.state}")


def play_west_to_glass(session: ControllerSession) -> SuperMetroidState:
    """West Tunnel → Glass Tunnel."""
    return _fast_arm_pump_corridor(
        session, ROOM_WEST_TUNNEL, ROOM_GLASS, "RIGHT", (6, 14),
        label="west_to_glass", settle_frames=260,
    )

def play_glass_to_east(session: ControllerSession) -> SuperMetroidState:
    """Glass Tunnel → East Tunnel."""
    return play_run_shoot_exit(
        session,
        from_room=ROOM_GLASS,
        to_room=ROOM_EAST_TUNNEL,
        direction="RIGHT",
        label="glass_to_east",
        run_frames=80,
        shoot_frames=5,
        spin_frames=50,
        hold_frames=300,
        settle_frames=260,
    )

def play_east_to_warehouse(session: ControllerSession) -> SuperMetroidState:
    """East Tunnel → natural Warehouse Entrance spawn."""
    return _fast_arm_pump_corridor(
        session, ROOM_EAST_TUNNEL, ROOM_WAREHOUSE, "RIGHT", (22, 14),
        label="east_to_warehouse", settle_frames=900,
    )

def play_red_tower_to_warehouse(session: ControllerSession) -> SuperMetroidState:
    """Compose the verified controller-only Red Tower → Warehouse prefix."""
    play_red_tower_to_bat(session)
    play_bat_to_below_spazer(session)
    play_below_spazer_to_west(session)
    play_west_to_glass(session)
    play_glass_to_east(session)
    return play_east_to_warehouse(session)


# ---------------------------------------------------------------------------
# Post-Ridley Red Brinstar return (Warehouse -> Red Tower -> Crateria, r291..r304)
# ---------------------------------------------------------------------------


def _shoot_up_tile(
    session: ControllerSession,
    row: int,
    col: int,
    *,
    target_x: int,
    label: str,
    timeout: int = 140,
) -> None:
    """Align under ``(row, col)`` and fire beam UP until Bank $7F tile clears."""
    env = session.env
    for f in range(timeout):
        if read_room_tile_type(env, row, col) == 0:
            return
        st = session.state
        if is_morph(st.pose) or st.pose in CROUCH_POSES:
            stand_fully(session, label=f"{label}_stand")
            continue
        dx = target_x - st.samus_x
        if abs(dx) > 6:
            keys = moonwalk_steer(st, target_x, tol=6, dash=False)
            hold(session, 1, *keys, reason=f"{label}_align")
        else:
            jump = st.vertical_direction == 0 and (f % 18 < 6)
            fire = f % 4 == 1
            hold(session, 1, "UP", *(("A",) if jump else ()), *(("X",) if fire else ()), reason=f"{label}_up")
    raise TimeoutError(f"{label}: tile ({row},{col}) still 0x{read_room_tile_type(env, row, col):X}")


def _hop_west_corridor(
    session: ControllerSession,
    *,
    from_room: int,
    to_room: int,
    label: str,
    pit_ranges: tuple[tuple[int, int], ...],
    floor_jump_y: int,
    jump_peak_y: int,
    shoot_y: tuple[int, int],
) -> SuperMetroidState:
    """Sprint west across a corridor with floor gaps, hopping cleanly over pits."""
    require_room(session, from_room, label)
    ensure_beam_ready(session, label=label)
    jump_held = False
    shot_door = False
    for frame in range(420):
        st = check_alive_and_room(session, (from_room, to_room), label=label)
        if st.room_id == to_room or st.game_state != 8 or st.door_transition:
            return wait_ordinary_room(session, to_room, settle_frames=320, label=label)
        if st.vertical_direction == 0 and not st.facing_left:
            hold(session, 1, "LEFT", reason=f"{label}_turn")
            jump_held = False
            continue
        if st.vertical_direction == 0 and st.movement_type == 21:
            if st.samus_x <= 48 and shoot_y[0] <= st.samus_y <= shoot_y[1]:
                hold(session, 3, "RIGHT", reason=f"{label}_back")
                hold(session, 2, "LEFT", "X", reason=f"{label}_shot")
                shot_door = True
                continue
            hold(session, 2, "RIGHT", reason=f"{label}_unpin_t")
            hold(session, 4, "RIGHT", "B", "A", reason=f"{label}_unpin_j")
            jump_held = True
            continue
        # If very close to closed door (x<=42), fire beam immediately at door height.
        if st.samus_x <= 150 and shoot_y[0] <= st.samus_y <= shoot_y[1] and (
            (not shot_door and (st.vertical_direction == 0 or st.samus_x <= 56))
            or (st.vertical_direction == 0 and frame % 9 == 0)
            or (st.samus_x <= 40 and frame % 8 == 0)
        ):
            hold(session, 1, "LEFT", "B", "X", reason=f"{label}_cap")
            shot_door = True
            jump_held = False
            continue
        in_pit = any(lo <= st.samus_x <= hi for lo, hi in pit_ranges)
        need_up = st.samus_y > floor_jump_y
        if st.vertical_direction == 0:
            if st.movement_type != 1 and (in_pit or need_up):
                hold(session, 1, "LEFT", "B", reason=f"{label}_run")
                jump_held = False
                continue
            jump = (not jump_held) and (in_pit or need_up)
        elif st.movement_type == 3:
            jump = (st.vertical_direction == 1 and st.samus_y > jump_peak_y) or (
                need_up and st.vertical_direction == 2 and st.velocity_y >= 1 and not jump_held
            )
        else:
            jump = st.vertical_direction == 1 and st.samus_y > jump_peak_y
        hold(
            session, 1, "LEFT", "B",
            *(("A",) if jump else ()),
            reason=label,
        )
        jump_held = jump
    raise TimeoutError(f"{label}: timed out at ({session.state.samus_x},{session.state.samus_y})")


def play_warehouse_return_to_boyon(session: ControllerSession) -> SuperMetroidState:
    """Warehouse Entrance (0xA6A1 -> 0xCF80): finish elevator arrival and sprint west."""
    wait_elevator_arrival(session, ROOM_WAREHOUSE, label="warehouse_return")
    return run_corridor_to_door(
        session, ROOM_WAREHOUSE, ROOM_EAST_TUNNEL, "LEFT",
        label="warehouse_return", door_x=24, shoot_range=150,
    )


def play_boyon_return_to_tube(session: ControllerSession) -> SuperMetroidState:
    """Boyon Gate Hall lower tunnel (0xCF80 -> 0xCEFB): fast arm-pump sprint west."""
    return _fast_arm_pump_corridor(
        session, ROOM_EAST_TUNNEL, ROOM_GLASS, "LEFT", (22, 1),
        label="boyon_return", settle_frames=320,
    )


def play_maridia_tube_return(session: ControllerSession) -> SuperMetroidState:
    """Maridia Tube (0xCEFB -> 0xCF54): sprint west hopping the broken glass shaft."""
    return _hop_west_corridor(
        session,
        from_room=ROOM_GLASS,
        to_room=ROOM_WEST_TUNNEL,
        label="maridia_tube_return",
        pit_ranges=((148, 206),),
        floor_jump_y=396,
        jump_peak_y=330,
        shoot_y=(352, 412),
    )


def play_west_tube_return(session: ControllerSession) -> SuperMetroidState:
    """West Maridia Tube Tunnel (0xCF54 -> 0xA408): sprint west."""
    return run_corridor_to_door(
        session, ROOM_WEST_TUNNEL, ROOM_BELOW_SPAZER, "LEFT",
        label="west_tube_return", door_x=24, shoot_range=150,
    )


def play_below_spazer_return(session: ControllerSession) -> SuperMetroidState:
    """Below Spazer (0xA408 -> 0xA3DD): sprint west hopping the two floor pits."""
    return _hop_west_corridor(
        session,
        from_room=ROOM_BELOW_SPAZER,
        to_room=ROOM_BAT,
        label="below_spazer_return",
        pit_ranges=((300, 442), (68, 232)),
        floor_jump_y=396,
        jump_peak_y=360,
        shoot_y=(352, 412),
    )


def play_skree_boost_return(session: ControllerSession) -> SuperMetroidState:
    """Skree Boost Room (0xA3DD -> 0xA253): sprint west across pits into Red Tower."""
    return _hop_west_corridor(
        session,
        from_room=ROOM_BAT,
        to_room=ROOM_RED_TOWER,
        label="skree_boost_return",
        pit_ranges=((284, 434), (88, 236)),
        floor_jump_y=142,
        jump_peak_y=112,
        shoot_y=(96, 154),
    )


def play_red_tower_direct_to_hellway(session: ControllerSession) -> SuperMetroidState:
    """Red Tower (0xA253 -> 0xA2F7): direct bottom-to-top Space Jump climb skipping Skree loop."""
    label = "red_tower_direct"
    require_room(session, ROOM_RED_TOWER, label)
    if not (session.state.equipped_items & ITEM_SPACE_JUMP):
        raise RuntimeError(f"{label}: Space Jump required")
    ensure_beam_ready(session, label=label)
    env = session.env

    # 1. Climb lower shaft (r151 -> r107) through r119 c8..10 and r111 c5..6.
    if session.state.samus_y > 1680:
        fly_gates(
            session,
            [(148, 1890), (96, 1735), (148, 1720)],
            label=f"{label}_lower",
            fall_speed=1,
            x_tol=12,
            timeout=500,
            allowed_rooms=(ROOM_RED_TOWER,),
        )
        # 2. Break r104/r102 c9..10 shot blocks with upward Wave+Plasma beam (0 PB, 0 Supers!).
        if read_room_tile_type(env, 104, 9) != 0:
            _shoot_up_tile(session, 104, 9, target_x=152, label=f"{label}_r104")
        if read_room_tile_type(env, 102, 9) != 0:
            _shoot_up_tile(session, 102, 9, target_x=152, label=f"{label}_r102")
        fly_gates(
            session,
            [(152, 1605)],
            label=f"{label}_mid_gate",
            fall_speed=1,
            x_tol=10,
            allowed_rooms=(ROOM_RED_TOWER,),
        )

    # 3. Climb upper shaft (r98 -> r12) on a tightened near-vertical line around the GH crumble ledges.
    fly_gates(
        session,
        [
            (128, 1480),   # r95..98 c7..8 chimney
            (92, 1320),    # r88..89 c2..6
            (196, 1150),   # r74 c12..14
            (104, 1005),   # r65 c2..8
            (154, 855),    # r56 c9..10
            (100, 710),    # r47 c5..6
            (136, 565),    # r38 c7..10
            (126, 232),    # directly beneath r10 c7..8 ceiling shot blocks
        ],
        label=f"{label}_upper",
        fall_speed=1,
        x_tol=10,
        timeout=650,
        allowed_rooms=(ROOM_RED_TOWER,),
    )
    # 4. Break r10 c7/c8 while rising straight beneath c7..8 (zero shaft drop, bounded SJ recovery).
    jump_held = False
    shooting_ceil = False
    shots = 0
    for _ in range(420):
        st = check_alive_and_room(session, (ROOM_RED_TOWER, ROOM_HELLWAY), label=label)
        if st.room_id == ROOM_HELLWAY or st.door_transition:
            return wait_ordinary_room(session, ROOM_HELLWAY, settle_frames=320, label=label)
        if st.samus_y <= 125:
            break
        if shooting_ceil and st.samus_y <= 165:
            hold(session, 1, "RIGHT", "A", reason=f"{label}_r10_clear")
            continue
        if shooting_ceil:
            if st.vertical_direction == 2 or st.samus_y > 235:
                shooting_ceil = False
                jump_held = False
                continue
            btns = ("UP", "A", "X") if shots % 3 == 0 else ("UP", "A")
            shots += 1
            hold(session, 1, *btns, reason=f"{label}_r10_shoot")
            continue
        ceil_closed = read_room_tile_type(env, 10, 7) != 0 and read_room_tile_type(env, 10, 8) != 0
        target_x = 125 if ceil_closed else (120 if read_room_tile_type(env, 10, 7) == 0 else 135)
        direction = "RIGHT" if st.samus_x < target_x - 1 else "LEFT" if st.samus_x > target_x + 1 else ""
        btns = (direction,) if direction else ()
        spin = st.pose in _SPACE_JUMP_POSES
        rising = st.vertical_direction == 1
        if spin:
            jump = rising or (not jump_held and st.velocity_y >= 2)
        else:
            jump = not jump_held and (rising or abs(st.samus_x - target_x) <= 10)
        if jump:
            if not spin and not direction:
                btns = ("RIGHT",)
            btns = (*btns, "A")
        if (
            ceil_closed
            and 190 <= st.samus_y <= 222
            and 120 <= st.samus_x <= 130
            and spin
            and rising
            and st.velocity_y >= 5
        ):
            hold(session, 1, "UP", "A", reason=f"{label}_r10_trig")
            shooting_ceil = True
            shots = 0
            continue
        hold(session, 1, *btns, reason=f"{label}_r10_thread")
        jump_held = jump
    else:
        raise TimeoutError(f"{label}: failed r10 ceiling climb at ({session.state.samus_x},{session.state.samus_y})")
    return beam_door_exit(
        session,
        ROOM_HELLWAY,
        "RIGHT",
        label=label,
        shoot_y=(96, 152),
        keep_y=130,
        allowed_rooms=(ROOM_RED_TOWER, ROOM_HELLWAY),
    )


def play_hellway_direct(session: ControllerSession) -> SuperMetroidState:
    """Hellway (0xA2F7 -> 0xA322): fast Screw Attack east crossing to Caterpillar Room."""
    label = "hellway_direct"
    require_room(session, ROOM_HELLWAY, label)
    if not (session.state.equipped_items & ITEM_SPACE_JUMP):
        raise RuntimeError(f"{label}: Space Jump required")
    ensure_beam_ready(session, label=label)
    jump_held = False
    shot_door = False
    for frame in range(600):
        st = check_alive_and_room(session, (ROOM_HELLWAY, ROOM_CATERPILLAR), label=label)
        if st.room_id == ROOM_CATERPILLAR or st.game_state != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_CATERPILLAR, settle_frames=320, label=label)
        if st.vertical_direction == 0 and not st.facing_right:
            hold(session, 1, "RIGHT", reason=f"{label}_turn")
            jump_held = False
            continue
        if st.vertical_direction == 0 and st.movement_type == 21:
            if st.samus_x >= 720 and 96 <= st.samus_y <= 156:
                hold(session, 3, "LEFT", reason=f"{label}_back")
                hold(session, 2, "RIGHT", "X", reason=f"{label}_shot")
                shot_door = True
                continue
            hold(session, 2, "LEFT", reason=f"{label}_unpin_t")
            hold(session, 4, "LEFT", "B", "A", reason=f"{label}_unpin_j")
            jump_held = True
            continue
        if st.samus_x >= 635 and 96 <= st.samus_y <= 156 and (
            (not shot_door and (st.vertical_direction == 0 or st.samus_x >= 690))
            or (st.vertical_direction == 0 and st.samus_x >= 660 and frame % 10 == 0)
        ):
            hold(session, 1, "RIGHT", "B", "X", reason=f"{label}_cap")
            shot_door = True
            jump_held = False
            continue
        # Run on solid entry ledge (x<64) and exit floor (x>=612) to build full horizontal speed.
        need_up = st.samus_y > 134 and not (st.samus_x >= 612 and st.samus_y <= 144)
        if st.vertical_direction == 0:
            if st.movement_type != 1 or st.samus_x < 62:
                hold(session, 1, "RIGHT", "B", reason=f"{label}_run")
                jump_held = False
                continue
            jump = not jump_held and (need_up or 62 <= st.samus_x < 608)
        elif st.movement_type == 3:
            jump = (st.vertical_direction == 1 and st.samus_y > 108 and st.samus_x < 608) or (
                need_up and st.vertical_direction == 2 and st.velocity_y >= 1 and not jump_held
            )
        else:
            jump = False
        hold(session, 1, "RIGHT", "B", *(("A",) if jump else ()), reason=label)
        jump_held = jump
    raise TimeoutError(f"{label}: timed out at ({session.state.samus_x},{session.state.samus_y})")


def play_caterpillar_to_elevator(session: ControllerSession) -> SuperMetroidState:
    """Caterpillar Room (0xA322 -> 0x962A): Space Jump shaft climb + Red Brinstar elevator UP."""
    label = "caterpillar_to_elevator"
    require_room(session, ROOM_CATERPILLAR, label)
    if not (session.state.equipped_items & ITEM_SPACE_JUMP):
        raise RuntimeError(f"{label}: Space Jump required")
    ensure_beam_ready(session, label=label)
    fly_gates(
        session,
        [
            (112, 1265),
            (188, 1110),
            (188, 1015),
            (128, 885),
            (192, 685),
            (128, 685),
        ],
        label=f"{label}_climb",
        fall_speed=1,
        x_tol=12,
        timeout=500,
        allowed_rooms=(ROOM_CATERPILLAR,),
    )
    return board_elevator(
        session,
        ROOM_RED_BRINSTAR_ELEVATOR,
        pad_x=128,
        direction="UP",
        label=label,
    )


def play_red_elevator_to_crateria(session: ControllerSession) -> SuperMetroidState:
    """Red Brinstar Elevator Room (0x962A -> 0x948C): ride arrival, open ceiling cap, climb out."""
    label = "red_elevator_to_crateria"
    wait_elevator_arrival(session, ROOM_RED_BRINSTAR_ELEVATOR, label=label)
    ensure_beam_ready(session, label=label)
    # Climb around the r07 c6..9 overhead platform to the upper chamber beneath ceiling cap r02 c6..9.
    fly_gates(
        session,
        [(196, 86), (128, 86)],
        label=f"{label}_upper",
        fall_speed=1,
        x_tol=12,
        allowed_rooms=(ROOM_RED_BRINSTAR_ELEVATOR,),
    )
    if read_room_tile_type(session.env, 2, 6) != 0:
        _shoot_up_tile(session, 2, 6, target_x=128, label=f"{label}_cap")
    fly_gates(
        session,
        [(128, 16)],
        label=f"{label}_exit",
        fall_speed=1,
        x_tol=14,
        allowed_rooms=(ROOM_RED_BRINSTAR_ELEVATOR, ROOM_CRATERIA_KIHUNTER),
        stop_when=lambda s: s.room_id == ROOM_CRATERIA_KIHUNTER or s.game_state != 8 or bool(s.door_transition),
    )
    return wait_ordinary_room(session, ROOM_CRATERIA_KIHUNTER, settle_frames=340, label=label)


def play_red_tower_hellway_to_skree_maridia(
    session: ControllerSession,
    *,
    min_power_bombs: int = 2,
    min_supers: int = 4,
    min_exit_hp: int = 210,
    max_geega_frames: int = 14000,
    farm: bool = True,
) -> SuperMetroidState:
    """Red Tower Hellway descent (0xA253 -> 0xA3DD): Geega PB/HP farm + Wave floor clear + Sloaters HP fallback.

    ``farm=False`` skips the Geega pipe for a kit that needs nothing from it (PRKD row 70).
    """
    label, env = "red_tower_maridia_descent", session.env
    require_room(session, ROOM_RED_TOWER, label)
    ensure_beam_ready(session, label=label)
    _u16 = lambda ram, a: int(ram[a]) | (int(ram[a + 1]) << 8)

    # 1. Open r10 c7..8 shot blocks without freezing Ripper #1, then descend dodging Rippers to Geega ledge (y=1387).
    for f in range(260):
        st = check_alive_and_room(session, (ROOM_RED_TOWER,), label=label)
        if st.samus_y >= 170: break
        closed = read_room_tile_type(env, 10, 7) != 0 or read_room_tile_type(env, 10, 8) != 0
        if not closed or (abs(st.samus_x - 128) > 6 and st.vertical_direction == 0):
            hold(session, 1, *moonwalk_steer(st, 128, tol=4, dash=True), reason=f"{label}_r10")
        else:
            hold(session, 1, *(("A",) if st.vertical_direction == 0 else ("DOWN", *(("X",) if f % 4 == 0 else ()))), reason=f"{label}_r10s")
    else: raise TimeoutError(f"{label}: stalled at top r10 blocks ({session.state.samus_x},{session.state.samus_y})")

    for _ in range(460):
        st = check_alive_and_room(session, (ROOM_RED_TOWER,), label=label)
        if 1375 <= st.samus_y <= 1395 and st.vertical_direction == 0 and st.samus_x >= 180: break
        y, tx = st.samus_y, 128
        if y < 560:
            ram = env.get_ram()
            for slot in range(16):
                b = 0x0F78 + slot * 0x40
                if _u16(ram, b) == 0xD47F and -8 <= (_u16(ram, b + 6) - y) <= 80 and abs(_u16(ram, b + 2) - st.samus_x) <= 36:
                    tx = 160 if _u16(ram, b + 2) <= 128 else 96; break
        else: tx = 140 if y < 605 else 96 if y < 745 else 160 if y < 890 else 112 if y < 1035 else 216 if y < 1200 else 144 if y < 1295 else 192
        hold(session, 1, *moonwalk_steer(st, tx, tol=4, dash=True), reason=f"{label}_drop")
    else: raise TimeoutError(f"{label}: missed Geega ledge ({session.state.samus_x},{session.state.samus_y})")

    # 2. Farm Geega pipe (200, 1360) only to what Maridia spends before Botwoon E-Tank full heal.
    no_spazer = not (session.state.equipped_beams & 0x0004)
    want_pb = min_power_bombs if farm else 0
    if farm and no_spazer:
        from retro_harness.actions import snes_action
        from super_metroid.ram import parse_state as _parse_state
        act_aim, act_fire = snes_action("UP", "RIGHT"), snes_action("UP", "RIGHT", "X")
        want_s = min_supers
        for _ in range(90):
            st = check_alive_and_room(session, (ROOM_RED_TOWER,), label=label)
            want_e = min(max(min_exit_hp + 10, 220), st.max_health)
            want_m = min(10, st.max_missiles)
            if st.power_bombs >= want_pb and st.super_missiles >= want_s and st.health >= want_e and st.missiles >= want_m:
                break
            for _ in range(220):
                ram = env.get_ram()
                if _u16(ram, 0x0F78 + 10 * 0x40) == 0xF253 and _u16(ram, 0x0F78 + 10 * 0x40 + 6) <= 1368:
                    break
                hold(session, 1, "UP", "RIGHT", reason=f"{label}_geega_wait")
            snap = env.em.get_state()
            pb0, sup0, hp0, m0 = session.state.power_bombs, session.state.super_missiles, session.state.health, session.state.missiles
            best = (-1, 0, 12)
            for d in range(32):
                env.em.set_state(snap)
                for _ in range(d): env.step(act_aim)
                env.step(act_fire)
                for k in range(52):
                    env.step(act_aim)
                    st1 = _parse_state(env.get_ram())
                    dpb, dsup, dhp, dm = st1.power_bombs - pb0, st1.super_missiles - sup0, st1.health - hp0, st1.missiles - m0
                    if dpb > 0 or dsup > 0 or dhp > 0 or dm > 0:
                        sc = (1000 * dpb if pb0 < want_pb else 0) + (300 * dsup if sup0 < want_s else 0) + (dhp if hp0 < want_e else 0) + (15 * dm if m0 < want_m else 0)
                        if sc > best[0]: best = (sc, d, k + 1)
                        break
                if (pb0 < want_pb and best[0] >= 1000) or (pb0 >= want_pb and sup0 < want_s and best[0] >= 300) or (pb0 >= want_pb and sup0 >= want_s and hp0 < want_e and best[0] >= 20) or (pb0 >= want_pb and sup0 >= want_s and hp0 >= want_e and best[0] >= 30):
                    break
            env.em.set_state(snap)
            if best[1]: hold(session, best[1], "UP", "RIGHT", reason=f"{label}_geega_d")
            hold(session, 1, "UP", "RIGHT", "X", reason=f"{label}_geega")
            hold(session, max(best[2], 12), "UP", "RIGHT", reason=f"{label}_geega_grab")
    elif farm:
        prev_pb, dry, kills, prev_e10, wait_f = session.state.power_bombs, 0, 0, 0, 0
        for f in range(max_geega_frames):
            st = check_alive_and_room(session, (ROOM_RED_TOWER,), label=label)
            if st.power_bombs >= want_pb and st.super_missiles >= min_supers: break
            prev_pb, dry = (st.power_bombs, 0) if st.power_bombs > prev_pb else (prev_pb, dry + 1)
            e10 = _u16(env.get_ram(), 0x0F78 + 10 * 0x40)
            if prev_e10 == 0xF253 and e10 != 0xF253:
                kills += 1
                if dry >= 1400: wait_f = (kills * 7) % 19
            prev_e10 = e10
            shoot, wait_f = (False if wait_f > 0 else (((f + f // 61) % 7) < 3)), max(0, wait_f - 1)
            hold(session, 1, "UP", "RIGHT", *(("X",) if shoot else ()), reason=f"{label}_geega")
    if farm and (session.state.power_bombs < want_pb or session.state.super_missiles < min_supers):
        raise TimeoutError(
            f"{label}: Geega farm reached PB={session.state.power_bombs}/{want_pb} "
            f"S={session.state.super_missiles}/{min_supers}"
        )

    # 3. Drop to r102 mid-floor, clear r102..105 shot blocks with Wave+Spazer DOWN+X (0 PB), fall to y=2443.
    for _ in range(300):
        st = check_alive_and_room(session, (ROOM_RED_TOWER,), label=label)
        if st.samus_y >= 1605 and st.vertical_direction == 0: break
        hold(session, 1, *moonwalk_steer(st, 72 if st.samus_y < 1440 else (128 if st.samus_y < 1570 else 152), tol=4, dash=True), reason=f"{label}_mid")
    else: raise TimeoutError(f"{label}: mid-floor stalled ({session.state.samus_x},{session.state.samus_y})")
    for f in range(220):
        st = check_alive_and_room(session, (ROOM_RED_TOWER,), label=label)
        if st.samus_y >= 1705: break
        if not (148 <= st.samus_x <= 160) and st.vertical_direction == 0:
            hold(session, 1, *moonwalk_steer(st, 154, tol=3, dash=False), reason=f"{label}_salign")
        elif st.vertical_direction == 0: hold(session, 10, "A", reason=f"{label}_shop")
        else: hold(session, 1, *(("LEFT",) if st.samus_x > 158 else (("RIGHT",) if st.samus_x < 148 else ())), "DOWN", *(("X",) if f % 3 == 0 else ()), reason=f"{label}_sdown")
    else: raise TimeoutError(f"{label}: r102 shot floor stalled ({session.state.samus_x},{session.state.samus_y})")
    for _ in range(340):
        st = check_alive_and_room(session, (ROOM_RED_TOWER,), label=label)
        if st.samus_y >= 2425 and st.vertical_direction == 0: break
        if st.samus_y < 1930:
            tx = 96 if st.samus_y < 1800 else 144
            hold(session, 1, *(("LEFT",) if st.samus_x > tx + 3 else (("RIGHT",) if st.samus_x < tx - 3 else ())), reason=f"{label}_low")
        else:
            ram, dodge = env.get_ram(), ()
            for slot in range(16):
                b = 0x0F78 + slot * 0x40
                if _u16(ram, b) == 0xD47F and -16 <= (_u16(ram, b + 6) - st.samus_y) <= 96 and abs(_u16(ram, b + 2) - st.samus_x) <= 44:
                    dodge = ("RIGHT",) if (_u16(ram, b + 2) <= st.samus_x and st.samus_x < 200) or st.samus_x <= 52 else ("LEFT",); break
            hold(session, 1, *dodge, reason=f"{label}_fall")
    else: raise TimeoutError(f"{label}: bottom drop stalled ({session.state.samus_x},{session.state.samus_y})")

    # 4. Safe HP fallback: already-blue Sloaters Energy Recharge (0xA618, 0 Supers) if HP < min_exit_hp, then Skree exit.
    if session.state.health < min_exit_hp:
        for f in range(160):
            st = check_alive_and_room(session, (ROOM_RED_TOWER, _ROOM_SLOATERS_REFILL), label=label)
            if st.room_id == _ROOM_SLOATERS_REFILL or st.game_state != 8 or st.door_transition: break
            hold(session, 1, "LEFT", *(("B", *(("X",) if st.samus_x <= 120 and f % 6 == 0 else ())) if not (st.vertical_direction == 0 and st.facing_right) else ()), reason=f"{label}_re")
        wait_ordinary_room(session, _ROOM_SLOATERS_REFILL, settle_frames=300, label=label)
        for cond, btns, to in (
            (lambda s: s.samus_x <= 101, ("LEFT",), 140), (None, ("LEFT",), 36),
            (lambda s: s.health == s.max_health, ("X",), 240), (lambda s: s.samus_x >= 150, ("RIGHT",), 90),
            (lambda s: s.samus_y <= 112, ("A",), 60), (lambda s: s.samus_x >= 177, ("RIGHT",), 60),
        ):
            hold(session, to, *btns, reason=f"{label}_refill") if cond is None else hold_until(session, cond, *btns, timeout=to, reason=f"{label}_refill")
        beam_door_exit(session, ROOM_RED_TOWER, "RIGHT", label=f"{label}_rret", shoot_y=(96, 156), allowed_rooms=(_ROOM_SLOATERS_REFILL, ROOM_RED_TOWER))
    return beam_door_exit(session, ROOM_BAT, "RIGHT", label=f"{label}_skree", shoot_y=(2400, 2460), allowed_rooms=(ROOM_RED_TOWER, ROOM_BAT))


_R70_TOP_SHOT = 0x10002 + 2 * (10 * 16 + 7)
_R70_MID_SHOT_1 = 0x10002 + 2 * (102 * 16 + 9)
_R70_MID_SHOT_2 = 0x10002 + 2 * (104 * 16 + 9)
_R70_BOT_DOOR_CAP = 0x10002 + 2 * (150 * 16 + 14)


def _r70_start_moonfall(session: ControllerSession, label: str) -> bool:
    """Open r10 c7..8 on the run, brake right on the c9 lip, and trigger spinning moonfall."""
    from super_metroid.routes.skills.moonfall import is_moonfalling

    env = session.env
    for f in range(40):
        st = session.state
        if st.samus_y > 152:
            return False
        # Stop the run by x<=156 whether or not c7 is open yet: from full speed
        # Samus slides ~8px, and the moonwalk below needs her braked at x>=145.
        if st.samus_x <= 156:
            break
        btns = ["LEFT", "B"]
        if st.facing_left and st.samus_x <= 208:
            btns.append("L")
            # Spazer re-fires only every ~16f, and a down-left shot from the run
            # lands ~60px ahead: fire from x<=182 so the first shot hits c7..8.
            # Firing from x~205 hits the c9 lip, and the next shot (x~158) overshoots.
            if st.samus_x <= 182 and f % 2 == 0:
                btns.append("X")
        hold(session, 1, *btns, reason=f"{label}_r10_run")
    for f in range(22):
        st = session.state
        if st.samus_y > 152:
            return False
        opened = read_room_tile_type(env, 10, 7) == 0
        if opened and st.facing_right and st.velocity_x == 0 and st.samus_x >= 145:
            break
        if not opened and st.facing_left and st.samus_x >= 148:
            hold(session, 1, "L", *(("X",) if f % 2 == 0 else ()), reason=f"{label}_r10_shoot")
        else:
            hold(session, 1, "RIGHT", reason=f"{label}_r10_brake")
    st = session.state
    if st.samus_y > 152 or not st.facing_right or read_room_tile_type(env, 10, 7) != 0:
        return False
    hold(session, 1, "X", "L", reason=f"{label}_mf_aim")
    for _ in range(20):
        st = hold(session, 1, "LEFT", "X", "L", reason=f"{label}_mf_mw")
        if st.samus_x <= 145 or st.samus_y > 139:
            break
    hold(session, 1, "LEFT", "X", "L", "A", reason=f"{label}_mf_jump")
    hold(session, 2, "LEFT", "A", reason=f"{label}_mf_spin")
    hold(session, 9, "LEFT", reason=f"{label}_mf_clear")
    return is_moonfalling(session.state)


def _r70_clear_r102_r104(session: ControllerSession, label: str) -> None:
    """Break the r102 and r104 c9..10 shot blocks quickly and drop through to y>=1685."""
    env = session.env
    for f in range(160):
        st = session.state
        if st.samus_y >= 1685:
            return
        m1 = read_room_tile_type(env, 102, 9) != 0
        m2 = read_room_tile_type(env, 104, 9) != 0
        if not m1 and not m2:
            hold(session, 1, *moonwalk_steer(st, 148, tol=3, dash=True), reason=f"{label}_mid_drop")
            continue
        if st.vertical_direction == 0 and st.samus_y >= 1600:
            if not (146 <= st.samus_x <= 162):
                hold(session, 1, *moonwalk_steer(st, 154, tol=3, dash=True), reason=f"{label}_mid_align")
            else:
                hold(session, 3, "A", reason=f"{label}_mid_hop")
        else:
            if st.samus_x < 145:
                btns = ["RIGHT", "B"] if not st.facing_right else ["RIGHT", "B", "L", *(("X",) if f % 2 == 0 else ())]
                hold(session, 1, *btns, reason=f"{label}_mid_diag")
            else:
                steer = ("LEFT",) if st.samus_x > 156 else (("RIGHT",) if st.samus_x < 149 else ())
                hold(session, 1, *steer, "DOWN", *(("X",) if f % 2 == 0 else ()), reason=f"{label}_mid_down")
    raise TimeoutError(f"{label}: stalled clearing r102/r104 ({session.state.samus_x},{session.state.samus_y})")


def play_prkd_red_tower_to_skree(session: ControllerSession) -> SuperMetroidState:
    """PRKD row 70: fast r10 moonfall + searched descent down Red Tower to Skree Boost Room.

    Falls back to :func:`play_red_tower_hellway_to_skree_maridia` if the beam misses.
    """
    from super_metroid.routes.controller_common import is_morph
    from super_metroid.routes.skills.beam import BeamSpec, play_beam, play_door_leg, with_pumps

    label = "prkd_red_tower_to_skree"
    require_room(session, ROOM_RED_TOWER, label)
    if session.state.power_bombs < 1:
        print(f"[{label}] PB=0 entering Red Tower; farming 1 Geega PB for Maridia Tube", flush=True)
        return play_red_tower_hellway_to_skree_maridia(
            session, min_power_bombs=1, min_supers=0, min_exit_hp=0, farm=True
        )
    if is_morph(session.state.pose):
        unmorph(session)
    if int(session.state.selected_item) != 0:
        hold(session, 1, "LEFT", "B", "Y", reason=f"{label}_cancel_beam")
        if int(session.state.selected_item) != 0:
            select_weapon(session, 0)

    try:
        _r70_start_moonfall(session, label)
        st = session.state
        leg1 = BeamSpec(
            room=ROOM_RED_TOWER,
            guide=(
                (st.samus_x, st.samus_y),
                (136, 360),
                (120, 608),
                (96, 752),
                (156, 896),
                (132, 1040),
                (208, 1184),
                (96, 1408),
                (138, 1580),
            ),
            chords=("-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "L+B+A", "R+B+A"),
            goal="region",
            goal_x=(116, 164),
            goal_y=(1555, 1615),
            chunk=3,
            width=280,
            per_cell=32,
            tube=110.0,
            speed_weight=7.0,
            energy_weight=12.0,
            max_damage=10,
            max_frames=380,
            extra_frames=9,
            moonfall=True,
            smooth=True,
        )
        play_beam(session, leg1, label=f"{label}_top")
        st_m = session.state
        try:
            mid_spec = BeamSpec(
                room=ROOM_RED_TOWER,
                guide=((st_m.samus_x, st_m.samus_y), (154, 1612), (154, 1655), (144, 1705)),
                chords=(
                    "-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A",
                    "D", "D+X", "L+D+X", "R+D+X", "L+l+X", "R+l+X", "R+B+l+X", "X",
                ),
                goal="region",
                goal_x=(124, 176),
                goal_y=(1685, 1735),
                chunk=2,
                width=220,
                per_cell=26,
                tube=85.0,
                speed_weight=8.0,
                energy_weight=12.0,
                max_damage=10,
                max_frames=110,
                extra_frames=4,
                watch=((_R70_MID_SHOT_1, 0x1000), (_R70_MID_SHOT_2, 0x1000), (0x0CCE, 1)),
                reward=(
                    (_R70_MID_SHOT_1, 0x1000, 0, 120.0),
                    (_R70_MID_SHOT_2, 0x1000, 0, 180.0),
                ),
                moonfall=True,
                smooth=True,
            )
            play_beam(session, mid_spec, label=f"{label}_mid")
        except TimeoutError:
            _r70_clear_r102_r104(session, label)
        st = session.state
        leg2 = BeamSpec(
            room=ROOM_RED_TOWER,
            guide=(
                (st.samus_x, st.samus_y),
                (96, 1776),
                (152, 1904),
                (168, 2200),
                (204, 2410),
                (242, 2425),
            ),
            chords=with_pumps(("-", "L", "R", "L+B", "R+B", "A", "R+A", "R+B+A", "U", "R+X", "R+B+X", "R+B+A+X", "X")),
            goal="door",
            goal_x=(215, 256),
            goal_y=(2390, 2460),
            chunk=3,
            width=260,
            per_cell=30,
            tube=115.0,
            speed_weight=7.0,
            energy_weight=12.0,
            max_damage=10,
            max_frames=260,
            extra_frames=6,
            moonfall=True,
            watch=((_R70_BOT_DOOR_CAP, 0x1000), (0x0B64, 8)),
            reward=((_R70_BOT_DOOR_CAP, 0x1000, 8, 80.0), (_R70_BOT_DOOR_CAP, 0x1000, 0, 180.0)),
            smooth=True,
        )
        return play_door_leg(session, (leg2,), dest=ROOM_BAT, label=f"{label}_bot", keep=2, settle_frames=260)
    except TimeoutError as exc:
        print(f"[{label}] fast drop failed ({exc}); falling back", flush=True)
        return play_red_tower_hellway_to_skree_maridia(
            session, min_power_bombs=0, min_supers=0, min_exit_hp=0, farm=False)
