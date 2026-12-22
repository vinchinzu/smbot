"""Double Chamber crossings to the Wave Beam Room.

The legacy gate hop lives in :mod:`.double_gate`. The searched crossings
share the gate, the ledge jump to the hatch, and the five-Missile volley.
"""

from __future__ import annotations

from dataclasses import replace

from super_metroid.ram import SuperMetroidState
from super_metroid.routes.controller_common import (
    hold,
    require_room,
    select_weapon,
    unmorph,
    wait_ordinary_room,
    walljump_once,
    ensure_beam_ready,
)
from super_metroid.routes.skills.geometry import STANDING_POSES
from super_metroid.routes.rooms.rooms import ROOM_DOUBLE_CHAMBER, ROOM_WAVE
from super_metroid.routes.rooms.wave.double_gate import (
    dc_hop_to_gate_zone,
    dc_open_blue_gate,
)
from super_metroid.routes.rooms.wave.geometry import (
    DC_DOOR_X,
    DC_DOOR_Y_MAX,
    DC_EDGE_X,
    DC_LEDGE_Y_MAX,
    DC_MISSILE_X,
    DC_PAST_GATE_X,
    DC_RUNWAY_X,
    DC_WAVE_SETTLE,
    DC_WJ,
    DC_WJ_LEFT_FOLLOW,
    WAVE_BEAM_MASK,
    dc_on_missile_ledge,
    dc_on_sill,
    has_wave,
)
from super_metroid.routes.rooms.wave.searched import (
    MOVE,
    SHOOT_LEFT,
    SHOOT_RIGHT,
    block_addr,
    five_missile_door,
    one_super_door,
    select_moving,
    wait_message,
)
from super_metroid.routes.rooms.wave.wave_to_double import collect_wave_searched
from super_metroid.routes.skills.beam import BeamSpec, play_beam, play_door_leg
from super_metroid.routes.skills.knockback import escape_kb, is_knockback
from super_metroid.routes.skills.race import best_line
from super_metroid.routes.runtime import ControllerSession


def _dc_missiles_and_runway(session: ControllerSession, label: str) -> None:
    """Missile pack on ledge → free PLM pin → backup under gate for runway.

    Human recipe (rr-re9): same ledge as missiles (y≈139), **not** spike floor.
    Backup left toward gate (~x420) so the dash into the right gap is max length.

    One-knob (rr-l0u / SM-K4-TIP-WAVE): **free-then-runway** at the missile PLM
    (~x492–493). Standing collect pins Samus (vx=0); LEFT cannot free while
    seated on the pack (Spazer cont-like hard-pin; pure also stalls). RIGHT+B
    clears the pin band in ~400f (x≥510), then LEFT backup to runway works and
    the edge dash rebuilds speed (vx≈3 @ x600) for door WJ height.
    """
    unmorph(session)
    select_weapon(session, 0)
    mis0 = int(session.state.missiles)

    # Walk right on ledge to missile pack / past-gate solid.
    for _ in range(200):
        state = session.state
        if state.room_id != ROOM_DOUBLE_CHAMBER:
            return
        if state.samus_y > DC_LEDGE_Y_MAX + 20:
            hold(session, 1, "LEFT", "A", reason=f"{label}_ledge_recover")
            continue
        if state.missiles > mis0 and dc_on_missile_ledge(state):
            break
        if state.samus_x >= DC_MISSILE_X and dc_on_missile_ledge(state):
            break
        hold(session, 1, "RIGHT", reason=f"{label}_to_missiles")

    # Free PLM pin band before LEFT backup. Live cont-like (beams 0x1004):
    # standing collect freezes ~x492 for ~400f; LEFT never moves; RIGHT+B
    # clears to x≳510 around frame 409. Pure may free earlier. Require past
    # pin before runway so the edge dash rebuilds speed (vx≈3 @ x600).
    for _ in range(520):
        state = session.state
        if state.room_id != ROOM_DOUBLE_CHAMBER:
            return
        if state.samus_y > DC_LEDGE_Y_MAX + 20:
            hold(session, 1, "LEFT", "A", reason=f"{label}_plm_free_recover")
            continue
        if state.samus_x >= 510 and dc_on_missile_ledge(state):
            break
        hold(session, 1, "RIGHT", "B", reason=f"{label}_plm_free")

    # Backup LEFT on ledge only (longest runway under gate). PLM spent → LEFT ok.
    for _ in range(280):
        state = session.state
        if state.room_id != ROOM_DOUBLE_CHAMBER:
            return
        if state.samus_y > DC_LEDGE_Y_MAX + 20:
            hold(session, 1, "RIGHT", "A", reason=f"{label}_runway_recover")
            continue
        if (
            state.samus_x <= DC_RUNWAY_X
            and dc_on_missile_ledge(state)
        ):
            break
        hold(session, 1, "LEFT", reason=f"{label}_runway_back")

    # Face right and settle on ledge before dash.
    hold(session, 10, "RIGHT", reason=f"{label}_runway_face")
    hold(session, 8, reason=f"{label}_runway_settle")


def _dc_ledge_dash_and_launch(session: ControllerSession, label: str) -> None:
    """Dash missile ledge → spin-launch (~x600) → high door-column WJ → sill.

    Live pure (rr-re9): dash y≈139 to edge x600, launch peaks y≈60, wall
    contact ~(923,238), classic away WJ (LEFT×3 + LEFT+A×6) + left follow,
    RIGHT arc to sill ~(929,116). Never open-loop WJ on spike floor.
    """
    # Dash on ledge to edge (no jump — stay planted).
    for _ in range(220):
        state = session.state
        if state.room_id != ROOM_DOUBLE_CHAMBER:
            return
        if dc_on_sill(state) or (
            state.samus_x >= DC_DOOR_X and state.samus_y < DC_DOOR_Y_MAX
        ):
            return
        if state.samus_y > DC_LEDGE_Y_MAX + 20:
            hold(session, 1, "LEFT", "A", reason=f"{label}_dash_recover")
            continue
        if state.samus_x >= DC_EDGE_X and dc_on_missile_ledge(state):
            break
        hold(session, 1, "RIGHT", "B", reason=f"{label}_ledge_dash")

    # Launch toward door column; one high-contact classic WJ, then sill arc.
    did_wj = False
    left_follow = 0
    for frame in range(280):
        state = session.state
        if state.room_id != ROOM_DOUBLE_CHAMBER:
            return
        if state.room_id == ROOM_WAVE:
            return
        if dc_on_sill(state) or (
            state.samus_x >= DC_DOOR_X
            and state.samus_y < DC_DOOR_Y_MAX
            and state.velocity_y == 0
        ):
            return
        # Spike floor band — do not thrash WJ down here.
        if state.samus_y > 280 and state.velocity_y == 0:
            return
        if state.samus_y > 320:
            return

        x, y = state.samus_x, state.samus_y
        on_ledge = dc_on_missile_ledge(state)

        # Still on missile ledge short of edge: keep dash / launch.
        if on_ledge and x < DC_EDGE_X:
            hold(session, 1, "RIGHT", "B", reason=f"{label}_ledge_dash")
            continue
        if on_ledge:
            hold(session, 1, "RIGHT", "B", "A", reason=f"{label}_ledge_launch")
            continue

        # High door-column contact: classic away WJ (not floor).
        at_wall = x >= 915 and state.velocity_x == 0 and y < 280
        if at_wall and not did_wj and y <= 260:
            walljump_once(session, DC_WJ, reason=f"{label}_door_wj")
            did_wj = True
            left_follow = DC_WJ_LEFT_FOLLOW
            continue

        # Post-WJ: left spin carry (gain height left of column), then right to sill.
        if left_follow > 0:
            left_follow -= 1
            hold(session, 1, "LEFT", "B", "A", reason=f"{label}_wj_left")
            continue

        if did_wj:
            hold(session, 1, "RIGHT", "B", "A", reason=f"{label}_sill_arc")
            continue

        # Pre-WJ air: hold height while drifting right (peak ~y60 natural).
        if y <= 200:
            hold(session, 1, "RIGHT", "B", "A", reason=f"{label}_high_air")
            continue

        # Mid drop (y 200–280): still try right+height, no floor WJ spam.
        hold(session, 1, "RIGHT", "B", "A", reason=f"{label}_mid_air")


def _dc_super_door_push(session: ControllerSession, label: str) -> None:
    """At Super red door sill: Supers + RIGHT into Wave room."""
    select_weapon(session, 2)
    for frame in range(400):
        state = session.state
        if state.room_id == ROOM_WAVE:
            return
        if state.room_id != ROOM_DOUBLE_CHAMBER:
            return
        if is_knockback(state):
            escape_kb(session, label, "RIGHT", stop_room_id=ROOM_WAVE)
            continue
        if state.pose in (137, 138):
            unmorph(session)
            continue
        x, y = state.samus_x, state.samus_y
        if x < DC_DOOR_X - 40 or y > DC_DOOR_Y_MAX + 40:
            # Not on sill — stop (caller may re-approach).
            return
        if state.velocity_y == 0:
            if frame % 36 < 3:
                hold(session, 1, "RIGHT", "X", reason=f"{label}_super")
            elif frame % 36 < 12:
                hold(session, 1, reason=f"{label}_super_fuse")
            else:
                hold(session, 1, "RIGHT", "B", reason=f"{label}_door_push")
        else:
            hold(session, 1, "RIGHT", reason=f"{label}_door_air")


def _dc_to_wave_door(session: ControllerSession, label: str) -> None:
    """Past-gate missile ledge runway → high launch → door WJ → Super → Wave.

    Geometry (rr-re9):
    1. Missiles on upper ledge y≈139 (same ledge as gate exit)
    2. Backup under gate for longest runway on **that** ledge — never spike floor
    3. Dash RIGHT → spin-launch at edge ~x600 (peaks y≈60)
    4. High door-column classic WJ → sill ~(920–940, y≲180)
    5. Super red door into Wave
    """
    if session.state.room_id != ROOM_DOUBLE_CHAMBER:
        return
    if session.state.room_id == ROOM_WAVE:
        return

    # Already at door sill (e.g. post-WJ pin).
    if dc_on_sill(session.state) or (
        session.state.samus_x >= DC_DOOR_X
        and session.state.samus_y < DC_DOOR_Y_MAX
    ):
        _dc_super_door_push(session, label)
        return

    # Need upper path from past-gate / mid-room.
    if session.state.samus_x < DC_PAST_GATE_X and session.state.samus_y < 220:
        # Still left of open gate — should not happen after open phase.
        hold(session, 1, "RIGHT", reason=f"{label}_past_nudge")

    if session.state.samus_y <= DC_LEDGE_Y_MAX + 40 or session.state.samus_x < 650:
        _dc_missiles_and_runway(session, label)
        if session.state.room_id != ROOM_DOUBLE_CHAMBER:
            return
        _dc_ledge_dash_and_launch(session, label)

    # If launch + WJ landed on/near sill, push Super door.
    if (
        session.state.room_id == ROOM_DOUBLE_CHAMBER
        and session.state.samus_x >= DC_DOOR_X - 20
        and session.state.samus_y < DC_DOOR_Y_MAX
    ):
        _dc_super_door_push(session, label)
        return

    # Short sill-seek if high near door column (no spike-floor WJ).
    for frame in range(180):
        state = session.state
        if state.room_id == ROOM_WAVE:
            return
        if state.room_id != ROOM_DOUBLE_CHAMBER:
            return
        if state.samus_y > 280:
            return  # refuse spike floor
        if state.samus_x >= DC_DOOR_X - 20 and state.samus_y < DC_DOOR_Y_MAX:
            _dc_super_door_push(session, label)
            return
        if is_knockback(state):
            escape_kb(session, label, "RIGHT", stop_room_id=ROOM_WAVE)
            continue
        if state.pose in (137, 138):
            unmorph(session)
            continue
        # Stay high while seeking right wall/sill.
        if state.samus_y <= 200:
            hold(session, 1, "RIGHT", "B", "A", reason=f"{label}_sill_seek")
        else:
            hold(session, 1, "RIGHT", "A", reason=f"{label}_sill_up")


def _wave_collect_plm(session: ControllerSession, label: str) -> SuperMetroidState:
    """Wave Room left entry → chozo PLM → beam bit 0x0001."""
    require_room(session, ROOM_WAVE, label)
    if has_wave(session.state):
        return session.state

    unmorph(session)
    select_weapon(session, 0)
    for _ in range(30):
        state = hold(session, 1, reason=f"{label}_stand")
        if state.velocity_y == 0 and state.pose in STANDING_POSES:
            break
        if state.pose in (137, 138, 39, 40):
            hold(session, 1, "UP", reason=f"{label}_unmorph")

    for frame in range(500):
        state = session.state
        if has_wave(state):
            break
        if state.room_id != ROOM_WAVE:
            raise TimeoutError(
                f"{label}: left Wave Room during collect; "
                f"room=0x{state.room_id:04X} xy=({state.samus_x},{state.samus_y})"
            )
        if state.pose in (137, 138):
            hold(session, 8, "UP", reason=f"{label}_unmorph")
            continue
        if state.samus_x < 160:
            phase = frame % 20
            if phase < 8:
                hold(session, 1, "RIGHT", "B", "A", reason=f"{label}_chozo_hop")
            elif phase < 14:
                hold(session, 1, "RIGHT", "B", reason=f"{label}_chozo_run")
            else:
                hold(session, 1, "RIGHT", "X", reason=f"{label}_chozo_shot")
        else:
            if frame % 10 == 0:
                hold(session, 1, "X", reason=f"{label}_plm_shot")
            else:
                hold(session, 1, "RIGHT", reason=f"{label}_plm_walk")
    else:
        state = session.state
        raise TimeoutError(
            f"{label}: Wave PLM not collected; beams=0x{state.collected_beams:04X} "
            f"pose={state.pose} xy=({state.samus_x},{state.samus_y})"
        )

    hold(session, 80, reason=f"{label}_fanfare")
    unmorph(session)
    for _ in range(40):
        state = hold(session, 1, reason=f"{label}_post_stand")
        if state.velocity_y == 0 and state.pose in STANDING_POSES:
            break
    return session.state


def play_double_chamber_to_wave(session: ControllerSession) -> SuperMetroidState:
    """Double Chamber (post Single→Double pure) → Wave Beam PLM collect.

    Path: top-left ~(61,139) → upper hop path → blue gate → right Super door
    into Wave ``0xADDE`` → chozo collect (``WAVE_BEAM_MASK`` 0x0001).

    Caps: Morph, Bombs, Missiles, Supers, Hi-Jump, Varia, Speed.
    """
    label = "double_chamber_to_wave"
    require_room(session, ROOM_DOUBLE_CHAMBER, label)
    start = session.frame

    if has_wave(session.state) and session.state.room_id == ROOM_WAVE:
        return session.state

    if session.state.room_id == ROOM_DOUBLE_CHAMBER:
        dc_hop_to_gate_zone(session, label)

    if (
        session.state.room_id == ROOM_DOUBLE_CHAMBER
        and session.state.samus_x < DC_PAST_GATE_X
    ):
        dc_open_blue_gate(session, label)

    if session.state.room_id == ROOM_DOUBLE_CHAMBER:
        _dc_to_wave_door(session, label)

    if session.state.room_id != ROOM_WAVE:
        state = session.state
        raise TimeoutError(
            f"{label}: Wave door missed; room=0x{state.room_id:04X} "
            f"pose={state.pose} xy=({state.samus_x},{state.samus_y}) "
            f"door_transition={state.door_transition} "
            f"missiles={state.missiles} supers={state.super_missiles} "
            f"selected={state.selected_item} "
            f"beams=0x{state.collected_beams:04X} "
            f"frames={session.frame - start}"
        )

    wait_ordinary_room(
        session, ROOM_WAVE, settle_frames=DC_WAVE_SETTLE, label=label
    )
    state = _wave_collect_plm(session, label)

    if not has_wave(state):
        raise TimeoutError(
            f"{label}: finished without Wave bit; "
            f"beams=0x{state.collected_beams:04X} room=0x{state.room_id:04X} "
            f"xy=({state.samus_x},{state.samus_y}) "
            f"frames={session.frame - start}"
        )
    return state


# V11 searched line (TAS #4010M): cross the Kamers shooting the gate switch, run
# through the missile pack so the box keeps the run speed, one jump and wall kick
# to the door sill, five Missiles. A Super is 38f faster there but would leave the
# route one Super short of the old tape from here on.
_GATE_BLOCKS = tuple(block_addr(416, y, 64) for y in (96, 112, 128, 144))
# A shot in flight at switch height scores until the gate answers it, 30f later.
_SWITCH_SHOT = ((0x0B78, 16, 5, 70.0), (0x0B64, 64, 4, 20.0), (0x0B64, 64, 5, 40.0), (0x0B64, 64, 6, 60.0))
_DC_APPROACH = BeamSpec(
    room=ROOM_DOUBLE_CHAMBER,
    guide=((39, 139), (85, 118), (130, 112), (175, 116), (220, 112), (260, 110)),
    chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "R+B/R+B+l", "L+A+B", "R+A+B"),
    goal="region", goal_x=(240, 285), goal_y=(75, 118), goal_grounded=False,
    chunk=3, width=300, per_cell=32, tube=96.0, speed_weight=7.0, energy_weight=3.0, max_damage=35,
    max_frames=160, extra_frames=9, smooth=True,
)
_DC_GATE_PASS = BeamSpec(
    room=ROOM_DOUBLE_CHAMBER,
    guide=((260, 110), (305, 108), (350, 112), (388, 115), (420, 122), (455, 139)),
    chords=MOVE + ("R+B/R+B+l", "R+r+X", "R+A+r+X", "R+B+r+X", "U+X", "X+r", "R+X"),
    goal="region", goal_x=(430, 472), goal_y=(105, 145), goal_grounded=False,
    chunk=3, width=440, per_cell=42, tube=125.0, speed_weight=4.0, energy_weight=2.0, max_damage=55,
    max_frames=260, extra_frames=12, smooth=True,
    reward=tuple((block, 4096, 0, 90.0) for block in _GATE_BLOCKS) + _SWITCH_SHOT,
    watch=((0x0CCE, 1), (0x0B78, 8), (_GATE_BLOCKS[3], 4096), (_GATE_BLOCKS[1], 4096)),
)
_DC_GATE = BeamSpec(
    room=ROOM_DOUBLE_CHAMBER,
    guide=((39, 139), (75, 118), (110, 108), (150, 118), (190, 112), (230, 112), (270, 118), (305, 105), (345, 112),
           (378, 122), (400, 135), (425, 145), (455, 139)),
    chords=MOVE + ("R+B/R+B+l", "R+r+X", "R+A+r+X", "R+B+r+X", "U+X", "X+r", "R+X"),
    goal="region", goal_x=(430, 472), goal_y=(105, 145), goal_grounded=False,
    chunk=3, width=420, per_cell=38, tube=96.0, speed_weight=7.0, energy_weight=3.0, max_damage=45,
    max_frames=460, extra_frames=12, smooth=True,
    reward=tuple((block, 4096, 0, 90.0) for block in _GATE_BLOCKS) + _SWITCH_SHOT,
    watch=((0x0CCE, 1), (0x0B78, 8), (_GATE_BLOCKS[3], 4096), (_GATE_BLOCKS[1], 4096)),
)
_DC_SILL = BeamSpec(
    room=ROOM_DOUBLE_CHAMBER,
    guide=((455, 139), (492, 95), (545, 139), (595, 139), (622, 122), (646, 82), (688, 62), (738, 76), (790, 106), (830, 142),
           (870, 190), (905, 232), (920, 218), (905, 185), (905, 150), (930, 139), (960, 139)),
    chords=("-", "L", "R", "A", "L+A", "R+A", "L+B", "R+B", "R+B/R+B+l", "L+A+B", "R+A+B"),
    goal="region", goal_x=(912, 975), goal_y=(110, 145), goal_grounded=True,
    chunk=3, width=420, per_cell=38, tube=115.0, speed_weight=7.0, energy_weight=3.0, max_damage=45,
    max_frames=320, extra_frames=12, smooth=True,
)
_DC_DOOR = dict(
    room=ROOM_DOUBLE_CHAMBER, guide=((915, 139), (950, 139), (990, 139), (1012, 139)), chords=MOVE + SHOOT_RIGHT,
    goal="door", goal_x=(980, 1030), goal_y=(100, 175), chunk=3, width=220, per_cell=30, tube=78.0, speed_weight=6.0,
    max_frames=210, extra_frames=12, smooth=True,
)
_DC_RED_CAP = block_addr(992, 96, 64)
_MISSILE_CAPACITY = 0x09C8


def _enter_wave_on_missiles(session: ControllerSession, label: str) -> SuperMetroidState:
    select_moving(session, 1, ("RIGHT", "B"), label=label)
    st = session.state
    door = BeamSpec(
        **{**_DC_DOOR, "guide": ((st.samus_x, st.samus_y), (955, 139), (990, 139), (1012, 139))},
        **five_missile_door(_DC_RED_CAP, session.state.missiles),
    )
    play_beam(session, door, label=f"{label}_door")
    return wait_ordinary_room(session, ROOM_WAVE, settle_frames=DC_WAVE_SETTLE, label=label)


def _enter_wave_on_super(session: ControllerSession, label: str) -> SuperMetroidState:
    """Grounded Super shot + beam cancel + dash-carry into Wave Room (hits 693f WR tie on R104)."""
    env = getattr(session, "env", None)
    if env is not None and hasattr(env, "em") and session.state.super_missiles >= 1:
        from super_metroid.routes.skills.race import RecordingRolloutSession

        snap = env.em.get_state()
        best: tuple[int, list] | None = None
        try:
            for wait_f in range(0, 15):
                env.em.set_state(snap)
                env.data.update_ram()
                s = RecordingRolloutSession(env)
                s0 = s.state.super_missiles
                if s.state.selected_item != 2:
                    select_moving(s, 2, ("RIGHT", "B"), label=f"{label}_sel")
                for _ in range(6):
                    if s.state.facing_right and s.state.pose in (1, 9, 11, 17):
                        break
                    hold(s, 1, "RIGHT", reason=f"{label}_face")
                for k in range(10):
                    if s.state.super_missiles < s0:
                        break
                    hold(s, 1, "RIGHT", *(("X",) if k % 2 == 0 else ()), reason=f"{label}_fire")
                if s.state.super_missiles >= s0:
                    continue
                if wait_f > 0:
                    hold(s, 1, "Y", reason=f"{label}_cancel")
                    if wait_f > 1:
                        hold(s, wait_f - 1, reason=f"{label}_wait")
                else:
                    hold(s, 1, "RIGHT", "B", "Y", reason=f"{label}_cancel")
                for _ in range(60):
                    st = s.state
                    if st.room_id == ROOM_WAVE or st.game_state != 8 or st.door_transition:
                        break
                    btns = ["RIGHT", "B"] + (["L"] if st.pose in (9, 11) else [])
                    hold(s, 1, *btns, reason=f"{label}_dash")
                for _ in range(DC_WAVE_SETTLE):
                    st = hold(s, 1, "RIGHT", "B", reason=f"{label}_carry")
                    if st.room_id == ROOM_WAVE and st.game_state == 8 and not st.door_transition:
                        break
                st = s.state
                if (
                    st.room_id == ROOM_WAVE
                    and st.game_state == 8
                    and not st.door_transition
                    and st.vertical_direction == 0
                    and st.selected_item == 0
                    and (st.velocity_x + st.momentum_x) >= 2
                ):
                    if best is None or s.frame < best[0]:
                        best = (s.frame, list(s.actions))
        finally:
            env.em.set_state(snap)
            env.data.update_ram()
        if best is not None:
            for act in best[1]:
                session.step(act, f"{label}_door_super_carry")
            return session.state

    select_moving(session, 2, ("RIGHT", "B"), label=label)
    st = session.state
    door = BeamSpec(
        **{**_DC_DOOR, "guide": ((st.samus_x, st.samus_y), (955, 139), (990, 139), (1012, 139))},
        **one_super_door(_DC_RED_CAP, session.state.super_missiles),
    )
    return play_door_leg(session, (door,), ROOM_WAVE, label=f"{label}_door_super", keep=6, settle_frames=DC_WAVE_SETTLE)


def play_double_chamber_to_wave_skip_pack(session: ControllerSession) -> SuperMetroidState:
    """Cross Double Chamber without taking its pack; open Wave with 1 Super when M<5 or (S>=6 and M<9)."""
    label = "double_chamber_to_wave_skip_pack"
    require_room(session, ROOM_DOUBLE_CHAMBER, label)
    entry = session.state
    use_super = entry.missiles < 5 or (entry.super_missiles >= 6 and entry.missiles < 9)
    if use_super and entry.super_missiles < 1:
        raise RuntimeError(f"{label}: need five Missiles or one Super for the Wave hatch: {entry}")

    ensure_beam_ready(session, label=label)
    def _split_gate(rollout) -> None:
        st0 = rollout.state
        app_spec = replace(_DC_APPROACH, guide=((st0.samus_x, st0.samus_y),) + _DC_APPROACH.guide[1:])
        play_beam(rollout, app_spec, label=f"{label}_approach")
        st_a = rollout.state
        pass_spec = replace(_DC_GATE_PASS, guide=((st_a.samus_x, st_a.samus_y),) + _DC_GATE_PASS.guide[1:])
        play_beam(rollout, pass_spec, label=f"{label}_gate")

    def _direct_gate(rollout) -> None:
        st0 = rollout.state
        direct_spec = replace(_DC_GATE, guide=((st0.samus_x, st0.samus_y),) + _DC_GATE.guide[1:])
        play_beam(rollout, direct_spec, label=f"{label}_gate_direct")

    try:
        best_line(
            session,
            {"split_gate": _split_gate, "direct_gate": _direct_gate},
            label=f"{label}_gate_race",
        )
    except TimeoutError:
        dc_hop_to_gate_zone(session, label)
        dc_open_blue_gate(session, label)
    state = session.state
    # Hop over the pack and carry full speed directly into the wall-kick to the Wave sill.
    capacity = ((_MISSILE_CAPACITY, 1, entry.max_missiles),)
    sill = replace(
        _DC_SILL,
        guide=((state.samus_x, state.samus_y),) + _DC_SILL.guide[1:],
        need=capacity, goal_words=capacity,
    )
    env = getattr(session, "env", None)
    if use_super and env is not None and hasattr(env, "em"):
        from super_metroid.routes.skills.race import RecordingRolloutSession

        snap_sill = env.em.get_state()
        try:
            cap = RecordingRolloutSession(env)
            try:
                play_beam(cap, sill, label=f"{label}_sill")
            except TimeoutError:
                play_beam(
                    cap,
                    replace(sill, width=520, per_cell=48, tube=150.0, speed_weight=2.0, max_damage=70, max_frames=420),
                    label=f"{label}_sill_retry",
                )
            sill_acts = [a.copy() for a in cap.actions]
            # Pre-select Supers on two separated airborne frames near the end of the sill climb (0f cost).
            if len(sill_acts) >= 20:
                sill_acts[-16][2] = 1
                sill_acts[-14][2] = 1
        finally:
            env.em.set_state(snap_sill)
            env.data.update_ram()
        for act in sill_acts:
            session.step(act, f"{label}_sill")
    else:
        try:
            play_beam(session, sill, label=f"{label}_sill")
        except TimeoutError:
            play_beam(
                session,
                replace(sill, width=520, per_cell=48, tube=150.0, speed_weight=2.0, max_damage=70, max_frames=420),
                label=f"{label}_sill_retry",
            )
    if use_super:
        state = _enter_wave_on_super(session, label)
        if state.max_missiles != entry.max_missiles or state.super_missiles != entry.super_missiles - 1:
            raise RuntimeError(f"{label}: expected unchanged capacity and one Super spent: {state}")
    else:
        state = _enter_wave_on_missiles(session, label)
        if state.max_missiles != entry.max_missiles or state.missiles != entry.missiles - 5:
            raise RuntimeError(f"{label}: expected unchanged capacity and five Missiles spent: {state}")
    return state


def play_double_chamber_to_wave_searched(session: ControllerSession) -> SuperMetroidState:
    """Double Chamber top-left → Wave Beam collected, message box closed."""
    label = "double_chamber_to_wave_searched"
    require_room(session, ROOM_DOUBLE_CHAMBER, label)
    ensure_beam_ready(session, label=label)
    capacity = session.state.max_missiles
    try:
        play_beam(session, _DC_GATE, label=f"{label}_gate")
    except TimeoutError:
        dc_hop_to_gate_zone(session, label)
        dc_open_blue_gate(session, label)
    for _ in range(90):
        if session.state.max_missiles > capacity:
            break
        hold(session, 1, "RIGHT", "B", reason=f"{label}_pack")
    else:
        raise TimeoutError(f"{label}: ran past the missile pack: {session.state}")
    wait_message(session, label=f"{label}_pack", held=("RIGHT", "B"))
    play_beam(session, _DC_SILL, label=f"{label}_sill")
    _enter_wave_on_missiles(session, label)
    return collect_wave_searched(session, label=label)


__all__ = [
    "play_double_chamber_to_wave",
    "play_double_chamber_to_wave_searched",
    "play_double_chamber_to_wave_skip_pack",
    "WAVE_BEAM_MASK",
]
