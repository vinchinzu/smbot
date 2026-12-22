"""Natural Alpha Power Bomb room collection from its right-hand entry."""

from __future__ import annotations

import json
from pathlib import Path

from super_metroid.ram import SuperMetroidState, read_wram_u16
from super_metroid.routes.controller_common import ensure_beam_ready, hold, require_room, wait_until
from super_metroid.routes.rle import play_snes12_frames
from super_metroid.routes.runtime import ControllerSession
from super_metroid.routes.skills.beam import BeamSpec, play_beam


ROOM_ALPHA_PB = 0xA3AE
COLLECT_ATTEMPT_FRAMES = 2200


def play_alpha_pb_collect(
    session: ControllerSession,
    *,
    max_frames: int = COLLECT_ATTEMPT_FRAMES,
) -> SuperMetroidState:
    """Cross the room left and wait through the first-PB collection pose."""
    require_room(session, ROOM_ALPHA_PB, "alpha_pb_collect")

    # Tape-backed room body starts from this exact natural right-door seat.
    # Caterpillar itself remains reactive; the Alpha room contains a long,
    # deterministic series of shot-block jumps and the Chozo pickup pause.
    body_path = (
        Path(__file__).resolve().parents[3]
        / "tasks/warehouse_to_red_human_hops/hop_09_Alpha_Power_Bomb_Room.json"
    )
    payload = json.loads(body_path.read_text(encoding="utf-8"))
    play_snes12_frames(
        session,
        payload["frames"],
        reason="alpha_pb_human_body",
        stop_when=lambda state: state.max_power_bombs > 0,
    )
    if session.state.max_power_bombs > 0:
        return session.state

    for frame in range(max_frames):
        state = session.state
        if state.max_power_bombs > 0:
            return state
        if state.samus_x > 360:
            buttons = ["LEFT", "B"]
            if frame % 44 < 30:
                buttons.append("A")
            hold(session, 1, *buttons, reason="alpha_pb_cross_left")
        else:
            hold(session, 1, "LEFT", reason="alpha_pb_collect_plm")

    state = session.state
    raise TimeoutError(
        "alpha_pb_collect: timeout before PB capacity increased: "
        f"room=0x{state.room_id:04X} pose={state.pose} "
        f"xy=({state.samus_x},{state.samus_y}) max_pb={state.max_power_bombs}"
    )


# Jump from the right ledge, keep above the Boyons, then move into the
# Chozo's shot block. Box coordinates cover the pedestal for this item goal.
_ALPHA_PB_PICKUP = BeamSpec(
    room=ROOM_ALPHA_PB,
    guide=(
        (724, 139), (690, 139), (635, 95), (580, 80), (540, 94),
        (478, 90), (430, 125), (340, 173),
    ),
    chords=(
        "L+B", "L+B+A", "L+B+A+X", "L+B+X", "L+A", "L+X", "L", "X", "A",
        "L+B+A+D", "L+B+D", "D", "U", "L+B+l", "L+B+l+X", "L+B+A+l+X", "-",
    ),
    goal="power_bombs",
    goal_x=(315, 370),
    goal_y=(130, 188),
    chunk=3,
    width=110,
    per_cell=30,
    speed_weight=2.0,
    tube=105,
    max_frames=250,
    no_damage=True,
    smooth=True,
)
_IGT_FRAMES = 0x09DA


def play_alpha_pb_collect_search(session: ControllerSession) -> SuperMetroidState:
    """Reach the first Power Bomb pack without damage and close its message."""
    label = "alpha_pb_collect_search"
    require_room(session, ROOM_ALPHA_PB, label)
    energy = session.state.health
    if session.state.selected_item:
        hold(session, 1, "LEFT", "B", "Y", reason=f"{label}_carry_entry")
    ensure_beam_ready(session, label=label)
    play_beam(session, _ALPHA_PB_PICKUP, label=label)

    # Game state stays at 8 during the fanfare. The gameplay clock resumes
    # when the message closes. Item cancel can dismiss it without a jump.
    picked = session.frame
    igt = read_wram_u16(session.env, _IGT_FRAMES)
    for frame in range(600):
        if read_wram_u16(session.env, _IGT_FRAMES) != igt:
            break
        hold(session, 1, *(("Y",) if frame % 2 == 0 else ()), reason=f"{label}_message")
    else:
        raise TimeoutError(f"{label}: Power Bomb message did not close")
    print(f"[{label}] forced wait: message box {session.frame - picked}f", flush=True)
    leave = wait_until(
        session, lambda state: state.vertical_direction == 0 and not state.velocity_y,
        timeout=60, reason=f"{label}_land",
    )
    if leave.health < energy:
        raise RuntimeError(f"{label}: took damage while collecting the Power Bombs")
    return leave


__all__ = [
    "COLLECT_ATTEMPT_FRAMES",
    "ROOM_ALPHA_PB",
    "play_alpha_pb_collect",
    "play_alpha_pb_collect_search",
]
