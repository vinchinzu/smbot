"""Insane+ Map Rando major-glitch skill primitives and room solvers.

Clean, read-only-RAM execution primitives and room solvers for Map Randomizer
Insane+ major-glitch strats (strictly non-overlapping with Hard glitch solvers
in :mod:`super_metroid.maprando.hard_glitch_solvers`):

- **X-Ray Climb** (``canXRayClimb``): Door-stuck setup via stationary spinjump
  walljump-check + sustained multi-screen vertical X-Ray turnaround climb
  through solid walls (e.g. Below Spazer -> Etecoon Energy Tank Room).
- **Grapple Teleport** (``canGrappleTeleport``, ``canGrappleBombHang``):
  Power-Bomb / Bomb Glitched Grapple Hang carried across a door transition to
  teleport hundreds of pixels across the destination room (Halfie Climb -> Acid
  Statue Room).
- **Grapple Floor Clip** (``canGrappleClip``): Overhead grapple cable extension
  + Bomb detonation clipping Samus straight down through a solid floor (Red
  Brinstar Fireflea Room).
- **Grapple Jump** (``canGrappleJump``): Suitless upward grapple release
  entering ``$0A58 == 0x946E`` + chained mid-air morph/unmorph crouch-jumps to
  scale vertical underwater shafts without Gravity or Space Jump (Mt. Everest).
- **Bomb-into-Crystal Flash Clip** (``canBombIntoCrystalFlashClip``):
  Double-bomb mid-air Crystal Flash in a 3-tile-high tunnel + Grapple mash
  crumble pop onto the upper hallway (Botwoon Hallway).
- **Crystal Spark** (``canCrystalSpark``): Shinespark charge -> spinjump
  mid-air morph floating Power Bomb -> shinespark-windup Crystal Flash granting
  permanent Blue Suit (``$0B3F == 4``) -> zero-runway shinespark (Landing Site).
- **Super Sink** (``canSuperSink``): 360-degree grapple pump + downward release
  exceeding the fall-speed cap -> mid-air Spring Ball morph + frame-timed Pause
  unequip -> uncapped ``vy >= 16..32`` clipping straight through 10+ solid rock
  tiles underwater (Mt. Everest).
- **Heated Crystal Flash** (``canHeatedCrystalFlash``): Suitless Power Bomb lay
  above 50 HP in a heated room so heat drains HP <= 50 before the Crystal Flash
  check frame, refilling to full energy in live heat (Lower Norfair Farming Room).

Strict invariants:
- ZERO RAM writes anywhere in this module.
- ZERO opposing D-pad frames (no ``UP+DOWN`` or ``LEFT+RIGHT``).
- Bit-exact rollback on miss via ``env.em.get_state()`` / ``set_state()`` (only
  outside ``LiveGuardEnv``).
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
import time
from typing import Any

import numpy as np

from retro_harness.actions import buttons, idle_action
from super_metroid import ram
from super_metroid.maprando import hard_climb_solvers as hcs
from super_metroid.maprando import hard_glitch_solvers as hgs
from super_metroid.maprando import skills
from super_metroid.maprando.live import is_live_guarded_env

# ---------------------------------------------------------------------------
# Room IDs & Read-Only WRAM Offsets (verified live on NTSC Super Metroid)
# ---------------------------------------------------------------------------

ROOM_LANDING_SITE = 0x91F8
ROOM_ETECOON_ETANK = 0xA011
ROOM_RED_BRINSTAR_FIREFLEA = 0xA293
ROOM_BELOW_SPAZER = 0xA408
ROOM_ACID_STATUE = 0xB1E5
ROOM_LN_FARMING = 0xB37A
ROOM_MT_EVEREST = 0xD0B9
ROOM_BOTWOON_HALLWAY = 0xD617
ROOM_HALFIE_CLIMB = 0xD913

_ADDR_SAMUS_MOVEMENT_HANDLER = 0x0A58  # 0xA337 normal; 0x946E Grapple Jump active
_ADDR_XRAY_TIME_FROZEN = 0x0A78        # u16 non-zero while X-Ray freezes gameplay
_ADDR_SAMUS_Y_RADIUS = 0x0B00          # u16: 21 standing, 16 crouching, 7 morphed
_ADDR_VEL_Y = 0x0B2E                   # u16 vertical speed integer (px/f)
_ADDR_VERT_DIR = 0x0B36                # u16: 0 ground, 1 rising, 2 falling
_ADDR_SPEED_ECHOES = 0x0B3E            # high byte ($0B3F) == 4 when Blue Suit active
_ADDR_PB_X = 0x0CE2                    # u16 active Power Bomb X
_ADDR_PB_Y = 0x0CE4                    # u16 active Power Bomb Y
_ADDR_PB_RADIUS = 0x0CEC               # u16 PB blast radius (0x0000 at CF check)
_ADDR_BOMB_COUNT = 0x0CD2              # u16 active regular bombs
_ADDR_GRAPPLE_ANGLE = 0x0CFA           # u16 swing angle (0x0000 up, 0x8000 down)
_ADDR_GRAPPLE_LEN = 0x0CFE             # u16 grapple cable length
_ADDR_GRAPPLE_TIP_X = 0x0D08           # u16 grapple tip X
_ADDR_GRAPPLE_TIP_Y = 0x0D0C           # u16 grapple tip Y
_ADDR_GRAPPLE_FUNC = 0x0D32            # 0xC4F0 idle, 0xC703 ext, 0xC79D swing, 0xC814 hang, 0xC856 retract

_GRAPPLE_IDLE = 0xC4F0
_GRAPPLE_EXTENDING = 0xC703
_GRAPPLE_SWINGING = 0xC79D
_GRAPPLE_HANGING = 0xC814
_GRAPPLE_RETRACTING = 0xC856
_GRAPPLE_LATCHED_FUNCS: frozenset[int] = frozenset({_GRAPPLE_SWINGING, _GRAPPLE_HANGING})

_GRAPPLE_JUMP_HANDLER = 0x946E
_NORMAL_MOVEMENT_HANDLER = 0xA337

_MORPH_SETTLED_POSES: frozenset[int] = frozenset({
    0x1D, 0x1E, 0x31, 0x32, 0x41, 0x79, 0x7A, 0x7B, 0x7C, 0x7D, 0x7E,
})
_MORPH_ALL_POSES: frozenset[int] = _MORPH_SETTLED_POSES | frozenset({0x37, 0x38, 0x3D, 0x3E, 0x7F, 0x80})
_STAND_REST_POSES: frozenset[int] = frozenset({0x01, 0x02})
_CROUCH_REST_POSES: frozenset[int] = frozenset({0x27, 0x28, 0x35, 0x36})
_CF_ACTIVE_POSES: frozenset[int] = frozenset({0xD3, 0xD4})
_TURN_AIR_POSES: frozenset[int] = frozenset({0x87, 0x88})
_GRAPPLE_SWING_POSES: frozenset[int] = frozenset({0xB2, 0xB3, 0xB9})

INSANE_GLITCH_ROOMS: frozenset[int] = frozenset({
    ROOM_LANDING_SITE,
    ROOM_ETECOON_ETANK,
    ROOM_RED_BRINSTAR_FIREFLEA,
    ROOM_BELOW_SPAZER,
    ROOM_LN_FARMING,
    ROOM_MT_EVEREST,
    ROOM_BOTWOON_HALLWAY,
    ROOM_HALFIE_CLIMB,
})

INSANE_GLITCH_STRAT_KEYWORDS: tuple[str, ...] = (
    "x-ray climb",
    "xray climb",
    "grapple teleport",
    "grapple clip",
    "grapple jump",
    "grapple bomb hang",
    "bomb into crystal flash",
    "crystal spark",
    "super sink",
    "heated crystal flash",
)


# ---------------------------------------------------------------------------
# Internal Clean Session & Read-Only WRAM Helpers (0 RAM writes)
# ---------------------------------------------------------------------------


def _deadline_exceeded(deadline: float | None) -> bool:
    return deadline is not None and time.monotonic() >= float(deadline)


def _sync(session: Any) -> ram.SuperMetroidState:
    if hasattr(session, "sync_state"):
        return session.sync_state()
    env = getattr(session, "env", None)
    if env is not None:
        session.state = ram.parse_env_state(env, frame=int(getattr(session, "frame", 0)))
    return session.state


def _u16(session: Any, addr: int, default: int = 0) -> int:
    env = getattr(session, "env", None)
    if env is None:
        return default
    return int(ram.read_wram_u16(env, addr))


def _u8(session: Any, addr: int, default: int = 0) -> int:
    env = getattr(session, "env", None)
    if env is None:
        return default
    return int(ram.read_wram_u8(env, addr))


def _step(session: Any, *names: str, reason: str = "insane_glitch") -> ram.SuperMetroidState:
    act = buttons(*names) if names else idle_action()
    return session.step(act, reason)


def _step_n(
    session: Any,
    count: int,
    *names: str,
    stop: Callable[[], bool] | None = None,
    reason: str = "insane_glitch",
) -> int:
    used = 0
    for _ in range(max(0, int(count))):
        if stop is not None and stop():
            break
        _step(session, *names, reason=reason)
        used += 1
    return used


def _select_item(session: Any, target: int, max_taps: int = 30) -> tuple[bool, int]:
    """Cycle HUD item cleanly via SELECT until ``$09D2 == target``."""
    frames = 0
    for _ in range(max_taps):
        if _u16(session, ram.ADDR_SELECTED_ITEM) == target:
            return True, frames
        _step(session, "SELECT", reason="ig_select")
        _step(session, reason="ig_select_gap")
        frames += 2
    return _u16(session, ram.ADDR_SELECTED_ITEM) == target, frames


def _morph_on_ground(session: Any, max_frames: int = 32) -> tuple[bool, int]:
    """Morph cleanly from standing/crouching on solid ground."""
    frames = 0
    if int(session.state.pose) in _MORPH_SETTLED_POSES:
        return True, 0
    frames += _step_n(
        session,
        10,
        "DOWN",
        stop=lambda: int(session.state.pose) in (0x27, 0x28),
        reason="ig_crouch",
    )
    frames += _step_n(session, 2, reason="ig_morph_gap")
    frames += _step_n(
        session,
        max(14, max_frames - frames),
        "DOWN",
        stop=lambda: int(session.state.pose) in _MORPH_SETTLED_POSES,
        reason="ig_morph",
    )
    _step(session, reason="ig_morph_settle")
    frames += 1
    return int(session.state.pose) in _MORPH_SETTLED_POSES, frames


def _unmorph_to_standing(session: Any, max_frames: int = 30) -> tuple[bool, int]:
    """Unmorph cleanly from Morph Ball to standing."""
    frames = 0
    if int(session.state.pose) in _STAND_REST_POSES:
        return True, 0
    frames += _step_n(
        session,
        10,
        "UP",
        stop=lambda: int(session.state.pose) in (0x27, 0x28, 0x01, 0x02),
        reason="ig_unmorph_1",
    )
    frames += _step_n(session, 2, reason="ig_unmorph_gap")
    frames += _step_n(
        session,
        max(12, max_frames - frames),
        "UP",
        stop=lambda: int(session.state.pose) in _STAND_REST_POSES,
        reason="ig_unmorph_2",
    )
    return int(session.state.pose) in _STAND_REST_POSES, frames


def _morph_midair(session: Any, max_frames: int = 20) -> tuple[bool, int]:
    """Mid-air morph: tap DOWN, idle 1f, then hold DOWN until settled morph pose."""
    frames = 0
    _step(session, "DOWN", reason="ig_air_morph_tap")
    _step(session, reason="ig_air_morph_gap")
    frames += 2
    frames += _step_n(
        session,
        max_frames,
        "DOWN",
        stop=lambda: int(session.state.pose) in _MORPH_SETTLED_POSES,
        reason="ig_air_morph_hold",
    )
    return int(session.state.pose) in _MORPH_SETTLED_POSES, frames


def _open_door_cap_dir(session: Any, direction: str, cap_col: int, cap_row: int, max_shots: int = 24) -> tuple[bool, int]:
    """Face ``direction`` (``LEFT`` or ``RIGHT``) and shoot open a blue door cap."""
    frames = 0
    ok_b, fb = _select_item(session, skills.WEAPON_BEAM)
    frames += fb
    if not ok_b:
        return False, frames
    frames += _step_n(session, 8, direction, reason="ig_face_door")
    env = session.env
    for _ in range(max_shots):
        cd = ram.read_room_clipdata(env)
        if 0 <= cap_row < cd.height and 0 <= cap_col < cd.width and int(cd.clip[cap_row, cap_col]) == 0:
            return True, frames
        _step(session, direction, "X", reason="ig_shoot_door")
        _step(session, direction, reason="ig_shoot_door_gap")
        frames += 2
    cd = ram.read_room_clipdata(env)
    opened = 0 <= cap_row < cd.height and 0 <= cap_col < cd.width and int(cd.clip[cap_row, cap_col]) == 0
    return opened, frames


def _wait_door_transition(session: Any, *hold_names: str, max_frames: int = 220) -> tuple[bool, int]:
    """Step through an active door transition until ordinary gameplay resumes."""
    frames = 0
    saw_trans = int(session.state.game_state) != ram.GS_ORDINARY
    for _ in range(max_frames):
        _step(session, *hold_names, reason="ig_door_wait")
        frames += 1
        gs = _u16(session, ram.ADDR_GAME_STATE)
        dt = _u16(session, ram.ADDR_DOOR_TRANSITION)
        if gs != ram.GS_ORDINARY:
            saw_trans = True
        if saw_trans and gs == ram.GS_ORDINARY and dt == 0:
            return True, frames
    return False, frames


def _snapshot(session: Any) -> tuple[bytes | None, int]:
    env = getattr(session, "env", None)
    frame0 = int(getattr(session, "frame", 0))
    if env is None or is_live_guarded_env(env) or not hasattr(env, "em"):
        return None, frame0
    return env.em.get_state(), frame0


def _restore(session: Any, snap: bytes | None, frame0: int) -> None:
    if snap is None:
        return
    env = getattr(session, "env", None)
    if env is not None and hasattr(env, "em"):
        env.em.set_state(snap)
    rec = getattr(session, "frames", None)
    if isinstance(rec, list) and len(rec) > frame0:
        del rec[frame0:]
    if hasattr(session, "frame"):
        session.frame = frame0
    _sync(session)


def _signed_angle_delta(ang: int, prev_ang: int) -> int:
    return (ang - prev_ang + 0x8000) % 0x10000 - 0x8000


def is_blue_suit_active(session: Any) -> bool:
    """Return True if permanent Blue Suit (``$0B3F == 4``) is active."""
    return _u8(session, _ADDR_SPEED_ECHOES + 1) == 4


def is_grapple_jump_active(session: Any) -> bool:
    """Return True if Grapple Jump movement handler (``$0A58 == 0x946E``) is active."""
    return _u16(session, _ADDR_SAMUS_MOVEMENT_HANDLER) == _GRAPPLE_JUMP_HANDLER


def is_grapple_latched(session: Any) -> bool:
    """Return True if Grapple Beam is actively latched (swinging or hanging)."""
    return _u16(session, _ADDR_GRAPPLE_FUNC) in _GRAPPLE_LATCHED_FUNCS


# ---------------------------------------------------------------------------
# Skill 1: X-Ray Climb (`canXRayClimb`)
# ---------------------------------------------------------------------------


def xray_climb_wall(
    session: Any,
    *,
    target_y_max: int,
    hold_b_frames: int = 10,
    exit_dir: str | None = "RIGHT",
    max_cycles: int = 75,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Climb vertically through a solid wall from a grounded wall-stuck state.

    Each cycle:
    1. Crouch (``DOWN`` until ``y_radius <= 16``).
    2. Open X-Ray Scope (hold ``B`` until ``$0A78 != 0``, plus ``hold_b_frames``).
    3. Release ``B`` with a **single-frame** turnaround tap (opposite direction)
       and idle until ``$0A78 == 0`` — forcing Samus upward by 5 px without
       stepping horizontally out of the wall.
    4. Optionally jump/walk out horizontally in ``exit_dir`` once ``y <= target_y_max``.
    """
    if _deadline_exceeded(deadline):
        return False, 0, "deadline"
    if not bool(session.state.xray):
        return False, 0, "no_xray"

    frames = 0
    ok_w, fw = _select_item(session, skills.WEAPON_XRAY)
    frames += fw
    if not ok_w:
        return False, frames, "xray_select_failed"

    y0 = int(session.state.samus_y)
    # Initial crouch without moving horizontally out of the wall.
    frames += _step_n(
        session,
        8,
        "DOWN",
        stop=lambda: _u16(session, _ADDR_SAMUS_Y_RADIUS) <= 16,
        reason="ig_xray_climb_init_crouch",
    )

    cycles_done = 0
    for _ in range(max_cycles):
        if _deadline_exceeded(deadline):
            return False, frames, "deadline"
        if int(session.state.samus_y) <= target_y_max:
            break

        # Open X-Ray Scope.
        opened = False
        for _ in range(16):
            _step(session, "B", reason="ig_xray_open")
            frames += 1
            if _u16(session, _ADDR_XRAY_TIME_FROZEN) != 0:
                opened = True
                break
        if not opened:
            return False, frames, f"xray_climb_open_failed:y={session.state.samus_y}:vd={_u16(session, _ADDR_VERT_DIR)}"

        frames += _step_n(session, hold_b_frames, "B", reason="ig_xray_hold")

        # Single-frame turnaround on release keeps Samus embedded in the wall!
        opp = "RIGHT" if int(session.state.facing) == ram.FACING_LEFT else "LEFT"
        _step(session, opp, reason="ig_xray_turn_1f")
        frames += 1
        frames += _step_n(
            session,
            25,
            stop=lambda: _u16(session, _ADDR_XRAY_TIME_FROZEN) == 0,
            reason="ig_xray_close",
        )
        cycles_done += 1

        if int(session.state.samus_y) <= target_y_max:
            break

        # Re-crouch right at the new higher Y.
        frames += _step_n(
            session,
            6,
            "DOWN",
            stop=lambda: _u16(session, _ADDR_SAMUS_Y_RADIUS) <= 16,
            reason="ig_xray_recrouch",
        )

    reached = int(session.state.samus_y) <= target_y_max
    if reached and exit_dir in ("LEFT", "RIGHT"):
        _step(session, "A", exit_dir, reason="ig_xray_exit_jump")
        frames += 1
        frames += _step_n(session, 15, "A", exit_dir, reason="ig_xray_exit_air")
        frames += _step_n(session, 24, exit_dir, reason="ig_xray_exit_walk")

    st = session.state
    climbed = y0 - int(st.samus_y)
    ok = reached and climbed >= 32
    detail = f"xray_climb_ok:cycles={cycles_done}:y={y0}->{st.samus_y}:x={st.samus_x}" if ok else f"xray_climb_failed:y={y0}->{st.samus_y}:x={st.samus_x}"
    return ok, frames, detail


def solve_below_spazer_to_etecoon_xray_climb(
    session: Any,
    *,
    target_y_max: int = 140,
    exit_wall: bool = True,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Below Spazer (``0xA408``) -> Etecoon (``0xA011``): door-stuck + 1-screen X-Ray Climb.

    Opens the bottom-right door of Below Spazer, executes a clean stationary
    spinjump + immediate LEFT walljump-check inside the door shell so Samus
    arrives grounded and shallow-stuck inside Etecoon's closed left door cap
    (``(36, 387), vd=0``), climbs 247+ px straight up through 16 solid wall
    tiles to ``y <= 140``, and exits cleanly into upper Etecoon.
    """
    if _deadline_exceeded(deadline):
        return False, 0, "deadline"
    st = _sync(session)
    if not bool(st.xray):
        return False, 0, "no_xray"

    frames = 0
    # If already inside Etecoon stuck in wall, climb directly.
    if int(st.room_id) == ROOM_ETECOON_ETANK and int(st.samus_x) <= 36 and _u16(session, _ADDR_VERT_DIR) == 0:
        return xray_climb_wall(
            session,
            target_y_max=target_y_max,
            exit_dir="RIGHT" if exit_wall else None,
            deadline=deadline,
        )

    if int(st.room_id) != ROOM_BELOW_SPAZER:
        return False, 0, f"wrong_room:{hex(int(st.room_id))}"

    # Settle on floor.
    frames += _step_n(session, 30, stop=lambda: _u16(session, _ADDR_VERT_DIR) == 0, reason="ig_bs_settle")
    cd = ram.read_room_clipdata(session.env)
    cap_row = int(session.state.samus_y) // 16
    cap_col = cd.width - 2
    ok_d, fd = _open_door_cap_dir(session, "RIGHT", cap_col, cap_row)
    frames += fd
    if not ok_d:
        return False, frames, "door_open_failed"

    ok_w, fw = _select_item(session, skills.WEAPON_XRAY)
    frames += fw
    if not ok_w:
        return False, frames, "xray_select_failed"

    # Subpixel-aligned approach inside the door shell (reproduces exact x=485 -> Etecoon (36, 387), vd=0).
    frames += _step_n(session, 40, "RIGHT", stop=lambda: int(session.state.samus_x) >= 480, reason="ig_bs_pos1")
    frames += _step_n(session, 10, "LEFT", reason="ig_bs_pos2")
    frames += _step_n(session, 5, reason="ig_bs_pos3")
    frames += _step_n(session, 30, "RIGHT", stop=lambda: int(session.state.samus_x) >= 478, reason="ig_bs_pos4")
    for _ in range(45):
        if int(session.state.samus_x) >= 485 or _u16(session, ram.ADDR_GAME_STATE) != ram.GS_ORDINARY:
            break
        _step(session, "RIGHT", reason="ig_bs_tap")
        _step(session, reason="ig_bs_tap_gap")
        frames += 2

    # Stationary spinjump facing RIGHT + immediate LEFT walljump check inside door shell.
    frames += _step_n(session, 6, "LEFT", reason="ig_bs_face_l")
    frames += _step_n(session, 2, reason="ig_bs_idle_l")
    frames += _step_n(session, 5, "RIGHT", reason="ig_bs_turn_r")
    _step(session, "A", "RIGHT", reason="ig_bs_stat_spin")
    frames += 1

    entered = False
    for _ in range(18):
        _step(session, "LEFT", reason="ig_bs_wj_check")
        frames += 1
        if _u16(session, ram.ADDR_GAME_STATE) == 9:
            entered = True
            break
    if not entered:
        return False, frames, "door_stuck_entry_missed"

    ok_t, ft = _wait_door_transition(session, "LEFT", max_frames=200)
    frames += ft
    if not ok_t:
        return False, frames, "door_transition_timeout"

    frames += _step_n(session, 12, "LEFT", reason="ig_etecoon_stick")
    st_arr = session.state
    if int(st_arr.room_id) != ROOM_ETECOON_ETANK or int(st_arr.samus_x) > 36 or _u16(session, _ADDR_VERT_DIR) != 0:
        return False, frames, f"door_stuck_missed:room={hex(int(st_arr.room_id))}:xy=({st_arr.samus_x},{st_arr.samus_y}):vd={_u16(session, _ADDR_VERT_DIR)}"

    ok_c, fc, det = xray_climb_wall(
        session,
        target_y_max=target_y_max,
        hold_b_frames=10,
        exit_dir="RIGHT" if exit_wall else None,
        max_cycles=70,
        deadline=deadline,
    )
    frames += fc
    return ok_c, frames, det


# ---------------------------------------------------------------------------
# Skill 2: Grapple Teleport (`canGrappleTeleport`, `canGrappleBombHang`)
# ---------------------------------------------------------------------------


def solve_halfie_climb_grapple_teleport(
    session: Any,
    *,
    settle_post_frames: int = 18,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Halfie Climb Room (``0xD913``) bottom-left door -> Grapple Teleport.

    Opens the left door, plants a Power Bomb on the floor, jumps and latches the
    overhead grapple block ``(2, 34)`` (``tip=(40, 552)``), extends cable into
    Glitched Grapple Hang (``pose=0x52, $0D32=0xC79D``), carries active Grapple
    through the left door transition, and teleports across the destination room
    (on Seed 5: 675 px diagonal teleport inside Acid Statue Room ``0xB1E5`` from
    ``(472, 145)`` to ``(20, 659)``).
    """
    if _deadline_exceeded(deadline):
        return False, 0, "deadline"
    st = _sync(session)
    if int(st.room_id) != ROOM_HALFIE_CLIMB:
        return False, 0, f"wrong_room:{hex(int(st.room_id))}"
    if not (bool(st.grapple) and bool(st.morph_ball) and int(st.power_bombs) >= 1):
        return False, 0, "missing_grapple_morph_or_pb"

    frames = 0
    frames += _step_n(session, 30, stop=lambda: _u16(session, _ADDR_VERT_DIR) == 0, reason="ig_hc_settle")

    # Open bottom-left door cap (1, 39).
    ok_d, fd = _open_door_cap_dir(session, "LEFT", 1, 39)
    frames += fd
    if not ok_d:
        return False, frames, "hc_door_open_failed"

    # Walk right to x >= 56, select PB, morph, lay PB on floor.
    frames += _step_n(session, 35, "RIGHT", stop=lambda: int(session.state.samus_x) >= 56, reason="ig_hc_walk_pb")
    ok_pb, fpb = _select_item(session, skills.WEAPON_POWER_BOMB)
    frames += fpb
    if not ok_pb:
        return False, frames, "pb_select_failed"
    frames += _step_n(session, 6, "DOWN", reason="ig_hc_crouch")
    frames += _step_n(session, 2, reason="ig_hc_morph_gap")
    frames += _step_n(session, 10, "DOWN", reason="ig_hc_morph")
    _step(session, reason="ig_hc_morph_settle")
    _step(session, "X", reason="ig_hc_lay_pb")
    frames += 2

    # Unmorph (exact 14f cadence so PB detonates right as Grapple cable hits floor), select Grapple.
    frames += _step_n(session, 6, "UP", reason="ig_hc_unmorph_1")
    frames += _step_n(session, 2, reason="ig_hc_unmorph_gap")
    frames += _step_n(session, 6, "UP", reason="ig_hc_unmorph_2")
    ok_g, fg = _select_item(session, skills.WEAPON_GRAPPLE)
    frames += fg
    if not ok_g:
        return False, frames, "grapple_select_failed"

    frames += _step_n(session, 12, "RIGHT", stop=lambda: int(session.state.samus_x) >= 60, reason="ig_hc_pos_jump")
    frames += _step_n(
        session,
        8,
        "LEFT",
        stop=lambda: int(session.state.facing) == ram.FACING_LEFT,
        reason="ig_hc_face_left",
    )

    # Jump and latch grapple block (2, 34) with R+X.
    _step(session, "A", reason="ig_hc_jump")
    frames += 1
    latched = False
    for f in range(40):
        if f < 10:
            _step(session, "A", reason="ig_hc_jump_rise")
        else:
            _step(session, "A", "R", "X", reason="ig_hc_latch")
        frames += 1
        if is_grapple_latched(session):
            latched = True
            break
    if not latched:
        return False, frames, "hc_grapple_latch_failed"

    # Extend DOWN+X into Glitched Grapple Hang (pose=0x52, $0D32=0xC79D), then LEFT+X into open left door!
    glitched = False
    entered_door = False
    for _ in range(140):
        if _deadline_exceeded(deadline):
            return False, frames, "deadline"
        if not glitched:
            _step(session, "DOWN", "X", reason="ig_hc_extend_hang")
            frames += 1
            if int(session.state.pose) not in _GRAPPLE_SWING_POSES and is_grapple_latched(session):
                glitched = True
        else:
            _step(session, "LEFT", "X", reason="ig_hc_enter_door_grappled")
            frames += 1
        if _u16(session, ram.ADDR_GAME_STATE) == 9:
            entered_door = True
            break
    if not entered_door:
        return False, frames, "hc_door_entry_failed"

    # Hold X through the entire door transition to preserve active grapple and trigger teleport!
    ok_t, ft = _wait_door_transition(session, "X", max_frames=220)
    frames += ft
    if not ok_t:
        return False, frames, "hc_door_transition_timeout"

    arr_x, arr_y = int(session.state.samus_x), int(session.state.samus_y)
    frames += _step_n(session, max(10, settle_post_frames), "X", reason="ig_hc_teleport_settle")
    st_end = session.state
    dist = abs(int(st_end.samus_x) - arr_x) + abs(int(st_end.samus_y) - arr_y)
    teleported = int(st_end.room_id) != ROOM_HALFIE_CLIMB and (dist >= 150 or is_grapple_latched(session))
    detail = (
        f"grapple_teleport_ok:room={hex(int(st_end.room_id))}:({arr_x},{arr_y})->({st_end.samus_x},{st_end.samus_y})"
        if teleported
        else f"grapple_teleport_failed:room={hex(int(st_end.room_id))}:xy=({st_end.samus_x},{st_end.samus_y})"
    )
    return teleported, frames, detail


# ---------------------------------------------------------------------------
# Skill 3: Grapple Floor Clip (`canGrappleClip`)
# ---------------------------------------------------------------------------


def solve_fireflea_grapple_floor_clip(
    session: Any,
    *,
    target_y_min: int = 340,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Red Brinstar Fireflea Room (``0xA293``): Grapple + Bomb clip straight through solid floor.

    Plants a regular Bomb on solid floor ``r10`` beneath ceiling grapple block
    ``(5, 3)``, grapples straight UP into ``(5, 3)``, extends cable into solid
    floor ``r10`` (``y=162``), and lets the Bomb detonation push Samus straight
    through the solid floor into the lower shaft (``y=139 -> 395``).
    """
    if _deadline_exceeded(deadline):
        return False, 0, "deadline"
    st = _sync(session)
    if int(st.room_id) != ROOM_RED_BRINSTAR_FIREFLEA:
        return False, 0, f"wrong_room:{hex(int(st.room_id))}"
    if not (bool(st.grapple) and bool(st.morph_ball) and bool(st.bombs)):
        return False, 0, "missing_grapple_morph_or_bombs"

    frames = 0
    frames += _step_n(session, 30, stop=lambda: _u16(session, _ADDR_VERT_DIR) == 0, reason="ig_ff_settle")
    y0 = int(session.state.samus_y)

    # Walk under ceiling grapple block (5, 3) at x >= 84.
    frames += _step_n(session, 60, "RIGHT", stop=lambda: int(session.state.samus_x) >= 84, reason="ig_ff_walk")
    ok_b, fb = _select_item(session, skills.WEAPON_BEAM)
    frames += fb
    if not ok_b:
        return False, frames, "beam_select_failed"

    ok_m, fm = _morph_on_ground(session)
    frames += fm
    if not ok_m:
        return False, frames, "morph_failed"
    _step(session, "X", reason="ig_ff_lay_bomb")
    _step(session, reason="ig_ff_bomb_gap")
    frames += 2

    ok_u, fu = _unmorph_to_standing(session)
    frames += fu
    if not ok_u:
        return False, frames, "unmorph_failed"
    ok_g, fg = _select_item(session, skills.WEAPON_GRAPPLE)
    frames += fg
    if not ok_g:
        return False, frames, "grapple_select_failed"
    _step(session, reason="ig_ff_grapple_edge")
    frames += 1

    # Latch overhead grapple block (5, 3) and extend cable into solid floor r10.
    latched = False
    for _ in range(30):
        _step(session, "UP", "X", reason="ig_ff_latch_up")
        frames += 1
        if is_grapple_latched(session):
            latched = True
            break
    if not latched:
        return False, frames, "ff_grapple_latch_failed"

    # Extend DOWN+X until Bomb triggers floor clip, then hold LEFT+X through the solid floor drop.
    glitched = False
    for _ in range(135):
        if _deadline_exceeded(deadline):
            return False, frames, "deadline"
        if not glitched:
            _step(session, "DOWN", "X", reason="ig_ff_extend_floor")
            frames += 1
            if int(session.state.pose) not in _GRAPPLE_SWING_POSES:
                glitched = True
        else:
            _step(session, "LEFT", "X", reason="ig_ff_clip_drop")
            frames += 1
        if int(session.state.samus_y) >= target_y_min:
            break

    frames += _step_n(session, 15, reason="ig_ff_post_settle")
    st_end = session.state
    ok = int(st_end.samus_y) >= target_y_min and int(st_end.health) > 0
    detail = f"grapple_clip_ok:y={y0}->{st_end.samus_y}" if ok else f"grapple_clip_failed:y={y0}->{st_end.samus_y}"
    return ok, frames, detail


# ---------------------------------------------------------------------------
# Skill 4: Grapple Jump (`canGrappleJump`)
# ---------------------------------------------------------------------------


def execute_grapple_jump_climb(
    session: Any,
    *,
    target_y_max: int = 75,
    max_hops: int = 8,
    cancel_grapple: bool = True,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Chain mid-air morph/unmorph crouch-jumps while ``$0A58 == 0x946E`` is active.

    Must be invoked immediately after releasing Grapple while rising
    (``$0A58 == 0x946E`` and ``vd == 1``). Fires Grapple at the apex to cancel
    ``0x946E -> 0xA337`` cleanly.
    """
    if _deadline_exceeded(deadline):
        return False, 0, "deadline"
    if not is_grapple_jump_active(session):
        return False, 0, f"grapple_jump_not_active:0A58={hex(_u16(session, _ADDR_SAMUS_MOVEMENT_HANDLER))}"

    frames = 0
    y0 = int(session.state.samus_y)
    hops = 0

    for _ in range(max_hops):
        if _deadline_exceeded(deadline):
            return False, frames, "deadline"
        if not is_grapple_jump_active(session):
            break
        if int(session.state.samus_y) <= target_y_max:
            break

        # Mid-air morph while rising.
        _step(session, "DOWN", reason="ig_gj_morph_tap")
        _step(session, reason="ig_gj_morph_gap")
        frames += 2
        frames += _step_n(
            session,
            20,
            "DOWN",
            stop=lambda: (int(session.state.pose) in _MORPH_SETTLED_POSES) or (not is_grapple_jump_active(session)),
            reason="ig_gj_morph_hold",
        )
        if not is_grapple_jump_active(session):
            break

        # Mid-air unmorph into crouch (pose 0x27/0x28) while preserving 0x946E.
        for b in (("UP",), (), ("UP",), ("UP",)):
            _step(session, *b, reason="ig_gj_unmorph_seq")
            frames += 1
        frames += _step_n(
            session,
            20,
            stop=lambda: (int(session.state.pose) in (0x27, 0x28)) or (not is_grapple_jump_active(session)),
            reason="ig_gj_crouch_wait",
        )
        if not is_grapple_jump_active(session):
            break

        # Crouch-jump (A) refreshes upward lift while keeping $0A58 == 0x946E!
        hops += 1
        for _ in range(8):
            _step(session, "A", reason="ig_gj_hop")
            frames += 1
            if (not is_grapple_jump_active(session)) or int(session.state.samus_y) <= target_y_max:
                break

    reached = int(session.state.samus_y) <= target_y_max
    if cancel_grapple and is_grapple_jump_active(session):
        _step(session, "X", reason="ig_gj_cancel")
        _step(session, reason="ig_gj_cancel_settle")
        frames += 2

    st_end = session.state
    ok = reached and hops >= 2 and int(st_end.samus_y) <= y0 - 80
    detail = (
        f"grapple_jump_ok:hops={hops}:y={y0}->{st_end.samus_y}:0A58={hex(_u16(session, _ADDR_SAMUS_MOVEMENT_HANDLER))}"
        if ok
        else f"grapple_jump_failed:hops={hops}:y={y0}->{st_end.samus_y}:0A58={hex(_u16(session, _ADDR_SAMUS_MOVEMENT_HANDLER))}"
    )
    return ok, frames, detail


def solve_mt_everest_grapple_jump(
    session: Any,
    *,
    target_y_max: int = 75,
    swing_frames: int = 257,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Mt. Everest (``0xD0B9``) suitless underwater Grapple Jump climb.

    Walks right off floating grapple block ``(40, 12)``, latches it with ``R+X``,
    pumps a CCW swing in the open central chimney, releases upward with
    ``$0A58 == 0x946E`` at ``y ~ 288``, chains 3 mid-air morph/unmorph
    crouch-jumps straight up to ``y <= 65`` (227 px climb completely out of the
    water without Gravity or Space Jump), and fires Grapple to cancel cleanly.
    """
    if _deadline_exceeded(deadline):
        return False, 0, "deadline"
    st = _sync(session)
    if int(st.room_id) != ROOM_MT_EVEREST:
        return False, 0, f"wrong_room:{hex(int(st.room_id))}"
    if not (bool(st.grapple) and bool(st.morph_ball)):
        return False, 0, "missing_grapple_or_morph"

    frames = 0
    # Settle on floating grapple platform (39,12)/(40,12).
    frames += _step_n(
        session,
        60,
        stop=lambda: _u16(session, _ADDR_VERT_DIR) == 0 and int(session.state.samus_y) >= 165,
        reason="ig_mte_gj_land",
    )
    ok_g, fg = _select_item(session, skills.WEAPON_GRAPPLE)
    frames += fg
    if not ok_g:
        return False, frames, "grapple_select_failed"

    # Walk right off (40,12) to x >= 688, face LEFT, fall to 45-deg line, latch (40,12) with R+X.
    frames += _step_n(session, 120, "RIGHT", stop=lambda: int(session.state.samus_x) >= 688, reason="ig_mte_gj_walk_r")
    frames += _step_n(
        session,
        10,
        "LEFT",
        stop=lambda: int(session.state.facing) == ram.FACING_LEFT,
        reason="ig_mte_gj_face_l",
    )

    latched = False
    for _ in range(100):
        s = session.state
        if int(s.samus_y) >= 212 + (int(s.samus_x) - 648) - 8:
            for _ in range(30):
                _step(session, "R", "X", reason="ig_mte_gj_latch")
                frames += 1
                if _u16(session, _ADDR_GRAPPLE_FUNC) == _GRAPPLE_SWINGING:
                    latched = True
                    break
            break
        _step(session, reason="ig_mte_gj_drop")
        frames += 1
    if not latched:
        return False, frames, "mte_gj_latch_failed"

    # Pump CCW swing so Samus rises cleanly up the open central chimney (x ~ 592).
    prev_ang = _u16(session, _ADDR_GRAPPLE_ANGLE)
    for sf in range(swing_frames + 1):
        if _deadline_exceeded(deadline):
            return False, frames, "deadline"
        ang = _u16(session, _ADDR_GRAPPLE_ANGLE)
        dang = _signed_angle_delta(ang, prev_ang)
        prev_ang = ang
        if sf < 20:
            hdir = "LEFT"
        elif 0x4000 <= ang <= 0xC000:
            hdir = "LEFT" if dang >= 0 else "RIGHT"
        else:
            hdir = "RIGHT" if dang >= 0 else "LEFT"
        b = ["X", hdir]
        if _u16(session, _ADDR_GRAPPLE_LEN) < 0x58:
            b.append("DOWN")
        _step(session, *b, reason="ig_mte_gj_pump")
        frames += 1

    # Release X to enter $0A58 == 0x946E upward flight!
    _step(session, reason="ig_mte_gj_rel1")
    _step(session, reason="ig_mte_gj_rel2")
    frames += 2

    ok_c, fc, det = execute_grapple_jump_climb(
        session,
        target_y_max=target_y_max,
        max_hops=8,
        cancel_grapple=True,
        deadline=deadline,
    )
    frames += fc
    return ok_c, frames, det


# ---------------------------------------------------------------------------
# Skill 5: Bomb-into-Crystal Flash Clip (`canBombIntoCrystalFlashClip`)
# ---------------------------------------------------------------------------


def execute_bomb_into_crystal_flash_clip(
    session: Any,
    *,
    pb_delay_frames: int = 68,
    bomb2_frame: int = 78,
    cf_hold_frame: int = 145,
    grapple_pop: bool = True,
    exit_dir: str = "LEFT",
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Execute mid-air Bomb-into-Crystal Flash Clip in a 3-tile-high tunnel.

    Assumes Samus is morphed directly beneath the target ceiling tile with
    ``<= 50 HP``, ``0`` reserves, ``>= 10`` Missiles, ``>= 10`` Supers, and
    ``>= 11`` Power Bombs.
    """
    if _deadline_exceeded(deadline):
        return False, 0, "deadline"
    st = _sync(session)
    if not (bool(st.morph_ball) and bool(st.bombs) and int(st.power_bombs) >= 11):
        return False, 0, "missing_morph_bombs_or_pb"
    if not hgs.can_crystal_flash_state(st):
        return False, 0, f"cf_requirements_unmet:hp={st.health}:m={st.missiles}:s={st.super_missiles}:pb={st.power_bombs}"

    frames = 0
    y0 = int(st.samus_y)
    if int(st.pose) not in _MORPH_SETTLED_POSES:
        ok_m, fm = _morph_on_ground(session)
        frames += fm
        if not ok_m:
            return False, frames, "morph_failed"

    # Lay Bomb #1 with Beam selected, switch to PB, wait pb_delay_frames for Bomb #1 lift to ceiling!
    ok_b, fb = _select_item(session, skills.WEAPON_BEAM)
    frames += fb
    if not ok_b:
        return False, frames, "beam_select_failed"
    _step(session, "X", reason="ig_bcf_bomb1")
    frames += 1

    ok_p, fp = _select_item(session, skills.WEAPON_POWER_BOMB)
    frames += fp
    if not ok_p:
        return False, frames, "pb_select_failed"
    frames += _step_n(session, pb_delay_frames, reason="ig_bcf_wait_lift1")

    # Lay mid-air Power Bomb right under the ceiling!
    _step(session, "X", reason="ig_bcf_lay_pb")
    frames += 1
    cur_f = 1

    # Switch to Beam and lay Bomb #2 so Samus gets re-boosted into the PB check frame!
    ok_b2, fb2 = _select_item(session, skills.WEAPON_BEAM)
    frames += fb2
    cur_f += fb2
    if not ok_b2:
        return False, frames, "beam_select2_failed"
    wait2 = max(0, bomb2_frame - cur_f)
    frames += _step_n(session, wait2, reason="ig_bcf_wait_b2")
    cur_f += wait2
    _step(session, "X", reason="ig_bcf_bomb2")
    frames += 1
    cur_f += 1

    # Re-select Power Bomb before the Crystal Flash check frame!
    ok_p2, fp2 = _select_item(session, skills.WEAPON_POWER_BOMB)
    frames += fp2
    cur_f += fp2
    if not ok_p2:
        return False, frames, "pb_select2_failed"

    wait3 = max(0, cf_hold_frame - cur_f)
    frames += _step_n(session, wait3, reason="ig_bcf_wait_cf")

    # Hold L+R+DOWN+X until mid-air Crystal Flash ignites (pose 0xD3/0xD4).
    cf_ignited = False
    for _ in range(45):
        _step(session, "L", "R", "DOWN", "X", reason="ig_bcf_hold_cf")
        frames += 1
        if int(session.state.pose) in _CF_ACTIVE_POSES:
            cf_ignited = True
            break
    if not cf_ignited:
        return False, frames, f"bomb_cf_not_triggered:y={session.state.samus_y}:pose={hex(int(session.state.pose))}"

    # Select Grapple during the Crystal Flash animation so we can pop through the ceiling as CF exits!
    if grapple_pop and bool(session.state.grapple):
        ok_g, fg = _select_item(session, skills.WEAPON_GRAPPLE)
        frames += fg
        # Wait cleanly until Crystal Flash animation exits (pose leaves 0xD3/0xD4),
        # plus 1 idle frame so the pop lands on a DOWN (X-released) frame and A+exit_dir jumps immediately!
        frames += _step_n(
            session,
            270,
            stop=lambda: int(session.state.pose) not in _CF_ACTIVE_POSES,
            reason="ig_bcf_refill_wait",
        )
        _step(session, reason="ig_bcf_pop_phase")
        frames += 1
        # Alternate DOWN+X / DOWN right after CF exit to pop cleanly through the ceiling/crumble!
        popped = False
        for i in range(45):
            if i % 2 == 0:
                _step(session, "DOWN", "X", reason="ig_bcf_grapple_mash")
            else:
                _step(session, "DOWN", reason="ig_bcf_grapple_mash_gap")
            frames += 1
            if int(session.state.samus_y) <= 145:
                popped = True
                break
        if popped and exit_dir in ("LEFT", "RIGHT"):
            frames += _step_n(session, 10, "A", exit_dir, reason="ig_bcf_hop_safe")
            frames += _step_n(session, 25, exit_dir, reason="ig_bcf_walk_safe")
            frames += _step_n(session, 20, reason="ig_bcf_land_safe")
    else:
        frames += _step_n(
            session,
            260,
            stop=lambda: int(session.state.pose) not in _CF_ACTIVE_POSES,
            reason="ig_bcf_wait_end",
        )

    st_end = session.state
    ok = int(st_end.samus_y) <= y0 - 50 and int(st_end.health) >= 150
    detail = f"bomb_cf_clip_ok:y={y0}->{st_end.samus_y}:hp={st_end.health}" if ok else f"bomb_cf_clip_failed:y={y0}->{st_end.samus_y}:hp={st_end.health}"
    return ok, frames, detail


def solve_botwoon_hallway_bomb_cf_clip(
    session: Any,
    *,
    already_in_tunnel: bool = False,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Botwoon Hallway (``0xD617``): drop into bottom crumble tunnel, align under ``(41, 10)``, Bomb-into-CF Clip back up."""
    if _deadline_exceeded(deadline):
        return False, 0, "deadline"
    st = _sync(session)
    if int(st.room_id) != ROOM_BOTWOON_HALLWAY:
        return False, 0, f"wrong_room:{hex(int(st.room_id))}"

    frames = 0
    if not already_in_tunnel and int(st.samus_y) < 190:
        # Run left from right entry (984, 139), dash-hop cleanly over pit c54..57, drop through crumble ceiling into tunnel.
        frames += _step_n(session, 50, "LEFT", "B", stop=lambda: int(session.state.samus_x) <= 936, reason="ig_bh_run")
        frames += _step_n(session, 4, "A", "LEFT", "B", reason="ig_bh_hop")
        frames += _step_n(session, 24, "LEFT", "B", reason="ig_bh_clear_pit")
        for i in range(220):
            if int(session.state.samus_y) >= 200 and _u16(session, _ADDR_VERT_DIR) == 0:
                break
            if i % 8 == 0:
                _step(session, "LEFT", "X", reason="ig_bh_drop_shoot")
            else:
                _step(session, "LEFT", reason="ig_bh_drop_walk")
            frames += 1
        # Wait 60f for crumble blocks above to respawn so we clip back through solid/intact crumble ceiling!
        frames += _step_n(session, 60, reason="ig_bh_crumble_respawn")

    # Align precisely under (41, 10) at x == 664 with zero residual momentum.
    for _ in range(120):
        dx = 664 - int(session.state.samus_x)
        if abs(dx) <= 1 and int(session.state.velocity_x) == 0 and int(session.state.momentum_x) == 0:
            break
        if abs(dx) > 4:
            _step(session, "RIGHT" if dx > 0 else "LEFT", reason="ig_bh_align")
            frames += 1
        elif abs(dx) > 0:
            _step(session, "RIGHT" if dx > 0 else "LEFT", reason="ig_bh_align_tap")
            _step(session, reason="ig_bh_align_br")
            frames += 2
        else:
            _step(session, reason="ig_bh_align_stop")
            frames += 1
    frames += _step_n(session, 8, reason="ig_bh_align_settle")

    ok_m, fm = _morph_on_ground(session)
    frames += fm
    if not ok_m:
        return False, frames, "bh_morph_failed"

    ok_cf, fcf, det = execute_bomb_into_crystal_flash_clip(
        session,
        pb_delay_frames=68,
        bomb2_frame=78,
        cf_hold_frame=145,
        grapple_pop=True,
        exit_dir="LEFT",
        deadline=deadline,
    )
    frames += fcf
    return ok_cf, frames, det


# ---------------------------------------------------------------------------
# Skill 6: Crystal Spark (`canCrystalSpark`)
# ---------------------------------------------------------------------------


def execute_crystal_spark(
    session: Any,
    *,
    runway_dir: str = "LEFT",
    spark_dir: str = "UP",
    pb_hold_frame: int = 135,
    spin_frames: int = 5,
    float_wait: int = 4,
    ignite_frames: int = 30,
    demo: bool = True,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Execute a full Crystal Spark (``canCrystalSpark``) -> permanent Blue Suit -> zero-runway shinespark.

    1. Select Power Bomb before charging so full 180f shinespark timer is saved.
    2. Charge Speed Booster along ``runway_dir`` and crouch to store shinespark.
    3. Walk 2f opposite ``runway_dir`` (stays on flat plateau & prevents
       accidental shinespark), spinjump, mid-air morph, and plant a floating
       Power Bomb at exact standing-CF height.
    4. Land, unmorph, align X to the bomb, press Jump at ``f == pb_hold_frame``
       to enter shinespark windup (``pose=0x4C``), and hold ``L+R+DOWN+X`` so
       Crystal Flash interrupts shinespark windup — granting **permanent Blue
       Suit** (``$0B3F == 4``)!
    The flash only ignites if the bomb Y equals Samus' windup Y (one pixel above
    standing), so ``spin_frames`` / ``float_wait`` must suit the floor. Super
    Norfair Landing Site: 5 / 7 with ``pb_hold_frame=154, ignite_frames=45``.
    ``demo=False`` returns still holding the Blue Suit, which unlike a Flash
    Suit survives later Crystal Flashes.

    5. Crouch-store an instant zero-runway Blue Suit shinespark and launch!
    """
    if _deadline_exceeded(deadline):
        return False, 0, "deadline"
    st = _sync(session)
    if not (bool(st.speed_booster) and bool(st.morph_ball) and int(st.power_bombs) >= 11):
        return False, 0, "missing_speed_morph_or_pb"
    if not hgs.can_crystal_flash_state(st):
        return False, 0, f"cf_requirements_unmet:hp={st.health}:m={st.missiles}:s={st.super_missiles}:pb={st.power_bombs}"

    frames = 0
    opp_dir = "RIGHT" if runway_dir == "LEFT" else "LEFT"

    ok_pb, fpb = _select_item(session, skills.WEAPON_POWER_BOMB)
    frames += fpb
    if not ok_pb:
        return False, frames, "pb_select_failed"

    # Charge Speed Booster.
    charged = False
    for _ in range(180):
        if _deadline_exceeded(deadline):
            return False, frames, "deadline"
        _step(session, runway_dir, "B", reason="ig_cs_run")
        frames += 1
        if int(session.state.speed_counter) >= 4:
            charged = True
            break
    if not charged:
        return False, frames, "cs_charge_failed"

    # Store shinespark via crouch and stand cleanly with zero residual momentum.
    frames += _step_n(session, 3, "DOWN", reason="ig_cs_store")
    for _ in range(15):
        s_cur = session.state
        if int(s_cur.pose) in _STAND_REST_POSES and int(s_cur.velocity_x) == 0 and int(s_cur.momentum_x) == 0:
            break
        if int(s_cur.pose) in (0x27, 0x28):
            _step(session, "UP", reason="ig_cs_stand")
        else:
            _step(session, reason="ig_cs_stand_settle")
        frames += 1
    if int(session.state.shinespark_timer) <= 60:
        return False, frames, f"cs_spark_not_stored:timer={session.state.shinespark_timer}"

    # Walk 2f in opp_dir so A+opp_dir spinjumps (instead of sparking) back onto flat ground!
    frames += _step_n(session, 2, opp_dir, reason="ig_cs_walk_pre_spin")
    frames += _step_n(session, spin_frames, "A", opp_dir, reason="ig_cs_spinjump")

    # Mid-air morph + brief fall -> plant floating PB at exact standing CF height!
    _step(session, "DOWN", reason="ig_cs_air_m1")
    _step(session, reason="ig_cs_air_m2")
    frames += 2
    for _ in range(14):
        _step(session, "DOWN", reason="ig_cs_air_m3")
        frames += 1
        if int(session.state.pose) in _MORPH_SETTLED_POSES:
            break
    if int(session.state.pose) not in _MORPH_SETTLED_POSES:
        return False, frames, "cs_air_morph_failed"
    frames += _step_n(session, float_wait, reason="ig_cs_float_wait")
    # $0CE2 (PB X) is stale until the explosion starts, so remember where the bomb was laid.
    pb_x = int(session.state.samus_x)
    _step(session, "X", reason="ig_cs_lay_floating_pb")
    frames += 1
    f_since_pb = 0

    # Land and unmorph to standing.
    w_land = _step_n(session, 25, stop=lambda: _u16(session, _ADDR_VERT_DIR) == 0, reason="ig_cs_land")
    frames += w_land
    f_since_pb += w_land
    for k in range(16):
        if int(session.state.pose) in _STAND_REST_POSES:
            break
        if k % 2 == 0:
            _step(session, "UP", reason="ig_cs_unmorph")
        else:
            _step(session, reason="ig_cs_unmorph_gap")
        frames += 1
        f_since_pb += 1
    if int(session.state.pose) not in _STAND_REST_POSES:
        return False, frames, "cs_unmorph_failed"

    # Align X precisely under floating PB until f_since_pb == pb_hold_frame.
    while f_since_pb < pb_hold_frame:
        sx = int(session.state.samus_x)
        if pb_x > 0 and abs(sx - pb_x) > 0:
            _step(session, "RIGHT" if sx < pb_x else "LEFT", reason="ig_cs_align_pb")
        else:
            _step(session, reason="ig_cs_wait_pb")
        frames += 1
        f_since_pb += 1

    # Press Jump (A) 1 frame to enter shinespark windup (pose=0x4C), then hold CF inputs!
    _step(session, "A", reason="ig_cs_spark_windup")
    frames += 1

    cf_ignited = False
    for _ in range(ignite_frames):
        _step(session, "L", "R", "DOWN", "X", reason="ig_cs_hold_cf")
        frames += 1
        if int(session.state.pose) in _CF_ACTIVE_POSES:
            cf_ignited = True
            break
    if not cf_ignited:
        return False, frames, f"cs_cf_not_triggered:pose={hex(int(session.state.pose))}"

    # Wait for Crystal Flash to complete and Samus to land with permanent Blue Suit ($0B3F == 4)!
    frames += _step_n(
        session,
        380,
        stop=lambda: int(session.state.pose) not in _CF_ACTIVE_POSES and int(session.state.health) > 120,
        reason="ig_cs_wait_cf_end",
    )
    frames += _step_n(session, 28, reason="ig_cs_post_cf_land")
    if not is_blue_suit_active(session):
        return False, frames, f"cs_no_blue_suit:0B3F={_u8(session, _ADDR_SPEED_ECHOES + 1)}"

    if not demo:
        return True, frames, f"crystal_spark_ok:blue_suit=True:hp={session.state.health}"

    # Demonstrate permanent Blue Suit: instant zero-runway crouch -> stand -> shinespark!
    y_pre_spark = int(session.state.samus_y)
    frames += _step_n(session, 2, "DOWN", reason="ig_cs_blue_store")
    _step(session, "UP", reason="ig_cs_blue_stand")
    _step(session, reason="ig_cs_blue_settle")
    frames += 2
    if int(session.state.shinespark_timer) == 0:
        return False, frames, "cs_blue_suit_store_failed"

    _step(session, "A", reason="ig_cs_blue_spark_init")
    frames += 1
    dir_btns = (spark_dir,) if spark_dir in ("UP", "LEFT", "RIGHT") else ("UP",)
    frames += _step_n(session, 60, *dir_btns, reason="ig_cs_blue_spark_launch")

    st_end = session.state
    dy = y_pre_spark - int(st_end.samus_y)
    ok = is_blue_suit_active(session) or dy >= 80
    detail = f"crystal_spark_ok:blue_suit=True:hp={st_end.health}:y={y_pre_spark}->{st_end.samus_y}" if ok else f"crystal_spark_failed:y={y_pre_spark}->{st_end.samus_y}"
    return ok, frames, detail


def solve_landing_site_crystal_spark(
    session: Any,
    *,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Landing Site (``0x91F8``) right ledge: full Crystal Spark -> Blue Suit -> 200+ px vertical spark."""
    if _deadline_exceeded(deadline):
        return False, 0, "deadline"
    st = _sync(session)
    if int(st.room_id) != ROOM_LANDING_SITE:
        return False, 0, f"wrong_room:{hex(int(st.room_id))}"
    frames = _step_n(session, 20, stop=lambda: _u16(session, _ADDR_VERT_DIR) == 0, reason="ig_ls_settle")
    ok, fcs, det = execute_crystal_spark(session, runway_dir="LEFT", spark_dir="UP", deadline=deadline)
    return ok, frames + fcs, det


# ---------------------------------------------------------------------------
# Skill 7: Super Sink (`canSuperSink`)
# ---------------------------------------------------------------------------


def solve_mt_everest_super_sink(
    session: Any,
    *,
    target_y_min: int = 900,
    swing_frames: int = 236,
    pause_delay: int = 14,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Mt. Everest (``0xD0B9``): 360-degree Grapple Super Sink blasting straight through 10 solid rock tiles.

    Walks left off floating grapple block ``(39, 12)``, latches it with ``R+X``,
    pumps a full-360° swing for ``swing_frames``, releases downward at
    ``vy0 >= 6`` (bypassing Super Metroid's ``== 5`` fall-speed cap), mid-air
    morphs into Spring Ball, waits ``pause_delay`` frames, and cleanly disables
    Spring Ball via the Pause Equipment menu so Samus lands on the solid rock
    mountain (``y=728``) in ``pose=0x41, vd=2, vy=15`` -> accelerates to
    ``vy=32`` and blasts straight through all 10 solid rock tiles into the
    underground chamber (``y >= 920``)!
    """
    if _deadline_exceeded(deadline):
        return False, 0, "deadline"
    st = _sync(session)
    if int(st.room_id) != ROOM_MT_EVEREST:
        return False, 0, f"wrong_room:{hex(int(st.room_id))}"
    if not (bool(st.grapple) and bool(st.morph_ball) and bool(st.spring_ball)):
        return False, 0, "missing_grapple_morph_or_springball"

    frames = 0
    ok_g, fg = _select_item(session, skills.WEAPON_GRAPPLE)
    frames += fg
    if not ok_g:
        return False, frames, "grapple_select_failed"

    # Walk left off (39, 12) to x <= 582, face RIGHT, drop to 45-deg grapple line, latch (39, 12).
    frames += _step_n(session, 80, "LEFT", stop=lambda: int(session.state.samus_x) <= 582, reason="ig_ss_walk_l")
    _step(session, "RIGHT", reason="ig_ss_face_r")
    frames += 1

    latched = False
    for _ in range(60):
        if _u16(session, _ADDR_GRAPPLE_FUNC) == _GRAPPLE_SWINGING:
            latched = True
            break
        s = session.state
        want_y = 210 + (632 - int(s.samus_x))
        if abs(int(s.samus_y) - want_y) <= 28:
            _step(session, "R", "X", reason="ig_ss_latch")
        else:
            _step(session, reason="ig_ss_drop")
        frames += 1
    if not latched:
        return False, frames, "ss_grapple_latch_failed"

    # Pump full-360° high-speed swing!
    prev_ang = _u16(session, _ADDR_GRAPPLE_ANGLE)
    for sf in range(swing_frames):
        if _deadline_exceeded(deadline):
            return False, frames, "deadline"
        ang = _u16(session, _ADDR_GRAPPLE_ANGLE)
        dang = _signed_angle_delta(ang, prev_ang)
        prev_ang = ang
        if sf < 20:
            hdir = "RIGHT"
        elif 0x4000 <= ang <= 0xC000:
            hdir = "LEFT" if dang >= 0 else "RIGHT"
        else:
            hdir = "RIGHT" if dang >= 0 else "LEFT"
        b = ["X", hdir]
        if _u16(session, _ADDR_GRAPPLE_LEN) < 0x58:
            b.append("DOWN")
        _step(session, *b, reason="ig_ss_pump")
        frames += 1

    # Release X on high-speed downward pass (vy0 >= 6 -> bypasses the ==5 cap!).
    _step(session, reason="ig_ss_rel1")
    _step(session, reason="ig_ss_rel2")
    frames += 2

    # Mid-air morph into Spring Ball (pose=0x7E) while accelerating past terminal velocity!
    for k in range(18):
        if int(session.state.pose) in (0x79, 0x7A, 0x7B, 0x7C, 0x7D, 0x7E):
            break
        if k in (0, 2) or k >= 4:
            _step(session, "DOWN", reason="ig_ss_air_morph")
        else:
            _step(session, reason="ig_ss_air_morph_gap")
        frames += 1
    if int(session.state.pose) not in _MORPH_SETTLED_POSES:
        return False, frames, "ss_air_morph_failed"

    # Fall `pause_delay` frames, then unequip Spring Ball via Pause Menu!
    # Pause fade (gs=12) runs ~30 live falling frames so Samus lands in pose=0x41, vd=2, vy=15!
    frames += _step_n(session, pause_delay, reason="ig_ss_pre_pause_fall")
    ok_dis, fdis, dmsg = hgs.disable_equipment_via_pause(session, items=("springball",), deadline=deadline)
    frames += fdis
    if not ok_dis:
        return False, frames, f"ss_pause_unequip_failed:{dmsg}"

    # Hold idle as uncapped vy climbs 15 -> 32 and blasts straight through all 10 solid tiles!
    max_vy = 0
    for _ in range(210):
        if _deadline_exceeded(deadline):
            return False, frames, "deadline"
        _step(session, reason="ig_ss_sink")
        frames += 1
        vy = _u16(session, _ADDR_VEL_Y)
        if vy > max_vy:
            max_vy = vy
        if int(session.state.samus_y) >= target_y_min and _u16(session, _ADDR_VERT_DIR) == 0:
            break

    frames += _step_n(session, 15, reason="ig_ss_post_settle")
    st_end = session.state
    ok = int(st_end.samus_y) >= target_y_min and max_vy >= 16 and int(st_end.health) > 0
    detail = (
        f"super_sink_ok:y={st_end.samus_y}:max_vy={max_vy}"
        if ok
        else f"super_sink_failed:y={st_end.samus_y}:max_vy={max_vy}:pose={hex(int(st_end.pose))}"
    )
    return ok, frames, detail


# ---------------------------------------------------------------------------
# Skill 8: Heated Crystal Flash (`canHeatedCrystalFlash`)
# ---------------------------------------------------------------------------


def execute_heated_crystal_flash(
    session: Any,
    *,
    wait_until_full: bool = True,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Trigger a Heated Crystal Flash suitless from ABOVE 50 HP.

    Morphs and plants a Power Bomb while Samus still has ``> 50 HP`` (where a
    normal stationary Crystal Flash is impossible); live room heat drains HP
    down to ``<= 50`` during the ~155-frame Power Bomb fuse, and holding
    ``L+R+DOWN+X`` ignites the Crystal Flash right before heat kills Samus,
    refilling all the way to max energy!
    """
    if _deadline_exceeded(deadline):
        return False, 0, "deadline"
    st = _sync(session)
    if not (bool(st.morph_ball) and int(st.missiles) >= 10 and int(st.super_missiles) >= 10 and int(st.power_bombs) >= 11):
        return False, 0, "heated_cf_missing_ammo"

    frames = 0
    frames += _step_n(session, 20, stop=lambda: _u16(session, _ADDR_VERT_DIR) == 0, reason="ig_hcf_settle")
    ok_pb, fpb = _select_item(session, skills.WEAPON_POWER_BOMB)
    frames += fpb
    if not ok_pb:
        return False, frames, "pb_select_failed"
    ok_m, fm = _morph_on_ground(session)
    frames += fm
    if not ok_m:
        return False, frames, "morph_failed"

    hp_at_lay = int(session.state.health)
    _step(session, "X", reason="ig_hcf_lay_pb")
    frames += 1

    cf_triggered = False
    cf_trigger_hp = 0
    max_hp = hp_at_lay
    for f in range(460):
        if _deadline_exceeded(deadline):
            return False, frames, "deadline"
        if f < 120:
            _step(session, reason="ig_hcf_heat_drain")
        elif not cf_triggered:
            _step(session, "L", "R", "DOWN", "X", reason="ig_hcf_hold")
        else:
            _step(session, reason="ig_hcf_refill")
        frames += 1
        cur = session.state
        if int(cur.game_state) in ram.GS_DEAD:
            return False, frames, f"heated_cf_died:hp_at_lay={hp_at_lay}"
        if int(cur.health) > max_hp:
            max_hp = int(cur.health)
        if not cf_triggered and int(cur.pose) in _CF_ACTIVE_POSES:
            cf_triggered = True
            cf_trigger_hp = int(cur.health)
            if not wait_until_full:
                break
        if cf_triggered and int(cur.pose) not in _CF_ACTIVE_POSES and int(cur.health) >= max(150, int(cur.max_health) - 10):
            break

    st_end = session.state
    ok = cf_triggered and int(st_end.health) >= 150 and int(st_end.game_state) not in ram.GS_DEAD
    detail = (
        f"heated_cf_ok:lay_hp={hp_at_lay}:trig_hp={cf_trigger_hp}:end_hp={st_end.health}"
        if ok
        else f"heated_cf_failed:lay_hp={hp_at_lay}:trig={cf_triggered}:end_hp={st_end.health}"
    )
    return ok, frames, detail


# ---------------------------------------------------------------------------
# Phase 2 Insane+ RoomGym Solvers (Mt. Everest, Etecoon, Fireflea, LN Farming)
# ---------------------------------------------------------------------------


def _eff_hp(st: ram.SuperMetroidState) -> int:
    return int(st.health) + int(st.reserve_health)


def _read_item_bits(session: Any) -> bytes:
    return bytes(_u8(session, 0xD870 + i) for i in range(0x20))


def _scan_beetoms(session: Any) -> list[tuple[int, int, int, int]]:
    """Return list of (slot, x, y, freeze_timer) for active Beetoms (0xE87F)."""
    out: list[tuple[int, int, int, int]] = []
    for slot in range(16):
        base = 0x0F78 + slot * 0x40
        if _u16(session, base) == 0xE87F:
            bx = _u16(session, base + 0x02)
            by = _u16(session, base + 0x06)
            bft = _u16(session, base + 0x26)
            out.append((slot, bx, by, bft))
    return out


def _wait_auto_reserve(session: Any, max_frames: int = 140) -> int:
    used = 0
    for _ in range(max_frames):
        if _u16(session, ram.ADDR_GAME_STATE) != 27:
            break
        _step(session, reason="ig_gs27_wait")
        used += 1
    return used


def _in_door_or_exited(session: Any, start_room: int) -> bool:
    gs = _u16(session, ram.ADDR_GAME_STATE)
    if gs in ram.GS_DEAD:
        return False
    return int(session.state.room_id) != start_room or gs in (9, 10, 11)


def _wait_room_exit(
    session: Any,
    start_room: int,
    hold_dir: str | None = None,
    *,
    max_frames: int = 220,
    allow_gs27: bool = False,
) -> tuple[bool, int]:
    used = 0
    for _ in range(max_frames):
        if allow_gs27:
            used += _wait_auto_reserve(session)
        gs = _u16(session, ram.ADDR_GAME_STATE)
        if gs in ram.GS_DEAD:
            return False, used
        if (
            int(session.state.room_id) != start_room
            and gs == ram.GS_ORDINARY
            and _u16(session, ram.ADDR_DOOR_TRANSITION) == 0
        ):
            return int(session.state.health) > 0, used
        if hold_dir:
            _step(session, hold_dir, reason="ig_wait_exit")
        else:
            _step(session, reason="ig_wait_exit")
        used += 1
    st = _sync(session)
    ok = (
        int(st.room_id) != start_room
        and int(st.game_state) not in ram.GS_DEAD
        and int(st.health) > 0
    )
    return ok, used


def _select_door_weapon(session: Any, lock_color: str | None) -> int:
    lc = (lock_color or "").strip().lower()
    if lc == "green" and int(session.state.super_missiles) >= 1:
        _, f = _select_item(session, skills.WEAPON_SUPER)
        return f
    if lc == "red":
        if int(session.state.missiles) >= 5:
            _, f = _select_item(session, skills.WEAPON_MISSILE)
            return f
        if int(session.state.super_missiles) >= 1:
            _, f = _select_item(session, skills.WEAPON_SUPER)
            return f
    if lc == "yellow" and int(session.state.power_bombs) >= 1:
        _, f = _select_item(session, skills.WEAPON_POWER_BOMB)
        return f
    _, f = _select_item(session, skills.WEAPON_BEAM)
    return f


def _finish_door_walk(
    session: Any,
    start_room: int,
    direction: str,
    *,
    lock_color: str | None = None,
    max_frames: int = 240,
    hop_y_ge: int | None = None,
    dash: bool = False,
    allow_gs27: bool = False,
) -> tuple[bool, int]:
    """Open door cap (respecting lock_color) and walk cleanly through."""
    frames = 0
    if _in_door_or_exited(session, start_room):
        ok_w, fw = _wait_room_exit(session, start_room, direction, allow_gs27=allow_gs27)
        return ok_w, frames + fw

    lc = (lock_color or "").strip().lower()
    if lc == "yellow" and int(session.state.power_bombs) >= 1:
        frames += _step_n(session, 40, direction, reason="ig_door_yellow_app")
        ok_m, fm = _morph_on_ground(session)
        frames += fm
        if ok_m:
            _, fpb = _select_item(session, skills.WEAPON_POWER_BOMB)
            frames += fpb
            _step(session, "X", reason="ig_door_yellow_pb")
            frames += 1
            frames += _step_n(session, 75, reason="ig_door_yellow_wait")
            _, fu = _unmorph_to_standing(session)
            frames += fu
    frames += _select_door_weapon(session, None if lc == "yellow" else lock_color)

    prev_a = False
    prev_x = -1
    stuck = 0
    for f in range(max_frames):
        if allow_gs27:
            frames += _wait_auto_reserve(session)
        st = session.state
        if int(st.game_state) in ram.GS_DEAD:
            return False, frames
        if _in_door_or_exited(session, start_room):
            ok_w, fw = _wait_room_exit(session, start_room, direction, allow_gs27=allow_gs27)
            return ok_w, frames + fw
        x, y = int(st.samus_x), int(st.samus_y)
        stuck = stuck + 1 if x == prev_x else 0
        prev_x = x
        vd = _u16(session, _ADDR_VERT_DIR)
        want_a = False
        if (hop_y_ge is not None and y >= hop_y_ge) or stuck >= 10:
            if vd == 0 and not prev_a:
                want_a = True
            elif vd == 1 and prev_a and (hop_y_ge is None or y > hop_y_ge - 25):
                want_a = True
        btns = [direction]
        if dash:
            btns.append("B")
        if want_a:
            btns.append("A")
        elif f % 4 == 0:
            btns.append("X")
        prev_a = want_a
        _step(session, *btns, reason="ig_finish_door")
        frames += 1
    if _in_door_or_exited(session, start_room):
        ok_w, fw = _wait_room_exit(session, start_room, direction, allow_gs27=allow_gs27)
        return ok_w, frames + fw
    return False, frames


class _BeamSimSession:
    """Lightweight clean rollout wrapper over env for macro beam search."""

    __slots__ = ("env", "frame", "state")

    def __init__(self, env: Any) -> None:
        self.env = env
        self.frame = 0
        self.state = ram.parse_env_state(env)

    def step(self, act: Any, reason: str = "") -> ram.SuperMetroidState:
        del reason
        self.env.step(act)
        self.frame += 1
        self.state = ram.parse_env_state(self.env, frame=self.frame)
        return self.state


def _run_beam_macro(
    sim: _BeamSimSession,
    kind: str,
    direction: str,
    *,
    start_room: int,
    shoot_ok: bool = True,
    allow_gs27: bool = False,
) -> list[np.ndarray]:
    acts: list[np.ndarray] = []

    def _do(*btns: str) -> None:
        if allow_gs27:
            for _ in range(130):
                if int(sim.state.game_state) != 27:
                    break
                a0 = idle_action()
                acts.append(a0)
                sim.step(a0)
        a = buttons(*btns) if btns else idle_action()
        acts.append(a)
        sim.step(a)

    opp = "LEFT" if direction == "RIGHT" else "RIGHT"

    def _ok_gs() -> bool:
        gs = int(sim.state.game_state)
        if allow_gs27:
            return gs not in ram.GS_DEAD and int(sim.state.room_id) == start_room
        return gs == ram.GS_ORDINARY

    if kind == "walk_shoot":
        for i in range(14):
            if not _ok_gs():
                break
            _do(direction, "B", "X") if (shoot_ok and i % 4 == 0) else _do(direction, "B")
    elif kind == "walk_slow":
        for i in range(10):
            if not _ok_gs():
                break
            _do(direction, "X") if (shoot_ok and i % 4 == 0) else _do(direction)
    elif kind == "step_back":
        for _ in range(8):
            if not _ok_gs():
                break
            _do(opp)
    elif kind == "run":
        for i in range(8):
            if not _ok_gs():
                break
            _do(direction, "B", "X") if (shoot_ok and i == 0) else _do(direction, "B")
    elif kind == "run_s":
        for _ in range(4):
            if not _ok_gs():
                break
            _do(direction, "B")
    elif kind.startswith("j"):
        hold = int(kind[1:])
        if _u16(sim, _ADDR_VERT_DIR) == 0:
            _do(direction, "B", "X") if shoot_ok else _do(direction, "B")
        for _ in range(hold):
            if not _ok_gs():
                break
            _do("A", direction, "B")
        for _ in range(48):
            if not _ok_gs() or _u16(sim, _ADDR_VERT_DIR) == 0:
                break
            _do(direction, "B")
    elif kind.startswith("hop_"):
        _, h_str, mode = kind.split("_")
        hold = int(h_str)
        if _u16(sim, _ADDR_VERT_DIR) == 0:
            _do(direction, "B") if mode == "run" else _do(direction)
        for i in range(hold):
            if not _ok_gs():
                break
            if mode == "run":
                _do("A", direction, "B", *(["X"] if (shoot_ok and i == hold - 1) else []))
            else:
                _do("A", direction)
        for i in range(38):
            if not _ok_gs() or _u16(sim, _ADDR_VERT_DIR) == 0:
                break
            if mode == "brake" and i >= 8:
                _do()
            elif mode == "run":
                _do(direction, "B", *(["X"] if (shoot_ok and i % 8 == 0) else []))
            else:
                _do(direction, *(["X"] if (shoot_ok and i % 8 == 0) else []))
    return acts


def _clean_macro_beam(
    session: Any,
    *,
    start_room: int,
    direction: str,
    goal_fn: Callable[[ram.SuperMetroidState], bool],
    score_fn: Callable[[ram.SuperMetroidState], float],
    macros: tuple[str, ...],
    beam_width: int = 8,
    max_depth: int = 24,
    shoot_ok: bool = True,
    avoid_y_ge: int | None = None,
    allow_gs27: bool = False,
    kx: int = 12,
    ky: int = 16,
    deadline: float | None = None,
    max_wall_s: float = 5.5,
) -> tuple[bool, int]:
    """Clean macro beam search over real SNES inputs, replaying winning sequence onto session."""
    env = getattr(session, "env", None)
    if env is None or is_live_guarded_env(env) or not hasattr(env, "em"):
        return False, 0
    if _deadline_exceeded(deadline):
        return False, 0

    t0 = time.monotonic()
    hard_limit = t0 + max_wall_s
    if deadline is not None:
        hard_limit = min(hard_limit, float(deadline) - 0.35)
    if time.monotonic() >= hard_limit:
        return False, 0

    root_snap = env.em.get_state()
    f0 = int(getattr(session, "frame", 0))
    st0 = _sync(session)
    frontier: list[tuple[float, Any, list[np.ndarray]]] = [(score_fn(st0), root_snap, [])]
    seen: dict[tuple[int, int, int], float] = {}
    sim = _BeamSimSession(env)
    win_acts: list[np.ndarray] | None = None

    for _ in range(max_depth):
        if time.monotonic() >= hard_limit:
            break
        nxt: list[tuple[float, Any, list[np.ndarray]]] = []
        for _, snap, acts in frontier:
            if time.monotonic() >= hard_limit:
                break
            for mk in macros:
                env.em.set_state(snap)
                sim.state = ram.parse_env_state(env)
                na = _run_beam_macro(
                    sim,
                    mk,
                    direction,
                    start_room=start_room,
                    shoot_ok=shoot_ok,
                    allow_gs27=allow_gs27,
                )
                st = sim.state
                if int(st.game_state) in ram.GS_DEAD or _eff_hp(st) <= 0:
                    continue
                if int(st.room_id) == ROOM_LANDING_SITE and start_room != ROOM_LANDING_SITE:
                    continue
                if avoid_y_ge is not None and int(st.room_id) == start_room and int(st.samus_y) >= avoid_y_ge:
                    continue
                tot = acts + na
                if goal_fn(st):
                    win_acts = tot
                    break
                sc = score_fn(st)
                key = (int(st.samus_x) // kx, int(st.samus_y) // ky, _u16(sim, _ADDR_VERT_DIR))
                if seen.get(key, -1e9) < sc:
                    seen[key] = sc
                    nxt.append((sc, env.em.get_state(), tot))
            if win_acts is not None:
                break
        if win_acts is not None or not nxt:
            break
        nxt.sort(key=lambda item: item[0], reverse=True)
        frontier = nxt[:beam_width]

    env.em.set_state(root_snap)
    session.frame = f0
    _sync(session)
    if win_acts is None:
        return False, 0
    for a in win_acts:
        session.step(a, "ig_beam_replay")
    return True, len(win_acts)


# ---------------------------------------------------------------------------
# Room Solver A: Mt. Everest (0xD0B9) Unified Suitless Hub (21/21 baseline fails)
# ---------------------------------------------------------------------------


def _mte_walk_to(session: Any, tx: int, max_f: int = 320, shoot_every: int = 0) -> tuple[bool, int]:
    used = 0
    for f in range(max_f):
        if _u16(session, ram.ADDR_GAME_STATE) in ram.GS_DEAD:
            return False, used
        x = int(session.state.samus_x)
        if abs(x - tx) <= 3:
            return True, used
        d = "RIGHT" if x < tx else "LEFT"
        if shoot_every and f % shoot_every == 0:
            _step(session, d, "X", reason="ig_mte_walk_shoot")
        else:
            _step(session, d, reason="ig_mte_walk")
        used += 1
    return abs(int(session.state.samus_x) - tx) <= 10, used


def _mte_grapple_to(
    session: Any,
    direction: str,
    stop_fn: Callable[[int, int], bool],
    *,
    max_f: int = 900,
    min_y_up: int = 125,
    min_sw: int = 16,
    max_sw: int = 44,
) -> tuple[bool, int]:
    _, fw = _select_item(session, skills.WEAPON_GRAPPLE)
    used = fw
    prev_a = False
    swing_t = 0
    for _ in range(max_f):
        st = session.state
        if int(st.game_state) in ram.GS_DEAD or int(st.room_id) != ROOM_MT_EVEREST:
            return False, used
        x, y = int(st.samus_x), int(st.samus_y)
        if stop_fn(x, y):
            return True, used
        vd = _u16(session, _ADDR_VERT_DIR)
        gf = _u16(session, _ADDR_GRAPPLE_FUNC)
        if gf in _GRAPPLE_LATCHED_FUNCS:
            swing_t += 1
            ang = _u16(session, _ADDR_GRAPPLE_ANGLE)
            rel = (swing_t >= min_sw) and (
                (direction == "RIGHT" and 0x1800 <= ang <= 0x6B00)
                or (direction == "LEFT" and 0x9500 <= ang <= 0xE800)
            )
            if rel or swing_t >= max_sw:
                _step(session, direction, reason="ig_mte_g_rel")
                swing_t = 0
            else:
                b = ["X", direction]
                if y > min_y_up:
                    b.append("UP")
                _step(session, *b, reason="ig_mte_g_swing")
        elif gf == _GRAPPLE_EXTENDING:
            _step(session, direction, "R", "X", reason="ig_mte_g_ext")
            prev_a = False
        else:
            swing_t = 0
            want_a = vd == 0 and not prev_a
            if gf == _GRAPPLE_RETRACTING:
                _step(session, direction, "R", *(["A"] if want_a else []), reason="ig_mte_g_rearm")
            else:
                _step(session, direction, "R", "X", *(["A"] if want_a else []), reason="ig_mte_g_fire")
            prev_a = want_a
        used += 1
    return False, used


def _mte_13_5_to_n1_ledge(session: Any) -> tuple[bool, int]:
    """From latched (13,5), resonant-pump LEFT to ang >= 0xA400 and normalize onto n1 ledge."""
    if not is_grapple_latched(session):
        return False, 0
    used = 0
    prev_ang = _u16(session, _ADDR_GRAPPLE_ANGLE)
    released = False
    for f in range(360):
        if not is_grapple_latched(session):
            released = True
            break
        ang = _u16(session, _ADDR_GRAPPLE_ANGLE)
        dang = _signed_angle_delta(ang, prev_ang)
        prev_ang = ang
        y = int(session.state.samus_y)
        if f >= 90 and 0xA400 <= ang <= 0xEE00 and dang > 0:
            _step(session, "LEFT", reason="ig_mte_13_rel")
            used += 1
            released = True
            break
        if f < 12:
            hdir = "LEFT"
        elif 0x4000 <= ang <= 0xC000:
            hdir = "LEFT" if dang >= 0 else "RIGHT"
        else:
            hdir = "RIGHT" if dang >= 0 else "LEFT"
        b = ["X", hdir]
        if y > 140:
            b.append("UP")
        _step(session, *b, reason="ig_mte_13_pump")
        used += 1
    if not released:
        return False, used
    used += _step_n(
        session,
        160,
        "LEFT",
        stop=lambda: _u16(session, _ADDR_VERT_DIR) == 0 and int(session.state.samus_x) <= 80,
        reason="ig_mte_13_land_n1",
    )
    if int(session.state.samus_y) >= 148:
        used += _step_n(session, 12, "A", "LEFT", reason="ig_mte_13_step_hop")
        used += _step_n(
            session,
            45,
            "LEFT",
            stop=lambda: _u16(session, _ADDR_VERT_DIR) == 0,
            reason="ig_mte_13_step_land",
        )
    used += _step_n(
        session,
        40,
        "RIGHT",
        stop=lambda: int(session.state.samus_x) >= 50,
        reason="ig_mte_13_norm_50",
    )
    used += _step_n(session, 4, reason="ig_mte_13_settle")
    return int(session.state.samus_x) <= 145 and int(session.state.samus_y) <= 165, used


def _mte_land_on_n9_from_left(session: Any) -> tuple[bool, int]:
    """From n1 or latched (13,5), grapple RIGHT to (35,5)/(44,5) and drop onto n9 (39,12)."""
    _, fw = _select_item(session, skills.WEAPON_GRAPPLE)
    used = fw
    if is_grapple_latched(session) and _u16(session, _ADDR_GRAPPLE_TIP_X) <= 240:
        used += _step_n(
            session,
            50,
            "X",
            "UP",
            "RIGHT",
            stop=lambda: int(session.state.samus_y) <= 145,
            reason="ig_mte_13_pull_r",
        )
    ok, fg = _mte_grapple_to(
        session,
        "RIGHT",
        lambda x, y: _u16(session, _ADDR_GRAPPLE_TIP_X) >= 550 and is_grapple_latched(session),
        max_f=700,
        min_y_up=125,
        min_sw=16,
        max_sw=44,
    )
    used += fg
    if not ok:
        return False, used
    prev_ang = _u16(session, _ADDR_GRAPPLE_ANGLE)
    prev_x = int(session.state.samus_x)
    released = False
    for fs in range(260):
        if not is_grapple_latched(session):
            break
        x, y = int(session.state.samus_x), int(session.state.samus_y)
        vx_est = x - prev_x
        prev_x = x
        ang = _u16(session, _ADDR_GRAPPLE_ANGLE)
        dang = _signed_angle_delta(ang, prev_ang)
        prev_ang = ang
        gl = _u16(session, _ADDR_GRAPPLE_LEN)
        if fs >= 12 and 624 <= x <= 652 and y <= 168 and abs(vx_est) <= 2:
            _step(session, reason="ig_mte_n9_rel")
            used += 1
            released = True
            break
        if fs < 15:
            hdir = "LEFT" if x > 638 else "RIGHT"
        elif 0x4000 <= ang <= 0xC000:
            hdir = "LEFT" if dang >= 0 else "RIGHT"
        else:
            hdir = "RIGHT" if dang >= 0 else "LEFT"
        b = ["X", hdir]
        if gl < 0x52:
            b.append("DOWN")
        _step(session, *b, reason="ig_mte_n9_pump")
        used += 1
    if not released:
        return False, used
    for _ in range(95):
        cx, cy = int(session.state.samus_x), int(session.state.samus_y)
        if _u16(session, _ADDR_VERT_DIR) == 0 and 615 <= cx <= 660 and 158 <= cy <= 182:
            return True, used
        if cy > 210:
            return False, used
        if cx > 640:
            _step(session, "LEFT", reason="ig_mte_n9_air_l")
        elif cx < 634:
            _step(session, "RIGHT", reason="ig_mte_n9_air_r")
        else:
            _step(session, reason="ig_mte_n9_air")
        used += 1
    return _u16(session, _ADDR_VERT_DIR) == 0 and 158 <= int(session.state.samus_y) <= 182, used


def _mte_n9_to_n4(session: Any, *, lock_color: str | None = None) -> tuple[bool, int]:
    """From n9 (39,12): chain (44,5)->(56,5)->(68,6)->(79,5) resonant pump -> n4 door."""
    _, fw = _select_item(session, skills.WEAPON_GRAPPLE)
    used = fw
    _, fw2 = _mte_walk_to(session, 644, 55)
    used += fw2
    used += _step_n(session, 3, "RIGHT", reason="ig_mte_n4_face")
    for _ in range(30):
        _step(session, "R", "X", reason="ig_mte_n4_latch0")
        used += 1
        if is_grapple_latched(session):
            break
    if not is_grapple_latched(session):
        return False, used
    prev_ang = _u16(session, _ADDR_GRAPPLE_ANGLE)
    swing_t = 0
    last_tx = 0
    for _ in range(1100):
        st = session.state
        if int(st.game_state) in ram.GS_DEAD or int(st.room_id) != ROOM_MT_EVEREST:
            break
        x, y = int(st.samus_x), int(st.samus_y)
        if x >= 1415 and y <= 170 and not is_grapple_latched(session):
            ok_d, fd = _finish_door_walk(
                session, ROOM_MT_EVEREST, "RIGHT", lock_color=lock_color, hop_y_ge=150
            )
            return ok_d, used + fd
        gf = _u16(session, _ADDR_GRAPPLE_FUNC)
        if gf in _GRAPPLE_LATCHED_FUNCS:
            tx = _u16(session, _ADDR_GRAPPLE_TIP_X)
            if abs(tx - last_tx) > 8:
                last_tx = tx
                swing_t = 0
                prev_ang = _u16(session, _ADDR_GRAPPLE_ANGLE)
            swing_t += 1
            ang = _u16(session, _ADDR_GRAPPLE_ANGLE)
            dang = _signed_angle_delta(ang, prev_ang)
            prev_ang = ang
            on_last = tx >= 1250
            rel_ang = 0x5700 if on_last else 0x5800
            min_st = 140 if on_last else 20
            if swing_t >= min_st and 0x1000 <= ang <= rel_ang and dang < 0:
                _step(session, "RIGHT", reason="ig_mte_n4_rel")
                used += 1
                swing_t = 0
                if on_last:
                    used += _step_n(
                        session,
                        120,
                        "RIGHT",
                        stop=lambda: _u16(session, _ADDR_VERT_DIR) == 0 and int(session.state.samus_x) >= 1415,
                        reason="ig_mte_n4_coast_land",
                    )
                    if int(session.state.samus_x) >= 1415 and int(session.state.samus_y) <= 175:
                        ok_d, fd = _finish_door_walk(
                            session, ROOM_MT_EVEREST, "RIGHT", lock_color=lock_color, hop_y_ge=150
                        )
                        return ok_d, used + fd
            else:
                if swing_t < 10:
                    hdir = "RIGHT"
                elif 0x4000 <= ang <= 0xC000:
                    hdir = "LEFT" if dang >= 0 else "RIGHT"
                else:
                    hdir = "RIGHT" if dang >= 0 else "LEFT"
                b = ["X", hdir]
                if not on_last and y > 145:
                    b.append("UP")
                _step(session, *b, reason="ig_mte_n4_pump")
                used += 1
        elif gf == _GRAPPLE_EXTENDING:
            _step(session, "RIGHT", "R", "X", reason="ig_mte_n4_ext")
            used += 1
        else:
            swing_t = 0
            if gf == _GRAPPLE_RETRACTING:
                _step(session, "RIGHT", "R", reason="ig_mte_n4_rearm")
            else:
                _step(session, "RIGHT", "R", "X", reason="ig_mte_n4_fire")
            used += 1
    return False, used


def _mte_n9_to_n5(session: Any, *, lock_color: str | None = None) -> tuple[bool, int]:
    """From n9 (39,12): open ceiling cap (n5) and Spring Ball jump straight up through ceiling."""
    used = _select_door_weapon(session, lock_color)
    _, fw = _mte_walk_to(session, 636, 45)
    used += fw
    for f in range(40):
        if f < 22:
            if f % 4 == 0:
                _step(session, "A", "UP", "X", reason="ig_mte_n5_shoot")
            else:
                _step(session, "A", "UP", reason="ig_mte_n5_jump")
        else:
            _step(session, "UP", reason="ig_mte_n5_rise")
        used += 1
    used += _step_n(session, 60, stop=lambda: _u16(session, _ADDR_VERT_DIR) == 0, reason="ig_mte_n5_land")
    _, fw2 = _mte_walk_to(session, 638, 30)
    used += fw2
    f0 = int(getattr(session, "frame", 0))
    hcs.perform_midair_spring_ball_jump(
        session,
        (640, 8),
        target_y=16,
        jump_hold_frames=22,
        unmorph_near_target=False,
        max_frames=340,
    )
    used += max(0, int(getattr(session, "frame", f0)) - f0)
    if _in_door_or_exited(session, ROOM_MT_EVEREST):
        ok_w, fw3 = _wait_room_exit(session, ROOM_MT_EVEREST)
        return ok_w, used + fw3
    used += _step_n(session, 30, "UP", reason="ig_mte_n5_nudge")
    if _in_door_or_exited(session, ROOM_MT_EVEREST):
        ok_w, fw3 = _wait_room_exit(session, ROOM_MT_EVEREST)
        return ok_w, used + fw3
    return False, used


def _mte_peak2_to_n6(session: Any) -> tuple[bool, int]:
    """From Peak 2 (~476): morph into r41 tunnel, lay PB to kill Samus Eater + open n6 cap, roll LEFT."""
    _, fu = _unmorph_to_standing(session)
    used = fu
    _, fw = _mte_walk_to(session, 430, 180)
    used += fw
    used += _step_n(session, 30, stop=lambda: _u16(session, _ADDR_VERT_DIR) == 0, reason="ig_mte_n6_settle")
    ok_m, fm = _morph_on_ground(session)
    used += fm
    if not ok_m:
        return False, used
    used += _step_n(session, 28, "A", "LEFT", reason="ig_mte_n6_hop")
    used += _step_n(
        session,
        140,
        "LEFT",
        stop=lambda: int(session.state.samus_x) <= 338 and int(session.state.samus_y) >= 655,
        reason="ig_mte_n6_roll",
    )
    if not (640 <= int(session.state.samus_y) <= 685):
        return False, used
    _, fpb = _select_item(session, skills.WEAPON_POWER_BOMB)
    used += fpb
    _step(session, "X", reason="ig_mte_n6_pb")
    used += 1
    used += _step_n(session, 75, reason="ig_mte_n6_pb_wait")
    for _ in range(180):
        if _in_door_or_exited(session, ROOM_MT_EVEREST):
            ok_w, fw2 = _wait_room_exit(session, ROOM_MT_EVEREST, "LEFT")
            return ok_w, used + fw2
        if _u16(session, ram.ADDR_GAME_STATE) in ram.GS_DEAD:
            return False, used
        _step(session, "LEFT", reason="ig_mte_n6_exit")
        used += 1
    return False, used


def _mte_peak0_to_peak2(session: Any) -> tuple[bool, int]:
    _, fu = _unmorph_to_standing(session)
    used = fu
    if int(session.state.samus_x) > 985:
        _, fw = _mte_walk_to(session, 985, max_f=280)
        used += fw
    f0 = int(getattr(session, "frame", 0))
    hcs.perform_midair_spring_ball_jump(
        session,
        (780, 620),
        target_y=640,
        direction="LEFT",
        jump_hold_frames=22,
        unmorph_near_target=True,
        max_frames=360,
    )
    used += max(0, int(getattr(session, "frame", f0)) - f0)
    used += _step_n(session, 120, "LEFT", stop=lambda: _u16(session, _ADDR_VERT_DIR) == 0, reason="ig_mte_p1_land")
    if int(session.state.samus_y) > 775:
        return False, used
    _, fu2 = _unmorph_to_standing(session)
    used += fu2
    _, fw2 = _mte_walk_to(session, 725, max_f=260)
    used += fw2
    f1 = int(getattr(session, "frame", 0))
    hcs.perform_midair_spring_ball_jump(
        session,
        (560, 520),
        target_y=540,
        direction="LEFT",
        jump_hold_frames=24,
        unmorph_near_target=True,
        max_frames=360,
    )
    used += max(0, int(getattr(session, "frame", f1)) - f1)
    used += _step_n(session, 120, "LEFT", stop=lambda: _u16(session, _ADDR_VERT_DIR) == 0, reason="ig_mte_p2_land")
    _, fu3 = _unmorph_to_standing(session)
    used += fu3
    _, fw3 = _mte_walk_to(session, 476, max_f=220)
    used += fw3
    ok = 420 <= int(session.state.samus_x) <= 560 and int(session.state.samus_y) <= 610
    return ok, used


def _mte_peak2_to_latch_13_5(session: Any) -> tuple[bool, int]:
    _, fu = _unmorph_to_standing(session)
    used = fu
    _, fw = _mte_walk_to(session, 476, max_f=180)
    used += fw
    f0 = int(getattr(session, "frame", 0))
    hcs.perform_midair_spring_ball_jump(
        session,
        (280, 390),
        target_y=390,
        direction="LEFT",
        jump_hold_frames=24,
        unmorph_near_target=True,
        max_frames=360,
    )
    used += max(0, int(getattr(session, "frame", f0)) - f0)
    used += _step_n(session, 120, "LEFT", stop=lambda: _u16(session, _ADDR_VERT_DIR) == 0, reason="ig_mte_n11_land")
    if int(session.state.samus_y) > 465:
        return False, used
    _, fu2 = _unmorph_to_standing(session)
    used += fu2
    _, fg = _select_item(session, skills.WEAPON_GRAPPLE)
    used += fg
    _, fw2 = _mte_walk_to(session, 295, max_f=240)
    used += fw2
    f1 = int(getattr(session, "frame", 0))
    hcs.perform_midair_spring_ball_jump(
        session,
        (216, 185),
        target_y=200,
        steer_x=216,
        jump_hold_frames=24,
        unmorph_near_target=True,
        max_frames=360,
    )
    used += max(0, int(getattr(session, "frame", f1)) - f1)
    if int(session.state.pose) in _MORPH_ALL_POSES:
        used += _step_n(
            session,
            10,
            "UP",
            stop=lambda: int(session.state.pose) not in _MORPH_ALL_POSES,
            reason="ig_mte_unm1",
        )
        used += _step_n(session, 2, reason="ig_mte_unm_gap")
        used += _step_n(
            session,
            8,
            "UP",
            stop=lambda: int(session.state.pose) in _STAND_REST_POSES,
            reason="ig_mte_unm2",
        )
    for _ in range(75):
        if is_grapple_latched(session):
            return True, used
        gf = _u16(session, _ADDR_GRAPPLE_FUNC)
        if gf == _GRAPPLE_RETRACTING:
            _step(session, "UP", reason="ig_mte_13_rst")
        else:
            _step(session, "UP", "X", reason="ig_mte_13_up")
        used += 1
    return is_grapple_latched(session), used


def _mte_floor_door_exit(session: Any, target_x: int) -> tuple[bool, int]:
    _, fu = _unmorph_to_standing(session)
    used = fu
    _, fb = _select_item(session, skills.WEAPON_BEAM)
    used += fb
    _, fw = _mte_walk_to(session, target_x, max_f=450, shoot_every=10)
    used += fw
    used += _step_n(session, 20, stop=lambda: _u16(session, _ADDR_VERT_DIR) == 0, reason="ig_mte_fl_settle")
    ok_m, fm = _morph_on_ground(session)
    used += fm
    if not ok_m:
        return False, used
    for _ in range(2):
        _step(session, "X", reason="ig_mte_fl_bomb")
        used += 1
        for _ in range(110):
            if _in_door_or_exited(session, ROOM_MT_EVEREST):
                ok_w, fw2 = _wait_room_exit(session, ROOM_MT_EVEREST)
                return ok_w, used + fw2
            if _u16(session, ram.ADDR_GAME_STATE) in ram.GS_DEAD:
                return False, used
            dx = target_x - int(session.state.samus_x)
            if abs(dx) > 6:
                _step(session, "RIGHT" if dx > 0 else "LEFT", reason="ig_mte_fl_rec")
            else:
                _step(session, reason="ig_mte_fl_wait")
            used += 1
    return False, used


def solve_mt_everest_suitless_hub(
    session: Any,
    *,
    from_node: int,
    to_node: int,
    lock_color: str | None = None,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Mt. Everest (0xD0B9) unified suitless hub solver (all 21 Insane+ baseline edges).

    Handles suitless underwater Spring Ball climbs from bottom doors (n2, n3),
    floor-cap bomb drops (n2<->n3), Peak 2 PB-morph tunnel exit (n6), resonant
    Grapple pendulum swings across (13,5) <-> n1 <-> n9 <-> (44..79,5) -> n4,
    and n9 ceiling Spring Ball jump -> n5.
    """
    if _deadline_exceeded(deadline):
        return False, 0, "deadline"
    st = _sync(session)
    if int(st.room_id) != ROOM_MT_EVEREST:
        return False, 0, f"wrong_room:{hex(int(st.room_id))}"
    if from_node not in (1, 2, 3, 5) or to_node not in (1, 2, 3, 4, 5, 6) or from_node == to_node:
        return False, 0, f"unsupported_edge:n{from_node}->n{to_node}"
    # Require Grapple for upper horizontal swings; SpringBall+Morph for lower/n5 climbs.
    if to_node in (1, 4) and from_node in (1, 5) and not bool(st.grapple):
        return False, 0, "missing_grapple"
    if from_node in (2, 3) and not (bool(st.morph_ball) and bool(st.spring_ball)):
        return False, 0, "missing_spring_ball"

    frames = 0
    if from_node != 2:
        frames += _step_n(session, 60, stop=lambda: _u16(session, _ADDR_VERT_DIR) == 0, reason="ig_mte_init")

    if from_node == 5:
        if to_node == 1:
            _, fg0 = _select_item(session, skills.WEAPON_GRAPPLE)
            frames += fg0
            ok_g, fg = _mte_grapple_to(
                session, "LEFT", lambda x, y: x <= 125 and y <= 200, max_f=650, min_y_up=115, min_sw=18, max_sw=44
            )
            frames += fg
            if not ok_g:
                return False, frames, "mte_n5_n1_grapple_failed"
            if is_grapple_latched(session):
                _step(session, "LEFT", reason="ig_mte_n1_det")
                frames += 1
            ok_d, fd = _finish_door_walk(session, ROOM_MT_EVEREST, "LEFT", lock_color=lock_color, hop_y_ge=150)
            frames += fd
            return ok_d, frames, "mte_hub_n5_n1"
        if to_node == 4:
            ok_d, fd = _mte_n9_to_n4(session, lock_color=lock_color)
            frames += fd
            return ok_d, frames, "mte_hub_n5_n4"
        if to_node == 6:
            frames += _step_n(session, 90, "LEFT", stop=lambda: int(session.state.samus_x) <= 530, reason="ig_mte_d9_off")
            landed = False
            for _ in range(300):
                x, y = int(session.state.samus_x), int(session.state.samus_y)
                if _u16(session, _ADDR_VERT_DIR) == 0 and 425 <= x <= 535 and 550 <= y <= 595:
                    landed = True
                    break
                if x > 490:
                    _step(session, "LEFT", reason="ig_mte_d9_l")
                elif x < 470:
                    _step(session, "RIGHT", reason="ig_mte_d9_r")
                else:
                    _step(session, reason="ig_mte_d9_f")
                frames += 1
            if not landed:
                return False, frames, "mte_n5_p2_drop_failed"
            ok_6, f6 = _mte_peak2_to_n6(session)
            frames += f6
            return ok_6, frames, "mte_hub_n5_n6"
        return False, frames, f"mte_unhandled_n5_n{to_node}"

    if from_node == 1:
        if to_node == 6:
            ok_g, fg = _mte_grapple_to(
                session, "RIGHT", lambda x, y: x >= 460 and is_grapple_latched(session), max_f=450, min_y_up=125
            )
            frames += fg
            if not ok_g:
                return False, frames, "mte_n1_p2_grapple_failed"
            _step(session, reason="ig_mte_1p2_rel")
            frames += 1
            landed = False
            for _ in range(300):
                x, y = int(session.state.samus_x), int(session.state.samus_y)
                if _u16(session, _ADDR_VERT_DIR) == 0 and 425 <= x <= 535 and 550 <= y <= 595:
                    landed = True
                    break
                if x > 490:
                    _step(session, "LEFT", reason="ig_mte_1p2_l")
                elif x < 470:
                    _step(session, "RIGHT", reason="ig_mte_1p2_r")
                else:
                    _step(session, reason="ig_mte_1p2_f")
                frames += 1
            if not landed:
                return False, frames, "mte_n1_p2_drop_failed"
            ok_6, f6 = _mte_peak2_to_n6(session)
            frames += f6
            return ok_6, frames, "mte_hub_n1_n6"
        if to_node in (4, 5):
            ok_9, f9 = _mte_land_on_n9_from_left(session)
            frames += f9
            if not ok_9:
                return False, frames, "mte_n1_n9_failed"
            if to_node == 4:
                ok_4, f4 = _mte_n9_to_n4(session, lock_color=lock_color)
                frames += f4
                return ok_4, frames, "mte_hub_n1_n4"
            ok_5, f5 = _mte_n9_to_n5(session, lock_color=lock_color)
            frames += f5
            return ok_5, frames, "mte_hub_n1_n5"
        return False, frames, f"mte_unhandled_n1_n{to_node}"

    # Bottom entries (n2 or n3) -> climb onto Peak 0
    if from_node == 3:
        f0 = int(getattr(session, "frame", 0))
        hcs.perform_midair_spring_ball_jump(
            session, (1100, 770), target_y=795, direction="LEFT", jump_hold_frames=22, unmorph_near_target=True
        )
        frames += max(0, int(getattr(session, "frame", f0)) - f0)
        frames += _step_n(session, 80, "LEFT", stop=lambda: _u16(session, _ADDR_VERT_DIR) == 0, reason="ig_mte_3p0")
        if int(session.state.samus_y) > 825:
            return False, frames, "mte_n3_p0_failed"
        if to_node == 2:
            _, fu = _unmorph_to_standing(session)
            frames += fu
            frames += _step_n(session, 240, "LEFT", stop=lambda: int(session.state.samus_y) >= 920, reason="ig_mte_drop_n2")
            frames += _step_n(session, 60, stop=lambda: _u16(session, _ADDR_VERT_DIR) == 0, reason="ig_mte_drop_l2")
            ok_2, f2 = _mte_floor_door_exit(session, 384)
            frames += f2
            return ok_2, frames, "mte_hub_n3_n2"
    else:  # from_node == 2
        _, fb = _select_item(session, skills.WEAPON_BEAM)
        frames += fb
        _, fw = _mte_walk_to(session, 894, max_f=460, shoot_every=6)
        frames += fw
        for _ in range(4):
            _step(session, "RIGHT", "X", reason="ig_mte_2p0_ice")
            frames += 1
            frames += _step_n(session, 3, "RIGHT", reason="ig_mte_2p0_ice_gap")
        _, fw2 = _mte_walk_to(session, 894, max_f=60)
        frames += fw2
        f0 = int(getattr(session, "frame", 0))
        hcs.perform_midair_spring_ball_jump(
            session, (894, 745), target_y=765, steer_x=894, jump_hold_frames=22, unmorph_near_target=True, max_frames=360
        )
        frames += max(0, int(getattr(session, "frame", f0)) - f0)
        frames += _step_n(
            session,
            90,
            "RIGHT",
            stop=lambda: _u16(session, _ADDR_VERT_DIR) == 0 and int(session.state.samus_x) >= 945,
            reason="ig_mte_2p0_land",
        )
        if int(session.state.samus_y) > 825:
            return False, frames, "mte_n2_p0_failed"
        if to_node == 3:
            _, fu = _unmorph_to_standing(session)
            frames += fu
            frames += _step_n(session, 240, "RIGHT", stop=lambda: int(session.state.samus_y) >= 920, reason="ig_mte_drop_n3")
            frames += _step_n(session, 60, stop=lambda: _u16(session, _ADDR_VERT_DIR) == 0, reason="ig_mte_drop_l3")
            ok_3, f3 = _mte_floor_door_exit(session, 1152)
            frames += f3
            return ok_3, frames, "mte_hub_n2_n3"

    # Shared Peak 0 -> Peak 2 -> n6 / (13,5) -> n1 -> n9 -> n4 / n5
    ok_p2, fp2 = _mte_peak0_to_peak2(session)
    frames += fp2
    if not ok_p2:
        return False, frames, "mte_p0_p2_failed"
    if to_node == 6:
        ok_6, f6 = _mte_peak2_to_n6(session)
        frames += f6
        return ok_6, frames, f"mte_hub_n{from_node}_n6"
    if not bool(session.state.grapple):
        return False, frames, "missing_grapple_upper"
    ok_13, f13 = _mte_peak2_to_latch_13_5(session)
    frames += f13
    if not ok_13:
        return False, frames, "mte_p2_13_5_failed"
    ok_l1, fl1 = _mte_13_5_to_n1_ledge(session)
    frames += fl1
    if not ok_l1:
        return False, frames, "mte_13_5_n1_failed"
    if to_node == 1:
        ok_d, fd = _finish_door_walk(session, ROOM_MT_EVEREST, "LEFT", lock_color=lock_color, hop_y_ge=150)
        frames += fd
        return ok_d, frames, f"mte_hub_n{from_node}_n1"
    ok_9, f9 = _mte_land_on_n9_from_left(session)
    frames += f9
    if not ok_9:
        return False, frames, "mte_n1_n9_failed"
    if to_node == 4:
        ok_4, f4 = _mte_n9_to_n4(session, lock_color=lock_color)
        frames += f4
        return ok_4, frames, f"mte_hub_n{from_node}_n4"
    ok_5, f5 = _mte_n9_to_n5(session, lock_color=lock_color)
    frames += f5
    return ok_5, frames, f"mte_hub_n{from_node}_n5"


# ---------------------------------------------------------------------------
# Room Solver B: Etecoon Energy Tank Room (0xA011) (7/7 baseline fails)
# ---------------------------------------------------------------------------


def solve_etecoon_n1_to_n4(
    session: Any,
    *,
    lock_color: str | None = None,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Etecoon (0xA011) n1 -> n4: drop c7..9, morph r28 tunnel, clean macro beam across Beetoms."""
    if _deadline_exceeded(deadline):
        return False, 0, "deadline"
    st = _sync(session)
    if int(st.room_id) != ROOM_ETECOON_ETANK:
        return False, 0, f"wrong_room:{hex(int(st.room_id))}"
    if not bool(st.morph_ball):
        return False, 0, "missing_morph"

    frames = 0
    frames += _step_n(session, 20, stop=lambda: _u16(session, _ADDR_VERT_DIR) == 0, reason="ig_et14_settle")
    for _ in range(180):
        x, y = int(session.state.samus_x), int(session.state.samus_y)
        if y >= 400 and _u16(session, _ADDR_VERT_DIR) == 0:
            break
        if x < 126:
            _step(session, "RIGHT", reason="ig_et14_drop_r")
        elif x > 144:
            _step(session, "LEFT", reason="ig_et14_drop_l")
        else:
            _step(session, reason="ig_et14_drop")
        frames += 1
    frames += _step_n(session, 50, "RIGHT", stop=lambda: int(session.state.samus_x) >= 154, reason="ig_et14_tun_app")
    ok_m, fm = _morph_on_ground(session)
    frames += fm
    if not ok_m:
        return False, frames, "et14_morph_failed"
    frames += _step_n(session, 220, "RIGHT", stop=lambda: int(session.state.samus_x) >= 415, reason="ig_et14_tun_roll")
    _, fu = _unmorph_to_standing(session)
    frames += fu
    _, fb = _select_item(session, skills.WEAPON_BEAM)
    frames += fb

    ok_b, fb2 = _clean_macro_beam(
        session,
        start_room=ROOM_ETECOON_ETANK,
        direction="RIGHT",
        goal_fn=lambda s: int(s.room_id) != ROOM_ETECOON_ETANK
        or int(s.game_state) in (9, 10, 11)
        or int(s.samus_x) >= 1235,
        score_fn=lambda s: float(int(s.samus_x)) + 4.0 * float(_eff_hp(s)),
        macros=("walk_shoot", "hop_8_run", "hop_14_run", "hop_18_run", "hop_10_walk"),
        beam_width=6,
        max_depth=26,
        shoot_ok=True,
        kx=16,
        ky=16,
        deadline=deadline,
        max_wall_s=4.5,
    )
    frames += fb2
    if not ok_b:
        return False, frames, "et14_beam_failed"
    ok_d, fd = _finish_door_walk(session, ROOM_ETECOON_ETANK, "RIGHT", lock_color=lock_color, hop_y_ge=404)
    frames += fd
    return ok_d, frames, "etecoon_n1_n4_ok" if ok_d else "et14_door_failed"


def solve_etecoon_beetom_xray_clip(
    session: Any,
    *,
    from_node: int,
    to_node: int,
    goal_kind: str = "door",
    lock_color: str | None = None,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Etecoon (0xA011) n3/n4 -> n1, n2, or n5 (ETank) via Beetom X-Ray Ceiling Clip.

    Carries Beetom #1 left through the r28 hidden tunnel into c7..9, disables
    Wave Beam via Pause so Ice-only freezes the latched Beetom mid-air at
    (128, 289) directly below the r15 crumble ceiling, lands on the frozen
    Beetom, executes X-Ray Stand Up (canXRayStandUp) to embed Samus's head
    above r15, and jumps straight through r15 + r11 into upper Etecoon.
    """
    if _deadline_exceeded(deadline):
        return False, 0, "deadline"
    st = _sync(session)
    if int(st.room_id) != ROOM_ETECOON_ETANK:
        return False, 0, f"wrong_room:{hex(int(st.room_id))}"
    if from_node not in (3, 4) or to_node not in (1, 2, 5):
        return False, 0, f"unsupported_edge:n{from_node}->n{to_node}"
    if not (bool(st.morph_ball) and bool(st.spring_ball) and bool(st.xray) and bool(st.ice_beam)):
        return False, 0, "missing_morph_sb_xray_or_ice"

    frames = 0
    bits0 = _read_item_bits(session)
    frames += _step_n(session, 20, stop=lambda: _u16(session, _ADDR_VERT_DIR) == 0, reason="ig_etbx_settle")

    if from_node == 3:
        if _u16(session, ram.ADDR_EQUIPPED_BEAMS) & 0x0001:
            f0 = int(getattr(session, "frame", 0))
            hgs.disable_equipment_via_pause(session, items=("wave",))
            frames += max(0, int(getattr(session, "frame", f0)) - f0)
        frames += _step_n(session, 90, "RIGHT", stop=lambda: int(session.state.samus_x) >= 136, reason="ig_etbx_n3_r")
        frames += _step_n(
            session,
            60,
            stop=lambda: int(session.state.samus_y) >= 435 and _u16(session, _ADDR_VERT_DIR) == 0,
            reason="ig_etbx_n3_drop",
        )
        ok_m, fm = _morph_on_ground(session)
        frames += fm
        if not ok_m:
            return False, frames, "etbx_n3_morph_failed"
        frames += _step_n(session, 260, "RIGHT", stop=lambda: int(session.state.samus_x) >= 415, reason="ig_etbx_n3_tun")
        _, fu = _unmorph_to_standing(session)
        frames += fu
    else:  # from_node == 4
        _, fb = _select_item(session, skills.WEAPON_BEAM)
        frames += fb
        ok_b, fb2 = _clean_macro_beam(
            session,
            start_room=ROOM_ETECOON_ETANK,
            direction="LEFT",
            goal_fn=lambda s: int(s.room_id) == ROOM_ETECOON_ETANK and int(s.samus_x) <= 520,
            score_fn=lambda s: float(1280 - int(s.samus_x)) + 4.0 * float(_eff_hp(s)),
            macros=("walk_shoot", "hop_8_run", "hop_14_run", "hop_18_run", "hop_10_walk"),
            beam_width=6,
            max_depth=28,
            shoot_ok=False,  # Keep Beetom #1 unfrozen and alive!
            kx=16,
            ky=16,
            deadline=deadline,
            max_wall_s=4.5,
        )
        frames += fb2
        if not ok_b:
            return False, frames, "etbx_n4_beam_failed"
        if _u16(session, ram.ADDR_EQUIPPED_BEAMS) & 0x0001:
            f0 = int(getattr(session, "frame", 0))
            hgs.disable_equipment_via_pause(session, items=("wave",))
            frames += max(0, int(getattr(session, "frame", f0)) - f0)

    # Grab an unfrozen Beetom in [380..580]
    for f in range(260):
        bs = [b for b in _scan_beetoms(session) if 380 <= b[1] <= 580 and b[3] == 0]
        sx, sy = int(session.state.samus_x), int(session.state.samus_y)
        if bs and abs(bs[0][1] - sx) <= 10 and abs(bs[0][2] - sy) <= 20:
            break
        if f < 16 and from_node == 3:
            _step(session, "A", "RIGHT", reason="ig_etbx_hop_b")
        elif bs and sx < bs[0][1]:
            _step(session, "RIGHT", reason="ig_etbx_walk_r")
        elif bs and sx > bs[0][1]:
            _step(session, "LEFT", reason="ig_etbx_walk_l")
        else:
            _step(session, reason="ig_etbx_wait_b")
        frames += 1

    # Carry Beetom left through r28 hidden tunnel into c7..9, hop onto n3 ledge
    frames += _step_n(
        session,
        200,
        "LEFT",
        stop=lambda: int(session.state.samus_x) <= 405
        and int(session.state.samus_y) >= 435
        and _u16(session, _ADDR_VERT_DIR) == 0,
        reason="ig_etbx_ret_app",
    )
    ok_m2, fm2 = _morph_on_ground(session)
    frames += fm2
    if not ok_m2:
        return False, frames, "etbx_ret_morph_failed"
    frames += _step_n(session, 360, "LEFT", stop=lambda: int(session.state.samus_x) <= 134, reason="ig_etbx_ret_tun")
    _, fu2 = _unmorph_to_standing(session)
    frames += fu2
    _, fb3 = _select_item(session, skills.WEAPON_BEAM)
    frames += fb3
    frames += _step_n(session, 20, "A", "LEFT", reason="ig_etbx_ledge_j")
    frames += _step_n(session, 40, "LEFT", stop=lambda: _u16(session, _ADDR_VERT_DIR) == 0, reason="ig_etbx_ledge_l")
    frames += _step_n(session, 45, "RIGHT", stop=lambda: int(session.state.samus_x) >= 104, reason="ig_etbx_ledge_pos")

    # Spring Ball jump + mid-air unmorph + Ice-only DOWN+X freezes Beetom at (128, 289)
    ok_m3, fm3 = _morph_on_ground(session)
    frames += fm3
    if not ok_m3:
        return False, frames, "etbx_sb_morph_failed"
    for _ in range(19):
        if int(session.state.samus_x) < 134:
            _step(session, "A", "RIGHT", reason="ig_etbx_sb_r")
        else:
            _step(session, "A", reason="ig_etbx_sb_up")
        frames += 1
    _step(session, "A", "UP", reason="ig_etbx_unm1")
    _step(session, "A", reason="ig_etbx_unm2")
    frames += 2
    frames += _step_n(
        session,
        12,
        "A",
        "UP",
        stop=lambda: int(session.state.pose) not in _MORPH_ALL_POSES,
        reason="ig_etbx_unm3",
    )
    frames += _step_n(session, 2, "DOWN", reason="ig_etbx_aim_d")
    _step(session, "DOWN", "X", reason="ig_etbx_freeze")
    frames += 1
    frames += _step_n(session, 5, "DOWN", reason="ig_etbx_freeze_f")

    frozen = [b for b in _scan_beetoms(session) if b[1] <= 240 and b[3] > 0]
    if not frozen:
        return False, frames, "etbx_freeze_missed"
    _, bx, by, _ = frozen[0]

    # Land back on n3 ledge, morph, SB jump cleanly onto top of frozen Beetom
    frames += _step_n(session, 60, "LEFT", stop=lambda: _u16(session, _ADDR_VERT_DIR) == 0, reason="ig_etbx_rel")
    if int(session.state.samus_y) > 410:
        frames += _step_n(session, 20, "A", "LEFT", reason="ig_etbx_rehop")
        frames += _step_n(session, 40, "LEFT", stop=lambda: _u16(session, _ADDR_VERT_DIR) == 0, reason="ig_etbx_reland")
    frames += _step_n(session, 45, "RIGHT", stop=lambda: int(session.state.samus_x) >= 104, reason="ig_etbx_repos")
    ok_m4, fm4 = _morph_on_ground(session)
    frames += fm4
    if not ok_m4:
        return False, frames, "etbx_mount_morph_failed"
    for _ in range(38):
        if int(session.state.samus_y) <= by - 16:
            break
        if int(session.state.samus_x) < bx:
            _step(session, "A", "RIGHT", reason="ig_etbx_mount_r")
        else:
            _step(session, "A", reason="ig_etbx_mount_up")
        frames += 1
    for _ in range(45):
        if _u16(session, _ADDR_VERT_DIR) == 0 and int(session.state.samus_y) <= by - 8:
            break
        dx = bx - int(session.state.samus_x)
        if dx > 2:
            _step(session, "RIGHT", reason="ig_etbx_align_r")
        elif dx < -2:
            _step(session, "LEFT", reason="ig_etbx_align_l")
        else:
            _step(session, reason="ig_etbx_align")
        frames += 1
    if not (_u16(session, _ADDR_VERT_DIR) == 0 and int(session.state.samus_y) <= by - 8):
        return False, frames, "etbx_mount_failed"

    # Unmorph to crouch -> X-Ray Stand Up (canXRayStandUp) -> clip UP through r15 + r11!
    frames += _step_n(
        session,
        10,
        "UP",
        stop=lambda: int(session.state.pose) in (0x27, 0x28, 0x01, 0x02),
        reason="ig_etbx_crouch",
    )
    _, fx = _select_item(session, skills.WEAPON_XRAY)
    frames += fx
    for _ in range(16):
        _step(session, "B", reason="ig_etbx_xray_open")
        frames += 1
        if _u16(session, _ADDR_XRAY_TIME_FROZEN) != 0:
            break
    frames += _step_n(session, 10, "B", reason="ig_etbx_xray_hold")
    opp = "RIGHT" if int(session.state.facing) == ram.FACING_LEFT else "LEFT"
    _step(session, opp, reason="ig_etbx_xray_turn")
    frames += 1
    frames += _step_n(
        session,
        25,
        stop=lambda: _u16(session, _ADDR_XRAY_TIME_FROZEN) == 0,
        reason="ig_etbx_xray_close",
    )
    _step(session, reason="ig_etbx_xray_settle")
    frames += 1

    land_side = "RIGHT" if to_node == 2 else "LEFT"
    if land_side == "LEFT":
        for f in range(60):
            if _u16(session, _ADDR_VERT_DIR) == 0 and int(session.state.samus_y) <= 145:
                break
            if int(session.state.samus_y) <= 138:
                _step(session, "A", "LEFT", reason="ig_etbx_clip_l") if f < 30 else _step(session, "LEFT", reason="ig_etbx_land_l")
            else:
                _step(session, "A", reason="ig_etbx_clip_up")
            frames += 1
    else:
        for f in range(72):
            if _u16(session, _ADDR_VERT_DIR) == 0 and int(session.state.samus_y) <= 145:
                break
            if int(session.state.samus_y) <= 152:
                _step(session, "A", "RIGHT", reason="ig_etbx_clip_r") if f < 34 else _step(session, "RIGHT", reason="ig_etbx_land_r")
            else:
                _step(session, "A", reason="ig_etbx_clip_up")
            frames += 1

    if not (_u16(session, _ADDR_VERT_DIR) == 0 and int(session.state.samus_y) <= 150):
        return False, frames, f"etbx_clip_missed:xy=({session.state.samus_x},{session.state.samus_y})"

    # Finish target: n5 item, n1 left door, or n2 right door
    if to_node == 5 or goal_kind == "item":
        frames += _step_n(
            session,
            100,
            "LEFT",
            stop=lambda: _read_item_bits(session) != bits0,
            reason="ig_etbx_item_walk",
        )
        got = _read_item_bits(session) != bits0
        return got, frames, f"etecoon_beetom_xray_n{from_node}_n5" if got else "etbx_item_missed"

    exit_dir = "LEFT" if to_node == 1 else "RIGHT"
    ok_d, fd = _finish_door_walk(
        session, ROOM_ETECOON_ETANK, exit_dir, lock_color=lock_color, max_frames=360
    )
    frames += fd
    return ok_d, frames, f"etecoon_beetom_xray_n{from_node}_n{to_node}" if ok_d else "etbx_door_failed"


# ---------------------------------------------------------------------------
# Room Solver C: Red Brinstar Fireflea Room (0xA293) (3/3 baseline fails)
# ---------------------------------------------------------------------------


def _fireflea_grapple_cross(session: Any, direction: str, stop_fn: Callable[[int, int], bool], max_f: int = 1050) -> tuple[bool, int]:
    _, fg = _select_item(session, skills.WEAPON_GRAPPLE)
    used = fg
    prev_a = False
    swing_t = 0
    for _ in range(max_f):
        st = session.state
        if int(st.game_state) in ram.GS_DEAD or int(st.room_id) != ROOM_RED_BRINSTAR_FIREFLEA:
            return False, used
        x, y = int(st.samus_x), int(st.samus_y)
        if stop_fn(x, y):
            if is_grapple_latched(session):
                _step(session, direction, reason="ig_ff_g_det")
                used += 1
            used += _step_n(
                session,
                60,
                direction,
                stop=lambda: _u16(session, _ADDR_VERT_DIR) == 0,
                reason="ig_ff_g_land",
            )
            return True, used
        vd = _u16(session, _ADDR_VERT_DIR)
        gf = _u16(session, _ADDR_GRAPPLE_FUNC)
        if gf in _GRAPPLE_LATCHED_FUNCS:
            swing_t += 1
            ang = _u16(session, _ADDR_GRAPPLE_ANGLE)
            rel = (swing_t >= 14) and (
                (direction == "RIGHT" and 0x1800 <= ang <= 0x6C00)
                or (direction == "LEFT" and 0x9400 <= ang <= 0xE800)
            )
            if rel or swing_t >= 34:
                _step(session, direction, reason="ig_ff_g_rel")
                swing_t = 0
            else:
                b = ["X", direction]
                if y > 112:
                    b.append("UP")
                _step(session, *b, reason="ig_ff_g_swing")
        elif gf == _GRAPPLE_EXTENDING:
            _step(session, direction, "R", "X", reason="ig_ff_g_ext")
            prev_a = False
        else:
            swing_t = 0
            want_a = vd == 0 and not prev_a
            if gf == _GRAPPLE_RETRACTING:
                _step(session, direction, "R", *(["A"] if want_a else []), reason="ig_ff_g_rearm")
            else:
                _step(session, direction, "R", "X", *(["A"] if want_a else []), reason="ig_ff_g_fire")
            prev_a = want_a
        used += 1
    return False, used


def solve_fireflea_traversal(
    session: Any,
    *,
    from_node: int,
    to_node: int,
    lock_color: str | None = None,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Red Brinstar Fireflea (0xA293) n1<->n2: Grapple Swing Chain + r11 spike-pillar macro beam."""
    if _deadline_exceeded(deadline):
        return False, 0, "deadline"
    st = _sync(session)
    if int(st.room_id) != ROOM_RED_BRINSTAR_FIREFLEA:
        return False, 0, f"wrong_room:{hex(int(st.room_id))}"
    if (from_node, to_node) not in ((1, 2), (2, 1)):
        return False, 0, f"unsupported_edge:n{from_node}->n{to_node}"
    if not bool(st.grapple):
        return False, 0, "missing_grapple"

    frames = 0
    frames += _step_n(session, 20, stop=lambda: _u16(session, _ADDR_VERT_DIR) == 0, reason="ig_ff_settle")
    ff_macros = ("walk_slow", "hop_5_walk", "hop_8_walk", "hop_11_walk", "hop_14_run", "hop_7_brake", "hop_10_brake")

    if from_node == 1 and to_node == 2:
        ok_g, fg = _fireflea_grapple_cross(session, "RIGHT", lambda x, y: x >= 1500 and y <= 170, max_f=950)
        frames += fg
        if not ok_g:
            return False, frames, "ff_n1_n2_grapple_failed"
        _, fb = _select_item(session, skills.WEAPON_BEAM)
        frames += fb
        ok_b, fb2 = _clean_macro_beam(
            session,
            start_room=ROOM_RED_BRINSTAR_FIREFLEA,
            direction="RIGHT",
            goal_fn=lambda s: int(s.samus_x) >= 1985 and int(s.samus_y) <= 165,
            score_fn=lambda s: float(int(s.samus_x)) + 3.0 * float(_eff_hp(s)),
            macros=ff_macros,
            beam_width=6,
            max_depth=24,
            shoot_ok=False,
            avoid_y_ge=166,
            kx=12,
            ky=16,
            deadline=deadline,
            max_wall_s=4.5,
        )
        frames += fb2
        if not ok_b:
            return False, frames, "ff_n1_n2_pillars_failed"
        ok_d, fd = _finish_door_walk(session, ROOM_RED_BRINSTAR_FIREFLEA, "RIGHT", lock_color=lock_color)
        frames += fd
        return ok_d, frames, "fireflea_n1_n2_ok" if ok_d else "ff_n1_n2_door_failed"

    # from_node == 2 and to_node == 1
    _, fb = _select_item(session, skills.WEAPON_BEAM)
    frames += fb
    ok_b, fb2 = _clean_macro_beam(
        session,
        start_room=ROOM_RED_BRINSTAR_FIREFLEA,
        direction="LEFT",
        goal_fn=lambda s: int(s.samus_x) <= 1538 and int(s.samus_y) <= 165,
        score_fn=lambda s: float(2048 - int(s.samus_x)) + 3.0 * float(_eff_hp(s)),
        macros=ff_macros,
        beam_width=8,
        max_depth=24,
        shoot_ok=False,
        avoid_y_ge=166,
        kx=12,
        ky=16,
        deadline=deadline,
        max_wall_s=5.0,
    )
    frames += fb2
    if not ok_b:
        return False, frames, "ff_n2_n1_pillars_failed"
    ok_g, fg = _fireflea_grapple_cross(session, "LEFT", lambda x, y: x <= 105 and y <= 170, max_f=1050)
    frames += fg
    if not ok_g:
        return False, frames, "ff_n2_n1_grapple_failed"
    ok_d, fd = _finish_door_walk(session, ROOM_RED_BRINSTAR_FIREFLEA, "LEFT", lock_color=lock_color)
    frames += fd
    return ok_d, frames, "fireflea_n2_n1_ok" if ok_d else "ff_n2_n1_door_failed"


# ---------------------------------------------------------------------------
# Room Solver D: Lower Norfair Farming Room (0xB37A) (2/2 baseline fails)
# ---------------------------------------------------------------------------


def solve_ln_farming_heated_crossing(
    session: Any,
    *,
    from_node: int,
    to_node: int,
    lock_color: str | None = None,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Lower Norfair Farming (0xB37A) n1<->n2 suitless heated sprint crossing.

    Uses Auto-Reserve-aware (gs==27) continuous-momentum dash-jump macro beam
    avoiding the r12.5 lava surface (y >= 186) to clear the 3-screen heated room
    on 49+100 HP without Varia or Space Jump.
    """
    if _deadline_exceeded(deadline):
        return False, 0, "deadline"
    st = _sync(session)
    if int(st.room_id) != ROOM_LN_FARMING:
        return False, 0, f"wrong_room:{hex(int(st.room_id))}"
    if (from_node, to_node) not in ((1, 2), (2, 1)):
        return False, 0, f"unsupported_edge:n{from_node}->n{to_node}"

    direction = "RIGHT" if to_node == 2 else "LEFT"
    _, fb = _select_item(session, skills.WEAPON_BEAM)
    frames = fb
    ok_b, fb2 = _clean_macro_beam(
        session,
        start_room=ROOM_LN_FARMING,
        direction=direction,
        goal_fn=lambda s: int(s.room_id) != ROOM_LN_FARMING
        or (
            int(s.room_id) == ROOM_LN_FARMING
            and (
                (direction == "RIGHT" and int(s.samus_x) >= 704 and int(s.samus_y) <= 145)
                or (direction == "LEFT" and int(s.samus_x) <= 60 and int(s.samus_y) <= 145)
            )
        ),
        score_fn=lambda s: (
            float(int(s.samus_x)) if direction == "RIGHT" else float(768 - int(s.samus_x))
        ) * 3.0
        + float(_eff_hp(s)) * 3.2,
        macros=("run_s", "run", "j5", "j9", "j13", "j17"),
        beam_width=6,
        max_depth=24,
        shoot_ok=True,
        avoid_y_ge=186,
        allow_gs27=True,
        kx=16,
        ky=16,
        deadline=deadline,
        max_wall_s=6.5,
    )
    frames += fb2
    if not ok_b:
        return False, frames, f"lnf_n{from_node}_n{to_node}_beam_failed"
    ok_d, fd = _finish_door_walk(
        session,
        ROOM_LN_FARMING,
        direction,
        lock_color=lock_color,
        max_frames=180,
        dash=True,
        allow_gs27=True,
    )
    frames += fd
    return ok_d, frames, f"ln_farming_n{from_node}_n{to_node}_ok" if ok_d else "lnf_door_failed"


# ---------------------------------------------------------------------------
# Dispatcher Entry Points (exact contract for insane_registry.py)
# ---------------------------------------------------------------------------


def _norm_strats(strat_names: Sequence[str]) -> tuple[str, ...]:
    return tuple(str(s).strip().lower() for s in strat_names if str(s).strip())


def can_handle_insane_glitch(
    room_id: int,
    from_node: int | None = None,
    to_node: int | None = None,
    goal_kind: str = "door",
    strat_names: Sequence[str] = (),
) -> bool:
    """Return True if an Insane+ major-glitch solver applies to this room/edge."""
    rid = int(room_id)
    norm = _norm_strats(strat_names)
    if any(any(kw in s for kw in INSANE_GLITCH_STRAT_KEYWORDS) for s in norm):
        return True
    if rid == ROOM_MT_EVEREST:
        return (
            from_node in (None, 7, 8)
            or to_node in (2, 3)
            or (
                from_node in (1, 2, 3, 5)
                and to_node in (1, 2, 3, 4, 5, 6)
                and from_node != to_node
            )
        )
    if rid == ROOM_BOTWOON_HALLWAY:
        return goal_kind == "door"
    if rid == ROOM_BELOW_SPAZER:
        return to_node in (None, 1, 2)
    if rid == ROOM_ETECOON_ETANK:
        return (
            to_node in (None, 1, 2)
            or (from_node == 1 and to_node == 4)
            or (from_node in (3, 4) and to_node in (1, 2, 5))
        )
    if rid == ROOM_HALFIE_CLIMB:
        return to_node in (None, 1)
    if rid == ROOM_RED_BRINSTAR_FIREFLEA:
        return to_node is None or (from_node, to_node) in ((1, 2), (2, 1))
    if rid == ROOM_LN_FARMING:
        return (from_node, to_node) in ((1, 2), (2, 1)) and goal_kind == "door"
    return False


def try_insane_glitch_solver(
    session: Any,
    target_px: tuple[int, int] | None,
    *,
    room_id: int,
    from_node: int | None = None,
    to_node: int | None = None,
    goal_kind: str = "door",
    strat_names: Sequence[str] = (),
    lock_color: str | None = None,
    item_plm_slot: int | None = None,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Dispatch Insane+ major-glitch solvers with bit-exact rollback on miss."""
    del item_plm_slot, jobs
    if _deadline_exceeded(deadline):
        return False, 0, "deadline"
    env = getattr(session, "env", None)
    if env is None:
        return False, 0, "no_rollout_env"

    rid = int(room_id)
    norm = _norm_strats(strat_names)

    def _has(*kws: str) -> bool:
        return any(any(kw in s for kw in kws) for s in norm)

    snap, frame0 = _snapshot(session)

    def _attempt(fn: Callable[[], tuple[bool, int, str]]) -> tuple[bool, int, str]:
        ok, used, det = fn()
        if ok:
            return True, used, det
        _restore(session, snap, frame0)
        return False, 0, det

    # --- Room-specific verified Insane+ major-glitch & RoomGym solvers ---
    if rid == ROOM_MT_EVEREST:
        if _has("super sink"):
            ok, used, det = _attempt(lambda: solve_mt_everest_super_sink(session, deadline=deadline))
            if ok:
                return ok, used, det
        if _has("grapple jump") or from_node in (None, 7, 8):
            if target_px is not None and int(target_px[1]) >= 860:
                ok, used, det = _attempt(lambda: solve_mt_everest_super_sink(session, deadline=deadline))
                if ok:
                    return ok, used, det
            ok, used, det = _attempt(lambda: solve_mt_everest_grapple_jump(session, deadline=deadline))
            if ok:
                return ok, used, det
        if (
            from_node in (1, 2, 3, 5)
            and to_node in (1, 2, 3, 4, 5, 6)
            and from_node != to_node
            and not bool(_sync(session).gravity)
        ):
            ok, used, det = _attempt(
                lambda: solve_mt_everest_suitless_hub(
                    session,
                    from_node=int(from_node),
                    to_node=int(to_node),
                    lock_color=lock_color,
                    deadline=deadline,
                )
            )
            if ok:
                return ok, used, det
        if (target_px is not None and int(target_px[1]) >= 860) or to_node in (2, 3):
            ok, used, det = _attempt(lambda: solve_mt_everest_super_sink(session, deadline=deadline))
            if ok:
                return ok, used, det

    if rid == ROOM_BOTWOON_HALLWAY and (_has("crystal flash", "bomb into") or goal_kind == "door"):
        ok, used, det = _attempt(lambda: solve_botwoon_hallway_bomb_cf_clip(session, deadline=deadline))
        if ok:
            return ok, used, det

    if rid == ROOM_BELOW_SPAZER and (_has("x-ray climb", "xray climb") or to_node in (1, 2)):
        ok, used, det = _attempt(lambda: solve_below_spazer_to_etecoon_xray_climb(session, deadline=deadline))
        if ok:
            return ok, used, det

    if rid == ROOM_ETECOON_ETANK:
        if from_node == 1 and to_node == 4 and goal_kind == "door":
            ok, used, det = _attempt(
                lambda: solve_etecoon_n1_to_n4(session, lock_color=lock_color, deadline=deadline)
            )
            if ok:
                return ok, used, det
        if from_node in (3, 4) and to_node in (1, 2, 5):
            ok, used, det = _attempt(
                lambda: solve_etecoon_beetom_xray_clip(
                    session,
                    from_node=int(from_node),
                    to_node=int(to_node),
                    goal_kind=goal_kind,
                    lock_color=lock_color,
                    deadline=deadline,
                )
            )
            if ok:
                return ok, used, det
        if _has("x-ray climb", "xray climb") or to_node in (1, 2):
            ty = int(target_px[1]) if target_px is not None else 140
            ok, used, det = _attempt(lambda: xray_climb_wall(session, target_y_max=ty, deadline=deadline))
            if ok:
                return ok, used, det

    if rid == ROOM_HALFIE_CLIMB and (_has("grapple teleport", "grapple bomb") or to_node in (None, 1)):
        ok, used, det = _attempt(lambda: solve_halfie_climb_grapple_teleport(session, deadline=deadline))
        if ok:
            return ok, used, det

    if rid == ROOM_RED_BRINSTAR_FIREFLEA:
        if _has("grapple clip") or (target_px is not None and int(target_px[1]) >= 300):
            ok, used, det = _attempt(lambda: solve_fireflea_grapple_floor_clip(session, deadline=deadline))
            if ok:
                return ok, used, det
        if (from_node, to_node) in ((1, 2), (2, 1)) and goal_kind == "door":
            ok, used, det = _attempt(
                lambda: solve_fireflea_traversal(
                    session,
                    from_node=int(from_node),
                    to_node=int(to_node),
                    lock_color=lock_color,
                    deadline=deadline,
                )
            )
            if ok:
                return ok, used, det

    if rid == ROOM_LANDING_SITE and _has("crystal spark"):
        ok, used, det = _attempt(lambda: solve_landing_site_crystal_spark(session, deadline=deadline))
        if ok:
            return ok, used, det

    if rid == ROOM_LN_FARMING:
        if _has("heated crystal flash", "crystal flash"):
            ok, used, det = _attempt(lambda: execute_heated_crystal_flash(session, deadline=deadline))
            if ok:
                return ok, used, det
        if (from_node, to_node) in ((1, 2), (2, 1)) and goal_kind == "door" and not bool(_sync(session).varia):
            ok, used, det = _attempt(
                lambda: solve_ln_farming_heated_crossing(
                    session,
                    from_node=int(from_node),
                    to_node=int(to_node),
                    lock_color=lock_color,
                    deadline=deadline,
                )
            )
            if ok:
                return ok, used, det

    # --- Generic strat-driven Insane+ glitch fallbacks ---
    if _has("x-ray climb", "xray climb"):
        ty = int(target_px[1]) if target_px is not None else max(64, int(session.state.samus_y) - 160)
        return _attempt(lambda: xray_climb_wall(session, target_y_max=ty, deadline=deadline))

    if _has("grapple jump") and is_grapple_jump_active(session):
        ty = int(target_px[1]) if target_px is not None else max(64, int(session.state.samus_y) - 120)
        return _attempt(lambda: execute_grapple_jump_climb(session, target_y_max=ty, deadline=deadline))

    if _has("bomb into crystal flash"):
        return _attempt(lambda: execute_bomb_into_crystal_flash_clip(session, deadline=deadline))

    if _has("crystal spark"):
        return _attempt(lambda: execute_crystal_spark(session, deadline=deadline))

    if _has("heated crystal flash"):
        return _attempt(lambda: execute_heated_crystal_flash(session, deadline=deadline))

    return False, 0, "unhandled_insane_glitch"


__all__ = [
    "INSANE_GLITCH_ROOMS",
    "INSANE_GLITCH_STRAT_KEYWORDS",
    "ROOM_ACID_STATUE",
    "ROOM_BELOW_SPAZER",
    "ROOM_BOTWOON_HALLWAY",
    "ROOM_ETECOON_ETANK",
    "ROOM_HALFIE_CLIMB",
    "ROOM_LANDING_SITE",
    "ROOM_LN_FARMING",
    "ROOM_MT_EVEREST",
    "ROOM_RED_BRINSTAR_FIREFLEA",
    "can_handle_insane_glitch",
    "execute_bomb_into_crystal_flash_clip",
    "execute_crystal_spark",
    "execute_grapple_jump_climb",
    "execute_heated_crystal_flash",
    "is_blue_suit_active",
    "is_grapple_jump_active",
    "is_grapple_latched",
    "solve_below_spazer_to_etecoon_xray_climb",
    "solve_botwoon_hallway_bomb_cf_clip",
    "solve_etecoon_beetom_xray_clip",
    "solve_etecoon_n1_to_n4",
    "solve_fireflea_grapple_floor_clip",
    "solve_fireflea_traversal",
    "solve_halfie_climb_grapple_teleport",
    "solve_landing_site_crystal_spark",
    "solve_ln_farming_heated_crossing",
    "solve_mt_everest_grapple_jump",
    "solve_mt_everest_super_sink",
    "solve_mt_everest_suitless_hub",
    "try_insane_glitch_solver",
    "xray_climb_wall",
]
