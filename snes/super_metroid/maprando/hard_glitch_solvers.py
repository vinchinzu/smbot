"""Hard-difficulty Map Rando glitch, clip, Crystal Flash, gate, and pause-menu solvers.

Clean, read-only-RAM execution primitives and room solvers for Map Randomizer
Hard strats:
- Pause-menu Equipment & Reserve toggling (``canDisableEquipment``, ``canManageReserves``)
- Blue/Green Gate Glitches, Reverse Gate Glitch, Off-Screen Super Block, Hero Shots,
  Hyper Gate Shots, Camera Manipulation, and Neutral Damage Boosts
- Crystal Flash & Crystal Flash Clips (Mission Impossible, LN Spring Ball Maze)
- Maridia Tube Clip (intact glass tube), Etecoon Beetom Clip, East Pants Puyo Clip
- X-Ray Stand-Up, X-Ray Ceiling Clip, and X-Ray Wait for I-Frames

ZERO RAM writes anywhere in this module: all execution uses standard SNES-12
controller inputs, read-only WRAM queries, and (outside ``LiveGuardEnv``)
fastcore save/restore lookahead.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
import math
import time
from typing import Any

import numpy as np

from retro_harness.actions import buttons, idle_action
from super_metroid import plm, ram
from super_metroid.combat.enemies.scan import Enemy, enemies_from_ram
from super_metroid.maprando import skills
from super_metroid.maprando.live import is_live_guarded_env
from super_metroid.routes.controller_common import CROUCH_POSES, is_morph

# ---------------------------------------------------------------------------
# Room IDs, Enemy IDs, and Read-Only WRAM Constants
# ---------------------------------------------------------------------------

ROOM_BIG_PINK = 0x9D19
ROOM_MISSION_IMPOSSIBLE = 0x9E11
ROOM_GREEN_HILL_ZONE = 0x9E52
ROOM_BLUE_BRINSTAR_ETANK = 0x9F64
ROOM_ETECOON_ETANK = 0xA011
ROOM_PINK_BRINSTAR_WAVE_GATE = 0xA130
ROOM_BLUE_BRINSTAR_BOULDER = 0xA1AD
ROOM_KRONIC_BOOST = 0xAE74
ROOM_UN_FARMING = 0xAF72
ROOM_LN_SPRING_BALL_MAZE = 0xB510
ROOM_MARIDIA_TUBE = 0xCEFB
ROOM_MAMA_TURTLE = 0xD055
ROOM_CRAB_GATE = 0xD08A
ROOM_EAST_PANTS = 0xD69A

# Read-only WRAM offsets (verified live on NTSC Super Metroid / Map Rando).
_ADDR_PAUSE_TAB = 0x0727        # 0 = Map, 1 = Equipment
_ADDR_PAUSE_COL = 0x0755        # u8 column 0..3
_ADDR_PAUSE_ROW = 0x0756        # u8 row 0..5
_ADDR_CAM_X = 0x0911            # u16 layer-1 camera X
_ADDR_CAM_Y = 0x0915            # u16 layer-1 camera Y
_ADDR_RESERVE_MODE = 0x09C0     # 0 = none/uninit, 1 = AUTO, 2 = MANUAL
_ADDR_XRAY_TIME_FROZEN = 0x0A78 # u16 non-zero while X-Ray Scope freezes gameplay
_ADDR_SAMUS_Y_RADIUS = 0x0B00   # u16: 21 standing, 16 crouching, 7 morphed
_ADDR_PROJ0_X = 0x0B64          # u16 projectile slot 0 X
_ADDR_PROJ0_Y = 0x0B78          # u16 projectile slot 0 Y
_ADDR_PROJ0_TYPE = 0x0C18       # u16 projectile slot 0 type
_ADDR_FX_BASE_Y = 0x195E        # u16 liquid FX surface Y (oscillating tide)
_GS_PAUSED = 15

# Gate PLM & clipdata constants.
_GATE_PLM_ID = 0xC82A
_GATE_CLOSED_INST = 0xBC44
_GATE_SWITCH_BTS_MIN = 0x46
_GATE_SWITCH_BTS_MAX = 0x4D
_GATE_GREEN_SWITCH_BTS: frozenset[int] = frozenset({0x4A, 0x4B, 0x4C, 0x4D})

# Enemy IDs (verified live in room enemy tables).
_ENEMY_BEETOM = 0xE87F
_ENEMY_MAMA_TURTLE = 0xCF3F
_ENEMY_PUYO = 0xCFBF
_ENEMY_GAMET = 0xF213

# Poses (verified live).
_POSE_CRYSTAL_FLASH = 0xD4
_CROUCH_REST_POSES: frozenset[int] = frozenset({0x27, 0x28})
_STANDING_XRAY_STANDUP_POSES: frozenset[int] = frozenset({0x01, 0x02, 0x89, 0x8A})
_MORPH_POSES: frozenset[int] = frozenset({
    0x1D, 0x1E, 0x1F, 0x20, 0x31, 0x32, 0x37, 0x38, 0x41, 0x79, 0x7A, 0x7B, 0x7C, 0x7D, 0x7E, 0xD4,
})
_LANDING_POSES: frozenset[int] = frozenset({0xA4, 0xA5})

# Equipment pause-menu layout: canonical name -> (kind, mask, col, row).
# Left side: col 0 (Reserve mode/refill), col 1 (Beams).
# Right side: col 2 (Suits & Misc), col 3 (Boots).
_EQUIPMENT_MENU_SPEC: dict[str, tuple[str, int, int, int]] = {
    # Beams (col 1)
    "charge": ("beam", ram.CHARGE_BEAM_MASK, 1, 0),
    "ice": ("beam", ram.ICE_BEAM_MASK, 1, 1),
    "wave": ("beam", ram.WAVE_BEAM_MASK, 1, 2),
    "spazer": ("beam", ram.SPAZER_BEAM_MASK, 1, 3),
    "plasma": ("beam", ram.PLASMA_BEAM_MASK, 1, 4),
    # Suits & Misc (col 2)
    "varia": ("item", ram.VARIA_MASK, 2, 0),
    "gravity": ("item", ram.GRAVITY_MASK, 2, 1),
    "morph": ("item", ram.MORPH_BALL_MASK, 2, 2),
    "bombs": ("item", ram.BOMBS_MASK, 2, 3),
    "springball": ("item", ram.SPRING_BALL_MASK, 2, 4),
    "screwattack": ("item", ram.SCREW_ATTACK_MASK, 2, 5),
    # Boots (col 3)
    "hijump": ("item", ram.HI_JUMP_MASK, 3, 0),
    "spacejump": ("item", ram.SPACE_JUMP_MASK, 3, 1),
    "speedbooster": ("item", ram.SPEED_BOOSTER_MASK, 3, 2),
}

_EQUIP_ALIASES: dict[str, str] = {
    "charge": "charge", "chargebeam": "charge", "charge_beam": "charge",
    "ice": "ice", "icebeam": "ice", "ice_beam": "ice",
    "wave": "wave", "wavebeam": "wave", "wave_beam": "wave",
    "spazer": "spazer", "spazerbeam": "spazer", "spazer_beam": "spazer",
    "plasma": "plasma", "plasmabeam": "plasma", "plasma_beam": "plasma",
    "varia": "varia", "variasuit": "varia", "varia_suit": "varia",
    "gravity": "gravity", "gravitysuit": "gravity", "gravity_suit": "gravity",
    "morph": "morph", "morphball": "morph", "morph_ball": "morph",
    "bomb": "bombs", "bombs": "bombs",
    "spring": "springball", "springball": "springball", "spring_ball": "springball",
    "screw": "screwattack", "screwattack": "screwattack", "screw_attack": "screwattack",
    "hijump": "hijump", "hi_jump": "hijump", "hijumpboots": "hijump", "hi_jump_boots": "hijump",
    "spacejump": "spacejump", "space_jump": "spacejump",
    "speed": "speedbooster", "speedbooster": "speedbooster", "speed_booster": "speedbooster",
}

# Strat keywords routed through try_hard_glitch_solver.
HARD_GLITCH_STRAT_KEYWORDS: tuple[str, ...] = (
    "gate glitch",
    "reverse gate",
    "off-screen",
    "offscreen",
    "hero shot",
    "hyper gate",
    "crystal flash",
    "tube clip",
    "beetom clip",
    "puyo clip",
    "x-ray",
    "xray",
    "ceiling clip",
    "ceiling damage boost",
    "shoot down and grab right item",
    "disableequipment",
    "disable equipment",
    "managereserves",
    "neutral damage boost",
    "cameramanip",
)


@dataclass(frozen=True)
class GateInfo:
    """Detected closed gate PLM and its barrier/switch coordinates."""

    slot: int
    plm_id: int
    closed_inst: int
    gx: int
    top_gy: int
    bot_gy: int
    switch_gx: int
    switch_gy: int
    switch_bts: int
    switch_side: str  # "left" or "right" relative to barrier gx
    is_green: bool


# ---------------------------------------------------------------------------
# Internal Session, Read-Only WRAM & Lookahead Helpers (0 RAM writes!)
# ---------------------------------------------------------------------------


def _deadline_exceeded(deadline: float | None) -> bool:
    return deadline is not None and time.monotonic() >= deadline


def _can_rollout(session: Any) -> bool:
    env = getattr(session, "env", None)
    if env is None or is_live_guarded_env(env):
        return False
    em = getattr(env, "em", None)
    return em is not None and hasattr(em, "get_state") and hasattr(em, "set_state")


def _snapshot(session: Any) -> tuple[bytes, int] | None:
    if not _can_rollout(session):
        return None
    return session.env.em.get_state(), int(getattr(session, "frame", 0))


def _restore(session: Any, snap: tuple[bytes, int] | None) -> None:
    if snap is None:
        return
    blob, frame = snap
    session.env.em.set_state(blob)
    session.frame = frame
    rec = getattr(session, "frames", None)
    if isinstance(rec, list) and len(rec) > frame:
        del rec[frame:]


def _nav_to_region(
    session: Any,
    target_px: tuple[int, int],
    *,
    radius_px: float = 40.0,
    max_frames: int = 1800,
    stall_frames: int = 160,
    deadline: float | None = None,
) -> tuple[bool, int]:
    """Navigate cleanly in-room to ``target_px`` using read-only reactive nav (0 RAM writes)."""
    from super_metroid.maprando import reactive_nav

    if _deadline_exceeded(deadline):
        return False, 0
    res = reactive_nav.run_reactive_nav(
        session,
        target_px,
        goal_kind="region",
        goal_radius_px=radius_px,
        max_frames=max_frames,
        stall_frames=stall_frames,
        restore_on_fail=False,
        capture_best_snapshot=False,
        deadline=deadline,
    )
    return bool(res.reached), int(res.frames)
    if hasattr(session, "sync_state"):
        session.sync_state()
    else:
        session.state = ram.parse_env_state(session.env, frame=frame)


def _step(session: Any, *names: str, reason: str = "hard_glitch") -> ram.SuperMetroidState:
    btns = [n for n in names if isinstance(n, str) and n]
    return session.step(buttons(*btns) if btns else idle_action(), reason)


def _step_n(
    session: Any,
    count: int,
    *names: str,
    stop: Callable[[], bool] | None = None,
    reason: str = "hard_glitch",
) -> int:
    used = 0
    for _ in range(max(0, count)):
        if stop is not None and stop():
            break
        _step(session, *names, reason=reason)
        used += 1
    return used


def _read_u8(session: Any, addr: int, default: int = 0) -> int:
    env = getattr(session, "env", None)
    if env is None:
        return default
    try:
        return int(ram.read_wram_u8(env, addr))
    except Exception:
        return default


def _read_u16(session: Any, addr: int, default: int = 0) -> int:
    env = getattr(session, "env", None)
    if env is None:
        return default
    try:
        return int(ram.read_wram_u16(env, addr))
    except Exception:
        return default


def _ram_buf(session: Any) -> np.ndarray | None:
    env = getattr(session, "env", None)
    if env is None or not hasattr(env, "get_ram"):
        return None
    try:
        raw = env.get_ram()
    except Exception:
        return None
    return None if raw is None else np.asarray(raw, dtype=np.uint8)


def _read_clipdata(session: Any) -> ram.RoomClipdata | None:
    env = getattr(session, "env", None)
    if env is None:
        return None
    try:
        return ram.read_room_clipdata(env)
    except Exception:
        return None


_SETTLED_MORPH_POSES: frozenset[int] = frozenset({
    0x1D, 0x1E, 0x1F, 0x20, 0x31, 0x32, 0x41, 0x79, 0x7A, 0x7B, 0x7C, 0x7D, 0x7E, 0xD4,
})


def _is_morphed(st: ram.SuperMetroidState) -> bool:
    return is_morph(int(st.pose)) or int(st.pose) in _MORPH_POSES or int(st.movement_type) in {4, 7, 8, 17, 18, 19}


def _morph(session: Any, max_frames: int = 36, settle_frames: int = 8) -> tuple[bool, int]:
    frames = 0
    while frames < max_frames and int(session.state.pose) not in _SETTLED_MORPH_POSES:
        if not _is_morphed(session.state):
            _step(session, "DOWN", reason="hg_morph")
            frames += 1
            if frames < max_frames:
                _step(session, reason="hg_morph_gap")
                frames += 1
        else:
            # Transition pose (e.g. 0x37/0x38): idle until settled morph ball pose (0x1D/0x1E).
            _step(session, reason="hg_morph_finish")
            frames += 1
    for _ in range(settle_frames):
        if int(session.state.pose) in _SETTLED_MORPH_POSES and int(session.state.vertical_direction) == 0:
            break
        _step(session, reason="hg_morph_settle")
        frames += 1
    return _is_morphed(session.state), frames


def _unmorph_to_crouch_or_stand(session: Any, *, max_frames: int = 26, settle_frames: int = 8) -> tuple[bool, int]:
    frames = 0
    while frames < max_frames and _is_morphed(session.state):
        _step(session, "UP", reason="hg_unmorph")
        frames += 1
        if frames < max_frames and _is_morphed(session.state):
            _step(session, reason="hg_unmorph_gap")
            frames += 1
    for _ in range(settle_frames):
        pose = int(session.state.pose)
        if pose in _CROUCH_REST_POSES or pose in (0x01, 0x02):
            break
        _step(session, reason="hg_unmorph_settle")
        frames += 1
    return not _is_morphed(session.state), frames


def _stand_fully(session: Any, max_frames: int = 24) -> tuple[bool, int]:
    frames = 0
    while frames < max_frames and (_is_morphed(session.state) or int(session.state.pose) in CROUCH_POSES or int(session.state.pose) in (0x3D, 0x3E)):
        _step(session, "UP", reason="hg_stand")
        frames += 1
        if frames < max_frames:
            _step(session, reason="hg_stand_gap")
            frames += 1
    ok = not _is_morphed(session.state) and int(session.state.pose) not in CROUCH_POSES
    return ok, frames


def _face_direction(session: Any, direction: str, max_frames: int = 16) -> int:
    want = ram.FACING_LEFT if direction == "LEFT" else ram.FACING_RIGHT
    frames = 0
    while frames < max_frames and int(session.state.facing) != want:
        _step(session, direction, reason="hg_face")
        frames += 1
    return frames


def _walk_to_x(
    session: Any,
    target_x: int,
    *,
    tol: int = 3,
    run: bool = False,
    max_frames: int = 180,
) -> int:
    frames = 0
    for _ in range(max_frames):
        dx = target_x - int(session.state.samus_x)
        if abs(dx) <= tol:
            break
        btn = "RIGHT" if dx > 0 else "LEFT"
        if run:
            _step(session, btn, "B", reason="hg_run_x")
        else:
            _step(session, btn, reason="hg_walk_x")
        frames += 1
    return frames


def _item_bit_collected(session: Any, item_bit: int) -> bool:
    byte_idx = item_bit // 8
    mask = 1 << (item_bit % 8)
    val = _read_u8(session, ram.ADDR_ITEM_BITS + byte_idx, 0)
    return bool(val & mask)


def _plm_slot_cleared(session: Any, slot: int | None) -> bool:
    if slot is None:
        return False
    return _read_u16(session, plm.ADDR_PLM_ID + 2 * slot, 0) == 0


def _canonical_equip_name(name: str) -> str:
    key = "".join(ch for ch in name.strip().lower() if ch.isalnum() or ch == "_")
    if key in _EQUIP_ALIASES:
        return _EQUIP_ALIASES[key]
    compact = key.replace("_", "")
    if compact in _EQUIP_ALIASES:
        return _EQUIP_ALIASES[compact]
    raise ValueError(f"Unknown equipment name: {name!r}")


# ---------------------------------------------------------------------------
# 1. Pause-Menu Equipment & Reserve Management (canDisableEquipment, canManageReserves)
# ---------------------------------------------------------------------------


def _pause_cursor(session: Any) -> tuple[int, int]:
    return _read_u8(session, _ADDR_PAUSE_COL, 0), _read_u8(session, _ADDR_PAUSE_ROW, 0)


def _open_equipment_screen(session: Any, max_frames: int = 160) -> tuple[bool, int]:
    frames = 0
    if int(session.state.game_state) != _GS_PAUSED:
        _step(session, "START", reason="hg_pause_open")
        frames += 1
        # Hold R while entering pause so tab switches immediately once pause handler activates.
        while frames < max_frames and int(session.state.game_state) != _GS_PAUSED:
            _step(session, "R", reason="hg_pause_wait")
            frames += 1
    if int(session.state.game_state) != _GS_PAUSED:
        return False, frames

    while frames < max_frames and _read_u8(session, _ADDR_PAUSE_TAB, 0) != 1:
        _step(session, "R", reason="hg_pause_tab_r")
        frames += 1
    # Release R and let cursor settle cleanly on Equipment screen.
    for _ in range(6):
        if frames >= max_frames:
            break
        _step(session, reason="hg_equip_ready")
        frames += 1
    return _read_u8(session, _ADDR_PAUSE_TAB, 0) == 1, frames


def _close_pause_screen(session: Any, max_frames: int = 140) -> tuple[bool, int]:
    frames = 0
    if int(session.state.game_state) == ram.GS_ORDINARY:
        return True, 0
    for _ in range(30):
        if frames >= max_frames or int(session.state.game_state) != _GS_PAUSED:
            break
        _step(session, "START", reason="hg_pause_close")
        frames += 1
    while frames < max_frames and int(session.state.game_state) != ram.GS_ORDINARY:
        _step(session, reason="hg_unpause_wait")
        frames += 1
    frames += _step_n(session, min(2, max(0, max_frames - frames)), reason="hg_unpause_settle")
    return int(session.state.game_state) == ram.GS_ORDINARY, frames


def _navigate_equipment_cursor(
    session: Any,
    target_col: int,
    target_row: int,
    max_steps: int = 24,
) -> tuple[bool, int]:
    """Move pause Equipment screen cursor to ``(target_col, target_row)``."""
    frames = 0
    target_is_right = target_col >= 2
    col, row = _pause_cursor(session)
    if (col, row) == (target_col, target_row):
        return True, 0

    # Step 1: Switch between left side {0,1} and right side {2,3} if needed.
    cur_is_right = col >= 2
    if cur_is_right != target_is_right:
        btn = "RIGHT" if target_is_right else "LEFT"
        for _ in range(4):
            _step(session, btn, reason="hg_equip_side")
            frames += 1
            _step(session, reason="hg_equip_side_gap")
            frames += 1
            col, row = _pause_cursor(session)
            if (col >= 2) == target_is_right:
                break

    if (col, row) == (target_col, target_row):
        return True, frames

    # Step 2: Walk linearly within the side using UP/DOWN; missing entries are skipped by the ROM.
    target_key = (target_col, target_row)
    cur_key = (col, row)
    primary = "DOWN" if target_key > cur_key else "UP"
    secondary = "UP" if primary == "DOWN" else "DOWN"

    for direction in (primary, secondary):
        stuck = 0
        for _ in range(max_steps):
            prev = _pause_cursor(session)
            if prev == target_key:
                return True, frames
            _step(session, direction, reason="hg_equip_move")
            frames += 1
            _step(session, reason="hg_equip_move_gap")
            frames += 1
            cur = _pause_cursor(session)
            if cur == target_key:
                return True, frames
            if cur == prev:
                stuck += 1
                if stuck >= 2:
                    break
            else:
                stuck = 0
    return _pause_cursor(session) == target_key, frames


def toggle_equipment_via_pause(
    session: Any,
    *,
    enable_items: Sequence[str] = (),
    disable_items: Sequence[str] = (),
    enable_beams: Sequence[str] = (),
    disable_beams: Sequence[str] = (),
    reserve_mode: str | None = None,
    drain_reserves: bool = False,
    max_frames: int = 360,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Input-only Pause Equipment screen toggle verified against live WRAM.

    Supports enabling/disabling any collected suit/boot/misc item or beam,
    switching Reserve Tank mode (``"auto"`` / ``"manual"``), and draining
    reserves manually into energy, returning cleanly to ``game_state == 8``.
    """
    if _deadline_exceeded(deadline):
        return False, 0, "deadline"

    st = session.state
    collected_items = int(st.collected_items)
    collected_beams = int(st.collected_beams)

    # Parse requested target states: canonical_name -> desired_on (bool).
    desired: dict[str, bool] = {}
    for seq, want_on in (
        (disable_items, False),
        (disable_beams, False),
        (enable_items, True),
        (enable_beams, True),
    ):
        for raw_name in seq:
            cname = _canonical_equip_name(raw_name)
            desired[cname] = want_on

    # Spazer and Plasma are mutually exclusive in Super Metroid.
    if desired.get("spazer") is True and desired.get("plasma") is True:
        return False, 0, "spazer_plasma_conflict"

    # Verify requested items/beams are actually collected.
    for cname, want_on in desired.items():
        kind, mask, _, _ = _EQUIPMENT_MENU_SPEC[cname]
        owned = bool(collected_items & mask) if kind == "item" else bool(collected_beams & mask)
        if not owned:
            # Disabling an uncollected item is already satisfied; enabling is impossible.
            if want_on:
                return False, 0, f"not_collected:{cname}"

    want_res_mode: int | None = None
    if reserve_mode is not None:
        rm = reserve_mode.strip().lower()
        if rm == "auto":
            want_res_mode = 1
        elif rm == "manual":
            want_res_mode = 2
        else:
            return False, 0, f"invalid_reserve_mode:{reserve_mode}"
    if drain_reserves:
        want_res_mode = 2
    if (want_res_mode is not None or drain_reserves) and int(st.max_reserve_health) <= 0:
        return False, 0, "no_reserve_tanks"

    # Compute which toggles are actually needed.
    def _needs_action() -> bool:
        cur_items = int(session.state.equipped_items)
        cur_beams = int(session.state.equipped_beams)
        for cname, want_on in desired.items():
            kind, mask, _, _ = _EQUIPMENT_MENU_SPEC[cname]
            owned = bool(collected_items & mask) if kind == "item" else bool(collected_beams & mask)
            if not owned:
                continue
            is_on = bool(cur_items & mask) if kind == "item" else bool(cur_beams & mask)
            if is_on != want_on:
                return True
        if want_res_mode is not None and _read_u16(session, _ADDR_RESERVE_MODE, 0) != want_res_mode:
            return True
        if drain_reserves and int(session.state.reserve_health) > 0 and int(session.state.health) < int(session.state.max_health):
            return True
        return False

    if not _needs_action():
        return True, 0, "already_configured"

    frames = 0
    ok_open, f = _open_equipment_screen(session, max_frames=min(160, max_frames))
    frames += f
    if not ok_open:
        ok_close, fc = _close_pause_screen(session, max_frames=60)
        frames += fc
        return False, frames, "pause_open_failed"

    # 1) Toggle requested Reserve Mode & optional manual Reserve Drain (col 0).
    if want_res_mode is not None and frames < max_frames:
        cur_mode = _read_u16(session, _ADDR_RESERVE_MODE, 0)
        if cur_mode != want_res_mode:
            ok_nav, fn = _navigate_equipment_cursor(session, 0, 0)
            frames += fn
            if ok_nav:
                for _ in range(3):
                    if _read_u16(session, _ADDR_RESERVE_MODE, 0) == want_res_mode:
                        break
                    _step(session, "A", reason="hg_res_mode")
                    frames += 1
                    frames += _step_n(session, 4, reason="hg_res_mode_gap")

    if drain_reserves and frames < max_frames:
        if int(session.state.reserve_health) > 0 and int(session.state.health) < int(session.state.max_health):
            ok_nav, fn = _navigate_equipment_cursor(session, 0, 1)
            frames += fn
            if ok_nav:
                _step(session, "A", reason="hg_res_drain_start")
                frames += 1
                # Wait while reserves drain into energy (1 HP per frame in SM pause screen).
                last_res = int(session.state.reserve_health)
                stall = 0
                while frames < max_frames + 450:
                    if _deadline_exceeded(deadline):
                        break
                    cur_res = int(session.state.reserve_health)
                    cur_hp = int(session.state.health)
                    max_hp = int(session.state.max_health)
                    if cur_res <= 0 or cur_hp >= max_hp:
                        break
                    _step(session, reason="hg_res_drain_wait")
                    frames += 1
                    if int(session.state.reserve_health) == last_res:
                        stall += 1
                        if stall >= 20:
                            break
                    else:
                        last_res = int(session.state.reserve_health)
                        stall = 0

    # 2) Toggle requested beams & items in deterministic side order (left col 1, then right cols 2..3).
    ordered = sorted(
        desired.items(),
        key=lambda kv: (_EQUIPMENT_MENU_SPEC[kv[0]][2], _EQUIPMENT_MENU_SPEC[kv[0]][3]),
    )
    for cname, want_on in ordered:
        if _deadline_exceeded(deadline):
            break
        kind, mask, tcol, trow = _EQUIPMENT_MENU_SPEC[cname]
        owned = bool(collected_items & mask) if kind == "item" else bool(collected_beams & mask)
        if not owned:
            continue
        cur_mask = int(session.state.equipped_items) if kind == "item" else int(session.state.equipped_beams)
        if bool(cur_mask & mask) == want_on:
            continue
        ok_nav, fn = _navigate_equipment_cursor(session, tcol, trow)
        frames += fn
        if not ok_nav:
            continue
        _step(session, "A", reason=f"hg_toggle_{cname}")
        frames += 1
        frames += _step_n(session, 3, reason="hg_toggle_settle")

    ok_close, fc = _close_pause_screen(session, max_frames=90)
    frames += fc
    if not ok_close:
        return False, frames, "pause_close_failed"

    # 3) Verify final WRAM state strictly!
    final_st = session.state
    for cname, want_on in desired.items():
        kind, mask, _, _ = _EQUIPMENT_MENU_SPEC[cname]
        owned = bool(collected_items & mask) if kind == "item" else bool(collected_beams & mask)
        if not owned:
            continue
        actual = bool(int(final_st.equipped_items) & mask) if kind == "item" else bool(int(final_st.equipped_beams) & mask)
        if actual != want_on:
            return False, frames, f"verify_mismatch:{cname}:want={want_on}:got={actual}"
    if want_res_mode is not None and _read_u16(session, _ADDR_RESERVE_MODE, 0) != want_res_mode:
        return False, frames, f"reserve_mode_mismatch:{_read_u16(session, _ADDR_RESERVE_MODE, 0)}"
    if drain_reserves and int(final_st.reserve_health) > 0 and int(final_st.health) < int(final_st.max_health):
        return False, frames, f"reserve_drain_incomplete:{final_st.reserve_health}"
    return True, frames, "equipment_toggled"


def disable_equipment_via_pause(
    session: Any,
    *,
    items: Sequence[str] = (),
    beams: Sequence[str] = (),
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Disable collected items/beams through the Pause Equipment menu."""
    return toggle_equipment_via_pause(session, disable_items=items, disable_beams=beams, deadline=deadline)


def enable_equipment_via_pause(
    session: Any,
    *,
    items: Sequence[str] = (),
    beams: Sequence[str] = (),
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Enable collected items/beams through the Pause Equipment menu."""
    return toggle_equipment_via_pause(session, enable_items=items, enable_beams=beams, deadline=deadline)


def set_reserve_mode_via_pause(
    session: Any,
    mode: str,
    *,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Switch Reserve Tank mode (``"auto"`` or ``"manual"``) via Pause menu."""
    return toggle_equipment_via_pause(session, reserve_mode=mode, deadline=deadline)


def drain_reserves_via_pause(
    session: Any,
    *,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Set Manual Reserve mode and drain reserve energy into Samus HP via Pause menu."""
    return toggle_equipment_via_pause(session, reserve_mode="manual", drain_reserves=True, deadline=deadline)


# ---------------------------------------------------------------------------
# 2. Gate Glitches, Off-Screen / Hero Shots, Camera Manip & Damage Boosts
# ---------------------------------------------------------------------------


def find_closed_gates(session: Any) -> list[GateInfo]:
    """Return all currently closed gates (PLM ``0xC82A``) in the active room."""
    buf = _ram_buf(session)
    cd = _read_clipdata(session)
    if buf is None or cd is None or cd.clip.size == 0:
        return []

    w, h = cd.width, cd.height
    out: list[GateInfo] = []
    for slot in range(plm.N_PLMS):
        plm_id = int(buf[plm.ADDR_PLM_ID + 2 * slot]) | (int(buf[plm.ADDR_PLM_ID + 2 * slot + 1]) << 8)
        if plm_id != _GATE_PLM_ID:
            continue
        inst = int(buf[plm.ADDR_PLM_INST + 2 * slot]) | (int(buf[plm.ADDR_PLM_INST + 2 * slot + 1]) << 8)
        bidx = (int(buf[plm.ADDR_PLM_BLOCK + 2 * slot]) | (int(buf[plm.ADDR_PLM_BLOCK + 2 * slot + 1]) << 8)) // 2
        if w <= 0 or bidx < 0 or bidx >= w * h:
            continue
        gx, gy = bidx % w, bidx // w

        # Barrier tiles sit vertically below (gx, gy): typically gy+1..gy+4.
        top_gy, bot_gy = gy + 1, min(h - 1, gy + 4)
        barrier_ys = [y for y in range(gy + 1, min(h, gy + 6)) if int(cd.clip[y, gx]) in (0x8, 0xC)]
        if barrier_ys:
            top_gy, bot_gy = barrier_ys[0], barrier_ys[-1]
        elif inst != _GATE_CLOSED_INST:
            continue

        # Locate switch tile adjacent to (gx, gy) (bts in 0x46..0x4D).
        sw_gx, sw_gy, sw_bts = gx - 1, gy, 0x46
        for dx in (-1, 1, -2, 2):
            nx = gx + dx
            if 0 <= nx < w:
                bts = int(cd.bts[gy, nx])
                if _GATE_SWITCH_BTS_MIN <= bts <= _GATE_SWITCH_BTS_MAX:
                    sw_gx, sw_gy, sw_bts = nx, gy, bts
                    break
        switch_side = "left" if sw_gx < gx else "right"
        out.append(
            GateInfo(
                slot=slot,
                plm_id=plm_id,
                closed_inst=inst,
                gx=gx,
                top_gy=top_gy,
                bot_gy=bot_gy,
                switch_gx=sw_gx,
                switch_gy=sw_gy,
                switch_bts=sw_bts,
                switch_side=switch_side,
                is_green=(sw_bts in _GATE_GREEN_SWITCH_BTS),
            )
        )
    return out


def is_gate_opened(session: Any, gate: GateInfo) -> bool:
    """True immediately when the gate switch is triggered (PLM inst changes) or barrier clears."""
    cur_inst = _read_u16(session, plm.ADDR_PLM_INST + 2 * gate.slot, gate.closed_inst)
    cur_id = _read_u16(session, plm.ADDR_PLM_ID + 2 * gate.slot, gate.plm_id)
    if cur_id == 0 or cur_inst != gate.closed_inst:
        return True
    cd = _read_clipdata(session)
    if cd is not None and 0 <= gate.top_gy < cd.height and 0 <= gate.gx < cd.width:
        if int(cd.clip[gate.top_gy, gate.gx]) == 0:
            return True
    return False


def _wait_gate_barrier_clear(session: Any, gate: GateInfo, max_frames: int = 80) -> int:
    frames = 0
    for _ in range(max_frames):
        cd = _read_clipdata(session)
        if cd is not None and 0 <= gate.top_gy < cd.height and 0 <= gate.gx < cd.width:
            if int(cd.clip[gate.top_gy, gate.gx]) == 0:
                break
        _step(session, reason="hg_gate_lift_wait")
        frames += 1
    return frames


def try_gate_glitch(
    session: Any,
    gate: GateInfo | None = None,
    *,
    prefer_super: bool = False,
    wait_open_frames: int = 76,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Generalized Blue/Green Gate Glitch (air or suitless water, Missile or Super).

    Positions Samus ``dx`` pixels back from the closed gate facing it with zero
    horizontal velocity, pre-holds ``R`` (Angle Up), neutral-jumps ``A+R``,
    nudges toward the gate ``A+R+dir`` for ``d_fwd`` frames, and fires ``X`` so
    the Missile/Super hitbox clips through the closed gate into the switch on
    the opposite side without Wave Beam.
    """
    if _deadline_exceeded(deadline):
        return False, 0, "deadline"

    if gate is None:
        gates = find_closed_gates(session)
        if not gates:
            return False, 0, "no_closed_gate"
        sx, sy = int(session.state.samus_x), int(session.state.samus_y)
        gate = min(gates, key=lambda g: math.hypot(g.gx * 16 + 8 - sx, g.bot_gy * 16 - sy))

    if is_gate_opened(session, gate):
        return True, 0, "gate_already_open"

    # Choose weapon: green gates REQUIRE Super; blue gates accept Missile or Super.
    st = session.state
    if gate.is_green:
        if int(st.super_missiles) <= 0:
            return False, 0, "no_supers_for_green_gate"
        weapon = skills.WEAPON_SUPER
    elif prefer_super and int(st.super_missiles) > 0:
        weapon = skills.WEAPON_SUPER
    elif int(st.missiles) > 0:
        weapon = skills.WEAPON_MISSILE
    elif int(st.super_missiles) > 0:
        weapon = skills.WEAPON_SUPER
    else:
        return False, 0, "no_ammo_for_gate_glitch"

    frames = 0
    ok_stand, fs = _stand_fully(session)
    frames += fs
    ok_w, fw = skills.ensure_weapon_selected(session, weapon)
    frames += fw
    if not ok_w:
        return False, frames, "weapon_select_failed"

    # Determine which side Samus is on relative to the barrier column.
    gate_cx = gate.gx * 16 + 8
    from_right = int(session.state.samus_x) >= gate_cx
    toward = "LEFT" if from_right else "RIGHT"
    away = "RIGHT" if from_right else "LEFT"

    # Ensure grounded, then walk flush against the gate barrier so flush_x is exact.
    frames += _step_n(session, 40, stop=lambda: int(session.state.vertical_direction) == 0, reason="hg_gate_ground")
    prev_x = int(session.state.samus_x)
    stuck = 0
    for _ in range(90):
        _step(session, toward, reason="hg_gate_flush")
        frames += 1
        cur_x = int(session.state.samus_x)
        if cur_x == prev_x and int(session.state.vertical_direction) == 0:
            stuck += 1
            if stuck >= 4:
                break
        else:
            prev_x = cur_x
            stuck = 0
    flush_x = int(session.state.samus_x)

    # Parameter grid verified live in air (UN Farming) AND suitless water (Crab Gate).
    # Order prioritizes most reliable NTSC defaults first so live (non-rollout) mode hits immediately.
    dx_candidates = (3, 4, 2, 5)
    jf_candidates = (3, 4, 8, 6, 10, 2, 5, 12)
    dfwd_candidates = (3, 2)
    want_facing = ram.FACING_LEFT if toward == "LEFT" else ram.FACING_RIGHT

    snap_flush = _snapshot(session)
    attempts = 0
    for dx in dx_candidates:
        if _deadline_exceeded(deadline):
            break
        if snap_flush is not None:
            _restore(session, snap_flush)
        else:
            for _ in range(30):
                _step(session, toward, reason="hg_gate_reflush")
                frames += 1
                if int(session.state.samus_x) == flush_x:
                    break

        target_x = flush_x + dx if from_right else flush_x - dx
        # Step away until Samus reaches target_x (handles turnaround delay cleanly).
        for _ in range(32):
            cur_x = int(session.state.samus_x)
            if (from_right and cur_x >= target_x) or (not from_right and cur_x <= target_x):
                break
            _step(session, away, reason="hg_gate_backup")
            frames += 1
        # Turn around IN PLACE (1-frame tap + idle!) so Samus faces gate WITHOUT walking back to dx=0!
        if int(session.state.facing) != want_facing:
            _step(session, toward, reason="hg_gate_turn_tap")
            frames += 1
        for _ in range(12):
            if int(session.state.facing) == want_facing and int(session.state.velocity_x) == 0 and int(session.state.momentum_x) == 0:
                break
            _step(session, reason="hg_gate_settle")
            frames += 1
        if int(session.state.facing) != want_facing:
            _step(session, toward, reason="hg_gate_turn_tap2")
            frames += 1
            frames += _step_n(session, 6, reason="hg_gate_settle2")

        snap_pos = _snapshot(session)
        for jf in jf_candidates:
            for d_fwd in dfwd_candidates:
                if _deadline_exceeded(deadline):
                    break
                if snap_pos is not None:
                    _restore(session, snap_pos)
                elif attempts > 0:
                    # Live mode: wait until grounded and re-select ammo if needed.
                    for _ in range(45):
                        if int(session.state.vertical_direction) == 0:
                            break
                        _step(session, reason="hg_gate_land")
                        frames += 1
                    cur_ammo = int(session.state.super_missiles) if weapon == skills.WEAPON_SUPER else int(session.state.missiles)
                    if cur_ammo <= 0:
                        return False, frames, "out_of_ammo"
                    _, fw2 = skills.ensure_weapon_selected(session, weapon)
                    frames += fw2
                    frames += _face_direction(session, toward, max_frames=10)

                attempts += 1
                # Pre-hold R (Angle Up) 2 frames, neutral jump A+R for jf frames,
                # push A+R+toward for d_fwd frames, fire A+R+toward+X!
                frames += _step_n(session, 2, "R", reason="hg_gate_aim_up")
                frames += _step_n(session, jf, "A", "R", reason="hg_gate_jump")
                frames += _step_n(session, d_fwd, "A", "R", toward, reason="hg_gate_nudge")
                _step(session, "A", "R", toward, "X", reason="hg_gate_fire")
                frames += 1

                # Watch PLM inst for immediate switch trigger (within ~12 frames).
                opened = False
                for _ in range(14):
                    if is_gate_opened(session, gate):
                        opened = True
                        break
                    _step(session, "A", "R", toward, reason="hg_gate_watch")
                    frames += 1

                if opened:
                    if wait_open_frames > 0:
                        frames += _wait_gate_barrier_clear(session, gate, max_frames=wait_open_frames)
                    return True, frames, f"gate_glitch_ok:dx={dx}:jf={jf}:dfwd={d_fwd}"

                if snap_pos is None and attempts >= 12:
                    break
            if snap_pos is None and attempts >= 12:
                break

    if snap_flush is not None:
        _restore(session, snap_flush)
    return False, frames, "gate_glitch_failed"


def solve_wave_gate_reverse_glitch(
    session: Any,
    *,
    wait_open: bool = True,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Pink Brinstar Wave Gate Room (``0xA130``) Reverse Gate Glitch.

    Fires an angle-up-right Super Missile from the left shaft while holding
    jump ``A`` so the camera scrolls upward and keeps the Super alive across
    col 17 into the blue switch ``(18, 4)``.
    """
    if _deadline_exceeded(deadline):
        return False, 0, "deadline"
    if int(session.state.super_missiles) <= 0:
        return False, 0, "no_super_missiles"

    gates = find_closed_gates(session)
    if not gates:
        return True, 0, "wave_gate_already_open"
    gate = gates[0]

    frames = 0
    _, fs = _stand_fully(session)
    frames += fs
    # Wait to land on floor (y=443), flush cleanly against left wall (x ~ 37), THEN select Super
    # (selecting AFTER flush settles pose to 0x02 so walk_r=16 steps cleanly to x=55!).
    frames += _step_n(session, 50, stop=lambda: int(session.state.vertical_direction) == 0, reason="hg_wg_land_init")
    frames += _step_n(session, 25, "LEFT", reason="hg_wg_flush_left")
    ok_w, fw = skills.ensure_weapon_selected(session, skills.WEAPON_SUPER)
    frames += fw
    if not ok_w:
        return False, frames, "super_select_failed"
    snap_wall = _snapshot(session)
    for wait_f in (0, 15, 30, 45):
        if _deadline_exceeded(deadline):
            break
        if snap_wall is not None:
            _restore(session, snap_wall)
        if wait_f > 0:
            frames += _step_n(session, wait_f, "LEFT", reason="hg_wg_enemy_phase")
        snap_wait = _snapshot(session)
        walk_candidates = (16, 15, 17, 14, 18) if wait_f == 0 else (16, 15, 17)
        for walk_r in walk_candidates:
            if _deadline_exceeded(deadline):
                break
            if snap_wait is not None:
                _restore(session, snap_wait)
            frames += _step_n(session, walk_r, "RIGHT", reason="hg_wg_step_right")
            frames += _step_n(session, 5, reason="hg_wg_settle")
            snap_pos = _snapshot(session)

            for jf in (17, 18, 19, 16, 20, 15, 21, 22):
                if _deadline_exceeded(deadline):
                    break
                if snap_pos is not None:
                    _restore(session, snap_pos)
                # Neutral jump straight up aiming R (up-right), fire Super at peak window,
                # and KEEP holding A so cam_y scrolls up preventing off-screen projectile cull!
                frames += _step_n(session, jf, "A", "R", reason="hg_wg_jump")
                _step(session, "A", "R", "X", reason="hg_wg_fire")
                frames += 1
                opened = False
                for _ in range(48):
                    if is_gate_opened(session, gate):
                        opened = True
                        break
                    _step(session, "A", reason="hg_wg_hold_cam")
                    frames += 1
                if opened:
                    if wait_open:
                        frames += _wait_gate_barrier_clear(session, gate, max_frames=78)
                    return True, frames, f"wave_gate_reverse_ok:wait={wait_f}:walk_r={walk_r}:jf={jf}"
                if snap_pos is None:
                    # Wait to land before next live attempt.
                    frames += _step_n(session, 40, stop=lambda: int(session.state.vertical_direction) == 0, reason="hg_wg_land")
                    if int(session.state.super_missiles) <= 0:
                        return False, frames, "out_of_supers"
                    _, fw2 = skills.ensure_weapon_selected(session, skills.WEAPON_SUPER)
                    frames += fw2
            if snap_wait is None:
                break
        if snap_wall is None:
            break

    if snap_wall is not None:
        _restore(session, snap_wall)
    return False, frames, "wave_gate_reverse_failed"


def solve_crab_gate_suitless_glitch(
    session: Any,
    *,
    walk_to_n1: bool = True,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Crab Gate Room (``0xD08A n2->n1``) Suitless Green Gate Glitch.

    Drops from ``n2`` into the flooded lower chamber, triggers the green gate
    ``(14, 7)`` right-to-left via :func:`try_gate_glitch` (works suitless even
    without HiJump!), and optionally walks left through the opened gate toward ``n1``.
    """
    if _deadline_exceeded(deadline):
        return False, 0, "deadline"

    gates = find_closed_gates(session)
    gate = gates[0] if gates else None
    frames = 0

    # Navigate left from n2 (x ~ 984, y ~ 139) down to the right side of gate (14, 7) (x ~ 247, y ~ 171),
    # hopping over any mid-room steps/ledges if horizontal progress stalls.
    if gate is not None:
        gate_right_x = (gate.gx + 1) * 16 + 12
        prev_x = int(session.state.samus_x)
        stall = 0
        for _ in range(520):
            if _deadline_exceeded(deadline):
                return False, frames, "deadline"
            st = session.state
            if int(st.samus_x) <= gate_right_x + 12 and int(st.vertical_direction) == 0 and int(st.samus_y) >= 150:
                break
            _step(session, "LEFT", reason="hg_crab_approach")
            frames += 1
            cur_x = int(session.state.samus_x)
            if cur_x == prev_x and int(session.state.vertical_direction) == 0:
                stall += 1
                if stall >= 5:
                    # Hop left over the blocking step/ledge!
                    frames += _step_n(session, 16, "A", "LEFT", reason="hg_crab_hop_step")
                    stall = 0
            else:
                prev_x = cur_x
                stall = 0

        ok, fg, msg = try_gate_glitch(session, gate, prefer_super=True, wait_open_frames=78, deadline=deadline)
        frames += fg
        if not ok:
            return False, frames, f"crab_gate:{msg}"

    if walk_to_n1:
        for _ in range(180):
            if _deadline_exceeded(deadline):
                break
            st = session.state
            if int(st.room_id) != ROOM_CRAB_GATE or int(st.samus_x) <= 72:
                break
            _step(session, "LEFT", reason="hg_crab_walk_n1")
            frames += 1
        ok_pos = int(session.state.room_id) != ROOM_CRAB_GATE or int(session.state.samus_x) <= 180
        return ok_pos, frames, "crab_gate_suitless_ok" if ok_pos else "crab_gate_walk_blocked"

    return True, frames, "crab_gate_opened"


def farm_un_farming_gamets(
    session: Any,
    *,
    target_health: int | None = None,
    target_missiles: int | None = None,
    target_supers: int | None = None,
    max_frames: int = 600,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Farm rising Gamets (``0xF213``) at pipe ``(304, 448)`` in ``0xAF72``."""
    frames = 0
    if int(session.state.samus_y) < 520:
        return False, 0, "bb_ceiling_requires_lower_entry"

    _, fs = _stand_fully(session)
    frames += fs
    _, fw = skills.ensure_weapon_selected(session, skills.WEAPON_BEAM)
    frames += fw

    def _done() -> bool:
        st = session.state
        if target_health is not None and int(st.health) < min(target_health, int(st.max_health)):
            return False
        if target_missiles is not None and int(st.missiles) < min(target_missiles, int(st.max_missiles)):
            return False
        if target_supers is not None and int(st.super_missiles) < min(target_supers, int(st.max_supers)):
            return False
        return True

    # Position at x ~ 274 facing RIGHT toward the Gamet pipe at x = 304.
    frames += _walk_to_x(session, 274, tol=6, max_frames=120)
    frames += _face_direction(session, "RIGHT", max_frames=12)

    for i in range(max_frames):
        if _done():
            return True, frames, "gamet_farm_ok"
        if _deadline_exceeded(deadline):
            break
        buf = _ram_buf(session)
        es = [e for e in (enemies_from_ram(buf) if buf is not None else ()) if e.enemy_id == _ENEMY_GAMET]
        rising = [e for e in es if 270 <= e.x <= 336 and 375 <= e.y <= 435]
        if rising and i % 4 == 0:
            _step(session, "X", reason="hg_farm_shoot")
        elif i % 36 == 20:
            # Briefly sweep over pipe x=298 to collect drops, then step back to x=274.
            frames += _walk_to_x(session, 298, tol=6, max_frames=22)
            frames += _walk_to_x(session, 274, tol=6, max_frames=22)
            frames += _face_direction(session, "RIGHT", max_frames=8)
            continue
        else:
            _step(session, reason="hg_farm_wait")
        frames += 1
    return _done(), frames, "gamet_farm_ok" if _done() else "gamet_farm_partial"


def solve_un_farming_gate_glitch(
    session: Any,
    *,
    farm_if_needed: bool = True,
    prefer_super: bool = False,
    walk_through: bool = True,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Upper Norfair Farming Room (``0xAF72``) Gate Glitch With Farming.

    Drops through row-18 shot blocks ``(14, 18)``/``(16, 18)`` into the lower
    chamber, farms Gamets at ``(304, 448)`` if ammo/HP is low, executes the
    blue gate glitch on ``(6, 21)`` (Missile or Super), and walks left through.
    """
    if _deadline_exceeded(deadline):
        return False, 0, "deadline"

    frames = 0
    # Phase 1: If still in upper corridor (y < 320, from n1 OR n3), break row-18 shot block and drop down.
    if int(session.state.samus_y) < 320:
        _, fw = skills.ensure_weapon_selected(session, skills.WEAPON_BEAM)
        frames += fw
        # Walk to x=212 first to step cleanly off the r13 floating platform (if entered via n1/n3)
        # onto the r17..18 floor (y >= 250), then position directly over shot block (14, 18) at x=232!
        frames += _walk_to_x(session, 212, tol=8, max_frames=160)
        frames += _step_n(
            session,
            45,
            stop=lambda: int(session.state.samus_y) >= 250 and int(session.state.vertical_direction) == 0,
            reason="hg_unf_land_r18",
        )
        frames += _walk_to_x(session, 232, tol=4, max_frames=60)

        def _r18_open() -> bool:
            c = _read_clipdata(session)
            if c is None or c.clip.shape[0] <= 18 or c.clip.shape[1] <= 16:
                return False
            return int(c.clip[18, 14]) == 0 or int(c.clip[18, 16]) == 0

        if not _r18_open() and bool(session.state.morph_ball) and bool(session.state.bombs):
            ok_m, fm = _morph(session)
            frames += fm
            if ok_m:
                _, fwb = skills.ensure_weapon_selected(session, skills.WEAPON_BEAM)
                frames += fwb
                _step(session, "X", reason="hg_unf_bomb_floor")
                frames += 1
                frames += _step_n(
                    session,
                    95,
                    stop=lambda: _r18_open() or int(session.state.samus_y) >= 380,
                    reason="hg_unf_bomb_wait",
                )

        if not _r18_open():
            _, fu = _stand_fully(session, max_frames=24)
            frames += fu
            frames += _face_direction(session, "RIGHT", max_frames=12)
            # Break (14, 18) at x=224..239 or (16, 18) at x=256..271 via short hop + DOWN+X.
            for i in range(48):
                if _r18_open():
                    break
                if i % 8 == 0:
                    frames += _step_n(session, 4, "A", reason="hg_unf_hop")
                    _step(session, "DOWN", "X", reason="hg_unf_down_shot")
                    frames += 1
                elif i % 8 == 4:
                    _step(session, "L", "X", reason="hg_unf_break_floor")
                    frames += 1
                else:
                    _step(session, "DOWN", reason="hg_unf_aim_down")
                    frames += 1

        # Move directly over the broken tile (x=236 for col 14, x=264 for col 16) and drop to bottom floor!
        cd = _read_clipdata(session)
        drop_x = (
            236
            if (cd is not None and cd.clip.shape[0] > 18 and cd.clip.shape[1] > 14 and int(cd.clip[18, 14]) == 0)
            else 264
        )
        for _ in range(160):
            if int(session.state.samus_y) >= 380 and int(session.state.vertical_direction) == 0:
                break
            dx = drop_x - int(session.state.samus_x)
            if abs(dx) > 4:
                _step(session, "RIGHT" if dx > 0 else "LEFT", reason="hg_unf_drop")
            else:
                _step(session, reason="hg_unf_fall")
            frames += 1
        if _is_morphed(session.state):
            _, fu2 = _stand_fully(session, max_frames=24)
            frames += fu2

    # Phase 2: Farm Gamets if out of ammo or critically low HP.
    st = session.state
    need_ammo = (int(st.missiles) == 0 and int(st.super_missiles) == 0)
    if farm_if_needed and (need_ammo or int(st.health) <= 35):
        _, ff, _ = farm_un_farming_gamets(
            session,
            target_health=min(80, int(st.max_health)) if int(st.health) <= 35 else None,
            target_missiles=2 if need_ammo and int(st.max_missiles) > 0 else None,
            max_frames=360,
            deadline=deadline,
        )
        frames += ff

    # Phase 3: Approach gate (6, 21) from right (hopping over the 1-tile lip at col 12 / x=197!) and glitch it open!
    gates = find_closed_gates(session)
    if gates:
        gate = gates[0]
        target_gx = (gate.gx + 1) * 16 + 10
        prev_x = int(session.state.samus_x)
        stall = 0
        for _ in range(220):
            if int(session.state.samus_x) <= target_gx + 8 and int(session.state.vertical_direction) == 0:
                break
            _step(session, "LEFT", reason="hg_unf_approach")
            frames += 1
            cur_x = int(session.state.samus_x)
            if cur_x == prev_x and int(session.state.vertical_direction) == 0:
                stall += 1
                if stall >= 4:
                    frames += _step_n(session, 14, "A", "LEFT", reason="hg_unf_hop_lip")
                    stall = 0
            else:
                prev_x = cur_x
                stall = 0
        ok, fg, msg = try_gate_glitch(session, gate, prefer_super=prefer_super, wait_open_frames=78, deadline=deadline)
        frames += fg
        if not ok:
            return False, frames, f"un_farming:{msg}"

    if walk_through:
        for _ in range(90):
            if int(session.state.samus_x) <= 78 or int(session.state.room_id) != ROOM_UN_FARMING:
                break
            _step(session, "LEFT", reason="hg_unf_through")
            frames += 1
        ok_x = int(session.state.samus_x) <= 88 or int(session.state.room_id) != ROOM_UN_FARMING
        return ok_x, frames, "un_farming_gate_ok" if ok_x else "un_farming_walk_blocked"
    return True, frames, "un_farming_gate_opened"


def solve_green_hill_zone_gate_glitch(
    session: Any,
    *,
    walk_through: bool = True,
    to_node: int | None = None,
    lock_color: str | None = None,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Green Hill Zone (``0x9E52 n3->n1/n2/n4``) Blue Gate Glitch.

    Walks left from ``n3`` ``(2008, 907)`` down to the right side of gate
    ``(100, 56..60)``, opens it right-to-left via :func:`try_gate_glitch`
    (works without HiJump or Wave!), walks left through the opened gate, and
    when ``to_node`` is specified guides ``HiJump``/``SpaceJump`` loadouts
    cleanly past the left-shaft bottleneck (``r28 -> r09``) or ``r23`` morph pipe.
    """
    if _deadline_exceeded(deadline):
        return False, 0, "deadline"

    frames = 0
    gates = find_closed_gates(session)
    if gates:
        gate = gates[0]
        target_gx = (gate.gx + 1) * 16 + 14
        prev_x = int(session.state.samus_x)
        stall = 0
        for _ in range(340):
            if _deadline_exceeded(deadline):
                return False, frames, "deadline"
            if int(session.state.samus_x) <= target_gx and int(session.state.vertical_direction) == 0:
                break
            _step(session, "LEFT", reason="hg_ghz_approach")
            frames += 1
            cur_x = int(session.state.samus_x)
            if cur_x == prev_x and int(session.state.vertical_direction) == 0:
                stall += 1
                if stall >= 4:
                    frames += _step_n(session, 14, "A", "LEFT", reason="hg_ghz_hop")
                    stall = 0
            else:
                prev_x = cur_x
                stall = 0

        ok, fg, msg = try_gate_glitch(session, gate, wait_open_frames=78, deadline=deadline)
        frames += fg
        if not ok:
            return False, frames, f"ghz_gate:{msg}"

        if walk_through:
            for _ in range(80):
                if int(session.state.samus_x) <= gate.gx * 16 - 24 or int(session.state.room_id) != ROOM_GREEN_HILL_ZONE:
                    break
                _step(session, "LEFT", reason="hg_ghz_through")
                frames += 1
            if not (int(session.state.samus_x) < gate.gx * 16 or int(session.state.room_id) != ROOM_GREEN_HILL_ZONE):
                return False, frames, "ghz_walk_blocked"

    # Post-gate navigation assist for loadouts where SpaceJump/HiJump stalls reactive_nav at r28 or r23!
    st = session.state
    if to_node in (1, 2) and (bool(st.space_jump) or bool(st.hi_jump)) and int(st.room_id) == ROOM_GREEN_HILL_ZONE:
        if bool(st.space_jump):
            _, fn1 = _nav_to_region(session, (360, 432), radius_px=72.0, max_frames=1400, stall_frames=150, deadline=deadline)
            frames += fn1
            if int(session.state.samus_y) > 220 and int(session.state.samus_x) <= 520:
                ok_c, fc = _climb_spacejump_to(
                    session,
                    ((344, 315), (256, 220), (240, 145)),
                    max_frames=280,
                    deadline=deadline,
                )
                frames += fc
                if ok_c:
                    return True, frames, "ghz_gate_glitch_sj_top_ok"
        elif bool(st.hi_jump):
            # Navigate left to the r28 shaft bottom, step out to x=368 (clear of the (18..19, 21)
            # overhang), and HiJump cleanly up to y<=260 -> land left on r20 (y<=315) for n1/n2!
            _, fn1 = _nav_to_region(session, (368, 432), radius_px=64.0, max_frames=1200, stall_frames=140, deadline=deadline)
            frames += fn1
            if int(session.state.samus_y) > 330 and int(session.state.samus_x) <= 460:
                _, fu = _stand_fully(session, max_frames=20)
                frames += fu
                frames += _walk_to_x(session, 368, tol=4, max_frames=60)
                frames += _step_n(session, 8, stop=lambda: int(session.state.vertical_direction) == 0, reason="hg_ghz_hj_settle")
                frames += _step_n(session, 18, "A", reason="hg_ghz_hj_up")
                frames += _step_n(session, 20, "A", "LEFT", reason="hg_ghz_hj_left")
                frames += _step_n(
                    session,
                    28,
                    "LEFT",
                    stop=lambda: int(session.state.vertical_direction) == 0 and int(session.state.samus_y) <= 325,
                    reason="hg_ghz_hj_land",
                )
            # For top-right door n2, use hard_climb_solvers' top-right walljump solver to cross
            # the r10 pit straight onto the n2 ledge (472, 139)!
            if to_node == 2 and int(session.state.room_id) == ROOM_GREEN_HILL_ZONE and int(session.state.samus_y) <= 340:
                from super_metroid.maprando import hard_climb_solvers as hcs

                _, f_tr, _ = hcs.solve_green_hill_top_right_walljump(
                    session,
                    (472, 139),
                    lock_color=lock_color,
                    deadline=deadline,
                )
                frames += f_tr
    elif to_node == 4 and bool(st.space_jump) and int(st.room_id) == ROOM_GREEN_HILL_ZONE:
        # Navigate near the r23..24 pipe entrance (c47 = x=752), SpaceJump up into the r23..24
        # corridor (y=368..399), morph at the 1-tile pipe mouth (x>=756), and roll right onto n4 (984, 392)!
        _, fn4 = _nav_to_region(session, (716, 440), radius_px=72.0, max_frames=1400, stall_frames=160, deadline=deadline)
        frames += fn4
        if int(session.state.samus_x) < 760 or int(session.state.samus_y) > 410:
            _, fc4 = _climb_spacejump_to(
                session,
                ((712, 405), (792, 384)),
                max_frames=220,
                deadline=deadline,
            )
            frames += fc4
        if 360 <= int(session.state.samus_y) <= 410 and int(session.state.samus_x) >= 748:
            ok_m4, fm4 = _morph(session)
            frames += fm4
            if ok_m4:
                for _ in range(220):
                    if int(session.state.samus_x) >= 980 or _deadline_exceeded(deadline):
                        break
                    _step(session, "RIGHT", reason="hg_ghz_n4_roll")
                    frames += 1

    return True, frames, "ghz_gate_glitch_ok" if gates else "ghz_gate_already_open"


def solve_kronic_boost_gate_glitch(
    session: Any,
    *,
    walk_to_n2: bool = True,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Kronic Boost Room (``0xAE74 n1/n4->n2``) Blue Gate Glitch.

    Drops down the right shaft (``x=416`` past ``r11`` -> ``x=456`` past ``r16`` ->
    ``x=420`` past ``r19``) onto the ``r24`` right ledge, run-jumps left across the
    pit onto the ``r24`` left ledge ``(293, 363)``, morphs and rolls left through
    the ``r23`` morph tunnel into the gate chamber, glitches gate ``(7, 21..24)``
    via :func:`try_gate_glitch` (works without HiJump or Wave!), and exits left to ``n2``.
    """
    if _deadline_exceeded(deadline):
        return False, 0, "deadline"

    frames = 0
    # Phase 1a: If starting from bottom door n3 (y > 410), climb up shaft onto r24 left ledge (293, 363)!
    if int(session.state.samus_y) > 410:
        # Step clear of the n3 doorway (x=360) so reactive_nav immediately sees the stepping-stone ledges!
        if int(session.state.samus_x) < 340:
            frames += _walk_to_x(session, 360, tol=8, max_frames=60)
        _, fn = _nav_to_region(
            session,
            (293, 363),
            radius_px=28.0,
            max_frames=1200,
            stall_frames=180,
            deadline=deadline,
        )
        frames += fn
        frames += _step_n(
            session,
            30,
            stop=lambda: int(session.state.vertical_direction) == 0 and int(session.state.samus_y) <= 385,
            reason="hg_kb_n3_settle",
        )
        if int(session.state.samus_y) > 400:
            return False, frames, f"kronic_n3_climb_failed:pos=({session.state.samus_x},{session.state.samus_y})"

    # Phase 1b: If in upper right shaft (y < 330, x > 220), descend onto r24 right ledge -> jump onto r24 left ledge!
    if int(session.state.samus_x) > 220 and int(session.state.samus_y) < 340:
        for _ in range(320):
            if _deadline_exceeded(deadline):
                return False, frames, "deadline"
            st = session.state
            sx, sy = int(st.samus_x), int(st.samus_y)
            if 350 <= sy <= 385 and sx >= 432 and int(st.vertical_direction) == 0:
                break
            if sy < 185:
                tx = 416
            elif sy < 265:
                tx = 456
            elif sy < 310:
                tx = 420
            else:
                tx = 468
            dx = tx - sx
            _step(session, "RIGHT" if dx > 4 else ("LEFT" if dx < -4 else ()), reason="hg_kb_descend")
            frames += 1

        # Back up to x=480 on r24 right ledge, run left past r19 ceiling (x <= 436), and jump across pit to r24 left!
        for _ in range(28):
            if int(session.state.samus_x) >= 480:
                break
            _step(session, "RIGHT", reason="hg_kb_runway")
            frames += 1
        for _ in range(38):
            _step(session, "LEFT", "B", reason="hg_kb_run_left")
            frames += 1
            if int(session.state.samus_x) <= 436:
                break
        for _ in range(40):
            _step(session, "A", "LEFT", "B", reason="hg_kb_jump_pit")
            frames += 1
            if int(session.state.samus_x) <= 308:
                break
        for _ in range(48):
            st = session.state
            if int(st.samus_x) <= 308 and int(st.vertical_direction) == 0:
                break
            _step(session, "LEFT", reason="hg_kb_land_left")
            frames += 1

    # Phase 2: Morph and roll LEFT through r23 morph tunnel into the gate chamber (x <= 164)!
    if int(session.state.samus_x) > 190:
        ok_m, fm = _morph(session)
        frames += fm
        if not ok_m:
            return False, frames, "kronic_morph_failed"
        for _ in range(190):
            if int(session.state.samus_x) <= 164:
                break
            _step(session, "LEFT", reason="hg_kb_roll_tunnel")
            frames += 1
        _, fu = _stand_fully(session, max_frames=24)
        frames += fu

    # Phase 3: Open gate (7, 21..24) via generalized try_gate_glitch and walk left to n2!
    gates = find_closed_gates(session)
    if gates:
        gate = gates[0]
        ok, fg, msg = try_gate_glitch(session, gate, wait_open_frames=78, deadline=deadline)
        frames += fg
        if not ok:
            return False, frames, f"kronic_gate:{msg}"

    if walk_to_n2:
        for _ in range(90):
            if int(session.state.samus_x) <= 68 or int(session.state.room_id) != ROOM_KRONIC_BOOST:
                break
            _step(session, "LEFT", reason="hg_kb_walk_n2")
            frames += 1
        ok_x = int(session.state.samus_x) <= 96 or int(session.state.room_id) != ROOM_KRONIC_BOOST
        return ok_x, frames, "kronic_boost_gate_ok" if ok_x else "kronic_walk_blocked"
    return True, frames, "kronic_boost_gate_opened"


def solve_big_pink_offscreen_super(
    session: Any,
    *,
    roll_through: bool = False,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Big Pink (``0x9D19 n13->n7``) Off-Screen Super Block.

    Navigates to the row-91 ledge below the bomb-block tunnel ``(62..63, 87)``,
    breaks the bomb blocks if solid, pushes ``cam_x`` right so the Super target
    ``(69, 87)`` remains loaded, steps back to ``x=903`` facing right, and
    fires a mid-jump horizontal Super Missile while running right to shatter
    ``(69, 87)`` off-screen.
    """
    if _deadline_exceeded(deadline):
        return False, 0, "deadline"
    if int(session.state.super_missiles) <= 0:
        return False, 0, "no_super_missiles"

    cd = _read_clipdata(session)
    if cd is not None and int(cd.clip[87, 69]) == 0:
        return True, 0, "super_block_already_broken"

    frames = 0
    # Phase 0: If starting from any other door (n1, n2, n3, n4, n5, n8, n9 — outside n6/n13 zone),
    # navigate cleanly via reactive_nav to the lower-right n13 staging ledge (968, 1451)!
    st0 = session.state
    if abs(int(st0.samus_x) - 960) > 100 or int(st0.samus_y) < 1140 or int(st0.samus_y) > 1480:
        # From bottom-right door n8 (984, 1675), step left clear of the doorway ledge first so
        # reactive_nav climbs immediately across all loadouts (including suitless SpringBall!).
        if int(st0.samus_y) > 1580 and int(st0.samus_x) > 900:
            frames += _walk_to_x(session, 860, tol=16, max_frames=90)
        _, fn = _nav_to_region(
            session,
            (968, 1451),
            radius_px=44.0,
            max_frames=2600,
            stall_frames=180,
            deadline=deadline,
        )
        frames += fn

    # Phase 1: If starting above r91 floor (e.g. n6 (984, 1165) or overhanging ledge y=1348..1417),
    # step clear of the c61 slope at x=976 and drop cleanly onto row 91 floor (y ~ 1451)!
    if int(session.state.samus_y) < 1435:
        if int(session.state.samus_y) < 1310:
            frames += _walk_to_x(session, 930, tol=8, max_frames=90)
            for _ in range(120):
                if int(session.state.samus_y) >= 1310:
                    break
                _step(session, "LEFT" if int(session.state.samus_x) > 936 else "RIGHT", reason="hg_bp_drop1")
                frames += 1
        # Clear of c61 slope (x=955 lies cleanly inside open cols 59..60 straight down to r91)!
        frames += _walk_to_x(session, 955, tol=6, max_frames=70)
        for _ in range(180):
            st = session.state
            if int(st.samus_y) >= 1444 and int(st.vertical_direction) == 0:
                break
            dx = 955 - int(st.samus_x)
            _step(session, "RIGHT" if dx > 6 else ("LEFT" if dx < -6 else ()), reason="hg_bp_drop2")
            frames += 1

    # Phase 2: Break bomb blocks (62..63, 87) if still solid!
    cd = _read_clipdata(session)
    if cd is not None and (int(cd.clip[87, 62]) != 0 or int(cd.clip[87, 63]) != 0):
        frames += _walk_to_x(session, 984, tol=8, max_frames=90)
        ok_m, fm = _morph(session)
        frames += fm
        if ok_m:
            if int(session.state.power_bombs) > 0:
                _, fw = skills.ensure_weapon_selected(session, skills.WEAPON_POWER_BOMB)
                frames += fw
                _step(session, "X", reason="hg_bp_pb")
                frames += 1
                frames += _step_n(
                    session,
                    140,
                    stop=lambda: (
                        (c := _read_clipdata(session)) is not None
                        and int(c.clip[87, 62]) == 0
                        and int(c.clip[87, 63]) == 0
                    ),
                    reason="hg_bp_pb_wait",
                )
            elif bool(session.state.bombs):
                _, fw = skills.ensure_weapon_selected(session, skills.WEAPON_BEAM)
                frames += fw
                # Bomb jump up next to (62, 87) to break the bomb blocks.
                for _ in range(3):
                    _step(session, "X", reason="hg_bp_bomb")
                    frames += 1
                    frames += _step_n(session, 58, reason="hg_bp_bomb_wait")
                    c = _read_clipdata(session)
                    if c is not None and int(c.clip[87, 62]) == 0 and int(c.clip[87, 63]) == 0:
                        break

    # Phase 3: Fully unmorph to standing y <= 1452, scroll cam_x right against col 62 wall!
    _, fu = _stand_fully(session, max_frames=36)
    frames += fu
    # Ensure standing height (if still under low overhang, step right first then unmorph).
    if int(session.state.samus_y) > 1454:
        frames += _walk_to_x(session, 968, tol=8, max_frames=60)
        _, fu2 = _stand_fully(session, max_frames=30)
        frames += fu2
    # Touch col 62 wall (x >= 975) to push cam_x right, then select Super Missile.
    frames += _walk_to_x(session, 984, tol=6, max_frames=60)
    ok_w, fw = skills.ensure_weapon_selected(session, skills.WEAPON_SUPER)
    frames += fw
    if not ok_w:
        return False, frames, "super_select_failed"

    snap_wall = _snapshot(session)
    for target_x in (906, 903, 908, 900):
        if _deadline_exceeded(deadline):
            break
        if snap_wall is not None:
            _restore(session, snap_wall)
        frames += _walk_to_x(session, target_x, tol=1, max_frames=85)
        frames += _face_direction(session, "RIGHT", max_frames=12)
        frames += _step_n(session, 4, reason="hg_bp_settle")
        snap_fire = _snapshot(session)
        for jf in (14, 12, 16, 10, 18, 8):
            if _deadline_exceeded(deadline):
                break
            if snap_fire is not None:
                _restore(session, snap_fire)
            # Neutral jump straight up for jf frames -> fire horizontal Super RIGHT -> hold RIGHT so camera follows!
            frames += _step_n(session, jf, "A", reason="hg_bp_jump")
            _step(session, "RIGHT", "X", reason="hg_bp_super")
            frames += 1
            broke = False
            for _ in range(52):
                cd = _read_clipdata(session)
                if cd is not None and int(cd.clip[87, 69]) == 0:
                    broke = True
                    break
                _step(session, "RIGHT", reason="hg_bp_follow")
                frames += 1
            if broke:
                if roll_through and bool(session.state.morph_ball):
                    # Neutral jump A + pure-DOWN mid-air morph enters the r87 tunnel (y=1399) cleanly
                    # across ALL loadouts (including HiJump speed/suitless!) and rolls to x >= 1136 outside n7!
                    frames += _walk_to_x(session, 976, tol=4, max_frames=50)
                    frames += _step_n(session, 8, stop=lambda: int(session.state.vertical_direction) == 0, reason="hg_bp_tun_settle")
                    snap_tun = _snapshot(session)
                    jf_order = (14, 12, 16, 10, 18, 8) if bool(session.state.hi_jump) else (18, 16, 14, 20, 12, 10)
                    for jf_t in jf_order:
                        if _deadline_exceeded(deadline):
                            break
                        if snap_tun is not None:
                            _restore(session, snap_tun)
                        frames += _step_n(session, jf_t, "A", reason="hg_bp_tun_jump")
                        for _ in range(4):
                            if int(session.state.pose) in _SETTLED_MORPH_POSES:
                                break
                            _step(session, "DOWN", reason="hg_bp_tun_morph")
                            frames += 1
                            _step(session, reason="hg_bp_tun_morph_gap")
                            frames += 1
                        rolled = False
                        for _ in range(180):
                            _step(session, "RIGHT", reason="hg_bp_tun_roll")
                            frames += 1
                            if int(session.state.samus_x) >= 1136 or int(session.state.room_id) != ROOM_BIG_PINK:
                                rolled = True
                                break
                            if int(session.state.samus_y) >= 1444 and int(session.state.samus_x) < 988:
                                break
                        if rolled or snap_tun is None:
                            break
                return True, frames, f"big_pink_offscreen_super_ok:x={target_x}:jf={jf}"
            if snap_fire is None:
                frames += _walk_to_x(session, 984, tol=6, max_frames=70)
                if int(session.state.super_missiles) <= 0:
                    return False, frames, "out_of_supers"
                _, fw2 = skills.ensure_weapon_selected(session, skills.WEAPON_SUPER)
                frames += fw2
        if snap_wall is None:
            break

    if snap_wall is not None:
        _restore(session, snap_wall)
    return False, frames, "big_pink_offscreen_super_failed"


def _ride_mama_turtle_to_peak(
    session: Any,
    *,
    deadline: float | None = None,
) -> tuple[bool, int]:
    """Wake Mama Turtle (``0xCF3F``) from ``n1`` and ride her shell zero-damage to ``(472, 445)``."""
    frames = 0
    _, fw = skills.ensure_weapon_selected(session, skills.WEAPON_BEAM)
    frames += fw

    # Walk right to x=395 (just outside Mama Turtle's sleeping shell).
    for _ in range(300):
        if _deadline_exceeded(deadline) or int(session.state.samus_x) >= 395:
            break
        _step(session, "RIGHT", reason="hg_mama_walk_in")
        frames += 1

    # Shoot L+X down-right to hit baby turtle #1 and wake Mama Turtle (y < 972).
    woke = False
    for f in range(180):
        if _deadline_exceeded(deadline):
            return False, frames
        _step(session, "RIGHT", "L", "X", reason="hg_mama_wake") if f % 6 == 0 else _step(session, "L", reason="hg_mama_wake_aim")
        frames += 1
        buf = _ram_buf(session)
        es = [e for e in (enemies_from_ram(buf) if buf is not None else ()) if e.enemy_id == 0xCF3F]
        if es and es[0].y < 972:
            woke = True
            break
    if not woke:
        return False, frames

    # Wait 14f for Mama Turtle to rise (y=960, yr=16 solid top shell), then jump onto center x=474!
    frames += _step_n(session, 14, reason="hg_mama_stand_wait")
    for _ in range(44):
        sx = int(session.state.samus_x)
        _step(session, "A", "RIGHT" if sx < 474 else ("LEFT" if sx > 476 else ()), reason="hg_mama_jump_shell")
        frames += 1

    # Ride Mama Turtle's shell straight up through the water surface (y=691) into dry air (y<=450)!
    for _ in range(280):
        if _deadline_exceeded(deadline):
            return False, frames
        buf = _ram_buf(session)
        es = [e for e in (enemies_from_ram(buf) if buf is not None else ()) if e.enemy_id == 0xCF3F]
        mx = es[0].x if es else 474
        sx = int(session.state.samus_x)
        _step(session, "RIGHT" if sx < mx - 3 else ("LEFT" if sx > mx + 3 else ()), reason="hg_mama_ride")
        frames += 1
        if int(session.state.samus_y) <= 450:
            return True, frames
    return int(session.state.samus_y) <= 480, frames


def _climb_flat_wall_wj(
    session: Any,
    wall_side: str,
    target_y: int,
    *,
    max_frames: int = 360,
    deadline: float | None = None,
) -> tuple[bool, int]:
    """Deterministic single-wall-jump climb up a flat vertical wall (0.03s, zero beam search)."""
    from super_metroid.maprando import hard_climb_solvers as hcs

    toward = "RIGHT" if wall_side == "RIGHT" else "LEFT"
    away = "LEFT" if wall_side == "RIGHT" else "RIGHT"
    frames = 0
    cd = _read_clipdata(session)
    if cd is None:
        return False, 0

    while frames < max_frames and not _deadline_exceeded(deadline):
        st = session.state
        if int(st.samus_y) <= target_y:
            return True, frames
        if int(st.vertical_direction) == 0:
            frames += _step_n(session, 3, away, reason="hg_fwj_setup_away")
            frames += _step_n(session, 3, toward, reason="hg_fwj_setup_in")
            frames += _step_n(session, 14, "A", toward, reason="hg_fwj_launch")
            continue
        if hcs._has_wall_side(cd, int(st.samus_x), int(st.samus_y), wall_side):
            f_before = int(getattr(session, "frame", 0))
            kicked = hcs._do_wall_kick(session, away, reason="hg_fwj")
            frames += max(1, int(getattr(session, "frame", f_before)) - f_before)
            if kicked:
                for _ in range(6):
                    _step(session, "A", away, reason="hg_fwj_arc_out")
                    frames += 1
                    if int(session.state.samus_y) <= target_y:
                        return True, frames
                for _ in range(28):
                    _step(session, "A", toward, reason="hg_fwj_arc_in")
                    frames += 1
                    cur = session.state
                    if int(cur.samus_y) <= target_y:
                        return True, frames
                    if int(cur.vertical_direction) == 2 and hcs._has_wall_side(cd, int(cur.samus_x), int(cur.samus_y), wall_side):
                        break
                continue
        if int(st.vertical_direction) == 1:
            _step(session, "A", toward, reason="hg_fwj_rise")
        else:
            _step(session, toward, reason="hg_fwj_fall")
        frames += 1

    return int(session.state.samus_y) <= target_y, frames


def solve_mama_turtle_shoot_down_right_item(
    session: Any,
    *,
    item_plm_slot: int | None = None,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Mama Turtle Room (``0xD055 n1/n6->n3``) Ride Mama Turtle + Shoot Down & Grab Right Item.

    When starting from ``n1`` (``y > 550``), wakes Mama Turtle (``0xCF3F``), rides
    her shell zero-damage into dry air ``(472, 445)``, spinjumps to the right wall
    ``col 44`` and single-wall-jumps onto safe ledge ``n6`` ``(715, 315)`` (works
    suitless without Gravity, SpaceJump, or HiJump in ~0.25s!). From ``n6``, shoots
    down the wall seam to shatter ``(44, 29)`` and morph-drops directly onto hidden
    right item ``n3`` ``(712, 472)`` (item bit ``0x8B``).
    """
    if _deadline_exceeded(deadline):
        return False, 0, "deadline"

    ITEM_BIT_MAMA_RIGHT = 0x8B
    if _item_bit_collected(session, ITEM_BIT_MAMA_RIGHT) or _plm_slot_cleared(session, item_plm_slot):
        return True, 0, "mama_turtle_item_already_collected"

    frames = 0
    # Phase 0: If starting in the lower chamber (e.g. from n1 (41, 903)), ride Mama Turtle to
    # dry-air peak (472, 445) and right-walljump cleanly onto safe ledge n6 (715, 315)!
    if int(session.state.samus_y) > 550 or int(session.state.samus_x) < 640:
        ok_ride, fr = _ride_mama_turtle_to_peak(session, deadline=deadline)
        frames += fr
        if not ok_ride:
            return False, frames, "mama_turtle_ride_failed"

        # Spinjump RIGHT off Mama Turtle's shell across dry air to hit flat right wall col 44 (x>=688)!
        frames += _step_n(session, 6, "RIGHT", "B", reason="hg_mama_run_shell")
        for _ in range(130):
            if _deadline_exceeded(deadline) or int(session.state.samus_x) >= 688:
                break
            _step(session, "A", "RIGHT", "B", reason="hg_mama_jump_rwall")
            frames += 1

        ok_wj, fwj = _climb_flat_wall_wj(session, "RIGHT", 295, max_frames=360, deadline=deadline)
        frames += fwj
        if not ok_wj and not _deadline_exceeded(deadline):
            from super_metroid.maprando import hard_climb_solvers as hcs

            ok_wj, fwj2, _ = hcs.perform_hard_walljump_climb(session, (705, 295), max_frames=400, deadline=deadline)
            frames += fwj2
        frames += _step_n(
            session,
            28,
            "RIGHT",
            stop=lambda: int(session.state.vertical_direction) == 0 and int(session.state.samus_y) <= 345,
            reason="hg_mama_land_n6",
        )
        if not (int(session.state.samus_x) >= 680 and int(session.state.samus_y) <= 350):
            return False, frames, f"mama_turtle_reach_n6_failed:wj={ok_wj}:pos=({session.state.samus_x},{session.state.samus_y})"

    _, fs = _stand_fully(session)
    frames += fs
    _, fw = skills.ensure_weapon_selected(session, skills.WEAPON_BEAM)
    frames += fw

    # Phase 1: From n6 safe ledge (cols 44..45, r20..21), align on the slope edge x=705
    # and short-jump + DOWN+X so the shot skims straight down the x=704 wall seam into (44, 29),
    # revealing hidden item 0x8B (clipdata 0x0C -> 0x08 -> 0x0B) while Samus stays safe on n6!
    for sx_t in (705, 703, 707, 701):
        cd = _read_clipdata(session)
        if cd is not None and int(cd.clip[29, 44]) != 0xC:
            break
        frames += _walk_to_x(session, sx_t, tol=1, max_frames=30)
        for f in range(14):
            _step(session, "A", "DOWN", "X", reason="hg_mama_shoot_down") if f in (4, 8) else _step(session, "A", "DOWN", reason="hg_mama_aim_down")
            frames += 1
        for _ in range(45):
            _step(session, "RIGHT", reason="hg_mama_reveal_wait")
            frames += 1
            cd = _read_clipdata(session)
            if cd is not None and int(cd.clip[29, 44]) == 0xB:
                break

    # Wait briefly if tile is still in mid-reveal (0x8 -> 0xB).
    for _ in range(24):
        cd = _read_clipdata(session)
        if cd is None or int(cd.clip[29, 44]) in (0x0, 0xB):
            break
        _step(session, "RIGHT", reason="hg_mama_finish_reveal")
        frames += 1

    # Phase 2: Drop down hugging the right wall in Morph (or Spinjump if no Morph) to enter the
    # 1-tile niche (44, 29) = (712, 472) and collect item 0x8B cleanly!
    if bool(session.state.morph_ball):
        _, fm = _morph(session)
        frames += fm
        for _ in range(30):
            if int(session.state.samus_x) <= 696:
                break
            _step(session, "LEFT", reason="hg_mama_roll_off")
            frames += 1
    else:
        for _ in range(25):
            if int(session.state.samus_x) <= 702:
                break
            _step(session, "LEFT", reason="hg_mama_step_off")
            frames += 1
        frames += _step_n(session, 8, "A", "LEFT", reason="hg_mama_spin_off")

    for _ in range(110):
        if _item_bit_collected(session, ITEM_BIT_MAMA_RIGHT) or _plm_slot_cleared(session, item_plm_slot):
            return True, frames, "mama_turtle_right_item_collected"
        if _deadline_exceeded(deadline):
            break
        _step(session, "RIGHT", reason="hg_mama_hug_wall")
        frames += 1

    ok = _item_bit_collected(session, ITEM_BIT_MAMA_RIGHT) or _plm_slot_cleared(session, item_plm_slot)
    return ok, frames, "mama_turtle_right_item_collected" if ok else "mama_turtle_right_item_missed"


def _mama_turtle_enemy(session: Any) -> Enemy | None:
    """Return the live Mama Turtle (``0xCF3F``) enemy struct from read-only WRAM."""
    buf = _ram_buf(session)
    if buf is None:
        return None
    for e in enemies_from_ram(buf):
        if e.enemy_id == _ENEMY_MAMA_TURTLE:
            return e
    return None


def _ride_awake_mama_turtle_from_perch(
    session: Any,
    *,
    deadline: float | None = None,
) -> tuple[bool, int]:
    """From upper-right ``n3``, land on the safe ``r49`` slope perch and ride awake Mama Turtle to ``y<=452``."""
    frames = 0
    # 0. If still at/inside the n3 1-tile niche (44, 29) (y<=512, x>=694), dismiss any active
    # item pickup fanfare and roll LEFT out of the niche so holding RIGHT never pins Samus inside!
    if int(session.state.samus_y) <= 512 and int(session.state.samus_x) >= 694:
        for f in range(220):
            if _deadline_exceeded(deadline) or int(session.state.health) <= 0:
                return False, frames
            if int(session.state.samus_y) >= 516:
                break
            if f % 8 == 0:
                _step(session, "LEFT", "A", reason="hg_mama_clear_n3_niche")
            else:
                _step(session, "LEFT", reason="hg_mama_clear_n3_niche")
            frames += 1

    # 1. Hold RIGHT to land safely on the col-44 r49..r53 slope perch (715, 773), well above Mama Turtle!
    if int(session.state.samus_y) < 750 or int(session.state.vertical_direction) != 0:
        for _ in range(130):
            if _deadline_exceeded(deadline) or int(session.state.health) <= 0:
                return False, frames
            _step(session, "RIGHT", reason="hg_mama_perch_land")
            frames += 1
            if int(session.state.vertical_direction) == 0 and int(session.state.samus_y) >= 750:
                break

    if _is_morphed(session.state):
        _, fu = _stand_fully(session, max_frames=24)
        frames += fu

    if int(session.state.samus_y) < 730 or int(session.state.samus_y) > 840:
        return False, frames

    # 2. Wait on the safe perch until patrolling Mama Turtle crosses [425..445] moving LEFT;
    # she bounces off the left wall (x=348) and arrives under Samus right as Samus drops onto her top shell!
    prev_mx: int | None = None
    for _ in range(320):
        if _deadline_exceeded(deadline) or int(session.state.health) <= 0:
            return False, frames
        m = _mama_turtle_enemy(session)
        if m is None:
            return False, frames
        if prev_mx is not None and m.x < prev_mx and 425 <= m.x <= 445:
            break
        prev_mx = m.x
        _step(session, reason="hg_mama_perch_wait")
        frames += 1

    # 3. Step LEFT 18f off the r49 slope into open water, then track Mama Turtle's X onto her top shell!
    frames += _step_n(session, 18, "LEFT", reason="hg_mama_perch_drop")
    for _ in range(150):
        if _deadline_exceeded(deadline) or int(session.state.health) <= 0:
            return False, frames
        m = _mama_turtle_enemy(session)
        if m is None:
            return False, frames
        sx, sy = int(session.state.samus_x), int(session.state.samus_y)
        d = ("LEFT",) if sx > m.x + 2 else (("RIGHT",) if sx < m.x - 2 else ())
        _step(session, *d, reason="hg_mama_track_shell")
        frames += 1
        if sy >= 905 and int(session.state.vertical_direction) == 0:
            break

    if int(session.state.health) <= 0 or int(session.state.samus_y) >= 940:
        return False, frames

    # 4. Ride Mama Turtle's shell straight up into dry air (y <= 452) with zero damage!
    for _ in range(280):
        if _deadline_exceeded(deadline) or int(session.state.health) <= 0:
            return False, frames
        m = _mama_turtle_enemy(session)
        if m is None:
            return False, frames
        sx, sy = int(session.state.samus_x), int(session.state.samus_y)
        d = ("LEFT",) if sx > m.x + 3 else (("RIGHT",) if sx < m.x - 3 else ())
        _step(session, *d, reason="hg_mama_ride_up")
        frames += 1
        if sy <= 452:
            return True, frames
    return int(session.state.samus_y) <= 465 and int(session.state.health) > 0, frames


def solve_mama_turtle_ride_to_n2(
    session: Any,
    *,
    item_plm_slot: int | None = None,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Mama Turtle Room (``0xD055 n1/n3->n2``) Ride Mama Turtle + Space Jump to top item ``n2``.

    Collects top-middle item ``n2`` ``(504, 168)`` (item bit ``0x8A``) zero-damage
    suitless by riding Mama Turtle (sleeping from ``n1``, or awake from the safe
    ``r49`` perch when starting at ``n3``) into dry air ``y<=452``, then climbing
    directly to ``(504, 168)`` via :func:`hard_climb_solvers.perform_space_jump_climb`.
    """
    if _deadline_exceeded(deadline):
        return False, 0, "deadline"

    ITEM_BIT_MAMA_TOP = 0x8A

    def _got_n2() -> bool:
        return _item_bit_collected(session, ITEM_BIT_MAMA_TOP) or _plm_slot_cleared(session, item_plm_slot)

    if _got_n2():
        return True, 0, "mama_turtle_n2_already_collected"

    st0 = session.state
    if not bool(st0.space_jump):
        return False, 0, "mama_turtle_n2_missing_spacejump"

    frames = 0
    # Phase 1: Ride Mama Turtle up to dry-air peak (y <= 452) if not already perched in dry air.
    if not (int(st0.samus_y) <= 460 and int(st0.samus_x) < 620 and int(st0.vertical_direction) == 0):
        mama = _mama_turtle_enemy(session)
        awake_or_n3 = (
            int(st0.samus_x) >= 600
            or (int(st0.samus_y) < 700 and int(st0.samus_x) >= 500)
            or (mama is not None and mama.y < 972 and int(st0.samus_x) >= 500)
        )
        if awake_or_n3:
            ok_ride, fr = _ride_awake_mama_turtle_from_perch(session, deadline=deadline)
        else:
            ok_ride, fr = _ride_mama_turtle_to_peak(session, deadline=deadline)
        frames += fr
        if not ok_ride or int(session.state.health) <= 0:
            return False, frames, "mama_turtle_n2_ride_failed"

    # Phase 2: Dry-air Space Jump straight up to top item n2 (504, 168)!
    from super_metroid.maprando import hard_climb_solvers as hcs

    _, fsj, sj_msg = hcs.perform_space_jump_climb(
        session,
        target_y=168,
        target_x=504,
        max_frames=380,
        stop_pred=_got_n2,
        deadline=deadline,
    )
    frames += fsj
    if not _got_n2() and int(session.state.health) > 0 and not _deadline_exceeded(deadline):
        # Final short nudge toward (504, 168) if SpaceJump stopped just below/beside the pedestal.
        _, fsj2, _ = hcs.perform_space_jump_climb(
            session,
            target_y=148,
            target_x=504,
            max_frames=140,
            stop_pred=_got_n2,
            deadline=deadline,
        )
        frames += fsj2

    ok = _got_n2() and int(session.state.health) > 0
    return ok, frames, "mama_turtle_n2_collected" if ok else f"mama_turtle_n2_missed:{sj_msg}"


def solve_mama_turtle_n3_to_n1(
    session: Any,
    *,
    lock_color: str | None = None,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Mama Turtle Room (``0xD055 n3->n1``) Zero-damage return from right item ``n3`` to left door ``n1``.

    Drops safely onto the ``r49`` slope perch ``(715, 773)``, rides awake Mama Turtle
    into dry air ``y<=452``, crosses dry air left to ``x<=345``, unspins and glides
    through the ``r53..r56`` opening directly onto the safe ``r57`` tunnel floor
    ``(280, 891)`` (where Mama Turtle cannot enter), and walks left out ``n1``.
    """
    if _deadline_exceeded(deadline):
        return False, 0, "deadline"

    st0 = session.state
    if int(st0.room_id) != ROOM_MAMA_TURTLE:
        return False, 0, "wrong_room"
    # Only engage when starting away from n1 (e.g. n3 drop or right side of pit).
    if int(st0.samus_x) <= 300 and int(st0.samus_y) >= 860:
        return False, 0, "already_in_n1_tunnel"

    frames = 0
    # Phase 1: Ride awake Mama Turtle from safe r49 perch up to dry-air peak (y <= 452).
    ok_ride, fr = _ride_awake_mama_turtle_from_perch(session, deadline=deadline)
    frames += fr
    if not ok_ride or int(session.state.health) <= 0:
        return False, frames, "mama_n3_to_n1_ride_failed"

    # Phase 2: Cross dry air LEFT to x <= 345 (clear of pit before dropping into r53..r56 tunnel).
    if bool(session.state.space_jump):
        from super_metroid.maprando import hard_climb_solvers as hcs

        _, fsj, _ = hcs.perform_space_jump_climb(
            session,
            target_y=100,
            target_x=335,
            max_frames=280,
            stop_pred=lambda: int(session.state.samus_x) <= 345,
            deadline=deadline,
        )
        frames += fsj
    else:
        frames += _step_n(session, 4, "LEFT", "B", reason="hg_mama_n1_run_left")
        for _ in range(120):
            if _deadline_exceeded(deadline) or int(session.state.samus_x) <= 345 or int(session.state.health) <= 0:
                break
            _step(session, "A", "LEFT", "B", reason="hg_mama_n1_spin_left")
            frames += 1

    # Phase 3: Unspin (1f UP) to cancel spin drift, drop past r23/r33 ledges to y>=560,
    # then hold LEFT to glide straight into r53..r56 tunnel onto r57 (280, 891)!
    _step(session, "UP", reason="hg_mama_n1_unspin")
    frames += 1
    for _ in range(180):
        if _deadline_exceeded(deadline) or int(session.state.health) <= 0:
            return False, frames, "mama_n3_to_n1_drop_aborted"
        st = session.state
        if int(st.samus_y) >= 560:
            break
        dx = 330 - int(st.samus_x)
        _step(session, "RIGHT" if dx > 6 else ("LEFT" if dx < -6 else ()), reason="hg_mama_n1_align_drop")
        frames += 1

    for _ in range(220):
        if _deadline_exceeded(deadline) or int(session.state.health) <= 0:
            return False, frames, "mama_n3_to_n1_tunnel_aborted"
        if int(session.state.samus_x) <= 280:
            break
        _step(session, "LEFT", reason="hg_mama_n1_enter_tunnel")
        frames += 1

    if int(session.state.samus_x) > 300 or int(session.state.health) <= 0:
        return False, frames, f"mama_n3_to_n1_missed_tunnel:pos=({session.state.samus_x},{session.state.samus_y})"

    # Phase 4: Safely inside n1 tunnel (x <= 280, y >= 875)! Open & exit blue door directly,
    # or walk close to n1 so runner's reactive_nav handles any colored door lock.
    is_blue = lock_color is None or str(lock_color).lower() in ("", "blue")
    if is_blue:
        _, fw = skills.ensure_weapon_selected(session, skills.WEAPON_BEAM)
        frames += fw
        for f in range(300):
            if _deadline_exceeded(deadline) or int(session.state.health) <= 0:
                break
            st = session.state
            if int(st.room_id) != ROOM_MAMA_TURTLE or int(st.door_transition) != 0:
                return True, frames, "mama_n3_to_n1_exited"
            if int(st.samus_x) <= 105 and f % 6 == 0:
                _step(session, "LEFT", "X", reason="hg_mama_n1_open_exit")
            else:
                _step(session, "LEFT", reason="hg_mama_n1_walk_exit")
            frames += 1
        st = session.state
        exited = int(st.room_id) != ROOM_MAMA_TURTLE or int(st.door_transition) != 0
        return exited or int(st.samus_x) <= 120, frames, "mama_n3_to_n1_exited" if exited else "mama_n3_to_n1_tunnel_ok"

    for _ in range(180):
        if _deadline_exceeded(deadline) or int(session.state.samus_x) <= 105:
            break
        _step(session, "LEFT", reason="hg_mama_n1_approach_locked")
        frames += 1
    return int(session.state.samus_x) <= 280 and int(session.state.health) > 0, frames, "mama_n3_to_n1_tunnel_ok"


def solve_blue_brinstar_boulder_right_exit(
    session: Any,
    *,
    lock_color: str | None = None,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Blue Brinstar Boulder Room (``0xA1AD n2/n3->n2``) High-Tide Crouch Jump + Down Grab.

    Suitless (no Gravity, HiJump, or SpaceJump) water escape back out right door ``n2``
    (``c30, r06..r09``): synchronizes with the oscillating room tide (``$195E`` in
    ``168..184``), opens the ``c30`` door cap as the tide rises into ``172..178``,
    aligns flush against ``c30`` (``x=475``), waits for peak high tide (``$195E<=169``),
    crouches cleanly (``pose 0x27/0x28``), and executes a Crouch Jump (``A`` x24f) +
    Down Grab (``A+DOWN`` x2f, shrinking ``y_radius`` ``19->10``) + ``A+RIGHT``
    directly through the open ``r09`` doorway with zero damage.
    """
    if _deadline_exceeded(deadline):
        return False, 0, "deadline"

    st0 = session.state
    if int(st0.room_id) != ROOM_BLUE_BRINSTAR_BOULDER:
        return False, 0, "wrong_room"
    # Only engage on the right water side when lacking Gravity/HiJump/SpaceJump.
    if int(st0.samus_x) < 380:
        return False, 0, "boulder_not_right_side"
    if bool(int(st0.equipped_items) & ram.GRAVITY_MASK) or bool(st0.hi_jump) or bool(st0.space_jump):
        return False, 0, "boulder_trivial_movement"

    frames = 0
    lc = str(lock_color or "blue").strip().lower()

    # Phase 1: Land cleanly on the safe right floor (r13, y=187, x=400..475).
    for _ in range(70):
        if _deadline_exceeded(deadline) or int(session.state.health) <= 0:
            return False, frames, "boulder_land_aborted"
        if int(session.state.room_id) != ROOM_BLUE_BRINSTAR_BOULDER or int(session.state.door_transition) != 0:
            return True, frames, "boulder_already_exited"
        if int(session.state.vertical_direction) == 0:
            break
        _step(session, reason="hg_boulder_land")
        frames += 1

    _, fu = _stand_fully(session, max_frames=24)
    frames += fu

    for _attempt in range(2):
        if _deadline_exceeded(deadline) or int(session.state.health) <= 0:
            break

        # Phase 2: Stage at x=456 facing RIGHT and wait for tide rising toward high tide ($195E in 172..178).
        frames += _walk_to_x(session, 456, tol=2, max_frames=60)
        frames += _face_direction(session, "RIGHT", max_frames=10)
        prev_fx = _read_u16(session, _ADDR_FX_BASE_Y, 176)
        for _ in range(360):
            if _deadline_exceeded(deadline) or int(session.state.health) <= 0:
                return False, frames, "boulder_tide_aborted"
            fx = _read_u16(session, _ADDR_FX_BASE_Y, 176)
            if (fx < prev_fx and 172 <= fx <= 178) or fx <= 168:
                break
            prev_fx = fx
            _step(session, reason="hg_boulder_wait_tide")
            frames += 1

        # Phase 3: Open c30 right door cap (r06..r09) using the lock-appropriate weapon.
        cd = _read_clipdata(session)
        if cd is None or int(cd.clip[9, 30]) != 0:
            if lc == "yellow" and int(session.state.power_bombs) > 0 and bool(session.state.morph_ball):
                for _ in range(40):
                    if int(session.state.samus_x) >= 472:
                        break
                    _step(session, "RIGHT", reason="hg_boulder_pb_pos")
                    frames += 1
                ok_m, fm = _morph(session)
                frames += fm
                if ok_m:
                    _, fw = skills.ensure_weapon_selected(session, skills.WEAPON_POWER_BOMB)
                    frames += fw
                    _step(session, "X", reason="hg_boulder_pb_drop")
                    frames += 1
                    frames += _step_n(
                        session,
                        130,
                        stop=lambda: (c := _read_clipdata(session)) is not None and int(c.clip[9, 30]) == 0,
                        reason="hg_boulder_pb_wait",
                    )
                _, fu2 = _stand_fully(session, max_frames=24)
                frames += fu2
            else:
                if lc == "green" and int(session.state.super_missiles) > 0:
                    want_w, rounds = skills.WEAPON_SUPER, 2
                elif lc == "red":
                    if int(session.state.super_missiles) > 0:
                        want_w, rounds = skills.WEAPON_SUPER, 2
                    elif int(session.state.missiles) >= 5:
                        want_w, rounds = skills.WEAPON_MISSILE, 6
                    else:
                        return False, frames, "boulder_no_red_ammo"
                else:
                    want_w, rounds = skills.WEAPON_BEAM, 1
                _, fw = skills.ensure_weapon_selected(session, want_w)
                frames += fw
                for _ in range(rounds):
                    cd = _read_clipdata(session)
                    if cd is not None and int(cd.clip[9, 30]) == 0:
                        break
                    for f in range(28):
                        if f in (8, 14, 20):
                            _step(session, "A", "R", "X", reason="hg_boulder_cap_shot")
                        else:
                            _step(session, "A", "R", reason="hg_boulder_cap_jump")
                        frames += 1
                    for _ in range(36):
                        if int(session.state.vertical_direction) == 0:
                            break
                        _step(session, reason="hg_boulder_cap_land")
                        frames += 1

        # Phase 4: Push flush against c30 (x==475), clear wall-push pose 0x89 -> 0x01/0x02,
        # wait for peak high tide ($195E <= 169), crouch cleanly (pose 0x27/0x28), and
        # execute Crouch Jump (A x24f) + Down Grab (A+DOWN x2f) + A+RIGHT into n2!
        for _ in range(48):
            if int(session.state.samus_x) >= 475:
                break
            _step(session, "RIGHT", reason="hg_boulder_flush")
            frames += 1
        for _ in range(10):
            if int(session.state.pose) in (0x01, 0x02):
                break
            _step(session, reason="hg_boulder_neutral")
            frames += 1
        for _ in range(90):
            if _read_u16(session, _ADDR_FX_BASE_Y, 169) <= 169:
                break
            _step(session, reason="hg_boulder_high_tide")
            frames += 1
        for _ in range(14):
            if int(session.state.pose) in _CROUCH_REST_POSES:
                break
            _step(session, "DOWN", reason="hg_boulder_crouch")
            frames += 1

        frames += _step_n(session, 24, "A", reason="hg_boulder_crouch_jump")
        _step(session, "A", "DOWN", reason="hg_boulder_down_grab1")
        _step(session, "A", "DOWN", reason="hg_boulder_down_grab2")
        frames += 2
        for _ in range(45):
            if _deadline_exceeded(deadline) or int(session.state.health) <= 0:
                break
            _step(session, "A", "RIGHT", reason="hg_boulder_enter_door")
            frames += 1
            st = session.state
            if int(st.room_id) != ROOM_BLUE_BRINSTAR_BOULDER or int(st.door_transition) != 0:
                return True, frames, "boulder_crouch_downgrab_exit_ok"

    st = session.state
    exited = int(st.room_id) != ROOM_BLUE_BRINSTAR_BOULDER or int(st.door_transition) != 0
    return exited, frames, "boulder_crouch_downgrab_exit_ok" if exited else "boulder_right_exit_failed"


def try_neutral_damage_boost(
    session: Any,
    *,
    target_y_max: int,
    hold_jump_frames: int = 32,
    target_x: int | None = None,
    max_wait_frames: int = 240,
    enemy_x_window: tuple[int, int] | None = None,
    enemy_y_window: tuple[int, int] | None = None,
    stop_fn: Callable[[], bool] | None = None,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Generalized Neutral Damage Boost (``canNeutralDamageBoost``).

    Waits for a nearby airborne enemy to enter the contact window, performs a
    full neutral jump (holding ``A`` only, zero horizontal input), and lets the
    knockback boost carry Samus upward to ``y <= target_y_max``.
    """
    frames = 0
    if target_x is not None:
        frames += _walk_to_x(session, target_x, tol=4, max_frames=90)

    def _hit_goal() -> bool:
        if stop_fn is not None and stop_fn():
            return True
        return int(session.state.samus_y) <= target_y_max

    for _ in range(max_wait_frames):
        if _hit_goal():
            return True, frames, "neutral_dboost_ok"
        if _deadline_exceeded(deadline):
            return False, frames, "deadline"

        st = session.state
        sx, sy = int(st.samus_x), int(st.samus_y)
        buf = _ram_buf(session)
        es = enemies_from_ram(buf) if buf is not None else ()
        x_lo, x_hi = enemy_x_window if enemy_x_window is not None else (sx - 28, sx + 28)
        y_lo, y_hi = enemy_y_window if enemy_y_window is not None else (sy - 72, sy - 16)
        ready = any(x_lo <= e.x <= x_hi and y_lo <= e.y <= y_hi for e in es)

        if ready and int(st.vertical_direction) == 0:
            # Neutral jump (NO Left/Right held!) so enemy knockback boosts straight up!
            for _ in range(hold_jump_frames):
                _step(session, "A", reason="hg_ndboost_jump")
                frames += 1
                if _hit_goal():
                    return True, frames, "neutral_dboost_ok"
                if _read_u16(session, ram.ADDR_KNOCKBACK_TIMER, 0) > 0:
                    # Ride knockback arc neutrally (no horizontal inputs)!
                    for _ in range(28):
                        _step(session, reason="hg_ndboost_ride")
                        frames += 1
                        if _hit_goal():
                            return True, frames, "neutral_dboost_ok"
                    break
            # Settle back on floor before re-trying.
            frames += _step_n(
                session,
                36,
                stop=lambda: int(session.state.vertical_direction) == 0 or _hit_goal(),
                reason="hg_ndboost_land",
            )
            if target_x is not None and not _hit_goal():
                frames += _walk_to_x(session, target_x, tol=4, max_frames=30)
        else:
            _step(session, reason="hg_ndboost_wait")
            frames += 1

    ok = _hit_goal()
    return ok, frames, "neutral_dboost_ok" if ok else "neutral_dboost_failed"


def solve_blue_brinstar_ceiling_damage_boost(
    session: Any,
    *,
    item_plm_slot: int | None = None,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Blue Brinstar Energy Tank Room (``0x9F64 n1->n3``) Ceiling Damage Boost.

    Works with **0 items / 0 beams**! Walks to ``x=456`` beneath hidden ceiling
    item ``(28, 34)`` (item bit ``0x1D``), jump-shoots ``UP+X`` to reveal the
    hidden block, then executes a neutral Reo damage boost at peak jump height
    (``A`` held ~32f) to launch straight into the ceiling item.
    """
    if _deadline_exceeded(deadline):
        return False, 0, "deadline"

    ITEM_BIT_BB_CEILING = 0x1D
    if _item_bit_collected(session, ITEM_BIT_BB_CEILING) or _plm_slot_cleared(session, item_plm_slot):
        return True, 0, "bb_ceiling_item_already_collected"

    frames = 0
    if int(session.state.samus_y) < 520:
        return False, 0, "bb_ceiling_requires_lower_entry"

    _, fs = _stand_fully(session)
    frames += fs
    _, fw = skills.ensure_weapon_selected(session, skills.WEAPON_BEAM)
    frames += fw

    # Walk under hidden block (28, 34) => x = 28*16 + 8 = 456.
    frames += _walk_to_x(session, 456, tol=4, max_frames=220)

    # Reveal hidden ceiling item (28, 34): short-beam standing UP+X cannot reach y=552, so JUMP + UP+X!
    # Note: hidden item block clipdata transitions 0x0C -> 0x0B when revealed (not 0x00).
    cd = _read_clipdata(session)
    if cd is not None and int(cd.clip[34, 28]) == 0xC:
        for _ in range(3):
            for f in range(18):
                if f in (6, 10, 14):
                    _step(session, "A", "UP", "X", reason="hg_bb_reveal_shot")
                else:
                    _step(session, "A", "UP", reason="hg_bb_reveal_jump")
                frames += 1
            frames += _step_n(
                session,
                32,
                stop=lambda: int(session.state.vertical_direction) == 0,
                reason="hg_bb_reveal_land",
            )
            cd = _read_clipdata(session)
            if cd is not None and int(cd.clip[34, 28]) != 0xC:
                break

    # Now time the Reo neutral damage boost right under (456, 552)!
    # Knockback pushes Samus ~17px BACKWARD relative to her facing direction, so standing at
    # x=470 facing RIGHT boosts straight into x=453 (dead-center on hidden item (456, 552))!
    def _got_item() -> bool:
        return _item_bit_collected(session, ITEM_BIT_BB_CEILING) or _plm_slot_cleared(session, item_plm_slot)

    snap_reveal = _snapshot(session)
    if snap_reveal is not None:
        for stand_x, face_dir in ((460, "RIGHT"), (464, "RIGHT"), (468, "RIGHT"), (456, "RIGHT"), (472, "RIGHT")):
            if _deadline_exceeded(deadline):
                break
            _restore(session, snap_reveal)
            frames += _walk_to_x(session, stand_x, tol=1, max_frames=60)
            frames += _face_direction(session, face_dir, max_frames=10)
            frames += _step_n(session, 4, reason="hg_bb_stand_settle")
            snap_pos = _snapshot(session)
            for wait_f in range(0, 120):
                if _deadline_exceeded(deadline):
                    break
                _restore(session, snap_pos)
                for _ in range(wait_f):
                    _step(session, reason="hg_bb_wait")
                    frames += 1
                    if _got_item():
                        return True, frames, "bb_ceiling_dboost_ok"
                for _ in range(34):
                    _step(session, "A", reason="hg_bb_jump")
                    frames += 1
                    if _got_item():
                        return True, frames, f"bb_ceiling_dboost_ok:x={stand_x}:wait={wait_f}"
                    if _read_u16(session, ram.ADDR_KNOCKBACK_TIMER, 0) > 0:
                        for _ in range(32):
                            _step(session, reason="hg_bb_kb_ride")
                            frames += 1
                            if _got_item():
                                return True, frames, f"bb_ceiling_dboost_ok:x={stand_x}:wait={wait_f}"
                        break
        _restore(session, snap_reveal)

    # Live / fallback reactive neutral damage boost.
    ok, fn, msg = try_neutral_damage_boost(
        session,
        target_y_max=575,
        hold_jump_frames=32,
        target_x=456,
        max_wait_frames=320,
        enemy_x_window=(426, 486),
        enemy_y_window=(570, 626),
        stop_fn=_got_item,
        deadline=deadline,
    )
    frames += fn
    if _got_item():
        return True, frames, "bb_ceiling_dboost_ok"
    return False, frames, f"bb_ceiling_dboost_failed:{msg}"


def scroll_camera_for_shot(
    session: Any,
    direction: str,
    *,
    pixels: int = 48,
    max_frames: int = 75,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Camera Manipulation (``canCameraManip``): scroll camera in ``direction``."""
    d = direction.strip().upper()
    if d not in ("LEFT", "RIGHT", "UP", "DOWN"):
        return False, 0, f"invalid_dir:{direction}"

    start_cx = _read_u16(session, _ADDR_CAM_X, 0)
    start_cy = _read_u16(session, _ADDR_CAM_Y, 0)
    frames = 0

    for _ in range(max_frames):
        if _deadline_exceeded(deadline):
            return False, frames, "deadline"
        cx = _read_u16(session, _ADDR_CAM_X, start_cx)
        cy = _read_u16(session, _ADDR_CAM_Y, start_cy)
        if d == "RIGHT" and cx >= start_cx + pixels:
            return True, frames, f"cam_scrolled_right:{cx - start_cx}"
        if d == "LEFT" and cx <= start_cx - pixels:
            return True, frames, f"cam_scrolled_left:{start_cx - cx}"
        if d == "UP" and cy <= start_cy - pixels:
            return True, frames, f"cam_scrolled_up:{start_cy - cy}"
        if d == "DOWN" and cy >= start_cy + pixels:
            return True, frames, f"cam_scrolled_down:{cy - start_cy}"

        if d in ("LEFT", "RIGHT"):
            _step(session, d, reason="hg_cam_scroll")
        elif d == "UP":
            _step(session, "A", reason="hg_cam_scroll_up")
        else:
            _step(session, "DOWN", reason="hg_cam_scroll_down")
        frames += 1

    cx = _read_u16(session, _ADDR_CAM_X, start_cx)
    cy = _read_u16(session, _ADDR_CAM_Y, start_cy)
    moved = abs(cx - start_cx) if d in ("LEFT", "RIGHT") else abs(cy - start_cy)
    return moved > 0, frames, f"cam_moved:{moved}"


def try_hero_shot(
    session: Any,
    target_px: tuple[int, int],
    *,
    weapon: int = skills.WEAPON_SUPER,
    follow_frames: int = 48,
    check_fn: Callable[[], bool] | None = None,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Hero Shot (``canHeroShot``): fire ahead and move to scroll camera with projectile."""
    if _deadline_exceeded(deadline):
        return False, 0, "deadline"

    frames = 0
    _, fs = _stand_fully(session)
    frames += fs
    ok_w, fw = skills.ensure_weapon_selected(session, weapon)
    frames += fw
    if not ok_w:
        return False, frames, "hero_shot_weapon_failed"

    st = session.state
    dx = int(target_px[0]) - int(st.samus_x)
    dy = int(target_px[1]) - int(st.samus_y)
    horiz = "RIGHT" if dx >= 0 else "LEFT"
    frames += _face_direction(session, horiz, max_frames=12)

    # Select aim buttons based on relative angle to target_px.
    if abs(dx) < 20 and dy < -20:
        aim_btns: tuple[str, ...] = ("UP",)
        follow_btns: tuple[str, ...] = ("A",)
    elif dy < -abs(dx) * 0.45:
        aim_btns = ("R",)
        follow_btns = ("A", horiz)
    elif dy > abs(dx) * 0.45:
        aim_btns = ("L",)
        follow_btns = (horiz,)
    else:
        aim_btns = (horiz,)
        follow_btns = (horiz, "B")

    frames += _step_n(session, 2, *aim_btns, reason="hg_hero_aim")
    _step(session, *aim_btns, "X", reason="hg_hero_fire")
    frames += 1

    saw_proj = _read_u16(session, _ADDR_PROJ0_TYPE, 0) != 0
    for _ in range(follow_frames):
        if _deadline_exceeded(deadline):
            break
        if check_fn is not None and check_fn():
            return True, frames, "hero_shot_target_hit"
        if _read_u16(session, _ADDR_PROJ0_TYPE, 0) != 0:
            saw_proj = True
        _step(session, *follow_btns, reason="hg_hero_follow")
        frames += 1

    if check_fn is not None:
        ok = bool(check_fn())
        return ok, frames, "hero_shot_target_hit" if ok else "hero_shot_missed"
    return saw_proj, frames, "hero_shot_fired" if saw_proj else "hero_shot_no_proj"


def try_hyper_gate_shot(
    session: Any,
    gate: GateInfo | None = None,
    *,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Hyper Gate Shot (``canHyperGateShot``): shoot gate switch with Hyper/Wave or gate glitch."""
    if _deadline_exceeded(deadline):
        return False, 0, "deadline"
    if gate is None:
        gates = find_closed_gates(session)
        if not gates:
            return False, 0, "no_closed_gate"
        gate = gates[0]
    if is_gate_opened(session, gate):
        return True, 0, "gate_already_open"

    frames = 0
    # If Wave Beam is equipped or Hyper Beam is active, direct beam shot through barrier works!
    if bool(session.state.wave_beam) and not gate.is_green:
        _, fw = skills.ensure_weapon_selected(session, skills.WEAPON_BEAM)
        frames += fw
        toward = "LEFT" if int(session.state.samus_x) >= gate.gx * 16 + 8 else "RIGHT"
        frames += _face_direction(session, toward, max_frames=12)
        for i in range(28):
            if is_gate_opened(session, gate):
                frames += _wait_gate_barrier_clear(session, gate, max_frames=78)
                return True, frames, "hyper_gate_beam_ok"
            _step(session, "R", "X", reason="hg_hyper_gate_fire") if i % 4 == 0 else _step(session, "R", reason="hg_hyper_gate_aim")
            frames += 1

    ok, fg, msg = try_gate_glitch(session, gate, prefer_super=gate.is_green, deadline=deadline)
    return ok, frames + fg, f"hyper_gate:{msg}"


# ---------------------------------------------------------------------------
# 3. Crystal Flash, X-Ray Primitives & Hard Room Clips
# ---------------------------------------------------------------------------


def can_crystal_flash_state(st: ram.SuperMetroidState) -> bool:
    """True when Samus satisfies exact NTSC Crystal Flash preconditions."""
    return (
        bool(st.morph_ball)
        and int(st.health) <= 50
        and int(st.reserve_health) == 0
        and int(st.missiles) >= 10
        and int(st.super_missiles) >= 10
        and int(st.power_bombs) >= 11
    )


def perform_crystal_flash(
    session: Any,
    *,
    max_frames: int = 440,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Exact NTSC Crystal Flash (``canCrystalFlash``).

    Morphs, selects Power Bomb (``3``), lays a PB, and holds ``L+R+DOWN+X``
    until the Crystal Flash pose (``0xD4``) finishes and Samus energy climbs.
    """
    if _deadline_exceeded(deadline):
        return False, 0, "deadline"
    st = session.state
    if not can_crystal_flash_state(st):
        return False, 0, "cf_preconditions_unmet"

    start_hp = int(st.health)
    frames = 0
    ok_m, fm = _morph(session)
    frames += fm
    if not ok_m:
        return False, frames, "cf_morph_failed"

    ok_w, fw = skills.ensure_weapon_selected(session, skills.WEAPON_POWER_BOMB)
    frames += fw
    if not ok_w:
        return False, frames, "cf_pb_select_failed"

    # Lay Power Bomb (1f X press), then immediately hold L+R+DOWN+X!
    _step(session, "X", reason="hg_cf_pb")
    frames += 1

    saw_cf = False
    for f in range(max_frames):
        if _deadline_exceeded(deadline):
            return False, frames, "deadline"
        _step(session, "L", "R", "DOWN", "X", reason="hg_cf_hold")
        frames += 1
        cur = session.state
        if int(cur.pose) == _POSE_CRYSTAL_FLASH or int(cur.health) > start_hp + 5:
            saw_cf = True
        if saw_cf and f > 200 and int(cur.pose) != _POSE_CRYSTAL_FLASH and int(cur.shinespark_timer) == 0:
            return True, frames, f"crystal_flash_ok:hp={start_hp}->{cur.health}"

    cur = session.state
    ok = saw_cf and int(cur.health) > start_hp
    return ok, frames, f"crystal_flash_ok:hp={start_hp}->{cur.health}" if ok else "crystal_flash_failed"


def crystal_flash_clip(
    session: Any,
    *,
    target_y_max: int | None = None,
    settle_frames: int = 26,
    jump_frames: int = 28,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Perform Crystal Flash and clip straight up through the solid ceiling.

    CRITICAL NTSC timing: on the frame Crystal Flash exits, Samus hovers ~6px
    above the tunnel floor. We wait ``settle_frames`` (~26f) idle so she lands
    (``pose 0xA5 -> 0x01/0x02``) before pressing a fresh rising edge of ``A``.
    """
    pre_y = int(session.state.samus_y)
    ok_cf, frames, msg = perform_crystal_flash(session, deadline=deadline)
    if not ok_cf:
        return False, frames, msg

    # Idle until Samus falls ~6px and finishes landing animation!
    for f in range(settle_frames):
        _step(session, reason="hg_cf_clip_settle")
        frames += 1
        cur = session.state
        if f >= 18 and int(cur.vertical_direction) == 0 and int(cur.pose) not in _LANDING_POSES:
            break

    # Fresh rising edge of A clips straight up through the solid ceiling!
    goal_y = target_y_max if target_y_max is not None else (pre_y - 36)
    best_y = int(session.state.samus_y)
    for _ in range(jump_frames):
        _step(session, "A", reason="hg_cf_clip_jump")
        frames += 1
        cy = int(session.state.samus_y)
        if cy < best_y:
            best_y = cy
        if cy <= goal_y:
            return True, frames, f"cf_clip_ok:y={pre_y}->{cy}"

    ok = best_y <= goal_y
    return ok, frames, f"cf_clip_ok:y={pre_y}->{best_y}" if ok else f"cf_clip_failed:best_y={best_y}:goal={goal_y}"


def solve_mission_impossible_cf_clip(
    session: Any,
    *,
    collect_item: bool = True,
    item_plm_slot: int | None = None,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Mission Impossible Room (``0x9E11 n2->n3``) Crystal Flash Clip.

    From ``n2`` ``(472, 395)``, hops and mid-air morphs into ``(26, 24)``,
    rolls down col 25 into the row-28 crumble corridor under the item chamber,
    executes :func:`crystal_flash_clip` up to ``y=387`` right in front of ``n3``
    ``(104, 376)``, and optionally collects item bit ``0x18``.
    """
    if _deadline_exceeded(deadline):
        return False, 0, "deadline"
    ITEM_BIT_MI = 0x18
    if collect_item and (_item_bit_collected(session, ITEM_BIT_MI) or _plm_slot_cleared(session, item_plm_slot)):
        return True, 0, "mi_item_already_collected"

    frames = 0
    # Phase 1: If still on right side (x > 390, near n2), navigate into (26, 24) -> col 25 -> row 28!
    if int(session.state.samus_x) > 390:
        frames += _walk_to_x(session, 437, tol=4, max_frames=70)
        frames += _step_n(session, 16, stop=lambda: int(session.state.vertical_direction) == 0, reason="hg_mi_dip")
        # Enter (26, 24) morph tunnel (1 tile above r26 floor y=416): bomb-jump if Bombs equipped,
        # else neutral short hop A + mid-air morph DOWN + roll LEFT!
        entered_tunnel = False
        if bool(session.state.bombs):
            ok_m, fm = _morph(session)
            frames += fm
            _, fw = skills.ensure_weapon_selected(session, skills.WEAPON_BEAM)
            frames += fw
            # Roll flush against col 26 step (x ~ 439), drop 1 bomb, wait ~54f for blast to lift Samus
            # up to y <= 394, then roll LEFT straight into (26, 24) morph tunnel!
            for _ in range(30):
                _step(session, "LEFT", reason="hg_mi_flush26")
                frames += 1
            _step(session, "X", reason="hg_mi_bomb")
            frames += 1
            for f in range(140):
                if int(session.state.samus_y) <= 394 or f >= 54:
                    _step(session, "LEFT", reason="hg_mi_bomb_roll")
                else:
                    _step(session, reason="hg_mi_bomb_wait")
                frames += 1
                if int(session.state.samus_x) <= 410:
                    entered_tunnel = True
                    break
        if not entered_tunnel:
            # Neutral hop A (7f) -> release A -> morph DOWN -> roll LEFT into (26, 24)!
            _, fu = _stand_fully(session, max_frames=20)
            frames += fu
            frames += _step_n(session, 7, "A", reason="hg_mi_hop")
            for _ in range(3):
                if int(session.state.pose) in _SETTLED_MORPH_POSES:
                    break
                _step(session, "DOWN", reason="hg_mi_air_morph")
                frames += 1
                _step(session, "LEFT", reason="hg_mi_air_morph_l")
                frames += 1
        # Roll left through (26, 24) down col 25 shaft to row 28 (y >= 440) and under item chamber (x ~ 140)!
        for _ in range(280):
            st = session.state
            if int(st.samus_y) >= 440 and int(st.samus_x) <= 156:
                break
            _step(session, "LEFT", reason="hg_mi_roll_left")
            frames += 1
    elif int(session.state.samus_y) < 425:
        # Already in middle upper section: roll left to x <= 156.
        for _ in range(220):
            if int(session.state.samus_y) >= 440 and int(session.state.samus_x) <= 156:
                break
            _step(session, "LEFT", reason="hg_mi_roll_target")
            frames += 1

    # Phase 2: Execute Crystal Flash Clip straight up into the n3 item chamber (y <= 400)!
    ok_clip, fc, msg = crystal_flash_clip(session, target_y_max=402, settle_frames=26, jump_frames=28, deadline=deadline)
    frames += fc
    if not ok_clip:
        return False, frames, f"mi_cf_clip:{msg}"

    # Phase 3: Hop up the r26 step (x=143) and item pedestal (6, 24..25) to collect item 0x18 at (104, 376)!
    if collect_item:
        # Let Samus land on r27 floor inside the chamber first.
        frames += _step_n(session, 16, stop=lambda: int(session.state.vertical_direction) == 0, reason="hg_mi_chamber_land")
        for attempt in range(4):
            if _item_bit_collected(session, ITEM_BIT_MI) or _plm_slot_cleared(session, item_plm_slot):
                return True, frames, "mi_cf_clip_item_collected"
            # Jump left up onto step / item pedestal (104, 376)!
            for _ in range(22):
                if _item_bit_collected(session, ITEM_BIT_MI) or _plm_slot_cleared(session, item_plm_slot):
                    return True, frames, "mi_cf_clip_item_collected"
                dx = 104 - int(session.state.samus_x)
                _step(session, "A", "LEFT" if dx < -2 else ("RIGHT" if dx > 2 else ()), reason="hg_mi_hop_item")
                frames += 1
            for _ in range(28):
                if _item_bit_collected(session, ITEM_BIT_MI) or _plm_slot_cleared(session, item_plm_slot):
                    return True, frames, "mi_cf_clip_item_collected"
                dx = 104 - int(session.state.samus_x)
                _step(session, "LEFT" if dx < -2 else ("RIGHT" if dx > 2 else ()), reason="hg_mi_walk_item")
                frames += 1
                if int(session.state.vertical_direction) == 0 and abs(dx) <= 6:
                    break
        ok_item = _item_bit_collected(session, ITEM_BIT_MI) or _plm_slot_cleared(session, item_plm_slot)
        return ok_item, frames, "mi_cf_clip_item_collected" if ok_item else "mi_cf_clip_item_missed"

    return True, frames, "mi_cf_clip_ok"


def solve_spring_ball_maze_cf_clip(
    session: Any,
    *,
    target_y_max: int = 110,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Lower Norfair Spring Ball Maze (``0xB510 n2->n5/n7``) Crystal Flash Clip.

    From ``n2`` ``(1162, 187)``, jumps onto the row-10 ledge ``(x<=1064, y<=171)``,
    crouch-shoots ``(64, 10)``, morphs on row 10, rolls left to wall ``(57, 10)``
    at ``(58, 10)`` (``y=155``), and executes :func:`crystal_flash_clip` straight
    up into the Spring Ball Maze ``(58, 4)`` (``y=71``).
    """
    if _deadline_exceeded(deadline):
        return False, 0, "deadline"

    frames = 0
    # Phase 0: If energy > 50 in this heated Lower Norfair room and ammo suffices for Crystal Flash,
    # pause-disable Varia so room heat cleanly drains HP down to <= 45 (~15 HP/sec), then re-enable Varia!
    st0 = session.state
    eq0 = int(st0.equipped_items)
    if (
        not can_crystal_flash_state(st0)
        and bool(st0.morph_ball)
        and int(st0.health) > 50
        and int(st0.reserve_health) == 0
        and int(st0.missiles) >= 10
        and int(st0.super_missiles) >= 10
        and int(st0.power_bombs) >= 11
        and (eq0 & ram.VARIA_MASK) != 0
        and (eq0 & ram.GRAVITY_MASK) == 0
    ):
        ok_d, fd, _ = disable_equipment_via_pause(session, items=("varia",), deadline=deadline)
        frames += fd
        if ok_d:
            try:
                drain_max = max(300, (int(session.state.health) - 40) * 6 + 120)
                for _ in range(drain_max):
                    if _deadline_exceeded(deadline) or int(session.state.health) <= 45:
                        break
                    _step(session, reason="hg_sbm_heat_drain")
                    frames += 1
            finally:
                _, fe, _ = enable_equipment_via_pause(session, items=("varia",), deadline=deadline)
                frames += fe

    # Phase 1: Reach row-10 ledge if starting at n2 (x > 1070, y ~ 187).
    if int(session.state.samus_x) > 1070 or int(session.state.samus_y) > 176:
        frames += _walk_to_x(session, 1096, tol=8, max_frames=90)
        # Jump up-left onto row-10 ledge (y <= 171, x <= 1064).
        for _ in range(28):
            _step(session, "A", "LEFT", reason="hg_sbm_jump_ledge")
            frames += 1
            if int(session.state.samus_y) <= 162 and int(session.state.samus_x) <= 1068:
                break
        for _ in range(36):
            st = session.state
            if int(st.samus_y) <= 174 and int(st.vertical_direction) == 0 and int(st.samus_x) <= 1066:
                break
            _step(session, "LEFT" if int(st.samus_x) > 1054 else (), reason="hg_sbm_land_ledge")
            frames += 1

    # Phase 2: Crouch-shoot shot block (64, 10) if still solid!
    cd = _read_clipdata(session)
    if cd is not None and int(cd.clip[10, 64]) != 0:
        _, fw = skills.ensure_weapon_selected(session, skills.WEAPON_BEAM)
        frames += fw
        frames += _face_direction(session, "LEFT", max_frames=12)
        _step(session, "DOWN", reason="hg_sbm_crouch")
        frames += 1
        _step(session, reason="hg_sbm_crouch_gap")
        frames += 1
        for i in range(24):
            cd = _read_clipdata(session)
            if cd is not None and int(cd.clip[10, 64]) == 0:
                break
            _step(session, "X", reason="hg_sbm_shoot") if i % 4 == 0 else _step(session, reason="hg_sbm_shoot_gap")
            frames += 1

    # Phase 3: Morph on row 10 and roll left to wall (57, 10) => tile (58, 10) (x ~ 936, y ~ 155)!
    ok_m, fm = _morph(session)
    frames += fm
    if not ok_m:
        return False, frames, "sbm_morph_failed"

    prev_x = int(session.state.samus_x)
    stuck = 0
    for _ in range(120):
        _step(session, "LEFT", reason="hg_sbm_roll")
        frames += 1
        cx = int(session.state.samus_x)
        if cx <= 944 and cx == prev_x:
            stuck += 1
            if stuck >= 3:
                break
        else:
            prev_x = cx
            stuck = 0

    # Phase 4: Crystal Flash Clip straight up into the Spring Ball Maze (y <= 110)!
    ok_clip, fc, msg = crystal_flash_clip(
        session,
        target_y_max=target_y_max,
        settle_frames=26,
        jump_frames=28,
        deadline=deadline,
    )
    frames += fc
    return ok_clip, frames, f"sbm_cf_clip_ok:y={session.state.samus_y}" if ok_clip else f"sbm_cf_clip:{msg}"


def xray_stand_up(
    session: Any,
    *,
    hold_frames: int = 12,
    max_close_frames: int = 28,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """X-Ray Stand-Up (``canXRayStandUp``): force standing from crouch using X-Ray cancel.

    Exact NTSC sequence (verified live on real ROM):
    1. Select X-Ray Scope (``selected_item == 5``).
    2. Start crouched (``pose`` in ``{0x27, 0x28}``).
    3. Hold **``B`` (Dash — the actual X-Ray Scope trigger in Super Metroid!)** for ``hold_frames`` (~12f).
    4. Release ``B`` while holding the **opposite horizontal direction** until ``$0A78 == 0``.
       On the close frame, Samus forces standing (``y_radius 16 -> 21``, ``y -= 5``) even under a ceiling!
    """
    if _deadline_exceeded(deadline):
        return False, 0, "deadline"
    if not bool(session.state.xray):
        return False, 0, "no_xray"

    frames = 0
    if _is_morphed(session.state):
        ok_u, fu = _unmorph_to_crouch_or_stand(session)
        frames += fu
        if not ok_u:
            return False, frames, "xray_unmorph_failed"

    # If standing on open ground, crouch first so X-Ray Stand-Up genuinely exercises crouch->stand!
    if int(session.state.pose) not in _CROUCH_REST_POSES and int(session.state.pose) not in CROUCH_POSES:
        _step(session, "DOWN", reason="hg_xray_crouch")
        frames += 1
        frames += _step_n(
            session,
            8,
            stop=lambda: int(session.state.pose) in _CROUCH_REST_POSES,
            reason="hg_xray_crouch_settle",
        )

    ok_w, fw = skills.ensure_weapon_selected(session, skills.WEAPON_XRAY)
    frames += fw
    if not ok_w:
        return False, frames, "xray_select_failed"

    st0 = session.state
    y0 = int(st0.samus_y)
    opp = "RIGHT" if int(st0.facing) == ram.FACING_LEFT else "LEFT"

    # Hold B (Dash = X-Ray trigger!) for hold_frames.
    frames += _step_n(session, hold_frames, "B", reason="hg_xray_hold")
    # Release B while holding opposite direction until X-Ray closes ($0A78 == 0).
    for _ in range(max_close_frames):
        _step(session, opp, reason="hg_xray_cancel_turn")
        frames += 1
        if _read_u16(session, _ADDR_XRAY_TIME_FROZEN, 0) == 0:
            break

    cur = session.state
    yr = _read_u16(session, _ADDR_SAMUS_Y_RADIUS, 0)
    stood = (
        yr >= 20
        or int(cur.pose) in _STANDING_XRAY_STANDUP_POSES
        or (int(cur.samus_y) <= y0 - 4 and int(cur.pose) not in CROUCH_POSES)
    )
    return stood, frames, f"xray_standup_ok:y={y0}->{cur.samus_y}:yr={yr}" if stood else f"xray_standup_failed:pose={hex(cur.pose)}:yr={yr}"


def xray_ceiling_clip(
    session: Any,
    *,
    target_y_max: int | None = None,
    hold_frames: int = 12,
    jump_frames: int = 34,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """X-Ray Ceiling Clip (``canXRayCeilingClip``): unmorph -> X-Ray Stand-Up -> Jump clip."""
    if _deadline_exceeded(deadline):
        return False, 0, "deadline"

    pre_y = int(session.state.samus_y)
    frames = 0
    if _is_morphed(session.state):
        ok_u, fu = _unmorph_to_crouch_or_stand(session, max_frames=24, settle_frames=10)
        frames += fu
        if not ok_u:
            return False, frames, "xray_clip_unmorph_failed"

    ok_su, fsu, msg = xray_stand_up(session, hold_frames=hold_frames, deadline=deadline)
    frames += fsu
    if not ok_su:
        return False, frames, f"xray_clip:{msg}"

    goal_y = target_y_max if target_y_max is not None else (pre_y - 32)
    best_y = int(session.state.samus_y)
    for _ in range(jump_frames):
        _step(session, "A", reason="hg_xray_clip_jump")
        frames += 1
        cy = int(session.state.samus_y)
        if cy < best_y:
            best_y = cy
        if cy <= goal_y:
            return True, frames, f"xray_clip_ok:y={pre_y}->{cy}"

    ok = best_y <= goal_y
    return ok, frames, f"xray_clip_ok:y={pre_y}->{best_y}" if ok else f"xray_clip_failed:best_y={best_y}:goal={goal_y}"


def xray_wait_for_iframes(
    session: Any,
    *,
    max_hold_frames: int = 120,
    target_iframes_max: int = 4,
    min_hold_frames: int = 10,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """X-Ray Wait for I-Frames (``canXRayWaitForIFrames``).

    Activates X-Ray Scope (holding ``B`` so ``$0A78 == 1`` freezes gameplay)
    while invincibility frames (``$18A8``) tick down safely, then closes X-Ray
    cleanly back to ``$0A78 == 0``.
    """
    if _deadline_exceeded(deadline):
        return False, 0, "deadline"
    if not bool(session.state.xray):
        return False, 0, "no_xray"

    frames = 0
    ok_w, fw = skills.ensure_weapon_selected(session, skills.WEAPON_XRAY)
    frames += fw
    if not ok_w:
        return False, frames, "xray_select_failed"

    start_if = _read_u16(session, ram.ADDR_INVINCIBILITY_TIMER, 0)
    saw_freeze = False
    for f in range(max_hold_frames):
        if _deadline_exceeded(deadline):
            break
        _step(session, "B", reason="hg_xray_wait_iframes")
        frames += 1
        if _read_u16(session, _ADDR_XRAY_TIME_FROZEN, 0) != 0:
            saw_freeze = True
        cur_if = _read_u16(session, ram.ADDR_INVINCIBILITY_TIMER, 0)
        if f >= min_hold_frames and cur_if <= target_iframes_max:
            break

    # Release B and wait for X-Ray close ($0A78 == 0).
    for _ in range(30):
        if _read_u16(session, _ADDR_XRAY_TIME_FROZEN, 0) == 0:
            break
        _step(session, reason="hg_xray_wait_close")
        frames += 1

    end_if = _read_u16(session, ram.ADDR_INVINCIBILITY_TIMER, 0)
    closed = _read_u16(session, _ADDR_XRAY_TIME_FROZEN, 0) == 0
    ok = saw_freeze and closed and (end_if <= target_iframes_max or end_if < start_if)
    return ok, frames, f"xray_iframes_ok:{start_if}->{end_if}" if ok else f"xray_iframes_failed:frz={saw_freeze}:if={start_if}->{end_if}"


def solve_maridia_tube_clip(
    session: Any,
    *,
    to_node: int = 1,
    walk_to_door: bool = True,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Maridia Tube (``0xCEFB n4->n1/n3``) Tube Clip through the INTACT glass tube.

    Drops from ``n4`` onto the top of the intact tube, morphs, rolls right fully
    tucked under the right-side slope ``(203, 329)``, and unmorphs with ``UP``
    so the slope pushes Samus straight down inside the intact glass tube
    (``y >= 372``, row 24), then moves toward ``n1`` (left) or ``n3`` (right).
    """
    if _deadline_exceeded(deadline):
        return False, 0, "deadline"
    if not bool(session.state.morph_ball):
        return False, 0, "no_morph_ball"

    frames = 0
    # Phase 1: Drop from n4 (135, 101) down onto top of intact glass tube (y ~ 315..332).
    if int(session.state.samus_y) < 305:
        for _ in range(180):
            if _deadline_exceeded(deadline):
                return False, frames, "deadline"
            st = session.state
            if int(st.samus_y) >= 310 and int(st.vertical_direction) == 0:
                break
            dx = 152 - int(st.samus_x)
            _step(session, "RIGHT" if dx > 6 else ("LEFT" if dx < -6 else ()), reason="hg_tube_drop")
            frames += 1

    # Phase 2: Morph and roll RIGHT fully tucked under the right-side slope (x ~ 203, y ~ 329)!
    if int(session.state.samus_y) < 368:
        ok_m, fm = _morph(session)
        frames += fm
        if not ok_m:
            return False, frames, "tube_morph_failed"

        prev_x = int(session.state.samus_x)
        stuck = 0
        for _ in range(110):
            _step(session, "RIGHT", reason="hg_tube_tuck_right")
            frames += 1
            cx = int(session.state.samus_x)
            if cx >= 196 and cx == prev_x:
                stuck += 1
                if stuck >= 4:
                    break
            else:
                prev_x = cx
                stuck = 0

        # Tap UP to unmorph -> slope clips Samus straight down into the intact glass tube (y >= 372)!
        clipped = False
        for _ in range(4):
            _step(session, "UP", reason="hg_tube_unmorph_clip")
            frames += 1
            for _ in range(18):
                _step(session, reason="hg_tube_clip_fall")
                frames += 1
                if int(session.state.samus_y) >= 372:
                    clipped = True
                    break
            if clipped:
                break

        if not clipped:
            return False, frames, f"tube_clip_failed:pos=({session.state.samus_x},{session.state.samus_y})"

    # Phase 3: Walk left toward n1 (x <= 72) or right toward n3 (x >= 200 / door).
    if walk_to_door:
        _, fu = _stand_fully(session, max_frames=20)
        frames += fu
        direction = "LEFT" if int(to_node) == 1 else "RIGHT"
        for _ in range(160):
            if _deadline_exceeded(deadline):
                break
            st = session.state
            if int(st.room_id) != ROOM_MARIDIA_TUBE:
                break
            if direction == "LEFT" and int(st.samus_x) <= 68:
                break
            if direction == "RIGHT" and int(st.samus_x) >= 224:
                break
            _step(session, direction, reason="hg_tube_exit")
            frames += 1

    return True, frames, f"maridia_tube_clip_ok:pos=({session.state.samus_x},{session.state.samus_y})"


def _climb_spacejump_to(
    session: Any,
    waypoints: Sequence[tuple[int, int]],
    *,
    max_frames: int = 240,
    deadline: float | None = None,
) -> tuple[bool, int]:
    """Deterministic SpaceJump climb helper through ``waypoints`` (last waypoint lands)."""
    frames = 0
    if not waypoints:
        return True, 0
    final_x, final_y = waypoints[-1]
    _SPIN_POSES = frozenset({0x19, 0x1A, 0x1B, 0x1C, 0x81, 0x82})
    a_down = False
    for _ in range(max_frames):
        if _deadline_exceeded(deadline):
            return False, frames
        st = session.state
        sx, sy = int(st.samus_x), int(st.samus_y)
        if abs(sx - final_x) <= 20 and sy <= final_y + 8 and int(st.vertical_direction) == 0:
            return True, frames

        # Pick active waypoint based on current height.
        tx = final_x
        for wx, wy in waypoints[:-1]:
            if sy > wy:
                tx = wx
                break
        d = "RIGHT" if sx < tx - 4 else ("LEFT" if sx > tx + 4 else None)

        # If grounded and not spinning, take 2 run steps in d (or RIGHT/LEFT) before pressing A so
        # Samus ALWAYS enters a real SpaceJump spinjump (never a non-spinning standing jump)!
        if int(st.vertical_direction) == 0:
            if sy <= final_y + 8 and abs(sx - final_x) <= 20:
                return True, frames
            run_d = d or ("RIGHT" if sx <= final_x else "LEFT")
            _step(session, run_d, reason="hg_sj_kickoff1")
            _step(session, run_d, reason="hg_sj_kickoff2")
            _step(session, "A", run_d, reason="hg_sj_kickoff_a")
            frames += 3
            a_down = True
            continue

        b: list[str] = [d] if d else []
        if sy <= final_y - 6 and abs(sx - final_x) <= 18:
            a_down = False
        elif int(st.vertical_direction) == 1:
            b.append("A")
            a_down = True
        elif int(st.vertical_direction) == 2:
            if int(st.pose) not in _SPIN_POSES:
                # Knocked out of spinjump: fall back to ground so we re-launch spinning.
                a_down = False
            elif a_down:
                a_down = False
            elif int(st.velocity_y) >= 1:
                b.append("A")
                a_down = True
        _step(session, *b, reason="hg_sj_climb")
        frames += 1
    st = session.state
    ok = abs(int(st.samus_x) - final_x) <= 24 and int(st.samus_y) <= final_y + 12
    return ok, frames


def solve_etecoon_beetom_clip(
    session: Any,
    *,
    climb_to_top: bool = True,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """Etecoon Energy Tank Room (``0xA011 n3->n2``) Beetom Clip.

    1. Drops into the left shaft, morphs, rolls right to tunnel mouth ``x=402``
       (avoiding the thorns at ``x>=432``) to lure Beetom #3 (``0xE87F``).
    2. Rolls left back into the shaft with Beetom #3 latched, jumps onto the
       ``n3`` ledge, and spinjump-freezes Beetom #3 via ``L+X`` right under the
       row-15 crumble ceiling ``(141, 288)`` (24px gap).
    3. Runs right off the ``n3`` ledge up the open left lane, drifts right and
       mid-air morphs onto the frozen Beetom, then executes :func:`xray_ceiling_clip`
       through the intact row-15 crumble blocks to ``y <= 232``!
    """
    if _deadline_exceeded(deadline):
        return False, 0, "deadline"
    st = session.state
    if not (bool(st.morph_ball) and bool(st.ice_beam) and bool(st.xray)):
        return False, 0, "etecoon_missing_morph_ice_xray"

    frames = 0
    _, fw = skills.ensure_weapon_selected(session, skills.WEAPON_BEAM)
    frames += fw

    # Phase 0: If starting from bottom-right door n4 (x > 600), navigate left to tunnel mouth x=402!
    if int(session.state.samus_x) > 600:
        _, fn4 = _nav_to_region(
            session,
            (402, 457),
            radius_px=44.0,
            max_frames=1400,
            stall_frames=160,
            deadline=deadline,
        )
        frames += fn4

    # Phase 1: Drop into left shaft (x=120, y=443), morph, lure Beetom #3 cleanly at tunnel mouth x=402!
    if int(session.state.samus_x) < 350 and int(session.state.samus_y) < 425:
        frames += _walk_to_x(session, 122, tol=6, max_frames=70)
        frames += _step_n(
            session,
            40,
            stop=lambda: int(session.state.samus_y) >= 440 and int(session.state.vertical_direction) == 0,
            reason="hg_et_drop_shaft",
        )

    ok_m, fm = _morph(session)
    frames += fm
    if not ok_m:
        return False, frames, "etecoon_morph_failed"

    # Roll to x=402 (inside tunnel mouth, zero thorn damage).
    for _ in range(240):
        sx = int(session.state.samus_x)
        if 398 <= sx <= 406:
            break
        _step(session, "RIGHT" if sx < 402 else "LEFT", reason="hg_et_roll_out")
        frames += 1

    # Wait at tunnel mouth x=398..406 until Beetom #3 latches cleanly!
    beetom_slot: int | None = None
    for _ in range(280):
        if _deadline_exceeded(deadline):
            return False, frames, "deadline"
        cur = session.state
        buf = _ram_buf(session)
        bs = [e for e in (enemies_from_ram(buf) if buf is not None else ()) if e.enemy_id == _ENEMY_BEETOM]
        near = [e for e in bs if abs(e.x - int(cur.samus_x)) <= 12 and abs(e.y - int(cur.samus_y)) <= 16]
        if near:
            beetom_slot = near[0].slot
            break
        if int(cur.samus_x) > 406:
            _step(session, "LEFT", reason="hg_et_hold_mouth")
        elif int(cur.samus_x) < 398:
            _step(session, "RIGHT", reason="hg_et_hold_mouth")
        else:
            _step(session, reason="hg_et_lure_wait")
        frames += 1

    if beetom_slot is None:
        return False, frames, "etecoon_beetom_lure_failed"

    # Roll left straight back into left shaft (x <= 128).
    for _ in range(240):
        if int(session.state.samus_x) <= 128:
            break
        _step(session, "LEFT", reason="hg_et_roll_back")
        frames += 1

    # Quick unmorph (4 UP taps) so Beetom stays latched while hopping straight onto n3 ledge!
    for _ in range(4):
        _step(session, "UP", reason="hg_et_unmorph")
        _step(session, reason="hg_et_unmorph_gap")
        frames += 2

    # Phase 2: Hop onto n3 ledge (x <= 106, y ~ 395) WITH Beetom attached!
    for _ in range(30):
        _step(session, "A", "LEFT", reason="hg_et_hop_n3")
        frames += 1
        if int(session.state.samus_y) <= 376 and int(session.state.samus_x) <= 108:
            break
    for _ in range(26):
        cur = session.state
        if int(cur.vertical_direction) == 0 and int(cur.samus_y) <= 400 and int(cur.samus_x) <= 108:
            break
        _step(session, "LEFT" if int(cur.samus_x) > 98 else (), reason="hg_et_land_n3")
        frames += 1

    # Phase 3: Freeze Beetom right under r15 crumble ceiling (x in 118..156, y in 272..298)!
    # - With Wave+Ice: direct spinjump L+X freezes latched Beetom at (141, 288).
    # - With plain Ice (no Wave, e.g. suitless): pre-shake ~46f on n3 ledge (banking detach ticks),
    #   run right off n3 ledge at full velocity, pop Beetom off mid-air holding A, and angle-aim Ice shot!
    frozen_b: Enemy | None = None
    if bool(session.state.wave_beam):
        frames += _walk_to_x(session, 106, tol=2, max_frames=24)
        snap_edge = _snapshot(session)
        for jf_freeze in (22, 21, 23, 20):
            if _deadline_exceeded(deadline):
                break
            if snap_edge is not None:
                _restore(session, snap_edge)
            frames += _step_n(session, 2, "RIGHT", reason="hg_et_start_spin")
            frames += _step_n(session, jf_freeze, "A", "RIGHT", reason="hg_et_freeze_jump")
            for k in range(6):
                _step(session, "L", "X", reason="hg_et_freeze_shot") if k % 2 == 0 else _step(session, "L", reason="hg_et_freeze_aim")
                frames += 1
                buf = _ram_buf(session)
                bs = [e for e in (enemies_from_ram(buf) if buf is not None else ()) if e.slot == beetom_slot and e.freeze_timer > 0]
                if bs and 118 <= bs[0].x <= 156 and 272 <= bs[0].y <= 298:
                    frozen_b = bs[0]
                    break
            if frozen_b is not None or snap_edge is None:
                break
    else:
        frames += _walk_to_x(session, 88, tol=2, max_frames=24)
        snap_n3 = _snapshot(session)
        for pre_sh in (46, 44, 42, 48):
            for jf_freeze in (18, 20, 22):
                if _deadline_exceeded(deadline):
                    break
                if snap_n3 is not None:
                    _restore(session, snap_n3)
                for f in range(pre_sh):
                    _step(session, "LEFT" if f % 2 == 0 else "RIGHT", reason="hg_et_preshake")
                    frames += 1
                for _ in range(35):
                    _step(session, "RIGHT", reason="hg_et_run_edge")
                    frames += 1
                    if int(session.state.samus_x) >= 105:
                        break
                frames += _step_n(session, jf_freeze, "A", "RIGHT", reason="hg_et_freeze_jump")
                for f in range(24):
                    buf = _ram_buf(session)
                    bs = [e for e in (enemies_from_ram(buf) if buf is not None else ()) if e.slot == beetom_slot]
                    if not bs:
                        break
                    if bs[0].freeze_timer > 0:
                        if 118 <= bs[0].x <= 158 and 270 <= bs[0].y <= 298:
                            frozen_b = bs[0]
                        break
                    dx = bs[0].x - int(session.state.samus_x)
                    dy = bs[0].y - int(session.state.samus_y)
                    if abs(dx) > 9 or abs(dy) > 10:
                        btns: list[str] = ["LEFT" if dx < 0 else "RIGHT"]
                        if dy < -10:
                            btns.append("R")
                        elif dy > 10:
                            btns.append("L")
                        if f % 2 == 0:
                            btns.append("X")
                        _step(session, *btns, reason="hg_et_ice_aim")
                    else:
                        _step(session, "A", "LEFT" if f % 2 == 0 else "RIGHT", reason="hg_et_air_pop")
                    frames += 1
                if frozen_b is not None or snap_n3 is None:
                    break
            if frozen_b is not None or snap_n3 is None:
                break

    if frozen_b is None:
        return False, frames, "etecoon_beetom_freeze_failed"

    # Phase 4: Fall back onto n3 ledge (keeping Beam selected so running with B NEVER triggers X-Ray!).
    for _ in range(60):
        cur = session.state
        if int(cur.samus_y) >= 390 and int(cur.samus_x) <= 106 and int(cur.vertical_direction) == 0:
            break
        _step(session, "LEFT" if int(cur.samus_x) > 96 else (), reason="hg_et_fall_n3")
        frames += 1
    if int(session.state.samus_y) > 410:
        for _ in range(30):
            _step(session, "A", "LEFT", reason="hg_et_recover_n3")
            frames += 1
            if int(session.state.samus_y) <= 390 and int(session.state.samus_x) <= 104:
                break
        for _ in range(28):
            cur = session.state
            if int(cur.vertical_direction) == 0 and int(cur.samus_y) <= 400:
                break
            _step(session, "LEFT" if int(cur.samus_x) > 96 else (), reason="hg_et_recover_land")
            frames += 1

    # Position cleanly at x=80..86 (no 4f coast past x=80!) for exact B-run momentum off n3 edge!
    for _ in range(28):
        sx = int(session.state.samus_x)
        if sx > 86:
            _step(session, "LEFT", reason="hg_et_pos84")
        elif sx < 80:
            _step(session, "RIGHT", reason="hg_et_pos84")
        else:
            break
        frames += 1

    # Phase 5: Run right with B to x=104, soar up open left lane, drift right & mid-air morph onto frozen Beetom,
    # then execute X-Ray Ceiling Clip through intact row-15 crumble blocks (y <= 232)!
    snap_clip = _snapshot(session)
    candidates = [
        (18, 32), (18, 30), (10, 26), (12, 28), (14, 30), (20, 32), (18, 34),
        (12, 26), (14, 28), (20, 34), (22, 32), (16, 30), (22, 34), (16, 32),
    ]
    for drift_start, morph_at in candidates:
        if _deadline_exceeded(deadline):
            break
        if snap_clip is not None:
            _restore(session, snap_clip)
        # Run right with B to x=104 (grounded on n3 ledge).
        for _ in range(26):
            _step(session, "RIGHT", "B", reason="hg_et_run")
            frames += 1
            if int(session.state.samus_x) >= 104:
                break
        # Jump up open left lane (x~118..122), then drift right at peak onto frozen_b.x!
        for f in range(morph_at):
            sx = int(session.state.samus_x)
            if f < 8:
                _step(session, "A", "RIGHT", "B", reason="hg_et_launch")
            elif f < drift_start:
                _step(session, "A", "LEFT", reason="hg_et_lane") if sx > 120 else _step(session, "A", reason="hg_et_lane")
            else:
                _step(session, "A", "RIGHT", reason="hg_et_drift") if sx < frozen_b.x else _step(session, "A", reason="hg_et_drift")
            frames += 1

        # Mid-air morph until SETTLED morph pose (0x1D/0x1E, NOT 0x37 transition!) and land cleanly on frozen Beetom!
        for _ in range(4):
            if int(session.state.pose) in _SETTLED_MORPH_POSES:
                break
            _step(session, "DOWN", reason="hg_et_air_morph")
            frames += 1
            if int(session.state.pose) in _SETTLED_MORPH_POSES:
                break
            dx = frozen_b.x - int(session.state.samus_x)
            _step(session, "RIGHT" if dx > 2 else ("LEFT" if dx < -2 else ()), reason="hg_et_air_steer")
            frames += 1

        for _ in range(28):
            cur = session.state
            if int(cur.vertical_direction) == 0 and int(cur.velocity_y) == 0 and int(cur.samus_y) <= frozen_b.y - 8:
                break
            dx = frozen_b.x - int(cur.samus_x)
            _step(session, "RIGHT" if dx > 2 else ("LEFT" if dx < -2 else ()), reason="hg_et_settle_b")
            frames += 1

        cur = session.state
        if not (abs(int(cur.samus_x) - frozen_b.x) <= 18 and 256 <= int(cur.samus_y) <= frozen_b.y - 8):
            if snap_clip is None:
                return False, frames, "etecoon_land_beetom_failed"
            continue

        ok_clip, fclip, cmsg = xray_ceiling_clip(session, target_y_max=230, hold_frames=12, jump_frames=36, deadline=deadline)
        frames += fclip
        if ok_clip:
            if climb_to_top:
                # Keep holding A briefly so feet clear row-15 top (y=240 -> samus_y <= 219) cleanly!
                frames += _step_n(
                    session,
                    12,
                    "A",
                    stop=lambda: int(session.state.samus_y) <= 215,
                    reason="hg_et_clear_r15",
                )
            return True, frames, f"etecoon_beetom_clip_ok:pos=({session.state.samus_x},{session.state.samus_y})"
        if snap_clip is None:
            return False, frames, f"etecoon_beetom_clip:{cmsg}"

    if snap_clip is not None:
        _restore(session, snap_clip)
    return False, frames, "etecoon_beetom_clip_failed"


def solve_east_pants_puyo_clip(
    session: Any,
    *,
    walk_to_n2: bool = True,
    deadline: float | None = None,
) -> tuple[bool, int, str]:
    """East Pants Room (``0xD69A n3->n2``) Puyo Clip (plus Crystal Flash Clip option).

    1. If starting from ``n1`` (``y > 580``), climbs via right ledge and ``(9..10, 35)``
       (keeping ``(5..6, 35)`` intact so Puyos stay on the ``n3`` floor!) onto the
       ``n3`` left ledge ``(86, 459)``.
    2. If Ice+X-Ray are unavailable and Crystal Flash preconditions are met, uses
       :func:`crystal_flash_clip` directly under ``(5..6, 26)``.
    3. Otherwise weakens Puyo #1 (``0xCFBF``) down to lethal-freeze HP (Puyos in
       Super Metroid only freeze on a lethal Ice hit!), freezes it at standing-shot
       height right under intact crumble blocks ``(5..6, 26)``, spinjump-morphs onto
       the frozen Puyo, executes :func:`xray_ceiling_clip` straight through intact
       ``(5..6, 26)`` to ``y <= 405``, and walks right toward ``n2``!
    """
    if _deadline_exceeded(deadline):
        return False, 0, "deadline"

    frames = 0
    st = session.state

    # Phase 1: If starting from bottom door n1 (y > 580), climb up via (9..10, 35) to n3 left ledge (86, 459)!
    if int(st.samus_y) > 580:
        _, fw = skills.ensure_weapon_selected(session, skills.WEAPON_BEAM)
        frames += fw
        # Cross to right bottom ledge (x=198, y=651) using SpaceJump.
        frames += _walk_to_x(session, 56, tol=4, max_frames=30)
        _step(session, "A", "RIGHT", reason="hg_ep_cross_start")
        frames += 1
        ok_r, fr = _climb_spacejump_to(session, ((198, 651),), max_frames=160, deadline=deadline)
        frames += fr
        if not ok_r:
            return False, frames, "east_pants_reach_bottom_right_failed"

        # Break (9..10, 35) while keeping (5..6, 35) intact!
        frames += _face_direction(session, "LEFT", max_frames=12)
        for i in range(52):
            cd = _read_clipdata(session)
            if cd is not None and int(cd.clip[35, 9]) == 0 and int(cd.clip[35, 10]) == 0:
                break
            _step(session, "A", "R", "X", reason="hg_ep_break35") if i % 4 == 0 else _step(session, "A", "R", reason="hg_ep_aim35")
            frames += 1
        # Land on right ledge and wait for Puyo #0 to drop clear of (9..10, 35).
        for _ in range(65):
            cur = session.state
            if int(cur.vertical_direction) == 0 and int(cur.samus_y) >= 648:
                buf = _ram_buf(session)
                p0 = [e for e in (enemies_from_ram(buf) if buf is not None else ()) if e.slot == 0]
                if not p0 or p0[0].y > 630 or p0[0].x < 136:
                    break
            _step(session, "RIGHT" if int(cur.samus_x) < 198 else (), reason="hg_ep_wait_p0")
            frames += 1
        # Climb via (9..10, 35) (x=160) up to n3 left ledge (x=88, y=459)!
        # Ensure Samus stands safely on right ledge (x >= 198) before spinjumping left into (9..10, 35).
        frames += _walk_to_x(session, 200, tol=3, max_frames=30)
        for _ in range(8):
            _step(session, "LEFT", "B", reason="hg_ep_run_left")
            frames += 1
            if int(session.state.samus_x) <= 194:
                break
        _step(session, "A", "LEFT", reason="hg_ep_climb_start")
        frames += 1
        ok_l, fl = _climb_spacejump_to(session, ((160, 532), (130, 460), (88, 459)), max_frames=260, deadline=deadline)
        frames += fl
        if not ok_l:
            return False, frames, "east_pants_climb_n3_failed"

    # Optional Crystal Flash Clip path when CF is ready and Ice/X-Ray isn't available!
    st = session.state
    if (not (bool(st.ice_beam) and bool(st.xray))) and can_crystal_flash_state(st):
        frames += _walk_to_x(session, 96, tol=6, max_frames=60)
        ok_cf, fcf, msg = crystal_flash_clip(session, target_y_max=405, settle_frames=26, jump_frames=30, deadline=deadline)
        frames += fcf
        if ok_cf and walk_to_n2:
            frames += _walk_to_x(session, 214, tol=8, max_frames=90)
        return ok_cf, frames, f"east_pants_cf_clip:{msg}"

    if not (bool(st.morph_ball) and bool(st.ice_beam) and bool(st.xray)):
        return False, frames, "east_pants_missing_morph_ice_xray"

    # Phase 2: Stand flush left on n3 left ledge (x ~ 86, y ~ 459) facing RIGHT!
    _, fw = skills.ensure_weapon_selected(session, skills.WEAPON_BEAM)
    frames += fw
    frames += _walk_to_x(session, 86, tol=3, max_frames=40)
    frames += _face_direction(session, "RIGHT", max_frames=12)
    frames += _step_n(session, 4, reason="hg_ep_settle")

    # Compute single Ice shot damage so we weaken Puyo to lethal-freeze HP accurately!
    # Vanilla/MapRando beam damage with Ice: Ice=30, Ice+Wave=60, Ice+Spazer=60, Ice+Wave+Spazer=100, Ice+Plasma=150+.
    beams = int(session.state.equipped_beams)
    if beams & ram.PLASMA_BEAM_MASK:
        shot_dmg = 150
    elif (beams & ram.WAVE_BEAM_MASK) and (beams & ram.SPAZER_BEAM_MASK):
        shot_dmg = 100
    elif (beams & ram.WAVE_BEAM_MASK) or (beams & ram.SPAZER_BEAM_MASK):
        shot_dmg = 60
    else:
        shot_dmg = 30

    # Phase 3: Weaken Puyo #1 (or #0) to <= shot_dmg, then freeze on lethal hit under (5..6, 26) (x=82..122, y=440..474)!
    frozen_p: Enemy | None = None
    cooldown = 0
    for _ in range(1300):
        if _deadline_exceeded(deadline):
            return False, frames, "deadline"
        buf = _ram_buf(session)
        puyos = [e for e in (enemies_from_ram(buf) if buf is not None else ()) if e.enemy_id == _ENEMY_PUYO and e.slot in (0, 1)]
        if not puyos:
            return False, frames, "east_pants_no_puyo"
        # Prefer slot 1 (upper Puyo), else slot 0.
        puyos.sort(key=lambda e: (0 if e.slot == 1 else 1))
        for e in puyos:
            if e.freeze_timer > 0 and 82 <= e.x <= 122 and 440 <= e.y <= 474:
                frozen_p = e
                break
        if frozen_p is not None:
            break

        p = puyos[0]
        fire_btns: tuple[str, ...] = ()
        if p.freeze_timer == 0 and cooldown <= 0:
            if p.hp > shot_dmg:
                # Weaken safely whenever in beam line!
                if p.y > 474 and p.x >= 94:
                    fire_btns = ("L", "X")
                    cooldown = 14
                elif 438 <= p.y <= 476 and p.x >= 90:
                    fire_btns = ("X",)
                    cooldown = 14
            else:
                # Lethal Ice freeze shot ONLY when Puyo is in exact clip zone under intact (5..6, 26)!
                if 86 <= p.x <= 118 and 444 <= p.y <= 468:
                    fire_btns = ("X",)
                    cooldown = 18
        else:
            cooldown = max(0, cooldown - 1)
        _step(session, *fire_btns, reason="hg_ep_freeze_puyo")
        frames += 1

    if frozen_p is None:
        return False, frames, "east_pants_puyo_freeze_failed"

    # Phase 4: Spinjump-morph onto frozen Puyo -> X-Ray Ceiling Clip straight through intact (5..6, 26)!
    snap_clip = _snapshot(session)
    for jf, morph_delay in ((4, 6), (6, 4), (4, 8), (6, 6), (8, 4), (4, 10), (10, 4)):
        if _deadline_exceeded(deadline):
            break
        if snap_clip is not None:
            _restore(session, snap_clip)
        frames += _step_n(session, 3, "RIGHT", reason="hg_ep_spin_start")
        frames += _step_n(session, jf, "A", "RIGHT", reason="hg_ep_spin_jump")
        for _ in range(morph_delay):
            dx = frozen_p.x - int(session.state.samus_x)
            _step(session, "RIGHT" if dx > 2 else ("LEFT" if dx < -2 else ()), reason="hg_ep_steer")
            frames += 1
        # Mid-air morph onto frozen Puyo!
        for _ in range(3):
            if _is_morphed(session.state):
                break
            _step(session, "DOWN", reason="hg_ep_air_morph")
            frames += 1
            if _is_morphed(session.state):
                break
            _step(session, reason="hg_ep_air_morph_gap")
            frames += 1
        for _ in range(26):
            cur = session.state
            if int(cur.vertical_direction) == 0 and int(cur.velocity_y) == 0 and int(cur.samus_y) <= frozen_p.y - 8:
                break
            dx = frozen_p.x - int(cur.samus_x)
            _step(session, "RIGHT" if dx > 3 else ("LEFT" if dx < -3 else ()), reason="hg_ep_settle_puyo")
            frames += 1

        cur = session.state
        if not (abs(int(cur.samus_x) - frozen_p.x) <= 16 and 425 <= int(cur.samus_y) <= frozen_p.y - 8):
            if snap_clip is None:
                return False, frames, "east_pants_land_puyo_failed"
            continue

        ok_clip, fclip, cmsg = xray_ceiling_clip(session, target_y_max=392, hold_frames=12, jump_frames=36, deadline=deadline)
        frames += fclip
        if ok_clip:
            # Let Samus land cleanly on row-25 floor (y=395) above the intact r26 crumble blocks!
            frames += _step_n(session, 16, stop=lambda: int(session.state.vertical_direction) == 0, reason="hg_ep_above_land")
            if walk_to_n2:
                frames += _walk_to_x(session, 214, tol=8, max_frames=90)
            return True, frames, f"east_pants_puyo_clip_ok:pos=({session.state.samus_x},{session.state.samus_y})"
        if snap_clip is None:
            return False, frames, f"east_pants_puyo_clip:{cmsg}"

    if snap_clip is not None:
        _restore(session, snap_clip)
    return False, frames, "east_pants_puyo_clip_failed"


# ---------------------------------------------------------------------------
# 4. Clean Wave-2 Integration Dispatch Interface
# ---------------------------------------------------------------------------


def _normalize_strat_names(strat_names: Iterable[str]) -> tuple[str, ...]:
    return tuple(str(s).strip().lower() for s in strat_names if s)


def can_handle_hard_glitch(
    room_id: int,
    from_node: int | None = None,
    to_node: int | None = None,
    goal_kind: str = "door",
    strat_names: Sequence[str] = (),
) -> bool:
    """Return True if ``try_hard_glitch_solver`` owns a specialized solver for this edge."""
    rid = int(room_id)
    if rid == ROOM_PINK_BRINSTAR_WAVE_GATE and (to_node in (None, 2) or goal_kind == "door"):
        return True
    if rid == ROOM_CRAB_GATE and (from_node in (None, 2) and to_node in (None, 1)):
        return True
    if rid == ROOM_UN_FARMING and (to_node in (None, 2) or goal_kind == "door"):
        return True
    if rid == ROOM_GREEN_HILL_ZONE and (from_node in (None, 3) and to_node in (None, 1, 2, 4)):
        return True
    if rid == ROOM_KRONIC_BOOST and (from_node in (None, 1, 3, 4) and to_node in (None, 2)):
        return True
    if rid == ROOM_BIG_PINK and (to_node in (None, 7)):
        return True
    if rid == ROOM_MAMA_TURTLE and (
        to_node in (None, 2, 3) or (to_node == 1 and from_node in (None, 3, 6))
    ):
        return True
    if rid == ROOM_BLUE_BRINSTAR_BOULDER and (from_node in (None, 2, 3) and to_node == 2):
        return True
    if rid == ROOM_BLUE_BRINSTAR_ETANK and (from_node in (None, 1) and to_node in (None, 3)):
        return True
    if rid == ROOM_MISSION_IMPOSSIBLE and (from_node in (None, 2) and (to_node == 3 or goal_kind == "item")):
        return True
    if rid == ROOM_LN_SPRING_BALL_MAZE and (from_node in (None, 2) and to_node in (None, 1, 3, 4, 5, 7)):
        return True
    if rid == ROOM_MARIDIA_TUBE and (from_node in (None, 4) and to_node in (None, 1, 3)):
        return True
    if rid == ROOM_ETECOON_ETANK and (from_node in (None, 3, 4) and to_node in (None, 1, 2, 5)):
        return True
    if rid == ROOM_EAST_PANTS and (from_node in (None, 1, 3) and to_node in (None, 2)):
        return True

    norm = _normalize_strat_names(strat_names)
    return any(any(kw in s for kw in HARD_GLITCH_STRAT_KEYWORDS) for s in norm)


def try_hard_glitch_solver(
    session: Any,
    target_px: tuple[int, int] | None,
    *,
    room_id: int,
    from_node: int | None,
    to_node: int | None,
    goal_kind: str,
    strat_names: Sequence[str] = (),
    lock_color: str | None = None,
    item_plm_slot: int | None = None,
    deadline: float | None = None,
    jobs: int = 4,
) -> tuple[bool, int, str]:
    """Unified Wave-2 dispatch entry point for Hard glitch/clip/gate/CF/menu solvers.

    Returns ``(ok, frames_used, status_message)`` with ZERO RAM writes.
    """
    _ = lock_color, jobs
    if _deadline_exceeded(deadline):
        return False, 0, "deadline"

    rid = int(room_id)
    norm_strats = _normalize_strat_names(strat_names)

    def _has_kw(*kws: str) -> bool:
        return any(any(kw in s for kw in kws) for s in norm_strats)

    # --- Room-specific verified Hard glitch/clip solvers ---
    if rid == ROOM_PINK_BRINSTAR_WAVE_GATE and (to_node in (None, 2) or _has_kw("reverse gate", "gate glitch")):
        return solve_wave_gate_reverse_glitch(session, wait_open=True, deadline=deadline)

    if rid == ROOM_CRAB_GATE and (from_node in (None, 2) and to_node in (None, 1)):
        return solve_crab_gate_suitless_glitch(session, walk_to_n1=True, deadline=deadline)

    if rid == ROOM_UN_FARMING and (to_node in (None, 2) or _has_kw("gate glitch", "farming")):
        return solve_un_farming_gate_glitch(session, farm_if_needed=True, walk_through=True, deadline=deadline)

    if rid == ROOM_GREEN_HILL_ZONE and (from_node in (None, 3) and (to_node in (1, 2, 4) or _has_kw("gate glitch"))):
        return solve_green_hill_zone_gate_glitch(
            session,
            walk_through=True,
            to_node=to_node,
            lock_color=lock_color,
            deadline=deadline,
        )

    if rid == ROOM_KRONIC_BOOST and (from_node in (None, 1, 3, 4) and (to_node == 2 or _has_kw("gate glitch"))):
        return solve_kronic_boost_gate_glitch(session, walk_to_n2=True, deadline=deadline)

    if rid == ROOM_BIG_PINK and (to_node == 7 or _has_kw("off-screen", "offscreen")):
        return solve_big_pink_offscreen_super(session, roll_through=True, deadline=deadline)

    if rid == ROOM_MAMA_TURTLE:
        if to_node == 2:
            return solve_mama_turtle_ride_to_n2(session, item_plm_slot=item_plm_slot, deadline=deadline)
        if to_node == 1 and from_node in (None, 3, 6):
            return solve_mama_turtle_n3_to_n1(session, lock_color=lock_color, deadline=deadline)
        if to_node in (None, 3) or _has_kw("shoot down"):
            return solve_mama_turtle_shoot_down_right_item(session, item_plm_slot=item_plm_slot, deadline=deadline)

    if rid == ROOM_BLUE_BRINSTAR_BOULDER and (from_node in (None, 2, 3) and to_node == 2):
        return solve_blue_brinstar_boulder_right_exit(session, lock_color=lock_color, deadline=deadline)

    if rid == ROOM_BLUE_BRINSTAR_ETANK and (from_node in (None, 1) and (to_node in (None, 3) or _has_kw("ceiling damage boost"))):
        return solve_blue_brinstar_ceiling_damage_boost(session, item_plm_slot=item_plm_slot, deadline=deadline)

    if rid == ROOM_MISSION_IMPOSSIBLE and (from_node in (None, 2) and (to_node == 3 or goal_kind == "item" or _has_kw("crystal flash"))):
        return solve_mission_impossible_cf_clip(
            session,
            collect_item=(goal_kind == "item" or to_node == 3),
            item_plm_slot=item_plm_slot,
            deadline=deadline,
        )

    if rid == ROOM_LN_SPRING_BALL_MAZE and (from_node in (None, 2) and (to_node in (1, 3, 4, 5, 7) or _has_kw("crystal flash"))):
        return solve_spring_ball_maze_cf_clip(session, target_y_max=110, deadline=deadline)

    if rid == ROOM_MARIDIA_TUBE and (from_node in (None, 4) and to_node in (None, 1, 3)):
        return solve_maridia_tube_clip(session, to_node=int(to_node or 1), walk_to_door=True, deadline=deadline)

    if rid == ROOM_ETECOON_ETANK and (from_node in (None, 3, 4) and to_node in (None, 1, 2, 5)):
        return solve_etecoon_beetom_clip(session, climb_to_top=True, deadline=deadline)

    if rid == ROOM_EAST_PANTS and (from_node in (None, 1, 3) and to_node in (None, 2)):
        return solve_east_pants_puyo_clip(session, walk_to_n2=True, deadline=deadline)

    # --- Generic strat-driven fallbacks for any other room ---
    if _has_kw("crystal flash"):
        if _has_kw("clip"):
            ty = int(target_px[1]) if target_px is not None else None
            return crystal_flash_clip(session, target_y_max=ty, deadline=deadline)
        return perform_crystal_flash(session, deadline=deadline)

    if _has_kw("hyper gate"):
        return try_hyper_gate_shot(session, deadline=deadline)

    if _has_kw("gate glitch"):
        return try_gate_glitch(session, deadline=deadline)

    if _has_kw("xray ceiling clip", "x-ray ceiling clip", "ceiling clip"):
        ty = int(target_px[1]) if target_px is not None else None
        return xray_ceiling_clip(session, target_y_max=ty, deadline=deadline)

    if _has_kw("xray stand", "x-ray stand"):
        return xray_stand_up(session, deadline=deadline)

    if _has_kw("xray wait", "x-ray wait", "iframes"):
        return xray_wait_for_iframes(session, deadline=deadline)

    if _has_kw("hero shot") and target_px is not None:
        return try_hero_shot(session, target_px, deadline=deadline)

    if _has_kw("neutral damage boost") and target_px is not None:
        return try_neutral_damage_boost(session, target_y_max=int(target_px[1]), target_x=int(target_px[0]), deadline=deadline)

    return False, 0, "unhandled_hard_glitch"


__all__ = [
    "GateInfo",
    "HARD_GLITCH_STRAT_KEYWORDS",
    "ROOM_BIG_PINK",
    "ROOM_BLUE_BRINSTAR_BOULDER",
    "ROOM_BLUE_BRINSTAR_ETANK",
    "ROOM_CRAB_GATE",
    "ROOM_EAST_PANTS",
    "ROOM_ETECOON_ETANK",
    "ROOM_GREEN_HILL_ZONE",
    "ROOM_KRONIC_BOOST",
    "ROOM_LN_SPRING_BALL_MAZE",
    "ROOM_MAMA_TURTLE",
    "ROOM_MARIDIA_TUBE",
    "ROOM_MISSION_IMPOSSIBLE",
    "ROOM_PINK_BRINSTAR_WAVE_GATE",
    "ROOM_UN_FARMING",
    "can_crystal_flash_state",
    "can_handle_hard_glitch",
    "crystal_flash_clip",
    "disable_equipment_via_pause",
    "drain_reserves_via_pause",
    "enable_equipment_via_pause",
    "farm_un_farming_gamets",
    "find_closed_gates",
    "is_gate_opened",
    "perform_crystal_flash",
    "scroll_camera_for_shot",
    "set_reserve_mode_via_pause",
    "solve_big_pink_offscreen_super",
    "solve_blue_brinstar_boulder_right_exit",
    "solve_blue_brinstar_ceiling_damage_boost",
    "solve_crab_gate_suitless_glitch",
    "solve_east_pants_puyo_clip",
    "solve_etecoon_beetom_clip",
    "solve_green_hill_zone_gate_glitch",
    "solve_kronic_boost_gate_glitch",
    "solve_mama_turtle_n3_to_n1",
    "solve_mama_turtle_ride_to_n2",
    "solve_mama_turtle_shoot_down_right_item",
    "solve_maridia_tube_clip",
    "solve_mission_impossible_cf_clip",
    "solve_spring_ball_maze_cf_clip",
    "solve_un_farming_gate_glitch",
    "solve_wave_gate_reverse_glitch",
    "toggle_equipment_via_pause",
    "try_gate_glitch",
    "try_hard_glitch_solver",
    "try_hero_shot",
    "try_hyper_gate_shot",
    "try_neutral_damage_boost",
    "xray_ceiling_clip",
    "xray_stand_up",
    "xray_wait_for_iframes",
]
