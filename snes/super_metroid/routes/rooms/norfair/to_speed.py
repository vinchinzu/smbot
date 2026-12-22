"""Bat Cave → Speed Booster Hall pure controller (K4.5).

Source: ``scratch/post_bat_cave_continuous`` / ``post_bubble_to_bat_pure``
(room ``0xB07A``, left blue lip ~x=39 y=395).

Geometry (1×2 heated shaft, sm-json-data + live recon 2026-08-05):

* Bottom-left blue door (from Bubble) → top-right blue door (Speed Hall).
* Floor is segmented with lava gaps; door ledge ends ~x=66–80.
* Ceiling shot-block hole sits ~x=140–160 (underside ~y=323).
* Hi-Jump through hole lands mid pocket ~(171,251) — **not** the door shelf.
  That pocket has a solid ceiling at ~y=211 until another UP+X clear opens it.
* After cavity ceiling clear (~60f UP+X), jump peaks y≈99 onto door shelf
  (y≤160, x≥180 open-loops RIGHT → ordinary Speed Hall ``0xACF0``).

Caps: Morph, Bombs, Missiles, Supers, Hi-Jump, Varia — no Speed.
"""

from __future__ import annotations

from collections.abc import Callable

from super_metroid.ram import SuperMetroidState
from super_metroid.routes.controller_common import (
    hold,
    require_room,
    select_weapon,
    unmorph,
    wait_ordinary_room,
)
from super_metroid.routes.skills.geometry import STANDING_POSES
from super_metroid.routes.rooms.rooms import (
    ITEM_SPEED,
    ROOM_BAT_CAVE,
    ROOM_SPEED,
    ROOM_SPEED_HALL,
)
from super_metroid.routes.runtime import ControllerSession
from super_metroid.routes.skills.knockback import (
    escape_knockback_spin,
    is_knockback,
)

# Live pins from post_bat_cave_continuous + pure recon (2026-08-05).
_DOOR_LEDGE_X_MAX = 66
_MID_FLOOR_X = (100, 170)
# Shot-block hole is narrow: pure source at x≈157 stays solid (peak y≈331);
# x∈[148,154] opens (peak y≈228 → cavity). Prefer center ~151.
_HOLE_X = (148, 154)
_HOLE_TARGET_X = 151
_HOLE_CEILING_Y = 323
_DOOR_SHELF_Y = 160
_CAVITY_Y = (230, 290)
_FLOOR_Y = 395
_LAVA_Y = 430

_LAND_FRAMES = 60
_SHOT_BURSTS = 14
_SHOT_TRAVEL = 3
_GAP_RUNUP = 6
_GAP_JUMP_FRAMES = 55
_HOLE_SPAM_FRAMES = 180
_HOLE_JUMP_FRAMES = 90
_CAVITY_CEILING_SPAM = 90  # opens solid above (171,251); 60f min live
_CAVITY_JUMP_FRAMES = 100
_CLIMB_ATTEMPTS = 6
_UPPER_DOOR_FRAMES = 500
_SETTLE_FRAMES = 320
_TOTAL_BUDGET = 4500


def _land_door_ledge(session: ControllerSession, label: str) -> SuperMetroidState:
    """Settle standing on the bottom-left door ledge."""
    for _ in range(_LAND_FRAMES):
        state = hold(session, 1, reason=f"{label}_land")
        if (
            state.velocity_y == 0
            and state.pose in STANDING_POSES
            and state.samus_y < _LAVA_Y
        ):
            return state
    return session.state


def _face_right_no_walk(session: ControllerSession, label: str) -> None:
    """Face right without walking off the short door ledge."""
    hold(session, 2, "RIGHT", reason=f"{label}_face")
    hold(session, 3, reason=f"{label}_face_settle")


def _shoot_ceiling_hole(session: ControllerSession, label: str) -> None:
    """Angle-up / up beam pressure on the lower ceiling shot block from door."""
    select_weapon(session, 0)
    _face_right_no_walk(session, label)
    for i in range(_SHOT_BURSTS):
        state = session.state
        if state.samus_x > _DOOR_LEDGE_X_MAX:
            hold(session, 1, "LEFT", reason=f"{label}_ledge_back")
            continue
        if i % 2 == 0:
            hold(session, 1, "R", "X", reason=f"{label}_angle_shot")
        else:
            hold(session, 1, "UP", "X", reason=f"{label}_up_shot")
        hold(session, _SHOT_TRAVEL, reason=f"{label}_shot_travel")


def _gap_skip_to_mid(session: ControllerSession, label: str) -> SuperMetroidState:
    """Door ledge → mid floor segment (~x 100–170, y≈395) over the lava gap."""
    for _ in range(_GAP_RUNUP):
        hold(session, 1, "RIGHT", "B", reason=f"{label}_gap_runup")
    for frame in range(_GAP_JUMP_FRAMES):
        state = hold(session, 1, "RIGHT", "B", "A", reason=f"{label}_gap_jump")
        if state.room_id != ROOM_BAT_CAVE:
            return state
        if (
            frame > 20
            and state.velocity_y == 0
            and state.samus_y < _LAVA_Y
            and state.samus_x > _MID_FLOOR_X[0]
        ):
            break
    for _ in range(40):
        state = hold(session, 1, reason=f"{label}_gap_land")
        if (
            state.velocity_y == 0
            and state.samus_y < _LAVA_Y
            and state.pose in STANDING_POSES
        ):
            break
    return session.state


def _clear_shot_block_under_hole(session: ControllerSession, label: str) -> None:
    """Stand under the hole and spam UP+X until the lower shot block yields.

    Re-center if drift leaves the narrow open band (x>154 fails pure source).
    """
    select_weapon(session, 0)
    for _ in range(_HOLE_SPAM_FRAMES):
        state = session.state
        if state.samus_y >= _LAVA_Y or state.room_id != ROOM_BAT_CAVE:
            return
        if is_knockback(state):
            escape_knockback_spin(
                session,
                prefer_dir="LEFT",
                run_frames=3,
                spin_frames=12,
                label=label,
            )
            continue
        if state.velocity_y == 0 and state.samus_x < _HOLE_X[0]:
            hold(session, 1, "RIGHT", reason=f"{label}_hole_recenter")
            continue
        if state.velocity_y == 0 and state.samus_x > _HOLE_X[1]:
            hold(session, 1, "LEFT", reason=f"{label}_hole_recenter")
            continue
        hold(session, 1, "UP", "X", reason=f"{label}_hole_spam")


def _lava_recover(session: ControllerSession, label: str) -> None:
    """Spin-escape left toward the door ledge from lava (assist energy)."""
    for _ in range(40):
        state = hold(session, 1, "LEFT", "B", "A", reason=f"{label}_lava")
        if state.samus_y < _FLOOR_Y + 10 and state.velocity_y == 0:
            break
    for _ in range(20):
        hold(session, 1, reason=f"{label}_lava_settle")


def _walk_to_hole_band(session: ControllerSession, label: str) -> bool:
    """Grounded walk under hole center without dashing into lava. True if banded."""
    for _ in range(70):
        state = session.state
        if state.samus_y >= _LAVA_Y:
            return False
        if (
            _HOLE_X[0] <= state.samus_x <= _HOLE_X[1]
            and state.velocity_y == 0
            and state.samus_y < _LAVA_Y
        ):
            return True
        if state.velocity_y != 0:
            hold(session, 1, reason=f"{label}_hole_air")
            continue
        # No B dash — short mid platforms; dash walks off into lava.
        face = "RIGHT" if state.samus_x < _HOLE_TARGET_X else "LEFT"
        hold(session, 1, face, reason=f"{label}_to_hole")
    st = session.state
    return _HOLE_X[0] <= st.samus_x <= _HOLE_X[1] and st.samus_y < _LAVA_Y


def _on_door_shelf(state: SuperMetroidState) -> bool:
    return (
        state.room_id == ROOM_BAT_CAVE
        and state.velocity_y == 0
        and state.samus_y <= _DOOR_SHELF_Y
        and state.pose in STANDING_POSES | {9, 10, 11}
    )


def _in_cavity(state: SuperMetroidState) -> bool:
    return (
        state.room_id == ROOM_BAT_CAVE
        and _CAVITY_Y[0] <= state.samus_y <= _CAVITY_Y[1]
        and state.samus_x >= 140
    )


def _jump_through_hole(
    session: ControllerSession, label: str
) -> tuple[SuperMetroidState, int]:
    """Jump through lower hole; natural land is cavity ~(171,251).

    Door shelf is a second climb from cavity after clearing the upper ceiling.
    """
    min_y = session.state.samus_y
    for frame in range(_HOLE_JUMP_FRAMES):
        state = session.state
        min_y = min(min_y, state.samus_y)
        if state.room_id != ROOM_BAT_CAVE:
            return state, min_y
        if is_knockback(state):
            escape_knockback_spin(
                session,
                prefer_dir="RIGHT",
                run_frames=4,
                spin_frames=16,
                label=label,
                stop_room_id=ROOM_SPEED_HALL,
            )
            continue
        if _on_door_shelf(state):
            return state, min_y
        if (
            frame > 40
            and state.velocity_y == 0
            and _in_cavity(state)
        ):
            return state, min_y
        if frame < 16:
            hold(session, 1, "A", reason=f"{label}_hole_up")
        else:
            hold(session, 1, "RIGHT", "B", "A", "X", reason=f"{label}_hole_R")
    return session.state, min_y


def _settle_cavity(session: ControllerSession, label: str) -> SuperMetroidState:
    """Escape gamet knockback and stand in the mid pocket."""
    for _ in range(60):
        state = session.state
        if state.room_id != ROOM_BAT_CAVE:
            return state
        if is_knockback(state):
            escape_knockback_spin(
                session,
                prefer_dir="LEFT",
                run_frames=4,
                spin_frames=14,
                label=label,
            )
            continue
        if state.velocity_y == 0 and state.pose in STANDING_POSES | {9, 10, 11, 230}:
            # pose 230 = hit-land settle; one idle then done
            hold(session, 2, reason=f"{label}_cavity_settle")
            return session.state
        hold(session, 1, reason=f"{label}_cavity_fall")
    return session.state


def _cavity_to_door_shelf(
    session: ControllerSession, label: str
) -> tuple[SuperMetroidState, int]:
    """Clear shot-block ceiling above cavity, jump to door shelf (y≤160).

    Live recon (2026-08-05): without UP+X, cavity jumps peak y≈211 (solid).
    After ≥60f UP+X from ~(171,251), jump peaks y≈99 and lands shelf ~x=192.
    """
    min_y = session.state.samus_y
    select_weapon(session, 0)

    for _ in range(_CAVITY_CEILING_SPAM):
        state = session.state
        if state.room_id != ROOM_BAT_CAVE:
            return state, min_y
        if state.samus_y >= _LAVA_Y:
            return state, min_y
        if is_knockback(state):
            escape_knockback_spin(
                session,
                prefer_dir="LEFT",
                run_frames=3,
                spin_frames=12,
                label=label,
            )
            continue
        # Stay roughly under the ceiling hole band.
        if state.velocity_y == 0 and state.samus_x < 150:
            hold(session, 1, "RIGHT", reason=f"{label}_cavity_center")
            continue
        if state.velocity_y == 0 and state.samus_x > 180:
            hold(session, 1, "LEFT", reason=f"{label}_cavity_center")
            continue
        hold(session, 1, "UP", "X", reason=f"{label}_cavity_ceil")

    for frame in range(_CAVITY_JUMP_FRAMES):
        state = session.state
        min_y = min(min_y, state.samus_y)
        if state.room_id == ROOM_SPEED_HALL:
            return state, min_y
        if state.room_id != ROOM_BAT_CAVE:
            return state, min_y
        if is_knockback(state):
            escape_knockback_spin(
                session,
                prefer_dir="RIGHT",
                run_frames=4,
                spin_frames=14,
                label=label,
                stop_room_id=ROOM_SPEED_HALL,
            )
            continue
        if _on_door_shelf(state) and frame > 25:
            return state, min_y
        if frame < 20:
            hold(session, 1, "A", reason=f"{label}_shelf_up")
        else:
            hold(session, 1, "RIGHT", "B", "A", "X", reason=f"{label}_shelf_R")
    return session.state, min_y


def _climb_toward_upper(
    session: ControllerSession, label: str
) -> tuple[SuperMetroidState, int, int]:
    """Hole clear → cavity land → cavity ceiling clear → door shelf.

    Returns (state, min_y, attempts).
    """
    min_y = session.state.samus_y
    for attempt in range(_CLIMB_ATTEMPTS):
        state = session.state
        if state.room_id != ROOM_BAT_CAVE:
            return state, min_y, attempt
        if _on_door_shelf(state):
            return state, min_y, attempt
        if state.room_id == ROOM_SPEED_HALL:
            return state, min_y, attempt

        if state.samus_y >= _LAVA_Y:
            _lava_recover(session, label)
            if session.state.samus_x < 80 and session.state.samus_y < _LAVA_Y:
                _gap_skip_to_mid(session, label)
            continue

        # Already in cavity: second-stage climb.
        if _in_cavity(state) or (
            state.samus_y < 320 and state.samus_y > _DOOR_SHELF_Y and state.samus_x >= 140
        ):
            _settle_cavity(session, label)
            state, jump_min = _cavity_to_door_shelf(session, label)
            min_y = min(min_y, jump_min)
            if state.room_id != ROOM_BAT_CAVE or _on_door_shelf(state):
                return state, min_y, attempt
            continue

        # Lower floor: align under hole and first jump.
        if state.samus_y >= 340:
            if not _walk_to_hole_band(session, label):
                if session.state.samus_y >= _LAVA_Y:
                    continue
                if session.state.samus_x < 80:
                    _gap_skip_to_mid(session, label)
                continue
            for _ in range(12):
                st = hold(session, 1, reason=f"{label}_hole_settle")
                if st.velocity_y == 0 and st.pose in STANDING_POSES:
                    break
            _clear_shot_block_under_hole(session, label)
            state, jump_min = _jump_through_hole(session, label)
            min_y = min(min_y, jump_min)
            if state.room_id != ROOM_BAT_CAVE or _on_door_shelf(state):
                return state, min_y, attempt
            _settle_cavity(session, label)
            continue

        # Mid-air / odd band: idle a few frames then reclassify.
        hold(session, 1, reason=f"{label}_reclass")

    return session.state, min_y, _CLIMB_ATTEMPTS


def _upper_to_speed_hall(
    session: ControllerSession, label: str
) -> SuperMetroidState:
    """Door shelf (y≤160) → right blue door → ordinary Speed Hall."""
    select_weapon(session, 0)
    min_y = session.state.samus_y
    max_x = session.state.samus_x
    for frame in range(_UPPER_DOOR_FRAMES):
        state = session.state
        if state.room_id == ROOM_SPEED_HALL:
            break
        if state.room_id != ROOM_BAT_CAVE:
            break
        min_y = min(min_y, state.samus_y)
        max_x = max(max_x, state.samus_x)

        if state.samus_y > 350:
            raise TimeoutError(
                f"{label}: fell from upper band before door; "
                f"room=0x{state.room_id:04X} pose={state.pose} "
                f"xy=({state.samus_x},{state.samus_y}) min_y={min_y} max_x={max_x} "
                f"door_transition={state.door_transition}"
            )

        if is_knockback(state):
            escape_knockback_spin(
                session,
                prefer_dir="RIGHT",
                run_frames=6,
                spin_frames=24,
                label=label,
                stop_room_id=ROOM_SPEED_HALL,
            )
            continue

        # Dropped back into cavity — re-clear and re-jump.
        if state.samus_y > 200:
            if _in_cavity(state) or state.velocity_y == 0:
                _settle_cavity(session, label)
                state, jump_min = _cavity_to_door_shelf(session, label)
                min_y = min(min_y, jump_min)
                if state.room_id == ROOM_SPEED_HALL:
                    break
            else:
                hold(session, 1, "UP", "X", reason=f"{label}_reclear")
            continue

        # Door shelf: shoot-run right to blue door.
        phase = frame % 20
        if phase < 8:
            hold(session, 1, "RIGHT", "B", "X", reason=f"{label}_upper_run")
        elif phase < 12:
            hold(session, 1, "RIGHT", "B", "A", "X", reason=f"{label}_upper_hop")
        elif phase < 16:
            hold(session, 1, "RIGHT", "X", reason=f"{label}_upper_shoot")
        else:
            hold(session, 1, "R", "X", reason=f"{label}_upper_ang")
    else:
        state = session.state
        raise TimeoutError(
            f"{label}: top-right door missed before room "
            f"0x{ROOM_SPEED_HALL:04X}; room=0x{state.room_id:04X} "
            f"pose={state.pose} xy=({state.samus_x},{state.samus_y}) "
            f"min_y={min_y} max_x={max_x} door_transition={state.door_transition}"
        )

    return wait_ordinary_room(
        session,
        ROOM_SPEED_HALL,
        settle_frames=_SETTLE_FRAMES,
        label=label,
    )


def play_bat_cave_to_speed_hall(session: ControllerSession) -> SuperMetroidState:
    """Bat Cave left lip → ordinary Speed Booster Hall via top-right door.

    Path: door shots → gap-skip → hole clear → cavity land → cavity ceiling
    clear → door shelf → right blue door.
    """
    label = "bat_cave_to_speed_hall"
    require_room(session, ROOM_BAT_CAVE, label)

    start_frame = session.frame
    _land_door_ledge(session, label)
    _shoot_ceiling_hole(session, label)
    _gap_skip_to_mid(session, label)

    state, min_y, attempts = _climb_toward_upper(session, label)

    if state.room_id == ROOM_SPEED_HALL:
        return wait_ordinary_room(
            session,
            ROOM_SPEED_HALL,
            settle_frames=_SETTLE_FRAMES,
            label=label,
        )

    if state.room_id == ROOM_BAT_CAVE and (
        _on_door_shelf(state) or state.samus_y < 300
    ):
        return _upper_to_speed_hall(session, label)

    if session.frame - start_frame > _TOTAL_BUDGET:
        state = session.state
        raise TimeoutError(
            f"{label}: budget exceeded; room=0x{state.room_id:04X} "
            f"pose={state.pose} xy=({state.samus_x},{state.samus_y}) "
            f"min_y={min_y} attempts={attempts} "
            f"door_transition={state.door_transition}"
        )

    state = session.state
    raise TimeoutError(
        f"{label}: upper band / Speed Hall missed; room=0x{state.room_id:04X} "
        f"pose={state.pose} xy=({state.samus_x},{state.samus_y}) "
        f"min_y={min_y} attempts={attempts} hole_ceiling_y={_HOLE_CEILING_Y} "
        f"door_transition={state.door_transition} "
        f"frames={session.frame - start_frame}"
    )


# --- Speed Hall (0xACF0) → Speed Booster room collect (0xAD1B) ---------------
# Live pure from post_bat_cave_to_speed_hall_pure (2026-08-05):
# * Hold RIGHT+B the whole incline — crumble bridges hold under dash.
# * Right red Super door ~x≥2950, y≈395 (bottom-right of 12-screen hall).
# * Speed room: left lip ~(39,139) → hop onto chozo shelf ~x=165–175 → item.

_HALL_DASH_FRAMES = 900
_HALL_DOOR_X = 2950
_HALL_DOOR_BACKOFF = 10
_HALL_SUPER_FUSE = 70
_HALL_ENTER_FRAMES = 500
_SPEED_SETTLE = 320
_SPEED_COLLECT_FRAMES = 280
_SPEED_FANFARE = 500
_HALL_TO_SPEED_BUDGET = 3500


def _dash_speed_hall(
    session: ControllerSession,
    label: str,
    *,
    shoot_super_door: bool = False,
) -> SuperMetroidState:
    """Arm-pump RIGHT+B across Speed Hall, optionally opening the red door on the run."""
    max_x = session.state.samus_x
    fired_super = False
    super_before = session.state.super_missiles
    use_super = shoot_super_door and super_before > 0
    sel_cd = 0
    door_stall = 0
    braked = False
    if use_super and session.state.pose in (25, 26):
        hold(session, 1, "RIGHT", "B", "UP", reason=f"{label}_entry_unspin")
    for frame in range(_HALL_DASH_FRAMES):
        st = session.state
        if st.room_id == ROOM_SPEED or st.door_transition:
            return st
        if st.room_id != ROOM_SPEED_HALL:
            break
        max_x = max(max_x, st.samus_x)
        if st.samus_x >= _HALL_DOOR_X:
            if not use_super:
                if st.velocity_y == 0 and st.pose in STANDING_POSES:
                    return st
            else:
                door_stall += 1
                if door_stall > 55:
                    return st
        # Brief 1f speed-carry modulation before the open hatch so Samus enters
        # Speed Booster Room grounded at the dash-carry band that unlocks R098's
        # fast pedestal grab + fast left exit (713f exact WR tie, -37f chained).
        if use_super and fired_super and not braked and st.samus_x >= 3008:
            braked = True
            hold(session, 1, reason=f"{label}_carry_mod")
            continue
        btns: list[str] = ["RIGHT", "B"]
        want_shoot = (
            use_super
            and not fired_super
            and st.samus_x >= 2780
            and st.samus_y >= 390
            and st.pose in (1, 9, 11)
            and st.selected_item == 2
        )
        if want_shoot:
            btns.append("X")
        else:
            # Arm-pump: alternate L on pose 9/11 (run right) -> pose 17 (+1.25 px/f).
            if st.pose in (9, 11) and not braked:
                btns.append("L")
            if use_super:
                if not fired_super and st.super_missiles < super_before:
                    fired_super = True
                if not fired_super and st.samus_x >= 2100 and st.selected_item != 2:
                    if sel_cd == 0:
                        btns.append("SELECT")
                        sel_cd = 2
                elif fired_super and st.selected_item != 0:
                    btns.append("Y")
        if sel_cd > 0:
            sel_cd -= 1
        state = hold(session, 1, *btns, reason=f"{label}_dash")
        if use_super and not fired_super and state.super_missiles < super_before:
            fired_super = True
    else:
        state = session.state
        raise TimeoutError(
            f"{label}: hall dash missed door band; room=0x{state.room_id:04X} "
            f"pose={state.pose} xy=({state.samus_x},{state.samus_y}) max_x={max_x}"
        )
    return session.state


def _open_speed_hall_red_door(
    session: ControllerSession, label: str
) -> SuperMetroidState:
    """Back off the right red hatch, open it, and settle in Speed Booster Room."""
    if session.state.room_id == ROOM_SPEED:
        return wait_ordinary_room(
            session, ROOM_SPEED, settle_frames=_SPEED_SETTLE, label=label
        )

    unmorph(session)
    hold(session, _HALL_DOOR_BACKOFF, "LEFT", reason=f"{label}_door_back")
    hold(session, 10, reason=f"{label}_door_settle")
    use_super = session.state.super_missiles > 0
    if not use_super and session.state.missiles < 5:
        raise RuntimeError(f"{label}: red hatch needs one Super or five Missiles")
    select_weapon(session, 2 if use_super else 1)
    hold(session, 4, "RIGHT", reason=f"{label}_face_door")
    hold(session, 4, reason=f"{label}_face_release")
    if use_super:
        hold(session, 2, "RIGHT", "X", reason=f"{label}_super")
        hold(session, _HALL_SUPER_FUSE, reason=f"{label}_fuse")
    else:
        remaining = session.state.missiles - 5
        for frame in range(180):
            if session.state.missiles == remaining:
                break
            hold(session, 1, *(("X",) if frame % 6 < 2 else ()), reason=f"{label}_missiles")
        else:
            raise TimeoutError(f"{label}: five-Missile volley did not fire: {session.state}")
        hold(session, 1, "Y", reason=f"{label}_cancel_beam")

    for frame in range(_HALL_ENTER_FRAMES):
        state = hold(session, 1, "RIGHT", "B", reason=f"{label}_enter")
        if state.room_id == ROOM_SPEED:
            break
        # Second Super pulse if still blocked at the wall.
        if use_super and frame > 0 and frame % 120 == 0:
            select_weapon(session, 2)
            hold(session, 2, "RIGHT", "X", reason=f"{label}_super_retry")
            hold(session, 40, reason=f"{label}_fuse_retry")
    else:
        state = session.state
        raise TimeoutError(
            f"{label}: right red hatch missed before room "
            f"0x{ROOM_SPEED:04X}; room=0x{state.room_id:04X} "
            f"pose={state.pose} xy=({state.samus_x},{state.samus_y}) "
            f"supers={state.super_missiles} selected={state.selected_item}"
        )

    return wait_ordinary_room(
        session, ROOM_SPEED, settle_frames=_SPEED_SETTLE, label=label
    )


def _collect_speed_booster(
    session: ControllerSession, label: str
) -> SuperMetroidState:
    """Left lip → walk/shoot into chozo Speed Booster PLM.

    Live pure (2026-08-05): walk RIGHT with periodic beam shots collects at
    ~(171,123). Continuous jump pins on the statue face and misses the orb.
    """
    require_room(session, ROOM_SPEED, label)
    if session.state.collected_items & ITEM_SPEED:
        return session.state

    select_weapon(session, 0)
    unmorph(session)

    for frame in range(_SPEED_COLLECT_FRAMES):
        state = session.state
        if state.collected_items & ITEM_SPEED:
            break
        if state.room_id != ROOM_SPEED:
            raise TimeoutError(
                f"{label}: left Speed room during collect; "
                f"room=0x{state.room_id:04X} xy=({state.samus_x},{state.samus_y})"
            )
        if state.pose in (137, 138):
            unmorph(session)
            continue
        # Past the statue without collect: step back and re-approach.
        if state.samus_x > 190 and state.velocity_y == 0:
            hold(session, 12, "LEFT", reason=f"{label}_rebound")
            continue
        if frame % 12 == 0:
            hold(session, 1, "X", reason=f"{label}_shot")
        else:
            hold(session, 1, "RIGHT", reason=f"{label}_walk")
    else:
        state = session.state
        raise TimeoutError(
            f"{label}: Speed Booster PLM not collected; "
            f"items=0x{state.collected_items:04X} pose={state.pose} "
            f"xy=({state.samus_x},{state.samus_y})"
        )

    hold(session, _SPEED_FANFARE, reason=f"{label}_fanfare")
    # Standing handoff for human record / next pure (not mid-fanfare morph).
    unmorph(session)
    for _ in range(30):
        state = hold(session, 1, reason=f"{label}_stand")
        if state.velocity_y == 0 and state.pose in STANDING_POSES:
            break
    hold(session, 4, "LEFT", reason=f"{label}_face_exit")
    hold(session, 6, reason=f"{label}_exit_settle")
    return session.state


def play_speed_hall_to_speed_room(session: ControllerSession) -> SuperMetroidState:
    """Speed Booster Hall (0xACF0 -> 0xAD1B): arm-pump crumble dash and on-the-run red hatch.

    Use a Super when stocked or fire five Missiles, then cancel back to beam.
    """
    label = "speed_hall_to_speed_room"
    require_room(session, ROOM_SPEED_HALL, label)
    state = _dash_speed_hall(session, label, shoot_super_door=True)
    if state.room_id != ROOM_SPEED and not state.door_transition:
        state = _open_speed_hall_red_door(session, label)
    else:
        state = wait_ordinary_room(
            session, ROOM_SPEED, settle_frames=_SPEED_SETTLE, label=label
        )
    if session.state.selected_item != 0:
        hold(session, 1, "Y", reason=f"{label}_cancel_beam")
    return session.state


def play_speed_hall_to_speed(session: ControllerSession) -> SuperMetroidState:
    """Speed Hall left lip → right Super door → natural Speed Booster collect.

    Path: hold RIGHT+B across crumble incline → red hatch → hop into
    chozo PLM. Caps: Morph, Bombs, Missiles, Supers, Hi-Jump, Varia.
    """
    label = "speed_hall_to_speed"
    require_room(session, ROOM_SPEED_HALL, label)
    start = session.frame

    state = _dash_speed_hall(session, label)
    if state.room_id != ROOM_SPEED:
        state = _open_speed_hall_red_door(session, label)
    else:
        state = wait_ordinary_room(
            session, ROOM_SPEED, settle_frames=_SPEED_SETTLE, label=label
        )

    state = _collect_speed_booster(session, label)

    if not (state.collected_items & ITEM_SPEED):
        raise TimeoutError(
            f"{label}: finished without Speed bit; "
            f"items=0x{state.collected_items:04X} room=0x{state.room_id:04X} "
            f"xy=({state.samus_x},{state.samus_y}) "
            f"frames={session.frame - start}"
        )
    if session.frame - start > _HALL_TO_SPEED_BUDGET:
        # Soft warning path — still success if item bit is set.
        pass
    return session.state


def play_bat_cave_return_farm(session: ControllerSession) -> SuperMetroidState:
    """Bat Cave return (0xB07A -> 0xACB3): farm upper Gamets for M>=6 & S>=1, descend, exit left."""
    from super_metroid.routes.controller_common import ensure_morph
    from super_metroid.routes.rooms.rooms import ROOM_BUBBLE

    label = "bat_cave_return"
    require_room(session, ROOM_BAT_CAVE, label)
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_beam")
    select_weapon(session, 0)

    # 1. Farm Gamets emerging at x=96 on upper shelf until M >= 6 and S >= 1 (usually ~85f).
    _farm_upper_gamets(session, label, stocked=lambda s: s.missiles >= 6 and s.super_missiles >= 1, frames=700)

    # 2. Hop out of x=96 dip, align to col 10 (x=168), morph + bomb into cavity (y>=210).
    hold(session, 3, "RIGHT", reason=f"{label}_face_r")
    morph_poses = frozenset({29, 30, 31, 32, 49, 50, 51, 52, 65})
    for frame in range(240):
        st = session.state
        if st.samus_y >= 210:
            break
        if st.samus_x < 164:
            if st.samus_y > 142 and frame % 18 < 10:
                hold(session, 1, "RIGHT", "B", "A", reason=f"{label}_hop_dip")
            else:
                hold(session, 1, "RIGHT", "B", reason=f"{label}_to_c10")
        elif st.samus_x > 172:
            hold(session, 1, "LEFT", reason=f"{label}_to_c10l")
        elif st.pose not in morph_poses:
            ensure_morph(session)
        elif frame % 20 < 2:
            hold(session, 1, "X", reason=f"{label}_bomb1")
        else:
            hold(session, 1, reason=f"{label}_bw1")

    # 3. Align to col 9 (x=152), bomb row 17 col 9, drop into bottom chamber (y>=340).
    for frame in range(220):
        st = session.state
        if st.samus_y >= 340:
            break
        if st.samus_x > 156:
            hold(session, 1, "LEFT", reason=f"{label}_to_c9")
        elif st.samus_x < 148:
            hold(session, 1, "RIGHT", reason=f"{label}_to_c9r")
        elif frame % 20 < 2:
            hold(session, 1, "X", reason=f"{label}_bomb2")
        else:
            hold(session, 1, reason=f"{label}_bw2")

    # 4. Land on mid floor (cols 5..10, y=395), unmorph, jump over col-4 lava gap (x=64..79) to blue door!
    for _ in range(30):
        st = session.state
        if st.samus_y >= 390 and st.velocity_y == 0:
            break
        hold(session, 1, "LEFT" if st.samus_x > 130 else "", reason=f"{label}_drop_mid") if st.samus_x > 130 else hold(session, 1, reason=f"{label}_drop_mid")
    for _ in range(10):
        if session.state.pose not in morph_poses:
            break
        hold(session, 2, "UP", reason=f"{label}_u")
        hold(session, 2, reason=f"{label}_ug")
    hold(session, 3, "LEFT", reason=f"{label}_face_door")
    for frame in range(280):
        st = session.state
        if st.room_id == ROOM_BUBBLE:
            return wait_ordinary_room(session, ROOM_BUBBLE, settle_frames=240, label=label)
        if st.samus_y > 410:
            hold(session, 1, "LEFT", "B", "A", reason=f"{label}_lava_out")
        elif 64 <= st.samus_x <= 116:
            hold(session, 1, "LEFT", "B", "A", *(("X",) if frame % 6 == 0 else ()), reason=f"{label}_gap_jump")
        else:
            keys = ("LEFT", "B", "X") if frame % 6 == 0 else ("LEFT", "B")
            hold(session, 1, *keys, reason=f"{label}_exit")
    raise TimeoutError(f"{label}: Bubble Mountain exit missed: {session.state}")


def play_bat_cave_to_speed_clean(session: ControllerSession) -> SuperMetroidState:
    """Tile-verified Bat Cave climb (0xB07A -> 0xACF0) with Hi-Jump (Charge-safe tap shots)."""
    from super_metroid.routes.controller_common import (
        check_alive_and_room,
        ensure_beam_ready,
        moonwalk_steer,
        read_room_tile_type,
    )

    env = session.env
    label = "bat_cave_to_speed_clean"
    require_room(session, ROOM_BAT_CAVE, label)
    ensure_beam_ready(session, label=label)
    unmorph(session)

    # 1. Hop over col-4 lava gap onto mid floor (x in [115..170], y~395).
    for f in range(180):
        st = check_alive_and_room(session, (ROOM_BAT_CAVE,), label=label)
        if st.samus_x >= 115 and st.samus_y <= 400 and st.vertical_direction == 0:
            break
        if st.samus_y > 405:
            hold(session, 1, "RIGHT", "B", *(("A",) if f % 14 < 10 else ()), reason=f"{label}_lava")
        elif st.samus_x >= 48 and st.vertical_direction == 0:
            hold(session, 18, "RIGHT", "B", "A", reason=f"{label}_gap")
        else:
            hold(session, 1, "RIGHT", "B", reason=f"{label}_run")

    # 2. Break col-9 shot blocks (r16..21) and Hi-Jump into mid cavity (y <= 265).
    for f in range(360):
        st = check_alive_and_room(session, (ROOM_BAT_CAVE, ROOM_SPEED_HALL), label=label)
        if st.samus_y <= 265 and st.vertical_direction == 0:
            break
        if st.samus_y > 405:
            hold(session, 1, "RIGHT", "B", *(("A",) if f % 14 < 10 else ()), reason=f"{label}_l2")
            continue
        if any(read_room_tile_type(env, r, 9) in (0xC, 0xF) for r in range(16, 22)):
            if not (146 <= st.samus_x <= 156):
                hold(session, 1, *moonwalk_steer(st, 151, tol=3, dash=False), reason=f"{label}_a1")
            else:
                hold(session, 1, "UP", *(("X",) if f % 6 == 0 else ()), reason=f"{label}_s1")
        else:
            if not (142 <= st.samus_x <= 158) and st.vertical_direction == 0:
                hold(session, 1, *moonwalk_steer(st, 151, tol=4, dash=False), reason=f"{label}_j1a")
            elif st.vertical_direction == 0:
                hold(session, 28, "A", reason=f"{label}_j1")
                hold(session, 10, "RIGHT", "A", reason=f"{label}_j1r")
            else:
                hold(session, 1, *(("RIGHT", "A") if st.samus_x < 164 else ("A",)), reason=f"{label}_j1air")

    # 3. Break col-10 ceiling blocks (r9..14) and Hi-Jump to door shelf (y <= 155).
    for f in range(360):
        st = check_alive_and_room(session, (ROOM_BAT_CAVE, ROOM_SPEED_HALL), label=label)
        if st.room_id == ROOM_SPEED_HALL or st.door_transition:
            return wait_ordinary_room(session, ROOM_SPEED_HALL, settle_frames=300, label=label)
        if st.samus_y <= 155 and st.vertical_direction == 0:
            break
        if any(read_room_tile_type(env, r, 10) in (0xC, 0xF) for r in range(9, 15)):
            if not (162 <= st.samus_x <= 174):
                hold(session, 1, *moonwalk_steer(st, 168, tol=3, dash=False), reason=f"{label}_a2")
            else:
                hold(session, 1, "UP", *(("X",) if f % 6 == 0 else ()), reason=f"{label}_s2")
        else:
            if not (160 <= st.samus_x <= 174) and st.vertical_direction == 0:
                hold(session, 1, *moonwalk_steer(st, 167, tol=4, dash=False), reason=f"{label}_j2a")
            elif st.vertical_direction == 0:
                hold(session, 28, "A", reason=f"{label}_j2")
                hold(session, 12, "RIGHT", "A", reason=f"{label}_j2r")
            else:
                hold(session, 1, "RIGHT", "A", reason=f"{label}_j2air")

    for f in range(280):
        st = check_alive_and_room(session, (ROOM_BAT_CAVE, ROOM_SPEED_HALL), label=label)
        if st.room_id == ROOM_SPEED_HALL and st.game_state == 8 and not st.door_transition:
            return st
        if st.room_id == ROOM_SPEED_HALL or st.door_transition:
            hold(session, 1, reason=f"{label}_settle")
        else:
            hold(session, 1, "RIGHT", "B", *(("X",) if f % 7 == 0 else ()), reason=f"{label}_exit")
    raise TimeoutError(f"{label}: Speed Hall door missed: {session.state}")


def _farm_upper_gamets(
    session: ControllerSession, label: str, *, stocked: Callable[[SuperMetroidState], bool], frames: int,
) -> bool:
    """Shoot the upper-shelf Gamets and sweep their drops until stocked."""
    hold(session, 3, "LEFT", reason=f"{label}_tl")
    for f in range(frames):
        st = session.state
        if stocked(st):
            return True
        if f >= 140 and f % 37 == 0:
            hold(session, 1, reason=f"{label}_rng")
        c = f % 70
        if c < 40:
            keys = ("RIGHT",) if st.samus_x < 120 else (("LEFT", "X") if f % 6 < 2 else ("LEFT",))
        elif c < 55:
            keys = ("LEFT", "B", "X") if f % 6 < 2 else ("LEFT", "B")
        else:
            keys = ("RIGHT", "B") if st.samus_x < 135 else ("LEFT",)
        hold(session, 1, *keys, reason=f"{label}_farm")
    return stocked(session.state)


def play_bat_cave_return_clean(
    session: ControllerSession, *, min_supers: int = 2
) -> SuperMetroidState:
    """Bat Cave return (0xB07A -> 0xACB3): farm upper Gamets, then descend safely."""
    from super_metroid.routes.controller_common import ensure_beam_ready, ensure_morph, stand_fully
    from super_metroid.routes.rooms.rooms import ROOM_BUBBLE

    label = "bat_cave_return_clean"
    require_room(session, ROOM_BAT_CAVE, label)
    ensure_beam_ready(session, label=label)
    need_s = min(min_supers, max(2, session.state.max_super_missiles))
    _farm_upper_gamets(
        session, label, stocked=lambda s: s.missiles >= 11 and s.super_missiles >= need_s and s.health >= 375,
        frames=3600,
    )
    for f in range(120):
        st = session.state
        if st.samus_x >= 132 and st.samus_y <= 142 and st.vertical_direction == 0:
            break
        if st.samus_y > 142 and st.vertical_direction == 0:
            hold(session, 16, "RIGHT", "B", "A", reason=f"{label}_diphop")
        else:
            hold(session, 1, "RIGHT", "B", *(("X",) if f % 7 == 0 else ()), reason=f"{label}_dipr")
    hold(session, 3, "RIGHT", reason=f"{label}_fr")
    morph_poses = frozenset({29, 30, 31, 32, 49, 50, 51, 52, 65})
    for f in range(240):
        st = session.state
        if st.samus_y >= 210:
            break
        if st.samus_x < 164:
            if st.samus_y > 142 and f % 18 < 10:
                hold(session, 1, "RIGHT", "B", "A", reason=f"{label}_hd")
            else:
                hold(session, 1, "RIGHT", "B", reason=f"{label}_c10")
        elif st.samus_x > 172:
            hold(session, 1, "LEFT", reason=f"{label}_c10l")
        elif st.pose not in morph_poses:
            ensure_morph(session)
        elif f % 20 < 2:
            hold(session, 1, "X", reason=f"{label}_b1")
        else:
            hold(session, 1, reason=f"{label}_bw1")
    for f in range(220):
        st = session.state
        if st.samus_y >= 340:
            break
        if st.samus_x > 156:
            hold(session, 1, "LEFT", reason=f"{label}_c9")
        elif st.samus_x < 148:
            hold(session, 1, "RIGHT", reason=f"{label}_c9r")
        elif f % 20 < 2:
            hold(session, 1, "X", reason=f"{label}_b2")
        else:
            hold(session, 1, reason=f"{label}_bw2")
    for _ in range(30):
        st = session.state
        if st.samus_y >= 390 and st.velocity_y == 0:
            break
        hold(session, 1, *(("LEFT",) if st.samus_x > 130 else ()), reason=f"{label}_dm")
    stand_fully(session, label=f"{label}_u")
    hold(session, 3, "LEFT", reason=f"{label}_fd")
    for f in range(280):
        st = session.state
        if st.room_id == ROOM_BUBBLE:
            return wait_ordinary_room(session, ROOM_BUBBLE, settle_frames=240, label=label)
        if st.samus_y > 405:
            if st.samus_x < 68 and st.vertical_direction == 0:
                hold(session, 10, "RIGHT", "B", reason=f"{label}_lor")
            hold(session, 1, "LEFT", "B", *(("A",) if f % 22 < 16 else ()), reason=f"{label}_lo")
        elif 64 <= st.samus_x <= 116:
            hold(session, 1, "LEFT", "B", *(("A",) if f % 22 < 16 else ()), *(("X",) if f % 6 == 0 else ()), reason=f"{label}_gj")
        else:
            hold(session, 1, "LEFT", "B", *(("X",) if f % 6 == 0 else ()), reason=f"{label}_ex")
    raise TimeoutError(f"{label}: Bubble Mountain exit missed: {session.state}")


def play_bat_cave_return_five_supers(session: ControllerSession) -> SuperMetroidState:
    """Bat Cave return farming full 5 Supers for the five downstream Super doors."""
    return play_bat_cave_return_clean(session, min_supers=5)


__all__ = [
    "play_bat_cave_return_clean",
    "play_bat_cave_return_five_supers",
    "play_bat_cave_return_farm",
    "play_bat_cave_to_speed_clean",
    "play_bat_cave_to_speed_hall",
    "play_speed_hall_to_speed",
    "play_speed_hall_to_speed_room",
    "ROOM_BAT_CAVE",
    "ROOM_SPEED",
    "ROOM_SPEED_HALL",
    "ITEM_SPEED",
]
