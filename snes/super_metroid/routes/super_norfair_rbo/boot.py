"""Clean power-on boot into Super Norfair v1.1 HELL mode (Landing Site 0x91F8).

Drives the Title -> File Select -> Option Mode -> ``HEAT: HELL`` -> Start Game
sequence using read-only RAM checks (zero RAM writes, zero opposing D-pad).

RAM addresses (verified against Super Norfair v1.1):
- ``$0051`` (u8): screen brightness (``0x0F`` when menu fade-in completes).
- ``$099E`` (u8): Option Mode cursor row (``0`` = START GAME, ``1`` = HEAT).
- ``$09EC`` (u8): Super Norfair heat preset ID (``4`` = HOT, ``7`` = HELL,
  ``0`` = NO HEAT, ``1`` = VANILLA, ``2`` = WARM).
"""

from __future__ import annotations

from retro_harness.actions import buttons, idle_action
from super_metroid.ram import SuperMetroidState
from super_metroid.routes.rooms.room_ids import ROOM_LANDING_SITE
from super_metroid.routes.runtime import ControllerSession

ADDR_BRIGHTNESS = 0x0051
ADDR_OPTION_CURSOR = 0x099E
ADDR_HEAT_PRESET = 0x09EC

HEAT_PRESET_NO_HEAT = 0
HEAT_PRESET_VANILLA = 1
HEAT_PRESET_WARM = 2
HEAT_PRESET_HOT = 4
HEAT_PRESET_HELL = 7

# First controllable pose on Landing Site after emerging from the gunship:
# $0A1C transitions from 0x0000 (facing screen / ship exit) to standing once
# Samus regains control, or $0A60 (Samus movement handler) != $A337.
# We check $0A60 == 0xA337? Let's detect control cleanly via $0A42 (movement
# handler) / $0A44 (pose input handler) == 0xE913 (normal standing control).
ADDR_SAMUS_INPUT_HANDLER = 0x0A42
HANDLER_NORMAL_INPUT = 0xE695


def read_heat_preset(env) -> int:
    """Read the Super Norfair heat preset byte (``$09EC``)."""
    env.data.update_ram()
    return int(env.get_ram()[ADDR_HEAT_PRESET])


def _u16(ram, addr: int) -> int:
    return int(ram[addr]) | (int(ram[addr + 1]) << 8)


def play_boot_hell_mode(
    session: ControllerSession,
    *,
    heat_preset: int = HEAT_PRESET_HELL,
    max_frames: int = 2400,
) -> SuperMetroidState:
    """Power-on boot into Super Norfair with ``HEAT: HELL`` selected.

    Exits on the first frame Samus has live gameplay control on Landing Site
    (``0x91F8``) with ``$09EC == heat_preset`` verified.
    """
    env = session.env
    start_frame = session.frame

    def step_btn(*names: str) -> SuperMetroidState:
        act = buttons(*names) if names else idle_action()
        return session.step(act, f"boot:{'+'.join(names) or 'idle'}")

    # 1. Title screen -> File Select (game_state == 4).
    while session.state.game_state != 4:
        if session.frame - start_frame > 1000:
            raise RuntimeError("boot: timed out waiting for File Select (gs=4)")
        if session.frame >= 360 and (session.frame % 4 == 0):
            step_btn("START")
        else:
            step_btn()

    # 2. File Select (Samus A) -> Option Mode (game_state == 2).
    while session.state.game_state != 2:
        if session.frame - start_frame > 1300:
            raise RuntimeError("boot: timed out waiting for Option Mode (gs=2)")
        if session.frame % 4 == 0:
            step_btn("A")
        else:
            step_btn()

    # 3. Wait for Option Mode fade-in ($0051 == 0x0F).
    while int(env.get_ram()[ADDR_BRIGHTNESS]) != 0x0F:
        if session.frame - start_frame > 1500:
            raise RuntimeError("boot: timed out waiting for Option Mode fade-in")
        step_btn()

    # 4. Select HEAT row ($099E == 1).
    for _ in range(16):
        if int(env.get_ram()[ADDR_OPTION_CURSOR]) == 1:
            break
        step_btn("DOWN")
        step_btn()
        step_btn()
    if int(env.get_ram()[ADDR_OPTION_CURSOR]) != 1:
        raise RuntimeError(
            f"boot: failed to reach HEAT row ($099E={int(env.get_ram()[ADDR_OPTION_CURSOR])})"
        )

    # 5. Cycle HEAT preset until $09EC == heat_preset (HELL == 7).
    for _ in range(12):
        if int(env.get_ram()[ADDR_HEAT_PRESET]) == heat_preset:
            break
        step_btn("RIGHT")
        step_btn()
        step_btn()
        step_btn()
    actual_preset = int(env.get_ram()[ADDR_HEAT_PRESET])
    if actual_preset != heat_preset:
        raise RuntimeError(f"boot: HEAT preset $09EC={actual_preset}, expected {heat_preset}")

    # 6. Return cursor to START GAME ($099E == 0) and confirm.
    for _ in range(16):
        if int(env.get_ram()[ADDR_OPTION_CURSOR]) == 0:
            break
        step_btn("UP")
        step_btn()
        step_btn()
    if int(env.get_ram()[ADDR_OPTION_CURSOR]) != 0:
        raise RuntimeError(
            f"boot: failed to return to START GAME ($099E={int(env.get_ram()[ADDR_OPTION_CURSOR])})"
        )

    while session.state.game_state == 2:
        if session.frame - start_frame > 1700:
            raise RuntimeError("boot: timed out leaving Option Mode")
        step_btn("A")
        step_btn()

    # 7. Wait until Landing Site gameplay (gs=8, room=0x91F8) and Samus can move.
    # While emerging from the gunship, $0A42 != 0xE913 (or pose is 0x0000 while
    # movement is locked). Wait until $0A42 == 0xE913 or ship emergence finishes.
    while session.frame - start_frame < max_frames:
        st = step_btn()
        ram = env.get_ram()
        if (
            st.game_state == 8
            and st.room_id == ROOM_LANDING_SITE
            and _u16(ram, ADDR_SAMUS_INPUT_HANDLER) == HANDLER_NORMAL_INPUT
        ):
            if int(ram[ADDR_HEAT_PRESET]) != heat_preset:
                raise RuntimeError(
                    f"boot: HEAT preset drifted to {int(ram[ADDR_HEAT_PRESET])} on Landing Site"
                )
            return st

    raise RuntimeError(
        f"boot: timed out waiting for Landing Site control "
        f"(gs={session.state.game_state} room=0x{session.state.room_id:04X} "
        f"$0A42=0x{_u16(env.get_ram(), ADDR_SAMUS_INPUT_HANDLER):04X})"
    )
