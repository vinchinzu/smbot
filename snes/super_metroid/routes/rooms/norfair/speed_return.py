"""Speed Booster Room → Bubble Mountain pure return (K4.7).

Post-collect handoff ``0xAD1B`` ~(169,123) with Speed bit → reverse of the
outbound Bat→Hall→Speed spine:

* Speed Room left blue door → Speed Hall right lip
* LEFT+B dash across Speed Hall incline → left blue door
* Bat Cave top-right shelf → drop to floor → bottom-left blue door
* Ordinary Bubble Mountain ``0xACB3``

Human reference: ``tasks/speed_to_ice_moat_human.json`` frames 0–2131
(source ``scratch/post_speed_collected``). Caps: Morph, Bombs, Missiles,
Supers, Hi-Jump, Varia, Speed.
"""

from __future__ import annotations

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
    ROOM_BUBBLE,
    ROOM_SPEED,
    ROOM_SPEED_HALL,
)
from super_metroid.routes.runtime import ControllerSession
from super_metroid.routes.skills.knockback import (
    escape_knockback_spin,
    is_knockback,
)

# Live pins from post_speed_collected + pure recon (2026-08-06).
_SPEED_DOOR_X = 40
_HALL_DASH_FRAMES = 900
_HALL_LEFT_DOOR_X = 80
_BAT_SETTLE = 280
# Reverse of outbound Bat climb (to_speed.py):
# * Shelf → cavity: morph bombs at x≈165–175
# * Cavity → floor: power DOWN+X at tight hole x∈[148,154] (same band as climb)
# * Floor → door: LEFT hop rhythm over lava gaps (not a flat walk)
_SHELF_BOMB_X = (160, 180)
_SHELF_BOMB_TARGET = 168
_HOLE_X = (148, 154)  # tight — outbound climb band
_HOLE_TARGET_X = 151
_SHELF_Y = 170
_CAVITY_Y = (220, 300)
_BAT_FLOOR_Y = 360
_LAVA_Y = 430
_BAT_DOOR_X = 45
_BUBBLE_SETTLE = 320
_MORPH_BOMB_FRAMES = 320
_HOLE_OPEN_FRAMES = 400
_FLOOR_TO_DOOR_FRAMES = 900


def _leave_speed_room(session: ControllerSession, label: str) -> SuperMetroidState:
    """Chozo shelf → left blue door → ordinary Speed Hall right lip."""
    require_room(session, ROOM_SPEED, label)
    if not (session.state.collected_items & ITEM_SPEED):
        raise RuntimeError(
            f"{label}: Speed not collected "
            f"(items=0x{session.state.collected_items:04X})"
        )

    unmorph(session)
    select_weapon(session, 0)
    hold(session, 8, reason=f"{label}_stand")

    # Walk/dash left off the chozo shelf toward the blue door.
    for frame in range(280):
        state = session.state
        if state.room_id == ROOM_SPEED_HALL:
            break
        if state.room_id != ROOM_SPEED:
            break
        if is_knockback(state):
            escape_knockback_spin(
                session,
                prefer_dir="LEFT",
                run_frames=6,
                spin_frames=20,
                label=label,
                stop_room_id=ROOM_SPEED_HALL,
            )
            continue
        if state.pose in (137, 138):
            unmorph(session)
            continue

        # Near the door: shoot + push through.
        if state.samus_x <= _SPEED_DOOR_X and state.velocity_y == 0:
            phase = frame % 16
            if phase < 4:
                hold(session, 1, "LEFT", "X", reason=f"{label}_door_shot")
            elif phase < 10:
                hold(session, 1, "LEFT", "B", reason=f"{label}_door_push")
            else:
                hold(session, 1, "LEFT", "B", "A", reason=f"{label}_door_spin")
            continue

        phase = frame % 18
        if phase < 10:
            hold(session, 1, "LEFT", "B", reason=f"{label}_exit_run")
        elif phase < 14:
            hold(session, 1, "LEFT", reason=f"{label}_exit_walk")
        else:
            hold(session, 1, "LEFT", "X", reason=f"{label}_exit_shot")
    else:
        state = session.state
        raise TimeoutError(
            f"{label}: left Speed door missed; room=0x{state.room_id:04X} "
            f"pose={state.pose} xy=({state.samus_x},{state.samus_y})"
        )

    return wait_ordinary_room(
        session, ROOM_SPEED_HALL, settle_frames=280, label=label
    )


def _dash_speed_hall_return(
    session: ControllerSession, label: str
) -> SuperMetroidState:
    """Right lip → arm-pump LEFT+B across incline + raced door shot/hop → ordinary Bat Cave top-right."""
    from super_metroid.routes.skills.race import RolloutSession

    require_room(session, ROOM_SPEED_HALL, label)

    if session.state.selected_item != 0:
        select_weapon(session, 0)
    min_x = session.state.samus_x
    for frame in range(_HALL_DASH_FRAMES):
        st = session.state
        if st.room_id == ROOM_BAT_CAVE or st.door_transition:
            break
        if st.room_id != ROOM_SPEED_HALL:
            break
        min_x = min(min_x, st.samus_x)
        if st.samus_x <= 440 and st.samus_y <= 145:
            break
        btns: list[str] = ["LEFT", "B"]
        if st.pose in (10, 12):
            btns.append("L")
        state = hold(session, 1, *btns, reason=f"{label}_hall_dash")
        if state.room_id == ROOM_BAT_CAVE or state.door_transition:
            break

    # Live save/restore search for the exact earliest blue-door shot + short blue-speed hop
    # that enters without slamming into the opening cap and pulls cam_y down for a shorter scroll.
    env = getattr(session, "env", None)
    if (
        env is not None
        and hasattr(env, "em")
        and session.state.room_id == ROOM_SPEED_HALL
        and not session.state.door_transition
    ):
        from super_metroid.routes.skills.beam import chord

        a_lb = chord("L+B")
        a_lbl = chord("L+B+l")
        a_lba = chord("L+B+A")
        a_lbx = chord("L+B+X")
        a_lbax = chord("L+B+A+X")
        snap = env.em.get_state()
        best: tuple[int, int, int, int] | None = None

        def _finish_run(sess: ControllerSession, sf: int, j0: int, jlen: int) -> bool:
            for k in range(75):
                st = sess.state
                if st.room_id == ROOM_BAT_CAVE or st.door_transition:
                    return True
                if st.room_id != ROOM_SPEED_HALL or st.samus_y > 160:
                    return False
                btns: list[str] = ["LEFT", "B"]
                if jlen > 0 and j0 <= k < j0 + jlen:
                    btns.append("A")
                if k == sf or (st.samus_x <= 75 and k > sf + 12 and k % 6 == 0):
                    btns.append("X")
                elif "A" not in btns and k != sf - 1 and st.pose in (10, 12):
                    btns.append("L")
                hold(sess, 1, *btns, reason=f"{label}_hall_fin")
            return sess.state.room_id == ROOM_BAT_CAVE or bool(sess.state.door_transition)

        try:
            cands: list[tuple[int, int, int, int, int]] = []
            for sf in range(4, 13):
                for j0 in (0, 14, 15, 16, 17, 18, 19, 20, 22, 24):
                    for jlen in ((0,) if j0 == 0 else (4, 6, 8)):
                        env.em.set_state(snap)
                        hit_f = -1
                        for k in range(72):
                            ram = env.get_ram()
                            room = int(ram[0x079B]) | (int(ram[0x079C]) << 8)
                            gs = int(ram[0x0998]) | (int(ram[0x0999]) << 8)
                            if room == ROOM_BAT_CAVE or gs != 8:
                                hit_f = k
                                break
                            if room != ROOM_SPEED_HALL or (int(ram[0x0AFA]) | (int(ram[0x0AFB]) << 8)) > 160:
                                break
                            sx = int(ram[0x0AF6]) | (int(ram[0x0AF7]) << 8)
                            pose = int(ram[0x0A1C]) | (int(ram[0x0A1D]) << 8)
                            jmp = jlen > 0 and j0 <= k < j0 + jlen
                            sht = k == sf or (sx <= 75 and k > sf + 12 and k % 6 == 0)
                            if jmp and sht:
                                act = a_lbax
                            elif jmp:
                                act = a_lba
                            elif sht:
                                act = a_lbx
                            elif k != sf - 1 and pose in (10, 12):
                                act = a_lbl
                            else:
                                act = a_lb
                            env.step(act)
                        if hit_f >= 0:
                            ram = env.get_ram()
                            cam_y = int(ram[0x0915]) | (int(ram[0x0916]) << 8)
                            cands.append((hit_f + cam_y, hit_f, sf, j0, jlen))
            cands.sort(key=lambda t: (t[0], t[1]))
            seen_df: set[tuple[int, int]] = set()
            for est, df, sf, j0, jlen in cands[:8]:
                if best is not None and df + 210 >= best[0]:
                    continue
                if (df, est) in seen_df:
                    continue
                seen_df.add((df, est))
                env.em.set_state(snap)
                env.data.update_ram()
                p = RolloutSession(env)
                _finish_run(p, sf, j0, jlen)
                try:
                    wait_ordinary_room(p, ROOM_BAT_CAVE, settle_frames=_BAT_SETTLE, label=label)
                except (RuntimeError, TimeoutError):
                    continue
                if best is None or p.frame < best[0]:
                    best = (p.frame, sf, j0, jlen)
        finally:
            env.em.set_state(snap)
            env.data.update_ram()
        if best is not None:
            _finish_run(session, best[1], best[2], best[3])
            return wait_ordinary_room(
                session, ROOM_BAT_CAVE, settle_frames=_BAT_SETTLE, label=label
            )

    fired = False
    for frame in range(_HALL_DASH_FRAMES):
        st = session.state
        if st.room_id == ROOM_BAT_CAVE or st.door_transition:
            break
        if st.room_id != ROOM_SPEED_HALL:
            break
        min_x = min(min_x, st.samus_x)
        want_shot = (
            (not fired and st.samus_x <= 360 and st.samus_y <= 145 and st.pose != 18)
            or (st.samus_x <= _HALL_LEFT_DOOR_X and st.pose != 18 and frame % 8 == 0)
        )
        btns = ["LEFT", "B"]
        if want_shot:
            btns.append("X")
            fired = True
        elif st.pose in (10, 12) and (fired or st.samus_x > 370):
            btns.append("L")
        state = hold(session, 1, *btns, reason=f"{label}_hall_dash")
        if state.room_id == ROOM_BAT_CAVE or state.door_transition:
            break
    else:
        state = session.state
        raise TimeoutError(
            f"{label}: Speed Hall left door missed; room=0x{state.room_id:04X} "
            f"pose={state.pose} xy=({state.samus_x},{state.samus_y}) min_x={min_x}"
        )

    return wait_ordinary_room(
        session, ROOM_BAT_CAVE, settle_frames=_BAT_SETTLE, label=label
    )


def _in_cavity(state: SuperMetroidState) -> bool:
    return _CAVITY_Y[0] <= state.samus_y <= _CAVITY_Y[1]


def _ensure_morph(session: ControllerSession, label: str) -> None:
    """Double-tap DOWN morph (morph poses 27–70 range / ball)."""
    for _ in range(4):
        pose = session.state.pose
        # Morph ball / spring / related crouch-ball poses.
        if pose in (27, 28, 49, 50, 55, 56, 65, 129, 130, 131, 132):
            return
        hold(session, 5, "DOWN", reason=f"{label}_morph1")
        hold(session, 4, reason=f"{label}_morph_gap")
        hold(session, 5, "DOWN", reason=f"{label}_morph2")
        hold(session, 8, reason=f"{label}_morph_settle")


def _shelf_bomb_to_cavity(session: ControllerSession, label: str) -> None:
    """Door shelf → morph bombs at x≈168 → mid cavity ~(168,251)."""
    # Walk into bomb band from top-right door (~x=200+).
    for _ in range(120):
        state = session.state
        if state.room_id != ROOM_BAT_CAVE:
            return
        if state.samus_y >= _CAVITY_Y[0]:
            return
        if is_knockback(state):
            escape_knockback_spin(
                session,
                prefer_dir="LEFT",
                run_frames=4,
                spin_frames=14,
                label=label,
                stop_room_id=ROOM_BUBBLE,
            )
            continue
        if (
            _SHELF_BOMB_X[0] <= state.samus_x <= _SHELF_BOMB_X[1]
            and state.velocity_y == 0
        ):
            break
        face = "LEFT" if state.samus_x > _SHELF_BOMB_TARGET else "RIGHT"
        hold(session, 1, face, reason=f"{label}_to_bomb")

    _ensure_morph(session, label)
    for i in range(_MORPH_BOMB_FRAMES):
        state = session.state
        if state.room_id != ROOM_BAT_CAVE:
            return
        if state.samus_y >= _CAVITY_Y[0]:
            return
        if is_knockback(state):
            unmorph(session)
            escape_knockback_spin(
                session,
                prefer_dir="LEFT",
                run_frames=4,
                spin_frames=12,
                label=label,
                stop_room_id=ROOM_BUBBLE,
            )
            _ensure_morph(session, label)
            continue
        # Bomb every ~40f (fuse); stay near bomb band.
        if i % 42 < 2:
            hold(session, 1, "X", reason=f"{label}_shelf_bomb")
        elif state.samus_x < _SHELF_BOMB_X[0]:
            hold(session, 1, "RIGHT", reason=f"{label}_bomb_r")
        elif state.samus_x > _SHELF_BOMB_X[1]:
            hold(session, 1, "LEFT", reason=f"{label}_bomb_l")
        else:
            hold(session, 1, reason=f"{label}_bomb_wait")


def _cavity_hole_to_floor(session: ControllerSession, label: str) -> None:
    """Cavity pocket → power DOWN+X at tight hole → floor y≈395."""
    unmorph(session)
    select_weapon(session, 0)
    for _ in range(25):
        hold(session, 1, reason=f"{label}_cavity_stand")
        if (
            session.state.velocity_y == 0
            and session.state.pose in STANDING_POSES
        ):
            break

    for i in range(_HOLE_OPEN_FRAMES):
        state = session.state
        if state.room_id != ROOM_BAT_CAVE:
            return
        if state.samus_y >= _BAT_FLOOR_Y:
            return
        if is_knockback(state):
            escape_knockback_spin(
                session,
                prefer_dir="LEFT",
                run_frames=4,
                spin_frames=12,
                label=label,
                stop_room_id=ROOM_BUBBLE,
            )
            continue
        if state.velocity_y == 0 and state.samus_x < _HOLE_X[0]:
            hold(session, 1, "RIGHT", reason=f"{label}_hole_r")
            continue
        if state.velocity_y == 0 and state.samus_x > _HOLE_X[1]:
            hold(session, 1, "LEFT", reason=f"{label}_hole_l")
            continue
        phase = i % 20
        if phase < 10:
            hold(session, 1, "DOWN", "X", reason=f"{label}_hole_shot")
        elif phase < 14:
            hold(session, 1, "A", reason=f"{label}_hole_hop")
        else:
            hold(session, 1, "DOWN", "X", reason=f"{label}_hole_fall")


def _floor_to_bubble_door(session: ControllerSession, label: str) -> None:
    """Floor under hole → LEFT hop rhythm over lava → bottom-left blue door."""
    unmorph(session)
    select_weapon(session, 0)
    for _ in range(40):
        hold(session, 1, reason=f"{label}_floor_land")
        if (
            session.state.velocity_y == 0
            and session.state.samus_y < _LAVA_Y
            and session.state.pose in STANDING_POSES
        ):
            break

    for frame in range(_FLOOR_TO_DOOR_FRAMES):
        state = session.state
        if state.room_id == ROOM_BUBBLE:
            return
        if state.room_id != ROOM_BAT_CAVE:
            return
        if is_knockback(state):
            escape_knockback_spin(
                session,
                prefer_dir="LEFT",
                run_frames=4,
                spin_frames=14,
                label=label,
                stop_room_id=ROOM_BUBBLE,
            )
            continue

        # Lava recover: spin-jump left toward door ledge.
        if state.samus_y >= _LAVA_Y:
            hold(session, 1, "LEFT", "B", "A", reason=f"{label}_lava")
            continue

        grounded = state.velocity_y == 0 and state.pose in STANDING_POSES
        # Near left wall: drop to door sill if high, else shoot+push blue door.
        if state.samus_x <= _BAT_DOOR_X + 15:
            if state.samus_y < 380 and grounded:
                # Mid ledge near door — step/drop down to sill y≈395.
                hold(session, 1, "LEFT", reason=f"{label}_to_sill")
                if frame % 20 == 10:
                    hold(session, 2, "DOWN", reason=f"{label}_sill_drop")
                continue
            if state.samus_x <= _BAT_DOOR_X:
                phase = frame % 16
                if phase < 5:
                    hold(session, 1, "LEFT", "X", reason=f"{label}_bot_shot")
                elif phase < 11:
                    hold(session, 1, "LEFT", "B", reason=f"{label}_bot_push")
                else:
                    hold(session, 1, "LEFT", "B", "A", reason=f"{label}_bot_spin")
                continue

        # Live pure: hop rhythm clears lava gaps (flat LEFT falls in).
        phase = frame % 25
        if phase < 6:
            hold(session, 1, "LEFT", "B", "A", reason=f"{label}_floor_hop")
        elif phase < 14:
            hold(session, 1, "LEFT", "B", reason=f"{label}_floor_run")
        else:
            hold(session, 1, "LEFT", reason=f"{label}_floor_walk")


def _descend_bat_to_bubble(
    session: ControllerSession, label: str
) -> SuperMetroidState:
    """Top-right door shelf → cavity bombs → hole drop → hop door → Bubble.

    Live pure (2026-08-06): morph bombs open shelf→cavity; power DOWN+X at
    hole x∈[148,154] opens cavity→floor; LEFT hop rhythm reaches door.
    """
    require_room(session, ROOM_BAT_CAVE, label)
    unmorph(session)

    if session.state.samus_y < _CAVITY_Y[0]:
        _shelf_bomb_to_cavity(session, label)
    if (
        session.state.room_id == ROOM_BAT_CAVE
        and session.state.samus_y < _BAT_FLOOR_Y
    ):
        # If still on shelf, one more bomb pass then hole open.
        if session.state.samus_y < _CAVITY_Y[0]:
            _shelf_bomb_to_cavity(session, label)
        if session.state.samus_y < _BAT_FLOOR_Y:
            _cavity_hole_to_floor(session, label)

    if session.state.room_id == ROOM_BAT_CAVE:
        _floor_to_bubble_door(session, label)

    if session.state.room_id != ROOM_BUBBLE:
        state = session.state
        raise TimeoutError(
            f"{label}: Bat Cave bottom door missed; room=0x{state.room_id:04X} "
            f"pose={state.pose} xy=({state.samus_x},{state.samus_y}) "
            f"door_transition={state.door_transition}"
        )

    return wait_ordinary_room(
        session, ROOM_BUBBLE, settle_frames=_BUBBLE_SETTLE, label=label
    )


def play_speed_return_to_bubble(session: ControllerSession) -> SuperMetroidState:
    """Speed Room post-collect → ordinary Bubble Mountain via Hall + Bat.

    Path: left blue out of Speed → LEFT+B reverse Hall → Bat top-right drop
    → bottom-left blue into Bubble. Caps: Morph, Bombs, Missiles, Supers,
    Hi-Jump, Varia, Speed.
    """
    label = "speed_return_to_bubble"
    require_room(session, ROOM_SPEED, label)
    start = session.frame

    _leave_speed_room(session, label)
    _dash_speed_hall_return(session, label)
    state = _descend_bat_to_bubble(session, label)

    if state.room_id != ROOM_BUBBLE:
        raise TimeoutError(
            f"{label}: finished outside Bubble; room=0x{state.room_id:04X} "
            f"pose={state.pose} xy=({state.samus_x},{state.samus_y}) "
            f"frames={session.frame - start}"
        )
    return state


def play_speed_room_to_bat_cave(session: ControllerSession) -> SuperMetroidState:
    """Speed Room post-collect (0xAD1B) -> settled Bat Cave (0xB07A) via Speed Hall."""
    label = "speed_room_to_bat_cave"
    require_room(session, ROOM_SPEED, label)
    _leave_speed_room(session, label)
    return _dash_speed_hall_return(session, label)


def play_speed_pickup_to_hall(session: ControllerSession) -> SuperMetroidState:
    """Collect Speed Booster and return to the settled right lip of Speed Hall."""
    from super_metroid.routes.rooms.norfair.to_speed import _collect_speed_booster

    label = "speed_pickup_to_hall"
    _collect_speed_booster(session, label)
    return _leave_speed_room(session, label)


def play_prkd_speed_pickup_to_hall_fast(session: ControllerSession) -> SuperMetroidState:
    """PRKD Row 98 (0xAD1B -> 0xACF0): fast early-shot Speed grab + turnaround + short-hop LEFT+B exit."""
    from super_metroid.routes.controller_common import is_morph
    from super_metroid.routes.rooms.wave.searched import block_addr, cap_open, wait_message
    from super_metroid.routes.skills.beam import BeamSpec, chord, play_beam, play_door_leg, with_pumps

    label = "prkd_speed_fast"
    require_room(session, ROOM_SPEED, label)
    if is_morph(session.state.pose):
        unmorph(session)
    if int(session.state.selected_item) != 0:
        hold(session, 1, "RIGHT", "B", "Y", reason=f"{label}_beam")
        if int(session.state.selected_item) != 0:
            select_weapon(session, 0)

    env = getattr(session, "env", None)
    if not (session.state.collected_items & ITEM_SPEED) and env is not None and hasattr(env, "em"):
        a_rb = chord("R+B")
        a_rbl = chord("R+B+l")
        a_rba = chord("R+B+A")
        a_rbx = chord("R+B+X")
        a_rbax = chord("R+B+A+X")
        a_lb = chord("L+B")
        a_lba = chord("L+B+A")
        snap = env.em.get_state()
        best_g: tuple[int, int, int, int] | None = None
        chosen: tuple[int, int, int, int, int] | None = None
        try:
            for js in range(0, 16, 2):
                for jl in (8, 6, 12):
                    for sf in (0, 1, 2, 4, 8):
                        env.em.set_state(snap)
                        lim = best_g[0] if best_g is not None else 66
                        for f in range(lim):
                            jmp = js <= f < js + jl
                            sht = f == sf
                            vd = _u16_ram(env.get_ram(), 0x0B36)
                            if sht and not jmp:
                                act = a_rbx
                            elif jmp and sht:
                                act = a_rbax
                            elif jmp:
                                act = a_rba
                            elif vd == 0 and (f & 1):
                                act = a_rbl
                            else:
                                act = a_rb
                            env.step(act)
                            if _u16_ram(env.get_ram(), 0x09A4) & ITEM_SPEED:
                                best_g = (f + 1, js, jl, sf)
                                break
            if best_g is not None:
                gf, bjs, bjl, bsf = best_g
                best_sc = (gf + 3, 1, 999)
                chosen = (gf, bjs, bjl, bsf, 999)
                for turn_f in (999, gf - 5, gf - 4, gf - 3, gf - 2):
                    env.em.set_state(snap)
                    for f in range(gf + 3):
                        jmp = bjs <= f < bjs + bjl
                        sht = f == bsf
                        vd = _u16_ram(env.get_ram(), 0x0B36)
                        if f >= turn_f and not sht:
                            act = a_lba if jmp else a_lb
                        elif sht and not jmp:
                            act = a_rbx
                        elif jmp and sht:
                            act = a_rbax
                        elif jmp:
                            act = a_rba
                        elif vd == 0 and (f & 1):
                            act = a_rbl
                        else:
                            act = a_rb
                        env.step(act)
                        ram = env.get_ram()
                        if _u16_ram(ram, 0x09A4) & ITEM_SPEED:
                            face_l = 0 if int(ram[0x0A1E]) == 4 else 1
                            sc = (f + 1 + (3 if face_l else 0), face_l, turn_f)
                            if sc < best_sc:
                                best_sc = sc
                                chosen = (f + 1, bjs, bjl, bsf, turn_f)
                            break
        finally:
            env.em.set_state(snap)
            env.data.update_ram()
        if chosen is not None:
            gf, js, jl, sf, turn_f = chosen
            for f in range(gf + 4):
                if session.state.collected_items & ITEM_SPEED:
                    break
                jmp = js <= f < js + jl
                sht = f == sf
                if f >= turn_f and not sht:
                    btns = ["LEFT", "B"] + (["A"] if jmp else [])
                elif sht and not jmp:
                    btns = ["RIGHT", "B", "X"]
                elif jmp and sht:
                    btns = ["RIGHT", "B", "A", "X"]
                elif jmp:
                    btns = ["RIGHT", "B", "A"]
                elif session.state.vertical_direction == 0 and (f & 1):
                    btns = ["RIGHT", "B", "L"]
                else:
                    btns = ["RIGHT", "B"]
                hold(session, 1, *btns, reason=f"{label}_grab")

    if not (session.state.collected_items & ITEM_SPEED):
        orb_tile = 0x10002 + 2 * (6 * 16 + 11)
        st0 = session.state
        grab_chords = with_pumps((
            "-", "R", "R+B", "A", "R+A", "R+B+A",
            "X", "R+X", "R+B+X", "R+A+X", "R+B+A+X", "R+r+X", "R+B+r+X",
        ))
        grab_spec = BeamSpec(
            room=ROOM_SPEED,
            guide=((st0.samus_x, st0.samus_y), (110, 128), (150, 118), (180, 118)),
            chords=grab_chords,
            goal="item",
            goal_items=ITEM_SPEED,
            goal_x=(120, 220),
            goal_y=(60, 160),
            watch=((orb_tile, 0x1000),),
            reward=((orb_tile, 0x1000, 0, 180.0),),
            chunk=2,
            width=200,
            per_cell=28,
            tube=85.0,
            speed_weight=14.0,
            no_damage=True,
            max_frames=120,
            smooth=True,
        )
        try:
            play_beam(session, grab_spec, label=f"{label}_grab_fb")
        except (RuntimeError, TimeoutError):
            return play_speed_pickup_to_hall(session)

    wait_message(session, label=f"{label}_msg", held=("LEFT", "B"))

    # Fast pedestal run-off short-hop exit carrying LEFT+B into Speed Booster Hall.
    if env is not None and hasattr(env, "em"):
        a_lb = chord("L+B")
        a_lbl = chord("L+B+l")
        a_lba = chord("L+B+A")
        a_lbx = chord("L+B+X")
        snap_pb = env.em.get_state()
        best_ex: tuple[int, int, int, int, int] | None = None
        try:
            for j0 in range(8, 21):
                for jl in (3, 4, 5, 6, 8):
                    for sf in (0, 2, 5, 8, 11, 14):
                        if j0 <= sf < j0 + jl:
                            continue
                        env.em.set_state(snap_pb)
                        lim = best_ex[0] if best_ex is not None else 76
                        for f in range(lim):
                            vd = _u16_ram(env.get_ram(), 0x0B36)
                            if f == sf:
                                act = a_lbx
                            elif f == sf - 1:
                                act = a_lb
                            elif j0 <= f < j0 + jl:
                                act = a_lba
                            elif vd == 0 and (f & 1):
                                act = a_lbl
                            else:
                                act = a_lb
                            env.step(act)
                            if _u16_ram(env.get_ram(), 0x0998) != 8:
                                best_ex = (f + 1, j0, jl, sf, 1)
                                break
            if best_ex is not None:
                _, bj0, bjl, bsf, _ = best_ex
                for j0 in range(max(0, bj0 - 1), bj0 + 2):
                    for jl in range(max(2, bjl - 1), bjl + 2):
                        for sf in range(max(0, bsf - 2), bsf + 3):
                            if j0 <= sf < j0 + jl:
                                continue
                            for par in (0, 1):
                                env.em.set_state(snap_pb)
                                lim = best_ex[0]
                                for f in range(lim):
                                    vd = _u16_ram(env.get_ram(), 0x0B36)
                                    if f == sf:
                                        act = a_lbx
                                    elif f == sf - 1:
                                        act = a_lb
                                    elif j0 <= f < j0 + jl:
                                        act = a_lba
                                    elif vd == 0 and (f & 1) == par:
                                        act = a_lbl
                                    else:
                                        act = a_lb
                                    env.step(act)
                                    if _u16_ram(env.get_ram(), 0x0998) != 8:
                                        best_ex = (f + 1, j0, jl, sf, par)
                                        break
        finally:
            env.em.set_state(snap_pb)
            env.data.update_ram()
        if best_ex is not None:
            df, j0, jl, sf, par = best_ex
            for f in range(df + 4):
                st = session.state
                if st.room_id == ROOM_SPEED_HALL or st.game_state != 8 or st.door_transition:
                    break
                vd = int(st.vertical_direction)
                if f == sf:
                    act = a_lbx
                elif f == sf - 1:
                    act = a_lb
                elif j0 <= f < j0 + jl:
                    act = a_lba
                elif vd == 0 and (f & 1) == par:
                    act = a_lbl
                else:
                    act = a_lb
                session.step(act, reason=f"{label}_fast_exit")
            for _ in range(260):
                st = session.state
                if int(st.room_id) == ROOM_SPEED_HALL and int(st.game_state) == 8:
                    return st
                hold(session, 1, "LEFT", "B", reason=f"{label}_door_carry")

    st = session.state
    chords = with_pumps((
        "-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "L+A+B", "R+A+B",
        "L+X", "L+B+X", "L+A+X", "L+A+B+X", "X",
    ))
    spec = BeamSpec(
        room=ROOM_SPEED,
        guide=((st.samus_x, st.samus_y), (110, 128), (56, 139), (16, 139)),
        chords=chords,
        goal="door",
        goal_x=(0, 38),
        goal_y=(115, 160),
        chunk=2,
        width=220,
        per_cell=26,
        tube=95.0,
        speed_weight=16.0,
        no_damage=True,
        max_frames=160,
        extra_frames=8,
        smooth=True,
        **cap_open(block_addr(16, 96, 16), 200.0),
    )
    try:
        return play_door_leg(session, (spec,), ROOM_SPEED_HALL, label=f"{label}_exit", keep=6, settle_frames=260)
    except (RuntimeError, TimeoutError):
        return _leave_speed_room(session, label)


def play_speed_hall_to_bat_cave(session: ControllerSession) -> SuperMetroidState:
    """Run west from the Speed Booster door to the settled Bat Cave shelf."""
    return _dash_speed_hall_return(session, "speed_hall_to_bat_cave")


def _u16_ram(ram, addr: int) -> int:
    return int(ram[addr]) | (int(ram[addr + 1]) << 8)


def _farm_upper_gamets_scout(
    session: ControllerSession,
    label: str,
    *,
    min_supers: int,
    min_missiles: int,
    min_pbs: int,
    min_health: int,
    stocked,
    max_waves: int = 8,
    scout_frames: int = 48,
) -> bool:
    """RNG-scouted Bat Cave Gamet swarm farm using 2-shot Ice+Spazer freeze/shatter.

    Shot #1 freezes all 5 stacked 0xF213 Gamets at (96, 152) for 300 frames;
    then save/restore lookahead picks the exact shatter frame d in 0..48 for
    Shot #2 that rolls the needed Power Bombs / Supers / Missiles in 1-3 waves.
    """
    from retro_harness.actions import snes_action
    from super_metroid.ram import parse_state as _parse_state

    env = session.env

    def _gamet_ready(ram) -> bool:
        for sl in range(5):
            b = 0x0F78 + sl * 0x40
            if _u16_ram(ram, b) == 0xF213 and _u16_ram(ram, b + 12) > 0:
                if 108 <= _u16_ram(ram, b + 6) <= 156:
                    return True
        return False

    def _any_frozen(ram) -> bool:
        for sl in range(5):
            b = 0x0F78 + sl * 0x40
            if _u16_ram(ram, b) == 0xF213 and _u16_ram(ram, b + 12) > 0 and _u16_ram(ram, b + 0x26) > 0:
                return True
        return False

    multi_wave = max_waves > 1

    def _position_face_left() -> None:
        recovering_r = False
        braked = 0
        from_far = session.state.samus_x > 150
        for f in range(90):
            st = session.state
            if st.samus_y > 149:
                recovering_r = True
                from_far = False
                hold(session, 1, "RIGHT", "B", "A", reason=f"{label}_dip_rec")
            elif st.samus_x < 116 or (multi_wave and recovering_r and st.samus_x < 121):
                recovering_r = True
                from_far = False
                hold(session, 1, "RIGHT", "B", reason=f"{label}_pos_r")
            elif from_far and multi_wave and st.samus_x > 130:
                recovering_r = False
                btns = ("LEFT", "B", "L") if (f % 2 == 1 and st.vertical_direction == 0) else ("LEFT", "B")
                hold(session, 1, *btns, reason=f"{label}_pos_l")
            elif from_far and multi_wave and st.samus_y < 147:
                recovering_r = False
                hold(session, 1, reason=f"{label}_coast_drop")
            elif not from_far and st.samus_x > (152 if multi_wave else 130):
                recovering_r = False
                btns = ("LEFT", "B", "L") if (f % 2 == 1 and st.vertical_direction == 0) else ("LEFT", "B")
                hold(session, 1, *btns, reason=f"{label}_pos_l")
            elif multi_wave and (st.samus_x > 122 or st.samus_y < 145):
                recovering_r = False
                if st.facing_left and st.pose in (10, 12, 136, 137):
                    hold(session, 1, reason=f"{label}_brake_l")
                else:
                    hold(session, 1, "LEFT", reason=f"{label}_walk_l")
            elif st.pose != 2:
                recovering_r = False
                if st.facing_left and st.pose in (10, 12, 136, 137):
                    hold(session, 1, reason=f"{label}_coast_l")
                else:
                    hold(session, 1, "LEFT", reason=f"{label}_turn_l")
            else:
                break

    act_none = snes_action()
    act_fire = snes_action("X")
    act_l = snes_action("LEFT")
    act_lb = snes_action("LEFT", "B")
    act_rb = snes_action("RIGHT", "B")
    act_rba = snes_action("RIGHT", "B", "A")

    for _wave in range(max_waves):
        if stocked(session.state):
            return True
        _position_face_left()
        # Wait until a swarm rises into the firing band while standing facing left (pose == 2).
        for _ in range(200):
            st = session.state
            if st.pose == 2 and _gamet_ready(env.get_ram()):
                break
            if st.samus_y > 149:
                hold(session, 1, "RIGHT", "B", "A", reason=f"{label}_wf_rec")
            elif st.pose != 2:
                if st.facing_left and st.pose in (10, 12, 136, 137):
                    hold(session, 1, reason=f"{label}_wf_c")
                else:
                    hold(session, 1, "LEFT", reason=f"{label}_wf_l")
            else:
                hold(session, 1, reason=f"{label}_wf_w")
        if not _gamet_ready(env.get_ram()):
            break

        # If Ice freezes them on shot #1, fire shot #1 now so all 5 stay locked at (96, 152).
        if not _any_frozen(env.get_ram()):
            snap_probe = env.em.get_state()
            env.step(act_fire)
            for _ in range(4):
                env.step(act_none)
            froze = _any_frozen(env.get_ram())
            env.em.set_state(snap_probe)
            env.data.update_ram()
            if froze:
                hold(session, 1, "X", reason=f"{label}_freeze")
                hold(session, 9, reason=f"{label}_freeze_cd")

    # Scout shatter delay d in O(d) by advancing cur_snap 1 idle frame per step.
        snap = env.em.get_state()
        cur_snap = snap
        st0 = session.state
        pb0, s0, m0, e0 = st0.power_bombs, st0.super_missiles, st0.missiles, st0.health
        need_pb = max(0, min_pbs - pb0)
        need_s = max(0, min_supers - s0)
        need_m = max(0, min_missiles - m0)
        need_e = max(0, min_health - e0)
        e_drops0 = (need_e + 19) // 20 if need_e > 0 else 0
        rem0 = need_pb + need_s + (need_m + 1) // 2 + e_drops0
        waves0 = (rem0 + 4) // 5
        best = (-100_000, 0, 34 if multi_wave else 38, (0, 0, 0, 0), rem0)
        d_limit = (min(scout_frames, 44) if rem0 > 5 else scout_frames) if multi_wave else scout_frames
        max_ext = min(72, max(scout_frames + 24, 64)) if multi_wave else min(112, max(scout_frames + 48, 96))
        k_max, k_wait, k_left = (40, 18, 30) if multi_wave else (48, 20, 38)
        x_grab = 113 if multi_wave else 108
        try:
            d = 0
            while d < d_limit:
                env.em.set_state(cur_snap)
                if d > 0:
                    env.step(act_none)
                    cur_snap = env.em.get_state()
                env.step(act_fire)
                best_k_sc = -100_000
                best_k = 30 if multi_wave else 38
                best_delta = (0, 0, 0, 0)
                best_rem = rem0
                for k in range(k_max):
                    if k < k_wait:
                        env.step(act_none)
                    elif k < k_left:
                        st1 = _parse_state(env.get_ram())
                        env.step(act_l if st1.samus_x > x_grab else act_none)
                    else:
                        st1 = _parse_state(env.get_ram())
                        env.step(act_rba if (multi_wave and st1.samus_y >= 149) else (act_rb if st1.samus_x < 122 else act_none))
                    st1 = _parse_state(env.get_ram())
                    if st1.health < e0 - 20:
                        break
                    dpb = st1.power_bombs - pb0
                    ds = st1.super_missiles - s0
                    dm = st1.missiles - m0
                    de = st1.health - e0
                    if dpb > 0 or ds > 0 or dm > 0 or de > 0:
                        e_rem = (max(0, need_e - max(0, de)) + 19) // 20 if need_e > max(0, de) else 0
                        rem_pb = max(0, need_pb - dpb)
                        rem_d = (
                            rem_pb
                            + max(0, need_s - ds)
                            + (max(0, need_m - dm) + 1) // 2
                            + e_rem
                        )
                        waves_rem = (rem_d + 4) // 5
                        collected = rem0 - rem_d
                        # Filling max_health turns off Gamet energy drops (47% weight) on later waves.
                        full_hp_bonus = 420 if (multi_wave and e0 < st0.max_health and st1.health >= st0.max_health and waves_rem >= 1) else 0
                        # Every saved wave is worth ~118f -> weight waves_rem heavily,
                        # and weight frame cost (d + k) strongly (~32 pts/f) so we
                        # grab fast without stalling for cosmetic overkill drops.
                        sc = (
                            (waves0 - waves_rem) * 2600
                            + (2200 if rem_d == 0 else 0)
                            + collected * 520
                            + min(dpb, need_pb) * 850
                            - rem_pb * 650
                            + full_hp_bonus
                            + dpb * 60
                            + ds * (110 if multi_wave else 45)
                            + dm * (75 if (multi_wave and m0 < 4) else (45 if multi_wave else 8))
                            + max(0, de) * (10 if multi_wave and e0 < st0.max_health else 0)
                            - (d + k) * (24 if multi_wave else 18)
                        )
                        if sc > best_k_sc:
                            best_k_sc = sc
                            best_k = k + 1
                            best_delta = (dpb, ds, dm, de)
                            best_rem = rem_d
                        if rem_d == 0:
                            break
                if best_k_sc > best[0]:
                    best = (best_k_sc, d, best_k, best_delta, best_rem)
                dpb, ds, dm, de = best[3]
                rem_best = best[4]
                if rem_best == 0 and d <= (8 if multi_wave else 16):
                    break
                if rem_best == 0 and d >= best[1] + (5 if multi_wave else 8):
                    break
                pb_ok = (need_pb == 0) or (dpb >= need_pb) or (need_pb >= 2 and d >= 10 and dpb >= 1 and rem_best <= 5 * max(1, waves0 - 1) - 2)
                if rem0 > 5 and (rem0 - rem_best) >= 4 and rem_best <= 5 * (waves0 - 1) and pb_ok and d >= 8:
                    break
                d += 1
                if d == d_limit and d_limit < max_ext:
                    if (rem0 <= 5 and rem_best > 0) or (rem0 > 5 and rem_best > 5 * (waves0 - 1)):
                        d_limit = max_ext
        finally:
            env.em.set_state(snap)
            env.data.update_ram()

        sc, d, k_grab, _delta, rem_done = best
        if sc <= -90_000:
            break
        if d:
            hold(session, d, reason=f"{label}_scout_d")
        hold(session, 1, "X", reason=f"{label}_shatter")
        for k in range(k_grab):
            if rem_done == 0 and stocked(session.state):
                break
            if k < k_wait:
                hold(session, 1, reason=f"{label}_grab_w")
            elif k < k_left:
                st1 = session.state
                hold(session, 1, *(("LEFT",) if st1.samus_x > x_grab else ()), reason=f"{label}_grab_l")
            else:
                st1 = session.state
                if multi_wave and st1.samus_y >= 149:
                    hold(session, 1, "RIGHT", "B", "A", reason=f"{label}_grab_hop")
                else:
                    hold(session, 1, *(("RIGHT", "B") if st1.samus_x < 122 else ()), reason=f"{label}_grab_r")
    return stocked(session.state)


def _farm_upper_gamets_safe(
    session: ControllerSession,
    label: str,
    *,
    stocked,
    frames: int,
) -> bool:
    """Upper-shelf Gamet farm with pipe-dip recovery so every entry offset stays on the ledge."""
    hold(session, 3, "LEFT", reason=f"{label}_tl")
    for f in range(frames):
        st = session.state
        if stocked(st):
            return True
        if st.samus_y > 149:
            keys: tuple[str, ...] = ("RIGHT", "B", "A") if (f % 16) < 8 else ("RIGHT", "B")
            hold(session, 1, *keys, reason=f"{label}_pipe_recover")
            continue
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


def _descend_bat_cave_fast(session: ControllerSession, label: str) -> SuperMetroidState:
    """Fast searched shot-block descent (r10,c10 + r17,c9 are shot blocks, not bomb blocks)."""
    from super_metroid.routes.rooms.wave.searched import block_addr, cap_open
    from super_metroid.routes.skills.beam import BeamSpec, play_beam, play_door_leg, with_pumps

    b1 = 0x10002 + 2 * (10 * 16 + 10)
    b2 = 0x10002 + 2 * (17 * 16 + 9)
    chords = with_pumps((
        "-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "L+B+A", "R+B+A",
        "D/D+X", "L+D/L+D+X", "R+D/R+D+X", "D+X", "D+A", "D+A+X",
        "l+X", "l+L+X", "l+R+X", "l+R+B+X", "X",
    ))
    st = session.state
    shaft_guide = (
        ((st.samus_x, st.samus_y), (136, 128), (168, 139), (168, 175), (160, 225), (152, 255), (152, 315), (144, 355))
        if (st.samus_y > 142 and st.samus_x < 132)
        else ((st.samus_x, st.samus_y), (168, 139), (168, 175), (160, 225), (152, 255), (152, 315), (144, 355))
    )
    shaft = BeamSpec(
        room=ROOM_BAT_CAVE,
        guide=shaft_guide,
        chords=chords,
        goal="region",
        goal_x=(124, 176),
        goal_y=(355, 405),
        watch=((b1, 0x1000), (b2, 0x1000), (0x0CCE, 16)),
        reward=((b1, 0x1000, 0, 240.0), (b2, 0x1000, 0, 280.0)),
        chunk=2,
        width=220,
        per_cell=26,
        tube=76.0,
        speed_weight=16.0,
        energy_weight=1.0,
        max_damage=16,
        max_frames=140,
        smooth=True,
    )
    play_beam(session, shaft, label=f"{label}_shaft")
    st = session.state
    door_chords = with_pumps((
        "-", "L", "R", "L+B", "R+B", "A", "L+A", "R+A", "L+B+A", "R+B+A",
        "L+X", "L+B+X", "L+A+X", "L+B+A+X", "X", "U", "U+L", "U+L+B",
    ))
    door = BeamSpec(
        room=ROOM_BAT_CAVE,
        guide=((st.samus_x, st.samus_y), (112, 376), (80, 362), (46, 392), (19, 395)),
        chords=door_chords,
        goal="door",
        goal_x=(10, 38),
        goal_y=(380, 412),
        chunk=2,
        width=180,
        per_cell=26,
        tube=72.0,
        speed_weight=16.0,
        no_damage=True,
        energy_weight=12.0,
        max_frames=110,
        smooth=True,
        **cap_open(block_addr(16, 368, 16)),
    )
    from dataclasses import replace as _replace

    door_fb = _replace(door, no_damage=False, max_damage=12, max_frames=130)
    try:
        return play_door_leg(session, (door,), ROOM_BUBBLE, label=f"{label}_door", keep=4)
    except (RuntimeError, TimeoutError):
        return play_door_leg(session, (door_fb,), ROOM_BUBBLE, label=f"{label}_door_fb", keep=4)


def _play_prkd_bat_cave_return(
    session: ControllerSession,
    *,
    min_supers: int = 1,
    min_missiles: int = 0,
    min_pbs: int = 0,
    min_health: int = 0,
    farm_frames: int = 450,
) -> SuperMetroidState:
    """Farm upper Gamets only when under target stock, then fast-descend Bat Cave to Bubble Mountain."""
    from super_metroid.routes.rooms.norfair.to_speed import _farm_upper_gamets
    from super_metroid.routes.rooms.wave.searched import MOVE, SHOOT_LEFT, block_addr, cap_open
    from super_metroid.routes.skills.beam import BeamSpec, play_door_leg

    label = "prkd_bat_cave_return"
    require_room(session, ROOM_BAT_CAVE, label)
    if session.state.selected_item != 0:
        hold(session, 1, "LEFT", "B", "Y", reason=f"{label}_beam_cancel")
        if session.state.selected_item != 0:
            select_weapon(session, 0)

    def _is_stocked(st: SuperMetroidState) -> bool:
        return (
            st.super_missiles >= min_supers
            and st.missiles >= min_missiles
            and st.power_bombs >= min_pbs
            and st.health >= min_health
        )

    if not _is_stocked(session.state):
        from super_metroid.routes.skills.race import best_line

        st0 = session.state
        rem0 = (
            max(0, min_pbs - st0.power_bombs)
            + max(0, min_supers - st0.super_missiles)
            + (max(0, min_missiles - st0.missiles) + 1) // 2
            + ((max(0, min_health - st0.health) + 19) // 20 if min_health > st0.health else 0)
        )
        if rem0 > 5 and getattr(session, "env", None) is not None:
            def _make_farm_line(shift: int):
                def _run(sess: ControllerSession):
                    if shift:
                        hold(sess, shift, reason=f"{label}_shift")
                    ok = _farm_upper_gamets_scout(
                        sess, label, min_supers=min_supers, min_missiles=min_missiles,
                        min_pbs=min_pbs, min_health=min_health, stocked=_is_stocked,
                    )
                    if not ok:
                        raise TimeoutError(f"{label}: shift {shift} did not stock")
                return _run

            try:
                best_line(
                    session,
                    {f"s{sh}": _make_farm_line(sh) for sh in (0, 2, 4)},
                    cost=lambda frames, st, _n: float(frames) + (0.0 if _is_stocked(st) else 10000.0),
                    label=f"{label}_farm_race",
                )
            except TimeoutError:
                _farm_upper_gamets_scout(
                    session, label, min_supers=min_supers, min_missiles=min_missiles,
                    min_pbs=min_pbs, min_health=min_health, stocked=_is_stocked,
                )
        else:
            _farm_upper_gamets_scout(
                session,
                label,
                min_supers=min_supers,
                min_missiles=min_missiles,
                min_pbs=min_pbs,
                min_health=min_health,
                stocked=_is_stocked,
            )
    if not _is_stocked(session.state) and not _farm_upper_gamets_safe(
        session, label, stocked=_is_stocked, frames=farm_frames
    ):
        raise TimeoutError(
            f"{label}: Gamets did not reach M>={min_missiles}, S>={min_supers}, "
            f"PB>={min_pbs}, E>={min_health}: {session.state}"
        )
    try:
        return _descend_bat_cave_fast(session, label)
    except (RuntimeError, TimeoutError):
        pass

    for f in range(120):
        st = session.state
        if st.samus_x >= 132 and st.samus_y <= 142 and st.vertical_direction == 0:
            break
        if st.samus_y > 142 and st.vertical_direction == 0:
            hold(session, 16, "RIGHT", "B", "A", reason=f"{label}_diphop")
        else:
            hold(session, 1, "RIGHT", "B", *(("X",) if f % 7 == 0 else ()), reason=f"{label}_dipr")
    _shelf_bomb_to_cavity(session, label)
    _cavity_hole_to_floor(session, label)
    if session.state.samus_y < 340:
        from super_metroid.routes.controller_common import ensure_morph

        morph_poses = frozenset({29, 30, 31, 32, 49, 50, 51, 52, 65})
        for f in range(260):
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
        for f in range(240):
            st = session.state
            if st.samus_y >= 340:
                break
            if st.samus_x > 156:
                hold(session, 1, "LEFT", reason=f"{label}_c9")
            elif st.samus_x < 148:
                hold(session, 1, "RIGHT", reason=f"{label}_c9r")
            elif st.pose not in morph_poses:
                ensure_morph(session)
            elif f % 20 < 2:
                hold(session, 1, "X", reason=f"{label}_b2")
            else:
                hold(session, 1, reason=f"{label}_bw2")
        for _ in range(30):
            if session.state.samus_y >= 385 and session.state.velocity_y == 0:
                break
            hold(session, 1, reason=f"{label}_dm")
    st = session.state
    # The bottom door is across a lava gap from the shaft. Search the hop
    # from the falling-ball handoff so it lands on the sill above the lava.
    door = BeamSpec(
        room=ROOM_BAT_CAVE,
        guide=((st.samus_x, st.samus_y), (146, 386), (114, 392), (85, 360), (52, 365),
               (40, 395), (19, 395)),
        chords=MOVE + SHOOT_LEFT + ("U", "U+L", "U+A"),
        goal="door", goal_x=(10, 38), goal_y=(367, 422),
        chunk=3, width=170, per_cell=24, tube=55.0, max_frames=190, smooth=True, jobs=12,
        **cap_open(block_addr(16, 368, 16)),
    )
    return play_door_leg(session, (door,), ROOM_BUBBLE, label=label, keep=4)


def play_prkd_bat_cave_return(session: ControllerSession) -> SuperMetroidState:
    """Take a Gamet Super for Single Chamber, then descend to Bubble Mountain."""
    return _play_prkd_bat_cave_return(session, min_supers=1, min_health=0, farm_frames=450)


def play_prkd_bat_cave_return_ridley_stock(session: ControllerSession) -> SuperMetroidState:
    """3-tier Bat Cave return stock model (Zeni 0-cycle / 1-cycle / 2-cycle).

    - Tier 0 (0-cycle straight-through, ~3.5s): entry M>=7, S>=7, PB>=3, E>=265
      -> zero pipe wait, immediate fast shot-block descent.
    - Tier 1 (1-cycle pipe farm, ~4.7s): entry S>=4, PB>=3 (<=5 drops needed)
      -> 1 scouted Gamet wave to hit S>=7/8 + PB>=3 + E>=265.
    - Tier 2 (2-cycle farm, ~6.0s): low-entry S<=3 or PB<3
      -> scouted Gamet waves to hit S>=8 + PB>=3 + E>=265 (or S>=7 + M>=5 when M>=5).
    """
    st = session.state
    if st.missiles >= 7 and st.super_missiles >= 7 and st.power_bombs >= 3 and st.health >= 265:
        return _play_prkd_bat_cave_return(
            session, min_supers=7, min_missiles=7, min_pbs=3, min_health=265, farm_frames=0
        )
    if st.missiles >= 5:
        return _play_prkd_bat_cave_return(
            session, min_supers=7, min_missiles=5, min_pbs=3, min_health=285, farm_frames=2400
        )
    return _play_prkd_bat_cave_return(
        session, min_supers=7, min_missiles=0, min_pbs=3, min_health=265, farm_frames=2400
    )


_BAT_CAVE_CLIMB_GUIDE = (
    (39, 395), (94, 395), (144, 372), (152, 310), (154, 255),
    (164, 207), (168, 152), (195, 139), (228, 120),
)


def play_bat_cave_to_speed_fast(session: ControllerSession) -> SuperMetroidState:
    """Fast searched Bat Cave climb (0xB07A -> 0xACF0) following the TAS line.

    Breaks the two vertical shot-block shafts (r17 c9 and r10 c10) while rising
    with Hi-Jump, RNG-scouts 1 wave of upper Gamets (S>=2 + PB>=1 + full HP)
    when empty so R100 finishes in <=2 waves, and shoots the right blue door
    (r6 c14) on the run.
    """
    from super_metroid.routes.skills.beam import BeamSpec, play_beam, play_door_leg, with_pumps

    label = "bat_cave_to_speed_fast"
    require_room(session, ROOM_BAT_CAVE, label)
    if session.state.selected_item != 0:
        select_weapon(session, 0)
    b1 = 0x10002 + 2 * (17 * 16 + 9)
    b2 = 0x10002 + 2 * (10 * 16 + 10)
    door_tile = 0x10002 + 2 * (6 * 16 + 14)
    need_ammo = session.state.super_missiles < 1 and session.state.missiles < 5
    base_chords = with_pumps((
        "-", "R", "L", "R+B", "L+B", "A", "R+A", "L+A", "R+B+A", "L+B+A",
        "U+X", "U+A", "U+A+X", "U+R+A+X", "r+R+B+X", "r+R+A+X", "r+R+B+A+X",
        "R+X", "R+B+X", "R+A+X", "X",
    ))
    if need_ammo:
        shelf = BeamSpec(
            room=ROOM_BAT_CAVE,
            guide=_BAT_CAVE_CLIMB_GUIDE[:-2] + ((142, 139),),
            chords=base_chords,
            goal_x=(122, 152), goal_y=(125, 145), goal_grounded=True,
            watch=((b1, 0x1000), (b2, 0x1000), (0x0CCE, 1)),
            reward=((b1, 0x1000, 0, 220.0), (b2, 0x1000, 0, 220.0)),
            chunk=3, width=240, per_cell=28, tube=76.0, max_drop=48, miss_cost=16.0,
            speed_weight=12.0, energy_weight=8.0, max_frames=280, smooth=True,
        )
        play_beam(session, shelf, label=f"{label}_shelf")
        # RNG-scout 1 wave for S>=1 (keeps Speed Hall on 1-Super fast door instead of 5M fallback).
        _farm_upper_gamets_scout(
            session,
            label,
            min_supers=1,
            min_missiles=0,
            min_pbs=0,
            min_health=0,
            stocked=lambda st: st.super_missiles >= 1,
            max_waves=1,
            scout_frames=84,
        )
        if session.state.super_missiles < 1 and session.state.missiles < 5:
            if not _farm_upper_gamets_safe(
                session, label,
                stocked=lambda st: st.super_missiles >= 1 or st.missiles >= 5,
                frames=600,
            ):
                raise TimeoutError(f"{label}: Gamets did not drop 1 Super or 5 Missiles: {session.state}")
        st = session.state
        exit_kwargs = dict(
            room=ROOM_BAT_CAVE,
            guide=((st.samus_x, st.samus_y), (140, 139), (168, 139), (195, 139), (228, 120)),
            chords=base_chords,
            goal="door", goal_x=(195, 255), goal_y=(88, 170),
            watch=((door_tile, 0x1000), (0x0CCE, 1)),
            reward=((door_tile, 0x1000, 0, 180.0),),
            chunk=2, width=160, per_cell=22, tube=64.0, max_drop=48,
            speed_weight=8.0, energy_weight=8.0, max_frames=130, smooth=True,
        )
        try:
            play_beam(session, BeamSpec(**exit_kwargs, no_damage=True), label=f"{label}_exit")
        except (RuntimeError, TimeoutError):
            play_beam(session, BeamSpec(**exit_kwargs), label=f"{label}_exit_fb")
        return wait_ordinary_room(session, ROOM_SPEED_HALL, settle_frames=260, label=label)
    door = BeamSpec(
        room=ROOM_BAT_CAVE,
        guide=_BAT_CAVE_CLIMB_GUIDE,
        chords=base_chords,
        goal="door", goal_x=(195, 255), goal_y=(88, 170),
        watch=((b1, 0x1000), (b2, 0x1000), (door_tile, 0x1000), (0x0CCE, 16)),
        reward=((b1, 0x1000, 0, 260.0), (b2, 0x1000, 0, 260.0), (door_tile, 0x1000, 0, 220.0)),
        chunk=3, width=260, per_cell=30, tube=80.0, max_drop=72, miss_cost=16.0,
        speed_weight=16.0, energy_weight=6.0, max_damage=8, max_frames=240, extra_frames=9, smooth=True,
    )
    return play_door_leg(session, (door,), ROOM_SPEED_HALL, label=label, keep=6, settle_frames=260)


__all__ = [
    "play_bat_cave_to_speed_fast",
    "play_prkd_bat_cave_return",
    "play_prkd_bat_cave_return_ridley_stock",
    "play_speed_hall_to_bat_cave",
    "play_speed_pickup_to_hall",
    "play_speed_return_to_bubble",
    "play_speed_room_to_bat_cave",
    "ROOM_BAT_CAVE",
    "ROOM_BUBBLE",
    "ROOM_SPEED",
    "ROOM_SPEED_HALL",
    "ITEM_SPEED",
]
