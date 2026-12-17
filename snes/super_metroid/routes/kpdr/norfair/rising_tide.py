"""Norfair Rising Tide → Bubble Mountain by lava tunnel or upper platforms."""

# Ticket k4.

from __future__ import annotations

from super_metroid.ram import GRAVITY_MASK, MORPH_BALL_MASK, SuperMetroidState
from super_metroid.routes.controller_common import (
    hold,
    hold_until,
    require_room,
    select_weapon,
    unmorph,
    wait_ordinary_room,
)
from super_metroid.routes.skills.geometry import STANDING_POSES
from super_metroid.routes.kpdr.rooms import (
    ITEM_HI_JUMP,
    ROOM_BUBBLE,
    ROOM_RISING_TIDE,
)
from super_metroid.routes.runtime import ControllerSession
from super_metroid.routes.skills.knockback import (
    escape_knockback_spin,
    is_knockback,
)

# Rising Tide is 5 screens wide. The upper-platform route starts on the west
# lip near (39, 139) and uses charged Hi-Jumps to reach the east blue door.
_RISING_CROSS_FRAMES = 5000
_RISING_TO_BUBBLE_SETTLE_FRAMES = 320
_TUNNEL_ITEMS = GRAVITY_MASK | MORPH_BALL_MASK | ITEM_HI_JUMP
_TUNNEL_DAMAGE_BUDGET = 60
_BUBBLE_ENERGY_FLOOR = 100


def _rising_land_and_arm(session: ControllerSession, label: str) -> None:
    """Entry settle on left lip + beam select (no cross inputs)."""
    for _ in range(40):
        state = hold(session, 1, reason=f"{label}_land")
        if state.velocity_y == 0 and state.pose in STANDING_POSES:
            break
    unmorph(session)
    select_weapon(session, 0)


def _rising_cross_to_bubble(session: ControllerSession, label: str) -> None:
    """Open-loop corridor cross + right blue door (frame budgets unchanged)."""
    max_x = session.state.samus_x
    min_y = session.state.samus_y
    door_reached = False
    stuck_frames = 0
    last_x = session.state.samus_x

    for frame in range(_RISING_CROSS_FRAMES):
        state = session.state
        if state.room_id == ROOM_BUBBLE:
            break

        max_x = max(max_x, state.samus_x)
        min_y = min(min_y, state.samus_y)
        if abs(state.samus_x - last_x) <= 1:
            stuck_frames += 1
        else:
            stuck_frames = 0
            last_x = state.samus_x

        # Knockback / contact: spin-escape right (assist energy can stunlock).
        if is_knockback(state):
            escape_knockback_spin(
                session,
                prefer_dir="RIGHT",
                run_frames=6,
                spin_frames=20,
                label=label,
                stop_room_id=ROOM_BUBBLE,
            )
            stuck_frames = 0
            last_x = session.state.samus_x
            continue

        # Door approach band (x≥930): continuous shoot-run; keep door altitude.
        # Falling under the door platform (y>170) and walking past the shell
        # without transition is the common miss — climb back, then re-pressure.
        if state.samus_x >= 930:
            door_reached = True
            if state.selected_item != 0:
                select_weapon(session, 0)
            if state.samus_y > 170:
                if state.samus_x > 1040:
                    hold(session, 1, "LEFT", "B", reason=f"{label}_under_back")
                elif (
                    state.velocity_y == 0
                    and state.pose in STANDING_POSES
                ):
                    for _ in range(14):
                        hold(session, 1, "A", reason=f"{label}_door_charge")
                    for _ in range(40):
                        st = hold(
                            session, 1, "RIGHT", "B", "A", reason=f"{label}_door_up"
                        )
                        if st.room_id == ROOM_BUBBLE:
                            break
                else:
                    hold(session, 1, "RIGHT", "B", "A", reason=f"{label}_under_hop")
                continue
            phase = frame % 16
            if phase < 8:
                inputs = ("RIGHT", "B", "X")
            elif phase < 12:
                inputs = ("RIGHT", "B", "A")
            else:
                inputs = ("RIGHT", "B")
            state = hold(session, 1, *inputs, reason=f"{label}_door")
            if state.room_id == ROOM_BUBBLE:
                break
            continue

        # Mid-room low: charged Hi-Jump to stay on platforms above lava.
        if (
            state.velocity_y == 0
            and state.samus_y > 150
            and state.pose in STANDING_POSES
        ):
            for _ in range(12):
                hold(session, 1, "A", reason=f"{label}_charge")
            for _ in range(32):
                st = hold(session, 1, "RIGHT", "B", "A", reason=f"{label}_hj")
                if st.room_id == ROOM_BUBBLE:
                    break
            continue

        # Stuck on a ledge / enemy body: short reverse then re-commit right.
        if stuck_frames > 40:
            for _ in range(10):
                hold(session, 1, "LEFT", "B", reason=f"{label}_unstick_back")
            for _ in range(10):
                hold(session, 1, "A", reason=f"{label}_unstick_charge")
            for _ in range(35):
                hold(session, 1, "RIGHT", "B", "A", reason=f"{label}_unstick_jump")
            stuck_frames = 0
            last_x = session.state.samus_x
            continue

        # Default cross: run-jump cadence; occasional beam for Sovas.
        if state.selected_item != 0:
            select_weapon(session, 0)
        phase = frame % 32
        if phase < 3:
            inputs = ("RIGHT", "B", "X")
        elif phase < 22:
            inputs = ("RIGHT", "B", "A")
        else:
            inputs = ("RIGHT", "B")
        state = hold(session, 1, *inputs, reason=f"{label}_cross")
        if state.room_id == ROOM_BUBBLE:
            break
    else:
        state = session.state
        raise TimeoutError(
            f"{label}: right blue door missed before room "
            f"0x{ROOM_BUBBLE:04X}; room=0x{state.room_id:04X} "
            f"pose={state.pose} xy=({state.samus_x},{state.samus_y}) "
            f"door_transition={state.door_transition} max_x={max_x} "
            f"min_y={min_y} door_reached={door_reached} "
            f"selected={state.selected_item}"
        )


def play_rising_tide_to_bubble(session: ControllerSession) -> SuperMetroidState:
    """Take the lava tunnel from the west lip when the energy budget allows."""
    label = "rising_tide_to_bubble"
    require_room(session, ROOM_RISING_TIDE, label)

    state = session.state
    if (
        state.samus_x < 64
        and state.equipped_items & _TUNNEL_ITEMS == _TUNNEL_ITEMS
        and state.health >= _BUBBLE_ENERGY_FLOOR + _TUNNEL_DAMAGE_BUDGET
    ):
        return _play_rising_tide_tunnel(session, label, gravity_route=True)

    _rising_land_and_arm(session, label)
    _rising_cross_to_bubble(session, label)

    return wait_ordinary_room(
        session,
        ROOM_BUBBLE,
        settle_frames=_RISING_TO_BUBBLE_SETTLE_FRAMES,
        label=label,
    )


def play_rising_tide_no_hijump(session: ControllerSession) -> SuperMetroidState:
    """Cross Rising Tide (0xAFA3 -> 0xACB3) without Hi-Jump via the morph tunnel."""
    label = "rising_tide_no_hj"
    require_room(session, ROOM_RISING_TIDE, label)
    return _play_rising_tide_tunnel(session, label)


def _play_rising_tide_tunnel(
    session: ControllerSession, label: str, *, gravity_route: bool = False,
) -> SuperMetroidState:
    if session.state.selected_item:
        hold(session, 1, "Y", reason=f"{label}_beam")

    if gravity_route:
        from super_metroid.routes.controller_common import is_morph
        from super_metroid.routes.skills.beam import BeamSpec, chord, play_beam, with_pumps

        # Live 1-frame-accurate mockball into the 1,100px r=13 bottom tunnel (~3.0 px/f vs 2.0 px/f).
        # Stepping air_f by 1 frame guarantees hitting the exact 1-2f mockball landing window on every entry.
        env = getattr(session, "env", None)
        mock_ok = False
        if env is not None and hasattr(env, "em"):
            u16 = lambda r, a: int(r[a]) | (int(r[a + 1]) << 8)
            a_rb, a_rbl, a_rba = chord("R+B"), chord("R+B+l"), chord("R+B+A")
            a_d, a_a, a_rd, a_r, a_lb = chord("D"), chord("A"), chord("R+D"), chord("R"), chord("L+B")
            snap = env.em.get_state()
            e0 = session.state.health
            best_mb: tuple[int, tuple[int, int, int, int]] | None = None
            try:
                for back_f in (0, 2, 4, 6):
                    env.em.set_state(snap)
                    for _ in range(back_f):
                        env.step(a_lb)
                    rf = 0
                    for f in range(44):
                        r = env.get_ram()
                        env.step(a_rbl if (f % 2 == 1 and r[0x0B36] == 0) else a_rb)
                        rf += 1
                        if u16(env.get_ram(), 0x0AF6) >= 78:
                            break
                    st_e = env.em.get_state()
                    for jmp_f in (2, 3, 4, 5):
                        env.em.set_state(st_e)
                        for _ in range(jmp_f):
                            env.step(a_rba)
                        for _ in range(16):
                            env.step(a_rb)
                        cur_air = env.em.get_state()
                        for air_f in range(16, 42):
                            env.em.set_state(cur_air)
                            if air_f > 16:
                                env.step(a_rb)
                                cur_air = env.em.get_state()
                            r_pre = env.get_ram()
                            if r_pre[0x0B36] != 2 or u16(r_pre, 0x0AFA) < 176:
                                continue
                            for act in (a_d, a_a, a_rd):
                                env.step(act)
                            tot = back_f + rf + jmp_f + air_f + 3
                            if best_mb is not None and tot + 310 >= best_mb[0]:
                                continue
                            for k in range(1, 390):
                                if best_mb is not None and tot + k >= best_mb[0]:
                                    break
                                env.step(a_r)
                                r = env.get_ram()
                                if k == 10 and ((not is_morph(u16(r, 0x0A1C))) or u16(r, 0x0AFA) < 210):
                                    break
                                if u16(r, 0x0AF6) >= 1110:
                                    e_end = u16(r, 0x09C2)
                                    if e_end >= max(_BUBBLE_ENERGY_FLOOR + 20, e0 - 30):
                                        dmg = max(0, e0 - e_end)
                                        score = tot + k + 3 * dmg
                                        if best_mb is None or score < best_mb[0]:
                                            best_mb = (score, (back_f, rf, jmp_f, air_f))
                                    break
            finally:
                env.em.set_state(snap)
                env.data.update_ram()
            if best_mb is not None:
                back_f, rf, jmp_f, air_f = best_mb[1]
                if back_f:
                    hold(session, back_f, "LEFT", "B", reason=f"{label}_mb_bk")
                for f in range(rf):
                    btns = ("RIGHT", "B", "L") if (f % 2 == 1 and session.state.vertical_direction == 0) else ("RIGHT", "B")
                    hold(session, 1, *btns, reason=f"{label}_mb_run")
                hold(session, jmp_f, "RIGHT", "B", "A", reason=f"{label}_mb_jmp")
                hold(session, air_f, "RIGHT", "B", reason=f"{label}_mb_air")
                hold(session, 1, "DOWN", reason=f"{label}_mb_d")
                hold(session, 1, "A", reason=f"{label}_mb_a")
                hold(session, 1, "RIGHT", "DOWN", reason=f"{label}_mb_rd")
                for _ in range(400):
                    if session.state.samus_x >= 1115:
                        break
                    hold(session, 1, "RIGHT", reason=f"{label}_mb_roll")
                mock_ok = session.state.samus_x >= 1110

        try:
            if not mock_ok:
                st0 = session.state
                entry_spec = BeamSpec(
                    room=ROOM_RISING_TIDE,
                    guide=((st0.samus_x, st0.samus_y), (85, 145), (125, 195), (165, 217), (225, 217), (285, 217)),
                    chords=("-", "R", "R+B", "A", "R+A", "R+B+A", "D", "R+D", "D+A", "D/-/-"),
                    goal="region",
                    goal_x=(268, 320),
                    goal_y=(205, 224),
                    watch=((0x0B42, 1), (0x0B46, 1)),
                    chunk=2,
                    width=120,
                    per_cell=18,
                    tube=96.0,
                    energy_weight=2.0,
                    max_damage=20,
                    max_frames=140,
                    smooth=True,
                )
                play_beam(session, entry_spec, label=f"{label}_entry")
                for _ in range(420):
                    st = session.state
                    if st.samus_x >= 1110:
                        break
                    hold(session, 1, "RIGHT", reason=f"{label}_tunnel")
                else:
                    raise TimeoutError(f"{label}: lava tunnel stalled at ({st.samus_x}, {st.samus_y})")
            for _ in range(4):
                if session.state.pose not in (29, 30, 31, 32, 49, 50, 55, 56, 65):
                    break
                hold(session, 1, "UP", "RIGHT", reason=f"{label}_unmorph")
                hold(session, 1, "RIGHT", reason=f"{label}_unmorph_gap")
            st = session.state
            door_tile = 0x10002 + 2 * (6 * 80 + 78)
            exit_spec = BeamSpec(
                room=ROOM_RISING_TIDE,
                guide=((st.samus_x, st.samus_y), (1150, 130), (1200, 135), (1235, 139), (1260, 139)),
                chords=with_pumps((
                    "-", "R", "L", "R+B", "A", "R+A", "R+B+A",
                    "U", "R+X", "R+B+X", "R+A+X", "R+B+A+X", "X",
                )),
                goal="door",
                goal_x=(1220, 1280),
                goal_y=(96, 168),
                watch=((door_tile, 0x1000), (0x0CCE, 1)),
                reward=((door_tile, 0x1000, 0, 180.0),),
                chunk=2,
                width=140,
                per_cell=20,
                tube=110.0,
                speed_weight=8.0,
                energy_weight=2.0,
                max_damage=35,
                max_frames=140,
                smooth=True,
            )
            play_beam(session, exit_spec, label=f"{label}_exit")
            return wait_ordinary_room(
                session, ROOM_BUBBLE, settle_frames=_RISING_TO_BUBBLE_SETTLE_FRAMES, label=label,
            )
        except (RuntimeError, TimeoutError):
            pass

    # Drop into the bottom morph tunnel before the lava rises, then roll to its exit.
    if gravity_route:
        # Down during the door drop can be swallowed by the landing pose.
        hold_until(
            session,
            lambda st: st.samus_x >= 49 and st.vertical_direction == 0,
            "RIGHT", "B", timeout=35, reason=f"{label}_tunnel_approach",
        )
    else:
        hold(session, 6, "RIGHT", "B", reason=f"{label}_step")
    hold(session, 2, "DOWN", reason=f"{label}_m1")
    hold(session, 2, reason=f"{label}_m1s")
    hold(session, 2, "DOWN", reason=f"{label}_m2")
    hold(session, 2, reason=f"{label}_m2s")
    # Gravity can roll under the first exit steps and start the climb farther east.
    roll_to, roll_limit = (1120, 560) if gravity_route else (945, 460)
    for _ in range(roll_limit):
        st = hold(session, 1, "RIGHT", reason=f"{label}_tunnel")
        if st.samus_x >= roll_to:
            break
    else:
        if gravity_route:
            raise TimeoutError(f"{label}: lava tunnel stalled at ({st.samus_x}, {st.samus_y})")
    for _ in range(4):
        hold(session, 2, "UP", reason=f"{label}_unmorph")
        hold(session, 2, reason=f"{label}_unmorph_gap")
        if session.state.pose not in (29, 30, 31, 32, 49, 50, 55, 56, 65):
            break

    # Cross the exit steps onto the blue door ledge (1243, 139).
    has_hj = bool(session.state.collected_items & ITEM_HI_JUMP)
    for _ in range(6):
        for _ in range(60):
            s = session.state
            if s.velocity_y == 0 and s.vertical_direction == 0:
                break
            hold(session, 1, "RIGHT", "B", reason=f"{label}_land")
        s = session.state
        if s.samus_x >= (1210 if has_hj else 1215) and s.samus_y <= 150:
            break
        if has_hj:
            if s.samus_y <= 160 and s.samus_x < 1030:
                for _ in range(30):
                    s = hold(session, 1, "RIGHT", "B", reason=f"{label}_edge")
                    if s.samus_x >= 1030 or s.velocity_y != 0:
                        break
            if s.samus_y > 160 and (1075 <= s.samus_x <= 1087 or 1138 <= s.samus_x <= 1152 or s.samus_x >= 1190):
                if s.samus_x >= 1190:
                    for _ in range(15):
                        if session.state.samus_x <= 1184:
                            break
                        hold(session, 1, "LEFT", reason=f"{label}_clear_lip")
                    hold(session, 2, "RIGHT", reason=f"{label}_face_door")
                hold(session, 14, "A", reason=f"{label}_up_clear")
                hold(session, 24, "RIGHT", "B", "A", reason=f"{label}_over")
            else:
                hold(session, 2, "RIGHT", "B", reason=f"{label}_runup")
                hold(session, 26, "RIGHT", "B", "A", reason=f"{label}_hop")
            for _ in range(45):
                s = hold(session, 1, "RIGHT", "B", reason=f"{label}_arc")
                if s.samus_x >= 1210 and s.samus_y <= 150:
                    break
                if s.velocity_y == 0 and s.vertical_direction == 0:
                    break
        else:
            hold(session, 2, "RIGHT", "B", reason=f"{label}_runup")
            hold(session, 34, "RIGHT", "B", "A", reason=f"{label}_hop")
            for _ in range(50):
                s = hold(session, 1, "RIGHT", "B", reason=f"{label}_arc")
                if s.samus_x >= 1215 and s.samus_y <= 150:
                    break
                if s.velocity_y == 0 and s.vertical_direction == 0:
                    break

    for frame in range(260):
        st = session.state
        if st.room_id == ROOM_BUBBLE and st.game_state == 8 and not st.door_transition:
            return st
        if st.room_id == ROOM_BUBBLE or st.door_transition:
            hold(session, 1, reason=f"{label}_settle_bm")
        else:
            keys = ("RIGHT", "B", "X") if frame % 6 == 0 else ("RIGHT", "B")
            hold(session, 1, *keys, reason=f"{label}_enter_bm")
    raise TimeoutError(f"{label}: Bubble Mountain did not settle: {session.state}")


def play_cathedral_hijump_clean(session: ControllerSession) -> SuperMetroidState:
    """Cathedral (0xA788 -> 0xAFA3) with Hi-Jump + Varia: stalactite-safe hops and overhang recovery."""
    from super_metroid.routes.controller_common import (
        check_alive_and_room,
        ensure_beam_ready,
        fast_select_weapon,
        read_room_tile_type,
    )
    from super_metroid.routes.kpdr.rooms import ROOM_CATHEDRAL

    env = session.env
    label = "cathedral_hijump_clean"
    require_room(session, ROOM_CATHEDRAL, label)
    if session.state.super_missiles < 1:
        raise RuntimeError(f"{label}: need >=1 Super for green exit door")
    ensure_beam_ready(session, label=label)
    unmorph(session)

    door_opened, door_opened_f, hop_left, prev_x, stuck = False, 0, 0, -1, 0
    for frame in range(900):
        st = check_alive_and_room(session, (ROOM_CATHEDRAL, ROOM_RISING_TIDE), label=label)
        if st.room_id == ROOM_RISING_TIDE or st.game_state != 8 or st.door_transition:
            return wait_ordinary_room(session, ROOM_RISING_TIDE, settle_frames=320, label=label)
        if st.samus_x >= 645:
            if st.samus_y < 365:
                if not door_opened and st.samus_y >= 260 and st.selected_item != 2:
                    fast_select_weapon(session, 2, label=f"{label}_s")
                btn = ("RIGHT",) if st.samus_x < 688 else (("LEFT",) if st.samus_x > 708 else ())
                hold(session, 1, *btn, reason=f"{label}_drop")
                hop_left = 0
                continue
            if not door_opened or (frame - door_opened_f > 70 and st.super_missiles >= 1):
                if st.samus_x < 685:
                    hold(session, 1, "RIGHT", "B", reason=f"{label}_tod")
                    continue
                if st.selected_item != 2:
                    fast_select_weapon(session, 2, label=f"{label}_s2")
                if not st.facing_right:
                    hold(session, 1, "RIGHT", reason=f"{label}_face")
                s0 = session.state.super_missiles
                for _ in range(10):
                    if session.state.room_id == ROOM_RISING_TIDE or session.state.door_transition:
                        return wait_ordinary_room(session, ROOM_RISING_TIDE, settle_frames=320, label=label)
                    hold(session, 2, "RIGHT", "X", reason=f"{label}_fs")
                    hold(session, 3, "RIGHT", reason=f"{label}_ws")
                    if session.state.super_missiles < s0:
                        break
                fast_select_weapon(session, 0, label=f"{label}_b")
                hold(session, 14, "RIGHT", "B", reason=f"{label}_push")
                door_opened, door_opened_f = True, frame
            else:
                hold(session, 1, "RIGHT", "B", *(("X",) if frame % 7 == 0 else ()), reason=f"{label}_in")
            continue
        if st.vertical_direction == 0 and 255 <= st.samus_x <= 385 and st.samus_y >= 245:
            for _ in range(50):
                if session.state.samus_x <= 252:
                    break
                hold(session, 1, "LEFT", "B", reason=f"{label}_ovl")
            hold(session, 3, "RIGHT", reason=f"{label}_ovt")
            for _ in range(34):
                s2 = hold(session, 1, "RIGHT", "B", "A", reason=f"{label}_ovj")
                if s2.samus_y <= 210 and s2.samus_x >= 305:
                    break
            hop_left, stuck, prev_x = 0, 0, -1
            continue
        if st.vertical_direction == 0 and 145 <= st.samus_x <= 195 and st.samus_y >= 210:
            for _ in range(30):
                if session.state.samus_x <= 145:
                    break
                hold(session, 1, "LEFT", "B", reason=f"{label}_lpl")
            hold(session, 3, "RIGHT", reason=f"{label}_lpt")
            for _ in range(38):
                hold(session, 1, "RIGHT", "B", "A", reason=f"{label}_lpj")
            hop_left, stuck, prev_x = 0, 0, -1
            continue
        if st.vertical_direction == 0 and 485 <= st.samus_x <= 595 and st.samus_y >= 245:
            if st.samus_x > 542:
                for _ in range(30):
                    if session.state.samus_x <= 528 or session.state.vertical_direction != 0:
                        break
                    hold(session, 1, "LEFT", reason=f"{label}_rpl")
            elif st.samus_x < 508:
                for _ in range(25):
                    if session.state.samus_x >= 522 or session.state.vertical_direction != 0:
                        break
                    hold(session, 1, "RIGHT", "B", reason=f"{label}_rpr")
            hold(session, 2, "RIGHT", reason=f"{label}_rpt")
            for f2 in range(44):
                keys = ("A",) if f2 < 18 else ("RIGHT", "B", "A")
                if hold(session, 1, *keys, reason=f"{label}_rpj").samus_x >= 645:
                    break
            hop_left, stuck, prev_x = 0, 0, -1
            continue
        stuck = stuck + 1 if (abs(st.samus_x - prev_x) <= 1 and st.samus_x < 645) else 0
        prev_x = st.samus_x
        if stuck >= 12 and st.vertical_direction == 0:
            tl = max(48, st.samus_x - 52)
            for _ in range(34):
                if session.state.samus_x <= tl:
                    break
                hold(session, 1, "LEFT", "B", reason=f"{label}_bk")
            hold(session, 3, "RIGHT", reason=f"{label}_bkt")
            for _ in range(40):
                if hold(session, 1, "RIGHT", "B", "A", reason=f"{label}_bkj").samus_x >= 645:
                    break
            hop_left, stuck, prev_x = 0, 0, -1
            continue
        if st.pose == 83 and st.samus_x < 645:
            hold(session, 2, "LEFT", "A", reason=f"{label}_wk")
            hold(session, 18, "RIGHT", "B", "A", reason=f"{label}_wkr")
            hop_left, stuck = 0, 0
            continue
        if st.vertical_direction == 0 and not st.facing_right:
            hold(session, 1, "RIGHT", reason=f"{label}_fr")
            hop_left = 0
            continue
        if st.vertical_direction == 0 and 285 <= st.samus_x <= 385 and 205 <= st.samus_y <= 232:
            if st.samus_x > 348:
                for _ in range(20):
                    if session.state.samus_x <= 325:
                        break
                    hold(session, 1, "LEFT", reason=f"{label}_sb")
                hold(session, 2, "RIGHT", reason=f"{label}_st")
            for _ in range(34):
                s2 = hold(session, 1, "RIGHT", "B", "A", reason=f"{label}_su")
                if s2.samus_x >= 390 and s2.samus_y <= 145:
                    break
            hop_left = 0
            continue
        col, foot_row = st.samus_x // 16, (st.samus_y + 22) // 16
        af = read_room_tile_type(env, min(31, foot_row), min(47, col + 1))
        aw = read_room_tile_type(env, max(0, foot_row - 1), min(47, col + 2))
        if hop_left > 0:
            hop_left -= 1
            jump = True
        elif st.vertical_direction == 0 and ((st.samus_x >= 60 and af == 0) or aw in (0x8, 0x1) or st.movement_type == 21):
            hop_left = 16 if st.samus_y <= 165 else 30
            jump = True
        else:
            jump = False
        hold(
            session, 1, "RIGHT", "B",
            *(("A",) if jump else ()), *(("X",) if (not jump and frame % 9 == 0) else ()),
            reason=f"{label}_go",
        )
    raise TimeoutError(f"{label}: Rising Tide did not settle: {session.state}")


def play_cathedral_entrance_fast(session: ControllerSession) -> SuperMetroidState:
    """Fast searched Cathedral Entrance (0xA7B3 -> 0xA788) with running 5-Missile (or 1-Super) red door.

    Follows the TAS floor-sprint + right-wall Hi-Jump climb with arm-pumping,
    then opens the red door on exact cooldown while running into the hatch
    (falling back to 1 Super cleanly when M<5).
    """
    from super_metroid.ram import read_wram_u16
    from super_metroid.routes.kpdr.rooms import ROOM_CATHEDRAL, ROOM_CATHEDRAL_ENTRANCE
    from super_metroid.routes.skills.beam import BeamSpec, play_beam, with_pumps
    from super_metroid.routes.skills.door import open_red_door_missiles
    from super_metroid.tas.breakdown import guide_from_slice

    label = "cathedral_entrance_fast"
    require_room(session, ROOM_CATHEDRAL_ENTRANCE, label)
    select_weapon(session, 0)
    guide = guide_from_slice("hijump_4010M/A7B3", step_px=40.0)
    play_beam(
        session,
        BeamSpec(
            room=ROOM_CATHEDRAL_ENTRANCE,
            guide=guide,
            chords=with_pumps((
                "-", "R", "L", "R+B", "L+B", "A", "R+A", "L+A", "R+B+A", "L+B+A",
                "U", "U+R", "R+B+X", "R+X", "X", "D",
            )),
            goal="region",
            goal_x=(658, 718),
            goal_y=(130, 148),
            goal_grounded=True,
            chunk=3,
            width=240,
            per_cell=26,
            tube=84.0,
            speed_weight=8.0,
            energy_weight=4.0,
            max_frames=340,
            smooth=True,
        ),
        label=label,
    )
    env = getattr(session, "env", None)
    use_m = session.state.missiles >= 5
    target_w = 1 if use_m else 2
    need_shots = 5 if use_m else 1
    fired = 0
    prev_ammo = session.state.missiles if use_m else session.state.super_missiles
    sel_cd = 0
    for f in range(130):
        st = session.state
        if st.room_id == ROOM_CATHEDRAL or st.door_transition:
            st_out = wait_ordinary_room(session, ROOM_CATHEDRAL, settle_frames=240, label=label)
            if st_out.selected_item != 0:
                hold(session, 1, "RIGHT", "B", "Y", reason=f"{label}_beam_reset")
            return session.state
        cur_ammo = st.missiles if use_m else st.super_missiles
        if cur_ammo < prev_ammo:
            fired += prev_ammo - cur_ammo
            prev_ammo = cur_ammo
        if st.samus_y > 165:
            break
        btns: list[str] = ["RIGHT", "B"]
        if fired < need_shots:
            if st.selected_item != target_w:
                if sel_cd == 0:
                    btns.append("SELECT")
                    sel_cd = 2
            else:
                cd = read_wram_u16(env, 0x0CCC) if env is not None else 0
                if cd == 0 and 112 <= st.samus_y <= 156 and st.facing_right and st.pose != 17:
                    btns.append("X")
        else:
            if st.selected_item != 0:
                btns.append("Y")
            elif f % 2 == 1 and st.vertical_direction == 0:
                btns.append("L")
        if sel_cd > 0:
            sel_cd -= 1
        hold(session, 1, *btns, reason=f"{label}_rd_run")
    return open_red_door_missiles(
        session,
        direction="RIGHT",
        dest_room=ROOM_CATHEDRAL,
        count=5,
        cancel_beam=True,
        label=label,
        settle_frames=240,
    )


_HIGH_CATHEDRAL_GUIDE = (
    (39, 139), (95, 125), (149, 110), (199, 139), (251, 113), (296, 81),
    (348, 99), (390, 135), (412, 189), (447, 235), (497, 212), (529, 167),
    (574, 131), (628, 145), (665, 186), (695, 236),
)


def play_cathedral_fast(session: ControllerSession) -> SuperMetroidState:
    """Fast searched Cathedral high-line crossing (0xA788 -> 0xAFA3), midair Super on green door."""
    from super_metroid.routes.controller_common import fast_select_weapon, is_morph
    from super_metroid.routes.kpdr.rooms import ROOM_CATHEDRAL, ROOM_RISING_TIDE
    from super_metroid.routes.skills.beam import BeamSpec, play_beam, with_pumps

    label = "cathedral_fast"
    require_room(session, ROOM_CATHEDRAL, label)
    if session.state.selected_item != 0:
        hold(session, 1, "RIGHT", "B", "Y", reason=f"{label}_beam")
    st0 = session.state
    from dataclasses import replace as _replace

    spec = BeamSpec(
        room=ROOM_CATHEDRAL,
        guide=((st0.samus_x, st0.samus_y),) + _HIGH_CATHEDRAL_GUIDE[1:],
        chords=with_pumps((
            "-", "R", "L", "R+B", "L+B", "A", "R+A", "L+A", "R+B+A", "L+B+A",
            "R+B+X", "R+X", "X", "D", "D+A", "R+D",
        )),
        goal="region",
        goal_x=(682, 720),
        goal_y=(170, 270),
        chunk=3,
        width=320,
        per_cell=34,
        tube=110.0,
        speed_weight=10.0,
        energy_weight=2.0,
        max_damage=45,
        max_frames=390,
        extra_frames=9,
        smooth=True,
    )
    try:
        play_beam(session, spec, label=label)
    except TimeoutError:
        play_beam(
            session,
            _replace(spec, width=380, tube=130.0, max_damage=90, max_frames=460),
            label=f"{label}_fb",
        )
    entry_s = session.state.super_missiles
    if entry_s < 1:
        raise RuntimeError(f"{label}: need >=1 Super for green exit door")
    # Select Supers while falling straight down the x~695 shaft past the y=310 right ledge,
    # then beam-search the exact midair 1-Super green door open and entry.
    sel_cd = 0
    for _ in range(36):
        st = session.state
        if st.samus_y >= 325 and st.selected_item == 2:
            break
        btns: list[str] = []
        if st.samus_x > 702:
            btns.append("LEFT")
        elif st.samus_x < 688:
            btns.append("RIGHT")
        if st.selected_item != 2:
            if sel_cd == 0:
                btns.append("SELECT")
                sel_cd = 2
        if sel_cd > 0:
            sel_cd -= 1
        hold(session, 1, *btns, reason=f"{label}_drop_sel")
    if is_morph(session.state.pose):
        hold(session, 4, "UP", reason=f"{label}_unmorph")
    if session.state.pose in (39, 40):
        hold(session, 2, "UP", reason=f"{label}_stand")
    if session.state.selected_item != 2:
        fast_select_weapon(session, 2, label=f"{label}_sel_s")
    door_tile = 0x10002 + 2 * (22 * 48 + 46)
    st = session.state
    play_beam(
        session,
        BeamSpec(
            room=ROOM_CATHEDRAL,
            guide=((st.samus_x, st.samus_y), (696, 368), (722, 395), (746, 395)),
            chords=with_pumps(("-", "R", "R+B", "R+X", "R+B+X", "X", "A", "R+A", "R+A+X", "L", "L+B", "R+B+Y", "R+Y")),
            goal="door",
            goal_x=(710, 768),
            goal_y=(340, 420),
            need=((0x09CA, 1, entry_s), (0x09CA, 1, entry_s - 1)),
            watch=((door_tile, 0x1000), (0x09CA, 1), (0x0CCE, 1)),
            reward=((door_tile, 0x1000, 8, 220.0), (door_tile, 0x1000, 0, 320.0)),
            chunk=2,
            width=200,
            per_cell=28,
            tube=85.0,
            speed_weight=8.0,
            energy_weight=2.0,
            max_damage=20,
            max_frames=120,
            extra_frames=4,
            smooth=True,
        ),
        label=f"{label}_door",
    )
    st = wait_ordinary_room(session, ROOM_RISING_TIDE, settle_frames=240, label=label)
    if st.selected_item != 0:
        fast_select_weapon(session, 0, label=f"{label}_beam_reset")
    return session.state


__all__ = [
    "play_cathedral_entrance_fast",
    "play_cathedral_fast",
    "play_cathedral_hijump_clean",
    "play_rising_tide_no_hijump",
    "play_rising_tide_to_bubble",
]
