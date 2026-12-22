"""K4 Wave Beam Room → Double Chamber pure return (rr-pd0i / rr-vqv3 stack).

Post-Wave continuous tip ends ``0xADDE`` ~(171,123) pose 137 (morph on chozo).
Human tape Phase B leave (f5720–5908 after thrash) walks LEFT to the blue
door into Double top-right ~(18,139). Re-solve geometry — do not clone thrash
RLE from f5468–5700.

Tape recon: ``docs/tasks/SM-SPEED-ICE-MOAT-HUMAN.md`` Phase B hop 8.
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
from super_metroid.routes.rooms.rooms import ROOM_DOUBLE_CHAMBER, ROOM_WAVE
from super_metroid.routes.rooms.wave.geometry import (
    WAVE_BEAM_MASK,
    WAVE_DOOR_X,
    WAVE_DOUBLE_SETTLE,
    WAVE_LEAVE_FRAMES,
    has_wave,
)
from super_metroid.routes.rooms.wave.searched import (
    MOVE,
    SHOOT_LEFT,
    block_addr,
    cap_open,
    collect_orb,
    wait_message,
)
from super_metroid.routes.skills.beam import BeamSpec, play_beam, with_pumps
from super_metroid.routes.runtime import ControllerSession
from super_metroid.routes.skills.knockback import escape_kb, is_knockback


def play_wave_to_double_chamber(session: ControllerSession) -> SuperMetroidState:
    """Wave Beam Room left blue door → ordinary Double Chamber top-right.

    Expects Wave collected (continuous tip / pure Wave successor). Unmorphs
    chozo seat, selects beam, and LEFT-run/shot into Double ``0xADAD``.
    """
    label = "wave_to_double_chamber"
    require_room(session, ROOM_WAVE, label)
    if not has_wave(session.state):
        raise RuntimeError(
            f"{label}: Wave not collected "
            f"(beams=0x{int(session.state.collected_beams):04X}; "
            f"need bit 0x{WAVE_BEAM_MASK:04X})"
        )

    unmorph(session)
    select_weapon(session, 0)
    for _ in range(40):
        state = hold(session, 1, reason=f"{label}_stand")
        if state.pose in (137, 138, 39, 40):
            hold(session, 1, "UP", reason=f"{label}_unmorph")
            continue
        if state.velocity_y == 0 and state.pose in STANDING_POSES:
            break

    for frame in range(WAVE_LEAVE_FRAMES):
        state = session.state
        if state.room_id == ROOM_DOUBLE_CHAMBER:
            break
        if state.room_id != ROOM_WAVE:
            break
        if is_knockback(state):
            escape_kb(
                session,
                label,
                "LEFT",
                stop_room_id=ROOM_DOUBLE_CHAMBER,
            )
            continue
        if state.pose in (137, 138, 39, 40):
            hold(session, 6, "UP", reason=f"{label}_unmorph")
            continue

        x = int(state.samus_x)
        # Near door: shot pulses + push through blue door.
        if x <= WAVE_DOOR_X and int(state.velocity_y) == 0:
            phase = frame % 16
            if phase < 4:
                hold(session, 1, "LEFT", "X", reason=f"{label}_door_shot")
            elif phase < 12:
                hold(session, 1, "LEFT", "B", reason=f"{label}_door_push")
            else:
                hold(session, 1, "LEFT", "B", "A", reason=f"{label}_door_spin")
            continue

        # Mid-room: run LEFT with light hop / shot cadence (chozo shelf → door).
        phase = frame % 20
        if phase < 10:
            hold(session, 1, "LEFT", "B", reason=f"{label}_run")
        elif phase < 14:
            hold(session, 1, "LEFT", "B", "A", reason=f"{label}_hop")
        elif phase < 17:
            hold(session, 1, "LEFT", "X", reason=f"{label}_shot")
        else:
            hold(session, 1, "LEFT", reason=f"{label}_walk")
    else:
        state = session.state
        raise TimeoutError(
            f"{label}: left Wave door missed; room=0x{state.room_id:04X} "
            f"pose={state.pose} xy=({state.samus_x},{state.samus_y}) "
            f"door_transition={state.door_transition}"
        )

    return wait_ordinary_room(
        session,
        ROOM_DOUBLE_CHAMBER,
        settle_frames=WAVE_DOUBLE_SETTLE,
        label=label,
    )


_EXIT = BeamSpec(
    room=ROOM_WAVE,
    guide=((172, 125), (150, 118), (127, 115), (104, 128), (86, 147), (64, 139), (39, 139), (5, 139)),
    chords=with_pumps(MOVE + SHOOT_LEFT + ("U",)), goal="door", goal_x=(0, 40), goal_y=(100, 175),
    chunk=3, width=220, per_cell=26, tube=76.0, speed_weight=8.0, max_frames=180, extra_frames=10, smooth=True,
    **cap_open(block_addr(16, 96, 16)),
)


def _u16_live(env, addr: int) -> int:
    ram = env.get_ram()
    return int(ram[addr]) | (int(ram[addr + 1]) << 8)


def _fast_wave_exit(session: ControllerSession, *, label: str) -> SuperMetroidState | None:
    """Fast pedestal run-off short-hop + Wave door shot carrying LEFT+B into Double Chamber."""
    from super_metroid.routes.skills.beam import chord

    env = getattr(session, "env", None)
    if env is None or not hasattr(env, "em"):
        return None
    a_lb = chord("L+B")
    a_lbl = chord("L+B+l")
    a_lba = chord("L+B+A")
    a_lbx = chord("L+B+X")
    snap = env.em.get_state()
    best: tuple[int, int, int, int, int] | None = None
    try:
        for j0 in (0, 3, 6, 9, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25):
            for jl in (2, 3, 4, 6):
                for sf in (0, 2, 5, 8, 12):
                    if j0 <= sf < j0 + jl:
                        continue
                    env.em.set_state(snap)
                    limit = best[0] if best is not None else 82
                    for f in range(limit):
                        vd = _u16_live(env, 0x0B36)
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
                        if _u16_live(env, 0x0998) != 8:
                            best = (f + 1, j0, jl, sf, 1)
                            break
        if best is None:
            return None
        # Fine-tune +-1 around best jump/shot and test both arm-pump parities.
        _, bj0, bjl, bsf, _ = best
        for j0 in range(max(0, bj0 - 1), bj0 + 2):
            for jl in range(max(1, bjl - 1), bjl + 2):
                for sf in range(max(0, bsf - 2), bsf + 3):
                    if j0 <= sf < j0 + jl:
                        continue
                    for parity in (0, 1):
                        env.em.set_state(snap)
                        limit = best[0]
                        for f in range(limit):
                            vd = _u16_live(env, 0x0B36)
                            if f == sf:
                                act = a_lbx
                            elif f == sf - 1:
                                act = a_lb
                            elif j0 <= f < j0 + jl:
                                act = a_lba
                            elif vd == 0 and (f & 1) == parity:
                                act = a_lbl
                            else:
                                act = a_lb
                            env.step(act)
                            if _u16_live(env, 0x0998) != 8:
                                best = (f + 1, j0, jl, sf, parity)
                                break
    finally:
        env.em.set_state(snap)
        env.data.update_ram()

    door_f, j0, jl, sf, parity = best
    for f in range(door_f + 4):
        st = session.state
        if st.room_id == ROOM_DOUBLE_CHAMBER or st.game_state != 8 or st.door_transition:
            break
        vd = int(st.vertical_direction)
        if f == sf:
            act = a_lbx
        elif f == sf - 1:
            act = a_lb
        elif j0 <= f < j0 + jl:
            act = a_lba
        elif vd == 0 and (f & 1) == parity:
            act = a_lbl
        else:
            act = a_lb
        session.step(act, reason=f"{label}_fast_exit")
    for _ in range(WAVE_DOUBLE_SETTLE):
        st = session.state
        if int(st.room_id) == ROOM_DOUBLE_CHAMBER and int(st.game_state) == 8:
            return st
        hold(session, 1, "LEFT", "B", reason=f"{label}_door_carry")
    return None


def play_wave_to_double_chamber_searched(session: ControllerSession) -> SuperMetroidState:
    """Wave Beam Room (message closed) → Double Chamber on one searched leg."""
    from dataclasses import replace

    label = "wave_to_double_chamber_searched"
    require_room(session, ROOM_WAVE, label)
    if not has_wave(session.state):
        raise RuntimeError(f"{label}: Wave not collected: {session.state}")
    if session.state.selected_item:
        hold(session, 1, "LEFT", "B", "Y", reason=f"{label}_beam")
    fast = _fast_wave_exit(session, label=label)
    if fast is not None:
        return fast
    st = session.state
    spec = replace(_EXIT, guide=((st.samus_x, st.samus_y),) + _EXIT.guide[1:])
    play_beam(session, spec, label=label)
    return wait_ordinary_room(session, ROOM_DOUBLE_CHAMBER, settle_frames=WAVE_DOUBLE_SETTLE, label=label)


def collect_wave_searched(session: ControllerSession, *, label: str) -> SuperMetroidState:
    """Fast unspin + arm-pump run + midair orb shot + pre-pickup turnaround for Wave."""
    from super_metroid.routes.skills.beam import chord

    need_y = bool(session.state.selected_item)
    need_u = int(session.state.pose) in (25, 26)
    if need_y or need_u:
        btns = ["RIGHT", "B"] + (["Y"] if need_y else []) + (["UP"] if need_u else [])
        hold(session, 1, *btns, reason=f"{label}_init")
    env = getattr(session, "env", None)
    if env is not None and hasattr(env, "em"):
        snap = env.em.get_state()
        a_rb = chord("R+B")
        a_rbl = chord("R+B+l")
        a_rba = chord("R+B+A")
        a_rbx = chord("R+B+X")
        a_rbax = chord("R+B+A+X")
        a_lb = chord("L+B")
        a_lba = chord("L+B+A")
        best: tuple[int, int, int, int] | None = None
        try:
            # Stage 1: coarse search for earliest Wave pickup across grounded and spin-entry timings.
            for js in (0, 4, 8, 12, 16, 20, 23, 24, 28):
                for jl in (6, 10, 14):
                    for sf in (max(0, js - 2), js, js + 2, js + 4):
                        env.em.set_state(snap)
                        limit = best[0] if best is not None else 76
                        for f in range(limit):
                            jmp = js <= f < js + jl
                            sht = sf <= f < sf + 2
                            if jmp and sht:
                                act = a_rbax
                            elif jmp:
                                act = a_rba
                            elif sht:
                                act = a_rbx
                            elif (f & 1) and _u16_live(env, 0x0B36) == 0:
                                act = a_rbl
                            else:
                                act = a_rb
                            env.step(act)
                            if _u16_live(env, 0x09A8) & WAVE_BEAM_MASK:
                                best = (f + 1, js, jl, sf)
                                break
            # Stage 2: refine +-1 around best grab and try reversing LEFT right before pickup
            # so Samus exits the 399f box already facing LEFT (saving ~3-5f turnaround).
            chosen: tuple[int, int, int, int, int] | None = None
            if best is not None:
                bf, bjs, bjl, bsf = best
                best_sc = (bf + 4, 1, 999)
                chosen = (bf, bjs, bjl, bsf, 999)
                for js in range(max(0, bjs - 1), bjs + 2):
                    for jl in (max(2, bjl - 2), bjl, bjl + 2):
                        for sf in (max(0, bsf - 1), bsf, bsf + 1):
                            for turn_f in (999, bf - 4, bf - 3, bf - 2):
                                env.em.set_state(snap)
                                for f in range(bf + 2):
                                    jmp = js <= f < js + jl
                                    sht = sf <= f < sf + 2
                                    if f >= turn_f and not sht:
                                        act = a_lba if jmp else a_lb
                                    elif jmp and sht:
                                        act = a_rbax
                                    elif jmp:
                                        act = a_rba
                                    elif sht:
                                        act = a_rbx
                                    elif (f & 1) and _u16_live(env, 0x0B36) == 0:
                                        act = a_rbl
                                    else:
                                        act = a_rb
                                    env.step(act)
                                    if _u16_live(env, 0x09A8) & WAVE_BEAM_MASK:
                                        face_l = 0 if int(env.get_ram()[0x0A1E]) == 4 else 1
                                        sy = _u16_live(env, 0x0AFA)
                                        sc = (f + 1 + (3 if face_l else 0) + (0 if sy >= 120 else 5), face_l, turn_f)
                                        if sc < best_sc:
                                            best_sc = sc
                                            chosen = (f + 1, js, jl, sf, turn_f)
                                        break
        finally:
            env.em.set_state(snap)
            env.data.update_ram()
        if chosen is not None:
            gf, js, jl, sf, turn_f = chosen
            for f in range(gf + 4):
                if session.state.collected_beams & WAVE_BEAM_MASK:
                    break
                jmp = js <= f < js + jl
                sht = sf <= f < sf + 2
                if f >= turn_f and not sht:
                    btns = ["LEFT", "B"] + (["A"] if jmp else [])
                else:
                    btns = ["RIGHT", "B"]
                    if jmp:
                        btns.append("A")
                    if sht:
                        btns.append("X")
                    elif not jmp and (f & 1) and session.state.vertical_direction == 0:
                        btns.append("L")
                hold(session, 1, *btns, reason=f"{label}_orb")
    if not (session.state.collected_beams & WAVE_BEAM_MASK):
        collect_orb(session, label=f"{label}_orb", beam=WAVE_BEAM_MASK)
    return wait_message(session, label=f"{label}_wave", held=("LEFT", "B"))


def play_wave_pickup_to_double_chamber(session: ControllerSession) -> SuperMetroidState:
    """Collect Wave and return west to Double Chamber in one room leg."""
    label = "wave_pickup_to_double_chamber"
    require_room(session, ROOM_WAVE, label)
    if not has_wave(session.state):
        collect_wave_searched(session, label=label)
    return play_wave_to_double_chamber_searched(session)


__all__ = [
    "play_wave_to_double_chamber",
    "play_wave_to_double_chamber_searched",
    "play_wave_pickup_to_double_chamber",
    "collect_wave_searched",
]
