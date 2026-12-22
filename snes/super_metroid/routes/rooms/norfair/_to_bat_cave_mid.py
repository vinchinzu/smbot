"""Bubble → Bat Cave mid-budget loop: save-door runway / lip + climb.

Internal helper for :mod:`to_bat_cave`. One call covers Phase B→D under
a shared outer-iteration budget (:data:`bubble_to_bat.MID_FRAMES`).
Control state is local to :func:`run_mid_loop` — not on ``ClimbTrack``.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Literal

from super_metroid.routes.controller_common import hold
from super_metroid.routes.skills.policies import bubble_to_bat as P
from super_metroid.routes.skills.geometry import (
    ClimbTrack,
    avoid_wrong_door,
    is_stand_pin_pose,
    is_true_ground,
    on_launch_lip,
    on_mid_iso_pin,
    on_right_shelf,
    on_save_runway,
    phase_c_usable_right_contact,
    phase_d_top_band,
    track_state,
)
from super_metroid.routes.skills.runway import (
    save_runway_fire_recipe,
    seat_max_left_fire,
)
from super_metroid.routes.runtime import ControllerSession
from super_metroid.routes.skills.beam import BeamSpec, play_beam, play_climb

MidStart = Literal["launch", "climb"]

ROOM_ID = P.ROOM_ID


def run_mid_loop(
    session: ControllerSession,
    track: ClimbTrack,
    *,
    start: MidStart = "launch",
    policy=P,
) -> None:
    """Shared mid-frame budget: lip launch (optional) + right-structure climb.

    ``start="launch"`` (product): approach lip → charged HJ → climb.
    ``start="climb"`` (handoff): skip lip; sticky height class already earned.

    Outer iterations ≤ ``policy.MID_FRAMES`` (multi-frame holds inside a tick do not
    each consume a budget unit — same accounting as pre-split controller).
    """
    label = track.label
    lip_lo, lip_hi = policy.LIP_X
    lip_y_lo, lip_y_hi = policy.LIP_Y
    stand_lo, stand_hi = policy.MID_STAND_X

    phase: MidStart = start
    mid_i = 0
    frames_used = 0
    height_class = start == "climb"
    if start == "climb":
        track.launched = True
        track.mid_reached = True
        # Climb handoff (Phase-C dump) must sticky-right immediately — dump
        # at ~(301,429) falls out of Phase C in a few idle frames.
        st0 = session.state
        if (
            phase_c_usable_right_contact(st0, policy)
            or (
                st0.room_id == ROOM_ID
                and st0.samus_x >= policy.RIGHT_SHELF_X - 20
                and st0.samus_y <= policy.PHASE_C_Y_MAX + 40
            )
        ):
            track.phase_c_hit = True
            height_class = True

    while frames_used < policy.MID_FRAMES:
        frames_used += 1
        state = session.state
        if state.room_id != ROOM_ID:
            break
        track_state(session, track, state, policy)
        if phase_d_top_band(state, policy):
            track.top_reached = True
            break
        if avoid_wrong_door(session, track, state, policy):
            continue
        if state.pose in (137, 138):
            for _ in range(10):
                hold(session, 1, "RIGHT", "B", "A", reason=f"{label}_mid_kb")
            continue

        x = state.samus_x
        y = state.samus_y
        if y <= policy.HEIGHT_CLASS_Y:
            height_class = True
        if x > policy.CAVITY_X_MAX and y > policy.TOP_Y:
            hold(session, 1, "LEFT", "B", reason=f"{label}_mid_cap")
            continue

        mid_i += 1

        # --- launch: R6 lip (height class) + R15/R18 max-left save runway ---
        if phase == "launch" and not track.launched:
            # R18: fire only from human max-left seat band (x∈[25,32]).
            # Wider fire window (25–60) shortens runway / no p132 from x~48–50.
            # Never LEFT+X while walking (KB p138). Stationary clear + brake.
            # Do NOT steal solid lip seats (x~79 y~427) — pure regress.
            human_lo, human_hi = policy.SAVE_HUMAN_SEAT_X
            fire_lo, fire_hi = policy.SAVE_RUNWAY_FIRE_X
            on_runway = on_save_runway(state, policy) and not on_launch_lip(state, policy)
            seated_max_left = (
                on_runway
                and human_lo <= x <= human_hi
                and is_true_ground(state, poses=policy.TRUE_GROUND)
                and state.pose not in (137, 138)
            )
            if seated_max_left:
                # R19: phase-wait (idle) → prepare → dash → spin → double WJ.
                # R18: arm-pump GREEN on human pin, RED on pure max-left seat.
                # Bare dash + enemy-phase wait clears Phase D on full pure seat
                # (R18 open-loop alone hard-caps mx200≈251 — Geruta AI phase).
                save_runway_fire_recipe(
                    session,
                    track,
                    policy=policy,
                    y_clear=True,
                    crouch=False,
                    arm_pump=policy.SAVE_ARM_PUMP,  # R18 pure: False
                    wj_count=2,
                    phase_wait=True,
                )
                state = session.state
                if track.min_y <= policy.HEIGHT_CLASS_Y or state.samus_y <= policy.HEIGHT_CLASS_Y:
                    height_class = True
                track.launched = True
                phase = "climb"
                mid_i = 0
                if track.top_reached or state.room_id != ROOM_ID:
                    break
                continue

            # On save platform: seat max-left (stationary X + brake), not fire yet.
            if on_runway and (x > human_hi or x < human_lo or x > fire_hi):
                if x < fire_lo:
                    hold(session, 1, "RIGHT", "B", reason=f"{label}_save_align_r")
                    continue
                # Cap seat attempts so lip fallback still runs for height class.
                if mid_i < 8:
                    seat_max_left_fire(session, track, policy=policy)
                    continue
                # Fall through to lip / mid-iso after several seat tries.

            # R6 solid lip — proven pure height class min_y=260. Keep for
            # regression; R15 Phase D needs max-left fire window seat separately.
            if on_launch_lip(state, policy):
                if x < 70:
                    hold(session, 1, "RIGHT", "B", reason=f"{label}_lip_align")
                    continue
                if x > 90:
                    hold(session, 1, "LEFT", "B", reason=f"{label}_lip_align_l")
                    continue
                for _ in range(policy.LIP_CHARGE):
                    hold(session, 1, "A", reason=f"{label}_lip_charge")
                for _ in range(policy.LIP_SPIN):
                    state = hold(
                        session, 1, "RIGHT", "B", "A", reason=f"{label}_lip_hj"
                    )
                    track_state(session, track, state, policy)
                    if state.room_id != ROOM_ID:
                        break
                    if state.samus_y <= policy.HEIGHT_CLASS_Y:
                        height_class = True
                    if phase_d_top_band(state, policy):
                        track.top_reached = True
                        break
                if (
                    not track.top_reached
                    and height_class
                    and state.room_id == ROOM_ID
                ):
                    for _ in range(policy.LIP_EXTEND):
                        state = hold(
                            session,
                            1,
                            "RIGHT",
                            "B",
                            "A",
                            reason=f"{label}_ol_extend",
                        )
                        track_state(session, track, state, policy)
                        if state.room_id != ROOM_ID:
                            break
                        if phase_d_top_band(state, policy):
                            track.top_reached = True
                            break
                        if (
                            state.samus_x >= policy.RIGHT_SHELF_X
                            and state.samus_y <= policy.MIDHIGH_Y
                        ):
                            break
                        if (
                            is_true_ground(state, poses=policy.TRUE_GROUND)
                            and state.samus_y <= policy.MID_RESEAT_Y
                            and 140 <= state.samus_x < policy.RIGHT_SHELF_X
                        ):
                            break
                track.launched = True
                phase = "climb"
                mid_i = 0
                if track.top_reached or state.room_id != ROOM_ID:
                    break
                continue

            # From mid-iso pin (not lip): edge left onto save runway seat.
            if (
                on_mid_iso_pin(state, policy)
                and not on_launch_lip(state, policy)
                and y <= policy.SAVE_RUNWAY_Y[1]
            ):
                run_lo, run_hi = policy.SAVE_RUNWAY_X
                if x > run_hi:
                    hold(session, 1, "LEFT", "B", reason=f"{label}_to_save_l")
                elif x < run_lo:
                    hold(session, 1, "RIGHT", "B", reason=f"{label}_to_save_r")
                else:
                    hold(session, 1, reason=f"{label}_save_wait")
                continue

            # Unstable mid float (y≤410, pin band): drop left onto solid lip.
            if y <= lip_y_lo and stand_lo - 10 <= x <= stand_hi + 20:
                if x > lip_hi:
                    hold(session, 1, "LEFT", "B", reason=f"{label}_drop_left")
                else:
                    hold(session, 1, reason=f"{label}_drop_idle")
                continue

            # Too far right / low cavity: pull left then HJ toward lip.
            if x > 160 and y > lip_y_lo:
                hold(session, 1, "LEFT", "B", reason=f"{label}_to_lip_left")
                continue
            if is_stand_pin_pose(state, poses=policy.STAND_PIN):
                dir_h = "LEFT" if x > lip_hi else "RIGHT"
                if y > lip_y_hi + 20:
                    for _ in range(10):
                        hold(session, 1, "A", reason=f"{label}_below_charge")
                    for _ in range(36):
                        state = hold(
                            session,
                            1,
                            dir_h,
                            "B",
                            "A",
                            reason=f"{label}_below_hj",
                        )
                        track_state(session, track, state, policy)
                        if state.room_id != ROOM_ID:
                            break
                        if on_launch_lip(state, policy) or on_save_runway(state, policy):
                            break
                    continue
                hold(session, 1, dir_h, "B", reason=f"{label}_to_lip_walk")
                continue
            dir_h = "LEFT" if x > 100 else "RIGHT"
            hold(session, 1, dir_h, "B", "A", reason=f"{label}_to_lip_air")
            if mid_i > 600:
                # Budget escape: attempt climb from wherever we are.
                phase = "climb"
                mid_i = 0
            continue

        # --- climb (R7/R10/R13): mid-high open-loop / floor-reclimb / top ---
        if phase == "climb":
            grounded = is_true_ground(state, poses=policy.TRUE_GROUND)
            # Sticky Phase-C right-structure mode: once usable right contact
            # fired, never re-drop to floor runway — climb the right wall.
            phase_c_sticky = track.phase_c_hit or phase_c_usable_right_contact(state, policy)
            if grounded:
                # R9: right-structure shelf → LEFT charged HJ to top band.
                if height_class and on_right_shelf(state, policy):
                    for _ in range(12):
                        hold(session, 1, "A", reason=f"{label}_shelf_charge")
                    for _ in range(56):
                        state = hold(
                            session,
                            1,
                            "LEFT",
                            "B",
                            "A",
                            reason=f"{label}_shelf_hj",
                        )
                        track_state(session, track, state, policy)
                        if state.room_id != ROOM_ID:
                            break
                        if phase_d_top_band(state, policy):
                            track.top_reached = True
                            break
                    if track.top_reached or state.room_id != ROOM_ID:
                        break
                    continue

                # R11 mid reseat: only true ground nubs (not spin apex).
                if (
                    height_class
                    and y <= policy.MID_RESEAT_Y
                    and x < policy.RIGHT_SHELF_X
                    and not phase_c_sticky
                ):
                    for _ in range(2):
                        hold(session, 1, reason=f"{label}_reseat_settle")
                    for _ in range(6):
                        hold(session, 1, "A", reason=f"{label}_reseat_charge")
                    for _ in range(56):
                        state = hold(
                            session,
                            1,
                            "RIGHT",
                            "B",
                            "A",
                            reason=f"{label}_reseat_hop",
                        )
                        track_state(session, track, state, policy)
                        if state.room_id != ROOM_ID:
                            break
                        if phase_d_top_band(state, policy):
                            track.top_reached = True
                            break
                        if state.samus_y <= policy.HEIGHT_CLASS_Y:
                            height_class = True
                    if track.top_reached or state.room_id != ROOM_ID:
                        break
                    continue

                # Phase-C sticky grounded: charge hop up-right along structure.
                if phase_c_sticky and height_class and x >= 250:
                    for _ in range(10):
                        hold(session, 1, "A", reason=f"{label}_pc_charge")
                    dir_h = "RIGHT" if x < 370 else "LEFT"
                    if x > policy.CAVITY_X_MAX - 15:
                        dir_h = "LEFT"
                    for _ in range(48):
                        state = hold(
                            session,
                            1,
                            dir_h,
                            "B",
                            "A",
                            reason=f"{label}_pc_hj",
                        )
                        track_state(session, track, state, policy)
                        if state.room_id != ROOM_ID:
                            break
                        if phase_d_top_band(state, policy):
                            track.top_reached = True
                            break
                        if on_right_shelf(state, policy):
                            break
                    if track.top_reached or state.room_id != ROOM_ID:
                        break
                    continue

                # R13: after height class, deep floor runway → right climb.
                # Place: (288,531) charge12 + spin/WJ p8i2b2 hits Phase C
                # ~(302,428). Do not re-seat left lip (that is pre-height only).
                # Skip once Phase C sticky (stay on right structure).
                if (
                    height_class
                    and y >= policy.FLOOR_RECLIMB_Y
                    and not phase_c_sticky
                ):
                    r_lo, r_hi = policy.FLOOR_RUNWAY_X
                    if y >= policy.FLOOR_RUNWAY_Y:
                        if x < r_lo:
                            hold(
                                session,
                                1,
                                "RIGHT",
                                "B",
                                reason=f"{label}_floor_align_r",
                            )
                            continue
                        if x > r_hi:
                            hold(
                                session,
                                1,
                                "LEFT",
                                "B",
                                reason=f"{label}_floor_align_l",
                            )
                            continue
                    for _ in range(policy.FLOOR_RECLIMB_CHARGE):
                        hold(session, 1, "A", reason=f"{label}_floor_charge")
                    for _ in range(policy.FLOOR_RECLIMB_SPIN):
                        state = hold(
                            session,
                            1,
                            "RIGHT",
                            "B",
                            "A",
                            reason=f"{label}_floor_hj",
                        )
                        track_state(session, track, state, policy)
                        if state.room_id != ROOM_ID:
                            break
                        if phase_d_top_band(state, policy):
                            track.top_reached = True
                            break
                        if on_right_shelf(state, policy):
                            break
                    if track.top_reached or state.room_id != ROOM_ID:
                        break
                    continue

                # Pre-height or mid (not deep): R6-style lip re-seat / left column.
                if y >= lip_y_lo and not (
                    lip_lo <= x <= lip_hi and y <= lip_y_hi
                ):
                    if y <= lip_y_hi + 10 and x > lip_hi:
                        hold(
                            session, 1, "LEFT", "B", reason=f"{label}_climb_relip"
                        )
                        continue
                for _ in range(10):
                    hold(session, 1, "A", reason=f"{label}_climb_charge")
                if height_class:
                    if x < 340:
                        dir_h = "RIGHT"
                    else:
                        dir_h = "LEFT"
                elif y <= 220:
                    dir_h = "RIGHT"
                elif y <= 280:
                    dir_h = "RIGHT" if x < 280 else "LEFT"
                else:
                    if x < 70:
                        dir_h = "RIGHT"
                    elif x > 130:
                        dir_h = "LEFT"
                    else:
                        dir_h = "RIGHT" if (mid_i // 40) % 2 == 0 else "LEFT"
                if x > policy.CAVITY_X_MAX - 15:
                    dir_h = "LEFT"
                for _ in range(44):
                    state = hold(
                        session,
                        1,
                        dir_h,
                        "B",
                        "A",
                        reason=f"{label}_climb_hj",
                    )
                    track_state(session, track, state, policy)
                    if state.room_id != ROOM_ID:
                        break
                    if state.samus_y <= policy.HEIGHT_CLASS_Y:
                        height_class = True
                    if phase_d_top_band(state, policy):
                        track.top_reached = True
                        break
                if track.top_reached or state.room_id != ROOM_ID:
                    break
                continue

            # Air after Phase C: sticky right-wall WJ (do not re-drop to floor).
            if phase_c_sticky and height_class:
                if x > policy.CAVITY_X_MAX - 15:
                    hold(session, 1, "LEFT", "B", reason=f"{label}_pc_sc")
                    continue
                # Prefer wall contact ~x360-390; period-8 WJ like place shelf path.
                if x < 300:
                    dir_h = "RIGHT"
                elif x > 380:
                    dir_h = "LEFT"
                else:
                    dir_h = "RIGHT" if x < 365 else "LEFT"
                wj_phase = mid_i % policy.RIGHT_WJ_PERIOD
                if wj_phase < policy.RIGHT_WJ_INTO:
                    hold(
                        session,
                        1,
                        "RIGHT" if x < 375 else "LEFT",
                        "B",
                        reason=f"{label}_pc_into",
                    )
                elif wj_phase < (policy.RIGHT_WJ_INTO + policy.RIGHT_WJ_BOUNCE):
                    hold(session, 1, "LEFT", "A", reason=f"{label}_pc_wj")
                else:
                    hold(
                        session,
                        1,
                        dir_h,
                        "B",
                        "A",
                        reason=f"{label}_pc_spin",
                    )
                continue

            # Air (R10): after height class while still mid-high.
            if height_class and y <= policy.MIDHIGH_Y:
                if x > policy.CAVITY_X_MAX - 15:
                    hold(session, 1, "LEFT", "B", reason=f"{label}_peak_sc")
                    continue
                if (
                    x >= policy.RIGHT_SHELF_X
                    and 280 <= y <= policy.MIDHIGH_Y
                    and state.velocity_y >= 0
                ):
                    dir_h = "RIGHT" if x < 365 else "LEFT"
                    hold(
                        session,
                        1,
                        dir_h,
                        "B",
                        reason=f"{label}_shelf_drop",
                    )
                    continue
                if x >= 250 and y > policy.TOP_Y:
                    wj_phase = mid_i % policy.RIGHT_WJ_PERIOD
                    if wj_phase < policy.RIGHT_WJ_INTO:
                        hold(
                            session,
                            1,
                            "RIGHT",
                            "B",
                            reason=f"{label}_ol_into",
                        )
                    elif wj_phase < (policy.RIGHT_WJ_INTO + policy.RIGHT_WJ_BOUNCE):
                        hold(
                            session, 1, "LEFT", "A", reason=f"{label}_ol_wj"
                        )
                    else:
                        hold(
                            session,
                            1,
                            "RIGHT",
                            "B",
                            "A",
                            reason=f"{label}_ol_spin",
                        )
                    continue
                hold(
                    session, 1, "RIGHT", "B", "A", reason=f"{label}_ol_cross"
                )
                continue

            # R13 deep air after height (pre-Phase-C only): floor runway approach.
            if height_class and y > policy.MIDHIGH_Y:
                if x > policy.CAVITY_X_MAX - 15:
                    hold(session, 1, "LEFT", "B", reason=f"{label}_deep_sc")
                    continue
                r_lo, r_hi = policy.FLOOR_RUNWAY_X
                # Still airborne above floor: bias toward runway x, WJ for height.
                if y < policy.FLOOR_RUNWAY_Y - 20:
                    if x < r_lo - 20:
                        dir_h = "RIGHT"
                    elif x > r_hi + 30:
                        dir_h = "LEFT"
                    else:
                        dir_h = "RIGHT" if x < 320 else "LEFT"
                    wj_phase = mid_i % policy.RIGHT_WJ_PERIOD
                    if wj_phase < policy.RIGHT_WJ_INTO:
                        hold(
                            session,
                            1,
                            dir_h,
                            "B",
                            reason=f"{label}_deep_into",
                        )
                    elif wj_phase < (policy.RIGHT_WJ_INTO + policy.RIGHT_WJ_BOUNCE):
                        opp = "LEFT" if dir_h == "RIGHT" else "RIGHT"
                        hold(
                            session, 1, opp, "A", reason=f"{label}_deep_wj"
                        )
                    else:
                        hold(
                            session,
                            1,
                            dir_h,
                            "B",
                            "A",
                            reason=f"{label}_deep_spin",
                        )
                    continue
                # Near/on floor altitude: drop in, then grounded branch takes over.
                if x < r_lo:
                    hold(session, 1, "RIGHT", "B", reason=f"{label}_deep_drop_r")
                elif x > r_hi:
                    hold(session, 1, "LEFT", "B", reason=f"{label}_deep_drop_l")
                else:
                    hold(session, 1, reason=f"{label}_deep_drop")
                continue

            # Pre-height air.
            if y <= 240:
                dir_h = "RIGHT" if x < 340 else "LEFT"
            elif x < 70:
                dir_h = "RIGHT"
            elif x > 150 and y > 300:
                dir_h = "LEFT"
            else:
                dir_h = "RIGHT" if x < 120 else "LEFT"
            if x > policy.CAVITY_X_MAX - 15:
                dir_h = "LEFT"
            air_phase = mid_i % 12
            if air_phase < 2:
                hold(session, 1, dir_h, "B", reason=f"{label}_climb_rel")
            elif air_phase < 4:
                opp = "LEFT" if dir_h == "RIGHT" else "RIGHT"
                hold(session, 1, opp, "A", reason=f"{label}_climb_wj")
            else:
                hold(
                    session, 1, dir_h, "B", "A", reason=f"{label}_climb_spin"
                )
            continue

        hold(session, 1, "RIGHT", "B", "A", reason=f"{label}_mid_fallback")



# Historical name used by product hop re-exports / docs.
run_bubble_mid_loop = run_mid_loop


def play_bubble_to_bat_hijump_clean(session: ControllerSession) -> SuperMetroidState:
    """Bubble Mountain (0xACB3 -> 0xB07A) col-6 IBJ + wall-kick top-gap crossing + 1 Super.

    Skips V9's double Save Room loop and avoids ``bubble_run_mid``'s 39k-frame
    delay-sensitive stall by climbing the enemy-free col-6 vertical air lane,
    waiting for the top-pillar Ripper II (0xCFFF) to clear before launching gap 2,
    and opening the Bat Cave green door with 1 Super.
    """
    from super_metroid.routes.controller_common import (
        ensure_beam_ready,
        morph_pose_confirmed,
        require_room,
        stand_fully,
        unmorph,
    )
    from super_metroid.routes.rooms.rooms import ROOM_BUBBLE

    label = "bubble_to_bat_hj_clean"
    env = session.env
    require_room(session, ROOM_BUBBLE, label)
    unmorph(session)
    ensure_beam_ready(session, label=label)
    ground_poses = frozenset({1, 2, 9, 10, 11, 12, 37, 38, 137, 138, 165, 166})

    # 1. Hop onto mid-left shelf then left onto col-6 IBJ launch shelf (y~472).
    hold(session, 10, "RIGHT", "B", reason=f"{label}_j1r")
    hold(session, 24, "RIGHT", "B", "A", reason=f"{label}_j1j")
    for _ in range(30):
        st = session.state
        if st.velocity_y == 0 and st.vertical_direction == 0 and st.samus_y <= 575:
            break
        hold(session, 1, "RIGHT", "B", reason=f"{label}_j1l")
    hold(session, 4, "LEFT", reason=f"{label}_j2f")
    hold(session, 28, "LEFT", "B", "A", reason=f"{label}_j2j")
    for _ in range(35):
        st = session.state
        if st.velocity_y == 0 and st.vertical_direction == 0 and st.pose in (1, 2, 9, 10, 37, 38):
            break
        hold(session, 1, "LEFT", reason=f"{label}_j2l")

    # 2. Morph on col 6 and vertical IBJ up open air to y <= 122 (auto-retry if bumped).
    morph_pose_confirmed(session, label=f"{label}_m")
    for _ in range(3):
        for _ in range(60):
            st = session.state
            if st.vertical_direction == 0 and st.samus_y >= 460:
                break
            btn = ("LEFT",) if st.samus_x > 96 else (("RIGHT",) if st.samus_x < 86 else ())
            hold(session, 1, *btn, reason=f"{label}_land")
        for _ in range(25):
            st = session.state
            if 86 <= st.samus_x <= 96:
                break
            hold(session, 1, "LEFT" if st.samus_x > 96 else "RIGHT", reason=f"{label}_al")
        hold(session, 8, reason=f"{label}_st")
        min_y, stall_f = session.state.samus_y, 0
        for t in range(950):
            st = session.state
            if st.samus_y <= 122:
                break
            if st.samus_y < min_y - 4:
                min_y, stall_f = st.samus_y, 0
            else:
                stall_f += 1
            if t > 180 and stall_f > 180 and st.samus_y > 380:
                break
            fire = (t in (0, 1, 45, 46)) or (t >= 45 and ((t - 45) % 26) in (0, 1))
            hold(session, 1, *(("X",) if fire else ()), reason=f"{label}_ibj")
        if session.state.samus_y <= 122:
            break
    else:
        raise TimeoutError(f"{label}: IBJ missed at ({session.state.samus_x},{session.state.samus_y})")

    # 3. Roll onto top-left ledge, stand, and clear any Geruta ahead.
    for _ in range(60):
        st = session.state
        if st.samus_x <= 52 and st.velocity_y == 0 and st.samus_y <= 165:
            break
        hold(session, 1, "LEFT", reason=f"{label}_tlr")
    stand_fully(session, label=f"{label}_tlu")
    for _ in range(30):
        if session.state.samus_x <= 36:
            break
        hold(session, 1, "LEFT", reason=f"{label}_tlb")
    hold(session, 3, "RIGHT", reason=f"{label}_tlf")
    for i in range(16):
        hold(session, 1, *(("RIGHT", "X") if i % 4 == 0 else ()), reason=f"{label}_tlc")

    def _ripper_x() -> int | None:
        ram = env.get_ram()  # type: ignore[attr-defined]
        for slot in range(16):
            b = 0x0F78 + slot * 0x40
            if (int(ram[b]) | (int(ram[b + 1]) << 8)) == 0xCFFF:
                return int(ram[b + 2]) | (int(ram[b + 3]) << 8)
        return None

    def _cross_gap(launch_x: int, land_x_min: int, wall_x_min: int) -> None:
        for _ in range(32):
            st = session.state
            if st.samus_x >= launch_x or st.velocity_y != 0:
                break
            hold(session, 1, "RIGHT", "B", reason=f"{label}_gr")
        prev_x, same, away_t = -1, 0, 0
        for _ in range(240):
            st = session.state
            if st.samus_x >= land_x_min and 125 <= st.samus_y <= 170 and st.velocity_y == 0 and st.pose in ground_poses:
                return
            if st.samus_y > 380:
                raise RuntimeError(f"{label}: fell crossing upper gap at ({st.samus_x},{st.samus_y})")
            if away_t > 0:
                away_t -= 1
                if st.samus_y <= 125:
                    away_t = 0
                    hold(session, 1, "RIGHT", "B", "A", reason=f"{label}_wjt")
                else:
                    hold(session, 1, "LEFT", "A", reason=f"{label}_wjr")
                prev_x, same = st.samus_x, 0
                continue
            if st.samus_x == prev_x and st.samus_x >= wall_x_min and 145 < st.samus_y < 330 and st.movement_type == 3:
                same += 1
            else:
                same = 0
            prev_x = st.samus_x
            if same >= 1:
                hold(session, 2, "LEFT", reason=f"{label}_wjl")
                hold(session, 1, "LEFT", "A", reason=f"{label}_wjk")
                away_t, same = 16, 0
                continue
            hold(session, 1, "RIGHT", "B", "A", reason=f"{label}_gj")
        raise TimeoutError(f"{label}: gap crossing timed out at ({session.state.samus_x},{session.state.samus_y})")

    # 4. Cross gap 1 onto mid-top pillar, wait for Ripper II lane clear, then cross gap 2.
    _cross_gap(68, 250, 244)
    for _ in range(24):
        if session.state.samus_x <= 278:
            break
        hold(session, 1, "LEFT", reason=f"{label}_g2b")
    for _ in range(4):
        if session.state.facing == 8:
            break
        hold(session, 1, "RIGHT", reason=f"{label}_g2f")
    # Wait up to 90f if Ripper II sits directly in the gap-2 launch corridor (x in [270..335]).
    for _ in range(90):
        rx = _ripper_x()
        if rx is None or not (270 <= rx <= 338):
            break
        hold(session, 1, reason=f"{label}_ripper_wait")
    _cross_gap(308, 405, 385)

    # 5. Hop onto Bat Cave door sill, open green door with 1 Super, and settle 0xB07A.
    return _open_bat_door(session, label)


# V11's searched climb: guides traced from the human tape's wall-kick route.
_CLIMB_CHORDS = ("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B", "X")


def _climb_leg(guide, goal_x, goal_y, **kw) -> BeamSpec:
    spec = dict(
        room=0xACB3, guide=guide, chords=_CLIMB_CHORDS, goal_x=goal_x, goal_y=goal_y,
        goal_grounded=True, chunk=3, width=300, per_cell=30, tube=80.0, max_frames=1500,
        extra_frames=15, smooth=True, max_drop=64, miss_cost=60.0, footing_quota=0.25,
    )
    return BeamSpec(**(spec | kw))


BUBBLE_CLIMB_LEGS = (
    # Entry to the far left of the door shelf: the next jump needs the run-up.
    _climb_leg(
        ((39, 651), (70, 640), (80, 575), (120, 600), (125, 540), (110, 500), (80, 430), (55, 395), (24, 395)),
        (18, 30), (370, 402),
    ),
    # Across to the right wall, kick up its face and land on the pillar.
    _climb_leg(
        ((24, 395), (46, 395), (73, 384), (113, 304), (153, 253), (193, 229), (233, 234), (253, 247),
         (267, 266), (258, 238), (236, 235), (255, 271), (263, 286), (252, 246), (241, 213), (231, 187),
         (240, 168), (244, 155), (243, 119), (261, 79), (276, 99), (287, 120), (297, 150)),
        (254, 322), (120, 162), max_drop=120, tube=40.0, speed_weight=4.0,
    ),
    # Over the second gap to the Bat Cave ledge.
    _climb_leg(
        ((297, 155), (319, 155), (330, 127), (343, 92), (369, 106), (395, 149), (405, 155),
         (413, 144), (427, 155), (441, 139), (475, 139)),
        (436, 500), (120, 162),
    ),
)


def play_bubble_to_bat_climb(session: ControllerSession) -> SuperMetroidState:
    """Bubble Mountain (0xACB3 -> 0xB07A) on searched wall-kick legs: no bomb jump."""
    from super_metroid.combat.enemies.scan import list_enemies
    from super_metroid.routes.controller_common import (
        ensure_beam_ready,
        fast_select_weapon,
        require_room,
        unmorph,
        wait_ordinary_room,
    )
    from super_metroid.routes.rooms.rooms import ROOM_BAT_CAVE, ROOM_BUBBLE
    from super_metroid.routes.skills.beam import with_pumps

    label = "bubble_to_bat_climb"
    require_room(session, ROOM_BUBBLE, label)
    if session.state.super_missiles < 1:
        raise RuntimeError(f"{label}: need >=1 Super for the Bat Cave door")
    unmorph(session)
    ensure_beam_ready(session, label=label)

    # Leg 1: climb to the outer save-room ledge (x in 54..96) without stalling on the shelf Sova.
    leg1 = _climb_leg(
        ((39, 651), (80, 601), (115, 548), (117, 499), (99, 463), (75, 400)),
        (54, 96),
        (370, 405),
        width=160,
        per_cell=20,
        miss_cost=50.0,
        energy_weight=2.0,
        max_damage=40,
        max_frames=160,
        extra_frames=12,
    )
    play_climb(session, (leg1,), label=f"{label}_1")

    # Leg 1b: open the left Save Room blue door cap (r22 c1) if needed so Samus can seat
    # at x=24..30 for full launch runway (the closed cap stops her at x=36, ~10px too short).
    st = session.state
    if st.samus_x > 30 or st.samus_y > 402:
        save_cap_tile = 0x10002 + 2 * (22 * 32 + 1)
        seat = BeamSpec(
            room=ROOM_BUBBLE,
            guide=((st.samus_x, st.samus_y), (48, 395), (27, 395)),
            chords=("-", "L", "R", "L+B", "R+B", "A", "L+A", "L+B+A", "R+B+A", "L+X", "X"),
            goal="region",
            goal_x=(22, 31),
            goal_y=(370, 402),
            goal_grounded=True,
            goal_words=((0x0A1C, 1, 1),),
            watch=((save_cap_tile, 0x1000), (0x0CCE, 1)),
            reward=((save_cap_tile, 0x1000, 0, 80.0),),
            chunk=3,
            width=120,
            per_cell=18,
            tube=72.0,
            max_drop=48,
            energy_weight=1.0,
            max_damage=40,
            max_frames=120,
            smooth=True,
        )
        play_beam(session, seat, label=f"{label}_1b")
    for _ in range(14):
        st = session.state
        if st.facing == 8 and st.pose in (1, 9, 11) and st.velocity_x == 0:
            break
        hold(session, 1, "RIGHT", reason=f"{label}_face_r")

    # Clear any Sova left on the save-shelf runway (including one jumped over by leg 1b).
    def _shelf_sova() -> object | None:
        return next(
            (e for e in list_enemies(session) if e.enemy_id == 0xD63F and e.hp > 0 and e.x < 95 and 385 <= e.y <= 420),
            None,
        )

    if _shelf_sova() is not None:
        hold(session, 3, "DOWN", reason=f"{label}_sova_cr")
        for _ in range(8):
            if _shelf_sova() is None:
                break
            hold(session, 2, "X", reason=f"{label}_sova_x")
            hold(session, 10, reason=f"{label}_sova_cd")
        hold(session, 3, "UP", reason=f"{label}_sova_up")

    # Leg 2: Hi-Jump wall-kick up the right face onto the middle pillar (with proven fallback).
    st = session.state
    hj_guide = (
        (st.samus_x, st.samus_y), (45, 395), (70, 389), (113, 300), (160, 243), (208, 230),
        (255, 264), (266, 282), (253, 236), (248, 214), (244, 183), (255, 139), (272, 144),
    )
    leg2 = replace(
        BUBBLE_CLIMB_LEGS[1],
        guide=hj_guide,
        tube=76.0,
        max_drop=120,
        max_damage=50,
        energy_weight=1.0,
        width=280,
        per_cell=28,
        max_frames=320,
    )
    try:
        play_climb(session, (leg2,), label=f"{label}_2")
    except TimeoutError:
        st = session.state
        play_climb(
            session,
            (replace(
                BUBBLE_CLIMB_LEGS[1],
                guide=((st.samus_x, st.samus_y), *BUBBLE_CLIMB_LEGS[1].guide[1:]),
                tube=88.0,
                width=360,
                max_damage=60,
                energy_weight=1.0,
            ),),
            label=f"{label}_2_fb",
        )

    # Leg 3: cross gap 2 onto the upper Bat Cave door sill (y=139), then open green door on the run.
    st = session.state
    leg3 = replace(
        BUBBLE_CLIMB_LEGS[2],
        guide=((st.samus_x, st.samus_y), *BUBBLE_CLIMB_LEGS[2].guide[1:]),
        goal_x=(442, 495),
        goal_y=(120, 146),
        width=200,
        per_cell=24,
        max_frames=240,
    )
    play_climb(session, (leg3,), label=f"{label}_3")
    return _open_bat_door(session, label)


_DIRECT_CLIMB_CHORDS = (
    "-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B",
    "X", "R+X", "R+B+X",
)
_DIRECT_CLIMB_GUIDE = (
    (39, 645), (85, 620), (115, 555), (165, 535), (225, 515),
    (268, 465), (275, 415), (265, 360), (258, 305), (255, 250),
    (252, 195), (252, 150), (272, 145),
)
_BAT_GAP_DOOR_CHORDS = (
    "-", "R", "L", "R+B", "A", "R+A", "R+B+A",
    "R+B+X", "R+X", "R+A+X", "R+B+A+X", "X", "R+B+Y", "R+Y",
)


def _play_bat_gap_and_door_fast(session: ControllerSession, label: str) -> SuperMetroidState | None:
    """Searched Gap-2 jump + midair Super green door open -> settled Bat Cave."""
    from super_metroid.routes.controller_common import fast_select_weapon, wait_ordinary_room
    from super_metroid.routes.rooms.rooms import ROOM_BAT_CAVE, ROOM_BUBBLE
    from super_metroid.routes.skills.beam import with_pumps

    if session.state.super_missiles < 1:
        return None
    if session.state.selected_item != 2:
        fast_select_weapon(session, 2, label=f"{label}_sel_s")
    st = session.state
    entry_s = st.super_missiles
    door_tile = 0x10002 + 2 * (6 * 32 + 30)
    run_pt = ((298, 139),) if st.samus_x < 292 else ()
    gap_spec = BeamSpec(
        room=ROOM_BUBBLE,
        guide=((st.samus_x, st.samus_y), *run_pt, (350, 110), (410, 122), (455, 139), (496, 139)),
        chords=with_pumps(_BAT_GAP_DOOR_CHORDS),
        goal="door",
        goal_x=(460, 512),
        goal_y=(96, 168),
        need=((0x09CA, 1, entry_s), (0x09CA, 1, entry_s - 1)),
        watch=((door_tile, 0x1000), (0x09CA, 1), (0x09D2, 1), (0x0CCE, 2)),
        reward=((door_tile, 0x1000, 8, 200.0), (door_tile, 0x1000, 0, 320.0)),
        chunk=2,
        width=260,
        per_cell=28,
        tube=96.0,
        speed_weight=14.0,
        energy_weight=2.0,
        max_damage=40,
        max_frames=160,
        extra_frames=6,
        smooth=True,
    )
    try:
        play_beam(session, gap_spec, label=f"{label}_gap_door")
    except (RuntimeError, TimeoutError):
        return None
    st_out = wait_ordinary_room(session, ROOM_BAT_CAVE, settle_frames=280, label=label)
    if st_out.selected_item != 0:
        hold(session, 1, "Y", reason=f"{label}_beam")
    return session.state


def play_prkd_bubble_to_bat_cave(session: ControllerSession) -> SuperMetroidState:
    """Scale Bubble Mountain directly up the central pillar, take Cacatac Super if needed, enter Bat Cave."""
    from super_metroid.combat.enemies.scan import list_enemies
    from super_metroid.routes.controller_common import ensure_beam_ready, require_room
    from super_metroid.routes.rooms.rooms import ROOM_BUBBLE
    from super_metroid.routes.skills.beam import with_pumps

    label = "prkd_bubble_to_bat_cave"
    require_room(session, ROOM_BUBBLE, label)
    ensure_beam_ready(session, label=label)

    # Fast Zeni-style direct central-pillar wall-kick climb (skips the Save Room detour).
    # When S>=2 or M>=5 (Zeni no-farm tier), no grounded Cacatac stop is required on the pillar.
    need_cacatac = session.state.super_missiles < 2 and session.state.missiles < 5
    climbed = False
    if session.state.equipped_items & 0x0100:
        st0 = session.state
        direct_leg = BeamSpec(
            room=ROOM_BUBBLE,
            guide=((st0.samus_x, st0.samus_y),) + _DIRECT_CLIMB_GUIDE[1:],
            chords=with_pumps(_DIRECT_CLIMB_CHORDS),
            goal="region",
            goal_x=(254, 322),
            goal_y=(118, 162),
            goal_grounded=need_cacatac,
            chunk=3,
            width=360,
            per_cell=34,
            tube=96.0,
            speed_weight=10.0,
            energy_weight=1.5,
            max_damage=45,
            max_frames=340,
            extra_frames=12,
            smooth=True,
            max_drop=96,
            miss_cost=55.0,
            footing_quota=0.25,
        )
        try:
            play_climb(session, (direct_leg,), label=f"{label}_direct")
            climbed = True
        except TimeoutError:
            pass

    lower, middle, upper = BUBBLE_CLIMB_LEGS
    if not climbed:
        play_climb(session, (lower,), label=f"{label}_1")
        # Clear any Sova (especially one frozen by leg 1) blocking the launch shelf runway.
        def _shelf_sova() -> object | None:
            return next(
                (e for e in list_enemies(session) if e.enemy_id == 0xD63F and e.hp > 0 and e.x < 90 and 385 <= e.y <= 420),
                None,
            )
        if _shelf_sova() is not None:
            for _ in range(12):
                st = session.state
                if st.facing == 8 and st.pose in (1, 9, 11):
                    break
                hold(session, 1, "RIGHT", reason=f"{label}_tr")
            hold(session, 3, "DOWN", reason=f"{label}_cr")
            for _ in range(8):
                if _shelf_sova() is None:
                    break
                hold(session, 2, "X", reason=f"{label}_ss")
                hold(session, 10, reason=f"{label}_sw")
            hold(session, 3, "UP", reason=f"{label}_st")
        here = (session.state.samus_x, session.state.samus_y)
        hj_guide = (
            here, (45, 395), (70, 389), (113, 300), (160, 243), (208, 230),
            (255, 264), (266, 282), (253, 236), (248, 214), (244, 183), (255, 139), (272, 144),
        )
        safe_mid = replace(middle, goal_grounded=True, goal_x=(260, 316))
        wide_mid = replace(safe_mid, guide=hj_guide, tube=64.0, max_drop=120, max_damage=30, width=300, per_cell=30, max_frames=260)
        if session.state.equipped_items & 0x0100:
            try:
                play_climb(session, (wide_mid,), label=f"{label}_2_hj")
            except TimeoutError:
                play_climb(session, (safe_mid,), label=f"{label}_2")
        else:
            play_climb(session, (safe_mid,), label=f"{label}_2")

    if session.state.super_missiles < 2 and session.state.missiles < 5:
        st = session.state
        cacatac = next((enemy for enemy in list_enemies(session) if enemy.enemy_id == 0xCFFF), None)
        if cacatac is None:
            raise RuntimeError(f"{label}: upper Cacatac missing at the pillar")
        hp = 0x0F8C + 0x40 * cacatac.slot
        freeze = 0x0F9E + 0x40 * cacatac.slot
        supers = 0x09CA
        want_s = st.super_missiles + 1
        play_beam(session, BeamSpec(
            room=ROOM_BUBBLE, guide=((st.samus_x, st.samus_y), (285, 155), (268, 149)),
            chords=("-", "L", "R", "X", "L+X", "R+X", "D+X", "L+A+X", "R+A+X", "A", "R+A", "L+A", "R+B", "R+B+X"),
            goal_x=(248, 322), goal_y=(105, 166), goal_words=((supers, 1, want_s),),
            watch=((hp, 1), (freeze, 32), (0x0CCE, 2), (0x05B6, 4)),
            reward=((freeze, 1, 0, -50.0), (hp, 1, 0, 100.0), (supers, 1, want_s, 250.0)),
            width=130, per_cell=18, chunk=2, max_frames=175, tube=48.0, energy_weight=2.0,
            smooth=True,
        ), label=f"{label}_cacatac")

    fast_out = _play_bat_gap_and_door_fast(session, label)
    if fast_out is not None:
        return fast_out
    ensure_beam_ready(session, label=f"{label}_fb_beam")
    st = session.state
    play_climb(session, (replace(upper, guide=((st.samus_x, st.samus_y), *upper.guide[1:])),), label=label)
    return _open_bat_door(session, label)


def _open_bat_door(session: ControllerSession, label: str) -> SuperMetroidState:
    """From the top-right ledge: select Super on the run, fire once, cancel to beam, enter Bat Cave."""
    from super_metroid.routes.controller_common import wait_ordinary_room
    from super_metroid.routes.rooms.rooms import ROOM_BAT_CAVE

    s0 = session.state.super_missiles
    fired = False
    sel_cd = 0
    for f in range(220):
        st = session.state
        if st.room_id == ROOM_BAT_CAVE or st.door_transition:
            st_out = wait_ordinary_room(session, ROOM_BAT_CAVE, settle_frames=280, label=label)
            if st_out.selected_item != 0:
                hold(session, 1, "Y", reason=f"{label}_beam")
            return session.state
        if not fired and st.super_missiles < s0:
            fired = True
        if st.samus_y > 144 and st.vertical_direction == 0:
            hold(session, 10, "RIGHT", "B", "A", reason=f"{label}_sh")
            continue
        btns: list[str] = ["RIGHT", "B"]
        if not fired:
            if st.selected_item != 2:
                if sel_cd == 0:
                    btns.append("SELECT")
                    sel_cd = 2
            elif st.samus_x >= 425 and 130 <= st.samus_y <= 144 and st.facing == 8 and st.pose != 17:
                if f % 2 == 0:
                    btns.append("X")
                if st.samus_x >= 470:
                    btns = [b for b in btns if b not in ("RIGHT", "B")]
            elif st.samus_x >= 468 and 130 <= st.samus_y <= 144 and st.pose == 17:
                btns = ["RIGHT"]
        else:
            if st.selected_item != 0:
                btns.append("Y")
            elif f % 9 == 0 and st.samus_x >= 470 and st.pose != 17:
                btns.append("X")
            elif st.pose == 9:
                btns.append("L")
        if sel_cd > 0:
            sel_cd -= 1
        st2 = hold(session, 1, *btns, reason=f"{label}_in")
        if not fired and st2.super_missiles < s0:
            fired = True
    raise TimeoutError(
        f"{label}: Bat Cave door missed at ({session.state.samus_x},{session.state.samus_y}) "
        f"s0={s0} S={session.state.super_missiles} sel={session.state.selected_item} "
        f"pose={session.state.pose} facing={session.state.facing} fired={fired}"
    )
