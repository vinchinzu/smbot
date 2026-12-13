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
from super_metroid.routes.kpdr.rooms import ROOM_DOUBLE_CHAMBER, ROOM_WAVE
from super_metroid.routes.kpdr.wave.geometry import (
    WAVE_BEAM_MASK,
    WAVE_DOOR_X,
    WAVE_DOUBLE_SETTLE,
    WAVE_LEAVE_FRAMES,
    has_wave,
)
from super_metroid.routes.kpdr.wave.searched import (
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


def play_wave_to_double_chamber_searched(session: ControllerSession) -> SuperMetroidState:
    """Wave Beam Room (message closed) → Double Chamber on one searched leg."""
    from dataclasses import replace

    label = "wave_to_double_chamber_searched"
    require_room(session, ROOM_WAVE, label)
    if not has_wave(session.state):
        raise RuntimeError(f"{label}: Wave not collected: {session.state}")
    if session.state.selected_item:
        hold(session, 1, "LEFT", "B", "Y", reason=f"{label}_beam")
    st = session.state
    spec = replace(_EXIT, guide=((st.samus_x, st.samus_y),) + _EXIT.guide[1:])
    play_beam(session, spec, label=label)
    return wait_ordinary_room(session, ROOM_DOUBLE_CHAMBER, settle_frames=WAVE_DOUBLE_SETTLE, label=label)


def collect_wave_searched(session: ControllerSession, *, label: str) -> SuperMetroidState:
    """Fast arm-pump run + midair orb shot to collect Wave and close the pickup message."""
    from super_metroid.routes.skills.beam import chord

    if session.state.selected_item:
        hold(session, 1, "RIGHT", "B", "Y", reason=f"{label}_beam")
    env = getattr(session, "env", None)
    if env is not None and hasattr(env, "em"):
        snap = env.em.get_state()
        a_rb = chord("R+B")
        a_rbl = chord("R+B+l")
        a_rba = chord("R+B+A")
        a_rbx = chord("R+B+X")
        a_rbax = chord("R+B+A+X")
        best: tuple[int, tuple[int, int, int]] | None = None
        try:
            for js in (14, 18, 22, 24, 28):
                for jl in (8, 12, 20):
                    for sf in (20, 24, 28, 32):
                        env.em.set_state(snap)
                        limit = best[0] - 1 if best is not None else 96
                        for f in range(limit):
                            if int(env.data.memory.blocks[0x7E0000][0x09A8]) & WAVE_BEAM_MASK:
                                best = (f, (js, jl, sf))
                                break
                            jmp = js <= f < js + jl
                            sht = sf <= f < sf + 2
                            if jmp and sht:
                                act = a_rbax
                            elif jmp:
                                act = a_rba
                            elif sht:
                                act = a_rbx
                            elif f % 2 == 1 and env.data.memory.blocks[0x7E0000][0x0B36] == 0:
                                act = a_rbl
                            else:
                                act = a_rb
                            env.em.set_button_mask(act, 0)
                            env.em.step()
        finally:
            env.em.set_state(snap)
            env.data.update_ram()
        if best is not None:
            js, jl, sf = best[1]
            for f in range(best[0] + 6):
                if session.state.collected_beams & WAVE_BEAM_MASK:
                    break
                btns: list[str] = ["RIGHT", "B"]
                if js <= f < js + jl:
                    btns.append("A")
                if sf <= f < sf + 2:
                    btns.append("X")
                elif "A" not in btns and f % 2 == 1 and session.state.vertical_direction == 0:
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
