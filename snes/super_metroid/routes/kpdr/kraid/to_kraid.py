"""Warehouse → Zeela → Kihunter → Baby Kraid → Kraid."""

from __future__ import annotations

from super_metroid.ram import SuperMetroidState
from super_metroid.routes.controller_common import (
    POSE_WALL_LATCH,
    ensure_morph,
    hold,
    hold_until,
    play_run_shoot_exit,
    require_room,
    select_weapon,
    settle_hold,
    unmorph,
    wait_ordinary_room,
)
from super_metroid.routes.kpdr.rooms import (
    ITEM_HI_JUMP,
    ROOM_BABY_KRAID,
    ROOM_BAT,
    ROOM_BELOW_SPAZER,
    ROOM_BIG_PINK,
    ROOM_BUSINESS,
    ROOM_EAST_TUNNEL,
    ROOM_GHZ,
    ROOM_GLASS,
    ROOM_HJ,
    ROOM_HJ_SHAFT,
    ROOM_KRAID,
    ROOM_KRAID_EYE,
    ROOM_NOOB,
    ROOM_RED_TOWER,
    ROOM_WAREHOUSE,
    ROOM_WAREHOUSE_KIHUNTER,
    ROOM_WEST_TUNNEL,
    ROOM_ZEELA,
)
from super_metroid.routes.runtime import ControllerSession
from super_metroid.routes.skills.beam import BeamSpec, play_beam

from super_metroid.routes.kpdr.kraid.collect_hijump import play_warehouse_to_hijump
from super_metroid.routes.kpdr.kraid.return_hijump import play_hijump_to_warehouse
from super_metroid.routes.kpdr.kraid.warehouse_stack import play_warehouse_wall_to_lower_lip

def play_warehouse_to_zeela_with_hijump(
    session: ControllerSession,
) -> SuperMetroidState:
    """Open Warehouse Super stack, Hi-Jump to the ledge, and enter Zeela."""
    play_warehouse_wall_to_lower_lip(session)
    unmorph(session)
    select_weapon(session, 0)
    settle_hold(session, 12, reason="warehouse_hj_release")
    for _ in range(120):
        if session.state.samus_x <= 445:
            break
        hold(session, 1, "LEFT", reason="warehouse_hj_backoff")
    hold(session, 5, "RIGHT", reason="warehouse_hj_brake")
    settle_hold(session, 8, reason="warehouse_hj_jump_release")
    for frame in range(180):
        buttons = ("A",) if frame < 25 else ("RIGHT", "B", "A")
        state = hold(session, 1, *buttons, reason="warehouse_hj_climb")
        if state.samus_x >= 720 and state.samus_y <= 160:
            break
    settle_hold(session, 30, reason="warehouse_hj_door_settle")
    unmorph(session)
    select_weapon(session, 0)
    hold(session, 3, "RIGHT", reason="warehouse_face_zeela")
    settle_hold(session, 3, reason="warehouse_face_zeela_release")
    hold(session, 2, "RIGHT", "X", reason="warehouse_zeela_door_shot")
    settle_hold(session, 30, reason="warehouse_zeela_door_open")
    for _ in range(420):
        state = hold(session, 1, "RIGHT", "B", "A", reason="warehouse_enter_zeela")
        if state.room_id == ROOM_ZEELA:
            break
    else:
        raise TimeoutError(f"warehouse_to_zeela: {state}")
    return wait_ordinary_room(
        session, ROOM_ZEELA, settle_frames=280, label="warehouse_to_zeela"
    )


def play_warehouse_to_zeela_without_hijump(
    session: ControllerSession,
) -> SuperMetroidState:
    """Roll under the Super blocks, then kick up to the east ledge."""
    label = "warehouse_direct"
    require_room(session, ROOM_WAREHOUSE, label)
    hold_until(session, lambda s: s.samus_x >= 160, "RIGHT", "B", reason=label)
    hold(session, 12, reason=label)
    hold(session, 10, "DOWN", reason=label)
    select_weapon(session, 2)
    hold(session, 1, "X", reason=label)
    hold(session, 39, reason=label)
    hold(session, 2, "Y", reason=label)
    hold(session, 2, "DOWN", reason=label)
    hold_until(session, lambda s: s.samus_x >= 349, "RIGHT", reason=label)
    hold(session, 35, reason=label)
    hold(session, 1, "UP", reason=label)
    hold(session, 13, reason=label)

    # The small shelf above the pit floor gives the run-up for the wall jump.
    hold_until(
        session, lambda s: s.vertical_direction == 0 and 245 <= s.samus_y <= 255,
        "LEFT", "B", "A", reason=label,
    )
    hold(session, 12, reason=label)
    hold_until(session, lambda s: s.samus_x >= 321, "RIGHT", "B", timeout=24, reason=label)
    hold_until(
        session, lambda s: s.samus_x >= 451 and s.vertical_direction == 2,
        "RIGHT", "B", "A", timeout=90, reason=label,
    )
    hold(session, 2, "LEFT", reason=label)
    kick = hold(session, 1, "LEFT", "A", "B", reason=label)
    if kick.pose != POSE_WALL_LATCH or kick.vertical_direction != 1:
        raise RuntimeError(f"{label}: east ledge wall jump missed: {kick}")
    hold_until(
        session, lambda s: s.samus_x >= 484 and s.samus_y <= 155,
        "RIGHT", "A", "B", timeout=65, reason=label,
    )

    for frame in range(460):
        state = session.state
        if state.room_id == ROOM_ZEELA and state.game_state == 8 and not state.door_transition:
            return state
        buttons = ("RIGHT", "B")
        if state.samus_x >= 677:
            buttons += ("A",)
            if frame % 6 == 0:
                buttons += ("X",)
        hold(session, 1, *buttons, reason=label)
    raise TimeoutError(f"{label}: Zeela door did not settle: {session.state}")


def play_zeela_to_kihunter(session: ControllerSession) -> SuperMetroidState:
    """Warehouse Zeela Room top-left → upper door to Kihunter room."""
    require_room(session, ROOM_ZEELA, "zeela_to_kihunter")
    unmorph(session)
    select_weapon(session, 0)
    settle_hold(session, 10, reason="zeela_entry_release")
    hold(session, 10, "A", reason="zeela_first_drop_jump")
    hold(session, 1, "DOWN", reason="zeela_first_drop_aim")
    hold(session, 2, "X", reason="zeela_first_drop_shot")
    settle_hold(session, 80, reason="zeela_first_drop")
    ensure_morph(session)
    for _ in range(300):
        state = hold(session, 1, "RIGHT", reason="zeela_middle_roll")
        if state.samus_x >= 105 and state.samus_y >= 325:
            break
    unmorph(session)
    settle_hold(session, 30, reason="zeela_middle_land")
    select_weapon(session, 0)
    hold(session, 8, "A", reason="zeela_second_drop_jump")
    hold(session, 1, "DOWN", reason="zeela_second_drop_aim")
    hold(session, 2, "X", reason="zeela_second_drop_shot")
    for _ in range(180):
        state = hold(session, 1, "LEFT", reason="zeela_second_drop")
        if state.samus_y >= 395:
            break
    settle_hold(session, 40, reason="zeela_bottom_land")
    ensure_morph(session)
    for frame in range(700):
        buttons = ("RIGHT", "X") if frame % 45 < 2 else ("RIGHT",)
        state = hold(session, 1, *buttons, reason="zeela_bottom_bomb_roll")
        if state.samus_x >= 400:
            break
    else:
        raise TimeoutError(f"zeela_to_kihunter: tunnel stalled: {state}")
    unmorph(session)
    settle_hold(session, 40, reason="zeela_up_door_stand")
    select_weapon(session, 0)
    hold(session, 2, "UP", reason="zeela_up_door_aim")
    hold(session, 2, "UP", "X", reason="zeela_up_door_shot")
    settle_hold(session, 35, reason="zeela_up_door_open")
    for _ in range(400):
        state = hold(session, 1, "A", reason="zeela_enter_kihunter")
        if state.room_id == ROOM_WAREHOUSE_KIHUNTER:
            break
    else:
        raise TimeoutError(f"zeela_to_kihunter: up door failed: {state}")
    return wait_ordinary_room(
        session,
        ROOM_WAREHOUSE_KIHUNTER,
        settle_frames=280,
        label="zeela_to_kihunter",
    )

def play_kihunter_to_baby_kraid(session: ControllerSession) -> SuperMetroidState:
    """Drop through the Warehouse Kihunter floor and take the lower door."""
    require_room(session, ROOM_WAREHOUSE_KIHUNTER, "kihunter_to_baby")
    settle_hold(session, 80, reason="kihunter_entry_floor")
    unmorph(session)
    select_weapon(session, 0)
    for _ in range(300):
        if session.state.samus_x >= 350:
            break
        hold(session, 1, "RIGHT", "B", reason="kihunter_drop_position")
    hold(session, 6, "LEFT", reason="kihunter_drop_brake")
    settle_hold(session, 10, reason="kihunter_drop_settle")
    hold(session, 3, "RIGHT", reason="kihunter_drop_exact")
    hold(session, 2, "LEFT", reason="kihunter_drop_exact_brake")
    settle_hold(session, 10, reason="kihunter_drop_exact_settle")
    ensure_morph(session)
    hold(session, 2, "X", reason="kihunter_floor_bomb")
    settle_hold(session, 55, reason="kihunter_floor_bomb_wait")
    hold(session, 2, "X", reason="kihunter_floor_bomb2")
    for _ in range(180):
        state = hold(session, 1, reason="kihunter_floor_drop")
        if state.samus_y >= 310:
            break
    ensure_morph(session)
    for _ in range(160):
        state = hold(session, 1, "LEFT", reason="kihunter_shaft_align")
        if state.samus_y >= 350:
            break
    for _ in range(360):
        state = hold(session, 1, "RIGHT", reason="kihunter_lower_roll")
        if state.samus_x >= 470:
            break
    unmorph(session)
    select_weapon(session, 0)
    for frame in range(500):
        buttons = ("RIGHT", "B", "X") if frame % 25 < 5 else ("RIGHT", "B", "A")
        state = hold(session, 1, *buttons, reason="kihunter_enter_baby")
        if state.room_id == ROOM_BABY_KRAID:
            break
    else:
        raise TimeoutError(f"kihunter_to_baby: {state}")
    return wait_ordinary_room(
        session, ROOM_BABY_KRAID, settle_frames=280, label="kihunter_to_baby"
    )

def _baby_kraid_sweep(
    session: ControllerSession,
    direction: str,
    target_x: int,
    *,
    limit: int,
    label: str,
) -> None:
    for frame in range(limit):
        phase = frame % 24
        if phase < 3:
            buttons = (direction, "X")
        elif phase >= 14:
            buttons = (direction, "B", "A")
        else:
            buttons = (direction, "B")
        state = hold(session, 1, *buttons, reason=label)
        if direction == "RIGHT" and state.samus_x >= target_x:
            return
        if direction == "LEFT" and state.samus_x <= target_x:
            return
    raise TimeoutError(f"{label}: {session.state}")

def play_baby_kraid_to_eye(session: ControllerSession) -> SuperMetroidState:
    """Kill the three pirates and Mini-Kraid, then take the right gray door."""
    require_room(session, ROOM_BABY_KRAID, "baby_kraid_to_eye")
    settle_hold(session, 100, reason="baby_kraid_entry_floor")
    unmorph(session)
    select_weapon(session, 2)
    _baby_kraid_sweep(session, "RIGHT", 1490, limit=1700, label="baby_kraid_forward")
    if session.state.enemies_killed < session.state.num_enemies:
        _baby_kraid_sweep(session, "LEFT", 50, limit=1900, label="baby_kraid_cleanup")
    _baby_kraid_sweep(session, "RIGHT", 1490, limit=1900, label="baby_kraid_return")
    for _ in range(600):
        state = hold(session, 1, "RIGHT", "B", "A", reason="baby_kraid_enter_eye")
        if state.room_id == ROOM_KRAID_EYE:
            break
    else:
        raise TimeoutError(f"baby_kraid_to_eye: gray door failed: {state}")
    return wait_ordinary_room(
        session, ROOM_KRAID_EYE, settle_frames=300, label="baby_kraid_to_eye"
    )

def play_eye_to_kraid(session: ControllerSession) -> SuperMetroidState:
    """Cross Kraid Eye Door Room and open the eye door with Supers."""
    require_room(session, ROOM_KRAID_EYE, "eye_to_kraid")
    settle_hold(session, 100, reason="kraid_eye_entry_floor")
    unmorph(session)
    select_weapon(session, 2)
    for frame in range(1800):
        phase = frame % 28
        if phase < 3:
            buttons = ("RIGHT", "X")
        elif phase >= 16:
            buttons = ("RIGHT", "B", "A")
        else:
            buttons = ("RIGHT", "B")
        state = hold(session, 1, *buttons, reason="kraid_eye_run")
        if state.room_id == ROOM_KRAID:
            break
    else:
        raise TimeoutError(f"eye_to_kraid: eye door failed: {state}")
    return wait_ordinary_room(
        session, ROOM_KRAID, settle_frames=340, label="eye_to_kraid"
    )

def play_kraid_entry_to_varia(session: ControllerSession) -> SuperMetroidState:
    """From Kraid-room doorway entry: fight → rear door → real Varia PLM.

    Boss-only policy (``combat.kraid.play_kraid_fight_to_varia``). Not continuous
    evidence until composed after natural ``play_eye_to_kraid`` on the power-on
    KPDR chain.
    """
    from super_metroid.combat.kraid import (  # local import avoids route↔combat cycle
        play_kraid_fight_to_varia,
    )

    require_room(session, ROOM_KRAID, "kraid_entry_to_varia")
    evidence = play_kraid_fight_to_varia(session)
    if evidence.fight.outcome != "kraid_defeated":
        raise RuntimeError(
            f"kraid_entry_to_varia: fight failed ({evidence.fight.outcome}): "
            f"{session.state}"
        )
    if evidence.varia.outcome != "varia_collected":
        raise RuntimeError(
            f"kraid_entry_to_varia: Varia failed ({evidence.varia.outcome}): "
            f"{session.state}"
        )
    return session.state

def play_warehouse_to_kraid_with_hijump(
    session: ControllerSession,
) -> SuperMetroidState:
    """Natural Warehouse anchor with Hi-Jump → natural Kraid-room entry."""
    if not session.state.collected_items & ITEM_HI_JUMP:
        raise RuntimeError("warehouse_to_kraid_with_hijump: Hi-Jump not collected")
    play_warehouse_to_zeela_with_hijump(session)
    play_zeela_to_kihunter(session)
    play_kihunter_to_baby_kraid(session)
    play_baby_kraid_to_eye(session)
    return play_eye_to_kraid(session)

def play_warehouse_hijump_kraid(session: ControllerSession) -> SuperMetroidState:
    """Composed safer route: Warehouse → Hi-Jump → Warehouse → Kraid."""
    play_warehouse_to_hijump(session)
    play_hijump_to_warehouse(session)
    return play_warehouse_to_kraid_with_hijump(session)


def play_eye_to_kraid_no_hijump(session: ControllerSession) -> SuperMetroidState:
    """Cross Kraid Eye Door Room without Hi-Jump and open the eye with one Super."""
    from super_metroid.ram import read_wram_u16

    label = "eye_to_kraid_no_hijump"
    require_room(session, ROOM_KRAID_EYE, label)
    if session.state.super_missiles < 1:
        raise RuntimeError(f"{label}: need at least one Super for the eye door")
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_beam")

    # Cross the three pillars hitlessly from the settled left doorway (39, 395).
    hold(session, 2, "X", reason=f"{label}_clear_shot")
    hold(session, 11, reason=f"{label}_settle")
    hold(session, 5, "RIGHT", reason=f"{label}_step")
    hold(session, 12, "RIGHT", "B", reason=f"{label}_run1")
    hold(session, 56, "RIGHT", "B", "A", reason=f"{label}_jump1")
    hold(session, 1, "RIGHT", "B", reason=f"{label}_land1")
    hold(session, 4, "RIGHT", reason=f"{label}_step2")
    hold(session, 12, "RIGHT", "A", reason=f"{label}_jump2")
    hold(session, 37, "RIGHT", reason=f"{label}_run2")
    hold(session, 3, "A", reason=f"{label}_hop3a")
    hold(session, 4, "RIGHT", "A", reason=f"{label}_hop3b")
    hold(session, 26, "RIGHT", "B", reason=f"{label}_run3")
    hold(session, 28, reason=f"{label}_brake3")
    hold(session, 12, "RIGHT", "B", "A", reason=f"{label}_jump4")
    hold_until(
        session,
        lambda s: s.samus_x >= 423 and s.velocity_y == 0 and s.vertical_direction == 0,
        "RIGHT",
        "B",
        timeout=60,
        reason=f"{label}_pillar_base",
    )

    # Select Supers, hop onto the eye-door platform, and shoot when the eye is open.
    select_weapon(session, 2)
    hold(session, 6, "A", reason=f"{label}_ledge_jump")
    hold(session, 16, "RIGHT", "B", reason=f"{label}_ledge_land")
    for _ in range(30):
        st = session.state
        if st.pose == 1 and st.velocity_y == 0:
            break
        hold(session, 1, reason=f"{label}_ledge_stand")

    # Find the eye-door PLM slot (0xDB56) and fire 1 Super when open (0xD846).
    eye_slot = next(
        (slot for slot in range(40) if read_wram_u16(session.env, 0x1C37 + slot * 2) == 0xDB56),
        None,
    )
    start_supers = session.state.super_missiles
    for _ in range(220):
        if eye_slot is None or read_wram_u16(session.env, 0x1D27 + eye_slot * 2) == 0xD846:
            hold(session, 1, "RIGHT", reason=f"{label}_face_eye")
            hold(session, 2, "RIGHT", "X", reason=f"{label}_fire_super")
            if session.state.super_missiles < start_supers:
                break
        hold(session, 1, reason=f"{label}_wait_eye")

    # Wait for the eye to die (PLM instr >= 0xD870 or slot cleared), then open blue shell.
    for _ in range(60):
        if eye_slot is None:
            break
        pid = read_wram_u16(session.env, 0x1C37 + eye_slot * 2)
        instr = read_wram_u16(session.env, 0x1D27 + eye_slot * 2)
        if pid != 0xDB56 or instr >= 0xD870:
            break
        hold(session, 1, reason=f"{label}_eye_die")

    hold(session, 1, "Y", reason=f"{label}_beam_reset")
    for frame in range(360):
        st = session.state
        if st.room_id == ROOM_KRAID and st.game_state == 8 and not st.door_transition:
            return st
        if st.room_id == ROOM_KRAID or st.door_transition:
            hold(session, 1, reason=f"{label}_settle_kraid")
            continue
        keys = ("RIGHT", "B", "X") if frame % 8 == 0 else ("RIGHT", "B")
        hold(session, 1, *keys, reason=f"{label}_enter_kraid")
    raise TimeoutError(f"{label}: Kraid room did not settle: {session.state}")


def play_kihunter_return_no_hijump(session: ControllerSession) -> SuperMetroidState:
    """Return through Warehouse Kihunter Room (0xA4DA -> 0xA471) via WJ + IBJ."""
    label = "kihunter_return_no_hijump"
    require_room(session, ROOM_WAREHOUSE_KIHUNTER, label)
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_beam")

    # Run left to the lower shaft corner and wall-jump right onto the (379, 299) ledge.
    hold_until(
        session,
        lambda s: s.samus_x <= 390 and s.samus_y >= 390,
        "LEFT",
        "B",
        timeout=90,
        reason=f"{label}_approach",
    )
    hold_until(
        session,
        lambda s: s.samus_x <= 359 and s.samus_y <= 345,
        "LEFT",
        "B",
        "A",
        timeout=50,
        reason=f"{label}_wall_jump_in",
    )
    hold(session, 2, "RIGHT", reason=f"{label}_wj_latch")
    hold(session, 1, "RIGHT", "A", "B", reason=f"{label}_wj_kick")
    hold_until(
        session,
        lambda s: s.samus_x >= 365 and s.samus_y <= 305 and s.velocity_y == 0 and s.vertical_direction == 0,
        "RIGHT",
        "B",
        "A",
        timeout=65,
        reason=f"{label}_ledge_land",
    )

    # Morph under the 1-tile shaft at (379, 313) and IBJ cleanly up to y <= 185.
    hold(session, 2, "DOWN", reason=f"{label}_m1")
    hold(session, 2, reason=f"{label}_m1s")
    hold(session, 2, "DOWN", reason=f"{label}_m2")
    hold(session, 4, reason=f"{label}_m2s")
    hold_until(
        session,
        lambda s: s.samus_x >= 379 and s.samus_y >= 310,
        "RIGHT",
        timeout=45,
        reason=f"{label}_shaft_align",
    )

    bomb_frames = {0, 1, 45, 46}
    for k in range(1, 20):
        bf = 45 + k * 26
        bomb_frames.add(bf)
        bomb_frames.add(bf + 1)
    for frame in range(460):
        if session.state.samus_y <= 185:
            break
        if frame in bomb_frames:
            hold(session, 1, "X", reason=f"{label}_ibj_bomb")
        else:
            hold(session, 1, reason=f"{label}_ibj_wait")
    else:
        raise TimeoutError(f"{label}: IBJ shaft climb failed: {session.state}")

    # Roll left to the floor hatch at x=145, bomb it open, and drop into Zeela Room.
    hold_until(
        session,
        lambda s: s.samus_x <= 150 and s.samus_y >= 180,
        "LEFT",
        timeout=190,
        reason=f"{label}_roll_to_hatch",
    )
    for frame in range(360):
        st = session.state
        if st.room_id == ROOM_ZEELA and st.game_state == 8 and not st.door_transition:
            return st
        if st.room_id != ROOM_WAREHOUSE_KIHUNTER or st.door_transition:
            hold(session, 1, reason=f"{label}_settle_zeela")
        elif st.samus_x > 148:
            hold(session, 1, "LEFT", reason=f"{label}_hatch_l")
        elif st.samus_x < 142:
            hold(session, 1, "RIGHT", reason=f"{label}_hatch_r")
        else:
            hold(session, 1, "X" if frame % 40 < 2 else "DOWN", reason=f"{label}_hatch_bomb")
    raise TimeoutError(f"{label}: Zeela room did not settle: {session.state}")


def play_zeela_return_no_hijump(session: ControllerSession) -> SuperMetroidState:
    """Climb Warehouse Zeela Room (0xA471 -> 0xA6A1) without Hi-Jump via wall kick."""
    label = "zeela_return_no_hijump"
    require_room(session, ROOM_ZEELA, label)
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_beam")
    if session.state.super_missiles < session.state.max_super_missiles:
        hold(session, 3, reason=f"{label}_drop_align")

    # Hop up the right-side steps to the (50, 219) shelf below the top-left door.
    hold(session, 20, "RIGHT", "B", reason=f"{label}_step1")
    hold(session, 4, "RIGHT", "B", "A", reason=f"{label}_jump1a")
    hold(session, 19, "RIGHT", "A", reason=f"{label}_jump1b")
    hold(session, 10, "RIGHT", reason=f"{label}_land1")
    hold(session, 6, reason=f"{label}_settle1")
    hold(session, 16, "A", reason=f"{label}_jump2a")
    hold(session, 7, "LEFT", "A", reason=f"{label}_jump2b")
    hold(session, 11, "LEFT", "A", "X", reason=f"{label}_jump2_shot")
    hold(session, 15, "LEFT", "X", reason=f"{label}_land2_shot")
    hold(session, 5, "LEFT", reason=f"{label}_land2")
    hold(session, 1, "LEFT", "X", reason=f"{label}_clear_shot")
    hold(session, 5, "UP", "LEFT", "X", reason=f"{label}_up_shot1")
    hold(session, 5, "UP", "LEFT", reason=f"{label}_up_move1")
    hold(session, 9, "UP", "LEFT", "X", reason=f"{label}_up_shot2")
    hold(session, 4, "UP", "LEFT", reason=f"{label}_up_move2")
    hold(session, 4, "UP", "LEFT", "A", reason=f"{label}_hop3a")
    hold(session, 7, "LEFT", "A", reason=f"{label}_hop3b")
    hold(session, 22, "LEFT", reason=f"{label}_shelf_land")
    # Clear the ceiling shot blocks and both Zeelas above the shelf, then wall-kick up.
    hold(session, 1, "UP", "LEFT", reason=f"{label}_ceil_aim1")
    hold(session, 1, "UP", reason=f"{label}_ceil_aim2")
    for shots, gap in ((6, 4), (7, 2), (6, 3), (6, 3), (13, 4), (6, 3)):
        hold(session, shots, "UP", "X", reason=f"{label}_ceil_shot")
        hold(session, gap, "UP", reason=f"{label}_ceil_gap")
    hold(session, 15, reason=f"{label}_stand_settle")

    # Step right slightly, turn left, spin-jump into x=37, wall-kick to the top-left door.
    hold(session, 10, "RIGHT", reason=f"{label}_wj_step")
    hold(session, 3, "LEFT", "B", reason=f"{label}_wj_turn")
    hold_until(
        session,
        lambda s: s.samus_x <= 38 and s.samus_y <= 178,
        "LEFT",
        "B",
        "A",
        timeout=45,
        reason=f"{label}_wj_wall",
    )
    hold(session, 2, "RIGHT", reason=f"{label}_wj_latch")
    hold(session, 1, "RIGHT", "A", "B", reason=f"{label}_wj_kick")
    for frame in range(260):
        st = session.state
        if st.room_id == ROOM_WAREHOUSE and st.game_state == 8 and not st.door_transition:
            return st
        if st.room_id == ROOM_WAREHOUSE or st.door_transition:
            hold(session, 1, reason=f"{label}_settle_wh")
        elif frame < 4:
            hold(session, 1, "RIGHT", "B", "A", reason=f"{label}_wj_rise")
        elif frame < 22:
            hold(session, 1, "LEFT", "B", "A", reason=f"{label}_wj_steer")
        else:
            keys = ("LEFT", "B", "X") if frame % 6 == 0 else ("LEFT", "B")
            hold(session, 1, *keys, reason=f"{label}_enter_wh")
    raise TimeoutError(f"{label}: Warehouse room did not settle: {session.state}")


def play_warehouse_etank(session: ControllerSession) -> SuperMetroidState:
    """Clear Warehouse Energy Tank Room (0xA4B1 -> 0xA471) using bombs only (0 M, 0 S)."""
    label = "warehouse_etank"
    require_room(session, 0xA4B1, label)
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_beam")
    select_weapon(session, 0)

    # 1. Morph on the right floor and bomb-kill all 4 Beetoms hitlessly without spending ammo.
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

    # 2. Unmorph, hop onto col 7 step (y=139), align under col 5 (x=88..94), break shot block & grab E-Tank.
    unmorph(session)
    hold(session, 3, "LEFT", reason=f"{label}_face_l")
    max_hp0 = session.state.max_health
    for frame in range(140):
        st = session.state
        if st.samus_x <= 94 and st.samus_y <= 142 and st.velocity_y == 0:
            break
        if st.samus_y > 142 and frame % 24 < 12:
            hold(session, 1, "LEFT", "B", "A", reason=f"{label}_hop_step")
        else:
            hold(session, 1, "LEFT", "B", reason=f"{label}_to_c5")

    # Align to x=88..94, aim UP and break ceiling shot block (col 5, row 4), then jump straight up into E-Tank.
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
        if st.max_health > max_hp0:
            break
        if frame % 34 < 24:
            keys = ("UP", "A", "X") if frame % 6 == 0 else ("UP", "A")
        else:
            keys = ("LEFT",) if st.samus_x > 92 else (("RIGHT",) if st.samus_x < 86 else ())
        hold(session, 1, *keys, reason=f"{label}_grab_etank")
    if session.state.max_health <= max_hp0:
        raise RuntimeError(f"{label}: Warehouse E-Tank not collected: {session.state}")

    # 3. Wait out fanfare, face right, hop onto right door sill (y=139), shoot & exit to Zeela Room.
    hold(session, 350, reason=f"{label}_fanfare")
    hold(session, 3, "RIGHT", reason=f"{label}_face_r")
    for frame in range(260):
        st = session.state
        if st.room_id == ROOM_ZEELA:
            return wait_ordinary_room(session, ROOM_ZEELA, settle_frames=240, label=label)
        keys = ["RIGHT", "B"]
        if st.samus_x >= 185 and st.samus_y > 142 and frame % 16 < 8:
            keys.append("A")
        if frame % 6 == 0:
            keys.append("X")
        hold(session, 1, *keys, reason=f"{label}_exit")
    raise TimeoutError(f"{label}: Zeela exit did not settle: {session.state}")


def play_warehouse_to_business_no_hijump(session: ControllerSession) -> SuperMetroidState:
    """Warehouse Entrance right-ledge return -> Business Center (0xA6A1 -> 0xA7DE) without Hi-Jump."""
    label = "warehouse_to_business_no_hj"
    require_room(session, ROOM_WAREHOUSE, label)
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_beam")
    if session.state.super_missiles < 1:
        raise RuntimeError(f"{label}: need at least 1 Super for col 15 block")

    # 1. Drop from Zeela ledge onto the col 19..20 shelf (y=251).
    hold_until(
        session,
        lambda s: s.samus_x <= 322 and s.samus_y >= 245 and s.velocity_y == 0,
        "LEFT",
        "B",
        timeout=180,
        reason=f"{label}_drop",
    )
    for _ in range(15):
        if session.state.samus_x >= 318:
            break
        hold(session, 1, "RIGHT", reason=f"{label}_step_r")
    hold(session, 3, "LEFT", reason=f"{label}_turn_l")

    # 2. Spin-jump LEFT into col 18 wall and wall-kick onto the upper lip (y=139).
    for frame in range(45):
        st = hold(session, 1, "LEFT", "B", "A", reason=f"{label}_sj_c18")
        if frame > 5 and st.samus_x <= 310 and st.samus_y <= 215 and st.movement_type == 3:
            break
    else:
        raise RuntimeError(f"{label}: missed col 18 wall: {session.state}")
    hold(session, 2, "RIGHT", reason=f"{label}_wj_latch")
    hold(session, 1, "RIGHT", "A", "B", reason=f"{label}_wj_kick")
    for frame in range(60):
        keys = ("RIGHT", "A") if frame < 4 else ("LEFT", "A")
        st = hold(session, 1, *keys, reason=f"{label}_wj_steer")
        if st.samus_x <= 300 and st.samus_y <= 145 and st.velocity_y == 0:
            break
    for _ in range(30):
        if session.state.samus_y == 139 and session.state.velocity_y == 0:
            break
        hold(session, 1, "LEFT", reason=f"{label}_land_c18")

    # 3. Crouch, break col 15 row 9 with 1 Super, cancel to beam, morph and roll to elevator.
    select_weapon(session, 2)
    hold(session, 3, "LEFT", reason=f"{label}_face_l")
    hold(session, 8, "DOWN", reason=f"{label}_crouch")
    hold(session, 2, "X", reason=f"{label}_super")
    hold(session, 2, "Y", reason=f"{label}_beam_reset")
    hold(session, 14, reason=f"{label}_super_wait")
    ensure_morph(session)
    hold_until(session, lambda s: s.samus_x <= 132, "LEFT", timeout=140, reason=f"{label}_roll_elev")

    # 4. Stand cleanly on the elevator pad (x=127..129, pose 1/2) and ride down to Business Center.
    for _ in range(20):
        if session.state.pose in (1, 2) and session.state.samus_y == 139:
            break
        hold(session, 2, "UP", reason=f"{label}_stand_up")
        hold(session, 4, reason=f"{label}_stand_gap")
    for _ in range(30):
        x = session.state.samus_x
        if 127 <= x <= 129:
            break
        hold(session, 1, "LEFT" if x > 129 else "RIGHT", reason=f"{label}_elev_align")
    hold(session, 6, reason=f"{label}_elev_settle")
    for _ in range(400):
        st = hold(session, 1, "DOWN", reason=f"{label}_elev_down")
        if st.room_id == ROOM_BUSINESS:
            return wait_ordinary_room(session, ROOM_BUSINESS, settle_frames=320, label=label)
    raise TimeoutError(f"{label}: Business Center elevator failed: {session.state}")


def play_zeela_to_kihunter_clean(session: ControllerSession) -> SuperMetroidState:
    """Tile-driven Zeela Room (0xA471 -> 0xA4DA) without Hi-Jump or Spazer."""
    from super_metroid.routes.controller_common import (
        ensure_beam_ready,
        moonwalk_steer,
        morph_pose_confirmed,
        read_room_tile_type,
        stand_fully,
    )

    label = "zeela_to_kihunter_clean"
    env = session.env
    require_room(session, ROOM_ZEELA, label)
    ensure_beam_ready(session, label=label)
    unmorph(session)

    # 1. Open r10 c2 shot block with a down-shot and drop to y >= 176.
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

    # 3. Stand at (104, 331), open r22 c5..6 with down-shot, and drop to bottom floor.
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

    # 4. Morph, bomb through row-25 bomb blocks, and roll east to x >= 376.
    morph_pose_confirmed(session, label=f"{label}_m2")
    bomb_cd = 0
    for _ in range(420):
        st = session.state
        if st.samus_x >= 376:
            break
        col_ahead = min(31, (st.samus_x + 10) // 16)
        if read_room_tile_type(env, 25, col_ahead) in (0x8, 0xC, 0xF) and bomb_cd <= 0:
            hold(session, 2, "RIGHT", "X", reason=f"{label}_b2")
            bomb_cd = 52
        else:
            if bomb_cd > 0:
                bomb_cd -= 1
            hold(session, 1, "RIGHT", reason=f"{label}_r2")

    # 5. Stand fully under ceiling door (c23..24), open hatch with UP+X, then jump A into 0xA4DA.
    unmorph(session)
    for _ in range(25):
        if session.state.pose in (1, 2, 3, 4, 9, 10):
            break
        hold(session, 2, "UP", reason=f"{label}_su")
        hold(session, 2, reason=f"{label}_ss")
    for f in range(260):
        st = session.state
        if st.room_id == ROOM_WAREHOUSE_KIHUNTER or st.door_transition:
            return wait_ordinary_room(session, ROOM_WAREHOUSE_KIHUNTER, settle_frames=260, label=label)
        if st.pose in (39, 40, 29, 30, 65, 66):
            hold(session, 2, "UP", reason=f"{label}_up")
            hold(session, 2, reason=f"{label}_ur")
            continue
        if not (374 <= st.samus_x <= 394):
            hold(session, 1, *moonwalk_steer(st, 384, tol=4, dash=False), reason=f"{label}_ad")
            continue
        if f < 25:
            hold(session, 1, "UP", *(("X",) if f % 5 == 0 else ()), reason=f"{label}_sd")
        elif st.vertical_direction == 0:
            hold(session, 2, "UP", "X", reason=f"{label}_sup")
            hold(session, 1, reason=f"{label}_rel")
            hold(session, 26, "A", reason=f"{label}_jmp")
        else:
            hold(session, 1, "A", *(("X",) if f % 6 == 0 else ()), reason=f"{label}_air")
    raise TimeoutError(f"{label}: Kihunter door missed: {session.state}")


# Crossing from the left door to the shooting ledge, between the ceiling and floor
# spikes. The guide only ranks nodes; the ROM times every jump around the Zeb.
_EYE_CROSSING = BeamSpec(
    room=ROOM_KRAID_EYE,
    guide=((39, 395), (97, 335), (160, 400), (190, 345), (236, 400), (276, 360),
           (330, 358), (360, 400), (396, 345), (433, 400), (452, 395)),
    chords=("R+B", "R+B+A", "R", "R+A", "A", "-", "L", "L+A", "R+B+X"),
    goal_x=(442, 462),
    goal_y=(370, 400),
    goal_grounded=True,
    # Wide and loose: the default beam ran 6-33f slower across six entry frames.
    width=400,
    per_cell=40,
    tube=80.0,
    energy_weight=40.0,
    watch=((0x0F7E, 12),),  # Zeb height: same spot, different pipe-bug phase
)


def play_eye_to_kraid_searched(session: ControllerSession) -> SuperMetroidState:
    """Eye Door Room (0xA56B -> 0xA59F) from any entry frame: no entry delay."""
    from super_metroid.ram import read_wram_u16
    from super_metroid.routes.controller_common import ensure_beam_ready
    from super_metroid.routes.skills.beam import play_door_leg, with_pumps

    label = "eye_to_kraid_searched"
    require_room(session, ROOM_KRAID_EYE, label)
    if session.state.super_missiles < 1:
        raise RuntimeError(f"{label}: need >=1 Super for eye door")

    env = session.env
    eye_slot = next(
        (slot for slot in range(40) if read_wram_u16(env, 0x1C37 + slot * 2) == 0xDB56),
        None,
    )
    has_hijump = bool(session.state.collected_items & ITEM_HI_JUMP)
    if not has_hijump or eye_slot is None:
        ensure_beam_ready(session, label=label)
        unmorph(session)
        play_beam(session, _EYE_CROSSING, label=label)
        return _open_eye_and_enter(session, label)

    # Fast Hi-Jump path: cross with ceiling-spike mx=5 damage boost (no early
    # weapon-select delay and no backwards-speed lures), select Supers mid-boost,
    # hit Gadora on the earliest 0xD8D7 frame, and overlap the Wave beam door
    # shot with the final frames of the eye death animation.
    from super_metroid.dev.common import make_search_env
    from super_metroid.routes.skills.race import RolloutSession

    unmorph(session)
    s0 = session.state.super_missiles
    eye_pid_addr = 0x1C37 + eye_slot * 2
    eye_ip_addr = 0x1D27 + eye_slot * 2

    st = session.state
    has_grav = bool(st.collected_items & 0x0020)
    allow_boost = has_grav and st.health >= 25
    cross_spec = BeamSpec(
        room=ROOM_KRAID_EYE,
        guide=(
            (st.samus_x, st.samus_y),
            (100, 395),
            (170, 405),
            (244, 357),
            (330, 360),
            (405, 382),
            (450, 395),
        ),
        chords=with_pumps((
            "R+B", "R+B+A", "R+A", "R", "A", "-",
            "L+A", "A+l", "L+A+l", "L",
        )),
        goal="region",
        goal_x=(392, 472),
        goal_y=(320, 408),
        goal_words=((eye_ip_addr, 0xD83C, 1),),
        chunk=2,
        width=280,
        per_cell=30,
        tube=160.0,
        speed_weight=10.0,
        energy_weight=0.0 if allow_boost else 40.0,
        no_damage=not allow_boost,
        max_damage=4 if allow_boost else 0,
        max_frames=165,
        extra_frames=0,
        watch=((0x18A8, 4), (0x0B46, 1), (eye_ip_addr, 1)),
        reward=((eye_ip_addr, 0xD83C, 1, 600.0),),
    )
    play_beam(session, cross_spec, label=f"{label}_cross")

    # Select Supers while continuing pose=79 boost flight (0 frames lost).
    for f in range(8):
        st = session.state
        if st.selected_item == 2:
            break
        keys = ["RIGHT", "A"] if st.pose == 79 else (["RIGHT", "B"] if st.samus_x < 448 else [])
        if f % 2 == 0:
            keys.append("SELECT" if st.selected_item < 2 else "Y")
        hold(session, 1, *keys, reason=f"{label}_sel_s")

    # Fast local lookahead for the earliest Super shot landing on 0xD8D7 and
    # the fastest running-start Wave-beam door entry; reuse one fastcore env.
    from super_metroid.routes.skills.beam import chord as _chord

    def _mask(text: str) -> int:
        row = _chord(text)
        m = 0
        for idx in range(12):
            if row[idx]:
                m |= 1 << idx
        return m

    m_none = 0
    m_l = _mask("L")
    m_r = _mask("R")
    m_lb = _mask("L+B")
    m_rb = _mask("R+B")
    m_ra = _mask("R+A")
    m_rx = _mask("R+X")

    def _u16_wram(wram: memoryview, addr: int) -> int:
        return int.from_bytes(wram[addr:addr + 2], "little")

    def _door_step_keys(
        t: int, x: int, y: int, vd: int, facing: int, jcnt: int,
        back_x: int, run_w: int, shot_w: int,
    ) -> tuple[list[str], int]:
        if t < run_w:
            if back_x >= 444:
                if y > 398:
                    if x > 436 and vd == 0:
                        return ["LEFT"], jcnt
                    if vd == 0 and jcnt == 0:
                        jcnt = 10
                    if jcnt > 0:
                        return ["RIGHT", "A"], jcnt - 1
                    return ["RIGHT"], jcnt
                if x > back_x + 2:
                    return ["LEFT"], jcnt
                if x < back_x - 2:
                    return ["RIGHT"], jcnt
                return (["RIGHT"] if facing != 8 else []), jcnt
            if x > back_x + 2:
                return ["LEFT", "B"], jcnt
            if x < back_x - 2:
                return ["RIGHT"], jcnt
            return (["RIGHT"] if facing != 8 else []), jcnt
        keys = ["RIGHT", "B"]
        if y > 398 and x >= 412 and vd == 0 and jcnt == 0:
            jcnt = 10
        if jcnt > 0:
            jcnt -= 1
            keys.append("A")
        if t in (shot_w, shot_w + 1) or (t >= shot_w + 8 and (t - shot_w) % 6 == 0):
            keys.append("X")
        return keys, jcnt

    best_fire_t: int | None = None
    best_door_params: tuple[int, int, int] | None = None
    search_env = None
    try:
        if not hasattr(env.em, "step_mask"):
            search_env = make_search_env()
            search_env.reset()
        look_env = search_env if search_env is not None else env
        fast_step = hasattr(look_env.em, "step_mask") and hasattr(look_env, "wram")

        snap_sel = env.em.get_state()
        best_hit_f = 999
        for fire_t in range(0, 22):
            look_env.em.set_state(snap_sel)
            if fast_step:
                w = look_env.wram
                for t in range(min(34, best_hit_f)):
                    pose = _u16_wram(w, 0x0A1C)
                    sm = _u16_wram(w, 0x09CA)
                    m = m_ra if (pose == 79 and t < fire_t) else m_r
                    if t in (fire_t, fire_t + 1) and sm == s0:
                        m |= m_rx
                    look_env.em.step_mask(m)
                    if _u16_wram(w, eye_ip_addr) >= 0xD8D7 and _u16_wram(w, 0x09CA) == s0 - 1:
                        if t + 1 < best_hit_f:
                            best_hit_f = t + 1
                            best_fire_t = fire_t
                        break
            else:
                look_env.data.update_ram()
                probe = RolloutSession(look_env)
                for t in range(min(34, best_hit_f)):
                    pst = probe.state
                    pkeys = ["RIGHT", "A"] if (pst.pose == 79 and t < fire_t) else ["RIGHT"]
                    if t in (fire_t, fire_t + 1) and pst.super_missiles == s0:
                        pkeys.append("X")
                    hold(probe, 1, *pkeys, reason="probe_eye")
                    if read_wram_u16(look_env, eye_ip_addr) >= 0xD8D7 and probe.state.super_missiles == s0 - 1:
                        if t + 1 < best_hit_f:
                            best_hit_f = t + 1
                            best_fire_t = fire_t
                        break
        if search_env is None:
            env.em.set_state(snap_sel)
            if not hasattr(env, "wram"):
                env.data.update_ram()

        if best_fire_t is not None:
            for t in range(34):
                st = session.state
                keys = ["RIGHT", "A"] if (st.pose == 79 and t < best_fire_t) else ["RIGHT"]
                if t in (best_fire_t, best_fire_t + 1) and st.super_missiles == s0:
                    keys.append("X")
                hold(session, 1, *keys, reason=f"{label}_super")
                if read_wram_u16(env, eye_ip_addr) >= 0xD8D7:
                    break
        else:
            st = session.state
            shoot_spec = BeamSpec(
                room=ROOM_KRAID_EYE,
                guide=((st.samus_x, st.samus_y), (448, 395), (456, 395)),
                chords=(
                    "-", "R", "L", "A", "U", "R+B", "R+A", "R+B+A",
                    "R+X", "R+B+X", "X", "U+X", "R+r+X", "R+l+X", "R+B+r+X", "R+U",
                ),
                goal="region",
                goal_x=(350, 472),
                goal_y=(320, 435),
                goal_words=((eye_ip_addr, 0xD8D7, 1), (0x09CA, 1, s0 - 1)),
                chunk=2,
                width=200,
                per_cell=26,
                tube=120.0,
                speed_weight=4.0,
                no_damage=not allow_boost,
                max_damage=8 if allow_boost else 0,
                energy_weight=20.0,
                max_frames=60,
                extra_frames=0,
                watch=((0x09CA, 1), (eye_ip_addr, 1), (0x0CCE, 1)),
                reward=(
                    (0x09CA, 1, s0 - 1, 60.0),
                    (eye_ip_addr, 0xD846, 1, 80.0),
                    (eye_ip_addr, 0xD8D7, 1, 500.0),
                ),
                need=((0x09CA, 1, s0), (0x09CA, 1, s0 - 1)),
            )
            play_beam(session, shoot_spec, label=f"{label}_shoot")

        for f in range(8):
            if session.state.selected_item == 0:
                break
            hold(session, 1, *(("Y",) if f % 2 == 0 else ()), reason=f"{label}_cancel")

        # Fast running-start Wave-beam door lookahead (typically 94f from 0xD8D7
        # to door transition, ~0.05s wall time on fastcore).
        snap_d8 = env.em.get_state()
        door_candidates = (
            (428, 40, 60),
            (428, 42, 62),
            (428, 44, 62),
            (428, 46, 64),
            (428, 48, 66),
            (428, 52, 66),
            (444, 60, 64),
            (452, 66, 66),
        )
        best_door_f = 106
        for back_x, run_w, shot_w in door_candidates:
            look_env.em.set_state(snap_d8)
            jcnt = 0
            if fast_step:
                w = look_env.wram
                for t in range(best_door_f):
                    if _u16_wram(w, 0x079B) == ROOM_KRAID or _u16_wram(w, 0x0998) in (9, 10, 11):
                        best_door_f = t
                        best_door_params = (back_x, run_w, shot_w)
                        break
                    x = _u16_wram(w, 0x0AF6)
                    y = _u16_wram(w, 0x0AFA)
                    vd = _u16_wram(w, 0x0B36)
                    facing = _u16_wram(w, 0x0A1E)
                    if t < run_w:
                        if back_x >= 444:
                            if y > 398:
                                if x > 436 and vd == 0:
                                    m = m_l
                                else:
                                    if vd == 0 and jcnt == 0:
                                        jcnt = 10
                                    if jcnt > 0:
                                        jcnt -= 1
                                        m = m_ra
                                    else:
                                        m = m_r
                            elif x > back_x + 2:
                                m = m_l
                            elif x < back_x - 2:
                                m = m_r
                            else:
                                m = m_r if facing != 8 else m_none
                        else:
                            if x > back_x + 2:
                                m = m_lb
                            elif x < back_x - 2:
                                m = m_r
                            else:
                                m = m_r if facing != 8 else m_none
                    else:
                        m = m_rb
                        if y > 398 and x >= 412 and vd == 0 and jcnt == 0:
                            jcnt = 10
                        if jcnt > 0:
                            jcnt -= 1
                            m |= m_ra
                        if t in (shot_w, shot_w + 1) or (t >= shot_w + 8 and (t - shot_w) % 6 == 0):
                            m |= m_rx
                    look_env.em.step_mask(m)
            else:
                look_env.data.update_ram()
                probe = RolloutSession(look_env)
                for t in range(best_door_f):
                    pst = probe.state
                    if pst.room_id == ROOM_KRAID or pst.door_transition:
                        best_door_f = t
                        best_door_params = (back_x, run_w, shot_w)
                        break
                    pkeys, jcnt = _door_step_keys(
                        t, pst.samus_x, pst.samus_y, pst.vertical_direction,
                        8 if pst.facing_right else 4, jcnt, back_x, run_w, shot_w,
                    )
                    hold(probe, 1, *pkeys, reason="probe_door")
        if search_env is None:
            env.em.set_state(snap_d8)
            if not hasattr(env, "wram"):
                env.data.update_ram()
    finally:
        if search_env is not None:
            search_env.close()

    if best_door_params is not None:
        back_x, run_w, shot_w = best_door_params
        jcnt = 0
        for t in range(115):
            st = session.state
            if st.room_id == ROOM_KRAID or st.door_transition:
                break
            keys, jcnt = _door_step_keys(
                t, st.samus_x, st.samus_y, st.vertical_direction,
                8 if st.facing_right else 4, jcnt, back_x, run_w, shot_w,
            )
            hold(session, 1, *keys, reason=f"{label}_door")
        for _ in range(300):
            st = session.state
            if st.room_id == ROOM_KRAID and st.game_state == 8 and not st.door_transition:
                return st
            hold(session, 1, reason=f"{label}_settle")

    return _open_eye_and_enter(session, label)


def play_eye_to_kraid_reactive(session: ControllerSession) -> SuperMetroidState:
    """State-driven Kraid Eye Door Room (0xA56B -> 0xA59F) without Hi-Jump or Spazer."""
    from super_metroid.routes.controller_common import (
        check_alive_and_room,
        ensure_beam_ready,
        moonwalk_steer,
    )

    label = "eye_to_kraid_reactive"
    require_room(session, ROOM_KRAID_EYE, label)
    if session.state.super_missiles < 1:
        raise RuntimeError(f"{label}: need >=1 Super for eye door")
    ensure_beam_ready(session, label=label)
    unmorph(session)

    jump_held = False
    hop_left = 0
    prev_x = session.state.samus_x
    stall = 0
    for frame in range(520):
        st = check_alive_and_room(session, (ROOM_KRAID_EYE,), label=label)
        if st.samus_x >= 442 and st.samus_y <= 400 and st.vertical_direction == 0:
            break
        if st.vertical_direction == 0 and not st.facing_right:
            hold(session, 1, "RIGHT", reason=f"{label}_turn")
            jump_held = False
            continue
        stall = stall + 1 if (abs(st.samus_x - prev_x) <= 1 and st.vertical_direction == 0) else 0
        prev_x = st.samus_x
        if hop_left > 0:
            hop_left -= 1
            jump = True
        elif st.vertical_direction == 0 and not jump_held and (
            st.movement_type == 21
            or stall >= 4
            or st.samus_y > 410
            or (415 <= st.samus_x <= 445 and st.samus_y > 400)
        ):
            hop_left = 22
            jump = True
            stall = 0
        else:
            jump = False
        shoot = (not jump) and (frame % 7 == 0)
        hold(
            session, 1, "RIGHT", "B",
            *(("A",) if jump else ()), *(("X",) if shoot else ()),
            reason=f"{label}_cross",
        )
        jump_held = jump
    else:
        raise TimeoutError(f"{label}: eye ledge missed: {session.state}")
    return _open_eye_and_enter(session, label)


def _open_eye_and_enter(session: ControllerSession, label: str) -> SuperMetroidState:
    """From the right ledge: one Super in the open eye, cancel to beam, open door as eye dies."""
    from super_metroid.ram import read_wram_u16
    from super_metroid.routes.controller_common import fast_select_weapon
    from super_metroid.routes.skills.race import RolloutSession

    env = session.env
    eye_slot = next(
        (slot for slot in range(40) if read_wram_u16(env, 0x1C37 + slot * 2) == 0xDB56),
        None,
    )

    def _eye_alive() -> bool:
        return eye_slot is not None and read_wram_u16(env, 0x1C37 + eye_slot * 2) == 0xDB56

    def _super_kills_eye() -> bool:
        """Save/restore lookahead: does firing Super right now kill the Gadora eye?"""
        if not _eye_alive():
            return False
        snap = env.em.get_state()
        try:
            p = RolloutSession(env)
            s_cur = p.state.super_missiles
            hold(p, 2, "RIGHT", "X", reason="probe_eye_fire")
            if p.state.super_missiles >= s_cur:
                return False
            # Kraid Gadora takes ~20f for the Super to hit and transition to its death/flashing PLM.
            ip0 = read_wram_u16(env, 0x1D27 + eye_slot * 2)
            for _ in range(36):
                hold(p, 1, reason="probe_eye_hit")
                pid = read_wram_u16(env, 0x1C37 + eye_slot * 2)
                if pid != 0xDB56:
                    return True
                # Eye shot hurt/death instruction jumps into $D878+ (dying/closing after hit)
                ip = read_wram_u16(env, 0x1D27 + eye_slot * 2)
                if ip != ip0 and ip >= 0xD874:
                    return True
            return False
        finally:
            env.em.set_state(snap)
            env.data.update_ram()

    for f in range(360):
        st = session.state
        if not _eye_alive():
            break
        if st.selected_item != 2:
            keys = ["RIGHT"] if st.samus_x < 448 else (["LEFT"] if st.samus_x > 456 else [])
            if f % 2 == 0:
                keys.append("SELECT" if st.selected_item < 2 else "Y")
            hold(session, 1, *keys, reason=f"{label}_sel_s")
            continue
        if st.samus_y > 400:
            hold(session, 1, "RIGHT", "B", *(("A",) if st.vertical_direction == 0 or f % 18 < 12 else ()), reason=f"{label}_reup")
            continue
        if st.samus_x < 440:
            hold(session, 1, "RIGHT", reason=f"{label}_step")
            continue
        if st.samus_x > 458:
            hold(session, 1, "LEFT", reason=f"{label}_back")
            continue
        if not st.facing_right and st.vertical_direction == 0:
            hold(session, 1, "RIGHT", reason=f"{label}_face")
            continue
        ip = read_wram_u16(env, 0x1D27 + eye_slot * 2)
        if ip in (0xD846, 0xD84E, 0xD856, 0xD85E, 0xD866) or (f % 4 == 0 and _super_kills_eye()):
            if _super_kills_eye() or ip == 0xD846:
                s0 = session.state.super_missiles
                hold(session, 2, "RIGHT", "X", reason=f"{label}_super")
                if session.state.super_missiles < s0:
                    # Wait briefly to confirm the eye entered death or disappeared; if missed, loop retries.
                    if session.state.selected_item != 0:
                        hold(session, 1, "Y", reason=f"{label}_cancel")
                    for _ in range(42):
                        if not _eye_alive():
                            break
                        if read_wram_u16(env, 0x1D27 + eye_slot * 2) >= 0xD874:
                            break
                        hold(session, 1, reason=f"{label}_confirm")
                    if not _eye_alive() or read_wram_u16(env, 0x1D27 + eye_slot * 2) >= 0xD874:
                        break
                    continue
        hold(session, 1, reason=f"{label}_wait")
    if session.state.selected_item != 0:
        fast_select_weapon(session, 0, label=f"{label}_b")
    for f in range(360):
        st = session.state
        if st.room_id == ROOM_KRAID and st.game_state == 8 and not st.door_transition:
            return st
        if st.room_id == ROOM_KRAID or st.door_transition:
            hold(session, 1, reason=f"{label}_settle")
            continue
        if st.samus_y > 400:
            if st.samus_x > 436 and st.vertical_direction == 0:
                hold(session, 1, "LEFT", reason=f"{label}_lip")
            else:
                hold(session, 1, "RIGHT", "B", *(("A",) if f % 20 < 14 else ()), reason=f"{label}_up")
        elif _eye_alive():
            # Stay at x=448..458 (avoiding lip-pin pose 137) and pulse beam as eye finishes dying.
            keys = []
            if st.samus_x > 458:
                keys.append("LEFT")
            elif st.samus_x < 448 or not st.facing_right:
                keys.append("RIGHT")
            if f >= 40 and f % 3 == 0:
                keys.append("X")
            hold(session, 1, *keys, reason=f"{label}_die")
        else:
            hold(session, 1, "RIGHT", "B", *(("X",) if f % 3 == 0 else ()), reason=f"{label}_enter")
    raise TimeoutError(f"{label}: Kraid room did not settle: {session.state}")
